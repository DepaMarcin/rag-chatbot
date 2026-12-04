"""Aplikacja FastAPI czatbota RAG — definicja aplikacji i endpointy.

Etap 3 dodaje zarządzanie źródłami: wgranie PDF, dodanie strony po
adresie, listę źródeł i usuwanie. Endpoint /chat dochodzi w Etapie 4.

Przepływ dodawania źródła jest ten sam dla obu rodzajów:
wczytanie treści, podział na fragmenty, policzenie embeddingów, zapis
do bazy wektorowej razem z metadanymi cytowania.
"""

from fastapi import FastAPI, File, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.ingestion.chunker import chunk_pdf_pages, chunk_web_page
from app.ingestion.pdf_loader import load_pdf_bytes
from app.ingestion.web_loader import load_url
from app.retrieval import vector_store

app = FastAPI(
    title="Czatbot RAG",
    description=(
        "Odpowiada na pytania o treść raportów i sprawozdań spółek "
        "giełdowych na podstawie wgranych źródeł, zawsze podając "
        "pochodzenie odpowiedzi. Nie formułuje rekomendacji "
        "inwestycyjnych."
    ),
    version="0.3.0",
)


# --- Modele odpowiedzi ------------------------------------------------------


class SourceResponse(BaseModel):
    """Źródło w bazie wiedzy, w postaci zwracanej przez API."""

    id: str = Field(description="Identyfikator źródła, używany przy usuwaniu")
    type: str = Field(description="Rodzaj źródła: pdf albo url")
    name: str = Field(description="Nazwa pliku albo tytuł strony")
    location: str = Field(description="Nazwa pliku albo adres URL")
    chunk_count: int = Field(description="Liczba fragmentów w bazie")


class UrlRequest(BaseModel):
    """Żądanie dodania strony internetowej jako źródła."""

    url: str = Field(
        description="Adres strony do pobrania (http albo https)",
        examples=["https://przyklad.pl/raport-roczny"],
    )


class DeleteResponse(BaseModel):
    """Potwierdzenie usunięcia źródła."""

    id: str = Field(description="Identyfikator usuniętego źródła")
    deleted_chunks: int = Field(description="Liczba usuniętych fragmentów")


def _na_odpowiedz(zrodlo: vector_store.Source) -> SourceResponse:
    """Zamienia źródło z bazy na model odpowiedzi API.

    Args:
        zrodlo: Źródło zwrócone przez vector_store.

    Returns:
        Model gotowy do serializacji w odpowiedzi HTTP.
    """
    return SourceResponse(
        id=zrodlo.id,
        type=zrodlo.type,
        name=zrodlo.name,
        location=zrodlo.location,
        chunk_count=zrodlo.chunk_count,
    )


# --- Endpoint kontrolny ----------------------------------------------------


@app.get("/health")
def health() -> dict[str, str]:
    """Sprawdza, czy aplikacja wstała i potrafi wczytać konfigurację.

    Endpoint kontrolny — używany ręcznie i w testach do potwierdzenia,
    że proces odpowiada. Odczyt ustawień jest tu celowy: gdyby plik .env
    zawierał błędną wartość, dowiemy się o tym z tego endpointu.

    Returns:
        Słownik ze statusem "ok" i wersją aplikacji.
    """
    settings: Settings = get_settings()
    return {
        "status": "ok",
        "version": app.version,
        # Potwierdzenie, że konfiguracja faktycznie się wczytała.
        "chunk_size": str(settings.chunk_size),
    }


# --- Zarządzanie źródłami --------------------------------------------------


@app.post(
    "/sources/pdf",
    response_model=SourceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Wgranie pliku PDF",
)
async def add_pdf_source(
    file: UploadFile = File(description="Plik PDF do zaindeksowania"),
) -> SourceResponse:
    """Wczytuje PDF, dzieli go na fragmenty i zapisuje w bazie wektorowej.

    Metadane fragmentu zawierają nazwę pliku i numer strony, więc
    odpowiedź może wskazać konkretną stronę dokumentu.

    Args:
        file: Wgrany plik PDF.

    Returns:
        Opis dodanego źródła z nadanym identyfikatorem.

    Raises:
        HTTPException: 400, gdy plik nie jest poprawnym PDF, nie zawiera
            tekstu albo gdy nie udało się policzyć embeddingów.
    """
    zawartosc = await file.read()

    if not zawartosc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Wgrany plik jest pusty.",
        )

    nazwa = file.filename or "dokument.pdf"

    try:
        strony = load_pdf_bytes(zawartosc)
        fragmenty = chunk_pdf_pages(strony)
        zrodlo = vector_store.add_source(
            chunks=fragmenty,
            source_type="pdf",
            source_name=nazwa,
            location=nazwa,
        )
    except ValueError as blad:
        # ValueError to u nas błąd danych wejściowych albo konfiguracji —
        # w obu przypadkach wina leży po stronie żądania lub .env,
        # nie po stronie serwera.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(blad)
        ) from blad

    return _na_odpowiedz(zrodlo)


@app.post(
    "/sources/url",
    response_model=SourceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Dodanie strony internetowej",
)
def add_url_source(zadanie: UrlRequest) -> SourceResponse:
    """Pobiera stronę, oczyszcza jej treść i zapisuje w bazie wektorowej.

    Metadane fragmentu zawierają adres i tytuł strony — strona
    internetowa nie ma stronicowania, więc numer strony pozostaje pusty.

    Args:
        zadanie: Żądanie z adresem strony.

    Returns:
        Opis dodanego źródła z nadanym identyfikatorem.

    Raises:
        HTTPException: 400, gdy adres jest niepoprawny, strony nie udało
            się pobrać ani oczyścić albo gdy nie udało się policzyć
            embeddingów.
    """
    try:
        strona = load_url(zadanie.url)
        fragmenty = chunk_web_page(strona)
        zrodlo = vector_store.add_source(
            chunks=fragmenty,
            source_type="url",
            # Tytuł bywa pusty, gdy strona go nie podaje — wtedy
            # pokazujemy adres, żeby lista źródeł nie miała pustego pola.
            source_name=strona.title or strona.url,
            location=strona.url,
        )
    except ValueError as blad:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(blad)
        ) from blad

    return _na_odpowiedz(zrodlo)


@app.get(
    "/sources",
    response_model=list[SourceResponse],
    summary="Lista źródeł",
)
def list_sources() -> list[SourceResponse]:
    """Zwraca wszystkie źródła w bazie wiedzy, posortowane po nazwie.

    Returns:
        Lista źródeł z liczbą fragmentów każdego z nich. Pusta baza daje
        pustą listę, a nie błąd.
    """
    return [_na_odpowiedz(zrodlo) for zrodlo in vector_store.list_sources()]


@app.delete(
    "/sources/{source_id}",
    response_model=DeleteResponse,
    summary="Usunięcie źródła",
)
def delete_source(source_id: str) -> DeleteResponse:
    """Usuwa źródło razem ze wszystkimi jego fragmentami.

    Args:
        source_id: Identyfikator źródła z listy źródeł.

    Returns:
        Potwierdzenie z liczbą usuniętych fragmentów.

    Raises:
        HTTPException: 404, gdy w bazie nie ma źródła o takim
            identyfikatorze.
    """
    try:
        usuniete = vector_store.delete_source(source_id)
    except KeyError as blad:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Nie ma źródła o identyfikatorze {source_id}.",
        ) from blad

    return DeleteResponse(id=source_id, deleted_chunks=usuniete)

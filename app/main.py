"""Aplikacja FastAPI czatbota RAG — definicja aplikacji i endpointy.

Etap 3 dodał zarządzanie źródłami, Etap 4 — odpowiadanie na pytania.

Przepływ dodawania źródła jest ten sam dla obu rodzajów: wczytanie
treści, podział na fragmenty, policzenie embeddingów, zapis do bazy
wektorowej razem z metadanymi cytowania.

Przepływ odpowiadania: embedding pytania, wyszukanie najbardziej
podobnych fragmentów, przekazanie ich modelowi z instrukcją, by
odpowiadał wyłącznie na ich podstawie, i złożenie odpowiedzi z listą
zacytowanych źródeł.
"""

from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import storage
from app.config import Settings, get_settings
from app.generation import llm, verifier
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
    version="0.5.0",
)

# Katalog z plikami interfejsu. Liczony względem tego pliku, a nie
# względem katalogu uruchomienia — inaczej aplikacja działałaby tylko
# wtedy, gdy uvicorn startuje z katalogu projektu.
KATALOG_STATIC = Path(__file__).parent / "static"

# Pliki pomocnicze interfejsu (CSS, JavaScript) serwujemy pod /static.
# Same strony mają własne adresy poniżej, żeby nie kończyły się na
# „.html" w pasku przeglądarki.
app.mount(
    "/static", StaticFiles(directory=KATALOG_STATIC), name="static"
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


class DocumentPageResponse(BaseModel):
    """Jedna strona dokumentu w postaci zwracanej przez API."""

    page_number: int | None = Field(
        default=None,
        description="Numer strony PDF; pusty dla stron internetowych",
    )
    text: str = Field(description="Tekst strony")


class DocumentResponse(BaseModel):
    """Źródło wraz z treścią stron — materiał dla prawej kolumny czytnika."""

    id: str = Field(description="Identyfikator źródła")
    type: str = Field(description="Rodzaj źródła: pdf albo url")
    name: str = Field(description="Nazwa pliku albo tytuł strony")
    location: str = Field(description="Nazwa pliku albo adres URL")
    page_count: int = Field(description="Liczba stron z tekstem")
    pages: list[DocumentPageResponse] = Field(
        description="Strony w kolejności numerów"
    )


class ChatRequest(BaseModel):
    """Pytanie zadane czatbotowi."""

    question: str = Field(
        description="Pytanie o treść dodanych źródeł",
        examples=["Jaka była marża operacyjna w 2025 roku?"],
        min_length=1,
    )


class CitedSource(BaseModel):
    """Źródło zacytowane w odpowiedzi, opisane numerem przypisu."""

    number: int = Field(description="Numer przypisu użyty w odpowiedzi")
    source_id: str = Field(description="Identyfikator źródła")
    type: str = Field(description="Rodzaj źródła: pdf albo url")
    name: str = Field(description="Nazwa pliku albo tytuł strony")
    location: str = Field(description="Nazwa pliku albo adres URL")
    page_number: int | None = Field(
        default=None,
        description="Numer strony PDF; pusty dla stron internetowych",
    )
    start_char: int = Field(
        description="Pozycja początku fragmentu w tekście strony"
    )
    end_char: int = Field(
        description="Pozycja końca fragmentu w tekście strony"
    )
    similarity: float = Field(
        description="Podobieństwo fragmentu do pytania; większe to bliższe"
    )


class RetrievedFragment(BaseModel):
    """Fragment pobrany z bazy — także taki, którego model nie zacytował.

    Materiał dla panelu diagnostycznego ze SPEC sekcja 5, Etap 6:
    panel pokazuje wszystkie pobrane fragmenty wraz z podobieństwem,
    żeby było widać, co model dostał, a czego nie użył.
    """

    position: int = Field(
        description="Pozycja fragmentu w prompcie, liczona od 1"
    )
    source_id: str = Field(description="Identyfikator źródła")
    type: str = Field(description="Rodzaj źródła: pdf albo url")
    name: str = Field(description="Nazwa pliku albo tytuł strony")
    location: str = Field(description="Nazwa pliku albo adres URL")
    page_number: int | None = Field(
        default=None,
        description="Numer strony PDF; pusty dla stron internetowych",
    )
    start_char: int = Field(
        description="Pozycja początku fragmentu w tekście strony"
    )
    end_char: int = Field(
        description="Pozycja końca fragmentu w tekście strony"
    )
    similarity: float = Field(
        description="Podobieństwo fragmentu do pytania; większe to bliższe"
    )
    text: str = Field(description="Treść fragmentu przekazana modelowi")
    cited: bool = Field(
        description="True, gdy model powołał się na ten fragment"
    )


class SentenceCheck(BaseModel):
    """Ocena jednego zdania odpowiedzi (SPEC sekcja 6, Etap 7)."""

    sentence: str = Field(description="Zdanie odpowiedzi w ocenianej postaci")
    label: str = Field(
        description=(
            "Ocena: potwierdzone, czesciowo albo bez_potwierdzenia"
        )
    )
    explanation: str = Field(description="Krótkie uzasadnienie oceny")
    start_char: int | None = Field(
        default=None,
        description=(
            "Początek zdania w tekście odpowiedzi; pusty, gdy nie udało "
            "się go odnaleźć"
        ),
    )
    end_char: int | None = Field(
        default=None, description="Koniec zdania w tekście odpowiedzi"
    )


class VerificationResponse(BaseModel):
    """Wynik drugiego przejścia: oceny zdań odpowiedzi."""

    model: str = Field(description="Nazwa modelu weryfikującego")
    unsupported: int = Field(
        description="Liczba zdań bez pełnego potwierdzenia w źródłach"
    )
    sentences: list[SentenceCheck] = Field(
        description="Oceny kolejnych zdań odpowiedzi"
    )
    error: str | None = Field(
        default=None,
        description=(
            "Powód, dla którego weryfikacja się nie udała; pusty, gdy "
            "przebiegła poprawnie"
        ),
    )


class ChatResponse(BaseModel):
    """Odpowiedź czatbota wraz z listą zacytowanych źródeł."""

    question: str = Field(description="Zadane pytanie")
    answer: str = Field(
        description="Odpowiedź z numerami przypisów w nawiasach kwadratowych"
    )
    has_answer: bool = Field(
        description=(
            "False, gdy w dodanych źródłach nie ma odpowiedzi na pytanie"
        )
    )
    sources: list[CitedSource] = Field(
        description="Źródła, które model faktycznie zacytował"
    )
    fragments: list[RetrievedFragment] = Field(
        description=(
            "Wszystkie fragmenty pobrane z bazy, w kolejności podobieństwa"
        )
    )
    verification: VerificationResponse = Field(
        description="Ocena zdań odpowiedzi względem pobranych fragmentów"
    )
    model: str = Field(description="Nazwa użytego modelu językowego")


class RunParameters(BaseModel):
    """Parametry, przy których policzono przebieg zestawu testowego."""

    chunk_size: int = Field(description="Długość fragmentu w znakach")
    chunk_overlap: int = Field(description="Zakładka między fragmentami")
    top_k: int = Field(description="Liczba pobieranych fragmentów")
    embedding_model: str = Field(description="Model liczący embeddingi")
    chat_model: str = Field(description="Model piszący odpowiedzi")
    verify_model: str = Field(description="Model weryfikujący i oceniający")


class RunQuestion(BaseModel):
    """Wynik jednego pytania z zestawu testowego."""

    id: str = Field(description="Identyfikator pytania")
    question: str = Field(description="Treść pytania")
    answer: str = Field(description="Odpowiedź, którą dała aplikacja")
    correct: bool = Field(description="Czy odpowiedź zgadza się ze wzorcem")
    judge_explanation: str = Field(description="Uzasadnienie oceny poprawności")
    retrieval_hit: bool = Field(
        description="Czy właściwy fragment był wśród pobranych"
    )
    retrieved: list[str] = Field(
        default_factory=list, description="Opisy pobranych fragmentów"
    )
    labels: dict[str, int] = Field(
        default_factory=dict, description="Liczba zdań w podziale na oceny"
    )
    should_answer: bool = Field(
        default=True, description="Czy odpowiedź w ogóle powinna powstać"
    )
    error: str | None = Field(
        default=None, description="Powód, dla którego pytanie się nie policzyło"
    )


class EvaluationRun(BaseModel):
    """Jeden przebieg zestawu testowego (SPEC sekcja 6, Etap 8)."""

    timestamp: str = Field(description="Czas zakończenia przebiegu, ISO 8601")
    parameters: RunParameters = Field(description="Parametry przebiegu")
    questions: int = Field(description="Liczba pytań w zestawie")
    accuracy: float = Field(description="Udział odpowiedzi poprawnych")
    supported_share: float = Field(
        description="Udział zdań potwierdzonych w źródłach"
    )
    retrieval_hit: float = Field(
        description="Udział pytań z trafionym fragmentem"
    )
    sentences: int = Field(description="Liczba ocenionych zdań")
    errors: int = Field(description="Liczba pytań, które się nie policzyły")
    results: list[RunQuestion] = Field(
        default_factory=list, description="Wyniki poszczególnych pytań"
    )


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


def _na_przypis(numer: int, wynik: vector_store.SearchResult) -> CitedSource:
    """Zamienia wynik wyszukiwania w przypis o podanym numerze.

    Przesunięcia znakowe idą razem z przypisem, bo bez nich czytnik nie
    wie, który kawałek strony podświetlić po kliknięciu (SPEC sekcja 5,
    Etap 6).

    Args:
        numer: Numer przypisu, którego model użył w odpowiedzi.
        wynik: Fragment, do którego ten numer się odnosi.

    Returns:
        Model przypisu gotowy do serializacji.
    """
    return CitedSource(
        number=numer,
        source_id=wynik.source_id,
        type=wynik.source_type,
        name=wynik.source_name,
        location=wynik.location,
        page_number=wynik.page_number,
        start_char=wynik.start_char,
        end_char=wynik.end_char,
        similarity=wynik.similarity,
    )


def _ocen_odpowiedz(
    odpowiedz: llm.Answer, fragmenty: list[vector_store.SearchResult]
) -> VerificationResponse:
    """Uruchamia drugie przejście i pakuje wynik w model odpowiedzi API.

    Błąd weryfikacji nie przewraca całego żądania. Odpowiedź już
    powstała i jest użyteczna; gubienie jej dlatego, że nie udało się
    drugie wywołanie, byłoby gorsze niż pokazanie jej z adnotacją, że
    nie została sprawdzona. Powód trafia do pola `error`, więc interfejs
    może o tym powiedzieć wprost, zamiast milczeć.

    Odpowiedzi o braku informacji nie wysyłamy do oceny: ich treść to
    stałe zdanie z promptów, a nie twierdzenie o źródłach.

    Args:
        odpowiedz: Odpowiedź modelu głównego.
        fragmenty: Fragmenty, które ten model dostał.

    Returns:
        Oceny zdań albo pusty wynik z wypełnionym polem `error`.
    """
    nazwa_modelu = get_settings().openai_verify_model

    if not odpowiedz.has_answer:
        return VerificationResponse(
            model=nazwa_modelu, unsupported=0, sentences=[]
        )

    try:
        ocena = verifier.verify_answer(odpowiedz.text, fragmenty)
    except ValueError as blad:
        return VerificationResponse(
            model=nazwa_modelu,
            unsupported=0,
            sentences=[],
            error=str(blad),
        )

    return VerificationResponse(
        model=ocena.model,
        unsupported=ocena.unsupported,
        sentences=[
            SentenceCheck(
                sentence=zdanie.sentence,
                label=zdanie.label,
                explanation=zdanie.explanation,
                start_char=zdanie.start_char,
                end_char=zdanie.end_char,
            )
            for zdanie in ocena.sentences
        ],
    )


def _zapisz_przebieg(
    pytanie: str,
    odpowiedz: llm.Answer,
    ocena: VerificationResponse,
    liczba_fragmentow: int,
) -> None:
    """Dopisuje odpowiedź wraz z oceną do pliku z historią przebiegów.

    Zapis jest efektem ubocznym: jeśli się nie uda (brak miejsca, brak
    praw do katalogu), użytkownik i tak dostaje odpowiedź. Statystyki
    z Etapu 8 stracą wtedy jeden wiersz.

    Args:
        pytanie: Zadane pytanie.
        odpowiedz: Odpowiedź modelu głównego.
        ocena: Wynik weryfikacji.
        liczba_fragmentow: Ile fragmentów pobrano z bazy.
    """
    ustawienia = get_settings()
    try:
        storage.zapisz(
            storage.ZapisOdpowiedzi(
                timestamp=datetime.now(timezone.utc).isoformat(),
                question=pytanie,
                answer=odpowiedz.text,
                has_answer=odpowiedz.has_answer,
                chat_model=odpowiedz.model,
                verify_model=ocena.model,
                fragment_count=liczba_fragmentow,
                cited_count=len(odpowiedz.cited_fragments),
                labels=storage.policz_etykiety(
                    [zdanie.label for zdanie in ocena.sentences]
                ),
                chunk_size=ustawienia.chunk_size,
                chunk_overlap=ustawienia.chunk_overlap,
                top_k=ustawienia.top_k,
                embedding_model=ustawienia.openai_embedding_model,
            )
        )
    except OSError:
        pass


def _na_pobrany_fragment(
    pozycja: int, wynik: vector_store.SearchResult, cytowany: bool
) -> RetrievedFragment:
    """Opisuje pobrany fragment na potrzeby panelu diagnostycznego.

    Args:
        pozycja: Numer fragmentu w prompcie, liczony od 1.
        wynik: Fragment zwrócony przez wyszukiwanie.
        cytowany: Czy model powołał się na ten fragment.

    Returns:
        Model fragmentu gotowy do serializacji.
    """
    return RetrievedFragment(
        position=pozycja,
        source_id=wynik.source_id,
        type=wynik.source_type,
        name=wynik.source_name,
        location=wynik.location,
        page_number=wynik.page_number,
        start_char=wynik.start_char,
        end_char=wynik.end_char,
        similarity=wynik.similarity,
        text=wynik.text,
        cited=cytowany,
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


@app.get(
    "/sources/{source_id}/document",
    response_model=DocumentResponse,
    summary="Treść stron źródła",
)
def get_source_document(source_id: str) -> DocumentResponse:
    """Zwraca treść stron źródła, żeby czytnik mógł je pokazać.

    Endpoint nie jest wymieniony na liście w SPEC sekcja 5, ale czytnik
    z sekcji 9 pokazuje stronę dokumentu w prawej kolumnie — bez tej
    treści nie ma czego wyświetlić.

    Tekst stron jest odtwarzany z zapisanych fragmentów i ich przesunięć,
    więc jest dokładnie tym tekstem, względem którego liczone są
    przesunięcia cytowań. Dzięki temu podświetlanie akapitu w Etapie 6
    wskaże właściwe miejsce.

    Uwaga: liczba stron to liczba stron **z tekstem**. Strony bez
    warstwy tekstowej są pomijane przy wczytywaniu PDF, więc dokument
    o 112 stronach może mieć tu mniej.

    Args:
        source_id: Identyfikator źródła z listy źródeł.

    Returns:
        Źródło wraz ze stronami i ich treścią.

    Raises:
        HTTPException: 404, gdy w bazie nie ma takiego źródła.
    """
    try:
        dokument = vector_store.get_document(source_id)
    except KeyError as blad:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Nie ma źródła o identyfikatorze {source_id}.",
        ) from blad

    return DocumentResponse(
        id=dokument.id,
        type=dokument.type,
        name=dokument.name,
        location=dokument.location,
        page_count=len(dokument.pages),
        pages=[
            DocumentPageResponse(page_number=strona.page_number, text=strona.text)
            for strona in dokument.pages
        ],
    )


# --- Odpowiadanie na pytania -----------------------------------------------


@app.post(
    "/chat",
    response_model=ChatResponse,
    summary="Pytanie o treść źródeł",
)
def chat(zadanie: ChatRequest) -> ChatResponse:
    """Odpowiada na pytanie na podstawie dodanych źródeł.

    Przebieg: embedding pytania, wyszukanie najbardziej podobnych
    fragmentów (domyślnie TOP_K), przekazanie ich modelowi z instrukcją,
    by odpowiadał wyłącznie na ich podstawie, a na koniec zebranie
    źródeł, które model zacytował.

    Odpowiedź niesie dwie listy. `sources` to tylko te fragmenty, na
    które model faktycznie się powołał — z nich powstają przypisy.
    `fragments` to wszystko, co pobrano z bazy, razem z podobieństwem
    i treścią, także fragmenty pominięte przez model; na tym stoi panel
    diagnostyczny ze SPEC sekcja 5, Etap 6.

    Po wygenerowaniu odpowiedzi idzie drugie wywołanie — innym modelem —
    które dzieli ją na zdania i ocenia każde względem tych samych
    fragmentów (Etap 7). Wynik wraca w polu `verification` i jest
    dopisywany do pliku z historią przebiegów.

    Args:
        zadanie: Żądanie z pytaniem użytkownika.

    Returns:
        Odpowiedź, znacznik braku wiedzy, przypisy, pobrane fragmenty
        i ocenę zdań.

    Raises:
        HTTPException: 400, gdy pytanie jest puste, brakuje klucza API
            albo model zwrócił błąd.
    """
    try:
        fragmenty = vector_store.search(zadanie.question)
        odpowiedz = llm.answer_question(zadanie.question, fragmenty)
    except ValueError as blad:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(blad)
        ) from blad

    # Numery przypisów odnoszą się do pozycji fragmentu w prompcie,
    # liczonej od 1 — dlatego odejmujemy jedynkę przy indeksowaniu.
    zacytowane = [
        _na_przypis(numer, fragmenty[numer - 1])
        for numer in odpowiedz.cited_fragments
    ]
    numery_zacytowanych = set(odpowiedz.cited_fragments)
    pobrane = [
        _na_pobrany_fragment(
            pozycja, wynik, cytowany=pozycja in numery_zacytowanych
        )
        for pozycja, wynik in enumerate(fragmenty, start=1)
    ]

    ocena = _ocen_odpowiedz(odpowiedz, fragmenty)
    _zapisz_przebieg(zadanie.question, odpowiedz, ocena, len(fragmenty))

    return ChatResponse(
        question=zadanie.question,
        answer=odpowiedz.text,
        has_answer=odpowiedz.has_answer,
        sources=zacytowane,
        fragments=pobrane,
        verification=ocena,
        model=odpowiedz.model,
    )


@app.get(
    "/evaluation/runs",
    response_model=list[EvaluationRun],
    summary="Przebiegi zestawu testowego",
)
def list_evaluation_runs() -> list[EvaluationRun]:
    """Zwraca zapisane przebiegi zestawu testowego, od najnowszego.

    SPEC sekcja 5 nie wymienia tego endpointu, ale panel jakości
    z sekcji 6 (Etap 8) musi skądś wziąć wyniki. Przebiegi liczy skrypt
    `scripts/ewaluacja.py`, a aplikacja wyłącznie je pokazuje — nie da
    się stąd uruchomić zestawu, bo to minuty pracy i rachunek za API.

    Returns:
        Przebiegi w kolejności od najnowszego do najstarszego.
    """
    przebiegi = storage.wczytaj_przebiegi()
    return [EvaluationRun(**przebieg) for przebieg in reversed(przebiegi)]


# --- Strony interfejsu -----------------------------------------------------
#
# Deklarowane na końcu, po endpointach API, żeby czytanie pliku szło od
# danych do widoku. Adresy są rozłączne z adresami API: "/sources"
# zwraca JSON, a ekran zarządzania źródłami mieszka pod "/zrodla".


@app.get("/", include_in_schema=False)
def strona_czytnika() -> FileResponse:
    """Serwuje czytnik — główny ekran aplikacji.

    Returns:
        Plik index.html z katalogu static.
    """
    return FileResponse(KATALOG_STATIC / "index.html")


@app.get("/zrodla", include_in_schema=False)
def strona_zrodel() -> FileResponse:
    """Serwuje ekran zarządzania źródłami.

    Returns:
        Plik zrodla.html z katalogu static.
    """
    return FileResponse(KATALOG_STATIC / "zrodla.html")


@app.get("/jakosc", include_in_schema=False)
def strona_jakosci() -> FileResponse:
    """Serwuje panel jakości z wynikami przebiegów zestawu testowego.

    Returns:
        Plik jakosc.html z katalogu static.
    """
    return FileResponse(KATALOG_STATIC / "jakosc.html")

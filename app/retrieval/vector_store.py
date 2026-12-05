"""Obsługa bazy wektorowej ChromaDB — zapis fragmentów i wyszukiwanie.

ChromaDB trzyma trzy rzeczy obok siebie: wektor fragmentu, jego tekst
i metadane. Wyszukiwanie polega na policzeniu embeddingu pytania
i znalezieniu najbliższych wektorów. Metadane wracają razem z wynikiem,
więc odpowiedź wie, z którego pliku i z której strony pochodzi — a to
jest warunek cytowania (SPEC sekcja 4 i 5).

Funkcja licząca embeddingi jest wstrzykiwana parametrem `embed_fn`.
Dzięki temu testy podstawiają własną, deterministyczną wersję i nie
wołają API OpenAI: nie kosztują pieniędzy, nie wymagają klucza i dają
ten sam wynik za każdym razem.
"""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import chromadb
from chromadb.api.models.Collection import Collection

from app.config import get_settings
from app.ingestion.chunker import Chunk
from app.retrieval.embeddings import Embedding, embed_texts

# Nazwa kolekcji w bazie. Jedna kolekcja na całą bazę wiedzy — wiele
# osobnych baz jest poza zakresem wersji 1 (SPEC sekcja 7).
NAZWA_KOLEKCJI = "fragmenty"

# Miara odległości między wektorami.
#
# Domyślna w ChromaDB jest odległość euklidesowa (l2), ale dla
# embeddingów właściwa jest miara kosinusowa: patrzy na kierunek
# wektora, a nie na jego długość, więc dłuższy fragment nie wydaje się
# przez to mniej podobny.
MIARA_ODLEGLOSCI = "cosine"

# Typ funkcji liczącej embeddingi: lista tekstów na listę wektorów.
FunkcjaEmbeddingow = Callable[[list[str]], list[Embedding]]


@dataclass(frozen=True)
class Source:
    """Źródło dodane do bazy wiedzy.

    Attributes:
        id: Identyfikator nadany przy dodaniu, używany przy usuwaniu.
        type: Rodzaj źródła: "pdf" albo "url".
        name: Nazwa do pokazania użytkownikowi — nazwa pliku albo tytuł
            strony.
        location: Miejsce pochodzenia: nazwa pliku albo adres URL.
        chunk_count: Liczba fragmentów, na które źródło zostało
            podzielone.
    """

    id: str
    type: str
    name: str
    location: str
    chunk_count: int


@dataclass(frozen=True)
class DocumentPage:
    """Jedna strona źródła, odtworzona z zapisanych fragmentów.

    Attributes:
        page_number: Numer strony PDF albo None dla stron internetowych.
        text: Tekst strony — ten sam, względem którego liczone są
            przesunięcia fragmentów.
    """

    page_number: int | None
    text: str


@dataclass(frozen=True)
class Document:
    """Źródło wraz z treścią jego stron, na potrzeby czytnika.

    Attributes:
        id: Identyfikator źródła.
        type: Rodzaj źródła: "pdf" albo "url".
        name: Nazwa pliku albo tytuł strony.
        location: Nazwa pliku albo adres URL.
        pages: Strony w kolejności numerów.
    """

    id: str
    type: str
    name: str
    location: str
    pages: list[DocumentPage]


@dataclass(frozen=True)
class SearchResult:
    """Fragment znaleziony dla zapytania, razem z metadanymi cytowania.

    Attributes:
        text: Treść fragmentu.
        source_id: Identyfikator źródła.
        source_type: Rodzaj źródła: "pdf" albo "url".
        source_name: Nazwa pliku albo tytuł strony.
        location: Nazwa pliku albo adres URL.
        page_number: Numer strony PDF albo None dla stron internetowych.
        start_char: Początek fragmentu w tekście źródła.
        end_char: Koniec fragmentu w tekście źródła.
        chunk_index: Numer fragmentu w dokumencie.
        distance: Odległość kosinusowa zwrócona przez ChromaDB; im
            mniejsza, tym bardziej podobny fragment.
        similarity: Podobieństwo przeliczone na skalę, w której większa
            wartość znaczy „bardziej podobny" — czytelniejsze w panelu
            diagnostycznym z Etapu 6.
    """

    text: str
    source_id: str
    source_type: str
    source_name: str
    location: str
    page_number: int | None
    start_char: int
    end_char: int
    chunk_index: int
    distance: float
    similarity: float


@lru_cache
def _klient(sciezka: str) -> chromadb.ClientAPI:
    """Zwraca klienta ChromaDB zapisującego na dysk pod podaną ścieżką.

    Cache po ścieżce: ten sam katalog daje tego samego klienta, a test
    z własnym katalogiem tymczasowym dostaje osobnego. Bez tego każde
    wywołanie otwierałoby bazę od nowa.

    Args:
        sciezka: Katalog bazy jako napis (lru_cache wymaga typu
            hashowalnego, a Path nim jest, lecz napis jest jednoznaczny).

    Returns:
        Klient ChromaDB z zapisem na dysk.
    """
    return chromadb.PersistentClient(path=sciezka)


def zamknij_klienta(path: Path) -> None:
    """Zamyka klienta bazy pod podaną ścieżką i zapomina go z cache'u.

    Potrzebne tylko tam, gdzie katalog bazy ma po użyciu zniknąć —
    przebieg zestawu testowego z Etapu 8 indeksuje korpus od nowa
    w katalogu tymczasowym i kasuje go na koniec. Windows nie pozwoli
    usunąć pliku bazy, dopóki ktoś go trzyma otwarty.

    Args:
        path: Katalog bazy, który ma zostać zwolniony.
    """
    klucz = str(path)
    try:
        klient = _klient(klucz)
    except Exception:  # pragma: no cover - obrona przed zepsutym katalogiem
        _klient.cache_clear()
        return

    # ChromaDB nie ma publicznego close(); reset systemu zwalnia zasoby.
    zamknij = getattr(getattr(klient, "_system", None), "stop", None)
    if callable(zamknij):
        try:
            zamknij()
        except Exception:  # pragma: no cover - zamykanie nie ma prawa wywrócić
            pass

    _klient.cache_clear()


def get_collection(path: Path | None = None) -> Collection:
    """Zwraca kolekcję fragmentów, tworząc ją przy pierwszym użyciu.

    Args:
        path: Katalog bazy; None bierze wartość z konfiguracji
            (CHROMA_PATH).

    Returns:
        Kolekcja ChromaDB gotowa do zapisu i zapytań.
    """
    katalog = path if path is not None else get_settings().chroma_path

    return _klient(str(katalog)).get_or_create_collection(
        name=NAZWA_KOLEKCJI,
        metadata={"hnsw:space": MIARA_ODLEGLOSCI},
    )


def _metadane_fragmentu(
    fragment: Chunk,
    source_id: str,
    source_type: str,
    source_name: str,
    location: str,
) -> dict[str, str | int]:
    """Składa metadane jednego fragmentu do zapisu w bazie.

    ChromaDB przyjmuje w metadanych tylko napisy, liczby i wartości
    logiczne — nie przyjmuje None. Dlatego numer strony pomijamy, gdy go
    nie ma (strony internetowe), zamiast wpisywać wartość zastępczą.

    Args:
        fragment: Fragment z chunkera.
        source_id: Identyfikator źródła.
        source_type: Rodzaj źródła.
        source_name: Nazwa źródła.
        location: Nazwa pliku albo adres URL.

    Returns:
        Słownik metadanych.
    """
    metadane: dict[str, str | int] = {
        "source_id": source_id,
        "source_type": source_type,
        "source_name": source_name,
        "location": location,
        "chunk_index": fragment.index,
        "start_char": fragment.start_char,
        "end_char": fragment.end_char,
    }

    if fragment.page_number is not None:
        metadane["page_number"] = fragment.page_number

    return metadane


def add_source(
    chunks: Sequence[Chunk],
    source_type: str,
    source_name: str,
    location: str,
    embed_fn: FunkcjaEmbeddingow | None = None,
    path: Path | None = None,
) -> Source:
    """Liczy embeddingi fragmentów i zapisuje je do bazy jako jedno źródło.

    Args:
        chunks: Fragmenty z chunkera.
        source_type: Rodzaj źródła: "pdf" albo "url".
        source_name: Nazwa do pokazania użytkownikowi.
        location: Nazwa pliku albo adres URL.
        embed_fn: Funkcja licząca embeddingi; None używa API OpenAI.
        path: Katalog bazy; None bierze wartość z konfiguracji.

    Returns:
        Opis dodanego źródła wraz z nadanym identyfikatorem.

    Raises:
        ValueError: Gdy lista fragmentów jest pusta, gdy rodzaj źródła
            jest nieznany albo gdy liczba wektorów nie zgadza się
            z liczbą fragmentów.
    """
    if not chunks:
        raise ValueError(
            "Źródło nie ma żadnych fragmentów — nie ma czego zapisać."
        )

    if source_type not in ("pdf", "url"):
        raise ValueError(
            f"Nieznany rodzaj źródła: {source_type!r}. "
            f"Obsługiwane: 'pdf', 'url'."
        )

    licz_embeddingi = embed_fn if embed_fn is not None else embed_texts
    teksty = [fragment.text for fragment in chunks]
    wektory = licz_embeddingi(teksty)

    if len(wektory) != len(chunks):
        # Zabezpieczenie przed cichym rozjechaniem się kolejności:
        # i-ty wektor musi należeć do i-tego fragmentu.
        raise ValueError(
            f"Liczba embeddingów ({len(wektory)}) nie zgadza się z liczbą "
            f"fragmentów ({len(chunks)})."
        )

    source_id = uuid.uuid4().hex

    get_collection(path).add(
        ids=[f"{source_id}:{fragment.index}" for fragment in chunks],
        embeddings=wektory,
        documents=teksty,
        metadatas=[
            _metadane_fragmentu(
                fragment, source_id, source_type, source_name, location
            )
            for fragment in chunks
        ],
    )

    return Source(
        id=source_id,
        type=source_type,
        name=source_name,
        location=location,
        chunk_count=len(chunks),
    )


def list_sources(path: Path | None = None) -> list[Source]:
    """Zwraca listę źródeł w bazie, posortowaną po nazwie.

    Baza przechowuje fragmenty, nie źródła, więc źródła odtwarzamy
    z metadanych fragmentów. Przy rozmiarach lokalnej bazy wiedzy to
    wystarcza; osobna tabela źródeł byłaby na tym etapie nadmiarem.

    Args:
        path: Katalog bazy; None bierze wartość z konfiguracji.

    Returns:
        Lista źródeł z liczbą fragmentów każdego z nich.
    """
    zapis = get_collection(path).get(include=["metadatas"])

    zrodla: dict[str, Source] = {}
    for metadane in zapis["metadatas"] or []:
        identyfikator = str(metadane["source_id"])

        if identyfikator in zrodla:
            poprzednie = zrodla[identyfikator]
            zrodla[identyfikator] = Source(
                id=poprzednie.id,
                type=poprzednie.type,
                name=poprzednie.name,
                location=poprzednie.location,
                chunk_count=poprzednie.chunk_count + 1,
            )
        else:
            zrodla[identyfikator] = Source(
                id=identyfikator,
                type=str(metadane["source_type"]),
                name=str(metadane["source_name"]),
                location=str(metadane["location"]),
                chunk_count=1,
            )

    return sorted(zrodla.values(), key=lambda zrodlo: zrodlo.name.lower())


def delete_source(source_id: str, path: Path | None = None) -> int:
    """Usuwa z bazy wszystkie fragmenty jednego źródła.

    Args:
        source_id: Identyfikator źródła do usunięcia.
        path: Katalog bazy; None bierze wartość z konfiguracji.

    Returns:
        Liczba usuniętych fragmentów.

    Raises:
        KeyError: Gdy w bazie nie ma źródła o takim identyfikatorze.
            Rozróżnienie jest istotne: endpoint zwraca wtedy 404,
            a nie udaje, że usunięcie się udało.
    """
    kolekcja = get_collection(path)
    istniejace = kolekcja.get(where={"source_id": source_id}, include=[])
    identyfikatory = istniejace["ids"]

    if not identyfikatory:
        raise KeyError(source_id)

    kolekcja.delete(ids=identyfikatory)

    return len(identyfikatory)


def search(
    query: str,
    top_k: int | None = None,
    embed_fn: FunkcjaEmbeddingow | None = None,
    path: Path | None = None,
) -> list[SearchResult]:
    """Znajduje fragmenty najbardziej podobne do zapytania.

    Args:
        query: Pytanie albo fraza do wyszukania.
        top_k: Liczba zwracanych fragmentów; None bierze wartość
            z konfiguracji (TOP_K).
        embed_fn: Funkcja licząca embeddingi; None używa API OpenAI.
        path: Katalog bazy; None bierze wartość z konfiguracji.

    Returns:
        Fragmenty uporządkowane od najbardziej podobnego. Pusta baza
        daje pustą listę.

    Raises:
        ValueError: Gdy zapytanie jest puste albo top_k nie jest dodatnie.
    """
    if not query or not query.strip():
        raise ValueError("Zapytanie jest puste — nie ma czego szukać.")

    ile = top_k if top_k is not None else get_settings().top_k
    if ile <= 0:
        raise ValueError(f"top_k musi być dodatnie, podano: {ile}")

    kolekcja = get_collection(path)

    # ChromaDB zgłasza błąd, gdy poprosimy o więcej wyników, niż ma
    # fragmentów, więc przycinamy liczbę do rozmiaru kolekcji.
    liczba_fragmentow = kolekcja.count()
    if liczba_fragmentow == 0:
        return []
    ile = min(ile, liczba_fragmentow)

    licz_embeddingi = embed_fn if embed_fn is not None else embed_texts
    wektor_pytania = licz_embeddingi([query])[0]

    odpowiedz = kolekcja.query(
        query_embeddings=[wektor_pytania],
        n_results=ile,
        include=["documents", "metadatas", "distances"],
    )

    # ChromaDB zwraca wyniki dla listy zapytań, a my pytamy o jedno,
    # więc interesuje nas zawsze pierwszy element każdej listy.
    dokumenty = odpowiedz["documents"][0]
    metadane = odpowiedz["metadatas"][0]
    odleglosci = odpowiedz["distances"][0]

    wyniki: list[SearchResult] = []
    for tekst, meta, odleglosc in zip(dokumenty, metadane, odleglosci):
        numer_strony = meta.get("page_number")

        wyniki.append(
            SearchResult(
                text=tekst,
                source_id=str(meta["source_id"]),
                source_type=str(meta["source_type"]),
                source_name=str(meta["source_name"]),
                location=str(meta["location"]),
                page_number=int(numer_strony) if numer_strony is not None else None,
                start_char=int(meta["start_char"]),
                end_char=int(meta["end_char"]),
                chunk_index=int(meta["chunk_index"]),
                distance=float(odleglosc),
                # Dla miary kosinusowej odległość 0 znaczy identyczny
                # kierunek wektora, więc podobieństwo to 1 - odległość.
                similarity=1.0 - float(odleglosc),
            )
        )

    return wyniki


def _odtworz_tekst_strony(fragmenty: list[tuple[int, int, str]]) -> str:
    """Odtwarza tekst strony z jej fragmentów i ich przesunięć.

    Nie przechowujemy pełnego tekstu strony osobno — i nie musimy.
    Każdy fragment spełnia niezmiennik z Etapu 2:

        fragment.text == tekst_strony[start_char:end_char]

    a fragmenty pokrywają stronę w sposób ciągły (zakładka sprawia, że
    kolejny zaczyna się przed końcem poprzedniego). Wystarczy więc
    wstawić każdy fragment na jego miejsce w buforze. Odtworzony tekst
    jest **dokładnie** ten sam, względem którego liczone były
    przesunięcia — dlatego podświetlanie akapitu w Etapie 6 wskaże
    właściwe miejsce.

    Miejsca nieobjęte żadnym fragmentem wypełniamy spacją. Dotyczy to
    wyłącznie odstępów przyciętych na granicach cięcia — treść nie ginie.

    Args:
        fragmenty: Trójki (start_char, end_char, tekst) jednej strony.

    Returns:
        Odtworzony tekst strony.
    """
    if not fragmenty:
        return ""

    dlugosc = max(koniec for _, koniec, _ in fragmenty)
    bufor = [" "] * dlugosc

    for start, koniec, tekst in sorted(fragmenty):
        bufor[start:koniec] = list(tekst)

    return "".join(bufor)


def get_document(source_id: str, path: Path | None = None) -> Document:
    """Zwraca źródło wraz z treścią jego stron.

    Potrzebne czytnikowi z Etapu 5: prawa kolumna pokazuje stronę
    dokumentu, a tej treści nie ma w żadnym innym endpoincie.

    Args:
        source_id: Identyfikator źródła.
        path: Katalog bazy; None bierze wartość z konfiguracji.

    Returns:
        Dokument ze stronami w kolejności numerów. Strona internetowa
        ma jedną stronę o numerze None.

    Raises:
        KeyError: Gdy w bazie nie ma źródła o takim identyfikatorze.
    """
    zapis = get_collection(path).get(
        where={"source_id": source_id}, include=["documents", "metadatas"]
    )

    metadane = zapis["metadatas"] or []
    if not metadane:
        raise KeyError(source_id)

    dokumenty = zapis["documents"] or []

    # Grupujemy fragmenty po stronach. Klucz None dotyczy stron
    # internetowych, które nie mają stronicowania.
    strony: dict[int | None, list[tuple[int, int, str]]] = {}
    for meta, tekst in zip(metadane, dokumenty):
        numer_strony = meta.get("page_number")
        klucz = int(numer_strony) if numer_strony is not None else None
        strony.setdefault(klucz, []).append(
            (int(meta["start_char"]), int(meta["end_char"]), tekst)
        )

    pierwsze = metadane[0]

    return Document(
        id=source_id,
        type=str(pierwsze["source_type"]),
        name=str(pierwsze["source_name"]),
        location=str(pierwsze["location"]),
        pages=[
            DocumentPage(
                page_number=numer,
                text=_odtworz_tekst_strony(strony[numer]),
            )
            # None sortujemy jako 0, żeby strona internetowa (jedyna)
            # nie wywaliła porównania z liczbami.
            for numer in sorted(strony, key=lambda n: n if n is not None else 0)
        ],
    )

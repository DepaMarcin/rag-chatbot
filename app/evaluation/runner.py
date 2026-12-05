"""Przebieg zestawu testowego i trzy miary jakości (SPEC sekcja 6, Etap 8).

Skrypt przepuszcza cały zestaw przez tę samą drogę, którą idzie pytanie
z przeglądarki: wyszukanie fragmentów, odpowiedź modelu, weryfikacja
zdań. Różnica jest jedna — zamiast HTTP wołamy te same funkcje, które
woła endpoint `/chat`, bo przebieg ma działać bez uruchomionego serwera.

Trzy mierzone wielkości:

1. `accuracy` — udział odpowiedzi poprawnych. Ocenia je model, bo
   dosłowne porównanie tekstu nie zadziała (patrz judge.py).
2. `supported_share` — udział zdań potwierdzonych w źródłach, czyli
   wynik weryfikacji z Etapu 7, liczony po zdaniach wszystkich
   odpowiedzi razem.
3. `retrieval_hit` — udział pytań, przy których właściwy fragment
   znalazł się w pobranych wynikach. „Właściwy" znaczy: pochodzący
   ze wskazanego pliku i wskazanej strony.

Korpus jest indeksowany od nowa przy każdym przebiegu, w osobnym
katalogu. Inaczej zmiana wielkości fragmentu nie miałaby żadnego skutku
— fragmenty w bazie zostałyby takie, jakie były.
"""

import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.evaluation.dataset import TestQuestion, dokumenty_korpusu, wczytaj_zestaw
from app.evaluation.judge import Judgement, ocen_odpowiedz
from app.generation import llm, verifier
from app.generation.prompts import POTWIERDZONE
from app.ingestion.chunker import chunk_pdf_pages
from app.ingestion.pdf_loader import load_pdf
from app.retrieval import vector_store
from app.storage import policz_etykiety

KATALOG_INDEKSU = "ewaluacja"


@dataclass(frozen=True)
class Parametry:
    """Ustawienia, przy których liczony jest przebieg.

    Attributes:
        chunk_size: Długość fragmentu w znakach.
        chunk_overlap: Zakładka między sąsiednimi fragmentami.
        top_k: Liczba fragmentów pobieranych do odpowiedzi.
        embedding_model: Model liczący embeddingi.
        chat_model: Model piszący odpowiedzi.
        verify_model: Model weryfikujący i oceniający poprawność.
    """

    chunk_size: int
    chunk_overlap: int
    top_k: int
    embedding_model: str
    chat_model: str
    verify_model: str

    @classmethod
    def z_konfiguracji(cls, **zmiany) -> "Parametry":
        """Bierze wartości z .env i pozwala nadpisać wybrane.

        Args:
            zmiany: Pola do podmiany, np. top_k=3.

        Returns:
            Komplet parametrów przebiegu.
        """
        ustawienia = get_settings()
        pola = {
            "chunk_size": ustawienia.chunk_size,
            "chunk_overlap": ustawienia.chunk_overlap,
            "top_k": ustawienia.top_k,
            "embedding_model": ustawienia.openai_embedding_model,
            "chat_model": ustawienia.openai_chat_model,
            "verify_model": ustawienia.openai_verify_model,
        }
        pola.update({klucz: wartosc for klucz, wartosc in zmiany.items() if wartosc is not None})
        return cls(**pola)


@dataclass(frozen=True)
class WynikPytania:
    """Wynik jednego pytania z zestawu.

    Attributes:
        id: Identyfikator pytania.
        question: Treść pytania.
        answer: Odpowiedź, którą dała aplikacja.
        correct: Czy odpowiedź zgadza się ze wzorcem.
        judge_explanation: Uzasadnienie oceny poprawności.
        retrieval_hit: Czy właściwy fragment był wśród pobranych.
        retrieved: Opisy pobranych fragmentów, w kolejności podobieństwa.
        labels: Liczba zdań w podziale na etykiety weryfikacji.
        should_answer: False dla pytań spoza dokumentów. Panel jakości
            potrzebuje tego, żeby nie pokazywać „fragment nietrafiony"
            tam, gdzie właściwego fragmentu po prostu nie ma.
        error: Powód, dla którego pytanie się nie policzyło.
    """

    id: str
    question: str
    answer: str
    correct: bool
    judge_explanation: str
    retrieval_hit: bool
    retrieved: list[str] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)
    should_answer: bool = True
    error: str | None = None


@dataclass(frozen=True)
class Przebieg:
    """Wynik całego przebiegu zestawu.

    Attributes:
        timestamp: Czas zakończenia w ISO 8601, strefa UTC.
        parameters: Parametry, przy których policzono przebieg.
        questions: Liczba pytań w zestawie.
        accuracy: Udział odpowiedzi poprawnych.
        supported_share: Udział zdań potwierdzonych w źródłach.
        retrieval_hit: Udział pytań z trafionym fragmentem.
        sentences: Liczba ocenionych zdań we wszystkich odpowiedziach.
        errors: Liczba pytań, które się nie policzyły.
        results: Wyniki poszczególnych pytań.
    """

    timestamp: str
    parameters: dict
    questions: int
    accuracy: float
    supported_share: float
    retrieval_hit: float
    sentences: int
    errors: int
    results: list[dict] = field(default_factory=list)


def _opisz_fragment(wynik: vector_store.SearchResult) -> str:
    """Składa krótki opis pobranego fragmentu do wyniku przebiegu."""
    miejsce = (
        f", s. {wynik.page_number}" if wynik.page_number is not None else ""
    )
    return f"{wynik.source_name}{miejsce} ({wynik.similarity:.2f})"


def _czy_trafiono(
    pytanie: TestQuestion, wyniki: list[vector_store.SearchResult]
) -> bool:
    """Sprawdza, czy wskazany fragment znalazł się wśród pobranych.

    Pytania spoza dokumentów nie mają właściwego fragmentu, więc nie
    wchodzą do tej miary — liczy je `uruchom_zestaw` osobno.

    Args:
        pytanie: Pytanie z zestawu.
        wyniki: Fragmenty pobrane z bazy.

    Returns:
        True, gdy któryś fragment pochodzi ze wskazanego pliku i strony.
    """
    return any(
        wynik.source_name == pytanie.expected_source
        and wynik.page_number == pytanie.expected_page
        for wynik in wyniki
    )


def zindeksuj_korpus(
    parametry: Parametry, sciezka_indeksu: Path, dokumenty: list[Path] | None = None
) -> int:
    """Wczytuje dokumenty korpusu do świeżej bazy wektorowej.

    Args:
        parametry: Parametry przebiegu — stąd bierze się podział na
            fragmenty.
        sciezka_indeksu: Katalog bazy wektorowej dla tego przebiegu.
        dokumenty: Pliki PDF; None bierze korpus z repozytorium.

    Returns:
        Liczba fragmentów zapisanych w bazie.
    """
    pliki = dokumenty if dokumenty is not None else dokumenty_korpusu()
    zapisane = 0

    for plik in pliki:
        strony = load_pdf(plik)
        fragmenty = chunk_pdf_pages(
            strony,
            chunk_size=parametry.chunk_size,
            chunk_overlap=parametry.chunk_overlap,
        )
        zrodlo = vector_store.add_source(
            fragmenty,
            source_type="pdf",
            source_name=plik.name,
            location=plik.name,
            path=sciezka_indeksu,
        )
        zapisane += zrodlo.chunk_count

    return zapisane


def _policz_pytanie(
    pytanie: TestQuestion, parametry: Parametry, sciezka_indeksu: Path
) -> WynikPytania:
    """Przepuszcza jedno pytanie przez całą drogę i ocenia wynik.

    Args:
        pytanie: Pytanie z zestawu.
        parametry: Parametry przebiegu.
        sciezka_indeksu: Katalog bazy wektorowej przebiegu.

    Returns:
        Wynik pytania; przy błędzie pole `error` jest wypełnione,
        a pytanie liczy się jako niepoprawne.
    """
    try:
        wyniki = vector_store.search(
            pytanie.question, top_k=parametry.top_k, path=sciezka_indeksu
        )
        odpowiedz = llm.answer_question(
            pytanie.question, wyniki, model=parametry.chat_model
        )
        ocena_zdan = (
            verifier.verify_answer(
                odpowiedz.text, wyniki, model=parametry.verify_model
            )
            if odpowiedz.has_answer
            else None
        )
        werdykt: Judgement = ocen_odpowiedz(
            pytanie.question,
            pytanie.expected_answer,
            odpowiedz.text,
            should_answer=pytanie.should_answer,
            model=parametry.verify_model,
        )
    except ValueError as blad:
        return WynikPytania(
            id=pytanie.id,
            question=pytanie.question,
            answer="",
            correct=False,
            judge_explanation="",
            retrieval_hit=False,
            should_answer=pytanie.should_answer,
            error=str(blad),
        )

    etykiety = policz_etykiety(
        [zdanie.label for zdanie in ocena_zdan.sentences] if ocena_zdan else []
    )

    return WynikPytania(
        id=pytanie.id,
        question=pytanie.question,
        answer=odpowiedz.text,
        correct=werdykt.correct,
        judge_explanation=werdykt.explanation,
        retrieval_hit=_czy_trafiono(pytanie, wyniki),
        retrieved=[_opisz_fragment(wynik) for wynik in wyniki],
        labels=etykiety,
        should_answer=pytanie.should_answer,
    )


def uruchom_zestaw(
    parametry: Parametry | None = None,
    pytania: list[TestQuestion] | None = None,
    katalog_danych: Path | None = None,
    dokumenty: list[Path] | None = None,
    postep=None,
) -> Przebieg:
    """Przepuszcza cały zestaw przez aplikację i liczy trzy miary.

    Args:
        parametry: Parametry przebiegu; None bierze je z konfiguracji.
        pytania: Pytania; None bierze zestaw z repozytorium.
        katalog_danych: Katalog, w którym powstanie indeks przebiegu;
            None bierze CHROMA_PATH z konfiguracji.
        dokumenty: Pliki korpusu; None bierze katalog z repozytorium.
        postep: Opcjonalna funkcja wołana po każdym pytaniu, dostaje
            numer, liczbę pytań i wynik — do pokazania postępu w CLI.

    Returns:
        Wynik przebiegu wraz z wynikami poszczególnych pytań.
    """
    uzyte = parametry if parametry is not None else Parametry.z_konfiguracji()
    zestaw = pytania if pytania is not None else wczytaj_zestaw()
    katalog = (
        katalog_danych
        if katalog_danych is not None
        else Path(get_settings().chroma_path)
    )

    znacznik = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    sciezka_indeksu = katalog / KATALOG_INDEKSU / znacznik

    try:
        zindeksuj_korpus(uzyte, sciezka_indeksu, dokumenty)

        wyniki: list[WynikPytania] = []
        for numer, pytanie in enumerate(zestaw, start=1):
            wynik = _policz_pytanie(pytanie, uzyte, sciezka_indeksu)
            wyniki.append(wynik)
            if postep is not None:
                postep(numer, len(zestaw), wynik)
    finally:
        vector_store.zamknij_klienta(sciezka_indeksu)
        shutil.rmtree(sciezka_indeksu, ignore_errors=True)

    do_wyszukiwania = [
        (pytanie, wynik)
        for pytanie, wynik in zip(zestaw, wyniki, strict=True)
        if pytanie.should_answer
    ]
    trafione = sum(1 for _, wynik in do_wyszukiwania if wynik.retrieval_hit)
    potwierdzone = sum(wynik.labels.get(POTWIERDZONE, 0) for wynik in wyniki)
    zdania = sum(sum(wynik.labels.values()) for wynik in wyniki)

    return Przebieg(
        timestamp=datetime.now(timezone.utc).isoformat(),
        parameters=asdict(uzyte),
        questions=len(zestaw),
        accuracy=sum(1 for wynik in wyniki if wynik.correct) / len(zestaw),
        supported_share=(potwierdzone / zdania) if zdania else 0.0,
        retrieval_hit=(trafione / len(do_wyszukiwania)) if do_wyszukiwania else 0.0,
        sentences=zdania,
        errors=sum(1 for wynik in wyniki if wynik.error),
        results=[asdict(wynik) for wynik in wyniki],
    )

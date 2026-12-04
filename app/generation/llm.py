"""Wywołanie modelu językowego i złożenie odpowiedzi z przypisami.

Moduł robi trzy rzeczy: wysyła fragmenty i pytanie do modelu, odczytuje
z odpowiedzi numery przypisów i rozpoznaje przypadek braku odpowiedzi
w źródłach.

Przypisy są odczytywane z tekstu, a nie zgadywane: model wstawia numery
w nawiasach kwadratowych, a kod wyłuskuje je wyrażeniem regularnym
i odrzuca numery wskazujące fragmenty, których nie było. Dzięki temu
lista źródeł pod odpowiedzią opisuje to, co model faktycznie zacytował,
a nie wszystko, co zostało pobrane z bazy.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from openai import OpenAIError

from app.config import get_settings
from app.generation.prompts import BRAK_INFORMACJI, build_messages
from app.openai_client import get_client
from app.retrieval.vector_store import SearchResult

# Wzorzec przypisu: numer w nawiasie kwadratowym, np. [1] albo [12].
WZORZEC_PRZYPISU = re.compile(r"\[(\d{1,3})\]")


@dataclass(frozen=True)
class Answer:
    """Odpowiedź modelu wraz z informacją o jej pochodzeniu.

    Attributes:
        text: Treść odpowiedzi, z numerami przypisów w nawiasach.
        cited_fragments: Numery zacytowanych fragmentów (od 1),
            w kolejności pierwszego wystąpienia w odpowiedzi.
        has_answer: False, gdy model stwierdził, że w źródłach nie ma
            odpowiedzi. Interfejs wyróżnia wtedy odpowiedź, a zestaw
            testowy z Etapu 8 potrafi takie przypadki policzyć.
        model: Nazwa użytego modelu — potrzebna, bo Etap 8 porównuje
            przebiegi między modelami.
        prompt_tokens: Tokeny wysłane do modelu; 0, gdy nie wołano API.
        completion_tokens: Tokeny wygenerowane przez model.
    """

    text: str
    cited_fragments: list[int] = field(default_factory=list)
    has_answer: bool = True
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


def parse_citations(tekst: str, liczba_fragmentow: int) -> list[int]:
    """Wyłuskuje z odpowiedzi numery zacytowanych fragmentów.

    Numery poza zakresem są odrzucane. To nie teoretyczna ostrożność:
    model, który zacytuje fragment [7] przy pięciu podanych, wskazałby
    źródło, którego nie widział — a interfejs otwierałby wtedy
    nieistniejący przypis.

    Args:
        tekst: Treść odpowiedzi modelu.
        liczba_fragmentow: Ile fragmentów podano w prompcie.

    Returns:
        Numery fragmentów bez powtórzeń, w kolejności pierwszego
        wystąpienia w tekście.
    """
    numery: list[int] = []

    for dopasowanie in WZORZEC_PRZYPISU.finditer(tekst):
        numer = int(dopasowanie.group(1))

        if 1 <= numer <= liczba_fragmentow and numer not in numery:
            numery.append(numer)

    return numery


def _czy_brak_odpowiedzi(tekst: str) -> bool:
    """Rozpoznaje, czy model stwierdził brak odpowiedzi w źródłach.

    Porównujemy po fragmencie zdania, a nie po pełnej równości, bo model
    potrafi dodać kropkę, cudzysłów albo spację na końcu.

    Args:
        tekst: Treść odpowiedzi modelu.

    Returns:
        True, gdy odpowiedź jest komunikatem o braku informacji.
    """
    rdzen = BRAK_INFORMACJI.rstrip(".").casefold()

    return rdzen in tekst.casefold()


def answer_question(
    question: str,
    results: Sequence[SearchResult],
    model: str | None = None,
) -> Answer:
    """Pyta model o odpowiedź na podstawie znalezionych fragmentów.

    Gdy lista fragmentów jest pusta, zwraca komunikat o braku informacji
    **bez wywołania API**. To nie optymalizacja na siłę: pytanie bez
    materiału nie ma na czym się oprzeć, więc wywołanie modelu byłoby
    zapłatą za zgadywanie.

    Args:
        question: Pytanie użytkownika.
        results: Fragmenty z bazy wektorowej, w kolejności podobieństwa.
        model: Nazwa modelu; None bierze wartość z konfiguracji
            (OPENAI_CHAT_MODEL).

    Returns:
        Odpowiedź wraz z numerami zacytowanych fragmentów.

    Raises:
        ValueError: Gdy pytanie jest puste, brakuje klucza API albo API
            zwróciło błąd.
    """
    if not question or not question.strip():
        raise ValueError("Pytanie jest puste.")

    nazwa_modelu = model if model is not None else get_settings().openai_chat_model

    if not results:
        return Answer(
            text=BRAK_INFORMACJI,
            cited_fragments=[],
            has_answer=False,
            model=nazwa_modelu,
        )

    try:
        odpowiedz = get_client().chat.completions.create(
            model=nazwa_modelu,
            messages=build_messages(question, results),
            # Celowo nie przekazujemy temperature. Model gpt-6.2-sol
            # odrzuca temperature=0 ("Only the default (1) value is
            # supported"), a podanie wartości domyślnej nic nie zmienia.
            # Skutek: odpowiedzi nie są w pełni powtarzalne — ma to
            # znaczenie przy porównywaniu przebiegów w Etapie 8.
        )
    except OpenAIError as blad:
        raise ValueError(
            f"API OpenAI odrzuciło żądanie odpowiedzi "
            f"(model {nazwa_modelu}): {blad}"
        ) from blad

    tresc = (odpowiedz.choices[0].message.content or "").strip()

    if not tresc:
        raise ValueError(
            f"Model {nazwa_modelu} zwrócił pustą odpowiedź."
        )

    zuzycie = odpowiedz.usage

    return Answer(
        text=tresc,
        cited_fragments=parse_citations(tresc, len(results)),
        has_answer=not _czy_brak_odpowiedzi(tresc),
        model=nazwa_modelu,
        prompt_tokens=getattr(zuzycie, "prompt_tokens", 0) or 0,
        completion_tokens=getattr(zuzycie, "completion_tokens", 0) or 0,
    )

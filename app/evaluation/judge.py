"""Ocena poprawności odpowiedzi modelem (SPEC sekcja 6, Etap 8).

Pierwsza z trzech mierzonych wielkości to „udział odpowiedzi
poprawnych". Porównanie dosłowne tekstu nie zadziała: model nie przyjmuje
`temperature=0` (patrz llm.py), więc to samo pytanie dwa razy daje inne
sformułowanie tej samej treści. Dlatego poprawność ocenia model —
`gpt-6-luna`, ten sam, który w Etapie 7 weryfikuje zdania. SPEC sekcja 3
przewiduje go wprost do „przebiegów zestawu testowego z etapu 8".

Pytania spoza dokumentów są oceniane bez modelu. Poprawną odpowiedzią
jest wtedy dokładnie stałe zdanie `prompts.BRAK_INFORMACJI`, a to kod
rozpoznaje sam — taniej i bez miejsca na wątpliwość.
"""

import json
from dataclasses import dataclass

from openai import OpenAIError

from app.config import get_settings
from app.generation.prompts import BRAK_INFORMACJI
from app.openai_client import get_client

SYSTEM_PROMPT_OCENY = """\
Oceniasz, czy odpowiedź systemu zgadza się z odpowiedzią wzorcową.

Liczy się treść, nie sformułowanie. Inna kolejność zdań, parafraza, \
dodatkowy numer przypisu w nawiasie kwadratowym ani dopisany kontekst \
nie są błędem.

Odpowiedź jest BŁĘDNA, gdy: podaje inną liczbę, datę albo nazwę niż \
wzorzec; pomija którąś z wielkości wymienionych we wzorcu; albo mówi, \
że nie zna odpowiedzi, podczas gdy wzorzec ją podaje.

Odpowiadasz wyłącznie obiektem JSON:
{"poprawna": true albo false, "uzasadnienie": "jedno krótkie zdanie"}\
"""


@dataclass(frozen=True)
class Judgement:
    """Wynik oceny jednej odpowiedzi.

    Attributes:
        correct: True, gdy odpowiedź zgadza się ze wzorcem.
        explanation: Krótkie uzasadnienie oceny.
        model: Nazwa modelu oceniającego; pusta, gdy ocenił kod.
    """

    correct: bool
    explanation: str
    model: str = ""


def _czy_zdanie_o_braku(odpowiedz: str) -> bool:
    """Sprawdza, czy odpowiedź to stałe zdanie o braku informacji."""
    return odpowiedz.strip().casefold().rstrip(".") == (
        BRAK_INFORMACJI.casefold().rstrip(".")
    )


def ocen_odpowiedz(
    pytanie: str,
    oczekiwana: str,
    otrzymana: str,
    should_answer: bool = True,
    model: str | None = None,
) -> Judgement:
    """Ocenia, czy odpowiedź jest poprawna względem wzorca.

    Args:
        pytanie: Zadane pytanie.
        oczekiwana: Odpowiedź wzorcowa z zestawu.
        otrzymana: Odpowiedź, którą dała aplikacja.
        should_answer: False dla pytań spoza dokumentów.
        model: Nazwa modelu oceniającego; None bierze wartość
            z konfiguracji (OPENAI_VERIFY_MODEL).

    Returns:
        Ocena wraz z krótkim uzasadnieniem.

    Raises:
        ValueError: Gdy brakuje klucza API, API zwróciło błąd albo
            model odpowiedział czymś, co nie jest oczekiwanym JSON-em.
    """
    if not should_answer:
        trafione = _czy_zdanie_o_braku(otrzymana)
        return Judgement(
            correct=trafione,
            explanation=(
                "Aplikacja powiedziała wprost, że nie zna odpowiedzi."
                if trafione
                else "Aplikacja odpowiedziała na pytanie spoza dokumentów."
            ),
        )

    nazwa_modelu = (
        model if model is not None else get_settings().openai_verify_model
    )

    tresc_pytania = (
        f"PYTANIE:\n{pytanie}\n\n"
        f"ODPOWIEDŹ WZORCOWA:\n{oczekiwana}\n\n"
        f"ODPOWIEDŹ SYSTEMU:\n{otrzymana}"
    )

    try:
        odpowiedz = get_client().chat.completions.create(
            model=nazwa_modelu,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT_OCENY},
                {"role": "user", "content": tresc_pytania},
            ],
            response_format={"type": "json_object"},
        )
    except OpenAIError as blad:
        raise ValueError(
            f"API OpenAI odrzuciło żądanie oceny (model {nazwa_modelu}): {blad}"
        ) from blad

    tresc = (odpowiedz.choices[0].message.content or "").strip()
    if not tresc:
        raise ValueError(f"Model {nazwa_modelu} zwrócił pustą ocenę.")

    try:
        dane = json.loads(tresc)
    except json.JSONDecodeError as blad:
        raise ValueError(
            f"Model oceniający nie zwrócił poprawnego JSON-a: {blad}"
        ) from blad

    if not isinstance(dane, dict) or "poprawna" not in dane:
        raise ValueError("Model oceniający zwrócił JSON bez pola „poprawna”.")

    return Judgement(
        correct=bool(dane["poprawna"]),
        explanation=str(dane.get("uzasadnienie", "")).strip(),
        model=nazwa_modelu,
    )

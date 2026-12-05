"""Weryfikacja odpowiedzi: drugie przejście modelem (SPEC sekcja 6, Etap 7).

Po wygenerowaniu odpowiedzi osobne wywołanie modelu dzieli ją na zdania
i dla każdego ocenia, czy pobrane fragmenty je potwierdzają. Wynik to
jedna z trzech etykiet z `prompts.ETYKIETY`.

Dlaczego osobne wywołanie, a nie jeden prompt razem z odpowiadaniem:
model oceniający własną świeżo napisaną odpowiedź w tej samej rozmowie
broni jej. Tutaj dostaje tekst bez informacji, że sam go napisał, i inny
model (OPENAI_VERIFY_MODEL) — ocena jest przez to bardziej bezstronna.

Zdania wracają od modelu jako tekst, ale interfejs musi je wyróżnić
w miejscu, gdzie stoją w odpowiedzi. Dlatego każde zwrócone zdanie jest
odszukiwane w oryginale i dostaje przesunięcia znakowe. Gdy model mimo
instrukcji przepisze zdanie niedokładnie, przesunięcia zostają puste:
zdanie nadal jest oceniane i widoczne na liście, tylko nie da się go
podświetlić w tekście.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from openai import OpenAIError

from app.config import get_settings
from app.generation.prompts import (
    BEZ_POTWIERDZENIA,
    ETYKIETY,
    POTWIERDZONE,
    build_verification_messages,
)
from app.openai_client import get_client
from app.retrieval.vector_store import SearchResult


@dataclass(frozen=True)
class SentenceVerdict:
    """Ocena jednego zdania odpowiedzi.

    Attributes:
        sentence: Zdanie tak, jak zwrócił je model weryfikujący.
        label: Jedna z etykiet z `prompts.ETYKIETY`.
        explanation: Krótkie uzasadnienie oceny, po polsku.
        start_char: Początek zdania w tekście odpowiedzi; None, gdy
            zdania nie udało się odnaleźć w oryginale.
        end_char: Koniec zdania w tekście odpowiedzi; None jak wyżej.
    """

    sentence: str
    label: str
    explanation: str
    start_char: int | None = None
    end_char: int | None = None


@dataclass(frozen=True)
class Verification:
    """Wynik weryfikacji całej odpowiedzi.

    Attributes:
        sentences: Oceny kolejnych zdań odpowiedzi.
        model: Nazwa modelu, który oceniał.
        unsupported: Liczba zdań bez potwierdzenia w źródłach.
        prompt_tokens: Tokeny wejściowe drugiego wywołania.
        completion_tokens: Tokeny wyjściowe drugiego wywołania.
    """

    sentences: list[SentenceVerdict]
    model: str
    unsupported: int
    prompt_tokens: int = 0
    completion_tokens: int = 0


def _odczytaj_zdania(tresc: str) -> list[dict[str, str]]:
    """Wyciąga listę ocen z odpowiedzi modelu w formacie JSON.

    Args:
        tresc: Surowa treść odpowiedzi modelu weryfikującego.

    Returns:
        Lista słowników opisujących kolejne zdania.

    Raises:
        ValueError: Gdy treść nie jest obiektem JSON z listą „zdania".
    """
    try:
        dane = json.loads(tresc)
    except json.JSONDecodeError as blad:
        raise ValueError(
            f"Model weryfikujący nie zwrócił poprawnego JSON-a: {blad}"
        ) from blad

    if not isinstance(dane, dict) or not isinstance(dane.get("zdania"), list):
        raise ValueError(
            "Model weryfikujący zwrócił JSON bez listy zdań."
        )

    return [pozycja for pozycja in dane["zdania"] if isinstance(pozycja, dict)]


def _popraw_etykiete(etykieta: object) -> str:
    """Sprowadza ocenę modelu do jednej z trzech dozwolonych etykiet.

    Nieznana etykieta jest traktowana jak brak potwierdzenia, a nie jak
    potwierdzenie: przy wątpliwości wolimy oznaczyć zdanie do sprawdzenia
    niż przepuścić je po cichu.

    Args:
        etykieta: Wartość pola „ocena" z odpowiedzi modelu.

    Returns:
        Etykieta z `prompts.ETYKIETY`.
    """
    if isinstance(etykieta, str) and etykieta.strip() in ETYKIETY:
        return etykieta.strip()
    return BEZ_POTWIERDZENIA


def _dopasuj_zdania(
    odpowiedz: str, zdania: Sequence[dict[str, str]]
) -> list[SentenceVerdict]:
    """Odnajduje zwrócone zdania w tekście odpowiedzi i nadaje im pozycje.

    Szukanie idzie od początku do końca, każde kolejne zdanie od miejsca,
    w którym skończyło się poprzednie. Dzięki temu dwa identyczne zdania
    w jednej odpowiedzi dostają różne pozycje, a nie tę samą.

    Args:
        odpowiedz: Pełna treść odpowiedzi.
        zdania: Oceny zwrócone przez model.

    Returns:
        Oceny z przesunięciami znakowymi tam, gdzie udało się dopasować.
    """
    wynik: list[SentenceVerdict] = []
    kursor = 0

    for pozycja in zdania:
        zdanie = str(pozycja.get("zdanie", "")).strip()
        if not zdanie:
            continue

        start = odpowiedz.find(zdanie, kursor)
        if start == -1:
            # Druga próba od początku: model mógł zmienić kolejność zdań.
            start = odpowiedz.find(zdanie)
        koniec = start + len(zdanie) if start != -1 else None
        if koniec is not None:
            kursor = koniec

        wynik.append(
            SentenceVerdict(
                sentence=zdanie,
                label=_popraw_etykiete(pozycja.get("ocena")),
                explanation=str(pozycja.get("uzasadnienie", "")).strip(),
                start_char=start if start != -1 else None,
                end_char=koniec,
            )
        )

    return wynik


def verify_answer(
    answer: str,
    results: Sequence[SearchResult],
    model: str | None = None,
) -> Verification:
    """Ocenia każde zdanie odpowiedzi względem pobranych fragmentów.

    Przy pustej liście fragmentów nie ma czego porównywać, więc nie
    wołamy API — cała odpowiedź jest wtedy bez potwierdzenia z definicji,
    ale i tak powstała bez źródeł, więc zwracamy pustą weryfikację.

    Args:
        answer: Treść odpowiedzi do sprawdzenia.
        results: Te same fragmenty, które dostał model odpowiadający.
        model: Nazwa modelu; None bierze wartość z konfiguracji
            (OPENAI_VERIFY_MODEL).

    Returns:
        Oceny kolejnych zdań wraz z liczbą zdań bez potwierdzenia.

    Raises:
        ValueError: Gdy brakuje klucza API, API zwróciło błąd albo model
            odpowiedział czymś, co nie jest oczekiwanym JSON-em.
    """
    nazwa_modelu = (
        model if model is not None else get_settings().openai_verify_model
    )

    if not answer.strip() or not results:
        return Verification(sentences=[], model=nazwa_modelu, unsupported=0)

    try:
        odpowiedz = get_client().chat.completions.create(
            model=nazwa_modelu,
            messages=build_verification_messages(answer, results),
            # Wymuszony JSON: sprawdzone na gpt-6-luna, model przyjmuje
            # ten parametr. Bez niego też zwraca JSON, ale wtedy zależy
            # to wyłącznie od instrukcji.
            response_format={"type": "json_object"},
        )
    except OpenAIError as blad:
        raise ValueError(
            f"API OpenAI odrzuciło żądanie weryfikacji "
            f"(model {nazwa_modelu}): {blad}"
        ) from blad

    tresc = (odpowiedz.choices[0].message.content or "").strip()
    if not tresc:
        raise ValueError(f"Model {nazwa_modelu} zwrócił pustą weryfikację.")

    oceny = _dopasuj_zdania(answer, _odczytaj_zdania(tresc))
    zuzycie = getattr(odpowiedz, "usage", None)

    return Verification(
        sentences=oceny,
        model=nazwa_modelu,
        unsupported=sum(1 for ocena in oceny if ocena.label != POTWIERDZONE),
        prompt_tokens=getattr(zuzycie, "prompt_tokens", 0) or 0,
        completion_tokens=getattr(zuzycie, "completion_tokens", 0) or 0,
    )

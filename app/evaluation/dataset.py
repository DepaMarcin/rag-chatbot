"""Wczytywanie zestawu pytań testowych (SPEC sekcja 6, Etap 8).

Zestaw leży w `evaluation/zestaw.json`, a dokumenty, których dotyczy,
w `evaluation/dokumenty/`. Oba katalogi są wersjonowane, więc przebieg
da się powtórzyć na czystym klonie repozytorium i porównać wyniki
między maszynami.

Każde pytanie niesie trzy rzeczy, po jednej na każdą mierzoną wielkość:
oczekiwaną odpowiedź (poprawność), wskazanie źródła i strony
(skuteczność wyszukiwania) oraz znacznik `should_answer` — czy odpowiedź
w ogóle powinna powstać, czy aplikacja ma powiedzieć, że nie wie.
"""

import json
from dataclasses import dataclass
from pathlib import Path

KATALOG_EWALUACJI = Path(__file__).resolve().parents[2] / "evaluation"
SCIEZKA_ZESTAWU = KATALOG_EWALUACJI / "zestaw.json"
KATALOG_DOKUMENTOW = KATALOG_EWALUACJI / "dokumenty"


@dataclass(frozen=True)
class TestQuestion:
    """Jedno pytanie zestawu testowego.

    Attributes:
        id: Krótki identyfikator, stały między przebiegami.
        question: Pytanie zadawane aplikacji.
        expected_answer: Oczekiwana treść odpowiedzi; pusta, gdy
            odpowiedź nie powinna powstać.
        expected_source: Nazwa pliku, w którym stoi odpowiedź.
        expected_page: Numer strony tego pliku.
        should_answer: False dla pytań spoza dokumentów — wtedy
            poprawną odpowiedzią jest zdanie o braku informacji.
    """

    id: str
    question: str
    expected_answer: str
    expected_source: str | None
    expected_page: int | None
    should_answer: bool


def wczytaj_zestaw(path: Path | None = None) -> list[TestQuestion]:
    """Wczytuje i sprawdza zestaw pytań testowych.

    Args:
        path: Ścieżka pliku JSON; None bierze zestaw z repozytorium.

    Returns:
        Pytania w kolejności z pliku.

    Raises:
        ValueError: Gdy pliku nie ma, nie da się go sparsować, nie
            zawiera listy pytań albo pytania mają powtórzone
            identyfikatory lub brakujące pola.
    """
    plik = path if path is not None else SCIEZKA_ZESTAWU

    if not plik.exists():
        raise ValueError(f"Nie ma pliku z zestawem testowym: {plik}")

    try:
        dane = json.loads(plik.read_text(encoding="utf-8"))
    except json.JSONDecodeError as blad:
        raise ValueError(f"Zestaw testowy nie jest poprawnym JSON-em: {blad}") from blad

    if not isinstance(dane, dict) or not isinstance(dane.get("pytania"), list):
        raise ValueError("Zestaw testowy musi być obiektem z listą „pytania”.")

    pytania: list[TestQuestion] = []
    widziane: set[str] = set()

    for numer, pozycja in enumerate(dane["pytania"], start=1):
        if not isinstance(pozycja, dict):
            raise ValueError(f"Pozycja {numer} zestawu nie jest obiektem.")

        ident = str(pozycja.get("id", "")).strip()
        pytanie = str(pozycja.get("question", "")).strip()
        if not ident or not pytanie:
            raise ValueError(
                f"Pozycja {numer} zestawu nie ma identyfikatora albo pytania."
            )
        if ident in widziane:
            raise ValueError(f"Identyfikator „{ident}” powtarza się w zestawie.")
        widziane.add(ident)

        odpowiada = bool(pozycja.get("should_answer", True))
        oczekiwana = str(pozycja.get("expected_answer", "")).strip()
        if odpowiada and not oczekiwana:
            raise ValueError(
                f"Pytanie „{ident}” ma odpowiadać, ale nie podaje oczekiwanej "
                f"odpowiedzi."
            )

        pytania.append(
            TestQuestion(
                id=ident,
                question=pytanie,
                expected_answer=oczekiwana,
                expected_source=pozycja.get("expected_source"),
                expected_page=pozycja.get("expected_page"),
                should_answer=odpowiada,
            )
        )

    if not pytania:
        raise ValueError("Zestaw testowy jest pusty.")

    return pytania


def dokumenty_korpusu(path: Path | None = None) -> list[Path]:
    """Zwraca pliki PDF, na których stoi zestaw testowy.

    Args:
        path: Katalog dokumentów; None bierze katalog z repozytorium.

    Returns:
        Ścieżki plików PDF, posortowane po nazwie.

    Raises:
        ValueError: Gdy katalog nie istnieje albo nie ma w nim PDF-ów.
    """
    katalog = path if path is not None else KATALOG_DOKUMENTOW

    if not katalog.is_dir():
        raise ValueError(f"Nie ma katalogu z dokumentami korpusu: {katalog}")

    pliki = sorted(katalog.glob("*.pdf"))
    if not pliki:
        raise ValueError(
            f"Katalog {katalog} nie zawiera plików PDF. Zbuduj korpus: "
            f"python evaluation/zbuduj_dokumenty.py"
        )

    return pliki

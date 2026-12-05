"""Zapis ocenionych odpowiedzi na dysk (SPEC sekcja 6, Etap 7).

„Ocena jest zapisywana razem z odpowiedzią, żeby można było liczyć jej
statystyki" — stąd ten moduł. Format to JSON Lines: jeden wiersz na
odpowiedź, dopisywany na końcu pliku. Wybór jest świadomy:

- dopisanie wiersza nie wymaga czytania i przepisywania całego pliku,
- uszkodzony wiersz psuje jeden zapis, a nie całą historię,
- plik da się przejrzeć zwykłym edytorem, co w projekcie edukacyjnym
  liczy się bardziej niż wydajność zapytań.

Plik leży w katalogu bazy wektorowej (CHROMA_PATH), bo to jedyny
katalog danych, jaki projekt ma skonfigurowany. SPEC sekcja 11 mówi
wprost, że lista zmiennych środowiskowych jest kompletna, więc osobnej
zmiennej na ścieżkę tego pliku nie zakładamy.
"""

import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.generation.prompts import ETYKIETY, POTWIERDZONE

NAZWA_PLIKU = "oceny.jsonl"
NAZWA_PLIKU_PRZEBIEGOW = "przebiegi.jsonl"


@dataclass(frozen=True)
class ZapisOdpowiedzi:
    """Jedna odpowiedź wraz z oceną i parametrami, przy których powstała.

    Parametry wyszukiwania są zapisywane razem z wynikiem, bo Etap 8
    porównuje przebiegi „przy parametrach, przy których je uzyskano".
    Bez nich zapis mówiłby, jak było, ale nie — dlaczego.

    Attributes:
        timestamp: Czas zapisu w formacie ISO 8601, strefa UTC.
        question: Zadane pytanie.
        answer: Treść odpowiedzi.
        has_answer: False, gdy model stwierdził brak odpowiedzi.
        chat_model: Model, który napisał odpowiedź.
        verify_model: Model, który ją ocenił.
        fragment_count: Liczba fragmentów pobranych z bazy.
        cited_count: Liczba fragmentów zacytowanych w odpowiedzi.
        labels: Liczba zdań w podziale na etykiety oceny.
        chunk_size: Długość fragmentu przy tym przebiegu.
        chunk_overlap: Zakładka przy tym przebiegu.
        top_k: Liczba pobieranych fragmentów przy tym przebiegu.
        embedding_model: Model embeddingów przy tym przebiegu.
    """

    timestamp: str
    question: str
    answer: str
    has_answer: bool
    chat_model: str
    verify_model: str
    fragment_count: int
    cited_count: int
    labels: dict[str, int] = field(default_factory=dict)
    chunk_size: int = 0
    chunk_overlap: int = 0
    top_k: int = 0
    embedding_model: str = ""


def sciezka_pliku(path: Path | None = None) -> Path:
    """Zwraca ścieżkę pliku z ocenami.

    Args:
        path: Katalog danych; None bierze CHROMA_PATH z konfiguracji.

    Returns:
        Ścieżka do pliku JSON Lines.
    """
    katalog = path if path is not None else get_settings().chroma_path
    return Path(katalog) / NAZWA_PLIKU


def policz_etykiety(etykiety: list[str]) -> dict[str, int]:
    """Zlicza etykiety zdań, wypełniając zerami te, których nie ma.

    Komplet trzech kluczy upraszcza statystyki i wykres w Etapie 8:
    nie trzeba nigdzie sprawdzać, czy klucz istnieje.

    Args:
        etykiety: Etykiety kolejnych zdań odpowiedzi.

    Returns:
        Słownik etykieta → liczba zdań, zawsze z trzema kluczami.
    """
    licznik = Counter(etykiety)
    return {etykieta: licznik.get(etykieta, 0) for etykieta in ETYKIETY}


def sciezka_przebiegow(path: Path | None = None) -> Path:
    """Zwraca ścieżkę pliku z przebiegami zestawu testowego (Etap 8).

    Args:
        path: Katalog danych; None bierze CHROMA_PATH z konfiguracji.

    Returns:
        Ścieżka do pliku JSON Lines z przebiegami.
    """
    katalog = path if path is not None else get_settings().chroma_path
    return Path(katalog) / NAZWA_PLIKU_PRZEBIEGOW


def _dopisz(plik: Path, dane: dict) -> Path:
    """Dopisuje jeden obiekt JSON na końcu pliku.

    Args:
        plik: Ścieżka pliku JSON Lines.
        dane: Obiekt do zapisania.

    Returns:
        Ścieżka pliku, do którego dopisano wiersz.
    """
    plik.parent.mkdir(parents=True, exist_ok=True)
    with plik.open("a", encoding="utf-8") as uchwyt:
        uchwyt.write(json.dumps(dane, ensure_ascii=False) + "\n")
    return plik


def _czytaj(plik: Path) -> list[dict]:
    """Czyta plik JSON Lines, pomijając wiersze uszkodzone.

    Args:
        plik: Ścieżka pliku JSON Lines.

    Returns:
        Lista obiektów w kolejności dopisania; pusta, gdy pliku nie ma.
    """
    if not plik.exists():
        return []

    zapisy: list[dict] = []
    for wiersz in plik.read_text(encoding="utf-8").splitlines():
        if not wiersz.strip():
            continue
        try:
            dane = json.loads(wiersz)
        except json.JSONDecodeError:
            # Przerwany zapis psuje jeden wiersz, nie całą historię.
            continue
        if isinstance(dane, dict):
            zapisy.append(dane)

    return zapisy


def zapisz_przebieg(przebieg: dict, path: Path | None = None) -> Path:
    """Dopisuje wynik przebiegu zestawu testowego.

    Args:
        przebieg: Wynik przebiegu wraz z parametrami i miarami.
        path: Katalog danych; None bierze CHROMA_PATH z konfiguracji.

    Returns:
        Ścieżka pliku, do którego dopisano wiersz.
    """
    return _dopisz(sciezka_przebiegow(path), przebieg)


def wczytaj_przebiegi(path: Path | None = None) -> list[dict]:
    """Wczytuje wszystkie przebiegi zestawu testowego.

    Args:
        path: Katalog danych; None bierze CHROMA_PATH z konfiguracji.

    Returns:
        Przebiegi w kolejności dopisania; pusta lista, gdy pliku nie ma.
    """
    return _czytaj(sciezka_przebiegow(path))


def zapisz(zapis: ZapisOdpowiedzi, path: Path | None = None) -> Path:
    """Dopisuje jeden zapis na końcu pliku.

    Katalog jest zakładany, jeśli go nie ma — przy pierwszym pytaniu
    przed dodaniem jakiegokolwiek źródła baza wektorowa mogła jeszcze
    nie powstać.

    Args:
        zapis: Odpowiedź wraz z oceną.
        path: Katalog danych; None bierze CHROMA_PATH z konfiguracji.

    Returns:
        Ścieżka pliku, do którego dopisano wiersz.
    """
    return _dopisz(sciezka_pliku(path), asdict(zapis))


def wczytaj(path: Path | None = None) -> list[dict]:
    """Wczytuje wszystkie zapisy, pomijając wiersze uszkodzone.

    Args:
        path: Katalog danych; None bierze CHROMA_PATH z konfiguracji.

    Returns:
        Lista zapisów w kolejności dopisania; pusta, gdy pliku nie ma.
    """
    return _czytaj(sciezka_pliku(path))


def statystyki(path: Path | None = None) -> dict:
    """Liczy statystyki zapisanych ocen.

    Udział zdań potwierdzonych jest liczony po zdaniach, a nie po
    odpowiedziach: długa odpowiedź z jednym zdaniem bez pokrycia waży
    inaczej niż krótka, w której to samo zdanie jest jedyne.

    Args:
        path: Katalog danych; None bierze CHROMA_PATH z konfiguracji.

    Returns:
        Liczba odpowiedzi, liczba zdań z podziałem na etykiety, udział
        zdań potwierdzonych i liczba odpowiedzi z choć jednym zdaniem
        bez pełnego pokrycia.
    """
    zapisy = wczytaj(path)
    etykiety = {etykieta: 0 for etykieta in ETYKIETY}
    z_zastrzezeniami = 0

    for zapis in zapisy:
        policzone = zapis.get("labels") or {}
        for etykieta in ETYKIETY:
            etykiety[etykieta] += int(policzone.get(etykieta, 0) or 0)
        if any(
            int(policzone.get(etykieta, 0) or 0) > 0
            for etykieta in ETYKIETY
            if etykieta != POTWIERDZONE
        ):
            z_zastrzezeniami += 1

    zdan = sum(etykiety.values())

    return {
        "answers": len(zapisy),
        "sentences": zdan,
        "labels": etykiety,
        "supported_share": (etykiety[POTWIERDZONE] / zdan) if zdan else 0.0,
        "answers_with_issues": z_zastrzezeniami,
    }

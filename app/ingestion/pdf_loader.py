"""Wczytywanie tekstu z plików PDF.

Moduł ma jedno zadanie: zamienić PDF na listę stron z tekstem. Nie dzieli
tekstu na fragmenty (to robi chunker.py) i nie liczy embeddingów. Numer
strony zachowujemy, bo jest częścią metadanych cytowania (SPEC sekcja 4).
"""

import io
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader


@dataclass(frozen=True)
class PdfPage:
    """Jedna strona dokumentu PDF.

    Attributes:
        page_number: Numer strony liczony od 1, tak jak widzi go
            czytelnik — nie od 0, jak indeksuje pypdf.
        text: Tekst wyciągnięty ze strony, po normalizacji odstępów.
    """

    page_number: int
    text: str


def _normalize_whitespace(text: str) -> str:
    """Porządkuje odstępy w tekście wyciągniętym z PDF.

    PDF nie przechowuje akapitów, tylko pozycje znaków na stronie, więc
    ekstrakcja daje osobny wiersz dla każdej linii druku. Pojedyncze
    złamanie wiersza jest artefaktem układu strony, a nie intencją
    autora, dlatego kolejne niepuste wiersze sklejamy w jeden akapit.
    Pusty wiersz traktujemy jako granicę akapitu i zachowujemy ją jako
    podwójny znak nowej linii — chunker chętnie przecina tekst właśnie
    w takim miejscu.

    Uwaga: pypdf potrafi zwrócić w „pustym" wierszu samą spację, więc
    każdy wiersz najpierw przycinamy, a dopiero potem sprawdzamy, czy
    jest pusty. Bez tego granice akapitów ginęłyby.

    Args:
        text: Surowy tekst ze strony PDF.

    Returns:
        Tekst z akapitami rozdzielonymi pustym wierszem, bez zbędnych
        odstępów.
    """
    akapity: list[str] = []
    biezacy: list[str] = []

    for wiersz in text.splitlines():
        przyciety = " ".join(wiersz.split())
        if przyciety:
            biezacy.append(przyciety)
        elif biezacy:
            akapity.append(" ".join(biezacy))
            biezacy = []

    if biezacy:
        akapity.append(" ".join(biezacy))

    return "\n\n".join(akapity)


def load_pdf_bytes(data: bytes) -> list[PdfPage]:
    """Wyciąga tekst z PDF podanego jako ciąg bajtów.

    Ta wersja jest podstawowa, bo plik wgrany przez endpoint /sources/pdf
    dostajemy w pamięci, bez zapisu na dysk.

    Strony bez tekstu są pomijane. Zdarza się to w skanach i w raportach,
    gdzie wykresy i tabele są obrazkami — taka strona nie wniosłaby nic
    do bazy wektorowej poza szumem. Rozpoznanie tekstu z obrazu (OCR)
    jest poza zakresem wersji 1.

    Args:
        data: Zawartość pliku PDF.

    Returns:
        Lista stron z tekstem, w kolejności występowania w dokumencie.

    Raises:
        ValueError: Gdy dane nie są poprawnym plikiem PDF albo gdy żadna
            strona nie zawiera tekstu.
    """
    try:
        czytnik = PdfReader(io.BytesIO(data))
        liczba_stron = len(czytnik.pages)
    except Exception as blad:  # pypdf zgłasza różne typy wyjątków
        raise ValueError(f"Nie udało się odczytać pliku PDF: {blad}") from blad

    strony: list[PdfPage] = []
    for indeks in range(liczba_stron):
        surowy_tekst = czytnik.pages[indeks].extract_text() or ""
        tekst = _normalize_whitespace(surowy_tekst)
        if tekst:
            strony.append(PdfPage(page_number=indeks + 1, text=tekst))

    if not strony:
        raise ValueError(
            "PDF nie zawiera tekstu do zindeksowania. "
            "Prawdopodobnie jest skanem — OCR jest poza zakresem wersji 1."
        )

    return strony


def load_pdf(path: Path) -> list[PdfPage]:
    """Wyciąga tekst z pliku PDF wskazanego ścieżką.

    Cienka nakładka na load_pdf_bytes, wygodna w testach i w pracy
    z plikami leżącymi na dysku.

    Args:
        path: Ścieżka do pliku PDF.

    Returns:
        Lista stron z tekstem.

    Raises:
        FileNotFoundError: Gdy plik nie istnieje.
        ValueError: Gdy plik nie jest poprawnym PDF lub nie ma tekstu.
    """
    if not path.is_file():
        raise FileNotFoundError(f"Nie ma pliku PDF: {path}")

    return load_pdf_bytes(path.read_bytes())

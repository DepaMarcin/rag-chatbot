"""Testy wczytywania tekstu z plików PDF.

Sprawdzają kryterium Etapu 2 w części dotyczącej PDF: z przykładowego
dokumentu powstają poprawne strony z tekstem i właściwymi numerami.
"""

from pathlib import Path

import pytest

from app.ingestion.pdf_loader import (
    PdfPage,
    _normalize_whitespace,
    load_pdf,
    load_pdf_bytes,
)
from tests.conftest import zbuduj_pdf


# --- Wczytywanie poprawnego dokumentu --------------------------------------


def test_wczytuje_wszystkie_strony_z_tekstem(pdf_raportu: bytes) -> None:
    """Dwustronicowy raport daje dwie strony."""
    strony = load_pdf_bytes(pdf_raportu)

    assert len(strony) == 2
    assert all(isinstance(strona, PdfPage) for strona in strony)


def test_numeracja_stron_zaczyna_sie_od_jedynki(pdf_raportu: bytes) -> None:
    """Numery stron są takie, jakie widzi czytelnik — od 1, nie od 0."""
    strony = load_pdf_bytes(pdf_raportu)

    assert [strona.page_number for strona in strony] == [1, 2]


def test_tekst_pierwszej_strony_zawiera_dane_finansowe(
    pdf_raportu: bytes,
) -> None:
    """Na pierwszej stronie znajdujemy liczby ze sprawozdania."""
    strony = load_pdf_bytes(pdf_raportu)

    tekst = strony[0].text
    assert "SPRAWOZDANIE ZARZADU" in tekst
    assert "1 284,6 mln zl" in tekst
    assert "16,5 procent" in tekst


def test_tresc_stron_sie_nie_miesza(pdf_raportu: bytes) -> None:
    """Treść drugiej strony nie wycieka na pierwszą i odwrotnie."""
    strony = load_pdf_bytes(pdf_raportu)

    assert "CZYNNIKI RYZYKA" not in strony[0].text
    assert "CZYNNIKI RYZYKA" in strony[1].text
    assert "SPRAWOZDANIE ZARZADU" not in strony[1].text


def test_wiersze_druku_sa_sklejone_w_zdania(pdf_raportu: bytes) -> None:
    """Złamania wiersza z układu strony nie zostają w tekście.

    W PDF każdy wiersz druku to osobna linia. Gdyby zostały, fragment
    byłby posiekany, a zdanie rozcięte w przypadkowym miejscu.
    """
    tekst = load_pdf_bytes(pdf_raportu)[0].text

    # Zdanie rozbite w PDF na dwa wiersze druku musi być ciągłe.
    assert "grupy kapitalowej wyniosly 1 284,6 mln zl wobec" in tekst


def test_wczytywanie_ze_sciezki_daje_ten_sam_wynik(
    plik_pdf_raportu: Path, pdf_raportu: bytes
) -> None:
    """load_pdf ze ścieżki zwraca to samo co load_pdf_bytes."""
    assert load_pdf(plik_pdf_raportu) == load_pdf_bytes(pdf_raportu)


# --- Normalizacja odstępów -------------------------------------------------
#
# Funkcję testujemy osobno, na napisie, bo pypdf nie zwraca pustych
# wierszy dla wygenerowanego tutaj PDF — nie ma na czym pokazać granic
# akapitów na prawdziwym dokumencie. Kontrakt funkcji sprawdzamy więc
# bezpośrednio.


def test_normalizacja_zachowuje_granice_akapitow() -> None:
    """Pusty wiersz zostaje granicą akapitu, pojedynczy znika."""
    surowy = "Pierwszy wiersz\ndrugi wiersz\n\nNowy akapit\n"

    assert _normalize_whitespace(surowy) == (
        "Pierwszy wiersz drugi wiersz\n\nNowy akapit"
    )


def test_normalizacja_traktuje_wiersz_ze_spacja_jako_pusty() -> None:
    """Wiersz zawierający tylko spację też kończy akapit.

    pypdf potrafi zwrócić w pustym wierszu samą spację — bez tego
    zachowania granice akapitów ginęłyby.
    """
    surowy = "Akapit pierwszy\n   \nAkapit drugi"

    assert _normalize_whitespace(surowy) == "Akapit pierwszy\n\nAkapit drugi"


def test_normalizacja_scala_wielokrotne_spacje() -> None:
    """Nadmiarowe spacje wewnątrz wiersza są scalane do jednej."""
    assert _normalize_whitespace("zbyt     wiele   spacji") == (
        "zbyt wiele spacji"
    )


def test_normalizacja_pustego_tekstu_daje_pusty_napis() -> None:
    """Tekst z samych odstępów daje pusty napis."""
    assert _normalize_whitespace("   \n\n  \t ") == ""


# --- Obsługa błędów --------------------------------------------------------


def test_niepoprawny_plik_zglasza_blad() -> None:
    """Dane, które nie są PDF, dają ValueError z czytelnym komunikatem."""
    with pytest.raises(ValueError, match="Nie udało się odczytać pliku PDF"):
        load_pdf_bytes(b"to zwyczajnie nie jest plik pdf")


def test_pdf_bez_tekstu_zglasza_blad() -> None:
    """PDF bez warstwy tekstowej (np. skan) jest odrzucany.

    Lepiej powiedzieć to wprost, niż zapisać do bazy pusty dokument,
    który później nie odpowie na żadne pytanie.
    """
    pusty_pdf = zbuduj_pdf([[]])

    with pytest.raises(ValueError, match="nie zawiera tekstu"):
        load_pdf_bytes(pusty_pdf)


def test_brak_pliku_zglasza_filenotfounderror(tmp_path: Path) -> None:
    """Nieistniejąca ścieżka daje FileNotFoundError."""
    with pytest.raises(FileNotFoundError):
        load_pdf(tmp_path / "nie_ma_takiego.pdf")

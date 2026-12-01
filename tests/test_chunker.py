"""Testy dzielenia tekstu na fragmenty.

Sprawdzają kryterium Etapu 2: fragmenty mają zadany rozmiar z zakładką,
zachowują metadane źródła i dają się jednoznacznie wskazać w dokumencie.
"""

import pytest

from app.ingestion.chunker import (
    Chunk,
    chunk_pdf_pages,
    chunk_web_page,
    split_text,
)
from app.ingestion.pdf_loader import load_pdf_bytes
from app.ingestion.web_loader import extract_article
from tests.conftest import HTML_ARTYKULU, URL_ARTYKULU

# Długi tekst o przewidywalnej budowie — zdania po około 40 znaków,
# więc łatwo policzyć, ile fragmentów powinno powstać.
ZDANIE = "Przychody segmentu wzrosly o dwanascie procent. "
DLUGI_TEKST = ZDANIE * 60  # około 2800 znaków


# --- Rozmiar i zakładka ----------------------------------------------------


def test_krotki_tekst_daje_jeden_fragment() -> None:
    """Tekst krótszy niż rozmiar fragmentu nie jest dzielony."""
    fragmenty = split_text("Krotkie zdanie.", chunk_size=800, chunk_overlap=100)

    assert len(fragmenty) == 1
    assert fragmenty[0].text == "Krotkie zdanie."


def test_pusty_tekst_daje_pusta_liste() -> None:
    """Pusty tekst i tekst z samych odstępów dają pustą listę."""
    assert split_text("", chunk_size=800, chunk_overlap=100) == []
    assert split_text("   \n\n ", chunk_size=800, chunk_overlap=100) == []


def test_dlugi_tekst_jest_dzielony_na_wiele_fragmentow() -> None:
    """Tekst około 2800 znaków daje kilka fragmentów."""
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    assert len(fragmenty) >= 4


def test_zaden_fragment_nie_przekracza_rozmiaru() -> None:
    """Rozmiar jest górnym ograniczeniem, nie wartością przybliżoną w górę."""
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    assert all(len(fragment.text) <= 800 for fragment in fragmenty)


def test_fragmenty_posrednie_nie_sa_zbyt_krotkie() -> None:
    """Cięcie wypada między połową a pełnym rozmiarem fragmentu.

    Ostatni fragment pomijamy — jest resztą tekstu i może być dowolnie
    krótki.
    """
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    assert all(len(fragment.text) >= 400 for fragment in fragmenty[:-1])


def test_kolejne_fragmenty_na_siebie_zachodza() -> None:
    """Koniec jednego fragmentu powtarza się na początku następnego.

    To cel zakładki: zdanie przeciete granicą fragmentu i tak znajdzie
    się w całości w jednym z nich.
    """
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    for poprzedni, nastepny in zip(fragmenty, fragmenty[1:]):
        assert nastepny.start_char < poprzedni.end_char


def test_zakladka_ma_mniej_wiecej_zadany_rozmiar() -> None:
    """Część wspólna sąsiednich fragmentów jest bliska 100 znaków.

    Dokładnie 100 nie wychodzi, bo początek fragmentu cofamy do granicy
    wyrazu — dopuszczamy więc nadmiar do długości jednego wyrazu.
    """
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    for poprzedni, nastepny in zip(fragmenty, fragmenty[1:]):
        zakladka = poprzedni.end_char - nastepny.start_char
        assert 100 <= zakladka <= 130


# --- Czytelność cięcia -----------------------------------------------------


def test_fragmenty_nie_zaczynaja_sie_w_srodku_wyrazu() -> None:
    """Początek fragmentu wypada na granicy wyrazu.

    Fragment zaczynający się od „iuszom jednostki" jest nieczytelny
    w cytowaniu i słabiej opisuje go embedding.
    """
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    for fragment in fragmenty[1:]:
        poczatek = fragment.start_char
        # Znak przed fragmentem musi być odstępem — inaczej weszliśmy
        # w środek wyrazu.
        assert DLUGI_TEKST[poczatek - 1].isspace()


def test_fragmenty_nie_zaczynaja_sie_ani_koncza_odstepem() -> None:
    """Fragment nie ma odstępów na brzegach."""
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    assert all(fragment.text == fragment.text.strip() for fragment in fragmenty)


def test_ciecie_preferuje_granice_akapitu() -> None:
    """Przy dostępnej granicy akapitu cięcie wypada właśnie tam."""
    akapit_a = "A" * 500
    akapit_b = "B" * 500
    tekst = f"{akapit_a}\n\n{akapit_b}"

    fragmenty = split_text(tekst, chunk_size=800, chunk_overlap=100)

    assert fragmenty[0].text == akapit_a


# --- Przesunięcia znakowe --------------------------------------------------


def test_przesuniecia_wskazuja_dokladnie_ten_sam_tekst() -> None:
    """Zachodzi niezmiennik text == tekst_zrodlowy[start_char:end_char].

    Na tym opiera się Etap 6: frontend dostaje parę przesunięć i musi
    podświetlić dokładnie ten fragment dokumentu.
    """
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    for fragment in fragmenty:
        assert (
            fragment.text
            == DLUGI_TEKST[fragment.start_char : fragment.end_char]
        )


def test_fragmenty_pokrywaja_caly_tekst() -> None:
    """Podział nie gubi treści — fragmenty idą od początku do końca."""
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    assert fragmenty[0].start_char == 0
    assert fragmenty[-1].end_char == len(DLUGI_TEKST.rstrip())
    # Między kolejnymi fragmentami nie ma dziury.
    for poprzedni, nastepny in zip(fragmenty, fragmenty[1:]):
        assert nastepny.start_char <= poprzedni.end_char


def test_numeracja_fragmentow_jest_ciagla() -> None:
    """Fragmenty są numerowane od zera, bez przeskoków."""
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=100)

    assert [f.index for f in fragmenty] == list(range(len(fragmenty)))


def test_numeracja_moze_zaczynac_sie_od_zadanej_wartosci() -> None:
    """start_index pozwala numerować ciągle w obrębie dokumentu."""
    fragmenty = split_text(
        DLUGI_TEKST, chunk_size=800, chunk_overlap=100, start_index=10
    )

    assert fragmenty[0].index == 10


# --- Sprawdzanie parametrów ------------------------------------------------


@pytest.mark.parametrize("zly_rozmiar", [0, -1, -800])
def test_niedodatni_rozmiar_zglasza_blad(zly_rozmiar: int) -> None:
    """Rozmiar fragmentu musi być dodatni."""
    with pytest.raises(ValueError, match="musi być dodatni"):
        split_text("tekst", chunk_size=zly_rozmiar, chunk_overlap=0)


def test_ujemna_zakladka_zglasza_blad() -> None:
    """Zakładka nie może być ujemna."""
    with pytest.raises(ValueError, match="nie może być ujemna"):
        split_text("tekst", chunk_size=800, chunk_overlap=-1)


@pytest.mark.parametrize("zla_zakladka", [400, 500, 800])
def test_zbyt_duza_zakladka_zglasza_blad(zla_zakladka: int) -> None:
    """Zakładka od połowy rozmiaru w górę grozi zapętleniem podziału."""
    with pytest.raises(ValueError, match="musi być mniejsza niż połowa"):
        split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=zla_zakladka)


def test_zakladka_zero_jest_dozwolona() -> None:
    """Podział bez zakładki działa — fragmenty stykają się bez nachodzenia."""
    fragmenty = split_text(DLUGI_TEKST, chunk_size=800, chunk_overlap=0)

    assert len(fragmenty) >= 3


def test_domyslne_parametry_pochodza_z_konfiguracji() -> None:
    """Bez podanych parametrów brane są wartości z config.py (800/100)."""
    fragmenty = split_text(DLUGI_TEKST)

    assert all(len(fragment.text) <= 800 for fragment in fragmenty)
    assert len(fragmenty) >= 4


# --- Dzielenie dokumentów --------------------------------------------------


def test_fragmenty_pdf_pamietaja_numer_strony(pdf_raportu: bytes) -> None:
    """Każdy fragment wie, z której strony pochodzi."""
    strony = load_pdf_bytes(pdf_raportu)

    fragmenty = chunk_pdf_pages(strony, chunk_size=800, chunk_overlap=100)

    assert {f.page_number for f in fragmenty} == {1, 2}


def test_fragment_pdf_nie_przekracza_granicy_strony(
    pdf_raportu: bytes,
) -> None:
    """Fragment pochodzi z jednej strony, nigdy z dwóch.

    Fragment zlepiony z końca jednej strony i początku drugiej nie dałby
    się jednoznacznie zacytować numerem strony.
    """
    strony = load_pdf_bytes(pdf_raportu)
    teksty_stron = {strona.page_number: strona.text for strona in strony}

    fragmenty = chunk_pdf_pages(strony, chunk_size=800, chunk_overlap=100)

    for fragment in fragmenty:
        tekst_strony = teksty_stron[fragment.page_number]
        assert fragment.text in tekst_strony


def test_fragmenty_pdf_numerowane_ciagle_w_calym_dokumencie(
    pdf_raportu: bytes,
) -> None:
    """Numeracja nie zaczyna się od nowa na każdej stronie."""
    strony = load_pdf_bytes(pdf_raportu)

    fragmenty = chunk_pdf_pages(strony, chunk_size=800, chunk_overlap=100)

    assert [f.index for f in fragmenty] == list(range(len(fragmenty)))


def test_przesuniecia_pdf_sa_wzgledem_tekstu_strony(
    pdf_raportu: bytes,
) -> None:
    """Przesunięcia odnoszą się do tekstu strony, nie całego dokumentu."""
    strony = load_pdf_bytes(pdf_raportu)
    teksty_stron = {strona.page_number: strona.text for strona in strony}

    fragmenty = chunk_pdf_pages(strony, chunk_size=800, chunk_overlap=100)

    for fragment in fragmenty:
        tekst_strony = teksty_stron[fragment.page_number]
        assert (
            fragment.text
            == tekst_strony[fragment.start_char : fragment.end_char]
        )


def test_fragmenty_strony_www_nie_maja_numeru_strony(
    html_artykulu: str,
) -> None:
    """Strona internetowa nie ma stronicowania — page_number jest None."""
    strona = extract_article(html_artykulu, URL_ARTYKULU)

    fragmenty = chunk_web_page(strona, chunk_size=800, chunk_overlap=100)

    assert all(isinstance(f, Chunk) for f in fragmenty)
    assert all(f.page_number is None for f in fragmenty)


def test_fragmenty_strony_www_zachowuja_tresc(html_artykulu: str) -> None:
    """Treść artykułu daje się odnaleźć w połączonych fragmentach."""
    strona = extract_article(html_artykulu, URL_ARTYKULU)

    fragmenty = chunk_web_page(strona, chunk_size=800, chunk_overlap=100)

    polaczone = " ".join(f.text for f in fragmenty)
    assert "412,8 mln zł" in polaczone
    assert "1,4" in polaczone

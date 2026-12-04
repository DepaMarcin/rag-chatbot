"""Testy szablonów promptów.

Prompt jest kodem, od którego zależy jakość odpowiedzi, więc wymagania
SPEC zapisane w instrukcji są sprawdzane testami. Gdyby ktoś przy
przeredagowywaniu promptu wyciął zakaz rekomendacji inwestycyjnych,
test to wyłapie — a nie dopiero użytkownik.
"""

from app.generation.prompts import (
    BRAK_INFORMACJI,
    SYSTEM_PROMPT,
    build_messages,
    build_user_message,
    format_context,
    format_fragment,
)
from app.retrieval.vector_store import SearchResult
from tests.conftest import zbuduj_wynik


# --- Instrukcja systemowa --------------------------------------------------


def test_instrukcja_zabrania_korzystania_z_wiedzy_wlasnej() -> None:
    """Prompt każe odpowiadać wyłącznie z podanych fragmentów."""
    assert "wyłącznie na podstawie fragmentów" in SYSTEM_PROMPT
    assert "własnej wiedzy" in SYSTEM_PROMPT


def test_instrukcja_zawiera_zdanie_o_braku_informacji() -> None:
    """Model zna dokładne zdanie, którym ma zgłosić brak odpowiedzi.

    Bez tego za każdym razem pisałby to inaczej i kod nie potrafiłby
    rozpoznać przypadku braku wiedzy (SPEC sekcja 4 punkt 6).
    """
    assert BRAK_INFORMACJI in SYSTEM_PROMPT


def test_instrukcja_zabrania_rekomendacji_inwestycyjnych() -> None:
    """Zakaz rekomendacji jest w prompcie wprost (SPEC sekcja 8).

    SPEC nazywa to wymaganiem, nie uwagą na marginesie — dlatego
    sprawdzamy nie tylko samo słowo, ale i konkretne zakazy.
    """
    assert "Nigdy nie formułujesz rekomendacji inwestycyjnych" in SYSTEM_PROMPT
    assert "kupić" in SYSTEM_PROMPT
    assert "sprzedać" in SYSTEM_PROMPT
    assert "prognozujesz kursu" in SYSTEM_PROMPT


def test_instrukcja_wymaga_przypisow() -> None:
    """Prompt każe wstawiać numery fragmentów w nawiasach kwadratowych."""
    assert "[1]" in SYSTEM_PROMPT
    assert "nawiasie kwadratowym" in SYSTEM_PROMPT


def test_instrukcja_zabrania_wymyslania_numerow() -> None:
    """Model ma używać tylko numerów, które widzi."""
    assert "Numerów nie wymyślasz" in SYSTEM_PROMPT


def test_instrukcja_zabrania_nazw_plikow_w_tresci() -> None:
    """Nazwy plików i adresy należą do przypisów, nie do treści."""
    assert "nie podajesz nazw plików" in SYSTEM_PROMPT


# --- Formatowanie fragmentów -----------------------------------------------


def test_fragment_z_pdf_ma_numer_strony() -> None:
    """Nagłówek fragmentu z PDF podaje nazwę pliku i stronę."""
    wynik = zbuduj_wynik(tekst="Treść fragmentu.", page_number=48)

    sformatowany = format_fragment(3, wynik)

    assert sformatowany.startswith("[3] źródło: sprawozdanie_2025.pdf, s. 48")
    assert "Treść fragmentu." in sformatowany


def test_fragment_ze_strony_www_nie_ma_numeru_strony() -> None:
    """Strona internetowa nie ma stronicowania, więc nie ma „s. ..."."""
    wynik = zbuduj_wynik(
        tekst="Treść artykułu.",
        source_name="Wyniki kwartalne",
        source_type="url",
        page_number=None,
    )

    sformatowany = format_fragment(1, wynik)

    assert sformatowany.startswith("[1] źródło: Wyniki kwartalne\n")
    assert "s. " not in sformatowany


def test_kontekst_numeruje_fragmenty_od_jedynki(
    wyniki_przykladowe: list[SearchResult],
) -> None:
    """Numeracja w prompcie zaczyna się od 1, nie od 0.

    Numery trafiają do odpowiedzi jako przypisy widoczne dla człowieka.
    """
    kontekst = format_context(wyniki_przykladowe)

    assert "[1] źródło:" in kontekst
    assert "[2] źródło:" in kontekst
    assert "[3] źródło:" in kontekst
    assert "[0]" not in kontekst


def test_kontekst_zawiera_tresc_wszystkich_fragmentow(
    wyniki_przykladowe: list[SearchResult],
) -> None:
    """Żaden fragment nie gubi się przy składaniu kontekstu."""
    kontekst = format_context(wyniki_przykladowe)

    for wynik in wyniki_przykladowe:
        assert wynik.text in kontekst


def test_kontekst_zachowuje_kolejnosc_podobienstwa(
    wyniki_przykladowe: list[SearchResult],
) -> None:
    """Fragment najbardziej podobny dostaje numer 1."""
    kontekst = format_context(wyniki_przykladowe)

    pozycja_pierwszego = kontekst.index(wyniki_przykladowe[0].text)
    pozycja_drugiego = kontekst.index(wyniki_przykladowe[1].text)

    assert pozycja_pierwszego < pozycja_drugiego


def test_pusta_lista_daje_pusty_kontekst() -> None:
    """Brak fragmentów to pusty kontekst, nie błąd."""
    assert format_context([]) == ""


# --- Wiadomość użytkownika -------------------------------------------------


def test_pytanie_jest_na_koncu_wiadomosci(
    wyniki_przykladowe: list[SearchResult],
) -> None:
    """Pytanie następuje po fragmentach.

    Ostatnia rzecz, którą model czyta, to zadanie — nie ściana tekstu.
    """
    pytanie = "Jaka była marża operacyjna?"

    wiadomosc = build_user_message(pytanie, wyniki_przykladowe)

    assert wiadomosc.index("FRAGMENTY ŹRÓDEŁ") < wiadomosc.index("PYTANIE")
    assert wiadomosc.rstrip().endswith(pytanie)


def test_wiadomosc_zawiera_pytanie_i_fragmenty(
    wyniki_przykladowe: list[SearchResult],
) -> None:
    """W wiadomości są oba składniki."""
    wiadomosc = build_user_message("Ile wyniósł dług netto?", wyniki_przykladowe)

    assert "Ile wyniósł dług netto?" in wiadomosc
    assert "Dlug netto wyniosl 402,7 mln zl" in wiadomosc


# --- Pełna lista wiadomości ------------------------------------------------


def test_lista_wiadomosci_ma_role_system_i_user(
    wyniki_przykladowe: list[SearchResult],
) -> None:
    """Instrukcja idzie jako system, fragmenty i pytanie jako user."""
    wiadomosci = build_messages("Pytanie?", wyniki_przykladowe)

    assert [w["role"] for w in wiadomosci] == ["system", "user"]
    assert wiadomosci[0]["content"] == SYSTEM_PROMPT
    assert "Pytanie?" in wiadomosci[1]["content"]

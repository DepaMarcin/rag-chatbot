"""Testy pobierania i oczyszczania stron internetowych.

Pobieranie jest podmieniane (monkeypatch), więc testy nie sięgają do
sieci: są powtarzalne i nie zależą od cudzego serwera ani od tego, czy
treść artykułu się w międzyczasie zmieniła.
"""

import httpx
import pytest

from app.ingestion.web_loader import (
    WebPage,
    extract_article,
    fetch_html,
    load_url,
)
from tests.conftest import HTML_ARTYKULU, URL_ARTYKULU


def _odpowiedz(
    tresc: str = "<html><body><p>x</p></body></html>",
    kod: int = 200,
    typ: str = "text/html; charset=utf-8",
) -> httpx.Response:
    """Składa sztuczną odpowiedź HTTP do podstawienia w miejsce httpx.get."""
    return httpx.Response(
        status_code=kod,
        text=tresc,
        headers={"content-type": typ},
        request=httpx.Request("GET", URL_ARTYKULU),
    )


# --- Sprawdzanie adresu URL ------------------------------------------------


@pytest.mark.parametrize("zly_url", ["", "   ", "nie-adres", "/sciezka"])
def test_odrzuca_adresy_bez_schematu(zly_url: str) -> None:
    """Napis, który nie jest adresem http(s), jest odrzucany."""
    with pytest.raises(ValueError):
        fetch_html(zly_url)


def test_odrzuca_schemat_file() -> None:
    """Adres file: jest odrzucany.

    To zabezpieczenie, nie kosmetyka: bez niego endpoint /sources/url
    pozwoliłby przez API czytać pliki z dysku serwera.
    """
    with pytest.raises(ValueError, match="tylko adresy http i https"):
        fetch_html("file:///C:/Windows/win.ini")


def test_odrzuca_adres_bez_nazwy_serwera() -> None:
    """Adres http:// bez domeny jest odrzucany."""
    with pytest.raises(ValueError, match="nie zawiera nazwy serwera"):
        fetch_html("http://")


# --- Pobieranie ------------------------------------------------------------


def test_pobiera_tresc_strony(monkeypatch: pytest.MonkeyPatch) -> None:
    """Przy poprawnej odpowiedzi zwracany jest tekst dokumentu."""
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: _odpowiedz(tresc=HTML_ARTYKULU)
    )

    assert "Alfa SA" in fetch_html(URL_ARTYKULU)


def test_blad_serwera_zglasza_valueerror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kod 404 zamienia się w ValueError z numerem kodu w komunikacie."""
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: _odpowiedz(tresc="nie ma", kod=404)
    )

    with pytest.raises(ValueError, match="kodem 404"):
        fetch_html(URL_ARTYKULU)


def test_odrzuca_odpowiedz_ktora_nie_jest_html(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Adres zwracający PDF jest odrzucany z podpowiedzią dla użytkownika."""
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: _odpowiedz(typ="application/pdf")
    )

    with pytest.raises(ValueError, match="nie zwraca dokumentu HTML"):
        fetch_html(URL_ARTYKULU)


def test_blad_sieci_zglasza_valueerror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Brak połączenia daje ValueError, nie wyjątek httpx."""

    def wybuchnij(*args, **kwargs):
        raise httpx.ConnectError("serwer nie odpowiada")

    monkeypatch.setattr(httpx, "get", wybuchnij)

    with pytest.raises(ValueError, match="Nie udało się pobrać strony"):
        fetch_html(URL_ARTYKULU)


# --- Oczyszczanie treści ---------------------------------------------------


def test_wyciaga_tytul_artykulu(html_artykulu: str) -> None:
    """Tytuł artykułu trafia do metadanych źródła."""
    strona = extract_article(html_artykulu, URL_ARTYKULU)

    assert "Alfa SA" in strona.title
    assert "prognozy analityków" in strona.title


def test_zachowuje_adres_zrodla(html_artykulu: str) -> None:
    """Adres URL jest przepisany bez zmian — to podstawa cytowania."""
    strona = extract_article(html_artykulu, URL_ARTYKULU)

    assert isinstance(strona, WebPage)
    assert strona.url == URL_ARTYKULU


def test_zachowuje_tresc_artykulu(html_artykulu: str) -> None:
    """Liczby i zdania z artykułu zostają w tekście."""
    tekst = extract_article(html_artykulu, URL_ARTYKULU).text

    assert "412,8 mln zł" in tekst
    assert "Marża operacyjna poprawiła się" in tekst
    assert "1,4" in tekst


def test_usuwa_menu_stopke_i_reklame(html_artykulu: str) -> None:
    """Nawigacja, stopka i reklama nie trafiają do tekstu.

    To nie estetyka: menu powtórzone w każdym fragmencie rozmywałoby
    embeddingi i podbijało podobieństwo fragmentów bez treści.
    """
    tekst = extract_article(html_artykulu, URL_ARTYKULU).text

    assert "Zaloguj się" not in tekst
    assert "Konto maklerskie" not in tekst
    assert "Wszelkie prawa zastrzeżone" not in tekst
    assert "Polityka prywatności" not in tekst
    assert "Beta SA tnie prognozy" not in tekst


def test_zachowuje_tabele(html_artykulu: str) -> None:
    """Tabela zostaje w treści.

    W raportach spółek liczby bywają wyłącznie w tabelach — ich
    pominięcie usunęłoby najważniejszą część dokumentu.
    """
    tekst = extract_article(html_artykulu, URL_ARTYKULU).text

    assert "348,9 mln zł" in tekst


def test_pusty_html_zglasza_blad() -> None:
    """Pusty dokument daje ValueError."""
    with pytest.raises(ValueError, match="Pusty dokument HTML"):
        extract_article("", URL_ARTYKULU)


def test_strona_z_samym_menu_zglasza_blad() -> None:
    """Strona złożona z nawigacji jest odrzucana.

    trafilatura zwraca dla niej tekst "Start" — bez progu długości takie
    źródło weszłoby do bazy wektorowej i nie odpowiedziało na nic.
    """
    goly_html = "<html><body><nav><a href='/'>Start</a></nav></body></html>"

    with pytest.raises(ValueError, match="za mało treści"):
        extract_article(goly_html, URL_ARTYKULU)


def test_zbyt_krotka_tresc_zglasza_blad() -> None:
    """Jedno zdanie to za mało, by uznać stronę za źródło."""
    krotki_html = (
        "<html><body><article><p>Kurs akcji wzrosl.</p></article></body></html>"
    )

    with pytest.raises(ValueError, match="wymagane minimum"):
        extract_article(krotki_html, URL_ARTYKULU)


# --- Złożenie obu kroków ---------------------------------------------------


def test_load_url_laczy_pobranie_i_oczyszczenie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """load_url zwraca gotową stronę z tytułem i czystym tekstem."""
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: _odpowiedz(tresc=HTML_ARTYKULU)
    )

    strona = load_url(URL_ARTYKULU)

    assert strona.url == URL_ARTYKULU
    assert "Alfa SA" in strona.title
    assert "412,8 mln zł" in strona.text
    assert "Zaloguj się" not in strona.text

"""Testy warstwy, na której stoi czytnik z etapu 5.

Sprawdzają trzy rzeczy: odtwarzanie tekstu strony z zapisanych
fragmentów, endpoint `GET /sources/{id}/document` oraz serwowanie
plików statycznych pod `/`, `/zrodla` i `/static`.
"""

import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ingestion import pdf_loader
from app.ingestion.chunker import chunk_pdf_pages, chunk_web_page
from app.ingestion.web_loader import WebPage
from app.main import app
from app.retrieval import vector_store
from tests.conftest import HTML_ARTYKULU, STRONA_1, STRONA_2, URL_ARTYKULU

client = TestClient(app)


def _wgraj_pdf(dane: bytes, nazwa: str = "sprawozdanie_2025.pdf"):
    """Wysyła plik PDF na endpoint /sources/pdf."""
    return client.post(
        "/sources/pdf",
        files={"file": (nazwa, dane, "application/pdf")},
    )


# --- Odtwarzanie tekstu strony z fragmentów --------------------------------


def test_odtworzony_tekst_strony_jest_identyczny_z_oryginalem(
    baza_wektorowa, pdf_raportu: bytes, embed_testowy
) -> None:
    """Tekst strony złożony z fragmentów zgadza się znak w znak."""
    strony = pdf_loader.load_pdf_bytes(pdf_raportu)
    fragmenty = chunk_pdf_pages(strony)
    zrodlo = vector_store.add_source(
        fragmenty,
        source_type="pdf",
        source_name="sprawozdanie_2025.pdf",
        location="sprawozdanie_2025.pdf",
        embed_fn=embed_testowy,
    )

    dokument = vector_store.get_document(zrodlo.id)

    assert [strona.page_number for strona in dokument.pages] == [1, 2]
    for strona, oryginal in zip(dokument.pages, strony, strict=True):
        assert strona.text == oryginal.text


def test_dokument_strony_www_ma_jedna_strone_bez_numeru(
    baza_wektorowa, embed_testowy
) -> None:
    """Dla strony internetowej numer strony zostaje pusty."""
    # Bez białych znaków na brzegach: chunker przycina granice fragmentów,
    # więc skrajna spacja nie trafia do bazy i nie wraca w odtworzeniu.
    tekst = "Akapit pierwszy.\n\n" + (
        "Akapit drugi z liczbami 147,9 mln zl. " * 20
    ).strip()
    strona = WebPage(url=URL_ARTYKULU, title="Alfa SA po III kwartale", text=tekst)
    fragmenty = chunk_web_page(strona)
    zrodlo = vector_store.add_source(
        fragmenty,
        source_type="url",
        source_name="Alfa SA po III kwartale",
        location=URL_ARTYKULU,
        embed_fn=embed_testowy,
    )

    dokument = vector_store.get_document(zrodlo.id)

    assert len(dokument.pages) == 1
    assert dokument.pages[0].page_number is None
    assert dokument.pages[0].text == tekst


def test_dokument_nieznanego_zrodla_podnosi_keyerror(baza_wektorowa) -> None:
    """Pytanie o nieistniejące źródło kończy się wyjątkiem KeyError."""
    with pytest.raises(KeyError):
        vector_store.get_document("nie-ma-takiego-zrodla")


def test_odtworzenie_pustej_listy_fragmentow_daje_pusty_tekst() -> None:
    """Brak fragmentów to pusty tekst, a nie wyjątek."""
    assert vector_store._odtworz_tekst_strony([]) == ""


def test_odtworzenie_sklada_fragmenty_po_przesunieciach() -> None:
    """Fragmenty z zakładką nakładają się i dają spójny tekst."""
    tekst = "Zysk operacyjny wyniosl 147,9 mln zl w calym roku."
    fragmenty = [(0, 24, tekst[0:24]), (18, len(tekst), tekst[18:])]

    assert vector_store._odtworz_tekst_strony(fragmenty) == tekst


# --- Endpoint z treścią dokumentu -----------------------------------------


def test_endpoint_dokumentu_zwraca_strony_po_kolei(
    baza_bez_api, pdf_raportu: bytes
) -> None:
    """Czytnik dostaje strony w kolejności numerów wraz z treścią."""
    zrodlo = _wgraj_pdf(pdf_raportu).json()

    odpowiedz = client.get(f"/sources/{zrodlo['id']}/document")

    assert odpowiedz.status_code == 200
    dane = odpowiedz.json()
    assert dane["id"] == zrodlo["id"]
    assert dane["type"] == "pdf"
    assert dane["name"] == "sprawozdanie_2025.pdf"
    assert dane["page_count"] == 2
    assert [strona["page_number"] for strona in dane["pages"]] == [1, 2]
    assert STRONA_1[0] in dane["pages"][0]["text"]
    assert STRONA_2[0] in dane["pages"][1]["text"]


def test_endpoint_dokumentu_dla_nieznanego_id_zwraca_404(baza_bez_api) -> None:
    """Nieznane źródło to 404 z komunikatem, a nie błąd serwera."""
    odpowiedz = client.get("/sources/nie-ma-takiego/document")

    assert odpowiedz.status_code == 404
    assert "nie" in odpowiedz.json()["detail"].lower()


def test_endpoint_dokumentu_strony_www_zwraca_pusty_numer(
    baza_bez_api, monkeypatch
) -> None:
    """Dla źródła typu url pole page_number jest puste."""

    def sztuczne_pobranie(url: str, timeout: float | None = None) -> str:
        return HTML_ARTYKULU

    monkeypatch.setattr("app.ingestion.web_loader.fetch_html", sztuczne_pobranie)
    zrodlo = client.post("/sources/url", json={"url": URL_ARTYKULU}).json()

    dane = client.get(f"/sources/{zrodlo['id']}/document").json()

    assert dane["page_count"] == 1
    assert dane["pages"][0]["page_number"] is None


def test_schemat_openapi_wymienia_endpoint_dokumentu(baza_bez_api) -> None:
    """Endpoint czytnika jest opisany w dokumentacji API."""
    sciezki = client.get("/openapi.json").json()["paths"]

    assert "/sources/{source_id}/document" in sciezki


# --- Pliki statyczne -------------------------------------------------------


def test_strona_glowna_zwraca_czytnik() -> None:
    """Pod / stoi strona czytnika."""
    odpowiedz = client.get("/")

    assert odpowiedz.status_code == 200
    assert odpowiedz.headers["content-type"].startswith("text/html")
    assert 'id="wybor-dokumentu"' in odpowiedz.text
    assert "/static/czytnik.js" in odpowiedz.text


def test_strona_zrodel_zwraca_ekran_zrodel() -> None:
    """Pod /zrodla stoi ekran dodawania i listy źródeł."""
    odpowiedz = client.get("/zrodla")

    assert odpowiedz.status_code == 200
    assert 'id="lista-zrodel"' in odpowiedz.text
    assert "/static/zrodla.js" in odpowiedz.text


@pytest.mark.parametrize(
    "plik, typ",
    [
        ("styl.css", "text/css"),
        ("czytnik.js", "javascript"),
        ("zrodla.js", "javascript"),
    ],
)
def test_pliki_statyczne_sa_serwowane(plik: str, typ: str) -> None:
    """Arkusz stylów i skrypty są dostępne pod /static."""
    odpowiedz = client.get(f"/static/{plik}")

    assert odpowiedz.status_code == 200
    assert typ in odpowiedz.headers["content-type"]


def test_strony_nie_trafiaja_do_dokumentacji_api() -> None:
    """Widoki HTML nie zaśmiecają schematu OpenAPI."""
    sciezki = client.get("/openapi.json").json()["paths"]

    assert "/" not in sciezki
    assert "/zrodla" not in sciezki


def test_identyfikatory_z_html_sa_uzywane_w_skryptach() -> None:
    """Każdy element pobierany przez skrypt istnieje w swoim HTML."""
    katalog = __import__("app.main", fromlist=["KATALOG_STATIC"]).KATALOG_STATIC
    pary = [("index.html", "czytnik.js"), ("zrodla.html", "zrodla.js")]

    for nazwa_html, nazwa_js in pary:
        html = (katalog / nazwa_html).read_text(encoding="utf-8")
        skrypt = (katalog / nazwa_js).read_text(encoding="utf-8")
        w_html = set(re.findall(r'id="([a-z0-9-]+)"', html))
        w_skrypcie = set(re.findall(r'getElementById\("([a-z0-9-]+)"\)', skrypt))

        assert w_skrypcie <= w_html, (nazwa_js, sorted(w_skrypcie - w_html))


def _klasy_ze_skryptu(skrypt: str) -> set[str]:
    """Zbiera nazwy klas CSS, które skrypt nadaje elementom.

    Łapie oba sposoby: `classList.add("x")` i `className = "x y"`,
    także w wyrażeniu warunkowym.

    Args:
        skrypt: Treść pliku JavaScript.

    Returns:
        Zbiór nazw klas bez kropki.
    """
    klasy: set[str] = set(re.findall(r'classList\.\w+\("([a-z0-9_-]+)"', skrypt))
    for przypisanie in re.findall(r"className\s*=\s*([^;]+);", skrypt):
        for napis in re.findall(r'"([a-z0-9_ -]+)"', przypisanie):
            klasy.update(napis.split())
    return klasy


def test_klasy_ze_skryptow_sa_zdefiniowane_w_arkuszu() -> None:
    """Klasy dokładane z JavaScriptu mają swoje reguły w styl.css."""
    katalog = __import__("app.main", fromlist=["KATALOG_STATIC"]).KATALOG_STATIC
    arkusz = (katalog / "styl.css").read_text(encoding="utf-8")

    for nazwa_js in ("czytnik.js", "zrodla.js"):
        skrypt = (katalog / nazwa_js).read_text(encoding="utf-8")
        klasy = _klasy_ze_skryptu(skrypt)

        assert len(klasy) > 5, (nazwa_js, klasy)
        for klasa in klasy:
            assert f".{klasa}" in arkusz, (nazwa_js, klasa)

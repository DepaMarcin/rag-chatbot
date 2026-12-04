"""Testy endpointów zarządzania źródłami.

Idą przez całą aplikację: żądanie HTTP, wczytanie treści, podział na
fragmenty, zapis do bazy wektorowej i odczyt. Fixture `baza_bez_api`
podmienia katalog bazy i liczenie embeddingów, więc testy nie wołają
API OpenAI i nie dotykają bazy autora — choć endpointy nie przyjmują
żadnych parametrów, które by na to pozwalały.
"""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import HTML_ARTYKULU, URL_ARTYKULU

client = TestClient(app)


def _odpowiedz_html(tresc: str = HTML_ARTYKULU) -> httpx.Response:
    """Składa sztuczną odpowiedź HTTP z treścią artykułu."""
    return httpx.Response(
        status_code=200,
        text=tresc,
        headers={"content-type": "text/html; charset=utf-8"},
        request=httpx.Request("GET", URL_ARTYKULU),
    )


def _wgraj_pdf(dane: bytes, nazwa: str = "sprawozdanie_2025.pdf"):
    """Wysyła plik PDF na endpoint /sources/pdf."""
    return client.post(
        "/sources/pdf",
        files={"file": (nazwa, dane, "application/pdf")},
    )


# --- Wgrywanie PDF ---------------------------------------------------------


def test_wgranie_pdf_zwraca_201_i_opis_zrodla(
    baza_bez_api, pdf_raportu: bytes
) -> None:
    """Poprawny PDF zostaje dodany i opisany w odpowiedzi."""
    odpowiedz = _wgraj_pdf(pdf_raportu)

    assert odpowiedz.status_code == 201
    dane = odpowiedz.json()
    assert dane["type"] == "pdf"
    assert dane["name"] == "sprawozdanie_2025.pdf"
    assert dane["location"] == "sprawozdanie_2025.pdf"
    assert dane["chunk_count"] == 4
    assert dane["id"]


def test_wgranie_pdf_bez_tekstu_zwraca_400(baza_bez_api) -> None:
    """PDF bez warstwy tekstowej jest odrzucany z wyjaśnieniem."""
    from tests.conftest import zbuduj_pdf

    odpowiedz = _wgraj_pdf(zbuduj_pdf([[]]), nazwa="skan.pdf")

    assert odpowiedz.status_code == 400
    assert "nie zawiera tekstu" in odpowiedz.json()["detail"]


def test_wgranie_pliku_ktory_nie_jest_pdf_zwraca_400(baza_bez_api) -> None:
    """Dane niebędące PDF dają 400, nie błąd serwera."""
    odpowiedz = _wgraj_pdf(b"to nie jest pdf", nazwa="notatka.txt")

    assert odpowiedz.status_code == 400
    assert "PDF" in odpowiedz.json()["detail"]


def test_wgranie_pustego_pliku_zwraca_400(baza_bez_api) -> None:
    """Pusty plik jest odrzucany od razu."""
    odpowiedz = _wgraj_pdf(b"", nazwa="pusty.pdf")

    assert odpowiedz.status_code == 400
    assert "pusty" in odpowiedz.json()["detail"].lower()


def test_wgranie_pdf_bez_pliku_zwraca_422(baza_bez_api) -> None:
    """Brak pola file daje błąd walidacji FastAPI."""
    assert client.post("/sources/pdf").status_code == 422


# --- Dodawanie strony internetowej -----------------------------------------


def test_dodanie_url_zwraca_201_i_tytul_strony(
    baza_bez_api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Strona zostaje pobrana, oczyszczona i dodana pod swoim tytułem."""
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _odpowiedz_html())

    odpowiedz = client.post("/sources/url", json={"url": URL_ARTYKULU})

    assert odpowiedz.status_code == 201
    dane = odpowiedz.json()
    assert dane["type"] == "url"
    assert "Alfa SA" in dane["name"]
    assert dane["location"] == URL_ARTYKULU
    assert dane["chunk_count"] >= 1


def test_dodanie_url_ze_zlym_schematem_zwraca_400(baza_bez_api) -> None:
    """Adres file: jest odrzucany — nie wolno czytać dysku serwera."""
    odpowiedz = client.post(
        "/sources/url", json={"url": "file:///C:/Windows/win.ini"}
    )

    assert odpowiedz.status_code == 400
    assert "http" in odpowiedz.json()["detail"]


def test_dodanie_url_bez_tresci_zwraca_400(
    baza_bez_api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Strona bez artykułu jest odrzucana z wyjaśnieniem."""
    goly = "<html><body><nav><a href='/'>Start</a></nav></body></html>"
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _odpowiedz_html(goly))

    odpowiedz = client.post("/sources/url", json={"url": URL_ARTYKULU})

    assert odpowiedz.status_code == 400
    assert "za mało treści" in odpowiedz.json()["detail"]


def test_dodanie_url_bez_pola_url_zwraca_422(baza_bez_api) -> None:
    """Puste ciało żądania daje błąd walidacji."""
    assert client.post("/sources/url", json={}).status_code == 422


# --- Lista źródeł ----------------------------------------------------------


def test_lista_pustej_bazy_jest_pusta(baza_bez_api) -> None:
    """Brak źródeł to pusta lista i kod 200."""
    odpowiedz = client.get("/sources")

    assert odpowiedz.status_code == 200
    assert odpowiedz.json() == []


def test_lista_pokazuje_wgrane_zrodlo(baza_bez_api, pdf_raportu: bytes) -> None:
    """Po wgraniu PDF źródło jest widoczne na liście."""
    dodane = _wgraj_pdf(pdf_raportu).json()

    lista = client.get("/sources").json()

    assert len(lista) == 1
    assert lista[0]["id"] == dodane["id"]
    assert lista[0]["chunk_count"] == dodane["chunk_count"]


def test_lista_pokazuje_oba_rodzaje_zrodel(
    baza_bez_api, pdf_raportu: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PDF i strona www trafiają na jedną listę z właściwym typem."""
    _wgraj_pdf(pdf_raportu)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _odpowiedz_html())
    client.post("/sources/url", json={"url": URL_ARTYKULU})

    typy = {zrodlo["type"] for zrodlo in client.get("/sources").json()}

    assert typy == {"pdf", "url"}


# --- Usuwanie --------------------------------------------------------------


def test_usuniecie_zrodla_zwraca_liczbe_fragmentow(
    baza_bez_api, pdf_raportu: bytes
) -> None:
    """Usunięcie potwierdza, ile fragmentów zniknęło."""
    dodane = _wgraj_pdf(pdf_raportu).json()

    odpowiedz = client.delete(f"/sources/{dodane['id']}")

    assert odpowiedz.status_code == 200
    assert odpowiedz.json() == {
        "id": dodane["id"],
        "deleted_chunks": dodane["chunk_count"],
    }


def test_po_usunieciu_lista_jest_pusta(baza_bez_api, pdf_raportu: bytes) -> None:
    """Usunięte źródło znika z listy."""
    dodane = _wgraj_pdf(pdf_raportu).json()

    client.delete(f"/sources/{dodane['id']}")

    assert client.get("/sources").json() == []


def test_usuniecie_nieistniejacego_zrodla_zwraca_404(baza_bez_api) -> None:
    """Nieznany identyfikator daje 404 z czytelnym komunikatem."""
    odpowiedz = client.delete("/sources/nie-ma-takiego")

    assert odpowiedz.status_code == 404
    assert "nie-ma-takiego" in odpowiedz.json()["detail"]


def test_usuniecie_nie_rusza_drugiego_zrodla(
    baza_bez_api, pdf_raportu: bytes
) -> None:
    """Usuwamy jedno źródło, drugie zostaje."""
    pierwsze = _wgraj_pdf(pdf_raportu, nazwa="a.pdf").json()
    drugie = _wgraj_pdf(pdf_raportu, nazwa="b.pdf").json()

    client.delete(f"/sources/{pierwsze['id']}")

    pozostale = client.get("/sources").json()
    assert [zrodlo["id"] for zrodlo in pozostale] == [drugie["id"]]


# --- Dokumentacja ----------------------------------------------------------


def test_schemat_openapi_wymienia_endpointy_zrodel(baza_bez_api) -> None:
    """Wszystkie cztery endpointy ze SPEC są w dokumentacji."""
    sciezki = client.get("/openapi.json").json()["paths"]

    assert "/sources/pdf" in sciezki
    assert "/sources/url" in sciezki
    assert "/sources" in sciezki
    assert "/sources/{source_id}" in sciezki

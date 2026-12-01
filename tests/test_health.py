"""Testy endpointu kontrolnego /health i dokumentacji API.

Sprawdzają kryterium ukończenia Etapu 1: aplikacja startuje, /health
zwraca status ok, dokumentacja pod /docs działa.
"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_zwraca_status_ok() -> None:
    """Endpoint /health odpowiada kodem 200 i statusem "ok"."""
    odpowiedz = client.get("/health")

    assert odpowiedz.status_code == 200
    assert odpowiedz.json()["status"] == "ok"


def test_health_podaje_wersje_aplikacji() -> None:
    """Odpowiedź /health zawiera wersję aplikacji."""
    dane = client.get("/health").json()

    assert dane["version"] == app.version


def test_health_potwierdza_wczytanie_konfiguracji() -> None:
    """Odpowiedź /health dowodzi, że ustawienia z config.py się wczytały."""
    dane = client.get("/health").json()

    # Wartość pochodzi z Settings, więc jej obecność potwierdza,
    # że konfiguracja została odczytana bez błędu walidacji.
    assert int(dane["chunk_size"]) > 0


def test_dokumentacja_docs_dziala() -> None:
    """Strona /docs zwraca kod 200 (interaktywna dokumentacja Swagger UI)."""
    odpowiedz = client.get("/docs")

    assert odpowiedz.status_code == 200


def test_schemat_openapi_zawiera_endpoint_health() -> None:
    """Schemat OpenAPI wymienia endpoint /health."""
    schemat = client.get("/openapi.json").json()

    assert "/health" in schemat["paths"]

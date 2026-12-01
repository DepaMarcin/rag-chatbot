"""Testy modułu ustawień app/config.py."""

from pathlib import Path

from app.config import Settings, get_settings


def test_wartosci_domyslne_zgodne_ze_specyfikacja() -> None:
    """Domyślne parametry odpowiadają wartościom z SPEC (800/100/5)."""
    # _env_file=None pomija plik .env autora, żeby test sprawdzał
    # faktyczne wartości domyślne, a nie jego lokalną konfigurację.
    ustawienia = Settings(_env_file=None)

    assert ustawienia.chunk_size == 800
    assert ustawienia.chunk_overlap == 100
    assert ustawienia.top_k == 5


def test_klucze_api_domyslnie_puste() -> None:
    """Bez .env klucze API są pustymi napisami, a aplikacja wstaje."""
    ustawienia = Settings(_env_file=None)

    assert ustawienia.anthropic_api_key == ""
    assert ustawienia.openai_api_key == ""


def test_sciezka_bazy_wektorowej_jest_obiektem_path() -> None:
    """Ścieżka ChromaDB jest konwertowana na obiekt Path."""
    ustawienia = Settings(_env_file=None)

    assert isinstance(ustawienia.chroma_path, Path)


def test_zmienna_srodowiskowa_nadpisuje_wartosc_domyslna(monkeypatch) -> None:
    """Zmienna środowiskowa ma pierwszeństwo nad wartością domyślną."""
    monkeypatch.setenv("CHUNK_SIZE", "1234")

    ustawienia = Settings(_env_file=None)

    assert ustawienia.chunk_size == 1234


def test_get_settings_zwraca_ten_sam_obiekt() -> None:
    """get_settings() jest cache'owane — dwa wywołania dają ten sam obiekt."""
    assert get_settings() is get_settings()

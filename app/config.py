"""Ustawienia aplikacji wczytywane z pliku .env.

Jedno miejsce prawdy o konfiguracji. Dzięki pydantic-settings wartości
są walidowane przy starcie, więc literówka w .env ujawnia się od razu,
a nie dopiero w trakcie obsługi zapytania.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Zbiór ustawień aplikacji.

    Każde pole można nadpisać wpisem w pliku .env lub zmienną środowiskową
    o tej samej nazwie pisanej wielkimi literami (np. CHUNK_SIZE=1000).
    Wartości domyślne pozwalają uruchomić aplikację bez żadnego .env,
    co jest potrzebne na Etapie 1 — klucze API dochodzą od Etapu 3.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Klucze API (puste do Etapu 3; ustawia je autor ręcznie) ---
    anthropic_api_key: str = ""
    openai_api_key: str = ""

    # --- Parametry dzielenia tekstu na fragmenty (Etap 2) ---
    chunk_size: int = 800
    chunk_overlap: int = 100

    # --- Parametry wyszukiwania (Etap 3-4) ---
    top_k: int = 5

    # --- Ścieżka katalogu bazy wektorowej ChromaDB (Etap 3) ---
    chroma_path: Path = Path("./chroma_db")


@lru_cache
def get_settings() -> Settings:
    """Zwraca ustawienia aplikacji, wczytane raz i zapamiętane w cache.

    Plik .env czytamy tylko przy pierwszym wywołaniu. Kolejne wywołania
    dostają ten sam obiekt, więc konfiguracja jest spójna w całej
    aplikacji. W testach cache można wyczyścić: get_settings.cache_clear().

    Returns:
        Obiekt Settings z aktualną konfiguracją.
    """
    return Settings()

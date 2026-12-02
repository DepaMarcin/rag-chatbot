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

    # --- Dostęp do OpenAI ---
    # Jeden klucz obsługuje i model językowy, i model embeddingów
    # (SPEC sekcja 8). Pusty do Etapu 3 — wpisuje go autor w .env.
    openai_api_key: str = ""

    # --- Nazwy modeli (SPEC sekcja 3) ---
    # Trzymane w konfiguracji, a nie w kodzie, bo Etap 8 porównuje
    # wyniki zestawu testowego między modelami: zmiana nazwy w .env
    # nie wymaga wtedy ruszania kodu.
    openai_embedding_model: str = "text-embedding-3-small"
    openai_chat_model: str = "gpt-6.2-sol"
    openai_verify_model: str = "gpt-6-luna"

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

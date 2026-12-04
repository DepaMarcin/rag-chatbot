"""Jedno miejsce, w którym powstaje klient API OpenAI.

Zarówno embeddingi, jak i model językowy korzystają z tego samego klucza
(SPEC sekcja 8). Gdyby każdy modul tworzył klienta sam, komunikat o braku
klucza istniałby w dwóch kopiach i z czasem by się rozjechał.
"""

from functools import lru_cache

from openai import OpenAI

from app.config import get_settings


@lru_cache
def get_client() -> OpenAI:
    """Zwraca klienta API OpenAI, utworzonego raz na proces.

    Returns:
        Klient OpenAI z kluczem z konfiguracji.

    Raises:
        ValueError: Gdy w konfiguracji nie ma klucza API. Komunikat mówi
            wprost, co zrobić — brak klucza to najczęstszy błąd przy
            pierwszym uruchomieniu.
    """
    ustawienia = get_settings()

    if not ustawienia.openai_api_key:
        raise ValueError(
            "Brak klucza API OpenAI. Wpisz OPENAI_API_KEY w pliku .env "
            "(wzór w .env.example)."
        )

    return OpenAI(api_key=ustawienia.openai_api_key)

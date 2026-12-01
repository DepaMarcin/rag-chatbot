"""Aplikacja FastAPI czatbota RAG — definicja aplikacji i endpointy.

Etap 1 udostępnia wyłącznie endpoint kontrolny GET /health. Endpointy
źródeł (/sources) i rozmowy (/chat) dochodzą w kolejnych etapach,
zgodnie z SPEC sekcja 6.
"""

from fastapi import FastAPI

from app.config import Settings, get_settings

app = FastAPI(
    title="Czatbot RAG",
    description=(
        "Odpowiada na pytania o treść raportów i sprawozdań spółek "
        "giełdowych na podstawie wgranych źródeł, zawsze podając "
        "pochodzenie odpowiedzi. Nie formułuje rekomendacji "
        "inwestycyjnych."
    ),
    version="0.1.0",
)


@app.get("/health")
def health() -> dict[str, str]:
    """Sprawdza, czy aplikacja wstała i potrafi wczytać konfigurację.

    Endpoint kontrolny — używany ręcznie i w testach do potwierdzenia,
    że proces odpowiada. Odczyt ustawień jest tu celowy: gdyby plik .env
    zawierał błędną wartość, dowiemy się o tym z tego endpointu.

    Returns:
        Słownik ze statusem "ok" i wersją aplikacji.
    """
    settings: Settings = get_settings()
    return {
        "status": "ok",
        "version": app.version,
        # Potwierdzenie, że konfiguracja faktycznie się wczytała.
        "chunk_size": str(settings.chunk_size),
    }

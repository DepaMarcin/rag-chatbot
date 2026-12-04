"""Zamiana tekstu na wektory liczb (embeddingi) przez API OpenAI.

Embedding to lista liczb opisująca znaczenie tekstu. Dwa fragmenty
o podobnym sensie mają wektory blisko siebie, więc szukanie odpowiedzi
sprowadza się do szukania najbliższych wektorów — a nie do dopasowywania
słów. Dzięki temu pytanie „jaka była marża?" znajdzie fragment mówiący
o „zysku operacyjnym w relacji do przychodów".

Moduł pilnuje limitu 8192 tokenów na żądanie (SPEC sekcja 3). Fragmenty
po 800 znaków to około 200-300 tokenów, więc w jedno żądanie wchodzi ich
kilkadziesiąt — grupowanie oszczędza wywołania API i czas.
"""

from collections.abc import Iterator
from functools import lru_cache

import tiktoken
from openai import OpenAI, OpenAIError

from app.config import get_settings

# Embedding to po prostu lista liczb — alias dla czytelności podpisów.
Embedding = list[float]

# Limit tokenów na jedno żądanie do API (SPEC sekcja 3).
MAX_TOKENOW_NA_ZADANIE = 8192

# Limit liczby tekstów w jednym żądaniu, narzucony przez API OpenAI.
MAX_TEKSTOW_NA_ZADANIE = 2048

# Tokenizer używany przez modele embeddingowe OpenAI. Liczymy tokeny
# lokalnie, żeby nie wysłać żądania, które API i tak odrzuci.
NAZWA_TOKENIZERA = "cl100k_base"


@lru_cache
def _tokenizer() -> tiktoken.Encoding:
    """Zwraca tokenizer, wczytany raz i zapamiętany w cache."""
    return tiktoken.get_encoding(NAZWA_TOKENIZERA)


def count_tokens(text: str) -> int:
    """Liczy tokeny w tekście.

    Token to kawałek wyrazu — w polskim tekście zwykle 2-4 znaki.
    Liczymy dokładnie, a nie szacujemy z długości, bo przekroczenie
    limitu kończy się błędem z API, a nie łagodnym obcięciem.

    Args:
        text: Tekst do policzenia.

    Returns:
        Liczba tokenów.
    """
    return len(_tokenizer().encode(text))


@lru_cache
def _klient() -> OpenAI:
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


def _grupuj_w_zadania(texts: list[str]) -> Iterator[list[str]]:
    """Dzieli listę tekstów na grupy mieszczące się w limitach API.

    Grupa jest zamykana, gdy dodanie kolejnego tekstu przekroczyłoby
    limit tokenów albo limit liczby tekstów.

    Args:
        texts: Teksty do pogrupowania.

    Yields:
        Kolejne grupy tekstów, każda gotowa do jednego żądania.

    Raises:
        ValueError: Gdy pojedynczy tekst sam przekracza limit tokenów —
            wtedy żadne grupowanie nie pomoże i trzeba go podzielić.
    """
    biezaca: list[str] = []
    tokeny_biezacej = 0

    for tekst in texts:
        tokeny = count_tokens(tekst)

        if tokeny > MAX_TOKENOW_NA_ZADANIE:
            raise ValueError(
                f"Pojedynczy tekst ma {tokeny} tokenów i nie zmieści się "
                f"w limicie {MAX_TOKENOW_NA_ZADANIE} na żądanie. "
                f"Podziel go na mniejsze fragmenty."
            )

        przekroczy_tokeny = tokeny_biezacej + tokeny > MAX_TOKENOW_NA_ZADANIE
        przekroczy_liczbe = len(biezaca) >= MAX_TEKSTOW_NA_ZADANIE

        if biezaca and (przekroczy_tokeny or przekroczy_liczbe):
            yield biezaca
            biezaca = []
            tokeny_biezacej = 0

        biezaca.append(tekst)
        tokeny_biezacej += tokeny

    if biezaca:
        yield biezaca


def embed_texts(texts: list[str], model: str | None = None) -> list[Embedding]:
    """Liczy embeddingi dla listy tekstów.

    Teksty są grupowane w żądania mieszczące się w limicie 8192 tokenów.
    Kolejność wyników odpowiada kolejności wejścia — na tym opiera się
    zapis do bazy wektorowej, gdzie i-ty wektor należy do i-tego
    fragmentu.

    Args:
        texts: Teksty do zamiany na wektory. Pusta lista daje pustą listę
            bez wywołania API.
        model: Nazwa modelu; None bierze wartość z konfiguracji
            (OPENAI_EMBEDDING_MODEL).

    Returns:
        Lista wektorów w kolejności wejścia.

    Raises:
        ValueError: Gdy brakuje klucza API, gdy któryś tekst jest pusty,
            gdy pojedynczy tekst przekracza limit tokenów albo gdy API
            zwróciło błąd.
    """
    if not texts:
        return []

    if any(not tekst or not tekst.strip() for tekst in texts):
        raise ValueError(
            "Pusty tekst nie ma embeddingu — API OpenAI odrzuca takie "
            "żądanie. Odfiltruj puste fragmenty przed wywołaniem."
        )

    nazwa_modelu = model if model is not None else (
        get_settings().openai_embedding_model
    )
    klient = _klient()

    wektory: list[Embedding] = []
    for grupa in _grupuj_w_zadania(texts):
        try:
            odpowiedz = klient.embeddings.create(
                model=nazwa_modelu, input=grupa
            )
        except OpenAIError as blad:
            raise ValueError(
                f"API OpenAI odrzuciło żądanie embeddingów "
                f"(model {nazwa_modelu}): {blad}"
            ) from blad

        # API nie gwarantuje kolejności w odpowiedzi, ale każdy element
        # ma pole index wskazujące pozycję w żądaniu.
        po_kolei = sorted(odpowiedz.data, key=lambda element: element.index)
        wektory.extend(element.embedding for element in po_kolei)

    return wektory


def embed_query(text: str, model: str | None = None) -> Embedding:
    """Liczy embedding jednego tekstu — zwykle pytania użytkownika.

    Args:
        text: Tekst do zamiany na wektor.
        model: Nazwa modelu; None bierze wartość z konfiguracji.

    Returns:
        Wektor opisujący tekst.

    Raises:
        ValueError: Gdy tekst jest pusty albo gdy API zwróciło błąd.
    """
    if not text or not text.strip():
        raise ValueError("Pytanie jest puste — nie ma czego szukać.")

    return embed_texts([text], model=model)[0]

"""Testy liczenia embeddingów.

Żaden test nie woła API OpenAI — klient jest podmieniany. Sprawdzamy
własną logikę: liczenie tokenów, grupowanie w żądania mieszczące się
w limicie 8192 tokenów, zachowanie kolejności wyników i komunikaty
błędów.
"""

import pytest
from openai import OpenAIError

from app.config import get_settings
from app.openai_client import get_client
from app.retrieval import embeddings


class _Element:
    """Jeden embedding w odpowiedzi API, z pozycją w żądaniu."""

    def __init__(self, index: int, embedding: list[float]) -> None:
        self.index = index
        self.embedding = embedding


class _Odpowiedz:
    """Odpowiedź API z listą embeddingów."""

    def __init__(self, data: list[_Element]) -> None:
        self.data = data


class KlientZastepczy:
    """Zamiennik klienta OpenAI, który zapisuje otrzymane żądania.

    Zwraca wektor zależny od długości tekstu, więc wynik da się
    sprawdzić, a lista `zadania` pozwala policzyć, ile razy kod
    sięgnąłby do API.
    """

    def __init__(self, odwroc_kolejnosc: bool = False) -> None:
        self.zadania: list[list[str]] = []
        self.odwroc_kolejnosc = odwroc_kolejnosc

    @property
    def embeddings(self) -> "KlientZastepczy":
        """Pozwala wołać klient.embeddings.create, jak prawdziwe SDK."""
        return self

    def create(self, model: str, input: list[str]) -> _Odpowiedz:
        """Zwraca sztuczne embeddingi dla przekazanych tekstów."""
        self.zadania.append(list(input))

        dane = [
            _Element(indeks, [float(len(tekst)), 1.0])
            for indeks, tekst in enumerate(input)
        ]

        if self.odwroc_kolejnosc:
            # API nie gwarantuje kolejności w odpowiedzi — sprawdzamy,
            # czy kod sortuje po polu index.
            dane.reverse()

        return _Odpowiedz(dane)


@pytest.fixture
def klient(monkeypatch: pytest.MonkeyPatch) -> KlientZastepczy:
    """Podstawia zamiennik klienta OpenAI w module embeddings."""
    zastepczy = KlientZastepczy()
    monkeypatch.setattr(embeddings, "get_client", lambda: zastepczy)
    return zastepczy


# --- Liczenie tokenów ------------------------------------------------------


def test_limit_tokenow_zgodny_ze_specyfikacja() -> None:
    """Limit na żądanie to 8192 tokeny (SPEC sekcja 3)."""
    assert embeddings.MAX_TOKENOW_NA_ZADANIE == 8192


def test_liczy_tokeny_w_tekscie() -> None:
    """Tekst niepusty ma dodatnią liczbę tokenów, pusty zerową."""
    assert embeddings.count_tokens("Przychody wzrosły o 16,5 procent.") > 0
    assert embeddings.count_tokens("") == 0


def test_dluzszy_tekst_ma_wiecej_tokenow() -> None:
    """Liczba tokenów rośnie z długością tekstu."""
    krotki = embeddings.count_tokens("zysk operacyjny")
    dlugi = embeddings.count_tokens("zysk operacyjny " * 20)

    assert dlugi > krotki


# --- Grupowanie w żądania --------------------------------------------------


def test_krotka_lista_idzie_w_jednym_zadaniu(klient: KlientZastepczy) -> None:
    """Kilka krótkich fragmentów mieści się w jednym wywołaniu API."""
    embeddings.embed_texts(["pierwszy fragment", "drugi fragment"])

    assert len(klient.zadania) == 1
    assert klient.zadania[0] == ["pierwszy fragment", "drugi fragment"]


def test_przekroczenie_limitu_dzieli_na_kilka_zadan(
    klient: KlientZastepczy, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gdy teksty nie mieszczą się w limicie, powstaje więcej żądań."""
    # Obniżamy limit, żeby nie budować tekstu na 8192 tokeny.
    monkeypatch.setattr(embeddings, "MAX_TOKENOW_NA_ZADANIE", 10)

    embeddings.embed_texts(["jeden dwa trzy"] * 5)

    assert len(klient.zadania) > 1
    # Żadna grupa nie przekracza limitu.
    for grupa in klient.zadania:
        tokeny = sum(embeddings.count_tokens(t) for t in grupa)
        assert tokeny <= 10


def test_limit_liczby_tekstow_dzieli_na_zadania(
    klient: KlientZastepczy, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Grupa jest zamykana także po przekroczeniu limitu liczby tekstów."""
    monkeypatch.setattr(embeddings, "MAX_TEKSTOW_NA_ZADANIE", 3)

    embeddings.embed_texts(["a"] * 7)

    assert [len(g) for g in klient.zadania] == [3, 3, 1]


def test_wszystkie_fragmenty_trafiaja_do_api(
    klient: KlientZastepczy, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Podział na żądania nie gubi ani nie duplikuje tekstów."""
    monkeypatch.setattr(embeddings, "MAX_TEKSTOW_NA_ZADANIE", 2)
    teksty = [f"fragment numer {i}" for i in range(7)]

    embeddings.embed_texts(teksty)

    wyslane = [t for grupa in klient.zadania for t in grupa]
    assert wyslane == teksty


def test_tekst_ponad_limit_zglasza_blad(klient: KlientZastepczy) -> None:
    """Pojedynczy tekst ponad limit daje czytelny błąd.

    Grupowanie nic tu nie pomoże — trzeba podzielić sam tekst.
    """
    ogromny = "token " * 9000

    with pytest.raises(ValueError, match="nie zmieści się w limicie"):
        embeddings.embed_texts([ogromny])


# --- Wyniki ----------------------------------------------------------------


def test_zwraca_wektor_na_kazdy_tekst(klient: KlientZastepczy) -> None:
    """Liczba wektorów odpowiada liczbie tekstów."""
    wektory = embeddings.embed_texts(["aaa", "bb", "c"])

    assert len(wektory) == 3


def test_zachowuje_kolejnosc_mimo_przemieszanej_odpowiedzi(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wektory wracają w kolejności wejścia, nie w kolejności odpowiedzi.

    Na tym opiera się zapis do bazy: i-ty wektor musi należeć do i-tego
    fragmentu. Gdyby kolejność się rozjechała, fragmenty dostałyby cudze
    embeddingi i wyszukiwanie zwracałoby bzdury — po cichu, bez błędu.
    """
    zastepczy = KlientZastepczy(odwroc_kolejnosc=True)
    monkeypatch.setattr(embeddings, "get_client", lambda: zastepczy)

    wektory = embeddings.embed_texts(["aaa", "bb", "c"])

    # Pierwsza składowa sztucznego wektora to długość tekstu.
    assert [wektor[0] for wektor in wektory] == [3.0, 2.0, 1.0]


def test_pusta_lista_nie_woła_api(klient: KlientZastepczy) -> None:
    """Pusta lista daje pustą listę bez sięgania do API."""
    assert embeddings.embed_texts([]) == []
    assert klient.zadania == []


def test_embed_query_zwraca_jeden_wektor(klient: KlientZastepczy) -> None:
    """embed_query zwraca sam wektor, nie listę jednoelementową."""
    wektor = embeddings.embed_query("jaka była marża operacyjna?")

    assert isinstance(wektor, list)
    assert isinstance(wektor[0], float)


def test_uzywa_modelu_z_konfiguracji(klient: KlientZastepczy) -> None:
    """Bez podanej nazwy modelu brana jest wartość z konfiguracji."""
    przechwycone: dict[str, str] = {}

    def create(model: str, input: list[str]) -> _Odpowiedz:
        przechwycone["model"] = model
        return _Odpowiedz([_Element(0, [1.0])])

    klient.create = create  # type: ignore[method-assign]

    embeddings.embed_texts(["tekst"])

    assert przechwycone["model"] == get_settings().openai_embedding_model


def test_mozna_wskazac_inny_model(klient: KlientZastepczy) -> None:
    """Parametr model nadpisuje wartość z konfiguracji."""
    przechwycone: dict[str, str] = {}

    def create(model: str, input: list[str]) -> _Odpowiedz:
        przechwycone["model"] = model
        return _Odpowiedz([_Element(0, [1.0])])

    klient.create = create  # type: ignore[method-assign]

    embeddings.embed_texts(["tekst"], model="inny-model")

    assert przechwycone["model"] == "inny-model"


# --- Obsługa błędów --------------------------------------------------------


@pytest.mark.parametrize("zly_tekst", ["", "   ", "\n"])
def test_pusty_tekst_zglasza_blad(
    klient: KlientZastepczy, zly_tekst: str
) -> None:
    """Pusty fragment jest odrzucany przed wysłaniem żądania.

    API OdrzucIłoby je samo, ale wtedy stracilibyśmy całe żądanie —
    razem z poprawnymi fragmentami z tej samej grupy.
    """
    with pytest.raises(ValueError, match="Pusty tekst"):
        embeddings.embed_texts(["poprawny fragment", zly_tekst])

    assert klient.zadania == []


def test_puste_pytanie_zglasza_blad(klient: KlientZastepczy) -> None:
    """embed_query odrzuca puste pytanie."""
    with pytest.raises(ValueError, match="Pytanie jest puste"):
        embeddings.embed_query("   ")


def test_blad_api_zamienia_sie_w_valueerror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wyjątek z SDK OpenAI jest tłumaczony na ValueError z nazwą modelu."""

    class KlientWybuchajacy:
        @property
        def embeddings(self) -> "KlientWybuchajacy":
            return self

        def create(self, model: str, input: list[str]) -> None:
            raise OpenAIError("limit przekroczony")

    monkeypatch.setattr(embeddings, "get_client", lambda: KlientWybuchajacy())

    with pytest.raises(ValueError, match="API OpenAI odrzuciło żądanie"):
        embeddings.embed_texts(["tekst"])


def test_brak_klucza_api_zglasza_czytelny_blad(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bez OPENAI_API_KEY komunikat mówi wprost, co zrobić.

    To najczęstszy błąd przy pierwszym uruchomieniu, więc nie może
    kończyć się niezrozumiałym wyjątkiem z biblioteki.
    """
    monkeypatch.setenv("OPENAI_API_KEY", "")
    get_settings.cache_clear()
    get_client.cache_clear()

    try:
        with pytest.raises(ValueError, match="Brak klucza API OpenAI"):
            embeddings.embed_texts(["tekst"])
    finally:
        get_settings.cache_clear()
        get_client.cache_clear()

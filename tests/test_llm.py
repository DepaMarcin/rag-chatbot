"""Testy wywołania modelu językowego i odczytu przypisów.

Klient API jest podmieniany, więc testy nie wołają modelu: nie kosztują,
nie wymagają klucza i dają ten sam wynik za każdym razem. Sprawdzamy
własną logikę — odczyt numerów przypisów, rozpoznanie braku odpowiedzi,
pominięcie wywołania przy pustej liście fragmentów i tłumaczenie błędów.
"""

import pytest
from openai import OpenAIError

from app.config import get_settings
from app.generation import llm
from app.generation.prompts import BRAK_INFORMACJI
from app.retrieval.vector_store import SearchResult


class _Wiadomosc:
    def __init__(self, content: str | None) -> None:
        self.content = content


class _Wybor:
    def __init__(self, content: str | None) -> None:
        self.message = _Wiadomosc(content)


class _Zuzycie:
    def __init__(self, prompt_tokens: int, completion_tokens: int) -> None:
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens


class _Odpowiedz:
    def __init__(self, content: str | None) -> None:
        self.choices = [_Wybor(content)]
        self.usage = _Zuzycie(prompt_tokens=120, completion_tokens=30)


class KlientCzatu:
    """Zamiennik klienta OpenAI, który zapisuje otrzymane wywołania."""

    def __init__(self, tresc: str = "Marża wyniosła 11,5 procent [1].") -> None:
        self.tresc = tresc
        self.wywolania: list[dict] = []

    @property
    def chat(self) -> "KlientCzatu":
        return self

    @property
    def completions(self) -> "KlientCzatu":
        return self

    def create(self, **kwargs) -> _Odpowiedz:
        self.wywolania.append(kwargs)
        return _Odpowiedz(self.tresc)


@pytest.fixture
def model_zastepczy(monkeypatch: pytest.MonkeyPatch) -> KlientCzatu:
    """Podstawia zamiennik klienta OpenAI w module llm."""
    klient = KlientCzatu()
    monkeypatch.setattr(llm, "get_client", lambda: klient)
    return klient


# --- Odczyt przypisów ------------------------------------------------------


def test_odczytuje_numery_przypisow() -> None:
    """Numery w nawiasach kwadratowych trafiają na listę."""
    assert llm.parse_citations("Zysk wzrósł [1]. Dług spadł [2].", 3) == [1, 2]


def test_przypisy_sa_w_kolejnosci_wystapienia() -> None:
    """Kolejność odpowiada pierwszemu wystąpieniu w tekście.

    To kolejność, w jakiej przypisy pokaże interfejs.
    """
    assert llm.parse_citations("Najpierw [3], potem [1].", 3) == [3, 1]


def test_powtorzony_przypis_wystepuje_raz() -> None:
    """Ten sam fragment cytowany dwa razy daje jedną pozycję."""
    assert llm.parse_citations("Raz [2], dwa [2], trzy [2].", 2) == [2]


def test_przypis_poza_zakresem_jest_odrzucany() -> None:
    """Numer wskazujący fragment, którego nie podano, jest pomijany.

    Model, który przy pięciu fragmentach cytuje [7], wskazuje źródło,
    którego nie widział — interfejs otwierałby nieistniejący przypis.
    """
    assert llm.parse_citations("Treść [1] i [7] oraz [0].", 5) == [1]


def test_brak_przypisow_daje_pusta_liste() -> None:
    """Odpowiedź bez przypisów daje pustą listę, nie błąd."""
    assert llm.parse_citations("Odpowiedź bez żadnych numerów.", 3) == []


def test_kilka_przypisow_przy_jednym_twierdzeniu() -> None:
    """Zapis [1][3] jest odczytywany jako dwa przypisy."""
    assert llm.parse_citations("Twierdzenie [1][3].", 3) == [1, 3]


# --- Brak odpowiedzi w źródłach --------------------------------------------


def test_pusta_lista_fragmentow_nie_wola_api(
    model_zastepczy: KlientCzatu,
) -> None:
    """Pytanie bez materiału nie trafia do modelu.

    Nie ma na czym się oprzeć, więc wywołanie byłoby zapłatą za
    zgadywanie — a instrukcja i tak kazałaby zgłosić brak informacji.
    """
    odpowiedz = llm.answer_question("Cokolwiek?", [])

    assert odpowiedz.text == BRAK_INFORMACJI
    assert odpowiedz.has_answer is False
    assert odpowiedz.cited_fragments == []
    assert model_zastepczy.wywolania == []


def test_rozpoznaje_zgloszony_brak_odpowiedzi(
    monkeypatch: pytest.MonkeyPatch, wyniki_przykladowe: list[SearchResult]
) -> None:
    """Gdy model zgłasza brak informacji, has_answer jest False."""
    monkeypatch.setattr(
        llm, "get_client", lambda: KlientCzatu(tresc=BRAK_INFORMACJI)
    )

    odpowiedz = llm.answer_question("Ile ma pracowników?", wyniki_przykladowe)

    assert odpowiedz.has_answer is False


def test_rozpoznaje_brak_odpowiedzi_mimo_dodatkowej_interpunkcji(
    monkeypatch: pytest.MonkeyPatch, wyniki_przykladowe: list[SearchResult]
) -> None:
    """Dodana kropka albo cudzysłów nie psuje rozpoznania.

    Model potrafi lekko zmienić zapis, a od tego zależy znacznik braku
    wiedzy w interfejsie i statystyka w Etapie 8.
    """
    monkeypatch.setattr(
        llm,
        "get_client",
        lambda: KlientCzatu(tresc=f'"{BRAK_INFORMACJI}".'),
    )

    assert llm.answer_question("Pytanie?", wyniki_przykladowe).has_answer is False


def test_zwykla_odpowiedz_ma_has_answer_true(
    model_zastepczy: KlientCzatu, wyniki_przykladowe: list[SearchResult]
) -> None:
    """Odpowiedź merytoryczna nie jest brana za brak wiedzy."""
    assert llm.answer_question("Jaka marża?", wyniki_przykladowe).has_answer is True


# --- Zwykłe odpowiadanie ---------------------------------------------------


def test_zwraca_tresc_i_przypisy(
    model_zastepczy: KlientCzatu, wyniki_przykladowe: list[SearchResult]
) -> None:
    """Odpowiedź niesie treść modelu i odczytane numery przypisów."""
    odpowiedz = llm.answer_question("Jaka marża?", wyniki_przykladowe)

    assert odpowiedz.text == "Marża wyniosła 11,5 procent [1]."
    assert odpowiedz.cited_fragments == [1]


def test_wysyla_fragmenty_i_pytanie_do_modelu(
    model_zastepczy: KlientCzatu, wyniki_przykladowe: list[SearchResult]
) -> None:
    """W żądaniu są instrukcja systemowa, fragmenty i pytanie."""
    llm.answer_question("Ile wyniósł dług netto?", wyniki_przykladowe)

    wiadomosci = model_zastepczy.wywolania[0]["messages"]
    assert [w["role"] for w in wiadomosci] == ["system", "user"]
    assert "Ile wyniósł dług netto?" in wiadomosci[1]["content"]
    assert "Dlug netto wyniosl 402,7 mln zl" in wiadomosci[1]["content"]


def test_nie_przekazuje_parametru_temperature(
    model_zastepczy: KlientCzatu, wyniki_przykladowe: list[SearchResult]
) -> None:
    """Parametr temperature nie jest wysyłany.

    Model gpt-6.2-sol odrzuca temperature=0 komunikatem „Only the
    default (1) value is supported", więc podanie go kończyłoby każde
    pytanie błędem 400. Sprawdzone na prawdziwym API.
    """
    llm.answer_question("Pytanie?", wyniki_przykladowe)

    assert "temperature" not in model_zastepczy.wywolania[0]


def test_uzywa_modelu_z_konfiguracji(
    model_zastepczy: KlientCzatu, wyniki_przykladowe: list[SearchResult]
) -> None:
    """Bez podanej nazwy brana jest wartość z konfiguracji."""
    odpowiedz = llm.answer_question("Pytanie?", wyniki_przykladowe)

    assert odpowiedz.model == get_settings().openai_chat_model
    assert model_zastepczy.wywolania[0]["model"] == odpowiedz.model


def test_mozna_wskazac_inny_model(
    model_zastepczy: KlientCzatu, wyniki_przykladowe: list[SearchResult]
) -> None:
    """Parametr model nadpisuje konfigurację — potrzebne w Etapie 8."""
    odpowiedz = llm.answer_question(
        "Pytanie?", wyniki_przykladowe, model="inny-model"
    )

    assert odpowiedz.model == "inny-model"
    assert model_zastepczy.wywolania[0]["model"] == "inny-model"


def test_zapisuje_zuzycie_tokenow(
    model_zastepczy: KlientCzatu, wyniki_przykladowe: list[SearchResult]
) -> None:
    """Liczba tokenów z odpowiedzi API jest zachowana.

    Etap 8 porównuje przebiegi zestawu testowego — wtedy przydaje się
    wiedza, ile każdy przebieg kosztował.
    """
    odpowiedz = llm.answer_question("Pytanie?", wyniki_przykladowe)

    assert odpowiedz.prompt_tokens == 120
    assert odpowiedz.completion_tokens == 30


# --- Obsługa błędów --------------------------------------------------------


@pytest.mark.parametrize("zle_pytanie", ["", "   ", "\n"])
def test_puste_pytanie_zglasza_blad(
    model_zastepczy: KlientCzatu,
    wyniki_przykladowe: list[SearchResult],
    zle_pytanie: str,
) -> None:
    """Puste pytanie jest odrzucane przed wywołaniem modelu."""
    with pytest.raises(ValueError, match="Pytanie jest puste"):
        llm.answer_question(zle_pytanie, wyniki_przykladowe)

    assert model_zastepczy.wywolania == []


def test_blad_api_zamienia_sie_w_valueerror(
    monkeypatch: pytest.MonkeyPatch, wyniki_przykladowe: list[SearchResult]
) -> None:
    """Wyjątek z SDK OpenAI jest tłumaczony na ValueError z nazwą modelu."""

    class KlientWybuchajacy:
        @property
        def chat(self):
            return self

        @property
        def completions(self):
            return self

        def create(self, **kwargs):
            raise OpenAIError("model niedostępny")

    monkeypatch.setattr(llm, "get_client", lambda: KlientWybuchajacy())

    with pytest.raises(ValueError, match="API OpenAI odrzuciło żądanie"):
        llm.answer_question("Pytanie?", wyniki_przykladowe)


@pytest.mark.parametrize("pusta_tresc", [None, "", "   "])
def test_pusta_odpowiedz_modelu_zglasza_blad(
    monkeypatch: pytest.MonkeyPatch,
    wyniki_przykladowe: list[SearchResult],
    pusta_tresc: str | None,
) -> None:
    """Pusta treść od modelu daje błąd, a nie pustą odpowiedź.

    Bez tego użytkownik dostałby puste pole i nie wiedziałby, czy model
    nic nie znalazł, czy coś się zepsuło.
    """
    monkeypatch.setattr(
        llm, "get_client", lambda: KlientCzatu(tresc=pusta_tresc)
    )

    with pytest.raises(ValueError, match="zwrócił pustą odpowiedź"):
        llm.answer_question("Pytanie?", wyniki_przykladowe)

"""Testy drugiego przejścia: oceny zdań odpowiedzi (Etap 7).

Model jest podmieniany, więc testy sprawdzają własną logikę modułu:
odczyt JSON-a, sprowadzanie etykiet do trzech dozwolonych i odnajdywanie
zwróconych zdań w tekście odpowiedzi. Zachowanie samego gpt-6-luna
sprawdzono osobno, poza zestawem testów — opis w ARCHITECTURE.md.
"""

import json

import pytest
from openai import OpenAIError

from app.generation import verifier
from app.generation.prompts import (
    BEZ_POTWIERDZENIA,
    CZESCIOWO,
    POTWIERDZONE,
    SYSTEM_PROMPT_WERYFIKACJI,
    build_verification_messages,
)

ODPOWIEDZ = (
    "Marża operacyjna wyniosła 11,5 procent. [1] "
    "Zarząd planuje przejęcie konkurenta w 2026 roku."
)


class _Wiadomosc:
    def __init__(self, content: str) -> None:
        self.content = content


class _Wybor:
    def __init__(self, content: str) -> None:
        self.message = _Wiadomosc(content)


class _Zuzycie:
    prompt_tokens = 229
    completion_tokens = 221


class _Odpowiedz:
    def __init__(self, content: str) -> None:
        self.choices = [_Wybor(content)]
        self.usage = _Zuzycie()


class KlientWeryfikujacy:
    """Zamiennik klienta OpenAI zwracający ustaloną ocenę."""

    def __init__(self, tresc: str) -> None:
        self.tresc = tresc
        self.wywolania: list[dict] = []

    @property
    def chat(self) -> "KlientWeryfikujacy":
        return self

    @property
    def completions(self) -> "KlientWeryfikujacy":
        return self

    def create(self, **kwargs) -> _Odpowiedz:
        self.wywolania.append(kwargs)
        return _Odpowiedz(self.tresc)


def zbuduj_ocene(*zdania: tuple[str, str, str]) -> str:
    """Składa JSON w formacie, jakiego oczekuje weryfikator.

    Args:
        zdania: Trójki (zdanie, ocena, uzasadnienie).

    Returns:
        Treść JSON gotowa do zwrócenia przez zamiennik klienta.
    """
    return json.dumps(
        {
            "zdania": [
                {"zdanie": zdanie, "ocena": ocena, "uzasadnienie": powod}
                for zdanie, ocena, powod in zdania
            ]
        },
        ensure_ascii=False,
    )


@pytest.fixture
def model_weryfikujacy(monkeypatch: pytest.MonkeyPatch):
    """Podmienia model oceniający na zamiennik o ustalonej odpowiedzi."""

    def ustaw(tresc: str) -> KlientWeryfikujacy:
        klient = KlientWeryfikujacy(tresc)
        monkeypatch.setattr(verifier, "get_client", lambda: klient)
        return klient

    return ustaw


# --- Odczyt odpowiedzi modelu ----------------------------------------------


def test_odczyt_poprawnego_json_a_daje_liste_zdan() -> None:
    """Poprawny JSON zamienia się w listę słowników."""
    tresc = zbuduj_ocene(("Zdanie.", POTWIERDZONE, "Widać we fragmencie."))

    assert verifier._odczytaj_zdania(tresc) == [
        {
            "zdanie": "Zdanie.",
            "ocena": POTWIERDZONE,
            "uzasadnienie": "Widać we fragmencie.",
        }
    ]


def test_odczyt_niepoprawnego_json_a_podnosi_valueerror() -> None:
    """Treść, która nie jest JSON-em, kończy się czytelnym błędem."""
    with pytest.raises(ValueError, match="JSON"):
        verifier._odczytaj_zdania("Oczywiście! Oto ocena:")


def test_odczyt_json_a_bez_listy_zdan_podnosi_valueerror() -> None:
    """JSON o innej strukturze też jest odrzucany."""
    with pytest.raises(ValueError, match="zdań"):
        verifier._odczytaj_zdania('{"ocena": "potwierdzone"}')


def test_odczyt_pomija_pozycje_nie_bedace_obiektami() -> None:
    """Napis zamiast obiektu w liście nie wywraca odczytu."""
    tresc = '{"zdania": ["samo zdanie", {"zdanie": "Drugie."}]}'

    assert verifier._odczytaj_zdania(tresc) == [{"zdanie": "Drugie."}]


# --- Etykiety --------------------------------------------------------------


@pytest.mark.parametrize(
    "etykieta", [POTWIERDZONE, CZESCIOWO, BEZ_POTWIERDZENIA]
)
def test_dozwolone_etykiety_przechodza_bez_zmian(etykieta: str) -> None:
    """Każda z trzech etykiet ze SPEC jest przyjmowana."""
    assert verifier._popraw_etykiete(etykieta) == etykieta


@pytest.mark.parametrize(
    "etykieta", ["pewne", "", None, 7, "POTWIERDZONE!", "prawie potwierdzone"]
)
def test_nieznana_etykieta_znaczy_brak_potwierdzenia(etykieta) -> None:
    """Przy wątpliwości zdanie trafia do sprawdzenia, a nie przechodzi."""
    assert verifier._popraw_etykiete(etykieta) == BEZ_POTWIERDZENIA


def test_etykieta_z_bialymi_znakami_jest_przycinana() -> None:
    """Spacja wokół etykiety nie dyskwalifikuje oceny."""
    assert verifier._popraw_etykiete("  czesciowo  ") == CZESCIOWO


# --- Dopasowanie zdań do tekstu odpowiedzi ---------------------------------


def test_zdania_dostaja_przesuniecia_w_tekscie_odpowiedzi() -> None:
    """Zakres każdego zdania wycina z odpowiedzi dokładnie to zdanie."""
    zdania = [
        {"zdanie": "Marża operacyjna wyniosła 11,5 procent. [1]", "ocena": POTWIERDZONE},
        {
            "zdanie": "Zarząd planuje przejęcie konkurenta w 2026 roku.",
            "ocena": BEZ_POTWIERDZENIA,
        },
    ]

    oceny = verifier._dopasuj_zdania(ODPOWIEDZ, zdania)

    assert len(oceny) == 2
    for ocena in oceny:
        assert ODPOWIEDZ[ocena.start_char : ocena.end_char] == ocena.sentence


def test_dwa_identyczne_zdania_dostaja_rozne_pozycje() -> None:
    """Powtórzone zdanie nie wskazuje dwa razy tego samego miejsca."""
    odpowiedz = "Tak jest. Tak jest."
    zdania = [{"zdanie": "Tak jest."}, {"zdanie": "Tak jest."}]

    pierwsze, drugie = verifier._dopasuj_zdania(odpowiedz, zdania)

    assert pierwsze.start_char == 0
    assert drugie.start_char == 10


def test_zdanie_przepisane_niedokladnie_zostaje_bez_pozycji() -> None:
    """Gdy model zmieni zapis, zdanie nadal jest oceniane."""
    zdania = [{"zdanie": "Marza operacyjna wyniosla 11,5%.", "ocena": CZESCIOWO}]

    (ocena,) = verifier._dopasuj_zdania(ODPOWIEDZ, zdania)

    assert ocena.start_char is None
    assert ocena.end_char is None
    assert ocena.label == CZESCIOWO


def test_puste_zdania_sa_pomijane() -> None:
    """Pusty wpis nie trafia na listę ocen."""
    zdania = [{"zdanie": "   ", "ocena": POTWIERDZONE}, {"zdanie": "Tak."}]

    assert len(verifier._dopasuj_zdania("Tak.", zdania)) == 1


# --- Pełne wywołanie -------------------------------------------------------


def test_weryfikacja_zwraca_oceny_i_liczy_zdania_bez_pokrycia(
    model_weryfikujacy, wyniki_przykladowe
) -> None:
    """Zdania inne niż potwierdzone są policzone w polu unsupported."""
    model_weryfikujacy(
        zbuduj_ocene(
            ("Marża operacyjna wyniosła 11,5 procent. [1]", POTWIERDZONE, "Jest."),
            (
                "Zarząd planuje przejęcie konkurenta w 2026 roku.",
                BEZ_POTWIERDZENIA,
                "Fragmenty nie wspominają o przejęciu.",
            ),
        )
    )

    ocena = verifier.verify_answer(ODPOWIEDZ, wyniki_przykladowe)

    assert [zdanie.label for zdanie in ocena.sentences] == [
        POTWIERDZONE,
        BEZ_POTWIERDZENIA,
    ]
    assert ocena.unsupported == 1
    assert ocena.sentences[1].explanation.startswith("Fragmenty nie")


def test_czesciowe_potwierdzenie_tez_liczy_sie_jako_zastrzezenie(
    model_weryfikujacy, wyniki_przykladowe
) -> None:
    """Pole unsupported zlicza wszystko, co nie jest potwierdzone."""
    model_weryfikujacy(
        zbuduj_ocene(("Marża operacyjna wyniosła 11,5 procent. [1]", CZESCIOWO, "."))
    )

    ocena = verifier.verify_answer(ODPOWIEDZ, wyniki_przykladowe)

    assert ocena.unsupported == 1


def test_weryfikacja_wysyla_instrukcje_i_wymusza_json(
    model_weryfikujacy, wyniki_przykladowe
) -> None:
    """Żądanie niesie instrukcję weryfikacji i wymuszony format JSON."""
    klient = model_weryfikujacy(zbuduj_ocene(("Zdanie.", POTWIERDZONE, ".")))

    verifier.verify_answer(ODPOWIEDZ, wyniki_przykladowe)

    wywolanie = klient.wywolania[0]
    assert wywolanie["response_format"] == {"type": "json_object"}
    assert wywolanie["messages"][0]["content"] == SYSTEM_PROMPT_WERYFIKACJI
    assert ODPOWIEDZ in wywolanie["messages"][1]["content"]


def test_weryfikacja_bierze_model_z_konfiguracji(
    model_weryfikujacy, wyniki_przykladowe
) -> None:
    """Domyślnie idzie model z OPENAI_VERIFY_MODEL."""
    klient = model_weryfikujacy(zbuduj_ocene(("Zdanie.", POTWIERDZONE, ".")))

    ocena = verifier.verify_answer(ODPOWIEDZ, wyniki_przykladowe)

    assert ocena.model == "gpt-6-luna"
    assert klient.wywolania[0]["model"] == "gpt-6-luna"


def test_mozna_wskazac_inny_model(
    model_weryfikujacy, wyniki_przykladowe
) -> None:
    """Nazwę modelu da się podać wprost — przyda się w Etapie 8."""
    klient = model_weryfikujacy(zbuduj_ocene(("Zdanie.", POTWIERDZONE, ".")))

    ocena = verifier.verify_answer(
        ODPOWIEDZ, wyniki_przykladowe, model="inny-model"
    )

    assert ocena.model == "inny-model"
    assert klient.wywolania[0]["model"] == "inny-model"


def test_zuzycie_tokenow_wraca_w_wyniku(
    model_weryfikujacy, wyniki_przykladowe
) -> None:
    """Koszt drugiego przejścia jest widoczny, bo nie jest darmowy."""
    model_weryfikujacy(zbuduj_ocene(("Zdanie.", POTWIERDZONE, ".")))

    ocena = verifier.verify_answer(ODPOWIEDZ, wyniki_przykladowe)

    assert ocena.prompt_tokens == 229
    assert ocena.completion_tokens == 221


def test_brak_fragmentow_nie_wola_modelu(model_weryfikujacy) -> None:
    """Nie ma czego porównywać, więc nie płacimy za wywołanie."""
    klient = model_weryfikujacy(zbuduj_ocene(("Zdanie.", POTWIERDZONE, ".")))

    ocena = verifier.verify_answer(ODPOWIEDZ, [])

    assert ocena.sentences == []
    assert ocena.unsupported == 0
    assert klient.wywolania == []


def test_pusta_odpowiedz_nie_wola_modelu(
    model_weryfikujacy, wyniki_przykladowe
) -> None:
    """Pustego tekstu nie ma sensu dzielić na zdania."""
    klient = model_weryfikujacy(zbuduj_ocene(("Zdanie.", POTWIERDZONE, ".")))

    verifier.verify_answer("   ", wyniki_przykladowe)

    assert klient.wywolania == []


def test_pusta_tresc_od_modelu_podnosi_valueerror(
    model_weryfikujacy, wyniki_przykladowe
) -> None:
    """Model, który nic nie zwrócił, nie udaje poprawnej oceny."""
    model_weryfikujacy("")

    with pytest.raises(ValueError, match="pustą weryfikację"):
        verifier.verify_answer(ODPOWIEDZ, wyniki_przykladowe)


def test_blad_api_podnosi_valueerror(
    monkeypatch: pytest.MonkeyPatch, wyniki_przykladowe
) -> None:
    """Błąd API jest tłumaczony na wyjątek z nazwą modelu."""

    class KlientWybuchajacy:
        @property
        def chat(self):
            return self

        @property
        def completions(self):
            return self

        def create(self, **kwargs):
            raise OpenAIError("model niedostępny")

    monkeypatch.setattr(verifier, "get_client", lambda: KlientWybuchajacy())

    with pytest.raises(ValueError, match="gpt-6-luna"):
        verifier.verify_answer(ODPOWIEDZ, wyniki_przykladowe)


# --- Prompt weryfikacji ----------------------------------------------------


def test_prompt_weryfikacji_wymienia_trzy_etykiety() -> None:
    """Instrukcja podaje modelowi dokładnie dozwolone oceny."""
    for etykieta in (POTWIERDZONE, CZESCIOWO, BEZ_POTWIERDZENIA):
        assert etykieta in SYSTEM_PROMPT_WERYFIKACJI


def test_prompt_weryfikacji_zada_doslownego_przepisania_zdan() -> None:
    """Bez tego nie da się podświetlić zdania w odpowiedzi."""
    assert "DOKŁADNIE" in SYSTEM_PROMPT_WERYFIKACJI


def test_wiadomosc_weryfikacji_ma_fragmenty_przed_odpowiedzia(
    wyniki_przykladowe,
) -> None:
    """Najpierw materiał, na końcu tekst do oceny."""
    wiadomosci = build_verification_messages(ODPOWIEDZ, wyniki_przykladowe)
    tresc = wiadomosci[1]["content"]

    assert tresc.index("FRAGMENTY") < tresc.index("ODPOWIEDŹ DO SPRAWDZENIA")
    assert wyniki_przykladowe[0].text in tresc

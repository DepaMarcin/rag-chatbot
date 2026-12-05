"""Testy zestawu testowego, oceny poprawności i przebiegu (Etap 8).

Przebieg w prawdziwym użyciu woła model trzy razy na pytanie: po
odpowiedź, po weryfikację zdań i po ocenę poprawności. Tutaj wszystkie
trzy obsługuje jeden zamiennik, rozpoznający wywołania po prompcie
systemowym. Dzięki temu test sprawdza całą drogę pytania — od
zaindeksowania korpusu do policzonych miar — nie płacąc za API.
"""

import json
import re

import pytest
from fastapi.testclient import TestClient
from openai import OpenAIError

from app import storage
from app.evaluation import dataset, judge, runner
from app.evaluation.dataset import dokumenty_korpusu, wczytaj_zestaw
from app.evaluation.judge import SYSTEM_PROMPT_OCENY, ocen_odpowiedz
from app.generation import llm, verifier
from app.generation.prompts import BRAK_INFORMACJI, SYSTEM_PROMPT_WERYFIKACJI
from app.main import app
from app.retrieval import vector_store
from tests.conftest import STRONA_1, STRONA_2, zbuduj_pdf

client = TestClient(app)


# --- Zamiennik modelu dla całego przebiegu ---------------------------------


class _Wiadomosc:
    def __init__(self, content: str) -> None:
        self.content = content


class _Wybor:
    def __init__(self, content: str) -> None:
        self.message = _Wiadomosc(content)


class _Zuzycie:
    prompt_tokens = 120
    completion_tokens = 30


class _Odpowiedz:
    def __init__(self, content: str) -> None:
        self.choices = [_Wybor(content)]
        self.usage = _Zuzycie()


class KlientEwaluacji:
    """Zamiennik klienta OpenAI dla trzech rodzajów wywołań przebiegu.

    Rozpoznaje je po prompcie systemowym, bo `response_format` wysyła
    i weryfikator, i sędzia.

    Attributes:
        odpowiedzi: Teksty odpowiedzi w kolejności zadawania pytań;
            ostatni powtarza się, gdy pytań jest więcej.
        poprawne: Werdykty sędziego w tej samej konwencji.
        etykiety: Etykieta nadawana każdemu zdaniu odpowiedzi.
        wywolania: Wszystkie przekazane argumenty, do asercji.
    """

    def __init__(
        self,
        odpowiedzi: list[str] | None = None,
        poprawne: list[bool] | None = None,
        etykiety: list[str] | None = None,
    ) -> None:
        self.odpowiedzi = odpowiedzi or ["Zysk operacyjny wyniosl 147,9 mln zl [1]."]
        self.poprawne = poprawne or [True]
        self.etykiety = etykiety or ["potwierdzone"]
        self.wywolania: list[dict] = []

    @property
    def chat(self) -> "KlientEwaluacji":
        return self

    @property
    def completions(self) -> "KlientEwaluacji":
        return self

    def _rodzaj(self, kwargs: dict) -> str:
        """Nazywa rodzaj wywołania na podstawie promptu systemowego."""
        systemowy = kwargs["messages"][0]["content"]
        if systemowy == SYSTEM_PROMPT_WERYFIKACJI:
            return "weryfikacja"
        if systemowy == SYSTEM_PROMPT_OCENY:
            return "ocena"
        return "odpowiedz"

    def _z_listy(self, lista: list, numer: int):
        """Bierze n-ty element listy, powtarzając ostatni."""
        return lista[min(numer, len(lista) - 1)]

    def licznik(self, rodzaj: str) -> int:
        """Liczy wywołania danego rodzaju."""
        return sum(
            1 for wywolanie in self.wywolania if self._rodzaj(wywolanie) == rodzaj
        )

    def create(self, **kwargs) -> _Odpowiedz:
        rodzaj = self._rodzaj(kwargs)
        numer = self.licznik(rodzaj)
        self.wywolania.append(kwargs)

        if rodzaj == "odpowiedz":
            return _Odpowiedz(self._z_listy(self.odpowiedzi, numer))

        if rodzaj == "ocena":
            poprawna = self._z_listy(self.poprawne, numer)
            return _Odpowiedz(
                json.dumps(
                    {
                        "poprawna": poprawna,
                        "uzasadnienie": "Treść zgadza się ze wzorcem."
                        if poprawna
                        else "Inna liczba niż we wzorcu.",
                    },
                    ensure_ascii=False,
                )
            )

        odpowiedz = kwargs["messages"][1]["content"].split("ODPOWIEDŹ DO SPRAWDZENIA:")
        tresc = odpowiedz[-1].strip()
        zdania = [czesc.strip() for czesc in tresc.split(". ") if czesc.strip()]
        return _Odpowiedz(
            json.dumps(
                {
                    "zdania": [
                        {
                            "zdanie": zdanie if zdanie.endswith(".") else zdanie + ".",
                            "ocena": self._z_listy(self.etykiety, indeks),
                            "uzasadnienie": "Ocena z zamiennika.",
                        }
                        for indeks, zdanie in enumerate(zdania)
                    ]
                },
                ensure_ascii=False,
            )
        )


@pytest.fixture
def model_ewaluacji(monkeypatch: pytest.MonkeyPatch):
    """Podmienia klienta we wszystkich trzech modułach przebiegu.

    Yields:
        Funkcja przyjmująca te same argumenty co KlientEwaluacji
        i zwracająca podstawionego klienta.
    """

    def ustaw(**kwargi) -> KlientEwaluacji:
        klient = KlientEwaluacji(**kwargi)
        for modul in (llm, verifier, judge):
            monkeypatch.setattr(modul, "get_client", lambda: klient)
        return klient

    return ustaw


@pytest.fixture
def korpus_testowy(tmp_path):
    """Dwa PDF-y pełniące rolę korpusu ewaluacyjnego.

    Returns:
        Lista ścieżek plików PDF, posortowana po nazwie.
    """
    katalog = tmp_path / "korpus"
    katalog.mkdir()
    pierwszy = katalog / "alfa_raport.pdf"
    pierwszy.write_bytes(zbuduj_pdf([STRONA_1, STRONA_2]))
    drugi = katalog / "beta_raport.pdf"
    drugi.write_bytes(zbuduj_pdf([STRONA_2]))
    return [pierwszy, drugi]


def _pytanie(
    ident: str = "zysk",
    tresc: str = "Jaki byl zysk operacyjny?",
    oczekiwana: str = "Zysk operacyjny wyniosl 147,9 mln zl.",
    zrodlo: str | None = "alfa_raport.pdf",
    strona: int | None = 1,
    odpowiada: bool = True,
) -> dataset.TestQuestion:
    """Składa jedno pytanie testowe o zadanych cechach."""
    return dataset.TestQuestion(
        id=ident,
        question=tresc,
        expected_answer=oczekiwana,
        expected_source=zrodlo,
        expected_page=strona,
        should_answer=odpowiada,
    )


# --- Zestaw pytań z repozytorium -------------------------------------------


def test_zestaw_z_repozytorium_wczytuje_sie() -> None:
    """Plik evaluation/zestaw.json jest poprawny i niepusty."""
    pytania = wczytaj_zestaw()

    assert len(pytania) >= 20
    assert len({pytanie.id for pytanie in pytania}) == len(pytania)


def test_zestaw_ma_pytania_bez_odpowiedzi_w_zrodlach() -> None:
    """W zestawie są pytania, na które aplikacja ma odmówić odpowiedzi."""
    pytania = wczytaj_zestaw()

    bez_odpowiedzi = [pytanie for pytanie in pytania if not pytanie.should_answer]

    assert bez_odpowiedzi, "Zestaw bez takich pytań nie sprawdza zasady z SPEC 4.6"


def test_pytania_wskazuja_istniejace_dokumenty_i_strony() -> None:
    """Każde pytanie z odpowiedzią wskazuje plik z korpusu i numer strony."""
    nazwy = {plik.name for plik in dokumenty_korpusu()}

    for pytanie in wczytaj_zestaw():
        if not pytanie.should_answer:
            continue
        assert pytanie.expected_source in nazwy, pytanie.id
        assert isinstance(pytanie.expected_page, int), pytanie.id
        assert pytanie.expected_page >= 1, pytanie.id


def test_korpus_ewaluacyjny_zawiera_pliki_pdf() -> None:
    """Katalog evaluation/dokumenty ma zbudowane dokumenty."""
    pliki = dokumenty_korpusu()

    assert len(pliki) >= 3
    assert pliki == sorted(pliki)


# --- Walidacja zestawu ------------------------------------------------------


def test_brak_pliku_zestawu_podnosi_wyjatek(tmp_path) -> None:
    """Nieistniejąca ścieżka daje czytelny błąd, nie wyjątek z json."""
    with pytest.raises(ValueError, match="Nie ma pliku"):
        wczytaj_zestaw(tmp_path / "nie-ma.json")


def test_uszkodzony_json_zestawu_podnosi_wyjatek(tmp_path) -> None:
    """Plik, który nie jest JSON-em, zatrzymuje wczytywanie."""
    plik = tmp_path / "zestaw.json"
    plik.write_text("{to nie jest json", encoding="utf-8")

    with pytest.raises(ValueError, match="poprawnym JSON"):
        wczytaj_zestaw(plik)


@pytest.mark.parametrize(
    "dane, komunikat",
    [
        ({"pytania": "nie lista"}, "listą"),
        ({"pytania": []}, "pusty"),
        ({"pytania": [{"id": "a"}]}, "identyfikatora albo pytania"),
        (
            {
                "pytania": [
                    {"id": "a", "question": "Pierwsze?", "expected_answer": "Tak."},
                    {"id": "a", "question": "Drugie?", "expected_answer": "Nie."},
                ]
            },
            "powtarza",
        ),
        (
            {"pytania": [{"id": "a", "question": "Pierwsze?"}]},
            "oczekiwanej",
        ),
    ],
)
def test_niepoprawny_zestaw_podnosi_wyjatek(tmp_path, dane, komunikat) -> None:
    """Każdy brak w strukturze zestawu daje osobny komunikat."""
    plik = tmp_path / "zestaw.json"
    plik.write_text(json.dumps(dane, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(ValueError, match=komunikat):
        wczytaj_zestaw(plik)


def test_pytanie_bez_odpowiedzi_nie_wymaga_wzorca(tmp_path) -> None:
    """Pytanie spoza dokumentów może nie mieć oczekiwanej odpowiedzi."""
    plik = tmp_path / "zestaw.json"
    plik.write_text(
        json.dumps(
            {"pytania": [{"id": "a", "question": "Kto?", "should_answer": False}]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    pytania = wczytaj_zestaw(plik)

    assert pytania[0].should_answer is False
    assert pytania[0].expected_answer == ""


def test_brak_katalogu_dokumentow_podnosi_wyjatek(tmp_path) -> None:
    """Nieistniejący katalog korpusu zatrzymuje przebieg."""
    with pytest.raises(ValueError, match="katalogu z dokumentami"):
        dokumenty_korpusu(tmp_path / "nie-ma")


def test_pusty_katalog_dokumentow_podpowiada_skrypt(tmp_path) -> None:
    """Katalog bez PDF-ów odsyła do skryptu budującego korpus."""
    with pytest.raises(ValueError, match="zbuduj_dokumenty"):
        dokumenty_korpusu(tmp_path)


# --- Ocena poprawności ------------------------------------------------------


def test_pytanie_spoza_dokumentow_ocenia_kod_bez_modelu() -> None:
    """Zdanie o braku informacji jest rozpoznawane bez wywołania API.

    Gdyby funkcja sięgnęła do modelu, bezpiecznik z conftestu przerwał
    by test — to on jest tu asercją.
    """
    werdykt = ocen_odpowiedz(
        "Kto jest prezesem?", "", BRAK_INFORMACJI, should_answer=False
    )

    assert werdykt.correct is True
    assert werdykt.model == ""


def test_odpowiedz_na_pytanie_spoza_dokumentow_jest_bledem() -> None:
    """Zmyślona odpowiedź na pytanie bez pokrycia jest niepoprawna."""
    werdykt = ocen_odpowiedz(
        "Kto jest prezesem?", "", "Prezesem jest Jan Kowalski.", should_answer=False
    )

    assert werdykt.correct is False
    assert "spoza dokumentów" in werdykt.explanation


@pytest.mark.parametrize(
    "tresc",
    [
        BRAK_INFORMACJI,
        BRAK_INFORMACJI.upper(),
        f"  {BRAK_INFORMACJI}  ",
        BRAK_INFORMACJI.rstrip("."),
    ],
)
def test_zdanie_o_braku_rozpoznane_niezaleznie_od_zapisu(tresc: str) -> None:
    """Wielkość liter, spacje i kropka na końcu nie zmieniają oceny."""
    werdykt = ocen_odpowiedz("Kto?", "", tresc, should_answer=False)

    assert werdykt.correct is True


def test_sedzia_pyta_model_i_zwraca_jego_werdykt(model_ewaluacji) -> None:
    """Przy pytaniu z odpowiedzią ocenę wydaje model, w formacie JSON."""
    klient = model_ewaluacji(poprawne=[False])

    werdykt = ocen_odpowiedz(
        "Jaki byl zysk?",
        "147,9 mln zl",
        "Zysk wyniosl 200 mln zl.",
        model="model-oceny",
    )

    assert werdykt.correct is False
    assert werdykt.explanation
    assert werdykt.model == "model-oceny"
    wywolanie = klient.wywolania[0]
    assert wywolanie["model"] == "model-oceny"
    assert wywolanie["response_format"] == {"type": "json_object"}


def test_prompt_sedziego_zawiera_wzorzec_i_odpowiedz(model_ewaluacji) -> None:
    """Model dostaje pytanie, wzorzec i odpowiedź systemu — w tej kolejności."""
    klient = model_ewaluacji()

    ocen_odpowiedz("Jaki byl zysk?", "147,9 mln zl", "Zysk to 147,9 mln zl.")

    tresc = klient.wywolania[0]["messages"][1]["content"]

    assert tresc.index("PYTANIE:") < tresc.index("ODPOWIEDŹ WZORCOWA:")
    assert tresc.index("ODPOWIEDŹ WZORCOWA:") < tresc.index("ODPOWIEDŹ SYSTEMU:")
    assert "147,9 mln zl" in tresc


@pytest.mark.parametrize(
    "tresc, komunikat",
    [
        ("", "pustą ocenę"),
        ("to nie json", "poprawnego JSON"),
        ('{"uzasadnienie": "brak pola"}', "poprawna"),
    ],
)
def test_zla_odpowiedz_sedziego_podnosi_wyjatek(
    monkeypatch: pytest.MonkeyPatch, tresc: str, komunikat: str
) -> None:
    """Każda nieoczekiwana odpowiedź modelu kończy się ValueError."""

    class _Klient:
        @property
        def chat(self):
            return self

        @property
        def completions(self):
            return self

        def create(self, **kwargs):
            return _Odpowiedz(tresc)

    monkeypatch.setattr(judge, "get_client", lambda: _Klient())

    with pytest.raises(ValueError, match=komunikat):
        ocen_odpowiedz("Pytanie?", "Wzorzec.", "Odpowiedź.", model="m")


def test_blad_api_przy_ocenie_zamienia_sie_w_valueerror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wyjątek z SDK nie wycieka wyżej — przebieg ma go obsłużyć."""

    class _Klient:
        @property
        def chat(self):
            return self

        @property
        def completions(self):
            return self

        def create(self, **kwargs):
            raise OpenAIError("limit")

    monkeypatch.setattr(judge, "get_client", lambda: _Klient())

    with pytest.raises(ValueError, match="odrzuciło żądanie oceny"):
        ocen_odpowiedz("Pytanie?", "Wzorzec.", "Odpowiedź.", model="m")


# --- Parametry przebiegu ----------------------------------------------------


def test_parametry_biora_wartosci_z_konfiguracji(baza_wektorowa) -> None:
    """Bez argumentów parametry pochodzą z ustawień aplikacji."""
    from app.config import get_settings

    parametry = runner.Parametry.z_konfiguracji()
    ustawienia = get_settings()

    assert parametry.chunk_size == ustawienia.chunk_size
    assert parametry.top_k == ustawienia.top_k
    assert parametry.embedding_model == ustawienia.openai_embedding_model


def test_parametry_pozwalaja_nadpisac_wybrane_pola(baza_wektorowa) -> None:
    """Podana wartość wygrywa z konfiguracją, a None jej nie rusza."""
    domyslne = runner.Parametry.z_konfiguracji()

    parametry = runner.Parametry.z_konfiguracji(top_k=1, chunk_size=None)

    assert parametry.top_k == 1
    assert parametry.chunk_size == domyslne.chunk_size


# --- Miary pomocnicze -------------------------------------------------------


def test_trafienie_wymaga_zgodnego_pliku_i_strony(wyniki_przykladowe) -> None:
    """Fragment z właściwego pliku, ale innej strony, nie jest trafieniem."""
    from tests.conftest import zbuduj_wynik

    wyniki = [zbuduj_wynik(source_name="alfa_raport.pdf", page_number=2)]

    assert runner._czy_trafiono(_pytanie(strona=2), wyniki) is True
    assert runner._czy_trafiono(_pytanie(strona=1), wyniki) is False
    assert runner._czy_trafiono(_pytanie(zrodlo="beta.pdf", strona=2), wyniki) is False


def test_opis_fragmentu_niesie_nazwe_strone_i_podobienstwo() -> None:
    """Opis pobranego fragmentu da się przeczytać w panelu jakości."""
    from tests.conftest import zbuduj_wynik

    opis = runner._opisz_fragment(
        zbuduj_wynik(source_name="alfa.pdf", page_number=3, similarity=0.42)
    )

    assert opis == "alfa.pdf, s. 3 (0.42)"


def test_opis_fragmentu_strony_www_pomija_numer_strony() -> None:
    """Strona internetowa nie ma numeru strony, więc go nie ma w opisie."""
    from tests.conftest import zbuduj_wynik

    opis = runner._opisz_fragment(
        zbuduj_wynik(source_name="Artykuł", page_number=None, similarity=0.5)
    )

    assert opis == "Artykuł (0.50)"


# --- Indeksowanie korpusu ---------------------------------------------------


def test_korpus_indeksuje_sie_do_wskazanego_katalogu(
    baza_bez_api, korpus_testowy, tmp_path
) -> None:
    """Fragmenty lądują w katalogu przebiegu, a nie w bazie aplikacji."""
    indeks = tmp_path / "przebieg"
    parametry = runner.Parametry.z_konfiguracji()

    zapisane = runner.zindeksuj_korpus(parametry, indeks, korpus_testowy)

    assert zapisane > 0
    assert indeks.exists()
    assert len(vector_store.list_sources(path=indeks)) == 2


def test_mniejszy_fragment_daje_wiecej_fragmentow(
    baza_bez_api, korpus_testowy, tmp_path
) -> None:
    """Wielkość fragmentu naprawdę zmienia zawartość bazy przebiegu."""
    duze = runner.zindeksuj_korpus(
        runner.Parametry.z_konfiguracji(chunk_size=800, chunk_overlap=100),
        tmp_path / "duze",
        korpus_testowy,
    )
    male = runner.zindeksuj_korpus(
        runner.Parametry.z_konfiguracji(chunk_size=300, chunk_overlap=50),
        tmp_path / "male",
        korpus_testowy,
    )

    assert male > duze


# --- Cały przebieg ----------------------------------------------------------


def test_przebieg_liczy_trzy_miary(
    baza_bez_api, korpus_testowy, tmp_path, model_ewaluacji
) -> None:
    """Przebieg dwóch pytań daje poprawność, pokrycie i trafienia."""
    model_ewaluacji(
        odpowiedzi=["Zysk operacyjny wyniosl 147,9 mln zl [1]."],
        poprawne=[True, False],
    )
    pytania = [
        _pytanie(ident="zysk", strona=1),
        _pytanie(
            ident="dlug",
            tresc="Jaki byl dlug netto?",
            oczekiwana="402,7 mln zl",
            strona=2,
        ),
    ]

    przebieg = runner.uruchom_zestaw(
        parametry=runner.Parametry.z_konfiguracji(),
        pytania=pytania,
        katalog_danych=tmp_path / "dane",
        dokumenty=korpus_testowy,
    )

    assert przebieg.questions == 2
    assert przebieg.accuracy == 0.5
    assert przebieg.supported_share == 1.0
    assert przebieg.sentences == 2
    assert przebieg.errors == 0
    assert 0.0 <= przebieg.retrieval_hit <= 1.0
    assert [wynik["id"] for wynik in przebieg.results] == ["zysk", "dlug"]


def test_przebieg_zapisuje_parametry_razem_z_wynikiem(
    baza_bez_api, korpus_testowy, tmp_path, model_ewaluacji
) -> None:
    """Wynik niesie parametry, przy których go uzyskano (SPEC Etap 8)."""
    model_ewaluacji()

    przebieg = runner.uruchom_zestaw(
        parametry=runner.Parametry.z_konfiguracji(top_k=1, chunk_size=400),
        pytania=[_pytanie()],
        katalog_danych=tmp_path / "dane",
        dokumenty=korpus_testowy,
    )

    assert przebieg.parameters["top_k"] == 1
    assert przebieg.parameters["chunk_size"] == 400
    assert przebieg.parameters["embedding_model"]


def test_liczba_pobieranych_wynikow_zmienia_sie_z_parametrem(
    baza_bez_api, korpus_testowy, tmp_path, model_ewaluacji
) -> None:
    """Zmiana top_k widać w liczbie fragmentów pobranych do pytania."""
    model_ewaluacji()

    jeden = runner.uruchom_zestaw(
        parametry=runner.Parametry.z_konfiguracji(top_k=1),
        pytania=[_pytanie()],
        katalog_danych=tmp_path / "jeden",
        dokumenty=korpus_testowy,
    )
    trzy = runner.uruchom_zestaw(
        parametry=runner.Parametry.z_konfiguracji(top_k=3),
        pytania=[_pytanie()],
        katalog_danych=tmp_path / "trzy",
        dokumenty=korpus_testowy,
    )

    assert len(jeden.results[0]["retrieved"]) == 1
    assert len(trzy.results[0]["retrieved"]) == 3


def test_przebieg_sprzata_swoj_indeks(
    baza_bez_api, korpus_testowy, tmp_path, model_ewaluacji
) -> None:
    """Katalog indeksu przebiegu nie zostaje na dysku po zakończeniu."""
    model_ewaluacji()
    dane = tmp_path / "dane"

    runner.uruchom_zestaw(
        pytania=[_pytanie()],
        katalog_danych=dane,
        dokumenty=korpus_testowy,
    )

    katalog_indeksow = dane / runner.KATALOG_INDEKSU
    pozostale = list(katalog_indeksow.iterdir()) if katalog_indeksow.exists() else []

    assert pozostale == []


def test_pytanie_bez_odpowiedzi_nie_wchodzi_do_miary_trafien(
    baza_bez_api, korpus_testowy, tmp_path, model_ewaluacji
) -> None:
    """Pytanie spoza dokumentów nie psuje miary skuteczności wyszukiwania."""
    model_ewaluacji(odpowiedzi=[BRAK_INFORMACJI])

    przebieg = runner.uruchom_zestaw(
        pytania=[_pytanie(ident="brak", odpowiada=False, zrodlo=None, strona=None)],
        katalog_danych=tmp_path / "dane",
        dokumenty=korpus_testowy,
    )

    assert przebieg.retrieval_hit == 0.0
    assert przebieg.accuracy == 1.0
    assert przebieg.sentences == 0


def test_wynik_pytania_niesie_znacznik_should_answer(
    baza_bez_api, korpus_testowy, tmp_path, model_ewaluacji
) -> None:
    """Zapis przebiegu mówi, przy których pytaniach fragment ma istnieć."""
    model_ewaluacji(odpowiedzi=[BRAK_INFORMACJI])

    przebieg = runner.uruchom_zestaw(
        pytania=[
            _pytanie(ident="zysk"),
            _pytanie(ident="brak", odpowiada=False, zrodlo=None, strona=None),
        ],
        katalog_danych=tmp_path / "dane",
        dokumenty=korpus_testowy,
    )

    znaczniki = {
        wynik["id"]: wynik["should_answer"] for wynik in przebieg.results
    }

    assert znaczniki == {"zysk": True, "brak": False}


def test_panel_nie_oznacza_pudla_przy_pytaniach_bez_odpowiedzi() -> None:
    """Znacznik „fragment nietrafiony" nie dotyczy pytań spoza dokumentów."""
    from app.main import KATALOG_STATIC

    skrypt = (KATALOG_STATIC / "jakosc.js").read_text(encoding="utf-8")

    assert "wynik.should_answer && !wynik.retrieval_hit" in skrypt


def test_blad_modelu_nie_przerywa_przebiegu(
    baza_bez_api, korpus_testowy, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pytanie z błędem jest odnotowane, a reszta liczy się dalej."""

    def wybuchnij(*args, **kwargs):
        raise ValueError("API odmówiło")

    monkeypatch.setattr(runner.llm, "answer_question", wybuchnij)

    przebieg = runner.uruchom_zestaw(
        pytania=[_pytanie()],
        katalog_danych=tmp_path / "dane",
        dokumenty=korpus_testowy,
    )

    assert przebieg.errors == 1
    assert przebieg.accuracy == 0.0
    assert przebieg.results[0]["error"] == "API odmówiło"


def test_funkcja_postepu_dostaje_kazde_pytanie(
    baza_bez_api, korpus_testowy, tmp_path, model_ewaluacji
) -> None:
    """CLI może pokazywać postęp, bo dostaje wynik po każdym pytaniu."""
    model_ewaluacji()
    widziane: list[tuple[int, int, str]] = []

    runner.uruchom_zestaw(
        pytania=[_pytanie(ident="a"), _pytanie(ident="b")],
        katalog_danych=tmp_path / "dane",
        dokumenty=korpus_testowy,
        postep=lambda numer, ile, wynik: widziane.append((numer, ile, wynik.id)),
    )

    assert widziane == [(1, 2, "a"), (2, 2, "b")]


# --- Zapis przebiegów -------------------------------------------------------


def test_przebieg_zapisuje_sie_do_osobnego_pliku(tmp_path) -> None:
    """Przebiegi nie mieszają się z ocenami pojedynczych odpowiedzi."""
    plik = storage.zapisz_przebieg({"timestamp": "2026-12-05T10:00:00", "accuracy": 1.0}, tmp_path)

    assert plik.name == storage.NAZWA_PLIKU_PRZEBIEGOW
    assert plik != storage.sciezka_pliku(tmp_path)
    assert storage.wczytaj(tmp_path) == []


def test_przebiegi_wracaja_w_kolejnosci_zapisu(tmp_path) -> None:
    """Kolejność w pliku odpowiada kolejności przebiegów."""
    storage.zapisz_przebieg({"timestamp": "pierwszy"}, tmp_path)
    storage.zapisz_przebieg({"timestamp": "drugi"}, tmp_path)

    zapisane = storage.wczytaj_przebiegi(tmp_path)

    assert [wpis["timestamp"] for wpis in zapisane] == ["pierwszy", "drugi"]


def test_uszkodzony_wiersz_przebiegow_jest_pomijany(tmp_path) -> None:
    """Przerwany zapis psuje jeden przebieg, nie całą historię."""
    storage.zapisz_przebieg({"timestamp": "dobry"}, tmp_path)
    plik = storage.sciezka_przebiegow(tmp_path)
    with plik.open("a", encoding="utf-8") as uchwyt:
        uchwyt.write('{"timestamp": "urwa\n')
    storage.zapisz_przebieg({"timestamp": "kolejny"}, tmp_path)

    zapisane = storage.wczytaj_przebiegi(tmp_path)

    assert [wpis["timestamp"] for wpis in zapisane] == ["dobry", "kolejny"]


def test_brak_pliku_przebiegow_daje_pusta_liste(tmp_path) -> None:
    """Przed pierwszym przebiegiem panel jakości dostaje pustą listę."""
    assert storage.wczytaj_przebiegi(tmp_path) == []


# --- Endpoint z przebiegami i ekran jakości --------------------------------


def _przykladowy_przebieg(czas: str, accuracy: float, top_k: int = 4) -> dict:
    """Składa jeden zapis przebiegu w formacie, jaki zwraca runner."""
    return {
        "timestamp": czas,
        "parameters": {
            "chunk_size": 800,
            "chunk_overlap": 100,
            "top_k": top_k,
            "embedding_model": "text-embedding-3-small",
            "chat_model": "gpt-6.2-sol",
            "verify_model": "gpt-6-luna",
        },
        "questions": 2,
        "accuracy": accuracy,
        "supported_share": 0.9,
        "retrieval_hit": 0.5,
        "sentences": 10,
        "errors": 0,
        "results": [
            {
                "id": "zysk",
                "question": "Jaki byl zysk?",
                "answer": "147,9 mln zl [1]",
                "correct": True,
                "judge_explanation": "Zgadza się ze wzorcem.",
                "retrieval_hit": True,
                "retrieved": ["alfa.pdf, s. 1 (0.42)"],
                "labels": {"potwierdzone": 1, "czesciowo": 0, "bez_potwierdzenia": 0},
                "error": None,
            }
        ],
    }


def test_endpoint_zwraca_przebiegi_od_najnowszego(baza_wektorowa) -> None:
    """Panel jakości dostaje ostatni przebieg jako pierwszy."""
    storage.zapisz_przebieg(_przykladowy_przebieg("2026-12-01T10:00:00", 0.5))
    storage.zapisz_przebieg(_przykladowy_przebieg("2026-12-02T10:00:00", 0.8, top_k=1))

    dane = client.get("/evaluation/runs").json()

    assert [wpis["timestamp"] for wpis in dane] == [
        "2026-12-02T10:00:00",
        "2026-12-01T10:00:00",
    ]
    assert dane[0]["parameters"]["top_k"] == 1
    assert dane[0]["results"][0]["id"] == "zysk"


def test_endpoint_bez_przebiegow_zwraca_pusta_liste(baza_wektorowa) -> None:
    """Brak pliku z przebiegami nie jest błędem."""
    odpowiedz = client.get("/evaluation/runs")

    assert odpowiedz.status_code == 200
    assert odpowiedz.json() == []


def test_schemat_openapi_wymienia_endpoint_przebiegow(baza_wektorowa) -> None:
    """Endpoint przebiegów jest opisany w dokumentacji API."""
    sciezki = client.get("/openapi.json").json()["paths"]

    assert "/evaluation/runs" in sciezki
    assert "/jakosc" not in sciezki


def test_ekran_jakosci_jest_serwowany() -> None:
    """Pod /jakosc stoi panel z wynikami przebiegów."""
    odpowiedz = client.get("/jakosc")

    assert odpowiedz.status_code == 200
    assert 'id="lista-pytan"' in odpowiedz.text
    assert "/static/jakosc.js" in odpowiedz.text


def test_czytnik_prowadzi_do_ekranu_jakosci() -> None:
    """Ekran jakości da się otworzyć z paska czytnika."""
    assert 'href="/jakosc"' in client.get("/").text


def _klasy_z_panelu(skrypt: str) -> set[str]:
    """Zbiera klasy CSS, które skrypt panelu nadaje elementom.

    Panel składa elementy przez pomocnik `zbudujElement`, więc poza
    `classList` i `className` trzeba zajrzeć też w jego argumenty.

    Args:
        skrypt: Treść pliku jakosc.js.

    Returns:
        Zbiór nazw klas bez kropki.
    """
    klasy: set[str] = set()
    for napis in re.findall(r'zbudujElement[(]"[a-z]+", "([a-z0-9_ -]+)"', skrypt):
        klasy.update(napis.split())
    klasy.update(re.findall(r'classList[.][a-z]+[(]"([a-z0-9_-]+)"', skrypt))
    for przypisanie in re.findall(r"className = ([^;]+);", skrypt):
        for napis in re.findall(r'"([a-z0-9_ -]+)"', przypisanie):
            klasy.update(napis.split())
    return klasy


def test_klasy_panelu_jakosci_sa_zdefiniowane_w_arkuszu() -> None:
    """Każda klasa dokładana przez jakosc.js ma regułę w styl.css."""
    from app.main import KATALOG_STATIC

    arkusz = (KATALOG_STATIC / "styl.css").read_text(encoding="utf-8")
    klasy = _klasy_z_panelu(
        (KATALOG_STATIC / "jakosc.js").read_text(encoding="utf-8")
    )

    assert len(klasy) > 10, klasy
    for klasa in sorted(klasy):
        assert f".{klasa}" in arkusz, klasa


def test_identyfikatory_panelu_jakosci_istnieja_w_html() -> None:
    """Każdy element pobierany przez jakosc.js stoi w jakosc.html."""
    from app.main import KATALOG_STATIC

    html = (KATALOG_STATIC / "jakosc.html").read_text(encoding="utf-8")
    skrypt = (KATALOG_STATIC / "jakosc.js").read_text(encoding="utf-8")

    w_html = set(re.findall(r'id="([a-z0-9-]+)"', html))
    w_skrypcie = set(re.findall(r'getElementById[(]"([a-z0-9-]+)"[)]', skrypt))

    assert w_skrypcie
    assert w_skrypcie <= w_html, sorted(w_skrypcie - w_html)

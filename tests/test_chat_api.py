"""Testy endpointu POST /chat.

Idą przez całą aplikację: żądanie HTTP, wyszukanie fragmentów w bazie
wektorowej, wywołanie modelu (podmienionego) i złożenie odpowiedzi
z listą zacytowanych źródeł. Ani embeddingi, ani model nie sięgają do
API — fixture `baza_bez_api` podmienia pierwsze, `model_odpowiadajacy`
drugi.
"""

import json

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.generation import llm, verifier
from app.generation.prompts import BRAK_INFORMACJI
from app.main import app

client = TestClient(app)


class _Wiadomosc:
    def __init__(self, content: str) -> None:
        self.content = content


class _Wybor:
    def __init__(self, content: str) -> None:
        self.message = _Wiadomosc(content)


class _Zuzycie:
    prompt_tokens = 100
    completion_tokens = 20


class _Odpowiedz:
    def __init__(self, content: str) -> None:
        self.choices = [_Wybor(content)]
        self.usage = _Zuzycie()


class KlientCzatu:
    """Zamiennik klienta OpenAI: odpowiada i weryfikuje.

    Od Etapu 7 jedno żądanie do /chat idzie do modelu dwa razy:
    po odpowiedź i po jej ocenę. Ten sam zamiennik obsługuje oba
    wywołania — rozpoznaje je po `response_format`, który wysyła
    wyłącznie weryfikator.
    """

    def __init__(self, tresc: str) -> None:
        self.tresc = tresc
        self.ocena: str | None = None
        self.wywolania: list[dict] = []

    @property
    def chat(self) -> "KlientCzatu":
        return self

    @property
    def completions(self) -> "KlientCzatu":
        return self

    def _czy_weryfikacja(self, kwargs: dict) -> bool:
        return kwargs.get("response_format") is not None

    def create(self, **kwargs) -> _Odpowiedz:
        self.wywolania.append(kwargs)
        if self._czy_weryfikacja(kwargs):
            return _Odpowiedz(self.ocena or self._domyslna_ocena())
        return _Odpowiedz(self.tresc)

    def _domyslna_ocena(self) -> str:
        """Ocenia całą odpowiedź jako potwierdzoną, w jednym zdaniu.

        Testy, które nie interesują się weryfikacją, dostają wynik
        neutralny, ale przechodzący tą samą drogą co prawdziwy.

        Returns:
            JSON w formacie, jakiego oczekuje weryfikator.
        """
        return json.dumps(
            {
                "zdania": [
                    {
                        "zdanie": self.tresc,
                        "ocena": "potwierdzone",
                        "uzasadnienie": "Treść widać we fragmentach.",
                    }
                ]
            },
            ensure_ascii=False,
        )

    @property
    def wywolania_odpowiedzi(self) -> list[dict]:
        """Wywołania, które poszły po odpowiedź, bez weryfikacji."""
        return [
            wywolanie
            for wywolanie in self.wywolania
            if not self._czy_weryfikacja(wywolanie)
        ]

    @property
    def wywolania_weryfikacji(self) -> list[dict]:
        """Wywołania, które poszły po ocenę zdań."""
        return [
            wywolanie
            for wywolanie in self.wywolania
            if self._czy_weryfikacja(wywolanie)
        ]


@pytest.fixture
def model_odpowiadajacy(monkeypatch: pytest.MonkeyPatch):
    """Pozwala ustawić treść, którą „odpowie" model.

    Podmienia klienta w obu modułach, które go wołają — w `llm`
    i w `verifier` — żeby żadne wywołanie nie wyciekło do API.

    Returns:
        Funkcja przyjmująca treść odpowiedzi i zwracająca zamiennik
        klienta, przez który da się sprawdzić, co poszło do modelu.
    """

    def ustaw(tresc: str) -> KlientCzatu:
        klient = KlientCzatu(tresc)
        monkeypatch.setattr(llm, "get_client", lambda: klient)
        monkeypatch.setattr(verifier, "get_client", lambda: klient)
        return klient

    return ustaw


def _wgraj_raport(pdf_raportu: bytes) -> dict:
    """Wgrywa przykładowe sprawozdanie jako źródło."""
    return client.post(
        "/sources/pdf",
        files={"file": ("sprawozdanie_2025.pdf", pdf_raportu, "application/pdf")},
    ).json()


# --- Pytanie o treść dodanego źródła ---------------------------------------


def test_pytanie_o_dodane_zrodlo_daje_odpowiedz_ze_zrodlem(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Kryterium Etapu 4, część pierwsza: odpowiedź wskazuje źródło."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Dług netto wyniósł 402,7 mln zł [1].")

    odpowiedz = client.post(
        "/chat", json={"question": "Ile wyniosl dlug netto zadluzenie?"}
    )

    assert odpowiedz.status_code == 200
    dane = odpowiedz.json()
    assert dane["has_answer"] is True
    assert "402,7 mln zł" in dane["answer"]
    assert len(dane["sources"]) == 1
    assert dane["sources"][0]["number"] == 1
    assert dane["sources"][0]["name"] == "sprawozdanie_2025.pdf"
    assert dane["sources"][0]["type"] == "pdf"


def test_zrodlo_niesie_numer_strony_i_podobienstwo(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Cytowane źródło ma stronę i wynik podobieństwa.

    Numer strony jest potrzebny, by czytnik z Etapu 5 otworzył właściwą
    stronę, a podobieństwo trafi do panelu diagnostycznego z Etapu 6.
    """
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Odpowiedź [1].")

    zrodlo = client.post(
        "/chat", json={"question": "dlug netto zadluzenie"}
    ).json()["sources"][0]

    assert zrodlo["page_number"] == 2
    assert 0.0 < zrodlo["similarity"] <= 1.0
    assert zrodlo["source_id"]


def test_odpowiedz_podaje_uzyty_model(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Nazwa modelu wraca w odpowiedzi — Etap 8 porównuje przebiegi."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Odpowiedź [1].")

    dane = client.post("/chat", json={"question": "przychody"}).json()

    assert dane["model"]


def test_odpowiedz_powtarza_zadane_pytanie(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Pytanie wraca w odpowiedzi, żeby interfejs mógł je pokazać."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Odpowiedź [1].")

    pytanie = "Jaka byla marza operacyjna?"
    dane = client.post("/chat", json={"question": pytanie}).json()

    assert dane["question"] == pytanie


def test_kilka_przypisow_daje_kilka_zrodel(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Odpowiedź cytująca dwa fragmenty wymienia dwa źródła."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Pierwsze twierdzenie [1]. Drugie twierdzenie [2].")

    dane = client.post("/chat", json={"question": "przychody i zysk"}).json()

    assert [zrodlo["number"] for zrodlo in dane["sources"]] == [1, 2]


def test_odpowiedz_bez_przypisow_nie_wymienia_zrodel(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Lista źródeł opisuje to, co model zacytował — nie co pobrano.

    Gdy model nie wstawił żadnego przypisu, lista jest pusta. Udawanie,
    że zacytował wszystko, co pobrano z bazy, byłoby fałszywym
    cytowaniem.
    """
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Odpowiedź bez żadnych numerów.")

    dane = client.post("/chat", json={"question": "przychody"}).json()

    assert dane["sources"] == []


def test_przypis_poza_zakresem_jest_pomijany(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Numer wskazujący nieistniejący fragment nie trafia na listę."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Twierdzenie [1] oraz zmyślone [99].")

    dane = client.post("/chat", json={"question": "przychody"}).json()

    assert [zrodlo["number"] for zrodlo in dane["sources"]] == [1]


# --- Pytanie spoza źródeł --------------------------------------------------


def test_pytanie_do_pustej_bazy_zglasza_brak_informacji(
    baza_bez_api, model_odpowiadajacy
) -> None:
    """Kryterium Etapu 4, część druga: brak źródeł to jasny komunikat.

    Model nie jest nawet wołany — nie ma na czym się oprzeć.
    """
    klient = model_odpowiadajacy("to nie powinno się pojawić")

    dane = client.post(
        "/chat", json={"question": "Ile pracowników ma spółka?"}
    ).json()

    assert dane["has_answer"] is False
    assert dane["answer"] == BRAK_INFORMACJI
    assert dane["sources"] == []
    assert klient.wywolania == []


def test_model_moze_zglosic_brak_odpowiedzi_w_zrodlach(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Gdy źródła są, ale nie zawierają odpowiedzi, has_answer jest False."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy(BRAK_INFORMACJI)

    dane = client.post(
        "/chat", json={"question": "Ilu pracownikow zatrudnia spolka?"}
    ).json()

    assert dane["has_answer"] is False
    assert dane["answer"] == BRAK_INFORMACJI
    assert dane["sources"] == []


# --- Obsługa błędów --------------------------------------------------------


def test_puste_pytanie_zwraca_422(baza_bez_api) -> None:
    """Pytanie o zerowej długości odrzuca walidacja FastAPI."""
    assert client.post("/chat", json={"question": ""}).status_code == 422


def test_pytanie_z_samych_spacji_zwraca_400(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Pytanie z samych spacji przechodzi walidację długości, ale nie dalej."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("nieistotne")

    odpowiedz = client.post("/chat", json={"question": "   "})

    assert odpowiedz.status_code == 400
    assert "puste" in odpowiedz.json()["detail"].lower()


def test_brak_pola_question_zwraca_422(baza_bez_api) -> None:
    """Puste ciało żądania daje błąd walidacji."""
    assert client.post("/chat", json={}).status_code == 422


def test_blad_modelu_zwraca_400(
    baza_bez_api, pdf_raportu: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Błąd z API modelu jest pokazywany jako 400 z komunikatem."""
    _wgraj_raport(pdf_raportu)

    class KlientWybuchajacy:
        @property
        def chat(self):
            return self

        @property
        def completions(self):
            return self

        def create(self, **kwargs):
            from openai import OpenAIError

            raise OpenAIError("model niedostępny")

    monkeypatch.setattr(llm, "get_client", lambda: KlientWybuchajacy())

    odpowiedz = client.post("/chat", json={"question": "przychody"})

    assert odpowiedz.status_code == 400
    assert "OpenAI" in odpowiedz.json()["detail"]


# --- Panel diagnostyczny (Etap 6) ------------------------------------------


def test_odpowiedz_zawiera_wszystkie_pobrane_fragmenty(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Panel dostaje każdy pobrany fragment, nie tylko zacytowane."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Marża operacyjna wyniosła 11,5 procent. [1]")

    dane = client.post("/chat", json={"question": "marża operacyjna"}).json()

    assert len(dane["sources"]) == 1
    assert len(dane["fragments"]) == 4
    assert [fragment["position"] for fragment in dane["fragments"]] == [1, 2, 3, 4]
    assert [fragment["cited"] for fragment in dane["fragments"]] == [
        True,
        False,
        False,
        False,
    ]


def test_pobrane_fragmenty_ida_od_najbardziej_podobnego(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Kolejność w panelu to kolejność podobieństwa, malejąco."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Odpowiedź bez przypisów.")

    dane = client.post("/chat", json={"question": "dług netto"}).json()

    podobienstwa = [fragment["similarity"] for fragment in dane["fragments"]]
    assert podobienstwa == sorted(podobienstwa, reverse=True)
    assert all(fragment["cited"] is False for fragment in dane["fragments"])


def test_pobrany_fragment_niesie_tresc_i_polozenie(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Fragment w panelu da się pokazać i wskazać w dokumencie."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Zysk netto wyniósł 112,4 mln zl. [1]")

    dane = client.post("/chat", json={"question": "zysk netto"}).json()
    fragment = dane["fragments"][0]

    assert fragment["text"]
    assert fragment["name"] == "sprawozdanie_2025.pdf"
    assert fragment["page_number"] in (1, 2)
    assert fragment["end_char"] > fragment["start_char"]
    assert fragment["end_char"] - fragment["start_char"] == len(fragment["text"])


def test_przypis_niesie_przesuniecia_do_podswietlenia(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Czytnik dostaje z przypisem zakres znaków do podświetlenia."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Marża operacyjna wyniosła 11,5 procent. [1]")

    dane = client.post("/chat", json={"question": "marża operacyjna"}).json()
    przypis = dane["sources"][0]

    assert przypis["number"] == 1
    assert przypis["end_char"] > przypis["start_char"]


def test_przypis_i_fragment_opisuja_to_samo_miejsce(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Przypis n i fragment na pozycji n wskazują ten sam kawałek strony."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Zdanie o przychodach. [2]")

    dane = client.post("/chat", json={"question": "przychody"}).json()
    przypis = dane["sources"][0]
    fragment = dane["fragments"][przypis["number"] - 1]

    assert fragment["position"] == przypis["number"]
    assert fragment["cited"] is True
    assert fragment["source_id"] == przypis["source_id"]
    assert fragment["page_number"] == przypis["page_number"]
    assert fragment["start_char"] == przypis["start_char"]
    assert fragment["end_char"] == przypis["end_char"]


def test_tresc_fragmentu_zgadza_sie_ze_strona_dokumentu(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Zakres z przypisu wycina z dokumentu dokładnie treść fragmentu.

    To jest warunek działania podświetlenia: czytnik bierze tekst
    strony z `GET /sources/{id}/document` i wycina z niego kawałek po
    przesunięciach z przypisu.
    """
    zrodlo = _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Zdanie o zadłużeniu. [1]")

    dane = client.post("/chat", json={"question": "dług netto"}).json()
    fragment = dane["fragments"][0]
    dokument = client.get(f"/sources/{zrodlo['id']}/document").json()
    strona = next(
        s for s in dokument["pages"] if s["page_number"] == fragment["page_number"]
    )

    wyciety = strona["text"][fragment["start_char"] : fragment["end_char"]]
    assert wyciety == fragment["text"]


def test_puste_wyszukiwanie_daje_pusty_panel(
    baza_bez_api, model_odpowiadajacy
) -> None:
    """Bez źródeł nie ma czego pokazać w panelu."""
    model_odpowiadajacy("nieważne")

    dane = client.post("/chat", json={"question": "cokolwiek"}).json()

    assert dane["fragments"] == []
    assert dane["sources"] == []


# --- Weryfikacja odpowiedzi (Etap 7) ---------------------------------------


def _ocena(*zdania: tuple[str, str, str]) -> str:
    """Składa JSON z ocenami, jakiego oczekuje weryfikator."""
    return json.dumps(
        {
            "zdania": [
                {"zdanie": zdanie, "ocena": etykieta, "uzasadnienie": powod}
                for zdanie, etykieta, powod in zdania
            ]
        },
        ensure_ascii=False,
    )


def test_odpowiedz_z_podrzuconym_nieprawdziwym_zdaniem_zostaje_oznaczona(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Kryterium Etapu 7: zdanie nieobecne w źródłach jest oznaczone.

    Odpowiedź ma dwa zdania: jedno wzięte wprost ze sprawozdania i jedno
    celowo zmyślone. Weryfikacja ma wskazać to drugie i tylko to drugie.
    """
    _wgraj_raport(pdf_raportu)
    podrzucone = "Zarząd ogłosił przejęcie spółki Beta za 900 mln zł."
    prawdziwe = "Marża operacyjna wyniosła 11,5 procent. [1]"
    klient = model_odpowiadajacy(f"{prawdziwe} {podrzucone}")
    klient.ocena = _ocena(
        (prawdziwe, "potwierdzone", "Fragment [1] podaje marżę."),
        (
            podrzucone,
            "bez_potwierdzenia",
            "Fragmenty nie wspominają o przejęciu spółki Beta.",
        ),
    )

    dane = client.post("/chat", json={"question": "marża operacyjna"}).json()
    ocena = dane["verification"]

    assert ocena["unsupported"] == 1
    oznaczone = [
        zdanie
        for zdanie in ocena["sentences"]
        if zdanie["label"] != "potwierdzone"
    ]
    assert len(oznaczone) == 1
    assert oznaczone[0]["sentence"] == podrzucone
    assert "Beta" in oznaczone[0]["explanation"]


def test_oznaczone_zdanie_da_sie_wskazac_w_tekscie_odpowiedzi(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Zakres zdania wycina z odpowiedzi dokładnie to zdanie.

    Bez tego interfejs nie ma czego wyróżnić (SPEC sekcja 6, Etap 7).
    """
    _wgraj_raport(pdf_raportu)
    podrzucone = "Spółka zatrudnia 4200 osób."
    prawdziwe = "Marża operacyjna wyniosła 11,5 procent. [1]"
    klient = model_odpowiadajacy(f"{prawdziwe} {podrzucone}")
    klient.ocena = _ocena(
        (prawdziwe, "potwierdzone", "Jest we fragmencie."),
        (podrzucone, "bez_potwierdzenia", "Brak danych o zatrudnieniu."),
    )

    dane = client.post("/chat", json={"question": "marża"}).json()

    for zdanie in dane["verification"]["sentences"]:
        wyciety = dane["answer"][zdanie["start_char"] : zdanie["end_char"]]
        assert wyciety == zdanie["sentence"]


def test_weryfikacja_idzie_modelem_z_konfiguracji(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Odpowiada gpt-6.2-sol, ocenia gpt-6-luna (SPEC sekcja 11)."""
    _wgraj_raport(pdf_raportu)
    klient = model_odpowiadajacy("Marża wyniosła 11,5 procent. [1]")

    dane = client.post("/chat", json={"question": "marża"}).json()

    assert dane["model"] == "gpt-6.2-sol"
    assert dane["verification"]["model"] == "gpt-6-luna"
    assert klient.wywolania_odpowiedzi[0]["model"] == "gpt-6.2-sol"
    assert klient.wywolania_weryfikacji[0]["model"] == "gpt-6-luna"


def test_weryfikacja_dostaje_te_same_fragmenty_co_odpowiedz(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Ocena porównuje odpowiedź z tym, co model naprawdę dostał."""
    _wgraj_raport(pdf_raportu)
    klient = model_odpowiadajacy("Marża wyniosła 11,5 procent. [1]")

    dane = client.post("/chat", json={"question": "marża"}).json()
    tresc_weryfikacji = klient.wywolania_weryfikacji[0]["messages"][1]["content"]

    for fragment in dane["fragments"]:
        assert fragment["text"] in tresc_weryfikacji


def test_brak_odpowiedzi_nie_idzie_do_weryfikacji(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Stałego zdania o braku informacji nie ma po co sprawdzać."""
    _wgraj_raport(pdf_raportu)
    klient = model_odpowiadajacy(BRAK_INFORMACJI)

    dane = client.post("/chat", json={"question": "liczba pracowników"}).json()

    assert dane["has_answer"] is False
    assert dane["verification"]["sentences"] == []
    assert klient.wywolania_weryfikacji == []


def test_blad_weryfikacji_nie_zabiera_odpowiedzi(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy, monkeypatch
) -> None:
    """Odpowiedź przeżywa nieudane drugie przejście, z adnotacją."""
    _wgraj_raport(pdf_raportu)
    model_odpowiadajacy("Marża wyniosła 11,5 procent. [1]")
    monkeypatch.setattr(
        verifier,
        "verify_answer",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            ValueError("model weryfikujący niedostępny")
        ),
    )

    odpowiedz = client.post("/chat", json={"question": "marża"})
    dane = odpowiedz.json()

    assert odpowiedz.status_code == 200
    assert dane["answer"].startswith("Marża")
    assert dane["verification"]["sentences"] == []
    assert "niedostępny" in dane["verification"]["error"]


def test_odpowiedz_jest_zapisywana_razem_z_ocena(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy, tmp_path
) -> None:
    """Zapis daje materiał do statystyk (SPEC sekcja 6, Etap 7)."""
    _wgraj_raport(pdf_raportu)
    prawdziwe = "Marża operacyjna wyniosła 11,5 procent. [1]"
    zmyslone = "Spółka otworzyła oddział w Lizbonie."
    klient = model_odpowiadajacy(f"{prawdziwe} {zmyslone}")
    klient.ocena = _ocena(
        (prawdziwe, "potwierdzone", "Jest."),
        (zmyslone, "bez_potwierdzenia", "Brak w źródłach."),
    )

    client.post("/chat", json={"question": "marża operacyjna"})
    zapisy = storage.wczytaj()

    assert len(zapisy) == 1
    zapis = zapisy[0]
    assert zapis["question"] == "marża operacyjna"
    assert zapis["labels"]["potwierdzone"] == 1
    assert zapis["labels"]["bez_potwierdzenia"] == 1
    assert zapis["chat_model"] == "gpt-6.2-sol"
    assert zapis["verify_model"] == "gpt-6-luna"
    assert zapis["top_k"] == 5
    assert zapis["timestamp"]


def test_statystyki_licza_kolejne_odpowiedzi(
    baza_bez_api, pdf_raportu: bytes, model_odpowiadajacy
) -> None:
    """Dwa pytania to dwa wiersze historii i wspólny udział zdań."""
    _wgraj_raport(pdf_raportu)
    zdanie = "Marża wyniosła 11,5 procent. [1]"
    klient = model_odpowiadajacy(zdanie)
    klient.ocena = _ocena((zdanie, "potwierdzone", "Jest."))

    client.post("/chat", json={"question": "marża"})
    klient.ocena = _ocena((zdanie, "bez_potwierdzenia", "Nie ma."))
    client.post("/chat", json={"question": "marża jeszcze raz"})

    wynik = storage.statystyki()

    assert wynik["answers"] == 2
    assert wynik["sentences"] == 2
    assert wynik["supported_share"] == 0.5
    assert wynik["answers_with_issues"] == 1


# --- Dokumentacja ----------------------------------------------------------


def test_schemat_openapi_wymienia_chat(baza_bez_api) -> None:
    """Endpoint /chat jest w dokumentacji."""
    assert "/chat" in client.get("/openapi.json").json()["paths"]

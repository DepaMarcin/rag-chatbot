"""Testy zapisu ocenionych odpowiedzi (Etap 7).

Plik z historią leży w katalogu bazy wektorowej, więc testy korzystają
z `tmp_path` i nie dotykają danych autora.
"""

import json

import pytest

from app import storage
from app.generation.prompts import BEZ_POTWIERDZENIA, CZESCIOWO, POTWIERDZONE


def zbuduj_zapis(**zmiany) -> storage.ZapisOdpowiedzi:
    """Składa zapis odpowiedzi z sensownymi wartościami domyślnymi."""
    pola = {
        "timestamp": "2026-12-05T10:00:00+00:00",
        "question": "Jaka była marża operacyjna?",
        "answer": "Marża operacyjna wyniosła 11,5 procent. [1]",
        "has_answer": True,
        "chat_model": "gpt-6.2-sol",
        "verify_model": "gpt-6-luna",
        "fragment_count": 5,
        "cited_count": 1,
        "labels": storage.policz_etykiety([POTWIERDZONE]),
        "chunk_size": 800,
        "chunk_overlap": 100,
        "top_k": 5,
        "embedding_model": "text-embedding-3-small",
    }
    pola.update(zmiany)
    return storage.ZapisOdpowiedzi(**pola)


# --- Liczenie etykiet ------------------------------------------------------


def test_liczenie_etykiet_zawsze_ma_trzy_klucze() -> None:
    """Brakująca etykieta to zero, a nie brak klucza."""
    policzone = storage.policz_etykiety([POTWIERDZONE, POTWIERDZONE])

    assert policzone == {POTWIERDZONE: 2, CZESCIOWO: 0, BEZ_POTWIERDZENIA: 0}


def test_liczenie_etykiet_dla_pustej_listy() -> None:
    """Odpowiedź bez ocenionych zdań daje same zera."""
    assert set(storage.policz_etykiety([]).values()) == {0}


# --- Zapis i odczyt --------------------------------------------------------


def test_zapis_dopisuje_wiersz_na_koncu_pliku(tmp_path) -> None:
    """Każda odpowiedź to jeden wiersz JSON Lines."""
    storage.zapisz(zbuduj_zapis(question="pierwsze"), path=tmp_path)
    storage.zapisz(zbuduj_zapis(question="drugie"), path=tmp_path)

    plik = storage.sciezka_pliku(tmp_path)
    wiersze = plik.read_text(encoding="utf-8").strip().split("\n")

    assert len(wiersze) == 2
    assert json.loads(wiersze[0])["question"] == "pierwsze"
    assert json.loads(wiersze[1])["question"] == "drugie"


def test_zapis_zaklada_katalog_jesli_go_nie_ma(tmp_path) -> None:
    """Pierwsze pytanie może paść, zanim powstanie baza wektorowa."""
    katalog = tmp_path / "nowy" / "glebiej"

    plik = storage.zapisz(zbuduj_zapis(), path=katalog)

    assert plik.exists()


def test_odczyt_zwraca_zapisy_w_kolejnosci_dopisania(tmp_path) -> None:
    """Historia czyta się od najstarszego wpisu."""
    for numer in range(3):
        storage.zapisz(zbuduj_zapis(question=f"pytanie {numer}"), path=tmp_path)

    zapisy = storage.wczytaj(path=tmp_path)

    assert [zapis["question"] for zapis in zapisy] == [
        "pytanie 0",
        "pytanie 1",
        "pytanie 2",
    ]


def test_odczyt_bez_pliku_daje_pusta_liste(tmp_path) -> None:
    """Brak historii to nie błąd."""
    assert storage.wczytaj(path=tmp_path) == []


def test_uszkodzony_wiersz_psuje_tylko_siebie(tmp_path) -> None:
    """Przerwany zapis nie zabiera ze sobą reszty historii."""
    storage.zapisz(zbuduj_zapis(question="dobre"), path=tmp_path)
    plik = storage.sciezka_pliku(tmp_path)
    with plik.open("a", encoding="utf-8") as uchwyt:
        uchwyt.write('{"question": "urwane\n')
    storage.zapisz(zbuduj_zapis(question="kolejne dobre"), path=tmp_path)

    zapisy = storage.wczytaj(path=tmp_path)

    assert [zapis["question"] for zapis in zapisy] == ["dobre", "kolejne dobre"]


def test_zapis_zachowuje_polskie_znaki(tmp_path) -> None:
    """Plik ma być czytelny w edytorze, a nie pełen sekwencji ucieczki."""
    storage.zapisz(zbuduj_zapis(question="Jaka była marża?"), path=tmp_path)

    tresc = storage.sciezka_pliku(tmp_path).read_text(encoding="utf-8")

    assert "marża" in tresc


def test_zapis_niesie_parametry_przebiegu(tmp_path) -> None:
    """Bez parametrów wynik mówi, jak było, ale nie dlaczego."""
    storage.zapisz(zbuduj_zapis(top_k=8, chunk_size=1200), path=tmp_path)

    (zapis,) = storage.wczytaj(path=tmp_path)

    assert zapis["top_k"] == 8
    assert zapis["chunk_size"] == 1200
    assert zapis["embedding_model"] == "text-embedding-3-small"


# --- Statystyki ------------------------------------------------------------


def test_statystyki_pustej_historii(tmp_path) -> None:
    """Brak zapisów daje zera, a nie dzielenie przez zero."""
    wynik = storage.statystyki(path=tmp_path)

    assert wynik["answers"] == 0
    assert wynik["sentences"] == 0
    assert wynik["supported_share"] == 0.0


def test_statystyki_licza_zdania_a_nie_odpowiedzi(tmp_path) -> None:
    """Udział potwierdzonych liczy się po zdaniach."""
    storage.zapisz(
        zbuduj_zapis(
            labels=storage.policz_etykiety([POTWIERDZONE] * 3),
        ),
        path=tmp_path,
    )
    storage.zapisz(
        zbuduj_zapis(
            labels=storage.policz_etykiety([POTWIERDZONE, BEZ_POTWIERDZENIA]),
        ),
        path=tmp_path,
    )

    wynik = storage.statystyki(path=tmp_path)

    assert wynik["answers"] == 2
    assert wynik["sentences"] == 5
    assert wynik["labels"][POTWIERDZONE] == 4
    assert wynik["labels"][BEZ_POTWIERDZENIA] == 1
    assert wynik["supported_share"] == pytest.approx(0.8)


def test_statystyki_licza_odpowiedzi_z_zastrzezeniami(tmp_path) -> None:
    """Odpowiedź z jednym zdaniem częściowym też jest do sprawdzenia."""
    storage.zapisz(
        zbuduj_zapis(labels=storage.policz_etykiety([POTWIERDZONE])),
        path=tmp_path,
    )
    storage.zapisz(
        zbuduj_zapis(labels=storage.policz_etykiety([POTWIERDZONE, CZESCIOWO])),
        path=tmp_path,
    )
    storage.zapisz(
        zbuduj_zapis(labels=storage.policz_etykiety([BEZ_POTWIERDZENIA])),
        path=tmp_path,
    )

    wynik = storage.statystyki(path=tmp_path)

    assert wynik["answers_with_issues"] == 2


def test_statystyki_znosza_zapis_bez_etykiet(tmp_path) -> None:
    """Wpis z nieudanej weryfikacji nie wywraca liczenia."""
    storage.zapisz(zbuduj_zapis(labels={}), path=tmp_path)

    wynik = storage.statystyki(path=tmp_path)

    assert wynik["answers"] == 1
    assert wynik["sentences"] == 0

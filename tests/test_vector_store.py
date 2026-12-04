"""Testy bazy wektorowej: zapis źródeł, lista, usuwanie i wyszukiwanie.

Każdy test dostaje własny katalog bazy (fixture `baza_wektorowa`) i
sztuczny model embeddingów (fixture `embed_testowy`), więc testy nie
wołają API OpenAI, nie dotykają bazy autora i nie zależą od siebie.

Zapytania w testach wyszukiwania zostały sprawdzone empirycznie na tym
materiale — sztuczny model rozpoznaje wspólne wyrazy, nie znaczenie,
więc pytania używają słów występujących w dokumencie dosłownie.
"""

from pathlib import Path

import pytest

from app.ingestion.chunker import Chunk, chunk_pdf_pages, chunk_web_page
from app.ingestion.pdf_loader import load_pdf_bytes
from app.ingestion.web_loader import extract_article
from app.retrieval import vector_store
from tests.conftest import URL_ARTYKULU


@pytest.fixture
def fragmenty_raportu(pdf_raportu: bytes) -> list[Chunk]:
    """Fragmenty dwustronicowego sprawozdania."""
    return chunk_pdf_pages(load_pdf_bytes(pdf_raportu))


@pytest.fixture
def raport_w_bazie(
    baza_wektorowa: Path, embed_testowy, fragmenty_raportu: list[Chunk]
) -> vector_store.Source:
    """Sprawozdanie dodane do bazy jako źródło typu pdf."""
    return vector_store.add_source(
        chunks=fragmenty_raportu,
        source_type="pdf",
        source_name="sprawozdanie_2025.pdf",
        location="sprawozdanie_2025.pdf",
        embed_fn=embed_testowy,
    )


# --- Dodawanie źródła ------------------------------------------------------


def test_dodane_zrodlo_ma_identyfikator_i_liczbe_fragmentow(
    raport_w_bazie: vector_store.Source, fragmenty_raportu: list[Chunk]
) -> None:
    """Zapis zwraca identyfikator źródła i liczbę zapisanych fragmentów."""
    assert raport_w_bazie.id
    assert raport_w_bazie.type == "pdf"
    assert raport_w_bazie.chunk_count == len(fragmenty_raportu)


def test_fragmenty_trafiaja_do_kolekcji(
    baza_wektorowa: Path,
    raport_w_bazie: vector_store.Source,
    fragmenty_raportu: list[Chunk],
) -> None:
    """W kolekcji jest dokładnie tyle wpisów, ile fragmentów."""
    assert vector_store.get_collection().count() == len(fragmenty_raportu)


def test_kazde_dodanie_dostaje_inny_identyfikator(
    baza_wektorowa: Path, embed_testowy, fragmenty_raportu: list[Chunk]
) -> None:
    """Dwukrotne dodanie tego samego pliku daje dwa osobne źródła.

    Rozpoznawanie duplikatów jest poza zakresem wersji 1 — ważne jest,
    by identyfikatory się nie zderzały i każde źródło dało się usunąć
    osobno.
    """
    pierwsze = vector_store.add_source(
        fragmenty_raportu, "pdf", "a.pdf", "a.pdf", embed_fn=embed_testowy
    )
    drugie = vector_store.add_source(
        fragmenty_raportu, "pdf", "a.pdf", "a.pdf", embed_fn=embed_testowy
    )

    assert pierwsze.id != drugie.id


def test_pusta_lista_fragmentow_zglasza_blad(
    baza_wektorowa: Path, embed_testowy
) -> None:
    """Źródło bez fragmentów jest odrzucane."""
    with pytest.raises(ValueError, match="nie ma żadnych fragmentów"):
        vector_store.add_source([], "pdf", "x.pdf", "x.pdf", embed_fn=embed_testowy)


def test_nieznany_rodzaj_zrodla_zglasza_blad(
    baza_wektorowa: Path, embed_testowy, fragmenty_raportu: list[Chunk]
) -> None:
    """Rodzaj źródła inny niż pdf albo url jest odrzucany."""
    with pytest.raises(ValueError, match="Nieznany rodzaj źródła"):
        vector_store.add_source(
            fragmenty_raportu, "docx", "x", "x", embed_fn=embed_testowy
        )


def test_rozjechana_liczba_wektorow_zglasza_blad(
    baza_wektorowa: Path, fragmenty_raportu: list[Chunk]
) -> None:
    """Gdy wektorów jest mniej niż fragmentów, zapis jest przerywany.

    To zabezpieczenie przed najgroźniejszym cichym błędem w RAG:
    fragment z cudzym embeddingiem nie wywołuje wyjątku, tylko sprawia,
    że wyszukiwanie zwraca bzdury, których nikt nie zauważy.
    """

    def ulomny_embedding(teksty: list[str]) -> list[list[float]]:
        return [[1.0, 0.0]] * (len(teksty) - 1)

    with pytest.raises(ValueError, match="nie zgadza się z liczbą fragmentów"):
        vector_store.add_source(
            fragmenty_raportu, "pdf", "x.pdf", "x.pdf", embed_fn=ulomny_embedding
        )


# --- Lista źródeł ----------------------------------------------------------


def test_pusta_baza_daje_pusta_liste(baza_wektorowa: Path) -> None:
    """Brak źródeł to pusta lista, nie błąd."""
    assert vector_store.list_sources() == []


def test_lista_zawiera_dodane_zrodlo(
    raport_w_bazie: vector_store.Source, fragmenty_raportu: list[Chunk]
) -> None:
    """Dodane źródło pojawia się na liście z właściwą liczbą fragmentów."""
    zrodla = vector_store.list_sources()

    assert len(zrodla) == 1
    assert zrodla[0].id == raport_w_bazie.id
    assert zrodla[0].name == "sprawozdanie_2025.pdf"
    assert zrodla[0].chunk_count == len(fragmenty_raportu)


def test_lista_jest_posortowana_po_nazwie(
    baza_wektorowa: Path, embed_testowy, fragmenty_raportu: list[Chunk]
) -> None:
    """Źródła wracają w kolejności alfabetycznej, niezależnie od dodania."""
    for nazwa in ("zeta.pdf", "alfa.pdf", "Beta.pdf"):
        vector_store.add_source(
            fragmenty_raportu, "pdf", nazwa, nazwa, embed_fn=embed_testowy
        )

    nazwy = [zrodlo.name for zrodlo in vector_store.list_sources()]

    assert nazwy == ["alfa.pdf", "Beta.pdf", "zeta.pdf"]


def test_lista_rozdziela_pdf_i_strone_www(
    baza_wektorowa: Path,
    embed_testowy,
    fragmenty_raportu: list[Chunk],
    html_artykulu: str,
) -> None:
    """Oba rodzaje źródeł są na liście z właściwym typem."""
    vector_store.add_source(
        fragmenty_raportu, "pdf", "raport.pdf", "raport.pdf", embed_fn=embed_testowy
    )
    strona = extract_article(html_artykulu, URL_ARTYKULU)
    vector_store.add_source(
        chunk_web_page(strona),
        "url",
        strona.title,
        strona.url,
        embed_fn=embed_testowy,
    )

    typy = {zrodlo.type: zrodlo.location for zrodlo in vector_store.list_sources()}

    assert typy["pdf"] == "raport.pdf"
    assert typy["url"] == URL_ARTYKULU


# --- Usuwanie --------------------------------------------------------------


def test_usuniecie_zwraca_liczbe_fragmentow(
    raport_w_bazie: vector_store.Source, fragmenty_raportu: list[Chunk]
) -> None:
    """Usunięcie źródła zwraca liczbę usuniętych fragmentów."""
    assert vector_store.delete_source(raport_w_bazie.id) == len(fragmenty_raportu)


def test_po_usunieciu_zrodla_nie_ma_na_liscie(
    raport_w_bazie: vector_store.Source,
) -> None:
    """Usunięte źródło znika z listy i z kolekcji."""
    vector_store.delete_source(raport_w_bazie.id)

    assert vector_store.list_sources() == []
    assert vector_store.get_collection().count() == 0


def test_usuniecie_nie_rusza_pozostalych_zrodel(
    baza_wektorowa: Path, embed_testowy, fragmenty_raportu: list[Chunk]
) -> None:
    """Usuwamy jedno źródło, drugie zostaje nietknięte."""
    pierwsze = vector_store.add_source(
        fragmenty_raportu, "pdf", "a.pdf", "a.pdf", embed_fn=embed_testowy
    )
    drugie = vector_store.add_source(
        fragmenty_raportu, "pdf", "b.pdf", "b.pdf", embed_fn=embed_testowy
    )

    vector_store.delete_source(pierwsze.id)

    pozostale = vector_store.list_sources()
    assert [zrodlo.id for zrodlo in pozostale] == [drugie.id]
    assert pozostale[0].chunk_count == len(fragmenty_raportu)


def test_usuniecie_nieistniejacego_zrodla_zglasza_keyerror(
    baza_wektorowa: Path,
) -> None:
    """Nieznany identyfikator daje KeyError, nie ciche powodzenie.

    Endpoint zamienia to na 404 — bez rozróżnienia API udawałoby, że
    usunęło coś, czego nie było.
    """
    with pytest.raises(KeyError):
        vector_store.delete_source("nie-ma-takiego-zrodla")


# --- Wyszukiwanie ----------------------------------------------------------


def test_wyszukiwanie_w_pustej_bazie_daje_pusta_liste(
    baza_wektorowa: Path, embed_testowy
) -> None:
    """Pytanie do pustej bazy daje pustą listę, nie błąd."""
    assert vector_store.search("cokolwiek", embed_fn=embed_testowy) == []


def test_wyszukiwanie_znajduje_fragment_na_temat(
    raport_w_bazie: vector_store.Source, embed_testowy
) -> None:
    """Kryterium Etapu 3: pytanie wyciąga fragment mówiący o tej sprawie.

    Pytanie o zadłużenie musi trafić w stronę 2, gdzie jest sytuacja
    płynnościowa — a nie w stronę 1 o przychodach.
    """
    wyniki = vector_store.search(
        "dlug netto zadluzenie", top_k=3, embed_fn=embed_testowy
    )

    assert wyniki
    assert wyniki[0].page_number == 2
    assert "Dlug netto" in wyniki[0].text


@pytest.mark.parametrize(
    ("pytanie", "oczekiwana_strona"),
    [
        ("dlug netto zadluzenie", 2),
        ("przychody ze sprzedazy wzrost", 1),
        ("dywidendy na akcje", 1),
        ("czynniki ryzyka kursu euro", 2),
        ("naklady inwestycyjne centrum logistyczne", 2),
    ],
)
def test_rozne_pytania_trafiaja_we_wlasciwa_strone(
    raport_w_bazie: vector_store.Source,
    embed_testowy,
    pytanie: str,
    oczekiwana_strona: int,
) -> None:
    """Pięć pytań o różne części raportu trafia we właściwe strony."""
    wyniki = vector_store.search(pytanie, top_k=2, embed_fn=embed_testowy)

    assert wyniki[0].page_number == oczekiwana_strona


def test_wyniki_sa_uporzadkowane_od_najbardziej_podobnego(
    raport_w_bazie: vector_store.Source, embed_testowy
) -> None:
    """Podobieństwo maleje wraz z pozycją na liście wyników."""
    wyniki = vector_store.search(
        "czynniki ryzyka kursu euro", top_k=4, embed_fn=embed_testowy
    )

    podobienstwa = [wynik.similarity for wynik in wyniki]
    assert podobienstwa == sorted(podobienstwa, reverse=True)


def test_top_k_ogranicza_liczbe_wynikow(
    raport_w_bazie: vector_store.Source, embed_testowy
) -> None:
    """Zwracamy tyle wyników, ile poproszono."""
    assert len(vector_store.search("przychody", top_k=2, embed_fn=embed_testowy)) == 2


def test_top_k_wieksze_niz_baza_nie_wywala_sie(
    raport_w_bazie: vector_store.Source,
    embed_testowy,
    fragmenty_raportu: list[Chunk],
) -> None:
    """Prośba o więcej wyników niż fragmentów zwraca wszystkie.

    ChromaDB zgłasza błąd, gdy n_results przekracza rozmiar kolekcji,
    więc liczba jest przycinana.
    """
    wyniki = vector_store.search("przychody", top_k=500, embed_fn=embed_testowy)

    assert len(wyniki) == len(fragmenty_raportu)


def test_domyslne_top_k_pochodzi_z_konfiguracji(
    raport_w_bazie: vector_store.Source, embed_testowy
) -> None:
    """Bez podanego top_k brana jest wartość z konfiguracji (TOP_K=5)."""
    wyniki = vector_store.search("przychody", embed_fn=embed_testowy)

    # Raport ma 4 fragmenty, a TOP_K wynosi 5 — wracają wszystkie.
    assert len(wyniki) == 4


def test_wynik_zawiera_metadane_cytowania(
    raport_w_bazie: vector_store.Source, embed_testowy
) -> None:
    """Wynik niesie wszystko, co potrzebne do wskazania źródła."""
    wynik = vector_store.search(
        "dlug netto zadluzenie", top_k=1, embed_fn=embed_testowy
    )[0]

    assert wynik.source_id == raport_w_bazie.id
    assert wynik.source_type == "pdf"
    assert wynik.source_name == "sprawozdanie_2025.pdf"
    assert wynik.location == "sprawozdanie_2025.pdf"
    assert wynik.page_number == 2
    assert wynik.chunk_index >= 0
    assert wynik.end_char > wynik.start_char


def test_przesuniecia_wskazuja_ten_sam_tekst_w_dokumencie(
    raport_w_bazie: vector_store.Source, embed_testowy, pdf_raportu: bytes
) -> None:
    """Niezmiennik z Etapu 2 przeżywa podróż przez bazę wektorową.

    Fragment wyjęty z bazy daje się odnaleźć w tekście strony pod
    zapisanymi przesunięciami. Na tym oprze się podświetlanie akapitu
    w Etapie 6 — gdyby baza gubiła przesunięcia, przypisy wskazywałyby
    niewłaściwe miejsce.
    """
    teksty_stron = {
        strona.page_number: strona.text for strona in load_pdf_bytes(pdf_raportu)
    }

    wyniki = vector_store.search("przychody", top_k=4, embed_fn=embed_testowy)

    assert wyniki
    for wynik in wyniki:
        tekst_strony = teksty_stron[wynik.page_number]
        assert wynik.text == tekst_strony[wynik.start_char : wynik.end_char]


def test_strona_www_nie_ma_numeru_strony(
    baza_wektorowa: Path, embed_testowy, html_artykulu: str
) -> None:
    """Dla źródła typu url numer strony wraca jako None.

    ChromaDB nie przyjmuje None w metadanych, więc numer jest pomijany
    przy zapisie — test pilnuje, że odczyt zamienia brak klucza na None,
    a nie na zero albo wyjątek.
    """
    strona = extract_article(html_artykulu, URL_ARTYKULU)
    vector_store.add_source(
        chunk_web_page(strona),
        "url",
        strona.title,
        strona.url,
        embed_fn=embed_testowy,
    )

    wynik = vector_store.search(
        "przychody wyniosły", top_k=1, embed_fn=embed_testowy
    )[0]

    assert wynik.page_number is None
    assert wynik.source_type == "url"
    assert wynik.location == URL_ARTYKULU


def test_wyszukiwanie_obejmuje_wszystkie_zrodla(
    baza_wektorowa: Path,
    embed_testowy,
    fragmenty_raportu: list[Chunk],
    html_artykulu: str,
) -> None:
    """Pytanie przeszukuje całą bazę wiedzy, nie jedno źródło."""
    vector_store.add_source(
        fragmenty_raportu, "pdf", "raport.pdf", "raport.pdf", embed_fn=embed_testowy
    )
    strona = extract_article(html_artykulu, URL_ARTYKULU)
    vector_store.add_source(
        chunk_web_page(strona), "url", strona.title, strona.url, embed_fn=embed_testowy
    )

    wyniki = vector_store.search("przychody", top_k=10, embed_fn=embed_testowy)

    assert {wynik.source_type for wynik in wyniki} == {"pdf", "url"}


def test_podobienstwo_jest_odwrotnoscia_odleglosci(
    raport_w_bazie: vector_store.Source, embed_testowy
) -> None:
    """similarity = 1 - distance, żeby większa wartość znaczyła „bliżej"."""
    wynik = vector_store.search("przychody", top_k=1, embed_fn=embed_testowy)[0]

    assert wynik.similarity == pytest.approx(1.0 - wynik.distance)


# --- Sprawdzanie parametrów wyszukiwania -----------------------------------


@pytest.mark.parametrize("zle_pytanie", ["", "   ", "\n"])
def test_puste_pytanie_zglasza_blad(
    baza_wektorowa: Path, embed_testowy, zle_pytanie: str
) -> None:
    """Puste pytanie jest odrzucane."""
    with pytest.raises(ValueError, match="Zapytanie jest puste"):
        vector_store.search(zle_pytanie, embed_fn=embed_testowy)


@pytest.mark.parametrize("zle_top_k", [0, -1])
def test_niedodatnie_top_k_zglasza_blad(
    baza_wektorowa: Path, embed_testowy, zle_top_k: int
) -> None:
    """top_k musi być dodatnie."""
    with pytest.raises(ValueError, match="top_k musi być dodatnie"):
        vector_store.search("pytanie", top_k=zle_top_k, embed_fn=embed_testowy)

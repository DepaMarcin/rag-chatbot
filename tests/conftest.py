"""Wspólne materiały testowe dla testów wczytywania źródeł.

PDF jest składany programowo, a nie trzymany jako plik binarny w repo.
Dwa powody: widać dokładnie, jaki tekst wchodzi do testu (więc wiadomo,
czego oczekiwać od ekstrakcji), i repozytorium zostaje czyste.

HTML jest zapisany jako napis, bo testy ekstrakcji nie mogą zależeć od
sieci — cudzy serwer bywa niedostępny, a treść artykułu się zmienia.
"""

import math
import re
import zlib

import pytest

from app.config import get_settings
from app.retrieval import vector_store
from app.retrieval.vector_store import SearchResult

# --- Treść przykładowego raportu -------------------------------------------
#
# Tekst jest w ASCII, bez polskich znaków diakrytycznych. Standardowa
# czcionka Helvetica w PDF nie ma glifów dla "ł", "ą" czy "ę", a dodanie
# własnej czcionki do pliku przesłoniłoby to, co test ma sprawdzać.
# Polskie znaki w prawdziwych PDF-ach obsługuje pypdf i sprawdzamy to
# osobno na tekście HTML.

STRONA_1 = [
    "SPRAWOZDANIE ZARZADU ZA ROK OBROTOWY 2025",
    "",
    "Przychody ze sprzedazy netto grupy kapitalowej wyniosly 1 284,6 mln zl",
    "wobec 1 102,3 mln zl rok wczesniej, co oznacza wzrost o 16,5 procent.",
    "Glownym motorem wzrostu byl segment uslug cyfrowych, ktorego przychody",
    "zwiekszyly sie o 41,2 procent i stanowily 28 procent przychodow grupy.",
    "Segment tradycyjnej dystrybucji odnotowal wzrost o 4,1 procent.",
    "",
    "Zysk operacyjny osiagnal poziom 147,9 mln zl przy marzy operacyjnej",
    "11,5 procent. Rok wczesniej marza wynosila 9,8 procent. Poprawa wynika",
    "z wyzszego udzialu uslug cyfrowych w strukturze sprzedazy oraz",
    "z zakonczenia programu restrukturyzacji centrow logistycznych.",
    "",
    "Zysk netto przypisany akcjonariuszom jednostki dominujacej wyniosl",
    "112,4 mln zl, co daje zysk na jedna akcje w wysokosci 3,84 zl.",
    "Zarzad bedzie rekomendowal wyplate dywidendy w kwocie 1,20 zl na akcje,",
    "co odpowiada 31 procent zysku netto i jest zgodne z przyjeta polityka",
    "dywidendowa przewidujaca wyplate od 25 do 40 procent zysku.",
]

STRONA_2 = [
    "SYTUACJA PLYNNOSCIOWA I ZADLUZENIE",
    "",
    "Na dzien 31 grudnia 2025 roku grupa dysponowala srodkami pienieznymi",
    "w wysokosci 318,2 mln zl oraz niewykorzystanymi liniami kredytowymi",
    "na kwote 250 mln zl. Dlug netto wyniosl 402,7 mln zl, a wskaznik dlugu",
    "netto do wyniku EBITDA osiagnal poziom 1,9 wobec 2,4 rok wczesniej.",
    "",
    "Przeplywy pieniezne z dzialalnosci operacyjnej wyniosly 198,3 mln zl.",
    "Naklady inwestycyjne zamkniely sie kwota 86,1 mln zl i dotyczyly",
    "przede wszystkim rozbudowy platformy sprzedazy internetowej oraz",
    "modernizacji centrum logistycznego w Strykowie.",
    "",
    "CZYNNIKI RYZYKA",
    "",
    "Zarzad identyfikuje trzy glowne czynniki ryzyka na rok 2026.",
    "Pierwszym jest wrazliwosc na zmiany kursu euro, w ktorym rozliczane",
    "jest 62 procent zakupow towarow. Drugim jest rosnaca konkurencja",
    "platform zagranicznych w segmencie cyfrowym. Trzecim jest ryzyko",
    "przedluzenia procedur administracyjnych dla planowanej inwestycji",
    "w nowe centrum logistyczne w regionie poludniowym.",
]


def _escape_pdf_string(tekst: str) -> str:
    """Zabezpiecza znaki o specjalnym znaczeniu w napisach PDF.

    W składni PDF napis zapisujemy w nawiasach okrągłych, więc nawiasy
    i odwrotny ukośnik muszą być poprzedzone ukośnikiem.

    Args:
        tekst: Napis do wstawienia do strumienia treści PDF.

    Returns:
        Napis z zabezpieczonymi znakami specjalnymi.
    """
    return tekst.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _strumien_tresci(wiersze: list[str]) -> bytes:
    """Buduje strumień treści jednej strony PDF.

    Operatory: BT/ET otwierają i zamykają blok tekstu, Tf wybiera
    czcionkę i jej rozmiar, Td ustawia pozycję startową, TL odstęp
    międzywierszowy, Tj rysuje napis, a T* przechodzi do nowego wiersza.

    Args:
        wiersze: Wiersze tekstu do umieszczenia na stronie.

    Returns:
        Strumień treści strony jako bajty.
    """
    czesci = ["BT", "/F1 11 Tf", "14 TL", "56 760 Td"]
    for wiersz in wiersze:
        czesci.append(f"({_escape_pdf_string(wiersz)}) Tj")
        czesci.append("T*")
    czesci.append("ET")
    return "\n".join(czesci).encode("latin-1")


def zbuduj_pdf(strony: list[list[str]]) -> bytes:
    """Składa poprawny plik PDF z podanych stron tekstu.

    Plik ma pełną tablicę xref z prawdziwymi przesunięciami bajtowymi,
    więc jest czytelny dla każdego czytnika PDF, nie tylko dla pypdf
    w trybie naprawy uszkodzonych plików.

    Args:
        strony: Lista stron; każda strona to lista wierszy tekstu.

    Returns:
        Zawartość pliku PDF jako bajty.
    """
    # Numeracja obiektów: 1 - katalog, 2 - drzewo stron, 3 - czcionka,
    # dalej parami obiekt strony i jej strumień treści.
    obiekty: dict[int, bytes] = {}

    pierwszy_numer_strony = 4
    numery_stron = [
        pierwszy_numer_strony + 2 * indeks for indeks in range(len(strony))
    ]
    odwolania = " ".join(f"{numer} 0 R" for numer in numery_stron)

    obiekty[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    obiekty[2] = (
        f"<< /Type /Pages /Kids [{odwolania}] /Count {len(strony)} >>"
    ).encode("latin-1")
    obiekty[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"

    for indeks, wiersze in enumerate(strony):
        numer_strony = numery_stron[indeks]
        numer_tresci = numer_strony + 1
        obiekty[numer_strony] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> "
            f"/Contents {numer_tresci} 0 R >>"
        ).encode("latin-1")

        strumien = _strumien_tresci(wiersze)
        obiekty[numer_tresci] = (
            f"<< /Length {len(strumien)} >>\nstream\n".encode("latin-1")
            + strumien
            + b"\nendstream"
        )

    # Zapis obiektów po kolei, z zapamiętaniem przesunięcia każdego z nich.
    plik = bytearray(b"%PDF-1.4\n")
    przesuniecia: dict[int, int] = {}

    for numer in sorted(obiekty):
        przesuniecia[numer] = len(plik)
        plik += f"{numer} 0 obj\n".encode("latin-1")
        plik += obiekty[numer]
        plik += b"\nendobj\n"

    # Tablica xref wskazuje czytnikowi, gdzie leży każdy obiekt.
    liczba_obiektow = max(obiekty) + 1
    poczatek_xref = len(plik)
    plik += f"xref\n0 {liczba_obiektow}\n".encode("latin-1")
    plik += b"0000000000 65535 f \n"
    for numer in range(1, liczba_obiektow):
        if numer in przesuniecia:
            plik += f"{przesuniecia[numer]:010d} 00000 n \n".encode("latin-1")
        else:
            # Numer nieużywany — oznaczony jako wolny.
            plik += b"0000000000 65535 f \n"

    plik += (
        f"trailer\n<< /Size {liczba_obiektow} /Root 1 0 R >>\n"
        f"startxref\n{poczatek_xref}\n%%EOF\n"
    ).encode("latin-1")

    return bytes(plik)


@pytest.fixture
def pdf_raportu() -> bytes:
    """Dwustronicowy PDF przypominający sprawozdanie zarządu spółki."""
    return zbuduj_pdf([STRONA_1, STRONA_2])


@pytest.fixture
def plik_pdf_raportu(tmp_path, pdf_raportu: bytes):
    """Ten sam PDF zapisany na dysk w katalogu tymczasowym testu."""
    sciezka = tmp_path / "sprawozdanie_2025.pdf"
    sciezka.write_bytes(pdf_raportu)
    return sciezka


# --- Przykładowa strona internetowa ----------------------------------------
#
# HTML celowo zawiera menu, pasek boczny, stopkę i blok reklamowy.
# Test sprawdza, czy trafilatura zostawia sam artykuł, bo nawigacja
# powtórzona w każdym fragmencie rozmywałaby embeddingi.

HTML_ARTYKULU = """<!doctype html>
<html lang="pl">
<head>
  <meta charset="utf-8">
  <title>Wyniki kwartalne spółki Alfa SA przebiły prognozy analityków</title>
  <meta name="description" content="Omówienie raportu za trzeci kwartał.">
</head>
<body>
  <nav class="menu">
    <a href="/">Strona główna</a>
    <a href="/gospodarka">Gospodarka</a>
    <a href="/gielda">Giełda</a>
    <a href="/waluty">Waluty</a>
    <a href="/logowanie">Zaloguj się</a>
  </nav>

  <div class="reklama">Konto maklerskie bez opłat — sprawdź ofertę!</div>

  <article>
    <h1>Wyniki kwartalne spółki Alfa SA przebiły prognozy analityków</h1>
    <p class="autor">Redakcja · 14 listopada 2025</p>

    <p>Spółka Alfa SA opublikowała raport za trzeci kwartał 2025 roku.
    Przychody wyniosły 412,8 mln zł i były o 18,3 procent wyższe niż
    w analogicznym okresie poprzedniego roku. Konsensus analityków
    zakładał 389 mln zł, więc wynik przebił oczekiwania o ponad
    6 procent.</p>

    <p>Zysk operacyjny sięgnął 52,1 mln zł wobec 38,7 mln zł rok
    wcześniej. Marża operacyjna poprawiła się z 11,1 do 12,6 procent.
    Zarząd tłumaczy poprawę wyższym udziałem produktów o większej marży
    oraz oszczędnościami w logistyce po zamknięciu dwóch magazynów
    regionalnych.</p>

    <p>Dług netto spadł do 184 mln zł, a wskaźnik długu netto do EBITDA
    obniżył się do 1,4. Spółka podtrzymała całoroczną prognozę
    przychodów w przedziale od 1,58 do 1,64 mld zł.</p>

    <table>
      <tr><th>Wskaźnik</th><th>III kw. 2025</th><th>III kw. 2024</th></tr>
      <tr><td>Przychody</td><td>412,8 mln zł</td><td>348,9 mln zł</td></tr>
      <tr><td>Zysk operacyjny</td><td>52,1 mln zł</td><td>38,7 mln zł</td></tr>
    </table>

    <p>Na zamknięciu sesji kurs akcji wzrósł o 4,2 procent przy obrotach
    trzykrotnie wyższych od średniej z ostatniego miesiąca.</p>
  </article>

  <aside class="sidebar">
    <h3>Czytaj także</h3>
    <ul>
      <li><a href="/a1">Beta SA tnie prognozy</a></li>
      <li><a href="/a2">Kurs euro najwyżej od marca</a></li>
    </ul>
  </aside>

  <footer>
    <p>© 2025 Serwis Giełdowy. Wszelkie prawa zastrzeżone.</p>
    <p>Polityka prywatności · Regulamin · Kontakt</p>
  </footer>
</body>
</html>
"""

URL_ARTYKULU = "https://przyklad.test/gielda/alfa-sa-wyniki-iii-kwartal"


@pytest.fixture
def html_artykulu() -> str:
    """HTML artykułu giełdowego z menu, paskiem bocznym i stopką."""
    return HTML_ARTYKULU

# --- Sztuczny model embeddingów -------------------------------------------
#
# Testy nie wołają API OpenAI: kosztowałoby to pieniądze, wymagałoby
# klucza i dawało za każdym razem inny wynik. Zamiast tego liczymy
# embedding lokalnie, metodą worka słów (bag of words):
#
#   1. tekst rozbijamy na wyrazy,
#   2. każdy wyraz trafia do jednego z WYMIAROW_TESTOWYCH kubełków,
#      wybranego stabilnym skrótem (crc32, nie hash() — ten jest losowany
#      przy każdym uruchomieniu Pythona),
#   3. wektor normalizujemy do długości 1, żeby miara kosinusowa
#      porównywała kierunki, a nie długości tekstów.
#
# To nie jest model znaczenia: rozpoznaje wspólne wyrazy, nie sens.
# Wystarcza jednak, by sprawdzić, że cała maszyneria działa — zapytanie
# o dług netto wyciąga z bazy fragment mówiący o długu netto. Jakość
# prawdziwych embeddingów sprawdzamy osobno, poza zestawem testów.

# Liczba wymiarów wektora. Musi być wyraźnie większa niż liczba
# różnych wyrazów w materiale testowym, inaczej wyrazy wpadają do tych
# samych kubełków i podobieństwo przestaje odpowiadać treści. Przy 64
# wymiarach zapytanie o dług netto wyciągało stronę o przychodach —
# czysty artefakt kolizji.
WYMIAROW_TESTOWYCH = 1024


def _kubelek(slowo: str) -> int:
    """Przypisuje wyraz do kubełka w sposób stabilny między uruchomieniami."""
    return zlib.crc32(slowo.encode("utf-8")) % WYMIAROW_TESTOWYCH


def sztuczny_embedding(teksty: list[str]) -> list[list[float]]:
    """Liczy embeddingi metodą worka słów — zamiennik API w testach.

    Args:
        teksty: Teksty do zamiany na wektory.

    Returns:
        Lista znormalizowanych wektorów, po jednym na tekst.
    """
    wektory: list[list[float]] = []

    for tekst in teksty:
        wektor = [0.0] * WYMIAROW_TESTOWYCH
        for slowo in re.findall(r"\w+", tekst.lower()):
            wektor[_kubelek(slowo)] += 1.0

        dlugosc = math.sqrt(sum(skladowa * skladowa for skladowa in wektor))
        if dlugosc == 0:
            # Tekst bez wyrazów — wektor zerowy psułby miarę kosinusową,
            # więc dajemy mu jeden ustalony kierunek.
            wektor[0] = 1.0
            dlugosc = 1.0

        wektory.append([skladowa / dlugosc for skladowa in wektor])

    return wektory


@pytest.fixture
def embed_testowy():
    """Funkcja licząca embeddingi bez sięgania do API."""
    return sztuczny_embedding


@pytest.fixture
def baza_wektorowa(tmp_path, monkeypatch):
    """Izolowana baza ChromaDB w katalogu tymczasowym testu.

    Podmienia CHROMA_PATH i czyści cache ustawień, więc kod produkcyjny
    — także endpointy, które nie przyjmują ścieżki — pisze do katalogu
    testu, a nie do bazy autora.

    Yields:
        Ścieżka katalogu bazy używanego przez test.
    """
    katalog = tmp_path / "chroma"
    monkeypatch.setenv("CHROMA_PATH", str(katalog))
    get_settings.cache_clear()

    yield katalog

    get_settings.cache_clear()


@pytest.fixture
def baza_bez_api(baza_wektorowa, monkeypatch):
    """Izolowana baza, w której domyślne liczenie embeddingów nie woła API.

    Podmienia embed_texts wewnątrz vector_store, więc funkcje wywołane
    bez parametru embed_fn (tak robią endpointy) też używają sztucznego
    modelu.

    Yields:
        Ścieżka katalogu bazy używanego przez test.
    """
    monkeypatch.setattr(vector_store, "embed_texts", sztuczny_embedding)

    yield baza_wektorowa


# --- Gotowe wyniki wyszukiwania -------------------------------------------
#
# Testy promptów i modelu językowego nie potrzebują bazy wektorowej —
# potrzebują tylko obiektów SearchResult. Składamy je wprost, żeby test
# nie zależał od ChromaDB ani od jakości wyszukiwania.


def zbuduj_wynik(
    tekst: str = "Zysk operacyjny wyniosl 147,9 mln zl.",
    source_name: str = "sprawozdanie_2025.pdf",
    source_type: str = "pdf",
    location: str | None = None,
    page_number: int | None = 1,
    chunk_index: int = 0,
    similarity: float = 0.8,
    source_id: str = "zrodlo-1",
) -> SearchResult:
    """Składa jeden wynik wyszukiwania o zadanych cechach."""
    return SearchResult(
        text=tekst,
        source_id=source_id,
        source_type=source_type,
        source_name=source_name,
        location=location if location is not None else source_name,
        page_number=page_number,
        start_char=0,
        end_char=len(tekst),
        chunk_index=chunk_index,
        distance=1.0 - similarity,
        similarity=similarity,
    )


@pytest.fixture
def wyniki_przykladowe() -> list[SearchResult]:
    """Trzy wyniki: dwa z PDF (różne strony) i jeden ze strony www."""
    return [
        zbuduj_wynik(
            tekst="Zysk operacyjny wyniosl 147,9 mln zl przy marzy 11,5 procent.",
            page_number=1,
            chunk_index=0,
            similarity=0.82,
        ),
        zbuduj_wynik(
            tekst="Dlug netto wyniosl 402,7 mln zl na koniec roku.",
            page_number=2,
            chunk_index=2,
            similarity=0.61,
        ),
        zbuduj_wynik(
            tekst="Kurs akcji wzrosl o 4,2 procent na zamknieciu sesji.",
            source_name="Wyniki kwartalne Alfa SA",
            source_type="url",
            location="https://przyklad.test/alfa-sa",
            page_number=None,
            chunk_index=5,
            similarity=0.44,
            source_id="zrodlo-2",
        ),
    ]


# --- Bezpiecznik: żaden test nie woła prawdziwego API -----------------------
#
# Moduły importują `get_client` do swojej przestrzeni nazw, więc podmiana
# `app.openai_client.get_client` już ich nie dotyczy — trzeba podmienić
# każdy z osobna. Fixture jest autouse i podstawia funkcję, która głośno
# wybucha. Test, który faktycznie potrzebuje modelu, nadpisuje ją własnym
# zamiennikiem (monkeypatch z testu działa po tym).
#
# Powód: przy Etapie 7 jedno żądanie do /chat zaczęło wołać model dwa
# razy. Weryfikacja wyciekła do prawdziwego API i przez chwilę cały
# zestaw testów płacił za siebie rachunek.


def _zabron_api():
    """Zastępuje fabrykę klienta OpenAI i przerywa test.

    Raises:
        AssertionError: Zawsze — wywołanie oznacza, że test sięgnął
            po prawdziwe API zamiast po zamiennik.
    """
    raise AssertionError(
        "Test próbował wywołać prawdziwe API OpenAI. Podmień get_client "
        "w module, który go woła (llm, verifier albo evaluation.judge)."
    )


@pytest.fixture(autouse=True)
def bez_prawdziwego_api(monkeypatch):
    """Odcina wszystkie moduły wołające model od prawdziwego API."""
    from app.evaluation import judge
    from app.generation import llm, verifier

    monkeypatch.setattr(llm, "get_client", _zabron_api)
    monkeypatch.setattr(verifier, "get_client", _zabron_api)
    monkeypatch.setattr(judge, "get_client", _zabron_api)

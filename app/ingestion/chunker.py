"""Dzielenie tekstu na fragmenty gotowe do zaindeksowania.

Dlaczego w ogóle dzielimy tekst? Model embeddingowy zamienia fragment
w jeden wektor. Im dłuższy fragment, tym bardziej wektor jest średnią
wszystkiego, co w nim jest, i tym słabiej odpowiada na konkretne pytanie.
Zbyt krótki fragment traci z kolei kontekst. SPEC ustala kompromis:
około 800 znaków z zakładką 100 znaków.

Po co zakładka (overlap)? Granica fragmentu wypada w przypadkowym
miejscu. Zdanie z odpowiedzią może zostać przecięte na pół i wtedy żaden
fragment nie zawiera jej w całości. Powtórzenie ostatnich 100 znaków na
początku następnego fragmentu zmniejsza to ryzyko.

Każdy fragment zapamiętuje swoje położenie w tekście źródłowym
(start_char, end_char). Ta informacja jest potrzebna na Etapie 6, żeby
kliknięcie przypisu podświetliło właściwy akapit dokumentu.
"""

from dataclasses import dataclass

from app.config import get_settings
from app.ingestion.pdf_loader import PdfPage
from app.ingestion.web_loader import WebPage

# Separatory, przy których wolimy przecinać tekst — od najlepszego.
# Cięcie na granicy akapitu lub zdania daje fragment, który da się
# przeczytać; cięcie w środku wyrazu psuje i czytelność, i embedding.
SEPARATORY = ("\n\n", ". ", ".\n", "! ", "? ", "; ", "\n", " ")


@dataclass(frozen=True)
class Chunk:
    """Fragment tekstu gotowy do policzenia embeddingu.

    Zachodzi niezmiennik: ``text == tekst_zrodlowy[start_char:end_char]``.
    Dzięki temu po stronie frontendu wystarczy numer strony i para
    przesunięć, żeby wskazać dokładnie ten sam fragment w dokumencie.

    Attributes:
        text: Treść fragmentu.
        index: Kolejność fragmentu w dokumencie, liczona od 0.
        start_char: Przesunięcie początku fragmentu w tekście źródłowym.
        end_char: Przesunięcie końca fragmentu (wyłącznie).
        page_number: Numer strony PDF, z której pochodzi fragment, albo
            None dla stron internetowych, które nie mają stronicowania.
    """

    text: str
    index: int
    start_char: int
    end_char: int
    page_number: int | None = None


def _przytnij_biale_znaki(tekst: str, start: int, koniec: int) -> tuple[int, int]:
    """Zawęża przedział tak, by nie zaczynał się ani nie kończył odstępem.

    Przesuwamy granice zamiast wywoływać strip() na wyciętym napisie,
    bo strip() zgubiłby informację o tym, ile znaków odrzucono — a wtedy
    przesunięcia przestałyby wskazywać właściwe miejsce w dokumencie.

    Args:
        tekst: Tekst źródłowy.
        start: Początek przedziału.
        koniec: Koniec przedziału (wyłącznie).

    Returns:
        Para (start, koniec) po przycięciu odstępów z obu stron.
    """
    while start < koniec and tekst[start].isspace():
        start += 1
    while koniec > start and tekst[koniec - 1].isspace():
        koniec -= 1
    return start, koniec


def _znajdz_granice_ciecia(tekst: str, dolna: int, gorna: int) -> int:
    """Wybiera miejsce cięcia w zadanym oknie, najlepiej na granicy zdania.

    Szukamy od końca okna, żeby fragment był jak najbliżej docelowego
    rozmiaru. Pierwszy separator z listy SEPARATORY, który znajdziemy,
    wyznacza cięcie; gdy nie ma żadnego (np. bardzo długi ciąg znaków bez
    spacji), przecinamy twardo na górnej granicy okna.

    Args:
        tekst: Tekst źródłowy.
        dolna: Najmniejsze dopuszczalne miejsce cięcia.
        gorna: Największe dopuszczalne miejsce cięcia (wyłącznie).

    Returns:
        Przesunięcie, na którym należy zakończyć fragment.
    """
    okno = tekst[dolna:gorna]

    for separator in SEPARATORY:
        pozycja = okno.rfind(separator)
        if pozycja != -1:
            # Cięcie wypada za separatorem, żeby kropka czy znak nowej
            # linii zostały przy zdaniu, do którego należą.
            return dolna + pozycja + len(separator)

    return gorna


def _cofnij_do_granicy_wyrazu(tekst: str, pozycja: int, dolny_limit: int) -> int:
    """Przesuwa pozycję w lewo, aż wypadnie na początku wyrazu.

    Zakładka cofa się o ustaloną liczbę znaków, więc bez tej korekty
    kolejny fragment zaczynałby się w środku wyrazu — na przykład od
    „iuszom jednostki dominujacej". Taki fragment jest nieczytelny
    w cytowaniu i gorzej opisuje go embedding.

    Cofnięcie powiększa zakładkę o kilka znaków, co jest nieszkodliwe:
    zakładka jest z definicji nadmiarem.

    Args:
        tekst: Tekst źródłowy.
        pozycja: Pozycja wyliczona z zakładki.
        dolny_limit: Pozycja, poniżej której nie wolno zejść — pilnuje,
            żeby podział zawsze posuwał się do przodu.

    Returns:
        Pozycja na granicy wyrazu albo pozycja wejściowa, gdy granicy
        nie ma w dopuszczalnym zakresie.
    """
    granica = pozycja

    while granica > dolny_limit and not tekst[granica - 1].isspace():
        granica -= 1

    # Gdy doszliśmy do limitu, to znaczy, że w całym zakresie nie było
    # odstępu (np. bardzo długa liczba albo adres) — zostawiamy pozycję
    # wyjściową, bo sztuczne cofnięcie nic by nie poprawiło.
    if granica <= dolny_limit:
        return pozycja

    return granica


def split_text(
    text: str,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
    page_number: int | None = None,
    start_index: int = 0,
) -> list[Chunk]:
    """Dzieli tekst na fragmenty o zadanym rozmiarze z zakładką.

    Rozmiar jest celem, nie twardym limitem: faktyczne cięcie wypada na
    najbliższej granicy zdania lub wyrazu w oknie od połowy do pełnego
    rozmiaru. Dlatego fragmenty mają „około" 800 znaków, zgodnie ze SPEC.

    Args:
        text: Tekst do podzielenia.
        chunk_size: Docelowa długość fragmentu w znakach; None oznacza
            wartość z konfiguracji (CHUNK_SIZE).
        chunk_overlap: Liczba znaków powtarzanych między kolejnymi
            fragmentami; None oznacza wartość z konfiguracji
            (CHUNK_OVERLAP).
        page_number: Numer strony zapisywany w każdym fragmencie.
        start_index: Numer, od którego zaczyna się numerowanie fragmentów
            — pozwala numerować ciągle w obrębie całego dokumentu.

    Returns:
        Lista fragmentów w kolejności występowania. Pusty tekst daje
        pustą listę.

    Raises:
        ValueError: Gdy chunk_size nie jest dodatni albo gdy zakładka
            jest ujemna lub nie mniejsza niż połowa rozmiaru fragmentu.
    """
    ustawienia = get_settings()
    rozmiar = chunk_size if chunk_size is not None else ustawienia.chunk_size
    zakladka = (
        chunk_overlap if chunk_overlap is not None else ustawienia.chunk_overlap
    )

    if rozmiar <= 0:
        raise ValueError(f"Rozmiar fragmentu musi być dodatni, podano: {rozmiar}")
    if zakladka < 0:
        raise ValueError(f"Zakładka nie może być ujemna, podano: {zakladka}")
    if zakladka >= rozmiar / 2:
        # Przy zakładce równej połowie rozmiaru lub większej kolejny
        # fragment zaczynałby się przed poprzednim cięciem i podział
        # mógłby się nie zakończyć.
        raise ValueError(
            f"Zakładka ({zakladka}) musi być mniejsza niż połowa rozmiaru "
            f"fragmentu ({rozmiar})."
        )

    if not text or not text.strip():
        return []

    fragmenty: list[Chunk] = []
    start = 0
    numer = start_index
    dlugosc = len(text)

    while start < dlugosc:
        # Pomijamy odstępy na początku, żeby fragment zaczynał się treścią.
        while start < dlugosc and text[start].isspace():
            start += 1
        if start >= dlugosc:
            break

        if start + rozmiar >= dlugosc:
            # Ostatni fragment — bierzemy resztę tekstu bez szukania granicy.
            koniec = dlugosc
        else:
            dolna_granica = start + max(1, rozmiar // 2)
            koniec = _znajdz_granice_ciecia(text, dolna_granica, start + rozmiar)

        przyciety_start, przyciety_koniec = _przytnij_biale_znaki(
            text, start, koniec
        )

        if przyciety_koniec > przyciety_start:
            fragmenty.append(
                Chunk(
                    text=text[przyciety_start:przyciety_koniec],
                    index=numer,
                    start_char=przyciety_start,
                    end_char=przyciety_koniec,
                    page_number=page_number,
                )
            )
            numer += 1

        if koniec >= dlugosc:
            break

        # Cofamy się o zakładkę, ale zawsze posuwamy się do przodu —
        # inaczej pętla mogłaby się zapętlić na krótkim fragmencie.
        nastepny_start = max(koniec - zakladka, start + 1)
        start = _cofnij_do_granicy_wyrazu(text, nastepny_start, start + 1)

    return fragmenty


def chunk_pdf_pages(
    pages: list[PdfPage],
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[Chunk]:
    """Dzieli strony PDF na fragmenty, zachowując numery stron.

    Każdą stronę dzielimy osobno, więc żaden fragment nie przekracza
    granicy strony. To świadoma decyzja: fragment złożony z końca jednej
    strony i początku drugiej nie dałby się jednoznacznie zacytować.
    Przesunięcia znakowe liczone są względem tekstu danej strony.

    Args:
        pages: Strony zwrócone przez pdf_loader.
        chunk_size: Docelowa długość fragmentu; None bierze z konfiguracji.
        chunk_overlap: Zakładka; None bierze z konfiguracji.

    Returns:
        Lista fragmentów ze wszystkich stron, numerowana ciągle.
    """
    fragmenty: list[Chunk] = []

    for strona in pages:
        fragmenty.extend(
            split_text(
                strona.text,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                page_number=strona.page_number,
                start_index=len(fragmenty),
            )
        )

    return fragmenty


def chunk_web_page(
    page: WebPage,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[Chunk]:
    """Dzieli treść strony internetowej na fragmenty.

    Strona www nie ma stronicowania, więc page_number pozostaje None,
    a cytowanie opiera się na adresie URL i tytule (SPEC sekcja 4).

    Args:
        page: Strona zwrócona przez web_loader.
        chunk_size: Docelowa długość fragmentu; None bierze z konfiguracji.
        chunk_overlap: Zakładka; None bierze z konfiguracji.

    Returns:
        Lista fragmentów treści strony.
    """
    return split_text(
        page.text,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        page_number=None,
    )

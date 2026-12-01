"""Pobieranie i oczyszczanie treści stron internetowych.

Pobranie (httpx) i wyciągnięcie treści (trafilatura) są rozdzielone na
dwie funkcje celowo. Dzięki temu ekstrakcję można testować na zapisanym
HTML, bez sięgania do sieci — testy są wtedy powtarzalne i nie zależą od
tego, czy cudzy serwer akurat odpowiada.
"""

from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
import trafilatura

# Limit rozmiaru pobieranej strony. Chroni przed przypadkowym wciągnięciem
# wielkiego pliku pod adresem, który wygląda jak artykuł.
MAX_ROZMIAR_BAJTY = 5 * 1024 * 1024

# Czas oczekiwania na odpowiedź serwera w sekundach.
DOMYSLNY_TIMEOUT = 15.0

# Najkrótsza treść, którą uznajemy za artykuł.
#
# Bez tego progu strona złożona z samego menu przechodzi: trafilatura
# zwraca wtedy tekst w rodzaju "Start" i takie źródło wylądowałoby
# w bazie wektorowej, zajmując miejsce i nie odpowiadając na nic.
# Próg jest świadomym kompromisem — bardzo krótka, ale sensowna strona
# też zostanie odrzucona. Lepiej powiedzieć to użytkownikowi wprost,
# niż udawać, że źródło zostało dodane.
MIN_DLUGOSC_TRESCI = 200


@dataclass(frozen=True)
class WebPage:
    """Oczyszczona treść strony internetowej.

    Attributes:
        url: Adres, z którego pobrano treść.
        title: Tytuł artykułu; pusty, jeśli strona go nie podaje.
        text: Tekst artykułu bez menu, stopki i reklam.
    """

    url: str
    title: str
    text: str


def _sprawdz_url(url: str) -> None:
    """Sprawdza, czy adres nadaje się do pobrania.

    Przyjmujemy tylko http i https. Inne schematy (file:, ftp:, data:)
    odrzucamy, bo pozwoliłyby czytać pliki lokalne przez endpoint API.

    Args:
        url: Adres do sprawdzenia.

    Raises:
        ValueError: Gdy adres jest pusty, niepoprawny albo ma inny schemat.
    """
    if not url or not url.strip():
        raise ValueError("Adres URL jest pusty.")

    rozbity = urlparse(url.strip())

    if rozbity.scheme not in ("http", "https"):
        raise ValueError(
            f"Obsługiwane są tylko adresy http i https, podano: "
            f"{rozbity.scheme or 'brak schematu'}"
        )

    if not rozbity.netloc:
        raise ValueError(f"Adres URL nie zawiera nazwy serwera: {url}")


def fetch_html(url: str, timeout: float = DOMYSLNY_TIMEOUT) -> str:
    """Pobiera surowy HTML strony.

    Args:
        url: Adres strony (http lub https).
        timeout: Maksymalny czas oczekiwania na odpowiedź w sekundach.

    Returns:
        Treść odpowiedzi jako tekst.

    Raises:
        ValueError: Gdy adres jest niepoprawny, serwer zwrócił błąd,
            odpowiedź nie jest dokumentem HTML albo jest zbyt duża.
    """
    _sprawdz_url(url)

    try:
        odpowiedz = httpx.get(
            url,
            timeout=timeout,
            follow_redirects=True,
            # Część serwisów odmawia odpowiedzi klientom bez nagłówka
            # User-Agent. Podajemy nazwę ogólną, bez danych autora.
            headers={"User-Agent": "rag-chatbot/0.1 (+httpx)"},
        )
        odpowiedz.raise_for_status()
    except httpx.HTTPStatusError as blad:
        raise ValueError(
            f"Serwer odpowiedział kodem {blad.response.status_code} "
            f"dla adresu {url}"
        ) from blad
    except httpx.HTTPError as blad:
        raise ValueError(f"Nie udało się pobrać strony {url}: {blad}") from blad

    typ_tresci = odpowiedz.headers.get("content-type", "")
    if typ_tresci and "html" not in typ_tresci.lower():
        raise ValueError(
            f"Adres {url} nie zwraca dokumentu HTML (content-type: "
            f"{typ_tresci}). Dodawanie plików PDF z sieci nie jest "
            f"obsługiwane — wgraj plik przez /sources/pdf."
        )

    if len(odpowiedz.content) > MAX_ROZMIAR_BAJTY:
        raise ValueError(
            f"Strona {url} jest zbyt duża "
            f"({len(odpowiedz.content) // 1024} kB, limit "
            f"{MAX_ROZMIAR_BAJTY // 1024} kB)."
        )

    return odpowiedz.text


def extract_article(html: str, url: str) -> WebPage:
    """Wyciąga z HTML samą treść artykułu wraz z tytułem.

    trafilatura odrzuca menu, stopkę, reklamy i komentarze, zostawiając
    tekst główny. To istotne dla jakości wyszukiwania: nawigacja
    serwisu powtórzona w każdym fragmencie rozmywałaby embeddingi.

    Args:
        html: Surowa treść dokumentu HTML.
        url: Adres strony — trafilatura używa go do rozwiązywania
            odnośników względnych; trafia też do metadanych źródła.

    Returns:
        Obiekt WebPage z tytułem i oczyszczonym tekstem.

    Raises:
        ValueError: Gdy w dokumencie nie udało się znaleźć treści albo
            gdy treści jest mniej niż MIN_DLUGOSC_TRESCI znaków.
    """
    if not html or not html.strip():
        raise ValueError(f"Pusty dokument HTML dla adresu {url}")

    dokument = trafilatura.bare_extraction(
        html,
        url=url,
        favor_precision=True,  # wolimy pominąć fragment niż wciągnąć menu
        include_comments=False,
        include_tables=True,  # w raportach spółek tabele to istotna treść
        # Bez with_metadata trafilatura zwraca sam tekst, a pole title
        # pozostaje puste — a tytuł jest częścią metadanych cytowania.
        with_metadata=True,
    )

    if dokument is None or not getattr(dokument, "text", None):
        raise ValueError(
            f"Nie udało się wyciągnąć treści ze strony {url}. "
            f"Strona może być generowana JavaScriptem albo nie zawierać "
            f"artykułu."
        )

    tekst = dokument.text.strip()

    if len(tekst) < MIN_DLUGOSC_TRESCI:
        raise ValueError(
            f"Strona {url} zawiera za mało treści do zindeksowania "
            f"({len(tekst)} znaków, wymagane minimum {MIN_DLUGOSC_TRESCI}). "
            f"Prawdopodobnie nie jest artykułem albo jej treść powstaje "
            f"dopiero w przeglądarce."
        )

    tytul = (getattr(dokument, "title", None) or "").strip()

    return WebPage(url=url, title=tytul, text=tekst)


def load_url(url: str, timeout: float = DOMYSLNY_TIMEOUT) -> WebPage:
    """Pobiera stronę i zwraca jej oczyszczoną treść.

    Złożenie fetch_html i extract_article — funkcja, której używa
    endpoint /sources/url.

    Args:
        url: Adres strony (http lub https).
        timeout: Maksymalny czas oczekiwania na odpowiedź w sekundach.

    Returns:
        Obiekt WebPage z tytułem i tekstem artykułu.

    Raises:
        ValueError: Gdy strony nie udało się pobrać albo oczyścić.
    """
    html = fetch_html(url, timeout=timeout)
    return extract_article(html, url)

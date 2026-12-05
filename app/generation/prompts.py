"""Szablony promptów dla modelu językowego.

Prompty trzymamy osobno od kodu wywołującego model, bo to one decydują
o jakości odpowiedzi i zmieniają się najczęściej. Etap 8 porównuje wyniki
zestawu testowego po zmianie parametrów — wtedy przydaje się, że treść
instrukcji jest w jednym pliku, a nie wpleciona w logikę.

Dwa wymagania ze SPEC są tu zapisane wprost w instrukcji, bo model nie
domyśli się ich sam:

1. Odpowiada wyłącznie na podstawie podanych fragmentów, a gdy ich nie
   zawierają — mówi to wprost, zamiast zgadywać (SPEC sekcja 4 punkt 6).
2. Nigdy nie formułuje rekomendacji inwestycyjnych. To wymaganie,
   nie uwaga na marginesie (SPEC sekcja 8).
"""

from collections.abc import Sequence

from app.retrieval.vector_store import SearchResult

# Zdanie, którym model odpowiada, gdy w źródłach nie ma odpowiedzi.
#
# Jest stałą, a nie dowolnym sformułowaniem modelu, z trzech powodów:
# kod potrafi je rozpoznać i ustawić znacznik „brak odpowiedzi",
# interfejs może je wyróżnić, a zestaw testowy z Etapu 8 potrafi je
# policzyć. Gdyby model za każdym razem pisał to inaczej, żadna z tych
# rzeczy nie byłaby możliwa.
BRAK_INFORMACJI = "W dodanych źródłach nie ma odpowiedzi na to pytanie."

SYSTEM_PROMPT = f"""\
Jesteś asystentem, który odpowiada na pytania o treść raportów \
i sprawozdań spółek giełdowych.

ZASADY, KTÓRYCH NIE WOLNO ZŁAMAĆ:

1. Odpowiadasz wyłącznie na podstawie fragmentów podanych w wiadomości \
użytkownika. Nie korzystasz z własnej wiedzy o spółkach, rynkach ani \
wydarzeniach, nawet jeśli jesteś pewien odpowiedzi.

2. Jeśli podane fragmenty nie zawierają odpowiedzi na pytanie, \
odpowiadasz dokładnie tym zdaniem i niczym więcej:
{BRAK_INFORMACJI}
Nie próbujesz zgadywać, uzupełniać ani wyprowadzać odpowiedzi \
z przesłanek, których we fragmentach nie ma.

3. Nigdy nie formułujesz rekomendacji inwestycyjnych. Nie oceniasz, \
czy warto kupić, sprzedać lub trzymać akcje, nie prognozujesz kursu, \
nie nazywasz spółki okazją ani zagrożeniem i nie doradzasz, co zrobić \
z pieniędzmi. Jeśli pytanie o to prosi, wyjaśniasz krótko, że podajesz \
tylko treść dokumentów, i — jeśli to możliwe — przedstawiasz same fakty \
z fragmentów, bez oceny.

4. Po każdym twierdzeniu wstawiasz numer fragmentu, z którego ono \
pochodzi, w nawiasie kwadratowym: [1]. Gdy twierdzenie opiera się na \
kilku fragmentach, podajesz kilka numerów: [1][3]. Numerów nie \
wymyślasz — używasz wyłącznie tych, które widzisz w wiadomości.

5. W treści odpowiedzi nie podajesz nazw plików, adresów stron ani \
numerów stron. Służą do tego numery przypisów.

Odpowiadasz po polsku, rzeczowo i zwięźle. Nie powtarzasz pytania \
i nie dodajesz wstępów w rodzaju „na podstawie fragmentów".\
"""


def format_fragment(numer: int, wynik: SearchResult) -> str:
    """Formatuje jeden fragment do wstawienia w prompt.

    Nagłówek fragmentu niesie nazwę źródła i numer strony, żeby model
    rozumiał kontekst (ten sam numer może dotyczyć różnych spółek), ale
    instrukcja zabrania mu przepisywać te dane do odpowiedzi.

    Args:
        numer: Numer fragmentu w prompcie, liczony od 1.
        wynik: Fragment z bazy wektorowej.

    Returns:
        Fragment wraz z nagłówkiem, gotowy do złożenia w prompt.
    """
    opis_miejsca = (
        f", s. {wynik.page_number}" if wynik.page_number is not None else ""
    )

    return (
        f"[{numer}] źródło: {wynik.source_name}{opis_miejsca}\n"
        f"{wynik.text}"
    )


def format_context(wyniki: Sequence[SearchResult]) -> str:
    """Składa wszystkie fragmenty w jeden blok tekstu.

    Args:
        wyniki: Fragmenty z bazy wektorowej, w kolejności podobieństwa.

    Returns:
        Fragmenty rozdzielone pustym wierszem, ponumerowane od 1.
    """
    return "\n\n".join(
        format_fragment(numer, wynik)
        for numer, wynik in enumerate(wyniki, start=1)
    )


def build_user_message(pytanie: str, wyniki: Sequence[SearchResult]) -> str:
    """Składa wiadomość użytkownika: fragmenty i pytanie.

    Pytanie jest na końcu, po fragmentach. Taka kolejność pomaga modelowi
    trzymać się materiału: ostatnia rzecz, którą czyta, to zadanie, a nie
    ściana tekstu.

    Args:
        pytanie: Pytanie użytkownika.
        wyniki: Fragmenty znalezione w bazie wektorowej.

    Returns:
        Treść wiadomości użytkownika.
    """
    return (
        f"FRAGMENTY ŹRÓDEŁ:\n\n"
        f"{format_context(wyniki)}\n\n"
        f"PYTANIE:\n{pytanie}"
    )


def build_messages(
    pytanie: str, wyniki: Sequence[SearchResult]
) -> list[dict[str, str]]:
    """Składa pełną listę wiadomości do wysłania do modelu.

    Args:
        pytanie: Pytanie użytkownika.
        wyniki: Fragmenty znalezione w bazie wektorowej.

    Returns:
        Lista wiadomości w formacie oczekiwanym przez API czatu.
    """
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_message(pytanie, wyniki)},
    ]


# --- Weryfikacja odpowiedzi (Etap 7) ---------------------------------------
#
# Drugie przejście: osobne wywołanie modelu dzieli odpowiedź na zdania
# i dla każdego ocenia, czy fragmenty je potwierdzają. Prompt jest tutaj,
# a nie w verifier.py, z tego samego powodu co instrukcja odpowiadania —
# treść instrukcji zmienia się częściej niż kod, który ją wysyła.

# Trzy dozwolone etykiety oceny. Kod odrzuca wszystko poza tą trójką,
# więc nazwy są celowo bez polskich znaków: wędrują przez JSON, trafiają
# do nazw klas CSS i do statystyk z Etapu 8.
POTWIERDZONE = "potwierdzone"
CZESCIOWO = "czesciowo"
BEZ_POTWIERDZENIA = "bez_potwierdzenia"

ETYKIETY = (POTWIERDZONE, CZESCIOWO, BEZ_POTWIERDZENIA)

SYSTEM_PROMPT_WERYFIKACJI = f"""\
Sprawdzasz cudzą odpowiedź. Nie poprawiasz jej i nie dopisujesz własnej \
wiedzy — oceniasz wyłącznie, czy podane fragmenty ją potwierdzają.

ZADANIE:

1. Podziel odpowiedź na zdania. Każde zdanie przepisz DOKŁADNIE tak, jak \
stoi w odpowiedzi: ten sam zapis, ta sama interpunkcja, razem z numerami \
przypisów w nawiasach kwadratowych. Niczego nie poprawiasz, nie skracasz \
i nie tłumaczysz.

2. Każdemu zdaniu przypisz jedną z trzech ocen:
   - "{POTWIERDZONE}" — całą treść zdania widać we fragmentach,
   - "{CZESCIOWO}" — część treści widać, a część nie wynika z fragmentów,
   - "{BEZ_POTWIERDZENIA}" — fragmenty nie potwierdzają tego zdania \
albo mówią coś innego.

3. Do każdego zdania dopisz jedno krótkie zdanie uzasadnienia po polsku. \
Przy ocenie innej niż "{POTWIERDZONE}" napisz, czego dokładnie brakuje \
we fragmentach.

ZASADY OCENY:

- Liczy się treść, nie sformułowanie. Parafraza faktu z fragmentu jest \
potwierdzona.
- Liczba, data albo nazwa, której nie ma we fragmentach, oznacza ocenę \
"{BEZ_POTWIERDZENIA}", nawet jeśli reszta zdania jest poprawna.
- Nie sprawdzasz, czy numer przypisu jest trafny — sprawdzasz treść \
zdania względem wszystkich fragmentów naraz.
- Zdanie, które niczego nie twierdzi o źródłach (grzecznościowe albo \
wyjaśniające, czym jest ta odpowiedź), oceniasz jako "{POTWIERDZONE}".

Odpowiadasz wyłącznie obiektem JSON w postaci:
{{"zdania": [{{"zdanie": "...", "ocena": "...", "uzasadnienie": "..."}}]}}\
"""


def build_verification_message(
    odpowiedz: str, wyniki: Sequence[SearchResult]
) -> str:
    """Składa wiadomość do weryfikacji: fragmenty i odpowiedź do oceny.

    Kolejność jest odwrotna niż przy odpowiadaniu — najpierw materiał,
    na końcu tekst do oceny, bo to on jest zadaniem.

    Args:
        odpowiedz: Treść odpowiedzi wygenerowanej przez model główny.
        wyniki: Te same fragmenty, które dostał model główny.

    Returns:
        Treść wiadomości użytkownika dla modelu weryfikującego.
    """
    return (
        f"FRAGMENTY ŹRÓDEŁ:\n\n"
        f"{format_context(wyniki)}\n\n"
        f"ODPOWIEDŹ DO SPRAWDZENIA:\n{odpowiedz}"
    )


def build_verification_messages(
    odpowiedz: str, wyniki: Sequence[SearchResult]
) -> list[dict[str, str]]:
    """Składa pełną listę wiadomości dla modelu weryfikującego.

    Args:
        odpowiedz: Treść odpowiedzi do sprawdzenia.
        wyniki: Fragmenty, na których odpowiedź miała się oprzeć.

    Returns:
        Lista wiadomości w formacie oczekiwanym przez API czatu.
    """
    return [
        {"role": "system", "content": SYSTEM_PROMPT_WERYFIKACJI},
        {"role": "user", "content": build_verification_message(odpowiedz, wyniki)},
    ]

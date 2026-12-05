"""Buduje korpus dokumentów dla zestawu testowego (SPEC sekcja 6, Etap 8).

Narzędzie jednorazowe: tworzy pliki PDF w `evaluation/dokumenty/`, które
są wersjonowane razem z `zestaw.json`. Dzięki temu przebieg zestawu da
się powtórzyć na czystym klonie repozytorium — bez niego pytania
testowe odnosiłyby się do dokumentów, których nikt poza autorem nie ma.

Uruchomienie:

    python evaluation/zbuduj_dokumenty.py

Zapisywarka PDF jest tu własna, mimo że podobna stoi w `tests/conftest.py`.
Oba miejsca mają być samowystarczalne: testy nie zależą od katalogu
ewaluacji, a to narzędzie nie zależy od zestawu testów.

Teksty raportów są po polsku, ale bez znaków diakrytycznych. Powód jest
techniczny: standardowe kodowanie WinAnsi w PDF nie zawiera liter takich
jak „ł", a wprowadzanie własnego kroju z pełnym polskim zestawem byłoby
w tym narzędziu grubą przesadą. Dokumenty są wymyślone — spółki Alfa,
Beta i Gamma nie istnieją.
"""

from pathlib import Path

KATALOG = Path(__file__).parent / "dokumenty"


def _escape(tekst: str) -> str:
    """Zabezpiecza znaki o specjalnym znaczeniu w napisach PDF."""
    return tekst.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def _strumien(wiersze: list[str]) -> bytes:
    """Buduje strumień treści jednej strony."""
    czesci = ["BT", "/F1 11 Tf", "14 TL", "56 760 Td"]
    for wiersz in wiersze:
        czesci.append(f"({_escape(wiersz)}) Tj" if wiersz else "()" " Tj")
        czesci.append("T*")
    czesci.append("ET")
    return "\n".join(czesci).encode("latin-1", "replace")


def zbuduj_pdf(strony: list[list[str]]) -> bytes:
    """Składa plik PDF z pełną tablicą xref.

    Args:
        strony: Lista stron; każda strona to lista wierszy tekstu.

    Returns:
        Zawartość pliku PDF.
    """
    obiekty: list[bytes] = []
    liczba_stron = len(strony)
    id_stron = [4 + 2 * numer for numer in range(liczba_stron)]

    obiekty.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    potomkowie = " ".join(f"{numer} 0 R" for numer in id_stron)
    obiekty.append(
        f"<< /Type /Pages /Kids [{potomkowie}] /Count {liczba_stron} >>".encode()
    )
    obiekty.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>"
    )

    for numer, wiersze in enumerate(strony):
        id_strony = id_stron[numer]
        obiekty.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> "
            f"/Contents {id_strony + 1} 0 R >>".encode()
        )
        tresc = _strumien(wiersze)
        obiekty.append(
            f"<< /Length {len(tresc)} >>\nstream\n".encode()
            + tresc
            + b"\nendstream"
        )

    plik = bytearray(b"%PDF-1.4\n")
    przesuniecia: list[int] = []
    for numer, obiekt in enumerate(obiekty, start=1):
        przesuniecia.append(len(plik))
        plik += f"{numer} 0 obj\n".encode() + obiekt + b"\nendobj\n"

    start_xref = len(plik)
    plik += f"xref\n0 {len(obiekty) + 1}\n".encode()
    plik += b"0000000000 65535 f \n"
    for przesuniecie in przesuniecia:
        plik += f"{przesuniecie:010d} 00000 n \n".encode()
    plik += (
        f"trailer\n<< /Size {len(obiekty) + 1} /Root 1 0 R >>\n"
        f"startxref\n{start_xref}\n%%EOF\n"
    ).encode()

    return bytes(plik)


ALFA = [
    [
        "ALFA LOGISTYKA SA - SPRAWOZDANIE ZARZADU ZA ROK 2025",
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
    ],
    [
        "ALFA LOGISTYKA SA - SYTUACJA PLYNNOSCIOWA I ZADLUZENIE",
        "",
        "Na dzien 31 grudnia 2025 roku grupa dysponowala srodkami pienieznymi",
        "w wysokosci 318,2 mln zl oraz niewykorzystanymi liniami kredytowymi",
        "na kwote 250 mln zl. Dlug netto wyniosl 402,7 mln zl, a wskaznik dlugu",
        "netto do wyniku EBITDA osiagnal poziom 1,9 wobec 2,4 rok wczesniej.",
        "",
        "Przeplywy pieniezne z dzialalnosci operacyjnej wyniosly 198,3 mln zl.",
        "Naklady inwestycyjne zamknely sie kwota 86,1 mln zl i dotyczyly przede",
        "wszystkim rozbudowy platformy sprzedazy internetowej oraz modernizacji",
        "centrum logistycznego w Strykowie.",
        "",
        "CZYNNIKI RYZYKA",
        "",
        "Zarzad identyfikuje trzy glowne czynniki ryzyka na rok 2026. Pierwszym",
        "jest wrazliwosc na zmiany kursu euro, w ktorym rozliczane jest",
        "62 procent zakupow towarow. Drugim jest rosnaca konkurencja platform",
        "zagranicznych w segmencie cyfrowym. Trzecim jest ryzyko przedluzenia",
        "procedur administracyjnych dla planowanej inwestycji w nowe centrum",
        "logistyczne w regionie poludniowym.",
    ],
    [
        "ALFA LOGISTYKA SA - ZATRUDNIENIE I LAD KORPORACYJNY",
        "",
        "Na koniec 2025 roku grupa zatrudniala 4 180 osob w przeliczeniu na pelne",
        "etaty, wobec 3 940 osob rok wczesniej. Rotacja pracownikow wyniosla",
        "14,2 procent i byla nizsza niz 17,8 procent w roku poprzednim.",
        "Srednie wynagrodzenie miesieczne brutto w grupie wzroslo o 8,3 procent.",
        "",
        "Zarzad liczyl na koniec roku czterech czlonkow. Prezesem zarzadu jest",
        "Katarzyna Nowosad, powolana na stanowisko w marcu 2023 roku.",
        "Rada nadzorcza liczy szesciu czlonkow, z czego czterech spelnia",
        "kryteria niezaleznosci.",
        "",
        "Kapital zakladowy dzieli sie na 29 270 000 akcji zwyklych na okaziciela.",
        "Najwiekszym akcjonariuszem jest fundusz Polaris Capital z udzialem",
        "23,4 procent w kapitale zakladowym. Akcje w wolnym obrocie stanowia",
        "54,1 procent kapitalu.",
    ],
]

BETA = [
    [
        "BETA ENERGIA SA - RAPORT ROCZNY 2025, PODSUMOWANIE",
        "",
        "Przychody grupy wyniosly 3 950,0 mln zl i byly o 7,2 procent nizsze",
        "niz rok wczesniej, glownie wskutek spadku hurtowych cen energii.",
        "Wolumen sprzedazy energii elektrycznej wyniosl 18,4 TWh.",
        "",
        "EBITDA grupy osiagnela 742,5 mln zl wobec 689,1 mln zl rok wczesniej.",
        "Mimo nizszych przychodow wynik poprawil sie dzieki wyzszym marzom",
        "w segmencie dystrybucji oraz nizszym kosztom uprawnien do emisji.",
        "Strata netto wyniosla 48,6 mln zl i byla skutkiem odpisu aktualizujacego",
        "wartosc bloku weglowego w Elektrowni Polnoc w kwocie 310 mln zl.",
        "",
        "Zarzad nie bedzie rekomendowal wyplaty dywidendy za rok 2025.",
    ],
    [
        "BETA ENERGIA SA - INWESTYCJE I TRANSFORMACJA",
        "",
        "Naklady inwestycyjne grupy wyniosly 1 120 mln zl, z czego 68 procent",
        "przypadlo na odnawialne zrodla energii. W 2025 roku oddano do uzytku",
        "farme wiatrowa Przylesie o mocy 84 MW oraz dwie farmy fotowoltaiczne",
        "o lacznej mocy 61 MW.",
        "",
        "Moc zainstalowana ze zrodel odnawialnych osiagnela 1 240 MW i stanowi",
        "31 procent calkowitej mocy zainstalowanej grupy. Strategia zaklada",
        "osiagniecie 55 procent do konca 2030 roku.",
        "",
        "Emisyjnosc wytwarzania spadla do 612 kg CO2 na MWh, wobec 688 kg rok",
        "wczesniej. Grupa zakupila uprawnienia do emisji na kwote 486 mln zl.",
    ],
    [
        "BETA ENERGIA SA - RYZYKA REGULACYJNE",
        "",
        "Dzialalnosc grupy podlega taryfikacji przez Prezesa Urzedu Regulacji",
        "Energetyki. Taryfa dystrybucyjna na rok 2026 zostala zatwierdzona",
        "w grudniu 2025 roku i zaklada sredni wzrost oplat o 4,8 procent.",
        "",
        "Grupa jest strona dwunastu postepowan sadowych o lacznej wartosci",
        "przedmiotu sporu 214 mln zl. Najwiekszym z nich jest spor z wykonawca",
        "bloku gazowego dotyczacy kar umownych w kwocie 96 mln zl.",
        "",
        "Zarzad ocenia, ze planowana nowelizacja ustawy o rynku mocy moze obnizyc",
        "przychody z tego tytulu o okolo 120 mln zl rocznie od 2027 roku.",
    ],
]

GAMMA = [
    [
        "GAMMA BANK SA - SPRAWOZDANIE ZARZADU ZA ROK 2025",
        "",
        "Wynik z tytulu odsetek wyniosl 2 418 mln zl i byl o 11,4 procent wyzszy",
        "niz rok wczesniej. Wynik z tytulu prowizji i oplat osiagnal 684 mln zl.",
        "Zysk netto banku wyniosl 1 046 mln zl wobec 812 mln zl rok wczesniej.",
        "",
        "Wskaznik zwrotu z kapitalu ROE wyniosl 14,8 procent, a wskaznik kosztow",
        "do dochodow 41,3 procent. Marza odsetkowa netto wyniosla 3,62 procent.",
        "",
        "Laczny wspolczynnik kapitalowy TCR osiagnal 18,2 procent przy wymogu",
        "regulacyjnym 13,6 procent. Wspolczynnik kapitalu podstawowego Tier 1",
        "wyniosl 16,1 procent.",
    ],
    [
        "GAMMA BANK SA - JAKOSC PORTFELA KREDYTOWEGO",
        "",
        "Wartosc portfela kredytowego brutto wyniosla 68,4 mld zl i wzrosla",
        "o 5,9 procent. Kredyty hipoteczne stanowily 54 procent portfela,",
        "kredyty konsumpcyjne 19 procent, a kredyty dla przedsiebiorstw",
        "27 procent.",
        "",
        "Udzial kredytow z utrata wartosci, czyli wskaznik NPL, wyniosl",
        "4,1 procent wobec 4,6 procent rok wczesniej. Koszt ryzyka wyniosl",
        "62 punkty bazowe.",
        "",
        "Rezerwa na ryzyko prawne zwiazane z kredytami walutowymi zostala",
        "zwiekszona o 420 mln zl i na koniec roku wynosila 2 180 mln zl,",
        "co pokrywa 96 procent wartosci czynnego portfela tych kredytow.",
    ],
    [
        "GAMMA BANK SA - KLIENCI I KANALY CYFROWE",
        "",
        "Liczba klientow detalicznych wyniosla 3,24 mln i wzrosla o 142 tysiace.",
        "Z aplikacji mobilnej korzystalo aktywnie 2,11 mln klientow, co oznacza",
        "wzrost o 18,6 procent. Udzial sprzedazy kredytow konsumpcyjnych",
        "w kanalach zdalnych osiagnal 73 procent.",
        "",
        "Bank zamknal w ciagu roku 46 oddzialow i na koniec grudnia prowadzil",
        "328 placowek. Zatrudnienie spadlo o 410 etatow do poziomu 9 620 osob.",
        "",
        "Liczba przelewow natychmiastowych wzrosla o 24 procent, a transakcji",
        "kartami platniczymi o 11 procent.",
    ],
]

DOKUMENTY = {
    "alfa_logistyka_2025.pdf": ALFA,
    "beta_energia_2025.pdf": BETA,
    "gamma_bank_2025.pdf": GAMMA,
}


def main() -> None:
    """Zapisuje wszystkie dokumenty korpusu na dysk."""
    KATALOG.mkdir(parents=True, exist_ok=True)
    for nazwa, strony in DOKUMENTY.items():
        sciezka = KATALOG / nazwa
        sciezka.write_bytes(zbuduj_pdf(strony))
        print(f"{sciezka.name}: {len(strony)} stron, {sciezka.stat().st_size} B")


if __name__ == "__main__":
    main()

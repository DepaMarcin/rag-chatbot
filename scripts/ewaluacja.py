"""Uruchamia zestaw testowy i zapisuje przebieg (SPEC sekcja 6, Etap 8).

Przykłady:

    python scripts/ewaluacja.py
    python scripts/ewaluacja.py --top-k 1
    python scripts/ewaluacja.py --chunk-size 400 --chunk-overlap 50
    python scripts/ewaluacja.py --bez-zapisu

Bez argumentów przebieg idzie przy parametrach z pliku .env. Każdy
argument nadpisuje jeden parametr tylko na czas tego przebiegu — plik
.env zostaje nietknięty, a wartość, przy której policzono wynik, trafia
do zapisu razem z miarami.

Uwaga na koszt: każde pytanie to trzy wywołania modelu (odpowiedź,
weryfikacja zdań, ocena poprawności) plus embedding pytania.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import storage  # noqa: E402
from app.evaluation.runner import Parametry, Przebieg, uruchom_zestaw  # noqa: E402
from dataclasses import asdict  # noqa: E402


def zbuduj_parser() -> argparse.ArgumentParser:
    """Składa parser argumentów wiersza poleceń."""
    parser = argparse.ArgumentParser(
        description="Przepuszcza zestaw testowy przez aplikację i liczy miary.",
    )
    parser.add_argument("--top-k", type=int, help="liczba pobieranych fragmentów")
    parser.add_argument("--chunk-size", type=int, help="długość fragmentu w znakach")
    parser.add_argument("--chunk-overlap", type=int, help="zakładka między fragmentami")
    parser.add_argument("--chat-model", help="model piszący odpowiedzi")
    parser.add_argument("--verify-model", help="model weryfikujący i oceniający")
    parser.add_argument(
        "--bez-zapisu",
        action="store_true",
        help="policz przebieg, ale nie dopisuj go do historii",
    )
    return parser


def pokaz_postep(numer: int, ile: int, wynik) -> None:
    """Wypisuje jeden wiersz na pytanie, zaraz po jego policzeniu."""
    if wynik.error:
        znacznik = "BŁĄD"
    elif wynik.correct:
        znacznik = "ok  "
    else:
        znacznik = "ZŁE "
    trafienie = "trafiony" if wynik.retrieval_hit else "pudło  "
    print(
        f"  [{numer:2d}/{ile}] {znacznik} {trafienie}  {wynik.id}",
        flush=True,
    )
    if wynik.error:
        print(f"           {wynik.error}", flush=True)


def pokaz_podsumowanie(przebieg: Przebieg) -> None:
    """Wypisuje trzy miary i parametry przebiegu."""
    parametry = przebieg.parameters
    print()
    print("PARAMETRY PRZEBIEGU")
    print(f"  fragment:    {parametry['chunk_size']} znaków")
    print(f"  zakładka:    {parametry['chunk_overlap']} znaków")
    print(f"  top_k:       {parametry['top_k']}")
    print(f"  embeddingi:  {parametry['embedding_model']}")
    print(f"  odpowiedzi:  {parametry['chat_model']}")
    print(f"  weryfikacja: {parametry['verify_model']}")
    print()
    print("WYNIKI")
    print(f"  odpowiedzi poprawne:        {przebieg.accuracy:6.1%}")
    print(f"  zdania potwierdzone:        {przebieg.supported_share:6.1%}")
    print(f"  trafiony fragment:          {przebieg.retrieval_hit:6.1%}")
    print(
        f"  (pytań: {przebieg.questions}, ocenionych zdań: {przebieg.sentences}, "
        f"błędów: {przebieg.errors})"
    )


def main(argv: list[str] | None = None) -> int:
    """Uruchamia przebieg i zapisuje go do historii.

    Args:
        argv: Argumenty wiersza poleceń; None bierze sys.argv.

    Returns:
        Kod wyjścia: 0 przy powodzeniu, 1 gdy przebiegu nie da się
        policzyć (brak zestawu, brak korpusu, brak klucza API).
    """
    opcje = zbuduj_parser().parse_args(argv)

    try:
        parametry = Parametry.z_konfiguracji(
            top_k=opcje.top_k,
            chunk_size=opcje.chunk_size,
            chunk_overlap=opcje.chunk_overlap,
            chat_model=opcje.chat_model,
            verify_model=opcje.verify_model,
        )
        print("Indeksuję korpus i uruchamiam zestaw...", flush=True)
        przebieg = uruchom_zestaw(parametry, postep=pokaz_postep)
    except ValueError as blad:
        print(f"Nie udało się policzyć przebiegu: {blad}", file=sys.stderr)
        return 1

    pokaz_podsumowanie(przebieg)

    if opcje.bez_zapisu:
        print("\nPrzebieg nie został zapisany (--bez-zapisu).")
        return 0

    plik = storage.zapisz_przebieg(asdict(przebieg))
    print(f"\nPrzebieg dopisany do {plik}")
    print("Wyniki widać też w aplikacji pod adresem /jakosc")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

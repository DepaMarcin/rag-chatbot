# Pomysły na rozszerzenia

Miejsce na pomysły spoza zakresu wersji 1 (SPEC sekcja 7). Nic z tej
listy nie jest zobowiązaniem — to notatnik, żeby pomysły nie wpełzały
do kodu w trakcie realizacji etapów.

## Zgłoszone w SPEC jako poza zakresem

- Logowanie użytkowników
- Wiele osobnych baz wiedzy
- Historia rozmów
- Wdrożenie na serwer

## Zebrane w trakcie pracy

### Etap 1

- **Pole `environment` w ustawieniach** (`dev` / `prod`), żeby móc
  wyłączyć `/docs` w wersji produkcyjnej. Teraz dokumentacja jest
  zawsze dostępna, co dla projektu edukacyjnego jest zaletą.
- **Wersja aplikacji z jednego miejsca.** `app.version` jest wpisana
  w `main.py`; przy większym projekcie lepiej czytać ją z metadanych
  paczki, żeby nie rozjeżdżała się z tagiem w Git.
- **Endpoint `/health` z głębszą kontrolą** — po Etapie 3 mógłby
  sprawdzać, czy ChromaDB odpowiada i czy klucze API są ustawione.
  Dziś potwierdza tylko, że proces żyje i konfiguracja się wczytała.

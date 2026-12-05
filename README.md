# Czatbot RAG — pytania o treść raportów spółek

Aplikacja odpowiada na pytania wyłącznie na podstawie dokumentów, które
sam jej dasz: PDF-ów i stron internetowych. Każde twierdzenie
w odpowiedzi ma przypis prowadzący do konkretnego miejsca w źródle,
a drugi model sprawdza po kolei, czy zdania odpowiedzi faktycznie mają
w tych źródłach pokrycie. Gdy odpowiedzi w dokumentach nie ma, aplikacja
mówi to wprost zamiast zgadywać.

Projekt jest edukacyjny: powstał etapami według `SPEC.md`, a `PROGRESS.md`
mówi, co jest zrobione. Nie formułuje rekomendacji inwestycyjnych —
podaje treść dokumentów i nic ponadto.

## Jak to działa

```
PDF / URL → tekst → fragmenty (~800 znaków) → embeddingi → ChromaDB
pytanie  → embedding → 5 najbliższych fragmentów → model → odpowiedź
         → drugi model ocenia każde zdanie → przypisy + podkreślenia
```

Szczegóły, decyzje i ich koszty opisuje [ARCHITECTURE.md](ARCHITECTURE.md).

## Czego potrzebujesz

- Python 3.14 (projekt powstał na 3.14.4)
- klucz API OpenAI — płatny, aplikacja woła model przy każdym pytaniu

## Uruchomienie

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

copy .env.example .env          # Linux/macOS: cp .env.example .env
# wpisz OPENAI_API_KEY w .env

uvicorn app.main:app --reload
```

Aplikacja stoi pod `http://127.0.0.1:8000`:

| Adres | Co tam jest |
| --- | --- |
| `/` | czytnik: pytanie, odpowiedź z przypisami, dokument obok |
| `/zrodla` | dodawanie PDF-ów i adresów stron, lista źródeł |
| `/jakosc` | wyniki przebiegów zestawu testowego |
| `/docs` | dokumentacja API (Swagger) |

Zacznij od `/zrodla` — bez źródeł aplikacja nie ma na czym się oprzeć
i powie, że nie zna odpowiedzi.

## Konfiguracja

Wszystko siedzi w `.env`; `.env.example` jest wzorem do skopiowania.
Lista zmiennych jest zamknięta (SPEC sekcja 11) — innych nie ma.

| Zmienna | Domyślnie | Znaczenie |
| --- | --- | --- |
| `OPENAI_API_KEY` | — | klucz do API; bez niego działa tylko dodawanie źródeł |
| `OPENAI_EMBEDDING_MODEL` | `text-embedding-3-small` | model liczący embeddingi |
| `OPENAI_CHAT_MODEL` | `gpt-6.2-sol` | model piszący odpowiedzi |
| `OPENAI_VERIFY_MODEL` | `gpt-6-luna` | model weryfikujący zdania i oceniający przebiegi |
| `CHUNK_SIZE` | `800` | długość fragmentu w znakach |
| `CHUNK_OVERLAP` | `100` | zakładka między sąsiednimi fragmentami |
| `TOP_K` | `5` | ile fragmentów trafia do modelu przy jednym pytaniu |
| `CHROMA_PATH` | `chroma_db` | katalog bazy wektorowej i plików z historią |

Zmiana `CHUNK_SIZE` albo `CHUNK_OVERLAP` dotyczy źródeł dodanych po
zmianie — fragmenty już zapisane w bazie zostają takie, jakie są.
Zmiana `OPENAI_EMBEDDING_MODEL` unieważnia całą bazę: wektory z dwóch
różnych modeli nie są porównywalne, więc wtedy skasuj katalog
`chroma_db` i dodaj źródła od nowa.

## Testy

```bash
python -m pytest
```

324 testy, kilkanaście sekund, zero wywołań prawdziwego API —
`tests/conftest.py` podmienia model i embeddingi, a autouse fixture
przerywa test, który mimo to spróbuje sięgnąć do OpenAI.

## Pomiar jakości

Aplikacja ma własny zestaw testowy: 22 pytania o znanych odpowiedziach,
zadawane trzem fikcyjnym raportom rocznym z `evaluation/dokumenty/`.
Skrypt przepuszcza je przez tę samą drogę, którą idzie pytanie
z przeglądarki, i liczy trzy miary.

```bash
python scripts/ewaluacja.py                  # parametry z .env
python scripts/ewaluacja.py --top-k 1        # jeden parametr inaczej
python scripts/ewaluacja.py --chunk-size 400 --chunk-overlap 50
python scripts/ewaluacja.py --bez-zapisu     # policz, ale nie zapisuj
```

Każdy przebieg dopisuje się do historii razem z parametrami, przy
których powstał, i widać go pod `/jakosc`. Przykład różnicy między
przebiegami:

| Przebieg | Poprawne | Zdania potwierdzone | Trafiony fragment |
| --- | --- | --- | --- |
| `top_k` 5 (domyślnie) | 100,0% | 92,3% | 100,0% |
| `--top-k 1` | 81,8% | 84,2% | 90,0% |

**Uwaga na koszt:** jedno pytanie to trzy wywołania modelu (odpowiedź,
weryfikacja zdań, ocena poprawności), czyli 66 wywołań na przebieg.

Korpus jest indeksowany od nowa w osobnym katalogu i kasowany po
przebiegu, więc źródła dodane w aplikacji zostają nietknięte. Gdybyś
zmienił treść raportów, zbuduj PDF-y ponownie:

```bash
python evaluation/zbuduj_dokumenty.py
```

## Struktura

```
app/
  main.py            endpointy i widoki HTML
  config.py          ustawienia z .env
  ingestion/         PDF i strony www → tekst → fragmenty
  retrieval/         embeddingi i baza wektorowa
  generation/        prompty, odpowiedzi, weryfikacja zdań
  evaluation/        zestaw testowy, ocena poprawności, przebiegi
  static/            trzy ekrany: czytnik, źródła, jakość
evaluation/          zestaw.json, generator i PDF-y korpusu
scripts/ewaluacja.py uruchomienie zestawu z wiersza poleceń
tests/               testy (pytest)
```

Frontend to czysty HTML, CSS i JavaScript — bez frameworka i bez kroku
budowania. Pliki z `app/static/` serwuje FastAPI.

## Czego aplikacja nie robi

Nie ma logowania, wielu osobnych baz wiedzy, historii rozmów ani
wdrożenia na serwer — to świadomie poza zakresem wersji 1
(SPEC sekcja 7). Pomysły na później zbiera [IDEAS.md](IDEAS.md).

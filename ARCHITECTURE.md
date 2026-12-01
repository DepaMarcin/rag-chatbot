# Architektura

Opis przepływu danych od wgrania źródła do odpowiedzi. Dokument rośnie
wraz z etapami realizacji — sekcje oznaczone jako *planowane* opisują
docelowy kształt, ale nie są jeszcze zaimplementowane.

## Przepływ docelowy

```
źródło (PDF / URL)
   │
   ├─ 1. wczytanie       app/ingestion/pdf_loader.py, web_loader.py
   │                     PDF → tekst stron; URL → oczyszczona treść
   │
   ├─ 2. dzielenie       app/ingestion/chunker.py
   │                     fragmenty ~800 znaków, zakładka 100
   │
   ├─ 3. embeddingi      app/retrieval/embeddings.py
   │                     fragment → wektor liczb
   │
   └─ 4. zapis           app/retrieval/vector_store.py
                         ChromaDB na dysku + metadane
                         (nazwa pliku i strona albo URL i tytuł,
                          przesunięcie znakowe fragmentu)

pytanie użytkownika
   │
   ├─ 5. embedding pytania        app/retrieval/embeddings.py
   ├─ 6. wyszukiwanie top 5       app/retrieval/vector_store.py
   ├─ 7. złożenie promptu         app/generation/prompts.py
   ├─ 8. wywołanie modelu         app/generation/llm.py
   ├─ 9. weryfikacja zdań         drugie przejście modelu (Etap 7)
   └─ 10. odpowiedź + przypisy    POST /chat → frontend
```

## Stan obecny (Etap 1 ukończony)

Istnieje szkielet aplikacji: FastAPI z jednym endpointem kontrolnym
i warstwą konfiguracji. Nie ma jeszcze wczytywania źródeł, embeddingów
ani modelu językowego.

### Moduły

| Plik | Odpowiedzialność |
| --- | --- |
| `app/main.py` | Obiekt aplikacji FastAPI i endpoint `GET /health` |
| `app/config.py` | Ustawienia z `.env` przez pydantic-settings, cache przez `get_settings()` |
| `app/ingestion/` | Pusty pakiet — wczytywanie i dzielenie tekstu (Etap 2) |
| `app/retrieval/` | Pusty pakiet — embeddingi i ChromaDB (Etap 3) |
| `app/generation/` | Pusty pakiet — prompty i model językowy (Etap 4) |
| `app/static/` | Pusty katalog — frontend HTML/JS (Etap 5) |

### Konfiguracja

`app/config.py` definiuje klasę `Settings`. Każde pole ma wartość
domyślną, więc aplikacja wstaje bez pliku `.env` — to świadoma decyzja
Etapu 1, bo klucze API dochodzą dopiero przed Etapem 3. Kolejność
pierwszeństwa wartości: zmienna środowiskowa → wpis w `.env` → wartość
domyślna w kodzie.

`get_settings()` jest opakowane w `lru_cache`, więc plik `.env`
czytamy raz na proces, a cała aplikacja widzi tę samą konfigurację.

### Przepływ żądania `GET /health`

```
klient → uvicorn → FastAPI → health() → get_settings() → Settings
                                     ← {"status": "ok", ...}
```

Endpoint celowo odczytuje ustawienia, mimo że ich nie potrzebuje do
odpowiedzi. Dzięki temu błędna wartość w `.env` (np. `CHUNK_SIZE=abc`)
ujawnia się przy pierwszym wywołaniu `/health`, a nie dopiero podczas
indeksowania dokumentu.

## Decyzje projektowe

- **Zależności rosną etapami.** `requirements.txt` zawiera tylko to, co
  jest faktycznie używane. Dzięki temu `pip install -r requirements.txt`
  zawsze działa i nie ciągnie bibliotek, których kod jeszcze nie woła.
- **Python 3.14.** Spełnia wymóg SPEC (3.11+). Ryzyko do sprawdzenia na
  Etapie 3: ChromaDB i jej zależności mogą nie mieć gotowych paczek dla
  3.14 — wtedy trzeba będzie zejść do 3.12.

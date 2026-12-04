# Postęp

- [x] Etap 1: Szkielet
- [x] Etap 2: Wczytywanie i dzielenie tekstu
- [x] Etap 3: Embeddingi i baza wektorowa
- [x] Etap 4: Odpowiedzi z LLM
- [x] Etap 5: Frontend
- [ ] Etap 6: Przypisy i panel diagnostyczny
- [ ] Etap 7: Weryfikacja odpowiedzi
- [ ] Etap 8: Panel jakości i ewaluacja

## Dziennik

- Etap 1: powstał szkielet aplikacji FastAPI — `app/main.py` (endpoint `GET /health`), `app/config.py` (ustawienia z `.env` przez pydantic-settings), `requirements.txt`, `.env.example`, `.gitignore`, puste pakiety `app/ingestion`, `app/retrieval`, `app/generation`, `app/static`, testy `tests/test_health.py` i `tests/test_config.py` (10 przechodzi) oraz `ARCHITECTURE.md` i `IDEAS.md`.
- Etap 2: powstały moduły wczytywania i dzielenia tekstu — `app/ingestion/pdf_loader.py` (tekst ze stron PDF z numeracją od 1), `app/ingestion/web_loader.py` (pobranie httpx rozdzielone od oczyszczania trafilaturą, z odrzucaniem adresów innych niż http/https i stron bez treści), `app/ingestion/chunker.py` (fragmenty ok. 800 znaków z zakładką 100, cięte na granicy zdania i wyrazu, z przesunięciami znakowymi na potrzeby Etapu 6) oraz `tests/conftest.py` z PDF-em składanym programowo; 61 nowych testów w `tests/test_pdf_loader.py`, `tests/test_web_loader.py` i `tests/test_chunker.py` (razem 71 przechodzi).
- Etap 3: powstała warstwa wyszukiwania — `app/retrieval/embeddings.py` (API OpenAI, grupowanie w żądania do 8192 tokenów liczonych tiktokenem, kolejność wyników pilnowana polem index), `app/retrieval/vector_store.py` (ChromaDB na dysku, miara kosinusowa, metadane cytowania, dodawanie i usuwanie źródeł, wyszukiwanie top-k) oraz endpointy `POST /sources/pdf`, `POST /sources/url`, `GET /sources` i `DELETE /sources/{id}` w `app/main.py`; 72 nowe testy w `tests/test_embeddings.py`, `tests/test_vector_store.py` i `tests/test_sources_api.py` (razem 143 przechodzą), ze sztucznym modelem embeddingów w `tests/conftest.py`, żeby testy nie wołały API.
- Etap 4: powstało odpowiadanie na pytania — `app/generation/prompts.py` (instrukcja systemowa z zakazem rekomendacji inwestycyjnych i stałym zdaniem o braku informacji), `app/generation/llm.py` (wywołanie modelu, odczyt numerów przypisów z odrzucaniem numerów poza zakresem, pominięcie API przy pustej liście fragmentów), `app/openai_client.py` (wspólna fabryka klienta wyciągnięta z embeddings.py) oraz endpoint `POST /chat` w `app/main.py`; 52 nowe testy w `tests/test_prompts.py`, `tests/test_llm.py` i `tests/test_chat_api.py` (razem 195 przechodzą).
- Etap 5: powstał interfejs w przeglądarce bez frameworka i bez kroku budowania — `app/static/index.html` i `app/static/czytnik.js` (czytnik: pytanie, odpowiedź z przypisami zamienianymi na indeksy górne, lista przypisów, wybór dokumentu i nawigacja po stronach), `app/static/zrodla.html` i `app/static/zrodla.js` (dodawanie PDF przeciągnięciem lub z dysku, dodawanie adresu strony, lista źródeł i usuwanie po potwierdzeniu), `app/static/styl.css` (wariant „Atrament" ze SPEC sekcja 9, z jednym opisanym odstępstwem na rzecz kontrastu 4,5:1) oraz w `app/main.py` montowanie `/static`, widoki `GET /` i `GET /zrodla` i endpoint `GET /sources/{id}/document`, który odtwarza tekst strony z przesunięć zapisanych przy fragmentach; 17 nowych testów w `tests/test_czytnik.py` (razem 212 przechodzą), a wygląd i cały przepływ sprawdzono w przeglądarce, łącznie z układem przy szerokości 880 px.

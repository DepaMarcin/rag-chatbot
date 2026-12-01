# Postęp

- [x] Etap 1: Szkielet
- [x] Etap 2: Wczytywanie i dzielenie tekstu
- [ ] Etap 3: Embeddingi i baza wektorowa
- [ ] Etap 4: Odpowiedzi z LLM
- [ ] Etap 5: Frontend
- [ ] Etap 6: Przypisy i panel diagnostyczny
- [ ] Etap 7: Weryfikacja odpowiedzi
- [ ] Etap 8: Panel jakości i ewaluacja

## Dziennik

- Etap 1: powstał szkielet aplikacji FastAPI — `app/main.py` (endpoint `GET /health`), `app/config.py` (ustawienia z `.env` przez pydantic-settings), `requirements.txt`, `.env.example`, `.gitignore`, puste pakiety `app/ingestion`, `app/retrieval`, `app/generation`, `app/static`, testy `tests/test_health.py` i `tests/test_config.py` (10 przechodzi) oraz `ARCHITECTURE.md` i `IDEAS.md`.
- Etap 2: powstały moduły wczytywania i dzielenia tekstu — `app/ingestion/pdf_loader.py` (tekst ze stron PDF z numeracją od 1), `app/ingestion/web_loader.py` (pobranie httpx rozdzielone od oczyszczania trafilaturą, z odrzucaniem adresów innych niż http/https i stron bez treści), `app/ingestion/chunker.py` (fragmenty ok. 800 znaków z zakładką 100, cięte na granicy zdania i wyrazu, z przesunięciami znakowymi na potrzeby Etapu 6) oraz `tests/conftest.py` z PDF-em składanym programowo; 61 nowych testów w `tests/test_pdf_loader.py`, `tests/test_web_loader.py` i `tests/test_chunker.py` (razem 71 przechodzi).

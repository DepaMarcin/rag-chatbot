# Postęp

- [x] Etap 1: Szkielet
- [ ] Etap 2: Wczytywanie i dzielenie tekstu
- [ ] Etap 3: Embeddingi i baza wektorowa
- [ ] Etap 4: Odpowiedzi z LLM
- [ ] Etap 5: Frontend
- [ ] Etap 6: Przypisy i panel diagnostyczny
- [ ] Etap 7: Weryfikacja odpowiedzi
- [ ] Etap 8: Panel jakości i ewaluacja

## Dziennik

- Etap 1: powstał szkielet aplikacji FastAPI — `app/main.py` (endpoint `GET /health`), `app/config.py` (ustawienia z `.env` przez pydantic-settings), `requirements.txt`, `.env.example`, `.gitignore`, puste pakiety `app/ingestion`, `app/retrieval`, `app/generation`, `app/static`, testy `tests/test_health.py` i `tests/test_config.py` (10 przechodzi) oraz `ARCHITECTURE.md` i `IDEAS.md`.

# Specyfikacja projektu: Czatbot RAG (FastAPI)

## 1. Cel projektu

Aplikacja, która odpowiada na pytania użytkownika na podstawie dostarczonych źródeł: wgranych plików PDF oraz stron internetowych. Każda odpowiedź podaje źródła, z których pochodzi. Projekt edukacyjny: kod ma być prosty, czytelny i dobrze skomentowany, bo autor uczy się na nim inżynierii AI.

## 2. Zasady pracy dla Claude Code

- Buduj projekt etapami opisanymi w sekcji 6. Nie przechodź do kolejnego etapu, dopóki bieżący nie spełnia kryteriów ukończenia.
- Po każdym etapie: krótko podsumuj, co powstało, wypisz zmienione pliki i zrób commit w Git z opisowym komunikatem.
- Pisz małe funkcje z jedną odpowiedzialnością, z type hintami i docstringami po polsku.
- Nie dodawaj funkcji spoza specyfikacji. Pomysły na rozszerzenia zapisuj w pliku IDEAS.md.
- Do każdego modułu dodaj podstawowe testy (pytest).
- Prowadź plik ARCHITECTURE.md opisujący przepływ danych od wgrania źródła do odpowiedzi.

## 3. Stos technologiczny

- Backend: Python 3.11+, FastAPI, Uvicorn
- Wczytywanie PDF: pypdf
- Wczytywanie stron: httpx + trafilatura (ekstrakcja treści)
- Embeddingi: OpenAI text-embedding-3-small, limit 8192 tokenów na żądanie
- Baza wektorowa: ChromaDB (lokalnie, zapis na dysku)
- LLM: gpt-6.2-sol do generowania odpowiedzi, gpt-6-luna do weryfikacji zdań z etapu 7 i przebiegów zestawu testowego z etapu 8; nazwy modeli i klucz w pliku .env
- Frontend: strona HTML + JavaScript serwowana przez FastAPI (bez frameworka)
- Konfiguracja: pydantic-settings, plik .env (nie commitować)

## 4. Funkcje aplikacji

1. Wgrywanie PDF: użytkownik wgrywa plik, aplikacja wyciąga tekst, dzieli go na fragmenty (chunki), tworzy embeddingi i zapisuje w bazie wektorowej z metadanymi (nazwa pliku, numer strony).
2. Dodawanie strony www: użytkownik podaje URL, aplikacja pobiera i oczyszcza treść, dalej jak wyżej (metadane: URL, tytuł).
3. Lista źródeł: podgląd wszystkich dodanych źródeł z możliwością usunięcia.
4. Zadawanie pytań: aplikacja zamienia pytanie na embedding, wyszukuje najbardziej podobne fragmenty (top 5), przekazuje je do LLM z instrukcją, by odpowiadał wyłącznie na ich podstawie.
5. Cytowanie źródeł: pod odpowiedzią lista użytych źródeł (plik i strona albo URL).
6. Brak wiedzy: jeśli źródła nie zawierają odpowiedzi, bot mówi to wprost zamiast zgadywać.
7. Weryfikacja odpowiedzi: drugie przejście sprawdza każde zdanie odpowiedzi względem pobranych fragmentów i oznacza te, których źródła nie potwierdzają.
8. Panel jakości: zestaw pytań testowych z oczekiwanymi odpowiedziami, wynik liczbowy całego zestawu i porównanie wyników po zmianie parametrów wyszukiwania.

## 5. Struktura projektu

```
rag-chatbot/
  app/
    main.py          # aplikacja FastAPI i endpointy
    config.py        # ustawienia z .env
    ingestion/
      pdf_loader.py  # wczytywanie PDF
      web_loader.py  # pobieranie stron
      chunker.py     # dzielenie tekstu na fragmenty
    retrieval/
      embeddings.py  # tworzenie embeddingów
      vector_store.py# obsługa ChromaDB
    generation/
      llm.py         # wywołanie modelu
      prompts.py     # szablony promptów
    static/          # frontend HTML/JS
  tests/
  SPEC.md
  PROGRESS.md
  ARCHITECTURE.md
  IDEAS.md
  .env.example
  requirements.txt
```

Endpointy API:

- POST /sources/pdf: wgranie pliku PDF
- POST /sources/url: dodanie strony po URL
- GET /sources: lista źródeł
- DELETE /sources/{id}: usunięcie źródła
- POST /chat: pytanie, zwraca odpowiedź i listę źródeł

## 6. Etapy realizacji

### Etap 1: Szkielet

Projekt, środowisko wirtualne, requirements.txt, config.py, endpoint GET /health. Kryterium: aplikacja startuje, /health zwraca status ok, dokumentacja pod /docs działa.

### Etap 2: Wczytywanie i dzielenie tekstu

pdf_loader, web_loader, chunker (fragmenty ok. 800 znaków z zakładką 100). Kryterium: testy pokazują poprawne fragmenty z przykładowego PDF i z artykułu ze strony internetowej.

### Etap 3: Embeddingi i baza wektorowa

embeddings.py, vector_store.py, endpointy /sources. Kryterium: po dodaniu źródła można wyszukać podobne fragmenty dla testowego zapytania.

### Etap 4: Odpowiedzi z LLM

llm.py, prompts.py, endpoint /chat z cytowaniem źródeł i obsługą braku wiedzy. Kryterium: pytanie o treść z dodanego źródła daje poprawną odpowiedź ze źródłem; pytanie spoza źródeł daje komunikat o braku informacji.

### Etap 5: Frontend

Czytnik dwukolumnowy opisany w sekcji 9: lewa kolumna z pytaniem, odpowiedzią i przypisami, prawa ze stroną dokumentu na ciemnym tle. Osobny ekran zarządzania źródłami z listą dokumentów i miejscem na wgranie pliku.

Kryterium: cały przepływ działa z przeglądarki, układ nie psuje się przy szerokości 900 px.

### Etap 6: Przypisy i panel diagnostyczny

Przy indeksowaniu zapisywana jest pozycja fragmentu w dokumencie (numer strony i przesunięcie znakowe), dzięki czemu odpowiedź może wskazać konkretny akapit. Odpowiedź dostaje numerowane przypisy; kliknięcie przypisu otwiera właściwą stronę i podświetla akapit. Pod odpowiedzią zwijany panel ze wszystkimi pobranymi fragmentami i ich wynikami podobieństwa.

Kryterium: kliknięcie przypisu przewija dokument do podświetlonego akapitu; panel pokazuje wyniki podobieństwa wszystkich pobranych fragmentów, także odrzuconych.

### Etap 7: Weryfikacja odpowiedzi

Po wygenerowaniu odpowiedzi osobne wywołanie modelu dzieli ją na zdania i dla każdego zdania ocenia, czy znajduje potwierdzenie w przekazanych fragmentach. Wynik to jedna z trzech etykiet: potwierdzone, częściowo potwierdzone, bez potwierdzenia. W interfejsie zdania bez potwierdzenia dostają wyróżnienie i krótkie wyjaśnienie po najechaniu. Ocena jest zapisywana razem z odpowiedzią, żeby można było liczyć jej statystyki.

Kryterium: odpowiedź zawierająca zdanie nieobecne w źródłach zostaje oznaczona; test z celowo podrzuconym nieprawdziwym zdaniem przechodzi.

### Etap 8: Panel jakości i ewaluacja

Zestaw co najmniej 15 pytań testowych z oczekiwanymi odpowiedziami, trzymany w pliku JSON w repozytorium. Skrypt przepuszcza cały zestaw przez aplikację i liczy trzy miary: udział odpowiedzi poprawnych, udział zdań potwierdzonych w źródłach (z etapu 7) i udział pytań, przy których właściwy fragment znalazł się w pobranych wynikach. Ekran w aplikacji pokazuje ostatni przebieg i poprzednie wyniki, razem z parametrami, przy których je uzyskano: wielkość fragmentu, zakładka, liczba pobieranych wyników, model embeddingów.

Kryterium: po zmianie parametru i ponownym uruchomieniu zestawu widoczna jest różnica wyników między przebiegami. Uzupełnione ARCHITECTURE.md i README.

## 7. Poza zakresem (wersja 1)

Logowanie użytkowników, wiele osobnych baz wiedzy, historia rozmów, wdrożenie na serwer. Pomysły zapisywać w IDEAS.md.

## 8. Do ustalenia

Tematyka bazy wiedzy ustalona: raporty i sprawozdania spółek giełdowych. Aplikacja odpowiada na pytania o treść dokumentów i nigdy nie formułuje rekomendacji inwestycyjnych — to wymaganie, nie uwaga na marginesie. Dostawcą modeli jest OpenAI — model językowy i model embeddingów działają na jednym kluczu API, a nazwy modeli siedzą w pliku .env.

## 9. Interfejs

Wygląd jest częścią wymagań, nie dowolnością implementacji. Makiety: https://claude.ai/artifact/A3qWvYNSmT9fkYsovuQAKW — wariant „Atrament".

### Układ ekranu czytnika

Okno od 1280 px, trzy strefy:

1. Górny pasek wysokości 52 px: nazwa otwartego dokumentu z rozwijaną listą, nawigacja stron w formacie „s. 48 / 112", po prawej link „Źródła (n)" i przycisk „Dodaj źródło".
2. Lewa kolumna szerokości 440 px: etykieta „Pytanie", pytanie, odpowiedź z numerowanymi przypisami w indeksie górnym, lista przypisów, zwijany panel „Wyszukiwanie", a na dole pole kolejnego pytania jako sama linia bez ramki.
3. Prawa część: strona dokumentu na ciemnym tle, maksymalna szerokość 720 px, cytowany akapit podświetlony z pionowym paskiem i etykietą „PRZYPIS n", numer strony pod stroną.

Poniżej 900 px szerokości okna kolumny układają się jedna pod drugą, dokument jako pierwszy.

### Kolory

| Rola | Hex |
| --- | --- |
| Tło interfejsu, pasek górny | #141A22 |
| Lewa kolumna | #1A212B |
| Tło pod stroną dokumentu | #0D1117 |
| Obramowania | #2B3542 |
| Linie włosowe | #232C37 |
| Tekst główny | #E7EBF0 |
| Tekst drugorzędny | #9BA6B4 |
| Tekst wyciszony | #7A8697 |
| Akcent i linki | #8FB5E6 |
| Przycisk główny | #2F6FB5 |
| Strona dokumentu | #F8F7F4 |
| Tekst dokumentu | #23282E |
| Podświetlenie cytatu | #FBEFC6, pasek #C9A227 |

### Typografia

Newsreader dla treści: strona dokumentu, pytanie, odpowiedź. Inter dla interfejsu: paski, etykiety, liczby. Etykiety sekcji wersalikami, 10 px, odstęp między znakami 1,4 px. Liczby z `font-variant-numeric: tabular-nums`.

### Zasady stylu

- Bez zaokrągleń większych niż 2 px i bez kart z cieniem w interfejsie; cień występuje tylko pod stroną dokumentu.
- Bez kolorowych plakietek i bez bąbli czatu — odpowiedzi są tekstem w kolumnie, nie dymkami.
- Granice rysowane liniami włosowymi, nie obramowaniami kart.
- Pola tekstowe jako sama linia dolna.
- Elementy klikalne minimum 44 px, kontrast tekstu minimum 4,5:1.
- Ikony jako kreskowe SVG, bez emoji.

Frontend w HTML i czystym JavaScripcie serwowanym przez FastAPI; bez frameworka i bez etapu budowania.

## 10. Praca w pętli

Postęp trzymany jest w osobnym pliku `PROGRESS.md` w katalogu projektu, a nie w tej specyfikacji. Specyfikacja opisuje wymagania i nie zmienia się w trakcie pracy; `PROGRESS.md` jest jedynym miejscem, w którym zapisywany jest stan. Pętla wysyła za każdym razem ten sam prompt, więc to odhaczenie w pliku decyduje, co zostanie zrobione w następnej iteracji.

### Prompt pętli

```text
/loop Weź pierwszy nieodhaczony etap z PROGRESS.md. Przeczytaj SPEC.md i zrealizuj ten etap w całości. Sprawdź kryterium ukończenia etapu; jeśli nie jest spełnione, popraw kod i sprawdź ponownie. Dopiero wtedy odhacz etap w PROGRESS.md, dopisz w sekcji Dziennik jedno zdanie o tym, co powstało i w jakich plikach, i zrób commit. Jeśli wszystkie etapy są odhaczone, napisz, że nie ma nic do zrobienia, i nie zmieniaj plików.
```

### Zasady

- Jedna iteracja to jeden etap; nie zaczynaj kolejnego w tej samej iteracji.
- Etap nieodhaczony dopóki jego kryterium nie jest spełnione. Jeśli etapu nie da się ukończyć, zapisz w Dzienniku, co blokuje, i zostaw pole puste.
- Każdy etap kończy się osobnym commitem, żeby zmiany dały się czytać pojedynczo przez `git show`.
- Przegląd kodu po każdym etapie należy do autora, nie do pętli: `git show HEAD` plus prośba o wyjaśnienie przepływu tego etapu.
- Klucze API i plik `.env` ustawia autor ręcznie przed etapem 3; pętla ich nie tworzy.

## 11. Konfiguracja

Wszystkie ustawienia pochodzą ze zmiennych środowiskowych z poniższej
tabeli. Lista jest kompletna: zmienna spoza niej nie istnieje w projekcie.

| Zmienna | Domyślnie | Rola |
| --- | --- | --- |
| OPENAI_API_KEY | brak, wymagana | klucz do API OpenAI, ustawiany ręcznie przez autora |
| OPENAI_EMBEDDING_MODEL | text-embedding-3-small | model liczący embeddingi |
| OPENAI_CHAT_MODEL | gpt-6.2-sol | model piszący odpowiedzi |
| OPENAI_VERIFY_MODEL | gpt-6-luna | model weryfikujący zdania (etap 7) i przebiegi zestawu testowego (etap 8) |
| CHUNK_SIZE | 800 | długość fragmentu w znakach |
| CHUNK_OVERLAP | 100 | zakładka między sąsiednimi fragmentami |
| TOP_K | 5 | liczba fragmentów pobieranych do odpowiedzi |
| CHROMA_PATH | chroma_db | katalog bazy wektorowej na dysku |

### Zasady

- config.py jest jedynym miejscem, które czyta środowisko. Reszta kodu
  bierze wartości z obiektu Settings i nigdy nie sięga do os.environ ani
  nie wpisuje wartości na sztywno.
- Klasa Settings ma extra="ignore", więc literówka w nazwie zmiennej nie
  wywoła błędu, tylko zostanie po cichu zignorowana. Dlatego każda
  zmienna musi istnieć jako pole tej klasy.
- Dodanie nowej zmiennej to zawsze trzy zmiany naraz: wiersz w tabeli,
  wpis w .env.example i pole w Settings.
- .env.example zawiera wszystkie zmienne z tabeli: wartości domyślne
  wpisane, klucz API pusty.
- .env nigdy nie trafia do repozytorium.

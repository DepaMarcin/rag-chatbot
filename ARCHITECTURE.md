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

## Stan obecny (Etapy 1-2 ukończone)

Dokument da się zamienić na fragmenty gotowe do zaindeksowania —
kroki 1 i 2 przepływu działają. Nie ma jeszcze embeddingów, bazy
wektorowej ani modelu językowego, więc fragmenty nigdzie nie trafiają;
powstają w pamięci i są sprawdzane testami.

### Moduły

| Plik | Odpowiedzialność |
| --- | --- |
| `app/main.py` | Obiekt aplikacji FastAPI i endpoint `GET /health` |
| `app/config.py` | Ustawienia z `.env` przez pydantic-settings, cache przez `get_settings()` |
| `app/ingestion/pdf_loader.py` | PDF → lista stron z tekstem, numeracja od 1 |
| `app/ingestion/web_loader.py` | URL → oczyszczona treść artykułu z tytułem |
| `app/ingestion/chunker.py` | Tekst → fragmenty ok. 800 znaków z zakładką 100 |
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

### Wczytywanie źródeł (Etap 2)

Trzy moduły, każdy z jedną odpowiedzialnością. Taki podział pozwala
testować je osobno i wymieniać pojedynczo — gdyby `trafilatura` okazała
się słaba na raportach spółek, zmiana dotknie tylko `web_loader`.

#### PDF

`pdf_loader.load_pdf_bytes` zwraca listę stron, bo numer strony jest
częścią cytowania. Wersja bajtowa jest podstawowa, bo plik wgrany przez
`POST /sources/pdf` dostajemy w pamięci; `load_pdf` ze ścieżką to
nakładka dla testów i plików z dysku.

Dwie rzeczy warte wiedzenia o ekstrakcji z PDF:

- **PDF nie przechowuje akapitów**, tylko pozycje znaków na stronie.
  Ekstrakcja daje osobny wiersz dla każdego wiersza druku, więc zdania
  są pocięte. `_normalize_whitespace` skleja kolejne niepuste wiersze
  w akapit, a pusty wiersz traktuje jako granicę akapitu. Uwaga: pypdf
  nie zawsze zwraca puste wiersze — wtedy cała strona jest jednym
  akapitem i chunker tnie po zdaniach.
- **Strony bez tekstu są pomijane**, a dokument złożony wyłącznie z nich
  odrzucany z komunikatem. Dotyczy to skanów i raportów, w których
  wykresy są obrazkami. Rozpoznawanie tekstu z obrazu (OCR) jest poza
  zakresem wersji 1.

#### Strony internetowe

Pobranie (`fetch_html`) i oczyszczanie (`extract_article`) są rozdzielone
celowo: ekstrakcję można wtedy testować na zapisanym HTML, bez sieci.
Testy są powtarzalne i nie psują się, gdy cudzy serwer nie odpowiada.

Zabezpieczenia w `fetch_html`:

| Kontrola | Powód |
| --- | --- |
| tylko `http` i `https` | bez tego `file:///C:/...` pozwalałby przez API czytać pliki z dysku serwera |
| wymagana nazwa serwera | odrzuca adresy w rodzaju `http://` |
| `content-type` musi zawierać `html` | adres zwracający PDF dostaje podpowiedź, by użyć `/sources/pdf` |
| limit 5 MB | chroni przed wciągnięciem wielkiego pliku |
| minimum 200 znaków treści | strona z samym menu daje tekst w rodzaju „Start"; bez progu takie źródło weszłoby do bazy i nie odpowiedziało na nic |

`trafilatura` działa z `favor_precision=True` (wolimy pominąć fragment,
niż wciągnąć menu) i `include_tables=True`, bo w raportach spółek liczby
bywają wyłącznie w tabelach. `with_metadata=True` jest konieczne, żeby
wypełnić tytuł — bez tego pole zostaje puste.

Nagłówek `User-Agent` podaje ogólną nazwę klienta, bez danych autora.
Część serwisów i tak odmawia odpowiedzi automatom (Wikipedia zwraca 403)
— wtedy użytkownik dostaje komunikat z kodem odpowiedzi.

#### Dzielenie na fragmenty

Rozmiar 800 znaków z zakładką 100 pochodzi ze SPEC. Dlaczego w ogóle
dzielimy: model embeddingowy zamienia fragment w jeden wektor, więc im
dłuższy fragment, tym bardziej wektor jest średnią wszystkiego, co w nim
jest. Zbyt krótki traci kontekst. Zakładka ratuje zdania przecięte
granicą fragmentu — bez niej zdanie z odpowiedzią mogłoby nie znaleźć
się w całości w żadnym fragmencie.

Rozmiar jest celem, nie twardym limitem. Cięcie wypada na najbliższej
granicy w oknie od połowy do pełnego rozmiaru, w kolejności: granica
akapitu, koniec zdania, średnik, złamanie wiersza, spacja. Dlatego
fragmenty mają „około" 800 znaków.

Początek kolejnego fragmentu cofamy do granicy wyrazu. Bez tego zakładka
odcinała surowe 100 znaków i fragment zaczynał się w środku wyrazu — na
przykład od „iuszom jednostki dominujacej". Taki fragment jest
nieczytelny w cytowaniu i gorzej opisuje go embedding.

Każdy fragment zapamiętuje `start_char` i `end_char` i spełnia
niezmiennik:

```
chunk.text == tekst_zrodlowy[chunk.start_char:chunk.end_char]
```

Na tym oprze się Etap 6: frontend dostanie numer strony i parę
przesunięć, i podświetli dokładnie ten akapit. Niezmiennik jest pilnowany
testami, dlatego odstępy przycinamy przesuwając granice, a nie wywołując
`strip()` — `strip()` zgubiłby informację o tym, ile znaków odrzucono.

Strony PDF dzielimy osobno, więc żaden fragment nie przekracza granicy
strony. Fragment zlepiony z końca jednej strony i początku drugiej nie
dałby się jednoznacznie zacytować numerem strony. Dla stron
internetowych `page_number` pozostaje `None`, a cytowanie opiera się na
adresie i tytule.

#### Materiał testowy

PDF do testów jest składany programowo w `tests/conftest.py`, razem
z tablicą xref i prawdziwymi przesunięciami bajtowymi. Dwa powody: widać
dokładnie, jaki tekst wchodzi do testu, i repozytorium zostaje bez plików
binarnych. Tekst jest w ASCII, bo standardowa czcionka Helvetica nie ma
glifów polskich znaków — obsługę polskich znaków sprawdzamy na materiale
HTML.

Testy nie sięgają do sieci: `httpx.get` jest podmieniany. Poprawność
wobec prawdziwego serwera sprawdzono osobno, ręcznie.

## Decyzje projektowe

- **Zależności rosną etapami.** `requirements.txt` zawiera tylko to, co
  jest faktycznie używane. Dzięki temu `pip install -r requirements.txt`
  zawsze działa i nie ciągnie bibliotek, których kod jeszcze nie woła.
- **Python 3.14.** Spełnia wymóg SPEC (3.11+). `pypdf` i `trafilatura`
  zainstalowały się bez problemu. Ryzyko do sprawdzenia na Etapie 3:
  ChromaDB i jej zależności binarne mogą nie mieć gotowych paczek dla
  3.14 — wtedy trzeba będzie zejść do 3.12.
- **Pobieranie oddzielone od oczyszczania.** Dzięki temu testy
  ekstrakcji nie zależą od sieci. Koszt: dwie funkcje tam, gdzie
  wystarczyłaby jedna — `load_url` je skleja.
- **Fragment nie przekracza granicy strony PDF.** Tracimy ciągłość
  tekstu na styku stron, zyskujemy jednoznaczne cytowanie. Przy
  cytowaniu numerem strony to ważniejsze.
- **Próg 200 znaków treści dla stron www.** Odrzuca strony bez
  artykułu, ale też bardzo krótkie, lecz sensowne. Lepiej powiedzieć
  użytkownikowi wprost, że źródła nie dodano, niż zapisać do bazy
  tekst „Start".

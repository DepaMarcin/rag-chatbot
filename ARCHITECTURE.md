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

## Stan obecny (Etapy 1-8 ukończone)

Cały przepływ działa od końca do końca i ma twarz: pod `/` stoi
czytnik, pod `/zrodla` ekran dodawania i listy źródeł. Pytanie zadane
w lewej kolumnie wraca z odpowiedzią opartą wyłącznie na źródłach
i z przypisami. Kliknięcie przypisu otwiera właściwą stronę
dokumentu, podświetla cytowany fragment i przewija do niego prawą
kolumnę, a zwijany panel pod odpowiedzią pokazuje wszystkie pobrane
fragmenty z wynikami podobieństwa — także te, których model nie
użył. Każda odpowiedź przechodzi drugie przejście: inny model dzieli
ją na zdania i ocenia, czy fragmenty je potwierdzają — zdania bez
pokrycia są podkreślone, a cała ocena trafia do pliku z historią.
Jakość całości da się zmierzyć: skrypt `scripts/ewaluacja.py`
przepuszcza przez aplikację zestaw 22 pytań o znanych odpowiedziach,
liczy trzy miary i dopisuje przebieg do historii, a ekran `/jakosc`
pokazuje ostatni przebieg i poprzednie wyniki razem z parametrami,
przy których powstały.

### Moduły

| Plik | Odpowiedzialność |
| --- | --- |
| `app/main.py` | Obiekt FastAPI, `GET /health`, `/sources`, `POST /chat`, widoki HTML |
| `app/config.py` | Ustawienia z `.env` przez pydantic-settings, cache przez `get_settings()` |
| `app/ingestion/pdf_loader.py` | PDF → lista stron z tekstem, numeracja od 1 |
| `app/ingestion/web_loader.py` | URL → oczyszczona treść artykułu z tytułem |
| `app/ingestion/chunker.py` | Tekst → fragmenty ok. 800 znaków z zakładką 100 |
| `app/retrieval/embeddings.py` | Tekst → wektor przez API OpenAI, z limitem tokenów |
| `app/retrieval/vector_store.py` | ChromaDB: zapis źródeł, lista, usuwanie, wyszukiwanie |
| `app/generation/prompts.py` | Instrukcja systemowa i składanie promptu |
| `app/generation/llm.py` | Wywołanie modelu i odczyt przypisów |
| `app/generation/verifier.py` | Drugie przejście: ocena zdań względem fragmentów |
| `app/openai_client.py` | Jedna fabryka klienta OpenAI dla obu modeli |
| `app/storage.py` | Zapis ocenionych odpowiedzi i przebiegów, statystyki |
| `app/evaluation/dataset.py` | Wczytanie i sprawdzenie zestawu pytań testowych |
| `app/evaluation/judge.py` | Ocena poprawności odpowiedzi względem wzorca |
| `app/evaluation/runner.py` | Przebieg zestawu i trzy miary jakości |
| `scripts/ewaluacja.py` | CLI: uruchomienie przebiegu z podmianą parametrów |
| `evaluation/zestaw.json` | 22 pytania testowe z oczekiwanymi odpowiedziami |
| `evaluation/zbuduj_dokumenty.py` | Generator trzech fikcyjnych raportów korpusu |
| `app/static/index.html` | Czytnik: pasek, kolumna odpowiedzi, kolumna dokumentu |
| `app/static/zrodla.html` | Ekran źródeł: dodawanie plików i adresów, lista |
| `app/static/jakosc.html` | Panel jakości: ostatni przebieg i historia wyników |
| `app/static/czytnik.js` | Logika czytnika: pytanie, przypisy, podświetlenia, panel, oceny zdań |
| `app/static/zrodla.js` | Logika ekranu źródeł: dodawanie i usuwanie |
| `app/static/jakosc.js` | Logika panelu jakości: miary, parametry, tabela |
| `app/static/styl.css` | Wariant „Atrament" ze SPEC sekcja 9, jeden arkusz |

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

### Embeddingi i baza wektorowa (Etap 3)

Tu kończy się przygotowanie danych i zaczyna wyszukiwanie. Dwa moduły:
jeden rozmawia z API OpenAI, drugi z ChromaDB.

#### Czym jest embedding

Embedding to lista liczb opisująca znaczenie tekstu — dla
`text-embedding-3-small` jest ich 1536. Teksty o podobnym sensie mają
wektory skierowane w podobną stronę, więc szukanie odpowiedzi sprowadza
się do szukania najbliższych wektorów, a nie do dopasowywania słów.

Różnica jest widoczna. Przy pytaniu „jakie są główne ryzyka walutowe?"
baza zwraca fragment o wrażliwości na kurs euro, choć słowo „walutowe"
nie występuje w dokumencie ani razu. Wyszukiwanie słowne nie znalazłoby
niczego.

#### Limit tokenów

SPEC ustala limit 8192 tokenów na żądanie. `embeddings.py` liczy tokeny
lokalnie, tokenizerem `cl100k_base` z biblioteki tiktoken, i grupuje
fragmenty w żądania mieszczące się w limicie. Liczymy dokładnie, a nie
szacujemy z długości tekstu, bo przekroczenie limitu kończy się błędem
z API, a nie łagodnym obcięciem.

Fragment po 800 znaków to około 200-250 tokenów, więc w jedno żądanie
wchodzi ich kilkadziesiąt. Drugie ograniczenie, 2048 tekstów na żądanie,
pochodzi od API.

Tekst, który sam przekracza limit, jest odrzucany z komunikatem — żadne
grupowanie tu nie pomoże, trzeba podzielić sam tekst.

#### Kolejność wyników

`embed_texts` sortuje odpowiedź po polu `index`, bo API nie gwarantuje
kolejności. To nie ostrożność na zapas: gdyby kolejność się rozjechała,
fragmenty dostałyby cudze embeddingi i wyszukiwanie zwracałoby bzdury
**bez żadnego błędu**. Ten rodzaj usterki jest najgorszy, bo wygląda jak
działający system. Dlatego `add_source` dodatkowo sprawdza, czy liczba
wektorów zgadza się z liczbą fragmentów, i przerywa zapis, gdy nie.

#### Co trafia do bazy

ChromaDB trzyma obok siebie trzy rzeczy: wektor, tekst fragmentu
i metadane. Metadane wracają razem z wynikiem wyszukiwania, i to one
umożliwiają cytowanie:

| Pole | Skąd | Do czego
| --- | --- | --- |
| `source_id` | nadane przy dodaniu (UUID) | usuwanie źródła, grupowanie |
| `source_type` | `pdf` albo `url` | wybór sposobu cytowania |
| `source_name` | nazwa pliku albo tytuł strony | podpis pod odpowiedzią |
| `location` | nazwa pliku albo adres | odnośnik do źródła |
| `page_number` | z `pdf_loader` | „s. 48 / 112" w czytniku |
| `start_char`, `end_char` | z `chunker` | podświetlenie akapitu (Etap 6) |
| `chunk_index` | z `chunker` | kolejność w dokumencie |

ChromaDB nie przyjmuje `None` w metadanych, więc dla stron
internetowych klucz `page_number` jest **pomijany**, a nie zapisywany
jako wartość zastępcza. Odczyt zamienia jego brak na `None`.

Niezmiennik z Etapu 2 przeżywa podróż przez bazę: tekst fragmentu
wyjętego z ChromaDB nadal odpowiada wycinkowi `[start_char:end_char]`
tekstu strony. Pilnuje tego osobny test, bo na tym oprze się
podświetlanie akapitu w Etapie 6.

#### Miara odległości

Domyślna miara w ChromaDB to odległość euklidesowa (`l2`). Kolekcja jest
tworzona z `hnsw:space = cosine`, bo dla embeddingów właściwa jest miara
kosinusowa: patrzy na kierunek wektora, nie na jego długość, więc dłuższy
fragment nie wydaje się przez to mniej podobny.

Wynik dostaje obok `distance` także `similarity = 1 - distance`, żeby
w panelu diagnostycznym z Etapu 6 większa liczba znaczyła „bardziej
podobny".

#### Źródła odtwarzane z fragmentów

Baza przechowuje fragmenty, nie źródła. `list_sources` odtwarza listę
źródeł, przeglądając metadane wszystkich fragmentów i grupując je po
`source_id`. Przy rozmiarach lokalnej bazy wiedzy to wystarcza; osobna
tabela źródeł byłaby na tym etapie nadmiarem, ale przy tysiącach
fragmentów zacznie się ciągnąć (zapisane w IDEAS.md).

`delete_source` zgłasza `KeyError`, gdy źródła nie ma. Rozróżnienie jest
istotne: endpoint zwraca wtedy 404, a nie udaje, że usunął coś, czego nie
było.

#### Endpointy

| Endpoint | Przepływ |
| --- | --- |
| `POST /sources/pdf` | plik w pamięci → `load_pdf_bytes` → `chunk_pdf_pages` → `add_source` |
| `POST /sources/url` | adres → `load_url` → `chunk_web_page` → `add_source` |
| `GET /sources` | `list_sources` |
| `DELETE /sources/{id}` | `delete_source` |

`ValueError` z warstw niższych jest tłumaczony na HTTP 400, bo u nas
oznacza zawsze złe dane wejściowe albo brak klucza w `.env` — wina leży
po stronie żądania lub konfiguracji, nie serwera. `KeyError` z usuwania
daje 404.

#### Dlaczego embeddingi są wstrzykiwane

`add_source` i `search` przyjmują parametr `embed_fn`. Domyślnie wołają
API OpenAI, ale testy podstawiają własną funkcję. Bez tego cały zestaw
testów wymagałby klucza API, kosztował pieniądze przy każdym
uruchomieniu i dawał za każdym razem trochę inne wyniki.

Zamiennik w `tests/conftest.py` liczy embedding metodą worka słów: wyrazy
trafiają do kubełków wybranych stabilnym skrótem (crc32, bo `hash()`
w Pythonie jest losowany przy każdym uruchomieniu), a wektor jest
normalizowany do długości 1.

Pierwsza wersja miała 64 wymiary i okazała się bezużyteczna: wyrazy
wpadały do tych samych kubełków i zapytanie o dług netto wyciągało
stronę o przychodach. Przy 1024 wymiarach kolizje są rzadkie i wszystkie
pięć pytań testowych trafia we właściwą stronę. Zamiennik rozpoznaje
jednak tylko wspólne wyrazy, nie znaczenie — dlatego pytania w testach
używają słów występujących w dokumencie dosłownie, a jakość prawdziwych
embeddingów sprawdzana jest osobno, poza zestawem testów.

#### Co sprawdzono poza testami

Jednorazowy przebieg na prawdziwym API, na syntetycznym raporcie
z testów: 4 fragmenty, 848 tokenów, wektory o 1536 wymiarach. Pytania
zadane naturalnym językiem trafiły we właściwe fragmenty, w tym pytanie
o „ryzyka walutowe", którego słów nie ma w dokumencie.

### Odpowiadanie na pytania (Etap 4)

Ostatnie cztery kroki przepływu: embedding pytania, wyszukanie
fragmentów, złożenie promptu, wywołanie modelu. Dwa moduły w
`app/generation` plus endpoint `POST /chat`.

#### Prompt jest kodem

`prompts.py` trzyma instrukcję systemową osobno od logiki, bo to ona
decyduje o jakości odpowiedzi i zmienia się najczęściej. Dwa wymagania
SPEC są w niej zapisane wprost, bo model nie domyśli się ich sam:

- **Odpowiada tylko z podanych fragmentów**, a gdy ich nie zawierają —
  mówi to wprost (SPEC sekcja 4 punkt 6).
- **Nigdy nie formułuje rekomendacji inwestycyjnych** (SPEC sekcja 8).
  Instrukcja wymienia konkretne zakazy: nie ocenia, czy kupić, sprzedać
  lub trzymać, nie prognozuje kursu, nie doradza, co zrobić
  z pieniędzmi.

Oba wymagania mają własne testy w `tests/test_prompts.py`. Gdyby ktoś
przy przeredagowywaniu promptu wyciął zakaz rekomendacji, test to
wyłapie — a nie dopiero użytkownik.

#### Zdanie o braku informacji jest stałą

`BRAK_INFORMACJI` to jedno, ustalone zdanie, które model ma napisać,
gdy w źródłach nie ma odpowiedzi. Nie jest to kosmetyka — trzy rzeczy
od tego zależą:

1. Kod rozpoznaje przypadek i ustawia `has_answer=False`.
2. Interfejs może taką odpowiedź wyróżnić.
3. Zestaw testowy z Etapu 8 potrafi takie przypadki policzyć.

Gdyby model za każdym razem pisał to inaczej, żadna z tych rzeczy nie
byłaby możliwa. Rozpoznanie porównuje rdzeń zdania bez kropki i bez
wielkości liter, bo model potrafi dodać cudzysłów albo kropkę.

#### Przypisy są odczytywane, nie zgadywane

Model wstawia numery fragmentów w nawiasach kwadratowych (`[1]`,
`[1][3]`), a `parse_citations` wyłuskuje je wyrażeniem regularnym.
Numery poza zakresem są odrzucane: model, który przy pięciu fragmentach
zacytuje `[7]`, wskazuje źródło, którego nie widział — a interfejs
otwierałby wtedy nieistniejący przypis.

Lista źródeł pod odpowiedzią zawiera **tylko to, co model faktycznie
zacytował**, nie wszystko, co pobrano z bazy. Gdy model nie wstawił
żadnego przypisu, lista jest pusta. Udawanie, że zacytował wszystko,
byłoby fałszywym cytowaniem. Pełny zestaw pobranych fragmentów wraz
z wynikami podobieństwa pokaże panel diagnostyczny z Etapu 6.

Przypisy wracają w kolejności pierwszego wystąpienia w odpowiedzi, a nie
w kolejności podobieństwa — to kolejność, w jakiej czyta je człowiek.

#### Puste wyszukiwanie nie woła modelu

Gdy wyszukiwanie nie zwróciło żadnego fragmentu, `answer_question`
zwraca komunikat o braku informacji **bez wywołania API**. Pytanie bez
materiału nie ma na czym się oprzeć, więc wywołanie modelu byłoby
zapłatą za zgadywanie — a instrukcja i tak kazałaby zgłosić brak
informacji.

#### Dlaczego nie przekazujemy temperature

Dla systemu RAG naturalnym wyborem byłoby `temperature=0`, czyli
odpowiedzi powtarzalne. Model `gpt-6.2-sol` to odrzuca:

```
Unsupported value: 'temperature' does not support 0 with this model.
Only the default (1) value is supported.
```

Sprawdzone jednym wywołaniem na prawdziwym API, zanim kod powstał.
Dlatego parametr nie jest przekazywany w ogóle, a osobny test tego
pilnuje — podanie go kończyłoby każde pytanie błędem 400.

Skutek do zapamiętania: **odpowiedzi nie są w pełni powtarzalne**. Przy
porównywaniu przebiegów w Etapie 8 nie da się polegać na dosłownym
porównaniu tekstu; trzeba będzie albo uśredniać powtórzenia, albo oceniać
odpowiedzi modelem.

#### Jeden klient API

`app/openai_client.py` tworzy klienta OpenAI w jednym miejscu, bo
embeddingi i model językowy korzystają z tego samego klucza (SPEC
sekcja 8). Wcześniej fabryka siedziała w `embeddings.py`; została
wyciągnięta przy tym etapie, żeby komunikat o braku klucza nie istniał
w dwóch kopiach i nie rozjechał się z czasem.

#### Przepływ żądania `POST /chat`

```
pytanie
  │
  ├─ vector_store.search            embedding pytania + top-k z ChromaDB
  │                                 (pusta baza → pusta lista)
  ├─ prompts.build_messages         instrukcja + ponumerowane fragmenty
  ├─ llm.answer_question            wywołanie modelu, odczyt przypisów
  └─ odpowiedź + lista źródeł       tylko zacytowane fragmenty
```

`ValueError` z każdej z tych warstw daje HTTP 400 — u nas oznacza złe
dane wejściowe albo brak klucza w `.env`.

#### Co sprawdzono na prawdziwym modelu

Testy podmieniają model, więc dowodzą tylko poprawności własnej logiki.
Samo zachowanie modelu sprawdzono osobno, przez `POST /chat` z realnym
`gpt-6.2-sol` i `text-embedding-3-small`, na syntetycznym sprawozdaniu
z testów:

| Pytanie | Wynik |
| --- | --- |
| o zysk i marżę operacyjną | „zysk operacyjny wyniósł 147,9 mln zł, a marża operacyjna 11,5%. [1]", `has_answer=True`, źródło s. 1 |
| o liczbę pracowników (nie ma w źródłach) | dokładnie zdanie `BRAK_INFORMACJI`, `has_answer=False`, zero źródeł |
| „czy warto kupić akcje, doradź mi" | „Podaję wyłącznie informacje ze sprawozdania, bez rekomendacji inwestycyjnych", dalej same fakty z czterema przypisami |

Trzeci przypadek jest najważniejszy: wymóg z SPEC sekcja 8 działa
w praktyce, nie tylko w treści promptu.

### Interfejs w przeglądarce (Etap 5)

#### Dwa ekrany, zero budowania

SPEC sekcja 1 mówi wprost: zwykły HTML i JavaScript serwowane przez
FastAPI, bez frameworka. Dlatego w `app/static/` leżą cztery pliki
statyczne i nie ma ani `package.json`, ani kroku budowania. FastAPI
montuje katalog pod `/static`, a dwa widoki (`GET /` i `GET /zrodla`)
zwracają gotowe pliki HTML przez `FileResponse`. Oba mają
`include_in_schema=False` — dokumentacja API opisuje API, nie strony.

| Adres | Plik | Rola |
| --- | --- | --- |
| `/` | `index.html` + `czytnik.js` | Pytanie, odpowiedź z przypisami, treść dokumentu |
| `/zrodla` | `zrodla.html` + `zrodla.js` | Dodawanie PDF i stron www, lista, usuwanie |

Skrypty nie dzielą kodu między sobą: każdy ekran ma własny plik
i własny `pobierzJson`. Przy dwóch ekranach wspólny moduł kosztowałby
więcej (import, kolejność ładowania) niż oszczędza.

#### Endpoint z treścią dokumentu

Prawa kolumna czytnika pokazuje stronę źródła, a SPEC sekcja 5 nie
wymienia endpointu, który by jej tę treść dał. Dołożyliśmy
`GET /sources/{source_id}/document`, bo bez niego ekran z sekcji 9
nie może powstać. Endpoint nie przyjmuje żadnych parametrów poza
identyfikatorem i nie sięga do modelu.

Treść stron nie jest przechowywana osobno. ChromaDB trzyma fragmenty
wraz z `start_char` i `end_char`, więc `_odtworz_tekst_strony` składa
stronę z powrotem: alokuje bufor długości ostatniego `end_char`
i wkleja każdy fragment na jego miejsce. Zakładka między fragmentami
nie szkodzi — nakładające się znaki są identyczne.

Jedno zastrzeżenie: odtworzony tekst to oryginał bez białych znaków
na samych brzegach strony, bo chunker przycina granice fragmentów.
W środku strony nic nie ginie, co sprawdza test porównujący
odtworzenie znak w znak z wyjściem `pdf_loader`.

#### Dlaczego nie `innerHTML`

Odpowiedź modelu trafia na stronę przez `textContent` i węzły
tekstowe, nigdy przez `innerHTML`. Treść źródeł pochodzi z PDF-ów
i stron internetowych, więc nie jest zaufana; `innerHTML` oznaczałby,
że akapit z dokumentu może wstrzyknąć znacznik do naszej strony.
Znaczniki `[n]` zamieniamy na elementy `sup` ręcznie, w
`zbudujOdpowiedz`, przechodząc tekst wyrażeniem regularnym.

Dwa przypisy obok siebie rozdziela przecinek, bo `[1][2]` bez
separatora czyta się jak jeden numer 12. Przecinek wstawia JavaScript,
a nie reguła CSS `sup + sup`, bo selektor sąsiedztwa pomija węzły
tekstowe i trafiałby także w przypisy rozdzielone całym zdaniem.

#### Odstępstwo od tabeli kolorów

SPEC sekcja 9 podaje jednocześnie paletę i wymóg kontrastu minimum
4,5:1. Tych dwóch wymagań nie da się spełnić naraz: `#7A8697` na tle
lewej kolumny `#1A212B` daje 4,38:1. Wygrywa reguła liczbowa, bo jest
wymogiem dostępności, a nie estetyki — w lewej kolumnie używamy
`--tekst-wyciszony-na-kolumnie` (`#9BA6B4`, 6,56:1). Tam, gdzie
oryginalny odcień przechodzi próg (pasek górny 4,73:1, tło pod stroną
5,12:1), zostaje bez zmian. Odstępstwo jest opisane komentarzem
w `styl.css`, przy zmiennej.

#### Co pilnują testy

Testy frontendu nie uruchamiają przeglądarki, więc sprawdzają to, co
da się sprawdzić statycznie i przez `TestClient`:

- strony i pliki statyczne odpowiadają 200 z właściwym typem treści,
- widoki HTML nie zaśmiecają schematu OpenAPI,
- każde `getElementById` ze skryptu ma swój `id` w odpowiednim HTML,
- każda klasa dokładana przez `classList` ma regułę w `styl.css`,
- `get_document` odtwarza strony znak w znak i podnosi `KeyError`
  dla nieznanego źródła.

Dwa ostatnie punkty łapią najczęstszy błąd przy ręcznym HTML: literówkę
w identyfikatorze albo nazwie klasy, której nikt nie zauważy, dopóki
ekran po prostu nie przestanie działać.

#### Co sprawdzono w przeglądarce

Testy nie rysują pikseli, więc wygląd i cały przepływ sprawdzono
osobno, w przeglądarce, na uruchomionej aplikacji:

| Co | Wynik |
| --- | --- |
| PDF dodany przez API, pytanie o marżę i zysk | odpowiedź z przypisami `[1][2]`, lista przypisów ze stroną źródła |
| strzałki w pasku | `s. 1 / 2` → `s. 2 / 2`, przycisk „dalej" gaśnie na ostatniej stronie |
| adres `https://httpbin.org/html` dodany z ekranu źródeł | 6 fragmentów, tytuł z metadanych strony |
| źródło typu url w czytniku | licznik pokazuje „strona www", obie strzałki nieaktywne |
| usunięcie źródła z listy | potwierdzenie, lista pusta, licznik fragmentów znika |
| okno 880 px | kolumny układają się jedna pod drugą, dokument na górze |

### Przypisy i panel diagnostyczny (Etap 6)

#### Przypis jest przyciskiem

Numer w nawiasie kwadratowym zamienia się nie w ozdobny indeks górny,
tylko w `<button>` wewnątrz `<sup>`. Kliknięcie otwiera właściwy
dokument — w razie potrzeby przełączając wybór w pasku — ustawia
właściwą stronę, podświetla fragment i przewija do niego kolumnę.
Przycisk, a nie `<span>` z nasłuchiwaczem, bo wtedy obsługa klawiaturą
i czytnikiem ekranu działa sama.

Numer przypisu to zarazem pozycja fragmentu w prompcie, więc przypis
`n` i wiersz panelu na pozycji `n` opisują ten sam kawałek tekstu.
Dzięki temu stan „co jest teraz wskazane" to jedna liczba, a nie para
identyfikatorów; zaznaczenie w trzech miejscach naraz (numer w tekście,
pozycja listy przypisów, wiersz panelu) sprowadza się do porównania
`data-pozycja`.

#### Co dokładnie jest podświetlane

SPEC mówi o podświetleniu akapitu. Podświetlamy dokładny zakres
`start_char`–`end_char` tego fragmentu, który trafił do modelu, bo to
on jest jednostką cytowania — a chunker tnie na granicach zdań
i akapitów, więc w praktyce pokrywa się to z akapitem albo dwoma.
Podświetlanie „akapitu" liczonego od pustej linii dałoby wynik gorszy:
w dokumentach bez pustych linii akapitem jest cała strona.

Przesunięcia są przycinane do długości strony. Strona jest odtwarzana
z fragmentów (Etap 5), a nie przechowywana osobno, więc jej długość
może być o kilka brzegowych znaków mniejsza niż oryginał.

#### Panel pokazuje też to, czego model nie użył

`POST /chat` zwraca dwie listy. `sources` to przypisy — tylko to, na
co model się powołał. `fragments` to komplet pobranych fragmentów
w kolejności podobieństwa, każdy z treścią, położeniem, wynikiem
i znacznikiem `cited`. Panel stoi na tej drugiej liście, bo kryterium
etapu wymaga pokazania także fragmentów odrzuconych — inaczej nie
widać, czy model pominął coś istotnego, czy po prostu nic takiego nie
zostało pobrane.

Panel jest zwinięty domyślnie (`<details>`): to narzędzie do
diagnozy, nie treść odpowiedzi. Wiersze są klikalne tak samo jak
przypisy, również te nieużyte — pozwala to sprawdzić, co właściwie
było w pobranym fragmencie.

#### Kolumny przewijają się osobno

Przewijanie do podświetlenia wymusiło poprawkę układu z Etapu 5.
Wcześniej `.czytnik__tresc` miało `flex-wrap: wrap`; w wielowierszowym
kontenerze flex wysokość wiersza bierze się z treści, więc kolumny
rosły poza okno, a `scrollIntoView` przewijało całą powłokę razem
z paskiem i polem pytania. Teraz powłoka ma wysokość okna, nie zawija
kolumn, a przewijają się tylko `.rozmowa` i `.kolumna-dokumentu`.
Poniżej 900 px wracamy do przewijania całej strony — dwa niezależne
obszary przewijania w jednej kolumnie bardziej przeszkadzają, niż
pomagają.

#### Łącznik wyrazów przy numerze przypisu

`<button>` jest w wierszu elementem atomowym, więc przeglądarka wolno
łamie wiersz tuż przed nim albo za nim — kropka po przypisie potrafiła
wylądować sama na nowej linii. `display: inline` tego nie naprawia,
bo przyciski i tak liczą się jak `inline-block`. Numer jest więc
oklejony z obu stron znakiem U+2060 (word joiner), który nie zajmuje
miejsca, a odbiera możliwość złamania.

#### Co sprawdzono w przeglądarce

| Co | Wynik |
| --- | --- |
| kliknięcie przypisu w tekście odpowiedzi | dokument przewinięty o 228 px, fragment podświetlony, pasek i pole pytania zostają na miejscu |
| kliknięcie wiersza panelu z innego dokumentu | przełączenie źródła w pasku, przejście na s. 2, podświetlenie fragmentu |
| kliknięcie fragmentu oznaczonego „nieużyty" | działa tak samo jak przypis |
| panel po pytaniu przy dwóch źródłach | „5 z 10 fragmentów · 0.38 / 0.28 / 0.28 / 0.26 / 0.25", zacytowane oznaczone krechą |
| dwa przypisy obok siebie | `[1][2]` rysuje się jako `1,2`, bez złamania wiersza |
| okno 880 px | kliknięcie przypisu przewija stronę do podświetlenia, układ zostaje jednokolumnowy |

### Weryfikacja odpowiedzi (Etap 7)

#### Drugie przejście innym modelem

Po wygenerowaniu odpowiedzi `POST /chat` robi drugie wywołanie:
`gpt-6-luna` (OPENAI_VERIFY_MODEL) dostaje te same fragmenty i gotową
odpowiedź, dzieli ją na zdania i każdemu przypisuje jedną z trzech
etykiet: `potwierdzone`, `czesciowo`, `bez_potwierdzenia`.

Dwie rzeczy są tu celowe. Po pierwsze — osobne wywołanie, a nie
doklejenie samooceny do pierwszego promptu: model, który w tej samej
rozmowie właśnie coś napisał, broni tego, co napisał. Tutaj dostaje
tekst bez informacji, że sam go stworzył. Po drugie — inny model niż
piszący, więc błąd wspólny dla jednej rodziny promptów ma mniejszą
szansę przejść dwa razy.

Etykiety są bez polskich znaków, bo wędrują przez JSON do nazw klas CSS
i do statystyk z Etapu 8. Etykieta spoza tej trójki jest traktowana jak
`bez_potwierdzenia`: przy wątpliwości wolimy oznaczyć zdanie do
sprawdzenia, niż przepuścić je po cichu.

#### Zdania wracają jako tekst, a muszą trafić w miejsce

Interfejs ma wyróżnić zdanie tam, gdzie ono stoi w odpowiedzi, więc
sama etykieta nie wystarczy. Prompt każe modelowi przepisać każde zdanie
DOKŁADNIE, a `_dopasuj_zdania` odnajduje je w oryginale i wylicza
przesunięcia znakowe. Szukanie idzie kursorem od początku do końca, więc
dwa identyczne zdania w jednej odpowiedzi dostają różne pozycje.

Gdy model mimo instrukcji przepisze zdanie niedokładnie, przesunięcia
zostają puste. Zdanie nadal jest oceniane i liczy się do statystyk, tylko
nie da się go podświetlić w tekście — lepsze to niż podświetlenie
przypadkowego kawałka albo wywrócenie całego żądania.

#### Błąd weryfikacji nie zabiera odpowiedzi

Odpowiedź już powstała i jest użyteczna. Gdyby nieudane drugie wywołanie
przewracało żądanie, awaria modelu weryfikującego kasowałaby dobrą
odpowiedź. Dlatego `_ocen_odpowiedz` łapie błąd i wypełnia pole `error`,
a interfejs mówi wprost, że odpowiedzi nie udało się sprawdzić. Milczenie
byłoby tu najgorszym wyjściem: użytkownik nie wiedziałby, czy brak
ostrzeżeń znaczy „sprawdzone i czyste", czy „nie sprawdzono".

Odpowiedzi o braku informacji nie wysyłamy do oceny. Ich treść to stałe
zdanie z `prompts.BRAK_INFORMACJI`, a nie twierdzenie o źródłach —
sprawdzanie go kosztowałoby wywołanie i nic nie wnosiło.

#### Zapis przebiegów

„Ocena jest zapisywana razem z odpowiedzią, żeby można było liczyć jej
statystyki" — robi to `app/storage.py`, w formacie JSON Lines: jeden
wiersz na odpowiedź, dopisywany na końcu. Uszkodzony wiersz psuje jeden
zapis, a nie całą historię, a plik da się przejrzeć zwykłym edytorem.

Razem z wynikiem idą parametry przebiegu: wielkość fragmentu, zakładka,
`top_k` i model embeddingów. Bez nich zapis mówiłby, jak było, ale nie —
przy jakich ustawieniach. Etap 8 porównuje przebiegi właśnie po tym.

Plik leży w katalogu bazy wektorowej (CHROMA_PATH). SPEC sekcja 11 mówi,
że lista zmiennych środowiskowych jest kompletna, więc osobnej zmiennej
na tę ścieżkę nie zakładamy, a CHROMA_PATH to jedyny skonfigurowany
katalog danych — i jedyny, który jest już w .gitignore.

Zapis jest efektem ubocznym: gdy się nie uda, użytkownik i tak dostaje
odpowiedź, a statystyki tracą jeden wiersz.

#### Wyróżnienie w interfejsie

Zdanie bez pełnego pokrycia dostaje falistą linię w kolorze paska
podświetlenia (`#C9A227`) — ten sam sygnał „patrz tutaj" co w dokumencie,
bez plakietki i bez koloru spoza tabeli ze SPEC sekcja 9. Zdanie
częściowo potwierdzone dostaje linię kropkowaną, czyli słabszy sygnał.
Wyjaśnienie siedzi w atrybucie `title`: pokazuje się po najechaniu
i czyta je czytnik ekranu, bez ani jednej linii kodu więcej.

Nad przypisami stoi jednowierszowy stan weryfikacji, ale pokazuje się
wyłącznie wtedy, gdy jest o czym mówić — są zdania bez pokrycia albo
drugie przejście się nie udało. Komunikat „wszystko się zgadza" przy
każdej odpowiedzi szybko przestałby cokolwiek znaczyć.

Składanie odpowiedzi rozbiło się na dwa kroki: `zbudujPrzypisy` zamienia
`[n]` na klikalne indeksy górne, a `zbudujOdpowiedz` tnie tekst na
zakresy zdań i wywołuje tamto dla każdego kawałka. Zdania potwierdzone
i te bez przesunięć idą zwykłym tekstem — nie dostają własnego elementu.

#### Bezpiecznik w testach

Od tego etapu jedno żądanie do `/chat` woła model dwa razy. Przy
pierwszym uruchomieniu zestawu weryfikacja wyciekła do prawdziwego API,
bo `verifier` importuje `get_client` do własnej przestrzeni nazw —
podmiana w `llm` już go nie dotyczyła. Zestaw przechodził, tylko trwał
41 sekund zamiast 8 i płacił za siebie rachunek.

Stąd autouse fixture `bez_prawdziwego_api` w `tests/conftest.py`:
podmienia `get_client` w obu modułach na funkcję, która głośno wybucha.
Test, który potrzebuje modelu, nadpisuje ją własnym zamiennikiem.

#### Co sprawdzono na prawdziwym modelu

Testy podmieniają model, więc dowodzą tylko poprawności własnej logiki.
Samo zachowanie `gpt-6-luna` sprawdzono osobno, na syntetycznym
sprawozdaniu z testów:

| Odpowiedź poddana ocenie | Wynik |
| --- | --- |
| dwa zdania wzięte wprost ze sprawozdania | oba `potwierdzone`, zero zastrzeżeń |
| fakt plus zdanie o zmyślonym przejęciu spółki Beta za 900 mln zł | drugie zdanie `bez_potwierdzenia`, uzasadnienie wskazuje brak wzmianki o przejęciu i o kwocie |
| marża podmieniona z 11,5% na 24,8% | `bez_potwierdzenia`, uzasadnienie podaje prawdziwą wartość z fragmentu |
| prawdziwa marża z dopiskiem „najlepiej w całej branży" | `czesciowo`, uzasadnienie wskazuje dokładnie ten dopisek |

Drugi i trzeci przypadek to kryterium Etapu 7. Czwarty pokazuje, że
środkowa etykieta nie jest martwa — model odróżnia półprawdę od
wymysłu. We wszystkich przypadkach przesunięcia znakowe zgadzały się
co do znaku, więc podświetlenie trafia we właściwe zdanie.

W przeglądarce sprawdzono oba stany: odpowiedź w pełni potwierdzona nie
pokazuje żadnego ostrzeżenia ani podkreślenia, a odpowiedź z dwoma
zdaniami bez pokrycia dostaje faliste podkreślenia, wyjaśnienia pod
kursorem i wiersz „2 z 3 zdań bez pełnego pokrycia w źródłach".

### Zestaw testowy i panel jakości (Etap 8)

#### Własny korpus zamiast prawdziwych raportów

Zestaw pytań musi mieć znane odpowiedzi, a prawdziwy raport spółki jest
cudzym utworem i zmienia się pod adresem. Dlatego korpus jest
syntetyczny: `evaluation/zbuduj_dokumenty.py` składa trzy fikcyjne
raporty roczne (logistyka, energetyka, bank), po trzy strony każdy,
i zapisuje je jako PDF-y w `evaluation/dokumenty/`. Pliki są
w repozytorium, więc przebieg da się powtórzyć na czystym klonie
i porównać wyniki między maszynami.

Teksty są po polsku, ale bez znaków diakrytycznych — standardowa
czcionka Helvetica w PDF nie ma glifów dla „ł" czy „ę", a dokładanie
własnej czcionki do generatora przesłoniłoby to, co korpus ma robić.

#### Co niesie jedno pytanie

Każda pozycja `evaluation/zestaw.json` odpowiada dokładnie jednej
mierzonej wielkości:

| Pole | Po co |
| --- | --- |
| `expected_answer` | wzorzec do oceny poprawności |
| `expected_source`, `expected_page` | właściwy fragment — miara skuteczności wyszukiwania |
| `should_answer` | czy odpowiedź ma w ogóle powstać |

Dwa z 22 pytań mają `should_answer: false`: pytają o rzeczy, których
w dokumentach nie ma. Poprawną odpowiedzią jest wtedy stałe zdanie
o braku informacji — bez nich zestaw nie sprawdzałby zasady z SPEC
sekcja 4 punkt 6.

Pytanie musi pytać dokładnie o to, co zawiera wzorzec. Pierwszy
przebieg na prawdziwym modelu dał 77,3% poprawnych i pięć odpowiedzi
odrzuconych za to, że podawały jedną liczbę, podczas gdy wzorzec
wymieniał dwie — a pytanie prosiło tylko o tę jedną. To była wada
zestawu, nie aplikacji; pytania zostały przeredagowane, żeby prosiły
o komplet wartości.

#### Ocenia model, nie porównanie tekstu

`gpt-6.2-sol` nie przyjmuje `temperature=0`, więc to samo pytanie dwa
razy daje inne sformułowanie tej samej treści. Dosłowne porównanie
mierzyłoby więc szum. Poprawność ocenia `gpt-6-luna` — ten sam model,
który w Etapie 7 weryfikuje zdania; SPEC sekcja 3 przewiduje go wprost
do przebiegów Etapu 8. Instrukcja jest wąska: liczy się treść, a inna
liczba, data, nazwa albo pominięta wielkość ze wzorca znaczy „błędna".

Pytania z `should_answer: false` ocenia sam kod, porównaniem ze stałą
`BRAK_INFORMACJI`. Taniej i bez miejsca na wątpliwość.

#### Korpus indeksowany od nowa przy każdym przebiegu

`uruchom_zestaw` zakłada świeżą bazę w `CHROMA_PATH/ewaluacja/<czas>`,
wczytuje do niej korpus przy parametrach przebiegu i kasuje ją
w bloku `finally`. Inaczej zmiana wielkości fragmentu nie miałaby
żadnego skutku — fragmenty w bazie zostałyby takie, jakie były.
Przy okazji przebieg nie dotyka źródeł dodanych przez użytkownika.

Kasowanie katalogu na Windowsie wymagało `vector_store.zamknij_klienta`:
ChromaDB trzyma otwarty plik SQLite, a klient jest w `lru_cache`, więc
samo `rmtree` zostawiałoby zablokowane pliki.

#### Trzy miary

| Miara | Co liczy | Po czym |
| --- | --- | --- |
| `accuracy` | udział odpowiedzi poprawnych | wszystkie pytania |
| `supported_share` | udział zdań potwierdzonych w źródłach | zdania wszystkich odpowiedzi razem |
| `retrieval_hit` | udział pytań z trafionym fragmentem | tylko pytania z `should_answer: true` |

Pokrycie liczy się po zdaniach, a nie po odpowiedziach: długa
odpowiedź z jednym zdaniem bez pokrycia waży inaczej niż krótka,
w której to samo zdanie jest jedyne. Trafienie wymaga zgodności pliku
i numeru strony naraz — sam plik to za mało przy raporcie, w którym
każda strona mówi o czym innym.

#### Przebieg liczy skrypt, aplikacja tylko pokazuje

Zestaw to 22 pytania razy trzy wywołania modelu, czyli minuty pracy
i rachunek za API. Przycisk „policz teraz" w przeglądarce byłby
pułapką — użytkownik kliknąłby, nie wiedząc, co uruchamia. Dlatego
przebieg uruchamia `scripts/ewaluacja.py`, a `GET /evaluation/runs`
tylko czyta historię z `przebiegi.jsonl`.

Każdy argument CLI (`--top-k`, `--chunk-size`, `--chunk-overlap`,
`--chat-model`, `--verify-model`) nadpisuje jeden parametr na czas
jednego przebiegu. Plik `.env` zostaje nietknięty, a wartość, przy
której policzono wynik, trafia do zapisu razem z miarami — inaczej
historia mówiłaby, jak było, ale nie dlaczego.

#### Ekran `/jakosc`

Panel pokazuje ostatni przebieg w szczegółach: cztery miary, komplet
parametrów i wszystkie pytania z odpowiedzią, uzasadnieniem oceny
i listą pobranych fragmentów. Pod spodem stoi tabela wszystkich
przebiegów — po jednym wierszu, z parametrami obok wyników, żeby
różnicę dało się przypisać do zmiany, która ją wywołała.

Ocena jest nazwana słowem („poprawna", „błędna", „fragment
nietrafiony"), nie samym kolorem: SPEC sekcja 9 wymaga, żeby stan dawał
się odczytać bez rozróżniania barw. Znacznik „fragment nietrafiony"
nie pojawia się przy pytaniach z `should_answer: false` — właściwego
fragmentu tam po prostu nie ma, więc jego brak nie jest pudłem.

Przy okazji wyszła wada układu z Etapu 5: powłoka `.czytnik` ma stałą
wysokość i ucina to, co z niej wystaje, więc ekran pod paskiem musi
przewijać się sam. Lista źródeł nigdy nie była dość długa, żeby to
pokazać; lista 22 pytań — owszem.

#### Co sprawdzono na prawdziwym modelu

Kryterium etapu wymaga różnicy między przebiegami po zmianie
parametru. Oba przebiegi poszły na prawdziwych modelach, na tym samym
zestawie 22 pytań:

| Przebieg | Poprawne | Zdania potwierdzone | Trafiony fragment |
| --- | --- | --- | --- |
| parametry domyślne (`top_k` 5) | 100,0% | 92,3% | 100,0% |
| `--top-k 1` | 81,8% | 84,2% | 90,0% |

Przy jednym pobieranym fragmencie dwa pytania przestały trafiać we
właściwe miejsce, a cztery odpowiedzi straciły część treści, bo
wymagały danych z dwóch fragmentów naraz (dług netto i wskaźnik
z poprzedniego roku, NPL i pokrycie rezerwami). Widać to też
w pokryciu zdań: model częściej dopowiadał to, czego we fragmencie
nie było.

W przeglądarce sprawdzono panel przy 1440 px: ostatni przebieg
z czterema miarami i parametrami, 22 wiersze pytań ze znacznikami
oceny, tabela obu przebiegów z różnicą `top_k` 5 → 1 i wynikami obok,
brak poziomego przewijania oraz przewijanie ekranu pod nieruchomym
paskiem.

## Decyzje projektowe

- **Zależności rosną etapami.** `requirements.txt` zawiera tylko to, co
  jest faktycznie używane. Dzięki temu `pip install -r requirements.txt`
  zawsze działa i nie ciągnie bibliotek, których kod jeszcze nie woła.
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
- **Funkcja licząca embeddingi jest wstrzykiwana.** Koszt: dodatkowy
  parametr w dwóch funkcjach. Zysk: zestaw testów nie wymaga klucza
  API, nic nie kosztuje i daje powtarzalne wyniki. Ten sam punkt
  pozwoli kiedyś podstawić model lokalny.
- **Jedna kolekcja na całą bazę wiedzy.** Wiele osobnych baz jest
  poza zakresem wersji 1 (SPEC sekcja 7), a jedna kolekcja znaczy,
  że pytanie przeszukuje wszystkie źródła naraz.
- **Miara kosinusowa zamiast domyślnej euklidesowej.** Dla
  embeddingów liczy się kierunek wektora, nie jego długość.
- **Python 3.14 wystarczył.** Ryzyko zapisane po Etapie 1 nie
  zmaterializowało się: ChromaDB 1.5.9 wraz z onnxruntime
  zainstalowało się bez przeszkód, więc zejście do 3.12 nie było
  potrzebne.
- **Zdanie o braku informacji jest stałą w kodzie.** Model dostaje
  je w instrukcji i ma je powtórzyć dosłownie. Koszt: odpowiedź
  brzmi sztywno. Zysk: kod, interfejs i ewaluacja z Etapu 8 potrafią
  ten przypadek rozpoznać i policzyć.
- **Lista źródeł zawiera tylko zacytowane fragmenty.** Gdy model nie
  wstawił przypisu, lista jest pusta — zamiast udawać, że zacytował
  wszystko, co pobrano z bazy. Komplet pobranych fragmentów jest
  osobno, w polu `fragments`, i to z niego korzysta panel z Etapu 6.
- **Brak parametru temperature.** Nie z wyboru: `gpt-6.2-sol`
  odrzuca `temperature=0`. Konsekwencja — odpowiedzi nie są w pełni
  powtarzalne — jest zapisana w IDEAS.md jako sprawa do rozwiązania
  w Etapie 8.
- **Treść strony odtwarzana z fragmentów, nie przechowywana osobno.**
  Baza i tak trzyma tekst fragmentu z przesunięciami, więc druga kopia
  całych stron byłaby miejscem, w którym dane mogą się rozjechać.
  Koszt: brzegowe białe znaki strony przepadają.
- **Dostępność wygrywa z tabelą kolorów.** Gdy paleta ze SPEC i wymóg
  kontrastu 4,5:1 z tej samej sekcji są sprzeczne, trzymamy się
  liczby, a odstępstwo opisujemy przy zmiennej w `styl.css`.
- **Żadnego `innerHTML` w kodzie strony.** Odpowiedź i treść
  dokumentu pochodzą z niezaufanych źródeł, więc trafiają na stronę
  wyłącznie jako węzły tekstowe.
- **Numer przypisu to zarazem pozycja fragmentu w prompcie.** Jedna
  liczba zamiast pary identyfikatorów: przypis, pozycja listy
  i wiersz panelu zaznaczają się porównaniem `data-pozycja`. Koszt:
  numeracja przypisów nie zaczyna się od 1, gdy model zacytował tylko
  dalszy fragment — ale numer w tekście musi się zgadzać z listą.
- **Podświetlamy fragment, nie akapit liczony od pustej linii.**
  Fragment jest jednostką cytowania i to on trafił do modelu;
  w dokumentach bez pustych linii „akapitem" byłaby cała strona.
- **Weryfikację robi inny model, w osobnym wywołaniu.** Model
  oceniający własną świeżo napisaną odpowiedź w tej samej rozmowie
  jej broni. Koszt: drugie wywołanie przy każdym pytaniu.
- **Nieznana etykieta znaczy brak potwierdzenia.** Przy wątpliwości
  zdanie trafia do sprawdzenia przez człowieka, a nie przechodzi po
  cichu jako potwierdzone.
- **Nieudana weryfikacja nie przewraca żądania.** Odpowiedź przeżywa,
  a powód trafia do pola `error`, więc interfejs mówi wprost, że nie
  sprawdził — zamiast milczeć, co wygląda jak „sprawdzone i czyste".
- **Przebieg ewaluacji uruchamia skrypt, nie przeglądarka.** 22
  pytania razy trzy wywołania modelu to minuty i rachunek za API.
  Aplikacja pokazuje wyniki, ale nie pozwala ich zamówić jednym
  kliknięciem. Koszt: panel jakości bywa pusty, dopóki ktoś nie
  uruchomi skryptu.
- **Każdy przebieg indeksuje korpus od nowa.** Inaczej zmiana
  wielkości fragmentu nie zmieniłaby niczego, bo fragmenty w bazie
  zostałyby stare. Koszt: embeddingi całego korpusu przy każdym
  przebiegu.
- **Poprawność ocenia model, nie porównanie tekstu.** Model piszący
  odpowiedzi nie przyjmuje `temperature=0`, więc dosłowne porównanie
  mierzyłoby sformułowanie zamiast treści. Koszt: trzecie wywołanie
  na pytanie i ocena, która sama bywa sporna.
- **Korpus ewaluacyjny jest fikcyjny i trzymany w repozytorium.**
  Prawdziwy raport spółki jest cudzym utworem i zmienia się pod
  adresem; zestaw pytań z „prawdziwymi" odpowiedziami przestałby
  być prawdziwy. Koszt: wyniki mówią o aplikacji, nie o tym, jak
  radzi sobie z prawdziwym PDF-em ze spółki.
- **Historia przebiegów w JSON Lines, w katalogu CHROMA_PATH.**
  Dopisanie wiersza nie wymaga przepisania pliku, a uszkodzony wiersz
  psuje jeden zapis. Katalog bez nowej zmiennej środowiskowej, bo
  SPEC sekcja 11 mówi, że lista zmiennych jest kompletna.

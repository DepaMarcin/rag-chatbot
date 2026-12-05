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

### Etap 2

- **OCR dla skanów.** Raporty spółek bywają skanami bez warstwy
  tekstowej — dziś takie PDF-y odrzucamy z komunikatem. Rozpoznanie
  tekstu z obrazu (np. pytesseract) otworzyłoby je, ale dokłada
  zależność systemową i wolne przetwarzanie.
- **Wykrywanie tabel w PDF.** `pypdf` zwraca tabelę jako ciąg liczb bez
  struktury, więc fragment z tabeli bywa mało czytelny. Biblioteki
  w rodzaju `pdfplumber` potrafią odzyskać wiersze i kolumny.
- **Dzielenie z poszanowaniem nagłówków.** Dziś cięcie zna tylko
  akapity i zdania. Rozpoznanie nagłówków sekcji („CZYNNIKI RYZYKA")
  i dopisanie ich do każdego fragmentu z tej sekcji dałoby fragmentom
  kontekst, którego nie mają.
- **Obsługa stron generowanych JavaScriptem.** `httpx` pobiera sam HTML,
  więc serwis renderujący treść w przeglądarce zwróci pustkę. Rozwiązanie
  to przeglądarka bezgłowa (Playwright), ale to ciężka zależność.
- **Równoległe pobieranie wielu adresów.** Dodawanie listy źródeł po
  kolei jest wolne; `httpx.AsyncClient` pobrałby je naraz.
- **Zapamiętywanie pobranego HTML.** Przy eksperymentach z parametrami
  dzielenia (Etap 8) ta sama strona jest pobierana wielokrotnie. Cache
  na dysku oszczędziłby czas i ruch na cudzym serwerze.

### Etap 3

- **Rozpoznawanie duplikatów źródeł.** Dwukrotne wgranie tego samego
  pliku daje dziś dwa osobne źródła i podwójne fragmenty w wynikach.
  Skrót treści (hash) pozwoliłby ostrzec albo nadpisać.
- **Limit rozmiaru wgrywanego pliku.** Endpoint czyta cały plik do
  pamięci. Przy lokalnym użyciu to nic nie szkodzi, ale 500-stronicowy
  raport zajmie pamięć i zafakturuje dużo tokenów bez ostrzeżenia.
- **Podgląd kosztu przed zapisem.** Liczbę tokenów znamy przed
  wywołaniem API (tiktoken), więc dałoby się pokazać szacowany koszt
  i poprosić o potwierdzenie.
- **Lokalne embeddingi przez sentence-transformers.** Działałyby bez
  klucza i bez opłat, kosztem jakości i czasu pierwszego uruchomienia.
  Interfejs jest już gotowy — `embed_fn` wystarczy podmienić.
- **Osobna tabela źródeł.** Dziś lista źródeł powstaje z przejrzenia
  metadanych wszystkich fragmentów. Przy tysiącach fragmentów to się
  zacznie ciągnąć.
- **Wyszukiwanie hybrydowe.** Embeddingi gubią dokładne liczby
  i nazwy własne. Połączenie z wyszukiwaniem słownym (BM25) pomaga
  w pytaniach typu „ile dokładnie wyniósł zysk w 2025".
- **Ponowne liczenie embeddingów po zmianie modelu.** Zmiana
  OPENAI_EMBEDDING_MODEL unieważnia wektory w bazie, ale nic tego nie
  pilnuje — wyniki po cichu się pogorszą.

### Etap 4

- **Odpowiedzi strumieniowane.** Dziś użytkownik czeka w ciszy, aż
  model skończy. `stream=True` pozwoliłby pokazywać odpowiedź w miarę
  pisania — przy dłuższych odpowiedziach to zauważalna różnica.
- **Wymuszenie przypisów.** Model czasem odpowiada bez numerów i lista
  źródeł wychodzi pusta. Można to wyłapać i poprosić go o poprawę albo
  wymusić format odpowiedzi (structured output).
- **Zapamiętanie zadanych pytań.** Potrzebne w Etapie 7 do liczenia
  statystyk weryfikacji, a historia rozmów jest poza zakresem wersji 1
  (SPEC sekcja 7) — tu chodzi tylko o zapis wyniku, nie o kontekst
  rozmowy.
- **Parametry wyszukiwania w żądaniu /chat.** Etap 8 porównuje wyniki
  przy różnych wielkościach fragmentu i różnych top_k. Dziś trzeba
  zmienić .env i zrestartować aplikację.
- **Próg podobieństwa.** Przy pustej bazie wiedzy odpowiedź jest
  uczciwa, ale gdy w bazie są same niepowiązane dokumenty, model
  dostaje fragmenty o podobieństwie 0,1 i musi sam zauważyć, że nic
  z nich nie wynika. Odcięcie poniżej progu oszczędziłoby tokeny.
- **Brak powtarzalności odpowiedzi.** `gpt-6.2-sol` nie przyjmuje
  `temperature=0`, więc dwa przebiegi tego samego pytania mogą dać
  różne sformułowania. Przy porównywaniu przebiegów w Etapie 8 trzeba
  będzie albo uśredniać kilka powtórzeń, albo oceniać odpowiedzi
  modelem, nie dosłownym porównaniem tekstu.
- **Wiele pytań w jednej sesji czytnika.** Dziś kolejne pytanie
  zastępuje poprzednie: ekran pokazuje jedną parę pytanie–odpowiedź.
  Historia rozmowy jest poza zakresem wersji 1 (SPEC sekcja 7), ale
  lista zadanych pytań, bez przekazywania ich modelowi, byłaby tania
  i wygodna.
- **Wgrywanie wielu PDF-ów naraz.** Ekran źródeł wysyła pliki jeden
  po drugim i czeka na każdy. Przy kilkunastu dokumentach widać to
  gołym okiem; równoległe żądania albo pasek postępu przyspieszyłyby
  pracę.
- **Pamięć ostatnio otwartego dokumentu.** Po odświeżeniu czytnik
  zawsze wraca do pierwszego źródła z listy i jego pierwszej strony.
  Zapis w `localStorage` albo numer strony w adresie przywracałby
  miejsce, w którym się było.
- **Tryb jasny.** SPEC sekcja 9 opisuje tylko wariant „Atrament".
  Układ stoi na zmiennych CSS, więc druga paleta kosztowałaby jeden
  blok `:root` i przełącznik — ale wygląd jest wymaganiem, więc to
  decyzja autora, nie implementacji.
- **Podświetlanie wielu fragmentów naraz.** Dziś wskazany jest jeden
  fragment. Gdy odpowiedź powołuje się na trzy miejsca tej samej
  strony, warto byłoby pokazać wszystkie przygaszone, a wybrany
  mocniej — widać by było, jak bardzo odpowiedź rozsypuje się po
  dokumencie.
- **Próg podobieństwa widoczny w panelu.** Panel pokazuje wyniki, ale
  nie mówi, który z nich jest już za słaby. Linia odcięcia albo
  wyszarzenie wyników poniżej progu byłoby czytelne od razu — wiąże
  się z pomysłem na odcinanie fragmentów przed wysłaniem do modelu.
- **Kopiowanie fragmentu z panelu.** Przy pracy nad promptem wygodnie
  byłoby wziąć treść fragmentu do schowka jednym kliknięciem.
- **Trwały odnośnik do miejsca w dokumencie.** Adres postaci
  `/?zrodlo=...&strona=3&od=120&do=900` pozwalałby wysłać komuś link
  prosto do podświetlonego fragmentu.
- **Weryfikacja na żądanie, a nie przy każdym pytaniu.** Drugie
  przejście podwaja liczbę wywołań modelu. Przycisk „sprawdź tę
  odpowiedź" obok odpowiedzi dałby tę samą pewność taniej, kosztem
  tego, że historia przebiegów byłaby niepełna.
- **Własna chmurka zamiast atrybutu title.** Natywna podpowiedź
  przeglądarki pojawia się z opóźnieniem i wygląda inaczej niż reszta
  interfejsu. Własna chmurka byłaby spójna z wariantem „Atrament", ale
  wymaga obsługi klawiatury i dotyku, żeby nie pogorszyć dostępności.
- **Ocena przypisu, nie tylko treści zdania.** Weryfikator sprawdza
  zdanie względem wszystkich fragmentów naraz. Nie wyłapie więc zdania
  prawdziwego, ale podpiętego pod zły numer przypisu.
- **Czyszczenie historii przebiegów.** Plik oceny.jsonl rośnie bez
  końca. Przy dłuższej pracy przyda się rotacja albo polecenie
  kasujące wpisy starsze niż N dni.

### Etap 8

- **Kilka powtórzeń tego samego pytania w przebiegu.** Model nie
  przyjmuje `temperature=0`, więc dwa przebiegi przy tych samych
  parametrach dadzą nieco inne wyniki. Trzy powtórzenia i mediana
  pokazałyby, czy różnica między przebiegami jest realna, czy to szum.
- **Zestaw pytań o odpowiedziach rozsypanych po kilku dokumentach.**
  Dziś każde pytanie ma odpowiedź w jednym miejscu jednego raportu.
  Pytanie typu „która z trzech spółek miała najwyższą marżę" mierzyłoby
  co innego — składanie odpowiedzi z wielu źródeł.
- **Wykres przebiegów w panelu.** Tabela pokazuje liczby, ale trend
  przy kilkunastu przebiegach lepiej widać na wykresie. Bez biblioteki
  wystarczyłby prosty SVG.
- **Porównanie dwóch przebiegów obok siebie.** Dziś widać szczegóły
  ostatniego i liczby zbiorcze poprzednich. Zestawienie „to pytanie
  było poprawne przy top_k 5, a przy top_k 1 już nie" wskazywałoby
  palcem, co dokładnie zepsuła zmiana.
- **Siatka parametrów jednym poleceniem.** Dziś porównanie trzech
  wartości `top_k` to trzy uruchomienia skryptu. Przebieg po liście
  wartości robiłby to sam, ale rachunek rośnie liniowo.
- **Zapamiętanie embeddingów korpusu między przebiegami.** Przy
  niezmienionych `chunk_size`, `chunk_overlap` i modelu embeddingów
  indeksowanie od nowa liczy dokładnie to samo. Cache na dysku ściąłby
  koszt porównywania samych `top_k`.
- **Ocena poprawności drugim sędzią.** Jeden model oceniający bywa
  stronniczy albo zbyt surowy — pięć odrzuconych odpowiedzi z pierwszego
  przebiegu okazało się wadą brzmienia pytań, nie aplikacji. Dwa
  niezależne werdykty i zgłaszanie rozbieżności byłyby uczciwsze.
- **Osobny katalog danych dla ewaluacji.** Historia przebiegów leży
  w `CHROMA_PATH` razem z bazą użytkownika, bo SPEC sekcja 11 zamyka
  listę zmiennych środowiskowych. Własna zmienna rozdzieliłaby dane
  aplikacji od danych pomiarowych.

/* Czytnik: lewa kolumna z pytaniem i odpowiedzią, prawa z treścią źródła.
 *
 * Kliknięcie przypisu otwiera właściwą stronę dokumentu i podświetla
 * fragment, na który model się powołał. Pod odpowiedzią zwijany panel
 * pokazuje wszystkie pobrane fragmenty wraz z podobieństwem — także
 * te, których model nie zacytował (SPEC sekcja 5, Etap 6).
 */
"use strict";

const WZORZEC_PRZYPISU = /\[(\d{1,3})\]/g;

/* Łącznik wyrazów: przeglądarka traktuje przycisk przypisu jak element
 * blokowy w wierszu i wolno jej złamać wiersz tuż przed nim albo za
 * nim — wtedy numer albo kropka ląduje sama na nowej linii. Znak
 * zerowej szerokości U+2060 odbiera jej tę możliwość. */
const LACZNIK = "⁠";

/** Stan ekranu: źródła, otwarty dokument, ostatnia odpowiedź i wskazanie. */
const stan = {
  zrodla: [],
  dokument: null,
  indeksStrony: 0,
  wTrakcie: false,
  fragmenty: [],
  wskazanie: null,
};

const el = {
  wybor: document.getElementById("wybor-dokumentu"),
  poprzednia: document.getElementById("strona-poprzednia"),
  nastepna: document.getElementById("strona-nastepna"),
  licznikStron: document.getElementById("licznik-stron"),
  linkZrodel: document.getElementById("link-zrodel"),
  blokPytania: document.getElementById("blok-pytania"),
  trescPytania: document.getElementById("tresc-pytania"),
  podpowiedz: document.getElementById("podpowiedz-startowa"),
  trescOdpowiedzi: document.getElementById("tresc-odpowiedzi"),
  weryfikacja: document.getElementById("stan-weryfikacji"),
  blokPrzypisow: document.getElementById("blok-przypisow"),
  listaPrzypisow: document.getElementById("lista-przypisow"),
  panel: document.getElementById("panel-wyszukiwania"),
  panelPodsumowanie: document.getElementById("panel-podsumowanie"),
  listaFragmentow: document.getElementById("lista-fragmentow"),
  blad: document.getElementById("komunikat-bledu"),
  formularz: document.getElementById("formularz-pytania"),
  pole: document.getElementById("pole-pytania"),
  wyslij: document.getElementById("wyslij-pytanie"),
  naglowekStrony: document.getElementById("naglowek-strony"),
  trescStrony: document.getElementById("tresc-strony"),
  numerStrony: document.getElementById("numer-strony"),
};

/** Pobiera JSON i zamienia błąd HTTP na wyjątek z komunikatem z API. */
async function pobierzJson(adres, opcje) {
  const odpowiedz = await fetch(adres, opcje);
  let dane = null;
  try {
    dane = await odpowiedz.json();
  } catch (wyjatek) {
    dane = null;
  }
  if (!odpowiedz.ok) {
    const detal = dane && dane.detail ? dane.detail : `Błąd ${odpowiedz.status}`;
    throw new Error(typeof detal === "string" ? detal : JSON.stringify(detal));
  }
  return dane;
}

/** Pokazuje komunikat o błędzie nad polem pytania. */
function pokazBlad(tekst) {
  el.blad.textContent = tekst;
  el.blad.hidden = false;
}

/** Ukrywa komunikat o błędzie. */
function ukryjBlad() {
  el.blad.hidden = true;
  el.blad.textContent = "";
}

/** Klasa CSS dla oceny zdania; puste dla zdań potwierdzonych. */
function klasaOceny(etykieta) {
  if (etykieta === "bez_potwierdzenia") {
    return "zdanie zdanie--bez-potwierdzenia";
  }
  if (etykieta === "czesciowo") {
    return "zdanie zdanie--czesciowo";
  }
  return "";
}

/** Wybiera zdania, które da się wyróżnić w tekście odpowiedzi.
 *
 * Zdanie bez przesunięć (model przepisał je niedokładnie) oraz zdanie
 * potwierdzone nie wymagają własnego elementu — idą zwykłym tekstem.
 */
function zdaniaDoWyroznienia(ocena) {
  if (ocena === null || ocena === undefined) {
    return [];
  }
  return ocena.sentences
    .filter(
      (zdanie) =>
        zdanie.start_char !== null &&
        zdanie.end_char !== null &&
        klasaOceny(zdanie.label) !== "",
    )
    .sort((a, b) => a.start_char - b.start_char);
}

/** Składa odpowiedź: przypisy klikalne, zdania bez pokrycia wyróżnione. */
function zbudujOdpowiedz(tekst, ocena) {
  const wyroznione = zdaniaDoWyroznienia(ocena);
  const wynik = document.createDocumentFragment();
  let pozycja = 0;

  for (const zdanie of wyroznione) {
    const start = Math.max(zdanie.start_char, pozycja);
    const koniec = Math.min(zdanie.end_char, tekst.length);
    if (koniec <= start) {
      continue;
    }
    if (start > pozycja) {
      wynik.appendChild(zbudujPrzypisy(tekst.slice(pozycja, start)));
    }

    const element = document.createElement("span");
    element.className = klasaOceny(zdanie.label);
    // Wyjaśnienie w atrybucie title: pokazuje się po najechaniu
    // i czyta je czytnik ekranu, bez ani jednej linii kodu więcej.
    element.title = zdanie.explanation;
    element.appendChild(zbudujPrzypisy(tekst.slice(start, koniec)));
    wynik.appendChild(element);
    pozycja = koniec;
  }

  if (pozycja < tekst.length) {
    wynik.appendChild(zbudujPrzypisy(tekst.slice(pozycja)));
  }
  return wynik;
}

/** Opis miejsca w źródle: numer strony dla PDF, adres dla strony www. */
function opiszMiejsce(zrodlo) {
  if (zrodlo.page_number !== null && zrodlo.page_number !== undefined) {
    return `s. ${zrodlo.page_number}`;
  }
  return zrodlo.location;
}

/** Zaokrągla podobieństwo do dwóch miejsc, jak w panelu diagnostycznym. */
function formatujPodobienstwo(wartosc) {
  return wartosc.toFixed(2);
}

/** Składa opis celu wskazania z przypisu albo z wiersza panelu. */
function zbudujCel(fragment, pozycja) {
  return {
    pozycja: pozycja,
    source_id: fragment.source_id,
    page_number:
      fragment.page_number === undefined ? null : fragment.page_number,
    start_char: fragment.start_char,
    end_char: fragment.end_char,
  };
}

/** Zamienia znaczniki [n] na klikalne indeksy górne, bezpiecznie dla HTML. */
function zbudujPrzypisy(tekst) {
  const fragment = document.createDocumentFragment();
  let pozycja = 0;
  let stykaSieZPrzypisem = false;
  WZORZEC_PRZYPISU.lastIndex = 0;
  let trafienie = WZORZEC_PRZYPISU.exec(tekst);
  while (trafienie !== null) {
    if (trafienie.index > pozycja) {
      fragment.appendChild(
        document.createTextNode(tekst.slice(pozycja, trafienie.index)),
      );
      stykaSieZPrzypisem = false;
    }
    if (stykaSieZPrzypisem) {
      // [1][2] bez separatora czytałoby się jak jeden numer 12.
      fragment.appendChild(document.createTextNode(","));
    }
    fragment.appendChild(document.createTextNode(LACZNIK));
    const indeks = document.createElement("sup");
    const odnosnik = document.createElement("button");
    odnosnik.type = "button";
    odnosnik.className = "przypis-odnosnik";
    odnosnik.dataset.pozycja = trafienie[1];
    odnosnik.textContent = trafienie[1];
    odnosnik.setAttribute("aria-label", `Pokaż źródło przypisu ${trafienie[1]}`);
    indeks.appendChild(odnosnik);
    fragment.appendChild(indeks);
    fragment.appendChild(document.createTextNode(LACZNIK));
    stykaSieZPrzypisem = true;
    pozycja = trafienie.index + trafienie[0].length;
    trafienie = WZORZEC_PRZYPISU.exec(tekst);
  }
  if (pozycja < tekst.length) {
    fragment.appendChild(document.createTextNode(tekst.slice(pozycja)));
  }
  return fragment;
}

/** Pokazuje stan weryfikacji nad przypisami.
 *
 * Milczy, gdy wszystkie zdania mają pokrycie — komunikat „wszystko się
 * zgadza" przy każdej odpowiedzi szybko przestaje cokolwiek znaczyć.
 * Odzywa się tylko wtedy, gdy jest o czym mówić: są zdania bez pokrycia
 * albo drugie przejście w ogóle się nie udało.
 */
function pokazStanWeryfikacji(ocena) {
  if (ocena === null || ocena === undefined) {
    el.weryfikacja.hidden = true;
    return;
  }

  if (ocena.error) {
    el.weryfikacja.textContent = `Nie udało się sprawdzić odpowiedzi: ${ocena.error}`;
    el.weryfikacja.hidden = false;
    return;
  }

  const bezPokrycia = ocena.sentences.filter(
    (zdanie) => zdanie.label !== "potwierdzone",
  ).length;

  if (bezPokrycia === 0) {
    el.weryfikacja.hidden = true;
    return;
  }

  // Po „z N" zawsze dopełniacz, niezależnie od liczby: „1 z 2 zdań".
  const wszystkie = ocena.sentences.length;
  el.weryfikacja.textContent =
    `${bezPokrycia} z ${wszystkie} zdań bez pełnego pokrycia w źródłach ` +
    `— podkreślone w odpowiedzi.`;
  el.weryfikacja.hidden = false;
}

/** Rysuje listę przypisów pod odpowiedzią; każdy przypis jest przyciskiem. */
function pokazPrzypisy(zrodla) {
  el.listaPrzypisow.replaceChildren();
  if (zrodla.length === 0) {
    el.blokPrzypisow.hidden = true;
    return;
  }
  for (const zrodlo of zrodla) {
    const pozycja = document.createElement("li");

    const przycisk = document.createElement("button");
    przycisk.type = "button";
    przycisk.className = "przypis";
    przycisk.dataset.pozycja = String(zrodlo.number);

    const numer = document.createElement("span");
    numer.className = "przypis__numer liczby";
    numer.textContent = String(zrodlo.number);

    const opis = document.createElement("span");
    opis.className = "przypis__zrodlo";
    opis.textContent = `${zrodlo.name}, ${opiszMiejsce(zrodlo)}`;

    przycisk.append(numer, opis);
    pozycja.appendChild(przycisk);
    el.listaPrzypisow.appendChild(pozycja);
  }
  el.blokPrzypisow.hidden = false;
}

/** Buduje wiersz panelu dla jednego pobranego fragmentu. */
function zbudujWierszFragmentu(fragment) {
  const przycisk = document.createElement("button");
  przycisk.type = "button";
  przycisk.className = fragment.cited ? "fragment fragment--cytowany" : "fragment";
  przycisk.dataset.pozycja = String(fragment.position);

  const naglowek = document.createElement("div");
  naglowek.className = "fragment__naglowek";

  const wynik = document.createElement("span");
  wynik.className = "fragment__wynik liczby";
  wynik.textContent = formatujPodobienstwo(fragment.similarity);

  const zrodlo = document.createElement("span");
  zrodlo.className = "fragment__zrodlo";
  zrodlo.textContent = `${fragment.name}, ${opiszMiejsce(fragment)}`;

  const stanCytowania = document.createElement("span");
  stanCytowania.className = "fragment__stan";
  stanCytowania.textContent = fragment.cited
    ? `przypis ${fragment.position}`
    : "nieużyty";

  naglowek.append(wynik, zrodlo, stanCytowania);

  const tekst = document.createElement("div");
  tekst.className = "fragment__tekst";
  tekst.textContent = fragment.text;

  przycisk.append(naglowek, tekst);
  return przycisk;
}

/** Rysuje panel ze wszystkimi pobranymi fragmentami. */
function pokazPanel(fragmenty) {
  el.listaFragmentow.replaceChildren();
  if (fragmenty.length === 0) {
    el.panel.hidden = true;
    el.panel.open = false;
    return;
  }

  const wszystkie = stan.zrodla.reduce((suma, z) => suma + z.chunk_count, 0);
  const wyniki = fragmenty
    .map((fragment) => formatujPodobienstwo(fragment.similarity))
    .join(" / ");

  el.panelPodsumowanie.replaceChildren();
  el.panelPodsumowanie.append(
    document.createTextNode("Wyszukiwanie"),
    (() => {
      const liczby = document.createElement("span");
      liczby.className = "panel__liczby liczby";
      liczby.textContent = `${fragmenty.length} z ${wszystkie} fragmentów · ${wyniki}`;
      return liczby;
    })(),
  );

  for (const fragment of fragmenty) {
    el.listaFragmentow.appendChild(zbudujWierszFragmentu(fragment));
  }
  el.panel.hidden = false;
}

/** Odświeża zaznaczenie przypisu i wiersza panelu po wskazaniu fragmentu. */
function zaznaczWybrany() {
  const wybrana = stan.wskazanie === null ? null : String(stan.wskazanie.pozycja);
  const pary = [
    [el.trescOdpowiedzi, "przypis-odnosnik--wybrany"],
    [el.listaPrzypisow, "przypis--wybrany"],
    [el.listaFragmentow, "fragment--wybrany"],
  ];
  for (const [pojemnik, klasa] of pary) {
    for (const element of pojemnik.querySelectorAll("[data-pozycja]")) {
      element.classList.toggle(klasa, element.dataset.pozycja === wybrana);
    }
  }
}

/** Składa treść strony, wyróżniając wskazany fragment. */
function zbudujTrescStrony(strona) {
  const cel = stan.wskazanie;
  const naTejStronie =
    cel !== null &&
    stan.dokument !== null &&
    stan.dokument.id === cel.source_id &&
    strona.page_number === cel.page_number;

  if (!naTejStronie) {
    return document.createTextNode(strona.text);
  }

  // Przesunięcia pochodzą z bazy, ale strona jest odtwarzana z fragmentów,
  // więc przycinamy je do jej faktycznej długości.
  const start = Math.max(0, Math.min(cel.start_char, strona.text.length));
  const koniec = Math.max(start, Math.min(cel.end_char, strona.text.length));

  const tresc = document.createDocumentFragment();
  if (start > 0) {
    tresc.appendChild(document.createTextNode(strona.text.slice(0, start)));
  }
  const znacznik = document.createElement("mark");
  znacznik.className = "podswietlenie";
  znacznik.textContent = strona.text.slice(start, koniec);
  tresc.appendChild(znacznik);
  if (koniec < strona.text.length) {
    tresc.appendChild(document.createTextNode(strona.text.slice(koniec)));
  }
  return tresc;
}

/** Rysuje widoczną stronę dokumentu w prawej kolumnie. */
function pokazStrone() {
  if (stan.dokument === null || stan.dokument.pages.length === 0) {
    el.naglowekStrony.textContent = "Brak otwartego dokumentu";
    el.trescStrony.textContent = "Dodaj źródło, aby zobaczyć jego treść.";
    el.trescStrony.classList.add("strona--pusta");
    el.numerStrony.textContent = "";
    el.licznikStron.textContent = "—";
    el.poprzednia.disabled = true;
    el.nastepna.disabled = true;
    return;
  }

  const strony = stan.dokument.pages;
  const strona = strony[stan.indeksStrony];
  el.naglowekStrony.textContent = stan.dokument.name;
  el.trescStrony.replaceChildren(zbudujTrescStrony(strona));
  el.trescStrony.classList.remove("strona--pusta");

  if (strona.page_number === null) {
    el.numerStrony.textContent = stan.dokument.location;
    el.licznikStron.textContent = "strona www";
  } else {
    el.numerStrony.textContent = `s. ${strona.page_number}`;
    el.licznikStron.textContent = `s. ${strona.page_number} / ${strony.length}`;
  }

  el.poprzednia.disabled = stan.indeksStrony === 0;
  el.nastepna.disabled = stan.indeksStrony >= strony.length - 1;
}

/** Przewija kolumnę dokumentu do podświetlonego fragmentu. */
function przewinDoPodswietlenia() {
  // Szukamy po klasie, nie po identyfikatorze: ten element powstaje
  // dopiero w czasie działania i nie ma go w pliku HTML.
  const znacznik = el.trescStrony.querySelector(".podswietlenie");
  if (znacznik !== null) {
    znacznik.scrollIntoView({ block: "center", behavior: "smooth" });
  }
}

/** Otwiera dokument o danym identyfikatorze na pierwszej stronie. */
async function otworzDokument(idZrodla) {
  if (!idZrodla) {
    stan.dokument = null;
    stan.indeksStrony = 0;
    pokazStrone();
    return;
  }
  try {
    stan.dokument = await pobierzJson(
      `/sources/${encodeURIComponent(idZrodla)}/document`,
    );
    stan.indeksStrony = 0;
    pokazStrone();
  } catch (wyjatek) {
    stan.dokument = null;
    pokazStrone();
    pokazBlad(`Nie udało się otworzyć dokumentu: ${wyjatek.message}`);
  }
}

/** Otwiera stronę ze wskazanym fragmentem, podświetla go i przewija do niego. */
async function wskazFragment(cel) {
  ukryjBlad();
  stan.wskazanie = cel;

  if (stan.dokument === null || stan.dokument.id !== cel.source_id) {
    el.wybor.value = cel.source_id;
    await otworzDokument(cel.source_id);
    if (stan.dokument === null) {
      return;
    }
  }

  const indeks = stan.dokument.pages.findIndex(
    (strona) => strona.page_number === cel.page_number,
  );
  stan.indeksStrony = indeks >= 0 ? indeks : 0;
  pokazStrone();
  zaznaczWybrany();
  przewinDoPodswietlenia();
}

/** Odnajduje pobrany fragment po numerze przypisu i wskazuje go w dokumencie. */
function wskazPoPozycji(pozycja) {
  const fragment = stan.fragmenty.find(
    (kandydat) => kandydat.position === pozycja,
  );
  if (fragment === undefined) {
    return;
  }
  wskazFragment(zbudujCel(fragment, pozycja));
}

/** Przesuwa widok o podaną liczbę stron, w granicach dokumentu. */
function przesunStrone(krok) {
  if (stan.dokument === null) {
    return;
  }
  const ostatnia = stan.dokument.pages.length - 1;
  const nowy = Math.min(Math.max(stan.indeksStrony + krok, 0), ostatnia);
  if (nowy !== stan.indeksStrony) {
    stan.indeksStrony = nowy;
    pokazStrone();
  }
}

/** Wypełnia pole wyboru dokumentów i licznik w pasku. */
function pokazListeZrodel() {
  el.wybor.replaceChildren();
  el.linkZrodel.textContent = `Źródła (${stan.zrodla.length})`;

  if (stan.zrodla.length === 0) {
    const pusty = document.createElement("option");
    pusty.value = "";
    pusty.textContent = "Brak źródeł";
    el.wybor.appendChild(pusty);
    el.wybor.disabled = true;
    return;
  }

  el.wybor.disabled = false;
  for (const zrodlo of stan.zrodla) {
    const pozycja = document.createElement("option");
    pozycja.value = zrodlo.id;
    pozycja.textContent = zrodlo.name;
    el.wybor.appendChild(pozycja);
  }
}

/** Pobiera listę źródeł i otwiera pierwsze z nich. */
async function wczytajZrodla() {
  try {
    // GET /sources zwraca listę źródeł bez opakowania w obiekt.
    stan.zrodla = await pobierzJson("/sources");
    pokazListeZrodel();
    if (stan.zrodla.length > 0) {
      el.wybor.value = stan.zrodla[0].id;
      await otworzDokument(stan.zrodla[0].id);
    } else {
      await otworzDokument("");
    }
  } catch (wyjatek) {
    pokazBlad(`Nie udało się wczytać źródeł: ${wyjatek.message}`);
  }
}

/** Przestawia interfejs w tryb oczekiwania na odpowiedź. */
function ustawOczekiwanie(czeka) {
  stan.wTrakcie = czeka;
  el.pole.disabled = czeka;
  el.wyslij.disabled = czeka;
}

/** Zadaje pytanie i pokazuje odpowiedź, przypisy oraz panel wyszukiwania. */
async function zadajPytanie(pytanie) {
  ukryjBlad();
  ustawOczekiwanie(true);

  stan.wskazanie = null;
  stan.fragmenty = [];
  el.podpowiedz.hidden = true;
  el.trescPytania.textContent = pytanie;
  el.blokPytania.hidden = false;
  el.trescOdpowiedzi.hidden = false;
  el.trescOdpowiedzi.classList.remove("odpowiedz--brak");
  el.trescOdpowiedzi.textContent = "Szukam w źródłach…";
  el.weryfikacja.hidden = true;
  el.blokPrzypisow.hidden = true;
  el.panel.hidden = true;
  pokazStrone();

  try {
    const dane = await pobierzJson("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: pytanie }),
    });
    stan.fragmenty = dane.fragments;
    el.trescOdpowiedzi.replaceChildren(
      zbudujOdpowiedz(dane.answer, dane.verification),
    );
    if (!dane.has_answer) {
      el.trescOdpowiedzi.classList.add("odpowiedz--brak");
    }
    pokazStanWeryfikacji(dane.verification);
    pokazPrzypisy(dane.sources);
    pokazPanel(dane.fragments);
  } catch (wyjatek) {
    el.trescOdpowiedzi.hidden = true;
    pokazBlad(`Nie udało się uzyskać odpowiedzi: ${wyjatek.message}`);
  } finally {
    ustawOczekiwanie(false);
  }
}

/** Wyciąga numer przypisu z klikniętego elementu, jeśli to przycisk. */
function odczytajPozycje(zdarzenie) {
  const przycisk = zdarzenie.target.closest("[data-pozycja]");
  return przycisk === null ? null : Number(przycisk.dataset.pozycja);
}

el.formularz.addEventListener("submit", (zdarzenie) => {
  zdarzenie.preventDefault();
  const pytanie = el.pole.value.trim();
  if (pytanie === "" || stan.wTrakcie) {
    return;
  }
  el.pole.value = "";
  zadajPytanie(pytanie);
});

for (const pojemnik of [
  el.trescOdpowiedzi,
  el.listaPrzypisow,
  el.listaFragmentow,
]) {
  pojemnik.addEventListener("click", (zdarzenie) => {
    const pozycja = odczytajPozycje(zdarzenie);
    if (pozycja !== null) {
      wskazPoPozycji(pozycja);
    }
  });
}

el.wybor.addEventListener("change", () => {
  ukryjBlad();
  otworzDokument(el.wybor.value);
});

el.poprzednia.addEventListener("click", () => przesunStrone(-1));
el.nastepna.addEventListener("click", () => przesunStrone(1));

document.addEventListener("keydown", (zdarzenie) => {
  if (zdarzenie.target === el.pole || zdarzenie.target === el.wybor) {
    return;
  }
  if (zdarzenie.key === "ArrowLeft") {
    przesunStrone(-1);
  } else if (zdarzenie.key === "ArrowRight") {
    przesunStrone(1);
  }
});

wczytajZrodla();

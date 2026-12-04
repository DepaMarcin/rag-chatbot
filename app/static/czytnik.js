/* Czytnik: lewa kolumna z pytaniem i odpowiedzią, prawa z treścią źródła.
 * Etap 5 pokazuje odpowiedź z przypisami i pozwala przeglądać strony.
 * Przewijanie do podświetlonego akapitu po kliknięciu przypisu należy
 * do etapu 6 (SPEC sekcja 5) i tu świadomie nie występuje.
 */
"use strict";

const WZORZEC_PRZYPISU = /\[(\d{1,3})\]/g;

/** Stan ekranu: lista źródeł, otwarty dokument i numer widocznej strony. */
const stan = {
  zrodla: [],
  dokument: null,
  indeksStrony: 0,
  wTrakcie: false,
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
  blokPrzypisow: document.getElementById("blok-przypisow"),
  listaPrzypisow: document.getElementById("lista-przypisow"),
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

/** Zamienia znaczniki [n] na indeksy górne, bezpiecznie dla HTML. */
function zbudujOdpowiedz(tekst) {
  const fragment = document.createDocumentFragment();
  let pozycja = 0;
  WZORZEC_PRZYPISU.lastIndex = 0;
  let trafienie = WZORZEC_PRZYPISU.exec(tekst);
  while (trafienie !== null) {
    if (trafienie.index > pozycja) {
      fragment.appendChild(
        document.createTextNode(tekst.slice(pozycja, trafienie.index)),
      );
    }
    const poprzedni = fragment.lastChild;
    if (poprzedni !== null && poprzedni.nodeName === "SUP") {
      // [1][2] bez separatora czytaloby sie jak jeden numer 12.
      fragment.appendChild(document.createTextNode(","));
    }
    const indeks = document.createElement("sup");
    indeks.textContent = trafienie[1];
    fragment.appendChild(indeks);
    pozycja = trafienie.index + trafienie[0].length;
    trafienie = WZORZEC_PRZYPISU.exec(tekst);
  }
  if (pozycja < tekst.length) {
    fragment.appendChild(document.createTextNode(tekst.slice(pozycja)));
  }
  return fragment;
}

/** Opis miejsca w źródle: numer strony dla PDF, adres dla strony www. */
function opiszMiejsce(zrodlo) {
  if (zrodlo.page_number !== null && zrodlo.page_number !== undefined) {
    return `s. ${zrodlo.page_number}`;
  }
  return zrodlo.location;
}

/** Rysuje listę przypisów pod odpowiedzią. */
function pokazPrzypisy(zrodla) {
  el.listaPrzypisow.replaceChildren();
  if (zrodla.length === 0) {
    el.blokPrzypisow.hidden = true;
    return;
  }
  for (const zrodlo of zrodla) {
    const pozycja = document.createElement("li");
    pozycja.className = "przypis";

    const numer = document.createElement("span");
    numer.className = "przypis__numer liczby";
    numer.textContent = String(zrodlo.number);

    const opis = document.createElement("span");
    opis.className = "przypis__zrodlo";
    opis.textContent = `${zrodlo.name}, ${opiszMiejsce(zrodlo)}`;

    pozycja.append(numer, opis);
    el.listaPrzypisow.appendChild(pozycja);
  }
  el.blokPrzypisow.hidden = false;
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
  el.trescStrony.textContent = strona.text;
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
  el.trescStrony.scrollTop = 0;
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

/** Zadaje pytanie i pokazuje odpowiedź wraz z przypisami. */
async function zadajPytanie(pytanie) {
  ukryjBlad();
  ustawOczekiwanie(true);

  el.podpowiedz.hidden = true;
  el.trescPytania.textContent = pytanie;
  el.blokPytania.hidden = false;
  el.trescOdpowiedzi.hidden = false;
  el.trescOdpowiedzi.classList.remove("odpowiedz--brak");
  el.trescOdpowiedzi.textContent = "Szukam w źródłach…";
  el.blokPrzypisow.hidden = true;

  try {
    const dane = await pobierzJson("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: pytanie }),
    });
    el.trescOdpowiedzi.replaceChildren(zbudujOdpowiedz(dane.answer));
    if (!dane.has_answer) {
      el.trescOdpowiedzi.classList.add("odpowiedz--brak");
    }
    pokazPrzypisy(dane.sources);
  } catch (wyjatek) {
    el.trescOdpowiedzi.hidden = true;
    pokazBlad(`Nie udało się uzyskać odpowiedzi: ${wyjatek.message}`);
  } finally {
    ustawOczekiwanie(false);
  }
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

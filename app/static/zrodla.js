/* Ekran źródeł: dodawanie plików PDF i stron www, lista źródeł w bazie
 * oraz usuwanie pojedynczego źródła wraz z jego fragmentami.
 */
"use strict";

/** Stan ekranu: aktualna lista źródeł i blokada na czas żądania. */
const stan = {
  zrodla: [],
  wTrakcie: false,
};

const el = {
  obszar: document.getElementById("obszar-dodawania"),
  wybierzPlik: document.getElementById("wybierz-plik"),
  polePliku: document.getElementById("pole-pliku"),
  formularzAdresu: document.getElementById("formularz-adresu"),
  poleAdresu: document.getElementById("pole-adresu"),
  dodajAdres: document.getElementById("dodaj-adres"),
  komunikat: document.getElementById("komunikat"),
  naglowekListy: document.getElementById("naglowek-listy"),
  lista: document.getElementById("lista-zrodel"),
  licznikFragmentow: document.getElementById("licznik-fragmentow"),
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

/** Pokazuje komunikat; `blad` decyduje o kolorze ramki. */
function pokazKomunikat(tekst, blad = true) {
  el.komunikat.textContent = tekst;
  el.komunikat.classList.toggle("blad--informacja", !blad);
  el.komunikat.hidden = false;
}

/** Ukrywa komunikat. */
function ukryjKomunikat() {
  el.komunikat.hidden = true;
  el.komunikat.textContent = "";
}

/** Nazwa typu źródła w języku polskim. */
function nazwijTyp(typ) {
  return typ === "pdf" ? "PDF" : "Strona www";
}

/** Odmiana słowa „fragment” dla podanej liczby. */
function odmienFragmenty(liczba) {
  if (liczba === 1) {
    return "fragment";
  }
  const dziesiatki = liczba % 100;
  const jednosci = liczba % 10;
  if (jednosci >= 2 && jednosci <= 4 && (dziesiatki < 12 || dziesiatki > 14)) {
    return "fragmenty";
  }
  return "fragmentów";
}

/** Tworzy wiersz listy dla jednego źródła. */
function zbudujWiersz(zrodlo) {
  const wiersz = document.createElement("div");
  wiersz.className = "zrodlo";
  wiersz.dataset.id = zrodlo.id;

  const opis = document.createElement("div");
  opis.className = "zrodlo__opis";

  const nazwa = document.createElement("div");
  nazwa.className = "zrodlo__nazwa";
  nazwa.textContent = zrodlo.name;

  const meta = document.createElement("div");
  meta.className = "zrodlo__meta";
  meta.textContent = `${nazwijTyp(zrodlo.type)} · ${zrodlo.location}`;

  opis.append(nazwa, meta);

  const fragmenty = document.createElement("div");
  fragmenty.className = "zrodlo__fragmenty liczby";
  fragmenty.textContent = String(zrodlo.chunk_count);

  const usun = document.createElement("button");
  usun.type = "button";
  usun.className = "ikona-przycisk";
  usun.dataset.usun = zrodlo.id;
  usun.setAttribute("aria-label", `Usuń źródło ${zrodlo.name}`);
  usun.innerHTML =
    '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" ' +
    'stroke="currentColor" stroke-width="2" aria-hidden="true">' +
    '<path d="M6 6l12 12M18 6L6 18"/></svg>';

  wiersz.append(opis, fragmenty, usun);
  return wiersz;
}

/** Rysuje listę źródeł i liczniki. */
function pokazListe() {
  el.lista.replaceChildren();
  el.naglowekListy.textContent = `W bazie — ${stan.zrodla.length}`;

  const razem = stan.zrodla.reduce((suma, z) => suma + z.chunk_count, 0);
  el.licznikFragmentow.textContent =
    razem === 0 ? "" : `${razem} ${odmienFragmenty(razem)} w bazie`;

  if (stan.zrodla.length === 0) {
    const pusto = document.createElement("p");
    pusto.className = "wprowadzenie";
    pusto.textContent = "Baza jest pusta. Dodaj pierwszy plik PDF albo adres strony.";
    el.lista.appendChild(pusto);
    return;
  }

  for (const zrodlo of stan.zrodla) {
    el.lista.appendChild(zbudujWiersz(zrodlo));
  }
}

/** Pobiera listę źródeł z API. */
async function wczytajZrodla() {
  try {
    // GET /sources zwraca listę źródeł bez opakowania w obiekt.
    stan.zrodla = await pobierzJson("/sources");
    pokazListe();
  } catch (wyjatek) {
    pokazKomunikat(`Nie udało się wczytać źródeł: ${wyjatek.message}`);
  }
}

/** Blokuje formularze na czas żądania. */
function ustawOczekiwanie(czeka) {
  stan.wTrakcie = czeka;
  el.wybierzPlik.disabled = czeka;
  el.dodajAdres.disabled = czeka;
  el.poleAdresu.disabled = czeka;
}

/** Wysyła jeden plik PDF do API i odświeża listę. */
async function dodajPlik(plik) {
  const dane = new FormData();
  dane.append("file", plik, plik.name);
  const zrodlo = await pobierzJson("/sources/pdf", {
    method: "POST",
    body: dane,
  });
  return zrodlo;
}

/** Dodaje kolejno wszystkie wybrane pliki PDF. */
async function dodajPliki(pliki) {
  if (stan.wTrakcie || pliki.length === 0) {
    return;
  }
  ukryjKomunikat();
  ustawOczekiwanie(true);
  const dodane = [];
  const bledy = [];

  for (const plik of pliki) {
    try {
      const zrodlo = await dodajPlik(plik);
      dodane.push(`${zrodlo.name} (${zrodlo.chunk_count} ${odmienFragmenty(zrodlo.chunk_count)})`);
    } catch (wyjatek) {
      bledy.push(`${plik.name}: ${wyjatek.message}`);
    }
  }

  ustawOczekiwanie(false);
  await wczytajZrodla();

  if (bledy.length > 0) {
    pokazKomunikat(bledy.join("\n"));
  } else if (dodane.length > 0) {
    pokazKomunikat(`Dodano: ${dodane.join(", ")}`, false);
  }
}

/** Dodaje stronę www z pola adresu. */
async function dodajAdres(adres) {
  if (stan.wTrakcie) {
    return;
  }
  ukryjKomunikat();
  ustawOczekiwanie(true);
  try {
    const zrodlo = await pobierzJson("/sources/url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: adres }),
    });
    el.poleAdresu.value = "";
    pokazKomunikat(
      `Dodano: ${zrodlo.name} (${zrodlo.chunk_count} ${odmienFragmenty(zrodlo.chunk_count)})`,
      false,
    );
  } catch (wyjatek) {
    pokazKomunikat(`Nie udało się dodać strony: ${wyjatek.message}`);
  } finally {
    ustawOczekiwanie(false);
    await wczytajZrodla();
  }
}

/** Usuwa źródło po potwierdzeniu. */
async function usunZrodlo(idZrodla) {
  const zrodlo = stan.zrodla.find((z) => z.id === idZrodla);
  if (zrodlo === undefined) {
    return;
  }
  const pytanie =
    `Usunąć źródło „${zrodlo.name}” i jego ${zrodlo.chunk_count} ` +
    `${odmienFragmenty(zrodlo.chunk_count)} z bazy?`;
  if (!window.confirm(pytanie)) {
    return;
  }
  ukryjKomunikat();
  try {
    await pobierzJson(`/sources/${encodeURIComponent(idZrodla)}`, {
      method: "DELETE",
    });
    pokazKomunikat(`Usunięto: ${zrodlo.name}`, false);
  } catch (wyjatek) {
    pokazKomunikat(`Nie udało się usunąć źródła: ${wyjatek.message}`);
  }
  await wczytajZrodla();
}

/** Wybiera z listy plików tylko te o rozszerzeniu PDF. */
function tylkoPdf(pliki) {
  return Array.from(pliki).filter((plik) =>
    plik.name.toLowerCase().endsWith(".pdf"),
  );
}

el.wybierzPlik.addEventListener("click", () => el.polePliku.click());

el.polePliku.addEventListener("change", () => {
  const pliki = tylkoPdf(el.polePliku.files);
  el.polePliku.value = "";
  dodajPliki(pliki);
});

el.formularzAdresu.addEventListener("submit", (zdarzenie) => {
  zdarzenie.preventDefault();
  const adres = el.poleAdresu.value.trim();
  if (adres !== "") {
    dodajAdres(adres);
  }
});

for (const nazwa of ["dragenter", "dragover"]) {
  el.obszar.addEventListener(nazwa, (zdarzenie) => {
    zdarzenie.preventDefault();
    el.obszar.classList.add("dodawanie--upuszczanie");
  });
}

for (const nazwa of ["dragleave", "dragend"]) {
  el.obszar.addEventListener(nazwa, () => {
    el.obszar.classList.remove("dodawanie--upuszczanie");
  });
}

el.obszar.addEventListener("drop", (zdarzenie) => {
  zdarzenie.preventDefault();
  el.obszar.classList.remove("dodawanie--upuszczanie");
  const pliki = tylkoPdf(zdarzenie.dataTransfer.files);
  if (pliki.length === 0) {
    pokazKomunikat("Upuszczone pliki nie są plikami PDF.");
    return;
  }
  dodajPliki(pliki);
});

el.lista.addEventListener("click", (zdarzenie) => {
  const przycisk = zdarzenie.target.closest("[data-usun]");
  if (przycisk !== null) {
    usunZrodlo(przycisk.dataset.usun);
  }
});

wczytajZrodla();

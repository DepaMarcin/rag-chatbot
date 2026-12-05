/* Panel jakości: ostatni przebieg zestawu testowego w szczegółach
 * i poprzednie wyniki razem z parametrami, przy których je uzyskano
 * (SPEC sekcja 6, Etap 8).
 *
 * Ekran tylko czyta. Uruchomienie zestawu to minuty pracy i rachunek
 * za API, więc zostaje w skrypcie `scripts/ewaluacja.py` — przycisk
 * „policz teraz” w przeglądarce byłby pułapką.
 */
"use strict";

/** Stan ekranu: wszystkie wczytane przebiegi, od najnowszego. */
const stan = {
  przebiegi: [],
};

const el = {
  komunikat: document.getElementById("komunikat"),
  licznikPrzebiegow: document.getElementById("licznik-przebiegow"),
  ostatni: document.getElementById("ostatni"),
  czasOstatniego: document.getElementById("czas-ostatniego"),
  miaryOstatniego: document.getElementById("miary-ostatniego"),
  parametryOstatniego: document.getElementById("parametry-ostatniego"),
  listaPytan: document.getElementById("lista-pytan"),
  poprzednie: document.getElementById("poprzednie"),
  wierszePrzebiegow: document.getElementById("wiersze-przebiegow"),
};

/** Pobiera JSON i zamienia błąd HTTP na wyjątek z komunikatem z API. */
async function pobierzJson(adres) {
  const odpowiedz = await fetch(adres);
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

/** Odmiana słowa „przebieg” dla podanej liczby. */
function odmienPrzebiegi(liczba) {
  if (liczba === 1) {
    return "przebieg";
  }
  const dziesiatki = liczba % 100;
  const jednosci = liczba % 10;
  if (jednosci >= 2 && jednosci <= 4 && (dziesiatki < 12 || dziesiatki > 14)) {
    return "przebiegi";
  }
  return "przebiegów";
}

/** Zamienia udział 0–1 na procent z jednym miejscem po przecinku. */
function procent(udzial) {
  const liczba = Number(udzial) || 0;
  return `${(liczba * 100).toFixed(1).replace(".", ",")}%`;
}

/** Skraca znacznik czasu ISO do postaci „2026-12-05 18:42”. */
function skrocCzas(znacznik) {
  const tekst = String(znacznik || "");
  const dopasowanie = tekst.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/);
  return dopasowanie ? `${dopasowanie[1]} ${dopasowanie[2]}` : tekst;
}

/** Tworzy element z klasą i tekstem. */
function zbudujElement(znacznik, klasa, tekst) {
  const element = document.createElement(znacznik);
  element.className = klasa;
  if (tekst !== undefined) {
    element.textContent = tekst;
  }
  return element;
}

/** Jedna kafelka miary: duża liczba i podpis. */
function zbudujMiare(podpis, wartosc, uzupelnienie) {
  const kafelek = zbudujElement("div", "miara");
  kafelek.append(zbudujElement("div", "miara__wartosc liczby", wartosc));
  kafelek.append(zbudujElement("div", "miara__podpis", podpis));
  if (uzupelnienie) {
    kafelek.append(zbudujElement("div", "miara__dopisek", uzupelnienie));
  }
  return kafelek;
}

/** Wstawia kafelki z miarami ostatniego przebiegu. */
function pokazMiary(przebieg) {
  el.miaryOstatniego.replaceChildren(
    zbudujMiare(
      "Odpowiedzi poprawnych",
      procent(przebieg.accuracy),
      `${przebieg.questions} ${odmienPytania(przebieg.questions)} w zestawie`
    ),
    zbudujMiare(
      "Zdań potwierdzonych w źródłach",
      procent(przebieg.supported_share),
      `ocenionych zdań: ${przebieg.sentences}`
    ),
    zbudujMiare(
      "Pytań z trafionym fragmentem",
      procent(przebieg.retrieval_hit),
      "liczone tam, gdzie odpowiedź istnieje"
    ),
    zbudujMiare(
      "Pytań z błędem",
      String(przebieg.errors),
      przebieg.errors ? "zobacz listę niżej" : "wszystkie policzone"
    )
  );
}

/** Odmiana słowa „pytanie” dla podanej liczby. */
function odmienPytania(liczba) {
  if (liczba === 1) {
    return "pytanie";
  }
  const dziesiatki = liczba % 100;
  const jednosci = liczba % 10;
  if (jednosci >= 2 && jednosci <= 4 && (dziesiatki < 12 || dziesiatki > 14)) {
    return "pytania";
  }
  return "pytań";
}

/** Wstawia listę parametrów przebiegu. */
function pokazParametry(parametry) {
  const opisy = [
    ["Wielkość fragmentu", `${parametry.chunk_size} znaków`],
    ["Zakładka", `${parametry.chunk_overlap} znaków`],
    ["Pobierane wyniki", String(parametry.top_k)],
    ["Model embeddingów", parametry.embedding_model],
    ["Model odpowiedzi", parametry.chat_model],
    ["Model weryfikacji i oceny", parametry.verify_model],
  ];

  const elementy = [];
  for (const [nazwa, wartosc] of opisy) {
    elementy.push(zbudujElement("dt", "parametry__nazwa", nazwa));
    elementy.push(zbudujElement("dd", "parametry__wartosc", wartosc));
  }
  el.parametryOstatniego.replaceChildren(...elementy);
}

/** Buduje wiersz jednego pytania z ostatniego przebiegu. */
function zbudujWierszPytania(wynik) {
  const wiersz = zbudujElement("div", "pytanie-testowe");

  const opis = zbudujElement("div", "pytanie-testowe__opis");
  opis.append(zbudujElement("div", "pytanie-testowe__tresc", wynik.question));
  opis.append(
    zbudujElement("div", "pytanie-testowe__odpowiedz", wynik.answer || "—")
  );
  const uzasadnienie = wynik.error
    ? `Błąd: ${wynik.error}`
    : wynik.judge_explanation;
  if (uzasadnienie) {
    opis.append(zbudujElement("div", "pytanie-testowe__uwaga", uzasadnienie));
  }
  if (wynik.retrieved && wynik.retrieved.length) {
    opis.append(
      zbudujElement(
        "div",
        "pytanie-testowe__fragmenty",
        `Pobrane: ${wynik.retrieved.join(" · ")}`
      )
    );
  }
  wiersz.append(opis);

  const ocena = zbudujElement("div", "pytanie-testowe__ocena");
  if (wynik.error) {
    ocena.append(zbudujElement("span", "znacznik znacznik--blad", "błąd"));
  } else if (wynik.correct) {
    ocena.append(zbudujElement("span", "znacznik znacznik--zgodne", "poprawna"));
  } else {
    ocena.append(zbudujElement("span", "znacznik znacznik--niezgodne", "błędna"));
  }
  if (!wynik.error && wynik.should_answer && !wynik.retrieval_hit) {
    ocena.append(
      zbudujElement("span", "znacznik znacznik--pudlo", "fragment nietrafiony")
    );
  }
  wiersz.append(ocena);

  return wiersz;
}

/** Pokazuje ostatni przebieg: miary, parametry i wyniki pytań. */
function pokazOstatni(przebieg) {
  el.czasOstatniego.textContent = skrocCzas(przebieg.timestamp);
  pokazMiary(przebieg);
  pokazParametry(przebieg.parameters);
  el.listaPytan.replaceChildren(
    ...(przebieg.results || []).map(zbudujWierszPytania)
  );
  el.ostatni.hidden = false;
}

/** Buduje komórkę tabeli przebiegów. */
function zbudujKomorke(tekst, liczbowa) {
  const komorka = document.createElement("td");
  komorka.textContent = tekst;
  if (liczbowa) {
    komorka.className = "kolumna-liczby liczby";
  }
  return komorka;
}

/** Buduje wiersz tabeli z jednym przebiegiem. */
function zbudujWierszPrzebiegu(przebieg, najnowszy) {
  const wiersz = document.createElement("tr");
  if (najnowszy) {
    wiersz.className = "wiersz-najnowszy";
  }
  const parametry = przebieg.parameters;
  wiersz.append(zbudujKomorke(skrocCzas(przebieg.timestamp), true));
  wiersz.append(zbudujKomorke(procent(przebieg.accuracy), true));
  wiersz.append(zbudujKomorke(procent(przebieg.supported_share), true));
  wiersz.append(zbudujKomorke(procent(przebieg.retrieval_hit), true));
  wiersz.append(zbudujKomorke(String(parametry.chunk_size), true));
  wiersz.append(zbudujKomorke(String(parametry.chunk_overlap), true));
  wiersz.append(zbudujKomorke(String(parametry.top_k), true));
  wiersz.append(zbudujKomorke(parametry.embedding_model, false));
  return wiersz;
}

/** Pokazuje tabelę wszystkich przebiegów. */
function pokazHistorie(przebiegi) {
  el.wierszePrzebiegow.replaceChildren(
    ...przebiegi.map((przebieg, indeks) =>
      zbudujWierszPrzebiegu(przebieg, indeks === 0)
    )
  );
  el.poprzednie.hidden = false;
}

/** Wczytuje przebiegi i składa cały ekran. */
async function wczytaj() {
  try {
    stan.przebiegi = await pobierzJson("/evaluation/runs");
  } catch (wyjatek) {
    pokazKomunikat(`Nie udało się wczytać wyników: ${wyjatek.message}`);
    return;
  }

  const liczba = stan.przebiegi.length;
  el.licznikPrzebiegow.textContent = `${liczba} ${odmienPrzebiegi(liczba)}`;

  if (!liczba) {
    pokazKomunikat(
      "Nie ma jeszcze żadnego przebiegu. Uruchom: python scripts/ewaluacja.py",
      false
    );
    return;
  }

  pokazOstatni(stan.przebiegi[0]);
  pokazHistorie(stan.przebiegi);
}

wczytaj();

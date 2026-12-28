// 20.2.5: falsche Antworten, zwei Haenger und das Lesen von Seiten -- je Fund mindestens eine Frage.
import assert from "node:assert/strict";
import { test } from "node:test";

import { adressProblem, htmlLesen, robotsErlaubt, robotsRegeln, seiteAbrufen, zielProblem }
  from "../src/abruf.js";
import { festeAntwort, folgefrageAufloesen, rechneGanz, waehrungenIn } from "../src/antworten.js";
import { antworte, pruefAuftrag, urteilLesen } from "../src/ki.js";
import { datumAntwort } from "../src/mehr.js";
import { ohneZeit, tageAus, VORBEI } from "../src/tage.js";

const JETZT = new Date("2026-11-19T13:30:00Z");          // Donnerstag, 14:30 in Berlin
const TAG = 86400000;
const json = (daten, status = 200) => new Response(JSON.stringify(daten), { status });
const KURSE = { EUR: 1, USD: 1.1, GBP: 0.85, JPY: 160, NZD: 1.8, SGD: 1.45, ISK: 150, DKK: 7.46 };

/** Nachgestellte Dienste: jeder Ort ist bekannt, 20 Grad und mehr, alle Kurse der Tabelle. */
function dienste(jetzt = JETZT, anfragen = []) {
  return async (adresse) => {
    const url = new URL(String(adresse));
    anfragen.push(url.toString());
    if (/geocoding/.test(url.host)) {
      return json({ results: [{ name: url.searchParams.get("name"), latitude: 50, longitude: 7,
        timezone: "Europe/Berlin" }] });
    }
    if (/open-meteo/.test(url.host)) {
      const tage = [...Array(7).keys()].map((i) => new Date(jetzt.getTime() + i * TAG).toISOString()
        .slice(0, 10));
      return json({ current: { temperature_2m: 15.5, apparent_temperature: 14, weather_code: 3,
        wind_speed_10m: 9 }, daily: { time: tage, weather_code: Array(7).fill(3),
        temperature_2m_max: tage.map((_, i) => 20 + i), temperature_2m_min: tage.map((_, i) => 10 + i),
        precipitation_probability_max: tage.map((_, i) => 10 * i),
        sunrise: tage.map((t, i) => `${t}T07:5${i}`), sunset: tage.map((t, i) => `${t}T16:3${i}`) } });
    }
    if (/frankfurter/.test(url.host)) {
      const von = url.searchParams.get("base"), nach = url.searchParams.get("symbols");
      return KURSE[von] && KURSE[nach] ? json({ date: "2026-11-18",
        rates: { [nach]: KURSE[nach] / KURSE[von] } }) : json({}, 404);
    }
    if (/tagesschau/.test(url.host)) {
      const eine = [{ title: url.searchParams.get("searchText") || "Allgemein" }];
      return json({ news: eine, searchResults: eine });
    }
    if (/nager/.test(url.host)) {
      const jahr = /\/(\d{4})\//.exec(url.pathname)[1];
      return json([["01-01", "Neujahr", "New Year's Day"], ["05-01", "Tag der Arbeit", "Labour Day"],
        ["12-25", "Erster Weihnachtstag", "Christmas Day"],
        ["12-26", "Zweiter Weihnachtstag", "St. Stephen's Day"]].map(([tag, localName, name]) => (
        { date: `${jahr}-${tag}`, localName, name, global: true })));
    }
    if (/mymemory/.test(url.host)) {
      return json({ responseStatus: 200,
        responseData: { translatedText: `[${url.searchParams.get("langpair")}]` } });
    }
    return json({}, 404);
  };
}

const frage = (text, sprache = "de", mehr = {}) => festeAntwort(text, { sprache, jetzt: JETZT,
  zeitzone: "Europe/Berlin", holen: dienste(mehr.jetzt), ...mehr });
const antwort = async (...a) => (await frage(...a))?.text ?? "";

function tabelle(name, zeilen, sprache = "de") {
  for (const [text, muster, nie] of zeilen) {
    test(`${name}: ${text}`, async () => {
      const gesagt = await antwort(text, sprache);
      if (muster) assert.match(gesagt, muster);
      if (nie) assert.doesNotMatch(gesagt, nie);
    });
  }
}

// -- Rechnen, Prozente, Einheiten ----------------------------------------------------------
tabelle("Rabatt zieht ab", [["80 Euro mit 25% Rabatt", /\*\*60\*\*/],
  ["80 Euro mit 10 % Aufschlag", /\*\*88\*\*/], ["200 plus 19 %", /\*\*238\*\*/],
  ["200 € minus 25 Prozent", /\*\*150\*\*/]]);
tabelle("Vorzeichen und Potenz", [["Was ist -5^2?", /\*\*-25\*\*/], ["(-5)^2", /\*\*25\*\*/],
  ["3 - 2^2", /\*\*-1\*\*/], ["2^-1", /\*\*0,5\*\*/], ["2 * -3", /\*\*-6\*\*/]]);
tabelle("Punkt als Tausender nur, wo er einer ist", [["0.125 * 8", /\*\*1\*\*/],
  ["50 % von 0.250", /\*\*0,125\*\*/], ["0.250 kg in g", /\*\*250 g\*\*/],
  ["1.000 + 1", /\*\*1\.001\*\*/], ["15 % von 1.000.000", /\*\*150\.000\*\*/],
  ["1.234.567 + 1", /\*\*1\.234\.568\*\*/]]);
tabelle("Englische Zahlen", [["What is 1.125 * 2?", /\*\*2\.25\*\*/],
  ["5.125 miles in km", /\*\*8\.248 km\*\*/], ["What is 1,500 + 500?", /\*\*2,000\*\*/]], "en");
tabelle("Die Zahl der Frage bleibt ganz", [["0,125 l in ml", /0,125 l sind \*\*125 ml\*\*/],
  ["37,456 Grad Celsius in Fahrenheit", /^37,456 °C/]]);
tabelle("Redewendungen sind keine Rechnung", [["Was ist 9/11?", /^$/], ["Was ist 08/15?", /^$/]]);

test("Riesige Potenzen: keine Megabytes, kein Haenger", async () => {
  const start = performance.now();
  assert.equal(rechneGanz("(9^4096)^4096"), null);
  assert.equal(rechneGanz("9^4096"), null);
  const rest = await antwort("(9^4096)^400");
  assert.ok(rest.length < 5000, `Antwort mit ${rest.length} Zeichen`);
  assert.equal(rechneGanz("2^100"), 2n ** 100n);
  assert.ok(performance.now() - start < 1000);
});

// -- Datum -----------------------------------------------------------------------------------
tabelle("Kalenderwochen eines Jahres", [["Wie viele Kalenderwochen hat 2026?", /\*\*53 Kalenderwochen/],
  ["Wie viele Kalenderwochen hat 2027?", /\*\*52 Kalenderwochen/],
  ["Welche Kalenderwoche haben wir?", /Kalenderwoche 47/]]);
tabelle("Tage zwischen zwei Tagen", [
  ["Wie viele Tage liegen zwischen Weihnachten und Silvester?", /\*\*7 Tage\*\*/],
  ["Wie viele Tage sind es vom 10. Januar bis zum 15. März 2027?", /\*\*64 Tage\*\*/],
  ["Wie viele Tage liegen zwischen dem 20.12. und dem 5.1.?", /\*\*16 Tage\*\*/]]);
tabelle("Das Datum eines Anlasses", [["Welches Datum ist Valentinstag?", /14\. Februar 2027/],
  ["Welches Datum ist heute?", /19\. November 2026/], ["Welcher Tag ist heute in Berlin?", /Donnerstag/],
  ["Kannst du mir bitte sagen, welches Datum wir heute haben?", /19\. November 2026/]]);
tabelle("Das Datum eines Anlasses", [["What date is Christmas?", /25 December 2026/],
  ["What day is garbage day?", /^$/], ["What day is it?", /19 November 2026/]], "en");

test("Nach Mitternacht zaehlt der Tag am Ort, nicht der in UTC", async () => {
  const jetzt = new Date("2026-12-24T23:30:00Z");       // in Berlin schon der 25.
  const k = { jetzt, holen: dienste(jetzt) };
  assert.match(await antwort("Ist heute ein Feiertag?", "de", k), /^Ja! Heute ist \*\*Erster/);
  assert.match(await antwort("Wie viele Tage sind es bis Silvester?", "de", k), /\*\*6 Tage\*\*/);
  assert.match(datumAntwort("Welches Datum war vor 100 Tagen?", "de", jetzt, "Europe/Berlin").text,
    /16\. September 2026/);
});

test("Am Abend vor der Zeitumstellung ist morgen der naechste Tag", async () => {
  const vorher = { jetzt: new Date("2026-03-28T22:30:00Z") };   // Samstag, 23:30 in Berlin
  assert.match(await antwort("Welches Datum ist morgen?", "de", vorher), /Sonntag, 29\. März 2026/);
  const nachher = { jetzt: new Date("2026-10-25T22:30:00Z") };  // Sonntag, 23:30 in Berlin
  assert.match(await antwort("Welches Datum war gestern?", "de", nachher), /Samstag, 24\. Oktober/);
});

// -- Tippfehler und Befinden -----------------------------------------------------------------
for (const text of ["Wie weit ist der Mond entfernt?", "Wie weit ist es nach Berlin?",
  "Wann ist der erste Ferientag?", "Wie geht es weiter?", "Training für Anfänger",
  "Wer ist der Erste im Osten?"]) {
  test(`Echte Woerter sind keine Tippfehler: ${text}`, async () => {
    assert.equal(await frage(text), null);
  });
}
tabelle("Tippfehler gehen weiter", [["wetetr in köln", /15,5 °C/], ["nachrichen", /Allgemein/],
  ["hallp", /\p{L}/u]]);
tabelle("Befinden: nur ganze Woerter", [["Ich bin Krankenschwester", /^$/], ["Ich bin illegal hier", /^$/],
  ["Ich bin unglücklich", /tut mir leid/], ["Ich bin krank", /Gute Besserung/]]);
tabelle("Befinden: nur ganze Woerter", [["I am Bill", /^$/], ["I'm still waiting", /^$/],
  ["I'm unhappy", /sorry to hear/]], "en");
tabelle("Befinden: nicht heisst nicht", [["Ich bin nicht glücklich", /tut mir leid/],
  ["Ich bin nicht müde", /schön zu hören/], ["Ich bin glücklich", /freut mich/]]);

// -- Waehrungen ------------------------------------------------------------------------------
tabelle("Der Betrag gehoert zu seiner Waehrung", [["Wie viel Dollar sind 20 Euro?", /\*\*22 US-Dollar\*\*/],
  ["Wie viel Euro bekomme ich für 20 Dollar?", /\*\*18,18 Euro\*\*/],
  ["Wie viel Euro ist ein Dollar?", /\*\*0,91 Euro\*\*/], ["200 Euro sind wie viel Yen?", /32\.000/]]);
tabelle("Zeichen statt Namen", [["100 € in $", /\*\*110 US-Dollar\*\*/], ["$20 in €", /\*\*18,18 Euro\*\*/]]);
tabelle("Das Land der Waehrung", [["100 Neuseeland-Dollar in Euro", /55,56/],
  ["100 isländische Kronen in Euro", /0,67/], ["100 ägyptische Pfund in Euro", /keinen Kurs/]]);
for (const text of ["Welche Länder haben den Euro als Währung?",
  "Welche Währung hatte Deutschland vor dem Euro?"]) {
  test(`Kein Kurs: ${text}`, async () => assert.equal(await frage(text), null));
}
test("Waehrungen im Text", () => {
  assert.deepEqual(waehrungenIn("100 kanadische dollar in schweizer franken"), ["CAD", "CHF"]);
});

// -- Wetter und Sonne ------------------------------------------------------------------------
tabelle("Der gemeinte Tag", [["Wie war das Wetter gestern in Köln?", /Vergangenes Wetter/],
  ["Wetter am 24. Dezember in Köln", /reicht die Vorhersage nicht/],
  ["Wetter in 2 Wochen in Köln", /reicht die Vorhersage nicht/],
  ["Wetter nächsten Donnerstag in Köln", /reicht die Vorhersage nicht/],
  ["Wetter am 22.11. in Köln", /Sonntag, 22\.11\./], ["Wetter heute und morgen in Köln", /Heute[^]*Morgen/],
  ["Wetter von Freitag bis Sonntag in Köln", /Morgen[^]*Samstag[^]*Sonntag/],
  ["Wetter morgen in Köln", /\*\*Morgen\*\*/, /Heute/]]);
tabelle("Der gemeinte Tag", [["Weather in London on November 22", /Sunday 22\/11/],
  ["Weather in London yesterday", /don't know past weather/]], "en");
tabelle("Wind", [["Wie windig ist es in Köln?", /Der Wind weht mit \*\*9 km\/h\*\*/]]);
tabelle("Sonne an einem anderen Tag", [["Wann geht übermorgen in Köln die Sonne auf?", /21\.11\.[^]*07:52/],
  ["Wann geht am Samstag in Köln die Sonne unter?", /16:32/],
  ["Wann geht morgen in Köln die Sonne auf?", /^Morgen[^]*07:51/],
  ["Wann ging gestern in Köln die Sonne unter?", /nur für heute und die nächsten/]]);
for (const text of ["Was passiert bei einem Gewitter?", "What is a snow leopard?", "What causes wind?"]) {
  test(`Wetterwort, keine Wetterfrage: ${text}`, async () => assert.equal(await frage(text), null));
}
test("Tage und Orte trennen", () => {
  const heute = new Date("2026-11-19T00:00:00Z");
  for (const [text, tage] of [["gestern", [VORBEI]], ["vor 3 Tagen", [VORBEI]], ["am Samstag", [2]],
    ["Samstagabend", [2]], ["heute Morgen", [0]], ["morgen früh", [1]], ["nächsten Donnerstag", [7]],
    ["am Wochenende", [2, 3]], ["bis Sonntag", [0, 1, 2, 3]], ["in 3 Tagen", [3]], ["am 22.", [3]],
    ["am 24. Dezember", [35]], ["in Köln", []]]) {
    assert.deepEqual(tageAus(text, heute), tage, text);
  }
  assert.equal(ohneZeit("Wetter in Frankfurt am Main am Samstag"), "Wetter in Frankfurt am Main");
  assert.equal(ohneZeit("Wetter in Köln am 24. Dezember um 15 Uhr"), "Wetter in Köln");
  assert.equal(ohneZeit("Weather in New York next week"), "Weather in New York");
});

// -- Uebersetzen, Zufall, Nachrichten --------------------------------------------------------
tabelle("Aus welcher Sprache", [["How do you say thank you in Spanish?", /in Spanish: \*\*\[en\|es\]/],
  ["Translate Hallo to English", /\[de\|en\]/]], "en");
tabelle("Name der Sprache", [["Wie sagt man danke auf Japanisch?", /heißt auf Japanisch: \*\*\[de\|ja\]/]]);
tabelle("Muenze mehrmals", [["Wirf dreimal eine Münze", /^🪙(?:[^*]*\*\*(?:Kopf|Zahl)\*\*){3}$/u],
  ["Wirf eine Münze", /^🪙 \*\*(?:Kopf|Zahl)\*\*!$/u]]);
tabelle("Muenze mehrmals", [["flip a coin 3 times", /^🪙(?:[^*]*\*\*(?:Heads|Tails)\*\*){3}$/u],
  ["What is a random number generator?", /^$/]], "en");
tabelle("Neues zu einem Thema", [["Was gibt es Neues bei Apple?", /\*\*Apple\*\*/],
  ["Was gibt es Neues in Köln?", /\*\*Köln\*\*/], ["nachrichen über die Bahn", /\*\*die Bahn\*\*/],
  ["Was gibt es Neues?", /Allgemein/], ["Nachrichten von heute", /Allgemein/],
  ["Schlagzeilen von 1989", /Ältere Nachrichten/]]);
for (const text of ["Was sind Fake News?", "Wie schreibe ich eine Nachricht?",
  "Schreib eine Nachricht an Tom", "Seit wann ist der 1. Mai ein Feiertag?", "When was Easter invented?"]) {
  test(`Keine Nachrichten, kein Feiertag: ${text}`, async () => assert.equal(await frage(text), null));
}

// -- Folgefragen -----------------------------------------------------------------------------
test("Folgefragen: eigene Saetze bleiben, Zeit ist kein Ort, Sie ist die Anrede", () => {
  const nach = (vorher, text) => folgefrageAufloesen(text, [{ role: "user", content: vorher }]);
  for (const [vorher, text, soll] of [
    ["Wetter in Köln", "Und danke!", "Und danke!"], ["Wetter in Köln", "Aber warum?", "Aber warum?"],
    ["Wetter in Köln", "Und was kostet ein Döner?", "Und was kostet ein Döner?"],
    ["Was ist der Eiffelturm?", "Und danke!", "Und danke!"],
    ["Wetter in Köln", "und am 22.11.?", "Wetter am 22.11 in Köln"],
    ["Wetter in Köln", "Und in 3 Tagen?", "Wetter in 3 Tagen in Köln"],
    ["Wetter in Köln", "und heute Abend?", "Wetter heute Abend in Köln"],
    ["Wetter in Köln", "und übermorgen in Bonn?", "Wetter übermorgen in Bonn"],
    ["Wetter morgen in Köln", "und in Bonn?", "Wetter morgen in Bonn"],
    ["Was ist der Eiffelturm?", "Können Sie mir helfen?", "Können Sie mir helfen?"],
    ["Was ist der Eiffelturm?", "Wie hoch ist er?", "Wie hoch ist Eiffelturm"],
    ["Wer ist Angela Merkel?", "Wie alt ist sie?", "Wie alt ist Angela Merkel"],
  ]) assert.equal(nach(vorher, text), soll, `${vorher} / ${text}`);
});

// -- Modell ----------------------------------------------------------------------------------
test("Denkbloecke: der Text davor bleibt", async () => {
  const strom = (stuecke) => async () => new Response(stuecke.map((s) => `data: ${JSON.stringify(
    { choices: [{ delta: { content: s } }] })}\n\n`).join("") + "data: [DONE]\n\n");
  const modell = { name: "mistral", url: "https://modell.example/", schluessel: "s", modell: "m" };
  for (const [stuecke, soll] of [[["Hallo <think>eins", "zwei</think>Welt"], "Hallo Welt"],
    [["<think>a</think>Hallo"], "Hallo"], [["Hallo <thi", "nk>x</think>Welt"], "Hallo Welt"],
    [["2 < 3", " > 1"], "2 < 3 > 1"]]) {
    let gesendet = "";
    const ganz = await antworte(modell, [], "Frage", (t) => { gesendet += t; }, { holen: strom(stuecke) });
    assert.equal(ganz, soll);
    assert.equal(gesendet, soll);
  }
});

test("Der Verlauf kommt unveraendert zum Pruefer", () => {
  const auftrag = pruefAuftrag("Und jetzt?", "Preis $& und $' und $$5");
  assert.ok(auftrag.includes("Preis $& und $' und $$5"));
  assert.ok(!auftrag.includes("\u0000"));
  assert.equal(urteilLesen('{"zulaessig": false, "regel": "constructor"}').regel, "");
});

// -- Seiten lesen ----------------------------------------------------------------------------
test("robots.txt mit vielen Sternen haelt nicht an", () => {
  const regeln = robotsRegeln(`User-agent: *\nDisallow: /${"*a".repeat(12)}b\nDisallow: /*.pdf$\n`
    + "Disallow: /käse\nDisallow: /a*b*c$");
  const start = performance.now();
  assert.equal(robotsErlaubt(regeln, `/${"a".repeat(3000)}`), true);
  assert.ok(performance.now() - start < 500);
  assert.equal(robotsErlaubt(regeln, `/${"a".repeat(50)}b`), false);
  assert.equal(robotsErlaubt(regeln, "/x/datei.pdf"), false);
  assert.equal(robotsErlaubt(regeln, "/x/datei.pdf?a=1"), true);
  assert.equal(robotsErlaubt(regeln, "/k%C3%A4se/gouda"), false);
  assert.equal(robotsErlaubt(regeln, "/k%c3%a4se"), false);
  assert.equal(robotsErlaubt(regeln, "/axbyc"), false);
  assert.equal(robotsErlaubt(regeln, "/axbycd"), true);
});

test("Eine umgezogene robots.txt gilt auch", async () => {
  const netz = async (adresse) => {
    const url = new URL(String(adresse));
    if (url.host === "cloudflare-dns.com") return json({ Status: 0, Answer: [{ type: 1, data: "93.184.216.34" }] });
    if (url.pathname === "/robots.txt") {
      return new Response("", { status: 301, headers: { Location: "/static/robots.txt" } });
    }
    if (url.pathname === "/static/robots.txt") return new Response("User-agent: *\nDisallow: /geheim");
    return new Response("<p>Ein Text, der lang genug ist, um gelesen zu werden.</p>",
      { headers: { "Content-Type": "text/html" } });
  };
  assert.match((await seiteAbrufen("https://seite.de/geheim/a", netz)).fehler, /robots\.txt/);
  assert.match((await seiteAbrufen("https://seite.de/offen", netz)).text, /lang genug/);
});

test("DNS-Stoerung ist nicht dasselbe wie eine fehlende Seite", async () => {
  const dns = (Status) => async () => json({ Status });
  assert.match(await zielProblem("https://seite.de/", dns(2)), /gerade nicht auflösen/);
  assert.match(await zielProblem("https://seite.de/", dns(3)), /gibt es nicht/);
  assert.equal(adressProblem("http://[2606:4700:4700::1111]/"), "");
  assert.match(adressProblem("http://[::1]/"), /eigenen Netz/);
});

test("Links und Fettdruck gehoeren zum Satz, Formulare duerfen Text enthalten", () => {
  assert.equal(htmlLesen('<p>Er traf <a href="x">Anna</a>, dann <b>Ben</b>. H<sub>2</sub>O ist nass.</p>')
    .text, "Er traf Anna, dann Ben. H2O ist nass.");
  assert.equal(htmlLesen("<p>Eins<br>zwei <a>drei</a><a>vier</a>, das ist jetzt lang genug.</p>").text,
    "Eins zwei drei vier, das ist jetzt lang genug.");
  assert.match(htmlLesen('<form id="aspnetForm"><p>Der ganze Text der Seite steht im Formular.</p></form>')
    .text, /im Formular/);
  assert.doesNotMatch(htmlLesen("<form>Suche <input></form><p>Der eigentliche Text der Seite ist hier.</p>")
    .text, /Suche/);
});

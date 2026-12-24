// 20.2.4: Fragen, die nur so aehnlich klingen, bekamen die falsche Antwort -- und HEAD, Bruchzahlen
// und die englischen Fehlertexte.
import assert from "node:assert/strict";
import { test } from "node:test";

import { festeAntwort } from "../src/antworten.js";
import { einheitenAntwort, zufallAntwort } from "../src/mehr.js";
import { bearbeite, frageBeantworten, reinigen, UI_COOKIE } from "../src/server.js";

const JETZT = new Date("2026-12-24T01:30:00Z");
const keinNetz = async () => new Response("{}", { status: 404 });
const frage = (text, sprache = "de") => festeAntwort(text, { sprache, jetzt: JETZT,
  zeitzone: "Europe/Berlin", holen: keinNetz });
const en = { headers: { Cookie: `${UI_COOKIE}=${btoa(JSON.stringify(reinigen({ lang: "en" })))}` } };
const anfrage = (pfad, init = {}) => new Request(`https://aquaticy.example${pfad}`, init);

for (const [text, sprache] of [
  ["Um wie viel Uhr beginnt das Spiel?"], ["Welches Jahr war der Mauerfall?"],
  ["Welcher Tag ist der beste zum Einkaufen?"], ["What time does the game start?", "en"],
  ["What year did the Berlin Wall fall?", "en"], ["What day is best for shopping?", "en"],
  ["Warum feiern wir Ostern?"], ["Was bedeutet Pfingsten?"], ["Was ist Fronleichnam?"],
  ["Why do we celebrate Easter?", "en"], ["What is Pentecost?", "en"],
  ["Wer hat den Regenschirm erfunden?"], ["Bei welcher Temperatur schmilzt Eisen?"],
  ["Wie schicke ich eine Nachricht?"], ["Wie lösche ich Nachrichten auf WhatsApp?"],
  ["Wann läuft die Tagesschau?"],
]) {
  test(`Wissensfrage, keine Uhrzeit, kein Datum, kein Wetter: ${text}`, async () => {
    assert.equal(await frage(text, sprache), null);
  });
}

for (const [text, muster, sprache] of [
  ["Wie spät ist es?", /02:30 Uhr/], ["Uhrzeit bitte", /02:30 Uhr/],
  ["Wie viel Uhr haben wir gerade?", /02:30 Uhr/], ["Wie spät ist es in 3 Stunden?", /05:30 Uhr/],
  ["What's the time?", /02:30/, "en"], ["What time is it?", /02:30/, "en"],
  ["Welches Jahr haben wir?", /24\. Dezember 2026/], ["Welcher Tag ist heute?", /Donnerstag/],
  ["Welches Datum ist morgen?", /25\. Dezember 2026/],
  ["Welches Datum war letzten Montag?", /war \*\*Montag, 21\. Dezember 2026/],
  ["Welches Datum ist nächsten Donnerstag?", /ist \*\*Donnerstag, 31\. Dezember 2026/],
  ["Wann ist Ostern?", /28\. März 2027/], ["What is the date of Easter?", /28 March 2027/, "en"],
]) {
  test(`Die echten Fragen gehen weiter: ${text}`, async () => {
    assert.match((await frage(text, sprache)).text, muster);
  });
}

test("Wetter und Nachrichten gehen weiter", async () => {
  assert.equal((await frage("Brauche ich morgen in Berlin einen Regenschirm?")).art, "wetter");
  assert.equal((await frage("Wie warm ist es in Kiel?")).art, "wetter");
  assert.equal((await frage("Neueste Nachrichten aus der Politik")).art, "nachrichten");
  assert.equal((await frage("Ist morgen ein Feiertag?")).art, "feiertage");
});

test("Bruchzahlen: 1/2 Liter sind nicht 2 Liter", () => {
  assert.match(einheitenAntwort("1/2 Liter in ml").text, /\*\*500 ml\*\*/);
  assert.match(einheitenAntwort("1 1/2 Liter in ml").text, /\*\*1\.500 ml\*\*/);
  assert.match(einheitenAntwort("3/4 Stunde in Minuten").text, /\*\*45 Minuten\*\*/);
  assert.match(einheitenAntwort("100 km/h in m/s").text, /27,778 m\/s/);
  assert.equal(einheitenAntwort("1/0 Liter in Zebras"), null);
});

test("Soll ich A oder B: das gemeinsame Verb gehört nicht zur Wahl", () => {
  const wahl = (text, zufall, sprache = "de") =>
    /\*\*(.+?)\*\*/.exec(zufallAntwort(text, sprache, () => zufall).text)[1];
  assert.equal(wahl("Soll ich Pizza oder Pasta essen?", 0.9), "Pasta");
  assert.equal(wahl("Soll ich Pizza oder Pasta essen?", 0.1), "Pizza");
  assert.equal(wahl("Soll ich gehen oder bleiben?", 0.9), "bleiben");
  assert.equal(wahl("Should I eat pizza or pasta?", 0.1, "en"), "pizza");
});

test("HEAD auf Seiten und Bilder: wie GET, aber ohne Inhalt", async () => {
  for (const pfad of ["/", "/index.html", "/logo.png"]) {
    const get = await bearbeite(anfrage(pfad));
    const head = await bearbeite(anfrage(pfad, { method: "HEAD" }));
    assert.equal(head.status, 200, pfad);
    assert.equal(head.headers.get("Content-Type"), get.headers.get("Content-Type"));
    assert.equal(await head.text(), "");
  }
  assert.equal((await bearbeite(anfrage("/api/config", { method: "HEAD" }))).status, 405);
  assert.equal((await bearbeite(anfrage("/gibt-es-nicht", { method: "HEAD" }))).status, 404);
});

test("Fehlertexte kommen in der Sprache der Oberfläche", async () => {
  const lang = "x".repeat(400_000);
  const fragen = (init) => bearbeite(anfrage("/api/chat", { method: "POST",
    body: JSON.stringify({ message: "Hallo" }), ...init }),
  { BEGRENZER: { limit: async () => ({ success: false }) } });
  for (const [antwort, deutsch, englisch] of [
    [(k) => fragen(k), /Zu viele Fragen/, /Too many questions/],
    [(k) => fragen({ ...k, body: JSON.stringify({ message: lang }) }), /zu lang/, /too long/],
    [(k) => bearbeite(anfrage("/api/config", { method: "PUT", ...k })), /nicht erlaubt/,
      /not allowed/],
    [(k) => fragen({ headers: { ...k?.headers, Origin: "https://boese.example" } }), /Ursprung/,
      /another page/],
  ]) {
    assert.match((await (await antwort()).json()).error, deutsch);
    assert.match((await (await antwort(en)).json()).error, englisch);
  }
});

test("Ein Absturz beim Antworten: die Meldung ist englisch, wenn die Frage es ist", async () => {
  for (const [sprache, muster] of [["de", /schiefgelaufen/], ["en", /went wrong/]]) {
    const antwort = await bearbeite(anfrage("/api/chat", { method: "POST",
      body: JSON.stringify({ message: "Hallo", lang: sprache }) }),
    // Schon das Nachsehen, welches Modell da ist, geht schief.
    new Proxy({}, { get(_, name) {
      if (name === "BRAVE_API_KEY") throw new Error("kaputt");
      return undefined;
    } }));
    assert.match(await antwort.text(), muster);
  }
  assert.equal(typeof frageBeantworten, "function");
});

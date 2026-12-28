// Webseiten abrufen -- mit denselben Regeln wie aquaticy/netguard.py.
//
// * nur http und https, Standard-Ports, keine Zugangsdaten in der Adresse;
// * kein Ziel im eigenen oder einem privaten Netz: Namen wie localhost/.local fallen weg,
//   IP-Adressen muessen oeffentlich sein, und jeder Name wird ueber DNS-over-HTTPS
//   aufgeloest -- JEDE Adresse muss oeffentlich sein (Schutz vor SSRF);
// * geprueft wird vor jedem Schritt, also auch vor jeder Weiterleitung (hoechstens 3);
// * robots.txt gilt;
// * gelesen wird hoechstens MAX_BYTES, dann wird abgebrochen.
//
// Aus dem Worker heraus sind interne Netze ohnehin nicht erreichbar (er laeuft bei
// Cloudflare, nicht im Heimnetz). Die Pruefung bleibt trotzdem: falls jemand den Code
// anderswo laufen laesst, und damit Metadaten-Dienste und Cloudflare-interne Namen nie
// zum Ziel werden.

import { KENNUNG } from "./dienste.js";

export const MAX_BYTES = 1_500_000;
const DOH = "https://cloudflare-dns.com/dns-query";
const VERBOTENE_ENDEN = [".local", ".localhost", ".internal", ".intranet", ".lan", ".home",
  ".home.arpa", ".corp", ".onion", ".test", ".invalid", ".example"];

/** Ist diese IPv4-Adresse oeffentlich? */
export function ipv4Oeffentlich(ip) {
  const teile = ip.split(".").map(Number);
  if (teile.length !== 4 || teile.some((t) => !Number.isInteger(t) || t < 0 || t > 255)) {
    return false;
  }
  const [a, b] = teile;
  if (a === 0 || a === 10 || a === 127 || a >= 224) return false;           // dieses Netz, privat, Loopback, Multicast/reserviert
  if (a === 169 && b === 254) return false;                                  // Link-Local, Metadaten-Dienst
  if (a === 172 && b >= 16 && b <= 31) return false;                         // privat
  if (a === 192 && b === 168) return false;                                  // privat
  if (a === 100 && b >= 64 && b <= 127) return false;                        // CGNAT, Tailscale
  if (a === 192 && b === 0 && (teile[2] === 0 || teile[2] === 2)) return false; // IETF, Doku
  if (a === 198 && (b === 18 || b === 19)) return false;                     // Benchmark
  if (a === 198 && b === 51 && teile[2] === 100) return false;               // Doku
  if (a === 203 && b === 0 && teile[2] === 113) return false;                // Doku
  return true;
}

/** Ist diese IPv6-Adresse oeffentlich? Nur globale Unicast-Adressen (2000::/3). */
export function ipv6Oeffentlich(ip) {
  const t = ip.toLowerCase().replace(/^\[|\]$/g, "");
  // IPv4 in IPv6 verpackt (::ffff:10.0.0.1 usw.): sicherheitshalber nie
  if (t.includes(".")) return false;
  if (!/^[0-9a-f:]+$/.test(t)) return false;
  const erstes = parseInt(t.split(":")[0] || "0", 16);
  if (!(erstes >= 0x2000 && erstes <= 0x3fff)) return false;
  if (t.startsWith("2001:db8") || t.startsWith("2001:0db8")) return false;   // Doku
  if (/^2002:/.test(t)) return false;                                        // 6to4 (verpackt IPv4)
  if (/^2001:0{0,4}:/.test(t)) return false;                                 // Teredo
  return true;
}

/** Warum diese Adresse nicht abgerufen wird -- "" wenn sie (vor DNS) in Ordnung ist. */
export function adressProblem(roh) {
  let url;
  try {
    url = new URL(String(roh || "").trim());
  } catch {
    return "Die Adresse ist ungültig.";
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    return "Nur http- und https-Adressen werden abgerufen.";
  }
  if (url.username || url.password) return "Adressen mit Zugangsdaten rufe ich nicht ab.";
  if (url.port && !["80", "443"].includes(url.port)) return "Nur die üblichen Ports 80 und 443.";
  const host = url.hostname.toLowerCase().replace(/\.$/, "");
  if (host.startsWith("[")) {
    return ipv6Oeffentlich(host) ? "" : "Adressen im eigenen Netz rufe ich nicht ab.";
  }
  if (!host || !host.includes(".")) return "Die Adresse hat keinen öffentlichen Namen.";
  if (host === "localhost" || VERBOTENE_ENDEN.some((e) => host.endsWith(e))) {
    return "Adressen im eigenen Netz rufe ich nicht ab.";
  }
  if (/^[\d.]+$/.test(host)) {
    return ipv4Oeffentlich(host) ? "" : "Adressen im eigenen Netz rufe ich nicht ab.";
  }
  // Zahlen in anderer Schreibweise (0x7f.1, 2130706433) sind keine echten Namen
  if (/^(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+))*$/i.test(host)) {
    return "Die Adresse ist ungültig.";
  }
  return "";
}

/** Loest einen Namen per DNS-over-HTTPS auf. `null`, wenn das nicht ging. */
export async function aufloesen(host, holen = fetch) {
  const adressen = [];
  for (const typ of ["A", "AAAA"]) {
    try {
      const antwort = await holen(`${DOH}?name=${encodeURIComponent(host)}&type=${typ}`, {
        headers: { Accept: "application/dns-json" }, signal: AbortSignal.timeout(5000),
        cf: { cacheTtl: 60 },
      });
      if (!antwort.ok) return null;
      const daten = await antwort.json();
      // 20.2.5: 0 ist "gefunden", 3 "gibt es nicht". Alles andere (SERVFAIL) ist eine Stoerung --
      // vorher hiess es dann "Diese Seite gibt es nicht."
      if (daten?.Status && daten.Status !== 3) return null;
      for (const eintrag of daten?.Answer || []) {
        if (eintrag.type === 1 || eintrag.type === 28) adressen.push(String(eintrag.data));
      }
    } catch {
      return null;
    }
  }
  return adressen;
}

/** Prueft Adresse und alle aufgeloesten IPs. "" heisst: darf abgerufen werden. */
export async function zielProblem(roh, holen = fetch) {
  const problem = adressProblem(roh);
  if (problem) return problem;
  const host = new URL(roh).hostname.toLowerCase();
  if (/^[\d.]+$/.test(host) || host.startsWith("[")) return "";
  const adressen = await aufloesen(host, holen);
  if (adressen === null) return "Den Namen konnte ich gerade nicht auflösen.";
  if (!adressen.length) return "Diese Seite gibt es nicht.";
  const intern = adressen.some((ip) => (ip.includes(":") ? !ipv6Oeffentlich(ip)
    : !ipv4Oeffentlich(ip)));
  return intern ? "Adressen im eigenen Netz rufe ich nicht ab." : "";
}

// -- robots.txt -----------------------------------------------------------------
const NAME = KENNUNG.split("/")[0].toLowerCase();
/** Die Regeln fuer uns aus einer robots.txt: [{erlaubt, pfad}] */
export function robotsRegeln(text) {
  const gruppen = [];
  let aktuell = null, zuletztAgent = false;
  for (const roh of String(text || "").split(/\r?\n/)) {
    const zeile = roh.replace(/#.*$/, "").trim();
    const m = /^([a-z-]+)\s*:\s*(.*)$/i.exec(zeile);
    if (!m) continue;
    const feld = m[1].toLowerCase(), wert = m[2].trim();
    if (feld === "user-agent") {
      if (!zuletztAgent) { aktuell = { agenten: [], regeln: [] }; gruppen.push(aktuell); }
      aktuell.agenten.push(wert.toLowerCase());
      zuletztAgent = true;
    } else if (aktuell && (feld === "allow" || feld === "disallow")) {
      zuletztAgent = false;
      if (wert || feld === "allow") aktuell.regeln.push({ erlaubt: feld === "allow", pfad: wert });
    } else {
      zuletztAgent = false;
    }
  }
  // 20.2.4: nur Namen, die wirklich zu uns passen. Vorher galt auch "User-agent: 008" (ein anderer
  // Bot) als unsere Gruppe: Ohne Buchstaben blieb "" uebrig, und das steckt in jedem Namen.
  const eigene = gruppen.filter((g) => g.agenten.some((a) => /[a-z]/.test(a)
    && NAME.includes(a)));
  const passend = eigene.length ? eigene : gruppen.filter((g) => g.agenten.includes("*"));
  return passend.flatMap((g) => g.regeln);
}

/** Dieselbe Schreibweise fuer Pfad und Regel: "/käse" und "/k%C3%A4se" sind dasselbe (20.2.5). */
function robotsPfad(wert) {
  return String(wert).replace(/%([0-9a-f]{2})/gi, (_, hex) => {
    const zeichen = String.fromCharCode(parseInt(hex, 16));
    return /[A-Za-z0-9\-._~]/.test(zeichen) ? zeichen : `%${hex.toUpperCase()}`;
  }).replace(/[^\x00-\x7f]+/g, (z) => [...new TextEncoder().encode(z)]
    .map((b) => `%${b.toString(16).toUpperCase().padStart(2, "0")}`).join(""));
}

/**
 * Passt der Pfad auf ein Muster mit * und $? 20.2.5: Stueck fuer Stueck gesucht. Der regulaere
 * Ausdruck von vorher brauchte bei "/*a*a*a*a*a*a*a*b" Minuten: Eine fremde robots.txt hielt so
 * den Worker an.
 */
function passt(pfad, muster) {
  if (!muster) return false;
  const ende = muster.endsWith("$");
  const stuecke = (ende ? muster.slice(0, -1) : muster).split("*").map(robotsPfad);
  if (!pfad.startsWith(stuecke[0])) return false;
  let stelle = stuecke[0].length;
  const letztes = ende && stuecke.length > 1 ? stuecke.pop() : null;
  for (const stueck of stuecke.slice(1)) {
    const wo = pfad.indexOf(stueck, stelle);
    if (wo < 0) return false;
    stelle = wo + stueck.length;
  }
  if (!ende) return true;
  if (letztes === null) return stelle === pfad.length;
  return pfad.length - letztes.length >= stelle && pfad.endsWith(letztes);
}

/** Darf *pfad* nach diesen Regeln gelesen werden? Laengste Regel gewinnt, Allow bei Gleichstand. */
export function robotsErlaubt(regeln, roh) {
  const pfad = robotsPfad(roh);
  let beste = null;
  for (const r of regeln) {
    if (!passt(pfad, r.pfad)) continue;
    if (!beste || r.pfad.length > beste.pfad.length
        || (r.pfad.length === beste.pfad.length && r.erlaubt)) beste = r;
  }
  return !beste || beste.erlaubt;
}

const WEITER = [301, 302, 303, 307, 308];

async function robotsPruefen(url, holen) {
  const ziel = new URL(url);
  try {
    let adresse = `${ziel.origin}/robots.txt`, antwort;
    // 20.2.5: Weiterleitungen folgen (RFC 9309: fuenf). Vorher galt eine umgezogene robots.txt als
    // "keine Regeln", und gesperrte Seiten wurden gelesen.
    for (let schritt = 0; schritt < 6; schritt++) {
      antwort = await holen(adresse, {
        headers: { "User-Agent": KENNUNG }, redirect: "manual", signal: AbortSignal.timeout(5000),
        cf: { cacheTtl: 3600, cacheEverything: true },
      });
      const weiter = WEITER.includes(antwort.status) && antwort.headers.get("Location");
      if (!weiter) break;
      adresse = new URL(weiter, adresse).toString();
      if (await zielProblem(adresse, holen)) return false;
    }
    if (antwort.status >= 500 || antwort.status === 401 || antwort.status === 403) return false;
    if (!antwort.ok) return true;    // keine robots.txt: alles erlaubt
    const text = (await antwort.text()).slice(0, 200_000);
    return robotsErlaubt(robotsRegeln(text), ziel.pathname + ziel.search);
  } catch {
    return false;
  }
}

// -- Abrufen ----------------------------------------------------------------------
/**
 * Bytes als Text: Marke am Anfang (BOM), Kopfzeile, dann die Angabe in der Seite -- wie
 * aquaticy/zeichensatz.py. Vorher galt immer UTF-8: Aeltere Seiten zeigten "M\ufffdnchen".
 */
export function textLesen(bytes, art = "") {
  const vorn = String.fromCharCode(...bytes.subarray(0, 4096));
  const angabe = /charset\s*=\s*["']?\s*([\w.:-]{2,40})/i.exec(art)?.[1]
    || (/text\/plain/i.test(art) ? "" : /^\s{0,64}<\?xml\s[^>]{0,200}?encoding\s*=\s*["']([\w.:-]{2,40})/
      .exec(vorn)?.[1] || /<meta\s[^>]{0,300}?charset\s*=\s*["']?\s*([\w.:-]{2,40})/i.exec(vorn)?.[1]);
  const marke = vorn.startsWith("\xff\xfe") ? "utf-16le" : vorn.startsWith("\xfe\xff") ? "utf-16be"
    : vorn.startsWith("\xef\xbb\xbf") ? "utf-8" : "";
  try {
    const name = marke || angabe || "utf-8";
    if (marke || !/^utf-?(?:8|16)/i.test(name)) return new TextDecoder(name).decode(bytes);
  } catch {
    // ein Name, den es nicht gibt: weiter mit UTF-8
  }
  const text = new TextDecoder().decode(bytes);
  const kaputt = text.split("\ufffd").length - 1;
  // Ein paar kaputte Stellen machen aus UTF-8 noch kein altes Windows-Alphabet.
  return kaputt && 2 * kaputt >= (text.match(/[^\x00-\x7f\ufffd]/g) || []).length
    ? new TextDecoder("windows-1252").decode(bytes) : text;
}

async function begrenztLesen(antwort, art) {
  const leser = antwort.body?.getReader();
  if (!leser) return "";
  const teile = [];
  let menge = 0;
  for (;;) {
    const { value, done } = await leser.read();
    if (done) break;
    menge += value.byteLength;
    if (menge > MAX_BYTES) { await leser.cancel().catch(() => {}); break; }
    teile.push(value);
  }
  const alles = new Uint8Array(teile.reduce((n, t) => n + t.byteLength, 0));
  let stelle = 0;
  for (const t of teile) {
    alles.set(t, stelle);
    stelle += t.byteLength;
  }
  return textLesen(alles, art);
}

/**
 * Ruft eine oeffentliche Seite ab. Liefert {url, titel, beschreibung, text} oder
 * {fehler: "..."} -- nie eine Ausnahme.
 */
export async function seiteAbrufen(roh, holen = fetch) {
  let url = String(roh || "").trim();
  for (let schritt = 0; schritt < 4; schritt++) {
    const problem = await zielProblem(url, holen);
    if (problem) return { fehler: problem };
    if (!(await robotsPruefen(url, holen))) {
      return { fehler: "Die Seite erlaubt das Abrufen durch Programme nicht (robots.txt)." };
    }
    let antwort;
    try {
      antwort = await holen(url, {
        headers: { "User-Agent": KENNUNG, Accept: "text/html,text/plain;q=0.9" },
        redirect: "manual", signal: AbortSignal.timeout(10_000),
      });
    } catch {
      return { fehler: "Die Seite antwortet nicht." };
    }
    if (WEITER.includes(antwort.status)) {
      const weiter = antwort.headers.get("Location");
      if (!weiter) return { fehler: "Die Seite leitet ins Leere weiter." };
      try {
        url = new URL(weiter, url).toString();
      } catch {
        return { fehler: "Die Seite leitet zu einer ungültigen Adresse weiter." };
      }
      continue;
    }
    if (antwort.status === 401 || antwort.status === 402 || antwort.status === 403) {
      return { fehler: "Die Seite ist nur mit Anmeldung oder Abo lesbar. Das umgehe ich nicht." };
    }
    if (!antwort.ok) return { fehler: `Die Seite antwortet mit Fehler ${antwort.status}.` };
    const art = (antwort.headers.get("Content-Type") || "").toLowerCase();
    if (!/text\/html|application\/xhtml|text\/plain/.test(art)) {
      return { fehler: "Das ist keine Textseite (z. B. ein Bild oder eine Datei)." };
    }
    const roh = await begrenztLesen(antwort, art);
    return { url, ...(art.includes("text/plain") ? { titel: "", beschreibung: "",
      text: roh.slice(0, 50_000) } : htmlLesen(roh)) };
  }
  return { fehler: "Zu viele Weiterleitungen." };
}

// -- HTML in Text -----------------------------------------------------------------
// Die Namen fuer die Zeichen 160 bis 255, in dieser Reihenfolge (Latin-1), dazu die haeufigen.
const LATIN1 = ("nbsp iexcl cent pound curren yen brvbar sect uml copy ordf laquo not shy reg macr "
  + "deg plusmn sup2 sup3 acute micro para middot cedil sup1 ordm raquo frac14 frac12 frac34 "
  + "iquest Agrave Aacute Acirc Atilde Auml Aring AElig Ccedil Egrave Eacute Ecirc Euml Igrave "
  + "Iacute Icirc Iuml ETH Ntilde Ograve Oacute Ocirc Otilde Ouml times Oslash Ugrave Uacute "
  + "Ucirc Uuml Yacute THORN szlig agrave aacute acirc atilde auml aring aelig ccedil egrave "
  + "eacute ecirc euml igrave iacute icirc iuml eth ntilde ograve oacute ocirc otilde ouml "
  + "divide oslash ugrave uacute ucirc uuml yacute thorn yuml").split(" ");
const ENTITAETEN = {
  ...Object.fromEntries(LATIN1.map((name, i) => [name, String.fromCharCode(160 + i)])),
  nbsp: " ", shy: "", amp: "&", lt: "<", gt: ">", quot: "\"", apos: "'", ndash: "–", mdash: "—",
  hellip: "…", bdquo: "„", ldquo: "“", rdquo: "”", rsquo: "’", lsquo: "‘", sbquo: "‚",
  lsaquo: "‹", rsaquo: "›", euro: "€", bull: "•", trade: "™", dagger: "†", permil: "‰",
  minus: "−", rarr: "→", larr: "←", asymp: "≈", ne: "≠", le: "≤", ge: "≥", infin: "∞",
  ensp: " ", emsp: " ", thinsp: " ", zwnj: "", zwj: "", Scaron: "Š", scaron: "š", OElig: "Œ",
  oelig: "œ" };

export function entschluesseln(text) {
  return String(text).replace(/&(#x[0-9a-f]+|#\d+|[a-z][a-z0-9]*);/gi, (ganz, e) => {
    if (e[0] === "#") {
      const n = e[1].toLowerCase() === "x" ? parseInt(e.slice(2), 16) : Number(e.slice(1));
      // Alte Seiten schreiben „ als &#132; -- das ist die Nummer in Windows-1252.
      if (n >= 128 && n < 160) return new TextDecoder("windows-1252").decode(Uint8Array.of(n));
      return n > 0 && n < 0x110000 && !(n >= 0xd800 && n < 0xe000) ? String.fromCodePoint(n) : "";
    }
    return Object.hasOwn(ENTITAETEN, e) ? ENTITAETEN[e] : ganz;
  });
}

const IM_SATZ = new Set(("a abbr b bdi bdo big cite code del dfn em font i ins kbd mark q s samp small "
  + "span strike strong sub sup time tt u var wbr").split(" "));

/**
 * HTML ohne Tags. 20.2.5: Links und Fettdruck gehoeren zum Satz -- vorher wurde aus
 * "<a>Anna</a>, dann" ein "Anna , dann" und aus H<sub>2</sub>O ein "H 2 O".
 */
const ohneTags = (html) => entschluesseln(html.replace(/(?:<[^<>]+>)+/g, (tags, stelle, ganz) => {
  const namen = (tags.match(/<\/?[a-z][a-z0-9-]*/gi) || []).map((t) => t.replace(/^<\/?/, "").toLowerCase());
  if (!namen.every((n) => IM_SATZ.has(n))) return " ";
  // Zwei Links oder Kaesten nebeneinander sind zwei Woerter.
  const rand = /[\p{L}\p{N}]/u;
  return namen.some((n) => n === "a" || n === "span") && rand.test(ganz[stelle - 1] || "")
    && rand.test(ganz[stelle + tags.length] || "") ? " " : "";
})).replace(/\s+/g, " ").trim();

/** Kommentare und Teile ohne Artikeltext weg -- in einem Durchgang, egal wie die Seite aussieht. */
function ohneBeiwerk(h) {
  const anfang = /<(?:!--|(script|style|noscript|svg|nav|footer|header|aside|form|template|iframe)\b)/gi;
  const offen = new Set();   // wird im Rest der Seite nie geschlossen: nicht noch einmal suchen
  const teile = [];
  let stelle = 0;
  for (let m; (m = anfang.exec(h));) {
    const name = (m[1] || "!--").toLowerCase();
    if (offen.has(name)) continue;
    const zu = m[1] ? new RegExp(`</${name}>`, "gi") : /-->/g;
    zu.lastIndex = anfang.lastIndex;
    if (!zu.exec(h)) {
      offen.add(name);
      continue;
    }
    // 20.2.5: Manche Seiten (ASP.NET) stehen ganz in einem Formular -- sie galten als leer.
    if (name === "form" && /<(?:p|h1|article|main)\b/i.test(h.slice(m.index, zu.lastIndex))) continue;
    teile.push(h.slice(stelle, m.index), " ");
    stelle = anfang.lastIndex = zu.lastIndex;
  }
  return teile.join("") + h.slice(stelle);
}

/** Das erste <article> oder <main> mit Ende -- sonst die ganze Seite. */
function hauptteil(h) {
  for (const m of [/<article\b/i.exec(h), /<main\b/i.exec(h)].filter(Boolean)
    .sort((a, b) => a.index - b.index)) {
    const zu = new RegExp(`</${m[0].slice(1)}>`, "gi");
    zu.lastIndex = m.index;
    if (zu.exec(h)) return h.slice(m.index, zu.lastIndex);
  }
  return h;
}

const ABSATZ = /<(p|h[1-3]|li|blockquote)\b[^<>]*>/gi;
const BLOCK = /<\/?(?:p|h[1-6]|li|ul|ol|dl|blockquote|div|table|section|article|main)\b/gi;

/** Titel, Beschreibung und lesbarer Text einer HTML-Seite. */
export function htmlLesen(html) {
  let h = String(html || "");
  const angaben = {};
  for (const [, tag] of h.slice(0, 200_000)
    .matchAll(/<meta\s((?:[^<>"']|"[^"]{0,5000}"|'[^']{0,5000}'){1,300})>/gi)) {
    const wert = (name) => {
      const m = new RegExp(`(?:^|\\s)(?:${name})\\s*=\\s*(?:"([^"]*)"|'([^']*)')`, "i").exec(tag);
      return m ? m[1] ?? m[2] : "";
    };
    const name = wert("name|property").toLowerCase();
    if (name && !Object.hasOwn(angaben, name)) angaben[name] = ohneTags(wert("content"));
  }
  const titel = ohneTags((/<title[^<>]*>([\s\S]{0,2000}?)<\/title>/i.exec(h.slice(0, 200_000))
    || [])[1] || "") || angaben["og:title"] || "";
  const beschreibung = angaben.description || angaben["og:description"] || "";
  h = hauptteil(ohneBeiwerk(h));
  const absaetze = [];
  // 20.2.4: Ein Absatz endet am naechsten Block. "</p>" darf in HTML fehlen -- vorher war dann
  // der ganze Rest der Seite ein einziger Absatz oder fehlte.
  for (const m of h.matchAll(ABSATZ)) {
    BLOCK.lastIndex = m.index + m[0].length;
    const ende = BLOCK.exec(h);
    const text = ohneTags(h.slice(m.index + m[0].length, ende ? ende.index : h.length));
    if (text.length >= 25 || (/^h/i.test(m[1]) && text)) absaetze.push(text);
  }
  const text = (absaetze.length ? absaetze.join("\n") : ohneTags(h)).slice(0, 50_000);
  return { titel: titel.slice(0, 200), beschreibung: beschreibung.slice(0, 400), text };
}

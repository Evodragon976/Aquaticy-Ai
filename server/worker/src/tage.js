// Welchen Tag eine Frage meint ("am Samstag", "in 3 Tagen", "gestern") -- fuer Wetter und Sonne.
//
// 20.2.5: Vorher zeigte alles Unbekannte still den heutigen Tag: "gestern", "am 24. Dezember",
// "in zwei Wochen", am Donnerstag auch "naechsten Donnerstag". Dieselben Regeln wie standard.py.

import { ANLAESSE, datumAus } from "./mehr.js";
import { falten } from "./sprache.js";

/** Der Tag ist vorbei -- die Vorhersage kennt ihn nicht. */
export const VORBEI = -1;
/** Der Tag liegt hinter der Vorhersage ("im Sommer", "naechstes Jahr"). */
const WEIT_WEG = 999;
const TAG_MS = 86400000;

const WOCHENTAGE = { __proto__: null, montag: 0, dienstag: 1, mittwoch: 2, donnerstag: 3,
  freitag: 4, samstag: 5, sonnabend: 5, sonntag: 6, monday: 0, tuesday: 1, wednesday: 2,
  thursday: 3, friday: 4, saturday: 5, sunday: 6 };
const ZAHLWORT = { __proto__: null, ein: 1, eine: 1, einem: 1, einer: 1, einen: 1, zwei: 2, drei: 3,
  vier: 4, fuenf: 5, sechs: 6, sieben: 7, acht: 8, neun: 9, zehn: 10, elf: 11, zwoelf: 12,
  vierzehn: 14, a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7,
  eight: 8, nine: 9, ten: 10 };
const oder = (worte) => [...worte].sort((a, b) => b.length - a.length).join("|");
const N = `(?:\\d{1,3}|${oder(Object.keys(ZAHLWORT))})`;
const TAG = oder(Object.keys(WOCHENTAGE));
const MONAT = "januar|februar|maerz|april|mai|juni|juli|august|september|oktober|november|dezember"
  + "|january|february|march|may|june|july|october|december";
const TEIL = "morgens?|frueh|vormittags?|mittags?|nachmittags?|abends?|nachts?|nacht"
  + "|mornings?|afternoons?|evenings?|nights?";
const JAHRESZEIT = "sommer|winter|herbst|fruehling|fruehjahr|summer|spring|autumn|fall";
const SPANNE = `tage?n?|wochen?|monate?n?|jahre?n?|wochenendes?|nacht|days?|weeks?|months?|years?`
  + `|weekends?|night|${JAHRESZEIT}|${TAG}`;
const FEST = "weihnachten|heiligabend|silvester|neujahr|ostern|pfingsten|karfreitag|halloween"
  + "|nikolaus|christi\\s+himmelfahrt|muttertag|christmas(?:\\s+(?:eve|day))?|easter"
  + "|new\\s+year'?s?(?:\\s+(?:eve|day))?";
const NAECHST = "(?:ueber)?naechste[nrsm]?|kommende[nrsm]?|next|coming";

const VERGANGEN = new RegExp(`\\b(?:vor)?gestern\\b|\\byesterday\\b`
  + `|\\b(?:(?:letzte|vorige|vergangene)[nrsm]?|last)\\s+(?:${SPANNE}|${MONAT})\\b`
  + `|\\bvor\\s+${N}\\s+(?:tag|woche|monat|jahr)(?:en|e|n)?\\b`
  + `|\\b${N}\\s+(?:day|week|month|year)s?\\s+ago\\b`);
const TAGWORT = new RegExp(`\\bheute(?:\\s+(?:morgen|${TEIL}))?\\b|\\buebermorgen\\b`
  + "|\\b(?:guten|good)\\s+mor(?:gen|ning)\\b|\\bday\\s+after\\s+tomorrow\\b"
  + `|\\b(?:(${NAECHST})\\s+)?(${TAG})s?(?:\\s*(?:morgen|${TEIL}))?\\b`
  + "|\\bmorgen\\b|\\btomorrow\\b|\\btoday\\b|\\btonight\\b"
  + "|\\bthis\\s+(?:morning|afternoon|evening)\\b", "g");

const menge = (wort) => ZAHLWORT[wort] || Number(wort);
const reihe = (von, bis) => Array.from({ length: Math.max(0, bis - von) }, (_, i) => von + i);

/** "heute und morgen", "von Freitag bis Sonntag", "Samstagabend" -- der Reihe nach. */
function genannteTage(kern, wochentag) {
  const tage = [];
  for (const m of kern.matchAll(TAGWORT)) {
    if (m[2]) {
      let tag = (WOCHENTAGE[m[2]] - wochentag + 7) % 7;
      // "naechsten Donnerstag" ist am Donnerstag der in einer Woche.
      if (m[1] && !tag) tag = 7;
      tage.push(tag + (/^ueber/.test(m[1] || "") ? 7 : 0));
    } else if (!/^g(?:uten|ood)/.test(m[0])) {
      tage.push(/^(?:heute|today|tonight|this)/.test(m[0]) ? 0
        : /^(?:uebermorgen|day)/.test(m[0]) ? 2 : 1);
    }
  }
  if (!tage.length) return [];
  const ziel = `(?:${TAG}|heute|morgen|uebermorgen|today|tomorrow)`;
  if (new RegExp(`\\b(?:bis|until|till|through)\\s+(?:zum\\s+|naechsten\\s+|next\\s+)?${ziel}\\b`
    + `|\\bfrom\\s+${ziel}\\s+to\\s+${ziel}\\b`).test(kern)) {
    const ende = tage[tage.length - 1], start = tage.length > 1 ? tage[0] : 0;
    return reihe(start, (ende >= start ? ende : ende + 7) + 1);
  }
  if (new RegExp(`\\bab\\s+${ziel}\\b`).test(kern)) return reihe(tage[0], Math.max(7, tage[0] + 1));
  return [...new Set(tage)].sort((a, b) => a - b);
}

/** Ein Datum, ein Fest oder ein Monat -- als Abstand zu heute, sonst null. */
function tagImKalender(kern, heute) {
  const jahr = heute.getUTCFullYear();
  const abstand = (d) => Math.round((d.getTime() - heute.getTime()) / TAG_MS);
  const datum = datumAus(kern, jahr);
  if (datum) {
    if (!datum.datum) return WEIT_WEG;                    // "31.11." gibt es nicht
    const weit = abstand(datum.datum);
    if (weit >= 0) return weit;
    // Ohne Jahr meint "am 3.2." den naechsten -- es sei denn, der Tag war erst neulich.
    return !datum.mitJahr && weit < -60 ? WEIT_WEG : VORBEI;
  }
  const nurTag = /\bam\s+(\d{1,2})(?:\.(?!\d)|$)/.exec(kern);
  if (nurTag && Number(nurTag[1]) >= 1 && Number(nurTag[1]) <= 31) {
    for (let i = 0; i < 62; i++) {
      if (new Date(heute.getTime() + i * TAG_MS).getUTCDate() === Number(nurTag[1])) return i;
    }
  }
  const fest = ANLAESSE.find(([muster]) => muster.test(kern));
  if (fest) {
    const weihnachten = /weihnacht|christmas/.test(kern) && heute.getUTCMonth() === 11
      && [25, 26].includes(heute.getUTCDate());
    if (weihnachten) return 0;
    const diesmal = abstand(fest[3](jahr));
    return diesmal >= 0 ? diesmal : abstand(fest[3](jahr + 1));
  }
  const nurJahr = /\b((?:19|20)\d\d)\b/.exec(kern);
  if (nurJahr && Number(nurJahr[1]) !== jahr) return Number(nurJahr[1]) < jahr ? VORBEI : WEIT_WEG;
  const monat = new RegExp(`\\bi[mn]\\s+(${MONAT})\\b`).exec(kern);
  if (monat && datumAus(`1. ${monat[1]}`, jahr)?.datum?.getUTCMonth() !== heute.getUTCMonth()) {
    return WEIT_WEG;
  }
  const spaeter = new RegExp(`\\bi[mn]\\s+(?:${JAHRESZEIT})\\b|\\b(?:${NAECHST})\\s+(?:monat|jahr`
    + `|month|year|${JAHRESZEIT})s?\\b`);
  return spaeter.test(kern) ? WEIT_WEG : null;
}

/**
 * Die gemeinten Tage als Abstand zu *heute* (Mitternacht in UTC): [0] heute, [1] morgen,
 * [VORBEI] vergangen, ab 7 hinter der Vorhersage. [] heisst: kein Tag genannt.
 */
export function tageAus(text, heute) {
  const kern = falten(text).replace(/\s+/g, " ").trim();
  const wochentag = (heute.getUTCDay() + 6) % 7;          // Montag = 0
  const zurueck = VERGANGEN.exec(kern);
  if (zurueck && (/^vor\s|ago$/.test(zurueck[0]) || !new RegExp("\\b(?:heute|morgen|uebermorgen"
    + "|naechste\\w?|kommende\\w?|today|tomorrow|next)\\b").test(kern))) return [VORBEI];
  if (/\buebernaechste[nrs]?\s+woche\b|\bweek\s+after\s+next\b/.test(kern)) {
    return reihe(14 - wochentag, 21 - wochentag);
  }
  if (/\b(?:naechste|kommende)\s+woche\b|\bnext\s+week\b/.test(kern)) {
    const montag = 7 - wochentag;
    return montag < 7 ? reihe(montag, 7) : reihe(0, 7);
  }
  const spaeter = new RegExp(`\\bin\\s+(${N})\\s+(tag|woche|monat|jahr|day|week|month|year)`
    + "(?:en|e|n|s)?\\b").exec(kern);
  if (spaeter) {
    const lang = { tag: 1, day: 1, woche: 7, week: 7, monat: 30, month: 30, jahr: 365, year: 365 };
    return [menge(spaeter[1]) * lang[spaeter[2]]];
  }
  const folge = new RegExp(`\\b(?:naechsten|kommenden|next|coming)\\s+(${N})\\s+`
    + "(tage|woche|days|week)").exec(kern);
  if (folge) {
    return reihe(0, /^[td]/.test(folge[2]) ? Math.min(7, Math.max(1, menge(folge[1]))) : 7);
  }
  if (/\bnaechsten\s+tagen?\b|\bnext\s+(?:few\s+)?days\b|\b(?:diese|ganze|die)\s+woche\b/.test(kern)
      || /\b(?:this|all)\s+week\b|\b7[\s-]*(?:tage|days?)\b/.test(kern)) return reihe(0, 7);
  if (/wochenende|weekend/.test(kern)) {
    const naechstes = new RegExp(`\\b(${NAECHST})\\s+(?:wochenende|weekend)`).exec(kern);
    if (wochentag === 6 && !naechstes) return [0];        // am Sonntag ist noch Wochenende
    let samstag = (5 - wochentag + 7) % 7;
    if (naechstes && (!samstag || /^ueber/.test(naechstes[1]))) samstag += 7;
    return [samstag, samstag + 1];
  }
  const abstand = tagImKalender(kern, heute);
  if (abstand !== null) return [abstand];
  const tage = genannteTage(kern, wochentag);
  if (tage.length) return tage;
  return /\b(?:woche|week)\b|vorhersage|forecast/.test(kern) ? reihe(0, 7) : [];
}

// "in Koeln am 24. Dezember um 15 Uhr": Die Zeit gehoert nicht zum Ort.
const VOR = "(?:(?:am|vom|zum|bis|ab|den|der|dem|fuer|um|gegen|an|zu|im|in|die|on|at|by|for|until"
  + "|from|over|the|of|this)\\s+)*";
const ZEITANGABE = new RegExp([
  "\\b\\d{4}-\\d{1,2}-\\d{1,2}\\b",
  `\\b${VOR}(?:\\d{1,2}\\.\\s?\\d{1,2}(?:\\.\\d{2,4})?|\\d{1,2}\\.?\\s+(?:${MONAT})(?:\\s+\\d{4})?`
    + `|(?:${MONAT})\\s+\\d{1,2}(?:st|nd|rd|th)?(?:,?\\s+\\d{4})?`
    + "|\\d{1,2}(?:[:.]\\d\\d)?\\s*(?:uhr|am|pm))\\b",
  "\\bam\\s+\\d{1,2}\\b(?!\\s*\\S*\\d)",
  `\\b(?:in|vor)\\s+${N}\\s+(?:tag|woche|monat|jahr|stunde|day|week|month|year|hour)`
    + "(?:en|e|n|s)?\\b",
  `\\b${N}\\s+(?:day|week|month|year)s?\\s+ago\\b`,
  `\\b${VOR}(?:${NAECHST}|(?:letzte|vorige|vergangene|diese|ganze)[nrsm]?|last|this|all)\\s+`
    + `(?:few\\s+)?(?:${N}\\s+)?(?:${SPANNE}|${MONAT})\\b`,
  "\\bthe\\s+week\\s+after\\s+next\\b|\\b(?:the\\s+)?day\\s+after\\s+tomorrow\\b",
  `\\b${VOR}(?:${FEST})\\b`,
  `\\b${VOR}(?:vorgestern|gestern|heute|uebermorgen|yesterday|today|tomorrow|tonight)`
    + `(?:\\s+(?:morgen|${TEIL}))?\\b`,
  `\\b(?:(?:fuer|von|bis|ab|zum|am)\\s+)*morgen(?:\\s+(?:${TEIL}))?\\b`,
  `\\b${VOR}(?:wochenende|weekend|(?:${TAG})s?(?:\\s*(?:morgen|${TEIL}))?)\\b`,
  `\\bthis\\s+(?:${TEIL})\\b`,
  `\\bi[mn]\\s+(?:the\\s+)?(?:${MONAT}|${JAHRESZEIT}|moment|augenblick)\\b`,
  "\\b(?:zur\\s+zeit|zurzeit|momentan|gerade|jetzt|die\\s+woche|right\\s+now|now|currently)\\b",
].join("|"), "g");

/** Der Text ohne Zeitangaben, sonst wie geschrieben (mit Umlauten und Gross-/Kleinschreibung). */
export function ohneZeit(text) {
  const worte = String(text || "").split(/\s+/).filter(Boolean);
  const stellen = [];
  let kern = "";
  for (const wort of worte) {
    stellen.push(kern.length);
    kern += `${falten(wort)} `;
  }
  const weg = new Set();
  for (const m of kern.matchAll(ZEITANGABE)) {
    stellen.forEach((stelle, i) => {
      if (stelle >= m.index && stelle < m.index + m[0].length) weg.add(i);
    });
  }
  return worte.filter((_, i) => !weg.has(i)).join(" ");
}

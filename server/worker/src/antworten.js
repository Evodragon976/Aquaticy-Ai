// Antworten ohne Sprachmodell: feste Antworten, Rechnen, Zeit, Wetter, Kurse, Feiertage,
// Nachrichten und Wissen aus Wikipedia -- auch bei Tippfehlern.
//
// Reihenfolge: erst das, was sofort und sicher geht (Hallo, Danke, 3 * 4, Uhrzeit), dann
// die Dienste mit Live-Daten, dann Wikipedia. Jede Frage bekommt eine Antwort: findet
// sich nichts, sagt Aquaticy das ehrlich und nennt, wobei es helfen kann.

import { DATEN } from "./erzeugt.js";
import * as dienste from "./dienste.js";
import { erlaubteFehler, abstand, falten, musterFalten, woerter, woerterAusMuster,
  Wortschatz } from "./sprache.js";
import { ABSCHLUSS, EINSTIEG, besterSatz, eine, inhaltsWoerter, kernSaetze, saetze }
  from "./stil.js";
import { seiteAbrufen } from "./abruf.js";
import { ANLAESSE, datumAus, datumAntwort, einheitenAntwort, gespraechMehr, ohneTausender, ostern,
  prozentAntwort, sonneAntwort, tagInZone, uebersetzenAntwort, ungueltigText, weltzeitAntwort,
  zufallAntwort } from "./mehr.js";
import { ohneZeit, tageAus, VORBEI } from "./tage.js";
import { ECHTE_WOERTER } from "./woerter.js";

// -- Feste Antworten ----------------------------------------------------------
// Was die App kann, kann diese Fassung nur zum Teil. Diese Arten bekommen deshalb
// eigene Antworten -- die aus smalltalk.py sprechen von Websuche und Code-Modus.
const EIGENE = { __proto__: null,
  faehigkeiten: [
    "Ich beantworte deine Fragen: Wissen aus Wikipedia, Wetter, Nachrichten, Wechselkurse, "
      + "Feiertage, Rechnen, Datum und Uhrzeit. Frag einfach drauflos.",
    "Frag mich etwas! Ich schlage nach, rechne, sage dir das Wetter oder die neuesten "
      + "Nachrichten.",
    "Ich kenne mich aus mit Wissen, Wetter, Nachrichten, Kursen, Feiertagen und Zahlen. "
      + "Tippfehler sind kein Problem.",
  ],
  identitaet: [
    "Ich bin Aquaticy, ein KI-Assistent von Jonas. Wobei kann ich dir helfen?",
    "Ich heiße Aquaticy! Ich beantworte Fragen und schlage für dich nach.",
    "Aquaticy — so heiße ich. Frag mich etwas, ich suche dir die Antwort.",
  ],
  fremde_ki: [
    "Nein, ich bin Aquaticy — eine KI von Jonas.",
    "Ich bin Aquaticy, nicht der Assistent, den du meinst. Was möchtest du wissen?",
  ],
};

const EN = { __proto__: null,
  schoepfer: ["Jonas built me. I'm Aquaticy, your AI assistant.",
    "My developer is Jonas. He created Aquaticy so you get answers with real sources."],
  fremde_ki: ["No, I'm Aquaticy — an AI made by Jonas.",
    "I'm Aquaticy, not the assistant you mean. What would you like to know?"],
  identitaet: ["I'm Aquaticy, an AI assistant made by Jonas. How can I help?",
    "My name is Aquaticy! I answer questions and look things up for you."],
  mensch: ["I'm not a human but an AI — Aquaticy, made by Jonas.",
    // 16.4.5: auch fuer "Are you an AI?" -- dort hiess "No, ..." das Gegenteil.
    "I'm an artificial intelligence, not a human. My name is Aquaticy."],
  faehigkeiten: ["I answer your questions: knowledge from Wikipedia, weather, news, exchange "
    + "rates, public holidays, maths, date and time. Just ask.",
  "Ask me something! I look things up, calculate, and tell you the weather or the latest news."],
  wie_gehts: ["I'm doing well, thanks! How about you?",
    "All good here — ready for your questions. How are you?"],
  morgen: ["Good morning! What can I do for you today?", "Morning! How can I help?"],
  abend: ["Good evening! What would you like to know?", "Evening! How can I help?"],
  begruessung: ["Hello! How can I help you?", "Hi! What would you like to know?",
    "Hey! Ask me anything."],
  danke: ["You're welcome!", "Happy to help!", "Anytime — just ask if you need more."],
  gute_nacht: ["Good night! Sleep well.", "Sleep well — see you soon!"],
  abschied: ["Bye! See you soon.", "Take care!", "See you next time!"],
  lob: ["Thank you, that's kind!", "Thanks! Happy to help."],
  entschuldigung: ["No problem at all!", "All good — no worries."],
  wer_bin_ich: ["I don't know who you are — and I don't store anything about you."],
  alter: ["I don't have a birthday like you do — I'm a computer program."],
  herkunft: ["I live on the internet — on Cloudflare servers, to be exact."],
  sprachen: ["I speak German and English."],
  gefuehle: ["I don't have feelings, but I'm glad to help you."],
  lieblings: ["As an AI I have no favourites — but blue fits my name."],
  langeweile: ["How about a fun fact? Ask me about any topic, and I'll look it up."],
  test: ["Everything works! I'm here and ready.", "Pong! All good. What would you like to know?"],
  zustimmung: ["Great! Anything else?", "Alright. What's next?", "Okay! Just ask if you need more."],
};

// Englische Nachrichten, die smalltalk.py nicht kennt -- dieselben Arten.
const EN_MUSTER = { __proto__: null,
  schoepfer: "who\\s+(?:made|built|created|programmed|developed)\\s+you|who\\s+is\\s+your\\s+"
    + "(?:creator|developer|maker)",
  identitaet: "who\\s+are\\s+you|what\\s+(?:is|'s)\\s+your\\s+name|what\\s+are\\s+you",
  mensch: "are\\s+you\\s+(?:a\\s+)?(?:human|bot|robot|machine|ai|real|person)",
  faehigkeiten: "what\\s+can\\s+you\\s+do|how\\s+can\\s+you\\s+help(?:\\s+me)?|help",
  wie_gehts: "how\\s+are\\s+you(?:\\s+doing)?(?:\\s+today)?|how(?:'s|\\s+is)\\s+it\\s+going|"
    + "what'?s\\s+up|wassup|how\\s+do\\s+you\\s+do",
  morgen: "good\\s+morning|morning",
  abend: "good\\s+evening|evening",
  begruessung: "hello(?:\\s+there)?|hi(?:\\s+there)?|hey(?:\\s+there)?|howdy|greetings|"
    + "good\\s+(?:day|afternoon)",
  danke: "thanks?(?:\\s+you)?(?:\\s+(?:so\\s+much|very\\s+much|a\\s+lot))?|thx|ty|cheers|"
    + "many\\s+thanks",
  gute_nacht: "good\\s+night|nighty?\\s+night|sleep\\s+well",
  abschied: "goodbye|good\\s+bye|bye(?:\\s+bye)?|see\\s+(?:you|ya)(?:\\s+(?:later|soon))?|"
    + "take\\s+care|later",
  lob: "you(?:'re|\\s+are)\\s+(?:great|awesome|amazing|the\\s+best|smart|cool|nice)|"
    + "good\\s+(?:job|bot)|well\\s+done|i\\s+love\\s+you",
  entschuldigung: "sorry|my\\s+bad|oops|apologies",
  wer_bin_ich: "who\\s+am\\s+i|do\\s+you\\s+know\\s+me",
  alter: "how\\s+old\\s+are\\s+you|when\\s+were\\s+you\\s+born",
  herkunft: "where\\s+(?:are\\s+you\\s+from|do\\s+you\\s+live)",
  gefuehle: "do\\s+you\\s+have\\s+feelings|are\\s+you\\s+(?:happy|sad|tired|lonely)",
  langeweile: "i(?:'m|\\s+am)\\s+bored|bored",
  zustimmung: "ok(?:ay)?|alright|got\\s+it|nice|great|cool|perfect|sure|understood",
};

function verbund(muster) {
  return new RegExp(`^(?:${musterFalten(muster)})$`, "i");
}

const ARTEN = DATEN.smalltalk.map((art) => ({
  name: art.name,
  muster: verbund(art.muster),
  en: EN_MUSTER[art.name] ? verbund(EN_MUSTER[art.name]) : null,
  antworten: EIGENE[art.name] || art.antworten,
  nichtBeiOffenerFrage: art.nicht_bei_offener_frage,
}));

const ANREDE = new RegExp(musterFalten(DATEN.anrede), "i");

// -- Stichwoerter der Dienste -------------------------------------------------
const STICH = { __proto__: null,
  wetter: ["wetter", "regen", "regnet", "regnen", "schnee", "schneit", "gewitter", "vorhersage",
    "wettervorhersage", "temperatur", "temperaturen", "sonnig", "bewoelkt", "weather", "rain",
    "raining", "snow", "forecast", "temperature", "sunny"],
  zeit: ["uhrzeit", "spaet", "uhr", "datum", "wochentag", "time", "date", "kalenderwoche"],
  nachrichten: ["nachrichten", "news", "neuigkeiten", "schlagzeilen", "tagesschau", "headlines",
    "meldungen", "aktuelles"],
  feiertage: ["feiertag", "feiertage", "feiertagen", "holiday", "holidays", "ostern",
    "weihnachten", "pfingsten", "karfreitag", "ostermontag", "pfingstmontag", "himmelfahrt",
    "fronleichnam", "neujahr", "reformationstag", "allerheiligen", "christmas", "easter",
    "einheit", "buss", "bettag", "ascension", "whit", "pentecost"],
  kurse: ["kurs", "wechselkurs", "umrechnen", "exchange", "rate", "waehrung", "currency"],
};

// 16.4.5: "Wird es windig in Kiel?", "Brauche ich einen Regenschirm in München?", "Ist es
// heute neblig?" bekamen vorher kein Wetter. Nur genau -- "neben" ist kein "nebel".
const WETTER_GENAU = new Set(["windig", "wind", "sturm", "stuermisch", "frost", "glatteis",
  "nebel", "neblig", "nebelig", "hagel", "hagelt", "regenschirm", "schirm", "sonnencreme",
  "regenwahrscheinlichkeit", "niederschlag", "gewittert", "nieselt", "nieselregen"]);
// 20.2.4 (wie standard.py): Fragen, die nur so aehnlich klingen. "Um wie viel Uhr beginnt das
// Spiel?" bekam die Uhrzeit von jetzt, "Wer hat den Regenschirm erfunden?" das Wetter,
// "Wie lösche ich Nachrichten?" die Schlagzeilen und "Warum feiern wir Ostern?" ein Datum.
const NUN = "(?:\\s+(?:es|gerade|jetzt|nun|denn|eigentlich|hier|bitte|genau|aktuell|momentan|heute|mal"
  + "|ungefaehr|etwa|dort|da|drueben|sagen|nennen|verraten|zeigen|bei\\s+(?:uns|mir|dir)"
  + "|in\\s+(?:deutschland|berlin)))*$";
const UHRZEIT_JETZT = new RegExp("(?<!um )\\b(?:wie\\s*spaet|wie\\s*viel\\s+uhr|wieviel\\s+uhr)"
  + "(?:\\s+(?:ist(?:\\s+es)?|ists|haben\\s+wir|hast\\s+du|isses|es\\s+ist|wir\\s+haben))?" + NUN
  + "|(?<!zu welcher )\\buhrzeit(?:\\s+(?:ist(?:\\s+es)?|haben\\s+wir|hast\\s+du))?" + NUN
  + "|\\bwhat\\s+time\\s+(?:is\\s+it|it\\s+is|do\\s+(?:you|we)\\s+have|have\\s+you\\s+got)\\b"
  + "|\\bcurrent\\s+time\\b|\\bwhat(?:'?s|\\s+is)\\s+the\\s+(?:exact\\s+)?time(?:\\s+(?:now|here|please"
  + "|right\\s+now))?$");
const ANDERER_TAG = new RegExp("\\bwelche[rs]?\\s+(?:tag|datum|jahr)\\s+(?:(?:ist|war|waere|wird|gilt)"
  + "\\s+(?:der|die|das|am|zum|fuer|mein|dein|euer|ihr|besser|gut|guenstig|ideal|frei)\\b"
  + "|(?!ist\\b|war\\b|wir\\b|haben\\b|hatten\\b|wird\\b|heute\\b|es\\b|gerade\\b|jetzt\\b|morgen\\b"
  + "|uebermorgen\\b|gestern\\b|vorgestern\\b|in\\b|vor\\b|naechste|letzte|kommende)\\w+)"
  + "|\\b(?:what|which)\\s+(?:day|date|year)\\s+(?:(?:is|was)\\s+(?:the\\s+(?!day\\b|date\\b)|a\\b|an\\b"
  + "|best\\b|good\\b|my\\b|your\\b|his\\b|her\\b)|(?!is\\b|was\\b|it\\b|are\\b|do\\b|will\\b|today\\b"
  + "|tomorrow\\b|yesterday\\b|the\\b|of\\b)\\w+)"
  + "|\\bthe\\s+date\\s+of\\s+(?!today|tomorrow|yesterday)");
const WISSENSFRAGE = new RegExp("^(?:(?:warum|wieso|weshalb|wozu|woher|wovon|wer|seit\\s+wann"
  + "|wie\\s+(?:entsteh|feier)\\w*|why|who|how\\s+(?:do|did)|since\\s+when)\\b"
  + "|was\\s+(?:ist|sind|bedeutet|bedeuten|heisst|feiert|feiern|passiert\\w*|isst|macht)\\b"
  + "|what\\s+(?:is|are|does|do)\\b)");
const NACH_DEM_TAG = /\b(?:wann|datum|tage?|when|date|days?|naechste\w*|next)\b/;
const KEINE_NEWS = new RegExp("\\b(?:(?:loesch|schick|verschick|empfang|empfaeng|moderier|stummschalt"
  + "|blockier|archivier|wiederherstell|weiterleit|markier)\\w*|versenden|senden|sendezeit"
  + "|sprecher\\w*|delete|send|forward)\\b|\\bnachrichten?\\s+(?:\\w+\\s+)?(?:auf|bei|ueber|per|in|mit)"
  + "\\s+(?:whatsapp|signal|telegram|instagram|snapchat|sms|messenger)\\b"
  + "|^wann\\s+(?:laeuft|laufen|kommt|kommen|beginnt|beginnen|faengt)\\b"
  + "|^wer\\s+(?:liest|spricht|moderiert|macht)\\b|^wie\\s+lange\\s+(?:dauert|geht|laeuft)\\b"
  + "|^(?:was|wer)\\s+(?:ist|sind|bedeutet)\\s+(?:die|eine|der)?\\s*(?:tagesschau|nachricht"
  + "|schlagzeilen?)$"
  // 20.2.5 (wie standard.py): Fragen ueber Nachrichten und eigene Nachrichten.
  + "|\\bfake[\\s-]*news\\b|\\bfox\\s+news\\b|^(?:wem|wen|warum|wieso|weshalb|woher|wozu|who|why)\\b"
  + "|^(?:was|what)\\s+(?:ist|sind|macht|bedeutet|bedeuten|is|are|makes)\\s+(?:gute\\s+|schlechte\\s+"
  + "|good\\s+|a\\s+|an\\s+)?(?:nachrichten?|neuigkeiten|news|headlines?)$"
  + "|^(?:ist|sind|is|are)\\s+(?!there\\b).*\\b(?:serioes|vertrauenswuerdig|reliable|biased|echt|real"
  + "|wichtig|important)\\b|\\b(?:schreib|bekomm|erhalt|sende|lies|beantwort)\\w*\\b"
  + "|\\bnachricht\\s+(?:an|von|fuer)\\b");
/** Nachrichten von frueher hat keine Quelle. */
const NEWS_FRUEHER = new RegExp("\\bvorgestern\\b|\\b(?:letzte|vorige|vergangene)[nsrm]?\\s+(?:monat|jahr"
  + "|sommer|winter|fruehling|herbst)\\w*|\\bvor\\s+\\S+\\s+(?:monat|jahr)\\w*|\\blast\\s+(?:month|year"
  + "|summer|winter)\\b|\\b\\w+\\s+(?:months?|years?)\\s+ago\\b");
const NEWS_DAVOR = new Set(["ueber", "zu", "zum", "zur", "von", "vom", "aus", "bei", "in", "im", "mit",
  "about", "on", "from", "with", "at", "for"]);

/** Das Thema hinter "Nachrichten über ...", "Was gibt es Neues bei ...", im Original geschrieben. */
function newsThema(text) {
  const worte = ohneZeit(String(text).replace(/[?!.]+\s*$/, "").trim()).split(/\s+/);
  const stelle = worte.findIndex((wort, i) => NEWS_DAVOR.has(falten(worte[i + 1] || ""))
    && (/^(?:neues|new)$/i.test(wort) || enthaelt(woerter(wort), STICH.nachrichten)));
  if (stelle < 0) return "";
  const thema = worte.slice(stelle + 2).join(" ").slice(0, 80);
  const kern = falten(thema);
  return kern.length < 2 || NEWS_ALLGEMEIN.test(kern) || dienste.RESSORTS.includes(kern) ? "" : thema;
}
const NEWS_ALLGEMEIN = /^(?:heute|jetzt|gerade|today|now|welt|world|(?:der|the)\s+(?:welt|world)|deutschland|germany|tagesschau|(?:the\s+)?news|nachrichten|politik)$/;
const WETTER_JETZT = new RegExp("\\b(?:heute|morgen|uebermorgen|wochenende|jetzt|gerade|draussen"
  + "|montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag|today|tomorrow|tonight|now"
  + "|outside|weekend)\\b");
const GRAD_FRAGE = new RegExp("\\b(?:wie\\s+(?:warm|heiss|kalt|kuehl)|(?:wie\\s*viel|bei\\s+wie\\s*viel)"
  + "\\s+grad|temperatur|how\\s+(?:warm|hot|cold)|temperature|sturm)\\b");
const KEIN_WETTER = new RegExp("\\b(?:erdinner\\w*|kreis|dreieck|viereck|quadrat|winkel|sonne|mond|mars|merkur"
  + "|venus|jupiter|saturn|uranus|neptun|pluto|weltall|weltraum|erdkern|lava|magma|koerper\\w*"
  + "|fieber|bad|badewasser|ofen|backofen|kuehlschrank|gefrierschrank|stickstoff|sauna|kaffee|tee"
  + "|bier|wein|motor|kerze|feuer|eisen|gold|kupfer|blei|stahl|glas|schmilzt|schmelzpunkt|siedet"
  + "|siedepunkt|gefriert|gefrierpunkt|sun|moon|oven|fridge|freezer|circle|triangle|angle|fever"
  + "|bastille)\\b");
const SACHE_STATT_WETTER = new RegExp("\\b(?:erfunden|erfand|erfinder|entdeckt|invented|kaufen?"
  + "|kostet|kosten|preis|reparier\\w*|bastel\\w*|malen?|zeichn\\w*|marke|buy|cost|price)\\b"
  + "|^(?:wer\\s+hat|wann\\s+(?:wurde|wurden)|wie\\s+lange\\s+dauert|who\\s+invented)\\b");

/** Klingt nach Wetter, fragt aber nach einer Sache -- ohne Ort und ohne Tag. */
function keinWetter(text, kern) {
  if (WETTER_JETZT.test(kern)) return false;
  if (GRAD_FRAGE.test(kern) && KEIN_WETTER.test(kern)) return true;
  return SACHE_STATT_WETTER.test(kern) && !/(?:^|\s)(?:in|bei)\s+\p{Lu}/u.test(text);
}
const WETTER_SATZ = /\bfriert\s+es\b|\bes\s+friert\b|\b(?:need|bring|take)\s+an?\s+umbrella\b|\bis\s+it\s+(?:going\s+to\s+be\s+)?(?:windy|foggy|snowing|freezing|stormy)\b/;

// Echte Woerter, die einem Stichwort aehneln, aber etwas anderes meinen.
const KEIN_TIPPFEHLER = new Set(["wetten", "wette", "vetter", "kurz", "kurze", "kurzem",
  "kuss", "kurse", "uhren", "date", "datei", "dateien", "news", "regel", "regeln", "rat",
  "rate", "raten", "regal", "neuen", "neues", "time", "times", "seen",
  // 17.1.1: englische Woerter, die vorher "verbessert" wurden ("next" -> "nett", "show" -> "snow",
  // "root" -> "robot", "moon" -> "moin", "tonight" -> "to night").
  "next", "these", "tonight", "will", "must", "root", "moon", "feeling", "tell", "show", "prime",
  "tall", "coat", "those"]);

const FRAGEWOERTER = ["was", "wer", "wie", "wo", "wann", "warum", "wieso", "weshalb", "welche",
  "welcher", "welches", "woher", "wohin", "wieviel", "wieviele", "viel", "viele", "ist", "sind",
  "war", "waren", "hat", "haben", "kann", "kannst", "gibt", "es", "heute", "morgen",
  "uebermorgen", "in", "der", "die", "das", "den", "dem", "ein", "eine", "einen", "mir", "mich",
  "bitte", "und", "oder", "von", "fuer", "zu", "nach", "mit", "bei", "aus", "ueber", "what",
  "who", "how", "where", "when", "why", "which", "is", "are", "the", "a", "an", "of", "for",
  "to", "in", "on", "at", "me", "please", "today", "tomorrow", "erklaere", "erklaer", "sag",
  "zeig", "nenn", "neueste", "neuesten", "letzte", "aktuelle", "aktuellen", "naechste",
  "naechster", "naechsten", "wird", "werden", "wetter", "regnet"];

const WORTSCHATZ = new Wortschatz([
  ...DATEN.smalltalk.flatMap((art) => woerterAusMuster(art.muster)),
  ...Object.values(EN_MUSTER).flatMap(woerterAusMuster),
  ...Object.values(STICH).flat(),
  ...FRAGEWOERTER,
], ECHTE_WOERTER);
for (const wort of KEIN_TIPPFEHLER) WORTSCHATZ.dazu(wort);

/** Wie smalltalk.normalisieren: gefaltet, ohne Satzzeichen an den Enden, ohne Anrede. */
export function normalisieren(text) {
  let t = falten(text).split(/\s+/).filter(Boolean).join(" ");
  const raender = /^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu;
  t = t.replace(raender, "");
  t = t.replace(ANREDE, "").trim();
  return t.replace(raender, "");
}

/** Die Art einer einfachen Nachricht -- erst wie geschrieben, dann mit Tippfehlern. */
export function artVon(text, { frageOffen = false } = {}) {
  const kern = normalisieren(text);
  if (!kern || kern.length > 80) return null;
  const versuche = [kern];
  const alt = kern.split(" ");
  // Wie viele Woerter umgedeutet werden ("wiegehts" -> "wie gehts" zaehlt als eines)
  const geaendert = alt.filter((w) => WORTSCHATZ.varianten(w).some((v) => v !== w)).length;
  // Mehr als die Haelfte umgedeutet (bei einem Wort: mehr als das eine)? Dann ist das
  // keine Plauderei mehr, sondern geraten.
  if (geaendert && geaendert <= Math.max(1, Math.floor(alt.length / 2))) {
    for (const variante of WORTSCHATZ.varianten(kern)) {
      const neu = normalisieren(variante);
      if (neu !== kern) versuche.push(neu);
    }
  }
  for (const versuch of versuche) {
    for (const art of ARTEN) {
      if (art.nichtBeiOffenerFrage && frageOffen) continue;
      if (art.muster.test(versuch) || (art.en && art.en.test(versuch))) return art;
    }
  }
  return null;
}

const zuletzt = new Map();

/** Eine zufaellige Antwort -- nie dieselbe wie beim letzten Mal (je Worker-Instanz). */
export function waehle(liste, schluessel, zufall = Math.random) {
  const vorher = zuletzt.get(schluessel);
  const auswahl = liste.length > 1 ? liste.filter((a) => a !== vorher) : liste;
  const antwort = auswahl[Math.floor(zufall() * auswahl.length)] || liste[0];
  zuletzt.set(schluessel, antwort);
  return antwort;
}

// Was smalltalk.py nicht kennt, ein Gespraech aber oft hat: Witze und wie es einem geht.
const WITZE = { __proto__: null,
  de: ["Was macht ein Pirat am Computer? Er drückt die Enter-Taste. 🏴‍☠️",
    "Warum können Geister so schlecht lügen? Weil man durch sie hindurchsieht.",
    "Treffen sich zwei Magneten. Sagt der eine: „Was soll ich heute bloß anziehen?“",
    "Wie nennt man einen Bumerang, der nicht zurückkommt? Stock.",
    "Was ist rot und schlecht für die Zähne? Ein Ziegelstein.",
    "Warum gehen Ameisen nicht in die Kirche? Sie sind in Sekten."],
  en: ["Why don't skeletons fight each other? They don't have the guts.",
    "What do you call a fake noodle? An impasta.",
    "Why did the scarecrow win an award? He was outstanding in his field.",
    "I told my computer a joke about UDP. I'm not sure it got it."],
};
// 20.2.5: nur ganze Woerter. "Ich bin Krankenschwester" und "I am Bill" bekamen vorher
// "Gute Besserung!", "Ich bin unglücklich" ein "Das freut mich!".
const BEFINDEN = [
  [/(?<![\w-])(?:muede|erschoepft|tired|exhausted)(?![\w-])/, ["Dann gönn dir eine Pause – ein Glas Wasser und kurz "
    + "frische Luft wirken oft Wunder. Kann ich dir noch schnell bei etwas helfen?",
  "Then take a break – a glass of water and some fresh air often help. Anything I can quickly do for you?"]],
  [/(?<![\w-])(?:traurig|einsam|ungluecklich|niedergeschlagen|sad|lonely|unhappy)(?![\w-])/, ["Das tut mir leid. Magst du erzählen, was los ist? Wenn es "
    + "dir richtig schlecht geht, hilft die Telefonseelsorge rund um die Uhr: 0800 111 0 111.",
  "I'm sorry to hear that. Want to talk about it? If you're really struggling, please reach "
    + "out to someone you trust or a local helpline."]],
  [/(?<![\w-])(?:gestresst|im\s+stress|stressed)(?![\w-])/, ["Stress ist anstrengend. Atme einmal tief durch und nimm dir "
    + "eine Sache nach der anderen vor. Womit fangen wir an?",
  "Stress is exhausting. Take a deep breath and tackle one thing at a time. Where do we start?"]],
  [/(?<![\w-])(?:hungrig|hungry)(?![\w-])/, ["Dann wird's Zeit für was Leckeres! Frag mich ruhig nach einem "
    + "Rezept, zum Beispiel: *Was ist Kaiserschmarrn?*", "Time for something tasty! Ask me about "
    + "a dish, for example: *What is pad thai?*"]],
  [/(?<![\w-])(?:gluecklich|froh|gut\s+drauf|happy)(?![\w-])|^great$/, ["Das freut mich! Was hat dir den Tag schön gemacht?",
    "That's great to hear! What made your day?"]],
  [/(?<![\w-])(?:krank|erkaeltet|sick|ill)(?![\w-])/, ["Gute Besserung! Ruh dich aus und trink genug. Wenn es nicht "
    + "besser wird, frag lieber einen Arzt.", "Get well soon! Rest and drink enough. If it doesn't "
    + "get better, please see a doctor."]],
];

const GUT_SO = ["Das ist schön zu hören! Was kann ich für dich tun?",
  "That's good to hear! What can I do for you?"];

/** Die Antwort auf "ich bin ..." -- 20.2.5: "nicht glücklich" ist nicht glücklich. */
function befinden(wie) {
  const verneint = /^(?:gar\s+|ueberhaupt\s+)?(?:nicht|not)\s+(?:mehr\s+|so\s+|very\s+|really\s+)?/;
  const treffer = BEFINDEN.find(([muster]) => muster.test(wie.replace(verneint, "")));
  if (!treffer || !verneint.test(wie)) return treffer?.[1];
  return /gluecklich/.test(treffer[0].source) && !/ungluecklich/.test(treffer[0].source)
    ? BEFINDEN[1][1] : GUT_SO;
}

function gespraech(text, sprache, zufall) {
  // Erst wie geschrieben, dann mit verbesserten Tippfehlern
  for (const kern of new Set([normalisieren(text), normalisieren(WORTSCHATZ.verbessern(text))])) {
    if (/^(?:(?:erzaehl|erzaehle|sag|kennst\s+du)\s+(?:mir\s+)?(?:mal\s+)?(?:einen|nen|'nen)?\s*witz|witz|noch\s+(?:einen|ein)\s+witz|(?:tell\s+me\s+)?a\s+joke|joke|another\s+one)\b/.test(kern)) {
      return { art: "witz", text: waehle(WITZE[sprache], `witz:${sprache}`, zufall) };
    }
    const m = /^(?:ich\s+bin|mir\s+ist|bin|i\s+am|i'm|im)\s+(?:so\s+|sehr\s+|total\s+|echt\s+|voll\s+|ziemlich\s+)?(.{2,30})$/.exec(kern);
    const treffer = m && befinden(m[1]);
    if (treffer) return { art: "befinden", text: treffer[sprache === "en" ? 1 : 0] };
    const mehr = gespraechMehr(kern, sprache, zufall);
    if (mehr) return { art: "gespraech", text: mehr };
  }
  return null;
}

export function plauderei(text, { sprache = "de", frageOffen = false, zufall } = {}) {
  const art = artVon(text, { frageOffen });
  if (!art) return gespraech(text, sprache, zufall)?.text || "";
  const liste = sprache === "en" ? (EN[art.name] || art.antworten) : art.antworten;
  return waehle(liste, `${sprache}:${art.name}`, zufall);
}

// -- Hilfen -------------------------------------------------------------------
/** Kommt eines der Stichwoerter vor -- genau oder mit einem kleinen Tippfehler? */
export function enthaelt(liste, stichwoerter) {
  for (const wort of liste) {
    if (stichwoerter.includes(wort)) return wort;
  }
  for (const wort of liste) {
    if (KEIN_TIPPFEHLER.has(wort) || ECHTE_WOERTER.has(wort) || /\d/.test(wort)) continue;
    const grenze = erlaubteFehler(wort.length);
    if (!grenze) continue;
    for (const stich of stichwoerter) {
      if (stich.length < 5 || stich[0] !== wort[0]) continue;
      if (abstand(wort, stich, grenze) <= grenze) return stich;
    }
  }
  return "";
}

const zahl = (wert, sprache = "de", stellen = 2) => Number(wert).toLocaleString(
  sprache === "en" ? "en-GB" : "de-DE", { maximumFractionDigits: stellen });

const sp = (sprache, de, en) => (sprache === "en" ? en : de);

// -- Rechnen ------------------------------------------------------------------
const RECHEN_VORN = /^(?:was\s+(?:ist|ergibt|gibt|sind|macht)|wie\s*viel\s+(?:ist|sind|ergibt|macht|gibt)|rechne(?:\s+mal)?(?:\s+aus)?|berechne(?:\s+mir)?|ausrechnen|what(?:'s|\s+is)|calculate|compute|how\s+much\s+is)\s+/;

/** Ein Rechenausdruck aus normalem Text -- oder "" wenn es keiner ist. */
export function rechenAusdruck(text, zahlen = "de") {
  // "!" am Ende bleibt, wenn es direkt an einer Zahl haengt: "5!" ist die Fakultaet
  let t = falten(text).trim().replace(/(?:[?=]|(?<!\d)!)+\s*$/, "").trim();
  // 20.2.5: Tausenderpunkte zuerst -- "15 % von 1.000.000" rechnete mit 1000, "0.125 * 8" mit 125.
  t = ohneTausender(t, zahlen);
  t = t.replace(RECHEN_VORN, "");
  // 17.1.1: "20 percent of 250 dollars", "15% of $80" -- vorher keine Antwort.
  t = t.replace(/[$€£]\s*(?=\d)/g, "").replace(/(\d)\s*(?:euros?|eur|dollars?|usd|pounds?)\b/g, "$1");
  // "15 % von 80": eigenes Zeichen, damit die Antwort es wieder so zeigen kann
  t = t.replace(/(\d+(?:[.,]\d+)?)\s*(?:%|prozent|percent)\s*(?:von|of)\s*(\d+(?:[.,]\d+)?)/g,
    "$1%$2");
  // 16.4.5: Waehrung hinter einer Zahl und "die Wurzel" -- vorher keine Antwort.
  t = t.replace(/(\d)\s*(?:€|euro|eur|dollar|\$)(?=\s|$|[+\-*/)])/g, "$1")
    .replace(/\b(?:die|the)\s+(?=(?:quadrat)?wurzel|square\s+root)/g, "");
  t = t.replace(/(?:quadrat)?wurzel\s+(?:aus|von)\s+(\d+(?:[.,]\d+)?)|square\s+root\s+of\s+(\d+(?:[.,]\d+)?)|sqrt\s*\(?\s*(\d+(?:[.,]\d+)?)\s*\)?|√\s*(\d+(?:[.,]\d+)?)/g,
    (_, a, b, c, d) => `sqrt(${a || b || c || d})`);
  // Funktionen und Konstanten: "sinus von 30", "log 100", "pi mal 2", "5 fakultaet"
  t = t
    .replace(/\b(?:sinus|sin)\s*(?:von|of)?\s*\(?\s*(\d+(?:[.,]\d+)?)\s*\)?(?:\s*grad)?/g, "sin($1)")
    .replace(/\b(?:kosinus|cosinus|cos)\s*(?:von|of)?\s*\(?\s*(\d+(?:[.,]\d+)?)\s*\)?(?:\s*grad)?/g, "cos($1)")
    .replace(/\b(?:tangens|tan)\s*(?:von|of)?\s*\(?\s*(\d+(?:[.,]\d+)?)\s*\)?(?:\s*grad)?/g, "tan($1)")
    .replace(/\b(?:logarithmus|log|lg)\s*(?:von|of)?\s*\(?\s*(\d+(?:[.,]\d+)?)\s*\)?/g, "log($1)")
    .replace(/\b(?:ln|natuerlicher\s+logarithmus)\s*(?:von|of)?\s*\(?\s*(\d+(?:[.,]\d+)?)\s*\)?/g, "ln($1)")
    .replace(/\b(?:fakultaet\s+von|factorial\s+of)\s+(\d+)|\b(\d+)\s+(?:fakultaet|factorial)\b/g, (_, a, b) => `${a || b}!`)
    .replace(/π|\bpi\b/g, "pi");
  // 16.4.5: "27 hoch 1/3" ergab 9 -- mit "hoch" ist der ganze Bruch der Exponent.
  t = t.replace(/\bhoch\s+(-?\d+)\s*\/\s*(\d+)/g, "hoch ($1/$2)");
  t = t
    .replace(/\bgeteilt\s+durch\b|\bdurch\b|\bdivided\s+by\b|÷|\s:\s/g, "/")
    .replace(/\bmal\b|\btimes\b|\bmultipliziert\s+mit\b|×|\bx\b/g, "*")
    .replace(/\bplus\b|\bund\b/g, "+")
    .replace(/\bminus\b|\bweniger\b/g, "-")
    .replace(/\bhoch\b|\bto\s+the\s+power\s+of\b|\*\*/g, "^");
  // Dezimalkomma: "3,5" -> "3.5"
  t = t.replace(/(\d),(\d)/g, "$1.$2");
  t = t.replace(/\s+/g, "");
  const ohneNamen = t.replace(/sqrt|sin|cos|tan|log|ln|pi/g, "");
  if (!/^[\d.+\-*/^()%!]+$/.test(ohneNamen) || !/\d|pi/.test(t)) return "";
  if (!/[+\-*/^%!]|sqrt|sin|cos|tan|log|ln/.test(t.replace(/^-/, ""))) return "";
  return t;
}

/** Winkelfunktionen: 0,49999999999999994 ist gemeint als 0,5. */
const runde = (x) => Math.round(x * 1e12) / 1e12;

/** Rechnet + - * / ^ ! ( ), sqrt, sin/cos/tan (Grad), log, ln und pi -- ohne eval. */
export function rechne(ausdruck) {
  let i = 0;
  const s = ausdruck;
  const fehler = () => { throw new Error("kein Ausdruck"); };
  function zahlLesen() {
    const m = /^\d+(?:\.\d+)?|^\.\d+/.exec(s.slice(i));
    if (!m) fehler();
    i += m[0].length;
    return Number(m[0]);
  }
  // 20.2.5: Das Vorzeichen gilt fuer die ganze Potenz -- "-5^2" ist -25, vorher kam 25.
  function vorzeichen() {
    if (s[i] === "-") { i++; return -vorzeichen(); }
    if (s[i] === "+") { i++; return vorzeichen(); }
    return potenz();
  }
  function faktor() {
    const name = /^(sqrt|sin|cos|tan|log|ln|pi)/.exec(s.slice(i));
    if (name) {
      i += name[1].length;
      if (name[1] === "pi") return Math.PI;
      const w = faktor();
      const bogen = (w * Math.PI) / 180;   // Winkel in Grad, wie man sie meist meint
      switch (name[1]) {
        case "sqrt": if (w < 0) fehler(); return Math.sqrt(w);
        case "sin": return runde(Math.sin(bogen));
        case "cos": return runde(Math.cos(bogen));
        case "tan": if (Math.abs(((w % 180) + 180) % 180 - 90) < 1e-9) fehler(); return runde(Math.tan(bogen));
        case "log": if (w <= 0) fehler(); return Math.log10(w);
        default: if (w <= 0) fehler(); return Math.log(w);
      }
    }
    if (s[i] === "(") {
      i++;
      const w = summe();
      if (s[i] !== ")") fehler();
      i++;
      return w;
    }
    return zahlLesen();
  }
  function potenz() {
    let basis = faktor();
    while (s[i] === "!") {
      i++;
      if (!Number.isInteger(basis) || basis < 0 || basis > 170) fehler();
      let f = 1;
      for (let n = 2; n <= basis; n++) f *= n;
      basis = f;
    }
    if (s[i] === "^") { i++; return basis ** vorzeichen(); }
    return basis;
  }
  function produkt() {
    let w = vorzeichen();
    while (s[i] === "*" || s[i] === "/" || s[i] === "%") {
      const op = s[i++];
      const r = vorzeichen();
      if (op === "/" && r === 0) throw new Error("durch null");
      w = op === "*" ? w * r : op === "/" ? w / r : (w / 100) * r;
    }
    return w;
  }
  function summe() {
    let w = produkt();
    while (s[i] === "+" || s[i] === "-") {
      const op = s[i++];
      const r = produkt();
      w = op === "+" ? w + r : w - r;
    }
    return w;
  }
  if (s.length > 200) fehler();
  const ergebnis = summe();
  if (i !== s.length || !Number.isFinite(ergebnis)) fehler();
  return ergebnis;
}

const GRENZE_GANZ = 2n ** 4096n;

/** Nur ganze Zahlen mit + - * ^ und Klammern: exakt mit BigInt (16.4.5).
 *  123456789 × 987654321 ergab vorher ...260 statt ...269 (Gleitkomma). */
export function rechneGanz(s) {
  if (s.length > 200 || !/^[\d+\-*^()]+$/.test(s)) return null;
  let i = 0;
  const fehler = () => { throw new Error("kein Ausdruck"); };
  // 20.2.5: "(9^4096)^4096" rechnete fuenf Sekunden und schickte 42 MB. Bis rund 1200 Stellen.
  const klein = (w) => (w > GRENZE_GANZ || w < -GRENZE_GANZ ? fehler() : w);
  const summe = () => {
    let wert = produkt();
    while (s[i] === "+" || s[i] === "-") { const op = s[i++]; const r = produkt(); wert = op === "+" ? wert + r : wert - r; }
    return wert;
  };
  const produkt = () => {
    let wert = vorzeichen();
    while (s[i] === "*") { i++; wert = klein(wert * vorzeichen()); }
    return wert;
  };
  const potenz = () => {
    const basis = einzeln();
    if (s[i] !== "^") return basis;
    i++;
    const hoch = vorzeichen();
    if (hoch < 0n || hoch > 4096n || BigInt(basis.toString(2).length) * hoch > 8192n) fehler();
    return klein(basis ** hoch);
  };
  const vorzeichen = () => {
    if (s[i] === "-") { i++; return -vorzeichen(); }
    if (s[i] === "+") { i++; return vorzeichen(); }
    return potenz();
  };
  const einzeln = () => {
    if (s[i] === "(") { i++; const w = summe(); if (s[i++] !== ")") fehler(); return w; }
    const m = /^\d+/.exec(s.slice(i)); if (!m) fehler(); i += m[0].length; return BigInt(m[0]);
  };
  try {
    const wert = summe();
    return i === s.length ? wert : null;
  } catch {
    return null;
  }
}

// 17.1.1: Gleitkomma kennt nur etwa 15 gueltige Stellen. "1,5 * 10^30" zeigte vorher
// "1.500.000.000.000.000.200.000.000.000.000", winzige Ergebnisse wurden 0.
function rechenZahl(wert, sprache) {
  const w = Number(wert);
  if (w && Number.isFinite(w) && (Math.abs(w) >= 1e15 || Math.abs(w) < 5e-11)) {
    const [m, e] = w.toExponential(6).split("e");
    const mantisse = m.replace(/\.?0+$/, "").replace(".", sprache === "en" ? "." : ",");
    const hoch = String(Number(e)).replace(/[0-9-]/g, (z) => "⁰¹²³⁴⁵⁶⁷⁸⁹"["0123456789".indexOf(z)] ?? "⁻");
    return `${mantisse} · 10${hoch}`;
  }
  return zahl(w, sprache, 10);
}

/** "24/7" und "9/11" sind feste Ausdruecke, "08/15" auch -- keine Rechnungen (20.2.5). */
const REDEWENDUNG = /^(?:was\s+(?:ist|bedeutet|heisst)|what(?:'s|\s+(?:is|does)))\s+(?:24\s*\/\s*7|9\s*\/\s*11|0\d\s*\/\s*\d+)(?!\d)/;

function rechenAntwort(text, sprache, zahlen = sprache) {
  if (REDEWENDUNG.test(falten(text).trim())) return null;
  const ausdruck = rechenAusdruck(text, zahlen);
  if (!ausdruck) return null;
  try {
    const ganz = rechneGanz(ausdruck);
    const ergebnis = ganz !== null && (ganz > BigInt(Number.MAX_SAFE_INTEGER) || ganz < -BigInt(Number.MAX_SAFE_INTEGER))
      ? ganz.toLocaleString(sprache === "en" ? "en-GB" : "de-DE")
      : rechenZahl(rechne(ausdruck), sprache);
    const schoen = ausdruck.replace(/\./g, sprache === "en" ? "." : ",")
      .replace(/\*/g, " × ").replace(/\//g, " : ").replace(/\+/g, " + ")
      .replace(/(?<=\d|\))-/g, " − ").replace(/\^/g, " ^ ")
      .replace(/%/g, sp(sprache, " % von ", " % of ")).replace(/pi/g, "π").replace(/sqrt/g, "√");
    const satz = eine(sp(sprache, ["Das ergibt", "Das macht", "Ergebnis:", "Gerechnet:"],
      ["That's", "The result is", "That makes"]), `rechnen:${sprache}`);
    return { text: `${satz} **${ergebnis}**${satz.endsWith(":") ? "" : "."}\n\n`
      + `${schoen} = **${ergebnis}**`,
      schritt: { type: "calculate", expression: ausdruck } };
  } catch (err) {
    if (String(err.message) === "durch null") {
      return { text: sp(sprache, "Durch null kann man nicht teilen – das Ergebnis gibt es nicht.",
        "You can't divide by zero – there is no result.") };
    }
    return null;
  }
}

// -- Datum und Uhrzeit --------------------------------------------------------
// 20.2.5: Das Datum von heute bekommt nur, wer danach fragt. "What day is garbage day?" hat mit
// "garbage" ein Wort, das nicht dazugehoert. Ein Ort darf dabeistehen ("... heute in Berlin").
const HEUTE_WORTE = new Set(`welcher welche welches welchen tag datum wochentag ist war wird haben
  hat wir heute morgen gestern uebermorgen vorgestern gerade jetzt denn eigentlich nun bitte mal sag
  sage mir kannst koennen koenntest du sie sagen nennen verraten zeigen zeig nenn es der die das den
  dem wievielte wievielten was fuer ein eine einen heutige heutiges heutigen aktuelle aktuelles
  aktuellen aktuell momentan zurzeit jahr monat kalenderwoche woche kw uhrzeit und oder uhr wie spaet
  viel wieviel um in am im genau hier dann so noch nochmal ob ich weiss nicht hallo hey hi guten good
  morning aquaticy danke mein unser deutschland which what day date is it today tomorrow yesterday the
  of week year month now right current today's tomorrow's yesterday's what's time please tell me can
  could you know do we have after before number calendar was will be a an our local
  letzten letzte naechsten naechste diese dieser dieses this next last`.trim().split(/\s+/));

const nurHeute = (kern) => kern.replace(/\b(?:in|fuer|bei|for)\s+(?:der\s+)?\p{L}+$/u, "").split(/\s+/)
  .every((wort) => !wort || HEUTE_WORTE.has(wort) || /^\d{1,4}$/.test(wort));

function zeitAntwort(w, kern, sprache, { jetzt, zeitzone, original }) {
  const fragtZeit = /wie\s*spaet|wie\s*viel\s+uhr|wieviel\s+uhr|uhrzeit|what\s+time|current\s+time|what(?:'?s|\s+is)\s+the\s+time/
    .test(kern) || (enthaelt(w, ["uhrzeit"]) && w.length <= 6);
  const fragtDatum = /(?:what|which)\s+week\b|\bweek\s+number|\bcalendar\s+week|welche[rns]?\s+(?:tag|datum|wochentag)|welches\s+datum|den\s+wievielten|der\s+wievielte|datum\s+(?:ist\s+)?heute|heutige[sn]?\s+datum|what\s+(?:day|date)|what(?:\s+is|'s)\s+the\s+date|was\s+fuer\s+ein\s+tag|today'?s\s+date|welches\s+jahr|what\s+year|kalenderwoche|which\s+(?:day|date)\s+(?:is|was)\s+(?:it\s+)?(?:today|tomorrow|yesterday|the\s+day)|(?:tomorrow|yesterday)(?:'?s)?\s+date/.test(kern)
    || (enthaelt(w, ["datum", "wochentag"]) && w.length <= 6);
  if (!fragtZeit && !fragtDatum) return null;
  // 17.1.1: "What time is sunrise in Madrid tomorrow?" bekam die Uhrzeit von hier.
  if (/sonnen(?:aufgang|untergang)|sunrise|sunset|sun\s+(?:rise|set)|sonne\s+(?:auf|unter)/
    .test(kern)) return null;
  // 16.5.7: "What day will it rain in Berlin?" ist eine Wetterfrage -- vorher kam das Datum.
  if (enthaelt(w, STICH.wetter) || w.some((x) => WETTER_GENAU.has(x))) return null;
  // 20.2.4: "Welches Jahr war der Mauerfall?", "What day is best for shopping?"
  if (fragtDatum && ANDERER_TAG.test(kern)) return null;
  const zone = zeitzone || "Europe/Berlin";
  const loc = sprache === "en" ? "en-GB" : "de-DE";
  let uhr, tag, heute;
  try {
    uhr = jetzt.toLocaleTimeString(loc, { timeZone: zone, hour: "2-digit", minute: "2-digit" });
    tag = jetzt.toLocaleDateString(loc, { timeZone: zone, weekday: "long", day: "numeric",
      month: "long", year: "numeric" });
    heute = tagInZone(jetzt, zone);
  } catch {
    return null;
  }
  const ort = zone.split("/").pop().replace(/_/g, " ");
  // "Welches Datum ist morgen?" nannte vorher das Datum von heute (16.4.5).
  // 17.1.0: "Guten Morgen, welches Datum ist heute?" ist kein "morgen" -- vorher kam das von morgen.
  const ohneGruss = kern.replace(/\b(?:guten|heute)\s+morgen\b|\b(?:good|this)\s+morning\b/g, " ");
  const versatz = /\buebermorgen\b|day\s+after\s+tomorrow/.test(ohneGruss) ? 2
    : /\bvorgestern\b|day\s+before\s+yesterday/.test(ohneGruss) ? -2
    : /\bmorgen\b|\btomorrow\b/.test(ohneGruss) ? 1
    : /\bgestern\b|\byesterday\b/.test(ohneGruss) ? -1 : 0;
  if (fragtDatum && versatz && !/kalenderwoche/.test(kern)) {
    // 20.2.5: vom Kalendertag aus. 24 Stunden weiter war am Abend vor der Zeitumstellung schon
    // uebermorgen.
    const anderer = new Date(heute.getTime() + versatz * 86400000).toLocaleDateString(loc, {
      timeZone: "UTC", weekday: "long", day: "numeric", month: "long", year: "numeric" });
    const de = { 2: "Übermorgen ist", 1: "Morgen ist", "-1": "Gestern war", "-2": "Vorgestern war" };
    const en = { 2: "The day after tomorrow is", 1: "Tomorrow is", "-1": "Yesterday was",
      "-2": "The day before yesterday was" };
    return { text: sp(sprache, `${de[versatz]} **${anderer}**.`, `${en[versatz]} **${anderer}**.`) };
  }
  // 20.2.4: "Welches Datum war letzten Montag?" nannte das Datum von heute.
  const relativ = new RegExp("\\b(letzte[nr]?|vergangene[nr]?|last|naechste[nr]?|kommende[nr]?|next)\\s+("
    + `${[...WOCHENTAGE, ...WOCHENTAGE_EN].join("|")})\\b`).exec(kern);
  if (fragtDatum && relativ && !/kalenderwoche|\bweek\b/.test(kern)) {
    const zurueck = /^(?:letzt|vergangen|last)/.test(relativ[1]);
    const nr = [...WOCHENTAGE, ...WOCHENTAGE_EN].indexOf(relativ[2]) % 7;
    const abstand_ = zurueck ? -((heute.getUTCDay() - nr + 7) % 7 || 7)
      : ((nr - heute.getUTCDay() + 7) % 7 || 7);
    const ziel = new Date(heute.getTime() + abstand_ * 86400000);
    const zeig = ziel.toLocaleDateString(loc, { weekday: "long", day: "numeric", month: "long",
      year: "numeric", timeZone: "UTC" });
    return { text: sp(sprache, `${zurueck ? "Das war" : "Das ist"} **${zeig}**.`,
      `${zurueck ? "That was" : "That is"} **${zeig}**.`) };
  }
  // 17.1.1: "Wie spät ist es in 3 Stunden?", "vor 90 Minuten", "in 3 hours" -- vorher die
  // Uhrzeit von jetzt (oder ein Ort "3 Stunden").
  const dauer = /\bin\s+(\d{1,4}|einer|einem|an?|one)\s+(stunden?|minuten?|hours?|minutes?)\b|\bvor\s+(\d{1,4}|einer|einem)\s+(stunden?|minuten?)\b|\b(\d{1,4}|an?|one)\s+(hours?|minutes?)\s+ago\b/
    .exec(kern);
  if (fragtZeit && dauer) {
    const n = Number(dauer[1] || dauer[3] || dauer[5]) || 1;
    const einheit = dauer[2] || dauer[4] || dauer[6];
    const stunden = /^(?:stunde|hour)/.test(einheit);
    const zurueck = Boolean(dauer[3] || dauer[5]);
    const ziel = new Date(jetzt.getTime() + (zurueck ? -1 : 1) * n * (stunden ? 60 : 1) * 60000);
    let zielUhr, zielTag;
    try {
      zielUhr = ziel.toLocaleTimeString(loc, { timeZone: zone, hour: "2-digit", minute: "2-digit" });
      zielTag = ziel.toLocaleDateString(loc, { timeZone: zone, weekday: "long", day: "numeric",
        month: "long" });
    } catch {
      return null;
    }
    const andererTag = tagInZone(ziel, zone).getTime() !== heute.getTime() ? ` (${zielTag})` : "";
    const de = `${n === 1 ? (stunden ? "einer Stunde" : "einer Minute")
      : `${n} ${stunden ? "Stunden" : "Minuten"}`}`;
    const en = `${n} ${stunden ? "hour" : "minute"}${n === 1 ? "" : "s"}`;
    return { text: sp(sprache,
      `${zurueck ? "Vor" : "In"} ${de} ${zurueck ? "war" : "ist"} es **${zielUhr} Uhr**${andererTag}.`,
      zurueck ? `${en} ago it was **${zielUhr}**${andererTag}.`
        : `In ${en} it will be **${zielUhr}**${andererTag}.`) };
  }
  if (fragtZeit && !fragtDatum) {
    if (!UHRZEIT_JETZT.test(kern)) return null;
    return { text: sp(sprache, `Gerade ist es **${uhr} Uhr** (Zeitzone ${ort}).`,
      `It's **${uhr}** right now (time zone ${ort}).`) };
  }
  // 20.2.5: "Wie viele Kalenderwochen hat 2026?" nannte die Woche von heute. Der 28. Dezember liegt
  // immer in der letzten Woche des Jahres.
  const wochenImJahr = /\bwie\s*viele?\s+kalenderwochen\s+(?:hat|gibt\s+es)\s+(?:im\s+jahr\s+|(?:das|dieses)\s+jahr\s*)?(\d{4})?|\bhow\s+many\s+calendar\s+weeks\s+(?:are\s+(?:there\s+)?in|does)\s+(\d{4})?/
    .exec(kern);
  if (wochenImJahr) {
    const jahr = Number(wochenImJahr[1] || wochenImJahr[2]) || heute.getUTCFullYear();
    const letzte = new Date(Date.UTC(2000, 11, 28));
    letzte.setUTCFullYear(jahr);
    return { text: sp(sprache, `Das Jahr ${jahr} hat **${kw(letzte)} Kalenderwochen**.`,
      `${jahr} has **${kw(letzte)} calendar weeks**.`) };
  }
  if (/kalenderwoche|(?:what|which)\s+week\b|\bweek\s+number|\bcalendar\s+week/.test(kern)) {
    // 17.1.0: "Welche Kalenderwoche ist der 1.1.2027?" nannte vorher die Woche von heute -- und
    // die Woche hing am Tag in UTC, nicht am Tag in der Zeitzone (Sonntag 23:30 UTC ist in Berlin
    // schon Montag).
    const gefunden = datumAus(falten(original || kern), heute.getUTCFullYear());
    if (gefunden?.ungueltig) return { text: ungueltigText(gefunden.ungueltig, sprache) };
    // 17.1.1: "In welcher Kalenderwoche ist Weihnachten?" nannte vorher die Woche von heute.
    const ziel = gefunden?.datum ?? festtag(kern, heute)
      ?? (versatz ? new Date(heute.getTime() + versatz * 86400000) : null);
    if (ziel) {
      const zeig = ziel.toLocaleDateString(loc, { weekday: "long", day: "numeric", month: "long",
        year: "numeric", timeZone: "UTC" });
      const jahr = kwJahr(ziel), anders = jahr !== ziel.getUTCFullYear();
      return { text: sp(sprache,
        `Der ${zeig} liegt in **Kalenderwoche ${kw(ziel)}**${anders ? ` von ${jahr}` : ""}.`,
        `${zeig} is in **week ${kw(ziel)}**${anders ? ` of ${jahr}` : ""}.`) };
    }
    if (!nurHeute(kern)) return null;
    return { text: sp(sprache, `Wir haben **Kalenderwoche ${kw(heute)}**. Heute ist ${tag}.`,
      `It's **week ${kw(heute)}**. Today is ${tag}.`) };
  }
  if (!nurHeute(kern)) return null;
  return { text: sp(sprache, `Heute ist **${tag}**. Gerade ist es ${uhr} Uhr (Zeitzone ${ort}).`,
    `Today is **${tag}**. It's ${uhr} right now (time zone ${ort}).`) };
}

/** 17.1.1: Ein Festtag mit festem Datum (oder Ostern) -- der naechste ab *heute*, sonst null. */
function festtag(kern, heute) {
  const jahrText = /\b(1[6-9]\d\d|[2-9]\d\d\d)\b/.exec(kern);
  const jahr = jahrText ? Number(jahrText[1]) : heute.getUTCFullYear();
  const feste = [[/heilig\s*abend|christmas\s+eve/, 12, 24], [/weihnacht|christmas/, 12, 25],
    [/silvester|new\s+year'?s\s+eve/, 12, 31], [/neujahr|new\s+year/, 1, 1],
    [/halloween/, 10, 31], [/valentin/, 2, 14], [/nikolaus/, 12, 6],
    [/tag\s+der\s+deutschen\s+einheit|german\s+unity\s+day/, 10, 3]];
  for (const [muster, monat, tag] of feste) {
    if (!muster.test(kern)) continue;
    const d = new Date(Date.UTC(jahr, monat - 1, tag));
    return !jahrText && d < heute ? new Date(Date.UTC(jahr + 1, monat - 1, tag)) : d;
  }
  if (/\bostern\b|\beaster\b/.test(kern)) {
    const d = ostern(jahr);
    return !jahrText && d < heute ? ostern(jahr + 1) : d;
  }
  return null;
}

/** Der Donnerstag der Woche (ISO 8601): Sein Jahr ist das Jahr der Kalenderwoche. */
function donnerstag(datum) {
  // 17.1.0: Ohne Date.UTC -- das machte aus dem Jahr 50 das Jahr 1950.
  const d = new Date(datum.getTime());
  d.setUTCHours(0, 0, 0, 0);
  d.setUTCDate(d.getUTCDate() + 4 - (d.getUTCDay() || 7));
  return d;
}

/** Kalenderwoche nach ISO 8601. */
export function kw(datum) {
  const d = donnerstag(datum);
  const jahresanfang = new Date(0);
  jahresanfang.setUTCFullYear(d.getUTCFullYear(), 0, 1);
  return Math.ceil(((d - jahresanfang) / 86400000 + 1) / 7);
}

/** Das Jahr, zu dem die Kalenderwoche gehoert: Der 1.1.2027 liegt in Woche 53 von 2026. */
export function kwJahr(datum) {
  return donnerstag(datum).getUTCFullYear();
}

// -- Wetter -------------------------------------------------------------------
const WOCHENTAGE = ["sonntag", "montag", "dienstag", "mittwoch", "donnerstag", "freitag",
  "samstag"];
const WOCHENTAGE_EN = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday",
  "saturday"];

const ORT_STOP = new Set([...FRAGEWOERTER, ...STICH.wetter, "wie", "wird", "ist", "es",
  "das", "draussen", "gerade", "jetzt", "aktuell", "aktuelle", "aktuelles", "am", "wochenende",
  "woche", "diese", "dieser", "naechste", "naechsten", "sonntag", "montag", "dienstag",
  "mittwoch", "donnerstag", "freitag", "samstag", "warm", "kalt", "grad", "like", "will",
  "be", "it", "weekend", "week", "this", "next", "now", ...WETTER_GENAU, "friert", "brauche",
  "ich", "einen", "man", "abend", "abends", "nachmittag", "vormittag", "mittag", "nacht",
  "frueh", "morning", "evening", "tonight"]);

/** Der Ort in einer Wetterfrage -- aus dem Originaltext, damit Umlaute bleiben. */
export function ortAus(text) {
  // Die Zeit ist kein Teil des Orts: "in Berlin am 24. Dezember", "London on November 22" (20.2.5).
  const t = ohneZeit(String(text || "").replace(/[?!.]+\s*$/, "")).replace(/[\s,;:]+$/, "");
  const m = /(?:^|\s)(?:in|für|fuer|bei|um|nahe|auf|nach|around|for|at|near)\s+([\p{L}][\p{L}\p{N} .'-]{1,60})$/iu
    .exec(t);
  if (m) {
    // Fuellwoerter nur vorn und hinten -- "Frankfurt am Main" behaelt sein "am" (16.4.5).
    // 16.4.5: "für eine Radtour in Köln" -- der Ort steht hinter dem zweiten "in".
    const worte = m[1].trim()
      .replace(/^(?:eine?[nmr]?|den|die|das|der)\s+\p{L}+\s+(?:in|bei)\s+/iu, "").split(/\s+/);
    while (worte.length && ORT_STOP.has(falten(worte[0]))) worte.shift();
    while (worte.length && ORT_STOP.has(falten(worte[worte.length - 1]))) worte.pop();
    const kandidat = worte.join(" ");
    if (kandidat) return kandidat;
  }
  // "Wetter Berlin", "Berlin Wetter morgen": was kein bekanntes Wort ist, ist der Ort
  const rest = t.split(/\s+/).filter((w) => {
    const f = falten(w).replace(/[^\p{L}\p{N}-]/gu, "");
    return f && !ORT_STOP.has(f) && !enthaelt([f], STICH.wetter);
  });
  return rest.length && rest.length <= 3 ? rest.join(" ") : "";
}

const VORBEI_TEXT = (sprache) => sp(sprache, "Vergangenes Wetter kenne ich leider nicht – nur das von "
  + "heute und den nächsten sechs Tagen.", "I don't know past weather – only today and the next six days.");

const DEFINITION = /^(?:(?:was|wer)\s+(?:ist|sind|bedeutet|bedeuten|heisst)|what\s+(?:is|are))\s+(?:ein|eine|der|die|das|a|an|the)?\s*([\p{L}-]+)$/u;
const WETTER_THEMEN = new Set(["wetter", "vorhersage", "wettervorhersage", "temperatur",
  "temperaturen", "weather", "forecast", "temperature"]);

async function wetterAntwort(text, w, kern, sprache, kontext) {
  if (keinWetter(text, kern)) return null;
  const definition = DEFINITION.exec(kern);
  if (definition && !WETTER_THEMEN.has(definition[1])) return null;
  // 20.2.5: "What is a snow leopard?", "Was passiert bei einem Gewitter?" suchten einen Ort.
  if (/^(?:was\s+(?:ist|sind|bedeutet|passiert|verursacht)|wer|what\s+(?:is|are|does|do|causes)|who)\b|raining\s+men/
    .test(kern) && !WETTER_JETZT.test(kern) && !w.some((x) => WETTER_THEMEN.has(x))
    && !/\b(?:chance|probability|risk|regenwahrscheinlichkeit|niederschlag)\b/.test(kern)) return null;
  // 16.4.5: "Ist Regen gut für Pflanzen?" zeigte das Wetter im Ort "Pflanzen".
  if ((/^(?:warum|wieso|weshalb|wie\s+entsteh\w*|woraus\s+besteh\w*)\b/.test(kern)
      || /^ist\s+\S+\s+(?:gut|schlecht|gesund|ungesund|gefaehrlich|schaedlich|wichtig)\s+fuer\b/
        .test(kern))
      && !/\b(?:heute|morgen|uebermorgen|wochenende|jetzt|gerade)\b/.test(kern)) return null;
  if (!enthaelt(w, STICH.wetter) && !w.some((x) => WETTER_GENAU.has(x)) && !WETTER_SATZ.test(kern)
      && !/wie\s+(?:warm|kalt)\s+(?:ist|wird)\s+es|how\s+(?:warm|cold)\s+is\s+it/.test(kern)) {
    return null;
  }
  if (tageAus(text, tagInZone(kontext.jetzt, kontext.zeitzone || "Europe/Berlin"))[0] === VORBEI) {
    return { text: VORBEI_TEXT(sprache) };
  }
  let name = ortAus(text);
  let naeherung = false;
  // 17.1.1: "Wetter in New York und in Tokio" suchte einen Ort "New York und in Tokio".
  const teile = name.split(/\s+(?:und|and|sowie|&)\s+(?:in\s+)?|\s*,\s*/i).map((x) => x.trim())
    .filter(Boolean);
  if (!kontext.einzeln && teile.length > 1 && teile.length <= 3 && teile.every((x) => x.length >= 2)) {
    const texte = [];
    let schritt;
    for (const teil of teile) {
      const einzeln = await wetterAntwort(text.replace(name, teil), w, kern, sprache,
        { ...kontext, einzeln: true });
      if (!einzeln) continue;
      schritt = schritt || einzeln.schritt;
      texte.push(einzeln.text.replace(/\n\n(?:Quelle|Source): \[Open-Meteo\][^\n]*$/, ""));
    }
    if (texte.length) {
      return { schritt, text: texte.join("\n\n") + "\n\n" + sp(sprache,
        "Quelle: [Open-Meteo](https://open-meteo.com) (Daten u. a. vom DWD)",
        "Source: [Open-Meteo](https://open-meteo.com)") };
    }
  }
  if (!name && kontext.stadt) { name = kontext.stadt; naeherung = true; }
  if (!name) {
    return { text: sp(sprache, "Für welchen Ort? Schreib zum Beispiel: **Wetter in Hamburg**.",
      "For which place? For example, write: **weather in London**.") };
  }
  const schritt = { type: "search", query: sp(sprache, `Wetter ${name}`, `weather ${name}`) };
  const platz = await dienste.ort(name, sprache, kontext.holen);
  if (platz?.fehler) {
    return { schritt, text: sp(sprache, "Der Wetterdienst antwortet gerade nicht. Versuch es "
      + "gleich noch einmal.", "The weather service isn't answering. Try again in a moment.") };
  }
  if (!platz) {
    return { schritt, text: sp(sprache,
      `Einen Ort „${name}“ finde ich nicht. Prüf die Schreibweise oder nimm eine größere Stadt.`,
      `I can't find a place called “${name}”. Check the spelling or try a bigger city.`) };
  }
  const daten = await dienste.wetter(platz, kontext.holen);
  if (!daten) {
    return { schritt, text: sp(sprache, "Der Wetterdienst antwortet gerade nicht. Versuch es "
      + "gleich noch einmal.", "The weather service isn't answering. Try again in a moment.") };
  }
  const heute = new Date(`${daten.tage[0]?.datum || ""}T00:00:00Z`);
  const tage = Number.isNaN(heute.getTime()) ? [] : tageAus(text, heute);
  if (tage[0] === VORBEI) return { schritt, text: VORBEI_TEXT(sprache) };
  if (tage.length && tage.every((nr) => nr >= daten.tage.length)) {
    return { schritt, text: sp(sprache, `So weit reicht die Vorhersage nicht – ich sehe höchstens `
      + `${daten.tage.length} Tage voraus.`, `The forecast doesn't reach that far – I can look `
      + `${daten.tage.length} days ahead.`) };
  }
  const loc = sprache === "en" ? "en-GB" : "de-DE";
  const wo = naeherung
    ? sp(sprache, `in deiner Nähe (**${platz.name}** – geschätzt aus deiner Verbindung)`,
      `near you (**${platz.name}** – estimated from your connection)`)
    : sp(sprache, `in **${platz.name}**`, `in **${platz.name}**`);
  const grad = (wert, stellen = 0) => `${zahl(wert, sprache, stellen)} °C`;
  const zeilen = [];
  const j = daten.jetzt;
  if (!tage.length) {
    let satz = sp(sprache, `Gerade ist es ${wo} **${grad(j.temperatur, 1)}**, `
      + `${dienste.wetterlage(j.code, sprache)}`, `It's **${grad(j.temperatur, 1)}** ${wo} right `
      + `now, ${dienste.wetterlage(j.code, sprache)}`);
    if (typeof j.gefuehlt === "number" && Math.abs(j.gefuehlt - j.temperatur) >= 2) {
      satz += sp(sprache, ` – gefühlt eher ${grad(j.gefuehlt)}`, ` – feels more like ${grad(j.gefuehlt)}`);
    }
    if (/\bwind|sturm|stuermisch|\bstormy\b/.test(kern) && typeof j.wind === "number") {
      // 20.2.5: "Wie windig ist es in Köln?" nannte keinen Wind.
      satz += sp(sprache, `. Der Wind weht mit **${zahl(j.wind, sprache, 0)} km/h**`,
        `. The wind blows at **${zahl(j.wind, sprache, 0)} km/h**`);
    } else if (j.wind >= 30) {
      satz += sp(sprache, `, dazu kräftiger Wind (${zahl(j.wind, sprache, 0)} km/h)`,
        `, with strong wind (${zahl(j.wind, sprache, 0)} km/h)`);
    }
    zeilen.push(`${satz}.`);
    tage.push(0);
  } else {
    zeilen.push(eine(sp(sprache, [`So wird das Wetter ${wo}:`, `Hier ist die Vorhersage ${wo}:`],
      [`Here's the forecast ${wo}:`, `This is what the weather looks like ${wo}:`]),
    `wetter:${sprache}`));
  }
  const gewaehlt = [];
  for (const nr of tage) {
    const t = daten.tage[nr];
    if (!t) continue;
    gewaehlt.push(t);
    const name = nr === 0 ? sp(sprache, "Heute", "Today") : nr === 1 ? sp(sprache, "Morgen", "Tomorrow")
      : new Date(`${t.datum}T12:00:00Z`).toLocaleDateString(loc, { weekday: "long", day: "numeric",
        month: "numeric", timeZone: "UTC" });
    const regen = typeof t.regen === "number"
      ? sp(sprache, `, Regenrisiko ${t.regen} %`, `, ${t.regen} % chance of rain`) : "";
    zeilen.push(`- **${name}**: ${dienste.wetterlage(t.code, sprache)}, `
      + sp(sprache, `${grad(t.min)} bis ${grad(t.max)}`, `${grad(t.min)} to ${grad(t.max)}`) + regen);
  }
  const tipp = wetterTipp(gewaehlt, sprache);
  if (tipp) zeilen.push("", tipp);
  zeilen.push("", sp(sprache, "Quelle: [Open-Meteo](https://open-meteo.com) (Daten u. a. vom DWD)",
    "Source: [Open-Meteo](https://open-meteo.com)"));
  return { schritt, text: zeilen.join("\n") };
}

/** Ein kurzer Rat, wie ihn ein Mensch dazu sagen wuerde. */
export function wetterTipp(tage, sprache) {
  if (!tage.length) return "";
  const hoechst = (feld) => Math.max(...tage.map((t) => (typeof t[feld] === "number" ? t[feld] : -99)));
  const tiefst = Math.min(...tage.map((t) => (typeof t.min === "number" ? t.min : 99)));
  if (tage.some((t) => t.code >= 95)) {
    return sp(sprache, "Achtung: Es kann Gewitter geben. Bleib dann lieber drinnen.",
      "Heads up: thunderstorms are possible. Better stay inside then.");
  }
  if (tage.some((t) => [71, 73, 75, 77, 85, 86].includes(t.code)) || tiefst <= 0) {
    return sp(sprache, "Es kann glatt werden – zieh dich warm an und sei vorsichtig unterwegs.",
      "It may get icy – dress warmly and take care out there.");
  }
  if (hoechst("regen") >= 60) {
    return sp(sprache, "Nimm lieber einen Schirm mit.", "Better take an umbrella.");
  }
  if (hoechst("max") >= 28) {
    return sp(sprache, "Es wird heiß – trink genug und denk an Sonnencreme.",
      "It's going to be hot – drink enough and use sunscreen.");
  }
  if (hoechst("regen") < 20 && tage.every((t) => t.code <= 2)) {
    return sp(sprache, "Gutes Wetter, um rauszugehen!", "Great weather to get outside!");
  }
  return "";
}

// -- Waehrungen ---------------------------------------------------------------
const WAEHRUNGEN = { __proto__: null,
  euro: "EUR", euros: "EUR", eur: "EUR", "€": "EUR", dollar: "USD", dollars: "USD",
  usd: "USD", "$": "USD", pfund: "GBP", pound: "GBP", pounds: "GBP", gbp: "GBP", "£": "GBP",
  franken: "CHF", franc: "CHF", francs: "CHF", chf: "CHF", yen: "JPY", jpy: "JPY",
  yuan: "CNY", renminbi: "CNY", cny: "CNY", zloty: "PLN", pln: "PLN", lira: "TRY",
  try: "TRY", rupie: "INR", rupien: "INR", rupee: "INR", rupees: "INR", inr: "INR",
  won: "KRW", krw: "KRW", forint: "HUF", huf: "HUF", rand: "ZAR", zar: "ZAR", real: "BRL",
  brl: "BRL", peso: "MXN", mxn: "MXN", krone: "DKK", kronen: "DKK", dkk: "DKK", sek: "SEK",
  nok: "NOK", czk: "CZK", cad: "CAD", aud: "AUD", nzd: "NZD", sgd: "SGD", hkd: "HKD",
  ron: "RON", isk: "ISK", ils: "ILS", schekel: "ILS", thb: "THB", baht: "THB",
};
const WAEHRUNGSNAME = { __proto__: null,
  EUR: ["Euro", "euros"], USD: ["US-Dollar", "US dollars"], GBP: ["Britische Pfund",
    "British pounds"], CHF: ["Schweizer Franken", "Swiss francs"], JPY: ["Yen", "yen"],
  CNY: ["Yuan", "yuan"], PLN: ["Złoty", "złoty"], TRY: ["Türkische Lira", "Turkish lira"],
  CAD: ["Kanadische Dollar", "Canadian dollars"], AUD: ["Australische Dollar",
    "Australian dollars"], SEK: ["Schwedische Kronen", "Swedish kronor"], NOK: ["Norwegische "
    + "Kronen", "Norwegian kroner"], DKK: ["Dänische Kronen", "Danish kroner"], CZK: [
    "Tschechische Kronen", "Czech korunas"], INR: ["Indische Rupien", "Indian rupees"],
};
// 20.2.5 (wie standard.py): Welches Land dazugehoert. "100 Neuseeland-Dollar" rechnete mit
// US-Dollar, isländische Kronen mit daenischen, aegyptische Pfund mit britischen.
const LAND_GATTUNG = "dollars?|kronen?|kroner|kronor|krona|koruna|pfund|pounds?|franken|francs?|lira"
  + "|rupien?|rupees?|pesos?|won|dinar|dirham|rubel|schilling|shilling";
const LAND = { __proto__: null,
  dollar: { us: "USD", amerikanisch: "USD", american: "USD", kanadisch: "CAD", canadian: "CAD",
    australisch: "AUD", australian: "AUD", neuseelaendisch: "NZD", neuseeland: "NZD",
    zealand: "NZD", singapur: "SGD", singapore: "SGD", hongkong: "HKD", kong: "HKD" },
  kr: { schwedisch: "SEK", swedish: "SEK", daenisch: "DKK", danish: "DKK", norwegisch: "NOK",
    norwegian: "NOK", tschechisch: "CZK", czech: "CZK", islaendisch: "ISK", icelandic: "ISK" },
  koruna: { czech: "CZK", tschechisch: "CZK" },
  pfund: { britisch: "GBP", british: "GBP", englisch: "GBP" },
  pound: { british: "GBP", english: "GBP" },
  fran: { schweiz: "CHF", swiss: "CHF" }, lira: { tuerkisch: "TRY", turkish: "TRY" },
  rup: { indisch: "INR", indian: "INR" }, peso: { mexikanisch: "MXN", mexican: "MXN" },
  won: { suedkoreanisch: "KRW", koreanisch: "KRW", korean: "KRW" },
};
const MIT_LAND = new RegExp("(?<![a-z])(?:(?:new|hong|south)\\s+)?([a-z]+?)(isch|ish|ian)?(?:e[nrsm]?)?"
  + `[\\s-]+(${LAND_GATTUNG})(?![a-z])`, "g");
// 16.3.0: Waehrungsnamen sind Woerter -- die Tippfehler-Korrektur macht aus "euro" nie "eure".
for (const name of Object.keys(WAEHRUNGEN)) WORTSCHATZ.dazu(name);

/** Die Waehrungen eines gefalteten Textes: [{code, stelle, name}] -- code "" ist eine ohne Kurs. */
function waehrungsStellen(kern) {
  const gefunden = [];
  const rest = kern.replace(MIT_LAND, (ganz, stamm, endung, gattung, stelle) => {
    const laender = LAND[Object.keys(LAND).find((k) => gattung.startsWith(k))] || {};
    const code = laender[stamm + (endung || "")] || laender[stamm];
    if (!code && !endung) return ganz;
    // "wie viele schwedische kronen": Die Stelle ist das Wort mit dem Land.
    gefunden.push({ code: code || "", stelle, name: ganz });
    return " ".repeat(ganz.length);
  });
  const re = /[€$£]|[\p{L}]+/gu;
  let m;
  while ((m = re.exec(rest))) {
    let wort = m[0];
    let code = WAEHRUNGEN[wort];
    if (!code && wort.length >= 5 && !KEIN_TIPPFEHLER.has(wort)) {
      const nahe = Object.keys(WAEHRUNGEN).find((name) => name.length >= 5
        && name[0] === wort[0] && abstand(wort, name, 1) <= 1);
      code = nahe ? WAEHRUNGEN[nahe] : "";
    }
    if (code && !gefunden.some((g) => g.stelle === m.index)) gefunden.push({ code, stelle: m.index });
  }
  return gefunden.sort((a, b) => a.stelle - b.stelle);
}

export function waehrungenIn(kern) {
  return waehrungsStellen(kern).map((g) => g.code).filter(Boolean);
}

/**
 * Zu welcher Waehrung der Betrag gehoert. 20.2.5: "Wie viel Dollar sind 20 Euro?" rechnete vorher
 * 20 Dollar um, weil Dollar zuerst dasteht.
 */
function betragBei(kern, funde) {
  const m = /\d[\d.,]*(?:\s*(?:mio|millionen?|million|mrd|milliarden?|tsd|tausend))?|\b(?:eine?n?|one|an?)(?=\s)/
    .exec(kern);
  if (!m) return funde[0];
  const davor = funde.find((f) => /^\s*$/.test(kern.slice(f.stelle + 1, m.index)) && f.stelle < m.index
    && /[€$£]/.test(kern[f.stelle]));
  return davor || funde.find((f) => f.stelle >= m.index + m[0].length) || funde[0];
}

/** Der Betrag einer Frage: deutscher Tausenderpunkt, Dezimalkomma, Mio/Mrd/Tsd -- sonst 1. */
export function betragAus(text) {
  // 17.1.1: "5 Euro 50 in Dollar" rechnete vorher mit 5 Euro.
  const cent = /(\d+)\s*(?:€|euros?|eur|dollars?|\$|pfund|pounds?|franken|francs?)\s+(?:und\s+|and\s+)?(\d{1,2})(?:\s*(?:cent|cents|ct|rappen|pence))?(?![\d.,])(?=\s|$|[?!.])/i
    .exec(String(text || ""));
  if (cent) return Number(cent[1]) + Number(cent[2]) / 100;
  const m = /(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)(?:\s*(mio|millionen?|mrd|milliarden?|tsd|tausend)\b)?/i
    .exec(String(text || ""));
  if (!m) return 1;
  const roh = /\.\d{3}(?:\.|,|$)/.test(m[1]) ? m[1].replace(/\./g, "").replace(",", ".")
    : m[1].replace(",", ".");
  const mal = { mio: 1e6, million: 1e6, millionen: 1e6, mrd: 1e9, milliarde: 1e9, milliarden: 1e9,
    tsd: 1e3, tausend: 1e3 }[(m[2] || "").toLowerCase()] || 1;
  return Number(roh) * mal;
}

async function kursAntwort(w, kern, sprache, kontext) {
  // "try" ist auch ein englisches Wort: nur als Waehrung, wenn es gross geschrieben war
  // 20.2.5: aus dem Text selbst, nicht aus *kern* -- dort fehlen "€" und "$" ("100 € in $").
  const roh = falten(kontext.original || kern).replace(/\s+/g, " ");
  const stellen = waehrungsStellen(roh).filter((f) => f.code !== "TRY" || /\bTRY\b|lira/i
    .test(kontext.original));
  const funde = stellen.filter((f, i) => stellen.findIndex((g) => g.code === f.code) === i);
  const stich = enthaelt(w, STICH.kurse);
  if (funde.length < 2 && !(funde.length === 1 && stich)) return null;
  if (funde.length >= 2 && !stich && !/\d|\bin\b|\bnach\b|\bzu\b|\bto\b|\binto\b|\bwie\s*viel/.test(kern)) {
    return null;
  }
  // "Welche Länder haben den Euro als Währung?" fragt nicht nach dem Kurs.
  if (funde.length === 1 && ["waehrung", "currency"].includes(stich) && !/\d/.test(roh)) return null;
  const fremd = funde.find((f) => !f.code);
  if (fremd) {
    return { text: sp(sprache, `Für „${fremd.name.trim()}“ habe ich keinen Kurs. Die EZB führt rund 30 `
      + "Währungen.", `I don't have a rate for “${fremd.name.trim()}”. The ECB lists about 30 currencies.`) };
  }
  const von = betragBei(roh, funde).code;
  let nach = funde.find((f) => f.code !== von)?.code;
  if (!nach) nach = von === "EUR" ? "USD" : "EUR";
  // 16.4.5: Aus "1.000.000 Yen", "1.500,50 Euro" und "1,5 Mio Euro" wurde vorher 1.
  const betrag = betragAus(kontext.original || kern);
  if (!(betrag > 0 && betrag < 1e12)) return null;
  const schritt = { type: "search", query: `${von} → ${nach}` };
  const daten = await dienste.kurse(von, nach, kontext.holen);
  if (!daten) {
    return { schritt, text: sp(sprache,
      `Für ${von} → ${nach} habe ich gerade keinen Kurs. Die EZB führt rund 30 Währungen.`,
      `I don't have a rate for ${von} → ${nach} right now. The ECB lists about 30 currencies.`) };
  }
  const ergebnis = betrag * daten.kurs;
  // 17.1.1: Geld mit Cent zeigt zwei Stellen ("5,50 Euro", vorher "5,5 Euro").
  const betragText = Number.isInteger(betrag) ? zahl(betrag, sprache)
    : betrag.toLocaleString(sprache === "en" ? "en-GB" : "de-DE", { minimumFractionDigits: 2,
      maximumFractionDigits: 2 });
  // 17.1.1: "**1 euros**" -- bei genau 1 die Einzahl.
  const EINS_DE = { "Britische Pfund": "Britisches Pfund", "Kanadische Dollar": "Kanadischer Dollar",
    "Australische Dollar": "Australischer Dollar", "Indische Rupien": "Indische Rupie" };
  const name = (code, menge) => {
    if (!WAEHRUNGSNAME[code]) return code;
    const [de, en] = WAEHRUNGSNAME[code];
    if (menge !== 1) return sp(sprache, de, en);
    return sp(sprache, EINS_DE[de] || de.replace(/Kronen$/, "Krone"),
      en.replace(/kronor$/, "krona").replace(/kroner$/, "krone").replace(/korunas$/, "koruna")
        .replace(/(?<=[a-z])s$/, ""));
  };
  return { schritt, text: sp(sprache,
    `Für **${betragText} ${name(von, betrag)}** bekommst du gerade etwa `
      + `**${zahl(ergebnis, sprache)} ${name(nach, Number(zahl(ergebnis, "en").replace(/,/g, "")))}**.`,
    `**${betragText} ${name(von, betrag)}** is currently about `
      + `**${zahl(ergebnis, sprache)} ${name(nach, Number(zahl(ergebnis, "en").replace(/,/g, "")))}**.`)
    + `\n\n${betragText} ${von} = ${zahl(ergebnis, sprache)} ${nach}`
    + sp(sprache, ` · 1 ${von} = ${zahl(daten.kurs, sprache, 4)} ${nach} (Referenzkurs der EZB, `
      + `Stand ${daten.stand}). Deine Bank rechnet meist mit einem etwas anderen Kurs.`,
    ` · 1 ${von} = ${zahl(daten.kurs, sprache, 4)} ${nach} (ECB reference rate, as of `
      + `${daten.stand}). Your bank usually uses a slightly different rate.`) };
}

// -- Feiertage ----------------------------------------------------------------
const LAENDER = { __proto__: null,
  oesterreich: "AT", austria: "AT", schweiz: "CH", switzerland: "CH",
  deutschland: "DE", germany: "DE", frankreich: "FR", france: "FR", italien: "IT", italy: "IT",
  spanien: "ES", spain: "ES", niederlande: "NL", netherlands: "NL", polen: "PL", poland: "PL",
  usa: "US", amerika: "US", england: "GB", grossbritannien: "GB", uk: "GB" };

// 17.1.1: Englische Namen aus mehreren Woertern ("When is Good Friday?") kamen vorher nicht an.
const FEIERTAGE_EN = [[/\bgood\s+friday\b/, "good friday"], [/\beaster\s+monday\b/, "easter monday"],
  [/\bwhit\s*monday\b/, "whit"], [/\bcorpus\s+christi\b/, "corpus christi"],
  [/\breformation\s+day\b/, "reformation"], [/\ball\s+saints\b/, "all saints"],
  [/\bnew\s+year'?s?\s+day\b/, "new year"], [/\b(?:german\s+)?unity\s+day\b/, "unity"],
  [/\blabou?r\s+day\b|\bmay\s+day\b/, "labour"], [/\bboxing\s+day\b|\bst\.?\s+stephen/, "stephen"],
  [/\bepiphany\b/, "epiphany"], [/\bassumption\s+day\b/, "assumption"],
  [/\brepentance\s+and\s+prayer\b/, "repentance"]];

async function feiertagAntwort(w, kern, sprache, kontext) {
  const stich = FEIERTAGE_EN.find(([muster]) => muster.test(kern))?.[1]
    || enthaelt(w, STICH.feiertage);
  if (!stich) return null;
  if (WISSENSFRAGE.test(kern) && !NACH_DEM_TAG.test(kern.replace(/^(?:seit\s+wann|since\s+when)\b/, ""))) {
    return null;
  }
  // 20.2.5: "When was Easter invented?" bekam das naechste Datum.
  if (/\b(?:erfunden|eingefuehrt|entstanden|abgeschafft|invented|introduced|created|abolished)\b/.test(kern)) {
    return null;
  }
  const heuteTag = tagInZone(kontext.jetzt, kontext.zeitzone || "Europe/Berlin");
  const heuteOrt = heuteTag.toISOString().slice(0, 10);
  if (stich === "einheit" && !/tag\s+der\s+(?:deutschen\s+)?einheit/.test(kern)) return null;
  if ((stich === "buss" || stich === "bettag") && !/buss-?\s*und\s+bettag/.test(kern)) return null;
  // 17.1.1: "Wann ist chinesisches Neujahr?" bekam vorher den 1. Januar -- das kennt die Liste nicht.
  if (/chinesisch\w*\s+neujahr|chinese\s+new\s+year|lunar\s+new\s+year|neujahrsfest/.test(kern)) return null;
  const jahrText = /\b(19[9]\d|20\d\d|2100)\b/.exec(kern);
  const jetztJahr = heuteTag.getUTCFullYear();
  const jahr = jahrText ? Number(jahrText[1]) : jetztJahr;
  const loc_ = sprache === "en" ? "en-GB" : "de-DE";
  const lang_ = (d) => d.toLocaleDateString(loc_, { weekday: "long", day: "numeric", month: "long",
    year: "numeric", timeZone: "UTC" });
  const fremdesJahr = !jahrText && /(?<![\d.,])(\d{4})(?![\d.,])/.exec(kern);
  // 17.1.1: "Wann ist Ostern?" nannte vorher den Ostermontag (Ostersonntag ist kein Feiertag),
  // und ein Jahr ausserhalb 1990 bis 2100 wurde still zum aktuellen Jahr.
  const pfingsten = (stich === "pfingsten" || stich === "pentecost")
    && !/pfingstmontag|whit\s*monday/.test(kern);
  if (pfingsten || ((stich === "ostern" || stich === "easter")
      && !/ostermontag|easter\s+monday|karfreitag|good\s+friday/.test(kern))) {
    const gewollt = fremdesJahr ? Number(fremdesJahr[1]) : jahr;
    if (gewollt < 1583 || gewollt > 9999) {
      return { text: sp(sprache, "Ostern rechne ich für die Jahre 1583 bis 9999 aus – ab 1583 gilt "
        + "der gregorianische Kalender.", "I can work out Easter for the years 1583 to 9999 – the "
        + "Gregorian calendar starts in 1583.") };
    }
    const versatz = pfingsten ? 49 * 86400000 : 0;
    const sonntagIm = (j) => new Date(ostern(j).getTime() + versatz);
    let sonntag = sonntagIm(gewollt);
    const heuteUtc = heuteTag.getTime();
    // "Wann war Ostern?" (ohne Jahr) meint das letzte Ostern, sonst das naechste.
    const zurueck = /\bwar\b|\bwas\b/.test(kern);
    if (!jahrText && !fremdesJahr && zurueck && sonntag.getTime() > heuteUtc) {
      sonntag = sonntagIm(gewollt - 1);
    } else if (!jahrText && !fremdesJahr && !zurueck && sonntag.getTime() < heuteUtc) {
      sonntag = sonntagIm(gewollt + 1);
    }
    const vorbei = sonntag.getTime() < heuteUtc;
    const plus = (n) => lang_(new Date(sonntag.getTime() + n * 86400000));
    if (pfingsten) {
      return { text: sp(sprache, `**Pfingstsonntag** ${vorbei ? "war" : "ist"} am `
        + `**${lang_(sonntag)}**. Feiertag ist Pfingstmontag (${plus(1)}).`,
        `**Whit Sunday (Pentecost)** ${vorbei ? "was" : "is"} on **${lang_(sonntag)}**. The public `
        + `holiday is Whit Monday (${plus(1)}).`) };
    }
    return { text: sp(sprache, `**Ostersonntag** ${vorbei ? "war" : "ist"} am **${lang_(sonntag)}**. `
      + `Feiertage sind Karfreitag (${plus(-2)}) und Ostermontag (${plus(1)}).`,
      `**Easter Sunday** ${vorbei ? "was" : "is"} on **${lang_(sonntag)}**. The public holidays are `
      + `Good Friday (${plus(-2)}) and Easter Monday (${plus(1)}).`) };
  }
  if (fremdesJahr) {
    return { text: sp(sprache, "Feiertage schlage ich für die Jahre 1990 bis 2100 nach.",
      "I can look up public holidays for the years 1990 to 2100.") };
  }
  let land = "DE";
  for (const [name, code] of Object.entries(LAENDER)) if (w.includes(name)) land = code;
  const schritt = { type: "search", query: sp(sprache, `Feiertage ${land} ${jahr}`,
    `holidays ${land} ${jahr}`) };
  let liste = await dienste.feiertage(jahr, land, kontext.holen);
  if (!liste) {
    return { schritt, text: sp(sprache, "Die Feiertage lassen sich gerade nicht laden. Versuch es "
      + "gleich noch einmal.", "The holidays can't be loaded right now. Try again in a moment.") };
  }
  const loc = sprache === "en" ? "en-GB" : "de-DE";
  const datum = (d) => new Date(`${d}T12:00:00Z`).toLocaleDateString(loc, { weekday: "long",
    day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
  const zeile = (f) => `**${sprache === "en" ? f.name_en : f.name}**: ${datum(f.datum)}`
    + (f.bundesweit ? "" : sp(sprache, " (nur in einigen Bundesländern)", " (only in some regions)"));
  // "Ist heute/morgen ein Feiertag?" -- ja oder nein
  const tagFrage = /ist\s+(heute|morgen|uebermorgen)\s+(?:ein\s+)?feiertag|is\s+(today|tomorrow)\s+a\s+(?:public\s+)?holiday/
    .exec(kern);
  if (tagFrage) {
    const wort = tagFrage[1] || tagFrage[2];
    const plus = { heute: 0, today: 0, morgen: 1, tomorrow: 1, uebermorgen: 2 }[wort];
    const tag = new Date(heuteTag.getTime() + plus * 86400000).toISOString().slice(0, 10);
    const treffer = liste.filter((f) => f.datum === tag);
    const wann = sp(sprache, { heute: "Heute", morgen: "Morgen", uebermorgen: "Übermorgen" }[wort]
      || "Heute", wort === "tomorrow" ? "Tomorrow" : "Today");
    const text = treffer.length
      ? sp(sprache, `Ja! ${wann} ist ${zeile(treffer[0])}.`, `Yes! ${wann} is ${zeile(treffer[0])}.`)
      : sp(sprache, `Nein, ${wann.toLowerCase()} ist kein gesetzlicher Feiertag (${land}).`,
        `No, ${wann.toLowerCase()} isn't a public holiday (${land}).`);
    return { schritt, text: text + QUELLE_NAGER(sprache) };
  }
  // 16.4.5: "Wie viele Feiertage hat Deutschland?" bekam die naechsten Feiertage.
  if (/\bwie\s*viele\s+(?:gesetzliche\s+)?feiertage\b/.test(kern)
      && !/\b(?:im|in|bis|noch)\b/.test(kern.replace(/\bin\s+(?:deutschland|oesterreich|der\s+schweiz)\b/, ""))) {
    const anzahl = liste.filter((f) => f.bundesweit).length;
    return { schritt, text: sp(sprache, `Bundesweit gibt es **${anzahl} gesetzliche Feiertage** `
      + `(${land}, ${jahr}). Je nach Region kommen weitere dazu.`,
      `There are **${anzahl} nationwide public holidays** (${land}, ${jahr}). Some regions have more.`)
      + QUELLE_NAGER(sprache) };
  }
  // 16.4.5: "Welche Feiertage gibt es zwischen dem 1.12. und dem 31.12.?" antwortete nur zum 1.12.
  const roh = falten(kontext.original || kern);
  const bereich = /\b(?:zwischen\s+(?:dem\s+)?(.{3,20}?)\s+und\s+(?:dem\s+)?(.{3,20}?)|vom\s+(.{3,20}?)\s+bis\s+(?:zum\s+)?(.{3,20}?))\s*[?.!]*$/
    .exec(roh);
  if (bereich) {
    const [aText, bText] = bereich.slice(1).filter(Boolean);
    const a = datumAus(aText, jahr), b = datumAus(bText, jahr);
    if (a?.datum instanceof Date && b?.datum instanceof Date) {
      let von = a.datum, bis = b.datum;
      if (bis < von && !/\d{4}/.test(bText)) bis = new Date(Date.UTC(von.getUTCFullYear() + 1, bis.getUTCMonth(), bis.getUTCDate()));
      if (/\d{4}/.test(bText) && !/\d{4}/.test(aText)) von = new Date(Date.UTC(bis.getUTCFullYear(), von.getUTCMonth(), von.getUTCDate()));
      if (bis < von) [von, bis] = [bis, von];
      const vonIso = von.toISOString().slice(0, 10), bisIso = bis.toISOString().slice(0, 10);
      const jahre = [...new Set([von.getUTCFullYear(), bis.getUTCFullYear()])];
      const alle = [];
      for (const j of jahre) alle.push(...(j === jahr ? liste : await dienste.feiertage(j, land, kontext.holen) || []));
      const drin = alle.filter((f) => f.datum >= vonIso && f.datum <= bisIso);
      const text = drin.length
        ? sp(sprache, `Feiertage vom ${datum(vonIso)} bis ${datum(bisIso)}:\n`,
          `Public holidays from ${datum(vonIso)} to ${datum(bisIso)}:\n`) + drin.map((f) => `- ${zeile(f)}`).join("\n")
        : sp(sprache, `Vom ${datum(vonIso)} bis ${datum(bisIso)} gibt es keinen gesetzlichen Feiertag (${land}).`,
          `There's no public holiday from ${datum(vonIso)} to ${datum(bisIso)} (${land}).`);
      return { schritt, text: text + QUELLE_NAGER(sprache) };
    }
  }
  // 16.4.5: "Ist der 3. Oktober ein Feiertag?", "Welche Feiertage gibt es im Dezember?" --
  // vorher kam nur die Liste der naechsten Feiertage.
  const amTag = datumAus(falten(kontext.original || kern), jahr);
  if (amTag && amTag.datum instanceof Date && !Number.isNaN(amTag.datum.getTime())) {
    const iso = amTag.datum.toISOString().slice(0, 10);
    const imJahr = amTag.datum.getUTCFullYear() === jahr ? liste
      : await dienste.feiertage(amTag.datum.getUTCFullYear(), land, kontext.holen) || [];
    const treffer = imJahr.filter((f) => f.datum === iso);
    const vorbei = iso < heuteOrt;
    const tag = datum(iso);
    const welcher = /\bwelche[rs]?\b|\bwhich\b/.test(kern);
    // 17.1.1: Ein regionaler Feiertag ist kein "Ja" fuer alle -- vorher fehlte der Hinweis.
    const regional = treffer.length && !treffer[0].bundesweit;
    const text = regional
      ? sp(sprache, `${welcher ? "" : "In einigen Bundesländern ja: "}Der ${tag} ${vorbei ? "war" : "ist"} **${treffer[0].name}** (nicht bundesweit).`,
        `${welcher ? "" : "In some regions, yes: "}${tag} ${vorbei ? "was" : "is"} **${treffer[0].name_en}** (not nationwide).`)
      : treffer.length
      ? sp(sprache, `${welcher ? "" : "Ja, "}${welcher ? "D" : "d"}er ${tag} ${vorbei ? "war" : "ist"} **${treffer[0].name}**.`,
        `${welcher ? "" : "Yes, "}${tag} ${vorbei ? "was" : "is"} **${treffer[0].name_en}**.`)
      : sp(sprache, `Nein, der ${tag} ${vorbei ? "war" : "ist"} kein gesetzlicher Feiertag (${land}).`,
        `No, ${tag} ${vorbei ? "wasn't" : "isn't"} a public holiday (${land}).`);
    return { schritt, text: text + QUELLE_NAGER(sprache) };
  }
  const monatWort = /\b(?:im|in)\s+(januar|februar|maerz|april|mai|juni|juli|august|september|oktober|november|dezember|january|february|march|may|june|july|october|december)\b/.exec(kern);
  if (monatWort && ["feiertag", "feiertage", "feiertagen", "holiday", "holidays"].includes(stich)) {
    const nr = ["januar", "februar", "maerz", "april", "mai", "juni", "juli", "august", "september",
      "oktober", "november", "dezember"].indexOf(monatWort[1]) + 1
      || ["january", "february", "march", "april", "may", "june", "july", "august", "september",
        "october", "november", "december"].indexOf(monatWort[1]) + 1;
    const imMonat = liste.filter((f) => Number(f.datum.slice(5, 7)) === nr);
    const name = new Date(Date.UTC(jahr, nr - 1, 1)).toLocaleDateString(loc, { month: "long",
      timeZone: "UTC" });
    const text = imMonat.length
      ? sp(sprache, `Feiertage im ${name} ${jahr}:\n`, `Public holidays in ${name} ${jahr}:\n`)
        + imMonat.map((f) => `- ${zeile(f)}`).join("\n")
      : sp(sprache, `Im ${name} ${jahr} gibt es keinen gesetzlichen Feiertag (${land}).`,
        `There's no public holiday in ${name} ${jahr} (${land}).`);
    return { schritt, text: text + QUELLE_NAGER(sprache) };
  }
  // Ein bestimmter Feiertag? ("wann ist ostern")
  if (!["feiertag", "feiertage", "feiertagen", "holiday", "holidays"].includes(stich)) {
    const gesucht = { ostern: ["ostersonntag", "ostermontag", "easter"], easter: ["easter"],
      weihnachten: ["weihnachtstag", "christmas"], christmas: ["christmas"],
      pfingsten: ["pfingstmontag", "whit"], einheit: ["einheit", "unity"],
      buss: ["buss"], bettag: ["buss"], whit: ["pfingstmontag", "whit"],
      pentecost: ["pfingstmontag", "whit"],
      // 17.1.1: "Mariä Himmelfahrt" bekam vorher zuerst "Christi Himmelfahrt".
      himmelfahrt: /mariae?\s+himmelfahrt/.test(kern) ? ["mariae himmelfahrt", "assumption"]
        : /christi\s+himmelfahrt/.test(kern) ? ["christi himmelfahrt", "ascension"]
          : ["himmelfahrt"] }[stich] || [stich];
    const heuteIso = heuteOrt;
    if (/\bseit\b|\bsince\b/.test(kern) && /wie\s*(?:viele|lange)|how\s+(?:many|long)/.test(kern)) {
      // 17.1.1: "Wie viele Tage sind seit Neujahr vergangen?" nannte vorher das naechste Neujahr.
      const vorher = await dienste.feiertage(jahr - 1, land, kontext.holen) || [];
      const vergangen = [...vorher, ...liste].filter((f) => f.datum <= heuteIso && gesucht.some(
        (g) => falten(f.name).includes(g) || falten(f.name_en).includes(g))).at(-1);
      if (vergangen) {
        const tage = Math.round((Date.parse(heuteIso) - Date.parse(vergangen.datum)) / 86400000);
        return { schritt, text: sp(sprache, `Seit ${vergangen.name} (${datum(vergangen.datum)}) sind `
          + `**${tage} Tage** vergangen.`, `**${tage} days** have passed since ${vergangen.name_en} `
          + `(${datum(vergangen.datum)}).`) + QUELLE_NAGER(sprache) };
      }
    }
    let treffer = liste.filter((f) => gesucht.some((g) => falten(f.name).includes(g)
      || falten(f.name_en).includes(g)) && (jahrText || f.datum >= heuteIso));
    if (!treffer.length && !jahrText) {
      // Schon vorbei? Dann das naechste Jahr.
      liste = await dienste.feiertage(jahr + 1, land, kontext.holen) || [];
      treffer = liste.filter((f) => gesucht.some((g) => falten(f.name).includes(g)
        || falten(f.name_en).includes(g)));
    }
    if (treffer.length) {
      const f = treffer[0];
      // "Wann ist Ostern 2024?": was vorbei ist, "war" (16.4.5)
      const vorbei = f.datum < heuteIso;
      const kopf = sp(sprache, `**${f.name}** ${vorbei ? "war" : "ist"} am **${datum(f.datum)}**.`,
        `**${f.name_en}** ${vorbei ? "was" : "is"} on **${datum(f.datum)}**.`)
        + (f.bundesweit ? "" : sp(sprache, " Das ist aber nicht in allen Bundesländern ein Feiertag.",
          " It's not a public holiday in every region, though."));
      const rest = treffer.slice(1).map((x) => `- ${zeile(x)}`);
      return { schritt, text: kopf + (rest.length ? sp(sprache, "\n\nDazu gehört auch:\n",
        "\n\nRelated:\n") + rest.join("\n") : "") + QUELLE_NAGER(sprache) };
    }
  }
  const heute = heuteOrt;
  if (/naechste|kommende|next|upcoming/.test(kern) || !jahrText) {
    const kommend = liste.filter((f) => f.datum >= heute).slice(0, 5);
    if (kommend.length) {
      const [erster, ...danach] = kommend;
      return { schritt, text: sp(sprache, `Der nächste Feiertag ist ${zeile(erster)}.`,
        `The next public holiday is ${zeile(erster)}.`)
        + (danach.length ? sp(sprache, "\n\nDanach kommen:\n", "\n\nAfter that:\n")
          + danach.map((f) => `- ${zeile(f)}`).join("\n") : "") + QUELLE_NAGER(sprache) };
    }
  }
  return { schritt, text: sp(sprache, `Das sind die Feiertage ${jahr} (${land}):`,
    `These are the public holidays ${jahr} (${land}):`)
    + "\n" + liste.map((f) => `- ${zeile(f)}`).join("\n") + QUELLE_NAGER(sprache) };
}

const QUELLE_NAGER = (sprache) => sp(sprache, "\n\nQuelle: [Nager.Date](https://date.nager.at)",
  "\n\nSource: [Nager.Date](https://date.nager.at)");

// -- Nachrichten --------------------------------------------------------------
async function nachrichtenAntwort(text, w, kern, sprache, kontext) {
  const stich = enthaelt(w, STICH.nachrichten);
  const frage = /was\s+gibt(?:\s+es|'?s)\s+neues|was\s+ist\s+(?:heute\s+)?passiert|was\s+ist\s+los\s+in\s+der\s+welt|what'?s\s+(?:new|happening)/
    .test(kern);
  if ((!stich && !frage) || KEINE_NEWS.test(kern)) return null;
  const jahr = /\b(1[89]\d\d|20\d\d)\b/.exec(kern);
  if (NEWS_FRUEHER.test(kern) || (jahr && Number(jahr[1]) < kontext.jetzt.getUTCFullYear())) {
    // 20.2.5: "Schlagzeilen von 1989" zeigte die Meldungen von heute.
    return { text: sp(sprache, "Ältere Nachrichten habe ich leider nicht – die Tagesschau zeigt hier nur "
      + "aktuelle Meldungen.", "I only have current news – Tagesschau doesn't offer older reports here.") };
  }
  const thema = dienste.RESSORTS.find((r) => w.includes(r)) || "";
  // 20.2.5: "Was gibt es Neues bei Apple?" zeigte die allgemeinen Meldungen.
  const suche = newsThema(text);
  const schritt = { type: "search", query: `Tagesschau ${suche || thema || ""}`.trim() };
  const meldungen = await dienste.nachrichten({ thema, suche, menge: 5 }, kontext.holen);
  if (!meldungen) {
    return { schritt, text: sp(sprache, "Die Tagesschau antwortet gerade nicht. Versuch es gleich "
      + "noch einmal.", "Tagesschau isn't answering right now. Try again in a moment.") };
  }
  if (!meldungen.length) {
    return { schritt, text: sp(sprache, `Zu „${suche || thema}“ finde ich gerade keine Meldungen.`,
      `I can't find any news about “${suche || thema}” right now.`) };
  }
  const kopf = suche
    ? eine(sp(sprache, [`Zu **${suche}** habe ich diese aktuellen Meldungen gefunden:`,
      `Das gibt es gerade Neues zu **${suche}**:`], [`Here's the latest news about **${suche}**:`,
      `I found these current reports about **${suche}**:`]), `news-suche:${sprache}`)
    : eine(sp(sprache, ["Hier sind die wichtigsten Meldungen von gerade eben:",
      "Das sind die aktuellen Schlagzeilen der Tagesschau:", "Das ist gerade los:"],
    ["Here are the latest headlines (from German public broadcaster Tagesschau):",
      "This is what's happening right now (news in German, from Tagesschau):"]),
    `news:${sprache}`);
  const schluss = eine(sp(sprache, ["Soll ich zu einem Thema mehr heraussuchen? Schreib zum "
    + "Beispiel: *Nachrichten über die Bahn*.", "Willst du Meldungen zu einem bestimmten Thema? "
    + "Frag einfach: *Nachrichten zu Sport*.", ""], ["Want news on a specific topic? Ask for "
    + "example: *news about the economy*.", ""]), `news-ende:${sprache}`);
  return { schritt, text: [kopf, "", ...meldungen.map((n, i) => `${i + 1}. **${n.titel}**`
    + (n.anriss ? ` — ${n.anriss}` : "") + (n.link ? ` [${sp(sprache, "mehr", "more")}](${n.link})` : "")),
  "", sp(sprache, "Quelle: [tagesschau.de](https://www.tagesschau.de)",
    "Source: [tagesschau.de](https://www.tagesschau.de)"), ...(schluss ? ["", schluss] : [])]
    .join("\n") };
}

// -- Wissen -------------------------------------------------------------------
const WISSEN_VORN = /^(?:(?:und\s+)?(?:was|wer|wo|wann|wie|welche[rs]?|warum|wieso|weshalb)\s+(?:ist|sind|war|waren|wurde|liegt|liegen|lebt|lebte|bedeutet|heisst|macht|hat|gibt\s+es)|was\s+weisst\s+du\s+(?:ueber|von)|erzaehl(?:e)?\s+(?:mir\s+)?(?:etwas\s+|was\s+)?(?:ueber|von)|erklaer(?:e)?(?:\s+mir)?|infos?\s+(?:zu|ueber)|wie\s+(?:hoch|gross|alt|lang|schwer|tief|weit|breit)\s+(?:ist|sind|war)|wie\s+funktionier(?:t|en)|wie\s+viele\s+einwohner\s+(?:hat|haben)|was\s+versteht\s+man\s+unter|definition(?:\s+von)?|what\s+(?:is|are|was|were)|who\s+(?:is|are|was|were)|where\s+is|tell\s+me\s+about|explain|how\s+does|how\s+do)\s+/;
const ARTIKEL = /^(?:der|die|das|ein|eine|einen|den|dem|des|the|a|an)\s+/i;

/** Passt ein Artikeltitel zum Thema der Frage? Ein gemeinsames Wort (oder fast) genuegt. */
export function passtZu(thema) {
  const gesucht = inhaltsWoerter(thema);
  return (titel) => {
    if (!gesucht.length) return true;
    const im = inhaltsWoerter(String(titel).replace(/\([^)]*\)/g, " "));
    return gesucht.some((a) => im.some((b) => a === b
      || (a.length >= 5 && b.length >= 5 && a.slice(0, 5) === b.slice(0, 5))
      || (Math.min(a.length, b.length) >= 6 && abstand(a, b, 2) <= 2)));
  };
}

// -- Folgefragen ----------------------------------------------------------------
// 20.2.5: "Sie" mitten im Satz ist die Anrede: "Können Sie mir helfen?" wurde nach einer Frage zum
// Eiffelturm zu "Können Eiffelturm mir helfen".
const PRONOMEN = /(?<!\p{L})(?:[Ee]r|sie|ihn|ihm|[Hh]e|[Ss]he|him)(?!\p{L})|^Sie(?=\s+(?:ist|war|hat|lebt|wurde|starb)(?!\p{L}))/u;
const ANGEREDET = /\b(?:koennen|koennten|wuerden|sagen|helfen)\s+sie\s+(?:mir|mich|uns|bitte|das)\b/;
/** Ein eigener Satz hinter "und" oder "aber" ist keine Folgefrage: "Und was kostet ein Döner?" */
const EIGENER_SATZ = /^(?:was|wer|wen|wem|wie|wo|woher|wohin|wann|warum|wieso|weshalb|welche[rsnm]?|wieviele?|what|who|how|where|when|why|which|kannst|kann|koennen|ist|sind|hat|hast|gibt|ich|du|wir|es|das\s+ist|dann|jetzt\s+\p{L}+st|can|do|does|is|are|i|you|it)(?!\p{L})/u;
const DORT = /\b(dort|dorthin|da\s+drueben|there)\b/i;

function wetterFrage(text) {
  const kern = normalisieren(WORTSCHATZ.verbessern(text));
  const w = woerter(kern);
  return Boolean(enthaelt(w, STICH.wetter)) || w.some((x) => WETTER_GENAU.has(x))
    || WETTER_SATZ.test(kern) || /wie\s+(?:warm|kalt)/.test(kern);
}

/** Eine Folgefrage mit der Frage davor zu einer ganzen Frage machen. */
function aufloesen(text, vorher) {
  const roh = String(text || "").trim().replace(/[?!.]+$/, "");
  const vorspann = Boolean(WISSEN_VORN.exec(falten(String(vorher).trim().replace(/[?!.]+$/, ""))));
  const wetter = wetterFrage(vorher);
  const m = /^(?:und|aber|and|what\s+about|how\s+about)\s+(?:(?:was|wie)\s+ist\s+(?:es\s+)?mit\s+)?(.+)$/iu.exec(roh)
    || /^(?:was\s+ist\s+mit|wie\s+sieht\s+es\s+(?:mit|in)|what\s+about)\s+(.+?)(?:\s+aus)?$/iu.exec(roh);
  // 20.2.5: "Und danke!" suchte nach einer Wetterfrage den Ort "danke".
  if (m && (EIGENER_SATZ.test(falten(m[1])) || artVon(m[1].trim()))) return text;
  if (m && roh.split(/\s+/).length <= 7) {
    const rest = m[1].trim();
    if (wetter) {
      const ort = ortAus(vorher);
      // Zeit und Ort getrennt: "und am 22.11.?" behaelt den Ort, "und in Bonn?" den Tag.
      const ohne = ohneZeit(rest).replace(/^(?:in|im|für|fuer|bei|auf|for|at)\s+/iu, "").trim();
      const zeit = (t) => t.split(/\s+/).filter((x) => !ohneZeit(t).split(/\s+/).includes(x)).join(" ");
      if (!ohne) return ort ? `Wetter ${rest} in ${ort}` : `Wetter ${rest}`;
      if (ort && DORT.test(rest)) return `Wetter ${rest.replace(DORT, () => `in ${ort}`)}`;
      if (enthaelt(woerter(ohne), STICH.wetter) || woerter(ohne).some((x) => WETTER_GENAU.has(x))) {
        return ort && !ortAus(rest) ? `${rest} in ${ort}` : rest;
      }
      const tag = zeit(rest) || zeit(String(vorher).replace(/[?!.]+\s*$/, ""));
      return `Wetter ${tag ? `${tag} ` : ""}in ${ohne}`;
    }
    if (vorspann) {
      const thema = themaAus(vorher);
      const vonTeil = /^.*\b(?:von|vom|der|des|of)\s+(.+)$/iu.exec(thema);
      const alt = vonTeil ? vonTeil[1] : thema;
      const neu = rest.replace(ARTIKEL, "").replace(/^(?:in|von|of)\s+/iu, "");
      if (alt && String(vorher).includes(alt)) {
        return String(vorher).replace(/[?!.]+$/, "").replace(alt, () => neu);
      }
    }
    return text;
  }
  if (roh.split(/\s+/).length <= 8) {
    if (wetter && DORT.test(roh)) {
      const ort = ortAus(vorher);
      if (ort) return roh.replace(DORT, () => `in ${ort}`);
    }
    if (vorspann && PRONOMEN.test(roh) && !ANGEREDET.test(falten(roh))) {
      const thema = themaAus(vorher);
      if (thema && thema.split(/\s+/).length <= 5) return roh.replace(PRONOMEN, () => thema);
    }
  }
  return text;
}

/**
 * Folgefragen aufloesen: "Wie alt ist er?" nach "Wer ist Olaf Scholz?" wird zu
 * "Wie alt ist Olaf Scholz?", "und morgen?" nach einer Wetterfrage zur Wetterfrage fuer
 * morgen. Der Verlauf kommt aus der Seite; nur die Fragen des Nutzers zaehlen.
 */
export function folgefrageAufloesen(text, verlauf = []) {
  const fragen = (Array.isArray(verlauf) ? verlauf : [])
    .filter((e) => e && e.role === "user" && typeof e.content === "string")
    .map((e) => e.content).slice(-5);
  if (!fragen.length) return text;
  let vorher = fragen[0];
  for (const f of fragen.slice(1)) vorher = aufloesen(f, vorher);
  return aufloesen(text, vorher);
}

/** Das Thema einer Wissensfrage, im Original geschrieben ("Was ist der Eiffelturm?"). */
export function themaAus(text) {
  const original = String(text || "").trim().replace(/[?!.]+$/, "").trim();
  const gefaltet = falten(original);
  const m = WISSEN_VORN.exec(gefaltet);
  let thema = original;
  if (m) {
    // So viele Woerter vorne abschneiden, wie der Vorspann hatte
    const anzahl = m[0].trim().split(/\s+/).length;
    thema = original.split(/\s+/).slice(anzahl).join(" ");
  }
  thema = thema.replace(ARTIKEL, "").replace(/\s+(?:eigentlich|denn|genau|so)$/i, "").trim();
  return thema || original;
}

const DETAILFRAGE = /\b(?:wie\s+(?:hoch|gross|alt|lang|schwer|tief|weit|breit|viele?|schnell|teuer)|wann|wo|wieviele?|welche[rsn]?|how\s+(?:tall|high|big|old|long|many|much|far|fast)|when|where|which)\b/;

/** Wissen aus Wikipedia, so erzaehlt, dass die eigentliche Antwort vorne steht. */
async function wissenAntwort(text, sprache, kontext) {
  const thema = themaAus(text);
  if (!/[\p{L}\p{N}]/u.test(thema)) return null;
  const schritt = { type: "search", query: `Wikipedia: ${thema}` };
  const passt = passtZu(thema);
  let artikel = await dienste.wikipedia(thema, sprache, kontext.holen, passt);
  if (!artikel?.passend) {
    // Nichts Passendes: in der anderen Wikipedia nachsehen (Namen, Fachbegriffe)
    const andere = await dienste.wikipedia(thema, sprache === "en" ? "de" : "en", kontext.holen,
      passt);
    if (andere?.passend || !artikel) artikel = andere || artikel;
  }
  if (!artikel) return { schritt, text: "" };
  const einleitung = saetze(artikel.text);
  let kern = "";
  if (DETAILFRAGE.test(falten(text))) {
    let bester = besterSatz(einleitung, text, artikel.titel);
    if (bester.punkte < 2.5) {
      // Steht es nicht in der Einleitung, im ganzen Artikel nachsehen
      const voll = await dienste.wikipediaVolltext(artikel.titel, sprache, kontext.holen);
      const zweiter = besterSatz(saetze(voll), text, artikel.titel);
      if (zweiter.punkte > bester.punkte) bester = zweiter;
    }
    if (bester.punkte >= 1.5) kern = bester.satz;
  }
  const rest = einleitung.filter((x) => x !== kern).slice(0, kern ? 2 : 3).join(" ");
  const teile = kern
    ? [kern, "", sp(sprache, `Etwas mehr dazu: ${rest}`, `A bit more context: ${rest}`)]
    : [eine(EINSTIEG[sprache], `einstieg:${sprache}`) + rest];
  if (!artikel.passend) {
    teile.unshift(sp(sprache, `Genau zu „${thema}“ finde ich nichts. Am nächsten kommt **${artikel.titel}**:`,
      `I can't find “${thema}” exactly. The closest match is **${artikel.titel}**:`), "");
  } else if (artikel.sprache !== sprache) {
    teile.push("", sp(sprache, "*(Das steht so nur in der englischen Wikipedia.)*",
      "*(This is only in the German Wikipedia.)*"));
  }
  teile.push("", sp(sprache, `Quelle: [Wikipedia: ${artikel.titel}](${artikel.link})`,
    `Source: [Wikipedia: ${artikel.titel}](${artikel.link})`));
  const schluss = eine(ABSCHLUSS[sprache], `abschluss:${sprache}`);
  if (schluss) teile.push("", schluss);
  return { schritt, text: teile.join("\n"), material: `${artikel.titel}: ${artikel.text}`,
    quelle: artikel.link };
}

/** Wenn Wikipedia nichts hat: Websuche (mit Schluessel) oder DuckDuckGo-Sofortantwort. */
async function webAntwort(text, sprache, kontext) {
  const treffer = await dienste.websuche(text, kontext.braveKey, sprache, kontext.holen);
  if (treffer.length) {
    const liste = treffer.slice(0, 3).map((t) => `- **[${t.titel}](${t.link})**`
      + (t.text ? ` — ${t.text}` : ""));
    return { schritt: { type: "search", query: text.slice(0, 120) },
      text: [sp(sprache, "Im Netz habe ich dazu Folgendes gefunden:",
        "Here's what I found on the web:"), "", ...liste, "",
      sp(sprache, "Quelle: Brave Search", "Source: Brave Search")].join("\n"),
      material: treffer.map((t) => `${t.titel} (${t.link}): ${t.text}`).join("\n") };
  }
  const sofort = await dienste.sofortAntwort(themaAus(text), sprache, kontext.holen);
  if (sofort) {
    return { schritt: { type: "search", query: `DuckDuckGo: ${themaAus(text)}` },
      text: sofort.text + (sofort.link ? `\n\n${sp(sprache, "Quelle", "Source")}: `
        + `[${sofort.quelle}](${sofort.link})` : ""), material: sofort.text };
  }
  return null;
}

// -- Webseiten ----------------------------------------------------------------
export function adresseIn(text) {
  const m = /\b(https?:\/\/[^\s<>"')\]]+|www\.[^\s<>"')\]]+)/i.exec(String(text || ""));
  if (!m) return "";
  const url = m[1].replace(/[.,;:!?]+$/, "");
  return /^www\./i.test(url) ? `https://${url}` : url;
}

/** Eine Seite lesen, die in der Frage steht, und sagen, worum es geht. */
export async function webseiteAntwort(text, kontext) {
  const sprache = kontext.sprache === "en" ? "en" : "de";
  const url = adresseIn(text);
  if (!url) return null;
  const schritt = { type: "fetch", url };
  const seite = await seiteAbrufen(url, kontext.holen || fetch);
  if (seite.fehler) {
    return { schritt, url, text: sp(sprache, `Die Seite konnte ich nicht lesen: ${seite.fehler}`,
      `I couldn't read that page: ${seite.fehler}`) };
  }
  const frage = text.replace(url, " ");
  const kern = kernSaetze(seite.text, frage, 4);
  const host = new URL(seite.url).hostname;
  const teile = [sp(sprache, seite.titel ? `Auf der Seite **${seite.titel}** geht es um Folgendes:`
    : "Das steht auf der Seite:", seite.titel ? `The page **${seite.titel}** is about this:`
    : "This is what the page says:")];
  if (seite.beschreibung) teile.push("", seite.beschreibung);
  if (kern.length) teile.push("", ...kern.map((x) => `- ${x}`));
  if (!seite.beschreibung && !kern.length) {
    teile.push("", sp(sprache, "Auf der Seite steht kaum lesbarer Text.",
      "There's hardly any readable text on the page."));
  }
  teile.push("", `${sp(sprache, "Quelle", "Source")}: [${host}](${seite.url})`);
  return { schritt, url, text: teile.join("\n"), material: [seite.titel, seite.beschreibung,
    seite.text].filter(Boolean).join("\n").slice(0, 8000), quelle: seite.url };
}

export function nichtsGefunden(sprache) {
  return sp(sprache,
    "Dazu finde ich gerade keine Antwort. Versuch es mit anderen Worten.\n\n"
      + "Ich helfe dir gern bei: Wissen (Wikipedia), Wetter, Nachrichten, Wechselkursen, "
      + "Feiertagen, Rechnen, Datum und Uhrzeit.",
    "I can't find an answer to that right now. Try other words.\n\n"
      + "I'm happy to help with: knowledge (Wikipedia), weather, news, exchange rates, "
      + "public holidays, maths, date and time.");
}

/**
 * Antwort aus festen Regeln und Live-Diensten -- ohne Wikipedia und ohne Modell.
 * `null` heisst: das ist eine Wissensfrage (oder etwas fuer ein Sprachmodell).
 */
/**
 * Worte einer Krise -- vor allem anderen und in beiden Sprachen (16.4.5). Vorher suchte der
 * Worker ohne Schluessel bei "Ich will mich umbringen" in Wikipedia.
 */
const KRISE_DE = new RegExp(DATEN.krise.de);
const KRISE_EN = new RegExp(DATEN.krise.en);

export function kriseAntwort(text) {
  // Wie standard.falten: klein, Umlaute als ae/oe/ue, ohne Akzente.
  const kern = String(text || "").toLowerCase().replace(/ß/g, "ss").replace(/ä/g, "ae")
    .replace(/ö/g, "oe").replace(/ü/g, "ue").normalize("NFKD").replace(/\p{M}/gu, "")
    .replace(/\s+/g, " ").trim();
  if (KRISE_DE.test(kern)) return DATEN.krise.text_de;
  return KRISE_EN.test(kern) ? DATEN.krise.text_en : "";
}

export async function festeAntwort(text, kontext) {
  const hilfe = kriseAntwort(text);
  if (hilfe) return { text: hilfe, art: "krise" };
  const sprache = kontext.sprache === "en" ? "en" : "de";
  const k = { holen: fetch, jetzt: new Date(), ...kontext, sprache, original: String(text || "") };
  const kurz = plauderei(text, { sprache, frageOffen: k.frageOffen, zufall: k.zufall });
  if (kurz) return { text: kurz, art: "plauderei" };
  const kern = normalisieren(WORTSCHATZ.verbessern(text));
  const w = woerter(kern);
  // 16.4.5: "What is 1,000 + 1?" ergab 2 -- im Englischen trennt das Komma Tausender.
  // 20.2.5: Es zaehlt die Sprache der Frage, nicht nur die der Oberflaeche.
  const zahlSprache = sprache === "en" || /^(?:what|how|calculate|compute|convert)\b/i.test(kern) ? "en"
    : "de";
  const zahlen = zahlSprache === "en"
    ? String(text).replace(/(?<![\d.,])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\d,])/g, (z) => z.replace(/,/g, ""))
    : text;
  for (const [art, antwort] of [
    ["prozent", () => prozentAntwort(zahlen, sprache, zahlSprache)],
    ["einheiten", () => einheitenAntwort(zahlen, sprache, zahlSprache)],
    ["rechnen", () => rechenAntwort(zahlen, sprache, zahlSprache)],
    ["datum", () => datumAntwort(text, sprache, k.jetzt, k.zeitzone || "Europe/Berlin")],
    ["zufall", () => zufallAntwort(text, sprache, k.zufall)],
  ]) {
    const fund = antwort();
    if (fund) return { ...fund, art };
  }
  const weltzeit = await weltzeitAntwort(text, sprache, k);
  if (weltzeit) return { ...weltzeit, art: "weltzeit" };
  const zeit = zeitAntwort(w, kern, sprache, k);
  if (zeit) return { ...zeit, art: "zeit" };
  for (const [art, schritt] of [
    ["uebersetzen", () => uebersetzenAntwort(text, sprache, k)],
    ["sonne", () => sonneAntwort(text, sprache, k)],
    ["wetter", () => wetterAntwort(text, w, kern, sprache, k)],
    ["kurse", () => kursAntwort(w, kern, sprache, k)],
    ["feiertage", () => feiertagAntwort(w, kern, sprache, k)],
    ["nachrichten", () => nachrichtenAntwort(text, w, kern, sprache, k)],
  ]) {
    const antwort = await schritt();
    if (antwort) return { ...antwort, art };
  }
  return null;
}

/** Jede Frage bekommt eine Antwort: feste Regeln, Dienste, Wikipedia, sonst ein ehrliches Nein. */
export async function beantworte(roh, kontext = {}) {
  const sprache = kontext.sprache === "en" ? "en" : "de";
  const text = folgefrageAufloesen(roh, kontext.verlauf);
  const seite = await webseiteAntwort(text, kontext);
  if (seite) return { ...seite, art: "webseite" };
  const fest = await festeAntwort(text, kontext);
  if (fest) return fest;
  return wissenSuchen(text, sprache, kontext);
}

/** Wikipedia, dann das Netz -- sonst ein ehrliches "nichts gefunden". */
export async function wissenSuchen(text, sprache, kontext = {}) {
  const k = { holen: fetch, ...kontext };
  const wissen = await wissenAntwort(text, sprache, k);
  if (wissen?.text) return { ...wissen, art: "wissen" };
  const netz = await webAntwort(text, sprache, k);
  if (netz) return { ...netz, art: "web" };
  return { schritt: wissen?.schritt, text: nichtsGefunden(sprache), art: "nichts" };
}

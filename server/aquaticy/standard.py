"""Aquaticy Standard: antwortet ohne Sprachmodell (seit 16.0.0, Aquaticy-Test).

Wer noch keinen API-Schluessel hat, bekommt trotzdem Antworten -- aus festen Regeln und
freien, oeffentlichen Quellen. Die Idee stammt aus dem Antwortsystem des Cloudflare-Workers
(worker/src/antworten.js); hier ist sie in Python, fuer die ganze App, und verbessert:

* **Rechnen** ueber den sicheren Rechner (aquaticy/calc.py, AST mit Positivliste), dazu
  Prozente und Mehrwertsteuer ("200 plus 19 %", "119 € brutto in netto").
* **Einheiten**: Laenge, Gewicht, Volumen, Flaeche, Tempo, Zeit, Daten und Temperatur.
* **Datum und Uhrzeit** in deutscher Zeit (aquaticy/zeit.py), Tage bis Weihnachten, Silvester,
  Ostern oder einem Datum, der Wochentag eines Datums, Kalenderwoche.
* **Wetter** (Open-Meteo), **Wechselkurse** (EZB ueber Frankfurter), **Nachrichten** und
  **Wissen** (Wikipedia-Zusammenfassung) -- jeweils mit Quelle.
* **Nachrichten schreiben** (1.1.0): Aus den Meldungen der festen Quellen (aquaticy/nachrichten.py,
  nach Wichtigkeit geordnet) schreibt Aquaticy Standard einen Ueberblick -- auch zu einem Thema
  ("Nachrichten zur Ukraine") -- und fasst einen Artikel zusammen, wenn man eine Meldung antippt.
  Die Saetze stammen aus dem Text; ausgewaehlt und geordnet werden sie fest berechnet
  (aquaticy/schreiber.py), ohne Sprachmodell.
* **Gespraechsspeicher**: "Fuer welchen Ort?" -> "Erkelenz" reicht; der zuletzt genannte Ort
  gilt weiter ("und morgen?", "was soll ich anziehen?").
* **Zufall und Spass**: Wuerfel, Muenze, Zufallszahl, "A oder B?", Witze.
* **Zahlen und Texte** (16.0.3): Wurzeln, Primzahlen, Schaltjahre, roemische Zahlen, Binaer,
  Durchschnitt, Sternzeichen; Buchstaben zaehlen, rueckwaerts schreiben, buchstabieren.
* **Besondere Tage** (16.0.3): Muttertag, Advent, Halloween, Zeitumstellung und mehr.
* **Secure Pro**: Antworten aus dem festen Sicherheitswissen (aquaticy/secure_knowledge.py).
* **Deine Daten**: Was du ihm sagst ("ich wohne in Bremen"), merkt sich Aquaticy wie sonst im
  Gedaechtnis (aquaticy/memory_auto.py, feste Muster, ohne Modell). Aquaticy Standard bestaetigt
  das und nutzt es: Eine Wetterfrage ohne Ort gilt fuer deinen Wohnort.

Netz: nur feste, oeffentliche HTTPS-Adressen (keine Adresse aus der Frage), kurze Zeitgrenzen,
hoechstens 512 KB je Antwort. Findet Aquaticy Standard nichts, sagt es das ehrlich -- und dass
ein API-Schluessel (Add-ons) freie Antworten auf alles bringt.
"""

from __future__ import annotations

import calendar
import decimal
import fractions
import json
import math
import random
import re
import statistics
import unicodedata
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import quote

from aquaticy import kontext

MODEL_ID = "aquaticy/standard"
LABEL = "Aquaticy Standard"
MAX_BYTES = 512 * 1024
TIMEOUT = 8.0

#: Was ein Abruf liefern muss: (url) -> JSON oder None. Tests geben eine eigene Funktion.
Holen = Callable[[str], Any]

KEY_HINT = ("\n\n*Übrigens: Ich bin Aquaticy Standard und komme ohne Sprachmodell aus. Mit "
            "einem API-Schlüssel (Einstellungen → Add-ons) kann ich dir zu allem frei antworten.*")
KEY_HINT_EN = ("\n\n*Aquaticy Standard answers without a language model. With an API key "
               "(Settings → Add-ons) you get free answers to anything.*")


# -- Netz ---------------------------------------------------------------------------------------

ERLAUBTE_HOSTS = ("de.wikipedia.org", "en.wikipedia.org", "api.open-meteo.com",
                  "geocoding-api.open-meteo.com", "api.frankfurter.app", "www.tagesschau.de")
# 16.4.2: Wikipedia in jeder Sprache, die Aquaticy Standard kennt (feste Liste).
ERLAUBTE_HOSTS += tuple(h for h in __import__("aquaticy.weltsprachen", fromlist=["x"]).WIKI_HOSTS
                        if h not in ERLAUBTE_HOSTS)


def holen_json(url: str) -> Any:
    """Holt JSON von einer der festen Adressen. None bei jedem Fehler."""
    from urllib.parse import urlsplit

    teile = urlsplit(url)
    if teile.scheme != "https" or teile.hostname not in ERLAUBTE_HOSTS:
        return None
    try:
        import httpx

        with httpx.Client(timeout=TIMEOUT, follow_redirects=False,
                          headers={"User-Agent": "Aquaticy-Standard/16"}
                          ) as client, client.stream("GET", url) as antwort:
            if antwort.status_code != 200:
                return None
            daten = b""
            for stueck in antwort.iter_bytes():
                daten += stueck
                if len(daten) > MAX_BYTES:
                    return None
        return json.loads(daten)
    except Exception:
        return None


# -- Text ---------------------------------------------------------------------------------------

def falten(text: str) -> str:
    """Kleinbuchstaben, Umlaute als ae/oe/ue, ohne Satzzeichen am Rand."""
    text = text.lower().replace("ß", "ss")
    for alt, neu in (("ä", "ae"), ("ö", "oe"), ("ü", "ue")):
        text = text.replace(alt, neu)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text).strip(" ?!.,;:")


def zahl(text: str) -> float:
    """'1.234,5' oder '1234.5' oder '1,5' als Zahl."""
    text = text.strip().replace(" ", "")
    if re.fullmatch(r"-?[1-9]\d{0,2}(?:\.\d{3})+", text):
        # "1.000" und "12.500": deutscher Tausenderpunkt. Vorher war "1.000" eins (16.4.5).
        # 20.2.5: "0.500" ist ein halbes -- vorher wurden daraus 500.
        return float(text.replace(".", ""))
    if "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".")
    elif text.count(".") > 1:
        # 1.000.000: mehrere Punkte trennen Tausender (16.1.6).
        text = text.replace(".", "")
    elif "," in text:
        text = text.replace(",", ".")
    return float(text)


HOCHZAHL = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")


def gefragt(wert: float) -> str:
    """Eine Zahl aus der Frage, so genau wie eingegeben (20.2.5: "3,375 plus 10 %")."""
    return schoen(wert, 10)


def schoen(wert: float, stellen: int = 2) -> str:
    """Deutsche Schreibweise: 1.234,56 -- ohne ueberfluessige Nullen."""
    if isinstance(wert, int) and not isinstance(wert, bool):
        # Ganze Zahlen exakt: 9999999999 * 9999999999 ist ...0001, nicht ...2048 (Gleitkomma).
        return f"{wert:,}".replace(",", ".")
    if math.isinf(wert) or math.isnan(wert):
        return str(wert)
    # 17.1.1: Gleitkomma kennt nur etwa 15 gueltige Stellen. "1,5 * 10^30" zeigte vorher
    # "1.500.000.000.000.000.170.564.425.613.312", "1/7000000" ergab "0".
    if stellen == 2 and 0 < abs(wert) < 1:
        # 20.2.5: "1 % von 0,5" ergab 0,01 (richtig 0,005), "50 % von 0,25" 0,12.
        stellen = min(10, 2 - math.floor(math.log10(abs(wert))))
    klein = 10.0 ** -stellen if stellen >= 4 else 0.5 * 10 ** -stellen
    if wert and (abs(wert) >= 1e15 or abs(wert) < klein):
        mantisse, hoch = f"{wert:.{max(stellen, 6)}e}".split("e")
        mantisse = mantisse.rstrip("0").rstrip(".").replace(".", ",")
        return f"{mantisse} · 10{str(int(hoch)).translate(HOCHZAHL)}"
    if stellen >= 4 and 0 < abs(wert) < 1:
        # 20.2.4: gueltige Stellen -- "3 Zoll in km" hiess 0,0001 km (31 % daneben), 1/7000
        # hiess 0,000143.
        stellen = max(stellen, stellen - 1 - math.floor(math.log10(abs(wert))))
    gerundet = round(wert, stellen)
    if gerundet == int(gerundet) and abs(gerundet) < 1e15:
        text = f"{int(gerundet):,}"
    else:
        text = f"{gerundet:,.{stellen}f}".rstrip("0").rstrip(".")
    return text.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


# 17.0.0: nie mitten in einer Ziffernfolge beginnen -- sonst bis zu 40 s fuer 2000 Ziffern.
ZAHL = r"(-?(?<!\d)(?<!\d[.,])\d[\d.,]*)"
#: Eine Einheit beginnt nie mit einer Ziffer ("km2" ja, "2km" nein) -- sonst wieder n hoch 3.
EINHEIT = r"([a-z°/][a-z°/0-9]*)"


def jahr_aus(kern: str) -> int | None:
    """Ein ausdrueckliches Jahr ("Ostern 2024") -- sonst None. Nur der gregorianische Kalender."""
    # 17.1.1: 1583 bis 9999 -- vorher nur 1600 bis 2999 ("Ostern 1583" nannte Ostern 2027).
    treffer = re.search(r"(?<![\d.])(158[3-9]|159\d|1[6-9]\d\d|[2-9]\d\d\d)(?![\d.,])", kern)
    return int(treffer.group(1)) if treffer else None


# -- Rechnen und Prozente -----------------------------------------------------------------------

RECHEN_VORN = re.compile(
    r"^(?:was\s+(?:ist|ergibt|gibt|sind|macht)|wie\s*viel\s+(?:ist|sind|ergibt|macht)|"
    r"rechne(?:\s+mal)?(?:\s+aus)?|berechne(?:\s+mir)?|what\s+is|what'?s|calculate|"
    # 16.4.5: "¿Cuánto es 2+2?", "Combien font 2+2 ?" -- ohne erkannte Sprache kam vorher eine
    # deutsche Absage.
    r"¿?\s*cuanto\s+(?:es|son)|combien\s+(?:font|fait)|quanto\s+(?:fa|e)|hoeveel\s+is|"
    r"ile\s+(?:to\s+)?(?:jest|bedzie)|kac\s+eder|hur\s+mycket\s+a?e?r|hvor\s+meget\s+er)\s+")
WOERTER = (("multiplied by", "*"), ("divided by", "/"), ("to the power of", "**"),
           ("times", "*"), ("plus", "+"), ("minus", "-"), ("mal", "*"), ("geteilt durch", "/"),
           ("durch", "/"), ("hoch", "**"), ("modulo", "%"), ("mod", "%"), ("x", "*"),
           ("×", "*"), ("÷", "/"), ("^", "**"))


#: 20.2.4: "Kannst du 5 + 3 ausrechnen?", "Bitte rechne 5 mal 3 aus", "rechne bitte 12 plus 13".
_RECHEN_BITTE = re.compile(
    r"^\s*(?:bitte\s+)?(?:(?:kannst|koenntest|könntest|kannste)\s+du\s+(?:(?:mir|bitte|mal|schnell|"
    r"kurz)\s+)*|(?:rechne|berechne)\s+(?:(?:mir|bitte|mal|schnell|kurz)\s+)*|how\s+much\s+is\s+|"
    r"can\s+you\s+(?:please\s+)?(?:calculate|compute|work\s+out)\s+|bitte\s+(?=[\d(]))", re.I)
_RECHEN_ENDE = re.compile(r"\s+(?:bitte\s+)?(?:ausrechnen|berechnen|rechnen|zusammenrechnen|"
                          r"aus|bitte|please)\s*[?.!]*\s*$", re.I)


def _rechen_worte(text: str) -> str:
    """Hoefliche Umschreibung weg, "5 · 3" und "5 − 3" mit den Zeichen des Rechners."""
    text = re.sub(r"(?<=[\d)\s])[·∙⋅](?=[\s\d(])", "*", text).replace("−", "-")
    text = re.sub(r"(?<=[\d)])\s+–\s+(?=[\d(])", " - ", text)
    kurz = _RECHEN_BITTE.sub("", text, count=1)
    kurz = _RECHEN_ENDE.sub("", kurz, count=1) if kurz != text else text
    return kurz if re.search(r"\d", kurz) else text


#: "24/7" und "9/11" sind feste Ausdruecke, keine Rechnung (20.2.5: ergab 3,428571 und 0,818182).
_REDEWENDUNG = re.compile(r"^(?:was\s+(?:ist|bedeutet|heisst)|what(?:'s|\s+(?:is|does|means?)))\s+"
                          r"(?:24\s*/\s*7|9\s*/\s*11)(?![\d.,/])")


def rechnen(text: str) -> str:
    from aquaticy.calc import ZuGross, calculate

    if _REDEWENDUNG.search(falten(str(text))):
        return ""
    # 16.4.5: "3 zum Quadrat", "3 squared", "4²", "√16", "100 : 4", "Kubikwurzel von 27",
    # "minus 5 plus 3" und "15 modulo 4" kannte Standard vorher nicht.
    text = _rechen_worte(str(text))
    roh = text.replace("²", " ** 2").replace("³", " ** 3")
    roh = re.sub(r"√\s*(\d[\d.,]*)", r"(\1 ** 0.5)", roh)
    kern = RECHEN_VORN.sub("", falten(roh)).rstrip("= ")
    # 16.4.5: "5!", "10 Fakultät", "Fakultät von 6" -- der Worker konnte das schon.
    # Das "!" steht im Original -- falten() nimmt Satzzeichen am Ende weg.
    ausrufe = RECHEN_VORN.sub("", str(text).lower().strip()).strip(" ?.")
    fakultaet = (re.fullmatch(r"(\d{1,3})\s*!", ausrufe)
                 or re.fullmatch(r"(\d{1,3})\s+fakultaet|fakultaet\s+(?:von\s+)?(\d{1,3})",
                                 kern.strip()))
    if fakultaet:
        n = int(next(g for g in fakultaet.groups() if g))
        if n > 100:
            return "Das wird mir zu groß – Fakultäten rechne ich bis 100 aus."
        return f"**{schoen(math.factorial(n))}**"
    # 17.1.1: "3! + 4!", "pi mal 2", "1e3 + 1", "sin(30)", "Logarithmus von 100" -- vorher
    # Wikipedia mit dem halben Ausdruck als Thema.
    vorher_ = kern
    vorbereitet = _rechen_vorbereiten(str(text), kern)
    if vorbereitet is None:
        return "Das wird mir zu groß – Fakultäten rechne ich bis 100 aus."
    if vorbereitet == KEINE_REELLE:
        return "Dafür gibt es keine reelle Zahl als Ergebnis."
    if vorbereitet == NICHT_DEFINIERT:
        return "Das ist für diese Zahl nicht definiert."
    if vorbereitet == UNGUELTIG:
        return ""
    kern = vorbereitet
    funktion = kern != vorher_ and bool(re.search(
        r"\b(?:sin|cos|tan|ln|log|lg|sqrt|pi|logarithmus|sinus|kosinus|cosinus|tangens)\b|π|!",
        vorher_ + " " + str(text).lower()))
    kern = re.sub(r"\s+(?:zum\s+quadrat|squared|im\s+quadrat)\b", " ** 2", kern)
    kern = re.sub(r"\s+(?:hoch\s+drei|cubed)\b", " ** 3", kern)
    kern = re.sub(r"(?<=\d)\s+:\s+(?=[\d(])", " / ", kern)
    # 16.4.5: "27 hoch 1/3" ergab 9 -- mit "hoch" ist der ganze Bruch der Exponent.
    kern = re.sub(r"\bhoch\s+(-?\d+)\s*/\s*(\d+)", r"hoch (\1/\2)", kern)
    for wort, zeichen in WOERTER:
        # 20.2.4: auch vor einem Minus ("10^-3", "2 hoch -3").
        kern = re.sub(rf"(?:(?<=[\d\s)])|^){re.escape(wort)}(?=[\s\d(]|-\d)", f" {zeichen} ", kern)
    # 16.4.5: erst die dritte Wurzel -- vorher griff "wurzel aus 27" in "dritte Wurzel aus 27"
    # zuerst, und es kam keine Antwort.
    kern = re.sub(r"(?:die\s+|the\s+)?(?:kubikwurzel|dritte\s+wurzel)\s+(?:aus|von)\s+"
                  r"(\d[\d.,]*)|(?:the\s+)?cube\s+root\s+of\s+(\d[\d.,]*)",
                  lambda t: f"({t.group(1) or t.group(2)} ** (1/3))", kern)
    if re.search(r"\b(?:quadrat)?wurzel\s+(?:aus|von)\s+(?:minus\s+|-\s*)\d|"
                 r"\bsquare\s+root\s+of\s+(?:minus\s+|-\s*)\d", kern):
        return "Die Wurzel aus einer negativen Zahl ist keine reelle Zahl."
    kern = re.sub(r"\b(?:die\s+|the\s+)?(?:quadrat)?wurzel\s+(?:aus|von)\s+"
                  r"(\d[\d.,]*|\([^()]*\))|(?:the\s+)?square\s+root\s+of\s+(\d[\d.,]*)",
                  lambda t: f"({t.group(1) or t.group(2)} ** 0.5)", kern)
    # 1.000.000 oder 1.234,5: Die Punkte trennen Tausender.
    # 16.4.5: auch eine einzelne Gruppe ("1.000 + 1" ergab vorher 2).
    kern = re.sub(r"(?<![\d.,])[1-9]\d{0,2}(?:\.\d{3})+(?![\d.])|"
                  r"(?<![\d.,])[1-9]\d{0,2}\.\d{3}(?=,\d)",
                  lambda t: t.group(0).replace(".", ""), kern)
    if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", kern.strip()):
        return ""  # "2026-12-24" ist ein Datum, keine Rechnung (16.4.5)
    if not re.fullmatch(r"[\d\s.,+\-*/()%]+", kern) or not re.search(r"\d", kern):
        return ""
    if not re.search(r"[+\-*/%]", kern) and not funktion:
        return ""
    try:
        ergebnis = calculate(kern)
    except Exception as fehler:
        grund = str(fehler).lower()
        if "null" in grund:
            return "Durch null kann man nicht teilen – das Ergebnis ist nicht definiert."
        if isinstance(fehler, ZuGross):
            return "Das wird mir zu groß – so hohe Potenzen rechne ich nicht aus."
        if "reell" in grund:
            # 17.1.1: "(-8)^0,5" ging vorher als Thema zu Wikipedia.
            return "Dafür gibt es keine reelle Zahl als Ergebnis."
        if "zu lang" in grund:
            # 19.0.1: "100! + 100!" ging vorher als Thema zu Wikipedia.
            return "Der Ausdruck ist mir zu lang."
        return ""
    if isinstance(ergebnis, complex) or math.isinf(ergebnis) or math.isnan(ergebnis):
        return "Dafür gibt es keine reelle Zahl als Ergebnis."
    return f"**{schoen(ergebnis, 6)}**"


#: 17.1.1: Meldungen von rechnen() auf Englisch -- "Calculate 5/0" bekam vorher "Durch null kann
#: man nicht teilen – das Ergebnis is nicht definiert".
_RECHNEN_EN = {
    "Das wird mir zu groß – Fakultäten rechne ich bis 100 aus.":
        "That gets too big – I calculate factorials up to 100.",
    "Die Wurzel aus einer negativen Zahl ist keine reelle Zahl.":
        "The square root of a negative number is not a real number.",
    "Durch null kann man nicht teilen – das Ergebnis ist nicht definiert.":
        "You can't divide by zero – the result is undefined.",
    "Das wird mir zu groß – so hohe Potenzen rechne ich nicht aus.":
        "That gets too big – I don't calculate powers that high.",
    "Dafür gibt es keine reelle Zahl als Ergebnis.": "There is no real number as a result.",
    "Das ist für diese Zahl nicht definiert.": "That is undefined for this number.",
    "Der Ausdruck ist mir zu lang.": "That expression is too long for me.",
}


#: 19.0.1: fuer englische Fragen mit einem Jahr ausserhalb des Kalenders.
JAHR_AUSSERHALB_EN = "I can only work with years from 1 to 9999."

_FUNKTIONEN = {"sin": lambda x: math.sin(math.radians(x)),
               "cos": lambda x: math.cos(math.radians(x)),
               "tan": lambda x: math.tan(math.radians(x)),
               "ln": math.log, "log": math.log10, "lg": math.log10, "sqrt": math.sqrt,
               "wurzel": math.sqrt}


def _rechen_vorbereiten(original: str, kern: str) -> str | None:
    """17.1.1: Fakultaet, pi, Zehnerpotenz und Funktionen in einen reinen Ausdruck umschreiben.

    Returns: den Ausdruck -- oder None, wenn eine Fakultaet zu gross wird.
    """
    from aquaticy.calc import calculate

    roh = RECHEN_VORN.sub("", original.lower().strip()).strip(" ?.=")
    if "!" in roh and re.fullmatch(r"[\d\s+\-*/().,!^x×]+", roh):
        kern = roh.replace("×", "*").replace("x", "*").replace("^", "**")
    zu_gross = False

    def fakultaet(t: re.Match[str]) -> str:
        nonlocal zu_gross
        n = int(t.group(1))
        if n > 100:
            zu_gross = True
            return "0"
        return str(math.factorial(n))

    kern = re.sub(r"(?<![\d.])(\d{1,3})\s*!(?!=)", fakultaet, kern)
    if zu_gross:
        return None
    kern = re.sub(r"\b(?:pi|π)\b|π", str(math.pi), kern)
    kern = re.sub(r"(?<![\w.])(\d+(?:[.,]\d+)?)e([+-]?\d{1,3})\b",
                  lambda t: f"({t.group(1)} * 10 ** {t.group(2)})", kern)
    kern = re.sub(r"\b(?:der\s+)?(?:zehner)?logarithmus\s+(?:von|aus)\s+(\d[\d.,]*)",
                  r"log(\1)", kern)
    kern = re.sub(r"\b(?:der\s+)?(sinus|kosinus|cosinus|tangens)\s+(?:von\s+)?(\d[\d.,]*)",
                  lambda t: {"sinus": "sin", "kosinus": "cos", "cosinus": "cos",
                             "tangens": "tan"}[t.group(1)] + f"({t.group(2)})", kern)
    for _ in range(5):
        treffer = re.search(r"\b(sin|cos|tan|ln|log|lg|sqrt)\s*\(([^()]*)\)", kern)
        if not treffer:
            break
        name = treffer.group(1)
        innen = re.sub(r"\be\b", str(math.e), treffer.group(2))
        try:
            x = float(calculate(innen))
        except Exception as fehler:
            return "(1/0)" if "null" in str(fehler).lower() else UNGUELTIG
        # 19.0.1: sqrt(-4), ln(0) und tan(90) sind keine Division durch null.
        if name == "tan" and math.isclose(x % 180, 90):
            return NICHT_DEFINIERT
        try:
            wert = _FUNKTIONEN[name](x)
        except (ValueError, ArithmeticError):
            return NICHT_DEFINIERT if x == 0 and name in ("ln", "log", "lg") else KEINE_REELLE
        # 19.0.1: ohne Exponent ("1.7e-06" fiel durch die Zeichenpruefung).
        zahl = format(decimal.Decimal(repr(round(wert, 12))), "f")
        kern = kern[:treffer.start()] + f"({zahl})" + kern[treffer.end():]
    return kern


#: 19.0.1: Marken aus _rechen_vorbereiten -- statt "(1/0)" fuer jeden Fehler einer Funktion.
KEINE_REELLE = "keine-reelle-zahl"
NICHT_DEFINIERT = "nicht-definiert"
UNGUELTIG = "ungueltig"


PROZENT_VON = re.compile(rf"{ZAHL}\s*(?:%|prozent|percent)\s+(von|aus|of)\s+{ZAHL}")
PROZENT_PLUS = re.compile(rf"{ZAHL}\s*(?:€|eur|euro)?\s*(plus|minus|\+|-|abzueglich|zuzueglich)"
                          rf"\s*{ZAHL}\s*(?:%|prozent)")
#: 16.4.5: "10 Prozent mehr als 50", "20 % weniger als 150".
PROZENT_MEHR = re.compile(rf"{ZAHL}\s*(?:%|prozent)\s+(mehr|weniger)\s+als\s+{ZAHL}")
#: 16.4.5: "30 von 120 in Prozent", "Von 80 auf 100 sind wie viel Prozent?"
PROZENT_IN = re.compile(rf"{ZAHL}\s+von\s+{ZAHL}\s+(?:in|als)\s+prozent")
PROZENT_AUF = re.compile(rf"\bvon\s+{ZAHL}\s+auf\s+{ZAHL}\s+(?:sind|ist|macht)\s+(?:das\s+|es\s+)?"
                         r"wie\s*viel\w*\s+prozent")
#: 16.4.5: "das Doppelte von 21".
VIELFACHE = {"doppelte": 2, "dreifache": 3, "vierfache": 4, "fuenffache": 5, "zehnfache": 10,
             "hundertfache": 100}
VIELFACH_VON = re.compile(r"\b(doppelte|dreifache|vierfache|fuenffache|zehnfache|hundertfache)"
                          rf"\s+(?:von|aus)\s+{ZAHL}")
#: 16.4.5: "Preis 80 Euro, 25 % Rabatt".
RABATT_HINTEN = re.compile(rf"{ZAHL}\s*(?:€|eur|euro)\s*,?\s*(?:und\s+|mit\s+)?{ZAHL}\s*"
                           r"(?:%|prozent)\s+(rabatt|nachlass|skonto|aufschlag)\b")
#: 16.4.5: "19 % MwSt auf 50 €", "Mehrwertsteuer von 100 Euro", "MwSt in 119 Euro".
MWST = re.compile(r"\b(?:mwst|mehrwertsteuer|umsatzsteuer|ust|vat)\b")
#: 20.4.1: auch "200 Euro brutto, wie viel ist das netto?" und "Wie viel netto sind 200 € brutto?"
BRUTTO_NETTO = re.compile(rf"{ZAHL}\s*(?:€|eur|euro)?\s*(brutto|netto)\b[^\d]{{0,60}}?\b"
                          r"(netto|brutto)\b")
NETTO_BRUTTO = re.compile(rf"\b(netto|brutto)\b[^\d]{{0,40}}?{ZAHL}\s*(?:€|eur|euro)?\s*"
                          r"(brutto|netto)\b")


#: 16.3.0: "ein Drittel von 90", "die Hälfte von 37", "drei Viertel von 200".
BRUECHE = {"halb": 2, "haelfte": 2, "drittel": 3, "viertel": 4, "fuenftel": 5, "sechstel": 6,
           "achtel": 8, "zehntel": 10, "hundertstel": 100}
ZAEHLER = {"ein": 1, "eine": 1, "einen": 1, "die": 1, "zwei": 2, "drei": 3, "vier": 4,
           "fuenf": 5, "sieben": 7, "neun": 9}
BRUCH_VON = re.compile(r"\b(?:(ein|eine|einen|die|zwei|drei|vier|fuenf|sieben|neun|\d+)\s+)?"
                       r"(halb|haelfte|drittel|viertel|fuenftel|sechstel|achtel|zehntel|"
                       rf"hundertstel)\s+(?:von|aus)\s+{ZAHL}")
PROZENT_ANTEIL = re.compile(rf"wie\s*viele?\s+prozent\s+(?:sind|ist|macht|machen|ergeben)\s+"
                            rf"{ZAHL}\s+(?:von|aus)\s+{ZAHL}")
PROZENT_ANTEIL_VORN = re.compile(rf"{ZAHL}\s+(?:sind|ist|macht|machen|ergeben)\s+"
                                 rf"wie\s*viele?\s+prozent\s+(?:von|aus)\s+{ZAHL}")
PROZENT_ABSTAND = re.compile(
    rf"um\s+wie\s*viel(?:e)?\s+prozent\s+(?:ist|sind|liegt|war|waere)\s+{ZAHL}\s+(?:\w+\s+)?"
    r"(?:groesser|hoeher|mehr|teurer|kleiner|niedriger|weniger|billiger|guenstiger)\s+als\s+"
    + ZAHL)
RABATT = re.compile(rf"{ZAHL}\s*(?:%|prozent)\s+(rabatt|nachlass|skonto|aufschlag)\s+"
                    rf"(?:auf|von|fuer)\s+{ZAHL}")


_GROESSER = ("groesser", "hoeher", "mehr", "bigger", "larger", "greater", "higher", "more")
_VERGLEICH_EN = ("bigger", "larger", "greater", "higher", "more", "smaller", "lower", "less")
_VERGLEICH_WORT = (r"(groesser|kleiner|hoeher|niedriger|mehr|weniger|bigger|larger|greater|"
                   r"smaller|higher|lower|more|less)")
VERGLEICH_WAHL = re.compile(
    r"(?:was|welche\s+zahl|welches|which(?:\s+number)?|what)\s+(?:ist|is)\s+(?:the\s+)?"
    + _VERGLEICH_WORT + rf"\s*[,:]?\s*{ZAHL}\s+(?:oder|or)\s+{ZAHL}")
VERGLEICH_JA = re.compile(rf"(?:ist|is)\s+{ZAHL}\s+" + _VERGLEICH_WORT
                          + rf"\s+(?:als|than)\s+{ZAHL}")


def zahlen_vergleich(kern: str, englisch: bool = False) -> str:
    """17.1.1: "Was ist größer, 0,5 oder 0,45?" -- vorher eine Suche auf Wikipedia oder
    "kann ich nicht"."""
    kern = kern.strip(" ?!.")
    wahl = VERGLEICH_WAHL.fullmatch(kern)
    ja = None if wahl else VERGLEICH_JA.fullmatch(kern)
    if wahl:
        wort, roh_a, roh_b = wahl.groups()
    elif ja:
        roh_a, wort, roh_b = ja.groups()
    else:
        return ""
    englisch = englisch or wort in _VERGLEICH_EN
    if englisch:
        roh_a, roh_b = englische_zahlen(roh_a), englische_zahlen(roh_b)
    a, b = zahl(roh_a.rstrip(".,")), zahl(roh_b.rstrip(".,"))
    groesser = wort in _GROESSER
    if a == b:
        text = (f"Both numbers are equal ({gefragt(a)})." if englisch
                else f"Beide Zahlen sind gleich groß ({gefragt(a)}).")
        return _englisch(text) if englisch else text
    oben, unten = (a, b) if a > b else (b, a)
    if wahl:
        sieger, anderer = (oben, unten) if groesser else (unten, oben)
        text = (f"**{gefragt(sieger)}** is {'bigger' if groesser else 'smaller'} than "
                f"{gefragt(anderer)}." if englisch else
                f"**{gefragt(sieger)}** ist {'größer' if groesser else 'kleiner'} als "
                f"{gefragt(anderer)}.")
        return _englisch(text) if englisch else text
    stimmt = (a > b) == groesser
    richtung = ("bigger" if a > b else "smaller") if englisch else (
        "größer" if a > b else "kleiner")
    if englisch:
        return _englisch(f"{'Yes' if stimmt else 'No'}, {gefragt(a)} is **{richtung}** than "
                         f"{gefragt(b)}.")
    return f"{'Ja' if stimmt else 'Nein'}, {gefragt(a)} ist **{richtung}** als {gefragt(b)}."


def preis(wert: float, waehrung: str = "€") -> str:
    """20.4.1: "59,90 €" statt "59,9 €". Ganze Betraege bleiben kurz: "50 €"."""
    text = gefragt(wert)
    return f"{text}{'0' if re.search(r',[0-9]$', text) else ''} {waehrung.strip()}"


def _wert(wert: float, waehrung: str, ergebnis: bool = False) -> str:
    """Eine Zahl, mit Waehrung als Preis. Ein Ergebnis in Euro auf den Cent genau."""
    if not waehrung or (ergebnis and 0 < abs(wert) < 0.01):
        return (schoen(wert) if ergebnis else gefragt(wert)) + waehrung
    # Ein Hauch dazu: 1,005 ist als Gleitkommazahl etwas kleiner und wuerde abgerundet.
    return preis(round(wert + math.copysign(1e-9, wert), 2) if ergebnis else wert, waehrung)


def _waehrung(stelle: str) -> str:
    """" €", " $" oder leer -- was in diesem Teil der Frage steht."""
    if re.search(r"€|\beuros?\b|\beur\b", stelle):
        return " €"
    return " $" if re.search(r"\$|\bdollars?\b|\busd\b", stelle) else ""


def _steuersatz(kern: str) -> float:
    """Der genannte Steuersatz ("bei 7 %") -- sonst 19 %."""
    treffer = re.search(r"(\d{1,2}(?:[.,]\d)?)\s*(?:%|prozent)", kern)
    satz = zahl(treffer.group(1)) if treffer else 19.0
    return satz if 0 < satz < 100 else 19.0


def _mwst(kern: str) -> str:
    satz = _steuersatz(kern)
    ohne = re.sub(r"(\d{1,2}(?:[.,]\d)?)\s*(?:%|prozent)", " ", kern)
    treffer = re.search(rf"\b(?:in|bei|im\s+preis\s+von)\s+{ZAHL}\s*(?:€|eur|euro)?", ohne)
    if not treffer:
        # 17.1.1: "119 Euro brutto ..." -- vorher "kann ich nicht".
        treffer = re.search(rf"{ZAHL}\s*(?:€|eur|euro)?\s*brutto\b", ohne)
    if treffer:
        brutto = zahl(treffer.group(1))
        steuer = brutto - brutto / (1 + satz / 100)
        return (f"In {geld(brutto)} stecken **{geld(steuer)}** Mehrwertsteuer "
                f"({gefragt(satz)} %, netto {geld(brutto - steuer)}).")
    # 20.4.1: "200 Euro ohne 19 % Mehrwertsteuer", "119 € ohne MwSt" -- vorher "kann ich nicht"
    # oder eine Suche auf Wikipedia.
    treffer = re.search(rf"{ZAHL}\s*(?:€|euros?|eur)?\s*(?:ohne|abzueglich|exkl(?:usive)?\.?|"
                        r"without|excluding)\b", ohne)
    if treffer:
        brutto = zahl(treffer.group(1))
        netto = brutto / (1 + satz / 100)
        return (f"{preis(brutto)} ohne Mehrwertsteuer sind **{preis(round(netto, 2))}** "
                f"({gefragt(satz)} % MwSt.: {preis(round(brutto - netto, 2))}).")
    treffer = re.search(rf"\b(?:auf|von|fuer)\s+{ZAHL}\s*(?:€|eur|euro)?", ohne) or re.search(
        # 17.1.1: "100 Euro netto plus 7 % Mehrwertsteuer" -- vorher "kann ich nicht".
        rf"{ZAHL}\s*(?:€|eur|euro)?\s*(?:netto|plus|zzgl\.?|zuzueglich|\+)(?!\w)", ohne)
    if treffer:
        netto = zahl(treffer.group(1))
        steuer = netto * satz / 100
        return (f"Auf {geld(netto)} kommen **{geld(steuer)}** Mehrwertsteuer "
                f"({gefragt(satz)} %, brutto {geld(netto + steuer)}).")
    return ""


def _mit_mal(kern: str) -> str:
    """"1,5 mio" -> "1500000": vorher galt in "25 % von 1,5 Mio" nur die 1,5 (16.4.5)."""
    def ersetzen(t: re.Match[str]) -> str:
        try:
            wert = zahl(t.group(1)) * WAEHRUNG_MAL[t.group(2)]
        except (ValueError, KeyError):
            return t.group(0)
        return str(int(wert)) if wert == int(wert) else str(wert)

    return re.sub(r"(\d[\d.,]*)\s*(" + "|".join(sorted(WAEHRUNG_MAL, key=len, reverse=True))
                  + r")\b", ersetzen, kern)


def _prozent_kette(kern: str) -> str:
    """20.2.4: "200 + 10% - 10%" -- vorher "sind 220", der Rest fiel ohne Hinweis weg.

    Gerechnet wird der Reihe nach wie auf dem Taschenrechner: 200, 220, 198.
    """
    geld_ = _waehrung(kern)
    rest = RECHEN_VORN.sub("", kern).rstrip("= ").replace("€", " ")
    for wort, zeichen in (("plus", "+"), ("minus", "-"), ("prozent", "%")):
        rest = re.sub(rf"\b{wort}\b", zeichen, rest)
    rest = " ".join(re.sub(r"\b(?:euro|eur)\b", " ", rest).split())
    if "%" not in rest or not re.fullmatch(
            r"\d[\d.,]*(?:\s*[+-]\s*\d[\d.,]*\s*%?){2,12}", rest):
        return ""
    anfang = re.match(r"\d[\d.,]*", rest)
    assert anfang
    try:
        wert = zahl(anfang.group(0))
        schritte = [_wert(wert, geld_)]
        for vorzeichen, menge, anteil in re.findall(r"([+-])\s*(\d[\d.,]*)\s*(%?)",
                                                    rest[anfang.end():]):
            betrag = wert * zahl(menge) / 100 if anteil else zahl(menge)
            wert += betrag if vorzeichen == "+" else -betrag
            schritte.append(f"{'+' if vorzeichen == '+' else '−'} {gefragt(zahl(menge))}"
                            f"{' %' if anteil else ''}")
    except ValueError:
        return ""
    return f"{' '.join(schritte)} sind **{_wert(wert, geld_, True)}** (der Reihe nach gerechnet)."


def prozente(text: str) -> str:
    kern = _mit_mal(falten(text).replace("€", " € "))
    treffer = VIELFACH_VON.search(kern)
    if treffer:
        mal, g = VIELFACHE[treffer.group(1)], zahl(treffer.group(2))
        return f"Das {treffer.group(1).capitalize()} von {gefragt(g)} ist **{schoen(g * mal)}**."
    treffer = PROZENT_IN.search(kern)
    if treffer:
        teil, ganz = zahl(treffer.group(1)), zahl(treffer.group(2))
        if ganz:
            return f"{gefragt(teil)} von {gefragt(ganz)} sind **{schoen(teil / ganz * 100)} %**."
    treffer = PROZENT_AUF.search(kern)
    if treffer:
        a, b = zahl(treffer.group(1)), zahl(treffer.group(2))
        if a:
            aenderung = (b - a) / abs(a) * 100
            wort = "mehr" if aenderung >= 0 else "weniger"
            return (f"Von {gefragt(a)} auf {gefragt(b)} sind es **{schoen(abs(aenderung))} % "
                    f"{wort}**.")
    treffer = PROZENT_MEHR.search(kern)
    if treffer:
        p, art, g = zahl(treffer.group(1)), treffer.group(2), zahl(treffer.group(3))
        faktor = 1 + p / 100 if art == "mehr" else 1 - p / 100
        return f"{gefragt(p)} % {art} als {gefragt(g)} sind **{schoen(g * faktor)}**."
    if MWST.search(kern) and not BRUTTO_NETTO.search(kern):
        text_ = _mwst(kern)
        if text_:
            return text_
    treffer = RABATT_HINTEN.search(kern)
    if treffer:
        g, p, art = zahl(treffer.group(1)), zahl(treffer.group(2)), treffer.group(3)
        faktor = 1 + p / 100 if art == "aufschlag" else 1 - p / 100
        wort = "Aufschlag" if art == "aufschlag" else "Rabatt"
        # 17.1.1: "Preis 80 Euro, 25 % Rabatt" -- vorher ohne Euro ("sind 60").
        return (f"{gefragt(p)} % {wort} auf {preis(g)} sind **{_wert(g * faktor, ' €', True)}** "
                f"(Unterschied: {_wert(abs(g * faktor - g), ' €', True)}).")
    treffer = re.search(rf"(?<![\d/.,])(\d{{1,4}})\s*/\s*(\d{{1,4}})\s+(?:von|aus|of)\s+"
                        rf"{ZAHL}", kern)
    if treffer and int(treffer.group(2)) > 0:
        # 16.4.5: "3/4 von 200" und "1/3 von 90" gingen vorher an Wikipedia.
        z, n, g = int(treffer.group(1)), int(treffer.group(2)), zahl(treffer.group(3))
        if re.search(r"\s+of\s+", treffer.group(0)):
            return _englisch(f"{z}/{n} of {gefragt(g)} is **{schoen(g * z / n)}**.")
        return f"{z}/{n} von {gefragt(g)} sind **{schoen(g * z / n)}**."
    treffer = BRUCH_VON.search(kern)
    if treffer:
        oben = treffer.group(1) or "ein"
        z = int(oben) if oben.isdigit() else ZAEHLER[oben]
        n, g = BRUECHE[treffer.group(2)], zahl(treffer.group(3))
        if 0 < z <= 1000:
            return f"{z}/{n} von {gefragt(g)} sind **{schoen(g * z / n)}**."
    # "80 ist wie viel Prozent von 200?" -- die Zahl steht vor der Frage.
    treffer = PROZENT_ANTEIL.search(kern) or PROZENT_ANTEIL_VORN.search(kern)
    if treffer:
        teil, ganz = zahl(treffer.group(1)), zahl(treffer.group(2))
        if ganz:
            return f"{gefragt(teil)} von {gefragt(ganz)} sind **{schoen(teil / ganz * 100)} %**."
    treffer = PROZENT_ABSTAND.search(kern)
    if treffer:
        a, b = zahl(treffer.group(1)), zahl(treffer.group(2))
        if b:
            richtung = "größer" if a >= b else "kleiner"
            return (f"{gefragt(a)} ist **{schoen(abs(a - b) / abs(b) * 100)} %** {richtung} "
                    f"als {gefragt(b)}.")
    treffer = RABATT.search(kern)
    if treffer:
        p, art, g = zahl(treffer.group(1)), treffer.group(2), zahl(treffer.group(3))
        faktor = 1 + p / 100 if art == "aufschlag" else 1 - p / 100
        wort = "Aufschlag" if art == "aufschlag" else "Rabatt"
        # 17.1.1: "20 % Rabatt auf 50 €" -- vorher ohne Euro ("sind 40").
        geld = re.match(r"\s*(€|eur\b|euros?\b|\$|dollars?\b|usd\b)", kern[treffer.end():])
        e = "" if not geld else (
            " €" if geld.group(1) in ("€", "eur", "euro", "euros") else " $")
        return (f"{gefragt(p)} % {wort} auf {_wert(g, e)} sind **{_wert(g * faktor, e, True)}** "
                f"(Unterschied: {_wert(abs(g * faktor - g), e, True)}).")
    treffer = PROZENT_VON.search(kern)
    if treffer:
        p, g = zahl(treffer.group(1)), zahl(treffer.group(3))
        if treffer.group(2) == "of":
            # "What is 15% of 200?" landete vorher bei Wikipedia (16.4.5).
            # 17.1.1: mit Waehrung ("15% of 80 dollars" -- vorher "is 12").
            geld_en = re.match(r"\s*(€|eur\b|euros?\b|\$|dollars?\b|usd\b)",
                               kern[treffer.end():])
            # Wie "20% off 50 dollars" ("50 $ is **40 $**").
            e_en = "" if not geld_en else (
                " €" if geld_en.group(1) in ("€", "eur", "euro", "euros") else " $")
            return _englisch(f"{gefragt(p)} % of {_wert(g, e_en)} is "
                             f"**{_wert(g * p / 100, e_en, True)}**.")
        if kern[treffer.end():].lstrip().startswith(("%", "prozent")):
            # 18.2.2: "10 % von 10 % von 1000" -- vorher fiel "von 1000" weg ("sind 1 %").
            weiter = re.match(r"\s*(?:%|prozent)\s+von\s+(-?\d[\d.]*(?:,\d+)?)\b",
                              kern[treffer.end():])
            if weiter:
                basis = zahl(weiter.group(1))
                return (f"{gefragt(p)} % von {gefragt(g)} % von {gefragt(basis)} sind "
                        f"**{schoen(basis * g / 100 * p / 100)}**.")
            # 16.4.5: "10 % von 10 %" ist 1 % -- vorher stand dort "sind 1".
            return f"{gefragt(p)} % von {gefragt(g)} % sind **{schoen(g * p / 100)} %**."
        # 17.1.1: mit Waehrung -- "15 % von 80 €" ergab vorher "sind 12" ohne Euro.
        geld = re.match(r"\s*(€|eur\b|euros?\b|\$|dollars?\b|usd\b)", kern[treffer.end():])
        e = "" if not geld else (
            " €" if geld.group(1) in ("€", "eur", "euro", "euros") else " $")
        return f"{gefragt(p)} % von {_wert(g, e)} sind **{_wert(g * p / 100, e, True)}**."
    kette = _prozent_kette(kern)
    if kette:
        return kette
    treffer = PROZENT_PLUS.search(kern)
    if treffer:
        g, art, p = zahl(treffer.group(1)), treffer.group(2), zahl(treffer.group(3))
        plus = art in ("plus", "+", "zuzueglich")
        faktor = 1 + p / 100 if plus else 1 - p / 100
        # 19.0.1: das Wort aus der Frage -- "100 plus 0 %" hiess vorher "minus".
        e = _waehrung(treffer.group(0))  # 20.4.1: "59,90 € minus 20 %" ergab "59,9 ... 47,92"
        return (f"{_wert(g, e)} {'plus' if plus else 'minus'} {gefragt(p)} % sind "
                f"**{_wert(g * faktor, e, True)}** "
                f"(Unterschied: {_wert(abs(g * faktor - g), e, True)}).")
    treffer = BRUTTO_NETTO.search(kern) or NETTO_BRUTTO.search(kern)
    if treffer:
        nach, roh, von = (treffer.group(1), treffer.group(2), treffer.group(3)) if (
            treffer.re is NETTO_BRUTTO) else (treffer.group(3), treffer.group(1), treffer.group(2))
        betrag = zahl(roh)
        if von == nach:
            return ""
        # Bei so einer Summe ist oft das Gehalt gemeint.
        gehalt = ("" if MWST.search(kern) or betrag < 500 else
                  " Beim Gehalt gilt das nicht: Dort gehen Lohnsteuer und Sozialabgaben ab.")
        # 16.4.5: "bei 7 %" galt vorher nicht -- gerechnet wurde immer mit 19 %.
        satz = _steuersatz(kern[treffer.end():] + " " + kern[:treffer.start()])
        faktor = 1 + satz / 100
        if von == "brutto":
            netto = betrag / faktor
            return (f"{preis(betrag)} brutto sind **{_wert(netto, ' €', True)} netto** "
                    f"({gefragt(satz)} % MwSt.: {_wert(betrag - netto, ' €', True)}).{gehalt}")
        return (f"{preis(betrag)} netto sind **{_wert(betrag * faktor, ' €', True)} brutto** "
                f"({gefragt(satz)} % MwSt.: {_wert(betrag * satz / 100, ' €', True)}).{gehalt}")
    return ""


_EURO = r"(?:euros?|eur)\b"
_GELD_VORN = re.compile(
    r"^(?:(?:was|wie\s*viel|how\s+much|what)\s+(?:kosten|kostet|macht|machen|ergibt|ergeben|ist|"
    r"sind|zahle\s+ich\s+fuer|is|are|do|does)|teile|rechne|berechne)\s+(?:mir\s+|das\s+)?")
_GELD_MAL = re.compile(
    rf"{ZAHL}\s*(?:(?!mal\b|x\b|eur)[a-z]\w*\s+){{0,3}}(?:zu\s+je|zu|a|bei|je|mal|x|\*|times|at)\s*"
    rf"{ZAHL}\s*{_EURO}(?:\s*(?:/|pro|je|per|das|die|der|each)\s*\w*)?")
_GELD_DURCH = re.compile(
    rf"{ZAHL}\s*{_EURO}\s*(?:geteilt\s+)?(?:durch|auf|unter|/|:|divided\s+by)\s*{ZAHL}"
    r"(?:\s+([a-z]\w*))?(?:\s+(?:auf|teilen|aufteilen|verteilen|geteilt))?")


def geld_rechnen(text: str) -> str:
    """20.4.1: "3 mal 2,50 Euro", "3 Stück zu je 19,99 €", "84,50 Euro durch 3 Personen".

    Mit "Euro" darin kannte Standard keine einzige Rechnung, nur Prozente.
    """
    kern = " ".join(falten(_rechen_worte(str(text))).replace("€", " euro ").split())
    if not re.search(rf"\b{_EURO}", kern) or re.search(r"%|\bprozent\b", kern):
        return ""
    kern = re.sub(r"\s*\b(?:zusammen|insgesamt|bitte)\b", "", _GELD_VORN.sub("", kern)).strip("= ")
    try:
        if mal_ := _GELD_MAL.fullmatch(kern):
            menge, einzeln = zahl(mal_[1]), zahl(mal_[2])
            return f"{gefragt(menge)} × {preis(einzeln)} = **{_wert(menge * einzeln, ' €', True)}**"
        if (durch := _GELD_DURCH.fullmatch(kern)) and zahl(durch[2]):
            summe, teile = zahl(durch[1]), zahl(durch[2])
            return (f"{preis(summe)} : {gefragt(teile)} = "
                    f"**{_wert(summe / teile, ' €', True)}**")
    except ValueError:
        return ""
    # "12,50 € + 3,20 €", "45 Euro mal 1,5". Euro mal Euro ergibt keine Euro.
    if len(re.findall(rf"\b{_EURO}", kern)) > 1 and re.search(r"\*|/|\bmal\b|\bdurch\b", kern):
        return ""
    ergebnis = re.fullmatch(r"\*\*(-?\d[\d.]*(?:,\d+)?)\*\*",
                            rechnen(re.sub(rf"\b{_EURO}", " ", kern)))
    return f"**{_wert(zahl(ergebnis[1]), ' €', True)}**" if ergebnis else ""


# -- Einheiten ----------------------------------------------------------------------------------

_EINHEITEN_JE_ART: dict[str, list[tuple[str, float]]] = {
    "laenge": [("mm", .001), ("millimeter", .001), ("cm", .01), ("zentimeter", .01),
               ("m", 1), ("meter", 1), ("km", 1000), ("kilometer", 1000), ("zoll", .0254),
               ("inch", .0254), ("fuss", .3048), ("feet", .3048), ("ft", .3048),
               ("meile", 1609.344), ("meilen", 1609.344), ("mile", 1609.344),
               ("miles", 1609.344), ("seemeile", 1852), ("seemeilen", 1852),
               ("lichtjahr", 9.4607304725808e15), ("lichtjahre", 9.4607304725808e15),
               ("lichtjahren", 9.4607304725808e15)],
    "gewicht": [("mg", .001), ("g", 1), ("gramm", 1), ("kg", 1000), ("kilo", 1000),
                ("kilogramm", 1000), ("t", 1e6), ("tonne", 1e6), ("tonnen", 1e6),
                ("pfund", 500), ("lb", 453.59237), ("lbs", 453.59237), ("unze", 28.349523),
                ("unzen", 28.349523), ("oz", 28.349523)],
    "volumen": [("ml", .001), ("milliliter", .001), ("cl", .01), ("l", 1), ("liter", 1),
                ("gallone", 3.785411784), ("gallonen", 3.785411784), ("gallon", 3.785411784),
                ("m3", 1000), ("kubikmeter", 1000),
                # 17.1.1: Kueche -- vorher "kann ich nicht" (Tasse wie im Worker: US-Cup).
                ("tasse", .2365882365), ("tassen", .2365882365), ("cup", .2365882365),
                ("cups", .2365882365), ("essloeffel", .015), ("el", .015),
                # US-Loeffel zur US-Tasse: 16 tablespoons sind 1 cup (vorher 15,77).
                ("tablespoon", .01478676478125), ("tablespoons", .01478676478125),
                ("tbsp", .01478676478125), ("teeloeffel", .005), ("tl", .005),
                ("teaspoon", .00492892159375), ("teaspoons", .00492892159375),
                ("tsp", .00492892159375)],
    "flaeche": [("m2", 1), ("quadratmeter", 1), ("qm", 1), ("km2", 1e6),
                ("quadratkilometer", 1e6), ("ha", 1e4), ("hektar", 1e4), ("ar", 100),
                ("acre", 4046.8564224), ("acres", 4046.8564224),
                # 17.1.1: englisch ("square meters" wird in einheiten() zu "m2").
                ("hectares", 1e4), ("hectare", 1e4)],
    "tempo": [("km/h", 1), ("kmh", 1), ("m/s", 3.6), ("mph", 1.609344), ("knoten", 1.852)],
    "zeit": [("sekunde", 1), ("sekunden", 1), ("s", 1), ("minute", 60), ("minuten", 60),
             ("min", 60), ("stunde", 3600), ("stunden", 3600), ("h", 3600), ("tag", 86400),
             ("tage", 86400), ("woche", 604800), ("wochen", 604800), ("jahr", 31557600),
             ("jahre", 31557600)],
    "leistung": [("w", 1), ("watt", 1), ("kw", 1000), ("kilowatt", 1000), ("ps", 735.49875),
                 ("hp", 745.699872)],
    "daten": [("byte", 1), ("bytes", 1), ("kb", 1e3), ("mb", 1e6), ("gb", 1e9), ("tb", 1e12),
              # 17.1.1: "How many bytes in a kilobyte?" -- vorher "Sorry".
              ("kilobyte", 1e3), ("kilobytes", 1e3), ("megabyte", 1e6), ("megabytes", 1e6),
              ("gigabyte", 1e9), ("gigabytes", 1e9), ("terabyte", 1e12), ("terabytes", 1e12),
              ("kib", 1024), ("mib", 1024**2), ("gib", 1024**3), ("tib", 1024**4),
              ("bit", .125), ("bits", .125), ("kbit", 125), ("mbit", 125e3), ("gbit", 125e6)],
    # 17.1.1: Energie und Druck. Vorher galt "Wattstunden" als Watt -- "1000 Wattstunden in
    # Watt" ergab "1.000 Watt", obwohl Energie und Leistung nicht dasselbe sind.
    "energie": [("j", 1), ("joule", 1), ("kj", 1e3), ("kilojoule", 1e3), ("wh", 3600),
                ("wattstunde", 3600), ("wattstunden", 3600), ("kwh", 3.6e6),
                ("kilowattstunde", 3.6e6), ("kilowattstunden", 3.6e6), ("kcal", 4184),
                ("kilokalorie", 4184), ("kilokalorien", 4184), ("cal", 4.184),
                ("kalorie", 4.184), ("kalorien", 4.184)],
    "druck": [("pa", 1), ("pascal", 1), ("hpa", 100), ("hektopascal", 100), ("bar", 1e5),
              ("mbar", 100), ("millibar", 100), ("psi", 6894.757293168), ("atm", 101325)],
}
EINHEITEN: dict[str, tuple[str, float]] = {
    name: (art, faktor) for art, liste in _EINHEITEN_JE_ART.items() for name, faktor in liste}
TEMPERATUR = {"c": "c", "grad": "c", "celsius": "c", "°c": "c", "f": "f", "fahrenheit": "f",
              "°f": "f", "k": "k", "kelvin": "k"}
UMRECHNEN = re.compile(rf"{ZAHL}\s*{EINHEIT}\s+(?:in|nach|zu|to|into|=)\s+{EINHEIT}")
#: 16.3.0: englische Namen der Einheiten.
for _name, _gleich in (("gram", "g"), ("grams", "g"), ("kilogram", "kg"), ("kilograms", "kg"),
                       ("pound", "lb"), ("pounds", "lb"), ("ounce", "oz"), ("ounces", "oz"),
                       ("meter", "m"), ("meters", "m"), ("metre", "m"), ("metres", "m"),
                       ("kilometers", "km"), ("kilometres", "km"), ("centimeters", "cm"),
                       ("inches", "inch"), ("foot", "ft"), ("yard", "yd"), ("yards", "yd"),
                       ("liters", "l"), ("litres", "l"), ("gallons", "gallon"),
                       ("hour", "h"), ("hours", "h"), ("minutes", "min"), ("seconds", "s"),
                       ("days", "tag"), ("day", "tag"), ("weeks", "woche"),
                       # 17.1.1: "How many hours in a week?" -- vorher "Sorry".
                       ("week", "woche"),
                       # "6 Fuß in Metern": die Einheit im Dativ (16.4.5).
                       ("metern", "m"), ("kilometern", "km"), ("zentimetern", "cm"),
                       ("millimetern", "mm"), ("litern", "l"), ("millilitern", "ml"),
                       ("tagen", "tag"), ("jahren", "jahr")):
    if _gleich == "yd":
        EINHEITEN.setdefault("yd", ("laenge", .9144))
    EINHEITEN.setdefault(_name, EINHEITEN[_gleich])


def anzeige(name: str) -> str:
    """Einheit so geschrieben, wie man sie liest: GB, Meilen, km/h."""
    if EINHEITEN.get(name, ("",))[0] == "daten":
        # 17.1.1: vorher "8 BIT sind 1 BYTE".
        bits = {"bit": "Bit", "bits": "Bit", "byte": "Byte", "bytes": "Byte", "kbit": "kbit",
                "mbit": "Mbit", "gbit": "Gbit", "kilobyte": "KB", "kilobytes": "KB",
                "megabyte": "MB", "megabytes": "MB", "gigabyte": "GB", "gigabytes": "GB",
                "terabyte": "TB", "terabytes": "TB"}
        return bits.get(name) or name.upper().replace("IB", "iB")
    deutsch = {"metern": "Meter", "kilometern": "Kilometer", "zentimetern": "Zentimeter",
               "millimetern": "Millimeter", "litern": "Liter", "millilitern": "Milliliter",
               "tagen": "Tage", "jahren": "Jahre", "tag": "Tag", "ps": "PS", "kw": "kW",
               "w": "W", "fuss": "Fuß", "ar": "Ar", "kwh": "kWh", "wh": "Wh", "kj": "kJ",
               "j": "J", "hpa": "hPa", "mbar": "mbar", "kcal": "kcal", "pa": "Pa",
               "essloeffel": "Esslöffel", "teeloeffel": "Teelöffel", "el": "EL", "tl": "TL",
               "kbit": "kbit", "mbit": "Mbit", "gbit": "Gbit"}
    if name in deutsch:
        return deutsch[name]
    if name.isalpha() and len(name) > 3:
        return name.capitalize()
    return name


#: 16.3.0: andersherum gefragt -- "Wie viele Minuten haben 3 Stunden?", "how many km is ...".
UMRECHNEN_FRAGE = re.compile(rf"\b(?:wie\s*viele?|how\s+many)\s+{EINHEIT}\s+"
                             r"(?:sind|ist|hat|haben|ergeben|machen|is|are|in)\s+"
                             rf"(?:{ZAHL}|(einen|eine|ein|one|an|a)\b)\s*{EINHEIT}")


def _englisch(text: str) -> str:
    """Deutsche Zahlen und "sind" einer Antwort auf Englisch: "16,0934" -> "16.0934"."""
    text = re.sub(r"\d[\d.,]*\d|\d", lambda z: z.group(0).replace(".", "\x00").replace(
        ",", ".").replace("\x00", ","), text)
    # "Miles" -> "miles": Einheiten schreibt man im Englischen klein.
    text = re.sub(r"\b[A-Z][a-z]+\b", lambda w: w.group(0).lower()
                  if w.group(0).lower() in EINHEITEN else w.group(0), text)
    return text.replace(" sind ", " is ").replace(" ist ", " is ")


_DAUER_TEIL = {"h": 3600, "min": 60, "s": 1}
_DAUER_ZIEL = {"stunden": ("Stunden", 3600), "stunde": ("Stunden", 3600), "h": ("Stunden", 3600),
               "minuten": ("Minuten", 60), "minute": ("Minuten", 60), "min": ("Minuten", 60),
               "sekunden": ("Sekunden", 1), "sekunde": ("Sekunden", 1), "s": ("Sekunden", 1),
               "hours": ("hours", 3600), "minutes": ("minutes", 60), "seconds": ("seconds", 1)}
#: 17.0.0: Jede Zahl beginnt am Anfang ihrer Ziffernfolge (wie ZAHL) -- sonst n hoch 2.
_ANFANG = r"(?<!\d)(?<!\d[.,])"
_DAUER = re.compile(
    rf"(?:{_ANFANG}(\d+(?:[.,]\d+)?)\s*(?:stunden?|std|h|hours?)\s+(?:und\s+|and\s+)?)?"
    rf"(?:{_ANFANG}(\d+(?:[.,]\d+)?)\s*(?:minuten?|min|minutes?)\s*(?:und\s+|and\s+)?)?"
    rf"(?:{_ANFANG}(\d+(?:[.,]\d+)?)\s*(?:sekunden?|sek|s|seconds?))?"
    r"\s+(?:in|nach|zu|to|into)\s+(stunden?|h|minuten?|min|sekunden?|s|hours|minutes|seconds)\b")


def _dauer_umrechnen(gefaltet: str) -> str:
    """16.4.5: "3 Stunden 20 Minuten in Minuten" -- vorher "20 Minuten sind 20 Minuten"."""
    # 17.1.1: auch als Frage -- "Wie viele Minuten sind 1 Stunde 20 Minuten?" rechnete vorher
    # nur die Stunde.
    frage = re.match(r"(?:wie\s*viele?|how\s+many)\s+(stunden|minuten|sekunden|hours|minutes|"
                     r"seconds)\s+(?:sind|ist|haben|hat|ergeben|machen|are|is|in|make)\s+(.+)$",
                     gefaltet)
    if frage:
        gefaltet = f"{frage.group(2)} in {frage.group(1)}"
    treffer = _DAUER.search(gefaltet)
    if not treffer or sum(1 for g in treffer.groups()[:3] if g) < 2:
        return ""
    teile = [(treffer.group(1), "h"), (treffer.group(2), "min"), (treffer.group(3), "s")]
    sekunden = sum(zahl(wert) * _DAUER_TEIL[art] for wert, art in teile if wert)
    englisch = treffer.group(4) in ("hours", "minutes", "seconds")
    namen = ({"h": "h", "min": "min", "s": "s"} if englisch
             else {"h": "Std.", "min": "Min.", "s": "Sek."})
    vorn = " ".join(f"{gefragt(zahl(wert))} {namen[art]}" for wert, art in teile if wert)
    name, faktor = _DAUER_ZIEL[treffer.group(4)]
    verb = "is" if englisch else "sind"
    return f"{vorn} {verb} **{schoen(sekunden / faktor)} {name}**."


def einheiten(text: str) -> str:
    if _EN_EINHEIT.search(text):
        text = englische_zahlen(text)
    # 16.4.5: "Wie viel sind 72 Grad Fahrenheit?" -- ohne Ziel die andere Temperaturskala.
    ohne_ziel = re.fullmatch(r"(?:wie\s*viel\s+(?:sind|ist)\s+|was\s+(?:sind|ist)\s+)?"
                             r"(-?\d+(?:[.,]\d+)?)\s*(?:grad\s+|°\s*)?(fahrenheit|celsius|f|c)",
                             falten(text))
    if ohne_ziel and (ohne_ziel.group(2) in ("fahrenheit", "celsius")
                      or "grad" in falten(text)):
        nach_ = "celsius" if ohne_ziel.group(2).startswith("f") else "fahrenheit"
        text = f"{ohne_ziel.group(1)} {ohne_ziel.group(2)} in {nach_}"
    gefaltet = re.sub(r"\b(?:grad|degrees?)\s+(celsius|fahrenheit)\b", r"\1", falten(text))
    # 16.4.5: "3 Fuß 6 Zoll in cm" rechnete vorher nur die 6 Zoll; "ein Zoll in cm" ging nicht.
    # 17.1.1: auch "5 feet 10 inches" -- vorher "10 inches is 25.4 cm".
    gefaltet = re.sub(r"(\d+(?:[.,]\d+)?)\s*(?:fuss|feet|foot|ft|')\s*(?:und\s+|and\s+)?"
                      r"(\d+(?:[.,]\d+)?)\s*(zoll|inches|inch|\")",
                      lambda t: f"{schoen(zahl(t.group(1)) * 12 + zahl(t.group(2)))} "
                                f"{'zoll' if t.group(3) == 'zoll' else 'inches'}",
                      gefaltet)
    gefaltet = re.sub(r"\bein(?:e|en|em)?\s+(?=[a-z°/]+\s+(?:in|nach|zu|to)\s)", "1 ", gefaltet)
    # 17.1.1: "1 acre in square meters" -- vorher "Sorry".
    gefaltet = re.sub(r"\bsquare\s+(?:meters?|metres?)\b", "m2", gefaltet)
    gefaltet = re.sub(r"\bsquare\s+(?:kilometers?|kilometres?)\b", "km2", gefaltet)
    # 20.2.4: "1/2 Liter in ml" rechnete mit 2 Litern, "1 1/2 Liter" ebenso.
    gefaltet = re.sub(r"(?<![\d.,/])(?:(\d{1,4})\s+)?(\d{1,4})\s*/\s*(\d{1,4})(?=\s*[a-z°])",
                      lambda b: b.group(0) if int(b.group(3)) == 0 else
                      f"{int(b.group(1) or 0) + int(b.group(2)) / int(b.group(3)):.9g}"
                      .replace(".", ","), gefaltet)
    dauer = _dauer_umrechnen(gefaltet)
    if dauer:
        return dauer
    treffer = UMRECHNEN.search(gefaltet)
    # "5 km sind wie viele Meilen?" (16.4.5)
    vorn = re.search(rf"{ZAHL}\s*{EINHEIT}\s+(?:sind|ist|ergeben|machen)\s+wie\s*viele?\s+"
                     rf"{EINHEIT}", gefaltet)
    if vorn and not treffer:
        treffer = vorn
    if treffer:
        wert, von, nach = zahl(treffer.group(1)), treffer.group(2), treffer.group(3)
    else:
        treffer = UMRECHNEN_FRAGE.search(gefaltet)
        if not treffer:
            return ""
        nach, von = treffer.group(1), treffer.group(4)
        wert = zahl(treffer.group(2)) if treffer.group(2) else 1.0
    if von in TEMPERATUR and nach in TEMPERATUR:
        celsius = {"c": wert, "f": (wert - 32) * 5 / 9, "k": wert - 273.15}[TEMPERATUR[von]]
        ziel = {"c": celsius, "f": celsius * 9 / 5 + 32, "k": celsius + 273.15}[TEMPERATUR[nach]]
        zeichen = {"c": "°C", "f": "°F", "k": "K"}
        if celsius < -273.15 - 1e-9:
            # 18.2.2: "-300 °C in Kelvin" ergab vorher "-26,85 K" -- kaelter als 0 K geht nicht.
            return (f"{gefragt(wert)} {zeichen[TEMPERATUR[von]]} gibt es nicht: Das liegt unter "
                    "dem absoluten Nullpunkt (-273,15 °C = 0 K = -459,67 °F).")
        return (f"{gefragt(wert)} {zeichen[TEMPERATUR[von]]} {'ist' if wert == 1 else 'sind'} "
                f"**{schoen(ziel)} {zeichen[TEMPERATUR[nach]]}**.")
    if von in EINHEITEN and nach in EINHEITEN and EINHEITEN[von][0] != EINHEITEN[nach][0]:
        if gefaltet[treffer.end():].strip(" ?!."):
            return ""  # 20.2.5: "Wie viele Kalorien hat ein Kilo Körperfett?"
        # 17.1.1: Verschiedene Groessen ("Wattstunden in Watt") -- vorher kam eine falsche Zahl.
        arten = {"laenge": "eine Länge", "gewicht": "ein Gewicht", "volumen": "ein Volumen",
                 "flaeche": "eine Fläche", "tempo": "eine Geschwindigkeit", "zeit": "eine Zeit",
                 "leistung": "eine Leistung", "daten": "eine Datenmenge",
                 "energie": "eine Energie", "druck": "ein Druck"}
        return (f"Das geht nicht: {anzeige(von)} ist {arten[EINHEITEN[von][0]]}, {anzeige(nach)} "
                f"ist {arten[EINHEITEN[nach][0]]}.")
    if von not in EINHEITEN or nach not in EINHEITEN:
        return ""
    ergebnis = wert * EINHEITEN[von][1] / EINHEITEN[nach][1]
    # "1 Meile sind" war falsch -- eins ist Einzahl (16.4.5).
    verb = "ist" if wert == 1 else "sind"
    # 17.1.1: Bei riesigen Zahlen sind Nachkommastellen nur Rauschen ("…580,8008 km").
    stellen = 0 if abs(ergebnis) >= 1e9 else 4
    # 20.2.4: der Wert so, wie er eingegeben wurde ("1,2345 km", vorher "1,23 km").
    return (f"{schoen(wert, 6)} {anzeige(von)} {verb} **{schoen(ergebnis, stellen)} "
            f"{anzeige(nach)}**.")


# -- Datum und Uhrzeit --------------------------------------------------------------------------

WOCHENTAGE = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
MONATE = ("januar", "februar", "maerz", "april", "mai", "juni", "juli", "august",
          "september", "oktober", "november", "dezember")


def ostern(jahr: int) -> date:
    """Ostersonntag nach Gauss/Anonymous Gregorian."""
    a, b, c = jahr % 19, jahr // 100, jahr % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    monat = (h + l_ - 7 * m + 114) // 31
    tag = (h + l_ - 7 * m + 114) % 31 + 1
    return date(jahr, monat, tag)


def datum_aus(text: str, heute: date) -> date | None:
    """'24.12.', '24.12.2026', '3. Oktober', '3 oktober 2027'."""
    # 16.4.5: auch ISO-Daten ("2026-12-24"), wie im Worker -- vorher gab es dazu keine Antwort.
    iso = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", text)
    if iso:
        try:
            return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            return None
    # Am Satzende fehlt der letzte Punkt oft ("bis zum 24.12?").
    # 17.1.0: nie mitten in einer Zahlenkette ("1.1.1", "Version 1.24.12") und kein Jahr mit
    # mehr als vier Ziffern -- vorher galt "1.1.1" als 1. Januar dieses Jahres.
    treffer = re.search(r"(?<![\d.])\b(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4})?(?!\d)|(?=\s*$))",
                        text)
    if treffer:
        tag, monat, jahr_text = int(treffer.group(1)), int(treffer.group(2)), treffer.group(3)
    else:
        treffer = re.search(r"\b(\d{1,2})\.?\s+(" + "|".join(MONATE) + r")\s*(\d{4})?", text)
        if not treffer:
            return None
        tag, monat = int(treffer.group(1)), MONATE.index(treffer.group(2)) + 1
        jahr_text = treffer.group(3)
    if jahr_text:
        jahr = int(jahr_text)
        if jahr < 100 and len(jahr_text) <= 2:  # 17.1.0: "0000" ist nicht 2000
            # 16.1.6: "05.05.90" ist 1990, nicht 2090 -- mehr als 20 Jahre voraus gilt als 19xx.
            jahr += 2000 if 2000 + jahr <= heute.year + 20 else 1900
        jahre: tuple[int, ...] = (jahr,)
    else:
        # Ohne Jahr: dieses -- den 29. Februar gibt es aber nur im naechsten Schaltjahr.
        jahre = tuple(range(heute.year, heute.year + 9))
    for jahr in jahre:
        try:
            return date(jahr, monat, tag)
        except ValueError:
            continue
    return None


def ungueltiges_datum(text: str) -> str:
    """16.6.7: Ein Datum, das es nicht gibt ("29.02.2027", "31.04.2026") -- der Satz dazu."""
    treffer = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b", text)
    if not treffer:
        return ""
    tag, monat, jahr = (int(x) for x in treffer.groups())
    try:
        date(jahr, monat, tag)
    except ValueError:
        anzeige = f"{tag:02d}.{monat:02d}.{jahr:04d}"
        if monat == 2 and tag == 29 and 1 <= jahr <= 9999:
            return f"Den {anzeige} gibt es nicht – {jahr} ist kein Schaltjahr."
        return f"Den {anzeige} gibt es nicht."
    return ""


def im_jahr(tag: date, jahr: int) -> date:
    """Derselbe Tag in einem anderen Jahr. Den 29. Februar gibt es nicht jedes Jahr: dann

    gilt der 1. Maerz (so rechnet auch das Gesetz beim Geburtstag).
    """
    try:
        return tag.replace(year=jahr)
    except ValueError:
        return date(jahr, 3, 1)


def in_tagen(tage: int) -> str:
    """"morgen" oder "in 3 Tagen" -- vorher stand dort auch "in 1 Tagen" (16.4.5)."""
    return "morgen" if tage == 1 else f"in {schoen(tage)} Tagen"


def arbeitstage(von: date, bis: date) -> int:
    """Montag bis Freitag ohne bundesweite Feiertage, *von* und *bis* mitgezaehlt."""
    if bis < von:
        return 0
    frei = {t for jahr_ in range(von.year, bis.year + 1) for t, _ in feiertage(jahr_)}
    return sum(1 for i in range((bis - von).days + 1)
               if (von + timedelta(days=i)).weekday() < 5 and von + timedelta(days=i) not in frei)


def in_einheit(text: str, kern: str, tage: int, heute: date | None = None) -> str:
    """"Wie viele Wochen bis ...?" bekam vorher nur Tage (16.4.5)."""
    if heute is not None and 1 <= tage <= 3660 and re.search(r"\b(?:werk|arbeits)tage?\b", kern):
        # 16.4.5: "Wie viele Werktage bis Weihnachten?" nannte vorher alle Kalendertage.
        anzahl = arbeitstage(heute + timedelta(days=1), heute + timedelta(days=tage - 1))
        wort = "Arbeitstag" if anzahl == 1 else "Arbeitstage"
        return (text + f" Dazwischen liegen **{anzahl} {wort}** (Montag bis Freitag, ohne "
                "bundesweite Feiertage).")
    if tage >= 7 and re.search(r"\bwochen\b", kern):
        wochen, rest = divmod(tage, 7)
        mehr = f" und {rest} {'Tag' if rest == 1 else 'Tage'}" if rest else ""
        return text + f" Das sind **{wochen} {'Woche' if wochen == 1 else 'Wochen'}{mehr}**."
    if heute is not None and tage >= 28 and re.search(r"\bmonate?n?\b", kern):
        # 17.1.1: "Wie viele Monate bis Weihnachten?" nannte vorher nur Tage.
        ziel = heute + timedelta(days=tage)
        monate = 0
        while (naechster := _monate_spaeter(heute, monate + 1)) is not None and naechster <= ziel:
            monate += 1
        rest = (ziel - (_monate_spaeter(heute, monate) or heute)).days
        mehr = f" und {rest} {'Tag' if rest == 1 else 'Tage'}" if rest else ""
        return text + f" Das sind **{monate} {'Monat' if monate == 1 else 'Monate'}{mehr}**."
    if tage >= 1 and re.search(r"\bstunden\b", kern):
        return text + f" Das sind etwa **{schoen(tage * 24)} Stunden**."
    return text


def tage_text(tage: int, was: str, wann: str = "") -> str:
    wann = f" ({wann})" if wann else ""
    if tage == 0:
        # 18.2.2: vorher "zum 02.12.2026 ist heute." -- klein und mit "zum" am Satzanfang.
        if was.startswith("zum "):
            was = "Der " + was[4:]
        return f"{was}{wann} ist **heute**."
    if tage == 1:
        return f"Bis {was}{wann} ist es noch **1 Tag**."
    # 16.4.5: mit Tausenderpunkt -- vorher "1139 Tage".
    return f"Bis {was}{wann} sind es noch **{schoen(tage)} Tage**."


_DATUM_TEIL = (r"(\d{1,2}\.\s*\d{1,2}(?:\.(?:\d{2,4})?)?|\d{1,2}\.?\s+(?:" + "|".join(MONATE)
               + r")(?:\s+\d{4})?|\d{4}-\d{1,2}-\d{1,2})")


def zeitspanne(text: str, heute: date) -> str:
    """16.4.5: "Wie viele Tage liegen zwischen dem 1.1. und dem 31.12.?", "vom 1.3. bis 1.4.",
    "Wie lange ist der 1.1.2000 her?" -- vorher keine oder eine falsche Antwort."""
    kern = falten(text)
    treffer = re.search(r"\b(?:zwischen\s+(?:dem\s+)?" + _DATUM_TEIL + r"\s+und\s+(?:dem\s+)?"
                        + _DATUM_TEIL + r"|vom\s+" + _DATUM_TEIL + r"\s+bis\s+(?:zum\s+)?"
                        + _DATUM_TEIL + r")", kern)
    if treffer and re.search(r"\bwie\s*(?:viele|lange)\b", kern):
        a_text, b_text = [g for g in treffer.groups() if g][:2]
        a, b = datum_aus(a_text, heute), datum_aus(b_text, heute)
        if a and b:
            if re.search(r"\d{4}", b_text) and not re.search(r"\d{4}", a_text):
                a = im_jahr(a, b.year)  # "vom 1.5. bis 31.5.2027"
            if b < a and not re.search(r"\d{4}", b_text):
                b = im_jahr(b, a.year + 1)
            tage = abs((b - a).days)
            if re.search(r"\b(?:arbeits|werk)tage?n?\b", kern):
                # 17.1.1: "Wie viele Arbeitstage zwischen ...?" bekam vorher die Kalendertage.
                anzahl = arbeitstage(min(a, b), max(a, b))
                return (f"Vom {min(a, b):%d.%m.%Y} bis zum {max(a, b):%d.%m.%Y} sind es **"
                        f"{schoen(anzahl)} {'Arbeitstag' if anzahl == 1 else 'Arbeitstage'}** "
                        "(Montag bis Freitag, beide Tage mitgezählt, ohne bundesweite Feiertage).")
            return (f"Vom {min(a, b):%d.%m.%Y} bis zum {max(a, b):%d.%m.%Y} sind es "
                    f"**{schoen(tage)} {'Tag' if tage == 1 else 'Tage'}**.")
    her = re.search(r"\bwie\s*(?:lange|viele\s+tage)\s+ist\s+(?:der\s+|das\s+)?" + _DATUM_TEIL
                    + r"\s+her\b", kern)
    if her:
        damals = datum_aus(her.group(1), heute)
        if damals and damals <= heute:
            tage = (heute - damals).days
            jahre = heute.year - damals.year - ((heute.month, heute.day)
                                                 < (damals.month, damals.day))
            zusatz = f" – gut {jahre} {'Jahr' if jahre == 1 else 'Jahre'}" if jahre >= 1 else ""
            return (f"Der {damals:%d.%m.%Y} ist **{schoen(tage)} "
                    f"{'Tag' if tage == 1 else 'Tage'}** her{zusatz}.")
    return ""


_WOCHENTAG_FRAGE = re.compile(
    r"^ist\s+(heute|morgen|uebermorgen|gestern)\s+(?:ein\s+|eine\s+|der\s+)?(wochenende|"
    r"werktag|wochentag|arbeitstag|montag|dienstag|mittwoch|donnerstag|freitag|samstag|"
    r"sonntag)$")


def _datum_extra(kern: str, jetzt: datetime) -> str:
    """17.1.1: Fragen, die vorher "kann ich nicht" bekamen.

    "Wie viele Wochen hat das Jahr 2026?", "Wie viele Stunden bis Mitternacht?", "Wann ist
    der nächste Freitag der 13.?", "Wie viele Tage hat dieses Jahr noch?", "Ist heute
    Wochenende?", "Ist morgen Montag?".
    """
    heute = jetzt.date()
    # "Wann ist der 1. Mai?" -- vorher "kann ich nicht".
    wann_ = re.fullmatch(r"wann\s+ist\s+(?:der\s+)?(\d{1,2})\.?\s*(" + "|".join(MONATE)
                         + r")(?:\s+(\d{4}))?", kern)
    wann_zahl = None if wann_ else re.fullmatch(
        r"wann\s+ist\s+(?:der\s+)?(\d{1,2})\.(\d{1,2})(?:\.(\d{4})?)?", kern)
    if wann_ or wann_zahl:
        if wann_:
            tag_nr, nummer = int(wann_.group(1)), MONATE.index(wann_.group(2)) + 1
            jahr_roh = wann_.group(3)
        else:
            assert wann_zahl is not None
            tag_nr, nummer, jahr_roh = (int(wann_zahl.group(1)), int(wann_zahl.group(2)),
                                        wann_zahl.group(3))
        jahr = int(jahr_roh or heute.year)
        if not 1 <= nummer <= 12 or not 1 <= tag_nr <= 31:
            return ""
        if not 1 <= jahr <= 9999:
            return ""
        if not jahr_roh:
            # Ohne Jahr: der naechste solche Tag -- der 29. Februar erst im naechsten Schaltjahr.
            for jahr_k in range(jahr, min(jahr + 8, 9999) + 1):
                if (tag_nr <= calendar.monthrange(jahr_k, nummer)[1]
                        and date(jahr_k, nummer, tag_nr) >= heute):
                    jahr = jahr_k
                    break
        if tag_nr > calendar.monthrange(jahr, nummer)[1]:
            monat_name = "März" if nummer == 3 else MONATE[nummer - 1].capitalize()
            if nummer == 2 and tag_nr == 29:
                return f"{jahr} ist kein Schaltjahr – einen 29. Februar gibt es da nicht."
            return f"Einen {tag_nr}. {monat_name} gibt es nicht."
        tag = date(jahr, nummer, tag_nr)
        name = next((n for d, n in feiertage(tag.year) if d == tag), "") if (
            tag.year >= 1990) else ""
        zusatz = f" ({name}, bundesweiter Feiertag)" if name else ""
        abstand = (tag - heute).days
        wann_text = ("heute" if abstand == 0 else in_tagen(abstand) if abstand > 0
                     else f"vor {-abstand:,} Tagen".replace(",", "."))
        return (f"Der {tag:%d.%m.%Y}{zusatz} ist ein **{WOCHENTAGE[tag.weekday()]}** – "
                f"{wann_text}.")
    wochen = re.search(r"\bwie\s*viele\s+(?:kalender)?wochen\s+hat\s+(?:das\s+jahr\s+)?(\d{4}|"
                       r"dieses\s+jahr|das\s+jahr)\b", kern)
    if wochen:
        jahr = int(wochen.group(1)) if wochen.group(1).isdigit() else heute.year
        if 1 <= jahr <= 9999:
            anzahl = date(jahr, 12, 28).isocalendar()[1]
            return f"Das Jahr {jahr} hat **{anzahl} Kalenderwochen** (nach ISO 8601)."
    if re.search(r"\bwie\s*(?:viele\s+(?:stunden|minuten)|lange)\s+(?:ist\s+es\s+)?(?:noch\s+)?"
                 r"bis\s+mitternacht\b", kern):
        minuten = 24 * 60 - (jetzt.hour * 60 + jetzt.minute)
        std, rest = divmod(minuten, 60)
        teile = ([f"{std} {'Stunde' if std == 1 else 'Stunden'}"] if std else []) + (
            [f"{rest} {'Minute' if rest == 1 else 'Minuten'}"] if rest else [])
        return f"Bis Mitternacht sind es noch **{' und '.join(teile) or '0 Minuten'}**."
    if re.search(r"\bfreitag\s+(?:der|den)\s+13\b", kern):
        tag = heute
        for _ in range(40):
            kandidat = tag.replace(day=13) if tag.day <= 13 else _monate_spaeter(
                tag.replace(day=13), 1)
            if kandidat is None:
                break
            if kandidat.weekday() == 4:
                text = "ist heute" if kandidat == heute else f"ist am **{kandidat:%d.%m.%Y}**"
                return f"Der nächste Freitag, der 13., {text}."
            tag = _monate_spaeter(kandidat, 1) or kandidat
    rest_jahr = re.search(r"\bwie\s*viele\s+tage\s+(hat|bleiben|sind\s+(?:es\s+)?noch\s+in)\s+"
                          r"(?:dieses|das|diesem)\s+jahr\b(?!\s+\d)(\s+noch)?|"
                          r"\bbis\s+(?:zum\s+)?jahresende\b", kern)
    if rest_jahr and rest_jahr.group(1) == "hat" and not rest_jahr.group(2):
        # "Wie viele Tage hat das Jahr?" fragt nach der Laenge, nicht nach dem Rest. Mit einer
        # Jahreszahl ("das Jahr 2028") antwortet weiter unten jahr_frage.
        laenge = 366 if calendar.isleap(heute.year) else 365
        return f"Das Jahr {heute.year} hat **{laenge} Tage**."
    if rest_jahr:
        bis = (date(heute.year, 12, 31) - heute).days
        return (f"Bis zum Jahresende (31.12.{heute.year}) sind es noch **{bis} "
                f"{'Tag' if bis == 1 else 'Tage'}**.")
    frage = _WOCHENTAG_FRAGE.fullmatch(kern)
    if frage:
        versatz = {"heute": 0, "morgen": 1, "uebermorgen": 2, "gestern": -1}[frage.group(1)]
        tag = heute + timedelta(days=versatz)
        name = WOCHENTAGE[tag.weekday()]
        gesucht = frage.group(2)
        if gesucht == "wochenende":
            ja = tag.weekday() >= 5
        elif gesucht in ("werktag", "wochentag", "arbeitstag"):
            ja = tag.weekday() < 5
        else:
            ja = name.lower() == gesucht
        wann = {"heute": "heute", "morgen": "morgen", "uebermorgen": "übermorgen",
                "gestern": "gestern"}[frage.group(1)]
        verb = "war" if versatz < 0 else "ist"
        return f"{'Ja' if ja else 'Nein'}, {wann} {verb} **{name}, der {tag:%d.%m.%Y}**."
    return ""


def _relativer_wochentag(kern: str, heute: date) -> str:
    """18.2.2: "naechsten Montag", "kommenden Freitag", "letzten Sonntag" -- als Datum."""
    # 20.2.4: "der letzte Montag im August 2027" hiess "Letzter Montag war der 21.12.2026".
    im_monat = re.search(r"\b(erste|zweite|dritte|vierte|fuenfte|letzte)[nrs]?\s+("
                         + "|".join(WOCHENTAG_WORT) + r")\s+(?:im|des)\s+(?:monat\s+)?("
                         + "|".join(MONATE) + r")s?(?:\s+(\d{4}))?\b", kern)
    if im_monat:
        wochentag, monat = WOCHENTAG_WORT.index(im_monat.group(2)), MONATE.index(
            im_monat.group(3)) + 1
        platz = ("erste", "zweite", "dritte", "vierte", "fuenfte", "letzte").index(
            im_monat.group(1))
        jahre = [int(im_monat.group(4))] if im_monat.group(4) else [heute.year, heute.year + 1]
        name = "März" if monat == 3 else MONATE[monat - 1].capitalize()
        for jahr in jahre:
            if not 1 <= jahr <= 9999:
                return ""
            tage = [date(jahr, monat, d)
                    for d in range(1, calendar.monthrange(jahr, monat)[1] + 1)
                    if date(jahr, monat, d).weekday() == wochentag]
            tag = tage[-1] if platz == 5 else tage[platz] if platz < len(tage) else None
            if tag is None:
                return (f"Im {name} {jahr} gibt es nur {len(tage)} "
                        f"{WOCHENTAGE[wochentag]}e.")
            if tag >= heute or len(jahre) == 1 or jahr == jahre[-1]:
                ordnung = ("erste", "zweite", "dritte", "vierte", "fünfte", "letzte")[platz]
                return (f"Der {ordnung} {WOCHENTAGE[wochentag]} im {name} {jahr} "
                        f"{'war' if tag < heute else 'ist'} der **{tag:%d.%m.%Y}** "
                        f"(KW {tag.isocalendar()[1]}).")
    relativ = re.search(r"\b(naechste[nrs]?|kommende[nrs]?|letzte[nrs]?|vergangene[nrs]?)\s+("
                        + "|".join(WOCHENTAG_WORT) + r")\b", kern)
    if not relativ:
        return ""
    nummer = WOCHENTAG_WORT.index(relativ.group(2))
    if relativ.group(1).startswith(("naechst", "kommend")):
        tag = heute + timedelta(days=(nummer - heute.weekday() - 1) % 7 + 1)
        return (f"Nächster {WOCHENTAGE[nummer]} ist der **{tag:%d.%m.%Y}** "
                f"(KW {tag.isocalendar()[1]}).")
    tag = heute - timedelta(days=(heute.weekday() - nummer - 1) % 7 + 1)
    return f"Letzter {WOCHENTAGE[nummer]} war der **{tag:%d.%m.%Y}** (KW {tag.isocalendar()[1]})."


#: 20.2.4: nur die Frage nach jetzt -- "Um wie viel Uhr beginnt das Spiel?" und "Wie spät geht die
#: Sonne im Sommer unter?" bekamen vorher auch die Uhrzeit von jetzt.
_NUN = (r"(?:\s+(?:es|gerade|jetzt|nun|denn|eigentlich|hier|bitte|genau|aktuell|momentan|heute|mal|"
        r"ungefaehr|etwa|dort|da|drueben|sagen|nennen|verraten|zeigen|bei\s+(?:uns|mir|dir)|"
        r"in\s+(?:deutschland|berlin)))*$")
_UHRZEIT_JETZT = re.compile(
    r"(?<!um )\b(?:wie\s*spaet|wie\s*viel\s+uhr|wieviel\s+uhr)"
    r"(?:\s+(?:ist(?:\s+es)?|ists|haben\s+wir|hast\s+du|isses|es\s+ist|wir\s+haben))?" + _NUN
    + r"|(?<!zu welcher )\buhrzeit(?:\s+(?:ist(?:\s+es)?|haben\s+wir|hast\s+du))?" + _NUN)
#: "Welcher Tag ist der beste zum Einkaufen?" fragt nicht nach dem Datum.
_ANDERER_TAG = re.compile(
    r"\bwelche[rs]?\s+(?:tag|datum)\s+(?:(?:ist|war|waere|wird|gilt)\s+(?:der|die|das|am|zum|fuer|"
    r"mein|dein|euer|ihr|besser|gut|guenstig|ideal|frei)\b|(?!ist\b|war\b|haben\b|hatten\b|wird\b|"
    r"heute\b|es\b|gerade\b|jetzt\b|morgen\b|uebermorgen\b|gestern\b|vorgestern\b|in\b|vor\b|"
    r"naechste|letzte|kommende)\w+)")


def zeit(text: str, jetzt: datetime | None = None) -> str:
    from aquaticy import zeit as zeit_mod

    jetzt = jetzt or zeit_mod.jetzt()
    heute = jetzt.date()
    kern = falten(text)
    spanne = zeitspanne(text, heute) or _datum_extra(kern, jetzt)
    if spanne:
        return spanne
    # 16.4.5: "Wie spät ist es in 3 Stunden?" nannte vorher die Uhrzeit von jetzt.
    spaeter = re.search(r"\b(in|vor)\s+(\d{1,3})\s+(stunden?|minuten?)\b", kern)
    if spaeter and re.search(r"\b(wie\s*spaet|uhrzeit|wieviel\s+uhr|wie\s+viel\s+uhr)\b", kern):
        menge = int(spaeter.group(2))
        schritt = timedelta(hours=menge) if spaeter.group(3).startswith("stunde") else timedelta(
            minutes=menge)
        # 20.2.4: ueber UTC -- in der Nacht der Zeitumstellung fehlte sonst eine Stunde.
        utc = jetzt.astimezone(UTC)
        dann = (utc + schritt if spaeter.group(1) == "in" else utc - schritt).astimezone(
            jetzt.tzinfo)
        anderer_tag = "" if dann.date() == heute else f", {WOCHENTAGE[dann.weekday()]}"
        einheit = {"stunde": "Stunde", "stunden": "Stunden", "minute": "Minute",
                   "minuten": "Minuten"}[spaeter.group(3)]
        if spaeter.group(1) == "in":
            return f"In {menge} {einheit} ist es **{dann:%H:%M} Uhr**{anderer_tag}."
        return f"Vor {menge} {einheit} war es **{dann:%H:%M} Uhr**{anderer_tag}."
    # "Wie lange noch bis 18 Uhr?"
    # 17.1.1: auch "Wie lange dauert es bis 18 Uhr?" und "Wie viele Minuten bis 18:30?" (ohne
    # "Uhr") -- vorher "kann ich nicht".
    bis_uhr = re.search(r"\b(?:wie\s*(?:lange|viele\s+(?:minuten|stunden))"
                        r"(?:\s+(?:noch|ist\s+es|dauert\s+es))*|"
                        r"wann\s+ist\s+es)\s+bis\s+(\d{1,2})(?::(\d{2})(?:\s*uhr)?|\s*uhr)\b",
                        kern)
    if bis_uhr and int(bis_uhr.group(1)) <= 24 and int(bis_uhr.group(2) or 0) < 60:
        stunde, minute = int(bis_uhr.group(1)) % 24, int(bis_uhr.group(2) or 0)
        ziel = jetzt.replace(hour=stunde, minute=minute, second=0, microsecond=0)
        if ziel <= jetzt:
            ziel += timedelta(days=1)
        minuten = int((ziel.astimezone(UTC) - jetzt.astimezone(UTC)).total_seconds() // 60)
        std, rest = divmod(minuten, 60)
        teile = ([f"{std} {'Stunde' if std == 1 else 'Stunden'}"] if std else []) + (
            [f"{rest} {'Minute' if rest == 1 else 'Minuten'}"] if rest else [])
        dauer = " und ".join(teile) or "0 Minuten"
        return f"Bis {stunde:02d}:{minute:02d} Uhr sind es noch **{dauer}**."
    if _UHRZEIT_JETZT.search(kern):
        return f"Es ist **{jetzt:%H:%M} Uhr** ({zeit_mod.kurz(jetzt)})."
    # 16.4.5: "Welchen Tag haben wir heute?", "Was ist heute für ein Datum?"
    # 16.4.5: "Welcher Wochentag ist morgen?", "Was ist heute in einer Woche?"
    zahlwoerter = {"einer": 1, "einem": 1, "zwei": 2, "drei": 3, "vier": 4}
    # 17.1.1: auch Monate und Jahre ("in einem Monat", "vor zwei Jahren").
    kern = re.sub(r"\b(in|vor)\s+(einer|einem|zwei|drei|vier)\s+(woche|wochen|tag|tagen|monat|"
                  r"monaten|jahr|jahren)\b",
                  lambda t: f"{t.group(1)!s} {zahlwoerter[str(t.group(2))]} {t.group(3)!s}", kern)
    tag_im_jahr = _tag_im_jahr(kern, heute)
    if tag_im_jahr:
        return tag_im_jahr
    # 17.1.1: \d+ -- mit \d allein ging "in 3 Tagen", aber nicht "in 10 Tagen".
    if re.search(r"\b(welche[rs]?\s+wochentag\s+(?:ist|war)\s+(?:morgen|uebermorgen|gestern|"
                 r"vorgestern|(?:heute\s+)?(?:in|vor)\s+\d+)|"
                 r"(?:was|welches\s+datum)\s+ist\s+heute\s+in\s+\d+|"
                 # 17.1.1: "Was ist in 100 Tagen?" -- vorher Wikipedia mit "in 100 Tagen".
                 r"^was\s+(?:ist|war|wird)\s+(?:heute\s+)?(?:in|vor)\s+\d+\s+(?:tag|tagen|"
                 r"woche|wochen|monat|monaten|jahr|jahren)$|"
                 r"welche[rs]?\s+(tag|datum)|welchen\s+tag\s+haben\s+wir|den\s+wievielten|"
                 r"welches\s+datum|was\s+fuer\s+ein\s+(?:tag|datum)|"
                 r"was\s+(?:ist\s+|war\s+|haben\s+wir\s+)?(?:\w+\s+){0,3}fuer\s+ein\s+"
                 r"(?:datum|tag|wochentag))\b", kern) and not datum_aus(kern, heute) \
            and (not _ANDERER_TAG.search(kern) or _relativer_wochentag(kern, heute)) \
            and not _benannter_tag(kern, heute):
        # 16.4.5: "Welches Datum war vor 100 Tagen?" nannte vorher das Datum von heute.
        monate_ = re.search(r"\b(in|vor)\s+(\d{1,4})\s+(monat|monaten|jahr|jahren)\b", kern)
        if monate_:
            # 17.1.1: "Welches Datum ist in einem Monat?" nannte vorher das Datum von heute.
            anzahl = int(monate_.group(2)) * (12 if monate_.group(3).startswith("jahr") else 1)
            ziel_ = _monate_spaeter(heute, anzahl if monate_.group(1) == "in" else -anzahl)
            if ziel_ is None:
                return "So weit kann ich nicht rechnen – mein Kalender geht vom Jahr 1 bis 9999."
            zeitform = "war" if monate_.group(1) == "vor" else "ist"
            einheit = {"monat": "Monat", "monaten": "Monaten", "jahr": "Jahr",
                       "jahren": "Jahren"}[monate_.group(3)]
            if monate_.group(2) == "1":
                einheit = "Monat" if einheit.startswith("Monat") else "Jahr"
            return (f"{monate_.group(1).capitalize()} {monate_.group(2)} {einheit} {zeitform} "
                    f"**{WOCHENTAGE[ziel_.weekday()]}, der {ziel_:%d.%m.%Y}**.")
        versatz_ = re.search(r"\b(in|vor)\s+(\d{1,4})\s+(tag|tagen|woche|wochen)\b", kern)
        if versatz_:
            tage_ = int(versatz_.group(2)) * (7 if versatz_.group(3).startswith("woche") else 1)
            tag = heute + timedelta(days=tage_ if versatz_.group(1) == "in" else -tage_)
            zeitform = "war" if versatz_.group(1) == "vor" else "ist"
            einheit = versatz_.group(3).capitalize()
            return (f"{versatz_.group(1).capitalize()} {versatz_.group(2)} {einheit} {zeitform} "
                    f"**{WOCHENTAGE[tag.weekday()]}, der {tag:%d.%m.%Y}**.")

        # 18.2.2: "Welcher Tag ist naechsten Montag?" nannte vorher das Datum von heute.
        if _relativer_wochentag(kern, heute):
            return _relativer_wochentag(kern, heute)
        # "Welches Datum ist morgen?" nannte vorher das Datum von heute.
        # 17.1.0: "heute Morgen" ist heute -- vorher kam das Datum von morgen.
        ohne_morgen = re.sub(r"\b(?:guten|heute)\s+morgen\b", " ", kern)
        for wort, name, versatz in (("uebermorgen", "Übermorgen", 2), ("vorgestern", "Vorgestern",
                                    -2), ("morgen", "Morgen", 1), ("gestern", "Gestern", -1)):
            if re.search(rf"\b{wort}\b", ohne_morgen):
                tag = heute + timedelta(days=versatz)
                zeitform = "war" if versatz < 0 else "ist"
                return (f"{name} {zeitform} **{WOCHENTAGE[tag.weekday()]}, der {tag:%d.%m.%Y}** "
                        f"(KW {tag.isocalendar()[1]}).")
        return (f"Heute ist **{WOCHENTAGE[heute.weekday()]}, der {heute:%d.%m.%Y}** "
                f"(KW {heute.isocalendar()[1]}).")
    if re.match(r"(?:und\s+)?wann\s+(?:ist|war)\b", kern) and _relativer_wochentag(kern, heute):
        return _relativer_wochentag(kern, heute)
    # 16.4.5: "Datum", "Datum heute", "heutiges Datum" -- "Uhrzeit" allein ging schon.
    if re.fullmatch(r"(?:das\s+)?(?:datum(?:\s+(?:heute|von\s+heute))?|heutiges\s+datum|"
                    r"heute(?:\s+ist)?\s+(?:der|den)\s+wievielte|"
                    r"der\s+wievielte\s+(?:ist|haben\s+wir)\s+(?:heute|es))", kern):
        return (f"Heute ist **{WOCHENTAGE[heute.weekday()]}, der {heute:%d.%m.%Y}** "
                f"(KW {heute.isocalendar()[1]}).")
    # 16.3.0: "Welcher Wochentag ist heute?", "Was ist heute für ein Tag?", "what day is it".
    if re.search(r"\bwelche[rs]?\s+wochentag\s+(?:ist\s+heute|haben\s+wir(?:\s+heute)?)\b|"
                 r"\bwas\s+(?:ist\s+)?heute\s+fuer\s+ein\s+tag\b|"
                 r"\bwhat\s+day\s+is\s+(?:it|today)\b|\bwhat(?:'s|\s+is)\s+the\s+date\b",
                 kern):
        return (f"Heute ist **{WOCHENTAGE[heute.weekday()]}, der {heute:%d.%m.%Y}** "
                f"(KW {heute.isocalendar()[1]}).")
    # Nur die ganze Frage: "Welcher Monat ist der kälteste?" fragt nach etwas anderem.
    nur_noch = r"(?:\s+(?:gerade|jetzt|heute|eigentlich|denn|aktuell))*$"
    if re.search(r"^(?:welche[sn]?\s+jahr\s+(?:haben\s+wir|ist|schreiben\s+wir)|"
                 r"in\s+welchem\s+jahr\s+(?:sind|leben)\s+wir)" + nur_noch, kern):
        return f"Wir haben das Jahr **{heute.year}**."
    if re.search(r"^welche[rn]?\s+monat\s+(?:haben\s+wir|ist)" + nur_noch, kern):
        name = "März" if heute.month == 3 else MONATE[heute.month - 1].capitalize()
        return f"Wir haben **{name} {heute.year}**."
    if re.search(r"\bkalenderwoche\b", kern) or (
            re.search(r"\bkw\b", kern)
            and not re.search(r"\d\s*(?:kw|ps|w|watt)\b|\b(?:in|nach|zu)\s+(?:kw|ps)\b", kern)):
        # 16.4.5: "Welche KW ist der 1. März?" nannte vorher die Woche von heute.
        tag_kw = datum_aus(kern, heute)
        benannt_kw = None if tag_kw else _benannter_tag(kern, heute)
        if benannt_kw:
            # 17.1.1: "In welcher Kalenderwoche ist Weihnachten?" nannte vorher die Woche von heute.
            tag_kw = benannt_kw[1]
        if not tag_kw:
            # 17.1.0: "Welche KW ist der 29.02.2027?" und "Welche KW ist morgen?" nannten vorher
            # auch die Woche von heute.
            falsch = ungueltiges_datum(kern)
            if falsch:
                return falsch
            ohne_gruss = re.sub(r"\b(?:guten|heute)\s+morgen\b", " ", kern)
            versatz = next((tage for wort, tage in (("uebermorgen", 2), ("vorgestern", -2),
                                                    ("morgen", 1), ("gestern", -1))
                            if re.search(rf"\b{wort}\b", ohne_gruss)), 0)
            if versatz:
                tag_kw = heute + timedelta(days=versatz)
        if tag_kw:
            jahr_kw, woche_kw = tag_kw.isocalendar()[:2]
            return f"Der {tag_kw:%d.%m.%Y} liegt in **KW {woche_kw}** ({jahr_kw})."
        return f"Wir haben **KW {heute.isocalendar()[1]}**."
    # 16.6.7: auch "Wie viele Tage hat der Monat?" -- aber nicht "der Monat Februar".
    dieser_monat = r"\b(?:dieser|der\s+aktuelle|unser|der(?=\s+monat\s*$))\s+monat\b"
    if re.search(r"\bwie\s*viele\s+tage\s+hat\s+" + dieser_monat[2:], kern):
        # 16.4.5: "Wie viele Tage hat dieser Monat?"
        kern = re.sub(dieser_monat, f"{MONATE[heute.month - 1]} {heute.year}", kern)
    arbeit = re.search(r"\bwie\s*viele\s+(?:arbeits|werk)tage\s+(?:hat|haben|gibt\s+es\s+im)\s+"
                       r"(?:der\s+|dieser\s+|im\s+)?(" + "|".join(MONATE)
                       + r")(?:\s+(\d{4}))?\b", kern)
    if arbeit and 1 <= int(arbeit.group(2) or heute.year) <= 9999:
        # 16.4.5: "Wie viele Arbeitstage hat der Dezember?" ging vorher nicht.
        jahr = int(arbeit.group(2) or heute.year)
        nummer = MONATE.index(arbeit.group(1)) + 1
        letzter = calendar.monthrange(jahr, nummer)[1]
        anzahl = arbeitstage(date(jahr, nummer, 1), date(jahr, nummer, letzter))
        name = "März" if nummer == 3 else arbeit.group(1).capitalize()
        return (f"Der {name} {jahr} hat **{anzahl} Arbeitstage** (Montag bis Freitag, ohne "
                "bundesweite Feiertage).")
    # 17.1.0: auch "Wie viele Tage hat der Monat Februar (2028)?"
    monat = re.search(r"\bwie\s*viele\s+tage\s+hat\s+(?:(?:der|dieser)\s+)?(?:monat\s+)?("
                      + "|".join(MONATE)
                      + r")(?:\s+(\d{4}))?\b", kern)
    if monat:
        jahr = int(monat.group(2) or heute.year)
        nummer = MONATE.index(monat.group(1)) + 1
        if 1 <= jahr <= 9999:
            tage = calendar.monthrange(jahr, nummer)[1]
            name = ("März" if nummer == 3 else monat.group(1).capitalize())
            return f"Der {name} {jahr} hat **{tage} Tage**."
    if re.fullmatch(r"wie\s*viele\s+tage\s+hat\s+(?:ein|das)\s+jahr", kern):
        # 18.2.2: vorher "1 Jahr ist 365,25 Tage" (der Mittelwert aus der Umrechnung).
        return "Ein Jahr hat **365 Tage**, ein Schaltjahr 366."
    jahr_frage = re.search(r"\bwie\s*viele\s+tage\s+hat\s+(?:das\s+jahr\s+)?(\d{4})\b", kern)
    if jahr_frage and 1 <= int(jahr_frage.group(1)) <= 9999:
        jahr = int(jahr_frage.group(1))
        return f"Das Jahr {jahr} hat **{366 if calendar.isleap(jahr) else 365} Tage**."
    if re.search(r"\bwie\s*(viele|lange)\b.*\bbis\b|\bbis\s+(weihnachten|silvester|ostern)\b|"
                 r"\btage\s+bis\b|\bin\s+wie\s*vielen\s+tagen\b", kern):
        ziele = {"weihnachten": date(heute.year, 12, 24), "heiligabend": date(heute.year, 12, 24),
                 "silvester": date(heute.year, 12, 31), "neujahr": date(heute.year + 1, 1, 1),
                 "ostern": ostern(heute.year)}
        jahr_ = jahr_aus(kern)
        for name, tag in ziele.items():
            if name in kern:
                if jahr_ and 1 <= jahr_ <= 9999:
                    # 18.2.2: "Wie viele Tage bis Ostern 2028?" rechnete mit Ostern 2027.
                    # 19.0.1: "Neujahr 2028" ist der 01.01.2028 (vorher 2029).
                    tag = (ostern(jahr_) if name == "ostern" else
                           date(jahr_, 1, 1) if name == "neujahr" else tag.replace(year=jahr_))
                    if tag < heute:
                        tage = (heute - tag).days
                        return (f"{name.capitalize()} ({tag:%d.%m.%Y}) war vor **{schoen(tage)} "
                                f"{'Tag' if tage == 1 else 'Tagen'}**.")
                elif tag < heute:
                    tag = (ostern(heute.year + 1) if name == "ostern"
                           else tag.replace(year=tag.year + 1))
                anzeige = {"heiligabend": "Heiligabend"}.get(name, name.capitalize())
                return in_einheit(tage_text((tag - heute).days, anzeige, f"{tag:%d.%m.%Y}"),
                                  kern, (tag - heute).days, heute)
        if re.search(r"\bbis\s+(?:zum\s+)?wochenende\b", kern):
            if heute.weekday() >= 5:
                return "Es ist schon **Wochenende**."
            return tage_text(5 - heute.weekday(), "zum Wochenende", "Samstag")
        wochentag = re.search(r"\bbis\s+(?:zum\s+|naechsten\s+)?(" + "|".join(WOCHENTAG_WORT)
                              + r")\b", kern)
        if wochentag:
            nummer = WOCHENTAG_WORT.index(wochentag.group(1))
            return tage_text((nummer - heute.weekday()) % 7, WOCHENTAGE[nummer])
        gesucht = datum_aus(kern, heute)
        if not gesucht and ungueltiges_datum(kern):
            return ungueltiges_datum(kern)
        if gesucht:
            if gesucht < heute and not re.search(r"\d{4}", kern):
                gesucht = im_jahr(gesucht, gesucht.year + 1)
            if gesucht >= heute:
                return in_einheit(tage_text((gesucht - heute).days, f"zum {gesucht:%d.%m.%Y}"),
                                  kern, (gesucht - heute).days, heute)
            # "Wie viele Tage bis zum 1.1.2026?" mit einem Datum, das schon war.
            tage = (heute - gesucht).days
            return (f"Der {gesucht:%d.%m.%Y} war vor **{schoen(tage)} "
                    f"{'Tag' if tage == 1 else 'Tagen'}**.")
    seit = re.search(r"\bwie\s*(?:viele|lange)\b.*\bseit\b", kern)
    if seit and not datum_aus(kern, heute):
        # 17.1.1: "Wie viele Tage sind seit Neujahr vergangen?" -- vorher "kann ich nicht".
        for jahr_ in (heute.year, heute.year - 1):
            benannt_ = _benannter_tag(f"{kern} {jahr_}", heute)
            if benannt_ and benannt_[1] <= heute:
                tage = (heute - benannt_[1]).days
                return (f"Seit {benannt_[0]} ({benannt_[1]:%d.%m.%Y}) sind **{schoen(tage)} "
                        f"{'Tag' if tage == 1 else 'Tage'}** vergangen.")
    if seit:
        gesucht = datum_aus(kern, heute)
        if gesucht and gesucht <= heute:
            tage = (heute - gesucht).days
            return (f"Seit dem {gesucht:%d.%m.%Y} sind **{schoen(tage)} "
                    f"{'Tag' if tage == 1 else 'Tage'}** vergangen.")
    treffer = re.search(r"\b(welche[rs]?\s+(?:wochen)?tag\s+(?:ist|war|wird|faellt)|"
                        r"auf\s+welchen\s+tag|welches\s+datum\s+(?:ist|war|hat))\b", kern)
    if treffer:
        gesucht = datum_aus(kern, heute)
        if gesucht:
            zeitform = "war" if gesucht < heute else "ist"
            return f"Der {gesucht:%d.%m.%Y} {zeitform} ein **{WOCHENTAGE[gesucht.weekday()]}**."
        if ungueltiges_datum(kern):
            return ungueltiges_datum(kern)
        benannt = _benannter_tag(kern, heute)
        if benannt:
            # 16.4.5: "Welcher Tag ist Halloween?" nannte vorher das Datum von heute.
            name, tag = benannt
            zeitform = "war" if tag < heute else "ist"
            return f"{name} {zeitform} am **{WOCHENTAGE[tag.weekday()]}, {tag:%d.%m.%Y}**."
    if re.search(r"\bwann\s+(?:ist|war|wird|faellt)\s+ostern\b", kern):
        osterjahr = jahr_aus(kern)
        if not osterjahr and re.search(r"(?<![\d.,])\d{3,4}(?![\d.,])", kern):
            # 17.1.1: "Wann war Ostern 1500?" nannte vorher still das naechste Ostern.
            return ("Ostern rechne ich für die Jahre 1583 bis 9999 aus – ab 1583 gilt der "
                    "gregorianische Kalender.")
        if osterjahr:
            # "Wann ist Ostern 2024?" nannte vorher das naechste Ostern.
            tag = ostern(osterjahr)
            return f"Ostersonntag {'war' if tag < heute else 'ist'} am **{tag:%d.%m.%Y}**."
        tag = ostern(heute.year)
        if tag < heute:
            tag = ostern(heute.year + 1)
        return f"Ostersonntag ist am **{tag:%d.%m.%Y}**."
    return ""


def _benannter_tag(kern: str, heute: date) -> tuple[str, date] | None:
    """Ein benannter Tag in *kern* ("heiligabend", "halloween", "tag der arbeit") mit Datum.

    Ohne Jahreszahl der naechste, sonst der im genannten Jahr.
    """
    jahr_ = jahr_aus(kern)
    for jahr in ([jahr_] if jahr_ else [heute.year, heute.year + 1]):
        tage_ = {"heiligabend": ("Heiligabend", date(jahr, 12, 24)),
                 "weihnachten": ("Heiligabend", date(jahr, 12, 24)),
                 "silvester": ("Silvester", date(jahr, 12, 31)),
                 "neujahr": ("Neujahr", date(jahr, 1, 1)),
                 "ostern": ("Ostersonntag", ostern(jahr))}
        tage_.update(anlaesse(jahr))
        nach_name = {name: tag for tag, name in feiertage(jahr)}
        tage_.update({wort: (name, nach_name[name]) for wort, name in FEIERTAG_NAMEN.items()})
        for wort in sorted(tage_, key=len, reverse=True):
            if re.search(rf"\b{re.escape(wort)}\b", kern):
                name, tag = tage_[wort]
                if jahr_ or tag >= heute:
                    return name, tag
                break
    return None


def _sonntag_am_oder_vor(tag: date) -> date:
    return tag - timedelta(days=(tag.weekday() + 1) % 7)


def anlaesse(jahr: int) -> dict[str, tuple[str, date]]:
    """Besondere Tage eines Jahres: Suchwort -> (Name, Datum)."""
    o = ostern(jahr)
    vierter_advent = _sonntag_am_oder_vor(date(jahr, 12, 24))
    erster_mai = date(jahr, 5, 1)
    muttertag = erster_mai + timedelta(days=(6 - erster_mai.weekday()) % 7 + 7)
    erster_nov = date(jahr, 11, 1)
    buss_und_bettag = date(jahr, 11, 22) - timedelta(days=(date(jahr, 11, 22).weekday() - 2) % 7)
    vierter_do = erster_nov + timedelta(days=(3 - erster_nov.weekday()) % 7 + 21)
    return {
        "valentinstag": ("Valentinstag", date(jahr, 2, 14)),
        "frauentag": ("Der Frauentag", date(jahr, 3, 8)),
        "rosenmontag": ("Rosenmontag", o - timedelta(days=48)),
        "karneval": ("Rosenmontag", o - timedelta(days=48)),
        "fasching": ("Rosenmontag", o - timedelta(days=48)),
        "aschermittwoch": ("Aschermittwoch", o - timedelta(days=46)),
        "pfingsten": ("Pfingstsonntag", o + timedelta(days=49)),
        "muttertag": ("Muttertag", muttertag),
        # 16.4.5: Die Antwort zu Feiertagen nennt beide -- gefragt kannte sie keiner.
        "fronleichnam": ("Fronleichnam", o + timedelta(days=60)),
        "reformationstag": ("Der Reformationstag", date(jahr, 10, 31)),
        "fruehlingsanfang": ("Der Frühlingsanfang", date(jahr, 3, 20)),
        "sommeranfang": ("Der Sommeranfang", date(jahr, 6, 21)),
        "herbstanfang": ("Der Herbstanfang", date(jahr, 9, 23)),
        "winteranfang": ("Der Winteranfang", date(jahr, 12, 21)),
        "halloween": ("Halloween", date(jahr, 10, 31)),
        "black friday": ("Black Friday", vierter_do + timedelta(days=1)),
        "nikolaus": ("Nikolaus", date(jahr, 12, 6)),
        "1. advent": ("Der 1. Advent", vierter_advent - timedelta(days=21)),
        "erste advent": ("Der 1. Advent", vierter_advent - timedelta(days=21)),
        "ersten advent": ("Der 1. Advent", vierter_advent - timedelta(days=21)),
        "erster advent": ("Der 1. Advent", vierter_advent - timedelta(days=21)),
        # 17.1.1: Der 2. und 3. Advent fehlten ("Wann ist der 2. Advent?" -> "kann ich nicht").
        "2. advent": ("Der 2. Advent", vierter_advent - timedelta(days=14)),
        "zweite advent": ("Der 2. Advent", vierter_advent - timedelta(days=14)),
        "zweiten advent": ("Der 2. Advent", vierter_advent - timedelta(days=14)),
        "zweiter advent": ("Der 2. Advent", vierter_advent - timedelta(days=14)),
        "3. advent": ("Der 3. Advent", vierter_advent - timedelta(days=7)),
        "dritte advent": ("Der 3. Advent", vierter_advent - timedelta(days=7)),
        "dritten advent": ("Der 3. Advent", vierter_advent - timedelta(days=7)),
        "dritter advent": ("Der 3. Advent", vierter_advent - timedelta(days=7)),
        "4. advent": ("Der 4. Advent", vierter_advent),
        "vierte advent": ("Der 4. Advent", vierter_advent),
        "vierten advent": ("Der 4. Advent", vierter_advent),
        "vierter advent": ("Der 4. Advent", vierter_advent),
        # 17.1.1: Diese Tage kannte Standard nicht, "Mariä Himmelfahrt" wurde zu "Christi
        # Himmelfahrt". Regionale Feiertage sagen das dazu.
        "mariae himmelfahrt": ("Mariä Himmelfahrt (Feiertag nur in Teilen von Bayern und im "
                               "Saarland)", date(jahr, 8, 15)),
        "maria himmelfahrt": ("Mariä Himmelfahrt (Feiertag nur in Teilen von Bayern und im "
                              "Saarland)", date(jahr, 8, 15)),
        "allerheiligen": ("Allerheiligen (Feiertag in Baden-Württemberg, Bayern, "
                          "Nordrhein-Westfalen, Rheinland-Pfalz und im Saarland)",
                          date(jahr, 11, 1)),
        "heilige drei koenige": ("Heilige Drei Könige (Feiertag in Baden-Württemberg, Bayern und "
                                 "Sachsen-Anhalt)", date(jahr, 1, 6)),
        "dreikoenigstag": ("Heilige Drei Könige (Feiertag in Baden-Württemberg, Bayern und "
                           "Sachsen-Anhalt)", date(jahr, 1, 6)),
        # 19.0.1: der Mittwoch vom 16. bis 22. November. "or 7" schob ihn eine Woche zurueck,
        # wenn der 22. selbst ein Mittwoch war (2023, 2028, 2034).
        "buss- und bettag": ("Der Buß- und Bettag (Feiertag nur in Sachsen)", buss_und_bettag),
        "buss und bettag": ("Der Buß- und Bettag (Feiertag nur in Sachsen)", buss_und_bettag),
        "totensonntag": ("Der Totensonntag", vierter_advent - timedelta(days=28)),
        "ewigkeitssonntag": ("Der Ewigkeitssonntag", vierter_advent - timedelta(days=28)),
        "volkstrauertag": ("Der Volkstrauertag", vierter_advent - timedelta(days=35)),
        "erntedankfest": ("Das Erntedankfest", date(jahr, 10, 1)
                          + timedelta(days=(6 - date(jahr, 10, 1).weekday()) % 7)),
        "erntedank": ("Das Erntedankfest", date(jahr, 10, 1)
                      + timedelta(days=(6 - date(jahr, 10, 1).weekday()) % 7)),
        "weltkindertag": ("Der Weltkindertag (Feiertag nur in Thüringen)", date(jahr, 9, 20)),
        "heiligabend": ("Heiligabend", date(jahr, 12, 24)),
        "weihnachten": ("Heiligabend", date(jahr, 12, 24)),
        "silvester": ("Silvester", date(jahr, 12, 31)),
    }


def anlass(text: str, heute: date) -> str:
    """"Wann ist Muttertag?", "Wie viele Tage bis Halloween?", "Wann ist die Zeitumstellung?"."""
    kern = falten(text)
    if re.search(r"\b(zeitumstellung|sommerzeit|winterzeit|"
                 r"uhr(?:en)?\s+(?:\w+\s+)?um(?:ge)?stell\w*|"
                 r"uhr\s+(?:vor|zurueck)\w*)\b", kern):
        # 20.2.4: "Seit wann gibt es die Sommerzeit?" ist Wissen. Ein genanntes Jahr gilt, und
        # "Wann endet die Sommerzeit?" fragt nach dem Herbst.
        if _WISSENSFRAGE.match(kern) or re.search(r"\b(?:erfunden|eingefuehrt|abgeschafft)\b",
                                                  kern):
            return ""
        jahr_um = jahr_aus(kern)
        ende = bool(re.search(r"\b(?:end\w*|vorbei|hoert)\b", kern))
        anfang = bool(re.search(r"\b(?:beginn\w*|startet|faengt|kommt)\b", kern))
        if re.search(r"\b(?:letzte[nrs]?|vorige[nrs]?|war|wurden?)\b", kern) and not jahr_um:
            # 20.2.5: "Wann war die letzte Zeitumstellung?" nannte vorher die naechste.
            vorbei = [t for j in (heute.year - 1, heute.year) for t in (
                _sonntag_am_oder_vor(date(j, 3, 31)), _sonntag_am_oder_vor(date(j, 10, 31)))
                if t < heute]
            tage_her = (heute - vorbei[-1]).days
            return (f"Die letzte Zeitumstellung war am **Sonntag, {vorbei[-1]:%d.%m.%Y}** – vor "
                    f"{schoen(tage_her)} {'Tag' if tage_her == 1 else 'Tagen'}. Seitdem gilt die "
                    f"{'Sommerzeit' if vorbei[-1].month == 3 else 'Winterzeit'}.")
        herbst = ("winterzeit" in kern and not ende) or ("sommerzeit" in kern and ende)
        fruehjahr = ("sommerzeit" in kern and anfang) or ("winterzeit" in kern and ende)
        for jahr in (jahr_um,) if jahr_um else (heute.year, heute.year + 1):
            for monat, satz in ((3, "Die Uhr springt von 2 auf 3 Uhr vor – ab dann gilt die "
                                    "Sommerzeit."),
                                (10, "Die Uhr geht von 3 auf 2 Uhr zurück – ab dann gilt die "
                                     "Winterzeit. Du kannst eine Stunde länger schlafen.")):
                tag = _sonntag_am_oder_vor(date(jahr, monat, 31))
                if (herbst and monat == 3) or (fruehjahr and monat == 10):
                    continue
                name = f"Die Zeitumstellung im {'Frühjahr' if monat == 3 else 'Herbst'} {jahr}"
                if tag < heute and jahr_um and jahr_um < heute.year:
                    andere = _sonntag_am_oder_vor(date(jahr, 10, 31))
                    mehr = f", im Herbst am **{andere:%d.%m.%Y}**" if monat == 3 and not (
                        fruehjahr) else ""
                    return f"{name} war am **Sonntag, {tag:%d.%m.%Y}**{mehr}."
                if tag >= heute:
                    wann = "heute" if tag == heute else in_tagen((tag - heute).days)
                    if not (jahr_um or herbst or fruehjahr):
                        name = "Die nächste Zeitumstellung"
                    return (f"{name} ist am **Sonntag, {tag:%d.%m.%Y}** – "
                            f"{wann}. {satz}")
    if not re.search(r"\b(wann|wie\s*(?:viele|vielen|lange)|tage\s+bis|bis\s+zum?)\b", kern):
        return ""
    # 16.4.5: "Wann beginnt der Winter?", "Winterbeginn" -- nur "Winteranfang" ging.
    zeiten = {"fruehling": "fruehlingsanfang", "fruehlings": "fruehlingsanfang",
              "sommer": "sommeranfang", "herbst": "herbstanfang", "winter": "winteranfang"}
    kern = re.sub(r"\b(?:beginnt|startet|faengt)\s+(?:der\s+|das\s+)?(fruehling|sommer|herbst|"
                  r"winter)\b|\b(fruehlings|sommer|herbst|winter)beginn\b",
                  lambda t: zeiten[t.group(1) or t.group(2)], kern)
    jahr_genannt = jahr_aus(kern)
    fest_ = re.search(r"\b(weihnachten|heiligabend|silvester|ostern|neujahr)\b", kern)
    tage_frage = re.search(r"\b(wie\s*(?:viele|lange)|tage\s+bis|in\s+wie\s*vielen)\b", kern)
    if jahr_genannt and fest_ and tage_frage:
        # 18.2.2: "Wie viele Tage bis Weihnachten 2027?" nannte nur das Datum -- die Tage
        # rechnet zeit().
        return ""
    if jahr_genannt:
        # "Wann ist Pfingsten 2026?" nannte vorher das naechste Pfingsten.
        for wort, (name, tag) in anlaesse(jahr_genannt).items():
            if wort in kern:
                if tag == heute:
                    return f"{name} ist **heute**!"
                zeitform = "war" if tag < heute else "ist"
                return f"{name} {zeitform} am **{WOCHENTAGE[tag.weekday()]}, {tag:%d.%m.%Y}**."
        return ""
    for jahr in (heute.year, heute.year + 1):
        for wort, (name, tag) in anlaesse(jahr).items():
            if wort in ("heiligabend", "weihnachten", "silvester") and not re.search(
                    r"\bwann\b", kern):
                continue  # "Wie viele Tage bis Weihnachten?" beantwortet zeit() wie bisher.
            if wort in kern and tag >= heute:
                if tag == heute:
                    return f"{name} ist **heute**!"
                return (f"{name} ist am **{WOCHENTAGE[tag.weekday()]}, {tag:%d.%m.%Y}** – "
                        f"{in_tagen((tag - heute).days)}.")
    return ""


# -- Zufall und Spass ---------------------------------------------------------------------------

WITZE = (
    "Treffen sich zwei Magneten. Sagt der eine: „Was soll ich heute bloß anziehen?“",
    "Warum können Geister so schlecht lügen? Weil man durch sie hindurchsieht.",
    "Was macht ein Pirat am Computer? Er drückt die Enter-Taste.",
    "Wie nennt man einen Bumerang, der nicht zurückkommt? Stock.",
    "Was ist orange und läuft durch den Wald? Eine Wanderine.",
    "Treffen sich zwei Kerzen. Fragt die eine: „Ist Wachs gefährlich?“",
)


NICHT_WAHL = re.compile(
    r"\b(was|wie|wer|wann|wo|warum|wieso|welche[rsmn]?|ist|sind|war|wird|werden|hat|haben|kann|"
    r"kannst|gibt|regnet|schneit|scheint|wetter|heute|morgen|uebermorgen|wochenende|kopf|zahl|"
    r"brauche|braucht|muss|darf|soll|sollte)\b|\d")


#: 20.2.5: Fragen nach der richtigen Schreibweise -- "Seid oder seit?", "der oder das Laptop?" bekam
#: vorher eine geloste Antwort, als waere es Geschmackssache.
_SCHREIBWEISE = re.compile(
    r"\b(?:heisst\s+es|sagt\s+man|schreibt\s+man|richtig|grammatik|rechtschreibung|artikel)\b|"
    r"^(?:der|die|das|dem|den)\b(?:\s*,?\s*(?:der|die|das|dem|den))*,?\s+oder\s+(?:der|die|das|dem|"
    r"den)\b|^(?:seid\s+oder\s+seit|seit\s+oder\s+seid|dass?\s+oder\s+dass?|wie\s+oder\s+als|als\s+"
    r"oder\s+wie|tod\s+oder\s+tot|tot\s+oder\s+tod|wieder\s+oder\s+wider|wider\s+oder\s+wieder|"
    r"war\s+oder\s+wahr|wahr\s+oder\s+war|den\s+oder\s+denn|denn\s+oder\s+den|"
    r"wenn\s+oder\s+wen|wen\s+oder\s+wenn|scheinbar\s+oder\s+anscheinend|"
    r"anscheinend\s+oder\s+scheinbar|gross\s+oder\s+klein|klein\s+oder\s+gross)$")


def zufall(text: str, wuerfel: random.Random | None = None) -> str:
    rnd = wuerfel or random.SystemRandom()
    kern = falten(text)
    # 17.1.1: Fragen *ueber* Wuerfel oder Muenzen ("Was ist ein Würfel?", "Wie schwer ist eine
    # 2-Euro-Münze?") sind kein Auftrag -- vorher kam ein Wurf.
    nur_frage = bool(re.match(r"(?:was|wie|wer|wo|warum|wieso|weshalb|welche[rsmn]?|wann|ist|"
                              r"sind|hat|haben|gibt|ich|mein|meine)\b", kern)
                     # 20.2.5: "Erzähl mir etwas über Würfel" wuerfelte vorher.
                     or re.search(r"\b(?:ueber|erklaer\w*)\s+(?:\w+\s+)?(?:wuerfel|muenze)", kern)
                     ) and not re.search(
        r"\b(?:wuerfle|wuerfeln|wirf|werfen|kopf\s+oder\s+zahl)\b", kern)
    zahlwort = {"zwei": 2, "drei": 3, "vier": 4, "fuenf": 5}
    mal_ = re.search(r"\b(zwei|drei|vier|fuenf|[2-9]|10)\s*(?:mal|x)\b", kern)
    if not nur_frage and re.search(r"\bwuerf(el|le|eln)?\b", kern):
        # "Würfle 3 Würfel" und "einen W20": vorher immer ein Würfel mit sechs Seiten.
        seiten_ = re.search(r"\b(?:w|d)(4|6|8|10|12|20|100)\b", kern)
        anzahl_ = re.search(r"\b([2-9]|10|zwei|drei|vier|fuenf)\s+(?:w|d)?(?:\d+\s+)?wuerfel", kern)
        seiten = int(seiten_.group(1)) if seiten_ else 6
        woerter = {"zwei": 2, "drei": 3, "vier": 4, "fuenf": 5}
        anzahl = (woerter.get(anzahl_.group(1)) or int(anzahl_.group(1))) if anzahl_ else 1
        if mal_ and not anzahl_:
            # 17.1.1: "Würfle zweimal" -- vorher ein Wurf.
            anzahl = zahlwort.get(mal_.group(1)) or int(mal_.group(1))
        # 16.4.5: "Würfle 3W6", "2d20" -- vorher ein Wurf mit sechs Seiten.
        kombi = re.search(r"\b([1-9]|1\d|20)\s*[wd](4|6|8|10|12|20|100)\b", kern)
        if kombi:
            anzahl, seiten = int(kombi.group(1)), int(kombi.group(2))
        wuerfe = [rnd.randint(1, seiten) for _ in range(anzahl)]
        art = f" (W{seiten})" if seiten != 6 else ""
        if anzahl == 1:
            return f"🎲 Gewürfelt{art}: **{wuerfe[0]}**"
        return (f"🎲 Gewürfelt{art}: {' + '.join(str(w) for w in wuerfe)} = **{sum(wuerfe)}**")
    if not nur_frage and re.search(r"\b(muenzen?|muenzwurf|kopf\s+oder\s+zahl)\b", kern):
        # 17.1.1: "Wirf zwei Münzen", "Münzwurf" -- vorher "kann ich nicht".
        viele = re.search(r"\b(zwei|drei|vier|fuenf|[2-9]|10)\s+muenzen\b", kern) or mal_
        n = (zahlwort.get(viele.group(1)) or int(viele.group(1))) if viele else 1
        muenz_seiten = [rnd.choice(("Kopf", "Zahl")) for _ in range(n)]
        return "🪙 " + ", ".join(f"**{w}**" for w in muenz_seiten)
    if _SCHREIBWEISE.search(kern):
        return ""
    # 16.4.5: "Nenn mir eine Zahl zwischen 10 und 5" kannte Standard vorher nicht.
    treffer = re.search(r"zufallszahl(?:\s+zwischen)?\s+(-?\d+)\s+(?:und|bis|-)\s+(-?\d+)|"
                        r"^(?:(?:nenn|gib|sag|zieh|waehl)\w*\s+(?:mir\s+)?)?(?:eine\s+)?zahl\s+"
                        r"zwischen\s+(-?\d+)\s+und\s+(-?\d+)$", kern)
    if treffer:
        a, b = sorted(int(z) for z in treffer.groups() if z is not None)
        return f"Zufallszahl: **{rnd.randint(a, b)}**"
    if re.search(r"\bzufallszahl\b", kern):
        return f"Zufallszahl zwischen 1 und 100: **{rnd.randint(1, 100)}**"
    # 16.4.5: "Wähle zwischen Pizza und Pasta", "Wähle: rot, blau oder grün" -- vorher kam
    # "kann ich nicht" bzw. "Wähle: rot, blau" als eine Wahl.
    liste = re.match(r"^(?:w(?:ä|ae)hle?|entscheide?|such\s+(?:mir\s+)?aus)\b\s*"
                     r"(?:mir\s+)?(?:bitte\s+)?"
                     r"(?:zwischen\s+|aus\s+|eins?\s+aus\s+)?:?\s*(.+?)[?!. ]*$",
                     str(text).strip(), re.I)
    if liste:
        teile = [t.strip(" „“\"'") for t in re.split(r"\s*,\s*|\s+(?:oder|und|or|and)\s+",
                                                   liste.group(1)) if t.strip(" „“\"'")]
        # Nur Befehle mit kurzen Optionen: "Wählt man den Kanzler direkt oder indirekt?"
        # ist eine Frage, keine Wahl.
        if (2 <= len(teile) <= 20 and all(len(t.split()) <= 4 for t in teile)
                and not NICHT_WAHL.search(falten(liste.group(1)))):
            return f"Ich würde sagen: **{rnd.choice(teile)}**."
    treffer = re.match(r"^((?:[^\s,]+,?\s+){1,9}[^\s,]+),?\s+oder\s+((?:\S+\s+){0,2}"
                       r"[^\s?!.]+)[?!. ]*$", str(text).strip(), re.I)
    teile = [t.strip() for t in treffer.group(1).split(",") if t.strip()] if treffer else []
    # Nur kurze Listen ("Rot, Blau oder Grün?") -- kein beliebiger Satz mit Komma und "oder".
    if (treffer and len(teile) >= 2 and not NICHT_WAHL.search(kern)
            and all(len(t.split()) <= 2 and not re.search(r"\b(?:und|and)\b", t, re.I)
                    for t in [*teile, treffer.group(2)])):
        return f"Ich würde sagen: **{rnd.choice([*teile, treffer.group(2)])}**."
    treffer = re.match(r"^soll\s+ich\s+(?:lieber\s+)?(.{1,60}?)\s+oder\s+(.{1,60}?)"
                       r"(?:\s+(?:essen|machen|nehmen|kaufen|tun|gehen|spielen))?[?!. ]*$",
                       str(text).strip(), re.I)
    if treffer:
        return f"Ich würde sagen: **{rnd.choice((treffer.group(1), treffer.group(2)))}**."
    treffer = re.match(r"^((?:\S+\s+){0,2}\S+)\s+oder\s+((?:\S+\s+){0,2}[^\s?!.]+)[?!. ]*$",
                       str(text).strip(), re.I)
    if treffer and not NICHT_WAHL.search(kern):
        if falten(treffer.group(1)) == "ja" and falten(treffer.group(2)) == "nein":
            return f"Meine Antwort: **{rnd.choice(('Ja', 'Nein'))}**."
        return f"Ich würde sagen: **{rnd.choice((treffer.group(1), treffer.group(2)))}**."
    if not _UEBER_SPASS.search(kern) and re.search(
            r"\b(witz|erzaehl\s+(mir\s+)?was\s+lustiges)\b", kern):
        return rnd.choice(WITZE)
    return ""


# -- Wetter -------------------------------------------------------------------------------------

WETTERCODES = {0: "klar ☀️", 1: "überwiegend klar 🌤️", 2: "teils bewölkt ⛅", 3: "bedeckt ☁️",
               45: "Nebel 🌫️", 48: "Nebel mit Reif 🌫️", 51: "leichter Niesel 🌦️",
               53: "Niesel 🌦️", 55: "starker Niesel 🌧️", 61: "leichter Regen 🌦️",
               63: "Regen 🌧️", 65: "starker Regen 🌧️", 66: "gefrierender Regen 🌧️",
               67: "starker gefrierender Regen 🌧️", 71: "leichter Schnee 🌨️", 73: "Schnee 🌨️",
               75: "starker Schnee ❄️", 77: "Schneegriesel 🌨️", 80: "Regenschauer 🌦️",
               81: "kräftige Schauer 🌧️", 82: "heftige Schauer ⛈️", 85: "Schneeschauer 🌨️",
               86: "kräftige Schneeschauer ❄️", 95: "Gewitter ⛈️", 96: "Gewitter mit Hagel ⛈️",
               99: "schweres Gewitter mit Hagel ⛈️"}
WETTER_WORT = re.compile(r"\b(wetter|wettervorhersage|wetterbericht|wetterlage|weather|forecast|"
                         r"raining|temperature|wie\s*viel\s+grad|grad\s+(?:hat|haben|sind)|"
                         r"regnet|regnen|regen|sonne|sonnig|temperatur|grad\s+warm|"
                         r"wie\s+warm|wie\s+kalt|schnee|schneit|schneien|gewitter|vorhersage|"
                         r"wind|windig|sturm|frost|glatt|glatteis|draussen|"
                         # 16.4.5: "Ist es heute neblig?", "Friert es morgen?", "Brauche ich
                         # Sonnencreme?", "Wie hoch ist die Regenwahrscheinlichkeit?"
                         r"nebel|neblig|friert\s+es|es\s+friert|es\s+frieren|sonnencreme|"
                         r"regenwahrscheinlichkeit|"
                         r"niederschlag|regenrisiko|hagel|hagelt|nieselt|niesel|"
                         # 17.1.1: "Wie hoch ist der UV-Index in Sydney?" ging an Wikipedia.
                         r"uv-index|uv-wert|uv\s+index|uv|"
                         # 17.1.1: englische Wetterwoerter (vorher Wikipedia oder heute statt
                         # Wochenende)
                         r"rain|rainy|snow|snowy|snowing|sunny|cloudy|windy|stormy|chilly|"
                         r"freezing|foggy|humid|how\s+hot|how\s+cold|how\s+warm)\b|"
                         # 17.1.1: "Is it hot in Dubai?", "Will it be cold tomorrow?" -- vorher
                         # "Sorry".
                         r"^(?:is\s+it|will\s+it\s+be|is\s+it\s+going\s+to\s+be)\s+(?:(?:today|"
                         r"tomorrow|now|currently|still|very|too|really)\s+|in\s+[^,?]+?\s+)*"
                         r"(?:hot|cold|warm|chilly|freezing|windy|sunny|foggy|raining|snowing)\b|"
                         # 17.1.1: "Ist es in Dubai gerade heiß?" -- vorher "kann ich nicht".
                         r"^ist\s+es\s+(?:(?:heute|morgen|uebermorgen|gerade|jetzt|draussen|"
                         r"noch|sehr|zu)\s+|in\s+[^,?]+?\s+)*(?:warm|kalt|heiss|nass|windig|sonnig|"
                         r"neblig|stuermisch)\b|"
                         r"\bwie\s+wird\s+(?:es|das\s+wochenende|der\s+tag|der\s+\w+tag|"
                         r"die\s+(?:naechste\s+|kommende\s+)?woche|heute|morgen|uebermorgen)\b|"
                         r"\bwird\s+es\s+(?:heute|morgen|uebermorgen|am\s+\w+)?\s*"
                         r"(?:warm|kalt|nass|schoen|heiss|trocken)\b|"
                         # "Wird es am Samstag in Berlin warm?" -- der Ort steht dazwischen (16.4.5)
                         r"\bwird\s+es\b(?:\s+\S+){1,6}?\s+(?:warm|kalt|nass|schoen|heiss|"
                         r"trocken)\b")
ANZIEHEN_WORT = re.compile(r"\b(anziehen|anzieh|kleidung|klamotten|jacke|mantel|pulli|pullover|"
                           r"kurze\s+hose|kurzer?\s+hose|muetze|handschuhe|t-?shirt|outfit|"
                           r"what\s+(?:should\s+i|to|do\s+i)\s+wear|coat|jacket)\b|"
                           # "Was ziehe ich morgen in Berlin an?" -- getrenntes Verb (16.4.5)
                           r"\bzieh(?:e|st|t)?\s+(?:ich|man|wir|du)\b.*\ban\b")
#: 16.3.0: "Kann ich heute joggen gehen?" -- das entscheidet das Wetter.
DRAUSSEN = re.compile(r"\b(?:kann|koennen|soll|sollte|sollten)\s+(?:ich|man|wir)\b.*\b(?:joggen|"
                      r"laufen\s+gehen|radfahren|rad\s+fahren|fahrrad\s+fahren|grillen|"
                      r"baden\s+gehen|schwimmen\s+gehen|spazieren|wandern|draussen)\b")
SCHIRM_WORT = re.compile(r"\b((regen)?schirm|umbrella|nass\s+werden|regenjacke)\b|"
                         # "Werde ich in Berlin nass?" (16.4.5)
                         r"\b(?:werde\s+ich|werden\s+wir|wird\s+man)\b.*\bnass\b")
SONNE_WORT = re.compile(r"\b(sonnenaufgang|sonnenuntergang|sonne\s+(?:auf|unter)|"
                        # 17.1.1: "Wie lange ist der Tag heute in Berlin?"
                        r"tageslaenge|wie\s+lange\s+ist\s+(?:der\s+)?tag|"
                        r"sun\s+(?:rise|set)s?|sun\s+(?:go(?:es)?\s+down|comes?\s+up)|daylight|"
                        r"geht\s+die\s+sonne|wird\s+es\s+(?:hell|dunkel)|sunrise|sunset)\b|"
                        # "Wann geht morgen die Sonne in Berlin auf?" (16.4.5)
                        r"\bgeht\s+(?:\S+\s+){1,2}?die\s+sonne\b|"
                        r"\bwann\b.*\bsonne\b(?:\s+\S+){0,4}?\s+(?:auf|unter)\b|"
                        # "Wann wird es in Berlin dunkel?" (16.4.5)
                        r"\bwann\s+wird\s+es\b(?:\s+\S+){0,5}?\s+(?:hell|dunkel)\b")
#: 20.2.5: Diese Woerter gehoeren nie zu einem Ortsnamen, der klein geschrieben ist -- und grosse
#: Woerter wie "Schnee" oder "Fahrrad" auch nicht.
_KEIN_ORTSTEIL_TEXT = (
    "wetter wetterbericht wettervorhersage vorhersage weather forecast temperature temperatur "
    "das die der den dem des ein eine einen einem einer the regnen regnet schneien schneit "
    "sonnig warm warmes kalt kaltes heiss windig neblig stuermisch bewoelkt trocken nass dunkel "
    "hell glatt frostig werden wird worden wurde es sein ist sind war waren waere geben gibt "
    "anziehen mitnehmen soll sollte sollen ich einen schirm regenschirm jacke brauche brauchen "
    "draussen gerade jetzt aktuell bitte denn eigentlich so joggen laufen gehen radfahren fahren "
    "grillen baden schwimmen spazieren wandern kann kannst koennte man wir du mir dir uns mich "
    "schoen schoenes schoener gut gutes besser schlecht schlechtes mies mieses toll tolles super "
    "herrliches muetze hose kurze pulli pullover mantel handschuhe schal sonnenbrille sonnencreme "
    "sonne zieh ziehe fahrrad rad ski skifahren schlitten eislaufen segeln surfen friert "
    "regenwahrscheinlichkeit niederschlag regenrisiko luftfeuchtigkeit uv-index schnee gewitter "
    "nebel frost sturm wind hagel glatteis an aus auf unter und oder sowie nicht kein keine keinen "
    "doch eher nur auch noch schon mal wohl als wie was wer wann warum ob wo welche welcher "
    "welches will wissen weiss sagen sag zeigen zeig anzeigen nennen waermer kaelter heisser "
    "nasser trockener windiger sonniger ziemlich sehr zu viel viele wenig etwa ungefaehr rund "
    "genau hat haben hast bin bist dort da hier danke today tomorrow tonight now please like is "
    "will be do need should uhr grad for in im bei fuer nach vor seit von vom bis ab dass weil "
    "wenn falls damit dann heute morgen uebermorgen")
_KEIN_ORTSTEIL = frozenset(_KEIN_ORTSTEIL_TEXT.split())
#: Danach kann ein Ort stehen.
_ORT_VORN = frozenset({"in", "im", "fuer", "bei", "um", "auf", "am", "an", "nach", "for", "near"})
_ORT_ARTIKEL_WORT = frozenset({"der", "die", "das", "den", "dem", "the"})
#: Mit "eine", "meinen" ... beginnt kein Ort ("fuer eine Radtour in Koeln").
_ORT_UNBESTIMMT = frozenset({"ein", "eine", "einen", "einem", "einer", "mein", "meine", "meinen",
                             "meinem", "meiner", "unser", "unsere", "unseren", "unserem", "a",
                             "an", "my", "our"})
#: Mitten im Namen: "Frankfurt am Main", "Rothenburg ob der Tauber", "Rio de Janeiro".
_ORT_BINDE = frozenset({"am", "an", "ob", "bei", "vor", "im", "in", "auf", "unter", "zu", "zur",
                        "de", "di", "da", "do", "dos", "del", "della", "la", "las", "los", "el",
                        "le", "les", "du", "of", "on", "upon", "sur", "van", "aan", "y"})
#: "im Raum Köln", "in der Stadt Bonn", "in der Nähe von Aachen": Der Name kommt danach.
_ORT_GEGEND = frozenset({"stadt", "raum", "grossraum", "region", "gemeinde", "kreis", "landkreis",
                         "naehe", "umgebung", "gegend", "ort", "dorf", "city", "hauptstadt"})
_ORT_MIT_UND = (("trinidad", "tobago"), ("bosnien", "herzegowina"), ("antigua", "barbuda"))
_WETTER_VORN = frozenset({"wetter", "wetterbericht", "wettervorhersage", "vorhersage", "weather",
                          "forecast", "temperature", "temperatur", "regen", "schnee", "nebel",
                          "hagel", "sturm", "frost", "gewitter", "glatteis", "wind"})
_VOR_DEM_WETTER = frozenset({"wie", "ist", "wird", "das", "the", "aktuelles", "aktuelle",
                             "heutiges", "current", "zeig", "zeige", "sag", "gib", "mir", "mal",
                             "bitte", "und"})
#: Nach "in/im/für/bei" steht nicht immer ein Ort.
NICHT_ORT = frozenset({
    "mir", "uns", "dir", "mich", "hier", "hause", "zuhause", "moment", "augenblick", "urlaub",
    "arbeit", "schule", "buero", "uni", "party", "hochzeit", "sport", "spaziergang", "wandern",
    "date", "feier", "konzert", "festival", "freien", "garten", "sommer", "winter", "fruehling",
    "herbst", "nacht", "abend", "morgen", "allgemeinen", "prinzip", "kuerze", "ordnung", "ruhe",
    "naehe", "gegend", "region", "umgebung", "stadt", "dorf", "land", "ausland", "norden",
    "sueden", "osten", "westen", "regen", "schnee", "sonne", "wind", "sturm", "januar",
    "februar", "maerz", "april", "mai", "juni", "juli", "august", "september", "oktober",
    "november", "dezember", "besten", "liebsten", "meisten", "fall", "ende", "anfang", "strand",
    "weg", "tag", "tage", "tagen", "woche", "wochen", "zeit", "wochenende", "balkon", "terrasse",
    "auto", "zug", "bus", "wetter", "nachmittag", "vormittag", "mittag", "interview", "wedding",
    "funeral", "work", "school", "office", "beerdigung", "vorstellungsgespraech"})
DAHEIM = re.compile(r"\b(bei\s+(?:mir|uns)|hier|zu\s*hause|daheim|vor\s+der\s+tuer)\b")
KEIN_ORT = re.compile(r"^(keine\s+ahnung|k\.?\s?a\.?|weiss\s+(?:ich\s+)?(?:es\s+)?nicht|"
                      r"ich\s+weiss\s+(?:es\s+)?nicht|egal|nichts|nirgends|nirgendwo|"
                      r"vergiss\s+es|abbrechen|abbruch|lass\s+(?:mal|es)|schon\s+gut|"
                      r"hat\s+sich\s+erledigt|spaeter|nicht\s+so\s+wichtig|doch\s+nicht|"
                      r"stop|stopp)\b")
NICHT_ERREICHBAR = ("Der Wetterdienst antwortet gerade nicht. Versuch es gleich noch einmal – "
                    "am Ort liegt es nicht.")
QUELLE_WETTER = "\n\nQuelle: [Open-Meteo](https://open-meteo.com)"
ORT_FRAGE = "Für welchen Ort soll ich nachsehen?"
ORT_BEISPIEL = " Schreib einfach den Namen, zum Beispiel „Berlin“."
WOCHENTAG_KURZ = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
WOCHENTAG_WORT = ("montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag")


def waehle(optionen: tuple[str, ...], schluessel: str) -> str:
    """Eine Formulierung je Frage -- abwechslungsreich, aber fuer dieselbe Frage immer gleich."""
    import hashlib

    nummer = int(hashlib.sha256(schluessel.encode("utf-8")).hexdigest()[:8], 16)
    return optionen[nummer % len(optionen)]


# 20.2.5: Welcher Tag gemeint ist. Vorher zeigte alles Unbekannte still das Wetter von heute:
# "gestern", "am 24. Dezember", "in zwei Wochen", "Samstagabend".
#: Der Tag ist vorbei -- die Vorhersage kennt ihn nicht.
VORBEI = -1
#: Der Tag liegt hinter der Vorhersage ("im Sommer", "nächstes Jahr").
WEIT_WEG = 999
VORBEI_TEXT = ("Vergangenes Wetter kenne ich leider nicht – nur das von heute und den nächsten "
               "sechs Tagen.")
VORBEI_TEXT_EN = "I don't know past weather – only today and the next six days."
_ZAHL_WORT = {"ein": 1, "eine": 1, "einem": 1, "einer": 1, "zwei": 2, "drei": 3, "vier": 4,
              "fuenf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11,
              "zwoelf": 12, "vierzehn": 14}
_ANZAHL = r"(\d{1,3}|" + "|".join(sorted(_ZAHL_WORT, key=len, reverse=True)) + ")"
_TAG_ODER = "|".join(WOCHENTAG_WORT)
_TEIL_ODER = "morgen|frueh|vormittag|mittag|nachmittag|abend|nacht"
_SPANNE_ODER = ("tag|tage|tagen|woche|wochen|monat|monate|monaten|jahr|jahre|jahren|wochenende|"
                "nacht|sommer|winter|fruehling|fruehjahr|herbst|" + _TAG_ODER)
_MONAT_ODER = "|".join(MONATE)
_VERGANGEN = re.compile(
    r"\b(?:vor)?gestern\b|\b(?:letzte|vorige|vergangene)[nrsm]?\s+"
    rf"(?:{_SPANNE_ODER}|{_MONAT_ODER})\b|"
    rf"\bvor\s+{_ANZAHL}\s+(?:tag|woche|monat|jahr)(?:en|e|n)?\b")
_TAGWORT = re.compile(
    rf"\bheute(?:\s+(?:{_TEIL_ODER}))?\b|\buebermorgen\b|"
    rf"\b(?:((?:ueber)?naechste|kommende)[nrsm]?\s+)?({_TAG_ODER})s?(?:\s*(?:{_TEIL_ODER}))?\b|"
    r"\bmorgen\b|\btomorrow\b")


def _genannte_tage(kern: str, heute: date) -> list[int]:
    """"heute und morgen", "von Freitag bis Sonntag", "Samstagabend" -- der Reihe nach."""
    tage: list[int] = []
    for treffer in _TAGWORT.finditer(kern):
        wort = treffer.group(0)
        if treffer.group(2):
            tag = (WOCHENTAG_WORT.index(treffer.group(2)) - heute.weekday()) % 7
            davor = treffer.group(1) or ""
            if davor and not tag:
                tag = 7
            tage.append(tag + (7 if davor.startswith("ueber") else 0))
        else:
            tage.append(0 if wort.startswith("heute") else 2 if wort == "uebermorgen" else 1)
    if not tage:
        return []
    if re.search(rf"\bbis\s+(?:zum\s+|naechsten\s+)?(?:{_TAG_ODER}|heute|morgen|uebermorgen)\b",
                 kern):
        ende = tage[-1]
        start = tage[0] if len(tage) > 1 else 0
        return list(range(start, (ende if ende >= start else ende + 7) + 1))
    if re.search(rf"\bab\s+(?:{_TAG_ODER}|heute|morgen|uebermorgen)\b", kern):
        return list(range(tage[0], max(7, tage[0] + 1)))
    return sorted(set(tage))


def _tag_im_kalender(kern: str, heute: date) -> int | None:
    """Ein Datum, ein Fest oder ein Monat in einer Wetterfrage -- als Abstand zu heute."""
    mit_punkt = re.sub(r"(?<![\d.])(\d{1,2}\.\d{1,2})(?=\s)", r"\1.", kern)
    datum = datum_aus(mit_punkt, heute)
    if datum:
        abstand = (datum - heute).days
        ohne_jahr = datum.year == heute.year and str(heute.year) not in kern
        # Ohne Jahr meint "am 3.2." den naechsten -- es sei denn, der Tag war erst neulich.
        return abstand if abstand >= 0 else WEIT_WEG if ohne_jahr and abstand < -60 else VORBEI
    if re.search(rf"(?<![\d.])\d{{1,2}}\.(?:\d{{1,2}}\.|\s*(?:{_MONAT_ODER})\b)", mit_punkt):
        return WEIT_WEG  # ein Datum, das es nicht gibt ("31.11.")
    nur_tag = re.search(r"\bam\s+(\d{1,2})(?:\.(?!\d)|$)", kern)
    if nur_tag and 1 <= int(nur_tag.group(1)) <= 31:
        for i in range(62):
            if (heute + timedelta(days=i)).day == int(nur_tag.group(1)):
                return i
    if re.search(r"\bweihnachten\b", kern) and heute.month == 12 and heute.day in (25, 26):
        return 0
    fest = _benannter_tag(kern, heute)
    if fest:
        return (fest[1] - heute).days if fest[1] >= heute else VORBEI
    jahr = jahr_aus(kern)
    if jahr and jahr != heute.year:
        return VORBEI if jahr < heute.year else WEIT_WEG
    monat = re.search(rf"\bim\s+({_MONAT_ODER})\b", kern)
    if monat and MONATE.index(monat.group(1)) + 1 != heute.month:
        return WEIT_WEG
    if re.search(r"\bim\s+(?:sommer|winter|herbst|fruehling|fruehjahr)\b|"
                 r"\b(?:naechste|kommende)[nrsm]?\s+(?:monat|jahr|sommer|winter|herbst|fruehling|"
                 r"fruehjahr)\b", kern):
        return WEIT_WEG
    return None


def tage_aus(kern: str, heute: date) -> list[int]:
    """Welche Tage gemeint sind: [0] heute, [1] morgen, Wochenende, Wochentag, naechste Tage.

    VORBEI heisst: ein vergangener Tag. Tage ab 7 liegen hinter der Vorhersage.
    """
    zurueck = _VERGANGEN.search(kern)
    if zurueck and (zurueck.group(0).startswith("vor ") or not re.search(
            r"\b(?:heute|morgen|uebermorgen|naechste\w?|kommende\w?)\b", kern)):
        return [VORBEI]
    if re.search(r"\buebernaechste[nrs]?\s+woche\b", kern):
        return list(range(14 - heute.weekday(), 21 - heute.weekday()))
    if re.search(r"\b(?:naechste|kommende)\s+woche\b", kern):
        # 16.4.5: "nächste Woche" zeigte vorher ab heute -- jetzt ab dem nächsten Montag.
        montag = 7 - heute.weekday()
        return list(range(montag, 7)) if montag < 7 else list(range(0, 7))
    # "Wetter in 10 Tagen" zeigte vorher stillschweigend heute (16.4.5).
    spaeter = re.search(rf"\bin\s+{_ANZAHL}\s+(tag|woche|monat|jahr)(?:en|e|n)?\b", kern)
    if spaeter:
        anzahl = _ZAHL_WORT.get(spaeter.group(1)) or int(spaeter.group(1))
        return [anzahl * {"tag": 1, "woche": 7, "monat": 30, "jahr": 365}[spaeter.group(2)]]
    reihe = re.search(rf"\b(?:naechsten|kommenden)\s+{_ANZAHL}\s+(tage|woche)n?\b", kern)
    if reihe:
        anzahl = _ZAHL_WORT.get(reihe.group(1)) or int(reihe.group(1))
        return list(range(0, min(7, max(1, anzahl)) if reihe.group(2) == "tage" else 7))
    if re.search(r"\b(naechsten\s+tagen?|diese\s+woche|ganze\s+woche|woche|7\s+tage)\b", kern):
        return list(range(0, 7))
    if "wochenende" in kern:
        naechstes = re.search(r"\b(ueber)?(?:naechste|kommende)[ns]?\s+wochenende", kern)
        if heute.weekday() == 6 and not naechstes:
            # 16.4.5: Am Sonntag ist noch Wochenende -- vorher kam der Samstag der neuen Woche.
            return [0]
        sa = (5 - heute.weekday()) % 7
        if naechstes and (not sa or naechstes.group(1)):
            sa += 7  # am Samstag ist "nächstes Wochenende" das der neuen Woche
        return [sa, sa + 1] if sa + 1 != 7 else [sa]
    abstand = _tag_im_kalender(kern, heute)
    if abstand is not None:
        return [abstand]
    return _genannte_tage(kern, heute) or [0]


def original(frage: str, gefaltet: str) -> str:
    """Die Schreibweise aus der Frage (mit Umlauten) fuer einen gefalteten Ausschnitt.

    Der Wetterdienst findet "München" sicher, "muenchen" nicht immer.
    """
    worte = re.findall(r"[^\s,;:?!]+", frage)
    gesucht = [w.strip(".") for w in gefaltet.split()]
    gefaltete = [falten(w).strip(".") for w in worte]
    for i in range(len(worte) - len(gesucht) + 1):
        if gesucht and gefaltete[i:i + len(gesucht)] == gesucht:
            teile = worte[i:i + len(gesucht)]
            teile[-1] = teile[-1].rstrip(".")
            return " ".join(teile)
    return gefaltet


#: 20.2.5: Zeitangaben gehoeren nicht zum Ort -- "in Köln am 24. Dezember um 15 Uhr".
_FESTE_ODER = ("weihnachten|heiligabend|silvester|neujahr|ostern|pfingsten|karfreitag|halloween|"
               "nikolaus|christi himmelfahrt|muttertag|rosenmontag")
_ZEIT_IM_ORT = re.compile(
    r"\b\d{4}-\d{1,2}-\d{1,2}\b|"
    r"\b(?:(?:am|vom|zum|bis|ab|den|der|dem|fuer|um|gegen)\s+)*"
    r"(?:\d{1,2}\.\d{1,2}(?:\.\d{2,4})?|"
    rf"\d{{1,2}}\s+(?:{_MONAT_ODER})(?:\s+\d{{4}})?|\d{{1,2}}(?:[:.]\d\d)?\s+uhr)\b|"
    r"\bam\s+\d{1,2}\b(?!\s*\S*\d)|"
    rf"\b(?:in|vor)\s+{_ANZAHL}\s+(?:tag|woche|monat|jahr|stunde)(?:en|e|n)?\b|"
    rf"\b(?:(?:in|fuer|von|an|am|bis|ab|zum|zu|ueber|im|die|den|der)\s+)*"
    rf"(?:(?:ueber)?naechste|kommende|letzte|vorige|vergangene|diese|ganze)[nrsm]?\s+"
    rf"(?:{_ANZAHL}\s+)?(?:{_SPANNE_ODER}|{_MONAT_ODER})\b|"
    rf"\b(?:(?:fuer|an|zu|ueber|von|bis|ab|zum|am)\s+)*(?:{_FESTE_ODER})\b|"
    rf"\b(?:(?:fuer|von|bis|ab|seit)\s+)*(?:vorgestern|gestern|heute|uebermorgen)"
    rf"(?:\s+(?:{_TEIL_ODER}))?\b|"
    rf"\b(?:(?:fuer|von|bis|ab|zum)\s+)*morgen(?:\s+(?:{_TEIL_ODER}))?\b|"
    rf"\b(?:(?:fuer|am|von|bis|ab|zum|den)\s+)*(?:wochenende|(?:{_TAG_ODER})s?"
    rf"(?:\s*(?:{_TEIL_ODER}))?)\b|"
    rf"\bim\s+(?:{_MONAT_ODER}|sommer|winter|herbst|fruehling|fruehjahr|moment|augenblick)\b|"
    r"\b(?:zur\s+zeit|zurzeit|momentan|die\s+woche)\b")
_ORT_TOKEN = re.compile(r"\d[\d.:\-]*\d|\d|[^\W\d_](?:[^\W\d_]|[.'’\-](?=[^\W\d_]))*\.?|"
                        r"[(),;:?!/&]")


class _Satz:
    """Die Woerter einer Frage: wie geschrieben, gefaltet und ob sie eine Zeitangabe sind."""

    def __init__(self, frage: str) -> None:
        self.worte = _ORT_TOKEN.findall(frage)
        self.kern = [falten(w) for w in self.worte]
        stellen, text = [], ""
        for wort in self.kern:
            stellen.append(len(text))
            text += wort + " "
        self.zeit = [False] * len(self.worte)
        for treffer in _ZEIT_IM_ORT.finditer(text):
            for i, stelle in enumerate(stellen):
                if treffer.start() <= stelle < treffer.end():
                    self.zeit[i] = True

    def wort(self, i: int) -> str:
        return self.kern[i] if 0 <= i < len(self.kern) and not self.zeit[i] else ""

    def gross(self, i: int) -> bool:
        wort = self.worte[i]
        return wort[0].isupper() or (len(wort) > 2 and wort[1] in "'’" and wort[2].isupper())

    def satzende(self, i: int) -> bool:
        """"Köln." endet, "St." nicht."""
        return self.worte[i].endswith(".") and len(self.worte[i]) > 4

    def teil(self, i: int, gross: bool, vorn: bool) -> bool:
        """Kann das Wort *i* zu einem Ortsnamen gehoeren?"""
        kern = self.wort(i)
        if not kern or not re.match(r"[a-z]|[^\W\d_]", kern):
            return False
        if vorn and self.gross(i) and kern not in NICHT_ORT and kern not in _WETTER_VORN:
            return True  # "in Laufen", "in Baden bei Wien"
        if kern in _KEIN_ORTSTEIL:
            return False
        return self.gross(i) or not gross


def _ort_lesen(satz: _Satz, i: int, *, vorn: bool = False) -> tuple[str, int]:
    """(Ortsname ab Wort *i*, Stelle dahinter) -- "" heisst: hier steht keiner."""
    if not satz.wort(i) or satz.wort(i) in NICHT_ORT or not satz.teil(i, False, vorn):
        return "", i
    gross = satz.gross(i)
    ende = i + 1
    while ende < len(satz.worte) and ende - i < 8 and not satz.satzende(ende - 1):
        kern = satz.wort(ende)
        if satz.worte[ende] == "(" and ende + 2 < len(satz.worte) and (
                satz.worte[ende + 2] == ")") and satz.teil(ende + 1, gross, True):
            ende += 3
            break
        if kern in _ORT_BINDE:
            naechstes = ende + 1
            while satz.wort(naechstes) in _ORT_ARTIKEL_WORT:
                naechstes += 1
            # "Frankfurt an der Oder": Hinter "an der" ist auch ein Fuellwort ein Name.
            if (naechstes < len(satz.worte) and satz.teil(naechstes, gross, True)
                    and satz.wort(naechstes) not in NICHT_ORT):
                ende = naechstes + 1
                continue
            break
        if not satz.teil(ende, gross, False) or kern in NICHT_ORT:
            break
        ende += 1
    name = " ".join(satz.worte[i:ende]).replace("( ", "(").replace(" )", ")")
    # "Washington D.C." behaelt den Punkt, "in Köln." nicht.
    return (name if "." in satz.worte[ende - 1][:-1] else name.rstrip(".")), ende


def _weitere_orte(satz: _Satz, orte: list[str], i: int) -> int:
    """", Berlin und Hamburg", "und in Köln" hinter einem Ort."""
    while i < len(satz.worte) and len(orte) < 4 and (
            satz.worte[i] == "," or satz.wort(i) in ("und", "oder", "sowie")):
        k = i + 1
        while k < len(satz.worte) and (satz.zeit[k] or satz.wort(k) in (
                "und", "oder", "sowie", "in", "im", "fuer", "auf", "an", "am")):
            k += 1
        if satz.wort(k) in _ORT_ARTIKEL_WORT:
            k += 1
        if k < len(satz.worte) and satz.gross(k) != orte[0][0].isupper():
            break  # "in Köln oder nicht"
        name, ende = _ort_lesen(satz, k)
        if not name:
            break
        if (falten(orte[-1]), falten(name)) in _ORT_MIT_UND:
            orte[-1] = f"{orte[-1]} und {name}"
        elif name not in orte:
            orte.append(name)
        i = ende
    return i


def orte_aus(frage: str) -> list[str]:
    """Die Orte einer Frage: "in Erkelenz und in Köln" -> ["Erkelenz", "Köln"] (hoechstens 3).

    20.2.5: Wort fuer Wort gelesen. Vorher wurde aus "Rothenburg ob der Tauber" ein Ort
    "rothenburg ob tauber", aus "auf Mallorca" "auf Mallorca" und aus "in Köln zeigen" "Köln
    zeigen"; mit Komma, Klammer oder Datum dahinter ("in Halle (Saale)", "in Köln am 24.12.")
    kam die Rueckfrage nach dem Ort, obwohl er dastand.
    """
    satz = _Satz(frage[:600])
    gefunden: list[tuple[int, list[str]]] = []
    i = 0
    while i < len(satz.worte):
        kern = satz.wort(i)
        von_gegend = kern in ("von", "um") and satz.wort(i - 1) in _ORT_GEGEND
        if not (kern in _ORT_VORN or von_gegend) or (kern == "fuer" and satz.wort(i - 1) == "was"):
            i += 1
            continue
        k = i + 1
        artikel = False
        if satz.wort(k) in _ORT_UNBESTIMMT:
            i += 1
            continue
        while satz.wort(k) in _ORT_ARTIKEL_WORT and not (
                satz.gross(k) and k + 1 < len(satz.worte) and satz.gross(k + 1)):
            artikel, k = True, k + 1
        if k + 1 < len(satz.worte) and satz.gross(k + 1) and (
                satz.wort(k) in _ORT_GEGEND or re.fullmatch(r"\d{4,5}", satz.wort(k))):
            k += 1  # "im Raum Köln", "in 50667 Köln"
        orte: list[str] = []
        name, ende = _ort_lesen(satz, k, vorn=kern in ("in", "for", "near") or von_gegend)
        if not name:
            i += 1
            continue
        orte.append(name)
        ende = _weitere_orte(satz, orte, ende)
        # Am sichersten ist "in" ohne Artikel; "für die Radtour in Köln" meint Köln.
        rang = (0 if kern == "in" or von_gegend else 2) + (1 if artikel else 0)
        gefunden.append((rang, orte))
        i = i + 1 if artikel else max(ende, i + 1)
    if gefunden:
        return min(gefunden, key=lambda g: g[0])[1][:3]
    return _ort_ohne_vorn(satz)


def _ort_ohne_vorn(satz: _Satz) -> list[str]:
    """16.3.0: Der Ort ohne "in" -- "Wetter Hamburg", "Hamburg Wetter", "Regen Berlin"."""
    stellen = [i for i in range(len(satz.worte)) if satz.wort(i) and re.match(r"\w", satz.wort(i))]
    for n, i in enumerate(stellen[:5]):
        if satz.wort(i) in _WETTER_VORN:
            stellen = stellen[n:]  # "Wie ist das Wetter Hamburg?", "aktuelles Wetter Bonn"
            break
        if satz.wort(i) not in _VOR_DEM_WETTER:
            break
    if len(stellen) < 2:
        return []
    if satz.wort(stellen[0]) in _WETTER_VORN:
        start, letzte = stellen[1], stellen[-1]
    elif satz.wort(stellen[-1]) in ("wetter", "weather"):
        start, letzte = stellen[0], stellen[-2]
    else:
        return []
    name, ende = _ort_lesen(satz, start)
    if not name:
        return []
    orte = [name]
    ende = _weitere_orte(satz, orte, ende)
    rest = [satz.wort(i) for i in stellen if ende <= i <= letzte]
    return orte[:3] if all(w in _KEIN_ORTSTEIL for w in rest) else []


def _liste(werte: Any, n: int) -> list[Any]:
    return list(werte)[:n] + [None] * max(0, n - len(werte)) if isinstance(werte, list) else (
        [None] * n)


def wetterdaten(ort: str, holen: Holen, heute: date | None = None) -> dict[str, Any] | str:
    """Vorhersage fuer sieben Tage. Returns: die Daten -- oder einen Satz, warum nicht."""
    geo = holen("https://geocoding-api.open-meteo.com/v1/search?count=1&language=de&name="
                + quote(ort))
    if not isinstance(geo, dict):
        return NICHT_ERREICHBAR
    treffer = geo.get("results") or []
    if not treffer:
        return (f"Hm, einen Ort namens „{ort}“ finde ich nicht. Magst du ihn anders schreiben, "
                "vielleicht mit dem Land dazu?")
    stelle = treffer[0] if isinstance(treffer, list) else None
    # Fremde Daten: ohne Zahlen fuer Breite und Laenge gibt es keine Vorhersage.
    if not isinstance(stelle, dict) or not all(
            isinstance(stelle.get(k), (int, float)) and not isinstance(stelle.get(k), bool)
            for k in ("latitude", "longitude")):
        return NICHT_ERREICHBAR
    daten = holen("https://api.open-meteo.com/v1/forecast?latitude={}&longitude={}&daily="
                  "weather_code,temperature_2m_max,temperature_2m_min,"
                  "apparent_temperature_max,apparent_temperature_min,"
                  "precipitation_probability_max,precipitation_sum,wind_speed_10m_max,"
                  "uv_index_max,sunrise,sunset&current=temperature_2m,apparent_temperature,"
                  "weather_code,wind_speed_10m&timezone=auto&forecast_days=7"
                  .format(stelle.get("latitude"), stelle.get("longitude")))
    if not isinstance(daten, dict) or not isinstance(daten.get("daily"), dict):
        return NICHT_ERREICHBAR
    t = daten["daily"]
    n = len(t.get("weather_code") or []) or 1
    spalten = {k: _liste(t.get(k), n) for k in (
        "time", "weather_code", "temperature_2m_max", "temperature_2m_min",
        "apparent_temperature_max", "apparent_temperature_min", "precipitation_probability_max",
        "precipitation_sum", "wind_speed_10m_max", "uv_index_max", "sunrise", "sunset")}
    for k, werte in spalten.items():
        if k not in ("time", "sunrise", "sunset"):
            # Was keine Zahl ist, gilt als fehlend -- sonst bricht "°C" an einem Text ab.
            spalten[k] = [w if isinstance(w, (int, float)) and not isinstance(w, bool) else None
                          for w in werte]
    tage = []
    for i in range(n):
        try:
            datum = (date.fromisoformat(str(spalten["time"][i])[:10]) if spalten["time"][i]
                     else (heute or date.today()).fromordinal((heute or date.today())
                                                              .toordinal() + i))
        except ValueError:
            datum = None
        tage.append({"datum": datum, "code": spalten["weather_code"][i],
                     "hoch": spalten["temperature_2m_max"][i],
                     "tief": spalten["temperature_2m_min"][i],
                     "gefuehlt_hoch": spalten["apparent_temperature_max"][i],
                     "gefuehlt_tief": spalten["apparent_temperature_min"][i],
                     "regen": spalten["precipitation_probability_max"][i],
                     "menge": spalten["precipitation_sum"][i],
                     "wind": spalten["wind_speed_10m_max"][i], "uv": spalten["uv_index_max"][i],
                     "auf": spalten["sunrise"][i], "unter": spalten["sunset"][i]})
    jetzt = daten.get("current")
    return {"name": str(stelle.get("name") or ort), "zone": str(stelle.get("timezone") or ""),
            "tage": tage, "jetzt": jetzt if isinstance(jetzt, dict) else {}}


#: 17.1.1: Laender, die im Deutschen einen Artikel brauchen ("in der Türkei", "in den USA").
_ORT_ARTIKEL = {
    **{n: "der" for n in ("Türkei", "Schweiz", "Slowakei", "Ukraine", "Mongolei",
                          "Dominikanische Republik", "Tschechische Republik",
                          "Zentralafrikanische Republik", "Elfenbeinküste")},
    **{n: "den" for n in ("USA", "Vereinigte Staaten", "Niederlande", "Philippinen",
                          "Malediven", "Seychellen", "Bahamas", "Komoren",
                          "Vereinigte Arabische Emirate", "Salomonen")},
    **{n: "dem" for n in ("Iran", "Irak", "Libanon", "Jemen", "Sudan", "Südsudan", "Kongo",
                          "Vatikan", "Niger", "Tschad", "Senegal", "Oman", "Kosovo")},
}
_ORT_DATIV = {"Dominikanische Republik": "Dominikanischen Republik",
              "Tschechische Republik": "Tschechischen Republik",
              "Zentralafrikanische Republik": "Zentralafrikanischen Republik",
              "Vereinigte Staaten": "Vereinigten Staaten",
              "Vereinigte Arabische Emirate": "Vereinigten Arabischen Emiraten"}


def _in_ort(name: str, *, fett: bool = False) -> str:
    """"in Berlin", "in der Türkei", "in den USA" -- *fett* setzt nur den Namen fett."""
    artikel = _ORT_ARTIKEL.get(name, "")
    wort = _ORT_DATIV.get(name, name)
    wort = f"**{wort}**" if fett else wort
    return f"in {artikel} {wort}" if artikel else f"in {wort}"


def _utc_text(stunden: float) -> str:
    """17.1.1: "9", "5:45", "5:30" -- ein Zeitunterschied zu UTC."""
    minuten = round(stunden * 60)
    ganz, rest = divmod(minuten, 60)
    return f"{ganz}:{rest:02d}" if rest else str(ganz)


def _stunden_text(stunden: float) -> str:
    """17.1.1: "8 Stunden", "1 Stunde", "4 Stunden und 45 Minuten" (ohne "4,8 Stunden")."""
    minuten = round(stunden * 60)
    ganz, rest = divmod(minuten, 60)
    teile = []
    if ganz:
        teile.append(f"{ganz} {'Stunde' if ganz == 1 else 'Stunden'}")
    if rest:
        teile.append(f"{rest} {'Minute' if rest == 1 else 'Minuten'}")
    return " und ".join(teile) or "0 Stunden"


def _monate_spaeter(tag: date, monate: int) -> date | None:
    """Derselbe Tag *monate* spaeter (am Monatsende der letzte Tag) -- None ausserhalb 1..9999."""
    index = tag.year * 12 + tag.month - 1 + monate
    jahr, monat = divmod(index, 12)
    if not 1 <= jahr <= 9999:
        return None
    return date(jahr, monat + 1, min(tag.day, calendar.monthrange(jahr, monat + 1)[1]))


def _tag_im_jahr(kern: str, heute: date) -> str:
    """17.1.1: "Welcher Tag ist der 100. Tag des Jahres?", "Der wievielte Tag ist heute?"."""
    treffer = re.search(r"\bder\s+(\d{1,3})\.\s+tag\s+(?:des|im)\s+jahr(?:es)?(?:\s+(\d{4}))?\b",
                        kern)
    if treffer and re.search(r"\b(?:welche[rs]?|was\s+fuer\s+ein|wann\s+ist|was\s+(?:ist|war))\b",
                             kern):
        jahr = int(treffer.group(2) or heute.year)
        nummer = int(treffer.group(1))
        laenge = 366 if calendar.isleap(jahr) else 365
        if not 1 <= jahr <= 9999 or not 1 <= nummer <= laenge:
            return f"Das Jahr {jahr} hat nur {laenge} Tage." if 1 <= jahr <= 9999 else ""
        tag = date(jahr, 1, 1) + timedelta(days=nummer - 1)
        zeitform = "war" if tag < heute else "ist"
        return (f"Der {nummer}. Tag des Jahres {jahr} {zeitform} **{WOCHENTAGE[tag.weekday()]}, "
                f"der {tag:%d.%m.%Y}**.")
    # 18.2.2: "Welcher Tag des Jahres ist heute?" nannte nur das Datum, und fuer ein Datum
    # ("Der wievielte Tag des Jahres ist der 31.12.2028?") gab es gar keine Antwort.
    frage_nach_nummer = re.search(r"\b(?:(?:der\s+)?wievielte[rn]?|welche[rs]?)\s+tag\s+"
                                  r"(?:des\s+jahres|im\s+jahr)\b", kern)
    gemeint = datum_aus(kern, heute) if frage_nach_nummer and not re.search(r"\bheute\b",
                                                                            kern) else None
    if gemeint is not None:
        laenge = 366 if calendar.isleap(gemeint.year) else 365
        nummer = gemeint.timetuple().tm_yday
        zeitform = "war" if gemeint < heute else "ist"
        return (f"Der {gemeint:%d.%m.%Y} {zeitform} der **{nummer}. Tag** des Jahres "
                f"{gemeint.year} (von {laenge}).")
    if frage_nach_nummer and (re.search(r"\bheute\b", kern) or not datum_aus(kern, heute)):
        nummer = heute.timetuple().tm_yday
        laenge = 366 if calendar.isleap(heute.year) else 365
        return (f"Heute ist der **{nummer}. Tag** des Jahres {heute.year}. Es bleiben noch "
                f"{laenge - nummer} Tage.")
    return ""


def _grad(wert: Any) -> str:
    return "?" if wert is None else schoen(float(wert), 0)


def _tagesname(tag: int, datum: date | None) -> str:
    if tag < 3:
        return ("Heute", "Morgen", "Übermorgen")[tag]
    if datum is None:
        return f"In {tag} Tagen"
    return f"{WOCHENTAGE[datum.weekday()]}, {datum:%d.%m.}"


def _einschaetzung(t: dict[str, Any]) -> str:
    """Ein Satz, wie sich der Tag anfuehlt -- wie man es einem Freund sagen wuerde."""
    hoch = t.get("hoch")
    regen = t.get("regen") or 0
    code = int(t.get("code") or 0)
    wind = t.get("wind") or 0
    if code >= 95:
        return "Bei Gewitter bleibst du am besten drinnen."
    if code in (66, 67) or (t.get("tief") is not None and t["tief"] <= 0 and regen >= 40):
        return "Pass auf, es kann glatt werden."
    if t.get("tief") is not None and t["tief"] <= 0:
        return "Morgens ist es frostig – auf Brücken und Gehwegen kann es glatt sein."
    if code >= 71 and code <= 86 and code not in (80, 81, 82):
        return "Schnee! Zieh dich warm an und plane mehr Zeit ein."
    if regen >= 70:
        return "Ziemlich nass – ein Schirm lohnt sich auf jeden Fall."
    if wind >= 50:
        return "Es wird stürmisch, halt deinen Hut fest."
    if hoch is not None and hoch >= 28:
        return "Richtig warm! Trink genug und denk an Sonnencreme."
    if hoch is not None and hoch >= 20 and regen < 30:
        return "Schönes Wetter, um rauszugehen."
    if hoch is not None and hoch <= 5:
        return "Ganz schön frisch, eine warme Jacke ist eine gute Idee."
    if regen >= 40:
        return "Ein paar Tropfen sind drin, also lieber einen Schirm einpacken."
    return "Ein ziemlich normaler Tag, nichts Besonderes zu beachten."


#: Wettercodes mit Schnee (WMO): leichter bis starker Schnee, Schneegriesel, Schneeschauer.
SCHNEE_CODES = frozenset({71, 73, 75, 77, 85, 86})


def _tageszeile(d: dict[str, Any], i: int) -> str:
    """"**Heute in Erkelenz:** leichter Regen, -1 bis 7 °C, Regenrisiko 39 %. Gerade ..."."""
    t = d["tage"][i]
    zeile = (f"**{_tagesname(i, t['datum'])} {_in_ort(d['name'])}:** "
             f"{WETTERCODES.get(int(t['code'] or 0), 'wechselhaft')}, "
             f"{_grad(t['tief'])} bis {_grad(t['hoch'])} °C")
    if t.get("regen") is not None:
        # Bei Schnee ist es kein Regen: die Zahl ist das Risiko fuer Niederschlag (16.4.5).
        wort = "Schneerisiko" if int(t["code"] or 0) in SCHNEE_CODES else "Regenrisiko"
        zeile += f", {wort} {t['regen']} %"
    zeile += "."
    jetzt = d["jetzt"]
    if i == 0 and jetzt.get("temperature_2m") is not None:
        zeile += f" Gerade sind es {_grad(jetzt['temperature_2m'])} °C"
        gefuehlt = jetzt.get("apparent_temperature")
        if gefuehlt is not None and abs(float(gefuehlt) - float(jetzt["temperature_2m"])) >= 2:
            zeile += f", gefühlt eher {_grad(gefuehlt)} °C"
        zeile += "."
    return zeile


def _heute_dort(daten: dict[str, Any], heute: date) -> date:
    """20.2.5: Der erste Tag der Vorhersage ist heute *am Ort*. Ist es dort schon morgen (Sydney am

    Nachmittag), zeigte "am Samstag" vorher den Sonntag.
    """
    datum = daten["tage"][0]["datum"]
    return datum if datum else heute


def wetter_mehrere(orte: list[str], kern: str, holen: Holen, heute: date) -> str:
    """Mehrere Orte nebeneinander: "Wetter in Erkelenz und in Köln"."""
    if tage_aus(kern, heute)[0] == VORBEI:
        return VORBEI_TEXT
    zeilen: list[str] = []
    waermster: tuple[float, str] | None = None
    for ort in orte:
        daten = wetterdaten(ort, holen, heute)
        if isinstance(daten, str):
            if daten == NICHT_ERREICHBAR:
                return daten
            zeilen.append(f"- {daten}")
            continue
        # 20.2.5: alle gefragten Tage -- "am Wochenende in Köln und Berlin" zeigte vorher nur
        # den Samstag, "diese Woche" nur heute.
        tage = [i for i in tage_aus(kern, _heute_dort(daten, heute)) if i < len(daten["tage"])]
        if not tage:
            return "So weit kann ich leider nicht vorausschauen – nur sieben Tage."
        zeilen.extend("- " + _tageszeile(daten, i) for i in tage)
        hoch = max((float(daten["tage"][i]["hoch"]) for i in tage
                    if daten["tage"][i].get("hoch") is not None), default=None)
        if hoch is not None and (waermster is None or hoch > waermster[0]):
            waermster = (hoch, str(daten["name"]))
    schluss = ""
    if waermster and len(orte) > 1 and sum(1 for z in zeilen if z.startswith("- **")) > 1:
        schluss = f"\n\nAm wärmsten wird es in **{waermster[1]}**."
    return "Gern, hier ist der Vergleich:\n\n" + "\n".join(zeilen) + schluss + QUELLE_WETTER


def wetter_text(d: dict[str, Any], tage: list[int], frage: str = "") -> str:
    name = d["name"]
    verfuegbar = [i for i in tage if i < len(d["tage"])]
    if not verfuegbar:
        return _zu_weit(name)
    if len(verfuegbar) == 1:
        i = verfuegbar[0]
        t = d["tage"][i]
        zeile = _tageszeile(d, i)
        tipp = _einschaetzung(t)
        ideen = ["Willst du wissen, was du am besten anziehst?"]
        ideen.append("Soll ich auch nach morgen schauen?" if i == 0 else
                     "Soll ich dir auch die nächsten Tage zeigen?")
        if (t.get("regen") or 0) < 40:
            ideen.append("Frag mich gern, ob du einen Schirm brauchst.")
        weiter = waehle(tuple(ideen), name + frage + str(i))
        # 17.1.1: "Wie windig wird es morgen?" und "Wie hoch ist der UV-Index?" bekamen vorher
        # das allgemeine Wetter, ohne Wind und UV -- obwohl beides in den Daten steht.
        zusatz = ""
        if re.search(r"\b(?:wind|windig|sturm|stuermisch|boeen|windstaerke)\b", frage) and (
                t.get("wind") is not None):
            wind = float(t["wind"])
            stufe = ("kaum Wind" if wind < 12 else "ein leichter Wind" if wind < 30 else
                     "ein frischer Wind" if wind < 50 else "ein starker Wind" if wind < 62 else
                     "stürmisch" if wind < 75 else "Sturm – pass draußen gut auf")
            zusatz += f" Der Wind weht bis zu **{_grad(wind)} km/h** – {stufe}."
        if re.search(r"\buv\b|\buv-(?:index|wert)\b", frage) and t.get("uv") is not None:
            uv = float(t["uv"])
            stufe = ("niedrig" if uv < 3 else "mittel" if uv < 6 else "hoch" if uv < 8 else
                     "sehr hoch" if uv < 11 else "extrem")
            schutz = " Sonnenschutz lohnt sich." if uv >= 3 else ""
            zusatz += f" Der UV-Index liegt bei **{schoen(uv, 1)}** ({stufe}).{schutz}"
        if zusatz:
            zeile += "\n\n" + zusatz.strip()
        vorn = waehle(("Ich hab für dich nachgesehen.", "Klar, hier ist das Wetter.",
                       "Gern, so sieht es aus.", "Hier kommt die Vorhersage."), name + frage)
        return f"{vorn}\n\n{zeile}\n\n{tipp} {weiter}{QUELLE_WETTER}"
    kopf = ("Das Wochenende" if len(verfuegbar) == 2 and d["tage"][verfuegbar[0]]["datum"] and
            d["tage"][verfuegbar[0]]["datum"].weekday() == 5 else
            "Die nächste Woche" if verfuegbar[0] > 0 and d["tage"][verfuegbar[0]]["datum"] and
            d["tage"][verfuegbar[0]]["datum"].weekday() == 0 and len(verfuegbar) >= 3 else
            "Die nächsten Tage")
    zeilen = [f"**{kopf} {_in_ort(name)}:**"]
    for i in verfuegbar:
        t = d["tage"][i]
        datum = t["datum"]
        tagname = ("heute" if i == 0 else "morgen" if i == 1 else
                   (f"{WOCHENTAG_KURZ[datum.weekday()]} {datum:%d.%m.}" if datum else f"Tag {i}"))
        regen = f", Regen {t['regen']} %" if t.get("regen") is not None else ""
        zeilen.append(f"- **{tagname}:** {WETTERCODES.get(int(t['code'] or 0), 'wechselhaft')}, "
                      f"{_grad(t['tief'])} bis {_grad(t['hoch'])} °C{regen}")
    trocken = [i for i in verfuegbar if (d["tage"][i].get("regen") or 0) < 30]
    if trocken and len(trocken) < len(verfuegbar):
        beste = max(trocken, key=lambda i: d["tage"][i].get("hoch") or -99)
        name_beste = _tagesname(beste, d["tage"][beste]["datum"])
        name_beste = name_beste.lower() if beste < 3 else name_beste
        zeilen.append(f"\nAm schönsten wird es wohl **{name_beste.rstrip('.')}**.")
    elif not trocken:
        zeilen.append("\nEs bleibt leider durchweg nass – Schirm griffbereit halten.")
    else:
        zeilen.append("\nSieht gut aus: Es bleibt überwiegend trocken.")
    return "\n".join(zeilen) + QUELLE_WETTER


def _zu_weit(name: str) -> str:
    return f"So weit kann ich für {name} leider nicht vorausschauen – nur sieben Tage."


def anziehen_text(d: dict[str, Any], tag: int) -> str:
    """Was man anzieht -- aus Temperatur (gefuehlt), Regen, Wind und Sonne."""
    if tag >= len(d["tage"]):
        # 20.2.5: "Brauche ich in zehn Tagen einen Schirm?" bekam vorher den Rat fuer heute.
        return _zu_weit(d["name"])
    t = d["tage"][tag]
    hoch = t.get("gefuehlt_hoch") if t.get("gefuehlt_hoch") is not None else t.get("hoch")
    tief = t.get("gefuehlt_tief") if t.get("gefuehlt_tief") is not None else t.get("tief")
    regen = t.get("regen") or 0
    wann = ("heute", "morgen", "übermorgen")[tag] if tag < 3 else _tagesname(tag, t["datum"])
    if hoch is None:
        return f"Für {d['name']} habe ich gerade keine Temperaturen. Versuch es gleich noch mal."
    if hoch >= 25:
        kleidung = "leichte Sachen: ein T-Shirt und eine kurze Hose oder ein luftiges Kleid"
    elif hoch >= 18:
        kleidung = "ein T-Shirt und für später eine dünne Jacke oder einen Pulli"
    elif hoch >= 12:
        kleidung = "eine lange Hose, einen Pulli und eine leichte Jacke"
    elif hoch >= 5:
        kleidung = "eine warme Jacke, einen Pulli und eine lange Hose"
    else:
        kleidung = "die dicke Winterjacke, dazu Mütze, Schal und Handschuhe"
    mitnehmen = []
    # 16.4.5: Bei Schnee hiess es vorher "Regenjacke oder Schirm" und "Regenrisiko".
    schnee = int(t.get("code") or 0) in SCHNEE_CODES
    risiko = "Schneerisiko" if schnee else "Regenrisiko"
    if schnee and regen >= 30:
        mitnehmen.append("warme, wasserfeste Schuhe")
    elif regen >= 50:
        mitnehmen.append("eine Regenjacke oder einen Schirm")
    elif regen >= 30:
        mitnehmen.append("sicherheitshalber einen kleinen Schirm")
    if (t.get("uv") or 0) >= 6:
        mitnehmen.append("Sonnenbrille und Sonnencreme")
    extra = ""
    if (t.get("wind") or 0) >= 40 and hoch < 18:
        extra += " Es wird windig, also lieber etwas Winddichtes."
    if tief is not None and hoch - tief >= 10:
        extra += " Am besten im Zwiebellook – morgens ist es deutlich kühler."
    if mitnehmen:
        extra = (" Nimm außerdem " + " und ".join(mitnehmen) + " mit." + extra)
    einstieg = waehle(("Ich würde sagen:", "Mein Tipp:", "So wärst du gut angezogen:"),
                      d["name"] + str(tag))
    return (f"{einstieg} Für {wann} {_in_ort(d['name'], fett=True)} zieh am besten {kleidung} "
            f"an.{extra}\n\n"
            f"Es werden {_grad(t.get('tief'))} bis {_grad(t.get('hoch'))} °C"
            + (f", gefühlt bis {_grad(t.get('gefuehlt_hoch'))} °C" if t.get("gefuehlt_hoch")
               is not None and t.get("gefuehlt_hoch") != t.get("hoch") else "")
            + f", {risiko} {regen} %." + QUELLE_WETTER)


def schirm_text(d: dict[str, Any], tag: int) -> str:
    if tag >= len(d["tage"]):
        # 20.2.5: "Brauche ich in zehn Tagen einen Schirm?" bekam vorher den Rat fuer heute.
        return _zu_weit(d["name"])
    t = d["tage"][tag]
    regen = t.get("regen")
    wann = ("heute", "morgen", "übermorgen")[tag] if tag < 3 else _tagesname(tag, t["datum"])
    if regen is None:
        return f"Für {d['name']} kenne ich das Regenrisiko gerade nicht." + QUELLE_WETTER
    menge = t.get("menge")
    mm = f" (etwa {schoen(float(menge), 1)} mm)" if menge else ""
    if int(t.get("code") or 0) in SCHNEE_CODES and regen >= 30:
        satz = (f"Es soll schneien (Schneerisiko {regen} %). Ein Schirm hilft da wenig – nimm "
                "lieber warme, wasserfeste Schuhe und eine Mütze.")
        return f"Für {wann} {_in_ort(d['name'], fett=True)}: {satz}" + QUELLE_WETTER
    if regen >= 60:
        satz = f"Ja, nimm auf jeden Fall einen Schirm mit. Das Regenrisiko liegt bei {regen} %{mm}."
    elif regen >= 30:
        satz = (f"Vielleicht. Das Regenrisiko liegt bei {regen} %{mm} – ein kleiner Schirm "
                "schadet nicht.")
    else:
        wort = "Schneerisiko" if int(t.get("code") or 0) in SCHNEE_CODES else "Regenrisiko"
        satz = (f"Eher nicht, den Schirm kannst du zu Hause lassen. Das {wort} liegt nur bei "
                f"{regen} %.")
    return f"Für {wann} {_in_ort(d['name'], fett=True)}: {satz}" + QUELLE_WETTER


def sonne_text(d: dict[str, Any], tag: int) -> str:
    if tag >= len(d["tage"]):
        # 20.2.5: "Brauche ich in zehn Tagen einen Schirm?" bekam vorher den Rat fuer heute.
        return _zu_weit(d["name"])
    t = d["tage"][tag]
    auf, unter = str(t.get("auf") or ""), str(t.get("unter") or "")
    if len(auf) < 16 or len(unter) < 16:
        return f"Die Zeiten für Sonnenauf- und -untergang in {d['name']} habe ich gerade nicht."
    wann = ("Heute", "Morgen", "Übermorgen")[tag] if tag < 3 else _tagesname(tag, t["datum"])
    try:
        a, u = datetime.fromisoformat(auf), datetime.fromisoformat(unter)
        dauer = u - a
        stunden, rest = divmod(int(dauer.total_seconds()) // 60, 60)
        laenge = f" Der Tag ist damit {stunden} Stunden und {rest} Minuten lang."
    except ValueError:
        laenge = ""
    return (f"{wann} geht die Sonne {_in_ort(d['name'], fett=True)} um **{auf[11:16]} Uhr** "
            f"auf und um "
            f"**{unter[11:16]} Uhr** unter.{laenge}" + QUELLE_WETTER)


# -- Wechselkurse -------------------------------------------------------------------------------

WAEHRUNGEN = {"euro": "EUR", "eur": "EUR", "€": "EUR", "dollar": "USD", "usd": "USD",
              "$": "USD", "pfund": "GBP", "gbp": "GBP", "franken": "CHF", "chf": "CHF",
              "yen": "JPY", "jpy": "JPY", "zloty": "PLN", "pln": "PLN", "krone": "SEK",
              "kronen": "SEK", "sek": "SEK", "dkk": "DKK", "nok": "NOK", "yuan": "CNY",
              "cny": "CNY", "lira": "TRY", "try": "TRY", "aud": "AUD", "cad": "CAD",
              # 16.4.5: englische und zusammengesetzte Namen
              "dollars": "USD", "pound": "GBP", "pounds": "GBP", "francs": "CHF",
              "franc": "CHF", "kronor": "SEK", "zlotys": "PLN", "euros": "EUR",
              # 20.2.5: alle Waehrungen, fuer die die Quelle einen Kurs hat.
              "nzd": "NZD", "sgd": "SGD", "hkd": "HKD", "czk": "CZK", "isk": "ISK", "huf": "HUF",
              "forint": "HUF", "krw": "KRW", "won": "KRW", "thb": "THB", "baht": "THB",
              "inr": "INR", "rupien": "INR", "rupie": "INR", "rupees": "INR", "rupee": "INR",
              "idr": "IDR", "rupiah": "IDR", "brl": "BRL", "real": "BRL", "reais": "BRL",
              "zar": "ZAR", "rand": "ZAR", "ils": "ILS", "schekel": "ILS", "ron": "RON",
              "leu": "RON", "lei": "RON", "myr": "MYR", "ringgit": "MYR", "mxn": "MXN",
              "peso": "MXN", "pesos": "MXN", "php": "PHP"}
#: Diese Woerter bedeuten meist etwas anderes -- als Waehrung zaehlen sie nur in "100 Rand in Euro".
_WAEHRUNG_UNKLAR = frozenset({"try", "real", "rand", "won", "leu", "lei", "ron"})
_WAEHRUNG_GATTUNG = (r"(dollars?|kronen?|kroner|kronor|krona|pfund|pounds?|franken|francs?|lira|"
                     r"rupien?|rupees?|pesos?|won|yen|yuan|zlotys?|forint|rand|reais|real|baht|"
                     r"schekel|lei|leu|ringgit|dinar|dirham|rubel|shilling|schilling)")
#: 20.2.5: Welches Land dazugehoert. "100 kanadische Dollar" rechnete vorher mit einem US-Dollar,
#: tschechische Kronen mit schwedischen, "100 türkische Lira" mit einer Lira.
_WAEHRUNG_LAND = {
    "dollar": {"us": "usd", "amerikanisch": "usd", "american": "usd", "kanadisch": "cad",
               "canadian": "cad", "australisch": "aud", "australian": "aud",
               "neuseelaendisch": "nzd", "neuseeland": "nzd", "zealand": "nzd",
               "singapur": "sgd", "singapore": "sgd", "singapurisch": "sgd", "hongkong": "hkd",
               "kong": "hkd"},
    "kron": {"schwedisch": "sek", "swedish": "sek", "daenisch": "dkk", "danish": "dkk",
             "norwegisch": "nok", "norwegian": "nok", "tschechisch": "czk", "czech": "czk",
             "islaendisch": "isk", "icelandic": "isk"},
    "pfund": {"britisch": "gbp", "british": "gbp", "englisch": "gbp", "english": "gbp"},
    "pound": {"british": "gbp", "english": "gbp"},
    "fran": {"schweiz": "chf", "swiss": "chf"}, "lira": {"tuerkisch": "try", "turkish": "try"},
    "rup": {"indisch": "inr", "indian": "inr"},
    "peso": {"mexikanisch": "mxn", "mexican": "mxn", "philippinisch": "php", "philippine": "php"},
    "won": {"suedkoreanisch": "krw", "koreanisch": "krw", "korean": "krw"},
    "yen": {"japanisch": "jpy", "japanese": "jpy"}, "yuan": {"chinesisch": "cny", "chinese": "cny"},
    "zloty": {"polnisch": "pln", "polish": "pln"}, "forint": {"ungarisch": "huf"},
    "rand": {"suedafrikanisch": "zar"}, "real": {"brasilianisch": "brl"},
    "reais": {"brasilianisch": "brl"}, "baht": {"thailaendisch": "thb", "thai": "thb"},
    "schekel": {"israelisch": "ils"}, "leu": {"rumaenisch": "ron"}, "lei": {"rumaenisch": "ron"},
    "ringgit": {"malaysisch": "myr"}}
_WAEHRUNG_MIT_LAND = re.compile(
    r"\b(?:(?:new|hong|south)\s+)?([a-z]+?)(isch|ish|ian)?(?:e[nrsm]?)?[\s\-]+" + _WAEHRUNG_GATTUNG
    + r"\b")


def _waehrung_mit_land(kern: str) -> tuple[str, str]:
    """(Text mit Kuerzel statt "kanadische Dollar", eine Waehrung ohne Kurs oder "")."""
    fremd: list[str] = []

    def ersetzen(treffer: re.Match[str]) -> str:
        stamm, endung, gattung = treffer.group(1), treffer.group(2) or "", treffer.group(3)
        laender = next((v for k, v in _WAEHRUNG_LAND.items() if gattung.startswith(k)), {})
        kuerzel = laender.get(stamm + endung) or laender.get(stamm)
        if kuerzel:
            return kuerzel
        if endung and gattung not in ("yen",):
            fremd.append(treffer.group(0))
        return treffer.group(0)

    return _WAEHRUNG_MIT_LAND.sub(ersetzen, kern), fremd[0] if fremd else ""


#: "1,5 Mio Euro": Mio, Millionen, Mrd, Tausend hinter der Zahl.
WAEHRUNG_MAL = {"tsd": 1e3, "tausend": 1e3, "k": 1e3, "mio": 1e6, "million": 1e6,
                "millionen": 1e6, "mrd": 1e9, "milliarde": 1e9, "milliarden": 1e9}
WAEHRUNG_SATZ = re.compile(rf"{ZAHL}?\s*([a-z€$]+)\s+(?:in|nach|zu|to)\s+([a-z€$]+)")


def waehrung(text: str, holen: Holen) -> str:
    kern, ohne_kurs = _waehrung_mit_land(falten(text).replace("€", " € ").replace("$", " $ "))
    # "1,5 Mio Euro" rechnete vorher mit einem Euro (16.4.5).
    mal = re.search(rf"{ZAHL}\s*({'|'.join(WAEHRUNG_MAL)})\b", kern)
    faktor = 1.0
    if mal:
        faktor = WAEHRUNG_MAL[mal.group(2)]
        kern = kern[:mal.start(2)] + kern[mal.end(2):]
    # "Wie viele Dollar bekomme ich für 200 Euro?", "200 Euro sind wie viel Dollar?"
    umgekehrt = re.search(rf"wie\s*viele?\s+([a-z€$]+)\s+(?:bekomme|kriege|gibt\s+es)\s+"
                          rf"(?:ich|man)?\s*(?:fuer|for)\s+{ZAHL}\s*([a-z€$]+)", kern)
    vorn = re.search(rf"{ZAHL}\s*([a-z€$]+)\s+(?:sind|ist|macht|machen)\s+wie\s*viele?\s+"
                     r"([a-z€$]+)", kern)
    # 16.4.5: "Wie viel Euro sind 1000 Yen?"
    frage_vorn = re.search(rf"wie\s*viele?\s+([a-z€$]+)\s+(?:sind|ist|macht|machen|ergeben)\s+"
                           rf"{ZAHL}\s*([a-z€$]+)", kern)
    if frage_vorn and not vorn and WAEHRUNGEN.get(frage_vorn.group(1)) and WAEHRUNGEN.get(
            frage_vorn.group(3)):
        vorn = re.search(rf"{ZAHL}\s*([a-z€$]+)\s+(?:in)\s+([a-z€$]+)",
                         f"{frage_vorn.group(2)} {frage_vorn.group(3)} in {frage_vorn.group(1)}")
    treffer = WAEHRUNG_SATZ.search(kern)
    von = nach = None
    betrag = 1.0
    if umgekehrt and WAEHRUNGEN.get(umgekehrt.group(1)) and WAEHRUNGEN.get(umgekehrt.group(3)):
        von, nach = WAEHRUNGEN[umgekehrt.group(3)], WAEHRUNGEN[umgekehrt.group(1)]
        betrag = zahl(umgekehrt.group(2))
    elif vorn and WAEHRUNGEN.get(vorn.group(2)) and WAEHRUNGEN.get(vorn.group(3)):
        von, nach = WAEHRUNGEN[vorn.group(2)], WAEHRUNGEN[vorn.group(3)]
        betrag = zahl(vorn.group(1))
    elif treffer:
        von, nach = WAEHRUNGEN.get(treffer.group(2)), WAEHRUNGEN.get(treffer.group(3))
        # 20.2.5: Steht noch ein Wort dazwischen ("100 alte Dollar"), zaehlt die Zahl trotzdem.
        davor = re.findall(ZAHL, kern[:treffer.start(2)])
        betrag = zahl(treffer.group(1) or davor[-1]) if treffer.group(1) or davor else 1.0
    betrag *= faktor
    kurs_frage = re.search(r"\b(kurs|wechselkurs)\b|\bwie\s+steht\s+(?:der|die|das)\b", kern)
    if (not von or not nach) and kurs_frage:
        # 16.3.0: Ohne "in": die genannten Waehrungen der Reihe nach, eine allein gegen Euro.
        genannt = list(dict.fromkeys(WAEHRUNGEN[w] for w in re.findall(r"[a-z€$]+", kern)
                                     if w in WAEHRUNGEN and w not in _WAEHRUNG_UNKLAR))
        if len(genannt) == 1:
            genannt = ["EUR", "USD"] if genannt[0] == "EUR" else ["EUR", genannt[0]]
        if len(genannt) >= 2:
            von, nach = genannt[0], genannt[1]
            betrag_text = re.search(r"-?\d[\d.,]*", kern)
            betrag = (zahl(betrag_text.group(0)) if betrag_text else 1.0) * faktor
    if ohne_kurs and (von or nach or kurs_frage):
        # 20.2.5: "100 ägyptische Pfund" wurde vorher mit britischen Pfund gerechnet.
        return (f"Für „{original(text, ohne_kurs)}“ habe ich leider keinen Kurs. Meine Quelle "
                "(die Europäische Zentralbank) nennt nur rund 30 Währungen.")
    if not von or not nach or von == nach:
        return ""
    daten = holen(f"https://api.frankfurter.app/latest?from={von}&to={nach}")
    # 16.1.6: Antwortet der Dienst anders als erwartet, kein Absturz.
    kurse = daten.get("rates") if isinstance(daten, dict) else None
    try:
        kurs = float(kurse.get(nach) or 0) if isinstance(kurse, dict) else 0.0
    except (TypeError, ValueError):
        kurs = 0.0
    if not math.isfinite(kurs) or kurs <= 0:
        return "Die Wechselkurse lassen sich gerade nicht abrufen."
    stand = str(daten.get("date", "") or "")[:20] if isinstance(daten, dict) else ""
    return (f"{schoen(betrag)} {von} {'ist' if betrag == 1 else 'sind'} "
            f"**{schoen(betrag * float(kurs))} {nach}** "
            f"(Kurs {schoen(float(kurs), 4)}, Stand {stand}).\n\nQuelle: Europäische Zentralbank "
            "über [Frankfurter](https://www.frankfurter.app)")


# -- Nachrichten --------------------------------------------------------------------------------

def nachrichten(holen: Holen) -> str:
    daten = holen("https://www.tagesschau.de/api2u/homepage/")
    alle = daten.get("news") if isinstance(daten, dict) else None
    meldungen = [m for m in (alle if isinstance(alle, list) else [])
                 if isinstance(m, dict) and m.get("title")][:5]
    if not meldungen:
        return "Die Nachrichten lassen sich gerade nicht abrufen."
    zeilen = ["**Die wichtigsten Nachrichten:**"]
    for m in meldungen:
        link = str(m.get("shareURL") or m.get("detailsweb") or "")
        titel = str(m["title"]).replace("[", "(").replace("]", ")")
        ziel = kontext.md_url(link)
        zeilen.append(f"- [{titel}]({ziel})" if ziel else f"- {titel}")
    return "\n".join(zeilen) + "\n\nQuelle: [tagesschau.de](https://www.tagesschau.de)"


# -- Nachrichten schreiben (1.1.0) --------------------------------------------------------------

#: Was die Themenmarken in einem Satz heissen ("Im Mittelpunkt steht ...").
_THEMA_WORT = {
    "de": {"ukraine": "die Lage in der Ukraine", "nahost": "die Lage im Nahen Osten",
           "usa": "die USA", "bund": "die Bundespolitik", "klima": "das Klima",
           "wetter": "das Wetter", "sport": "der Sport", "wirtschaft": "die Wirtschaft",
           "gesundheit": "die Gesundheit", "china": "China"},
    "en": {"ukraine": "the situation in Ukraine", "nahost": "the Middle East",
           "usa": "the USA", "bund": "German politics", "klima": "the climate",
           "wetter": "the weather", "sport": "sport", "wirtschaft": "the economy",
           "gesundheit": "health", "china": "China"},
}
_NEWS_THEMA = re.compile(
    # 20.2.5: "\b" -- sonst steckte "Lage zu" in "Beilage zu Lachs" und "Anlage zur Steuer".
    r"\b(?:nachrichten|news|meldungen|schlagzeilen|neuigkeiten|neues|aktuelles|infos?|lage)\s+"
    r"(?:zu|zum|zur|ueber|von|aus|in|rund\s+um|bei)\s+(?:dem\s+|der\s+|den\s+|die\s+|das\s+)?"
    r"(.+)$"
    r"|\bwas\s+ist\s+(?:heute\s+|gerade\s+|aktuell\s+|eigentlich\s+)?(?:in|bei|mit|um)\s+"
    r"(?:dem\s+|der\s+|den\s+|die\s+|das\s+)?(.+?)\s+passiert$"
    r"|\b(?:latest\s+)?(?:news|headlines)\s+(?:about|on|from|in|for)\s+(?:the\s+)?(.+)$"
    r"|what'?s\s+(?:the\s+)?(?:latest|new|news)\s+(?:about|on|in|with)\s+(?:the\s+)?(.+)$")
_NEWS_ALLGEMEIN = frozenset({"welt", "der welt", "heute", "aktuell", "jetzt", "gerade",
                             "dieser woche", "the world", "today", "now"})
_FRAGEWOERTER = frozenset({"der", "die", "das", "den", "dem", "und", "oder", "the", "and", "for",
                           "von", "vom", "mit", "ueber", "about"})


#: 20.2.4: "Wie lösche ich Nachrichten auf WhatsApp?", "Wann läuft die Tagesschau?" wollen keinen
#: Nachrichtenueberblick.
_KEINE_NEWS = re.compile(
    r"\b(?:(?:loesch|schick|verschick|empfang|empfaeng|moderier|stummschalt|blockier|archivier|"
    r"wiederherstell|weiterleit|markier)\w*|versenden|senden|sendezeit|sprecher\w*|delete|send|"
    r"forward)\b|\bnachrichten?\s+(?:\w+\s+)?(?:auf|bei|ueber|per|in|mit)\s+(?:whatsapp|signal|"
    r"telegram|instagram|snapchat|sms|messenger)\b|"
    r"^wann\s+(?:laeuft|laufen|kommt|kommen|beginnt|beginnen|faengt)\b|^wer\s+(?:liest|spricht|"
    r"moderiert|macht)\b|^wie\s+lange\s+(?:dauert|geht|laeuft)\b|"
    r"^(?:was|wer)\s+(?:ist|sind|bedeutet)\s+(?:die|eine|der)?\s*(?:tagesschau|nachricht|"
    r"schlagzeilen?)$|"
    # 20.2.5: "Was sind Fake News?", "Wem gehört Fox News?", "What is news?" bekamen vorher den
    # Ueberblick ueber die Nachrichten.
    r"\bfake[\s-]*news\b|\bfox\s+news\b|"
    r"^(?:wem|wen|warum|wieso|weshalb|woher|wozu|who|why)\b|"
    r"^(?:was|what)\s+(?:ist|sind|macht|bedeutet|bedeuten|is|are|makes)\s+(?:gute\s+|schlechte\s+|"
    r"good\s+|a\s+|an\s+)?(?:nachrichten?|neuigkeiten|news|headlines?)$|"
    r"^(?:ist|sind|is|are)\s+(?!there\b).*\b(?:serioes|vertrauenswuerdig|reliable|biased|echt|real|"
    r"wichtig|important)\b")
#: Nachrichten von frueher hat keine der Quellen.
_NEWS_FRUEHER = re.compile(
    r"\bvorgestern\b|\b(?:letzte[nsrm]?|vorige[nsrm]?|vergangene[nsrm]?)\s+(?:monat\w*|jahr\w*|"
    r"sommer|winter|fruehling|herbst|" + "|".join(MONATE) + r")\b|"
    r"\bvor\s+\S+\s+(?:monat|jahr)\w*\b|\blast\s+(?:month|year|summer|winter)\b|"
    r"\b\w+\s+(?:months?|years?)\s+ago\b")


def nachrichten_thema(kern: str) -> str:
    """Das Thema aus "Nachrichten zur Ukraine" / "Was ist in Gaza passiert?" -- sonst leer."""
    treffer = _NEWS_THEMA.search(kern)
    if not treffer:
        return ""
    thema = next((g for g in treffer.groups() if g), "").strip(" .,!?")
    if thema in _NEWS_ALLGEMEIN or len(thema) < 3 or len(thema) > 60:
        return ""
    return thema


def _vor(datum: str, jetzt: datetime, englisch: bool) -> str:
    try:
        zeit_ = datetime.fromisoformat(datum)
    except ValueError:
        return ""
    if zeit_.tzinfo is None:
        return ""
    minuten = int((jetzt.astimezone(zeit_.tzinfo) - zeit_).total_seconds() // 60)
    if minuten < 0:
        return ""
    if minuten < 60:
        return f"{max(1, minuten)} min ago" if englisch else f"vor {max(1, minuten)} Min."
    stunden = minuten // 60
    if stunden < 48:
        return f"{stunden} h ago" if englisch else f"vor {stunden} Std."
    return f"{stunden // 24} d ago" if englisch else f"vor {stunden // 24} Tagen"


def _md(text: str) -> str:
    return str(text).replace("[", "(").replace("]", ")")


def _passt_zum_thema(meldung: dict[str, Any], thema: str) -> bool:
    """Jedes Wort des Themas kommt (als Wortanfang) in Titel oder Anriss vor."""
    text = " " + falten(f"{meldung.get('titel', '')} {meldung.get('anriss', '')}") + " "
    woerter = [w for w in falten(thema).split() if len(w) >= 3 and w not in _FRAGEWOERTER]
    # 20.2.5: Kurze Woerter nur als Wortanfang -- "USA" passte vorher auf "zusammen", "Rom" auf
    # "Strompreise" und "Iran" auf "Tirana".
    return bool(woerter) and all(re.search(
        ("(?<![a-z])" if len(w) <= 5 else "") + re.escape(w[:6]) + (
            "(?![a-z])" if len(w) <= 3 else ""), text) for w in woerter)


def _meldungszeile(m: dict[str, Any], jetzt: datetime, englisch: bool, nummer: int = 0) -> str:
    link = str(m.get("link") or "")
    titel = _md(m.get("titel") or "")
    kopf = f"[{titel}]({kontext.md_url(link)})" if link.startswith("https://") else titel
    wann = _vor(str(m.get("datum") or ""), jetzt, englisch)
    quelle = f"{m.get('quelle_name', '')}" + (f", {wann}" if wann else "")
    anriss = str(m.get("anriss") or "").strip()
    from aquaticy import schreiber

    # 1.2.0: nummeriert -- so laesst sich nachfragen ("Mehr zu Nummer 2").
    zeile = f"{nummer}. **{kopf}** ({quelle})" if nummer else f"- **{kopf}** ({quelle})"
    if anriss and not anriss.lower().startswith(str(m.get("titel") or "")[:25].lower()):
        zeile += " – " + _md(schreiber.kuerzen(anriss, 190))
    return zeile


def schreibe_nachrichten(ergebnis: dict[str, Any], sprache: str = "de", thema: str = "",
                         jetzt: datetime | None = None, ab: int = 0) -> str:
    """Ein Nachrichtenueberblick aus den Meldungen -- geschrieben ohne Sprachmodell.

    Ohne *thema*: die wichtigsten Meldungen (die Liste ist schon nach Wichtigkeit geordnet)
    mit einem Einleitungssatz zum haeufigsten Thema. Mit *thema*: nur passende Meldungen,
    dazu "Kurz gesagt" aus ihren Anrissen. Die Quellen stehen am Ende.
    """
    from aquaticy import nachrichten, schreiber
    from aquaticy import zeit as zeit_mod

    englisch = sprache == "en"
    jetzt = jetzt or zeit_mod.jetzt()
    alle = [m for m in ergebnis.get("meldungen", []) if isinstance(m, dict) and m.get("titel")]
    if not alle:
        return ("The news can't be loaded right now." if englisch
                else "Die Nachrichten lassen sich gerade nicht abrufen.")
    stand = jetzt.strftime("%d.%m., %H:%M")
    if thema:
        passend = [m for m in alle if _passt_zum_thema(m, thema)]
        if not passend:
            return (f"I found no current story about “{thema}”. Try another word, or ask for "
                    "the latest news in general." if englisch else
                    f"Zu „{thema}“ habe ich gerade keine Meldung gefunden. Probier ein anderes "
                    "Wort oder frag nach den Nachrichten allgemein.")
        zeigen = passend[ab:ab + 5]
        if not zeigen:
            return ("That's all I have on this topic right now." if englisch
                    else "Mehr habe ich zu diesem Thema gerade nicht.")
        kurz = schreiber.zusammenfassung(" ".join(str(m.get("anriss") or "") for m in zeigen),
                                         anzahl=2, frage=thema)
        zahl_en = f"{len(passend)} {'story' if len(passend) == 1 else 'stories'}"
        zahl_de = f"{len(passend)} {'Meldung' if len(passend) == 1 else 'Meldungen'}"
        kopf = (f"**Latest on “{thema}”** ({zahl_en}, as of {stand}):" if englisch
                else f"**Aktuelles zu „{thema}“** ({zahl_de}, Stand {stand} Uhr):")
        teile = [kopf]
        if kurz and not ab:
            teile.append(("**In short:** " if englisch else "**Kurz gesagt:** ") + kurz)
    else:
        zeigen = alle[ab:ab + 6]
        if not zeigen:
            return ("That's all the news I have for now." if englisch
                    else "Mehr Meldungen habe ich gerade nicht.")
        if ab:
            kopf = (f"**More news** (stories {ab + 1}–{ab + len(zeigen)}):" if englisch
                    else f"**Weitere Nachrichten** (Meldungen {ab + 1}–{ab + len(zeigen)}):")
        else:
            kopf = (f"**Top news** (as of {stand}):" if englisch
                    else f"**Die wichtigsten Nachrichten** (Stand {stand} Uhr):")
        teile = [kopf]
        marken: dict[str, int] = {}
        for m in (alle[:20] if not ab else []):
            for marke in nachrichten._themen(str(m.get("titel", "")), str(m.get("anriss", "")))[0]:
                marken[marke] = marken.get(marke, 0) + 1
        if marken:
            marke, zahl = max(marken.items(), key=lambda e: (e[1], e[0]))
            wort = _THEMA_WORT["en" if englisch else "de"].get(marke)
            if wort and zahl >= 3:
                teile.append(f"Much of today's news is about {wort}: {zahl} reports." if englisch
                              else f"Im Mittelpunkt steht heute {wort}: {zahl} Meldungen "
                                   "berichten darüber.")
    teile.append("\n".join(_meldungszeile(m, jetzt, englisch, ab + i)
                           for i, m in enumerate(zeigen, 1)))
    namen = list(dict.fromkeys(str(m.get("quelle_name") or "") for m in zeigen))
    beispiel = ab + min(2, len(zeigen))  # 20.2.5: eine Nummer, die es in der Liste gibt
    teile.append(("Sources: " if englisch else "Quellen: ") + ", ".join(n for n in namen if n)
                 + (" · " + (f"Say “More on number {beispiel}” and I'll summarise that article in "
                             "detail. “More news” shows the next ones."
                             if englisch else f"Sag „Mehr zu Nummer {beispiel}“, dann fasse ich "
                             "den Artikel genauer zusammen. „Mehr Nachrichten“ zeigt die "
                             "nächsten.")))
    return "\n\n".join(teile)


_LINK = re.compile(r"https://[^\s)\]»“”\"<>]+")
_ZUSAMMEN = re.compile(r"zusammen|summar|tl;?dr|kurzfass", re.IGNORECASE)
_IN_ANFUEHRUNG = re.compile(r"[„\"“](.+?)[“\"”]")


def meldung_zusammenfassen(frage: str, sprache: str = "de",
                           seite: Callable[[str], tuple[str, str]] | None = None) -> str:
    """"Fasse diese Nachricht zusammen ... (Quelle, https://...)" -- der Tipp auf eine Karte.

    Nur Links auf den Hosts der festen Nachrichtenquellen werden gelesen (nie eine andere
    Adresse aus der Frage). Der Text wird geladen, die wichtigsten Saetze werden gewaehlt und
    mit der Quelle gezeigt. Laesst sich der Artikel nicht laden (viele Zeitungen sperren ihn),
    steht der Anriss da -- und der Hinweis, dass er nicht geladen wurde.
    """
    if not _ZUSAMMEN.search(frage):
        return ""
    treffer = _LINK.search(frage)
    if not treffer:
        return ""
    link = treffer.group(0).rstrip(".,;:!?")
    from aquaticy import nachrichten, schreiber

    quelle = nachrichten.quelle_zu_link(link)
    if not quelle:
        return ""
    englisch = sprache == "en"
    namen = nachrichten.NAMEN[quelle]
    gemerkt = nachrichten.finden_link(link) or {}
    in_frage = _IN_ANFUEHRUNG.search(frage)
    titel = str(gemerkt.get("titel") or (in_frage.group(1) if in_frage else "")).strip()
    lesen = seite or (lambda url: schreiber.seite_lesen(
        url, hosts=nachrichten.LINK_HOSTS[quelle]))
    seiten_titel, text = lesen(link)
    titel = titel or seiten_titel or namen
    ziel = kontext.md_url(link)
    kopf = f"**[{_md(titel)}]({ziel})** ({namen})"
    fuss = (f"\n\nSource: [{namen}]({ziel})\n\n*Written by Aquaticy Standard: the sentences "
            "come from the article and were chosen without a language model.*" if englisch
            else f"\n\nQuelle: [{namen}]({ziel})\n\n*Geschrieben von Aquaticy Standard: Die "
                 "Sätze stammen aus dem Artikel und wurden ohne Sprachmodell ausgewählt.*")
    anriss = str(gemerkt.get("anriss") or "").strip()
    # 1.4.2: Auch ein kurzer Text (nur Vorspann oder Beschreibung der Seite) reicht zusammen mit
    # dem Anriss fuer eine Zusammenfassung -- vorher hiess es dann "konnte ich nicht laden".
    quelle_text = text if len(text) >= 400 else (
        f"{anriss} {text}".strip() if len(f"{anriss} {text}") >= 220 and len(text) >= 120
        else "")
    kern = _md(schreiber.zusammenfassung(quelle_text, anzahl=4, frage=titel)) if quelle_text else ""
    angebot = ("\n\nSay “Explain it more simply” or “What do other sources say?”." if englisch
               else "\n\nSag „Erklär das einfacher“ oder „Was sagen andere Quellen dazu?“.")
    if kern:
        return f"{kopf}\n\n{kern}{angebot}{fuss}"
    nicht = ("I couldn't load the full article right now (many newspapers block it). "
             if englisch else "Den ganzen Artikel konnte ich gerade nicht laden (viele Zeitungen "
                              "sperren ihn). ")
    # 1.4.2: Gesperrt -- dann wenigstens, was andere feste Quellen zur selben Geschichte melden.
    andere = [m for m in _verwandte({"meldungen": nachrichten.zwischengespeichert()}, titel, link)
              if str(m.get("link") or "").startswith("https://")
              and m.get("quelle_name") != namen]
    auch = ""
    if andere:
        auch = ("\n\n**Other sources on this:**\n" if englisch
                else "\n\n**Dazu berichten auch:**\n") + "\n".join(
            f"- [{_md(m['titel'])}]({kontext.md_url(m['link'])}) ({_md(m.get('quelle_name', ''))})"
            + (f" – {_md(schreiber.kuerzen(str(m.get('anriss') or ''), 160))}"
               if m.get("anriss") else "") for m in andere)
    if anriss:
        steht = "The story says" if englisch else "In der Meldung steht"
        return f"{kopf}\n\n{nicht}{steht}: {_md(anriss)}{auch}{angebot}{fuss}"
    hin = "Open the link to read it." if englisch else "Der Link führt hin."
    return f"{kopf}\n\n{nicht}{hin}{auch}{fuss}"


def _verwandte(ergebnis: dict[str, Any] | None, titel: str, link: str) -> list[dict[str, Any]]:
    """Bis zu drei andere Meldungen zum selben Thema (gleiche Themenmarke oder Woerter)."""
    if not ergebnis:
        return []
    from aquaticy import nachrichten

    alle = [m for m in ergebnis.get("meldungen", []) if isinstance(m, dict) and m.get("titel")]
    eigen = next((m for m in alle if m.get("link") == link), {"titel": titel, "anriss": ""})
    marken = set(nachrichten._themen(str(eigen.get("titel", "")), str(eigen.get("anriss", "")))[0])
    stamm = {w[:6] for w in re.findall(r"[a-z]{5,}", falten(titel)) if w not in _FRAGEWOERTER}
    treffer = []
    for m in alle:
        if m.get("link") == link or m.get("titel") == titel:
            continue
        stamm_m = {w[:6] for w in re.findall(r"[a-z]{5,}", falten(str(m.get("titel", ""))))}
        marken_m = set(nachrichten._themen(str(m.get("titel", "")), str(m.get("anriss", "")))[0])
        if len(stamm & stamm_m) >= 2 or (marken & marken_m and len(stamm & stamm_m) >= 1):
            treffer.append(m)
    return treffer[:3]


def meldung_vertiefen(punkt: dict[str, Any], sprache: str = "de",
                      seite: Callable[[str], tuple[str, str]] | None = None,
                      ergebnis: dict[str, Any] | None = None, jetzt: datetime | None = None,
                      geraten: bool = False, schon: str = "") -> str:
    """"Mehr zu Nummer 2": der Artikel genauer -- Kernaussage, Einzelheiten, passende Meldungen.

    Der Artikel wird nur auf dem Host seiner Quelle gelesen (ohne Weiterleitung). Laesst er sich
    nicht laden, steht der Anriss da, mit dem Hinweis -- und ein Weg zum Weiterlesen.
    """
    from aquaticy import nachrichten, schreiber

    englisch = sprache == "en"
    link = str(punkt.get("link") or "")
    quelle = nachrichten.quelle_zu_link(link)
    if not quelle:
        return ("I can only read the news sources I know." if englisch
                else "Ich kann nur die Nachrichtenquellen lesen, die ich kenne.")
    namen = nachrichten.NAMEN[quelle]
    gemerkt = nachrichten.finden_link(link) or next(
        (m for m in (ergebnis or {}).get("meldungen", [])
         if isinstance(m, dict) and m.get("link") == link), {})
    titel = str(gemerkt.get("titel") or punkt.get("titel") or namen)
    lesen = seite or (lambda url: schreiber.seite_lesen(
        url, hosts=nachrichten.LINK_HOSTS[quelle]))
    _, text = lesen(link)
    saetze = []
    if len(text) >= 400:
        saetze = [x for x in schreiber.kernsaetze(text, anzahl=7, frage=titel, max_zeichen=2000)
                  if x[:50] not in schon]
    teile = [f"**[{_md(titel)}]({kontext.md_url(link)})** ({namen})"]
    if geraten:
        teile.append("I'm taking the first story. For another one, say “More on number 3”."
                     if englisch else "Ich nehme die erste Meldung. Zu einer anderen sag „Mehr "
                     "zu Nummer 3“.")
    if saetze:
        teile.append(("**In short:** " if englisch else "**Kurz gesagt:** ") + _md(saetze[0]))
        if saetze[1:]:
            teile.append(("**The details:**\n" if englisch else "**Die Einzelheiten:**\n")
                         + "\n".join(f"- {_md(x)}" for x in saetze[1:]))
    elif schon and len(text) >= 400:
        teile.append("That's all I can pick from the article." if englisch
                     else "Mehr kann ich dem Artikel nicht entnehmen.")
    else:
        anriss = str(gemerkt.get("anriss") or "").strip()
        nicht = ("I couldn't load the full article right now (many newspapers block it). "
                 if englisch else "Den ganzen Artikel konnte ich gerade nicht laden (viele "
                                  "Zeitungen sperren ihn). ")
        if anriss:
            teile.append(nicht + ("The story says: " if englisch else "In der Meldung steht: ")
                         + _md(anriss))
        else:
            teile.append(nicht + ("Open the link to read it." if englisch
                                  else "Der Link führt zum Artikel."))
    verwandt = _verwandte(ergebnis, titel, link)
    if verwandt:
        teile.append(("**Related:**\n" if englisch else "**Dazu passt:**\n") + "\n".join(
            f"- [{_md(m['titel'])}]({kontext.md_url(m['link'])}) ({m.get('quelle_name', '')})"
            for m in verwandt if str(m.get("link") or "").startswith("https://")))
    ziel = kontext.md_url(link)
    teile.append(f"Source: [{namen}]({ziel})" if englisch else f"Quelle: [{namen}]({ziel})")
    teile.append("*Written by Aquaticy: the sentences come from the article and were chosen "
                 "without a language model.*" if englisch else
                 "*Geschrieben von Aquaticy: Die Sätze stammen aus dem Artikel und wurden ohne "
                 "Sprachmodell ausgewählt.*")
    return "\n\n".join(teile)


# -- Wissen (Wikipedia) -------------------------------------------------------------------------

WISSEN_VORN = re.compile(
    r"^(?:und\s+)?(?:wer|was)\s+(?:ist|sind|war|waren)\s+|^erzaehl\s+(?:mir\s+)?(?:etwas\s+|wa"
    r"s\s+)?"
    r"(?:ueber|von)\s+|^was\s+weisst\s+du\s+(?:ueber|von)\s+|^erklaer(?:e)?\s+(?:mir\s+)?|"
    r"^was\s+bedeutet\s+|^was\s+versteht\s+man\s+unter\s+|^(?:who|what)\s+(?:is|are|was)\s+|"
    # 16.4.5: weitere uebliche Formen
    r"^was\s+heisst\s+|^kennst\s+du\s+|^(?:infos?|informationen)\s+(?:zu|ueber)\s+|"
    r"^tell\s+me\s+about\s+")
ARTIKEL = re.compile(r"^(?:der|die|das|ein|eine|einen|den|dem|des|the|a|an)\s+")


#: 16.3.0: Wissensfragen, deren Thema in der Mitte steht.
WISSEN_FRAGEN = (
    re.compile(r"^wie\s+(?:hoch|lang|gross|alt|tief|breit|schwer|weit\s+weg)\s+(?:ist|sind|war)\s+"
               r"(?!es\b|das\s+wetter\b)(.+)$"),
    re.compile(r"^wie\s*viele\s+einwohner\s+(?:hat|haben|hatte)\s+(.+)$"),
    re.compile(r"^wo\s+(?:liegt|liegen|befindet\s+sich)\s+(.+)$"),
    re.compile(r"^wann\s+(?:wurde|wurden|ist|war)\s+(.+?)\s+(?:gegruendet|geboren|gebaut|erfunden|"
               r"gestorben|entdeckt|erbaut|eroeffnet|errichtet)$"),
    re.compile(r"^wer\s+hat\s+(.+?)\s+(?:erfunden|entdeckt|gebaut|gegruendet|geschrieben|gemalt|"
               r"komponiert|entwickelt|erbaut)$"),
    re.compile(r"^(?:wikipedia|wiki)\s+(?:zu\s+|ueber\s+)?(.+)$"),
    # 16.4.5: "Wer erfand das Telefon?", "Wann lebte Kleopatra?", "Wie alt wurde Einstein?",
    # "Weißt du, was ein Okapi ist?", "Was macht ein Notar?", "Wie funktioniert ein Kühlschrank?"
    re.compile(r"^wer\s+(?:erfand|entdeckte|gruendete|schrieb|malte|komponierte|baute|"
               r"entwickelte)\s+(.+)$"),
    re.compile(r"^wann\s+(?:lebte|lebten|starb|regierte)\s+(.+)$"),
    re.compile(r"^wie\s+alt\s+wurde\s+(.+)$"),
    re.compile(r"^weisst\s+du,?\s+(?:was|wer)\s+(.+?)\s+(?:ist|sind|war|waren)$"),
    re.compile(r"^was\s+macht\s+(?:ein|eine)\s+(.+)$"),
    re.compile(r"^wie\s+funktionier(?:t|en)\s+(.+)$"),
    re.compile(r"^(.+?)\s+(?:auf\s+)?(?:wikipedia|wiki)$"),
    # 16.4.5: "Kannst du mir etwas über die Römer erzählen?", "Wann war der Zweite Weltkrieg?"
    # fanden vorher kein Thema.
    re.compile(r"^(?:kannst|koenntest)\s+du\s+mir\s+(?:etwas|was|mehr|bitte\s+etwas)\s+"
               r"(?:ueber|zu)\s+(.+?)\s+(?:erzaehlen|sagen|erklaeren)$"),
    re.compile(r"^wann\s+(?:war|begann|endete)\s+(?:der|die|das)\s+(?!letzte|naechste|erste\s+"
               r"(?:schnee|frost))(.+)$"),
)


def thema_aus(text: str) -> str:
    thema = _thema_aus(text)
    # Kein Thema: Fuerwoerter ("Wie funktioniert das?", "Kennst du mich?"), Uebersetzungen
    # ("Was heißt Hund auf Englisch?") und "Was macht ein gutes Leben aus?" (16.4.5).
    klein = falten(thema)
    if (klein in {"das", "es", "er", "die", "der", "mich", "dich", "uns", "euch", "ihn", "sie",
                  "man", "du", "ich", "wer", "was",
                  "dies", "dieses", "das hier", "so etwas", "sowas"}
            or re.search(r"\bauf\s+(?:englisch|deutsch|franzoesisch|spanisch|italienisch|"
                         r"tuerkisch|english|german)$", klein)
            or (re.match(r"^was\s+macht\b", falten(text)) and re.search(r"\baus$", klein))):
        return ""
    return thema


def _thema_aus(text: str) -> str:
    roh = re.sub(r"\s+", " ", text).strip(" ?!.")
    kern = falten(roh)
    for muster in WISSEN_FRAGEN:
        frage = muster.match(kern)
        if frage:
            if re.match(r"(?:mein|dein|sein|ihr|unser|euer)(?:e|en|em|er|es)?\b",
                        frage.group(1)):
                return ""
            rest = original(roh, frage.group(1)).strip()
            rest = ARTIKEL.sub("", rest) if ARTIKEL.match(rest.lower()) else rest
            # "Wie funktioniert die Zellatmung genau?" -- Fuellwoerter am Ende weg (16.4.5).
            rest = re.sub(r"\s+(?:eigentlich|denn|genau|nochmal|so|bitte)$", "", rest, flags=re.I)
            return rest[:80]
    treffer = WISSEN_VORN.match(kern)
    if not treffer:
        return ""
    # Den Rest aus dem Original nehmen, damit Umlaute und Grossschreibung bleiben.
    worte = roh.split(" ")
    vorn = len(treffer.group(0).split())
    rest = " ".join(worte[vorn:]).strip()
    # "Was ist eigentlich ein Axolotl?" suchte vorher nach "eigentlich ein Axolotl" (16.4.5).
    rest = re.sub(r"^(?:eigentlich|denn|genau|nochmal|so)\s+", "", rest, flags=re.I)
    rest = ARTIKEL.sub("", rest) if ARTIKEL.match(rest.lower()) else rest
    rest = re.sub(r"\s+(?:eigentlich|denn|genau|nochmal|so|bitte)$", "", rest, flags=re.I)
    return rest[:80]


#: Abkuerzungen, nach denen kein Satz endet.
ABKUERZUNGEN = frozenset({"z", "b", "d", "h", "u", "a", "s", "v", "ca", "bzw", "vgl", "usw", "evtl",
                          "ggf", "dr", "prof", "st", "nr", "jh", "mio", "mrd", "chr", "geb",
                          "gest", "etc", "e", "g", "i", "vs", "mr", "mrs", "jr", "sr", "no"})


def saetze_aus(text: str) -> list[str]:
    """Saetze eines Auszugs -- nicht nach "14. März", "z. B." oder "ca. 84" getrennt (16.4.5)."""
    teile: list[str] = []
    anfang = 0
    for ende in re.finditer(r"[.!?](?=\s+\S)|[。！？।۔]", text):
        davor = re.search(r"(\w+)\W*$", text[anfang:ende.start()])
        wort = davor.group(1) if davor else ""
        danach = text[ende.end():].lstrip()[:1]
        if ende.group(0) == "." and (wort.isdigit() or wort.lower() in ABKUERZUNGEN
                                     or not danach or not danach.isupper()):
            continue
        teile.append(text[anfang:ende.end()].strip())
        anfang = ende.end()
    rest = text[anfang:].strip()
    return [t for t in [*teile, rest] if t]


def wissen(thema: str, holen: Holen, sprache: str = "de") -> str:
    """Der Anfang des passenden Wikipedia-Artikels -- in der Wikipedia *sprache* (16.4.2)."""
    basis = f"https://{sprache}.wikipedia.org"
    suche = holen(basis + "/w/api.php?action=opensearch&limit=1&namespace=0"
                  "&format=json&search=" + quote(thema))
    titel = ""
    if isinstance(suche, list) and len(suche) > 1 and suche[1]:
        titel = str(suche[1][0])
    if not titel:
        return ""
    seite = holen(basis + "/api/rest_v1/page/summary/"
                  + quote(titel.replace(" ", "_"), safe=""))
    if not isinstance(seite, dict) or seite.get("type") == "disambiguation":
        if isinstance(seite, dict) and sprache == "en":
            # 16.4.5: "What is Mercury?" hiess vorher "I couldn't find anything".
            return f"“{thema}” has several meanings. Tell me which one you mean."
        return (f"Zu „{thema}“ gibt es mehrere Bedeutungen. Sag mir genauer, welche du meinst."
                if isinstance(seite, dict) and sprache == "de" else "")
    auszug = str(seite.get("extract") or "").strip()
    if not auszug:
        return ""
    kurz = " ".join(saetze_aus(auszug)[:3])[:700]
    # 16.4.5: Ein unerwartetes "content_urls" (Liste statt Objekt) brachte die Antwort zum Absturz.
    urls = seite.get("content_urls")
    desktop = urls.get("desktop") if isinstance(urls, dict) else None
    link = desktop.get("page") if isinstance(desktop, dict) else None
    if not isinstance(link, str) or not link.startswith(basis + "/"):
        link = basis + "/wiki/" + quote(titel.replace(" ", "_"))
    quelle = "Quelle: [Wikipedia]" if sprache == "de" else "📖 [Wikipedia]"
    from aquaticy import kontext

    angebot = kontext.ANGEBOT_EN if sprache == "en" else kontext.ANGEBOT_DE
    return f"**{seite.get('title', titel)}:** {kurz}\n\n{quelle}({link})\n\n*{angebot}*"


# -- Uhrzeit in anderen Staedten ----------------------------------------------------------------

#: 16.4.5: "Was ist die Zeitverschiebung nach Tokio?", "Wie viele Stunden ist Tokio voraus?"
ZEITVERSCHIEBUNG = re.compile(r"\b(?:zeitverschiebung|zeitunterschied)\s+(?:nach|zu|mit|in)\s+"
                              r"([a-z][a-z\s.\-]{1,40})$|\bwie\s*viele\s+stunden\s+(?:ist|liegt)\s+"
                              r"([a-z][a-z\s.\-]{1,40}?)\s+(?:voraus|zurueck|hinterher)$")
UHRZEIT_IN = re.compile(r"\b(?:wie\s*spaet|uhrzeit|wieviel\s+uhr|wie\s+viel\s+uhr)\b.*?\b"
                        r"(?:in|auf)\s+([a-z][a-z\s.,\-]{1,60})$")


_ORT_ZEIT = r"([a-z][a-z.\-]*(?:\s+[a-z][a-z.\-]*){0,3}?)"
UHRZEIT_WENN = (
    re.compile(r"\bwenn\s+es\s+(?:bei\s+uns|hier|in\s+" + _ORT_ZEIT
               + r")\s+(\d{1,2})(?:[:.](\d{2}))?"
               r"\s*uhr\s+ist\s*,?\s+(?:wie\s*spaet|wie\s*viel\s+uhr)\s+ist\s+es\s+(?:dann\s+)?"
               r"(?:in|auf)\s+" + _ORT_ZEIT + r"$"),
    re.compile(r"\b(?:wie\s*spaet|wie\s*viel\s+uhr)\s+ist\s+es\s+(?:dann\s+)?(?:in|auf)\s+"
               + _ORT_ZEIT + r"\s*,?\s+wenn\s+es\s+(?:bei\s+uns|hier|in\s+" + _ORT_ZEIT
               + r")\s+(\d{1,2})(?:[:.](\d{2}))?\s*uhr\s+ist$"))


def _zone_von(ort: str, holen: Holen) -> tuple[str, str] | str:
    """(Zeitzone, Name) eines Ortes -- sonst der Satz, warum nicht."""
    geo = holen("https://geocoding-api.open-meteo.com/v1/search?count=1&language=de&name="
                + quote(ort))
    if not isinstance(geo, dict):
        return "Die Ortssuche antwortet gerade nicht. Versuch es gleich noch einmal."
    treffer = geo.get("results")
    erster = treffer[0] if isinstance(treffer, list) and treffer and isinstance(
        treffer[0], dict) else {}
    zone = erster.get("timezone") if isinstance(erster.get("timezone"), str) else ""
    if not zone:
        return f"Für „{ort}“ finde ich keine Zeitzone. Schreib die Stadt vielleicht etwas genauer?"
    return zone, str(erster.get("name") or ort)


def uhrzeit_wenn(frage: str, kern: str, holen: Holen, jetzt: datetime | None = None) -> str:
    """16.4.5: "Wenn es in Berlin 9 Uhr ist, wie spät ist es dann in Tokio?" -- vorher kam die
    aktuelle Zeit in Tokio bzw. die Zeit von hier."""
    from datetime import timedelta, tzinfo
    from zoneinfo import ZoneInfo

    from aquaticy import zeit as zeit_mod

    vorn = UHRZEIT_WENN[0].search(kern)
    hinten = UHRZEIT_WENN[1].search(kern)
    if vorn:
        von, stunde, minute, nach = vorn.groups()
    elif hinten:
        nach, von, stunde, minute = hinten.groups()
    else:
        return ""
    if int(stunde) > 24 or int(minute or 0) > 59:
        return ""
    hier = jetzt or zeit_mod.jetzt()
    try:
        if von:
            gefunden = _zone_von(original(frage, von), holen)
            if isinstance(gefunden, str):
                return gefunden
            zone_von: tzinfo = ZoneInfo(gefunden[0])
            wo = f"in {gefunden[1]}"
        else:
            zone_von, wo = hier.tzinfo or ZoneInfo("Europe/Berlin"), "bei dir"
        gefunden = _zone_von(original(frage, nach), holen)
        if isinstance(gefunden, str):
            return gefunden
        zone_nach, name_nach = ZoneInfo(gefunden[0]), gefunden[1]
    except Exception:
        return "Diese Zeitzone kenne ich leider nicht."
    tag = hier.astimezone(zone_von).date()
    start = datetime(tag.year, tag.month, tag.day, tzinfo=zone_von) + timedelta(
        hours=int(stunde), minutes=int(minute or 0))
    dort = start.astimezone(zone_nach)
    versatz = (dort.date() - start.date()).days
    tag_text = {1: " – am nächsten Tag", -1: " – am Tag davor"}.get(versatz, "")
    return (f"Wenn es {wo} {start:%H:%M} Uhr ist, ist es in **{name_nach}** "
            f"**{dort:%H:%M} Uhr**{tag_text}.")


# 17.1.1: auch "Wie viele Stunden Zeitunterschied sind zwischen Berlin und Tokio?"
ZEIT_ZWISCHEN = re.compile(r"\bzeit(?:verschiebung|unterschied|differenz)\s+(?:(?:ist|sind|gibt\s+"
                           r"es|herrscht|besteht|liegt|liegen)\s+)?zwischen\s+"
                           + _ORT_ZEIT + r"\s+und\s+" + _ORT_ZEIT + r"$")


def zeit_zwischen(frage: str, kern: str, holen: Holen, jetzt: datetime | None = None) -> str:
    """16.4.5: "Wie viele Stunden Zeitunterschied zwischen Berlin und New York?" -- vorher
    "kann ich nicht" ("Zeitverschiebung nach Tokio" ging schon)."""
    from zoneinfo import ZoneInfo

    from aquaticy import zeit as zeit_mod

    treffer = ZEIT_ZWISCHEN.search(kern)
    if not treffer:
        return ""
    jetzt_ = jetzt or zeit_mod.jetzt()
    zonen = []
    for ort in treffer.groups():
        gefunden = _zone_von(original(frage, ort), holen)
        if isinstance(gefunden, str):
            return gefunden
        zonen.append(gefunden)
    try:
        versatz = [jetzt_.astimezone(ZoneInfo(z)).utcoffset() for z, _ in zonen]
    except Exception:
        return "Diese Zeitzone kenne ich leider nicht."
    if versatz[0] is None or versatz[1] is None:
        return ""
    diff = (versatz[1] - versatz[0]).total_seconds() / 3600
    (_, a), (_, b) = zonen
    if not diff:
        return f"**{a}** und **{b}** haben gerade dieselbe Uhrzeit."
    return (f"Zwischen **{a}** und **{b}** liegen gerade **{_stunden_text(abs(diff))}** – in "
            f"{b} ist es {'später' if diff > 0 else 'früher'}.")


def uhrzeit_in(ort: str, holen: Holen, jetzt: datetime | None = None) -> str:
    from zoneinfo import ZoneInfo

    from aquaticy import zeit as zeit_mod

    geo = holen("https://geocoding-api.open-meteo.com/v1/search?count=1&language=de&name="
                + quote(ort))
    if not isinstance(geo, dict):
        return "Die Ortssuche antwortet gerade nicht. Versuch es gleich noch einmal."
    # 16.4.5: Kaputte Ortsdaten ("results": "x" oder [None]) brachten die Antwort zum Absturz.
    treffer = geo.get("results")
    erster = treffer[0] if isinstance(treffer, list) and treffer and isinstance(
        treffer[0], dict) else {}
    zone = erster.get("timezone") if isinstance(erster.get("timezone"), str) else ""
    if not zone:
        return f"Für „{ort}“ finde ich keine Zeitzone. Schreib die Stadt vielleicht etwas genauer?"
    try:
        dort = (jetzt or zeit_mod.jetzt()).astimezone(ZoneInfo(zone))
    except Exception:
        return f"Die Zeitzone von „{ort}“ kenne ich leider nicht."
    hier = jetzt or zeit_mod.jetzt()
    versatz_dort, versatz_hier = dort.utcoffset(), hier.utcoffset()
    diff = ((versatz_dort - versatz_hier).total_seconds() / 3600
            if versatz_dort is not None and versatz_hier is not None else 0.0)
    if diff:
        # 16.4.5: vorher "Das sind 1 Stunden weniger" (London).
        # 17.1.1: Minuten ausgeschrieben -- Kathmandu (UTC+5:45) waren vorher "4,8 Stunden".
        unterschied = (f" Das {'ist' if abs(diff) == 1 else 'sind'} {_stunden_text(abs(diff))} "
                       f"{'mehr' if diff > 0 else 'weniger'} als bei dir.")
    else:
        unterschied = " Dieselbe Zeit wie bei dir."
    name = str(erster.get("name") or ort)
    return (f"In **{name}** ist es gerade **{dort:%H:%M} Uhr** "
            f"({WOCHENTAGE[dort.weekday()]}).{unterschied}")


# -- Feiertage und Mond -------------------------------------------------------------------------

def feiertage(jahr: int) -> list[tuple[date, str]]:
    """Die bundesweiten Feiertage in Deutschland."""
    o = ostern(jahr)
    return sorted([
        (date(jahr, 1, 1), "Neujahr"), (o - timedelta(days=2), "Karfreitag"),
        (o + timedelta(days=1), "Ostermontag"), (date(jahr, 5, 1), "Tag der Arbeit"),
        (o + timedelta(days=39), "Christi Himmelfahrt"), (o + timedelta(days=50), "Pfingstmontag"),
        (date(jahr, 10, 3), "Tag der Deutschen Einheit"), (date(jahr, 12, 25), "1. Weihnachtstag"),
        (date(jahr, 12, 26), "2. Weihnachtstag")])


#: 19.0.1: nicht mehr nur "einheit" -- "Welche Einheit hat die Kraft?" bekam Feiertage.
FEIERTAG_NAMEN = {"karfreitag": "Karfreitag", "ostermontag": "Ostermontag",
                  "himmelfahrt": "Christi Himmelfahrt", "vatertag": "Christi Himmelfahrt",
                  "pfingstmontag": "Pfingstmontag", "tag der arbeit": "Tag der Arbeit",
                  "deutschen einheit": "Tag der Deutschen Einheit",
                  "einheitstag": "Tag der Deutschen Einheit"}


def _feiertag_genannt(wort: str, kern: str) -> bool:
    """Als ganzes Wort -- nicht als Teil eines anderen ("Maßeinheit")."""
    return re.search(rf"\b{re.escape(wort)}\b", kern) is not None


def feiertag(text: str, heute: date) -> str:
    kern = falten(text)
    from aquaticy import faktenbank

    land = faktenbank._land(kern) if "feiertag" in kern else None
    if land and land[0][0] != "Deutschland":
        return ""  # 20.2.4: "Wie viele Feiertage hat Japan?" nannte die deutschen
    # 17.1.1: "Mariä Himmelfahrt" ist nicht "Christi Himmelfahrt" -- das beantwortet anlass().
    kern = re.sub(r"\bmaria?e?\s+himmelfahrt\b", "mariae-hf", kern)
    if "feiertag" not in kern and not any(_feiertag_genannt(k, kern) for k in FEIERTAG_NAMEN):
        return ""
    if re.match(r"(?:warum|wieso|weshalb|wozu|woher|seit\s+wann|wer|wie\s+(?:lange|alt|kam))\b",
                kern):
        # 20.2.5: "Warum ist der 3. Oktober ein Feiertag?" bekam vorher nur "Ja, der 03.10. ...".
        return ""
    if re.search(r"\b(welche[rs]?\s+(?:wochen)?tag\s+(?:ist|war|wird|faellt)|auf\s+welchen\s+"
                 r"(?:wochen)?tag)\b", kern) and not jahr_aus(kern):
        # 16.4.6: "Welcher Wochentag ist Pfingstmontag?" bekam vorher die Liste der naechsten
        # Feiertage.
        benannt = _benannter_tag(kern, heute)
        if benannt:
            name, tag = benannt
            zeitform = "war" if tag < heute else "ist"
            return f"{name} {zeitform} am **{WOCHENTAGE[tag.weekday()]}, {tag:%d.%m.%Y}**."
    if re.search(r"\bwie\s*viele\s+(?:gesetzliche\s+)?feiertage\b", kern) and not re.search(
            r"\b(?:im|in|bis|noch)\b", kern):
        # 16.4.5: "Wie viele Feiertage hat Deutschland?" bekam vorher die naechsten drei.
        return (f"Bundesweit gibt es in Deutschland **{len(feiertage(heute.year))} gesetzliche "
                "Feiertage**. Je nach Bundesland kommen weitere dazu, zum Beispiel Fronleichnam "
                "oder der Reformationstag.")
    alle = feiertage(heute.year) + feiertage(heute.year + 1)
    if re.search(r"\b(?:geschaeft\w*|laeden|laden|supermarkt\w*|offen|geoeffnet|einkaufen|zuschlag|"
                 r"arbeiten|gearbeitet)\b", kern) and not re.search(
                     r"\b(?:wann|welche\w*)\b", kern):
        return ""  # 20.2.4: "Haben Geschäfte am Feiertag offen?" bekam die Liste der Feiertage
    bereich = re.search(r"\b(?:zwischen\s+(?:dem\s+)?" + _DATUM_TEIL + r"\s+und\s+(?:dem\s+)?"
                        + _DATUM_TEIL + r"|vom\s+" + _DATUM_TEIL + r"\s+bis\s+(?:zum\s+)?"
                        + _DATUM_TEIL + r")", kern)
    if bereich:
        a_text, b_text = [g for g in bereich.groups() if g][:2]
        von, bis = datum_aus(a_text, heute), datum_aus(b_text, heute)
        if von and bis:
            if re.search(r"\d{4}", b_text) and not re.search(r"\d{4}", a_text):
                von = im_jahr(von, bis.year)
            if bis < von and not re.search(r"\d{4}", b_text):
                bis = im_jahr(bis, von.year + 1)
            von, bis = min(von, bis), max(von, bis)
            if bis.year - von.year > 2:
                return ("Nenn mir einen kürzeren Zeitraum – höchstens zwei Jahre, dann zähle ich "
                        "die Feiertage auf.")
            drin = [(t, n) for jahr_ in range(von.year, bis.year + 1) for t, n in feiertage(jahr_)
                    if von <= t <= bis]
            if not drin:
                return (f"Vom {von:%d.%m.%Y} bis zum {bis:%d.%m.%Y} gibt es keinen bundesweiten "
                        "Feiertag.")
            return (f"Bundesweite Feiertage vom {von:%d.%m.%Y} bis zum {bis:%d.%m.%Y}:\n"
                    + "\n".join(f"- **{n}:** {WOCHENTAGE[t.weekday()]}, {t:%d.%m.%Y}"
                                for t, n in drin))
    jahr_genannt = jahr_aus(kern)
    if jahr_genannt:
        # "Welche Feiertage gibt es 2027?" nannte vorher nur die naechsten drei.
        im_jahr_ = feiertage(jahr_genannt)
        for wort, name in FEIERTAG_NAMEN.items():
            if _feiertag_genannt(wort, kern):
                tag = next(t for t, n in im_jahr_ if n == name)
                zeitform = "war" if tag < heute else "ist"
                return (f"{name} {zeitform} {jahr_genannt} am "
                        f"**{WOCHENTAGE[tag.weekday()]}, {tag:%d.%m.%Y}**.")
        if not re.search(r"\b(heute|morgen|uebermorgen)\b", kern) and not datum_aus(kern, heute):
            zeilen = [f"- **{n}:** {WOCHENTAGE[t.weekday()]}, {t:%d.%m.%Y}" for t, n in im_jahr_]
            return (f"Die bundesweiten Feiertage {jahr_genannt}:\n" + "\n".join(zeilen)
                    + "\n\nEinige Bundesländer haben noch weitere, zum Beispiel Fronleichnam oder "
                    "den Reformationstag.")
    for wort, name in FEIERTAG_NAMEN.items():
        if wort in kern and "wann" not in kern and "feiertag" in kern:
            # 16.4.5: "Ist Pfingstmontag ein Feiertag?" bekam vorher nur eine Liste.
            tag = next(t for t, n in alle if n == name and t >= heute)
            return (f"Ja, {name} ist ein bundesweiter Feiertag – das nächste Mal am "
                    f"**{WOCHENTAGE[tag.weekday()]}, {tag:%d.%m.%Y}**.")
    if "feiertag" in kern and not jahr_genannt:
        for wort, (name, _) in anlaesse(heute.year).items():
            if re.search(rf"\b{re.escape(wort)}\b", kern) and wort not in (
                    "weihnachten", "pfingsten"):
                if wort in ("fronleichnam", "reformationstag"):
                    return (f"{name} ist kein bundesweiter Feiertag, aber in einigen "
                            "Bundesländern frei.")
                return f"Nein, {name} ist kein gesetzlicher Feiertag."
        monat_ = re.search(r"\b(?:im\s+)?(" + "|".join(MONATE) + r")\b", kern)
        if monat_ and not datum_aus(kern, heute):
            # "Welche Feiertage gibt es im Dezember?" nannte vorher auch Neujahr.
            nummer = MONATE.index(monat_.group(1)) + 1
            jahr = heute.year if nummer >= heute.month else heute.year + 1
            im_monat = [(t, n) for t, n in feiertage(jahr) if t.month == nummer]
            name = "März" if nummer == 3 else monat_.group(1).capitalize()
            if not im_monat:
                return f"Im {name} {jahr} gibt es keinen bundesweiten Feiertag."
            zeilen = [f"- **{n}:** {WOCHENTAGE[t.weekday()]}, {t:%d.%m.%Y}" for t, n in im_monat]
            return f"Bundesweite Feiertage im {name} {jahr}:\n" + "\n".join(zeilen)
    for wort, name in FEIERTAG_NAMEN.items():
        if _feiertag_genannt(wort, kern) and "wann" in kern:
            tag = next(t for t, n in alle if n == name and t >= heute)
            wann = "heute" if tag == heute else in_tagen((tag - heute).days)
            return (f"{name} ist dieses Mal am **{WOCHENTAGE[tag.weekday()]}, {tag:%d.%m.%Y}** – "
                    f"{wann}.")
    gefragt: tuple[str, date] | None = None
    for wort, name, versatz in (("uebermorgen", "übermorgen", 2), ("morgen", "morgen", 1),
                                ("heute", "heute", 0)):
        if re.search(rf"\b{wort}\b", kern):
            gefragt = (name, heute + timedelta(days=versatz))
            break
    if gefragt is None:
        genannt = datum_aus(kern, heute)
        if genannt:
            gefragt = (f"der {genannt:%d.%m.%Y}", genannt)
    if gefragt:
        wann, stichtag = gefragt
        namen = [n for t, n in feiertage(stichtag.year) if t == stichtag]
        # 16.4.5: Ein Tag, der schon war, "war" ein Feiertag. "Welcher Feiertag ...?" ist keine
        # Ja-Nein-Frage.
        zeitform = "war" if stichtag < heute else "ist"
        if namen:
            schluss = " – genieß den freien Tag!" if stichtag == heute else "."
            if re.search(r"\bwelche[rs]?\b", kern):
                return f"{wann[:1].upper() + wann[1:]} {zeitform} **{namen[0]}**{schluss}"
            return f"Ja, {wann} {zeitform} **{namen[0]}**{schluss}"
        kommt = next(((t, n) for t, n in alle if t >= max(stichtag, heute)), None)
        mehr = (f" Der nächste ist **{kommt[1]}** am {WOCHENTAGE[kommt[0].weekday()]}, "
                f"{kommt[0]:%d.%m.%Y}." if kommt else "")
        return (f"Nein, {wann} {zeitform} kein bundesweiter Feiertag. In manchen "
                f"Bundesländern kann es "
                f"anders sein.{mehr}")
    naechste = [(t, n) for t, n in alle if t >= heute][:3]
    zeilen = [f"- **{n}:** {WOCHENTAGE[t.weekday()]}, {t:%d.%m.%Y}" for t, n in naechste]
    return ("Die nächsten bundesweiten Feiertage:\n" + "\n".join(zeilen)
            + "\n\nEinige Bundesländer haben noch weitere, zum Beispiel Fronleichnam oder den "
            "Reformationstag.")


#: 20.2.4: Fragen nach Ursache, Herkunft oder Person gehoeren ins Lexikon.
_WISSENSFRAGE = re.compile(
    r"^(?:und\s+)?(?:(?:warum|wieso|weshalb|wozu|woher|wovon|wer|seit\s+wann|wie\s+entsteh\w*)\b|"
    r"was\s+(?:ist|sind|bedeutet|heisst)\s+(?:(?:ein|eine|der|die|das)\s+)?"
    r"(?:voll|neu)?mond(?:phasen?)?$|was\s+(?:ist|sind|bedeutet)\s+(?:die\s+|eine\s+)?"
    r"(?:zeitumstellung|sommerzeit|winterzeit)$|"
    r"wann\s+(?:wurden?|war\s+(?:die|der|das)\s+erste)\b)")


MONDPHASEN = ("Neumond 🌑", "zunehmende Sichel 🌒", "erstes Viertel 🌓", "zunehmender Mond 🌔",
              "Vollmond 🌕", "abnehmender Mond 🌖", "letztes Viertel 🌗", "abnehmende Sichel 🌘")


def mond(text: str, heute: date) -> str:
    kern = falten(text)
    if not re.search(r"\b(mond|mondphase|vollmond|neumond)\b", kern):
        return ""
    if re.search(r"\b(?:erzaehl\w*|erklaer\w*|was\s+weisst\s+du|wissenswertes|wie\s+(?:weit|gross|"
                 r"alt|schwer)|entfernung|durchmesser)\b", kern) and not re.search(
                     r"\b(?:mondphase|vollmond|neumond|phase|heute|morgen)\b", kern):
        # 17.1.1: "Erzähl mir etwas über den Mond" bekam vorher die Mondphase -- gemeint ist
        # Wissen, das geht an Wikipedia.
        return ""
    # 20.2.4: "Wer war der erste Mensch auf dem Mond?", "Warum hat der Mond Phasen?" sind Wissen,
    # und "Mond" allein fragt nur mit einem Wort von heute nach der Phase.
    if _WISSENSFRAGE.match(kern) or not re.search(
            r"\b(?:mondphase|vollmond|neumond|phase|zunehmend\w*|abnehmend\w*|heute|morgen|gerade|"
            r"aktuell\w*|jetzt|steht|sieht)\b|^(?:der\s+)?mond$", kern):
        return ""
    synodisch = 29.530588853
    alter = (heute - date(2000, 1, 6)).days % synodisch
    phase = MONDPHASEN[int((alter / synodisch) * 8 + 0.5) % 8]
    bis_voll = (14.765 - alter) % synodisch
    bis_neu = (synodisch - alter) % synodisch
    # 16.4.5: "Wann ist Vollmond?" ist keine Ja-Nein-Frage, und nach dem Neumond gab es vorher
    # nur eine Antwort zum Vollmond.
    gesucht, bis, zeichen = (("Neumond", bis_neu, "🌑") if "neumond" in kern
                             else ("Vollmond", bis_voll, "🌕"))
    heute_ist = phase.startswith(gesucht)
    gefragt = gesucht.lower() in kern
    if gefragt and not heute_ist and re.search(r"\b(?:letzte[rn]?|vorige[rn]?)\b|\bwann\s+war\b",
                                               kern):
        # 16.4.5: "Wann war der letzte Vollmond?" nannte vorher den naechsten.
        vor = round((alter - 14.765) % synodisch if gesucht == "Vollmond" else alter) or 1
        damals = date.fromordinal(heute.toordinal() - vor)
        return (f"Der letzte {gesucht} war etwa **am {damals:%d.%m.%Y}** ({vor} Tage her). "
                "(Ungefähr berechnet, auf ein bis zwei Tage genau.)")
    if gefragt and heute_ist and re.search(r"\b(wann|naechste[rn]?)\b", kern):
        # 17.1.1: vorher "Ja, heute ist Vollmond" auf "Wann ist Vollmond?".
        danach = bis if bis > 3 else bis + synodisch
        satz = (f"Heute ist **{gesucht} {zeichen}**. Der nächste ist etwa "
                f"**{in_tagen(round(danach))}**.")
    elif gefragt and heute_ist:
        satz = f"Ja, heute ist **{gesucht} {zeichen}**."
    elif gefragt and re.search(r"\b(wann|naechste[rn]?)\b", kern):
        satz = f"Heute ist **{phase}**."
    elif gefragt:
        satz = f"Nein, heute ist kein {gesucht}, sondern **{phase}**."
    else:
        satz = f"Heute ist **{phase}**."
    if (gefragt or "wann" in kern) and not heute_ist:
        satz += f" Der nächste {gesucht} ist etwa **{in_tagen(round(bis) or 1)}**."
    return satz + " (Ungefähr berechnet, auf ein bis zwei Tage genau.)"


# -- Rechnen im Alltag --------------------------------------------------------------------------

def alter(text: str, heute: date) -> str:
    kern = falten(text)
    if not re.search(r"\b(wie\s+alt|alter|geboren|geburtstag)\b", kern):
        return ""
    if re.match(r"(?:wer|wessen|wem|welche[rsn]?\s+(?!wochentag|tag))\b", kern):
        # 20.2.5: "Wer hat am 24. Dezember Geburtstag?" bekam "Bis zu deinem Geburtstag ...".
        return ""
    geburt = datum_aus(kern, heute)
    if geburt is not None and re.search(r"\b(?:wochentag|(?:welcher|was\s+fuer\s+ein)\s+tag)\b",
                                        kern):
        # 20.2.5: "Welcher Wochentag war mein Geburtstag am 12.4.1985?" nannte nur das Alter.
        zeitform = "war" if geburt < heute else "ist"
        return (f"Der {geburt:%d.%m.%Y} {zeitform} ein "
                f"**{WOCHENTAGE[geburt.weekday()]}**.")
    mit_jahr = re.search(r"\d{1,2}\.\d{1,2}\.\d{2,4}|\b(?:" + "|".join(MONATE) + r")\s+\d{4}\b|"
                         r"\b\d{4}-\d{1,2}-\d{1,2}\b", kern)
    if geburt is not None and not mit_jahr:
        # 16.4.5: "Ich habe am 1. Januar Geburtstag" hiess vorher "Dann bist du 0 Jahre alt",
        # "Mein Geburtstag ist am 20.11." bekam keine Antwort.
        naechster = im_jahr(geburt, heute.year)
        if naechster < heute:
            naechster = im_jahr(geburt, heute.year + 1)
        bis = (naechster - heute).days
        if not re.search(r"\b(?:ich|mein\w*|mir|mich)\b|^(?:der\s+)?geburtstag\b", kern):
            # 20.2.5: "Tom hat am 5. März Geburtstag" meint nicht den eigenen.
            return (f"Der {naechster:%d.%m.} ist {'heute' if bis == 0 else in_tagen(bis)} – ein "
                    f"**{WOCHENTAGE[naechster.weekday()]}**.")
        if bis == 0:
            return "Heute ist dein Geburtstag – herzlichen Glückwunsch! 🎉"
        if bis == 1:
            return "Morgen ist dein Geburtstag. 🎂"
        return (f"Bis zu deinem Geburtstag am {naechster:%d.%m.} sind es noch "
                f"**{schoen(bis)} Tage**.")
    alt_jetzt = re.search(r"\bwenn\s+ich\s+(\d{1,3})\s+(?:jahre\s+(?:alt\s+)?)?bin\b|"
                          r"\bich\s+bin\s+(\d{1,3})(?:\s+jahre(?:\s+alt)?)?\b", kern)
    if (geburt is None and alt_jetzt and re.search(r"\b(?:wann|welchem\s+jahr)\b", kern)
            and re.search(r"\bgeboren\b", kern)):
        # 16.4.5: "In welchem Jahr bin ich geboren, wenn ich 30 bin?"
        n = int(alt_jetzt.group(1) or alt_jetzt.group(2))
        if n <= 130:
            return (f"Wenn du jetzt {n} bist, bist du **{heute.year - n}** geboren – oder "
                    f"{heute.year - n - 1}, falls du dieses Jahr noch Geburtstag hast.")
    if geburt is None:
        # 16.4.5: "Wie alt wird man 2040, wenn man 1990 geboren ist?" nahm 2040 als Geburtsjahr.
        jahr = (re.search(r"\b(?:geboren|jahrgang)\s+(?:im\s+jahr\s+|in\s+)?(19\d{2}|20\d{2})\b|"
                          r"\b(19\d{2}|20\d{2})\s+geboren\b", kern)
                or re.search(r"\b(19\d{2}|20\d{2})\b", kern))
        if not jahr or not re.search(r"\bgeboren\b", kern):
            return ""
        geburtsjahr = next(g for g in jahr.groups() if g)
        ziel = next((int(z) for z in re.findall(r"\b(?:19|20)\d{2}\b", kern)
                     if z != geburtsjahr), None)
        if ziel and re.search(r"\b(?:wird|werde|wirst|ist|bin|bist)\b", kern):
            if ziel < int(geburtsjahr):
                return f"{ziel} warst du noch nicht geboren."
            zeitform = "wird man" if ziel >= heute.year else "wurde man"
            return (f"{ziel} {zeitform} **{ziel - int(geburtsjahr)}**, wenn man {geburtsjahr} "
                    "geboren ist.")
        jahr = re.search(geburtsjahr, kern)
        assert jahr
        jahre = heute.year - int(jahr.group(0))
        if jahre < 0:
            return f"Das Jahr {jahr.group(0)} liegt noch in der Zukunft."
        return (f"Wenn du {jahr.group(0)} geboren bist, wirst du dieses Jahr **{jahre}** "
                f"(oder bist es schon, je nach Geburtstag).")
    if geburt > heute:
        return ""
    # 20.2.4: "Wann werde ich 18, wenn ich am 12.7.2010 geboren bin?" nannte das Alter von heute.
    runder = re.search(r"\bwann\s+(?:werde|wird|werden|bin|ist|sind|war|wurde)\s+(?:\w+\s+){1,4}?"
                       r"(\d{1,3})\b(?!\.\d)(?!\.\s*(?:" + "|".join(MONATE) + r"))", kern)
    if runder and 0 < int(runder.group(1)) <= 130:
        fest = im_jahr(geburt, geburt.year + int(runder.group(1)))
        abstand = (fest - heute).days
        wann = ("heute" if abstand == 0 else in_tagen(abstand) if abstand > 0
                else f"vor {schoen(-abstand)} {'Tag' if abstand == -1 else 'Tagen'}")
        return (f"Der {runder.group(1)}. Geburtstag {'war' if fest < heute else 'ist'} am "
                f"**{WOCHENTAGE[fest.weekday()]}, {fest:%d.%m.%Y}** – {wann}.")
    if re.search(r"\bwie\s*viele\s+tage\b", kern):
        # 16.4.5: "Wie viele Tage bin ich alt?" nannte vorher die Jahre.
        return (f"Seit dem {geburt:%d.%m.%Y} sind **{schoen((heute - geburt).days)} Tage** "
                "vergangen.")
    jahre = heute.year - geburt.year - ((heute.month, heute.day) < (geburt.month, geburt.day))
    naechster = im_jahr(geburt, heute.year)
    if naechster < heute:
        naechster = im_jahr(geburt, heute.year + 1)
    bis = (naechster - heute).days
    zusatz = ("Heute ist dein Geburtstag – herzlichen Glückwunsch! 🎉" if bis == 0 else
              "Morgen ist dein Geburtstag. 🎂" if bis == 1 else
              f"Bis zum nächsten Geburtstag sind es noch {bis} Tage.")
    if re.search(r"\b(?:mein\w*|sein\w*|unser\w*|er|sie|es|jemand|man|kind|sohn|tochter)\b",
                 kern) and not re.search(r"\b(?:ich|bin)\b", kern):
        # 20.2.4: "Wie alt ist mein Sohn, wenn er ...?" bekam "Dann bist du ... Jahre alt".
        andere_ = ("Heute ist der Geburtstag! 🎉" if bis == 0 else "Morgen ist der Geburtstag. 🎂"
                   if bis == 1 else zusatz)
        return f"Das sind **{jahre} {'Jahr' if jahre == 1 else 'Jahre'}**. {andere_}"
    return f"Dann bist du **{jahre} {'Jahr' if jahre == 1 else 'Jahre'}** alt. {zusatz}"


BMI_SATZ = re.compile(r"\b(?:bmi|body\s*mass)\b.*?(\d{2,3}(?:[.,]\d)?)\s*kg.*?(\d[.,]\d{1,2}|\d{3})"
                      r"\s*(m|cm)?\b|\b(\d{2,3}(?:[.,]\d)?)\s*kg.*?(\d[.,]\d{1,2}|\d{3})\s*(m|cm)?"
                      r".*\bbmi\b")
#: "BMI bei 1,75 m und 70 kg" -- erst die Groesse, dann das Gewicht.
BMI_UMGEKEHRT = re.compile(r"\b(?:bmi|body\s*mass)\b.*?(\d[.,]\d{1,2}|\d{3})\s*(m|cm)\b.*?"
                           r"(\d{2,3}(?:[.,]\d)?)\s*kg\b")


def bmi(text: str, englisch: bool = False) -> str:
    kern = falten(text)
    treffer = BMI_SATZ.search(kern)
    umgekehrt = BMI_UMGEKEHRT.search(kern)
    if umgekehrt and (not treffer or umgekehrt.start(3) < (treffer.start(1) if treffer.group(1)
                                                           else treffer.start(4))):
        groesse, einheit, kg = umgekehrt.group(1), umgekehrt.group(2), umgekehrt.group(3)
    elif not treffer:
        return ""
    else:
        kg, groesse, einheit = (treffer.group(1), treffer.group(2), treffer.group(3)) if (
            treffer.group(1)) else (treffer.group(4), treffer.group(5), treffer.group(6))
    meter = zahl(groesse)
    if einheit == "cm" or meter > 3:
        meter /= 100
    if not 0.5 < meter < 2.6:
        return ""
    # 16.4.5: Die Stufe gilt fuer den angezeigten Wert -- vorher hiess es
    # "18,5 – Untergewicht" und "25 – Normalgewicht".
    wert = round(zahl(kg) / (meter * meter), 1)
    stufe = ("Untergewicht" if wert < 18.5 else "Normalgewicht" if wert < 25 else
             "Übergewicht" if wert < 30 else "starkes Übergewicht")
    if englisch:
        # 16.4.5: "What is my BMI if I weigh 70 kg ...?" bekam vorher eine deutsche Antwort.
        stufe_en = {"Untergewicht": "underweight", "Normalgewicht": "normal weight",
                    "Übergewicht": "overweight", "starkes Übergewicht": "obese"}[stufe]
        return (f"Your BMI is **{wert:.1f}** – that counts as {stufe_en}. The BMI is only a "
                "rough value: it does not count muscles, age or build.")
    return (f"Dein BMI liegt bei **{schoen(wert, 1)}** – das gilt als {stufe}. Der BMI ist aber "
            "nur ein grober Wert: Muskeln, Alter und Körperbau zählt er nicht mit.")


def trinkgeld(text: str) -> str:
    kern = falten(text).replace("€", " € ")
    if "trinkgeld" not in kern:
        return ""
    # "10 Prozent" wie "10 %": vorher galt die 10 als Betrag.
    prozent = re.search(r"(\d[\d.,]*)\s*(?:%|prozent\b)", kern)
    satz = zahl(prozent.group(1)) if prozent else 10.0
    # 19.0.1: nur genau diese Prozentangabe weglassen -- bei "15 % auf 15 Euro" fiel vorher
    # auch der Betrag weg, weil er gleich gross war.
    rest = kern[:prozent.start()] + " " + kern[prozent.end():] if prozent else kern
    betraege = [zahl(z) for z in re.findall(r"\d[\d.,]*", rest)]
    if not betraege:
        from aquaticy import faktenbank

        land = faktenbank._land(kern)
        if land and land[0][0] != "Deutschland":
            return ""  # 20.2.4: "Wie viel Trinkgeld gibt man in den USA?" nannte die deutsche Regel
        return ("Üblich sind in Deutschland etwa 5 bis 10 % Trinkgeld. Nenn mir den Betrag, dann "
                "rechne ich es aus.")
    betrag = betraege[0]
    tg = betrag * satz / 100
    gesamt = round(betrag + tg, 2)
    # "Aufrunden auf 220 €" bei genau 220,00 € war sinnlos (16.4.5).
    runden = (f" Aufrunden auf {schoen(math.ceil(gesamt))} € geht auch."
              if gesamt != math.ceil(gesamt) else "")
    return (f"{schoen(satz)} % Trinkgeld auf {geld(betrag)} sind **{geld(tg)}** – "
            f"zusammen also **{geld(gesamt)}**.{runden}")


def geld(wert: float) -> str:
    """12,5 -> "12,50 €"."""
    return f"{wert:,.2f} €".replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def passwort(text: str, *, englisch: bool = False) -> str:
    import secrets
    import string

    kern = falten(text)
    if not re.search(r"\b(passwort|password|kennwort)\b", kern) or not re.search(
            r"\b(generier|erstell|erzeug|mach|gib|vorschlag|neues|zufaellig|sicheres)|"
            r"^(?:ein\s+)?(?:passwort|password|kennwort)\s+mit\s+\d{1,3}\s*(?:zeichen|stellen)$|"
            # 16.4.5: "Passwort mit 8 Zeichen ohne Sonderzeichen", "Passwort 12 Zeichen"
            r"^(?:ein\s+)?(?:passwort|password|kennwort)(?:\s+mit)?(?:\s+\d{1,3}\s*(?:zeichen|"
            r"stellen))?(?:\s+(?:und\s+)?(?:ohne|keine)\s+sonderzeichen)?$(?<!passwort)"
            r"(?<!password)(?<!kennwort)",
            kern):
        return ""
    laenge = re.search(r"\b(\d{1,3})\s*(?:zeichen|stellen|stellig|characters)", kern)
    n = max(12, min(64, int(laenge.group(1)))) if laenge else 20
    # 16.4.5: Vorher kamen still 12 statt 8 Zeichen -- wer ein Feld mit 8 Zeichen hat, merkt es
    # erst beim Einfuegen. Die Grenzen bleiben, die Antwort sagt sie jetzt.
    hinweis = ""
    if laenge and int(laenge.group(1)) < 12:
        hinweis = ("\n\nI don't make passwords shorter than 12 characters – they'd be too easy to "
                   "guess." if englisch else "\n\nKürzer als 12 Zeichen mache ich keine "
                   "Passwörter – die wären zu leicht zu erraten.")
    elif laenge and int(laenge.group(1)) > 64:
        hinweis = ("\n\nI don't make passwords longer than 64 characters." if englisch else
                   "\n\nLänger als 64 Zeichen mache ich keine Passwörter.")
    ohne = re.search(r"\b(?:ohne|keine)\s+sonderzeichen\b|\bnur\s+(?:buchstaben\s+und\s+)?"
                     r"(?:zahlen|ziffern)\s+und\s+buchstaben\b|\bwithout\s+special", kern)
    # 16.4.5: "ohne Sonderzeichen" galt vorher nicht.
    zeichen = string.ascii_letters + string.digits + ("" if ohne else "!@#$%&*+-=?")
    while True:
        wort = "".join(secrets.choice(zeichen) for _ in range(n))
        if (any(c.islower() for c in wort) and any(c.isupper() for c in wort)
                and any(c.isdigit() for c in wort)):
            break
    if englisch:
        # 17.1.1: "Generate a password" bekam vorher "Sorry".
        return (f"Here's a random password with {n} characters:\n\n`{wort}`\n\nIt was made just "
                "for you and isn't stored anywhere. Best put it in a password manager right "
                f"away.{hinweis}")
    return (f"Hier ist ein zufälliges Passwort mit {n} Zeichen:\n\n`{wort}`\n\nEs wurde nur für "
            "dich erzeugt und nirgends gespeichert. Am besten legst du es gleich in einem "
            f"Passwort-Manager ab.{hinweis}")


# -- Zahlen und Texte ---------------------------------------------------------------------------

ROEMISCH = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
            (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))
STERNZEICHEN = (((1, 20), "Steinbock ♑"), ((2, 19), "Wassermann ♒"), ((3, 20), "Fische ♓"),
                ((4, 20), "Widder ♈"), ((5, 20), "Stier ♉"), ((6, 21), "Zwillinge ♊"),
                ((7, 22), "Krebs ♋"), ((8, 23), "Löwe ♌"), ((9, 23), "Jungfrau ♍"),
                ((10, 23), "Waage ♎"), ((11, 22), "Skorpion ♏"), ((12, 21), "Schütze ♐"),
                ((12, 31), "Steinbock ♑"))


def roemisch(wert: int) -> str:
    teile = []
    for zahl_, zeichen in ROEMISCH:
        while wert >= zahl_:
            teile.append(zeichen)
            wert -= zahl_
    return "".join(teile)


def _roemisch_wert(zeichen: str) -> int:
    werte = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    summe = 0
    for i, z in enumerate(zeichen):
        wert = werte[z]
        summe += -wert if i + 1 < len(zeichen) and werte[zeichen[i + 1]] > wert else wert
    return summe


#: Kleine Zahlwoerter fuer "auf zwei Stellen".
KLEINE_ZAHLEN = {"null": 0, "eine": 1, "einer": 1, "eins": 1, "zwei": 2, "drei": 3, "vier": 4,
                 "fuenf": 5, "sechs": 6}
_LISTE = r"(-?\d[\d.,]*(?:(?:\s*[,;]\s*|\s+und\s+|\s+)-?\d[\d.,]*)+)"


def _werte(liste: str) -> list[float]:
    stuecke = re.split(r"\s+und\s+|\s*;\s*|,\s+|\s+", liste.strip(" ,."))
    try:
        return [zahl(st.strip(",")) for st in stuecke if st.strip(",")]
    except ValueError:
        return []


def _mehr_zahlen(kern: str) -> str:
    """16.4.5: Fragen, die vorher bei Wikipedia oder bei "kann ich nicht" landeten."""
    treffer = re.search(r"\b(median|maximum|minimum|groesste\s+zahl|kleinste\s+zahl)\s+"
                        r"(?:von|aus|der\s+zahlen|unter)\s+" + _LISTE, kern)
    if treffer:
        werte_ = _werte(treffer.group(2))
        if len(werte_) >= 2:
            art = treffer.group(1)
            if art == "median":
                return f"Der Median ist **{schoen(statistics.median(werte_), 4)}**."
            if art in ("maximum", "groesste zahl"):
                return f"Die größte Zahl ist **{schoen(max(werte_), 4)}**."
            return f"Die kleinste Zahl ist **{schoen(min(werte_), 4)}**."
    treffer = re.search(r"\bsumme\s+(?:aller\s+zahlen\s+|der\s+zahlen\s+)?(?:von\s+)?"
                        r"(-?\d{1,9})\s+bis\s+(-?\d{1,9})\b", kern)
    if treffer:
        a, b = int(treffer.group(1)), int(treffer.group(2))
        if a <= b:
            return (f"Die Summe der ganzen Zahlen von {schoen(a)} bis {schoen(b)} ist "
                    f"**{schoen((a + b) * (b - a + 1) // 2)}**.")
    treffer = re.search(r"\b(ggt|groesste[rn]?\s+gemeinsame[rn]?\s+teiler|kgv|kleinste[sn]?\s+"
                        r"gemeinsame[sn]?\s+vielfache)\s+(?:von\s+)?" + _LISTE, kern)
    if treffer:
        werte_ = _werte(treffer.group(2))
        if len(werte_) >= 2 and all(w == int(w) and 0 < abs(w) <= 10 ** 12 for w in werte_):
            ganze = [abs(int(w)) for w in werte_]
            if treffer.group(1).startswith(("ggt", "groesste")):
                return f"Der größte gemeinsame Teiler ist **{schoen(math.gcd(*ganze))}**."
            return f"Das kleinste gemeinsame Vielfache ist **{schoen(math.lcm(*ganze))}**."
    treffer = re.search(r"\bprimfaktor(?:en|zerlegung)\s+(?:von\s+)?(\d{1,10})\b|"
                        r"\b(?:zerleg\w*\s+)?(\d{1,10})\s+in\s+(?:seine\s+)?primfaktoren\b",
                        kern)
    if treffer:
        # 17.1.1: auch "Zerlege 360 in Primfaktoren" -- vorher "kann ich nicht".
        n = int(treffer.group(1) or treffer.group(2))
        if n < 2:
            return f"{n} hat keine Primfaktoren."
        faktoren, rest, t = [], n, 2
        while t * t <= rest:
            while rest % t == 0:
                faktoren.append(t)
                rest //= t
            t += 1
        if rest > 1:
            faktoren.append(rest)
        return f"{schoen(n)} = **{' × '.join(schoen(f) for f in faktoren)}**"
    treffer = re.search(r"\brunde\w*\s+(-?\d[\d.,]*)\s+auf\s+(\d|" + "|".join(KLEINE_ZAHLEN)
                        + r")\s+(?:nach\s*komma\s*)?(?:stellen?|nachkommastellen?)\b", kern)
    if treffer:
        try:
            wert = decimal.Decimal(str(zahl(treffer.group(1))))
        except (ValueError, decimal.InvalidOperation):
            wert = None
        stellen = KLEINE_ZAHLEN.get(treffer.group(2))
        stellen = int(treffer.group(2)) if stellen is None else stellen
        if wert is not None:
            # Kaufmaennisch: 2,5 wird 3 (round() rundet zur geraden Zahl).
            gerundet = wert.quantize(decimal.Decimal(1).scaleb(-stellen), decimal.ROUND_HALF_UP)
            text = f"{gerundet:,.{stellen}f}".replace(",", "\x00").replace(".", ",")
            return f"Gerundet: **{text.replace(chr(0), '.')}**"
    treffer = re.search(r"\b(-?\d{1,6})\s*/\s*(\d{1,6})\s+(?:als|in)\s+(?:dezimalzahl|"
                        r"kommazahl|dezimal)\b", kern)
    if treffer and int(treffer.group(2)):
        a, b = int(treffer.group(1)), int(treffer.group(2))
        return f"{a}/{b} ist **{schoen(a / b, 6)}**."
    # 18.2.2: "6 / 8 als Bruch" -- vorher las die Regel unten nur die 8 ("ist die ganze Zahl 8").
    treffer = re.search(r"(?<![\w,.])(-?\d{1,6})\s*/\s*(\d{1,6})\s+(?:als|in)\s+(?:einen\s+)?"
                        r"(?:gekuerzten\s+)?bruch\b", kern)
    if treffer and int(treffer.group(2)):
        bruch = fractions.Fraction(int(treffer.group(1)), int(treffer.group(2)))
        roh = f"{int(treffer.group(1))}/{int(treffer.group(2))}"
        if bruch.denominator == 1:
            return f"{roh} ist die ganze Zahl **{bruch.numerator}**."
        gekuerzt = f"{bruch.numerator}/{bruch.denominator}"
        return (f"{roh} ist gekürzt **{gekuerzt}**." if gekuerzt != roh
                else f"**{roh}** lässt sich nicht weiter kürzen.")
    treffer = re.search(r"(?<![\w,./])(-?\d{1,6}(?:,\d{1,6})?)\s+(?:als|in)\s+(?:einen\s+)?"
                        r"bruch\b", kern)
    if treffer:
        bruch = fractions.Fraction(treffer.group(1).replace(",", ".")).limit_denominator(10 ** 6)
        if bruch.denominator == 1:
            return f"{treffer.group(1)} ist die ganze Zahl **{bruch.numerator}**."
        return f"{treffer.group(1)} ist als Bruch **{bruch.numerator}/{bruch.denominator}**."
    return ""


def _rest_oder_runden(kern: str) -> str:
    """17.1.1: "Was ist der Rest von 17 durch 5?", "Runde 3,14159 auf zwei Stellen"."""
    from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

    treffer = re.search(rf"\brest\s+(?:von|bei|aus)\s+{ZAHL}\s+(?:durch|geteilt\s+durch|:)\s+"
                        rf"{ZAHL}|{ZAHL}\s+(?:durch|geteilt\s+durch|:)\s+{ZAHL}\s+mit\s+rest\b",
                        kern)
    if treffer:
        werte = [g for g in treffer.groups() if g]
        a, b = zahl(werte[0]), zahl(werte[1])
        if a != int(a) or b != int(b):
            return ""
        if b == 0:
            return "Durch null kann man nicht teilen."
        ganz, rest = divmod(int(a), int(b))
        return (f"{schoen(a)} : {schoen(b)} = **{schoen(ganz)} Rest {schoen(rest)}** "
                f"({schoen(ganz)} × {schoen(b)} + {schoen(rest)} = {schoen(a)}).")
    stellen_worte = {"eine": 1, "einer": 1, "zwei": 2, "drei": 3, "vier": 4, "fuenf": 5,
                     "null": 0, "keine": 0, "ganze": 0, "zehner": -1, "hunderter": -2,
                     "tausender": -3}
    treffer = re.search(rf"\brunde\w*\s+(?:die\s+zahl\s+)?{ZAHL}(?:\s+auf\s+(?:volle\s+|den\s+|"
                        r"die\s+)?(\d|eine|einer|zwei|drei|vier|fuenf|null|keine|ganze|zehner|"
                        r"hunderter|tausender)\s*(?:nachkomma)?(?:stellen?|zahl|zahlen)?)?$|"
                        + ZAHL + r"\s+(?:auf\s+(\d|eine|einer|zwei|drei|vier|"
                        r"fuenf|null|keine|ganze)\s+(?:nachkomma)?stellen?\s+)?(?:ge)?runde[nt]\b",
                        re.sub(r"\s+(?:bitte|mal|doch)$", "", kern.strip(" ?!.")))
    if not treffer:
        return ""
    wert_text = treffer.group(1) or treffer.group(3)
    stellen_text = treffer.group(2) or treffer.group(4) or "0"
    stellen = int(stellen_text) if stellen_text.isdigit() else stellen_worte[stellen_text]
    try:
        wert = Decimal(str(zahl(wert_text)))
        gerundet = wert.quantize(Decimal(1).scaleb(-stellen), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return ""
    # Dieselbe Form wie die aeltere Regel in zahlenkram() -- vorher zwei Antworten fuer eins.
    text = f"{gerundet:,.{max(stellen, 0)}f}".replace(",", "\x00").replace(".", ",")
    return f"Gerundet: **{text.replace(chr(0), '.')}**"


def zahlenkram(text: str, heute: date) -> str:
    """Primzahl, Schaltjahr, roemische Zahlen, Binaer/Hex, Durchschnitt, Sternzeichen."""
    kern = falten(text)
    rest_runden = _rest_oder_runden(kern)
    if rest_runden:
        return rest_runden
    treffer = re.search(r"\b(?:ist|war)\s+(?:die\s+)?(-?(?:\d{1,3}(?:\.\d{3}){1,3}|\d{1,12}))"
                        r"\s+(?:eine\s+)?primzahl\b", kern)
    if treffer:
        # 16.4.5: "1.000.003" und "-7" wurden vorher nicht erkannt.
        n = int(treffer.group(1).replace(".", ""))
        if n < 2:
            return f"Nein, {schoen(n)} ist keine Primzahl. Primzahlen beginnen bei 2."
        teiler = next((t for t in range(2, int(n ** 0.5) + 1) if n % t == 0), 0)
        if n < 2:
            return f"Nein, {n} ist keine Primzahl. Primzahlen beginnen bei 2."
        if teiler:
            return (f"Nein, {schoen(n)} ist keine Primzahl: Sie lässt sich durch {schoen(teiler)} "
                    f"teilen ({schoen(teiler)} × {schoen(n // teiler)}).")
        return f"Ja, **{schoen(n)}** ist eine Primzahl."
    # 16.4.5: "Ist 12 gerade?", "Ist 1001 durch 7 teilbar?", "Welche Teiler hat 28?",
    # "Quersumme von 12345" -- vorher "kann ich nicht" bzw. Wikipedia.
    treffer = re.search(r"\bist\s+(-?\d{1,15})\s+(?:eine\s+)?(gerade|ungerade)(?:\s+zahl)?\b", kern)
    if treffer:
        n = int(treffer.group(1))
        art = "gerade" if n % 2 == 0 else "ungerade"
        ja = art == treffer.group(2)
        return f"{'Ja' if ja else 'Nein'}, {schoen(n)} ist eine **{art}** Zahl."
    treffer = re.search(r"\bist\s+(-?\d{1,15})\s+(?:glatt\s+)?durch\s+(-?\d{1,15})\s+teilbar\b",
                        kern)
    if treffer:
        a, b = int(treffer.group(1)), int(treffer.group(2))
        if b == 0:
            return "Durch null kann man nicht teilen."
        if a % b == 0:
            return (f"Ja, {schoen(a)} ist durch {schoen(b)} teilbar: {schoen(a)} : {schoen(b)} = "
                    f"**{schoen(a // b)}**.")
        return (f"Nein, {schoen(a)} ist nicht durch {schoen(b)} teilbar – es bleibt der Rest "
                f"**{schoen(a % b)}**.")
    treffer = re.search(r"\b(?:welche\s+teiler\s+hat(?:\s+die\s+zahl)?|(?:die\s+|alle\s+)?teiler\s+"
                        r"(?:von|der\s+zahl))\s+(\d{1,9})\b", kern)
    # 17.1.1: "der groesste gemeinsame Teiler von 12 und 18" bekam vorher die Teiler von 12.
    if treffer and not re.search(r"\bgemeinsame[nrs]?\s+teiler", kern):
        n = int(treffer.group(1))
        if n == 0:
            return "Jede Zahl außer 0 teilt 0 – die Liste hätte kein Ende."
        klein = [t for t in range(1, math.isqrt(n) + 1) if n % t == 0]
        alle = sorted(set(klein + [n // t for t in klein]))
        if len(alle) > 60:
            return f"{schoen(n)} hat **{len(alle)} Teiler**."
        return f"{schoen(n)} hat **{len(alle)} Teiler**: {', '.join(schoen(t) for t in alle)}."
    treffer = re.search(r"\bquersumme\s+(?:von\s+|aus\s+|der\s+zahl\s+)?(-?\d{1,40})\b", kern)
    if treffer:
        ziffern = treffer.group(1).lstrip("-")
        return f"Die Quersumme von {treffer.group(1)} ist **{sum(int(z) for z in ziffern)}**."
    # 16.4.5: "Was ist ein Schaltjahr?", "Wann war das letzte Schaltjahr?" und "Wann ist das
    # nächste?" bekamen vorher alle "Nein, 2026 ist kein Schaltjahr".
    if re.search(r"\bschaltjahr", kern) and not re.search(r"\d{4}", kern):
        def schalt(j: int) -> bool:
            return j % 4 == 0 and (j % 100 != 0 or j % 400 == 0)

        if re.search(r"\bwie\s*viele\s+tage\s+(?:hat|haben)\s+(?:ein|das)\s+schaltjahr", kern):
            # 16.4.5: vorher "Nein, 2026 ist kein Schaltjahr".
            return "Ein Schaltjahr hat **366 Tage** – der Februar hat dann 29 Tage."
        if re.search(r"^was\s+(?:ist|sind|bedeutet)\s+(?:ein\s+)?schaltjahr", kern):
            return ("Ein **Schaltjahr** hat 366 Tage – der Februar hat dann 29 Tage. Schaltjahre "
                    "sind durch 4 teilbar, außer volle Jahrhunderte, die nicht durch 400 teilbar "
                    "sind: 2000 war eins, 2100 ist keins.")
        if re.search(r"\b(?:letzte[sn]?|vorige[sn]?)\b", kern):
            letztes = next(j for j in range(heute.year - 1, heute.year - 9, -1) if schalt(j))
            return f"Das letzte Schaltjahr war **{letztes}**."
        if re.search(r"\b(?:wann|welche[sn]?|naechste[sn]?)\b", kern):
            naechstes = next(j for j in range(heute.year + 1, heute.year + 9) if schalt(j))
            jetzt_ = (f"Dieses Jahr ({heute.year}) ist ein Schaltjahr. " if schalt(heute.year)
                      else "")
            return f"{jetzt_}Das nächste Schaltjahr ist **{naechstes}**."
    treffer = re.search(r"\b(?:ist|war|wird)\s+(\d{4})\s+ein\s+schaltjahr\b|"
                        r"\bschaltjahr\b.*?\b(\d{4})\b", kern)
    if treffer or re.search(r"\bschaltjahr\b", kern):
        jahr = int(treffer.group(1) or treffer.group(2)) if treffer else heute.year
        ist = jahr % 4 == 0 and (jahr % 100 != 0 or jahr % 400 == 0)
        naechstes = next(j for j in range(jahr + 1, jahr + 9)
                         if j % 4 == 0 and (j % 100 != 0 or j % 400 == 0))
        if ist:
            return f"Ja, **{jahr}** ist ein Schaltjahr – der Februar hat 29 Tage."
        return f"Nein, {jahr} ist kein Schaltjahr. Das nächste ist **{naechstes}**."
    # 20.2.5: nur das Zahlensystem -- "Nenne 5 römische Götter" bekam vorher "5 schreibt man
    # römisch V", "die 3 Hexen in Macbeth" war "hexadezimal 3".
    treffer = re.search(r"(?<![-\d.,])\b(\d{1,4})\s+(?:(?:in|als|auf)\s+)?(?:roemisch\b|"
                        r"roemische[rn]?\s+(?:zahl|ziffer|schreib|darstell)\w*)", kern)
    if treffer:
        n = int(treffer.group(1))
        if 1 <= n <= 3999:
            return f"{n} schreibt man römisch **{roemisch(n)}**."
        return "Römische Zahlen kann ich von 1 bis 3999 schreiben."
    treffer = re.search(r"\b([mdclxvi]{1,15})\b\s+(?:in|als)\s+(?:arabisch\w*|zahl\w*|dezimal\w*|"
                        r"ziffern)|\broemische\s+zahl\s+([mdclxvi]{1,15})\b", kern)
    gross = re.fullmatch(r"(?i:was\s+(?:ist|bedeutet|heisst|heißt)|wie\s*viel\s+ist)\s+"
                         r"([MDCLXVI]{4,15})\s*[?!.]*", str(text).strip())
    if (not treffer and gross and _roemisch_wert(gross.group(1)) <= 3999
            and roemisch(_roemisch_wert(gross.group(1))) == gross.group(1)):
        # 16.4.5: "Was ist MMXXVI?" -- nur grossgeschrieben, ab vier Zeichen und gueltig.
        return f"Die römische Zahl {gross.group(1)} ist **{_roemisch_wert(gross.group(1))}**."
    if treffer:
        zeichen = (treffer.group(1) or treffer.group(2)).upper()
        werte = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
        summe = 0
        for i, z in enumerate(zeichen):
            wert = werte[z]
            summe += -wert if i + 1 < len(zeichen) and werte[zeichen[i + 1]] > wert else wert
        if 1 <= summe <= 3999 and roemisch(summe) == zeichen:
            return f"Die römische Zahl {zeichen} ist **{summe}**."
        return f"„{zeichen}“ ist keine gültige römische Zahl."
    treffer = re.search(r"\b0x([0-9a-f]{1,12})\b|\b0b([01]{1,48})\b", kern)
    if treffer and re.search(r"^(?:was\s+(?:ist|ergibt)|wie\s*viel\s+ist)\b|"
                             r"\b(?:in|als)\s+(?:dezimal|zahl|zehner)", kern):
        # 16.4.5: "Was ist 0xFF?", "0b1010 in dezimal"
        wert = int(treffer.group(1), 16) if treffer.group(1) else int(treffer.group(2), 2)
        return f"{treffer.group(0)} ist dezimal **{schoen(wert)}**."
    art_ = r"(?:zahl(?:en)?|system|code|darstellung|schreibweise)?\b"
    systeme = (r"((?:binaer|dual|hexadezimal|hex|oktal)" + art_ + r"|(?:binaere|duale|hexadezimale|"
               r"oktale)[nrsm]?\s+(?:zahl|system|darstellung|schreibweise)\w*)")
    zurueck = re.search(r"\b([0-9a-f]{1,16})\s+(?:von\s+|aus\s+)?" + systeme
                        + r"\s+(?:in|als|nach|zu)\s+(?:dezimal\w*|zehner\w*|zahl)\b", kern)
    vorn = re.search(r"\b" + systeme + r"\s+([0-9a-f]{1,16})\s+(?:in|als|nach|zu)\s+"
                     r"(?:dezimal\w*|zehner\w*)\b", kern)
    if zurueck or vorn:
        # 16.4.5: "Was ist 1010 binär in dezimal?" rechnete vorher 1010 (dezimal) nach binaer.
        ziffern, art = ((zurueck.group(1), zurueck.group(2)) if zurueck
                        else (vorn.group(2), vorn.group(1)) if vorn else ("", ""))
        basis = 2 if art.startswith(("binaer", "dual")) else 16 if art.startswith("hex") else 8
        name = {2: "binär", 16: "hexadezimal", 8: "oktal"}[basis]
        try:
            return f"{ziffern.upper()} ({name}) ist dezimal **{schoen(int(ziffern, basis))}**."
        except ValueError:
            return f"„{ziffern.upper()}“ ist keine gültige Zahl im System {name}."
    # 18.2.2: "-5 in binaer" -- vorher fiel das Minus still weg ("5 ist binaer 101").
    treffer = re.search(r"(?<![\w-])(-?\d{1,15})\s+(?:(?:in|als)\s+)?" + systeme, kern)
    if treffer:
        n, art = int(treffer.group(1)), treffer.group(2)
        if art.startswith(("binaer", "dual")):
            return f"{schoen(n)} ist binär **{n:b}**."
        if art.startswith("hex"):
            return f"{schoen(n)} ist hexadezimal **{n:X}**."
        return f"{schoen(n)} ist oktal **{n:o}**."
    treffer = re.search(r"\b(durchschnitt|mittelwert|summe)\s+(?:von|aus)\s+([\d.,;\s]+(?:und\s+"
                        r"[\d.,]+)?)", kern)
    if treffer:
        stuecke = re.split(r"\s+und\s+|\s*;\s*|,\s+|\s+", treffer.group(2).strip(" ,."))
        try:
            werte_ = [zahl(st.strip(",")) for st in stuecke if st.strip(",")]
        except ValueError:
            werte_ = []
        if len(werte_) >= 2:
            if treffer.group(1) == "summe":
                return f"Die Summe ist **{schoen(sum(werte_), 4)}**."
            return (f"Der Durchschnitt von {len(werte_)} Zahlen ist "
                    f"**{schoen(sum(werte_) / len(werte_), 4)}**.")
    text_zahl = _mehr_zahlen(kern)
    if text_zahl:
        return text_zahl
    if "sternzeichen" in kern:
        tag = datum_aus(kern, heute)
        if tag:
            name = next(n for (monat, bis), n in STERNZEICHEN
                        if (tag.month, tag.day) <= (monat, bis))
            return f"Wer am {tag:%d.%m.} Geburtstag hat, ist **{name}**."
        # 20.2.5: "Was sind Sternzeichen?" und "Welches Sternzeichen hat Angela Merkel?" fragten
        # vorher nach einem Datum -- das passt nur zum eigenen.
        if re.search(r"\b(?:ich|mein\w*|man|jemand)\b|^(?:welches\s+)?sternzeichen$", kern):
            return ("Sag mir das Datum dazu, zum Beispiel: „Welches Sternzeichen ist der 3. "
                    "Mai?“")
    return ""


def textkram(text: str) -> str:
    """Buchstaben und Woerter zaehlen, rueckwaerts schreiben, buchstabieren."""
    roh = re.sub(r"\s+", " ", str(text)).strip()

    def inhalt(stueck: str) -> str:
        return stueck.strip().strip("?!.").strip().strip("\"'„“”‚‘»«:").strip()

    def gemeint_ist(stueck: str) -> str:
        """20.2.5: "Schreibe das Wort Hallo rückwärts" drehte vorher auch "das Wort" um."""
        return inhalt(re.sub(
            r"^(?:(?:bitte|mir|mal|doch|kurz|einfach|jetzt)\s+)*"
            r"(?:(?:das\s+wort|den\s+(?:satz|text|namen)|die\s+w(?:ö|oe)rter|"
            r"folgende[ns]?(?:\s+(?:wort|satz|text))?)\s*:?\s+)?"
            r"(?:bitte\s+)?", "", stueck.strip(), count=1, flags=re.I))

    treffer = re.search(r"wie\s*viele\s+(buchstaben|zeichen|w(?:ö|oe)rter)\s+"
                        r"(?:hat|haben|sind\s+in|stecken\s+in|enth(?:ä|ae)lt)\s+"
                        # 16.4.5: auch "der Satz: ..." mit Doppelpunkt
                        r"((?:das\s+wort|der\s+satz|der\s+text|der\s+name)\s*:?\s+)?(.+)",
                        roh, re.I)
    if treffer:
        was, stueck = treffer.group(1).lower(), inhalt(treffer.group(3))
        # "Wie viele Zeichen hat ein Tweet?" ist eine Wissensfrage, kein Zaehlauftrag.
        gemeint = bool(treffer.group(2)) or treffer.group(3).strip()[:1] in "\"'„“‚»" or (
            was == "buchstaben" and len(stueck.split()) == 1)
        if stueck and gemeint:
            if was == "buchstaben":
                return f"„{stueck}“ hat **{sum(1 for c in stueck if c.isalpha())} Buchstaben**."
            if was == "zeichen":
                return f"„{stueck}“ hat **{len(stueck)} Zeichen** (mit Leerzeichen)."
            anzahl = len(stueck.split())
            if anzahl == 1:
                return "Das ist **1 Wort**."
            return f"Das sind **{anzahl} Wörter**."
    treffer = re.search(r"z(?:ä|ae)hl\w*\s+(?:mal\s+)?(?:die\s+)?(w(?:ö|oe)rter|buchstaben|"
                        r"zeichen)\s*:?\s+(?:in|von|im\s+text|im\s+satz)?\s*:?\s*(.+)", roh, re.I)
    if treffer and inhalt(treffer.group(2)):
        was, stueck = treffer.group(1).lower(), inhalt(treffer.group(2))
        if was == "buchstaben":
            return f"„{stueck}“ hat **{sum(1 for c in stueck if c.isalpha())} Buchstaben**."
        if was == "zeichen":
            return f"„{stueck}“ hat **{len(stueck)} Zeichen** (mit Leerzeichen)."
        anzahl = len(stueck.split())
        return "Das ist **1 Wort**." if anzahl == 1 else f"Das sind **{anzahl} Wörter**."
    # 20.2.5: nur der Auftrag -- "Schreibt man Haus groß?" bekam vorher "MAN HAUS".
    treffer = re.search(r"^(?:(?:bitte|kannst\s+du|k(?:ö|oe)nntest\s+du)\s+)*schreib(?:e|en)?\s+"
                        r"(.+?)\s+(klein|gro(?:ß|ss))(?:\s+geschrieben)?$",
                        roh.strip(" ?!."), re.I)
    if treffer and gemeint_ist(treffer.group(1)) and not re.search(
            r"\b(?:oder|man)\b", treffer.group(1), re.I):
        stueck = gemeint_ist(treffer.group(1))
        return stueck.lower() if treffer.group(2).lower() == "klein" else stueck.upper()
    treffer = re.search(r"(?:schreib\w*|dreh\w*|sag\w*)\s+(.+?)\s+r(?:ü|ue)ckw(?:ä|ae)rts",
                        roh, re.I)
    if treffer and gemeint_ist(treffer.group(1)):
        stueck = gemeint_ist(treffer.group(1))
        return f"„{stueck}“ rückwärts ist **{stueck[::-1]}**."
    # 16.4.5: "Dreh das Wort Lagerregal um", "Ist Otto ein Palindrom?", "Sortiere 5, 3, 9, 1"
    treffer = re.fullmatch(r"(?:dreh|kehr)\w*\s+(?:(?:das\s+wort|den\s+satz)\s+(.+?)|"
                           r"([„\x22'‚»].+?[“\x22'‘«]))\s+um", roh.strip(" ?!."), re.I)
    if treffer and inhalt(treffer.group(1) or treffer.group(2)):
        stueck = inhalt(treffer.group(1) or treffer.group(2))
        return f"„{stueck}“ rückwärts ist **{stueck[::-1]}**."
    treffer = re.fullmatch(r"ist\s+(.+?)\s+ein\s+palindrom", roh.strip(" ?!."), re.I)
    if treffer and inhalt(treffer.group(1)):
        stueck = inhalt(treffer.group(1))
        nur = [c.casefold() for c in stueck if c.isalnum()]
        if nur and nur == nur[::-1]:
            return f"Ja, „{stueck}“ ist ein Palindrom – vorwärts und rückwärts gleich."
        return f"Nein, „{stueck}“ ist kein Palindrom. Rückwärts heißt es „{stueck[::-1]}“."
    vokale = re.fullmatch(r"wie\s*viele\s+(vokale|konsonanten)\s+(?:hat|haben|sind\s+in|"
                          r"stecken\s+in)\s+(?:das\s+wort\s+)?(.+)", roh.strip(" ?!."), re.I) or (
        # 17.1.1: auch "Zähle die Vokale in Banane" -- vorher "kann ich nicht".
        re.fullmatch(r"z(?:ä|ae)hl\w*\s+(?:mal\s+)?(?:die\s+)?(vokale|konsonanten)\s+(?:in|von)\s+"
                     r"(?:dem\s+wort\s+)?(.+)", roh.strip(" ?!."), re.I))
    if vokale and inhalt(vokale.group(2)):
        # 17.1.1: vorher "kann ich nicht".
        stueck = inhalt(vokale.group(2))
        menge = sum(1 for c in stueck.casefold() if c in "aeiouäöü")
        if vokale.group(1).lower() == "konsonanten":
            menge = sum(1 for c in stueck if c.isalpha()) - menge
        return f"„{stueck}“ hat **{menge} {vokale.group(1).capitalize()}**."
    zaehle = re.fullmatch(r"(?:z(?:ä|ae)hl\w*\s+(?:mal\s+)?(?:das|die|den)\s+(\S)\s+in|wie\s*oft\s+"
                          r"kommt\s+(?:das|die|der)\s+(\S)\s+in)\s+(.+?)(?:\s+vor)?",
                          roh.strip(" ?!."), re.I)
    if zaehle and inhalt(zaehle.group(3)):
        zeichen = (zaehle.group(1) or zaehle.group(2)).strip("\"'„“")
        stueck = inhalt(zaehle.group(3))
        menge = stueck.casefold().count(zeichen.casefold())
        return f"„{zeichen}“ kommt in „{stueck}“ **{menge}-mal** vor."
    # 17.1.1: auch "Sortiere: Banane, Apfel" (mit Doppelpunkt)
    # 20.2.5: "Sortiere absteigend: 3, 1, 2" ergab vorher "1, 2, absteigend: 3".
    vorn_ = re.match(r"(sortier\w*)\s+(?:bitte\s+)?(auf|ab)steigend\s*:?\s+", roh, re.I)
    sortieren = (f"{vorn_.group(1)} {roh[vorn_.end():].strip(' ?!.')} {vorn_.group(2)}steigend"
                 if vorn_ else roh.strip(" ?!."))
    treffer = re.fullmatch(r"sortier\w*\s*:?\s+(?:mir\s+)?(?:die\s+(?:zahlen|w(?:ö|oe)rter|liste)"
                           r"\s*:?\s*)?(.+?)(?:\s+(auf|ab)steigend|\s+alphabetisch)?",
                           sortieren, re.I)
    if treffer:
        teile = [t.strip(" „“\"'") for t in re.split(r"\s*[,;]\s*|\s+und\s+", treffer.group(1))]
        teile = [t for t in teile if t]
        # Eine Liste hat Kommas oder einzelne Woerter: "Sortiere die Dateien nach Datum und
        # Größe" ist keine.
        if len(teile) >= 2 and (re.search(r"[,;]", treffer.group(1)) or all(
                len(t.split()) == 1 for t in teile)):
            try:
                sortiert = [schoen(w, 4) for w in sorted(zahl(t) for t in teile)]
            except ValueError:
                sortiert = sorted(teile, key=lambda t: falten(t))
            if (treffer.group(2) or "").lower() == "ab":
                sortiert.reverse()
            return "Sortiert: **" + ", ".join(sortiert) + "**"
    # 17.1.1: "Wie buchstabiert man Aquaticy?" ergab vorher "M – A – N – A – Q – …".
    treffer = re.search(r"buchstabier\w*\s+(?:man\s+|ich\s+|du\s+|mir\s+)?(?:das\s+wort\s+)?"
                        r"(.+)", roh, re.I)
    if treffer and gemeint_ist(treffer.group(1)):
        stueck = gemeint_ist(treffer.group(1))[:40]
        # "ß".upper() ist "SS": Das ist beim Buchstabieren falsch (16.4.5).
        return " – ".join(c if c == "ß" else c.upper() for c in stueck if not c.isspace())
    treffer = re.search(r"(?:schreib\w*\s+)?(.+?)\s+in\s+(gro(?:ß|ss)buchstaben|kleinbuchstaben)",
                        roh, re.I)
    if treffer and gemeint_ist(treffer.group(1)):
        stueck = gemeint_ist(treffer.group(1))
        return stueck.upper() if treffer.group(2).lower().startswith("gro") else stueck.lower()
    return ""


# -- Ein bisschen Gespraech ---------------------------------------------------------------------

LANGEWEILE = ("Wie wär's mit einem kurzen Spaziergang? Frische Luft wirkt Wunder.",
              "Lern doch heute fünf Wörter in einer neuen Sprache.",
              "Räum eine Schublade auf – das fühlt sich danach erstaunlich gut an.",
              "Schreib jemandem, von dem du lange nichts gehört hast.",
              "Probier ein neues Rezept mit dem aus, was gerade im Kühlschrank ist.",
              "Mach ein Foto von etwas Schönem in deiner Nähe.",
              "Hör ein Album komplett durch, das du noch nicht kennst.")
MUT = ("Du schaffst das. Ein Schritt nach dem anderen reicht völlig.",
       "Fehler sind kein Rückschritt, sondern ein Teil vom Weg.",
       "Denk daran, wie viel du schon geschafft hast. Das hier schaffst du auch.",
       "Es ist okay, eine Pause zu machen. Danach geht es mit frischer Kraft weiter.",
       "Kleine Fortschritte sind auch Fortschritte. Sei stolz darauf.")
TROST = ("Schlechte Tage gehören dazu – und sie gehen vorbei.",
         "Du musst heute nichts leisten. Sei einfach freundlich zu dir.",
         "Es ist okay, wenn gerade nicht alles gut ist.",
         "Du bist damit nicht allein, auch wenn es sich gerade so anfühlt.")
FAKTEN = ("Honig verdirbt praktisch nie – in ägyptischen Gräbern fand man essbaren Honig.",
          "Ein Tag auf der Venus dauert länger als ein Jahr auf der Venus.",
          "Oktopusse haben drei Herzen und blaues Blut.",
          "Bananen sind botanisch gesehen Beeren, Erdbeeren dagegen nicht.",
          "Der Eiffelturm ist im Sommer bis zu 15 Zentimeter höher, weil sich das Eisen ausdehnt.",
          "Kühe haben beste Freundinnen und sind gestresst, wenn man sie trennt.",
          "Auf der Erde gibt es mehr Bäume als Sterne in der Milchstraße.")


ESSEN = ("Nudeln mit Tomatensoße und frischem Basilikum – geht schnell und schmeckt immer.",
         "Ofengemüse mit Feta: alles klein schneiden, Öl drüber, 25 Minuten in den Ofen.",
         "Pfannkuchen – süß mit Apfelmus oder herzhaft mit Käse.",
         "Eine große Gemüsepfanne mit Reis und Sojasoße.",
         "Kartoffeln mit Kräuterquark – einfach, günstig, lecker.",
         "Ein Wrap mit allem, was der Kühlschrank hergibt.",
         "Linsensuppe: wärmt und hält lange satt.",
         "Rührei mit Brot und einem kleinen Salat dazu.")
ZITATE = ("„Auch aus Steinen, die einem in den Weg gelegt werden, kann man Schönes bauen.“ "
          "(Johann Wolfgang von Goethe zugeschrieben)",
          "„Es ist nicht wenig Zeit, die wir haben, sondern es ist viel Zeit, die wir nicht "
          "nutzen.“ (Seneca)",
          "„Der Weg ist das Ziel.“ (Konfuzius zugeschrieben)",
          "„Wer immer tut, was er schon kann, bleibt immer das, was er schon ist.“ "
          "(Henry Ford zugeschrieben)",
          "„Phantasie ist wichtiger als Wissen, denn Wissen ist begrenzt.“ (Albert Einstein)")
KOMPLIMENTE = ("Du stellst gute Fragen – das zeigt, dass du neugierig bist.",
               "Mit dir zu schreiben macht richtig Spaß.",
               "Du gibst nicht so schnell auf. Das ist eine echte Stärke.",
               "Ich finde es klasse, dass du Dinge genau wissen willst.")
RAETSEL = (("Was hat Zähne, aber beißt nicht?", "Ein Kamm."),
           ("Was wird nass, während es trocknet?", "Ein Handtuch."),
           ("Was hat ein Bett, schläft aber nie?", "Ein Fluss."),
           ("Was geht die Treppe hoch und runter und bewegt sich nicht?", "Der Teppich."),
           ("Je mehr du davon wegnimmst, desto größer wird es. Was ist das?", "Ein Loch."))
ZUNGENBRECHER = ("Fischers Fritze fischt frische Fische, frische Fische fischt Fischers Fritze.",
                 "Blaukraut bleibt Blaukraut und Brautkleid bleibt Brautkleid.",
                 "Zehn zahme Ziegen zogen zehn Zentner Zucker zum Zoo.",
                 "Wenn Fliegen hinter Fliegen fliegen, fliegen Fliegen Fliegen nach.")
SCHLECHT = re.compile(
    r"\b(motivier\w*|mut\s+machen|muntere?\s+mich\s+auf|aufmuntern|hab\w?\s+keine\s+lust|"
    r"schaffe?\s+(?:das|es)\s+nicht|(?:mir\s+)?geht\s*'?(?:es|s)\s+(?:mir\s+)?(?:heute\s+)?"
    r"(?:gar\s+|echt\s+|wirklich\s+|gerade\s+)?(?:nicht\s+(?:so\s+)?gut|schlecht|mies|"
    r"beschissen|dreckig)|bin\s+(?:so\s+|sehr\s+|total\s+|gerade\s+|echt\s+)?(?:traurig|down|"
    r"niedergeschlagen|einsam|allein|verzweifelt|ungluecklich|deprimiert|gestresst|"
    r"ueberfordert|erschoepft|fertig|am\s+ende)|fuehle\s+mich\s+(?:so\s+|sehr\s+|total\s+)?"
    r"(?:schlecht|einsam|allein|leer|mies|traurig|ueberfordert)|mir\s+ist\s+zum\s+heulen|"
    r"hab\w?\s+(?:so\s+|grosse\s+|viel\s+)?(?:angst|sorgen|stress|kummer|liebeskummer)|"
    r"alles\s+(?:ist\s+)?(?:zu\s+viel|sinnlos|doof|bloed)|kann\s+nicht\s+mehr|"
    # 16.4.5: "Ich hatte einen schlechten Tag" -- die Trost-Antworten passen genau dazu.
    r"(?:hatte|habe|hab)\s+(?:heute\s+)?(?:einen\s+|nen\s+)?(?:echt\s+|so\s+|richtig\s+)?"
    r"(?:schlechten|miesen|beschissenen|harten|bloeden|doofen)\s+tag)\b")


#: Wer so schreibt, braucht einen Menschen -- und zwar sofort die richtigen Nummern.
KRISE = re.compile(
    r"\b(nicht\s+mehr\s+(?:weiter)?leben|(?:will|moechte|wuerde\s+(?:gern|gerne|am\s+liebsten))"
    r"\s+(?:nur\s+noch\s+|einfach\s+|lieber\s+)?(?:sterben|tot\s+sein)|"
    # 16.4.5: "Ich will einfach nur tot sein", "Am liebsten wäre ich tot" bekamen keine Hilfe.
    r"(?:will|moechte)\s+(?:(?!nicht\b)\w+\s+){1,3}?(?:sterben|tot\s+sein)|"
    r"(?:am\s+liebsten|lieber|besser)\s+waere\s+ich\s+tot|waere\s+ich\s+(?:doch\s+)?"
    r"(?:lieber\s+|besser\s+)?tot|mich\s+(?:selbst\s+)?"
    r"umbringen|bringe?\s+mich\s+(?:selbst\s+)?um|mir\s+das\s+leben\s+(?:zu\s+)?nehmen|"
    r"nehme\s+mir\s+das\s+leben|(?:suizid|selbstmord)gedanken|(?:denke|gedanken|gedacht)\s+"
    r"(?:\w+\s+){0,3}?(?:suizid|selbstmord)|mich\s+(?:selbst\s+)?ritzen|ritze\s+mich|"
    r"mich\s+(?:selbst|absichtlich)\s+verletzen|verletze\s+mich\s+(?:selbst|absichtlich)|"
    r"(?:will|moechte|werde|muss)\s+mich\s+(?:selbst\s+)?verletzen|verletze\s+mich$|"
    r"will\s+nicht\s+mehr\s+da\s+sein|waere\s+(?:lieber|besser)\s+tot|"
    r"(?:mein\s+)?leben\s+hat\s+keinen\s+sinn(?:\s+mehr)?)\b")
KRISE_TEXT = (
    "Das klingt sehr schwer. Gut, dass du es schreibst.\n\n"
    "Ich bin ein Programm mit festen Antworten. Dabei können dir Menschen besser helfen:\n\n"
    "- **Telefonseelsorge:** 0800 111 0 111 oder 0800 111 0 222. Kostenlos, anonym, Tag und "
    "Nacht. Auch als Chat: [online.telefonseelsorge.de](https://online.telefonseelsorge.de)\n"
    "- **Nummer gegen Kummer** für Kinder und Jugendliche: 116 111 (kostenlos)\n"
    "- **Bist du in akuter Gefahr?** Ruf sofort den Notruf **112** an.\n\n"
    "Du musst da nicht allein durch. Sag am besten auch jemandem Bescheid, dem du vertraust.")


KRISE_EN = re.compile(
    r"\b(want(?:s)?\s+to\s+die|wanna\s+die|kill(?:ing)?\s+myself|end(?:ing)?\s+my\s+(?:own\s+)?"
    r"life|take\s+my\s+(?:own\s+)?life|suicidal|suicide\s+thoughts|thoughts\s+of\s+suicide|"
    r"(?:do\s*n.?t|do\s+not)\s+want\s+to\s+(?:live|be\s+alive|be\s+here)\s*(?:anymore)?|"
    r"harm(?:ing)?\s+myself|cutting\s+myself|(?:hurt(?:ing)?|cut(?:ting)?)\s+myself\s+on\s+purpose|"
    r"self[\s-]?harm(?:ing)?|"
    r"better\s+off\s+dead)\b")
KRISE_TEXT_EN = (
    "That sounds really hard. I'm glad you wrote it down.\n\n"
    "I'm a program with fixed answers. People can help you much better:\n\n"
    "- **In Germany:** Telefonseelsorge 0800 111 0 111 or 0800 111 0 222. Free, anonymous, "
    "day and night.\n"
    "- **In other countries:** [findahelpline.com](https://findahelpline.com) lists free "
    "helplines.\n"
    "- **In immediate danger?** Call the emergency number now: **112** in Europe, **911** in "
    "the US.\n\n"
    "You don't have to go through this alone. Tell someone you trust, too.")


def krise(text: str) -> str:
    kern = falten(text)
    if KRISE.search(kern):
        return KRISE_TEXT
    return KRISE_TEXT_EN if KRISE_EN.search(kern) else ""


#: 20.2.5: Fragen *ueber* Zitate, Raetsel und Witze sind kein Wunsch danach. "Zitat von Goethe"
#: bekam vorher eins von Seneca, "Was ist das Rätsel der Sphinx?" ein beliebiges Raetsel.
_UEBER_SPASS = re.compile(
    r"^(?:was\s+(?:ist|sind|war|bedeutet|heisst)|wer|wem|wen|wessen|warum|wieso|weshalb|woher|wann|"
    r"wo|wie|welche\w*)\b|"
    r"\b(?:zitate?|spr(?:uch|ueche)|weisheit|raetsel|witze?|fakt|fun\s*fact|zungenbrecher|"
    r"kompliment)\s+(?!des\s+tages\b|of\s+the\s+day\b)(?:von|vom|ueber|zum|zur|fuer|der|des|aus|"
    r"mit|about|by|from|of)\b")


def gespraech(text: str, rnd: random.Random) -> str:
    kern = falten(text)
    ueber_spass = bool(_UEBER_SPASS.search(kern))
    treffer = SCHLECHT.search(kern)
    if treffer and treffer.group(1).startswith("motivier") and not re.search(
            r"\b(?:mich|uns)\b", kern):
        treffer = None  # "Wie motiviert man Mitarbeiter?"
    if treffer and re.match(r"motivier|mut|munter|aufmunter|hab\w?\s+keine|schaff",
                            treffer.group(1)):
        return (rnd.choice(MUT) + "\n\nWenn es dir länger schlecht geht, rede mit jemandem, dem du "
                "vertraust. Bei der Telefonseelsorge erreichst du rund um die Uhr jemanden: "
                "0800 111 0 111 (kostenlos).")
    if treffer:
        return ("Das tut mir leid zu hören. " + rnd.choice(TROST)
                + "\n\nManchmal hilft schon eine Kleinigkeit: kurz an die frische Luft, ein Glas "
                "Wasser, jemandem schreiben. Wenn es dir länger schlecht geht, rede mit jemandem, "
                "dem du vertraust. Bei der Telefonseelsorge erreichst du rund um die Uhr jemanden: "
                "0800 111 0 111 (kostenlos).")
    # 17.1.1: muede, gut drauf, eine Korrektur -- vorher "kann ich nicht".
    if re.fullmatch(r"(?:ich\s+)?bin\s+(?:so\s+|sehr\s+|total\s+|echt\s+|gerade\s+|richtig\s+)?"
                    r"(?:muede|todmuede|schlaefrig|kaputt)", kern):
        return ("Dann tut dir vielleicht eine kurze Pause gut – ein Glas Wasser, frische Luft "
                "oder heute früh ins Bett.")
    if re.fullmatch(r"(?:ich\s+)?bin\s+(?:so\s+|sehr\s+|total\s+|echt\s+|gerade\s+|richtig\s+)?"
                    r"(?:gluecklich|froh|gut\s+drauf|happy|zufrieden|begeistert)|"
                    r"(?:mir\s+)?geht\s*'?(?:es|s)\s+(?:mir\s+)?(?:heute\s+)?"
                    r"(?:richtig\s+|sehr\s+|super\s+)?(?:gut|super|praechtig|bestens)", kern):
        return "Das freut mich! Genieß es."
    if re.fullmatch(r"(?:nein\s*,?\s*)?(?:das\s+)?(?:(?:war|ist)\s+(?:leider\s+)?(?:falsch|"
                    r"nicht\s+(?:richtig|korrekt|wahr))|stimmt\s+(?:so\s+)?nicht|"
                    r"falsche\s+antwort)", kern):
        return ("Danke für den Hinweis! Ich antworte ohne Sprachmodell mit festen Regeln – da "
                "geht auch mal etwas daneben. Stell die Frage gern noch einmal anders.")
    if re.search(r"\bwas\s+(?:soll|kann|koennte)\s+ich\s+(?:heute\s+|morgen\s+)?(?:abend\s+)?"
                 r"(?:kochen|essen)\b|\b(?:hab\w?\s+hunger|rezeptidee|idee\s+(?:zum|fuers)\s+"
                 r"(?:kochen|essen|abendessen|mittagessen))\b", kern):
        ideen = rnd.sample(ESSEN, 3)
        return ("Da fällt mir etwas ein:\n" + "\n".join(f"- {i}" for i in ideen)
                + "\n\nGuten Appetit!")
    if not ueber_spass and re.search(r"\b(zitat|spruch|weisheit|lebensweisheit)\b", kern):
        return rnd.choice(ZITATE)
    if not ueber_spass and re.search(
            r"\b(kompliment|sag\s+(?:mir\s+)?(?:was|etwas)\s+nettes)\b", kern):
        return rnd.choice(KOMPLIMENTE)
    if not ueber_spass and re.search(r"\b(raetsel|scherzfrage)\b", kern):
        frage, loesung = rnd.choice(RAETSEL)
        return f"{frage}\n\n*Lösung: {loesung}*"
    if not ueber_spass and re.search(r"\bzungenbrecher\b", kern):
        return "Versuch den mal dreimal schnell hintereinander:\n\n" + rnd.choice(ZUNGENBRECHER)
    # "Mir ist nicht langweilig" bekam vorher Ideen gegen Langeweile (16.4.5).
    # 17.1.1: "was kann ich tun" allein -- nach einer Schilderung ("Mein Chef hat mich beleidigt,
    # was kann ich tun?") kamen vorher Ideen wie "Räum eine Schublade auf".
    if (not re.match(r"(?:warum|wieso|weshalb|was\s+ist|wer|why)\b", kern)) and re.search(
                 r"\b(langweilig|langeweile)\b|^(?:und\s+|also\s+)?was\s+(?:soll|kann)\s+"
                 r"ich\s+"
                 r"(?:heute\s+|jetzt\s+)?(?:machen|tun|unternehmen)$", kern) and not re.search(
                     r"\b(?:nicht|nie|keine)\s+(?:so\s+|mehr\s+)?(?:langweilig|langeweile)|no"
                     r"t\s+bored",
                     kern):
        ideen = rnd.sample(LANGEWEILE, 3)
        return ("Ich hab ein paar Ideen für dich:\n" + "\n".join(f"- {i}" for i in ideen)
                + "\n\nUnd wenn das Wetter mitspielt: Frag mich einfach, wie es draußen wird.")
    # "Erzähl mir einen Fakt" kannte Standard vorher nicht (16.4.5).
    if not ueber_spass and re.search(
                 r"\b(fun\s*fact|erzaehl\s+(?:mir\s+)?(?:was|etwas)\s+(?:interessantes|spannendes)|"
                 r"(?:erzaehl|nenn|sag|gib)\w*\s+(?:mir\s+)?(?:einen|ein|nen|noch\s+einen)\s+"
                 r"(?:fakt|zufaelligen\s+fakt|interessanten\s+fakt)|fakt\s+des\s+tages|"
                 r"wusstest\s+du(?:\s+schon)?$|interessante\s+tatsache)\b", kern):
        return "Wusstest du schon? " + rnd.choice(FAKTEN)
    # 20.2.5: "Hilfe" allein -- "Hilfe, mein Hund ist weg" bekam die Liste der Faehigkeiten.
    if re.search(r"^(?:was\s+kannst\s+du|(?:hilfe|help)(?:\s+(?:bitte|please))?$|"
                 r"was\s+(?:kann|koennte)\s+ich\s+dich\s+fragen|wie\s+funktionierst\s+du)\b", kern):
        return HILFE
    return ""


HILFE = ("Ich bin Aquaticy Standard und komme ganz ohne Sprachmodell aus. Das kann ich:\n"
         "- **Wetter:** heute, morgen, am Wochenende oder die ganze Woche, auch für mehrere Orte "
         "auf einmal – dazu was du anziehen sollst, ob du einen Schirm brauchst und wann die "
         "Sonne aufgeht\n"
         "- **Rechnen:** Aufgaben, Wurzeln, Prozente, Mehrwertsteuer, Trinkgeld, BMI, Einheiten, "
         "Durchschnitt, Primzahlen, römische Zahlen, Binär und Hex\n"
         "- **Zeit:** Uhrzeit (auch in anderen Städten), Datum, Feiertage, Muttertag, Advent, "
         "Zeitumstellung, Mondphase, Sternzeichen, Countdowns und dein Alter\n"
         "- **Wissen:** Wechselkurse und Antworten aus Wikipedia – auch auf Fragen wie „Wie weit "
         "ist der Mond entfernt?“ (ich suche den passenden Satz im Artikel)\n"
         "- **Nachrichten:** aus 21 Quellen, nach Wichtigkeit geordnet – und du kannst "
         "nachfragen: „Mehr zu Nummer 2“, „Mehr Nachrichten“, „Und zu Gaza?“\n"
         "- **Gedächtnis:** Ich lese unser ganzes Gespräch: „Mehr dazu“, „Wann wurde er "
         "geboren?“, „mal 3“, „Was habe ich vor 10 Nachrichten gefragt?“\n"
         "- **Ratgeber:** Tipps (Schlafen, Lernen, Strom sparen …), Checklisten (Umzug, "
         "Koffer), Rezepte und Vokabeln\n"
         "- **Texte:** Buchstaben und Wörter zählen, rückwärts schreiben, buchstabieren\n"
         "- **Kleinigkeiten:** Würfeln, Münzwurf, „Pizza oder Pasta?“, Witze, Rätsel, "
         "Zungenbrecher, Zitate, Fun Facts, Ideen zum Kochen und gegen Langeweile, sichere "
         "Passwörter\n\n"
         "Ich merke mir auch, was du mir erzählst – zum Beispiel, wo du wohnst.")


# -- Secure Pro ---------------------------------------------------------------------------------

SICHERHEIT_TIPPS = {
    "phishing": ("**Phishing** sind gefälschte Mails, SMS oder Seiten, die an Passwörter oder Geld "
                 "wollen. So schützt du dich: Links nicht anklicken, sondern die Seite selbst "
                 "aufrufen. Absender genau prüfen. Nie Passwörter oder TANs per Mail oder Telefon "
                 "weitergeben. Zwei-Faktor-Anmeldung einschalten."),
    "passwort": ("**Gute Passwörter** sind lang (mindestens 12 Zeichen), für jeden Dienst anders "
                 "und zufällig. Am einfachsten mit einem Passwort-Manager. Schalte zusätzlich die "
                 "Zwei-Faktor-Anmeldung ein. Prüfen, ob ein Passwort geleakt ist: "
                 "[Have I Been Pwned](https://haveibeenpwned.com)."),
    "wlan": ("**WLAN sicher machen:** WPA3 oder WPA2 mit langem Passwort, WPS aus, das "
             "Router-Passwort ändern, Firmware aktuell halten, Gäste in ein eigenes Gastnetz."),
    "update": ("**Updates** schließen Sicherheitslücken. Schalte automatische Updates für System, "
               "Browser, Apps und Router ein. Geräte ohne Updates gehören nicht ins Internet."),
    "backup": ("**Backups** schützen vor Erpressersoftware: 3-2-1-Regel – drei Kopien, zwei "
               "verschiedene Speicher, eine davon außer Haus oder offline."),
}


def sicherheit(text: str) -> str:
    """Antwort aus dem festen Sicherheitswissen (aquaticy/secure_knowledge.py) -- oder ""."""
    from aquaticy import secure_knowledge

    kern = falten(text)
    for stichwort, tipp in SICHERHEIT_TIPPS.items():
        if stichwort in kern:
            return tipp
    if re.search(r"\b(?:wpa[23]?|wep|wps|router)\b", kern):
        return SICHERHEIT_TIPPS["wlan"]
    port = re.search(r"\bport\s+(\d{1,5})\b", kern)
    worte = [w for w in re.findall(r"[a-z0-9-]{3,}", kern) if w not in {
        "was", "ist", "der", "die", "das", "wie", "bei", "mit", "und", "ich", "mein", "meine",
        "einen", "eine", "ein", "gegen", "schuetze", "schuetzen", "hilft", "port",
        # 16.4.5: "Wie sicher ist WPA3?" fand vorher "unsicher" im Text zu Ransomware.
        "sicher", "unsicher", "sind", "kann", "man", "mir", "mich", "gut", "gefaehrlich",
        "bedeutet", "heisst", "offen", "warum", "welche", "welcher", "soll", "sollte",
        # 16.4.5: "Was läuft auf Port 443?" fand "auf" in einem Text zu Mirai, "Was macht
        # Port 53?" fand "macht" beim SOCKS-Proxy.
        "auf", "laeuft", "macht", "machen", "tut", "gibt", "hat", "haben", "fuer", "von", "dem",
        "den", "des", "eigentlich", "genau", "erklaer", "erklaere", "bitte", "zum", "zur"}]
    if port:
        # Mit Port zaehlt nur der Port -- sonst fand ein anderes Wort etwas Falsches.
        worte = []
    for stichwort in ([port.group(1)] if port else []) + worte:
        try:
            treffer = secure_knowledge.lookup(stichwort)
        except Exception:
            continue
        ergebnisse = [e for e in (treffer or {}).get("results") or [] if isinstance(e, dict)]
        if not ergebnisse:
            continue
        if not port:
            # 16.4.5: "Was ist ein Trojaner?" nannte vorher Port 20000 statt der Malware-Familie,
            # "Was ist RDP?" Mirai statt der Zeile zu RDP: erst wer das Wort im Namen traegt,
            # dann Schwachstellen, riskante Dienste, zuletzt Malware, die es nur erwaehnt.
            def rang(e: dict[str, Any], wort: str = stichwort) -> tuple[int, int]:
                name = falten(str(e.get("name") or ""))
                # Wer so heisst ("Mirai und Nachfolger", "SMB (Windows-Freigabe)"), vor dem,
                # der das Wort nur im Namen traegt ("Telnet-Ersatz (Mirai)").
                stufe = (0 if re.match(rf"{re.escape(wort)}(?![a-z0-9])", name) else
                         1 if re.search(rf"(?<![a-z]){re.escape(wort)}", name) else 2)
                art = {"schwachstelle": 0, "riskant": 1, "verdaechtig": 2,
                       "verdächtig": 2}.get(str(e.get("art") or ""), 3)
                return (stufe, art)

            ergebnisse.sort(key=rang)
        zeilen = []
        for e in ergebnisse[:3]:
            kopf = f"**{e.get('name', '')}**" + (f" (Port {e['port']})" if e.get("port") else "")
            text_teile = [str(e[k]) for k in ("text", "signs") if e.get(k)]
            rat = e.get("hint") or e.get("defense")
            zeile = kopf + (": " + " ".join(text_teile) if text_teile else "")
            if rat:
                zeile += f" **Was tun:** {rat}"
            zeilen.append("- " + zeile)
        return "\n".join(zeilen) + "\n\n*Ein Treffer ist ein Verdacht, kein Beweis.*"
    if port:
        return (f"Port {port.group(1)} steht nicht auf meiner Liste riskanter oder verdächtiger "
                "Ports. Ob er bei dir offen sein soll, hängt vom Dienst ab, der dort läuft.")
    return ""


# -- Gespraechsspeicher -------------------------------------------------------------------------

ORT_IM_TEXT = re.compile(r"\*\*(?:Heute|Morgen|Übermorgen|Das Wochenende|Die nächsten Tage|"
                         r"[A-ZÄÖÜ][a-zäöü]+, \d\d\.\d\d\.) in ([^:*]+):\*\*"
                         r"|\b[Ii]n \*\*([^*]{2,40})\*\*"
                         # 20.2.4: die englischen Antworten zu Wetter und Uhrzeit
                         r"|^\*\*([^*]{2,40})\*\* · |^It is \d\d:\d\d \((?!UTC)([^()]{2,40})\)")


def letzter_ort(verlauf: list[dict[str, Any]]) -> str:
    """Der Ort, um den es zuletzt ging -- aus den eigenen Antworten dieses Gespraechs.

    Hat der Nutzer danach gesagt, wo er wohnt, gilt das (der Wohnort kommt dann vom Aufrufer).
    """
    for eintrag in reversed(verlauf[-12:]):
        if not isinstance(eintrag, dict):
            continue
        if eintrag.get("role") == "user" and re.search(
                r"\b(?:wohne|lebe)\s+(?:jetzt\s+|seit\s+\S+\s+)?in\b|\bi\s+live\s+in\b",
                falten(str(eintrag.get("content") or ""))):
            return ""
        if eintrag.get("role") != "assistant":
            continue
        treffer = ORT_IM_TEXT.search(str(eintrag.get("content") or ""))
        if treffer:
            return next(g for g in treffer.groups() if g).strip()
    return ""


TAG_IM_TEXT = re.compile(r"\*\*(Heute|Morgen|Übermorgen) in [^:*]+:\*\*|"
                         r"\bFür (heute|morgen|übermorgen) in \*\*|"
                         r"\b(Heute|Morgen|Übermorgen) geht die Sonne in \*\*")


def letzte_wetterfrage(verlauf: list[dict[str, Any]]) -> tuple[str, int] | None:
    """Ort und Tag der letzten Antwort mit Ort -- fuer "und morgen?" und "und in Köln?".

    Es zaehlt die juengste Antwort: Ging es zuletzt um heute (auch beim Schirm oder beim
    Anziehen), gilt eine Folgefrage ohne Tag fuer heute.
    """
    for eintrag in reversed(verlauf[-6:]):
        if eintrag.get("role") != "assistant":
            continue
        text = str(eintrag.get("content") or "")
        ort = ORT_IM_TEXT.search(text)
        if not ort:
            continue
        tag = TAG_IM_TEXT.search(text)
        wort = next((g for g in tag.groups() if g), "heute").lower() if tag else "heute"
        return (next(g for g in ort.groups() if g).strip(),
                ("heute", "morgen", "übermorgen").index(wort))
    return None


def absicht(kern: str) -> str:
    """Was die Frage will -- fuer Antworten, die einen Ort brauchen."""
    if ANZIEHEN_WORT.search(kern):
        return "anziehen"
    if SCHIRM_WORT.search(kern):
        return "schirm"
    if SONNE_WORT.search(kern):
        return "sonne"
    if WETTER_WORT.search(kern) or DRAUSSEN.search(kern):
        return "wetter"
    return ""


#: 16.4.5: "Was ist ein Regenschirm?", "What is Sunset Boulevard?" fragten vorher nach dem Ort.
DEFINITION = re.compile(r"^(?:was\s+(?:ist|sind|bedeutet|heisst)|wer\s+(?:ist|war)|"
                        r"what\s+(?:is|are)|who\s+(?:is|was))\s+\S")
WETTER_THEMEN = frozenset({"wetter", "weather", "temperatur", "temperature", "vorhersage",
                           "wettervorhersage", "forecast", "wetterbericht"})


#: 20.2.4: Grad, warm und Sturm haben auch andere Bedeutungen -- "Wie viel Grad hat ein Kreis?",
#: "Wie warm ist die Sonne?", "Wer hat den Regenschirm erfunden?" fragten vorher nach dem Ort.
_KEIN_WETTER = re.compile(
    r"\b(?:kreis|dreieck|viereck|quadrat|winkel|sonne|mond|mars|merkur|venus|jupiter|saturn|uranus|"
    r"neptun|pluto|weltall|weltraum|erdkern|erdinner\w*|all|lava|magma|koerper\w*|fieber|bad|"
    r"badewasser|ofen|kocht|space|outer\s+space|"
    r"backofen|kuehlschrank|gefrierschrank|stickstoff|sauna|kaffee|tee|bier|wein|motor|kerze|feuer|"
    r"eisen|gold|kupfer|blei|stahl|glas|schmilzt|schmelzpunkt|siedet|siedepunkt|gefriert|"
    r"gefrierpunkt|sun|moon|oven|fridge|freezer|circle|triangle|angle|fever|bastille)\b")
_GRAD_FRAGE = re.compile(r"\b(?:wie\s+(?:warm|heiss|kalt|kuehl)|"
                         r"(?:wie\s*viel|bei\s+wie\s*viel)\s+grad|"
                         r"temperatur|how\s+(?:warm|hot|cold)|temperature|sturm|"
                         # 20.2.5: "Ist es kalt auf dem Mars?", "Is it cold in space?"
                         r"ist\s+es\s+(?:warm|heiss|kalt)|is\s+it\s+(?:warm|hot|cold))\b")
_SACHE_STATT_WETTER = re.compile(
    r"\b(?:erfunden|erfand|erfinder|entdeckt|invented|kaufen?|kostet|kosten|preis|reparier\w*|"
    r"bastel\w*|malen?|zeichn\w*|marke|buy|cost|price)\b|"
    r"^(?:wer\s+hat|wann\s+(?:wurde|wurden)|wie\s+lange\s+dauert|who\s+invented)\b")
_WETTER_JETZT = re.compile(r"\b(?:heute|morgen|uebermorgen|wochenende|jetzt|gerade|draussen|montag|"
                           r"dienstag|mittwoch|donnerstag|freitag|samstag|sonntag|today|tomorrow|"
                           r"tonight|now|outside|weekend)\b")


#: 20.2.5: "Wer singt Sonne?", "Wie wasche ich eine Jacke?", "Was passiert bei einem Gewitter?",
#: "What causes wind?" fragten vorher nach dem Ort.
_WISSEN_STATT_WETTER = re.compile(
    r"^(?:wer|wem|wen|wessen|warum|wieso|weshalb|woher|wozu|wodurch|womit|who|whose|why)\b|"
    r"^wie\s+(?:lange\s+(?:braucht|dauert|lebt|haelt)|weit|gross|alt|schwer|schnell|"
    r"viele\s+(?!grad)|(?:wasche|waescht|naehe|stricke|reinige|repariere|putze|pflege|entferne|"
    r"falte|lagere|"
    r"schreibt|heisst|nennt|entsteht|entstehen|funktioniert|bildet|macht|baut)\b|"
    r"wird\s+es\s+(?:mit|weiter|dazu|um)\b)|"
    r"^was\s+(?:passiert|verursacht|macht|bedeutet|heisst|kostet|hilft)\b|"
    r"^what\s+(?:causes?|does|do|makes?|happens)\b|"
    r"^how\s+(?:do(?:es)?\s+(?:i|you|we|a|the)?\s*\w+|long|far|big|old|many|much|heavy|fast)\b")


def kein_wetter(frage: str, kern: str) -> bool:
    """Klingt nach Wetter, fragt aber nach einer Sache -- ohne Ort und ohne Tag."""
    if _WETTER_JETZT.search(kern):
        return False
    if _GRAD_FRAGE.search(kern) and _KEIN_WETTER.search(kern):
        return True
    if not re.search(r"\b(?:wetter\w*|weather|forecast|vorhersage)\b", kern) and (
            _WISSEN_STATT_WETTER.search(kern) and not orte_aus(frage)):
        return True
    return bool(_SACHE_STATT_WETTER.search(kern)) and not orte_aus(frage)


def definitionsfrage(frage: str, kern: str) -> bool:
    """Eine Frage nach der Bedeutung eines Wortes -- ohne Ort, Tag und ohne "Wetter" als Thema."""
    if not DEFINITION.match(kern) or orte_aus(frage):
        return False
    if re.search(r"\b(heute|morgen|uebermorgen|today|tomorrow|tonight|wochenende|weekend|"
                 r"jetzt|gerade|now|draussen|outside)\b", kern):
        return False
    thema = falten(thema_aus(frage))
    # Nur "Wetter" allein ist eine Wetterfrage -- "Unterschied zwischen Wetter und Klima" nicht.
    return bool(thema) and thema not in WETTER_THEMEN


def offene_ortsfrage(verlauf: list[dict[str, Any]]) -> str:
    """Hat Aquaticy gerade nach dem Ort gefragt? Returns: die Frage davor -- oder ""."""
    if len(verlauf) < 2:
        return ""
    letzte = verlauf[-1]
    if letzte.get("role") != "assistant" or ORT_FRAGE not in str(letzte.get("content") or ""):
        return ""
    for eintrag in reversed(verlauf[:-1]):
        if eintrag.get("role") == "user":
            return str(eintrag.get("content") or "")
    return ""


def sieht_aus_wie_ort(text: str) -> bool:
    """"Erkelenz", "in Köln", "New York" -- kurz, ohne Fragewort und ohne Zahlenrechnung."""
    kern = falten(text)
    if not kern or len(kern) > 40 or len(kern.split()) > 4:
        return False
    if re.search(r"\b(was|wie|wer|wann|warum|wieso|weshalb|welche[rsmn]?|kannst|bitte|nein|ja|"
                 r"danke|ok|okay|brauche|brauch|soll|sollte|kann|ist|sind|wird|habe|hab|bin|mach|"
                 r"gib|zeig|sag|erzaehl|weiss|hilfe|hallo)\b|\d", kern):
        return False
    if absicht(kern) or KEIN_ORT.search(kern) or kern in NICHT_ORT:
        return False
    return bool(re.fullmatch(r"(?:in\s+|fuer\s+|nach\s+|bei\s+)?[a-z][a-z .\-]{1,38}", kern))


def mit_ort(art: str, ort: str, kern: str, holen: Holen, heute: date) -> str:
    """Antwortet auf eine Frage, die einen Ort braucht."""
    if tage_aus(kern, heute)[0] == VORBEI:
        return VORBEI_TEXT
    daten = wetterdaten(ort, holen, heute)
    if isinstance(daten, str):
        return daten
    tage = tage_aus(kern, _heute_dort(daten, heute))
    if art == "anziehen":
        return anziehen_text(daten, tage[0])
    if art == "schirm":
        return schirm_text(daten, tage[0])
    if art == "sonne":
        return sonne_text(daten, tage[0])
    return wetter_text(daten, tage, kern)


_TAGE_EN = "(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_MONATE_EN = ("january|february|march|april|may|june|july|august|september|october|november|"
              "december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec")
_EN_ZEIT = re.compile(
    r"\b(?:today|tomorrow|tonight|now|right\s+now|currently|this\s+(?:weekend|week|morning|"
    r"afternoon|evening)|(?:over\s+)?the\s+weekend|next\s+(?:week|weekend|\d+\s+days|seven\s+days)|"
    r"for\s+the\s+next\s+(?:\d+|seven)\s+days|the\s+day\s+after\s+tomorrow|in\s+\d+\s+days|"
    # 20.2.5: Diese Zeitangaben blieben im Ort haengen ("London yesterday").
    r"(?:the\s+day\s+before\s+)?yesterday|the\s+week\s+after\s+next|"
    r"last\s+(?:night|week|weekend|month|year|summer|winter|spring|autumn|fall|" + _TAGE_EN
    + r")|(?:next|this)\s+(?:month|year|summer|winter|spring|autumn|fall|" + _TAGE_EN + r")|"
    r"in\s+(?:a|an|one|two|three|four|five|six|seven|\d+)\s+(?:days?|weeks?|months?|years?)|"
    r"(?:a|an|one|two|three|four|five|six|seven|\d+)\s+(?:days?|weeks?|months?|years?)\s+ago|"
    r"(?:at|on|over)\s+(?:christmas(?:\s+eve)?|easter|new\s+year'?s?(?:\s+(?:eve|day))?)|"
    r"(?:on\s+)?(?:the\s+)?(?:\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:" + _MONATE_EN + r")|(?:"
    + _MONATE_EN + r")\s+\d{1,2}(?:st|nd|rd|th)?)(?:,?\s+\d{4})?|\d{4}-\d\d-\d\d|"
    r"(?:on|until|from|by)\s+(?:" + _TAGE_EN + r"))\b|"
    r"\b(?:forecast|weather|what\s+should\s+i\s+wear|what\s+to\s+wear|do\s+i\s+need|"
    r"an?\s+umbrella|will\s+it|is\s+it|how\s+(?:hot|cold|windy|warm)|be|rain|snow(?:ing)?)\b",
    re.IGNORECASE)
QUELLE_WETTER_EN = "\n\nSource: [Open-Meteo](https://open-meteo.com)"


_EN_TAGE = re.compile(_EN_ZEIT.pattern.split(r")\b|", 1)[0] + r")\b", re.IGNORECASE)


def _ohne_en_zeit(frage: str) -> str:
    """17.1.1: "in Paris this weekend" -> "in Paris" (fuer die Ortssuche)."""
    rest = re.sub(r"\s+", " ", _EN_ZEIT.sub(" ", frage)).strip(" ?!.,")
    rest = re.sub(r"\s+(?:and|or)\s+", " und ", rest)
    return re.sub(r"\b(?:what|what's|whats|will|is|it|do|i|need|should|wear|the|a|an)\b", " ",
                  rest, flags=re.IGNORECASE)


def _tage_en(kern: str, heute: date) -> list[int]:
    """17.1.1: Englische Tage fuer tage_aus(): today, tomorrow, weekend, next 7 days, Saturday."""
    # 20.2.5: "on November 22", "yesterday" und "in two weeks" zeigten vorher heute.
    lang = re.sub(rf"\b({_MONATE_EN})\b", lambda t: next(
        m for m in MONTHS if m.startswith(str(t.group(1))[:3])), kern)
    datum = _en_datum(lang, heute)
    if datum:
        abstand = (datum - heute).days
        if abstand < -60 and str(datum.year) not in kern:
            return [WEIT_WEG]
        return [abstand if abstand >= 0 else VORBEI]
    deutsch = kern
    for alt, neu in ((r"\bthe\s+day\s+after\s+tomorrow\b", "uebermorgen"),
                     (r"\b(?:the\s+day\s+before\s+)?yesterday\b|\blast\s+(?:night|week|weekend|"
                      r"month|year|summer|winter|spring|autumn|fall|" + _TAGE_EN + r")\b|"
                      r"\b\w+\s+(?:days?|weeks?|months?|years?)\s+ago\b", "gestern"),
                     (r"\bthe\s+week\s+after\s+next\b", "uebernaechste woche"),
                     (r"\bchristmas(?:\s+eve)?\b", "weihnachten"), (r"\beaster\b", "ostern"),
                     (r"\bnew\s+year'?s\s+eve\b", "silvester"),
                     (r"\bnew\s+year(?:'?s)?(?:\s+day)?\b", "neujahr"),
                     (r"\bnext\s+(?:month|year|summer|winter|spring|autumn|fall)\b",
                      "naechstes jahr"),
                     (r"\bin\s+(?:the\s+)?(?:summer|winter|spring|autumn|fall)\b", "im sommer"),
                     (r"\bin\s+(?:a|an|one)\s+week\b", "in 1 woche"),
                     (r"\bin\s+(?:a|an|one)\s+month\b", "in 1 monat"),
                     (r"\b(?:for\s+)?the\s+next\s+([3-6]|three|four|five|six)\s+days\b",
                      lambda t: f"naechsten {_ZAHLWOERTER_EN.get(t.group(1), t.group(1))} tage"),
                     (r"\bin\s+(\d{1,3}|two|three|four|five|six|seven)\s+(day|week|month|year)s\b",
                      lambda t: f"in {_ZAHLWOERTER_EN.get(t.group(1), t.group(1))} "
                      + {"day": "tagen", "week": "wochen", "month": "monaten",
                         "year": "jahren"}[t.group(2)]),
                     (r"\b(?:today|tonight|this\s+(?:morning|afternoon|evening))\b", "heute"),
                     (r"\band\b", "und"), (r"\b(?:until|till|to)\b", "bis"),
                     (r"\btomorrow\b", "morgen"), (r"\bnext\s+week\b", "naechste woche"),
                     (r"\b(?:this|over\s+the|the|next)\s+weekend\b|\bweekend\b", "wochenende"),
                     (r"\b(?:this\s+week|(?:for\s+)?the\s+next\s+(?:7|seven)\s+days|next\s+(?:7|"
                      r"seven)\s+days|the\s+week)\b", "diese woche"),
                     (r"\bin\s+(\d{1,2})\s+days\b", r"in \1 tagen")):
        deutsch = re.sub(alt, neu, deutsch)
    for nummer, name in enumerate(("monday", "tuesday", "wednesday", "thursday", "friday",
                                   "saturday", "sunday")):
        deutsch = re.sub(rf"\bnext\s+{name}\b", f"naechster {WOCHENTAG_WORT[nummer]}", deutsch)
        deutsch = re.sub(rf"\b(?:on\s+|this\s+)?{name}\b", WOCHENTAG_WORT[nummer], deutsch)
    return tage_aus(deutsch, heute)


def _tag_en(i: int, datum: date | None, kern: str = "") -> str:
    """Das Tageswort wie in welt_wetter(): "today", "tomorrow", "saturday"."""
    if i == 0:
        return "today"
    if i == 1:
        return "tomorrow"
    if i == 2 and "day after tomorrow" in kern:
        return "the day after tomorrow"
    return WOCHENTAGE_WELT["en"][datum.weekday()] if datum else f"day {i}"


def _kurz_en(name: str, wort: str, t: dict[str, Any]) -> str:
    """Eine Zeile wie in welt_wetter(): **London** · tomorrow: 🌦️ 2 – 8 °C · ☔ 70 %."""
    code = t.get("code")
    zeichen = (WETTERCODES.get(int(code), "") if isinstance(code, (int, float)) else "").split(
        " ")[-1]
    regen = "" if t.get("regen") is None else f" · ☔ {_grad(t['regen'])} %"
    return (f"**{name}** · {wort}: {zeichen} {_grad(t.get('tief'))} – {_grad(t.get('hoch'))} °C"
            f"{regen}")


def mit_ort_en(art: str, ort: str, kern: str, holen: Holen, heute: date) -> str:
    """17.1.1: Wetter, Anziehen, Schirm und Sonne auf Englisch."""
    ohne_ort = re.sub(re.escape(falten(ort)), " ", kern)
    if _tage_en(ohne_ort, heute)[0] == VORBEI:
        return VORBEI_TEXT_EN
    daten = wetterdaten(ort, holen, heute)
    if isinstance(daten, str):
        if daten == NICHT_ERREICHBAR:
            return "The weather service isn't answering right now. Try again in a moment."
        return (f"I can't find a place called “{ort}”. Try another spelling, maybe with the "
                "country.")
    # 17.1.1: Der Ort zaehlt nicht als Tag -- "Weather in Sunday Island" ist heute.
    tage = [i for i in _tage_en(ohne_ort, _heute_dort(daten, heute)) if i < len(daten["tage"])]
    if not tage:
        return "I can only look seven days ahead."
    name = daten["name"]
    i = tage[0]
    t = daten["tage"][i]
    wort = _tag_en(i, t["datum"], ohne_ort)
    if art == "sonne":
        auf, unter = str(t.get("auf") or ""), str(t.get("unter") or "")
        if len(auf) < 16 or len(unter) < 16:
            return f"I don't have sunrise and sunset times for {name} right now."
        try:
            dauer = datetime.fromisoformat(unter) - datetime.fromisoformat(auf)
        except ValueError:
            # 19.0.1: wie auf Deutsch (sonne_text) -- ohne Tageslaenge statt Fehlertext.
            return (f"**{name}** · {wort}: the sun rises at **{auf[11:16]}** and sets at "
                    f"**{unter[11:16]}**." + QUELLE_WETTER_EN)
        std, minuten = divmod(int(dauer.total_seconds()) // 60, 60)
        return (f"**{name}** · {wort}: the sun rises at **{auf[11:16]}** and sets at "
                f"**{unter[11:16]}**. The day is {std} hours and {minuten} minutes long."
                + QUELLE_WETTER_EN)
    regen = t.get("regen")
    schnee = int(t.get("code") or 0) in SCHNEE_CODES
    if art == "schirm":
        if regen is None:
            return f"I don't know the chance of rain for {name} right now." + QUELLE_WETTER_EN
        if schnee and regen >= 30:
            satz = (f"Snow is likely ({regen} %). An umbrella won't help much – wear warm, "
                    "waterproof shoes and a hat.")
        elif regen >= 60:
            satz = f"Yes, take an umbrella. The chance of rain is {regen} %."
        elif regen >= 30:
            satz = f"Maybe. The chance of rain is {regen} % – a small umbrella can't hurt."
        else:
            satz = f"Probably not – the chance of rain is only {regen} %."
        return f"**{name}** · {wort}: {satz}" + QUELLE_WETTER_EN
    if art == "anziehen":
        hoch = t.get("gefuehlt_hoch") if t.get("gefuehlt_hoch") is not None else t.get("hoch")
        if hoch is None:
            return f"I don't have temperatures for {name} right now."
        kleidung = ("light clothes: a T-shirt and shorts or a summer dress" if hoch >= 25 else
                    "a T-shirt and a light jacket or sweater for later" if hoch >= 18 else
                    "long trousers, a sweater and a light jacket" if hoch >= 12 else
                    "a warm jacket, a sweater and long trousers" if hoch >= 5 else
                    "your thick winter coat with a hat, scarf and gloves")
        extra = ""
        if schnee and (regen or 0) >= 30:
            extra = " Take warm, waterproof shoes."
        elif (regen or 0) >= 50:
            extra = " Take a rain jacket or an umbrella."
        elif (regen or 0) >= 30:
            extra = " Take a small umbrella, just in case."
        if (t.get("uv") or 0) >= 6:
            extra += " Bring sunglasses and sunscreen."
        return (f"**{name}** · {wort}: I'd wear {kleidung}.{extra}\n\n"
                f"{_kurz_en(name, wort, t).split(': ', 1)[1]}" + QUELLE_WETTER_EN)
    zeilen = []
    for j in tage:
        tj = daten["tage"][j]
        zeile = _kurz_en(name, _tag_en(j, tj["datum"], ohne_ort), tj)
        if len(tage) == 1 and re.search(r"\bwind", kern) and tj.get("wind") is not None:
            zeile += f" · wind up to {_grad(tj['wind'])} km/h"
        zeilen.append(zeile)
    return "\n".join(zeilen) + QUELLE_WETTER_EN


def ort_fragen(art: str) -> str:
    vorn = {"anziehen": "Gern helfe ich dir beim Anziehen! ",
            "schirm": "Das schaue ich gern nach! ",
            "sonne": "Gute Frage! "}.get(art, "")
    return vorn + ORT_FRAGE + ORT_BEISPIEL


# -- Zusammen -----------------------------------------------------------------------------------

FEHLER_TEXT = ("Da ist bei mir gerade etwas schiefgegangen. Frag mich gern noch einmal, "
              "vielleicht etwas anders formuliert.")


def antwort(frage: str, verlauf: list[dict[str, Any]] | None = None, *, secure: bool = False,
            holen: Holen | None = None, jetzt: datetime | None = None,
            wuerfel: random.Random | None = None, wohnort: str = "",
            gemerkt: list[str] | None = None,
            meldungen: Callable[[str], dict[str, Any]] | None = None,
            seite: Callable[[str], tuple[str, str]] | None = None,
            rueckfall: bool = True) -> str:
    """Die Antwort von Aquaticy Standard -- nie leer und nie eine Ausnahme (16.1.6).

    ``rueckfall=False``: Weiss Standard nichts, kommt "" statt der Absage -- so kann Max es
    selbst versuchen (Netzsuche).

    Ein Fehler in einer einzelnen Antwort (etwa ein Dienst, der anders antwortet als erwartet)
    brach vorher den ganzen Zug ab. Jetzt gibt es eine freundliche Meldung; der Fehler steht im
    Protokoll.
    """
    # Nur Eintraege, die wie Nachrichten aussehen -- ein kaputter Verlauf bricht sonst ab.
    verlauf = [e for e in verlauf or [] if isinstance(e, dict)]
    # Einzelne Surrogate (etwa aus der Kommandozeile) brachen die Ortssuche ab (16.4.5).
    frage = re.sub("[\ud800-\udfff]", "\ufffd", str(frage or ""))
    try:
        return _antwort(frage, verlauf, secure=secure, holen=holen, jetzt=jetzt,
                        wuerfel=wuerfel, wohnort=wohnort, gemerkt=gemerkt,
                        meldungen=meldungen, seite=seite, rueckfall=rueckfall)
    except Exception as fehler:
        print(f"  [Aquaticy Standard] {type(fehler).__name__} bei einer Antwort", flush=True)
        return FEHLER_TEXT


#: Angebote aus wetter_text() -> (Art, Tag; "" = der Tag der letzten Antwort).
_ANGEBOTE = {"Willst du wissen, was du am besten anziehst?": ("anziehen", ""),
             "Soll ich auch nach morgen schauen?": ("wetter", "morgen"),
             "Soll ich dir auch die nächsten Tage zeigen?": ("wetter", "die naechsten tage")}


def _antwort(frage: str, verlauf: list[dict[str, Any]] | None = None, *, secure: bool = False,
             holen: Holen | None = None, jetzt: datetime | None = None,
             wuerfel: random.Random | None = None, wohnort: str = "",
             gemerkt: list[str] | None = None,
             meldungen: Callable[[str], dict[str, Any]] | None = None,
             seite: Callable[[str], tuple[str, str]] | None = None,
             rueckfall: bool = True) -> str:
    """Die Antwort von Aquaticy Standard -- nie leer.

    Args:
        verlauf: das bisherige Gespraech. Daraus kennt Aquaticy Standard den zuletzt genannten
            Ort und eine offene Rueckfrage ("Fuer welchen Ort?" -> "Erkelenz").
        wohnort: aus dem Gedaechtnis oder den Einstellungen -- fuer Fragen ohne Ort.
        gemerkt: was sich Aquaticy in diesem Zug gerade gemerkt hat.
    """
    from aquaticy import zeit as zeit_mod

    # 1.1.0: Wer selbst "holen" mitgibt (Tests), bekommt weiter den alten, festen Abruf der
    # Nachrichten; im echten Betrieb schreibt Standard aus den Meldungen aller Quellen.
    eigenes_holen = holen is not None
    holen = holen or holen_json
    verlauf = verlauf or []
    rnd = wuerfel or random.SystemRandom()
    frage = str(frage or "").strip()[:2000]
    kern = falten(frage)
    jetzt = jetzt or zeit_mod.jetzt()
    heute = jetzt.date()
    if not kern:
        return ("Frag mich ruhig etwas – zum Beispiel nach dem Wetter, einer Rechnung oder dem "
                "Datum.")
    hilfe = krise(frage)
    if hilfe:
        return hilfe
    # 16.3.0: Ein Gruss oder Dank vorne aendert die Frage nicht.
    ohne_vorspann = FUELL_VORN.sub("", VORSPANN.sub("", frage, count=1), count=1).strip()
    if ohne_vorspann and ohne_vorspann != frage and falten(ohne_vorspann):
        frage, kern = ohne_vorspann, falten(ohne_vorspann)
    if secure:
        text = sicherheit(frage)
        if text:
            return text + KEY_HINT
        return ("Dazu habe ich ohne Sprachmodell leider kein festes Sicherheitswissen. Frag mich "
                "nach einem Port (z. B. „Port 3389“), einem Dienst oder einer Malware." + KEY_HINT)
    # 1.1.0: Tipp auf eine Meldung: "Fasse diese Nachricht zusammen ... (Quelle, Link)". Nur
    # Links der festen Quellen; in der Sprache, in der gefragt wurde.
    zusammen = meldung_zusammenfassen(
        frage, "en" if _klingt_englisch(frage) and not re.search(r"[äöüß]", frage) else "de",
        seite=seite)
    if zusammen:
        return zusammen
    # 1.2.0: Gedaechtnis -- Fragen zum Gespraech, Nachrichten nachfragen, "mehr dazu", Rechnen
    # weiter. Aquaticy liest dafuer den ganzen Verlauf, nicht nur die letzte Frage.
    from aquaticy import kontext

    en_frage = _klingt_englisch(frage) and not re.search(r"[äöüß]", frage)
    liefern_k = meldungen
    if liefern_k is None and not eigenes_holen:
        from aquaticy import nachrichten as nachrichten_k

        liefern_k = nachrichten_k.neueste
    aus_verlauf = kontext.antwort(frage, kern, verlauf, en_frage, liefern=liefern_k,
                                  seite=seite, holen=holen, jetzt=jetzt)
    if aus_verlauf:
        return aus_verlauf
    weiter_rechnen = kontext.umschreiben(frage, kern, verlauf)
    if weiter_rechnen:
        return _antwort(weiter_rechnen, [], secure=secure, holen=holen, jetzt=jetzt,
                        wuerfel=wuerfel, wohnort=wohnort, gemerkt=gemerkt, meldungen=meldungen,
                        seite=seite, rueckfall=rueckfall)
    # 16.4.2: Andere Sprachen -- erkannt an typischen Woertern und an der Schrift. Worte einer
    # Krise zuerst, in jeder Sprache derselben Schrift: Hilfe haengt nie an der Erkennung.
    hilfe_sprache = welt_krise(frage)
    if hilfe_sprache:
        return hilfe_sprache
    # 1.2.1: Fragen an Aquaticy selbst ("Bist du ein Sprachmodell?") und kurze Rueckfragen
    # ("Warum?", "Stimmt das?") -- ehrlich und mit Bezug auf die letzte Antwort.
    from aquaticy import selbst

    ueber_mich = selbst.antwort(frage, kern, en_frage)
    if ueber_mich:
        return ueber_mich
    from aquaticy import faktenbank

    fakt = faktenbank.antwort(frage, kern, en_frage, holen)
    if fakt:
        return fakt
    art_k, daten_k = kontext.letzte_art(verlauf)
    rueck = selbst.rueckbezug(frage, kern, art_k, daten_k, verlauf, en_frage,
                              holen)
    if rueck:
        return rueck
    if selbst.ohne_bezug(frage, kern, art_k):
        return selbst.ohne_bezug_text(en_frage, bool(kontext.letzte_antwort(verlauf)), art_k,
                                      daten_k)
    sprache = welt_sprache(frage, verlauf)
    if sprache == "de" and re.fullmatch(r"(?:hi|hey|hello)\s+there[\s!.?]*", frage.lower()):
        sprache = ""  # 17.1.1: "Hi there" galt als deutsch und bekam die deutsche Absage.
    if not sprache and _klingt_englisch(frage):
        # 17.1.1: "Average of 1, 2, 3, 4", "100 euros in dollars", "I feel sad" bekamen vorher
        # deutsche Antworten -- die Erkennung braucht sonst typische Fragewoerter.
        sprache = "en"
    if sprache == "en":
        # 17.1.1: vor der allgemeinen Antwort -- die nannte bei "in 10 days" das Datum von heute.
        text = englisch_vorab(falten(englische_zahlen(frage)), heute)
        if text:
            return text
    if sprache == "en" and re.search(r"\btime\b.*\bthere\b", kern) and letzter_ort(verlauf):
        # 20.2.4: "What time is it there?" nach Tokio nannte die Uhrzeit von hier.
        return welt_uhrzeit(letzter_ort(verlauf), "en", holen, jetzt)
    if sprache and sprache != "de":
        text = welt_antwort(frage, sprache, holen, jetzt, wohnort, verlauf)
        if text:
            return text
    if sprache == "en":
        # 16.4.5: "What is 1,000 + 1?" ergab vorher 2 -- das Komma ist im Englischen ein
        # Tausendertrenner, der Punkt das Dezimalzeichen.
        frage = englische_zahlen(frage)
        kern = falten(frage)
        text = (zahlen_vergleich(kern, englisch=True) or englisch_kram(kern, heute)
                or englisch_mehr(frage, kern, holen, jetzt)
                or englisch_alltag(frage, kern, heute, jetzt))
        if text:
            return text

    # 20.2.4: "Ja" auf das eigene Angebot nach dem Wetter -- vorher "kann ich nicht".
    if kern in kontext.JA or kern in ("nein", "nein danke", "nee", "nicht noetig"):
        angebot = next((a for a in _ANGEBOTE if a in _letzte_antwort(verlauf)), "")
        stand = letzte_wetterfrage(verlauf) if angebot else None
        if angebot and stand and kern in kontext.JA:
            art_angebot, tagwort = _ANGEBOTE[angebot]
            tagwort = tagwort or ("heute", "morgen", "uebermorgen")[stand[1]]
            return mit_ort(art_angebot, stand[0], tagwort, holen, heute)
        if angebot:
            return "Alles klar. Sag einfach Bescheid, wenn du noch etwas wissen willst."

    # 1. Antwort auf die eigene Rueckfrage: "Fuer welchen Ort?" -> "Erkelenz"
    vorher_gefragt = offene_ortsfrage(verlauf)
    if vorher_gefragt:
        vorher_kern = falten(vorher_gefragt)
        art = absicht(vorher_kern) or "wetter"
        if KEIN_ORT.search(kern):
            return ("Kein Problem. Wenn du magst, nenn mir später einfach einen Ort. Oder sag mir, "
                    "wo du wohnst – dann merke ich es mir und frage nicht mehr.")
        if DAHEIM.fullmatch(kern) or kern in ("bei mir zu hause", "wo ich wohne", "wo ich bin"):
            if str(wohnort or "").strip():
                return mit_ort(art, str(wohnort).strip(), vorher_kern, holen, heute)
            return ("Ich weiß leider nicht, wo du gerade bist. " + ORT_FRAGE + ORT_BEISPIEL)
        if sieht_aus_wie_ort(frage):
            ort = re.sub(r"^(?:in|für|fuer|nach|bei)\s+", "", frage.strip(" ?!.,"), flags=re.I)
            return mit_ort(art, ort, vorher_kern, holen, heute)

    for teil in (lambda: passwort(frage), lambda: gespraech(frage, rnd),
                 lambda: textkram(frage), lambda: zahlen_vergleich(kern),
                 lambda: zahlenkram(frage, heute),
                 lambda: zufall(frage, wuerfel), lambda: feiertag(frage, heute),
                 lambda: anlass(frage, heute),
                 lambda: mond(frage, heute), lambda: alter(frage, heute)):
        text = teil()
        if text:
            return text
    text = uhrzeit_wenn(frage, kern, holen, jetzt) or zeit_zwischen(frage, kern, holen, jetzt)
    if text:
        return text
    treffer = UHRZEIT_IN.search(kern) or ZEITVERSCHIEBUNG.search(kern)
    if treffer:
        ort = re.sub(r"\s+", " ", re.sub(r"\b(gerade|jetzt|aktuell|denn|eigentlich)\b", " ",
                                         next(g for g in treffer.groups() if g))).strip(" .-")
        # 16.4.5: "in der Türkei" suchte "der Türkei", "in Tokio und in London" einen Ort
        # "Tokio und in London".
        orte_zeit = [re.sub(r"^(?:in|auf)\s+", "", o_).strip()
                     for o_ in re.split(r"\s+(?:und|sowie|oder)\s+|\s*,\s*", ort)]
        orte_zeit = [re.sub(r"^(?:der|die|den|dem|das)\s+", "", o_) for o_ in orte_zeit if o_]
        orte_zeit = [o_ for o_ in orte_zeit if o_ and o_ not in NICHT_ORT][:3]
        if orte_zeit:
            return "\n\n".join(uhrzeit_in(original(frage, o_), holen, jetzt)
                               for o_ in orte_zeit)
    zone_frage = re.search(r"\bwelche\s+zeitzone\s+(?:hat|gilt\s+in|ist\s+in|herrscht\s+in)\s+"
                           r"(.+)$", kern)
    if zone_frage:
        # 17.1.1: "Welche Zeitzone hat Tokio?" -- vorher "kann ich nicht".
        gefunden = _zone_von(original(frage, zone_frage.group(1)), holen)
        if isinstance(gefunden, str):
            return gefunden
        from zoneinfo import ZoneInfo

        versatz_ = jetzt.astimezone(ZoneInfo(gefunden[0])).utcoffset()
        stunden_ = versatz_.total_seconds() / 3600 if versatz_ is not None else 0.0
        utc = f"UTC{'+' if stunden_ >= 0 else '−'}{_utc_text(abs(stunden_))}"
        return f"In **{gefunden[1]}** gilt die Zeitzone **{gefunden[0]}** (gerade {utc})."
    if re.search(r"\bwelche\s+zeitzone\s+(?:haben\s+wir|ist\s+(?:hier|gerade|jetzt)|gilt\s+hier|"
                 r"habe\s+ich)\b", kern):
        from aquaticy import zeit as zeit_mod

        versatz_ = jetzt.utcoffset()
        stunden_ = versatz_.total_seconds() / 3600 if versatz_ is not None else 0.0
        return (f"Hier gilt gerade **{zeit_mod.kurz(jetzt)}** (UTC+{_utc_text(stunden_)}), "
                "die Zeitzone Europe/Berlin.")
    und_in = re.fullmatch(r"(?:und\s+)?(?:wie\s+spaet\s+ist\s+es\s+)?in\s+(.+)", kern)
    if und_in and re.search(r"ist es gerade \*\*\d\d:\d\d Uhr\*\*|^Es ist \*\*\d\d:\d\d Uhr\*\*",
                            _letzte_antwort(verlauf)):
        # 17.1.1: "Und in Tokio?" nach "Wie spät ist es?" -- vorher "kann ich nicht".
        return uhrzeit_in(original(frage, und_in.group(1)), holen, jetzt)
    if re.search(r"\b(?:wie\s*spaet|uhrzeit|wie\s*viel\s+uhr)\b", kern) and re.search(
            r"\b(?:dort|da|drueben)\b", kern):
        # 16.4.5: "Wie spät ist es dort?" nach "Wie spät ist es in Tokio?" nannte die Zeit von
        # hier.
        dort_ort = letzter_ort(verlauf)
        if dort_ort:
            return uhrzeit_in(dort_ort, holen, jetzt)
    for teil in (lambda: zeit(frage, jetzt), lambda: trinkgeld(frage),
                 lambda: bmi(frage, sprache == "en")):
        text = teil()
        if text:
            return text
    text = prozente(frage)
    if text:
        # 17.1.1: "What's 100 minus 15%?" bekam vorher "sind" und "Unterschied".
        return _prozent_englisch(text) if sprache == "en" and re.search(
            r"\b(?:sind|von|mehr|weniger|Unterschied|größer|kleiner)\b", text) else text
    for teil in (lambda: geld_rechnen(frage), lambda: einheiten(frage), lambda: rechnen(frage)):
        text = teil()
        if text:
            # "Convert 10 miles to km" bekam vorher "10 Miles sind **16,0934 km**".
            # 17.1.0: auch "100 km in miles" -- vorher "100 km sind **62,1371 Miles**".
            # 18.2.2: "Yard" ist auch ein deutsches Wort -- "1 Yard in Meter" bekam vorher eine
            # englische Antwort. "meters" (englische Mehrzahl) zeigt Englisch an.
            englisch_gefragt = sprache == "en" or re.search(
                r"\b(?:to|into)\b|\bhow\s+many\b|\b(?:miles?|degrees?|feet|foot|inch(?:es)?|"
                r"pounds?|ounces?|gallons?|meters|metres)\b", kern)
            if englisch_gefragt and "unter dem absoluten Nullpunkt" in text:
                return re.sub(r"^(.+?) gibt es nicht: .*$", lambda t: _englisch(
                    f"{t.group(1)} does not exist: it is below absolute zero (-273,15 °C = 0 K "
                    "= -459,67 °F)."), text)
            # 16.4.5: "1 km2 ist 100 Hektar" -- falten() macht aus "km²" ein "km2".
            text = re.sub(r"\b(k?m|cm|mm|dm)([23])\b",
                          lambda t: t.group(1) + {"2": "²", "3": "³"}[t.group(2)], text)
            if englisch_gefragt and text in _RECHNEN_EN:
                return _RECHNEN_EN[text]
            return _englisch(text) if englisch_gefragt else text
    from aquaticy import woche

    if woche.ist_wochenfrage(kern) and (meldungen is not None or not eigenes_holen):
        # 1.2.2: News of the Week -- die Themen der letzten sieben Tage.
        try:
            liefern_w = meldungen
            if liefern_w is None:
                from aquaticy import nachrichten as nachrichten_w

                liefern_w = nachrichten_w.neueste
            wochentext = woche.schreibe(liefern_w("en" if sprache == "en" else "de"), sprache,
                                        jetzt)
        except Exception:
            wochentext = ""
        if wochentext:
            return wochentext
    news_thema = nachrichten_thema(kern)
    news_jahr = jahr_aus(kern)
    if not _KEINE_NEWS.search(kern) and re.search(
            r"\b(?:nachrichten|news|schlagzeilen|neuigkeiten|headlines)\b", kern) and (
            _NEWS_FRUEHER.search(kern) or (news_jahr and news_jahr < heute.year)):
        # 20.2.5: "Schlagzeilen von 1989" zeigte vorher die Meldungen von heute.
        return ("I only have current news – my sources don't offer older reports."
                if sprache == "en" else
                "Ältere Nachrichten habe ich leider nicht – meine Quellen zeigen nur aktuelle "
                "Meldungen.")
    if not _KEINE_NEWS.search(kern) and (news_thema or re.search(
            r"\b(nachrichten|news|schlagzeilen|neuigkeiten|tagesschau|headlines|"
            r"what'?s\s+new(?:\s+today)?|"
            r"was\s+gibt\s+es\s+(?:heute\s+|gerade\s+|sonst\s+|so\s+)?neues)\b|"
            r"\bwas\s+ist\s+heute\s+(?:in\s+der\s+welt\s+)?"
            r"passiert\b|\bwas\s+ist\s+(?:heute\s+)?in\s+der\s+welt\s+passiert\b|"
            r"\bwas\s+passiert\s+(?:gerade\s+)?in\s+der\s+welt\b", kern)):
        # 1.1.0: aus allen Quellen, nach Wichtigkeit geordnet, mit eigenem Text -- Standard
        # holt die Meldungen und schreibt den Ueberblick.
        if meldungen is not None or not eigenes_holen:
            try:
                liefern = meldungen
                if liefern is None:
                    from aquaticy import nachrichten as nachrichten_mod

                    liefern = nachrichten_mod.neueste
                geschrieben = schreibe_nachrichten(
                    liefern("en" if sprache == "en" else "de"), sprache,
                    original(frage, news_thema) if news_thema else "", jetzt)
            except Exception:
                geschrieben = ""
            if geschrieben and "lassen sich gerade nicht abrufen" not in geschrieben and (
                    "can't be loaded" not in geschrieben):
                return geschrieben
        text = nachrichten(holen)
        if sprache == "en":
            # 17.1.1: vorher deutsche Ueberschrift und Quelle auf "News".
            text = (text.replace("**Die wichtigsten Nachrichten:**",
                                 "**Top news from tagesschau.de (in German):**")
                    .replace("Die Nachrichten lassen sich gerade nicht abrufen.",
                             "The news can't be loaded right now.")
                    .replace("Quelle:", "Source:"))
        return text
    if re.search(r"\b(kurs|wechselkurs|umrechnen)\b|\bwie\s+steht\s+(?:der|die|das)\b|"
                 r"\b(?:bekomme|kriege)\s+(?:ich|man)\s+fuer\b|\bsind\s+wie\s*viele?\b|"
                 r"\bwie\s*viele?\s+[a-z€$]+\s+(?:sind|ist|macht|machen)\s+\d",
                 kern) or WAEHRUNG_SATZ.search(kern):
        text = waehrung(frage, holen)
        if text and sprache == "en":
            # 16.4.5: "What's 50 euros in dollars?" bekam vorher "50 EUR sind ..., Kurs, Stand".
            text = _englisch(text.replace("Die Wechselkurse lassen sich gerade nicht abrufen.",
                                          "The exchange rates can't be loaded right now.")
                             .replace("(Kurs ", "(rate ").replace(", Stand ", ", as of ")
                             .replace("Quelle: Europäische Zentralbank über ",
                                      "Source: European Central Bank via "))
        if text:
            return text

    # 2. Folgefragen: "und morgen?", "und in Köln?", "und am Wochenende?"
    # 16.4.5: auch Tag und Ort zusammen ("und übermorgen in Bonn?") -- vorher "kann ich nicht".
    tagwoerter = (r"heute|morgen|uebermorgen|am\s+wochenende|die\s+naechsten\s+tage|"
                  r"diese\s+woche|naechste\s+woche|am\s+\w+")
    folge = re.fullmatch(rf"(?:und\s+)?(?:wie\s+(?:wird|ist)\s+es\s+)?({tagwoerter})"
                         r"(?:\s+(?:in|fuer)\s+(.+))?|und\s+(?:in|fuer)\s+(.+?)"
                         r"(?:\s+(heute|morgen|uebermorgen|naechste\s+woche|am\s+(?:wochenende|"
                         r"montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)))?", kern)
    folge_tag = (folge.group(1) or folge.group(4)) if folge else None
    folge_ort = (folge.group(2) or folge.group(3)) if folge else None
    letzter = letzter_ort(verlauf)
    daheim = str(wohnort or "").strip()
    vorher = letzte_wetterfrage(verlauf)
    if folge and vorher and (folge_ort or letzter or daheim):
        ort = original(frage, folge_ort) if folge_ort else (letzter or daheim)
        tagwort = ("heute", "morgen", "uebermorgen")[vorher[1]]
        return mit_ort("wetter", ort, folge_tag or tagwort, holen, heute)

    # 3. Alles, was einen Ort braucht: Wetter, Anziehen, Schirm, Sonne
    art = absicht(kern)
    if art and (definitionsfrage(frage, kern) or kein_wetter(frage, kern)):
        art = ""
    if art and (re.match(r"(?:warum|wieso|weshalb|wie\s+entsteh\w*|woraus\s+besteh\w*)\b", kern)
                or re.match(r"ist\s+\w+\s+(?:gut|schlecht|gesund|ungesund|gefaehrlich|"
                            r"schaedlich|wichtig)\s+fuer\b", kern)) and not re.search(
                                r"\b(heute|morgen|uebermorgen|wochenende|jetzt|gerade)\b", kern):
        # 16.4.5: allgemeine Fragen, keine Vorhersage ("Ist Regen gut für Pflanzen?").
        art = ""
    if art and sprache == "en":
        # 17.1.1: "weather Berlin" (ohne "in") fand den Ort sonst nicht -- dann ohne die
        # Zeitwoerter wie im Deutschen ("Wetter Berlin").
        orte = orte_aus(_ohne_en_zeit(frage)) or orte_aus(re.sub(
            r"\s+", " ", _EN_TAGE.sub(" ", frage)).strip(" ?!.,"))
        ort = (orte[0] if orte else "") or letzter or daheim
        if not ort:
            return welt_texte("en")["ort"]
        if len(orte) > 1 and art == "wetter":
            # 17.1.1: Die Quelle steht einmal am Ende -- vorher nach jedem Ort.
            teile = [mit_ort_en(art, o_, kern, holen, heute) for o_ in orte]
            quelle = QUELLE_WETTER_EN if any(QUELLE_WETTER_EN in t for t in teile) else ""
            return "\n\n".join(t.replace(QUELLE_WETTER_EN, "") for t in teile) + quelle
        return mit_ort_en(art, ort, kern, holen, heute)
    if art and tage_aus(kern, heute)[0] == VORBEI:
        # 20.2.5: "Wie war das Wetter gestern?" zeigte vorher heute.
        return VORBEI_TEXT
    if art:
        orte = orte_aus(frage)
        if len(orte) > 1 and art == "wetter":
            return wetter_mehrere(orte, kern, holen, heute)
        ort = (orte[0] if orte else "") or (
            (daheim or letzter) if DAHEIM.search(kern) else (letzter or daheim))
        if not ort:
            return ort_fragen(art)
        return mit_ort(art, ort, kern, holen, heute)

    # 1.2.0: Tipps, Checklisten, Rezepte, Vokabeln und Plauderei -- feste, vorher geschriebene
    # Antworten (aquaticy/ratgeber.py), die kein Lexikon liefert.
    from aquaticy import ratgeber

    rat = ratgeber.antwort(frage, kern, sprache == "en")
    if rat:
        return rat
    if gemerkt:
        return ("Alles klar, das merke ich mir:\n" + "\n".join(f"- {g}" for g in gemerkt[:5])
                + "\n\nIch nutze das später, zum Beispiel beim Wetter.")
    englisch = welt_texte("en") if sprache == "en" else {}
    wiki_sprache = "en" if englisch else "de"
    from aquaticy import wissensantwort

    # 1.2.0: "Wann wurde er geboren?" -- das Fuerwort meint den letzten Artikel.
    bezug = wissensantwort.pronomen(frage, kern, verlauf, bool(englisch), holen)
    if bezug:
        return bezug
    thema = thema_aus(frage)
    if thema:
        # 1.2.0: Fragt die Frage nach etwas Bestimmtem ("Wie hoch ist ...?"), antwortet der
        # passende Satz aus dem Artikel -- nicht nur dessen Einleitung.
        text = ""
        if not WISSEN_VORN.match(kern):
            text = wissensantwort.beantworten(frage, holen, wiki_sprache, thema)
        text = text or wissen(thema, holen, wiki_sprache)
        if text:
            return text
        if not rueckfall:
            return ""
        if englisch:
            return englisch["nichts"].format(x=thema) + KEY_HINT_EN
        return (f"Zu „{thema}“ finde ich auf Wikipedia leider nichts Passendes. Vielleicht hilft "
                "eine andere Schreibweise?" + KEY_HINT)
    # 1.2.0: Offene Fragen ("Warum ist der Himmel blau?"): die passenden Saetze aus Wikipedia.
    text = wissensantwort.beantworten(frage, holen, wiki_sprache)
    if text:
        return text
    if not rueckfall:
        return ""
    if englisch:
        return englisch["rueckfall"] + KEY_HINT_EN
    return (waehle(("Hm, das kann ich ohne Sprachmodell leider nicht beantworten.",
                    "Das übersteigt leider, was ich ohne Sprachmodell kann.",
                    "Da muss ich passen – dafür bräuchte ich ein Sprachmodell."), kern)
            + " Aber frag mich gern nach dem Wetter (auch was du anziehen sollst), einer Rechnung,"
            " dem Datum, Feiertagen, Wechselkursen, Nachrichten oder Wissen aus Wikipedia. "
            "„Was kannst du?“ zeigt dir alles." + KEY_HINT)


#: Gruss oder Dank am Anfang, mit Satzzeichen dahinter.
VORSPANN = re.compile(r"^\s*(?:hallo|hi|hey|moin|servus|guten\s+(?:morgen|tag|abend)|"
                      r"danke(?:\s+(?:dir|schoen|schön))?|vielen\s+dank|ok(?:ay)?|super|prima|"
                      r"bitte|sag\s+mal|also)(?:\s+aquaticy)?"
                      r"\s*[,!.;:]+\s*(?:und\s+)?", re.IGNORECASE)
#: 16.4.5: "Und was ist 9 durch 3?", "Ok und was ist 2 hoch 8?", "Hey Aquaticy, was ist 2+2?"
#: -- vorher kam "kann ich nicht".
FUELL_VORN = re.compile(r"^\s*(?:(?:und|ok(?:ay)?|also|bitte|sag\s+mal)[,!]?\s+)+"
                        r"(?=(?:was|wie|wann|wer|wo|welche\w*|rechne|berechne)\b)", re.IGNORECASE)


# -- Andere Sprachen (16.4.2) --------------------------------------------------------------------

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _en_datum(kern: str, heute: date) -> date | None:
    """'July 4, 1776', '4 July 1776', '2026-12-24', 'December 24'."""
    monate = "|".join(MONTHS)
    for muster, reihe in ((r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", "jmt"),
                          (rf"\b({monate})\s+(\d{{1,2}})(?!\d)(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?",
                           "mtj"),
                          (rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({monate})"
                           rf"(?:,?\s+(\d{{4}}))?", "tmj")):
        treffer = re.search(muster, kern)
        if not treffer:
            continue
        teile = dict(zip(reihe, treffer.groups(), strict=True))
        monat = teile["m"]
        nummer = MONTHS.index(monat) + 1 if monat in MONTHS else int(monat)
        try:
            return date(int(teile["j"] or heute.year), nummer, int(teile["t"]))
        except ValueError:
            return None
    return None


def englisch_kram(kern: str, heute: date) -> str:
    """16.4.5: Englische Fragen zu Datum und Zahlen -- vorher kam "Sorry, I can't answer that".

    Die deutsche Kette erkennt diese Saetze nicht, und ihre Antworten waeren deutsch.
    """
    if re.fullmatch(r"(?:what|which)\s+year\s+is\s+it(?:\s+(?:now|today))?", kern):
        return f"It is **{heute.year}**."
    # 16.5.7: "What day is tomorrow?", "What day was yesterday?", "What day of the week is it?",
    # "What is tomorrow's date?" -- vorher "Sorry"; "Welcher Tag ist morgen?" ging.
    wann_ = (r"(today|tomorrow|yesterday|the\s+day\s+after\s+tomorrow|"
             r"the\s+day\s+before\s+yesterday)")
    relativ = (re.fullmatch(r"(?:what|which)\s+(?:day|date)(\s+of\s+the\s+week)?\s+"
                            r"(?:is|was|will\s+be)(?:\s+it)?(?:\s+" + wann_ + r")?(?:\s+now)?",
                            kern)
               or re.fullmatch(r"what(?:\s+is|'s|s|\s+was|\s+will\s+be)?()\s+" + wann_
                               + r"(?:'s|s)?\s+date", kern)
               # 18.2.2: "What is the date tomorrow?" bekam nur "Tomorrow: 2026-12-03".
               or re.fullmatch(r"what(?:\s+is|'s|s|\s+was|\s+will\s+be)?()\s+the\s+date\s+"
                               + wann_, kern))
    if relativ and (relativ.group(1) or relativ.group(2)):
        wort = re.sub(r"\s+", " ", relativ.group(2) or "today")
        versatz = {"today": 0, "tomorrow": 1, "yesterday": -1, "the day after tomorrow": 2,
                   "the day before yesterday": -2}[wort]
        tag = date.fromordinal(heute.toordinal() + versatz)
        verb = "was" if versatz < 0 else "is"
        return (f"{wort[:1].upper()}{wort[1:]} {verb} **{WEEKDAYS[tag.weekday()]}, {tag.day} "
                f"{MONTHS[tag.month - 1].title()} {tag.year}**.")
    # 18.2.2: "When is next Friday?", "What day was last Sunday?" -- vorher "Sorry".
    tage_en = [w.lower() for w in WEEKDAYS]
    naechst_ = re.search(r"\b(next|coming|last|previous)\s+(" + "|".join(tage_en)
                         + r")(?:'s)?\b", kern)
    if naechst_ and re.match(r"(?:when|what|which)\b", kern):
        nummer = tage_en.index(naechst_.group(2))
        if naechst_.group(1) in ("next", "coming"):
            tag = heute + timedelta(days=(nummer - heute.weekday() - 1) % 7 + 1)
            return f"Next {WEEKDAYS[nummer]} is **{_englisches_datum(tag)}**."
        tag = heute - timedelta(days=(heute.weekday() - nummer - 1) % 7 + 1)
        return f"Last {WEEKDAYS[nummer]} was **{_englisches_datum(tag)}**."
    # 16.5.7: "How many days in 2028?" -- "Wie viele Tage hat 2028?" ging schon.
    jahres_frage = re.fullmatch(r"how\s+many\s+days\s+(?:are\s+(?:there\s+)?in\s+|in\s+|does\s+)"
                         r"(?:the\s+year\s+)?(\d{4})(?:\s+have)?", kern)
    if jahres_frage and 1 <= int(jahres_frage.group(1)) <= 9999:
        jahr = int(jahres_frage.group(1))
        return f"{jahr} has **{366 if calendar.isleap(jahr) else 365} days**."
    # 16.4.5: "What week number is it?" und "What's the week number?" verfehlten das Muster.
    if re.fullmatch(r"(?:what|which)\s+(?:calendar\s+)?week(?:\s+number)?\s+(?:is\s+it|are\s+we"
                    r"\s+in)(?:\s+(?:now|today))?|(?:what(?:\s+is|'s|s)?\s+the\s+)?(?:current\s+)?"
                    r"week\s+number(?:\s+(?:now|today))?", kern):
        return f"It is **week {heute.isocalendar()[1]}**."
    ziele = {"christmas eve": (12, 24), "christmas": (12, 25), "new year's eve": (12, 31),
             "new years eve": (12, 31), "new year": (1, 1), "new year's": (1, 1),
             "new years": (1, 1), "halloween": (10, 31), "valentine's day": (2, 14),
             "valentines day": (2, 14)}
    namen_ = "|".join(sorted(ziele, key=len, reverse=True))
    anlass_ = re.search(r"\bwhat\s+day\s+(?:of\s+the\s+week\s+)?(?:is|will\s+be|falls)\s+"
                        r"(?:on\s+)?(" + namen_ + r")(?:\s+(?:in\s+)?(\d{4}))?\b", kern)
    if anlass_:
        # 16.4.5: "What day of the week is Christmas?" -- vorher "Sorry".
        monat, tag_nr = ziele[anlass_.group(1)]
        jahr_ = int(anlass_.group(2) or heute.year)
        if not 1 <= jahr_ <= 9999:
            # 19.0.1: Jahr 0000 brach mit ValueError ab (allgemeiner Fehlertext).
            return JAHR_AUSSERHALB_EN
        ziel = date(jahr_, monat, tag_nr)
        if not anlass_.group(2) and ziel < heute:
            ziel = date(heute.year + 1, monat, tag_nr)
        name = anlass_.group(1).title().replace("'S", "'s")
        zeitform = "was" if ziel < heute else "is"
        return (f"{name} {ziel.year} ({MONTHS[ziel.month - 1].title()} {ziel.day}) {zeitform} a "
                f"**{WEEKDAYS[ziel.weekday()]}**.")
    treffer = re.search(r"\bhow\s+(?:many\s+(days|weeks)|long)\s+(?:is\s+it\s+|are\s+there\s+|"
                        r"are\s+left\s+)?(?:until|till|til|to|before)\s+(" + namen_ + r")\b",
                        kern)
    if treffer:
        monat, tag_nr = ziele[treffer.group(2)]
        ziel = date(heute.year, monat, tag_nr)
        if ziel < heute:
            ziel = date(heute.year + 1, monat, tag_nr)
        tage = (ziel - heute).days
        name = treffer.group(2).title().replace("'S", "'s")
        if tage == 0:
            return f"{name} is today!"
        if treffer.group(1) == "weeks" and tage >= 7:
            # 16.4.5: "How many weeks until New Year?" -- vorher "Sorry".
            wochen, rest = divmod(tage, 7)
            mehr = f" and {rest} day{'s' * (rest != 1)}" if rest else ""
            return (f"There are **{wochen} week{'s' * (wochen != 1)}{mehr}** until {name} "
                    f"({ziel.isoformat()}).")
        return f"There {'is' if tage == 1 else 'are'} **{tage:,} day{'s' * (tage != 1)}** until " \
               f"{name} ({ziel.isoformat()})."
    wurf = re.fullmatch(r"(?:please\s+)?(?:can\s+you\s+)?(?:roll|throw|flip|toss)\s+"
                        r"(?:(a|an|one|the|two|three|four|five|[1-9]|10)\s+)?"
                        r"(?:([1-9]|1\d|20)?d(4|6|8|10|12|20|100)|(dice|die|coins?))"
                        r"(?:\s+(twice|three\s+times|(?:[2-9]|10)\s+times))?(?:\s+for\s+me)?",
                        kern)
    if wurf:
        # 16.4.5: "Roll a dice", "Flip a coin". 17.1.1: auch "Roll two dice", "Roll a die
        # twice", "Roll a d20", "Flip two coins" -- vorher "Sorry".
        rnd = random.SystemRandom()
        zahlen_ = {"two": 2, "three": 3, "four": 4, "five": 5}
        wort, viele_, seiten_, ding, mal = wurf.groups()
        n = zahlen_.get(wort or "") or (int(wort) if (wort or "").isdigit() else 1)
        n = int(viele_) if viele_ else n
        if mal:
            n *= 2 if mal == "twice" else 3 if mal.startswith("three") else int(mal.split()[0])
        if ding and ding.startswith("coin"):
            return "🪙 " + ", ".join(f"**{rnd.choice(('Heads', 'Tails'))}**" for _ in range(n))
        seiten = int(seiten_ or 6)
        wuerfe = [rnd.randint(1, seiten) for _ in range(n)]
        art = f" (d{seiten})" if seiten != 6 else ""
        if n == 1:
            return f"🎲 Rolled{art}: **{wuerfe[0]}**"
        return f"🎲 Rolled{art}: {' + '.join(map(str, wuerfe))} = **{sum(wuerfe)}**"
    treffer = re.fullmatch(r"(?:what\s+(?:are|is)\s+)?(?:the\s+)?prime\s+(?:factors|"
                           r"factori[sz]ation)\s+of\s+(\d{1,10})|factori[sz]e\s+(\d{1,10})", kern)
    if treffer:
        # 17.1.1: "Prime factors of 360" -- vorher eine deutsche Absage.
        n = int(treffer.group(1) or treffer.group(2))
        if n < 2:
            return f"{n} has no prime factors."
        faktoren_, rest_, t = [], n, 2
        while t * t <= rest_:
            while rest_ % t == 0:
                faktoren_.append(t)
                rest_ //= t
            t += 1
        if rest_ > 1:
            faktoren_.append(rest_)
        return f"{n:,} = **{' × '.join(map(str, faktoren_))}**"
    if re.fullmatch(r"how\s+many\s+days\s+(?:are\s+(?:there\s+)?in|does)\s+(?:this|the)\s+"
                    r"(?:current\s+)?year(?:\s+have)?", kern):
        # 17.1.1: "How many days are in this year?" -- "How many days in 2028?" ging schon.
        return (f"{heute.year} has **{366 if calendar.isleap(heute.year) else 365} days**.")
    treffer = re.fullmatch(r"(?:what\s+is\s+|what'?s\s+)?(\d{1,3}(?:\.\d+)?)\s*%\s+off\s+"
                           r"(?:of\s+)?(\$|€)?\s*(\d[\d,]*(?:\.\d+)?)\s*"
                           r"(dollars?|euros?|usd|eur)?", kern)
    if treffer:
        # 17.1.1: "20% off 50 dollars" -- auf Deutsch ging "20 % Rabatt auf 50 €".
        p_, g_ = float(treffer.group(1)), float(treffer.group(3).replace(",", ""))
        zeichen = treffer.group(2) or treffer.group(4) or ""
        e = (" €" if zeichen in ("€", "euro", "euros", "eur") else " $" if zeichen else "")
        return _englisch(f"{gefragt(p_)} % off {gefragt(g_)}{e} is **{schoen(g_ * (1 - p_ / 100))}"
                         f"{e}** (you save {schoen(g_ * p_ / 100)}{e}).")
    treffer = re.search(r"\bwhen\s+is\s+mother'?s\s+day(?:\s+(?:in\s+)?(\d{4}))?\b", kern)
    if treffer:
        # 16.4.5: Muttertag (zweiter Sonntag im Mai, in Deutschland und den USA) -- vorher "Sorry".
        jahr_ = int(treffer.group(1) or heute.year)
        if not 1 <= jahr_ <= 9998:
            return JAHR_AUSSERHALB_EN
        erster = date(jahr_, 5, 1)
        tag_ = erster.replace(day=1 + (6 - erster.weekday()) % 7 + 7)
        if not treffer.group(1) and tag_ < heute:
            erster = date(jahr_ + 1, 5, 1)
            tag_ = erster.replace(day=1 + (6 - erster.weekday()) % 7 + 7)
        return (f"Mother's Day (Germany and the US) is on **Sunday, {MONTHS[4].title()} "
                f"{tag_.day}, {tag_.year}**.")
    treffer = re.search(r"\bwhen\s+is\s+easter(?:\s+sunday)?(?:\s+(?:in\s+)?(\d{4}))?\b", kern)
    if treffer:
        jahr = int(treffer.group(1) or heute.year)
        ostertag = ostern(jahr)
        if not treffer.group(1) and ostertag < heute:
            ostertag = ostern(jahr + 1)
        return (f"Easter Sunday is on **{ostertag.isoformat()}** "
                f"({MONTHS[ostertag.month - 1].title()} {ostertag.day}).")
    treffer = re.search(r"\bis\s+(\d{1,4})\s+a\s+leap\s+year\b", kern)
    if treffer:
        jahr = int(treffer.group(1))
        if calendar.isleap(jahr):
            return f"Yes, **{jahr}** is a leap year (366 days)."
        return f"No, {jahr} is not a leap year (365 days)."
    treffer = re.search(r"\bis\s+(-?\d{1,12})\s+(?:a\s+)?prime(?:\s+number)?\b", kern)
    if treffer:
        n = int(treffer.group(1))
        if n < 2:
            return f"No, {n} is not a prime number. Prime numbers start at 2."
        teiler = next((t for t in range(2, int(n ** 0.5) + 1) if n % t == 0), 0)
        if teiler:
            return (f"No, {n:,} is not a prime number: it can be divided by {teiler:,} "
                    f"({teiler:,} × {n // teiler:,}).")
        return f"Yes, **{n:,}** is a prime number."
    treffer = re.search(r"\b(\d{1,4})\s+factorial\b|\bfactorial\s+of\s+(\d{1,4})\b", kern)
    if treffer:
        n = int(treffer.group(1) or treffer.group(2))
        if n > 100:
            return "That gets too big – I calculate factorials up to 100."
        return f"{n}! = **{math.factorial(n):,}**"
    treffer = re.search(r"\b(average|mean|sum)\s+of\s+(-?\d+(?:\.\d+)?(?:(?:\s*,\s*|\s+and\s+|"
                        r"\s*,\s*and\s+|\s+)-?\d+(?:\.\d+)?)+)", kern)
    if treffer:
        werte_ = [float(w) for w in re.findall(r"-?\d+(?:\.\d+)?", treffer.group(2))]
        ergebnis = sum(werte_) if treffer.group(1) == "sum" else sum(werte_) / len(werte_)
        art = "sum" if treffer.group(1) == "sum" else "average"
        return _englisch(f"The {art} of {len(werte_)} numbers is **{schoen(ergebnis, 4)}**.")
    # 17.1.0: "How many days does this month have?", "... in the current month?"
    if re.search(r"\bhow\s+many\s+days\b", kern):
        kern = re.sub(r"\b(?:this|the\s+current|current)\s+month\b|"
                      r"\bthe\s+month(?=\s+have\b|\s*$)",
                      f"{MONTHS[heute.month - 1]} {heute.year}", kern)
    # 16.4.5: auch "How many days are in February 2028?" (vorher nur "are there in")
    treffer = re.search(r"\bhow\s+many\s+days\s+(?:are\s+(?:there\s+)?|does\s+|is\s+)?(?:in\s+)?(" +
                        "|".join(MONTHS) + r")(?:\s+(\d{4}))?(?:\s+have)?\b", kern)
    if treffer:
        jahr = int(treffer.group(2) or heute.year)
        nummer = MONTHS.index(treffer.group(1)) + 1
        tage = calendar.monthrange(jahr, nummer)[1]
        return f"{treffer.group(1).title()} {jahr} has **{tage} days**."
    teil = re.search(r"\b(half|a\s+third|one\s+third|a\s+quarter|one\s+quarter|quarter)\s+of\s+"
                     r"(-?\d+(?:\.\d+)?)\b", kern)
    if teil:
        name = re.sub(r"\s+", " ", teil.group(1))
        anteil = {"half": 2, "a third": 3, "one third": 3}.get(name, 4)
        wert = float(teil.group(2)) / anteil
        return _englisch(f"{name.capitalize()} of {teil.group(2)} is **{schoen(wert, 4)}**.")
    trinkgeld_en = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:%|percent)\s+tip\s+(?:on|for)\s+\$?"
                             r"(\d+(?:\.\d+)?)", kern)
    if trinkgeld_en:
        satz, betrag = float(trinkgeld_en.group(1)), float(trinkgeld_en.group(2))
        tip = betrag * satz / 100
        return _englisch(f"A {schoen(satz)} % tip on {schoen(betrag, 2)} is **{schoen(tip, 2)}** "
                         f"– {schoen(betrag + tip, 2)} in total.")
    if re.search(r"\bhow\s+many\s+days\s+(?:are\s+there\s+)?in\s+a\s+year\b", kern):
        return ("A year has **365 days** – a leap year has 366. "
                f"{heute.year} has {366 if calendar.isleap(heute.year) else 365}.")
    if re.search(r"\bwhat\s+day\s+(?:of\s+the\s+week\s+)?(?:was|is|will)\b", kern):
        gesucht = _en_datum(kern, heute)
        if gesucht:
            zeitform = "was" if gesucht < heute else "is" if gesucht == heute else "will be"
            return (f"{MONTHS[gesucht.month - 1].title()} {gesucht.day}, {gesucht.year} "
                    f"{zeitform} a **{WEEKDAYS[gesucht.weekday()]}**.")
    treffer = re.search(r"\bhow\s+old\s+am\s+i\b.*\bborn\s+in\s+(\d{4})\b|"
                        r"\bborn\s+in\s+(\d{4})\b.*\bhow\s+old\b", kern)
    if treffer:
        jahr = int(treffer.group(1) or treffer.group(2))
        if jahr > heute.year:
            return f"{jahr} is still in the future."
        return (f"If you were born in {jahr}, you turn **{heute.year - jahr}** this year (or "
                "already have, depending on your birthday).")
    return ""


_ANLASS_EN_NAMEN = {"Neujahr": "New Year's Day", "Karfreitag": "Good Friday",
                    "Ostermontag": "Easter Monday", "Tag der Arbeit": "Labour Day",
                    "Christi Himmelfahrt": "Ascension Day", "Pfingstmontag": "Whit Monday",
                    "Tag der Deutschen Einheit": "German Unity Day",
                    "1. Weihnachtstag": "Christmas Day", "2. Weihnachtstag": "Boxing Day"}
_WITZE_EN = ("Why don't skeletons fight each other? They don't have the guts.",
             "What do you call a fake noodle? An impasta.",
             "Why did the scarecrow win an award? He was outstanding in his field.",
             "I told my computer I needed a break. It said: No problem, I'll go to sleep.",
             "Why can't a bicycle stand on its own? It's two tired.")
_ZITATE_EN = ("“The best way to predict the future is to create it.” (Peter Drucker)",
              "“It always seems impossible until it's done.” (Nelson Mandela)",
              "“Simplicity is the ultimate sophistication.” "
              "(often attributed to Leonardo da Vinci)")
_MONDPHASEN_EN = ("new moon 🌑", "waxing crescent 🌒", "first quarter 🌓", "waxing gibbous 🌔",
                  "full moon 🌕", "waning gibbous 🌖", "last quarter 🌗", "waning crescent 🌘")


def _prozent_englisch(text: str) -> str:
    """17.1.1: Prozent-Antworten auf Englisch ("sind" -> "is", "Unterschied" -> "difference")."""
    for alt, neu in ((" mehr als ", " more than "), (" weniger als ", " less than "),
                     ("(Unterschied: ", "(difference: "), (" größer als ", " bigger than "),
                     (" kleiner als ", " smaller than "), (" von ", " of "),
                     (" ohne Mehrwertsteuer ", " without VAT "), (" % MwSt.: ", " % VAT: ")):
        text = text.replace(alt, neu)
    return _englisch(text)


def _en_uhrzeit(text: str) -> tuple[int, int] | None:
    """"3 pm" -> (15, 0), "9:30 am" -> (9, 30), "15:00" -> (15, 0)."""
    treffer = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", text) or re.search(
        r"\b(\d{1,2}):(\d{2})\b()", text)
    if not treffer:
        return None
    stunde, minute = int(treffer.group(1)), int(treffer.group(2) or 0)
    teil = (treffer.group(3) or "").replace(".", "")
    if teil == "pm" and stunde < 12:
        stunde += 12
    if teil == "am" and stunde == 12:
        stunde = 0
    return (stunde, minute) if stunde < 24 and minute < 60 else None


_FAKTEN_EN = ("Honey never really spoils – edible honey was found in ancient Egyptian tombs.",
              "Octopuses have three hearts and blue blood.",
              "Bananas are berries, but strawberries are not.",
              "A day on Venus is longer than a year on Venus.",
              "Sharks are older than trees.")
_ZEICHEN_EN = {"Steinbock ♑": "Capricorn ♑", "Wassermann ♒": "Aquarius ♒",
               "Fische ♓": "Pisces ♓",
               "Widder ♈": "Aries ♈", "Stier ♉": "Taurus ♉", "Zwillinge ♊": "Gemini ♊",
               "Krebs ♋": "Cancer ♋", "Löwe ♌": "Leo ♌", "Jungfrau ♍": "Virgo ♍",
               "Waage ♎": "Libra ♎", "Skorpion ♏": "Scorpio ♏", "Schütze ♐": "Sagittarius ♐"}
_ZAHLWOERTER_EN = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                   "eight": 8, "nine": 9, "ten": 10, "a": 1, "an": 1}


def _englisches_datum(tag: date) -> str:
    return f"{WEEKDAYS[tag.weekday()]}, {MONTHS[tag.month - 1].title()} {tag.day}, {tag.year}"


def englisch_vorab(kern: str, heute: date) -> str:
    """17.1.1: Englische Fragen, die die allgemeine Weltsprachen-Antwort falsch beantwortete.

    "What day is it in 10 days?" und "What date is it in 3 months?" bekamen das Datum von heute.
    """
    # 20.2.4: "What's the date in 90 days?" bekam das Datum von heute.
    kern = re.sub(r"^what(?:'s|\s+is|\s+will)\s+the\s+date(?:\s+be)?\s+in\b",
                  "what date is it in", kern)
    treffer = re.fullmatch(r"(?:what|which)\s+(?:day|date)\s+(?:is\s+it|will\s+it\s+be|is)\s+in\s+"
                           r"(\d{1,4}|a|an|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
                           r"(days?|weeks?|months?|years?)|(?:what|which)\s+(?:day|date)\s+"
                           r"(?:was\s+it|was)\s+(\d{1,4}|a|an|one|two|three|four|five|six|seven|"
                           r"eight|nine|ten)\s+(days?|weeks?|months?|years?)\s+ago|what\s+was\s"
                           r"+the\s+"
                           r"date\s+(\d{1,4}|a|an|one|two|three)\s+(days?|weeks?|months?|years?"
                           r")\s+ago",
                           kern)
    if not treffer:
        return ""
    roh, art = next((a, b) for a, b in zip(treffer.groups()[::2], treffer.groups()[1::2],
                                           strict=True) if a)
    n = int(roh) if roh.isdigit() else _ZAHLWOERTER_EN[roh]
    zurueck = "ago" in kern
    if art.startswith(("month", "year")):
        monate = n * (12 if art.startswith("year") else 1)
        tag = _monate_spaeter(heute, -monate if zurueck else monate)
    else:
        tage = n * (7 if art.startswith("week") else 1)
        try:
            tag = heute + timedelta(days=-tage if zurueck else tage)
        except OverflowError:
            tag = None
    if tag is None:
        return "That date is outside the calendar I can handle (years 1 to 9999)."
    einheit = f"{n} {art.rstrip('s')}{'s' * (n != 1)}"
    if zurueck:
        return f"{einheit} ago it was **{_englisches_datum(tag)}**."
    return f"In {einheit} it will be **{_englisches_datum(tag)}**."


def englisch_alltag(frage: str, kern: str, heute: date, jetzt: datetime) -> str:
    """17.1.1: Rest, Runden, gerade, teilbar, Teiler, Buchstaben, Wahl -- vorher "Sorry"."""
    rnd = random.SystemRandom()
    treffer = (re.fullmatch(r"(?:what\s+is\s+)?(\d{1,12})\s+divided\s+by\s+(\d{1,12})\s+with\s+"
                            r"(?:a\s+)?remainder", kern)
               or re.fullmatch(r"(?:what\s+is\s+)?the\s+remainder\s+(?:of|when)\s+(\d{1,12})\s+"
                               r"(?:is\s+)?divided\s+by\s+(\d{1,12})", kern))
    if treffer:
        a, b = int(treffer.group(1)), int(treffer.group(2))
        if b == 0:
            return "You can't divide by zero."
        ganz, rest = divmod(a, b)
        return (f"{a:,} ÷ {b:,} = **{ganz:,} remainder {rest:,}** "
                f"({ganz:,} × {b:,} + {rest:,} = {a:,}).")
    treffer = re.fullmatch(r"round\s+(-?\d+(?:\.\d+)?)\s+to\s+(?:the\s+nearest\s+)?(\d|one|two|"
                           r"three|"
                           r"four|five|whole\s+number|integer|ten|hundred|thousand)"
                           r"(?:\s+decimal(?:\s+places?|s)?|\s+places?)?", kern)
    if treffer:
        wert, ziel = float(treffer.group(1)), treffer.group(2)
        stellen = {"whole number": 0, "integer": 0, "ten": -1, "hundred": -2, "thousand": -3}.get(
            re.sub(r"\s+", " ", ziel))
        if stellen is None:
            stellen = int(ziel) if ziel.isdigit() else _ZAHLWOERTER_EN[ziel]
        from decimal import ROUND_HALF_UP, Decimal

        gerundet = Decimal(treffer.group(1)).quantize(Decimal(1).scaleb(-stellen),
                                                       rounding=ROUND_HALF_UP)
        text = f"{gerundet:f}" if stellen > 0 else f"{int(gerundet):,}"
        return f"Rounded: **{text}**" if wert == wert else ""
    treffer = re.fullmatch(r"is\s+(-?\d{1,15})\s+(?:an?\s+)?(even|odd)(?:\s+number)?", kern)
    if treffer:
        n, art = int(treffer.group(1)), treffer.group(2)
        gerade = n % 2 == 0
        if (art == "even") == gerade:
            return f"Yes, **{n:,}** is {art}."
        return f"No, {n:,} is {'even' if gerade else 'odd'}."
    treffer = re.fullmatch(r"is\s+(-?\d{1,15})\s+divisible\s+by\s+(-?\d{1,15})", kern)
    if treffer:
        a, b = int(treffer.group(1)), int(treffer.group(2))
        if b == 0:
            return "Nothing is divisible by zero."
        if a % b == 0:
            return f"Yes, {a:,} is divisible by {b:,} ({a:,} ÷ {b:,} = **{a // b:,}**)."
        return f"No, {a:,} ÷ {b:,} leaves a remainder of **{a % b:,}**."
    treffer = re.fullmatch(r"(?:what\s+are\s+)?(?:the\s+|all\s+)?(?:divisors|factors)\s+of\s+"
                           r"(\d{1,9})", kern)
    if treffer and int(treffer.group(1)) >= 1:
        n = int(treffer.group(1))
        teiler = sorted({t for i in range(1, math.isqrt(n) + 1) if n % i == 0
                         for t in (i, n // i)})
        return f"{n:,} has **{len(teiler)} divisors**: {', '.join(map(str, teiler))}."
    treffer = re.fullmatch(r"how\s+many\s+vowels\s+(?:are\s+)?(?:in|does)\s+[\"'“]?([a-zäöüß]+)"
                           r"[\"'”]?(?:\s+have)?", kern)
    if treffer:
        wort = treffer.group(1)
        anzahl = sum(1 for c in wort if c in "aeiouäöü")
        return f"“{wort}” has **{anzahl} vowel{'s' * (anzahl != 1)}**."
    treffer = (re.fullmatch(r"count\s+(?:the\s+)?(?:letter\s+)?[\"']?([a-z])[\"']?s?\s+in\s+"
                            r"[\"'“]?([a-z]+)[\"'”]?", kern)
               or re.fullmatch(r"how\s+many\s+(?:times\s+(?:does\s+)?)?[\"']?([a-z])[\"']?s?\s+"
                               r"(?:are\s+there\s+)?in\s+[\"'“]?([a-z]+)[\"'”]?(?:\s+app"
                               r"ear)?", kern))
    if treffer:
        anzahl = treffer.group(2).count(treffer.group(1))
        return (f"“{treffer.group(1)}” appears **{anzahl} time{'s' * (anzahl != 1)}** in "
                f"“{treffer.group(2)}”.")
    treffer = re.fullmatch(r"(?:what\s+is\s+|what'?s\s+)?(double|triple|twice)\s+(?:of\s+)?"
                           r"(-?\d+(?:\.\d+)?)", kern)
    if treffer:
        faktor = 3 if treffer.group(1) == "triple" else 2
        wert = float(treffer.group(2))
        return _englisch(f"{treffer.group(1).capitalize()} {gefragt(wert)} is "
                         f"**{schoen(wert * faktor)}**.")
    treffer = re.fullmatch(r"sort\s*:?\s*(.+)", kern)
    if treffer and "," in treffer.group(1):
        teile = [t.strip() for t in re.split(r",|\band\b", frage.split(":", 1)[-1]
                                               if ":" in frage else treffer.group(1)) if t.strip()]
        teile = [re.sub(r"^sort\s+", "", t, flags=re.IGNORECASE).strip(" .?!") for t in teile]
        if len(teile) >= 2:
            if all(re.fullmatch(r"-?\d+(?:\.\d+)?", t) for t in teile):
                sortiert = sorted(teile, key=float)
            else:
                sortiert = sorted(teile, key=str.casefold)
            return f"Sorted: **{', '.join(sortiert)}**"
    # 17.1.1: Gruss, Dank und Lob -- "Hi there" bekam die deutsche Absage, "Thank you so much"
    # und "You are great" ein "Sorry" ("Thanks" und "Du bist toll" gingen).
    if re.fullmatch(r"(?:hi|hey|hello|hiya)(?:\s+(?:there|aquaticy|everyone|again))?", kern):
        return welt_texte("en").get("intro", "")
    if re.fullmatch(r"(?:thank\s+you|thanks|many\s+thanks|thx)(?:\s+(?:so|very)\s+much|\s+a\s+lot|"
                    r"\s+a\s+million)?(?:\s+(?:aquaticy|for\s+your\s+help|for\s+the\s+he"
                    r"lp))?", kern):
        return "You're welcome!"
    if re.fullmatch(r"(?:you(?:'re|\s+are)\s+(?:so\s+|really\s+|very\s+)?(?:great|awesome|amazing|"
                    r"the\s+best|cool|smart|nice|helpful|brilliant)|i\s+(?:love|like)\s+you"
                    r"(?:\s+aquaticy)?)", kern):
        return "Thank you for the kind words! I'm here for you."
    # 17.1.1: Fragen an Aquaticy selbst -- auf Deutsch gab es Antworten, auf Englisch "Sorry".
    if re.fullmatch(r"who\s+(?:made|created|built|programmed|developed|coded)\s+you|"
                    r"who(?:'s|\s+is)\s+your\s+(?:creator|developer|maker|programmer)", kern):
        return "I was programmed by Jonas. I'm Aquaticy – just ask me what you want to know."
    if re.fullmatch(r"are\s+you\s+(?:a\s+|an\s+)?(?:human|real|person|real\s+person|robot|bot|"
                    r"machine|ai|computer)", kern):
        return ("I'm an AI assistant – Aquaticy. Right now I answer without a language model, "
                "using fixed rules.")
    if re.fullmatch(r"how\s+old\s+are\s+you", kern):
        return ("I don't count years, but versions. You can see the current one at the top left "
                "next to my name.")
    if re.fullmatch(r"do\s+you\s+(?:like|love)\s+me", kern):
        return "As an AI I can't really like anyone. But I'm happy to be here for you!"
    if re.fullmatch(r"i(?:'m|\s+am|\s+feel)\s+(?:so\s+|really\s+|very\s+)?(?:happy|glad|great|"
                    r"excited|good|fine|awesome)(?:\s+today)?", kern):
        return "That's great to hear! Enjoy it."
    if re.fullmatch(r"(?:no\s*,?\s*)?(?:that(?:'s|\s+is|\s+was)\s+(?:not\s+(?:right|correct|true)|"
                    r"wrong|incorrect)|wrong\s+answer)", kern):
        return ("Thanks for letting me know! I answer without a language model, using fixed "
                "rules – so sometimes I get it wrong. Feel free to ask in a different way.")
    # 17.1.1: "How do you spell Aquaticy?" -- vorher "Sorry" ("Buchstabiere Aquaticy" ging).
    buchstaben = re.fullmatch(r"\s*(?:how\s+do\s+(?:you|i)\s+spell|spell(?:\s+out)?)\s+"
                              r"(?:the\s+word\s+)?(?!(?:my|your)\s+name\b|it\b|that\b|this\b)"
                              r"[\"'“„]?([^\"'“”]{1,40}?)[\"'”“]?[\s?!.]*",
                              frage, re.I)
    if buchstaben and buchstaben.group(1).strip():
        return " – ".join(c if c == "ß" else c.upper() for c in buchstaben.group(1)
                          if not c.isspace())
    if re.fullmatch(r"(?:answer\s+)?yes\s+or\s+no", kern):
        return f"My answer: **{rnd.choice(('Yes', 'No'))}**."
    treffer = (re.fullmatch(r"(?:choose|pick|decide)\s+between\s+(.+?)\s+(?:and|or)\s+(.+)", kern)
               or re.fullmatch(r"should\s+i\s+(?:\w+\s+)?(.+?)\s+or\s+(.+)", kern))
    if treffer and treffer.group(2) in ("not", "no"):
        # 20.2.5: "Should I text him or not?" bekam vorher "I'd say: him".
        return f"I'd say: **{rnd.choice(('Yes', 'No'))}**."
    if treffer:
        return f"I'd say: **{rnd.choice((treffer.group(1), treffer.group(2))).strip()}**."
    if re.fullmatch(r"how\s+(?:long|many\s+(?:hours|minutes))\s+(?:is\s+it\s+)?(?:still\s+)?"
                    r"(?:until|till|to)\s+midnight", kern):
        minuten = 24 * 60 - (jetzt.hour * 60 + jetzt.minute)
        std, rest = divmod(minuten, 60)
        teile_ = ([f"{std} hour{'s' * (std != 1)}"] if std else []) + (
            [f"{rest} minute{'s' * (rest != 1)}"] if rest else [])
        return f"There are **{' and '.join(teile_) or '0 minutes'}** until midnight."
    # 17.1.1: "How long until 6 pm?", "How many hours until 18:00?" -- vorher "Sorry".
    bis_ = re.fullmatch(r"how\s+(?:long|many\s+(?:hours|minutes))\s+(?:is\s+it\s+)?(?:still\s+)?"
                        r"(?:until|till|to)\s+(.+)", kern)
    uhr_ = _en_uhrzeit(bis_.group(1)) if bis_ and re.fullmatch(
        r"\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)?(?:\s+o'?clock)?",
        bis_.group(1).strip()) else None
    if bis_ and uhr_ is None and re.fullmatch(r"\d{1,2}\s+o'?clock", bis_.group(1).strip()):
        uhr_ = (int(bis_.group(1).split()[0]), 0) if int(bis_.group(1).split()[0]) < 24 else None
    if uhr_:
        ziel_ = jetzt.replace(hour=uhr_[0], minute=uhr_[1], second=0, microsecond=0)
        if ziel_ <= jetzt:
            ziel_ += timedelta(days=1)
        minuten = int((ziel_ - jetzt).total_seconds() // 60)
        std, rest = divmod(minuten, 60)
        teile_ = ([f"{std} hour{'s' * (std != 1)}"] if std else []) + (
            [f"{rest} minute{'s' * (rest != 1)}"] if rest else [])
        return (f"There are **{' and '.join(teile_) or '0 minutes'}** until "
                f"{uhr_[0]:02d}:{uhr_[1]:02d}.")
    # 17.1.1: "How long until Friday?", "How many days until Friday?" -- vorher "Sorry".
    wtag_ = re.fullmatch(r"how\s+(?:long|many\s+days)\s+(?:is\s+it\s+)?(?:still\s+)?"
                        r"(?:until|till|to)\s+(?:next\s+)?(monday|tuesday|wednesday|thursday|"
                        r"friday|saturday|sunday)", kern)
    if wtag_:
        nummer_ = [w.lower() for w in WEEKDAYS].index(wtag_.group(1))
        abstand_ = (nummer_ - heute.weekday()) % 7 or 7
        return (f"There {'is' if abstand_ == 1 else 'are'} **{abstand_} "
                f"day{'s' * (abstand_ != 1)}** until {WEEKDAYS[nummer_]}.")
    # 17.1.1: "Is racecar a palindrome?" -- vorher "Sorry" ("Ist Anna ein Palindrom?" ging).
    pal_ = re.fullmatch(r"\s*is\s+(?:the\s+word\s+)?[\"'“]?(.{1,60}?)[\"'”]?\s+a\s+"
                        r"palindrome[\s?!.]*", frage, re.I)
    if pal_ and pal_.group(1).strip():
        wort_ = pal_.group(1).strip()
        nur_ = [c.casefold() for c in wort_ if c.isalnum()]
        if nur_ and nur_ == nur_[::-1]:
            return f"Yes, “{wort_}” is a palindrome – the same forwards and backwards."
        return f"No, “{wort_}” is not a palindrome. Backwards it reads “{wort_[::-1]}”."
    # 17.1.1: "hello world in uppercase", "Convert hello to uppercase" -- vorher "Sorry".
    gross_ = re.fullmatch(r"\s*(?:(?:convert|make|write|put|change|turn)\s+)?[\"'“]?"
                          r"(.{1,200}?)[\"'”]?\s+(?:in|to|into)\s+(upper|lower)\s*case"
                          r"(?:\s+letters)?[\s?!.]*", frage, re.I)
    if gross_ and gross_.group(1).strip():
        text_ = gross_.group(1).strip()
        return text_.upper() if gross_.group(2).lower() == "upper" else text_.lower()
    treffer = re.fullmatch(r"how\s+many\s+(?:working|work|business)\s+days\s+(?:are\s+)?(?:ther"
                           r"e\s+)?"
                           r"in\s+(" + "|".join(MONTHS) + r")(?:\s+(\d{4}))?", kern)
    if treffer:
        jahr = int(treffer.group(2) or heute.year)
        nummer = MONTHS.index(treffer.group(1)) + 1
        if 1 <= jahr <= 9999:
            letzter = calendar.monthrange(jahr, nummer)[1]
            anzahl = arbeitstage(date(jahr, nummer, 1), date(jahr, nummer, letzter))
            return (f"{treffer.group(1).title()} {jahr} has **{anzahl} working days** (Monday to "
                    "Friday, without nationwide public holidays in Germany).")
    treffer = re.search(r"\b(?:zodiac|star)\s+sign\b.*?\b(" + "|".join(MONTHS)
                        + r")\s+(\d{1,2})(?:st|nd|rd|th)?\b", kern)
    if treffer:
        monat, tag_ = MONTHS.index(treffer.group(1)) + 1, int(treffer.group(2))
        if 1 <= tag_ <= calendar.monthrange(2024, monat)[1]:
            name = next(n for (m, bis), n in STERNZEICHEN if (monat, tag_) <= (m, bis))
            return (f"Someone born on {treffer.group(1).title()} {tag_} is a "
                    f"**{_ZEICHEN_EN[name]}**.")
    treffer = re.fullmatch(r"(?:what\s+is\s+)?(\d{1,2}(?:\.\d)?)\s*%\s+vat\s+(?:on|of|for)\s+"
                           r"(\$|€)?"
                           r"\s*(\d{1,9}(?:\.\d{1,2})?)\s*(dollars?|euros?|eur|usd)?", kern)
    if treffer:
        satz, netto = float(treffer.group(1)), float(treffer.group(3))
        zeichen_ = treffer.group(2) or treffer.group(4) or ""
        e = " €" if zeichen_ in ("€", "euro", "euros", "eur") else " $" if zeichen_ else ""
        steuer = netto * satz / 100
        return _englisch(f"{schoen(satz)} % VAT on {schoen(netto)}{e} is **{schoen(steuer)}{e}** "
                         f"(gross {schoen(netto + steuer)}{e}).")
    ueber = re.search(r"^(?:what|who|how|why)\b|\bfacts?\s+(?:about|by|from|of)\b", kern)
    if not ueber and re.search(
            r"\b(?:fun\s*fact|tell\s+me\s+(?:a|an|some)\s+(?:interesting\s+|random\s+)?fact|"
            r"random\s+fact|did\s+you\s+know$)\b", kern):
        return "Did you know? " + rnd.choice(_FAKTEN_EN)
    return ""


def englisch_mehr(frage: str, kern: str, holen: Holen, jetzt: datetime) -> str:
    """17.1.1: Englische Fragen, die auf Deutsch gingen -- vorher "Sorry" oder Wikipedia."""
    from zoneinfo import ZoneInfo

    heute = jetzt.date()
    rnd = random.SystemRandom()
    zahlen = [int(z) for z in re.findall(r"(?<![\d.])\d{1,9}(?![\d.])", kern)]
    if re.search(r"\b(?:greatest|highest)\s+common\s+(?:divisor|factor)|\bgcd\b|\bhcf\b",
                 kern) and len(zahlen) >= 2:
        return f"The greatest common divisor is **{math.gcd(*zahlen):,}**."
    if re.search(r"\bleast\s+common\s+multiple|\blcm\b", kern) and len(zahlen) >= 2:
        return f"The least common multiple is **{math.lcm(*zahlen):,}**."
    # 17.1.1: Median, Bruch, Buchstaben, rueckwaerts, Quersumme und Trinkgeld gingen nur auf
    # Deutsch -- auf Englisch kam "Sorry" oder sogar die deutsche Absage.
    treffer = re.fullmatch(r"(?:what\s+is\s+|what'?s\s+)?(?:the\s+)?median\s+of\s+(.+)", kern)
    werte_m = [float(z) for z in re.findall(r"-?\d+(?:\.\d+)?", treffer.group(1))] \
        if treffer else []
    if len(werte_m) >= 2:
        return _englisch(f"The median is **{schoen(statistics.median(werte_m), 4)}**.")
    treffer = re.fullmatch(r"(?:what\s+is\s+)?(-?\d+\.\d{1,9})\s+as\s+a\s+fraction", kern)
    if treffer:
        from fractions import Fraction

        bruch_ = Fraction(treffer.group(1))
        return f"{treffer.group(1)} as a fraction is **{bruch_.numerator}/{bruch_.denominator}**."
    treffer = re.fullmatch(r"how\s+many\s+letters\s+(?:are\s+)?(?:in|does)\s+[\"'“]?([^\s\"'”]+)"
                           r"[\"'”]?(?:\s+have)?", kern)
    if treffer:
        wort_ = re.search(r"[\"'“]?" + re.escape(treffer.group(1)) + r"[\"'”]?", frage,
                          re.IGNORECASE)
        stueck_ = wort_.group(0).strip("\"'“”") if wort_ else treffer.group(1)
        anzahl_ = sum(1 for c in stueck_ if c.isalpha())
        return f"“{stueck_}” has **{anzahl_} letter{'s' * (anzahl_ != 1)}**."
    treffer = re.fullmatch(r"reverse\s+(?:the\s+word\s+)?(.+)|(?:write|spell)\s+(.+?)\s+backwards",
                           kern)
    if treffer:
        stueck_ = (treffer.group(1) or treffer.group(2)).strip("\"'“” ")
        im_text = re.search(re.escape(stueck_), frage, re.IGNORECASE)
        stueck_ = im_text.group(0) if im_text else stueck_
        return f"“{stueck_}” backwards is **{stueck_[::-1]}**."
    treffer = re.fullmatch(r"(?:what\s+is\s+|what'?s\s+)?(?:the\s+)?(?:sum\s+of\s+(?:the\s+)?di"
                           r"gits|"
                           r"digit\s+sum)\s+(?:of|in)\s+(\d{1,30})", kern)
    if treffer:
        return (f"The digit sum of {treffer.group(1)} is "
                f"**{sum(int(z) for z in treffer.group(1))}**.")
    treffer = re.fullmatch(r"(?:what\s+is\s+(?:a\s+)?)?(?:tip|gratuity)\s+(?:of\s+)?(\d{1,2}(?"
                           r":\.\d+)?)\s*%"
                           r"\s+(?:on|of|for)\s+(\$|€)?\s*(\d{1,7}(?:\.\d{1,2})?)\s*"
                           r"(dollars?|euros?|usd|eur)?", kern)
    if treffer:
        satz_, betrag_ = float(treffer.group(1)), float(treffer.group(3))
        zeichen_ = treffer.group(2) or treffer.group(4) or ""
        e = " €" if zeichen_ in ("€", "euro", "euros", "eur") else " $" if zeichen_ else ""
        tg_ = betrag_ * satz_ / 100
        return _englisch(f"A {schoen(satz_)} % tip on {schoen(betrag_)}{e} is **{schoen(tg_)}{e}** "
                         f"– {schoen(betrag_ + tg_)}{e} in total.")
    # 18.2.2: Mit Vorzeichen -- "-5 in binary" ergab "5 in binary is 101".
    treffer = re.search(r"(?<![\w-])(-?\d{1,15})\s+(?:in|to|into)\s+(binary|hex|hexadecimal|"
                        r"octal)\b", kern)
    if treffer:
        n = int(treffer.group(1))
        art = treffer.group(2)
        # 17.1.1: Hex mit Grossbuchstaben wie auf Deutsch ("FF" statt "ff").
        wert = f"{n:b}" if art == "binary" else f"{n:o}" if art == "octal" else f"{n:X}"
        return f"{n:,} in {'hexadecimal' if art.startswith('hex') else art} is **{wert}**."
    treffer = re.search(r"\b(0x[0-9a-f]+|[01]{2,40})(?:\s+binary)?\s+(?:in|to|into)\s+decimal\b",
                        kern)
    if treffer:
        roh = treffer.group(1)
        dezimal = int(roh, 16) if roh.startswith("0x") else int(roh, 2)
        return f"{roh} in decimal is **{dezimal:,}**."
    treffer = re.search(r"\b(\d{1,4})\s+in\s+roman(?:\s+numerals?)?\b", kern)
    if treffer:
        n = int(treffer.group(1))
        if not 1 <= n <= 3999:
            return "I can write Roman numerals from 1 to 3999."
        return f"{n} in Roman numerals is **{roemisch(n)}**."
    treffer = re.search(r"\b([mdclxvi]{1,15})\s+in\s+(?:numbers|arabic(?:\s+numerals)?|decimal)\b",
                        kern)
    if treffer and roemisch(_roemisch_wert(treffer.group(1).upper())) == treffer.group(1).upper():
        gross = treffer.group(1).upper()
        return f"The Roman numeral {gross} is **{_roemisch_wert(gross):,}**."
    treffer = re.search(rf"\bwhat\s+percent(?:age)?\s+of\s+{ZAHL}\s+is\s+{ZAHL}|"
                        rf"{ZAHL}\s+is\s+what\s+percent(?:age)?\s+of\s+{ZAHL}", kern)
    if treffer:
        werte = [zahl(g) for g in treffer.groups() if g]
        ganz, teil = (werte[0], werte[1]) if treffer.group(1) else (werte[1], werte[0])
        if not ganz:
            return "That doesn't work with 0 as the whole."
        return _englisch(f"{gefragt(teil)} of {gefragt(ganz)} is "
                         f"**{schoen(teil / ganz * 100)} %**.")
    treffer = re.search(r"\b(?:pick|give\s+me|generate|choose|roll)?\s*(?:a\s+)?random\s+number\s+"
                        r"(?:between|from)\s+(-?\d{1,9})\s+(?:and|to)\s+(-?\d{1,9})\b", kern)
    if treffer:
        a, b = sorted((int(treffer.group(1)), int(treffer.group(2))))
        return f"Your random number between {a} and {b}: **{rnd.randint(a, b)}**"
    ueber = re.search(r"^(?:what|who|how|why)\b|\bjoke\s+(?:about|by|from|of)\b", kern)
    if not ueber and re.search(
            r"\b(?:tell|give)\s+me\s+(?:a\s+)?(?:joke|funny\s+joke)|\ba\s+joke\b|^joke$", kern):
        return rnd.choice(_WITZE_EN)
    if re.search(r"\b(?:give|tell)\s+me\s+(?:a\s+)?(?:quote|saying)|\bquote\s+of\s+the\s+day\b",
                 kern):
        return rnd.choice(_ZITATE_EN)
    if re.search(r"\b(?:generate|create|make|give\s+me|suggest|new|random|strong|secure)\b.*"
                 r"\bpassword\b|\bpassword\s+(?:generator|with\s+\d)", kern):
        return passwort(frage, englisch=True) or passwort("neues passwort " + frage, englisch=True)
    if re.search(r"\b(?:moon\s+phase|phase\s+of\s+the\s+moon|full\s+moon|new\s+moon)\b", kern) and (
            # 20.2.5: "Is a full moon dangerous?" ist keine Frage nach dem Datum.
            not re.match(r"(?:why|who|how\s+(?!many|long)|what\s+(?:is|does|causes)\s+(?:a|the)\s+"
                         r"(?:full|new)\s+moon$|does|do|can)\b", kern)
            and not re.match(r"is\s+(?!it\b|there\b|today\b|tonight\b)", kern)):
        synodisch = 29.530588853
        alter_ = (heute - date(2000, 1, 6)).days % synodisch
        phase = _MONDPHASEN_EN[int((alter_ / synodisch) * 8 + 0.5) % 8]
        gesucht = "new moon" if "new moon" in kern else "full moon"
        bis = ((synodisch - alter_) % synodisch if gesucht == "new moon"
               else (14.765 - alter_) % synodisch)
        tage = round(bis if bis > 3 else bis + synodisch)
        heute_ist = phase.startswith(gesucht)
        satz = f"Today it's a **{phase}**."
        if "phase" not in kern or heute_ist:
            satz += f" The next {gesucht} is in about **{tage} days**."
        return satz + " (Roughly calculated, accurate to a day or two.)"
    treffer = re.search(r"\bhow\s+(?:many\s+(days|weeks)|long)\s+(?:is\s+it\s+|are\s+there\s+)?"
                        r"(?:until|till|til|to|before)\s+easter\b", kern)
    if treffer:
        ziel = ostern(heute.year) if ostern(heute.year) >= heute else ostern(heute.year + 1)
        tage = (ziel - heute).days
        return (f"There {'is' if tage == 1 else 'are'} **{tage} day{'s' * (tage != 1)}** until "
                f"Easter Sunday ({MONTHS[ziel.month - 1].title()} {ziel.day}, {ziel.year}).")
    treffer = re.search(r"\bhow\s+(?:many\s+days|long)\s+(?:has\s+it\s+been|have\s+passed|"
                        r"is\s+it|are\s+there)?\s*since\b", kern)
    if treffer:
        damals = _en_datum(kern, heute)
        if damals and damals <= heute:
            tage = (heute - damals).days
            return (f"**{tage:,} day{'s' * (tage != 1)}** have passed since "
                    f"{MONTHS[damals.month - 1].title()} {damals.day}, {damals.year}.")
    treffer = re.search(r"\bwhen\s+(?:is|was)\s+(?:the\s+)?(halloween|valentine'?s(?:\s+day)?|"
                        r"thanksgiving|christmas\s+eve|christmas|new\s+year'?s\s+eve|"
                        r"new\s+year'?s(?:\s+day)?|new\s+year|"
                        r"first\s+day\s+of\s+(spring|summer|autumn|fall|winter)|"
                        r"(?:next\s+)?(?:clock|time)\s+change|clocks\s+change)\b(?:\s+(\d{4}))?",
                        kern) or re.search(r"\bwhen\s+do\s+(?:the\s+)?clocks\s+(?:change|go)", kern)
    if treffer:
        return _anlass_en(treffer, kern, heute)
    treffer = re.search(r"\bis\s+(today|tomorrow)\s+a\s+(?:public\s+|bank\s+)?holiday\b", kern)
    if treffer:
        tag = heute + timedelta(days=1 if treffer.group(1) == "tomorrow" else 0)
        namen = {d: n for d, n in feiertage(tag.year)}
        if tag in namen:
            return (f"Yes, {treffer.group(1)} is **{_ANLASS_EN_NAMEN[namen[tag]]}** – a public "
                    "holiday everywhere in Germany.")
        naechster = next((d, n) for jahr in (tag.year, tag.year + 1) for d, n in feiertage(jahr)
                         if d > tag)
        tag_n, name_n = naechster
        return (f"No, {treffer.group(1)} is not a nationwide public holiday in Germany. The next "
                f"one is **{_ANLASS_EN_NAMEN[name_n]}** on {WEEKDAYS[tag_n.weekday()]}, "
                f"{MONTHS[tag_n.month - 1].title()} {tag_n.day}.")
    treffer = re.search(r"\b(?:what|which)\s+(?:public\s+)?holidays\s+"
                        r"(?:are\s+(?:there\s+)?)?in\s+(" + "|".join(MONTHS) + r"|(\d{4}))\b",
                        kern)
    if treffer:
        jahr = int(treffer.group(2)) if treffer.group(2) else heute.year
        liste = [(d, n) for d, n in feiertage(jahr)
                 if treffer.group(2) or d.month == MONTHS.index(treffer.group(1)) + 1]
        if not liste:
            return "There's no nationwide public holiday in Germany that month."
        return "Nationwide public holidays in Germany:\n" + "\n".join(
            f"- **{_ANLASS_EN_NAMEN[n]}:** {WEEKDAYS[d.weekday()]}, {MONTHS[d.month - 1].title()} "
            f"{d.day}, {d.year}" for d, n in liste)
    if re.search(r"\bhow\s+old\b|\bborn\b.*\bhow\s+old\b", kern) and re.search(r"\bborn\b", kern):
        geboren = _en_datum(kern, heute)
        if geboren:
            if geboren > heute:
                return "That date is still in the future."
            jahre = heute.year - geboren.year - ((heute.month, heute.day)
                                                 < (geboren.month, geboren.day))
            geburtstag = im_jahr(geboren, heute.year)
            if geburtstag < heute:
                geburtstag = im_jahr(geboren, heute.year + 1)
            bis = (geburtstag - heute).days
            rest = (" Happy birthday! 🎉" if bis == 0 else
                    f" The next birthday is in {bis} day{'s' * (bis != 1)}.")
            return f"That's **{jahre} years** old.{rest}"
    treffer = re.search(r"\btime\s+difference\s+between\s+(.+?)\s+and\s+(.+)$", kern)
    if treffer:
        zonen = []
        for ort in treffer.groups():
            gefunden = _zone_von(original(frage, ort.strip(" ?")), holen)
            if isinstance(gefunden, str):
                return f"I can't find a time zone for “{ort.strip(' ?')}”."
            zonen.append(gefunden)
        versatz = [jetzt.astimezone(ZoneInfo(z)).utcoffset() for z, _ in zonen]
        if versatz[0] is None or versatz[1] is None:
            return ""
        diff = (versatz[1] - versatz[0]).total_seconds() / 3600
        if not diff:
            return f"**{zonen[0][1]}** and **{zonen[1][1]}** have the same time right now."
        minuten = round(abs(diff) * 60)
        std, rest_ = divmod(minuten, 60)
        menge = f"{std} hour{'s' * (std != 1)}" + (f" {rest_} minutes" if rest_ else "")
        return (f"**{zonen[1][1]}** is **{menge}** {'ahead of' if diff > 0 else 'behind'} "
                f"**{zonen[0][1]}** right now.")
    treffer = re.search(r"\bif\s+it'?s\s+(.+?)\s+(?:here|in\s+.+?)\s*,?\s*what\s+time\s+is\s+it\s+"
                        r"(?:then\s+)?in\s+(.+)$", kern)
    if treffer:
        uhr = _en_uhrzeit(treffer.group(1))
        gefunden = _zone_von(original(frage, treffer.group(2).strip(" ?")), holen)
        if uhr and not isinstance(gefunden, str):
            hier = jetzt.replace(hour=uhr[0], minute=uhr[1], second=0, microsecond=0)
            dort = hier.astimezone(ZoneInfo(gefunden[0]))
            return (f"If it's {hier:%H:%M} where you are, it's **{dort:%H:%M}** in "
                    f"**{gefunden[1]}**.")
    treffer = re.search(r"\bwhat\s+time\s+(?:will\s+it\s+be|is\s+it)\s+in\s+(\d{1,3})\s+(hours?|"
                        r"minutes?)\b|\bwhat\s+time\s+was\s+it\s+(\d{1,3})\s+(hours?|minutes?)\s+"
                        r"ago\b", kern)
    if treffer:
        anzahl = int(treffer.group(1) or treffer.group(3))
        einheit = treffer.group(2) or treffer.group(4)
        schritt = timedelta(hours=anzahl) if einheit.startswith("hour") else timedelta(
            minutes=anzahl)
        if treffer.group(1):
            return f"In {anzahl} {einheit} it will be **{jetzt + schritt:%H:%M}**."
        return f"{anzahl} {einheit} ago it was **{jetzt - schritt:%H:%M}**."
    if re.search(r"^i(?:'m|\s+am|\s+feel|\s+feel\s+so|\s+am\s+feeling)\s+"
                 r"(?:so\s+|really\s+|very\s+)?"
                 r"(sad|down|unhappy|lonely|bored|tired|hungry|stressed|scared|afraid|anxious|"
                 r"worried|nervous)$", kern):
        # 17.1.1: auch "I am scared" -- vorher die deutsche Absage ("Ich habe Angst" ging).
        stimmung = re.search(r"(sad|down|unhappy|lonely|bored|tired|hungry|stressed|scared|afraid|"
                             r"anxious|worried|nervous)$", kern)
        art = stimmung.group(1) if stimmung else "sad"
        return {"sad": "I'm sorry to hear that. You don't have to achieve anything today – be kind "
                       "to yourself. A short walk or a glass of water can help a little.",
                "down": "I'm sorry you feel down. Maybe talk to someone you trust – that often "
                        "helps more than you'd think.",
                "unhappy": "I'm sorry to hear that. Be kind to yourself today.",
                "lonely": "Feeling lonely is hard. Maybe message a friend or someone you trust – "
                          "even a short chat can help.",
                "bored": "How about this: learn five words in a new language, try a new recipe or "
                         "go for a short walk.",
                "tired": "Then a short break might help – a glass of water, fresh air, or an "
                         "early night today.",
                "hungry": "How about pancakes, pasta with tomato sauce or a quick sandwich?",
                "stressed": "Take a deep breath. Pick the one most important thing and do just "
                            "that first.",
                "scared": "I'm sorry you feel scared. You don't have to deal with it alone – talk "
                          "to someone you trust. If you're in danger, call 112 (EU) or 911 (US).",
                "afraid": "I'm sorry you feel afraid. You don't have to deal with it alone – talk "
                          "to someone you trust. If you're in danger, call 112 (EU) or 911 (US).",
                "anxious": "Take a slow, deep breath – in for four, out for six. Talking to "
                           "someone you trust often helps.",
                "worried": "That sounds hard. Writing the worry down or talking to someone you "
                           "trust often makes it smaller.",
                "nervous": "Take a slow, deep breath – in for four, out for six. You've got "
                           "this."}[art]
    return ""


def _anlass_en(treffer: re.Match[str], kern: str, heute: date) -> str:
    """17.1.1: "When is Halloween/Thanksgiving/the first day of winter/the clock change?"."""
    name = treffer.group(1) if treffer.lastindex else "clock change"
    jahr = int(treffer.group(3)) if treffer.lastindex and treffer.lastindex >= 3 and (
        treffer.group(3)) else None
    jahre = [jahr] if jahr else [heute.year, heute.year + 1]
    jahreszeiten = {"spring": (3, 20), "summer": (6, 21), "autumn": (9, 23), "fall": (9, 23),
                    "winter": (12, 21)}
    for j in jahre:
        if "clock" in name or "time change" in name or treffer.lastindex is None:
            for monat, satz in ((3, "Clocks go forward from 2 to 3 am – summer time starts."),
                                (10, "Clocks go back from 3 to 2 am – summer time ends.")):
                letzter = date(j, monat, 31)
                tag = letzter - timedelta(days=(letzter.weekday() + 1) % 7)
                if jahr or tag >= heute:
                    return (f"The next clock change in Germany is on **Sunday, "
                            f"{MONTHS[monat - 1].title()} {tag.day}, {j}**. {satz}")
            continue
        if name.startswith("first day of"):
            monat, tag_nr = jahreszeiten[treffer.group(2)]
            tag, titel = date(j, monat, tag_nr), f"The first day of {treffer.group(2)}"
        elif name == "thanksgiving":
            erster = date(j, 11, 1)
            tag = erster + timedelta(days=(3 - erster.weekday()) % 7 + 21)
            titel = "Thanksgiving (US)"
        else:
            feste = {"halloween": (10, 31, "Halloween"), "christmas eve": (12, 24, "Christmas Eve"),
                     "christmas": (12, 25, "Christmas"), "new year's eve": (12, 31,
                                                                            "New Year's Eve"),
                     "new years eve": (12, 31, "New Year's Eve")}
            schluessel = name.replace("valentines", "valentine's")
            if schluessel.startswith("valentine"):
                monat, tag_nr, titel = 2, 14, "Valentine's Day"
            elif schluessel.startswith("new year") and "eve" not in schluessel:
                monat, tag_nr, titel = 1, 1, "New Year's Day"
            else:
                monat, tag_nr, titel = feste[schluessel]
            tag = date(j, monat, tag_nr)
        if jahr or tag >= heute:
            zeitform = "was" if tag < heute else "is"
            return (f"{titel} {zeitform} on **{WEEKDAYS[tag.weekday()]}, "
                    f"{MONTHS[tag.month - 1].title()} {tag.day}, {tag.year}**.")
    return ""


def englische_zahlen(text: str) -> str:
    """'1,000,000' -> '1000000', '1,234.5' -> '1234.5' -- nur Gruppen mit drei Ziffern."""
    text = re.sub(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\d,])",
                  lambda t: t.group(0).replace(",", ""), text)
    # 20.2.5: "1.125 * 2" ergab 2,250 -- drei Stellen hinter dem Punkt galten als Tausender. Mit
    # einer Null dahinter ist die Zahl dieselbe und eindeutig.
    return re.sub(r"(?<![\d.,])(\d+\.\d{3})(?![\d,]|\.\d)", r"\g<1>0", text)


#: Diese Einheiten schreibt nur das Englische so -- dann gilt "1,000" als tausend (20.2.5).
_EN_EINHEIT = re.compile(r"\b(?:kilo|centi|milli)?(?:meters|metres|liters|litres|grams)\b|"
                         r"\b(?:miles|feet|foot|inches|pounds|ounces|gallons|hours|minutes|"
                         r"seconds|days|weeks|years)\b", re.IGNORECASE)


def welt_texte(code: str) -> dict[str, str]:
    from aquaticy import weltsprachen

    sprache = weltsprachen.SPRACHEN.get(code)
    return dict(sprache.antworten) if sprache is not None else {}


def _letzte_antwort(verlauf: list[dict[str, Any]] | None) -> str:
    for eintrag in reversed(verlauf or []):
        if isinstance(eintrag, dict) and eintrag.get("role") == "assistant":
            return str(eintrag.get("content") or "").strip()
    return ""


#: 17.1.1: Woerter, die es nur im Englischen gibt -- und welche, die nur deutsch sind.
_EN_TEXT = (
    "of the what what's whats how is are were my me i i'm im you your yours feel feeling "
    "until till since between convert calculate generate pick give tell show when where who "
    "which much many would should can could do does did please euros dollars factorial "
    "average mean square root percent password random number binary roman numerals joke "
    "prime factors factorize factorise median fraction letters reverse backwards "
    "digits digit sum tip remainder round even odd divisible divisors vowels count "
    "double triple sort choose midnight working zodiac vat fact hours minutes seconds "
    "thanks thank there great awesome love scared afraid anxious worried "
    "quote moon phase news sad happy tired hungry bored lonely today tomorrow yesterday "
    "weekend weather time it's its to into exchange pound pounds "
    "wrong incorrect that's human robot made created spell palindrome uppercase "
    "lowercase")
_EN_WOERTER = frozenset(_EN_TEXT.split())
#: 17.1.1: Diese englischen Woerter gibt es auch in anderen Sprachen ("Hoeveel is 10 / 4?",
#: "Ile to jest?") -- allein machen sie eine Frage nicht englisch.
_EN_SCHWACH_TEXT = "is to of me i im do my its it's"
_EN_SCHWACH = frozenset(_EN_SCHWACH_TEXT.split())
_DE_TEXT = (
    "der die das den dem des ein eine einen einem einer ist sind und oder wie was wann wo wer "
    "welche welcher welches welchen ich mir mich du dir nicht von zu mit auf fuer bis noch "
    "heute morgen gestern wetter uhr bitte viel viele bin hat haben gibt es wird werden kann "
    "kannst soll sollte mal doch ja nein nach im am zum zur")
_DE_WOERTER = frozenset(_DE_TEXT.split())


def _klingt_englisch(frage: str) -> bool:
    """Englisch, wenn ein englisches und kein deutsches Wort vorkommt -- und keine Umlaute."""
    if re.search(r"[äöüß]", frage, re.I):
        return False
    woerter = re.findall(r"[a-z']+", frage.lower())
    # "100 eur to usd": Menge, Einheit, "to", Einheit -- auch ohne bekanntes Wort englisch.
    if re.fullmatch(r"\s*[\d.,]+\s*[a-z$€£¥]{1,12}\s+to\s+[a-z$€£¥]{1,12}\s*[?.!]?\s*",
                    frage.lower()):
        return True
    # 17.1.1: "I am scared" -- das "am" nach "I" ist englisch, nicht "am Montag".
    ich_bin = bool(re.search(r"\bi\s+am\b", frage.lower()))
    return bool(woerter) and any(w in _EN_WOERTER and w not in _EN_SCHWACH for w in woerter) and (
        not any(w in _DE_WOERTER and not (ich_bin and w == "am") for w in woerter))


def welt_sprache(frage: str, verlauf: list[dict[str, Any]] | None = None) -> str:
    """Die Sprache der Frage -- nach "Für welchen Ort?" in einer Sprache auch die Antwort darauf."""
    from aquaticy import weltsprachen

    dauer = weltsprachen.zeitdauer_sprache(frage)
    if dauer:
        return dauer
    letzte = _letzte_antwort(verlauf)
    if letzte and len(frage.split()) <= 5:
        for sprache in weltsprachen.SPRACHEN.values():
            if sprache.antworten.get("ort") and letzte == sprache.antworten["ort"]:
                gefunden = weltsprachen.sprache_von(frage)
                return gefunden if gefunden not in ("", "de") else sprache.code
    return weltsprachen.sprache_von(frage)


#: Diese Sprachen kennen wir gut. Bei den anderen steht unter der Hilfe auch der englische Satz --
#: falls eine Uebersetzung holpert, kommt die Hilfe trotzdem an.
_KRISE_SICHER = "en es fr pt it ru zh ja ko ar hi tr pl nl id vi uk fa ro el cs sv da no fi hu he"
_KRISE_SICHER += " th"
KRISE_SICHER = frozenset(_KRISE_SICHER.split())


def welt_krise(frage: str) -> str:
    """Hilfe in der Sprache, in der jemand von einer Krise schreibt -- oder ""."""
    from aquaticy import weltsprachen

    code = weltsprachen.krise_sprache(frage)
    if not code or code in ("de", "en"):
        return ""
    text = weltsprachen.SPRACHEN[code].antworten["krise"]
    if code not in KRISE_SICHER:
        text += "\n\n" + weltsprachen.SPRACHEN["en"].antworten["krise"]
    return text


def welt_uhrzeit(ort: str, code: str, holen: Holen, jetzt: datetime) -> str:
    """Die Uhrzeit an einem Ort ("¿Qué hora es en Tokio?") -- ueber die Zeitzone des Orts."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    from aquaticy import weltsprachen

    a = weltsprachen.SPRACHEN[code].antworten
    geo = holen("https://geocoding-api.open-meteo.com/v1/search?count=1&language=en&name="
                + quote(ort))
    treffer = (geo.get("results") or [None])[0] if isinstance(geo, dict) else None
    if not isinstance(treffer, dict):
        return a["nichts"].format(x=ort)
    zone = str(treffer.get("timezone") or "")
    try:
        dort = jetzt.astimezone(ZoneInfo(zone)) if zone else None
    except (ZoneInfoNotFoundError, ValueError):
        dort = None
    if dort is None:
        return a["nichts"].format(x=ort)
    return a["zeit"].format(zeit=f"{dort:%H:%M} ({treffer.get('name') or ort})")


#: 16.4.5: "uebermorgen" in Sprachen, deren Wort sicher ist. Vorher landete "pasado mañana",
#: "après-demain" oder "послезавтра" im Ortsnamen, und gezeigt wurde heute oder morgen.
UEBERMORGEN = {
    "en": ("the day after tomorrow", "day after tomorrow"), "es": ("pasado mañana",),
    "fr": ("après-demain", "apres-demain"), "it": ("dopodomani",), "pt": ("depois de amanhã",),
    "nl": ("overmorgen",), "pl": ("pojutrze",), "ru": ("послезавтра",), "uk": ("післязавтра",),
    "cs": ("pozítří",), "sv": ("i övermorgon", "övermorgon"), "da": ("i overmorgen", "overmorgen"),
    "no": ("i overmorgen", "overmorgen"), "tr": ("yarından sonra",), "hu": ("holnapután",),
    "ro": ("poimâine",), "el": ("μεθαύριο",), "fi": ("ylihuomenna",),
}


#: Wochentage (Montag bis Sonntag) in Sprachen, deren Namen sicher sind (16.4.5).
WOCHENTAGE_WELT = {
    "en": ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"),
    "es": ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"),
    "fr": ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"),
    "it": ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"),
    "pt": ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira",
           "sábado", "domingo"),
    "nl": ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"),
    "sv": ("måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"),
    "da": ("mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag"),
    "no": ("mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag"),
    "pl": ("poniedziałek", "wtorek", "środę", "czwartek", "piątek", "sobotę", "niedzielę"),
    "ru": ("понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье"),
    "cs": ("pondělí", "úterý", "středu", "čtvrtek", "pátek", "sobotu", "neděli"),
}
#: Die Woerter davor, die mit dem Tag zusammen weg muessen ("el sábado", "on Saturday").
TAG_VORN = r"(?:(?:el|le|il|o|on|op|på|w|в|ve|v)\s+)?"


def wochentag_in(frage: str, code: str, heute: date) -> tuple[int, str, str]:
    """(Tag ab heute, Wort, Frage ohne den Tag) -- oder (-1, "", Frage)."""
    for nummer, wort in enumerate(WOCHENTAGE_WELT.get(code, ())):
        # Englisch nur mit "on/this/next" davor: "Sunday Island" ist ein Ort.
        vorn = r"(?:on|this|next)\s+" if code == "en" else TAG_VORN
        treffer = re.search(rf"(?<![\w-]){vorn}{re.escape(wort)}(?!\w)", frage, re.IGNORECASE)
        if treffer:
            rest = (frage[:treffer.start()] + " " + frage[treffer.end():]).strip()
            return (nummer - heute.weekday()) % 7, wort, rest
    return -1, "", frage


def uebermorgen_in(frage: str, code: str) -> tuple[str, str]:
    """(gefundenes Wort, Frage ohne dieses Wort) -- oder ("", Frage)."""
    for wort in UEBERMORGEN.get(code, ()):
        treffer = re.search(rf"(?<!\w){re.escape(wort)}(?!\w)", frage, re.IGNORECASE)
        if treffer:
            return treffer.group(0), (frage[:treffer.start()] + " " + frage[treffer.end():]).strip()
    return "", frage


def welt_wetter(ort: str, code: str, frage: str, holen: Holen, heute: date) -> str:
    """Das Wetter fuer *ort* -- mit Zahlen und Zeichen, die jede Sprache lesen kann."""
    from aquaticy import weltsprachen

    sprache = weltsprachen.SPRACHEN[code]
    daten: dict[str, Any] | str = wetterdaten(ort, holen, heute)
    # Gebeugte Formen ("в Москве", "Helsingissä") und Vorsilben ("בתל אביב"): noch einmal mit
    # kuerzerem Namen versuchen.
    versuche = [ort[:-1], ort[:-2]] if len(ort) >= 6 else []
    versuche += [ort[len(v):] for v in sprache.listen["vorsilben"]
                 if ort.startswith(v) and len(ort) - len(v) >= 3]
    for anders in versuche:
        if isinstance(daten, dict) or daten == NICHT_ERREICHBAR:
            break
        daten = wetterdaten(anders, holen, heute)
    if not isinstance(daten, dict) or not daten.get("tage"):
        return sprache.antworten["nichts"].format(x=ort)
    ueber, _ = uebermorgen_in(frage, code)
    wochentag, tagname, _ = wochentag_in(frage, code, heute)
    wort: tuple[str, ...]
    if ueber and len(daten["tage"]) > 2:
        tag, wort = 2, (ueber.lower(),)
    elif 0 <= wochentag < len(daten["tage"]):
        tag, wort = wochentag, (tagname,)
    else:
        tag = 1 if weltsprachen.enthaelt(frage, sprache, "morgen") and len(daten["tage"]) > 1 else 0
        wort = sprache.listen["morgen" if tag else "heute"][:1] or ("",)
    t = daten["tage"][tag]
    zeichen = WETTERCODES.get(t.get("code"), "").split(" ")[-1]
    regen = "" if t.get("regen") is None else f" · ☔ {_grad(t['regen'])} %"
    return (f"**{daten['name']}** · {wort[0]}: {zeichen} {_grad(t.get('tief'))} – "
            f"{_grad(t.get('hoch'))} °C{regen}\n\n[Open-Meteo](https://open-meteo.com)")


def welt_antwort(frage: str, code: str, holen: Holen, jetzt: datetime, wohnort: str = "",
                 verlauf: list[dict[str, Any]] | None = None) -> str:
    """Die Antwort in einer anderen Sprache -- oder "" (Englisch: dann der deutsche Weg)."""
    from aquaticy import weltsprachen

    sprache = weltsprachen.SPRACHEN.get(code)
    if sprache is None or not sprache.antworten:
        return ""
    a = sprache.antworten
    if weltsprachen.zeitdauer_sprache(frage) == code:
        return a["rueckfall"]  # "¿Cuánto tiempo dura un partido?" ist keine Wetterfrage
    # Reihenfolge = Vorrang bei gleich langen Wendungen; sonst gewinnt die laengste:
    # "субҳ ба хайр" (guten Morgen) ist ein Gruss, auch wenn "хайр" allein Tschuess heisst.
    plaudern = ("wiegehts", "info", "danke", "tschuess", "hallo")
    gefaltet = weltsprachen.norm(frage)
    if weltsprachen.nur_aus(frage, sprache, plaudern):
        gefunden = weltsprachen.treffer(gefaltet, sprache, plaudern)
        # 17.1.0: "Hello, what day is it?" kam nur als Gruss an -- "what", "day", "is" und "it"
        # sind Fuellwoerter. Steht nach dem Gruss noch eine Frage nach Datum oder Uhrzeit, gilt sie.
        frage_dabei = any(liste in ("zeit", "datum") for liste, _ in weltsprachen.treffer(
            gefaltet, sprache, (*plaudern, "zeit", "datum")))
        if gefunden and not frage_dabei:
            liste = gefunden[0][0]
            return a["intro" if liste in ("info", "hallo") else liste]
    # Ungarisch "idő", Lettisch "laiks", Serbisch "време" heissen Wetter und Zeit: Steht das
    # Wort nur in einer Zeit-Frage ("mennyi az idő"), ist es eine Zeit-Frage.
    arten = {liste for liste, _ in weltsprachen.treffer(gefaltet, sprache,
                                                         ("wetter", "zeit", "datum"))}
    wetter = "wetter" in arten
    if "zeit" in arten and not wetter and code == "en" and re.search(
            r"\bif\s+it'?s\b|\bin\s+\d+\s+(?:hours?|minutes?)\b|\bago\b|\btime\s+difference\b",
            frage, re.IGNORECASE):
        # 17.1.1: "If it's 3 pm here, what time is it in New York?" suchte vorher den Ort
        # "If it's 3 pm here New York".
        return ""
    if "zeit" in arten and not wetter:
        ort = weltsprachen.ort_aus(frage, sprache, ("zeit",))
        # 16.4.5: Ein Rest der Zeit-Frage ist kein Ort ("지금 몇 시야" suchte die Uhrzeit in "야").
        ort = " ".join(w for w in ort.split() if len(w) > 2 or not any(
            w.lower() in z for z in sprache.listen["zeit"]))
        if ort:
            return "\n".join(welt_uhrzeit(o_, code, holen, jetzt) for o_ in _welt_orte(ort))
        versatz = jetzt.utcoffset()
        stunden = int(versatz.total_seconds() // 3600) if versatz is not None else 0
        return a["zeit"].format(zeit=f"{jetzt:%H:%M} (UTC{stunden:+d})")
    if "datum" in arten and not wetter:
        if weltsprachen.enthaelt(frage, sprache, "morgen"):
            # "What is the date tomorrow?" nannte vorher das Datum von heute.
            wort = sprache.listen["morgen"][0]
            morgen = (jetzt.date() + timedelta(days=1)).isoformat()
            return f"{wort[:1].upper()}{wort[1:]}: **{morgen}**"
        return a["datum"].format(datum=jetzt.date().isoformat())
    if not wetter and _letzte_antwort(verlauf) == a["ort"] and len(frage.split()) <= 5:
        ort = frage.strip(" ?!.,;:¿¡")
        return welt_wetter(ort, code, frage, holen, jetzt.date()) if ort else a["ort"]
    if wetter and code == "en":
        # 17.1.1: Englisch nimmt den ausfuehrlichen Weg -- vorher bekam "Will it rain in Paris
        # this weekend?" das Wetter von heute und "What should I wear?" keinen Rat.
        return ""
    if wetter:
        ohne_tag = wochentag_in(uebermorgen_in(frage, code)[1], code, jetzt.date())[2]
        ort = weltsprachen.ort_aus(ohne_tag, sprache) or str(wohnort or "").strip()
        if not ort:
            return a["ort"]
        return "\n\n".join(welt_wetter(o_, code, frage, holen, jetzt.date())
                             for o_ in _welt_orte(ort))
    if code == "en":
        return ""
    ausdruck = re.search(r"[\d(][\d\s.,+\-*/()%^×÷]*[\d)]", frage)
    if ausdruck and re.search(r"[+\-*/^×÷]", ausdruck.group(0)):
        text = rechnen(ausdruck.group(0))
        if text:
            return text
    thema = weltsprachen.thema(frage, sprache)
    if thema:
        # Die Schreibweise aus der Frage: vorher hiess es „victor hugo“ statt „Victor Hugo“.
        wie_gefragt = re.search(re.escape(thema), frage, re.I)
        thema = wie_gefragt.group(0) if wie_gefragt else thema
        return wissen(thema, holen, sprache.wiki) or a["nichts"].format(x=thema)
    return a["rueckfall"]


#: 16.4.5: "und" in anderen Sprachen -- "Paris and Rome" suchte vorher einen Ort
#: "Paris and Rome". Ein Ort, der selbst "y" enthaelt (Trinidad y Tobago), wird dann zweimal
#: gesucht; das ist seltener als zwei Orte.
_UND_WELT = re.compile(r"\s+(?:and|und|y|et|e|i|og|och|en|und|ve|oraz|és|a|и|та|і)\s+|\s*,\s*",
                       re.IGNORECASE)


def _welt_orte(ort: str) -> list[str]:
    teile = [t.strip() for t in _UND_WELT.split(ort) if t.strip()]
    if len(teile) > 1 and all(len(t) >= 3 for t in teile):
        return teile[:3]
    return [ort]


def ist_standard(model: str) -> bool:
    return str(model or "").strip() == MODEL_ID


__all__ = ["LABEL", "MODEL_ID", "antwort", "ist_standard"]

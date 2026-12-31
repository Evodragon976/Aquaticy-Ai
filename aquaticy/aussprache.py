"""Schreibt aus, was eine Stimme sonst verschluckt: Zahlen, Einheiten, Abkuerzungen (21.1.3).

Die Modelle zum Sprechen lasen "12,50 €" als "zwoelf von fuenfzig" und "250 g Mehl" als "250 Gemael"
(am echten Studio nachgehoert). Deshalb bekommen sie Woerter: "zwoelf Euro fuenfzig", "zweihundert-
fuenfzig Gramm Mehl". Das gilt fuer Deutsch und Englisch, alles andere bleibt, wie es ist.

Es geht der Reihe nach von genau zu allgemein: erst Datum, Uhrzeit und Geld, dann Einheiten, zuletzt
jede Zahl, die noch dasteht. Danach steht im Text keine Ziffer mehr.
"""

from __future__ import annotations

import re
from collections.abc import Callable

_DE = ("null", "ein", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn",
       "elf", "zwölf", "dreizehn", "vierzehn", "fünfzehn", "sechzehn", "siebzehn", "achtzehn",
       "neunzehn")
_DE_ZEHNER = ("", "", "zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig",
              "neunzig")
_EN = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
       "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
       "nineteen")
_EN_ZEHNER = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
           "Oktober", "November", "Dezember")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December")

#: Einheiten hinter einer Zahl: (eine, mehrere). "eine Stunde", aber "ein Meter".
_EINHEITEN_DE: dict[str, tuple[str, str]] = {
    "km/h": ("ein Kilometer pro Stunde", "Kilometer pro Stunde"),
    "m/s": ("ein Meter pro Sekunde", "Meter pro Sekunde"),
    "°C": ("ein Grad", "Grad"), "°F": ("ein Grad Fahrenheit", "Grad Fahrenheit"),
    "°": ("ein Grad", "Grad"), "%": ("ein Prozent", "Prozent"), "‰": ("ein Promille", "Promille"),
    "km²": ("ein Quadratkilometer", "Quadratkilometer"), "m²": ("ein Quadratmeter", "Quadratmeter"),
    "qm": ("ein Quadratmeter", "Quadratmeter"), "cm²": ("ein Quadratzentimeter",
                                                        "Quadratzentimeter"),
    "m³": ("ein Kubikmeter", "Kubikmeter"), "km": ("ein Kilometer", "Kilometer"),
    "cm": ("ein Zentimeter", "Zentimeter"), "mm": ("ein Millimeter", "Millimeter"),
    "m": ("ein Meter", "Meter"), "kg": ("ein Kilogramm", "Kilogramm"),
    "mg": ("ein Milligramm", "Milligramm"), "g": ("ein Gramm", "Gramm"), "t": ("eine Tonne",
                                                                               "Tonnen"),
    "ml": ("ein Milliliter", "Milliliter"), "cl": ("ein Zentiliter", "Zentiliter"),
    "l": ("ein Liter", "Liter"), "L": ("ein Liter", "Liter"),
    "kWh": ("eine Kilowattstunde", "Kilowattstunden"), "Wh": ("eine Wattstunde", "Wattstunden"),
    "kW": ("ein Kilowatt", "Kilowatt"), "W": ("ein Watt", "Watt"), "V": ("ein Volt", "Volt"),
    "Hz": ("ein Hertz", "Hertz"), "MHz": ("ein Megahertz", "Megahertz"),
    "GHz": ("ein Gigahertz", "Gigahertz"), "KB": ("ein Kilobyte", "Kilobyte"),
    "MB": ("ein Megabyte", "Megabyte"), "GB": ("ein Gigabyte", "Gigabyte"),
    "TB": ("ein Terabyte", "Terabyte"), "h": ("eine Stunde", "Stunden"),
    "Std.": ("eine Stunde", "Stunden"), "min": ("eine Minute", "Minuten"),
    "Min.": ("eine Minute", "Minuten"), "Min": ("eine Minute", "Minuten"),
    "s": ("eine Sekunde", "Sekunden"), "Sek.": ("eine Sekunde", "Sekunden"),
    "EL": ("ein Esslöffel", "Esslöffel"), "TL": ("ein Teelöffel", "Teelöffel"),
    "Pkg.": ("eine Packung", "Packungen"), "Stk.": ("ein Stück", "Stück"),
    "Tsd.": ("ein Tausend", "Tausend"), "Mio.": ("eine Million", "Millionen"),
    "Mrd.": ("eine Milliarde", "Milliarden"),
}
_EINHEITEN_EN: dict[str, tuple[str, str]] = {
    "km/h": ("one kilometer per hour", "kilometers per hour"),
    "mph": ("one mile per hour", "miles per hour"), "m/s": ("one meter per second",
                                                            "meters per second"),
    "°C": ("one degree Celsius", "degrees Celsius"),
    "°F": ("one degree Fahrenheit", "degrees Fahrenheit"), "°": ("one degree", "degrees"),
    "%": ("one percent", "percent"), "km²": ("one square kilometer", "square kilometers"),
    "m²": ("one square meter", "square meters"), "km": ("one kilometer", "kilometers"),
    "cm": ("one centimeter", "centimeters"), "mm": ("one millimeter", "millimeters"),
    "m": ("one meter", "meters"), "kg": ("one kilogram", "kilograms"),
    "mg": ("one milligram", "milligrams"), "g": ("one gram", "grams"),
    "lbs": ("one pound", "pounds"), "lb": ("one pound", "pounds"), "oz": ("one ounce", "ounces"),
    "ft": ("one foot", "feet"), "ml": ("one milliliter", "milliliters"),
    "l": ("one liter", "liters"), "L": ("one liter", "liters"),
    "kWh": ("one kilowatt hour", "kilowatt hours"), "kW": ("one kilowatt", "kilowatts"),
    "W": ("one watt", "watts"), "V": ("one volt", "volts"), "GHz": ("one gigahertz", "gigahertz"),
    "MHz": ("one megahertz", "megahertz"), "Hz": ("one hertz", "hertz"),
    "KB": ("one kilobyte", "kilobytes"), "MB": ("one megabyte", "megabytes"),
    "GB": ("one gigabyte", "gigabytes"), "TB": ("one terabyte", "terabytes"),
    "hrs": ("one hour", "hours"), "h": ("one hour", "hours"), "mins": ("one minute", "minutes"),
    "min": ("one minute", "minutes"), "s": ("one second", "seconds"),
    "tbsp": ("one tablespoon", "tablespoons"), "tsp": ("one teaspoon", "teaspoons"),
}
_GELD = {"€": ("Euro", "Cent", "euro", "cent"), "EUR": ("Euro", "Cent", "euro", "cent"),
         "$": ("Dollar", "Cent", "dollar", "cent"), "USD": ("Dollar", "Cent", "dollar", "cent"),
         "£": ("Pfund", "Pence", "pound", "penny"), "CHF": ("Franken", "Rappen", "franc", "cent")}

#: Abkuerzungen mit Punkt. "usw." am Ende eines Satzes beendet ihn weiter (siehe :func:`_kuerzel`).
_KUERZEL_DE = {
    r"z\. ?B\.": "zum Beispiel", r"d\. ?h\.": "das heißt", r"u\. ?a\.": "unter anderem",
    r"v\. ?a\.": "vor allem", r"z\. ?T\.": "zum Teil", r"o\. ?[äÄ]\.": "oder Ähnliches",
    r"u\. ?[äÄ]\.": "und Ähnliches", r"i\. ?d\. ?R\.": "in der Regel",
    r"v\. ?Chr\.": "vor Christus", r"n\. ?Chr\.": "nach Christus", r"s\. ?o\.": "siehe oben",
    r"s\. ?u\.": "siehe unten", r"usw\.": "und so weiter", r"bzw\.": "beziehungsweise",
    r"[Cc]a\.": "etwa", r"etc\.": "et cetera", r"[Ee]vtl\.": "eventuell",
    r"[Gg]gf\.": "gegebenenfalls", r"[Ii]nkl\.": "inklusive", r"[Zz]zgl\.": "zuzüglich",
    r"[Vv]gl\.": "vergleiche", r"[Bb]spw\.": "beispielsweise", r"[Ii]nsb\.": "insbesondere",
    r"sog\.": "sogenannte", r"[Mm]ind\.": "mindestens", r"[Mm]ax\.": "maximal",
    r"min\.": "mindestens", r"Nr\.": "Nummer", r"Tel\.": "Telefon", r"Dr\.": "Doktor",
    r"Prof\.": "Professor", r"Hr\.": "Herr", r"Fr\.(?= [A-ZÄÖÜ])": "Frau", r"Str\.": "Straße",
    r"Abb\.": "Abbildung", r"Kap\.": "Kapitel", r"Jh\.": "Jahrhundert", r"S\.(?= ?\d)": "Seite",
}
_KUERZEL_EN = {
    r"[Ee]\.g\.": "for example", r"[Ii]\.e\.": "that is", r"etc\.": "et cetera",
    r"[Aa]pprox\.": "approximately", r"vs\.": "versus", r"Mr\.": "Mister", r"Mrs\.": "Missus",
    r"Dr\.": "Doctor", r"[Ii]ncl\.": "including", r"max\.": "maximum", r"min\.": "minimum",
    r"No\.(?= ?\d)": "number",
}
_SATZENDE = ("und so weiter", "et cetera", "oder Ähnliches", "und Ähnliches")

_GROSS_DE = r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?"
_GROSS_EN = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
#: Nach diesen Woertern heisst es "am dritten", nach "der" "der dritte", sonst "dritter".
_NACH_TEN = r"(?:am|vom|zum|beim|bis|ab|seit|den|dem|des|im|einem|einer|jeden|jedem|zur|" \
            r"(?:in|von|mit|nach|bei|aus|zu|an|auf) der)"
#: "3.11." ist ein Datum, wenn so ein Wort davor steht. Sonst koennte es "Python 3.11." heissen.
_VOR_DATUM = re.compile(
    r"(?i)\b(?:am|vom|zum|beim|bis|ab|seit|den|dem|der|und|oder|(?:mo|diens|donners|frei|sams)tag|"
    r"montag|mittwoch|sonntag|sonnabend|mo|di|mi|do|fr|sa|so)[,.]? $")


def sprechbar(text: str, sprache: str) -> str:
    """*text* so, wie man ihn sagt. Nur Deutsch ("de") und Englisch ("en")."""
    if sprache not in ("de", "en"):
        return text
    t = re.sub(r"[\u00a0\u2009\u202f]", " ", text)
    t = re.sub(r"[„“”\"»«`]", "", t).replace("−", "-")
    t = t.translate({0x2080 + z: str(z) for z in range(10)})  # H₂O
    t = re.sub(r"(?<=PLZ )\d{5}\b", lambda m: _ziffern(m[0], sprache), t)
    for zeichen, bruch in (("½", "1/2"), ("⅓", "1/3"), ("⅔", "2/3"), ("¼", "1/4"), ("¾", "3/4")):
        t = re.sub(rf"(?<=\d){zeichen}", f" {bruch}", t).replace(zeichen, bruch)
    # "0151 23456", "+49 30 123456": Eine Telefonnummer sagt man Ziffer fuer Ziffer.
    t = re.sub(r"(?<![\w.,/-])(?:\+\d{1,3}|0\d{1,5})(?:[ /-]\d{2,})+(?![\w,.]\d)",
               lambda m: _ziffern(m[0], sprache), t)
    t = _deutsch(t) if sprache == "de" else _englisch(t)
    return re.sub(r" ([.,;:!?])", r"\1", " ".join(t.split()))


# -- Zahlwoerter ----------------------------------------------------------------------------------

def _hunderter_de(n: int) -> str:
    wort = _DE[n // 100] + "hundert" if n >= 100 else ""
    n %= 100
    if n < 20:
        return wort + (_DE[n] if n else "")
    return wort + (_DE[n % 10] + "und" if n % 10 else "") + _DE_ZEHNER[n // 10]


def _hunderter_en(n: int) -> str:
    teile = [_EN[n // 100] + " hundred"] if n >= 100 else []
    n %= 100
    if n >= 20:
        teile.append(_EN_ZEHNER[n // 10] + ("-" + _EN[n % 10] if n % 10 else ""))
    elif n:
        teile.append(_EN[n])
    return " ".join(teile)


def zahlwort(n: int, sprache: str = "de") -> str:
    """Eine ganze Zahl in Worten: 21 -> "einundzwanzig", 1 -> "eins"."""
    if n < 0:
        return "minus " + zahlwort(-n, sprache)
    if n == 0:
        return "null" if sprache == "de" else "zero"
    teile = []
    for wert, eine, viele, name in ((10**9, "eine Milliarde", "Milliarden", "billion"),
                                    (10**6, "eine Million", "Millionen", "million")):
        anzahl, n = divmod(n, wert)
        if anzahl and sprache == "de":
            teile.append(eine if anzahl == 1 else f"{zahlwort(anzahl)} {viele}")
        elif anzahl:
            teile.append(f"{zahlwort(anzahl, sprache)} {name}")
    tausend, rest = divmod(n, 1000)
    if sprache == "de":
        wort = (_hunderter_de(tausend) + "tausend" if tausend else "") + _hunderter_de(rest)
        teile.append(wort + ("s" if rest % 100 == 1 else ""))
    else:
        teile += [_hunderter_en(tausend) + " thousand"] if tausend else []
        teile.append(_hunderter_en(rest))
    return " ".join(t for t in teile if t)


def jahreszahl(n: int, sprache: str = "de") -> str:
    """1984 -> "neunzehnhundertvierundachtzig", auf Englisch "nineteen eighty-four"."""
    if sprache == "de":
        if 1100 <= n <= 1999:
            return _DE[n // 100] + "hundert" + _hunderter_de(n % 100) + (
                "s" if n % 100 == 1 else "")
        return zahlwort(n)
    vorn, hinten = divmod(n, 100)
    if not 1100 <= n <= 2099 or 2000 <= n <= 2009:
        return zahlwort(n, "en")
    return zahlwort(vorn, "en") + " " + (
        "hundred" if not hinten else "oh " + _EN[hinten] if hinten < 10 else
        zahlwort(hinten, "en"))


def _ordnung(n: int, sprache: str) -> str:
    """Der Stamm einer Ordnungszahl: 3 -> "dritt" (dazu "e", "en", "er"), auf Englisch "third"."""
    if sprache == "de":
        besonders = {1: "erst", 3: "dritt", 7: "siebt", 8: "acht"}
        return besonders.get(n) or zahlwort(n) + ("t" if 0 < n % 100 < 20 else "st")
    wort = zahlwort(n, "en")
    vorn, trenner, letztes = wort.rpartition("-" if "-" in wort else " ")
    besonders_en = {"one": "first", "two": "second", "three": "third", "five": "fifth",
                    "eight": "eighth", "nine": "ninth", "twelve": "twelfth"}
    letztes = besonders_en.get(letztes) or (
        letztes[:-1] + "ieth" if letztes.endswith("y") else letztes + "th")
    return vorn + trenner + letztes


def _worte(roh: str, sprache: str) -> str:
    """Eine Zahl, wie sie im Text steht: "1.250,5" oder auf Englisch "1,250.5"."""
    tausend, komma = (".", ",") if sprache == "de" else (",", ".")
    ganz, _, hinten = roh.replace(tausend, "").partition(komma)
    if len(ganz) > 12 or (len(ganz) > 1 and ganz.startswith("0")):  # Telefonnummer und Co.
        wort = " ".join(zahlwort(int(z), sprache) for z in ganz)
    else:
        wort = zahlwort(int(ganz), sprache)
    if not hinten:
        return wort
    punkt = " Komma " if sprache == "de" else " point "
    return wort + punkt + " ".join(zahlwort(int(z), sprache) for z in hinten)


def _ziffern(roh: str, sprache: str) -> str:
    gruppen = [" ".join(zahlwort(int(z), sprache) for z in g) for g in re.findall(r"\d+", roh)]
    return ("plus " if roh.startswith("+") else "") + ", ".join(gruppen)


def _ein(folgt: str) -> str:
    """"1 Tasse" ist "eine Tasse", "1 Apfel" ist "ein Apfel"."""
    weiblich = re.search(r"(?:e|ung|heit|keit|ion|tät|schaft|ur)$", folgt)
    return "eine" if weiblich and folgt not in ("Name", "Ende", "Auge", "Käse", "Buchstabe") \
        else "ein"


# -- Deutsch --------------------------------------------------------------------------------------

def _kuerzel(t: str, liste: dict[str, str]) -> str:
    for muster, wort in liste.items():
        def ersatz(m: re.Match[str], wort: str = wort) -> str:
            danach = m.string[m.end():]
            ende = not danach.strip() or (wort in _SATZENDE and bool(
                re.match(r" [A-ZÄÖÜ]", danach)))
            return wort + ("." if ende else "")
        t = re.sub(r"(?<![\w.])" + muster, ersatz, t)
    return t


def _uhr_de(h: str, m: str) -> str:
    stunde = "ein" if int(h) == 1 else zahlwort(int(h))
    return f"{stunde} Uhr" + (f" {zahlwort(int(m))}" if int(m) else "")


def _endung(davor: str) -> str:
    """Welche Endung nach dem Wort davor passt: "am dritten", "der dritte", "Montag, dritter"."""
    if re.search(rf"(?i)\b{_NACH_TEN} (?:\d{{1,2}}\.,? (?:und|oder|bis) )?$", davor):
        return "en"
    return "e" if re.search(r"(?i)\b(?:der|die|das) $", davor) else "er"


def _datum_de(m: re.Match[str]) -> str:
    tag, monat, jahr = int(m["tag"]), m["monat"], m["jahr"]
    if (monat.isdigit() and not 1 <= int(monat) <= 12) or not 1 <= tag <= 31:
        return m[0]
    if monat.isdigit() and not jahr and not _VOR_DATUM.search(m.string[:m.start()]):
        return m[0]
    name = _MONATE[int(monat) - 1] if monat.isdigit() else monat
    wann = f"{_ordnung(tag, 'de')}{_endung(m.string[:m.start()])} {name}"
    if not jahr:
        return wann
    voll = int(jahr) + (2000 if len(jahr) == 2 else 0)
    return f"{wann} {jahreszahl(voll)}"


def _geld(m: re.Match[str], sprache: str) -> str:
    zeichen = m["vor"] or m["nach"]
    ganz, klein = _GELD[zeichen][:2] if sprache == "de" else _GELD[zeichen][2:]
    tausend, komma = (".", ",") if sprache == "de" else (",", ".")
    vorn, _, hinten = m["zahl"].replace(tausend, "").partition(komma)
    n, cent = int(vorn), int((hinten + "0")[:2]) if hinten else 0
    if len(hinten) > 2:  # "0,295 €" je Kilowattstunde
        return f"{_worte(m['zahl'], sprache)} {ganz if sprache == 'de' else ganz + 's'}"
    if sprache == "de":
        euro = f"{'ein' if n == 1 else zahlwort(n)} {ganz}"
        if n or not cent:
            return euro + (f" {zahlwort(cent)}" if cent else "")
        return f"{'ein' if cent == 1 else zahlwort(cent)} {klein}"
    dollar = f"{zahlwort(n, 'en')} {ganz}" + ("" if n == 1 else "s")
    if n or not cent:
        return dollar + (f" {zahlwort(cent, 'en')}" if cent else "")
    mehrere = "pence" if klein == "penny" else klein + "s"
    return f"{zahlwort(cent, 'en')} {klein if cent == 1 else mehrere}"


def _mit_einheit(einheiten: dict[str, tuple[str, str]], sprache: str) -> Callable[..., str]:
    def tun(m: re.Match[str]) -> str:
        eine, viele = einheiten[m["einheit"]]
        # "Es dauert 90 Min.": Der Punkt beendet auch den Satz.
        ende = "." if m["einheit"].endswith(".") and not m.string[m.end():].strip() else ""
        return (eine if m["zahl"] == "1" else f"{_worte(m['zahl'], sprache)} {viele}") + ende
    return tun


def _halbe(t: str) -> str:
    """"1/2 TL" ist ein halber Teeloeffel, "2 1/2 Stunden" sind zweieinhalb."""
    t = re.sub(r"(?<![\w.,/])(\d+) 1/2(?![\d/])", lambda m: zahlwort(int(m[1])).removesuffix(
        "s" if int(m[1]) % 100 == 1 else "") + "einhalb", t)

    def halb(m: re.Match[str]) -> str:
        eine, _, name = _EINHEITEN_DE[m[1]][0].partition(" ")
        saechlich = re.search(r"(?:gramm|Prozent|Grad|byte|watt|Stück)$", name)
        return f"{eine} halbe{'' if eine == 'eine' else 's' if saechlich else 'r'} {name}"
    einheit = rf"({_muster(_EINHEITEN_DE)})(?![\w²³])"
    t = re.sub(rf"(?<![\w.,/])1/2 {einheit}", halb, t)
    return re.sub(rf"(?<![\w.,/])([12]/3|[13]/4) {einheit}",
                  lambda m: f"{m[1]} {_EINHEITEN_DE[m[2]][0].partition(' ')[2]}", t)


def _muster(einheiten: dict[str, tuple[str, str]]) -> str:
    return "|".join(re.escape(e) for e in sorted(einheiten, key=len, reverse=True))


_GELD_MUSTER = r"(?<![\w.,])(?:(?P<vor>[€$£]|EUR|USD|CHF) ?)?(?P<zahl>{zahl})(?: ?(?P<nach>[€$£]|" \
               r"(?:EUR|USD|CHF)\b))?(?![\d])"
_GELD_DE = re.compile(_GELD_MUSTER.format(zahl=_GROSS_DE))
_GELD_EN = re.compile(_GELD_MUSTER.format(zahl=_GROSS_EN))
_EINHEIT_DE = re.compile(rf"(?<![\w.,])(?P<zahl>{_GROSS_DE}) ?(?P<einheit>{_muster(_EINHEITEN_DE)})"
                         r"(?![\w²³])")
_EINHEIT_EN = re.compile(rf"(?<![\w.,])(?P<zahl>{_GROSS_EN}) ?(?P<einheit>{_muster(_EINHEITEN_EN)})"
                         r"(?![\w²³])")
_MONAT_DE = "|".join(_MONATE)
_MONAT_EN = "|".join(_MONTHS)


def _rechnen(t: str, sprache: str) -> str:
    """"5 * 3 = 15", "8-12", "-5", "1/2"."""
    de = sprache == "de"
    t = re.sub(r"(?<=\d) ?[*×·] ?(?=\d)|(?<=\d) x (?=\d)", " mal " if de else " times ", t)
    t = re.sub(r" ?= ?(?=[-\d])", " ist gleich " if de else " equals ", t)
    t = re.sub(r"(?<=\d) ?\+ ?(?=\d)", " plus ", t)
    minus = " minus " if "gleich" in t or "equals" in t else " bis " if de else " to "
    t = re.sub(r"(?<=\d) - (?=\d)", minus, t)
    t = re.sub(r"(?<![\d-])(\d[\d.,:]*)[-–](?=\d[\d.,:]*(?![\d-]))", r"\1" + (
        " bis " if de else " to "), t)
    t = re.sub(r"(?<=\d) – (?=\d)", " bis " if de else " to ", t)
    t = re.sub(r"(?<![\w-])-(?=\d)", "minus ", t)
    t = re.sub(r"(?<![\w+])\+(?=\d)", "plus ", t)
    for bruch, wort, word in (("1/2", "ein halb", "one half"), ("1/3", "ein Drittel", "one third"),
                              ("2/3", "zwei Drittel", "two thirds"),
                              ("1/4", "ein Viertel", "one quarter"),
                              ("3/4", "drei Viertel", "three quarters")):
        t = re.sub(rf"(?<![\d/]){bruch}(?![\d/])", wort if de else word, t)
    return re.sub(r"[~≈] ?(?=\d)", "etwa " if de else "about ", t)


def _deutsch(t: str) -> str:
    # "500 Mio. €": Der Punkt gehoert zur Einheit, "ca. 5" ist eine Abkuerzung.
    t = re.sub(r"(?<=\d) ?(Mio|Mrd|Tsd|Std|Sek|Min|Pkg|Stk)\.?(?=[\s,.!?]|$)", r" \1.", t)
    t = re.sub(r"(?<=\d) ?min\.(?=\s|$)", " Min.", t)
    t = re.sub(r"(?<=\w)str\.(?=\s|$)", "straße", _kuerzel(t, _KUERZEL_DE))
    t = re.sub(r"\b(?P<jahr>\d{4})-(?P<monat>\d{2})-(?P<tag>\d{2})\b", _datum_de, t)
    t = re.sub(rf"(?<![\d.])(?P<tag>\d{{1,2}})\. ?(?P<monat>{_MONAT_DE})\b"
               r"(?: (?P<jahr>\d{4})\b)?", _datum_de, t)
    t = re.sub(r"(?<![\d.])(?P<tag>\d{1,2})\.(?P<monat>\d{1,2})\.(?P<jahr>\d{4}|\d{2})?(?![\d.])",
               _datum_de, t)
    t = _rechnen(_halbe(t), "de")
    t = re.sub(r"(?<![\d:.,])([01]?\d|2[0-4])[:.]([0-5]\d)(?=(?: bis [\d:.]+)? ?Uhr\b)",
               lambda m: _uhr_de(m[1], m[2]) + " ", t)
    t = re.sub(r"(?<![\d:.,])([01]?\d|2[0-4]):([0-5]\d)(?![\d:])",
               lambda m: _uhr_de(m[1], m[2]), t)
    # "vierzehn Uhr fuenf Uhr": Das zweite "Uhr" stand schon im Text.
    t = re.sub(r"\bUhr((?: [a-zäöüß]+)?) +(?=Uhr\b)Uhr\b", r"Uhr\1", t)
    t = re.sub(r"(?<![\d:])(\d{1,3}):(\d{1,3})(?![\d:])", r"\1 zu \2", t)
    t = _GELD_DE.sub(lambda m: _geld(m, "de") if m["vor"] or m["nach"] else m[0], t)
    t = re.sub(r"(?<=\d Mio\.|\d Mrd\.|\d Tsd\.) ?€", " Euro", t)
    t = re.sub(r"(?<![\w.,])(\d+) ?[x×](?!\w)", lambda m: zahlwort(int(m[1])).removesuffix(
        "s" if int(m[1]) % 100 == 1 else "") + "mal", t)
    t = re.sub(r"(?<![\w.,])(\d+) ?%ig", lambda m: zahlwort(int(m[1])) + "prozentig", t)
    t = re.sub(r"(?<![\w.,])(\d+)er\b", lambda m: jahreszahl(int(m[1])) + "er", t)
    t = _EINHEIT_DE.sub(_mit_einheit(_EINHEITEN_DE, "de"), t)
    t = re.sub(rf"(?<=[a-zäöüß])/({_muster(_EINHEITEN_DE)})(?![\w²³])",
               lambda m: " pro " + _EINHEITEN_DE[m[1]][0].partition(" ")[2], t)
    t = re.sub(r"(?<=[a-zäöüß])/(?=(?:Tag|Woche|Monat|Jahr|Nacht|Stunde|Minute|Person|Stück|Kopf|"
               r"Kilo|Liter|Seite)\b)", " pro ", t)
    # "der 2. Weltkrieg", aber "ein Platz in der 1. Klasse" und "die Haelfte der 1. Klasse".
    t = re.sub(rf"(?i)(\b(?:{_NACH_TEN}|der|die|das) )(\d{{1,3}})\. (?=([A-ZÄÖÜ]\w*))",
               lambda m: f"{m[1]}{_ordnung(int(m[2]), 'de')}" + (
                   "en" if m[1].lower() == "der " and _ein(m[3]) == "eine" else _endung(m[1]))
               + " ", t)
    t = re.sub(r"(?<![\w.,])1 (?=([A-ZÄÖÜ]\w+))", lambda m: _ein(m[1]) + " ", t)
    # Vier Ziffern ohne Hauptwort dahinter sind ein Jahr: "1984 erschien", aber "1984 Menschen".
    t = re.sub(r"(?<![\w.,])(1[1-9]\d{2})(?![\w]|[.,]\d| [A-ZÄÖÜ])",
               lambda m: jahreszahl(int(m[1])), t)
    return _rest(t, "de", _GROSS_DE, " Punkt ", {
        "&": "und", "§": "Paragraf", "@": "ät", "%": "Prozent", "€": "Euro", "$": "Dollar"})


# -- Englisch -------------------------------------------------------------------------------------

def _uhr_en(m: re.Match[str]) -> str:
    h, minute = int(m[1]), int(m[2])
    halb = f" {m[3][0].lower()} m" if m[3] else ""
    if not minute:
        return zahlwort(h, "en") + (halb or " o'clock")
    return f"{zahlwort(h, 'en')} {'oh ' if minute < 10 else ''}{zahlwort(minute, 'en')}{halb}"


def _datum_en(m: re.Match[str]) -> str:
    tag, monat = int(m["tag"]), m["monat"]
    if (monat.isdigit() and not 1 <= int(monat) <= 12) or not 1 <= tag <= 31:
        return m[0]
    name = _MONTHS[int(monat) - 1] if monat.isdigit() else monat
    return f"{name} {_ordnung(tag, 'en')}" + (
        f", {jahreszahl(int(m['jahr']), 'en')}" if m["jahr"] else "")


def _englisch(t: str) -> str:
    t = _kuerzel(t, _KUERZEL_EN)
    t = re.sub(r"\b(?P<jahr>\d{4})-(?P<monat>\d{2})-(?P<tag>\d{2})\b", _datum_en, t)
    t = re.sub(rf"\b(?P<monat>{_MONAT_EN}) (?P<tag>\d{{1,2}})(?:st|nd|rd|th)?\b"
               r"(?:,? (?P<jahr>\d{4})\b)?", _datum_en, t)
    t = re.sub(rf"\b(?P<tag>\d{{1,2}})(?:st|nd|rd|th)? (?P<monat>{_MONAT_EN})\b"
               r"(?: (?P<jahr>\d{4})\b)?", _datum_en, t)
    t = _rechnen(t, "en")
    t = re.sub(r"(?<![\d:.,])([01]?\d|2[0-4]):([0-5]\d)(?![\d:])(?: ?([aApP])\.?[mM]\b\.?)?",
               _uhr_en, t)
    t = re.sub(r"(?<![\w.,])(\d{1,2}) ?([aApP])\.?[mM]\b\.?",
               lambda m: f"{zahlwort(int(m[1]), 'en')} {m[2].lower()} m", t)
    t = _GELD_EN.sub(lambda m: _geld(m, "en") if m["vor"] or m["nach"] else m[0], t)
    t = _EINHEIT_EN.sub(_mit_einheit(_EINHEITEN_EN, "en"), t)
    t = re.sub(r"(?<![\w.,])(\d{1,3})(?:st|nd|rd|th)\b", lambda m: _ordnung(int(m[1]), "en"), t)
    t = re.sub(r"(?i)\b(in|by|of|to|since|until|from|year) ((?:1[1-9]|20)\d{2})(?![\w]|[.,]\d)",
               lambda m: f"{m[1]} {jahreszahl(int(m[2]), 'en')}", t)
    t = re.sub(rf"(?<=[a-z])/({_muster(_EINHEITEN_EN)}|day|week|month|year|night|person)(?!\w)",
               lambda m: " per " + (_EINHEITEN_EN[m[1]][0].partition(" ")[2]
                                    if m[1] in _EINHEITEN_EN else m[1]), t)
    return _rest(t, "en", _GROSS_EN, " point ", {
        "&": "and", "§": "section", "@": "at", "%": "percent", "€": "euros", "$": "dollars"})


def _rest(t: str, sprache: str, zahl: str, punkt: str, zeichen: dict[str, str]) -> str:
    """Was jetzt noch Ziffern hat: Fassungen ("21.1.3"), "GPT-4", "5G", einzelne Zahlen."""
    def einzeln(m: re.Match[str]) -> str:
        return punkt.join(zahlwort(int(z), sprache) if len(z) < 13 else z
                          for z in m[0].split("."))
    t = re.sub(r"(?<=[^\W\d_])[-_](?=\d)", " ", t)
    # "2.000.000" ist eine Zahl, "21.1.3" eine Fassung.
    t = re.sub(r"(?<![\w.,])(?!\d{1,3}(?:\.\d{3})+(?![\d.]*\d))\d+(?:\.\d+){2,}(?![\w])",
               einzeln, t)
    if sprache == "de":
        t = re.sub(r"(?<![\w.,])\d+\.\d{1,2}(?![\w])", einzeln, t)
    t = re.sub(rf"(?<![\w.,])(?:{zahl})(?![\w])", lambda m: _worte(m[0], sprache), t)
    t = re.sub(r"\d+", lambda m: f" {_worte(m[0], sprache)} ", t)
    for z, wort in zeichen.items():
        t = t.replace(z, f" {wort} ")
    t = re.sub(r"(?<=[^\W\d_])/(?=[^\W\d_])", " ", t)
    return re.sub(r" [–—-] ", ", ", t)

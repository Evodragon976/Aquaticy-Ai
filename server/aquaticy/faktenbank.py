"""Fester Wissensbestand und Rechenhilfen ohne Sprachmodell (1.2.1).

Fragen, die ein Lexikon schlecht beantwortet, ein Mensch aber sofort weiss:
"Hauptstadt von Kanada?", "Wie viele Kalorien hat ein Apfel?", "Roemische Zahl fuer 2024",
"Umfang eines Kreises mit Radius 5", "Wie weit ist es von Berlin nach Muenchen?", "Wie koche ich
Reis?" -- und ehrliche Absagen fuer Dinge, die Aquaticy nicht tut ("Setz einen Timer").

Alles ist fest hinterlegt oder wird gerechnet; nichts wird erfunden. Die Werte sind Richtwerte,
und die Antworten sagen das. ``antwort(frage, kern, englisch, holen)`` gibt Text oder "" zurueck.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

Holen = Callable[[str], Any]


def _falten(text: str) -> str:
    from aquaticy.standard import falten

    return str(falten(text))


def _z(wert: float, stellen: int = 2) -> str:
    """Zahl deutsch: Tausenderpunkt, Dezimalkomma, ohne unnoetige Nullen."""
    text = f"{wert:,.{stellen}f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    if "," in text:
        text = text.rstrip("0").rstrip(",")
    return text


def _en(wert: float, stellen: int = 2) -> str:
    text = f"{wert:,.{stellen}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


# -- Laender -------------------------------------------------------------------------------
# (Namen, Hauptstadt, Waehrung, Sprachen, Kontinent) -- Stand 2026, nur gesicherte Angaben.
_LAENDER: tuple[tuple[tuple[str, ...], str, str, str, str], ...] = (
    (("Deutschland",), "Berlin", "Euro", "Deutsch", "Europa"),
    (("Österreich",), "Wien", "Euro", "Deutsch", "Europa"),
    (("Schweiz",), "Bern", "Schweizer Franken", "Deutsch, Französisch, Italienisch und "
     "Rätoromanisch", "Europa"),
    (("Frankreich",), "Paris", "Euro", "Französisch", "Europa"),
    (("Italien",), "Rom", "Euro", "Italienisch", "Europa"),
    (("Spanien",), "Madrid", "Euro", "Spanisch", "Europa"),
    (("Portugal",), "Lissabon", "Euro", "Portugiesisch", "Europa"),
    (("Niederlande", "Niederlanden", "Holland"), "Amsterdam", "Euro", "Niederländisch", "Europa"),
    (("Belgien",), "Brüssel", "Euro", "Niederländisch, Französisch und Deutsch", "Europa"),
    (("Luxemburg",), "Luxemburg", "Euro", "Luxemburgisch, Französisch und Deutsch", "Europa"),
    (("Dänemark",), "Kopenhagen", "Dänische Krone", "Dänisch", "Europa"),
    (("Schweden",), "Stockholm", "Schwedische Krone", "Schwedisch", "Europa"),
    (("Norwegen",), "Oslo", "Norwegische Krone", "Norwegisch", "Europa"),
    (("Finnland",), "Helsinki", "Euro", "Finnisch und Schwedisch", "Europa"),
    (("Island",), "Reykjavík", "Isländische Krone", "Isländisch", "Europa"),
    (("Irland",), "Dublin", "Euro", "Englisch und Irisch", "Europa"),
    (("Großbritannien", "Vereinigtes Königreich", "England", "UK"), "London", "Pfund Sterling",
     "Englisch", "Europa"),
    (("Polen",), "Warschau", "Złoty", "Polnisch", "Europa"),
    (("Tschechien",), "Prag", "Tschechische Krone", "Tschechisch", "Europa"),
    (("Slowakei",), "Bratislava", "Euro", "Slowakisch", "Europa"),
    (("Ungarn",), "Budapest", "Forint", "Ungarisch", "Europa"),
    (("Rumänien",), "Bukarest", "Leu", "Rumänisch", "Europa"),
    (("Griechenland",), "Athen", "Euro", "Griechisch", "Europa"),
    (("Türkei",), "Ankara", "Türkische Lira", "Türkisch", "Asien und Europa"),
    (("Ukraine",), "Kiew", "Hrywnja", "Ukrainisch", "Europa"),
    (("Russland",), "Moskau", "Rubel", "Russisch", "Europa und Asien"),
    (("Kroatien",), "Zagreb", "Euro", "Kroatisch", "Europa"),
    (("Slowenien",), "Ljubljana", "Euro", "Slowenisch", "Europa"),
    (("Serbien",), "Belgrad", "Serbischer Dinar", "Serbisch", "Europa"),
    (("USA", "Vereinigte Staaten", "Vereinigten Staaten", "Amerika"), "Washington, D. C.",
     "US-Dollar", "Englisch", "Nordamerika"),
    (("Kanada",), "Ottawa", "Kanadischer Dollar", "Englisch und Französisch",
     "Nordamerika"),
    (("Mexiko",), "Mexiko-Stadt", "Mexikanischer Peso", "Spanisch", "Nordamerika"),
    (("Brasilien",), "Brasília", "Real", "Portugiesisch", "Südamerika"),
    (("Argentinien",), "Buenos Aires", "Argentinischer Peso", "Spanisch", "Südamerika"),
    (("Chile",), "Santiago de Chile", "Chilenischer Peso", "Spanisch", "Südamerika"),
    (("Kolumbien",), "Bogotá", "Kolumbianischer Peso", "Spanisch", "Südamerika"),
    (("Peru",), "Lima", "Sol", "Spanisch, Quechua und Aymara", "Südamerika"),
    (("Australien",), "Canberra", "Australischer Dollar", "Englisch", "Australien/Ozeanien"),
    (("Neuseeland",), "Wellington", "Neuseeland-Dollar", "Englisch und Māori",
     "Australien/Ozeanien"),
    (("Japan",), "Tokio", "Yen", "Japanisch", "Asien"),
    (("China",), "Peking", "Renminbi (Yuan)", "Chinesisch (Mandarin)", "Asien"),
    (("Indien",), "Neu-Delhi", "Indische Rupie", "Hindi und Englisch", "Asien"),
    (("Südkorea",), "Seoul", "Südkoreanischer Won", "Koreanisch", "Asien"),
    (("Thailand",), "Bangkok", "Baht", "Thailändisch", "Asien"),
    (("Vietnam",), "Hanoi", "Dong", "Vietnamesisch", "Asien"),
    (("Indonesien",), "Jakarta", "Rupiah", "Indonesisch", "Asien"),
    (("Saudi-Arabien",), "Riad", "Saudi-Riyal", "Arabisch", "Asien"),
    (("Ägypten",), "Kairo", "Ägyptisches Pfund", "Arabisch", "Afrika"),
    (("Marokko",), "Rabat", "Dirham", "Arabisch und Tamazight (Berberisch)", "Afrika"),
    (("Nigeria",), "Abuja", "Naira", "Englisch", "Afrika"),
    (("Kenia",), "Nairobi", "Kenia-Schilling", "Swahili und Englisch", "Afrika"),
)


def _laender() -> list[tuple[list[str], tuple[str, ...], str, str, str, str]]:
    return [([_falten(n) for n in namen], namen, hs, wae, spr, kont)
            for namen, hs, wae, spr, kont in _LAENDER]


_LAND_CACHE: list[tuple[list[str], tuple[str, ...], str, str, str, str]] = []


def _land(kern: str) -> tuple[tuple[str, ...], str, str, str, str] | None:
    if not _LAND_CACHE:
        _LAND_CACHE.extend(_laender())
    for gefaltet, namen, hs, wae, spr, kont in _LAND_CACHE:
        if any(re.search(r"(?:^|\s)" + re.escape(g) + r"(?:\s|$)", kern) for g in gefaltet):
            return namen, hs, wae, spr, kont
    return None


_RE_HAUPTSTADT = re.compile(r"\bhauptstadt\b|\bcapital\b")
# 20.2.4: "Geld in" nur als ganze Frage -- "Wo lege ich Geld in Deutschland an?" ist keine.
_RE_WAEHRUNG = re.compile(r"\bwaehrung\b|\bwelches\s+geld\b|\bwas\s+fuer\s+geld\b|"
                          r"^geld\s+(?:in|von)\s+(?:der\s+|den\s+)?\S+$|\bcurrency\b|"
                          r"\bmit\s+was\s+(?:bezahlt|zahlt)\s+man\b|\bwomit\s+bezahlt\s+man\b")
_RE_SPRACHE = re.compile(r"\bwelche\s+sprachen?\b|\bsprache\s+(?:spricht|wird|hat)\b|"
                         r"\bamtssprache\b|\bwhich\s+language\b|\bwhat\s+language\b")
_RE_KONTINENT = re.compile(r"\b(?:auf|in)\s+welchem\s+kontinent\b|\bwelcher\s+kontinent\b|"
                           r"\bwhich\s+continent\b")


#: Laender mit Artikel: Name -> (Dativ mit Artikel, Nominativ mit Artikel).
_ARTIKEL = {
    "Schweiz": ("der Schweiz", "Die Schweiz"), "Türkei": ("der Türkei", "Die Türkei"),
    "Ukraine": ("der Ukraine", "Die Ukraine"), "Slowakei": ("der Slowakei", "Die Slowakei"),
    "Niederlande": ("den Niederlanden", "Die Niederlande"),
    "USA": ("den USA", "Die USA"),
    "Vereinigte Staaten": ("den Vereinigten Staaten", "Die Vereinigten Staaten"),
    "Vereinigtes Königreich": ("dem Vereinigten Königreich", "Das Vereinigte Königreich"),
}


_WAEHRUNG_DIE = ("Krone", "Lira", "Hrywnja", "Rupie", "Rupiah")
_MEHRZAHL_LAND = frozenset({"Niederlande", "USA"})


#: 20.2.5: Nur wer genau danach fragt, bekommt die feste Angabe. "Wie viele Einwohner hat die
#: Hauptstadt von Japan?", "Welche Währung hatte Italien vor dem Euro?" und "Wer hat die
#: Hauptstadt von Brasilien geplant?" bekamen vorher auch nur "Tokio", "Euro" und "Brasília".
_FRAGE_WORTE_TEXT = (
    "was wie welche welcher welches welchem welchen ist sind heisst heissen lautet lauten nenne "
     "nenn nennst sag sage mir kennst weisst du mal bitte die der das den dem des in im von vom "
     "fuer auf zu eigentlich denn und so ein eine einem einer land landes staat staates name "
     "heute aktuell aktuelle derzeit genau offiziell offizielle offiziellen man es gibt hat "
     "haben wird werden dort da jetzt eigentliche kannst sagen nennen gehoert")
_FRAGE_WORTE = frozenset(_FRAGE_WORTE_TEXT.split())
_FRAGE_ZU_TEXT = {
    "hauptstadt": "hauptstadt hauptstaedte stadt capital",
    "waehrung": "waehrung waehrungen geld bezahlt zahlt bezahlen zahlen mit womit nutzt benutzt "
                "gilt landeswaehrung currency zahlungsmittel wo",
    "sprache": "sprache sprachen spricht sprechen gesprochen amtssprache amtssprachen "
               "landessprache landessprachen leute menschen wo",
    "kontinent": "kontinent liegt liegen welchem erdteil wo befindet sich",
}
_FRAGE_ZU = {art: frozenset(text.split()) for art, text in _FRAGE_ZU_TEXT.items()}


def _nur_danach(kern: str, art: str, namen: tuple[str, ...]) -> bool:
    erlaubt = _FRAGE_WORTE | _FRAGE_ZU[art] | {w for n in namen for w in _falten(n).split()}
    if re.match(r"ist\s", kern) and art == "hauptstadt":
        # "Ist Zürich die Hauptstadt der Schweiz?" -- ein Name darf dabeistehen.
        fremd = [w for w in re.findall(r"[a-z\-]+", kern) if w not in erlaubt]
        return len(fremd) <= 3 and not set(fremd) & {"noch", "schon", "immer", "gross", "schoen"}
    return all(w in erlaubt for w in re.findall(r"[a-z\-]+", kern))


def _mit_waehrung(waehrung: str) -> str:
    """"Dänische Krone" -> "der **Dänischen Krone**", "Euro" -> "dem **Euro**" (20.2.4)."""
    artikel = "der" if waehrung.endswith(_WAEHRUNG_DIE) else "dem"
    beugung = re.sub(r"^([A-ZÄÖÜ][a-zäöüß]+isch)(?:er|es|e)\s", r"\1en ", waehrung)
    return f"{artikel} **{beugung}**"


def laenderwissen(frage: str, kern: str, englisch: bool) -> str:
    """Hauptstadt, Waehrung, Sprache oder Kontinent eines Landes -- oder ""."""
    if len(kern) > 90 or englisch:
        return ""
    land = _land(kern)
    if not land:
        return ""
    namen, hauptstadt, waehrung, sprachen, kontinent = land
    name = namen[0]
    dativ, nominativ = _ARTIKEL.get(name, (name, name))
    if _RE_HAUPTSTADT.search(kern) and _nur_danach(kern, "hauptstadt", namen):
        return f"Die Hauptstadt von {dativ} ist **{hauptstadt}**."
    if _RE_WAEHRUNG.search(kern) and _nur_danach(kern, "waehrung", namen):
        return f"In {dativ} bezahlt man mit {_mit_waehrung(waehrung)}."
    if _RE_SPRACHE.search(kern) and _nur_danach(kern, "sprache", namen):
        if " und " in sprachen or ", " in sprachen:
            return f"In {dativ} sind die Amtssprachen **{sprachen}**."
        return f"In {dativ} ist die Amtssprache **{sprachen}**."
    if _RE_KONTINENT.search(kern) and _nur_danach(kern, "kontinent", namen):
        verb = "liegen" if name in _MEHRZAHL_LAND else "liegt"
        return f"{nominativ} {verb} in **{kontinent}**."
    return ""


# -- Grundwissen: Planeten, Elemente, Konstanten, Bundeslaender ----------------------------------
_PLANETEN = ("Merkur", "Venus", "Erde", "Mars", "Jupiter", "Saturn", "Uranus", "Neptun")

#: Name -> (Symbol, Ordnungszahl). Nur gesicherte Elemente der ersten Perioden und bekannte Metalle.
_ELEMENTE: dict[str, tuple[str, int]] = {
    "wasserstoff": ("H", 1), "helium": ("He", 2), "lithium": ("Li", 3), "beryllium": ("Be", 4),
    "bor": ("B", 5), "kohlenstoff": ("C", 6), "stickstoff": ("N", 7), "sauerstoff": ("O", 8),
    "fluor": ("F", 9), "neon": ("Ne", 10), "natrium": ("Na", 11), "magnesium": ("Mg", 12),
    "aluminium": ("Al", 13), "silizium": ("Si", 14), "phosphor": ("P", 15), "schwefel": ("S", 16),
    "chlor": ("Cl", 17), "argon": ("Ar", 18), "kalium": ("K", 19), "calcium": ("Ca", 20),
    "eisen": ("Fe", 26), "kupfer": ("Cu", 29), "zink": ("Zn", 30), "silber": ("Ag", 47),
    "zinn": ("Sn", 50), "iod": ("I", 53), "gold": ("Au", 79), "quecksilber": ("Hg", 80),
    "blei": ("Pb", 82), "uran": ("U", 92)}

#: 20.2.5: Hier passt der feste Satz nicht: "Warum ist die Lichtgeschwindigkeit konstant?", "Wie
#: tief ist der größte Ozean?", "Schallgeschwindigkeit in Wasser", "Knochen bei der Geburt".
_KEINE_KONSTANTE = re.compile(
    r"^(?:warum|wieso|weshalb|wozu|wer|wem|wen|wessen|wo|woher|wodurch|womit|seit|why|who|where)\b|"
    r"\bseit\s+wann\b|\b(?:entdeck|erfund|erfand|gemessen|misst|messen|berechn|bewies|beweis)\w*|"
    r"\bwie\s+(?:tief|gross|schwer|lang|warm|kalt|weit|viele)\b.*\b(?:groesste|kleinste)|"
    r"\b(?:in|im|unter)\s+(?:wasser|glas|eis|eisen|stahl|metall|holz|beton|diamant|helium|blei|"
    r"aluminium|kupfer|beton|fluessigkeiten|festkoerpern|vakuum\s+chamber)\b|"
    r"\b(?:geburt|baby|babys|kind|kinder|neugeboren\w*|saeugling\w*|\d+\s+jahren?)\b|"
    r"\b(?:everest|gebirge|berg|bergen|hoehe|fahrenheit|kelvin)\b")
#: (Muster, Antwort) -- gesicherte Konstanten und Zahlen, bewusst gerundet.
_KONSTANTEN: tuple[tuple[str, str], ...] = (
    (r"\blichtgeschwindigkeit\b|\bspeed\s+of\s+light\b|"
     r"\bwie\s+schnell\s+(?:ist|fliegt)\s+(?:das\s+)?licht\b",
     "Die Lichtgeschwindigkeit im Vakuum beträgt **299.792.458 Meter pro Sekunde** "
     "(rund 300.000 km/s)."),
    (r"\bschallgeschwindigkeit\b|\bspeed\s+of\s+sound\b",
     "Der Schall breitet sich in Luft bei 20 °C mit etwa **343 Metern pro Sekunde** aus "
     "(rund 1.235 km/h)."),
    # 20.2.4: "wassers", aber nicht "wasserstoff" (der siedet bei -253 °C).
    (r"\bsiedepunkt\s+(?:von\s+|des\s+)?wassers?\b|\bwann\s+(?:kocht|siedet)\s+wasser\b|"
     # 20.2.5: "Bei wie viel Grad kocht Wasser?" fragte vorher nach dem Ort fuers Wetter.
     r"\bbei\s+(?:wie\s*viel\s+grad|welcher\s+temperatur)\s+(?:kocht|siedet)\s+wasser\b",
     "Wasser siedet bei normalem Luftdruck bei **100 °C**."),
    (r"\bgefrierpunkt\s+(?:von\s+|des\s+)?wassers?\b|\bwann\s+gefriert\s+wasser\b|"
     r"\bbei\s+(?:wie\s*viel\s+grad|welcher\s+temperatur)\s+gefriert\s+wasser\b",
     "Wasser gefriert bei normalem Luftdruck bei **0 °C**."),
    (r"\bwie\s+viele\s+knochen\s+(?:hat|besitzt)\s+(?:der|ein|jeder)\s+(?:erwachsene\w*\s+)?"
     r"mensch\w*\b", "Ein erwachsener Mensch hat **206 Knochen**."),
    (r"\bwie\s+viele\s+zaehne\s+(?:hat|besitzt)\s+(?:der|ein|jeder)\s+(?:erwachsene\w*\s+)?"
     r"mensch\w*\b",
     "Ein erwachsener Mensch hat **32 Zähne** (mit den Weisheitszähnen)."),
    (r"\bwie\s+viele\s+kontinente\b", "Man zählt meist **7 Kontinente**: Afrika, Antarktis, "
     "Asien, Australien/Ozeanien, Europa, Nordamerika und Südamerika."),
    (r"\bwie\s+viele\s+ozeane\b", "Man unterscheidet **5 Ozeane**: Pazifik, Atlantik, "
     "Indischer, Südlicher und Arktischer Ozean."),
    (r"\bgroesste[nr]?\s+ozean\b", "Der größte Ozean ist der **Pazifik**."),
    (r"\bgroesste[nr]?\s+kontinent\b", "Der größte Kontinent ist **Asien**."),
    # 20.2.4: nur, wenn nach der Zahl gefragt ist -- und Oesterreich hat neun.
    (r"\bwie\s+viele\s+bundeslaender\s+(?:hat|gibt\s+es\s+in)\s+oesterreich\b",
     "Österreich hat **9 Bundesländer**."),
    (r"\bwie\s+viele\s+bundeslaender(?:\s+(?:hat|gibt\s+es)(?:\s+(?:in\s+)?deutschland)?|"
     r"\s+hat\s+die\s+bundesrepublik)?$", "Deutschland hat **16 Bundesländer**."),
    (r"\bwie\s+alt\s+ist\s+(?:die\s+erde|unser\s+planet)\b",
     "Die Erde ist etwa **4,5 Milliarden Jahre** alt."),
    (r"\bwie\s+alt\s+ist\s+das\s+universum\b|\balter\s+des\s+universums\b",
     "Das Universum ist etwa **13,8 Milliarden Jahre** alt."),
    (r"\b(?:erdumfang|umfang\s+der\s+erde)\b",
     "Der Umfang der Erde beträgt am Äquator rund **40.075 Kilometer**."),
    (r"\b(?:abstand|entfernung)\s+(?:zwischen\s+)?(?:der\s+)?erde\s+(?:und\s+|zur\s+)"
     r"(?:der\s+)?sonne\b|"
     # 20.2.5: "Wie weit ist die Sonne entfernt?" fragte vorher nach dem Ort fuers Wetter.
     r"^wie\s+weit\s+(?:ist|weg\s+ist)\s+die\s+sonne(?:\s+von\s+der\s+erde)?\s+(?:weg|entfernt)$",
     "Die Erde ist im Mittel rund **149,6 Millionen Kilometer** von der Sonne entfernt."),
)

_BUNDESLAENDER: dict[str, tuple[str, str]] = {
    "baden-wuerttemberg": ("Baden-Württemberg", "Stuttgart"), "bayern": ("Bayern", "München"),
    "berlin": ("Berlin", "Berlin"), "brandenburg": ("Brandenburg", "Potsdam"),
    "bremen": ("Bremen", "Bremen"), "hamburg": ("Hamburg", "Hamburg"),
    "hessen": ("Hessen", "Wiesbaden"),
    "mecklenburg-vorpommern": ("Mecklenburg-Vorpommern", "Schwerin"),
    "niedersachsen": ("Niedersachsen", "Hannover"),
    "nordrhein-westfalen": ("Nordrhein-Westfalen", "Düsseldorf"),
    "rheinland-pfalz": ("Rheinland-Pfalz", "Mainz"), "saarland": ("Saarland", "Saarbrücken"),
    "sachsen-anhalt": ("Sachsen-Anhalt", "Magdeburg"), "sachsen": ("Sachsen", "Dresden"),
    "schleswig-holstein": ("Schleswig-Holstein", "Kiel"), "thueringen": ("Thüringen", "Erfurt")}


def grundwissen(frage: str, kern: str, englisch: bool) -> str:
    """Planeten, chemische Elemente, bekannte Zahlen und Landeshauptstädte -- fest hinterlegt."""
    if englisch or len(kern) > 90:
        return ""
    if re.search(r"\bwie\s+viele\s+planeten\s+(?:gibt\s+es(?:\s+im\s+sonnensystem)?|"
                 r"hat\s+(?:das|unser)\s+sonnensystem|hat\s+die\s+sonne)\b", kern):
        return ("Das Sonnensystem hat **8 Planeten**: " + ", ".join(_PLANETEN) + ".")
    if re.search(r"\b(?:reihenfolge|namen)\s+der\s+planeten\b|\bplaneten\s+(?:im|des)\s+"
                 r"sonnensystem", kern):
        return "Von der Sonne aus gezählt: " + ", ".join(_PLANETEN) + "."
    if _KEINE_KONSTANTE.search(kern):
        pass
    elif re.search(r"\bgroesste[nr]?\s+planet\b|\bplanet\s+ist\s+am\s+groessten\b", kern):
        return "Der größte Planet ist **Jupiter**."
    elif re.search(r"\bkleinste[nr]?\s+planet\b|\bplanet\s+ist\s+am\s+kleinsten\b", kern):
        return "Der kleinste Planet ist **Merkur**."
    treffer = re.search(r"\b(?:symbol|zeichen|kuerzel)\s+(?:fuer|von|hat)\s+([a-z]+)\b|"
                        r"\bordnungszahl\s+(?:von|fuer|vom)\s+([a-z]+)\b|"
                        r"\bwelche\s+ordnungszahl\s+hat\s+([a-z]+)\b", kern)
    if treffer:
        wort = next(g for g in treffer.groups() if g)
        eintrag = _ELEMENTE.get(wort)
        if eintrag:
            name = wort[:1].upper() + wort[1:]
            return (f"**{name}** hat das Symbol **{eintrag[0]}** und die Ordnungszahl "
                    f"**{eintrag[1]}**.")
    if not _KEINE_KONSTANTE.search(kern):
        for muster, text in _KONSTANTEN:
            if re.search(muster, kern):
                return text
    treffer = re.search(r"\bhauptstadt\s+(?:von|vom|des|der)\s+([a-z\- ]+)$", kern)
    if treffer:
        land = _BUNDESLAENDER.get(treffer.group(1).strip())
        if land:
            return f"Die Landeshauptstadt von {land[0]} ist **{land[1]}**."
    return ""


# -- Kalorien --------------------------------------------------------------------------------
# Richtwerte je 100 g (Naehrwerttabellen), bei Eiern je Stueck.
_KALORIEN: dict[str, tuple[int, str]] = {
    "apfel": (52, "100 g"), "banane": (89, "100 g"), "orange": (47, "100 g"),
    "birne": (57, "100 g"), "weintrauben": (69, "100 g"), "erdbeeren": (32, "100 g"),
    "kartoffeln": (70, "100 g, gekocht"), "reis": (130, "100 g, gekocht"),
    "nudeln": (158, "100 g, gekocht"), "vollkornbrot": (220, "100 g"),
    "broetchen": (270, "100 g"), "ei": (75, "1 mittelgroßes Ei"), "kaese": (356, "100 g Gouda"),
    "butter": (741, "100 g"), "olivenoel": (884, "100 ml"), "lachs": (208, "100 g"),
    "haehnchenbrust": (110, "100 g, roh"), "tomate": (18, "100 g"), "gurke": (15, "100 g"),
    "karotte": (41, "100 g"), "brokkoli": (34, "100 g"), "milch": (64, "100 ml, 3,5 % Fett"),
    "joghurt": (62, "100 g, natur"), "schokolade": (535, "100 g Vollmilch"),
    "zucker": (400, "100 g"), "haferflocken": (370, "100 g"), "pizza": (270, "100 g"),
    "pommes": (312, "100 g"), "avocado": (160, "100 g"), "haselnuesse": (628, "100 g"),
}
_MEHRZAHL = frozenset({"weintrauben", "erdbeeren", "kartoffeln", "nudeln", "pommes",
                       "haselnuesse", "haferflocken", "broetchen"})
_MENGEN = {"g": (1.0, "g"), "gr": (1.0, "g"), "gramm": (1.0, "g"), "kg": (1000.0, "g"),
           "kilo": (1000.0, "g"), "kilogramm": (1000.0, "g"), "ml": (1.0, "ml"),
           "l": (1000.0, "ml"), "liter": (1000.0, "ml")}
_RE_KALORIEN = re.compile(
    r"\bkalorien\b|\bkcal\b|\bcalories\b")


def kalorien(frage: str, kern: str, englisch: bool) -> str:
    """Richtwerte fuer Kalorien -- nur aus der festen Liste."""
    if englisch or len(kern) > 80 or not _RE_KALORIEN.search(kern):
        return ""
    # 20.2.5: "Wie viele Kalorien hat ein Kilo Äpfel?" bekam vorher "Kilo ist ein Gewicht,
    # Kalorien ist eine Energie".
    kern = re.sub(r"\bein(?:em|en)?\s+(?=(?:kilo|kilogramm|liter)\b)", "1 ", kern)
    kern = re.sub(r"\baepfel\b", "apfel", kern)
    # 20.2.4: "200 g Reis", "3 Eier" -- vorher fiel die Menge ohne Hinweis weg.
    menge = re.search(r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+|\d{1,5}(?:[.,]\d{1,2})?)\s*"
                      r"(kg|kilo|kilogramm|gramm|gr|g|liter|l|ml)\b", kern)
    stueck = re.search(r"\b(\d{1,3})\s+(?:eier|ei)\b", kern)
    if stueck:
        n = int(stueck.group(1))
        return (f"**{n} Ei{'er' if n != 1 else ''}** {'haben' if n != 1 else 'hat'} etwa "
                f"**{_z(n * _KALORIEN['ei'][0], 0)} kcal** (rund {_KALORIEN['ei'][0]} kcal je "
                "mittelgroßes Ei). Das ist ein Richtwert.")
    woerter = re.findall(r"[a-z]+", kern)
    for wort in woerter:
        for schluessel, (wert, einheit) in _KALORIEN.items():
            if wort == schluessel or (len(wort) > 4 and wort.rstrip("n") == schluessel.rstrip("n")):
                name = frage_name(frage, wort)
                verb = "haben" if schluessel in _MEHRZAHL else "hat"
                basis = re.match(r"100 (g|ml)(.*)", einheit)
                if menge and basis:
                    faktor, art = _MENGEN[menge.group(2)]
                    if art == basis.group(1):
                        je = _zahl(menge.group(1)) or 0.0
                        zusatz = basis.group(2).lstrip(", ")
                        return (f"**{menge.group(0)} {name}**{f' ({zusatz})' if zusatz else ''} "
                                f"{'hat' if menge.group(1) == '1' else 'haben'} etwa "
                                f"**{_z(je * faktor * wert / 100, 0)} kcal** ({wert} "
                                f"kcal je 100 {art}). Das ist ein Richtwert – je nach Sorte und "
                                "Zubereitung weicht es ab.")
                return (f"**{name}** {verb} etwa **{wert} kcal** ({einheit}). Das ist ein "
                        "Richtwert – je nach Sorte und Zubereitung weicht es ab.")
    return ""


def frage_name(frage: str, wort: str) -> str:
    """Das Wort so, wie der Nutzer es schrieb (mit Umlauten und Grossschreibung)."""
    for roh in re.findall(r"[A-Za-zÄÖÜäöüß]+", frage):
        if _falten(roh) == wort or (wort == "apfel" and _falten(roh) == "aepfel"):
            return roh[:1].upper() + roh[1:]
    return wort[:1].upper() + wort[1:]


# -- Zahlen und Formen -------------------------------------------------------------------------
_ROEMISCH = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
             (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))


def roemisch(zahl: int) -> str:
    teile = []
    for wert, zeichen in _ROEMISCH:
        while zahl >= wert:
            teile.append(zeichen)
            zahl -= wert
    return "".join(teile)


_RE_ROEM_ZU = re.compile(r"\b(?:roemische[nr]?\s+(?:zahl|ziffern?)\s+(?:fuer|von))\s*(\d{1,4})\b|"
                         r"(?<![-\d])\b(\d{1,4})\s+(?:als|in)\s+roemisch\w*\b|"
                         r"\broman\s+numeral\s+(?:for|of)\s+(\d{1,4})\b")


def zahlen_hilfen(frage: str, kern: str, englisch: bool) -> str:
    """Roemische Zahl fuer n ("... fuer 2024"), Primzahlen bis n, Fibonacci -- exakt gerechnet."""
    if len(kern) > 90:
        return ""
    treffer = _RE_ROEM_ZU.search(kern)
    if treffer:
        n = int(next(g for g in treffer.groups() if g))
        if 1 <= n <= 3999:
            return (f"**{n}** is **{roemisch(n)}** in Roman numerals." if englisch
                    else f"**{n}** ist **{roemisch(n)}** in römischen Zahlen.")
        return ("Roman numerals only go from 1 to 3999." if englisch
                else "Römische Zahlen gibt es nur von 1 bis 3999.")
    treffer = re.search(r"\bprimzahlen?\s+(?:gibt\s+es\s+)?(unter|bis|kleiner\s+als)\s+"
                        r"(\d{1,6})\b", kern)
    if treffer:
        # 20.2.4: "unter 7" zaehlte die 7 mit.
        grenze, unter = int(treffer.group(2)), treffer.group(1) != "bis"
        n = max(0, grenze - 1) if unter else grenze
        sieb = [True] * (n + 1)
        primen: list[int] = []
        for i in range(2, n + 1):
            if sieb[i]:
                primen.append(i)
                for j in range(i * i, n + 1, i):
                    sieb[j] = False
        anzahl = len(primen)
        bereich = f"{'Unter' if unter else 'Bis'} {grenze}"
        if not anzahl:
            return f"{bereich} gibt es keine Primzahl. Die kleinste ist **2**."
        text = f"{bereich} gibt es **{anzahl} Primzahl{'en' if anzahl != 1 else ''}**"
        if anzahl <= 30:
            text += ": " + ", ".join(str(p) for p in primen) + "."
        else:
            text += "."
        return text
    treffer = re.search(r"\bfibonacci\w*\s*(?:zahl\s+)?(?:nummer\s+|n\s*=\s*|von\s+)?(\d{1,4})\b",
                        kern)
    if treffer:
        n = int(treffer.group(1))
        a, b = 0, 1
        for _ in range(n):
            a, b = b, a + b
        return f"Die {n}. Fibonacci-Zahl ist **{a}** (F(0) = 0, F(1) = 1)."
    return ""


def _zahl(text: str) -> float | None:
    """Deutsche Zahl: "1.000" ist tausend (20.2.4, vorher eins), "2,5" zweieinhalb."""
    from aquaticy.standard import zahl

    try:
        return float(zahl(text))
    except ValueError:
        return None


_ZAHL = r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)"


def geometrie(frage: str, kern: str, englisch: bool) -> str:
    """Umfang, Flaeche und Volumen einfacher Formen -- mit der Formel."""
    if englisch or len(kern) > 100:
        return ""
    rad = re.search(r"\bradius\s+(?:von\s+|=\s*)?" + _ZAHL, kern)
    dm = re.search(r"\bdurchmesser\s+(?:von\s+|=\s*)?" + _ZAHL, kern)
    r: float | None = None
    if rad:
        r = _zahl(rad.group(1))
    elif dm:
        d = _zahl(dm.group(1))
        r = d / 2 if d is not None else None
    # 20.2.4: ganze Woerter -- "Halbkreis" bekam die Flaeche des ganzen Kreises, "Quadratmeter"
    # galt als Quadrat. Was hier keine Formel hat (Sektor, Ring), geht ans Lexikon.
    kreis = re.search(r"\bkreis(?:es|e|flaeche|umfang(?:s|es)?|inhalt)?\b", kern)
    if re.search(r"\bhalbkreis(?:es|e)?\b", kern) and r is not None:
        if "umfang" in kern:
            return (f"Der Umfang ist π · r + 2 · r = **{_z(math.pi * r + 2 * r)}** (Bogen und "
                    f"Durchmesser, r = {_z(r)}).")
        if "flaeche" in kern or "inhalt" in kern:
            return f"Die Fläche ist π · r² / 2 = **{_z(math.pi * r * r / 2)}** (r = {_z(r)})."
    if re.search(r"\bhalbkugel\b", kern) and r is not None:
        if "volumen" in kern or "inhalt" in kern:
            return (f"Das Volumen ist 2/3 · π · r³ = **{_z(2 / 3 * math.pi * r ** 3)}** "
                    f"(r = {_z(r)}).")
        if "flaeche" in kern:
            return (f"Die Oberfläche mit dem Boden ist 3 · π · r² = "
                    f"**{_z(3 * math.pi * r * r)}** (r = {_z(r)}).")
    if kreis and r is not None:
        if "umfang" in kern:
            return f"Der Umfang ist 2 · π · r = **{_z(2 * math.pi * r)}** (r = {_z(r)})."
        if "flaeche" in kern or "inhalt" in kern:
            return f"Die Fläche ist π · r² = **{_z(math.pi * r * r)}** (r = {_z(r)})."
    if re.search(r"\bkugel(?:n|volumen|oberflaeche)?\b", kern) and r is not None:
        if "volumen" in kern or "inhalt" in kern:
            volumen = 4 / 3 * math.pi * r ** 3
            return f"Das Volumen ist 4/3 · π · r³ = **{_z(volumen)}** (r = {_z(r)})."
        if "oberflaeche" in kern or "flaeche" in kern:
            return f"Die Oberfläche ist 4 · π · r² = **{_z(4 * math.pi * r * r)}** (r = {_z(r)})."
    zwei = re.search(_ZAHL + r"\s*(?:mal|x|\*|und|auf|mit)\s*" + _ZAHL, kern)
    if "rechteck" in kern and zwei:
        a, b = _zahl(zwei.group(1)), _zahl(zwei.group(2))
        if a is not None and b is not None:
            if "umfang" in kern:
                return f"Der Umfang ist 2 · (a + b) = **{_z(2 * (a + b))}**."
            if "flaeche" in kern or "inhalt" in kern:
                return f"Die Fläche ist a · b = **{_z(a * b)}**."
    seite = re.search(r"\b(?:seite|seitenlaenge|kante)\s+(?:von\s+|=\s*)?" + _ZAHL, kern) or (
        re.search(r"\b(?:quadrat|wuerfel)\s+(?:mit\s+(?:der\s+)?(?:seite\s+|kante\s+)?)?" + _ZAHL,
                  kern))
    if re.search(r"\bquadrat(?:s|es|e|flaeche)?\b", kern) and seite:
        a = _zahl(seite.group(1))
        if a is not None:
            if "umfang" in kern:
                return f"Der Umfang ist 4 · a = **{_z(4 * a)}**."
            if "flaeche" in kern or "inhalt" in kern:
                return f"Die Fläche ist a² = **{_z(a * a)}**."
    if re.search(r"\bwuerfels?\b", kern) and seite:
        a = _zahl(seite.group(1))
        if a is not None:
            if "volumen" in kern or "inhalt" in kern:
                return f"Das Volumen ist a³ = **{_z(a ** 3)}**."
            if "oberflaeche" in kern or "flaeche" in kern:
                return f"Die Oberfläche ist 6 · a² = **{_z(6 * a * a)}**."
    if "dreieck" in kern:
        return _dreieck(kern, zwei)
    return ""


def _dreieck(kern: str, zwei: re.Match[str] | None) -> str:
    """20.2.5: Mit drei Seiten gilt Heron -- "Seiten 3, 4 und 5" rechnete vorher 4 · 5 / 2."""
    flaeche = "flaeche" in kern or "inhalt" in kern
    zahlen = [z for z in (_zahl(t) for t in re.findall(_ZAHL, kern)) if z is not None]
    if "gleichseitig" in kern and len(zahlen) == 1:
        zahlen = zahlen * 3
    if len(zahlen) == 3 and (flaeche or "umfang" in kern) and "hoehe" not in kern:
        a, b, c = sorted(zahlen)
        if a <= 0 or a + b <= c:
            return "Ein Dreieck mit diesen drei Seiten gibt es nicht: Zwei Seiten müssen " \
                   "zusammen länger sein als die dritte."
        if not flaeche:
            return f"Der Umfang ist a + b + c = **{_z(a + b + c)}**."
        s = (a + b + c) / 2
        return ("Die Fläche ist √(s · (s−a) · (s−b) · (s−c)) = "
                f"**{_z(math.sqrt(s * (s - a) * (s - b) * (s - c)))}** (s = halber Umfang = "
                f"{_z(s)}).")
    if not flaeche or len(zahlen) != 2:
        return ""
    if "seiten" in kern and "rechtwinklig" not in kern:
        return ("Mit zwei Seiten allein geht das nicht. Nenn mir noch die dritte Seite oder die "
                "Höhe.")
    if zwei or "hoehe" in kern or "rechtwinklig" in kern:
        return f"Die Fläche ist Grundseite · Höhe / 2 = **{_z(zahlen[0] * zahlen[1] / 2)}**."
    return ""


# -- Entfernungen ------------------------------------------------------------------------------
_RE_ENTFERNUNG = re.compile(
    r"\bwie\s+weit\s+ist\s+es\s+von\s+(.{2,40}?)\s+(?:nach|bis(?:\s+nach)?|zu)\s+(.{2,40})$|"
    r"\bentfernung\s+(?:zwischen|von)\s+(.{2,40}?)\s+(?:und|nach|zu)\s+(.{2,40})$|"
    r"\bwie\s+weit\s+ist\s+(.{2,40}?)\s+von\s+(.{2,40}?)\s+entfernt$|"
    r"\bdistance\s+(?:between|from)\s+(.{2,40}?)\s+(?:and|to)\s+(.{2,40})$|"
    r"\bhow\s+far\s+is\s+it\s+from\s+(.{2,40}?)\s+to\s+(.{2,40})$", re.IGNORECASE)


def _ort(name: str, holen: Holen) -> tuple[float, float, str] | None:
    geo = holen("https://geocoding-api.open-meteo.com/v1/search?count=1&language=de&name="
                + quote(name))
    treffer = geo.get("results") if isinstance(geo, dict) else None
    stelle = treffer[0] if isinstance(treffer, list) and treffer else None
    if not isinstance(stelle, dict):
        return None
    breite, laenge = stelle.get("latitude"), stelle.get("longitude")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (breite, laenge)):
        return None
    anzeige = str(stelle.get("name") or name)[:60]
    return float(breite), float(laenge), anzeige  # type: ignore[arg-type]


_PRIVAT_ORT = frozenset({
    "mir", "mich", "dir", "dich", "uns", "hause", "zuhause", "daheim", "hier", "dort", "home",
    "here", "there", "me", "us", "mein", "meine", "meinem", "meiner", "meinen", "meines", "dein",
    "deine", "deinem", "deiner", "unser", "unsere", "unserem", "my", "our", "your", "arbeit",
    "work", "schule", "school", "office", "buero", "wohnung", "haus", "house", "hotel"})


def entfernung(frage: str, kern: str, englisch: bool, holen: Holen | None) -> str:
    """Luftlinie zwischen zwei Orten (Haversine) -- Orte ueber die Ortssuche."""
    if holen is None or len(kern) > 110:
        return ""
    treffer = _RE_ENTFERNUNG.search(re.sub(r"\s+", " ", frage).strip().rstrip("?!. "))
    if not treffer:
        return ""
    ursprung = [re.sub(r"\s+", " ", g).strip() for g in treffer.groups() if g]
    if len(ursprung) != 2:
        return ""
    if not all(re.fullmatch(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß\- ]{1,38}", n) for n in ursprung):
        return ""
    if _falten(ursprung[0]) == _falten(ursprung[1]):
        return ""
    # Nichts Privates an die Ortssuche: "von mir nach Hause", "mein Haus", "meine Arbeit".
    if any(set(_falten(n).split()) & _PRIVAT_ORT for n in ursprung):
        return ""
    a, b = _ort(ursprung[0], holen), _ort(ursprung[1], holen)
    if not a or not b:
        return ""
    p1, l1, p2, l2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin((l2 - l1) / 2) ** 2
    km = 2 * 6371.0088 * math.asin(math.sqrt(h))
    if englisch:
        return (f"As the crow flies, {a[2]} and {b[2]} are about **{_en(km, 0)} km** apart "
                f"({_en(km * 0.621371, 0)} mi). By road it is longer.")
    return (f"Die Luftlinie zwischen {a[2]} und {b[2]} beträgt rund **{_z(km, 0)} km**. Auf der "
            "Straße oder Schiene ist der Weg länger.")


# -- Tipps und Kuechenwissen -----------------------------------------------------------------
_HILFE: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    (r"\b(?:reis\s+kochen|koche\s+(?:ich\s+)?reis|reis\s+zubereiten)\b", "Reis kochen",
     ("Nimm 1 Teil Reis und 2 Teile Wasser (Basmati: 1 zu 1,5).",
      "Spül den Reis kurz ab, bis das Wasser klarer ist.",
      "Gib Reis, Wasser und eine Prise Salz in den Topf und bring alles zum Kochen.",
      "Dreh die Hitze klein, deck den Topf zu und lass den Reis 10 bis 12 Minuten ziehen.",
      "Nimm den Topf vom Herd und lass ihn noch 5 Minuten zugedeckt stehen."),
     "Die Zeit steht auch auf der Packung – sie gilt für deine Sorte."),
    # 20.2.4: nur ums Kochen -- "Wie lange sind Eier haltbar?" bekam die Kochanleitung.
    (r"\b(?:ei|eier)\b.*\b(?:kochen|kocht|gekocht|kochzeit|koche)\b|"
     r"\b(?:kochzeit|koche|kocht|kochen)\b.*\b(?:ei|eier)\b|"
     r"\bwie\s+lange\s+(?:brauchen|muessen|sollen)\s+(?:\w+\s+)?eier$",
     "Eier kochen",
     ("Leg die Eier in kochendes Wasser und zähl ab dann die Zeit.",
      "Weich: 5 bis 6 Minuten. Wachsweich: 7 bis 8 Minuten. Hart: 9 bis 10 Minuten.",
      "Schreck die Eier danach kalt ab, dann lassen sie sich leichter pellen."),
     "Große Eier brauchen etwa eine Minute länger."),
    (r"\bschluckauf\b", "Gegen Schluckauf",
     ("Atme tief ein und halte die Luft 10 Sekunden an.",
      "Trink langsam kleine Schlucke kaltes Wasser.",
      "Schluck einen Teelöffel Zucker oder Honig.",
      "Atme ein paar Minuten ruhig in eine Papiertüte (nicht über den Kopf stülpen)."),
     "Hält der Schluckauf länger als zwei Tage an, sprich mit deiner Ärztin oder deinem Arzt."),
    (r"\bphishing\b", "Phishing erkennen",
     ("Prüfe den Absender genau – oft stimmt nur der Anzeigename.",
      "Sei vorsichtig bei Druck: „Handle sofort“, „Konto gesperrt“.",
      "Klick keine Links in Mails oder Nachrichten. Öffne die Seite selbst im Browser.",
      "Schau, ob die Adresse hinter dem Link wirklich zur Firma gehört.",
      "Gib nie Passwörter oder Zahlencodes per Mail oder Anruf weiter.",
      "Öffne keine unerwarteten Anhänge."),
     "Bist du unsicher, ruf die Firma über die Nummer auf ihrer echten Seite an."),
    (r"\b(?:cache|browserdaten|cookies?)\s+(?:loeschen|leeren|loesche|leere)\b|"
     r"\b(?:loesche|leere|loeschen|leeren)\s+(?:ich\s+)?(?:meinen\s+|den\s+|die\s+)?"
     r"(?:cache|cookies?|browserverlauf)\b", "Browser-Cache leeren",
     ("Drück im Browser Strg + Umschalt + Entf (am Mac: Befehl + Umschalt + Entf).",
      # 20.2.5: Wer den Verlauf loeschen will, braucht auch das Haekchen dafuer.
      "Wähle „Bilder und Dateien im Cache“ und, wenn du willst, „Browserverlauf“ und „Cookies“.",
      "Wähle einen Zeitraum, zum Beispiel „Gesamte Zeit“.",
      "Bestätige mit „Daten löschen“ und lade die Seite neu."),
     "Danach musst du dich auf manchen Seiten neu anmelden."),
    (r"\b(?:fake\s*news|falschmeldungen?|falschnachrichten)\b.*\berkenn\w*|"
     r"\berkenn\w*\b.*\b(?:fake\s*news|falschmeldungen?)\b|\bquellen\s+pruefen\b",
     "Falschmeldungen erkennen",
     ("Schau, wer die Meldung veröffentlicht hat und ob es eine echte Quelle ist.",
      "Such dieselbe Nachricht bei mindestens zwei unabhängigen Medien.",
      "Prüfe das Datum – alte Meldungen werden oft neu verbreitet.",
      "Sei misstrauisch bei Schock-Überschriften und Großbuchstaben.",
      "Such Fotos mit der Rückwärtssuche, ob sie schon früher auftauchten."),
     "Bei den Nachrichten hier siehst du bei jeder Meldung die Quelle mit Link."),
)


def hilfen(frage: str, kern: str, englisch: bool) -> str:
    """Kurze Anleitungen: Reis, Eier, Schluckauf, Phishing, Cache, Falschmeldungen."""
    if englisch or len(kern) > 100:
        return ""
    for muster, titel, punkte, hinweis in _HILFE:
        if re.search(muster, kern):
            zeilen = "\n".join(f"{i}. {p}" for i, p in enumerate(punkte, 1))
            return f"**{titel}**\n\n{zeilen}\n\n{hinweis}"
    return ""


# -- Was Aquaticy nicht tut --------------------------------------------------------------------
_RE_AKTION = re.compile(
    # 20.2.4: nur die Befehlsform -- "Macht Pizza dick?", "Spielt Musik eine Rolle?" sind Fragen.
    r"^(?:bitte\s+)?(?:setze?|stelle?|mache?|schalte?|starte?|spiele?|bestelle?|"
    r"rufe?|schicke?|sende|kaufe?|oeffne|"
    r"set|start|play|order|call|send|buy|open(?!\s+air)|turn)\b.*?"
    r"\b(?:timer|stoppuhr|wecker|alarm|erinnerung|licht|lampe|heizung|musik|song|lied|"
    r"playlist|radio|pizza|taxi|anruf|sms|whatsapp|reminder|light|lights|music)\b|"
    r"^(?:erinnere?\s+mich|wecke?\s+mich|remind\s+me|wake\s+me)\b|"
    r"^(?:ruf|call)\s+\w+\s*(?:an)?$")
_AUSNAHME = re.compile(r"\b(?:schreib\w*|entwirf\w*|formulier\w*|(?:erstell|mach)\w*\s+(?:mir\s+)?"
                       r"(?:eine?n?\s+)?(?:vorlage|checkliste|liste|plan)|ablauf|wie)\b")


def aktion_absage(frage: str, kern: str, englisch: bool) -> str:
    """Wer eine Handlung verlangt (Timer, Licht, Musik, Bestellung), hoert es ehrlich."""
    if len(kern) > 90 or _AUSNAHME.search(kern) or not _RE_AKTION.search(kern):
        return ""
    if englisch:
        return ("I can't do that – I only answer questions; I can't set timers, alarms or "
                "reminders, control devices, play music or order things. Your phone's clock or "
                "assistant app can. I can help with answers, maths, weather and news.")
    return ("Das kann ich nicht – ich beantworte nur Fragen. Timer, Wecker, Erinnerungen, "
            "Geräte steuern, Musik abspielen oder etwas bestellen gehört nicht dazu. Dafür "
            "nimmst du die Uhr- oder Assistenten-App auf deinem Gerät. Bei Antworten, Rechnen, "
            "Wetter und Nachrichten helfe ich dir gern.")


_KURS_DING = (r"(?:bitcoins?|ethereum|krypto\w*|aktien?|dax|boersen?|etfs?|dow\s+jones|"
              r"nasdaq)")
#: 20.2.4: nur, wenn nach dem Preis gefragt ist -- "Was ist eine Aktie?" steht im Lexikon.
_RE_KURS = re.compile(
    r"\b(?:aktien?kurse?|boersenkurse?|bitcoin-?kurs|gold\s*preise?|oel\s*preise?|"
    r"sprit\s*preise?|benzin\s*preise?|diesel\s*preise?)\b|"
    rf"\b{_KURS_DING}\b.*\b(?:kurse?|preise?|steht|stehen|stand|kostet|kosten|wert|notier\w*|"
    r"steigt|faellt|gestiegen|gefallen|aktuell\w*|gerade|heute|jetzt)\b|"
    r"\b(?:kurse?|preise?|steht|stehen|stand|kostet|kosten|wert|wie\s+viel|notier\w*|"
    rf"steigt|faellt|aktuell\w*)\b.*\b{_KURS_DING}\b|^(?:der\s+|die\s+)?{_KURS_DING}$")


def kurs_absage(frage: str, kern: str, englisch: bool) -> str:
    """Kryptowaehrungen, Aktien und Rohstoffpreise hat Aquaticy nicht -- nur Wechselkurse."""
    if englisch or len(kern) > 80 or not _RE_KURS.search(kern):
        return ""
    return ("Kurse von Kryptowährungen, Aktien und Rohstoffen habe ich nicht – dafür gibt es "
            "keine feste, freie Quelle in meiner Liste. Ich kenne Wechselkurse von Währungen, "
            "zum Beispiel „Was sind 100 Dollar in Euro?“.")


def antwort(frage: str, kern: str, englisch: bool, holen: Holen | None = None) -> str:
    """Die erste passende feste Antwort -- oder ""."""
    for funktion in (aktion_absage, kurs_absage, laenderwissen, grundwissen, kalorien,
                     zahlen_hilfen, geometrie, hilfen):
        text = funktion(frage, kern, englisch)
        if text:
            return text
    return entfernung(frage, kern, englisch, holen)


__all__ = ["antwort", "roemisch"]

"""Angehaengte Dateien ohne Sprachmodell: trennen, durchsuchen, umwandeln (20.3.0).

Aquaticy Standard und Max bekommen die eigenen Worte und den Inhalt der Dateien getrennt. Vorher
war beides ein Text: Sie erkannten die Frage darin nicht und schickten Woerter aus der Datei an
Wikipedia und an Suchmaschinen. Was dieses Modul liest, geht nie ins Netz.
"""

from __future__ import annotations

import contextlib
import json
import re
import unicodedata
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple

from aquaticy import zeichensatz
from aquaticy.injection import bloecke

MAX_DATEIEN = 20
#: Was vorn im Kopf einer angehaengten Datei steht (web.py, dokumente.py): "[PDF Rechnung.pdf]".
_ARTEN = ("Datei", "PDF", "Bild", "Anhang", "Word-Dokument", "Präsentation", "Excel-Tabelle",
          "Präsentation (OpenDocument)", "Tabelle (OpenDocument)", "Textdokument (OpenDocument)",
          "Textdokument (RTF)", "E-Book", "E-Mail", "Archiv")
_KOPF = re.compile(
    r"^\[(?:" + "|".join(re.escape(a) for a in sorted(_ARTEN, key=len, reverse=True))
    + r") (?P<name>[\w\-. ]{1,90}?)(?P<rest>(?:[,:]| \()[^\n]{0,600})?\](?P<mehr>[^\n]{0,60})$",
    re.MULTILINE)
#: "Umfang: 4 Zeilen, 3 Spalten" steht vor einer Excel-Tabelle und gehoert nicht zu ihr.
_UMFANG = re.compile(r"\A(?:(?:Umfang|Tabelle „[^\n]{0,200}“): [^\n]{0,200}\n)+\n?")
_IN_DER_VM = re.compile(r"\n\[Liegt in der virtual machine unter [^\n]{0,200}\]$")
_TABELLEN = frozenset({"csv", "tsv", "xlsx", "xlsm", "ods"})
#: Woerter, die nur auf die Datei zeigen und nichts ueber ihren Inhalt sagen.
_ZEIGER = frozenset({
    "datei", "dateien", "dokument", "dokumente", "anhang", "anhaenge", "text", "pdf", "word",
    "excel", "csv", "file", "files", "document", "attachment", "darin", "drin", "daraus", "davon",
    "darueber", "hierin"})
#: Diese zeigen nur dann auf die Datei, wenn sie an derselben Nachricht haengt.
_ZEIGER_NEU = frozenset({
    "tabelle", "liste", "code", "programm", "skript", "brief", "zeilen", "table", "list", "sheet",
    "spreadsheet", "script", "program", "letter"})
_KLEIN = frozenset({
    "ich", "du", "er", "sie", "es", "wir", "ihr", "man", "mir", "dir", "mich", "dich", "uns",
    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "eines",
    "kein", "keine", "und", "oder", "aber", "ist", "sind", "war", "waren", "hat", "haben", "habe",
    "wird", "werden", "kann", "kannst", "muss", "soll", "darf", "gibt", "steht", "stehen", "geht",
    "wie", "was", "wer", "wen", "wem", "wo", "wann", "warum", "wieso", "weshalb", "welche",
    "welcher", "welches", "welchen", "worum", "wofuer", "woher", "viel", "viele", "in", "im", "an",
    "am", "auf", "zu", "zum", "zur", "von", "vom", "mit", "fuer", "aus", "bei", "bis", "um", "so",
    "da", "dort", "hier", "dazu", "ueber", "unter", "nach", "vor", "auch", "noch", "nur", "nicht",
    "denn", "mal", "bitte", "sag", "sage", "nenn", "nenne", "zeig", "zeige", "such", "suche",
    "finde", "find", "lies", "lese", "oeffne", "inhalt", "genau", "eigentlich", "alles", "dieser",
    "diese", "dieses", "diesem", "diesen", "meine", "meiner", "meinem", "mein", "handelt",
    "macht", "machen", "tut", "duerfen", "muessen", "koennen", "kommt", "kommen",
    "erklaer", "the", "a", "of", "to", "on", "is", "are", "were", "how", "who", "what", "when",
    "where", "why", "which", "much", "many", "for", "and", "or", "it", "do", "does", "did", "say",
    "says", "about", "there", "this", "that", "these", "my", "me", "i", "you", "can", "tell",
    "show", "read", "open", "please", "content", "contents", "inside", "s",
    # 20.4.1: "Kannst du mir sagen, was ... steht?", "Schau nach, wie hoch ... ist". Vorher zaehlten
    # sie als gesuchte Woerter, und die Antwort stand scheinbar nicht in der Datei.
    "sagen", "sagst", "sagt", "gesagt", "lautet", "lauten", "schau", "schaue", "schauen", "guck",
    "gucke", "sieh", "nachsehen", "nachschauen", "laut", "brauche", "brauchen", "infos", "info",
    "informationen", "information", "gib", "gibst", "geben", "hol", "hole", "holen", "neueste",
    "neuesten", "neuester", "neuestes", "neuste", "neusten", "letzte", "letzten", "letzter",
    "letztes", "aktuelle", "aktuellen", "aktueller", "aktuelles", "aelteste", "aeltesten",
    "moechte", "moechten", "will", "wollen", "wissen", "weisst", "weiss", "koenntest", "koennte",
    "wuerde", "wuerdest", "alle", "allen", "aller", "ganze", "ganzen", "insgesamt", "dran",
    "drinsteht", "drinnen", "enthalten", "enthaelt", "seine", "seinem", "seinen", "seiner", "sein",
    "ihre", "ihrem", "ihren", "ihrer", "unser", "unsere", "unserem", "dein", "deine", "danke",
    "hallo", "hi", "hey", "verraten", "erzaehl", "erzaehle", "erfahren", "finden", "findest",
    "findet", "lesen", "liest", "also", "dann", "jetzt", "gerade", "genannt", "give", "need",
    "look", "latest", "last", "newest", "know", "want", "would", "like", "could", "according",
    "all", "any", "some", "with", "from", "at", "by", "be", "has", "have", "had", "should", "get",
    "if", "let",
    "its", "their", "his", "her", "vielen", "vieler", "etwas", "irgendwas", "braucht", "ihnen"})
#: Sagt nur, was fuer eine Datei es ist: "Bis wann muss ich die Rechnung zahlen?" (20.4.1)
_DATEIART = frozenset({"rechnung", "vertrag", "schreiben", "zettel", "notiz", "invoice",
                       "contract"})
_WIE = frozenset({
    "hoch", "lang", "lange", "gross", "klein", "alt", "teuer", "weit", "schwer", "breit", "tief",
    "oft", "spaet", "viel", "viele", "high", "long", "old", "big", "small", "far", "tall", "deep",
    "often", "much", "many", "expensive", "large", "wide", "late"})
_UMWANDELN = _ZEIGER | frozenset({
    "mach", "mache", "machen", "machst", "erstell", "erstelle", "erstellen", "wandle", "wandel",
    "wandeln", "umwandeln", "um", "konvertier", "konvertiere", "konvertieren", "speicher",
    "speichere", "speichern", "gib", "geben", "schick", "schicke", "schicken", "exportier",
    "exportiere", "exportieren", "convert", "turn", "make", "save", "export", "create", "mir",
    "uns", "bitte", "mal", "doch", "kannst", "koenntest", "du", "can", "could", "you", "please",
    "me", "draus", "aus", "von", "in", "zu", "als", "die", "der", "das", "den", "dem", "es",
    "diese", "dieser", "dieses", "diesen", "diesem", "meine", "meiner", "meinen", "mein", "the",
    "this", "that", "it", "into", "to", "a", "an", "eine", "einen", "einer", "ein", "from", "of",
    "my", "tabelle", "liste", "ganze", "ganzen", "inhalt", "notiz", "notizen", "ich", "brauche",
    "brauch", "will", "moechte", "haette", "haben", "gern", "gerne", "i", "need", "want", "would",
    "like", "have", "sie", "ihn", "them"})


class Datei(NamedTuple):
    name: str
    text: str
    hinweis: str = ""  # Was im Kopf noch stand: "gekürzt: ...", "hat ein Passwort ..."

    @property
    def endung(self) -> str:
        return self.name.rpartition(".")[2].lower() if "." in self.name else ""

    @property
    def gekuerzt(self) -> bool:
        return bool(re.search(r"gekürzt|nur der Anfang|gelesen sind nur", self.hinweis))


def trennen(text: str) -> tuple[str, list[Datei]]:
    """Die eigenen Worte einer Nachricht und die Dateien, die an ihr haengen."""
    stellen = bloecke(text)
    if not stellen:
        return text, []
    eigene: list[str] = []
    dateien: list[Datei] = []
    stelle = 0
    for anfang, ende in stellen:
        eigene.append(text[stelle:anfang])
        if text.startswith("[Beginn Dateianhang", anfang):
            dateien += _lesen(text[anfang:ende])
        stelle = ende
    eigene.append(text[stelle:])
    return "\n".join(t.strip() for t in eigene if t.strip()), dateien[:MAX_DATEIEN]


def zeigen(frage: str) -> tuple[str, list[str]]:
    """Was von einer gespeicherten Frage zu sehen ist: eigene Worte und Dateinamen (21.2.0).

    Vorher stand nach dem Neuladen der ganze Inhalt der Datei in der Frage und als Name des Chats.
    """
    worte, dateien = trennen(frage)
    return worte.strip(), [d.name for d in dateien]


def _lesen(block: str) -> list[Datei]:
    innen = block.partition("]\n")[2]
    if innen.startswith("[Achtung: Dieser Inhalt"):
        innen = innen.partition("]\n")[2]
    innen = re.sub(r"\n?\[Ende Dateianhang\]$", "", innen)
    koepfe = list(_KOPF.finditer(innen))[:MAX_DATEIEN]
    ergebnis = []
    for nr, kopf in enumerate(koepfe):
        bis = koepfe[nr + 1].start() if nr + 1 < len(koepfe) else len(innen)
        inhalt = _IN_DER_VM.sub("", innen[kopf.end():bis].rstrip()).strip("\n")
        if kopf["name"].lower().endswith((".xlsx", ".xlsm", ".ods")):
            inhalt = _UMFANG.sub("", inhalt)
        ergebnis.append(Datei(kopf["name"], inhalt, (kopf["rest"] or "").strip(" ,:()")))
    return ergebnis or [Datei("Datei", innen)] * bool(innen.strip())


def ohne_inhalt(verlauf: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Das Gespraech ohne den Inhalt frueherer Dateien: nur eigene Worte, sonst ihre Namen."""
    ergebnis = []
    for eintrag in verlauf or []:
        inhalt = eintrag.get("content") if isinstance(eintrag, dict) else None
        if isinstance(inhalt, str) and eintrag.get("role") == "user" and bloecke(inhalt):
            eigene, dateien = trennen(inhalt)
            eintrag = {**eintrag, "content": eigene or ", ".join(d.name for d in dateien)}
        ergebnis.append(eintrag)
    return ergebnis


def frueher(verlauf: list[dict[str, Any]] | None) -> tuple[list[Datei], int]:
    """Die zuletzt angehaengten Dateien und vor wie vielen Fragen das war (0: bei der letzten)."""
    fragen = [e["content"] for e in verlauf or [] if isinstance(e, dict)
              and e.get("role") == "user" and isinstance(e.get("content"), str)]
    for her, inhalt in enumerate(reversed(fragen[-30:])):
        dateien = trennen(inhalt)[1]
        if dateien:
            return dateien, her
    return [], 0


# -- Suchen ----------------------------------------------------------------------------------------

def _worte(text: str) -> list[str]:
    from aquaticy import standard

    return re.findall(r"[^\W_]+", standard.falten(text))


def meint_datei(frage: str, neu: bool = False) -> bool:
    """Zeigt die Frage auf eine Datei? "Was steht in der Datei?", "Wer wird darin genannt?"

    Args:
        neu: Die Datei haengt an dieser Nachricht. Dann meint auch "die Tabelle" sie.
    """
    zeiger = (_ZEIGER | _ZEIGER_NEU) if neu else _ZEIGER - {"text", "word", "excel", "davon",
                                                            "daraus"}
    return bool(set(_worte(frage)) & zeiger)


def suchworte(frage: str, neu: bool = False, namen: Iterable[str] = ()) -> list[str]:
    """Die Woerter einer Frage, nach denen man in der Datei suchen kann.

    *namen*: Dateien, um die es geht. "Wann ist die Rechnung vom Mai fällig?" fragt in „Rechnung
    Mai.pdf“ nur noch nach "fällig" (20.4.1).
    """
    alle = _worte(frage)
    heisst = [w for n in namen for w in _worte(re.sub(
        r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ])", " ", n.rpartition(".")[0] or n))]
    egal = _KLEIN | _ZEIGER | ((_ZEIGER_NEU | _DATEIART) if neu else frozenset())
    # "Was steht im Vertrag?" meint die ganze Datei, "Was steht zum Vertrag drin?" sucht danach.
    egal -= set(re.findall(r"\b(?:zum|zur|ueber|wegen|about)(?: (?:der|den|die|das|the|meinen?))? "
                           r"(\w+)", " ".join(alle))) & _DATEIART
    # "Wie hoch ist die Miete?": Gesucht ist die Miete, nicht "hoch".
    return list(dict.fromkeys(
        w for davor, w in zip(["", *alle], alle, strict=False)
        if w not in egal and (len(w) > 1 or w.isdigit())
        and not (davor in ("wie", "how") and w in _WIE)
        and not any(w == n or (len(n) > 4 and w.startswith(n))
                    or (len(w) > 5 and n.endswith(w)) for n in heisst)))


def ohne_namen(worte: str, dateien: list[Datei]) -> str:
    """ "Mach aus preise.csv eine Tabelle" -> "Mach aus Datei eine Tabelle" (20.4.0).

    Vorher galt der Name der angehaengten Datei als Name der neuen, oder der Punkt darin trennte
    den Satz: Statt der Excel-Tabelle kam nur eine Suche in der Datei.
    """
    for datei in dateien:
        if len(datei.name) > 3:
            worte = re.sub(rf"(?<![\w.]){re.escape(datei.name)}(?!\w)", "Datei", worte,
                           flags=re.IGNORECASE)
    return worte


def nur_umwandeln(frage: str) -> bool:
    """ "Mach daraus (eine PDF)", "Wandle die Datei um" -- und sonst nichts."""
    return set(_worte(frage)) <= _UMWANDELN


#: Was in Briefen und Rechnungen fuer dasselbe steht. "Bis wann muss ich zahlen?" -- "Bitte
#: überweisen Sie den Betrag bis zum ..." (20.4.1)
_ZAHLEN = r"\bueberweis|\bfaellig|\bzahlbar|\bbezahl|\bzahl(?:en|ung)|\bbetrag|\bdue\b"
_TELEFON = r"\btel\b|\btelefon|\bmobil|\bhandy|\bfon\b|\bphone"
_ANSCHRIFT = r"\b\d{5} [a-z]|(?:strasse|str\.|weg|platz|allee|gasse) ?\d"
_KONTO = r"\biban\b|\b[a-z]{2}\d{2}(?: ?\d{4}){3}"
_GEBOREN = r"\bgeb\b|\bgeboren|\bgeburts"
_ERLAUBT = r"\berlaub|\bgestattet|\bzustimmung|\bverboten|\buntersagt"
_PREIS = r"€|\beuro\b|\beur\b|\bpreis|\bkosten\b|\bbetrag"
_SINN = {w: muster for worte, muster in (
    (("zahlen", "bezahlen", "gezahlt", "bezahlt", "ueberweisen", "pay"), _ZAHLEN),
    (("faellig", "due"), _ZAHLEN + r"|\bspaetestens|\bbis (?:zum|spaetestens)\b"),
    (("mehrwertsteuer", "umsatzsteuer", "mwst", "ust", "vat"),
     r"\bmwst|\bust\b|\bmehrwertsteuer|\bumsatzsteuer|\bvat\b"),
    (("telefonnummer", "telefon", "handynummer", "handy", "rufnummer", "phone"), _TELEFON),
    (("mail", "email", "mailadresse", "emailadresse"), r"@"),
    (("iban", "konto", "kontonummer", "bankverbindung"), _KONTO),
    (("adresse", "anschrift", "address", "wohnt"), _ANSCHRIFT + r"|\bwohn"),
    (("geboren", "geburtstag", "geburtsdatum", "born"), _GEBOREN),
    (("kostet", "kosten", "preis", "cost", "price"), _PREIS),
    (("erlaubt", "darf", "verboten", "allowed"), _ERLAUBT),
    (("spricht", "sprechen"), r"\bsprach|\bsprich"),
    (("gelernt", "ausbildung", "beruf"), r"\bausbildung|\bgelernt|\blehre\b|\bstudi"),
    (("zusammen", "gesamt", "total"),
     r"\bgesamt|\bsumme|\btotal|\binsgesamt|\bendbetrag|\brechnungsbetrag"),
    (("ausgestellt", "geschrieben", "datiert", "issued", "written"),
     r"datum\b|\bausgestellt|\bdated?\b|\bissued"),
    (("offen", "geoeffnet", "oeffnet", "oeffnungszeiten", "open"),
     r"\boeffnungsz|\bgeoeffnet|\bopening|\boffen\b|"
     r"(?:tag|mo|di|mi|do|fr|sa)\b.{0,60}\buhr\b"),
) for w in worte}
#: "zurückgeben" steht im Brief oft getrennt: "Bitte geben Sie die Karte zurück." (20.4.1)
_TRENNBAR = ("zurueck", "zusammen", "weiter", "nach", "fest", "auf", "aus", "ein", "her", "hin",
             "los", "mit", "vor", "weg", "bei", "ab", "an", "um", "zu")
_VORSILBE = re.compile(r"(?:" + "|".join((*_TRENNBAR, "be", "ge", "ver", "er", "ent", "zer", "un"))
                       + r"|\w{3,})")


def _getrennt(wort: str, woerter: set[str]) -> bool:
    if not wort.endswith("n"):
        return False
    for vorn in _TRENNBAR:
        stamm = wort.removeprefix(vorn).removesuffix("n").removesuffix("e")
        if wort.startswith(vorn) and len(stamm) >= 3 and (
                (vorn in woerter and any(w.startswith(stamm) for w in woerter))
                or any(w.startswith((f"{vorn}zu{stamm}", f"{vorn}ge{stamm}")) for w in woerter)):
            return True
    return False


def _gebeugt(a: str, b: str) -> bool:
    """ "betreten" und "betrat": gleich bis auf einen Selbstlaut."""
    a, b = a[:6], b[:6]
    if not len(a) == len(b) >= 5 or a[0] != b[0]:
        return False
    anders = [(x, y) for x, y in zip(a, b, strict=True) if x != y]
    return len(anders) == 1 and set(anders[0]) <= set("aeiou")


def _enthaelt(wort: str, stamm: str) -> bool:
    """Beginnt das *wort* mit dem Stamm oder steht nur eine Silbe davor?

    "Darf ich rauchen?" fand vorher "Hunde brauchen die Zustimmung" (20.4.1).
    """
    stelle = wort.find(stamm)
    return stelle == 0 or (stelle > 0 and bool(_VORSILBE.fullmatch(wort[:stelle])))


def _verwandt(wort: str, woerter: set[str]) -> int:
    """Lange Woerter in Teilen: "Kündigungsfrist" und "mit einer Frist von drei Monaten kündigen".
    Nur wenn sonst nichts passt -- "Rechnungsbetrag" soll nicht "Rechnungsnummer" finden."""
    if len(wort) < 7:
        return 0
    return int(any(w[:6] == wort[:6] or (len(w) >= 5 and len(wort) >= len(w) + 3
                                         and wort.endswith(w)) for w in woerter))


def _steckt(wort: str, woerter: set[str], stelle: str = "") -> int:
    """2: das Wort selbst, auch am Ende ("Kaltmiete" fuer "Miete"). 1: nur der Stamm ("Mieter")
    oder etwas mit demselben Sinn."""
    from aquaticy.standard import falten

    lang = len(wort) >= 4
    if wort in woerter or (lang and any(
            w.endswith(wort) and len(w) >= len(wort) + 3 for w in woerter)):
        return 2
    if lang:
        # "geöffnet" und "Öffnungszeiten", "geprobt" und "Probe"
        mitte = re.fullmatch(r"ge(\w{4,}?)(?:e?t|en)", wort)
        staemme = [wort[:max(4, len(wort) - 2)], *([mitte[1]] if mitte else [])]
        if any(_enthaelt(w, s) for w in woerter for s in staemme) or any(
                _gebeugt(wort, w) for w in woerter) or _getrennt(wort, woerter):
            return 1
    return int(bool(stelle) and wort in _SINN and bool(re.search(_SINN[wort], falten(stelle))))


_TAG = re.compile(
    r"\b\d{1,2}\. ?(?:\d{1,2}\. ?(?:\d{2,4})?|(?:jan|feb|mär|mar|apr|mai|jun|jul|aug|sep|okt|nov|"
    r"dez)\w*)|\b\d{4}-\d{2}-\d{2}\b|"
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2}\b|"
    r"\b\d{1,2}(?:st|nd|rd|th)? (?:january|february|march|april|may|june|july|august|september|"
    r"october|november|december)\b|\bwerktag|\b(?:monats|jahres|quartals|wochen)(?:ende|anfang)|"
    r"\bende des (?:monats|jahres)|\b(?:mon|diens|donners|frei|sams|sonn)tag|\bmittwoch|"
    r"\b(?:mon|tues|wednes|thurs|fri|satur|sun)day|\b\w{1,20} (?:tagen?|days?|wochen?|weeks?|"
    r"monaten?|months?)\b", re.IGNORECASE)
_GELD = re.compile(r"(?:€|EUR|\$|£)\s?\d|\d\s?(?:€|EUR\b|Euro\b|\$|£|CHF\b)", re.IGNORECASE)
_ZAHLWOERTER = ("zwei|drei|vier|fuenf|fünf|sechs|sieben|acht|neun|zehn|elf|zwoelf|zwölf|zwanzig|"
                "two|three|four|five|six|seven|eight|nine|ten|twelve|twenty")
_ZAHLWORT = re.compile(rf"\d|\b(?:{_ZAHLWOERTER})\b", re.IGNORECASE)
#: "§ 3 Kaution", "3. Kündigung", "## 2.1 Miete": Diese Zahl zaehlt nur die Abschnitte. Anders ist
#: es bei "12 Eier" (20.4.1).
_ABSCHNITT = re.compile(r"^[^\w§]*(?:§+\s*\d{1,3}[a-z]?|\d{1,3}(?:\.\d{1,3})+\.?|\d{1,"
                        r"3}[.)])\s+(?=[A-ZÄÖÜ])")
#: "Wie groß ist die Wohnung?" -- "74 m² groß". "Wie lange ist die Frist?" -- "drei Monate".
_MASSE = {w: re.compile(muster) for worte, muster in (
    ("gross", r"\bgross\b|\bm2\b|\bqm\b|\bquadratm|\bcm\b|\bhektar|\bgroesse"),
    ("lang lange long",
     r"\b(?:tage?n?|wochen?|monate?n?|jahre?n?|minuten?|stunden?|std|min|uhr)\b|"
     r"\b(?:day|week|month|year|hour|minute)s?\b"),
    ("alt old", r"\bjahre?\b|\bgeb|\byears?\b"),
    ("weit far", r"\bkm\b|\bkilometer|\bmeter|\bmiles?\b"),
    ("schwer", r"\bkg\b|\bgramm\b|\btonnen?\b|\bkilo"),
    ("oft often", r"\bmal\b|\bjede[nrs]?\b|\btaeglich|\bwoechentlich|\bmonatlich|\btimes\b"),
) for w in worte.split()}


def _gefragtes_mass(frage: str) -> re.Pattern[str] | None:
    """Woran die Antwort zu erkennen ist: bei "wie groß" ein Mass, bei "wie viele Zimmer" die Zahl
    davor."""
    from aquaticy.standard import falten

    t = falten(frage)
    if treffer := re.search(r"\b(?:wie\s*vielen?|how\s+many)\s+(\w{3,})", t):
        stamm = re.escape(treffer[1][:max(3, len(treffer[1]) - 2)])
        return re.compile(rf"(?:\d|{_ZAHLWOERTER})\s+(?:\w+\s+)?{stamm}")
    treffer = re.search(r"\b(?:wie|how)\s+(\w+)", t)
    return _MASSE.get(treffer[1]) if treffer else None


def frageart(frage: str) -> str:
    """Wonach ist gefragt? "datum", "betrag", "zahl" oder leer."""
    from aquaticy.schreiber import ist_zahlfrage
    from aquaticy.standard import falten

    t = falten(frage)
    if re.search(r"\b(?:wann|when|datum|date)\b|\bwelche[mnrs]?\s+tag\b", t):
        return "datum"
    if re.search(r"\bwie\s*vielen?\b|\bhow\s+many\b", t):
        return "zahl"
    if re.search(r"\bwie\s+(?:hoch|teuer)\b|\bkoste[tn]?\b|\b(?:be)?zahlen\b|\bpreis\b|\bbetrag\b|"
                 r"\bwie\s*viel\s+(?:euro|geld|ist|sind|betraegt|muss|zahle)\b|\bhow\s+much\b|"
                 r"\bcosts?\b", t):
        return "betrag"
    return "zahl" if ist_zahlfrage(t) else ""


def _passt_zur_art(einheit: str, art: str) -> bool:
    """Steht in dieser Stelle, wonach gefragt ist: ein Datum, ein Betrag, eine Zahl?"""
    muster = {"datum": _TAG, "betrag": _GELD, "zahl": _ZAHLWORT}[art]
    return bool(muster.search(_ABSCHNITT.sub("", einheit[:2000])))


def kernangaben(datei: Datei, art: str) -> list[str]:
    """ "Wie hoch ist die Rechnung?", "Wann war das?": die Stellen mit dem Betrag oder Datum."""
    muster = _TAG if art == "datum" else _GELD
    stellen = [e for e in _einheiten(datei) if muster.search(_ABSCHNITT.sub("", e))]
    if art == "betrag":
        from aquaticy.standard import falten

        for wort in (r"rechnungsbetrag|gesamtbetrag|endbetrag|zahlbetrag|zu zahlen|amount due|"
                     r"total due",
                     r"gesamt|summe(?! netto)|total|brutto", r"betrag|preis|amount"):
            besser = [e for e in stellen if re.search(wort, falten(e))]
            if besser:
                return besser[:3]
    return stellen[:4]


def klar(text: str) -> str:
    """Text aus einer Datei fuer die Antwort: Es wird kein Link daraus und nichts fett."""
    return " ".join(text.split()).replace("](", "] (").replace("*", "∗")


def funktionen(datei: Datei) -> list[str]:
    """Die Namen der Funktionen und Klassen in einem Programm."""
    return list(dict.fromkeys(
        f"{art}{' '.join(name.split())}" for art, name in ((
            "class " if t[1] == "class" else "", t[2]) for t in re.finditer(
            r"^[ \t]*(?:export\s+|async\s+|public\s+|static\s+)*(def|class|function|func|fn)\s+"
            r"([\w$]{1,80}(?:[ \t]*\([^()\n]{0,200}\))?)", datei.text, re.MULTILINE))))[:60]


def fliesstext(datei: Datei, auch_txt: bool = False) -> str:
    """Eine PDF oder Mail bricht Zeilen am Rand um: Hier werden daraus wieder Absaetze.

    Args:
        auch_txt: Zum Lesen in Saetzen auch eine Textdatei (20.4.1). Zum Zaehlen und Sortieren
            bleibt dort jede Zeile, wie sie ist.
    """
    from aquaticy.dokumente import ohne_umbruch

    if datei.endung in ("pdf", "eml"):
        return ohne_umbruch(datei.text, pdf=True)
    return ohne_umbruch(datei.text) if auch_txt and datei.endung in ("txt", "") else datei.text


def zeilenweise(datei: Datei) -> bool:
    """Tabellen und Programme: Hier zaehlt die Zeile, nicht der Satz."""
    return datei.endung in _TABELLEN or _ist_code(datei)


def _einheiten(datei: Datei) -> list[str]:
    """Zeilen einer Tabelle oder eines Programms, sonst Saetze."""
    if zeilenweise(datei):
        return [z.rstrip() for z in datei.text.splitlines() if z.strip()]
    from aquaticy.schreiber import _SATZ_ENDE, _zusammen

    einheiten: list[str] = []
    for zeile in fliesstext(datei, auch_txt=True).split("\n"):
        davor = einheiten[-1] if einheiten else ""
        saetze = [s.strip() for s in _zusammen(_SATZ_ENDE.split(zeile.strip())) if s.strip()]
        # Formulare: "Kaltmiete:" steht allein, der Betrag in der naechsten Zeile. Unter
        # "Zutaten:" steht eine Liste, die bleibt fuer sich (:func:`_mit_folge`).
        if (davor.endswith(":") and max(len(davor), len(zeile)) < 60 and len(saetze) == 1
                and not _PUNKT.match(zeile)):
            einheiten[-1] += " " + saetze[0]
        else:
            einheiten += saetze
    return einheiten


def suchen(datei: Datei, worte: list[str], anzahl: int = 5, mindestens: int = 1,
           art: str = "", frage: str = "", locker: bool = False) -> list[str]:
    """Die Stellen, die am besten zu den *worten* passen, in der Reihenfolge der Datei.

    Args:
        mindestens: So viele der Worte muss eine Stelle enthalten.
        art: Gefragt ist ein Datum, ein Betrag oder eine Zahl (:func:`frageart`). Solche Stellen
            gehen vor.
        frage: Die ganze Frage. "Wie groß ...?" sucht auch nach einem Mass.
        locker: Die Frage meint sicher diese Datei. Dann zaehlen notfalls Teile eines Wortes.
    """
    from aquaticy.schreiber import _LAERM
    from aquaticy.standard import falten

    alle, mass = _einheiten(datei), _gefragtes_mass(frage)
    gefaltet = [falten(e[:2000]) for e in alle]
    mengen = [set(re.findall(r"[^\W_]+", g)) for g in gefaltet]

    def passt(grad: Callable[[str, int], int]) -> list[tuple[int, list[int]]]:
        fund = [(nr, [grad(w, nr) for w in worte]) for nr in range(len(alle)) if len(alle[nr]) > 1]
        return [(nr, g) for nr, g in fund if sum(map(bool, g)) >= max(1, mindestens)]

    treffer = passt(lambda w, nr: _steckt(w, mengen[nr], gefaltet[nr]))
    if not treffer and locker:
        treffer = passt(lambda w, nr: _verwandt(w, mengen[nr]))
    # "Was kostet der Eintritt?" meint den Eintritt. Steht er irgendwo, zaehlt nicht jeder Preis.
    eigen = [i for i, w in enumerate(worte) if w not in _SINN and w not in _DATEIART]
    if echte := [t for t in treffer if any(t[1][i] for i in eigen)]:
        treffer = echte
    if art and (mit := [t for t in treffer if _passt_zur_art(alle[t[0]], art)]) and (
            max(sum(g) for _, g in mit) >= max(sum(g) for _, g in treffer) - 1):
        treffer = mit
    if not treffer:
        return []
    # Seltene Woerter zaehlen mehr. Kurze sind oft Namen: "Was hat Max in Mathe?"
    wert = [(1 + 2 / max(1, sum(1 for _, g in treffer if g[i])))
            * (0.5 if len(w) < 4 and not w.isdigit() else 1) for i, w in enumerate(worte)]
    bewertet = sorted((-sum(grad / 2 * wert[i] for i, grad in enumerate(g))
                       - 1.5 * bool(mass and mass.search(gefaltet[nr]))
                       + bool(_LAERM.search(alle[nr][:2000])), nr) for nr, g in treffer)
    wahl = [nr for punkte, nr in bewertet if punkte <= bewertet[0][0] * 0.75][:anzahl]
    if zeilenweise(datei):
        return [alle[nr] for nr in sorted(wahl)]
    if mass and not any(mass.search(gefaltet[nr]) for nr in wahl):
        # "Vermietet wird die Wohnung im 2. Stock. Sie ist 74 m² groß."
        wahl += [nr for nr in range(wahl[0] + 1, min(len(alle), wahl[0] + 4))
                 if mass.search(gefaltet[nr])][:1]
    return _mit_folge(alle, sorted(set(wahl)))


_PUNKT = re.compile(r"\s*(?:[-–•*▪]|\d{1,2}[.)])\s")


def _ist_kopf(alle: list[str], nr: int) -> bool:
    """ "§ 4 Kündigung", "Zutaten:", "Öffnungszeiten" -- die Antwort steht darunter."""
    text = alle[nr]
    if len(text) >= 70:
        return False
    if text.startswith("#") or text.endswith(":"):
        return True
    folgt = alle[nr + 1] if nr + 1 < len(alle) else ""
    if not folgt or not re.search(r"[^\W\d_)]$", text):
        return False
    if _ABSCHNITT.match(text):  # In "1. Milch, 2. Brot" ist nichts davon eine Ueberschrift.
        return text.lstrip()[0] == "§" or not _PUNKT.match(folgt)
    return (len(text.split()) <= 5 and text[0].isupper() and not _PUNKT.match(text)
            and folgt[-1] in ".!?")


def _mit_folge(einheiten: list[str], nummern: list[int]) -> list[str]:
    """Zu einer Ueberschrift gehoert, was darunter steht (20.4.1).

    "Was steht zur Kündigung drin?" zeigte vorher nur "§ 4 Kündigung", "Welche Zutaten?" nur
    "Zutaten:".
    """
    fertig: list[str] = []
    gezeigt: set[int] = set()
    for nr in nummern:
        if nr in gezeigt:
            continue
        gezeigt.add(nr)
        if not _ist_kopf(einheiten, nr):
            fertig.append(einheiten[nr])
            continue
        liste = nr + 1 < len(einheiten) and bool(_PUNKT.match(einheiten[nr + 1]))
        folge: list[str] = []
        for weiter in range(nr + 1, min(len(einheiten), nr + (16 if liste else 4))):
            text = einheiten[weiter]
            if _ist_kopf(einheiten, weiter) or liste != bool(_PUNKT.match(text)):
                break
            gezeigt.add(weiter)
            folge.append(_PUNKT.sub("", text, count=1) if liste else text)
        kopf = einheiten[nr].lstrip("# ").removesuffix(":")
        dazu = ", ".join(folge) if liste else re.sub(
            r"(?<![.!?,;:])\n", " · ", "\n".join(folge)).replace("\n", " ")
        fertig.append(f"{kopf}: {dazu}" if dazu else kopf)
    return fertig


# -- Umwandeln -------------------------------------------------------------------------------------

def _ist_code(datei: Datei) -> bool:
    from aquaticy.dateien import ist_programm

    return ist_programm(datei.name) or datei.endung in (
        "json", "xml", "yaml", "yml", "html", "htm", "css", "sql", "toml", "ini", "log")


def zaun(text: str, sprache: str = "") -> str:
    """Ein Code-Block, den nichts im Text beenden kann."""
    laengster = max((len(t) for t in re.findall(r"`{3,}", text)), default=2)
    striche = "`" * max(3, laengster + 1)
    return f"{striche}{sprache}\n{text}\n{striche}"


def reihen(datei: Datei) -> list[tuple[str, list[list[str]]]]:
    """Die Blaetter einer angehaengten Tabelle: Name und Reihen. Leer: Das ist keine Tabelle."""
    from aquaticy.office_schreiben import reihen_aus

    if datei.endung not in _TABELLEN:
        from aquaticy.bloecke import zerlegen

        tabelle = datei.endung == "json" or any(b.art == "tabelle" for b in zerlegen(datei.text))
        return reihen_aus(datei.text) if tabelle else []
    if datei.endung in ("csv", "tsv"):
        return reihen_aus(datei.text)
    # Aus Excel kommt je Zeile "Ada | 36", davor steht der Name des Blatts und der Umfang.
    alle = [z.split(" | ") for z in datei.text.splitlines() if z.strip()]
    zeilen = [z for z in alle if len(z) > 1] or alle
    return [("", zeilen)] if zeilen else []


def _als_json(blaetter: list[tuple[str, list[list[str]]]]) -> str:
    """Tabellen als JSON: je Zeile ein Objekt mit den Namen der Spalten. Werte bleiben Text."""
    fertig: dict[str, list[dict[str, str]]] = {}
    for nr, (name, zeilen) in enumerate(blaetter, 1):
        breite = max(map(len, zeilen))  # Eine Zeile darf laenger sein als die Kopfzeile.
        kopf = [zelle.strip() or f"Spalte {i}" for i, zelle in enumerate(
            [*zeilen[0], *[""] * (breite - len(zeilen[0]))], 1)]
        while len(set(kopf)) < len(kopf):  # Gleiche Namen ueberschrieben sich sonst.
            kopf = [k if k not in kopf[:i] else f"{k} {i + 1}" for i, k in enumerate(kopf)]
        fertig[name or f"Tabelle {nr}"] = [
            dict(zip(kopf, [*zeile, *[""] * (breite - len(zeile))], strict=True))
            for zeile in zeilen[1:]]
    if not fertig:
        return ""
    inhalt = next(iter(fertig.values())) if len(fertig) == 1 else fertig
    return json.dumps(inhalt, ensure_ascii=False, indent=2)


def _md_tabelle(blatt: list[list[str]]) -> str:
    breite = max(len(r) for r in blatt)
    zeilen = ["| " + " | ".join(" ".join(z.replace("|", "\\|").split()) for z in
                                [*r, *[""] * (breite - len(r))]) + " |" for r in blatt]
    return "\n".join([zeilen[0], "|" + "---|" * breite, *zeilen[1:]])


#: In diese Formate wandelt Aquaticy ohne Sprachmodell um.
SELBST = frozenset({"pdf", "docx", "xlsx", "csv", "json", "md", "txt"})
_CODE = re.compile(r"^\s*(?:import|from|def|class|function|const|let|var|select|#!|<[a-z!])|"
                   r"[=(){};]",
                   re.IGNORECASE | re.MULTILINE)


def umgewandelt(datei: Datei, ende: str) -> str:
    """Der Text einer Datei so, dass ``dateien.erstellen`` ihn richtig setzt. Leer: geht nicht."""
    if ende == datei.endung:
        return datei.text
    if ende == "json":  # 20.4.1: Vorher stand die CSV unveraendert in der JSON-Datei.
        return _als_json(reihen(datei))
    if ende not in SELBST:  # "code.txt" darf main.py werden, eine Einkaufsliste nicht.
        return datei.text if datei.endung in ("txt", "") and _CODE.search(datei.text) else ""
    if ende in ("csv", "xlsx"):
        blaetter = reihen(datei)
        if ende == "csv" and blaetter:
            return "\n".join(";".join(
                '"' + z.replace('"', '""') + '"' if re.search(r'[;"\n]', z) else z for z in reihe)
                for reihe in blaetter[0][1])
        return "\n\n".join((f"## {name}\n\n" if name else "") + _md_tabelle(blatt)
                           for name, blatt in blaetter)
    if ende in ("pdf", "docx", "md"):
        if datei.endung in _TABELLEN and (blaetter := reihen(datei)):
            return "\n\n".join((f"## {name}\n\n" if name else "") + _md_tabelle(blatt)
                               for name, blatt in blaetter)
        if _ist_code(datei):
            return zaun(datei.text, datei.endung)
        if datei.endung in ("pdf", "eml"):
            return "\n\n".join(fliesstext(datei).split("\n"))
    return datei.text


__all__ = ["Datei", "fliesstext", "frueher", "meint_datei", "nur_umwandeln", "ohne_inhalt",
           "reihen", "suchen", "suchworte", "trennen", "umgewandelt", "zaun", "zeilenweise"]


# -- Lesen -----------------------------------------------------------------------------------------
# Seit 20.4.0 hier statt in web.py: Dateien aus Aquaticy Drive nehmen denselben Weg.

#: So viel Text einer Datei kommt hoechstens ins Gespraech.
MAX_FILE_CHARS = 20_000


IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

_IMAGE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"), (b"BM", "image/bmp"),
)


def image_mime(data: bytes) -> str:
    """Die Bildart laut den ersten Bytes -- "" fuer alles, was kein Bild ist.

    Zaehlt statt der Angabe des Browsers: Die laesst sich beliebig faelschen
    (Fund 9.5.18: ein PNG mit "image/gif" wurde als .gif abgelegt).
    """
    head = bytes(data[:16])
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return next((mime for magie, mime in _IMAGE_MAGIC if head.startswith(magie)), "")


def looks_like_image(data: bytes) -> bool:
    """Beginnt *data* wirklich wie ein PNG, JPEG, GIF, WebP oder BMP?"""
    return bool(image_mime(data))


def kopf_gekuerzt(text: str, limit: int) -> str:
    """Der Hinweis im Kopf eines Anhangs, wenn nur sein Anfang ins Gespraech passt.

    20.2.4: Vorher fehlte er. Das Modell hielt die ersten 20.000 Zeichen fuer die ganze Datei
    und antwortete "steht nicht drin" oder zaehlte zu wenige Zeilen.
    """
    if len(text) <= limit:
        return ""
    return (f", gekürzt: nur die ersten {limit:,} von {len(text):,} Zeichen"
            .replace(",", ".").replace(".", ",", 1))


def datei_text(data: bytes) -> str | None:
    """Der Text einer hochgeladenen Datei -- `None`, wenn es keine Textdatei ist.

    20.2.4: auch UTF-16 (Windows-Editor, PowerShell) und Windows-1252. So speichert Excel in
    Deutschland eine CSV; mit einem Umlaut darin hiess es vorher "kein Text".
    """
    if data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        with contextlib.suppress(UnicodeDecodeError):
            text = data.decode("utf-8-sig").strip()
            # 20.2.5: Ein tar-Archiv aus Textdateien ist gueltiges UTF-8 -- voller Nullbytes.
            return None if "\0" in text else text
        steuer = sum(1 for b in data if b < 32 and b not in (9, 10, 12, 13, 27))
        if steuer or 127 in data:
            return None  # Bild, Archiv, Programm ...
    return zeichensatz.lesen(data, "text/plain").strip()


def safe_name(name: str) -> str:
    """Macht aus einem hochgeladenen Namen einen, der gefahrlos auf die Platte darf.

    Der Name kommt vom Browser und damit von aussen: "../../.ssh/authorized_keys"
    waere sonst ein gueltiger Ablageort.
    """
    # 20.2.5: NFC -- der Mac schickt "ü" als u und Punkte, daraus wurde "U_bersicht.pdf".
    name = Path(unicodedata.normalize("NFC", name).replace("\\", "/")).name
    cleaned = "".join(
        character if character.isalnum() or character in "-_. " else "_" for character in name
    ).strip(". ")
    # 20.2.5: Die Endung bleibt, auch wenn der Name zu lang ist. Ohne ".pdf" galt ein PDF als
    # "kein Text und kein bekanntes Bildformat".
    endung = Path(cleaned).suffix
    if len(cleaned) > 80 and 1 < len(endung) <= 12:
        return cleaned[:80 - len(endung)].rstrip(". ") + endung
    return cleaned[:80].rstrip(". ") or "datei"


def block(name: str, data: bytes, limit: int, bild: Callable[[], str]) -> str:
    """Eine Datei als Text fuer das Gespraech: "[PDF Rechnung.pdf]", darunter ihr Inhalt.

    Args:
        name: Schon durch ``safe_name``. Eine Klammer im Namen beendete sonst den Kopf zu frueh.
        bild: Beschreibt die Datei, wenn sie ein Bild ist. Returns: der ganze Text dafuer.
    """
    suffix = Path(name).suffix.lower()
    if suffix in IMAGE_TYPES:
        if not looks_like_image(data):
            return f"[Bild {name}: keine gültige Bilddatei – nicht angenommen]"
        return bild()

    if suffix == ".pdf":
        from aquaticy.fetch import pdf_lesen

        pdf = pdf_lesen(data)
        if pdf.passwort:
            return f"[PDF {name}: hat ein Passwort – ohne das Passwort nicht lesbar]"
        if not pdf.text:
            return (
                f"[PDF {name}: kein Text enthalten – vermutlich ein Scan. "
                "Gescannte Seiten kann Aquaticy AI nicht lesen.]"
            )
        head = f"[PDF {name}" + (f", Titel: {pdf.titel}" if pdf.titel else "")
        if pdf.gelesen < pdf.seiten:
            head += f", gelesen sind nur die ersten {pdf.gelesen} von {pdf.seiten} Seiten"
        return f"{head}{kopf_gekuerzt(pdf.text, limit)}]\n{pdf.text[:limit]}"

    # 20.3.0: Word, Excel, PowerPoint, OpenOffice, EPUB, RTF und E-Mails.
    from aquaticy import dokumente

    if dokumente.lesbar(name, data):
        try:
            dok = dokumente.oeffnen(name, data)
        except dokumente.NichtLesbar as exc:
            return f"[Anhang {name}: {exc}]"
        fakten = "\n".join(f"{k}: {w}" for k, w in dok.fakten[:8])
        inhalt = f"{fakten}\n\n{dok.text}".strip()
        rest = " (nur der Anfang)" if dok.gekuerzt else ""
        return f"[{dok.was} {name}{rest}{kopf_gekuerzt(inhalt, limit)}]\n{inhalt[:limit]}"

    text = datei_text(data)
    if text is None:
        return f"[Anhang {name}: kein Text und kein bekanntes Bildformat]"
    if not text:
        return f"[Anhang {name}: leer]"
    return f"[Datei {name}{kopf_gekuerzt(text, limit)}]\n{text[:limit]}"

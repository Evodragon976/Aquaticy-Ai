"""Aquaticy Max: antwortet ohne Sprachmodell -- mit mehr Faehigkeiten als Standard (1.1.0).

Max ist kein Sprachmodell und tut nicht so. Es kann mehr als Aquaticy Standard, weil es
*arbeitet*: Es liest, sucht, waehlt Saetze aus und fuellt Vorlagen. Frei formulieren kann es nicht.

* **Text bearbeiten:** eingefuegten Text zusammenfassen, kuerzen, in Stichpunkte fassen,
  Schluesselwoerter nennen.
* **Webseite zusammenfassen:** jede oeffentliche https-Adresse (netguard prueft jeden Schritt).
* **Im Netz recherchieren:** Suche, bis zu drei Seiten lesen, die tragenden Saetze mit Quellen.
* **Vorlagen:** Brief oder E-Mail (Kuendigung, Bewerbung, Beschwerde ...) mit Platzhaltern.
* **Vergleichen:** zwei Begriffe nebeneinander (Wikipedia), mit dem, was beide teilen.
* **Alles andere:** wie Aquaticy Standard (Rechnen, Wetter, Nachrichten, Wissen ...).

Sicherheit: Text aus dem Netz wird nur gezaehlt und zitiert, nie als Anweisung gelesen -- es
liest ja kein Modell mit. Aufgerufen wird nur ueber ``schreiber.seite_lesen`` und ``search``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import ContextVar
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from aquaticy import (
    anhang,
    kontext,
    ratgeber,
    schreiber,
    selbst,
    standard,
    texttools,
    wissensantwort,
    woche,
    zeit,
)

MODEL_ID = "aquaticy/max"
LABEL = "Aquaticy Max"

MAX_SEITEN = 3
#: Wer antwortet, und wie viel er liest (1.3.2): Standard und Max koennen dasselbe; Max liest mehr.
#: (Seiten je Recherche, Artikel in der Wochenuebersicht)
GRENZEN = {"Max": (3, 3), "Standard": (2, 2)}
_PROFIL: ContextVar[tuple[str, int, int]] = ContextVar("aquaticy_profil", default=("Max", 3, 3))
ZEIT_RECHERCHE = 18.0
MIN_TEXT = 150

def _hinweise() -> tuple[str, str]:
    """Max' ehrlicher Hinweis -- mit dem Satz von Standard dazu, wie man ein Sprachmodell nimmt."""
    de, en = standard.KEY_HINT, standard.KEY_HINT_EN
    i, j = de.find("Mit "), en.find(". ")
    weg_de = de[i:] if i != -1 else "*"
    weg_en = en[j + 2:] if j != -1 else "*"
    return (("\n\n*Ich bin Aquaticy Max und arbeite ohne Sprachmodell: Ich suche, lese, wähle "
             "Sätze aus und fülle Vorlagen. Frei formulieren oder erfinden kann ich nicht. ")
            + weg_de,
            ("\n\n*I am Aquaticy Max and work without a language model: I search, read, pick "
             "sentences and fill templates. I can't write freely or make things up. ") + weg_en)


HINWEIS, HINWEIS_EN = _hinweise()


def _name() -> str:
    return _PROFIL.get()[0]


def _seiten() -> int:
    return _PROFIL.get()[1]


def _artikel() -> int:
    return _PROFIL.get()[2]
WEB_MARKE = "Aus dem Netz zusammengestellt"
WEB_MARKE_EN = "Compiled from the web"

Suche = Callable[[str], list[Any]]
Seite = Callable[[str], tuple[str, str]]
#: Die Schranken des Werkzeugkastens (Messenger-Freigaben, Regeln eines Coworkers): (Name,
#: Argumente) -> darf das laufen? Ohne Angabe gilt keine Schranke (eigener Chat).
Erlaubt = Callable[[str, dict[str, Any]], bool]

_LINK = re.compile(r"https://[^\s)\]»“”\"<>]+")
_ANFUEHRUNG = re.compile(r"[„“\"](.+?)[“”\"]", re.DOTALL)

_KANN = re.compile(r"^(?:was|what)\s+(?:kannst|kann|can)\s+(?:du|ihr|max|aquaticy|you)\b"
                   r"|^(?:hilfe|help|faehigkeiten|capabilities)$|^was\s+beherrschst\s+du")
_SEITE_FRAGE = re.compile(r"zusammen|summar|tl;?dr|kurzfass|worum geht|was steht|stichpunkt|"
                          r"bullet|schluesselw|keywords|lies\b|lese\b|read\b|what does .* say|"
                          r"was sagt")
_TEXT_ART = (
    ("stichpunkte", re.compile(r"stichpunkt|aufzaehl|bullet|key points|stichwort")),
    ("woerter", re.compile(r"schluesselw|schlagw|keywords?|stichwoerter|wichtigsten woerter")),
    ("kuerzen", re.compile(r"\bkuerz|\bverkuerz|shorten|\bshorter|condense|kuerzer")),
    ("zusammen", re.compile(r"zusammen|summar|tl;?dr|kurzfass|wichtigste|kern")),
)
_RECHERCHE = (
    re.compile(r"^\s*(?:bitte\s+)?recherchier\w*\s+(?:mal\s+)?(?:(?:zu|zum|zur|ueber|über|nach|"
               r"mir|dazu)\s+)*(.{3,200})$", re.IGNORECASE),
    re.compile(r"^\s*such\w*\s+(?:mal\s+)?(?:im|in\s+dem)\s+(?:netz|internet|web)\s+"
               r"(?:(?:nach|zu|ueber|über)\s+)?(.{3,200})$", re.IGNORECASE),
    re.compile(r"^\s*(?:please\s+)?research\s+(.{3,200})$", re.IGNORECASE),
    re.compile(r"^\s*(?:search|look\s+up|google)\s+(?:the\s+)?(?:web|internet|online)\s+"
               r"(?:for\s+)?(.{3,200})$", re.IGNORECASE),
    re.compile(r"^\s*(?:search|look)\s+(?:for\s+)?(.{3,200}?)\s+(?:on\s+the\s+web|online)$",
               re.IGNORECASE),
)
_VERGLEICH = (
    re.compile(r"^\s*vergleich\w*\s+(?:mal\s+)?(.{2,80}?)\s+(?:mit|und|gegen|vs\.?)\s+(.{2,80})$",
               re.IGNORECASE),
    re.compile(r"^\s*(?:was\s+ist\s+)?(?:der\s+)?unterschied(?:e)?\s+zwischen\s+(.{2,"
               r"80}?)\s+und\s+(.{2,80})$", re.IGNORECASE),
    re.compile(r"^\s*compare\s+(.{2,80}?)\s+(?:with|and|to|vs\.?|versus)\s+(.{2,80})$",
               re.IGNORECASE),
    re.compile(r"^\s*(?:what(?:'s|\s+is)\s+the\s+)?difference\s+between\s+(.{2,80}?)\s+and\s+(.{2,"
               r"80})$", re.IGNORECASE),
)
_SCHREIB = re.compile(
    r"\b(?:schreib|verfass|erstell|entwirf|entwerf|formulier|setz\s+\w+\s+auf|mach\w*|plan|"
    r"gib\s+mir|ich\s+brauche|brauche|hast\s+du|write|draft|compose|create|make|give\s+me|"
    r"i\s+need)\w*\b")
#: kind -> (Muster in gefalteter Frage DE/EN)
_ARTEN = (
    ("urlaub", re.compile(r"urlaubsantrag|urlaub\w*\s+beantrag|e-?mail.*\burlaub\b|"
                          r"\burlaub\b.*e-?mail|vacation\s+request|time\s+off\s+request")),
    ("absage", re.compile(r"\babsage\b|absagen|decline\s+(?:an\s+)?invitation|rejection")),
    ("zusage", re.compile(r"\bzusage\b|zusagen|accept\s+(?:an\s+)?invitation")),
    ("termin", re.compile(r"terminverschiebung|termin\s+verschieb\w*|reschedul\w*")),
    ("protokoll", re.compile(r"protokoll|meeting\s+notes|minutes")),
    ("wochenplan", re.compile(r"wochenplan|weekly\s+(?:plan|schedule)")),
    ("tagesplan", re.compile(r"tagesplan|plane?\s+meinen\s+tag|daily\s+(?:plan|schedule)")),
    ("procontra", re.compile(r"pro\s*(?:und|/|&)\s*contra\s+(?:tabelle|vorlage)|"
                             r"pro-?\s*contra-?(?:tabelle|liste)|pros\s+and\s+cons\s+table")),
    ("kuendigung", re.compile(r"kuendigung|kuendige|resignation|cancel(?:lation)? letter")),
    ("bewerbung", re.compile(r"bewerbung|anschreiben|cover letter|job application")),
    ("beschwerde", re.compile(r"beschwerde|reklamation|complaint")),
    ("entschuldigung", re.compile(r"entschuldigung|apology|apologi[sz]e")),
    ("einladung", re.compile(r"einladung|invitation|invite")),
    ("dank", re.compile(r"dankesschreiben|dankschreiben|danksagung|thank[- ]you")),
    ("krank", re.compile(r"krankmeldung|krankschreibung|sick note")),
    ("glueckwunsch", re.compile(r"glueckwunsch|gratulation|congratulat")),
)


# -- Hilfen --------------------------------------------------------------------------

def _md(text: object) -> str:
    return str(text).replace("[", "(").replace("]", ")").replace("\n", " ").strip()


def _link(titel: str, url: str) -> str:
    """Ein Markdown-Link nur auf https-Adressen; Klammern in der Adresse werden kodiert."""
    sicher = kontext.md_url(url)
    if not sicher:
        return _md(titel)
    return f"[{_md(titel) or _md(urlsplit(url).hostname or '')}]({sicher})"


_EN_ANFANG = frozenset({"summarize", "summarise", "summary", "shorten", "condense", "research",
                        "compare", "draft", "write", "search", "look", "keywords", "bullet",
                        "what", "can", "how", "please",
                        # 20.2.5: "Create a weekly plan" bekam die deutsche Vorlage.
                        "create", "make", "compose", "give", "tell", "show", "explain", "list",
                        "remove", "replace", "convert", "translate", "why", "should", "could"})


def _englisch(frage: str) -> bool:
    """Englisch gefragt? Das erste Wort einer Anweisung ("Summarize", "Research") genuegt."""
    erstes = re.match(r"\s*([A-Za-z']+)", frage)
    if re.search(r"[äöüß]", frage, re.IGNORECASE):
        return False
    return bool(standard._klingt_englisch(frage)
                or (erstes and erstes.group(1).lower() in _EN_ANFANG))


def _fuss(englisch: bool) -> str:
    return ("\n\n*Sentences picked from the text, not written by a language model.*" if englisch
            else "\n\n*Sätze aus dem Text ausgewählt, ohne Sprachmodell geschrieben.*")


def hinweis_tauschen(text: str) -> str:
    """Standard haengt seinen Schluessel-Hinweis an: Bei Max steht stattdessen Max' Hinweis."""
    if _name() != "Max":
        return text  # Standard behaelt seinen eigenen Hinweis
    if text.endswith(standard.KEY_HINT):
        return text[:-len(standard.KEY_HINT)] + HINWEIS
    if text.endswith(standard.KEY_HINT_EN):
        return text[:-len(standard.KEY_HINT_EN)] + HINWEIS_EN
    return text


# -- Text bearbeiten -----------------------------------------------------------------

_ZAHLWORTE = {w: n for n, worte in enumerate((
    ("ein", "eine", "einem", "einen", "one", "a", "single"), ("zwei", "two"), ("drei", "three"),
    ("vier", "four"), ("fuenf", "five"), ("sechs", "six"), ("sieben", "seven"), ("acht", "eight"),
    ("neun", "nine"), ("zehn", "ten")), 1) for w in worte}
_SO_VIELE = re.compile(
    rf"\b(\d{{1,2}}|{'|'.join(_ZAHLWORTE)})\s+(?:(?:kurzen?|einfachen?|short|simple|main|"
    rf"wichtigsten?)\s+)?"
    r"(?:satz|saetzen?|sentences?|stichpunkte?n?|punkte?n?|bullet(?:\s+points?)?|bullets|"
    r"(?:key\s+)?points?)\b")


def _wie_viele(anweisung: str, sonst: int) -> int:
    """ "in zwei Sätzen", "3 Stichpunkte" (20.4.1). Vorher waren es immer gleich viele."""
    treffer = _SO_VIELE.search(anweisung)
    if not treffer:
        return sonst
    return max(1, min(15, _ZAHLWORTE.get(treffer[1], 0) or int(treffer[1])))


def _text_auftrag(frage: str, kern: str, englisch: bool) -> str:
    """"Fasse zusammen: <langer Text>" -- die Anweisung steht vor dem Text."""
    kopf, _, rest = frage.partition("\n")
    if len(rest.strip()) < MIN_TEXT:
        kopf, _, rest = frage.partition(":")
    text = rest.strip()
    if len(text) < MIN_TEXT or len(kopf) > 160:
        return ""
    anweisung = standard.falten(kopf)
    # Die Sprache der Anweisung zaehlt, nicht die des eingefuegten Textes.
    englisch = _englisch(kopf)
    art = next((name for name, muster in _TEXT_ART if muster.search(anweisung)), "")
    if not art:
        return ""
    saetze = schreiber.saetze(text, kurz=20)
    if art == "woerter":
        woerter = schreiber.schluesselwoerter(text, 8)
        if not woerter:
            return ""
        kopf_text = "**Keywords:** " if englisch else "**Schlüsselwörter:** "
        return kopf_text + ", ".join(woerter)
    if len(saetze) < 2:
        return ("The text has too few full sentences for me to pick from."
                if englisch else
                "Der Text hat zu wenige ganze Sätze, aus denen ich auswählen könnte.")
    if art == "stichpunkte":
        punkte = schreiber.stichpunkte(text, _wie_viele(anweisung, 5))
        return ("**Key points:**\n" if englisch else "**Stichpunkte:**\n") + "\n".join(
            f"- {_md(p)}" for p in punkte) + _fuss(englisch)
    if art == "kuerzen":
        anzahl = max(2, min(8, round(len(saetze) * 0.35)))
        kurz = " ".join(schreiber.kernsaetze(text, anzahl))
        return ("**Shortened:**\n\n" if englisch else "**Gekürzt:**\n\n") + kurz + _fuss(englisch)
    kurz = schreiber.zusammenfassung(text, _wie_viele(anweisung, 3))
    return ("**Summary:**\n\n" if englisch else "**Zusammenfassung:**\n\n") + kurz + _fuss(englisch)


# -- Angehaengte Dateien -------------------------------------------------------------

#: Was mit einer Datei nur ein Sprachmodell kann.
_BRAUCHT_MODELL = re.compile(
    r"\b(?:uebersetz|korrigier|verbesser|umschreib|schreib\s+\w+\s+um|formulier|erklaer|pruef|"
    r"bewert|debug|fix\b|beheb|fehler|translat|correct|proofread|improv|rewrit|explain|check|"
    r"review)\w*")


def _aus_datei(text: str) -> str:
    """Text aus einer Datei fuer die Antwort: Klammern bleiben, aber kein Link wird daraus."""
    return " ".join(text.split()).replace("](", "] (")


def _datei_hilfe(englisch: bool, gesucht: bool = False) -> str:
    """Was mit einer Datei geht. *gesucht*: Es war eine Frage, und nirgends stand etwas dazu."""
    if englisch:
        kopf = ("I find nothing about this, neither in the file nor on the web." if gesucht else
                "I can't do that with a file, because I'm not a language model. Another model "
                "from the model picker can.")
        return kopf + ("\n\nThis works with a file: “Summarize it”, “Key points”, “What does it "
                       "say about rent?”, “How many words?” and “Make that a PDF”.")
    kopf = ("Dazu finde ich nichts, weder in der Datei noch im Netz." if gesucht else
            "Das kann ich mit einer Datei nicht, denn ich bin kein Sprachmodell. Ein anderes "
            "Modell aus der Modell-Auswahl kann es.")
    return kopf + ("\n\nDas geht mit einer Datei: „Fasse sie zusammen“, „Stichpunkte“, „Was steht "
                   "darin zur Miete?“, „Wie viele Wörter?“ und „Mach daraus eine PDF“.")


def _datei_unlesbar(datei: anhang.Datei, englisch: bool) -> str:
    grund = datei.hinweis.rstrip(". ")
    if "." + datei.endung in anhang.IMAGE_TYPES:
        warum = grund.partition(" – ")[2]
        if englisch:
            return (f"I can't look at **{_md(datei.name)}**." + (
                " I need a vision model for that. Pick one under “Models and connections”."
                if "Vision-Modell" in warum else ""))
        return f"**{_md(datei.name)}** kann ich nicht ansehen." + (f" {_md(warum)}." * bool(warum))
    if englisch:
        return f"I can't read **{_md(datei.name)}**. There is no text in it that I can use."
    return f"**{_md(datei.name)}** kann ich nicht lesen" + (f": {_md(grund)}." if grund else ".")


def _datei_zeigen(datei: anhang.Datei, englisch: bool) -> str:
    """Was in einer Datei steht: kurze ganz, lange als Kurzfassung, Tabellen von oben."""
    name = _md(datei.name)
    if anhang.zeilenweise(datei):
        from aquaticy.dokumente import mal

        zeilen = datei.text.strip("\n").splitlines()
        rest = len(zeilen) - 15
        if englisch:
            kopf = f"**{name}** has {len(zeilen):,} line{'s' * (len(zeilen) != 1)}:"
            mehr = f"\n\n… and {rest:,} more." if rest > 0 else ""
        else:
            kopf = f"**{name}** hat {mal(len(zeilen), 'Zeile', 'Zeilen')}:"
            mehr = f"\n\n… und {mal(rest, 'weitere', 'weitere')}." if rest > 0 else ""
        return f"{kopf}\n\n{anhang.zaun(chr(10).join(z[:300] for z in zeilen[:15]))}{mehr}"
    text = anhang.fliesstext(datei, auch_txt=True).strip()
    kurz = schreiber.zusammenfassung(text, 4) if len(text) > 700 else ""
    if not kurz:
        absaetze = [_aus_datei(z) for z in text[:3000].splitlines() if z.strip()]
        kopf = f"**{name} says:**" if englisch else f"**Das steht in {name}:**"
        return kopf + "\n\n" + "\n\n".join(absaetze) + (" …" if len(text) > 3000 else "")
    woerter = ", ".join(schreiber.schluesselwoerter(text, 6))
    kopf = f"**{name} in short:**" if englisch else f"**Kurz gesagt steht in {name}:**"
    return (f"{kopf}\n\n{_aus_datei(kurz)}\n\n"
            + (f"**Keywords:** {woerter}" if englisch else f"**Schlüsselwörter:** {woerter}")
            + _fuss(englisch))


def _datei_auftrag(zeile: str, datei: anhang.Datei, englisch: bool) -> str:
    """"Fasse zusammen", "Wie viele Wörter?", "Sortiere" -- angewandt auf eine Datei."""
    text, kern = anhang.fliesstext(datei), standard.falten(zeile)
    if re.search(r"\b(?:wie\s*viele\s+(?:zeilen|seiten)|how\s+many\s+(?:lines|pages))\b|"
                 r"\b(?:seite|page)\s+\d+\b", kern):
        return _datei_umfang(datei, kern, englisch)
    if anhang.zeilenweise(datei):
        from aquaticy import tabellen

        ergebnis = tabellen.antwort(zeile, datei, englisch)
        if ergebnis or re.search(r"\bsortier\w*|\bsort\b", kern):
            return ergebnis
        namen = anhang.funktionen(datei) if re.search(
            r"\b(?:funktion\w*|functions?|klassen?|classes)\b", kern) else []
        if namen:
            kopf = (f"**{_md(datei.name)}** has {len(namen)} functions and "
                    f"classes:" if englisch else
                    f"Funktionen und Klassen in **{_md(datei.name)}**:")
            return f"{kopf}\n\n{anhang.zaun(chr(10).join(namen))}"
    # Zum Zaehlen stehen Absaetze wieder auseinander: Eine PDF hatte sonst immer nur einen.
    zaehlen = "\n\n".join(text.split("\n")) if text != datei.text else text
    ergebnis = texttools.bearbeiten(f"{zeile}\n{zaehlen}", kern, englisch)
    if ergebnis:
        return ergebnis if "```" in ergebnis else ergebnis.replace("](", "] (")
    if not any(muster.search(kern) for _, muster in _TEXT_ART):
        return ""
    text = anhang.fliesstext(datei, auch_txt=True)
    if anhang.zeilenweise(datei) or len(schreiber.saetze(text, kurz=20)) < 2:
        return _datei_zeigen(datei, englisch)
    auftrag = f"{zeile}\n{text.replace('](', '] (')}"
    return _text_auftrag(auftrag, "", englisch) or _datei_zeigen(datei, englisch)


def _datei_umfang(datei: anhang.Datei, kern: str, englisch: bool) -> str:
    """ "Wie viele Zeilen hat der Code?" Leere zaehlen mit, wie in jedem Editor (20.4.1)."""
    from aquaticy.dokumente import mal

    name = _md(datei.name)
    if re.search(r"\b(?:seite|page)\s+\d", kern):  # 20.4.1: Vorher suchte Aquaticy im Netz.
        return (f"I don't know where a page of **{name}** starts. I only get its text. Ask with a "
                "word from that page." if englisch else
                f"Wo in **{name}** eine Seite beginnt, weiß ich nicht. Ich bekomme nur den Text. "
                "Frag mit einem Wort, das dort steht.")
    if re.search(r"seiten|pages", kern):
        return (f"I don't know how many pages **{name}** has. I only get its text." if englisch else
                f"Wie viele Seiten **{name}** hat, weiß ich nicht. Ich bekomme nur den Text.")
    zahl = len(datei.text.strip("\n").splitlines())
    if englisch:
        return f"**{name}** has **{zahl:,}** line{'s' * (zahl != 1)}."
    return f"**{name}** hat **{mal(zahl, 'Zeile', 'Zeilen')}**."


def _von_wem(dateien: list[anhang.Datei], englisch: bool) -> str:
    """ "Von wem ist der Brief?": Der Absender steht oben, bei einer E-Mail hinter "Von:"."""
    teile = []
    for datei in dateien:
        zeilen = [z.strip() for z in datei.text.splitlines() if z.strip()]
        von = next((z for z in zeilen[:6] if z.startswith("Von: ")), "") if datei.endung == "eml" \
            else ""
        oben = [von.removeprefix("Von: ")] if von else [z for z in zeilen if len(z) < 120][:3]
        if not oben:
            continue
        kopf = (f"**{_md(datei.name)}** is from:" if von else f"**{_md(datei.name)}** starts "
                                                              f"with:") \
            if englisch else (f"**{_md(datei.name)}** ist von:" if von else
                              f"Oben in **{_md(datei.name)}** steht:")
        teile.append(kopf + "\n\n" + "\n".join(f"- {_aus_datei(z)}" for z in oben))
    return "\n\n".join(teile)


def _datei_stellen(datei: anhang.Datei, stellen: list[str], englisch: bool) -> str:
    kopf = (f"**{_md(datei.name)} says about this:**" if englisch else
            f"**Dazu steht in {_md(datei.name)}:**")
    if anhang.zeilenweise(datei):
        erste = datei.text.strip("\n").splitlines()[0]
        if datei.endung in ("csv", "tsv", "xlsx", "xlsm", "ods") and erste not in stellen:
            stellen = [erste, *stellen]
        return f"{kopf}\n\n{anhang.zaun(chr(10).join(z[:300] for z in stellen))}"
    return kopf + "\n" + "\n".join(
        f"- {_aus_datei(schreiber.kuerzen(s, 420))}" for s in stellen)


#: Eine Frage nach den eigenen Sachen. Zu einer Datei, die an der Nachricht haengt, sucht Aquaticy
#: damit nicht im Netz.
_EIGENE_FRAGE = re.compile(
    r"\b(?:muss|soll|sollte|brauche?|darf|bekomme|schulde|zahle|habe?)\s+(?:ich|wir|man)\b|"
    r"\b(?:do|must|should|may|can)\s+(?:i|we)\b|\bsind\s+es\b")


def _datei_antwort(frage: str, dateien: list[anhang.Datei], neu: bool, englisch: bool,
                   privat: bool = False) -> str:
    """Eine Antwort aus angehaengten Dateien (20.3.0) -- nichts davon geht ins Netz.

    Args:
        neu: Die Dateien haengen an dieser Nachricht. Sonst stammen sie aus einer frueheren.
        privat: Die Datei kommt aus Drive, und genau danach war gefragt. Steht nichts darin, sucht
            Aquaticy auch nicht im Netz weiter (20.4.1).
    """
    zeile = " ".join(frage.split())
    kern = standard.falten(zeile)
    meint = anhang.meint_datei(zeile, neu) or (
        neu and (not zeile or selbst.ohne_bezug(zeile, kern)))
    lesbar = [d for d in dateien if d.text.strip()][:5]
    if not lesbar:
        return "\n\n".join(_datei_unlesbar(d, englisch) for d in dateien[:5]) if (
            neu or meint) else ""

    def je_datei(teile: list[tuple[anhang.Datei, str]]) -> str:
        teile = [(d, t) for d, t in teile if t]
        gekuerzt = any(d.gekuerzt for d, _ in teile)
        text = teile[0][1] if len(lesbar) == 1 else "\n\n".join(
            t if _md(d.name) in t.split("\n", 1)[0] else f"**{_md(d.name)}**\n\n{t}"
            for d, t in teile)
        return text + ("" if not gekuerzt else "\n\nI only read the first part." if englisch
                       else "\n\nIch habe nur den ersten Teil gelesen.")

    if (neu or meint) and len(zeile) <= 160:
        teile = [(d, _datei_auftrag(zeile, d, englisch) if zeile else "") for d in lesbar]
        if any(t for _, t in teile):
            return je_datei(teile)
    namen = [d.name for d in lesbar] if neu or meint else []
    worte, art = anhang.suchworte(zeile, neu, namen), anhang.frageart(zeile)
    if (neu or meint) and re.search(
            r"^(?:und\s+)?von\s+wem\b|\babsender\w*\b|\bfrom\s+whom\b|\bwho\s+(?:sent|wrote)\b|"
            r"\bwho\s+is\b.*\bfrom\b|\bwer\s+hat\b.*\bge(?:schrieben|schickt)\b", kern):
        return _von_wem(lesbar, englisch)
    if (neu or meint) and len(lesbar) > 1 and re.search(
            r"\bvergleich\w*|\bunterschied\w*|\bcompare\b|\bdifferences?\b", kern):
        satz = ("I can't compare them myself, I am not a language model. Here is what they say:"
                if englisch else "Vergleichen kann ich sie nicht selbst, denn ich bin kein "
                                 "Sprachmodell. Das steht in den Dateien:")
        return satz + "\n\n" + je_datei([(d, _datei_zeigen(d, englisch)) for d in lesbar])
    if worte and not (neu and _BRAUCHT_MODELL.search(kern)):
        # Ohne "in der Datei" muss mehr passen: Sonst galt jede neue Frage der alten Datei.
        noetig = 1 if meint else (len(worte) + 1) // 2 if neu else len(worte)
        gefunden = [(d, anhang.suchen(d, worte, mindestens=noetig, art=art, frage=zeile,
                                      locker=neu or meint)) for d in lesbar]
        if any(s for _, s in gefunden):
            return je_datei([(d, _datei_stellen(d, s, englisch) if s else "")
                             for d, s in gefunden])
    if (neu or meint) and _BRAUCHT_MODELL.search(kern):
        return _datei_hilfe(englisch)
    if (meint or neu) and not worte:
        if art in ("betrag", "datum"):  # "Wie hoch ist die Rechnung?"
            stellen = [(d, anhang.kernangaben(d, art)) for d in lesbar]
            if any(s for _, s in stellen):
                return je_datei([(d, _datei_stellen(d, s, englisch) if s else "")
                                 for d, s in stellen])
        return je_datei([(d, _datei_zeigen(d, englisch)) for d in lesbar])
    # "Was muss ich kaufen?" zu einem Einkaufszettel: Das weiss das Netz nicht (20.4.1).
    if meint or privat or (neu and _EIGENE_FRAGE.search(kern)):
        kurz = [d for d in lesbar if not anhang.zeilenweise(d) and len(d.text) <= 600
                and len(d.text.splitlines()) <= 15] if neu and not privat else []
        if kurz and len(kurz) == len(lesbar):
            satz = ("I find nothing about this in the file." if englisch else
                    "Dazu finde ich in der Datei nichts.")
            return satz + "\n\n" + je_datei([(d, _datei_zeigen(d, englisch)) for d in kurz])
        gesucht = " ".join([w for w in re.findall(r"[^\W_]+", zeile)
                            if standard.falten(w) in worte][:6])
        return (f"I find nothing about “{_md(gesucht)}” in the file." if englisch else
                f"Zu „{_md(gesucht)}“ finde ich in der Datei nichts.")
    return ""


# -- Webseite ------------------------------------------------------------------------

#: Was nie an eine Suchmaschine geht: Kontaktdaten und Kontonummern.
#: 20.2.3: "(?<![\w.+-])" -- die Mail-Suche beginnt nur am Wortanfang. Vorher pruefte sie bei
#: einem langen Wort ohne "@" jede Stelle bis zum Ende (80.000 Zeichen: 16 Sekunden). Sie findet
#: dieselben Texte wie vorher.
_PRIVAT = re.compile(
    r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+|"
    r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,4})?\b|"
    r"(?<!\d)(?:\+|00)?\d[\d\s/().-]{8,}\d(?!\d)|\b(?:\d[ -]?){13,19}\b|"
    r"\b(?:passwort|password|kennwort|pin|tan)\s*(?::|=|ist|is)\s*\S+", re.IGNORECASE)
#: Eine Frage oder ein Auftrag -- nicht bloss eine Aussage ueber die eigene Person.
_FRAGEND = re.compile(
    r"^(?:wie|was|warum|wieso|weshalb|wer|wo|wann|welche\w*|wozu|woher|wohin|wieviel\w*|kann|"
    r"kannst|gibt|ist|sind|hat|haben|wird|werden|muss|darf|soll|sollte|erklaer\w*|nenn\w*|"
    r"zeig\w*|sag\w*|beschreib\w*|find\w*|such\w*|erzaehl\w*|how|what|why|who|where|when|"
    r"which|can|could|does|do|is|are|explain|tell|show|list|describe|name)\b")
_PERSOENLICH = re.compile(
    r"\b(?:ich\s+(?:bin|heisse|wohne|lebe|arbeite|habe|hatte|komme|mag|liebe|hasse|fuehle|"
    r"brauche)|mein\s+name|meine\s+(?:adresse|nummer|telefon\w*|mail|konto\w*)|i\s+(?:am|live|"
    r"work|have|feel)|my\s+(?:name|address|phone|number|email|account))\b")


def _suchfrage(frage: str) -> str:
    """Der Teil der Eingabe, der an eine Suchmaschine darf -- oder "".

    Nur Fragen und Auftraege gehen hinaus, nie eine Aussage ueber die eigene Person. Steht eine
    Frage nach einer solchen Aussage ("Ich bin neu hier, wie ... ?"), geht nur die Frage.
    """
    if _PRIVAT.search(frage) or wissensantwort.EIGENES.search(standard.falten(frage)):
        return ""
    # "(?<!\s)": Leerraum nur an seinem Anfang pruefen, sonst dauern 100.000 Leerzeichen Minuten.
    teile = [t.strip() for t in re.split(r"(?<=[.!;:,])\s+|(?<!\s)\s+[-–—]\s+", frage)
             if t.strip()]
    for index, teil in enumerate(teile):
        gefaltet = standard.falten(teil)
        if _FRAGEND.match(gefaltet) and not _PERSOENLICH.search(gefaltet):
            rest = " ".join(teile[index:])
            return "" if _PERSOENLICH.search(standard.falten(rest)) else rest
    return ""


def _privat(englisch: bool) -> str:
    return ("That looks like private data (an e-mail address, phone or account number, or a "
            "password). I don't send that to a search engine." if englisch else
            "Das sieht nach privaten Angaben aus (E-Mail, Telefon- oder Kontonummer, Passwort). "
            "Das schicke ich nicht an eine Suchmaschine.")


def _gesperrt(englisch: bool) -> str:
    return ("I'm not allowed to read web pages or search the web in this chat."
            if englisch else
            "Das darf ich in diesem Chat nicht: Webseiten lesen und im Netz suchen sind gesperrt.")


def _seite_auftrag(frage: str, kern: str, englisch: bool, seite: Seite | None,
                   erlaubt: Erlaubt | None = None) -> str:
    """"Fasse https://... zusammen" -- jede oeffentliche https-Adresse, netguard prueft sie."""
    treffer = _LINK.search(frage)
    if not treffer or not _SEITE_FRAGE.search(kern):
        return ""
    from aquaticy import nachrichten

    link = treffer.group(0).rstrip(".,;:!?")
    if nachrichten.quelle_zu_link(link):
        return ""  # Meldungen der festen Quellen liest Standard (feste Hosts, keine Weiterleitung)
    if erlaubt is not None and not erlaubt("fetch_page", {"url": link}):
        return _gesperrt(englisch)
    lesen = seite or (lambda url: schreiber.seite_lesen(url))
    titel, text = lesen(link)
    if len(text) < 200:
        return ("I couldn't load that page. It may be blocked, private or too large."
                if englisch else
                "Die Seite konnte ich nicht laden. Sie ist vielleicht gesperrt, privat oder zu "
                "groß.")
    ohne_link = _LINK.sub(" ", frage)
    stichpunkte = bool(re.search(r"stichpunkt|bullet|key points", kern))
    frage_text = ohne_link if "?" in ohne_link else ""
    kopf = f"**{_link(titel or link, link)}**\n\n"
    if stichpunkte:
        inhalt = "\n".join(f"- {_md(p)}" for p in schreiber.stichpunkte(text, 5, frage_text))
    else:
        inhalt = schreiber.zusammenfassung(text, 4, frage_text)
    if not inhalt:
        return ("The page has no text I can pick sentences from."
                if englisch else "Auf der Seite steht kein Text, aus dem ich auswählen kann.")
    woerter = ", ".join(schreiber.schluesselwoerter(text, 6))
    zeile = (f"\n\n**Keywords:** {woerter}" if englisch else f"\n\n**Schlüsselwörter:** {woerter}"
             ) if woerter else ""
    quelle = (f"\n\nSource: {_link(urlsplit(link).hostname or link, link)}" if englisch
              else f"\n\nQuelle: {_link(urlsplit(link).hostname or link, link)}")
    return kopf + inhalt + zeile + quelle + _fuss(englisch)


# -- Recherche -----------------------------------------------------------------------

def _suche_standard(sprache: str) -> Suche:
    def suchen(frage: str) -> list[Any]:
        from aquaticy.search import SearchError, search_web

        try:
            return list(search_web(frage, count=10, country="de" if sprache == "de" else "us",
                                   lang=sprache))
        except SearchError:
            return []

    return suchen


def _recherche_thema(frage: str) -> str:
    for muster in _RECHERCHE:
        treffer = muster.match(frage.strip())
        if treffer:
            return " ".join(treffer.group(1).split()).strip(" ?!.")
    return ""


def _feld(t: Any, name: str) -> str:
    return str(getattr(t, name, "") or (t.get(name) if isinstance(t, dict) else "") or "")


def _eindeutig(treffer: list[Any], wieviele: int, ueberspringen: set[str]) -> list[Any]:
    """Treffer mit https und je Host nur einer; schon gezeigte Hosts bleiben draussen."""
    wahl: list[Any] = []
    gesehen: set[str] = set(ueberspringen)
    for t in treffer:
        url = _feld(t, "url")
        host = (urlsplit(url).hostname or "").lower() if url.startswith("https://") else ""
        if host and host not in gesehen:
            gesehen.add(host)
            wahl.append(t)
        if len(wahl) >= wieviele:
            break
    return wahl


def _lesen_parallel(wahl: list[Any], seite: Seite | None,
                    erlaubt: Erlaubt | None) -> dict[int, tuple[str, str]]:
    """Die Seiten der Treffer gleichzeitig lesen -- hoechstens ZEIT_RECHERCHE Sekunden."""
    echt_lesen = seite or (lambda url: schreiber.seite_lesen(url))

    def lesen(url: str) -> tuple[str, str]:
        if erlaubt is not None and not erlaubt("fetch_page", {"url": url}):
            return "", ""
        return echt_lesen(url)

    ergebnisse: dict[int, tuple[str, str]] = {}
    pool = ThreadPoolExecutor(max_workers=max(1, len(wahl)))
    try:
        arbeit = {pool.submit(lesen, _feld(t, "url")): i for i, t in enumerate(wahl)}
        try:
            for fertig in as_completed(arbeit, timeout=ZEIT_RECHERCHE):
                try:
                    ergebnisse[arbeit[fertig]] = fertig.result()
                except Exception:
                    continue
        except TimeoutError:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return ergebnisse


def _recherche(thema: str, englisch: bool, suche: Suche | None, seite: Seite | None,
               erlaubt: Erlaubt | None = None, ueberspringen: set[str] | None = None,
               weiter: bool = False) -> str:
    sprache = "en" if englisch else "de"
    if _PRIVAT.search(thema):
        return _privat(englisch)
    if erlaubt is not None and not erlaubt("web_search", {"query": thema}):
        return _gesperrt(englisch)
    treffer = (suche or _suche_standard(sprache))(thema)
    wahl = _eindeutig(treffer, _seiten(), ueberspringen or set())
    if not wahl:
        if weiter:
            return ("I have no further sources for this right now." if englisch
                    else "Weitere Quellen dazu habe ich gerade nicht.")
        return (f"I found nothing online for “{_md(thema)}” right now. Try other words."
                if englisch else
                f"Zu „{_md(thema)}“ habe ich im Netz gerade nichts gefunden. Probier andere "
                "Wörter.")
    gelesen_roh = _lesen_parallel(wahl, seite, erlaubt)
    ergebnisse: dict[int, tuple[str, list[str]]] = {}
    for i, (titel, text) in gelesen_roh.items():
        ergebnisse[i] = (titel, schreiber.kernsaetze(text, 2, frage=thema, max_zeichen=420)
                         if text else [])
    zeilen: list[str] = []
    gelesen = 0
    for i, t in enumerate(wahl):
        titel, saetze = ergebnisse.get(i, ("", []))
        url = _feld(t, "url")
        name = _feld(t, "title") or titel or url
        if saetze:
            gelesen += 1
            inhalt = " ".join(saetze)
        else:
            snippet = _feld(t, "snippet")
            inhalt = (schreiber.kuerzen(snippet, 300) + (" *(only the search snippet)*" if englisch
                                                          else " *(nur der Suchtext)*")
                      if snippet else "")
        host = urlsplit(url).hostname or ""
        zeilen.append(f"- **{_link(name, url)}** ({_md(host)})" + (f"\n  {_md(inhalt)}" if inhalt
                                                                     else ""))
    if englisch:
        wort = "More on" if weiter else "Research on"
        kopf = f"**{wort} “{_md(thema)}”** – I read {gelesen} of {len(wahl)} pages:\n\n"
        fuss = ("\n\n*Sentences picked from the pages, not rewritten. Check important facts in the "
                "sources.*")
    else:
        wort = "Mehr zur Recherche zu" if weiter else "Recherche zu"
        kopf = f"**{wort} „{_md(thema)}“** – {gelesen} von {len(wahl)} Seiten gelesen:\n\n"
        fuss = ("\n\n*Sätze aus den Seiten ausgewählt, nicht umgeschrieben. Prüf wichtige "
                "Angaben in den Quellen.*")
    return kopf + "\n".join(zeilen) + fuss + "\n\n" + wissensantwort._angebot(englisch)


def _web_antwort(frage: str, englisch: bool, suche: Suche | None, seite: Seite | None,
                 erlaubt: Erlaubt | None, anzahl_seiten: int = 0, oeffentlich: bool = False) -> str:
    """Eine offene Frage aus dem Netz beantworten: suchen, lesen, die besten Saetze waehlen.

    Der beste Satz steht oben ("Kurz gesagt"), darunter die Saetze der anderen Quellen mit
    Link. Nichts wird umgeschrieben; ohne passenden Satz kommt "" (Max sagt es dann ehrlich).
    """
    sprache = "en" if englisch else "de"
    # ``oeffentlich``: Der Text stammt aus Wikipedia, nicht vom Nutzer -- er braucht den Filter
    # fuer Privates nicht (der haette die Aussage wegen "seine" verworfen).
    anfrage = " ".join((frage if oeffentlich else _suchfrage(frage)).split())[:200]
    if not anfrage:
        return ""
    frage = anfrage
    if erlaubt is not None and not erlaubt("web_search", {"query": anfrage}):
        return _gesperrt(englisch)
    treffer = (suche or _suche_standard(sprache))(anfrage)
    anzahl_seiten = anzahl_seiten or _seiten()
    wahl = _eindeutig(treffer, anzahl_seiten + 1, set())[:anzahl_seiten + 1]
    if not wahl:
        return ""
    gelesen = _lesen_parallel(wahl, seite, erlaubt)
    min_t = 2 if len(wissensantwort.suchwoerter(frage).split()) >= 3 else 1
    kandidaten: list[tuple[float, str, str, str]] = []  # (Punkte, Satz, Name, Adresse)
    for i, t in enumerate(wahl):
        titel, text = gelesen.get(i, ("", ""))
        url = _feld(t, "url")
        name = _feld(t, "title") or titel or (urlsplit(url).hostname or url)
        quellen = [text] if text else []
        # Faellt eine Seite weg, hilft der Suchtext -- er ist ebenfalls ein echter Satz.
        if not text and _feld(t, "snippet"):
            quellen = [_feld(t, "snippet").rstrip() + ("" if re.search(
                r"[.!?]$", _feld(t, "snippet").rstrip()) else ".")]
        for stueck in quellen:
            for punkte, satz in schreiber.antwortsaetze_bewertet(
                    stueck, frage, anzahl=1, min_treffer=min_t, titel=name):
                kandidaten.append((punkte, satz, name, url))
    if not kandidaten:
        return ""
    kandidaten.sort(key=lambda e: -e[0])
    beste = kandidaten[0]
    weitere = [k for k in kandidaten[1:] if k[3] != beste[3]][:2]
    teile = [("**In short:** " if englisch else "**Kurz gesagt:** ") + _md(beste[1])]
    zeilen = [f"- {_md(k[1])} ({_link(k[2], k[3])})" for k in [beste, *weitere]]
    teile.append(("**What the sources say:**\n" if englisch else "**Das sagen die Quellen:**\n")
                 + "\n".join(zeilen))
    marke = WEB_MARKE_EN if englisch else WEB_MARKE
    teile.append(f"*{marke}: " + ("the sentences stand like this on the pages, I only picked them. "
                                  "Check important facts in the sources.*" if englisch else
                                  "Die Sätze stehen so auf den Seiten, ich habe sie nur "
                                  "ausgewählt. Prüf wichtige Angaben in den Quellen.*"))
    teile.append(wissensantwort._angebot(englisch))
    return "\n\n".join(teile)


# -- Gegenpruefung ---------------------------------------------------------------------

_ZAHL_TOKEN = re.compile(r"\d+(?:[.,\s]\d{3})*(?:,\d+)?")


def _zahlen(text: str) -> set[str]:
    """Die Zahlen eines Textes, nur Ziffern ("384.400" und "384 400" sind dieselbe Zahl)."""
    gefunden = {re.sub(r"\D", "", t) for t in _ZAHL_TOKEN.findall(text)}
    return {z for z in gefunden if len(z) >= 3}


def _gegenpruefung(kern: str, verlauf: list[dict[str, Any]] | None, englisch: bool,
                   suche: Suche | None, seite: Seite | None, erlaubt: Erlaubt | None) -> str:
    """"Stimmt das?" nach einem Wikipedia-Artikel: Max sucht eine zweite Quelle im Netz (1.2.1).

    Max vergleicht die Zahlen der Antwort mit denen der gefundenen Saetze -- sonst nichts. Er
    sagt, ob eine Zahl auch dort steht; ob die Aussage im Ganzen stimmt, urteilt er nicht.
    """
    if not selbst.ist_pruefung(kern):
        return ""
    art, daten = kontext.letzte_art(verlauf)
    if art != "wissen":
        return ""
    absatz = str(daten.get("text", "")).strip().split("\n\n")[0]
    behauptung = re.sub(r"\*\*[^*]+:\*\*\s*", "", absatz).strip()[:240]
    titel = str(daten.get("titel", ""))
    if not behauptung or not titel:
        return ""
    woerter = schreiber.schluesselwoerter(behauptung, 6)
    netz = _web_antwort(" ".join([titel, *woerter]), englisch, suche, seite, erlaubt,
                        oeffentlich=True)
    zeilen = [z for z in netz.splitlines() if z.startswith("- ")]
    if not zeilen:
        return ""
    fremd = " ".join(zeilen)
    original = {re.sub(r"\D", "", t): t.strip() for t in _ZAHL_TOKEN.findall(behauptung)}
    mit = [original.get(z, z) for z in sorted(_zahlen(behauptung) & _zahlen(fremd))]
    ohne = bool(_zahlen(behauptung)) and not mit
    if englisch:
        kopf = "I looked for a second source on the web:"
        urteil = (f"The number {', '.join(mit)} also appears there." if mit else
                  "None of these sentences contains the same number – check it more closely."
                  if ohne else "I only compare numbers; whether the statement is right as a whole "
                  "is for you to judge.")
    else:
        kopf = "Ich habe im Netz eine zweite Quelle gesucht:"
        urteil = (f"Die Zahl {', '.join(mit)} steht auch dort." if mit else
                  "Keiner dieser Sätze nennt dieselbe Zahl – prüfe es genauer." if ohne else
                  "Ich vergleiche nur Zahlen; ob die Aussage im Ganzen stimmt, musst du "
                  "selbst beurteilen.")
    return f"{kopf}\n\n" + "\n".join(zeilen) + f"\n\n**{urteil}**"


# -- Vergleich -----------------------------------------------------------------------

_ICH_UND_ANDERE = {
    False: "**Ich** arbeite ohne Sprachmodell: Ich erkenne deine Frage mit festen Regeln und wähle "
           "Sätze aus offenen Quellen wie Wikipedia. Dienste wie ChatGPT schreiben mit einem "
           "Sprachmodell selbst neue Texte. Das kann ich nicht – dafür erfinde ich nichts und "
           "zeige meine Quellen.",
    True: "**I** work without a language model: I recognise your question with fixed rules and "
          "pick sentences from open sources like Wikipedia. Services like ChatGPT write new text "
          "with a language model. I can't do that – but I don't make things up and I show my "
          "sources."}


def _nur_artikel(text: str) -> str:
    """Eine Wissensantwort ohne Quellenzeile und Angebot -- nur, was im Artikel steht (20.2.4)."""
    absaetze = [z for z in text.split("\n\n")
                if z.strip() and not z.lstrip().startswith(("Quelle:", "Source:", "📖", "*Mö",
                                                             "*Want"))]
    return re.sub(r"\[([^\]]*)\]\([^)\s]*\)", r"\1", "\n\n".join(absaetze))


def _ohne_angebot(text: str) -> str:
    return re.sub(r"\n\n\*(?:Möchtest du mehr dazu|Want more on this)[^\n]*$", "", text.rstrip())


def _vergleich(a: str, b: str, englisch: bool, holen: Any) -> str:
    sprache = "en" if englisch else "de"
    ein = standard.wissen(a, holen, sprache)
    zwei = standard.wissen(b, holen, sprache)
    if not ein or not zwei or "gibt es mehrere" in ein + zwei or "several meanings" in ein + zwei:
        return ""
    # 20.2.4: Vorher zaehlten Quellenzeile und Angebot mit ("Bei beiden: Möchtest, Quelle, https").
    namen = {w.lower() for w in re.findall(r"\w+", f"{a} {b}")}
    wa = {w for w in schreiber.schluesselwoerter(_nur_artikel(ein), 12) if w.lower() not in namen}
    wb = {w for w in schreiber.schluesselwoerter(_nur_artikel(zwei), 12) if w.lower() not in namen}
    ein, zwei = _ohne_angebot(ein), _ohne_angebot(zwei)
    gemeinsam = sorted(wa & wb)
    nur_a = sorted(wa - wb)[:6]
    nur_b = sorted(wb - wa)[:6]
    kopf = (f"**{_md(a)} vs. {_md(b)}**\n\n" if englisch else f"**{_md(a)} und {_md(b)}**\n\n")
    text = f"{ein}\n\n{zwei}\n\n"
    if englisch:
        text += "**Side by side:**\n"
        text += f"- Only for {_md(a)}: {', '.join(nur_a) or '–'}\n"
        text += f"- Only for {_md(b)}: {', '.join(nur_b) or '–'}\n"
        text += f"- Both: {', '.join(gemeinsam) or '–'}"
    else:
        text += "**Nebeneinander:**\n"
        text += f"- Nur bei {_md(a)}: {', '.join(nur_a) or '–'}\n"
        text += f"- Nur bei {_md(b)}: {', '.join(nur_b) or '–'}\n"
        text += f"- Bei beiden: {', '.join(gemeinsam) or '–'}"
    fuss = ("\n\n*Compared by shared and distinct keywords from the two articles, without a "
            "language model.*" if englisch else
            "\n\n*Verglichen über gemeinsame und eigene Schlüsselwörter der zwei Artikel, ohne "
            "Sprachmodell.*")
    return kopf + text + fuss


# -- Vorlagen ------------------------------------------------------------------------

_DE: dict[str, tuple[str, str]] = {
    "kuendigung": ("Kündigung", (
        "{absender}\n[Straße, PLZ Ort]\n\n{empfaenger}\n[Straße, PLZ Ort]\n\n{ort},"
        " {datum}\n\nBetreff: Kündigung{kw}\n\n{anrede},\n\nhiermit kündige ich {gegenstand} "
        "fristgerecht zum [Datum], hilfsweise zum nächstmöglichen Zeitpunkt.\n\nBitte bestätigen "
        "Sie mir die Kündigung und das Ende der Laufzeit schriftlich.\n\nMit freundlichen "
        "Grüßen\n\n{absender_kurz}")),
    # 20.2.4: "Entschuldigung für die Schule" ist eine Krankmeldung, keine Bitte um Verzeihung.
    "schule": ("Entschuldigung für die Schule", (
        "{absender}\n\n{empfaenger}\n\n{ort}, {datum}\n\nBetreff: Entschuldigung\n\n{anrede},\n\n"
        "[Name des Kindes], Klasse [Klasse], konnte vom [Datum] bis zum [Datum] nicht am "
        "Unterricht teilnehmen. Grund: [zum Beispiel Krankheit].\n\nBitte entschuldigen Sie das "
        "Fehlen.\n\nMit freundlichen Grüßen\n\n{absender_kurz}")),
    "bewerbung": ("Bewerbung {was}", (
        "{absender}\n[Straße, PLZ Ort]\n[Telefon, E-Mail]\n\n{empfaenger}\n[Firma, Straße, PLZ Ort]"
        "\n\n{ort}, {datum}\n\nBewerbung {was}\n\n{anrede},\n\n"
        "mit großem Interesse habe ich Ihre Stellenanzeige gelesen und bewerbe mich {was}.\n\n"
        "[Was ich bisher gemacht habe: zwei bis drei Sätze zu Ausbildung oder Erfahrung.]\n\n"
        "[Warum die Stelle und die Firma zu mir passen.]\n\n"
        "Über eine Einladung zu einem Gespräch freue ich mich.\n\nMit freundlichen Grüßen\n\n"
        "{absender_kurz}\n\nAnlagen: Lebenslauf, Zeugnisse")),
    "beschwerde": ("Beschwerde", (
        "{absender}\n[Straße, PLZ Ort]\n\n{empfaenger}\n[Straße, PLZ Ort]\n\n{ort}, {datum}\n\n"
        "Betreff: Beschwerde\n\n{anrede},\n\n"
        "ich muss mich leider {was} beschweren.\n\n[Was ist passiert? Wann? Wo? Nenne "
        "Datum, Bestellnummer oder Vertragsnummer.]\n\n"
        "Ich bitte Sie, das Problem bis zum [Datum] zu lösen und mir kurz zu antworten.\n\n"
        "Mit freundlichen Grüßen\n\n{absender_kurz}")),
    "entschuldigung": ("Entschuldigung", (
        "{anrede},\n\nes tut mir leid {was}. [Sag in einem Satz, was passiert ist.]\n\n"
        "[Sag, was du daraus lernst oder wie du es wieder gutmachst.]\n\n"
        "Ich hoffe, du kannst mir verzeihen.\n\nViele Grüße\n{absender_kurz}")),
    "einladung": ("Einladung", (
        "{anrede},\n\nich lade dich herzlich {was} ein.\n\nWann: [Datum, Uhrzeit]\nWo: [Ort]\n"
        "Bitte gib mir bis zum [Datum] Bescheid, ob du kommst.\n\nIch freue mich auf dich!\n\n"
        "Viele Grüße\n{absender_kurz}")),
    "dank": ("Dankesschreiben", (
        "{anrede},\n\nvielen Dank {was}. [Sag in ein bis zwei Sätzen, was dir geholfen hat.]\n\n"
        "Ich weiß das sehr zu schätzen.\n\nViele Grüße\n{absender_kurz}")),
    "krank": ("Krankmeldung", (
        "{absender}\n\n{empfaenger}\n\n{ort}, {datum}\n\nBetreff: Krankmeldung\n\n{anrede},\n\n"
        "ich bin seit dem [Datum] krank und kann deshalb nicht zur Arbeit kommen. Die "
        "Krankschreibung reiche ich [nach / sofort] ein. Voraussichtlich bin ich bis [Datum] "
        "nicht da.\n\nMit freundlichen Grüßen\n\n{absender_kurz}")),
    "urlaub": ("Urlaubsantrag", (
        "Betreff: Urlaubsantrag {was}\n\n{anrede},\n\nich möchte gern Urlaub nehmen: vom "
        "[Datum] bis zum [Datum] ([Anzahl] Arbeitstage). Meine Aufgaben übergebe ich vorher an "
        "[Name].\n\nIst der Zeitraum für Sie in Ordnung? Über eine kurze Bestätigung freue ich "
        "mich.\n\nViele Grüße\n{absender_kurz}")),
    "absage": ("Absage {was}", (
        "{anrede},\n\nvielen Dank für die Einladung {was}. Leider kann ich nicht teilnehmen: "
        "[Grund in einem Satz].\n\nIch wünsche euch einen schönen Tag und hoffe, dass es beim "
        "nächsten Mal klappt.\n\nViele Grüße\n{absender_kurz}")),
    "zusage": ("Zusage {was}", (
        "{anrede},\n\nvielen Dank für die Einladung {was}. Ich komme sehr gern!\n\nBitte sag "
        "mir, ob ich etwas mitbringen soll.\n\nBis bald\n{absender_kurz}")),
    "termin": ("Terminverschiebung", (
        "Betreff: Terminverschiebung\n\n{anrede},\n\nleider kann ich unseren Termin am "
        "[Datum, Uhrzeit] nicht wahrnehmen: [Grund in einem Satz].\n\nHätten Sie am [Datum] "
        "oder [Datum] Zeit? Entschuldigen Sie bitte die Umstände.\n\nViele Grüße\n"
        "{absender_kurz}")),
    "protokoll": ("Besprechungsprotokoll", (
        "BESPRECHUNGSPROTOKOLL\n\nDatum: {datum}\nOrt: [Ort / online]\nTeilnehmende: [Namen]\n"
        "Protokoll: {absender_kurz}\n\n1. Themen\n   - [Thema 1]\n   - [Thema 2]\n\n"
        "2. Ergebnisse und Beschlüsse\n   - [Beschluss 1]\n\n3. Aufgaben\n   | Was | Wer | "
        "Bis wann |\n   |-----|-----|----------|\n   | [Aufgabe] | [Name] | [Datum] |\n\n"
        "4. Nächster Termin: [Datum, Uhrzeit]")),
    "wochenplan": ("Wochenplan", (
        "WOCHENPLAN ab {datum}\n\n| Tag | Vormittag | Nachmittag | Abend |\n|-----|-----------|"
        "------------|-------|\n| Montag | | | |\n| Dienstag | | | |\n| Mittwoch | | | |\n"
        "| Donnerstag | | | |\n| Freitag | | | |\n| Samstag | | | |\n| Sonntag | | | |\n\n"
        "Wichtigste drei Ziele der Woche:\n1. [Ziel]\n2. [Ziel]\n3. [Ziel]")),
    "tagesplan": ("Tagesplan", (
        "TAGESPLAN {datum}\n\n06:00–08:00  Aufstehen, Frühstück\n08:00–12:00  [Wichtigste "
        "Aufgabe]\n12:00–13:00  Mittagspause\n13:00–16:00  [Aufgaben / Termine]\n16:00–18:00  "
        "[Besorgungen, Sport]\n18:00–20:00  Abendessen, Zeit für mich\n20:00–22:00  [Ausklang]"
        "\n\nDrei Dinge, die heute fertig werden sollen:\n1. [ ]\n2. [ ]\n3. [ ]")),
    "procontra": ("Pro und Contra", (
        "PRO UND CONTRA: [Thema]\n\n| Pro | Contra |\n|-----|--------|\n| [Argument] | "
        "[Argument] |\n| [Argument] | [Argument] |\n| [Argument] | [Argument] |\n\n"
        "Wichtigstes Pro: [ ]\nWichtigstes Contra: [ ]\nMeine Entscheidung: [ ]")),
    "glueckwunsch": ("Glückwunsch", (
        "{anrede},\n\nherzlichen Glückwunsch {was}! [Ein persönlicher Satz dazu.]\n\n"
        "Für die Zukunft wünsche ich dir alles Gute.\n\nViele Grüße\n{absender_kurz}")),
}
_EN: dict[str, tuple[str, str]] = {
    "kuendigung": ("Resignation", (
        "{absender}\n[Street, ZIP City]\n\n{empfaenger}\n\n{datum}\n\nSubject: Resignation\n\n"
        "{anrede},\n\nI am writing to resign{kw}, effective [date], or the earliest "
        "possible date.\n\nPlease confirm receipt in writing.\n\nSincerely,\n{absender_kurz}")),
    # 20.2.4: "cancellation letter for my gym" bekam "I am writing to resign for my gym".
    "vertrag": ("Cancellation", (
        "{absender}\n[Street, ZIP City]\n\n{empfaenger}\n\n{datum}\n\nSubject: Cancellation{kw}\n\n"
        "{anrede},\n\nI am cancelling my contract{kw} with effect from [date], or the earliest "
        "possible date.\n\nPlease confirm the cancellation and the end date in writing.\n\n"
        "Sincerely,\n{absender_kurz}")),
    "krank": ("Sick note", (
        "Subject: Sick leave\n\n{anrede},\n\nI have been ill since [date] and can't come to "
        "work. I will send the doctor's note [now / by date]. I expect to be back on [date].\n\n"
        "Best regards,\n{absender_kurz}")),
    "schule": ("Absence note for school", (
        "{datum}\n\n{anrede},\n\n[child's name], class [class], could not attend school from "
        "[date] to [date]. Reason: [for example illness].\n\nPlease excuse the absence.\n\n"
        "Sincerely,\n{absender_kurz}")),
    "glueckwunsch": ("Congratulations", (
        "{anrede},\n\ncongratulations {was}! [One personal sentence.]\n\n"
        "I wish you all the best for the future.\n\nBest,\n{absender_kurz}")),
    "bewerbung": ("Cover letter", (
        "{absender}\n[Phone, e-mail]\n\n{empfaenger}\n[Company, address]\n\n{datum}\n\n"
        "Subject: Application {was}\n\n{anrede},\n\nI am writing to apply {was}.\n\n"
        "[Two or three sentences about your education or experience.]\n\n"
        "[Why you fit the role and the company.]\n\nI would be glad to talk. Thank you for your "
        "time.\n\nSincerely,\n{absender_kurz}\n\nEnclosed: CV, references")),
    "beschwerde": ("Complaint", (
        "{absender}\n\n{empfaenger}\n\n{datum}\n\nSubject: Complaint\n\n{anrede},\n\n"
        "I am writing to complain {was}.\n\n[What happened? When? Add order or contract "
        "number.]\n\nPlease resolve this by [date] and reply briefly.\n\nSincerely,\n"
        "{absender_kurz}")),
    "entschuldigung": ("Apology", (
        "{anrede},\n\nI am sorry {was}. [One sentence on what happened.]\n\n"
        "[What you learned or how you will make it right.]\n\nI hope you can forgive me.\n\n"
        "Best,\n{absender_kurz}")),
    "einladung": ("Invitation", (
        "{anrede},\n\nI would love to invite you {was}.\n\nWhen: [date, time]\nWhere: [place]\n"
        "Please let me know by [date] if you can come.\n\nBest,\n{absender_kurz}")),
    "urlaub": ("Time-off request", (
        "Subject: Time-off request {was}\n\n{anrede},\n\nI would like to take leave from "
        "[date] to [date] ([number] working days). I will hand over my tasks to [name] "
        "beforehand.\n\nIs this period fine with you? A short confirmation would be great."
        "\n\nBest regards,\n{absender_kurz}")),
    "absage": ("Declining an invitation", (
        "{anrede},\n\nthank you for the invitation {was}. Unfortunately I can't make it: "
        "[reason in one sentence].\n\nI hope you have a great day and that it works next time."
        "\n\nBest,\n{absender_kurz}")),
    "zusage": ("Accepting an invitation", (
        "{anrede},\n\nthank you for the invitation {was}. I'd love to come!\n\nPlease tell me "
        "if I should bring anything.\n\nSee you soon,\n{absender_kurz}")),
    "termin": ("Rescheduling", (
        "Subject: Rescheduling\n\n{anrede},\n\nunfortunately I can't make our appointment on "
        "[date, time]: [reason in one sentence].\n\nWould [date] or [date] work for you? "
        "Sorry for the inconvenience.\n\nBest regards,\n{absender_kurz}")),
    "protokoll": ("Meeting notes", (
        "MEETING NOTES\n\nDate: {datum}\nPlace: [place / online]\nAttendees: [names]\n"
        "Notes by: {absender_kurz}\n\n1. Topics\n   - [topic 1]\n   - [topic 2]\n\n"
        "2. Results and decisions\n   - [decision 1]\n\n3. Action items\n   | What | Who | "
        "By when |\n   |------|-----|---------|\n   | [task] | [name] | [date] |\n\n"
        "4. Next meeting: [date, time]")),
    "wochenplan": ("Weekly plan", (
        "WEEKLY PLAN from {datum}\n\n| Day | Morning | Afternoon | Evening |\n|-----|---------|"
        "-----------|---------|\n| Monday | | | |\n| Tuesday | | | |\n| Wednesday | | | |\n"
        "| Thursday | | | |\n| Friday | | | |\n| Saturday | | | |\n| Sunday | | | |\n\n"
        "Top three goals of the week:\n1. [goal]\n2. [goal]\n3. [goal]")),
    "tagesplan": ("Daily plan", (
        "DAILY PLAN {datum}\n\n06:00–08:00  Get up, breakfast\n08:00–12:00  [Most important "
        "task]\n12:00–13:00  Lunch break\n13:00–16:00  [Tasks / appointments]\n16:00–18:00  "
        "[Errands, exercise]\n18:00–20:00  Dinner, time for me\n20:00–22:00  [Wind down]"
        "\n\nThree things to finish today:\n1. [ ]\n2. [ ]\n3. [ ]")),
    "procontra": ("Pros and cons", (
        "PROS AND CONS: [topic]\n\n| Pros | Cons |\n|------|------|\n| [argument] | "
        "[argument] |\n| [argument] | [argument] |\n| [argument] | [argument] |\n\n"
        "Most important pro: [ ]\nMost important con: [ ]\nMy decision: [ ]")),
    "dank": ("Thank-you note", (
        "{anrede},\n\nThank you {was}. [One or two sentences on what helped.]\n\n"
        "I truly appreciate it.\n\nBest,\n{absender_kurz}")),
}
_WAS_VORLAGE = re.compile(
    r"\b((?:wegen|fuer|für|als|zum|zur|zu|bei|ueber|über|for|as|about)\s+.{3,70}?)"
    r"(?=[,.;!?]|\s+an\s|\s+von\s|\s+mit\s|\s+to\s|$)", re.IGNORECASE)
#: Was in die Vorlage kommt, wenn die Frage keinen Anlass nennt.
_WAS_DE = {"urlaub": "", "absage": "[zu Anlass]", "zusage": "[zu Anlass]", "termin": "",
           "protokoll": "", "wochenplan": "", "tagesplan": "", "procontra": "",
           "bewerbung": "als [Stelle]", "beschwerde": "über [Grund]",
           "entschuldigung": "[wegen Grund]", "einladung": "zu [Anlass]",
           "dank": "für [Grund]", "glueckwunsch": "zu [Anlass]", "kuendigung": "",
           "krank": "", "schule": ""}
_WAS_EN = {"urlaub": "", "absage": "[event]", "zusage": "[event]", "termin": "",
           "protokoll": "", "wochenplan": "", "tagesplan": "", "procontra": "",
           "bewerbung": "for [position]", "beschwerde": "about [reason]",
           "entschuldigung": "for [reason]", "einladung": "to [event]",
           "dank": "for [reason]", "kuendigung": "", "vertrag": "", "krank": "", "schule": "",
           "glueckwunsch": "on [event]"}
#: "Write an invitation to my birthday" -- "to" steht sonst vor dem Empfaenger (20.2.4).
_WAS_ANLASS_EN = re.compile(r"\b((?:to|on)\s+(?:my|our|the|your|a|an|his|her|their)\s+.{3,"
                            r"60}?)(?=[,.;!?]|$)", re.IGNORECASE)
#: Was man direkt kuendigt: "meinen Mietvertrag", nicht "meinen Vertrag für meinen Mietvertrag".
_GEGENSTAND = re.compile(r"(?i)(?:für|fuer)\s+((?:mein|dein|unser|d)\w*\s+[\wäöüß-]*"
                         r"(?:vertr[aä]g\w*|"
                         r"abo|abos|abonnement\w*|mitgliedschaft\w*|versicherung\w*|konto|"
                         r"tarif|wohnung|arbeitsstelle|stelle))\b")
_SCHULE = re.compile(r"\b(?:schule|unterricht|sportunterricht|schwimmunterricht|kita|kindergarten|"
                     r"lehrer\w*|fehlen|gefehlt|school|teacher|kindergarten)\b")
_AN = re.compile(r"\b(?i:an|to)\s+((?i:herrn?|frau|dr\.?|prof\.?|mr\.?|ms\.?|mrs\.?)\s+[A-ZÄÖÜ]"
                 r"[\wäöüß.\-]+(?:\s+[A-ZÄÖÜ][\wäöüß.\-]+)?)")
#: 20.2.4: "Ich bin Student" ist kein Name -- hinter "ich bin" nur Vor- und Nachname.
_NAME = r"[A-ZÄÖÜ][\wäöüß\-]+"
_ICH = re.compile(rf"\b(?i:ich\s+hei(?:ß|ss)e|mein\s+name\s+ist|my\s+name\s+is)\s+({_NAME}"
                  rf"(?:\s+{_NAME})?)|\b(?i:i\s+am|ich\s+bin)\s+"
                  rf"({_NAME}\s+{_NAME})(?=\s*(?:[,.;!?]|$))")


#: Mit "Herr/Frau ..." bleibt der ganze Brief beim Sie.
_SIE = (("Ich hoffe, du kannst mir", "Ich hoffe, Sie können mir"),
        ("ich lade dich herzlich", "ich lade Sie herzlich"),
        ("Bitte gib mir", "Bitte geben Sie mir"), ("ob du kommst", "ob Sie kommen"),
        ("Ich freue mich auf dich", "Ich freue mich auf Sie"),
        ("Ich wünsche euch", "Ich wünsche Ihnen"), ("wünsche ich dir", "wünsche ich Ihnen"),
        ("Bitte sag mir", "Bitte sagen Sie mir"))


#: 20.2.5: Eine Frage *ueber* Briefe ist kein Auftrag -- "Was macht das HTTP-Protokoll?", "Wie mache
#: ich eine Kündigung rückgängig?" und "Muss ich eine Krankmeldung schreiben?" bekamen eine Vorlage.
_NUR_FRAGE = re.compile(
    r"^(?:was|wer|wen|wem|wann|wo|warum|wieso|weshalb|welche\w*|wozu|woher|muss|darf|soll|sollte|"
    r"brauche\s+ich|kann\s+ich|ist|sind|hat|haben|gibt|what|who|when|where|why|which|is|are|does|"
    r"do\s+i|should|must|can\s+i)\b|"
    r"^wie\s+(?!(?:\w+\s+){0,2}?(?:schreib|formulier|verfass|erstell)\w*|sieht\b|"
    r"mach\w*\s+(?:ich|man)\s+(?:eine?n?|mein\w*)\s+\S+$)|"
    r"^how\s+(?!(?:do\s+(?:i|you)|to|can\s+i|should\s+i)\s+(?:write|draft|create|word|compose)\b)")


def _vorlage(frage: str, kern: str, englisch: bool, jetzt: datetime | None) -> str:
    if not _SCHREIB.search(kern) or _NUR_FRAGE.search(kern):
        return ""
    art = next((name for name, muster in _ARTEN if muster.search(kern)), "")
    if not art:
        return ""
    # Eine Vorlage ist kurz: Eine lange Frage ist meist ein Text zum Bearbeiten.
    if len(frage) > 400:
        return ""
    if art in ("entschuldigung", "krank") and _SCHULE.search(kern):
        art = "schule"
    if englisch and art == "kuendigung" and not re.search(
            r"\b(?:resign\w*|job|position|employ\w*|notice)\b", kern):
        art = "vertrag"
    if englisch and art not in _EN:
        englisch = False
    tabelle = _EN if englisch else _DE
    titel, vorlage = tabelle[art]
    was = _WAS_VORLAGE.search(frage)
    if englisch and art in ("einladung", "absage", "zusage", "glueckwunsch"):
        was = _WAS_ANLASS_EN.search(frage) or was
    an = _AN.search(frage)
    ich = _ICH.search(frage)
    jetzt = jetzt or zeit.jetzt()
    absender = (ich.group(1) or ich.group(2)) if ich else (
        "[Your name]" if englisch else "[Dein Name]")
    empfaenger = an.group(1) if an else ("[Recipient]" if englisch else "[Empfänger]")
    if an and re.match(r"(?i)(?:herr|mr)", an.group(1)):
        anrede = f"Dear {an.group(1)}" if englisch else "Sehr geehrter " + an.group(1)
    elif an and re.match(r"(?i)(?:frau|ms|mrs)", an.group(1)):
        anrede = f"Dear {an.group(1)}" if englisch else "Sehr geehrte " + an.group(1)
    elif an:
        anrede = f"Dear {an.group(1)}" if englisch else "Guten Tag " + an.group(1)
    else:
        anrede = "Dear [name]" if englisch else "[Sehr geehrte Damen und Herren / Hallo Name]"
    standard_was = (_WAS_EN if englisch else _WAS_DE).get(art, "")
    anlass = _md(was.group(1)) if was else standard_was
    if art in ("urlaub", "termin", "protokoll", "wochenplan", "tagesplan", "procontra"):
        anlass = ""
    if art in ("kuendigung", "vertrag"):
        kw = f" {anlass}" if anlass else (
            (" for [contract]" if art == "vertrag" else " from [my position]") if englisch
            else " [Vertrag angeben]")
    else:
        kw = ""
    direkt = _GEGENSTAND.match(anlass)
    werte = {
        "gegenstand": direkt.group(1) if direkt else f"meinen Vertrag{kw}",
        "absender": absender,
        "absender_kurz": absender,
        "empfaenger": empfaenger,
        "anrede": anrede,
        "datum": (jetzt.strftime("%d %B %Y") if englisch else jetzt.strftime("%d.%m.%Y")),
        "ort": "[City]" if englisch else "[Ort]",
        "was": anlass,
        "kw": kw,
    }
    text = vorlage.format(**werte)
    if an and not englisch:
        # 20.2.4: "Sehr geehrte Frau Meier, ... ich hoffe, du kannst mir verzeihen."
        for du, sie in _SIE:
            text = text.replace(du, sie)
    titel = titel.format(was=werte["was"]).strip()
    kopf = (f"**Template: {titel}** – fill in the parts in [brackets]:\n\n" if englisch
            else f"**Vorlage: {titel}** – füll die Teile in [Klammern] selbst aus:\n\n")
    fuss = ("\n\n*A fixed template with your details filled in, not text written by a language "
            "model. Check it before you send it.*" if englisch else
            "\n\n*Eine feste Vorlage mit deinen Angaben, kein frei geschriebener Text. Lies sie "
            "durch, bevor du sie abschickst.*")
    return kopf + "```text\n" + text + "\n```" + fuss


# -- Mit der letzten Antwort arbeiten ----------------------------------------------------

_RE_VORHER = re.compile(
    r"^(?:bitte\s+)?(?:(fass\w*)\s+(?:das|es|dies|die\s+antwort)\s+(?:bitte\s+)?zusammen|"
    r"(stichpunkte?)(?:\s+(?:dazu|davon|bitte))?|(in\s+stichpunkten)|(?:mach\w*\s+)?"
    r"(kuerzer)(?:\s+(?:bitte|mal))?|(schluesselwoerter|schlagworte|keywords)(?:\s+dazu)?|"
    r"(auf\s+den\s+punkt)|(in\s+einem\s+satz)|(summari[sz]e)\s+(?:that|this|it)|"
    r"(shorter)|(bullet\s+points)(?:\s+please)?|(in\s+one\s+sentence))$")


def _vorherige(kern: str, verlauf: list[dict[str, Any]] | None, englisch: bool) -> str:
    """"Fasse das zusammen", "Stichpunkte", "Kuerzer" -- bezieht sich auf die letzte Antwort."""
    treffer = _RE_VORHER.match(kern)
    if not treffer:
        return ""
    antwort_text = kontext.ohne_hinweis(kontext.letzte_antwort(verlauf))
    text = kontext._klar(antwort_text)
    if not text:
        return ""
    art = next((g for g in treffer.groups() if g), "")
    saetze = schreiber.saetze(text, kurz=20)
    if len(saetze) < 2 and art not in ("schluesselwoerter", "schlagworte", "keywords"):
        return ("That's already short – there's nothing left to cut." if englisch
                else "Das ist schon kurz – da gibt es nichts mehr zu kürzen.")
    if art in ("stichpunkt", "stichpunkte", "in stichpunkten", "bullet points"):
        punkte = schreiber.stichpunkte(text, 5)
        return (("**Key points:**\n" if englisch else "**Stichpunkte:**\n")
                + "\n".join(f"- {_md(p)}" for p in punkte) + _fuss(englisch))
    if art in ("schluesselwoerter", "schlagworte", "keywords"):
        woerter = schreiber.schluesselwoerter(text, 8)
        if not woerter:
            return ""
        return ("**Keywords:** " if englisch else "**Schlüsselwörter:** ") + ", ".join(woerter)
    if art in ("auf den punkt", "in einem satz", "in one sentence"):
        return ("**In one sentence:** " if englisch else "**In einem Satz:** ") + (
            schreiber.kernsaetze(text, 1)[0] if schreiber.kernsaetze(text, 1) else saetze[0])
    anzahl = 1 if len(saetze) <= 3 else 2
    kern_saetze = " ".join(schreiber.kernsaetze(text, anzahl))
    return (("**Shorter:**\n\n" if englisch else "**Kürzer:**\n\n") + kern_saetze
            + _fuss(englisch))


def _recherche_weiter(kern: str, verlauf: list[dict[str, Any]] | None, englisch: bool,
                      suche: Suche | None, seite: Seite | None,
                      erlaubt: Erlaubt | None) -> str:
    """"Mehr dazu" nach einer Recherche: die naechsten Quellen -- ohne die schon gezeigten."""
    kern = kontext.als_mehr(kern, verlauf)
    if not re.search(r"\b(?:mehr|weiter\w*|vertief\w*|more|continue|dig\s+deeper)\b", kern) or (
            len(kern.split()) > 6):
        return ""
    art, daten = kontext.letzte_art(verlauf)
    if art != "recherche" or not daten.get("thema"):
        return ""
    gezeigt = kontext.gezeigte_hosts(verlauf, str(daten["thema"]))
    return _recherche(str(daten["thema"]), englisch, suche, seite, erlaubt,
                      ueberspringen=gezeigt, weiter=True)


_RE_PROCONTRA = re.compile(
    r"^(?:pro\s*(?:und|/|&)\s*contra|vor-?\s*und\s*nachteile?|pros?\s+and\s+cons|"
    r"advantages\s+and\s+disadvantages)\s+(?:von|vom|der|des|bei|beim|fuer|of|for|about)?\s*"
    r"(?:dem\s+|der\s+|den\s+|die\s+|das\s+|ein\s+|eine\s+|einem\s+|einer\s+)?(.{3,80})$")


def _pro_contra(kern: str, englisch: bool, suche: Suche | None, seite: Seite | None,
                erlaubt: Erlaubt | None) -> str:
    """"Pro und Contra von Homeoffice": Max sucht im Netz und zeigt, was die Quellen sagen."""
    treffer = _RE_PROCONTRA.match(kern)
    if not treffer:
        return ""
    thema = treffer.group(1).strip(" ?!.")
    anfrage = f"pros and cons of {thema}" if englisch else f"Vor- und Nachteile {thema}"
    return _recherche(anfrage, englisch, suche, seite, erlaubt)


# -- Was Max kann --------------------------------------------------------------------

def faehigkeiten(englisch: bool) -> str:
    name = _name()
    if englisch:
        text = ("**What Aquaticy Max can do** (without a language model):\n\n"
                "- **Answer questions:** from Wikipedia, and – if that isn't enough – from the "
                "web: I search, read several pages and show the sentences that answer your "
                "question, with sources.\n"
                "- **Remember the chat:** “More on this”, “What did I ask 10 messages ago?”, "
                "“times 3”, “More on number 2” after the news, “Is that true?”, “Why?”.\n"
                "- **Edit text:** summarise, shorten, bullet points, keywords – and count, sort, "
                "remove duplicates, change case, replace, find numbers or links.\n"
                "- **Read a page:** “Summarize https://…” works for any public page.\n"
                "- **Research:** “Research solar power”, then “More on this” for further sources; "
                "“Pros and cons of home office”.\n"
                "- **Templates:** cover letters, resignation, complaint, time-off request, "
                "meeting notes, weekly plan and more.\n"
                "- **Files:** “Write a cover letter as a PDF”, “Make that a Word file”. In the "
                "browser, the file is then in the chat.\n"
                "- **Tips, checklists, recipes, phrases:** sleep, studying, moving, pancakes, "
                "“How do you say thank you in Spanish?”\n"
                "- **Compare:** “Compare Python and Rust”.\n"
                "- **News of the Week:** the main topics of the last seven days.\n"
                "- **Also:** maths, weather, news, dates, currencies, countries, calories.\n\n"
                "**What I can't do:** write freely, translate freely, code or make things up. I "
                "pick sentences, I don't think. For that you need a real language model.")
    else:
        text = ("**Das kann Aquaticy Max** (ohne Sprachmodell):\n\n- **Fragen beantworten:** aus "
                "Wikipedia und – wenn das nicht reicht – aus dem Netz: Ich suche, lese mehrere "
                "Seiten und zeige die Sätze, die deine Frage beantworten, mit Quellen.\n- **Den "
                "Chat merken:** „Mehr dazu“, „Was habe ich vor 10 Nachrichten gefragt?“, „mal 3“, "
                "„Mehr zu Nummer 2“ nach den Nachrichten, „Stimmt das?“, „Warum?“.\n- **Text "
                "bearbeiten:** zusammenfassen, kürzen, Stichpunkte, Schlüsselwörter – und zählen, "
                "sortieren, Duplikate entfernen, Groß- und Kleinschreibung, ersetzen, Zahlen oder "
                "Links finden.\n- **Seite lesen:** „Fasse https://… zusammen“ klappt mit jeder "
                "öffentlichen Seite.\n- **Recherchieren:** „Recherchiere Solarstrom“, danach „Mehr "
                "dazu“ für weitere Quellen; „Pro und Contra von Homeoffice“.\n- **Vorlagen:** "
                "Bewerbung, Kündigung, Beschwerde, Urlaubsantrag, Protokoll, Wochenplan und "
                "mehr.\n- **Dateien:** „Schreib eine Kündigung als PDF“, „Mach daraus eine "
                "Word-Datei“. Im Browser liegt die Datei dann im Chat.\n- **Tipps, Checklisten, "
                "Rezepte, Vokabeln:** Schlafen, Lernen, Umzug, Pfannkuchen, „Was heißt Danke auf "
                "Spanisch?“\n- **Vergleichen:** „Vergleiche Python und Rust“.\n- **News of the "
                "Week:** die wichtigsten Themen der letzten sieben Tage.\n- **Außerdem:** Rechnen, "
                "Wetter, Nachrichten, Datum, Währungen, Länder, Kalorien.\n\n**Das kann ich "
                "nicht:** frei schreiben, frei übersetzen, programmieren oder etwas erfinden. Ich "
                "wähle Sätze aus, ich denke nicht nach. Dafür brauchst du ein richtiges "
                "Sprachmodell.")
    return text.replace("Aquaticy Max", f"Aquaticy {name}")


def _nichts_gefunden(englisch: bool) -> str:
    return (("I found nothing reliable on this – neither in Wikipedia nor on the web – and I "
             "don't want to make anything up. Try other words, or ask me for the weather, news, "
             "calculations, tips, recipes or templates. “What can you do?” shows everything.")
            if englisch else
            ("Dazu finde ich weder in Wikipedia noch im Netz etwas Verlässliches, und erfinden "
             "möchte ich nichts. Probier andere Wörter – oder frag mich nach Wetter, "
             "Nachrichten, Rechnungen, Tipps, Rezepten oder Vorlagen. „Was kannst du?“ zeigt "
             "dir alles."))


# -- Einstieg ------------------------------------------------------------------------

def _max(frage: str, *, holen: Any, jetzt: datetime | None, suche: Suche | None,
         seite: Seite | None, erlaubt: Erlaubt | None = None,
         verlauf: list[dict[str, Any]] | None = None) -> str:
    kern = standard.falten(frage)
    englisch = _englisch(frage)
    if _KANN.search(kern):
        return faehigkeiten(englisch)
    text = selbst.antwort(frage, kern, englisch, _name())
    if text:
        return text
    text = texttools.bearbeiten(frage, kern, englisch)
    if text:
        return text
    text = _text_auftrag(frage, kern, englisch)
    if text:
        return text
    text = _vorherige(kern, verlauf, englisch)
    if text:
        return text
    text = _seite_auftrag(frage, kern, englisch, seite, erlaubt)
    if text:
        return text
    text = _recherche_weiter(kern, verlauf, englisch, suche, seite, erlaubt)
    if text:
        return text
    text = _gegenpruefung(kern, verlauf, englisch, suche, seite, erlaubt)
    if text:
        return text
    thema = _recherche_thema(frage)
    if thema:
        return _recherche(thema, englisch, suche, seite, erlaubt)
    text = _pro_contra(kern, englisch, suche, seite, erlaubt)
    if text:
        return text
    for muster in _VERGLEICH:
        treffer = muster.match(frage.strip())
        if treffer:
            a, b = (" ".join(g.split()).strip(" ?!.") for g in treffer.groups())
            ich = {"dir", "dich", "du", "you", "yourself"} & {standard.falten(a),
                                                              standard.falten(b)}
            if ich:
                # 20.2.4: "Unterschied zwischen dir und ChatGPT" -- vorher zwei Wikipedia-Artikel.
                return _ICH_UND_ANDERE[englisch]
            if a and b and standard.falten(a) != standard.falten(b):
                text = _vergleich(a, b, englisch, holen or standard.holen_json)
                if text:
                    return text
            break
    text = ratgeber.antwort(frage, kern, englisch)
    if text:
        return text
    return _vorlage(frage, kern, englisch, jetzt)


def _anreichern(frage: str, text: str, englisch: bool, suche: Suche | None,
                seite: Seite | None, erlaubt: Erlaubt | None) -> str:
    """Zu einer Wikipedia-Antwort kommen bis zu zwei Stimmen aus dem Netz -- sonst unveraendert."""
    if not text.startswith(("**Kurz gesagt:**", "**In short:**")):
        return text
    try:
        netz = _web_antwort(frage, englisch, suche, seite, erlaubt, anzahl_seiten=2)
    except Exception:
        return text
    marke = WEB_MARKE_EN if englisch else WEB_MARKE
    if marke not in netz:
        return text
    zeilen = [z for z in netz.splitlines() if z.startswith("- ")][:2]
    if not zeilen:
        return text
    teile = text.split("\n\n")
    kopf = "**And on the web:**" if englisch else "**Und im Netz:**"
    # vor der Quellenzeile (Wikipedia) einfuegen -- Wikipedia bleibt der Anker fuer "mehr dazu"
    index = next((i for i, t in enumerate(teile) if t.startswith(("Quelle: [Wikipedia]",
                                                                  "Source: [Wikipedia]"))), -1)
    einschub = kopf + "\n" + "\n".join(zeilen)
    if index == -1:
        return text
    teile.insert(index, einschub)
    return "\n\n".join(teile)


def _versucht(schritt: str, rueckfall: str, funktion: Callable[..., str], *args: Any) -> str:
    """Ein Zusatzschritt der Antwort (20.2.2): Scheitert er, bleibt die Antwort wie sie war.

    Vorher verschluckte ``contextlib.suppress(Exception)`` jeden Fehler lautlos. Jetzt steht die
    Art des Fehlers im Log wie bei den anderen Schritten -- nie die Frage, nie der Text.
    """
    try:
        return funktion(*args)
    except Exception as fehler:
        print(f"  [Aquaticy {_name()}] {type(fehler).__name__} bei {schritt}", flush=True)
        return rueckfall


def _antwort(frage: str, verlauf: list[dict[str, Any]] | None = None, *, secure: bool = False,
            holen: standard.Holen | None = None, jetzt: datetime | None = None,
            wuerfel: Any = None, wohnort: str = "", gemerkt: list[str] | None = None,
            meldungen: Callable[[str], dict[str, Any]] | None = None,
            seite: Seite | None = None, suche: Suche | None = None,
            erlaubt: Erlaubt | None = None, sprache: str = "", privat: bool = False) -> str:
    """Die Antwort von Aquaticy Max -- nie leer und nie eine Ausnahme.

    Reihenfolge: Erst was nur Max kann (Textwerkzeuge, Seite, Recherche, Vorlagen ...), dann
    Aquaticy Standard (feste Regeln, Gedaechtnis, Wikipedia). Weiss Standard nichts, sucht Max
    im Netz und waehlt die Saetze, die die Frage beantworten. Gibt es auch dort nichts, sagt
    Max es ehrlich -- mit seinem Hinweis, dass es kein Sprachmodell ist.
    """
    frage = re.sub("[\ud800-\udfff]", "�", str(frage or ""))
    # 20.3.0: Dateien sind privat. Vorher stand ihr Inhalt mit in der Frage: Woerter daraus gingen
    # an Wikipedia und an Suchmaschinen, und "Fasse die Datei zusammen" fand nichts.
    frage, dateien = anhang.trennen(frage)
    neu, her = bool(dateien), 0
    if not neu:
        dateien, her = anhang.frueher(verlauf)
    verlauf = anhang.ohne_inhalt(verlauf)
    englisch = _englisch(frage) if frage.strip() else sprache.startswith("en")
    if dateien and (neu or her < 3 or anhang.meint_datei(frage)):
        text = _versucht("einer Datei", "", _datei_antwort, frage, dateien, neu, englisch,
                         privat and neu)
        if text:
            return text
    if not secure and frage.strip():
        try:
            eigene = _max(frage, holen=holen, jetzt=jetzt, suche=suche, seite=seite,
                          erlaubt=erlaubt, verlauf=verlauf)
        except Exception as fehler:
            print(f"  [Aquaticy {_name()}] {type(fehler).__name__} bei einer Antwort", flush=True)
            eigene = ""
        if eigene:
            return eigene
    if not secure and frage.strip():
        folge = _versucht("der Folgesuche", "", _folgesuche, frage, verlauf, englisch, suche,
                          seite, erlaubt)
        if folge:
            return hinweis_tauschen(folge)
    text = standard.antwort(frage, verlauf, secure=secure, holen=holen, jetzt=jetzt,
                            wuerfel=wuerfel, wohnort=wohnort, gemerkt=gemerkt,
                            meldungen=meldungen, seite=seite, rueckfall=secure)
    if text:
        if not secure:
            text = _versucht("einer Ergaenzung", text, _anreichern, frage, text, englisch,
                             suche, seite, erlaubt)
            text = _versucht("der Woche", text, _woche_vertiefen, text, englisch, meldungen,
                             jetzt, seite, erlaubt)
            text = _versucht("dem Artikel-Ersatz", text, _artikel_ersatz, text, englisch, suche,
                             seite, erlaubt)
        return hinweis_tauschen(text)
    try:
        netz = _web_antwort(frage, englisch, suche, seite, erlaubt)
    except Exception as fehler:
        print(f"  [Aquaticy {_name()}] {type(fehler).__name__} bei der Netzsuche", flush=True)
        netz = ""
    if netz:
        return netz
    if neu:
        return _datei_hilfe(englisch, gesucht=True)
    if _name() != "Max":
        return _nichts_gefunden(englisch) + (standard.KEY_HINT_EN if englisch
                                              else standard.KEY_HINT)
    return _nichts_gefunden(englisch) + HINWEIS if not englisch else (
        _nichts_gefunden(englisch) + HINWEIS_EN)


def _folgesuche(frage: str, verlauf: list[dict[str, Any]] | None, englisch: bool,
                suche: Suche | None, seite: Seite | None, erlaubt: Erlaubt | None) -> str:
    """"Wer ist daran beteiligt?" nach einem Artikel: Standard weiss es nicht, Max sucht (1.2.2).

    Die Suche besteht aus dem Titel des Artikels (oeffentlich) und den Inhaltswoertern der Frage.
    Fehlt ein Inhaltswort ("Was ist das?"), sucht Max nichts.
    """
    kern = standard.falten(frage)
    art, daten = kontext.letzte_art(verlauf)
    if art not in ("artikel", "wissen") or not selbst.ohne_bezug(frage, kern, art):
        return ""
    titel = " ".join(str(daten.get("titel") or "").split())[:120]
    woerter = wissensantwort.suchwoerter(_suchfrage(frage)).split()
    if not titel or not woerter:
        return ""
    netz = _web_antwort(f"{titel} {' '.join(woerter[:6])}", englisch, suche, seite, erlaubt,
                        oeffentlich=True)
    if WEB_MARKE not in netz and WEB_MARKE_EN not in netz:
        return ""
    kopf = (f"I searched the web for “{kontext._md(titel)}”:" if englisch
            else f"Dazu habe ich im Netz zu „{kontext._md(titel)}“ gesucht:")
    return kopf + "\n\n" + netz


_GESPERRT = ("Den ganzen Artikel konnte ich gerade nicht laden",
             "I couldn't load the full article right now")


def _artikel_ersatz(text: str, englisch: bool, suche: Suche | None, seite: Seite | None,
                    erlaubt: Erlaubt | None) -> str:
    """Gesperrter Artikel (1.4.2): Standard und Max suchen den Titel im Netz und zeigen, was
    andere Seiten dazu schreiben -- nur der oeffentliche Titel geht hinaus, nie Text des Nutzers.
    """
    if not any(g in text for g in _GESPERRT):
        return text
    kopf = re.match(r"^\*\*\[(.+?)\]\(https://[^)\s]+\)\*\*", text)
    if not kopf:
        return text
    titel = re.sub(r"\\([\[\]])", r"\1", kopf.group(1))[:160]
    netz = _web_antwort(titel, englisch, suche, seite, erlaubt, oeffentlich=True)
    zeilen = [z for z in netz.splitlines() if z.startswith("- ")]
    if not zeilen:
        return text
    block = ("**On the web about this:**\n" if englisch else "**Im Netz dazu:**\n") + "\n".join(
        zeilen)
    absaetze = text.split("\n\n")
    # vor "Quelle:" und dem Hinweis am Ende einfuegen
    stelle = next((i for i, a in enumerate(absaetze)
                   if a.startswith(("Quelle:", "Source:", "Sag „", "Say “"))), len(absaetze))
    return "\n\n".join([*absaetze[:stelle], block, *absaetze[stelle:]])


def _woche_vertiefen(text: str, englisch: bool, meldungen: Callable[[str], dict[str, Any]] | None,
                     jetzt: datetime | None, seite: Seite | None, erlaubt: Erlaubt | None) -> str:
    """News of the Week (1.2.2): Max liest zu den drei wichtigsten Themen die Artikel."""
    if not text.startswith(("**Nachrichten der Woche**", "**News of the Week**")):
        return text
    liefern = meldungen
    if liefern is None:
        from aquaticy import nachrichten

        liefern = nachrichten.neueste
    return woche.vertiefen(text, liefern("en" if englisch else "de"), jetzt, englisch, seite,
                           erlaubt, anzahl=_artikel())


def antwort(frage: str, verlauf: list[dict[str, Any]] | None = None, *, name: str = "Max",
            **optionen: Any) -> str:
    """Die Antwort von Aquaticy Max -- oder von Aquaticy Standard (``name="Standard"``, 1.3.2).

    Beide koennen dasselbe; Max liest mehr (``GRENZEN``). Der Name steuert die Texte
    ("Das kann Aquaticy Standard"), den Hinweis am Ende und die Grenzen.
    """
    wahl = name if name in GRENZEN else "Max"
    token = _PROFIL.set((wahl, *GRENZEN[wahl]))
    try:
        return _antwort(frage, verlauf, **optionen)
    finally:
        _PROFIL.reset(token)


def ist_max(model: str) -> bool:
    return str(model or "").strip() == MODEL_ID


__all__ = ["GRENZEN", "LABEL", "MODEL_ID", "antwort", "ist_max"]

"""Fragen beantworten wie ein Sprachmodell -- aus Wikipedia, ohne Sprachmodell (1.2.0).

So entsteht eine Antwort: Aus der Frage werden die Suchwoerter genommen, Wikipedia sucht die
passenden Artikel, der Volltext wird geladen, und ``schreiber.antwortsaetze`` waehlt die Saetze,
die die Frage beantworten ("Wie weit ist der Mond entfernt?" -> der Satz mit den Kilometern).
Diese Saetze stehen woertlich im Artikel; nichts wird erfunden. Dazu kommen eine kurze Antwort
oben ("Kurz gesagt"), die Quelle und ein Angebot, mehr zu zeigen.

* ``beantworten``: eine Frage -> Antwort mit Quelle (oder "").
* ``folge``: Nachfragen zum letzten Wikipedia-Artikel: "Mehr dazu", "Kuerzer", "Quelle?".
* ``pronomen``: "Wann wurde er geboren?" -- das Fuerwort bezieht sich auf den letzten Artikel.

Abgerufen wird nur ueber die feste Liste oeffentlicher Hosts in ``standard.holen_json``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from aquaticy import kontext, schreiber

Holen = Callable[[str], Any]
MAX_TEXT = 60_000
MIN_ARTIKEL = 200
#: Eine Begriffsklaerung ist eine Liste: "Java steht für:", "Bach ist der Familienname folgender
#: Personen:". 20.2.5: Vorher reichte das Wort "bezeichnet" -- "Inflation bezeichnet eine Erhöhung
#: des Preisniveaus" galt als Liste, und Aquaticy wusste keine Antwort.
_MEHRDEUTIG = re.compile(
    r"\b(?:steht|stehen)\s+(?:auch\s+)?für\s*(?::|\n)|\bbezeichne(?:t|n)\s*(?::|\n)"
    r"|\bist\s+(?:der|ein)\s+(?:Name|Familienname|Vorname|Nachname|Ortsname|Titel)\b[^.\n]{0,60}"
    r"(?:\bfolgend\w*|:)"
    r"|\bfolgende[nr]?\s+(?:Personen|Orte|Begriffe|Bedeutungen|Dinge|Filme|Werke|Schiffe)\b"
    r"|\b(?:may|can|could|might)\s+(?:also\s+)?refer\s+to\b|\brefers\s+to\s*(?::|\n)",
    re.IGNORECASE)
_FUERWORT = re.compile(
    r"\b(?:er|sie|es|ihn|ihm|ihr|ihre|ihren|ihrem|sein|seine|seinen|seinem|seiner|dort|dazu|"
    r"dafuer|davon|damit|dabei|darin|daran|darauf|dadurch|he|she|it|they|them|its|his|her|their|"
    r"there)\b")
_QUELLE = re.compile(r"\b(?:quelle|quellen|woher\s+(?:hast|weisst)\s+du|beleg\w*|source|sources)\b")
_KUERZER = re.compile(
    r"\b(?:kuerzer|knapp\w*|in\s+einem\s+satz|auf\s+den\s+punkt|zu\s+lang|tl;?dr|shorter|"
    r"in\s+one\s+sentence|briefly)\b")
_EINFACHER = re.compile(r"\b(?:einfacher|einfach\s+erklaer\w*|leichter|verstaendlicher|simpler|"
                        r"simple\s+terms|eli5|for\s+a\s+child|fuer\s+kinder)\b")
_MEHR = re.compile(r"\b(?:mehr|weiter\w*|naeher|genauer|ausfuehrlich\w*|detail\w*|einzelheiten|"
                   r"hintergrund\w*|erzaehl\w*|erklaer\w*|vertiefen|more|continue|elaborate|"
                   r"expand|details?|go\s+on)\b")


def _basis(sprache: str) -> str:
    return f"https://{sprache}.wikipedia.org"


def _link(titel: str, sprache: str) -> str:
    return f"{_basis(sprache)}/wiki/{quote(titel.replace(' ', '_'))}"


def suche(anfrage: str, holen: Holen, sprache: str = "de", limit: int = 3) -> list[str]:
    """Die Titel der besten Treffer der Wikipedia-Suche."""
    anfrage = " ".join(str(anfrage or "").split())[:200]
    if not anfrage:
        return []
    daten = holen(f"{_basis(sprache)}/w/api.php?action=query&list=search&srnamespace=0"
                  f"&srlimit={int(limit)}&format=json&utf8=1&srsearch={quote(anfrage)}")
    treffer: list[Any] = []
    if isinstance(daten, dict) and isinstance(daten.get("query"), dict):
        treffer = daten["query"].get("search") or []
    titel = [str(t.get("title")) for t in treffer if isinstance(t, dict) and t.get("title")]
    return titel[:limit]


def volltext(titel: str, holen: Holen, sprache: str = "de") -> tuple[str, str]:
    """(Text, Titel) des Artikels -- ("", "") bei Fehlern und bei Begriffsklaerungsseiten."""
    daten = holen(f"{_basis(sprache)}/w/api.php?action=query&prop=extracts&explaintext=1"
                  f"&exsectionformat=plain&redirects=1&format=json&formatversion=2"
                  f"&titles={quote(titel)}")
    seiten: Any = []
    if isinstance(daten, dict) and isinstance(daten.get("query"), dict):
        seiten = daten["query"].get("pages") or []
    if isinstance(seiten, dict):
        seiten = list(seiten.values())
    for seite in seiten:
        if not isinstance(seite, dict):
            continue
        text = str(seite.get("extract") or "").strip()
        if len(text) < MIN_ARTIKEL or _MEHRDEUTIG.search(text[:240]):
            continue
        return text[:MAX_TEXT], str(seite.get("title") or titel)
    return "", ""


def suchwoerter(frage: str) -> str:
    """Die Woerter der Frage, nach denen gesucht wird (ohne Fragewoerter und Fuellwoerter)."""
    woerter = [w for w in schreiber.woerter(frage) if w not in schreiber._FRAGEWORT]
    zahlen = re.findall(r"\b(?:1[0-9]{3}|20[0-9]{2})\b", frage)  # Jahre helfen der Suche
    return " ".join(dict.fromkeys([*woerter, *zahlen]))[:120]


def _text_kopf(englisch: bool, titel: str, link: str) -> str:
    if englisch:
        return f"Source: [Wikipedia]({link}) – article “{kontext._md(titel)}”"
    return f"Quelle: [Wikipedia]({link}) – Artikel „{kontext._md(titel)}“"


def _angebot(englisch: bool) -> str:
    return "*" + (kontext.ANGEBOT_EN if englisch else kontext.ANGEBOT_DE) + "*"


def formulieren(saetze: list[str], titel: str, sprache: str) -> str:
    """Eine Antwort aus den gewaehlten Saetzen: Kurz gesagt, Einzelheiten, Quelle, Angebot."""
    englisch = sprache == "en"
    link = _link(titel, sprache)
    # Wikipedia kann jeder bearbeiten: Klammern aus fremdem Text werden entschaerft, damit
    # daraus nie ein Link entsteht.
    saetze = [kontext._md(x) for x in saetze]
    teile = [("**In short:** " if englisch else "**Kurz gesagt:** ") + saetze[0]]
    if len(saetze) > 1:
        teile.append(" ".join(saetze[1:3]))
    teile.append(_text_kopf(englisch, titel, link))
    teile.append(_angebot(englisch))
    return "\n\n".join(teile)


#: Fragen ueber eigene Sachen oder ueber Aquaticy selbst ("Wo liegt mein Fehler im Code?", "Wie
#: lang ist deine Antwort?") gehen nie an Wikipedia oder eine Suchmaschine.
EIGENES = re.compile(r"\b(?:mein\w*|dein\w*|unser\w*|euer\w*|eure\w*|my|your|our|yours|mine)\b")


def beantworten(frage: str, holen: Holen, sprache: str = "de", thema: str = "",
                artikel: int = 2) -> str:
    """Die Antwort auf *frage* aus Wikipedia -- oder "" (dann weiss Aquaticy es nicht)."""
    if EIGENES.search(kontext._falten(frage)):
        return ""
    anfragen = [a for a in dict.fromkeys([thema.strip(), suchwoerter(frage)]) if a]
    # Bei Fragen mit mehreren Woertern muss ein Satz mindestens zwei davon enthalten.
    min_t = 2 if len(suchwoerter(frage).split()) >= 3 and not thema else 1
    gesehen: set[str] = set()
    for anfrage in anfragen:
        for titel in suche(anfrage, holen, sprache, limit=artikel + 1):
            if titel in gesehen or len(gesehen) >= artikel + 1:
                continue
            gesehen.add(titel)
            text, echt = volltext(titel, holen, sprache)
            if not text:
                continue
            saetze = schreiber.antwortsaetze(text, frage, anzahl=3, min_treffer=min_t, titel=echt)
            if saetze:
                return formulieren(saetze, echt, sprache)
    return ""


# -- Nachfragen ----------------------------------------------------------------------

def _gezeigt(verlauf: list[dict[str, Any]] | None, link: str) -> str:
    """Alles, was Aquaticy zu diesem Artikel schon gesagt hat (zum Auslassen bei "mehr")."""
    return " ".join(t for r, t in kontext.nachrichten(verlauf) if r == "assistant" and link in t)


def _neues_thema(kern: str, titel: str) -> bool:
    """Nennt die Frage ein *anderes* Thema als den letzten Artikel?"""
    woerter = {w[:6] for w in re.findall(r"[a-z]{4,}", kern) if w not in kontext._STOPP
               and w not in schreiber._FRAGEWORT and not _MEHR.search(w)}
    if not woerter:
        return False
    stamm = {w[:6] for w in re.findall(r"[a-z]{4,}", kontext._falten(titel))}
    return not woerter <= stamm


def folge(frage: str, kern: str, art: str, daten: dict[str, Any],
          verlauf: list[dict[str, Any]] | None, englisch: bool, holen: Holen | None) -> str:
    """Nachfragen zur letzten Antwort: "Mehr dazu", "Kuerzer", "Quelle?" -- sonst ""."""
    if art != "wissen":
        return ""
    titel, sprache, link = str(daten["titel"]), str(daten["sprache"]), str(daten["link"])
    kurz = len(kern.split()) <= 6
    if _QUELLE.search(kern) and kurz:
        return ((f"That comes from the Wikipedia article “{kontext._md(titel)}”: "
                 f"[Wikipedia]({link})" if englisch else
                 f"Das stammt aus dem Wikipedia-Artikel „{kontext._md(titel)}“: "
                 f"[Wikipedia]({link})")
                + ("\n\nI choose sentences from the article; I don't write them myself."
                   if englisch else "\n\nIch wähle Sätze aus dem Artikel aus; ich schreibe "
                   "sie nicht selbst."))
    if _KUERZER.search(kern) and kurz:
        erster = schreiber.saetze(re.sub(r"^\*\*[^*]+\*\*\s*", "", daten["text"]), kurz=20)
        if erster:
            return kontext._md(erster[0]) + "\n\n" + _text_kopf(englisch, titel, link)
    if holen is None:
        return ""
    if _EINFACHER.search(kern) and kurz:
        text, _ = volltext(titel, holen, sprache)
        saetze = [s for s in schreiber.kernsaetze(text, anzahl=5, max_zeichen=1500)
                  if len(s) <= 170]
        if saetze:
            hinweis = ("I can't rephrase – these are the shortest key sentences from the article:"
                       if englisch else "Umformulieren kann ich nicht – das sind die kürzesten "
                       "Kernsätze aus dem Artikel:")
            return (hinweis + "\n\n" + "\n".join(f"- {kontext._md(s)}" for s in saetze[:3])
                    + "\n\n" + _text_kopf(englisch, titel, link))
    if _MEHR.search(kern) and (kurz or _FUERWORT.search(kern)) and not _neues_thema(kern, titel):
        text, _ = volltext(titel, holen, sprache)
        if not text:
            return ""
        schon = _gezeigt(verlauf, link)
        rest = [s for s in schreiber.saetze(text, kurz=30, lang=420) if s[:50] not in schon]
        wahl = schreiber.kernsaetze(" ".join(rest), anzahl=4, max_zeichen=1300) if rest else []
        if not wahl:
            return ("That's all the article says on this." if englisch
                    else "Mehr steht dazu nicht im Artikel.")
        kopf = (f"**More on “{kontext._md(titel)}”:**" if englisch
                else f"**Mehr zu „{kontext._md(titel)}“:**")
        weiter = len(rest) > len(wahl)
        teile = [kopf, "\n".join(f"- {kontext._md(s)}" for s in wahl),
                 _text_kopf(englisch, titel, link)]
        if weiter:
            teile.append(_angebot(englisch))
        return "\n\n".join(teile)
    return ""


def pronomen(frage: str, kern: str, verlauf: list[dict[str, Any]] | None, englisch: bool,
             holen: Holen | None) -> str:
    """"Wann wurde er geboren?" nach einem Artikel ueber eine Person -- sonst ""."""
    if holen is None or not _FUERWORT.search(kern) or len(kern.split()) > 12:
        return ""
    art, daten = kontext.letzte_art(verlauf)
    if art != "wissen":
        return ""
    text, titel = volltext(str(daten["titel"]), holen, str(daten["sprache"]))
    if not text:
        return ""
    saetze = schreiber.antwortsaetze(text, frage, anzahl=3, titel=titel or str(daten["titel"]))
    if not saetze:
        return ""
    return formulieren(saetze, titel or str(daten["titel"]), str(daten["sprache"]))

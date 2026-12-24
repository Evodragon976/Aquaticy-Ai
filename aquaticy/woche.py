"""News of the Week: die Nachrichten der Woche zusammengefasst -- ohne Sprachmodell (1.2.2).

Aus den Meldungen der letzten sieben Tage, die die festen Quellen gerade anbieten, waehlt
Aquaticy die wichtigsten Themen: Meldungen zum selben Thema zaehlen zusammen (mehrere Quellen =
wichtiger), eine Meldung steht fuer ihr Thema. Nichts wird erfunden oder umgeschrieben; jede
Zeile nennt Quelle, Tag und Link. Die Zeilen sind nummeriert, "Mehr zu Nummer 2" geht also.

Die Quellen zeigen nur ihre juengsten Meldungen. Reichen sie nicht sieben Tage zurueck, sagt
Aquaticy das ehrlich ("die Meldungen der letzten 3 Tage"), statt eine volle Woche zu behaupten.
``schreibe(...)`` fuer Standard, ``vertiefen(...)`` -- Max liest zusaetzlich die Artikel der
drei wichtigsten Themen und nennt je den Kernsatz.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from typing import Any

from aquaticy import nachrichten

TAGE = 7
ANZAHL = 8
Seite = Callable[[str], tuple[str, str]]

#: Frage nach den Nachrichten der Woche ("News of the Week", "Wochenrueckblick", ...).
_WOCHE = re.compile(
    r"\bnews\s+of\s+the\s+week\b|\bnews\s+of\s+this\s+week\b|\bweekly\s+(?:news|roundup|recap|"
    r"summary)\b|\bweek\s+in\s+review\b|\b(?:this|last)\s+week(?:'?s)?\s+(?:news|headlines)\b|"
    r"\bwhat\s+happened\s+(?:this|last)\s+week\b|\bwhat\s+was\s+(?:in\s+the\s+news|going\s+on)\s+"
    r"(?:this|last)\s+week\b|"
    r"\bnachrichten\s+(?:der|dieser|von\s+dieser|von\s+der|der\s+letzten|der\s+vergangenen)\s+"
    r"(?:letzten\s+|vergangenen\s+)?woche\b|\bwochen(?:rueckblick|ueberblick|schau|"
    r"zusammenfassung|nachrichten|news)\b|\bzusammenfassung\s+der\s+woche\b|"
    r"\b(?:rueckblick|ueberblick)\s+(?:auf\s+)?(?:die|diese|der)\s+woche\b|"
    r"\bwas\s+(?:war|ist)\s+(?:diese|letzte|in\s+dieser|in\s+der\s+letzten)\s+woche\s+"
    r"(?:los|passiert|wichtig)\b|\bwas\s+ist\s+(?:diese|letzte|in\s+dieser|in\s+der\s+letzten)\s+"
    r"woche\s+passiert\b|\bnews\s+der\s+woche\b|\bdie\s+woche\s+in\s+(?:den\s+)?(?:nachrichten|"
    r"news)\b")

_TAG_DE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
_TAG_EN = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def ist_wochenfrage(kern: str) -> bool:
    return len(kern) <= 100 and bool(_WOCHE.search(kern))


def _zeit(datum: str, jetzt: datetime) -> datetime | None:
    try:
        wert = datetime.fromisoformat(datum)
    except ValueError:
        return None
    if wert.tzinfo is None:
        return None
    return wert.astimezone(jetzt.tzinfo) if jetzt.tzinfo else wert


def _tag(wert: datetime, englisch: bool) -> str:
    namen = _TAG_EN if englisch else _TAG_DE
    return f"{namen[wert.weekday()]} {wert:%d.%m.}" if not englisch else (
        f"{namen[wert.weekday()]} {wert:%m/%d}")


def _themen_wort(gruppe: list[dict[str, Any]], englisch: bool) -> str:
    from aquaticy import standard

    marken: dict[str, int] = {}
    for m in gruppe[:60]:
        for marke in nachrichten._themen(str(m.get("titel", "")), str(m.get("anriss", "")))[0]:
            marken[marke] = marken.get(marke, 0) + 1
    if not marken:
        return ""
    marke, zahl = max(marken.items(), key=lambda e: (e[1], e[0]))
    wort = standard._THEMA_WORT["en" if englisch else "de"].get(marke)
    if not wort or zahl < 3:
        return ""
    return (f"The week's biggest topic is {wort}: {zahl} reports." if englisch
            else f"Das größte Thema der Woche ist {wort}: {zahl} Meldungen.")


def auswahl(ergebnis: dict[str, Any], jetzt: datetime,
            anzahl: int = ANZAHL) -> tuple[list[tuple[dict[str, Any], list[dict[str, Any]]]],
                                           list[dict[str, Any]], int]:
    """Die wichtigsten Themen der Woche.

    Returns: (Themen als (Meldung, weitere Meldungen zum Thema), Meldungen der Woche, Tage, die
    die Quellen tatsaechlich zurueckreichen).
    """
    alle = [m for m in ergebnis.get("meldungen", []) if isinstance(m, dict) and m.get("titel")]
    woche: list[dict[str, Any]] = []
    for m in alle:
        zeit_ = _zeit(str(m.get("datum") or ""), jetzt)
        if zeit_ is not None and timedelta(hours=-1) <= jetzt - zeit_ <= timedelta(days=TAGE):
            woche.append(m)
    if not woche:
        return [], [], 0
    alter = [(jetzt - z).total_seconds() / 86400 for m in woche
             if (z := _zeit(str(m.get("datum") or ""), jetzt)) is not None]
    tage = max(1, int(max(alter)) + 1) if alter else 1
    bewertet: list[tuple[float, dict[str, Any], tuple[frozenset[str], frozenset[str]]]] = []
    for m in woche:
        zeit_ = _zeit(str(m.get("datum") or ""), jetzt)
        stunden = max(0.0, (jetzt - zeit_).total_seconds() / 3600) if zeit_ else 84.0
        punkte = (nachrichten.wertung(str(m.get("titel", "")), str(m.get("anriss", "")),
                                      str(m.get("sprache") or "de"))
                  + nachrichten.GEWICHT_QUELLE.get(str(m.get("quelle", "")), 0.3)
                  + 0.8 * 0.5 ** (stunden / 72.0))
        bewertet.append((punkte, m, nachrichten._themen(str(m.get("titel", "")),
                                                        str(m.get("anriss", "")))))
    bewertet.sort(key=lambda e: -e[0])
    gruppen: list[list[tuple[float, dict[str, Any], tuple[frozenset[str], frozenset[str]]]]] = []
    for eintrag in bewertet:
        for gruppe in gruppen:
            if nachrichten._aehnlich(eintrag[2], gruppe[0][2]) >= 0.6:
                gruppe.append(eintrag)
                break
        else:
            gruppen.append([eintrag])

    def wert(gruppe: list[tuple[float, dict[str, Any], Any]]) -> float:
        quellen = {str(e[1].get("quelle", "")) for e in gruppe}
        return gruppe[0][0] + 0.6 * (len(quellen) - 1)

    gruppen.sort(key=lambda g: -wert(g))
    themen = [(g[0][1], [e[1] for e in g[1:]]) for g in gruppen[:anzahl]]
    return themen, woche, tage


def _zeile(nr: int, m: dict[str, Any], weitere: list[dict[str, Any]], jetzt: datetime,
           englisch: bool) -> str:
    from aquaticy import schreiber, standard

    link = str(m.get("link") or "")
    titel = standard._md(m.get("titel") or "")
    kopf = f"[{titel}]({standard.kontext.md_url(link)})" if link.startswith("https://") else titel
    zeit_ = _zeit(str(m.get("datum") or ""), jetzt)
    quelle = str(m.get("quelle_name") or "") + (f", {_tag(zeit_, englisch)}" if zeit_ else "")
    zeile = f"{nr}. **{kopf}** ({quelle})"
    anriss = str(m.get("anriss") or "").strip()
    if anriss and not anriss.lower().startswith(str(m.get("titel") or "")[:25].lower()):
        zeile += " – " + standard._md(schreiber.kuerzen(anriss, 190))
    andere = list(dict.fromkeys(str(w.get("quelle_name") or "") for w in weitere
                                if w.get("quelle_name") != m.get("quelle_name")))
    if andere:
        zeile += (f" Also covered by: {', '.join(andere[:4])}." if englisch
                  else f" Auch bei: {', '.join(andere[:4])}.")
    return zeile


def schreibe(ergebnis: dict[str, Any], sprache: str = "de", jetzt: datetime | None = None) -> str:
    """News of the Week aus den Meldungen -- oder ein ehrlicher Satz, wenn es keine gibt."""
    from aquaticy import zeit as zeit_mod

    englisch = sprache == "en"
    jetzt = jetzt or zeit_mod.jetzt()
    themen, woche, tage = auswahl(ergebnis, jetzt)
    if not themen:
        return ("I can't build the week's news right now: the sources show no dated stories "
                "from the last seven days." if englisch else
                "Die Nachrichten der Woche lassen sich gerade nicht zusammenstellen: Die "
                "Quellen zeigen keine Meldungen mit Datum aus den letzten sieben Tagen.")
    quellen = {str(m.get("quelle_name") or "") for m in woche} - {""}
    von = jetzt - timedelta(days=min(tage, TAGE) - 1)
    if von.date() == jetzt.date():
        zeitraum = f"{jetzt:%m/%d}" if englisch else f"{jetzt:%d.%m.}"
    else:
        zeitraum = (f"{von:%m/%d}–{jetzt:%m/%d}" if englisch
                    else f"{von:%d.%m.}–{jetzt:%d.%m.}")
    kopf = (f"**News of the Week** ({zeitraum}, {len(woche)} stories from {len(quellen)} "
            f"sources):" if englisch else
            f"**Nachrichten der Woche** ({zeitraum}, {len(woche)} Meldungen aus {len(quellen)} "
            "Quellen):")
    teile = [kopf]
    mitte = _themen_wort(woche, englisch)
    if mitte:
        teile.append(mitte)
    teile.append("\n".join(_zeile(i, m, w, jetzt, englisch)
                           for i, (m, w) in enumerate(themen, 1)))
    if tage < TAGE:
        if englisch:
            reicht = "only the latest day" if tage == 1 else f"the last {tage} days"
            teile.append(f"The sources only show their latest stories, so this covers {reicht}, "
                         "not a full week.")
        else:
            reicht = "nur den letzten Tag" if tage == 1 else f"die letzten {tage} Tage"
            teile.append("Die Quellen zeigen nur ihre jüngsten Meldungen. Deshalb umfasst dieser "
                         f"Überblick {reicht}, nicht eine volle Woche.")
    teile.append("Say “More on number 2” and I'll summarise that article in detail."
                  if englisch else "Sag „Mehr zu Nummer 2“, dann fasse ich den Artikel genauer "
                  "zusammen.")
    return "\n\n".join(teile)


def vertiefen(text: str, ergebnis: dict[str, Any], jetzt: datetime | None, englisch: bool,
              seite: Seite | None = None,
              erlaubt: Callable[[str, dict[str, Any]], bool] | None = None,
              anzahl: int = 3) -> str:
    """Max: Zu den drei wichtigsten Themen der Woche kommt je ein Kernsatz aus dem Artikel.

    Nur Artikel der festen Quellen (nie eine andere Adresse); jeder Satz stammt aus dem
    Artikel und wird nicht umgeschrieben. Laesst sich ein Artikel nicht laden, fehlt sein Satz.
    """
    from aquaticy import schreiber, standard
    from aquaticy import zeit as zeit_mod

    jetzt = jetzt or zeit_mod.jetzt()
    themen, _, _ = auswahl(ergebnis, jetzt)
    if not themen:
        return text
    zeilen: list[str] = []
    gesehen: set[str] = set()
    for nr, (m, _) in enumerate(themen[:anzahl], 1):
        link = str(m.get("link") or "")
        quelle = nachrichten.quelle_zu_link(link)
        if not quelle or (erlaubt is not None and not erlaubt("fetch_page", {"url": link})):
            continue
        lesen: Seite = seite or partial(schreiber.seite_lesen,
                                        hosts=nachrichten.LINK_HOSTS[quelle])
        try:
            _, artikel = lesen(link)
        except Exception:
            continue
        saetze = schreiber.kernsaetze(artikel, anzahl=1, frage=str(m.get("titel") or ""),
                                      max_zeichen=320) if artikel else []
        if saetze and saetze[0] not in gesehen:
            gesehen.add(saetze[0])
            zeilen.append(f"{nr}. {standard._md(saetze[0])}")
    if not zeilen:
        return text
    kopf = ("**The three top topics in a sentence each** (from the articles):" if englisch
            else "**Die drei wichtigsten Themen in je einem Satz** (aus den Artikeln):")
    absaetze = text.split("\n\n")
    block = kopf + "\n" + "\n".join(zeilen)
    # Der letzte Absatz ist der Hinweis "Mehr zu Nummer 2" -- er bleibt ganz unten.
    return "\n\n".join([*absaetze[:-1], block, absaetze[-1]])


__all__ = ["auswahl", "ist_wochenfrage", "schreibe", "vertiefen"]

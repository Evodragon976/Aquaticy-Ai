"""Gedaechtnis fuer Aquaticy Standard und Max: Rueckbezuege im Gespraech (1.2.0).

Standard und Max sind keine Sprachmodelle -- aber sie lesen den ganzen Verlauf des Chats (nicht
nur die letzte Frage) und beziehen sich darauf:

* **Fragen zum Gespraech:** "Was habe ich vor 10 Nachrichten gefragt?", "Was war meine erste
  Frage?", "Wiederhole das", "Worueber haben wir gesprochen?", "Wie viele Fragen habe ich gestellt?"
* **Nachrichten nachfragen:** "Mehr zu Nummer 2", "Erzaehl mir mehr ueber die Ukraine-Meldung",
  "Mehr Nachrichten", "Und zu Gaza?" -- die Meldungen stehen nummeriert in der letzten Antwort.
* **Rechnen weiter:** "mal 3", "davon 20 Prozent" gelten fuer das letzte Ergebnis.
* **Ja nach einem Angebot:** "Moechtest du mehr dazu?" -> "ja".

Alles ist fest berechnet. Aus dem Verlauf werden nur Texte gelesen, die Aquaticy selbst geschrieben
hat oder die der Nutzer selbst eingegeben hat; Adressen gelten nur auf den Hosts der festen Quellen.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import unquote, urlsplit

MAX_VERLAUF = 400
ANGEBOT_DE = "Möchtest du mehr dazu? Sag „Mehr dazu“."
ANGEBOT_EN = "Want more on this? Say “More on this”."
_HINWEIS_ANFANG = ("\n\n*Übrigens:", "\n\n*Ich bin Aquaticy", "\n\n*Aquaticy Standard answers",
                   "\n\n*I am Aquaticy Max", "\n\n*Geschrieben von", "\n\n*Written by")
_ZAHLWORT = {"einer": 1, "einem": 1, "ein": 1, "zwei": 2, "drei": 3, "vier": 4, "fuenf": 5,
             "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zwoelf": 12,
             "fuenfzehn": 15, "zwanzig": 20}
_ORDINAL = {"erst": 1, "zweit": 2, "dritt": 3, "viert": 4, "fuenft": 5, "sechst": 6,
            "siebt": 7, "acht": 8, "neunt": 9, "zehnt": 10,
            "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6}
_STOPP = frozenset({
    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "und", "oder", "zu", "zur",
    "zum", "ueber", "von", "vom", "mit", "bei", "aus", "mehr", "dazu", "darueber", "davon",
    "erzaehl", "erzaehle", "mir", "bitte", "meldung", "nachricht", "nachrichten", "ich", "du",
    "was", "ist", "sind", "wie", "wer", "wo", "the", "about", "more", "tell", "me", "on", "of",
    "story", "news", "article", "artikel", "details", "genauer", "naeher", "erklaer", "erklaere",
    "ausfuehrlicher", "weitere", "weiteres", "infos", "info", "gibt", "es", "da", "dort", "hier",
    "passiert", "genau", "nummer", "punkt", "number", "item", "letzte", "erste", "zweite",
    "dritte", "vierte", "fuenfte", "sechste", "last", "first", "second", "third",
})


# -- Den Verlauf lesen ----------------------------------------------------------------------------

def nachrichten(verlauf: list[dict[str, Any]] | None) -> list[tuple[str, str]]:
    """(Rolle, Text) der Fragen und Antworten -- ohne System, Werkzeuge und leere Eintraege."""
    ergebnis: list[tuple[str, str]] = []
    for eintrag in (verlauf or [])[-MAX_VERLAUF:]:
        if not isinstance(eintrag, dict):
            continue
        rolle, inhalt = eintrag.get("role"), eintrag.get("content")
        if rolle in ("user", "assistant") and isinstance(inhalt, str) and inhalt.strip():
            ergebnis.append((str(rolle), inhalt.strip()))
    return ergebnis


def nutzerfragen(verlauf: list[dict[str, Any]] | None) -> list[str]:
    return [t for r, t in nachrichten(verlauf) if r == "user"]


def ohne_hinweis(text: str) -> str:
    """Eine Antwort ohne die Fusszeile ("Ich bin Aquaticy Standard ...")."""
    ende = len(text)
    for anfang in _HINWEIS_ANFANG:
        i = text.find(anfang)
        if i != -1:
            ende = min(ende, i)
    return text[:ende].strip()


def letzte_antwort(verlauf: list[dict[str, Any]] | None) -> str:
    for rolle, text in reversed(nachrichten(verlauf)):
        if rolle == "assistant":
            return text
    return ""


def _kurz(text: str, zeichen: int = 280) -> str:
    from aquaticy import schreiber

    return schreiber.kuerzen(re.sub(r"\s*\n+\s*", " ", text), zeichen)


def _md(text: str) -> str:
    return str(text).replace("[", "(").replace("]", ")")


_URL_ZEICHEN = ('(', ')', ' ', '"', "'", '<', '>', '`', '\\', '\n', '\r', '\t')


def md_url(link: object) -> str:
    """Die Adresse fuer einen Markdown-Link (20.2.2): nur https, sonst leer.

    Klammern, Leerraum und Anfuehrungszeichen werden kodiert. Vorher beendete ein ")" in der
    Adresse den Link zu frueh, und der Rest stand als Text in der Antwort.
    """
    text = str(link or "").strip()
    if not text.startswith("https://"):
        return ""
    for zeichen in _URL_ZEICHEN:
        text = text.replace(zeichen, f"%{ord(zeichen):02X}")
    return text


def _falten(text: str) -> str:
    from aquaticy import standard

    return standard.falten(text)


# -- Fragen zum Gespraech -------------------------------------------------------------------------

_ZAHL = r"(\d{1,3}|" + "|".join(_ZAHLWORT) + r")"
_RE_ZURUECK = re.compile(r"\bvor\s+" + _ZAHL + r"\s+(?:nachrichten|fragen|antworten|saetzen)\b")
_RE_ZURUECK_EN = re.compile(r"\b" + _ZAHL + r"\s+(?:messages|questions|answers)\s+ago\b")
_RE_LETZTE = re.compile(
    r"\bwas\s+(?:habe|hab)\s+ich\s+(?:\w+\s+){0,2}?(?:gerade|eben|zuletzt|vorhin|davor|vorher|"
    r"soeben)\s+(?:\w+\s+)?(?:gefragt|gesagt|geschrieben|gemeint)\b"
    r"|\bmeine\s+(?:letzte|vorherige|vorige)\s+(?:frage|nachricht)\b")
_RE_LETZTE_EN = re.compile(
    r"\bwhat\s+(?:did|have)\s+i\s+(?:just\s+|last\s+)?(?:ask|asked|say|said|write|wrote|type|typed)"
    r"\b|\bmy\s+(?:last|previous)\s+(?:question|message)\b")
#: 20.2.4: nur im eigenen Gespraech -- "Wer schickte die erste Nachricht per Telegraf?" und "Was war
#: das Ergebnis der Bundestagswahl?" sind Wissensfragen.
_SCHLUSS = (r"(?:\s+(?:noch\s*mal|nochmal|gerade|eben|vorhin|hier|im\s+chat|heute|davon|"
            r"von\s+vorhin|von\s+eben|bitte|denn|in\s+this\s+chat|again|here))*$")
_RE_ERSTE = re.compile(
    r"\bmeine\s+(?:erste|allererste)\s+(?:frage|nachricht)\b|^(?:was|wie)\s+(?:war|lautete)\s+"
    r"(?:die|deine|unsere)\s+(?:erste|allererste)\s+(?:frage|nachricht)" + _SCHLUSS
    + r"|^(?:die\s+)?erste\s+(?:frage|nachricht)" + _SCHLUSS + r"|\bwomit\s+haben\s+wir\s+"
    r"angefangen\b|\bwas\s+war\s+das\s+erste\s+(?:was|das)\s+ich\b")
_RE_ERSTE_EN = re.compile(r"\bmy\s+first\s+(?:question|message)\b|"
                          r"\bthe\s+first\s+(?:question|message)" + _SCHLUSS + r"|"
                          r"\bwhat\s+did\s+we\s+start\b")
_RE_WIEDERHOLEN = re.compile(
    r"^(?:bitte\s+)?(?:wiederhol\w*(?:\s+(?:das|es|dies|deine\s+antwort|die\s+antwort))?|"
    r"sag\s+(?:das|es|dies)\s+(?:bitte\s+)?noch\s*mal\w*|"
    r"(?:noch\s*mal|nochmal)(?:\s+bitte)?|wie\s+bitte|was\s+hast\s+du\s+(?:\w+\s+)?(?:gerade|eben|"
    r"vorhin|zuletzt)\s+(?:gesagt|geantwortet|geschrieben)|was\s+hast\s+du\s+(?:\w+\s+)?"
    r"(?:gesagt|geantwortet)|deine\s+(?:letzte|vorherige)\s+antwort)(?:\s+(?:bitte|mal))?$")
_RE_WIEDERHOLEN_EN = re.compile(
    r"^(?:please\s+)?(?:repeat(?:\s+(?:that|it|this|your\s+last\s+answer))?|say\s+(?:that|it)\s+"
    r"again|what\s+did\s+you\s+(?:just\s+)?say|come\s+again|pardon)(?:\s+please)?$")
_RE_GESPRAECH = re.compile(
    r"\bfass\w*\s+(?:unser\w*\s+|das\s+|den\s+)?(?:gespraech|chat|unterhaltung)\s+zusammen\b|"
    r"\bworueber\s+(?:haben|hatten)\s+wir\s+(?:\w+\s+)?(?:gesprochen|geredet|gechattet|"
    r"geschrieben)\b|\bwas\s+haben\s+wir\s+(?:\w+\s+)?(?:besprochen|gemacht|gesagt)\b|"
    r"\b(?:gespraechs|chat)verlauf\b")
_RE_GESPRAECH_EN = re.compile(
    r"\bwhat\s+(?:did|have)\s+we\s+(?:talk|speak|chat|discuss)\w*\b|"
    r"\bsummari[sz]e\s+(?:our|this|the)"
    r"\s+(?:conversation|chat)\b|\bchat\s+history\b")
_RE_ANZAHL = re.compile(
    r"\bwie\s*viele\s+(?:fragen|nachrichten)\s+(?:habe|hab)\s+ich\s+(?:\w+\s+){0,3}"
    r"(?:gestellt|geschrieben|geschickt|gesendet)\b")
_RE_ANZAHL_EN = re.compile(r"\bhow\s+many\s+(?:questions|messages)\s+(?:have|did)\s+i\b")
_RE_ERGEBNIS = re.compile(
    r"\b(?:was|wie)\s+war\s+(?:noch\s*mal\s+)?(?:das|die|der)\s+(?:letzte\s+)?"
    r"(?:ergebnis|zahl|summe|loesung|wert)" + _SCHLUSS)
_RE_ERGEBNIS_EN = re.compile(r"\bwhat\s+was\s+(?:the|that)\s+(?:last\s+)?"
                             r"(?:result|number|sum|answer)" + _SCHLUSS)


def _zahl(text: str) -> int:
    return int(text) if text.isdigit() else _ZAHLWORT.get(text, 0)


def _klar(text: str) -> str:
    """Markdown weglassen: Links werden zu ihrem Text, Fettdruck und Listenzeichen fallen weg."""
    text = re.sub(r"\[([^\]]*)\]\(https?://[^)\s]*\)", r"\1", text)
    # 20.2.5: nur echtes Markdown -- aus "Was ist 2*3?" wurde sonst im Zitat "Was ist 23?", aus
    # "my_func in C#" "myfunc in C".
    text = re.sub(r"(?m)^\s{0,3}(?:#{1,6}|>+)\s+", "", text)
    text = re.sub(r"(?<!\w)(\*{1,3}|_{1,3}|`+)(?=\S)(.+?)(?<=\S)\1(?!\w|\.\w)", r"\2", text)
    return re.sub(r"(?m)^\s*(?:[-•*]|\d+\.)\s+", "", text)


def _wortlaut(text: str, englisch: bool = False) -> str:
    inhalt = _md(_kurz(_klar(text)))
    return f"“{inhalt}”" if englisch else f"„{inhalt}“"


def meta(frage: str, kern: str, verlauf: list[dict[str, Any]] | None, englisch: bool) -> str:
    """Antwortet auf Fragen zum Gespraech selbst -- oder ""."""
    # "What was my first question?" -- "was" ist auch ein deutsches Wort: Die englischen Muster
    # entscheiden hier ueber die Sprache.
    englisch = englisch or any(m.search(kern) for m in (
        _RE_ZURUECK_EN, _RE_LETZTE_EN, _RE_ERSTE_EN, _RE_WIEDERHOLEN_EN, _RE_GESPRAECH_EN,
        _RE_ANZAHL_EN, _RE_ERGEBNIS_EN))
    paare = nachrichten(verlauf)
    fragen = [t for r, t in paare if r == "user"]
    antworten = [t for r, t in paare if r == "assistant"]
    leer = ("We have only just started – there's nothing to look back on yet." if englisch
            else "Wir haben gerade erst angefangen – da gibt es noch nichts zum Zurückblicken.")
    treffer = (_RE_ZURUECK_EN if englisch else _RE_ZURUECK).search(kern)
    if treffer and re.search(r"\b(?:was|welche|what)\b", kern):
        n = _zahl(treffer.group(1))
        nach_antwort = bool(re.search(r"\b(?:du|you)\b.*\b(?:gesagt|geantwortet|geschrieben|"
                                      r"said|answered|wrote)\b|\bantwort", kern))
        liste = antworten if nach_antwort else fragen
        if n < 1:
            return ""
        if not liste:
            return leer
        if n > len(liste):
            return (f"We haven't gone back that far: I only see {len(liste)} "
                    f"{'answers' if nach_antwort else 'messages from you'}." if englisch else
                    f"So weit reicht unser Gespräch nicht zurück: Ich sehe nur {len(liste)} "
                    f"{'Antworten von mir' if nach_antwort else 'Nachrichten von dir'}.")
        text = liste[-n]
        if nach_antwort:
            return (f"{n} answers ago I said: " if englisch else f"Vor {n} Antworten habe ich "
                    "gesagt: ") + _wortlaut(ohne_hinweis(text), englisch)
        i = len(fragen) - n
        folge = ""
        index = [k for k, (r, _) in enumerate(paare) if r == "user"][i]
        for r, t in paare[index + 1:]:
            if r == "assistant":
                folge = t
                break
        kopf = (f"{n} of your messages ago you wrote: " if englisch
                else f"Vor {n} Nachrichten von dir hast du geschrieben: ")
        rest = ((" My answer was: " if englisch else " Meine Antwort war: ")
                + _wortlaut(ohne_hinweis(folge), englisch)) if folge else ""
        return kopf + _wortlaut(text, englisch) + "." + rest
    if (_RE_ANZAHL_EN if englisch else _RE_ANZAHL).search(kern):
        n = len(fragen)
        if not n:
            return leer
        return (f"So far you have sent me {n} message{'s' if n != 1 else ''}." if englisch
                else f"Bisher hast du mir {n} Nachricht{'en' if n != 1 else ''} geschickt.")
    if (_RE_ERSTE_EN if englisch else _RE_ERSTE).search(kern):
        if not fragen:
            return leer
        return (("Your first message was: " if englisch else "Deine erste Nachricht war: ")
                + _wortlaut(fragen[0], englisch) + ".")
    if (_RE_LETZTE_EN if englisch else _RE_LETZTE).search(kern):
        if not fragen:
            return leer
        return (("Your last message before this one was: " if englisch
                 else "Deine letzte Nachricht davor war: ")
                + _wortlaut(fragen[-1], englisch) + ".")
    if (_RE_WIEDERHOLEN_EN if englisch else _RE_WIEDERHOLEN).search(kern):
        if not antworten:
            return leer
        return ohne_hinweis(antworten[-1]) or antworten[-1]
    if (_RE_GESPRAECH_EN if englisch else _RE_GESPRAECH).search(kern):
        if not fragen:
            return leer
        zeigen = fragen[-10:]
        start = len(fragen) - len(zeigen) + 1
        zeilen = "\n".join(f"{start + i}. {_md(_kurz(t, 110))}" for i, t in enumerate(zeigen))
        kopf = (f"**Our conversation** – you wrote {len(fragen)} message"
                f"{'s' if len(fragen) != 1 else ''}:" if englisch
                else f"**Unser Gespräch** – du hast {len(fragen)} Nachricht"
                     f"{'en' if len(fragen) != 1 else ''} geschickt:")
        mehr = ((f"\n\n(Showing the last {len(zeigen)}.)" if englisch
                 else f"\n\n(Gezeigt sind die letzten {len(zeigen)}.)")
                if len(fragen) > len(zeigen) else "")
        return f"{kopf}\n\n{zeilen}{mehr}"
    if (_RE_ERGEBNIS_EN if englisch else _RE_ERGEBNIS).search(kern):
        for text in reversed(antworten):
            zahl = _letzte_zahl(text)
            if zahl and len(text) < 240:
                return (f"The last result was **{zahl}**." if englisch
                         else f"Das letzte Ergebnis war **{zahl}**.")
        return ("I can't find a result to look back on." if englisch
                else "Ich finde kein Ergebnis zum Zurückblicken.")
    return ""


# -- Die Art der letzten Antwort -------------------------------------------------------------------

_NEWS_KOPF = re.compile(
    r"^\*\*(?:Die wichtigsten Nachrichten|Top news|Weitere Nachrichten|More news|"
    r"Nachrichten der Woche|News of the Week|Aktuelles zu "
    r"„(.+?)“|Latest on “(.+?)”)")
_NEWS_PUNKT = re.compile(
    r"(?m)^(\d{1,3})\.\s+\*\*\[(.+?)\]\((https://[^)\s]+)\)\*\*\s+\(([^)\n]*)\)")
_ARTIKEL_KOPF = re.compile(r"^\*\*\[(.+?)\]\((https://[^)\s]+)\)\*\*\s+\(([^)\n]*)\)")
_WIKI_LINK = re.compile(r"\[Wikipedia\]\((https://([a-z\-]{2,12})\.wikipedia\.org/wiki/[^)\s]+)\)")
_RECHERCHE_KOPF = re.compile(
    r"^\*\*(?:(?:Mehr zur )?Recherche zu „(.+?)“|(?:Research|More) on “(.+?)”)")
_FETT_ZAHL = re.compile(r"\*\*(-?\d[\d.]*(?:,\d+)*(?:\.\d+)?)\*\*")


def _letzte_zahl(text: str) -> str:
    treffer = _FETT_ZAHL.findall(text)
    return treffer[-1] if treffer else ""


def _liste(antwort: str, kopf: re.Match[str]) -> dict[str, Any]:
    punkte = [{"nr": int(n), "titel": t, "link": link, "quelle": q}
              for n, t, link, q in _NEWS_PUNKT.findall(antwort)]
    return {"thema": kopf.group(1) or kopf.group(2) or "", "punkte": punkte,
            "letzte": max((p["nr"] for p in punkte), default=0)}


#: Kurze Hinweise, die den Faden nicht abreissen lassen ("Mehr habe ich nicht", "Das stammt aus").
_NEBENBEI = re.compile(
    r"^(?:Mehr Meldungen habe ich gerade nicht|Mehr habe ich zu diesem Thema gerade nicht|"
    r"That's all the news|That's all I have on this topic|Das stammt aus dem Wikipedia-Artikel|"
    r"That comes from the Wikipedia article|Mehr steht dazu nicht im Artikel|"
    r"That's all the article says|Weitere Quellen dazu habe ich gerade nicht|"
    r"I have no further sources|"
    # 1.2.1: Antworten auf "Stimmt das?", "Warum?" und Fragen an Aquaticy selbst (selbst.py)
    r"Das steht im Wikipedia-Artikel|That's from the Wikipedia article|Das stammt von |"
    r"That's from |Jede Meldung nennt ihre Quelle|Each report names its source|"
    r"Die Links unter „Das sagen|The links under “What the sources|Die Zahl \(\*\*|"
    r"The number \(\*\*|Gründe kann ich nicht selbst|I can't work out reasons|"
    r"Umformulieren kann ich nicht|I can't rephrase|Ich antworte aus festen Regeln und offenen|"
    r"I answer from fixed rules and open|Hm, das kann ich ohne Sprachmodell|Das übersteigt leider|"
    r"Da muss ich passen|Dazu finde ich weder|Ich kann nicht sicher sagen, worauf|"
    r"Zu „[^“]{1,60}“ finde ich auf Wikipedia leider nichts|Sorry, I can't answer that|"
    r"I can't tell what “that” refers to|Das kann ich nicht beantworten – ich wähle|"
    r"I can't answer that – I only pick|Dazu kann ich nichts Neues sagen|"
    r"I can't add anything new|Sag mir, welche Meldung du meinst|"
    r"Tell me which story you mean|Die Meldung ist von|The story is from|"
    r"Ein Datum habe ich dazu nicht|I don't have a date for it|Das sagen andere Quellen|"
    r"\*\*Das sagen andere Quellen|\*\*What other sources say|"
    r"Zu dieser Meldung habe ich gerade keine andere Quelle|I have no other source on this|"
    r"Ich bin \*\*Aquaticy (?:Standard|Max)\*\* und "
    r"\*\*kein Sprachmodell|I'm \*\*Aquaticy (?:Standard|Max)\*\* and \*\*not a language)")


def nebenbei(antwort: str) -> bool:
    """Ist das nur ein kurzer Hinweis, keine Antwort mit Inhalt?"""
    return bool(_NEBENBEI.match(antwort.strip()))


def _letzte_inhalt(verlauf: list[dict[str, Any]] | None) -> str:
    """Die letzte Antwort mit Inhalt -- Hinweise wie "Mehr habe ich nicht" zaehlen nicht."""
    for rolle, text in reversed(nachrichten(verlauf)):
        if rolle == "assistant" and not _NEBENBEI.match(text.strip()):
            return text
    return ""


def gezeigte_hosts(verlauf: list[dict[str, Any]] | None, thema: str) -> set[str]:
    """Alle Hosts, die Aquaticy in Recherchen zu diesem Thema schon gezeigt hat."""
    hosts: set[str] = set()
    for rolle, text in nachrichten(verlauf)[-30:]:
        kopf = _RECHERCHE_KOPF.match(text) if rolle == "assistant" else None
        if kopf and (kopf.group(1) or kopf.group(2)) == thema:
            hosts |= {(urlsplit(u).hostname or "").lower() for u in re.findall(
                r"https://[^\s)\]]+", text)}
    return hosts


def letzte_art(verlauf: list[dict[str, Any]] | None) -> tuple[str, dict[str, Any]]:
    """Was die letzte Antwort war: Nachrichten, Wikipedia-Artikel, Recherche, Zahl -- oder ""."""
    antwort = _letzte_inhalt(verlauf)
    if not antwort:
        return "", {}
    kopf = _NEWS_KOPF.match(antwort)
    if kopf:
        return "nachrichten", _liste(antwort, kopf)
    detail = _ARTIKEL_KOPF.match(antwort)
    if detail:
        from aquaticy import nachrichten as nachrichten_mod

        if nachrichten_mod.quelle_zu_link(detail.group(2)):
            # Die Liste, aus der die Meldung stammt, steht weiter oben im Verlauf.
            daten: dict[str, Any] = {"thema": "", "punkte": [], "letzte": 0}
            for rolle, text in reversed(nachrichten(verlauf)[-24:]):
                kopf_alt = _NEWS_KOPF.match(text) if rolle == "assistant" else None
                if kopf_alt:
                    daten = _liste(text, kopf_alt)
                    break
            return "artikel", {**daten, "titel": detail.group(1), "link": detail.group(2),
                               "quelle": detail.group(3)}
    wiki = _WIKI_LINK.search(antwort)
    if wiki:
        titel = unquote(wiki.group(1).rsplit("/", 1)[1]).replace("_", " ")
        return "wissen", {"titel": titel, "sprache": wiki.group(2), "link": wiki.group(1),
                          "text": ohne_hinweis(antwort)}
    rech = _RECHERCHE_KOPF.match(antwort)
    if rech:
        return "recherche", {"thema": rech.group(1) or rech.group(2) or ""}
    if len(antwort) < 240 and _letzte_zahl(antwort):
        return "zahl", {"wert": _letzte_zahl(antwort)}
    return "sonst", {"text": antwort}


# -- Rechnen weiter ------------------------------------------------------------------------------

_OPERATION = {"mal": "mal", "x": "mal", "*": "mal", "plus": "plus", "+": "plus", "minus": "minus",
              "-": "minus", "durch": "durch", "geteilt durch": "durch", "/": "durch",
              "hoch": "hoch", "times": "mal", "divided by": "durch", "to the power of": "hoch"}
_RE_RECHNEN = re.compile(
    r"^(?:und\s+|and\s+|dann\s+|then\s+)?(?:das\s+|es\s+|davon\s+|that\s+|it\s+)?"
    r"(mal|plus|minus|durch|geteilt\s+durch|hoch|times|divided\s+by|to\s+the\s+power\s+of|[+\-*x/])"
    r"\s*(-?\d[\d.,]*)$")
_RE_PROZENT = re.compile(r"^(?:und\s+|and\s+)?(?:davon|of\s+that|of\s+it)\s+(\d[\d.,]*)\s*"
                         r"(?:%|prozent|percent)$")
_RE_DOPPELT = re.compile(r"^(?:und\s+)?(?:davon\s+)?(?:das\s+|die\s+)?"
                         r"(?:(doppelte)|(haelfte)|(dreifache)|"
                         r"(quadrat)|(wurzel))(?:\s+davon)?$")


_EN_ZEICHEN = {"mal": "times", "plus": "plus", "minus": "minus", "durch": "divided by",
               "hoch": "to the power of"}


def _englisch_gerechnet(kern: str, verlauf: list[dict[str, Any]] | None) -> bool:
    """Rechnet der Nutzer auf Englisch? Dann ist "5,000" fuenftausend (20.2.4)."""
    for text in [kern, *(_falten(f) for f in reversed(nutzerfragen(verlauf)[-6:]))]:
        if re.search(r"\b(?:times|divided|what|what's|how|much|percent|half|double|squared?|"
                     r"calculate|of\s+that)\b", text):
            return True
        if re.search(r"\b(?:mal|durch|geteilt|was|wie|ist|sind|davon|haelfte|doppelte|prozent|hoch|"
                     r"wurzel|rechne|berechne)\b", text):
            return False
    return False


def _plain(wert: str) -> str:
    """"1.440" -> "1440", "19,75" bleibt: so rechnet Standard es richtig."""
    if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+", wert):
        return wert.replace(".", "")
    return wert


def umschreiben(frage: str, kern: str, verlauf: list[dict[str, Any]] | None) -> str:
    """"mal 3" nach "**56**" -> "56 mal 3" -- sonst "" (dann bleibt die Frage, wie sie ist)."""
    art, daten = letzte_art(verlauf)
    if art != "zahl":
        return ""
    x = _plain(str(daten["wert"]))
    en = _englisch_gerechnet(kern, verlauf)
    treffer = _RE_RECHNEN.match(kern)
    if treffer:
        op = _OPERATION.get(re.sub(r"\s+", " ", treffer.group(1)), "")
        if en and op:
            # 20.2.4: "What is 2,500 times 2?" -> 5,000, dann "plus 1" -> vorher 6.
            return f"What is {daten['wert']} {_EN_ZEICHEN[op]} {treffer.group(2)}?"
        return f"{x} {op} {treffer.group(2)}" if op else ""
    treffer = _RE_PROZENT.match(kern)
    if treffer:
        if en:
            return f"What is {treffer.group(1)}% of {daten['wert']}?"
        return f"{treffer.group(1)} Prozent von {x}"
    treffer = _RE_DOPPELT.match(kern)
    if treffer:
        if treffer.group(1):
            return f"{x} mal 2"
        if treffer.group(2):
            return f"{x} durch 2"
        if treffer.group(3):
            return f"{x} mal 3"
        if treffer.group(4):
            return f"{x} hoch 2"
        return f"Wurzel aus {x}"
    return ""


# -- Nachrichten nachfragen ------------------------------------------------------------------------

_RE_MEHR = re.compile(
    r"\b(?:mehr|weiter\w*|naeher|genauer|ausfuehrlich\w*|detail\w*|einzelheiten|hintergrund\w*|"
    r"infos?|informationen|erzaehl\w*|erklaer\w*|berichte\w*|erfahren|lesen|zusammenfass\w*|"
    r"zusammen|more|tell|explain|elaborate|expand|summari[sz]e|read|about)\b")
_RE_PASSIERT = re.compile(r"\b(?:was\s+ist\s+(?:\w+\s+){0,4}passiert|worum\s+geht\s+es|"
                          r"was\s+steckt\s+dahinter|was\s+genau|what\s+happened|"
                          r"what'?s\s+it\s+about)\b")
_RE_BEZUG = re.compile(
    r"\b(?:dazu|darueber|davon|dieser?\s+(?:meldung|nachricht)|der\s+(?:meldung|nachricht)|"
    r"die\s+(?:meldung|nachricht)|nummer\s*\d|nr\.?\s*\d|punkt\s*\d|number\s*\d|"
    r"(?:erste|zweite|dritte|vierte|fuenfte|sechste|siebte|achte|neunte|zehnte|letzte)[nrsm]?\b|"
    r"first|second|third|fourth|fifth|sixth|last|this\s+(?:story|one|article)|"
    r"that\s+(?:story|one))")
_RE_MEHR_NACHRICHTEN = re.compile(
    r"\b(?:mehr|weitere|noch\s+mehr|andere|naechste|restliche)\s+(?:nachrichten|meldungen|"
    r"schlagzeilen|news|stories|headlines)\b|\bwas\s+gibt\s+es\s+(?:sonst\s+)?noch\b|"
    r"\bnoch\s+was\s+(?:neues|anderes)\b|\bmore\s+(?:news|stories|headlines)\b|"
    r"\bwhat\s+else\s+is\s+(?:new|happening)\b")
_RE_UND_THEMA = re.compile(
    r"^(?:(?:und|auch|and|also)\s+)?(?:was\s+ist\s+mit|wie\s+sieht\s+es\s+(?:mit|bei)|"
    r"what\s+about|how\s+about)\s+(?:dem\s+|der\s+|den\s+|die\s+|das\s+|the\s+)?(.{3,50})$"
    r"|^(?:und|auch|and|also)\s+(?:zu|zum|zur|ueber|about)\s+(?:dem\s+|der\s+|den\s+|die\s+|"
    r"das\s+|the\s+)?(.{3,50})$|^(?:gibt\s+es\s+(?:auch\s+)?(?:was|nachrichten|neuigkeiten)\s+"
    r"(?:zu|zum|zur|ueber)\s+(?:dem\s+|der\s+|den\s+|die\s+|das\s+)?(.{3,50}))$")
_RE_EIN_WORT_THEMA = re.compile(r"^(?:und\s+)?(?:was\s+ist\s+mit\s+)?([a-z][a-z\- ]{2,30})$")


def _ziel(kern: str, punkte: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, bool]:
    """Die gemeinte Meldung -- und ob sie sicher ist (sonst nehmen wir die erste)."""
    if not punkte:
        return None, False
    nummer = re.search(r"\b(?:nummer|nr\.?|punkt|meldung|nachricht|number|no\.?|item|story)\s*"
                       r"(\d{1,3})\b", kern) or re.search(r"\b(?:zu|zum|ueber|on)\s+(\d{1,3})\b",
                                                          kern)
    if nummer:
        for p in punkte:
            if p["nr"] == int(nummer.group(1)):
                return p, True
        return None, True
    if re.search(r"\b(?:letzte[nrsm]?|last)\b", kern):
        return punkte[-1], True
    for wort, nr in _ORDINAL.items():
        if re.search(rf"\b{wort}[a-z]*\b", kern) and not re.search(r"\bnoch\s+einmal\b", kern):
            for p in punkte:
                if p["nr"] == punkt_nr_ab(punkte, nr):
                    return p, True
    for p in punkte:
        name = _falten(str(p.get("quelle", "")).split(",")[0])
        if len(name) >= 3 and re.search(rf"\b{re.escape(name)}\b", kern) and (
                len(name) >= 4 or re.search(rf"\b(?:von|vom|bei|aus|from|by)\s+(?:der\s+|dem\s+)?"
                                            rf"{re.escape(name)}\b", kern)):
            return p, True
    woerter = {w[:6] for w in re.findall(r"[a-z]{4,}", kern) if w not in _STOPP}
    beste, bester = None, 0
    for p in punkte:
        stamm = {w[:6] for w in re.findall(r"[a-z]{4,}", _falten(p["titel"]))}
        treffer = len(woerter & stamm)
        if treffer > bester:
            beste, bester = p, treffer
    if beste is not None:
        return beste, True
    return punkte[0], False


def punkt_nr_ab(punkte: list[dict[str, Any]], ordnungszahl: int) -> int:
    """Die n-te Meldung der Liste -- ihre Nummer (die Liste kann bei 7 beginnen)."""
    return punkte[ordnungszahl - 1]["nr"] if 0 < ordnungszahl <= len(punkte) else -1


def _thema_wort(kern: str) -> str:
    woerter = [w for w in re.findall(r"[a-z]{4,}", kern) if w not in _STOPP]
    return " ".join(woerter[:3])


_RE_WANN = re.compile(
    r"^(?:und\s+)?(?:wann\s+(?:ist|war|wurde|kam)\s+(?:das|es|dies)(?:\s+\w+)?|"
    r"wie\s+alt\s+ist\s+(?:die|diese)\s+(?:meldung|nachricht)|"
    r"when\s+(?:did\s+(?:that|this|it)\s+happen|was\s+(?:that|this)(?:\s+\w+)?|is\s+this\s+from))$")
_RE_ANDERE = re.compile(
    r"\b(?:andere[nr]?\s+(?:quellen|medien|zeitungen|berichte|meldungen)|weitere\s+quellen|"
    r"was\s+sagen\s+(?:die\s+)?anderen?|berichten\s+(?:auch\s+)?andere|"
    r"what\s+do\s+other\s+(?:sources|outlets|papers)\s+say|other\s+(?:sources|outlets)|"
    r"anderen\s+sagen)\b")
_RE_KUERZER_ARTIKEL = re.compile(
    r"^(?:und\s+)?(?:fass\s+(?:das|es|ihn)\s+)?(?:bitte\s+)?(?:noch\s+)?(?:kuerzer|kurz)"
    r"(?:\s+zusammen)?$|^(?:fass\s+(?:das|es)\s+)?in\s+einem\s+satz(?:\s+zusammen)?$|"
    r"^(?:shorter|in\s+one\s+sentence|sum\s+(?:it|that)\s+up)$")


_RE_EINFACHER_ARTIKEL = re.compile(
    r"^(?:und\s+)?(?:kannst\s+du\s+(?:mir\s+)?(?:das|es|den\s+artikel|die\s+meldung)\s+)?"
    r"(?:bitte\s+)?(?:(?:schreib|erklaer|erzaehl|sag|fass|formulier)\w*\s+(?:mir\s+)?"
    r"(?:das|es|den\s+artikel|die\s+meldung|die\s+nachricht)?\s*)?(?:noch\s+)?(?:bitte\s+)?"
    r"(?:einfacher|leichter|verstaendlicher|simpler|kindgerecht|in\s+einfacher\s+sprache|"
    r"in\s+leichter\s+sprache|fuer\s+kinder|so\s+dass\s+ich\s+es\s+verstehe)"
    r"(?:\s+(?:zusammen|erklaeren|schreiben|formulieren|sagen|bitte))*$|"
    r"^(?:bitte\s+)?erklaer\w*\s+(?:mir\s+)?(?:das|es|den\s+artikel|die\s+meldung|die\s+"
    r"nachricht)(?:\s+(?:bitte|genauer|nochmal))?$|"
    r"^(?:kannst\s+du\s+(?:mir\s+)?(?:das|es|den\s+artikel|die\s+meldung)\s+erklaeren)$|"
    r"^(?:explain\s+(?:it|that|this|the\s+article)(?:\s+(?:simply|more\s+simply|to\s+me))?|"
    r"(?:say|write)\s+(?:it|that)\s+(?:more\s+)?simply|simpler(?:\s+please)?|"
    r"in\s+simple\s+(?:words|terms)|eli5)$")
_EINFACH_WEG = re.compile(
    r"^(?:Quelle|Source|Sag |Say |Geschrieben von|Written by|Den ganzen Artikel|I couldn|"
    r"In der Meldung steht|The story says|Umformulieren|I can't rephrase)")
_SCHWER = re.compile(r"\b(?:[A-ZÄÖÜ][a-zäöüß]{10,}|[A-ZÄÖÜ]{3,5})\b")


def _einfacher(daten: dict[str, Any], verlauf: list[dict[str, Any]] | None, englisch: bool,
               holen: Callable[[str], Any] | None) -> str:
    """"Erklaer das einfacher" zu einem Artikel (1.4.2): die einfachsten Saetze daraus, dazu
    schwierige Woerter mit dem ersten Satz aus Wikipedia. Nichts wird umgeschrieben."""
    from aquaticy import schreiber, standard

    titel = _md(str(daten.get("titel") or ""))
    link = str(daten.get("link") or "")
    quelle = _md(str(daten.get("quelle") or "").split(",")[0].strip())
    roh = ohne_hinweis(_letzte_inhalt(verlauf))
    zeilen = [z for z in roh.splitlines()[1:] if not _EINFACH_WEG.match(_klar(z).strip("- *"))]
    klar = re.sub(r"(?m)^\s*(?:Kurz gesagt|In short|Die Einzelheiten|The details|Kürzer|"
                  r"Shorter):\s*", "", _klar("\n".join(zeilen)))
    saetze = [x for x in schreiber.saetze(klar, kurz=25) if not _EINFACH_WEG.match(x)]
    if not saetze:
        return ""

    def schwere(satz: str) -> float:
        woerter = satz.split()
        return (len(woerter) + 3 * sum(1 for w in woerter if len(w.strip(".,;:!?")) > 12)
                + 2 * len(re.findall(r"\d[\d.,]*", satz)) + 4 * satz.count("("))

    wahl = sorted(sorted(saetze, key=schwere)[:3], key=saetze.index)
    teile = [f"**[{titel}]({md_url(link)})** ({quelle})",
             ("**Put simply** (the simplest sentences from the article):\n" if englisch else
              "**Einfacher gesagt** (die einfachsten Sätze aus dem Artikel):\n")
             + "\n".join(f"- {_md(x)}" for x in wahl)]
    begriffe: list[str] = []
    if holen is not None:
        gesehen: set[str] = set()
        kandidaten = [w for w in _SCHWER.findall(" ".join(saetze)) if w.lower() not in gesehen]
        for wort in sorted(dict.fromkeys(kandidaten), key=lambda w: -len(w))[:4]:
            if len(begriffe) >= 2:
                break
            try:
                text = standard.wissen(wort, holen, "en" if englisch else "de")
            except Exception:
                text = ""
            treffer = re.match(r"^\*\*(.+?):\*\*\s*(.+?)\n\n", text or "", re.DOTALL)
            wiki = _WIKI_LINK.search(text or "")
            if not treffer or not wiki:
                continue
            erster = (schreiber.saetze(treffer.group(2), kurz=20) or [treffer.group(2)])[0]
            begriffe.append(f"- **{_md(wort)}:** {_md(schreiber.kuerzen(erster, 220))} "
                            f"([Wikipedia]({wiki.group(1)}))")
            gesehen.add(wort.lower())
    if begriffe:
        teile.append(("**Difficult words:**\n" if englisch else "**Schwierige Wörter:**\n")
                     + "\n".join(begriffe))
    teile.append("*I can't rephrase – I pick the simplest sentences and explain difficult words "
                 "with Wikipedia.*" if englisch else
                 "*Umformulieren kann ich nicht – ich wähle die einfachsten Sätze aus und erkläre "
                 "schwierige Wörter mit Wikipedia.*")
    return "\n\n".join(teile)


def _artikel_frage(kern: str, daten: dict[str, Any], englisch: bool,
                   hole: Callable[[], dict[str, Any]], jetzt: datetime | None,
                   verlauf: list[dict[str, Any]] | None,
                   holen: Callable[[str], Any] | None = None) -> str:
    """Kurze Fragen zum gerade gezeigten Artikel: "Wann?", "Andere Quellen?", "Kuerzer"."""
    from aquaticy import standard

    link = str(daten.get("link") or "")
    if len(kern) > 70:
        return ""
    if _RE_EINFACHER_ARTIKEL.search(kern):
        # Die englischen Formen entscheiden die Sprache -- "Explain it more simply" ist englisch.
        englisch = englisch or bool(re.match(r"(?:explain|say|write|simpler|in\s+simple|eli5)",
                                             kern))
        return _einfacher(daten, verlauf, englisch, holen)
    if _RE_WANN.match(kern):
        punkt = next((p for p in daten.get("punkte", []) if p.get("link") == link), None)
        quelle = str((punkt or {}).get("quelle") or daten.get("quelle") or "")
        if "," in quelle:
            quelle = quelle.rstrip(".")
            return (f"The story is from {_md(quelle)}." if englisch
                    else f"Die Meldung ist von {_md(quelle)}.")
        return (f"I don't have a date for it. The article may show one: [{_md(quelle or 'Source')}]"
                f"({link})" if englisch else
                f"Ein Datum habe ich dazu nicht. Vielleicht steht es im Artikel: "
                f"[{_md(quelle or 'Quelle')}]({md_url(link)})")
    if _RE_ANDERE.search(kern):
        from aquaticy import zeit as zeit_mod

        eigene = str(daten.get("quelle") or "").split(",")[0].strip()
        andere = [m for m in standard._verwandte(hole(), str(daten.get("titel") or ""), link)
                  if str(m.get("quelle_name") or "") != eigene]
        if not andere:
            return ("I have no other source on this story right now." if englisch
                    else "Zu dieser Meldung habe ich gerade keine andere Quelle.")
        jetzt = jetzt or zeit_mod.jetzt()
        kopf = "**What other sources say:**" if englisch else "**Das sagen andere Quellen:**"
        return kopf + "\n" + "\n".join(standard._meldungszeile(m, jetzt, englisch)
                                        for m in andere)
    if _RE_KUERZER_ARTIKEL.match(kern):
        text = ohne_hinweis(_letzte_inhalt(verlauf))
        treffer = re.search(r"\*\*(?:Kurz gesagt|In short):\*\*\s*(.+)", text)
        if treffer:
            satz = _md(treffer.group(1).strip().split("\n")[0])
            titel = _md(str(daten.get("titel") or ""))
            quelle = _md(str(daten.get("quelle") or "").split(",")[0].strip())
            # Der Kopf bleibt wie bei jedem Artikel -- so geht "Mehr dazu" danach weiter.
            return f"**[{titel}]({md_url(link)})** ({quelle})\n\n{satz}"
    return ""


def _nachrichten_folge(frage: str, kern: str, art: str, daten: dict[str, Any], englisch: bool,
                       liefern: Callable[[str], dict[str, Any]] | None,
                       seite: Callable[[str], tuple[str, str]] | None,
                       jetzt: datetime | None, verlauf: list[dict[str, Any]] | None,
                       holen: Callable[[str], Any] | None = None) -> str:
    from aquaticy import standard

    sprache = "en" if englisch else "de"
    punkte = daten["punkte"]
    thema = str(daten.get("thema") or "")

    def hole() -> dict[str, Any]:
        if liefern is None:
            return {"meldungen": []}
        try:
            return liefern(sprache)
        except Exception:
            return {"meldungen": []}

    if art == "artikel":
        text = _artikel_frage(kern, daten, englisch, hole, jetzt, verlauf, holen)
        if text:
            return text
    if _RE_MEHR_NACHRICHTEN.search(kern):
        return standard.schreibe_nachrichten(hole(), sprache, thema, jetzt, ab=daten["letzte"])
    neu = _RE_UND_THEMA.match(kern)
    if neu and not _RE_BEZUG.search(kern):
        gemeint = next((g for g in neu.groups() if g), "").strip(" .,!?")
        if gemeint and gemeint not in standard._NEWS_ALLGEMEIN:
            ergebnis = hole()
            # Nur wenn es Meldungen dazu gibt: "Was ist mit dem Wetter?" meint oft etwas anderes.
            if any(standard._passt_zum_thema(m, gemeint)
                   for m in ergebnis.get("meldungen", []) if isinstance(m, dict)):
                return standard.schreibe_nachrichten(
                    ergebnis, sprache, standard.original(frage, gemeint), jetzt)
    bezug = bool(_RE_BEZUG.search(kern))
    ziel, sicher = _ziel(kern, punkte)
    schon = ""
    if art == "artikel" and not sicher:
        # Ohne Ziel meint "mehr dazu" den Artikel, um den es gerade geht.
        ziel = {"nr": 0, "titel": daten["titel"], "link": daten["link"],
                "quelle": daten["quelle"]}
        sicher = True
        schon = " ".join(t for r, t in nachrichten(verlauf)[-24:]
                         if r == "assistant" and daten["link"] in t)
    wuensche = bool(_RE_MEHR.search(kern) or _RE_PASSIERT.search(kern))
    stichwort = ziel is not None and sicher and not re.search(
        r"\b(?:nummer|nr|punkt|number)\b", kern) and bool(_thema_wort(kern))
    if not (wuensche and (bezug or stichwort or sicher or len(kern.split()) <= 4)):
        return ""
    if ziel is None and not punkte:
        return ""
    if ziel is None:
        return (f"I don't see a story with that number. Choose a number from 1 to "
                f"{punkte[-1]['nr']}." if englisch else
                f"Diese Nummer sehe ich nicht. Wähle eine Zahl von {punkte[0]['nr']} bis "
                f"{punkte[-1]['nr']}.")
    # Ein Stichwort, das auf mehrere Meldungen passt ("die Ukraine"): ein Themenueberblick.
    if stichwort and not bezug:
        wort = _thema_wort(kern)
        treffer = [p for p in punkte if any(w[:6] in _falten(p["titel"]) for w in wort.split())]
        if len(treffer) >= 2:
            ergebnis = hole()
            text = standard.schreibe_nachrichten(
                ergebnis, sprache, standard.original(frage, wort.split()[0]), jetzt)
            if "habe gerade keine" not in text and "found no current" not in text:
                return text
    return standard.meldung_vertiefen(ziel, sprache, seite, hole() if liefern else None, jetzt,
                                      geraten=not sicher and len(punkte) > 1, schon=schon)


# -- Der Einstieg ----------------------------------------------------------------------------------

JA = frozenset({"ja", "ja bitte", "gern", "gerne", "ja gerne", "ja gern", "ok", "okay", "klar",
                 "ja klar", "mach das", "bitte", "unbedingt", "sehr gern", "yes", "yes please",
                 "sure", "please", "go on", "go ahead", "yep", "yeah", "mehr", "weiter",
                 "und weiter", "erzaehl weiter", "mach weiter", "continue"})


def als_mehr(kern: str, verlauf: list[dict[str, Any]] | None) -> str:
    """"ja" nach einem Angebot -> "mehr dazu". Sonst der unveraenderte Text."""
    if kern in JA and (ANGEBOT_DE in letzte_antwort(verlauf) or ANGEBOT_EN in
                        letzte_antwort(verlauf)):
        return "mehr dazu"
    return kern


_BLOSS_MEHR = re.compile(
    r"^(?:erzaehl\w*\s+(?:mir\s+)?|sag\s+(?:mir\s+)?|zeig\w*\s+(?:mir\s+)?|tell\s+me\s+)?"
    r"(?:mehr|weiter|noch\s+mehr|more|details?)(?:\s+(?:dazu|darueber|davon|about\s+(?:it|that)|"
    r"on\s+(?:it|that|this)))?$|^(?:und\s+)?weiter$|^go\s+on$|^continue$")


_BLOSS_MEHR_EN = re.compile(
    r"^(?:tell\s+me\s+)?(?:more|details?)(?:\s+(?:about|on)\s+(?:it|that|this))?$|^go\s+on$|"
    r"^continue$")


def antwort(frage: str, kern: str, verlauf: list[dict[str, Any]] | None, englisch: bool, *,
            liefern: Callable[[str], dict[str, Any]] | None = None,
            seite: Callable[[str], tuple[str, str]] | None = None,
            holen: Callable[[str], Any] | None = None,
            jetzt: datetime | None = None) -> str:
    """Die Antwort aus dem Gespraech -- oder "", wenn die Frage nichts mit dem Verlauf zu tun hat.
    """
    if _BLOSS_MEHR.match(kern) and letzte_art(verlauf)[0] not in (
            "nachrichten", "artikel", "wissen", "recherche"):
        englisch = englisch or bool(_BLOSS_MEHR_EN.match(kern))
        return ("What would you like to know more about? Name the topic or ask a question."
                if englisch else "Wozu möchtest du mehr wissen? Nenn mir das Thema oder stell "
                "eine Frage.")
    # 20.2.4: auch ohne Verlauf -- "Was war meine erste Frage?" ging als erste Nachricht an
    # Wikipedia.
    text = meta(frage, kern, verlauf, englisch)
    if text:
        return text
    if not nachrichten(verlauf):
        return ""
    kern = als_mehr(kern, verlauf)
    art, daten = letzte_art(verlauf)
    if art in ("nachrichten", "artikel") and (daten.get("punkte") or art == "artikel"):
        text = _nachrichten_folge(frage, kern, art, daten, englisch, liefern, seite, jetzt,
                                  verlauf, holen)
        if text:
            return text
    if art in ("wissen", "recherche"):
        from aquaticy import wissensantwort

        return wissensantwort.folge(frage, kern, art, daten, verlauf, englisch, holen)
    return ""

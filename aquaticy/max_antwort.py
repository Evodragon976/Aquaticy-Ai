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
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from aquaticy import schreiber, standard

MODEL_ID = "aquaticy/max"
LABEL = "Aquaticy Max"

MAX_SEITEN = 3
ZEIT_RECHERCHE = 18.0
MIN_TEXT = 150

HINWEIS = ("\n\n*Ich bin Aquaticy Max und arbeite ohne Sprachmodell: Ich suche, lese, wähle "
           "Sätze aus und fülle Vorlagen. Frei formulieren oder erfinden kann ich nicht. Das "
           "geht mit einem anderen Modell aus der Modell-Auswahl.*")
HINWEIS_EN = ("\n\n*I am Aquaticy Max and work without a language model: I search, read, pick "
              "sentences and fill templates. I can't write freely or make things up. That needs "
              "another model from the model picker.*")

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
    re.compile(r"^\s*(?:was\s+ist\s+)?(?:der\s+)?unterschied(?:e)?\s+zwischen\s+(.{2,80}?)\s+"
               r"und\s+(.{2,80})$", re.IGNORECASE),
    re.compile(r"^\s*compare\s+(.{2,80}?)\s+(?:with|and|to|vs\.?|versus)\s+(.{2,80})$",
               re.IGNORECASE),
    re.compile(r"^\s*(?:what(?:'s|\s+is)\s+the\s+)?difference\s+between\s+(.{2,80}?)\s+and\s+"
               r"(.{2,80})$", re.IGNORECASE),
)
_SCHREIB = re.compile(r"\b(?:schreib|verfass|erstell|entwirf|entwerf|formulier|setz\s+\w+\s+auf|"
                      r"write|draft|compose|create)\w*\b")
#: kind -> (Muster in gefalteter Frage DE/EN)
_ARTEN = (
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
    sicher = str(url)
    for zeichen in ('(', ')', ' ', '"', "'", '<', '>', '`', '\\', '\n', '\r', '\t'):
        sicher = sicher.replace(zeichen, f"%{ord(zeichen):02X}")
    if not sicher.startswith("https://"):
        return _md(titel)
    return f"[{_md(titel) or _md(urlsplit(url).hostname or '')}]({sicher})"


_EN_ANFANG = frozenset({"summarize", "summarise", "summary", "shorten", "condense", "research",
                        "compare", "draft", "write", "search", "look", "keywords", "bullet",
                        "what", "can", "how", "please"})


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
    if text.endswith(standard.KEY_HINT):
        return text[:-len(standard.KEY_HINT)] + HINWEIS
    if text.endswith(standard.KEY_HINT_EN):
        return text[:-len(standard.KEY_HINT_EN)] + HINWEIS_EN
    return text


# -- Text bearbeiten -----------------------------------------------------------------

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
        punkte = schreiber.stichpunkte(text, 5)
        return ("**Key points:**\n" if englisch else "**Stichpunkte:**\n") + "\n".join(
            f"- {_md(p)}" for p in punkte) + _fuss(englisch)
    if art == "kuerzen":
        anzahl = max(2, min(8, round(len(saetze) * 0.35)))
        kurz = " ".join(schreiber.kernsaetze(text, anzahl))
        return ("**Shortened:**\n\n" if englisch else "**Gekürzt:**\n\n") + kurz + _fuss(englisch)
    kurz = schreiber.zusammenfassung(text, 3)
    return ("**Summary:**\n\n" if englisch else "**Zusammenfassung:**\n\n") + kurz + _fuss(englisch)


# -- Webseite ------------------------------------------------------------------------

def _gesperrt(englisch: bool) -> str:
    return ("I'm not allowed to read web pages or search the web in this chat."
            if englisch else
            "Das darf ich in diesem Chat nicht: Webseiten lesen und im Netz suchen sind "
            "gesperrt.")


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
            return list(search_web(frage, count=6, country="de" if sprache == "de" else "us",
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


def _recherche(thema: str, englisch: bool, suche: Suche | None, seite: Seite | None,
               erlaubt: Erlaubt | None = None) -> str:
    sprache = "en" if englisch else "de"
    if erlaubt is not None and not erlaubt("web_search", {"query": thema}):
        return _gesperrt(englisch)
    treffer = (suche or _suche_standard(sprache))(thema)
    wahl: list[Any] = []
    gesehen: set[str] = set()
    for t in treffer:
        url = str(getattr(t, "url", "") or (t.get("url") if isinstance(t, dict) else ""))
        host = (urlsplit(url).hostname or "").lower() if url.startswith("https://") else ""
        if host and host not in gesehen:
            gesehen.add(host)
            wahl.append(t)
        if len(wahl) >= MAX_SEITEN:
            break
    if not wahl:
        return (f"I found nothing online for “{_md(thema)}” right now. Try other words."
                if englisch else
                f"Zu „{_md(thema)}“ habe ich im Netz gerade nichts gefunden. Probier andere "
                "Wörter.")
    echt_lesen = seite or (lambda url: schreiber.seite_lesen(url))

    def lesen(url: str) -> tuple[str, str]:
        if erlaubt is not None and not erlaubt("fetch_page", {"url": url}):
            return "", ""
        return echt_lesen(url)

    def feld(t: Any, name: str) -> str:
        return str(getattr(t, name, "") or (t.get(name) if isinstance(t, dict) else "") or "")

    ergebnisse: dict[int, tuple[str, list[str]]] = {}
    pool = ThreadPoolExecutor(max_workers=MAX_SEITEN)
    try:
        arbeit = {pool.submit(lesen, feld(t, "url")): i for i, t in enumerate(wahl)}
        try:
            for fertig in as_completed(arbeit, timeout=ZEIT_RECHERCHE):
                try:
                    titel, text = fertig.result()
                except Exception:
                    continue
                satz = schreiber.kernsaetze(text, 2, frage=thema, max_zeichen=420) if text else []
                ergebnisse[arbeit[fertig]] = (titel, satz)
        except TimeoutError:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    zeilen: list[str] = []
    gelesen = 0
    for i, t in enumerate(wahl):
        titel, saetze = ergebnisse.get(i, ("", []))
        url = feld(t, "url")
        name = feld(t, "title") or titel or url
        if saetze:
            gelesen += 1
            inhalt = " ".join(saetze)
        else:
            snippet = feld(t, "snippet")
            inhalt = (schreiber.kuerzen(snippet, 300) + (" *(only the search snippet)*" if englisch
                                                          else " *(nur der Suchtext)*")
                      if snippet else "")
        host = urlsplit(url).hostname or ""
        zeilen.append(f"- **{_link(name, url)}** ({_md(host)})" + (f"\n  {_md(inhalt)}" if inhalt
                                                                     else ""))
    if englisch:
        kopf = f"**Research on “{_md(thema)}”** – I read {gelesen} of {len(wahl)} pages:\n\n"
        fuss = ("\n\n*Sentences picked from the pages, not rewritten. Check important facts in "
                "the sources.*")
    else:
        kopf = f"**Recherche zu „{_md(thema)}“** – {gelesen} von {len(wahl)} Seiten gelesen:\n\n"
        fuss = ("\n\n*Sätze aus den Seiten ausgewählt, nicht umgeschrieben. Prüf wichtige "
                "Angaben in den Quellen.*")
    return kopf + "\n".join(zeilen) + fuss


# -- Vergleich -----------------------------------------------------------------------

def _vergleich(a: str, b: str, englisch: bool, holen: Any) -> str:
    sprache = "en" if englisch else "de"
    ein = standard.wissen(a, holen, sprache)
    zwei = standard.wissen(b, holen, sprache)
    if not ein or not zwei or "gibt es mehrere" in ein + zwei or "several meanings" in ein + zwei:
        return ""
    wa = set(schreiber.schluesselwoerter(ein, 12))
    wb = set(schreiber.schluesselwoerter(zwei, 12))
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
        "{absender}\n[Straße, PLZ Ort]\n\n{empfaenger}\n[Straße, PLZ Ort]\n\n{ort}, {datum}\n\n"
        "Betreff: Kündigung{kw}\n\n{anrede},\n\n"
        "hiermit kündige ich meinen Vertrag{kw} fristgerecht zum [Datum], hilfsweise zum "
        "nächstmöglichen "
        "Zeitpunkt.\n\nBitte bestätigen Sie mir die Kündigung und das Ende der Laufzeit "
        "schriftlich.\n\nMit freundlichen Grüßen\n\n{absender_kurz}")),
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
    "glueckwunsch": ("Glückwunsch", (
        "{anrede},\n\nherzlichen Glückwunsch {was}! [Ein persönlicher Satz dazu.]\n\n"
        "Für die Zukunft wünsche ich dir alles Gute.\n\nViele Grüße\n{absender_kurz}")),
}
_EN: dict[str, tuple[str, str]] = {
    "kuendigung": ("Resignation", (
        "{absender}\n[Street, ZIP City]\n\n{empfaenger}\n\n{datum}\n\nSubject: Resignation\n\n"
        "{anrede},\n\nI am writing to resign{kw}, effective [date], or the earliest "
        "possible date.\n\nPlease confirm receipt in writing.\n\nSincerely,\n{absender_kurz}")),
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
    "dank": ("Thank-you note", (
        "{anrede},\n\nThank you {was}. [One or two sentences on what helped.]\n\n"
        "I truly appreciate it.\n\nBest,\n{absender_kurz}")),
}
_WAS_VORLAGE = re.compile(
    r"\b((?:wegen|fuer|für|als|zum|zur|zu|bei|ueber|über|for|as|about)\s+.{3,70}?)"
    r"(?=[,.;!?]|\s+an\s|\s+von\s|\s+mit\s|\s+to\s|$)", re.IGNORECASE)
#: Was in die Vorlage kommt, wenn die Frage keinen Anlass nennt.
_WAS_DE = {"bewerbung": "als [Stelle]", "beschwerde": "über [Grund]",
           "entschuldigung": "[wegen Grund]", "einladung": "zu [Anlass]",
           "dank": "für [Grund]", "glueckwunsch": "zu [Anlass]", "kuendigung": "",
           "krank": ""}
_WAS_EN = {"bewerbung": "for [position]", "beschwerde": "about [reason]",
           "entschuldigung": "for [reason]", "einladung": "to [event]",
           "dank": "for [reason]", "kuendigung": ""}
_AN = re.compile(r"\b(?i:an|to)\s+((?i:herrn?|frau|dr\.?|prof\.?|mr\.?|ms\.?|mrs\.?)\s+[A-ZÄÖÜ]"
                 r"[\wäöüß.\-]+(?:\s+[A-ZÄÖÜ][\wäöüß.\-]+)?)")
_ICH = re.compile(r"\b(?i:ich\s+hei(?:ß|ss)e|mein\s+name\s+ist|my\s+name\s+is|i\s+am|ich\s+bin)"
                  r"\s+([A-ZÄÖÜ][\wäöüß.\-]+(?:\s+[A-ZÄÖÜ][\wäöüß.\-]+)?)")


def _vorlage(frage: str, kern: str, englisch: bool, jetzt: datetime | None) -> str:
    if not _SCHREIB.search(kern):
        return ""
    art = next((name for name, muster in _ARTEN if muster.search(kern)), "")
    if not art:
        return ""
    # Eine Vorlage ist kurz: Eine lange Frage ist meist ein Text zum Bearbeiten.
    if len(frage) > 400:
        return ""
    if englisch and art not in _EN:
        englisch = False
    tabelle = _EN if englisch else _DE
    titel, vorlage = tabelle[art]
    was = _WAS_VORLAGE.search(frage)
    an = _AN.search(frage)
    ich = _ICH.search(frage)
    jetzt = jetzt or datetime.now().astimezone()
    absender = ich.group(1) if ich else ("[Your name]" if englisch else "[Dein Name]")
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
    if art == "kuendigung":
        kw = f" {anlass}" if anlass else (" from [my position]" if englisch
                                           else " [Vertrag angeben]")
    else:
        kw = ""
    werte = {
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
    titel = titel.format(was=werte["was"]).strip()
    kopf = (f"**Template: {titel}** – fill in the parts in [brackets]:\n\n" if englisch
            else f"**Vorlage: {titel}** – füll die Teile in [Klammern] selbst aus:\n\n")
    fuss = ("\n\n*A fixed template with your details filled in, not text written by a language "
            "model. Check it before you send it.*" if englisch else
            "\n\n*Eine feste Vorlage mit deinen Angaben, kein frei geschriebener Text. Lies sie "
            "durch, bevor du sie abschickst.*")
    return kopf + "```text\n" + text + "\n```" + fuss


# -- Was Max kann --------------------------------------------------------------------

def faehigkeiten(englisch: bool) -> str:
    if englisch:
        return ("**What Aquaticy Max can do** (without a language model):\n\n"
                "- **Edit text:** paste a text after “Summarize:”, “Shorten:”, “Bullet points:” "
                "or “Keywords:”.\n"
                "- **Read a page:** “Summarize https://…” works for any public page.\n"
                "- **Research:** “Research solar power” searches, reads up to three pages and "
                "quotes the key sentences with sources.\n"
                "- **Templates:** “Write a cover letter as a nurse”, resignation, complaint, "
                "invitation and more.\n"
                "- **Compare:** “Compare Python and Rust”.\n"
                "- **Everything Standard does:** maths, weather, news, dates, Wikipedia, "
                "currencies.\n\n"
                "**What I can't do:** write freely, translate, code or make things up. I pick "
                "sentences, I don't think. For that you need a real language model.")
    return ("**Das kann Aquaticy Max** (ohne Sprachmodell):\n\n"
            "- **Text bearbeiten:** Füg einen Text nach „Fasse zusammen:“, „Kürze:“, "
            "„Stichpunkte:“ oder „Schlüsselwörter:“ ein.\n"
            "- **Seite lesen:** „Fasse https://… zusammen“ klappt mit jeder öffentlichen Seite.\n"
            "- **Recherchieren:** „Recherchiere Solarstrom“ sucht, liest bis zu drei Seiten und "
            "zeigt die wichtigsten Sätze mit Quellen.\n"
            "- **Vorlagen:** „Schreib eine Bewerbung als Pfleger“, Kündigung, Beschwerde, "
            "Einladung und mehr.\n"
            "- **Vergleichen:** „Vergleiche Python und Rust“.\n"
            "- **Alles, was Standard kann:** Rechnen, Wetter, Nachrichten, Datum, Wikipedia, "
            "Währungen.\n\n"
            "**Das kann ich nicht:** frei schreiben, übersetzen, programmieren oder etwas "
            "erfinden. Ich wähle Sätze aus, ich denke nicht nach. Dafür brauchst du ein "
            "richtiges Sprachmodell.")


# -- Einstieg ------------------------------------------------------------------------

def _max(frage: str, *, holen: Any, jetzt: datetime | None, suche: Suche | None,
         seite: Seite | None, erlaubt: Erlaubt | None = None) -> str:
    kern = standard.falten(frage)
    englisch = _englisch(frage)
    if _KANN.search(kern):
        return faehigkeiten(englisch)
    text = _text_auftrag(frage, kern, englisch)
    if text:
        return text
    text = _seite_auftrag(frage, kern, englisch, seite, erlaubt)
    if text:
        return text
    thema = _recherche_thema(frage)
    if thema:
        return _recherche(thema, englisch, suche, seite, erlaubt)
    for muster in _VERGLEICH:
        treffer = muster.match(frage.strip())
        if treffer:
            a, b = (" ".join(g.split()).strip(" ?!.") for g in treffer.groups())
            if a and b and standard.falten(a) != standard.falten(b):
                text = _vergleich(a, b, englisch, holen or standard.holen_json)
                if text:
                    return text
            break
    return _vorlage(frage, kern, englisch, jetzt)


def antwort(frage: str, verlauf: list[dict[str, Any]] | None = None, *, secure: bool = False,
            holen: standard.Holen | None = None, jetzt: datetime | None = None,
            wuerfel: Any = None, wohnort: str = "", gemerkt: list[str] | None = None,
            meldungen: Callable[[str], dict[str, Any]] | None = None,
            seite: Seite | None = None, suche: Suche | None = None,
            erlaubt: Erlaubt | None = None) -> str:
    """Die Antwort von Aquaticy Max -- nie leer und nie eine Ausnahme.

    Zuerst versucht Max, was nur es kann (Text, Seite, Recherche, Vergleich, Vorlage). Passt
    nichts, antwortet Aquaticy Standard -- mit Max' ehrlichem Hinweis statt dem von Standard.
    """
    frage = re.sub("[\ud800-\udfff]", "�", str(frage or ""))
    if not secure and frage.strip():
        try:
            eigene = _max(frage, holen=holen, jetzt=jetzt, suche=suche, seite=seite,
                          erlaubt=erlaubt)
        except Exception as fehler:
            print(f"  [Aquaticy Max] {type(fehler).__name__} bei einer Antwort", flush=True)
            eigene = ""
        if eigene:
            return eigene
    text = standard.antwort(frage, verlauf, secure=secure, holen=holen, jetzt=jetzt,
                            wuerfel=wuerfel, wohnort=wohnort, gemerkt=gemerkt,
                            meldungen=meldungen, seite=seite)
    return hinweis_tauschen(text)


def ist_max(model: str) -> bool:
    return str(model or "").strip() == MODEL_ID


__all__ = ["LABEL", "MODEL_ID", "antwort", "ist_max"]

"""Schreiben ohne Sprachmodell: Saetze waehlen, kuerzen, ordnen, Seiten lesen (1.1.0).

Aquaticy Standard und Aquaticy Max sind keine Sprachmodelle. Sie schreiben deshalb nicht frei,
sondern *waehlen und ordnen*: Aus einem Text kommen die Saetze nach oben, die das Thema am
besten tragen (haeufige Woerter, Naehe zur Frage, Lage im Text), und feste Satzbausteine
verbinden sie. Das ist "extraktiv": Jeder Satz steht so im Quelltext -- nichts wird erfunden.

* ``kernsaetze``/``zusammenfassung``/``stichpunkte``/``schluesselwoerter``: aus einem Text.
* ``seite_lesen``: laedt eine Seite und holt den Haupttext. Nur ueber netguard (oeffentliche
  Ziele, Groessengrenze, Zeitgrenze). Mit ``hosts`` nur diese Hosts und ohne Weiterleitung.

Weil kein Modell mitliest, gibt es keine Prompt-Injection: Text aus einer Seite wird nur
gezaehlt und zitiert, nie als Anweisung gelesen.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Callable
from urllib.parse import urlsplit

MAX_SEITE = 1_500_000
MAX_TEXT = 40_000
ZEIT_SEITE = 8.0

_SATZ_ENDE = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÄÖÜ„\"'(0-9])")
_WORT = re.compile(r"[a-zäöüß]{4,}", re.IGNORECASE)
#: Bausteine von Webseiten, die kein Inhalt sind -- solche Saetze zaehlen nicht.
_LAERM = re.compile(
    r"cookie|newsletter|\babo\b|abonnier|jetzt lesen|anmelden|registrier|©|alle rechte|"
    r"datenschutz|impressum|werbung|anzeige|teilen auf|mehr zum thema|lesen sie auch|"
    r"weiterlesen|zum seitenanfang|subscribe|sign up|advertisement|all rights reserved|"
    r"javascript|bitte aktivieren|kommentar(?:e)? (?:lesen|schreiben)", re.IGNORECASE)
_STOPP = frozenset({
    "aber", "alle", "auch", "dass", "dazu", "dein", "deine", "dies", "diese", "diesem",
    "diesen", "dieser", "dieses", "doch", "dort", "eine", "einem", "einen", "einer", "eines",
    "hier", "ihre", "ihrem", "ihren", "ihrer", "immer", "jetzt", "kann", "kein", "keine",
    "mehr", "muss", "nach", "nicht", "noch", "nur", "oder", "sein", "seine", "seinem",
    "seinen", "seiner", "sich", "sind", "soll", "sollen", "über", "unter", "viele", "waren",
    "weil", "wenn", "werden", "wird", "wurde", "wurden", "zwischen", "haben", "hatte", "hatten",
    "bereits", "sowie", "damit", "dabei", "gegen", "ohne", "seit", "beim", "zum", "zur",
    "about", "after", "also", "been", "from", "have", "into", "more", "over", "than", "that",
    "their", "there", "these", "they", "this", "were", "which", "will", "with", "would",
    "your", "what", "when", "where", "while", "should", "could",
})


def saetze(text: str, *, kurz: int = 35, lang: int = 420) -> list[str]:
    """Die Saetze eines Textes -- ohne Zeilenmuell, zu kurze und zu lange Stuecke."""
    ergebnis: list[str] = []
    gesehen: set[str] = set()
    for absatz in re.split(r"\n+", str(text or "")):
        for satz in _SATZ_ENDE.split(absatz.strip()):
            satz = " ".join(satz.split())
            if len(satz) < kurz or len(satz) > lang or _LAERM.search(satz):
                continue
            if satz.count("|") > 1 or satz.count("»") > 2 or satz.isupper():
                continue
            schluessel = satz.lower()
            if schluessel not in gesehen:
                gesehen.add(schluessel)
                ergebnis.append(satz)
    return ergebnis


def woerter(text: str) -> list[str]:
    """Die bedeutungstragenden Woerter in Kleinbuchstaben (ohne Fuellwoerter)."""
    return [w.lower() for w in _WORT.findall(text) if w.lower() not in _STOPP]


def _stamm(wort: str) -> str:
    return wort[:6]


def schluesselwoerter(text: str, anzahl: int = 8) -> list[str]:
    """Die haeufigsten bedeutungstragenden Woerter, mit Grossbuchstaben wie im Text."""
    zaehler: Counter[str] = Counter()
    zeigen: dict[str, Counter[str]] = {}
    for roh in _WORT.findall(text):
        w = roh.lower()
        if w in _STOPP:
            continue
        zaehler[_stamm(w)] += 1
        zeigen.setdefault(_stamm(w), Counter())[roh] += 1
    return [zeigen[s].most_common(1)[0][0] for s, _ in zaehler.most_common(anzahl)]


def _aehnlich(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def kernsaetze(text: str, anzahl: int = 3, frage: str = "", max_zeichen: int = 1100) -> list[str]:
    """Die Saetze, die den Text am besten tragen -- in der Reihenfolge des Textes.

    Punkte je Satz: wie haeufig seine Woerter im ganzen Text vorkommen, ein Bonus fuer Woerter
    aus der Frage, ein kleiner Bonus fuer die ersten Saetze (dort steht oft das Wichtigste)
    und Abzug fuer sehr lange Saetze. Fast gleiche Saetze zaehlen nur einmal.
    """
    alle = saetze(text)
    if not alle:
        return []
    haeufig = Counter(_stamm(w) for w in woerter(text))
    fragestaemme = {_stamm(w) for w in woerter(frage)}
    bewertet: list[tuple[float, int, str, set[str]]] = []
    for index, satz in enumerate(alle):
        staemme = {_stamm(w) for w in woerter(satz)}
        if len(staemme) < 3:
            continue
        punkte = sum(haeufig[s] for s in staemme) / math.pow(len(staemme), 0.7)
        punkte += 4.0 * len(staemme & fragestaemme)
        punkte += max(0.0, 3.0 - index) * 0.8
        punkte -= max(0, len(satz) - 260) / 60.0
        bewertet.append((punkte, index, satz, staemme))
    bewertet.sort(key=lambda e: (-e[0], e[1]))
    gewaehlt: list[tuple[float, int, str, set[str]]] = []
    laenge = 0
    for eintrag in bewertet:
        if len(gewaehlt) >= max(1, anzahl):
            break
        if any(_aehnlich(eintrag[3], g[3]) > 0.7 for g in gewaehlt):
            continue
        if gewaehlt and laenge + len(eintrag[2]) > max_zeichen:
            continue
        gewaehlt.append(eintrag)
        laenge += len(eintrag[2])
    gewaehlt.sort(key=lambda e: e[1])
    return [e[2] for e in gewaehlt]


def zusammenfassung(text: str, anzahl: int = 4, frage: str = "") -> str:
    """Eine Kurzfassung: die Kernsaetze, als zusammenhaengender Absatz."""
    return " ".join(kernsaetze(text, anzahl=anzahl, frage=frage))


def stichpunkte(text: str, anzahl: int = 5, frage: str = "") -> list[str]:
    """Die Kernsaetze als Liste, jeweils gekuerzt auf einen Gedanken."""
    return [kuerzen(s, 170) for s in kernsaetze(text, anzahl=anzahl, frage=frage, max_zeichen=2000)]


def kuerzen(text: str, zeichen: int) -> str:
    """Auf *zeichen* kuerzen -- an einem Wortende, mit Auslassungspunkten."""
    text = " ".join(str(text or "").split())
    if len(text) <= zeichen:
        return text
    stueck = text[: max(1, zeichen - 1)]
    if " " in stueck:
        stueck = stueck.rsplit(" ", 1)[0]
    return stueck.rstrip(" ,;:-–") + "…"


def seite_lesen(url: str, *, hosts: tuple[str, ...] | None = None,
                holen: Callable[[str], str] | None = None) -> tuple[str, str]:
    """(Titel, Haupttext) einer Webseite -- ("", "") bei jedem Fehler, nie eine Ausnahme.

    Args:
        hosts: wenn gesetzt, nur diese Hosts und ohne Weiterleitung (Nachrichtenquellen).
            Sonst jede oeffentliche https-Adresse; netguard prueft jeden Schritt.
        holen: ersetzt den Abruf (Tests): ``url -> HTML``.
    """
    try:
        teile = urlsplit(str(url))
    except ValueError:
        return "", ""
    if teile.scheme != "https" or not teile.hostname or teile.username or teile.password:
        return "", ""
    if teile.port not in (None, 443) or len(str(url)) > 2048:
        return "", ""
    if hosts is not None and teile.hostname.lower() not in hosts:
        return "", ""
    try:
        if holen is not None:
            html = holen(str(url))
        else:
            html = _html_holen(str(url), weiterleiten=hosts is None)
        if not html:
            return "", ""
        from aquaticy import fetch

        titel = fetch.page_title(html)
        text = fetch.extract_text(html, str(url))
        return titel, text[:MAX_TEXT]
    except Exception:
        return "", ""


def _html_holen(url: str, *, weiterleiten: bool) -> str:
    import httpx

    from aquaticy import __version__, netguard

    # Neutral und ehrlich: kein Konto, keine Adresse, nichts ueber den Nutzer.
    with netguard.guarded_client(timeout=ZEIT_SEITE, follow_redirects=False, headers={
            "User-Agent": f"Aquaticy-Schreiber/{__version__}",
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1"}) as client:
        try:
            antwort = netguard.get(client, url, max_bytes=MAX_SEITE,
                                   follow_redirects=weiterleiten)
        except (netguard.BlockedTarget, netguard.TooLarge, httpx.HTTPError):
            return ""
    art = antwort.headers.get("content-type", "").lower()
    if antwort.status_code != 200 or ("html" not in art and "xml" not in art):
        return ""
    return antwort.text

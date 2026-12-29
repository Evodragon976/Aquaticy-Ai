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
from urllib.parse import urljoin, urlsplit

MAX_SEITE = 1_500_000
MAX_TEXT = 40_000
ZEIT_SEITE = 8.0

_SATZ_ENDE = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÄÖÜ„\"'(0-9])")
_WORT = re.compile(r"[a-zäöüß]{4,}", re.IGNORECASE)
#: Bausteine von Webseiten, die kein Inhalt sind -- solche Saetze zaehlen nicht.
#: 20.2.5: Das Wort allein reicht nicht mehr. "Die Bewerbung ist gescheitert" (Werbung), "Die
#: Polizei registrierte 300 Einbrüche", das "Datenschutzgesetz" und "Um 20:15 Uhr brach ein Feuer
#: aus" sind Inhalt -- vorher fehlten solche Saetze in jeder Zusammenfassung.
_LAERM = re.compile(
    r"\bcookies?\b.{0,80}(?:akzept|zustimm|einstellung|verwend|nutz|\buse|accept|consent|setting|"
    r"ablehn|reject)|(?:akzept|zustimm|verwend|nutz|\buse|accept|consent|ablehn|reject)\w*.{0,60}"
    r"\bcookies?\b|"
    r"\bnewsletter\b.{0,80}(?:abonn|anmeld|bestell|kostenlos|sign|subscri|erhalt|get)|"
    r"(?:abonn|anmeld|bestell|sign|subscri|erhalt|get)\w*.{0,60}\bnewsletter\b|"
    r"\b(?:im|mit|per|probe|jetzt|zum|unser)-?\s?abo\b|\babo\s+(?:abschlie|testen|k(?:ü|ue)ndigen|"
    r"kaufen|bestellen)|\bjetzt\s+(?:\w+\s+){0,2}(?:lesen|anmelden|registrieren|abonnieren|testen|"
    r"kaufen|bestellen)\b|\b(?:anmelden|registrieren|einloggen)\s+(?:oder|und|sie)\b|"
    r"\b(?:melden|registrieren|abonnieren)\s+sie\b|\babonniere\w*\b|"
    r"©|\balle rechte (?:vorbehalten|liegen)|teilen auf|mehr zum thema|lesen sie auch|"
    r"weiterlesen|zum seitenanfang|\bsubscribe\b|\bsign up\b|advertisement|all rights reserved|"
    r"javascript.{0,60}(?:aktivier|deaktivier|enable|disable)|"
    r"(?:aktivier|deaktivier|enable|disable)\w*.{0,60}javascript|bitte aktivieren|"
    r"kommentar(?:e)? (?:lesen|schreiben)|"
    r"^\W*(?:anzeige|werbung|impressum|datenschutz|datenschutzerkl\w+|registrieren|anmelden)\b|"
    r"\b(?:stand|aktualisiert|ver(?:ö|oe)ffentlicht|zuletzt|updated|published)\b.{0,40}"
    r"\d{1,2}:\d{2}|^\W*\d{1,2}:\d{2}\s*(?:uhr\b|[-–|])|"
    r"^\W*(?:\w+,?\s+){0,2}\d{1,2}\.\s?(?:\d{1,2}\.|\w+)\s?\d{4}.{0,12}\d{1,2}:\d{2}",
    re.IGNORECASE)
#: Diese Woerter machen nur eine kurze Zeile zu Seitenmuell ("Impressum und Datenschutz").
_LAERM_KURZ = re.compile(
    r"\bcookies?\b|\bnewsletter\b|\babo\b|\babonnier\w*|\banmelden\b|\bregistrieren\b|"
    r"\bdatenschutz\b|\bdatenschutzerkl\w+|\bimpressum\b|\bwerbung\b|\banzeige\b|\bjavascript\b|"
    r"\b\d{1,2}:\d{2}\s*uhr\b", re.IGNORECASE)
LAERM_KURZ_ZEICHEN = 60
#: Zusammengeklebte Woerter aus Seitenresten: "DezemberHat", "MerzUS-Praesident".
_KLEBT = re.compile(r"\b[A-ZÄÖÜ][a-zäöüß]{3,}[A-ZÄÖÜ]")
#: "bezeichnet?Eine": Satzzeichen direkt vor dem naechsten Satz.
_OHNE_LUECKE = re.compile(r"([a-zäöüß]{3}[.!?])([A-ZÄÖÜ][a-zäöüß]{2})")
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
    "your", "what", "when", "where", "while", "should", "could", "between", "made", "such",
    "please", "sehr", "bitte", "ihnen", "ihres", "vielen", "unser", "unsere", "unserem", "unseren",
    "unserer", "unseres", "mein", "meine", "meinem", "meinen", "meiner", "deinem", "deinen",
    "deiner",
})


_MONAT = ("januar|februar|maerz|märz|april|mai|juni|juli|august|september|oktober|november|"
          "dezember|january|february|march|may|june|july|august|september|october|november|"
          "december")
#: Ein Punkt, der keinen Satz beendet: "21. Juli", "Dr. Meier", "z. B. ein Hund", "Nr. 5".
_KEIN_ENDE = re.compile(
    r"(?:\b\d{1,2}\.|\b(?:Dr|Prof|Nr|St|bzw|ca|usw|etc|vgl|inkl|ggf|Mio|Mrd|Hr|Fr|Mr|Mrs|Ms"
    r"|Dipl|Ing|Mag|bspw|sog|evtl|geb|engl|lat|frz|griech|ital|span"
    r"|Jr|Sr|vs|approx|e\.g|i\.e|z\.\s?B|u\.\s?a|d\.\s?h|o\.\s?ä|s\.\s?o)\.|\b[A-ZÄÖÜa-zäöü]\.)$")


#: 20.2.5: Diese Kuerzel beenden nur vor einer Zahl keinen Satz: "Nach Art. 5 Abs. 1 GG", "am
#: 3. Feb. 1970" -- aber "Das ist eine besondere Art. Sie lebt im Wald."
_VOR_ZAHL = re.compile(
    r"\b(?:Art|Abs|Kap|Bd|Abb|Ziff|Tab|Anm|Aufl|Vol|No|Jan|Feb|M(?:ä|ae)r|Mar|Apr|Jun|Jul|Aug|"
    r"Sept?|Okt|Oct|Nov|Dez|Dec|Tel|Hausnr|gest|geb|S|pp|§|MwSt|USt|Pos|Stk|Kto|Str)\.$")


#: "im 2. Obergeschoss", "der 2. Weltkrieg", "28195 Bremen, 2. Stock": Hier zaehlt die Zahl das
#: Wort dahinter. "Die Miete kommt am 2. Der Mieter ..." bleiben zwei Saetze (20.4.1).
_ZAEHLT = re.compile(
    r"(?:,|;|\(|\b(?:i[mn]|ins|am|zu[mr]|vom|beim|der|die|das|dem|den|des|jede[mnrs]?|ihre?[mnrs]?|"
    r"seine?[mnrs]?|unsere?[mnrs]?|und|oder|bis|ab))\s*\d{1,2}\.$", re.IGNORECASE)
_NEUER_SATZ = re.compile(
    r"(?:Der|Die|Das|Den|Dem|Ein|Eine|Einen|Er|Sie|Es|Wir|Ich|Ihr|Ihre|Man|In|Im|Am|An|Auf|Bei|"
    r"Beim|Mit|Nach|Vor|Für|Von|Vom|Zu|Zum|Zur|Um|Ab|Bis|Seit|Wenn|Falls|Als|Da|Dann|Danach|Dort|"
    r"Hier|Heute|Bitte|Alle|Auch|Aber|Und|Oder|Wer|Was|Wie|Wo|The|A|An|It|He|She|We|You|If|When)\b")


def _zusammen(stuecke: list[str]) -> list[str]:
    """Fuegt Stuecke wieder zusammen, die an einem Punkt ohne Satzende getrennt wurden.

    20.4.1: Geprueft wird nur das Ende des letzten Satzes. Eine Seite aus lauter "A. A. A. ..."
    (40 KB) hielt den Server sonst 30 Sekunden an.
    """
    saetze: list[list[str]] = []
    ende = ""
    for stueck in stuecke:
        passt = bool(saetze and stueck[:1].isdigit() and _VOR_ZAHL.search(ende))
        if saetze and not passt and _KEIN_ENDE.search(ende):
            ordinal = re.search(r"\b\d{1,2}\.$", ende)
            passt = bool(not ordinal or re.match(rf"(?i:{_MONAT})\b", stueck)
                         or stueck[:1].islower() or _VOR_ZAHL.match(stueck[:5].split(" ")[0])
                         or (_ZAEHLT.search(ende) and not _NEUER_SATZ.match(stueck)))
        if passt:
            saetze[-1].append(stueck)
            ende = (ende + " " + stueck).rstrip()[-40:]
            continue
        saetze.append([stueck])
        ende = stueck.rstrip()[-40:]
    return [" ".join([*(s.rstrip() for s in teile[:-1]), teile[-1]]) for teile in saetze]


def saetze(text: str, *, kurz: int = 35, lang: int = 420) -> list[str]:
    """Die Saetze eines Textes -- ohne Zeilenmuell, zu kurze und zu lange Stuecke."""
    ergebnis: list[str] = []
    gesehen: set[str] = set()
    for absatz in re.split(r"\n+", str(text or "")):
        absatz = _OHNE_LUECKE.sub(r"\1 \2", absatz)
        for satz in _zusammen(_SATZ_ENDE.split(absatz.strip())):
            satz = " ".join(satz.lstrip("-–•· ").split())
            if len(satz) < kurz or len(satz) > lang or _LAERM.search(satz) or (
                    len(satz) < LAERM_KURZ_ZEICHEN and _LAERM_KURZ.search(satz)):
                continue
            if len(_KLEBT.findall(satz)) >= 2:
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


#: 20.4.1: Anrede und Gruss eines Briefs. Sonst waren in jedem Brief "geehrte" und "Grüßen"
#: Stichwoerter. In die Liste der Fuellwoerter gehoeren sie nicht: "Was ist Liebe?"
_ANREDE = re.compile(
    r"^[ \t]*(?:sehr geehrte\w*\b[^\n,:!]{0,80}[,:!]?|guten (?:tag|morgen|abend)\b|"
    r"(?:hallo|hi|liebe[rs]?|dear)[ \t][^\n,.!?]{1,40}[,!]|"
    r"mit (?:freundlich|best|lieb|herzlich)\w* gr(?:ü|ue)(?:ß|ss)\w*|"
    r"(?:viele|liebe|beste|herzliche|freundliche) gr(?:ü|ue)(?:ß|ss)\w*|"
    r"(?:kind|best|warm) regards\b|yours (?:sincerely|faithfully|truly)\b|sincerely\b)",
    re.IGNORECASE | re.MULTILINE)


def schluesselwoerter(text: str, anzahl: int = 8) -> list[str]:
    """Die haeufigsten bedeutungstragenden Woerter, mit Grossbuchstaben wie im Text."""
    zaehler: Counter[str] = Counter()
    zeigen: dict[str, Counter[str]] = {}
    for roh in _WORT.findall(_ANREDE.sub(" ", text)):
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
        if len(staemme) < (6 if "@" in satz else 3):  # "Tel. 0421 123456, info@..." ist kein Inhalt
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


_FRAGEWORT = frozenset({
    "wann", "warum", "weshalb", "wieso", "welche", "welcher", "welches", "welchen", "wieviel",
    "wieviele", "viele", "viel", "gibt", "heisst", "heißt", "bedeutet", "kann", "kannst", "man",
    "machen", "macht", "muss", "sollte", "soll", "wird", "werden", "wurde", "ist",
    "sind", "hast", "hat", "habe", "haben", "when", "why", "which", "what", "does", "many",
    "much", "tell", "about", "please", "bitte", "mir", "eigentlich", "genau", "erklaere",
    "erklaer", "erzaehl", "erzaehle", "nenne", "sag", "sage", "zeig", "gib", "kurz", "einfach",
})
_ZAHLFRAGE = re.compile(
    r"\b(?:wie\s*viele?\w*|wie\s+(?:hoch|weit|lang|alt|gro(?:ss|ß)|schwer|teuer|tief|breit|schnell|"
    r"lange|oft|warm|kalt)|wann|welches\s+jahr|in\s+welchem\s+jahr|how\s+(?:many|much|far|tall|"
    r"old|long|big|fast|high|deep|often)|when|what\s+year)\b", re.IGNORECASE)


def ist_zahlfrage(frage: str) -> bool:
    """Fragt die Frage nach einer Zahl, Menge, Entfernung, einem Jahr oder Datum?"""
    return bool(_ZAHLFRAGE.search(str(frage or "")))


def _gleich(a: str, b: str) -> bool:
    """Gleicher Wortstamm -- auch bei einem Laut Unterschied ("betret" / "betrat")."""
    if a == b:
        return True
    return len(a) == len(b) >= 5 and sum(x != y for x, y in zip(a, b, strict=True)) <= 1


def _trifft(fragestamm: set[str], satzstamm: set[str]) -> set[str]:
    return {q for q in fragestamm if q in satzstamm or any(_gleich(q, s) for s in satzstamm)}


def antwortsaetze(text: str, frage: str, anzahl: int = 3, *, min_treffer: int = 1,
                  max_zeichen: int = 900, titel: str = "") -> list[str]:
    """Wie ``antwortsaetze_bewertet``, nur die Saetze."""
    return [satz for _, satz in antwortsaetze_bewertet(
        text, frage, anzahl, min_treffer=min_treffer, max_zeichen=max_zeichen, titel=titel)]


def antwortsaetze_bewertet(text: str, frage: str, anzahl: int = 3, *, min_treffer: int = 1,
                           max_zeichen: int = 900, titel: str = "") -> list[tuple[float, str]]:
    """Die Saetze, die die *frage* beantworten -- der beste zuerst, der Rest in Textreihenfolge.

    Gezaehlt werden Woerter der Frage (ohne Fragewoerter). Seltene Woerter zaehlen mehr, bei
    Fragen nach Zahlen oder Jahren auch Saetze mit Ziffern, und die ersten Saetze eines Artikels
    bekommen einen kleinen Vorsprung. Ohne Treffer in einem Satz bleibt die Liste leer: Aquaticy
    zeigt dann nichts, was nur nach Antwort aussieht.
    """
    alle = saetze(text, kurz=30, lang=420)
    if not alle:
        return []
    stamm_frage = {_stamm(w) for w in woerter(frage) if w not in _FRAGEWORT}
    if not stamm_frage:
        return []
    mengen = [{_stamm(w) for w in woerter(satz)} for satz in alle]
    # Der Artikel handelt von seinem Titel: Ein Wort der Frage, das im Titel steht, gilt fuer
    # jeden Satz ("Seine Entfernung ..." im Artikel "Mond"), zaehlt aber nie allein.
    implizit = {_stamm(w) for w in woerter(titel)} & stamm_frage
    haeufig: Counter[str] = Counter(s for m in mengen for s in _trifft(stamm_frage, m))
    zahl = ist_zahlfrage(frage)
    bewertet: list[tuple[float, int, str, set[str]]] = []
    for index, (satz, stamm) in enumerate(zip(alle, mengen, strict=True)):
        echt = _trifft(stamm_frage, stamm) - implizit
        treffer = echt | (implizit if echt else set())
        if not echt or len(treffer) < min_treffer:
            continue
        punkte = sum(1.0 + 2.0 / haeufig[s] for s in treffer if s in haeufig) + len(
            treffer - set(haeufig))
        punkte += 0.6 * len(treffer) / max(1, len(stamm_frage))
        if zahl and re.search(r"\d", satz):
            punkte += 1.5
        punkte += max(0.0, 3.0 - index) * 0.25
        punkte -= max(0, len(satz) - 300) / 80.0
        bewertet.append((punkte, index, satz, stamm))
    bewertet.sort(key=lambda e: (-e[0], e[1]))
    gewaehlt: list[tuple[float, int, str, set[str]]] = []
    laenge = 0
    for eintrag in bewertet:
        if len(gewaehlt) >= max(1, anzahl):
            break
        if any(_aehnlich(eintrag[3], g[3]) > 0.8 for g in gewaehlt):
            continue
        if gewaehlt and laenge + len(eintrag[2]) > max_zeichen:
            continue
        gewaehlt.append(eintrag)
        laenge += len(eintrag[2])
    if not gewaehlt:
        return []
    erste, rest = gewaehlt[0], sorted(gewaehlt[1:], key=lambda e: e[1])
    return [(e[0], e[2]) for e in [erste, *rest]]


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
        port = teile.port  # 20.2.3: wirft bei ungueltigem Port
    except ValueError:
        return "", ""
    if teile.scheme != "https" or not teile.hostname or teile.username or teile.password:
        return "", ""
    if port not in (None, 443) or len(str(url)) > 2048:
        return "", ""
    if hosts is not None and teile.hostname.lower() not in hosts:
        return "", ""
    try:
        if holen is not None:
            html = holen(str(url))
        else:
            html = _html_holen(str(url), weiterleiten=hosts is None, hosts=hosts)
        if not html:
            return "", ""
        from aquaticy import fetch

        html = fetch.handlich(html)
        titel = fetch.page_title(html)
        text = fetch.extract_text(html, str(url))
        if len(text) < 400:
            # 1.4.2: Laesst sich der Artikel nicht lesen (Zustimmung, Bezahlschranke, Skript),
            # steht oft wenigstens die Beschreibung der Seite da -- die zeigt die Seite selbst.
            beschreibung = _beschreibung(html)
            if beschreibung and beschreibung[:60] not in text:
                text = (beschreibung + "\n" + text).strip()
        return titel, text[:MAX_TEXT]
    except Exception:
        return "", ""


def _beschreibung(html: str) -> str:
    """og:description oder description einer Seite -- reiner Text, hoechstens 600 Zeichen."""
    try:
        from selectolax.parser import HTMLParser

        baum = HTMLParser(html[:400_000])
    except Exception:
        return ""
    for auswahl in ('meta[property="og:description"]', 'meta[name="description"]',
                    'meta[name="twitter:description"]'):
        knoten = baum.css_first(auswahl)
        inhalt = (knoten.attributes.get("content") or "") if knoten is not None else ""
        inhalt = " ".join(re.sub(r"</?[a-zA-Z][^<>]*>", " ", inhalt).split())
        if len(inhalt) >= 40:
            return inhalt[:600]
    return ""


#: Weiterleitungen innerhalb der Hosts einer Quelle (http -> https, Pfad mit Schraegstrich):
#: hoechstens so viele, und nie auf einen anderen Host.
MAX_WEITER = 3


def _html_holen(url: str, *, weiterleiten: bool,
                hosts: tuple[str, ...] | frozenset[str] | None = None) -> str:
    import httpx

    from aquaticy import __version__, netguard, zeichensatz

    # Neutral und ehrlich: kein Konto, keine Adresse, nichts ueber den Nutzer.
    with netguard.guarded_client(timeout=ZEIT_SEITE, follow_redirects=False, headers={
            "User-Agent": f"Aquaticy-Schreiber/{__version__}",
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.1"}) as client:
        try:
            antwort = netguard.get(client, url, max_bytes=MAX_SEITE,
                                   follow_redirects=weiterleiten)
            # 1.4.2: Mit festen Hosts (Nachrichtenquellen) folgt der Abruf einer Weiterleitung
            # nur, wenn sie auf einem dieser Hosts bleibt und https ist -- sonst bricht er ab.
            erlaubt = frozenset(hosts or ())
            for _ in range(MAX_WEITER if erlaubt else 0):
                if antwort.status_code not in (301, 302, 303, 307, 308):
                    break
                # 20.2.3: Eine kaputte Weiterleitung (":99999", "[::1") wirft ValueError -- dann
                # bricht der Abruf ab wie bei jeder anderen fremden Weiterleitung.
                try:
                    ziel = urljoin(url, antwort.headers.get("location", ""))
                    teile = urlsplit(ziel)
                    port = teile.port
                except ValueError:
                    return ""
                if (teile.scheme != "https" or (teile.hostname or "").lower() not in erlaubt
                        or teile.username or teile.password or port not in (None, 443)
                        or len(ziel) > 2048):
                    return ""
                url = ziel
                antwort = netguard.get(client, url, max_bytes=MAX_SEITE, follow_redirects=False)
        except (netguard.BlockedTarget, netguard.TooLarge, httpx.HTTPError):
            return ""
    art = antwort.headers.get("content-type", "").lower()
    if antwort.status_code != 200 or ("html" not in art and "xml" not in art):
        return ""
    return zeichensatz.lesen(antwort.content, art)

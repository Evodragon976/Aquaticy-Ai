"""Die neuesten Nachrichten mit Bild -- nur feste, offizielle Quellen (Aquaticy News).

Deutsch (1.1.0): tagesschau (offizielle API, nur privat und nicht kommerziell), ZDFheute,
Bundesregierung, Deutschlandfunk, NDR, WDR, FAZ, Frankfurter Rundschau, ZEIT, Sueddeutsche,
SPIEGEL, Tagesspiegel, WELT, MDR, SWR, rbb24, SRF und Euronews. Englisch: BBC World, UN News,
France 24 und Euronews. Alle Formate wurden am 14.12.2026 live geprueft (Adressen ohne
Weiterleitung -- netguard folgt keiner). Ohne Feed: BR (kein oeffentlicher RSS-Feed).

Reihenfolge (``rangfolge``): nicht nach Quelle, sondern nach Gewicht -- ein Mix aus Aktualitaet,
Gewicht der Quelle (Favoriten leicht vorn, ohne Kennzeichnung), Schwere (Krieg vor Olympia) und
guten Nachrichten (Heilmittel entdeckt), danach auseinandergezogen, damit nicht dasselbe Thema
und nicht dieselbe Quelle hintereinander steht. Alles fest berechnet, ohne Sprachmodell.

Sicherheit:
* Jeder Abruf laeuft ueber netguard (nur oeffentliche Ziele, Groessengrenze, keine Weiterleitung).
* Bilder und Links nur per https und nur auf den Hosts ihrer Quelle. Ein Feed kann den Browser
  also nicht auf fremde Seiten oder Bilder lenken.
* RSS und Atom liest defusedxml: keine externen Entitaeten, kein "Billion Laughs". Ein Feed mit
  DOCTYPE oder ENTITY wird ganz abgelehnt.
* Titel und Anriss sind reiner Text (ohne HTML) und hoechstens so lang wie noetig. Die
  Oberflaeche setzt sie nur als Text ein.

Kein Hintergrund-Thread: Die Quellen werden beim Abruf parallel geholt (und sind danach fertig),
die Liste zehn Minuten im Speicher gehalten. Fuer alle Quellen zusammen gilt eine Zeitgrenze;
was danach noch fehlt, kommt beim naechsten Mal.
"""

from __future__ import annotations

import hashlib
import html
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring

from aquaticy import netguard, zeichensatz

# 1.1.0: ohne Schraegstrich am Ende -- mit antwortet tagesschau.de mit 308 (Weiterleitung), und
# netguard folgt keiner. In 1.0.0 kam deshalb keine tagesschau-Meldung an.
TAGESSCHAU = "https://www.tagesschau.de/api2u/news"
BBC_WORLD = "https://feeds.bbci.co.uk/news/world/rss.xml"
EURONEWS = {"de": "https://de.euronews.com/rss?format=mrss&level=theme&name=news",
            "en": "https://www.euronews.com/rss?format=mrss&level=theme&name=news"}
#: (Quelle, Adresse) je Sprache der Oberflaeche -- feste Liste, nie eine Adresse von aussen.
#: 1.1.0: ohne DW, NPR und Al Jazeera (auf Wunsch entfernt); neu WDR, FAZ, FR, ZEIT, SZ, SPIEGEL,
#: Tagesspiegel, WELT, MDR, SWR und rbb24. MDR und SWR liegen seit kurzem unter neuer Adresse.
QUELLEN = {
    "de": (("tagesschau", TAGESSCHAU),
           ("zdf", "https://www.zdfheute.de/rss/zdf/nachrichten"),
           ("bundesregierung",
            "https://www.bundesregierung.de/service/rss/breg-de/1151242/feed.xml"),
           ("dlf", "https://www.deutschlandfunk.de/nachrichten-100.rss"),
           ("ndr", "https://www.ndr.de/nachrichten/info/index~rdf.xml"),
           ("wdr", "https://www1.wdr.de/uebersicht-100.feed"),
           ("faz", "https://www.faz.net/rss/aktuell/"),
           ("fr", "https://www.fr.de/rssfeed.rdf"),
           ("zeit", "https://newsfeed.zeit.de/index"),
           ("sz", "https://rss.sueddeutsche.de/rss/Topthemen"),
           ("spiegel", "https://www.spiegel.de/schlagzeilen/index.rss"),
           ("tagesspiegel", "https://www.tagesspiegel.de/contentexport/feed/home"),
           ("welt", "https://www.welt.de/feeds/latest.rss"),
           ("mdr", "https://www.mdr.de/nachrichten/index~rss2.xml"),
           ("swr", "https://www.swr.de/~rss/swraktuell/index.xml"),
           ("rbb", "https://www.rbb24.de/aktuell/index.xml/feed=rss.xml"),
           ("srf", "https://www.srf.ch/news/bnf/rss/1646"),
           ("euronews", EURONEWS["de"])),
    "en": (("bbc", BBC_WORLD),
           ("un", "https://news.un.org/feed/subscribe/en/news/all/rss.xml"),
           ("france24", "https://www.france24.com/en/rss"),
           ("euronews", EURONEWS["en"])),
}

def _agent() -> str:
    """Neutral und ehrlich: kein Konto, keine Adresse, nichts ueber den Nutzer."""
    from aquaticy import __version__

    return f"Aquaticy-Nachrichten/{__version__}"


AGENT = _agent()
MAX_BYTES = 2 * 1024 * 1024
TTL = 600.0
MAX_JE_QUELLE = 15
MAX_GESAMT = 90
#: Sekunden je Quelle und fuer alle zusammen -- eine langsame Quelle haelt die Seite nicht auf.
ZEIT_JE_QUELLE = 6.0
ZEIT_GESAMT = 15.0
MAX_TITEL = 200
MAX_ANRISS = 400

# Hosts, von denen Links und Bilder einer Quelle kommen duerfen.
LINK_HOSTS = {
    "tagesschau": ("www.tagesschau.de",),
    "bbc": ("www.bbc.com", "www.bbc.co.uk"),
    "zdf": ("www.zdfheute.de", "www.zdf.de"),
    "dlf": ("www.deutschlandfunk.de",),
    "ndr": ("www.ndr.de",),
    "bundesregierung": ("www.bundesregierung.de",),
    "srf": ("www.srf.ch",),
    "euronews": ("www.euronews.com", "de.euronews.com"),
    "un": ("news.un.org",),
    "france24": ("www.france24.com",),
    "wdr": ("www1.wdr.de", "www.wdr.de"),
    "faz": ("www.faz.net",),
    "fr": ("www.fr.de",),
    "zeit": ("www.zeit.de",),
    "sz": ("www.sueddeutsche.de",),
    "spiegel": ("www.spiegel.de",),
    "tagesspiegel": ("www.tagesspiegel.de",),
    "welt": ("www.welt.de",),
    "mdr": ("www.mdr.de",),
    "swr": ("www.swr.de",),
    "rbb": ("www.rbb24.de",),
}
BILD_HOSTS = {
    "tagesschau": ("images.tagesschau.de",),
    "bbc": ("ichef.bbci.co.uk",),
    "zdf": ("www.zdfheute.de",),
    "dlf": ("bilder.deutschlandfunk.de",),
    "ndr": ("images.ndr.de",),
    "bundesregierung": ("www.bundesregierung.de",),
    "srf": ("www.srf.ch",),
    "euronews": ("images.euronews.com", "static.euronews.com"),
    "un": ("global.unitednations.entermediadb.net",),
    "france24": ("s.france24.com",),
    "wdr": (),
    "faz": ("media0.faz.net",),
    "fr": ("www.fr.de",),
    "zeit": ("img.zeit.de",),
    "sz": ("www.sueddeutsche.de",),
    "spiegel": ("cdn.prod.www.spiegel.de",),
    "tagesspiegel": ("www.tagesspiegel.de",),
    "welt": ("images.welt.de",),
    "mdr": ("images.mdr.de",),
    "swr": ("images.swr.de",),
    "rbb": (),
}
NAMEN = {"tagesschau": "tagesschau", "bbc": "BBC World", "zdf": "ZDFheute",
         "dlf": "Deutschlandfunk", "ndr": "NDR", "bundesregierung": "Bundesregierung",
         "srf": "SRF", "euronews": "Euronews", "un": "UN News", "france24": "France 24",
         "wdr": "WDR", "faz": "FAZ", "fr": "Frankfurter Rundschau", "zeit": "ZEIT",
         "sz": "Süddeutsche Zeitung", "spiegel": "DER SPIEGEL", "tagesspiegel": "Tagesspiegel",
         "welt": "WELT", "mdr": "MDR", "swr": "SWR", "rbb": "rbb24"}
CREDITS = {
    "tagesschau": "tagesschau.de (ARD-aktuell) – nur privater, nicht kommerzieller Gebrauch",
    "bbc": "BBC News",
    "zdf": "ZDFheute",
    "dlf": "Deutschlandfunk",
    "ndr": "NDR",
    "bundesregierung": "Presse- und Informationsamt der Bundesregierung",
    "srf": "SRF",
    "euronews": "Euronews",
    "un": "UN News",
    "france24": "France 24",
    "wdr": "WDR",
    "faz": "Frankfurter Allgemeine Zeitung",
    "fr": "Frankfurter Rundschau",
    "zeit": "ZEIT ONLINE",
    "sz": "Süddeutsche Zeitung",
    "spiegel": "DER SPIEGEL",
    "tagesspiegel": "Der Tagesspiegel",
    "welt": "WELT",
    "mdr": "MDR",
    "swr": "SWR",
    "rbb": "rbb24",
}

_MEDIA = "{http://search.yahoo.com/mrss/}"
#: 20.2.5: Nach "<" muss ein Tag kommen. Aus "Inflation < 2 %, Wachstum > 1 %" wurde sonst
#: "Inflation 1 %".
_TAGS = re.compile(r"<!--.*?-->|</?[a-zA-Z][^<>]*>|<![^<>]*>", re.DOTALL)
#: Ein Bild im HTML der Beschreibung (Deutschlandfunk, NDR, SRF): <img ... src="...">.
_IMG = re.compile(r"""<img\b[^>]*?\ssrc\s*=\s*["']([^"'<>\s]+)["']""", re.IGNORECASE)


class NachrichtenFehler(Exception):
    """Eine Quelle laesst sich gerade nicht lesen."""


@dataclass(frozen=True)
class Meldung:
    """Eine Nachricht, fertig fuer die Oberflaeche."""

    id: str
    quelle: str
    quelle_name: str
    titel: str
    anriss: str
    link: str
    bild: str
    bild_alt: str
    datum: str
    credit: str
    sprache: str


def _text(wert: Any, grenze: int) -> str:
    """Reiner Text: ohne HTML-Marken, Entitaeten aufgeloest, Leerraum zusammengefasst."""
    roh = html.unescape(_TAGS.sub(" ", str(wert or "")))
    text = " ".join(roh.split())
    return text if len(text) <= grenze else text[: grenze - 1].rstrip() + "…"


def _https_auf(url: Any, hosts: tuple[str, ...]) -> str:
    """Die Adresse, wenn sie https ist und auf einem erlaubten Host liegt -- sonst leer."""
    text = str(url or "").strip()
    if not text or len(text) > 2048 or any(z in text for z in "\"'<> \t\r\n\\"):
        return ""
    try:
        teile = urlsplit(text)
        # 20.2.3: ".port" wirft bei ":99999" oder ":abc" -- vorher fiel damit die ganze Quelle aus.
        port = teile.port
    except ValueError:
        return ""
    if teile.scheme != "https" or teile.username or teile.password or port not in (None, 443):
        return ""
    return text if (teile.hostname or "").lower() in hosts else ""


def _datum(text: Any) -> str:
    """ISO-Zeitpunkt in UTC aus ISO 8601 oder RFC 822 -- leer, wenn er sich nicht lesen laesst."""
    roh = str(text or "").strip()
    if not roh:
        return ""
    zeitpunkt: datetime | None = None
    try:
        zeitpunkt = datetime.fromisoformat(roh.replace("Z", "+00:00"))
    except ValueError:
        try:
            zeitpunkt = parsedate_to_datetime(roh)
        except (TypeError, ValueError, IndexError):
            return ""
    if zeitpunkt.tzinfo is None:
        zeitpunkt = zeitpunkt.replace(tzinfo=UTC)
    try:
        return zeitpunkt.astimezone(UTC).isoformat(timespec="seconds")
    except OverflowError:  # 20.2.4: "0001-01-01T00:00:00+01:00" nahm die ganze Quelle mit
        return ""


def _kennung(quelle: str, link: str) -> str:
    return quelle + "-" + hashlib.sha256(link.encode("utf-8")).hexdigest()[:16]


def _meldung(quelle: str, sprache: str, titel: Any, anriss: Any, link: Any, bild: Any,
             bild_alt: Any, datum: Any) -> Meldung | None:
    sauber_link = _https_auf(link, LINK_HOSTS[quelle])
    sauber_titel = _text(titel, MAX_TITEL)
    if not sauber_link or not sauber_titel:
        return None
    return Meldung(
        id=_kennung(quelle, sauber_link), quelle=quelle, quelle_name=NAMEN[quelle],
        titel=sauber_titel, anriss=_text(anriss, MAX_ANRISS), link=sauber_link,
        bild=_https_auf(bild, BILD_HOSTS[quelle]), bild_alt=_text(bild_alt, 200),
        datum=_datum(datum), credit=CREDITS[quelle], sprache=sprache)


# -- Quellen lesen ---------------------------------------------------------------------------

def _bild_tagesschau(eintrag: dict[str, Any]) -> tuple[str, str]:
    bild = eintrag.get("teaserImage")
    if not isinstance(bild, dict):
        return "", ""
    varianten = bild.get("imageVariants")
    if not isinstance(varianten, dict):
        return "", ""
    for name in ("16x9-960", "16x9-640", "16x9-512", "16x9-1280", "16x9-1920"):
        if isinstance(varianten.get(name), str):
            return varianten[name], str(bild.get("alttext") or bild.get("title") or "")
    return "", ""


def lies_tagesschau(daten: Any) -> list[Meldung]:
    """Die Antwort von ``/api2u/news/``."""
    eintraege = daten.get("news") if isinstance(daten, dict) else None
    meldungen: list[Meldung] = []
    for eintrag in eintraege if isinstance(eintraege, list) else []:
        if not isinstance(eintrag, dict) or eintrag.get("type") not in (None, "story"):
            continue
        bild, alt = _bild_tagesschau(eintrag)
        titel = eintrag.get("title")
        oberzeile = _text(eintrag.get("topline"), 80)
        meldung = _meldung("tagesschau", "de", f"{oberzeile}: {titel}" if oberzeile else titel,
                           eintrag.get("firstSentence"),
                           eintrag.get("shareURL") or eintrag.get("detailsweb"),
                           bild, alt, eintrag.get("date"))
        if meldung:
            meldungen.append(meldung)
    return meldungen[:MAX_JE_QUELLE]


def _rss_wurzel(text: str) -> Any:
    """Parst RSS mit defusedxml -- ohne DOCTYPE, ENTITY und externe Verweise."""
    try:
        return fromstring(text, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException as exc:
        raise NachrichtenFehler("Der Feed enthält eine DOCTYPE- oder ENTITY-Angabe.") from exc
    except ParseError as exc:
        raise NachrichtenFehler("Der Feed ist kein gültiges RSS.") from exc


def _rss_bild(item: Any) -> tuple[str, str]:
    """Das groesste Vorschaubild aus media:thumbnail, media:content oder enclosure."""
    kandidaten: list[tuple[int, str]] = []
    for tag in (f"{_MEDIA}thumbnail", f"{_MEDIA}content"):
        for knoten in item.iter(tag):
            url = knoten.get("url") or ""
            art = (knoten.get("medium") or knoten.get("type") or "image").lower()
            if url and ("image" in art or tag.endswith("thumbnail")):
                try:
                    breite = int(knoten.get("width") or 0)
                except ValueError:
                    breite = 0
                kandidaten.append((breite, url))
    for knoten in item.iter("enclosure"):
        if (knoten.get("type") or "").startswith("image/") and knoten.get("url"):
            kandidaten.append((0, str(knoten.get("url"))))
    for knoten in item.iter():
        # Atom: <link rel="enclosure" type="image/jpeg" href="..."/>
        if (_lokal(knoten.tag) == "link" and knoten.get("rel") == "enclosure"
                and (knoten.get("type") or "").startswith("image/") and knoten.get("href")):
            kandidaten.append((0, str(knoten.get("href"))))
    if not kandidaten:
        # 1.1.0: Manche Quellen haben das Bild nur im HTML der Beschreibung.
        for knoten in item:
            if _lokal(knoten.tag) in ("description", "encoded") and knoten.text:
                treffer = _IMG.search(knoten.text)
                if treffer:
                    return html.unescape(treffer.group(1)), ""
            if _lokal(knoten.tag) in ("summary", "content") and knoten.text:
                treffer = _IMG.search(knoten.text)
                if treffer:
                    return html.unescape(treffer.group(1)), ""
        return "", ""
    url = max(kandidaten, key=lambda k: k[0])[1]
    return url, ""


def _bbc_groesser(url: str) -> str:
    """BBC liefert 240 px breite Vorschauen; dieselbe Adresse gibt es mit 480 px."""
    return re.sub(r"^(https://ichef\.bbci\.co\.uk/ace/standard/)240(/)", r"\g<1>480\2", url)


def _lokal(tag: Any) -> str:
    """Der Name ohne Namensraum: "{http://purl.org/rss/1.0/}item" -> "item"."""
    return str(tag).rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _feld(item: Any, *namen: str) -> str:
    """Der Text des ersten Kindes mit einem dieser Namen -- RSS 2.0 und RSS 1.0 (RDF, NDR)."""
    for name in namen:
        for kind in item:
            if _lokal(kind.tag) == name and kind.text:
                return str(kind.text)
    return ""


def _atom_link(item: Any) -> str:
    """Atom: <link rel="alternate" href="..."/> (WDR) -- sonst der erste Link mit href."""
    erster = ""
    for kind in item:
        if _lokal(kind.tag) == "link" and kind.get("href"):
            if kind.get("rel") in (None, "alternate"):
                return str(kind.get("href"))
            erster = erster or str(kind.get("href"))
    return erster if erster and not any(
        _lokal(k.tag) == "link" and k.get("rel") == "enclosure" and k.get("href") == erster
        for k in item) else ""


def lies_rss(text: str, quelle: str, sprache: str) -> list[Meldung]:
    """Ein Feed: RSS 2.0 (die meisten), RSS 1.0/RDF (NDR, FR) oder Atom (WDR)."""
    wurzel = _rss_wurzel(text)
    meldungen: list[Meldung] = []
    for item in (k for k in wurzel.iter() if _lokal(k.tag) in ("item", "entry")):
        bild, alt = _rss_bild(item)
        if quelle == "bbc":
            bild = _bbc_groesser(bild)
        titel = _feld(item, "title")
        link = (_feld(item, "link") or _atom_link(item)
                or item.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about"))
        meldung = _meldung(quelle, sprache, titel,
                           _feld(item, "description", "summary", "content"), link,
                           bild, alt or titel, _feld(item, "pubDate", "date", "published",
                                                      "updated"))
        if meldung:
            meldungen.append(meldung)
        if len(meldungen) >= MAX_JE_QUELLE:
            break
    return meldungen


# -- Rangfolge ---------------------------------------------------------------------------------
# Alles fest berechnet, ohne Sprachmodell: gleiche Eingabe, gleiche Reihenfolge.

#: Gewicht der Quelle. Favoriten (tagesschau, ZDFheute, Bundesregierung) und die grossen Portale
#: stehen eher vorn -- nur ein kleiner Vorsprung, ohne Kennzeichnung, und die Auflockerung unten
#: sorgt dafuer, dass sie nicht als Block oben stehen.
GEWICHT_QUELLE = {
    "tagesschau": 1.4, "zdf": 1.4, "bundesregierung": 1.2,
    "wdr": 0.8, "faz": 0.8, "fr": 0.8, "zeit": 0.8, "sz": 0.8, "spiegel": 0.8,
    "tagesspiegel": 0.8, "welt": 0.8, "mdr": 0.8, "swr": 0.8, "rbb": 0.8,
    "dlf": 0.6, "ndr": 0.6, "bbc": 0.6, "srf": 0.4, "un": 0.4, "france24": 0.3, "euronews": 0.3,
}
_FLAGS = re.IGNORECASE
#: Krieg, Anschlag, Katastrophe, viele Tote: das Schlimmste steht oben.
_SCHWER_HOCH = re.compile(
    r"\b\w*(?:krieg(?:s\w*|e|es)?|angriff\w*|angegriffen|anschl(?:ag|äge|aege)\w*|terror\w*|"
    r"tote[nr]?|todesopfer\w*|getötet|erschossen|erdbeben|tsunami|überschwemmung\w*|"
    r"flutkatastrophe|explosion\w*|amok\w*|geisel\w*|massaker|raketen\w*|invasion|"
    r"bombardier\w*|giftgas|atomwaffen\w*|pandemie|notstand|katastrophe\w*|einsturz|"
    r"flugzeugabsturz|evakuier\w*|massenpanik|völkermord|genozid|kriegsverbrech\w*|"
    # 20.2.5: "Skilled workers" zaehlte als "killed".
    r"attentat\w*|ermordet|(?<!s)killed|dead|death toll|earthquake|missile\w*|hostage\w*|massacre|"
    r"airstrike\w*|attack\w*|bombing)\b", _FLAGS)
#: 20.2.4: nur in englischen Meldungen. Auf Deutsch ist "war" die Vergangenheit von "sein":
#: "So war das Finale" stand sonst so weit oben wie ein Krieg.
_KRIEG_EN = re.compile(r"\bwars?\b", _FLAGS)
_SCHWER_MITTEL = re.compile(
    r"\b\w*(?:krise\w*|krisen\w*|streik\w*|rücktritt|ruecktritt|bundestagswahl|landtagswahl|"
    r"präsidentschaftswahl|wahlen?|wahlkampf|wahlergebnis|bundestag|bundesrat|haushalt\w*|"
    r"regierung\w*|koalition|kanzler\w*|inflation|rezession|insolvenz\w*|sanktion\w*|gipfel|"
    r"urteil\w*|ermittlung\w*|festnahme\w*|verhaftet|unfall|unfälle|unfaelle|(?<!an)sturm|"
    r"orkan|unwetter|hochwasser|überflutung\w*|zölle|zoll|klimawandel|energiepreis\w*|"
    r"strompreis\w*|ukraine|gaza|nahost|israel|iran|putin|selenskyj|kreml|hamas|hisbollah|taiwan|"
    r"nato|crisis|strike|resign\w*|election|parliament|budget|recession|sanction\w*|summit|"
    r"verdict|arrest\w*|accident|storm|hurricane|flood\w*|tariff\w*)\b", _FLAGS)
#: Gute Nachrichten stehen auch eher oben: Heilmittel gefunden, Menschen gerettet, Waffenruhe.
_GUT = re.compile(
    r"\b\w*(?:heilmittel|heilung|geheilt|durchbruch|impfstoff\w*|gerettet|rettung\w*|befreit|"
    r"freigelassen|waffenstillstand|waffenruhe|frieden\w*|einigung|entwarnung|genesen|besiegt|"
    r"nobelpreis\w*|fortschritt\w*|hoffnung(?!slos)\w*|(?<!un)wirksam\w*|zugelassen|zulassung|"
    r"(?<!se)(?<!pro)(?<!ob)cure[sd]?|breakthrough|rescued|released|ceasefire|truce|peace|"
    r"vaccine\w*|(?<!dis)agreement)\b",
    _FLAGS)
#: 20.2.5: Das Gegenteil ist keine gute Nachricht: "Keine Einigung", "Friedensgespräche
#: gescheitert", "Hoffnung schwindet", "Unzufriedenheit wächst".
_DOCH_NICHT = re.compile(
    r"\b(?:kein\w*|nicht|nie|ohne|gescheiter\w*|scheiter\w*|platz(?:t|en)|geplatzt|schwinde\w*|"
    r"abgebrochen|abgelehnt|verworfen|bruch|gebrochen|un\w*frieden\w*|zufrieden\w*|no|not|without|"
    r"fail\w*|collapse\w*|break(?:s|ing)?\s+down|reject\w*|unlikely|fades?|fading)\b", _FLAGS)
#: Sport, Promis, Unterhaltung: kommen weiter hinten, wenn es Wichtigeres gibt.
_LEICHT = re.compile(
    r"\b\w*(?:olympi\w*|fußball|fussball|bundesliga|champions league|dfb|pokal|spieltag|"
    # 20.2.5: der Golf von Mexiko und der Persische Golf sind kein Sport.
    r"transfer\w*|formel 1|tennis|handball|basketball|eishockey|skispringen|biathlon|"
    r"(?<!persischer )(?<!persischen )(?<!arabischen )golf(?!\s+(?:von|region|staat))|"
    r"(?<!tran)(?<!pas)sport\w*|promi\w*|stars?|serie|film\w*|kino|musik\w*|konzert\w*|"
    r"horoskop\w*|"
    r"rezept\w*|gewinnspiel|rätsel|kolumne|quiz|podcast|lifestyle|royals?|dschungelcamp|netflix|"
    r"football|soccer|olympic\w*|celebrity|movie|album|recipe|horoscope|leichtathletik)\b",
    _FLAGS)
#: Auf Deutsch immer Unterhaltung, auf Englisch meist ein Verb ("New figures show ...").
_SHOW = {"de": re.compile(r"\b\w*shows?\b", _FLAGS),
         "en": re.compile(r"\b(?:tv|talk|game|reality|quiz|fashion|chat)[ -]shows?\b", _FLAGS)}
#: 20.2.4: Kurze Woerter nur am Wortanfang. Sonst steckte "Merz" in "Commerzbank" und "Schmerz",
#: "Sport" in "Transport", "Iran" in "Tirana" und "Trump" in "Strumpf".
_THEMEN = {
    "ukraine": re.compile(r"ukrain|russland|russisch|putin|kiew|moskau|kreml|selensk", _FLAGS),
    "nahost": re.compile(r"gaza|israel|hamas|hisbollah|nahost|palästin|libanon|syrien|\biran|"
                         r"huthi|houthi", _FLAGS),
    "usa": re.compile(r"\btrump(?!f)|\busa\b|washington|weißes haus|white house|vereinigte staaten",
                      _FLAGS),
    "bund": re.compile(r"bundestag|\bmerz\b|scholz|koalition|bundesregierung|kanzler|bundesrat|"
                       r"haushalt", _FLAGS),
    "klima": re.compile(r"klima|\bco2\b|erderwärmung", _FLAGS),
    "wetter": re.compile(r"wetter|(?<!an)sturm|schnee|glatteis|\bhitze|orkan|hochwasser", _FLAGS),
    "sport": re.compile(r"fußball|fussball|bundesliga|olympi|tennis|formel 1|handball|"
                        r"(?<!tran)(?<!pas)sport|\bdfb\b|pokal(?!yp)|champions", _FLAGS),
    "wirtschaft": re.compile(r"\bdax\b|börse|inflation|konjunktur|wirtschaft|insolvenz|zinsen|"
                             r"\bezb\b|rezession", _FLAGS),
    "gesundheit": re.compile(r"krebs|impfstoff|heilmittel|klinik|krankenhaus|pandemie|"
                             r"medikament", _FLAGS),
    "china": re.compile(r"china|taiwan|peking", _FLAGS),
}
_STOPP = frozenset({
    "aber", "about", "after", "auch", "been", "bei", "beim", "dass", "diese", "dieser",
    "dieses", "einem", "einen", "einer", "eines", "from", "gegen", "haben", "hatte", "have",
    "ihre", "ihren", "immer", "into", "jetzt", "kann", "mehr", "more", "nach", "neue", "neuen",
    "neuer", "nicht", "noch", "nur", "oder", "ohne", "over", "schon", "sein", "sind", "soll",
    "sollen", "than", "that", "their", "this", "unter", "vom", "wegen", "werden", "will",
    "wird", "with", "wurde", "wurden", "zum", "zur", "zwischen", "über",
})


def _stufe(text: str, sprache: str) -> float:
    wert = 0.0
    if _SCHWER_HOCH.search(text) or (sprache == "en" and _KRIEG_EN.search(text)):
        wert += 5.0
    elif _SCHWER_MITTEL.search(text):
        wert += 2.5
    if _GUT.search(text) and not _DOCH_NICHT.search(text):
        wert += 3.2
    if _LEICHT.search(text) or _SHOW["en" if sprache == "en" else "de"].search(text):
        wert -= 2.0
    return wert


def wertung(titel: str, anriss: str = "", sprache: str = "de") -> float:
    """Wie schwer oder erfreulich eine Meldung ist: der Titel zaehlt voll, der Anriss halb."""
    return max(-3.0, min(9.0, _stufe(titel, sprache) + 0.5 * _stufe(anriss, sprache)))


def _alter_stunden(datum: str, jetzt: datetime) -> float:
    try:
        zeitpunkt = datetime.fromisoformat(datum)
    except ValueError:
        return 12.0
    return max(0.0, min(96.0, (jetzt - zeitpunkt).total_seconds() / 3600.0))


def _themen(titel: str, anriss: str) -> tuple[frozenset[str], frozenset[str]]:
    """(Themenmarken, Wortstaemme) -- damit dasselbe Thema nicht hintereinander steht."""
    text = f"{titel} {anriss[:120]}"
    marken = frozenset(name for name, muster in _THEMEN.items() if muster.search(text))
    woerter = re.findall(r"[a-zäöüß]{5,}", titel.lower())
    staemme = frozenset(w[:6] for w in woerter if w not in _STOPP)
    return marken, staemme


def _aehnlich(a: tuple[frozenset[str], frozenset[str]],
              b: tuple[frozenset[str], frozenset[str]]) -> float:
    if a[0] & b[0]:
        return 0.9
    klein = min(len(a[1]), len(b[1]))
    if klein < 2:
        return 0.0
    return len(a[1] & b[1]) / klein


def rangfolge(meldungen: list[Meldung], jetzt: datetime | None = None) -> list[Meldung]:
    """Die Meldungen in der Reihenfolge fuer die Startseite.

    Erst ein Gewicht je Meldung: Aktualitaet (halbiert sich alle 12 Stunden) plus Gewicht der
    Quelle plus Schwere oder Freude. Dann wird gierig ausgewaehlt und dabei bestraft, was dem
    Thema der letzten vier Meldungen ähnelt oder von derselben Quelle wie die letzten zwei
    kommt. So steht Krieg vor Olympia, ein Heilmittel weit vorn -- und nicht fuenfmal
    dasselbe Thema oder dreimal dieselbe Quelle hintereinander.
    """
    jetzt = jetzt or datetime.now(UTC)
    if jetzt.tzinfo is None:
        jetzt = jetzt.replace(tzinfo=UTC)
    basis = []
    for index, m in enumerate(meldungen):
        alter = _alter_stunden(m.datum, jetzt) if m.datum else 12.0
        punkte = (3.0 * math.pow(0.5, alter / 12.0) + GEWICHT_QUELLE.get(m.quelle, 0.3)
                  + wertung(m.titel, m.anriss, m.sprache))
        basis.append((punkte, index, m, _themen(m.titel, m.anriss)))
    basis.sort(key=lambda e: (-e[0], e[1]))
    rest = basis[:200]
    gewaehlt: list[tuple[float, int, Meldung, tuple[frozenset[str], frozenset[str]]]] = []
    while rest:
        beste = None
        bester_wert = -1e9
        for eintrag in rest:
            strafe = 0.0
            for abstand, davor in enumerate(reversed(gewaehlt[-4:])):
                # Die letzten zwei zaehlen stark, die davor weniger.
                strafe = max(strafe, _aehnlich(eintrag[3], davor[3]) * (3.4 if abstand < 2
                                                                        else 1.8))
            wert = eintrag[0] - strafe
            if gewaehlt and eintrag[2].quelle == gewaehlt[-1][2].quelle:
                wert -= 0.9
            if len(gewaehlt) > 1 and eintrag[2].quelle == gewaehlt[-2][2].quelle:
                wert -= 0.5
            if wert > bester_wert:
                bester_wert, beste = wert, eintrag
        assert beste is not None
        rest.remove(beste)
        gewaehlt.append(beste)
    return [e[2] for e in gewaehlt]


# -- Abruf mit Zwischenspeicher ----------------------------------------------------------------

def _holen(client: httpx.Client, url: str) -> httpx.Response:
    try:
        antwort = netguard.get(client, url, max_bytes=MAX_BYTES, follow_redirects=False,
                               headers={"Accept": "application/json, application/rss+xml, "
                                                  "application/xml;q=0.9, */*;q=0.5"})
    except netguard.BlockedTarget:
        raise NachrichtenFehler("Die Quelle ist nicht öffentlich erreichbar.") from None
    except netguard.TooLarge:
        raise NachrichtenFehler("Die Antwort der Quelle ist zu groß.") from None
    except httpx.HTTPError:
        raise NachrichtenFehler("Die Quelle ist gerade nicht erreichbar.") from None
    if antwort.status_code != 200:
        raise NachrichtenFehler(f"Die Quelle antwortet mit HTTP {antwort.status_code}.")
    return antwort


def quellen_fuer(sprache: str) -> list[tuple[str, str, str]]:
    """(Quelle, Sprache, Adresse) -- feste Liste je Sprache der Oberflaeche.

    1.1.0: auf Deutsch nur deutschsprachige Quellen, auf Englisch nur englische."""
    sprache = "en" if sprache == "en" else "de"
    return [(quelle, sprache, url) for quelle, url in QUELLEN[sprache]]


def _eine_quelle(client: httpx.Client, quelle: str, sprache: str, url: str) -> list[Meldung]:
    antwort = _holen(client, url)
    if quelle == "tagesschau":
        try:
            return lies_tagesschau(antwort.json())
        except ValueError:
            raise NachrichtenFehler("tagesschau liefert kein gültiges JSON.") from None
    text = zeichensatz.lesen(antwort.content, antwort.headers.get("content-type", ""))
    return lies_rss(text, quelle, sprache)


#: So viele Quellen gleichzeitig -- 19 hintereinander wuerden die Seite aufhalten.
PARALLEL = 8


def _alle_holen(arbeit: httpx.Client, sprache: str) -> tuple[list[Meldung], list[str]]:
    """Alle Quellen der Sprache, parallel und innerhalb der Zeitgrenze.

    Kein Hintergrund-Thread: Die Aufrufe sind danach fertig oder (bei Zeitgrenze) laufen hoechstens
    noch bis zum Zeitlimit des einzelnen Abrufs aus. Die Ergebnisse stehen in der Reihenfolge der
    Quellenliste, egal wer zuerst fertig war -- gleiche Eingabe, gleiche Liste.
    """
    quellen = quellen_fuer(sprache)
    ergebnisse: dict[int, list[Meldung]] = {}
    fehler: dict[int, str] = {}
    pool = ThreadPoolExecutor(max_workers=PARALLEL)
    try:
        auftraege = {pool.submit(_eine_quelle, arbeit, q, s, u): i
                     for i, (q, s, u) in enumerate(quellen)}
        try:
            for fertig in as_completed(auftraege, timeout=ZEIT_GESAMT):
                index = auftraege[fertig]
                try:
                    ergebnisse[index] = fertig.result()
                except NachrichtenFehler as exc:
                    fehler[index] = str(exc)
                except Exception:
                    fehler[index] = "Die Quelle lässt sich gerade nicht lesen."
        except TimeoutError:
            for fertig, index in auftraege.items():
                if not fertig.done():
                    fehler[index] = "Diesmal keine Zeit mehr, gleich wieder."
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    meldungen = [m for i in sorted(ergebnisse) for m in ergebnisse[i]]
    meldungen_fehler = [f"{NAMEN[quellen[i][0]]}: {fehler[i]}" for i in sorted(fehler)]
    return meldungen, meldungen_fehler


_SPEICHER: dict[str, tuple[float, dict[str, Any]]] = {}
_SPERRE = threading.Lock()
_HOLT: dict[str, threading.Lock] = {}


def neueste(sprache: str = "de", *, client: httpx.Client | None = None,
            jetzt: float | None = None) -> dict[str, Any]:
    """Die neuesten Meldungen aller Quellen, die juengsten zuerst (zehn Minuten gemerkt)."""
    sprache = "en" if sprache == "en" else "de"
    jetzt = time.monotonic() if jetzt is None else jetzt
    with _SPERRE:
        gemerkt = _SPEICHER.get(sprache)
        if gemerkt and jetzt - gemerkt[0] < TTL:
            return gemerkt[1]
        sperre = _HOLT.setdefault(sprache, threading.Lock())
    # Nur ein Abruf je Sprache gleichzeitig -- die anderen warten und nehmen sein Ergebnis.
    with sperre:
        with _SPERRE:
            gemerkt = _SPEICHER.get(sprache)
            if gemerkt and jetzt - gemerkt[0] < TTL:
                return gemerkt[1]
        eigener = client is None
        arbeit = client or netguard.guarded_client(
            timeout=ZEIT_JE_QUELLE, follow_redirects=False,
            headers={"User-Agent": AGENT})
        try:
            meldungen, fehler = _alle_holen(arbeit, sprache)
        finally:
            if eigener:
                arbeit.close()
        gesehen: set[str] = set()
        eindeutig = []
        for meldung in meldungen:
            if meldung.id not in gesehen:
                gesehen.add(meldung.id)
                eindeutig.append(meldung)
        ergebnis: dict[str, Any] = {
            "meldungen": [asdict(m) for m in rangfolge(eindeutig)[:MAX_GESAMT]],
            "stand": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        if fehler:
            ergebnis["fehler"] = fehler
        # Ganz leer (alle Quellen weg) nur eine Minute merken, damit es bald neu versucht.
        merken = jetzt if eindeutig else jetzt - TTL + 60
        with _SPERRE:
            _SPEICHER[sprache] = (merken, ergebnis)
        return ergebnis


#: Alle Hosts, von denen Meldungen kommen duerfen (fuer Aquaticy Standard und Max: nur diese
#: Links darf "Fasse diese Nachricht zusammen" lesen).
ALLE_LINK_HOSTS = frozenset(h for hosts in LINK_HOSTS.values() for h in hosts)


def quelle_zu_link(link: str) -> str:
    """Die Quelle (z. B. "faz") zu einem https-Link auf einem Host der Quellen -- sonst leer."""
    try:
        teile = urlsplit(str(link))
        port = teile.port  # 20.2.3: wirft bei ungueltigem Port
    except ValueError:
        return ""
    if teile.scheme != "https" or teile.username or teile.password:
        return ""
    if port not in (None, 443):
        return ""
    host = (teile.hostname or "").lower()
    for quelle, hosts in LINK_HOSTS.items():
        if host in hosts:
            return quelle
    return ""


def zwischengespeichert() -> list[dict[str, Any]]:
    """Alle Meldungen, die gerade im Zwischenspeicher liegen -- ohne neuen Abruf (1.4.2)."""
    with _SPERRE:
        return [dict(m) for _, (_, ergebnis) in list(_SPEICHER.items())
                for m in ergebnis.get("meldungen", []) if isinstance(m, dict)]


def finden_link(link: str) -> dict[str, Any] | None:
    """Eine Meldung aus dem Zwischenspeicher zu ihrem Link -- nie eine Adresse von aussen."""
    with _SPERRE:
        for _, (_, ergebnis) in list(_SPEICHER.items()):
            for meldung in ergebnis.get("meldungen", []):
                if meldung.get("link") == link:
                    return dict(meldung)
    return None


def finden(kennung: str, sprache: str = "de") -> dict[str, Any] | None:
    """Eine Meldung aus dem Zwischenspeicher -- nie eine Adresse von aussen."""
    with _SPERRE:
        for _, (_, ergebnis) in list(_SPEICHER.items()):
            for meldung in ergebnis.get("meldungen", []):
                if meldung.get("id") == kennung:
                    return dict(meldung)
    return None

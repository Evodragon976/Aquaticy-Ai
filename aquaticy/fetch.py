"""Seitenabruf: HTTP holen, saeubern, Text extrahieren.

Aufbau der Cookie-/Popup-Behandlung:

* **Stufe 1** -- reines HTTP ohne JavaScript. Consent-Banner sind dann meist
  gar nicht im DOM; was doch drin ist, entfernen wir per Selektor-Blockliste
  aus :mod:`aquaticy.selectors` (`selectors.yaml`).
* **Stufe 2** -- pruefen, ob die Extraktion geklappt hat. Bleibt zu wenig Text
  uebrig und stehen Consent-Marker im HTML, gilt die Seite als Consent-Wall.
* **Stufe 3** -- optionaler Playwright-Fallback in :mod:`aquaticy.browser`.

Gesperrte Inhalte (Paywall, Login, Captcha) werden **nie** umgangen.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import httpx
import yaml
from selectolax.parser import HTMLParser

from aquaticy import netguard, zeichensatz
from aquaticy.extract import extract_product, has_spec_heading
from aquaticy.models import PageResult, domain_of

SELECTORS_PATH = Path(__file__).with_name("selectors.yaml")


MIN_CONTENT_CHARS = 200

BOT_WALL_MAX_TEXT = 1500

MAX_TEXT_CHARS = 20_000


MAX_REDIRECTS = 5

MAX_HTML_BYTES = 4_000_000

MAX_PDF_BYTES = 25_000_000


MAX_VISUAL_BYTES = 10_000_000

ROBOTS_MAX_BYTES = 512_000

MAX_PDF_PAGES = 40
#: 20.2.4: so lange (Sekunden) und so viele Zeichen liest Aquaticy hoechstens aus einer PDF.
PDF_ZEIT = 20.0
MAX_PDF_CHARS = 1_000_000
#: 20.2.5: So viele Zeichenbefehle einer Seite (oder Grafik darin) liest Aquaticy hoechstens.
PDF_BEFEHLE = 500_000


@dataclass(slots=True)
class SiteRules:
    """Inhalt der `selectors.yaml`."""

    strip_selectors: list[str] = field(default_factory=list)
    consent_phrases: list[str] = field(default_factory=list)
    consent_wall_markers: list[str] = field(default_factory=list)
    blocked_markers: list[str] = field(default_factory=list)
    blocked_html_markers: list[str] = field(default_factory=list)
    paywall_markers: list[str] = field(default_factory=list)
    known_blocking_domains: list[str] = field(default_factory=list)

    cmp_reject_selectors: list[str] = field(default_factory=list)
    reject_text_pattern: str = ""
    overlay_remove_selectors: list[str] = field(default_factory=list)


@lru_cache(maxsize=4)
def load_rules(path: str | None = None) -> SiteRules:
    """Laedt `selectors.yaml` (gecacht)."""
    target = Path(path) if path else SELECTORS_PATH
    data: dict[str, list[str]] = {}
    if target.is_file():
        loaded = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    return SiteRules(
        strip_selectors=list(data.get("strip_selectors") or []),
        consent_phrases=[phrase.lower() for phrase in data.get("consent_phrases") or []],
        consent_wall_markers=[m.lower() for m in data.get("consent_wall_markers") or []],
        blocked_markers=[m.lower() for m in data.get("blocked_markers") or []],
        blocked_html_markers=[m.lower() for m in data.get("blocked_html_markers") or []],
        paywall_markers=[m.lower() for m in data.get("paywall_markers") or []],
        known_blocking_domains=[d.lower() for d in data.get("known_blocking_domains") or []],
        cmp_reject_selectors=list(data.get("cmp_reject_selectors") or []),
        reject_text_pattern=str(data.get("reject_text_pattern") or ""),
        overlay_remove_selectors=list(data.get("overlay_remove_selectors") or []),
    )


_NIE_INHALT = frozenset({"script", "style", "noscript", "template", "svg", "iframe"})


_TRAEGER = frozenset({"html", "body", "main", "article"})


_GROSSER_ANTEIL = 0.5


#: 20.2.4: So viele Tags und so viele offene Ebenen einer fremden Seite liest Aquaticy hoechstens.
#: Die Leser (selectolax, trafilatura) werden sonst mit der Menge quadratisch langsam: 4 MB aus
#: "<div>" hielten den ganzen Server rund 30 Minuten an. Fuer eine Antwort zaehlen ohnehin nur
#: die ersten 20.000 Zeichen Text.
MAX_TAGS = 30_000
MAX_EBENEN = 1_000
_TAG_ANFANG = re.compile(r"<(?:(/?)([A-Za-z][A-Za-z0-9:-]*)([^<>]*)|!--)")
#: Diese Tags oeffnen keine Ebene: ohne Inhalt, oder der Leser schliesst sie von selbst.
_OHNE_EBENE = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
    "source", "track", "wbr", "p", "li", "dt", "dd", "tr", "td", "th", "tbody", "thead",
    "tfoot", "colgroup", "caption", "option", "optgroup", "rt", "rp", "html", "head", "body"})
_ROHTEXT = frozenset({"script", "style", "textarea", "title", "xmp"})


def handlich(html: str) -> str:
    """*html* bis zur Grenze oben -- der Rest einer uebergrossen Seite faellt weg."""
    stelle = zahl = ebenen = grafik = 0
    while tag := _TAG_ANFANG.search(html, stelle):
        stelle = tag.end()
        if tag.group(2) is None:  # Kommentar
            ende = html.find("-->", stelle)
            if ende < 0:
                return html
            stelle = ende + 3
            continue
        name = tag.group(2).lower()
        if name == "svg":
            grafik = max(0, grafik + (-1 if tag.group(1) else 1))
        if tag.group(1):
            if name not in _OHNE_EBENE:
                ebenen = max(0, ebenen - 1)
            continue
        zahl += 1
        if name in _ROHTEXT and not grafik:
            zu = re.compile(f"</{name}", re.IGNORECASE).search(html, stelle)
            if zu is None:
                return html
            stelle = zu.end()
        elif name not in _OHNE_EBENE and not (grafik and tag.group(3).endswith("/")):
            ebenen += 1
        if zahl > MAX_TAGS or ebenen > MAX_EBENEN:
            return html[:tag.start()]
    return html


def strip_noise(html: str, rules: SiteRules | None = None) -> str:
    """Entfernt Consent-Banner, Overlays und Navigationsballast aus *html*.

    Die Selektoren suchen nach Teilwoertern ("cookie", "cmp", "modal"). Das
    trifft manchmal mehr als einen Banner: Adobe-Seiten nennen jeden Baustein
    "cmp-...", und manche Plugins setzen eine Cookie-Klasse auf ``<body>``.
    Deshalb bleiben Seitentraeger und alles, was den Grossteil des Texts
    enthaelt, stehen.
    """
    rules = rules or load_rules()
    tree = HTMLParser(html)
    wurzel = tree.body or tree.root
    gesamt = len(wurzel.text(separator=" ", strip=True)) if wurzel is not None else 0
    for selector in rules.strip_selectors:
        try:
            nodes = tree.css(selector)
        except Exception:
            continue
        inhalt = [n for n in nodes if n.tag not in _NIE_INHALT]
        if inhalt and gesamt > 0:
            weg = sum(len(n.text(separator=" ", strip=True)) for n in inhalt)
            if weg > 2000 and weg > gesamt * _GROSSER_ANTEIL:
                continue
        for node in nodes:
            if node.tag not in _NIE_INHALT and _traegt_inhalt(node, gesamt):
                continue
            node.decompose()
    return tree.html or ""


def _traegt_inhalt(node: Any, gesamt: int) -> bool:
    """Haelt dieser Knoten den Inhalt der Seite statt eines Banners?"""
    if node.tag in _TRAEGER:
        return True
    if node.css_first("main, article") is not None:
        return True
    eigener = len(node.text(separator=" ", strip=True))
    return gesamt > 0 and eigener > 2000 and eigener > gesamt * _GROSSER_ANTEIL


def _is_consent_paragraph(paragraph: str, phrases: list[str]) -> bool:
    """Besteht der Absatz im Wesentlichen aus Consent-Formulierungen?"""
    lowered = paragraph.lower()
    hits = sum(1 for phrase in phrases if phrase in lowered)
    if hits == 0:
        return False

    return hits >= 2 or len(paragraph) < 400


def drop_consent_paragraphs(text: str, rules: SiteRules | None = None) -> str:
    """Streicht Absaetze, die nur Cookie-Hinweise enthalten."""
    rules = rules or load_rules()
    if not text:
        return text
    kept = [
        paragraph
        for paragraph in text.split("\n")
        if not _is_consent_paragraph(paragraph, rules.consent_phrases)
    ]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


#: Ein schliessendes Tag direkt vor einem oeffnenden ("</span><h1>"), und Satzzeichen direkt vor
#: einem oeffnenden Tag ("Trump.<span>"): trafilatura klebt sonst die Texte ohne Leerzeichen
#: zusammen ("DezemberHat Trump", "bezeichnet?Eine").
_TAG_LUECKE = re.compile(r"(</[A-Za-z][A-Za-z0-9]*>)(?=<[A-Za-z])|([.!?:,;])(?=<[A-Za-z])")


def _luecken(html: str) -> str:
    return _TAG_LUECKE.sub(lambda m: (m.group(1) or m.group(2)) + " ", html)


def extract_text(html: str, url: str = "", rules: SiteRules | None = None) -> str:
    """Stufe 1 komplett: saeubern, trafilatura, Consent-Absaetze streichen."""
    rules = rules or load_rules()
    if not html:
        return ""
    cleaned = _luecken(strip_noise(html, rules))
    # 20.0.0: erst hier laden -- der Import kostet rund 0,4 s und Speicher, bei jedem Start
    # (auch bei jedem Kaltstart auf Vercel), obwohl viele Sitzungen nie eine Seite lesen.
    import trafilatura

    text = (
        trafilatura.extract(
            cleaned,
            url=url or None,
            include_comments=False,
            include_tables=True,
            favor_recall=True,
            no_fallback=False,
        )
        or ""
    )
    if not text.strip():
        text = HTMLParser(cleaned).text(separator="\n", strip=True) or ""
    return drop_consent_paragraphs(text, rules)


@dataclass(frozen=True, slots=True)
class PdfText:
    """Was sich aus einer PDF lesen liess."""

    text: str = ""
    titel: str = ""
    seiten: int = 0
    gelesen: int = 0
    passwort: bool = False


def pdf_lesen(data: bytes) -> PdfText:
    """Zieht den Text aus PDF-Bytes -- Seite fuer Seite.

    Datenblaetter, Speisekarten und Preislisten stecken oft in PDFs -- vorher war jedes davon
    ein blinder Fleck. Gescannte PDFs ohne Textebene liefern leeren Text; OCR machen wir
    bewusst nicht.

    20.2.4 (wie in Aquaticy-Drive): Eine kaputte Seite nimmt die anderen nicht mehr mit, ein
    Passwort heisst Passwort und nicht "Scan", und nach :data:`PDF_ZEIT` Sekunden ist Schluss.
    20.2.5: Auch mitten in einer Seite. Vorher galt die Zeit nur zwischen den Seiten, und eine
    PDF von 50 KB mit einer einzigen riesigen Seite rechnete minutenlang.
    """
    try:
        from pypdf import apply_configuration
    except ImportError:
        return PdfText()
    with apply_configuration(stream_parsing_work_maximum_count=PDF_BEFEHLE):
        return _pdf_lesen(data)


def _pdf_lesen(data: bytes) -> PdfText:
    import io

    from pypdf import PdfReader

    beginn = time.monotonic()

    def uhr(*_args: Any) -> None:
        if time.monotonic() - beginn > PDF_ZEIT:
            raise TimeoutError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            return PdfText(passwort=True)
        seiten = len(reader.pages)
    except Exception:
        return PdfText()
    teile: list[str] = []
    gelesen = zeichen = 0
    for nummer in range(min(seiten, MAX_PDF_PAGES)):
        if time.monotonic() - beginn > PDF_ZEIT or zeichen > MAX_PDF_CHARS:
            break
        try:
            teil = (reader.pages[nummer].extract_text(visitor_operand_before=uhr) or "").strip()
        except TimeoutError:
            break
        except Exception:
            teil = ""
        gelesen = nummer + 1
        zeichen += len(teil)
        if teil:
            teile.append(teil)
    try:
        titel = str(getattr(reader.metadata, "title", "") or "").strip()
    except Exception:
        titel = ""
    return PdfText("\n\n".join(teile), titel, seiten, gelesen)


def extract_pdf_text(data: bytes) -> tuple[str, str]:
    """(Text, Titel) einer PDF; ("", "") wenn nichts lesbar ist. Siehe :func:`pdf_lesen`."""
    pdf = pdf_lesen(data)
    return pdf.text, pdf.titel


def page_title(html: str) -> str:
    """Titel der Seite (aus `<title>` oder `og:title`)."""
    tree = HTMLParser(html)
    node = tree.css_first("title")
    title = node.text(strip=True) if node else ""
    if not title:
        meta = tree.css_first('meta[property="og:title"]')
        title = (meta.attributes.get("content") or "").strip() if meta else ""
    return re.sub(r"\s+", " ", title)[:200]


def _contains_any(haystack: str, needles: list[str]) -> str:
    for needle in needles:
        if needle in haystack:
            return needle
    return ""


def classify_failure(
    html: str, text: str, status_code: int | None = None, rules: SiteRules | None = None
) -> str:
    """Entscheidet, ob und warum ein Abruf als gescheitert gilt.

    Returns:
        Leerer String, wenn alles in Ordnung ist, sonst einer der Gruende
        `blocked_http_<code>`, `blocked_bot_wall`, `paywall`,
        `consent_required`, `empty`.
    """
    rules = rules or load_rules()
    html_lower = html.lower()
    text_lower = text.lower()

    if status_code in (401, 402, 403, 407, 429):
        return f"blocked_http_{status_code}"
    if len(text.strip()) < BOT_WALL_MAX_TEXT and (
        _contains_any(text_lower, rules.blocked_markers)
        or _contains_any(page_title(html).lower(), rules.blocked_markers)
        or _contains_any(html_lower[:200_000], rules.blocked_html_markers)
    ):
        return "blocked_bot_wall"

    enough_text = len(text.strip()) >= MIN_CONTENT_CHARS
    if not enough_text:
        if _contains_any(html_lower[:200_000], rules.consent_wall_markers) or _contains_any(
            text_lower, rules.consent_phrases
        ):
            return "consent_required"

        if _contains_any(text_lower, rules.paywall_markers) or _contains_any(
            html_lower[:200_000], rules.paywall_markers
        ):
            return "paywall"
        return "empty"

    consent_hits = sum(1 for phrase in rules.consent_phrases if phrase in text_lower)
    if consent_hits >= 3 and len(text.strip()) < 1200:
        return "consent_required"

    if len(text.strip()) < 900 and _contains_any(text_lower, rules.paywall_markers):
        return "paywall"

    return ""


def needs_browser(html: str, text: str, rules: SiteRules | None = None) -> bool:
    """Wuerde ein JavaScript-Rendering (Stufe 3) hier vermutlich helfen?"""
    reason = classify_failure(html, text, None, rules)
    return reason in {"consent_required", "empty"}


def _robots_path(value: str) -> str:
    unreserved = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~"

    def escape(match: re.Match[str]) -> str:
        byte = int(match[0][1:], 16)
        char = chr(byte)
        return char if char in unreserved else f"%{byte:02X}"

    value = re.sub(r"%[0-9A-Fa-f]{2}", escape, value)
    return "".join(char if ord(char) < 128 else "".join(f"%{byte:02X}" for byte in char.encode())
                   for char in value)


class RobotsRules:
    """Die Regeln einer robots.txt -- nach RFC 9309 (seit 9.5.34).

    Vorher lief das ueber ``urllib.robotparser``. Der nimmt die *erste*
    passende Regel statt der laengsten, kennt die Platzhalter ``*`` und ``$``
    nicht -- "Allow: /" vor "Disallow: /privat" gab alles frei, und
    "Disallow: /*.pdf$" sperrte nichts.
    """

    def __init__(self, regeln: list[tuple[bool, str]]) -> None:
        self._regeln = [(erlaubt, muster, self._regex(muster)) for erlaubt, muster in regeln]

    @staticmethod
    def _regex(muster: str) -> re.Pattern[str]:
        ende = muster.endswith("$")
        rumpf = muster[:-1] if ende else muster
        teile = [re.escape(_robots_path(stueck)) for stueck in rumpf.split("*")]
        pattern = teile[0]
        for index, part in enumerate(teile[1:], start=1):
            pattern += (".*" + part if ende and index == len(teile) - 1
                        else "(?>.*?" + part + ")")
        return re.compile(pattern + (r"\Z" if ende else ""), re.DOTALL)

    @classmethod
    def parse(cls, text: str, user_agent: str) -> RobotsRules:
        """Nur die am genauesten passende Gruppe; gleich genaue Gruppen zusammen."""
        name = user_agent.split("/")[0].strip().lower()
        groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
        agents: list[str] = []
        rules: list[tuple[bool, str]] = []
        in_rules = False
        for line in text.removeprefix("\ufeff").splitlines():
            field, separator, value = line.split("#", 1)[0].strip().partition(":")
            if not separator:
                continue
            field, value = field.strip().lower(), value.strip()
            if field in ("user-agent", "useragent"):
                if in_rules:
                    groups.append((agents, rules))
                    agents, rules, in_rules = [], [], False
                agents.append(value.lower())
            elif field in ("allow", "disallow"):
                in_rules = True
                if value:
                    rules.append((field == "allow", value))
        groups.append((agents, rules))
        ranked = [(max((len(a) for a in names if a and a != "*" and a in name), default=0),
                   "*" in names, rows) for names, rows in groups]
        longest = max((score for score, _, _ in ranked), default=0)
        return cls([rule for score, wildcard, rows in ranked
                    if (score == longest if longest else wildcard) for rule in rows])

    def allows(self, url: str) -> bool:
        teile = urlparse(url)
        pfad = _robots_path(teile.path or "/") + (
            "?" + _robots_path(teile.query) if teile.query else "")
        if pfad == "/robots.txt":
            return True
        bester: tuple[int, bool] | None = None
        for erlaubt, muster, regex in self._regeln:
            if regex.match(pfad):
                length = len(unquote(muster.removesuffix("$").replace("*", "")).encode("utf-8"))
                kandidat = (length, erlaubt)

                if bester is None or kandidat > bester:
                    bester = kandidat
        return True if bester is None else bester[1]


ROBOTS_TTL = 24 * 3600
ROBOTS_ERROR_TTL = 300


class RobotsPolicy:
    """Fragt und cached `robots.txt` je Origin."""

    _GESPERRT = RobotsRules([(False, "/")])

    def __init__(self, client: httpx.Client, user_agent: str) -> None:
        self._client = client
        self._user_agent = user_agent
        self._parsers: dict[str, tuple[RobotsRules | None, float]] = {}
        self._lock = threading.Lock()
        self._origin_locks: dict[str, threading.Lock] = {}

    def allows(self, url: str) -> bool:
        """Darf *url* laut robots.txt abgerufen werden?

        Fehlt die robots.txt (4xx), ist alles erlaubt. Antwortet der Server mit
        einem Fehler (5xx) oder gar nicht, gilt nach RFC 9309 alles als
        gesperrt -- fuer ein paar Minuten, dann wird neu gefragt.
        """
        return not self.check(url)

    def check(self, url: str) -> str:
        """"" wenn *url* abgerufen werden darf -- sonst ``robots_disallowed``
        (die Seite will es nicht) oder ``robots_unavailable`` (die robots.txt
        war gerade nicht zu bekommen; das geht meist bald vorbei)."""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return "robots_disallowed"
        origin = f"{parsed.scheme}://{parsed.netloc}"

        with self._lock:
            bekannt = self._frisch(origin)
            sperre = None if bekannt else self._origin_locks.setdefault(origin, threading.Lock())
        if sperre is not None:
            with sperre:
                with self._lock:
                    bekannt = self._frisch(origin)
                if not bekannt:
                    geladen, dauer = self._load(origin)
                    with self._lock:
                        self._parsers[origin] = (geladen, time.monotonic() + dauer)
                        self._origin_locks.pop(origin, None)
        with self._lock:
            regeln = self._parsers.get(origin, (None, 0.0))[0]
        if regeln is None or regeln.allows(url):
            return ""
        return "robots_unavailable" if regeln is self._GESPERRT else "robots_disallowed"

    def _frisch(self, origin: str) -> bool:
        eintrag = self._parsers.get(origin)
        return eintrag is not None and eintrag[1] > time.monotonic()

    def _load(self, origin: str) -> tuple[RobotsRules | None, float]:
        try:
            response = netguard.get(self._client, urljoin(origin, "/robots.txt"),
                                    max_bytes=(lambda _kopf: (ROBOTS_MAX_BYTES, True)),
                                    timeout=10)
        except netguard.BlockedTarget:
            return None, ROBOTS_ERROR_TTL
        except httpx.HTTPError:
            return self._GESPERRT, ROBOTS_ERROR_TTL
        if response.status_code >= 500 or 300 <= response.status_code < 400:
            return self._GESPERRT, ROBOTS_ERROR_TTL
        if response.status_code >= 400:
            return None, ROBOTS_TTL
        # 20.2.5: nie response.text -- httpx nimmt den Zeichensatz, den die Quelle nennt. Mit
        # "charset=punycode" hielt eine fremde robots.txt Aquaticy lange an.
        text = zeichensatz.lesen(response.content, response.headers.get("content-type", ""))
        return RobotsRules.parse(text, self._user_agent), ROBOTS_TTL


class DomainThrottle:
    """Sorgt fuer maximal einen Request pro Sekunde und Domain."""

    def __init__(self, delay_seconds: float = 1.0) -> None:
        self.delay = max(0.0, delay_seconds)
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, domain: str) -> float:
        """Blockiert, bis der naechste Request erlaubt ist; gibt die Wartezeit zurueck."""
        if self.delay <= 0 or not domain:
            return 0.0
        with self._lock:
            now = time.monotonic()
            earliest = self._last.get(domain, 0.0) + self.delay
            sleep_for = max(0.0, earliest - now)
            self._last[domain] = now + sleep_for
        if sleep_for:
            time.sleep(sleep_for)
        return sleep_for


HTML_CONTENT_TYPES = ("text/html", "application/xhtml", "text/plain", "application/xml")
IMAGE_CONTENT_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")


EUMETSAT_LATEST_IMAGE = (
    "https://view.eumetsat.int/geoserver/wms?service=WMS&version=1.3.0&request=GetMap"
    "&layers=msg_fes:ir108,backgrounds:ne_10m_coastline,backgrounds:ne_boundary_lines_land"
    "&bbox=-6500000,-6500000,6500000,6500000&width=1200&height=1200"
    "&srs=AUTO:97004,9001,0,0&styles=&format=image/png&bgcolor=0xCCCCCC"
)


def dynamic_visual_page(url: str) -> bool:
    """Pages whose useful pixels are rendered by JavaScript, not an ``img`` tag."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    return (
        (host.endswith("google.com") or host.startswith("google.") or ".google." in host)
        and "/maps" in path
    ) or host in {
        "worldview.earthdata.nasa.gov",
        "browser.dataspace.copernicus.eu",
        "dataspace.copernicus.eu",
        "www.mapillary.com",
        "mapillary.com",
        "kartaview.org",
        "www.kartaview.org",
        "openstreetmap.org",
        "www.openstreetmap.org",
    }


LIVE_PLAYER_MARKERS = (
    "<video",
    ".m3u8",
    "application/x-mpegurl",
    "hls.js",
    "jwplayer",
    "video.js",
    "videojs",
    "youtube.com/embed",
    "youtube-nocookie.com/embed",
    "player.vimeo.com",
    "player.twitch.tv",
)


PLACEHOLDER_MARKERS = (
    "loading", "placeholder", "spinner", "preloader", "blank", "dummy",
    "logo", "noimage", "no-image", "offline", "default", "spacer", "pixel",
)


def live_player_page(html: str) -> bool:
    """Steckt in dieser Seite ein Video- oder Streaming-Player?"""
    text = (html or "")[:MAX_HTML_BYTES].lower()
    return any(marker in text for marker in LIVE_PLAYER_MARKERS)


#: Woerter, die eine Adresse oder ein Bild als Kamera- oder Satellitenbild ausweisen (16.0.0).
#: Verglichen wird ganzes Wort gegen Wort ("alive" und "scam" zaehlen nicht als "live" und "cam").
KAMERA_WOERTER = {
    3: frozenset({
        "webcam", "webcams", "livecam", "livecams", "livebild", "livebilder", "wetterkamera",
        "kamera", "kameras", "camera", "cameras", "cam", "cams", "earthcam", "satellite",
        "satellit", "satellitenbild", "worldview", "firms", "eumetsat", "goes", "sentinel",
        "copernicus", "mapillary", "kartaview", "streetview",
    }),
    2: frozenset({"live", "panorama", "livestream", "aktuell", "snapshot", "stream"}),
    1: frozenset({"current", "latest", "now", "jetzt", "view", "ansicht", "blick"}),
}
#: Zusammengesetzte deutsche Woerter ("Hafenkamera") -- nur Endungen, die sicher sind.
KAMERA_ENDUNGEN = ("kamera", "webcam", "livecam")
#: Woerter, die eine Seite eher als Shop, Test oder Artikel ausweisen.
KEIN_BILD_WOERTER = frozenset({
    "kaufen", "shop", "preis", "preise", "test", "vergleich", "buy", "price", "review", "blog",
    "forum", "wiki", "artikel", "article", "news",
})
#: Bilder mit diesen Woertern im Dateinamen sind Zierde, nicht das gesuchte Bild.
ZIERDE_WOERTER = frozenset({
    "icon", "icons", "sprite", "sprites", "avatar", "banner", "favicon", "button", "badge",
    "ad", "ads", "advert", "tracking", "emoji", "flag", "social", "share", "teilen",
})
_WORT = re.compile(r"[a-zäöüß0-9]+")


def _woerter(text: str) -> list[str]:
    return _WORT.findall(unquote(text or "").lower())


def visual_score(text: str) -> int:
    """Wie sehr sieht *text* (Adresse, Titel, Bildhinweis) nach einem Kamera- oder Satellitenbild
    aus? Hoeher ist besser, 0 heisst: kein Hinweis. Fuer die Reihenfolge, nicht als Urteil.
    """
    score = 0
    for wort in _woerter(text):
        for punkte, menge in KAMERA_WOERTER.items():
            if wort in menge:
                score += punkte
                break
        else:
            if len(wort) > 6 and wort.endswith(KAMERA_ENDUNGEN):
                score += 3
            elif wort in KEIN_BILD_WOERTER:
                score -= 2
    return score


_SRCSET = re.compile(r"(?<![^\s,])([^\s,]\S*?)(?:,(?=\s)|\s+([\d.]+[wx])?\s*(?:,|$)|$)")


def _srcset_bild(srcset: str) -> str:
    """Das groesste Bild aus einem ``srcset`` (Breite in ``w`` oder Dichte in ``x``).

    20.2.4: Ein Komma darf auch in der Adresse stehen (".../w_400,h_300/cam.jpg 400w"). Es trennt
    nur am Ende einer Adresse oder nach der Groesse.
    """
    beste, groesse = "", -1.0
    for adresse, angabe in _SRCSET.findall(srcset or ""):
        try:
            wert = float(angabe[:-1]) if angabe else 1.0
        except ValueError:
            wert = 1.0
        if wert > groesse:
            beste, groesse = adresse, wert
    return beste


def _masse(node: Any) -> tuple[int, int]:
    def zahl(name: str) -> int:
        roh = re.sub(r"[^0-9]", "", str(node.attributes.get(name) or ""))
        return int(roh) if roh else 0

    return zahl("width"), zahl("height")


def placeholder_image(url: str) -> bool:
    """Sieht diese Bildadresse nach Ladeanzeige oder Platzhalter aus?

    Gewertet wird nur der Dateiname. Der Rest der Adresse gehoert nicht dazu:
    Webcams haengen gegen den Zwischenspeicher gern Parameter an
    (`cam.jpg?mode=default`), und ein Wort im Query-Teil sagt nichts darueber,
    was auf dem Bild ist.
    """
    ohne_frage = (url or "").split("?", 1)[0].split("#", 1)[0]
    name = ohne_frage.rsplit("/", 1)[-1].lower()
    return any(marker in name for marker in PLACEHOLDER_MARKERS)


@dataclass(slots=True)
class PublicVisual:
    """Geprüfte Bilddaten aus einer öffentlichen Quelle."""

    url: str
    content: bytes
    content_type: str


def public_web_url(url: str) -> bool:
    """Erlaubt nur öffentliche HTTP-Ziele -- dieselbe Regel wie überall (netguard)."""
    return netguard.url_allowed(url)


def _page_limit(headers: httpx.Headers) -> tuple[int, bool]:
    """Wie viel eine Seite haben darf: PDF (und Unbekanntes) ganz oder gar nicht,
    HTML wird nach MAX_HTML_BYTES abgeschnitten -- mehr liest ohnehin niemand."""
    art = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    # 20.2.5: Auch hinter "application/force-download" oder ganz ohne Angabe steckt oft eine PDF.
    # Nach 4 MB abgeschnitten, laesst sie sich nicht mehr oeffnen.
    if not art or (art.startswith("application/")
                   and not any(wort in art for wort in ("html", "xml", "json", "script"))):
        return MAX_PDF_BYTES, False
    return MAX_HTML_BYTES, True


def _visual_limit(headers: httpx.Headers) -> tuple[int, bool]:
    art = headers.get("content-type", "").split(";", 1)[0].lower()
    if art.startswith("image/"):
        return MAX_VISUAL_BYTES, False
    return MAX_HTML_BYTES, True


class Fetcher:
    """Holt Seiten -- hoeflich, mit Cookie-Jar im Speicher und ohne Umgehungen."""

    def __init__(
        self,
        user_agent: str,
        timeout: float = 15.0,
        delay_seconds: float = 1.0,
        rules: SiteRules | None = None,
        respect_robots: bool = True,
        enable_browser: bool = True,
    ) -> None:
        self.rules = rules or load_rules()
        self.user_agent = user_agent
        self.timeout = timeout
        self.respect_robots = respect_robots
        self.enable_browser = enable_browser

        self._client = netguard.guarded_client(
            headers={
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "de-DE,de;q=0.9,en;q=0.6",
                "DNT": "1",
                "Sec-GPC": "1",
            },
            timeout=timeout,
            follow_redirects=False,
        )
        self.robots = RobotsPolicy(self._client, user_agent)
        self.throttle = DomainThrottle(delay_seconds)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Fetcher:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def fetch(self, url: str, *, want_products: bool = False) -> PageResult:
        """Laedt *url* und gibt lesbaren Text (und optional Produktdaten) zurueck."""
        url = (url or "").strip()
        try:
            domain = domain_of(url)
            parsed = urlparse(url)
            parsed.port  # noqa: B018
        except ValueError:
            result = PageResult(url=url, source_domain="")
            result.skipped_reason = "invalid_url"
            return result
        result = PageResult(url=url, source_domain=domain)

        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            result.skipped_reason = "invalid_url"
            return result

        if any(
            domain == blocked or domain.endswith(f".{blocked}")
            for blocked in self.rules.known_blocking_domains
        ):
            result.skipped_reason = "blocked_by_list"
            return result

        problem, aussetzer = netguard.url_check(url)
        if problem:
            result.skipped_reason = "dns_error" if aussetzer else "not_public"
            return result

        if self.respect_robots:
            robots = self.robots.check(url)
            if robots:
                result.skipped_reason = robots
                return result

        self.throttle.wait(domain)

        try:
            response, sperre = self._get_following(url)
            if sperre:
                result.skipped_reason = sperre
                return result
        except netguard.Unresolvable:
            result.skipped_reason = "dns_error"
            return result
        except netguard.BlockedTarget:
            result.skipped_reason = "not_public"
            return result
        except netguard.TooLarge:
            result.skipped_reason = "too_large"
            return result
        except httpx.TimeoutException:
            result.skipped_reason = "timeout"
            return result
        except httpx.HTTPError:
            result.skipped_reason = "network_error"
            return result

        result.status_code = response.status_code
        result.final_url = str(response.url)
        result.source_domain = domain_of(result.final_url) or domain

        if response.status_code in (401, 402, 403, 407, 429):
            result.skipped_reason = f"blocked_http_{response.status_code}"
            return result
        if response.status_code >= 400:
            result.skipped_reason = "http_error"
            return result

        content_type = response.headers.get("content-type", "").lower()
        final_path = urlparse(result.final_url or url).path.lower()
        # 20.2.4: Der Inhalt entscheidet, nicht die Adresse. Wikipedia, GitHub und andere zeigen
        # unter ".../Bericht.pdf" eine normale Seite -- die hiess vorher "PDF nicht lesbar".
        if ("application/pdf" in content_type or b"%PDF-" in response.content[:1024]
                or (final_path.endswith(".pdf") and "html" not in content_type)):
            return self._finish_pdf(result, response.content)
        if content_type and not any(kind in content_type for kind in HTML_CONTENT_TYPES):
            result.skipped_reason = "unsupported_content_type"
            return result

        seite = zeichensatz.lesen(response.content, content_type)[:MAX_HTML_BYTES]
        if "text/plain" in content_type:
            return self._finish_klartext(result, seite)
        return self._finish(result, handlich(seite), want_products=want_products)

    def _blocked_domain(self, domain: str) -> bool:
        return any(domain == blocked or domain.endswith(f".{blocked}")
                   for blocked in self.rules.known_blocking_domains)

    def _get_following(self, url: str) -> tuple[httpx.Response, str]:
        """GET mit Weiterleitungen -- jede einzeln nach allen Regeln geprueft.

        Returns:
            (Antwort, Abbruchgrund). Der Grund ist "" oder ein ``skipped_reason``.
        """
        aktuell = url
        antwort: httpx.Response | None = None
        for _schritt in range(MAX_REDIRECTS + 1):
            if antwort is not None:
                ziel = domain_of(aktuell)
                netguard.check_url(aktuell)
                if self._blocked_domain(ziel):
                    return antwort, "blocked_by_list"
                if self.respect_robots:
                    robots = self.robots.check(aktuell)
                    if robots:
                        return antwort, robots
                self.throttle.wait(ziel)
            antwort = netguard.get(self._client, aktuell, max_bytes=_page_limit,
                                   follow_redirects=False)
            if not antwort.is_redirect:
                return antwort, ""
            ort = antwort.headers.get("location", "")
            if not ort:
                return antwort, "http_error"
            aktuell = urljoin(aktuell, ort)
        raise httpx.TooManyRedirects("Zu viele Weiterleitungen.", request=None)

    def _capture(self, url: str) -> PublicVisual | None:
        """Nimmt die Seite im Browser auf -- mit laufender Wiedergabe.

        Der Browser startet Videos und wartet auf einen echten Frame, bevor er
        abdrueckt (siehe `aquaticy/browser.py`). Fehlt Playwright oder scheitert
        die Aufnahme, gibt es hier `None` und der Aufrufer sucht weiter.
        """
        if not self.enable_browser:
            return None
        try:
            from aquaticy.browser import capture_visual

            captured = capture_visual(
                url, user_agent=self.user_agent, timeout=self.timeout, rules=self.rules
            )
        except Exception:
            return None
        if not captured:
            return None
        data, mime = captured
        return PublicVisual(url, data, mime) if len(data) <= MAX_VISUAL_BYTES else None

    def screenshot(self, url: str, full_page: bool = False) -> tuple[PublicVisual | None, str]:
        """19.0.0: Ein Screenshot einer oeffentlichen Seite -- nach denselben Regeln wie Lesen.

        Nur oeffentliche Ziele, robots.txt und die Sperrliste gelten, die Pause je Domain auch.
        Returns: (Bild, "") oder (None, Grund fuer Menschen).
        """
        ziel = (url or "").strip()
        if not public_web_url(ziel):
            return None, "Die Adresse ist nicht öffentlich erreichbar."
        domain = domain_of(ziel)
        if self._blocked_domain(domain):
            return None, "Diese Seite lässt keine automatischen Abrufe zu."
        if self.respect_robots and not self.robots.allows(ziel):
            return None, "robots.txt erlaubt diesen Abruf nicht."
        if not self.enable_browser:
            return None, ("Für Screenshots braucht Aquaticy den Browser (Playwright). "
                          "Er ist in den Einstellungen aus.")
        import importlib.util

        if importlib.util.find_spec("playwright") is None:
            return None, ("Für Screenshots braucht Aquaticy Playwright mit Chromium: pip install "
                          "\"aquaticy[browser]\" und playwright install chromium.")
        # 19.0.1: Weiterleitungen erst selbst verfolgen -- jede nach Sperrliste und robots.txt
        # (wie beim Lesen). Vorher folgte der Browser ihnen ungeprueft.
        try:
            antwort, grund = self._get_following(ziel)
            if not grund:
                ziel = str(antwort.url)
        except (httpx.HTTPError, netguard.BlockedTarget, netguard.TooLarge, ValueError):
            grund = ""
        if grund and grund != "http_error":
            return None, self._screenshot_grund(grund)
        self.throttle.wait(domain_of(ziel))
        try:
            from aquaticy.browser import screenshot_page

            aufnahme = screenshot_page(ziel, user_agent=self.user_agent, timeout=self.timeout,
                                       rules=self.rules, full_page=full_page)
        except Exception:
            aufnahme = None
        if not aufnahme:
            return None, ("Die Seite ließ sich nicht aufnehmen: Sie lud nicht rechtzeitig oder "
                          "führte zu einer Adresse, die nicht öffentlich ist.")
        data, endadresse = aufnahme
        # ... und auch nach einer Weiterleitung im Browser (JavaScript): erst pruefen, dann zeigen.
        if self._blocked_domain(domain_of(endadresse)):
            return None, self._screenshot_grund("blocked_by_list")
        if self.respect_robots and endadresse != ziel and not self.robots.allows(endadresse):
            return None, self._screenshot_grund("robots_disallowed")
        if len(data) > MAX_VISUAL_BYTES:
            return None, "Der Screenshot ist zu groß."
        return PublicVisual(endadresse, data, "image/jpeg"), ""

    @staticmethod
    def _screenshot_grund(grund: str) -> str:
        if grund == "blocked_by_list":
            return "Die Seite leitet zu einer Seite weiter, die keine automatischen Abrufe zulässt."
        if grund == "robots_unavailable":
            return ("Die robots.txt der Zielseite war gerade nicht zu bekommen. Versuch es gleich "
                    "noch einmal.")
        if "robots" in grund:
            return "robots.txt der Zielseite erlaubt diesen Abruf nicht."
        return "Die Seite ließ sich nicht aufnehmen."

    #: So viele Bilder einer Seite werden nacheinander versucht (16.0.0).
    VISUAL_VERSUCHE = 3

    def load_public_visual(self, url: str, _tiefe: int = 0) -> tuple[PublicVisual | None, str]:
        """Lädt ein Bild oder löst es aus einer öffentlichen Seite auf.

        Steckt in der Seite mehr als ein Bild, kommen die wahrscheinlichsten zuerst (Kamera-
        Wörter im Hinweis, dann die Vorschau der Seite, dann der Rest). Scheitert eins, geht es
        mit dem nächsten weiter -- bisher gab die Seite dann gleich auf.
        """
        current = (url or "").strip()
        for _ in range(6):
            if not public_web_url(current):
                return None, "Die Adresse ist nicht öffentlich erreichbar."
            domain = domain_of(current)
            if self._blocked_domain(domain):
                # 19.0.1: auch hier die Sperrliste -- fuer jeden Schritt, wie beim Lesen.
                return None, "Diese Seite lässt keine automatischen Abrufe zu."
            if self.respect_robots and not self.robots.allows(current):
                return None, "robots.txt erlaubt diesen Abruf nicht."
            self.throttle.wait(domain)
            try:
                response = netguard.get(
                    self._client,
                    current,
                    follow_redirects=False,
                    headers={"Cache-Control": "no-cache", "Pragma": "no-cache"},
                    max_bytes=_visual_limit,
                )
            except netguard.BlockedTarget:
                return None, "Die Adresse ist nicht öffentlich erreichbar."
            except netguard.TooLarge:
                return None, "Das Bild ist für eine sichere Prüfung zu groß."
            except httpx.HTTPError:
                return None, "Die Bildquelle ist nicht erreichbar."
            if response.is_redirect:
                target = response.headers.get("location", "")
                if not target:
                    return None, "Die Bildquelle enthält eine ungültige Weiterleitung."
                current = urljoin(current, target)
                continue
            if response.status_code >= 400:
                return None, f"Die Bildquelle antwortet mit HTTP {response.status_code}."
            final = str(response.url)
            if not public_web_url(final):
                return None, "Die Weiterleitung führt nicht zu einer öffentlichen Adresse."
            content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
            if content_type in IMAGE_CONTENT_TYPES:
                if len(response.content) > MAX_VISUAL_BYTES:
                    return None, "Das Bild ist für eine sichere Prüfung zu groß."
                return PublicVisual(final, response.content, content_type), ""
            if not any(kind in content_type for kind in HTML_CONTENT_TYPES):
                return None, "Die Quelle liefert kein unterstütztes Bild."

            if domain_of(final) == "view.eumetsat.int":
                current = EUMETSAT_LATEST_IMAGE
                continue

            seite = zeichensatz.lesen(response.content, response.headers.get("content-type", ""))
            if dynamic_visual_page(final) or live_player_page(seite):
                captured = self._capture(final)
                if captured is not None:
                    return captured, ""
            tree = HTMLParser(handlich(seite[:MAX_HTML_BYTES]))
            kandidaten = self._bild_kandidaten(tree, final)
            if kandidaten and _tiefe < 2:
                erster_fehler = ""
                for absolute in kandidaten[: self.VISUAL_VERSUCHE]:
                    visual, fehler = self.load_public_visual(absolute, _tiefe + 1)
                    if visual is not None:
                        return visual, ""
                    erster_fehler = erster_fehler or fehler
                captured = self._capture(final)
                if captured is not None:
                    return captured, ""
                return None, erster_fehler or "Auf der Seite wurde kein öffentliches Bild gefunden."
            if kandidaten:
                current = kandidaten[0]
                continue
            captured = self._capture(final)
            if captured is not None:
                return captured, ""
            return None, "Auf der Seite wurde kein öffentliches Bild gefunden."
        return None, "Die Bildquelle leitet zu oft weiter."

    def find_public_visual(self, url: str) -> tuple[str, str]:
        """Kompatible Kurzform: gibt nur die aufgelöste Bildadresse zurück."""
        visual, error = self.load_public_visual(url)
        return (visual.url if visual else ""), error

    @staticmethod
    def _bild_kandidaten(tree: HTMLParser, seite: str) -> list[str]:
        """Die Bilder einer Seite -- das wahrscheinlichste Kamerabild zuerst, ohne Zierde."""
        gefunden: list[tuple[float, int, str]] = []

        def aufnehmen(punkte: float, quelle: str) -> None:
            quelle = (quelle or "").strip()
            if not quelle or quelle.startswith("data:"):
                return
            absolute = urljoin(seite, quelle)
            # 20.2.5: hier noch ohne Namensaufloesung. Vorher wurden bis zu 90 Namen einer
            # fremden Seite nacheinander aufgeloest (je bis 2 s), gebraucht werden drei Bilder.
            if placeholder_image(absolute) or not netguard.url_plausible(absolute):
                return
            if seite.startswith("https://") and absolute.startswith("http://"):
                absolute = "https://" + absolute[len("http://"):]
            if all(absolute != eintrag[2] for eintrag in gefunden):
                gefunden.append((punkte, len(gefunden), absolute))

        for selector in ('meta[property="og:image"]', 'meta[property="og:image:secure_url"]',
                         'meta[name="twitter:image"]'):
            node = tree.css_first(selector)
            if node is not None:
                aufnehmen(1.0, node.attributes.get("content") or "")
        for node in tree.css("video[poster]")[:10]:
            aufnehmen(1.0, node.attributes.get("poster") or "")
        for node in tree.css("img")[:80]:
            quelle = ""
            for name in ("src", "data-src", "data-lazy-src", "data-original", "data-lazy"):
                quelle = node.attributes.get(name) or ""
                if quelle and not quelle.startswith("data:"):
                    break
            else:
                quelle = ""
            quelle = quelle or _srcset_bild(node.attributes.get("srcset")
                                            or node.attributes.get("data-srcset") or "")
            if not quelle:
                continue
            dateiname = urlparse(quelle).path.rsplit("/", 1)[-1]
            if ZIERDE_WOERTER & set(_woerter(dateiname)):
                continue
            breite, hoehe = _masse(node)
            if breite and hoehe and max(breite, hoehe) < 100:
                continue
            hinweis = " ".join(str(node.attributes.get(key) or "")
                               for key in ("alt", "title", "id", "class", "src"))
            punkte = float(min(3, max(0, visual_score(hinweis)))) * 1.5
            if max(breite, hoehe) >= 300:
                punkte += 0.5
            aufnehmen(punkte, quelle)
        gefunden.sort(key=lambda eintrag: (-eintrag[0], eintrag[1]))
        return [eintrag[2] for eintrag in gefunden]

    def _finish_pdf(self, result: PageResult, data: bytes) -> PageResult:
        """Text aus einem PDF ziehen -- Datenblaetter, Speisekarten, Preislisten."""
        if len(data) > MAX_PDF_BYTES:
            result.skipped_reason = "pdf_error"
            return result
        text, title = extract_pdf_text(data)
        if len(text.strip()) < MIN_CONTENT_CHARS:
            result.skipped_reason = "pdf_error" if not text.strip() else "empty"
            return result
        result.ok = True
        result.via = "pdf"
        result.title = title or Path(urlparse(result.final_url or result.url).path).name
        result.truncated = len(text) > MAX_TEXT_CHARS
        result.text = text[:MAX_TEXT_CHARS]
        return result

    def _finish_klartext(self, result: PageResult, text: str) -> PageResult:
        """Reiner Text (20.2.4). Als HTML gelesen fehlte alles in spitzen Klammern: aus
        ``#include <stdio.h>`` wurde ``#include``, aus ``<name@firma.de>`` nichts."""
        text = text.replace("\r\n", "\n").strip()
        if len(text) < MIN_CONTENT_CHARS:
            result.skipped_reason = "empty"
            return result
        result.ok = True
        result.title = unquote(urlparse(result.final_url or result.url).path).rsplit("/", 1)[-1]
        result.truncated = len(text) > MAX_TEXT_CHARS
        result.text = text[:MAX_TEXT_CHARS]
        return result

    def _finish(self, result: PageResult, html: str, *, want_products: bool) -> PageResult:
        """Stufe 1 + 2 auf bereits geladenes HTML anwenden."""
        text = extract_text(html, result.final_url or result.url, self.rules)
        reason = classify_failure(html, text, result.status_code, self.rules)

        if reason and self.enable_browser and reason in {"consent_required", "empty"}:
            rendered = self._try_browser(result.final_url or result.url)
            if rendered:
                html = rendered
                text = extract_text(html, result.final_url or result.url, self.rules)
                reason = classify_failure(html, text, None, self.rules)
                result.via = "browser"

        if reason:
            result.skipped_reason = reason
            return result

        result.ok = True
        result.title = page_title(html)
        result.truncated = len(text) > MAX_TEXT_CHARS
        result.text = text[:MAX_TEXT_CHARS]

        if want_products:
            try:
                product = extract_product(html, result.final_url or result.url)
            except Exception:
                product = None
            if product is not None:
                result.products = [product]
                result.product_hint = True
            elif has_spec_heading(HTMLParser(html)):
                result.product_hint = True
        return result

    def _try_browser(self, url: str) -> str | None:
        """Stufe 3 -- nur wenn Playwright installiert ist."""
        try:
            from aquaticy.browser import render_page
        except ImportError:
            return None
        try:
            seite = render_page(url, user_agent=self.user_agent, timeout=self.timeout)
            return handlich(seite[:MAX_HTML_BYTES]) if seite else seite
        except Exception:
            return None

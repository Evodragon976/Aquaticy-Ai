"""Weboberflaeche fuer aquaticy -- derselbe Agent, nur im Browser.

Bewusst ohne Webframework: die Standardbibliothek reicht fuer den lokalen
Mehrnutzer-Server, und jede zusaetzliche Abhaengigkeit macht die Installation
komplizierter. Der Server laeuft auf dem eigenen Rechner oder Heimserver.

Die Zwischenschritte gehen als Server-Sent Events an den Browser -- dieselben
Ereignisse, die im Terminal die "[Suche]"- und "[Lese]"-Zeilen erzeugen.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import gzip
import hashlib
import hmac
import io
import json
import logging
import math
import os
import queue
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
import unicodedata
import webbrowser
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from aquaticy import (
    INTERNAL,
    VERSION_LABEL,
    __version__,
    botguard,
    cluster,
    webview,
    zeit,
)
from aquaticy import zeit as deutsche_zeit
from aquaticy.anhang import (
    MAX_FILE_CHARS,
    image_mime,
    kopf_gekuerzt,
    looks_like_image,
    safe_name,
    zeigen,
)
from aquaticy.anhang import block as datei_block
from aquaticy.auth import Account, AuthStore, KdfBusy, RateLimiter, pro_code_for
from aquaticy.cache import CHAT_KINDS, Cache, HistoryEntry, chat_kind_of
from aquaticy.config import (
    DEFAULT_ENV_PATH,
    DRIVE_KEY_NAME,
    DRIVE_LOKAL,
    OHNE_MODELL_IDS,
    SEARCH_BACKEND_KEYS,
    SPLIT_MODEL_ID,
    STANDARD_MODEL_ID,
    Settings,
    api_key_name_for,
    base_fits,
    find_env_file,
    get_settings,
    guard_on,
    load_env,
    read_env_file,
    reset_settings_cache,
    resolve_model,
    selected_vision_model,
    suggest_model,
    write_env_file,
)
from aquaticy.dateien import anhang_kopf
from aquaticy.guardrails import rules_overview
from aquaticy.legal import LEARNING_VERSION, LEGAL_ROUTES, LEGAL_VERSION, legal_page
from aquaticy.sandbox import VM_SIZES

UI_FILE = Path(__file__).with_name("webui.html")


STATIC_DIR = Path(__file__).with_name("static")
STATIC_FILES: dict[str, str] = {
    "/favicon.ico": "favicon-32.png",
    "/favicon-32.png": "favicon-32.png",
    "/favicon-64.png": "favicon-64.png",
    "/apple-touch-icon.png": "apple-touch-icon.png",
    "/logo.png": "logo.png",
}


DEFAULT_PORT = 8765


HEARTBEAT_SECONDS = 10.0


MAX_RUN_EVENTS = 20_000


PAST_THE_LIMIT = frozenset({"done", "redo"})


RESUME_WINDOW = 7 * 24 * 3600


PIN_WINDOW = 15 * 60


class Run:
    """Ein laufender Turn -- auf dem Server, nicht im Browser.

    Bisher lebte eine Anfrage in ihrer Verbindung: wer die Seite verliess,
    das Handy sperrte oder in den Zug fuhr, riss die Leitung ab. Der Agent
    arbeitete zwar weiter (der Faden laeuft), aber die Ereignisse gingen ins
    Leere, und zurueck kam man vor einen leeren Chat -- die Frage musste neu
    gestellt werden, samt aller Wartezeit noch einmal.

    Jetzt schreibt der Turn in diesen Puffer, und die Verbindung liest nur
    daraus. Reisst sie ab, laeuft der Lauf weiter; kommt jemand zurueck,
    haengt er sich ab Ereignis 0 wieder an und sieht den ganzen Verlauf
    nachwachsen, als waere er nie weg gewesen.
    """

    def __init__(self, run_id: str, question: str) -> None:
        self.id = run_id
        self.question = question

        self.chat = ""
        self.mode = ""
        self.started = time.time()
        self.finished = 0.0
        self.events: list[dict[str, Any]] = []
        self.done = False

        self.delivered = False
        self._cond = threading.Condition()

        self._clipped = False

    def add(self, event: dict[str, Any]) -> None:
        # 17.2.1: Halbe Unicode-Zeichen (etwa aus einem zerteilten Emoji) brachen _sse mit
        # UnicodeEncodeError ab -- danach kam auf der Seite nichts mehr an.
        from aquaticy.jsonutil import ohne_surrogate

        event = ohne_surrogate(event)
        with self._cond:
            if len(self.events) < MAX_RUN_EVENTS or event.get("type") in PAST_THE_LIMIT:
                self.events.append(event)
            elif not self._clipped:
                self._clipped = True
                self.events.append(
                    {
                        "type": "note",
                        "text": "Die Anzeige ist hier gekürzt — die vollständige Antwort "
                        "steht in den letzten Chats.",
                    }
                )
            self._cond.notify_all()

    def finish(self) -> None:
        with self._cond:
            self.done = True
            self.finished = time.time()
            self._cond.notify_all()

    def read(self, since: int, timeout: float) -> tuple[list[dict[str, Any]], int, bool]:
        """Wartet auf neue Ereignisse ab *since*.

        Returns:
            Die neuen Ereignisse, den neuen Stand und ob der Lauf fertig ist.
        """
        with self._cond:
            if since >= len(self.events) and not self.done:
                self._cond.wait(timeout)
            return self.events[since:], len(self.events), self.done

    @property
    def resumable(self) -> bool:
        """Lohnt es sich, diesen Lauf beim Laden wieder aufzunehmen?"""
        if not self.done:
            return True
        return not self.delivered and (time.time() - self.finished) < RESUME_WINDOW

    @property
    def pinned(self) -> bool:
        """Darf der Chat dieses Laufs nicht aus dem Speicher? Laeuft er oder ist er
        eben erst ungesehen fertig geworden (11.4.1 Luna)."""
        if not self.done:
            return True
        return not self.delivered and (time.time() - self.finished) < PIN_WINDOW

    def state(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "chat": self.chat,
            "events": len(self.events),
            "running": not self.done,
            "resume": self.resumable,
            "seconds": round(time.time() - self.started, 1),
        }


class RunCapacityError(RuntimeError):
    """Der Chat hat bereits die hoechste Zahl laufender Anfragen."""


class RunBook:
    """Die Laeufe eines Chats -- jeder ueber seine Kennung wiederzufinden (9.5.15).

    Eine zweite Anfrage darf warten, bis die erste fertig ist (die Sitzung
    reicht sie nacheinander durch und sagt das auch). Bis 9.5.14 kannte das
    Buch aber nur "den aktuellen" Lauf: der zweite ueberschrieb den ersten,
    und wer die Seite neu lud, haengte sich womoeglich an den falschen. Jetzt
    hat jeder Lauf seine Kennung, ``get`` findet genau ihn, und die
    Oberflaeche nimmt genau den Lauf wieder auf, den ``/api/runstate`` nannte.
    """

    KEEP = 8

    HARD = 32

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.current: Run | None = None
        self._runs: dict[str, Run] = {}

    def start(self, question: str) -> Run:
        """Ein neuer Lauf -- atomar angelegt und unter seiner Kennung abgelegt."""
        with self._lock:
            if sum(not r.done for r in self._runs.values()) >= self.HARD:
                raise RunCapacityError("Zu viele Anfragen laufen in diesem Chat. Warte auf eine "
                                       "Antwort.")
            lauf = Run(secrets.token_hex(8), question)
            self._runs[lauf.id] = lauf

            while len(self._runs) > self.KEEP:
                alt = next((k for k, r in self._runs.items() if r.done), None)
                if alt is None:
                    break
                self._runs.pop(alt)
            self.current = lauf
            return lauf

    def get(self, run_id: str) -> Run | None:
        with self._lock:
            return self._runs.get(str(run_id or ""))

    def latest(self) -> Run | None:
        """Der zuletzt gestartete Lauf -- den nennt ``/api/runstate`` samt Kennung."""
        with self._lock:
            return self.current


RUNS = RunBook()


def agent_model_choices(models: list[dict[str, Any]], settings: Any) -> list[dict[str, str]]:
    """17.2.1: Welche Modelle die Agenten nehmen duerfen -- nur, was dieses Konto erreicht.

    Grundlage ist ``available_models`` (nur Anbieter mit Schluessel und installierte lokale
    Modelle). Verknuepfte Konten, Aquaticy Standard (kann keine Werkzeuge) und Cloud-Fassungen
    von Ollama stehen nicht zur Wahl. Was ``model_access`` dem Konto nicht erlaubt, fehlt auch.
    """
    from aquaticy.config import OHNE_MODELL_IDS

    erlaubt = getattr(settings, "model_access", None)
    wahl: list[dict[str, str]] = []
    for model in models:
        kennung = str(model.get("id") or "")
        if not kennung or "/" not in kennung or re.search(r"[:-]cloud$", kennung, re.I):
            continue
        # available_models haengt das Hauptmodell an -- ist das Aquaticy Standard (etwa fuer
        # Gaeste auf Vercel), stand es sonst zur Wahl. Es kann keine Werkzeuge.
        if kennung in OHNE_MODELL_IDS or kennung.startswith("hosted_vllm/aquaticy-"):
            continue
        if erlaubt is not None:
            try:
                erlaubt(kennung)
            except ValueError:
                continue
        if any(m["id"] == kennung for m in wahl):
            continue
        wahl.append({"id": kennung, "label": str(model.get("label") or kennung),
                     "kind": str(model.get("kind") or "")})
    return wahl


STRONG_TTL = 30.0


_strong_cache: dict[str, dict[str, Any]] = {}


def strong_models(limit: int = 3, purpose: str = "work") -> list[dict[str, str]]:
    """Die staerksten erreichbaren Modelle -- gemerkt fuer ein paar Sekunden."""
    from aquaticy.system import strongest_models

    purpose = "code" if purpose == "code" else "work"
    settings = SESSION.settings()
    cache_key = f"{settings.data_dir}|{purpose}"
    eintrag = _strong_cache.setdefault(cache_key, {"when": 0.0, "models": []})
    if time.time() - float(eintrag["when"]) > STRONG_TTL:
        try:
            eintrag["models"] = strongest_models(
                settings, limit=max(3, limit), purpose=purpose
            )
        except Exception:
            eintrag["models"] = []
        eintrag["when"] = time.time()
    models = list(eintrag["models"])
    if settings.model_access is not None:
        permitted = []
        for model in models:
            try:
                settings.model_access(model["id"])
            except ValueError:
                continue
            permitted.append(model)
        models = permitted
    return models[:limit]


def forget_strong_models(data_dir: Path | None = None) -> None:
    """Nach einer Aenderung an Modell oder Schluesseln neu nachsehen.

    Mit *data_dir* nur fuer dieses Konto: die Schluessel eines Kontos aendern
    nichts an der Rangfolge der anderen, die sollen nicht alle neu rechnen.
    """
    if data_dir is None:
        _strong_cache.clear()
        return
    praefix = f"{data_dir}|"
    for key in list(_strong_cache):
        if key.startswith(praefix):
            _strong_cache.pop(key, None)


SETTING_KEYS: tuple[str, ...] = (
    "AQUATICY_MODEL",
    "AQUATICY_VISION_MODEL",
    "AQUATICY_SUBAGENT_MODEL",
    "AQUATICY_CODE_MODEL",
    "AQUATICY_API_BASE",
    "AQUATICY_SEARCH_BACKEND",
    "AQUATICY_SEARCH_ENGINES",
    "AQUATICY_SEARCH_VARIANTS",
    "AQUATICY_SEARXNG_URL",
    "AQUATICY_LOCATION",
    "AQUATICY_LANG",
    "AQUATICY_COUNTRY",
    "AQUATICY_CONTEXT_TOKENS",
    "AQUATICY_ENABLE_PLAYWRIGHT",
    "AQUATICY_HA_URL",
    "AQUATICY_HA_CONTROL",
    "AQUATICY_HA_DIRECT",
    "AQUATICY_GOOGLE",
    "AQUATICY_GOOGLE_WRITE",
    "AQUATICY_GOOGLE_DIRECT",
    "AQUATICY_STORAGE_URL",
    "AQUATICY_STORAGE_ACCESS",
    "AQUATICY_LAN_ENABLED",
    "AQUATICY_LAN_SUBNET",
    "AQUATICY_MEMORY",
    "AQUATICY_VM_SIZE",
    "AQUATICY_VM_USER_MODE",
    "AQUATICY_VM_INTERNET",
    "AQUATICY_VM_LAN",
    "AQUATICY_LEGAL_GUARD",
    "AQUATICY_AUTO_MODEL",
    "AQUATICY_COUNCIL",
    "AQUATICY_ADVISOR",
    "AQUATICY_ADVISOR_MODEL",
    "AQUATICY_QUANTIZATION",
)


NUMBERS: dict[str, tuple[int, int]] = {

    "AQUATICY_SEARCH_VARIANTS": (1, 3),
    "AQUATICY_CONTEXT_TOKENS": (256, 2_000_000),
}


CHOICES: dict[str, tuple[str, ...]] = {
    "AQUATICY_STORAGE_ACCESS": ("off", "read", "write"),
    "AQUATICY_VM_SIZE": ("normal", "plus"),
    "AQUATICY_QUANTIZATION": ("", "q8_0", "q4_K_M", "q4_K_S"),
}


MAX_VALUE_CHARS = 2_000


HA_TOKEN_FIELD = "__HA_TOKEN__"


GOOGLE_ID_FIELD = "__GOOGLE_ID__"
GOOGLE_SECRET_FIELD = "__GOOGLE_SECRET__"


MAX_UPLOAD_BYTES = 25_000_000


MAX_UPLOADS = 5


MAX_MESSAGE_CHARS = 100_000


MAX_BODY_BYTES = MAX_UPLOAD_BYTES * MAX_UPLOADS * 4 // 3 + 1_000_000
REQUEST_READ_TIMEOUT = 30.0


BLOCKED_UPLOAD_SUFFIXES = frozenset({
    ".php", ".php2", ".php3", ".php4", ".php5", ".php6", ".php7", ".php8", ".phtml",
    ".pht", ".phps", ".phar",
    ".jsp", ".jspx", ".jspf", ".jsw", ".jsv", ".jspa",
})
BLOCKED_UPLOAD_MESSAGE = (
    "PHP- und JSP-Dateien lassen sich nicht hochladen. Wenn du Hilfe mit dem Code "
    "brauchst, füg ihn einfach als Text in die Nachricht ein."
)


def blocked_upload(name: str) -> bool:
    """Ist *name* ein PHP- oder JSP-Skript -- auch hinter einer zweiten Endung?

    Vollbreite Zeichen ("ｐｈｐ") werden per NFKC zu normalen; Steuerzeichen,
    Leerraum und die Tricks mancher Server (";" bei IIS, ":" fuer NTFS-Streams,
    "%00") trennen wie ein Punkt. So faengt die Pruefung auch
    "shell.php\\x00.jpg", "shell.php .png", "x.jsp;.png" und "shell.php."
    (Fund 9.5.18) -- ein harmloses "jsp-vs-php.pdf" aber nicht.
    20.2.5: "shell.php/." auch: Path() laesst "/." am Ende weg, abgelegt wurde "shell.php".
    """
    basis = unicodedata.normalize("NFKC", str(name or "")).replace("\\", "/")
    basis = next((t for t in reversed(basis.split("/")) if t.strip(" .")), "").casefold()
    teile = _UPLOAD_TRENNER.split(basis)[1:]
    return any(f".{teil}" in BLOCKED_UPLOAD_SUFFIXES for teil in teile if teil)


_UPLOAD_TRENNER = re.compile(r"[.\s;:%$\x00-\x1f\x7f]+")


KEEP_UPLOADS = 50


def cookie_wert(kopf: str, name: str) -> str:
    """Der Wert eines Cookies aus der Kopfzeile ``Cookie`` -- leer, wenn er fehlt.

    20.2.4: SimpleCookie hoert beim ersten Cookie auf, den es nicht versteht (JSON, ein Name ohne
    Wert, Umlaute). Auf ``localhost`` teilen sich alle Programme die Cookies, egal an welchem Port:
    Ein fremder davor, und man blieb trotz richtigem Passwort abgemeldet.
    """
    gefunden = ""
    for teil in kopf.split(";"):
        schluessel, gleich, wert = teil.partition("=")
        if gleich and schluessel.strip() == name:
            wert = wert.strip()
            gefunden = wert[1:-1] if len(wert) > 1 and wert[0] == wert[-1] == '"' else wert
    return gefunden


TOKEN: str = ""


TOKEN_COOKIE = "aquaticy_token"


DENIED_PAGE = """<!doctype html><html lang="de"><meta charset="utf-8">
<title>Aquaticy AI</title>
<link rel="icon" type="image/png" href="/favicon-32.png">
<body style="background:#0e171e;color:#e6eff9;font:15px/1.6 system-ui;
             display:grid;place-items:center;height:100vh;margin:0">
<div style="text-align:center;max-width:34em;padding:20px">
<h1 style="color:#a4c6e8;font-size:20px">Aquaticy AI</h1>
<p>Diese Oberfläche ist mit einem Zugangswort geschützt.</p>
<p style="color:#a3b4c9;font-size:13px">Nimm die vollständige Adresse, die beim
Start im Terminal steht &mdash; die mit <code>?token=</code> am Ende.</p>
</div></body></html>"""


GENERIC_ERROR = "Bei Aquaticy ist etwas schiefgelaufen. Versuch es gleich noch einmal."


class Hinweis(str):
    """Ein Satz fuer Menschen, der auch bei einem Status ab 500 ankommt (20.2.5).

    Vorher ersetzte _json ab 500 jede Meldung durch die allgemeine. "Die QR-Erkennung fehlt.
    Aktualisiere Aquaticy" sah deshalb nie jemand, obwohl nur das weiterhilft.
    """

    __slots__ = ()


_TECHNISCH = re.compile(
    r"\b[A-Z][A-Za-z]*(?:Error|Exception|Warning)\b|Traceback|\bErrno\b|"
    r"\b(?:HTTP|Fehler|Status|status code|code|Antwort)\s*\(?\d{3}\b|\(\d{3}\)|"
    r"\blitellm\b|\bhttpx\b|\bsqlite3?\b|File \"|line \d+|0x[0-9a-f]{6,}")


def public_error(text: str) -> str:
    """Ein Fehlertext fuer Menschen: Hinweise bleiben, Technisches wird allgemein.

    Ein Satz wie "Das Passwort braucht mindestens 12 Zeichen" sagt, was zu tun
    ist, und bleibt. "TimeoutError: ..." oder "Fehler 502" sagt Nutzern nichts
    und verraet womoeglich Interna -- daraus wird die allgemeine Meldung.
    """
    wert = " ".join(str(text or "").split())
    if not wert or _TECHNISCH.search(wert):
        return GENERIC_ERROR
    return wert


_BIBLIOTHEK = re.compile(
    r"invalid literal|could not convert|codec can't|values to unpack|math domain|"
    r"substring not found|not in list|does not match format|unconverted data|"
    r"embedded null|^Expecting |^Invalid |is not a valid|unsupported|must be|"
    r"out of range|cannot be|object has no|argument", re.IGNORECASE)


def user_hint(exc: BaseException) -> str:
    """Der Satz aus einem absichtlichen Hinweis -- sonst die allgemeine Meldung.

    Absichtliche Hinweise sind ValueError oder FileNotFoundError -- oder eigene
    Unterklassen aus Aquaticy (CalcError, AddOnError ...) -- mit einem Satz
    fuer Menschen ("x.env ist kein Bild."). Was Bibliotheken werfen, ist eine
    fremde Unterklasse (UnicodeDecodeError, JSONDecodeError) oder ein englischer
    Fachtext ("invalid literal for int() ...") -- das wird allgemein (9.6.8 Ultra).
    """
    art = type(exc)
    eigen = art.__module__.split(".")[0] == "aquaticy"
    if not eigen and art not in (ValueError, FileNotFoundError):
        return GENERIC_ERROR
    text = str(exc).strip()
    if not text or _BIBLIOTHEK.search(text):
        return GENERIC_ERROR
    return public_error(text)


def error_page(status: int, nachladen: int = 0, englisch: bool = False) -> bytes:
    """Eine Fehlerseite fuer den Browser -- allgemein, im Stil der Oberflaeche.

    Args:
        nachladen: Sekunden, nach denen die Seite von selbst neu laedt (18.1.1, bei 429).
    """
    titel, satz = {
        404: ("This page doesn't exist.", "Maybe there is a typo in the address."),
        405: ("That doesn't work here.", "This address isn't meant to be opened directly."),
        429: ("Too many requests right now.",
              f"The page reloads by itself in {max(1, int(nachladen))} seconds."),
    }.get(status, ("Something went wrong.",
                   "Try again in a moment. If it stays like this, reload the page later.")
          ) if englisch else {
        404: ("Diese Seite gibt es nicht.",
              "Vielleicht hat sich ein Tippfehler in die Adresse geschlichen."),
        405: ("Das geht hier nicht.", "Diese Adresse ist nicht zum direkten Aufrufen gedacht."),
        429: ("Gerade kommen zu viele Anfragen.",
              f"Die Seite lädt in {max(1, int(nachladen))} Sekunden von selbst neu."),
    }.get(status, ("Da ist etwas schiefgelaufen.",
                   "Versuch es gleich noch einmal. Wenn es so bleibt, lade die Seite "
                   "später neu."))
    neu = (f'<meta http-equiv="refresh" content="{max(1, int(nachladen))}">\n'
           if status == 429 and nachladen > 0 else "")
    return f"""<!doctype html><html lang="{'en' if englisch else 'de'}"><meta charset="utf-8">
{neu}<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{'Error' if englisch else 'Fehler'} – Aquaticy AI</title>
<link rel="icon" type="image/png" href="/favicon-32.png">
<style>
:root{{--bg:#f6f5f0;--fg:#26251f;--muted:#5f5d54;--accent:#374760;--card:#fffefa;--line:#e3e1d8}}
@media (prefers-color-scheme:dark){{:root{{--bg:#191a17;--fg:#f2f1ea;--muted:#b6b3a8;
  --accent:#a4c6e8;--card:#22231f;--line:#34352f}}}}
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);
  color:var(--fg);font:16px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;padding:16px;
  box-sizing:border-box}}
main{{max-width:30rem;width:100%;text-align:center;background:var(--card);
  border:1px solid var(--line);border-radius:18px;padding:32px 24px}}
img{{width:56px;height:56px}}
h1{{font-size:21px;margin:14px 0 6px}}
p{{color:var(--muted);margin:0 0 22px}}
a{{display:inline-block;background:var(--accent);color:#fff;text-decoration:none;
  border-radius:999px;padding:9px 20px;font-weight:600}}
</style>
<main><img src="/logo.png" alt=""><h1>{titel}</h1><p>{satz}</p>
<a href="/">{'To the start page' if englisch else 'Zur Startseite'}</a></main></html>""".encode()


AUTH_COOKIE = "aquaticy_session"
CONSENT_COOKIE = "aquaticy_consent"
AUTH: AuthStore | None = None

AIGUARD: Any = None

CLUSTER: Any = None

SERVER: Any = None

SHARDING: Any = None

WEBSITE: Any = None

PUBLIC_SERVER: Any = None
# 15.5.5: HTTPS im Heimnetz und ueber Tailscale (aquaticy/homename.py)
HOME_TLS: Any = None
HOME_SERVER: Any = None
HOME_ANNOUNCER: Any = None
HOME_CA_ROUTES = frozenset({"/zertifikat", "/aquaticy-ca.crt"})


LAN_ONLY = False


#: 16.0.0: der Datenordner des Servers -- fuer die Reste von Auto-Upgrading (altmodelle.py).
ALTMODELLE_DIR: Path | None = None
_CLUSTER_RESTART = threading.Event()


CLUSTER_LOCAL = frozenset({"/api/auth/status", "/api/auth/login", "/api/auth/register",
                           "/api/auth/logout", "/api/auth/challenge", "/api/consent",
                           "/api/cluster", "/api/datei-pruefen"})


POST_WHEN_BANNED = frozenset({
    "/api/auth/logout", "/api/auth/login", "/api/auth/register", "/api/consent",
    "/api/prefs", "/api/stop", "/api/clear", "/api/open", "/api/chat-edit",

    "/api/account/delete", "/api/account/wipe", "/api/account/password",
    "/api/account/logout-all", "/api/account/events-seen",
    "/api/learning",
})

ACCOUNT_ROUTES = frozenset({
    "/api/account/delete", "/api/account/wipe", "/api/account/password",
    "/api/account/logout-all", "/api/account/events-seen",
})

DELETE_WORD = "LÖSCHEN"
WRONG_LOGIN_SINGLE = "Nutzername oder Passwort stimmt nicht."
AUTH_LIMIT = RateLimiter(attempts=8, window_seconds=60)


# 18.2.2: keep_full -- eine Sperre nach 10 falschen Passwoertern laesst sich nicht durch
# Fluten mit erfundenen Konten verdraengen (vorher griff sie bei voller Liste gar nicht).
LOGIN_FAILS = RateLimiter(attempts=10, window_seconds=15 * 60, keep_full=True)


BOT_FAILS = botguard.Failures()
BOT_BANS = botguard.Bans()

AUTH_BODY_BYTES = 16_384
REQUEST_LIMIT = RateLimiter(attempts=240, window_seconds=60)


ADDRESS_LIMIT = RateLimiter(attempts=1200, window_seconds=60)


KEY_TEST_LIMIT = RateLimiter(attempts=10, window_seconds=60)

CLUSTER_HELLO_LIMIT = RateLimiter(attempts=30, window_seconds=60)

_STRING_SETTINGS = {
    "AQUATICY_MODEL": "model",
    "AQUATICY_VISION_MODEL": "vision_model",
    "AQUATICY_SUBAGENT_MODEL": "subagent_model",
    "AQUATICY_CODE_MODEL": "code_model",
    "AQUATICY_API_BASE": "api_base",
    "AQUATICY_SEARCH_BACKEND": "search_backend",
    "AQUATICY_SEARCH_ENGINES": "search_engines",
    "AQUATICY_SEARXNG_URL": "searxng_url",
    "AQUATICY_LOCATION": "location",
    "AQUATICY_LANG": "lang",
    "AQUATICY_COUNTRY": "country",
    "AQUATICY_HA_URL": "ha_url",
    "HA_TOKEN": "ha_token",
    "AQUATICY_GITHUB_TOKEN": "github_token",
    "AQUATICY_LAN_SUBNET": "lan_subnet",
    "AQUATICY_STORAGE_URL": "storage_url",
    "AQUATICY_STORAGE_ACCESS": "storage_access",
    "GOOGLE_CLIENT_ID": "google_client_id",
    "GOOGLE_CLIENT_SECRET": "google_client_secret",
    "AQUATICY_ADVISOR_MODEL": "advisor_model",
    "AQUATICY_QUANTIZATION": "quantization",
}
_BOOL_SETTINGS = {
    "AQUATICY_ENABLE_PLAYWRIGHT": "enable_playwright",
    "AQUATICY_HA_CONTROL": "ha_control",
    "AQUATICY_HA_DIRECT": "ha_direct",
    "AQUATICY_GOOGLE": "google_enabled",
    "AQUATICY_GOOGLE_WRITE": "google_write",
    "AQUATICY_GOOGLE_DIRECT": "google_direct",
    "AQUATICY_LAN_ENABLED": "lan_enabled",
    "AQUATICY_MEMORY": "memory_enabled",
    "AQUATICY_VM_USER_MODE": "vm_user_mode",
    "AQUATICY_VM_INTERNET": "vm_internet",
    "AQUATICY_VM_LAN": "vm_lan",
    "AQUATICY_AUTO_MODEL": "auto_model",
    "AQUATICY_COUNCIL": "council",
    "AQUATICY_ADVISOR": "advisor",
}
_INT_SETTINGS = {
    "AQUATICY_SEARCH_VARIANTS": "search_variants",
    "AQUATICY_CONTEXT_TOKENS": "context_tokens",
}


NORMAL_CONTEXT_CAP = 32_768

_MODELL_RE = re.compile(r"^[A-Za-z0-9_.:/@+-]{1,200}$")


def context_view(settings: Settings, model: str, account_cap: int = 0) -> dict[str, Any]:
    """Der Regler fuer das Kontextfenster unter der Modellauswahl (11.3.0 Luna).

    Nur lokale Modelle: ihr Fenster liegt im Arbeitsspeicher dieses Rechners und
    darf hoechstens 5 GB belegen (aquaticy/local_model.py: context_limit).
    Wolkenmodelle halten ihr Fenster beim Anbieter -- dort gibt es nichts zu stellen.
    """
    from aquaticy import local_model as lm
    from aquaticy.config import provider_of

    jetzt = int(settings.context_tokens or 0)
    name = lm.local_name(model) if provider_of(model) in ("ollama", "ollama_chat") else ""
    if not name:
        return {"local": False, "model": model, "tokens": jetzt}
    basis = settings.ollama_base(model)
    je_token = lm.kv_bytes_per_token(name, basis)
    try:
        grenze = lm.context_limit(name, basis)
    except lm.ContextLimitError as exc:
        return {"local": True, "model": model, "error": str(exc)}
    if account_cap:
        grenze = min(grenze, account_cap)
    minimum = min(lm.CONTEXT_MIN, grenze)
    wirksam = min(jetzt, grenze) if jetzt > 0 else None
    return {
        "local": True, "model": model, "tokens": jetzt, "effective": wirksam,
        "min": min(minimum, wirksam) if wirksam is not None else minimum,
        "max": grenze, "known": bool(je_token), "automatic": jetzt <= 0,
        "per_token": je_token,
        "ram_gb": round(wirksam * je_token / 1024 ** 3, 2) if wirksam is not None else None,
        "cap_gb": round(lm.CONTEXT_RAM_BYTES / 1024 ** 3),
    }


def header_for(settings: Settings) -> dict[str, Any]:
    """Die Kopfzeile fuer den Zustand, den der Server fuehrt (aquaticy/webview.py)."""
    kopf = webview.header_view(
        settings,
        ui_state().read(),
        strong_model=(strong_models(1) or [{}])[0].get("id", ""),
        strong_code_model=(strong_models(1, purpose="code") or [{}])[0].get("id", ""),
        ha_connected=bool(settings.ha_url and settings.ha_token),
        problems=settings.missing_requirements(),
    )
    if kopf.get("model") == SPLIT_MODEL_ID and SHARDING is not None:
        kopf["model_label"] = SHARDING.label()
    else:
        from aquaticy.local_model import local_name
        from aquaticy.system import model_usable

        modell = str(kopf.get("model") or "")

        if modell and not local_name(modell) and not model_usable(settings, modell):
            auto = str(kopf.get("model_label") or "").startswith("Auto · ")
            kopf["model_label"] = ("Auto · " if auto else "") + "Modell wählen"
    if kopf.get("model") in OHNE_MODELL_IDS:
        from aquaticy import max_antwort, standard

        # 15.8.9: antwortet ohne Sprachmodell
        kopf["model_label"] = (standard.LABEL if kopf.get("model") == STANDARD_MODEL_ID
                               else max_antwort.LABEL)
    return kopf


def storage_view(usage: dict[str, Any]) -> dict[str, Any]:
    """Der Speicherstand mit fertigem Satz ("3,1 von 400 MB belegt · 12 Notizen")."""
    anzahl = int(usage.get("entries") or 0)
    belegt = f"{komma(usage.get('used_mb'))} von {komma(usage.get('limit_mb'))} MB belegt"
    return {**usage, "text": f"{belegt} · {notizen(anzahl)}", "title": belegt}


def komma(zahl: Any) -> str:
    """3.1 -> "3,1" -- die Seite zeigt Zahlen wie im Deutschen (20.2.5: vorher "3.1 GB")."""
    return str(zahl).replace(".", ",")


def notizen(anzahl: int, englisch: bool = False) -> str:
    """ "1 Notiz", "2 Notizen" (20.2.5: der Chat schrieb "1 Notizen gelöscht")."""
    if englisch:
        return f"{anzahl} {'note' if anzahl == 1 else 'notes'}"
    return f"{anzahl} {'Notiz' if anzahl == 1 else 'Notizen'}"


def system_gauges(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Die Anzeigen der Auslastung -- Name, Wert, Zusatz, Anteil."""
    anzeigen: list[dict[str, Any]] = []
    cpu, mem, disk, gpu = (data.get(k) or {} for k in ("cpu", "memory", "disk", "gpu"))
    if cpu.get("percent") is not None:
        anzeigen.append({"name": "Prozessor", "value": f"{komma(cpu['percent'])} %",
                         "sub": f"{cpu.get('cores')} Kerne · Last {komma(cpu.get('load'))}",
                         "percent": cpu["percent"]})
    if mem.get("percent") is not None:
        anzeigen.append({"name": "Arbeitsspeicher", "value": f"{komma(mem.get('used_gb'))} GB",
                         "sub": f"von {komma(mem.get('total_gb'))} GB", "percent": mem["percent"]})
    if disk.get("percent") is not None:
        anzeigen.append({"name": "Festplatte", "value": f"{komma(disk.get('free_gb'))} GB frei",
                         "sub": f"von {komma(disk.get('total_gb'))} GB",
                         "percent": disk["percent"]})
    if gpu.get("name"):
        anzeigen.append({"name": "Grafikkarte", "value": f"{gpu.get('percent')} %",
                         "sub": f"{gpu['name']} · {komma(gpu.get('used_gb'))} von "
                                f"{komma(gpu.get('total_gb'))} GB",
                         "percent": gpu.get("percent")})
    speicher = data.get("storage") or {}
    if speicher:
        anzeigen.append({"name": "Speicher", "value": f"{komma(speicher.get('used_mb'))} MB",
                         "sub": f"von {komma(speicher.get('limit_mb'))} MB · "
                                f"{notizen(int(speicher.get('entries') or 0))}",
                         "percent": speicher.get("percent")})
    return anzeigen


ROLE_LABELS = {"modelle": "Modelle und etwas Website", "website": "Nur Website"}


def cluster_gauges(verbund: Any) -> list[dict[str, Any]]:
    """Die Auslastung jedes Servers im Verbund -- fuer die Anzeige unter "Auslastung".

    Aus den Lebenszeichen, die sich die Server alle drei Sekunden schicken;
    geprueft in cluster.hardware. Dazu, was der Master dem Server zuteilt.
    """
    rollen = verbund.roles()
    master = verbund.master_node()
    server: list[dict[str, Any]] = []
    for mitglied in verbund.members():
        knoten = str(mitglied.get("node", ""))
        hw = verbund.hw_of(knoten)
        lebendig = verbund.alive(knoten)
        anzeigen: list[dict[str, Any]] = []
        if lebendig and hw.get("cores"):
            anzeigen.append({"name": "Prozessor", "value": f"{komma(hw['cpu_pct'])} %",
                             "sub": f"{hw['cores']} Kerne", "percent": hw["cpu_pct"]})
        if lebendig and hw.get("ram_gb"):
            anzeigen.append({"name": "Arbeitsspeicher", "value": f"{komma(hw['ram_used_gb'])} GB",
                             "sub": f"von {komma(hw['ram_gb'])} GB", "percent": hw["ram_pct"]})
        if lebendig and hw.get("gpu"):
            anzeigen.append({"name": "Grafikkarte", "value": f"{hw['gpu_pct']} %",
                             "sub": f"{hw['gpu']} · {komma(hw['vram_used_gb'])} von "
                                    f"{komma(hw['vram_gb'])} GB", "percent": hw["gpu_pct"]})
        rolle = rollen.get(knoten, "")
        server.append({
            "name": str(mitglied.get("name") or knoten[:8])[:60],
            "self": knoten == verbund.node_id, "master": knoten == master,
            "alive": lebendig, "role": rolle, "role_label": ROLE_LABELS.get(rolle, ""),
            "accounts": sum(1 for n in list(verbund.homes.values()) if n == knoten),
            "gauges": anzeigen,
        })
    return server


def usage_view(settings: Settings) -> dict[str, Any]:
    """Der Verbrauch fuer den Browser: Prozent und Uhrzeiten, keine Tokenzahlen.

    Alles hier rechnet der Server -- die Oberflaeche zeichnet nur die Balken.
    """

    from aquaticy.quota import public

    jetzt = time.time()
    stand_um = "Stand: " + deutsche_zeit.aus_stempel(jetzt).strftime("%H:%M")
    kontingent = getattr(settings, "quota", None)
    if kontingent is None:
        return {"limited": False, "text": "Kein Limit", "summary": "Kein Limit",
                "updated_at": jetzt, "updated_text": stand_um}
    try:
        stand = public(kontingent.status(jetzt))
    except Exception:  # pragma: no cover
        return {"limited": True, "error": "Der Verbrauch ließ sich nicht lesen.",
                "summary": "nicht verfügbar", "updated_at": jetzt, "updated_text": stand_um}
    stand["updated_at"] = jetzt
    stand["updated_text"] = stand_um
    stand["summary"] = (f"Sitzung {stand['session']['percent']} % · "
                        f"Woche {stand['week']['percent']} %")
    stand["warning"] = _usage_warning(stand)
    return stand


def _usage_warning(stand: dict[str, Any]) -> str:
    """Ein Satz, sobald ein Limit knapp wird (ab 80 %) -- sonst leer."""
    from aquaticy.quota import when_phrase

    for key, name, voll in (("week", "deines Wochenlimits", "Dein Wochenlimit"),
                            ("session", "dieser Sitzung", "Das Limit dieser Sitzung")):
        teil = stand.get(key) or {}
        prozent = int(teil.get("percent") or 0)
        wann = when_phrase(str(teil.get("resets_text") or ""))
        if teil.get("exhausted"):
            return f"{voll} ist erreicht — es setzt sich {wann} zurück."
        if prozent >= 80:
            return f"Du hast {prozent} % {name} genutzt — es setzt sich {wann} zurück."
    return ""


def account_quota(profile: Path, account: Account | None = None) -> Any:
    """Das Kontingent eines normalen Kontos (aquaticy/quota.py).

    Es liegt in der Kontendatenbank an der Kennung des Kontos. Nur ohne
    Kontenverwaltung (Tests, kaputter Start) landet es im Profilordner --
    ein normales Konto ohne Kontingent gibt es nicht.
    """
    from aquaticy.quota import Quota

    if AUTH is not None:
        konto = account or AUTH.account(profile.name)
        if konto is not None:
            return AUTH.quota(konto)
    erstellt = float(getattr(account, "created_at", 0.0) or 0.0)
    return Quota(profile / "quota.sqlite3", getattr(account, "id", "") or profile.name, erstellt)


_MEDIA_CACHE: OrderedDict[tuple[str, str], tuple[float, bytes, str]] = OrderedDict()
_MEDIA_LOCK = threading.Lock()
MEDIA_CACHE_TTL = 600.0
MEDIA_CACHE_BYTES = 48_000_000
_MEDIA_FETCHERS: dict[tuple[str, float, float], Any] = {}


def _media_fetcher(settings: Settings) -> Any:
    """Ein gemeinsamer Abrufer fuer Bilder -- mit gemeinsamer Drossel je Domain.

    Bis 9.5.15 baute jedes Bild einen eigenen, samt eigener Drossel: zwanzig
    Bilder einer Seite gingen dann gleichzeitig an denselben Server. Ohne
    Browser: ein Bild braucht keinen, und ein Bildaufruf darf auf dem Server
    kein Chromium starten.
    """
    from aquaticy.fetch import Fetcher

    schluessel = (settings.user_agent, float(settings.fetch_timeout),
                  float(settings.request_delay_seconds))
    with _MEDIA_LOCK:
        abrufer = _MEDIA_FETCHERS.get(schluessel)
        if abrufer is None:
            abrufer = Fetcher(user_agent=settings.user_agent, timeout=settings.fetch_timeout,
                              delay_seconds=settings.request_delay_seconds,
                              enable_browser=False)
            _MEDIA_FETCHERS[schluessel] = abrufer
        return abrufer


def media_by_url(settings: Settings, target: str) -> tuple[int, bytes, str]:
    """Holt ein oeffentliches Bild fuer die Oberflaeche. Returns: (Status, Inhalt, Typ).

    Seit 9.5.16 zaehlt der Abruf bei normalen Konten ins Kontingent wie jede
    andere Serverarbeit ("seite"); ein Bild aus dem Zwischenspeicher nicht.
    """
    from aquaticy import metering

    schluessel = (str(settings.data_dir), target)
    jetzt = time.monotonic()
    with _MEDIA_LOCK:
        treffer = _MEDIA_CACHE.get(schluessel)
        if treffer and jetzt - treffer[0] < MEDIA_CACHE_TTL:
            _MEDIA_CACHE.move_to_end(schluessel)
            return 200, treffer[1], treffer[2]
    try:
        vorab = metering.reserve_work(settings, "seite")
    except metering.QuotaExceeded as exc:
        return 429, str(exc).encode("utf-8"), "text/plain"
    try:
        visual, error = _media_fetcher(settings).load_public_visual(target)
    finally:
        vorab.cancel()
    if visual is None:
        return 404, (error or "Das Bild ist nicht erreichbar.").encode("utf-8"), "text/plain"
    metering.charge_work(settings, "seite")
    with _MEDIA_LOCK:
        _MEDIA_CACHE[schluessel] = (jetzt, visual.content, visual.content_type)
        while sum(len(e[1]) for e in _MEDIA_CACHE.values()) > MEDIA_CACHE_BYTES:
            _MEDIA_CACHE.popitem(last=False)
    return 200, visual.content, visual.content_type


def trusted_proxies() -> list[Any]:
    """Die Proxys, deren ``X-Forwarded-For`` gilt (``AQUATICY_TRUSTED_PROXIES``).

    Leer (Standard): keinem -- sonst koennte sich jeder mit einer Kopfzeile eine
    beliebige Adresse geben und damit Anfragegrenze und IP-Sperre umgehen.
    """
    import ipaddress

    netze = []
    for teil in os.environ.get("AQUATICY_TRUSTED_PROXIES", "").split(","):
        with contextlib.suppress(ValueError):
            if teil.strip():
                netze.append(ipaddress.ip_network(teil.strip(), strict=False))
    return netze


def _trusted_proxy(address: str) -> bool:
    import ipaddress

    try:
        parsed = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    choices = [parsed]
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        choices.append(parsed.ipv4_mapped)
    return any(choice in network for choice in choices for network in trusted_proxies())


def client_ip(direkt: str, forwarded: str = "", real_ip: str = "") -> str:
    """Vertraute Proxy-Hops von rechts nach links bis zum Client aufloesen."""
    import ipaddress

    if not _trusted_proxy(direkt):
        return direkt
    if forwarded.strip():
        last = ""
        for candidate in reversed(forwarded.split(",")):
            candidate = candidate.strip()
            try:
                parsed = ipaddress.ip_address(candidate)
            except ValueError:
                # 19.0.1: Ein kaputter Eintrag heisst nicht "nimm X-Real-IP" -- das kann der
                # Client selbst mitschicken. Es gilt die letzte sichere Adresse.
                return last or direkt
            if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
                parsed = parsed.ipv4_mapped
            last = str(parsed)
            if not _trusted_proxy(candidate):
                return last
        return last or direkt
    with contextlib.suppress(ValueError):
        if real_ip.strip():
            return str(ipaddress.ip_address(real_ip.strip()))
    return direkt


WORKSHOP_FIELDS: tuple[str, ...] = (
    "vm_size", "vm_image", "vm_idle_minutes", "vm_memory_mb", "vm_disk_gb", "vm_cpus",
    "vm_user_mode", "vm_internet", "vm_lan", "vm_desktop_image", "user_agent", "data_dir",
)


def workshop_changed(alt: Any, neu: Any) -> bool:
    """Braucht die virtual machine nach diesem Speichern einen Neuaufbau?"""
    return any(getattr(alt, feld, None) != getattr(neu, feld, None) for feld in WORKSHOP_FIELDS)


def delete_coworker(store: Any, nummer: int, settings: Settings) -> bool:
    """Loescht den Coworker samt exklusivem privaten Vergleichsbild."""
    cw = store.get(nummer)
    bild = str(cw.schedule.get("image_id") or "") if cw is not None else ""
    deleted = bool(store.delete(nummer))
    if deleted and bild and not any(c.schedule.get("image_id") == bild for c in store.all()):
        from aquaticy.media import delete_snapshot

        with contextlib.suppress(OSError, ValueError):
            delete_snapshot(settings.data_dir, bild)
    return deleted


def _chat_untrusted(entries: list[Any]) -> bool:
    """Stand in diesem Chat schon fremder Text (Webseite, Mail, Anhang)?

    Seit 9.5.16 am Verlauf vermerkt. Aeltere Eintraege tragen den Vermerk
    nicht -- dort gilt: wer Quellen gelesen hat, hatte fremden Text.
    """
    for entry in entries:
        meta = getattr(entry, "meta", None) or {}
        if meta.get("untrusted") or meta.get("sources") or meta.get("visuals"):
            return True
    return False


def _chat_privat(entries: list[Any]) -> set[str]:
    """Private Quellen, die in diesem Chat gelesen wurden (20.4.0): "GitHub", "Drive"."""
    return {str(q) for entry in entries
            for q in (getattr(entry, "meta", None) or {}).get("privat") or ()}


def _frage_von(entry: Any) -> dict[str, Any]:
    """Die eigenen Worte einer gespeicherten Frage und die Namen der Dateien daran (21.1.2)."""
    from aquaticy.bilder_chat import alte_art

    worte, dateien = zeigen(entry.question)
    # 21.3.4: "Wiederholen" braucht, ob links "Bilder" oder "Audio" gewaehlt war.
    art = str((getattr(entry, "meta", None) or {}).get("medien") or "") or alte_art(worte)
    return {"question": worte, **({"attached": dateien} if dateien else {}),
            **({"medien": art} if art else {})}


def _files_of(entry: Any) -> list[dict[str, Any]]:
    """Die Dateien einer Antwort, wie sie im Verlauf stehen (aquaticy/dateien.py)."""
    liste = (getattr(entry, "meta", None) or {}).get("files")
    return [{k: f[k] for k in ("id", "name", "bytes", "art", "fremd") if k in f}
            for f in (liste if isinstance(liste, list) else ())
            if isinstance(f, dict) and f.get("id") and f.get("name")]


def _erstellte_bilder(entry: Any) -> list[dict[str, Any]]:
    """Nur die Bilder, die Aquaticy zu einer Antwort erstellt hat, keine Videos (21.0.0)."""
    liste = (getattr(entry, "meta", None) or {}).get("visuals")
    return [v for v in (liste if isinstance(liste, list) else ())
            if isinstance(v, dict) and v.get("kind") == "erstellt" and v.get("media_id")
            and str(v.get("mime_type") or "").startswith("image/")]


def _resume(agent: Any, session_id: str, entries: list[Any], untrusted: bool,
            privat: set[str] | None = None) -> None:
    """``agent.resume`` -- mit dem Vermerk "fremder Text", wo der Agent ihn kennt.

    *privat*: private Quellen, die noch nicht im Verlauf stehen (Wechsel mitten im Chat).
    """
    import inspect

    # Ins Gespraech des Modells gehoeren hoechstens die letzten 100 -- angezeigt werden alle.
    turns = [(entry.question, entry.answer) for entry in entries[-100:]]
    try:
        parameter = inspect.signature(agent.resume).parameters
    except (TypeError, ValueError):
        parameter = {}  # type: ignore[assignment]
    if "untrusted" in parameter:
        quellen = _chat_privat(entries) | (privat or set())
        agent.resume(session_id, turns, untrusted=untrusted,
                     **({"privat": quellen} if "privat" in parameter else {}))
    else:
        agent.resume(session_id, turns)
        toolbox = getattr(agent, "toolbox", None)
        if toolbox is not None and untrusted:
            with contextlib.suppress(Exception):
                toolbox.untrusted_seen = True

    # 20.3.0: Dateien aus diesem Chat kann Aquaticy wieder lesen und aendern.
    vorhanden = getattr(getattr(agent, "toolbox", None), "chat_files", None)
    if isinstance(vorhanden, dict):
        zuordnen = getattr(agent, "_datei_zuordnen", None)
        for entry in entries:
            vorhanden.update({str(f["name"]): str(f["id"]) for f in _files_of(entry)})
            if callable(zuordnen):  # 20.4.1: "Mach daraus eine Word-Datei" meint diese Datei.
                zuordnen(entry.answer, [str(f["name"]) for f in _files_of(entry)])
        # 21.1.4: "Mach den Himmel auf dem Bild rot" meint das letzte Bild von Aquaticy.
        agent.toolbox.letztes_bild = next((str(v["media_id"]) for entry in reversed(entries)
                                           for v in _erstellte_bilder(entry)), "")

    merken = getattr(agent, "remember_clarified", None)
    if callable(merken):
        for entry in entries:
            meta = getattr(entry, "meta", None) or {}
            if isinstance(meta.get("clarified"), list):
                merken(meta["clarified"])


def account_vault(profile: Path, account: Account | None = None) -> Any:
    """Der Schluesselbund eines Kontos (aquaticy/keyvault.py).

    Er liegt in der Kontendatenbank an der Kennung des Kontos. Nur ohne
    Kontenverwaltung (Tests, kaputter Start) im Profilordner.
    """
    from aquaticy.keyvault import KeyVault, load_secret

    if AUTH is not None:
        konto = account or AUTH.account(profile.name)
        if konto is not None:
            return AUTH.vault(konto)
    kennung = getattr(account, "id", "") or profile.name
    return KeyVault(profile / "keys.sqlite3", kennung, load_secret(profile / "vault.key"))


def _move_keys_into_vault(tresor: Any, env_path: Path | None, raw: dict[str, str]) -> None:
    """Schluessel aus der .env des Kontos (bis 9.5.14) wandern in den Schluesselbund.

    Danach stehen sie nicht mehr im Klartext in der Datei. Ein Schluessel, den
    der Schluesselbund schon hat, gewinnt -- er ist der neuere.
    """
    from aquaticy.keyvault import SLOT_BY_NAME, VaultError

    alte = {name: raw[name].strip() for name in SLOT_BY_NAME if raw.get(name, "").strip()}
    if not alte:
        return
    vorhanden = set(tresor.names())
    # 20.2.5: Lehnt der Schluesselbund einen Schluessel ab, bleibt er in der Datei. Vorher war
    # er danach nirgends mehr.
    umgezogen = {name for name in alte if name in vorhanden}
    for name in alte.keys() - vorhanden:
        with contextlib.suppress(VaultError):
            tresor.set(name, alte[name])
            umgezogen.add(name)
    if env_path is not None:
        remove_env_keys(env_path, umgezogen)


def remove_env_keys(path: Path, names: set[str]) -> None:
    from aquaticy.config import write_env_file

    if path.is_file() and names:
        write_env_file({}, path, remove=names)


def _apply_vm_size(settings: Settings, raw: dict[str, str], plan: str) -> None:
    """Die Groesse der virtual machine aus der Datei des Kontos -- samt Kernen, Speicher, Platte.

    Bis 12.7.8 las das Konto nur seine anderen Einstellungen: "Plus" wurde gespeichert, beim
    naechsten Oeffnen stand wieder "Normal", und die Zahlen blieben die der kleinen.
    Nur Ultra darf waehlen; fehlt die Angabe, gilt, was der Betreiber eingestellt hat.
    Eigene Zahlen in der Datei (AQUATICY_VM_MEMORY_MB, _DISK_GB, _CPUS) gehen vor.
    """
    if plan != "ultra":
        return
    groesse = raw.get("AQUATICY_VM_SIZE", "").strip().lower()
    if groesse in VM_SIZES:
        preset = VM_SIZES[groesse]
        settings.vm_size = groesse
        settings.vm_cpus = preset["cpus"]
        settings.vm_memory_mb = preset["memory_mb"]
        settings.vm_disk_gb = preset["disk_gb"]
    for key, attr in (("AQUATICY_VM_MEMORY_MB", "vm_memory_mb"),
                      ("AQUATICY_VM_DISK_GB", "vm_disk_gb"), ("AQUATICY_VM_CPUS", "vm_cpus")):
        with contextlib.suppress(ValueError):
            wert = int(raw.get(key, "").strip() or 0)
            if wert > 0:
                setattr(settings, attr, wert)


def _profile_settings(profile: Path, plan: str, account: Account | None = None) -> Settings:
    """Kopiert die Servervorgaben und legt die Werte eines Kontos darueber."""
    base = get_settings()
    settings = replace(
        base,
        data_dir=profile,
        env_path=profile / ".env",
        api_keys=dict(base.api_keys),
        search_keys=dict(base.search_keys),
    )

    raw = read_env_file(settings.env_path)

    settings.ha_url = ""
    settings.ha_token = ""

    settings.legal_guard = True
    for key, attr in _STRING_SETTINGS.items():
        if key in raw:
            setattr(settings, attr, raw[key].strip())

    if settings.google_client_id != base.google_client_id:
        settings.google_client_secret = ""
    for key, attr in _BOOL_SETTINGS.items():
        if key in raw:
            setattr(settings, attr, raw[key].strip().lower() in {"1", "true", "yes", "on", "ja"})
    for key, attr in _INT_SETTINGS.items():
        if key in raw:
            with contextlib.suppress(ValueError):
                setattr(settings, attr, int(raw[key]))
    _apply_vm_size(settings, raw, plan)
    if "AQUATICY_LEGAL_GUARD" in raw:
        settings.legal_guard = guard_on(raw["AQUATICY_LEGAL_GUARD"])

    from aquaticy.keyvault import SEARCH_KEY_NAMES

    tresor = account_vault(profile, account)
    _move_keys_into_vault(tresor, settings.env_path, raw)
    eigene = tresor.keys()
    for name, wert in eigene.items():
        (settings.search_keys if name in SEARCH_KEY_NAMES else settings.api_keys)[name] = wert
    settings.own_key_names = frozenset(eigene)

    from aquaticy.addons import GITHUB_TOKEN_KEY

    settings.secret_vault = tresor
    altes = raw.get(GITHUB_TOKEN_KEY, "").strip()
    if altes:
        with contextlib.suppress(Exception):
            if not tresor.secret(GITHUB_TOKEN_KEY):
                tresor.set_secret(GITHUB_TOKEN_KEY, altes)
            if settings.env_path is not None:
                remove_env_keys(settings.env_path, {GITHUB_TOKEN_KEY})
    try:
        settings.github_token = tresor.secret(GITHUB_TOKEN_KEY)
    except Exception:
        settings.github_token = ""

    # 20.4.0: Nur der eigene Schluessel. Sonst laese jedes Konto das Drive des Betreibers.
    settings.drive_key = ""
    settings.drive_lokal = DRIVE_LOKAL and plan == "ultra"
    with contextlib.suppress(Exception):
        settings.drive_key = tresor.secret(DRIVE_KEY_NAME)

    for name, attr in (("HA_TOKEN", "ha_token"), ("GOOGLE_CLIENT_SECRET", "google_client_secret")):
        with contextlib.suppress(Exception):
            alt = raw.get(name, "").strip()
            if alt:
                if not tresor.secret(name):
                    tresor.set_secret(name, alt)
                if settings.env_path is not None:
                    remove_env_keys(settings.env_path, {name})
            gespeichert = tresor.secret(name)
            if gespeichert:
                setattr(settings, attr, gespeichert)
    _bind_ha_token(settings, tresor)

    settings.account_email = str(getattr(account, "email", "") or "")
    settings.operator_search_backends = (
        None if plan == "ultra" else frozenset({(base.search_backend or "").lower()}))

    eigene_adresse = raw.get("AQUATICY_API_BASE", "").strip()
    settings.own_api_base = (
        eigene_adresse if plan == "ultra" and eigene_adresse
        and eigene_adresse != (base.api_base or "") else ""
    )

    settings.api_base_for = base.model
    if plan != "ultra":
        settings.lan_enabled = False
        settings.ha_url = ""
        settings.ha_token = ""
        settings.ha_control = False
        settings.ha_direct = False
        settings.storage_url = ""
        settings.storage_access = "off"
        settings.vm_size = "normal"
        settings.vm_cpus = VM_SIZES["normal"]["cpus"]
        settings.vm_memory_mb = VM_SIZES["normal"]["memory_mb"]
        settings.vm_disk_gb = VM_SIZES["normal"]["disk_gb"]

        settings.legal_guard = True
        settings.vm_user_mode = False

        settings.vm_internet = False
        settings.vm_lan = False

        settings.quota = account_quota(profile, account)

        settings.api_base = base.api_base
        settings.searxng_url = base.searxng_url
        # 20.2.5: Hat der Betreiber den Browser fuer schwierige Seiten abgeschaltet, startet ihn
        # kein normales Konto wieder (er laeuft auf seinem Server).
        settings.enable_playwright = settings.enable_playwright and base.enable_playwright
        obergrenze = max(int(base.context_tokens or 0), NORMAL_CONTEXT_CAP)
        settings.context_tokens = min(int(settings.context_tokens or 0), obergrenze)
    else:
        settings.quota = None
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings


HELP_MARKDOWN = """### Befehle

- `/location <ort>` — Ortsfilter für diese Sitzung (leer = aufheben)
- `/model <name>` — Modell wechseln, z. B. `mistral/mistral-large-latest`
- `/max <frage>` — mit voller Mannschaft recherchieren (mit der Denktiefe „Extra High“)
- `/image <pfad>` — Bild ansehen lassen und damit recherchieren (Datei oder Ordner)
- `/export html|md|csv` — die letzten Recherchen herunterladen
- `/history` — frühere Recherchen
- `/notes` — Merkzettel (`/notes delete <nr>` löscht eine Notiz, `/notes clear` alle)
- `/clear` — Gesprächsverlauf verwerfen
- `/compact` — ältere Nachrichten zusammenfassen und im selben Chat weiterschreiben
- `/btw <Nachtrag>` — während Aquaticy arbeitet: eine Aufgabe mehr oder eine Änderung
- `/memory` — zeigen, was im Langzeitspeicher liegt
- `/uploads` — zeigen, was du hochgeladen hast
- `/uploads clear` — alle hochgeladenen Dateien löschen
- `/forget` — den Langzeitspeicher leeren
- `/quit`, `/exit`, `/q` — im Browser das Fenster schließen
- `/help` — diese Übersicht
- `/<plugin>` — ein eingeschaltetes Plugin gezielt nutzen, z. B. `/code-review`,
  `/security-review` oder `/github` (Add-ons → einschalten)

Bilder, Videos und Audiodateien: Klick links auf **Bilder** oder **Audio**.

Dauerhaft ändern lassen sich Modell, Suche und Ort oben unter **Einstellungen**."""

HELP_MARKDOWN_EN = """### Commands

- `/location <place>` — place filter for this session (empty = off)
- `/model <name>` — switch the model, e.g. `mistral/mistral-large-latest`
- `/max <question>` — research with the full team (with the thinking depth “Extra High”)
- `/image <path>` — have an image looked at and research with it (file or folder)
- `/export html|md|csv` — download the latest research
- `/history` — earlier research
- `/notes` — notepad (`/notes delete <no>` deletes one note, `/notes clear` all of them)
- `/clear` — discard the conversation so far
- `/compact` — summarize older messages and keep writing in the same chat
- `/btw <note>` — while Aquaticy works: one more task or a change
- `/memory` — show what is in the long-term memory
- `/uploads` — show what you uploaded
- `/uploads clear` — delete all uploaded files
- `/forget` — empty the long-term memory
- `/quit`, `/exit`, `/q` — in the browser, just close the window
- `/help` — this overview
- `/<plugin>` — use an enabled plugin directly, e.g. `/code-review`,
  `/security-review` or `/github` (Add-ons → turn on)

Images, videos and audio files: click **Images** or **Audio** on the left.

You change the model, search and place permanently at the top under **Settings**."""


class ChatSession:
    """Haelt einen Chat-Agenten und serialisiert die Anfragen dieses Chats."""

    ANSWER_TIMEOUT = 180.0

    def __init__(self, account: Account | None = None, profile: Path | None = None) -> None:
        self._lock = threading.Lock()

        self._agent_lock = threading.RLock()
        self._agent: Any = None
        self._settings: Settings | None = None
        self.account = account
        self.profile = profile
        self.runs = RunBook()

        self._answers: queue.Queue[str] = queue.Queue()

        self._frage_offen = False
        self._frage_lock = threading.Lock()
        #: 20.2.5: Stopp gedrueckt, bevor der Agent selbst laeuft (er wird gebaut, Anhaenge).
        self._stopp = False

        self._reload_after = False

        self._reload_workshop = False

        self._reload_old: Settings | None = None

        self._carry_over = ""

        self._carry_untrusted = False
        self._carry_privat: set[str] = set()

        self._owner = self
        self._chat_lock = threading.RLock()
        self._chat_sessions: dict[str, ChatSession] = {}
        self._qr_lock = threading.Lock()
        self._qr_state_lock = threading.Lock()
        self._qr_login: tuple[str, str, float] = ("", "", 0.0)
        self._qr_restarts: dict[str, int] = {}
        self._selected = self

    def chat_sessions(self) -> list[ChatSession]:
        owner = self._owner
        with owner._chat_lock:
            return list({id(s): s for s in [owner, *owner._chat_sessions.values()]}.values())

    def has_running_chat(self) -> bool:
        book = self.runs if self.account is not None or self._owner._chat_sessions else RUNS
        run = book.latest()
        return self.busy() or (run is not None and not run.done)

    def forget_chat(self, chat_id: str) -> None:
        owner = self._owner
        with owner._chat_lock:
            for session in self.chat_sessions():
                if session.chat_id() != chat_id:
                    continue
                owner._chat_sessions.pop(chat_id, None)
                if session in (owner, owner._selected):
                    session.reset()
                    if session is not owner:
                        owner._chat_sessions[session.chat_id()] = session
                elif session._agent is not None:
                    session._agent.close()

    def resolve_chat(self, chat_id: str = "", neu_erlaubt: bool = False) -> ChatSession:
        owner = self._owner
        with owner._chat_lock:
            if not chat_id:
                return owner._selected
            for session in self.chat_sessions():
                if session.chat_id() == chat_id:
                    return session

            cache = Cache(self.settings().db_path, self.settings().cache_ttl_hours)
            entries = cache.chat_history(chat_id)
            if not entries:
                # 17.1.1: Ein neuer, noch leerer Chat lebt nur im Speicher der Instanz, die ihn
                # angelegt hat. Auf Vercel landet die erste Nachricht oft bei einer anderen
                # (etwa nach einem Kaltstart). Vorher hiess es dort "Diesen Chat gibt es nicht
                # mehr" -- auch fuer "Neuer Chat" und "Oeffnen", bis die Seite neu geladen war.
                # Beim Senden, "Neuer Chat", "Oeffnen" und der Chatliste gibt es deshalb einen
                # frischen Chat mit einer NEUEN Kennung (die Seite uebernimmt sie). Eine fremde
                # Kennung wird nie uebernommen; alle anderen Wege lehnen sie weiter ab.
                if neu_erlaubt and CHAT_KENNUNG.fullmatch(chat_id):
                    return self._new_chat_session()
                raise BadRequest("Diesen Chat gibt es nicht mehr.")
            return self._new_chat_session(chat_id, entries)

    def _new_chat_session(self, chat_id: str = "", entries: list[Any] | None = None
                          ) -> ChatSession:
        owner = self._owner
        with owner._chat_lock:
            for key, session in list(owner._chat_sessions.items()):
                if len(owner._chat_sessions) < 16:
                    break
                run = session.runs.latest()
                if session not in (owner, owner._selected) and not session.busy() and not (
                        run is not None and run.pinned):
                    owner._chat_sessions.pop(key)
                    if session._agent is not None:
                        session._agent.close()
            if len(owner._chat_sessions) >= 16:
                raise BadRequest("Zu viele offene Chats. Warte, bis die Antworten fertig sind.")
            session = ChatSession(self.account, self.profile)
            session._owner = owner
            if chat_id:
                _resume(session.agent(), chat_id, entries or [], _chat_untrusted(entries or []))
            owner._chat_sessions[session.chat_id()] = session
            return session

    def switch_chat(self, chat_id: str = "") -> tuple[ChatSession, dict[str, Any]]:
        owner = self._owner
        with owner._chat_lock:
            current = owner._selected
            book = current.runs if current.account is not None or owner._chat_sessions else RUNS
            last = book.latest()
            if not owner._chat_sessions and not current.has_running_chat() and not (
                    last is not None and last.resumable):
                if chat_id:
                    data = current.open_chat(chat_id)
                else:
                    current.reset()
                    data = {}
                return current, data
            if current.account is None and current is owner and not owner._chat_sessions:
                current.runs = RUNS
            owner._chat_sessions[current.chat_id()] = current
            selected = self.resolve_chat(chat_id) if chat_id else self._new_chat_session()
            owner._selected = selected
            cache = Cache(selected.settings().db_path, selected.settings().cache_ttl_hours)
            entries = cache.chat_history(selected.chat_id())
            run = selected.runs.latest()
            if run is not None and run.resumable and entries and (
                    zeigen(entries[-1].question)[0] == zeigen(run.question)[0]
                    and entries[-1].created_at >= run.started):
                entries = entries[:-1]
            return selected, {"turns": [
                {**_frage_von(e), "answer": e.answer, "files": _files_of(e),
                 "products": e.meta.get("products", []),
                 "visuals": fuer_seite(e.meta.get("visuals"))}
                for e in entries
            ]}

    def settings(self) -> Settings:
        if self._settings is None:
            self._settings = (
                _profile_settings(self.profile, self.plan, self.account)
                if self.profile is not None
                else get_settings()
            )
            if ALTMODELLE_DIR is not None:
                # 16.0.0: Auto-Upgrading gibt es nicht mehr. Wer noch eine gebaute Fassung
                # eingestellt hat, bekommt ihr Ausgangsmodell.
                from aquaticy import altmodelle

                for field in ("model", "vision_model", "subagent_model", "code_model"):
                    value = getattr(self._settings, field)
                    if value and altmodelle.gebaut(value):
                        setattr(self._settings, field,
                                altmodelle.ausgangsmodell(ALTMODELLE_DIR, value))
        return self._settings

    @property
    def plan(self) -> str:
        return self.account.plan if self.account is not None else "ultra"

    @property
    def pro(self) -> bool:
        """Erhöhte Stufe -- Pro ODER Ultra (Nutzungsanzeige, Add-ons)."""
        return self.plan in ("pro", "ultra")

    @property
    def ultra(self) -> bool:
        """Die Vollstufe: alle Netz-Features und das Abschalten der Leitplanken."""
        return self.plan == "ultra"

    def agent(self) -> Any:
        from aquaticy.agent import Agent

        with self._agent_lock:
            if self._agent is None:
                settings = self.settings()
                cache = Cache(settings.db_path, settings.cache_ttl_hours)
                agent = Agent(settings, cache=cache)
                from aquaticy.learning import Learning

                agent.learning = Learning(settings.data_dir)
                # Auftraege im Chat koennen Coworker werden (15.0.0) -- fuer genau dieses Konto.
                werkzeuge = getattr(agent, "toolbox", None)
                if werkzeuge is not None:
                    werkzeuge.files_allowed = True  # 20.3.0: Dateien im Chat
                    werkzeuge.coworker_creator = lambda nutzlast: coworker_action(
                        {**nutzlast, "action": "create"}, getattr(self, "account", None),
                        session=self)[0]

                if self._carry_over:
                    weiter, self._carry_over = self._carry_over, ""
                    vorher_fremd, self._carry_untrusted = self._carry_untrusted, False
                    vorher_privat, self._carry_privat = self._carry_privat, set()
                    with contextlib.suppress(Exception):
                        entries = cache.chat_history(weiter)
                        _resume(agent, weiter, entries, vorher_fremd or _chat_untrusted(entries),
                                vorher_privat)
                self._agent = agent
            return self._agent

    def reset(self) -> None:
        """Beginnt einen neuen Chat. Der Merkzettel bleibt."""
        with self._lock:
            self.agent().clear()
            self._forget_runs()

    def _forget_runs(self) -> None:
        """Ein neuer oder geoeffneter Chat darf keine alten Laufdaten liefern."""
        global RUNS

        self.runs = RunBook()
        if self.account is None and not self._owner._chat_sessions:
            RUNS = self.runs

    def chat_id(self) -> str:
        """Kennung des Chats, in dem gerade geschrieben wird."""
        return str(getattr(self.agent(), "session_id", ""))

    def open_chat(self, session_id: str) -> dict[str, Any]:
        """Oeffnet einen frueheren Chat wieder -- samt Verlauf.

        Der Verlauf geht an den Agenten zurueck, damit Nachfragen wie "und
        davon nur die guenstigen" auch nach Tagen noch funktionieren.
        """
        settings = self.settings()
        cache = Cache(settings.db_path, settings.cache_ttl_hours)
        entries = cache.chat_history(session_id)
        if not entries and session_id != self.chat_id():
            # 20.4.1: Vorher "ok" mit leerem Verlauf -- die Seite wurde ohne ein Wort leer.
            raise BadRequest("Diesen Chat gibt es nicht mehr.")
        if not entries:
            return {"turns": [], "title": ""}
        with self._lock:
            _resume(self.agent(), session_id, entries, _chat_untrusted(entries))
            self._forget_runs()
        return {
            "session_id": session_id,
            "title": zeigen(entries[0].question)[0],
            "turns": [
                {
                    **_frage_von(entry),
                    "answer": entry.answer,
                    "files": _files_of(entry),
                    "products": entry.meta.get("products", []),
                    "visuals": fuer_seite(entry.meta.get("visuals")),
                }
                for entry in entries
            ],
        }

    def reload(self, workshop: bool = False, *, _peers: bool = True) -> None:
        """Nach dem Speichern neuer Einstellungen alles neu aufbauen.

        Die virtual machine gehoert dazu, wenn sich an ihr etwas geaendert hat: haette
        jemand ihre Grenzen geaendert, arbeitete die laufende sonst noch mit den
        alten weiter. *workshop* erzwingt den Neuaufbau (Add-ons: die virtual machine
        muss ihre Datentraeger loslassen oder neu einhaengen).

        Der Chat bleibt derselbe. Wer waehrend eines Gespraechs das Modell
        wechselt, will ein anderes Modell -- nicht ein anderes Gespraech.
        """
        if _peers:
            from aquaticy.homeassistant import forget_states

            forget_states(self.profile or getattr(self._settings, "data_dir", None))
            for session in self.chat_sessions():
                if session is not self:
                    session.reload(workshop, _peers=False)
        if self.busy():
            if self._reload_old is None:
                self._reload_old = self._settings
            self._reload_workshop = self._reload_workshop or workshop
            self._reload_after = True
            self._settings = None
            if self.profile is None:
                reset_settings_cache()
            return
        with self._lock, self._agent_lock:
            old_settings = self._reload_old or self._settings
            workshop = workshop or self._reload_workshop
            self._reload_old, self._reload_workshop = None, False
            if self._agent is not None:
                self._carry_over = str(getattr(self._agent, "session_id", ""))

                self._carry_untrusted = bool(getattr(
                    getattr(self._agent, "toolbox", None), "untrusted_seen", False))
                self._carry_privat = set(getattr(
                    getattr(self._agent, "toolbox", None), "privat_gelesen", ()) or ())
                with contextlib.suppress(Exception):
                    self._agent.close()
            self._agent = None
            self._settings = None
            if self.profile is None:
                reset_settings_cache()

            with contextlib.suppress(Exception):
                from aquaticy.sandbox import forget_shared

                if (workshop or old_settings is None
                        or workshop_changed(old_settings, self.settings())):
                    forget_shared(old_settings)

            self._settings = None

    def _settings_dirty(self) -> None:
        """Merkt vor, dass der Agent neu gebaut werden muss.

        Sofort neu bauen geht nicht: der laufende Durchlauf benutzt ihn
        gerade. Also erst, wenn er fertig ist.
        """
        self._reload_after = True

    def stop(self) -> bool:
        """Bricht den laufenden Durchlauf ab. `False` = es lief gerade keiner.

        Gelesen wird hier absichtlich OHNE die Sperre: `agent()` wuerde auf
        das Ende des laufenden Durchlaufs warten, und ein Abbruch, der auf
        das Ende wartet, waere keiner.

        Eine offene Rueckfrage wird gleich mit geschlossen -- sonst haengt der
        Durchlauf noch bis zum Zeitlimit an ihr fest, obwohl er enden soll.

        20.2.5: Auch waehrend Bilder beschrieben werden oder der Agent erst entsteht. Vorher
        ging der Stopp dort verloren, und die ganze Antwort lief trotzdem.
        """
        if not self.busy():
            return False
        self._stopp = True
        agent = self._agent
        if agent is not None:
            agent.cancel()
        self.answer("")
        return True

    def busy(self) -> bool:
        """Laeuft gerade eine Anfrage?"""
        if self._lock.acquire(blocking=False):
            self._lock.release()
            return False
        return True

    def ask(
        self,
        message: str,
        emit: Any,
        attachments: list[dict[str, Any]] | None = None,
        mode: str = "",
        structured: bool | None = None,
        recheck: bool | None = None,
        effort: str = "",
        online: bool | None = None,
        sandbox: bool | None = None,
        agents: int | None = None,
        visual_sources: bool | None = None,
        fast: bool = False,
        medien_modell: str = "",
        medien_art: str = "",
        nochmal: str = "",
        gesprochen: bool = False,
    ) -> Any:
        """Fuehrt eine Anfrage aus und meldet jeden Zwischenschritt an *emit*.

        *medien_art* (21.3.4): "bild", "video" oder "audio" -- links "Bilder" oder "Audio" gewaehlt.
        *medien_modell* (21.1.2): das Modell, das dafuer im Chat ausgesucht ist (bilder_chat.py).
        *nochmal* (21.1.2): "letzte" ersetzt die letzte Antwort, "alt" stellt eine fruehere Frage
        noch einmal. Beides fragt vor jeder Aktion nach: Sonst ginge dieselbe Mail zweimal raus.
        *gesprochen* (21.1.2): Der Nutzer fuehrt ein Gespraech, die Antwort wird vorgelesen. Auch
        hier fragt Aquaticy immer: Was das Mikrofon hoert, kann jemand anderes gesagt haben.

        Das abschliessende "done" kommt vom Agenten selbst -- hier noch eines
        zu senden wuerde die Oberflaeche zweimal abschliessen lassen.
        """

        reload_after = False
        if self.busy():
            emit(
                "waiting",
                {
                    "reason": (
                        "Es läuft noch eine früher gestellte Anfrage — ich bin "
                        "gleich da."
                    ),
                    "reason_en": "An earlier question is still running — I'll be right there.",
                },
            )
        try:
            with self._lock:
                self._stopp = False
                self._drain_answers()
                with self._frage_lock:
                    self._frage_offen = False
                agent = self.agent()
                secure = Cache(self.settings().db_path).is_secure_chat(self.chat_id())
                previous_secure = bool(getattr(agent, "secure_pro", False))
                agent.secure_pro = secure
                agent.toolbox.secure_mode = secure
                if secure:
                    if not host_feature_owner(self):
                        raise BadRequest("Nur der Besitzer kann den Secure-Pro-Chat nutzen.")
                    agent.toolbox.secure_provider = lambda name, args: secure_feature_tool(
                        self, name, args)
                    mode, structured, recheck, sandbox = "normal", False, False, False
                    visual_sources = False
                    agent._refresh_system()
                elif previous_secure:
                    from aquaticy.learning import Learning

                    agent.toolbox.secure_provider = None
                    agent.use_subagents = self.settings().max_subagents > 0
                    agent.learning = Learning(self.settings().data_dir)
                    agent._refresh_system()
                # 15.5.5: "schreib mir das auf WhatsApp" -- nur in den eigenen Chat.
                agent.toolbox.messenger_sender = (
                    (lambda messenger, text: messenger_to_owner(self, messenger, text))
                    if owner_messenger_ready(self) else None)
                previous_agent_limit = getattr(agent, "_agent_limit_override", None)
                alte_runde, davor = None, ""
                if nochmal == "letzte" and not secure:
                    alte_runde = self._alte_runde(agent, message)
                    if alte_runde is not None:  # Die Anhaenge stehen schon in der alten Frage.
                        attachments, davor = None, alte_runde[2]
                    emit("redo", {"ersetzt": alte_runde is not None})
                fertig = False
                try:
                    def melden(name: str, payload: dict[str, Any]) -> None:
                        if name == "ask":
                            with self._frage_lock:
                                self._frage_offen = True
                        emit(name, payload)

                    agent.on_event = melden
                    agent.toolbox.on_event = agent.on_event

                    agent.toolbox.on_settings_changed = self._settings_dirty
                    agent.toolbox.angehaengt = {}
                    agent.toolbox.bildvorlagen = []
                    agent.toolbox.medien_modell = medien_modell
                    agent.toolbox.medien_art = medien_art
                    agent.gesprochen = gesprochen
                    agent.set_ask_handler(self._ask_browser)
                    agent._agent_limit_override = agents
                    agent.stopp_vorab = lambda: self._stopp

                    plugin = None
                    plugin_prompt = ""
                    if not secure and message.startswith("/") and not message.startswith("/image"):
                        from aquaticy import plugins as plugin_mod

                        plugin = plugin_mod.match(message, self.settings(), self.ultra)
                    if plugin is not None:
                        mode = plugin.mode or mode
                        structured, recheck = False, False

                        visual_sources = False
                        if plugin.online is not None:
                            online = plugin.online
                        if plugin.sandbox is not None:
                            sandbox = plugin.sandbox
                        context = davor
                        if attachments:
                            context = self.attachments_text(
                                agent, attachments, emit,
                                workshop=self._workshop_wanted(agent, mode, sandbox))
                            if context:
                                from aquaticy.injection import wrap_attachment

                                context = wrap_attachment(context)
                        if context and getattr(agent, "toolbox", None) is not None:
                            agent.toolbox.untrusted_seen = True
                        auftrag = plugin.argument or plugin_mod.DEFAULT_QUESTIONS.get(
                            plugin.addon, "")
                        if not auftrag and not context:
                            raise plugin_mod.PluginError(plugin_mod.usage(plugin.addon))
                        plugin_prompt = plugin_mod.prompt(
                            plugin, "\n\n".join(t for t in (context, auftrag) if t),
                            self.settings(), self.ultra)

                        message = f"{context}\n\n{message}" if context else message
                    elif message.startswith("/image"):
                        message = self._image_question(agent, message)
                    elif attachments or davor:
                        context = davor
                        if attachments:
                            context = self.attachments_text(
                                agent, attachments, emit,
                                workshop=self._workshop_wanted(agent, mode, sandbox))
                            if context:
                                from aquaticy.injection import wrap_attachment

                                context = wrap_attachment(context)
                        message = f"{context}\n\n{message}" if context else message

                        if context and getattr(agent, "toolbox", None) is not None:
                            agent.toolbox.untrusted_seen = True
                    ask_options = {
                        "stream": True, "mode": mode, "structured": structured,
                        "recheck": recheck, "effort": effort, "online": online,
                        "sandbox": sandbox,
                    }

                    from aquaticy.agent import Agent as BuiltinAgent
                    if isinstance(agent, BuiltinAgent):
                        agent.answer_check_enabled = lambda: (
                            self.settings().legal_guard and self.settings().answer_check)
                        ask_options["fast"] = bool(fast)
                        ask_options["visual_sources"] = visual_sources
                        if plugin_prompt:
                            ask_options["plugin_prompt"] = plugin_prompt

                        with contextlib.suppress(Exception):
                            from aquaticy.uistate import UIState

                            zustand = UIState(self.settings().db_path).read()
                            agent.set_answer_language(str(zustand.get("lang", "de")))
                            # 19.1.3: Rueckfragen (Schild) -- Auftraege ohne Rueckfrage nur
                            # hier im Browser-Chat, nie im Secure-Pro-Chat.
                            immer = bool(nochmal) or gesprochen
                            agent.set_confirm_mode(
                                "nachfragen" if immer
                                else str(zustand.get("rueckfragen", "normal")),
                                auftrag_erlaubt=not secure and not immer, immer=immer)
                    ergebnis = agent.ask(message, **ask_options)
                    fertig = bool(getattr(ergebnis, "answer", "")) and not (
                        getattr(ergebnis, "error", "") or getattr(ergebnis, "stopped", False))
                    return ergebnis
                finally:
                    if alte_runde is not None:
                        self._runde_ersetzen(agent, alte_runde[0], alte_runde[1], fertig)
                        emit("redo", {"ersetzt": fertig, "fertig": True})
                    agent._agent_limit_override = previous_agent_limit
                    agent.stopp_vorab = None
                    agent.on_event = None
                    agent.toolbox.on_event = None
                    agent.toolbox.on_settings_changed = None
                    agent.toolbox.angehaengt = {}
                    agent.toolbox.bildvorlagen = []
                    agent.toolbox.medien_modell = agent.toolbox.medien_art = ""
                    agent.gesprochen = False
                    if self._reload_after:
                        self._reload_after = False
                        reload_after = True

        finally:
            if reload_after or self._reload_after:
                self._reload_after = False
                self.reload()

    def _alte_runde(self, agent: Any,
                    frage: str) -> tuple[HistoryEntry, list[Any], str] | None:
        """Die letzte Frage samt Antwort, schon aus dem Gespraech genommen (21.1.2).

        Dazu das Gespraech von eben und die Anhaenge, die vor der Frage standen. None: Es wird eine
        ganz normale neue Frage. So bei einer Antwort mit Bildern oder Dateien (die gingen sonst mit
        ihr verloren) und wenn *frage* nicht mehr die letzte ist, etwa wegen eines zweiten Fensters.
        """
        from aquaticy.dateien import ids_in
        from aquaticy.injection import bloecke
        from aquaticy.media import media_ids_in

        letzte = Cache(self.settings().db_path).recent_history(1, self.chat_id())
        nehmen = getattr(agent, "runde_zuruecknehmen", None)
        if not letzte or nehmen is None:
            return None
        gestellt, frage = letzte[0].question.strip(), frage.strip()
        if frage not in (gestellt, zeigen(gestellt)[0]):
            return None
        if ids_in(letzte[0].meta) or media_ids_in(letzte[0].meta):
            return None
        # Eine Datei aus dem Drive holt Aquaticy neu. Angehaengte hat der Browser nicht mehr.
        davor = "" if frage == gestellt else "\n\n".join(
            gestellt[a:b] for a, b in bloecke(gestellt)
            if gestellt.startswith("[Beginn Dateianhang", a))
        vorher = nehmen(gestellt)
        return None if vorher is None else (letzte[0], vorher, davor)

    def _runde_ersetzen(self, agent: Any, alte: HistoryEntry, vorher: list[Any],
                        fertig: bool) -> None:
        """Die neue Antwort ersetzt die alte erst, wenn sie da ist. Sonst bleibt alles, wie es
        war -- auch das, was vor dem Abbruch schon dastand, verschwindet dann.
        """
        cache = Cache(self.settings().db_path)
        with contextlib.suppress(OSError, sqlite3.Error):
            weg = [alte.id] if fertig else [
                e.id for e in cache.recent_history(2, alte.session_id) if e.id > alte.id]
            for nummer in weg:
                cache.delete_turn(alte.session_id, nummer)
        if not fertig:
            agent.messages[:] = vorher

    @staticmethod
    def _workshop_wanted(agent: Any, mode: str, sandbox: bool | None) -> bool:
        """Ob dieser Turn in der virtual machine landet -- vor `agent.ask`.

        Die Anhaenge werden verarbeitet, bevor der Agent den Modus dieses
        Turns kennt. Wer stattdessen `agent.workshop_on` fragt, bekommt den
        Stand der VORIGEN Frage -- und legt die Datei in die falsche Welt
        oder gar nicht ab.
        """
        from aquaticy.agent import clean_mode

        an = getattr(agent, "sandbox", False) if sandbox is None else bool(sandbox)
        welcher = clean_mode(mode) if mode else getattr(agent, "mode", "normal")
        return bool(an) and welcher == "code"

    def _ask_browser(self, question: str, options: list[str]) -> str:
        """Wartet auf die Antwort aus dem Browser.

        Das "ask"-Ereignis ist schon raus, wenn wir hier ankommen -- die
        Oberflaeche zeigt die Frage also bereits an. Bleibt die Antwort aus,
        geben wir auf: das Modell trifft dann eine Annahme und macht weiter.
        Aufgeraeumt wird zu Beginn der Anfrage, nicht hier -- sonst koennte
        eine sehr schnelle Antwort dem eigenen Aufraeumen zum Opfer fallen.
        """
        with self._frage_lock:
            self._frage_offen = True
        try:
            return self._answers.get(timeout=self.ANSWER_TIMEOUT)
        except queue.Empty:
            return ""
        finally:
            with self._frage_lock:
                self._frage_offen = False
                # 20.2.5: Ein Doppelklick oder eine Antwort genau im Moment des Zeitablaufs blieb
                # liegen und beantwortete die naechste Rueckfrage ("Darf ich die Tuer oeffnen?").
                self._drain_answers()

    def _drain_answers(self) -> None:
        """Antworten aus einer frueheren Runde wegwerfen."""
        while True:
            try:
                self._answers.get_nowait()
            except queue.Empty:
                return

    def btw(self, text: str) -> bool:
        """19.1.3: /btw -- ein Nachtrag fuer die laufende Aufgabe. False = es laeuft keine.

        Ohne die Sperre gelesen, wie stop(): Sie haelt gerade die laufende Aufgabe.
        """
        agent = self._agent
        nachtrag = getattr(agent, "nachtrag", None)
        if agent is None or not self.busy() or nachtrag is None:
            return False
        return bool(nachtrag(text))

    def answer(self, text: str) -> bool:
        """Nimmt die Antwort aus dem Browser entgegen. `False` = niemand wartet.

        Genau eine Antwort je offener Frage: die zweite (doppelt geklickt) oder eine
        nach dem Aufgeben kommt nicht in die Schlange und beantwortet nichts.
        """
        with self._frage_lock:
            if not self.busy() or not self._frage_offen:
                return False
            self._frage_offen = False
            self._answers.put(text)
        return True

    def attachments_text(
        self,
        agent: Any,
        attachments: list[dict[str, Any]],
        emit: Any,
        *,
        workshop: bool = False,
    ) -> str:
        """Macht aus hochgeladenen Dateien Text, den das Modell lesen kann.

        Bilder gehen ans Vision-Modell, PDFs durch pypdf, Textdateien direkt.
        Eine Datei, die nicht lesbar ist, beendet nicht die ganze Anfrage --
        sie wird benannt und uebersprungen, wie eine unlesbare Webseite auch.
        """
        from aquaticy import dateipruefung

        blocks: list[str] = []
        abgelegt: set[str] = set()
        if workshop:
            self._abbild_bereit(agent)
        for item in attachments[:MAX_UPLOADS]:
            if self._stopp:
                break
            if blocked_upload(str(item.get("name") or "")):
                blocks.append(f"[Anhang {safe_name(str(item.get('name') or 'datei'))}: "
                              "PHP- und JSP-Dateien werden nicht angenommen]")
                continue
            name = safe_name(str(item.get("name") or "datei"))
            try:
                data = base64.b64decode(str(item.get("data") or ""), validate=True)
            except (ValueError, binascii.Error):
                blocks.append(f"[Anhang {name}: konnte nicht gelesen werden]")
                continue
            if not data:
                blocks.append(f"[Anhang {name}: leer]")
                continue
            if len(data) > MAX_UPLOAD_BYTES:
                blocks.append(
                    f"[Anhang {name}: zu groß "
                    f"({len(data) // 1_000_000} MB, erlaubt sind "
                    f"{MAX_UPLOAD_BYTES // 1_000_000} MB)]"
                )
                continue
            # 21.2.0: mit dem Namen, wie er ankam -- safe_name nimmt Tricks heraus.
            urteil = dateipruefung.pruefen(str(item.get("name") or "datei"), data)
            if urteil.stufe == dateipruefung.GEFAHR:
                blocks.append(f"[Anhang {name}: nicht angenommen, Ai-guard hält die Datei für "
                              f"gefährlich. {urteil.de}]")
                continue
            emit("upload", {"name": name, "bytes": len(data)})
            self._fuer_drive(agent, name, data)
            block = self._one_attachment(agent, name, data)
            if urteil.stufe == dateipruefung.VORSICHT:
                block += f"\n[Ai-guard rät bei dieser Datei zur Vorsicht: {urteil.de}]"
            vorlagen = getattr(getattr(agent, "toolbox", None), "bildvorlagen", None)
            if isinstance(vorlagen, list) and looks_like_image(data):
                # 21.1.4: Vielleicht soll sich das Bild aendern, siehe bilder_chat.vorlagen.
                vorlagen.append((data, block.partition("Darauf ist zu sehen:\n")[2]))

            gelegt = self._into_workshop(name, data, abgelegt) if workshop else ""
            if gelegt:
                block += f"\n[Liegt in der virtual machine unter {gelegt}]"
            blocks.append(block)
        return "\n\n".join(blocks)

    def _abbild_bereit(self, agent: Any) -> None:
        """20.4.0: Anhaenge starten die virtual machine. Fehlen ihr Programme, kommen sie davor."""
        with contextlib.suppress(Exception):
            agent.toolbox._sandbox(SimpleNamespace(is_set=lambda: self._stopp))

    def _into_workshop(self, name: str, data: bytes, abgelegt: set[str] | None = None) -> str:
        """Legt einen Anhang in die virtual machine.

        Args:
            abgelegt: Die Namen dieser Nachricht. 20.2.5: Fotos vom iPhone heissen alle
                "image.jpg" -- das zweite ueberschrieb das erste. Jetzt heisst es "image-2.jpg".

        Returns: der Pfad drinnen, oder "" wenn das Hineinlegen nicht
        geklappt hat. Ein Fehlschlag hier darf die Anfrage nicht abbrechen:
        der Text der Datei steht ja trotzdem da.
        """
        from aquaticy.sandbox import MAX_FILE_BYTES

        if len(data) > MAX_FILE_BYTES:
            return ""

        schlicht = "".join(
            zeichen if zeichen.isascii() and (zeichen.isalnum() or zeichen in "-_.") else "_"
            for zeichen in name
        ).strip("._") or "datei"
        if abgelegt is not None:
            stamm, endung = Path(schlicht).stem, Path(schlicht).suffix
            nummer = 1
            while schlicht.lower() in abgelegt:
                nummer += 1
                schlicht = f"{stamm}-{nummer}{endung}"
            abgelegt.add(schlicht.lower())
        from aquaticy import metering
        from aquaticy import sandbox as werkstatt

        reservation = None
        try:
            reservation = metering.reserve_work(self.settings(), "datei")
            antwort = werkstatt.shared(self.settings()).put_bytes(f"eingang/{schlicht}", data)
            if isinstance(antwort, dict) and antwort.get("written"):
                reservation.settle_work(metering.work_cost("datei"))
                return str(antwort["written"])
        except metering.QuotaExceeded:
            return ""
        except Exception:
            logging.getLogger("aquaticy.web").warning(
                "Anhang nicht in die virtual machine gelegt", exc_info=True)
        finally:
            if reservation is not None:
                reservation.cancel()
        return ""

    def _fuer_drive(self, agent: Any, name: str, data: bytes) -> None:
        """20.4.0: "Speichere das in meinem Drive" braucht die Datei selbst, nicht nur den Text."""
        box = getattr(agent, "toolbox", None)
        if box is None or not self.settings().drive_key:
            return
        from aquaticy import drive

        if not drive.verbunden(self.settings()):
            return
        stamm, endung, nummer = Path(name).stem, Path(name).suffix, 1
        while name in box.angehaengt:  # Fotos vom iPhone heissen alle "image.jpg".
            nummer += 1
            name = f"{stamm}-{nummer}{endung}"
        box.angehaengt[name] = data

    def _one_attachment(self, agent: Any, name: str, data: bytes) -> str:
        """Liest eine einzelne Datei aus (aquaticy/anhang.py). Bilder sieht das Vision-Modell an."""
        def bild() -> str:
            try:
                path = self._store(name, data)
            except (OSError, ValueError) as exc:
                return f"[Bild {name}: nicht abgelegt – {exc}]"
            try:
                description = agent.describe_image(path)
            except Exception as exc:
                return f"[Bild {name}: konnte nicht angesehen werden – {exc}]"
            return f"[Bild {name}] Darauf ist zu sehen:\n{description}"

        limit = min(MAX_FILE_CHARS, agent.blob_limit()) if hasattr(agent, "blob_limit") else (
            MAX_FILE_CHARS
        )
        return datei_block(name, data, limit, bild)

    def _store(self, name: str, data: bytes) -> Path:
        """Legt eine hochgeladene Datei ab -- das Vision-Modell braucht einen Pfad."""
        from aquaticy.budget import forget

        folder = self.settings().data_dir / "uploads"
        folder.mkdir(parents=True, exist_ok=True)

        target = folder / f"{int(time.time() * 1000)}-{secrets.token_hex(8)}-{name}"

        from aquaticy.privacy import write_private

        write_private(target, data, self.settings().data_dir)
        forget(self.settings().data_dir)
        _prune_uploads(folder)
        return target

    def _image_question(self, agent: Any, line: str) -> str:
        """Macht aus `/image <pfad>` eine Frage, die das Bild beschreibt."""
        from aquaticy.cli import IMAGE_SUFFIXES

        argument = line[len("/image") :].strip()
        if not argument:
            raise ValueError("Nutzung: /image pfad/zum/bild.jpg (oder ein Ordner)")
        target = Path(argument)
        if self.account is not None:
            uploads = (self.settings().data_dir / "uploads").resolve()
            target = (uploads / target).resolve()
            if not target.is_relative_to(uploads):
                raise ValueError(
                    "Im Browser geht /image nur mit deinen eigenen hochgeladenen "
                    "Bildern – häng das Bild einfach an die Nachricht an."
                )
        else:
            target = target.expanduser()
        try:
            image = resolve_image(target)
        except FileNotFoundError as exc:
            if self.account is None:
                raise
            # 20.2.5: Der volle Pfad auf dem Server geht niemanden etwas an.
            raise FileNotFoundError(f"Nicht gefunden: {argument}") from exc
        if image.suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError(
                f"{image.name} ist kein Bild ({', '.join(IMAGE_SUFFIXES)})."
            )
        description = agent.describe_image(image)
        return (
            f"Auf dem Bild ({image.name}) ist Folgendes zu sehen:\n{description}\n\n"
            "Recherchiere dazu und sag mir, worum es sich handelt."
        )

    def command(self, line: str) -> dict[str, Any]:
        """Fuehrt einen Slash-Befehl aus -- dieselben wie im Terminal.

        `/image` gehoert nicht hierher: das recherchiert und laeuft deshalb
        ueber den normalen Chat-Weg mit Live-Anzeige.
        """
        from aquaticy.config import model_problem

        command, _, argument = line[1:].partition(" ")
        command = command.lower().strip()
        argument = argument.strip()
        en, sp = self.seite_englisch, self._sp

        with self._lock:
            if command == "help":
                return {"text": sp(HELP_MARKDOWN, HELP_MARKDOWN_EN) + self._plugin_help()}

            from aquaticy import plugins as plugin_mod

            plugin = plugin_mod.match(line, self.settings(), self.ultra)
            if plugin is not None:
                return {"text": plugin_mod.usage(plugin.addon, en)}

            frueher = plugin_mod.weggefallen(command, en)  # /bild, /wetter ... (bis 21.2.4)
            if frueher:
                return {"text": frueher}

            if command == "max":
                return {
                    "text": (
                        "**/max** uses the full team with the thinking depth **Extra High**: all "
                        "agents, the two strong ones and the four checkers.\n\n"
                        "Write your question after it:\n\n"
                        "`/max Which bike shops in Bremen repair cargo bikes?`\n\n"
                        "Without the command, the master decides how many agents the question "
                        "needs."
                    ) if en else (
                        "**/max** stellt mit der Denktiefe **Extra High** die volle Mannschaft auf"
                        ": alle Agenten, die beiden starken dazu und die vier Prüfer.\n\n"
                        "Schreib die Frage dahinter:\n\n"
                        "`/max Welche Fahrradläden in Bremen reparieren Lastenräder?`\n\n"
                        "Ohne den Befehl entscheidet der Master selbst, wie viele "
                        "Agenten die Frage braucht."
                    )
                }

            if command == "location":
                self.agent().set_location(argument)
                return {
                    "text": sp("Ortsfilter: ", "Place filter: ") + f"**{argument}**" if argument
                    else sp("Ortsfilter aufgehoben.", "Place filter removed."),
                    "reload": True,
                }

            if command == "model":
                settings = self.settings()
                if not argument:
                    return {"text": sp("Aktuelles Modell: ", "Current model: ")
                            + f"**{settings.model}**"}
                problem = model_problem(argument, settings.route(argument)[0], en)
                if problem:
                    return {"text": f"{problem}\n\n" + sp(f"Weiter mit `{settings.model}`.",
                                                        f"Still using `{settings.model}`.")}
                self.agent().set_model(argument)
                return {"text": sp("Modell: ", "Model: ") + f"**{argument}**", "reload": True}

            if command in ("compact", "kompakt"):
                # 19.1.3: Chat zusammenfassen -- danach geht derselbe Chat weiter.
                kompakt = getattr(self.agent(), "kompaktieren", None)
                if kompakt is None or not kompakt(erzwingen=True):
                    return {"text": sp(
                        "Noch nichts zum Zusammenfassen: Der Chat ist kurz genug, oder das "
                        "Modell kann gerade nicht zusammenfassen.",
                        "Nothing to summarize yet: The chat is short enough, or the model can't "
                        "summarize right now.")}
                return {"text": sp(
                    "Ältere Nachrichten sind zusammengefasst. Du schreibst im selben Chat weiter.",
                    "Older messages are summarized. You keep writing in the same chat.")}

            if command == "clear":
                if self._agent is not None:
                    self._agent.clear()
                self._forget_runs()
                return {"text": sp("Verlauf verworfen.", "Conversation discarded."),
                        "clear": True}

            if command == "memory":
                return {"text": self._memory_overview()}

            if command == "forget":
                return {"text": self._forget()}

            if command == "uploads":
                return {"text": self._uploads(argument)}

            if command == "notes":
                return {"text": self._notes(argument)}

            if command == "history":
                entries = self._cache().recent_history(limit=15)
                if not entries:
                    return {"text": sp("Noch keine Recherchen im Verlauf.",
                                       "No research in the history yet.")}
                lines = "\n".join(f"- {zeigen(entry.question)[0]}" for entry in entries)
                return {"text": f"### {sp('Früher gefragt', 'Asked before')}\n{lines}"}

            if command == "export":
                return self._export(argument or "html")

            if command in ("quit", "exit", "q"):
                return {"text": sp("Im Browser reicht es, das Fenster zu schließen.",
                                   "In the browser, just close the window.")}

        return {"text": sp(f"Unbekannter Befehl `/{command}` — `/help` zeigt alle.",
                           f"Unknown command `/{command}` — `/help` shows them all.")}

    @property
    def seite_englisch(self) -> bool:
        """Steht die Oberflaeche dieses Kontos auf Englisch?"""
        from aquaticy.uistate import UIState

        with contextlib.suppress(Exception):
            return str(UIState(self.settings().db_path).read().get("lang")) == "en"
        return False

    def _sp(self, de: str, en: str) -> str:
        """Der Text in der Sprache der Oberflaeche, wie ``sp`` in webui.html (21.1.2)."""
        return en if self.seite_englisch else de

    def _plugin_help(self) -> str:
        """Die eingeschalteten Plugins dieses Kontos fuer ``/help``."""
        from aquaticy import plugins as plugin_mod

        try:
            liste = plugin_mod.commands(self.settings(), self.ultra)
        except Exception:
            return ""
        en = self.seite_englisch
        if not liste:
            return ("\n\n### Plugins\nNone turned on yet — under **Add-ons** you find, for "
                    "example, Code-Review and Security-Review." if en else
                    "\n\n### Plugins\nNoch keins eingeschaltet — unter **Add-ons** gibt "
                    "es zum Beispiel Code-Review und Security-Review.")
        zeilen = "\n".join(f"- `/{e['name']}` — {e['label']}" for e in liste)
        return f"\n\n### {'Your plugins' if en else 'Deine Plugins'}\n{zeilen}"

    def _notes(self, argument: str) -> str:
        """``/notes`` zeigt den Merkzettel, ``/notes delete 3`` und ``/notes clear`` raeumen auf.

        Bis 9.5.15 ging Loeschen nur in der Kommandozeile -- im Browser stand
        eine Notiz fuer immer im Systemtext jeder Frage.
        """
        cache, en, sp = self._cache(), self.seite_englisch, self._sp
        wort, _, rest = argument.partition(" ")
        wort = wort.lower()
        if wort in ("clear", "leeren", "alle"):
            weg = notizen(cache.clear_notes(), en)
            return sp(f"{weg} gelöscht. Der Merkzettel ist leer.",
                      f"{weg} deleted. The notepad is empty.")
        if wort in ("delete", "del", "löschen", "loeschen", "weg"):
            nummer = rest.strip().lstrip("#")
            # 18.2.2: isascii -- "²" oder "٣" gelten als Ziffer, int() wirft dort ValueError.
            if not (nummer.isascii() and nummer.isdigit() and len(nummer) < 19):
                return sp("Welche Notiz? Zum Beispiel `/notes delete 3` – die Nummer steht "
                          "bei `/notes`.",
                          "Which note? For example `/notes delete 3` – `/notes` shows the number.")
            return (sp(f"Notiz {nummer} gelöscht.", f"Note {nummer} deleted.")
                    if cache.delete_note(int(nummer)) else
                    sp(f"Eine Notiz mit der Nummer {nummer} gibt es nicht.",
                       f"There is no note with the number {nummer}."))
        notes = cache.list_notes()
        if not notes:
            return sp("Der Merkzettel ist leer. Sag im Chat einfach *merk dir …*",
                      "The notepad is empty. Just say *remember …* in the chat.")
        lines = "\n".join(f"- **{note.id}** · {note.text}" for note in notes)
        return sp(f"### Merkzettel\n{lines}\n\nLöschen: `/notes delete <Nummer>` · "
                  "alles: `/notes clear`",
                  f"### Notepad\n{lines}\n\nDelete: `/notes delete <number>` · "
                  "all: `/notes clear`")

    def memory(self) -> Any:
        """Den Langzeitspeicher oeffnen.

        Nicht `_store` nennen: so heisst schon die Ablage fuer hochgeladene
        Dateien, und die haette diese Methode ueberschrieben.
        """
        from aquaticy.memory import Memory

        settings = self.settings()
        return Memory(settings.db_path, settings.data_dir, settings.memory_key)

    def _memory_overview(self) -> str:
        """Was liegt im Speicher, und wie voll ist er?"""
        from aquaticy.memory import human_size

        settings, en, sp = self.settings(), self.seite_englisch, self._sp
        if not settings.memory_enabled:
            return sp("Der Speicher ist ausgeschaltet. Unter **Einstellungen → Speicher** "
                      "lässt er sich wieder einschalten.",
                      "The memory is off. You can turn it back on under **Settings → Memory**.")
        store = self.memory()
        usage = store.usage()
        entries = store.all_entries(limit=30)
        dateien = human_size(int(usage["uploads"]))
        head = (
            f"### Memory\n{notizen(int(usage['entries']), en)} · {usage['used_mb']} of "
            f"{usage['limit_mb']} MB used ({usage['percent']}%), including "
            f"{dateien.replace(',', '.')} of files."
        ) if en else (
            f"### Speicher\n{notizen(int(usage['entries']))} · "
            f"{komma(usage['used_mb'])} von {komma(usage['limit_mb'])} MB belegt "
            f"({komma(usage['percent'])} %), davon {dateien} Dateien."
        )
        if not entries:
            return f"{head}\n\n" + sp("Noch nichts abgelegt.", "Nothing stored yet.")
        lines = "\n".join(
            f"- **{entry.topic or sp('Notiz', 'Note')}** — {entry.text}" for entry in entries
        )
        mehr = int(usage["entries"]) - len(entries)
        if mehr > 0:  # 20.2.5: vorher sah die gekuerzte Liste vollstaendig aus
            lines += sp(f"\n\nDazu {notizen(mehr)}, die älter sind. Alle stehen unter "
                        "**Einstellungen → Speicher**.",
                        f"\n\nPlus {notizen(mehr, True)} that are older. You find them all under "
                        "**Settings → Memory**.")
        return f"{head}\n\n{lines}"

    def _forget(self) -> str:
        """Den Speicher leeren."""
        if not self.settings().memory_enabled:
            return self._sp("Der Speicher ist ausgeschaltet – da ist nichts zu löschen.",
                            "The memory is off – there is nothing to delete.")
        count = self.memory().clear()
        with contextlib.suppress(Exception):  # 16.0.0: auch die Zaehler fuer Sprache und Ort
            from aquaticy import autoort

            autoort.vergessen(self.settings().data_dir)
        if not count:
            return self._sp("Der Speicher war schon leer.", "The memory was already empty.")
        return self._sp(
            f"{notizen(count)} gelöscht. Hochgeladene Dateien bleiben – `/uploads clear`.",
            f"{notizen(count, True)} deleted. Uploaded files stay – `/uploads clear`.")

    def _uploads(self, argument: str) -> str:
        """Hochgeladenes zeigen oder loeschen."""
        from aquaticy.memory import human_size

        store, sp = self.memory(), self._sp
        nichts = sp("Es liegt nichts Hochgeladenes herum.", "There are no uploaded files.")

        def groesse(bytes_: int) -> str:
            text = human_size(bytes_)
            return sp(text, text.replace(",", "."))

        def dateien(anzahl: int) -> str:
            return sp(f"{anzahl} {'Datei' if anzahl == 1 else 'Dateien'}",
                      f"{anzahl} {'file' if anzahl == 1 else 'files'}")

        if argument.strip().lower() in ("clear", "loeschen", "löschen", "weg"):
            count, freed = store.clear_uploads()
            if not count:
                return nichts
            return sp(f"{dateien(count)} gelöscht, {groesse(freed)} wieder frei.",
                      f"{dateien(count)} deleted, {groesse(freed)} free again.")

        folder = self.settings().data_dir / "uploads"
        files = sorted(folder.iterdir()) if folder.is_dir() else []
        files = [item for item in files if item.is_file()]
        if not files:
            return nichts
        # Abgelegt wird "<Zeit>-<Zufall>-<Name>". 20.2.5: hier stand die Zufallskennung mit da.
        lines = "\n".join(
            f"- {_UPLOAD_KENNUNG.sub('', item.name)} ({groesse(item.stat().st_size)})"
            for item in files[-30:]
        )
        total = groesse(sum(item.stat().st_size for item in files))
        return sp(f"### Hochgeladen\n{dateien(len(files))}, zusammen {total}.\n\n{lines}"
                  "\n\nAlles löschen: `/uploads clear`",
                  f"### Uploaded\n{dateien(len(files))}, {total} in total.\n\n{lines}"
                  "\n\nDelete everything: `/uploads clear`")

    def _cache(self) -> Cache:
        settings = self.settings()
        return Cache(settings.db_path, settings.cache_ttl_hours)

    def _export(self, fmt: str) -> dict[str, Any]:
        """Exportiert die letzten Recherchen -- wie `aquaticy export`.

        Die Datei geht als Download an den Browser. Bis 9.5.12 landete sie im
        Arbeitsordner des Servers: wer von einem anderen Geraet kam, bekam
        nur einen Pfad, mit dem er nichts anfangen konnte -- und jedes Konto
        konnte dort beliebig viele Dateien anlegen. Nur ohne Konten (lokal,
        ein Nutzer) bleibt zusaetzlich eine Kopie in ``./exports`` liegen,
        wie im Terminal.
        """
        import tempfile

        from aquaticy.export import Turn, export, write_copy
        from aquaticy.models import Product

        current = str(getattr(self._agent, "session_id", "") or "")
        cache = self._cache()
        entries = cache.recent_history(limit=5, session_id=current or None)
        previous_research = bool(current and not entries)
        if previous_research:
            entries = cache.recent_history(limit=5)
        sp = self._sp
        if not entries:
            return {"text": sp("Noch nichts zu exportieren — stell erst eine Frage.",
                               "Nothing to export yet — ask a question first.")}
        from aquaticy.export import FORMATS

        if fmt.lower().lstrip(".") not in FORMATS:
            return {"text": sp(f"Unbekanntes Format '{fmt}'. Möglich: {', '.join(FORMATS)}",
                               f"Unknown format '{fmt}'. Possible: {', '.join(FORMATS)}")}
        turns = []
        for entry in entries:
            products = []
            raw_products = entry.meta.get("products")
            for product in raw_products if isinstance(raw_products, list) else []:
                if isinstance(product, dict):
                    with contextlib.suppress(ValueError, TypeError):
                        products.append(Product(**product))
            turns.append(Turn(
                question=entry.question,
                answer=entry.answer,
                sources=entry.meta.get("sources", []),
                searches=entry.meta.get("searches", []),
                skipped=entry.meta.get("skipped", {}),
                products=products,
            ))
        try:
            with tempfile.TemporaryDirectory(prefix="aquaticy-export-") as ordner:
                path = export(turns, fmt, directory=Path(ordner))
                inhalt = path.read_text(encoding="utf-8")
                name = path.name
        except ValueError as exc:
            return {"text": str(exc)}
        except OSError as exc:
            return {"text": sp("Der Export ist fehlgeschlagen: ", "The export failed: ")
                    + type(exc).__name__}
        mime = {
            "html": "text/html;charset=utf-8",
            "md": "text/markdown;charset=utf-8",
            "csv": "text/csv;charset=utf-8",
        }[path.suffix.lstrip(".")]
        text = sp(f"Export fertig: **{name}** — der Download startet.",
                  f"Export ready: **{name}** — the download is starting.")
        if previous_research:
            text += sp("\n\nDieser Chat ist noch leer. Der Export enthält die letzten "
                       "gespeicherten Recherchen aus deinem Konto.",
                       "\n\nThis chat is still empty. The export contains the latest saved "
                       "research from your account.")
        if self.account is None:
            with contextlib.suppress(OSError):
                ziel = write_copy(inhalt, Path.cwd() / name)
                text += "\n\n" + sp(f"Eine Kopie liegt in `{ziel}`.",
                                    f"There is a copy in `{ziel}`.")
        return {"text": text, "download": {"name": name, "mime": mime, "content": inhalt}}


def resolve_image(target: Path) -> Path:
    """Datei oder Ordner zu genau einem Bild aufloesen.

    Im Terminal fragt aquaticy bei mehreren Bildern nach; hier nimmt er das
    neueste und sagt es dazu -- eine Rueckfrage mitten im Stream waere
    umstaendlicher als ein zweiter `/image`-Aufruf mit genauem Pfad.
    """
    from aquaticy.cli import IMAGE_SUFFIXES, _images_in

    if target.is_file():
        return target
    if target.is_dir():
        images = _images_in(target)
        if not images:
            raise FileNotFoundError(
                f"Keine Bilder in {target}. Gesucht wurde nach: {', '.join(IMAGE_SUFFIXES)}"
            )
        return images[0]
    raise FileNotFoundError(f"Nicht gefunden: {target}")


_UPLOAD_KENNUNG = re.compile(r"^\d+-(?:[0-9a-f]{16}-)?")

DEFAULT_SESSION = ChatSession()
_REQUEST = threading.local()


#: 17.1.1: So sieht die Kennung eines Chats aus (agent.new_session_id: Sekunden-Bindestrich-8 hex).
CHAT_KENNUNG = re.compile(r"\d{9,12}-[0-9a-f]{8}")


class SessionRegistry:
    """Eine unabhaengige ChatSession je Konto."""

    def __init__(self) -> None:
        self._sessions: dict[str, ChatSession] = {}
        self._lock = threading.Lock()

    def get(self, account: Account) -> ChatSession:
        with self._lock:
            session = self._sessions.get(account.id)
            if session is None:
                if AUTH is None:  # pragma: no cover
                    return DEFAULT_SESSION
                session = ChatSession(account, AUTH.profile_dir(account.id))
                self._sessions[account.id] = session
            return session

    def drop(self, account_id: str) -> ChatSession | None:
        """Vergisst die Sitzung eines Kontos (Daten oder Konto geloescht, 9.5.32)."""
        with self._lock:
            return self._sessions.pop(str(account_id), None)


SESSIONS = SessionRegistry()

USER_COWORKERS: dict[str, Any] = {}

USER_BRIDGES: dict[str, Any] = {}

BRIDGE_RUNNER: Any = None
#: Die direkten Kopplungen (ohne virtual machine) je Konto und ohne Konto (12.7.8 Terra).
USER_NATIVE: dict[str, Any] = {}
NATIVE_HUB: Any = None


_SCHEDULER_LOCK = threading.Lock()


class SessionProxy:
    """Haelt den bestehenden Code lesbar und waehlt pro Anfrage das Konto."""

    @staticmethod
    def current() -> ChatSession:
        return getattr(_REQUEST, "session", DEFAULT_SESSION)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.current(), name)


SESSION = SessionProxy()


def lauf_lebt(run_id: str) -> bool:
    """17.3.1: Laeuft dieser Lauf noch irgendwo in den Chats des aktuellen Kontos?"""
    sitzung = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
    buecher = [RUNS] + [chat.runs for chat in sitzung.chat_sessions()]
    return any((lauf := buch.get(run_id)) is not None and not lauf.done for buch in buecher)


def current_runs() -> RunBook:
    session = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
    return session.runs if session.account is not None or session._owner._chat_sessions else RUNS


def btw_als_neue_nachricht(konto: Any, session: Any, text: str) -> bool:
    """19.2.4: Muss dieser /btw als neue Nachricht kommen statt in die laufende Aufgabe?

    Sicherheitsthemen im Code-Modus mit virtual machine wechselt /api/chat ohne Ultra in den
    Normal-Modus. Ein Nachtrag kam bisher daran vorbei. Jetzt geht er nicht in die laufende
    Aufgabe -- die Oberflaeche schickt ihn danach als neue Nachricht, und die geht durch
    dieselbe Pruefung.
    """
    if konto is None or getattr(konto, "ultra", False):
        return False
    if not getattr(getattr(session, "_agent", None), "workshop_on", False):
        return False
    from aquaticy.aiguard import security_topic

    return security_topic(text)


def previous_user_message(session: Any) -> str:
    """Die letzte Frage des Nutzers im laufenden Chat -- "" wenn keine.

    Fuer Ai-guard (9.5.28): ein Zitat in der Nachricht davor und der Auftrag
    in dieser gehoeren zusammen.
    """
    from aquaticy.agent import own_words

    agent = getattr(session, "_agent", None)
    for eintrag in reversed(list(getattr(agent, "messages", None) or [])):
        if isinstance(eintrag, dict) and eintrag.get("role") == "user":
            if not isinstance(eintrag.get("content"), str):
                return ""

            inhalt = own_words(eintrag.get("content"))
            if inhalt:
                return inhalt[:2000]
    return ""


def coworker_abuse(account: Any, kollege: Any, payload: dict[str, Any]) -> None:
    """Missbrauch in einem Coworker -> Ai-guard, wie bei Auftraegen (11.0.0 Luna)."""
    if AIGUARD is None or account is None:
        return
    AIGUARD.record_incident(
        str(account.id), str(payload.get("art") or ""), payload.get("schwere") or 0,
        chat=f"coworker:{getattr(kollege, 'id', '')}", detail=str(payload.get("art") or ""),
        enforce=not getattr(account, "ultra", False), text=str(getattr(kollege, "goal", "")))


def _plan_of(konto_id: str, fallback: Any) -> str:
    """Die Stufe, wie sie JETZT ist -- ein herabgestuftes Konto laesst Coworker ruhen."""
    if AUTH is not None:
        with contextlib.suppress(Exception):
            frisch = AUTH.account(konto_id)
            return frisch.plan if frisch is not None else ""
    return str(getattr(fallback, "plan", "") or "")


def start_user_scheduler(account: Account) -> None:
    """Startet genau einen Coworker-Taktgeber fuer alle Aufgaben des Kontos."""
    from aquaticy import coworker as coworker_mod

    with _SCHEDULER_LOCK:
        konto_id = account.id

        def ruht() -> bool:
            return (AIGUARD is not None
                    and AIGUARD.is_banned(user_id=konto_id) is not None) or (
                CLUSTER is not None and not CLUSTER.is_home(konto_id))

        if account.id not in USER_COWORKERS:
            kollegen = coworker_mod.Scheduler(
                SESSIONS.get(account).settings,
                plan=lambda: _plan_of(konto_id, account),
                paused=ruht,
                on_abuse=lambda kollege, payload: coworker_abuse(account, kollege, payload),
            )
            kollegen.start()
            USER_COWORKERS[account.id] = kollegen
    start_user_bridge(account)


def bridge_abuse(account: Any, payload: dict[str, Any]) -> None:
    """Missbrauch in der Messenger-Bruecke -> Ai-guard, wie bei Auftraegen (12.6.6 Luna).

    Die Bruecke meldet nur, was der Besitzer oder eine seiner Nummern geschrieben hat.
    """
    if AIGUARD is None or account is None:
        return
    AIGUARD.record_incident(
        str(account.id), str(payload.get("art") or ""), payload.get("schwere") or 0,
        chat="messenger", detail=str(payload.get("art") or ""),
        enforce=not getattr(account, "ultra", False), text="")


def _build_bridge_runner(get_session: Callable[[], Any], account: Any) -> Any:
    """Der Hintergrundlauf der Messenger-Bruecke fuer ein Konto (oder den eigenen Rechner)."""
    from aquaticy import bridge as bridge_mod
    from aquaticy import sandbox as werkstatt
    from aquaticy.desktop import Desktop

    def einstellungen() -> Settings:
        return get_session().settings()

    def ruht() -> bool:
        if account is not None:
            if _plan_of(account.id, account) != "ultra":
                return True
            if AIGUARD is not None and AIGUARD.is_banned(user_id=account.id) is not None:
                return True
            if CLUSTER is not None and not CLUSTER.is_home(account.id):
                return True
        session = get_session()
        owner = getattr(session, "_owner", session)
        return bool(workshop_busy(session)
                    or getattr(owner, "_qr_login", ("", "", 0.0))[2] > time.monotonic())

    def treiber(messenger: str) -> Any:
        settings = einstellungen()
        return bridge_mod.VisionDriver(Desktop(werkstatt.shared(settings), settings), messenger)

    antworter = bridge_mod.AgentAnswerer(
        einstellungen, on_abuse=lambda payload: bridge_abuse(account, payload),
        session_command=_messenger_session_command(get_session))
    runner = bridge_mod.Runner(
        bridge_mod.Bridge(einstellungen, treiber, antworter, paused=ruht), einstellungen)
    runner.answerer = antworter  # type: ignore[attr-defined]
    return runner


def _messenger_session_command(get_session: Callable[[], Any]) -> Callable[[str, str], str]:
    """/memory, /notes, /history, /uploads, /forget aus dem eigenen Messenger-Chat des Besitzers.

    Die Bruecke erlaubt das nur dort (bridge.OWN_CHAT_COMMANDS); hier ist es zusaetzlich auf
    genau diese Befehle begrenzt.
    """
    from aquaticy import bridge as bridge_mod

    def ausfuehren(name: str, argument: str) -> str:
        if name not in bridge_mod.OWN_CHAT_COMMANDS:
            raise ValueError("Dieser Befehl geht hier nicht.")
        ergebnis = get_session().command(f"/{name} {argument}".strip())
        return str(ergebnis.get("text") or "")

    return ausfuehren


_SECURE_ORDER = re.compile(r"^\s*(?:/secure-?pro|secure[ -]?pro)\b[\s:,.-]*(.*)$", re.I | re.S)
_COWORKER_ORDER = re.compile(
    r"^\s*(?:/coworker|coworker)\s+(?:([^:\n]{1,40}?)\s*:\s*(.+)|([^\s:,]{1,40})[\s,.-]+(.+))$",
    re.I | re.S)


def _messenger_orders(get_session: Callable[[], Any], account: Any
                      ) -> Callable[[str], str | None]:
    """Auftraege aus dem eigenen Messenger-Chat an Secure Pro und Coworker (14.4.4).

    "Secure Pro prüfen" oder "Coworker Ava: Schau nach neuen Mails". Nur im eigenen Chat des
    Besitzers (aquaticy/bridge_native.py), nur mit dem Schalter beim Coworker bzw. bei Secure
    Pro. Die Antwort beginnt mit "[Aquaticy Secure Pro]" oder "[Aquaticy Coworker Ava]" und
    nennt den Auftrag. Alles andere geht wie gewohnt an Aquaticy.
    """
    def antworten(auftrag: str) -> str | None:
        text = str(auftrag or "").strip()
        ausdruecklich = text.startswith("/")
        treffer = _SECURE_ORDER.match(text)
        if treffer:
            befehl = treffer.group(1).strip()
            # "Secure Pro, was ist ARP-Spoofing?" ist eine Frage, kein Befehl.
            if ausdruecklich or _secure_command(befehl):
                return secure_messenger_order(get_session(), befehl, text)
            return None
        treffer = _COWORKER_ORDER.match(text)
        if treffer:
            name = (treffer.group(1) or treffer.group(3) or "").strip()
            inhalt = (treffer.group(2) or treffer.group(4) or "").strip()
            if not ausdruecklich and treffer.group(1) is None:
                # "Coworker sind toll" -- nur ein Auftrag, wenn es den Coworker gibt.
                from aquaticy import coworker as coworker_mod

                sitzung = get_session()
                try:
                    if coworker_mod.CoworkerStore(sitzung.settings().db_path).by_name(name) is None:
                        return None
                except coworker_mod.CoworkerError as exc:
                    return _order_reply("[Aquaticy]", text, str(exc))
            return coworker_messenger_order(get_session(), account, name, inhalt, text)
        return None

    return antworten


_SECURE_COMMANDS = ("prüf", "pruef", "check", "scan", "tipp", "tip", "wichtig", "befund",
                    "finding", "gerät", "geraet", "device", "aufgabe", "task", "status", "stand",
                    "hilfe", "help")


def _secure_command(befehl: str) -> bool:
    klein = befehl.casefold().strip(" .!?")
    return not klein or klein.startswith(_SECURE_COMMANDS)


def _order_reply(kennung: str, auftrag: str, text: str) -> str:
    from aquaticy import bridge as bridge_mod
    from aquaticy.desktop import payment_data

    auftrag = " ".join(auftrag.split())
    auftrag = auftrag if len(auftrag) <= 300 else auftrag[:299] + "…"
    antwort = bridge_mod.to_chat_text(f"Auftrag: {auftrag}\n{text}", wide=True, limit=3000,
                                      signature=kennung)
    if payment_data(antwort):
        return bridge_mod.to_chat_text("Darin stehen Zahlungsdaten. Die sende ich nicht.")
    return antwort


def secure_messenger_order(session: Any, befehl: str, auftrag: str) -> str:
    """Secure Pro per WhatsApp/Signal: Status, Prüfen, Wichtig, Tipps, Geräte, Aufgabe."""
    from aquaticy import secure_pro

    kennung = secure_pro.SIGNATURE
    if not host_feature_owner(session):
        return _order_reply(kennung, auftrag, "Secure Pro gibt es nur für den Besitzer.")
    directory = get_settings().data_dir
    config = secure_pro.read(directory)
    if config.get("enabled") is not True:
        return _order_reply(kennung, auftrag, "Secure Pro ist aus. Gib dein Netz in den "
                            "Einstellungen frei.")
    if not secure_pro.options(config)["messenger"]:
        return _order_reply(kennung, auftrag, "Aufträge per WhatsApp/Signal sind für Secure "
                            "Pro aus. Schalte sie unter Einstellungen → Zuhause & Netz → "
                            "Secure Pro ein.")
    klein = befehl.casefold().strip(" .!?")  # 20.2.5: "Status?" war "Das kenne ich nicht."
    stand = feature_view(session)
    if klein.startswith(("prüf", "pruef", "check", "scan")):
        if SECURE_WATCHER is None:
            antwort = "Der Prüfungsdienst läuft gerade nicht."
        elif SECURE_WATCHER.request():
            antwort = "Prüfung gestartet. Wichtiges melde ich hier."
        else:
            antwort = "Warte vor einer weiteren Prüfung mindestens eine Minute."
    elif klein.startswith(("tipp", "tip")):
        antwort = "\n".join(f"• {t}" for t in stand.get("tips", [])[:8]) or "Keine Tipps."
    elif klein.startswith(("wichtig", "befund", "finding")):
        liste = stand.get("important", [])[:8] or stand.get("findings", [])[:8]
        antwort = "\n".join(f"• {t}" for t in liste) or "Keine Befunde."
    elif klein.startswith(("gerät", "geraet", "device")):
        geraete = stand.get("devices", [])
        aktiv = [d for d in geraete if d.get("active")]
        zeilen = [f"• {d['address']}" + (f" {d['name']}" if d.get("name") else "")
                  + (f" ({d['vendor']})" if d.get("vendor") else "") for d in aktiv[:15]]
        antwort = f"{len(aktiv)} Geräte antworten.\n" + "\n".join(zeilen)
    elif klein.startswith(("aufgabe", "task")):
        _, _, rest = befehl.partition(":")
        try:
            neu = secure_pro.add_task(directory, (rest or befehl.split(None, 1)[-1]).strip())
            antwort = f"Aufgabe gespeichert: {neu['label']}"
        except ValueError as exc:
            antwort = str(exc)
    elif not klein or klein.startswith(("status", "stand")):
        antwort = ("Secure Pro ist an." + (" Die Prüfung läuft." if stand.get("scanning")
                                           else ""))
        if stand.get("score") is not None:
            antwort += f"\nSicherheitswert: {stand['score']}/100 ({stand.get('grade', '')})"
        if stand.get("checked"):
            antwort += "\nLetzte Prüfung: " + zeit.text(stand["checked"])
        wichtig = stand.get("important", [])
        antwort += (f"\nWichtig: {len(wichtig)}\n" + "\n".join(f"• {t}" for t in wichtig[:5])
                    if wichtig else "\nNichts Wichtiges.")
    else:
        antwort = (("" if klein.startswith(("hilfe", "help")) else "Das kenne ich nicht. ")
                   + "Schreib: Secure Pro Status, Prüfen, Wichtig, Tipps, Geräte oder "
                     "Aufgabe: Melde neue Geräte.")
    return _order_reply(kennung, auftrag, antwort)


def coworker_messenger_order(session: Any, account: Any, name: str, inhalt: str,
                             auftrag: str) -> str:
    """Ein Auftrag an einen Coworker per WhatsApp/Signal -- wie eine Nachricht in der App."""
    from aquaticy import coworker as coworker_mod

    store = coworker_mod.CoworkerStore(session.settings().db_path)
    try:
        kollege = store.by_name(name)
    except coworker_mod.CoworkerError as exc:
        return _order_reply("[Aquaticy]", auftrag, str(exc))
    if kollege is None:
        return _order_reply("[Aquaticy]", auftrag, f"Einen Coworker „{name[:40]}“ gibt es "
                            "nicht.")
    kennung = f"[Aquaticy Coworker {kollege.name.replace(']', '')[:40]}]"
    if not kollege.messenger_orders:
        return _order_reply(kennung, auftrag, f"{kollege.name} nimmt keine Aufträge per "
                            "WhatsApp/Signal an. Schalte das im Coworker-Fenster ein.")
    if AIGUARD is not None and account is not None and AIGUARD.is_banned(
            user_id=account.id) is not None:
        return _order_reply(kennung, auftrag, "Während einer Sperre arbeiten keine Coworker.")
    text = coworker_mod._clean_text(inhalt, coworker_mod.MAX_MESSAGE)
    if not text:
        return _order_reply(kennung, auftrag, "Schreib nach dem Namen, was zu tun ist.")
    nein = _coworker_insult(account, text, f"coworker:{kollege.id}", session)
    if nein:
        return _order_reply(kennung, auftrag, nein)
    store.add_log(kollege.id, "nachricht", text)
    takt = _coworker_scheduler(session)
    if takt is not None:
        takt.wake()
    return _order_reply(kennung, auftrag, (
        f"Angenommen. {kollege.name} meldet sich hier, wenn es Neues gibt."
        if kollege.enabled else
        f"{kollege.name} ist pausiert und liest es, sobald es weitergeht."))


def _native_paused(account: Any) -> bool:
    """Ruht die direkte Bruecke? Stufe, Ai-guard-Sperre und Verbund wie bei der anderen."""
    if account is None:
        return False
    if _plan_of(account.id, account) != "ultra":
        return True
    if AIGUARD is not None and AIGUARD.is_banned(user_id=account.id) is not None:
        return True
    return CLUSTER is not None and not CLUSTER.is_home(account.id)


def owner_messenger_ready(session: Any) -> bool:
    """Hat dieses Konto WhatsApp oder Signal direkt gekoppelt (und darf es nutzen)?"""
    konto = getattr(session, "account", None)
    if not getattr(session, "ultra", False) or _native_paused(konto):
        return False
    try:
        return bool(_native_hub(session).owner_channels())
    except Exception:
        return False


def messenger_to_owner(session: Any, messenger: str, text: str) -> dict[str, Any]:
    """Schickt dem Konto eine Nachricht in den eigenen Messenger-Chat (15.5.5)."""
    from aquaticy.messenger_native import NAMES

    if not owner_messenger_ready(session):
        return {"error": "WhatsApp oder Signal ist nicht gekoppelt."}
    hub = _native_hub(session)
    wege = hub.owner_channels()
    ziel = messenger or (wege[0] if wege else "")
    if ziel not in wege:
        return {"error": f"{NAMES.get(ziel, ziel) or 'Dieser Messenger'} ist nicht gekoppelt. "
                         f"Gekoppelt: {', '.join(NAMES.get(w, w) for w in wege) or 'keiner'}."}
    stand = hub.message_owner(ziel, text)
    if not stand:
        return {"error": "Die Nachricht ließ sich gerade nicht senden. Versuch es gleich noch "
                         "einmal."}
    return {"sent": stand == "gesendet", "queued": stand == "wartet", "messenger": ziel,
            "note": ("Gesendet." if stand == "gesendet" else
                     "Die Verbindung wird aufgebaut, die Nachricht geht gleich raus.")}


SECURE_WATCHER: Any = None
FEATURE_LOCK = threading.RLock()


def host_feature_owner(session: Any) -> bool:
    account = getattr(session, "account", None)
    if AUTH is None or not AUTH.single or account is None or not session.ultra:
        return False
    owner = AUTH.ensure_owner_ultra()
    return bool(owner is not None and owner.id == account.id and not _native_paused(account))


def feature_view(session: Any) -> dict[str, Any]:
    if not host_feature_owner(session):
        return {"allowed": False}
    from aquaticy import secure_knowledge, secure_nmap, secure_pro, voice

    directory = get_settings().data_dir
    config = secure_pro.read(directory)
    report: dict[str, Any] = SECURE_WATCHER.snapshot() if SECURE_WATCHER else {
        "findings": [], "positives": [], "checked": 0, "scanning": False, "error": "",
        "devices": [], "important": [], "events": [], "packet_status": "", "next_check": 0,
        "nmap_status": ""}
    if report.get("configuration", "") != secure_pro.config_token(config):
        report.update(findings=[], positives=[], checked=0, error="", devices=[], scope="",
                      important=[], events=[], packet_status="", next_check=0,
                      nmap_status="")
    an = config.get("enabled") is True
    gewaehlt = secure_pro.options(config if an else {})
    settings = session.settings()
    netz = bool(getattr(settings, "lan_enabled", False) and getattr(settings, "vm_lan", False))
    return {"allowed": True, "voice": voice.enabled(), "voice_ready": voice.ready(directory),
            "secure": an, "subnet": config.get("subnet", ""),
            "router": config.get("router", ""),
            "watch": gewaehlt["watch"], "seconds": gewaehlt["seconds"],
            "intervals": list(secure_pro.INTERVALS), "packets": gewaehlt["packets"],
            "vm": gewaehlt["vm"], "vm_network": netz, "nmap": gewaehlt["nmap"],
            "messenger": gewaehlt["messenger"],
            "history": list(reversed(secure_pro.read_history(directory)["events"][-30:]))
            if an else [],
            "nmap_ready": secure_nmap.available(),
            # Eigene Tipps fuer dieses Heimnetz (14.1.3 Terra), aus den Messwerten.
            "tips": secure_knowledge.network_tips(
                report.get("devices", []), report.get("events", []), gewaehlt,
                router=str(config.get("router") or ""),
                nmap_ready=secure_nmap.available()) if an else [],
            "tasks": [{"id": t["id"], "text": t["text"], "label": t["label"],
                       "host": t["host"], "port": t["port"]} for t in gewaehlt["tasks"]],
            **report}


def feature_action(session: Any, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    if not host_feature_owner(session):
        return {"error": "Diese Funktionen verwaltet nur der Besitzer im Einzelkonto-Modus."}, 403
    from aquaticy import network_router as router
    from aquaticy import secure_pro, voice

    with FEATURE_LOCK:
        directory = get_settings().data_dir
        settings = session.settings()
        cache = Cache(settings.db_path, settings.cache_ttl_hours)
        action = payload.get("action")
        if action == "detect" or action == "router_test":
            if action == "detect":
                return {"ok": True, **router.detect()}, 200
            if payload.get("consent") is not True:
                return {"error": "Bestätige die Netzfreigabe in den "
                                 "Secure-Pro-Einstellungen."}, 400
            try:
                tested = router.test(str(payload.get("router", "")),
                                     str(payload.get("subnet", "")))
                secure_pro.configure(directory, str(tested["subnet"]),
                                     secure_pro.read(directory).get("folder", ""),
                                     router=str(tested["router"]))
            except (ValueError, OSError) as exc:
                return {"error": str(exc)}, 400
            if SECURE_WATCHER:
                SECURE_WATCHER.wake.set()
                SECURE_WATCHER.start()
            return {"ok": True, "tested": tested, **feature_view(session)}, 200
        elif action == "check":
            if secure_pro.read(directory).get("enabled") is not True:
                return {"error": "Gib zuerst dein Netz in den Secure-Pro-Einstellungen frei."}, 400
            if SECURE_WATCHER is None:
                return {"error": Hinweis("Der Prüfungsdienst ist nicht verfügbar.")}, 503
            return {"ok": True, "requested": SECURE_WATCHER.request(),
                    **feature_view(session)}, 200
        elif action == "options":
            werte: dict[str, Any] = {key: payload[key] for key in
                                     ("watch", "seconds", "packets", "vm", "nmap",
                                      "messenger") if key in payload}
            if not werte:
                return {"error": "Nichts zu ändern."}, 400
            try:
                secure_pro.set_options(directory, werte)
            except ValueError as exc:
                return {"error": str(exc)}, 400
            if SECURE_WATCHER:
                # Neuer Zeitplan oder Paketpruefung: gleich einmal pruefen, dann im Takt.
                SECURE_WATCHER.wake.set()
                SECURE_WATCHER.start()
        elif action == "task_add":
            try:
                aufgabe = secure_pro.add_task(directory, str(payload.get("text", ""))[:400])
            except ValueError as exc:
                return {"error": str(exc)}, 400
            return {"ok": True, "task": {"id": aufgabe["id"], "label": aufgabe["label"],
                                         "host": aufgabe["host"], "port": aufgabe["port"]},
                    **feature_view(session)}, 200
        elif action == "device_name":
            try:
                secure_pro.name_device(directory, str(payload.get("address", ""))[:40],
                                       str(payload.get("mac", ""))[:40],
                                       str(payload.get("name", ""))[:80])
            except ValueError as exc:
                return {"error": str(exc)}, 400
            if SECURE_WATCHER:
                SECURE_WATCHER.rename(secure_pro.options(secure_pro.read(directory))["known"])
        elif action == "task_remove":
            if not secure_pro.remove_task(directory, str(payload.get("id", ""))[:40]):
                return {"error": "Diese Aufgabe gibt es nicht mehr."}, 404
        elif action == "voice":
            if not isinstance(payload.get("enabled"), bool):
                return {"error": "Wähle an oder aus."}, 400
            try:
                voice.set_enabled(directory, payload["enabled"])
            except ValueError as exc:
                return {"error": str(exc)}, 400
        elif action == "configure":
            if payload.get("enabled") is True:
                if payload.get("consent") is not True:
                    return {"error": "Bestätige die Netzfreigabe in den "
                                     "Secure-Pro-Einstellungen."}, 400
                try:
                    alt = secure_pro.read(directory)
                    netz = str(payload.get("subnet", ""))
                    # 20.2.5: „Netz freigeben“ vergass den Router (eingetragen oder getestet).
                    secure_pro.configure(directory, netz, alt.get("folder", ""), router=(
                        str(payload.get("router") or "").strip()
                        or router.keep(str(alt.get("router") or ""), netz)))
                except ValueError as exc:
                    return {"error": str(exc)}, 400
                if SECURE_WATCHER:
                    SECURE_WATCHER.wake.set()
                    SECURE_WATCHER.start()
            elif payload.get("enabled") is False:
                secure_pro.disable(directory)
                if SECURE_WATCHER:
                    SECURE_WATCHER.wake.set()
            else:
                return {"error": "Wähle an oder aus."}, 400
        elif action == "message":
            if not cache.is_secure_chat(session.chat_id()):
                return {"error": "Öffne zuerst einen Secure-Pro-Chat."}, 409
            text = str(payload.get("message", "")).strip()[:2000]
            englisch = bool(getattr(session, "seite_englisch", False))

            def sp(de: str, en: str) -> str:
                return en if englisch else de

            if text.casefold() in {"prüfen", "pruefen", "check"}:
                if secure_pro.read(directory).get("enabled") is not True:
                    answer = sp("Gib zuerst dein eigenes Netz frei.",
                                "Share your own network first.")
                elif SECURE_WATCHER and SECURE_WATCHER.request():
                    answer = sp(
                        "Prüfung angefordert. Mit Status siehst du die letzten Ergebnisse.",
                        "Check requested. Write Status to see the latest results.")
                else:
                    answer = sp("Warte vor einer weiteren Prüfung mindestens eine Minute.",
                                "Wait at least a minute before the next check.")
            else:
                state = feature_view(session)
                answer = (sp("Secure Pro ist an.", "Secure Pro is on.") if state["secure"]
                          else sp("Secure Pro ist aus.", "Secure Pro is off."))
                if state["scanning"]:
                    answer += "\n" + sp(
                        "Die Prüfung läuft. Die Anzeige aktualisiert sich automatisch.",
                        "The check is running. The display updates by itself.")
                if state["error"]:
                    answer += "\n" + state["error"]
                if state["checked"]:
                    answer += (sp("\nLetzte abgeschlossene Prüfung: ", "\nLast finished check: ")
                               + zeit.text(state["checked"], "%d.%m.%Y %H:%M:%S")
                               + f" ({zeit.kurz(zeit.aus_stempel(state['checked']))})")
                if state["positives"]:
                    answer += (sp("\n\nPositiv beobachtet:\n- ", "\n\nGood signs:\n- ")
                               + "\n- ".join(state["positives"]))
                answer += "\n" + ("\n".join(state["findings"]) or sp(
                    "Noch keine Prüfhinweise vorhanden. Das ist kein Sicherheitsnachweis.",
                    "No findings yet. That is no proof of security."))
                answer += "\n" + sp(
                    "Befehle: Status, Prüfen. Die Netzfreigabe änderst du im Formular.",
                    "Commands: Status, Check. You change the shared network in the form.")
            cache.add_history(session.chat_id(), text or "Status", answer, mode="normal")
            return {"ok": True, "answer": answer, **feature_view(session)}, 200
        else:
            return {"error": "Unbekannte Aktion."}, 400
        return {"ok": True, **feature_view(session)}, 200


def secure_feature_tool(session: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if (not host_feature_owner(session)
            or not Cache(session.settings().db_path).is_secure_chat(session.chat_id())):
        return {"error": "Dieser Secure-Pro-Zugriff ist nicht freigegeben."}
    from aquaticy import secure_network, secure_pro

    if name == "secure_privacy":
        return {"domains": [domain for event in feature_view(session).get("events", [])
                            for domain in event.get("dns_names", []) if isinstance(domain, str)]}
    if name in {"secure_status", "secure_devices", "secure_findings"}:
        state = feature_view(session)
        state.pop("voice", None)
        state.pop("voice_ready", None)
        state.pop("configuration", None)
        all_devices = state.get("devices", [])
        if name in {"secure_devices", "secure_findings"}:
            try:
                offset = max(0, min(255, int(arguments.get("offset", 0))))
            except (ValueError, TypeError, OverflowError):
                return {"error": "Ungültige Seite der Geräteliste."}
            field = "devices" if name == "secure_devices" else "findings"
            items = state.get(field, [])
            return {"total": len(items), "offset": offset,
                    field: items[offset:offset + 24],
                    "next_offset": offset + 24 if offset + 24 < len(items) else None}
        state["device_count"] = len(all_devices)
        state["devices"] = all_devices[:24]
        state["events"] = state.get("events", [])[:24]
        state["history"] = state.get("history", [])[:15]
        state["important"] = state.get("important", [])[:24]
        state["findings_count"] = len(state.get("findings", []))
        state["findings"] = state.get("findings", [])[:24]
        if state.get("subnet", "").endswith("/32"):
            state["scope_note"] = ("Nur eine Adresse freigegeben. Weitere Geräte brauchen "
                                   "eine bestätigte Netzfreigabe in den Einstellungen.")
        state["limitations"] = ("Nachbartabellen können alte Einträge enthalten. "
                                "Keine Paketaufzeichnung oder Fernprüfung aller Dateien.")
        return state
    directory = get_settings().data_dir
    config = secure_pro.read(directory)
    if config.get("enabled") is not True:
        return {"error": "Gib zuerst dein Netz in den Secure-Pro-Einstellungen frei."}
    if name == "secure_vm":
        # Abwehr per SSH (14.1.3 Luna): nur mit dem VM-Schalter von Secure Pro und beiden
        # Heimnetz-Freigaben. Jeder Befehl braucht danach trotzdem das Ja im Chat.
        settings = session.settings()
        if not secure_pro.options(config)["vm"]:
            return {"ok": False, "error": "Secure Pro darf die VM nicht nutzen. Schalte das "
                                          "in den Secure-Pro-Einstellungen ein."}
        if not (getattr(settings, "lan_enabled", False) and getattr(settings, "vm_lan", False)):
            return {"ok": False, "error": "Die VM braucht „Auch ins lokale Netz“ und „Ins "
                                          "eigene Netz sehen dürfen“."}
        return {"ok": True, "subnet": str(config.get("subnet", "")),
                "router": str(config.get("router", ""))}
    if name == "secure_nmap":
        # nmap im Chat (14.1.3 Terra): nur mit dem Schalter, nur im freigegebenen Netz.
        from aquaticy import secure_nmap

        if not secure_pro.options(config)["nmap"]:
            return {"error": "Schalte „nmap für Schwachstellen nutzen“ in den "
                             "Secure-Pro-Einstellungen ein."}
        ziel = str(arguments.get("host", "")).strip()
        ziel = str(config.get("subnet", "")) if ziel.lower() in ("netz", "net", "") else ziel
        modus = str(arguments.get("mode") or "schwachstellen")
        try:
            ergebnis = secure_nmap.run(
                str(config.get("subnet", "")), [ziel], modus,
                allowed=lambda: (host_feature_owner(session) and
                                 secure_pro.grant_active(directory, config, "nmap")))
        except (secure_nmap.NmapError, ValueError) as exc:
            return {"error": str(exc)}
        if (not host_feature_owner(session) or
                not secure_pro.grant_active(directory, config, "nmap")):
            return {"error": "Die Freigabe hat sich während der Prüfung geändert."}
        ergebnis["findings"] = [e["text"] for e in secure_nmap.events(ergebnis["hosts"])]
        return ergebnis
    if name == "secure_scan":
        if SECURE_WATCHER is None:
            return {"error": "Der Prüfungsdienst ist nicht verfügbar. Starte Aquaticy neu."}
        requested = SECURE_WATCHER.request()
        return {"requested": requested, "note": (
            "Prüfung angefordert. Ergebnisse folgen im Status." if requested else
            "Warte vor einer weiteren Prüfung mindestens eine Minute.")}
    if name == "secure_inspect":
        try:
            result = secure_network.inspect(config.get("subnet", ""),
                                            str(arguments.get("host", "")))
        except (ValueError, OSError) as exc:
            return {"error": str(exc)}
        if not host_feature_owner(session) or secure_pro.read(directory) != config:
            return {"error": "Die Freigabe hat sich während der Prüfung geändert."}
        return result
    return {"error": "Unbekannte Secure-Pro-Prüfung."}


def _build_native_hub(get_session: Callable[[], Any], account: Any, directory: Path) -> Any:
    """Die direkten Kopplungen eines Kontos: WhatsApp (neonize) und Signal (signal-cli)."""
    from aquaticy import bridge as bridge_mod
    from aquaticy.bridge_native import NativeResponder
    from aquaticy.messenger_native import NativeHub

    def einstellungen() -> Settings:
        return get_session().settings()

    antworter = bridge_mod.AgentAnswerer(
        einstellungen, on_abuse=lambda payload: bridge_abuse(account, payload),
        session_command=_messenger_session_command(get_session))
    antwort = NativeResponder(einstellungen, antworter,
                              paused=lambda: _native_paused(account),
                              orders=_messenger_orders(get_session, account))

    def gewollt(messenger: str) -> bool:
        return bool(bridge_mod.load_config(einstellungen())[messenger]["an"])

    hub = NativeHub(directory, antwort, gewollt, paused=lambda: _native_paused(account))
    hub.answerer = antworter  # type: ignore[attr-defined]

    def empfaenger(messenger: str) -> list[str]:
        """15.5.6: Meldungen (Secure Pro, Coworker) auch an die eingetragenen Nummern --
        nur wenn dort "Mein Chat und diese Nummern" (oder mehr) gewaehlt ist."""
        konfig = bridge_mod.load_config(einstellungen())[messenger]
        if not konfig["an"] or konfig["wer"] == "selbst":
            return []
        return list(konfig["nummern"])

    hub.recipients = empfaenger
    return hub


def _native_hub(session: Any) -> Any:
    """Die Kopplungen der Sitzung -- gebaut beim ersten Bedarf."""
    global NATIVE_HUB
    konto = getattr(session, "account", None)
    konto_id = str(getattr(konto, "id", "") or "")
    if konto is not None and konto_id:
        with _SCHEDULER_LOCK:
            if konto_id not in USER_NATIVE:
                from aquaticy.messenger_native import native_dir

                USER_NATIVE[konto_id] = _build_native_hub(
                    lambda: SESSIONS.get(konto), konto, native_dir(session.settings()))
            return USER_NATIVE[konto_id]
    with _SCHEDULER_LOCK:
        if NATIVE_HUB is None:
            from aquaticy.messenger_native import native_dir

            NATIVE_HUB = _build_native_hub(
                lambda: DEFAULT_SESSION, None, native_dir(DEFAULT_SESSION.settings()))
        return NATIVE_HUB


def _stop_native(hub: Any) -> None:
    with contextlib.suppress(Exception):
        close = getattr(hub, "close", hub.stop)
        close()
    with contextlib.suppress(Exception):
        hub.answerer.close()
    wait = getattr(hub, "wait_stopped", None)
    if wait is not None:
        wait()


def start_user_bridge(account: Account) -> None:
    """Startet die Messenger-Bruecke des Kontos -- aber nur, wenn eine eingeschaltet ist.

    Die Pruefung liest nur die Datei im Profilordner: Die Einstellungen des Kontos werden
    erst geladen, wenn sie gebraucht werden (nicht schon bei der Anmeldung).
    """
    from aquaticy import bridge as bridge_mod
    from aquaticy.messenger_native import NativeStore

    if AUTH is None:
        return
    with contextlib.suppress(Exception):
        profil = Path(AUTH.profile_dir(account.id))
        an = bridge_mod.enabled_in(profil)
        gekoppelt = NativeStore(profil / "messenger")
        direkt = [name for name in an if gekoppelt.linked(name)]
        # Eine Sitzung gehoert zu genau einem Server: Zwei Verbindungen verdraengen sich.
        zuhause = CLUSTER is None or CLUSTER.is_home(account.id)
        if direkt and zuhause:
            with _SCHEDULER_LOCK:
                hub = USER_NATIVE.get(account.id)
                if hub is None:
                    hub = _build_native_hub(lambda: SESSIONS.get(account), account,
                                            profil / "messenger")
                    USER_NATIVE[account.id] = hub
            hub.ensure_running()
        if len(an) == len(direkt):
            return
        with _SCHEDULER_LOCK:
            runner = USER_BRIDGES.get(account.id)
            if runner is None:
                runner = _build_bridge_runner(lambda: SESSIONS.get(account), account)
                USER_BRIDGES[account.id] = runner
        runner.ensure_running()


def _bridge_runner(session: Any) -> Any:
    """Der Hintergrundlauf der Bruecke fuer die Sitzung -- gebaut beim ersten Bedarf."""
    global BRIDGE_RUNNER
    konto = getattr(session, "account", None)
    if konto is not None:
        with _SCHEDULER_LOCK:
            if konto.id not in USER_BRIDGES:
                USER_BRIDGES[konto.id] = _build_bridge_runner(
                    lambda: SESSIONS.get(konto), konto)
            return USER_BRIDGES[konto.id]
    with _SCHEDULER_LOCK:
        if BRIDGE_RUNNER is None:
            BRIDGE_RUNNER = _build_bridge_runner(lambda: DEFAULT_SESSION, None)
        return BRIDGE_RUNNER


def _stop_bridge(runner: Any) -> None:
    runner.stop()
    runner.wait_stopped()
    with contextlib.suppress(Exception):
        runner.answerer.close()


def _bind_ha_token(settings: Settings, tresor: Any) -> None:
    """Der Home-Assistant-Token eines Kontos gilt nur fuer seine Adresse (9.6.9 Luna).

    Beim Speichern steht die Adresse mit im Schluesselbund (HA_TOKEN_URL).
    Zeigt die Einstellung danach woanders hin, wird der Token nicht benutzt --
    fuer die neue Adresse traegt man ihn neu ein. Ein Token aus der Zeit vor
    der Bindung wird einmal an die Adresse gebunden, die gerade gilt.
    """
    from aquaticy.homeassistant import normalize_url

    if not settings.ha_token:
        return
    with contextlib.suppress(Exception):
        gebunden = tresor.secret("HA_TOKEN_URL")
        jetzt = normalize_url(settings.ha_url)
        if not gebunden and jetzt:
            tresor.set_secret("HA_TOKEN_URL", jetzt)
            return
        if gebunden and gebunden == jetzt:
            return
    settings.ha_token = ""


def _stop_schedulers() -> None:
    """Haelt alle Planer an -- beim Beenden und vor einem Neustart (9.6.8 Ultra)."""
    global COWORKER_SCHEDULER, BRIDGE_RUNNER, NATIVE_HUB
    with _SCHEDULER_LOCK:
        planer = list(USER_COWORKERS.values())
        USER_COWORKERS.clear()
        bruecken = list(USER_BRIDGES.values())
        USER_BRIDGES.clear()
        if BRIDGE_RUNNER is not None:
            bruecken.append(BRIDGE_RUNNER)
        BRIDGE_RUNNER = None
        direkte = list(USER_NATIVE.values())
        USER_NATIVE.clear()
        if NATIVE_HUB is not None:
            direkte.append(NATIVE_HUB)
        NATIVE_HUB = None
    for global_planer in (COWORKER_SCHEDULER,):
        if global_planer is not None:
            planer.append(global_planer)
    COWORKER_SCHEDULER = None
    for eins in planer:
        with contextlib.suppress(Exception):
            eins.stop()
    for component, stop in [(item, _stop_bridge) for item in bruecken] + [
            (item, _stop_native) for item in direkte]:
        try:
            stop(component)
        except Exception:
            logging.getLogger("aquaticy.web").exception(
                "Hintergrunddienst blieb beim Beenden aktiv")
    with contextlib.suppress(Exception):
        from aquaticy import coworker as coworker_mod

        coworker_mod.stop_boxes()


def konto_entfernen(konto: Account) -> None:
    """Loescht ein Konto samt Daten: "Konto loeschen" und Gaeste (17.0.0) -- ein Weg fuer beide.

    Eine Sperre bleibt: Sie geht vorher auf die Geraete und die letzte Adresse ueber, damit
    niemand sie durch Loeschen umgeht. Raises: ValueError (das Konto gibt es nicht mehr).
    """
    if AUTH is None:
        return
    forget_account_runtime(konto)
    if AIGUARD is not None:
        sperre = AIGUARD.is_banned(user_id=konto.id)
        if sperre is not None:
            for keks in AUTH.device_cookie_hashes(konto.id):
                AIGUARD.ban_device(keks, reason=sperre.reason, until=sperre.until)

            with contextlib.suppress(Exception):
                adresse = AUTH.last_address(konto.id)
                if adresse:
                    AIGUARD.ban_ip(adresse, reason=sperre.reason, by="konto-geloescht",
                                   until=sperre.until)
    AUTH.remove_account(konto)


GAESTE_JE_DURCHGANG = 25
#: 17.1.0: So lange darf ein Durchgang hoechstens loeschen (Sekunden).
GAESTE_SEKUNDEN = 5.0
#: 17.0.0: Wann zuletzt nach abgelaufenen Gaesten gesehen wurde (monotone Uhr).
_GAESTE_ZULETZT = [0.0]
#: 17.1.0: Hat das Aufraeumen Gaeste geloescht? Auf Vercel speichert der Rahmen nach einer GET-
#: Anfrage sonst nichts -- das Loeschen aus /api/auth/status ginge mit der Instanz verloren.
_GAESTE_GELOESCHT = threading.Event()


def gaeste_geloescht_abholen() -> bool:
    """17.1.0: True, wenn seit dem letzten Abholen Gaeste geloescht wurden (danach False)."""
    if _GAESTE_GELOESCHT.is_set():
        _GAESTE_GELOESCHT.clear()
        return True
    return False


def gaeste_aufraeumen(*, sofort: bool = False, adresse: str = "") -> int:
    """17.0.0: Loescht abgelaufene Gaeste samt Daten -- hoechstens einmal pro Minute.

    Laeuft bei Statusabfragen und vor jedem neuen Gast, ohne eigenen Hintergrund-Thread.
    Args: adresse -- vor einem neuen Gast: Gaeste dieser Adresse zuerst (17.1.0).
    Returns: wie viele Gaeste geloescht wurden.
    """
    if AUTH is None:
        return 0
    jetzt = time.monotonic()
    if not sofort and jetzt - _GAESTE_ZULETZT[0] < 60:
        return 0
    _GAESTE_ZULETZT[0] = jetzt
    weg = 0
    try:
        kennungen = AUTH.expired_guests(vorrang_ip=adresse)
        AUTH.forget_old_guest_usage()
    except Exception:
        return 0
    # 17.1.0: hoechstens GAESTE_JE_DURCHGANG Loeschungen und GAESTE_SEKUNDEN auf einmal -- nach
    # einer langen Pause sollen nicht hunderte Loeschungen eine einzige Anfrage aufhalten. Der
    # Rest folgt beim naechsten Mal. Was nicht klappt, zaehlt nicht: Sonst hielten immer dieselben
    # Fehlschlaege alle anderen auf.
    ende = time.monotonic() + GAESTE_SEKUNDEN
    for kennung in kennungen:
        if weg >= GAESTE_JE_DURCHGANG or time.monotonic() > ende:
            break
        konto = AUTH.account(kennung)
        if konto is None or not konto.guest:
            continue
        try:
            konto_entfernen(konto)
        # Klappt es nicht, beim naechsten Mal wieder -- ein Fehler haelt die anderen nicht auf.
        except Exception:  # nosec B112
            continue
        weg += 1
    if weg:
        _GAESTE_GELOESCHT.set()
    return weg


def forget_account_runtime(account: Account) -> None:
    """Haelt alles an, was fuer ein Konto laeuft: Auftraege, virtual machine, Sitzung.

    Vor dem Loeschen der Daten oder des Kontos (9.5.32) -- sonst schriebe ein
    laufender Auftrag gleich wieder in den frisch geleerten Ordner.
    """
    with _SCHEDULER_LOCK:
        planer = [USER_COWORKERS.get(account.id)]
        bruecke = USER_BRIDGES.get(account.id)
        hub = USER_NATIVE.get(account.id)
    for eins in planer:
        if eins is not None:
            eins.stop()
            if hasattr(eins, "wait_stopped"):
                eins.wait_stopped()
    if bruecke is not None:
        _stop_bridge(bruecke)
    if hub is not None:
        _stop_native(hub)
    with _SCHEDULER_LOCK:
        USER_COWORKERS.pop(account.id, None)
        USER_BRIDGES.pop(account.id, None)
        USER_NATIVE.pop(account.id, None)
    with SESSIONS._lock:
        sitzung = SESSIONS._sessions.get(account.id)

    with contextlib.suppress(Exception):
        from aquaticy import coworker as coworker_mod

        gebaut = getattr(sitzung, "_settings", None) if sitzung is not None else None
        ordner = gebaut.data_dir if gebaut is not None else (
            AUTH.profile_dir(account.id) if AUTH is not None else None)
        if ordner is not None:
            coworker_mod.stop_boxes(ordner)
    if sitzung is not None:
        chats = sitzung.chat_sessions()
        for chat in chats:
            with contextlib.suppress(Exception):
                chat.stop()
        for chat in chats:
            if not chat._lock.acquire(timeout=60):
                raise TimeoutError("Eine Chat-Antwort läuft noch. Versuche es erneut.")
            chat._lock.release()
            with contextlib.suppress(Exception):
                if chat._agent is not None:
                    chat._agent.close()
        with contextlib.suppress(Exception):
            from aquaticy import sandbox as werkstatt

            werkstatt.forget_shared(sitzung.settings())
    SESSIONS.drop(account.id)


def ui_state() -> Any:
    """Der Zustand der Oberflaeche -- er liegt beim Server, nicht im Browser."""
    from aquaticy.uistate import UIState

    return UIState(SESSION.settings().db_path)


COWORKER_SCHEDULER: Any = None


OWN_MODEL_FIELDS = (
    ("AQUATICY_MODEL", "model", "Hauptmodell"),
    ("AQUATICY_VISION_MODEL", "vision_model", "Bilder"),
    ("AQUATICY_SUBAGENT_MODEL", "subagent_model", "Helfer"),
    ("AQUATICY_CODE_MODEL", "code_model", "Code"),
)


def own_models(settings: Any) -> list[dict[str, str]]:
    """Die Modelle, die ein Konto selbst eingetragen hat -- nicht die des Betreibers.

    Grundlage fuer den Abschnitt "Eigene Modelle": er zeigt nur, was der
    Nutzer oben selbst hinzugefuegt hat. Ohne Konten gibt es keinen
    Unterschied zwischen "eigen" und "gestellt" -- dann ist die Liste leer.
    """
    if getattr(SESSION, "account", None) is None:
        return []
    try:
        basis = get_settings()
    except Exception:  # pragma: no cover
        return []
    eigene = []
    for feld, attr, name in OWN_MODEL_FIELDS:
        wert = str(getattr(settings, attr, "") or "")
        if wert and wert != str(getattr(basis, attr, "") or ""):
            eigene.append({"field": feld, "label": name, "model": wert})
    return eigene


def current_values() -> dict[str, str]:
    """Aktuelle Einstellungen als Formularwerte."""
    settings = SESSION.settings()
    return {
        "AQUATICY_MODEL": settings.model,
        "AQUATICY_VISION_MODEL": settings.vision_model,
        "AQUATICY_SUBAGENT_MODEL": settings.subagent_model,
        "AQUATICY_CODE_MODEL": settings.code_model,
        "AQUATICY_API_BASE": settings.api_base,
        "AQUATICY_SEARCH_BACKEND": settings.search_backend,
        "AQUATICY_SEARCH_ENGINES": settings.search_engines,
        "AQUATICY_SEARCH_VARIANTS": str(settings.search_variants),
        "AQUATICY_SEARXNG_URL": settings.searxng_url,
        "AQUATICY_LOCATION": settings.location,
        "AQUATICY_LANG": settings.lang,
        "AQUATICY_COUNTRY": settings.country,
        "AQUATICY_CONTEXT_TOKENS": str(settings.context_tokens),
        "AQUATICY_ENABLE_PLAYWRIGHT": "true" if settings.enable_playwright else "false",
        "AQUATICY_HA_URL": settings.ha_url,
        "AQUATICY_HA_CONTROL": "true" if settings.ha_control else "false",
        "AQUATICY_HA_DIRECT": "true" if settings.ha_direct else "false",
        "AQUATICY_GOOGLE": "true" if settings.google_enabled else "false",
        "AQUATICY_GOOGLE_WRITE": "true" if settings.google_write else "false",
        "AQUATICY_GOOGLE_DIRECT": "true" if settings.google_direct else "false",
        "AQUATICY_STORAGE_URL": settings.storage_url,
        "AQUATICY_STORAGE_ACCESS": settings.storage_access,
        "AQUATICY_LAN_ENABLED": "true" if settings.lan_enabled else "false",
        "AQUATICY_LAN_SUBNET": settings.lan_subnet,
        "AQUATICY_MEMORY": "true" if settings.memory_enabled else "false",
        "AQUATICY_VM_SIZE": settings.vm_size,
        "AQUATICY_VM_USER_MODE": "true" if settings.vm_user_mode else "false",
        "AQUATICY_VM_INTERNET": "true" if settings.vm_internet else "false",
        "AQUATICY_VM_LAN": "true" if settings.vm_lan else "false",
        "AQUATICY_LEGAL_GUARD": "true" if settings.legal_guard else "false",
        "AQUATICY_AUTO_MODEL": "true" if settings.auto_model else "false",
        "AQUATICY_COUNCIL": "true" if getattr(settings, "council", False) else "false",
        "AQUATICY_ADVISOR": "true" if getattr(settings, "advisor", False) else "false",
        "AQUATICY_ADVISOR_MODEL": str(getattr(settings, "advisor_model", "") or ""),
        "AQUATICY_QUANTIZATION": str(getattr(settings, "quantization", "") or ""),
    }


def fix_model_id(model: str) -> str:
    """Ergaenzt ein fehlendes Anbieter-Praefix, wenn es eindeutig ist.

    Wer bei NVIDIA "nvidia/nemotron-3-ultra-550b-a55b" von der Webseite
    kopiert, traegt genau das ein -- und LiteLLM findet dazu keinen Anbieter.
    Statt den Nutzer mit "LLM Provider NOT provided" stehenzulassen, setzen
    wir das Praefix davor, das ohnehin gemeint war.
    """
    model = (model or "").strip()
    if not model or resolve_model(model):
        return model
    return suggest_model(model) or model


def google_client(settings: Settings) -> Any:
    """Der Google-Zugriff mit den aktuellen Einstellungen."""
    from aquaticy.google import Google, TokenStore

    return Google(
        settings.google_client_id,
        settings.google_client_secret,
        TokenStore(settings.data_dir, settings.memory_key),
    )


def google_write_gap(settings: Settings, tokens: Any) -> str:
    """Ein Satz, wenn "Aendern erlaubt" an ist, Google es aber nicht erteilt hat."""
    from aquaticy.google import granted_write

    erlaubt = granted_write(list(getattr(tokens, "scopes", []) or []))
    if not settings.google_write or erlaubt is None or all(erlaubt):
        return ""
    return (" Aber Google hat das Ändern nicht erlaubt. Klick in Aquaticy noch einmal auf "
            "„Verbinden“ und setz bei Google alle Haken.")


def google_state(settings: Settings) -> dict[str, Any]:
    """Was die Oberflaeche ueber die Google-Anbindung wissen darf.

    Token und Secret bleiben hier -- der Browser erfaehrt nur, ob etwas
    hinterlegt ist und welches Konto verbunden wurde.
    """
    client = google_client(settings)
    try:
        connected = client.connected()
        account = client.account()
        erlaubt = client.write_access() if connected else None
    finally:
        client.close()
    return {
        "enabled": settings.google_enabled,
        "write": settings.google_write,

        "write_granted": None if erlaubt is None else all(erlaubt),
        "has_id": bool(settings.google_client_id),
        "has_secret": bool(settings.google_client_secret),
        "connected": connected,
        "account": account,
    }


_GOOGLE_STATES: dict[str, tuple[str, float, str, str]] = {}


GOOGLE_FLOW_COOKIE = "aquaticy_google_flow"
_GOOGLE_STATES_LOCK = threading.Lock()
GOOGLE_STATE_SECONDS = 600.0


def _flow_hash(browser: str) -> str:
    return hashlib.sha256(browser.encode("utf-8")).hexdigest() if browser else ""


def google_state_new(account_id: str, browser: str = "", redirect: str = "") -> str:
    """Ein neuer, einmaliger state fuer genau dieses Konto (und diesen Browser)."""
    import secrets as _secrets

    state = _secrets.token_urlsafe(32)
    jetzt = time.time()
    with _GOOGLE_STATES_LOCK:
        for alt, (_, bis, _b, _r) in list(_GOOGLE_STATES.items()):
            if bis < jetzt:
                _GOOGLE_STATES.pop(alt, None)
        _GOOGLE_STATES[state] = (account_id, jetzt + GOOGLE_STATE_SECONDS,
                                 _flow_hash(browser), redirect)
    return state


def google_state_take(state: str, account_id: str) -> bool:
    """Loest einen state ein -- genau einmal, rechtzeitig, vom selben Konto."""
    if not state:
        return False
    with _GOOGLE_STATES_LOCK:
        eintrag = _GOOGLE_STATES.pop(state, None)
    if eintrag is None:
        return False
    konto, bis, _, _redirect = eintrag
    gueltig = bis >= time.time() and hmac.compare_digest(konto, account_id)
    if gueltig:
        _merke_anmeldung(konto, bis)
    return gueltig


def google_state_take_browser(state: str, browser: str) -> str | None:
    """Loest einen state ueber das Ablauf-Cookie ein -- fuer den Ruecksprung.

    Returns: die Kontokennung, fuer die die Anmeldung begonnen wurde -- oder
    None, wenn state oder Browser nicht passen. Einmalig wie google_state_take.
    """
    if not state or not browser:
        return None
    with _GOOGLE_STATES_LOCK:
        eintrag = _GOOGLE_STATES.pop(state, None)
    if eintrag is None:
        return None
    konto, bis, erwartet, _redirect = eintrag
    if bis < time.time() or not erwartet:
        return None
    if not hmac.compare_digest(erwartet, _flow_hash(browser)):
        return None
    _merke_anmeldung(konto, bis)
    return konto


# 15.7.8: Reihenfolge der Google-Anmeldungen. Eine verspaetete Anmeldung durfte vorher das
# Trennen rueckgaengig machen, und eine aeltere eine neuere Verbindung ueberschreiben.
_GOOGLE_FLOW = threading.local()
_GOOGLE_CUT: dict[str, float] = {}       # Trennen: alles davor Begonnene gilt nicht mehr
_GOOGLE_NEWEST: dict[str, float] = {}    # Beginn der zuletzt gespeicherten Anmeldung


def _merke_anmeldung(konto: str, bis: float) -> None:
    """Merkt sich fuer diese Anfrage, wann die eingeloeste Anmeldung begonnen wurde."""
    _GOOGLE_FLOW.konto = konto
    _GOOGLE_FLOW.start = bis - GOOGLE_STATE_SECONDS


def google_commit(account_id: str, tokens: Any, client: Any) -> bool:
    """Speichert die Zugangsdaten -- nur wenn die Anmeldung noch die neueste ist.

    Nicht, wenn das Konto seit Beginn dieser Anmeldung getrennt wurde, und nicht, wenn
    inzwischen eine spaeter begonnene Anmeldung gespeichert ist. Geprueft wird nach dem
    Tausch mit Google, unmittelbar vor dem Speichern.
    """
    start = getattr(_GOOGLE_FLOW, "start", None)
    konto = getattr(_GOOGLE_FLOW, "konto", None)
    _GOOGLE_FLOW.start = None
    if start is None or konto is None or not hmac.compare_digest(konto, account_id):
        return False
    with _GOOGLE_STATES_LOCK:
        if start <= _GOOGLE_CUT.get(account_id, 0.0) or start < _GOOGLE_NEWEST.get(
                account_id, 0.0):
            return False
        _GOOGLE_NEWEST[account_id] = start
        client.remember(tokens)
    return True


def google_cut(account_id: str) -> None:
    """Trennen: offene und spaeter eintreffende aeltere Anmeldungen gelten nicht mehr."""
    with _GOOGLE_STATES_LOCK:
        _GOOGLE_CUT[account_id] = time.time()
        for state, eintrag in list(_GOOGLE_STATES.items()):
            if eintrag[0] == account_id:
                _GOOGLE_STATES.pop(state, None)


#: Die Seite nach der Anmeldung bei Google auf Englisch (21.1.2): Textteil fuer Textteil.
GOOGLE_EN = (
    ("Diese Google-Anmeldung ist überholt: Du hast inzwischen getrennt oder neu verbunden. "
     "Verbinde in den Einstellungen neu, wenn du Google nutzen willst.",
     "This Google sign-in is out of date: You have disconnected or reconnected since. Reconnect "
     "in the settings if you want to use Google."),
    ("Google hat abgelehnt: ", "Google declined: "),
    ("Google hat keinen Code mitgeschickt.", "Google didn't send a code."),
    ("Diese Rückmeldung von Google gehört zu keiner Anmeldung, die du hier begonnen hast (oder sie "
     "ist abgelaufen). Verbinde Google in den Einstellungen neu.",
     "This answer from Google doesn't belong to a sign-in you started here (or it has expired). "
     "Reconnect Google in the settings."),
    ("Die Anmeldung wurde in einem anderen Browser-Fenster oder unter einer anderen Adresse "
     "begonnen. Kopiere die Adresse unten und füge sie in Aquaticy unter Einstellungen → Gmail & "
     "Kalender ein. Bist du dort nicht angemeldet, melde dich zuerst bei Aquaticy an.",
     "The sign-in was started in another browser window or at another address. Copy the address "
     "below and paste it in Aquaticy under Settings → Gmail & Calendar. If you are not signed in "
     "there, sign in to Aquaticy first."),
    ("Melde dich zuerst bei Aquaticy an. Verbinde Google dann in den Einstellungen.",
     "Sign in to Aquaticy first. Then connect Google in the settings."),
    ("Client-ID und Client-Secret fehlen. Trag beides in den Einstellungen ein und verbinde neu.",
     "Client ID and client secret are missing. Enter both in the settings and reconnect."),
    ("Verbunden als ", "Connected as "), ("Verbunden.", "Connected."),
    ("Aber Google hat das Ändern nicht erlaubt. Klick in Aquaticy noch einmal auf „Verbinden“ und "
     "setz bei Google alle Haken.",
     "But Google didn't allow changes. Click “Connect” in Aquaticy again and tick all boxes at "
     "Google."),
)
GOOGLE_STALE = ("Diese Google-Anmeldung ist überholt: Du hast inzwischen getrennt oder neu "
                "verbunden. Verbinde in den Einstellungen neu, wenn du Google nutzen willst.")


def google_state_redirect(state: str) -> str:
    with _GOOGLE_STATES_LOCK:
        entry = _GOOGLE_STATES.get(state)
        return entry[3] if entry is not None and entry[1] >= time.time() else ""


def google_redirect(host: str = "", *, https: bool = False) -> str:
    """Wohin Google nach der Zustimmung zurueckschickt.

    Google erlaubt fuer Desktop-Anwendungen nur `localhost` und `127.0.0.1`.
    Sitzt der Browser auf einem anderen Geraet, laeuft die Weiterleitung ins
    Leere -- dann kopiert der Nutzer die Adresse aus der Adresszeile, der
    Code steht darin. Deshalb ist die Adresse hier fest und haengt NICHT vom
    aufrufenden Geraet ab: sie muss mit der in der Google Cloud Console
    eingetragenen uebereinstimmen, sonst lehnt Google ab.
    """
    # 15.5.5: dieselbe Loopback-Schreibweise wie im Browser. Wer Aquaticy unter
    # http://127.0.0.1:8765 offen hat, kam bisher auf http://localhost:8765 zurueck -- fuer den
    # Browser eine andere Adresse, ohne Anmeldung und ohne Ablauf-Cookie. Die Verbindung
    # scheiterte dann mit "gehört zu keiner Anmeldung". Desktop-App-Clients von Google nehmen
    # 127.0.0.1, [::1] und localhost mit jedem Port.
    name, port = "", None
    with contextlib.suppress(ValueError):
        teile = urlsplit("//" + host) if host else None
        name = (teile.hostname or "") if teile else ""
        port = teile.port if teile else None
    if port is None or https:
        port = int(SERVER.server_address[1]) if SERVER is not None else DEFAULT_PORT
    loop = "127.0.0.1" if name == "127.0.0.1" else "[::1]" if name == "::1" else "localhost"
    return f"http://{loop}:{port}/google"


def check_values(values: dict[str, str]) -> str:
    """Prueft die Formularwerte. Returns: die Beanstandung, oder "".

    Der Browser kann alles schicken -- ein Zahlenfeld mit Buchstaben darin,
    eine Auswahl mit einem Wort, das es nicht gibt, eine Adresse von einer
    Laenge, die niemand tippt. Hier ist die Stelle, an der das auffaellt.
    """
    for key, wert in values.items():
        if len(wert) > MAX_VALUE_CHARS:
            return f"{key}: zu lang ({len(wert)} Zeichen, erlaubt sind {MAX_VALUE_CHARS})."
        if key in NUMBERS and wert:
            von, bis = NUMBERS[key]
            try:
                zahl = int(wert)
            except ValueError:
                return f"{key}: '{wert}' ist keine Zahl."
            if not von <= zahl <= bis:
                return f"{key}: {zahl} liegt außerhalb von {von} bis {bis}."
        if key in CHOICES and wert and wert not in CHOICES[key]:
            erlaubt = ", ".join(CHOICES[key])
            return f"{key}: '{wert}' gibt es nicht. Erlaubt sind: {erlaubt}."
    return ""


def save_values(payload: dict[str, Any]) -> Path:
    """Schreibt die Formularwerte in die `.env` und laedt neu.

    Raises:
        ValueError: Wenn ein Wert nicht durch die Pruefung kommt. Dann wird
            nichts geschrieben -- halb gespeicherte Einstellungen waeren
            schlimmer als gar keine.
    """
    session = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
    pro_integration = any(
        key in payload
        for key in (
            "AQUATICY_HA_URL",
            "AQUATICY_HA_CONTROL",
            "AQUATICY_HA_DIRECT",
            HA_TOKEN_FIELD,
            "AQUATICY_LAN_ENABLED",
            "AQUATICY_LAN_SUBNET",
            "AQUATICY_STORAGE_URL",
            "AQUATICY_STORAGE_ACCESS",
        )
    )
    plus_workshop = str(payload.get("AQUATICY_VM_SIZE", "")).strip() == "plus"
    if not session.ultra and (pro_integration or plus_workshop):
        raise ValueError(
            "Heimnetz-Suche, Home Assistant, Lagerverwaltung und die große virtual machine "
            "gibt es nur mit einem Ultra-Konto."
        )
    if not session.ultra:
        base = get_settings()
        for key, erlaubt in (("AQUATICY_API_BASE", base.api_base),
                             ("AQUATICY_SEARXNG_URL", base.searxng_url)):
            if key in payload and str(payload.get(key) or "").strip() != (erlaubt or ""):
                raise ValueError(
                    "Eigene Adressen für Modell oder Suche gibt es nur mit einem Ultra-Konto — "
                    "sonst legt sie der Betreiber fest."
                )
    guard_off = "AQUATICY_LEGAL_GUARD" in payload and not guard_on(
        str(payload.get("AQUATICY_LEGAL_GUARD", ""))
    )
    if guard_off and not session.ultra:
        raise ValueError(
            "Die Rechts-Leitplanken (Grundgesetz und BGB) lassen sich nur mit einem "
            "Ultra-Konto abschalten."
        )
    user_mode_on = "AQUATICY_VM_USER_MODE" in payload and str(
        payload.get("AQUATICY_VM_USER_MODE", "")
    ).strip().lower() in {"1", "true", "yes", "on", "ja"}
    if user_mode_on and not session.ultra:
        raise ValueError(
            "Der User mode (virtual machine mit Desktop und Internet) braucht ein Ultra-Konto."
        )

    netz_on = "AQUATICY_VM_INTERNET" in payload and str(
        payload.get("AQUATICY_VM_INTERNET", "")
    ).strip().lower() in {"1", "true", "yes", "on", "ja"}
    if netz_on and not session.ultra:
        raise ValueError("Internet für die virtual machine gibt es nur mit einem "
                         "Ultra-Konto.")
    lan_on = "AQUATICY_VM_LAN" in payload and str(
        payload.get("AQUATICY_VM_LAN", "")
    ).strip().lower() in {"1", "true", "yes", "on", "ja"}
    if lan_on and not session.ultra:
        raise ValueError("Das lokale Netz für die virtual machine gibt es nur mit einem "
                         "Ultra-Konto.")
    values = {
        key: str(payload.get(key, "")).strip() for key in SETTING_KEYS if key in payload
    }
    if "AQUATICY_LEGAL_GUARD" in values:
        values["AQUATICY_LEGAL_GUARD"] = "false" if guard_off else "true"
    beanstandung = check_values(values)
    if beanstandung:
        raise ValueError(beanstandung)
    for key in (
        "AQUATICY_MODEL",
        "AQUATICY_VISION_MODEL",
        "AQUATICY_SUBAGENT_MODEL",
        "AQUATICY_CODE_MODEL",
        "AQUATICY_ADVISOR_MODEL",
    ):
        if values.get(key):
            values[key] = fix_model_id(values[key])

            from aquaticy.config import MODEL_RULE_TEXT, model_allowed

            basis = values.get("AQUATICY_API_BASE", session.settings().api_base) or ""
            if not model_allowed(values[key], basis):
                raise ValueError(MODEL_RULE_TEXT)
            zugang = session.settings().model_access
            if key in ("AQUATICY_SUBAGENT_MODEL", "AQUATICY_ADVISOR_MODEL") and zugang is not None:
                zugang(values[key])  # 17.2.1: gleich beim Speichern, nicht erst beim Lauf
    ha_token = str(payload.get(HA_TOKEN_FIELD, "")).strip()

    geheim: dict[str, str] = {}
    if ha_token:
        geheim["HA_TOKEN"] = ha_token

        from aquaticy.homeassistant import normalize_url

        ziel = normalize_url(str(values.get("AQUATICY_HA_URL")
                                 or payload.get("AQUATICY_HA_URL")
                                 or session.settings().ha_url))
        if ziel:
            geheim["HA_TOKEN_URL"] = ziel

    google_id = str(payload.get(GOOGLE_ID_FIELD, "")).strip()
    if google_id:
        values["GOOGLE_CLIENT_ID"] = google_id
    google_secret = str(payload.get(GOOGLE_SECRET_FIELD, "")).strip()
    if google_secret:
        geheim["GOOGLE_CLIENT_SECRET"] = google_secret
    if session.profile is not None:
        # 20.2.5: Erst pruefen, dann schreiben. Vorher stand der Rest schon in der Datei, wenn
        # der Schluesselbund ein Geheimnis ablehnte -- gemeldet war "Fehler".
        from aquaticy.keyvault import check_secret

        for name, wert in geheim.items():
            check_secret(name, wert)
    if geheim and session.profile is None:
        geheim.pop("HA_TOKEN_URL", None)
        values.update(geheim)
        geheim = {}
    target = (
        session.settings().env_path
        if session.profile is not None
        else find_env_file() or DEFAULT_ENV_PATH
    )
    previous_settings = session.settings()
    written = write_env_file(values, target)
    if geheim and session.profile is not None:
        from aquaticy.keyvault import VaultError

        tresor = account_vault(session.profile, session.account)
        for name, wert in geheim.items():
            try:
                tresor.set_secret(name, wert)
            except VaultError as exc:
                raise ValueError(str(exc)) from exc

    if session.profile is None:
        load_env(written, override=True)
    else:
        from aquaticy.memory import secure_file

        secure_file(written)
    session.reload()
    if (any(key.startswith("AQUATICY_VM_") for key in values)
            and workshop_changed(previous_settings, session.settings())):
        from aquaticy.coworker import stop_boxes

        stop_boxes(previous_settings.data_dir)
    return written


def scrub_payload(wert: Any, geheim: list[str]) -> Any:
    """Entfernt Schluessel aus allen Texten eines Ereignisses (auch verschachtelt)."""
    from aquaticy.keyvault import scrub

    if isinstance(wert, str):
        return scrub(wert, geheim)
    if isinstance(wert, dict):
        return {k: scrub_payload(v, geheim) for k, v in wert.items()}
    if isinstance(wert, list):
        return [scrub_payload(v, geheim) for v in wert]
    return wert


_SCHLUESSEL_MUSTER = re.compile(
    r"(?i)((?:bearer|token|authorization:?)\s+)[A-Za-z0-9._~+/=-]{12,}|"
    r"((?:api[_-]?key|(?:access|refresh|id)[_-]?token|token|code|secret|password|passwort)"
    r"[\"']?\s*[=:]\s*[\"']?)"
    r"[^\s&\"',;]{6,}|\b(?:sk|pk|rk|nvapi|hf|gsk|xai)[-_][A-Za-z0-9_-]{16,}")


def scrub_error(text: str, geheim: list[str] | None = None) -> str:
    """Ein Fehlertext fuer den Browser -- ohne Schluessel (9.6.0)."""
    from aquaticy.keyvault import scrub

    if geheim is None:
        try:
            geheim = list(SESSION.settings().secrets())
        except Exception:
            geheim = []
    ergebnis = scrub(str(text or ""), geheim)
    return _SCHLUESSEL_MUSTER.sub(
        lambda m: (m.group(1) or m.group(2) or "") + "••••", ergebnis)


def linked_view(session: Any) -> dict[str, Any]:
    """Die Add-ons NVIDIA NIM und Mistral (12.0.0 Luna): Schluessel, Modelle, Tokens.

    Den Schluessel selbst bekommt der Browser nie -- nur, ob einer da ist.
    """
    from aquaticy import addons, linked

    settings = session.settings()
    stand = linked.load(settings.data_dir)
    aktiv = set(linked.linked_providers(settings))
    konten = []
    for provider, d in linked.PROVIDERS.items():
        info = stand.get(provider) or {}
        verknuepft = provider in aktiv
        konten.append({
            "provider": provider, "label": d["label"], "company": d["company"],
            "get_key": d["get_key"], "form": d["form"], "linked": verknuepft,
            "installed": addons.installed(settings, provider),

            "provided": (not verknuepft and session.profile is not None
                         and bool(os.environ.get(d["key"], "").strip())),
            "sign_in": [{"id": art, "label": linked.SIGN_IN_LABELS[art]}
                        for art in linked.SIGN_IN.get(provider, ())],
            "tier": info.get("tier", "") if verknuepft else "",
            "tokens": info.get("tokens") if verknuepft else None,
            "models": [m.get("label") or m.get("id") for m in info.get("models", [])]
            if verknuepft else [],
            "note": info.get("note", "") if verknuepft else "",
            "warning": info.get("warning", "") if verknuepft else "",
            "checked": webview.moment_text(info["checked"])
            if verknuepft and info.get("checked") else "",
        })
    arbeiter, pruefer = linked.council_roles(settings)
    return {"accounts": konten, "council": {
        "possible": bool(arbeiter) and pruefer is not None,
        "on": bool(getattr(settings, "council", False)),
        "workers": [m for _, m in arbeiter], "checker": pruefer[1] if pruefer else "",
        "judge": settings.model}}


def _forget_model_key(session: Any, provider: str) -> None:
    """Loescht den Schluessel eines Modell-Add-ons samt ausgelesenem Stand."""
    from aquaticy import linked

    name = linked.PROVIDERS[provider]["key"]
    if session.profile is not None:
        account_vault(session.profile, session.account).remove(name)
    else:
        os.environ.pop(name, None)
        write_env_file({name: ""}, find_env_file() or DEFAULT_ENV_PATH)
    linked.save(session.settings().data_dir, provider, None)


def drive_view(live: bool = False) -> dict[str, Any]:
    """Die Karte "Aquaticy Drive" in den Einstellungen (20.4.0). Nie mit dem Schluessel."""
    from aquaticy import drive

    session = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
    return {"ok": True, **drive.ansicht(session.settings(), live),
            "gast": bool(getattr(session.account, "guest", False))}


def drive_action(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Aquaticy Drive verbinden oder trennen. Gespeichert wird nur ein Schluessel, der gilt."""
    from aquaticy import drive
    from aquaticy.keyvault import VaultError

    session = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
    aktion = str(payload.get("action") or "")
    if aktion not in ("link", "unlink"):
        return {"ok": False, "error": "Unbekannte Aktion."}, 400
    if aktion == "link" and not KEY_TEST_LIMIT.allow(
            getattr(session.account, "id", "") or "lokal"):
        return {"ok": False, "error": "Das waren zu viele Versuche. Versuch es in einer "
                                      "Minute noch einmal."}, 429
    settings = session.settings()
    try:
        stand = (drive.verbinden(settings, payload.get("key")) if aktion == "link"
                 else drive.trennen(settings))
    except (drive.DriveFehler, VaultError, OSError, ValueError) as exc:
        return {"ok": False, "error": scrub_error(str(exc)),
                "error_en": scrub_error(str(getattr(exc, "en", "") or exc))}, 400
    session.reload()
    return {"ok": True, **stand, "gast": False}, 200


def linked_action(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Schluessel eines Modell-Add-ons: verknuepfen, aktualisieren, entfernen.

    Seit 12.0.0 Luna der einzige Weg, in Aquaticy einen API-Schluessel
    einzutragen -- und nur fuer NVIDIA NIM und Mistral, nachdem das Add-on
    installiert ist. Gespeichert wird erst, wenn der Anbieter ihn annimmt.
    """
    from aquaticy import addons, linked
    from aquaticy.keyvault import VaultError, check_key

    session = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
    aktion = str(payload.get("action") or "")
    provider = str(payload.get("provider") or "")
    erkannt = linked.detect_provider(str(payload.get("key") or ""))
    if aktion == "link" and not provider:
        provider = erkannt
        if not provider:
            return {"ok": False, "error": "Diesen Schlüssel kenne ich nicht. Ein Schlüssel von "
                                          "NVIDIA beginnt mit „nvapi-“. Einer von Mistral hat 32 "
                                          "Buchstaben und Zahlen."}, 400
    if provider not in linked.PROVIDERS:
        return {"ok": False, "error": "Diesen Anbieter gibt es hier nicht."}, 400
    d = linked.PROVIDERS[provider]
    name = d["key"]
    if aktion == "link" and not addons.installed(session.settings(), provider):
        return {"ok": False, "error": f"Installiere zuerst das Add-on {d['label']}."}, 400
    if aktion == "link" and erkannt and erkannt != provider:
        anders = linked.PROVIDERS[erkannt]["label"]
        return {"ok": False, "error": f"Das ist ein Schlüssel von {anders} — füg ihn beim "
                                      f"Add-on {anders} ein."}, 400
    wer = getattr(session.account, "id", "") or "lokal"
    try:
        if aktion in ("link", "refresh"):
            if not KEY_TEST_LIMIT.allow(wer):
                return {"ok": False, "error": "Das waren zu viele Versuche. Versuch es in einer "
                                              "Minute noch einmal."}, 429
            if aktion == "link":
                wert = check_key(name, str(payload.get("key") or ""))
            else:
                settings = session.settings()
                wert = (settings.api_keys.get(name, "") if session.profile is None
                        or name in settings.own_key_names else "")
                wert = wert or (os.environ.get(name, "").strip() if session.profile is None
                                else "")
                if not wert:
                    return {"ok": False, "error": "Hier ist noch kein Schlüssel."}, 400
            info = linked.inspect(provider, wert)
            if aktion == "link":
                if session.profile is not None:
                    account_vault(session.profile, session.account).set(name, wert)
                else:
                    ziel = write_env_file({name: wert}, find_env_file() or DEFAULT_ENV_PATH)
                    load_env(ziel, override=True)
            linked.save(session.settings().data_dir, provider, info)
        elif aktion == "unlink":
            _forget_model_key(session, provider)
        else:
            return {"ok": False, "error": "Unbekannte Aktion."}, 400
    except (VaultError, linked.LinkError) as exc:
        return {"ok": False, "error": scrub_error(str(exc))}, 400
    session.reload()
    forget_strong_models(session.settings().data_dir)
    return {"ok": True, "provider": provider, **linked_view(session)}, 200


def addons_view(session: Any) -> dict[str, Any]:
    """Das Add-on-Fenster: der Katalog, bei NVIDIA NIM und Mistral mit dem Schluesselstand."""
    from aquaticy import addons, linked

    settings = session.settings()

    for provider in linked.linked_providers(settings):
        addons.mark_installed(settings, provider)
    view = addons.public_view(settings, session.ultra)
    konten = {k["provider"]: k for k in linked_view(session)["accounts"]}
    from aquaticy import bridge

    for eintrag in view["addons"]:
        if eintrag["id"] in konten:
            eintrag["konto"] = konten[eintrag["id"]]
        if eintrag["id"] in bridge.MESSENGERS:
            eintrag["bruecke"] = bridge.public_view(settings, eintrag["id"], session.ultra)
            if session.ultra:
                with contextlib.suppress(Exception):  # das Add-on-Fenster geht immer auf
                    eintrag["native"] = native_view(session, eintrag["id"], image=False)
                    if eintrag["native"]["linked"]:
                        _native_bridge_status(eintrag["bruecke"], eintrag["native"])
    return view


def _native_bridge_status(bruecke: dict[str, Any], native: dict[str, Any]) -> None:
    """Bei direkter Kopplung zeigt die Bruecke den Stand der Verbindung, nicht den Bildschirm."""
    status = bruecke["status"]
    status["bereit"] = bool(bruecke["config"]["an"]) and native["state"] == "verbunden"
    status["ok"] = native["state"] != "fehler"
    status["fehler"] = native["error"] if native["state"] == "fehler" else ""
    if bruecke["config"]["an"] and native["state"] == "aus" and not native["available"]:
        # An, aber es startet nie: sonst stuende dort fuer immer "Warte kurz".
        status["ok"], status["fehler"] = False, native["hinweis"]
    bruecke["direkt"] = True


ADDON_ACTIONS = frozenset({
    "install", "uninstall", "enable", "disable", "token", "login", "login_done", "logout",
    "feeds", "rights", "bridge", "address",
})


_RESTARTS_WORKSHOP = frozenset({"uninstall", "enable", "disable", "logout"})


def _bridge_action(session: Any, settings: Any, messenger: str, daten: Any) -> str:
    """Speichert die Einstellungen der Messenger-Bruecke und weckt ihren Lauf (12.6.6 Luna).

    Nur Ultra darf sie einschalten; Einschalten braucht alle Voraussetzungen.
    """
    from aquaticy import addons
    from aquaticy import bridge as bridge_mod

    if messenger not in bridge_mod.MESSENGERS:
        raise addons.AddOnError("Dafür gibt es keine Brücke.")
    if not isinstance(daten, dict):
        raise addons.AddOnError("Es fehlen die Einstellungen.")
    einschalten = daten.get("an") is True
    ready = bridge_mod.ready_problem(settings, messenger, session.ultra) if einschalten else ""
    try:
        neu = bridge_mod.set_config(settings, messenger, daten, ready=ready)
    except bridge_mod.BridgeError as exc:
        raise addons.AddOnError(str(exc)) from exc
    from aquaticy import messenger_native

    if messenger_native.linked(settings, messenger):
        _native_hub(session).ensure_running()
        if neu["an"]:
            return "Gespeichert. Die Brücke ist an. Schreib jetzt: Aquaticy antwortet sofort."
        return "Gespeichert. Die Brücke ist aus."
    runner = _bridge_runner(session)
    if neu["an"]:
        runner.ensure_running()
        runner.wake()
        return ("Gespeichert. Die Brücke ist an. Schreib erst, wenn „bereit“ dasteht: "
                "Beim ersten Blick merkt sie sich nur, was schon im Chat steht.")
    runner.wake()
    return "Gespeichert. Die Brücke ist aus."


def addon_action(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Installieren, Schalten, Anmelden -- alles aus dem Add-on-Fenster.

    Returns: (Antwort, HTTP-Status).
    """
    from aquaticy import addons

    session = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
    settings = session.settings()
    action = str(payload.get("action") or "").strip().lower()
    addon_id = str(payload.get("id") or "").strip().lower()
    if action not in ADDON_ACTIONS:
        return {"ok": False, "error": "Unbekannte Aktion."}, 400
    try:
        addon = addons.get(addon_id)
        # 20.2.5: Alle Chats des Kontos teilen sich die virtual machine, nicht nur dieser.
        if action in _RESTARTS_WORKSHOP and addon.programm and workshop_busy(session):
            return {"ok": False, "error": (
                "Gerade arbeitet Aquaticy noch — die virtual machine muss dafür neu starten. "
                "Versuch es gleich noch einmal."
            )}, 409
        hinweis = ""
        qr_token = ""
        if action == "install":
            addons.install(settings, addon.id, session.ultra,
                           on_done=lambda: session.reload(workshop=True))
            if not addon.programm:
                session.reload(workshop=True)
            hinweis = "Wird installiert …" if addon.programm else "Installiert und eingeschaltet."
        elif action == "uninstall":
            if addon.programm:
                session.reload(workshop=True)
            if addon.id in addons.MODEL_ADDONS:
                _forget_model_key(session, addon.id)
                forget_strong_models(session.settings().data_dir)
            addons.uninstall(session.settings(), addon.id)
            session.reload(workshop=True)
            hinweis = ("Entfernt. Der Schlüssel ist gelöscht."
                       if addon.id in addons.MODEL_ADDONS
                       else "Deinstalliert — Programm und Anmeldung sind gelöscht.")
        elif action in ("enable", "disable"):
            addons.set_enabled(settings, addon.id, action == "enable", session.ultra)
            session.reload(workshop=True)
            hinweis = "Eingeschaltet." if action == "enable" else "Ausgeschaltet."
        elif action == "token":
            if addon.login != "token":
                raise addons.AddOnError(f"{addon.name} meldet sich nicht mit einem Token an.")
            ergebnis = addons.github_login(settings, str(payload.get("token") or ""))
            session.reload()
            hinweis = f"Angemeldet als {ergebnis['who']}." + (
                f" {ergebnis['warning']}" if ergebnis["warning"] else "")
        elif action == "login":
            hinweis, qr_token = _addon_login(session, addon)
        elif action == "login_done":
            with session._owner._qr_state_lock:
                if payload.get("token"):
                    name, token, until = session._owner._qr_login
                    if (not session.ultra or name != addon.id or until <= time.monotonic()
                            or not same_secret(str(payload["token"]), token)):
                        raise addons.AddOnError("Die Anmeldung ist abgelaufen. Öffne sie erneut.")
                addons.mark_login(settings, addon.id, "angemeldet")
                if session._owner._qr_login[0] == addon.id:
                    session._owner._qr_login = ("", "", 0.0)
            hinweis = "Gemerkt: angemeldet."
        elif action == "logout":
            if addon.programm:
                session.reload(workshop=True)
            addons.logout(session.settings(), addon.id)
            session.reload(workshop=True)
            hinweis = "Abgemeldet." + (
                " Entferne die virtual machine auf dem Handy auch unter „Verknüpfte Geräte“."
                if addon.login == "qr" else "")
        elif action == "rights":
            neu = addons.set_rights(settings, addon.id, payload.get("rechte"))
            hinweis = "Gespeichert: " + addons.rights_text(addon.id, neu) + "."
        elif action == "address":
            if addon.login != "adresse":
                raise addons.AddOnError(f"{addon.name} hat keine Adresse.")
            addons.set_maps(settings, payload.get("address"))
            session.reload()
            hinweis = "Gespeichert."
        elif action == "bridge":
            hinweis = _bridge_action(session, settings, addon.id, payload.get("bruecke"))
        else:
            feeds = addons.set_feeds(settings, payload.get("feeds") or [])
            session.reload()
            hinweis = f"{len(feeds)} Feeds gespeichert."
        if action in ("uninstall", "disable", "logout"):
            from aquaticy import bridge as bridge_mod

            if addon.id in bridge_mod.MESSENGERS:
                bridge_mod.set_config(session.settings(), addon.id, {"an": False})
    except addons.AddOnError as exc:
        return {"ok": False, "error": str(exc)}, 400
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500
    antwort = {"ok": True, "message": hinweis, **addons_view(session)}
    if action == "login":
        antwort["qr_token"] = qr_token
    return antwort, 200


COWORKER_ACTIONS = frozenset({
    "create", "message", "approve", "reject", "pause", "resume", "wake", "rules", "edit",
    "delete", "seen", "reset_notes", "preferences", "messenger",
})


def _coworker_scheduler(session: Any) -> Any:
    """Der Taktgeber, der die Coworker dieses Kontos weckt."""
    konto = getattr(session, "account", None)
    if konto is None:
        return COWORKER_SCHEDULER
    with _SCHEDULER_LOCK:
        return USER_COWORKERS.get(konto.id)


def coworkers_view(session: Any, *, badge_only: bool = False) -> dict[str, Any]:
    """Was der Browser von den Coworkern sieht -- ohne ein einziges Geheimnis."""
    from aquaticy import coworker as coworker_mod
    from aquaticy.coworker_context import connection_key

    plan = session.plan
    erlaubt = plan in coworker_mod.MAX_COWORKERS
    antwort: dict[str, Any] = {"allowed": True, "autonomous_allowed": erlaubt,
                               "plan": plan, "badge": 0}
    settings = session.settings()
    store = coworker_mod.CoworkerStore(settings.db_path)
    antwort["badge"] = store.unseen()
    if badge_only:
        antwort["working"] = any(coworker_mod.is_running(store.db_path, cw.id)
                                 for cw in store.all())
        return antwort
    antwort.update({
        "max": coworker_mod.MAX_COWORKERS.get(plan, 0),
        "max_scheduled": coworker_mod.MAX_SCHEDULED,
        "vm": coworker_mod.vm_possible(settings, session.ultra),
        "categories": coworker_mod.catalog(session.ultra),
        "avatars": list(coworker_mod.AVATARS),
        "connections": coworker_mod.connections(settings, session.ultra),
        "min_sleep": coworker_mod.MIN_SLEEP_MINUTES.get(plan, 15),
        "daily": coworker_mod.DAILY_RUNS.get(plan, 0),
        "coworkers": [{**coworker_mod.view(store, cw),
                       "home_approval_valid": bool(cw.ha_binding) and cw.ha_binding ==
                       connection_key(settings)} for cw in store.all()],
    })
    return antwort


def _leitplanken_aus(session: Any) -> bool:
    """21.1.2: Hat dieses Konto die Rechts-Leitplanken abgeschaltet? Das geht nur mit Ultra.

    Dann entscheidet nur noch das Modell, und Aquaticy prueft auch keine Wortwahl mehr. Laesst
    sich der Schalter nicht lesen, gelten die Leitplanken als an.
    """
    try:
        return session.settings().legal_guard is False
    except Exception:
        return False


def _coworker_insult(konto: Any, text: str, wo: str, session: Any) -> str:
    """Ai-guard: eine Beleidigung in Aufgabe oder Nachricht zaehlt wie im Chat."""
    if AIGUARD is None or konto is None or _leitplanken_aus(session):
        return ""
    from aquaticy.aiguard import demeaning_request, insult_level

    stufe = insult_level(text) or demeaning_request(text)
    if not stufe:
        return ""
    AIGUARD.record_incident(konto.id, "beleidigung", stufe, chat=wo,
                            detail="Beleidigung an einen Coworker (erkannt)",
                            enforce=not getattr(konto, "ultra", False))
    return ("Das schicke ich nicht weiter — Ai-guard hat darin eine Beleidigung oder den "
            "Auftrag erkannt, jemanden herabzusetzen.")


def _json_int(wert: Any) -> int:
    """Eine Zahl aus einer JSON-Anfrage. Unsinn wirft TypeError, ValueError oder OverflowError."""
    if isinstance(wert, bool) or (isinstance(wert, float) and not wert.is_integer()):
        raise ValueError("Gib eine ganze Zahl ein.")
    zahl = int(wert)
    if abs(zahl) >= 2 ** 63:  # 20.2.5: mehr fasst SQLite nicht, es gab Fehler 500
        raise ValueError("Die Zahl ist zu groß.")
    return zahl


def coworker_image(payload: dict[str, Any], settings: Settings) -> tuple[str, str]:
    """Nimmt das Vergleichsbild eines Bildauftrags entgegen.

    Es landet im privaten Datenordner des Kontos -- derselbe Ort, an dem
    auch geprueftes Bildmaterial liegt. Zurueck kommt (Kennung, Fehler);
    genau eines von beiden ist gefuellt.
    """
    from aquaticy.media import save_snapshot

    try:
        data = base64.b64decode(str(payload.get("image_data") or ""), validate=True)
    except (ValueError, binascii.Error):
        return "", "Das Bild konnte nicht gelesen werden."
    if not data:
        return "", "Für die Bildsuche fehlt das Bild."
    if not looks_like_image(data) or blocked_upload(str(payload.get("image_name") or "")):
        return "", ("Das Bildformat stimmt nicht: Es gehen nur echte PNG-, JPEG-, "
                    "GIF- oder WebP-Bilder.")
    if len(data) > MAX_UPLOAD_BYTES:
        return "", (
            f"Das Bild ist zu groß (erlaubt sind "
            f"{MAX_UPLOAD_BYTES // 1_000_000} MB)."
        )
    try:
        return save_snapshot(settings.data_dir, data, image_mime(data), keep=True), ""
    except (OSError, ValueError):
        return "", "Dieses Bildformat wird nicht unterstützt (JPEG, PNG, WebP, GIF)."


def coworker_action(payload: dict[str, Any], konto: Any, *,
                    session: Any = None) -> tuple[dict[str, Any], int]:
    """Anlegen, schreiben, freigeben, pausieren -- alles aus der Coworker-Uebersicht.

    Returns: (Antwort, HTTP-Status).
    """
    from aquaticy import coworker as coworker_mod
    from aquaticy.agent import new_session_id
    from aquaticy.cache import Cache

    if session is None:
        session = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
    if konto is None:
        konto = getattr(session, "account", None)
    if AIGUARD is not None and konto is not None and AIGUARD.is_banned(
            user_id=konto.id) is not None:
        return {"ok": False, "error": "Während einer Sperre arbeiten keine Coworker."}, 403
    action = str(payload.get("action") or "").strip().lower()
    if action not in COWORKER_ACTIONS:
        return {"ok": False, "error": "Unbekannte Aktion."}, 400
    settings = session.settings()
    store = coworker_mod.CoworkerStore(settings.db_path)
    takt = _coworker_scheduler(session)
    hinweis = ""
    try:
        if action == "create":
            name = str(payload.get("name") or "")
            aufgabe = str(payload.get("goal") or "")
            nein = _coworker_insult(konto, f"{name}\n{aufgabe}", "coworker", session)
            if nein:
                return {"ok": False, "error": nein}, 400
            chat = new_session_id()
            timing = payload.get("schedule") or {}
            if not isinstance(timing, dict):
                raise coworker_mod.CoworkerError("Der Zeitplan muss ein Objekt sein.")
            if not timing and session.plan not in coworker_mod.MAX_COWORKERS:
                return {"ok": False, "error": "Dauerhafte Coworker gibt es mit Pro und Ultra."}, 403

            timing = {k: v for k, v in timing.items() if k not in ("image_id", "image_note")}
            image_id, saved = "", False
            try:
                if (timing.get("kind") in ("visual", "image")
                        and not selected_vision_model(settings)):
                    raise coworker_mod.CoworkerError(
                        "Die Bildbeobachtung braucht ein Vision-Modell unter Modelle und "
                        "Verbindungen im Chat.")
                if timing.get("kind") == "image":
                    image_id, error = coworker_image(payload, settings)
                    if error:
                        raise coworker_mod.CoworkerError(error)
                    timing["image_id"] = image_id
                kollege: Any = store.add(name, aufgabe, avatar=str(payload.get("avatar") or ""),
                                         plan=session.plan, chat=chat, schedule=timing)
                saved = True

                store.set_preferences(kollege.id, {k: payload[k] for k in (
                    "sharing_chats", "sharing_coworkers", "notes_limit") if k in payload})
                kollege = store.get(kollege.id)
            except (ValueError, TypeError, OverflowError):
                if saved:
                    delete_coworker(store, kollege.id, settings)
                raise
            finally:
                if image_id and not saved:
                    from aquaticy.media import delete_snapshot

                    with contextlib.suppress(OSError, ValueError):
                        delete_snapshot(settings.data_dir, image_id)

            with contextlib.suppress(Exception):
                Cache(settings.db_path, settings.cache_ttl_hours).add_history(
                    chat, coworker_mod.chat_title(kollege),
                    f"Hi, I'm {kollege.name}. From now on I take care of:\n\n"
                    f"> {kollege.goal}\n\nMy messages appear here and in the coworker overview. "
                    "Before I change anything, I ask — just as you set it in my rules. You can "
                    "write to me in the coworker overview; here in the chat Aquaticy answers you "
                    "as usual — with my messages in mind."
                    if getattr(session, "seite_englisch", False) else
                    f"Hallo, ich bin {kollege.name}. Ich kümmere mich ab jetzt um:\n\n"
                    f"> {kollege.goal}\n\nMeine Meldungen erscheinen hier und in der "
                    "Coworker-Übersicht. Bevor ich etwas verändere, frage ich — so, wie "
                    "du es in meinen Regeln einstellst. Schreiben kannst du mir in der "
                    "Coworker-Übersicht; hier im Chat antwortet dir Aquaticy wie sonst auch "
                    "— mit meinen Meldungen im Blick.", {"coworker": kollege.id})
            hinweis = f"{kollege.name} fängt gleich an."
        else:
            try:
                nummer = _json_int(payload.get("id"))
            except (TypeError, ValueError, OverflowError):
                return {"ok": False, "error": "Keine gültige Kennung."}, 400
            kollege = store.get(nummer)
            if kollege is None:
                return {"ok": False, "error": "Diesen Coworker gibt es nicht."}, 404
            if action == "message":
                text = coworker_mod._clean_text(payload.get("text"), coworker_mod.MAX_MESSAGE)
                if not text:
                    return {"ok": False, "error": "Schreib erst etwas."}, 400
                nein = _coworker_insult(konto, text, f"coworker:{kollege.id}", session)
                if nein:
                    return {"ok": False, "error": nein}, 400
                store.add_log(kollege.id, "nachricht", text)
                hinweis = (f"{kollege.name} liest es gleich." if kollege.enabled else
                           f"{kollege.name} ist pausiert und liest es, sobald es weitergeht.")
            elif action in ("approve", "reject"):
                try:
                    anfrage = _json_int(payload.get("action_id"))
                except (TypeError, ValueError, OverflowError):
                    return {"ok": False, "error": "Keine gültige Anfrage."}, 400
                entschieden = store.decide(kollege.id, anfrage, action == "approve")
                if entschieden is None:
                    return {"ok": False, "error": "Diese Anfrage ist schon entschieden."}, 409
                if action == "approve":
                    def ausfuehren() -> None:
                        try:
                            banned = AIGUARD is not None and konto is not None and \
                                AIGUARD.is_banned(user_id=konto.id) is not None
                            fresh_plan = (_plan_of(konto.id, konto) if konto is not None
                                          else session.plan)
                            if banned:
                                ok, ergebnis = False, "Während einer Sperre laufen keine Aktionen."
                            else:
                                ok, ergebnis = coworker_mod.run_action(
                                    store, entschieden, session.settings(), fresh_plan == "ultra")
                        except Exception as exc:
                            ok, ergebnis = False, f"Fehler: {type(exc).__name__}"
                        try:
                            store.finish_action(entschieden["id"], ok, ergebnis)
                            store.add_log(kollege.id, "aktion",
                                          ("Erledigt: " if ok else "Hat nicht geklappt: ")
                                          + entschieden["summary"], seen=True)
                        except sqlite3.Error:
                            coworker_mod.LOG.exception("Coworker: Ergebnis nicht gespeichert")
                        if takt is not None:
                            takt.wake()

                    threading.Thread(target=ausfuehren, name="aquaticy-coworker-aktion",
                                     daemon=True).start()
                    hinweis = "Erlaubt — wird ausgeführt."
                else:
                    store.add_log(kollege.id, "aktion",
                                  "Abgelehnt: " + entschieden["summary"], seen=True)
                    hinweis = "Abgelehnt."
            elif action in ("pause", "resume"):
                store.set_enabled(kollege.id, action == "resume")
                hinweis = "Pausiert." if action == "pause" else "Geht weiter."
                # 17.3.1: Ausschalten haelt auch den Schritt an, der gerade laeuft.
                anhalten = getattr(takt, "cancel_coworker", None)
                if action == "pause" and anhalten is not None and anhalten(kollege.id):
                    hinweis = f"Pausiert. {kollege.name} hört mitten im Schritt auf."
            elif action == "wake":
                if not kollege.enabled:
                    return {"ok": False, "error": "Erst fortsetzen, dann wecken."}, 400
                if store.wake(kollege.id, "vom Nutzer geweckt"):
                    hinweis = f"{kollege.name} legt gleich los."
                else:
                    # 19.0.1: Er ruht an einer Grenze (Kontingent, Tagespensum) -- das sagen.
                    uhr = deutsche_zeit.aus_stempel(kollege.hold_until).strftime("%H:%M")
                    grund = kollege.wake_reason or "eine Grenze ist erreicht"
                    hinweis = f"{kollege.name} ruht bis {uhr} Uhr: {grund}."
            elif action == "rules":
                store.set_rules(kollege.id, payload.get("rules"), settings=settings,
                                ultra=session.ultra)
                hinweis = "Regeln gespeichert."
            elif action == "edit":
                neuer_name = payload.get("name")
                neue_aufgabe = payload.get("goal")
                nein = _coworker_insult(konto, f"{neuer_name or ''}\n{neue_aufgabe or ''}",
                                        f"coworker:{kollege.id}", session)
                if nein:
                    return {"ok": False, "error": nein}, 400
                if "interval_seconds" in payload and (
                    type(payload["interval_seconds"]) is not int
                    or payload["interval_seconds"] not in coworker_mod.INTERVAL_SECONDS
                ):
                    raise ValueError("Wähl einen der angebotenen Rhythmen.")
                store.update(kollege.id, name=None if neuer_name is None else str(neuer_name),
                             goal=None if neue_aufgabe is None else str(neue_aufgabe),
                             avatar=None if payload.get("avatar") is None
                             else str(payload.get("avatar")),
                             interval_seconds=payload.get("interval_seconds"))
                hinweis = "Gespeichert."
            elif action == "preferences":
                store.set_preferences(kollege.id, payload, settings=settings, ultra=session.ultra)
                hinweis = "Einstellungen gespeichert."
            elif action == "messenger":
                if not isinstance(payload.get("enabled"), bool):
                    return {"ok": False, "error": "Wähle an oder aus."}, 400
                store.set_messenger_orders(kollege.id, payload["enabled"])
                hinweis = (f"{kollege.name} nimmt Aufträge aus deinem eigenen WhatsApp- und "
                           "Signal-Chat an." if payload["enabled"] else
                           f"{kollege.name} nimmt keine Aufträge per Messenger mehr an.")
            elif action == "reset_notes":
                store.reset_notes(kollege.id)
                hinweis = f"Die Notizen von {kollege.name} sind gelöscht."
            elif action == "delete":
                anhalten = getattr(takt, "cancel_coworker", None)
                if anhalten is not None:
                    anhalten(kollege.id)  # 17.3.1: erst anhalten, dann loeschen
                delete_coworker(store, kollege.id, settings)
                coworker_mod.stop_boxes(settings.data_dir, kollege.id)
                hinweis = f"{kollege.name} ist gelöscht. Sein Chat bleibt."
            else:
                store.mark_seen(kollege.id)
    except (ValueError, TypeError, OverflowError) as exc:
        return {"ok": False, "error": str(exc)}, 400
    except sqlite3.Error:
        return {"ok": False, "error": Hinweis("Das ließ sich nicht speichern. Versuch es gleich "
                                              "noch einmal.")}, 500
    if takt is not None and action in ("create", "message", "wake", "resume"):
        takt.wake()
    return {"ok": True, "message": hinweis, **coworkers_view(session)}, 200


def workshop_busy(session: Any) -> bool:
    sessions = session.chat_sessions() if hasattr(session, "chat_sessions") else [session]
    return any(chat.has_running_chat() for chat in sessions)


def _addon_login(session: Any, addon: Any) -> tuple[str, str]:
    """Oeffnet das Programm in der virtual machine -- anmelden tut sich der Nutzer selbst."""
    from aquaticy import addons
    from aquaticy import sandbox as werkstatt

    settings = session.settings()
    if addon.login != "qr":
        raise addons.AddOnError(f"{addon.name} braucht keine Anmeldung in der virtual machine.")
    ok, warum = addons.usable(addon, settings, session.ultra)
    if not ok:
        raise addons.AddOnError(warum)
    if not addons.active(settings, addon.id, session.ultra):
        raise addons.AddOnError(f"{addon.name} ist nicht installiert oder ausgeschaltet.")
    box = werkstatt.shared(settings)
    if workshop_busy(session):
        raise addons.AddOnError("Ein Chat läuft gerade. Warte, bis er fertig ist.")
    with session._owner._qr_lock:
        qr_token = secrets.token_urlsafe(24)
        with session._owner._qr_state_lock:
            session._owner._qr_login = (addon.id, qr_token, time.monotonic() + 600)
            session._owner._qr_restarts.clear()
        try:
            fertig = box.desktop("open", addons.APP_OF[addon.id], timeout=90)
        except Exception:
            with session._owner._qr_state_lock:
                if session._owner._qr_login[1] == qr_token:
                    session._owner._qr_login = ("", "", 0.0)
            raise
    if fertig.returncode != 0:
        with session._owner._qr_state_lock:
            if session._owner._qr_login[1] == qr_token:
                session._owner._qr_login = ("", "", 0.0)
        raise addons.AddOnError(
            f"{addon.name} ließ sich nicht öffnen: "
            + (fertig.stderr.decode("utf-8", "replace").strip() or "keine Meldung")[:300]
        )
    return (
        f"{addon.name} ist offen. Scanne den QR-Code im Anmeldefenster mit deinem Handy "
        "und drück dann „Ich bin angemeldet“."
    ), qr_token


def native_view(session: Any, messenger: str, *, image: bool = True) -> dict[str, Any]:
    """Der Stand der direkten Kopplung -- mit dem QR-Code als Bild, solange er gebraucht wird."""
    from aquaticy import messenger_native as nat
    from aquaticy.messenger_login import render_qr

    hub = _native_hub(session)
    ok, hinweis = hub.available(messenger)
    status = hub.status(messenger)
    bild = None
    if image and status.state == nat.QR and status.qr:
        with contextlib.suppress(Exception):
            bild = render_qr(status.qr)
    return {"id": messenger, "available": ok, "hinweis": hinweis, "state": status.state,
            "who": status.who, "error": status.error, "image": bild,
            "linked": bool(hub.transport(messenger).store.linked(messenger))}


NATIVE_ACTIONS = frozenset({"status", "link", "unlink", "cancel"})


def native_action(session: Any, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Koppeln ohne virtual machine: QR-Code zeigen, Stand abfragen, trennen (12.7.8 Terra).

    Der QR-Code ist der Kopplungscode des Messengers selbst -- er bleibt im Speicher dieses
    Servers, geht nie an ein Modell und wird nicht gespeichert.
    """
    if not session.ultra:
        return {"ok": False, "error": "Das gibt es nur mit einem Ultra-Konto."}, 403
    from aquaticy import bridge as bridge_mod
    from aquaticy import messenger_native as nat

    messenger = str(payload.get("id") or "").strip().lower()
    aktion = str(payload.get("action") or "").strip().lower()
    if messenger not in nat.MESSENGERS or aktion not in NATIVE_ACTIONS:
        return {"ok": False, "error": "Unbekannte Aktion."}, 400
    hub = _native_hub(session)
    try:
        if aktion == "link":
            hub.link(messenger)
        elif aktion == "cancel":
            hub.cancel(messenger)
        elif aktion == "unlink":
            hub.unlink(messenger)
            with contextlib.suppress(Exception):
                bridge_mod.set_config(session.settings(), messenger, {"an": False})
    except RuntimeError as exc:
        return {"ok": False, "error": scrub_error(str(exc))}, 400
    except Exception as exc:
        return {"ok": False, "error": scrub_error(f"{type(exc).__name__}: {exc}")[:300]}, 500
    antwort = {"ok": True, **native_view(session, messenger)}
    if aktion == "unlink":
        antwort["message"] = ("Getrennt. Entferne Aquaticy am Handy auch unter „Verknüpfte "
                              "Geräte“.")
    return antwort, 200


CRASH_MARKERS = ("absturz", "crash")
MAX_BROWSER_RESTARTS = 1


def browser_crashed(window: dict[str, Any], after: dict[str, Any]) -> bool:
    """Zeigt das Fenster die Absturzseite des Browsers ("Absturzmelder", "Tab Crashed")?"""
    titel = f"{window.get('titel') or ''} {after.get('aktiv') or ''}".casefold()
    return any(marke in titel for marke in CRASH_MARKERS)


def restart_browser(box: Any, app: str) -> None:
    """Schliesst den vorderen, abgestuerzten Browser und startet ihn neu.

    Strg+Q geht an das vordere Fenster: Wer das ruft, hat vorher geprueft, dass es der
    Messenger ist -- sonst schlosse es ein anderes Programm des Nutzers.
    """
    box.desktop("key", "ctrl+q", start=False, timeout=10)
    time.sleep(3)
    box.desktop("open", app, start=False, timeout=90)


def front_is_messenger(window: dict[str, Any], after: dict[str, Any], name: str) -> bool:
    """Ist nach dem Bildschirmfoto der Messenger das vordere Fenster?

    Ist der Titel des vorderen Fensters bekannt, muss er der des Messengers sein. Meldet der
    Fenstermanager keinen Titel, entscheidet die Klasse; fehlt auch die, geht es weiter: Das
    Bild verlaesst den Server ohnehin nur als frisch gezeichneter, echter Kopplungscode
    dieses Messengers, nie als Ausschnitt vom Bildschirm.
    """
    from aquaticy import addons

    titel = str(after.get("aktiv") or "")[:200]
    if titel:
        return titel == str(window.get("titel") or "")
    klasse = str(after.get("aktiv_klasse") or "").casefold()
    return addons.messenger_of(klasse, "") == name if klasse else True


def addon_qr(session: Any, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Kurzlebige, kontogebundene QR-Anmeldung. Gibt nie ein ganzes Bildschirmfoto heraus."""
    from aquaticy import addons
    from aquaticy import sandbox as werkstatt
    from aquaticy.messenger_login import qr_image

    if not session.ultra:
        return {"error": "Das gibt es nur mit einem Ultra-Konto."}, 403
    owner = session._owner

    def valid() -> bool:
        name, token, until = owner._qr_login
        return bool(token and until > time.monotonic() and payload.get("id") == name
                    and same_secret(str(payload.get("token") or ""), token))

    if payload.get("close") is True:
        with owner._qr_state_lock:
            if not valid():
                return {"error": "Die Anmeldung ist abgelaufen. Öffne sie erneut."}, 409
            owner._qr_login = ("", "", 0.0)
            return {"ok": True}, 200
    if not owner._qr_lock.acquire(blocking=False):
        return {"error": "Einen Moment …"}, 429
    try:
        with owner._qr_state_lock:
            if not valid():
                return {"error": "Die Anmeldung ist abgelaufen. Öffne sie erneut."}, 409
            name = owner._qr_login[0]
        settings = session.settings()
        if name not in ("whatsapp", "signal") or not addons.active(settings, name, session.ultra):
            return {"error": "Das Add-on ist nicht eingeschaltet."}, 403
        if workshop_busy(session):
            return {"error": "Ein Chat läuft gerade. Warte, bis er fertig ist."}, 409
        box = werkstatt.shared(settings)
        if not box.alive or not box.user_mode:
            return {"error": "Die virtual machine läuft gerade nicht."}, 409

        def windows() -> dict[str, Any]:
            result = box.desktop("windows", start=False, timeout=10)
            try:
                info = json.loads(result.stdout) if result.returncode == 0 else {}
            except ValueError:
                return {}
            return info if isinstance(info, dict) else {}

        def nichts(grund: str) -> tuple[dict[str, Any], int]:
            logging.getLogger("aquaticy.web").info("QR-Anmeldung %s: kein Bild (%s)", name, grund)
            return {"ok": True, "image": None, "reason": grund}, 200

        info = windows()
        window = next((w for w in info.get("fenster", []) if isinstance(w, dict)
                       and addons.messenger_of(str(w.get("klasse") or ""), "") == name), None)
        if window is None:
            return nichts("kein_fenster")
        wid = str(window.get("id") or "")
        if not re.fullmatch(r"0x[0-9a-fA-F]{1,10}", wid):
            return nichts("kein_fenster")
        if browser_crashed(window, {}):
            token = str(payload.get("token") or "")
            versuche = owner._qr_restarts.get(token, 0)
            if versuche >= MAX_BROWSER_RESTARTS:
                return nichts("abgestuerzt")
            if (box.desktop("focus", wid, start=False, timeout=10).returncode != 0
                    or not front_is_messenger(window, windows(), name)):
                return nichts("nicht_vorn")
            owner._qr_restarts[token] = versuche + 1
            restart_browser(box, addons.APP_OF[name])
            return nichts("neustart")
        if box.desktop("focus", wid, start=False, timeout=10).returncode != 0:
            return nichts("nicht_vorn")
        shot = box.screenshot(start=False, quality=92)
        after = windows()
        if not front_is_messenger(window, after, name):
            return nichts("nicht_vorn")
        if workshop_busy(session):
            return {"error": "Ein Chat läuft gerade. Warte, bis er fertig ist."}, 409
        image = qr_image(shot, name)
        with owner._qr_state_lock:
            if not valid():
                return {"error": "Die Anmeldung ist abgelaufen. Öffne sie erneut."}, 409
        if image is None:
            return nichts("kein_qr")
        return {"ok": True, "image": image}, 200
    except ImportError:
        return {"error": Hinweis("Die QR-Erkennung fehlt. Aktualisiere Aquaticy und starte den "
                                 "Server neu.")}, 503
    except Exception:
        return {"error": Hinweis("Der QR-Code lässt sich gerade nicht lesen. Versuch es "
                                 "erneut.")}, 502
    finally:
        owner._qr_lock.release()


INPUT_KEYS = frozenset({
    "Return", "Tab", "BackSpace", "Escape", "Delete", "Up", "Down", "Left", "Right",
    "Home", "End", "Page_Up", "Page_Down", "ctrl+a", "ctrl+c", "ctrl+v", "ctrl+l", "shift+Tab",
    "F5",
})


MAX_INPUT_CHARS = 1000


def workshop_input(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Der Nutzer bedient die virtual machine selbst: klicken, tippen, Tasten.

    Das ist der Weg fuer Anmeldungen ("Login-Apps"): Passwoerter und Codes
    tippt der Mensch, nicht Aquaticy. Deshalb laeuft das bewusst NICHT durch
    die Pruefungen aus aquaticy/desktop.py -- die gelten fuer die KI. Und
    deshalb wird der Text nirgends abgelegt: nicht im Verlauf, nicht im
    Protokoll, nicht beim Modell. Er geht einmal an die virtual machine, fertig.
    """
    from aquaticy import sandbox as werkstatt
    from aquaticy.desktop import HEIGHT, WIDTH

    session = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
    if not session.ultra:
        return {"ok": False, "error": "Der User mode gehört zu Ultra."}, 403
    settings = session.settings()
    if not getattr(settings, "vm_user_mode", False):
        return {"ok": False, "error": "Der User mode ist aus."}, 400
    box = werkstatt.shared(settings)
    art = str(payload.get("art") or "").strip().lower()
    if art == "open":
        from aquaticy.desktop import URL_RE

        adresse = str(payload.get("url") or "").strip()
        if not URL_RE.match(adresse) or len(adresse) > 2000:
            return {"ok": False, "error": "Gib eine Adresse mit https:// (oder http://) ein."}, 400
        try:
            fertig = box.desktop("open", "browser", adresse, timeout=90)
        except Exception as exc:
            print(f"  [Fehler] virtual machine: {type(exc).__name__}")
            return {"ok": False, "error": Hinweis("Die virtual machine startet nicht.")}, 502
        if fertig.returncode != 0:
            return {"ok": False, "error": fertig.stderr.decode("utf-8", "replace")[:200]}, 400
        return {"ok": True}, 200
    if not box.alive or not box.user_mode:
        return {"ok": False, "error": "Es läuft gerade keine virtual machine im User mode."}, 404
    try:
        if art == "click":
            x, y = _json_int(payload.get("x")), _json_int(payload.get("y"))
            if not (0 <= x < WIDTH and 0 <= y < HEIGHT):
                return {"ok": False, "error": "Die Stelle liegt nicht auf dem Bildschirm."}, 400
            args = ["click", str(x), str(y)]
            if payload.get("double") is True:
                args.append("--double")
            fertig = box.desktop(*args, timeout=20, start=False)
        elif art == "type":
            text = str(payload.get("text") or "")
            if not text or len(text) > MAX_INPUT_CHARS:
                return {"ok": False, "error": f"1 bis {MAX_INPUT_CHARS} Zeichen."}, 400
            fertig = box.desktop("type", stdin=text.encode("utf-8"), timeout=60, start=False)
        elif art == "key":
            taste = str(payload.get("key") or "")
            if taste not in INPUT_KEYS:
                return {"ok": False, "error": "Diese Taste gibt es hier nicht."}, 400
            fertig = box.desktop("key", taste, timeout=20, start=False)
        else:
            return {"ok": False, "error": "art: open, click, type oder key."}, 400
    except (TypeError, ValueError, OverflowError):
        return {"ok": False, "error": "Gib x und y als Zahlen an."}, 400
    except Exception as exc:
        print(f"  [Fehler] virtual machine: {type(exc).__name__}")
        return {"ok": False, "error": Hinweis("Die virtual machine antwortet nicht.")}, 502
    if fertig.returncode != 0:
        meldung = fertig.stderr.decode("utf-8", "replace").strip()[:200]
        return {"ok": False, "error": meldung or "Das hat nicht geklappt."}, 400
    return {"ok": True}, 200


def _prune_uploads(folder: Path) -> None:
    """Laesst nur die juengsten Dateien liegen."""
    with contextlib.suppress(OSError):
        files = sorted(
            (item for item in folder.iterdir() if item.is_file()
             and not item.name.startswith(".aquaticy-private-")),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for old in files[KEEP_UPLOADS:]:
            with contextlib.suppress(OSError):
                old.unlink()


class TooLarge(ValueError):
    """Der Anfragekoerper sprengt die Grenze -- 413 statt 500."""


class BadRequest(ValueError):
    """Eine Anfrage, die so nicht gemeint sein kann -- 400 statt 500."""


class LeseZeitAbgelaufen(TimeoutError):
    """Der Koerper der Anfrage kam nicht rechtzeitig an -- 408.

    20.2.5: Eine eigene Klasse. Vorher bekam jeder TimeoutError diese Meldung, auch "Eine
    Chat-Antwort läuft noch" beim Loeschen des Kontos.
    """


def chat_markdown(title: str, entries: list[Any]) -> str:
    """Ein ganzer Chat als Markdown -- Frage als Ueberschrift, Antwort darunter.

    Markdown, weil die Antworten schon in Markdown geschrieben sind: jedes
    andere Format muesste sie umbauen und dabei etwas verlieren.
    """

    zeilen = [f"# {title or 'Chat'}", ""]
    for entry in entries:
        when = ""
        with contextlib.suppress(Exception):
            when = deutsche_zeit.aus_stempel(entry.created_at).strftime("%d.%m.%Y %H:%M")
        worte, dateien = zeigen(str(entry.question or ""))
        zeilen += [f"## {' '.join(worte.split()) or '(ohne Frage)'}", ""]
        if dateien:
            zeilen += [f"Angehängt: {', '.join(dateien)}", ""]
        if when:
            zeilen += [f"*{when}*", ""]
        zeilen += [str(entry.answer or "").strip(), ""]
    zeilen += ["---", "", "Aufgezeichnet von Aquaticy AI."]
    return "\n".join(zeilen)


def _design_style(design: dict[str, Any]) -> str:
    """Baut aus dem eigenen Design die CSS-Variablen fuer das <html>-Tag.

    Nur die Grundfarben -- den Rest (Kontrast der Knopfschrift, der helle
    Akzentton, die Schrift auf der Seitenleiste) rechnet das Skript beim
    Laden aus. Jede Farbe ist bereits geprueft (nur ``#rrggbb``), hier wird
    zur Sicherheit noch einmal auf genau dieses Muster geachtet.
    """
    import re as _re

    hexmuster = _re.compile(r"^#[0-9a-fA-F]{6}$")
    teile = []
    accent = str(design.get("accent") or "").strip().lower()
    bg = str(design.get("bg") or "").strip().lower()
    sidebar = str(design.get("sidebar") or "").strip().lower()
    if hexmuster.fullmatch(accent):
        teile += [f"--accent:{accent}", f"--accent-text:{accent}"]
    if hexmuster.fullmatch(bg):
        teile += [f"--bg:{bg}", f"--surface:{bg}"]
    if hexmuster.fullmatch(sidebar):
        teile += [f"--sidebar:{sidebar}"]
    return ";".join(teile)


_UI_CACHE: dict[str, Any] = {"entry": None}
_STATIC_CACHE: dict[str, bytes] = {}
_CACHE_LOCK = threading.Lock()


def ui_template() -> str:
    """Die Oberflaeche aus dem Speicher statt bei jedem Aufruf von der Platte (9.6.1).

    Neu gelesen wird nur, wenn sich die Datei geaendert hat -- wer an
    webui.html arbeitet, sieht seine Aenderung also weiterhin sofort.
    """
    try:
        stat = UI_FILE.stat()
        stempel = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        stempel = None
    with _CACHE_LOCK:
        eintrag = _UI_CACHE["entry"]
        if stempel is None or eintrag is None or eintrag[0] != (str(UI_FILE), stempel):
            eintrag = ((str(UI_FILE), stempel), UI_FILE.read_text(encoding="utf-8"))
            _UI_CACHE["entry"] = eintrag if stempel is not None else None
        return str(eintrag[1])


def _static_bytes(name: str) -> bytes:
    """Logo und Symbole -- einmal gelesen, danach aus dem Speicher (9.6.1)."""
    with _CACHE_LOCK:
        daten = _STATIC_CACHE.get(name)
    if daten is None:
        daten = (STATIC_DIR / name).read_bytes()
        with _CACHE_LOCK:
            _STATIC_CACHE[name] = daten
    return daten


def accepts_gzip(header: str) -> bool:
    """Nimmt der Browser gzip an? ("gzip;q=0" heisst ausdruecklich nein.)"""
    for teil in header.lower().split(","):
        name, _, rest = teil.strip().partition(";")
        if name.strip() in ("gzip", "*"):
            q = rest.strip()
            return not (q.startswith("q=") and q[2:].strip() in ("0", "0.0", "0.00", "0.000"))
    return False


def with_state(html: str, *, nonce: str = "") -> str:
    """Gibt der Seite den Zustand gleich mit auf den Weg.

    Zwei Gruende, das hier zu tun und nicht im Browser:

    * **Es blinkt nicht.** Wer das Erscheinungsbild erst per Skript setzt,
      sieht die Seite einen Wimpernschlag lang hell, bevor sie dunkel wird.
      Steht es im ausgelieferten HTML, ist sie von der ersten Zeile an
      richtig.
    * **Der Browser haelt nichts fest.** Er bekommt gesagt, was gilt. Was
      er selbst gespeichert haette, muesste man ihm glauben -- und das ist
      genau das, was hier nicht mehr passieren soll.
    """
    from aquaticy.uistate import defaults, wirksam

    if AUTH is not None and getattr(SESSION.current(), "account", None) is None:
        stand = defaults()
    else:
        try:
            stand = ui_state().read()
        except Exception:  # pragma: no cover
            stand = defaults()

    attrs = ""
    if stand.get("theme") in ("light", "dark"):
        attrs += f' data-theme="{stand["theme"]}"'
    if stand.get("palette"):
        attrs += f' data-palette="{stand["palette"]}"'

    if stand.get("palette") == "custom":
        stil = _design_style(stand.get("design") or {})
        if stil:
            attrs += f' style="{stil}"'

    if stand.get("fontsize") in ("small", "large"):
        attrs += f' data-fontsize="{stand["fontsize"]}"'
    sprache = "en" if stand.get("lang") == "en" else "de"
    html = html.replace('<html lang="de">', f'<html lang="{sprache}"{attrs}>', 1)

    koerper = ["start"]
    if stand.get("mode") == "code":
        koerper.append("code-mode")
    if stand.get("effort") == "xhigh":
        koerper.append("extra-high")
    if wirksam(stand).get("denken"):
        koerper.append("denken")
    html = html.replace('<body class="start">', f'<body class="{" ".join(koerper)}">', 1)

    roh = json.dumps(stand, ensure_ascii=False).replace("</", "<\\/")
    texte = json.dumps(webview.start_texts(), ensure_ascii=False).replace("</", "<\\/")
    boot = (
        f"window.__AQUATICY_STATE__ = {roh};"
        f"window.__AQUATICY_VERSION__ = {json.dumps(VERSION_LABEL)};"
        # Neuere Version installiert, aber dieser Prozess laeuft noch mit der alten (15.0.0).
        f"window.__AQUATICY_INSTALLED__ = {json.dumps(installed_version())};"

        f"window.__AQUATICY_INTERNAL__ = {json.dumps(INTERNAL)};"

        f"window.__AQUATICY_MAPS__ = {json.dumps(maps_fuer_seite())};"

        f"window.__AQUATICY_TEXTS__ = {texte};"
    )
    marke = f' nonce="{nonce}"' if nonce else ""
    html = html.replace("<script>", f"<script{marke}>{boot}</script>\n<script{marke}>", 1)
    return html


def fuer_seite(visuals: Any) -> list[Any]:
    """Bilder und Karten einer Antwort, wie die Oberflaeche sie braucht.

    Eine Karte merkt sich nur Start und Ziel. Zu welcher Website ihr Knopf fuehrt, sagt erst hier
    das Add-on: Wer die Adresse aendert, dessen alte Karten gehen mit (21.2.0).
    """
    fertig: list[Any] = []
    basis = None
    for v in visuals or []:
        if isinstance(v, dict) and v.get("kind") == "karte":
            basis = maps_fuer_seite() if basis is None else basis
            v = {**v, "basis": basis}
        elif isinstance(v, dict) and v.get("captured_at"):
            v = {**v, "captured_text": webview.iso_moment_text(v.get("captured_at"))}
        fertig.append(v)
    return fertig


def maps_fuer_seite() -> str:
    """Die Maps-Website dieses Kontos -- leer, wenn das Add-on aus ist (21.2.0)."""
    from aquaticy import maps

    with contextlib.suppress(Exception):
        settings = SESSION.settings()
        return maps.adresse(settings) if maps.an(settings) else ""
    return ""


def installed_version() -> str:
    """Die installierte Version, wenn sie von der laufenden abweicht -- sonst ""."""
    from aquaticy.old_server import installed_label

    installiert = installed_label()
    return installiert if installiert and installiert != VERSION_LABEL else ""


def same_secret(candidate: str, secret: str) -> bool:
    """Zeitkonstanter Vergleich zweier Zugangswoerter.

    Ueber Bytes, nicht ueber str: `compare_digest` lehnt Zeichenketten mit
    Nicht-ASCII rundheraus ab. Ein Zugangswort wie "grün" haette damit jeden
    Vergleich zum Fehler gemacht -- auch den mit dem richtigen Wort.
    """
    return secrets.compare_digest(
        candidate.encode("utf-8", "surrogateescape"),
        secret.encode("utf-8", "surrogateescape"),
    )


_QUANT_AUFTRAG: Any = None


def _quant_auftrag() -> Any:
    """Der eine Quantisier-Auftrag des Servers (18.1.1) -- erst beim ersten Gebrauch."""
    global _QUANT_AUFTRAG
    if _QUANT_AUFTRAG is None:
        from aquaticy.quantisierung import Auftrag

        _QUANT_AUFTRAG = Auftrag()
    return _QUANT_AUFTRAG


def _lokales_hauptmodell(settings: Settings) -> str:
    """Das Hauptmodell, wenn es bei Ollama laeuft -- sonst ""."""
    from aquaticy.config import provider_of

    modell = str(settings.model or "").strip()
    return modell if provider_of(modell) in ("ollama", "ollama_chat") else ""


def quantisieren_stand(settings: Settings) -> dict[str, Any]:
    """GET /api/quantize: Stand des Auftrags und ob das Hauptmodell lokal laeuft."""
    from aquaticy.quantisierung import STUFEN

    return {"ok": True, "lokal": bool(_lokales_hauptmodell(settings)),
            "hauptmodell": settings.model, "stufe": settings.quantization,
            "stufen": dict(STUFEN), **_quant_auftrag().zustand()}


def quantisieren_starten(settings: Settings, daten: dict[str, Any]) -> dict[str, Any]:
    """POST /api/quantize: Verkleinert das lokale Hauptmodell. Raises: QuantError."""
    from aquaticy.quantisierung import QuantError

    if str(daten.get("action") or "") != "start":
        raise QuantError("Unbekannte Aktion.")
    modell = _lokales_hauptmodell(settings)
    if not modell:
        raise QuantError("Quantisieren geht nur mit einem lokalen Modell (Ollama). Wähl zuerst "
                         "ein lokales Hauptmodell.")
    stufe = str(daten.get("stufe") or settings.quantization or "").strip()
    anbieter, _, name = modell.partition("/")
    stand = _quant_auftrag().starten(name, stufe, settings.ollama_base(modell), anbieter)
    return {"ok": True, **stand}


def unsloth_stand(session: Any) -> dict[str, Any]:
    """GET /api/unsloth (21.0.0): Einrichtung, Modelle und Auswahl fuer Bilder und Videos.

    Wie Secure Pro nur fuer den Besitzer: Es ist ein Programm auf seinem Rechner.
    """
    if not host_feature_owner(session):
        return {"ok": True, "erlaubt": False}
    from aquaticy import unsloth_modelle, unsloth_setup, unsloth_studio
    from aquaticy.unsloth_texte import englisch

    data_dir = get_settings().data_dir
    studio = unsloth_studio.studio(data_dir)
    einrichtung, laden = unsloth_setup.stand(data_dir), studio.vorbereitung.zustand()
    for stand in (einrichtung, laden):
        stand.update({f"{name}_en": englisch(stand[name])
                      for name in ("schritt", "fehler", "hindernis", "hinweis")
                      if stand.get(name)})
    if laden.get("gescheitert"):
        laden["gescheitert_en"] = {m: englisch(f) for m, f in laden["gescheitert"].items()}
    katalog = studio.katalog() if einrichtung["eingerichtet"] else {}
    karte = bool(katalog.get("beschleunigt"))
    return {
        "ok": True, "erlaubt": True, "einrichtung": einrichtung,
        "modelle": {art: [{**m, **unsloth_modelle.angaben(m["id"]), "da": studio.da(m["id"])}
                          for m in studio.modelle(art)] if katalog else []
                    for art in unsloth_studio.WEGE},
        "wahl": {art: studio.standard(art) for art in unsloth_studio.WEGE},
        "sprache": {
            "modelle": {art: [{
                "id": k, "name": m.name, "gb": m.gb, "satz": m.satz, "satz_en": m.satz_en,
                "karte": m.karte, "da": studio.sprache.da(k),
                "empfohlen": k == unsloth_modelle.empfohlen(art, karte),
                "stimmen": [{"id": s.kennung, "name": s.name, "frau": s.frau} for s in m.stimmen],
                "sprecher": studio.sprache.sprecher(k),
            } for k, m in unsloth_modelle.SPRACHE.items() if m.art == art] if katalog else []
                for art in unsloth_modelle.SPRACH_ARTEN},
            # Auch, wenn es nicht installiert ist: Wer eines zum Zuhoeren gewaehlt hat, will nicht,
            # dass still der Browser zuhoert.
            "wahl": {art: studio.sprache.wahl(art) for art in unsloth_modelle.SPRACH_ARTEN}},
        "geprueft": bool(session.settings().legal_guard),
        "laden": laden,
        "gpu": str(katalog.get("gpu") or ""), "vram": float(katalog.get("vram") or 0),
        "beschleunigt": bool(katalog.get("beschleunigt")), "video": bool(katalog.get("video")),
    }


def unsloth_tun(session: Any, daten: dict[str, Any]) -> dict[str, Any]:
    """POST /api/unsloth: einrichten, abbrechen, entfernen und die Modelle. Raises: RuntimeError.

    "laden" installiert ein Modell, "loeschen" deinstalliert es, "waehlen" macht ein installiertes
    zum Standard (21.1.4) und "sprecher" waehlt die Stimme eines Sprachmodells.
    """
    from aquaticy import unsloth_setup, unsloth_studio
    from aquaticy.unsloth_modelle import SPRACH_ARTEN

    data_dir = get_settings().data_dir
    studio = unsloth_studio.studio(data_dir)
    aktion = str(daten.get("action") or "")
    art, modell = str(daten.get("art") or ""), str(daten.get("modell") or "").strip()
    if aktion in ("einrichten", "waehlen", "laden") and unsloth_setup.abgeschaltet():
        raise unsloth_setup.SetupFehler("Bilder und Videos sind abgeschaltet (AQUATICY_UNSLOTH=0).")
    if aktion == "einrichten":
        grund = unsloth_setup.hindernis(data_dir)
        if grund:
            raise unsloth_setup.SetupFehler(grund)
        with studio.ruhe():
            unsloth_setup.im_hintergrund(data_dir)
    elif aktion == "abbrechen":
        # Beim Nachruesten der Sprache laeuft beides: Die Einrichtung hoert auf, und das Laden auch.
        if not unsloth_setup.abbrechen(data_dir) or studio.vorbereitung.zustand()["laeuft"]:
            studio.vorbereitung.abbrechen(modell)
    elif aktion == "entfernen":
        with studio.ruhe():
            unsloth_setup.entfernen(data_dir)
    elif aktion == "waehlen":
        (studio.sprache if art in SPRACH_ARTEN else studio).waehlen(art, modell)
    elif aktion == "laden":
        studio.pruefe(art, modell)
        from aquaticy.bilder_chat import ollama_frei, studio_mit_platz

        settings = get_settings()
        studio_mit_platz(settings)
        if art in SPRACH_ARTEN:  # Klein: Ollama weicht nur, wenn es eng wird.
            studio.vorbereitung.starten(art, modell)
        else:
            studio.vorbereitung.starten(art, modell, lambda: ollama_frei(settings))
    elif aktion == "loeschen":
        studio.loeschen(art, modell)
        if art in SPRACH_ARTEN:
            if studio.sprache.wahl(art) == modell:
                studio.sprache.waehlen(art, "")
        else:  # Manche Modelle erstellen Bilder und bearbeiten sie auch.
            for eine in unsloth_studio.WEGE:
                if studio.wahl(eine) == modell:  # Ein anderes installiertes springt ein.
                    studio.waehlen(eine, next(
                        (m for m in studio.installiert(eine) if m != modell), ""))
    elif aktion == "sprecher":
        studio.sprache.sprecher_waehlen(modell, str(daten.get("stimme") or ""))
    else:
        raise unsloth_setup.SetupFehler("Unbekannte Aktion.")
    return unsloth_stand(session)


def video_bereich(kopf: str, laenge: int) -> tuple[int, int] | None:
    """Der gewuenschte Ausschnitt aus ``Range: bytes=a-b`` -- oder None: die ganze Datei.

    Raises: ValueError, wenn der Ausschnitt hinter dem Ende liegt (dann gilt 416).
    """
    treffer = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", kopf.strip())
    if treffer is None or not (treffer.group(1) or treffer.group(2)):
        return None
    if not treffer.group(1):  # die letzten n Bytes
        anfang, ende = max(0, laenge - int(treffer.group(2))), laenge - 1
    else:
        anfang = int(treffer.group(1))
        ende = min(int(treffer.group(2) or laenge - 1), laenge - 1)
    if anfang > ende:
        raise ValueError("Der Ausschnitt liegt hinter dem Ende.")
    return anfang, ende


class Handler(BaseHTTPRequestHandler):
    """Sehr kleiner Router -- eine Handvoll Endpunkte."""

    server_version = "Aquaticy"
    sys_version = ""

    _retry_after: int = 0

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(REQUEST_READ_TIMEOUT)

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        try:
            urlsplit(self.path)

            self._body_length(MAX_BODY_BYTES * 2)
        except (BadRequest, TooLarge) as exc:
            self._reject_body(exc)
            return False
        except ValueError:
            self._reject_body(BadRequest("Ungültiger Anfragepfad."))
            return False
        return True

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def send_response(self, code: int, message: str | None = None) -> None:
        self.responded = True
        super().send_response(code, message)

    def end_headers(self) -> None:
        """Sicherheitskopfzeilen gelten fuer HTML, JSON, Downloads und SSE.

        XSS-Schutz (seit 9.5.18 strenger): Skripte laufen nur mit der Nonce
        dieser einen Antwort -- ein eingeschleustes ``<script>`` oder ein
        ``onerror=`` wird vom Browser nicht ausgefuehrt, selbst wenn es
        irgendwo durch die Maskierung rutschen sollte. Ohne Seite (JSON, SSE,
        Downloads) gibt es gar keine erlaubten Skripte.
        """
        nonce = getattr(self, "_csp_nonce", "")
        skripte = f"'self' 'nonce-{nonce}'" if nonce else "'none'"
        # 21.2.0: Eingebettet wird nur die Karte von der hinterlegten Maps-Website.
        karten = str(getattr(self, "_csp_karten", "") or "'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

        self.send_header("Permissions-Policy", "camera=(), microphone=(self), geolocation=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        if self._https():
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            f"default-src 'self'; script-src {skripte}; script-src-attr 'none'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; "
            f"connect-src 'self'; object-src 'none'; frame-src {karten}; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )
        super().end_headers()

    def _guarded(self, handler: Any) -> None:
        """Faengt alles ab, was in einer Route schiefgeht.

        Ohne das druckt die Standardbibliothek eine seitenlange Ablaufverfolgung
        in die Konsole, und der Browser bekommt gar nichts -- er versucht es
        dann immer wieder. Eine Zeile im Terminal und ein 500 sind brauchbarer.
        """
        self.responded = False
        self.__dict__.pop("_pending_headers", None)

        self._retry_after = 0
        route = self._route()
        client = self._client_ip()
        weitergereicht = bool(getattr(self, "_cluster_user", ""))

        gezaehlt = route not in STATIC_FILES and not weitergereicht
        if gezaehlt and not ADDRESS_LIMIT.allow(client):
            self._zu_viele(ADDRESS_LIMIT.retry_after(client))
            return
        account = self._account()

        schluessel = f"konto:{account.id}" if account is not None else f"ip:{client}"
        # 17.3.1: Die Bestaetigung "Antwort gesehen" kommt nach jeder Antwort und loescht nur die
        # eigene Marke -- sie zaehlt nicht gegen die Grenze je Konto (die je Adresse gilt weiter).
        bestaetigung = self.command == "POST" and route == "/api/runstate"
        if gezaehlt and not bestaetigung and not REQUEST_LIMIT.allow(schluessel):
            self._zu_viele(REQUEST_LIMIT.retry_after(schluessel))
            return
        public = route in {
            "/",
            "/index.html",
            "/api/auth/status",
            "/api/consent",
            "/api/auth/register",
            "/api/auth/login",

            "/api/auth/challenge",

            "/api/auth/logout",
        }
        if AUTH is not None and route.startswith("/api/") and not public and account is None:
            self._json({"error": "Melde dich an."}, 401)
            return
        if (self.command == "POST" and AIGUARD is not None and account is not None
                and route not in POST_WHEN_BANNED):
            sperre = AIGUARD.is_banned(user_id=account.id, ip=client)
            if sperre is not None:
                from aquaticy.aiguard import BANNED_MESSAGE, ban_info

                self._json({"error": BANNED_MESSAGE, "code": "banned",
                            "ban": ban_info(sperre)}, 403)
                return
        if account is not None and self._cluster_dispatch(route, account, weitergereicht):
            return
        previous = getattr(_REQUEST, "session", None)
        if account is not None:
            _REQUEST.session = SESSIONS.get(account)
        try:
            base = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
            chat_route = route in {"/api/chat", "/api/chats", "/api/clear", "/api/open",
                                  "/api/features", "/api/btw",
                                  "/api/run", "/api/runstate", "/api/stop", "/api/answer",
                                  "/api/command", "/api/chat-edit", "/api/chatexport"}
            # 17.3.1: "Antwort gesehen" gilt dem Konto, nicht einem Chat. Auf Vercel kennt eine
            # andere Instanz den neuen, noch leeren Chat nicht -- dann kam hier 400.
            chat_route = chat_route and not (self.command == "POST" and route == "/api/runstate")
            _REQUEST.session = base.resolve_chat(
                self.headers.get("X-Aquaticy-Chat", "") if chat_route else "",
                neu_erlaubt=route in {"/api/chat", "/api/clear", "/api/open", "/api/chats"})
            handler()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except LeseZeitAbgelaufen:
            self.close_connection = True
            if not self.responded:
                with contextlib.suppress(OSError):
                    self._json({"error": "Die Anfrage wurde nicht rechtzeitig übertragen."}, 408)
        except TimeoutError as exc:
            self.close_connection = True
            if not self.responded:
                print(f"  [Fehler] {self.command}: {type(exc).__name__}")
                with contextlib.suppress(OSError):
                    self._error(500)
        except TooLarge as exc:
            if not self.responded:
                with contextlib.suppress(OSError):
                    self._json({"error": str(exc)}, 413)
        except BadRequest as exc:
            if not self.responded:
                with contextlib.suppress(OSError):
                    self._json({"error": str(exc)}, 400)
        except KdfBusy as exc:
            # 18.2.2: Zu viele Anmeldungen rechnen gerade ihr Passwort -- 503 statt 500.
            # 19.0.1: mit der eigenen Meldung und Retry-After (_json ersetzte jede Meldung ab
            # 500 durch den allgemeinen Fehlertext).
            if not self.responded:
                with contextlib.suppress(OSError):
                    self._retry_after = 5
                    self._send(503, json.dumps({"error": str(exc)}, ensure_ascii=False).encode(),
                               "application/json")
        except Exception as exc:
            print(f"  [Fehler] {self.command}: {type(exc).__name__}")
            if not self.responded:
                with contextlib.suppress(OSError):
                    self._error(500)
        finally:
            if previous is None:
                with contextlib.suppress(AttributeError):
                    del _REQUEST.session
            else:
                _REQUEST.session = previous

    def _cluster_dispatch(self, route: str, account: Account, weitergereicht: bool) -> bool:
        """Reicht die Anfrage an den Heimserver des Kontos weiter.

        Returns: True, wenn hier nichts mehr zu tun ist (weitergereicht oder
        abgewiesen); False, wenn dieser Server die Anfrage selbst bedient.
        """
        verbund = CLUSTER
        if verbund is None or not verbund.joined:
            return False
        if weitergereicht:
            if verbund.is_home(account.id):
                start_user_scheduler(account)
                return False

            body = b'{"error": "Versuch es gleich noch einmal."}'
            self.send_response(409)
            self.send_header(cluster.MOVED_HEADER, "moved")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return True
        if (route in CLUSTER_LOCAL or route in STATIC_FILES or route in LEGAL_ROUTES
                or route in HOME_CA_ROUTES or route.startswith("/cluster/")):
            return False

        if not self._authorized():
            self._deny()
            return True
        try:
            body = self._read_body(MAX_BODY_BYTES)
        except (BadRequest, TooLarge, TimeoutError) as exc:
            self._reject_body(exc)
            return True

        direkt = self._client_ip()
        try:
            if verbund.forward(self, account.id, body, self._https(), direkt):
                return True
            if not verbund.is_home(account.id):
                raise cluster.ClusterError("Dieses Konto hat einen anderen Heimserver.")
        except Exception as exc:  # pragma: no cover
            print(f"  [Verbund] Weiterleitung: {type(exc).__name__}: {exc}")
            if self.responded:
                self.close_connection = True
                return True
            if isinstance(exc, cluster.ForwardingError):
                self._json({"error": Hinweis(str(exc))}, 503)
                return True
            self._json({"error": Hinweis("Der Heimserver ist gerade nicht erreichbar. "
                                         "Versuch es später noch einmal.")}, 503)
            return True

        self.rfile = io.BytesIO(body)
        return False

    def _cluster_route(self) -> None:
        """/cluster/... -- Aufrufe anderer Server, nicht des Browsers."""
        self.responded = False
        verbund = CLUSTER
        route = self._route()
        direkt = str(self.client_address[0] if self.client_address else "")
        if verbund is None or not verbund.enabled:
            self._json({"error": "Kein Verbund."}, 404)
            return
        if self.command == "GET" and route == "/cluster/info":
            if not CLUSTER_HELLO_LIMIT.allow(direkt):
                self._json({"error": "Zu viele Anfragen."}, 429)
                return
            self._json(verbund.beacon())
            return
        if self.command != "POST":
            self._json({"error": "unbekannter Pfad"}, 404)
            return
        if route == "/cluster/tunnel":
            self._cluster_tunnel(verbund, direkt)
            return
        grenze = MAX_BODY_BYTES * 2 if route == "/cluster/proxy" else 4 * cluster.CHUNK
        try:
            daten = self._read_body(grenze)
        except (BadRequest, TooLarge, TimeoutError) as exc:
            self._reject_body(exc)
            return
        try:
            if route == "/cluster/rpc":
                self._send(200, verbund.handle_rpc(daten, direkt), "application/octet-stream")
            elif route == "/cluster/proxy":
                self._cluster_proxy(verbund, daten, direkt)
            elif route in ("/cluster/hello", "/cluster/hello-status", "/cluster/hello-join",
                           "/cluster/hello-reveal"):
                if not CLUSTER_HELLO_LIMIT.allow(direkt):
                    self._json({"error": "Zu viele Anfragen."}, 429)
                    return
                try:
                    from aquaticy.jsonutil import JsonDepthError, loads

                    anfrage = loads(daten or b"{}")
                except (JsonDepthError, RecursionError) as exc:
                    raise BadRequest("Die Anfrage ist zu stark verschachtelt.") from exc
                except ValueError:
                    anfrage = {}
                if not isinstance(anfrage, dict):
                    anfrage = {}
                handler = {"/cluster/hello": verbund.handle_hello,
                           "/cluster/hello-reveal": verbund.hello_reveal,
                           "/cluster/hello-status": verbund.hello_status,
                           "/cluster/hello-join": verbund.hello_join}[route]
                self._json(handler(anfrage, direkt))
            else:
                self._json({"error": "unbekannter Pfad"}, 404)
        except BadRequest as exc:
            self._reject_body(exc)
        except (cluster.ClusterError, ValueError, RecursionError, binascii.Error) as exc:
            if not self.responded:
                self._json({"error": str(exc) if isinstance(exc, cluster.ClusterError)
                            else "Ungültige Anfrage."}, 403)

    def _cluster_tunnel(self, verbund: Any, direkt: str) -> None:
        """Serverlast aufteilen: der Master will an den rpc-server dieses Servers.

        Die Verbindung wird selbst zum Tunnel (aquaticy/sharding.py) und bleibt
        offen, solange llama-server auf dem Master sie braucht.
        """
        from aquaticy import sharding

        try:
            daten = self._read_body(64 * 1024)
        except (BadRequest, TooLarge, TimeoutError) as exc:
            self._reject_body(exc)
            return
        try:
            port = SHARDING.rpc_port() if SHARDING is not None else 0
            sharding.serve_tunnel(self, verbund, port, daten, direkt)
        except (cluster.ClusterError, ValueError, RecursionError, binascii.Error,
                OSError) as exc:
            if not self.responded:
                with contextlib.suppress(OSError):
                    self._json({"error": str(exc) if isinstance(exc, cluster.ClusterError)
                                else "Kein Tunnel."}, 403)
            self.close_connection = True

    def _cluster_proxy(self, verbund: Any, daten: bytes, direkt: str) -> None:
        """Heimserver: bedient eine weitergereichte Anfrage wie eine eigene.

        Die ganze HTTP-Antwort -- Kopf und Inhalt, auch ein laufender Chat --
        geht verschluesselt in Stuecken zurueck; der Eingang schreibt sie
        unveraendert an den Browser.
        """
        from http.client import HTTPMessage

        anfrage, nonce, key = verbund.open_proxy(daten, direkt)
        salz = secrets.token_bytes(16)
        roh = self.wfile
        roh.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/octet-stream\r\n"
                  b"Cache-Control: no-store\r\nConnection: close\r\n"
                  b"X-Aquaticy-Salt: " + base64.b64encode(salz) + b"\r\n\r\n")
        roh.flush()
        self.responded = True
        strom = cluster.FrameWriter(roh, key, salz, f"stream:{nonce}")
        kopf = HTTPMessage()
        for eintrag in anfrage.get("h") or []:
            if isinstance(eintrag, list) and len(eintrag) == 2:
                kopf[str(eintrag[0])[:200]] = str(eintrag[1])[:8000]
        koerper = base64.b64decode(str(anfrage.get("b") or ""))
        kopf["Content-Length"] = str(len(koerper))
        methode = str(anfrage.get("m", "GET")).upper()
        ausfuehren = {"GET": self.do_GET, "POST": self.do_POST, "DELETE": self.do_DELETE,
                      "HEAD": self.do_HEAD}.get(methode)
        self.command, self.path, self.headers = methode, str(anfrage.get("p", "/")), kopf
        self.rfile = io.BytesIO(koerper)
        self.client_address = (str(anfrage.get("ip", "")), 0)
        self._cluster_user = str(anfrage["u"])
        self._cluster_https = bool(anfrage.get("https"))

        self.wfile = cast(Any, strom)
        try:
            if ausfuehren is None:
                self.send_response(405)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                ausfuehren()
        finally:
            strom.end()
            self.wfile = roh
            self.close_connection = True

    def _queue_header(self, name: str, wert: str) -> None:
        """Eine Kopfzeile fuer die naechste Antwort (etwa ein Cookie, 9.6.9 Luna)."""
        if not isinstance(self.__dict__.get("_pending_headers"), list):
            self._pending_headers: list[tuple[str, str]] = []
        self._pending_headers.append((name, wert))

    def _flush_headers(self) -> None:
        for name, wert in self.__dict__.pop("_pending_headers", None) or ():
            self.send_header(name, wert)

    def _fetch_metadata_expected(self) -> bool:
        """Schickt ein Browser hier ``Sec-Fetch-*``? Bei https und localhost ja --
        bei http im Heimnetz nicht, dort zaehlt es fuer den Fingerabdruck nicht."""
        if self._https():
            return True
        host = (self.headers.get("Host") or "").strip().lower()
        name = host.split("]", 1)[0] + "]" if host.startswith("[") else host.rsplit(":", 1)[0]
        return (name in {"localhost", "[::1]"} or name.startswith("127.")
                or name.endswith(".localhost"))

    def _bot_keys(self, geraet: Any, neue_kennung: bool) -> tuple[str, ...]:
        """Woran ein Client fuer den Anmeldeschutz wiedererkannt wird: Adresse und,
        wenn er schon eine hat, seine Geraete-Kennung (nur als Hash)."""
        schluessel = [f"ip:{botguard.address_key(self._client_ip())}"]
        kennung = str(getattr(geraet, "cookie_hash", "") or "")
        if kennung and not neue_kennung:
            schluessel.append(f"dev:{kennung}")
        return tuple(schluessel)

    def _bot_gate(self, payload: dict[str, Any], geraet: Any, neue_kennung: bool) -> bool:
        """Die Risikozahl vor dem Passwort (12.0.0 Terra, aquaticy/botguard.py).

        Returns: True -- weiter zum Passwort. False -- schon beantwortet: mit
        einer Aufgabe "Bestaetige, dass du ein Mensch bist" (428) oder
        abgewiesen (429, ohne Passwortpruefung).
        """
        schluessel = self._bot_keys(geraet, neue_kennung)
        mensch = payload.get("human")
        mensch_ok = (isinstance(mensch, dict) and botguard.check(mensch, ("human",))
                     and botguard.human_track(mensch.get("track")))

        beweis_ok = mensch_ok or botguard.check(payload.get("proof"), ("visit",))
        skript = bool(botguard.fingerprint(self.headers, beweis_ok,
                                           payload.get("webdriver") is True,
                                           self._fetch_metadata_expected()))

        gesperrt = BOT_BANS.remaining(*schluessel[1:])
        if skript:
            gesperrt = max(gesperrt, BOT_BANS.remaining(schluessel[0]))
        if gesperrt:
            self._abgewiesen(gesperrt)
            return False
        neu = True
        if AUTH is not None:
            with contextlib.suppress(Exception):
                neu = not AUTH.seen_device_for_login(str(payload.get("email", "")), geraet)
        zahl = botguard.score(skript, BOT_FAILS.count(*schluessel), neu)
        urteil = botguard.verdict(zahl)
        if urteil == botguard.DROPPED:
            BOT_FAILS.add(*schluessel)
            BOT_BANS.ban(*schluessel)
            self._abgewiesen(botguard.BAN_SECONDS)
            return False
        if urteil == botguard.CHALLENGE and not mensch_ok:
            self._json({"ok": False, "challenge": botguard.issue("human"),
                        "error": "Bestätige kurz, dass du ein Mensch bist."}, 428)
            return False
        return True

    def _abgewiesen(self, sekunden: int) -> None:
        """429 fuer einen abgewiesenen Client -- mit der Zeit, bis er es wieder darf."""
        self._retry_after = max(1, int(sekunden))
        minuten = max(1, math.ceil(sekunden / 60))
        wann = "einer Minute" if minuten == 1 else f"{minuten} Minuten"
        self._json({"ok": False, "code": "dropped",
                    "error": "Zu viele verdächtige Anmeldeversuche von hier. Versuch es in "
                             f"{wann} noch einmal."}, 429)

    def _zu_viele(self, sekunden: int) -> None:
        """429 mit ``Retry-After``: die Seite wartet so lange und fragt dann noch einmal.

        18.1.1: Laedt ein Mensch die Seite selbst (etwa nach dem Anmelden), bekommt er eine
        Seite, die nach der Wartezeit von selbst neu laedt -- vorher stand dort roh das JSON.
        Die Grenze selbst bleibt, wie sie ist.
        """
        self._retry_after = max(1, min(int(sekunden or 1), 60))
        if self._wants_page():
            body = error_page(429, self._retry_after, self._auf_englisch())
            self.send_response(429)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Retry-After", str(self._retry_after))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self._inhalt(body)
            return
        self._json({"error": "Zu viele Anfragen. Warte kurz."}, 429)

    def _inhalt(self, daten: bytes) -> None:
        """Der Inhalt einer Antwort. Auf HEAD folgen nach HTTP nur Kopfzeilen."""
        if self.command != "HEAD":
            self.wfile.write(daten)

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if status in (429, 503) and self._retry_after:
            self.send_header("Retry-After", str(self._retry_after))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._flush_headers()
        self.end_headers()
        self._inhalt(body)

    def _abspielen(self, daten: bytes, typ: str) -> None:
        """21.0.0: Ein Video oder eine Audiodatei (21.1.4) aus dem Chat, auf Wunsch in Stuecken.

        Safari spielt ohne Antwort 206 gar nichts ab, und ueberall sonst liesse sich nicht spulen.
        """
        try:
            bereich = video_bereich(self.headers.get("Range") or "", len(daten))
        except ValueError:
            self._send(416, b"", typ)
            return
        self.send_response(200 if bereich is None else 206)
        self.send_header("Content-Type", typ)
        self.send_header("Accept-Ranges", "bytes")
        if bereich is not None:
            self.send_header("Content-Range", f"bytes {bereich[0]}-{bereich[1]}/{len(daten)}")
            daten = daten[bereich[0]:bereich[1] + 1]
        self.send_header("Content-Length", str(len(daten)))
        self.send_header("Cache-Control", "no-store")
        self._flush_headers()
        self.end_headers()
        self._inhalt(daten)

    def _anhang(self, name: str, daten: bytes, hinweis: str = "") -> None:
        """Reicht eine Datei heraus -- immer als Anhang, nie zum Anzeigen im Browser."""
        self.send_response(200)
        if hinweis:
            self.send_header("X-Aquaticy-Hinweis", quote(hinweis))
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", anhang_kopf(name))
        self.send_header("Content-Length", str(len(daten)))
        self.send_header("Cache-Control", "no-store")
        self._flush_headers()
        self.end_headers()
        self._inhalt(daten)

    def _sprache(self, route: str) -> None:
        """Vorlesen und Zuhoeren mit den Modellen auf diesem Rechner (21.1.2). Nur der Besitzer.

        Weder der Text noch der Ton stehen in einem Protokoll oder liegen auf der Platte. Geht es
        gerade nicht, sagt ``code``, woran es liegt: Dann nimmt die Seite die Stimme des Browsers.
        """
        from aquaticy import unsloth_studio
        from aquaticy.bilder_chat import studio_mit_platz
        from aquaticy.unsloth_sprache import MAX_AUFNAHME
        from aquaticy.unsloth_texte import Meldung
        from aquaticy.weltsprachen import sprache_von

        sitzung = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
        if not host_feature_owner(sitzung):
            nein = Meldung("Das kann nur der Besitzer.")
            self.close_connection = True  # Die Aufnahme liest niemand mehr.
            self._json({"ok": False, "error": str(nein), "error_en": nein.en}, 403)
            return
        sprache = studio_mit_platz(get_settings()).sprache
        frage = parse_qs(urlsplit(self.path).query)
        lang = "en" if (frage.get("lang") or [""])[0] == "en" else "de"
        try:
            if route == "/api/mitschreiben":
                aufnahme = self._read_body(MAX_AUFNAHME)
                self._json({"ok": True, "text": sprache.mitschreiben(aufnahme, lang)})
                return
            daten = self._read_json(limit=AUTH_BODY_BYTES)
            if daten.get("action") == "aufwaermen":
                self._json({"ok": True, "bereit": sprache.aufwaermen()})
                return
            text = str(daten.get("text") or "")
            # Ein kurzer Satz verraet seine Sprache nicht immer. Der Anfang der Antwort hilft.
            erkannt = sprache_von(str(daten.get("probe") or "")[:600] or text) or lang
            modell = str(daten.get("modell") or "")
            if not sprache.spricht(erkannt, modell):
                nein = Meldung("Diese Stimme spricht die Sprache der Antwort nicht.")
                self._json({"ok": False, "code": "andere_sprache", "lang": erkannt,
                            "error": str(nein), "error_en": nein.en}, 409)
                return
            ton = sprache.sprechen(text, erkannt, modell, str(daten.get("stimme") or ""))
        except Meldung as exc:
            belegt = isinstance(exc, unsloth_studio.Beschaeftigt)
            self._json({"ok": False, "code": "belegt" if belegt else "gescheitert",
                        "error": str(exc), "error_en": exc.en}, 409)
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(ton)))
        self.send_header("Cache-Control", "no-store")
        self._flush_headers()
        self.end_headers()
        self._inhalt(ton)

    def _chat_file(self, kennung: str) -> None:
        """20.3.0: Eine Datei, die Aquaticy in den Chat gelegt hat (aquaticy/dateien.py)."""
        from aquaticy import dateien

        datei = dateien.laden(SESSION.settings().data_dir, kennung)
        if datei is None:
            self._json({"error": "Diese Datei gibt es nicht mehr."}, 404)
            return
        self._anhang(*datei)

    def _answer_file(self, payload: dict[str, Any]) -> None:
        """20.3.0: Eine Antwort als PDF, Word, Text oder Tabelle -- wird nirgends gespeichert."""
        from aquaticy import dateien

        ende, text = str(payload.get("format") or ""), str(payload.get("text") or "")
        if ende not in ("pdf", "docx", "xlsx", "txt", "md"):
            self._json({"error": "Dieses Format gibt es nicht."}, 400)
            return
        if len(text) > 300_000:
            self._json({"error": "Der Text ist zu lang."}, 413)
            return
        wunsch = dateien.Wunsch(ende, str(payload.get("question") or "")[:300])
        try:
            inhalt = text if ende == "md" else dateien.aus_antwort(text, wunsch)[1]
            if ende == "xlsx" and not inhalt:
                raise dateien.DateiFehler("In dieser Antwort steht keine Tabelle.",
                                          "There is no table in this answer.")
            fertig = dateien.erstellen(dateien.name_fuer(wunsch, ende, inhalt), inhalt,
                                       sprache="en" if payload.get("lang") == "en" else "de")
        except ValueError as exc:
            self._json({"error": dateien.warum(exc, payload.get("lang") == "en")}, 400)
            return
        # 20.4.1: Fehlt ein Emoji, faellt das nicht ins Gewicht. Fehlt Schrift, sagt es die Seite.
        self._anhang(fertig.name, fertig.daten,
                     fertig.hinweis if any(map(str.isalpha, fertig.hinweis.partition(": ")[2]
                                               .partition(".")[0])) else "")

    def _json(self, payload: dict[str, Any], status: int = 200) -> None:
        if isinstance(payload, dict) and isinstance(payload.get("error"), str):
            allgemein = status >= 500 and not isinstance(payload["error"], Hinweis)
            payload = {**payload, "error": GENERIC_ERROR if allgemein
                       else public_error(scrub_error(payload["error"]))}
        self._send(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json")

    def _wants_page(self) -> bool:
        """Ruft ein Mensch die Adresse im Browser auf (statt die Seite per Skript)?"""
        route = self._route()
        return (self.command in ("GET", "HEAD") and not route.startswith(("/api/", "/cluster/"))
                and "text/html" in (self.headers.get("Accept") or ""))

    def _error(self, status: int, message: str = "") -> None:
        """Fehler als Seite fuer den Browser oder als JSON fuer die Oberflaeche."""
        if self._wants_page():
            body = error_page(status, englisch=self._auf_englisch())
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self._inhalt(body)
            return
        self._json({"error": message or GENERIC_ERROR}, status)

    def _json_cookie(
        self, payload: dict[str, Any], name: str, value: str, max_age: int | None,
        status: int = 200,
        extra: tuple[tuple[str, str, int], ...] = (),
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")

        for extra_name, extra_value, extra_age in extra:
            self._set_cookie(extra_name, extra_value, extra_age)
        self._set_cookie(name, value, max_age)
        self.end_headers()
        self.wfile.write(body)

    def _route(self) -> str:
        """Pfad ohne Query -- `/?token=...` ist immer noch die Startseite."""
        return urlsplit(self.path).path

    def _query_token(self) -> str:
        return (parse_qs(urlsplit(self.path).query).get("token") or [""])[0]

    def _cookie_token(self) -> str:
        return self._cookie(TOKEN_COOKIE)

    def _cookie(self, name: str) -> str:
        return cookie_wert(self.headers.get("Cookie") or "", name)

    def _client_ip(self) -> str:
        direkt = str(self.client_address[0] if self.client_address else "unknown")
        return client_ip(direkt, self.headers.get("X-Forwarded-For") or "",
                         self.headers.get("X-Real-IP") or "")

    def _device(self) -> str:
        return "\x1f".join(
            (
                self.headers.get("User-Agent") or "unbekannt",
                self.headers.get("Accept-Language") or "",
            )
        )[:1000]

    def _account(self) -> Account | None:
        if AUTH is None:
            return None
        if getattr(self, "_cluster_user", ""):
            return AUTH.account(self._cluster_user)
        return AUTH.session_account(self._cookie(AUTH_COOKIE), self._device(),
                                    self._client_ip())

    def _ban_view(self, account: Any) -> dict[str, Any]:
        """Die Sperre eines Kontos fuer die Oberflaeche (9.5.24) -- oder {banned: False}."""
        if AIGUARD is None or account is None:
            return {"banned": False}
        from aquaticy.aiguard import ban_info

        try:
            return ban_info(AIGUARD.is_banned(user_id=str(getattr(account, "id", "")),
                                              ip=self._client_ip()))
        except Exception:
            return {"banned": False}

    def _origin_ok(self) -> bool:
        herkunft = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if herkunft in {"cross-site", "same-site"}:
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        try:
            parsed = urlsplit(origin)
        except ValueError:
            return False
        return parsed.scheme in {"http", "https"} and parsed.netloc == (
            self.headers.get("Host") or ""
        )

    def _https(self) -> bool:
        """Laeuft die Verbindung verschluesselt -- direkt oder hinter einem
        eingetragenen Proxy, der "X-Forwarded-Proto: https" meldet (9.5.22)?"""
        if getattr(self, "_cluster_user", ""):
            return bool(getattr(self, "_cluster_https", False))
        if isinstance(self.connection, __import__("ssl").SSLSocket):
            return True
        direkt = str(self.client_address[0] if self.client_address else "")
        if not _trusted_proxy(direkt):
            return False
        return (self.headers.get("X-Forwarded-Proto") or "").strip().lower() == "https"

    def _set_cookie(self, name: str, value: str, max_age: int | None) -> None:
        secure = "; Secure" if self._https() else ""
        # 17.0.0: None -- ein Sitzungskeks ohne Max-Age (Gaeste): weg, wenn der Browser zugeht.
        alter = "" if max_age is None else f" Max-Age={max_age};"
        self.send_header(
            "Set-Cookie",
            f"{name}={value}; Path=/;{alter} HttpOnly; SameSite=Strict{secure}",
        )

    def _authorized(self) -> bool:
        """Prueft das Zugangswort -- aus Adresse, Cookie oder Kopfzeile.

        Ohne gesetztes TOKEN ist alles erlaubt; so bleibt der rein lokale
        Betrieb genauso einfach wie vorher.
        """
        if not TOKEN or bool(getattr(self, "_cluster_user", "")):
            return True
        return any(
            candidate and same_secret(candidate, TOKEN)
            for candidate in (
                self._query_token(),
                self._cookie_token(),
                self.headers.get("X-Aquaticy-Token") or "",
            )
        )

    def _deny(self) -> None:
        body = DENIED_PAGE.encode()
        self.send_response(401)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self._inhalt(body)

    def _reject_body(self, exc: Exception) -> None:
        self.close_connection = True
        if isinstance(exc, TimeoutError):
            self._json({"error": "Die Anfrage wurde nicht rechtzeitig übertragen."}, 408)
        else:
            self._json({"error": str(exc)}, 413 if isinstance(exc, TooLarge) else 400)

    def _body_length(self, limit: int) -> int:
        lengths = self.headers.get_all("Content-Length", [])
        if self.headers.get_all("Transfer-Encoding") or len(lengths) > 1:
            raise BadRequest("Mehrdeutige Länge der Anfrage.")
        roh = (lengths[0] if lengths else "0").strip()
        if not re.fullmatch(r"[0-9]{1,12}", roh):
            raise BadRequest("Ungültige Länge der Anfrage.")
        length = int(roh)
        if length > limit:
            raise TooLarge("Anfrage zu groß.")
        return length

    def _read_body(self, limit: int) -> bytes:
        length = self._body_length(limit)
        try:
            data = self.rfile.read(length) if length else b""
        except TimeoutError as exc:
            raise LeseZeitAbgelaufen from exc
        if len(data) != length:
            raise BadRequest("Die Anfrage wurde nicht vollständig übertragen.")
        return data

    def _read_json(self, limit: int = 0) -> dict[str, Any]:
        """Liest den JSON-Koerper. *limit*: kleinere Obergrenze fuer diese Route."""
        data = self._read_body(min(limit or MAX_BODY_BYTES, MAX_BODY_BYTES))
        from aquaticy.jsonutil import JsonDepthError, loads

        try:
            gelesen = loads(data or b"{}")
        except (JsonDepthError, RecursionError) as exc:
            raise BadRequest("Die Anfrage ist zu stark verschachtelt.") from exc
        except (json.JSONDecodeError, ValueError):
            return {}

        return gelesen if isinstance(gelesen, dict) else {}

    def _nur_heimnetz(self) -> bool:
        """Mit eigener Domain (11.1) gilt dieser Eingang nur fuer Heimnetz, Tailscale
        und den Rechner selbst. Von aussen geht es ueber die Domain -- verschluesselt.

        Ohne diese Grenze waere Aquaticy auf einem Server mit oeffentlicher Adresse
        (etwa einem gemieteten) unverschluesselt aus dem Internet erreichbar.

        Returns: True, wenn die Anfrage abgewiesen wurde.
        """
        seite = WEBSITE
        if (not LAN_ONLY or seite is None or getattr(self, "public_entry", False)
                or getattr(self, "_cluster_user", "")):
            return False
        direkt = str(self.client_address[0] if self.client_address else "")
        if cluster.lan_ip_ok(direkt):
            return False
        adresse = f"https://{seite.config.domain}/"
        text = f"Von außen ist Aquaticy unter {adresse} erreichbar.".encode()
        self.send_response(403)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(text)
        self.close_connection = True
        return True

    def do_GET(self) -> None:
        if self._nur_heimnetz():
            return
        if self._route().startswith("/cluster/") and not getattr(self, "_cluster_user", ""):
            self._cluster_route()
            return
        self._guarded(self._get)

    def do_POST(self) -> None:
        if self._nur_heimnetz():
            return
        if self._route().startswith("/cluster/") and not getattr(self, "_cluster_user", ""):
            self._cluster_route()
            return
        self._guarded(self._post)

    def do_DELETE(self) -> None:
        if self._nur_heimnetz():
            return
        self._guarded(self._delete)

    def do_HEAD(self) -> None:
        """HEAD fuer Seiten und Bilder: dieselben Kopfzeilen wie GET, ohne Inhalt.

        So fragen Ueberwachung und Linkpruefer, ob die Seite lebt. Bis 20.2.4 kam fuer die
        Startseite 405, sie galt dort als kaputt. Die API bleibt bei 405.
        """
        if self._nur_heimnetz():
            return
        route = self._route()
        if route in STATIC_FILES or route in LEGAL_ROUTES or route in ("/", "/index.html"):
            self._guarded(self._get)
            return
        self.send_response(405)
        self.send_header("Allow", "GET, POST, DELETE")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _delete(self) -> None:
        """Loeschen ist ein eigenes Verb -- ein POST "loeschAlles" waere gelogen."""
        if not self._authorized():
            self._deny()
            return
        if not self._origin_ok():
            self._json({"error": "Die Herkunft der Anfrage stimmt nicht."}, 403)
            return
        route = self._route()
        settings = SESSION.settings()
        if route == "/api/coworkers":
            value = (parse_qs(urlsplit(self.path).query).get("id") or [""])[0]
            response, status = coworker_action({"action": "delete", "id": value}, self._account())
            self._json(response, status)
        elif route == "/api/memory":
            frage = parse_qs(urlsplit(self.path).query)
            if not settings.memory_enabled:
                self._json({"error": "Der Speicher ist abgeschaltet."}, 400)
                return
            store = SESSION.memory()
            eintrag = (frage.get("id") or [""])[0].strip()
            if not eintrag:
                # 16.0.0: "Alles vergessen" loescht auch, was Aquaticy fuer Sprache und
                # Standard-Ort mitgezaehlt hat. Die eingestellten Werte bleiben.
                with contextlib.suppress(Exception):
                    from aquaticy import autoort

                    autoort.vergessen(SESSION.settings().data_dir)
                self._json({"forgotten": store.clear()})
                return

            try:
                nummer = _json_int(eintrag)
            except ValueError:
                self._json({"error": "Keine gültige Kennung."}, 400)
                return
            self._json({"forgotten": bool(store.forget(nummer))})
        else:
            self._json({"error": "unbekannt"}, 404)

    def _workshop_file(self) -> None:
        """Reicht eine Datei aus der virtual machine heraus -- zum Herunterladen."""
        from aquaticy import sandbox as werkstatt

        wanted = (parse_qs(urlsplit(self.path).query).get("path") or [""])[0]
        box = werkstatt.shared(SESSION.settings())
        if not box.alive:
            self._json({"error": "Die virtual machine läuft gerade nicht."}, 404)
            return
        try:
            data = box.get_bytes(wanted)
        except FileNotFoundError as exc:
            self._json({"error": str(exc)}, 404)
            return
        except ValueError as exc:
            self._json({"error": str(exc)}, 400)
            return
        except Exception as exc:  # pragma: no cover
            print(f"  [Fehler] virtual machine: {type(exc).__name__}")
            self._json({"error": Hinweis("Die virtual machine antwortet nicht.")}, 502)
            return
        name = safe_name(wanted.rsplit("/", 1)[-1] or "datei")
        self.send_response(200)

        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", anhang_kopf(name))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _workshop_screen(self) -> None:
        """Der Bildschirm der virtual machine im User mode -- so, wie Aquaticy ihn sieht.

        Startet nichts: laeuft keine virtual machine, gibt es auch kein Bild. Ein
        Blick hinein soll keine Maschine hochfahren.
        """
        from aquaticy import sandbox as werkstatt

        box = werkstatt.shared(SESSION.settings())
        if not box.alive or not box.user_mode:
            if "leise=1" in self.path:
                self.send_response(204)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            self._json({"error": "Es läuft gerade keine virtual machine im User mode."}, 404)
            return
        try:
            data = box.screenshot(start=False)
        except Exception as exc:  # pragma: no cover
            print(f"  [Fehler] Bildschirmfoto: {type(exc).__name__}")
            self._json({"error": Hinweis("Die virtual machine antwortet nicht.")}, 502)
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _send_home_ca(self, route: str) -> None:
        from aquaticy import homename

        if route == "/aquaticy-ca.crt":
            daten = homename.ca_certificate(HOME_TLS.data_dir)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-x509-ca-cert")
            self.send_header("Content-Disposition", 'attachment; filename="aquaticy-ca.crt"')
        else:
            daten = homename.instructions_page().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(daten)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(daten)

    def _send_static(self, route: str) -> None:
        """Eine feste Datei aus aquaticy/static -- mit Zwischenspeicher im Browser."""
        try:
            daten = _static_bytes(STATIC_FILES[route])
        except OSError:
            self._json({"error": "nicht gefunden"}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(daten)))
        self.send_header("Cache-Control", "public, max-age=86400")
        self.end_headers()
        self._inhalt(daten)

    def _get(self) -> None:
        if self._route() in STATIC_FILES:
            self._send_static(self._route())
            return
        if self._route() in HOME_CA_ROUTES and HOME_TLS is not None:
            # 15.5.5: das oeffentliche CA-Zertifikat fuer https://aquaticy.local -- ohne
            # Anmeldung (es ist oeffentlich), nie der Schluessel.
            self._send_home_ca(self._route())
            return

        ruecksprung = self._route() == "/google" and bool(self._cookie(GOOGLE_FLOW_COOKIE))
        if not ruecksprung and not self._authorized():
            self._deny()
            return
        route = self._route()
        if route in ("/", "/index.html"):
            self._send_ui()
        elif route in LEGAL_ROUTES:
            self._send(200, legal_page(route), "text/html; charset=utf-8")
        elif route == "/api/cluster":
            verbund, status = cluster_view(SESSION.current())
            self._json(verbund, status)
        elif route == "/api/features":
            self._json(feature_view(SESSION.current()))
        elif route == "/api/drive":
            self._json(drive_view("live" in parse_qs(urlsplit(self.path).query)))
        elif route == "/api/linked":
            self._json(linked_view(SESSION.current()))
        elif route == "/api/auth/status":
            account = self._account()
            self._json(
                {
                    "consent": self._cookie(CONSENT_COOKIE) == "yes",
                    "learning_version": LEARNING_VERSION,
                    "authenticated": account is not None,
                    "account": (
                        {"email": "" if account.guest else account.email,
                         "username": account.username,
                         "plan": account.plan} if account else None
                    ),
                    # 18.0.0: immer genau ein Konto (mehrere nur in Aquaticy-Server).
                    "single": True,
                    "setup_needed": bool(AUTH is not None and account is None
                                         and AUTH.owner() is None),
                }
            )
            gaeste_aufraeumen()
        elif route == "/api/auth/challenge":
            self._json(botguard.issue("visit"))
        elif route == "/api/learning":
            from aquaticy.learning import Learning

            self._json(Learning(SESSION.settings().data_dir).status())
        elif route == "/api/files":
            self._chat_file((parse_qs(urlsplit(self.path).query).get("id") or [""])[0])
        elif route == "/api/media":
            query = parse_qs(urlsplit(self.path).query)
            media_id = (query.get("id") or [""])[0].strip()
            if media_id:
                from aquaticy.media import ZUM_ABSPIELEN, load_snapshot

                gespeichert = load_snapshot(SESSION.settings().data_dir, media_id)
                if gespeichert is None:
                    self._json({"error": "Dieses Bild ist nicht mehr vorhanden."}, 404)
                    return
                data, mime = gespeichert
                if mime in ZUM_ABSPIELEN:
                    self._abspielen(data, mime)
                    return
                self._send(200, data, mime)
                return
            target = (query.get("url") or [""])[0].strip()
            if not target or len(target) > 8_000:
                self._json({"error": "Keine gültige Bildadresse."}, 400)
                return
            status, inhalt, art = media_by_url(SESSION.settings(), target)
            if status != 200:
                self._json({"error": inhalt.decode("utf-8")}, status)
                return
            self._send(200, inhalt, art)
        elif route == "/api/account":
            account = self._account()
            if account is None:
                self._json({"error": "Melde dich an."}, 401)
                return

            self._json(
                {
                    # 17.1.0: Gaeste haben nur eine interne Adresse -- die zeigt niemand an.
                    "email": "" if account.guest else account.email,
                    "username": account.username,
                    "plan": account.plan,
                    "pro": account.elevated,
                    "ultra": account.ultra,
                    "guest": account.guest,
                    "plan_label": account.plan_label,
                    "usage": usage_view(SESSION.settings()),

                    "ban": self._ban_view(account),

                    "security_notices": [
                        e for e in (AUTH.events(account.id, unseen_only=True)
                                    if AUTH is not None else [])
                        if e["kind"] == "neues-geraet"],
                }
            )
        elif route == "/api/account/security":
            account = self._account()
            if account is None or AUTH is None:
                self._json({"error": "Melde dich an."}, 401)
                return
            self._json({
                "devices": AUTH.devices(account.id),
                "last_address": AUTH.last_address(account.id),
                "sessions": AUTH.session_count(account.id),
                "events": AUTH.events(account.id),
            })
        elif route == "/google":
            self._google_return()
        elif route == "/api/config":
            settings = SESSION.settings()
            self._json(
                {
                    "version": __version__,
                    "version_label": VERSION_LABEL,
                    "account": (
                        {
                            "email": ("" if SESSION.account.guest
                                      else SESSION.account.email),
                            "username": SESSION.account.username,
                            "plan": SESSION.plan,

                            "plan_label": SESSION.account.plan_label,
                            "pro": SESSION.pro,
                            "ultra": SESSION.ultra,
                            "ban": self._ban_view(SESSION.account),
                        }
                        if SESSION.account is not None
                        else {"email": "lokal", "username": "", "plan": "ultra",
                              "plan_label": "Ultra", "pro": True, "ultra": True}
                    ),
                    "values": current_values(),
                    "key_name": api_key_name_for(settings.model),
                    "search_key_name": SEARCH_BACKEND_KEYS.get(settings.search_backend, ""),
                    "problems": settings.missing_requirements(),

                    "ha_connected": bool(settings.ha_url and settings.ha_token),
                    "search_key_set": bool(settings.search_api_key),

                    "strong_model": (strong_models(1) or [{}])[0].get("id", ""),

                    "strong_code_model": (
                        strong_models(1, purpose="code") or [{}]
                    )[0].get("id", ""),
                    "google": google_state(settings),
                    "legal_rules": rules_overview(),

                    "header": header_for(settings),
                    "providers": webview.provider_view(),

                    "own_models": own_models(settings),
                }
            )
        elif route == "/api/header":
            self._json(header_for(SESSION.settings()))
        elif route == "/api/run":
            self._run_stream()
        elif route == "/api/runstate":
            self._run_state()
        elif route == "/api/chats":
            settings = SESSION.settings()
            cache = Cache(settings.db_path, settings.cache_ttl_hours)

            frage = parse_qs(urlsplit(self.path).query)
            suche = (frage.get("q") or [""])[0].strip()
            # Seit 13.0.0 Luna: Code-Chats und normale Chats stehen in eigenen Listen.
            art = (frage.get("kind") or [""])[0].strip().lower()
            art = art if art in CHAT_KINDS else ""
            chats = (cache.search_chats(suche, limit=40, kind=art or None) if suche
                     else cache.recent_chats(limit=40, kind=art or None))
            for session in SESSION.chat_sessions():
                book = session.runs if session.account is not None or (
                    session._owner._chat_sessions) else RUNS
                run = book.latest()
                if run is not None and not run.done:
                    chat_id = session.chat_id()
                    found = next((c for c in chats if c["session_id"] == chat_id), None)
                    laufart = chat_kind_of(run.mode or "normal")
                    if found is not None:
                        found["running"] = True
                    elif (not art or laufart == art) and (
                            not suche or suche.casefold() in run.question.casefold()):
                        chats.insert(0, {"session_id": chat_id, "title": run.question,
                                         "turns": 0, "touched": run.started, "running": True,
                                         "kind": laufart, "mode": run.mode or "normal"})
            self._json(
                {

                    "chats": webview.with_groups(
                        chats
                    ),
                    "query": suche,
                    "current": SESSION.chat_id(),
                }
            )
        elif route == "/api/chatexport":
            settings = SESSION.settings()
            cache = Cache(settings.db_path, settings.cache_ttl_hours)
            wanted = (parse_qs(urlsplit(self.path).query).get("session_id") or [""])[0].strip()
            entries = cache.chat_history(wanted) if wanted else []
            if not entries:
                self._json({"error": "Diesen Chat gibt es nicht."}, 404)
                return
            je_chat = {chat["session_id"]: chat for chat in cache.recent_chats(limit=200)}
            title = str(je_chat.get(wanted, {}).get("title")
                        or zeigen(entries[0].question)[0]).strip()
            self._json({"title": title, "markdown": chat_markdown(title, entries),
                        "filename": webview.export_filename(title)})
        elif route == "/api/werkstatt":
            from aquaticy import sandbox as werkstatt

            box = werkstatt.shared(SESSION.settings())
            self._json(
                {
                    "running": bool(box.alive),
                    "status": box.status(),
                    "usage_gb": box.usage_gb() if box.alive else 0.0,
                    "disk_gb": box.disk_gb,
                    "files": [
                        {**datei, "size_text": webview.size_text(datei.get("bytes"))}
                        for datei in (box.list_files() if box.alive else [])
                    ],
                }
            )
        elif route == "/api/werkstatt/datei":
            self._workshop_file()
        elif route == "/api/addons":
            self._json(addons_view(SESSION.current() if isinstance(SESSION, SessionProxy)
                                   else SESSION))
        elif route == "/api/context":
            einstellungen = SESSION.settings()
            gewuenscht = (parse_qs(urlsplit(self.path).query).get("model") or [""])[0].strip()
            modell = gewuenscht if _MODELL_RE.fullmatch(gewuenscht) else einstellungen.model
            konto = self._account()
            obergrenze = (max(int(get_settings().context_tokens or 0), NORMAL_CONTEXT_CAP)
                          if konto is not None and not SESSION.ultra else 0)
            self._json(context_view(einstellungen, modell, obergrenze))
        elif route == "/api/vm":
            from aquaticy import sandbox as werkstatt

            einstellungen = SESSION.settings()
            laufzeit = None
            with contextlib.suppress(Exception):
                laufzeit = werkstatt.runtime_cached()
            self._json({
                "internet": bool(getattr(einstellungen, "vm_internet", False)),
                "lan": bool(getattr(einstellungen, "vm_lan", False)),
                "ultra": bool(SESSION.ultra),
                "runtime": laufzeit is not None,
            })
        elif route == "/api/plugins":
            from aquaticy import plugins as plugin_mod

            self._json({"commands": plugin_mod.commands(SESSION.settings(), SESSION.ultra)})
        elif route == "/api/coworkers":
            nur = (parse_qs(urlsplit(self.path).query).get("badge") or [""])[0] == "1"
            sitzung = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
            self._json(coworkers_view(sitzung, badge_only=nur))
        elif route == "/api/werkstatt/bildschirm":
            self._workshop_screen()
        elif route == "/api/prefs":
            self._json(ui_state().read())
        elif route == "/api/quantize":
            self._json(quantisieren_stand(SESSION.settings()))
        elif route == "/api/unsloth":
            self._json(unsloth_stand(SESSION.current() if isinstance(SESSION, SessionProxy)
                                     else SESSION))
        elif route == "/api/models":
            from aquaticy.system import available_models

            frage = parse_qs(urlsplit(self.path).query)
            zweck = (frage.get("purpose") or [""])[0].strip()
            modus = (frage.get("mode") or [""])[0].strip()
            from aquaticy.linked import picker_models

            alle = available_models(SESSION.settings())
            agenten = agent_model_choices(alle, SESSION.settings())

            verknuepft = []
            with contextlib.suppress(Exception):
                verknuepft = picker_models(SESSION.settings())
            gesehen = {m.get("id") for m in alle}
            alle = alle + [m for m in verknuepft if m["id"] not in gesehen]
            if SHARDING is not None and SHARDING.ready():
                alle = [{"id": SPLIT_MODEL_ID, "label": SHARDING.label(), "kind": "Verbund",
                         "note": f"Verteilt auf {SHARDING.servers()} Server",
                         "source": "operator", "source_label": ""}] + [
                    m for m in alle if m.get("id") != SPLIT_MODEL_ID]
            # 16.0.0: Die von Auto-Upgrading gebauten Fassungen stehen nicht mehr zur Wahl.
            from aquaticy import altmodelle

            alle = [m for m in alle if not altmodelle.gebaut(str(m.get("id") or ""))]
            # 15.8.9: Aquaticy Standard antwortet ohne Sprachmodell -- immer waehlbar.
            from aquaticy import max_antwort as max_mod
            from aquaticy import standard as standard_mod

            alle = [m for m in alle if m.get("id") not in OHNE_MODELL_IDS] + [
                {"id": STANDARD_MODEL_ID, "label": standard_mod.LABEL, "kind": "Standard",
                 "note": "Ohne Sprachmodell und ohne Schlüssel", "source": "operator",
                 "source_label": ""},
                {"id": max_mod.MODEL_ID, "label": max_mod.LABEL, "kind": "Standard",
                 "note": "Ohne Sprachmodell: liest, sucht, recherchiert, schreibt Vorlagen",
                 "source": "operator", "source_label": ""}]
            antwort: dict[str, Any] = {
                "models": alle,
                # 17.2.1: fuer "Modell für die Agenten" im Modell-Menue (jeder Modus).
                "agent_models": agenten,
                "agent_model": SESSION.settings().subagent_model,

                "strong": strong_models(3, purpose=zweck) + verknuepft,
            }
            if modus:
                antwort["picker"] = webview.picker_view(
                    modus, alle,
                    strong_models(3, purpose="code" if modus == "code" else "") + verknuepft,
                    limited=SESSION.settings().quota is not None,
                )
            self._json(antwort)
        elif route == "/api/memory":
            if not SESSION.settings().memory_enabled:
                self._json({"enabled": False, "entries": []})
            else:
                store = SESSION.memory()
                self._json(
                    {
                        "enabled": True,
                        "usage": storage_view(store.usage()),
                        "entries": [
                            {**eintrag, "when_text": webview.date_text(eintrag.get("when"))}
                            for eintrag in (e.as_dict() for e in store.all_entries(100_000))
                        ],
                    }
                )
        elif route == "/api/usage":
            from aquaticy.usage import UsageLog, summary_view

            settings = SESSION.settings()

            self._json({
                "limits": usage_view(settings),
                # 17.2.1: Jedes Konto sieht seine Token (vorher nur Konten ohne Limit).
                "stats": summary_view(UsageLog(settings.db_path).summary()),
            })
        elif route == "/api/system":
            if not SESSION.ultra:
                self._json({"error": "Die Auslastungsanzeige gibt es nur mit Ultra."}, 403)
                return
            from aquaticy.system import snapshot

            settings = SESSION.settings()
            payload = snapshot(settings.data_dir)

            if settings.memory_enabled:
                payload["storage"] = storage_view(SESSION.memory().usage())
            payload["gauges"] = system_gauges(payload)
            if CLUSTER is not None and CLUSTER.joined:
                with contextlib.suppress(Exception):
                    payload["cluster"] = cluster_gauges(CLUSTER)
            self._json(payload)
        elif route == "/api/notes":
            settings = SESSION.settings()
            cache = Cache(settings.db_path, settings.cache_ttl_hours)
            self._json({"notes": [{"id": n.id, "text": n.text} for n in cache.list_notes()]})
        elif route == "/api/history":
            settings = SESSION.settings()
            cache = Cache(settings.db_path, settings.cache_ttl_hours)
            self._json(
                {
                    "history": [
                        {"question": entry.question, "answer": entry.answer}
                        for entry in cache.recent_history(limit=20)
                    ]
                }
            )
        else:
            self._error(404, "unbekannter Pfad")

    def _post(self) -> None:
        if not self._authorized():
            self._deny()
            return
        route = self._route()
        if not self._origin_ok():
            self._json({"error": "Die Herkunft der Anfrage stimmt nicht."}, 403)
            return
        if route == "/api/consent":
            accepted = self._read_json(limit=AUTH_BODY_BYTES).get("accepted") is True
            if not accepted:
                self._json_cookie(
                    {"ok": False, "leave": True}, CONSENT_COOKIE, "", 0, status=403
                )
                return
            self._json_cookie({"ok": True}, CONSENT_COOKIE, "yes", 365 * 86400)
        elif route in {"/api/auth/register", "/api/auth/login"}:
            if AUTH is None:
                self._json({"error": Hinweis("Die Kontoverwaltung ist nicht gestartet.")}, 503)
                return
            if self._cookie(CONSENT_COOKIE) != "yes":
                self._json({"error": "Bestätige zuerst den Datenschutzhinweis."}, 403)
                return
            if not AUTH_LIMIT.allow(self._client_ip()):
                self._json({"error": "Zu viele Anmeldeversuche. Warte eine Minute."}, 429)
                return
            payload = self._read_json(limit=AUTH_BODY_BYTES)

            from aquaticy.devices import (
                DEVICE_COOKIE,
                DEVICE_COOKIE_AGE,
                clean_device,
                new_device_token,
                token_hash,
            )

            geraete_kennung = self._cookie(DEVICE_COOKIE)
            neue_kennung = not token_hash(geraete_kennung)
            if neue_kennung:
                geraete_kennung = new_device_token()
            geraet = clean_device(
                payload.get("device"),
                user_agent=self.headers.get("User-Agent") or "",
                accept_language=self.headers.get("Accept-Language") or "",

                cookie=geraete_kennung,
            )
            if route.endswith("register"):
                if not str(payload.get("username", "")).strip():
                    self._json({"ok": False, "error": "Wähle einen Nutzernamen."}, 400)
                    return
                if payload.get("terms_accepted") is not True and not AUTH.single:
                    self._json(
                        {
                            "ok": False,
                            "error": (
                                "Stimme den Datenschutz- und "
                                "Nutzungsbedingungen ausdrücklich zu."
                            ),
                        },
                        400,
                    )
                    return

                if AIGUARD is not None:
                    from aquaticy.aiguard import BANNED_MESSAGE

                    if AIGUARD.is_banned(ip=self._client_ip(),
                                         device=geraet.cookie_hash) is not None:
                        self._json({"ok": False, "error": BANNED_MESSAGE, "code": "banned"},
                                   403)
                        return
                try:
                    account: Account | None = AUTH.register(
                        str(payload.get("email", "")),
                        str(payload.get("password", "")),
                        str(payload.get("plan", "normal")),
                        str(payload.get("pro_code", "")),
                        username=str(payload.get("username", "")),
                        terms_accepted=True,
                        terms_version=LEGAL_VERSION,
                        ip=self._client_ip(),
                        device=geraet,
                    )
                except ValueError as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
            else:
                if not self._bot_gate(payload, geraet, neue_kennung):
                    return
                # 19.0.1: je Konto, egal in welcher Schreibweise (NFKC, E-Mail statt Name).
                konto_schluessel = AUTH.login_key(str(payload.get("email", "")))
                if LOGIN_FAILS.full(konto_schluessel):
                    self._json({"ok": False, "error": (
                        "Zu viele falsche Passwörter für dieses Konto. Warte "
                        "eine Viertelstunde.")}, 429)
                    return
                account = AUTH.login(
                    str(payload.get("email", "")), str(payload.get("password", ""))
                )
                if account is None:
                    LOGIN_FAILS.allow(konto_schluessel)
                    BOT_FAILS.add(*self._bot_keys(geraet, neue_kennung))
                    self._json({"ok": False, "error": WRONG_LOGIN_SINGLE if AUTH.single
                                else "E-Mail oder Passwort stimmt nicht."}, 401)
                    return

            if AIGUARD is not None:
                from aquaticy.aiguard import BANNED_MESSAGE

                if AIGUARD.is_banned(ip=self._client_ip()) is not None:
                    self._json({"ok": False, "error": BANNED_MESSAGE, "code": "banned"}, 403)
                    return
            falsch = WRONG_LOGIN_SINGLE if AUTH.single else "E-Mail oder Passwort stimmt nicht."
            if account is None:  # pragma: no cover
                self._json({"ok": False, "error": falsch}, 401)
                return
            try:
                token = AUTH.create_session(account, self._device(), self._client_ip())
            except ValueError:
                self._json({"ok": False, "error": falsch}, 401)
                return
            AUTH.note_seen(account.id, self._client_ip())

            if not route.endswith("register"):
                with contextlib.suppress(Exception):
                    if not AUTH.is_known_device(account.id, geraet):
                        AUTH.add_event(account.id, "neues-geraet",
                                       f"Anmeldung mit {geraet.browser} auf "
                                       f"{geraet.hardware.split(' · ')[0]}")

            with contextlib.suppress(Exception):
                AUTH.note_device(account.id, geraet)
            with contextlib.suppress(Exception):
                start_user_scheduler(account)
            if (payload.get("learning_accepted") is True
                    and payload.get("learning_version") == LEARNING_VERSION
                    and (AIGUARD is None or AIGUARD.is_banned(
                        user_id=account.id, ip=self._client_ip()) is None)):
                from aquaticy.learning import Learning

                Learning(AUTH.profile_dir(account.id)).set_consent(True, LEARNING_VERSION)
            self._json_cookie(
                {"ok": True, "account": {"email": account.email,
                  "username": account.username, "plan": account.plan}},
                AUTH_COOKIE,
                token,
                30 * 86400,
                extra=((DEVICE_COOKIE, geraete_kennung, DEVICE_COOKIE_AGE),)
                if neue_kennung else (),
            )
        elif route == "/api/auth/logout":
            if AUTH is not None:
                AUTH.logout(self._cookie(AUTH_COOKIE))
            self._json_cookie({"ok": True}, AUTH_COOKIE, "", 0)
        elif route in ACCOUNT_ROUTES:
            self._account_action(route, self._read_json(limit=AUTH_BODY_BYTES))
        elif route == "/api/cluster":
            antwort, status = cluster_action(SESSION.current(),
                                             self._read_json(limit=AUTH_BODY_BYTES))
            self._json(antwort, status)
        elif route == "/api/drive":
            antwort, status = drive_action(self._read_json(limit=AUTH_BODY_BYTES))
            self._json(antwort, status)
        elif route == "/api/linked":
            antwort, status = linked_action(self._read_json(limit=AUTH_BODY_BYTES))
            self._json(antwort, status)
        elif route == "/api/learning":
            from aquaticy.learning import Learning

            payload = self._read_json(limit=AUTH_BODY_BYTES)
            account = self._account()
            if (payload.get("enabled") is True and AIGUARD is not None
                    and account is not None and AIGUARD.is_banned(
                        user_id=account.id, ip=self._client_ip()) is not None):
                self._json({"error": "Solange dein Konto gesperrt ist, kannst du Gemeinsames "
                            "Lernen nur ausschalten."}, 403)
                return
            try:
                state = Learning(SESSION.settings().data_dir).set_consent(
                    payload.get("enabled"), str(payload.get("version", "")))
            except ValueError as exc:
                self._json({"error": str(exc)}, 400)
                return
            self._json({"ok": True, **state})
        elif route == "/api/chat":
            self._chat()
        elif route == "/api/files":
            self._answer_file(self._read_json(limit=2_000_000))
        elif route == "/api/features":
            payload = self._read_json(limit=AUTH_BODY_BYTES)
            if payload.get("action") == "open":
                if not host_feature_owner(SESSION.current()):
                    self._json({"error": "Nur der Besitzer kann Secure Pro verwalten."}, 403)
                    return
                selected, _ = SESSION.switch_chat()
                settings = selected.settings()
                cache = Cache(settings.db_path, settings.cache_ttl_hours)
                cache.mark_secure_chat(selected.chat_id())
                cache.add_history(selected.chat_id(), "Secure Pro",
                                  "Secure Pro: Discuss findings and safe settings with your model "
                                  "here. Secure Pro reports important things here by itself. You "
                                  "set the network, schedule and tasks under Settings → Home & "
                                  "network → Secure Pro. Nothing is checked until you share your "
                                  "network."
                                  if getattr(selected, "seite_englisch", False) else
                                  "Secure Pro: Hier besprichst du Befunde und sichere "
                                  "Einstellungen mit deinem Modell. Wichtiges meldet Secure "
                                  "Pro hier von selbst. Netz, Zeitplan und Aufgaben stellst "
                                  "du unter Einstellungen → Zuhause & Netz → Secure Pro ein. "
                                  "Ohne Netzfreigabe wird nicht geprüft.",
                                  mode="normal")
                cache.rename_chat(selected.chat_id(), "Secure Pro")
                self._json({"ok": True, "session_id": selected.chat_id()})
            else:
                result, status = feature_action(SESSION.current(), payload)
                self._json(result, status)
        elif route == "/api/clear":
            selected, _ = SESSION.switch_chat()
            self._json({"ok": True, "current": selected.chat_id()})
        elif route == "/api/open":
            wanted = str(self._read_json().get("session_id", "")).strip()
            if not wanted:
                self._json({"ok": False, "error": "keine Chat-Kennung"}, 400)
                return

            with contextlib.suppress(Exception):
                settings = SESSION.settings()
                Cache(settings.db_path, settings.cache_ttl_hours).clear_unread(wanted)
            selected, data = SESSION.switch_chat(wanted)
            art = None
            with contextlib.suppress(Exception):
                settings = SESSION.settings()
                art = Cache(settings.db_path, settings.cache_ttl_hours).chat_mode(wanted)
            self._json({"ok": True, **data, "session_id": selected.chat_id(),
                        **(art or {"kind": "chat", "mode": "normal"}),
                        "secure_pro": Cache(selected.settings().db_path).is_secure_chat(
                            selected.chat_id())})
        elif route == "/api/ha":
            if not SESSION.ultra:
                self._json({"ok": False, "error": "Home Assistant gibt es nur mit Ultra."},
                           403)
                return
            self._json(self._ha_probe(self._read_json()))
        elif route == "/api/probe":
            self._json(self._probe(self._read_json()))
        elif route == "/api/google":
            self._json(self._google(self._read_json()))
        elif route == "/api/storage":
            if not SESSION.ultra:
                self._json({"ok": False,
                            "error": "Die Lagerverwaltung gibt es nur mit Ultra."}, 403)
                return
            self._json(self._storage_probe(self._read_json()))
        elif route == "/api/addons":
            antwort, status = addon_action(self._read_json())
            self._json(antwort, status)
        elif route == "/api/addons/qr":
            antwort, status = addon_qr(SESSION.current(), self._read_json(limit=AUTH_BODY_BYTES))
            self._json(antwort, status)
        elif route == "/api/messenger/native":
            antwort, status = native_action(
                SESSION.current(), self._read_json(limit=AUTH_BODY_BYTES))
            self._json(antwort, status)
        elif route == "/api/werkstatt/eingabe":
            antwort, status = workshop_input(self._read_json())
            self._json(antwort, status)
        elif route == "/api/chat-edit":
            self._json(self._chat_edit(self._read_json()))
        elif route == "/api/coworkers":
            antwort, status = coworker_action(self._read_json(), self._account())
            self._json(antwort, status)
        elif route == "/api/prefs":
            self._json(ui_state().write(self._read_json()))
        elif route == "/api/runstate":
            # 17.3.1: Der Browser hat die fertige Antwort gezeigt -- nicht mehr vormerken.
            kennung = self._read_json().get("seen")
            if not isinstance(kennung, str) or not re.fullmatch(r"[0-9a-f]{1,64}", kennung):
                self._json({"ok": False, "error": "Keine gültige Kennung."}, 400)
                return
            from aquaticy.uistate import OffeneAntworten

            self._json({"ok": OffeneAntworten(SESSION.settings().db_path).seen(kennung)})
        elif route == "/api/stop":
            # 19.0.2: Die Oberflaeche schickt die Kennung des Laufs mit (fuer Vercel). Hier gibt
            # es nur eine Instanz -- den Koerper trotzdem lesen, damit die Verbindung sauber bleibt.
            self._read_json(limit=AUTH_BODY_BYTES)
            self._json({"ok": SESSION.stop()})
        elif route == "/api/btw":
            # 19.1.3: Nachtrag waehrend der Arbeit -- erst durch Ai-guard, wie eine Nachricht.
            text = str(self._read_json().get("text", "")).strip()[:MAX_MESSAGE_CHARS]
            if not text:
                self._json({"ok": False, "error": "Schreib nach /btw, was dazukommt."}, 400)
                return
            konto = self._account()
            aktueller = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
            if (AIGUARD is not None and konto is not None
                    and self._aiguard_text(konto, text, aktueller.chat_id(),
                                           previous_user_message(aktueller))):
                with contextlib.suppress(Exception):
                    SESSION.stop()
                return
            if btw_als_neue_nachricht(konto, aktueller, text):
                self._json({"ok": False, "neu": True})
                return
            self._json({"ok": SESSION.btw(text)})
        elif route == "/api/answer":
            text = str(self._read_json().get("text", "")).strip()[:MAX_MESSAGE_CHARS]

            konto = self._account()
            aktueller = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
            if (AIGUARD is not None and konto is not None
                    and self._aiguard_text(konto, text, aktueller.chat_id(),
                                           previous_user_message(aktueller))):
                with contextlib.suppress(Exception):
                    SESSION.stop()
                return
            self._json({"ok": SESSION.answer(text)})
        elif route == "/api/command":
            if Cache(SESSION.settings().db_path).is_secure_chat(SESSION.chat_id()):
                self._json({"error": "Nutze Status oder Prüfen im Secure-Pro-Chat."}, 409)
                return
            line = str(self._read_json().get("line", "")).strip()
            if not line.startswith("/"):
                self._json({"ok": False, "error": "kein Befehl"}, 400)
                return
            try:
                self._json({"ok": True, **SESSION.command(line)})
            except Exception as exc:
                self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)
        elif route == "/api/quantize":
            from aquaticy.quantisierung import QuantError

            if not host_feature_owner(SESSION.current() if isinstance(SESSION, SessionProxy)
                                      else SESSION):
                # 19.0.1: Quantisieren laeuft auf dem Rechner des Betreibers und belegt den einen
                # Auftrag -- nur der Besitzer (wie Secure Pro), nicht jedes Konto.
                self._json({"ok": False, "error": "Nur der Besitzer kann lokale Modelle "
                                                  "verkleinern."},
                           403)
                return
            try:
                self._json(quantisieren_starten(SESSION.settings(), self._read_json()))
            except QuantError as exc:
                self._json({"ok": False, "error": str(exc)}, 409)
        elif route == "/api/unsloth":
            sitzung = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
            from aquaticy.unsloth_texte import Meldung

            if not host_feature_owner(sitzung):
                nein = Meldung("Das kann nur der Besitzer.")
                self._json({"ok": False, "error": str(nein), "error_en": nein.en}, 403)
                return
            try:
                self._json(unsloth_tun(sitzung, self._read_json()))
            except Meldung as exc:  # SetupFehler und StudioFehler
                self._json({"ok": False, "error": str(exc), "error_en": exc.en}, 409)
        elif route in ("/api/sprechen", "/api/mitschreiben"):
            self._sprache(route)
        elif route == "/api/datei-pruefen":
            self._datei_pruefen()
        elif route == "/api/config":
            try:
                written = save_values(self._read_json())
            except ValueError as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
                return
            except Exception as exc:
                self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)
                return

            forget_strong_models(SESSION.settings().data_dir)

            del written
            self._json({"ok": True})
        else:
            self._json({"error": "unbekannter Pfad"}, 404)

    def _datei_pruefen(self) -> None:
        """21.2.0: Ai-guard sieht sich eine Datei schon beim Anhaengen an (dateipruefung.py)."""
        from aquaticy import dateipruefung

        anfrage = self._read_json()
        name = str(anfrage.get("name") or "datei")
        try:
            daten = base64.b64decode(str(anfrage.get("data") or ""), validate=True)
        except (ValueError, binascii.Error):
            self._json({"error": "Die Datei kam nicht ganz an."}, 400)
            return
        if len(daten) > MAX_UPLOAD_BYTES:
            self._json({"error": "Die Datei ist zu groß."}, 413)
            return
        urteil = dateipruefung.pruefen(name, daten)
        antwort = {"ok": True, "stufe": urteil.stufe, "grund": urteil.de, "grund_en": urteil.en}
        if urteil.stufe == dateipruefung.GEFAHR:
            antwort["meldung"], antwort["meldung_en"] = dateipruefung.absage(
                safe_name(name), urteil)
        self._json(antwort)

    def _anhang_gefaehrlich(self, attachments: list[dict[str, Any]]) -> bool:
        """Steckt Schadsoftware in einem Anhang? Dann ist die Antwort schon geschickt.

        Die Seite prueft nur, damit man es gleich sieht. Hier zaehlt es.
        """
        from aquaticy import dateipruefung

        for item in attachments:
            name = str(item.get("name") or "datei")
            try:
                daten = base64.b64decode(str(item.get("data") or ""), validate=True)
            except (ValueError, binascii.Error):
                continue
            if not daten or len(daten) > MAX_UPLOAD_BYTES:
                continue  # Beides nimmt attachments_text nicht an.
            urteil = dateipruefung.pruefen(name, daten)
            if urteil.stufe == dateipruefung.GEFAHR:
                deutsch, englisch = dateipruefung.absage(safe_name(name), urteil)
                self._json({"error": deutsch, "error_en": englisch, "code": "blocked_upload"}, 400)
                return True
        return False

    def _google_return(self) -> None:
        """Der Rueckweg von Google -- hier landet der Nutzer nach der Zustimmung.

        Sitzt der Browser auf demselben Rechner, ist die Anmeldung damit
        fertig; er sieht eine Seite mit dem Ergebnis. Sitzt er woanders,
        kommt er hier nie an -- dann kopiert er die Adresse in das Feld in
        den Einstellungen, was auf denselben Tausch hinauslaeuft.
        """
        from urllib.parse import parse_qs, urlparse

        from aquaticy.google import GoogleError, exchange_code

        query = parse_qs(urlparse(self.path).query)
        denied = query.get("error", [""])[0]
        code = query.get("code", [""])[0]
        state = query.get("state", [""])[0]
        if denied:
            self._google_page(False, f"Google hat abgelehnt: {denied}")
            return
        if not code:
            self._google_page(False, "Google hat keinen Code mitgeschickt.")
            return

        konto = self._account()
        abgelaufen = ("Diese Rückmeldung von Google gehört zu keiner Anmeldung, die du "
                      "hier begonnen hast (oder sie ist abgelaufen). Verbinde Google "
                      "in den Einstellungen neu.")
        # 15.5.5: Kommt die Rueckmeldung in einem Browser(-Fenster) an, in dem die Anmeldung
        # nicht begonnen wurde (anderes Geraet, andere Adresse), geht es trotzdem: Die Adresse
        # kopieren und in Aquaticy einfuegen -- dort wird derselbe einmalige state geprueft.
        ohne_cookie = not self._cookie(GOOGLE_FLOW_COOKIE)
        redirect = google_state_redirect(state) or google_redirect(
            self.headers.get("Host", ""), https=self._https())
        kopie = (f"{redirect}?"
                 f"{urlencode({'code': code, 'state': state})}")
        anderswo = ("Die Anmeldung wurde in einem anderen Browser-Fenster oder unter einer "
                    "anderen Adresse begonnen. Kopiere die Adresse unten und füge sie in "
                    "Aquaticy unter Einstellungen → Gmail & Kalender ein. Bist du dort nicht "
                    "angemeldet, melde dich zuerst bei Aquaticy an.")
        if konto is not None or (AUTH is None and self._authorized()):
            if not google_state_take(state, getattr(konto, "id", "") or ""):
                self._google_page(False, abgelaufen)
                return
        elif ohne_cookie and state:
            self._google_page(False, anderswo, kopieren=kopie)
            return
        elif AUTH is None:
            if google_state_take_browser(state, self._cookie(GOOGLE_FLOW_COOKIE)) is None:
                self._google_page(False, abgelaufen)
                return
        else:
            kennung = google_state_take_browser(state, self._cookie(GOOGLE_FLOW_COOKIE))
            konto = AUTH.account(kennung) if kennung else None
            if konto is None:
                self._google_page(False, "Melde dich zuerst bei Aquaticy an. Verbinde "
                                         "Google dann in den Einstellungen.")
                return
            _REQUEST.session = SESSIONS.get(konto)
        self._queue_header(
            "Set-Cookie", f"{GOOGLE_FLOW_COOKIE}=; Path=/google; Max-Age=0; HttpOnly; "
                          "SameSite=Lax")
        settings = SESSION.settings()
        if not settings.google_client_id or not settings.google_client_secret:
            self._google_page(False, "Client-ID und Client-Secret fehlen. Trag beides in "
                                     "den Einstellungen ein und verbinde neu.")
            return
        client = google_client(settings)
        try:
            tokens = exchange_code(
                settings.google_client_id,
                settings.google_client_secret,
                code,
                redirect,
            )
            if not google_commit(getattr(konto, "id", "") or "", tokens, client):
                raise GoogleError(GOOGLE_STALE)
            account = client.account()
        except GoogleError as exc:
            self._google_page(False, str(exc))
            return
        finally:
            client.close()
        self._google_page(True, f"Verbunden{f' als {account}' if account else ''}."
                          + google_write_gap(settings, tokens))

    def _auf_englisch(self) -> bool:
        """Die Sprache fuer Seiten ohne Oberflaeche: Fehlerseite und Rueckweg von Google."""
        with contextlib.suppress(Exception):
            if AUTH is None or self._account() is not None:
                return bool(SESSION.seite_englisch)
        return str(self.headers.get("Accept-Language", "")).strip().lower().startswith("en")

    def _google_page(self, ok: bool, message: str, *, kopieren: str = "") -> None:
        """Eine schlichte Seite als Rueckmeldung -- ohne Skript, ohne Ballast."""
        en = self._auf_englisch()
        if not ok:
            message = public_error(scrub_error(message))
        if en:
            for deutsch, englisch in GOOGLE_EN:
                message = message.replace(deutsch, englisch)
        feld = (f'<textarea readonly rows="4" style="width:100%;font:13px monospace">'
                f"{escape(kopieren)}</textarea>" if kopieren else "")
        colour = "#374760" if ok else "#a4342b"
        title = (("Done" if ok else "That didn't work") if en else
                 ("Geschafft" if ok else "Das hat nicht geklappt"))
        zurueck = ("You can close this window and go back to Aquaticy AI." if en else
                   "Du kannst dieses Fenster schließen und zu Aquaticy AI zurückgehen.")
        body = f"""<!doctype html><html lang="{'en' if en else 'de'}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Aquaticy AI</title>
<link rel="icon" type="image/png" href="/favicon-32.png">
<style>body{{font:15px/1.6 system-ui,sans-serif;margin:0;display:grid;place-items:center;
min-height:100vh;background:#faf9f6;color:#26241f}}
main{{max-width:30em;padding:32px;text-align:center}}
h1{{color:{colour};font-size:20px;margin:0 0 12px}}
p{{margin:0 0 8px;color:#57534a}}</style></head><body><main>
<h1>{title}</h1><p>{escape(message)}</p>{feld}
<p>{zurueck}</p>
</main></body></html>"""
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._flush_headers()
        self.end_headers()
        self.wfile.write(raw)

    def _aiguard_text(self, konto: Any, text: str, chat: str, previous: str = "") -> bool:
        """Chatsperre, Beleidigungen und Auftraege zum Herabsetzen (Ai-guard).

        *previous*: die Nachricht davor im selben Chat -- ein Zitat dort und
        "gib mir was Fieseres zurueck" jetzt sind zusammen ein Auftrag (9.5.28).

        Returns: True, wenn die Anfrage damit schon beantwortet ist (403).
        """
        from aquaticy.aiguard import (
            BANNED_MESSAGE,
            DEMEANING_REASON,
            ban_info,
            chat_locked_message,
            demeaning_request,
            insult_level,
        )

        grund = AIGUARD.chat_locked(konto.id, chat)
        if grund:
            self._json({"error": chat_locked_message(grund), "code": "chat_locked"}, 403)
            return True
        if _leitplanken_aus(SESSION):
            return False

        stufe, eigener_grund, detail = insult_level(text), "", "Beleidigung (erkannt)"
        if not stufe:
            stufe = demeaning_request(text, previous)
            eigener_grund, detail = DEMEANING_REASON, DEMEANING_REASON
        if not stufe:
            return False
        massnahme = AIGUARD.record_incident(
            konto.id, "beleidigung", stufe, chat=chat, detail=detail,
            enforce=not getattr(konto, "ultra", False), reason=eigener_grund)
        if massnahme.kind == "ban":
            self._json({"error": BANNED_MESSAGE, "code": "banned",
                        "ban": ban_info(AIGUARD.is_banned(user_id=konto.id))}, 403)
            return True
        if massnahme.kind == "chat":
            self._json({"error": chat_locked_message(massnahme.reason),
                        "code": "chat_locked"}, 403)
            return True
        return False

    def _chat_edit(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Benennt einen Chat um oder loescht ihn."""
        session_id = str(payload.get("session_id", "")).strip()
        action = str(payload.get("action", "")).strip()
        if not session_id:
            return {"ok": False, "error": "keine Chat-Kennung"}
        settings = SESSION.settings()
        cache = Cache(settings.db_path, settings.cache_ttl_hours)
        if action == "rename":
            titel = payload.get("title")
            return {"ok": True, "title": cache.rename_chat(
                session_id, titel if isinstance(titel, str) else "")}
        if action == "delete":
            if any(s.chat_id() == session_id and s.has_running_chat()
                    for s in SESSION.chat_sessions()):
                return {"ok": False, "error": "Dieser Chat antwortet gerade. "
                        "Stopp ihn erst, dann lösche ihn.", "code": "busy"}
            removed = cache.delete_chat(session_id)

            SESSION.forget_chat(session_id)
            return {"ok": True, "removed": removed}
        return {"ok": False, "error": f"unbekannte Aktion '{action}'"}

    def _storage_probe(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Sucht die Lagerverwaltung im Netz oder testet eine eingetippte Adresse."""
        from aquaticy.storage import Storage, StorageError, discover

        settings = SESSION.settings()
        url = str(payload.get("url", "")).strip()
        if not url:
            found = discover(settings.lan_subnet)
            if not found:
                return {
                    "ok": False,
                    "error": (
                        "Nichts gefunden. Läuft die Lagerverwaltung? Sonst die Adresse "
                        "von Hand eintragen, z.B. 192.168.1.5:3000."
                    ),
                }
            return {"ok": True, "url": found[0], "found": found}

        from aquaticy.storage import normalize_url

        if not normalize_url(url):
            return {"ok": False, "error": "Die Adresse ist ungültig."}

        client = Storage(url, access="read")
        try:
            info = client.info()
            rooms = client.rooms()
        except StorageError as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            client.close()
        items = sum(int(room.get("itemCount") or 0) for room in rooms)
        return {
            "ok": True,
            "url": client.url,
            "name": str(info.get("name") or "Lagerverwaltung"),
            "version": str(info.get("version") or ""),
            "rooms": len(rooms),
            "items": items,
        }

    def _google(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Verbindet, trennt oder meldet den Stand des Google-Kontos.

        Der Ablauf hat zwei Schritte, weil Google dazwischen den Nutzer fragt:
        `start` liefert die Adresse zum Zustimmen, `finish` nimmt den Code
        entgegen, den Google zurueckgibt.
        """
        from aquaticy.google import GoogleError, angabe_aus, consent_url, exchange_code

        action = str(payload.get("action", "state")).strip()
        settings = SESSION.settings()
        redirect = google_redirect(self.headers.get("Host", ""), https=self._https())

        if action == "start":
            darf_aendern = payload.get("write")
            if darf_aendern is None:
                darf_aendern = settings.google_write

            neu: dict[str, Any] = {}
            client_id = str(payload.get("client_id", "")).strip()
            if client_id and client_id != settings.google_client_id:
                neu[GOOGLE_ID_FIELD] = client_id
            secret = str(payload.get("client_secret", "")).strip()
            if secret:
                neu[GOOGLE_SECRET_FIELD] = secret
            if neu:
                neu["AQUATICY_GOOGLE"] = "true"
                neu["AQUATICY_GOOGLE_WRITE"] = "true" if darf_aendern else "false"
                try:
                    save_values(neu)
                except ValueError as exc:
                    return {"ok": False, "error": str(exc)}
                settings = SESSION.settings()
            if not settings.google_client_id or not settings.google_client_secret:
                return {"ok": False, "error": (
                    "Trag erst Client-ID und Client-Secret ein. Dann klick auf „Verbinden“. "
                    "Ohne beides kann Google die Anmeldung nicht abschließen.")}
            client_id = settings.google_client_id
            try:
                browser = secrets.token_urlsafe(32)
                state = google_state_new(getattr(SESSION.account, "id", "") or "",
                                         browser, redirect)
                self._queue_header(
                    "Set-Cookie",
                    f"{GOOGLE_FLOW_COOKIE}={browser}; Path=/google; "
                    f"Max-Age={int(GOOGLE_STATE_SECONDS)}; HttpOnly; SameSite=Lax"
                    + ("; Secure" if self._https() else ""))
                return {
                    "ok": True,
                    "url": consent_url(client_id, redirect, state,
                                       write=bool(darf_aendern)),
                    "redirect": redirect,
                    "write": bool(darf_aendern),
                    "state": state,
                }
            except GoogleError as exc:
                return {"ok": False, "error": str(exc)}

        if action == "finish":
            eingefuegt = str(payload.get("code", ""))

            state = (angabe_aus(eingefuegt, "state") if "state=" in eingefuegt
                     else str(payload.get("state", "")))
            redirect = google_state_redirect(state) or redirect
            if not google_state_take(state, getattr(SESSION.account, "id", "") or ""):
                return {"ok": False, "error": (
                    "Dieser Code gehört zu keiner Anmeldung, die du hier begonnen hast (oder "
                    "sie ist abgelaufen). Klick auf „Mit Google verbinden“ und stimme neu "
                    "zu.")}
            if not settings.google_client_id or not settings.google_client_secret:
                return {
                    "ok": False,
                    "error": (
                        "Trag erst Client-ID und Client-Secret ein. Dann klick auf "
                        "„Verbinden“. Ohne beides kann Google den Code nicht einlösen."
                    ),
                }
            client = google_client(settings)
            try:
                tokens = exchange_code(
                    settings.google_client_id,
                    settings.google_client_secret,
                    str(payload.get("code", "")),
                    redirect,
                )
                if not google_commit(getattr(SESSION.account, "id", "") or "", tokens, client):
                    return {"ok": False, "error": GOOGLE_STALE}
                return {"ok": True, **google_state(SESSION.settings())}
            except GoogleError as exc:
                return {"ok": False, "error": str(exc)}
            finally:
                client.close()

        if action == "disconnect":
            google_cut(getattr(SESSION.account, "id", "") or "")
            client = google_client(settings)
            try:
                client.disconnect()
            finally:
                client.close()
            return {"ok": True, **google_state(SESSION.settings())}

        return {"ok": True, **google_state(settings), "redirect": redirect}

    def _probe(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Testet Modell und Suchmaschine -- dasselbe, was `aquaticy setup` macht.

        Geprueft werden Modell und Adresse aus dem Formular, mit dem
        Schluessel, der dafuer hinterlegt ist. Schluessel selbst nimmt das
        Formular seit 12.0.0 Luna nicht mehr an -- die kommen ueber Add-ons.
        """
        from aquaticy.config import NO_KEY
        from aquaticy.keyvault import scrub
        from aquaticy.probe import check_llm, check_search

        settings = SESSION.settings()
        konto = SESSION.account is not None
        model = fix_model_id(str(payload.get("AQUATICY_MODEL", "")).strip()) or settings.model
        api_base = str(payload.get("AQUATICY_API_BASE", settings.api_base) or "").strip()
        if not SESSION.ultra:
            api_base = settings.api_base
        if api_base and not base_fits(api_base, model):
            api_base = ""
        des_betreibers = get_settings().api_base or ""

        vorschau = replace(
            settings, model=model, api_base=api_base,
            own_api_base=(api_base if konto and SESSION.ultra and api_base
                          and api_base != des_betreibers else ""),
        )
        quelle = vorschau.key_source(model)
        weg = vorschau.llm_kwargs_for(model)
        api_key = str(weg.get("api_key") or "")
        api_base = str(weg.get("api_base") or "")
        if not konto and api_base and api_base not in {settings.api_base or "",
                                                       des_betreibers}:
            api_key = NO_KEY

        backend = str(payload.get("AQUATICY_SEARCH_BACKEND", "")).strip() or settings.search_backend

        search_key = settings.search_key_for(backend)
        engines = str(payload.get("AQUATICY_SEARCH_ENGINES", settings.search_engines) or "").strip()
        instance = str(payload.get("AQUATICY_SEARXNG_URL", settings.searxng_url) or "").strip()
        if not SESSION.ultra:
            instance = settings.searxng_url

        kontingent = settings.quota if quelle != "own" else None
        try:
            from aquaticy.pace import own_gate
            from aquaticy.probe import PROBE_QUESTION, PROBE_TOKENS
            from aquaticy.usage import tokens

            if kontingent is not None:
                kontingent.reserve(tokens(PROBE_QUESTION) + PROBE_TOKENS, model)
            llm_ok, llm_msg = check_llm(model, api_key, api_base,
                                        pace_key=own_gate(api_key) if quelle == "own" else "")
        except Exception as exc:
            llm_ok, llm_msg = False, str(exc)
        # 20.2.5: Die Testsuche ist Serverarbeit wie jede Suche. Vorher zaehlte sie nicht: Ein
        # normales Konto konnte den bezahlten Suchdienst des Betreibers beliebig oft nutzen.
        from aquaticy import metering

        vorab = None
        try:
            vorab = metering.reserve_work(settings, "suche")
            search_ok, search_msg = check_search(backend, search_key, engines, instance)
            vorab.settle_work(metering.work_cost("suche"))
        except metering.QuotaExceeded as exc:
            search_ok, search_msg = False, str(exc)
        finally:
            if vorab is not None:
                vorab.cancel()

        geheim = [api_key, search_key, *settings.secrets()]
        return {
            "ok": llm_ok and search_ok,
            "llm": {"ok": llm_ok, "message": scrub(llm_msg, geheim), "model": model},
            "search": {"ok": search_ok, "message": scrub(search_msg, geheim),
                       "backend": backend},
        }

    def _ha_probe(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Sucht eine Instanz oder testet die eingetragenen Angaben.

        Damit klappt die Einrichtung in der Oberflaeche genauso wie mit
        `aquaticy connect-ha`: Knopf druecken, Adresse steht da, Token einfuegen,
        Knopf druecken, fertig.
        """
        from aquaticy.homeassistant import HomeAssistant, HomeAssistantError, discover

        if payload.get("action") == "discover":
            try:
                return {"ok": True, "found": discover()}
            except Exception as exc:
                return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

        from aquaticy.homeassistant import normalize_url

        settings = SESSION.settings()
        url = str(payload.get("url") or settings.ha_url).strip()
        eingetippt = str(payload.get("token") or "").strip()
        token = eingetippt or settings.ha_token
        if (not eingetippt and settings.ha_token and settings.ha_url
                and normalize_url(url) != normalize_url(settings.ha_url)):
            return {"ok": False, "error": (
                "Trag für eine neue Adresse auch den Token ein. Der "
                "gespeicherte geht nur an die gespeicherte Adresse."
            )}
        if not url or not token:
            return {"ok": False, "error": "Trag die Adresse und den Zugangsschlüssel ein."}
        if not normalize_url(url):
            return {"ok": False, "error": "Die Adresse ist ungültig."}
        client = HomeAssistant(url, token)
        try:
            hello = client.ping()
            counts = client.domains()
        except HomeAssistantError as exc:
            return {"ok": False, "error": str(exc)}
        gespeichert = False
        if payload.get("save") and (eingetippt or normalize_url(url)
                                    != normalize_url(settings.ha_url)):
            neu = {"AQUATICY_HA_URL": client.url}
            if eingetippt:
                neu[HA_TOKEN_FIELD] = eingetippt
            try:
                save_values(neu)
            except ValueError as exc:
                return {"ok": False, "error": str(exc)}
            gespeichert = True
        return {
            "ok": True,
            "name": hello,
            "url": client.url,
            "entities": sum(counts.values()),
            "domains": counts,
            "saved": gespeichert,

            "control": bool(SESSION.settings().ha_control),
        }

    def _send_ui(self) -> None:
        """Liefert die Oberflaeche und legt das Zugangswort als Cookie ab.

        So braucht nur der erste Aufruf die lange Adresse; danach kennt der
        Browser das Wort von selbst.
        """
        _warm_up_once()
        self._csp_nonce = secrets.token_urlsafe(18)
        self._csp_karten = maps_fuer_seite()
        body = with_state(ui_template(), nonce=self._csp_nonce).encode("utf-8")

        gepackt = accepts_gzip(self.headers.get("Accept-Encoding") or "")
        if gepackt:
            body = gzip.compress(body, compresslevel=5)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if gepackt:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Cache-Control", "no-store")
        if TOKEN:
            self._set_cookie(TOKEN_COOKIE, TOKEN, 30 * 86400)
        self.end_headers()
        self._inhalt(body)

    def _sse(self, text: str) -> bool:
        """Schreibt ein Stueck in den Ereignisstrom. `False` = niemand mehr da.

        Bricht die Verbindung ab -- Tab zu, Seite neu geladen, Handy im
        Standby -- läuft der Auftrag weiter. Ein Lauf gehört der Sitzung,
        nicht der einzelnen HTTP-Verbindung; das Ergebnis bleibt danach als
        Chat erhalten und kann auf einem anderen Gerät geöffnet werden.
        """
        try:
            self.wfile.write(text.encode("utf-8"))
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return False
        return True

    def _account_action(self, route: str, payload: dict[str, Any]) -> None:
        """Das eigene Konto verwalten (9.5.32).

        Daten loeschen, Konto loeschen und das Passwort aendern gehen nur mit
        dem Passwort -- eine offene Sitzung auf einem fremden Rechner soll
        dafuer nicht reichen. Fehlversuche zaehlen wie bei der Anmeldung.
        """
        konto = self._account()
        if AUTH is None or konto is None:
            self._json({"ok": False, "error": "Melde dich an."}, 401)
            return
        token = self._cookie(AUTH_COOKIE)
        if route == "/api/account/events-seen":
            AUTH.mark_events_seen(konto.id)
            self._json({"ok": True})
            return
        if route == "/api/account/logout-all":
            self._json({"ok": True, "ended": AUTH.logout_others(konto.id, token)})
            return
        schluessel = "konto:" + konto.id
        if LOGIN_FAILS.full(schluessel):
            self._json({"ok": False, "error": (
                "Zu viele falsche Passwörter. Warte eine Viertelstunde.")}, 429)
            return
        passwort = str(payload.get("password") or "")
        if route == "/api/account/password":
            try:
                AUTH.change_password(konto, passwort, str(payload.get("new_password") or ""),
                                     token)
            except ValueError as exc:
                if "bisherige" in str(exc):
                    LOGIN_FAILS.allow(schluessel)
                self._json({"ok": False, "error": str(exc)}, 400)
                return
            self._json({"ok": True})
            return
        verified = AUTH.authenticate(konto.email, passwort) if 0 < len(passwort) <= 128 else None
        if verified is None or verified.id != konto.id:
            LOGIN_FAILS.allow(schluessel)
            self._json({"ok": False, "error": "Das Passwort stimmt nicht."}, 403)
            return

        konto = verified
        if route == "/api/account/delete" and (
                str(payload.get("confirm") or "").strip().upper() != DELETE_WORD):
            self._json({"ok": False, "error": f"Tippe zur Bestätigung {DELETE_WORD} ein."},
                       400)
            return
        try:
            forget_account_runtime(konto)
        except TimeoutError as exc:
            self._json({"ok": False, "error": str(exc)}, 409)
            return
        if route == "/api/account/wipe":
            try:
                AUTH.wipe_data(konto)
            except ValueError as exc:
                self._json({"ok": False, "error": str(exc)}, 409)
                return

            with contextlib.suppress(Exception):
                start_user_scheduler(konto)
            self._json({"ok": True})
            return

        try:
            konto_entfernen(konto)
        except ValueError as exc:
            self._json({"ok": False, "error": str(exc)}, 409)
            return
        self._json_cookie({"ok": True, "deleted": True}, AUTH_COOKIE, "", 0)

    def _chat(self) -> None:
        """Fuehrt die Anfrage aus und streamt die Ereignisse als SSE."""
        secure = Cache(SESSION.settings().db_path).is_secure_chat(SESSION.chat_id())
        if secure and not host_feature_owner(SESSION.current()):
            self._json({"error": "Nur der Besitzer kann den Secure-Pro-Chat nutzen."}, 403)
            return
        kontingent = SESSION.settings().quota

        eigenes_modell = SESSION.settings().key_source(SESSION.settings().model) == "own"
        if kontingent is not None and not eigenes_modell:
            from aquaticy.quota import QuotaExceeded

            try:
                kontingent.check()
            except QuotaExceeded as exc:
                self._json(
                    {"error": str(exc), "code": "quota", "which": exc.which,
                     "usage": usage_view(SESSION.settings())},
                    429,
                )
                return
        payload = self._read_json()
        from aquaticy.keyvault import ohne_drive_schluessel

        # 20.4.0: Hier zuerst, sonst saehen ihn noch der Ai-guard und die Liste der Laeufe.
        message, gekuerzt = ohne_drive_schluessel(str(payload.get("message", "")).strip()), ""
        if len(message) > MAX_MESSAGE_CHARS:
            # 20.2.5: Vorher fehlte das Ende still -- das Modell hielt den Anfang fuer alles.
            grenze, laenge = MAX_MESSAGE_CHARS - 200, len(message)
            gekuerzt = kopf_gekuerzt(message, grenze).removeprefix(", ")
            message = f"{message[:grenze]}\n\n[Nachricht {gekuerzt}]"
        raw = payload.get("attachments")
        attachments = (
            [item for item in raw if isinstance(item, dict)][:MAX_UPLOADS]
            if isinstance(raw, list)
            else []
        )
        if any(blocked_upload(str(item.get("name") or "")) for item in attachments):
            self._json({"error": BLOCKED_UPLOAD_MESSAGE, "code": "blocked_upload"}, 400)
            return

        wunsch: dict[str, Any] = {
            name: payload[name]
            for name in (
                "mode", "effort", "structured", "recheck", "online", "sandbox", "agents", "fast",
                "visual_sources"
            )
            if name in payload
        }
        if "structured" not in wunsch and "thinking" in payload:
            wunsch["structured"] = payload["thinking"]
        if secure:
            wunsch.update(mode="normal", structured=False, recheck=False, sandbox=False,
                          visual_sources=False, agents=1)

        if payload.get("image_mode") not in (None, False):
            self._json({"error": "Diesen Modus gibt es nicht mehr."}, 400)
            return

        from aquaticy.uistate import clean as clean_state
        from aquaticy.uistate import wirksam

        gewuenscht = str(clean_state(wunsch, base=ui_state().read())["mode"])
        konflikt = chat_kind_conflict(
            SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION, gewuenscht)
        if konflikt:
            self._json({"error": konflikt, "code": "chat_kind"}, 409)
            return
        if gewuenscht == "code":
            wunsch.pop("online", None)
            wunsch.pop("visual_sources", None)
        stand = ui_state().write(wunsch) if wunsch else ui_state().read()
        selbst_gewaehlt = bool(stand["sandbox"])
        if not secure:
            # 21.3.4: "Extra High" schaltet alles an. Gespeichert bleiben die eigenen Schalter.
            stand = wirksam(stand, bilder=stand["effort"] != "xhigh" or bool(
                selected_vision_model(SESSION.settings())))
        mode = str(stand["mode"])
        effort = str(stand["effort"])
        structured = bool(stand["structured"])
        recheck = bool(stand["recheck"])
        online = bool(stand["online"])
        sandbox = bool(stand["sandbox"])
        agents = int(stand.get("agents", 12))
        visual_sources = bool(stand.get("visual_sources", False))
        # 21.1.2: Nur der Besitzer sieht und waehlt die Modelle auf seinem Rechner.
        medien_modell = str(payload.get("media_model") or "")[:200]
        if medien_modell and not host_feature_owner(
                SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION):
            medien_modell = ""
        # 21.3.4: links "Bilder" oder "Audio" gewaehlt -- die Nachricht beschreibt das Werk.
        medien_art = str(payload.get("media") or "")
        medien_art = medien_art if medien_art in ("bild", "video", "audio") and not secure else ""
        # 21.1.2: "Wiederholen" unter einer Antwort und das Gespraech mit dem Mikrofon.
        nochmal = str(payload.get("redo") or "")
        nochmal = nochmal if nochmal in ("letzte", "alt") else ""
        gesprochen = payload.get("spoken") is True and not secure
        agents = max(1, min(50 if effort == "xhigh" else 12, agents))
        # 18.0.0: Fast-Modus -- nie in Secure Pro und nie mit "Extra High". Weniger Agenten,
        # kurzes Nachdenken, keine zweite Runde. Strukturieren bleibt (sonst gar keine
        # Agenten), die gemerkten Schalter bleiben, wie sie sind.
        from aquaticy.agent import FAST_AGENTS, FAST_MODES

        fast = bool(stand.get("fast", False)) and mode in FAST_MODES and not secure
        if fast:
            agents, effort, recheck = min(agents, FAST_AGENTS), "low", False

        if mode == "code":
            online = True
            visual_sources = False

        vm_switch = False
        if mode == "code" and sandbox:
            konto_vorab = self._account()
            if (konto_vorab is not None and not getattr(konto_vorab, "ultra", False)):
                from aquaticy.aiguard import security_topic

                if not selbst_gewaehlt:
                    # Nur "Extra High" wollte die virtual machine. Dann geht es eben ohne sie.
                    sandbox = not security_topic(message)
                elif security_topic(message):
                    mode, sandbox, online, vm_switch = "normal", False, True, True
                    with contextlib.suppress(Exception):
                        ui_state().write({"mode": "normal", "sandbox": False})
        if visual_sources and not selected_vision_model(SESSION.settings()):
            self._json(
                {"error": "Webcams und Satellitenbilder brauchen ein bildfähiges "
                 "Hauptmodell oder ein Vision-Modell unter Chat → Modelle und Verbindungen."}, 400
            )
            return
        if not message and not attachments:
            self._json({"error": "leere Nachricht"}, 400)
            return
        if not message:
            message = "Sieh dir das Angehängte an und sag mir, worum es geht."

        konto = self._account()
        if konto is not None and AUTH is not None:
            AUTH.note_seen(konto.id, self._client_ip())
        if AIGUARD is not None and konto is not None:
            gesperrt = AIGUARD.is_banned(user_id=konto.id, ip=self._client_ip())
            if gesperrt is not None:
                from aquaticy.aiguard import BANNED_MESSAGE, ban_info

                self._json({"error": BANNED_MESSAGE, "code": "banned",
                            "ban": ban_info(gesperrt)}, 403)
                return
            aktueller = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
            if self._aiguard_text(konto, message, aktueller.chat_id(),
                                  previous_user_message(aktueller)):
                return

        if self._anhang_gefaehrlich(attachments):
            return
        session = SESSION.current() if isinstance(SESSION, SessionProxy) else SESSION
        session.chat_id()
        try:
            lauf = current_runs().start(message)
        except RunCapacityError as exc:
            self._json({"error": str(exc), "code": "busy"}, 429)
            return
        lauf.mode = mode
        # 17.3.1: Vormerken, bis der Browser die Antwort gezeigt hat -- im Profil, nicht nur im
        # Arbeitsspeicher. So steht sie auch nach einem Neustart oder auf einer anderen
        # Vercel-Instanz noch da.
        offen_db = session.settings().db_path
        with contextlib.suppress(Exception):
            from aquaticy.uistate import OffeneAntworten

            OffeneAntworten(offen_db).begin(lauf.id, session.chat_id())
        if session.chat_id():
            lauf.chat = session.chat_id()
            lauf.add({"type": "chat", "session_id": session.chat_id()})
        if gekuerzt:
            lauf.add({"type": "note",
                      "text": f"Deine Nachricht ist {gekuerzt}. Häng lange Texte als Datei an.",
                      "text_en": f"Your message was shortened: only the first {grenze:,} of "
                                 f"{laenge:,} characters. Attach long texts as a file."})
        if vm_switch:
            from aquaticy.aiguard import VM_SWITCH_MESSAGE

            lauf.add({"type": "mode_switch", "mode": "normal", "text": VM_SWITCH_MESSAGE})
        if kontingent is not None:
            kontingent.begin()
        seen_done = threading.Event()

        geheim = session.settings().secrets()

        def emit(name: str, payload: dict[str, Any]) -> None:
            kind = "chunk" if name == "answer_chunk" else name
            if geheim and kind not in ("chunk", "thought"):
                payload = scrub_payload(payload, geheim)
            if kind == "error":
                technisch = str(payload.get("message", ""))
                if payload.get("technisch"):
                    # 15.1.1: klarer Satz fuer den Browser, die genaue Meldung ins Terminal.
                    print(f"  [Fehler] {scrub_error(str(payload['technisch']), geheim)[:300]}",
                          flush=True)
                    payload = {k: v for k, v in payload.items() if k != "technisch"}
                oeffentlich = public_error(technisch)
                if oeffentlich != " ".join(technisch.split()):
                    print(f"  [Fehler] {scrub_error(technisch, geheim)[:300]}", flush=True)
                payload = {**payload, "message": oeffentlich}
            if AIGUARD is not None and konto is not None and kind == "abuse":
                with contextlib.suppress(Exception):
                    massnahme = AIGUARD.record_incident(
                        konto.id, str(payload.get("art") or ""),
                        payload.get("schwere") or 0,
                        chat=session.chat_id(), detail=str(payload.get("art") or ""),
                        enforce=not getattr(konto, "ultra", False), text=message)
                    if massnahme.kind == "ban":
                        lauf.add({"type": "banned"})
                    elif massnahme.kind == "chat":
                        lauf.add({"type": "chat_locked"})
            if kind == "done":
                seen_done.set()

                payload = {**payload, "visuals": fuer_seite(
                    payload.get("visuals"))} if payload.get("visuals") else payload
            lauf.add({"type": kind, **payload})

        def run() -> None:
            previous = getattr(_REQUEST, "session", None)
            _REQUEST.session = session
            try:
                # 21.1.2: Nicht mehr bei Ultra. Wer die Leitplanken abschaltet, will keine Pruefung
                # durch Aquaticy -- und sperren konnte sie ein Ultra-Konto nie. Sie kostete nur vor
                # jeder Antwort einen Modellaufruf. Ohne Ultra gehen sie gar nicht aus.
                if (AIGUARD is not None and konto is not None
                        and not getattr(konto, "ultra", False)
                        and not session.settings().legal_guard):
                    from aquaticy.aiguard import check_message

                    verdaechtig, grund = check_message(
                        AIGUARD, konto, message, session.settings(),
                        chat=session.chat_id())
                    if verdaechtig:
                        lauf.add({"type": "chunk", "text": grund})
                        lauf.add({"type": "banned"})
                        lauf.add({"type": "done"})
                        seen_done.set()
                        return
                SESSION.ask(
                    message,
                    emit,
                    attachments,
                    mode=mode,
                    structured=structured,
                    recheck=recheck,
                    effort=effort,
                    online=online,
                    sandbox=sandbox,
                    agents=agents,
                    **({"fast": True} if fast else {}),
                    **({"medien_modell": medien_modell} if medien_modell else {}),
                    **({"medien_art": medien_art} if medien_art else {}),
                    **({"nochmal": nochmal} if nochmal else {}),
                    **({"gesprochen": True} if gesprochen else {}),
                    visual_sources=visual_sources,
                )
            except Exception as exc:
                meldung = user_hint(exc)
                if meldung != GENERIC_ERROR:
                    meldung = public_error(scrub_error(meldung, geheim))
                else:
                    print(f"  [Fehler] Chat: {type(exc).__name__}")
                lauf.add({"type": "error", "message": meldung})
            finally:
                if not seen_done.is_set():
                    lauf.add({"type": "done"})
                # 17.3.1: vor lauf.finish() -- wer auf das Ende wartet (Vercel), speichert danach.
                with contextlib.suppress(Exception):
                    from aquaticy.uistate import OffeneAntworten

                    OffeneAntworten(offen_db, anlegen=False).finish(
                        lauf.id, session.chat_id() or lauf.chat)
                lauf.finish()
                if previous is None:
                    with contextlib.suppress(AttributeError):
                        del _REQUEST.session
                else:
                    _REQUEST.session = previous

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        self._stream_run(lauf, since=0)

    def _run_stream(self) -> None:
        """Haengt sich an einen Turn -- genau den mit dieser Kennung (seit 9.5.15)."""
        frage = parse_qs(urlsplit(self.path).query)
        kennung = (frage.get("id") or [""])[0]
        lauf = current_runs().get(kennung) if kennung else current_runs().latest()
        if lauf is None:
            self._json({"error": "kein Lauf"}, 404)
            return
        roh = (frage.get("since") or ["0"])[0]
        try:
            since = max(0, int(roh))
        except (TypeError, ValueError):
            since = 0
        self._stream_run(lauf, since=since)

    def _run_state(self) -> None:
        """Was gerade laeuft -- fuer die Seite, die eben geladen wurde."""
        lauf = current_runs().latest()
        zustand = lauf.state() if lauf is not None else {"running": False, "resume": False}
        if not zustand.get("resume"):
            # 17.3.1: Nichts im Arbeitsspeicher -- vielleicht eine Antwort, die fertig wurde,
            # waehrend das Fenster zu war (auch nach einem Neustart oder auf Vercel).
            from aquaticy.uistate import OffeneAntworten

            # Nur fuer den Chat, den die Seite gerade zeigt -- ein anderer Chat sieht den Lauf
            # nicht (test_v966). Die Startabfrage der Seite (?offen=1) fragt nach allen.
            alle = (parse_qs(urlsplit(self.path).query).get("offen") or [""])[0] == "1"
            gewaehlt = str(self.headers.get("X-Aquaticy-Chat", "") or "").strip()
            einst = SESSION.settings()
            verlauf = Cache(einst.db_path, einst.cache_ttl_hours)
            gespeichert = None if not alle and not gewaehlt else OffeneAntworten(
                einst.db_path).pending(lauf_lebt, chat=None if alle else gewaehlt,
                                       gibt_es=lambda c: bool(verlauf.chat_history(c, limit=1)))
            if gespeichert is not None:
                zustand = gespeichert
        self._json(zustand)

    def _stream_run(self, lauf: Run, since: int = 0) -> None:
        """Schickt die Ereignisse eines Laufs als SSE, ab *since*."""
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        # 17.3.1: Damit der Browser genau diesen Lauf als gesehen bestaetigen kann.
        self.send_header("X-Aquaticy-Run", lauf.id)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")

        self.send_header("Connection", "close")
        self.end_headers()

        self._sse(": los\n\n")

        stand = since
        while True:
            neue, stand, fertig = lauf.read(stand, HEARTBEAT_SECONDS)
            for event in neue:
                if not self._sse(f"data: {json.dumps(event, ensure_ascii=False)}\n\n"):
                    return
            if fertig and stand <= len(lauf.events):
                lauf.delivered = True
                return

            if not neue and not self._sse(": warte\n\n"):
                return


def _route_to(target: str) -> str:
    """Welche eigene Adresse benutzt das System, um *target* zu erreichen?

    Der UDP-"Verbindungsaufbau" schickt kein einziges Paket -- er laesst nur
    das Betriebssystem die Route waehlen und verraet damit die Adresse der
    passenden Netzwerkkarte. Das ist zuverlaessiger als
    ``gethostbyname(gethostname())``, das auf vielen Linux-Systemen
    127.0.1.1 liefert.
    """
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect((target, 9))
        address = probe.getsockname()[0]
    except OSError:
        return ""
    finally:
        probe.close()
    return "" if address.startswith("127.") else address


def lan_address() -> str:
    """Die eigene Adresse im heimischen Netz."""
    address = _route_to("8.8.8.8")
    if address and not is_tailscale(address):
        return address
    with contextlib.suppress(OSError):
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            candidate = str(info[4][0])
            if not candidate.startswith("127.") and not is_tailscale(candidate):
                return candidate
    return "" if is_tailscale(address) else address


def is_tailscale(address: str) -> bool:
    """Liegt *address* in einem der Tailscale-Adressbereiche?"""
    return cluster.tailscale_ip_ok(address)


def tailscale_address() -> str:
    """Die eigene Tailscale-Adresse, falls es eine gibt.

    100.100.100.100 ist der DNS-Dienst im Tailnet -- die Route dorthin fuehrt
    zwangslaeufig ueber die Tailscale-Karte. Ohne Tailscale gibt es keine
    solche Route und wir bekommen nichts Brauchbares zurueck.
    """
    address = _route_to("100.100.100.100")
    return address if is_tailscale(address) else ""


def is_public_host(host: str) -> bool:
    """Bindet *host* an mehr als nur den eigenen Rechner?"""
    return host not in ("127.0.0.1", "localhost", "::1", "")


def token_problem(token: str) -> str:
    """Prueft ein selbst gewaehltes Zugangswort. Leer = in Ordnung.

    Der Browser schickt das Wort als HTTP-Kopfzeile mit, und die darf nur
    ASCII enthalten -- ein "grün" kaeme dort nie an. Lieber gleich beim Start
    sagen als spaeter bei jedem Aufruf scheitern.
    """
    if not token:
        return ""
    if any(character.isspace() for character in token):
        return "Das Zugangswort darf keine Leerzeichen enthalten."
    if not token.isascii():
        umlauts = "".join(sorted({c for c in token if not c.isascii()}))
        return (
            f"Das Zugangswort darf keine Sonderzeichen enthalten ({umlauts}). "
            "Nimm ein Wort ohne Umlaute – also 'gruen' statt 'grün'."
        )
    # 20.2.5: auch + (in der Adresse ein Leerzeichen) und ; (dort endet das Cookie). Beides nahm
    # Aquaticy an und sperrte danach alle aus.
    if any(character in token for character in "?&#/%+;,\"\\"):
        return ("Das Zugangswort darf keins dieser Zeichen enthalten: ? & # / % + ; , \" \\ – sie "
                "zerlegen die Adresse oder das Cookie.")
    return ""


def new_token() -> str:
    """Kurzes Zugangswort -- muss auf einem Handy tippbar bleiben."""
    return secrets.token_urlsafe(9)


def addresses_for(host: str, port: int, token: str = "") -> list[tuple[str, str]]:
    """Alle Adressen, unter denen die Oberflaeche erreichbar ist.

    Gibt Paare aus Adresse und Erklaerung zurueck. Bei Bindung an alle
    Schnittstellen steht die lokale Adresse zuletzt, damit der Browser
    sie beim Start oeffnet. Bei einer einzelnen Schnittstelle gilt nur diese.
    """
    suffix = f"?token={token}" if token else ""
    found: list[tuple[str, str]] = []
    if is_public_host(host):
        if host == "0.0.0.0":
            lan = lan_address()
            if lan:
                found.append((lan, "im heimischen Netz"))
            tailscale = tailscale_address()
            if tailscale:
                found.append((tailscale, "über Tailscale"))
        else:
            found.append((host, "wie angegeben"))
    if host in ("::", "::1"):
        found = [(address, note) for address, note in found if address != "::"]
        found.append(("::1", "auf diesem Rechner"))
    elif host in ("0.0.0.0", "127.0.0.1", "localhost", ""):
        found.append(("127.0.0.1", "auf diesem Rechner"))
    return [(f"http://{'[' + address + ']' if ':' in address else address}:{port}/{suffix}",
             note) for address, note in found]


def urls_for(host: str, port: int, token: str = "") -> list[str]:
    """Nur die Adressen aus :func:`addresses_for`, ohne Erklaerungen."""
    return [url for url, _ in addresses_for(host, port, token)]


_WARMED = threading.Event()


def _warm_up() -> None:
    """Laedt LiteLLM im Hintergrund vor, damit die erste Antwort nicht wartet.

    Seit 11.2.1 erst, wenn jemand die Oberflaeche oeffnet, nicht schon beim
    Start: Ein Server, den niemand benutzt, spart so rund 190 MB.
    """
    with contextlib.suppress(Exception):
        import litellm  # noqa: F401


def _warm_up_once() -> None:
    """Startet :func:`_warm_up` beim ersten Seitenaufruf, danach nie wieder."""
    with _CACHE_LOCK:
        if _WARMED.is_set():
            return
        _WARMED.set()
    threading.Thread(target=_warm_up, daemon=True, name="aquaticy-warmup").start()


def _cluster_load() -> dict[str, Any]:
    """Wie viel dieser Server gerade zu tun hat -- fuer den Lastausgleich."""
    with SESSIONS._lock:
        sitzungen = list(SESSIONS._sessions.values())
    laeufe = 0
    for sitzung in [chat for s in sitzungen for chat in s.chat_sessions()]:
        with contextlib.suppress(Exception):
            buch = sitzung.runs
            with buch._lock:
                laeufe += sum(1 for lauf in buch._runs.values() if not lauf.done)
    last: dict[str, Any] = {"runs": laeufe, "sessions": len(sitzungen)}
    if SHARDING is not None:
        with contextlib.suppress(Exception):
            last["split"] = SHARDING.worker_status()
    return last


def _cluster_hardware() -> dict[str, Any]:
    """Hardware und Auslastung dieses Rechners fuer den Verbund (11.3.2 Sol).

    Der Master teilt danach ein, wer Modelle rechnet und wer nur die Website
    bedient; die Auslastungsanzeige zeigt es fuer jeden Server.
    """
    from aquaticy.local_model import installed_models
    from aquaticy.system import cpu_load, gpu_use, memory_use

    cpu, ram, gpu = cpu_load(), memory_use(), gpu_use()
    try:
        modelle = len(installed_models(OLLAMA_URL()))
    except Exception:
        modelle = 0
    return {"cores": cpu.get("cores"), "cpu_pct": cpu.get("percent"),
            "ram_gb": ram.get("total_gb"), "ram_used_gb": ram.get("used_gb"),
            "ram_pct": ram.get("percent"), "gpu": gpu.get("name", ""),
            "vram_gb": gpu.get("total_gb"), "vram_used_gb": gpu.get("used_gb"),
            "gpu_pct": gpu.get("percent"), "ollama_models": modelle}


def _cluster_wants_models(user_id: str) -> bool:
    """Rechnet dieses Konto mit lokalen Modellen? Dann gehoert es auf einen Modell-Server.

    Aus der .env seines Profils (wie _profile_settings), sonst die Vorgabe des
    Servers: Hauptmodell, Code-Modell, Agenten-Modell.
    """
    from aquaticy.local_model import local_name

    if AUTH is None or AUTH.account(user_id) is None:
        return False
    try:
        roh = read_env_file(AUTH.profile_dir(user_id) / ".env")
    except Exception:
        roh = {}
    vorgabe = get_settings()
    for feld, attr in (("AQUATICY_MODEL", "model"), ("AQUATICY_CODE_MODEL", "code_model"),
                       ("AQUATICY_SUBAGENT_MODEL", "subagent_model")):
        modell = str(roh.get(feld) or getattr(vorgabe, attr, "") or "").strip()
        if modell and (local_name(modell) or modell == SPLIT_MODEL_ID):
            return True
    return False


def _cluster_release(user_id: str) -> bool:
    """Gibt ein Konto an einen anderen Server ab -- nur, wenn hier nichts laeuft."""
    with SESSIONS._lock:
        sitzung = SESSIONS._sessions.get(user_id)
    if sitzung is not None:
        for chat in sitzung.chat_sessions():
            with contextlib.suppress(Exception), chat.runs._lock:
                if any(not lauf.done for lauf in chat.runs._runs.values()):
                    return False
    konto = AUTH.account(user_id) if AUTH is not None else None
    if konto is not None:
        forget_account_runtime(konto)
    return True


def _cluster_adopt(user_id: str) -> None:
    konto = AUTH.account(user_id) if AUTH is not None else None
    if konto is not None:
        start_user_scheduler(konto)


def _cluster_restart() -> None:
    """Nach dem Beitritt: einmal neu starten, damit alles die Daten des Verbunds liest."""
    print("  [Verbund] Starte neu, um die Daten des Verbunds zu laden ...", flush=True)
    _CLUSTER_RESTART.set()
    if SERVER is not None:
        SERVER.shutdown()


def cluster_view(session: Any) -> tuple[dict[str, Any], int]:
    """Der Verbund fuer die Dev settings -- nur fuer Ultra."""
    if not getattr(session, "ultra", False):
        return {"error": "Der Server-Verbund gehört zu Ultra.", "locked": True}, 403
    if CLUSTER is None:
        return {"error": "Der Verbund ist hier nicht verfügbar.", "enabled": False}, 200
    return _cluster_view_full(), 200


def _cluster_view_full() -> dict[str, Any]:
    """Der Verbund samt "Serverlast aufteilen" (10.2.0 Luna)."""
    antwort = CLUSTER.view()
    if SHARDING is not None:
        with contextlib.suppress(Exception):
            antwort["split"] = SHARDING.view()
    return antwort


def OLLAMA_URL() -> str:
    """Die Ollama-Adresse des Betreibers."""
    from aquaticy.system import ollama_base

    return ollama_base(get_settings())


def cluster_action(session: Any, payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Schalten, einladen, Code bestaetigen, entfernen, verlassen -- nur Ultra."""
    if not getattr(session, "ultra", False):
        return {"error": "Der Server-Verbund gehört zu Ultra.", "locked": True}, 403
    if CLUSTER is None:
        return {"error": "Der Verbund ist hier nicht verfügbar."}, 400
    aktion = str(payload.get("action", ""))
    try:
        if aktion == "enable":
            CLUSTER.set_enabled(bool(payload.get("on")))
        elif aktion == "invite":
            adresse = str(payload.get("address", "")).strip()
            port = cluster.parse_port(payload.get("port", DEFAULT_PORT))
            if not CLUSTER.enabled:
                return {"error": "Schalte den Server-Verbund zuerst ein."}, 400
            CLUSTER.invite(adresse, port)
        elif aktion == "confirm":
            CLUSTER.confirm(str(payload.get("id", "")), str(payload.get("code", "")))
        elif aktion == "remove":
            if not CLUSTER.is_master:
                return {"error": "Entfernen kann nur der Master."}, 403
            CLUSTER.remove(str(payload.get("node", "")))
        elif aktion == "failover":
            if not CLUSTER.is_master:
                return {"error": "Konten übernehmen kann nur der Master."}, 403
            CLUSTER.failover(str(payload.get("node", "")))
        elif aktion == "leave":
            CLUSTER.leave()
        elif aktion == "split":
            if not CLUSTER.is_master:
                return {"error": "Die Serverlast teilt nur der Master auf."}, 403
            an = payload.get("on") is True
            modell = str(payload.get("model") or "").strip()
            if an:
                from aquaticy.sharding import ollama_models

                if modell not in {m["name"] for m in ollama_models(OLLAMA_URL())}:
                    return {"error": "Dieses Modell gibt es in Ollama auf dem Master nicht."}, 400
            CLUSTER.set_split(an, modell)
            if SHARDING is not None:
                SHARDING.wake()
        elif aktion == "split-restart":
            if not CLUSTER.is_master:
                return {"error": "Neu verteilen kann nur der Master."}, 403
            if not CLUSTER.split_on:
                return {"error": "Schalte „Serverlast aufteilen“ zuerst ein."}, 400
            if SHARDING is not None:
                SHARDING.request_restart()
        else:
            return {"error": "Unbekannte Aktion."}, 400
    except cluster.ClusterError as exc:
        return {"error": str(exc)}, 400
    except (OSError, ValueError) as exc:
        print(f"  [Verbund] {type(exc).__name__}: {exc}", flush=True)
        return {"error": Hinweis("Der andere Server ist nicht erreichbar.")}, 502
    return _cluster_view_full(), 200


BACKUP_PORTS = 20
_PORT_BELEGT = {98, 48, 10048, 13, 10013}


def port_candidates(port: int) -> list[int]:
    """Der eingestellte Port und dahinter die Ersatz-Ports.

    Den UDP-Port des Server-Verbunds laesst die Liste aus, damit sich beides
    nicht verwechseln laesst. Port 0 heisst "irgendeiner" -- dann nur der.
    """
    port = int(port)
    if port == 0:
        return [0]
    out = [port]
    kandidat = port
    while len(out) <= BACKUP_PORTS and kandidat < 65535:
        kandidat += 1
        if kandidat != cluster.DISCOVERY_PORT:
            out.append(kandidat)
    if port < 1024 and DEFAULT_PORT not in out:
        out.append(DEFAULT_PORT)
    return out


def free_port(host: str, port: int) -> int:
    """Der erste freie Port ab *port* -- fuer die Adresse, die vor dem Start gezeigt wird."""
    for kandidat in port_candidates(port):
        familie = socket.AF_INET6 if ":" in host else socket.AF_INET
        with contextlib.closing(socket.socket(familie, socket.SOCK_STREAM)) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, kandidat))
            except OSError as exc:
                if exc.errno in _PORT_BELEGT:
                    continue
                raise
            return kandidat
    return port


VERBINDUNG_WEG = (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError)


class AquaticyServer(ThreadingHTTPServer):
    """Der Webserver -- ohne Ablaufverfolgung im Terminal fuer jede abgerissene Leitung.

    Die Standardbibliothek druckte bei jedem "Connection reset by peer" einen
    ganzen Traceback (gemeldet mit Python 3.14, ueber Tailscale). Jetzt bleibt
    ein Abbruch durch die Gegenseite still, alles andere steht als eine Zeile da.
    """

    request_queue_size = 128

    max_connections = 256

    def __init__(self, server_address: tuple[str, int], handler: Any,
                 bind_and_activate: bool = True) -> None:
        self.address_family = socket.AF_INET6 if ":" in server_address[0] else socket.AF_INET
        self._connection_slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(server_address, handler, bind_and_activate=bind_and_activate)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._connection_slots.acquire(blocking=False):
            try:
                self._reject_overload(request)
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connection_slots.release()
            raise

    def _reject_overload(self, request: Any) -> None:
        with contextlib.suppress(OSError):
            request.settimeout(0.1)
            request.sendall(b"HTTP/1.1 503 Service Unavailable\r\n"
                            b"Content-Length: 0\r\nConnection: close\r\n"
                            b"Cache-Control: no-store\r\nRetry-After: 1\r\n"
                            b"X-Content-Type-Options: nosniff\r\nX-Frame-Options: DENY\r\n"
                            b"Referrer-Policy: no-referrer\r\n"
                            b"Content-Security-Policy: default-src 'none'; "
                            b"frame-ancestors 'none'\r\n\r\n")

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            self._serve_connection(request, client_address)
        finally:
            self._connection_slots.release()

    def _serve_connection(self, request: Any, client_address: Any) -> None:
        super().process_request_thread(request, client_address)

    def handle_error(self, request: Any, client_address: Any) -> None:
        fehler = sys.exc_info()[1]
        if isinstance(fehler, VERBINDUNG_WEG):
            return
        wer = client_address[0] if client_address else "?"
        print(f"  [Verbindung] {wer}: {type(fehler).__name__}", flush=True)


def bind_server(host: str, port: int) -> ThreadingHTTPServer:
    """Der Webserver auf dem eingestellten Port -- oder dem naechsten freien (9.6.8 Sol).

    Ein belegter oder gesperrter Port ist kein Grund, nicht zu starten: Aquaticy
    nimmt den naechsten und sagt im Terminal, welcher es geworden ist.
    """
    letzter: OSError | None = None
    for kandidat in port_candidates(port):
        try:
            return AquaticyServer((host, kandidat), Handler)
        except OSError as exc:
            if exc.errno not in _PORT_BELEGT:
                raise
            letzter = exc
    raise letzter or OSError("Kein freier Port gefunden.")


class PublicHandler(Handler):
    """Der Eingang fuer den Cloudflare-Tunnel (11.1.0): hier kommt alles aus dem Internet.

    Er hoert nur auf 127.0.0.1 -- cloudflared erreicht ihn, das Netz nicht.
    Drei Dinge sind anders als am normalen Eingang:

    * Die Adresse des Besuchers kommt von Cloudflare (``CF-Connecting-IP``).
      Sonst saehen alle aus wie 127.0.0.1: eine Anfragegrenze fuer alle, und
      die Regeln fuer neue Konten galten nicht (Loopback ist dort ausgenommen).
    * Der Server-Verbund ist hier nicht erreichbar. Er vertraut dem eigenen
      Netz, und dazu gehoert 127.0.0.1.
    * Die Verbindung gilt als verschluesselt: der Besucher spricht HTTPS mit
      Cloudflare. Cookies gehen deshalb nur mit "Secure" raus.
    """

    public_entry = True

    def _client_ip(self) -> str:
        import ipaddress

        roh = (self.headers.get("CF-Connecting-IP") or "").strip() if self.headers else ""
        with contextlib.suppress(ValueError):
            if roh:
                return str(ipaddress.ip_address(roh.split("%", 1)[0]))
        return str(self.client_address[0] if self.client_address else "unknown")

    def _https(self) -> bool:
        return True

    def _origin_ok(self) -> bool:
        """Wie sonst -- und die eigene Domain zaehlt auch dann, wenn der Tunnel
        den Host umschreibt. Fremde Seiten kommen weiter nicht durch."""
        if super()._origin_ok():
            return True
        herkunft = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if herkunft in {"cross-site", "same-site"} or WEBSITE is None:
            return False
        origin = (self.headers.get("Origin") or "").strip().lower()
        return origin == f"https://{WEBSITE.config.domain}"

    def _cluster_route(self) -> None:
        self.responded = False
        self._json({"error": "unbekannter Pfad"}, 404)


class _TLSServer(AquaticyServer):
    """HTTPS fuer den Tunnel-Eingang.

    Der TLS-Handschlag laeuft im Faden der Verbindung, nicht in der Schleife,
    die Verbindungen annimmt -- ein haengender Client hielte sonst alle auf.
    """

    #: 18.2.2: Nur Verbindungen von Prozessen des eigenen Benutzers (cloudflared ist unser
    #: Kindprozess). Vorher glaubte der Tunnel-Eingang jedem Prozess auf dem Rechner die
    #: Absenderadresse in CF-Connecting-IP.
    nur_eigener_nutzer = False

    def __init__(self, address: tuple[str, int], handler: Any, context: Any) -> None:
        self.context = context
        super().__init__(address, handler)

    def _reject_overload(self, request: Any) -> None:
        return

    def _serve_connection(self, request: Any, client_address: Any) -> None:
        import ssl

        if self.nur_eigener_nutzer and not eigener_prozess(client_address,
                                                            self.server_address):
            with contextlib.suppress(OSError):
                request.close()
            return
        try:
            request.settimeout(15)
            request = self.context.wrap_socket(request, server_side=True)
            request.settimeout(None)
        except (ssl.SSLError, OSError):
            with contextlib.suppress(OSError):
                request.close()
            return
        super()._serve_connection(request, client_address)


class _PublicTLSServer(_TLSServer):
    nur_eigener_nutzer = True


def _proc_hex(adresse: str, port: int) -> str | None:
    """127.0.0.1:8443 in der Schreibweise von /proc/net/tcp (``0100007F:20FB``)."""
    import ipaddress
    import struct

    try:
        ip = ipaddress.ip_address(adresse)
    except ValueError:
        return None
    if ip.version == 4:
        return f"{struct.unpack('<I', ip.packed)[0]:08X}:{port:04X}"
    teile = struct.unpack("<IIII", ip.packed)
    return "".join(f"{t:08X}" for t in teile) + f":{port:04X}"


def peer_uid(client: Any, server: Any, proc: Path = Path("/proc/net")) -> int | None:
    """Unter welchem Benutzer laeuft der Prozess am anderen Ende dieser lokalen Verbindung?

    Liest /proc/net/tcp(6) (nur Linux). None: nicht feststellbar.
    """
    with contextlib.suppress(TypeError, ValueError, IndexError):
        eigen = _proc_hex(str(client[0]), int(client[1]))
        ziel = _proc_hex(str(server[0]), int(server[1]))
        if eigen is None or ziel is None:
            return None
        for datei in ("tcp", "tcp6"):
            try:
                zeilen = (proc / datei).read_text(encoding="ascii").splitlines()[1:]
            except OSError:
                continue
            for zeile in zeilen:
                felder = zeile.split()
                if len(felder) > 7 and felder[1] == eigen and felder[2] == ziel:
                    return int(felder[7])
    return None


_UID_UNBEKANNT_GEMELDET: list[bool] = []


def eigener_prozess(client: Any, server: Any, proc: Path = Path("/proc/net")) -> bool:
    """Kommt die Verbindung von einem Prozess dieses Benutzers? Wo das nicht feststellbar
    ist (kein Linux), bleibt es beim Bisherigen: nur 127.0.0.1.

    19.0.1: Unter Linux heisst "nicht feststellbar" jetzt nein. Vorher liess eine fehlende Zeile
    in /proc/net/tcp jeden lokalen Prozess durch -- samt eigenem CF-Connecting-IP.
    """
    getuid = getattr(os, "getuid", None)
    if getuid is None or not (proc / "tcp").exists():
        return True
    uid = peer_uid(client, server, proc=proc)
    if uid is None and not _UID_UNBEKANNT_GEMELDET:
        _UID_UNBEKANNT_GEMELDET.append(True)
        print("  [Tunnel] Absender einer Verbindung nicht feststellbar (/proc/net/tcp) -- "
              "abgelehnt.", flush=True)
    return uid is not None and uid == getuid()


class _HomeTLSServer(_TLSServer):
    """HTTPS-Eingang im Heimnetz: derselbe Handler wie der normale -- dieselbe Anmeldung."""


def _start_home_https(host: str, data_dir: Path, http_port: int) -> None:
    """Startet https://aquaticy.local und https://<rechner>.ts.net (15.5.5).

    Nur wenn Aquaticy im Heimnetz erreichbar ist (--lan oder Hintergrund). Nichts davon darf
    den Start kosten: ohne Zertifikat bleibt es bei der normalen Adresse.
    """
    global HOME_TLS, HOME_SERVER, HOME_ANNOUNCER
    from aquaticy import homename

    if not is_public_host(host) or not homename.enabled():
        return
    adressen = [a for a in (lan_address(), tailscale_address()) if a]
    server = None
    try:
        tls = homename.HomeTLS(data_dir, adressen)
        wunsch = homename.port()
        kontext = tls.load(wunsch)
        letzter: OSError | None = None
        server = None
        for kandidat in port_candidates(wunsch):
            try:
                server = _HomeTLSServer((host, kandidat), Handler, kontext)
                break
            except OSError as exc:
                if exc.errno not in _PORT_BELEGT:
                    raise
                letzter = exc
        if server is None:
            raise letzter or OSError("Kein freier Port gefunden.")
        if server.server_address[1] != wunsch:
            server.context = tls.load(server.server_address[1])
    except Exception as exc:
        if server is not None:
            server.server_close()
        print(f"  [HTTPS] nicht gestartet: {type(exc).__name__}: {exc}", flush=True)
        return
    threading.Thread(target=server.serve_forever, name="aquaticy-https", daemon=True).start()
    HOME_TLS, HOME_SERVER = tls, server
    ansage = homename.Announcer()
    if ansage.start(lan_address(), server.server_address[1]):
        HOME_ANNOUNCER = ansage
    else:
        tls.notes.append(ansage.reason)
    for url, note in tls.urls:
        print(f"  {url} ({note})", flush=True)
    for note in tls.notes:
        print(f"  [HTTPS] {note}", flush=True)
    print(f"  Zertifikat fürs Heimnetz: http://{lan_address() or '<IP>'}:{http_port}"
          "/zertifikat – einmal je Gerät vertrauen.", flush=True)


def _stop_home_https() -> None:
    global HOME_TLS, HOME_SERVER, HOME_ANNOUNCER
    if HOME_ANNOUNCER is not None:
        HOME_ANNOUNCER.stop()
        HOME_ANNOUNCER = None
    if HOME_SERVER is not None:
        with contextlib.suppress(Exception):
            HOME_SERVER.shutdown()
            HOME_SERVER.server_close()
        HOME_SERVER = None
    HOME_TLS = None


def bind_public(context: Any, port: int) -> ThreadingHTTPServer:
    """Der Tunnel-Eingang: nur 127.0.0.1, nur HTTPS, auf *port* oder dem naechsten freien."""
    letzter: OSError | None = None
    for kandidat in port_candidates(port):
        try:
            return _PublicTLSServer(("127.0.0.1", kandidat), PublicHandler, context)
        except OSError as exc:
            if exc.errno not in _PORT_BELEGT:
                raise
            letzter = exc
    raise letzter or OSError("Kein freier Port gefunden.")


def _start_website(data_dir: Path) -> tuple[Any, Any]:
    """Startet Tunnel-Eingang und Website, wenn eine Domain eingerichtet ist.

    Returns: (Website, Eingang) -- oder (None, None). Nichts davon darf den
    Start kosten: ohne Website laeuft Aquaticy eben im Heimnetz.
    """
    from aquaticy import website

    try:
        seite = website.from_settings(data_dir)
    except website.WebsiteError as exc:
        print(f"  [Website] {exc}", flush=True)
        return None, None
    if seite is None:
        return None, None
    try:
        eingang = bind_public(seite.tls(), seite.config.public_port)
    except Exception as exc:
        print(f"  [Website] Eingang nicht gestartet: {type(exc).__name__}: {exc}", flush=True)
        return None, None
    threading.Thread(target=eingang.serve_forever, name="aquaticy-public", daemon=True).start()
    seite.start(eingang.server_address[1])
    print(f"  Website:    https://{seite.config.domain}/ (über Cloudflare)", flush=True)
    return seite, eingang


class AlreadyRunning(RuntimeError):
    """Ein anderes Aquaticy arbeitet schon mit diesem Datenordner (9.6.9 Luna)."""


class DataDirLock:
    """Haelt den Datenordner fuer genau einen laufenden Server.

    Seit dem Ersatz-Port (9.6.8 Sol) brach ein versehentlich zweimal
    gestartetes Aquaticy nicht mehr ab, sondern lief auf dem naechsten Port
    mit denselben Daten mit -- Auftraege liefen doppelt, Schreibzugriffe
    kamen sich in die Quere. Die Sperre gibt das Betriebssystem frei, sobald
    der Prozess endet, auch nach einem harten Absturz.
    """

    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "aquaticy.lock"
        self._file: Any = open(self.path, "a+b")  # noqa: SIM115
        try:
            self._lock()
        except OSError as exc:
            self._file.close()
            raise AlreadyRunning(
                "Aquaticy läuft mit diesem Datenordner schon – ein zweites Mal "
                "starten würde Aufträge doppelt ausführen.") from exc

    def _lock(self) -> None:
        if sys.platform == "win32":
            import msvcrt

            self._file.seek(0)
            msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            return
        import fcntl

        fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def release(self) -> None:
        if self._file.closed:
            return
        with contextlib.suppress(OSError):
            if sys.platform == "win32":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
        self._file.close()


def serve(
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
    token: str = "",
) -> None:
    """Startet die Oberflaeche und blockiert, bis Strg+C kommt.

    Den Zugang schuetzen die Konten: ohne Anmeldung gibt es nichts ausser der
    Anmeldeseite. *token* ist eine freiwillige zweite Schranke davor
    (``aquaticy web --token``) -- gesetzt wird es nur, wenn man es angibt.

    Raises:
        AlreadyRunning: wenn ein anderes Aquaticy denselben Datenordner nutzt.
    """
    sperre = DataDirLock(get_settings().data_dir)
    try:
        _serve(host, port, open_browser, token)
    except BaseException:
        _stop_schedulers()
        raise
    finally:
        sperre.release()
    if _CLUSTER_RESTART.is_set():
        import sys

        with contextlib.suppress(Exception):
            sys.stdout.flush()
            sys.stderr.flush()
        os.execv(sys.executable, [sys.executable, "-c", "from aquaticy.cli import main; main()",
                                 *sys.argv[1:]])


CODE_CHAT_ONLY = "Das ist ein Code-Chat. Für Normal oder Pro startest du einen neuen Chat."
CHAT_NOT_CODE = "Das ist ein Chat für Normal und Pro. Für Code startest du einen neuen Code-Chat."


def chat_kind_conflict(session: Any, mode: str) -> str:
    """Passt der Modus zum offenen Chat? Returns: "" -- oder warum nicht (13.0.0 Luna).

    Ein Chat bleibt, was er ist: Code-Chats und normale Chats mischen sich nicht.
    """
    try:
        settings = session.settings()
        if Cache(settings.db_path).is_secure_chat(session.chat_id()):
            return "" if mode == "normal" else "Secure Pro nutzt seinen eigenen Chat-Modus."
        art = Cache(settings.db_path, settings.cache_ttl_hours).chat_mode(session.chat_id())
    except Exception:
        return ""
    if art is None or art["kind"] == chat_kind_of(mode):
        return ""
    return CODE_CHAT_ONLY if art["kind"] == "code" else CHAT_NOT_CODE


def auth_banner(store: AuthStore) -> list[str]:
    """Was beim Start ueber das Konto im Terminal steht (13.0.0 Luna, seit 18.0.0 immer so).

    Das Konto -- oder, solange es keins gibt, der Einrichtungscode, mit dem man es im Browser
    anlegt.
    """
    eins = store.ensure_owner_ultra()
    if eins is None:
        return ["  Konto:      noch keins. Leg es im Browser an.",
                f"  Einrichtungscode: {store.ultra_code} (geheim halten; oder: aquaticy account)"]
    zeilen = [f"  Konto:      {eins.username} (Ultra, Einzelkonto)"]
    weitere = len(store.accounts()) - 1
    if weitere > 0:
        zeilen.append(f"  Hinweis:    {weitere} ältere Konten können sich nicht anmelden. Mehrere "
                      "Konten gibt es nur in Aquaticy-Server (aquaticy account --use NAME).")
    return zeilen


def _serve(host: str, port: int, open_browser: bool, token: str) -> None:
    global AUTH, TOKEN

    _CLUSTER_RESTART.clear()
    TOKEN = token
    data_dir = get_settings().data_dir
    code = pro_code_for(data_dir)
    from aquaticy.auth import ultra_code_for

    ultra = ultra_code_for(data_dir)
    # 18.0.0: immer genau ein Konto. Mehrere Konten gibt es nur in Aquaticy-Server.
    AUTH = AuthStore(data_dir, code, ultra, single=True)
    global AIGUARD
    from aquaticy.aiguard import guard_for

    AIGUARD = guard_for(data_dir)
    for zeile in auth_banner(AUTH):
        print(zeile)

    try:
        from aquaticy.sandbox import sweep

        threading.Thread(target=sweep, daemon=True).start()
    except Exception:  # pragma: no cover
        pass

    try:
        global COWORKER_SCHEDULER
        from aquaticy import coworker as coworker_mod

        COWORKER_SCHEDULER = coworker_mod.Scheduler(SESSION.settings, plan=lambda: "ultra")
        COWORKER_SCHEDULER.start()
        for account in AUTH.active_accounts():
            start_user_scheduler(account)

        with contextlib.suppress(Exception):
            _bridge_runner(DEFAULT_SESSION).ensure_running()
    except Exception:  # pragma: no cover
        pass
    try:
        server = bind_server(host, port)
    except BaseException:
        _stop_schedulers()
        raise
    if server.server_address[1] != port:
        print(f"  Aquaticy läuft auf Port {server.server_address[1]}.")
        for address, note in addresses_for(host, server.server_address[1], token):
            print(f"  {address} ({note})")
    port = server.server_address[1]
    global SERVER, CLUSTER, ALTMODELLE_DIR, SHARDING
    research_stop: threading.Event | None = None
    research_worker: threading.Thread | None = None
    from aquaticy.secure_pro import Watcher

    def security_notice(text: str) -> bool | None:
        """Warnung an WhatsApp/Signal. None: kein Messenger gekoppelt (dann nur der Chat).

        15.5.5: alert_owner statt notify_owner -- Warnungen gehen auch raus, wenn der Chat
        ueber den Messenger aus ist. Vorher zaehlten sie still als zugestellt.
        """
        if AUTH is None or not AUTH.single:
            return None
        owner = AUTH.ensure_owner_ultra()
        if owner is None or _native_paused(owner):
            return None
        hub = _native_hub(SESSIONS.get(owner))
        hub.ensure_running()
        if not hub.owner_channels():
            return None
        return bool(hub.alert_owner(text))

    def security_report(text: str) -> bool:
        """Wichtiges aus Secure Pro erscheint im Secure-Pro-Chat (14.1.3 Luna)."""
        from aquaticy.agent import new_session_id

        if AUTH is None or not AUTH.single:
            return False
        owner = AUTH.ensure_owner_ultra()
        if owner is None or _native_paused(owner):
            return False
        settings = SESSIONS.get(owner).settings()
        cache = Cache(settings.db_path, settings.cache_ttl_hours)
        chat = cache.latest_secure_chat()
        if not chat:
            chat = new_session_id()
            cache.mark_secure_chat(chat)
            cache.rename_chat(chat, "Secure Pro")
        from aquaticy.secure_pro import SIGNATURE

        inhalt = text.removeprefix(SIGNATURE + "\n")
        cache.add_history(chat, "🛡 Secure Pro · Meldung", inhalt, {"secure_report": True},
                          mode="normal")
        with contextlib.suppress(Exception):
            cache.mark_unread(chat, reason="secure")
        return True

    global SECURE_WATCHER
    security_watcher = Watcher(data_dir, security_notice, security_report)
    SECURE_WATCHER = security_watcher

    try:
        from aquaticy.learning import Learning
        from aquaticy.research import start_cleanup

        research_stop, research_worker = start_cleanup(Learning(data_dir).research)
        SERVER = server

        # 16.0.0: Auto-Upgrading ist entfernt. Die alte Zustandsdatei wird einmal ausgewertet
        # (gebaute Fassung -> Ausgangsmodell) und geloescht.
        from aquaticy import altmodelle

        ALTMODELLE_DIR = data_dir
        with contextlib.suppress(Exception):
            altmodelle.aufraeumen(data_dir)
        # 16.0.0: "Helfer & Grenzen" ist entfernt -- frueher gespeicherte Werte gelten nicht mehr.
        with contextlib.suppress(Exception):
            from aquaticy.config import forget_stored_limits

            forget_stored_limits(data_dir)

        try:
            frage = cluster.TerminalPrompt()
            CLUSTER = cluster.Cluster(data_dir, host=host, port=port, version=VERSION_LABEL,
                                      hooks=cluster.Hooks(load=_cluster_load,
                                                          release=_cluster_release,
                                                          adopt=_cluster_adopt,
                                                          restart=_cluster_restart, ask=frage,
                                                          hardware=_cluster_hardware,
                                                          wants_models=_cluster_wants_models))
            frage.cluster = CLUSTER
            CLUSTER.start()

            from aquaticy import sharding

            SHARDING = sharding.Manager(
                CLUSTER, OLLAMA_URL, lambda: int(get_settings().context_tokens or 0))
            SHARDING.start()
            if CLUSTER.joined:
                rolle = "Master" if CLUSTER.is_master else "Mitglied"
                print(f"  Verbund:    {rolle}, {len(CLUSTER.members())} Server")
        except Exception as exc:  # pragma: no cover
            print(f"  [Verbund] nicht gestartet: {type(exc).__name__}: {exc}")
            CLUSTER = None
        global WEBSITE, PUBLIC_SERVER, LAN_ONLY
        WEBSITE, PUBLIC_SERVER = _start_website(data_dir)
        LAN_ONLY = WEBSITE is not None
        _start_home_https(host, data_dir, port)
        if open_browser:
            local = urls_for(host, port, token)[-1]
            threading.Timer(0.6, lambda: webbrowser.open(local)).start()
        security_watcher.start()
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        security_watcher.stop()
        SECURE_WATCHER = None
        server.server_close()
        if PUBLIC_SERVER is not None:
            with contextlib.suppress(Exception):
                PUBLIC_SERVER.shutdown()
                PUBLIC_SERVER.server_close()
            PUBLIC_SERVER = None
        if WEBSITE is not None:
            WEBSITE.stop()
            WEBSITE = None
        _stop_home_https()
        LAN_ONLY = False
        if research_stop is not None and research_worker is not None:
            research_stop.set()
            research_worker.join(timeout=6)
        if SHARDING is not None:
            SHARDING.stop()
            SHARDING = None
        if CLUSTER is not None:
            CLUSTER.stop()
        ALTMODELLE_DIR = None
        _stop_schedulers()
        TOKEN = ""
        AUTH = None

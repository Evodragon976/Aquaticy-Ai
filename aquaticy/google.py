"""Gmail und Google Kalender -- standardmaessig lesend.

Aquaticy AI soll auf die Frage "wann ist mein naechster Termin" nicht das Web
durchsuchen muessen. Dieses Modul holt Termine und Mails direkt beim
Konto des Nutzers ab.

**Lesen als Standard.** Erst mit ausdruecklicher Erlaubnis kommen Rechte fuer
Termine und Mail-Entwuerfe hinzu. Aquaticy bietet weder Senden noch Loeschen
an. Googles `gmail.compose` erlaubt technisch auch Senden; die Beschraenkung
auf Entwuerfe wird deshalb zusaetzlich durch die festen API-Pfade erzwungen.

**Aus, bis jemand es einschaltet.** Ohne `AQUATICY_GOOGLE=true` und ohne
hinterlegtes Konto existieren die Werkzeuge fuer das Modell gar nicht.

**Die Anmeldedaten bleiben hier.** Access- und Refresh-Token liegen
verschluesselt im Datenordner (AES-256-GCM, Schluesseldatei wie beim
Speicher) und gehen nie an den Browser -- der erfaehrt nur, ob ein Konto
verbunden ist und welche Adresse es hat.

Angebunden wird ueber die OAuth-Variante fuer Desktop-Programme: der Nutzer
bestaetigt bei Google, Google schickt ihn auf `http://localhost:<port>`
zurueck, und von dort holt sich aquaticy den Code ab. Wer die Oberflaeche vom
Handy aus bedient, kopiert stattdessen die Adresse aus der Adresszeile --
darin steht derselbe Code.
"""

from __future__ import annotations

import base64
import contextlib
import json
import math
import os
import re
import tempfile
import threading
import time
import weakref
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from aquaticy import zeichensatz, zeit
from aquaticy.jsonutil import loads

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR_API = "https://www.googleapis.com/calendar/v3"


SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
)


CALENDAR_WRITE_SCOPE = "https://www.googleapis.com/auth/calendar.events"
MAIL_WRITE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
WRITE_SCOPES = (*SCOPES, CALENDAR_WRITE_SCOPE, MAIL_WRITE_SCOPE)


def granted_write(scopes: list[str]) -> tuple[bool, bool] | None:
    """Was Google fuer das Aendern wirklich erlaubt hat: (Kalender, Mail).

    Google laesst den Nutzer jedes Recht einzeln abwaehlen -- die Zustimmung kann
    also "nur lesen" sein, obwohl "Aendern erlaubt" an war (12.5.6 Sol). `None` heisst:
    unbekannt (eine Verbindung aus der Zeit, bevor die Rechte gespeichert wurden).
    """
    if not scopes:
        return None
    menge = set(scopes)
    kalender = bool(menge & {CALENDAR_WRITE_SCOPE, "https://www.googleapis.com/auth/calendar"})
    mail = bool(menge & {MAIL_WRITE_SCOPE, "https://www.googleapis.com/auth/gmail.modify",
                         "https://mail.google.com/"})
    return kalender, mail


TOKEN_FILE = "google.json"


EXPIRY_MARGIN = 60


MAX_RESULTS = 20


MAX_BODY_CHARS = 6000

REQUEST_TIMEOUT = 20
MAX_TOKEN_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 64 * 1024 * 1024

_STORE_LOCKS: weakref.WeakValueDictionary[str, Any] = weakref.WeakValueDictionary()
_STORE_LOCKS_LOCK = threading.Lock()


def _store_lock(path: Path) -> Any:
    with _STORE_LOCKS_LOCK:
        key = str(path.resolve())
        lock = _STORE_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _STORE_LOCKS[key] = lock
        return lock


class GoogleError(RuntimeError):
    """Etwas an der Google-Anbindung ging schief."""


class NotConnected(GoogleError):
    """Es ist gar kein Konto verbunden."""


@dataclass(slots=True)
class Tokens:
    """Was nach der Anmeldung uebrig bleibt."""

    access_token: str = ""
    refresh_token: str = ""
    expires_at: float = 0.0
    email: str = ""
    scopes: list[str] = field(default_factory=list)

    @property
    def stale(self) -> bool:
        return not self.access_token or time.time() >= self.expires_at - EXPIRY_MARGIN


class TokenStore:
    """Legt die Token verschluesselt im Datenordner ab."""

    def __init__(self, data_dir: Path, passphrase: str = "") -> None:
        self.path = Path(data_dir) / TOKEN_FILE
        self._key_path = Path(data_dir) / "memory.key"
        self._passphrase = passphrase
        self._lock = _store_lock(self.path)
        self._refresh_lock = _store_lock(self.path.with_name(self.path.name + ".refresh"))
        self._cipher_value: Any = None

    def _cipher(self) -> Any:
        from aquaticy.memory import Cipher

        with self._lock:
            if self._cipher_value is None:
                self._cipher_value = Cipher(self._key_path, self._passphrase, "google")
            return self._cipher_value

    def load(self) -> Tokens:
        from aquaticy.jsonutil import loads

        with self._lock:
            try:
                with self.path.open("rb") as handle:
                    encrypted = handle.read(MAX_TOKEN_BYTES + 1)
                if len(encrypted) > MAX_TOKEN_BYTES:
                    return Tokens()
                token = encrypted.decode("utf-8").strip()
                raw = self._cipher().decrypt(token)
                data = loads(raw) if raw else {}
                if not isinstance(data, dict):
                    return Tokens()
                if any(not isinstance(data.get(k, ""), str)
                       for k in ("access_token", "refresh_token", "email")):
                    return Tokens()
                expiry_raw = data.get("expires_at", 0)
                if not isinstance(expiry_raw, (str, int, float)):
                    return Tokens()
                expiry = float(expiry_raw or 0)
                scopes = data.get("scopes") or []
                if (not math.isfinite(expiry) or expiry < 0 or not isinstance(scopes, list)
                        or any(not isinstance(scope, str) for scope in scopes)):
                    return Tokens()
                tokens = Tokens(access_token=data.get("access_token", ""),
                                refresh_token=data.get("refresh_token", ""), expires_at=expiry,
                                email=data.get("email", ""), scopes=scopes)
                if self._cipher().needs_rewrite(token):
                    # 19.0.0: alte Fernet-Datei (AES-128) gleich auf AES-256-GCM umstellen.
                    with contextlib.suppress(OSError):
                        self.save(tokens)
                return tokens
            except (OSError, ValueError, TypeError, OverflowError):
                return Tokens()

    def save(self, tokens: Tokens) -> None:
        from aquaticy.memory import secure_file

        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            encrypted = self._cipher().encrypt(json.dumps(asdict(tokens), ensure_ascii=False))
            fd, temporary = tempfile.mkstemp(prefix=".google-", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    secure_file(Path(temporary))
                    handle.write(encrypted)
                os.replace(temporary, self.path)
            finally:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(temporary)

    def replace_if_current(self, expected: Tokens, updated: Tokens) -> bool:
        """Eine spaete Providerantwort darf Trennen/Neuverbinden nicht rueckgaengig machen."""
        with self._lock:
            if not expected.refresh_token or self.load() != expected:
                return False
            self.save(updated)
            return True

    def clear(self) -> None:
        with self._lock, contextlib.suppress(FileNotFoundError):
            self.path.unlink()


def consent_url(
    client_id: str, redirect_uri: str, state: str = "", *, write: bool = False
) -> str:
    """Die Adresse, auf der der Nutzer bei Google zustimmt.

    `access_type=offline` sorgt fuer ein Refresh-Token, `prompt=consent`
    dafuer, dass Google es auch beim zweiten Mal wieder mitschickt -- sonst
    bekommt man beim erneuten Verbinden keines und die Sitzung endet nach
    einer Stunde.
    """
    if not client_id:
        raise GoogleError("Es fehlt die Client-ID. Siehe Einrichtung in der README.")
    query = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(WRITE_SCOPES if write else SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    if state:
        query["state"] = state
    return f"{AUTH_URL}?{urlencode(query)}"


def code_from(text: str) -> str:
    """Zieht den Code aus dem, was der Nutzer einfuegt.

    Erlaubt ist beides: die ganze Adresse aus der Adresszeile oder nur der
    Code. Wer vom Handy aus verbindet, kopiert die Adresse -- der Browser
    zeigt dann zwar eine Fehlerseite, aber der Code steht in der Zeile.
    """
    text = (text or "").strip()
    if text.startswith(("http://", "https://")):
        return angabe_aus(text, "code")
    return text


def angabe_aus(adresse: str, name: str) -> str:
    """Eine Angabe hinter dem "?" einer eingefuegten Adresse. Leer, wenn sie fehlt oder das gar
    keine Adresse ist: "http://[" warf vorher einen rohen Fehler (20.2.4)."""
    try:
        return (parse_qs(urlparse(adresse.strip()).query).get(name) or [""])[0].strip()
    except ValueError:
        return ""


def exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str) -> Tokens:
    """Tauscht den Code gegen Access- und Refresh-Token."""
    code = code_from(code)
    if not code:
        raise GoogleError("Kein Code angekommen.")
    payload = {
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }
    data = _token_request(payload)
    tokens = Tokens(
        access_token=str(data.get("access_token", "")),
        refresh_token=str(data.get("refresh_token", "")),
        expires_at=time.time() + float(data.get("expires_in", 3600) or 3600),
        scopes=str(data.get("scope", "")).split(),
    )
    if not tokens.refresh_token:
        raise GoogleError(
            "Google hat kein Refresh-Token geschickt. Das passiert, wenn der Zugriff "
            "schon einmal erteilt wurde: unter myaccount.google.com/permissions den "
            "Eintrag entfernen und noch einmal verbinden."
        )
    return tokens


def refresh_tokens(client_id: str, client_secret: str, tokens: Tokens) -> Tokens:
    """Holt ein frisches Access-Token und uebernimmt ein rotiertes Refresh-Token."""
    if not tokens.refresh_token:
        raise NotConnected("Kein Konto verbunden.")
    data = _token_request(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": tokens.refresh_token,
            "grant_type": "refresh_token",
        }
    )
    tokens.access_token = str(data.get("access_token", ""))
    if data.get("refresh_token"):
        tokens.refresh_token = str(data["refresh_token"])
    tokens.expires_at = time.time() + float(data.get("expires_in", 3600) or 3600)
    if "scope" in data:
        tokens.scopes = str(data["scope"]).split()
    return tokens


def _bounded_request(client: httpx.Client | None, method: str, url: str, *,
                     limit: int | None = None, **kwargs: Any) -> httpx.Response:
    from aquaticy.netguard import read_response

    stream = client.stream if client is not None else httpx.stream
    deadline = time.monotonic() + REQUEST_TIMEOUT
    with stream(method, url, timeout=REQUEST_TIMEOUT, follow_redirects=False, **kwargs) as response:
        body = read_response(response, MAX_RESPONSE_BYTES if limit is None else limit,
                             deadline)
        headers = {key: value for key, value in response.headers.items()
                   if key.lower() not in {
                       "content-encoding", "content-length", "transfer-encoding"}}
        return httpx.Response(response.status_code, headers=headers, content=body)


def _token_request(payload: dict[str, str]) -> dict[str, Any]:
    try:
        response = _bounded_request(None, "POST", TOKEN_URL, data=payload,
                                    limit=MAX_TOKEN_BYTES)
    except httpx.HTTPError as exc:
        raise GoogleError(f"Google nicht erreichbar: {exc}") from exc
    if response.status_code >= 400:
        raise GoogleError(_explain(response))
    try:
        data = loads(response.content)
        if not isinstance(data, dict) or not isinstance(data.get("access_token"), str) \
                or not re.fullmatch(r"[!-~]{1,65536}", data["access_token"]):
            raise ValueError
        expiry = data.get("expires_in", 3600)
        if isinstance(expiry, bool):
            raise ValueError
        seconds = float(expiry)
        if not math.isfinite(seconds) or seconds <= 0 or not math.isfinite(time.time() + seconds):
            raise ValueError
        if "refresh_token" in data and not isinstance(data["refresh_token"], str):
            raise ValueError
        if "scope" in data and not isinstance(data["scope"], str):
            raise ValueError
        return data
    except (ValueError, TypeError, OverflowError) as exc:
        raise GoogleError("Google hat keine gültigen Zugangsdaten geschickt.") from exc


def _explain(response: httpx.Response) -> str:
    """Aus einer Google-Fehlerantwort einen Satz machen, der weiterhilft."""
    detail = ""
    with contextlib.suppress(ValueError):
        body = loads(response.content)
        if isinstance(body, dict):
            fehler = body.get("error")
            detail = str(
                body.get("error_description")
                or (fehler.get("message") if isinstance(fehler, dict) else "")
                or fehler
                or ""
            )
    if "redirect_uri_mismatch" in detail:
        return ("Google kennt diese Rücksprung-Adresse nicht. Lege in der Google Cloud Console "
                "eine OAuth-Client-ID vom Typ „Desktop-App“ an und trag sie hier ein.")
    if response.status_code == 401:
        return f"Google lehnt die Anmeldung ab ({detail or 'nicht autorisiert'})."
    if response.status_code == 403:
        return (
            f"Google verweigert den Zugriff ({detail or 'kein Recht'}). Sind Gmail- und "
            "Kalender-API im Projekt aktiviert und das Konto als Testnutzer eingetragen?"
        )
    return f"Google antwortet mit {response.status_code}: {detail or 'kein Grund genannt'}"


class Google:
    """Liest Mails und Termine eines verbundenen Kontos."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        store: TokenStore,
        client: httpx.Client | None = None,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.store = store
        self._http = client or httpx.Client(timeout=REQUEST_TIMEOUT)

    def tokens(self) -> Tokens:
        return self.store.load()

    def connected(self) -> bool:
        return bool(self.tokens().refresh_token)

    def account(self) -> str:
        """Die Adresse des verbundenen Kontos, oder "" wenn keines da ist."""
        return self.tokens().email

    def write_access(self) -> tuple[bool, bool] | None:
        """(Termine aendern erlaubt, Entwuerfe erlaubt) -- oder None, wenn unbekannt."""
        return granted_write(self.tokens().scopes)

    def disconnect(self) -> None:
        self.store.clear()

    def remember(self, tokens: Tokens) -> None:
        """Neue Token uebernehmen und die Kontoadresse dazu holen."""
        self.store.save(tokens)
        previous = replace(tokens, scopes=list(tokens.scopes))
        with contextlib.suppress(GoogleError):
            tokens.email = self._email()
        self.store.replace_if_current(previous, tokens)

    def _email(self) -> str:
        data = self._get("https://www.googleapis.com/oauth2/v2/userinfo", {})
        return str(data.get("email", ""))

    def _access(self) -> str:
        tokens = self.tokens()
        if not tokens.refresh_token:
            raise NotConnected(
                "Kein Google-Konto verbunden. In den Einstellungen unter "
                "'Gmail & Kalender' verbinden."
            )
        if tokens.stale:
            with self.store._refresh_lock:
                tokens = self.tokens()
                if not tokens.refresh_token:
                    raise NotConnected("Die Verbindung zu Google wurde inzwischen getrennt.")
                if not tokens.stale:
                    return tokens.access_token
                previous = replace(tokens, scopes=list(tokens.scopes))
                refresh_tokens(self.client_id, self.client_secret, tokens)
                if not self.store.replace_if_current(previous, tokens):
                    current = self.tokens()
                    if current.refresh_token == previous.refresh_token and not current.stale:
                        return current.access_token
                    raise NotConnected(
                        "Die Verbindung zu Google hat sich geändert. Versuch es noch einmal.")
        return tokens.access_token

    def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._access()}"}
        try:
            response = _bounded_request(self._http, "GET", url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise GoogleError(f"Google nicht erreichbar: {exc}") from exc
        if response.status_code >= 400:
            raise GoogleError(_explain(response))
        try:
            result = loads(response.content)
            if not isinstance(result, dict):
                raise ValueError
            return result
        except ValueError as exc:
            raise GoogleError("Google hat keine verwertbare Antwort geschickt.") from exc

    def events(self, days: int = 7, query: str = "", count: int = 10) -> list[dict[str, Any]]:
        """Termine der naechsten *days* Tage, zeitlich sortiert.

        `singleEvents` loest Serientermine in einzelne auf -- ohne das kommt
        eine woechentliche Besprechung als ein einziger Eintrag von 2019
        zurueck, und die Frage "was ist morgen" waere nicht zu beantworten.
        """
        days = max(1, min(int(days or 7), 365))
        now = datetime.now(UTC)
        params: dict[str, Any] = {
            "timeMin": now.isoformat().replace("+00:00", "Z"),
            "timeMax": (now + timedelta(days=days)).isoformat().replace("+00:00", "Z"),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": max(1, min(int(count or 10), MAX_RESULTS)),
        }
        if query:
            params["q"] = query
        data = self._get(f"{CALENDAR_API}/calendars/primary/events", params)
        return [_event(item) for item in data.get("items", [])]

    def search_mail(self, query: str = "", count: int = 8) -> list[dict[str, Any]]:
        """Sucht Mails. *query* ist die Gmail-Suchsyntax (`from:`, `newer_than:` ...)."""
        count = max(1, min(int(count or 8), MAX_RESULTS))
        params: dict[str, Any] = {"maxResults": count}
        if query:
            params["q"] = query
        listing = self._get(f"{GMAIL_API}/messages", params)
        out: list[dict[str, Any]] = []
        for item in listing.get("messages", [])[:count]:
            with contextlib.suppress(GoogleError):
                out.append(self._headers(str(item.get("id", ""))))
        return [entry for entry in out if entry]

    def _headers(self, message_id: str) -> dict[str, Any]:
        """Absender, Betreff, Datum -- ohne den Text zu laden."""
        message_id = _resource_id(message_id)
        data = self._get(
            f"{GMAIL_API}/messages/{message_id}",
            {
                "format": "metadata",
                "metadataHeaders": ["From", "To", "Subject", "Date"],
            },
        )
        headers = {
            str(item.get("name", "")).lower(): _header_text(str(item.get("value", "")))
            for item in (data.get("payload") or {}).get("headers", [])
        }
        return {
            "id": message_id,
            "from": headers.get("from", ""),
            "to": headers.get("to", ""),
            "subject": headers.get("subject", "(kein Betreff)"),
            "date": headers.get("date", ""),
            "snippet": _unescape(str(data.get("snippet", ""))),
            "unread": "UNREAD" in (data.get("labelIds") or []),
        }

    def read_mail(self, message_id: str) -> dict[str, Any]:
        """Holt den Text einer Mail."""
        message_id = message_id or ""
        if not message_id.strip():
            raise GoogleError("Ohne Kennung lässt sich keine Mail lesen.")
        message_id = _resource_id(message_id)
        data = self._get(f"{GMAIL_API}/messages/{message_id}", {"format": "full"})
        headers = {
            str(item.get("name", "")).lower(): _header_text(str(item.get("value", "")))
            for item in (data.get("payload") or {}).get("headers", [])
        }
        body = _body_text(data.get("payload") or {})
        return {
            "id": message_id,
            "from": headers.get("from", ""),
            "to": headers.get("to", ""),
            "subject": headers.get("subject", "(kein Betreff)"),
            "date": headers.get("date", ""),
            "text": body[:MAX_BODY_CHARS],
            "shortened": len(body) > MAX_BODY_CHARS,
        }

    def _write(
        self,
        method: str,
        url: str,
        payload: dict[str, Any],
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._access()}"}
        try:
            response = _bounded_request(self._http, method, url, json=payload,
                                        params=params or {}, headers=headers)
        except httpx.HTTPError as exc:
            raise GoogleError(f"Google nicht erreichbar: {exc}") from exc
        if response.status_code == 403:
            raise GoogleError(
                "Google verweigert das Schreiben. Wahrscheinlich wurde beim "
                "Verbinden nur Lesen erlaubt -- in den Einstellungen "
                "'Ändern erlaubt' setzen und neu verbinden."
            )
        if response.status_code >= 400:
            raise GoogleError(_explain(response))
        try:
            data = loads(response.content)
            if not isinstance(data, dict):
                raise ValueError("Ungültiges JSON-Objekt")
            if data.get("error") or not isinstance(data.get("id"), str) or not data["id"]:
                raise ValueError("Google hat die Änderung nicht bestätigt")
            return data
        except ValueError as exc:
            raise GoogleError("Google hat die Änderung nicht bestätigt. Prüfe dein Konto, "
                              "bevor du den Schreibauftrag wiederholst.") from exc

    def create_event(
        self,
        summary: str,
        start: str,
        end: str = "",
        *,
        description: str = "",
        location: str = "",
        whole_day: bool = False,
    ) -> dict[str, Any]:
        """Legt einen Termin im Hauptkalender an.

        Zeiten kommen als ISO-8601 (`2026-09-08T14:00:00`). Ohne Ende dauert
        der Termin eine Stunde -- das ist die uebliche Annahme und besser als
        eine Fehlermeldung ueber ein fehlendes Feld.
        """
        summary = " ".join(str(summary).split())[:300]
        if not summary:
            raise GoogleError("Ein Termin braucht einen Titel.")
        if not start:
            raise GoogleError("Ein Termin braucht einen Anfang.")
        payload: dict[str, Any] = {"summary": summary}
        if description:
            payload["description"] = str(description)[:4000]
        if location:
            payload["location"] = str(location)[:300]
        payload["start"], payload["end"] = _times(start, end, whole_day)
        data = self._write("POST", f"{CALENDAR_API}/calendars/primary/events", payload)
        return {
            "created": True,
            "id": str(data.get("id", "")),
            "link": str(data.get("htmlLink", "")),
            "event": _event(data),
        }

    def event(self, event_id: str) -> dict[str, Any]:
        """Ein einzelner Termin -- damit die Rueckfrage sagen kann, welcher gemeint ist."""
        kennung = _resource_id(str(event_id))
        return _event(self._get(f"{CALENDAR_API}/calendars/primary/events/{kennung}", {}))

    def update_event(
        self,
        event_id: str,
        *,
        summary: str = "",
        start: str = "",
        end: str = "",
        description: str | None = None,
        location: str | None = None,
        whole_day: bool = False,
    ) -> dict[str, Any]:
        """Aendert einen bestehenden Termin.

        Geaendert wird nur, was mitgegeben wird (PATCH): wer den Titel
        korrigiert, soll nicht versehentlich die Uhrzeit loeschen.
        """
        event_id = str(event_id)
        if not event_id.strip():
            raise GoogleError("Ohne Kennung des Termins geht es nicht.")
        event_id = _resource_id(event_id)
        payload: dict[str, Any] = {}
        if summary:
            payload["summary"] = " ".join(str(summary).split())[:300]
        if description is not None:
            payload["description"] = str(description)[:4000]
        if location is not None:
            payload["location"] = str(location)[:300]
        if start:
            if end:
                payload["start"], payload["end"] = _times(start, end, whole_day)
            else:
                payload["start"] = _start_time(start, whole_day)
        elif end:
            payload["end"] = _end_time(end, whole_day)
        if not payload:
            raise GoogleError("Es wurde nichts genannt, was sich ändern soll.")
        data = self._write(
            "PATCH", f"{CALENDAR_API}/calendars/primary/events/{event_id}", payload
        )
        return {
            "updated": True,
            "id": str(data.get("id", "")),
            "link": str(data.get("htmlLink", "")),
            "event": _event(data),
        }

    def create_draft(
        self, to: str, subject: str, body: str, *, cc: str = ""
    ) -> dict[str, Any]:
        """Legt einen Mail-Entwurf an -- verschickt wird nichts.

        Der Entwurf steht danach in Gmail unter "Entwürfe". Ob er hinausgeht,
        entscheidet ein Mensch. Dieses Werkzeug verwendet nur den Entwurfs-Endpunkt.
        """
        from email.message import EmailMessage

        subject = " ".join(str(subject).split())[:300]
        if not subject and not body:
            raise GoogleError("Ein Entwurf ohne Betreff und ohne Text wäre leer.")

        nachricht = EmailMessage()
        if to:
            nachricht["To"] = mail_addresses(to)
        if cc:
            nachricht["Cc"] = mail_addresses(cc)
        nachricht["Subject"] = subject
        nachricht.set_content(str(body or ""), charset="utf-8", cte="8bit")
        codiert = base64.urlsafe_b64encode(nachricht.as_bytes()).decode("ascii")
        data = self._write(
            "POST", f"{GMAIL_API}/drafts", {"message": {"raw": codiert}}
        )
        return {
            "drafted": True,
            "id": str(data.get("id", "")),
            "to": to,
            "subject": subject,
            "note": "Liegt in Gmail unter 'Entwürfe'. Verschickt wurde nichts.",
        }

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._http.close()


def _resource_id(value: str) -> str:
    """Nur eine opake Mail-/Termin-Kennung, nie Pfade, Query oder Escape-Sequenzen."""
    value = value.strip(" ")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,1024}", value):
        raise GoogleError("Diese Mail oder diesen Termin finde ich nicht.")
    return value


_ADRESSE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")

MAX_RECIPIENTS = 20


def mail_addresses(text: str) -> str:
    """Prueft eine Empfaengerliste und schreibt sie sauber neu.

    Raises:
        GoogleError: bei Zeilenumbruechen, unlesbaren oder zu vielen Adressen.
    """
    from email.utils import formataddr, getaddresses

    roh = str(text or "")
    if any(zeichen in roh for zeichen in "\r\n\x00"):
        raise GoogleError("Empfänger dürfen keine Zeilenumbrüche enthalten.")
    paare = [(name, adresse.strip()) for name, adresse in getaddresses([roh]) if adresse.strip()]
    if not paare:
        raise GoogleError("Keine gültige Empfängeradresse.")
    if len(paare) > MAX_RECIPIENTS:
        raise GoogleError(f"Höchstens {MAX_RECIPIENTS} Empfänger je Entwurf.")
    for _, adresse in paare:
        if not _ADRESSE.fullmatch(adresse):
            raise GoogleError(f"'{adresse[:80]}' ist keine gültige Mailadresse.")
    return ", ".join(formataddr((" ".join(name.split())[:80], adresse)) for name, adresse in paare)
def _start_time(start: str, whole_day: bool) -> dict[str, str]:
    raw = str(start).strip()
    try:
        if whole_day or (len(raw) == 10 and "T" not in raw):
            return {"date": datetime.fromisoformat(raw[:10]).date().isoformat()}
        return {"dateTime": _calendar_datetime(raw).isoformat()}
    except (ValueError, OverflowError) as exc:
        raise GoogleError("Der Kalender braucht ein gültiges Datum oder eine ISO-Uhrzeit.") from exc


def _times(start: str, end: str, whole_day: bool) -> tuple[dict[str, str], dict[str, str]]:
    """Validierte Zeiten; beim Anlegen ohne Ende eine Stunde bzw. einen Tag."""
    end = str(end or "").strip()
    first = _start_time(start, whole_day)
    try:
        if "date" in first:
            # 19.0.1: Bei ganzen Tagen ist das Ende der letzte Tag (einschliesslich). Google
            # will den Tag danach -- vorher endete "Urlaub bis 24.12." am 23.12., und ein
            # Termin mit gleichem Anfang und Ende wurde abgelehnt.
            begin = datetime.fromisoformat(first["date"])
            letzter = datetime.fromisoformat(str(end).strip()[:10]) if end else begin
            if letzter < begin:
                raise ValueError("Ende vor Anfang")
            return first, {"date": (letzter + timedelta(days=1)).date().isoformat()}
        begin = _calendar_datetime(first["dateTime"])
        finish = _calendar_datetime(end) if end else begin + timedelta(hours=1)
        if finish <= begin:
            raise ValueError("Ende vor Anfang")
        return first, {"dateTime": finish.isoformat()}
    except (ValueError, OverflowError) as exc:
        raise GoogleError("Das Ende muss nach dem Anfang liegen und ein gültiges Datum sein.") \
            from exc


def _calendar_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=zeit.BERLIN)


def _end_time(end: str, whole_day: bool) -> dict[str, str]:
    """Formatiert eine einzelne PATCH-Endzeit ohne den Start anzufassen."""
    value = str(end).strip()
    if whole_day or (len(value) == 10 and "T" not in value):
        try:  # 19.0.1: letzter Tag einschliesslich -> Google: der Tag danach
            return {"date": (datetime.fromisoformat(value[:10]) + timedelta(days=1))
                    .date().isoformat()}
        except (ValueError, OverflowError) as exc:
            raise GoogleError(f"Mit '{end}' kann der Kalender nichts anfangen.") from exc
    try:
        return {"dateTime": _calendar_datetime(value).isoformat()}
    except ValueError as exc:
        raise GoogleError(f"Mit '{end}' kann der Kalender nichts anfangen.") from exc


def _event(item: dict[str, Any]) -> dict[str, Any]:
    start = item.get("start") or {}
    end = item.get("end") or {}
    whole_day = "date" in start
    ende = str(end.get("dateTime") or end.get("date") or "")
    if whole_day and end.get("date"):
        # 19.0.1: Google nennt den Tag nach dem Ende -- gezeigt wird der letzte Tag.
        with contextlib.suppress(ValueError, OverflowError):
            ende = (datetime.fromisoformat(ende[:10]) - timedelta(days=1)).date().isoformat()
    return {

        "id": str(item.get("id", "")),
        "summary": str(item.get("summary", "(ohne Titel)")),
        "start": str(start.get("dateTime") or start.get("date") or ""),
        "end": ende,
        "whole_day": whole_day,
        "location": str(item.get("location", "")),
        "description": str(item.get("description", ""))[:500],
        "organizer": str((item.get("organizer") or {}).get("email", "")),
        "attendees": [
            str(person.get("email", "")) for person in (item.get("attendees") or [])[:10]
        ],
    }


def _header_text(value: str) -> str:
    from email.errors import HeaderParseError

    try:
        return _kopf_lesen(value)
    except (ValueError, HeaderParseError):
        # 20.2.4: Werbung kuerzt solche Zeilen oft mittendrin. Eine einzige Mail mit kaputtem
        # Betreff liess vorher die ganze Mailsuche scheitern.
        return _KODIERT.sub(_stueck_lesen, value)


def _kopf_lesen(value: str) -> str:
    from email.header import decode_header

    result = []
    for part, charset in decode_header(value):
        if isinstance(part, bytes):
            part = _alphabet_lesen(part, charset or "ascii")
        result.append(part)
    return "".join(result)


_KODIERT = re.compile(r"=\?([^?\s]{1,40})\?[bB]\?([A-Za-z0-9+/]*)=*\?=")


def _stueck_lesen(treffer: re.Match[str]) -> str:
    """Ein kodiertes Stueck, so weit es sich lesen laesst."""
    roh = treffer[2][:len(treffer[2]) // 4 * 4]
    return _alphabet_lesen(base64.b64decode(roh), treffer[1])


def _alphabet_lesen(roh: bytes, alphabet: str) -> str:
    """Ein Alphabet, das es nicht gibt oder das hier nicht passt, versteckt keinen Text."""
    return roh.decode(zeichensatz.alphabet(alphabet) or "utf-8", "replace")


def _body_text(payload: dict[str, Any]) -> str:
    """Sucht den Textteil einer Mail -- lieber Klartext als HTML."""
    plain = _find_part(payload, "text/plain")
    if plain.strip():
        return plain
    html = _find_part(payload, "text/html")
    return _strip_tags(html)[:MAX_BODY_CHARS + 1] if html else ""


def _find_part(part: dict[str, Any], wanted: str) -> str:
    from email.message import Message

    if not isinstance(part, dict) or part.get("filename"):
        return ""
    headers = {str(h.get("name", "")).lower(): str(h.get("value", ""))
               for h in part.get("headers", []) if isinstance(h, dict)}
    if headers.get("content-disposition", "").strip().lower().startswith("attachment"):
        return ""
    mime = str(part.get("mimeType", "")).split(";", 1)[0].strip().lower()
    if mime == wanted:
        message = Message()
        message["Content-Type"] = headers.get("content-type", wanted)
        return _decode(str((part.get("body") or {}).get("data", "")),
                       charset=message.get_content_charset() or "utf-8",
                       limit=1_000_000 if wanted == "text/html" else MAX_BODY_CHARS + 1)
    found_parts: list[str] = []
    limit = 1_000_000 if wanted == "text/html" else MAX_BODY_CHARS + 1
    length = 0
    for child in part.get("parts") or []:
        found = _find_part(child, wanted)
        if found:
            found_parts.append(found)
            length += len(found) + 1
            if mime == "multipart/alternative" or length >= limit:
                break
    return "\n".join(found_parts)[:limit]


def _decode(data: str, charset: str = "utf-8", limit: int = MAX_BODY_CHARS + 1) -> str:
    """Gmail liefert base64url mit fehlendem Padding."""
    if not data:
        return ""
    import binascii

    with contextlib.suppress(ValueError, binascii.Error):
        max_encoded = (limit * 4 + 2) // 3 * 4
        limited = data[:max_encoded]
        padded = limited + "=" * (-len(limited) % 4)
        return _alphabet_lesen(base64.urlsafe_b64decode(padded), charset)[:limit]
    return ""


#: 20.2.4: "[^<>]" statt "[^>]" und der Leerraum nur ab seinem Anfang. Vorher pruefte jedes "<"
#: den Rest der Mail: Eine einzige fremde Mail mit 1 MB "<" hielt den Server viele Minuten an.
_TAG = re.compile(r"<[^<>]+>")
_SPACE = re.compile(r"(?<![ \t])[ \t]*\n\s*\n\s*")
_SKRIPT_ANFANG = re.compile(r"<(script|style)(?![\w-])", re.IGNORECASE)


def _ohne_skripte(html: str) -> str:
    """Script- und Style-Teile weg -- in einem Durchgang, auch wenn das Ende fehlt."""
    klein = html.lower()
    if len(klein) != len(html):  # seltene Zeichen, die klein laenger sind ("İ")
        klein = "".join(z.lower() if len(z.lower()) == 1 else z for z in html)
    teile: list[str] = []
    stelle = 0
    while anfang := _SKRIPT_ANFANG.search(html, stelle):
        teile += [html[stelle:anfang.start()], " "]
        ende = klein.find(f"</{anfang.group(1).lower()}", anfang.end())
        if ende < 0:
            return "".join(teile)  # nie geschlossen: Der Rest ist Skript, kein Text.
        zu = html.find(">", ende)
        stelle = zu + 1 if zu >= 0 else len(html)
    return "".join([*teile, html[stelle:]])


def _strip_tags(html: str) -> str:
    text = _ohne_skripte(html)
    text = re.sub(r"(?i)<br\b[^<>]*>", "\n", text)
    text = re.sub(r"(?i)</(?:p|div|h[1-6]|li|tr)\s*>", "\n\n", text)
    text = re.sub(r"(?i)</(?:td|th)\s*>", "\t", text)
    text = _TAG.sub("", text)
    text = _unescape(text)
    return _SPACE.sub("\n\n", text).strip()


def _unescape(text: str) -> str:
    from html import unescape

    return unescape(text).replace("\u200c", "").replace("\xa0", " ").strip()

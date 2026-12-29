"""Der Schluesselbund eines Kontos: eigene API-Schluessel, nur fuer dieses Konto.

Seit 9.5.14 Seashell kann jedes Konto -- normal oder Pro -- eigene
API-Schluessel hinterlegen. Seit 12.0.0 Luna nur noch zwei, und nur ueber
die Add-ons NVIDIA NIM und Mistral. Was dafuer gilt:

* **Nur dieses Konto.** Ein Schluessel haengt an der Kennung des Kontos. Er
  steht nicht in der ``.env`` des Servers, nicht in der Prozessumgebung
  (``os.environ`` gilt fuer alle Konten zugleich!) und nicht in einem
  anderen Profil. Kein Endpunkt nimmt eine fremde Kontokennung entgegen.
* **Verschluesselt.** Gespeichert wird seit 19.0.0 mit AES-256-GCM (vorher Fernet,
  AES-128 plus HMAC; alte Zeilen werden beim Start umgestellt), mit einem
  Schluessel je Konto, abgeleitet aus einem Geheimnis des Servers
  (``vault.key``) und der Kontokennung. Eine Zeile, die jemand in ein anderes
  Konto umkopiert, laesst sich dort nicht entschluesseln. Wer nur die
  Datenbank hat, hat nichts.
* **Nie zurueck in den Browser.** Die Oberflaeche bekommt den Anbieter, die
  letzten vier Zeichen und das Datum -- nie den Schluessel selbst, auch nicht
  dem Besitzer.
* **Nur an den Anbieter.** Ein eigener Schluessel geht an die Schnittstelle
  des Anbieters -- nie an eine Adresse, die der Betreiber eingetragen hat
  (siehe ``Settings.llm_kwargs_for``).

Was ehrlich dazugehoert: Der Server muss den Schluessel entschluesseln, um in
deinem Namen beim Anbieter anzufragen. Wer den Server betreibt, koennte das
also auch. Gegen andere Konten, Datensicherungen der Datenbank und neugierige
Blicke in den Browser schuetzt der Schluesselbund; gegen den Betreiber selbst
schuetzt nur, dem Betreiber zu trauen -- oder Aquaticy selbst zu betreiben.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Slot:
    """Ein Platz im Schluesselbund: welcher Schluessel, wofuer, wie er aussieht."""

    name: str
    label: str
    art: str
    form: str
    note: str


SLOTS: tuple[Slot, ...] = (
    Slot("NVIDIA_NIM_API_KEY", "NVIDIA NIM", "modell", "nvapi-…",
         "Für die NVIDIA-Modelle (nvidia_nim/…), zum Beispiel Nemotron."),
    Slot("MISTRAL_API_KEY", "Mistral", "modell", "",
         "Für die Mistral-Modelle (mistral/…), zum Beispiel Mistral Large und Codestral."),
)
SLOT_BY_NAME: dict[str, Slot] = {slot.name: slot for slot in SLOTS}


INTERNAL_SECRETS = frozenset({"AQUATICY_GITHUB_TOKEN", "AQUATICY_DRIVE_KEY",
                              "HA_TOKEN", "HA_TOKEN_URL",
                              "GOOGLE_CLIENT_SECRET"})
SEARCH_KEY_NAMES = frozenset(s.name for s in SLOTS if s.art == "suche")


KEY_RE = re.compile(r"[\x21-\x7e]{8,400}")
#: 20.4.0: In einem Schluessel fuer Aquaticy Drive steht auch dessen Adresse.
_DRIVE_KEY_RE = re.compile(r"aqd1\.[\x21-\x7e]{8,2000}")

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_LOCK = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    with _LOCKS_LOCK:
        # 15.7.8: aufgeloest -- relativer und absoluter Pfad sind dieselbe Datei.
        return _LOCKS.setdefault(str(Path(path).resolve()), threading.Lock())


class VaultError(ValueError):
    """Ein Schluessel, der so nicht angenommen wird -- mit einem Satz dazu."""


def check_key(name: str, value: str) -> str:
    """Prueft Name und Form. Returns: der bereinigte Schluessel.

    Raises:
        VaultError: unbekannter Name oder keine Schluesselform.
    """
    if name not in SLOT_BY_NAME:
        raise VaultError("Diesen Schlüssel gibt es hier nicht.")
    wert = str(value or "").strip()
    if not wert:
        raise VaultError("Füg einen Schlüssel ein.")
    if not KEY_RE.fullmatch(wert):
        raise VaultError(
            "Das sieht nicht nach einem API-Schlüssel aus (8 bis 400 Zeichen, ohne Leerzeichen)."
        )
    return wert


def check_secret(name: str, value: str) -> str:
    """Prueft ein internes Geheimnis (:data:`INTERNAL_SECRETS`), ohne es abzulegen (20.2.5).

    Raises:
        VaultError: unbekannter Name oder keine Schluesselform.
    """
    if name not in INTERNAL_SECRETS:
        raise VaultError("Dieses Geheimnis gibt es hier nicht.")
    wert = str(value or "").strip()
    muster = _DRIVE_KEY_RE if name == "AQUATICY_DRIVE_KEY" else KEY_RE
    if wert and not muster.fullmatch(wert):
        raise VaultError("Das sieht nicht nach einem Zugangsschlüssel aus.")
    return wert


#: Das bleibt von einem Schluessel fuer Aquaticy Drive im Chat stehen (20.4.0).
DRIVE_ERSATZ = "(Schlüssel für Aquaticy Drive entfernt)"
_DRIVE_IM_TEXT = re.compile(r"aqd1\.[\w-]{8,}(?:\.[\w-]*)*", re.ASCII)


def ohne_drive_schluessel(text: str) -> str:
    """Wer ihn in den Chat statt in die Einstellungen einfuegt, verschickt ihn sonst ans Modell."""
    return _DRIVE_IM_TEXT.sub(DRIVE_ERSATZ, text) if "aqd1." in text else text


def masked(value: str) -> str:
    """"••••ab12" -- genug, um den eigenen Schluessel wiederzuerkennen."""
    return "••••" + (value[-4:] if len(value) >= 12 else "")


def load_secret(path: Path) -> bytes:
    """Das Geheimnis des Servers fuer den Schluesselbund -- einmal angelegt, geschuetzt."""
    from aquaticy.memory import load_secret_file

    return load_secret_file(path, lambda: secrets.token_bytes(32), 32)


class KeyVault:
    """Die eigenen API-Schluessel eines Kontos."""

    def __init__(self, db_path: Path | str, account_id: str, secret: bytes) -> None:
        if not account_id:
            raise ValueError("Ein Schlüsselbund braucht ein Konto.")
        self.db_path = Path(db_path)
        self.account_id = str(account_id)

        abgeleitet = hmac.new(secret, b"aquaticy-keyvault-v1:" + self.account_id.encode(),
                              hashlib.sha256).digest()
        from aquaticy.aead import Sealer

        self._sealer = Sealer([abgeleitet], "keyvault:" + self.account_id,
                              fernet_keys=[base64.urlsafe_b64encode(abgeleitet)])
        self._lock = _lock_for(self.db_path)
        self._setup()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _setup(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS api_keys (
                    account_id TEXT NOT NULL,
                    name       TEXT NOT NULL,
                    token      TEXT NOT NULL,
                    hint       TEXT NOT NULL DEFAULT '',
                    added_at   REAL NOT NULL,
                    PRIMARY KEY (account_id, name)
                )
                """
            )

            bekannt = set(SLOT_BY_NAME) | INTERNAL_SECRETS
            for zeile in conn.execute("SELECT name, token FROM api_keys WHERE account_id = ?",
                                      (self.account_id,)).fetchall():
                if zeile["name"] not in bekannt:
                    conn.execute("DELETE FROM api_keys WHERE account_id = ? AND name = ?",
                                 (self.account_id, zeile["name"]))
                    continue
                self._umstellen(conn, zeile["name"], str(zeile["token"]))

    def _umstellen(self, conn: sqlite3.Connection, name: str, token: str) -> None:
        """19.0.0: eine alte Fernet-Zeile (AES-128) auf AES-256-GCM umstellen.

        Was sich nicht lesen laesst (umkopiert, beschaedigt), bleibt unangetastet.
        """
        from aquaticy.aead import TokenError

        roh = token.encode("ascii", "replace")
        if not self._sealer.needs_rewrite(roh):
            return
        try:
            neu = self._sealer.seal(self._sealer.unseal(roh)).decode("ascii")
        except TokenError:
            return
        conn.execute("UPDATE api_keys SET token = ? WHERE account_id = ? AND name = ?",
                     (neu, self.account_id, name))

    def set(self, name: str, value: str) -> None:
        """Legt einen Schluessel ab (oder ersetzt ihn)."""
        wert = check_key(name, value)
        token = self._sealer.encrypt(wert)
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO api_keys (account_id, name, token, hint, added_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(account_id, name) DO UPDATE SET "
                "token = excluded.token, hint = excluded.hint, added_at = excluded.added_at",
                (self.account_id, name, token, masked(wert), time.time()),
            )

    def set_secret(self, name: str, value: str) -> None:
        """Legt ein internes Geheimnis ab (:data:`INTERNAL_SECRETS`); leer = entfernen."""
        wert = check_secret(name, value)
        if not wert:
            self.remove(name)
            return
        token = self._sealer.encrypt(wert)
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO api_keys (account_id, name, token, hint, added_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(account_id, name) DO UPDATE SET "
                "token = excluded.token, hint = excluded.hint, added_at = excluded.added_at",
                (self.account_id, name, token, masked(wert), time.time()),
            )

    def secret(self, name: str) -> str:
        """Ein internes Geheimnis im Klartext -- "" wenn keins da ist."""
        from aquaticy.aead import TokenError

        if name not in INTERNAL_SECRETS:
            return ""
        with self._lock, self._connect() as conn:
            zeile = conn.execute(
                "SELECT token FROM api_keys WHERE account_id = ? AND name = ?",
                (self.account_id, name),
            ).fetchone()
        if zeile is None:
            return ""
        try:
            return self._sealer.decrypt(str(zeile["token"]))
        except TokenError:
            return ""

    def remove(self, name: str) -> bool:
        """Entfernt einen Schluessel. Returns: ob einer da war."""
        with self._lock, self._connect() as conn:
            weg = conn.execute(
                "DELETE FROM api_keys WHERE account_id = ? AND name = ?",
                (self.account_id, str(name)),
            ).rowcount
        return bool(weg)

    def _rows(self) -> list[sqlite3.Row]:
        with self._lock, self._connect() as conn:
            return conn.execute(
                "SELECT name, token, hint, added_at FROM api_keys WHERE account_id = ? "
                "ORDER BY name", (self.account_id,)
            ).fetchall()

    def keys(self) -> dict[str, str]:
        """Die Schluessel im Klartext -- nur fuer die Einstellungen des Kontos.

        Was sich nicht entschluesseln laesst (umkopiert, beschaedigt), fehlt
        einfach: lieber kein Schluessel als ein kaputter, der beim Anbieter
        als "falscher Schluessel" ankommt.
        """
        from aquaticy.aead import TokenError

        gefunden: dict[str, str] = {}
        for zeile in self._rows():
            if zeile["name"] not in SLOT_BY_NAME:
                continue
            try:
                gefunden[zeile["name"]] = self._sealer.decrypt(str(zeile["token"]))
            except TokenError:
                continue
        return gefunden

    def names(self) -> list[str]:
        return sorted(self.keys())

    def count(self) -> int:
        """Wie viele Schluessel dieses Konto wirklich benutzen kann.

        Gezaehlt wird, was sich entschluesseln laesst: eine umkopierte oder
        beschaedigte Zeile ist kein Schluessel.
        """
        return len(self.keys())

    def public(self) -> list[dict[str, Any]]:
        """Was der Browser sehen darf: Anbieter, letzte Zeichen, Datum -- nie den Schluessel."""
        lesbar = self.keys()
        return [
            {"name": zeile["name"], "hint": str(zeile["hint"] or "••••"),
             "added_at": float(zeile["added_at"] or 0.0)}
            for zeile in self._rows() if zeile["name"] in lesbar
        ]


def scrub(text: str, secrets_: list[str] | set[str]) -> str:
    """Entfernt Schluessel aus einem Text -- Fehlermeldungen der Anbieter zitieren sie gern."""
    ergebnis = str(text or "")
    for geheim in sorted({s for s in secrets_ if s and len(s) >= 8}, key=len, reverse=True):
        ergebnis = ergebnis.replace(geheim, "••••")
    return ergebnis

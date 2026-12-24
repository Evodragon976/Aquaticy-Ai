"""Konten, Sitzungen und Schutz vor automatisierten Anmeldeversuchen."""

from __future__ import annotations

import hashlib
import hmac
import math
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import unicodedata
from collections import OrderedDict, deque
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aquaticy.memory import secure_file

SESSION_DAYS = 30


EMAIL_RE = re.compile(r"^[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,63}$")
USERNAME_RE = re.compile(r"^[^\x00-\x1f\x7f]{2,40}$")
PRO_CODE_RE = re.compile(r"^[A-Z0-9]{9}$")
PRO_CODE_IN_TEXT_RE = re.compile(r"(?<![A-Z0-9])[A-Z0-9]{9}(?![A-Z0-9])", re.IGNORECASE)


ULTRA_SPECIALS = "!@#$%&*+-=?"
ULTRA_CODE_LEN = 14

#: Einzelkonto (13.0.0 Luna): Das eine Konto braucht keine E-Mail. Es bekommt eine Adresse unter
#: dieser Domain, die nie verschickt wird -- sie haelt nur die Tabelle zusammen.
LOCAL_EMAIL_DOMAIN = "konto.aquaticy.lokal"
#: 17.0.0: Gastzugang ("Ohne Anmeldung fortfahren"). ".invalid" ist nie eine echte Adresse.
GAST_DOMAIN = "gast.invalid"
#: So lange gilt ein Gast hoechstens. Danach loescht Aquaticy ihn, auch ohne neuen Aufruf.
GAST_STUNDEN = 12
#: So lange gilt eine Gastsitzung noch, wenn der Tab zugeht. Laedt die Seite nur neu, holt
#: sie sich die volle Zeit gleich zurueck.
GAST_PAUSE_SEKUNDEN = 120
#: So viele Gaeste gibt es je Adresse gleichzeitig hoechstens.
GAST_JE_ADRESSE = 3
GAST_NAME_RESERVIERT = ("Namen mit „Gast-“ am Anfang sind für Gäste reserviert. "
                        "Wähl einen anderen Nutzernamen.")
SINGLE_TAKEN = ("Auf diesem Rechner gibt es schon ein Konto. Melde dich damit an. "
                "Weitere Konten gibt es nur mit dem Kontensystem (aquaticy setup).")


USERS_COLUMNS = (
    "id", "email", "username", "password_hash", "password_salt", "plan", "created_at",
    "terms_version", "terms_accepted_at", "last_ip", "last_seen", "created_ip",
    "email_enc", "last_ip_enc",
)


#: 20.2.2: Feste Befehle zum Loeschen der Kontodaten je Tabelle. Vorher setzte ein
#: f-String Tabelle und Spalte ein (bandit B608 in der Baseline).
_LOESCHEN: dict[tuple[str, str], str] = {
    ("account_devices", "user_id"): "DELETE FROM account_devices WHERE user_id=?",
    ("account_events", "user_id"): "DELETE FROM account_events WHERE user_id=?",
    ("api_keys", "account_id"): "DELETE FROM api_keys WHERE account_id=?",
    ("token_usage", "account_id"): "DELETE FROM token_usage WHERE account_id=?",
    ("token_sessions", "account_id"): "DELETE FROM token_sessions WHERE account_id=?",
    ("aiguard_flags", "user_id"): "DELETE FROM aiguard_flags WHERE user_id=?",
    ("aiguard_chat_locks", "user_id"): "DELETE FROM aiguard_chat_locks WHERE user_id=?",
}


_EREIGNISSE = ("SELECT at, kind, detail, seen FROM account_events WHERE user_id=? "
               "ORDER BY at DESC LIMIT 50")
_EREIGNISSE_NEU = ("SELECT at, kind, detail, seen FROM account_events WHERE user_id=? "
                   "AND seen=0 ORDER BY at DESC LIMIT 50")


def _users_ddl(name: str) -> str:
    """Die Kontentabelle in ihrer heutigen Form -- mit Vorgaben fuer alte Daten."""
    return (
        f"CREATE TABLE {name} ("
        "id TEXT PRIMARY KEY, "
        "email TEXT NOT NULL UNIQUE, "
        "username TEXT NOT NULL DEFAULT '', "
        "password_hash BLOB NOT NULL, "
        "password_salt BLOB NOT NULL, "
        "plan TEXT NOT NULL CHECK(plan IN ('normal','pro','ultra')), "
        "created_at REAL NOT NULL, "
        "terms_version TEXT NOT NULL DEFAULT '', "
        "terms_accepted_at REAL NOT NULL DEFAULT 0, "
        "last_ip TEXT NOT NULL DEFAULT '', "
        "last_seen REAL NOT NULL DEFAULT 0, "
        "created_ip TEXT NOT NULL DEFAULT '', "
        "email_enc TEXT NOT NULL DEFAULT '', "
        "last_ip_enc TEXT NOT NULL DEFAULT '')"
    )


_SESSIONS_DDL = (
    "CREATE TABLE sessions ("
    "token_hash TEXT PRIMARY KEY, "
    "user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
    "device_hash TEXT NOT NULL, "
    "ip_hash TEXT NOT NULL, "
    "created_at REAL NOT NULL, "
    "expires_at REAL NOT NULL)"
)


# 16.0.2 (Aquaticy-Test): Gemeinsames Lernen und der 48-Stunden-Recherchecache sind entfallen.
# Was frueher dort gespeichert wurde, wird beim Start sicher geloescht.
OLD_LEARNING_TABLES = ("learning_consent", "learning_facts", "learning_contributions",
                       "learning_terms", "research_facts", "research_terms")


def forget_shared_learning(db_path: Path | str) -> None:
    """Loescht die Tabellen des frueheren gemeinsamen Lernens, falls es sie noch gibt."""
    pfad = Path(db_path)
    if not pfad.exists():
        return
    conn = sqlite3.connect(pfad, timeout=10)
    try:
        conn.execute("PRAGMA secure_delete=ON")
        with conn:
            for tabelle in OLD_LEARNING_TABLES:
                conn.execute(f"DROP TABLE IF EXISTS {tabelle}")  # nosec B608 -- feste Namen
    finally:
        conn.close()


@dataclass(frozen=True, slots=True)
class Account:
    id: str
    email: str
    plan: str
    created_at: float
    username: str = ""

    last_ip: str = ""
    last_seen: float = 0.0

    _credential: bytes = field(default=b"", repr=False, compare=False)
    #: 17.0.0: Bei Gaesten der Schluessel ihres Zaehlers (haengt an der Adresse), sonst leer.
    guest_key: str = field(default="", repr=False, compare=False)

    @property
    def pro(self) -> bool:
        return self.plan == "pro"

    @property
    def ultra(self) -> bool:
        return self.plan == "ultra"

    @property
    def elevated(self) -> bool:
        """Pro oder Ultra -- alles, was über ein normales Konto hinausgeht."""
        return self.plan in ("pro", "ultra")

    @property
    def guest(self) -> bool:
        """17.0.0: ein Gast -- ohne E-Mail und Passwort, nur fuer eine Sitzung."""
        return bool(self.guest_key)

    @property
    def plan_label(self) -> str:
        if self.guest:
            return "Gast"
        return {"ultra": "Ultra", "pro": "Pro"}.get(self.plan, "Normal")


ARGON_PREFIX = b"argon2id$"


class KdfBusy(RuntimeError):
    """18.2.2: Gerade rechnen schon zu viele Anmeldungen ihr Passwort -- gleich noch einmal."""


def _kdf_parallel() -> int:
    try:
        wert = int(os.environ.get("AQUATICY_KDF_PARALLEL", "") or 0)
    except ValueError:
        wert = 0
    return wert if 0 < wert <= 64 else max(2, min(8, os.cpu_count() or 2))


#: 18.2.2: Jede Anmeldung braucht 64 MiB (Argon2id) und lief ohne Obergrenze gleichzeitig.
#: Viele parallele Anmeldungen haetten den Speicher des Servers aufgebraucht.
_KDF_SLOTS = threading.BoundedSemaphore(_kdf_parallel())
KDF_WAIT_SECONDS = 15.0


@contextmanager
def _kdf_slot() -> Iterator[None]:
    if not _KDF_SLOTS.acquire(timeout=KDF_WAIT_SECONDS):
        raise KdfBusy("Gerade melden sich sehr viele an. Versuch es gleich noch einmal.")
    try:
        yield
    finally:
        _KDF_SLOTS.release()


def _argon_params() -> tuple[int, int, int]:
    """(Speicher in KiB, Durchlaeufe, Spuren) -- RFC 9106, zweite Empfehlung.

    64 MiB, 3 Durchlaeufe, 4 Spuren: rund 0,3 Sekunden je Anmeldung auf einem
    ueblichen Server, aber sehr teuer fuer jemanden, der gestohlene Hashes auf
    Grafikkarten durchprobiert. ``AQUATICY_KDF=schnell`` nur fuer Tests.
    """
    if os.environ.get("AQUATICY_KDF", "").strip().lower() == "schnell":
        return 8 * 1024, 1, 1
    return 64 * 1024, 3, 4


def _argon_hash(password: str, salt: bytes, pepper: bytes,
                params: tuple[int, int, int] | None = None) -> bytes:
    """Argon2id mit Salz je Konto und dem geheimen Serverwert ("Pfeffer").

    Der Pfeffer liegt nicht in der Datenbank (auth.key): wer nur die Datenbank
    hat, kann kein einziges Passwort durchprobieren.
    """
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

    speicher, durchlaeufe, spuren = params or _argon_params()
    with _kdf_slot():
        roh = Argon2id(salt=salt, length=32, iterations=durchlaeufe, lanes=spuren,
                       memory_cost=speicher, secret=pepper or None).derive(
                           password.encode("utf-8"))
    return (ARGON_PREFIX + f"m={speicher},t={durchlaeufe},p={spuren}$".encode()
            + roh.hex().encode("ascii"))


def _argon_verify(password: str, salt: bytes, pepper: bytes, stored: bytes) -> bool:
    try:
        kopf = stored[len(ARGON_PREFIX):].split(b"$", 1)[0].decode("ascii")
        werte = dict(teil.split("=", 1) for teil in kopf.split(","))
        params = (int(werte["m"]), int(werte["t"]), int(werte["p"]))
    except (ValueError, KeyError, UnicodeDecodeError):
        return False

    if not (8 <= params[0] <= 1024 * 1024 and 1 <= params[1] <= 10 and 1 <= params[2] <= 16):
        return False
    return hmac.compare_digest(_argon_hash(password, salt, pepper, params), stored)


def _password_hash(password: str, salt: bytes) -> bytes:
    """Leitet einen langsamen, speicherharten Schluessel aus dem Passwort ab.

    Das alte Verfahren (scrypt, bis 9.5.31). Neue Passwoerter nutzen
    :func:`_argon_hash`; alte werden bei der Anmeldung umgeschrieben.
    """
    with _kdf_slot():
        return hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=2**15,
            r=8,
            p=1,
            dklen=32,
            maxmem=64 * 1024 * 1024,
        )


def _secret_hash(value: str, pepper: bytes) -> str:
    return hmac.new(pepper, value.encode("utf-8"), hashlib.sha256).hexdigest()


SESSION_IP_MODE = (os.environ.get("AQUATICY_SESSION_IP", "netz").strip().lower() or "netz")


def ip_scope(ip: str) -> str:
    """Das, woran eine Sitzung haengt: das Netz der Adresse (oder die Adresse)."""
    import ipaddress

    try:
        adresse = ipaddress.ip_address(str(ip or "").split("%", 1)[0])
    except ValueError:
        return str(ip or "")
    if isinstance(adresse, ipaddress.IPv6Address) and adresse.ipv4_mapped is not None:
        adresse = adresse.ipv4_mapped
    if SESSION_IP_MODE == "genau":
        return str(adresse)
    praefix = 16 if adresse.version == 4 else 48
    return str(ipaddress.ip_network(f"{adresse}/{praefix}", strict=False))


def normalize_email(email: str) -> str:
    value = (email or "").strip().lower()
    if (len(value) > 254 or not EMAIL_RE.fullmatch(value)
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError("Gib eine gültige E-Mail-Adresse ein.")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("Gib eine gültige E-Mail-Adresse ein.") from exc
    return value


MIN_PASSWORD = 12
#: 17.1.1: So oft haelt note_seen() dieselbe Adresse hoechstens fest (Sekunden).
SEEN_INTERVAL = 600


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Das Passwort braucht mindestens {MIN_PASSWORD} Zeichen.")
    if len(password) > 128:
        raise ValueError("Das Passwort darf höchstens 128 Zeichen lang sein.")
    try:
        password.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("Das Passwort enthält ungültige Zeichen.") from exc


def gast_bereich(ip: str) -> str:
    """17.0.0: Woran der Zaehler eines Gastes haengt: IPv4 genau, bei IPv6 das /64-Netz.

    Ein IPv6-Anschluss bekommt meist ein ganzes /64-Netz. Mit der genauen Adresse bekaeme jeder
    neue Gast dort wieder ein frisches Kontingent.
    """
    import ipaddress

    try:
        adresse = ipaddress.ip_address(str(ip or "").split("%", 1)[0])
    except ValueError:
        return str(ip or "")
    if isinstance(adresse, ipaddress.IPv6Address) and adresse.ipv4_mapped is not None:
        adresse = adresse.ipv4_mapped
    if adresse.version == 6:
        return str(ipaddress.ip_network(f"{adresse}/64", strict=False))
    return str(adresse)


def name_key(username: str) -> str:
    """Vergleichsform eines Nutzernamens: "ＡＤＭＩＮ", "Admin" und "admin" sind dasselbe.

    NFKC faltet Vollbreite und zusammengesetzte Zeichen ("Ju" + Trema = "Jü"), casefold die
    Grossschreibung. So kann niemand ein Konto anlegen, das wie ein vorhandenes aussieht (16.4.5).
    """
    return unicodedata.normalize("NFKC", str(username or "")).casefold()


def normalize_username(username: str) -> str:
    value = " ".join(unicodedata.normalize("NFC", username or "").strip().split())
    # Unsichtbare Zeichen (U+200B, U+2060, weiches Trennzeichen, BOM) liessen "admin" und
    # "admin" + U+200B als zwei Konten zu, die gleich aussehen (16.4.5).
    if (not USERNAME_RE.fullmatch(value)
            or any(unicodedata.category(char) in ("Cf", "Cc", "Co", "Cs", "Zl", "Zp")
                   for char in value)):
        raise ValueError("Der Nutzername braucht 2 bis 40 sichtbare Zeichen.")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("Der Nutzername enthält ungültige Zeichen.") from exc
    return value


def new_pro_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(9))


def code_from_input(value: str) -> str:
    """Holt einen neunstelligen Code aus einer kopierten Terminalzeile.

    Menschen kopieren gelegentlich ``Pro-Code: ABC123XYZ (9 Zeichen)`` statt
    nur des Codes. Die Prüfung bleibt streng: Es muss genau ein eigenständiger
    neunstelliger alphanumerischer Block vorhanden sein.
    """
    matches = PRO_CODE_IN_TEXT_RE.findall(value or "")
    return matches[0].upper() if len(matches) == 1 else ""


def pro_code_for(data_dir: Path) -> str:
    """Liest den lokalen Pro-Code oder erzeugt ihn einmalig und geschützt."""
    configured = os.environ.get("AQUATICY_PRO_CODE", "").strip().upper()
    if configured:
        if not PRO_CODE_RE.fullmatch(configured):
            raise ValueError("AQUATICY_PRO_CODE muss genau 9 Buchstaben oder Ziffern enthalten.")
        return configured
    path = data_dir / "pro-code.txt"
    if path.is_file():
        code = path.read_text(encoding="utf-8").strip().upper()
        if PRO_CODE_RE.fullmatch(code):
            return code
    code = new_pro_code()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code + "\n", encoding="utf-8")
    secure_file(path)
    return code


def valid_ultra_code(code: str) -> bool:
    """14 Zeichen, dabei mindestens ein Buchstabe, eine Ziffer und ein Sonderzeichen."""
    code = str(code or "")
    if len(code) != ULTRA_CODE_LEN or any(c.isspace() for c in code):
        return False
    hat_buchstabe = any(c.isalpha() for c in code)
    hat_ziffer = any(c.isdigit() for c in code)
    hat_zeichen = any(c in ULTRA_SPECIALS for c in code)
    erlaubt = all(c.isalnum() or c in ULTRA_SPECIALS for c in code)
    return hat_buchstabe and hat_ziffer and hat_zeichen and erlaubt


def new_ultra_code() -> str:
    """Ein neuer Ultra-Code -- 14 Zeichen mit garantierter Vielfalt."""
    buchstaben = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz"
    ziffern = "23456789"
    pool = buchstaben + ziffern + ULTRA_SPECIALS
    while True:
        rest = [secrets.choice(pool) for _ in range(ULTRA_CODE_LEN - 3)]
        code = [secrets.choice(buchstaben), secrets.choice(ziffern),
                secrets.choice(ULTRA_SPECIALS), *rest]
        secrets.SystemRandom().shuffle(code)
        gebaut = "".join(code)
        if valid_ultra_code(gebaut):
            return gebaut


def ultra_code_for(data_dir: Path) -> str:
    """Liest den lokalen Ultra-Code oder erzeugt ihn einmalig und geschützt."""
    configured = os.environ.get("AQUATICY_ULTRA_CODE", "").strip()
    if configured:
        if not valid_ultra_code(configured):
            raise ValueError(
                "AQUATICY_ULTRA_CODE muss 14 Zeichen lang sein und mindestens einen "
                "Buchstaben, eine Ziffer und ein Sonderzeichen enthalten.")
        return configured
    path = Path(data_dir) / "ultra-code.txt"
    if path.is_file():
        code = path.read_text(encoding="utf-8").strip()
        if valid_ultra_code(code):
            return code
    code = new_ultra_code()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code + "\n", encoding="utf-8")
    secure_file(path)
    return code


def secure_directory(path: Path) -> None:
    """Beschraenkt ein Datenverzeichnis samt neu angelegter Dateien.

    Unter Windows reicht ``chmod`` nicht: dort entfernen wir die geerbten
    Rechte und geben nur dem Konto des Serverprozesses Vollzugriff. Damit
    erben auch SQLite-WAL-Dateien und neue Uploads dieselbe Grenze.
    """
    path.mkdir(parents=True, exist_ok=True)
    with suppress(OSError):
        path.chmod(0o700)
    if os.name != "nt":
        return
    user = ""
    with suppress(OSError, subprocess.TimeoutExpired):
        identity = subprocess.run(
            ["whoami"], check=False, capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        user = (identity.stdout or "").strip()
    user = user or os.environ.get("USERNAME", "").strip()
    if not user:
        return
    with suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run(
            [
                "icacls", str(path), "/inheritance:r", "/grant:r",
                f"{user}:(OI)(CI)F",
            ],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


def limit_key(key: str) -> str:
    """18.2.2: Adressen fuer Grenzen zusammenfassen -- IPv6 je /64-Netz, ``::ffff:a.b.c.d`` als
    IPv4. Vorher zaehlte jede IPv6-Adresse fuer sich: Aus einem /64-Netz (2^64 Adressen, die
    ein Anschluss meist ganz bekommt) gingen 100 statt 8 Anmeldeversuche pro Minute durch.
    Alles andere (``konto:...``, ``login:...``) bleibt, wie es ist."""
    import ipaddress

    praefix = "ip:" if key.startswith("ip:") else ""
    roh = key[len(praefix):]
    try:
        adresse = ipaddress.ip_address(roh.split("%", 1)[0])
    except ValueError:
        return key
    if isinstance(adresse, ipaddress.IPv6Address) and adresse.ipv4_mapped is not None:
        adresse = adresse.ipv4_mapped
    if isinstance(adresse, ipaddress.IPv6Address):
        text = str(ipaddress.ip_network(f"{adresse}/64", strict=False))
    else:
        text = str(adresse)
    return praefix + text


class RateLimiter:
    """Kleine gleitende Grenze je Client, ohne externe Infrastruktur.

    18.2.2: Ist die Liste voll, wird der am laengsten ruhige Eintrag verdraengt. Vorher wurde
    jeder *neue* Client abgewiesen: Wer 10.000 Adressen fuellte, sperrte alle anderen aus --
    auch den Besitzer. Mit ``keep_full=True`` (falsche Passwoerter) bleiben volle Eintraege
    moeglichst stehen, damit eine Sperre nicht durch Fluten verdraengt wird.
    """

    def __init__(self, attempts: int = 12, window_seconds: int = 60, *,
                 keep_full: bool = False) -> None:
        self.attempts = attempts
        self.window = window_seconds
        self.keep_full = keep_full
        self._events: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    SWEEP_AT = 10_000

    def _make_room(self) -> None:
        """Verdraengt einen Eintrag (Lock gehalten)."""
        if self.keep_full:
            for alt, ev in self._events.items():
                if len(ev) < self.attempts:
                    del self._events[alt]
                    return
        self._events.popitem(last=False)

    def allow(self, key: str) -> bool:
        key = limit_key(key)
        now = time.monotonic()
        with self._lock:
            if len(self._events) >= self.SWEEP_AT:
                self._sweep(now)
            events = self._events.get(key)
            if events is None:
                if len(self._events) >= self.SWEEP_AT:
                    self._make_room()
                events = self._events[key] = deque()
            self._events.move_to_end(key)
            while events and now - events[0] >= self.window:
                events.popleft()
            if len(events) >= self.attempts:
                return False
            events.append(now)
            return True

    def full(self, key: str) -> bool:
        """Ist die Grenze fuer *key* gerade erreicht? Zaehlt selbst nichts mit."""
        key = limit_key(key)
        now = time.monotonic()
        with self._lock:
            events = self._events.get(key)
            if not events:
                return False
            while events and now - events[0] >= self.window:
                events.popleft()
            return len(events) >= self.attempts

    def retry_after(self, key: str) -> int:
        """Nach wie vielen Sekunden *key* wieder darf (fuer ``Retry-After``, 11.4.0 Luna)."""
        key = limit_key(key)
        now = time.monotonic()
        with self._lock:
            events = self._events.get(key)
            if not events or len(events) < self.attempts:
                return 0
            return max(1, math.ceil(events[0] + self.window - now))

    def _sweep(self, now: float) -> None:
        """Wirft alle Eintraege weg, deren letzte Anfrage aus dem Fenster ist."""
        for key in [k for k, ev in self._events.items() if not ev or now - ev[-1] >= self.window]:
            self._events.pop(key, None)

    def __len__(self) -> int:
        return len(self._events)


class AuthStore:
    """SQLite-Ablage für Konten und undurchsichtige Browser-Sitzungen."""

    def __init__(self, data_dir: Path, pro_code: str, ultra_code: str = "", *,
                 single: bool = False) -> None:
        self.data_dir = Path(data_dir)
        #: Einzelkonto (Standard seit 13.0.0 Luna): genau ein Konto, Ultra, Anmeldung mit
        #: Nutzername und Passwort. Mit dem Kontensystem (single=False) wie bisher.
        self.single = bool(single)
        self.db_path = self.data_dir / "accounts.sqlite3"
        self.users_dir = self.data_dir / "users"
        self.pro_code = pro_code

        self.ultra_code = ultra_code or ultra_code_for(Path(data_dir))
        self._lock = threading.RLock()
        secure_directory(self.data_dir)
        secure_directory(self.users_dir)
        self._pepper = self._load_pepper()
        from aquaticy.privacy import ServerSecrets

        self._secrets = ServerSecrets(self.data_dir)

        self._vault_secret: bytes | None = None
        self._setup()
        forget_shared_learning(self.db_path)

    def _load_pepper(self) -> bytes:
        path = self.data_dir / "auth.key"
        from aquaticy.memory import load_secret_file

        return load_secret_file(path, lambda: secrets.token_bytes(32), 32)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _setup(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                -- Einzelkonto (13.0.0 Luna): welches Konto das eine ist. Fest gemerkt, damit
                -- nach dem Loeschen kein altes Konto (aus der Zeit mit Kontensystem) nachrueckt.
                CREATE TABLE IF NOT EXISTS single_owner (
                    slot INTEGER PRIMARY KEY CHECK(slot = 1),
                    user_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    username TEXT NOT NULL,
                    password_hash BLOB NOT NULL,
                    password_salt BLOB NOT NULL,
                    plan TEXT NOT NULL CHECK(plan IN ('normal','pro','ultra')),
                    created_at REAL NOT NULL,
                    terms_version TEXT NOT NULL,
                    terms_accepted_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    device_hash TEXT NOT NULL,
                    ip_hash TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions(user_id);
                CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON sessions(expires_at);
                """
            )

            self._migrate_tables(conn)
            columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(users)")}
            if "terms_version" not in columns:
                conn.execute(
                    "ALTER TABLE users ADD COLUMN terms_version TEXT NOT NULL DEFAULT ''"
                )
            if "terms_accepted_at" not in columns:
                conn.execute(
                    "ALTER TABLE users ADD COLUMN terms_accepted_at REAL NOT NULL DEFAULT 0"
                )
            if "username" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN username TEXT NOT NULL DEFAULT ''")

            conn.execute(
                "UPDATE users SET username=CASE "
                "WHEN instr(email, '@') > 1 THEN substr(email, 1, instr(email, '@') - 1) "
                "ELSE 'Nutzer' END WHERE username=''"
            )

            if "last_ip" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN last_ip TEXT NOT NULL DEFAULT ''")
            if "last_seen" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN last_seen REAL NOT NULL DEFAULT 0")

            if "created_ip" not in columns:
                conn.execute("ALTER TABLE users ADD COLUMN created_ip TEXT NOT NULL DEFAULT ''")

            conn.execute(
                "CREATE TABLE IF NOT EXISTS account_devices ("
                "user_id TEXT NOT NULL, "
                "cookie_hash TEXT NOT NULL DEFAULT '', "
                "hardware_hash TEXT NOT NULL DEFAULT '', "
                "browser_hash TEXT NOT NULL DEFAULT '', "
                "hardware TEXT NOT NULL DEFAULT '', "
                "browser TEXT NOT NULL DEFAULT '', "
                "first_seen REAL NOT NULL, "
                "last_seen REAL NOT NULL, "
                "PRIMARY KEY (user_id, cookie_hash, hardware_hash, browser_hash))"
            )

            columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(users)")}
            for spalte in ("email_enc", "last_ip_enc"):
                if spalte not in columns:
                    conn.execute(
                        f"ALTER TABLE users ADD COLUMN {spalte} TEXT NOT NULL DEFAULT ''")
            if "guest" not in columns:
                # 17.0.0: Gaeste -- leer bei echten Konten, sonst der Schluessel ihres Zaehlers.
                conn.execute("ALTER TABLE users ADD COLUMN guest TEXT NOT NULL DEFAULT ''")
            conn.execute("CREATE TABLE IF NOT EXISTS privacy_state ("
                         "name TEXT PRIMARY KEY, value TEXT NOT NULL)")

            conn.execute("CREATE TABLE IF NOT EXISTS account_events ("
                         "user_id TEXT NOT NULL, at REAL NOT NULL, kind TEXT NOT NULL, "
                         "detail TEXT NOT NULL DEFAULT '', seen INTEGER NOT NULL DEFAULT 0)")
            self._seal_plain_rows(conn)
        secure_file(self.db_path)

    def _email_key(self, email: str) -> str:
        """Wonach eine E-Mail-Adresse gesucht wird: ihr Schluessel-Hash."""
        return "h:" + self._secrets.blind("email", email)

    def ip_key(self, ip: str) -> str:
        """Schluessel-Hash einer Adresse -- "" fuer keine/ungueltige."""
        from aquaticy.aiguard import _norm_ip

        adresse = _norm_ip(ip)
        return self._secrets.blind("ip", adresse) if adresse else ""

    def _device_key(self, art: str, wert: str) -> str:
        """Hardware- und Browser-Hashes mit Schluessel: ohne ihn nicht zu erraten."""
        return self._secrets.blind("geraet-" + art, wert) if wert else ""

    def _seal_plain_rows(self, conn: sqlite3.Connection) -> None:
        """Schreibt Klartext aus der Zeit vor 9.5.32 einmalig um."""
        fertig = conn.execute(
            "SELECT value FROM privacy_state WHERE name='konten'").fetchone()
        if fertig is not None and str(fertig[0]) == "1":
            return
        for row in conn.execute(
                "SELECT id, email, last_ip, created_ip FROM users").fetchall():
            email = str(row["email"] or "")
            neu_email, verschluesselt = email, ""
            if email and not email.startswith("h:"):
                neu_email = self._email_key(email)
                verschluesselt = self._secrets.seal(email, "users.email")
            letzte = str(row["last_ip"] or "")
            erste = str(row["created_ip"] or "")
            conn.execute(
                "UPDATE users SET email=?, email_enc=CASE WHEN ?!='' THEN ? ELSE email_enc END, "
                "last_ip=?, last_ip_enc=CASE WHEN ?!='' THEN ? ELSE last_ip_enc END, "
                "created_ip=? WHERE id=?",
                (neu_email, verschluesselt, verschluesselt,
                 self._ip_or_hash(letzte), self._plain_ip(letzte),
                 self._secrets.seal(self._plain_ip(letzte), "users.last_ip"),
                 self._ip_or_hash(erste), row["id"]),
            )
        for row in conn.execute(
                "SELECT rowid, hardware_hash, browser_hash, hardware, browser "
                "FROM account_devices").fetchall():
            conn.execute(
                "UPDATE OR IGNORE account_devices SET hardware_hash=?, browser_hash=?, "
                "hardware=?, browser=? WHERE rowid=?",
                (self._device_key("hardware", str(row["hardware_hash"] or "")),
                 self._device_key("browser", str(row["browser_hash"] or "")),
                 self._secrets.seal(str(row["hardware"] or ""), "geraet.hardware"),
                 self._secrets.seal(str(row["browser"] or ""), "geraet.browser"),
                 row["rowid"]),
            )

        conn.execute(
            "DELETE FROM account_devices WHERE (hardware != '' AND substr(hardware, 1, 5) "
            "!= 'enc2:') OR (browser != '' AND substr(browser, 1, 5) != 'enc2:')")
        conn.execute("INSERT OR REPLACE INTO privacy_state (name, value) VALUES ('konten', '1')")

    @staticmethod
    def _plain_ip(wert: str) -> str:
        """Eine lesbare Adresse -- oder "" (schon ein Hash, leer, ungueltig)."""
        from aquaticy.aiguard import _norm_ip

        return _norm_ip(wert)

    def _ip_or_hash(self, wert: str) -> str:
        """Macht aus einer lesbaren Adresse ihren Hash; ein Hash bleibt, wie er ist."""
        if re.fullmatch(r"[0-9a-f]{64}", wert or ""):
            return wert
        return self.ip_key(wert)

    def _migrate_tables(self, conn: sqlite3.Connection) -> None:
        """Baut ``users`` und ``sessions`` um, wo es noetig ist -- ohne Datenverlust.

        Drei Faelle (Fund 9.5.18):

        * **Alte Tabelle** (vor 9.5.17): ihr CHECK erlaubt kein "ultra". Sie wird
          nach dem Verfahren aus der SQLite-Dokumentation neu gebaut: Fremd-
          schluessel aus, neue Tabelle anlegen, ALLE vorhandenen Spalten
          kopieren, alte loeschen, neue umbenennen -- in einer Transaktion.
          9.5.17 benannte stattdessen die alte Tabelle um; SQLite zog dabei den
          Fremdschluessel von ``sessions`` auf "users_alt" mit, das DROP danach
          loeschte per CASCADE alle Sitzungen, und neue Anmeldungen scheiterten
          an "no such table: main.users_alt". Ausserdem gingen ``last_ip`` und
          ``last_seen`` verloren.
        * **Verwaiste ``users_alt``** aus einem abgebrochenen Umbau: deren Konten
          kommen zurueck.
        * **``sessions`` zeigt auf "users_alt"**: die Tabelle wird neu verknuepft.
        """
        def zustand() -> tuple[bool, bool, bool]:
            tabellen = {
                str(row[0]): str(row[1] or "")
                for row in conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table'")
            }
            return ("ultra" not in tabellen.get("users", "ultra"), "users_alt" in tabellen,
                    "users_alt" in tabellen.get("sessions", ""))

        if not any(zustand()):
            return

        def spalten(tabelle: str) -> list[str]:
            return [str(row[1]) for row in conn.execute(f"PRAGMA table_info({tabelle})")]

        conn.commit()
        vorher = conn.isolation_level
        conn.isolation_level = None

        conn.execute("PRAGMA foreign_keys=OFF")
        try:
            conn.execute("BEGIN IMMEDIATE")

            neubau, verwaist, _ = zustand()
            if neubau:
                gemeinsam = [s for s in USERS_COLUMNS if s in spalten("users")]
                conn.execute(_users_ddl("users_neu"))
                liste = ", ".join(gemeinsam)
                conn.execute(f"INSERT INTO users_neu ({liste}) SELECT {liste} FROM users")
                conn.execute("DROP TABLE users")
                conn.execute("ALTER TABLE users_neu RENAME TO users")
            if verwaist:
                gemeinsam = [s for s in USERS_COLUMNS
                             if s in spalten("users_alt") and s in spalten("users")]
                liste = ", ".join(gemeinsam)
                conn.execute(
                    f"INSERT OR IGNORE INTO users ({liste}) SELECT {liste} FROM users_alt")
                conn.execute("DROP TABLE users_alt")
            sitzungs_sql = str((conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='sessions'"
            ).fetchone() or [""])[0] or "")
            if "users_alt" in sitzungs_sql:
                conn.execute(_SESSIONS_DDL.replace("CREATE TABLE sessions",
                                                   "CREATE TABLE sessions_neu"))
                conn.execute(
                    "INSERT OR IGNORE INTO sessions_neu SELECT s.token_hash, s.user_id, "
                    "s.device_hash, s.ip_hash, s.created_at, s.expires_at FROM sessions s "
                    "WHERE s.user_id IN (SELECT id FROM users)")
                conn.execute("DROP TABLE sessions")
                conn.execute("ALTER TABLE sessions_neu RENAME TO sessions")
            conn.execute("CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions(user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON sessions(expires_at)")
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.isolation_level = vorher

    def profile_dir(self, user_id: str) -> Path:
        return self.users_dir / user_id

    def _account(self, row: sqlite3.Row | None) -> Account | None:
        if row is None:
            return None
        schluessel = row.keys()
        email = str(row["email"])
        if email.startswith("h:"):
            email = self._secrets.open(
                str(row["email_enc"]) if "email_enc" in schluessel else "", "users.email")
        return Account(
            str(row["id"]), email, str(row["plan"]), row["created_at"],
            str(row["username"]),
            str(row["last_ip"]) if "last_ip" in schluessel and row["last_ip"] else "",
            float(row["last_seen"]) if "last_seen" in schluessel and row["last_seen"] else 0.0,
            self._credential_for(row),
            str(row["guest"] or "") if "guest" in schluessel else "",
        )

    def _credential_for(self, row: sqlite3.Row | dict) -> bytes:
        message = (b"aquaticy/credential\0" + str(row["id"]).encode("utf-8") + b"\0"
                   + bytes(row["password_salt"]) + bytes(row["password_hash"]))
        return hmac.new(self._pepper, message, hashlib.sha256).digest()

    def _require_current_credential(self, conn: sqlite3.Connection, account: Account) -> None:
        """Vor destruktiven Aktionen innerhalb derselben Schreibtransaktion pruefen."""
        current = conn.execute("SELECT id,password_hash,password_salt FROM users WHERE id=?",
                               (account.id,)).fetchone()
        if current is None or not hmac.compare_digest(
                account._credential, self._credential_for(current)):
            raise ValueError("Das Passwort wurde inzwischen geändert. Melde dich neu an.")

    def register(
        self,
        email: str,
        password: str,
        plan: str,
        pro_code: str = "",
        *,
        username: str = "",
        terms_accepted: bool = False,
        terms_version: str = "",
        ip: str = "",
        device: Any = None,
        trusted: bool = False,
    ) -> Account:
        """Legt ein Konto an.

        Im Einzelkonto-Modus nur, solange es noch keins gibt: immer Ultra und nur mit dem
        Einrichtungscode (dem Ultra-Code aus dem Terminal) -- ausser *trusted* (die
        Kommandozeile am Rechner selbst). Eine E-Mail-Adresse braucht es dann nicht.
        """
        if self.single:
            plan = "ultra"
            if trusted:
                pro_code = self.ultra_code
            if not str(email or "").strip():
                email = f"{secrets.token_hex(8)}@{LOCAL_EMAIL_DOMAIN}"
            terms_accepted, terms_version = True, terms_version or "einzelkonto"
        email = normalize_email(email)
        fallback_username = email.split("@", 1)[0]
        if len(fallback_username) < 2:
            fallback_username += "1"
        username = normalize_username(username or fallback_username)
        if name_key(username).startswith("gast-"):
            raise ValueError(GAST_NAME_RESERVIERT)
        validate_password(password)
        if not terms_accepted or not terms_version.strip():
            raise ValueError(
                "Stimme den Datenschutz- und Nutzungsbedingungen ausdrücklich zu."
            )
        plan = (plan or "normal").strip().lower()
        if plan not in ("normal", "pro", "ultra"):
            raise ValueError("Wähle ein normales, ein Pro- oder ein Ultra-Konto.")
        if plan == "pro" and not hmac.compare_digest(
                code_from_input(pro_code).encode("utf-8"), self.pro_code.encode("utf-8")):
            raise ValueError("Der Pro-Code stimmt nicht.")

        if plan == "ultra" and not hmac.compare_digest(
                (pro_code or "").strip().encode("utf-8", "surrogatepass"),
                self.ultra_code.encode("utf-8")):
            raise ValueError("Der Einrichtungscode stimmt nicht. Er steht im Terminal, in dem "
                             "Aquaticy läuft." if self.single else "Der Ultra-Code stimmt nicht.")
        salt = secrets.token_bytes(16)
        password_hash = _argon_hash(password, salt, self._pepper)
        user_id = secrets.token_hex(16)
        now = time.time()
        vergeben = ValueError(
            "Mit diesen Angaben lässt sich kein neues Konto anlegen. Hast du schon eins? "
            "Dann melde dich an — sonst wähle einen anderen Nutzernamen."
        )
        from aquaticy.aiguard import _norm_ip

        adresse = _norm_ip(ip)

        pruefe_adresse = adresse
        try:
            import ipaddress as _ip

            if adresse and _ip.ip_address(adresse).is_loopback:
                pruefe_adresse = ""
        except ValueError:
            pruefe_adresse = ""
        try:
            with self._lock, self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if self.single and self._owner_row(conn) is not None:
                    raise ValueError(SINGLE_TAKEN)

                if any(name_key(str(row[0])) == name_key(username) for row in
                       conn.execute("SELECT username FROM users")):
                    raise vergeben

                pruefung = self._assess(conn, email, self.ip_key(pruefe_adresse), device)
                if pruefung.suspicious:
                    print(f"[Konten] Registrierung {username}: "
                          f"{pruefung.points:g} Punkte – {', '.join(pruefung.reasons)}"
                          f" (ähnelt {pruefung.closest})"
                          + (" – abgelehnt" if pruefung.blocked else ""), flush=True)
                if pruefung.blocked:
                    raise ValueError(
                        "Mit diesem Gerät bzw. diesen Angaben gibt es hier schon ein Konto — "
                        "melde dich mit dem vorhandenen an. Hältst du das für einen Irrtum "
                        "(zum Beispiel zwei Personen im selben Haushalt), wende dich an den "
                        "Betreiber dieser Installation."
                    )
                conn.execute(
                    "INSERT INTO users "
                    "(id, email, username, password_hash, password_salt, plan, created_at, "
                    "terms_version, terms_accepted_at, created_ip, last_ip, last_seen, "
                    "email_enc, last_ip_enc) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        user_id,
                        self._email_key(email),
                        username,
                        password_hash,
                        salt,
                        plan,
                        now,
                        terms_version.strip(),
                        now,
                        self.ip_key(adresse),
                        self.ip_key(adresse),
                        now if adresse else 0.0,
                        self._secrets.seal(email, "users.email"),
                        self._secrets.seal(adresse, "users.last_ip"),
                    ),
                )
                self._store_device(conn, user_id, device, now)
                if self.single:
                    conn.execute("INSERT OR REPLACE INTO single_owner (slot, user_id) "
                                 "VALUES (1, ?)", (user_id,))
        except sqlite3.IntegrityError as exc:
            raise vergeben from exc
        folder = self.profile_dir(user_id)
        secure_directory(folder)
        return Account(user_id, email, plan, now, username, self.ip_key(adresse),
                       now if adresse else 0.0, self._credential_for({
                           "id": user_id, "password_hash": password_hash, "password_salt": salt}))

    def ensure_schema(self) -> None:
        """17.1.0: Tabellen und Spalten nachziehen -- nach dem Laden einer fremden Fassung."""
        self._setup()

    def create_guest(self, *, ip: str = "", device: Any = None,
                     terms_version: str = "") -> Account:
        """17.0.0: Ein Gast -- "Ohne Anmeldung fortfahren".

        Ohne E-Mail und mit einem zufaelligen Passwort, das niemand kennt: Anmelden kann sich so
        niemand. Die Sitzung gilt hoechstens GAST_STUNDEN. Der Zaehler haengt an der Adresse
        (Spalte ``guest``). Geraete werden wie bei jedem Konto gemerkt, damit eine Sperre beim
        Loeschen auf sie uebergeht. Nie im Einzelkonto: Dort gehoeren alle Schluessel dem einen.

        Raises:
            ValueError: Einzelkonto, ohne Zustimmung oder zu viele Gaeste von dieser Adresse.
        """
        if self.single:
            raise ValueError("Im Einzelkonto gibt es keinen Gastzugang.")
        if not str(terms_version or "").strip():
            raise ValueError(
                "Stimm zuerst der Datenschutzerklärung und den Nutzungsbedingungen zu.")
        from aquaticy.aiguard import _norm_ip

        adresse = _norm_ip(ip)
        zaehler = "gast:" + _secret_hash(gast_bereich(adresse), self._pepper)[:32]
        salt = secrets.token_bytes(16)
        password_hash = _argon_hash(secrets.token_urlsafe(32), salt, self._pepper)
        user_id = secrets.token_hex(16)
        email = f"gast-{user_id[:16]}@{GAST_DOMAIN}"
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            schon = conn.execute("SELECT COUNT(*) FROM users WHERE guest = ?",
                                 (zaehler,)).fetchone()[0]
            if int(schon) >= GAST_JE_ADRESSE:
                raise ValueError("Von hier sind gerade schon genug Gäste da. Melde dich an "
                                 "oder versuch es später noch einmal.")
            namen = {name_key(str(row[0])) for row in conn.execute("SELECT username FROM users")}
            username = next((name for name in (f"Gast-{secrets.token_hex(3).upper()}"
                                               for _ in range(20))
                             if name_key(name) not in namen), "")
            if not username:  # pragma: no cover -- 16 Mio. Namen, 20 Versuche
                raise ValueError("Gerade geht kein Gastzugang. Versuch es gleich noch einmal.")
            conn.execute(
                "INSERT INTO users "
                "(id, email, username, password_hash, password_salt, plan, created_at, "
                "terms_version, terms_accepted_at, created_ip, last_ip, last_seen, "
                "email_enc, last_ip_enc, guest) "
                "VALUES (?, ?, ?, ?, ?, 'normal', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, self._email_key(email), username, password_hash, salt, now,
                 str(terms_version).strip(), now, self.ip_key(adresse), self.ip_key(adresse),
                 now if adresse else 0.0, self._secrets.seal(email, "users.email"),
                 self._secrets.seal(adresse, "users.last_ip"), zaehler),
            )
            self._store_device(conn, user_id, device, now)
        secure_directory(self.profile_dir(user_id))
        return Account(user_id, email, "normal", now, username, self.ip_key(adresse),
                       now if adresse else 0.0, self._credential_for({
                           "id": user_id, "password_hash": password_hash,
                           "password_salt": salt}), zaehler)

    def guest_session_pause(self, token: str, *, weiter: bool = False) -> bool:
        """17.0.0: Der Tab geht zu (oder laedt neu): Die Gastsitzung gilt nur noch kurz.

        Args:
            weiter: Die Seite ist wieder da. Dann gilt die Sitzung wieder bis GAST_STUNDEN nach
                dem Anlegen des Gastes, nie laenger.

        Returns: ob eine Gastsitzung geaendert wurde (nur Gaeste, nur gueltige Sitzungen).
        """
        if not token:
            return False
        jetzt = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT sessions.token_hash, users.created_at FROM sessions "
                "JOIN users ON users.id = sessions.user_id "
                "WHERE sessions.token_hash = ? AND sessions.expires_at > ? AND users.guest != ''",
                (_secret_hash(token, self._pepper), jetzt)).fetchone()
            if row is None:
                return False
            ende = float(row[1]) + GAST_STUNDEN * 3600
            if not weiter:
                ende = min(ende, jetzt + GAST_PAUSE_SEKUNDEN)
            conn.execute("UPDATE sessions SET expires_at = ? WHERE token_hash = ?",
                         (ende, str(row[0])))
        return True

    def expired_guests(self, vorrang_ip: str = "") -> list[str]:
        """17.0.0: Gaeste, die weg sollen: aelter als GAST_STUNDEN oder ohne gueltige Sitzung.

        Fuenf Minuten Schonzeit: Zwischen Anlegen und Sitzung liegt ein Augenblick.

        Args:
            vorrang_ip: 17.1.0: Gaeste dieser Adresse zuerst, dann die aeltesten. Vor einem neuen
                Gast zaehlt create_guest() die Gaeste der Adresse -- abgelaufene sollen dann
                schon weg sein, auch wenn das Aufraeumen nicht alle auf einmal schafft.
        """
        from aquaticy.aiguard import _norm_ip

        vorrang = ("gast:" + _secret_hash(gast_bereich(_norm_ip(vorrang_ip)), self._pepper)[:32]
                   if vorrang_ip else "")
        jetzt = time.time()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM users WHERE guest != '' AND (created_at < ? OR (created_at < ? "
                "AND NOT EXISTS (SELECT 1 FROM sessions WHERE sessions.user_id = users.id "
                "AND sessions.expires_at > ?))) "
                "ORDER BY CASE WHEN guest = ? THEN 0 ELSE 1 END, created_at",
                (jetzt - GAST_STUNDEN * 3600, jetzt - 300, jetzt, vorrang)).fetchall()
        return [str(row[0]) for row in rows]

    def forget_old_guest_usage(self) -> None:
        """17.0.0: Zaehler von Gaesten, die acht Tage nichts genutzt haben, ganz loeschen."""
        from aquaticy.quota import KEEP_SECONDS

        grenze = time.time() - KEEP_SECONDS
        with self._lock, self._connect() as conn:
            for tabelle, spalte in (("token_usage", "at"), ("token_sessions", "started_at")):
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                (tabelle,)).fetchone():
                    # nosec B608 -- feste Tabellen- und Spaltennamen aus der Liste oben
                    conn.execute(f"DELETE FROM {tabelle} WHERE account_id LIKE 'gast:%' "  # nosec
                                 f"AND {spalte} < ?", (grenze,))

    def _assess(self, conn: sqlite3.Connection, email: str, ip: str,
                device: Any) -> Any:
        """Punkte der neuen Registrierung gegen jedes vorhandene Konto (hoechster zaehlt)."""
        from aquaticy.devices import Assessment, DeviceInfo, score

        geraet = self._keyed(device) if isinstance(device, DeviceInfo) else DeviceInfo()
        geraete: dict[str, list[tuple[str, str, str]]] = {}
        for row in conn.execute(
                "SELECT user_id, cookie_hash, hardware_hash, browser_hash FROM account_devices"):
            geraete.setdefault(str(row[0]), []).append((str(row[1]), str(row[2]), str(row[3])))
        bestes = Assessment()
        for row in conn.execute(
                # 17.0.0: Gaeste zaehlen nicht -- sonst sperrt ein uebrig gebliebener Gast
                # die echte Registrierung vom selben Geraet.
                "SELECT id, email_enc, username, created_ip, last_ip FROM users "
                "WHERE guest = ''"):
            adressen = {str(row[3] or ""), str(row[4] or "")} - {""}
            andere = self._secrets.open(str(row[1] or ""), "users.email")
            punkte, gruende = score(email=email, ip=ip, device=geraet, other_email=andere,
                                    other_ips=adressen, other_devices=geraete.get(str(row[0]), []))
            if punkte > bestes.points:
                bestes = Assessment(punkte, tuple(gruende), str(row[2] or row[1]))
        return bestes

    def _keyed(self, device: Any) -> Any:
        """Das Geraet mit Schluessel-Hashes statt einfacher Hashes (9.5.32)."""
        from dataclasses import replace

        return replace(device,
                       hardware_hash=self._device_key("hardware", device.hardware_hash),
                       browser_hash=self._device_key("browser", device.browser_hash))

    def _store_device(self, conn: sqlite3.Connection, user_id: str, device: Any,
                      when: float) -> None:
        from aquaticy.devices import DeviceInfo

        if not isinstance(device, DeviceInfo) or not (
                device.cookie_hash or device.hardware_hash or device.browser_hash):
            return

        geraet = self._keyed(device)
        conn.execute(
            "INSERT INTO account_devices (user_id, cookie_hash, hardware_hash, browser_hash, "
            "hardware, browser, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(user_id, cookie_hash, hardware_hash, browser_hash) DO UPDATE SET "
            "hardware=excluded.hardware, browser=excluded.browser, last_seen=excluded.last_seen",
            (str(user_id), geraet.cookie_hash, geraet.hardware_hash, geraet.browser_hash,
             self._secrets.seal(device.hardware, "geraet.hardware"),
             self._secrets.seal(device.browser, "geraet.browser"), when, when),
        )

        conn.execute(
            "DELETE FROM account_devices WHERE user_id=? AND rowid NOT IN ("
            "SELECT rowid FROM account_devices WHERE user_id=? ORDER BY last_seen DESC LIMIT 20)",
            (str(user_id), str(user_id)),
        )

    def note_device(self, user_id: str, device: Any) -> None:
        """Vermerkt das Geraet einer Anmeldung (fuer `aquaticy list` und spaetere Vergleiche)."""
        with suppress(sqlite3.Error), self._lock, self._connect() as conn:
            self._store_device(conn, user_id, device, time.time())

    def last_device(self, user_id: str) -> tuple[str, str]:
        """(Hardware, Browser) des zuletzt gesehenen Geraets -- ("", "") wenn keins.

        Nur fuer das Konto selbst (Einstellungen -> Sicherheit), nie fuer den
        Betreiber: `aquaticy list` zeigt seit 9.5.32 nur, wie viele Geraete.
        """
        geraete = self.devices(user_id, limit=1)
        return (geraete[0]["hardware"], geraete[0]["browser"]) if geraete else ("", "")

    def devices(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """Die Geraete eines Kontos, entschluesselt -- nur fuer das Konto selbst."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT hardware, browser, first_seen, last_seen FROM account_devices "
                "WHERE user_id=? ORDER BY last_seen DESC LIMIT ?",
                (str(user_id), int(limit))).fetchall()
        return [{"hardware": self._secrets.open(str(r[0] or ""), "geraet.hardware"),
                 "browser": self._secrets.open(str(r[1] or ""), "geraet.browser"),
                 "first_seen": float(r[2] or 0), "last_seen": float(r[3] or 0)} for r in rows]

    def device_cookie_hashes(self, user_id: str) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT DISTINCT cookie_hash FROM account_devices "
                                "WHERE user_id=? AND cookie_hash!=''", (str(user_id),)).fetchall()
        return [str(r[0]) for r in rows]

    def device_count(self, user_id: str) -> int:
        with self._connect() as conn:
            (anzahl,) = conn.execute("SELECT COUNT(*) FROM account_devices WHERE user_id=?",
                                     (str(user_id),)).fetchone()
        return int(anzahl)

    def last_address(self, user_id: str) -> str:
        """Die zuletzt gesehene Adresse, entschluesselt -- nur fuer das Konto selbst."""
        with self._connect() as conn:
            row = conn.execute("SELECT last_ip_enc FROM users WHERE id=?",
                               (str(user_id),)).fetchone()
        return self._secrets.open(str(row[0] or ""), "users.last_ip") if row else ""

    def ip_hashes_with_prefix(self, prefix: str) -> set[str]:
        """Alle Adress-Hashes, die mit *prefix* beginnen (fuer `aquaticy ban "#1a2b…"`)."""
        anfang = str(prefix or "").lstrip("#").lower()
        if not re.fullmatch(r"[0-9a-f]{6,64}", anfang):
            return set()
        with self._connect() as conn:
            rows = conn.execute("SELECT last_ip, created_ip FROM users").fetchall()
        return {wert for row in rows for wert in (str(row[0] or ""), str(row[1] or ""))
                if wert.startswith(anfang)}

    def authenticate(self, email: str, password: str) -> Account | None:
        try:
            email = normalize_email(email)
        except ValueError:
            return None
        if not isinstance(password, str) or len(password) > 128:
            _argon_hash("", b"\0" * 16, self._pepper)
            return None
        try:
            password.encode("utf-8")
        except UnicodeError:
            _argon_hash("", b"\0" * 16, self._pepper)
            return None
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?",
                               (self._email_key(email),)).fetchone()
        spalten = row.keys() if row is not None else ()
        if row is None or ("guest" in spalten and row["guest"]):
            # 17.0.0: Gaeste haben kein Passwort, das jemand kennt -- sie melden sich nie an.
            _argon_hash(password, b"\0" * 16, self._pepper)
            return None
        salz, gespeichert = bytes(row["password_salt"]), bytes(row["password_hash"])
        if gespeichert.startswith(ARGON_PREFIX):
            if not _argon_verify(password, salz, self._pepper, gespeichert):
                return None
        else:
            if not hmac.compare_digest(_password_hash(password, salz), gespeichert):
                return None
            neues_salz = secrets.token_bytes(16)
            upgraded = _argon_hash(password, neues_salz, self._pepper)
            updated, current, gelesen = 0, row, False
            with suppress(sqlite3.Error), self._lock, self._connect() as conn:
                updated = conn.execute(
                    "UPDATE users SET password_hash=?, password_salt=? WHERE id=? "
                    "AND password_hash=? AND password_salt=?",
                    (upgraded, neues_salz, row["id"], gespeichert, salz)).rowcount
                current = conn.execute("SELECT * FROM users WHERE id=?",
                                       (row["id"],)).fetchone()
                gelesen = True
            # 19.0.1: Argon2 (bis zu Sekunden) laeuft ausserhalb der Sperre -- sonst warten
            # alle anderen Konten-Aufrufe so lange.
            if gelesen and not updated and (current is None or not _argon_verify(
                    password, bytes(current["password_salt"]), self._pepper,
                    bytes(current["password_hash"]))):
                return None
            row = current if current is not None else row
        return self._account(row)

    def create_session(self, account: Account, device: str, ip: str) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT id,password_hash,password_salt FROM users WHERE id=?",
                                   (account.id,)).fetchone()
            if current is None or not hmac.compare_digest(
                    account._credential, self._credential_for(current)):
                raise ValueError("Das Passwort wurde inzwischen geändert. Melde dich neu an.")
            if self.single and self._owner_id(conn) != account.id:
                raise ValueError("Mit dem Einzelkonto meldet sich nur das eine Konto an.")
            conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
            conn.execute(
                "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?)",
                (
                    _secret_hash(token, self._pepper),
                    account.id,
                    _secret_hash(device, self._pepper),

                    _secret_hash(ip_scope(ip), self._pepper),
                    now,
                    # 17.0.0: Ein Gast gilt hoechstens GAST_STUNDEN, ein Konto 30 Tage.
                    now + (GAST_STUNDEN * 3600 if account.guest else SESSION_DAYS * 86400),
                ),
            )
        return token

    def session_account(self, token: str, device: str, ip: str | None = None) -> Account | None:
        """Das Konto zu einem Sitzungskeks.

        Args:
            ip: Die Adresse der Anfrage. Seit 9.5.15 wird sie geprueft -- nicht
                genau, sondern ihr Netz (``ip_scope``): ein gestohlener Keks
                gilt aus einem fremden Netz nicht, ein Handy, das im selben
                Netz die Adresse wechselt, bleibt angemeldet. ``None`` nur fuer
                interne Aufrufe ohne Anfrage.
        """
        if not token:
            return None
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT users.*, sessions.ip_hash AS _ip FROM sessions "
                "JOIN users ON users.id=sessions.user_id "
                "WHERE token_hash=? AND device_hash=? AND expires_at>?",
                (_secret_hash(token, self._pepper), _secret_hash(device, self._pepper), now),
            ).fetchone()
            if row is not None and self.single and self._owner_id(conn) != str(row["id"]):
                row = None  # Kontensystem aus: andere Konten bleiben, kommen aber nicht hinein
        if row is None:
            return None
        if ip is not None and SESSION_IP_MODE != "aus":
            erwartet = str(row["_ip"] or "")
            if not hmac.compare_digest(erwartet, _secret_hash(ip_scope(ip), self._pepper)):
                return None
        return self._account(row)

    def logout(self, token: str) -> None:
        if not token:
            return
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE token_hash=?",
                (_secret_hash(token, self._pepper),),
            )

    def account(self, user_id: str) -> Account | None:
        """Ein Konto nach seiner Kennung -- oder None."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (str(user_id),)).fetchone()
        return self._account(row)

    def quota(self, account: Account) -> Any:
        """Das Kontingent eines Kontos (aquaticy/quota.py) -- in dieser Datenbank.

        Es haengt an der Kennung des Kontos, nicht am Profilordner: wer dort
        Chats, Speicher oder Verlauf loescht, loescht nicht seinen Verbrauch.
        """
        from aquaticy.quota import Quota

        if account.guest:
            # 17.0.0: Ein Gast zaehlt auf seine Adresse, nicht auf sein Konto. Sonst gaebe jeder
            # neue Tab ein frisches Kontingent. Der Zaehler bleibt, wenn der Gast geht.
            return Quota(self.db_path, account.guest_key, 0.0, plan="normal")
        return Quota(self.db_path, account.id, float(account.created_at or 0.0),
                     plan=account.plan)

    def vault(self, account: Account) -> Any:
        """Der Schluesselbund eines Kontos (aquaticy/keyvault.py) -- in dieser Datenbank.

        Verschluesselt mit einem Schluessel je Konto, abgeleitet aus
        ``vault.key`` neben der Datenbank. Nur fuer genau dieses Konto.
        """
        from aquaticy.keyvault import KeyVault, load_secret

        if self._vault_secret is None:
            self._vault_secret = load_secret(self.data_dir / "vault.key")
        return KeyVault(self.db_path, account.id, self._vault_secret)

    def accounts(self) -> list[Account]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at").fetchall()
        return [account for row in rows if (account := self._account(row)) is not None]

    # -- Einzelkonto (13.0.0 Luna) -------------------------------------------------------------
    @staticmethod
    def _owner_row(conn: sqlite3.Connection) -> sqlite3.Row | None:
        """Das eine Konto -- oder None.

        Beim ersten Mal (Umstieg vom Kontensystem) wird es bestimmt und fest gemerkt: das
        aelteste Ultra-Konto, sonst das aelteste. Danach gilt nur noch das gemerkte. Ist es
        geloescht, gibt es keins mehr: Ein neues legt nur an, wer den Einrichtungscode hat
        oder am Rechner sitzt -- nie rueckt ein anderes altes Konto nach.
        """
        gemerkt = conn.execute("SELECT user_id FROM single_owner WHERE slot = 1").fetchone()
        if gemerkt is not None:
            return conn.execute("SELECT * FROM users WHERE id = ?", (str(gemerkt[0]),)).fetchone()
        row = conn.execute(
            "SELECT * FROM users WHERE guest = '' "  # 17.0.0: nie ein Gast
            "ORDER BY plan = 'ultra' DESC, created_at, id LIMIT 1").fetchone()
        if row is not None:
            conn.execute("INSERT OR IGNORE INTO single_owner (slot, user_id) VALUES (1, ?)",
                         (str(row["id"]),))
            gemerkt = conn.execute("SELECT user_id FROM single_owner WHERE slot = 1").fetchone()
            if gemerkt is not None and str(gemerkt[0]) != str(row["id"]):
                return conn.execute("SELECT * FROM users WHERE id = ?",
                                    (str(gemerkt[0]),)).fetchone()
        return row

    def _owner_id(self, conn: sqlite3.Connection) -> str:
        row = self._owner_row(conn)
        return str(row["id"]) if row is not None else ""

    def owner(self) -> Account | None:
        with self._connect() as conn:
            return self._account(self._owner_row(conn))

    def active_accounts(self) -> list[Account]:
        """Die Konten, die arbeiten duerfen: beim Einzelkonto nur das eine."""
        if not self.single:
            return self.accounts()
        eins = self.owner()
        return [eins] if eins is not None else []

    def ensure_owner_ultra(self) -> Account | None:
        """Einzelkonto: Das eine Konto ist Ultra -- der Betreiber hat alle Rechte."""
        with self._lock, self._connect() as conn:
            row = self._owner_row(conn)
            if row is not None and str(row["plan"]) != "ultra":
                conn.execute("UPDATE users SET plan='ultra' WHERE id=?", (str(row["id"]),))
                row = conn.execute("SELECT * FROM users WHERE id=?", (str(row["id"]),)).fetchone()
        return self._account(row)

    def login(self, name: str, password: str) -> Account | None:
        """Anmelden. Einzelkonto: mit Nutzername (oder E-Mail) -- nur das eine Konto.

        Mit dem Kontensystem wie bisher mit der E-Mail-Adresse.
        """
        if not self.single:
            wer = " ".join(str(name or "").split())
            if wer and "@" not in wer:
                # 16.0.1 (Aquaticy-Test): auch mit dem Nutzernamen -- sonst haengt ein Konto aus
                # der Zeit des Einzelkontos fest (es hat nur eine interne Adresse).
                try:
                    gefunden = self.account_by_name(wer)
                except ValueError:
                    gefunden = None
                if gefunden is None:
                    _argon_hash(str(password or "")[:128], b"\0" * 16, self._pepper)
                    return None
                wer = gefunden.email
            return self.authenticate(wer, password)
        wanted = " ".join(str(name or "").split())
        eins = self.owner()
        passt = eins is not None and bool(wanted) and (
            name_key(wanted) == name_key(eins.username)
            or wanted.casefold() == eins.email.casefold())
        if eins is None or not passt:
            _argon_hash(str(password or "")[:128], b"\0" * 16, self._pepper)  # gleiche Dauer
            return None
        konto = self.authenticate(eins.email, password)
        return konto if konto is not None and konto.id == eins.id else None

    def login_key(self, name: str) -> str:
        """19.0.1: Der Schluessel fuer die Sperre nach falschen Passwoertern -- je Konto.

        Vorher zaehlte "login:" + name.lower(). "admin", "ａｄｍｉｎ", "𝐚𝐝𝐦𝐢𝐧" und die
        E-Mail-Adresse waren dann je eine eigene Sperre, obwohl ``login`` sie alle demselben
        Konto zuordnet. Jetzt zaehlt dieselbe Vergleichsform wie beim Anmelden.
        """
        wanted = " ".join(str(name or "").split())
        if self.single:
            eins = self.owner()
            if eins is not None and wanted and (
                    name_key(wanted) == name_key(eins.username)
                    or name_key(wanted) == name_key(eins.email)):
                return "konto:" + eins.id
            return "login:" + name_key(wanted)
        with suppress(ValueError):
            return "login:" + normalize_email(wanted)  # dieselbe Form wie authenticate()
        konto = None
        with suppress(ValueError):  # Anmelden geht auch mit dem Nutzernamen (16.0.1)
            konto = self.account_by_name(wanted) if wanted else None
        if konto is not None and konto.email:
            with suppress(ValueError):
                return "login:" + normalize_email(konto.email)
        return "login:" + name_key(wanted)

    def choose_owner(self, name: str) -> Account:
        """Kommandozeile am Rechner: Ein vorhandenes Konto wird das eine Konto (Ultra).

        Fuer den Umstieg vom Kontensystem, wenn nicht das aelteste Ultra-Konto gemeint ist.
        """
        konto = self.account_by_name(name)
        if konto is None:
            raise ValueError("Dieses Konto gibt es nicht. aquaticy list zeigt alle.")
        with self._lock, self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO single_owner (slot, user_id) VALUES (1, ?)",
                         (konto.id,))
            conn.execute("UPDATE users SET plan='ultra' WHERE id=?", (konto.id,))
            row = conn.execute("SELECT * FROM users WHERE id=?", (konto.id,)).fetchone()
        neu = self._account(row)
        assert neu is not None
        return neu

    def reset_owner(self, username: str, password: str) -> Account:
        """Kommandozeile am Rechner: Nutzername und Passwort des einen Kontos neu setzen.

        Meldet alle Geraete ab. Gibt es noch kein Konto, wird es angelegt (Ultra).
        """
        validate_password(password)
        username = normalize_username(username)
        eins = self.owner()
        if eins is None:
            return self.register("", password, "ultra", username=username, trusted=True)
        salt = secrets.token_bytes(16)
        password_hash = _argon_hash(password, salt, self._pepper)
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if any(name_key(str(row[0])) == name_key(username) and str(row[1]) != eins.id
                   for row in conn.execute("SELECT username, id FROM users")):
                raise ValueError("Diesen Nutzernamen hat schon ein anderes Konto.")
            conn.execute("UPDATE users SET username=?, password_hash=?, password_salt=?, "
                         "plan='ultra' WHERE id=?", (username, password_hash, salt, eins.id))
            conn.execute("DELETE FROM sessions WHERE user_id=?", (eins.id,))
            row = conn.execute("SELECT * FROM users WHERE id=?", (eins.id,)).fetchone()
        konto = self._account(row)
        assert konto is not None
        return konto

    def note_seen(self, user_id: str, ip: str) -> None:
        """Haelt die zuletzt gesehene Adresse eines Kontos fest.

        Seit 9.5.32 als Schluessel-Hash (zum Vergleichen und Sperren) und
        verschluesselt (nur das Konto selbst sieht sie, unter Sicherheit).
        """
        from aquaticy.aiguard import _norm_ip

        adresse = _norm_ip(str(ip or "").strip()[:64])
        if not adresse:
            return
        schluessel = self.ip_key(adresse)
        with suppress(sqlite3.Error), self._lock, self._connect() as conn:
            # 17.1.1: Dieselbe Adresse vor weniger als SEEN_INTERVAL: nichts schreiben. Auf
            # Vercel machte sonst jede Chat-Nachricht den Teil "kern" neu -- und eine zweite
            # Instanz ueberschrieb damit, was eine andere dort eben gespeichert hatte.
            zeile = conn.execute("SELECT last_ip, last_seen FROM users WHERE id=?",
                                 (str(user_id),)).fetchone()
            if (zeile is not None and str(zeile[0] or "") == schluessel
                    and 0 <= time.time() - float(zeile[1] or 0) < SEEN_INTERVAL):
                return
            conn.execute("UPDATE users SET last_ip=?, last_ip_enc=?, last_seen=? WHERE id=?",
                         (schluessel, self._secrets.seal(adresse, "users.last_ip"),
                          time.time(), str(user_id)))

    def account_by_name(self, name: str) -> Account | None:
        """Ein Konto nach E-Mail oder Nutzername fuer Betreiberbefehle."""
        wanted = str(name or "").strip()
        if not wanted:
            return None
        with self._connect() as conn:
            try:
                email = normalize_email(wanted)
            except ValueError:
                email = ""
            if email:
                row = conn.execute("SELECT * FROM users WHERE email=?",
                                   (self._email_key(email),)).fetchone()
                if row is not None:
                    return self._account(row)
            matches = [row for row in conn.execute("SELECT * FROM users")
                       if name_key(str(row["username"])) == name_key(wanted)]
        if len(matches) > 1:
            raise ValueError(
                "Mehrere Konten haben diesen Nutzernamen. Verwende die E-Mail-Adresse."
            )
        return self._account(matches[0]) if matches else None

    def is_known_device(self, user_id: str, device: Any) -> bool:
        """Kennt dieses Konto das Geraet schon (Geraete-Kennung oder Hardware+Browser)?"""
        from aquaticy.devices import DeviceInfo

        if not isinstance(device, DeviceInfo):
            return True
        geraet = self._keyed(device)
        with self._connect() as conn:
            rows = conn.execute("SELECT cookie_hash, hardware_hash, browser_hash FROM "
                                "account_devices WHERE user_id=?", (str(user_id),)).fetchall()
        if not rows:
            return True
        for keks, hardware, browser in rows:
            if geraet.cookie_hash and geraet.cookie_hash == keks:
                return True
            if (geraet.hardware_hash and geraet.hardware_hash == hardware
                    and geraet.browser_hash and geraet.browser_hash == browser):
                return True
        return False

    def seen_device_for_login(self, email: str, device: Any) -> bool:
        """Hat sich dieses Geraet schon einmal bei dem Konto zu *email* angemeldet?

        Fuer die Risikozahl beim Anmelden (12.0.0 Terra, aquaticy/botguard.py) --
        anders als :meth:`is_known_device` ohne Ausnahme fuer das erste Geraet:
        Ohne Konto oder ohne gespeichertes Geraet gilt es als neu. Verraet
        nicht, ob es das Konto gibt: neu ist beides gleich.

        20.2.5: Auch mit dem Nutzernamen, so wie sich das Einzelkonto anmeldet. Vorher
        zaehlte nur die E-Mail-Adresse, und das eigene Geraet galt immer als neu.
        """
        from aquaticy.devices import DeviceInfo

        if not isinstance(device, DeviceInfo):
            return False
        wer = " ".join(str(email or "").split())
        konto = self.owner() if self.single else None
        if konto is not None and not (name_key(wer) == name_key(konto.username)
                                      or wer.casefold() == konto.email.casefold()):
            konto = None
        if not self.single:
            with suppress(ValueError):
                konto = self.account_by_name(wer)
        if konto is None:
            return False
        geraet = self._keyed(device)
        with self._connect() as conn:
            rows = conn.execute("SELECT cookie_hash FROM account_devices WHERE user_id=?",
                                (konto.id,)).fetchall()

        return bool(geraet.cookie_hash) and any(
            hmac.compare_digest(str(geraet.cookie_hash), str(r["cookie_hash"] or ""))
            for r in rows)

    def add_event(self, user_id: str, kind: str, detail: str) -> None:
        with suppress(sqlite3.Error), self._lock, self._connect() as conn:
            conn.execute("INSERT INTO account_events (user_id, at, kind, detail) "
                         "VALUES (?, ?, ?, ?)",
                         (str(user_id), time.time(), str(kind)[:40],
                          self._secrets.seal(str(detail)[:300], "konto.ereignis")))

            conn.execute("DELETE FROM account_events WHERE user_id=? AND rowid NOT IN ("
                         "SELECT rowid FROM account_events WHERE user_id=? "
                         "ORDER BY at DESC LIMIT 50)", (str(user_id), str(user_id)))

    def events(self, user_id: str, *, unseen_only: bool = False) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(_EREIGNISSE_NEU if unseen_only else _EREIGNISSE,
                                (str(user_id),)).fetchall()
        return [{"at": float(r[0]), "kind": str(r[1]),
                 "detail": self._secrets.open(str(r[2] or ""), "konto.ereignis"),
                 "seen": bool(r[3])} for r in rows]

    def mark_events_seen(self, user_id: str) -> None:
        with suppress(sqlite3.Error), self._lock, self._connect() as conn:
            conn.execute("UPDATE account_events SET seen=1 WHERE user_id=?", (str(user_id),))

    def session_count(self, user_id: str) -> int:
        with self._connect() as conn:
            (anzahl,) = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE user_id=? AND expires_at>?",
                (str(user_id), time.time())).fetchone()
        return int(anzahl)

    def logout_others(self, user_id: str, keep_token: str = "") -> int:
        """Meldet alle anderen Sitzungen dieses Kontos ab ("ueberall abmelden")."""
        behalten = _secret_hash(keep_token, self._pepper) if keep_token else ""
        with self._lock, self._connect() as conn:
            return int(conn.execute(
                "DELETE FROM sessions WHERE user_id=? AND token_hash!=?",
                (str(user_id), behalten)).rowcount)

    def change_password(self, account: Account, old: str, new: str,
                        keep_token: str = "") -> None:
        """Neues Passwort -- nur mit dem alten. Alle anderen Sitzungen enden.

        Raises:
            ValueError: altes Passwort falsch oder neues zu schwach.
        """
        verified = self.authenticate(account.email, old) if account.email else None
        if verified is None or verified.id != account.id:
            raise ValueError("Das bisherige Passwort stimmt nicht.")
        validate_password(new)
        if hmac.compare_digest(old.encode("utf-8"), new.encode("utf-8")):
            raise ValueError("Das neue Passwort muss sich vom alten unterscheiden.")
        salz = secrets.token_bytes(16)
        new_hash = _argon_hash(new, salz, self._pepper)
        keep = _secret_hash(keep_token, self._pepper) if keep_token else ""
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = conn.execute("SELECT id,password_hash,password_salt FROM users WHERE id=?",
                                   (account.id,)).fetchone()
            if current is None or not hmac.compare_digest(
                    verified._credential, self._credential_for(current)):
                raise ValueError("Das bisherige Passwort stimmt nicht mehr.")
            conn.execute("UPDATE users SET password_hash=?, password_salt=? WHERE id=?",
                         (new_hash, salz, account.id))
            conn.execute("DELETE FROM sessions WHERE user_id=? AND token_hash!=?",
                         (account.id, keep))
        self.add_event(account.id, "passwort", "Passwort geändert")

    def wipe_data(self, account: Account) -> None:
        """Loescht alles, was an einem Konto haengt -- das Konto selbst bleibt.

        Chats, Bilder, Uploads, Erinnerungen, Auftraege, Einstellungen, eigene
        Schluessel, Google-Verbindung, Geraete und Hinweise. Was bleibt: der
        Verbrauch (sonst liessen sich die Grenzen durch Loeschen umgehen) und
        Ai-guard-Vermerke (Missbrauchsschutz).
        """
        if not re.fullmatch(r"[0-9a-f]{32}", account.id):
            raise ValueError("Ungültige Kontokennung; nichts gelöscht.")
        profile = self.profile_dir(account.id)
        if profile.is_symlink():
            raise ValueError("Das Kontoprofil ist ein symbolischer Link; nichts gelöscht.")
        from aquaticy import aiguard, guardrails

        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._require_current_credential(conn, account)

            guardrails.forget_verdicts()
            aiguard.forget_judgements()
            for table, column in (("account_devices", "user_id"),
                                  ("account_events", "user_id"),
                                  ("api_keys", "account_id")):
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                (table,)).fetchone():
                    conn.execute(_LOESCHEN[(table, column)], (account.id,))
            _profil_bewusst_geloescht(account.id)
            if profile.exists():
                shutil.rmtree(profile)
            secure_directory(profile)

    def remove_account(self, account: Account) -> None:
        """Loescht Konto, Sitzungen, Verbrauch, Sperren und das private Profil."""
        if not re.fullmatch(r"[0-9a-f]{32}", account.id):
            raise ValueError("Ungültige Kontokennung; das Profil wurde nicht gelöscht.")
        profile = self.profile_dir(account.id)
        if profile.is_symlink():
            raise ValueError("Das Kontoprofil ist ein symbolischer Link; Löschung abgebrochen.")
        from aquaticy import aiguard, guardrails

        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._require_current_credential(conn, account)
            guardrails.forget_verdicts()
            aiguard.forget_judgements()
            if conn.execute("DELETE FROM users WHERE id=?", (account.id,)).rowcount != 1:
                raise ValueError("Das Konto existiert nicht mehr.")
            for table, column in (("token_usage", "account_id"),
                                  ("token_sessions", "account_id"),
                                  ("aiguard_flags", "user_id"),

                                  ("aiguard_chat_locks", "user_id"),
                                  ("account_devices", "user_id"),

                                  ("account_events", "user_id"),
                                  ("api_keys", "account_id")):
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                (table,)).fetchone():
                    conn.execute(_LOESCHEN[(table, column)], (account.id,))
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                            "AND name='aiguard_bans'").fetchone():
                conn.execute("DELETE FROM aiguard_bans WHERE subject=?",
                             (f"user:{account.id}",))
            _profil_bewusst_geloescht(account.id)
            if profile.exists():
                shutil.rmtree(profile)


def _profil_bewusst_geloescht(user_id: str) -> None:
    """20.2.4: Sagt dem Speicher-Verbund (Vercel), dass dieses Profil wirklich weg soll."""
    from aquaticy.vercel_verbund import PROFIL_GELOESCHT

    PROFIL_GELOESCHT.add(user_id)


def folder_bytes(folder: Path) -> int:
    total = 0
    if not folder.is_dir():
        return total
    for path in folder.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            continue
    return total

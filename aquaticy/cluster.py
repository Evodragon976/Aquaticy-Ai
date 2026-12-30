"""Server-Verbund (seit 9.6.1): bis zu zehn Aquaticy-Server arbeiten zusammen.

**Was der Verbund tut.**

* **Eine Datenbank.** Die Kontendatenbank (``accounts.sqlite3``: Konten,
  Sitzungen, Geraete, Ai-guard) wird Zeile fuer Zeile auf alle Server
  gespiegelt. Jede Aenderung landet ueber Trigger in einem Protokoll
  (``_cluster_log``); die anderen Server holen es ab und spielen es ein. Die
  Profilordner der Konten (Chats, Speicher, Auftraege, Schluessel) spiegelt der
  jeweils zustaendige Server auf alle anderen -- jeder Server hat jeden
  Eintrag.
* **Lastausgleich.** Jedes Konto hat einen Heimserver. Den teilt der Master
  zu: neue und laenger untaetige Konten gehen an den Server mit der geringsten
  Auslastung. Kommt eine Anfrage an einem anderen Server an, reicht der sie
  verschluesselt an den Heimserver weiter. So schreibt immer genau ein Server
  in einen Profilordner -- es gibt keine widerspruechlichen Staende.
* **Serverlast aufteilen** (aquaticy/sharding.py): Statt der Nutzer verteilt
  der Verbund dann das *Modell* -- seine Schichten liegen auf allen Servern,
  die gemeinsam rechnen. Bedient werden alle Konten vom Master, dort laeuft das
  verteilte Modell.
* **Master** ist der Server, der eingeladen hat. Er nimmt Server auf, teilt
  Konten zu und verteilt die Mitgliederliste.

**Sicherheit.**

* Gefunden wird nur im eigenen Netz (UDP-Rundruf) und nur, wenn der Schalter
  in den Dev settings an ist.
* Verbunden wird nur mit Zustimmung auf beiden Seiten (seit 18.2.2): Der Master
  zeigt einen sechsstelligen Code, den du auf dem eingeladenen Server eingibst.
  Der zeigt ihn danach, und du gibst ihn auf dem Master ein. Der Code stammt aus
  einem Schluesseltausch (X25519) mit Commitment: Der Master legt sich zuerst nur
  auf einen Hash seines Schluessels fest und nennt den Schluessel erst, wenn der
  andere Server seinen geschickt hat. Wer sich dazwischenschaltet, kann so keine
  Schluessel durchprobieren, bis die Codes passen.
* Quantensicher (seit 19.0.0): Zum X25519-Tausch kommt ML-KEM-1024 (FIPS 203). Der
  Verbindungsschluessel stammt aus beiden Geheimnissen. Wer heute mitschneidet und
  spaeter einen Quantenrechner hat, bricht X25519 -- ML-KEM-1024 aber nach heutigem
  Wissen nicht. Ohne ML-KEM koppelt Aquaticy nicht (kein stiller Rueckfall auf X25519),
  darum koppeln 19.0.0 und aeltere Fassungen nicht mehr miteinander. Kopplungen von
  vor 19.0.0 beruhen nur auf X25519: Wer sie quantensicher will, koppelt neu.
* Zwischen Master und Mitglied gilt nur der Schluessel aus der Kopplung (je Paar
  ein eigener). Ein Mitglied kann sich daher weder als Master noch als ein
  anderes Mitglied ausgeben.
* Alles, was zwischen den Servern laeuft, ist mit AES-GCM verschluesselt und
  gegen Wiederholung geschuetzt. Wer den Verbundschluessel nicht hat, kann
  weder mitlesen noch etwas einspielen.

**Ehrliche Grenzen.** Der eingeladene Server uebernimmt die Daten des Masters;
seine bisherigen Daten werden nicht vermischt, sondern unter
``cluster/backup-<Zeit>`` gesichert (Passwoerter sind mit einem Schluessel je
Installation gesalzen, zwei Kontenbestaende lassen sich nicht verlustfrei
zusammenlegen). Faellt der Master aus, arbeiten die anderen mit der letzten
Zuteilung weiter.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import http.client
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_NODES = 10

try:
    DISCOVERY_PORT = int(os.environ.get("AQUATICY_CLUSTER_PORT", "8766") or 8766)
    if not 0 < DISCOVERY_PORT < 65536:
        DISCOVERY_PORT = 8766
except ValueError:
    DISCOVERY_PORT = 8766

RELEASE_RETRY_FIRST = 2.0
RELEASE_RETRY_MAX = 60.0
BEACON_SECONDS = 5.0

DISCOVERY_TTL = 20.0

SYNC_SECONDS = 3.0

DEAD_AFTER = 15.0

IDLE_SECONDS = 600.0

INVITE_SECONDS = 300.0
#: 20.2.5: So viele gefundene Server und Einladungen merkt sich ein Server hoechstens.
MAX_FOUND = 200
MAX_INVITES = 30

CLOCK_SKEW = 120.0

CHUNK = 1 << 20
SNAPSHOT_SECONDS = 900.0
MAX_SNAPSHOTS = 16

LOG_BATCH = 500

LOG_KEEP_SECONDS = 3 * 86400.0

CODE_TRIES = 3


HW_SECONDS = 10.0


MODEL_ROLE_SHARE = 0.4


WEB_ON_MODEL_SHARE = 0.5
_TAILSCALE_V4 = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


SHARED_DB = "accounts.sqlite3"


_ROOT_SKIP = re.compile(r"^(aquaticy\.sqlite3|accounts\.sqlite3)(-wal|-shm|-journal)?$|\.tmp$"
                        r"|^addons\.json$")

#: Was beim Beitritt auf diesem Server bleibt. 21.0.0: Unsloth Studio gehoert zu diesem Rechner
#: und haengt an seinem Ordner -- verschoben liefe es nicht mehr.
_NODE_LOCAL = frozenset({"cluster", "addons.json", "unsloth"})
_USER_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_NODE_RE = re.compile(r"^[0-9a-f]{16,64}$")
_SQLITE_SUFFIXES = (".sqlite3", ".sqlite", ".db")
_SIDE_FILES = ("-wal", "-shm", "-journal")
_TMP_PREFIX = ".sync-"

_HOP = frozenset({"connection", "keep-alive", "transfer-encoding", "content-length",
                  "proxy-connection", "te", "upgrade", "trailer"})

MOVED_HEADER = "X-Aquaticy-Cluster"


class ClusterError(RuntimeError):
    """Ein anderer Server war nicht erreichbar oder lehnte ab."""


class ForwardingError(ClusterError):
    """Die Antwort fehlt; die Aktion kann beim Heimserver bereits gelaufen sein."""


def parse_port(value: Any) -> int:
    """Eine TCP-Portnummer, ohne stilles Abschneiden oder Ersatz fuer null."""
    if (isinstance(value, bool) or not isinstance(value, (int, str))
            or not re.fullmatch(r"[0-9]{1,5}", str(value).strip())):
        raise ClusterError("Diesen Port gibt es nicht. Nimm eine Zahl von 1 bis 65535.")
    port = int(value)
    if not 1 <= port <= 65535:
        raise ClusterError("Diesen Port gibt es nicht. Nimm eine Zahl von 1 bis 65535.")
    return port


def _hkdf(key: bytes, salt: bytes, info: str, length: int = 32) -> bytes:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt,
                info=info.encode()).derive(key)


def seal(key: bytes, data: bytes, label: str) -> bytes:
    """Verschluesselt *data*. Jeder Aufruf bekommt einen eigenen Schluessel
    (HKDF mit frischem Salz) -- so wiederholt sich keine Nonce, egal wie viele
    Nachrichten ein Verbund in seinem Leben verschickt."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt = os.urandom(16)
    return salt + AESGCM(_hkdf(key, salt, label)).encrypt(bytes(12), data, label.encode())


def unseal(key: bytes, blob: bytes, label: str) -> bytes:
    """Gegenstueck zu `seal`. Wirft ClusterError, wenn etwas nicht stimmt."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(blob) < 16 + 16:
        raise ClusterError("Nachricht zu kurz.")
    try:
        return AESGCM(_hkdf(key, blob[:16], label)).decrypt(bytes(12), blob[16:],
                                                            label.encode())
    except InvalidTag as exc:
        raise ClusterError("Nachricht ist nicht vom Verbund.") from exc


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: Any) -> bytes:
    try:
        return base64.b64decode(str(text or ""), validate=True)
    except (ValueError, TypeError) as exc:
        raise ClusterError("Ungültige Daten.") from exc


class FrameWriter(io.RawIOBase):
    """Ein Datenstrom in verschluesselten, nummerierten Stuecken.

    Der Heimserver schreibt seine ganze HTTP-Antwort hier hinein -- Kopf,
    Inhalt, auch einen laufenden Ereignisstrom. Jedes ``write`` wird sofort
    ein Stueck: so kommt ein laufender Chat genauso fluessig beim Browser an
    wie ohne Verbund. Die Nummer steckt in der Nonce; vertauschte, doppelte
    oder fehlende Stuecke fallen beim Entschluesseln auf.
    """

    def __init__(self, raw: Any, key: bytes, salt: bytes, label: str) -> None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        super().__init__()
        self._raw = raw
        self._aead = AESGCM(_hkdf(key, salt, label))
        self._label = label.encode()
        self._n = 0
        self._ended = False

    def writable(self) -> bool:
        return True

    def _frame(self, data: bytes, last: bool) -> None:
        nonce = self._n.to_bytes(12, "big")
        self._n += 1
        ct = self._aead.encrypt(nonce, data, self._label + (b"|end" if last else b""))
        self._raw.write(len(ct).to_bytes(4, "big") + ct)
        self._raw.flush()

    def write(self, data: Any) -> int:
        stueck = bytes(data)
        if stueck and not self._ended:
            self._frame(stueck, last=False)
        return len(stueck)

    def flush(self) -> None:
        return None

    def end(self) -> None:
        if not self._ended:
            self._ended = True
            with contextlib.suppress(OSError):
                self._frame(b"", last=True)


def read_frames(chunks: Iterable[bytes], key: bytes, salt: bytes,
                label: str) -> Iterator[bytes]:
    """Entschluesselt einen Strom aus `FrameWriter`. Endet er ohne
    Schlussstueck, wirft der Leser ClusterError (abgeschnitten)."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    aead = AESGCM(_hkdf(key, salt, label))
    marke = label.encode()
    puffer = bytearray()
    n = 0
    quelle = iter(chunks)
    for chunk in quelle:
        puffer.extend(chunk)
        while len(puffer) >= 4:
            laenge = int.from_bytes(puffer[:4], "big")
            if laenge > 64 * CHUNK:
                raise ClusterError("Stück zu groß.")
            if len(puffer) < 4 + laenge:
                break
            ct = bytes(puffer[4:4 + laenge])
            del puffer[:4 + laenge]
            nonce = n.to_bytes(12, "big")
            n += 1
            try:
                yield aead.decrypt(nonce, ct, marke)
                continue
            except InvalidTag:
                pass
            try:
                aead.decrypt(nonce, ct, marke + b"|end")
            except InvalidTag as exc:
                raise ClusterError("Stück ist nicht vom Verbund.") from exc
            if puffer or any(quelle):
                raise ClusterError("Daten nach dem Ende der Antwort.")
            return
    raise ClusterError("Antwort abgeschnitten.")


#: 19.0.0: das Verfahren fuer den quantensicheren Teil der Kopplung (FIPS 203).
PAIR_KEM = "ML-KEM-1024"
KEM_PUB_BYTES = 1568
KEM_CT_BYTES = 1568


_MLKEM_GEPRUEFT: list[Any] = []


def mlkem() -> Any:
    """Das Modul fuer ML-KEM -- oder ClusterError, wenn ``cryptography`` es nicht kann.

    Manche Builds von ``cryptography`` nutzen ein altes OpenSSL ohne ML-KEM. Dann koppelt
    Aquaticy gar nicht: lieber eine klare Meldung als still nur X25519. 19.0.1: Die Probe mit
    einem Wegwerf-Schluessel laeuft nur einmal (vorher bei jedem Aufruf, auch unter der Sperre).
    """
    if _MLKEM_GEPRUEFT:
        return _MLKEM_GEPRUEFT[0]
    try:
        from cryptography.hazmat.primitives.asymmetric import mlkem as modul

        modul.MLKEM1024PrivateKey.generate()
    except Exception as exc:
        raise ClusterError(
            "Dieses System kann kein ML-KEM (quantensicherer Schlüsseltausch). Aktualisiere "
            "das Paket cryptography (ab 50) -- ohne ML-KEM koppelt Aquaticy nicht.") from exc
    _MLKEM_GEPRUEFT.append(modul)
    return modul


def _lp(*teile: bytes) -> bytes:
    """Jedes Stueck mit seiner Laenge davor -- so verschiebt sich keine Grenze."""
    return b"".join(len(teil).to_bytes(4, "big") + teil for teil in teile)


def pairing_transcript(invite_id: str, pub_master: bytes, pub_invited: bytes,
                       kem_pub: bytes) -> bytes:
    """19.0.0: Was beide Seiten vor dem Enthuellen festgelegt haben -- eine Funktion fuer beide.

    Der Chiffretext von ML-KEM gehoert bewusst nicht dazu: Den waehlt der Master erst nach dem
    Schluessel des anderen. Haengen die Codes davon ab, koennte ein falscher Master so lange
    neu verkapseln, bis der Code passt.
    """
    return b"aquaticy-pair-v2\x00" + _lp(invite_id.encode(), pub_master, pub_invited, kem_pub)


def pairing_secrets(shared: bytes, kem_shared: bytes, transcript: bytes, kem_ct: bytes
                    ) -> tuple[bytes, str, str]:
    """Aus dem Schluesseltausch: der Verbindungsschluessel und zwei Codes.

    18.2.2: Zwei verschiedene Codes. Der erste zeigt der Master, du tippst ihn auf dem
    eingeladenen Server ein. Den zweiten zeigt der eingeladene Server nach dem Annehmen, du
    tippst ihn auf dem Master ein. Mit nur einem Code haette man auf dem Master einfach die
    Zahl abgetippt, die er selbst zeigt -- und das bewiese nichts ueber die Gegenseite.

    19.0.0: Der Schluessel kommt aus X25519 **und** ML-KEM-1024 (hybrid). Die Codes kommen
    nur aus X25519 und dem Festgelegten (:func:`pairing_transcript`). Tauscht jemand den
    Chiffretext aus, bleiben die Codes gleich, aber die Schluessel passen nicht mehr: Der
    versiegelte Beitritt scheitert.
    """
    if len(shared) != 32 or len(kem_shared) != 32:
        raise ClusterError("Der Schlüsseltausch ist unvollständig.")
    salz = hashlib.sha256(transcript).digest()
    zahl = int.from_bytes(_hkdf(shared, salz, "aquaticy-pair-code", 8), "big") % 1_000_000
    zurueck = int.from_bytes(_hkdf(shared, salz, "aquaticy-pair-code-back", 8),
                             "big") % 1_000_000
    if zurueck == zahl:
        zurueck = (zahl + 1) % 1_000_000
    key = _hkdf(shared + kem_shared, hashlib.sha256(transcript + _lp(kem_ct)).digest(),
                "aquaticy-pair-key-hybrid")
    return key, f"{zahl:06d}", f"{zurueck:06d}"


def pairing_commit(invite_id: str, pub: bytes) -> bytes:
    """18.2.2: Die Festlegung des Masters auf seinen Schluessel, bevor er ihn nennt."""
    return hashlib.sha256(b"aquaticy-pair-commit\x00" + invite_id.encode() + b"\x00"
                          + pub).digest()


def _objekt(antwort: Any) -> dict[str, Any]:
    """19.0.1: Eine Antwort muss ein JSON-Objekt sein -- eine Liste brach sonst mit
    AttributeError ab statt mit einer klaren Meldung."""
    if not isinstance(antwort, dict):
        raise ClusterError("Der andere Server hat ungültig geantwortet.")
    return antwort


def _anzeige(text: Any, laenge: int) -> str:
    """Ein Name oder eine Fassung aus einer fremden Meldung -- nur sichtbare Zeichen (20.2.5).

    Vorher kam der Text so ins Terminal, wie ihn ein Geraet im Heimnetz schickte: Mit
    Steuerzeichen und Umbruechen liess sich dort eine falsche Meldung samt Code hinschreiben.
    """
    return "".join(z for z in str(text or "") if z.isprintable())[:laenge]


def _ziffern(code: Any) -> str:
    return re.sub(r"\D", "", str(code or ""))


def format_code(code: str) -> str:
    return f"{code[:3]} {code[3:]}"


def lan_ip_ok(address: str) -> bool:
    """Nur das eigene Netz: privat, Tailscale (100.64/10), Link-local, lokal."""
    try:
        ip = ipaddress.ip_address(str(address).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip in _TAILSCALE_V4)


def tailscale_ip_ok(address: str) -> bool:
    """Die von Tailscale verwendeten IPv4- und IPv6-Bereiche."""
    try:
        ip = ipaddress.ip_address(str(address).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip in _TAILSCALE_V4 or ip in _TAILSCALE_V6


def _address_for_family(addresses: list[str], family: int) -> str:
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        actual = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
        if family in (socket.AF_UNSPEC, actual):
            return address
    raise ClusterError("Die Art der Adresse (IPv4 oder IPv6) passt nicht zu diesem Server. Nimm "
                       "auf allen Servern IPv4 mit --lan oder passende IPv6-Adressen.")


def resolve_address(address: str, *, family: int = socket.AF_UNSPEC) -> str:
    """IP oder voller MagicDNS-Name; danach nur die gepruefte IP verwenden.

    Alle DNS-Antworten muessen im Tailscale-Bereich liegen. Das einmalige
    Aufloesen vor der Einladung verhindert einen spaeteren DNS-Zielwechsel
    beim Pairing, bei RPCs, Weiterleitungen und Modell-Tunneln.
    """
    address = str(address).strip()
    if address.startswith("[") and address.endswith("]"):
        address = address[1:-1]
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        ip = None
    if ip is not None:
        scope = getattr(ip, "scope_id", None)
        if lan_ip_ok(address) and (scope is None or re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", scope)):
            return _address_for_family([str(ip)], family)
        raise ClusterError("Nur Server im eigenen Netz lassen sich verbinden.")
    host = address.lower().removesuffix(".")
    if len(host) > 253 or not re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net", host):
        raise ClusterError("Gib eine private IP-Adresse oder den vollen MagicDNS-Namen "
                           "deines Tailscale-Servers an (…ts.net).")
    try:
        answers = socket.getaddrinfo(host + ".", None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ClusterError("MagicDNS ist nicht erreichbar. Prüf Tailscale und MagicDNS oder nimm "
                           "die Tailscale-IP-Adresse.") from exc
    addresses = list(dict.fromkeys(str(answer[4][0]) for answer in answers))
    if not addresses or not all(tailscale_ip_ok(item) for item in addresses):
        raise ClusterError("Der MagicDNS-Name darf nur auf Tailscale-Adressen zeigen.")

    return _address_for_family(sorted(addresses, key=lambda item: ":" in item), family)


def _unquote(text: Any) -> Any:
    """Liest ein Literal aus SQLites ``quote()`` -- ohne es je als SQL auszufuehren."""
    if text is None:
        return None
    s = str(text)
    if s == "NULL":
        return None
    if s.startswith("'") and s.endswith("'") and len(s) >= 2:
        return s[1:-1].replace("''", "'")
    if s[:2] in ("X'", "x'") and s.endswith("'"):
        return bytes.fromhex(s[2:-1])
    try:
        return int(s)
    except ValueError:
        return float(s)


def _ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


_NOW_SQL = "((julianday('now') - 2440587.5) * 86400.0)"


class SharedDb:
    """Spiegelt eine SQLite-Datenbank Zeile fuer Zeile (siehe Moduldoku).

    Jede Tabelle bekommt drei Trigger, die jede Aenderung samt alter und
    neuer Zeile ins Protokoll schreiben. Werte stehen dort als Ergebnis von
    ``quote()``: verlustfrei auch fuer Bytes und Kommazahlen. Eingespielt wird
    mit gebundenen Parametern -- ein Wert aus dem Protokoll wird nie zu SQL.
    Waehrend des Einspielens steht ``_cluster_flag`` auf 1; die Trigger
    schweigen dann, sonst liefe jede Aenderung endlos im Kreis.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _tables(self, conn: sqlite3.Connection) -> dict[str, tuple[list[str], list[str]]]:
        """Tabelle -> (Spalten, Schluesselspalten)."""
        out: dict[str, tuple[list[str], list[str]]] = {}
        for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            if name.startswith(("sqlite_", "_cluster_")):
                continue
            info = conn.execute(f"PRAGMA table_info({_ident(name)})").fetchall()
            cols = [str(r[1]) for r in info]
            pk = [str(r[1]) for r in sorted(info, key=lambda r: r[5]) if r[5]]
            out[str(name)] = (cols, pk)
        return out

    def _wanted(self, conn: sqlite3.Connection) -> dict[str, tuple[str, list[str], str]]:
        """Triggername -> (Tabelle, Spalten, Art) fuer den heutigen Stand."""
        out: dict[str, tuple[str, list[str], str]] = {}
        for tabelle, (cols, _) in self._tables(conn).items():
            sig = hashlib.sha1("|".join(cols).encode(), usedforsecurity=False).hexdigest()[:10]
            stamm = "_cl_" + hashlib.sha1(tabelle.encode(), usedforsecurity=False).hexdigest()[:10]
            for op in ("i", "u", "d"):
                out[f"{stamm}_{op}_{sig}"] = (tabelle, cols, op)
        return out

    def _installed(self) -> bool:
        """Schnelle Pruefung ohne Schreibsperre: steht alles schon?"""
        try:
            conn = sqlite3.connect(self.path, timeout=15)
        except sqlite3.Error:
            return False
        try:
            namen = {str(r[0]) for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','trigger') AND "
                "name LIKE '\\_cl%' ESCAPE '\\'")}
            if not {"_cluster_log", "_cluster_flag", "_cluster_cursor"} <= namen:
                return False
            return {n for n in namen if n.startswith("_cl_")} == set(self._wanted(conn))
        except sqlite3.Error:
            return False
        finally:
            conn.close()

    def install(self) -> None:
        """Legt Protokoll und Trigger an -- und erneuert Trigger, deren Tabelle
        sich geaendert hat. Mehrfach aufrufbar, kostet dann nur eine Abfrage."""
        if self._installed():
            return
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("CREATE TABLE IF NOT EXISTS _cluster_log (seq INTEGER PRIMARY KEY "
                             "AUTOINCREMENT, tbl TEXT NOT NULL, op TEXT NOT NULL, old TEXT, "
                             "new TEXT, at REAL NOT NULL)")
                conn.execute("CREATE TABLE IF NOT EXISTS _cluster_flag (v INTEGER NOT NULL)")
                conn.execute("CREATE TABLE IF NOT EXISTS _cluster_cursor (node TEXT PRIMARY "
                             "KEY, seq INTEGER NOT NULL)")
                if conn.execute("SELECT COUNT(*) FROM _cluster_flag").fetchone()[0] == 0:
                    conn.execute("INSERT INTO _cluster_flag (v) VALUES (0)")
                else:
                    conn.execute("UPDATE _cluster_flag SET v=0")
                vorhanden = {str(r[0]) for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' AND "
                    "name LIKE '\\_cl\\_%' ESCAPE '\\'")}
                gewollt = self._wanted(conn)
                arten = {"i": ("INSERT", None, "NEW"), "u": ("UPDATE", "OLD", "NEW"),
                         "d": ("DELETE", "OLD", None)}
                for name, (tabelle, cols, op) in gewollt.items():
                    if name in vorhanden:
                        continue
                    wann, alt, neu = arten[op]

                    def obj(prefix: str | None, cols: list[str] = cols) -> str:
                        if prefix is None:
                            return "NULL"
                        return "json_object(" + ",".join(
                            f"'{c.replace(chr(39), chr(39) * 2)}',quote({prefix}.{_ident(c)})"
                            for c in cols) + ")"

                    conn.execute(
                        f"CREATE TRIGGER {_ident(name)} AFTER {wann} ON {_ident(tabelle)} "
                        "WHEN (SELECT v FROM _cluster_flag LIMIT 1)=0 BEGIN "
                        "INSERT INTO _cluster_log (tbl, op, old, new, at) VALUES ("
                        f"'{tabelle.replace(chr(39), chr(39) * 2)}', '{op}', {obj(alt)}, "
                        f"{obj(neu)}, {_NOW_SQL}); END")
                for alt in vorhanden - set(gewollt):
                    conn.execute(f"DROP TRIGGER IF EXISTS {_ident(alt)}")
                conn.execute("COMMIT")
            except Exception:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def uninstall(self) -> None:
        """Nimmt Trigger und Protokoll wieder heraus (Verbund verlassen)."""
        with self._lock:
            conn = self._connect()
            try:
                for (name,) in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE "
                        "'\\_cl\\_%' ESCAPE '\\'").fetchall():
                    conn.execute(f"DROP TRIGGER IF EXISTS {_ident(name)}")
                for tabelle in ("_cluster_log", "_cluster_flag", "_cluster_cursor"):
                    conn.execute(f"DROP TABLE IF EXISTS {tabelle}")
            finally:
                conn.close()

    def last_seq(self) -> int:
        conn = self._connect()
        try:
            row = conn.execute("SELECT MAX(seq) FROM _cluster_log").fetchone()
            return int(row[0] or 0)
        finally:
            conn.close()

    def changes(self, since: int, limit: int = LOG_BATCH) -> dict[str, Any]:
        conn = self._connect()
        try:
            oldest = conn.execute("SELECT MIN(seq) FROM _cluster_log").fetchone()[0]
            rows = conn.execute(
                "SELECT seq, tbl, op, old, new FROM _cluster_log WHERE seq>? ORDER BY seq "
                "LIMIT ?", (int(since), int(limit))).fetchall()
            last = conn.execute("SELECT MAX(seq) FROM _cluster_log").fetchone()[0]
        finally:
            conn.close()
        return {"entries": [list(r) for r in rows], "oldest": int(oldest or 0),
                "last": int(last or 0)}

    def cursor(self, node: str) -> int:
        conn = self._connect()
        try:
            row = conn.execute("SELECT seq FROM _cluster_cursor WHERE node=?",
                               (node,)).fetchone()
            return int(row[0]) if row else 0
        finally:
            conn.close()

    def cursors(self) -> dict[str, int]:
        conn = self._connect()
        try:
            return {str(n): int(s) for n, s in conn.execute(
                "SELECT node, seq FROM _cluster_cursor")}
        finally:
            conn.close()

    def set_cursors(self, values: dict[str, int], *, clear_log: bool = False) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM _cluster_cursor")
            for node, seq in values.items():
                conn.execute("INSERT INTO _cluster_cursor (node, seq) VALUES (?, ?)",
                             (str(node), int(seq)))
            if clear_log:
                conn.execute("DELETE FROM _cluster_log")
            conn.execute("COMMIT")
        finally:
            conn.close()

    def apply(self, origin: str, entries: list[list[Any]]) -> int:
        """Spielt Eintraege eines anderen Servers ein. Returns: wie viele."""
        if not entries:
            return 0
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("UPDATE _cluster_flag SET v=1")
                tabellen = self._tables(conn)
                letzte = 0
                for seq, tbl, op, alt, neu in entries:
                    letzte = max(letzte, int(seq))
                    if tbl not in tabellen:
                        continue
                    cols, pk = tabellen[tbl]
                    self._apply_one(conn, tbl, cols, pk, str(op),
                                    json.loads(alt) if alt else None,
                                    json.loads(neu) if neu else None)
                conn.execute("INSERT INTO _cluster_cursor (node, seq) VALUES (?, ?) "
                             "ON CONFLICT(node) DO UPDATE SET seq=MAX(seq, excluded.seq)",
                             (origin, letzte))
                conn.execute("UPDATE _cluster_flag SET v=0")
                conn.execute("COMMIT")
                return len(entries)
            except Exception:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    @staticmethod
    def _apply_one(conn: sqlite3.Connection, tbl: str, cols: list[str], pk: list[str],
                   op: str, alt: dict[str, Any] | None, neu: dict[str, Any] | None) -> None:
        t = _ident(tbl)

        def werte(row: dict[str, Any]) -> tuple[list[str], list[Any]]:
            namen = [c for c in cols if c in row]
            return namen, [_unquote(row[c]) for c in namen]

        def wo(row: dict[str, Any], schluessel: list[str]) -> tuple[str, list[Any]]:
            namen = [c for c in schluessel if c in row]
            return (" AND ".join(f"{_ident(c)} IS ?" for c in namen) or "0",
                    [_unquote(row[c]) for c in namen])

        def einfuegen(row: dict[str, Any]) -> None:
            namen, vals = werte(row)
            if not namen:
                return
            art = "INSERT OR REPLACE" if pk else "INSERT"
            conn.execute(f"{art} INTO {t} ({','.join(map(_ident, namen))}) VALUES "
                         f"({','.join('?' * len(namen))})", vals)

        if op == "i" and neu:
            einfuegen(neu)
        elif op == "u" and alt and neu:
            namen, vals = werte(neu)
            setze = ",".join(f"{_ident(c)}=?" for c in namen)
            if pk:
                bedingung, params = wo(alt, pk)
                treffer = conn.execute(f"UPDATE OR REPLACE {t} SET {setze} WHERE {bedingung}",
                                       vals + params).rowcount
            else:
                bedingung, params = wo(alt, cols)
                treffer = conn.execute(
                    f"UPDATE {t} SET {setze} WHERE rowid=(SELECT rowid FROM {t} WHERE "
                    f"{bedingung} LIMIT 1)", vals + params).rowcount
            if not treffer:
                einfuegen(neu)
        elif op == "d" and alt:
            if pk:
                bedingung, params = wo(alt, pk)
                conn.execute(f"DELETE FROM {t} WHERE {bedingung}", params)
            else:
                bedingung, params = wo(alt, cols)
                conn.execute(f"DELETE FROM {t} WHERE rowid=(SELECT rowid FROM {t} WHERE "
                             f"{bedingung} LIMIT 1)", params)

    def prune(self, keep_seconds: float = LOG_KEEP_SECONDS) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM _cluster_log WHERE at < ?", (time.time() - keep_seconds,))
        finally:
            conn.close()

    def user_ids(self) -> set[str] | None:
        """Alle Konten -- oder None, wenn die Datenbank gerade nicht lesbar ist."""
        try:
            conn = self._connect()
        except sqlite3.Error:
            return None
        try:
            return {str(r[0]) for r in conn.execute("SELECT id FROM users")}
        except sqlite3.Error:
            return None
        finally:
            conn.close()


def snapshot_sqlite(path: Path, target: Path) -> None:
    """Erstellt einen privaten Abzug und ersetzt erst nach erfolgreichem Backup."""
    from aquaticy.memory import secure_file

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.parent / f"{_TMP_PREFIX}{secrets.token_hex(12)}"
    try:
        with contextlib.closing(sqlite3.connect(path, timeout=15)) as source:
            temporary.touch(mode=0o600, exist_ok=False)
            secure_file(temporary)
            with contextlib.closing(sqlite3.connect(temporary)) as destination:
                source.backup(destination)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _is_sqlite(path: Path) -> bool:
    if not path.name.endswith(_SQLITE_SUFFIXES):
        return False
    try:
        with path.open("rb") as datei:
            return datei.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _skip_name(name: str) -> bool:
    return name.startswith(_TMP_PREFIX) or name.endswith(_SIDE_FILES)


def manifest(folder: Path) -> dict[str, str]:
    """Relativer Pfad -> Kennung des Stands (Groesse und Zeit, bei SQLite samt WAL)."""
    out: dict[str, str] = {}
    if not folder.is_dir():
        return out
    for wurzel, ordner, dateien in os.walk(folder, followlinks=False):
        ordner[:] = [o for o in ordner if not o.startswith(_TMP_PREFIX)]
        for name in dateien:
            if _skip_name(name):
                continue
            pfad = Path(wurzel) / name
            try:
                st = pfad.lstat()
            except OSError:
                continue
            if not os.path.isfile(pfad) or os.path.islink(pfad):
                continue
            sig = f"{st.st_size}:{st.st_mtime_ns}"
            if name.endswith(_SQLITE_SUFFIXES):
                with contextlib.suppress(OSError):
                    wal = Path(str(pfad) + "-wal").stat()
                    sig += f"+{wal.st_size}:{wal.st_mtime_ns}"
            out[pfad.relative_to(folder).as_posix()] = sig
    return out


def generation(entries: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()[:24]


def safe_rel(base: Path, rel: str) -> Path:
    """*rel* unterhalb von *base* -- sonst ClusterError (kein ``..``, kein ``/``)."""
    rel = str(rel or "")
    teile = Path(rel).parts
    if (not rel or rel.startswith(("/", "\\")) or "\\" in rel or ".." in teile
            or any(t in ("", ".") for t in rel.split("/"))):
        raise ClusterError("Ungültiger Pfad.")
    ziel = (base / rel).resolve()
    if base.resolve() not in ziel.parents:
        raise ClusterError("Ungültiger Pfad.")
    return ziel


def write_atomic(target: Path, data: bytes) -> None:
    """Schreibt erst daneben und tauscht dann -- nie eine halbe Datei."""
    from aquaticy.memory import secure_file

    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f"{_TMP_PREFIX}{secrets.token_hex(6)}"
    try:
        tmp.touch(mode=0o600, exist_ok=False)
        secure_file(tmp)
        tmp.write_bytes(data)
        os.replace(tmp, target)
        if target.name.endswith(_SQLITE_SUFFIXES):
            for endung in _SIDE_FILES:
                with contextlib.suppress(FileNotFoundError):
                    Path(str(target) + endung).unlink()
    finally:
        tmp.unlink(missing_ok=True)


@dataclass
class Hooks:
    """Was der Verbund von der Weboberflaeche braucht."""

    load: Callable[[], dict[str, Any]] = lambda: {}

    release: Callable[[str], bool] = lambda user: True

    adopt: Callable[[str], None] = lambda user: None

    restart: Callable[[], None] = lambda: None

    ask: Callable[[dict[str, Any]], None] | None = None

    hardware: Callable[[], dict[str, Any]] = lambda: {}

    wants_models: Callable[[str], bool] = lambda user: False


@dataclass
class Invite:
    """Eine Einladung -- je eine Seite beim Master und beim Eingeladenen."""

    id: str
    peer: dict[str, Any]
    key: bytes = b""
    code: str = ""
    status: str = "pending"
    created: float = field(default_factory=time.time)
    tries: int = 0
    message: str = ""

    source: str = ""

    outgoing: bool = False

    commit: bytes = b""

    revealed: bool = True

    secret: bytes = field(default=b"", repr=False)

    own_pub: bytes = b""

    #: 19.0.0: der ML-KEM-1024-Schluessel des Eingeladenen (Saat, nur im Speicher).
    kem_secret: bytes = field(default=b"", repr=False)

    kem_pub: bytes = b""

    #: 18.2.2: der zweite Code -- zeigt der Eingeladene nach dem Annehmen, der Master prueft ihn.
    code_back: str = ""

    def expire(self) -> None:
        """Auch eine angenommene Einladung ist nur zeitlich begrenzt gueltig."""
        if self.status in ("pending", "accepted") and _now() - self.created >= INVITE_SECONDS:
            self.status = "expired"
            self.message = "Die Einladung ist abgelaufen."

    def public(self) -> dict[str, Any]:
        """Was Seite und Terminal sehen. Den Code zeigt nur der Master (18.2.2): Der
        Eingeladene muss ihn abtippen, sonst wuerde er nur seinen eigenen bestaetigen."""
        zeigen = self.outgoing and self.status in ("pending", "accepted") and bool(self.code)
        return {"id": self.id, "peer": {k: self.peer.get(k) for k in
                                        ("node", "name", "address", "port", "version")},
                "status": self.status, "message": self.message,
                "needs_code": self.status == "accepted",
                "code": format_code(self.code) if zeigen else ""}


def _now() -> float:
    return time.time()


class Cluster:
    """Der Verbund aus Sicht eines Servers."""

    def __init__(self, data_dir: Path | str, host: str = "0.0.0.0", port: int = 8765,
                 hooks: Hooks | None = None, version: str = "",
                 transport: Callable[[dict[str, Any], str, bytes, float], bytes] | None = None,
                 ) -> None:
        self.data_dir = Path(data_dir)
        self.dir = self.data_dir / "cluster"
        self.host = host
        self.port = int(port)
        self.hooks = hooks or Hooks()
        self.version = version
        self._transport = transport or _http_post
        self._lock = threading.RLock()
        self._confirm_lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.dir.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            self.dir.chmod(0o700)
        self.node = self._load_node()
        self.state = self._load_json("state.json", {"enabled": False, "cluster": None,
                                                    "homes": {}})
        self.synced: dict[str, dict[str, str]] = self._load_json("sync.json", {})
        self.db = SharedDb(self.data_dir / SHARED_DB)
        self.discovered: dict[str, dict[str, Any]] = {}
        self.last_ok: dict[str, float] = {}
        self.loads: dict[str, dict[str, Any]] = {}
        self._hw: tuple[float, dict[str, Any]] = (0.0, {})
        self.invites_out: dict[str, Invite] = {}
        self.invites_in: dict[str, Invite] = {}
        self._nonces: dict[str, float] = {}
        self._activity: dict[str, float] = {}
        self._local_seen: dict[str, float] = {}
        self._seen_batch: set[str] = set()
        self._gens_done: dict[str, str] = {}
        self._orphans: dict[str, float] = {}
        self._moving: set[str] = set()
        self._assign_locks: dict[str, threading.Lock] = {}
        self._snapshots: dict[str, tuple[Path, str]] = {}
        self._snapshot_lock = threading.RLock()
        self._snapshot_times: dict[str, float] = {}
        self._snapshot_sources: dict[str, Path] = {}
        self._sweep_snapshots()
        self.notice = ""

    def _load_json(self, name: str, default: Any) -> Any:
        with contextlib.suppress(OSError, ValueError):
            daten = json.loads((self.dir / name).read_text(encoding="utf-8"))
            if isinstance(daten, type(default)):
                return daten
        return default

    def _save_json(self, name: str, data: Any) -> None:
        write_atomic(self.dir / name, json.dumps(data, ensure_ascii=False).encode())

    def _save(self) -> None:
        with self._lock:
            self._save_json("state.json", self.state)

    def _load_node(self) -> dict[str, str]:
        knoten = self._load_json("node.json", {})
        if not _NODE_RE.fullmatch(str(knoten.get("id", ""))):
            knoten = {"id": secrets.token_hex(16)}
        knoten["name"] = (socket.gethostname() or "aquaticy")[:60]
        self._save_json("node.json", knoten)
        return knoten

    @property
    def node_id(self) -> str:
        return str(self.node["id"])

    @property
    def enabled(self) -> bool:
        return bool(self.state.get("enabled"))

    @property
    def info(self) -> dict[str, Any] | None:
        return self.state.get("cluster") or None

    @property
    def joined(self) -> bool:
        return self.info is not None and not self.info.get("joining")

    @property
    def is_master(self) -> bool:
        return self.joined and (self.info or {}).get("master") == self.node_id

    @property
    def key(self) -> bytes:
        return _unb64(self.info["secret"]) if self.info else b""

    def members(self) -> list[dict[str, Any]]:
        return list(self.info.get("members", [])) if self.info else []

    def member(self, node: str) -> dict[str, Any] | None:
        return next((m for m in self.members() if m.get("node") == node), None)

    def peers(self) -> list[dict[str, Any]]:
        return [m for m in self.members() if m.get("node") != self.node_id]

    def alive(self, node: str) -> bool:
        if node == self.node_id:
            return True
        return _now() - self.last_ok.get(node, 0.0) < DEAD_AFTER

    def master_node(self) -> str:
        return str(self.info.get("master", "")) if self.info else ""

    @property
    def homes(self) -> dict[str, str]:
        return self.state.setdefault("homes", {})

    def lan_ready(self) -> bool:
        """Hoert der Server ueberhaupt auf das Netz (``--lan``)?"""
        return self.host not in ("127.0.0.1", "localhost", "::1")

    def start(self) -> None:
        """Startet Finden und Abgleich -- nur, wenn der Schalter an ist."""
        if not self.enabled or self._threads:
            return
        # 20.2.5: ein eigenes Ereignis je Start. Vorher hob clear() das Halt fuer noch laufende
        # Faeden wieder auf -- nach schnellem Aus und An glichen zwei nebeneinander ab.
        self._stop = threading.Event()
        if self.joined:
            with contextlib.suppress(Exception):
                self.db.install()
        for ziel, name in ((self._beacon_loop, "aquaticy-cluster-beacon"),
                           (self._listen_loop, "aquaticy-cluster-listen"),
                           (self._sync_loop, "aquaticy-cluster-sync")):
            faden = threading.Thread(target=ziel, name=name, daemon=True)
            faden.start()
            self._threads.append(faden)

    def stop(self) -> None:
        self._stop.set()
        self._threads = []

    def set_enabled(self, on: bool) -> None:
        with self._lock:
            self.state["enabled"] = bool(on)
            self._save()
        if on:
            self.start()
        else:
            self.stop()
            self.discovered.clear()

    def beacon(self) -> dict[str, Any]:
        return {"app": "aquaticy", "v": 1, "node": self.node_id, "name": self.node["name"],
                "port": self.port, "version": self.version,
                "cluster": (self.info or {}).get("id", "") if self.joined else "",
                "master": self.is_master}

    def _beacon_loop(self) -> None:
        sock, halt = None, self._stop
        while not halt.is_set():
            with contextlib.suppress(Exception):
                self.poll_answers()
            try:
                if sock is None:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                if self.lan_ready():
                    sock.sendto(json.dumps(self.beacon()).encode(),
                                ("255.255.255.255", DISCOVERY_PORT))
            except OSError:
                if sock is not None:
                    sock.close()
                sock = None
            halt.wait(BEACON_SECONDS)
        if sock is not None:
            sock.close()

    def _listen_loop(self) -> None:
        sock, halt = None, self._stop
        while not halt.is_set():
            try:
                if sock is None:
                    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    with contextlib.suppress(AttributeError, OSError):
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                    sock.bind(("", DISCOVERY_PORT))
                    sock.settimeout(1.0)
                daten, (adresse, _) = sock.recvfrom(2048)
            except TimeoutError:
                continue
            except OSError:
                if sock is not None:
                    sock.close()
                sock = None
                halt.wait(5.0)
                continue
            self.note_beacon(daten, adresse)
        if sock is not None:
            sock.close()

    def note_beacon(self, daten: bytes, adresse: str) -> None:
        """Merkt sich einen gefundenen Server. Fremdes und Kaputtes faellt raus."""
        if not lan_ip_ok(adresse):
            return
        try:
            from aquaticy.jsonutil import loads

            b = loads(daten[:2048])
        except (ValueError, RecursionError):
            return
        if not isinstance(b, dict) or b.get("app") != "aquaticy":
            return
        knoten = str(b.get("node", ""))
        if not _NODE_RE.fullmatch(knoten) or knoten == self.node_id:
            return
        try:
            port = int(b.get("port", 0))
        except (TypeError, ValueError):
            return
        if not 0 < port < 65536:
            return
        with self._lock:
            # 18.2.2: Ankuendigungen sind nicht signiert. Meldet sich dieselbe Kennung von
            # einer zweiten Adresse, ueberschreiben wir nicht still, sondern warnen.
            alt = self.discovered.get(knoten)
            if alt is not None and alt["address"] != adresse \
                    and _now() - alt["seen"] <= DISCOVERY_TTL:
                alt["conflict"] = True
                return
            if alt is None and len(self.discovered) >= MAX_FOUND:
                # 20.2.5: Vorher merkte sich der Server jede Meldung. Ein Geraet im Heimnetz
                # konnte mit erfundenen Kennungen den Speicher fuellen.
                self._alte_funde_weg()
                if len(self.discovered) >= MAX_FOUND:
                    return
            self.discovered[knoten] = {
                "node": knoten, "name": _anzeige(b.get("name"), 60), "address": adresse,
                "port": port, "version": _anzeige(b.get("version"), 40),
                "cluster": str(b.get("cluster", ""))[:64], "seen": _now(),
                "conflict": bool(alt and alt.get("conflict"))}

    def _alte_funde_weg(self) -> None:
        jetzt = _now()
        for knoten in [k for k, v in self.discovered.items()
                       if jetzt - v["seen"] > DISCOVERY_TTL]:
            self.discovered.pop(knoten, None)

    def found(self) -> list[dict[str, Any]]:
        mitglieder = {m.get("node") for m in self.members()}
        with self._lock:
            self._alte_funde_weg()
            return [dict(v, member=v["node"] in mitglieder)
                    for v in sorted(self.discovered.values(), key=lambda v: v["name"])]

    def _seen_nonce(self, nonce: str) -> bool:
        jetzt = _now()
        with self._lock:
            for alt in [n for n, t in self._nonces.items() if jetzt - t > 2 * CLOCK_SKEW]:
                self._nonces.pop(alt, None)
            if nonce in self._nonces:
                return True
            self._nonces[nonce] = jetzt
            return False

    def _wrap(self, key: bytes, op: str, args: dict[str, Any]) -> tuple[bytes, str]:
        nonce = secrets.token_hex(12)
        innen = json.dumps({"op": op, "ts": _now(), "n": nonce, "a": args}).encode()
        return json.dumps({"from": self.node_id,
                           "box": _b64(seal(key, innen, "rpc"))}).encode(), nonce

    def _unwrap(self, raw: bytes, key_for: Callable[[str], list[bytes]]
                ) -> tuple[str, str, dict, str, bytes]:
        try:
            from aquaticy.jsonutil import loads

            aussen = loads(raw)
            absender = str(aussen["from"])
            box = _unb64(aussen["box"])
        except (ValueError, RecursionError, KeyError, TypeError) as exc:
            raise ClusterError("Ungültige Nachricht.") from exc
        schluessel = key_for(absender)
        if not schluessel:
            raise ClusterError("Unbekannter Server.")
        innen: Any = None
        for key in schluessel:
            with contextlib.suppress(ClusterError):
                try:
                    innen = loads(unseal(key, box, "rpc"))
                except (ValueError, RecursionError) as exc:
                    raise ClusterError("Ungültige Nachricht.") from exc
                break
        if not isinstance(innen, dict):
            raise ClusterError("Nachricht ist nicht vom Verbund.")
        if abs(_now() - float(innen.get("ts", 0))) > CLOCK_SKEW:
            raise ClusterError("Die Uhren der Server gehen zu weit auseinander.")
        nonce = str(innen.get("n", ""))
        if not nonce or self._seen_nonce(nonce):
            raise ClusterError("Nachricht wiederholt.")
        args = innen.get("a")
        return (absender, str(innen.get("op", "")), args if isinstance(args, dict) else {},
                nonce, key)

    def _link_for(self, node: str) -> bytes:
        """18.2.2: Der Schluessel aus der Kopplung zwischen Master und *node* -- sonst leer.

        Den kennen nur diese beiden Server. Unter Mitgliedern gibt es keinen.
        """
        if not self.info:
            return b""
        if self.is_master:
            link = self.state.get("links", {}).get(node)
        elif node == self.master_node():
            link = self.state.get("link")
        else:
            link = None
        return _unb64(link) if link else b""

    def _member_keys(self, node: str) -> list[bytes]:
        """Nur der aktuelle Schluessel darf neue Anfragen authentifizieren.

        Ein entferntes Mitglied kennt den alten Gruppenschluessel und kann
        damit auch die Kennung eines verbliebenen Mitglieds vortaeuschen.
        Eine Uebergangsfrist wuerde den Widerruf deshalb wieder aushebeln.
        Bereits angenommene Aufrufe beantworten wir mit ihrem erfassten Key.

        18.2.2: Zwischen Master und Mitglied gilt *nur* der Schluessel aus der Kopplung.
        Vorher reichte der Gruppenschluessel, und "from" ist nur ein Textfeld: Jedes
        Mitglied konnte sich als Master ausgeben (members, kick, rekey ...) oder beim
        Master ein anderes Mitglied abmelden (leave).
        """
        if not self.info or self.member(node) is None:
            return []
        link = self._link_for(node)
        return [link] if link else [self.key]

    def call(self, node: str, op: str, args: dict[str, Any] | None = None,
             timeout: float = 10.0, key: bytes = b"") -> dict[str, Any]:
        """Ein verschluesselter Aufruf bei einem anderen Mitglied."""
        ziel = self.member(node)
        if ziel is None:
            raise ClusterError("Kein Mitglied.")
        schluessel = key or self._link_for(node) or self.key
        body, nonce = self._wrap(schluessel, op, args or {})
        antwort = self._transport(ziel, "/cluster/rpc", body, timeout)
        daten = json.loads(unseal(schluessel, antwort, f"reply:{nonce}"))
        if isinstance(daten, dict) and daten.get("error"):
            raise ClusterError(str(daten["error"]))
        self.last_ok[node] = _now()
        return daten if isinstance(daten, dict) else {}

    def handle_rpc(self, raw: bytes, source_ip: str) -> bytes:
        """Beantwortet einen verschluesselten Aufruf. Antwort: verschluesselt."""
        if not self.joined or not lan_ip_ok(source_ip):
            raise ClusterError("Kein Verbund.")
        absender, op, args, nonce, key = self._unwrap(raw, self._member_keys)
        self.last_ok[absender] = _now()
        link = self._link_for(absender)
        gekoppelt = bool(link) and hmac.compare_digest(key, link)
        try:
            ergebnis = self._dispatch(absender, op, args, gekoppelt)
        except ClusterError as exc:
            ergebnis = {"error": str(exc)}
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
            ergebnis = {"error": f"{type(exc).__name__} beim Bearbeiten von „{op}“."}
        return seal(key, json.dumps(ergebnis).encode(), f"reply:{nonce}")

    def _dispatch(self, absender: str, op: str, args: dict[str, Any],
                  gekoppelt: bool = False) -> dict[str, Any]:
        # 18.2.2: Master ist nur, wer den Schluessel aus der Kopplung mit uns hat.
        vom_master = absender == self.master_node() and gekoppelt
        if op == "ping":
            if self.is_master:
                jetzt = _now()
                for user in args.get("seen", [])[:5000]:
                    if _USER_RE.fullmatch(str(user)):
                        self._activity[str(user)] = jetzt
            if isinstance(args.get("load"), dict):
                self.loads[absender] = args["load"]
            antwort = {"load": self.my_load(), "version": self.version}
            if self.is_master:
                antwort["members"] = self.public_info()
                antwort["homes"] = dict(self.homes)
            return antwort
        if op == "members" and vom_master:
            self._take_members(args.get("cluster"), args.get("homes"))
            return {"ok": True}
        if op == "assign" and self.is_master:
            user = str(args.get("user", ""))
            if not _USER_RE.fullmatch(user):
                raise ClusterError("Ungültiges Konto.")
            return {"node": self.assign(user)}
        if op == "dblog":
            return self.db.changes(int(args.get("since", 0)))
        if op == "gens":
            return {"gens": self.my_generations()}
        if op == "manifest":
            return {"files": manifest(self._user_dir(args.get("user")))}
        if op == "file":
            return self._serve_file(args)
        if op == "release" and vom_master:
            user = str(args.get("user", ""))
            return {"ok": self._release(user)}
        if op == "pull" and vom_master:
            user, von = str(args.get("user", "")), str(args.get("from", ""))
            self.sync_user(user, von, force=True)
            return {"ok": True}
        if op == "adopt" and vom_master:
            user = str(args.get("user", ""))
            with self._lock:
                if self.homes.get(user) != self.node_id:
                    return {"ok": False}
                self._moving.discard(user)
            with contextlib.suppress(Exception):
                self.hooks.adopt(user)
            return {"ok": True}
        if op == "rootlist" and self.is_master:
            return {"files": self._root_files()}
        if op == "rootfile" and self.is_master:
            return self._serve_root(args)
        if op == "leave" and self.is_master and gekoppelt:
            self.remove(absender, notify=False)
            return {"ok": True}
        if op == "rekey" and vom_master:
            self._take_rekey(args)
            return {"ok": True}
        if op == "kick" and vom_master:
            threading.Thread(target=self._leave_local, daemon=True).start()
            return {"ok": True}
        raise ClusterError("Unbekannter Aufruf.")

    def my_load(self) -> dict[str, Any]:
        try:
            last = dict(self.hooks.load() or {})
        except Exception:
            last = {}
        with contextlib.suppress(OSError, AttributeError):
            last["cpu"] = round(os.getloadavg()[0] / max(1, os.cpu_count() or 1), 3)
        last["hw"] = self.my_hardware()
        return last

    def my_hardware(self) -> dict[str, Any]:
        """Die Hardware dieses Rechners -- gemerkt fuer HW_SECONDS."""
        gemessen, hw = self._hw
        if _now() - gemessen < HW_SECONDS:
            return hw
        try:
            hw = hardware(self.hooks.hardware() or {})
        except Exception:
            hw = hardware({})
        self._hw = (_now(), hw)
        return hw

    def hw_of(self, node: str) -> dict[str, Any]:
        """Die gepruefte Hardware von *node* -- leer gilt als "unbekannt"."""
        if node == self.node_id:
            return self.my_hardware()
        return hardware((self.loads.get(node) or {}).get("hw"))

    def roles(self) -> dict[str, str]:
        """Wer was macht (11.3.2 Sol): "modelle" oder "website", je lebendem Server.

        Modell-Server sind die, die lokale Modelle gut koennen: eine Grafikkarte
        mit genug Speicher oder viel Arbeitsspeicher, und Ollama mit mindestens
        einem Modell. Wer weniger als MODEL_ROLE_SHARE der staerksten Leistung
        bringt, bedient nur die Website -- ein schwacher Rechner bekommt keine
        Konten mit lokalen Modellen. Kann keiner Modelle, sind alle "website".
        """
        lebendig = [m["node"] for m in self.members() if self.alive(m["node"])]
        macht = {n: model_power(self.hw_of(n)) for n in lebendig}
        beste = max(macht.values(), default=0.0)
        return {n: "modelle" if beste > 0 and macht[n] >= beste * MODEL_ROLE_SHARE
                else "website" for n in lebendig}

    def _wants_models(self, user: str) -> bool:
        if not user:
            return False
        try:
            return bool(self.hooks.wants_models(user))
        except Exception:
            return False

    def score(self, node: str) -> float:
        """Je kleiner, desto freier. Laufende Antworten zaehlen am meisten."""
        last = self.my_load() if node == self.node_id else self.loads.get(node, {})
        jetzt = _now()
        aktiv = sum(1 for u, n in list(self.homes.items())
                    if n == node and jetzt - self._activity.get(u, 0) < IDLE_SECONDS)

        return (2.0 * _zahl(last.get("runs"), 100_000) + aktiv
                + 2.0 * _zahl(last.get("cpu"), 1_000))

    def least_loaded(self, user: str = "") -> str:
        """Der Server, der ein Konto jetzt am besten bedient (11.3.2 Sol nach Staerke).

        Ein Konto mit lokalen Modellen geht nur auf Modell-Server, dorthin, wo
        die Last im Verhaeltnis zur Modell-Leistung am kleinsten ist. Alle
        anderen Konten sind Website-Arbeit: vor allem die Website-Server, nach
        ihrer Staerke; ein Modell-Server zaehlt dafuer hoechstens halb so stark
        wie der beste Website-Server. So bleibt seine Kraft fuer die Modelle.
        """
        lebendig = [m["node"] for m in self.members() if self.alive(m["node"])]
        if not lebendig:
            return self.node_id
        rollen = self.roles()
        if self._wants_models(user):
            kandidaten = [n for n in lebendig if rollen.get(n) == "modelle"] or lebendig
            kraft = {n: model_power(self.hw_of(n)) for n in kandidaten}
        else:
            kandidaten = lebendig
            kraft = {n: web_power(self.hw_of(n)) for n in kandidaten}
            web = [kraft[n] for n in kandidaten if rollen.get(n) != "modelle"]
            if web:
                deckel = max(web) * WEB_ON_MODEL_SHARE
                for n in kandidaten:
                    if rollen.get(n) == "modelle":
                        kraft[n] = min(kraft[n], deckel)

        bekannt = [k for k in kraft.values() if k > 0]
        mittel = sum(bekannt) / len(bekannt) if bekannt else 1.0

        return min(kandidaten, key=lambda n: ((self.score(n) + 1.0) / (kraft[n] or mittel),
                                              n != self.master_node(), n))

    def misplaced(self, user: str, node: str) -> bool:
        """Braucht das Konto Modelle, sitzt aber auf einem reinen Website-Server?"""
        rollen = self.roles()
        return (self._wants_models(user) and rollen.get(node) == "website"
                and "modelle" in rollen.values())

    def assign(self, user: str) -> str:
        """Der Heimserver eines Kontos (nur der Master entscheidet)."""
        with self._lock:
            schloss = self._assign_locks.setdefault(user, threading.Lock())
        with schloss:
            jetzt = _now()
            zuletzt = self._activity.get(user, 0.0)
            self._activity[user] = jetzt
            jetzt_heim = self.homes.get(user, "")
            if self.split_on:
                if jetzt_heim == self.node_id:
                    return jetzt_heim
                if jetzt_heim and self.alive(jetzt_heim):
                    return self._move(user, jetzt_heim, self.node_id)
                if jetzt_heim:
                    return jetzt_heim
                self._set_home(user, self.node_id)
                return self.node_id
            if jetzt_heim and self.alive(jetzt_heim):
                falsch = self.misplaced(user, jetzt_heim)
                if jetzt - zuletzt < IDLE_SECONDS and not falsch:
                    return jetzt_heim
                bester = self.least_loaded(user)
                if bester == jetzt_heim or (
                        not falsch and self.score(jetzt_heim) - self.score(bester) < 1.0):
                    return jetzt_heim
                return self._move(user, jetzt_heim, bester)
            if jetzt_heim:
                return jetzt_heim
            bester = self.least_loaded(user)

            quelle = jetzt_heim or self.master_node()
            if quelle and quelle != bester and self.alive(quelle):
                return self._move(user, quelle, bester)
            self._set_home(user, bester)
            return bester

    def _move(self, user: str, alt: str, neu: str) -> str:
        """Gibt ein Konto von *alt* an *neu*: abgeben, nachziehen, umschreiben."""
        try:
            if alt == self.node_id:
                if not self._release(user):
                    return alt
            elif not self.call(alt, "release", {"user": user}).get("ok"):
                return alt
            if neu == self.node_id:
                self.sync_user(user, alt, force=True)
            else:
                self.call(neu, "pull", {"user": user, "from": alt}, timeout=300.0)
        except (ClusterError, OSError, ValueError, sqlite3.Error):
            self._set_home(user, alt)
            return alt
        self._set_home(user, neu)
        return neu

    def _set_home(self, user: str, node: str) -> None:
        with self._lock:
            self.homes[user] = node
            self._moving.discard(user)
            self._save()
        if node == self.node_id:
            with contextlib.suppress(Exception):
                self.hooks.adopt(user)
        self.broadcast()
        if node != self.node_id:
            with contextlib.suppress(ClusterError, OSError, ValueError):
                self.call(node, "adopt", {"user": user})

    def _release(self, user: str) -> bool:
        if not _USER_RE.fullmatch(user):
            return False
        with self._lock:
            self._moving.add(user)
        try:
            frei = bool(self.hooks.release(user))
        except Exception:
            frei = False
        if not frei:
            with self._lock:
                self._moving.discard(user)
        return frei

    def is_home(self, user: str) -> bool:
        """Darf dieser Server das Konto gerade bedienen?"""
        if not self.joined:
            return True
        if user in self._moving:
            return False
        heim = self.homes.get(user, "")
        if heim:
            return heim == self.node_id
        return self.is_master

    def home_for(self, user: str) -> str:
        """Wo ein Konto bedient wird -- aus Sicht des Eingangs."""
        jetzt = _now()
        zuletzt = self._local_seen.get(user, 0.0)
        self._local_seen[user] = jetzt
        with self._lock:
            self._seen_batch.add(user)
        heim = self.homes.get(user, "")
        if (heim and self.alive(heim) and jetzt - zuletzt < IDLE_SECONDS / 2
                and (not self.split_on or heim == self.master_node())):
            return heim
        if self.is_master:
            return self.assign(user)
        try:
            heim = str(self.call(self.master_node(), "assign", {"user": user},
                                 timeout=320.0).get("node", ""))
        except (ClusterError, OSError, ValueError):
            if heim:
                return heim
            raise ClusterError("Der Master ist nicht erreichbar; Heimserver unbekannt.") from None
        if self.member(heim) is None:
            raise ClusterError("Der zugeteilte Heimserver ist kein Mitglied.")
        with self._lock:
            self.homes[user] = heim
        return heim

    def forget_home(self, user: str) -> None:
        self._local_seen.pop(user, None)

    def split(self) -> dict[str, Any]:
        """Die Einstellung "Serverlast aufteilen" -- steht in der Mitgliederliste."""
        roh = (self.info or {}).get("split")
        return dict(roh) if isinstance(roh, dict) else {}

    @property
    def split_on(self) -> bool:
        return self.joined and bool(self.split().get("on"))

    def set_split(self, on: bool, model: str = "") -> None:
        """Master: schaltet das Aufteilen eines Modells an oder aus."""
        if not self.is_master:
            raise ClusterError("Die Serverlast teilt nur der Master auf.")
        if on and len(self.members()) < 2:
            raise ClusterError("Dafür braucht der Verbund mindestens zwei Server.")
        with self._lock:
            info = self.state["cluster"]
            alt = info.get("split") if isinstance(info.get("split"), dict) else {}
            info["split"] = {"on": bool(on),
                             "model": str(model or alt.get("model") or "")[:200],
                             "at": _now(),

                             "llama": str(alt.get("llama") or "")[:20]}
            info["version"] = int(info.get("version", 0)) + 1
            self._save()
        self.broadcast()
        if on:
            threading.Thread(target=self.gather_on_master, name="aquaticy-cluster-gather",
                             daemon=True).start()

    def set_split_llama(self, tag: str) -> None:
        """Master: die Fassung von llama.cpp, die alle Server laden (11.0.0 Luna).

        llama.cpp verlangt auf allen Servern dieselbe Fassung. Sie steht in der
        Einstellung und kommt so mit der Mitgliederliste zu jedem Server.
        """
        from aquaticy.llamacpp import TAG_RE

        if not self.is_master:
            raise ClusterError("Die Fassung von llama.cpp wählt der Master.")
        if not TAG_RE.fullmatch(str(tag or "")):
            raise ClusterError("Unbekannte Fassung von llama.cpp.")
        with self._lock:
            info = self.state["cluster"]
            alt = info.get("split") if isinstance(info.get("split"), dict) else {}
            if not alt.get("on") or alt.get("llama") == tag:
                return
            info["split"] = {**alt, "llama": str(tag)}
            info["version"] = int(info.get("version", 0)) + 1
            self._save()
        self.broadcast()

    def gather_on_master(self) -> None:
        """Holt alle Konten zum Master -- dort laeuft das verteilte Modell.

        Ein Konto, auf dessen Server gerade eine Antwort laeuft, bleibt, wo es
        ist; es zieht mit der naechsten Anfrage um (siehe assign).
        """
        for user, node in list(self.homes.items()):
            if self._stop.is_set() or not self.split_on:
                return
            if node == self.node_id or not self.alive(node):
                continue
            with self._runtime_lock(user), contextlib.suppress(
                    ClusterError, OSError, ValueError, sqlite3.Error):
                if self.homes.get(user) == node:
                    self._move(user, node, self.node_id)

    def tunnel_request(self, node: str) -> tuple[bytes, bytes, bytes]:
        """Master: die angemeldete Bitte um einen Tunnel zu *node*.

        Angemeldet wird mit dem Schluessel aus der Kopplung mit genau diesem
        Server -- den kennt kein anderes Mitglied. Returns: (Koerper der
        Anfrage, Zufall des Masters, Schluessel).
        """
        if not self.is_master:
            raise ClusterError("Tunnel öffnet nur der Master.")
        link = self.state.get("links", {}).get(node)
        if not link:
            raise ClusterError("Zu diesem Server fehlt der Schlüssel aus der Kopplung. "
                               "Verbinde ihn neu.")
        schluessel = _unb64(link)
        zufall = os.urandom(16)
        body, _ = self._wrap(schluessel, "tunnel", {"c": _b64(zufall)})
        return body, zufall, schluessel

    def open_tunnel(self, raw: bytes, source_ip: str) -> tuple[bytes, bytes]:
        """Mitglied: prueft eine Bitte um einen Tunnel. Returns (Schluessel, Zufall).

        Nur im Aufteil-Modus, nur aus dem eigenen Netz, nur vom Master und nur
        mit dem Schluessel aus der Kopplung. Zeitstempel und Nonce schuetzen
        gegen Wiederholen.
        """
        if not self.split_on or self.is_master or not lan_ip_ok(source_ip):
            raise ClusterError("Kein Tunnel.")
        link = self.state.get("link")
        if not link:
            raise ClusterError("Kein Schlüssel aus der Kopplung.")
        schluessel = _unb64(link)
        master = self.master_node()
        _, op, args, _, _ = self._unwrap(
            raw, lambda absender: [schluessel] if absender == master else [])
        zufall = _unb64(args.get("c"))
        if op != "tunnel" or len(zufall) != 16:
            raise ClusterError("Ungültige Anfrage.")
        return schluessel, zufall

    def public_info(self) -> dict[str, Any]:
        """Die Mitgliederliste ohne Schluessel -- die gehen nur ueber "rekey"."""
        info = dict(self.info or {})
        info.pop("secret", None)
        info.pop("previous", None)
        return info

    def broadcast(self) -> None:
        """Der Master verteilt Mitglieder und Zuteilung an alle."""
        if not self.is_master:
            return
        for m in self.peers():
            with contextlib.suppress(ClusterError, OSError, ValueError):
                self.call(m["node"], "members", {"cluster": self.public_info(),
                                                 "homes": dict(self.homes)}, timeout=5.0)

    def _take_members(self, info: Any, homes: Any) -> None:
        if not isinstance(info, dict) or not self.info:
            return
        if info.get("id") != self.info.get("id"):
            return
        if int(info.get("version", 0)) < int(self.info.get("version", 0)):
            return
        if not any(m.get("node") == self.node_id for m in info.get("members", [])):
            threading.Thread(target=self._leave_local, daemon=True).start()
            return
        with self._lock:
            neu = dict(info)
            neu.pop("joining", None)

            neu["secret"] = self.info["secret"]
            neu.pop("previous", None)
            self.state["cluster"] = neu
            abgegeben: list[str] = []
            angenommen: list[str] = []
            if isinstance(homes, dict):
                neue = {str(u): str(n) for u, n in homes.items() if _USER_RE.fullmatch(str(u))}

                abgegeben = [u for u, n in self.homes.items()
                             if n == self.node_id and neue.get(u, n) != self.node_id]
                angenommen = [u for u, n in neue.items()
                              if n == self.node_id and self.homes.get(u) != self.node_id]
                self.state["homes"] = neue
            self._save()
        for user in abgegeben:
            threading.Thread(target=self._release_quietly, args=(user,), daemon=True).start()
        for user in angenommen:
            threading.Thread(target=self._adopt_quietly, args=(user,), daemon=True).start()

    def _runtime_lock(self, user: str) -> threading.Lock:
        with self._lock:
            return self._assign_locks.setdefault(user, threading.Lock())

    def _adopt_quietly(self, user: str) -> None:
        with self._runtime_lock(user):
            with self._lock:
                if self._stop.is_set() or self.homes.get(user) != self.node_id:
                    return
            with contextlib.suppress(Exception):
                self.hooks.adopt(user)

    def _release_quietly(self, user: str) -> None:
        """Gibt ein Konto ab, das der Master woanders hinlegt -- notfalls spaeter.

        Laeuft hier gerade ein Chat, lehnt release ab. Dann wird es wieder
        versucht, bis es klappt, das Konto wieder hier wohnt oder der Verbund
        stoppt (9.6.8 Ultra) -- sonst liefen VM und Sitzung ewig weiter.
        """
        pause = RELEASE_RETRY_FIRST
        while not self._stop.is_set():
            with self._runtime_lock(user):
                with self._lock:
                    if self._stop.is_set() or self.homes.get(user) == self.node_id:
                        return
                try:
                    if self.hooks.release(user):
                        return
                except Exception:
                    pass
            with self._lock:
                if self.homes.get(user) == self.node_id:
                    return
            self._stop.wait(pause)
            pause = min(pause * 2, RELEASE_RETRY_MAX)

    def failover(self, node: str) -> int:
        """Master: die Konten eines ausgefallenen Servers auf die anderen verteilen.

        Bewusst ein Knopf, keine Automatik (9.6.8 Sol): die Kopien auf den
        anderen Servern koennen ein paar Sekunden hinter dem ausgefallenen
        zurueckliegen. Ob das in Kauf genommen wird, entscheidet ein Mensch,
        der weiss, dass der Server wirklich aus ist. Kommt er zurueck, gibt er
        die Konten ab (siehe _take_members). Returns: wie viele Konten.
        """
        if not self.is_master:
            raise ClusterError("Konten übernehmen kann nur der Master.")
        if node == self.node_id or self.member(node) is None:
            raise ClusterError("Diesen Server gibt es im Verbund nicht.")
        if self.alive(node):
            raise ClusterError("Der Server antwortet noch — eine Übernahme ist nicht nötig.")
        verteilt: list[tuple[str, str]] = []
        with self._lock:
            for user in [u for u, n in list(self.homes.items()) if n == node]:
                ziel = self.least_loaded()
                if ziel == node or not self.alive(ziel):
                    continue
                self.homes[user] = ziel
                self._moving.discard(user)
                verteilt.append((user, ziel))
            self._save()
        self.broadcast()
        for user, ziel in verteilt:
            if ziel == self.node_id:
                with contextlib.suppress(Exception):
                    self.hooks.adopt(user)
            else:
                with contextlib.suppress(ClusterError, OSError, ValueError):
                    self.call(ziel, "adopt", {"user": user})
        return len(verteilt)

    def remove(self, node: str, notify: bool = True) -> None:
        """Master: nimmt einen Server aus dem Verbund.

        20.2.5: Vorher holt der Master die Konten, die dort wohnen. Sonst fehlte alles, was
        seit dem letzten Abgleich dazukam -- und der entfernte Server hatte den neueren Stand.
        """
        if not self.is_master or node == self.node_id:
            return
        if self.alive(node):
            for user in [u for u, n in list(self.homes.items()) if n == node]:
                with self._runtime_lock(user), contextlib.suppress(
                        ClusterError, OSError, ValueError, sqlite3.Error):
                    if self.homes.get(user) == node:
                        self._move(user, node, self.node_id)
        if notify:
            with contextlib.suppress(ClusterError, OSError, ValueError):
                self.call(node, "kick", {}, timeout=5.0)
        with self._lock:
            info = self.state["cluster"]
            info["members"] = [m for m in info["members"] if m.get("node") != node]
            info["version"] = int(info.get("version", 0)) + 1
            for user in [u for u, n in self.homes.items() if n == node]:
                self.homes.pop(user, None)
            self.state.get("links", {}).pop(node, None)
            self._save()
        self.broadcast()
        self._rekey()

    def _rekey(self) -> None:
        """Master: neuer Verbundschluessel, nachdem ein Server gegangen ist.

        Jedes verbliebene Mitglied bekommt ihn verschluesselt mit seinem eigenen
        Verbindungsschluessel aus dem Schluesseltausch -- den kennt der
        entfernte Server nicht, auch wenn er den alten Verbundschluessel hat.
        """
        neu = secrets.token_bytes(32)
        links = self.state.get("links", {})
        for m in self.peers():
            link = links.get(m["node"])
            if not link:
                continue
            with contextlib.suppress(ClusterError, OSError, ValueError):
                self.call(m["node"], "rekey",
                          {"box": _b64(seal(_unb64(link), neu, "rekey"))}, timeout=5.0)
        with self._lock:
            info = self.state["cluster"]
            info.pop("previous", None)
            info["secret"] = _b64(neu)
            self._save()

    def _take_rekey(self, args: dict[str, Any]) -> None:
        link = self.state.get("link")
        if not link or not self.info:
            raise ClusterError("Kein Verbindungsschlüssel.")
        neu = unseal(_unb64(link), _unb64(args.get("box")), "rekey")
        if len(neu) != 32:
            raise ClusterError("Ungültiger Schlüssel.")
        with self._lock:
            info = self.state["cluster"]
            info.pop("previous", None)
            info["secret"] = _b64(neu)
            self._save()

    def leave(self) -> None:
        """Verlaesst den Verbund. Die Daten bleiben als eigener Bestand hier."""
        if not self.info:
            return
        if self.is_master:
            for m in self.peers():
                with contextlib.suppress(ClusterError, OSError, ValueError):
                    self.call(m["node"], "kick", {}, timeout=5.0)
        else:
            with contextlib.suppress(ClusterError, OSError, ValueError):
                # Der Master holt vorher noch die Konten von hier -- das dauert.
                self.call(self.master_node(), "leave", {}, timeout=120.0)
        self._leave_local()

    def _leave_local(self) -> None:
        with self._lock:
            self.state["cluster"] = None
            self.state["homes"] = {}
            self.state.pop("links", None)
            self.state.pop("link", None)
            self._save()
            self.synced = {}
            self._save_json("sync.json", {})
        with contextlib.suppress(Exception):
            self.db.uninstall()
        self.notice = "Dieser Server arbeitet wieder allein."
        print("  [Verbund] Dieser Server ist nicht mehr im Verbund und arbeitet allein.")

    def _sync_loop(self) -> None:
        runde, halt = 0, self._stop
        while not halt.wait(SYNC_SECONDS):
            if not self.joined:
                continue
            runde += 1
            try:
                self.sync_once(full=runde % 3 == 0)
            except Exception as exc:  # pragma: no cover
                print(f"  [Verbund] Abgleich: {type(exc).__name__}: {exc}")
            if runde % 1200 == 0:
                with contextlib.suppress(Exception):
                    self.db.prune()

    def sync_once(self, full: bool = True) -> None:
        """Ein Durchgang: Lebenszeichen, Datenbank, Profilordner."""
        with contextlib.suppress(Exception):
            self.db.install()
        with self._lock:
            gesehen, self._seen_batch = list(self._seen_batch), set()
        for m in self.peers():
            knoten = m["node"]
            try:
                antwort = self.call(knoten, "ping", {"load": self.my_load(),
                                                     "seen": gesehen}, timeout=5.0)
            except (ClusterError, OSError, ValueError):
                continue
            if isinstance(antwort.get("load"), dict):
                self.loads[knoten] = antwort["load"]
            if knoten == self.master_node() and antwort.get("members") \
                    and self._link_for(knoten):
                self._take_members(antwort.get("members"), antwort.get("homes"))
            if not self.joined:
                return
            try:
                self.pull_db(knoten)
            except (ClusterError, OSError, ValueError, sqlite3.Error) as exc:
                self.notice = f"Abgleich mit {m.get('name') or knoten[:8]}: {exc}"
        if full:
            for m in self.peers():
                if self.alive(m["node"]):
                    self.pull_files(m["node"])
            self._sweep_orphans()
            self._sweep_snapshots()
    def pull_db(self, node: str) -> int:
        gesamt = 0
        for _ in range(200):
            seit = self.db.cursor(node)
            daten = self.call(node, "dblog", {"since": seit}, timeout=15.0)
            eintraege = daten.get("entries") or []
            if seit and daten.get("oldest") and int(daten["oldest"]) > seit + 1 and eintraege:
                self.notice = ("Ein Server war zu lange weg; ältere Änderungen fehlen. "
                               "Am sichersten: neu verbinden.")
            if not eintraege:
                break
            gesamt += self.db.apply(node, eintraege)
            if len(eintraege) < LOG_BATCH:
                break
        return gesamt

    def my_generations(self) -> dict[str, str]:
        """Stand der Konten, fuer die dieser Server zustaendig ist.

        Kurz zwischengespeichert: bei zehn Servern fragen neun im selben Takt.
        """
        with self._lock:
            alt = getattr(self, "_gens_cache", None)
            if alt is not None and _now() - alt[0] < 2.0:
                return dict(alt[1])
        out = self._generations()
        with self._lock:
            self._gens_cache = (_now(), out)
        return dict(out)

    def _generations(self) -> dict[str, str]:
        out: dict[str, str] = {}
        users = self.data_dir / "users"
        if not users.is_dir():
            return out
        for ordner in users.iterdir():
            user = ordner.name
            if not ordner.is_dir() or not _USER_RE.fullmatch(user):
                continue
            heim = self.homes.get(user, "")
            if heim == self.node_id or (not heim and self.is_master):
                out[user] = generation(manifest(ordner))
        return out

    def pull_files(self, node: str) -> None:
        try:
            stände = self.call(node, "gens", {}, timeout=30.0).get("gens") or {}
        except (ClusterError, OSError, ValueError):
            return
        for user, gen in stände.items():
            if not _USER_RE.fullmatch(str(user)) or self.homes.get(user) == self.node_id:
                continue
            if self._gens_done.get(user) == gen:
                continue
            with contextlib.suppress(ClusterError, OSError, ValueError):
                self.sync_user(user, node)
                self._gens_done[user] = gen

    def _user_dir(self, user: Any) -> Path:
        user = str(user or "")
        if not _USER_RE.fullmatch(user):
            raise ClusterError("Ungültiges Konto.")
        return self.data_dir / "users" / user

    def sync_user(self, user: str, node: str, force: bool = False) -> None:
        """Spiegelt ein validiertes Manifest, ohne lokale Daten als Fehlerfolge zu loeschen."""
        if node == self.node_id or (self.homes.get(user) == self.node_id and not force):
            return
        ordner = self._user_dir(user)
        response = self.call(node, "manifest", {"user": user}, timeout=30.0)
        fern = response.get("files")
        if not isinstance(fern, dict):
            raise ClusterError("Der andere Server hat kein gültiges Profilverzeichnis gesendet.")
        for rel, sig in fern.items():
            if (not isinstance(rel, str) or not isinstance(sig, str)
                    or not re.fullmatch(r"[0-9]+:-?[0-9]+(?:\+[0-9]+:-?[0-9]+)?", sig)):
                raise ClusterError("Das Profilverzeichnis enthält ungültige Dateiangaben.")
            safe_rel(ordner, rel)
            if any(parent.as_posix() in fern for parent in Path(rel).parents
                   if parent != Path(".")):
                raise ClusterError("Das Profilverzeichnis enthält widersprüchliche Pfade.")
        bekannt = dict(self.synced.get(user, {}))
        for rel, sig in fern.items():
            if not force and bekannt.get(rel) == sig and (ordner / rel).is_file():
                continue
            ziel = safe_rel(ordner, rel)
            daten = self._fetch(node, {"user": user, "rel": rel, "sig": sig})
            if daten is None:
                if force:
                    raise ClusterError("Das Profil hat sich während der Übernahme geändert.")
                continue
            blocker = next((p for p in reversed([ziel, *ziel.parents])
                            if p != ordner and ordner in p.parents and p.is_file()), None)
            if blocker is None and ziel.is_dir():
                blocker = ziel
            backup = None
            if blocker is not None:
                backup = blocker.with_name(f"{_TMP_PREFIX}{secrets.token_hex(12)}")
                os.replace(blocker, backup)
            try:
                write_atomic(ziel, daten)
            except BaseException:
                if blocker is not None and backup is not None:
                    if blocker.is_dir():
                        shutil.rmtree(blocker)
                    os.replace(backup, blocker)
                raise
            if backup is not None:
                if backup.is_dir():
                    shutil.rmtree(backup)
                else:
                    backup.unlink()
            bekannt[rel] = sig
        if ordner.is_dir():
            for rel in list(manifest(ordner)):
                if rel not in fern:
                    with contextlib.suppress(OSError):
                        safe_rel(ordner, rel).unlink()
                    bekannt.pop(rel, None)
        with self._lock:
            self.synced[user] = {r: s for r, s in bekannt.items() if r in fern}
            self._save_json("sync.json", self.synced)

    def _fetch(self, node: str, args: dict[str, Any], op: str = "file") -> bytes | None:
        """Prueft Fortschritt, Endmarkierung und die angekuendigte Laenge jedes Transfers."""
        teile: list[bytes] = []
        versatz = 0
        transfer = secrets.token_hex(12)
        limit = 1_073_741_824
        exact = None
        if op == "file":
            sig = str(args.get("sig", ""))
            if not re.fullmatch(r"[0-9]+:-?[0-9]+(?:\+[0-9]+:-?[0-9]+)?", sig):
                raise ClusterError("Ungültige Dateikennung.")
            sizes = [int(part.split(":")[0]) for part in sig.split("+")]
            limit = min(limit, sum(sizes))
            exact = sizes[0] if len(sizes) == 1 else None
        while True:
            antwort = self.call(node, op, dict(args, offset=versatz, transfer=transfer),
                                timeout=60.0)
            if antwort.get("changed"):
                return None
            if type(antwort.get("eof")) is not bool or not isinstance(antwort.get("data"), str):
                raise ClusterError("Die Dateiübertragung hat ungültig geantwortet.")
            stueck = _unb64(antwort["data"])
            versatz += len(stueck)
            if versatz > limit:
                raise ClusterError("Die Dateiübertragung überschreitet die angekündigte Größe.")
            teile.append(stueck)
            if antwort["eof"]:
                if exact is not None and versatz != exact:
                    raise ClusterError("Die Datei wurde nicht vollständig übertragen.")
                return b"".join(teile)
            if not stueck:
                raise ClusterError("Die Dateiübertragung wurde ohne Endmarkierung abgebrochen.")

    @staticmethod
    def _transfer_key(key: str, args: dict[str, Any]) -> str:
        transfer = str(args.get("transfer", ""))
        if transfer and not re.fullmatch(r"[0-9a-f]{24}", transfer):
            raise ClusterError("Ungültige Übertragungskennung.")
        return f"{key}:{transfer}" if transfer else key

    def _serve_file(self, args: dict[str, Any]) -> dict[str, Any]:
        ordner = self._user_dir(args.get("user"))
        rel = str(args.get("rel", ""))
        pfad = safe_rel(ordner, rel)
        offset = int(args.get("offset", 0))
        key = self._transfer_key(f"{args.get('user')}/{rel}", args)
        with self._snapshot_lock:
            self._sweep_snapshots()
            snapshot = self._snapshots.get(key)
            if offset > 0 and snapshot and snapshot[1] == args.get("sig"):
                return self._chunk(pfad, key, snapshot[1], offset)
        sig = manifest(ordner).get(rel)
        if sig is None or (args.get("sig") and sig != args.get("sig")):
            return {"changed": True}
        return self._chunk(pfad, key, sig, int(args.get("offset", 0)))

    def _sweep_snapshots(self) -> None:
        with self._snapshot_lock:
            now = _now()
            expired = [key for key in self._snapshots
                       if now - self._snapshot_times.get(key, 0) >= SNAPSHOT_SECONDS
                       or (key in self._snapshot_sources
                           and not self._snapshot_sources[key].is_file())]
            for key in expired:
                path, _ = self._snapshots.pop(key)
                self._snapshot_times.pop(key, None)
                self._snapshot_sources.pop(key, None)
                with contextlib.suppress(OSError):
                    path.unlink()
            active = {path for path, _ in self._snapshots.values()}
            directory = self.dir / "tmp"
            if directory.is_dir():
                for path in directory.iterdir():
                    if re.fullmatch(r"[0-9a-f]{40}\.db", path.name) and path not in active:
                        with contextlib.suppress(OSError):
                            path.unlink()

    def _chunk(self, pfad: Path, schluessel: str, sig: str, versatz: int) -> dict[str, Any]:
        with self._snapshot_lock:
            self._sweep_snapshots()
            quelle = pfad
            abzug = self._snapshots.get(schluessel)
            if abzug is not None and abzug[1] == sig and versatz > 0:
                quelle = abzug[0]
            elif _is_sqlite(pfad):
                if abzug is None or abzug[1] != sig or not abzug[0].exists():
                    if schluessel not in self._snapshots and len(self._snapshots) >= MAX_SNAPSHOTS:
                        oldest = min(self._snapshots, key=lambda k: self._snapshot_times.get(k, 0))
                        old_path, _ = self._snapshots.pop(oldest)
                        self._snapshot_times.pop(oldest, None)
                        self._snapshot_sources.pop(oldest, None)
                        with contextlib.suppress(OSError):
                            old_path.unlink()
                    kennung = hashlib.sha1(schluessel.encode(), usedforsecurity=False).hexdigest()
                    ziel = self.dir / "tmp" / f"{kennung}.db"
                    snapshot_sqlite(pfad, ziel)
                    abzug = (ziel, sig)
                    self._snapshots[schluessel] = abzug
                    self._snapshot_times[schluessel] = _now()
                    self._snapshot_sources[schluessel] = pfad
                quelle = abzug[0]
            with quelle.open("rb") as datei:
                datei.seek(max(0, versatz))
                daten = datei.read(CHUNK)
                eof = datei.tell() >= os.fstat(datei.fileno()).st_size
            if eof and quelle != pfad:
                self._snapshots.pop(schluessel, None)
                self._snapshot_times.pop(schluessel, None)
                self._snapshot_sources.pop(schluessel, None)
                with contextlib.suppress(OSError):
                    quelle.unlink()
            return {"data": _b64(daten), "eof": eof}

    def _sweep_orphans(self) -> None:
        """Profilordner geloeschter Konten verschwinden auch auf den Kopien."""
        users = self.data_dir / "users"
        if not users.is_dir():
            return
        bekannt = self.db.user_ids()
        if bekannt is None:
            # 20.2.5: Vorher galt eine gesperrte oder kaputte Datenbank als "keine Konten" --
            # nach einer Minute waren alle Kopien geloescht und kamen nicht wieder.
            self._orphans.clear()
            return
        jetzt = _now()
        for ordner in users.iterdir():
            user = ordner.name
            if (not ordner.is_dir() or not _USER_RE.fullmatch(user) or user in bekannt
                    or self.homes.get(user) == self.node_id or self.is_master):
                self._orphans.pop(user, None)
                continue
            seit = self._orphans.setdefault(user, jetzt)
            if jetzt - seit > 60.0:
                shutil.rmtree(ordner, ignore_errors=True)
                self._orphans.pop(user, None)
                self._gens_done.pop(user, None)
                self.synced.pop(user, None)

    def _root_files(self) -> list[str]:
        out = []
        for eintrag in self.data_dir.iterdir():
            if eintrag.is_file() and not eintrag.is_symlink() and not _ROOT_SKIP.search(
                    eintrag.name) and not _skip_name(eintrag.name):
                out.append(eintrag.name)
        return [*sorted(out), SHARED_DB]

    def _serve_root(self, args: dict[str, Any]) -> dict[str, Any]:
        name = str(args.get("name", ""))
        if name not in self._root_files():
            raise ClusterError("Unbekannte Datei.")
        pfad = self.data_dir / name
        key = self._transfer_key("@" + name, args)
        if name == SHARED_DB:
            return self._chunk(pfad, key, str(args.get("sig") or "join"),
                               int(args.get("offset", 0)))
        return self._chunk(pfad, key, "", int(args.get("offset", 0)))

    def complete_join(self) -> None:
        """Holt beim Beitritt alle gemeinsamen Daten und startet neu.

        Die bisherigen Daten dieses Servers wandern unter cluster/backup-<Zeit>
        -- geloescht wird nichts.
        """
        master = self.master_node()
        staging = self.dir / "staging"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        kennung = secrets.token_hex(4)
        names = self.call(master, "rootlist", {}, timeout=30.0).get("files", [])
        if not isinstance(names, list) or SHARED_DB not in names:
            raise ClusterError("Dem Beitritt fehlt die Datenbank des Masters.")
        for name in names:
            name = str(name)
            if (not name or "/" in name or "\\" in name or name.startswith(".")
                    or any(c in name for c in ':<>"|?*') or not name.isprintable()
                    or name.endswith((" ", "."))):
                continue
            daten = self._fetch(master, {"name": name, "sig": kennung}, op="rootfile")
            if daten is None:
                raise ClusterError("Eine Datei des Masters hat sich beim Beitritt geändert.")
            write_atomic(staging / name, daten)
        if not (staging / SHARED_DB).is_file():
            raise ClusterError("Die Datenbank des Masters wurde nicht vollständig übertragen.")
        db = SharedDb(staging / SHARED_DB)
        db.install()

        zeiger = db.cursors()
        zeiger.pop(self.node_id, None)
        zeiger[master] = db.last_seq()
        db.set_cursors(zeiger, clear_log=True)
        sicherung = self.dir / (f"backup-{time.strftime('%Y%m%d-%H%M%S')}-"
                                + secrets.token_hex(4))
        sicherung.mkdir(parents=True)
        originals: list[Path] = []
        installed: list[Path] = []
        previous = json.loads(json.dumps(self.state))
        previous_synced = self.synced
        try:
            for eintrag in list(self.data_dir.iterdir()):
                if eintrag.name in _NODE_LOCAL:
                    continue
                shutil.move(str(eintrag), str(sicherung / eintrag.name))
                originals.append(eintrag)
            for eintrag in list(staging.iterdir()):
                target = self.data_dir / eintrag.name
                shutil.move(str(eintrag), str(target))
                installed.append(target)
            users = self.data_dir / "users"
            if not users.exists():
                users.mkdir()
                installed.append(users)
            with self._lock:
                self.synced = {}
                self._save_json("sync.json", self.synced)
                self.state["cluster"].pop("joining", None)
                self.state["enabled"] = True
                self._save()
        except BaseException:
            self.state, self.synced = previous, previous_synced
            for target in reversed(installed):
                if target.exists():
                    shutil.move(str(target), str(staging / target.name))
            for original in reversed(originals):
                shutil.move(str(sicherung / original.name), str(original))
            raise
        shutil.rmtree(staging, ignore_errors=True)
        print(f"  [Verbund] Beigetreten. Die bisherigen Daten liegen unter {sicherung}.")
        self.hooks.restart()

    def invite(self, address: str, port: int) -> Invite:
        """Schickt eine Einladung an einen anderen Server."""
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        port = parse_port(port)
        if self.joined and not self.is_master:
            raise ClusterError("Einladen kann nur der Master des Verbunds.")
        if len(self.members()) >= MAX_NODES:
            raise ClusterError(f"Ein Verbund hat höchstens {MAX_NODES} Server.")
        if not self.lan_ready():
            raise ClusterError("Dieser Server ist nur lokal erreichbar. Starte ihn mit "
                               "„aquaticy web --lan“.")
        family = socket.AF_INET6 if ":" in self.host else socket.AF_INET
        address = resolve_address(address, family=family)
        with self._lock:
            if any(v.get("conflict") and v.get("address") == address
                   for v in self.discovered.values()):
                raise ClusterError("Unter dieser Kennung melden sich zwei Server. Prüfe dein "
                                   "Netz, bevor du verbindest.")
        kem = mlkem()
        privat = X25519PrivateKey.generate()
        oeffentlich = privat.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        einladung = Invite(id=secrets.token_hex(16), outgoing=True,
                           peer={"address": address, "port": int(port)})
        ziel = {"address": address, "port": int(port)}
        # 18.2.2: Erst nur die Festlegung (Hash), den Schluessel nennt der Master erst danach.
        antwort = _objekt(json.loads(self._transport(ziel, "/cluster/hello", json.dumps({
            "id": einladung.id, "node": self.node_id, "name": self.node["name"],
            "port": self.port, "version": self.version,
            "commit": _b64(pairing_commit(einladung.id, oeffentlich))}).encode(), 10.0)))
        if antwort.get("error"):
            raise ClusterError(str(antwort["error"]))
        fremd = _unb64(antwort.get("pub"))
        knoten = str(antwort.get("node", ""))
        if not _NODE_RE.fullmatch(knoten) or len(fremd) != 32:
            raise ClusterError("Der andere Server hat ungültig geantwortet.")
        if self.member(knoten) is not None:
            raise ClusterError("Dieser Server ist schon im Verbund.")
        # 19.0.0: ohne ML-KEM-Schluessel keine Kopplung -- kein stiller Rueckfall auf X25519.
        kem_pub = _unb64(antwort.get("kem"))
        if len(kem_pub) != KEM_PUB_BYTES:
            raise ClusterError("Der andere Server kann nicht quantensicher koppeln "
                               "(ML-KEM-1024 fehlt). Aktualisiere ihn auf Aquaticy 19.0.0.")
        try:
            kem_geteilt, kem_ct = kem.MLKEM1024PublicKey.from_public_bytes(
                kem_pub).encapsulate()
        except ValueError as exc:
            raise ClusterError("Der andere Server hat ungültig geantwortet.") from exc
        enthuellt = json.loads(self._transport(ziel, "/cluster/hello-reveal", json.dumps({
            "id": einladung.id, "pub": _b64(oeffentlich), "kem_ct": _b64(kem_ct)}).encode(),
            10.0))
        if not isinstance(enthuellt, dict) or enthuellt.get("ok") is not True:
            raise ClusterError(str((enthuellt or {}).get("error")
                                   or "Der andere Server hat die Kopplung abgebrochen."))
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

        geteilt = privat.exchange(X25519PublicKey.from_public_bytes(fremd))
        einladung.key, einladung.code, einladung.code_back = pairing_secrets(
            geteilt, kem_geteilt, pairing_transcript(einladung.id, oeffentlich, fremd, kem_pub),
            kem_ct)
        einladung.peer.update(node=knoten, name=_anzeige(antwort.get("name"), 60),
                              version=_anzeige(antwort.get("version"), 40))
        with self._lock:
            self.invites_out[einladung.id] = einladung
        threading.Thread(target=self._watch_invite, args=(einladung,), daemon=True).start()
        return einladung

    def _watch_invite(self, einladung: Invite) -> None:
        """Fragt nach, bis der andere Server im Terminal geantwortet hat."""
        ziel = {"address": einladung.peer["address"], "port": einladung.peer["port"]}
        while einladung.status == "pending" and not self._stop.is_set():
            if _now() - einladung.created > INVITE_SECONDS:
                einladung.status = "expired"
                einladung.message = "Keine Antwort — die Einladung ist abgelaufen."
                return
            time.sleep(2.0)
            try:
                antwort = json.loads(self._transport(ziel, "/cluster/hello-status",
                                                     json.dumps({"id": einladung.id}).encode(),
                                                     10.0))
            except (OSError, ValueError, ClusterError):
                continue
            if not isinstance(antwort, dict):
                continue  # 19.0.1: sonst starb der Beobachter still (AttributeError)
            status = str(antwort.get("status", ""))
            if status == "accepted":
                einladung.status = "accepted"
                einladung.message = ("Angenommen. Gib jetzt den Code ein, den der andere "
                                     "Server im Terminal zeigt.")
            elif status == "failed":
                einladung.status = "failed"
                einladung.message = ("Auf dem anderen Server stimmte der Code nicht. Die "
                                     "Server werden nicht verbunden.")
            elif status in ("denied", "expired"):
                einladung.status = "denied" if status == "denied" else "expired"
                einladung.message = ("Der andere Server hat abgelehnt." if status == "denied"
                                     else "Die Einladung ist abgelaufen.")

    def confirm(self, invite_id: str, code: str) -> Invite:
        """Master: Code vom anderen Server pruefen -- und erst dann Daten freigeben."""

        with self._confirm_lock:
            return self._confirm(invite_id, code)

    def _confirm(self, invite_id: str, code: str) -> Invite:
        if not self.enabled:
            raise ClusterError("Der Server-Verbund ist ausgeschaltet.")
        if self.info and not self.is_master:
            raise ClusterError("Verbinden kann nur der Master des Verbunds.")
        with self._lock:
            einladung = self.invites_out.get(str(invite_id))
        if einladung is None:
            raise ClusterError("Diese Einladung gibt es nicht mehr.")
        einladung.expire()
        if einladung.status == "expired":
            raise ClusterError("Die Einladung ist abgelaufen.")
        if einladung.status != "accepted":
            raise ClusterError("Der andere Server hat noch nicht angenommen.")
        eingabe = _ziffern(code)
        # 18.2.2: der Code, den der ANDERE Server zeigt -- nicht der eigene. Ohne zweiten Code
        # (nie ausgehandelt) passt keine Eingabe, auch keine leere.
        if not einladung.code_back or not hmac.compare_digest(
                eingabe.encode("utf-8"), einladung.code_back.encode("ascii")):
            einladung.tries += 1
            if einladung.tries >= CODE_TRIES:
                einladung.status = "failed"
                einladung.message = "Dreimal ein falscher Code — die Einladung ist verfallen."
            raise ClusterError("Der Code stimmt nicht.")
        with self._lock:
            if not self.info:
                self.state["cluster"] = {
                    "id": secrets.token_hex(12), "master": self.node_id,
                    "secret": _b64(secrets.token_bytes(32)), "version": 1,
                    "members": [{"node": self.node_id, "name": self.node["name"],
                                 "address": "", "port": self.port}]}
                self.state["homes"] = {}
                self._save()
            if len(self.members()) >= MAX_NODES:
                raise ClusterError(f"Ein Verbund hat höchstens {MAX_NODES} Server.")
        self.db.install()
        neu = {"node": einladung.peer["node"], "name": einladung.peer.get("name", ""),
               "address": einladung.peer["address"], "port": einladung.peer["port"]}
        info = dict(self.info or {})
        info.pop("previous", None)
        info["members"] = [*info["members"], neu]
        info["version"] = int(info.get("version", 0)) + 1
        paket = seal(einladung.key, json.dumps({"cluster": info}).encode(), "join")
        ziel = {"address": einladung.peer["address"], "port": einladung.peer["port"]}
        antwort = _objekt(json.loads(self._transport(ziel, "/cluster/hello-join", json.dumps({
            "id": einladung.id, "box": _b64(paket)}).encode(), 15.0)))
        if not antwort.get("box"):
            einladung.status = "failed"
            einladung.message = str(antwort.get("error") or "Der Beitritt ist gescheitert.")
            raise ClusterError(einladung.message)
        bestaetigt = json.loads(unseal(einladung.key, _unb64(antwort["box"]), "joined"))
        with self._lock:
            info = self.state["cluster"]
            for m in info["members"]:
                if m["node"] == self.node_id and bestaetigt.get("you"):
                    m["address"] = str(bestaetigt["you"])[:64]
            info["members"] = [*info["members"], neu]
            info["version"] = int(info.get("version", 0)) + 1
            self.state.setdefault("links", {})[neu["node"]] = _b64(einladung.key)
            self._save()
        self.last_ok[neu["node"]] = _now()
        einladung.status = "joined"
        einladung.message = "Verbunden. Der andere Server übernimmt jetzt die Daten."
        self.start()
        threading.Thread(target=self.broadcast, daemon=True).start()
        return einladung

    def handle_hello(self, payload: dict[str, Any], source_ip: str) -> dict[str, Any]:
        from cryptography.hazmat.primitives.asymmetric.x25519 import (
            X25519PrivateKey,
        )
        from cryptography.hazmat.primitives.serialization import (
            Encoding,
            NoEncryption,
            PrivateFormat,
            PublicFormat,
        )

        if not self.enabled:
            return {"error": "Auf diesem Server ist der Verbund ausgeschaltet."}
        if self.info:
            return {"error": "Dieser Server ist schon in einem Verbund."}
        if not lan_ip_ok(source_ip):
            return {"error": "Nur aus dem eigenen Netz."}
        einladung_id = str(payload.get("id", ""))
        knoten = str(payload.get("node", ""))
        festlegung = _unb64(payload.get("commit"))
        if not re.fullmatch(r"[0-9a-f]{32}", einladung_id) or not _NODE_RE.fullmatch(knoten) \
                or len(festlegung) != 32:
            return {"error": "Ungültige Einladung."}
        with self._lock:
            for alt in [k for k, e in self.invites_in.items()
                        if _now() - e.created >= 2 * INVITE_SECONDS]:
                self.invites_in.pop(alt, None)
            offen = [e for e in self.invites_in.values() if e.status == "pending"
                     and _now() - e.created < INVITE_SECONDS]
            if len(offen) >= 3 or len(self.invites_in) >= MAX_INVITES:
                return {"error": "Zu viele offene Anfragen."}
            if einladung_id in self.invites_in:
                return {"error": "Diese Einladung ist schon da."}
        try:
            kem_privat = mlkem().MLKEM1024PrivateKey.generate()
        except ClusterError as exc:
            return {"error": str(exc)}
        privat = X25519PrivateKey.generate()
        oeffentlich = privat.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        kem_pub = kem_privat.public_key().public_bytes_raw()
        port = parse_port(payload.get("port"))
        # Den Code gibt es erst nach dem Enthuellen (hello_reveal). Bis dahin ist die Anfrage
        # unsichtbar: keine Rueckfrage im Terminal, nichts in pending.json.
        einladung = Invite(id=einladung_id, source=source_ip, commit=festlegung,
                           revealed=False, peer={
            "node": knoten, "name": _anzeige(payload.get("name"), 60), "address": source_ip,
            "port": port, "version": _anzeige(payload.get("version"), 40)})
        einladung.secret = privat.private_bytes(Encoding.Raw, PrivateFormat.Raw,
                                                NoEncryption())
        einladung.own_pub = oeffentlich
        einladung.kem_secret = kem_privat.private_bytes_raw()
        einladung.kem_pub = kem_pub
        with self._lock:
            current = [e for e in self.invites_in.values() if e.status == "pending"
                       and _now() - e.created < INVITE_SECONDS]
            if len(current) >= 3:
                return {"error": "Zu viele offene Anfragen."}
            if einladung_id in self.invites_in:
                return {"error": "Diese Einladung ist schon da."}
            self.invites_in[einladung_id] = einladung
        return {"node": self.node_id, "name": self.node["name"], "version": self.version,
                "pub": _b64(oeffentlich), "kem": _b64(kem_pub), "kem_alg": PAIR_KEM}

    def hello_reveal(self, payload: dict[str, Any], source_ip: str) -> dict[str, Any]:
        """18.2.2: Der Master nennt seinen Schluessel -- er muss zur Festlegung passen."""
        from cryptography.hazmat.primitives.asymmetric.x25519 import (
            X25519PrivateKey,
            X25519PublicKey,
        )

        with self._lock:
            einladung = self.invites_in.get(str(payload.get("id", "")))
            if einladung is None or einladung.source != source_ip or einladung.revealed \
                    or einladung.status != "pending" or not einladung.secret:
                return {"error": "Keine offene Einladung."}
            einladung.expire()
            if einladung.status != "pending":
                return {"error": "Die Einladung ist abgelaufen."}
            fremd = _unb64(payload.get("pub"))
            kem_ct = _unb64(payload.get("kem_ct"))
            privat_roh, oeffentlich = einladung.secret, einladung.own_pub
            kem_roh, kem_pub = einladung.kem_secret, einladung.kem_pub
            einladung.secret = einladung.kem_secret = b""
            if len(fremd) != 32 or not hmac.compare_digest(
                    pairing_commit(einladung.id, fremd), einladung.commit):
                einladung.status = "failed"
                einladung.message = "Der Schlüssel passt nicht zur Festlegung."
                return {"error": einladung.message}
            # 19.0.0: Ohne ML-KEM-Chiffretext keine Kopplung (kein Rueckfall auf X25519).
            if len(kem_ct) != KEM_CT_BYTES or len(kem_roh) != 64:
                einladung.status = "failed"
                einladung.message = ("Der Master kann nicht quantensicher koppeln (ML-KEM-1024 "
                                     "fehlt). Aktualisiere ihn auf Aquaticy 19.0.0.")
                return {"error": einladung.message}
            try:
                kem_geteilt = mlkem().MLKEM1024PrivateKey.from_seed_bytes(
                    kem_roh).decapsulate(kem_ct)
            except (ClusterError, ValueError):
                einladung.status = "failed"
                einladung.message = "Der quantensichere Schlüsseltausch ist gescheitert."
                return {"error": einladung.message}
            geteilt = X25519PrivateKey.from_private_bytes(privat_roh).exchange(
                X25519PublicKey.from_public_bytes(fremd))
            einladung.key, einladung.code, einladung.code_back = pairing_secrets(
                geteilt, kem_geteilt, pairing_transcript(einladung.id, fremd, oeffentlich,
                                                         kem_pub), kem_ct)
            einladung.revealed = True
        self._write_pending()
        if self.hooks.ask is not None:
            with contextlib.suppress(Exception):
                self.hooks.ask(einladung.public())
        return {"ok": True}

    def answer(self, invite_id: str, yes: bool, code: str = "") -> Invite | None:
        """Antwort aus dem Terminal: "no" -- oder Ja mit dem Code, den der Master zeigt.

        18.2.2: Vorher reichte "yes". Dann haette ein Angreifer im Heimnetz, der sich als
        Master ausgibt, diesen Server in seinen Verbund holen koennen. Jetzt muss der Code
        vom Master passen; nach drei falschen ist die Einladung verfallen.
        """
        with self._lock:
            einladung = self.invites_in.get(str(invite_id))
            if einladung is None or einladung.status != "pending" or not einladung.revealed:
                return einladung
            einladung.expire()
            if einladung.status == "pending":
                if not yes:
                    einladung.status = "denied"
                elif not _ziffern(code):
                    einladung.message = "Gib den Code ein, den der Master zeigt."
                elif hmac.compare_digest(_ziffern(code).encode("utf-8"),
                                         einladung.code.encode("ascii")):
                    einladung.status = "accepted"
                    einladung.message = ""
                else:
                    einladung.tries += 1
                    einladung.message = "Der Code stimmt nicht."
                    if einladung.tries >= CODE_TRIES:
                        einladung.status = "failed"
                        einladung.message = ("Dreimal ein falscher Code — die Einladung ist "
                                             "verfallen.")
        self._write_pending()
        return einladung

    def hello_status(self, payload: dict[str, Any], source_ip: str) -> dict[str, Any]:
        with self._lock:
            einladung = self.invites_in.get(str(payload.get("id", "")))
        if einladung is None or einladung.source != source_ip:
            return {"status": "unknown"}
        einladung.expire()
        return {"status": einladung.status}

    def hello_join(self, payload: dict[str, Any], source_ip: str) -> dict[str, Any]:
        with self._lock:
            einladung = self.invites_in.get(str(payload.get("id", "")))
            if einladung is not None:
                einladung.expire()
        if einladung is None or einladung.source != source_ip \
                or einladung.status != "accepted" or self.info:
            return {"error": "Keine angenommene Einladung."}
        try:
            paket = json.loads(unseal(einladung.key, _unb64(payload.get("box")), "join"))
        except (ClusterError, ValueError):
            einladung.status = "failed"
            return {"error": "Der Schlüssel passt nicht."}
        info = paket.get("cluster") if isinstance(paket, dict) else None
        if (not isinstance(info, dict) or not _NODE_RE.fullmatch(str(info.get("master", "")))
                or len(_unb64(info.get("secret"))) != 32
                or not any(m.get("node") == self.node_id for m in info.get("members", []))):
            einladung.status = "failed"
            return {"error": "Ungültige Verbunddaten."}
        for m in info["members"]:
            if m.get("node") == info["master"]:
                m["address"] = source_ip
                m["port"] = einladung.peer.get("port") or m.get("port")
        info["joining"] = True
        info.pop("previous", None)
        with self._lock:
            self.state["cluster"] = info
            self.state["homes"] = {}
            self.state["link"] = _b64(einladung.key)
            self._save()
        einladung.status = "joined"
        self._write_pending()
        self.last_ok[info["master"]] = _now()
        threading.Thread(target=self._join_worker, daemon=True).start()
        return {"box": _b64(seal(einladung.key, json.dumps({"ok": True, "you": source_ip})
                                 .encode(), "joined"))}

    def _join_worker(self) -> None:
        time.sleep(1.0)
        for versuch in range(5):
            try:
                self.complete_join()
                return
            except (ClusterError, OSError, ValueError, sqlite3.Error) as exc:
                print(f"  [Verbund] Daten holen ({versuch + 1}/5): {exc}")
                time.sleep(3.0 * (versuch + 1))
        with self._lock:
            self.state["cluster"] = None
            self._save()
        print("  [Verbund] Beitritt gescheitert – dieser Server arbeitet weiter allein.")

    def _write_pending(self) -> None:
        """Offene Anfragen fuer `aquaticy cluster` (wenn kein Terminal offen ist)."""
        with self._lock:
            offen = [dict(e.public(), code=format_code(e.code_back) if e.status == "accepted"
                          else "", tries=e.tries) for e in self.invites_in.values()
                     if e.revealed and e.status in ("pending", "accepted", "failed")
                     and _now() - e.created < INVITE_SECONDS]
        with contextlib.suppress(OSError):
            self._save_json("pending.json", offen)

    def poll_answers(self) -> None:
        """Antworten, die `aquaticy cluster` in den Ordner gelegt hat."""
        ordner = self.dir / "answers"
        if not ordner.is_dir():
            return
        for datei in ordner.glob("*.json"):
            with contextlib.suppress(OSError, ValueError):
                daten = json.loads(datei.read_text(encoding="utf-8"))
                einladung = self.answer(str(daten.get("id", "")), daten.get("answer") == "yes",
                                        str(daten.get("code", "")))
                if einladung is not None and einladung.status == "accepted":
                    print(f"  [Verbund] Angenommen. Code für den Master: "
                          f"{format_code(einladung.code_back)}")
            with contextlib.suppress(OSError):
                datei.unlink()

    def forward(self, handler: Any, user: str, body: bytes, https: bool,
                client_ip: str) -> bool:
        """Reicht eine Anfrage an den Heimserver weiter. False = selbst bedienen."""
        import httpx

        for _ in range(2):
            heim = self.home_for(user)
            if not heim or heim == self.node_id:
                return False
            ziel = self.member(heim)
            if ziel is None:
                raise ClusterError("Der Heimserver ist kein Mitglied.")
            try:
                ergebnis = self._proxy_once(handler, ziel, user, body, https, client_ip)
            except (ClusterError, OSError, ValueError, httpx.HTTPError) as exc:
                self.last_ok.pop(heim, None)
                self.forget_home(user)

                raise ForwardingError(
                    "Die Antwort des Heimservers fehlt oder ist unvollständig. "
                    "Prüfe vor einer Wiederholung, ob die Aktion bereits ausgeführt wurde."
                ) from exc
            if ergebnis == "moved":
                self.forget_home(user)
                with self._lock:
                    self.homes.pop(user, None)
                continue
            return True
        raise ClusterError("Der Heimserver ist nicht erreichbar.")

    def _proxy_once(self, handler: Any, ziel: dict[str, Any], user: str, body: bytes,
                    https: bool, client_ip: str) -> str:
        import httpx

        kopf = [(k, v) for k, v in handler.headers.items() if k.lower() not in _HOP]
        key = self._link_for(str(ziel.get("node", ""))) or self.key
        nonce = secrets.token_hex(12)
        innen = json.dumps({"op": "proxy", "ts": _now(), "n": nonce, "a": {
            "m": handler.command, "p": handler.path, "h": kopf, "b": _b64(body), "u": user,
            "ip": client_ip, "https": bool(https)}}).encode()
        anfrage = json.dumps({"from": self.node_id, "box": _b64(seal(key, innen, "rpc"))})
        url = f"http://{_host(ziel)}:{int(ziel['port'])}/cluster/proxy"
        geschrieben = False
        with httpx.Client(timeout=httpx.Timeout(10.0, read=90.0), trust_env=False) as client, \
                client.stream("POST", url, content=anfrage.encode(), follow_redirects=False,
                              headers={"Accept-Encoding": "identity"}) as antwort:
            if antwort.headers.get("Content-Encoding", "identity").lower() not in ("", "identity"):
                raise ClusterError("Verschlüsselte Verbund-Antworten dürfen nicht "
                                   "komprimiert sein.")
            if antwort.status_code != 200:
                raise ClusterError(f"Weiterleitung abgelehnt ({antwort.status_code}).")
            salz = _unb64(antwort.headers.get("X-Aquaticy-Salt", ""))
            try:
                for stueck in read_frames(antwort.iter_raw(chunk_size=65536), key, salz,
                                          f"stream:{nonce}"):
                    if not geschrieben:
                        if f"\r\n{MOVED_HEADER}: moved\r\n".encode() in stueck:
                            return "moved"
                        geschrieben = True
                        handler.responded = True
                    handler.wfile.write(stueck)
                    handler.wfile.flush()
            finally:
                if geschrieben:
                    handler.close_connection = True
        if not geschrieben:
            raise ClusterError("Leere Antwort des Heimservers.")
        handler.responded = True
        handler.close_connection = True
        return "ok"

    def open_proxy(self, raw: bytes, source_ip: str) -> tuple[dict[str, Any], str, bytes]:
        """Heimserver: prueft eine weitergeleitete Anfrage. Returns (Anfrage, Nonce,
        Schluessel fuer die Antwort)."""
        if not self.joined or not lan_ip_ok(source_ip):
            raise ClusterError("Kein Verbund.")
        _, op, args, nonce, key = self._unwrap(raw, self._member_keys)
        if op != "proxy" or not _USER_RE.fullmatch(str(args.get("u", ""))):
            raise ClusterError("Ungültige Weiterleitung.")
        return args, nonce, key

    def view(self) -> dict[str, Any]:
        self.poll_answers()
        mitglieder = []
        rollen = self.roles()
        for m in self.members():
            last = self.my_load() if m["node"] == self.node_id else self.loads.get(m["node"], {})
            mitglieder.append({
                "role": rollen.get(m["node"], ""), "hw": self.hw_of(m["node"]),
                "node": m["node"], "name": m.get("name", ""), "address": m.get("address", ""),
                "port": m.get("port"), "self": m["node"] == self.node_id,
                "master": m["node"] == self.master_node(), "alive": self.alive(m["node"]),
                "runs": int(_zahl(last.get("runs"), 100_000)),
                "accounts": sum(1 for n in list(self.homes.values()) if n == m["node"]),
                "cpu": _zahl(last.get("cpu"), 1_000) if isinstance(last.get("cpu"), (int, float))
                else None, "split": _split_status(last.get("split"))})
        with self._lock:
            for invitation in self.invites_out.values():
                invitation.expire()
            einladungen = [e.public() for e in self.invites_out.values()
                           if _now() - e.created < INVITE_SECONDS * 2]
        return {"enabled": self.enabled, "joined": self.joined,
                "dead_after": DEAD_AFTER, "split_on": self.split_on,
                "joining": bool(self.info and self.info.get("joining")),
                "master": self.is_master, "node": self.node_id, "name": self.node["name"],
                "lan": self.lan_ready(), "max": MAX_NODES, "members": mitglieder,
                "found": self.found() if self.enabled else [], "invites": einladungen,
                "notice": self.notice}


def _zahl(roh: Any, hoechstens: float) -> float:
    """Eine Zahl aus der Meldung eines anderen Servers -- sonst 0 (auch NaN, Unendlich)."""

    if isinstance(roh, bool) or not isinstance(roh, (int, float)):
        return 0.0
    try:
        wert = float(roh)
    except OverflowError:
        return 0.0
    return wert if 0.0 <= wert <= hoechstens else 0.0


def hardware(roh: Any) -> dict[str, Any]:
    """Hardware und Auslastung eines Servers -- geprueft, wie bei _split_status.

    Kommt von einem anderen Mitglied: nur bekannte Felder, nur Zahlen in
    sinnvollen Grenzen, Text gekuerzt.
    """
    roh = roh if isinstance(roh, dict) else {}
    return {
        "cores": int(_zahl(roh.get("cores"), 4096)),
        "cpu_pct": round(_zahl(roh.get("cpu_pct"), 100)),
        "ram_gb": round(_zahl(roh.get("ram_gb"), 65_536), 1),
        "ram_used_gb": round(_zahl(roh.get("ram_used_gb"), 65_536), 1),
        "ram_pct": round(_zahl(roh.get("ram_pct"), 100)),
        "gpu": str(roh.get("gpu") or "")[:80],
        "vram_gb": round(_zahl(roh.get("vram_gb"), 4096), 1),
        "vram_used_gb": round(_zahl(roh.get("vram_used_gb"), 4096), 1),
        "gpu_pct": round(_zahl(roh.get("gpu_pct"), 100)),
        "ollama_models": int(_zahl(roh.get("ollama_models"), 10_000)),
    }


def model_power(hw: dict[str, Any]) -> float:
    """Wie gut ein Server lokale Modelle kann -- 0 ohne Ollama-Modell oder zu schwach.

    Eine Grafikkarte zaehlt je GB Speicher am meisten. Ohne (brauchbare) Karte
    rechnet der Prozessor, aber erst ab 16 GB Arbeitsspeicher.
    """
    if hw.get("ollama_models", 0) <= 0:
        return 0.0
    karte = 4.0 * hw.get("vram_gb", 0) if hw.get("vram_gb", 0) >= 4 else 0.0
    prozessor = (hw.get("ram_gb", 0) * 0.5 + hw.get("cores", 0)
                 if hw.get("ram_gb", 0) >= 16 else 0.0)
    return karte + prozessor


def web_power(hw: dict[str, Any]) -> float:
    """Wie viel Website-Arbeit ein Server schafft: Kerne und Arbeitsspeicher."""
    return hw.get("cores", 0) + hw.get("ram_gb", 0) / 4


def _split_status(roh: Any) -> dict[str, Any]:
    """Was ein Server ueber seinen Anteil am verteilten Modell meldet -- geprueft."""
    if not isinstance(roh, dict):
        return {}
    try:
        speicher = float(roh.get("mem_gb") or 0)
    except (TypeError, ValueError, OverflowError):
        speicher = 0.0
    if not 0.0 <= speicher <= 100_000.0:
        speicher = 0.0
    return {"ready": roh.get("ready") is True, "mem_gb": round(speicher, 1),
            "direct": roh.get("direct") is True, "error": str(roh.get("error") or "")[:200],

            "note": str(roh.get("note") or "")[:200]}


def _host(ziel: dict[str, Any]) -> str:
    adresse = str(ziel.get("address", ""))
    return f"[{adresse}]" if ":" in adresse else adresse


class _DeadlineSocket:
    def __init__(self, sock: Any, deadline: float) -> None:
        self.sock, self.deadline = sock, deadline

    def _remaining(self) -> None:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Die Verbund-Anfrage hat zu lange gedauert.")
        self.sock.settimeout(remaining)

    def sendall(self, data: bytes) -> None:
        self._remaining()
        self.sock.sendall(data)

    def makefile(self, mode: str) -> Any:
        outer = self
        raw = self.sock.makefile(mode, buffering=0)

        class Reader(io.RawIOBase):
            def readable(self) -> bool:
                return True

            def readinto(self, buffer: Any) -> int:
                outer._remaining()
                return int(raw.readinto(buffer))

            def close(self) -> None:
                try:
                    raw.close()
                finally:
                    super().close()

        return io.BufferedReader(Reader())

    def close(self) -> None:
        self.sock.close()


def _http_post(ziel: dict[str, Any], pfad: str, body: bytes, timeout: float) -> bytes:
    adresse = str(ziel.get("address", ""))
    if not adresse or not lan_ip_ok(adresse):
        raise ClusterError("Keine Adresse im eigenen Netz.")
    deadline = time.monotonic() + timeout
    verbindung = http.client.HTTPConnection(adresse, int(ziel.get("port", 0)), timeout=timeout)
    try:
        verbindung.connect()
        from typing import cast

        verbindung.sock = cast(Any, _DeadlineSocket(verbindung.sock, deadline))
        verbindung.request("POST", pfad, body=body,
                           headers={"Content-Type": "application/json"})
        antwort = verbindung.getresponse()
        data = bytearray()
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Die Verbund-Anfrage hat zu lange gedauert.")
            chunk = antwort.read1(min(CHUNK, 64 * CHUNK + 1 - len(data)))
            if time.monotonic() >= deadline:
                raise TimeoutError("Die Verbund-Anfrage hat zu lange gedauert.")
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > 64 * CHUNK:
                raise ClusterError("Die Verbund-Antwort ist zu groß.")
    finally:
        verbindung.close()
    if antwort.status != 200:
        raise ClusterError(f"Der andere Server antwortet mit {antwort.status}.")
    return bytes(data)


class TerminalPrompt:
    """Fragt im Terminal nach: Verbinden, ja oder nein?

    Laeuft der Server ohne Terminal (Container im Hintergrund), steht die
    Anfrage in cluster/pending.json -- beantworten mit ``aquaticy cluster``.
    """

    def __init__(self) -> None:
        self.cluster: Cluster | None = None
        self._queue: list[dict[str, Any]] = []
        self._cond = threading.Condition()
        self._thread: threading.Thread | None = None

    def __call__(self, invite: dict[str, Any]) -> None:
        with self._cond:
            self._queue.append(invite)
            self._cond.notify()
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="aquaticy-cluster-ask",
                                            daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._queue:
                    self._cond.wait()
                invite = self._queue.pop(0)

            try:
                self._ask(invite)
            except Exception as exc:
                print(f"  [Verbund] Rückfrage fehlgeschlagen: {type(exc).__name__}: {exc}")

    def _ask(self, invite: dict[str, Any]) -> None:
        peer = invite.get("peer", {})
        print("\n" + "=" * 64)
        print("  [Verbund] Anfrage zum Verbinden")
        print(f"  Server „{peer.get('name') or '?'}“ ({peer.get('address')}, "
              f"Aquaticy {peer.get('version') or '?'}) möchte diesen Server in seinen")
        print("  Verbund aufnehmen. Er wird dann Master. Die bisherigen Daten dieses")
        print("  Servers werden gesichert (cluster/backup-…) und durch die des Verbunds")
        print("  ersetzt.")
        tty = bool(sys.stdin and sys.stdin.isatty())
        if not tty:
            print("  Kein Terminal zum Antworten – antworte mit:  aquaticy cluster")
            print("=" * 64)
            return
        einladung = None
        while True:
            try:
                antwort = input("  Zum Annehmen gib den Code ein, den der Master zeigt. "
                                "Ablehnen: no\n  Code: ").strip().lower()
            except (EOFError, OSError):
                print("  Kein Terminal zum Antworten – antworte mit:  aquaticy cluster")
                return
            if not antwort:
                continue
            if self.cluster is None:
                return
            nein = antwort in ("no", "n", "nein")
            einladung = self.cluster.answer(str(invite.get("id", "")), not nein, antwort)
            if einladung is not None and einladung.status == "pending" and not nein:
                print("  Der Code stimmt nicht. Versuch es noch einmal.")
                continue
            break
        if einladung is None or einladung.status == "expired":
            print("  Die Anfrage ist inzwischen abgelaufen.")
        elif einladung.status == "accepted":
            print(f"  Angenommen. Gib auf dem einladenden Server diesen Code ein: "
                  f"{format_code(einladung.code_back)}")
        elif einladung.status == "failed":
            print("  Dreimal ein falscher Code. Die Server werden nicht verbunden.")
        else:
            print("  Abgelehnt. Die Server werden nicht verbunden.")
        print("=" * 64)

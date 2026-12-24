"""Datenordner verschluesselt im privaten Vercel-Blob-Speicher sichern (Vercel-Modus).

Eine Vercel-Funktion hat keine bleibende Platte: Nur /tmp ist beschreibbar, und das ist beim
naechsten Kaltstart leer. Deshalb packt Aquaticy seinen Datenordner nach jeder Aenderung in
ein Archiv, verschluesselt es und legt es im PRIVATEN Blob-Speicher ab. Beim Kaltstart holt
es das Archiv zurueck.

Sicherheit:
* Verschluesselt mit einem Schluessel aus ``AQUATICY_VERCEL_SECRET`` (mindestens 32 Zeichen,
  nur als Umgebungsvariable bei Vercel). Ohne ihn wird nichts gespeichert -- im Blob-Speicher
  laege sonst auch der Schluessel fuer die Notizen.
* Nur der private Speicher (``x-vercel-blob-access: private``); Lesen geht nur mit Token.
* Entpacken nur von normalen Dateien und Ordnern innerhalb des Datenordners (keine Links,
  keine absoluten Pfade, kein "..").

Protokoll wie im offiziellen SDK ``@vercel/blob`` 2.8.2: Hochladen per PUT an
``https://vercel.com/api/blob/?pathname=...``, Lesen per GET an
``https://<store>.private.blob.vercel-storage.com/<pathname>``, jeweils mit dem Token.

Anmeldung in derselben Reihenfolge wie das SDK: ``AQUATICY_BLOB_TOKEN``, sonst OIDC (das Token
schickt Vercel bei jeder Anfrage im Kopf ``x-vercel-oidc-token``, dazu ``BLOB_STORE_ID`` vom
Verbinden des Speichers), sonst ``BLOB_READ_WRITE_TOKEN``.

Grenze: Laufen gleichzeitig mehrere Instanzen, gewinnt die zuletzt gespeicherte. Fuer ein
Einzelkonto reicht das; fuer viele gleichzeitige Nutzer braeuchte es eine Datenbank.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import os
import shutil
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

API_URL = "https://vercel.com/api/blob"
API_VERSION = "13"
PATHNAME = "aquaticy/daten.tar.gz.enc"
MAX_ARCHIVE = 200 * 1024 * 1024
#: Groessere Dateien (Modelle, Exporte) bleiben draussen. Fuer Datenbanken gilt MAX_ARCHIVE:
#: 20.2.4 -- vorher fiel eine Chat-Datenbank ueber 50 MB still aus der Sicherung, und beim
#: naechsten Kaltstart waren alle Chats weg.
MAX_FILE = 50 * 1024 * 1024
SKIP_DIRS = {"cache", "voice-models", "vm", "workshop", "__pycache__"}
#: Ordner, in dem :func:`unpack` alles bereitlegt -- nie Teil einer Sicherung.
NEBEN = ".aquaticy-entpackt-"
#: 20.2.4 (wie in Aquaticy-Drive): Bei diesen Antworten und bei Netzfehlern noch zweimal.
WIEDERHOLEN = frozenset({429, 500, 502, 503, 504})
PAUSE = 0.3
_LOCK = threading.Lock()


class BlobError(RuntimeError):
    """Der Blob-Speicher antwortet nicht wie erwartet."""


#: Das OIDC-Token der laufenden Anfrage -- setzt vercel.py aus ``x-vercel-oidc-token``.
OIDC_TOKEN = ""


def store_id(wert: str) -> str:
    """Aus ``vercel_blob_rw_<store>_<geheim>`` die Kennung des Speichers."""
    teile = wert.split("_")
    return _checked_store(teile[3] if len(teile) > 4 else "")


def _checked_store(kennung: str) -> str:
    kennung = kennung.strip().removeprefix("store_")
    if not kennung.isalnum() or len(kennung) > 64:
        raise BlobError("Die Kennung des Blob-Speichers hat ein unbekanntes Format.")
    return kennung


def credentials() -> tuple[str, str] | None:
    """(Bearer-Token, Speicher-Kennung) wie im SDK -- oder None (nichts eingerichtet)."""
    eigenes = os.environ.get("AQUATICY_BLOB_TOKEN", "").strip()
    if eigenes:
        return eigenes, store_id(eigenes)
    oidc = (OIDC_TOKEN or os.environ.get("VERCEL_OIDC_TOKEN", "")).strip()
    speicher = os.environ.get("BLOB_STORE_ID", "").strip()
    if oidc and speicher:
        return oidc, _checked_store(speicher)
    lese_schreib = os.environ.get("BLOB_READ_WRITE_TOKEN", "").strip()
    if lese_schreib:
        return lese_schreib, store_id(lese_schreib)
    return None


def secret_key() -> bytes | None:
    """Schluessel (base64url, 32 Byte) aus AQUATICY_VERCEL_SECRET -- oder None (keine Sicherung).

    Bis 18.2.2 ein Fernet-Schluessel; seit 19.0.0 Grundlage fuer AES-256-GCM (:func:`sealer`).
    """
    geheim = os.environ.get("AQUATICY_VERCEL_SECRET", "")
    if len(geheim) < 32:
        return None
    roh = hashlib.scrypt(geheim.encode("utf-8"), salt=b"aquaticy-vercel-blob-v1",
                         n=2**14, r=8, p=1, dklen=32)
    return base64.urlsafe_b64encode(roh)


def sealer(schluessel: bytes) -> Any:
    """AES-256-GCM fuer die Sicherung (19.0.0); alte Fernet-Sicherungen bleiben lesbar."""
    from aquaticy.aead import Sealer, fernet_material

    return Sealer([fernet_material(schluessel)], "blob", fernet_keys=[schluessel])


def enabled() -> bool:
    return bool(secret_key() and credentials())


def _ist_datenbank(datei: Path) -> bool:
    with datei.open("rb") as quelle:
        return quelle.read(16) == b"SQLite format 3\x00"


def _sqlite_copy(datei: Path, ziel: Path) -> bool:
    """Eine stimmige Kopie einer SQLite-Datenbank (WAL eingerechnet). False: keine Datenbank.

    20.2.4: Die Kopie wird geprueft. SQLite kopiert auch eine beschaedigte Datei ohne Meldung --
    sie haette den letzten guten Stand in der Sicherung ueberschrieben.

    Raises:
        sqlite3.DatabaseError: beschaedigt; sqlite3.OperationalError: gerade nicht lesbar.
    """
    import sqlite3
    from urllib.parse import quote

    if not _ist_datenbank(datei):
        return False
    alt = sqlite3.connect(f"file:{quote(str(datei))}?mode=ro", uri=True)
    neu = sqlite3.connect(ziel)
    try:
        alt.backup(neu)
        befund = neu.execute("PRAGMA quick_check(1)").fetchone()
        if befund is None or befund[0] != "ok":
            raise sqlite3.DatabaseError("beschaedigt")
    finally:
        neu.close()
        alt.close()
    return True


def belongs(datei: Path, relativ: Path) -> bool:
    """Gehoert diese Datei in die Sicherung? Keine Caches, Links, Sperren, WAL-Dateien."""
    try:
        return not (datei.is_symlink() or not datei.is_file()
                    or any(teil in SKIP_DIRS or teil.startswith(NEBEN)
                           for teil in relativ.parts)
                    or datei.suffix in (".lock", ".tmp")
                    or datei.name.endswith(("-wal", "-shm", "-journal"))
                    or (datei.stat().st_size > MAX_FILE and not _ist_datenbank(datei)))
    except OSError:
        return False


def pack(data_dir: Path, only: Callable[[Path], bool] | None = None,
         rettung: Callable[[str], bytes | None] | None = None) -> bytes:
    """Der Datenordner als tar.gz -- ohne Caches, uebergrosse Dateien und Links.

    SQLite-Datenbanken gehen als stimmige Kopie mit (Backup-API), ihre -wal/-shm-Dateien nicht.

    Args:
        only: nimmt nur Dateien, fuer deren Pfad (relativ zu *data_dir*) das gilt -- der
            Speicher-Verbund (aquaticy/vercel_verbund.py) packt so einzelne Teile.
        rettung: 20.2.4: der Inhalt einer Datei aus der letzten Sicherung. Ist hier eine
            Datenbank beschaedigt, geht der letzte gute Stand noch einmal mit. Vorher brach
            sie das Sichern fuer alle Konten ab.

    Raises:
        BlobError: zu gross, oder eine Datei laesst sich gerade nicht lesen.
    """
    import gzip
    import sqlite3

    puffer = io.BytesIO()
    # Ohne Zeitstempel und Besitzer: Gleicher Inhalt ergibt dasselbe Archiv. So erkennt der
    # Speicher-Verbund an der Pruefsumme, dass sich nichts geaendert hat (16.1.3).
    with tempfile.TemporaryDirectory() as tmp, \
            gzip.GzipFile(fileobj=puffer, mode="wb", compresslevel=6, mtime=0) as gz, \
            tarfile.open(fileobj=gz, mode="w") as archiv:
        for datei in sorted(Path(data_dir).rglob("*")):
            relativ = datei.relative_to(data_dir)
            if not belongs(datei, relativ) or (only is not None and not only(relativ)):
                continue
            kopie = Path(tmp) / "db"
            kopie.unlink(missing_ok=True)
            try:
                quelle = kopie if _sqlite_copy(datei, kopie) else datei
            except sqlite3.OperationalError as exc:  # gesperrt oder nicht lesbar: spaeter wieder
                raise BlobError(f"{datei.name} lässt sich gerade nicht lesen.") from exc
            except sqlite3.DatabaseError:  # beschaedigt
                alt = rettung(relativ.as_posix()) if rettung is not None else None
                print(f"  [Sicherung] {datei.name} ist beschädigt. "
                      + ("Der letzte gute Stand bleibt." if alt is not None else
                         "Ich sichere die Datei, wie sie ist."), flush=True)
                quelle = datei
                if alt is not None:
                    kopie.write_bytes(alt)
                    quelle = kopie
            eintrag = archiv.gettarinfo(str(quelle), arcname=relativ.as_posix())
            eintrag.mtime, eintrag.uid, eintrag.gid = 0, 0, 0
            eintrag.uname = eintrag.gname = ""
            eintrag.mode = 0o600
            with quelle.open("rb") as inhalt:
                archiv.addfile(eintrag, inhalt)
            if puffer.tell() > MAX_ARCHIVE:
                raise BlobError("Die Daten sind zu groß für die Sicherung (200 MB).")
    return puffer.getvalue()


def unpack(daten: bytes, data_dir: Path) -> int:
    """Entpackt nur normale Dateien innerhalb von *data_dir*. Returns: Zahl der Dateien.

    20.2.4: Erst liegt alles vollstaendig daneben, dann kommt jede Datei an ihren Platz. Ist
    mittendrin die Platte voll, bleibt der alte Stand ganz -- vorher war er halb ueberschrieben,
    und die naechste Sicherung lud die Mischung hoch.
    """
    ziel = Path(data_dir).resolve()
    ziel.mkdir(parents=True, exist_ok=True)
    neben = Path(tempfile.mkdtemp(prefix=NEBEN, dir=ziel))
    fertig: list[tuple[Path, Path]] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(daten), mode="r:gz") as archiv:
            for eintrag in archiv.getmembers():
                pfad = (ziel / eintrag.name).resolve()
                if (not eintrag.isfile() or eintrag.name.startswith("/") or ".." in Path(
                        eintrag.name).parts or not pfad.is_relative_to(ziel)
                        or eintrag.size > MAX_ARCHIVE):
                    continue
                quelle = archiv.extractfile(eintrag)
                if quelle is None:
                    continue
                neu = neben / str(len(fertig))
                fd = os.open(neu, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as aus:
                    shutil.copyfileobj(quelle, aus)
                fertig.append((neu, pfad))
        for neu, pfad in fertig:
            pfad.parent.mkdir(parents=True, exist_ok=True)
            # Wer die alte Datei gerade offen hat, liest sie zu Ende. Alte WAL-Dateien gehoeren
            # zur alten Datenbank und muessen weg.
            os.replace(neu, pfad)
            for anhang in ("-wal", "-shm", "-journal"):
                pfad.with_name(pfad.name + anhang).unlink(missing_ok=True)
    finally:
        shutil.rmtree(neben, ignore_errors=True)
    return len(fertig)


def einzeln(daten: bytes, name: str) -> bytes | None:
    """Der Inhalt einer Datei aus einem Archiv von :func:`pack` -- None, wenn sie fehlt."""
    with contextlib.suppress(tarfile.TarError, OSError, EOFError, KeyError), \
            tarfile.open(fileobj=io.BytesIO(daten), mode="r:gz") as archiv:
        quelle = archiv.extractfile(name)
        return quelle.read() if quelle is not None else None
    return None


def _headers(wert: str, speicher: str) -> dict[str, str]:
    return {"authorization": f"Bearer {wert}", "x-api-version": API_VERSION,
            "x-vercel-blob-store-id": speicher}


def _geduldig(senden: Callable[[], Any]) -> Any:
    """Schickt eine Anfrage, bei einem voruebergehenden Fehler hoechstens dreimal.

    Lesen und Ablegen unter festem Namen lassen sich gefahrlos wiederholen.
    """
    import httpx

    for versuch in range(3):
        try:
            antwort = senden()
            if antwort.status_code not in WIEDERHOLEN or versuch == 2:
                return antwort
        except httpx.TransportError as exc:
            # Nach einem Zeitlimit nicht noch einmal: Die Anfrage auf Vercel hat selbst eines.
            if versuch == 2 or isinstance(exc, httpx.TimeoutException):
                raise
        time.sleep(PAUSE * 2**versuch)
    raise AssertionError("nicht erreichbar")  # pragma: no cover


def _abrufen(pfad: str, zugang: tuple[str, str], client: Any = None, sekunden: int = 30) -> Any:
    """GET auf eine Datei im privaten Speicher -- fuer die Sicherung und fuer einzelne Teile."""
    import httpx

    wert, speicher = zugang
    eigener = client is None
    client = client or httpx.Client(timeout=sekunden, follow_redirects=False)
    try:
        return _geduldig(lambda: client.get(
            f"https://{speicher}.private.blob.vercel-storage.com/{pfad}",
            params={"cache": "0"}, headers={"authorization": f"Bearer {wert}"}))
    finally:
        if eigener:
            client.close()


def _ablegen(pfad: str, inhalt: bytes, zugang: tuple[str, str], client: Any = None,
             sekunden: int = 60) -> Any:
    """PUT einer privaten Datei unter festem Namen (ueberschreibt die vorige)."""
    import httpx

    wert, speicher = zugang
    eigener = client is None
    client = client or httpx.Client(timeout=sekunden, follow_redirects=False)
    try:
        return _geduldig(lambda: client.put(
            f"{API_URL}/", params={"pathname": pfad}, content=inhalt,
            headers={**_headers(wert, speicher), "x-vercel-blob-access": "private",
                     "x-add-random-suffix": "0", "x-allow-overwrite": "1",
                     "x-content-type": "application/octet-stream"}))
    finally:
        if eigener:
            client.close()


def restore(data_dir: Path, client: Any = None) -> int:
    """Holt die letzte Sicherung zurueck. Returns: Zahl der Dateien (0: keine Sicherung)."""
    from aquaticy.aead import TokenError

    schluessel, zugang = secret_key(), credentials()
    if not schluessel or not zugang:
        return 0
    antwort = _abrufen(PATHNAME, zugang, client)
    if antwort.status_code == 404:
        return 0
    if antwort.status_code != 200:
        raise BlobError(f"Die Sicherung ließ sich nicht laden (HTTP {antwort.status_code}).")
    try:
        roh = sealer(schluessel).unseal(antwort.content)
    except TokenError as exc:
        raise BlobError("Die Sicherung passt nicht zu AQUATICY_VERCEL_SECRET.") from exc
    return unpack(roh, data_dir)


def save(data_dir: Path, client: Any = None) -> bool:
    """Sichert den Datenordner verschluesselt. False: nicht eingerichtet."""
    schluessel, zugang = secret_key(), credentials()
    if not schluessel or not zugang:
        return False
    letzte: list[bytes] = []

    def rettung(name: str) -> bytes | None:
        """Eine Datei aus der letzten Sicherung (nur geladen, wenn hier eine kaputt ist)."""
        if not letzte:
            letzte.append(b"")
            with contextlib.suppress(Exception):
                antwort = _abrufen(PATHNAME, zugang, client)
                if antwort.status_code == 200:
                    letzte[0] = sealer(schluessel).unseal(antwort.content)
        return einzeln(letzte[0], name) if letzte[0] else None

    with _LOCK:
        daten = sealer(schluessel).seal(pack(data_dir, rettung=rettung))
        antwort = _ablegen(PATHNAME, daten, zugang, client)
    if antwort.status_code not in (200, 201):
        raise BlobError(f"Die Sicherung ließ sich nicht speichern (HTTP {antwort.status_code}).")
    return True


TEIL_KOPF = b"AQV1 "


class BlobTeile:
    """Einzelne Teile des Datenordners im privaten Blob-Speicher (16.1.4).

    Der Speicher-Verbund (aquaticy/vercel_verbund.py) legt hier den Inhalt ab -- der
    Blob-Speicher ist der groesste und damit der Hauptspeicher. Jeder Teil ist eine Datei
    ``aquaticy/teile/<name>.enc``: eine Kopfzeile mit der Fassungsnummer, dann der schon
    verschluesselte Inhalt. Ein leerer Inhalt heisst: geloescht.
    """

    def __init__(self, client: Any = None) -> None:
        self._client = client

    @staticmethod
    def pfad(teil: str) -> str:
        return "aquaticy/teile/" + teil.replace("/", "-") + ".enc"

    def _zugang(self) -> tuple[str, str]:
        zugang = credentials()
        if not zugang:
            raise BlobError("Der Blob-Speicher ist nicht verbunden.")
        return zugang

    def holen(self, teil: str) -> tuple[int, bytes] | None:
        """Fassung und Inhalt eines Teils -- None, wenn es ihn hier nicht gibt."""
        antwort = _abrufen(self.pfad(teil), self._zugang(), self._client)
        if antwort.status_code == 404:
            return None
        if antwort.status_code != 200:
            raise BlobError(f"Der Blob-Speicher antwortet mit HTTP {antwort.status_code}.")
        kopf, trenner, inhalt = bytes(antwort.content).partition(b"\n")
        if not trenner or not kopf.startswith(TEIL_KOPF) or not kopf[len(TEIL_KOPF):].isdigit():
            raise BlobError("Ein Teil im Blob-Speicher ist beschädigt.")
        return int(kopf[len(TEIL_KOPF):]), inhalt

    def schreiben(self, teil: str, fassung: int, daten: bytes) -> None:
        inhalt = TEIL_KOPF + str(int(fassung)).encode("ascii") + b"\n" + bytes(daten)
        antwort = _ablegen(self.pfad(teil), inhalt, self._zugang(), self._client)
        if antwort.status_code not in (200, 201):
            raise BlobError(f"Der Blob-Speicher nimmt nicht an (HTTP {antwort.status_code}).")

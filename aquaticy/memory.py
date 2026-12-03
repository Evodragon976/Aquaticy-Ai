"""Der Speicher: was Aquaticy AI ueber Gespraeche hinweg behalten darf.

Der Merkzettel haelt einzelne Saetze fest ("ich wohne in Bremen"). Der
Speicher ist die Stufe darueber: laengere Notizen, die der Agent von sich
aus anlegt und spaeter wiederfindet, wenn sie zur Frage passen.

Drei Regeln bestimmen den Aufbau:

* **Nur Text.** Das Modell darf schreiben, was es formuliert hat -- keine
  Bilder, keine Binaerdateien. Bilder kommen ausschliesslich vom Nutzer und
  liegen getrennt im Upload-Ordner.
* **Eine harte Obergrenze.** Alles zusammen -- Notizen, Verlauf, Uploads --
  bleibt unter 400 MB. Wird es eng, fliegen die aeltesten Uploads raus, denn
  die sind am leichtesten zu ersetzen.
* **Abschaltbar.** Wer nicht will, dass etwas haengenbleibt, schaltet den
  Speicher aus. Dann schreibt der Agent nichts mehr und findet auch nichts.
* **Verschluesselt.** Notizen liegen nicht im Klartext in der Datenbank. Wer
  die Datei in die Hand bekommt -- aus einem Backup, einem kopierten
  Datenverzeichnis, einem verlorenen Laptop -- liest ohne Schluessel nichts.

Was die Verschluesselung leistet und was nicht
----------------------------------------------
Der Schluessel liegt standardmaessig als Datei neben der Datenbank, lesbar nur
fuer den eigenen Benutzer. Das schuetzt gegen alles, was die Datenbankdatei
allein betrifft: Backups, Kopien, Datentraeger in fremden Haenden. Es schuetzt
NICHT gegen jemanden, der schon im laufenden Benutzerkonto sitzt -- der liest
den Schluessel einfach mit. Wer das auch abdecken will, setzt
``AQUATICY_MEMORY_KEY`` auf eine Passphrase: daraus wird der Schluessel bei
jedem Start neu abgeleitet, und auf der Platte liegt gar keiner.
"""

from __future__ import annotations

import contextlib
import errno
import os
import sqlite3
import subprocess
import tempfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 400_000_000


CLEANUP_AT = 0.9


MAX_ENTRY_CHARS = 8_000


MAX_RECALL = 8


SEARCH_WINDOW = 5_000


KEY_FILE = "memory.key"


SALT_FILE = "memory.salt"


LEGACY_KEY_SALT = b"aquaticy-ai-memory-v1"


FERNET_PREFIX = "gAAAAA"
#: Marke: alle Notizen sind auf AES-256-GCM umgestellt (19.0.0).
AES256_MARKE = "memory.aes256"


class CipherError(ValueError):
    """Ein verschluesselter Wert laesst sich nicht lesen: falscher Schluessel
    oder beschaedigt. Nie still als Klartext weitergereicht (seit 9.5.15)."""


def secure_file(path: Path) -> None:
    """Beschraenkt eine Geheimnisdatei auf den aktuellen Benutzer.

    POSIX-Dateisysteme verstehen den Modus direkt. Windows zeigt diesen Modus
    zwar nicht in ``stat()`` an, braucht aber eine explizite ACL: sonst kann
    die Datei Rechte vom Ordner erben, obwohl sie einen Schluessel oder Token
    traegt. Scheitert das auf einem exotischen Dateisystem, bleibt die Datei
    nutzbar; der Aufrufer kann dabei nicht abstuerzen.
    """
    with contextlib.suppress(OSError):
        path.chmod(0o600)
    if os.name != "nt":
        return
    user = ""
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        identity = subprocess.run(
            ["whoami"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        user = (identity.stdout or "").strip()
    user = user or os.environ.get("USERNAME", "").strip()
    if not user:
        return
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(R,W)"],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


def load_secret_file(path: Path, factory: Callable[[], bytes], minimum_size: int,
                     *, strip: bool = False) -> bytes:
    """Publish a complete owner-only secret without replacing another creator's key.

    Existing corrupt files are preserved and rejected. Never silently rotate a
    key: encrypted records and password hashes may already depend on it.
    """
    path = Path(path)
    try:
        value = path.read_bytes()
    except FileNotFoundError:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(prefix=".aquaticy-key-", dir=path.parent,
                                             delete=False) as handle:
                temporary = Path(handle.name)
                secure_file(temporary)
                value = factory()
                if len(value) < minimum_size:
                    raise CipherError("Der neue Schlüssel ist unvollständig.")
                handle.write(value)
                handle.flush()
                os.fsync(handle.fileno())

            try:
                with contextlib.suppress(FileExistsError):
                    os.link(temporary, path)
            except OSError as exc:
                if (exc.errno not in {errno.ENOTSUP, errno.ENOSYS, errno.EPERM}
                        and getattr(exc, "winerror", None) not in {1, 50, 1314}):
                    raise

                guard_path = path.parent / ".aquaticy-keylock.db"
                with closing(sqlite3.connect(guard_path, timeout=15)) as guard:
                    secure_file(guard_path)
                    guard.execute("BEGIN IMMEDIATE")
                    try:
                        path.read_bytes()
                    except FileNotFoundError:
                        os.replace(temporary, path)
                    guard.commit()
            value = path.read_bytes()
        finally:
            if temporary is not None:
                with contextlib.suppress(FileNotFoundError):
                    temporary.unlink()
    if strip:
        value = value.strip()
    if len(value) < minimum_size:
        raise CipherError(f"Die Schlüsseldatei {path.name} ist beschädigt. "
                          "Stelle die ursprüngliche Datei aus einer Sicherung wieder her.")
    secure_file(path)
    return value


class Cipher:
    """Verschluesselt einzelne Textfelder mit AES-256-GCM (seit 19.0.0, aquaticy/aead.py).

    Bis 18.2.2 war es Fernet (AES-128 plus HMAC). Alte Fernet-Token bleiben lesbar und werden
    beim naechsten Schreiben umgestellt. Fertig gebaute, authentifizierte Bausteine aus
    ``cryptography`` -- selbst gebastelte Verschluesselung waere die falsche Sparsamkeit.

    Args:
        zweck: wofuer (``memory``, ``google``) -- ein Token passt nur zu seinem Zweck.
    """

    def __init__(self, key_path: Path, passphrase: str = "", zweck: str = "memory") -> None:
        from aquaticy.aead import Sealer, fernet_material

        if passphrase:
            salz = _salt_for(key_path.parent)
            schluessel = [_key_from_passphrase(passphrase, salz),
                          _key_from_passphrase(passphrase, LEGACY_KEY_SALT)]
        else:
            schluessel = [_key_from_file(key_path)]
        self._sealer = Sealer([fernet_material(k) for k in schluessel], zweck,
                              fernet_keys=schluessel)

    def encrypt(self, text: str) -> str:
        if not text:
            return ""
        return self._sealer.encrypt(text)

    def decrypt(self, token: str) -> str:
        """Entschluesselt.

        Klartext aus der Zeit vor der Verschluesselung bleibt lesbar -- er
        sieht nie wie ein Token aus. Ein Token, das sich nicht entschluesseln
        laesst (falsche Passphrase, beschaedigt), wirft ``CipherError``. Bis
        9.5.14 kam dann der Chiffretext als "Text" zurueck: falscher
        Schluessel, kaputte Daten und alter Klartext sahen gleich aus. Das gilt
        fuer alte (``gAAAAA``) wie neue (``aq256.``) Token.

        Raises:
            CipherError: ein Token, das sich nicht lesen laesst.
        """
        from aquaticy.aead import TokenError, is_token

        if not token:
            return ""
        if not is_token(token):
            return token
        try:
            return self._sealer.decrypt(token)
        except TokenError as exc:
            raise CipherError(
                "Nicht lesbar -- falscher Schlüssel (AQUATICY_MEMORY_KEY?) oder beschädigt."
            ) from exc

    def needs_rewrite(self, token: str) -> bool:
        """Klartext, altes Format oder alter Schluessel?"""
        from aquaticy.aead import is_token

        if not token:
            return False
        if not is_token(token):
            return True
        return self._sealer.needs_rewrite(token.encode("ascii", "replace"))

    def rotate(self, token: str) -> str:
        """Verschluesselt ein Token neu: aktueller Schluessel, AES-256-GCM.

        Raises:
            CipherError: ein Token, das sich nicht lesen laesst.
        """
        if not token:
            return ""
        return self.encrypt(self.decrypt(token))


def _key_from_file(path: Path) -> bytes:
    """Liest den Schluessel oder legt beim ersten Mal einen an."""
    from cryptography.fernet import Fernet

    key = load_secret_file(path, Fernet.generate_key, 1, strip=True)
    try:
        Fernet(key)
    except ValueError as exc:
        raise CipherError("Die Schlüsseldatei memory.key ist beschädigt.") from exc
    return key


def _salt_for(folder: Path) -> bytes:
    """Das Salz dieser Installation -- beim ersten Mal zufaellig angelegt."""
    import secrets

    pfad = folder / SALT_FILE
    return load_secret_file(pfad, lambda: secrets.token_bytes(16), 16)


def _key_from_passphrase(passphrase: str, salt: bytes) -> bytes:
    """Leitet den Schluessel aus Passphrase und Salz ab -- nie auf der Platte."""
    import base64

    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    raw = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1).derive(
        passphrase.encode("utf-8")
    )
    return base64.urlsafe_b64encode(raw)


@dataclass
class Entry:
    """Eine abgelegte Notiz."""

    id: int
    text: str
    topic: str
    created_at: str

    def as_dict(self) -> dict[str, str | int]:
        return {"id": self.id, "topic": self.topic, "text": self.text, "when": self.created_at}


UNREADABLE = "[nicht lesbar — falscher Schlüssel oder beschädigt]"


class MemoryFull(RuntimeError):
    """Der Speicher ist voll und laesst sich nicht weiter aufraeumen."""


class Memory:
    """Textspeicher in derselben SQLite-Datei wie Cache und Verlauf."""

    def __init__(
        self, db_path: Path | str, data_dir: Path | None = None, passphrase: str = ""
    ) -> None:
        self.db_path = Path(db_path)

        self.data_dir = Path(data_dir) if data_dir else self.db_path.parent
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._cipher = Cipher(self.data_dir / KEY_FILE, passphrase)
        self._setup()
        if passphrase:
            self._migrate_salt()
        self._migrate_aes256()

    def _migrate_aes256(self) -> None:
        """Einmalig: alte Fernet-Notizen (AES-128) auf AES-256-GCM umstellen (19.0.0).

        Die Marke kommt erst, wenn jede Zeile umgestellt ist. Laesst sich eine nicht lesen
        (falsche Passphrase), bleibt sie, wie sie ist -- beim naechsten Start geht es weiter.
        """
        marke = self.data_dir / AES256_MARKE
        if marke.exists():
            return
        offen = 0
        with closing(self._connect()) as conn, conn:
            zeilen = conn.execute(
                "SELECT id, topic, text FROM memory WHERE topic LIKE ? OR text LIKE ?",
                (FERNET_PREFIX + "%", FERNET_PREFIX + "%")).fetchall()
            for zeile in zeilen:
                try:
                    conn.execute(
                        "UPDATE memory SET topic = ?, text = ? WHERE id = ?",
                        (self._cipher.rotate(str(zeile["topic"] or "")),
                         self._cipher.rotate(str(zeile["text"] or "")), zeile["id"]),
                    )
                except CipherError:
                    offen += 1
        if not offen:
            with contextlib.suppress(OSError):
                marke.write_text("19.0.0\n", encoding="utf-8")

    def _migrate_salt(self) -> None:
        """Einmalig: Notizen mit dem alten, festen Salz neu verschluesseln (9.5.15)."""
        marke = self.data_dir / (SALT_FILE + ".umgestellt")
        if marke.exists():
            return
        with closing(self._connect()) as conn, conn:
            for zeile in conn.execute("SELECT id, topic, text FROM memory").fetchall():
                try:
                    conn.execute(
                        "UPDATE memory SET topic = ?, text = ? WHERE id = ?",
                        (self._cipher.rotate(str(zeile["topic"] or "")),
                         self._cipher.rotate(str(zeile["text"] or "")), zeile["id"]),
                    )
                except Exception:
                    continue
        marke.write_text("9.5.15\n", encoding="utf-8")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _setup(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS memory_revision "
                         "(id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL)")
            conn.execute("INSERT OR IGNORE INTO memory_revision VALUES (1, 0)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    topic TEXT NOT NULL DEFAULT '',
                    text TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                )
                """
            )

    def used_bytes(self) -> int:
        """Wie viel Platz das ganze Profil belegt -- Speicher, Verlauf,
        Zwischenspeicher, Uploads UND Bilder (aquaticy/budget.py, seit 9.5.15).

        Bis 9.5.14 zaehlte hier nur die Datenbank und der Upload-Ordner: die
        Bilder aus Recherchen und die KI-Bilder wuchsen an der Grenze vorbei.
        """
        from aquaticy.budget import used_bytes

        return used_bytes(self.data_dir, fresh=True)


    def grenze(self) -> int:
        """17.1.0: Die Speichergrenze dieses Profils -- bei Gaesten hoechstens 20 MB."""
        from aquaticy.budget import GAST_MARKE, GAST_MAX_BYTES

        if (self.data_dir / GAST_MARKE).exists():
            return min(MAX_BYTES, GAST_MAX_BYTES)
        return MAX_BYTES

    def usage(self) -> dict[str, object]:
        """Belegung in Zahlen, die sich anzeigen lassen."""
        used = self.used_bytes()
        grenze = self.grenze()
        return {
            "used_bytes": used,
            "limit_bytes": grenze,
            "used_mb": round(used / 1_000_000, 1),
            "limit_mb": round(grenze / 1_000_000),
            "percent": round(used / grenze * 100, 1),
            "entries": self.count(),
            "uploads": folder_bytes(self.data_dir / "uploads"),
        }

    def full(self) -> bool:
        return self.used_bytes() >= self.grenze()

    def revision(self) -> int:
        with closing(self._connect()) as conn:
            return int(conn.execute("SELECT version FROM memory_revision WHERE id=1").fetchone()[0])

    def invalidate_pending(self) -> None:
        with closing(self._connect()) as conn, conn:
            self._bump_revision(conn)

    @staticmethod
    def _bump_revision(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE memory_revision SET version=version+1 WHERE id=1")

    def iter_entries(self, *, topic_prefix: str = "") -> Iterator[Entry]:
        with closing(self._connect()) as conn:
            cursor = conn.execute("SELECT * FROM memory ORDER BY id DESC")
            while rows := cursor.fetchmany(100):
                for row in rows:
                    if topic_prefix:
                        try:
                            topic = self._cipher.decrypt(str(row["topic"] or ""))
                        except CipherError:
                            continue
                        if topic.casefold().split(":", 1)[0].strip() != topic_prefix.casefold():
                            continue
                    yield self._read(row)

    def remember(self, text: str, topic: str = "", *, replace_ids: Iterable[int] = (),
                 expected_revision: int | None = None) -> Entry:
        """Legt eine Notiz ab.

        Raises:
            ValueError: Bei leerem Text.
            MemoryFull: Wenn auch nach dem Aufraeumen kein Platz ist.
        """
        text = (text or "").strip()
        if not text:
            raise ValueError("Leerer Text.")
        text = text[:MAX_ENTRY_CHARS]
        topic = (topic or "").strip()[:80]

        encrypted_topic, encrypted_text = self._cipher.encrypt(topic), self._cipher.encrypt(text)
        incoming = len(encrypted_topic.encode()) + len(encrypted_text.encode()) + 8192
        if self.used_bytes() + incoming > self.grenze() * CLEANUP_AT:
            self.make_room()
        if self.used_bytes() + incoming > self.grenze():
            raise MemoryFull(
                f"Der Speicher ist voll ({self.grenze() // 1_000_000} MB). "
                "Lösche alte Chats, Hochgeladenes oder Notizen, die du nicht mehr brauchst."
            )

        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if expected_revision is not None:
                version = conn.execute(
                    "SELECT version FROM memory_revision WHERE id=1").fetchone()[0]
                if version != expected_revision:
                    raise ValueError("Der Speicher wurde inzwischen geändert.")
            if self.used_bytes() + incoming > self.grenze():
                raise MemoryFull("Die neue Notiz passt nicht mehr in deinen Speicher.")
            cur = conn.execute(
                "INSERT INTO memory (topic, text) VALUES (?, ?)",
                (encrypted_topic, encrypted_text),
            )
            new_id = int(cur.lastrowid or 0)
            for entry_id in replace_ids:
                if int(entry_id) != new_id:
                    conn.execute("DELETE FROM memory WHERE id=?", (int(entry_id),))
            self._bump_revision(conn)
            row = conn.execute("SELECT * FROM memory WHERE id = ?", (new_id,)).fetchone()
        return self._read(row)

    def recall(self, query: str = "", limit: int = MAX_RECALL) -> list[Entry]:
        """Sucht Notizen zu *query*; ohne Suchwort die juengsten.

        Gesucht wird nach dem Entschluesseln in Python -- verschluesselte
        Felder kann SQL nicht durchsehen. Dafuer holt die Abfrage nur ein
        begrenztes Fenster der juengsten Notizen.
        """
        needle = (query or "").strip().casefold()
        limit = max(1, min(limit, MAX_RECALL))
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM memory ORDER BY id DESC LIMIT ?",
                (limit if not needle else SEARCH_WINDOW,),
            ).fetchall()
        entries = [self._read(row) for row in rows]
        if not needle:
            return entries[:limit]

        hits = [entry for entry in entries if needle in f"{entry.topic} {entry.text}".casefold()]
        if not hits:
            words = [word for word in needle.split() if len(word) > 3][:4]
            hits = [
                entry
                for entry in entries
                if any(word in f"{entry.topic} {entry.text}".casefold() for word in words)
            ]
        return hits[:limit]

    def count(self) -> int:
        with closing(self._connect()) as conn:
            return int(conn.execute("SELECT COUNT(*) FROM memory").fetchone()[0])

    def all_entries(self, limit: int = 200) -> list[Entry]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM memory ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._read(row) for row in rows]

    def _read(self, row: sqlite3.Row) -> Entry:
        """Eine Zeile in eine lesbare Notiz verwandeln.

        Laesst sie sich nicht entschluesseln, steht das offen da -- der
        Chiffretext geht weder an den Nutzer noch an das Modell.
        """
        try:
            text = self._cipher.decrypt(str(row["text"] or ""))
            topic = self._cipher.decrypt(str(row["topic"] or ""))
        except CipherError:
            text, topic = UNREADABLE, ""
        return Entry(id=int(row["id"]), text=text, topic=topic,
                     created_at=str(row["created_at"] or ""))

    def forget(self, entry_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            deleted = conn.execute("DELETE FROM memory WHERE id = ?", (entry_id,)).rowcount > 0
            self._bump_revision(conn)
            return deleted

    def clear(self) -> int:
        """Loescht alle Notizen und gibt zurueck, wie viele es waren."""
        with closing(self._connect()) as conn, conn:
            count = int(conn.execute("SELECT COUNT(*) FROM memory").fetchone()[0])
            conn.execute("DELETE FROM memory")
            self._bump_revision(conn)
        self.compact()
        return count

    def clear_uploads(self) -> tuple[int, int]:
        """Loescht alle hochgeladenen Dateien. (Anzahl, Bytes)"""
        folder = self.data_dir / "uploads"
        removed = freed = 0
        if folder.is_symlink() or not folder.is_dir():
            return 0, 0
        for path in folder.iterdir():
            if path.is_symlink() or not path.is_file():
                continue
            try:
                size = path.stat().st_size
                path.unlink()
            except OSError:
                continue
            removed += 1
            freed += size
        return removed, freed

    def make_room(self) -> int:
        """Schafft Platz -- mit allem, was ersetzbar ist, nie mit Notizen.

        Zwischenspeicher, Bilder und alte Uploads gehen (aquaticy/budget.py).
        Notizen loescht niemand still: bis 9.5.15 fielen hier bei jedem
        Speichern ueber 90 % die hundert aeltesten weg, obwohl sie kaum Platz
        belegen. Reicht der Platz trotzdem nicht, lehnt ``remember`` ab und
        sagt, was man loeschen kann.
        """
        from aquaticy.budget import forget
        from aquaticy.budget import make_room as gemeinsam

        freed = gemeinsam(self.data_dir)
        forget(self.data_dir)
        folder = self.data_dir / "uploads"
        if folder.is_dir() and not folder.is_symlink():
            def modified(item: Path) -> float:
                try:
                    return item.stat().st_mtime
                except OSError:
                    return 0.0

            files = sorted(
                (item for item in folder.iterdir() if item.is_file() and not item.is_symlink()),
                key=modified,
            )
            for path in files:
                if self.used_bytes() <= self.grenze() * 0.7:
                    break
                try:
                    size = path.stat().st_size
                    path.unlink()
                    freed += size
                except OSError:
                    continue
        return freed

    def compact(self) -> None:
        """Gibt geloeschten Platz an das Dateisystem zurueck."""
        try:
            with closing(self._connect()) as conn:
                conn.execute("VACUUM")
        except sqlite3.Error:
            pass


def folder_bytes(folder: Path) -> int:
    """Wie viel Platz alle Dateien in *folder* belegen."""
    if not folder.is_dir():
        return 0
    total = 0
    for path in folder.iterdir():
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            continue
    return total


def human_size(count: int) -> str:
    """1536000 -> '1,5 MB'. Fuer Anzeigen, nicht fuer Rechnungen."""
    if count < 1000:
        return f"{count} B"
    if count < 1_000_000:
        return f"{count / 1000:.0f} KB"
    return f"{count / 1_000_000:.1f} MB".replace(".", ",")

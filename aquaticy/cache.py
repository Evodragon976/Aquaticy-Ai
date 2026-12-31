"""SQLite-Persistenz: Response-Cache (TTL) und Recherche-Verlauf.

Bewusst klein gehalten -- zwei Tabellen, keine ORM-Schicht.
"""

from __future__ import annotations

import builtins
import contextlib
import hashlib
import json
import sqlite3
import threading
import time
import weakref
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aquaticy import dateien
from aquaticy.media import KEEP_MARK, delete_snapshot, media_ids_in

SCHEMA = """
CREATE TABLE IF NOT EXISTS cache (
    key        TEXT PRIMARY KEY,
    kind       TEXT NOT NULL,
    label      TEXT NOT NULL,
    payload    TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS cache_expires_idx ON cache(expires_at);

CREATE TABLE IF NOT EXISTS history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    question   TEXT NOT NULL,
    answer     TEXT NOT NULL,
    meta       TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS history_session_idx ON history(session_id);

-- Ein Chat heisst normalerweise nach seiner ersten Frage. Wer ihn umbenennt,
-- bekommt hier einen Eintrag; die erste Frage bleibt unangetastet.
CREATE TABLE IF NOT EXISTS chat_titles (
    session_id TEXT PRIMARY KEY,
    title      TEXT NOT NULL
);

-- Ein Chat, in dem etwas steht, das noch niemand gelesen hat. Angelegt wird
-- der Eintrag von den Auftraegen: die stellen ihre Frage von selbst, oft
-- nachts, und die Antwort soll auffallen, ohne dass jemand danach sucht.
-- Beim Oeffnen faellt der Eintrag weg -- danach sieht der Chat aus wie jeder
-- andere.
CREATE TABLE IF NOT EXISTS chat_unread (
    session_id TEXT PRIMARY KEY,
    since      REAL NOT NULL,
    reason     TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at REAL NOT NULL,
    text       TEXT NOT NULL
);

-- Seit 13.0.0 Luna hat jeder Chat eine Art: "code" (Code-Modus) oder "chat" (Normal und
-- Pro). Die Art steht mit der ersten Antwort fest; "mode" ist der Modus der letzten Antwort.
-- Chats von frueher ohne Eintrag sind "chat".
CREATE TABLE IF NOT EXISTS chat_modes (
    session_id TEXT PRIMARY KEY,
    kind       TEXT NOT NULL CHECK(kind IN ('chat', 'code')),
    mode       TEXT NOT NULL DEFAULT 'normal'
);
CREATE TABLE IF NOT EXISTS secure_chats (session_id TEXT PRIMARY KEY);

-- Seit 9.5.32 liegen Chats verschluesselt (aquaticy/privacy.py). Steht hier
-- eine 1, sind auch die alten Zeilen umgeschrieben.
CREATE TABLE IF NOT EXISTS privacy_state (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


SEALED_COLUMNS = (("history", "question"), ("history", "answer"), ("history", "meta"),
                  ("chat_titles", "title"), ("notes", "text"))


CHAT_KINDS = ("chat", "code")
CHAT_MODES = ("normal", "pro", "code")

_CHAT_SUMMARIES_BASE = """
    SELECT h.session_id, h.turns, h.touched, first.question, title.title,
           unread.session_id IS NOT NULL AS unread,
           COALESCE(modes.kind, 'chat') AS kind, modes.mode AS mode,
           EXISTS(SELECT 1 FROM secure_chats s WHERE s.session_id = h.session_id) AS secure_pro
    FROM (
        SELECT session_id, MIN(id) AS first_id, MAX(id) AS last_id,
               COUNT(*) AS turns, MAX(created_at) AS touched
        FROM history GROUP BY session_id
    ) AS h
    JOIN history AS first ON first.id = h.first_id
    LEFT JOIN chat_titles AS title ON title.session_id = h.session_id
    LEFT JOIN chat_unread AS unread ON unread.session_id = h.session_id
    LEFT JOIN chat_modes AS modes ON modes.session_id = h.session_id
"""
CHAT_SUMMARIES = _CHAT_SUMMARIES_BASE + " ORDER BY h.last_id DESC"


def chat_kind_of(mode: str) -> str:
    """Die Art eines Chats zu einem Modus: Code-Chats und alle anderen (Normal, Pro)."""
    return "code" if str(mode or "").strip().lower() == "code" else "chat"


def _summaries(kind: str | None) -> tuple[str, tuple[Any, ...]]:
    if kind in CHAT_KINDS:
        return (_CHAT_SUMMARIES_BASE + " WHERE COALESCE(modes.kind, 'chat') = ?"
                " ORDER BY h.last_id DESC", (kind,))
    return CHAT_SUMMARIES, ()


def cache_key(kind: str, *parts: Any) -> str:
    """Stabiler Schluessel aus Art und beliebigen Bestandteilen."""
    raw = json.dumps([kind, *parts], ensure_ascii=False, sort_keys=True, default=str)
    return f"{kind}:{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]}"


def _chat_name(frage: str) -> str:
    """Ein Chat heisst nach seiner ersten Frage -- ohne den Inhalt angehaengter Dateien (21.1.2)."""
    from aquaticy.anhang import zeigen

    worte, dateinamen = zeigen(frage.strip())
    return worte or ", ".join(dateinamen)


def _history_metadata(raw: str) -> dict[str, Any]:
    from aquaticy.jsonutil import loads

    try:
        value = loads(raw or "{}")
    except (ValueError, TypeError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def _snippet(row: Any, needle: str, width: int = 110) -> str:
    """Die Stelle um den Treffer herum -- Frage bevorzugt, sonst Antwort.

    Die Frage steht vorn, weil sie kuerzer ist und man den eigenen Wortlaut
    schneller wiedererkennt als den der Antwort.
    """

    klein = needle.casefold()
    for feld in ("question", "answer"):
        text = " ".join(str(row[feld] or "").split())
        stelle = text.casefold().find(klein)
        if stelle < 0:
            continue
        offset = 0
        for index, char in enumerate(text):
            offset += len(char.casefold())
            if offset > stelle:
                stelle = index
                break
        von = max(0, stelle - width // 3)
        bis = min(len(text), stelle + len(needle) + width)
        return ("… " if von else "") + text[von:bis] + (" …" if bis < len(text) else "")
    return ""


@dataclass(slots=True)
class Note:
    """Ein Eintrag auf dem Merkzettel des Nutzers."""

    id: int
    created_at: float
    text: str


@dataclass(slots=True)
class HistoryEntry:
    """Ein abgeschlossener Frage/Antwort-Durchlauf."""

    id: int
    session_id: str
    created_at: float
    question: str
    answer: str
    meta: dict[str, Any]


PURGE_EVERY = 600.0
_LAST_PURGE: dict[str, float] = {}
_PURGE_LOCK = threading.Lock()


_INIT_LOCK = threading.Lock()
_INIT_LOCKS: weakref.WeakValueDictionary[str, threading.Lock] = weakref.WeakValueDictionary()


@contextmanager
def _initializing(path: Path) -> Iterator[None]:
    key = str(path.resolve())
    with _INIT_LOCK:
        lock = _INIT_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _INIT_LOCKS[key] = lock
    with lock:
        yield


class _FillingState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.fills: dict[str, tuple[threading.Lock, int]] = {}


_FILL_STATES: weakref.WeakValueDictionary[str, _FillingState] = weakref.WeakValueDictionary()


class Cache:
    """Schmaler Wrapper um eine SQLite-Datei."""

    def __init__(self, db_path: Path | str, ttl_hours: int = 24) -> None:
        self.db_path = Path(db_path)
        self.ttl_seconds = max(0, int(ttl_hours)) * 3600
        with _INIT_LOCK:
            self._fill_state = _FILL_STATES.setdefault(str(self.db_path.resolve()), _FillingState())
        self._fill_lock = self._fill_state.lock
        self._fills = self._fill_state.fills
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        from aquaticy.privacy import profile_sealer

        self._sealer = profile_sealer(self.db_path.parent)
        with _initializing(self.db_path):
            with self._connect() as conn:
                conn.executescript(SCHEMA)
                self._seal_old_rows(conn)
                clean_cache = self._seal_old_cache(conn)
            if clean_cache:
                with self._connect() as conn:
                    conn.execute("VACUUM")
                    busy, _, _ = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                    if not busy:
                        conn.execute("INSERT OR REPLACE INTO privacy_state VALUES ('cache', '2')")
        self._maybe_purge()

    def _seal(self, text: str, spalte: str) -> str:
        return self._sealer.seal_text(str(text or ""), spalte)

    def _open(self, text: Any, spalte: str) -> str:
        """Entschluesselt eine Spalte. Eine einzelne kaputte Zeile ergibt ""
        statt einer Ausnahme (9.5.34) -- sonst liess sich die ganze Chatliste
        nicht mehr oeffnen."""
        from aquaticy.memory import CipherError

        try:
            return self._sealer.open_text(str(text or ""), spalte)
        except (CipherError, UnicodeDecodeError):
            return ""

    def _seal_old_rows(self, conn: sqlite3.Connection) -> None:
        """Verschluesselt einmalig, was noch aus der Zeit vor 9.5.32 im Klartext liegt."""
        from aquaticy.privacy import TEXT_PREFIX

        fertig = conn.execute(
            "SELECT value FROM privacy_state WHERE name='chats'").fetchone()
        if fertig is not None and str(fertig[0]) == "1":
            return
        for tabelle, spalte in SEALED_COLUMNS:
            schluessel = "id" if tabelle != "chat_titles" else "session_id"
            zeilen = conn.execute(
                f"SELECT {schluessel}, {spalte} FROM {tabelle} "
                f"WHERE {spalte} != '' AND substr({spalte}, 1, ?) != ?",
                (len(TEXT_PREFIX), TEXT_PREFIX),
            ).fetchall()
            for zeile in zeilen:
                conn.execute(
                    f"UPDATE {tabelle} SET {spalte}=? WHERE {schluessel}=?",
                    (self._seal(str(zeile[1]), f"{tabelle}.{spalte}"), zeile[0]),
                )
        conn.execute("INSERT OR REPLACE INTO privacy_state (name, value) VALUES ('chats', '1')")

    def _seal_old_cache(self, conn: sqlite3.Connection) -> bool:
        """Alte Suchbegriffe und Rechercheergebnisse einmalig verschluesseln."""
        from aquaticy.budget import fits, note_written
        from aquaticy.privacy import TEXT_PREFIX

        state = conn.execute("SELECT value FROM privacy_state WHERE name='cache'").fetchone()
        if state is not None:
            return str(state[0]) != "2"

        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        state = conn.execute("SELECT value FROM privacy_state WHERE name='cache'").fetchone()
        if state is not None:
            return str(state[0]) != "2"

        conn.execute("PRAGMA secure_delete=ON")
        while True:
            rows = conn.execute(
                "SELECT * FROM cache WHERE (payload != '' AND substr(payload, 1, ?) != ?) OR "
                "(label != '' AND substr(label, 1, ?) != ?) LIMIT 32",
                (len(TEXT_PREFIX), TEXT_PREFIX, len(TEXT_PREFIX), TEXT_PREFIX),
            ).fetchall()
            if not rows:
                break
            for row in rows:
                payload = row["payload"]
                label = row["label"]
                sealed = (payload if payload.startswith(TEXT_PREFIX)
                          and self._open(payload, "cache.payload")
                          else self._seal(payload, "cache.payload"))

                title = (label if label.startswith(TEXT_PREFIX) and self._open(label, "cache.label")
                         else self._seal(label, "cache.label"))
                growth = max(0, len(sealed.encode()) + len(title.encode())
                             - len(payload.encode()) - len(label.encode()))
                keep = fits(self.db_path.parent, growth)

                conn.execute("DELETE FROM cache WHERE key=?", (row["key"],))
                if keep:
                    conn.execute("INSERT INTO cache VALUES (?, ?, ?, ?, ?, ?)",
                                 (row["key"], row["kind"], title, sealed,
                                  row["created_at"], row["expires_at"]))
                    note_written(self.db_path.parent, growth)

        conn.execute("INSERT OR REPLACE INTO privacy_state VALUES ('cache', '1')")
        return True

    @contextmanager
    def filling(self, key: str) -> Iterator[None]:
        """Gleiche Cache-Misses teilen einen Abruf, verschiedene bleiben parallel.

        Gilt fuer die Werkzeugkaesten, die diesen Profil-Cache teilen. Es
        werden weder Ergebnisse noch Schluessel anderer Profile geteilt.
        Nach dem Warten muss der Aufrufer den Cache erneut pruefen.
        """
        with self._fill_lock:
            lock, users = self._fills.get(key, (threading.Lock(), 0))
            self._fills[key] = (lock, users + 1)
        try:
            with lock:
                yield
        finally:
            with self._fill_lock:
                _, users = self._fills[key]
                if users == 1:
                    del self._fills[key]
                else:
                    self._fills[key] = (lock, users - 1)

    def _maybe_purge(self) -> None:
        """Raeumt Abgelaufenes weg -- hoechstens alle zehn Minuten je Datei (9.5.15).

        ``purge_expired`` gab es schon, nur rief es niemand regelmaessig auf:
        abgelaufene Eintraege blieben liegen, bis jemand genau sie las.
        """
        jetzt = time.monotonic()
        schluessel = str(self.db_path)
        with _PURGE_LOCK:
            if _LAST_PURGE.get(schluessel, -PURGE_EVERY) + PURGE_EVERY > jetzt:
                return
            _LAST_PURGE[schluessel] = jetzt
        with contextlib.suppress(sqlite3.Error):
            self.purge_expired()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=0)
        conn.row_factory = sqlite3.Row
        try:
            frist = time.monotonic() + 10
            while True:
                try:
                    conn.execute("PRAGMA journal_mode=WAL")
                    break
                except sqlite3.OperationalError as exc:
                    code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
                    if (code not in
                            (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                            or time.monotonic() >= frist):
                        raise
                    time.sleep(0.01)

            conn.execute("PRAGMA busy_timeout=10000")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def get(self, key: str) -> Any | None:
        """Gibt den gecachten Wert zurueck oder `None`, wenn abgelaufen/unbekannt."""
        now = time.time()
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute("SELECT payload, expires_at FROM cache WHERE key = ?", (key,))
            row = cur.fetchone()
            if row is None:
                return None
            if row["expires_at"] <= now:
                cur.execute("DELETE FROM cache WHERE key = ?", (key,))
                return None
            try:
                return json.loads(self._open(row["payload"], "cache.payload"))
            except json.JSONDecodeError:
                return None

    def set(
        self,
        key: str,
        value: Any,
        *,
        kind: str = "",
        label: str = "",
        ttl: int | None = None,
    ) -> None:
        """Legt *value* (JSON-serialisierbar) unter *key* ab."""
        now = time.time()
        ttl_seconds = self.ttl_seconds if ttl is None else max(0, ttl)
        payload = self._seal(json.dumps(value, ensure_ascii=False), "cache.payload")
        label = self._seal(label, "cache.label")

        from aquaticy.budget import fits, note_written, writing

        self._maybe_purge()
        groesse = len(payload.encode("utf-8")) + len(label.encode("utf-8"))

        with writing(self.db_path.parent):
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT length(CAST(payload AS BLOB)) + length(CAST(label AS BLOB)) "
                    "FROM cache WHERE key = ?", (key,)).fetchone()
                incoming = max(0, groesse - (int(row[0]) if row is not None else 0))
                if not fits(self.db_path.parent, incoming):
                    return
                conn.execute(
                    "INSERT OR REPLACE INTO cache "
                    "(key, kind, label, payload, created_at, expires_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (key, kind or key.split(":", 1)[0], label, payload, now, now + ttl_seconds),
                )
            note_written(self.db_path.parent, incoming)

    def purge_expired(self) -> int:
        """Loescht abgelaufene Eintraege, gibt deren Anzahl zurueck."""
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute("DELETE FROM cache WHERE expires_at <= ?", (time.time(),))
            return cur.rowcount

    def clear(self, kind: str | None = None) -> int:
        """Leert den Cache (optional nur eine Art)."""
        with self._connect() as conn, closing(conn.cursor()) as cur:
            if kind:
                cur.execute("DELETE FROM cache WHERE kind = ?", (kind,))
            else:
                cur.execute("DELETE FROM cache")
            return cur.rowcount

    def stats(self) -> dict[str, int]:
        """Anzahl gueltiger Eintraege je Art."""
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute(
                "SELECT kind, COUNT(*) AS n FROM cache WHERE expires_at >= ? GROUP BY kind",
                (time.time(),),
            )
            return {row["kind"]: row["n"] for row in cur.fetchall()}

    def add_history(
        self,
        session_id: str,
        question: str,
        answer: str,
        meta: dict[str, Any] | None = None,
        mode: str = "",
    ) -> int:
        """Legt einen Austausch ab.

        Args:
            mode: Der Modus der Antwort ("normal", "pro", "code"). Die erste Antwort legt die
                Art des Chats fest (Code-Chat oder Chat); danach aendert sich nur der Modus
                innerhalb dieser Art.

        Raises:
            StorageFull: Das Profil hat seine 400 MB erreicht (aquaticy/budget.py).
        """
        from aquaticy.budget import ensure_room, note_written

        daten = json.dumps(meta or {}, ensure_ascii=False)

        groesse = (len(question.encode()) + len(answer.encode()) + len(daten.encode())) * 4 // 3
        ensure_room(self.db_path.parent, groesse)
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute(
                "INSERT INTO history (session_id, created_at, question, answer, meta)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    session_id,
                    time.time(),
                    self._seal(question, "history.question"),
                    self._seal(answer, "history.answer"),
                    self._seal(daten, "history.meta"),
                ),
            )
            nummer = int(cur.lastrowid or 0)
            modus = str(mode or "").strip().lower()
            if modus in CHAT_MODES:
                self._note_mode(cur, session_id, modus)
        note_written(self.db_path.parent, groesse)
        return nummer

    @staticmethod
    def _note_mode(cur: sqlite3.Cursor, session_id: str, modus: str) -> None:
        art = chat_kind_of(modus)
        vorher = cur.execute("SELECT kind FROM chat_modes WHERE session_id = ?",
                             (session_id,)).fetchone()
        if vorher is None:
            (anzahl,) = cur.execute("SELECT COUNT(*) FROM history WHERE session_id = ?",
                                    (session_id,)).fetchone()
            # Ein Chat von frueher (schon Antworten, kein Eintrag) bleibt ein Chat.
            erste = art if int(anzahl) <= 1 else "chat"
            cur.execute("INSERT INTO chat_modes (session_id, kind, mode) VALUES (?, ?, ?)",
                        (session_id, erste, modus if erste == art else "normal"))
        elif str(vorher[0]) == art:
            cur.execute("UPDATE chat_modes SET mode = ? WHERE session_id = ?",
                        (modus, session_id))

    def chat_mode(self, session_id: str) -> dict[str, str] | None:
        """Art und Modus eines Chats -- oder None, wenn es ihn (noch) nicht gibt."""
        session_id = str(session_id or "").strip()
        if not session_id:
            return None
        with self._connect() as conn, closing(conn.cursor()) as cur:
            row = cur.execute("SELECT kind, mode FROM chat_modes WHERE session_id = ?",
                              (session_id,)).fetchone()
            if row is not None:
                return {"kind": str(row["kind"]), "mode": str(row["mode"])}
            da = cur.execute("SELECT 1 FROM history WHERE session_id = ? LIMIT 1",
                             (session_id,)).fetchone()
        return {"kind": "chat", "mode": "normal"} if da is not None else None

    def mark_secure_chat(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO secure_chats VALUES (?)", (session_id,))

    def latest_secure_chat(self) -> str:
        """Der zuletzt benutzte Secure-Pro-Chat -- oder "" (14.1.3 Luna)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT s.session_id FROM secure_chats s LEFT JOIN history h "
                "ON h.session_id = s.session_id GROUP BY s.session_id "
                "ORDER BY COALESCE(MAX(h.created_at), 0) DESC LIMIT 1").fetchone()
        return str(row[0]) if row is not None else ""

    def is_secure_chat(self, session_id: str) -> bool:
        with self._connect() as conn:
            return conn.execute("SELECT 1 FROM secure_chats WHERE session_id = ?",
                                (session_id,)).fetchone() is not None

    def recent_history(self, limit: int = 20, session_id: str | None = None, *,
                       kind: str | None = None) -> list[HistoryEntry]:
        query = "SELECT h.* FROM history h"
        params: list[Any] = []
        conditions: list[str] = []
        if kind in CHAT_KINDS:
            query += " LEFT JOIN chat_modes m ON m.session_id = h.session_id"
            conditions.append("COALESCE(m.kind, 'chat') = ?")
            params.append(kind)
        if session_id:
            conditions.append("h.session_id = ?")
            params.append(session_id)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY h.id DESC LIMIT ?"

        params.append(max(1, int(limit)))
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
        return [
            HistoryEntry(
                id=row["id"],
                session_id=row["session_id"],
                created_at=row["created_at"],
                question=self._open(row["question"], "history.question"),
                answer=self._open(row["answer"], "history.answer"),
                meta=_history_metadata(self._open(row["meta"], "history.meta")),
            )
            for row in reversed(rows)
        ]

    MAX_NOTE_LENGTH = 500

    def mark_unread(self, session_id: str, reason: str = "auftrag") -> None:
        """Merkt vor, dass in diesem Chat etwas Ungelesenes steht."""
        session_id = str(session_id or "").strip()
        if not session_id:
            return
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO chat_unread (session_id, since, reason) VALUES (?, ?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET since = excluded.since, "
                "reason = excluded.reason",
                (session_id, time.time(), str(reason or "")[:40]),
            )

    def clear_unread(self, session_id: str) -> None:
        """Gelesen. Ab jetzt ist es ein Chat wie jeder andere."""
        session_id = str(session_id or "").strip()
        if not session_id:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM chat_unread WHERE session_id = ?", (session_id,))

    def unread_chats(self) -> builtins.set[str]:
        """Alle Chats, in denen etwas Ungelesenes steht."""
        with self._connect() as conn, closing(conn.cursor()) as cur:
            rows = cur.execute("SELECT session_id FROM chat_unread").fetchall()
        return {str(row["session_id"]) for row in rows}

    def recent_chats(self, limit: int = 30, kind: str | None = None) -> list[dict[str, Any]]:
        """Die letzten Chats, juengster zuerst.

        Ein Chat ist eine Sitzung, kein einzelner Austausch. Benannt wird er
        nach der ERSTEN Frage darin -- so wie man einen Ordner nach dem
        benennt, weswegen man ihn angelegt hat.
        """
        sql, werte = _summaries(kind)
        with self._connect() as conn, closing(conn.execute(
            sql + " LIMIT ?", (*werte, max(0, int(limit))),
        )) as rows:
            return [self._chat_summary(row) for row in rows]

    def _chat_summary(self, row: sqlite3.Row) -> dict[str, Any]:
        title = self._open(row["title"], "chat_titles.title").strip()
        return {
            "session_id": row["session_id"],
            "title": title or _chat_name(self._open(row["question"], "history.question")),
            "renamed": bool(title),
            "turns": int(row["turns"]),
            "touched": float(row["touched"] or 0.0),
            "unread": bool(row["unread"]),
            "kind": str(row["kind"]),
            "mode": str(row["mode"] or ""),
            "secure_pro": bool(row["secure_pro"]),
        }

    def search_chats(self, needle: str, limit: int = 30,
                     kind: str | None = None) -> list[dict[str, Any]]:
        """Chats, in denen *needle* vorkommt -- im Namen oder im Gespraech.

        Gesucht wird ueber beides: den Titel und den Wortlaut der Fragen und
        Antworten. Wer nach "Mietvertrag" sucht, will den Chat auch dann
        finden, wenn er "Frage zur Wohnung" heisst.

        Zurueck kommt dieselbe Form wie bei `recent_chats`, ergaenzt um
        `snippet` -- die Stelle, an der es passt. Ohne die Stelle muesste man
        jeden Treffer oeffnen, um zu sehen, warum er einer ist.
        """
        needle = " ".join(str(needle).split())
        limit = max(0, int(limit))
        if not needle or not limit:
            return []

        klein = needle.casefold()
        matches: list[dict[str, Any]] = []
        sql, werte = _summaries(kind)
        with self._connect() as conn, closing(conn.execute(sql, werte)) as chats:
            for row in chats:
                snippet = ""
                matched = False
                title = self._open(row["title"], "chat_titles.title").strip()
                with closing(conn.execute(
                    "SELECT question, answer FROM history WHERE session_id=? ORDER BY id",
                    (row["session_id"],),
                )) as turns:
                    for turn in turns:
                        question = self._open(turn["question"], "history.question")
                        answer = self._open(turn["answer"], "history.answer")
                        # 20.2.5: Zeilenumbrueche zaehlen wie Leerzeichen (wie im Suchwort).
                        if any(klein in " ".join(text.split()).casefold()
                               for text in (question, answer)):
                            snippet = _snippet({"question": question, "answer": answer}, needle)
                            matched = True
                            break
                if matched or klein in title.casefold():
                    chat = self._chat_summary(row)
                    matches.append({**chat, "snippet": snippet})
                    if len(matches) >= limit:
                        break
        return matches

    def rename_chat(self, session_id: str, title: str) -> str:
        """Gibt einem Chat einen eigenen Namen. Leer = zurueck zur ersten Frage."""
        session_id = (session_id or "").strip()
        title = " ".join((title or "").split())[:120]
        if not session_id:
            return ""
        from aquaticy.budget import ensure_room, note_written

        sealed = self._seal(title, "chat_titles.title") if title else ""
        growth = len(sealed.encode("utf-8")) + 8192 if title else 0
        if title:
            ensure_room(self.db_path.parent, growth)
        with self._connect() as conn, closing(conn.cursor()) as cur:
            if title:
                cur.execute(
                    "INSERT INTO chat_titles (session_id, title) VALUES (?, ?) "
                    "ON CONFLICT(session_id) DO UPDATE SET title = excluded.title",
                    (session_id, sealed),
                )
            else:
                cur.execute("DELETE FROM chat_titles WHERE session_id = ?", (session_id,))
            conn.commit()
        note_written(self.db_path.parent, growth)
        return title

    def delete_chat(self, session_id: str) -> int:
        """Loescht einen Chat samt seinem eigenen Namen.

        Returns:
            Wie viele Austausche geloescht wurden.
        """
        session_id = (session_id or "").strip()
        if not session_id:
            return 0
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute("SELECT meta FROM history WHERE session_id = ?", (session_id,))
            bilder: set[str] = set()
            eigene: set[str] = set()
            for zeile in cur.fetchall():
                with contextlib.suppress(json.JSONDecodeError, TypeError, ValueError):
                    meta = json.loads(self._open(zeile["meta"], "history.meta") or "{}")
                    bilder |= media_ids_in(meta)
                    eigene |= dateien.ids_in(meta)
            cur.execute("DELETE FROM history WHERE session_id = ?", (session_id,))
            removed = cur.rowcount
            cur.execute("DELETE FROM chat_titles WHERE session_id = ?", (session_id,))

            cur.execute("DELETE FROM chat_unread WHERE session_id = ?", (session_id,))
            cur.execute("DELETE FROM chat_modes WHERE session_id = ?", (session_id,))
            cur.execute("DELETE FROM secure_chats WHERE session_id = ?", (session_id,))
            # 20.4.1: auch die Marke "Antwort noch nicht gesehen" (uistate.OffeneAntworten). Sonst
            # oeffnete die Seite den geloeschten Chat noch eine Woche lang -- leer.
            with contextlib.suppress(sqlite3.OperationalError):  # Tabelle erst seit dem 1. Lauf da
                cur.execute("DELETE FROM offene_antworten WHERE chat = ?", (session_id,))
            shared: set[str] = set()
            if bilder:
                for other in conn.execute("SELECT meta FROM history"):
                    with contextlib.suppress(json.JSONDecodeError, TypeError, ValueError):
                        shared |= media_ids_in(json.loads(
                            self._open(other["meta"], "history.meta") or "{}")) & bilder
                    if shared >= bilder:
                        break
            bilder -= shared
            conn.commit()
        for media_id in bilder:
            if KEEP_MARK not in media_id:
                delete_snapshot(self.db_path.parent, media_id)
        for kennung in eigene:
            dateien.loeschen(self.db_path.parent, kennung)
        return max(0, removed)

    def delete_turn(self, session_id: str, nummer: int) -> bool:
        """Loescht einen einzelnen Austausch (21.1.2): "Wiederholen" hat ihn ersetzt."""
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute("DELETE FROM history WHERE id = ? AND session_id = ?",
                        (int(nummer), str(session_id)))
            return bool(cur.rowcount)

    def chat_history(self, session_id: str, limit: int = 100_000) -> list[HistoryEntry]:
        """Alle Fragen und Antworten eines Chats, aelteste zuerst.

        20.2.5: wirklich alle. Vorher fehlte beim Oeffnen und beim Exportieren eines langen
        Chats der Anfang (nur die letzten 100), ohne dass es jemand merkte.

        `recent_history` liefert schon in dieser Reihenfolge -- ein zweites
        Umdrehen wuerde den Chat rueckwaerts anzeigen.
        """
        if not str(session_id or "").strip():
            return []
        return self.recent_history(limit=limit, session_id=session_id)

    def add_note(self, text: str) -> int:
        """Merkt sich *text* dauerhaft -- ueber Sitzungen hinweg."""
        text = " ".join(str(text).split())[: self.MAX_NOTE_LENGTH]
        if not text:
            return 0
        from aquaticy.budget import ensure_room, note_written

        sealed = self._seal(text, "notes.text")
        growth = len(sealed.encode("utf-8")) + 8192
        ensure_room(self.db_path.parent, growth)
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute(
                "INSERT INTO notes (created_at, text) VALUES (?, ?)",
                (time.time(), sealed),
            )
            entry_id = int(cur.lastrowid or 0)
        note_written(self.db_path.parent, growth)
        return entry_id

    def list_notes(self, limit: int = 100_000) -> list[Note]:
        """Alle Notizen, neueste zuletzt.

        20.2.5: wirklich alle. Vorher zeigten /notes, die Oberflaeche und ``aquaticy notes`` nur
        die 50 neuesten -- aeltere konnte niemand mehr sehen oder einzeln loeschen.
        """
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute("SELECT * FROM notes ORDER BY id DESC LIMIT ?", (limit,))
            rows = cur.fetchall()
        return [
            Note(id=row["id"], created_at=row["created_at"],
                 text=self._open(row["text"], "notes.text"))
            for row in reversed(rows)
        ]

    def delete_note(self, note_id: int) -> bool:
        # 18.2.2: Groesser als SQLite zaehlt -- vorher OverflowError statt "gibt es nicht"
        # (aquaticy notes --delete 99999999999999999999, /notes delete ...).
        if not 0 < note_id < 2**63:
            return False
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            return cur.rowcount > 0

    def clear_notes(self) -> int:
        with self._connect() as conn, closing(conn.cursor()) as cur:
            cur.execute("DELETE FROM notes")
            return cur.rowcount

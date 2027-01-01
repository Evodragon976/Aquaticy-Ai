"""Der Zustand der Oberflaeche -- auf dem Server, nicht im Browser.

Bis hierher lagen Erscheinungsbild, Arbeitsweise und die Schalter der
Modellauswahl im ``localStorage``. Das hatte drei Nachteile, und alle drei
faellt man erst spaeter auf die Fuesse:

* **Jedes Geraet wusste etwas anderes.** Am Rechner dunkel, am Handy hell;
  am Rechner Code-Modus, am Handy nicht. Es ist dieselbe Person und dasselbe
  Aquaticy -- es sollte auch derselbe Zustand sein.
* **Der Browser entschied.** Was er schickte, wurde geglaubt. Ein Tippfehler
  im Skript, ein alter Tab, ein zurechtgebogener Aufruf: alles kam bis zum
  Modell durch. Der Server hatte keine eigene Wahrheit, gegen die er haette
  pruefen koennen.
* **Es blinkte.** Die Seite kam hell an und wurde erst dunkel, nachdem das
  Skript gelaufen war.

Hier liegt jetzt die Wahrheit. Der Browser darf sie **vorschlagen**; was
gilt, entscheidet diese Datei -- jeder Wert gegen eine Liste erlaubter
Werte, alles andere faellt auf den Standard zurueck. Beim Ausliefern der
Seite wird der Zustand gleich mitgegeben, deshalb blinkt auch nichts mehr.

Abgelegt wird als eine einzige Zeile in derselben Datenbank wie der Rest.
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

PALETTES = (
    "",
    "mono",
    "custom",
)


DESIGN_KEYS = ("accent", "bg", "sidebar")


DEFAULT_DESIGN: dict[str, str] = {key: "" for key in DESIGN_KEYS}


_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def clean_design(value: Any) -> dict[str, str]:
    """Macht aus dem Vorschlag ein sauberes Design: nur bekannte Farbwerte."""
    design = dict(DEFAULT_DESIGN)
    if not isinstance(value, dict):
        return design
    for key in DESIGN_KEYS:
        farbe = str(value.get(key) or "").strip().lower()
        if _HEX.fullmatch(farbe):
            design[key] = farbe
    return design


LANGUAGES = ("de", "en")


THEMES = ("light", "dark", "system")


FONT_SIZES = ("normal", "small", "large")


# 21.3.4: "Pro" ist kein Modus mehr, sondern die Denktiefe "Extra High" -- in Normal und Code.
MODES = ("normal", "code")


EFFORTS = ("low", "medium", "high", "xhigh")


AGENT_COUNTS = range(1, 51)


FIELDS: dict[str, tuple[Any, Any]] = {
    "theme": ("system", THEMES),
    "palette": ("", PALETTES),
    "design": (DEFAULT_DESIGN, dict),
    "lang": ("de", LANGUAGES),
    "fontsize": ("normal", FONT_SIZES),
    "mode": ("normal", MODES),
    "effort": ("medium", EFFORTS),
    "structured": (False, bool),
    "recheck": (False, bool),
    "online": (True, bool),
    "sandbox": (False, bool),
    "denken": (False, bool),
    "load": (False, bool),
    "agents": (12, AGENT_COUNTS),
    "fast": (False, bool),  # 18.0.0: Blitz neben der Modellwahl
    "visual_sources": (False, bool),
    # 19.1.3: Rueckfragen im Code-Modus (Schild neben dem Mikrofon).
    "rueckfragen": ("normal", ("nachfragen", "normal", "selbststaendig")),

    "autoscroll": (True, bool),
    "voice_ok": (False, bool),
    # 21.1.2: Zuhoeren mit dem Modell auf dem eigenen Rechner -- eine eigene Zustimmung.
    "voice_lokal_ok": (False, bool),
}


_YES = frozenset({True, "1", "true", "True", "on", "ja", "yes"})
_NO = frozenset({False, "0", "false", "False", "off", "nein", "no", "", None})

SCHEMA = """
CREATE TABLE IF NOT EXISTS uistate (
    id    INTEGER PRIMARY KEY CHECK (id = 1),
    state TEXT NOT NULL DEFAULT '{}'
);
"""


def defaults() -> dict[str, Any]:
    """Der Zustand, mit dem eine frische Oberflaeche startet."""
    return {
        name: (dict(standard) if isinstance(standard, dict) else standard)
        for name, (standard, _) in FIELDS.items()
    }


def clean_flag(value: Any, standard: bool) -> bool:
    """Macht aus dem, was der Browser schickt, einen Wahrheitswert.

    Was weder eindeutig ja noch eindeutig nein ist, bleibt beim Standard.
    Raten waere hier die schlechtere Wahl: ein falsch verstandenes "aus"
    schaltet eine Recherche an, die Minuten dauert.
    """
    if isinstance(value, str):
        value = value.strip()
    elif value is not None and not isinstance(value, (bool, int, float)):
        return standard
    if value in _YES:
        return True
    if value in _NO:
        return False
    return standard


def clean(raw: Any, *, base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Prueft einen Vorschlag aus dem Browser gegen die erlaubten Werte.

    Unbekannte Felder fallen weg, unerlaubte Werte fallen auf den bisherigen
    Stand zurueck. Es kommt immer ein vollstaendiger, gueltiger Zustand
    heraus -- nie ein halber.
    """
    stand = dict(defaults())
    if base:
        for name, wert in base.items():
            if name in FIELDS:
                stand[name] = wert
    if not isinstance(raw, dict):
        return stand
    if str(raw.get("mode") or "").strip() == "pro":
        # Vor 21.3.4 gespeichert, oder ein alter Tab: Pro heisst jetzt Normal mit "Extra High".
        raw = {**raw, "mode": "normal", "effort": "xhigh"}
    for name, (standard, erlaubt) in FIELDS.items():
        if name not in raw:
            continue
        wert = raw[name]
        if erlaubt is bool:
            stand[name] = clean_flag(wert, bool(stand.get(name, standard)))
        elif erlaubt is dict:
            stand[name] = clean_design(wert)
        elif isinstance(erlaubt, range):
            try:
                number = Decimal(str(wert))
                if (isinstance(wert, bool) or not number.is_finite()
                        or number != number.to_integral_value() or number not in erlaubt):
                    continue
                zahl = int(number)
            except (TypeError, ValueError, OverflowError, InvalidOperation):
                continue
            if zahl in erlaubt:
                stand[name] = zahl
        else:
            text = str(wert or "").strip()
            stand[name] = text if text in erlaubt else stand.get(name, standard)
    return stand


def wirksam(stand: dict[str, Any], *, bilder: bool = True) -> dict[str, Any]:
    """Was mit diesem Zustand wirklich gilt (21.3.4).

    "Extra High" schaltet alle Funktionen an und stellt die Agenten auf die Hoechstzahl. Die
    eigenen Schalter bleiben gespeichert, wie sie sind: Waehlt jemand wieder eine andere Denktiefe,
    gelten sie wie vorher. Was Sicherheit betrifft -- Internet fuer die virtual machine, die
    Rueckfragen, die Leitplanken --, gehoert nicht dazu und bleibt beim Nutzer.

    Args:
        bilder: Gibt es ein Modell, das Bilder versteht? Ohne eines gehen Webcams und
            Satellitenbilder nicht.
    """
    if stand.get("effort") != "xhigh":
        return dict(stand)
    code = stand.get("mode") == "code"
    return {**stand, "structured": True, "recheck": True, "online": True, "denken": True,
            "sandbox": code or bool(stand.get("sandbox")), "agents": AGENT_COUNTS[-1],
            "visual_sources": bilder and not code, "fast": False}


_SPERREN: weakref.WeakValueDictionary[str, threading.Lock] = weakref.WeakValueDictionary()
_SPERREN_LOCK = threading.Lock()


def _sperre_fuer(pfad: Path) -> threading.Lock:
    schluessel = str(pfad.resolve())
    with _SPERREN_LOCK:
        return _SPERREN.setdefault(schluessel, threading.Lock())


class UIState:
    """Liest und schreibt den Zustand der Oberflaeche."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self._lock = _sperre_fuer(self.db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def read(self) -> dict[str, Any]:
        """Der gueltige Zustand. Faellt immer auf etwas Brauchbares zurueck."""
        try:
            with self._connect() as conn:
                row = conn.execute("SELECT state FROM uistate WHERE id = 1").fetchone()
        except sqlite3.Error:
            return defaults()
        if not row:
            return defaults()
        try:
            gespeichert = json.loads(row["state"])
        except (TypeError, ValueError):
            return defaults()

        return clean(gespeichert)

    def write(self, raw: Any) -> dict[str, Any]:
        """Uebernimmt einen Vorschlag und gibt zurueck, was wirklich gilt."""
        with self._lock:
            try:
                with self._connect() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    row = conn.execute("SELECT state FROM uistate WHERE id = 1").fetchone()
                    try:
                        base = clean(json.loads(row["state"])) if row else defaults()
                    except (TypeError, ValueError):
                        base = defaults()
                    neu = clean(raw, base=base)
                    conn.execute(
                        "INSERT INTO uistate (id, state) VALUES (1, ?) "
                        "ON CONFLICT(id) DO UPDATE SET state = excluded.state",
                        (json.dumps(neu, ensure_ascii=False),),
                    )
            except sqlite3.Error as exc:
                raise OSError("Die Einstellungen konnten nicht gespeichert werden.") from exc
            return neu

    def reset(self) -> dict[str, Any]:
        """Zurueck auf Anfang."""
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM uistate")
        return defaults()


#: 17.3.1: So lange bleibt eine fertige, noch nicht angezeigte Antwort vorgemerkt.
OFFEN_TAGE = 7
#: 17.3.1: Erst danach gilt ein Lauf ohne Ende als unterbrochen -- laenger, als eine Funktion auf
#: Vercel laufen darf, und laenger als ein normaler Lauf am eigenen Rechner.
UNTERBROCHEN_NACH = 30 * 60

OFFEN_SCHEMA = """
CREATE TABLE IF NOT EXISTS offene_antworten (
    run      TEXT PRIMARY KEY,
    chat     TEXT NOT NULL DEFAULT '',
    started  REAL NOT NULL,
    finished REAL NOT NULL DEFAULT 0
);
"""


class OffeneAntworten:
    """17.3.1: Laeufe, deren Antwort der Browser noch nicht angezeigt hat.

    Nur Kennungen und Zeiten -- die Frage und die Antwort stehen ohnehin im Chat. Liegt die
    Datenbank nicht (mehr) da, etwa weil ein Gast geloescht wurde, legt *anlegen=False* sie nicht
    neu an; dann passiert einfach nichts.
    """

    def __init__(self, db_path: Path | str, *, anlegen: bool = True) -> None:
        self.db_path = Path(db_path)
        self._anlegen = anlegen

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._anlegen:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.db_path, timeout=10)
        else:
            conn = sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=rw", uri=True,
                                   timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(OFFEN_SCHEMA)
            yield conn
            conn.commit()
        finally:
            conn.close()

    def begin(self, run: str, chat: str = "", jetzt: float | None = None) -> None:
        stempel = time.time() if jetzt is None else jetzt
        with self._connect() as conn:
            conn.execute("DELETE FROM offene_antworten WHERE started < ?",
                         (stempel - OFFEN_TAGE * 86400,))
            conn.execute("INSERT OR REPLACE INTO offene_antworten (run, chat, started, finished)"
                         " VALUES (?, ?, ?, 0)", (str(run)[:64], str(chat or "")[:128], stempel))

    def finish(self, run: str, chat: str = "", jetzt: float | None = None) -> None:
        stempel = time.time() if jetzt is None else jetzt
        with self._connect() as conn:
            conn.execute("UPDATE offene_antworten SET finished = ?,"
                         " chat = CASE WHEN ? != '' THEN ? ELSE chat END WHERE run = ?",
                         (stempel, str(chat or "")[:128], str(chat or "")[:128], str(run)[:64]))

    def seen(self, run: str) -> bool:
        with self._connect() as conn:
            return bool(conn.execute("DELETE FROM offene_antworten WHERE run = ?",
                                     (str(run)[:64],)).rowcount)

    def pending(self, lebt: Any = None, jetzt: float | None = None, chat: str | None = None,
                gibt_es: Callable[[str], bool] | None = None) -> dict[str, Any] | None:
        """Die juengste Antwort, die der Browser noch zeigen sollte -- oder None.

        Args:
            lebt: Funktion run -> bool. Ein Lauf, der noch laeuft, ist nie "unterbrochen".
            chat: Nur Antworten aus diesem Chat. None: aus allen Chats des Kontos.
            gibt_es: Steht zu diesem Chat etwas im Verlauf? Einen geloeschten Chat und einen, dessen
                erste Frage unterbrochen wurde, kann die Seite nicht oeffnen (20.4.1).
        """
        stempel = time.time() if jetzt is None else jetzt
        try:
            with self._connect() as conn:
                conn.execute("DELETE FROM offene_antworten WHERE started < ?",
                             (stempel - OFFEN_TAGE * 86400,))
                zeilen = conn.execute("SELECT run, chat, started, finished FROM offene_antworten"
                                      " ORDER BY started DESC LIMIT 20").fetchall()
        except sqlite3.Error:
            return None
        for zeile in zeilen:
            if not zeile["chat"] or (chat is not None and zeile["chat"] != chat):
                continue
            fertig = float(zeile["finished"] or 0) > 0
            if not fertig and (stempel - float(zeile["started"]) < UNTERBROCHEN_NACH
                               or (lebt is not None and lebt(zeile["run"]))):
                continue
            da = gibt_es is None or gibt_es(zeile["chat"])
            if fertig and not da:
                with contextlib.suppress(sqlite3.Error):
                    self.seen(zeile["run"])  # nichts mehr zu zeigen
                continue
            return {"running": False, "resume": True, "stored": True, "id": zeile["run"],
                    "chat": zeile["chat"] if da else "", "interrupted": not fertig,
                    "question": ""}
        return None

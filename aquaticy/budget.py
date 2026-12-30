"""Ein gemeinsamer Speicherdeckel je Profil: 400 MB fuer alles (seit 9.5.15).

Bis 9.5.14 pruefte nur der Speicher (aquaticy/memory.py) die 400-MB-Grenze --
Zwischenspeicher, Chatverlauf und Bilder wuchsen daran vorbei, und die
Anzeige nannte eine Zahl, die nicht alles umfasste. Jetzt zaehlt hier ALLES,
was im Ordner eines Profils liegt: die Datenbank (Speicher, Verlauf,
Zwischenspeicher, Merkzettel, Auftraege), hochgeladene Dateien, Bilder aus
Recherchen, KI-Bilder und festgehaltene Bilder von Auftraegen.

Wird es eng (90 %), raeumt ``make_room`` auf -- in dieser Reihenfolge, vom
Ersetzbaren zum Eigenen:

1. abgelaufene und danach alle Eintraege im Zwischenspeicher (kommen beim
   naechsten Abruf wieder),
2. Momentaufnahmen aus Recherchen (die aeltesten zuerst),
3. hochgeladene Dateien (die aeltesten zuerst),
4. KI-Bilder (die aeltesten zuerst),
5. Dateien, die Aquaticy erstellt hat (die aeltesten zuerst, 20.3.0).

Notizen, Verlauf und die Bilder von Auftraegen loescht niemand still. Reicht
das Aufraeumen nicht, wird NICHTS Neues mehr angelegt (``StorageFull``) --
mit einem Satz, was man loeschen kann.
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
import stat
import threading
import time
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

MAX_BYTES = 400_000_000
#: 17.1.0: Ein Gast ist nur fuer einen Tab da -- sein Profil (mit der Datei GAST_MARKE) hat
#: hoechstens 20 MB. Sonst fuellten drei Gaeste je Adresse 1,2 GB.
GAST_MAX_BYTES = 20_000_000
GAST_MARKE = ".gast"


CLEANUP_AT = 0.9


CLEANUP_TO = 0.7


MEASURE_SECONDS = 3.0

#: Ordner, die nicht zum Profil zaehlen. ``users`` gehoert anderen Konten, ``cluster`` dem Verbund
#: (samt Sicherung der frueheren Daten). Der Rest sind Programme und Modelle, die Aquaticy selbst
#: geholt hat. Das betrifft das Terminal: Sein Profil ist der ganze Datenordner. 21.0.1: Dort
#: machten Programme den Speicher voll, und Aquaticy loeschte dafuer alte Bilder und Uploads.
NICHT_GEZAEHLT = frozenset({"users", "cluster", "voice-models", "unsloth", "llama.cpp",
                            "signal-cli", "cloudflared"})

_messungen: dict[str, tuple[float, int]] = {}
_lock = threading.Lock()


_WRITE_LOCKS: weakref.WeakValueDictionary[str, Any] = weakref.WeakValueDictionary()


@contextmanager
def writing(data_dir: Path | str) -> Iterator[None]:
    key = str(Path(data_dir).resolve())
    with _lock:
        lock = _WRITE_LOCKS.setdefault(key, threading.RLock())
    with lock:
        try:
            yield
        finally:
            forget(data_dir)


class StorageFull(OSError):
    """Das Profil hat seine 400 MB erreicht -- auch nach dem Aufraeumen."""


def _dateien(data_dir: Path) -> list[Path]:
    """Alle Dateien eines Profils -- ohne :data:`NICHT_GEZAEHLT`.

    20.2.5: os.walk statt rglob. Loescht ein Coworker oder die virtual machine waehrend der
    Messung einen Ordner, brach rglob mit FileNotFoundError ab -- und mit ihm das Speichern,
    das gerade messen wollte. os.walk laesst den verschwundenen Ordner aus.
    """
    gefunden: list[Path] = []
    for wurzel, ordner, namen in os.walk(data_dir, followlinks=False):
        if Path(wurzel) == data_dir:
            ordner[:] = [o for o in ordner if o not in NICHT_GEZAEHLT]
        for name in namen:
            pfad = Path(wurzel, name)
            with contextlib.suppress(OSError):
                if stat.S_ISREG(pfad.lstat().st_mode):
                    gefunden.append(pfad)
    return gefunden


def used_bytes(data_dir: Path | str, *, fresh: bool = False) -> int:
    """Wie viel das Profil belegt -- alles zusammen."""
    ordner = Path(data_dir)
    schluessel = str(ordner.resolve()) if ordner.exists() else str(ordner)
    jetzt = time.monotonic()
    if not fresh:
        with _lock:
            bekannt = _messungen.get(schluessel)
        if bekannt and bekannt[0] > jetzt:
            return bekannt[1]
    summe = 0
    for datei in _dateien(ordner):
        with contextlib.suppress(OSError):
            summe += datei.stat().st_size
    with _lock:
        _messungen[schluessel] = (jetzt + MEASURE_SECONDS, summe)
    return summe


def note_written(data_dir: Path | str, amount: int) -> None:
    """Rechnet Geschriebenes gleich in die Messung ein (9.5.34).

    Die Messung gilt drei Sekunden -- ohne das pruefte eine schnelle Folge von
    Schreibvorgaengen jeden gegen denselben alten Stand, und der Deckel liess
    sich ueberschreiten.
    """
    ordner = Path(data_dir)
    schluessel = str(ordner.resolve()) if ordner.exists() else str(ordner)
    with _lock:
        bekannt = _messungen.get(schluessel)
        if bekannt:
            _messungen[schluessel] = (bekannt[0], bekannt[1] + max(0, int(amount)))


def grenze(data_dir: Path | str) -> int:
    """17.1.0: Die Speichergrenze dieses Profils -- bei Gaesten GAST_MAX_BYTES."""
    if (Path(data_dir) / GAST_MARKE).exists():
        return min(MAX_BYTES, GAST_MAX_BYTES)
    return MAX_BYTES


def fits(data_dir: Path | str, incoming: int = 0) -> bool:
    """Passt *incoming* unter die Aufraeum-Schwelle -- ohne aufzuraeumen?"""
    return used_bytes(data_dir) + max(0, incoming) <= grenze(data_dir) * CLEANUP_AT


def forget(data_dir: Path | str | None = None) -> None:
    """Messungen vergessen -- nach dem Loeschen, und fuer Tests."""
    with _lock:
        if data_dir is None:
            _messungen.clear()
        else:
            ordner = Path(data_dir)
            _messungen.pop(str(ordner.resolve()) if ordner.exists() else str(ordner), None)


def _datenbank(data_dir: Path) -> Path:
    return data_dir / "aquaticy.sqlite3"


def _zwischenspeicher_leeren(data_dir: Path, alles: bool) -> None:
    datei = _datenbank(data_dir)
    if not datei.is_file():
        return
    with contextlib.suppress(sqlite3.Error):
        conn = sqlite3.connect(datei, timeout=10)
        try:
            if alles:
                geloescht = conn.execute("DELETE FROM cache").rowcount
            else:
                geloescht = conn.execute("DELETE FROM cache WHERE expires_at < ?",
                                         (time.time(),)).rowcount
            conn.commit()

            if geloescht:
                conn.execute("VACUUM")
        finally:
            conn.close()


def _aelteste_zuerst(ordner: Path, passt: object) -> list[Path]:
    if ordner.is_symlink() or not ordner.is_dir():
        return []
    dateien = [p for p in ordner.iterdir()
               if not p.is_symlink() and p.is_file() and passt(p.name)]  # type: ignore[operator]

    def alter(datei: Path) -> float:
        try:
            return datei.stat().st_mtime
        except OSError:
            return 0.0

    return sorted(dateien, key=alter)


def make_room(data_dir: Path | str) -> int:
    """Raeumt auf, bis hoechstens 70 % belegt sind. Returns: frei gewordene Bytes."""
    from aquaticy.media import AI_MARK, KEEP_MARK

    ordner = Path(data_dir)
    vorher = used_bytes(ordner, fresh=True)
    ziel = grenze(ordner) * CLEANUP_TO

    def genug() -> bool:
        forget(ordner)
        return used_bytes(ordner, fresh=True) <= ziel

    _zwischenspeicher_leeren(ordner, alles=False)
    if not genug():
        _zwischenspeicher_leeren(ordner, alles=True)
    stufen = (
        _aelteste_zuerst(ordner / "media",
                         lambda n: KEEP_MARK not in n and AI_MARK not in n),
        _aelteste_zuerst(ordner / "uploads", lambda n: True),
        _aelteste_zuerst(ordner / "media", lambda n: AI_MARK in n),
        _aelteste_zuerst(ordner / "dateien", lambda n: True),
    )

    entfernbar = 0
    for dateien in stufen:
        for datei in dateien:
            with contextlib.suppress(OSError):
                entfernbar += datei.stat().st_size
    forget(ordner)
    if used_bytes(ordner, fresh=True) - entfernbar > ziel:
        ziel = grenze(ordner) * CLEANUP_AT
        if used_bytes(ordner, fresh=True) - entfernbar > ziel:
            forget(ordner)
            return max(0, vorher - used_bytes(ordner, fresh=True))
    # 19.0.1: einmal messen, dann mitrechnen -- vorher lief vor jeder einzelnen Loeschung eine
    # volle Messung des Profils (quadratisch, und alle Schreibzugriffe warteten).
    forget(ordner)
    belegt = used_bytes(ordner, fresh=True)
    for dateien in stufen:
        for datei in dateien:
            if belegt <= ziel:
                break
            with contextlib.suppress(OSError):
                groesse = datei.stat().st_size
                datei.unlink()
                belegt -= groesse
    forget(ordner)
    return max(0, vorher - used_bytes(ordner, fresh=True))


def has_room(data_dir: Path | str, incoming: int = 0) -> bool:
    """Passt *incoming* noch hinein -- notfalls nach dem Aufraeumen?"""
    ordner = Path(data_dir)
    if used_bytes(ordner) + max(0, incoming) <= grenze(ordner) * CLEANUP_AT:
        return True
    make_room(ordner)
    return used_bytes(ordner, fresh=True) + max(0, incoming) <= grenze(ordner)


def ensure_room(data_dir: Path | str, incoming: int = 0) -> None:
    """Wie ``has_room`` -- nur dass es ``StorageFull`` wirft, statt False zu sagen."""
    if not has_room(data_dir, incoming):
        raise StorageFull(
            f"Dein Speicher ist voll ({grenze(data_dir) // 1_000_000} MB). Lösche alte Chats, "
            "Notizen oder hochgeladene Dateien in den Einstellungen unter Speicher."
        )

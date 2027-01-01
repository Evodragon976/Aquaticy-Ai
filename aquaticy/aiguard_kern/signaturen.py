"""Das Signatur-Paket: Millionen bekannte Schaedlinge in einer Datei, schnell zu durchsuchen.

``packen.py`` baut das Paket aus den Dateien von ClamAV. Dieses Modul liest es. Es laedt fast
nichts in den Speicher: Die Datei wird eingeblendet, und nur die Anker (kurze feste Bytefolgen)
stehen als Menge bereit.

Aufbau der Datei: ``AGSIG001``, Laenge der Beschreibung, Beschreibung (JSON), danach die Abschnitte.
Jeder Abschnitt beginnt an einer durch 8 teilbaren Stelle. Zahlen sind "little endian".
"""

from __future__ import annotations

import hashlib
import json
import mmap
import struct
import sys
import zlib
from bisect import bisect_left
from collections import OrderedDict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import regel as regeln
from .muster import NichtLesbar, Sicht

ANFANG = b"AGSIG001"
#: So viele Namen oder Regeln stecken zusammen in einem gepackten Block.
BLOCK = 256
#: So weit reicht die Suche nach den ganz kurzen Ankern.
KURZE_BIS = 6 * 1024 * 1024
#: Ab so vielen verschiedenen Verdachtsfaellen in einer Datei hoert die Suche auf.
MAX_KANDIDATEN = 4000


class PaketFehler(Exception):
    """Das Paket fehlt, ist beschaedigt oder zu neu."""


@dataclass(frozen=True)
class Treffer:
    name: str
    art: str  # "hash", "teil" (Abschnitt eines Programms) oder "muster"


def ankername(ziel: int, klein: bool, breite: int, schritt: int) -> str:
    """So heisst der Abschnitt des Pakets mit diesen Ankern."""
    return f"anker_{ziel}_{'k' if klein else 'r'}_{breite}_{schritt}"


def kurz(pruefsumme: bytes) -> int:
    """Die ersten acht Bytes einer Pruefsumme als Zahl."""
    return int.from_bytes(pruefsumme[:8], "little")


#: (Laenge der Anker, Schritt): so sind sie im Paket sortiert.
GRUPPEN = ((8, 8), (8, 4), (4, 4), (4, 2), (4, 1))


def durchsuchen(daten: bytes, werte: set[int], breite: int, schritt: int) -> set[int]:
    """Welche der gesuchten Zahlen in den Daten stehen -- an durch ``schritt`` teilbaren Stellen."""
    if not werte or len(daten) < breite:
        return set()
    blick = memoryview(daten)
    gefunden: set[int] = set()
    for versatz in range(0, breite, schritt):
        laenge = (len(daten) - versatz) // breite * breite
        if laenge:
            stueck = blick[versatz:versatz + laenge]
            gefunden |= werte.intersection(stueck.cast("Q") if breite == 8 else stueck.cast("I"))
    return gefunden


#: Austauschbar: Auf dem Handy uebernimmt eine schnellere Suche.
Suche = Callable[[bytes, set[int], int, int], set[int]]


class Paket:
    """Ein geoeffnetes Signatur-Paket."""

    def __init__(self, pfad: str | Path) -> None:
        if sys.byteorder != "little":
            raise PaketFehler("Dieser Rechner liest Zahlen andersherum.")
        self.pfad = Path(pfad)
        try:
            with self.pfad.open("rb") as datei:
                self._bild = mmap.mmap(datei.fileno(), 0, access=mmap.ACCESS_READ)
        except (OSError, ValueError) as fehler:
            raise PaketFehler("Das Signatur-Paket ist nicht lesbar.") from fehler
        self._blick = memoryview(self._bild)
        if self._bild[:8] != ANFANG:
            raise PaketFehler("Das ist kein Signatur-Paket.")
        try:
            laenge = struct.unpack_from("<Q", self._bild, 8)[0]
            self.info: dict[str, Any] = json.loads(self._bild[16:16 + laenge])
            teile: dict[str, list[int]] = self.info["teile"]
            self._teile = {name: (ort, groesse) for name, (ort, groesse) in teile.items()}
        except (ValueError, KeyError, TypeError, struct.error) as fehler:
            raise PaketFehler("Das Signatur-Paket ist beschaedigt.") from fehler
        if any(ort + groesse > len(self._bild) for ort, groesse in self._teile.values()):
            raise PaketFehler("Das Signatur-Paket ist unvollständig.")
        self._bloecke: OrderedDict[tuple[str, int], list[str]] = OrderedDict()

    @property
    def stand(self) -> str:
        return str(self.info.get("stand", ""))

    @property
    def zahl(self) -> int:
        """Wie viele Signaturen das Paket enthaelt."""
        return int(self.info.get("zahl", 0))

    def _feld(self, name: str) -> memoryview[int]:
        """Eine Liste aus Zahlen mit acht Bytes; Verweise (``..._zu``) haben vier."""
        ort, groesse = self._teile.get(name, (0, 0))
        stueck = self._blick[ort:ort + groesse]
        return stueck.cast("I") if name.endswith("_zu") else stueck.cast("Q")

    def _zeile(self, art: str, nummer: int) -> str:
        """Eine Zeile aus einem gepackten Block (Name oder Regel)."""
        schluessel = art, nummer // BLOCK
        block = self._bloecke.get(schluessel)
        if block is None:
            orte = self._feld(art + "_orte")
            von, bis = orte[schluessel[1]], orte[schluessel[1] + 1]
            anfang = self._teile[art][0]
            roh = zlib.decompress(self._blick[anfang + von:anfang + bis])
            block = self._bloecke[schluessel] = roh.decode("latin-1").split("\n")
            if len(self._bloecke) > 256:
                self._bloecke.popitem(last=False)
        return block[nummer % BLOCK]

    # --- Pruefsummen ----------------------------------------------------------

    def _nachsehen(self, art: str, wert: int) -> str | None:
        feld = self._feld(art)
        ort = bisect_left(feld, wert)
        if ort < len(feld) and feld[ort] == wert:
            return self._zeile(art + "_namen", ort)
        return None

    def bekannt(self, md5: bytes, sha1: bytes, sha256: bytes) -> str | None:
        """Der Name, wenn genau diese Datei als Schadsoftware bekannt ist."""
        for art, summe in (("md5", md5), ("sha1", sha1), ("sha256", sha256)):
            if name := self._nachsehen(art, kurz(summe)):
                return name
        return None

    def erlaubt(self, md5: bytes, sha1: bytes, sha256: bytes) -> bool:
        """Diese Datei steht auf der Liste bekannter Fehlalarme."""
        for art, summe in (("gut_md5", md5), ("gut_sha1", sha1), ("gut_sha256", sha256)):
            feld = self._feld(art)
            ort = bisect_left(feld, kurz(summe))
            if ort < len(feld) and feld[ort] == kurz(summe):
                return True
        return False

    def teil_bekannt(self, stueck: bytes | memoryview) -> str | None:
        """Der Name, wenn dieser Abschnitt eines Windows-Programms bekannt ist."""
        name = self._nachsehen("teil_md5", kurz(
            hashlib.md5(stueck, usedforsecurity=False).digest()))
        if name is None and self._teile.get("teil_sha256", (0, 0))[1]:
            name = self._nachsehen("teil_sha256", kurz(hashlib.sha256(stueck).digest()))
        return name

    # --- Muster ---------------------------------------------------------------

    def anker(self, name: str) -> memoryview[int]:
        return self._feld(name)

    def regeln_zu(self, name: str, wert: int) -> Iterable[int]:
        """Die Nummern aller Regeln mit diesem Anker."""
        feld, verweise = self._feld(name), self._feld(name + "_zu")
        ort = bisect_left(feld, wert)
        while ort < len(feld) and feld[ort] == wert:
            yield verweise[ort]
            ort += 1

    def regel(self, nummer: int) -> regeln.Regel | None:
        zeile = self._zeile("regeln", nummer)
        try:
            return regeln.ldb(zeile) if ";" in zeile else regeln.ndb(zeile)
        except (NichtLesbar, ValueError):
            return None


class Sammlung:
    """Mehrere Pakete, durchsucht in einem Durchgang: das grosse und das taeglich neue."""

    def __init__(self, pakete: Sequence[Paket], suche: Suche = durchsuchen) -> None:
        self.pakete, self.suche = list(pakete), suche
        self._mengen: dict[tuple[tuple[int, ...], bool, tuple[int, int]], set[int]] = {}
        #: Zurueckgezogene Signaturen. Steht eine noch im aelteren Paket, zaehlt sie nicht mehr.
        self._weg = {str(name) for p in self.pakete for name in p.info.get("weg", ())}

    @property
    def stand(self) -> str:
        return max((p.stand for p in self.pakete), default="")

    @property
    def zahl(self) -> int:
        return sum(p.zahl for p in self.pakete)

    def erlaubt(self, md5: bytes, sha1: bytes, sha256: bytes) -> bool:
        return any(p.erlaubt(md5, sha1, sha256) for p in self.pakete)

    def bekannt(self, md5: bytes, sha1: bytes, sha256: bytes) -> str | None:
        return next((n for p in self.pakete
                     if (n := p.bekannt(md5, sha1, sha256)) and n not in self._weg), None)

    def teil_bekannt(self, stueck: bytes | memoryview) -> str | None:
        return next((n for p in self.pakete if (n := p.teil_bekannt(stueck)) and n not in self._weg), None)

    def _menge(self, ziele: tuple[int, ...], klein: bool, gruppe: tuple[int, int]) -> set[int]:
        schluessel = ziele, klein, gruppe
        menge = self._mengen.get(schluessel)
        if menge is None:
            menge = set()
            for paket in self.pakete:
                for ziel in ziele:
                    menge.update(paket.anker(ankername(ziel, klein, *gruppe)))
            self._mengen[schluessel] = menge
        return menge

    def _kandidaten(self, sicht: Sicht, ziele: tuple[int, ...]) -> set[tuple[int, int]]:
        """Die Regeln, von denen ein Anker in der Datei steht. Nur sie werden ganz geprueft."""
        gefunden: set[tuple[int, int]] = set()
        for klein in (False, True):
            for gruppe in GRUPPEN:
                menge = self._menge(ziele, klein, gruppe)
                if not menge:
                    continue
                stoff = sicht.klein if klein else sicht.daten
                if gruppe[1] < 4:
                    # Nur wenige alte Regeln brauchen jede Stelle. Sie zielen auf kleine Dateien.
                    stoff = stoff[:KURZE_BIS]
                for wert in self.suche(stoff, menge, *gruppe):
                    for nr, paket in enumerate(self.pakete):
                        for ziel in ziele:
                            gefunden.update((nr, regel) for regel in paket.regeln_zu(
                                ankername(ziel, klein, *gruppe), wert))
                    if len(gefunden) > MAX_KANDIDATEN:
                        return gefunden
        return gefunden

    def muster(self, sicht: Sicht, ziel: int, huelle: str = "",
               ende: Callable[[], bool] = lambda: False) -> str | None:
        """Der Name der ersten Regel, die auf diese Datei passt."""
        ziele = (0, ziel) if ziel else (0,)
        for nr, nummer in sorted(self._kandidaten(sicht, ziele)):
            regel = self.pakete[nr].regel(nummer)
            if regel is not None and regel.name not in self._weg and regel.passt(sicht, huelle):
                return regel.name
            if ende():
                break
        return None

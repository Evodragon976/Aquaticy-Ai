"""Eine Liste bekannter Betrugsseiten -- und eine der beliebtesten echten Seiten (``adressen.agl``).

Die Namen selbst stehen nicht darin, nur kurze Pruefsummen: So bleibt die Datei klein, und niemand
kann sie als Verzeichnis gefaehrlicher Seiten benutzen. Nachgesehen wird auf dem Geraet; keine
Adresse, die jemand oeffnet, wird irgendwohin geschickt.

Aufbau: ``AGLIST01``, Laenge der Beschreibung, Beschreibung (JSON), dann zwei sortierte Listen aus
Zahlen mit acht Bytes ("little endian"): erst die Betrugsseiten, dann die beliebten Seiten.
"""

from __future__ import annotations

import hashlib
import json
import mmap
import re
import struct
import sys
from bisect import bisect_left
from collections.abc import Iterable
from pathlib import Path
from typing import Any

ANFANG = b"AGLIST01"
NAME = "adressen.agl"
_RECHNER = re.compile(r"(?=.{4,253}$)(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z0-9-]{2,63}")
_ZWEITEILIG = re.compile(r"\.(?:co|com|org|net|gov|ac|edu|gob|or|ne)\.[a-z]{2}$")


class ListenFehler(Exception):
    """Die Liste fehlt oder ist beschaedigt."""


def stammadresse(rechner: str) -> str:
    """``www.sicher.sparkasse.de`` -> ``sparkasse.de``."""
    teile = rechner.lower().rstrip(".").split(".")
    zahl = 3 if len(teile) > 2 and _ZWEITEILIG.search("." + ".".join(teile)) else 2
    return ".".join(teile[-zahl:])


def _wert(rechner: str) -> int:
    return int.from_bytes(hashlib.blake2b(rechner.encode(), digest_size=8).digest(), "little")


def ordnen(rechner: str) -> str:
    """Bringt einen Namen in die Form der Liste. Leer, wenn es keiner ist."""
    rechner = rechner.strip().lower().rstrip(".").removeprefix("www.")
    return rechner if _RECHNER.fullmatch(rechner) else ""


class Adressen:
    def __init__(self, pfad: str | Path) -> None:
        if sys.byteorder != "little":
            raise ListenFehler("Dieser Rechner liest Zahlen andersherum.")
        try:
            with Path(pfad).open("rb") as datei:
                self._bild = mmap.mmap(datei.fileno(), 0, access=mmap.ACCESS_READ)
            if self._bild[:8] != ANFANG:
                raise ListenFehler("Das ist keine Liste von Adressen.")
            laenge = struct.unpack_from("<Q", self._bild, 8)[0]
            self.info: dict[str, Any] = json.loads(self._bild[16:16 + laenge])
            boese, beliebt = int(self.info["boese"]), int(self.info["beliebt"])
            ort = (16 + laenge + 7) // 8 * 8
            if ort + 8 * (boese + beliebt) != len(self._bild) or boese < 0 or beliebt < 0:
                raise ListenFehler("Die Liste der Adressen ist unvollständig.")
        except (OSError, ValueError, KeyError, TypeError, struct.error) as fehler:
            raise ListenFehler("Die Liste der Adressen ist nicht lesbar.") from fehler
        blick = memoryview(self._bild)
        self._boese = blick[ort:ort + 8 * boese].cast("Q")
        self._beliebt = blick[ort + 8 * boese:].cast("Q")

    @classmethod
    def aus_ordner(cls, ordner: Path) -> Adressen | None:
        """Die Liste aus einem Ordner, oder None, wenn dort keine ist."""
        try:
            return cls(ordner / NAME)
        except ListenFehler:
            return None

    @property
    def stand(self) -> str:
        return str(self.info.get("stand", ""))

    @property
    def zahl(self) -> int:
        return len(self._boese)

    @staticmethod
    def _steht(feld: memoryview[int], rechner: str) -> bool:
        wert = _wert(rechner)
        ort = bisect_left(feld, wert)
        return ort < len(feld) and feld[ort] == wert

    def boese(self, rechner: str) -> str:
        """Der Name auf der Liste, wenn die Adresse oder eine darueber eine Betrugsseite ist, sonst ""."""
        rechner = ordnen(rechner)
        if not rechner:
            return ""
        teile, tiefste = rechner.split("."), stammadresse(rechner).count(".") + 1
        for i in range(len(teile) - tiefste + 1):
            name = ".".join(teile[i:])
            if self._steht(self._boese, name):
                return name
        return ""

    def beliebt(self, rechner: str) -> bool:
        """Gehoert die Adresse zu den meistbesuchten Seiten der Welt?"""
        return self._steht(self._beliebt, stammadresse(ordnen(rechner)))


def bauen(ziel: Path, boese: Iterable[str], beliebt: Iterable[str], stand: str, quellen: list[str]) -> dict[str, Any]:
    """Schreibt die Liste. Gibt die Beschreibung zurueck."""
    listen = [sorted({_wert(r) for a in liste if (r := ordnen(a))}) for liste in (boese, beliebt)]
    info = {"stand": stand, "boese": len(listen[0]), "beliebt": len(listen[1]), "quellen": quellen}
    kopf = json.dumps(info, sort_keys=True).encode()
    with ziel.open("wb") as aus:
        aus.write(ANFANG + struct.pack("<Q", len(kopf)) + kopf + b"\0" * (-len(kopf) % 8))
        for liste in listen:
            aus.write(struct.pack(f"<{len(liste)}Q", *liste))
    return info

"""Liest die gelernten Modelle: viele kleine Entscheidungsbaeume, die zusammen abstimmen.

Gelernt haben sie mit ``tools/modell_lernen.py``. Zum Pruefen braucht es nur dieses Modul und die
Dateien in ``modelle/`` -- keine fremde Bibliothek.

Aufbau einer Datei: ``AGMODELL``, Zahl der Messwerte, Zahl der Baeume, Zahl der Knoten, dann je Baum
der erste Knoten und je Knoten Messwert, Grenze, Nachfolger links und rechts. Zeigt ein Nachfolger
unter null, ist es ein Blatt mit einem fertigen Wert.
"""

from __future__ import annotations

import math
import struct
from array import array
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

ANFANG = b"AGMODELL"
ORDNER = Path(__file__).with_name("modelle")


class Modell:
    def __init__(self, daten: bytes) -> None:
        if daten[:8] != ANFANG:
            raise ValueError("kein Modell")
        self.breite, baeume, knoten, blaetter = struct.unpack_from("<IIII", daten, 8)
        ort = 24
        self._wurzel, ort = _feld("i", daten, ort, baeume)
        self._messwert, ort = _feld("H", daten, ort, knoten)
        self._grenze, ort = _feld("f", daten, ort, knoten)
        self._links, ort = _feld("i", daten, ort, knoten)
        self._rechts, ort = _feld("i", daten, ort, knoten)
        self._blatt, ort = _feld("f", daten, ort, blaetter)

    def bewerten(self, werte: Sequence[float]) -> float:
        """0 heisst harmlos, 1 heisst Schadsoftware."""
        if len(werte) != self.breite:
            raise ValueError("falsche Zahl von Messwerten")
        messwert, grenze, links, rechts = self._messwert, self._grenze, self._links, self._rechts
        summe = 0.0
        for knoten in self._wurzel:
            while knoten >= 0:
                knoten = links[knoten] if werte[messwert[knoten]] <= grenze[knoten] else (
                    rechts[knoten])
            summe += self._blatt[~knoten]
        return 1 / (1 + math.exp(-max(-60.0, min(60.0, summe))))


def _feld(zeichen: str, daten: bytes, ort: int, zahl: int) -> tuple[array[Any], int]:
    feld = array(zeichen)
    ende = ort + zahl * feld.itemsize
    feld.frombytes(daten[ort:ende])
    return feld, ende + -ende % 4


def schreiben(beschreibung: dict[str, Any], breite: int) -> bytes:
    """Aus der Beschreibung von LightGBM wird die eigene, kleine Datei."""
    wurzel, messwert, grenze = array("i"), array("H"), array("f")
    links, rechts, blatt = array("i"), array("i"), array("f")

    def dazu(knoten: dict[str, Any]) -> int:
        if "leaf_value" in knoten and "split_feature" not in knoten:
            blatt.append(knoten["leaf_value"])
            return ~(len(blatt) - 1)
        if knoten["decision_type"] != "<=":
            raise ValueError("unbekannte Entscheidung")
        nummer = len(messwert)
        messwert.append(knoten["split_feature"])
        grenze.append(knoten["threshold"])
        links.append(0)
        rechts.append(0)
        links[nummer] = dazu(knoten["left_child"])
        rechts[nummer] = dazu(knoten["right_child"])
        return nummer

    for baum in beschreibung["tree_info"]:
        wurzel.append(dazu(baum["tree_structure"]))
    fertig = bytearray(ANFANG + struct.pack("<IIII", breite, len(wurzel), len(messwert), len(blatt)))
    for feld in (wurzel, messwert, grenze, links, rechts, blatt):
        fertig += feld.tobytes()
        fertig += b"\0" * (-len(fertig) % 4)
    return bytes(fertig)


@lru_cache(maxsize=8)
def laden(name: str) -> Modell | None:
    """Das Modell fuer ``windows``, ``linux``, ``android`` oder ``pdf``. None: nicht dabei."""
    try:
        return Modell((ORDNER / f"{name}.agm").read_bytes())
    except (OSError, ValueError, struct.error):
        return None

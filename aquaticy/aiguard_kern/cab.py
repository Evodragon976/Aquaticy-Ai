"""Liest CAB-Archive (Microsoft Cabinet), wie sie in Installationspaketen stecken."""

from __future__ import annotations

import struct
import zlib
from collections.abc import Iterator

MAX_EINTRAEGE = 20000


class Archiv:
    def __init__(self, daten: bytes, platz: int) -> None:
        self.daten, self.platz = daten, platz
        self.unvollstaendig = False
        self.namen: list[str] = []
        ort_dateien = struct.unpack_from("<I", daten, 16)[0]
        ordner, zahl, merkmale = struct.unpack_from("<HHH", daten, 26)
        ort, self._je_block, je_ordner = 36, 0, 0
        if merkmale & 4:
            kopf, je_ordner, self._je_block = struct.unpack_from("<HBB", daten, 36)
            ort += 4 + kopf
        for bit in (1, 2):  # vorheriges und naechstes Archiv: je zwei Namen
            if merkmale & bit:
                for _ in range(2):
                    ort = daten.index(b"\0", ort) + 1
        self._ordner = []
        for _ in range(min(ordner, 4096)):
            self._ordner.append(struct.unpack_from("<IHH", daten, ort))
            ort += 8 + je_ordner
        self._dateien = []
        ort = ort_dateien
        for _ in range(min(zahl, MAX_EINTRAEGE)):
            groesse, stelle, nummer, _, _, art = struct.unpack_from("<IIHHHH", daten, ort)
            ende = daten.index(b"\0", ort + 16)
            name = daten[ort + 16:ende].decode("utf-8" if art & 0x80 else "latin-1", "replace")
            self._dateien.append((name, nummer, stelle, groesse))
            self.namen.append(name)
            ort = ende + 1

    def _auspacken(self, nummer: int) -> bytes:
        ort, bloecke, art = self._ordner[nummer]
        fertig = bytearray()
        if art & 15 not in (0, 1):  # LZX und Quantum bildet Ai-guard nicht nach
            self.unvollstaendig = True
            return b""
        for _ in range(bloecke):
            _, gepackt, _ = struct.unpack_from("<IHH", self.daten, ort)
            ort += 8 + self._je_block
            stueck = self.daten[ort:ort + gepackt]
            ort += gepackt
            if art & 15 == 0:
                fertig += stueck
            elif stueck[:2] == b"CK":
                helfer = zlib.decompressobj(-15, zdict=bytes(fertig[-32768:]))
                fertig += helfer.decompress(stueck[2:])
            else:
                raise ValueError("Block")
            if len(fertig) > self.platz:
                self.unvollstaendig = True
                break
        self.platz -= len(fertig)
        return bytes(fertig)

    def dateien(self) -> Iterator[tuple[str, bytes]]:
        ausgepackt: dict[int, bytes] = {}
        for name, nummer, stelle, groesse in self._dateien:
            if nummer >= len(self._ordner):  # reicht in ein anderes Archiv hinein
                self.unvollstaendig = True
                continue
            if nummer not in ausgepackt:
                try:
                    ausgepackt[nummer] = self._auspacken(nummer)
                except (ValueError, zlib.error, struct.error):
                    self.unvollstaendig = True
                    ausgepackt[nummer] = b""
            inhalt = ausgepackt[nummer][stelle:stelle + groesse]
            if inhalt:
                yield name, inhalt

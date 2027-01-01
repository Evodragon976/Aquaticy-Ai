"""Liest 7-Zip-Archive. Packen konnte Python sie nie; die Verfahren LZMA, bzip2 und deflate schon."""

from __future__ import annotations

import bz2
import io
import lzma
import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field

_AES = b"\x06\xf1\x07\x01"
_BCJ = {b"\x03\x03\x01\x03": lzma.FILTER_X86, b"\x04": lzma.FILTER_X86,
        b"\x03\x03\x02\x05": lzma.FILTER_POWERPC, b"\x03\x03\x03\x01": lzma.FILTER_IA64,
        b"\x03\x03\x05\x01": lzma.FILTER_ARM, b"\x03\x03\x07\x01": lzma.FILTER_ARMTHUMB,
        b"\x03\x03\x08\x05": lzma.FILTER_SPARC}


def lzma1_filter(eigenschaften: bytes) -> dict[str, int]:
    """Aus fuenf Bytes werden die Einstellungen fuer LZMA."""
    erste, woerterbuch = eigenschaften[0], struct.unpack_from("<I", eigenschaften, 1)[0]
    return {"id": lzma.FILTER_LZMA1, "lc": erste % 9, "lp": erste // 9 % 5, "pb": erste // 45,
            "dict_size": min(max(woerterbuch, 4096), 256 * 1024 * 1024)}


@dataclass
class _Packer:
    kennung: bytes
    eigenschaften: bytes


@dataclass
class _Ordner:
    packer: list[_Packer] = field(default_factory=list)
    groessen: list[int] = field(default_factory=list)
    stroeme: int = 1
    letzter: int = 0

    @property
    def groesse(self) -> int:
        return self.groessen[self.letzter] if self.groessen else 0


class _Leser:
    def __init__(self, daten: bytes) -> None:
        self.strom = io.BytesIO(daten)

    def byte(self) -> int:
        eins = self.strom.read(1)
        if not eins:
            raise ValueError("zu kurz")
        return eins[0]

    def zahl(self) -> int:
        """Zahlen haben je nach Groesse ein bis neun Bytes."""
        erstes, wert, maske = self.byte(), 0, 0x80
        for i in range(8):
            if not erstes & maske:
                return wert | (erstes & (maske - 1)) << 8 * i
            wert |= self.byte() << 8 * i
            maske >>= 1
        return wert

    def bits(self, zahl: int) -> list[bool]:
        fertig: list[bool] = []
        while len(fertig) < zahl:
            byte = self.byte()
            fertig += [bool(byte & 0x80 >> i) for i in range(8)]
        return fertig[:zahl]

    def bits_oder_alle(self, zahl: int) -> list[bool]:
        return [True] * zahl if self.byte() else self.bits(zahl)


MAX_EINTRAEGE = 20000


class Archiv:
    """Ein 7-Zip-Archiv im Speicher."""

    def __init__(self, daten: bytes, platz: int) -> None:
        self.daten, self.platz = daten, platz
        self.verschluesselt = self.unvollstaendig = False
        self.namen: list[str] = []
        self._ordner: list[_Ordner] = []
        self._gepackt: list[int] = []
        self._anfang = 32
        self._teile: list[int] = []
        self._leer: list[bool] = []
        ort, laenge = struct.unpack_from("<QQ", daten, 12)
        kopf = daten[32 + ort:32 + ort + laenge]
        for _ in range(4):
            if not kopf:
                return
            leser = _Leser(kopf)
            art = leser.byte()
            if art == 0x01:
                self._kopf(leser)
                return
            if art != 0x17:
                raise ValueError("kein Kopf")
            self._stroeme(leser)
            try:
                kopf = self._ausgepackt(0, 32 * 1024 * 1024) if self._ordner else b""
            except ValueError:
                if self.verschluesselt:  # Auch die Namen sind verschluesselt.
                    self._ordner, self.unvollstaendig = [], True
                    return
                raise
            self._ordner, self._gepackt, self._teile = [], [], []

    def _kopf(self, leser: _Leser) -> None:
        art = leser.byte()
        if art == 0x02:  # Eigenschaften des Archivs
            while (nummer := leser.zahl()) != 0:
                leser.strom.read(leser.zahl())
                del nummer
            art = leser.byte()
        if art == 0x03:
            raise ValueError("zusaetzliche Stroeme")
        if art == 0x04:
            self._stroeme(leser)
            art = leser.byte()
        if art == 0x05:
            self._dateien(leser)

    def _stroeme(self, leser: _Leser) -> None:
        while (art := leser.byte()) != 0:
            if art == 0x06:
                self._anfang = 32 + leser.zahl()
                zahl = self._maessig(leser.zahl())
                while (innen := leser.byte()) != 0:
                    if innen == 0x09:
                        self._gepackt = [leser.zahl() for _ in range(zahl)]
                    elif innen == 0x0A:
                        self._pruefsummen(leser, zahl)
            elif art == 0x07:
                self._ordner_lesen(leser)
            elif art == 0x08:
                self._teile_lesen(leser)
            else:
                raise ValueError("Stroeme")
        if not self._teile:
            self._teile = [o.groesse for o in self._ordner]

    @staticmethod
    def _maessig(zahl: int) -> int:
        if zahl > MAX_EINTRAEGE:
            raise ValueError("zu viele")
        return zahl

    @staticmethod
    def _pruefsummen(leser: _Leser, zahl: int) -> list[bool]:
        da = leser.bits_oder_alle(zahl)
        leser.strom.read(4 * sum(da))
        return da

    def _ordner_lesen(self, leser: _Leser) -> None:
        if leser.byte() != 0x0B:
            raise ValueError("Ordner")
        zahl = self._maessig(leser.zahl())
        if leser.byte():
            raise ValueError("ausgelagert")
        for _ in range(zahl):
            ordner = _Ordner()
            ein = aus = 0
            for _ in range(self._maessig(leser.zahl())):
                merkmal = leser.byte()
                kennung = leser.strom.read(merkmal & 15)
                rein, raus = (leser.zahl(), leser.zahl()) if merkmal & 0x10 else (1, 1)
                eigen = leser.strom.read(leser.zahl()) if merkmal & 0x20 else b""
                ordner.packer.append(_Packer(kennung, eigen))
                ein, aus = ein + rein, aus + raus
            verbunden = set()
            for _ in range(aus - 1):
                leser.zahl()
                verbunden.add(leser.zahl())
            ordner.stroeme = ein - (aus - 1)
            if ordner.stroeme > 1:
                for _ in range(ordner.stroeme):
                    leser.zahl()
            ordner.letzter = next((i for i in range(aus) if i not in verbunden), 0)
            ordner.groessen = [0] * aus
            self._ordner.append(ordner)
        if leser.byte() != 0x0C:
            raise ValueError("Groessen")
        for ordner in self._ordner:
            ordner.groessen = [leser.zahl() for _ in ordner.groessen]
        while (art := leser.byte()) != 0:
            if art == 0x0A:
                self._mit_summe = self._pruefsummen(leser, zahl)

    _mit_summe: list[bool] = []  # noqa: RUF012

    def _teile_lesen(self, leser: _Leser) -> None:
        """Wie sich der ausgepackte Strom jedes Ordners auf Dateien verteilt."""
        zahlen = [1] * len(self._ordner)
        art = leser.byte()
        if art == 0x0D:
            zahlen = [self._maessig(leser.zahl()) for _ in self._ordner]
            art = leser.byte()
        self._teile = []
        self._je_ordner = zahlen
        for ordner, zahl in zip(self._ordner, zahlen, strict=True):
            rest = ordner.groesse
            for i in range(zahl):
                groesse = leser.zahl() if art == 0x09 and i < zahl - 1 else rest
                rest -= groesse
                self._teile.append(groesse)
        if art == 0x09:
            art = leser.byte()
        while art != 0:
            if art == 0x0A:
                mit = self._mit_summe or [False] * len(self._ordner)
                offen = sum(z for z, m in zip(zahlen, mit, strict=False) if z != 1 or not m)
                self._pruefsummen(leser, offen)
            art = leser.byte()

    _je_ordner: list[int] = []  # noqa: RUF012

    def _dateien(self, leser: _Leser) -> None:
        zahl = self._maessig(leser.zahl())
        leere: list[bool] = [False] * zahl
        while (art := leser.zahl()) != 0:
            inhalt = _Leser(leser.strom.read(leser.zahl()))
            if art == 0x0E:
                leere = inhalt.bits(zahl)
            elif art == 0x11 and not inhalt.byte():
                roh = inhalt.strom.read().decode("utf-16-le", "replace")
                self.namen = roh.split("\0")[:zahl]
        self._leer = leere
        self.verschluesselt = any(p.kennung == _AES for o in self._ordner for p in o.packer)

    def _ausgepackt(self, nummer: int, platz: int) -> bytes:
        ordner = self._ordner[nummer]
        vorher = sum(o.stroeme for o in self._ordner[:nummer])
        ort = self._anfang + sum(self._gepackt[:vorher])
        roh = self.daten[ort:ort + self._gepackt[vorher]]
        if ordner.stroeme != 1:
            raise ValueError("mehrere Stroeme")
        ziel = min(ordner.groesse, platz)
        packer = ordner.packer
        if any(p.kennung == _AES for p in packer):
            self.verschluesselt = True
            raise ValueError("verschluesselt")
        # Der erste Packer im Archiv ist der letzte Schritt beim Auspacken.
        kette: list[dict[str, int]] = []
        for p in packer:
            if p.kennung in _BCJ:
                kette.append({"id": _BCJ[p.kennung]})
            elif p.kennung == b"\x03":
                kette.append({"id": lzma.FILTER_DELTA, "dist": p.eigenschaften[0] + 1})
            elif p.kennung == b"\x03\x01\x01":
                kette.append(lzma1_filter(p.eigenschaften))
            elif p.kennung == b"\x21":
                bits = p.eigenschaften[0]
                groesse = 0xFFFFFFFF if bits == 40 else (2 | bits & 1) << bits // 2 + 11
                kette.append({"id": lzma.FILTER_LZMA2,
                              "dict_size": min(groesse, 256 * 1024 * 1024)})
            elif p.kennung == b"\x00":
                return roh[:ziel]
            elif p.kennung == b"\x04\x01\x08":
                return zlib.decompressobj(-15).decompress(roh, ziel)
            elif p.kennung == b"\x04\x02\x02":
                return bz2.BZ2Decompressor().decompress(roh, ziel)
            else:
                raise ValueError("Verfahren unbekannt")
        kette.sort(key=lambda f: f["id"] in (lzma.FILTER_LZMA1, lzma.FILTER_LZMA2))
        if len(kette) > 1 and kette[-1]["id"] == lzma.FILTER_LZMA1:
            # Vor LZMA1 verschluckt der zweite Filter die letzten Bytes. Deshalb in zwei Schritten.
            helfer = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=kette[-1:])
            zwei = {"id": lzma.FILTER_LZMA2, "preset": 0}
            roh = lzma.compress(helfer.decompress(roh, ziel), lzma.FORMAT_RAW, filters=[zwei])
            kette[-1] = zwei
        helfer = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=kette)
        return helfer.decompress(roh, ziel)

    def dateien(self) -> Iterator[tuple[str, bytes]]:
        """Name und Inhalt jeder Datei. Was nicht geht, macht ``unvollstaendig`` wahr."""
        voll = [n for n, leer in zip(self.namen, self._leer, strict=False) if not leer]
        zahlen = self._je_ordner or [1] * len(self._ordner)
        nummer = 0
        for i, zahl in enumerate(zahlen):
            groessen = self._teile[nummer:nummer + zahl]
            try:
                strom = self._ausgepackt(i, self.platz)
            except (ValueError, lzma.LZMAError, zlib.error, OSError, EOFError, IndexError):
                self.unvollstaendig = True
                nummer += zahl
                continue
            self.platz -= len(strom)
            ort = 0
            for groesse in groessen:
                name = voll[nummer] if nummer < len(voll) else f"inhalt{nummer}"
                nummer += 1
                if ort + groesse > len(strom):
                    self.unvollstaendig = True
                yield name, strom[ort:ort + groesse]
                ort += groesse

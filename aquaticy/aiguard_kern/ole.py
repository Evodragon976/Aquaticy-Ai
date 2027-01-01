"""Liest das alte Office-Format (OLE2): Stroeme, eingebettete Dateien und Makros im Klartext."""

from __future__ import annotations

import re
import struct
from collections.abc import Iterator

_FREI = 0xFFFFFFFA
MAX_STROEME = 4000
MAX_STROM = 100 * 1024 * 1024


class Datei:
    def __init__(self, daten: bytes) -> None:
        self.daten = daten
        if daten[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
            raise ValueError("kein OLE")
        gross, klein = struct.unpack_from("<HH", daten, 30)
        if not 7 <= gross <= 16 or not 2 <= klein <= 12:
            raise ValueError("Sektoren")
        self._gross, self._klein = 1 << gross, 1 << klein
        (_, verzeichnis, _, self._grenze, mini, _, difat, difatzahl) = struct.unpack_from(
            "<IIIIIIII", daten, 44)
        tafeln = list(struct.unpack_from("<109I", daten, 76))
        gesehen: set[int] = set()
        while difat < _FREI and difat not in gesehen and len(gesehen) <= difatzahl + 1:
            gesehen.add(difat)
            felder = self._zahlen(self._sektor(difat))
            tafeln += felder[:-1]
            difat = felder[-1] if felder else _FREI
        self._fat: list[int] = []
        for sektor in tafeln:
            if sektor < _FREI:
                self._fat += self._zahlen(self._sektor(sektor))
        self._minifat = self._zahlen(self._kette(mini))
        self._eintraege = self._verzeichnis(self._kette(verzeichnis))
        self._mini = self._kette(self._eintraege[0][2]) if self._eintraege else b""

    @staticmethod
    def _zahlen(roh: bytes) -> list[int]:
        return list(struct.unpack(f"<{len(roh) // 4}I", roh[:len(roh) // 4 * 4]))

    def _sektor(self, nummer: int) -> bytes:
        ort = (nummer + 1) * self._gross
        return self.daten[ort:ort + self._gross]

    def _kette(self, sektor: int, hoechstens: int = MAX_STROM) -> bytes:
        stuecke, gesehen, laenge = [], set(), 0
        while sektor < min(_FREI, len(self._fat)) and sektor not in gesehen and laenge < hoechstens:
            gesehen.add(sektor)
            stuecke.append(self._sektor(sektor))
            laenge += self._gross
            sektor = self._fat[sektor]
        return b"".join(stuecke)

    def _verzeichnis(self, roh: bytes) -> list[tuple[str, int, int, int, str]]:
        """Name, Art, erster Sektor, Laenge und Pfad jedes Eintrags."""
        saetze = []
        for i in range(0, min(len(roh), 128 * MAX_STROEME), 128):
            satz = roh[i:i + 128]
            if len(satz) < 128:
                break
            n = struct.unpack_from("<H", satz, 64)[0]
            name = satz[:max(0, min(n, 64) - 2)].decode("utf-16-le", "replace")
            links, rechts, kind = struct.unpack_from("<III", satz, 68)
            sektor, laenge = struct.unpack_from("<IQ", satz, 116)
            if self._gross == 512:
                laenge &= 0xFFFFFFFF
            saetze.append((name, satz[66], sektor, laenge, links, rechts, kind))
        pfade = [""] * len(saetze)
        offen = [(saetze[0][6], "")] if saetze else []
        gesehen = set()
        while offen:
            nr, pfad = offen.pop()
            if nr >= len(saetze) or nr in gesehen:
                continue
            gesehen.add(nr)
            name, art, _, _, links, rechts, kind = saetze[nr]
            pfade[nr] = pfad + name
            offen += [(links, pfad), (rechts, pfad)]
            if art == 1:
                offen.append((kind, pfad + name + "/"))
        return [(s[0], s[1], s[2], s[3], p or s[0]) for s, p in zip(saetze, pfade, strict=True)]

    def _inhalt(self, sektor: int, laenge: int) -> bytes:
        if laenge >= self._grenze:
            return self._kette(sektor, min(laenge, MAX_STROM))[:laenge]
        stuecke, gesehen = [], set()
        while sektor < min(_FREI, len(self._minifat)) and sektor not in gesehen:
            gesehen.add(sektor)
            stuecke.append(self._mini[sektor * self._klein:(sektor + 1) * self._klein])
            sektor = self._minifat[sektor]
        return b"".join(stuecke)[:laenge]

    @property
    def namen(self) -> list[str]:
        return [e[4] for e in self._eintraege if e[1] == 2]

    @property
    def verschluesselt(self) -> bool:
        return any(n.endswith("EncryptedPackage") for n in self.namen)

    def strom(self, pfad: str) -> bytes:
        for _, art, sektor, laenge, name in self._eintraege:
            if art == 2 and name.lower() == pfad.lower():
                return self._inhalt(sektor, laenge)
        return b""

    def stroeme(self) -> Iterator[tuple[str, bytes]]:
        """Jeder Strom. Verpackte Dateien ("Ole10Native") kommen gleich ausgepackt dazu."""
        for name, art, sektor, laenge, pfad in self._eintraege:
            if art != 2 or not laenge:
                continue
            inhalt = self._inhalt(sektor, laenge)
            yield msi_name(pfad), inhalt
            if name.lower().endswith("ole10native") and (datei := _verpackt(inhalt)):
                yield datei

    def makros(self) -> Iterator[tuple[str, bytes]]:
        """Name und Quelltext jedes VBA-Moduls."""
        for pfad in self.namen:
            if not pfad.lower().endswith("vba/dir"):
                continue
            wurzel = pfad[:-3]
            for modul, stelle in _module(vba_auspacken(self.strom(pfad))):
                quelle = vba_auspacken(self.strom(wurzel + modul)[stelle:])
                if quelle:
                    yield modul, quelle


def _verpackt(roh: bytes) -> tuple[str, bytes] | None:
    """Eine Datei, die jemand per "Objekt einfuegen" in ein Dokument gelegt hat."""
    try:
        ort = 6
        name = roh[ort:roh.index(b"\0", ort)]
        ort = roh.index(b"\0", ort) + 1
        ort = roh.index(b"\0", ort) + 1 + 4
        laenge = struct.unpack_from("<I", roh, ort)[0]
        ort += 4 + laenge
        groesse = struct.unpack_from("<I", roh, ort)[0]
        inhalt = roh[ort + 4:ort + 4 + groesse]
    except (ValueError, struct.error):
        return None
    return (name.decode("latin-1") or "objekt", inhalt) if inhalt else None


def msi_name(pfad: str) -> str:
    """In Installationspaketen sind die Namen der Stroeme verschluesselt gespeichert."""
    zeichen = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz._"
    fertig = []
    for c in pfad:
        n = ord(c)
        if 0x3800 <= n < 0x4800:
            fertig.append(zeichen[n - 0x3800 & 63] + zeichen[(n - 0x3800) >> 6 & 63])
        elif 0x4800 <= n < 0x4840:
            fertig.append(zeichen[n - 0x4800])
        elif n != 0x4840:
            fertig.append(c)
    return "".join(fertig)


# --- Makros ------------------------------------------------------------------

def vba_auspacken(roh: bytes) -> bytes:
    """Das Packverfahren von VBA: Bloecke zu 4096 Bytes mit Verweisen zurueck."""
    if roh[:1] != b"\1":
        return b""
    fertig, ort = bytearray(), 1
    while ort + 2 <= len(roh) and len(fertig) < 20 * 1024 * 1024:
        kopf = struct.unpack_from("<H", roh, ort)[0]
        if kopf >> 12 & 7 != 3:  # Hier beginnt kein Block mehr.
            break
        ende = min(len(roh), ort + (kopf & 0xFFF) + 3)
        ort += 2
        anfang = len(fertig)
        if not kopf & 0x8000:
            fertig += roh[ort:ort + 4096]
            ort += 4096
            continue
        while ort < ende:
            merkmale = roh[ort]
            ort += 1
            for bit in range(8):
                if ort >= ende:
                    break
                if not merkmale >> bit & 1:
                    fertig.append(roh[ort])
                    ort += 1
                    continue
                if ort + 2 > len(roh):
                    return bytes(fertig)
                marke = struct.unpack_from("<H", roh, ort)[0]
                ort += 2
                breite = max(4, (len(fertig) - anfang - 1).bit_length())
                laenge = (marke & 0xFFFF >> breite) + 3
                zurueck = (marke >> 16 - breite) + 1
                if zurueck > len(fertig):
                    return bytes(fertig)
                for _ in range(laenge):
                    fertig.append(fertig[-zurueck])
    return bytes(fertig)


def _module(verzeichnis: bytes) -> Iterator[tuple[str, int]]:
    """Aus dem Strom ``dir``: Name jedes Moduls und wo sein Quelltext beginnt."""
    for treffer in re.finditer(rb"\x1a\x00(.{4})", verzeichnis, re.S):
        laenge = struct.unpack("<I", treffer[1])[0]
        ort = treffer.end() + laenge
        if laenge > 256 or verzeichnis[ort:ort + 2] != b"\x32\x00":
            continue
        breit = struct.unpack_from("<I", verzeichnis, ort + 2)[0]
        name = verzeichnis[ort + 6:ort + 6 + breit].decode("utf-16-le", "replace")
        stelle = verzeichnis.find(b"\x31\x00\x04\x00\x00\x00", ort)
        if stelle >= 0 and stelle + 10 <= len(verzeichnis):
            yield name, struct.unpack_from("<I", verzeichnis, stelle + 6)[0]

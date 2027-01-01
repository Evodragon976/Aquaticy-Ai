"""Holt aus Archiven, Dokumenten und Abbildern heraus, was darin steckt -- ohne etwas zu starten.

Jeder Fund ist ein :class:`Inhalt`. Grenzen fuer Groesse, Zahl und Tiefe schuetzen vor Archiven, die
gepackt klein und ausgepackt riesig sind ("Bomben"). Wer an eine Grenze stoesst, sagt es: Die Datei
gilt dann nie als ganz geprueft.
"""

from __future__ import annotations

import base64
import binascii
import bz2
import email
import email.policy
import io
import lzma
import re
import struct
import tarfile
import zipfile
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from . import cab, ole, siebenzip
from .typen import Typ

#: So melden die Packverfahren beschaedigte Daten.
KAPUTT = (OSError, EOFError, ValueError, zlib.error, lzma.LZMAError, struct.error, KeyError,
          IndexError, NotImplementedError, RuntimeError, OverflowError, MemoryError,
          zipfile.BadZipFile, tarfile.TarError, binascii.Error, LookupError)


@dataclass(frozen=True)
class Inhalt:
    name: str
    daten: bytes
    #: Woher: "eintrag", "makro", "strom", "anhang", "zusatz", "seite"
    art: str = "eintrag"


@dataclass
class Grenzen:
    """Was eine Pruefung hoechstens auspackt. Gilt fuer alle Ebenen zusammen."""

    gesamt: int = 400 * 1024 * 1024
    einzeln: int = 100 * 1024 * 1024
    zahl: int = 10000
    faktor: int = 250  # so viel groesser als gepackt darf ein Archiv ausgepackt sein
    verbraucht: int = 0
    gezaehlt: int = 0


@dataclass
class Befund:
    """Was beim Auspacken auffiel."""

    verschluesselt: bool = False
    bombe: bool = False
    unvollstaendig: bool = False  # Grenze erreicht oder Verfahren unbekannt
    namen: list[str] = field(default_factory=list)


class Entpacker:
    """Packt eine Datei aus. ``befund`` sagt danach, was nicht ging."""

    def __init__(self, grenzen: Grenzen) -> None:
        self.grenzen = grenzen
        self.befund = Befund()

    def _platz(self) -> int:
        frei = self.grenzen.gesamt - self.grenzen.verbraucht
        return max(0, min(self.grenzen.einzeln, frei))

    def _nimm(self, name: str, daten: bytes, art: str = "eintrag") -> Iterator[Inhalt]:
        self.grenzen.gezaehlt += 1
        self.grenzen.verbraucht += len(daten)
        if self.grenzen.gezaehlt > self.grenzen.zahl:
            self.befund.unvollstaendig = True
            return
        self.befund.namen.append(name)
        if daten:
            yield Inhalt(name, daten, art)

    def _strom(self, lesen: Callable[[int], bytes], gepackt: int) -> bytes:
        """Liest hoechstens so viel, wie erlaubt ist, und erkennt Bomben."""
        platz = self._platz()
        daten = lesen(platz + 1)
        if len(daten) > platz:
            self.befund.unvollstaendig = True
            daten = daten[:platz]
        if len(daten) > 20 * 1024 * 1024 and len(daten) > gepackt * self.grenzen.faktor:
            self.befund.bombe = True
        return daten

    def auspacken(self, daten: bytes, typ: Typ, name: str = "") -> Iterator[Inhalt]:
        """Alles, was in der Datei steckt. Unbekannte Formate ergeben nichts."""
        weg = _WEGE.get(typ.art)
        if weg is None:
            return
        try:
            yield from weg(self, daten, name)
        except KAPUTT:
            self.befund.unvollstaendig = True

    # --- ZIP und alles, was darauf aufbaut --------------------------------------

    def _zip(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        anfang = daten.find(b"PK\3\4", 0, 1 << 20) if daten[:4] == b"Cr24" else 0
        try:
            archiv = zipfile.ZipFile(io.BytesIO(daten[anfang:]))
        except (zipfile.BadZipFile, *KAPUTT):
            yield from self._zip_ohne_verzeichnis(daten)
            return
        gesehen = set()
        with archiv:
            for eintrag in archiv.infolist():
                gesehen.add(eintrag.header_offset)
                if eintrag.is_dir():
                    continue
                if eintrag.flag_bits & 1:
                    # Auf Android ist das ein Trick: Dort zaehlt das Bit nicht.
                    self.befund.verschluesselt = True
                    self.befund.namen.append(eintrag.filename)
                    continue
                try:
                    with archiv.open(eintrag) as strom:
                        inhalt = self._strom(strom.read, eintrag.compress_size)
                except KAPUTT:
                    inhalt = self._zip_roh(daten, anfang + eintrag.header_offset,
                                           eintrag.compress_size)
                yield from self._nimm(eintrag.filename, inhalt)
                if self.befund.bombe or not self._platz():
                    self.befund.unvollstaendig = True
                    return

    def _zip_roh(self, daten: bytes, ort: int, gepackt: int) -> bytes:
        """Eintraege, an denen ``zipfile`` scheitert: Schadsoftware beschaedigt sie mit Absicht."""
        if daten[ort:ort + 4] != b"PK\3\4":
            return b""
        verfahren, laenge = struct.unpack_from("<H", daten, ort + 8)[0], struct.unpack_from(
            "<HH", daten, ort + 26)
        anfang = ort + 30 + sum(laenge)
        roh = daten[anfang:anfang + gepackt] if gepackt else daten[anfang:]
        if verfahren == 0:
            return roh[:self._platz()]
        try:
            return zlib.decompressobj(-15).decompress(roh, self._platz())
        except zlib.error:
            return roh[:self._platz()] if verfahren != 8 else b""

    def _zip_ohne_verzeichnis(self, daten: bytes) -> Iterator[Inhalt]:
        """Dem Archiv fehlt das Verzeichnis am Ende: Dann zaehlen die Koepfe der Eintraege."""
        self.befund.unvollstaendig = True
        for treffer in re.finditer(rb"PK\x03\x04", daten):
            ort = treffer.start()
            if ort + 30 > len(daten):
                break
            gepackt, _, n, _ = struct.unpack_from("<IIHH", daten, ort + 18)
            name = daten[ort + 30:ort + 30 + n].decode("utf-8", "replace")
            inhalt = self._zip_roh(daten, ort, gepackt)
            if inhalt:
                yield from self._nimm(name, inhalt)
            if not self._platz():
                return

    # --- Einzelne gepackte Dateien ----------------------------------------------

    def _gepackt(self, daten: bytes, name: str,
                 macher: Callable[[], zlib._Decompress | bz2.BZ2Decompressor
                                  | lzma.LZMADecompressor]) -> Iterator[Inhalt]:
        """gzip, bzip2 und xz -- auch mehrere hintereinander in einer Datei."""
        fertig, rest = bytearray(), daten
        platz = self._platz()
        while rest and len(fertig) < platz:
            helfer = macher()
            try:
                fertig += helfer.decompress(rest, platz - len(fertig))
            except KAPUTT:
                self.befund.unvollstaendig = True
                break
            if not helfer.eof:
                self.befund.unvollstaendig = True
                break
            rest = helfer.unused_data.lstrip(b"\0")
        if len(fertig) > 20 * 1024 * 1024 and len(fertig) > len(daten) * self.grenzen.faktor:
            self.befund.bombe = True
        innen = re.sub(r"\.(gz|tgz|bz2|tbz2?|xz|txz|lzma|z)$", "", name, flags=re.I) or "inhalt"
        yield from self._nimm(innen, bytes(fertig))

    def _gz(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        yield from self._gepackt(daten, name, lambda: zlib.decompressobj(31))

    def _bz2(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        yield from self._gepackt(daten, name, bz2.BZ2Decompressor)

    def _xz(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        yield from self._gepackt(daten, name,
                                 lambda: lzma.LZMADecompressor(memlimit=256 * 1024 * 1024))

    # --- TAR, CPIO, AR, DEB, RPM ------------------------------------------------

    def _tar(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        with tarfile.open(fileobj=io.BytesIO(daten), mode="r:") as archiv:
            for eintrag in archiv:
                strom = archiv.extractfile(eintrag) if eintrag.isreg() else None
                if strom is not None:
                    yield from self._nimm(eintrag.name, self._strom(strom.read, eintrag.size))
                if not self._platz():
                    self.befund.unvollstaendig = True
                    return

    def _cpio(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        ort = 0
        while daten[ort:ort + 6] in (b"070701", b"070702"):
            felder = [int(daten[ort + 6 + 8 * i:ort + 14 + 8 * i], 16) for i in range(13)]
            laenge, namen = felder[6], felder[11]
            innen = daten[ort + 110:ort + 110 + namen - 1].decode("utf-8", "replace")
            anfang = (ort + 110 + namen + 3) & ~3
            if innen == "TRAILER!!!":
                return
            if felder[1] & 0o170000 == 0o100000:
                yield from self._nimm(innen, daten[anfang:anfang + min(laenge, self._platz())])
            ort = (anfang + laenge + 3) & ~3

    def _ar(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        ort = 8
        while ort + 60 <= len(daten) and daten[ort + 58:ort + 60] == b"`\n":
            innen = daten[ort:ort + 16].decode("latin-1").strip(" /")
            laenge = int(daten[ort + 48:ort + 58])
            yield from self._nimm(innen or "inhalt", daten[ort + 60:ort + 60 + laenge])
            ort += 60 + laenge + laenge % 2

    def _rpm(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        """Hinter den Koepfen steht ein gepacktes CPIO-Archiv."""
        ort = 96
        for _ in range(2):
            if daten[ort:ort + 3] != b"\x8e\xad\xe8":
                break
            zahl, laenge = struct.unpack_from(">II", daten, ort + 8)
            ort += 16 + 16 * zahl + laenge
            ort += -ort % 8 if daten[ort:ort + 1] == b"\0" or _ == 0 else 0
        yield from self._nimm("inhalt.cpio", daten[ort:], "strom")

    # --- Fremde Verfahren aus eigenen Modulen -----------------------------------

    def _sieben(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        archiv = siebenzip.Archiv(daten, self._platz())
        self.befund.verschluesselt |= archiv.verschluesselt
        self.befund.unvollstaendig |= archiv.unvollstaendig
        self.befund.namen.extend(archiv.namen)
        for innen, inhalt in archiv.dateien():
            yield from self._nimm(innen, inhalt)
        self.befund.unvollstaendig |= archiv.unvollstaendig

    def _cab(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        archiv = cab.Archiv(daten, self._platz())
        for innen, inhalt in archiv.dateien():
            yield from self._nimm(innen, inhalt)
        self.befund.unvollstaendig |= archiv.unvollstaendig
        self.befund.namen.extend(archiv.namen)

    def _rar(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        """RAR ist ein geschuetztes Verfahren. Lesen lassen sich Namen und Ungepacktes."""
        self.befund.unvollstaendig = True
        for innen, inhalt, zu in _rar_eintraege(daten):
            self.befund.verschluesselt |= zu
            self.befund.namen.append(innen)
            if inhalt:
                yield from self._nimm(innen, inhalt)

    def _iso(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        for innen, ort, laenge in _iso_eintraege(daten):
            yield from self._nimm(innen, daten[ort:ort + min(laenge, self._platz())])

    # --- Dokumente ----------------------------------------------------------------

    def _ole(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        datei = ole.Datei(daten)
        for pfad, inhalt in datei.stroeme():
            yield from self._nimm(pfad, inhalt, "strom")
        for modul, quelltext in datei.makros():
            yield from self._nimm(modul + ".vba", quelltext, "makro")
        self.befund.verschluesselt |= datei.verschluesselt

    def _pdf(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        """Die gepackten Stroeme eines PDFs. Bilder bleiben, wie sie sind."""
        zahl = 0
        for treffer in re.finditer(rb"<<((?:(?!endobj).){0,4000}?)>>\s*stream\r?\n", daten, re.S):
            kopf, anfang = treffer[1], treffer.end()
            ende = daten.find(b"endstream", anfang)
            if ende < 0:
                ende = len(daten)
            zahl += 1
            if zahl > 5000 or not self._platz():
                self.befund.unvollstaendig = True
                return
            if re.search(rb"/Subtype\s*/Image", kopf) and not re.search(rb"/JBIG2", kopf):
                continue
            inhalt = pdf_filter(kopf, daten[anfang:ende], self._platz())
            if inhalt is not None:
                eingebettet = b"/EmbeddedFile" in kopf
                yield from self._nimm(f"strom{zahl}", inhalt,
                                      "anhang" if eingebettet else "strom")
        self.befund.verschluesselt |= b"/Encrypt" in daten[-4096:] or bool(
            re.search(rb"/Encrypt\s+\d+\s+\d+\s+R", daten))

    def _mail(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        nachricht = email.message_from_bytes(daten, policy=email.policy.compat32)
        for nr, teil in enumerate(nachricht.walk()):
            if teil.is_multipart() or nr > 2000:
                continue
            roh = teil.get_payload(decode=True)
            if isinstance(roh, bytes):
                art = "anhang" if teil.get_filename() else "seite"
                endung = ".html" if teil.get_content_type() == "text/html" else ".txt"
                yield from self._nimm(str(teil.get_filename() or f"text{nr}{endung}"), roh, art)

    def _seite(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        """Dateien, die als Text in einer Seite stehen (``data:``-Adressen und langes base64)."""
        for nr, treffer in enumerate(_DATEN_ADRESSE.finditer(daten)):
            if nr > 500:
                break
            inhalt = base64_lesen(treffer[2])
            if len(inhalt) > 64:
                yield from self._nimm(f"daten{nr}.{treffer[1].decode('latin-1').split('/')[-1]}",
                                      inhalt, "anhang")

    def _onenote(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        """In OneNote-Dateien stehen Anhaenge hinter einer festen Kennung."""
        kennung = bytes.fromhex("e716e3bd65261145a4c48d4d0b7a9eac")
        ort = daten.find(kennung)
        nr = 0
        while ort >= 0 and nr < 500:
            laenge = struct.unpack_from("<Q", daten, ort + 16)[0]
            yield from self._nimm(f"anhang{nr}", daten[ort + 36:ort + 36 + laenge], "anhang")
            nr += 1
            ort = daten.find(kennung, ort + 16)

    def _rtf(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        """Eingebettete Objekte stehen in RTF als Hex-Text."""
        for nr, treffer in enumerate(re.finditer(rb"\\objdata(?![a-z])", daten)):
            if nr > 200:
                break
            roh = _rtf_hex(daten[treffer.end():treffer.end() + 40 * 1024 * 1024])
            if len(roh) > 16:
                yield from self._nimm(f"objekt{nr}", roh, "anhang")
                ort = roh.find(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
                if ort > 0:
                    yield from self._nimm(f"objekt{nr}.ole", roh[ort:], "anhang")

    def _swf(self, daten: bytes, name: str) -> Iterator[Inhalt]:
        if daten[:3] == b"CWS":
            innen = zlib.decompressobj().decompress(daten[8:], self._platz())
        elif daten[:3] == b"ZWS":
            helfer = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[
                siebenzip.lzma1_filter(daten[12:17])])
            innen = helfer.decompress(daten[17:], self._platz())
        else:
            return
        yield from self._nimm(name or "flash", b"FWS" + daten[3:8] + innen, "strom")


# --- Helfer ------------------------------------------------------------------

_DATEN_ADRESSE = re.compile(
    rb"data:([\w.+-]{1,60}/[\w.+-]{1,80})?(?:;[\w=.\"'-]{1,80}){0,4};base64,\s*([A-Za-z0-9+/=%\s]{64,})",
    re.IGNORECASE)


def base64_lesen(text: bytes) -> bytes:
    """Base64, auch mit Zeilenumbruechen und fehlendem Ende."""
    rein = re.sub(rb"[^A-Za-z0-9+/]", b"", text.replace(b"-", b"+").replace(b"_", b"/"))
    try:
        return base64.b64decode(rein + b"=" * (-len(rein) % 4))
    except (binascii.Error, ValueError):
        return b""


def _rtf_hex(text: bytes) -> bytes:
    """Liest Hex bis zum Ende der Gruppe. Befehle dazwischen sind ein bekannter Trick."""
    ende = text.find(b"}")
    tiefe = text.count(b"{", 0, ende if ende >= 0 else len(text))
    while tiefe and ende >= 0:
        ende = text.find(b"}", ende + 1)
        tiefe -= 1
    stueck = text[:ende] if ende >= 0 else text
    stueck = re.sub(rb"\\'[0-9a-fA-F]{2}|\\[a-zA-Z]+-?\d* ?|\\.|[{}]", b"", stueck)
    rein = re.sub(rb"[^0-9a-fA-F]", b"", stueck)
    return bytes.fromhex(rein[:len(rein) // 2 * 2].decode("ascii"))


def pdf_filter(kopf: bytes, roh: bytes, platz: int) -> bytes | None:
    """Wendet die Filter eines PDF-Stroms an. None: Es gibt nichts auszupacken."""
    stelle = re.search(rb"/(?:Filter|F)\s*(\[[^\]]*\]|/[\w#]+)", kopf)
    if not stelle:
        return roh
    # ``#46late`` ist dasselbe wie ``Flate``: So versteckt sich mancher.
    text = re.sub(rb"#([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]), stelle[1])
    for filter_ in re.findall(rb"/(\w+)", text):
        try:
            if filter_ in (b"FlateDecode", b"Fl"):
                helfer = zlib.decompressobj()
                roh = helfer.decompress(roh, platz)
            elif filter_ in (b"ASCIIHexDecode", b"AHx"):
                rein = re.sub(rb"[^0-9a-fA-F]", b"", roh.split(b">")[0])
                roh = bytes.fromhex(rein[:len(rein) // 2 * 2].decode("ascii"))
            elif filter_ in (b"ASCII85Decode", b"A85"):
                roh = base64.a85decode(re.sub(rb"\s", b"", roh).split(b"~>")[0].removeprefix(b"<~"))
            elif filter_ in (b"RunLengthDecode", b"RL"):
                roh = _lauflaengen(roh, platz)
            else:
                return None
        except KAPUTT:
            return roh if filter_ != b"FlateDecode" else _notfalls(roh, platz)
    return roh


def _notfalls(roh: bytes, platz: int) -> bytes | None:
    """Kaputtes Ende oder fehlender Kopf: So viel lesen, wie geht."""
    for art in (15, -15):
        helfer = zlib.decompressobj(art)
        fertig = bytearray()
        try:
            for i in range(0, len(roh), 1024):
                fertig += helfer.decompress(roh[i:i + 1024], platz)
        except zlib.error:
            pass
        if fertig:
            return bytes(fertig)
    return None


def _lauflaengen(roh: bytes, platz: int) -> bytes:
    fertig, i = bytearray(), 0
    while i < len(roh) and roh[i] != 128 and len(fertig) < platz:
        if roh[i] < 128:
            fertig += roh[i + 1:i + 2 + roh[i]]
            i += roh[i] + 2
        else:
            fertig += roh[i + 1:i + 2] * (257 - roh[i])
            i += 2
    return bytes(fertig)


def _iso_eintraege(daten: bytes) -> Iterator[tuple[str, int, int]]:
    """Name, Stelle und Laenge jeder Datei auf einem CD-Abbild."""
    wurzel, breit = b"", False
    for ort in range(0x8000, min(len(daten), 0x8000 + 64 * 2048), 2048):
        art = daten[ort]
        if daten[ort + 1:ort + 6] != b"CD001" or art == 255:
            break
        if art == 1 and not wurzel:
            wurzel = daten[ort + 156:ort + 190]
        if art == 2 and daten[ort + 88:ort + 91] in (b"%/@", b"%/C", b"%/E"):  # lange Namen
            wurzel, breit = daten[ort + 156:ort + 190], True
    offen, gesehen = [(wurzel, "")], set[int]()
    while offen:
        eintrag, pfad = offen.pop()
        if len(eintrag) < 34:
            continue
        ort, laenge = struct.unpack_from("<I", eintrag, 2)[0], struct.unpack_from("<I", eintrag, 10)[0]
        if ort in gesehen or len(gesehen) > 5000:
            continue
        gesehen.add(ort)
        stelle, ende = ort * 2048, min(ort * 2048 + laenge, len(daten))
        while stelle < ende:
            lang = daten[stelle]
            if not lang:
                stelle = (stelle // 2048 + 1) * 2048
                continue
            satz = daten[stelle:stelle + lang]
            stelle += lang
            if len(satz) < 34 or satz[33:33 + satz[32]] in (b"\0", b"\1"):
                continue
            name = satz[33:33 + satz[32]].decode("utf-16-be" if breit else "latin-1", "replace")
            name = pfad + name.split(";")[0]
            if satz[25] & 2:
                offen.append((satz[:34], name + "/"))
            else:
                yield (name, struct.unpack_from("<I", satz, 2)[0] * 2048,
                       struct.unpack_from("<I", satz, 10)[0])


def _rar_eintraege(daten: bytes) -> Iterator[tuple[str, bytes, bool]]:
    """Name, Inhalt (nur wenn ungepackt) und ob verschluesselt."""
    if daten[:8] == b"Rar!\x1a\x07\x01\0":
        yield from _rar5(daten)
        return
    ort = 7
    for _ in range(10000):
        if ort + 7 > len(daten):
            return
        art, merkmale, laenge = struct.unpack_from("<BHH", daten, ort + 2)
        if laenge < 7:
            return
        dazu = struct.unpack_from("<I", daten, ort + 7)[0] if merkmale & 0x8000 or art == 0x74 else 0
        if art == 0x73 and merkmale & 0x80:
            yield "(verschlüsselte Namen)", b"", True
            return
        if art == 0x74:
            verfahren = daten[ort + 25]
            namen = struct.unpack_from("<H", daten, ort + 26)[0]
            name = daten[ort + 32:ort + 32 + namen].split(b"\0")[0].decode("utf-8", "replace")
            zu = bool(merkmale & 4)
            inhalt = daten[ort + laenge:ort + laenge + dazu] if verfahren == 0x30 and not zu else b""
            yield name, inhalt, zu
        ort += laenge + dazu


def _rar5(daten: bytes) -> Iterator[tuple[str, bytes, bool]]:
    def zahl(ort: int) -> tuple[int, int]:
        wert = schub = 0
        for _ in range(10):
            wert |= (daten[ort] & 127) << schub
            schub += 7
            ort += 1
            if not daten[ort - 1] & 128:
                break
        return wert, ort

    ort = 8
    for _ in range(10000):
        if ort + 7 > len(daten):
            return
        laenge, p = zahl(ort + 4)
        kopfende = p + laenge
        art, p = zahl(p)
        merkmale, p = zahl(p)
        extra = dazu = 0
        if merkmale & 1:
            extra, p = zahl(p)
        if merkmale & 2:
            dazu, p = zahl(p)
        if art == 4:
            yield "(verschlüsselte Namen)", b"", True
            return
        if art == 2:
            felder, p = zahl(p)
            _, p = zahl(p)
            _, p = zahl(p)
            p += (4 if felder & 2 else 0) + (4 if felder & 4 else 0)
            verfahren, p = zahl(p)
            _, p = zahl(p)
            n, p = zahl(p)
            name = daten[p:p + n].decode("utf-8", "replace")
            zu = bool(extra) and b"\x01" == daten[p + n + 1:p + n + 2]
            gepackt = verfahren >> 7 & 7
            yield name, daten[kopfende:kopfende + dazu] if not gepackt and not zu else b"", zu
        ort = kopfende + dazu
        if art == 5:
            return


_WEGE: dict[str, Callable[[Entpacker, bytes, str], Iterator[Inhalt]]] = {
    **dict.fromkeys(("zip", "apk", "appbund", "jar", "ipa", "erweiterung", "docx", "xlsx", "pptx",
                     "odf", "epub"), Entpacker._zip),
    "gz": Entpacker._gz, "bz2": Entpacker._bz2, "xz": Entpacker._xz, "lzma": Entpacker._xz,
    "tar": Entpacker._tar, "cpio": Entpacker._cpio, "ar": Entpacker._ar, "deb": Entpacker._ar,
    "rpm": Entpacker._rpm, "7z": Entpacker._sieben, "cab": Entpacker._cab, "rar": Entpacker._rar,
    "iso": Entpacker._iso, "ole": Entpacker._ole, "msi": Entpacker._ole, "msg": Entpacker._ole,
    "pdf": Entpacker._pdf, "mail": Entpacker._mail, "html": Entpacker._seite,
    "svg": Entpacker._seite, "onenote": Entpacker._onenote, "rtf": Entpacker._rtf,
    "swf": Entpacker._swf,
}

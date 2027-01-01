"""Zerlegt Programme fuer Windows (PE), Linux (ELF) und macOS (Mach-O), ohne sie zu starten."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .ordinale import TAFELN

#: Mehr liest kein ehrliches Programm ein. Darueber hoert das Zaehlen auf.
MAX_TEILE = 96
MAX_BIBLIOTHEKEN = 512
MAX_NAMEN = 20000


@dataclass
class Teil:
    """Ein Abschnitt eines Programms."""

    name: bytes
    groesse_im_speicher: int
    adresse: int
    groesse: int
    ort: int
    merkmale: int

    @property
    def ausfuehrbar(self) -> bool:
        return bool(self.merkmale & 0x20000000)

    @property
    def beschreibbar(self) -> bool:
        return bool(self.merkmale & 0x80000000)


@dataclass
class Programm:
    """Der Aufbau, den alle drei Formate gemeinsam haben."""

    art: str
    start: int | None = None  # Stelle des Programmstarts in der Datei
    startadresse: int = 0
    teile: list[Teil] = field(default_factory=list)
    importe: dict[str, list[str]] = field(default_factory=dict)
    exporte: list[str] = field(default_factory=list)
    bits: int = 32
    zusatz: int = 0  # Ab hier haengt etwas hinter dem Programm

    @property
    def funktionen(self) -> set[str]:
        return {name for namen in self.importe.values() for name in namen}


@dataclass
class Windows(Programm):
    """Alles, was die Bewertung von Windows-Programmen braucht."""

    dos: tuple[int, ...] = ()
    kopf: tuple[int, ...] = ()  # Machine .. Characteristics
    wahl: dict[str, int] = field(default_factory=dict)
    verzeichnisse: list[tuple[int, int]] = field(default_factory=list)  # (Adresse, Groesse)
    rich: list[int] = field(default_factory=list)
    dotnet: bool = False
    verschiebbar: bool = False
    signiert: bool = False


_WAHL32 = ("Magic MajorLinker MinorLinker SizeOfCode SizeOfInit SizeOfUninit EntryPoint BaseOfCode "
           "BaseOfData ImageBase SectionAlignment FileAlignment MajorOS MinorOS MajorImage "
           "MinorImage MajorSub MinorSub Reserved1 SizeOfImage SizeOfHeaders CheckSum Subsystem "
           "DllChar StackReserve StackCommit HeapReserve HeapCommit LoaderFlags Rvas").split()
_WAHL64 = [n for n in _WAHL32 if n != "BaseOfData"]


def _zahl(daten: bytes, form: str, ort: int) -> tuple[int, ...]:
    if ort < 0 or ort + struct.calcsize(form) > len(daten):
        raise ValueError("zu kurz")
    return struct.unpack_from(form, daten, ort)


def _text(daten: bytes, ort: int, hoechstens: int = 512) -> bytes:
    if not 0 <= ort < len(daten):
        return b""
    ende = daten.find(b"\0", ort, ort + hoechstens)
    return daten[ort:ende if ende >= 0 else ort + hoechstens]


def _druckbar(name: bytes) -> bool:
    return bool(name) and all(32 < b < 127 for b in name)


def windows(daten: bytes) -> Windows | None:
    """Liest ein PE-Programm. None, wenn der Kopf nicht zu lesen ist."""
    try:
        dos = _zahl(daten, "<30H I".replace(" ", ""), 0)
        pe = dos[30]
        if daten[pe:pe + 4] != b"PE\0\0":
            return None
        kopf = _zahl(daten, "<HHIIIHH", pe + 4)
        magie = _zahl(daten, "<H", pe + 24)[0]
        breit = magie == 0x20B
        form = "<HBBIIIIIQIIHHHHHHIIIIHHQQQQII" if breit else "<HBBIIIIIIIIIHHHHHHIIIIHHIIIIII"
        werte = _zahl(daten, form, pe + 24)
    except (ValueError, struct.error):
        return None
    wahl = dict(zip(_WAHL64 if breit else _WAHL32, werte, strict=True))
    p = Windows("pe", bits=64 if breit else 32, dos=dos, kopf=kopf, wahl=wahl)
    ort = pe + 24 + struct.calcsize(form)
    for i in range(min(wahl["Rvas"] & 0x7FFFFFFF, 16)):
        try:
            adresse, groesse = _zahl(daten, "<II", ort + 8 * i)
        except ValueError:
            break
        p.verzeichnisse.append((adresse, groesse))
    ort = pe + 24 + kopf[5]
    for i in range(min(kopf[1], MAX_TEILE)):
        try:
            roh = _zahl(daten, "<8sIIIIIIHHI", ort + 40 * i)
        except ValueError:
            break
        p.teile.append(Teil(bytes(roh[0]), roh[1], roh[2], roh[3], roh[4], roh[9]))
    p.startadresse = wahl["EntryPoint"]
    p.start = ort_im_bild(p, daten, p.startadresse)
    p.zusatz = _zusatz(p, daten)
    p.signiert = len(p.verzeichnisse) > 4 and p.verzeichnisse[4][1] > 0
    p.dotnet = len(p.verzeichnisse) > 14 and p.verzeichnisse[14][1] > 0
    p.rich = _rich(daten, pe)
    _importe(p, daten)
    _exporte(p, daten)
    p.verschiebbar = _verschiebbar(p, daten)
    return p


def _ausgerichtet(ort: int) -> int:
    """Windows rundet die Stelle eines Teils in der Datei auf 512 ab."""
    return ort & ~0x1FF


def ort_im_bild(p: Windows, daten: bytes, adresse: int) -> int | None:
    """Von der Adresse im Speicher zur Stelle in der Datei."""
    for teil in p.teile:
        spanne = max(teil.groesse, teil.groesse_im_speicher)
        if teil.adresse <= adresse < teil.adresse + spanne:
            ort = adresse - teil.adresse + _ausgerichtet(teil.ort)
            return ort if ort < len(daten) else None
    if adresse < min((t.adresse for t in p.teile), default=1 << 40):
        return adresse if adresse < len(daten) else None
    return None


def _zusatz(p: Windows, daten: bytes) -> int:
    """Wo das Programm endet. Dahinter haengen Installationspakete oder Versteckte."""
    ende = max((_ausgerichtet(t.ort) + t.groesse for t in p.teile if t.groesse), default=0)
    if len(p.verzeichnisse) > 4:
        ort, laenge = p.verzeichnisse[4]
        if ort and laenge and ort + laenge <= len(daten):
            ende = max(ende, ort + laenge)
    return min(ende, len(daten))


def _rich(daten: bytes, pe: int) -> list[int]:
    """Der Rich-Kopf nennt die Werkzeuge, mit denen ein Programm gebaut ist."""
    ort = daten.find(b"Rich", 0x80, min(pe, 0x80 + 0x4000))
    if ort < 0 or ort + 8 > len(daten):
        return []
    schluessel = struct.unpack_from("<I", daten, ort + 4)[0]
    werte: list[int] = []
    for i in range(ort - 4, 0x80 - 4, -4):
        wert = struct.unpack_from("<I", daten, i)[0] ^ schluessel
        if wert == 0x536E6144:  # "DanS"
            werte.reverse()
            return werte[3:] if len(werte) >= 3 else []
        werte.append(wert)
    return []


def _importe(p: Windows, daten: bytes) -> None:
    if len(p.verzeichnisse) < 2 or not p.verzeichnisse[1][0]:
        return
    ort = ort_im_bild(p, daten, p.verzeichnisse[1][0])
    if ort is None:
        return
    schritt, form, merk = (8, "<Q", 1 << 63) if p.bits == 64 else (4, "<I", 1 << 31)
    gesamt = 0
    for i in range(MAX_BIBLIOTHEKEN):
        try:
            namen, _, _, name_ort, tafel = _zahl(daten, "<IIIII", ort + 20 * i)
        except ValueError:
            return
        if not name_ort and not tafel and not namen:
            return
        stelle = ort_im_bild(p, daten, name_ort)
        bibliothek = _text(daten, stelle) if stelle is not None else b""
        if not _druckbar(bibliothek):
            continue
        liste = p.importe.setdefault(bibliothek.decode("ascii"), [])
        feld = ort_im_bild(p, daten, namen) if namen else None
        if feld is None:
            feld = ort_im_bild(p, daten, tafel)
        while feld is not None and gesamt < MAX_NAMEN:
            try:
                wert = _zahl(daten, form, feld)[0]
            except ValueError:
                break
            if not wert:
                break
            feld += schritt
            gesamt += 1
            if wert & merk:
                nummer = wert & 0xFFFF
                name_text = bibliothek.decode("ascii")
                tafel_namen = TAFELN.get(name_text.lower())
                liste.append(f"{name_text}:ordinal{nummer}" if tafel_namen is None
                             else tafel_namen.get(nummer, f"ord{nummer}"))
                continue
            stelle = ort_im_bild(p, daten, wert & 0x7FFFFFFF)
            name = _text(daten, stelle + 2) if stelle is not None else b""
            if _druckbar(name):
                liste.append(name.decode("ascii"))
            elif stelle is None:
                break


def _exporte(p: Windows, daten: bytes) -> None:
    if not p.verzeichnisse or not p.verzeichnisse[0][0]:
        return
    ort = ort_im_bild(p, daten, p.verzeichnisse[0][0])
    if ort is None:
        return
    try:
        basis, zahl, benannt, adressen, namen, nummern = _zahl(daten, "<IIIIII", ort + 16)
        n, o, a = (ort_im_bild(p, daten, x) for x in (namen, nummern, adressen))
        gesehen = set()
        for i in range(min(benannt, MAX_NAMEN)):
            if n is None or o is None:
                break
            stelle = ort_im_bild(p, daten, _zahl(daten, "<I", n + 4 * i)[0])
            gesehen.add(_zahl(daten, "<H", o + 2 * i)[0])
            name = _text(daten, stelle) if stelle is not None else b""
            if name:
                p.exporte.append(name.decode("ascii", "replace"))
        for i in range(min(zahl, MAX_NAMEN)):
            if a is not None and i not in gesehen and _zahl(daten, "<I", a + 4 * i)[0]:
                p.exporte.append(f"ordinal{i + basis}")
    except ValueError:
        return


def _verschiebbar(p: Windows, daten: bytes) -> bool:
    if len(p.verzeichnisse) < 6 or not p.verzeichnisse[5][0]:
        return False
    ort = ort_im_bild(p, daten, p.verzeichnisse[5][0])
    try:
        return ort is not None and _zahl(daten, "<II", ort)[1] >= 8
    except ValueError:
        return False


# --- Linux -------------------------------------------------------------------

@dataclass
class Linux(Programm):
    maschine: int = 0
    typ: int = 0  # 2 = Programm, 3 = verschiebbar oder Bibliothek
    ladeteile: list[tuple[int, int, int, int, int]] = field(default_factory=list)
    ohne_namen: bool = False  # "stripped": Alle Namen sind entfernt
    fest: bool = True  # bringt alles selbst mit


def linux(daten: bytes) -> Linux | None:
    """Liest ein ELF-Programm."""
    if daten[:4] != b"\x7fELF" or len(daten) < 52:
        return None
    breit, e = daten[4] == 2, ">" if daten[5] == 2 else "<"
    try:
        if breit:
            typ, maschine, _, start, ph, sh, _, _, phg, phn, shg, shn, shs = _zahl(
                daten, e + "HHIQQQIHHHHHH", 16)
        else:
            typ, maschine, _, start, ph, sh, _, _, phg, phn, shg, shn, shs = _zahl(
                daten, e + "HHIIIIIHHHHHH", 16)
    except ValueError:
        return None
    p = Linux("elf", bits=64 if breit else 32, startadresse=start, maschine=maschine, typ=typ)
    for i in range(min(phn, 256)):
        try:
            if breit:
                art, rechte, ort, va, _, groesse, _, _ = _zahl(daten, e + "IIQQQQQQ", ph + phg * i)
            else:
                art, ort, va, _, groesse, _, rechte, _ = _zahl(daten, e + "IIIIIIII", ph + phg * i)
        except ValueError:
            break
        p.ladeteile.append((art, rechte, ort, va, groesse))
        if art == 3 or art == 2:
            p.fest = False
        if art == 1 and va <= start < va + groesse:
            p.start = ort + start - va
    if p.start is not None and p.start >= len(daten):
        p.start = None
    roh = []
    for i in range(min(shn, 4096)):
        try:
            if breit:
                werte = _zahl(daten, e + "IIQQQQIIQQ", sh + shg * i)
            else:
                werte = _zahl(daten, e + "IIIIIIIIII", sh + shg * i)
        except ValueError:
            break
        roh.append(werte)
    namen = roh[shs][4] if shs < len(roh) else -1
    symbole = False
    for name, art, merkmale, va, ort, groesse, *_ in roh:
        symbole |= art == 2
        flagge = (0x20000000 if merkmale & 4 else 0) | (0x80000000 if merkmale & 1 else 0)
        p.teile.append(Teil(_text(daten, namen + name, 64) if namen >= 0 else b"", groesse, va,
                            0 if art == 8 else groesse, ort, flagge))
    p.ohne_namen = not symbole
    ende = max([ort + groesse for _, _, ort, _, groesse in p.ladeteile]
               + [t.ort + t.groesse for t in p.teile] + [sh + shg * shn], default=0)
    p.zusatz = min(ende, len(daten))
    return p


# --- macOS -------------------------------------------------------------------

def macos(daten: bytes) -> list[Programm]:
    """Liest Mach-O. In einer "fetten" Datei stecken mehrere Programme."""
    if daten[:4] == b"\xca\xfe\xba\xbe":
        fertig = []
        for i in range(min(int.from_bytes(daten[4:8], "big"), 16)):
            try:
                _, _, ort, groesse, _ = _zahl(daten, ">IIIII", 8 + 20 * i)
            except ValueError:
                break
            if daten[ort:ort + 4] == daten[:4]:  # eine "fette" Datei in sich selbst
                continue
            for p in macos(daten[ort:ort + groesse]):
                if p.start is not None:
                    p.start += ort
                for t in p.teile:
                    t.ort += ort
                fertig.append(p)
        return fertig
    e = ">" if daten[:3] == b"\xfe\xed\xfa" else "<"
    breit = b"\xcf" in (daten[0:1], daten[3:4])
    try:
        _, _, _, _, befehle, _, _ = _zahl(daten, e + "IIIIIII", 0)
    except ValueError:
        return []
    p = Programm("macho", bits=64 if breit else 32)
    ort, start = 32 if breit else 28, None
    grenzen: list[tuple[int, int, int]] = []
    for _ in range(min(befehle, 1024)):
        try:
            art, laenge = _zahl(daten, e + "II", ort)
            if art in (1, 0x19):
                kopf = e + ("16sQQQQIIII" if breit else "16sIIIIIIII")
                _, va, _, fo, fg, _, _, zahl, _ = _zahl(daten, kopf, ort + 8)
                grenzen.append((va, fo, fg))
                stelle = ort + 8 + struct.calcsize(kopf)
                feld = e + ("16s16sQQIIIIIIII" if breit else "16s16sIIIIIIIII")
                for _ in range(min(zahl, 256)):
                    w = _zahl(daten, feld, stelle)
                    stelle += struct.calcsize(feld)
                    roh = bytes(w[0])
                    p.teile.append(Teil(roh.rstrip(b"\0"), w[3], w[2], w[3], w[4],
                                        0x20000000 if w[8] & 0x80000400 else 0))
            elif art == 0x80000028:  # LC_MAIN: Stelle in der Datei
                start = _zahl(daten, e + "Q", ort + 8)[0]
                p.start = start
            elif art in (5, 4) and p.start is None:
                p.startadresse = _startwert(daten, e, ort, breit)
            elif art in (0xC, 0x18 | 0x80000000):
                bezug = _zahl(daten, e + "I", ort + 8)[0]
                name = _text(daten, ort + bezug).decode("ascii", "replace")
                p.importe.setdefault(name, [])
        except ValueError:
            break
        if laenge < 8:
            break
        ort += laenge
    if p.start is None and p.startadresse:
        for va, fo, fg in grenzen:
            if va <= p.startadresse < va + fg:
                p.start = fo + p.startadresse - va
    p.zusatz = len(daten)
    return [p]


def _startwert(daten: bytes, e: str, ort: int, breit: bool) -> int:
    """Der Zeiger auf den ersten Befehl in den alten Startangaben."""
    art = _zahl(daten, e + "I", ort + 8)[0]
    if breit:
        return _zahl(daten, e + "Q", ort + 16 + 16 * 8)[0] if art == 4 else 0
    return _zahl(daten, e + "I", ort + 16 + 10 * 4)[0] if art == 1 else 0

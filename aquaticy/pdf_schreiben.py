"""Schreibt PDF-Dateien aus Markdown -- ohne Browser und ohne fremdes Paket (20.3.0).

Laeuft auch auf Vercel, wo es kein Chromium gibt. Die Schriften liegen bei (``schriften/``); in jede
PDF kommen nur die Zeichen, die darin vorkommen. Der Text bleibt Text: Man kann ihn markieren,
suchen und wieder einlesen.

Nicht moeglich sind Schriften, die beim Schreiben ihre Form aendern oder hier fehlen (Arabisch,
Hindi, Chinesisch). Dann sagt ``pdf_aus``, dass Word das kann. Einzelne fremde Zeichen werden zu
einem Kaestchen, Emojis fallen weg -- beides nennt es, statt es still zu tun.
"""

from __future__ import annotations

import struct
import unicodedata
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from aquaticy.bloecke import Block, Lauf, erster_titel, zerlegen

ORDNER = Path(__file__).with_name("schriften")
#: DIN A4 in Punkt (1/72 Zoll).
BREITE, HOEHE = 595.28, 841.89
RAND, UNTEN = 62.0, 64.0
MAX_SEITEN = 1000

GROESSE, ZEILE = 11.0, 1.42
TITEL = {1: 20.0, 2: 15.5, 3: 13.0, 4: 11.5}
EINZUG = 17.0
CODE = 9.0

#: Zeichen aus Antworten, fuer die es ein gleichwertiges in der Schrift gibt.
ERSATZ = {"✅": "✔", "❌": "✘", "❎": "✘", "⭐": "★", "🌟": "★", "🔴": "●", "🟢": "●", "🟡": "●",
          "🔵": "●", "⚫": "●", "⚪": "○", "➡": "→", "⬅": "←", "⬆": "↑", "⬇": "↓", "❗": "!",
          "❓": "?", "\u2011": "-", "\u00a0": " ", "\u202f": " ", "\u2009": " ", "\u2007": " "}
#: Unsichtbar und ohne Bedeutung fuer das gedruckte Bild.
_WEG = frozenset("\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\ufe0e\ufe0f\ufeff\u2028\u2029")


class PdfFehler(ValueError):
    """Aus diesem Text laesst sich keine PDF machen -- mit einem Satz, warum (deutsch, englisch)."""

    def __init__(self, text: str, en: str = "") -> None:
        super().__init__(text)
        self.en = en or text


# -- Schriften ------------------------------------------------------------------------------------

class Schrift:
    """Eine TrueType-Datei: Welches Zeichen steckt wo, wie breit ist es, und ein Auszug davon."""

    def __init__(self, datei: str) -> None:
        self.name = datei.removesuffix(".ttf")
        daten = (ORDNER / datei).read_bytes()
        self._tabellen: dict[str, bytes] = {}
        for nr in range(struct.unpack_from(">H", daten, 4)[0]):
            marke, _, von, laenge = struct.unpack_from(">4sLLL", daten, 12 + 16 * nr)
            self._tabellen[marke.decode("ascii")] = daten[von:von + laenge]
        kopf, waagrecht = self._tabellen["head"], self._tabellen["hhea"]
        self.em = struct.unpack_from(">H", kopf, 18)[0]
        self.kasten = [self._tausend(w) for w in struct.unpack_from(">4h", kopf, 36)]
        self.oben, self.unten = (self._tausend(w)
                                 for w in struct.unpack_from(">hh", waagrecht, 4))
        self.anzahl = struct.unpack_from(">H", self._tabellen["maxp"], 4)[0]
        self._breiten = struct.unpack_from(">H", waagrecht, 34)[0]
        self._loca = struct.unpack(
            f">{self.anzahl + 1}{'L' if struct.unpack_from('>h', kopf, 50)[0] else 'H'}",
            self._tabellen["loca"][:(self.anzahl + 1) * (4 if struct.unpack_from(
                ">h", kopf, 50)[0] else 2)])
        if not struct.unpack_from(">h", kopf, 50)[0]:
            self._loca = tuple(w * 2 for w in self._loca)
        self.zeichen = self._zeichen_lesen()

    def _tausend(self, wert: int) -> int:
        return round(wert * 1000 / self.em)

    def _zeichen_lesen(self) -> dict[int, int]:
        """Die Tabelle ``cmap``: Zeichen -> Nummer des Bildes."""
        cmap = self._tabellen["cmap"]
        gefunden: dict[int, int] = {}
        for nr in range(struct.unpack_from(">H", cmap, 2)[0]):
            von = struct.unpack_from(">HHL", cmap, 4 + 8 * nr)[2]
            art = struct.unpack_from(">H", cmap, von)[0]
            if art == 4:
                doppelt = struct.unpack_from(">H", cmap, von + 6)[0]
                stelle = von + 14
                enden = struct.unpack_from(f">{doppelt // 2}H", cmap, stelle)
                stelle += doppelt + 2
                anfaenge = struct.unpack_from(f">{doppelt // 2}H", cmap, stelle)
                versatz = struct.unpack_from(f">{doppelt // 2}h", cmap, stelle + doppelt)
                zeiger = stelle + 2 * doppelt
                for i, (a, e, v) in enumerate(zip(anfaenge, enden, versatz, strict=True)):
                    weg = struct.unpack_from(">H", cmap, zeiger + 2 * i)[0]
                    for z in range(a, min(e, 0xFFFE) + 1):
                        if weg:
                            wo = zeiger + 2 * i + weg + 2 * (z - a)
                            bild = struct.unpack_from(">H", cmap, wo)[0]
                            bild = (bild + v) & 0xFFFF if bild else 0
                        else:
                            bild = (z + v) & 0xFFFF
                        if bild:
                            gefunden.setdefault(z, bild)
            elif art == 12:
                for i in range(struct.unpack_from(">L", cmap, von + 12)[0]):
                    a, e, bild = struct.unpack_from(">LLL", cmap, von + 16 + 12 * i)
                    for z in range(a, e + 1):
                        gefunden.setdefault(z, bild + z - a)
        return gefunden

    def _mass(self, bild: int) -> tuple[int, int]:
        """Breite und linker Rand eines Bildes, wie sie in der Datei stehen."""
        hmtx = self._tabellen["hmtx"]
        if bild < self._breiten:
            breite, links = struct.unpack_from(">Hh", hmtx, 4 * bild)
        else:
            breite = struct.unpack_from(">H", hmtx, 4 * (self._breiten - 1))[0]
            links = struct.unpack_from(">h", hmtx, 4 * self._breiten
                                       + 2 * (bild - self._breiten))[0]
        return int(breite), int(links)

    def breite(self, bild: int) -> int:
        """In Tausendstel der Schriftgroesse."""
        return self._tausend(self._mass(bild)[0])

    def _bild(self, nr: int) -> bytes:
        return self._tabellen["glyf"][self._loca[nr]:self._loca[nr + 1]]

    def auszug(self, bilder: Iterable[int]) -> bytes:
        """Eine Schriftdatei nur mit diesen Bildern. Ihre Nummern bleiben gleich."""
        noetig, offen = {0}, [b for b in bilder if 0 < b < self.anzahl]
        while offen:
            nr = offen.pop()
            if nr in noetig:
                continue
            noetig.add(nr)
            daten = self._bild(nr)
            if len(daten) >= 10 and struct.unpack_from(">h", daten)[0] < 0:
                stelle, mehr = 10, True  # Zusammengesetzt, etwa ä aus a und den Punkten.
                while mehr:
                    schalter, teil = struct.unpack_from(">HH", daten, stelle)
                    offen.append(teil)
                    stelle += (8 if schalter & 1 else 6) + (
                        2 if schalter & 8 else 4 if schalter & 0x40 else 8 if schalter & 0x80
                        else 0)
                    mehr = bool(schalter & 0x20)
        anzahl = max(noetig) + 1
        glyf, loca, hmtx = bytearray(), [], bytearray()
        for nr in range(anzahl):
            loca.append(len(glyf))
            if nr in noetig:
                glyf += self._bild(nr)
                glyf += bytes(-len(glyf) % 4)
            hmtx += struct.pack(">Hh", *(self._mass(nr) if nr in noetig else (0, 0)))
        loca.append(len(glyf))
        kopf = bytearray(self._tabellen["head"])
        struct.pack_into(">L", kopf, 8, 0)
        struct.pack_into(">h", kopf, 50, 1)
        waagrecht = bytearray(self._tabellen["hhea"])
        struct.pack_into(">H", waagrecht, 34, anzahl)
        hoechstens = bytearray(self._tabellen["maxp"])
        struct.pack_into(">H", hoechstens, 4, anzahl)
        return _ttf({"glyf": bytes(glyf), "head": bytes(kopf), "hhea": bytes(waagrecht),
                     "hmtx": bytes(hmtx), "loca": struct.pack(f">{anzahl + 1}L", *loca),
                     "maxp": bytes(hoechstens)})


def _summe(daten: bytes) -> int:
    daten += bytes(-len(daten) % 4)
    return sum(struct.unpack(f">{len(daten) // 4}L", daten)) & 0xFFFFFFFF


def _ttf(tabellen: dict[str, bytes]) -> bytes:
    anzahl = len(tabellen)
    potenz = anzahl.bit_length() - 1
    kopf = struct.pack(">LHHHH", 0x00010000, anzahl, 16 << potenz, potenz,
                       16 * anzahl - (16 << potenz))
    stelle, verzeichnis, inhalt, head = 12 + 16 * anzahl, b"", b"", 0
    for name, daten in sorted(tabellen.items()):
        if name == "head":
            head = stelle + len(inhalt)
        verzeichnis += struct.pack(">4sLLL", name.encode("ascii"), _summe(daten),
                                   stelle + len(inhalt), len(daten))
        inhalt += daten + bytes(-len(daten) % 4)
    alles = bytearray(kopf + verzeichnis + inhalt)
    struct.pack_into(">L", alles, head + 8, (0xB1B0AFBA - _summe(bytes(alles))) & 0xFFFFFFFF)
    return bytes(alles)


@lru_cache(maxsize=8)
def schrift(name: str) -> Schrift:
    return Schrift(name + ".ttf")


@lru_cache(maxsize=20_000)
def _wo(name: str, zeichen: str) -> str:
    """Welche Schrift kennt das Zeichen? Leer: keine."""
    return next((s for s in (name, "text", "zeichen") if ord(zeichen) in schrift(s).zeichen), "")


def _schrift_fuer(lauf: Lauf) -> str:
    if lauf.code:
        return "code"
    return {(False, False): "text", (True, False): "text-fett", (False, True): "text-kursiv",
            (True, True): "text-fettkursiv"}[(lauf.fett, lauf.kursiv)]


# -- Text messen und umbrechen --------------------------------------------------------------------

@dataclass(frozen=True)
class Art:
    """Schrift, Groesse und Farbe eines Stuecks."""

    schrift: str
    groesse: float
    farbe: str = "0.13 g"
    link: str = ""
    durch: bool = False


@dataclass
class Stueck:
    text: str
    art: Art
    breite: float


Zeile = list[Stueck]


class Setzer:
    """Misst Text und merkt sich, welche Zeichen und Bilder die Datei braucht."""

    def __init__(self) -> None:
        #: Schrift -> {Bild: Zeichen}
        self.benutzt: dict[str, dict[int, str]] = {}
        self.fehlend: dict[str, None] = {}
        #: Buchstaben insgesamt und die, die keine Schrift hier kennt.
        self.buchstaben = [0, 0]
        self._gemerkt: dict[tuple[str, str], tuple[str, int, int]] = {}

    def bild(self, name: str, zeichen: str) -> tuple[str, int, int]:
        """Schrift, Nummer und Breite eines Zeichens -- notfalls aus der Zeichen-Schrift."""
        gefunden = self._gemerkt.get((name, zeichen))
        if gefunden is None:
            steht = zeichen
            wo = _wo(name, zeichen)
            if not wo:
                self.fehlend.setdefault(zeichen)
                steht, wo = "□", "text"
            nr = schrift(wo).zeichen[ord(steht)]
            gefunden = self._gemerkt[name, zeichen] = (wo, nr, schrift(wo).breite(nr))
            self.benutzt.setdefault(wo, {}).setdefault(nr, steht)
        return gefunden

    def saubern(self, text: str) -> str:
        """Zeichen zusammensetzen (NFC), Gleichwertiges ersetzen, Unsichtbares weglassen."""
        fertig = []
        for z in unicodedata.normalize("NFC", text):
            z = ERSATZ.get(z, z)
            if z in _WEG or not (z == "\n" or z.isprintable() or z.isspace()):
                continue
            if z.isalpha():
                self.buchstaben[0] += 1
                self.buchstaben[1] += not _wo("text", z)
            elif ord(z) >= 0x1F000 and not _wo("text", z):
                self.fehlend.setdefault(z)
                continue
            fertig.append(z)
        return "".join(fertig)

    def breite(self, text: str, art: Art) -> float:
        return sum(self.bild(art.schrift, z)[2] for z in text) * art.groesse / 1000

    def umbrechen(self, stuecke: list[tuple[str, Art]], platz: float) -> list[Zeile]:
        """Verteilt Text auf Zeilen. Ein Zeilenumbruch im Text bleibt einer."""
        zeilen: list[Zeile] = [[]]
        belegt = 0.0
        wort: Zeile = []
        leer: Stueck | None = None

        def ablegen() -> None:
            nonlocal belegt, wort, leer
            if not wort:
                return
            laenge = sum(s.breite for s in wort)
            luecke = leer.breite if leer and zeilen[-1] else 0.0
            if zeilen[-1] and belegt + luecke + laenge > platz:
                zeilen.append([])
                belegt = 0.0
            elif leer and zeilen[-1]:
                zeilen[-1].append(leer)
                belegt += luecke
            for s in wort:
                if belegt + s.breite <= platz + 0.01:
                    zeilen[-1].append(s)
                    belegt += s.breite
                    continue
                for zeichen in s.text:  # laenger als eine Zeile (Adresse, Kennung)
                    b = self.breite(zeichen, s.art)
                    if belegt + b > platz and zeilen[-1]:
                        zeilen.append([])
                        belegt = 0.0
                    if zeilen[-1] and zeilen[-1][-1].art == s.art and belegt:
                        zeilen[-1][-1].text += zeichen
                        zeilen[-1][-1].breite += b
                    else:
                        zeilen[-1].append(Stueck(zeichen, s.art, b))
                    belegt += b
            wort, leer = [], None

        for text, art in stuecke:
            anfang = 0
            for stelle, zeichen in enumerate(text + " "):
                if stelle < len(text) and not zeichen.isspace():
                    continue
                if stelle > anfang:
                    teil = text[anfang:stelle]
                    wort.append(Stueck(teil, art, self.breite(teil, art)))
                anfang = stelle + 1
                if stelle == len(text):
                    break
                ablegen()
                if zeichen == "\n":
                    zeilen.append([])
                    belegt, leer = 0.0, None
                elif leer is None:
                    leer = Stueck(" ", art, self.breite(" ", art))
        ablegen()
        return zeilen


# -- Seiten ---------------------------------------------------------------------------------------

class _Seiten:
    """Setzt Bausteine untereinander und bricht Seiten um."""

    def __init__(self) -> None:
        self.setzer = Setzer()
        self.seiten: list[list[str]] = []
        self.links: list[list[tuple[float, float, float, float, str]]] = []
        self.y = 0.0
        self.neue_seite()

    def neue_seite(self) -> None:
        if len(self.seiten) >= MAX_SEITEN:
            raise PdfFehler(f"Das Dokument ist zu lang (mehr als {MAX_SEITEN} Seiten).",
                            f"The document is too long (more than {MAX_SEITEN} pages).")
        self.seiten.append([])
        self.links.append([])
        self.y = HOEHE - RAND

    @property
    def oben(self) -> bool:
        return self.y >= HOEHE - RAND - 0.01

    def platz(self, hoehe: float) -> None:
        if self.y - hoehe < UNTEN and not self.oben:
            self.neue_seite()

    def abstand(self, hoehe: float) -> None:
        if not self.oben:
            self.y -= hoehe

    def flaeche(self, x: float, y: float, b: float, h: float, grau: float) -> None:
        self.seiten[-1].append(f"{grau:.2f} g {x:.2f} {y:.2f} {b:.2f} {h:.2f} re f")

    def strich(self, x1: float, y1: float, x2: float, y2: float, grau: float = 0.75,
               dicke: float = 0.6) -> None:
        self.seiten[-1].append(f"{grau:.2f} G {dicke:.2f} w {x1:.2f} {y1:.2f} m "
                               f"{x2:.2f} {y2:.2f} l S")

    def zeile(self, stuecke: Zeile, x: float, grund: float) -> None:
        """Schreibt eine Zeile; *grund* ist die Linie, auf der die Buchstaben stehen."""
        for s in stuecke:
            anfang = x
            teil: tuple[str, list[str]] = ("", [])
            stelle = x
            for zeichen in s.text:
                name, nr, breite = self.setzer.bild(s.art.schrift, zeichen)
                if name != teil[0]:
                    self._text(teil, s.art, stelle, grund)
                    teil, stelle = (name, []), x
                teil[1].append(f"{nr:04X}")
                x += breite * s.art.groesse / 1000
            self._text(teil, s.art, stelle, grund)
            if s.art.durch and x > anfang:
                hoch = grund + s.art.groesse * 0.28
                self.strich(anfang, hoch, x, hoch, 0.3)
            if s.art.link and x > anfang:
                self._verweis(anfang, grund - 2, x, grund + s.art.groesse * 0.85, s.art.link)

    def _verweis(self, a: float, b: float, c: float, d: float, ziel: str) -> None:
        """Eine Klickflaeche je Zeile, nicht eine je Wort: Sonst liest ein Vorlese-Programm den
        Link mehrmals vor."""
        alle = self.links[-1]
        if alle and alle[-1][4] == ziel and alle[-1][1] == b and abs(alle[-1][2] - a) < 0.01:
            a, _, _, hoch, _ = alle.pop()
            d = max(d, hoch)
        alle.append((a, b, c, d, ziel))

    def _text(self, teil: tuple[str, list[str]], art: Art, x: float, y: float) -> None:
        if teil[1]:
            self.seiten[-1].append(f"BT {art.farbe} /{teil[0]} {art.groesse:g} Tf "
                                   f"{x:.2f} {y:.2f} Td <{''.join(teil[1])}> Tj ET")

    # -- Bausteine --------------------------------------------------------------------------------

    def _stuecke(self, laeufe: list[Lauf], groesse: float, *, fett: bool = False,
                 farbe: str = "0.13 g") -> list[tuple[str, Art]]:
        return [(self.setzer.saubern(lauf.text),
                 Art("text-fettkursiv" if fett and lauf.kursiv else "text-fett" if fett
                     and not lauf.code else _schrift_fuer(lauf),
                     groesse * (0.92 if lauf.code else 1),
                     "0.05 0.33 0.68 rg" if lauf.link else farbe, lauf.link, lauf.durch))
                for lauf in laeufe]

    def absatz(self, laeufe: list[Lauf], groesse: float, x: float, breite: float, *,
               fett: bool = False, farbe: str = "0.13 g", zusammen: int = 1) -> None:
        hoehe = groesse * ZEILE
        zeilen = self.setzer.umbrechen(self._stuecke(laeufe, groesse, fett=fett, farbe=farbe),
                                       breite)
        self.platz(hoehe * min(zusammen, len(zeilen)))
        for zeile in zeilen:
            self.platz(hoehe)
            self.zeile(zeile, x, self.y - groesse * 0.95)
            self.y -= hoehe

    def titel(self, block: Block) -> None:
        groesse = TITEL[block.tiefe]
        self.abstand(groesse * (0.9 if block.tiefe > 1 else 1.0))
        # Eine Ueberschrift steht nie allein unten auf der Seite.
        self.platz(groesse * ZEILE + 3 * GROESSE * ZEILE)
        self.absatz(block.laeufe, groesse, RAND, BREITE - 2 * RAND, fett=True, farbe="0 g")
        self.y -= groesse * 0.28

    def punkt(self, block: Block) -> None:
        x = RAND + EINZUG * block.tiefe
        nummer = block.marke != "•"
        innen = x + (EINZUG + 5 if nummer else EINZUG - 3)
        art = Art("text", GROESSE)
        breite = self.setzer.breite(block.marke, art)
        self.platz(GROESSE * ZEILE)
        grund = self.y - GROESSE * 0.95
        self.zeile([Stueck(block.marke, art, breite)],
                   max(x, innen - 6 - breite) if nummer else x + 2, grund)
        if block.laeufe:
            self.absatz(block.laeufe, GROESSE, innen, BREITE - RAND - innen)
        else:
            self.y -= GROESSE * ZEILE

    def code(self, block: Block) -> None:
        x = RAND + EINZUG * block.tiefe
        breite = BREITE - RAND - x
        art, hoehe = Art("code", CODE, "0.16 g"), CODE * 1.36
        zeilen: list[Zeile] = []
        for roh in self.setzer.saubern(block.text).split("\n"):
            zeilen.extend(self._code_zeile(roh, art, breite - 16))
        nr = 0
        while nr < len(zeilen):
            self.platz(3 * hoehe + 12)
            passen = max(1, int((self.y - UNTEN - 12) / hoehe))
            teil = zeilen[nr:nr + passen]
            self.flaeche(x, self.y - len(teil) * hoehe - 11, breite, len(teil) * hoehe + 11, 0.955)
            self.y -= 6
            for zeile in teil:
                self.zeile(zeile, x + 8, self.y - CODE)
                self.y -= hoehe
            self.y -= 5
            nr += passen

    def _code_zeile(self, text: str, art: Art, platz: float) -> list[Zeile]:
        """Code bricht nur um, wenn er nicht passt -- die Einrueckung bleibt stehen."""
        zeilen: list[Zeile] = [[]]
        belegt, offen = 0.0, ""
        for zeichen in text:
            b = self.setzer.bild(art.schrift, zeichen)[2] * art.groesse / 1000
            if belegt + b > platz and offen:
                zeilen[-1] = [Stueck(offen, art, belegt)]
                zeilen.append([])
                belegt, offen = 0.0, ""
            offen += zeichen
            belegt += b
        zeilen[-1] = [Stueck(offen, art, belegt)] if offen.strip() else []
        return zeilen

    def zitat(self, block: Block) -> None:
        seite, von = len(self.seiten), self.y
        self.absatz(block.laeufe, GROESSE, RAND + 14, BREITE - 2 * RAND - 14, farbe="0.35 g")
        # Der Balken am Rand -- auch ueber einen Seitenwechsel hinweg.
        for nr in range(seite, len(self.seiten) + 1):
            oben = von if nr == seite else HOEHE - RAND
            ende = self.y if nr == len(self.seiten) else UNTEN
            self.seiten[nr - 1].append(f"0.80 g {RAND + 2:.2f} {ende + 2:.2f} 2.50 "
                                       f"{max(0.0, oben - ende - 2):.2f} re f")

    def tabelle(self, block: Block) -> None:
        spalten = len(block.lage)
        breite = BREITE - 2 * RAND
        groesse = 9.5 if spalten <= 6 else 8.0 if spalten <= 10 else 6.5
        innen = 5.0 if spalten <= 10 else 2.5
        zellen = [[self._stuecke(z, groesse, fett=nr == 0) for z in zeile]
                  for nr, zeile in enumerate(block.zeilen)]
        weiten = self._weiten(zellen, spalten, breite, innen)
        hoehe = groesse * 1.34
        gesetzt = [[self.setzer.umbrechen(z, w - 2 * innen) for z, w in
                    zip(zeile, weiten, strict=True)] for zeile in zellen]
        kopf = gesetzt[0]
        kopf_hoch = max(len(z) for z in kopf) * hoehe + 7
        self.platz(kopf_hoch + 2 * hoehe + 7)
        self._reihe(kopf, weiten, block.lage, groesse, innen, hoehe, grau=True)
        for reihe in gesetzt[1:]:
            offen = [list(z) for z in reihe]
            while any(offen):
                hoch = max(len(z) for z in offen)
                passen = int((self.y - UNTEN - 7) / hoehe)
                ganz = int((HOEHE - RAND - UNTEN - 7 - kopf_hoch) / hoehe)
                if passen < min(hoch, ganz) and (hoch <= ganz or passen < 1):
                    # Passt die Reihe auf eine neue Seite, dann dort -- mit Kopf.
                    self.neue_seite()
                    self._reihe(kopf, weiten, block.lage, groesse, innen, hoehe, grau=True)
                    passen = int((self.y - UNTEN - 7) / hoehe)
                jetzt = [z[:max(1, passen)] for z in offen]
                offen = [z[max(1, passen):] for z in offen]
                self._reihe(jetzt, weiten, block.lage, groesse, innen, hoehe)
                if not any(offen):
                    break

    def _weiten(self, zellen: list[list[list[tuple[str, Art]]]], spalten: int, breite: float,
                innen: float) -> list[float]:
        """Wie breit wird jede Spalte? Erst was sie braucht, dann was uebrig ist."""
        klein, gross = [0.0] * spalten, [0.0] * spalten
        for reihe in zellen[:300]:
            for nr, zelle in enumerate(reihe):
                worte = [self.setzer.breite(wort, art) for text, art in zelle
                         for wort in text.split()]
                ganz = [sum(s.breite for s in z)
                        for z in self.setzer.umbrechen(zelle, 100_000.0)]
                klein[nr] = max(klein[nr], *worte, 0.0) if worte else klein[nr]
                gross[nr] = max(gross[nr], *ganz, 0.0) if ganz else gross[nr]
        rand = 2 * innen + 0.5
        klein = [min(k, breite / 3) + rand for k in klein]
        gross = [g + rand for g in gross]
        if sum(gross) <= breite:
            return gross
        if sum(klein) >= breite:
            return [k * breite / sum(klein) for k in klein]
        uebrig, wunsch = breite - sum(klein), [g - k for g, k in zip(gross, klein, strict=True)]
        summe = sum(max(0.0, w) for w in wunsch) or 1.0
        return [k + uebrig * max(0.0, w) / summe for k, w in zip(klein, wunsch, strict=True)]

    def _reihe(self, reihe: list[list[Zeile]], weiten: list[float], lage: str, groesse: float,
               innen: float, hoehe: float, *, grau: bool = False) -> None:
        hoch = max(1, *(len(z) for z in reihe)) * hoehe + 7
        if grau:
            self.flaeche(RAND, self.y - hoch, sum(weiten), hoch, 0.93)
        x = RAND
        for zelle, weite, wie in zip(reihe, weiten, lage, strict=True):
            for nr, zeile in enumerate(zelle):
                laenge = sum(s.breite for s in zeile)
                versatz = {"r": weite - innen - laenge, "m": (weite - laenge) / 2}.get(wie, innen)
                self.zeile(zeile, x + max(innen, versatz),
                           self.y - 3.5 - groesse * 0.95 - nr * hoehe)
            x += weite
        self.strich(RAND, self.y - hoch, RAND + sum(weiten), self.y - hoch,
                    0.6 if grau else 0.82)
        self.y -= hoch

    def setzen(self, bloecke: list[Block]) -> None:
        davor = ""
        for block in bloecke:
            if block.art == "titel":
                self.titel(block)
            elif block.art == "punkt":
                self.abstand(2 if davor == "punkt" else 0)
                self.punkt(block)
            elif block.art == "code":
                self.abstand(3)
                self.code(block)
                self.y -= 8
            elif block.art == "tabelle":
                self.abstand(4)
                self.tabelle(block)
                self.y -= 11
            elif block.art == "zitat":
                self.abstand(3)
                self.zitat(block)
                self.y -= 7
            elif block.art == "linie":
                self.abstand(6)
                self.platz(10)
                self.strich(RAND, self.y - 2, BREITE - RAND, self.y - 2, 0.7)
                self.y -= 10
            else:
                self.abstand(6 if davor == "punkt" else 0)
                self.absatz(block.laeufe, GROESSE, RAND, BREITE - 2 * RAND, zusammen=2)
                self.y -= 7
            davor = block.art

    def seitenzahlen(self) -> None:
        if len(self.seiten) < 2:
            return
        art = Art("text", 8.5, "0.45 g")
        for nr in range(len(self.seiten)):
            text = f"{nr + 1} / {len(self.seiten)}"
            breite = self.setzer.breite(text, art)
            merken, self.seiten = self.seiten, [self.seiten[nr]]
            verweise, self.links = self.links, [self.links[nr]]
            self.zeile([Stueck(text, art, breite)], (BREITE - breite) / 2, 34)
            self.seiten, self.links = merken, verweise


# -- Datei ----------------------------------------------------------------------------------------

class _Datei:
    """Sammelt die Objekte einer PDF und schreibt sie mit ihrem Verzeichnis."""

    def __init__(self) -> None:
        self.objekte: list[bytes] = []

    def dazu(self, inhalt: str | bytes = b"") -> int:
        self.objekte.append(inhalt.encode("latin-1") if isinstance(inhalt, str) else inhalt)
        return len(self.objekte)

    def strom(self, daten: bytes, mehr: str = "") -> int:
        klein = zlib.compress(daten, 9)
        return self.dazu(f"<< /Length {len(klein)} /Filter /FlateDecode{mehr} >>\nstream\n"
                         .encode("latin-1") + klein + b"\nendstream")

    def fertig(self, wurzel: int, info: int) -> bytes:
        alles = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        stellen = []
        for nr, objekt in enumerate(self.objekte, 1):
            stellen.append(len(alles))
            alles += f"{nr} 0 obj\n".encode("ascii") + objekt + b"\nendobj\n"
        tabelle = len(alles)
        alles += f"xref\n0 {len(self.objekte) + 1}\n0000000000 65535 f \n".encode("ascii")
        for stelle in stellen:
            alles += f"{stelle:010d} 00000 n \n".encode("ascii")
        alles += (f"trailer\n<< /Size {len(self.objekte) + 1} /Root {wurzel} 0 R /Info {info} "
                  f"0 R >>\nstartxref\n{tabelle}\n%%EOF\n").encode("ascii")
        return bytes(alles)


def _wort(text: str) -> str:
    """Ein Text in der PDF (Titel, Adresse) als UTF-16 -- so stoert kein Zeichen darin."""
    return "<FEFF" + text.encode("utf-16-be", "replace").hex().upper() + ">"


def _adresse(text: str) -> str:
    """Eine Internetadresse. Was nicht hineingehoert, steht als %-Zeichen darin."""
    from urllib.parse import quote

    sauber = quote(text, safe="%/:=&?~#+!$,;'@()*[]._-")
    return "(" + sauber.replace("\\", "%5C").replace("(", "\\(").replace(")", "\\)") + ")"


def _schriften(datei: _Datei, setzer: Setzer) -> str:
    eintraege = []
    for nr, (name, bilder) in enumerate(sorted(setzer.benutzt.items())):
        s = schrift(name)
        marke = "".join(chr(65 + (nr * 7 + i * 5) % 26) for i in range(6))
        voll = f"{marke}+Aquaticy-{name}"
        roh = s.auszug(bilder)
        inhalt = datei.strom(roh, f" /Length1 {len(roh)}")
        beschreibung = datei.dazu(
            f"<< /Type /FontDescriptor /FontName /{voll} /Flags {5 if name == 'code' else 4} "
            f"/FontBBox [{' '.join(map(str, s.kasten))}] /ItalicAngle "
            f"{-12 if 'kursiv' in name else 0} /Ascent {s.oben} /Descent {s.unten} "
            f"/CapHeight 716 /StemV {140 if 'fett' in name else 80} /FontFile2 {inhalt} 0 R >>")
        breiten = " ".join(f"{b} [{s.breite(b)}]" for b in sorted(bilder))
        kind = datei.dazu(
            f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{voll} /CIDSystemInfo << "
            f"/Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /FontDescriptor "
            f"{beschreibung} 0 R /DW 1000 /W [{breiten}] /CIDToGIDMap /Identity >>")
        paare = [f"<{b:04X}> <{z.encode('utf-16-be').hex().upper()}>"
                 for b, z in sorted(bilder.items())]
        teile = "\n".join(f"{len(paare[i:i + 100])} beginbfchar\n" + "\n".join(paare[i:i + 100])
                          + "\nendbfchar" for i in range(0, len(paare), 100))
        zurueck = datei.strom((
            "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CIDSystemInfo << "
            "/Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n/CMapName "
            "/Adobe-Identity-UCS def\n/CMapType 2 def\n1 begincodespacerange\n<0000> <FFFF>\n"
            f"endcodespacerange\n{teile}\nendcmap\nCMapName currentdict /CMap defineresource "
            "pop\nend\nend").encode("ascii"))
        ganz = datei.dazu(f"<< /Type /Font /Subtype /Type0 /BaseFont /{voll} /Encoding "
                          f"/Identity-H /DescendantFonts [{kind} 0 R] /ToUnicode {zurueck} 0 R >>")
        eintraege.append(f"/{name} {ganz} 0 R")
    return " ".join(eintraege)


def pdf_aus(text: str, titel: str = "", *, sprache: str = "de",
            jetzt: datetime | None = None) -> tuple[bytes, str]:
    """Macht aus Markdown eine PDF im Format A4. *titel*: wenn der Text keine Ueberschrift hat.

    Returns: die Datei und die Zeichen, die darin fehlen (als Kaestchen oder, bei Emojis, ganz).

    Raises:
        PdfFehler: kein Text, zu lang oder eine Schrift, die es hier nicht gibt.
    """
    bloecke = zerlegen(text)
    if not bloecke:
        raise PdfFehler("Ohne Text gibt es keine PDF.", "There is no text for a PDF.")
    seiten = _Seiten()
    seiten.setzen(bloecke)
    alle, fremd = seiten.setzer.buchstaben
    if fremd > 20 and fremd * 5 > alle:
        raise PdfFehler("Diese Schrift kann ich nicht als PDF schreiben. Als Word-Datei geht es.",
                        "I can't write this script as a PDF. As a Word file it works.")
    seiten.seitenzahlen()
    datei = _Datei()
    wurzel, baum = datei.dazu(), datei.dazu()
    schriften = _schriften(datei, seiten.setzer)
    blaetter = []
    for inhalt, verweise in zip(seiten.seiten, seiten.links, strict=True):
        strom = datei.strom("\n".join(inhalt).encode("ascii"))
        anker = [datei.dazu(f"<< /Type /Annot /Subtype /Link /Rect [{a:.2f} {b:.2f} {c:.2f} "
                            f"{d:.2f}] /Border [0 0 0] /A << /S /URI /URI {_adresse(ziel)} >> >>")
                 for a, b, c, d, ziel in verweise]
        blaetter.append(datei.dazu(
            f"<< /Type /Page /Parent {baum} 0 R /MediaBox [0 0 {BREITE} {HOEHE}] /Resources << "
            f"/Font << {schriften} >> >> /Contents {strom} 0 R"
            + (f" /Annots [{' '.join(f'{n} 0 R' for n in anker)}]" if anker else "") + " >>"))
    datei.objekte[baum - 1] = (f"<< /Type /Pages /Count {len(blaetter)} /Kids "
                               f"[{' '.join(f'{n} 0 R' for n in blaetter)}] >>").encode("ascii")
    datei.objekte[wurzel - 1] = (
        f"<< /Type /Catalog /Pages {baum} 0 R /Lang ({'en' if sprache == 'en' else 'de'}) "
        "/ViewerPreferences << /DisplayDocTitle true >> >>").encode("ascii")
    zeit = (jetzt or datetime.now().astimezone()).strftime("D:%Y%m%d%H%M%S%z")
    zone = f"{zeit[:-2]}'{zeit[-2:]}'" if len(zeit) > 16 else zeit
    name = " ".join((erster_titel(bloecke) or titel or (
        "Document" if sprache == "en" else "Dokument")).split())
    info = datei.dazu(f"<< /Title {_wort(name)} /Producer (Aquaticy) /CreationDate ({zone}) >>")
    return datei.fertig(wurzel, info), "".join(seiten.setzer.fehlend)

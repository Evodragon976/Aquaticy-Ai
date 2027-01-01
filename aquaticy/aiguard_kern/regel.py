"""Eine Regel ist ein Name, eine Bedingung und mehrere Muster ("0 und (1 oder 2) mehr als 3-mal").

Sie liest die Zeilen der ClamAV-Dateien ``.ndb`` (ein Muster) und ``.ldb`` (mehrere) und sagt,
ob eine Datei passt. Ausserdem nennt sie *Anker*: kurze feste Bytefolgen, von denen mindestens eine
in jeder passenden Datei steht. Erst wenn ein Anker auftaucht, wird die Regel ganz geprueft --
nur so lassen sich Hunderttausende Regeln in kurzer Zeit anwenden.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import product

from .muster import Muster, NichtLesbar, Sicht, Stelle, lesen, stelle, zaehlen

#: So viele Treffer zaehlt eine Regel hoechstens (bei "mehr als 200-mal").
MAX_TREFFER = 5000


@dataclass(frozen=True)
class Knoten:
    """``art``: ``blatt`` (ein Muster), ``und``, ``oder`` -- mit einer Bedingung an die Zahl."""

    art: str
    nummer: int = -1
    kinder: tuple[Knoten, ...] = ()
    vergleich: str = ""  # "", "=", "<", ">"
    zahl: int = 0
    verschieden: int = 0

    def blaetter(self) -> set[int]:
        if self.art == "blatt":
            return {self.nummer}
        return {n for kind in self.kinder for n in kind.blaetter()}


def ausdruck_lesen(text: str) -> Knoten:
    """``(0&1)|(2>3)`` -> Baum."""
    text = text.replace(" ", "")
    knoten, ort = _reihe(text, 0, 0)
    if ort != len(text):
        raise NichtLesbar("Ausdruck")
    return knoten


def _reihe(text: str, ort: int, tiefe: int) -> tuple[Knoten, int]:
    if tiefe > 60:
        raise NichtLesbar("Ausdruck zu tief")
    links, ort = _glied(text, ort, tiefe)
    if ort < len(text) and text[ort] in "&|":
        zeichen = text[ort]
        glieder = [links]
        while ort < len(text) and text[ort] == zeichen:
            naechstes, ort = _glied(text, ort + 1, tiefe)
            glieder.append(naechstes)
        if ort < len(text) and text[ort] in "&|":  # gemischt ohne Klammern: rechts zuerst
            rest, ort = _reihe(text, ort + 1, tiefe + 1)
            andere = "oder" if zeichen == "&" else "und"
            glieder[-1] = Knoten(andere, kinder=(glieder[-1], rest))
        return Knoten("und" if zeichen == "&" else "oder", kinder=tuple(glieder)), ort
    return links, ort


_VERGLEICH = re.compile(r"([=<>])(\d+)(?:,(\d+))?")


def _glied(text: str, ort: int, tiefe: int) -> tuple[Knoten, int]:
    if ort < len(text) and text[ort] == "(":
        knoten, ort = _reihe(text, ort + 1, tiefe + 1)
        if ort >= len(text) or text[ort] != ")":
            raise NichtLesbar("Klammer")
        ort += 1
    else:
        m = re.compile(r"\d+").match(text, ort)
        if not m:
            raise NichtLesbar("Ausdruck")
        knoten, ort = Knoten("blatt", int(m[0])), m.end()
    if v := _VERGLEICH.match(text, ort):
        knoten = Knoten(knoten.art, knoten.nummer, knoten.kinder, v[1], int(v[2]), int(v[3] or 0))
        ort = v.end()
    return knoten, ort


def _summe(knoten: Knoten, zaehle: Callable[[int, int], int], grenze: int) -> tuple[int, int]:
    """Treffer aller Muster darin und wie viele verschiedene dabei sind."""
    treffer = verschieden = 0
    for nummer in sorted(knoten.blaetter()):
        zahl = zaehle(nummer, grenze)
        treffer += zahl
        verschieden += zahl > 0
    return treffer, verschieden


def erfuellt(knoten: Knoten, zaehle: Callable[[int, int], int]) -> bool:
    """``zaehle(nummer, hoechstens)`` sagt, wie oft ein Muster vorkommt."""
    if knoten.vergleich:
        grenze = min(knoten.zahl + 1, MAX_TREFFER)
        treffer, verschieden = _summe(knoten, zaehle, grenze)
        passt = {"=": treffer == knoten.zahl, "<": treffer < knoten.zahl,
                 ">": treffer > knoten.zahl}[knoten.vergleich]
        return passt and verschieden >= knoten.verschieden
    if knoten.art == "blatt":
        return zaehle(knoten.nummer, 1) > 0
    alle = all if knoten.art == "und" else any
    return alle(erfuellt(kind, zaehle) for kind in knoten.kinder)


@dataclass(frozen=True)
class Ausdruck:
    """Ein Untermuster als regulaerer Ausdruck. Es zaehlt nur, wenn der Ausloeser schon passt."""

    ausloeser: Knoten
    muster: re.Pattern[bytes]
    ort: Stelle
    durchgehend: bool


@dataclass
class Regel:
    name: str
    ziel: int
    baum: Knoten
    muster: list[Muster | Ausdruck]
    #: Bedingungen an die Datei: Groesse, Zahl der Teile, umgebendes Archiv ...
    bedingungen: dict[str, tuple[int, int] | str] = field(default_factory=dict)

    def passt(self, sicht: Sicht, huelle: str = "") -> bool:
        # Erst die billigen Fragen: Fast jede Regel scheidet schon daran aus.
        if not self._rahmen(sicht, huelle) or not self._moeglich(self.baum, sicht):
            return False
        gezaehlt: dict[int, tuple[int, int]] = {}

        def zaehle(nummer: int, hoechstens: int) -> int:
            alt = gezaehlt.get(nummer)
            if alt and (alt[1] >= hoechstens or alt[0] < alt[1]):
                return min(alt[0], hoechstens)
            zahl = self._zaehle(nummer, hoechstens, sicht, zaehle)
            gezaehlt[nummer] = (zahl, hoechstens)
            return zahl

        return erfuellt(self.baum, zaehle)

    def _moeglich(self, knoten: Knoten, sicht: Sicht) -> bool:
        """Stehen die festen Stuecke ueberhaupt in der Datei? Das geht ohne Suchausdruck."""

        def da(nummer: int) -> bool:
            muster = self.muster[nummer] if nummer < len(self.muster) else None
            return not isinstance(muster, Muster) or muster.moeglich(sicht)

        if knoten.vergleich:
            if knoten.vergleich == "<" or not knoten.zahl:
                return True
            return any(da(n) for n in knoten.blaetter())
        if knoten.art == "blatt":
            return da(knoten.nummer)
        alle = all if knoten.art == "und" else any
        return alle(self._moeglich(kind, sicht) for kind in knoten.kinder)

    def _rahmen(self, sicht: Sicht, huelle: str) -> bool:
        for was, wert in self.bedingungen.items():
            if was == "Container":
                if wert not in ("CL_TYPE_ANY", huelle):
                    return False
                continue
            ist = {"FileSize": len(sicht.daten), "NumberOfSections": len(sicht.teile),
                   "EntryPoint": -1 if sicht.start is None else sicht.start}[was]
            if not isinstance(wert, tuple) or not wert[0] <= ist <= wert[1]:
                return False
        return True

    def _zaehle(self, nummer: int, hoechstens: int, sicht: Sicht,
                zaehle: Callable[[int, int], int]) -> int:
        if nummer >= len(self.muster):
            return 0
        muster = self.muster[nummer]
        if isinstance(muster, Muster):
            return zaehlen(muster, sicht, hoechstens)
        if nummer in muster.ausloeser.blaetter() or not erfuellt(muster.ausloeser, zaehle):
            return 0
        grenzen = sicht.bereich(muster.ort)
        if grenzen is None:
            return 0
        von, bis = grenzen
        zahl = 0
        for treffer in muster.muster.finditer(sicht.daten, von):
            if treffer.start() > bis:
                break
            zahl += 1
            if zahl >= hoechstens or not muster.durchgehend:
                break
        return zahl


# --- Lesen -------------------------------------------------------------------

#: Bis zu dieser Fassung des Formats kennt Ai-guard die Regeln (ClamAV 1.5).
FASSUNG = 235


def fassung_passt(von: str, bis: str = "") -> bool:
    return not ((von.isdigit() and int(von) > FASSUNG) or (bis.isdigit() and int(bis) < FASSUNG))


def ndb(zeile: str) -> Regel | None:
    """``Name:Ziel:Stelle:Hex[:von[:bis]]``. None: Diese Regel gilt fuer eine andere Fassung."""
    felder = zeile.split(":")
    if len(felder) < 4:
        raise NichtLesbar("Felder")
    if len(felder) > 4 and not fassung_passt(felder[4], felder[5] if len(felder) > 5 else ""):
        return None
    return Regel(felder[0], int(felder[1]), Knoten("blatt", 0),
                 [lesen(felder[3], stelle(felder[2]))])


def _kopf(text: str) -> tuple[int, dict[str, tuple[int, int] | str]] | None:
    ziel = 0
    bedingungen: dict[str, tuple[int, int] | str] = {}
    for eintrag in text.split(","):
        was, _, wert = eintrag.partition(":")
        if was == "Engine":
            von, _, bis = wert.partition("-")
            if not fassung_passt(von, bis):
                return None
        elif was == "Target":
            ziel = int(wert)
        elif was in ("FileSize", "EntryPoint", "NumberOfSections"):
            von, _, bis = wert.partition("-")
            bedingungen[was] = (int(von), int(bis or von))
        elif was == "Container":
            bedingungen[was] = wert
        else:
            raise NichtLesbar(f"Kopf {was}")
    return ziel, bedingungen


_PCRE = re.compile(r"(?:(?P<ort>[^/]*):)?(?P<wann>[0-9&|()<>=, ]+)/(?P<aus>.*)/(?P<zu>[a-zA-Z]*)",
                   re.DOTALL)


def _pcre(text: str) -> Ausdruck:
    m = _PCRE.fullmatch(text)
    if not m:
        raise NichtLesbar("regulaerer Ausdruck")
    zusatz = m["zu"]
    schalter = 0
    for zeichen, wert in (("i", re.I), ("s", re.S), ("m", re.M), ("x", re.X)):
        schalter |= wert if zeichen in zusatz else 0
    roh = re.sub(r"\(\?<(?![=!])", "(?P<", m["aus"])  # Namen schreibt Python anders
    if "A" in zusatz:
        roh = r"\A(?:" + roh + ")"
    try:
        fertig = re.compile(roh.encode("latin-1"), schalter)
    except (re.error, UnicodeEncodeError, OverflowError, RecursionError) as fehler:
        raise NichtLesbar("regulaerer Ausdruck") from fehler
    return Ausdruck(ausdruck_lesen(m["wann"]), fertig, stelle(m["ort"] or "*"), "g" in zusatz)


def _untermuster(text: str) -> Muster | Ausdruck:
    if "fuzzy_img#" in text or text.startswith("${") or re.match(r"\d+\([^)]*#", text):
        raise NichtLesbar("Untermuster")
    if "/" in text:
        return _pcre(text)
    kern, _, zusatz = text.partition("::")
    ort, doppel, hexmuster = kern.rpartition(":")
    return lesen(hexmuster, stelle(ort if doppel else "*"), zusatz)


def ldb(zeile: str) -> Regel | None:
    """``Name;Kopf;Bedingung;Muster0;Muster1...``"""
    felder = zeile.split(";")
    if len(felder) < 4:
        raise NichtLesbar("Felder")
    kopf = _kopf(felder[1])
    if kopf is None:
        return None
    # In regulaeren Ausdruecken darf ein Strichpunkt stehen: Dann gehoert der Rest dazu.
    teile: list[str] = []
    for feld in felder[3:]:
        if teile and "/" in teile[-1] and not _PCRE.fullmatch(teile[-1]):
            teile[-1] += ";" + feld
        else:
            teile.append(feld)
    return Regel(felder[0], kopf[0], ausdruck_lesen(felder[2]), [_untermuster(t) for t in teile],
                 kopf[1])


# --- Anker -------------------------------------------------------------------

@dataclass(frozen=True)
class Anker:
    """Eine kurze feste Bytefolge.

    Steht in einer Regel eine lange feste Folge, kommen mehrere versetzte Anker daraus ins Paket.
    Dann trifft einer davon immer eine durch ``schritt`` teilbare Stelle, und die Suche muss nur
    jede achte (oder vierte) Stelle ansehen statt jede.
    """

    klein: bool  # steht in der klein geschriebenen Fassung der Datei
    bytes: bytes  # 8 oder 4 Bytes
    schritt: int  # die Suche sieht nur jede so vielte Stelle an


#: Bewertet eine Bytefolge: je kleiner, desto seltener kommt sie in harmlosen Dateien vor.
Haeufigkeit = Callable[[bytes, bool], float]

#: (Laenge des Ankers, Schritt, Grundkosten). Kurze Anker und kleine Schritte bremsen die Suche.
_STUFEN = ((8, 8, 0.0), (8, 4, 0.5), (4, 4, 2.0), (4, 2, 60.0), (4, 1, 400.0))
#: Fuer Windows-Programme gibt es so viele Regeln, dass acht Anker je Regel zu viel Platz brauchen.
_STUFEN_WINDOWS = _STUFEN[1:]


def schaetzung(stueck: bytes, klein: bool) -> float:
    """Ohne Vergleichsdateien: Eintoenige Folgen und haeufige Bytes sind schlechte Anker."""
    verschieden = len(set(stueck))
    haeufig = sum(stueck.count(b) for b in (0, 0xFF, 0x20, 0xCC, 0x90))
    buchstaben = sum(65 <= b <= 90 or 97 <= b <= 122 for b in stueck)
    if len(stueck) == 4:
        return 3.0 ** (4 - verschieden) * (1 + haeufig) * (1 + 0.3 * buchstaben)
    return 3.0 ** (8 - verschieden) * (1 + haeufig) * (1 + 0.1 * buchstaben) * 0.01


Satz = tuple[float, tuple[Anker, ...]]


def fenster(folge: bytes, klein: bool, breite: int) -> list[tuple[bytes, bool]]:
    """Alle Anker dieser Laenge in einer festen Folge -- und ob es auf Kleinschreibung ankommt."""
    if klein:
        folge = folge.lower()
    stuecke = [folge[i:i + breite] for i in range(len(folge) - breite + 1)]
    return [(s, klein and any(97 <= b <= 122 for b in s)) for s in stuecke]


def _beste(folge: bytes, klein: bool, wert: Haeufigkeit,
           stufen: tuple[tuple[int, int, float], ...]) -> Satz | None:
    """Die seltensten Anker in einer festen Bytefolge."""
    beste: Satz | None = None
    bewertet: dict[int, list[tuple[bytes, bool, float]]] = {}
    for breite, schritt, grund in stufen:
        if len(folge) < breite + schritt - 1 or (beste and beste[0] <= grund):
            continue
        if breite not in bewertet:
            bewertet[breite] = [(s, k, wert(s, k)) for s, k in fenster(folge, klein, breite)]
        alle = bewertet[breite]
        for i in range(len(alle) - schritt + 1):
            gruppe = alle[i:i + schritt]
            nur_klein = any(k for _, k, _ in gruppe)
            punkte = grund + sum(w for _, _, w in gruppe) * (1.5 if nur_klein else 1)
            if beste is None or punkte < beste[0]:
                stuecke = [s for s, _, _ in gruppe]
                if nur_klein and breite == 4:
                    # Fuer so wenige lohnt kein eigener Durchgang: lieber jede Schreibweise einzeln.
                    stuecke, nur_klein = [f for s in stuecke for f in schreibweisen(s)], False
                beste = punkte, tuple(Anker(nur_klein, s, schritt) for s in stuecke)
    return beste


def schreibweisen(stueck: bytes) -> list[bytes]:
    """``ab`` -> ``ab``, ``aB``, ``Ab``, ``AB``."""
    moeglich = [(b, b - 32) if 97 <= b <= 122 else (b,) for b in stueck]
    return [bytes(wahl) for wahl in product(*moeglich)]


def _aus_muster(muster: Muster, wert: Haeufigkeit,
                stufen: tuple[tuple[int, int, float], ...]) -> Satz | None:
    """Von jeder Form (Text schmal oder breit) wird ein Anker gebraucht."""
    summe, anker = 0.0, list[Anker]()
    for fest in muster.fest:
        wahl = [b for f in fest if (b := _beste(f, muster.klein, wert, stufen))]
        if not wahl:
            return None
        punkte, beste = min(wahl, key=lambda w: w[0])
        summe += punkte
        anker.extend(beste)
    return summe, tuple(anker)


def anker(regel: Regel, wert: Haeufigkeit = schaetzung) -> tuple[Anker, ...] | None:
    """Mindestens einer davon steht in jeder Datei, auf die die Regel passt. None: Es gibt keine."""
    stufen = _STUFEN_WINDOWS if regel.ziel == 1 else _STUFEN

    def blatt(nummer: int, tiefe: int) -> Satz | None:
        if nummer >= len(regel.muster) or tiefe > 8:
            return None
        muster = regel.muster[nummer]
        if isinstance(muster, Muster):
            return _aus_muster(muster, wert, stufen)
        return suche(muster.ausloeser, tiefe + 1)

    def vereint(saetze: list[Satz | None]) -> Satz | None:
        fertig = [s for s in saetze if s is not None]
        if not fertig or len(fertig) != len(saetze):
            return None
        return sum(s[0] for s in fertig), tuple({a: None for s in fertig for a in s[1]})

    def suche(knoten: Knoten, tiefe: int) -> Satz | None:
        if knoten.vergleich:
            if knoten.vergleich == "<" or (knoten.vergleich == "=" and not knoten.zahl):
                return None
            return vereint([blatt(n, tiefe) for n in sorted(knoten.blaetter())])
        if knoten.art == "blatt":
            return blatt(knoten.nummer, tiefe)
        kinder = [suche(k, tiefe) for k in knoten.kinder]
        if knoten.art == "oder":
            return vereint(kinder)
        da = [k for k in kinder if k is not None]
        return min(da, key=lambda s: s[0]) if da else None

    satz = suche(regel.baum, 0)
    return satz[1] if satz else None

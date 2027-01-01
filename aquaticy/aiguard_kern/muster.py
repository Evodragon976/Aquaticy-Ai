"""Suchmuster im Format von ClamAV lesen und anwenden.

ClamAV beschreibt Schadsoftware mit Mustern aus Hex-Zeichen, Platzhaltern und Stellen in der
Datei. Dieses Modul uebersetzt sie in Suchausdruecke fuer ``re``. Es ist nach der oeffentlichen
Beschreibung des Formats geschrieben und enthaelt keinen Code von ClamAV.

Was es nicht kann, meldet es mit :class:`NichtLesbar`. Solche Muster zaehlt ``packen.py`` und
laesst sie weg -- es tut nie so, als waeren sie geprueft.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cached_property, lru_cache

#: Laengere Abstaende als ClamAV selbst erlaubt, gibt es nicht.
MAX_ABSTAND = 65535
_WORT = rb"A-Za-z0-9"


class NichtLesbar(ValueError):
    """Dieses Muster nutzt etwas, das Ai-guard nicht nachbildet."""


@dataclass(frozen=True)
class Stelle:
    """Wo in der Datei ein Muster stehen muss."""

    art: str = "*"  # "*", "ab" (vom Anfang), "ende", "start" (Programmstart), "teil", "in", "letzter"
    wert: int = 0
    teil: int = 0
    spiel: int = 0


@lru_cache(maxsize=4096)
def stelle(text: str) -> Stelle:
    """``EP+12,40`` und Verwandte."""
    text, _, spiel_text = text.strip().partition(",")
    if spiel_text and not spiel_text.isdigit():
        raise NichtLesbar(f"Stelle {text}")
    spiel = int(spiel_text or 0)
    if text in ("*", ""):
        return Stelle()
    if text.isdigit():
        return Stelle("ab", int(text), 0, spiel)
    for form, art in ((r"EOF-(\d+)", "ende"), (r"EP([+-]\d+)", "start"), (r"SL\+(\d+)", "letzter")):
        if m := re.fullmatch(form, text):
            return Stelle(art, int(m[1]), 0, spiel)
    if m := re.fullmatch(r"S(\d+)\+(\d+)", text):
        return Stelle("teil", int(m[2]), int(m[1]), spiel)
    if m := re.fullmatch(r"SE(\d+)", text):
        return Stelle("in", 0, int(m[1]), spiel)
    raise NichtLesbar(f"Stelle {text}")


# --- Hex-Muster --------------------------------------------------------------

@dataclass
class _Teil:
    """Ein Stueck zwischen zwei ``*``: der Suchausdruck und die festen Bytes darin."""

    ausdruck: bytes = b""
    fest: list[bytes] = field(default_factory=list)
    #: So lang ist ein Treffer hoechstens (fuer enge Suchfenster).
    laenge: int = 0


_ZEICHEN = re.compile(
    r"(?P<stern>\*)|\{(?P<von>\d*)(?P<strich>-?)(?P<bis>\d*)\}"
    r"|\[(?P<evon>\d+)(?:-(?P<ebis>\d+))?\]|(?P<nicht>!?)\((?P<wahl>[^()]*)\)"
    r"|(?P<fest>(?:[0-9a-fA-F]{2})+)|(?P<halb>[0-9a-fA-F?]{2})")


def _klasse(werte: Iterator[int] | list[int] | range) -> bytes:
    return b"[" + b"".join(b"\\x%02x" % w for w in werte) + b"]"


def _halb(paar: str) -> bytes:
    """``a?`` und ``?a``: Von diesem Byte steht nur die Haelfte fest."""
    if paar == "??":
        return b"."
    if paar[0] == "?":
        tief = int(paar[1], 16)
        return _klasse(range(tief, 256, 16))
    hoch = int(paar[0], 16) << 4
    return b"[\\x%02x-\\x%02x]" % (hoch, hoch | 15)


def _wahl(inhalt: str, nicht: bool, breit: bool) -> tuple[bytes, int]:
    """``(aa|bb)`` und ``!(aa|bb)``. Rueckgabe: Ausdruck und groesste Laenge."""
    formen = []
    laenge = 0
    for form in inhalt.split("|"):
        if not form or len(form) % 2 or not re.fullmatch(r"[0-9a-fA-F?]+", form):
            raise NichtLesbar("Auswahl")
        paare = [form[i:i + 2] for i in range(0, len(form), 2)]
        laenge = max(laenge, len(paare) * (2 if breit else 1))
        stueck = b"".join((_halb(p) if "?" in p else re.escape(bytes([int(p, 16)])))
                          + (b"\\x00" if breit else b"") for p in paare)
        formen.append(stueck)
    gruppe = b"(?:" + b"|".join(formen) + b")"
    if not nicht:
        return gruppe, laenge
    # "Nicht diese Bytes" steht fuer genau so viele beliebige andere.
    return b"(?!" + gruppe + b")" + b"." * laenge, laenge


def _grenze(art: str, links: bool) -> bytes:
    """``(B)`` Wortgrenze, ``(L)`` Zeilengrenze, ``(W)`` ein Zeichen, das kein Buchstabe ist."""
    if art == "B":
        return b"(?<![" + _WORT + b"])" if links else b"(?![" + _WORT + b"])"
    if art == "L":
        return b"(?:(?<=[\\r\\n])|\\A)" if links else b"(?=[\\r\\n]|\\Z)"
    return b"(?<=[^" + _WORT + b"])" if links else b"(?=[^" + _WORT + b"])"


def _abstand(von: int, bis: int | None) -> bytes:
    if von > MAX_ABSTAND or (bis or 0) > MAX_ABSTAND or (bis is not None and bis < von):
        raise NichtLesbar("Abstand")
    if bis is None:
        return b".{%d,}?" % von
    return b".{%d}" % von if von == bis else b".{%d,%d}?" % (von, bis)


def zerlegen(hexmuster: str, breit: bool = False) -> list[_Teil]:
    """Teilt ein Muster an ``*`` und uebersetzt jedes Stueck."""
    teile = [_Teil()]
    ort, ende = 0, len(hexmuster)
    mal = 2 if breit else 1
    while ort < ende:
        treffer = _ZEICHEN.match(hexmuster, ort)
        if not treffer:
            raise NichtLesbar(f"Zeichen bei {ort}")
        links, ort = ort == 0, treffer.end()
        teil = teile[-1]
        if treffer["stern"]:
            teile.append(_Teil())
        elif treffer["fest"]:
            fest = bytes.fromhex(treffer["fest"])
            if breit:
                fest = b"".join(bytes([b, 0]) for b in fest)
            teil.ausdruck += re.escape(fest)
            teil.fest.append(fest)
            teil.laenge += len(fest)
        elif treffer["halb"]:
            teil.ausdruck += _halb(treffer["halb"]) + (b"\\x00" if breit else b"")
            teil.laenge += mal
        elif treffer["evon"]:
            von, bis = int(treffer["evon"]), int(treffer["ebis"] or treffer["evon"])
            teil.ausdruck += _abstand(von * mal, bis * mal)
            teil.laenge += bis * mal
        elif treffer["wahl"] is not None:
            inhalt = treffer["wahl"]
            if inhalt in ("B", "L", "W"):
                if treffer["nicht"] or not (links or ort == ende):
                    raise NichtLesbar("Grenze in der Mitte")
                teil.ausdruck += _grenze(inhalt, links)
            else:
                stueck, laenge = _wahl(inhalt, bool(treffer["nicht"]), breit)
                teil.ausdruck += stueck
                teil.laenge += laenge
        else:
            von_text, strich, bis_text = treffer["von"], treffer["strich"], treffer["bis"]
            if not von_text and not bis_text:
                raise NichtLesbar("Abstand")
            von = int(von_text or 0)
            if strich and not bis_text:  # {n-}: mindestens n, sonst beliebig viele
                if von:
                    teil.ausdruck += _abstand(von * mal, von * mal)
                teile.append(_Teil())
                continue
            bis = int(bis_text) if bis_text else von
            teil.ausdruck += _abstand(von * mal, bis * mal)
            teil.laenge += bis * mal
    fertig = [t for t in teile if t.ausdruck]
    if not fertig:
        raise NichtLesbar("leer")
    return fertig


Form = tuple[tuple[re.Pattern[bytes], int], ...]


@dataclass
class Muster:
    """Ein fertiges Muster. Mehrere Formen heissen: Eine davon reicht (Text schmal oder breit)."""

    roh: list[list[_Teil]]
    klein: bool
    ort: Stelle

    @cached_property
    def fest(self) -> tuple[tuple[bytes, ...], ...]:
        """Je Form die festen Stuecke. Fehlt eines davon in der Datei, passt die Form nicht."""
        return tuple(tuple(f.lower() if self.klein else f for t in teile for f in t.fest)
                     for teile in self.roh)

    @cached_property
    def formen(self) -> tuple[Form, ...]:
        """Die Suchausdruecke. Sie entstehen erst, wenn jemand sie braucht: Das kostet Zeit."""
        schalter = re.DOTALL | (re.IGNORECASE if self.klein else 0)
        try:
            return tuple(tuple((re.compile(t.ausdruck, schalter), t.laenge) for t in teile)
                         for teile in self.roh)
        except (re.error, OverflowError, RecursionError) as fehler:
            raise NichtLesbar("Ausdruck") from fehler

    def moeglich(self, sicht: Sicht) -> bool:
        stoff = sicht.klein if self.klein else sicht.daten
        return any(all(f in stoff for f in form) for form in self.fest)


def _wort(ausdruck: bytes, breit: bool) -> bytes:
    null = b"\\x00" if breit else b""
    return (b"(?<![" + _WORT + b"]" + null + b")" + ausdruck
            + b"(?![" + _WORT + b"]" + null + b")")


def lesen(hexmuster: str, ort: Stelle, zusatz: str = "") -> Muster:
    """``zusatz``: ``i`` Gross/Klein egal, ``w`` Text mit zwei Bytes, ``a`` auch mit einem,
    ``f`` nur ganze Woerter."""
    if set(zusatz) - set("iwaf"):
        raise NichtLesbar("Zusatz")
    klein = "i" in zusatz
    breiten = [b for b, da in ((False, "w" not in zusatz or "a" in zusatz), (True, "w" in zusatz))
               if da]
    formen = []
    for breit in breiten:
        teile = zerlegen(hexmuster, breit)
        if "f" in zusatz:
            teile[0].ausdruck = _wort(teile[0].ausdruck, breit) if len(teile) == 1 else (
                teile[0].ausdruck)
        formen.append(teile)
    return Muster(formen, klein, ort)


# --- Suchen ------------------------------------------------------------------

@dataclass
class Sicht:
    """Eine Datei, wie die Muster sie sehen: Bytes und -- bei Programmen -- Aufbau."""

    daten: bytes
    #: Stelle des Programmstarts in der Datei, wenn es ein Programm ist.
    start: int | None = None
    #: Teile des Programms: (Anfang in der Datei, Laenge).
    teile: tuple[tuple[int, int], ...] = ()
    _klein: bytes | None = None

    @property
    def klein(self) -> bytes:
        if self._klein is None:
            self._klein = self.daten.lower()
        return self._klein

    def bereich(self, ort: Stelle) -> tuple[int, int] | None:
        """Fruehester und spaetester Anfang eines Treffers. None: Diese Stelle gibt es nicht."""
        ende = len(self.daten)
        if ort.art == "*":
            return 0, ende
        if ort.art == "ab":
            ab = ort.wert
        elif ort.art == "ende":
            ab = ende - ort.wert
        elif ort.art == "start":
            if self.start is None:
                return None
            ab = self.start + ort.wert
        else:
            nummer = len(self.teile) - 1 if ort.art == "letzter" else ort.teil
            if not 0 <= nummer < len(self.teile):
                return None
            anfang, laenge = self.teile[nummer]
            if ort.art == "in":
                return anfang, min(ende, anfang + laenge)
            ab = anfang + ort.wert
        return (ab, ab + ort.spiel) if 0 <= ab < ende else None


def _ab(form: tuple[tuple[re.Pattern[bytes], int], ...], daten: bytes, von: int, bis: int,
        genau: bool) -> re.Match[bytes] | None:
    """Der erste Treffer, der zwischen ``von`` und ``bis`` beginnt."""
    erster, laenge = form[0]
    if genau:
        kopf = erster.match(daten, von)
    else:
        # Das Fenster endet kurz nach dem letzten erlaubten Anfang: +2 fuer Wortgrenzen dahinter.
        kopf = erster.search(daten, von, min(len(daten), bis + laenge + 2))
        if kopf and kopf.start() > bis:
            kopf = None
    if not kopf:
        return None
    weiter = kopf.end()
    for ausdruck, _ in form[1:]:
        naechster = ausdruck.search(daten, weiter)
        if not naechster:
            return None
        weiter = naechster.end()
    return kopf


def zaehlen(muster: Muster, sicht: Sicht, hoechstens: int = 1) -> int:
    """Wie oft das Muster vorkommt. Hoert bei ``hoechstens`` auf."""
    grenzen = sicht.bereich(muster.ort)
    if grenzen is None:
        return 0
    von, bis = grenzen
    genau = von == bis
    zahl = 0
    for form, fest in zip(muster.formen, muster.fest, strict=True):
        suchraum = sicht.klein if muster.klein else sicht.daten
        if any(f not in suchraum for f in fest):
            continue
        ab = von
        while ab <= bis:
            treffer = _ab(form, sicht.daten, ab, bis, genau)
            if treffer is None:
                break
            zahl += 1
            if zahl >= hoechstens or genau:
                break
            ab = treffer.start() + 1
        if zahl >= hoechstens:
            break
    return zahl

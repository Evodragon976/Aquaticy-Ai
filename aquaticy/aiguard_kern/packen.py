"""Baut aus den Dateien von ClamAV ein Signatur-Paket fuer Ai-guard.

Aufruf: ``python -m aiguard.packen ORDNER ZIEL [--mobil] [--nur main|daily]``. Der Ordner enthaelt
``main.cvd`` und ``daily.cvd`` (oder deren ausgepackten Inhalt), wie ``freshclam`` sie holt.
``main`` aendert sich selten, ``daily`` jeden Tag: Getrennt muss niemand taeglich alles laden.

Die Signaturen stammen von Cisco Talos und stehen unter der GPL Version 2. Das Paket ist nur Daten,
kein Programm; die Lizenz (``COPYING``) gehoert neben jede Kopie.
"""

from __future__ import annotations

import argparse
import array
import io
import json
import os
import struct
import sys
import tarfile
import tempfile
import time
import zlib
from collections import Counter, defaultdict
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

from . import regel as regeln
from .muster import Muster, NichtLesbar
from .signaturen import ANFANG, BLOCK, ankername

#: Diese Dateien von ClamAV liest Ai-guard. Der Rest (Bytecode, Symbole, Bilder) fehlt im Paket.
GELESEN = "hdb hsb mdb msb ndb ldb fp sfp ign ign2".split()
#: Auf dem Handy laufen keine Windows-Programme: Deren Muster braeuchten dort nur Platz.
_NICHT_MOBIL = ("Win.", "Osx.", "Clamav.Test")
_MOBILE_ZIELE = (0, 2, 3, 4, 6, 7, 10, 12)


def cvd_lesen(pfad: Path) -> dict[str, bytes]:
    """``.cvd`` und ``.cld``: 512 Bytes Kopf, danach ein (gepacktes) TAR-Archiv."""
    roh = pfad.read_bytes()[512:]
    fertig = {}
    with tarfile.open(fileobj=io.BytesIO(roh), mode="r:*") as archiv:
        for eintrag in archiv:
            datei = archiv.extractfile(eintrag) if eintrag.isfile() else None
            if datei:
                fertig[Path(eintrag.name).name] = datei.read()
    return fertig


def ordner_lesen(ordner: Path) -> dict[str, bytes]:
    fertig: dict[str, bytes] = {}
    for pfad in sorted(ordner.iterdir()):
        if pfad.suffix in (".cvd", ".cld") and pfad.stem in ("main", "daily"):
            fertig.update(cvd_lesen(pfad))
        elif pfad.suffix[1:] in GELESEN or pfad.suffix == ".info":
            fertig[pfad.name] = pfad.read_bytes()
    return fertig


def _zeilen(dateien: dict[str, bytes], endung: str) -> Iterable[str]:
    for name, inhalt in sorted(dateien.items()):
        if name.endswith("." + endung):
            for zeile in inhalt.decode("latin-1").splitlines():
                if zeile and not zeile.startswith("#"):
                    yield zeile


class Bau:
    """Sammelt Abschnitte und schreibt sie am Ende in eine Datei."""

    def __init__(self, mobil: bool = False) -> None:
        self.mobil = mobil
        self.zahlen: Counter[str] = Counter()
        self.teile: dict[str, bytes] = {}

    def _will(self, name: str) -> bool:
        return not (self.mobil and name.startswith(_NICHT_MOBIL))

    def _bloecke(self, art: str, zeilen: list[str]) -> None:
        """Gepackte Bloecke mit einer Liste, wo jeder beginnt."""
        orte, stuecke, ort = array.array("Q", [0]), [], 0
        for i in range(0, len(zeilen), BLOCK):
            roh = "\n".join(zeilen[i:i + BLOCK]).encode("latin-1")
            stuecke.append(zlib.compress(roh, 9))
            ort += len(stuecke[-1])
            orte.append(ort)
        self.teile[art] = b"".join(stuecke)
        self.teile[art + "_orte"] = orte.tobytes()

    def _summen(self, art: str, werte: dict[int, str]) -> None:
        if not werte:
            return
        sortiert = sorted(werte)
        self.teile[art] = array.array("Q", sortiert).tobytes()
        self._bloecke(art + "_namen", [werte[w] for w in sortiert])
        self.zahlen[art] = len(sortiert)

    def pruefsummen(self, dateien: dict[str, bytes], weg: set[str]) -> None:
        arten = {32: "md5", 40: "sha1", 64: "sha256"}
        ganz: dict[str, dict[int, str]] = defaultdict(dict)
        for endung in ("hdb", "hsb"):
            for zeile in _zeilen(dateien, endung):
                felder = zeile.split(":")
                if len(felder) < 3 or len(felder[0]) not in arten or felder[2] in weg:
                    self.zahlen["ausgelassen"] += 1
                elif self._will(felder[2]):
                    ganz[arten[len(felder[0])]][_kurz(felder[0])] = felder[2]
        teil: dict[str, dict[int, str]] = defaultdict(dict)
        for endung in () if self.mobil else ("mdb", "msb"):
            for zeile in _zeilen(dateien, endung):
                felder = zeile.split(":")
                if len(felder) < 3 or len(felder[1]) not in arten or felder[2] in weg:
                    self.zahlen["ausgelassen"] += 1
                else:
                    teil[arten[len(felder[1])]][_kurz(felder[1])] = felder[2]
        for art, werte in ganz.items():
            self._summen(art, werte)
        for art, werte in teil.items():
            self._summen("teil_" + art, werte)
        gut: dict[str, set[int]] = defaultdict(set)
        for endung in ("fp", "sfp"):
            for zeile in _zeilen(dateien, endung):
                summe = zeile.split(":")[0]
                if len(summe) in arten:
                    gut[arten[len(summe)]].add(_kurz(summe))
        for art, menge in gut.items():
            self.teile["gut_" + art] = array.array("Q", sorted(menge)).tobytes()

    def muster(self, dateien: dict[str, bytes], weg: set[str], harmlos: Iterable[Path]) -> None:
        roh = [(endung, zeile) for endung in ("ndb", "ldb") for zeile in _zeilen(dateien, endung)]
        gewaehlt = [(e, z) for e, z in roh
                    if (name := z.split(":" if e == "ndb" else ";", 1)[0]) not in weg
                    and self._will(name)]
        stapel = [gewaehlt[i:i + 2000] for i in range(0, len(gewaehlt), 2000)]
        with ProcessPoolExecutor(os.cpu_count()) as helfer:
            laut = _laute(helfer, stapel, list(harmlos))
            ergebnisse = list(helfer.map(_anker_stapel, stapel, [laut] * len(stapel)))
        zeilen: list[str] = []
        anker: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for liste in ergebnisse:
            for zeile, ziel, stuecke in liste:
                if stuecke is None:
                    self.zahlen[zeile] += 1
                elif not self.mobil or ziel in _MOBILE_ZIELE:
                    for a in stuecke:
                        anker[ankername(ziel, a.klein, len(a.bytes), a.schritt)].append(
                            (int.from_bytes(a.bytes, "little"), len(zeilen)))
                    zeilen.append(zeile)
        self.zahlen["muster"] = len(zeilen)
        for art, paare in anker.items():
            paare.sort()
            self.teile[art] = array.array("Q", [w for w, _ in paare]).tobytes()
            self.teile[art + "_zu"] = array.array("I", [n for _, n in paare]).tobytes()
        self._bloecke("regeln", zeilen)

    def schreiben(self, ziel: Path, info: dict[str, object]) -> None:
        orte: dict[str, list[int]] = {}
        ort = 0
        for name, inhalt in self.teile.items():
            orte[name] = [ort, len(inhalt)]
            ort += (len(inhalt) + 7) // 8 * 8
        zahl = sum(self.zahlen[a] for a in ("md5", "sha1", "sha256", "teil_md5", "teil_sha256",
                                            "muster"))
        beschreibung = {**info, "zahl": zahl, "zahlen": dict(self.zahlen), "teile": orte}
        # Die Stellen stehen ab dem Ende der Beschreibung; deren Laenge aendert sich mit ihnen.
        platz = (len(json.dumps(beschreibung)) + 16 * len(orte) + 7) // 8 * 8 + 16
        beschreibung["teile"] = {n: [o + platz, g] for n, (o, g) in orte.items()}
        text = json.dumps(beschreibung).encode()
        text += b" " * (platz - 16 - len(text))
        neu = ziel.with_suffix(ziel.suffix + ".neu")
        with neu.open("wb") as datei:
            datei.write(ANFANG + struct.pack("<Q", len(text)) + text)
            for inhalt in self.teile.values():
                datei.write(inhalt + b"\0" * (-len(inhalt) % 8))
        neu.replace(ziel)


def _regel(endung: str, zeile: str) -> regeln.Regel | None:
    return regeln.ndb(zeile) if endung == "ndb" else regeln.ldb(zeile)


def _anker_stapel(stapel: list[tuple[str, str]], laut: dict[bytes, int]
                  ) -> list[tuple[str, int, tuple[regeln.Anker, ...] | None]]:
    """Ohne Anker steht statt der Zeile der Grund: So zaehlt das Paket, was fehlt."""

    def wert(stueck: bytes, klein: bool) -> float:
        return regeln.schaetzung(stueck, klein) * 0.1 + 20.0 * laut.get(stueck, 0)

    fertig: list[tuple[str, int, tuple[regeln.Anker, ...] | None]] = []
    for endung, zeile in stapel:
        try:
            regel = _regel(endung, zeile)
        except (NichtLesbar, ValueError):
            fertig.append(("nicht lesbar", 0, None))
            continue
        if regel is None:
            fertig.append(("andere Fassung", 0, None))
            continue
        try:
            for muster in regel.muster:
                if isinstance(muster, Muster):
                    muster.formen  # noqa: B018 -- laesst sich der Suchausdruck bauen?
        except NichtLesbar:
            fertig.append(("nicht lesbar", 0, None))
            continue
        stuecke = regeln.anker(regel, wert)
        fertig.append(("ohne Anker", 0, None) if stuecke is None else (zeile, regel.ziel, stuecke))
    return fertig


# --- Haeufige Bytefolgen -----------------------------------------------------

def _fenster_stapel(stapel: list[tuple[str, str]]) -> tuple[bytes, bytes]:
    """Alle moeglichen Anker dieser Regeln, als Zahlen (8 und 4 Bytes lang)."""
    lang, kurz = set[bytes](), set[bytes]()
    for endung, zeile in stapel:
        try:
            regel = _regel(endung, zeile)
        except (NichtLesbar, ValueError):
            continue
        for muster in regel.muster if regel else ():
            if isinstance(muster, Muster):
                for fest in muster.fest:
                    for folge in fest:
                        lang.update(s for s, _ in regeln.fenster(folge, muster.klein, 8))
                        kurz.update(s for s, _ in regeln.fenster(folge, muster.klein, 4))
    return b"".join(lang), b"".join(kurz)


def _zaehle_datei(pfad: Path, ablage: Path) -> tuple[Any, Any]:
    """Welche der moeglichen Anker in dieser harmlosen Datei stehen."""
    import numpy as np

    lang, kurz = np.load(ablage / "lang.npy", mmap_mode="r"), np.load(ablage / "kurz.npy")
    siebe = np.load(ablage / "sieb.npy", mmap_mode="r")
    try:
        roh = pfad.read_bytes()[:MAX_HARMLOS]
    except OSError:
        roh = b""
    gefunden: tuple[list[Any], list[Any]] = ([], [])
    for inhalt in (roh, roh.lower()):
        for nr, (alle, breite, form) in enumerate(((lang, 8, "<u8"), (kurz, 4, "<u4"))):
            for versatz in range(breite):
                laenge = (len(inhalt) - versatz) // breite
                if laenge <= 0:
                    continue
                werte = np.frombuffer(inhalt, form, laenge, versatz)
                if nr == 0:  # ein Sieb wirft fast alles weg, bevor die genaue Suche beginnt
                    fach = (werte * np.uint64(0x9E3779B97F4A7C15)) >> np.uint64(64 - _SIEB)
                    werte = werte[siebe[fach]]
                werte = np.unique(werte)
                orte = np.searchsorted(alle, werte)
                orte[orte == len(alle)] = 0
                gefunden[nr].append(orte[alle[orte] == werte])
    return tuple(np.unique(np.concatenate(g)) if g else np.empty(0, np.int64)  # type: ignore[return-value,unused-ignore]
                 for g in gefunden)


#: Zweierpotenz fuer das Sieb: 128 Millionen Faecher.
_SIEB = 27
MAX_HARMLOS = 24 * 1024 * 1024


def _laute(helfer: ProcessPoolExecutor, stapel: list[list[tuple[str, str]]],
           harmlos: list[Path]) -> dict[bytes, int]:
    """Bytefolgen, die auch in harmlosen Dateien stehen: schlechte Anker."""
    if not harmlos:
        return {}
    try:
        import numpy as np
    except ImportError:
        print("Ohne numpy keine Vergleichsdateien: Die Suche wird langsamer.", file=sys.stderr)
        return {}
    paare = list(helfer.map(_fenster_stapel, stapel))
    lang = np.unique(np.frombuffer(b"".join(p[0] for p in paare), "<u8"))
    kurz = np.unique(np.frombuffer(b"".join(p[1] for p in paare), "<u4"))
    del paare
    with tempfile.TemporaryDirectory() as ort:
        ablage = Path(ort)
        np.save(ablage / "lang.npy", lang)
        np.save(ablage / "kurz.npy", kurz)
        sieb = np.zeros(1 << _SIEB, bool)
        sieb[(lang * np.uint64(0x9E3779B97F4A7C15)) >> np.uint64(64 - _SIEB)] = True
        np.save(ablage / "sieb.npy", sieb)
        del sieb
        zahl8, zahl4 = np.zeros(len(lang), np.int32), np.zeros(len(kurz), np.int32)
        for acht, vier in helfer.map(_zaehle_datei, harmlos, [ablage] * len(harmlos), chunksize=8):
            zahl8[acht] += 1
            zahl4[vier] += 1
    laut = {int(w).to_bytes(8, "little"): int(z)
            for w, z in zip(lang[zahl8 > 0], zahl8[zahl8 > 0], strict=True)}
    laut.update({int(w).to_bytes(4, "little"): int(z)
                 for w, z in zip(kurz[zahl4 > 0], zahl4[zahl4 > 0], strict=True)})
    return laut


def _kurz(summe: str) -> int:
    return int.from_bytes(bytes.fromhex(summe[:16]), "little")


def ausgenommen(dateien: dict[str, bytes]) -> set[str]:
    """Regeln, die ClamAV selbst zurueckgezogen hat."""
    weg = {zeile.split(":")[0].strip() for zeile in _zeilen(dateien, "ign2")}
    for zeile in _zeilen(dateien, "ign"):
        felder = zeile.split(":")
        if len(felder) > 2:
            weg.add(felder[2])
    return weg


def bauen(ordner: Path, ziel: Path, mobil: bool = False, harmlos: Iterable[Path] = (),
          auch_weg: Iterable[str] = (), nur: str = "") -> dict[str, int]:
    """Baut das Paket. Rueckgabe: wie viele Signaturen welcher Art darin sind.

    ``harmlos``: saubere Dateien. Was darin oft vorkommt, taugt nicht als Anker.
    """
    dateien = ordner_lesen(ordner)
    if not any(name.endswith((".ndb", ".ldb", ".hdb")) for name in dateien):
        raise SystemExit(f"In {ordner} liegen keine Signaturen von ClamAV.")
    weg = ausgenommen(dateien) | set(auch_weg)
    if nur:  # Zurueckgezogene Regeln und Fehlalarme gelten trotzdem aus beiden Teilen.
        dateien = {n: d for n, d in dateien.items()
                   if n.startswith(nur + ".") or n.endswith((".fp", ".sfp"))}
    bau = Bau(mobil)
    bau.pruefsummen(dateien, weg)
    bau.muster(dateien, weg, harmlos)
    fassungen = {}
    for name in ("main", "daily"):
        kopf = dateien.get(name + ".info", b"").split(b"\n")[0].decode("latin-1").split(":")
        if len(kopf) > 2:
            fassungen[name] = kopf[2]
    bau.schreiben(ziel, {
        "fassung": 1, "art": "mobil" if mobil else nur or "voll",
        "stand": time.strftime("%Y-%m-%d", time.gmtime()), "quelle": fassungen,
        "weg": sorted(weg),  # gilt auch fuer aeltere Pakete daneben
        "lizenz": "ClamAV-Signaturen: GPL-2.0, Cisco Talos"})
    return dict(bau.zahlen)


def main(argumente: list[str] | None = None) -> int:
    leser = argparse.ArgumentParser(description="Signatur-Paket fuer Ai-guard bauen")
    leser.add_argument("ordner", type=Path)
    leser.add_argument("ziel", type=Path)
    leser.add_argument("--mobil", action="store_true")
    leser.add_argument("--nur", choices=("main", "daily"), default="")
    leser.add_argument("--harmlos", type=Path, nargs="*", default=[],
                       help="Ordner mit sauberen Dateien zum Vergleich")
    wahl = leser.parse_args(argumente)
    sauber = [p for ordner in wahl.harmlos for p in sorted(ordner.rglob("*"))
              if p.is_file() and not p.is_symlink() and p.stat().st_size > 4096]
    zahlen = bauen(wahl.ordner, wahl.ziel, wahl.mobil, sauber, nur=wahl.nur)
    print(f"{wahl.ziel}: {wahl.ziel.stat().st_size / 1e6:.1f} MB", zahlen)
    return 0


if __name__ == "__main__":
    sys.exit(main())

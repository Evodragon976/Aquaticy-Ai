"""Misst eine Datei fuer das gelernte Modell aus: Groesse, Verteilung der Bytes, Texte, Aufbau.

Die Messwerte sind so festgelegt wie im oeffentlichen Datensatz EMBER2024 (Apache-2.0), mit dem die
Modelle gelernt haben. Der Datensatz enthaelt nur Messwerte, keine Schadsoftware. Dieses Modul ist
eigener Code: :func:`messen` liefert dieselbe Beschreibung wie im Datensatz, :func:`vektor` macht
daraus Zahlen. Beim Lernen und beim Pruefen laeuft dieselbe Umrechnung.
"""

from __future__ import annotations

import math
import re
from array import array
from collections import Counter
from collections.abc import Iterable
from functools import lru_cache
from typing import Any

from .programme import Teil, Windows, ort_im_bild

#: Groessere Dateien misst Ai-guard nicht aus. Schadprogramme sind fast nie so gross.
MAX_GROESSE = 32 * 1024 * 1024
#: Hinter diesem Trennzeichen beginnt der naechste Text.
_TRENNER = "\n"

LAENGE_ALLGEMEIN = 7 + 256 + 256 + 177
LAENGE_WINDOWS = LAENGE_ALLGEMEIN + 74 + 224 + 1282 + 129 + 34 + 33


# --- Zahlen aus Namen ------------------------------------------------------------

@lru_cache(maxsize=65536)
def murmur(text: str) -> int:
    """MurmurHash3 (32 Bit, mit Vorzeichen): macht aus einem Namen eine feste Zahl."""
    daten = text.encode("utf-8", "surrogatepass")
    maske, h = 0xFFFFFFFF, 0
    ende = len(daten) & ~3
    for i in range(0, ende, 4):
        k = int.from_bytes(daten[i:i + 4], "little") * 0xCC9E2D51 & maske
        k = (k << 15 | k >> 17) * 0x1B873593 & maske
        h ^= k
        h = ((h << 13 | h >> 19) & maske) * 5 + 0xE6546B64 & maske
    if rest := daten[ende:]:
        k = int.from_bytes(rest, "little") * 0xCC9E2D51 & maske
        h ^= (k << 15 | k >> 17) * 0x1B873593 & maske
    h ^= len(daten)
    h = (h ^ h >> 16) * 0x85EBCA6B & maske
    h = (h ^ h >> 13) * 0xC2B2AE35 & maske
    h ^= h >> 16
    return h - (1 << 32) if h >> 31 else h


def _faecher(paare: Iterable[tuple[str, float]], zahl: int, vorzeichen: bool = True) -> list[float]:
    """Verteilt Namen mit Werten auf feste Faecher."""
    fertig = [0.0] * zahl
    for name, wert in paare:
        if wert:
            h = murmur(name)
            fertig[abs(h) % zahl] += wert if h >= 0 or not vorzeichen else -wert
    return fertig


# --- Texte -----------------------------------------------------------------------

_TEXTE = re.compile(rb"[\x20-\x7f]{5,}")
#: Name im Datensatz -> gesuchter Text (klein geschrieben, wenn Gross/Klein egal ist).
_KLEIN = {
    "html": "html", "javascript": "javascript", "<script": "<script", "onlick": "onclick",
    "powershell": "powershell", "get": "get /", "post": "post /", "http": "http/",
    "http://": "http://", "https://": "https://", "ftp": "ftp:", "useragent": "user-agent",
    "cookie": "cookie", "internet": "internet", "download": "download", "connect": "connect",
    "base64": "base64", "encode": "encode", "decode": "decode", "cache": "cache",
    "certificate": "certificate", "clip" "board": "clip" "board", "command": "command",
    "create": "create", "debug": "debug", "delete": "delete", "desktop": "desktop",
    "directory": "directory", "disk": "disk", "environment": "environment", "enum": "enum",
    "exit": "exit", "file": "file", "hostname": "hostname", "install": "install",
    "hidden": "hidden", "keyboard": "keyboard", "memory": "memory", "module": "module",
    "mutex": "mutex", "password": "password", "privilege": "privilege", "process": "process",
    "remote": "remote", "resource": "resource", "security": "security", "service": "service",
    "shell": "shell", "snapshot": "snapshot", "system": "system", "thread": "thread",
    "token": "token", "wallet": "wallet", "window": "window",
}
_GENAU = {
    "dos_msg": "!This program ", "/dev/": "/dev/", "/proc/": "/proc/", "/bin/": "/bin/",
    "/usr/": "/usr/", "/tmp/": "/tmp/", "/URI": "/URI", "/FlateDecode": "/FlateDecode",  # noqa: S108
    "/EmbeddedFile": "/EmbeddedFile", "Invoke-Expression": "Invoke-Expression",
    "Invoke-Command": "Invoke-Command", "Start-process": "Start-process", "crypt": "crypt",
}
_AUSDRUCK = {name: re.compile(muster) for name, muster in {
    "url": r"\b(?:http|https|ftp)://[a-zA-Z0-9\-._~:?#\[\]@!$&'()*+,;=]+",
    "ipv4_addr": r"\b(?:(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\.){3}"
                 r"(?:25[0-5]|2[0-4][0-9]|[01]?[0-9][0-9]?)\b",
    "ipv6_addr": r"\b(?:[A-Fa-f0-9]{1,4}:){7}[A-Fa-f0-9]{1,4}\b|\b(?:[A-Fa-f0-9]{1,4}:){1,7}:\b|"
                 r"\b:[A-Fa-f0-9]{1,4}(?::[A-Fa-f0-9]{1,4}){1,6}\b",
    "mac_addr": r"\b(?:[0-9A-Fa-f]{2}[:-]){5}(?:[0-9A-Fa-f]{2})\b",
    "btc_wallet": r"[13][a-km-zA-HJ-NP-Z1-9]{25,34}", "file_path": r"\bC:/",
    "registry_key": r"\b(?:KHEY_|KHLM|HKCU)",
    # Der Punkt steht im Datensatz fuer ein beliebiges Zeichen.
    ".click(": r"(?i:.click)",
    # Und das "/" am Ende heisst dort: ein "9" oder mehrere, dann ein Schraegstrich.
    "base64string": r"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/",
}.items()}
_NAMEN = sorted([*_KLEIN, *_GENAU, *_AUSDRUCK, "email_addr"])


def _zeilen_mit(text: str, gesucht: str) -> int:
    """In wie vielen Zeilen ein Text steht."""
    zahl, ort = 0, text.find(gesucht)
    while ort >= 0:
        zahl += 1
        ort = text.find(_TRENNER, ort)
        if ort < 0:
            break
        ort = text.find(gesucht, ort)
    return zahl


def _zeilen_mit_ausdruck(text: str, ausdruck: re.Pattern[str]) -> int:
    zahl, ort = 0, 0
    while treffer := ausdruck.search(text, ort):
        zahl += 1
        ort = text.find(_TRENNER, treffer.end())
        if ort < 0:
            break
    return zahl


def _texte(daten: bytes) -> dict[str, Any]:
    alle = _TEXTE.findall(daten)
    zusammen = b"\n".join(alle)
    zaehler = Counter(zusammen)
    del zaehler[10]
    summe = sum(zaehler.values())
    entropie = -sum(n / summe * math.log2(n / summe) for n in zaehler.values()) if summe else 0.0
    text = zusammen.decode("ascii", "replace")
    klein = text.lower()
    funde = {n: _zeilen_mit(klein, t) for n, t in _KLEIN.items()}
    funde.update((n, _zeilen_mit(text, t)) for n, t in _GENAU.items())
    funde.update((n, _zeilen_mit_ausdruck(text, a)) for n, a in _AUSDRUCK.items())
    funde["email_addr"] = funde["mac_addr"]  # So steht es im Datensatz.
    return {"numstrings": len(alle), "avlength": summe / len(alle) if alle else 0,
            "printabledist": [zaehler[32 + i] for i in range(96)], "printables": summe,
            "entropy": entropie, "string_counts": {n: z for n, z in funde.items() if z}}


# --- Bytes -----------------------------------------------------------------------

_HALBE = bytes(b >> 4 for b in range(256))


def _entropie(zaehler: Iterable[int], summe: int) -> float:
    return -sum(n / summe * math.log2(n / summe) for n in zaehler if n)


def _byte_entropie(daten: bytes) -> list[int]:
    """Welche Bytes in ordentlichen und welche in zufaelligen Bereichen stehen."""
    fertig = [0] * 256
    flach = daten.translate(_HALBE)
    zeichen = [bytes([i]) for i in range(16)]

    def dazu(zahlen: list[int]) -> None:
        # Der Datensatz teilt immer durch 2048, auch wenn die Datei kuerzer ist.
        fach = min(int(-sum(n / 2048 * math.log2(n / 2048) for n in zahlen if n) * 4), 15)
        for i, n in enumerate(zahlen):
            fertig[16 * fach + i] += n

    if len(daten) < 2048:
        dazu([flach.count(z) for z in zeichen])
        return fertig
    davor: list[int] | None = None
    for ort in range(0, len(flach) - 1023, 1024):
        stueck = flach[ort:ort + 1024]
        jetzt = [stueck.count(z) for z in zeichen]
        if davor is not None:
            dazu([a + b for a, b in zip(davor, jetzt, strict=True)])
        davor = jetzt
    return fertig


# --- Windows-Programme ---------------------------------------------------------------

_MASCHINEN = (0, 0x14C, 0x162, 0x166, 0x168, 0x169, 0x184, 0x1A2, 0x1A3, 0x1A4, 0x1A6, 0x1A8, 0x1C0,
              0x1C2, 0x1C4, 0x1D3, 0x1F0, 0x1F1, 0x200, 0x266, 0x284, -1, 0x366, 0x466, 0x520, 0xCEF,
              0xEBC, 0x5032, 0x5064, 0x5128, 0x6232, 0x6264, 0x8664, 0x9041, 0xAA64, 0xC0EE)
_UMGEBUNG = (0, 1, 2, 3, 5, 7, 8, 9, 10, 11, 12, 13, 14, 16)
#: Reihenfolge der Merkmale im Datensatz -> Bit im Kopf des Programms.
_KOPFBITS = (0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x40, 0x80, 0x100, 0x200, 0x400, 0x800, 0x1000, 0x2000,
             0x4000, 0x8000)
_DLLBITS = (0x20, 0x40, 0x80, 0x100, 0x200, 0x400, 0x800, 0x1000, 0x2000, 0x4000, 0x8000)
_TEILBITS = {
    "TYPE_NO_PAD": 0x8, "CNT_CODE": 0x20, "CNT_INITIALIZED_DATA": 0x40,
    "CNT_UNINITIALIZED_DATA": 0x80, "LNK_OTHER": 0x100, "LNK_INFO": 0x200, "LNK_REMOVE": 0x800,
    "LNK_COMDAT": 0x1000, "NO_DEFER_SPEC_EXC": 0x4000, "GPREL": 0x8000, "MEM_FARDATA": 0x8000,
    "MEM_PURGEABLE": 0x20000, "MEM_16BIT": 0x20000, "MEM_LOCKED": 0x40000,
    "MEM_PRELOAD": 0x80000, "LNK_NRELOC_OVFL": 0x1000000, "MEM_DISCARDABLE": 0x2000000,
    "MEM_NOT_CACHED": 0x4000000, "MEM_NOT_PAGED": 0x8000000, "MEM_SHARED": 0x10000000,
    "MEM_EXECUTE": 0x20000000, "MEM_READ": 0x40000000, "MEM_WRITE": 0x80000000,
}
_WAHL = ("MajorImage MinorImage MajorLinker MinorLinker MajorOS MinorOS MajorSub MinorSub SizeOfCode "
         "SizeOfHeaders SizeOfImage SizeOfInit SizeOfUninit StackReserve StackCommit HeapReserve "
         "HeapCommit EntryPoint BaseOfCode ImageBase SectionAlignment CheckSum Rvas").split()


def _teilname(teil: Teil) -> str:
    return teil.name.strip(b"\0").decode("utf-8", "ignore").lower()


def _teil_entropie(daten: bytes) -> float:
    return _entropie(Counter(daten).values(), len(daten)) if daten else 0.0


def _zusatz(p: Windows, daten: bytes) -> int:
    """Ab wo der Datensatz den Rest als Anhang zaehlt -- eine Unterschrift gehoert dort dazu."""
    enden = [t.ort + t.groesse for t in p.teile]
    for nr, (adresse, groesse) in enumerate(p.verzeichnisse):
        if nr != 4 and (ort := ort_im_bild(p, daten, adresse)) is not None:
            enden.append(ort + groesse)
    return max((e for e in enden if e <= len(daten)), default=0) or len(daten)


def _windows(p: Windows, daten: bytes) -> dict[str, Any]:
    teile = []
    for t in p.teile:
        anfang = t.ort if p.wahl["FileAlignment"] < 0x200 else t.ort & ~0x1FF
        teile.append({
            "name": _teilname(t), "size": t.groesse, "vsize": t.groesse_im_speicher,
            "entropy": _teil_entropie(daten[anfang:anfang + t.groesse]),
            "size_ratio": t.groesse / len(daten),
            "vsize_ratio": t.groesse / max(t.groesse_im_speicher, 1),
            "props": [n for n, bit in _TEILBITS.items() if t.merkmale & bit]})
    start = ""
    for t in p.teile:
        if t.adresse <= p.startadresse < t.adresse + max(t.groesse, t.groesse_im_speicher):
            start = _teilname(t)
    if not start:
        start = next((_teilname(t) for t in p.teile if t.ausfuehrbar and _teilname(t)), "")
    zusatz = daten[_zusatz(p, daten):]
    return {
        "kopf": p, "section": {
            "entry": start, "sections": teile,
            "overlay": {"size": len(zusatz), "size_ratio": len(zusatz) / len(daten),
                        "entropy": _teil_entropie(zusatz)}},
        "imports": p.importe, "exports": p.exporte, "richheader": p.rich}


def _kopf_werte(p: Windows) -> list[float]:
    maschine, teile, zeit, tafel, symbole, wahl, merkmale = p.kopf
    werte: list[float] = [zeit, teile, symbole, wahl, tafel]
    werte.append(_MASCHINEN.index(maschine) if maschine in _MASCHINEN else 0)
    umgebung = p.wahl["Subsystem"]
    werte.append(_UMGEBUNG.index(umgebung) if umgebung in _UMGEBUNG else 0)
    werte += [p.wahl[n] for n in _WAHL]
    werte += [float(bool(merkmale & bit)) for bit in _KOPFBITS]
    werte += [float(bool(p.wahl["DllChar"] & bit)) for bit in _DLLBITS]
    return [*werte, *p.dos[:14], p.dos[18], p.dos[19], p.dos[30]]


def _kopf_werte_roh(roh: dict[str, Any]) -> list[float]:
    """Dieselben Werte aus dem Datensatz, in dem Namen statt Zahlen stehen."""
    from .merkmale_namen import DLL, KOPF, MASCHINEN, UMGEBUNG

    c, o, d = roh["coff"], roh["optional"], roh["dos"]
    werte = [c["timestamp"], c["number_of_sections"], c["number_of_symbols"],
             c["sizeof_optional_header"], c["pointer_to_symbol_table"],
             MASCHINEN.get(c["machine"], 0), UMGEBUNG.get(o["subsystem"], 0)]
    werte += [o[n] for n in (
        "major_image_version minor_image_version major_linker_version minor_linker_version "
        "major_operating_system_version minor_operating_system_version major_subsystem_version "
        "minor_subsystem_version sizeof_code sizeof_headers sizeof_image sizeof_initialized_data "
        "sizeof_uninitialized_data sizeof_stack_reserve sizeof_stack_commit sizeof_heap_reserve "
        "sizeof_heap_commit address_of_entrypoint base_of_code image_base section_alignment "
        "checksum number_of_rvas_and_sizes").split()]
    werte += [float(n in c["characteristics"]) for n in KOPF]
    werte += [float(n in o["dll_characteristics"]) for n in DLL]
    return [*werte, *(d[n] for n in (
        "e_magic e_cblp e_cp e_crlc e_cparhdr e_minalloc e_maxalloc e_ss e_sp e_csum e_ip e_cs "
        "e_lfarlc e_ovno e_oemid e_oeminfo e_lfanew").split())]


def _teile_werte(roh: dict[str, Any]) -> list[float]:
    teile, zusatz = roh["sections"], roh["overlay"]
    entropien = [t["entropy"] for t in teile] + [zusatz["entropy"], 0]
    anteile = [t["size_ratio"] for t in teile] + [zusatz["size_ratio"], 0]
    breite = [t["vsize_ratio"] for t in teile] + [0]
    werte: list[float] = [
        len(teile), sum(not t["size"] for t in teile), sum(not t["name"] for t in teile),
        sum("MEM_READ" in t["props"] and "MEM_EXECUTE" in t["props"] for t in teile),
        sum("MEM_WRITE" in t["props"] for t in teile), max(entropien), min(entropien),
        max(anteile), min(anteile), max(breite), min(breite)]
    for was in ("size", "vsize", "entropy"):
        werte += _faecher(((t["name"], t[was]) for t in teile), 50)
    werte += _faecher(((f"{t['name']}:{m}", 1) for t in teile for m in t["props"]), 50)
    werte += _faecher([(roh["entry"], 1)], 10)
    return [*werte, zusatz["size"], zusatz["size_ratio"], zusatz["entropy"]]


def _import_werte(importe: dict[str, list[str]]) -> list[float]:
    if not importe:
        return [0.0] * 1282
    bibliotheken = {b.lower() for b in importe}
    alle = [f"{b.lower()}:{f}" for b, liste in importe.items() for f in liste]
    return [len(alle), len(bibliotheken), *_faecher(((b, 1) for b in bibliotheken), 256, False),
            *_faecher(((a, 1) for a in alle), 1024, False)]


def _verzeichnis_werte(p: Windows) -> list[float]:
    werte = [0.0] * 34
    # Der Datensatz laesst das letzte Verzeichnis weg.
    for i, (adresse, groesse) in enumerate(p.verzeichnisse[:-1]):
        werte[2 * i], werte[2 * i + 1] = groesse, adresse
    werte[32] = float(p.verschiebbar)  # Platz 33 (dynamische Verschiebung) bleibt leer.
    return werte


def _verzeichnis_werte_roh(roh: list[dict[str, Any]]) -> list[float]:
    from .merkmale_namen import VERZEICHNISSE

    werte = [0.0] * 34
    if roh:
        for eintrag in roh[1:-1]:
            i = VERZEICHNISSE.index(eintrag["name"])
            werte[2 * i], werte[2 * i + 1] = eintrag["size"], eintrag["virtual_address"]
        werte[32] = roh[0]["has_relocs"]
    return werte


# --- Zusammensetzen -----------------------------------------------------------------

def messen(daten: bytes, programm: Windows | None = None) -> dict[str, Any]:
    """Die Beschreibung einer Datei, aufgebaut wie im Datensatz."""
    zaehler = Counter(daten)
    roh: dict[str, Any] = {
        "general": {"size": len(daten), "entropy": _entropie(zaehler.values(), len(daten)),
                    "is_pe": int(programm is not None),
                    "start_bytes": [daten[i] if len(daten) > i else 0 for i in range(4)]},
        "histogram": [zaehler[b] for b in range(256)], "byteentropy": _byte_entropie(daten),
        "strings": _texte(daten)}
    if programm is not None:
        roh.update(_windows(programm, daten))
    return roh


def vektor(roh: dict[str, Any], windows: bool) -> array[float]:
    """Macht aus der Beschreibung die Zahlenreihe, die das Modell liest."""
    g, s = roh["general"], roh["strings"]
    werte: list[float] = [g["size"], g["entropy"], g["is_pe"], *g["start_bytes"]]
    for was in ("histogram", "byteentropy"):
        summe = sum(roh[was]) or 1
        werte += [n / summe for n in roh[was]]
    teiler = s["printables"] or 1
    funde = s["string_counts"]
    werte += [s["numstrings"], s["avlength"], s["printables"],
              *(n / teiler for n in s["printabledist"]), s["entropy"],
              *(funde.get(n, 0) for n in _NAMEN)]
    if not windows:
        return array("f", werte)
    kopf = roh.get("kopf")
    if kopf is not None:
        werte += _kopf_werte(kopf)
    else:
        werte += _kopf_werte_roh(roh["header"]) if roh.get("header") else [0.0] * 74
    werte += _teile_werte(roh["section"]) if roh.get("section") else [0.0] * 224
    werte += _import_werte(roh.get("imports") or {})
    exporte = roh.get("exports") or []
    werte += [128.0, *_faecher(((e, 1) for e in exporte), 128)] if exporte else [0.0] * 129
    werte += _verzeichnis_werte(kopf) if kopf is not None else _verzeichnis_werte_roh(
        roh.get("datadirectories") or [])
    rich = roh.get("richheader") or []
    if rich:
        werte += [len(rich) // 2,
                  *_faecher(((str(rich[i]), rich[i + 1]) for i in range(0, len(rich) - 1, 2)), 32)]
    else:
        werte += [0.0] * 33
    return array("f", werte)

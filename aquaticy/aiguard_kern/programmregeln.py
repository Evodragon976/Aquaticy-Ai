"""Anzeichen in Programmen fuer Windows und Linux: Aufbau, benutzte Funktionen und Texte."""

from __future__ import annotations

import math
import re

from .befund import Hinweis
from .programme import Linux, Windows

H = Hinweis


def entropie(daten: bytes) -> float:
    """0 bis 8. Ueber 7,2 ist Inhalt gepackt oder verschluesselt."""
    if not daten:
        return 0.0
    n = len(daten)
    return -sum(z / n * math.log2(z / n) for b in range(256) if (z := daten.count(b)))


#: Programme, mit denen Einbrecher arbeiten. Sie stehen im Klartext darin. Die Woerter vorn
#: entscheiden schnell, ob sich die genaue Suche lohnt.
_WERKZEUGE = [(w.encode().split(b"|"), re.compile(m, re.IGNORECASE), n, de, en) for w, m, n, de, en in (
    ("sekurlsa|lsadump|gentilkiwi|mimikatz", rb"sekurls[a]::|lsadum[p]::|gentilkiwi|mimikatz",
     "Passwortdieb", "Das Programm stiehlt Passwörter aus Windows.",
     "The program steals passwords from Windows."),
    ("vssadmin|shadowcopy|recoveryenabled| encrypted",
     rb"vssadmin(?:\.exe)?\s+delete\s+shadows|wmic(?:\.exe)?\s+shadowcopy\s+delete|"
     rb"bcdedit[^\0]{0,60}recoveryenabled\s+no|your (?:files|documents)[^\0]{0,60}(?:have been|are|were) "
     rb"encrypted", "Erpresser", "Das Programm löscht Sicherungen oder verlangt Lösegeld.",
     "The program deletes backups or demands a ransom."),
    ("beacon.|reflectiveloader@|msagent_|cobalt strike|cobaltstrike",
     rb"beacon\.(?:x64|x86)\.dll|beacon\.dll|reflectiveloader@|\\\\\.\\pipe\\msagent_|cobalt ?strike",
     "Hintertür", "Das Programm ist eine bekannte Hintertür.", "The program is a known back door."),
    ("stratum+|--donate-leve|xmrig|cryptonight",
     rb"stratum\+(?:tcp|ssl)://|--donate-leve[l]|xmrig[/ ]\d|cryptonight", "Schürfer",
     "Das Programm berechnet heimlich Kryptogeld.", "The program secretly mines cryptocurrency."),
    ("wallet.dat|logins.json|key4.db",
     rb"\\User Data[\s\S]{0,20000}(?:Opera|Yandex|Brave|Vivaldi)[\s\S]{0,20000}(?:wallet\.dat|"
     rb"logins\.json|key4\.db)", "Datendieb",
     "Das Programm sucht gespeicherte Passwörter in vielen Browsern.",
     "The program looks for saved passwords in many browsers."),
)]
_BOTNETZ_WORTE = (b"busybox ", b"lzrd", b"dvrhelper", b"watchdog", b"deviceupgrade_1", b"gponform",
                  b"/hnap1/", b"loligang", b"khserverhacker", b"pong!")
_BOTNETZ = re.compile(
    rb"/bin/busybox (?:MIRAI|[A-Z]{4,8})\b|\bLZRD\b|dvrHelper|/dev/(?:misc/)?watchdog[\s\S]{0,4000}"
    rb"(?:/proc/net/tcp|GETLOCALIP)|/ctrlt/DeviceUpgrade_1|/GponForm/diag_Form|"
    rb"/HNAP1/[\s\S]{0,2000}SOAPAction|loligang|\bKHserverHACKER\b|\bPONG![\s\S]{0,800}GETLOCALIP")


def _werkzeuge(daten: bytes, klein: bytes) -> list[Hinweis]:
    return [H(name, 100, de, en) for worte, muster, name, de, en in _WERKZEUGE
            if any(w in klein for w in worte) and muster.search(daten)]


_VERDACHT = {
    "fremder Speicher": {"WriteProcessMemory", "Virtual" "AllocEx", "CreateRemoteThread",
                         "NtUnmapViewOfSection", "ZwUnmapViewOfSection", "SetThreadContext",
                         "NtWriteVirtualMemory", "QueueUserAPC", "RtlCreateUserThread"},
    "Tastatur": {"GetAsync" "KeyState", "SetWindows" "HookExA", "SetWindows" "HookExW", "GetKeyState",
                 "GetRawInputData"},
    "Netz": {"URLDownloadToFileA", "URLDownloadToFileW", "InternetOpenUrlA", "InternetOpenUrlW",
             "WinHttpOpenRequest", "HttpSendRequestA", "HttpSendRequestW", "InternetReadFile"},
}


def _teilname(roh: bytes) -> str:
    return roh.rstrip(b"\0").decode("latin-1")


def windows(p: Windows, daten: bytes, klein: bytes) -> list[Hinweis]:
    """``klein``: dieselbe Datei in Kleinbuchstaben."""
    fertig = _werkzeuge(daten, klein)
    funktionen = {f.rpartition(":")[2] for f in p.funktionen}
    spritzen = funktionen & _VERDACHT["fremder Speicher"]
    if {"WriteProcessMemory", "SetThreadContext"} <= spritzen or (
            {"WriteProcessMemory", "Virtual" "AllocEx", "CreateRemoteThread"} <= spritzen):
        fertig.append(H("Einschleusen", 45, "Das Programm kann sich in andere Programme einschleusen.",
                        "The program can inject itself into other programs."))
    if funktionen & _VERDACHT["Netz"] and funktionen & {"WinExec", "ShellExecuteA", "ShellExecuteW",
                                                       "CreateProcessA", "CreateProcessW"} and (
            len(funktionen) < 60):
        fertig.append(H("Nachlader", 35, "Das kleine Programm lädt etwas nach und startet es.",
                        "This small program downloads something and runs it."))
    # Aufbau
    namen = [_teilname(t.name) for t in p.teile]
    gepackt = next((n for n in namen if re.match(r"UPX\d|\.aspack|\.adata|\.vmp\d|\.themida|\.enigma|"
                                                 r"\.MPRESS\d|\.petite|\.nsp\d|\.boom|pec\d", n)), "")
    if gepackt:
        fertig.append(H("Verpackt", 20, f"Das Programm ist verpackt („{gepackt}“). So lässt sich "
                        "sein Inhalt schwer prüfen.",
                        f"The program is packed (“{gepackt}”), which makes it hard to inspect."))
    if any(t.ausfuehrbar and t.beschreibbar and t.groesse for t in p.teile):
        fertig.append(H("SchreibbarerCode", 10, "Der Programmcode verändert sich selbst.",
                        "The program code changes itself."))
    start = next((t for t in p.teile if t.adresse <= p.startadresse
                  < t.adresse + max(t.groesse, t.groesse_im_speicher)), None)
    if start is not None and p.teile and start is p.teile[-1] and len(p.teile) > 2 and (
            start.ausfuehrbar and start.beschreibbar):
        fertig.append(H("StartAmEnde", 30, "Der Start liegt im letzten, veränderbaren Teil. So hängen "
                        "sich Viren an Programme.",
                        "It starts in its last, writable part. That is how viruses attach themselves."))
    if not p.funktionen and not p.dotnet and p.teile:
        fertig.append(H("OhneFunktionen", 15, "Das Programm verrät nicht, welche Funktionen es nutzt.",
                        "The program does not reveal which functions it uses."))
    zusatz = daten[p.zusatz:]
    if len(zusatz) > 4096 and zusatz.count(0) > len(zusatz) * 0.98 and len(zusatz) > 50_000_000:
        fertig.append(H("Aufgeblasen", 45, "Das Programm ist mit Nullen aufgeblasen, damit "
                        "Virenscanner es auslassen.",
                        "The program is inflated with zeros so antivirus tools skip it."))
    return fertig


def linux(p: Linux, daten: bytes, klein: bytes) -> list[Hinweis]:
    fertig = _werkzeuge(daten, klein)
    if any(w in klein for w in _BOTNETZ_WORTE) and _BOTNETZ.search(daten):
        fertig.append(H("Botnetz", 100, "Das Programm macht Geräte zu Teilen eines Botnetzes.",
                        "The program turns devices into parts of a botnet."))
    if b"UPX!" in daten[:4096] or b"UPX!" in daten[-1024:]:
        fertig.append(H("Verpackt", 30, "Das Programm ist verpackt (UPX). So lässt sich sein Inhalt "
                        "schwer prüfen.", "The program is packed (UPX), which makes it hard to "
                        "inspect."))
    elif not p.teile and p.fest and len(daten) > 4096 and entropie(daten[:1 << 20]) > 7.2:
        fertig.append(H("Verpackt", 40, "Das Programm ist verpackt und verrät nichts über sich.",
                        "The program is packed and reveals nothing about itself."))
    if b"/etc/ld.so.preload" in daten and b"\0dlsym\0" in daten and (
            b"\0readdir\0" in daten or b"\0readdir64\0" in daten):
        fertig.append(H("Tarnkappe", 70, "Das Programm versteckt Dateien vor dem System (Rootkit).",
                        "The program hides files from the system (rootkit)."))
    return fertig

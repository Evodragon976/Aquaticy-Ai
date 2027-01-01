"""Prueft Skripte: PowerShell, JavaScript, VBScript, Batch, Shell, Python, PHP und Verwandte.

Angreifer verstecken ihre Befehle. Deshalb macht :func:`entschleiern` sie zuerst wieder lesbar
(Base64, Zeichennummern, zerstueckelte Texte), und die Merkmale gelten fuer beide Fassungen.
Ein einzelnes Merkmal steht oft auch in harmlosen Skripten; erst die Summe zaehlt.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import math
import re
import zlib
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from .befund import Hinweis
from .typen import als_text, endung

#: Von riesigen Skripten zaehlen Anfang und Ende. Echte Schadskripte sind winzig; manche werden
#: mit Muell aufgeblasen, damit ein Virenscanner sie auslaesst -- der Befehl steht dann am Rand.
MAX_TEXT = 1536 * 1024

_NACH_ENDUNG = {
    **dict.fromkeys(("ps1", "psm1", "psd1"), "ps"), **dict.fromkeys(("js", "jse", "mjs", "cjs"), "js"),
    **dict.fromkeys(("vbs", "vbe", "vba", "vb", "bas", "cls", "frm", "asp"), "vbs"),
    **dict.fromkeys(("bat", "cmd"), "bat"),
    **dict.fromkeys(("sh", "bash", "zsh", "ksh", "command"), "sh"),
    **dict.fromkeys(("py", "pyw"), "py"), **dict.fromkeys(("php", "phtml"), "php"),
    **dict.fromkeys(("hta", "wsf", "sct", "wsh", "xsl"), "hta"), "url": "url", "desktop": "desktop",
    "service": "desktop", "reg": "reg", "inf": "inf", "settingcontent-ms": "url",
    "library-ms": "url", "au3": "au3", "ahk": "au3", "jsp": "jsp", "aspx": "jsp",
}


def sprache(text: str, name: str) -> str:
    """Welche Sprache ein Skript spricht -- an Endung, erster Zeile oder typischen Woertern."""
    if art := _NACH_ENDUNG.get(endung(name)):
        return art
    kopf = text[:4000]
    if m := re.match(r"\ufeff?#!\s*(\S+)(?:\s+(\S+))?", kopf):
        wer = (m[1] + " " + (m[2] or "")).lower()
        for teil, art in (("python", "py"), ("node", "js"), ("pwsh", "ps"), ("php", "php"),
                          ("perl", "pl"), ("ruby", "rb"), ("sh", "sh")):
            if teil in wer:
                return art
    for muster, art in _RATEN:
        if muster.search(kopf):
            return art
    return ""


_RATEN = [(re.compile(m, re.IGNORECASE | re.MULTILINE), a) for m, a in (
    (r"^\s*@echo off|^\s*setlocal\b|^\s*rem ", "bat"), (r"<\?php\b|<\?=", "php"),
    (r"\b(?:function\s+[A-Z]\w+-\w+|\$env:|\[System\.\w+|param\s*\(\s*\[|new-object\s)", "ps"),
    (r"\bon error resume next\b|\bset \w+\s*=\s*createobject\(|^\s*dim \w+", "vbs"),
    (r"<hta:application|<job\b|<scriptlet", "hta"),
    (r"^\s*(?:import \w+|from \w[\w.]* import )", "py"),
    (r"\bactivexobject\(|\bwscript\.|\b(?:var|let|const) \w+\s*=|=>\s*\{|\bfunction\s*\(", "js"),
    (r"^\[InternetShortcut\]", "url"), (r"^\[Desktop Entry\]", "desktop"),
    (r"^Windows Registry Editor", "reg"))]


# --- Verstecktes lesbar machen --------------------------------------------------

_B64 = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")
_ZAHLEN = re.compile(r"(?:\b(?:0x[0-9a-f]{1,4}|\d{1,5})\s*[,;]\s*){11,}(?:0x[0-9a-f]{1,4}|\d{1,5})",
                     re.IGNORECASE)
_CHR = re.compile(r"(?:(?:\bchrw?|\[char\]|\bchr\$)\s*\(?\s*(?:&h)?[0-9a-f]{1,5}\s*\)?\s*[&+.,]?\s*"
                  r"(?:_\s*\r?\n\s*)?){4,}", re.IGNORECASE)
_FLUCHT = re.compile(r"(?:\\x[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|%[0-9a-fA-F]{2}|%u[0-9a-fA-F]{4}"
                     r"|\\[0-3][0-7]{2}){6,}")
_HEX = re.compile(r"\b(?:[0-9a-fA-F]{2}){24,}\b")


def _lesbar(roh: bytes) -> str:
    """Text oder nichts: Zufaellige Bytes helfen niemandem weiter."""
    if len(roh) < 6:
        return ""
    if roh[1::2].count(0) > len(roh) // 2 * 0.8:
        text = roh.decode("utf-16-le", "replace")
    else:
        text = roh.decode("latin-1")
    gut = sum(32 <= ord(c) < 127 or c in "\r\n\t" for c in text)
    return text if gut > len(text) * 0.85 else ""


def _entpackt(roh: bytes) -> bytes:
    for art in (31, 15, -15):
        try:
            return zlib.decompressobj(art).decompress(roh, MAX_TEXT)
        except zlib.error:
            continue
    return b""


def _aus_base64(text: str) -> Iterator[str]:
    for nr, treffer in enumerate(_B64.finditer(text)):
        if nr > 200:
            return
        roh = treffer[0]
        roh = roh[:len(roh) // 4 * 4] if not roh.endswith("=") else roh
        try:
            daten = base64.b64decode(roh, validate=True)
        except (binascii.Error, ValueError):
            continue
        yield _lesbar(daten) or _lesbar(_entpackt(daten)) or (
            "\x01PROGRAMM\x01" if daten[:2] == b"MZ" or daten[:4] == b"\x7fELF" else "")


def _zeichen(nummern: Iterable[str]) -> str:
    werte = []
    for n in nummern:
        try:
            wert = int(n, 16) if n.lower().startswith(("0x", "&h")) else int(n)
        except ValueError:
            continue
        werte.append(wert)
    return "".join(chr(w) for w in werte if 9 <= w < 0xD800)


def _schicht(text: str) -> str:
    """Eine Runde Entschleiern. Gibt nur zurueck, was neu ist."""
    neu = list(_aus_base64(text))
    for treffer in _CHR.finditer(text):
        neu.append(_zeichen(re.findall(r"(?:&h[0-9a-f]+|0x[0-9a-f]+|\d+)", treffer[0], re.I)))
    for treffer in _ZAHLEN.finditer(text):
        kandidat = _zeichen(re.findall(r"0x[0-9a-fA-F]+|\d+", treffer[0]))
        if kandidat.startswith("MZ"):
            neu.append("\x01PROGRAMM\x01")
        elif sum(32 <= ord(c) < 127 for c in kandidat) > len(kandidat) * 0.9:
            neu.append(kandidat)
    for treffer in _FLUCHT.finditer(text):
        stueck = re.sub(r"\\x([0-9a-fA-F]{2})|\\u([0-9a-fA-F]{4})|%u([0-9a-fA-F]{4})"
                        r"|%([0-9a-fA-F]{2})", lambda m: chr(int(next(g for g in m.groups() if g), 16)),
                        treffer[0])
        neu.append(re.sub(r"\\([0-3][0-7]{2})", lambda m: chr(int(m[1], 8)), stueck))
    for nr, treffer in enumerate(_HEX.finditer(text)):
        if nr > 100:
            break
        roh = bytes.fromhex(treffer[0])
        neu.append("\x01PROGRAMM\x01" if roh[:2] == b"MZ" else _lesbar(roh))
    for treffer in re.finditer(r"strreverse\s*\(\s*\"((?:[^\"]|\"\"){4,})\"", text, re.I):
        neu.append(treffer[1].replace('""', '"')[::-1])
    if "rot13" in text or "rot_13" in text:
        neu += [codecs.encode(t, "rot13") for t in re.findall(r"[\"']([^\"']{20,})[\"']", text)[:50]]
    return "\n".join(n for n in neu if n)


_STOERZEICHEN = re.compile(r"(?<=[A-Za-z])[\^`](?=[A-Za-z])|[A-Za-z]([\"'])\s*[+&]\s*\1[A-Za-z]")


def _geglaettet(text: str) -> str:
    """Entfernt Zeichen, die nur stoeren: ``p^o^w^e^r``, ``i`e`x``, ``'po'+'wer'``."""
    text = re.sub(r"(?<=\w)[\^`](?=\w)", "", text)
    for _ in range(3):
        neu = re.sub(r"([\"'])\s*[+&]\s*(?:_\s*\r?\n\s*)?\1", "", text)
        if neu == text:
            break
        text = neu
    return text


def entschleiern(text: str) -> tuple[str, str]:
    """Der geglaettete Text und alles, was in bis zu vier Schichten darin versteckt ist."""
    glatt = _geglaettet(text)
    fertig, offen = [], glatt
    for _ in range(4):
        offen = _schicht(offen)[:MAX_TEXT]
        if not offen.strip():
            break
        offen = _geglaettet(offen)
        fertig.append(offen)
    return glatt, "\n".join(fertig)[:MAX_TEXT]


# --- Merkmale ----------------------------------------------------------------

@dataclass(frozen=True)
class Merkmal:
    name: str
    punkte: int
    de: str
    en: str
    #: Eines dieser Woerter muss (klein geschrieben) vorkommen, sonst lohnt die Suche nicht.
    worte: tuple[str, ...]
    muster: re.Pattern[str] | None = None
    sprachen: frozenset[str] | None = None
    gruppe: str = ""


def _m(name: str, punkte: int, de: str, en: str, worte: str, muster: str = "", sprachen: str = "",
       gruppe: str = "") -> Merkmal:
    return Merkmal(name, punkte, de, en, tuple(worte.split("|")),
                   re.compile(muster, re.IGNORECASE) if muster else None,
                   frozenset(sprachen.split()) or None, gruppe)


#: Seiten und normale Programme nutzen vieles davon ehrlich. Darum die Sprachen.
_WINDOWS = "ps vbs bat hta js url reg inf au3"

# Einzelne Buchstaben stehen in den Mustern in Klammern ("mimikat[z]"). Das aendert nichts, nur
# faellt dieser Quelltext so nicht auf sich selbst herein. Darauf passt tests/test_eigenes.py auf.
MERKMALE = (
    # Eindeutig
    _m("Passwortdieb", 100, "Es enthält ein Werkzeug zum Stehlen von Passwörtern.",
       "It contains a tool for stealing passwords.",
       "sekurlsa|lsadump|mimikatz|comsvcs.dll",
       r"sekurls[a]::|lsadum[p]::|invoke-mimikat[z]|comsvcs\.dll[\s,#]+(?:minidump|#24)"),
    _m("Erpresser", 100, "Es löscht Sicherungen. Das tun Erpresser, bevor sie Dateien verschlüsseln.",
       "It deletes backups. Ransomware does this before encrypting files.",
       "vssadmin|shadowcopy|wbadmin|recoveryenabled|win32_shadowcopy",
       r"vssadmin(?:\.exe)?[\"\s]+(?:delete\s+shadows|resize\s+shadowstorage)|"
       r"shadowcopy\s+delete|wbadmin(?:\.exe)?\s+delete\s+(?:catalog|systemstatebackup)|"
       r"bcdedit[^\r\n]{0,80}recoveryenabled[\s\"]+no|win32_shadowcop[y][^\r\n]{0,80}delete"),
    _m("VirenschutzAus", 100, "Es schaltet den Virenschutz ab.", "It turns off the antivirus.",
       "mppreference|disableantispyware|amsi|windefend|disablerealtimemonitoring",
       r"set-mppreferenc[e][^\r\n]{0,120}-disable|add-mppreferenc[e][^\r\n]{0,60}-exclusion|"
       r"disableantispywar[e][^\r\n]{0,60}(?:1|dword:0*1)|amsi(?:utils|initfailed|scanbuffer|context)|"
       r"(?:sc|net)(?:\.exe)?\s+(?:stop|delete|config)\s+[\"']?windefend"),
    _m("Hintertür", 100, "Es öffnet eine Hintertür zu einem fremden Rechner.",
       "It opens a back door to another computer.",
       "/dev/tcp/|/bin/sh|/bin/bash|cmd.exe|tcpclient|pty.spawn|dup2",
       r"\b(?:ba|z|k|da)?sh\b[^\r\n]{0,40}\s-i\b[^\r\n]{0,60}/dev/(?:tcp|udp)/|"
       # Nur nachsehen, ob ein Port offen ist, tun viele Skripte. Boese wird es, wenn daraus Befehle kommen.
       r"/dev/(?:tcp|udp)/[^\s;|&>]+[^\r\n]{0,40}\s0[<>]&\s*\d|"
       r"(\d+)<>\s*[\"']?/dev/(?:tcp|udp)/[\s\S]{0,300}(?:\b(?:ba|z|k|da)?sh\b|while\s+read|\beval\b)"
       r"[^\r\n]{0,60}<&\s*\1|(\d+)<>\s*[\"']?/dev/(?:tcp|udp)/[\s\S]{0,300}<&\s*\2[^\r\n]{0,20}\|\s*"
       r"(?:while\s+read|(?:ba|z|k|da)?sh\b)|"
       r"\b(?:(?:ba|z|k|da)?sh|eval|source)\b[^\r\n]{0,40}<\s*/dev/(?:tcp|udp)/|"
       r"\bnc(?:at)?\b[^\r\n]{0,60}\s-e\s*(?:/bin/|cmd)|"
       r"dup2\(\s*\w+\.fileno\(\)[\s\S]{0,200}(?:/bin/(?:ba)?sh|pty\.spawn)|"
       r"mkfifo\s+\S+[^\r\n]{0,120}\|\s*(?:nc|ncat|openssl)\b|"
       r"tcpclient\([^)]{4,80}\)[\s\S]{0,600}(?:iex|invoke-expression)\b"),
    _m("FremdeBefehle", 100, "Windows soll ein Skript direkt aus dem Internet ausführen.",
       "It makes Windows run a script straight from the internet.",
       "regsvr32|rundll32|mshta|scrobj",
       r"regsvr32[^\r\n]{0,60}/i:\s*[\"']?(?:https?|ftp|\\\\)|rundll3[2][^\r\n]{0,40}javascript:|"
       r"mshta(?:\.exe)?[\"'\s]+(?:https?:|javascript:|vbscript:)", _WINDOWS + " sh py "),
    _m("Webshell", 100, "Es führt aus, was Fremde per Internet schicken.",
       "It runs whatever strangers send over the internet.",
       "$_post|$_get|$_request|$_cookie|request.getparameter|request.item|request(",
       r"(?:eval|assert|system|exec|shell_exec|passthru|popen|proc_open|create_function|"
       r"preg_replace)\s*\(\s*(?:@?\w+\s*\(\s*){0,4}@?\$_(?:post|get|request|cookie|server)\s*\[|"
       r"getruntime\(\)\s*\.exec\(\s*request\.getparameter|"
       r"eval\s*\(?\s*request(?:\.item)?\s*[\[(]", "php jsp vbs"),
    _m("Schürfer", 100, "Es lässt den Rechner heimlich Kryptogeld berechnen.",
       "It secretly mines cryptocurrency.",
       "stratum+|xmrig|coinhive|cryptonight|--donate-leve|minexmr",
       r"stratum\+(?:tcp|ssl)://|xmri[g][^\r\n]{0,100}(?:-o|--url|--donate-leve[l])|"
       r"coinhive\.(?:min\.)?(?:js|anonymous)|--donate-leve[l]"),
    _m("Forkbombe", 100, "Es legt den Rechner mit endlos vielen Programmen lahm.",
       "It freezes the computer with endless processes.", ":(){|%0|%0",
       r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}|%0\s*\|\s*%0", "sh bat"),
    _m("AllesLöschen", 100, "Es löscht alle Dateien auf dem Rechner.",
       "It deletes every file on the computer.", "rm -|format|del /|dd if=|remove-item",
       r"\brm\s+(?:-[a-z-]+\s+)*(?:--no-preserve-root\s+(?:-[a-z]+\s+)*/|-[rf]{2,}\s+/(?:\s|\*|;|$))|"
       r"\bdel\s+(?:/[a-z]\s+){2,}[\"']?(?:c:|%systemdrive%)\\?(?:\*|windows)|"
       r"\bformat(?:\.com)?\s+c:|dd\s+if=/dev/(?:zero|u?random)\s+of=/dev/(?:sd|nvme|hd|vd)|"
       r"remove-item[^\r\n]{0,60}[\"' ]c:\\(?:windows)?[\"'\\*][^\r\n]{0,40}-recurse",
       "sh bat ps vbs"),
    _m("Botnetz", 100, "Es holt Schadprogramme für viele Gerätearten. So verbreiten sich Botnetze.",
       "It fetches malware for many kinds of devices. That is how botnets spread.",
       "busybox|mips|arm7|tftp",
       r"(?:(?:wget|curl|tftp)[^\r\n;]{0,200}(?:mipsel|mpsl|arm[4567]|\bmips\b|\bsh4\b|m68k|\bppc\b)"
       r"[\s\S]{0,400}chmod[\s\S]{0,300}){2}", "sh "),
    # Starke Anzeichen
    _m("Nachlader", 70, "Es lädt etwas aus dem Internet und startet es sofort.",
       "It downloads something from the internet and runs it right away.",
       "iex|invoke-expression|downloadstring|downloaddata|downloadfile|xmlhttp|urldownloadtofile|"
       "winhttprequest|start-bitstransfer|start-process|invoke-webrequest|iwr ",
       r"(?:\biex\b|invoke-expression)[^\r\n]{0,300}(?:downloadstring|downloaddata|invoke-webrequest|"
       r"\biwr\b|\birm\b|invoke-restmethod)|(?:downloadstring|invoke-webrequest|\biwr\b|\birm\b|"
       r"invoke-restmethod)\b[^\r\n]{4,300}\|\s*(?:iex\b|invoke-expression)|"
       r"(?:downloadfile|start-bitstransfer|invoke-webrequest|\biwr\b)[\s\S]{0,600}(?:start-process|"
       r"invoke-item|\.run\b|shellexecute|\bstart\s|\.exec\b|rundll32|regsvr32)|"
       r"(?:xmlhttp|winhttprequest|urldownloadtofile)[\s\S]{0,4000}(?:savetofile|\.run\b|"
       r"shellexecute|\.exec\b|\bshell\s*\()", "ps vbs bat hta url reg inf au3", "nachlader"),
    _m("Nachlader", 100, "Es holt mit einem Windows-Werkzeug ein Programm und startet es.",
       "It uses a Windows tool to fetch a program and run it.", "certutil|bitsadmin",
       r"(?:bitsadmin[^\r\n]{0,60}/transfer|certutil[^\r\n]{0,60}-urlcache)[\s\S]{0,600}"
       r"(?:start-process|\.run\b|\bstart\s|rundll32|regsvr32|\.exe\s*(?:$|[\r\n&\"']))",
       _WINDOWS + " ", "nachlader"),
    _m("Nachlader", 70, "Es lädt etwas aus dem Internet und startet es sofort.",
       "It downloads something from the internet and runs it right away.", "urlopen|requests.get",
       r"\b(?:exec|eval)\s*\([^\r\n]{0,120}(?:urlopen|requests\.get|httpx\.get)\s*\(", "py",
       "nachlader"),
    _m("Nachlader", 70, "Es lädt etwas aus dem Internet und startet es sofort.",
       "It downloads something from the internet and runs it right away.", "activexobject|wscript",
       r"(?:xmlhttp|winhttp)[\s\S]{0,6000}[\"'](?:wscript\.shell|shell\.application|adodb\.stream)"
       r"[\"']|[\"'](?:wscript\.shell|shell\.application|adodb\.stream)[\"'][\s\S]{0,6000}(?:xmlhttp|"
       r"winhttp)|(?:\.run|\.exec|shellexecute)\s*\([^\r\n]{0,400}(?:downloadstring|downloadfile|"
       r"invoke-webrequest|bitsadmin|certutil)", "js", "nachlader"),
    _m("SpeicherAngriff", 100, "Es schreibt Programmcode direkt in den Arbeitsspeicher.",
       "It writes program code straight into memory.",
       "virtualallo|createthread|writeprocessmemory|queueuserapc|getdelegateforfunctionpointer|"
       "rtlmovememory",
       r"virtualallo[c](?:ex)?\b[\s\S]{0,3000}(?:createthread|createremotethread|writeprocessmemory|"
       r"queueuserapc|rtlmovememory|getdelegateforfunctionpointer)|"
       r"getdelegateforfunctionpointer[\s\S]{0,2000}(?:virtualallo[c]|createthread)",
       "ps vbs js hta bat"),
    _m("SpeicherAngriff", 60, "Es schreibt Programmcode direkt in den Arbeitsspeicher.",
       "It writes program code straight into memory.", "virtualallo",
       r"virtualallo[c](?:ex)?\b[\s\S]{0,3000}(?:createthread|createremotethread|writeprocessmemory|"
       r"rtlmovememory)", "py au3"),
    _m("VerstecktesProgramm", 60, "Darin steckt ein verstecktes Programm.",
       "It contains a hidden program.", "\x01programm\x01"),
    _m("ProgrammImSpeicher", 60, "Es startet versteckten Code, ohne ihn als Datei abzulegen.",
       "It runs hidden code without saving it as a file.",
       "assembly]::load|reflection.assembly|assembly.load|frombase64string",
       r"(?:assembly\]?::load|assembly\.load)\s*\(?[^\r\n]{0,200}(?:frombase64string|\$\w+|byte)",
       "ps vbs js hta"),
    _m("Tastenlogger", 60, "Es zeichnet Tastatureingaben auf.", "It records what you type.",
       "getasynckeystat|setwindowshooke|pynput|keylogger|key_logger",
       r"getasynckeystat[e]|setwindowshooke[x]|keyboard\.listener\([\s\S]{0,1500}(?:requests\.post|smtplib|"
       r"webhook)|\b(?:class|def)\s+key_?logger\b", "ps vbs py au3 hta"),
    _m("Datendieb", 70, "Es sucht gespeicherte Passwörter, Cookies oder Geldbörsen.",
       "It looks for saved passwords, cookies or wallets.",
       "login dat|logins.js|wallet.da|cookies.sqli|encrypted_k|exodus|key4.d|discord",
       r"(?:login dat[a]|logins\.json|key4\.db|wallet\.dat|cookies\.sqlite|encrypted_ke[y]|"
       r"local storage[\\/]+leveldb|exodus\.wallet)[\s\S]{0,8000}(?:webhook|requests\.post|"
       r"api\.telegram\.org|smtplib|uploadstring|uploadfile|ftplib|sqlite3|cryptunprotectdata)"),
    _m("Webhook", 45, "Es schickt Daten an einen Chat-Kanal. Das nutzen viele Datendiebe.",
       "It sends data to a chat channel. Many data thieves do this.",
       "/api/webhooks/|api.telegram.org/bot",
       r"discord(?:app)?\.com/api/webhooks/\d+|api\.telegram\.org/bot[\w{$%]", "ps py js bat vbs sh"),
    _m("Adresstausch", 70, "Es tauscht kopierte Krypto-Adressen gegen fremde aus.",
       "It swaps copied crypto addresses for someone else's.",
       "clipboard",
       r"(?:\[13\]\[a-km-z|bc1\|\[13\]|0x\[a-fA-F0-9\]\{40\})[\s\S]{0,4000}clipboard|"
       r"clipboard[\s\S]{0,4000}(?:\[13\]\[a-km-z|bc1\|\[13\]|0x\[a-fa-f0-9\]\{40\})",
       "py ps vbs au3 hta"),
    # Schwaechere Anzeichen: erst zusammen verdaechtig
    _m("Laden", 25, "Es lädt etwas aus dem Internet.", "It downloads something from the internet.",
       "downloadstring|downloadfile|downloaddata|invoke-webrequest|invoke-restmethod|bitstransfer|"
       "bitsadmin|certutil|xmlhttp|winhttprequest|urldownloadtofile|net.webclient",
       r"downloadstring|downloadfile|downloaddata|invoke-webrequest|invoke-restmethod|"
       r"start-bitstransfer|bitsadmin|certutil[^\r\n]{0,60}-urlcache|new\s*activexobject\([\"'][^\"']*"
       r"xmlhttp|createobject\([\"'][^\"']*(?:xmlhttp|winhttp)|urldownloadtofile|net\.webclient",
       "ps vbs bat hta url reg inf au3", "laden"),
    _m("Laden", 15, "Es lädt etwas aus dem Internet.", "It downloads something from the internet.",
       "activexobject", r"activexobject\s*\(\s*[\"'][^\"']{0,30}(?:xmlhttp|winhttp)", "js", "laden"),
    _m("LadenUndStarten", 30, "Es startet ein Skript direkt aus dem Internet.",
       "It runs a script straight from the internet.", "curl|wget",
       r"(?:curl|wget)\s[^\r\n|;]{4,300}\|\s*(?:sudo\s+(?:-\S+\s+)?)?(?:ba|z|k|da)?sh\b|"
       r"(?:ba|z)?sh\s+(?:-c\s+)?[\"']?(?:<\(|\$\()\s*(?:curl|wget)\s", "sh py desktop js ", "laden"),
    _m("KodierterBefehl", 35, "Es gibt PowerShell einen verschlüsselten Befehl.",
       "It hands PowerShell an encoded command.", "-e|frombase64string",
       r"powershell[^\r\n]{0,200}\s-e(?:n|nc|nco|ncod|ncode|ncoded|ncodedc\w*)?\s+[\"']?[a-z0-9+/=]{40,}"),
    _m("VerstecktesFenster", 20, "Es arbeitet in einem unsichtbaren Fenster.",
       "It works in an invisible window.", "hidden|-w |showwindow|creationflags",
       r"-w(?:in|indow|indowstyle)?\s+(?:h|hidden|1)\b|windowstyle\s*=?\s*[\"']?hidden|"
       r"creationflags\s*=\s*(?:0x0?8000000|subprocess\.create_no_window)|"
       r"\.run\s*\(?[^\r\n]{1,300},\s*0\s*(?:,|\)|$)", _WINDOWS + " py "),
    _m("RegelnUmgehen", 10, "Es umgeht die Regeln für Skripte.", "It bypasses the script policy.",
       "bypass|unrestricted", r"-e(?:p|x|xec|xecutionpolicy)?\s+(?:bypass|unrestricted)|"
       r"executionpolicy\s+(?:bypass|unrestricted)", "ps bat vbs js hta url py"),
    _m("Ausführen", 15, "Es startet Befehle, die es selbst zusammensetzt.",
       "It runs commands it assembles itself.", "iex|invoke-expression|execute|eval",
       r"\biex\b|invoke-expression|\bexecuteglobal\b|\bexecute\s*\(?\s*\w+\s*\(",
       "ps vbs hta bat"),
    _m("StartetProgramme", 20, "Es startet andere Programme.", "It starts other programs.",
       "wscript.shell|shell.application|shell(|start-process|winmgmts",
       r"(?:createobject|activexobject)\s*\(\s*[\"'](?:wscript\.shell|shell\.application)|"
       r"getobject\s*\(\s*[\"']winmgmts:", "vbs js hta ps"),
    _m("SchreibtProgramme", 20, "Es legt Dateien auf dem Rechner ab.",
       "It saves files on the computer.", "adodb.stream|savetofile",
       r"adodb\.stream|savetofile", "vbs js hta ps"),
    _m("Autostart", 25, "Es startet sich bei jedem Anmelden selbst.",
       "It starts itself every time you log in.",
       "currentversion\\r|schtasks|scheduledtask|startup|crontab|rc.local|autostart|launchagents",
       r"currentversion\\+run(?:once)?\b|schtasks(?:\.exe)?[^\r\n]{0,40}/create|"
       r"register-scheduledtas[k]|\\start menu\\programs\\startup|crontab\s+-(?:\s|$)|"
       r"\|\s*crontab\b|>>\s*/etc/(?:rc\.local|crontab|cron\.)|"
       r"specialfolders\([\"']startup", _WINDOWS + " sh py desktop "),
    _m("SpurenVerwischen", 40, "Es verwischt seine Spuren.", "It covers its tracks.",
       "wevtutil|clear-eventlo|history -|histfile|rm -r",
       r"wevtutil(?:\.exe)?\s+(?:cl|clear-log)\b|clear-eventlo[g]|history\s+-c\b|unset\s+histfile|"
       r"histfile=/dev/nul[l]|rm\s+-rf?\s+/var/log\b", "ps bat vbs hta sh py desktop"),
    _m("SchlüsselHinterlegen", 60, "Es hinterlegt einen fremden Schlüssel für den Fernzugriff.",
       "It adds a foreign key for remote access.", "authorized_keys",
       r"(?:echo|printf|cat)[^\r\n]{0,900}ssh-(?:rsa|ed25519)\s+AAAA[^\r\n]{40,}>>?[^\r\n]{0,80}"
       r"authorized_keys", "sh py "),
    _m("Kontoanlegen", 70, "Es legt heimlich ein Konto mit allen Rechten an.",
       "It secretly creates an account with full rights.", "net user|localgroup|useradd",
       r"net(?:\.exe|1)?\s+user\s+\S+\s+\S+\s+/add|net(?:\.exe|1)?\s+localgroup\s+administrat\w+\s+"
       r"\S+\s+/add|useradd\s[^\r\n]{0,80}-o\s+-u\s*0", "bat ps vbs sh hta"),
    _m("FirewallAus", 35, "Es schaltet die Firewall ab.", "It turns off the firewall.",
       "advfirewall|firewall set|netfirewallprofile|iptables",
       r"netsh\s+(?:advfirewall\s+set\s+\w+\s+state\s+off|firewall\s+set\s+opmode\s+disable)|"
       r"set-netfirewallprofile[^\r\n]{0,60}-enabled\s+(?:\$?false|0)"),
    _m("GeheimerCode", 70, "Es entschlüsselt sich selbst und startet dann.",
       "It decrypts itself and then runs.",
       "exec(|eval(|gzinflate|str_rot13|marshal|execute(",
       r"\bexec\s*\(\s*(?:__import__\s*\(\s*[\"'](?:base64|zlib|marshal|codecs)|(?:base64\.b64decode|"
       r"zlib\.decompress|marshal\.loads|codecs\.decode|bytes\.fromhex|lzma\.decompress))|"
       r"\bexec\s*\(\s*(?:\w+\.)*(?:compile\s*\(\s*)?(?:\w+\.)?(?:b64decode|decompress|loads)\s*\(|"
       r"(?:eval|assert)\s*\(\s*(?:@?\w+\s*\(\s*)*(?:gzinflate|gzuncompress|base64_decode|str_rot13|"
       r"strrev)\s*\(", "py php "),
    _m("Zeichensalat", 30, "Es versteckt seinen Text in Zeichennummern.",
       "It hides its text as character codes.", "fromcharcode|chr(|[char]|chrw(",
       r"(?:chrw?\s*\(\s*(?:&h)?[0-9a-f]{1,5}\s*\)\s*[&+.]\s*(?:_\s*)?){12,}|"
       r"(?:\[char\]\s*(?:0x)?[0-9a-f]{1,4}\s*\+?\s*){10,}|"
       r"eval\s*\(\s*(?:window\.)?string\.fromcharcode\s*\((?:\s*\d+\s*,){20,}", "", "salat"),
    _m("EntschlüsseltSich", 30, "Es baut versteckten Code zusammen und startet ihn.",
       "It assembles hidden code and runs it.", "unescape(|atob(|decodeuricomponent(",
       r"(?:eval|document\.write(?:ln)?)\s*\(\s*(?:unescape|atob|decodeuricomponent)\s*\(\s*[\"'][^\"']"
       r"{200,}", "js hta ", "salat"),
    _m("Schmuggel", 100, "Die Seite legt eine versteckte Datei auf deinem Gerät ab.",
       "The page drops a hidden file on your device.",
       "createobjecturl|mssaveoropenblob|download",
       r"[\"'`](?:TVqQ|TVpQ|UEsDB|4AsFYwAA|N3q8rycc|UmFyIRoH)[A-Za-z0-9+/]{400}[\s\S]*"
       r"(?:createobjecturl|mssaveoropenblob)|"
       r"(?:createobjecturl|mssaveoropenblob)[\s\S]*[\"'`](?:TVqQ|TVpQ|UEsDB|4AsFYwAA|N3q8rycc|"
       r"UmFyIRoH)[A-Za-z0-9+/]{400}", "js hta html "),
    _m("KlickFalle", 100, "Die Seite will dich dazu bringen, einen Befehl selbst einzufügen.",
       "The page tries to get you to paste a command yourself.",
       "clipboard",
       r"\A(?=[\s\S]*(?:clipboard\.writetext|execcommand\([\"']copy))"
       r"(?=[\s\S]*(?:powershell|mshta|cmd(?:\.exe)?\s*/c|curl[^\r\n]{0,120}\|\s*(?:ba|z)?sh))"
       r"[\s\S]*(?:win(?:dows)?\s*(?:key|taste)?\s*\+\s*r\b|strg\s*\+\s*v\b|ctrl\s*\+\s*v\b|"
       r"⌘\s*\+?\s*v\b|⊞)", "js hta html "),
    _m("Netzlaufwerk", 100, "Die Verknüpfung öffnet ein Programm von einem fremden Rechner.",
       "The shortcut opens a program from another computer.", "url=|command=|url>",
       r"^\s*(?:url|iconfile)\s*=\s*(?:file:|\\\\)[^\r\n]*\.(?:exe|scr|hta|js|vbs|lnk|cmd|bat|url|zip|"
       r"cpl|msi)|<url>\s*\\\\|<deeplink>[^<]*(?:cmd|powershell|mshta)", "url"),
    _m("Startknopf", 80, "Hinter dem Symbol steckt ein versteckter Befehl.",
       "A hidden command sits behind the icon.", "exec=",
       r"^\s*(?:exec|execstart)\s*=[^\r\n]*(?:base64\s+-d|/dev/tcp/|(?:curl|wget)\s[^\r\n]*\|\s*(?:\w+/)*"
       r"(?:ba|z)?sh|python\d?\s+-c\s+[\"'][^\r\n]*(?:exec|b64decode))", "desktop"),
)

for _merkmal in MERKMALE:
    if _merkmal.muster is not None and _merkmal.name in ("Netzlaufwerk", "Startknopf"):
        object.__setattr__(_merkmal, "muster",
                           re.compile(_merkmal.muster.pattern, re.IGNORECASE | re.MULTILINE))


def _durcheinander(text: str, art: str) -> Hinweis | None:
    """Kaum Woerter, kaum Leerzeichen, lange zufaellige Texte: So sieht versteckter Code aus."""
    if len(text) < 2000 or art not in ("js", "vbs", "ps", "hta", "bat"):
        return None
    zufall = sum(len(t) for t in re.findall(r"[A-Za-z0-9+/=$_%@#!]{200,}", text[:400_000]))
    probe = text[:400_000]
    namen = re.findall(r"\b_0x[0-9a-f]{4,6}\b", probe)
    haeufigkeit = Counter(probe)
    entropie = -sum(n / len(probe) * math.log2(n / len(probe)) for n in haeufigkeit.values())
    if len(namen) > 60 and art == "js":
        return Hinweis("Verschleiert", 20, "Der Code ist absichtlich unlesbar gemacht.",
                       "The code was made unreadable on purpose.", "salat")
    if zufall > len(probe) * 0.6 and entropie > 5.2 and art != "js":
        return Hinweis("Verschleiert", 30, "Der Code ist absichtlich unlesbar gemacht.",
                       "The code was made unreadable on purpose.", "salat")
    return None


def pruefen(daten: bytes, name: str, art: str = "") -> tuple[list[Hinweis], str]:
    """Die Hinweise in einem Skript. ``art`` ist die Sprache, wenn sie schon feststeht."""
    if len(daten) > 2 * MAX_TEXT:
        daten = daten[:MAX_TEXT] + b"\n" + daten[-MAX_TEXT:]
    text = als_text(daten)
    art = art or sprache(text, name)
    glatt, verborgen = entschleiern(text)
    hinweise = []
    klein, klein_verborgen = glatt.lower(), verborgen.lower()
    versteckt = 0
    for m in MERKMALE:
        fremd = m.sprachen is not None and art not in m.sprachen
        for wo, stoff, flach in ((0, glatt, klein), (1, verborgen, klein_verborgen)):
            if not stoff or (fremd and not wo):  # Versteckt kann jede Sprache sein.
                continue
            if any(w in flach for w in m.worte) and (m.muster is None or m.muster.search(stoff)):
                hinweise.append(Hinweis(m.name, m.punkte, m.de, m.en, m.gruppe))
                versteckt = max(versteckt, m.punkte if wo else 0)
                break
    if versteckt >= 15 and versteckt < 100:
        hinweise.append(Hinweis("Versteckt", 35, "Es versteckt seine Befehle.",
                                "It hides its commands."))
    if h := _durcheinander(text, art):
        hinweise.append(h)
    if art in ("bat", "ps", "hta", "vbs") and len(_STOERZEICHEN.findall(text[:400_000])) > 8:
        hinweise.append(Hinweis("Zerstückelt", 30, "Es zerstückelt seine Befehle, um nicht aufzufallen.",
                                "It chops up its commands to avoid notice.", "salat"))
    return hinweise, art

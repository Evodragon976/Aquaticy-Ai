"""Prueft Dokumente: Makros, Startbefehle, ausgenutzte Luecken und versteckte Dateien."""

from __future__ import annotations

import html
import re
import struct

from .befund import Hinweis
from .typen import als_text

H = Hinweis

# --- Makros --------------------------------------------------------------------

_AUTO = re.compile(
    r"\b(?:auto_?(?:open|exec|close|new|exit)|document_(?:open|close|new|beforeclose)|"
    r"workbook_(?:open|activate|beforeclose|windowactivate)|presentation_open|worksheet_change|"
    r"\w+_(?:layout|painted|gotfocus|mousemove|connecting|onconnecting))\b", re.IGNORECASE)
_LADEN = re.compile(
    r"urldownloadtofile|xmlhttp|winhttprequest|downloadfile|downloadstring|invoke-webrequest|"
    r"internetopenurl|internetreadfile|\bcurl\s|certutil|bitsadmin|https?://", re.IGNORECASE)
_STARTEN = re.compile(
    r"\bshell\s*[\(\"]|\bshell\b\s+\w|wscript\.shell|shell\.application|shellexecute|"
    r"createprocess|winexec|\.run\b|\.exec\b|winmgmts:|win32_process|powershell|mshta|rundll32|"
    r"regsvr32|\bcmd(?:\.exe)?\s*/c", re.IGNORECASE)
_SPEICHER = re.compile(
    r"virtualallo[c]|rtlmovememory|createthread|enumsystemlocales|heapcreate|writeprocessmemory|"
    r"queueuserapc|enumtimeformats|callwindowproc", re.IGNORECASE)
_SCHREIBEN = re.compile(
    r"adodb\.stream|savetofile|open\s[^\r\n]{1,120}for\s+(?:output|binary)|createtextfile|"
    r"environ\s*\$?\(\s*\"(?:temp|appdata|public|userprofile)", re.IGNORECASE)
_VERSCHLEIERT = re.compile(
    r"(?:chrw?\$?\s*\([^)\r\n]{1,60}\)\s*[&+]\s*(?:_\s*\r?\n\s*)?){6,}|strreverse\s*\(|"
    r"(?:\"[^\"\r\n]{0,6}\"\s*[&+]\s*(?:_\s*\r?\n\s*)?){10,}|callbyname|"
    r"\bxor\b[\s\S]{0,300}\bchrw?\$?\s*\(", re.IGNORECASE)


def makros(quelltext: str) -> list[Hinweis]:
    """Bewertet den Quelltext aller Makros eines Dokuments zusammen."""
    # Office legt fuer jedes Blatt leere Module an: Nur "Attribute"-Zeilen sind kein Makro.
    kern = "\n".join(z for z in quelltext.splitlines()
                     if z.strip() and not z.lstrip().lower().startswith(("attribute ", "option ")))
    if not re.search(r"\b(?:sub|function|property)\b", kern, re.IGNORECASE):
        return []
    fertig = [H("Makro", 10, "Das Dokument enthält Makros.", "The document contains macros.")]
    auto, laden = _AUTO.search(kern), _LADEN.search(kern)
    starten, speicher = _STARTEN.search(kern), _SPEICHER.search(kern)
    if auto:
        fertig.append(H("Autostart", 20, "Ein Makro startet beim Öffnen von selbst.",
                        "A macro starts by itself when you open the file."))
    if starten:
        fertig.append(H("StartetProgramme", 40, "Ein Makro startet andere Programme.",
                        "A macro starts other programs."))
    if laden:
        fertig.append(H("Nachlader", 25, "Ein Makro lädt etwas aus dem Internet.",
                        "A macro downloads something from the internet."))
    if speicher:
        fertig.append(H("SpeicherAngriff", 80, "Ein Makro schreibt Programmcode in den Speicher.",
                        "A macro writes program code into memory."))
    if _SCHREIBEN.search(kern):
        fertig.append(H("SchreibtDateien", 15, "Ein Makro legt Dateien ab.", "A macro saves files."))
    if _VERSCHLEIERT.search(kern):
        fertig.append(H("Verschleiert", 25, "Die Makros sind absichtlich unlesbar gemacht.",
                        "The macros were made unreadable on purpose."))
    return fertig


_XLM = re.compile(rb"\b(?:EXEC|CALL|REGISTER|FORMULA(?:\.FILL)?|URLDownloadToFile\w?)\s*\(",
                  re.IGNORECASE)


def excel_alt(strom: bytes) -> list[Hinweis]:
    """Makros aus der Zeit vor VBA stehen in Excel als eigenes Blatt, oft unsichtbar."""
    ort, blatt, versteckt, auto = 0, False, False, False
    while ort + 4 <= len(strom):
        art, laenge = struct.unpack_from("<HH", strom, ort)
        satz = strom[ort + 4:ort + 4 + laenge]
        if art == 0x85 and len(satz) > 6:  # BOUNDSHEET: Sichtbarkeit und Art des Blatts
            if satz[5] == 1:
                blatt, versteckt = True, versteckt or bool(satz[4] & 3)
        elif art == 0x18 and len(satz) > 15 and satz[0] & 0x20 and satz[15:16] in (b"\1", b"\2"):
            auto = True  # eingebauter Name Auto_Open oder Auto_Close
        ort += 4 + laenge
        if not art and not laenge:
            break
    if not blatt:
        return []
    fertig = [H("ExcelMakro", 30, "Die Tabelle enthält Makros im alten Format (Excel 4.0).",
                "The spreadsheet contains old-style macros (Excel 4.0).")]
    if versteckt:
        fertig.append(H("VerstecktesBlatt", 30, "Das Blatt mit den Makros ist versteckt.",
                        "The sheet with the macros is hidden."))
    if auto:
        fertig.append(H("Autostart", 45, "Die Makros starten beim Öffnen von selbst.",
                        "The macros start by themselves when you open the file."))
    return fertig


# --- Office im neuen Format -------------------------------------------------------

_BEZUG = re.compile(r"<(?:\w{1,20}:)?Relationship\b[^>]{0,3000}>")
_VON_SELBST = re.compile(r"/(?:attachedTemplate|oleObject|frame|externalLink|subDocument)\s*[\"']")


def office_teil(name: str, inhalt: bytes) -> list[Hinweis]:
    """Ein Bestandteil einer Word-, Excel- oder PowerPoint-Datei."""
    klein = name.lower()
    fertig: list[Hinweis] = []
    if klein.endswith(".rels"):
        for roh in _BEZUG.findall(als_text(inhalt)):
            bezug = html.unescape(roh)
            if not re.search(r"TargetMode\s*=\s*[\"']\s*External", bezug, re.IGNORECASE):
                continue
            ziel = re.search(r"Target\s*=\s*[\"']([^\"']*)", bezug)
            adresse = ziel[1].lower() if ziel else ""
            if "ms-msdt:" in adresse or ("mhtml:" in adresse and "!x-usc:" in adresse) or (
                    "/oleobject" in bezug.lower() and re.search(r"\.html?!", adresse)):
                fertig.append(H("Lücke", 100, "Das Dokument nutzt eine bekannte Lücke in Office aus.",
                                "The document exploits a known flaw in Office."))
            elif _VON_SELBST.search(bezug) and re.match(r"(?:https?:|ftp:|file:|\\\\|//)", adresse):
                fertig.append(H("Fernvorlage", 100, "Das Dokument lädt beim Öffnen heimlich etwas aus "
                                "dem Internet.",
                                "The document secretly loads something from the internet when opened."))
    elif klein.endswith(".xml"):
        text = inhalt.decode("utf-8", "replace")
        # Word teilt Feldbefehle oft auf viele Stuecke auf.
        felder = "".join(re.findall(r"<w:instrText[^>]*>([^<]*)", text)) + " ".join(
            re.findall(r"w:instr\s*=\s*\"([^\"]*)", text))
        if re.search(r"\bDDE(?:AUTO)?\b", felder) or re.search(
                r"<(?:\w+:)?ddeLink\b[^>]*ddeService\s*=\s*\"(?:cmd|powershell|mshta|msexcel)", text,
                re.IGNORECASE):
            fertig.append(H("Fremdstart", 100, "Das Dokument startet beim Öffnen ein anderes Programm.",
                            "The document starts another program when opened."))
        if "macrosheets/" in klein and _XLM.search(inhalt):
            fertig.append(H("ExcelMakro", 60, "Die Tabelle enthält Makros im alten Format, die "
                            "Programme starten.",
                            "The spreadsheet contains old-style macros that start programs."))
        if "workbook.xml" in klein and re.search(
                r"_xlnm\.auto_(?:open|close)", text, re.IGNORECASE):
            fertig.append(H("Autostart", 45, "Die Makros starten beim Öffnen von selbst.",
                            "The macros start by themselves when you open the file."))
    return fertig


# --- RTF, OLE, OneNote, Verknuepfungen ---------------------------------------------

_FORMEL = (bytes.fromhex("02ce020000000000c000000000000046"),
           bytes.fromhex("0003000000000000c000000000000046"))


def rtf(daten: bytes) -> list[Hinweis]:
    flach = re.sub(rb"[\s{}]+", b"", daten[:20_000_000]).lower()
    fertig = []
    formel = b"4571756174696f6e2e3" in flach or b"equation.3" in flach or any(
        k.hex().encode() in flach for k in _FORMEL[:1])
    if formel:
        fertig.append(H("Formeleditor", 100, "Das Dokument nutzt eine alte Lücke im Formeleditor von "
                        "Word aus.", "The document exploits an old flaw in Word's equation editor."))
    if b"\\objupdate" in flach and b"\\objdata" in flach:
        fertig.append(H("ObjektStartet", 60, "Ein eingebettetes Objekt lädt sich beim Öffnen selbst.",
                        "An embedded object loads itself when you open the file."))
    if b"\\objautlink" in flach or (b"6c696e6b" in flach and b"\\objdata" in flach and (
            b"680074007400700" in flach)):
        fertig.append(H("ObjektLink", 60, "Ein Objekt im Dokument kommt aus dem Internet.",
                        "An object in the document comes from the internet."))
    if b"\\objdata" in flach and not fertig:
        fertig.append(H("Objekt", 20, "In dem Dokument steckt ein eingebettetes Objekt.",
                        "The document contains an embedded object."))
    # Hunderte sinnlose Befehle mitten im Objekt sollen Virenscanner verwirren.
    if b"\\objdata" in flach and len(re.findall(rb"\\[a-z]{12,}-?\d*", flach[:200_000])) > 200:
        fertig.append(H("Verschleiert", 40, "Das Dokument ist absichtlich verworren aufgebaut.",
                        "The document is tangled on purpose."))
    return fertig


def ole(namen: list[str], daten: bytes) -> list[Hinweis]:
    klein = [n.lower() for n in namen]
    fertig = []
    if any(n.endswith("equation native") for n in klein) or any(k in daten for k in _FORMEL[:1]):
        fertig.append(H("Formeleditor", 60, "Das Dokument nutzt den alten Formeleditor. Darüber "
                        "laufen viele Angriffe.",
                        "The document uses the old equation editor, a common way to attack."))
    return fertig


_LNK_BEFEHL = re.compile(
    r"powershell|pwsh|mshta|wscript|cscript|rundll32|regsvr32|bitsadmin|certutil|"
    r"cmd(?:\.exe)?[\"\s]+/[ckv]|conhost|forfiles|\bcurl\b|\bftp\b[^\r\n]{0,20}-s|msiexec[^\r\n]{0,40}http",
    re.IGNORECASE)


def verknuepfung(daten: bytes) -> list[Hinweis]:
    """Eine Windows-Verknuepfung (``.lnk``): Was startet sie wirklich?"""
    # Texte darin sind je nach Alter ein oder zwei Bytes breit.
    text = daten.replace(b"\0", b"").decode("latin-1")
    fertig = []
    merkmale = struct.unpack_from("<I", daten, 20)[0] if len(daten) >= 24 else 0
    if _LNK_BEFEHL.search(text):
        fertig.append(H("VersteckterBefehl", 75, "Die Verknüpfung startet einen versteckten Befehl.",
                        "The shortcut runs a hidden command."))
        if re.search(r"https?://|\\\\[\w.-]+@|-e(?:nc?|ncodedcommand)?\s+[A-Za-z0-9+/=]{30}|"
                     r"frombase64|-w\w*\s+h|javascript:|downloadstring|\biwr\b|\birm\b|\biex\b", text,
                     re.IGNORECASE):
            fertig.append(H("Nachlader", 40, "Der Befehl holt etwas aus dem Internet oder versteckt "
                            "sich.", "The command fetches something from the internet or hides."))
    if merkmale & 0x20 and re.search(r" {200,}|\t{100,}", text):
        fertig.append(H("Leerraum", 50, "Der echte Befehl ist hinter Hunderten Leerzeichen versteckt.",
                        "The real command is hidden behind hundreds of spaces."))
    if len(daten) > 1024 * 1024:
        fertig.append(H("Aufgeblasen", 40, "In der Verknüpfung steckt noch eine andere Datei.",
                        "Another file is hidden inside the shortcut."))
    return fertig or [H("Verknüpfung", 5, "Das ist eine Windows-Verknüpfung.",
                        "This is a Windows shortcut.")]


def onenote(daten: bytes) -> list[Hinweis]:
    if re.search(rb"<script|wscript|powershell|cmd\.exe|<hta:|createobject|frombase64", daten,
                 re.IGNORECASE):
        return [H("VerstecktesSkript", 100, "In der OneNote-Datei steckt ein verstecktes Skript.",
                  "A hidden script sits inside the OneNote file.")]
    return []


# --- PDF ----------------------------------------------------------------------------

def _hat(stoff: bytes, name: bytes) -> bool:
    return bool(re.search(rb"/" + name + rb"(?![A-Za-z])", stoff))


def pdf(daten: bytes, stroeme: list[bytes]) -> list[Hinweis]:
    """``stroeme``: die ausgepackten Stroeme. Namen darf ein PDF verschluesseln: ``/J#61va``."""
    stuecke = [daten[:20_000_000], *(s for s in stroeme if len(s) < 4_000_000)]
    klar = b"\n".join(
        re.sub(rb"#([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]), s) if b"#" in s else s
        for s in stuecke[:400])
    fertig = []
    if re.search(rb"/S\s*/Launch(?![A-Za-z])", klar):
        befehl = re.search(rb"/Launch[\s\S]{0,600}(?:cmd|powershell|mshta|\.exe|\.js|\.vbs|\.hta)", klar,
                           re.IGNORECASE)
        fertig.append(H("Programmstart", 100 if befehl else 60, "Die PDF will ein Programm starten.",
                        "The PDF tries to start a program."))
    skript = _hat(klar, b"JavaScript") or bool(re.search(rb"/S\s*/JS(?![A-Za-z])", klar))
    selbst = _hat(klar, b"OpenAction") or _hat(klar, b"AA")
    datei = _hat(klar, b"EmbeddedFile")
    if skript:
        boese = re.search(
            rb"util\.printf\s*\(\s*[\"']%\d{4,}|collab\.(?:collectemailinfo|geticon)|"
            rb"media\.newplayer|unescape\s*\(\s*[\"']%u|spell\.customdictionaryopen|"
            rb"getannots\s*\([\s\S]{0,200}eval", klar, re.IGNORECASE)
        if boese:
            fertig.append(H("Lücke", 100, "Die PDF nutzt eine bekannte Lücke in PDF-Programmen aus.",
                            "The PDF exploits a known flaw in PDF readers."))
        if re.search(rb"exportdataobject\s*\(", klar, re.IGNORECASE) and datei:
            fertig.append(H("ÖffnetDatei", 80, "Die PDF öffnet per Skript eine versteckte Datei.",
                            "The PDF uses a script to open a hidden file."))
        fertig.append(H("Skript", 25 if selbst else 10, "Die PDF enthält ein Skript.",
                        "The PDF contains a script."))
    if datei and re.search(rb"/(?:UF|F)\s*\([^)]{0,200}\.(?:exe|scr|js|vbs|hta|bat|cmd|ps1|lnk|iso|"
                           rb"docm|xlsm|jar)\)", klar, re.IGNORECASE):
        fertig.append(H("Anhang", 60, "In der PDF steckt ein Programm oder Skript.",
                        "A program or script is hidden in the PDF."))
    if re.search(rb"/URI\s*\(\s*(?:file:|\\\\\\\\)", klar, re.IGNORECASE):
        fertig.append(H("DateiLink", 60, "Ein Link in der PDF öffnet eine Datei von einem fremden "
                        "Rechner.", "A link in the PDF opens a file from another computer."))
    return fertig

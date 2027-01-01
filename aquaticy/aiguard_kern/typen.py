"""Erkennt am Inhalt, was eine Datei wirklich ist -- der Name zaehlt dafuer nicht."""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Mehr als das liest die Erkennung nicht.
KOPF = 64 * 1024


@dataclass(frozen=True)
class Typ:
    """``art`` ist unser Name, ``clam`` der von ClamAV, ``ziel`` dessen Nummer fuer Muster."""

    art: str
    clam: str
    ziel: int
    name: str
    gruppe: str = "sonst"  # programm, archiv, dokument, skript, seite, bild, ton, text, sonst

    @property
    def text(self) -> bool:
        return self.gruppe in ("skript", "seite", "text") or self.art in ("mail", "rtf", "svg")


_T = {t.art: t for t in (
    Typ("pe", "CL_TYPE_MSEXE", 1, "Windows-Programm", "programm"),
    Typ("dos", "CL_TYPE_MSEXE", 1, "DOS-Programm", "programm"),
    Typ("elf", "CL_TYPE_ELF", 6, "Linux-Programm", "programm"),
    Typ("macho", "CL_TYPE_MACHO", 9, "macOS-Programm", "programm"),
    Typ("machofett", "CL_TYPE_MACHO_UNIBIN", 9, "macOS-Programm", "programm"),
    Typ("klasse", "CL_TYPE_JAVA", 12, "Java-Klasse", "programm"),
    Typ("dex", "CL_TYPE_BINARY_DATA", 0, "Android-Programmcode", "programm"),
    Typ("wasm", "CL_TYPE_BINARY_DATA", 0, "WebAssembly-Programm", "programm"),
    Typ("pyc", "CL_TYPE_PYTHON_COMPILED", 0, "Python-Programm (übersetzt)", "programm"),
    Typ("swf", "CL_TYPE_SWF", 11, "Flash-Datei", "programm"),
    Typ("apk", "CL_TYPE_ZIP", 0, "Android-App", "archiv"),
    Typ("appbund", "CL_TYPE_ZIP", 0, "Android-App-Paket", "archiv"),
    Typ("jar", "CL_TYPE_ZIP", 0, "Java-Programm", "archiv"),
    Typ("ipa", "CL_TYPE_ZIP", 0, "iPhone-App", "archiv"),
    Typ("erweiterung", "CL_TYPE_ZIP", 0, "Browser-Erweiterung", "archiv"),
    Typ("docx", "CL_TYPE_OOXML_WORD", 0, "Word-Dokument", "dokument"),
    Typ("xlsx", "CL_TYPE_OOXML_XL", 0, "Excel-Tabelle", "dokument"),
    Typ("pptx", "CL_TYPE_OOXML_PPT", 0, "PowerPoint-Präsentation", "dokument"),
    Typ("odf", "CL_TYPE_ZIP", 0, "OpenDocument-Datei", "dokument"),
    Typ("epub", "CL_TYPE_ZIP", 0, "E-Book", "dokument"),
    Typ("zip", "CL_TYPE_ZIP", 0, "ZIP-Archiv", "archiv"),
    Typ("rar", "CL_TYPE_RAR", 0, "RAR-Archiv", "archiv"),
    Typ("7z", "CL_TYPE_7Z", 0, "7-Zip-Archiv", "archiv"),
    Typ("gz", "CL_TYPE_GZ", 0, "GZIP-Archiv", "archiv"),
    Typ("bz2", "CL_TYPE_BZ", 0, "BZIP2-Archiv", "archiv"),
    Typ("xz", "CL_TYPE_XZ", 0, "XZ-Archiv", "archiv"),
    Typ("lzma", "CL_TYPE_BINARY_DATA", 0, "LZMA-Archiv", "archiv"),
    Typ("zstd", "CL_TYPE_BINARY_DATA", 0, "Zstandard-Archiv", "archiv"),
    Typ("lz4", "CL_TYPE_BINARY_DATA", 0, "LZ4-Archiv", "archiv"),
    Typ("tar", "CL_TYPE_POSIX_TAR", 0, "TAR-Archiv", "archiv"),
    Typ("cpio", "CL_TYPE_CPIO_NEWC", 0, "CPIO-Archiv", "archiv"),
    Typ("ar", "CL_TYPE_BINARY_DATA", 0, "AR-Archiv", "archiv"),
    Typ("deb", "CL_TYPE_BINARY_DATA", 0, "Debian-Paket", "archiv"),
    Typ("rpm", "CL_TYPE_BINARY_DATA", 0, "RPM-Paket", "archiv"),
    Typ("cab", "CL_TYPE_MSCAB", 0, "CAB-Archiv", "archiv"),
    Typ("chm", "CL_TYPE_MSCHM", 0, "Windows-Hilfedatei", "archiv"),
    Typ("arj", "CL_TYPE_ARJ", 0, "ARJ-Archiv", "archiv"),
    Typ("lha", "CL_TYPE_LHA_LZH", 0, "LHA-Archiv", "archiv"),
    Typ("ace", "CL_TYPE_BINARY_DATA", 0, "ACE-Archiv", "archiv"),
    Typ("egg", "CL_TYPE_EGG", 0, "EGG-Archiv", "archiv"),
    Typ("xar", "CL_TYPE_XAR", 0, "macOS-Paket", "archiv"),
    Typ("iso", "CL_TYPE_ISO9660", 0, "CD-Abbild", "archiv"),
    Typ("dmg", "CL_TYPE_DMG", 0, "macOS-Abbild", "archiv"),
    Typ("vhd", "CL_TYPE_BINARY_DATA", 0, "Festplatten-Abbild", "archiv"),
    Typ("squashfs", "CL_TYPE_BINARY_DATA", 0, "SquashFS-Abbild", "archiv"),
    Typ("ole", "CL_TYPE_MSOLE2", 2, "Office-Datei (altes Format)", "dokument"),
    Typ("msi", "CL_TYPE_MSOLE2", 2, "Windows-Installationspaket", "programm"),
    Typ("msg", "CL_TYPE_MSOLE2", 2, "Outlook-Nachricht", "dokument"),
    Typ("pdf", "CL_TYPE_PDF", 10, "PDF-Dokument", "dokument"),
    Typ("rtf", "CL_TYPE_RTF", 0, "RTF-Dokument", "dokument"),
    Typ("onenote", "CL_TYPE_ONENOTE", 0, "OneNote-Notizbuch", "dokument"),
    Typ("lnk", "CL_TYPE_LNK", 0, "Windows-Verknüpfung", "skript"),
    Typ("html", "CL_TYPE_HTML", 3, "Internetseite", "seite"),
    Typ("svg", "CL_TYPE_HTML", 3, "SVG-Grafik", "seite"),
    Typ("mail", "CL_TYPE_MAIL", 4, "E-Mail", "seite"),
    Typ("tnef", "CL_TYPE_TNEF", 0, "Outlook-Anhang", "archiv"),
    Typ("skript", "CL_TYPE_SCRIPT", 7, "Skript", "skript"),
    Typ("text", "CL_TYPE_TEXT_ASCII", 7, "Text", "text"),
    Typ("png", "CL_TYPE_PNG", 5, "Bild (PNG)", "bild"),
    Typ("jpg", "CL_TYPE_JPEG", 5, "Bild (JPEG)", "bild"),
    Typ("gif", "CL_TYPE_GIF", 5, "Bild (GIF)", "bild"),
    Typ("tif", "CL_TYPE_TIFF", 5, "Bild (TIFF)", "bild"),
    Typ("bild", "CL_TYPE_GRAPHICS", 5, "Bild", "bild"),
    Typ("ton", "CL_TYPE_BINARY_DATA", 0, "Ton oder Video", "ton"),
    Typ("schrift", "CL_TYPE_BINARY_DATA", 0, "Schriftart", "sonst"),
    Typ("sqlite", "CL_TYPE_BINARY_DATA", 0, "Datenbank", "sonst"),
    Typ("leer", "CL_TYPE_ANY", 0, "leere Datei", "sonst"),
    Typ("daten", "CL_TYPE_BINARY_DATA", 0, "unbekannte Daten", "sonst"),
)}

#: Feste Anfaenge. Reihenfolge zaehlt nicht: Keiner ist der Anfang eines anderen.
_ANFANG: tuple[tuple[bytes, str], ...] = (
    (b"\x7fELF", "elf"), (b"dex\n", "dex"), (b"dey\n", "dex"), (b"\0asm", "wasm"),
    (b"\xfe\xed\xfa\xce", "macho"), (b"\xce\xfa\xed\xfe", "macho"),
    (b"\xfe\xed\xfa\xcf", "macho"), (b"\xcf\xfa\xed\xfe", "macho"),
    (b"Rar!\x1a\x07", "rar"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"\x1f\x8b\x08", "gz"),
    (b"BZh", "bz2"), (b"\xfd7zXZ\0", "xz"), (b"\x28\xb5\x2f\xfd", "zstd"),
    (b"\x04\x22\x4d\x18", "lz4"), (b"\xed\xab\xee\xdb", "rpm"), (b"MSCF\0\0\0\0", "cab"),
    (b"ITSF", "chm"), (b"\x60\xea", "arj"), (b"EGGA", "egg"), (b"xar!", "xar"),
    (b"070701", "cpio"), (b"070702", "cpio"), (b"070707", "cpio"), (b"\xc7\x71", "cpio"),
    (b"hsqs", "squashfs"), (b"conectix", "vhd"), (b"vhdxfile", "vhd"), (b"KDMV", "vhd"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "ole"),
    (bytes.fromhex("e4525c7b8cd8a74daeb15378d02996d3"), "onenote"),
    (bytes.fromhex("4c0000000114020000000000c000000000000046"), "lnk"),
    (b"FWS", "swf"), (b"CWS", "swf"), (b"ZWS", "swf"), (b"\x78\x9f\x3e\x22", "tnef"),
    (b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"),
    (b"GIF89a", "gif"), (b"II*\0", "tif"), (b"MM\0*", "tif"), (b"\0\0\1\0", "bild"),
    (b"\0\0\2\0", "bild"), (b"8BPS", "bild"), (b"ID3", "ton"), (b"OggS", "ton"),
    (b"fLaC", "ton"), (b"\x1a\x45\xdf\xa3", "ton"), (b"\xff\xfb", "ton"), (b"\xff\xf3", "ton"),
    (b"\0\1\0\0\0\x0c", "schrift"), (b"\0\1\0\0\0\x10", "schrift"),
    (b"\0\1\0\0\0\x11", "schrift"), (b"\0\1\0\0\0\x12", "schrift"),
    (b"\0\1\0\0\0\x13", "schrift"), (b"\0\1\0\0\0\x0f", "schrift"),
    (b"\0\1\0\0\0\x0e", "schrift"), (b"\0\1\0\0\0\x0d", "schrift"), (b"OTTO", "schrift"), (b"wOFF", "schrift"),
    (b"wOF2", "schrift"), (b"ttcf", "schrift"), (b"SQLite format 3\0", "sqlite"),
)

_SEITE = re.compile(
    rb"<\s*(?:!doctype\s+html|html|head|body|script|iframe|meta|title|form|a\s+href|div|table|"
    rb"object|embed|frameset|style|link\s)", re.IGNORECASE)
_KOPFZEILE = re.compile(
    rb"^(?:(?-i:From \S+@\S+ )|(?:Return-Path|Received|From|To|Subject|Date|Message-ID|MIME-Version|Reply-To|"
    rb"Delivered-To|X-[A-Za-z0-9-]+|Content-Type|DKIM-Signature|ARC-Seal|Envelope-To):)",
    re.IGNORECASE | re.MULTILINE)
_MASCHINE = re.compile(rb"^\xef?\xbb?\xbf?#!\s*[^\r\n]{2,200}")


def typ(art: str) -> Typ:
    return _T[art]


def ist_text(daten: bytes) -> bool:
    """Text in einem gaengigen Zeichensatz -- auch UTF-16 -- und nicht Bytes, die nur so tun."""
    probe = daten[:8192]
    if not probe:
        return False
    if probe[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return True
    if b"\0" in probe:
        # UTF-16 ohne Kennung: Fast jedes zweite Byte ist null.
        gerade, ungerade = probe[::2].count(0), probe[1::2].count(0)
        halb = len(probe) // 2 or 1
        return (gerade < halb * 0.05 and ungerade > halb * 0.7) or (
            ungerade < halb * 0.05 and gerade > halb * 0.7)
    steuer = sum(probe.count(b) for b in (*range(1, 7), *range(14, 27), *range(28, 32), 127))
    return steuer <= len(probe) // 50


def als_text(daten: bytes) -> str:
    """Macht aus Bytes Text, ohne je zu scheitern."""
    if daten[:3] == b"\xef\xbb\xbf":
        return daten[3:].decode("utf-8", "replace")
    if daten[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return daten.decode("utf-16", "replace")
    probe = daten[:4096]
    if b"\0" in probe:
        halb = len(probe) // 2 or 1
        if probe[1::2].count(0) > halb * 0.7:
            return daten.decode("utf-16-le", "replace")
        if probe[::2].count(0) > halb * 0.7:
            return daten.decode("utf-16-be", "replace")
    try:
        return daten.decode("utf-8")
    except UnicodeDecodeError:
        return daten.decode("latin-1")


def _tar(kopf: bytes) -> bool:
    if len(kopf) < 512:
        return False
    if kopf[257:262] == b"ustar":
        return True
    feld = kopf[148:156].strip(b" \0")
    if not re.fullmatch(rb"[0-7]{3,7}", feld) or not kopf[0]:
        return False
    return int(feld, 8) == sum(kopf[:148]) + 8 * 32 + sum(kopf[156:512])


def erkennen(daten: bytes, name: str = "") -> Typ:
    """Der Typ am Inhalt. ``name`` hilft nur bei Text, der alles sein koennte (z. B. ``.bat``)."""
    if not daten:
        return _T["leer"]
    kopf = daten[:KOPF]
    if kopf[:2] in (b"MZ", b"ZM"):
        ort = int.from_bytes(kopf[60:64], "little") if len(kopf) >= 64 else 0
        if ort and daten[ort:ort + 4] == b"PE\0\0":
            return _T["pe"]
        if not ist_text(daten):
            return _T["dos"]
    if kopf[:4] == b"\xca\xfe\xba\xbe" and len(kopf) >= 8:
        # Java und macOS teilen sich diesen Anfang: Java-Fassungen beginnen bei 45.
        return _T["klasse" if int.from_bytes(kopf[4:8], "big") & 0xFFFF >= 40 else "machofett"]
    if kopf[:4] in (b"PK\3\4", b"PK\5\6", b"PK\7\x08"):
        return _T[_zip_art(daten, kopf)]
    if kopf[:4] == b"Cr24":
        return _T["erweiterung"]
    for anfang, art in _ANFANG:
        if kopf.startswith(anfang) and not (len(anfang) < 4 and ist_text(daten)):
            return _T[_ole_art(daten) if art == "ole" else art]
    if kopf.startswith(b"!<arch>\n"):
        return _T["deb" if kopf[8:21] == b"debian-binary" else "ar"]
    if kopf[2:5] == b"-lh" or kopf[2:5] == b"-lz":
        return _T["lha"]
    if kopf[7:14] == b"**ACE**":
        return _T["ace"]
    if b"%PDF-" in kopf[:1024]:
        return _T["pdf"]
    if kopf.lstrip()[:4].lower() == b"{\\rt":
        return _T["rtf"]
    if kopf[4:8] == b"ftyp" or (kopf[:4] == b"RIFF" and kopf[8:12] in (b"WAVE", b"AVI ")):
        return _T["bild" if kopf[8:12] in (b"avif", b"heic", b"heix", b"mif1") else "ton"]
    if (kopf[:4] == b"RIFF" and kopf[8:12] == b"WEBP") or (kopf[:2] == b"BM" and len(kopf) > 26
                                                          and kopf[14:18] == b"\x28\0\0\0"):
        return _T["bild"]
    if daten[0x8001:0x8006] == b"CD001" or daten[0x8001:0x8006] in (b"BEA01", b"NSR02"):
        return _T["iso"]
    if daten[-512:-508] == b"koly":
        return _T["dmg"]
    if daten[-512:-504] == b"conectix":
        return _T["vhd"]
    if _tar(kopf):
        return _T["tar"]
    if re.match(rb"(?:\xef\xbb\xbf)?\s*<(?:!doctype html|html|head|script)[\s>]", kopf[:512], re.IGNORECASE):
        return _T["html"]  # auch mit ein paar Bytes darin, die kein Text sind
    if kopf[2:4] == b"\r\n" and kopf[:1].isascii() and kopf[1:2] in (b"\x0d", b"\x0e", b"\x0f"):
        return _T["pyc"]
    if len(kopf) > 13 and kopf[0] == 0x5D and kopf[1:3] == b"\0\0" and kopf[4] in (0, 1, 2, 4, 8):
        return _T["lzma"]
    return _text_art(daten, kopf, name) if ist_text(daten) else _T["daten"]


def _text_art(daten: bytes, kopf: bytes, name: str) -> Typ:
    if kopf[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\0" in kopf[:64]:
        kopf = als_text(kopf).encode("utf-8", "replace")
    rein = kopf.lstrip(b"\xef\xbb\xbf \t\r\n")
    if _MASCHINE.match(kopf) or endung(name) in SKRIPTE:
        return _T["skript"]
    zeilen = _KOPFZEILE.findall(kopf[:4096])
    if len(zeilen) >= 2 and _KOPFZEILE.match(rein):
        return _T["mail"]
    if re.search(rb"<svg[\s>]", kopf[:4096], re.IGNORECASE) and rein[:1] == b"<":
        return _T["svg"]
    if _SEITE.search(kopf) and (rein[:1] == b"<" or endung(name) in ("html", "htm", "hta", "xhtml")
                                or len(_SEITE.findall(kopf)) >= 3):
        return _T["html"]
    return _T["text"]


#: Endungen, hinter denen Text steckt, den ein Rechner ausfuehrt.
SKRIPTE = frozenset(
    "js jse mjs cjs vbs vbe wsf wsh hta ps1 psm1 psd1 bat cmd sh bash zsh ksh command py pyw pl rb "
    "php phtml asp aspx jsp lua au3 ahk scpt applescript reg inf sct url settingcontent-ms "
    "library-ms desktop service xsl vb bas gradle".split())


def endung(name: str) -> str:
    """Die letzte Endung, klein geschrieben und ohne Punkt."""
    letzter = re.split(r"[\\/]", name)[-1].rstrip(" .")
    return letzter.rpartition(".")[2].lower() if "." in letzter else ""


def _zip_art(daten: bytes, kopf: bytes) -> str:
    """Welche Art ZIP: App, Java, Office -- an den Namen der Eintraege."""
    ende = daten[-(1 << 20):] if len(daten) > KOPF else b""
    alles = kopf + ende
    if b"AndroidManifest.xml" in alles and (b"classes.dex" in alles or b"resources.arsc" in alles):
        return "apk"
    if b"BundleConfig.pb" in alles or (b".apk" in alles and b"manifest.json" in alles):
        return "appbund"
    if b"[Content_Types].xml" in alles or b"word/document" in alles:
        for teil, art in ((b"word/", "docx"), (b"xl/", "xlsx"), (b"ppt/", "pptx")):
            if teil in alles:
                return art
    if kopf[30:38] == b"mimetype":
        return "epub" if b"epub+zip" in kopf[:128] else "odf"
    if b"Payload/" in alles and b".app/Info.plist" in alles:
        return "ipa"
    if b"META-INF/MANIFEST.MF" in alles and b".class" in alles:
        return "jar"
    if b"manifest.json" in alles and (b"background" in alles or b"_locales/" in alles):
        return "erweiterung"
    return "zip"


def _ole_art(daten: bytes) -> str:
    """Alte Office-Datei, Installationspaket oder Outlook-Nachricht -- an der Kennung der Wurzel."""
    try:
        groesse = 1 << int.from_bytes(daten[30:32], "little")
        ort = (int.from_bytes(daten[48:52], "little") + 1) * groesse
    except (IndexError, OverflowError):
        return "ole"
    kennung = daten[ort + 80:ort + 96]
    if kennung in (bytes.fromhex("84100c0000000000c000000000000046"),
                   bytes.fromhex("86100c0000000000c000000000000046")):
        return "msi"
    if "__nameid_version1.0".encode("utf-16-le") in daten[:1 << 20]:
        return "msg"
    return "ole"

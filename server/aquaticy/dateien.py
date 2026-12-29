"""Dateien, die Aquaticy selbst erstellt und in den Chat legt (20.3.0).

Python, Text, CSV, HTML und alles andere aus Text entsteht direkt; PDF, Word und Excel schreiben
``pdf_schreiben.py`` und ``office_schreiben.py``. Jede Datei gehoert zu ihrem Chat: Sie liegt
verschluesselt im Profil (``dateien/``), zaehlt zum Speicher des Kontos und geht mit dem Chat.

Der Name kommt vom Modell und damit manchmal aus fremdem Text. Er steht darum nie im Dateisystem,
wird gesaeubert und geht beim Herunterladen nur als Anhang hinaus -- angezeigt wird nie etwas.
"""

from __future__ import annotations

import ast
import contextlib
import json
import re
import secrets
import time
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

DATEI_ID = re.compile(r"[0-9]{13}-[0-9a-f]{24}")
MAX_BYTES = 25_000_000
#: So viel Text nimmt Aquaticy fuer eine Datei an.
MAX_TEXT = 2_000_000
#: Je Antwort und je Profil. Darueber weicht die aelteste Datei.
JE_ANTWORT, JE_PROFIL = 10, 300
MAX_NAME = 100

#: Aus Text laesst sich so eine Datei nicht machen. Dahinter: was stattdessen geht.
NICHT_MOEGLICH = {
    **dict.fromkeys(("doc", "odt", "rtf", "pages", "dot", "dotx", "docm"), "docx"),
    **dict.fromkeys(("xls", "ods", "numbers", "xlsm", "xlsb"), "xlsx"),
    **dict.fromkeys(("ppt", "pptx", "odp", "key", "epub", "mobi"), "pdf"),
    **dict.fromkeys(("png", "jpg", "jpeg", "gif", "webp", "bmp", "ico", "heic", "tif", "tiff",
                     "mp3", "wav", "ogg", "flac", "m4a", "mp4", "mov", "avi", "mkv", "webm",
                     "zip", "rar",
                     "7z", "gz", "tar", "xz", "bz2", "exe", "dll", "msi", "com", "scr", "pif",
                     "bin", "iso", "dmg", "app", "apk", "ipa", "deb", "rpm", "jar", "class", "pyc",
                     "so", "dylib", "lnk", "sqlite", "db", "ttf", "otf", "woff", "woff2"), ""),
}
#: Ein Doppelklick fuehrt so eine Datei aus. Nach fremdem Text fragt Aquaticy vorher.
STARTET = frozenset((
    "bat", "cmd", "ps1", "psm1", "vbs", "vbe", "js", "jse", "mjs", "wsf", "wsh", "hta", "reg",
    "command", "sh", "desktop", "url", "webloc", "inf", "scf", "cpl", "gadget", "applescript",
    "html", "htm", "xhtml", "svg", "mht", "mhtml", "xml", "chm", "py", "pyw", "exe", "msi", "com",
    "scr", "pif", "jar", "lnk", "dll", "app", "apk", "deb", "rpm", "docm", "xlsm", "xlsb", "dotm"))
#: Von diesen startet Windows oder der Mac jede ohne weiteres Zutun, und kaum jemand bittet darum.
#: Nach fremdem Text fragt Aquaticy, bevor es so eine Datei in den Chat legt.
NUR_MIT_JA = STARTET - frozenset(("html", "htm", "xhtml", "svg", "xml", "js", "mjs", "sh", "py",
                                  "pyw", "url", "webloc"))
#: Texte und Daten. Alles andere ist ein Programm und geht durch den Schutzfilter.
_KEIN_PROGRAMM = frozenset(("", "pdf", "docx", "xlsx", "csv", "tsv", "md", "markdown", "txt",
                            "json", "jsonl", "ics", "vcf", "tex", "bib", "srt", "vtt", "log",
                            "yaml", "yml", "toml", "ini", "cfg", "conf"))
#: Diese Endungen brauchen am Zeilenende CR und LF.
_CRLF = frozenset(("bat", "cmd", "ics", "vcf", "reg", "vbs"))
_ARTEN = {
    "py": "Python", "md": "Markdown", "txt": "Text", "csv": "CSV", "tsv": "TSV", "json": "JSON",
    "html": "HTML", "htm": "HTML", "css": "CSS", "js": "JavaScript", "ts": "TypeScript",
    "pdf": "PDF", "docx": "Word", "xlsx": "Excel", "xml": "XML", "yaml": "YAML", "yml": "YAML",
    "sql": "SQL", "sh": "Shell", "svg": "SVG", "zip": "ZIP", "ics": "Kalender", "java": "Java",
    "c": "C", "cpp": "C++", "cs": "C#", "go": "Go", "rs": "Rust", "php": "PHP", "rb": "Ruby",
    "png": "Bild", "jpg": "Bild", "jpeg": "Bild", "gif": "Bild", "webp": "Bild"}
_VERBOTEN = re.compile(r'[\x00-\x1f\x7f/\\<>:"|?*\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]+')
_WINDOWS = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", re.IGNORECASE)


class DateiFehler(ValueError):
    """Diese Datei geht nicht -- mit einem Satz, warum (deutsch, englisch)."""

    def __init__(self, text: str, en: str = "") -> None:
        super().__init__(text)
        self.en = en or text


def warum(fehler: BaseException, englisch: bool = False) -> str:
    """Der Satz zu einem Fehler, in der Sprache des Nutzers."""
    return str(getattr(fehler, "en", "") or fehler) if englisch else str(fehler)


# -- Namen ----------------------------------------------------------------------------------------

def name_sauber(name: object, vorgabe: str = "datei.txt") -> str:
    """Ein Dateiname ohne Ordner, Steuerzeichen und Zeichen, die Windows nicht kennt."""
    text = unicodedata.normalize("NFC", str(name or "")).encode("utf-8", "ignore").decode("utf-8")
    text = _VERBOTEN.sub(" ", text.replace("\\", "/").rstrip("/ ").rpartition("/")[2])
    text = " ".join(text.split()).strip(" ").rstrip(". ")
    if not text or not text.strip("._- "):
        return vorgabe
    if _WINDOWS.match(text):
        text = "_" + text
    if text[0] == "." and text[1:].lower() in _ARTEN:  # Vom Namen blieb nur die Endung.
        text = "datei" + text
    # "Rechnung.pdf.bat" soll wie eine PDF aussehen: Die falsche Endung faellt weg.
    while endung(text) in STARTET and endung(text.rpartition(".")[0]) in _KEIN_PROGRAMM - {""}:
        stamm, _, ende = text.rpartition(".")
        text = stamm.rpartition(".")[0].rstrip(". ") + "." + ende
    if len(text) > MAX_NAME:
        stamm, punkt, ende = text.rpartition(".")
        text = (stamm[:MAX_NAME - len(ende) - 1].rstrip(". ") + "." + ende
                if punkt and len(ende) <= 12 else text[:MAX_NAME].rstrip(". "))
    return text


def endung(name: str) -> str:
    stamm, punkt, ende = name.rpartition(".")
    return ende.lower() if punkt and stamm else ""


def ist_programm(name: object) -> bool:
    """Code und Skripte pruefen die Leitplanken wie Code in der virtual machine."""
    return endung(name_sauber(name)) not in _KEIN_PROGRAMM


def art_text(name: str) -> str:
    """Was auf der Karte steht: "PDF", "Python" oder die Endung selbst."""
    ende = endung(name)
    return _ARTEN.get(ende, ende.upper()[:8] or "Datei")


def anhang_kopf(name: str) -> str:
    """Content-Disposition fuer jeden Dateinamen (RFC 6266).

    20.2.5: Kopfzeilen koennen nur Latin-1. Ein Name auf Kyrillisch oder Chinesisch brach den
    Download aus der virtual machine ab, bevor das erste Byte kam.
    """
    schlicht = "".join(z if z.isascii() and z not in '"\\' else "_" for z in name)
    kopf = f'attachment; filename="{schlicht}"'
    return kopf if schlicht == name else f"{kopf}; filename*=UTF-8''{quote(name, safe='')}"


def name_aus(text: str, ende: str) -> str:
    """Ein Dateiname aus einer Ueberschrift oder Frage: "Kündigung Mietvertrag.pdf"."""
    worte = re.sub(r"[^\w\s.,&+-]+", " ", unicodedata.normalize("NFC", text))
    kurz = " ".join(worte.split())[:60]
    if len(" ".join(worte.split())) > 60:
        kurz = kurz.rpartition(" ")[0] or kurz
    return name_sauber((kurz.strip(" .,-_") or "Aquaticy") + "." + ende)


# -- Inhalt ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Fertig:
    """Eine Datei, bereit zum Ablegen. ``hinweis``: was der Nutzer oder das Modell wissen soll.

    ``quelle``: bei PDF, Word und Excel der Text, aus dem sie entstand. Daraus wird spaeter eine
    andere Datei, ohne dass Ueberschriften und Tabellen verloren gehen (20.4.1).
    """

    name: str
    daten: bytes
    hinweis: str = ""
    quelle: str = ""


_ZAUN = re.compile(r"\A\s*(`{3,}|~{3,})[^\n`]*\n(.*?)\n?[ \t]*\1[ \t]*\s*\Z", re.DOTALL)


def ohne_zaun(text: str) -> str:
    """Modelle schicken Code gern in ```python ... ``` -- das gehoert nicht in die Datei."""
    treffer = _ZAUN.match(text)
    return treffer[2] if treffer and treffer[1] not in treffer[2] else text


def erstellen(name: object, inhalt: object, *, sprache: str = "de") -> Fertig:
    """Macht aus Text eine Datei. Die Endung im Namen entscheidet, welche.

    Raises:
        DateiFehler: leer, zu gross oder eine Art, die aus Text nicht geht.
    """
    text = inhalt if isinstance(inhalt, str) else "" if inhalt is None else json.dumps(
        inhalt, ensure_ascii=False, indent=2)
    text = text.encode("utf-8", "replace").decode("utf-8")
    sauber = name_sauber(name)
    ende = endung(sauber)
    if ende in NICHT_MOEGLICH:
        statt = NICHT_MOEGLICH[ende]
        raise DateiFehler(
            f"Eine .{ende}-Datei kann ich nicht erstellen." + (
                f" Nimm .{statt}." if statt else
                " Möglich sind PDF, Word, Excel, CSV und alles, was Text ist."),
            f"I can't create a .{ende} file." + (
                f" Use .{statt}." if statt else
                " PDF, Word, Excel, CSV and any kind of text work."))
    if not text.strip():
        raise DateiFehler("Die Datei wäre leer. Gib den Inhalt an.",
                          "The file would be empty. Tell me what goes in.")
    if len(text) > MAX_TEXT:
        raise DateiFehler("Das ist zu lang für eine Datei (höchstens 2 Millionen Zeichen).",
                          "That is too long for a file (2 million characters at most).")
    if (not ende and "." not in sauber and sauber.lower() not in (
            "dockerfile", "makefile", "license", "readme")) or (ende.isdigit() and len(ende) != 3):
        # 20.4.1: auch "Protokoll 28.12.2026" -- das Jahr ist keine Endung ("teil.001" schon).
        sauber, ende = sauber + ".txt", "txt"
    if ende in ("pdf", "docx", "xlsx"):
        return _dokument(sauber, ende, text, sprache)
    if ende not in ("md", "markdown"):
        text = ohne_zaun(text)
    text = re.sub(r"\r\n?", "\n", text)
    hinweis = pruefen(ende, text, sprache == "en")
    if ende in ("csv", "tsv"):
        text = _csv_sicher(text, ende)
    if ende in _CRLF:
        text = text.replace("\n", "\r\n")
    daten = text.encode("utf-8")
    # Excel und die alte PowerShell lesen Umlaute nur mit diesem Zeichen am Anfang richtig.
    if ende == "csv" or (ende == "ps1" and not text.isascii()):
        daten = b"\xef\xbb\xbf" + daten.removeprefix(b"\xef\xbb\xbf")
    return Fertig(sauber, daten, hinweis)


def _dokument(name: str, ende: str, text: str, sprache: str) -> Fertig:
    from aquaticy import office_schreiben, pdf_schreiben

    titel = name.rpartition(".")[0]
    try:
        if ende == "xlsx":
            text = ohne_zaun(text)
            return Fertig(name, office_schreiben.excel_aus(text, titel), quelle=text)
        if len(text) > 500_000:
            raise DateiFehler("Das ist zu lang für ein Dokument (höchstens 500.000 Zeichen).",
                              "That is too long for a document (500,000 characters at most).")
        if ende == "docx":
            return Fertig(name, office_schreiben.word_aus(text, titel, sprache=sprache),
                          quelle=text)
        daten, fehlend = pdf_schreiben.pdf_aus(text, titel, sprache=sprache)
    except (office_schreiben.OfficeFehler, pdf_schreiben.PdfFehler) as exc:
        raise DateiFehler(str(exc), exc.en) from exc
    zeichen = " ".join(fehlend[:12])
    hinweis = "" if not fehlend else (
        f"The PDF can't show these characters: {zeichen}. A Word file keeps them."
        if sprache == "en" else
        f"Diese Zeichen kann die PDF nicht zeigen: {zeichen}. In einer Word-Datei bleiben sie.")
    return Fertig(name, daten, hinweis, text)


def als_text(name: str, daten: bytes) -> str | None:
    """Der Text einer eigenen Datei -- zum Weiterarbeiten. None: Es ist keiner darin."""
    if endung(name) == "pdf":
        from aquaticy.fetch import pdf_lesen

        return pdf_lesen(daten).text or None
    if endung(name) in ("docx", "xlsx"):
        from aquaticy import dokumente

        try:
            return dokumente.oeffnen(name, daten).text or None
        except dokumente.NichtLesbar:
            return None
    if b"\0" in daten[:4096]:
        return None
    return daten.decode("utf-8-sig", "replace").replace("\r\n", "\n")


#: Eine Zelle in Anfuehrungszeichen. Sie gelten nur, wenn die Zelle genau damit beginnt und endet:
#: In 5" Rohr;=... ist das Zeichen ein Zoll.
_ZITIERT = re.compile(r'"([^"]*(?:""[^"]*)*)"(?=[ ]*(?:[;,\t\n]|\Z))')
_ZELLE = re.compile(r"[^;,\t\n]*")
_BEFEHL_INNEN = re.compile(r'[\s"]*(?:=|@\w+\(|[+-][^;,\t\n]*[|!(])')
#: Eine ganze Zelle je nach Endung: Nur sie darf als Formel stehen bleiben, auch mit Kommas darin.
_GANZ = {"csv": re.compile(r"[^;\n]{0,500}"), "tsv": re.compile(r"[^\t\n]{0,500}")}


def _csv_sicher(text: str, ende: str = "csv") -> str:
    """Zellen, die eine Tabelle als Befehl verstehen kann, bleiben Text.

    20.4.1: Zelle fuer Zelle. Vorher schuetzte ein Anfuehrungszeichen irgendwo in der Zeile den
    Rest: A;=WEBSERVICE("http://...") blieb ein Befehl. Womit Excel trennt, haengt vom Land ab.
    Darum trennen hier Semikolon, Komma und Tab, auch innerhalb von Anfuehrungszeichen.
    """
    from aquaticy.office_schreiben import formel, zelle_sicher

    if not re.search(r"(?:^|[\n;,\t\"])\s*[=+@-]", text):
        return text

    def stueck(zelle: str) -> str:
        nackt = zelle.lstrip(' "')  # "=a"b und " =b" lesen manche Tabellen auch als Formel.
        vorn = zelle[:len(zelle) - len(nackt)] if '"' in zelle[:9] else ""
        return vorn + zelle_sicher(zelle[len(vorn):])

    fertig: list[str] = []
    stelle, davor = 0, "\n"
    while stelle < len(text):
        ganz = _GANZ[ende].match(text, stelle) if davor in ("\n", ";" if ende == "csv" else
                                                            "\t") else None
        if ganz and ganz[0].lstrip()[:1] == "=" and '"' not in ganz[0] and formel(ganz[0]):
            fertig.append(ganz[0])
            stelle = ganz.end()
        elif zitat := _ZITIERT.match(text, stelle):
            innen, klar = zitat[1], zitat[1].replace('""', '"')
            if not formel(klar) or re.search(r'"\s*[=+@-]', klar):
                vorn, *rest = re.split(r"(?<=[;,\t\n])", innen)
                # Hinter einem Trenner zaehlt nur, was wirklich ein Befehl waere: "Danke, @anna"
                # bleibt.
                innen = stueck(vorn) + "".join(
                    stueck(z) if _BEFEHL_INNEN.match(z) else z for z in rest)
            fertig.append(f'"{innen}"')
            stelle = zitat.end()
        else:
            treffer = _ZELLE.match(text, stelle)
            zelle = treffer[0] if treffer else ""
            fertig.append(stueck(zelle))
            stelle += len(zelle)
        davor = text[stelle:stelle + 1]
        fertig.append(davor)
        stelle += 1
    return "".join(fertig)


def pruefen(ende: str, text: str, englisch: bool = False) -> str:
    """Ein kurzer Blick auf den Inhalt: Laesst sich Python oder JSON ueberhaupt lesen?"""
    if len(text) > 300_000:
        return ""
    if ende in ("py", "pyw"):
        try:
            ast.parse(text)
        except SyntaxError as exc:
            return (f"Python reports an error in line {exc.lineno}: {exc.msg}" if englisch else
                    f"Python meldet einen Fehler in Zeile {exc.lineno}: {exc.msg}")
        except (ValueError, RecursionError, MemoryError):
            return ""
    elif ende == "json":
        try:
            json.loads(text)
        except ValueError as exc:
            return ("This is not valid JSON: " if englisch else
                    "Das ist kein gültiges JSON: ") + str(exc)
        except RecursionError:
            return ""
    return ""


# -- Ablage ---------------------------------------------------------------------------------------

def _ordner(data_dir: Path | str) -> Path:
    pfad = Path(data_dir) / "dateien"
    if pfad.is_symlink() or pfad.resolve().parent != Path(data_dir).resolve():
        raise ValueError("Der Ordner für Dateien liegt außerhalb deines Profils.")
    pfad.mkdir(parents=True, exist_ok=True)
    return pfad


def hoechstens() -> int:
    """So gross darf eine Datei sein: nie mehr als ein Viertel vom Speicher des Kontos."""
    from aquaticy import budget

    return min(MAX_BYTES, budget.MAX_BYTES // 4)


def _namen(ordner: Path) -> list[str]:
    return sorted(p.name for p in ordner.iterdir()
                  if DATEI_ID.fullmatch(p.name) and not p.is_symlink() and p.is_file())


#: So viel vom Text einer PDF oder Tabelle bleibt zum Weiterarbeiten liegen.
MAX_QUELLE = 300_000


def ablegen(data_dir: Path | str, name: str, daten: bytes, quelle: str = "") -> dict[str, Any]:
    """Legt eine Datei verschluesselt ab. Returns: was im Verlauf und auf der Karte steht.

    *quelle*: der Text, aus dem sie entstand (:class:`Fertig`).

    Raises:
        DateiFehler: leer oder zu gross.
        StorageFull: Der Speicher des Kontos ist voll.
    """
    from aquaticy.budget import forget
    from aquaticy.privacy import write_private

    if not daten:
        raise DateiFehler("Die Datei ist leer.", "The file is empty.")
    if len(daten) > hoechstens():
        grenze = hoechstens() // 1_000_000
        raise DateiFehler(f"Die Datei ist zu groß (höchstens {grenze} MB).",
                          f"The file is too big ({grenze} MB at most).")
    ordner = _ordner(data_dir)
    kennung = f"{int(time.time() * 1000):013d}-{secrets.token_hex(12)}"
    # Der Name steht in der Datei selbst -- so passt er immer dazu.
    merken = {"quelle": quelle} if 0 < len(quelle) <= MAX_QUELLE else {}
    kopf = json.dumps({"name": name, **merken}, ensure_ascii=False).encode("utf-8") + b"\n"
    write_private(ordner / kennung, kopf + daten, data_dir)
    forget(data_dir)
    for alt in _namen(ordner)[:-JE_PROFIL]:
        with contextlib.suppress(OSError):
            (ordner / alt).unlink()
    return {"id": kennung, "name": name, "bytes": len(daten), "art": art_text(name)}


def _pfad(data_dir: Path | str, kennung: object) -> Path | None:
    wort = str(kennung or "").strip()
    if not DATEI_ID.fullmatch(wort):
        return None
    try:
        pfad = _ordner(data_dir) / wort
    except (OSError, ValueError):
        return None
    return pfad if pfad.is_file() and not pfad.is_symlink() else None


def _lesen(data_dir: Path | str, kennung: object) -> tuple[str, bytes, str] | None:
    from aquaticy.memory import CipherError
    from aquaticy.privacy import read_private

    pfad = _pfad(data_dir, kennung)
    if pfad is None:
        return None
    try:
        kopf, _, daten = read_private(pfad, data_dir).partition(b"\n")
        angaben = json.loads(kopf)
        name, quelle = angaben["name"], angaben.get("quelle")
    except (OSError, CipherError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return name_sauber(name), daten, quelle if isinstance(quelle, str) else ""


def laden(data_dir: Path | str, kennung: object) -> tuple[str, bytes] | None:
    """Name und Inhalt -- oder None, wenn es die Datei nicht (mehr) gibt."""
    datei = _lesen(data_dir, kennung)
    return datei[:2] if datei else None


def umformen(data_dir: Path | str, kennung: object, ende: str) -> tuple[str, str] | None:
    """Eine Datei aus dem Chat als Text fuer ein anderes Format (20.4.1).

    Returns: ihr Name und der neue Inhalt, leer: Das geht nicht. None: Es gibt sie nicht mehr.
    """
    from aquaticy import anhang

    datei = _lesen(data_dir, kennung)
    if datei is None:
        return None
    name, daten, quelle = datei
    text, art = quelle or als_text(name, daten) or "", endung(name)
    if art in ("md", "markdown") or (quelle and art in ("pdf", "docx")):
        if ende in ("pdf", "docx", "md"):
            return name, text
        return name, aus_antwort(text, Wunsch(ende, ""))[1]
    gedacht = "tabelle.csv" if quelle and art == "xlsx" else name
    return name, anhang.umgewandelt(anhang.Datei(gedacht, text), ende)


def loeschen(data_dir: Path | str, kennung: object) -> bool:
    pfad = _pfad(data_dir, kennung)
    if pfad is None:
        return False
    with contextlib.suppress(OSError):
        pfad.unlink()
        return True
    return False


def ids_in(meta: object) -> set[str]:
    """Die Kennungen aller Dateien in einem Verlaufseintrag -- zum Loeschen mit dem Chat."""
    liste = meta.get("files") if isinstance(meta, dict) else None
    return {str(d["id"]) for d in liste if isinstance(d, dict)
            and DATEI_ID.fullmatch(str(d.get("id") or ""))} if isinstance(liste, list) else set()


# -- Wuensche im Text -----------------------------------------------------------------------------

@dataclass(frozen=True)
class Wunsch:
    """ "Schreib eine Kündigung als PDF": Endung, der Auftrag ohne den Wunsch und ob nur die
    Antwort davor gemeint ist ("Mach daraus eine PDF").

    ``mehr``: weitere Formate ("eine PDF und eine Word-Datei"). ``frage``: "Kann ich das als PDF
    haben?" meint manchmal etwas anderes als den Chat, darum entscheidet dort ein Sprachmodell.
    ``inhalt``: der Text selbst ("notizen.txt mit dem Text Hallo").
    """

    ende: str
    rest: str
    davor: bool = False
    name: str = ""
    mehr: tuple[str, ...] = ()
    frage: bool = False
    inhalt: str = ""


_DATEI = r"[- ]?(?:dateien|datei|dokument|files?|document)"
_FORM = rf"(?:{_DATEI}|[- ]?(?:format|form|fassung|version))"
_FORMATE = (
    ("pdf", rf"pdfs?{_FORM}?"),
    ("docx", rf"(?:word|docx?){_FORM}?"),
    ("xlsx", rf"(?:excel|xlsx?)(?:{_FORM}|[- ]?(?:tabelle|liste|sheet|spreadsheet))?"),
    ("csv", rf"csv(?:{_FORM}|[- ]?tabelle)?"),
    ("md", rf"markdown{_DATEI}|\.?md{_DATEI}"),
    ("html", rf"html(?:{_DATEI}|[- ]?seite)"),
    ("json", rf"json{_DATEI}"),
    ("py", rf"(?:python|\.?py){_DATEI}"),
    ("js", rf"(?:javascript|\.?js){_DATEI}"),
    ("css", rf"css{_DATEI}"),
    ("sql", rf"sql{_DATEI}"),
    ("sh", rf"(?:shell|bash){_DATEI}"),
    ("txt", rf"(?:text|txt){_DATEI}|txt"),
    ("", r"datei(?:en)?|files?"),
)
_FORMAT = "|".join(f"(?P<f{nr}>{muster})" for nr, (_, muster) in enumerate(_FORMATE))
_VOR = (r"(?:(?:bitte|gerne?|gleich|direkt|mir|noch|auch|lieber|please|directly|also)\s+){0,2}"
        r"(?P<vor>als|in|zu|zur|zum|per|as|into|to)\s+"
        r"(?P<ein>(?:(?:eine?[nmrs]?|ne|a|an|neue?[nrs]?|fertige?[nrs]?|new)\s+){0,2})")
_ALS = re.compile(rf"(?<![\"'„“‚‘«»])[,:]?\s*\b(?:und\s+(?:gib|schick|speicher\w*|leg)\s+"
                  rf"(?:es|das|sie|ihn)?\s*)?(?:{_VOR}|im\s+(?=\w{{2,10}}[- ]?(?:format|fassung|"
                  rf"version)\b)|(?:im|in)\s+format\s+)(?:{_FORMAT})(?![\w-])", re.IGNORECASE)
_VERB = (r"(?:erstell\w*|mach\w*|schreib\w*|generier\w*|erzeug\w*|gib|geben|speicher\w*|"
         r"exportier\w*|schick\w*|leg|lege|bau\w*|create|make|write|generate|give|export|save|"
         r"build|produce)")
_BITTE = (rf"(?:(?P<tat>{_VERB})|kannst\s+du|k(?:ö|oe)nntest\s+du|(?:can|could)\s+you|brauche?|"
          r"need|want|m(?:ö|oe)chte|h(?:ä|ae)tte)")
#: "Hilfe bei einer Excel-Datei", "eine Geschichte über eine Datei": Diese Datei soll nicht her.
_OHNE_VOR = "".join(rf"(?<!\b{wort}\s)" for wort in (
    "mit", "bei", "von", "aus", "für", "fuer", "über", "ueber", "zu", "an", "auf", "ohne", "with",
    "about", "from", "of", "on", "for", "in", "to", "into", "without"))
_EINE = re.compile(rf"\b{_BITTE}\b[^.!?\n]{{0,60}}?\s{_OHNE_VOR}(?P<weg>(?:eine?[nrs]?|ne|an?)\s+"
                   rf"(?:(?:neue?[nrs]?|kurze?[nrs]?|kleine?[nrs]?|new|short|simple)\s+)?"
                   rf"(?:{_FORMAT})(?![\w-]))", re.IGNORECASE)
#: "Speichere das als Text": Nur mit so einem Wort ist eine Datei gemeint, sonst der Chat.
_ALS_TEXT = re.compile(r"\s*\b(?P<vor>als|as)\s+(?:reinen?\s+|plain\s+)?text\b(?!\s*[:\"„“])",
                       re.IGNORECASE)
_SPEICHERN = re.compile(r"\b(?:ab)?(?:speicher\w*|save|export\w*|download\w*|herunterlad\w*)\b",
                        re.IGNORECASE)
#: "(Kann ich) eine PDF (davon haben?)"
_EINE_DAVON = re.compile(rf"\b(?:eine?[nrs]?|ne|an?)\s+(?:{_FORMAT})(?![\w-])", re.IGNORECASE)
#: "nicht als PDF, sondern (als Word)"
_SONDERN = re.compile(rf"\b(?:nicht|not)\s+(?:mehr\s+)?(?:als|in|as|into)\s+(?:(?:eine?[nrs]?|"
                      rf"an?)\s+)?(?:{_FORMAT})\s*,?\s*(?:sondern|but)\s+", re.IGNORECASE)
_NICHT = re.compile(r"\b(?:nicht|kein\w*|nie|statt|anstatt|not|never|no|don['’]t|"
                    r"instead\s+of)\b\s*(?:\w+\s*)?$", re.IGNORECASE)
_ALLEIN = re.compile(rf"(?:(?:bitte|please|und|and|eine?|a)\s+){{0,3}}(?:{_FORMAT})"
                     r"(?:\s+(?:bitte|please))?[.!]?", re.IGNORECASE)
#: "(eine PDF) und eine Word-Datei"
_DAZU = re.compile(rf"\s*(?:,|&|\b(?:und|and|sowie|plus|oder|or)\b)\s*(?:(?:auch|noch|dazu|"
                   rf"also)\s+)*(?:(?:als|in|as|into)\s+)?(?:(?:eine?[nrs]?|"
                   rf"an?)\s+)?(?:{_FORMAT})(?![\w-])",
                   re.IGNORECASE)
_AM_FORMAT = re.compile(rf"(?:{_FORMAT})\s*$", re.IGNORECASE)
_ENDUNGEN = r"pdf|docx|xlsx|csv|md|txt|py|js|ts|html|css|json|sql|sh|yaml|yml|xml|ics"
#: "rechner.py" oder „Mein Bericht.pdf“ im Text: ein ausdruecklicher Dateiname ...
_NAME = re.compile(
    r"(?<![\w/.@-])(?:([\w()+-]{1,60})|[\"'„“]([^\"'„“”\n/\\]{1,60}))"
    rf"\.({_ENDUNGEN})\b(?!\w|/|\.\w)[\"'“”]?", re.IGNORECASE)
_NAMENS = r"(?:unter|mit)\s+(?:dem\s+)?(?:datei)?namen|(?:under|with)\s+the\s+(?:file\s?)?name"
#: ... und was davor stehen muss, damit er neu entstehen soll ("Inhalt von main.py" gibt es schon).
_VOR_NAME = re.compile(
    rf"(?:\b{_VERB}|\b(?:als|as|namens|named|called|in|into|to|unter|under|{_NAMENS}|mir|me|"
    rf"eine?n?|"
    r"an?)(?:\s+(?:neue[nr]?\s+|new\s+)?(?:\w+-)?(?:datei|file|dokument|document))?)\s*:?\s*$",
    re.IGNORECASE)
#: "eine PDF mit dem Namen Einkauf", "… und nenn sie Einkauf", "Nenn die Datei Einkauf und …"
_HEISST = re.compile(
    rf"(?:(?<=\w)\s+(?:{_NAMENS}|(?<=datei\s)namens|(?<=pdf\s)namens|(?<=file\s)(?:named|called)|"
    r"(?<=pdf\s)(?:named|called))|\s*(?:,\s*)?(?:\b(?:und|and)\s+)?\b(?:nenne?|benenne|call|"
    r"name)\s+(?:sie|es|ihn|das|die\s+(?:datei|pdf)|das\s+dokument|it|"
    r"the\s+file))\s+(?:[\"'„“»«]([^\"'„“”»«\n]{1,60})[\"'“”»«]|"
    r"([^\s\"'„“”.,;:!?][^\n.,;:!?\"'„“”]{0,60}?"
    rf"(?:\.(?:{_ENDUNGEN}))?)(?=\s*(?:[.,;:!?]|$)|\s+(?:und|and|als|as|ab|bitte|"
    rf"please)\b))", re.IGNORECASE)
_FRAGE = re.compile(
    r"\s*(?:wie|was|warum|wieso|weshalb|wozu|wann|wo|wer|welche[rsnm]?|kann\s+(?:man|ich|aquaticy)|"
    r"k(?:ö|oe)nn(?:t?en?)\s+(?:wir|ich|man)|"
    r"darf|muss|soll|ist|sind|gibt\s+es|geht|brauche?\s+ich|how|what|why|when|where|who|which|is|"
    r"are|does|do|(?:can|could|may)\s+(?:i|we|one|you\s+(?:read|open|view))|should|must)\b"
    r"|[^.!?]{0,80}\b(?:lesen|(?:ö|oe)ffnen|ansehen|anschauen|verstehen|read|open|view)\s*\?",
    re.IGNORECASE)
#: "Kann ich das als PDF haben?", "Gibt es das auch als Word?": hoeflich gebeten, nicht gefragt.
_DARF_ICH = re.compile(
    r"\s*(?:(?:und|and|ok|okay|super|danke|thanks|dann)[\s,]+){0,3}(?:(?:kann|k(?:ö|oe)nnte?|k(?:ö|"
    r"oe)nn(?:t?en)|d(?:ü|ue)rfte)\s+(?:ich|wir|man)\s[^.!?\n]{0,80}?\b(?:haben|bekommen|kriegen|"
    r"(?:herunter|runter)laden|downloaden)|(?:can|could|may)\s+(?:i|we)\s+(?:\w+\s+)?(?:have|get|"
    r"download)\s[^.!?\n]{0,80}?|(?:gibt\s+es|gibt['’]?s|gibts|geht|hast\s+du|do\s+you\s+have|"
    r"have\s+you\s+got|is\s+there)\s+"
    r"[^.!?\n]{0,60}?)\s*(?:bitte|please)?\s*[?.!]*\s*$", re.IGNORECASE)
#: Bleibt nur das uebrig, ist die Antwort davor gemeint.
_NUR_DAS = re.compile(
    r"(?:\s|[,.:!?]|\b(?:kannst|k(?:ö|oe)nntest|du|bitte|mir|uns|das|dies|daraus|draus|davon|"
    r"dies(?:e|es|en)|es|die|den|deine|letzte|antwort|text|alles|ganze|noch|auch|mal|einmal|jetzt|"
    r"nun|dann|und|ok|okay|gern|gerne|fertig|geben?|gib|mach\w*|erstell\w*|speicher\w*|"
    r"exportier\w*|schick\w*|leg\w*|haben|will|m(?:ö|oe)chte|h(?:ä|ae)tte|ich|wandl\w*|wandel\w*|"
    r"um|umwandeln|konvertier\w*|pack\w*|can|could|you|please|me|this|that|it|the|answer|last|make|"
    r"turn|convert|save|export|give|create|put|now|also|as|i|want|need|would|like|have|whole|all|"
    # 20.4.1: "Kann ich das haben?", "Druck das", "Nochmal"
    r"kann|k(?:ö|oe)nnte?n?|wir|man|geht|gibt|gibts|bekommen|kriegen|(?:her|r)unterladen|"
    r"downloaden|ausgeben|ausdrucken|druck\w*|aus|ab|sie|ihn|lieber|stattdessen|nochmals?|"
    r"noch\s*mal|erneut|again|print|get|we|may|instead|download|send|bekomme?|brauche?|gleich|"
    r"direkt|einfach|just|hast|schreib\w*|write|trag\w*|ein|do|w(?:ä|ae)re?|super|toll|besser|"
    r"sch(?:ö|oe)n|praktisch|great|nice|better|aber|but|nur|only|als\s+(?:tabelle|liste)|"
    r"as\s+a\s+(?:table|list))\b)*",
    re.IGNORECASE)
#: So heisst eine Antwort oft: "Gib mir die Liste als PDF". Ohne Sprachmodell ist sie gemeint.
_STUECK = re.compile(
    r"\b(?:die|den|das|der|dies\w*|deine[nr]?|the|this|that|your)\s+(?:(?:ganze[nr]?|letzte[nr]?|"
    r"fertige[nr]?|last|whole)\s+)?(?:liste|tabelle|text|brief|vorlage|rezept|antwort|"
    r"[(ue)ü]bersicht|plan|(?:k(?:ü|ue)ndig|einlad|bewerb|entschuldig)ung|zusammenfassung|"
    r"stichpunkte|beschwerde|checkliste|packliste|einkaufsliste|protokoll|list|table|letter|"
    r"template|recipe|answer|summary|"
    r"invitation)\b", re.IGNORECASE)


def meint_antwort(wunsch: Wunsch) -> bool:
    """ "Gib mir die Liste als PDF": Gemeint ist, was schon dasteht (fuer Standard und Max)."""
    return wunsch.davor or bool(_NUR_DAS.fullmatch(_STUECK.sub(" ", wunsch.rest, count=1)))


# Was nur so aussieht wie ein Wunsch (20.4.1). Vorher legte Aquaticy mit jedem Modell eine Datei
# dazu, wenn jemand schrieb: "Ich habe die Rechnung als PDF bekommen, was soll ich tun?"
_SATZTEIL = r"[^.!?,;:\n]*$"
#: "Ich habe den Vertrag als PDF ..." -- er ist schon da.
_IST_DA = re.compile(
    rf"\b(?:habe?|haben|hat|hatten?|wurde|bekam\w*|erhielt\w*)\b(?!\s+(?:gern|lust)){_SATZTEIL}|"
    r"\b(?:i|we|he|she|they|you)(?:\s+\w+)?(?:\s+|['’]ve\s+)(?:got|received|downloaded|saved|found|"
    rf"lost|have|had)\b{_SATZTEIL}", re.IGNORECASE)
#: "Ich schreibe gerade eine Bewerbung in Word", "wie ich eine Webseite als PDF speichere"
_SAGT_NUR = re.compile(
    rf"\b(?:ich|wir|er|man|i|we|he|she|they)\s+(?:\w+\s+)?{_VERB}\b{_SATZTEIL}|"
    rf"\b(?:(?:wie|warum|wieso|womit|how|why)\s+(?:du|to|you)|(?:wie|ob|warum|wieso|womit|wo|wann|"
    r"dass|wenn|how|whether|why|where|when|if)\s+(?:man|ich|wir|er|sie|es|i|we|one|he|she|they|it))"
    rf"\b{_SATZTEIL}", re.IGNORECASE)
_WILL = re.compile(rf"\b(?:{_VERB}|bitte|please|brauche?|m(?:ö|oe)chte|will|need|want)\b",
                   re.IGNORECASE)
_HER_DAMIT = re.compile(
    r"\b(?:erstell|mach|schreib|erzeug|generier|exportier|speicher|wand|konvertier|pack|leg|trag|"
    r"bau|[uü]bertrag|export|convert|turn|put|save|mak|creat|writ|build|"
    r"generat)\w*\b", re.IGNORECASE)
#: "ein Skript, das CSV in PDF umwandelt": Das macht das Skript, nicht Aquaticy.
_MACHT_ETWAS = re.compile(
    r"\b(?:eine?n?|an?|some)\s+(?:[\w-]+\s+){0,2}?(?:[\w-]*(?:skripts?|scripts?|programme?|"
    r"programs?|apps?|tools?|funktion|function|makro|macro|befehl|command|webseite|website|dienst|"
    r"service))\b[^.!?\n]*$", re.IGNORECASE)
#: "(Ich möchte eine PDF) bearbeiten"
_ANDERE_TAT = re.compile(
    r"\s*(?:[^.!?,\n]{0,40}\s)?(?<!zum\s)(?:bearbeiten|(?:ö|oe)ffnen|lesen|ausf(?:ü|ue)llen|"
    r"unterschreiben|signieren|zusammenf(?:ü|ue)gen|zusammenf(?:ü|ue)hren|teilen|trennen|aufteilen|"
    r"(?:aus)?drucken|verschicken|versenden|komprimieren|verkleinern|sch(?:ü|ue)tzen|entsperren|"
    r"hochladen|l(?:ö|oe)schen|kaufen|anh(?:ä|ae)ngen|umwandeln|konvertieren|reparieren|ansehen|"
    r"durchsuchen|[uü]bersetzen|edit|open|read|fill|sign|merge|split|print|compress|protect|unlock|"
    r"upload|delete|convert|repair|view|attach|translate)\b", re.IGNORECASE)
#: "(... als PDF), was soll ich tun?"
_FRAGT_DANN = re.compile(
    r"[^.!?,\n]{0,60}\s*[,;–-]\s*(?:und\s+|and\s+|aber\s+|but\s+)?(?:was|wie|warum|wieso|wo|wann|"
    r"wer|welche\w*|ob|kann|soll|muss|darf|what|how|why|where|when|who|which|should|"
    r"is)\b[^.!]*\?\s*$",
    re.IGNORECASE)


def _nur_erwaehnt(davor: str, danach: str, treffer: re.Match[str], ende: str) -> bool:
    """Kommt das Format nur vor, ohne dass jemand so eine Datei will?"""
    vor, ein = (str(treffer.groupdict().get(g) or "").strip().lower() for g in ("vor", "ein"))
    rest = _aufraeumen(davor + " " + danach)
    if not ende and not ein and vor in ("in", "zu", "zur", "zum", "to", "into"):
        return True  # "Füge Butter zur Datei hinzu"
    if vor in ("zur", "zum") and not _NUR_DAS.fullmatch(rest):
        return True  # "Stelle Fragen zum Word-Dokument"
    if ende == "docx" and ein in ("a", "an") and treffer[0].lower().endswith(" word"):
        return True  # "in a word"
    if _SAGT_NUR.search(davor) or _NICHT.search(davor):
        return True
    teil = _IST_DA.search(davor)
    if teil and not _WILL.search(davor[teil.end() - len(teil[0]):]):
        return True
    if vor in ("in", "into", "to", "zu") or (vor == "" and not treffer.groupdict().get("weg")):
        if ende in ("pdf", "docx", "xlsx", "csv") and _MACHT_ETWAS.search(davor):
            return True
        if (vor == "in" and not ein and not _NUR_DAS.fullmatch(rest)
                and not _HER_DAMIT.search(davor + " " + danach)):
            return True  # "Erkläre mir den SVERWEIS in Excel"
    if _FRAGT_DANN.match(danach) and not re.search(rf"\b{_VERB}\b", davor, re.IGNORECASE):
        return True
    weg = treffer.groupdict()
    return bool(weg.get("weg") and not weg.get("tat") and _ANDERE_TAT.match(danach))


def gewuenscht(text: str) -> Wunsch | None:
    """Will der Nutzer eine Datei? "Wie macht man eine PDF?" ist kein Wunsch, sondern eine Frage."""
    roh = " ".join(str(text or "")[:2000].split())
    if not roh:
        return None
    roh = _SONDERN.sub("", roh)
    if _DARF_ICH.match(roh) and (treffer := _ALS.search(roh) or _EINE_DAVON.search(roh)):
        rest = _aufraeumen(roh[:treffer.start()] + " " + roh[treffer.end():])
        wunsch = Wunsch(_format_von(treffer), rest, bool(_NUR_DAS.fullmatch(rest)), frage=True)
        # "Gibt es das Buch auch als PDF?" meint das Buch.
        return wunsch if wunsch.ende and meint_antwort(wunsch) else None
    if _FRAGE.match(roh):
        return None
    genannt = _NAME.search(roh)
    if genannt and _VOR_NAME.search(roh[:genannt.start()]):
        vorn = re.sub(rf"\b(?:als|as|namens|named|called|unter|under|{_NAMENS}|eine?\s+datei|"
                      rf"a\s+file)"
                      r"\s*$", "", roh[:genannt.start()], flags=re.IGNORECASE)
        ohne_in = re.sub(r"\b(?:in|into|to)\s*$", "", vorn, flags=re.IGNORECASE)
        rest = _aufraeumen(vorn + _ohne_mit(roh[genannt.end():]))
        nur_das = _aufraeumen(ohne_in + roh[genannt.end():])
        if _NUR_DAS.fullmatch(nur_das):  # "Schreib das in Einkauf.txt"
            rest = nur_das
        return Wunsch(genannt[3].lower(), rest, bool(_NUR_DAS.fullmatch(rest)),
                      name_sauber(f"{genannt[1] or genannt[2]}.{genannt[3]}"),
                      inhalt=_woertlich(text))
    heisst = _heisst(roh)
    if heisst:
        ohne = _aufraeumen(roh[:heisst.start()] + " " + roh[heisst.end():])
        ohne = re.sub(r"^(?:und|and|,)\s+", "", ohne, flags=re.IGNORECASE)
        name = name_sauber(heisst[1] or heisst[2], "")
        benannt = _wunsch_in(ohne)
        if benannt is None and re.fullmatch(_ENDUNGEN, endung(name)):
            benannt = _mit_rest(endung(name), ohne, ())
        if benannt is not None:
            return replace(benannt, name=name, inhalt=_woertlich(text))
    schlicht = _wunsch_in(roh)
    return replace(schlicht, inhalt=_woertlich(text)) if schlicht is not None else None


def _heisst(roh: str) -> re.Match[str] | None:
    """Der Name, den die Datei bekommen soll."""
    treffer = _HEISST.search(roh)
    # "eine Urkunde mit dem Namen Anna als PDF": So heisst die Urkunde, nicht die Datei.
    passt = treffer and (
        re.match(r"[\s,]*(?:und|and)?\s*(?:nenn|benenn|call|name)", treffer[0], re.IGNORECASE)
        or _AM_FORMAT.search(roh[:treffer.start()]) or _NUR_DAS.fullmatch(roh[:treffer.start()]))
    return treffer if passt else None


def wunschname(text: str) -> str:
    """ "Speichere das unter dem Namen Studio" -> "Studio", auch ohne ein Format. Sonst leer."""
    treffer = _heisst(" ".join(str(text or "")[:2000].split()))
    return name_sauber(treffer[1] or treffer[2], "") if treffer else ""


def _wunsch_in(roh: str) -> Wunsch | None:
    als_text = _ALS_TEXT.search(roh)
    if als_text and _SPEICHERN.search(roh) and not _nur_erwaehnt(
            roh[:als_text.start()], roh[als_text.end():], als_text, "txt"):
        return _mit_rest("txt", roh[:als_text.start()] + " " + roh[als_text.end():], ())
    for treffer in _ALS.finditer(roh):
        davor, danach, ende = roh[:treffer.start()], roh[treffer.end():], _format_von(treffer)
        if not _nur_erwaehnt(davor, danach, treffer, ende):
            danach, mehr = _weitere(danach, ende)
            return _mit_rest(ende, davor + " " + danach, mehr)
    for treffer in _EINE.finditer(roh):
        davor, danach, ende = roh[:treffer.start("weg")], roh[treffer.end():], _format_von(treffer)
        if not _nur_erwaehnt(davor, danach, treffer, ende):
            danach, mehr = _weitere(danach, ende)
            return _mit_rest(ende, davor + _ohne_mit(danach), mehr)
    allein = _ALLEIN.fullmatch(roh)  # "PDF bitte"
    return Wunsch(_format_von(allein), "", True) if allein else None


#: "Schreib einen Brief und mach (eine PDF) daraus": Ohne den Wunsch bleibt der Brief.
_SCHLUSS = re.compile(
    rf"\s*(?:,\s*)?\b(?:und|and|then|dann)\s+(?:dann\s+)?(?:{_VERB}|wandel\w*|wandl\w*|turn|"
    rf"convert)"
    r"(?:\s+(?:mir|bitte|me|daraus|davon|draus|es|das|sie|ihn|it|that|this|them|um|out\s+of|of|"
    r"from|into))*\s*([.!]?)$", re.IGNORECASE)


def _mit_rest(ende: str, rest: str, mehr: tuple[str, ...]) -> Wunsch:
    rest = _aufraeumen(rest)
    kurz = _SCHLUSS.sub(r"\1", rest).strip()
    rest = kurz if kurz.strip(" .!") else rest
    return Wunsch(ende, rest, bool(_NUR_DAS.fullmatch(rest)), mehr=mehr)


def _weitere(danach: str, erstes: str) -> tuple[str, tuple[str, ...]]:
    """ " und eine Word-Datei, bitte" -> (" bitte", ("docx",)). Bei "oder" gilt das erste."""
    mehr: list[str] = []
    while len(mehr) < 5 and (treffer := _DAZU.match(danach)):
        ende = _format_von(treffer)
        if not ende:
            break
        if ende != erstes and ende not in mehr and not re.match(
                r"\s*(?:oder|or)\b", treffer[0], re.IGNORECASE):
            mehr.append(ende)
        danach = danach[treffer.end():]
    return danach, tuple(mehr)


_WOERTLICH = re.compile(
    r"\b(?:mit\s+(?:dem\s+|folgendem\s+|diesem\s+)?(?:text|inhalt)|with\s+(?:the\s+|this\s+)?"
    r"(?:text|contents?))\s*(?::\s*|(?=[\"'„“»]))(?P<a>\S.*)|"
    r"\b(?:mit\s+dem\s+(?:text|inhalt)|with\s+the\s+(?:text|content))\s+(?P<b>\S.*)|"
    r"(?:\bmit|\bwith|\bdarin|\binhalt|\bcontent)\s*:\s*(?P<c>\S.*)", re.IGNORECASE | re.DOTALL)


def _woertlich(text: str) -> str:
    """Der Text, den der Nutzer selbst fuer die Datei nennt: "... mit dem Text Hallo Welt"."""
    treffer = _WOERTLICH.search(str(text or "")[:MAX_TEXT])
    if not treffer:
        return ""
    worte = (treffer["a"] or treffer["b"] or treffer["c"]).strip()
    zitat = re.fullmatch(r"[\"'„“»]([^\"'„“”»«]+)[\"'“”«]\s*[.!]?", worte)
    return zitat[1].strip() if zitat else worte


def _ohne_mit(text: str) -> str:
    """ "(eine PDF) mit einer Einkaufsliste" -> "eine Einkaufsliste" """
    text = re.sub(r"^\s*(?:mit|über|ueber|zu|zum|zur|für|fuer|von|aus|with|about|of|for|on)\s+"
                  r"(?=\S)", " ", text, count=1, flags=re.IGNORECASE)
    return re.sub(r"^\s*eine([mr])\b", lambda t: " einen" if t[1] == "m" else " eine", text)


def _format_von(treffer: re.Match[str]) -> str:
    return next(ende for nr, (ende, _) in enumerate(_FORMATE) if treffer[f"f{nr}"])


def _aufraeumen(text: str) -> str:
    text = re.sub(r"\s+([,.!?:;])", r"\1", " ".join(text.split()))
    return re.sub(r"[,:;]+(?=[.!?]|$)", "", text).strip(" ,;:")


_ANFANG = re.compile(
    rf"\s*(?:(?:bitte|please|kannst\s+du|k(?:ö|oe)nntest\s+du|can\s+you|could\s+you|"
    rf"ich\s+(?:brauche|m(?:ö|oe)chte|will|h(?:ä|ae)tte\s+gern)|i\s+(?:need|want))\s+)*"
    rf"(?:{_VERB}\s+)?(?:(?:mir|uns|me|us|bitte|mal|doch|please)\s+)*"
    r"(?:(?:eine?[nrms]?|die|der|das|den|an?|the)\s+)?", re.IGNORECASE)


#: "(Kannst du mir) eine Packliste (machen?)"
_MODAL = re.compile(r"\s*(?:bitte\s+|please\s+)?(?:kannst|k(?:ö|oe)nn\w*|kann|can|could|"
                    r"ich\s+(?:will|m(?:ö|oe)chte|h(?:ä|ae)tte)|i\s+want|leg)\b", re.IGNORECASE)
_AM_ENDE = re.compile(
    r"\s+(?:(?:bitte|mal|gerne?|please)\s+)*(?:machen|erstellen|schreiben|schicken|geben|anlegen|"
    r"an|generieren|erzeugen|bauen|speichern|exportieren|ausgeben|zusammenstellen|haben|bekommen|"
    r"for\s+me)\s*[?.!]*\s*$", re.IGNORECASE)


def mit_endung(name: str, ende: str) -> str:
    """ "Einkauf" oder "Einkauf.pdf" -> "Einkauf.docx" """
    if endung(name) == ende:
        return name
    stamm = name.rpartition(".")[0] if re.fullmatch(_ENDUNGEN, endung(name)) else name
    return name_sauber(f"{stamm}.{ende}")


def _titel(inhalt: str) -> str:
    """Ueberschrift, fette erste Zeile oder Betreff -- ohne Platzhalter wie "[Vertrag angeben]"."""
    anfang = inhalt[:20_000]
    treffer = (re.search(r"^\s{0,3}#{1,3}\s+(\S.*)$", anfang, re.MULTILINE)
               or re.match(r"\s*\*\*([^*:\n]{3,80})\*\*(?:\s*\([^)\n]{0,40}\))?\s*(?:\n|$)", anfang)
               or re.search(r"^\**(?:Betreff|Subject):?\**:?\s+(\S.*)$", anfang,
                            re.MULTILINE | re.IGNORECASE))
    if not treffer:
        return ""
    klar = re.sub(r"\[[^\]\n]*\](?!\()", " ", treffer[1])
    return " ".join(re.sub(r"[*_`#\[\]]+", "", klar).split())


def name_fuer(wunsch: Wunsch, ende: str, inhalt: str, frage: str = "") -> str:
    """Wie die Datei heisst: wie gewuenscht, sonst nach Ueberschrift, Betreff oder Frage."""
    if wunsch.name:
        return mit_endung(wunsch.name, ende)
    titel = _titel(inhalt)
    if titel:
        return name_aus(titel, ende)
    worte = wunsch.rest
    if wunsch.davor:
        davor = gewuenscht(frage)  # "Schreib eine Packliste als PDF" heisst nicht "... als PDF".
        worte = davor.rest if davor is not None and davor.rest else frage
    if _MODAL.match(worte):
        worte = _AM_ENDE.sub("", worte)
    return name_aus(_ANFANG.sub("", worte, count=1), ende)


# -- Hat eine Antwort Inhalt? ---------------------------------------------------------------------

#: Was Aquaticy nur dazu sagt: fertig, gespeichert, nicht gefunden (agent.py, drive_chat.py).
_MELDUNG = re.compile(
    r"\s*(?:(?:Fertig|Done)\. \*\*|(?:Gespeichert|Saved): \*\*|\*\*[^*\n]{1,120}\*\* (?:hat dieses "
    r"Format schon|already has this format)|(?:Hier (?:ist|sind)|Here (?:is|are)) \*\*[^\n]{1,"
    r"900}? (?:aus deinem|from your) Drive\.|Das liegt schon in deinem Drive|That is already in "
    r"your Drive|Gut, (?:ich speichere nichts|[^\n]{1,140} bleibt in deinem Drive)|Okay, (?:I "
    r"won['’]t save|[^\n]{1,140} stays in your Drive)|Zu „[^“\n]{0,200}“ finde ich in de|In deinem "
    r"Drive finde ich keine|I can['’]t find a |Das passt auf mehrere Dateien|Several files match|"
    r"Ähnlich klingt diese|This sounds similar|Den Ordner „|There is no folder|Was soll ich "
    r"speichern|What should I save|Ja\. Sag mir, was in die Datei|Yes\. Tell me what should be in|"
    r"In meiner letzten Antwort steht nichts|There is nothing in my last answer|In deinem Drive "
    r"(?:kann ich nichts|habe ich darum nichts)|I can['’]t (?:delete, move|change a file)|(?:Dein|"
    r"Your) Aquaticy Drive (?:ist|is)|Aquaticy Drive (?:ist ein Ort|is a place)|Eine Datei in "
    r"deinem Drive kann ich|Dein Drive siehst nur du|Only you see your Drive|Da kann ich noch "
    r"nicht nachsehen|I can['’]t look there yet|Wie schnell dein Drive|I can['’]t see how fast|Was "
    r"dein Drive kostet|I don['’]t know what your Drive|So I saved nothing|Mein Schlüssel für dein "
    r"Drive|My key for your Drive|Diese Datei gibt es (?:nicht|in diesem Chat nicht) mehr|This "
    r"file is (?:gone|no longer))")
#: Sagt das Modell, dass es das nicht kann, wird diese Absage nicht zur Datei.
_KEINE_DATEI = re.compile(
    r"\bdas kann ich nicht\b|\brichtiges sprachmodell\b|\breal language model\b|\bmodell-auswahl\b|"
    r"\bmodel picker\b|\bkann (?:leider )?keine (?:dateien|pdfs?|datei)\b|"
    r"\bcan(?:not|['’]t) (?:create|generate|make) (?:files|pdfs?|a file)\b", re.IGNORECASE)
#: Kurz und ohne Inhalt: Ein Dienst antwortet nicht, nichts gefunden, geht nicht.
_ABSAGE = re.compile(
    r"\bgerade nicht\b|\b(?:konnte|kann) ich (?:dir |ihnen |euch )?(?:\w+ )?(?:leider )?nicht "
    r"(?:laden|lesen|abrufen|öffnen|helfen|weiterhelfen|beantworten|sicher sagen|finden|erstellen|"
    r"rechnen)\b|\bfinde ich (?:weder|nichts|leider nichts|keine)\b|\bnichts gefunden\b|"
    r"\b(?:kenne|weiß) ich leider nicht\b|\bich weiß leider nicht\b|\bnicht verfügbar\b|"
    r"\b(?:isn['’]t|aren['’]t) (?:answering|responding|available)\b|\bcan['’]t be loaded\b|"
    r"\bcouldn['’]t (?:load|find|open|read)\b|\bfound nothing\b|\bfind nothing\b|"
    r"\bI (?:don['’]t (?:have|know)\b[^.\n]{0,80}\bright now|can(?:['’]t|not) "
    r"(?:help|do that|answer|assist|access|provide|find|tell what))\b", re.IGNORECASE)
_BRIEF = re.compile(r"^\W*(?:sehr geehrte|hallo\b|liebe[rs]?\b|guten tag|dear\b|hi\b|betreff|"
                    r"subject)",
                    re.IGNORECASE | re.MULTILINE)


def ohne_inhalt(antwort: str) -> bool:
    """Eine Absage, ein Fehler oder nur eine Rueckmeldung: Das gehoert nie in eine Datei (20.4.1).

    Vorher lag "Der Wetterdienst antwortet gerade nicht" als "Wetter in Berlin.pdf" im Chat.
    """
    from aquaticy.kontext import nebenbei

    text = antwort.strip()
    if _MELDUNG.match(text) or (len(text) < 700 and nebenbei(text)):
        return True
    kopf = text[:500]
    return len(text) < 1500 and bool(_KEINE_DATEI.search(kopf) or (
        len(text) < 700 and _ABSAGE.search(kopf) and not _BRIEF.search(kopf)))


_BLOCK = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([\w+#.-]*)[^\n]*\n(.*?)\n[ \t]*\1[ \t]*$",
                    re.DOTALL | re.MULTILINE)
_SPRACHEN = {"py": ("py", "python", "python3"), "js": ("js", "javascript"), "sh": ("sh", "bash",
             "shell"), "html": ("html",), "css": ("css",), "json": ("json",), "sql": ("sql",),
             "csv": ("csv",), "md": ("md", "markdown")}


#: Was Aquaticy selbst unter eine Antwort setzt, gehoert nicht in die Datei.
_FUSSZEILE = re.compile(
    r"\n\n\*(?:Sätze aus dem Text ausgewählt|Sentences picked from the text|Eine feste Vorlage mit|"
    r"A fixed template with|Übrigens: Ich bin Aquaticy|Ich bin Aquaticy|I am Aquaticy|Aquaticy "
    r"Standard answers)[^\n]{0,500}\*\s*\Z|\n\n(?:Aus deinem|From your) Drive: \*\*[^\n]{0,"
    r"900}\s*\Z")


def aus_antwort(antwort: str, wunsch: Wunsch) -> tuple[str, str]:
    """Was aus einer Antwort in die Datei gehoert. Returns: Endung und Inhalt, leer: nichts."""
    if len(antwort) > MAX_TEXT:
        return "", ""
    antwort = _FUSSZEILE.sub("", _FUSSZEILE.sub("", antwort.rstrip()))
    bloecke = [(t[2].lower(), t[3]) for t in _BLOCK.finditer(antwort)]
    ende = wunsch.ende
    if not ende:  # "als Datei": Code bleibt Code, alles andere wird eine PDF.
        code = [(s, t) for s, t in bloecke if s not in ("", "text", "txt")]
        ende = next((e for e, namen in _SPRACHEN.items() if code and code[0][0] in namen), "pdf")
    if ende in _SPRACHEN and ende not in ("md", "csv"):
        passend = [t for s, t in bloecke if s in _SPRACHEN[ende]] or [t for _, t in bloecke]
        return (ende, max(passend, key=len)) if passend else ("", "")
    if ende in ("csv", "xlsx"):
        from aquaticy.bloecke import zerlegen

        if any(b.art == "tabelle" for b in zerlegen(antwort)):
            if ende == "xlsx":
                return ende, antwort
            from aquaticy.office_schreiben import reihen_aus

            reihen = reihen_aus(antwort)[0][1]
            return ende, "\n".join(";".join(
                '"' + z.replace('"', '""') + '"' if re.search(r'[;"\n]', z) else z for z in reihe)
                for reihe in reihen)
        passend = [t for s, t in bloecke if s in ("csv", "tsv", "json", "")]
        return (ende, max(passend, key=len)) if passend else ("", "")
    kern = _kern(antwort, bloecke)
    if ende == "txt" and kern == antwort:
        from aquaticy.bloecke import als_klartext

        return ende, als_klartext(antwort)
    return ende, kern


def _kern(antwort: str, bloecke: list[tuple[str, str]]) -> str:
    """Der eigentliche Text: der Brief in der Vorlage, nicht der Satz davor und danach."""
    texte = [t for s, t in bloecke if s in ("", "text", "txt", "markdown", "md")]
    if len(texte) == 1 and len(bloecke) == 1 and len(texte[0]) * 2 > len(antwort):
        return texte[0]
    teile = re.split(r"^[ \t]*-{3,}[ \t]*$", antwort, flags=re.MULTILINE)
    if len(teile) == 3 and len(teile[1]) * 2 > len(antwort):
        return teile[1].strip()
    return antwort

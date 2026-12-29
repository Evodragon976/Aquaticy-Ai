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
from dataclasses import dataclass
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
    """Eine Datei, bereit zum Ablegen. ``hinweis``: was der Nutzer oder das Modell wissen soll."""

    name: str
    daten: bytes
    hinweis: str = ""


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
    if not ende and "." not in sauber and sauber.lower() not in (
            "dockerfile", "makefile", "license", "readme"):
        sauber, ende = sauber + ".txt", "txt"
    if ende in ("pdf", "docx", "xlsx"):
        return _dokument(sauber, ende, text, sprache)
    if ende not in ("md", "markdown"):
        text = ohne_zaun(text)
    text = re.sub(r"\r\n?", "\n", text)
    hinweis = pruefen(ende, text)
    if ende in ("csv", "tsv"):
        text = _csv_sicher(text)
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
            return Fertig(name, office_schreiben.excel_aus(ohne_zaun(text), titel))
        if len(text) > 500_000:
            raise DateiFehler("Das ist zu lang für ein Dokument (höchstens 500.000 Zeichen).",
                              "That is too long for a document (500,000 characters at most).")
        if ende == "docx":
            return Fertig(name, office_schreiben.word_aus(text, sprache=sprache))
        daten, fehlend = pdf_schreiben.pdf_aus(text, sprache=sprache)
    except (office_schreiben.OfficeFehler, pdf_schreiben.PdfFehler) as exc:
        raise DateiFehler(str(exc), exc.en) from exc
    return Fertig(name, daten, "" if not fehlend else (
        f"Diese Zeichen kann die PDF nicht zeigen: {' '.join(fehlend[:12])}"))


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


def _csv_sicher(text: str) -> str:
    """Zellen, die eine Tabelle als Befehl verstehen kann, bleiben Text."""
    from aquaticy.office_schreiben import zelle_sicher

    if not re.search(r"(?:^|[\n;,\t\"])\s*[=+@-]", text):
        return text

    def zitiert(treffer: re.Match[str]) -> str:
        return f'{treffer[1]}"{zelle_sicher(treffer[2])}"'
    fertig = []
    for zeile in text.split("\n"):
        # In Anfuehrungszeichen kann ein Trenner stehen: dort nur ganze Zellen anfassen.
        if '"' in zeile:
            zeile = re.sub(r'(^|[;,\t])"([=+@-][^"]*)"', zitiert, zeile)
        else:
            zeile = "".join(zelle_sicher(z) if z not in ";,\t" else z
                            for z in re.split(r"([;,\t])", zeile))
        fertig.append(zeile)
    return "\n".join(fertig)


def pruefen(ende: str, text: str) -> str:
    """Ein kurzer Blick auf den Inhalt: Laesst sich Python oder JSON ueberhaupt lesen?"""
    if len(text) > 300_000:
        return ""
    if ende in ("py", "pyw"):
        try:
            ast.parse(text)
        except SyntaxError as exc:
            return f"Python meldet einen Fehler in Zeile {exc.lineno}: {exc.msg}"
        except (ValueError, RecursionError, MemoryError):
            return ""
    elif ende == "json":
        try:
            json.loads(text)
        except ValueError as exc:
            return f"Das ist kein gültiges JSON: {exc}"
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


def ablegen(data_dir: Path | str, name: str, daten: bytes) -> dict[str, Any]:
    """Legt eine Datei verschluesselt ab. Returns: was im Verlauf und auf der Karte steht.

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
    kopf = json.dumps({"name": name}, ensure_ascii=False).encode("utf-8") + b"\n"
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


def laden(data_dir: Path | str, kennung: object) -> tuple[str, bytes] | None:
    """Name und Inhalt -- oder None, wenn es die Datei nicht (mehr) gibt."""
    from aquaticy.memory import CipherError
    from aquaticy.privacy import read_private

    pfad = _pfad(data_dir, kennung)
    if pfad is None:
        return None
    try:
        kopf, _, daten = read_private(pfad, data_dir).partition(b"\n")
        name = json.loads(kopf)["name"]
    except (OSError, CipherError, ValueError, KeyError, TypeError):
        return None
    return name_sauber(name), daten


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
    Antwort davor gemeint ist ("Mach daraus eine PDF")."""

    ende: str
    rest: str
    davor: bool = False
    name: str = ""


_DATEI = r"[- ]?(?:dateien|datei|dokument|files?|document)"
_FORMATE = (
    ("pdf", rf"pdfs?(?:{_DATEI})?"),
    ("docx", rf"(?:word|docx?)(?:{_DATEI})?"),
    ("xlsx", rf"(?:excel|xlsx?)(?:{_DATEI}|[- ]?(?:tabelle|liste|sheet|spreadsheet))?"),
    ("csv", rf"csv(?:{_DATEI}|[- ]?tabelle)?"),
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
_VOR = (r"(?:(?:bitte|gern|gleich|direkt|mir|noch|auch|please|directly)\s+){0,2}"
        r"(?:als|in|zu|zur|zum|as|into|to)\s+"
        r"(?:(?:eine?[nmrs]?|ne|a|an|neue?[nrs]?|fertige?[nrs]?|new)\s+){0,2}")
_ALS = re.compile(rf"(?<![\"'„“‚‘«»])[,:]?\s*\b(?:und\s+(?:gib|schick|speicher\w*|leg)\s+"
                  rf"(?:es|das|sie|ihn)?\s*)?{_VOR}(?:{_FORMAT})(?![\w-])", re.IGNORECASE)
_VERB = (r"(?:erstell\w*|mach\w*|schreib\w*|generier\w*|erzeug\w*|gib|geben|speicher\w*|"
         r"exportier\w*|schick\w*|leg|lege|bau\w*|create|make|write|generate|give|export|save|"
         r"build|produce)")
_BITTE = (rf"(?:{_VERB}|kannst\s+du|k(?:ö|oe)nntest\s+du|(?:can|could)\s+you|brauche?|need|want|"
          r"m(?:ö|oe)chte|h(?:ä|ae)tte)")
_EINE = re.compile(rf"\b{_BITTE}\b[^.!?\n]{{0,40}}?\s(?P<weg>(?:eine?[nrs]?|ne|an?)\s+"
                   rf"(?:(?:neue?[nrs]?|kurze?[nrs]?|kleine?[nrs]?|new|short|simple)\s+)?"
                   rf"(?:{_FORMAT})(?![\w-]))", re.IGNORECASE)
_ALLEIN = re.compile(rf"(?:(?:bitte|please|und|and|eine?|a)\s+){{0,3}}(?:{_FORMAT})"
                     r"(?:\s+(?:bitte|please))?[.!]?", re.IGNORECASE)
#: "rechner.py" oder „Mein Bericht.pdf“ im Text: ein ausdruecklicher Dateiname ...
_NAME = re.compile(
    r"(?<![\w/.@-])(?:([\w()+-]{1,60})|[\"'„“]([^\"'„“”\n/\\]{1,60}))\.(pdf|docx|xlsx|csv|md|txt|"
    r"py|js|ts|html|css|json|sql|sh|yaml|yml|xml|ics)\b(?!\w|/|\.\w)[\"'“”]?", re.IGNORECASE)
#: ... und was davor stehen muss, damit er neu entstehen soll ("Inhalt von main.py" gibt es schon).
_VOR_NAME = re.compile(
    rf"(?:\b{_VERB}|\b(?:als|as|namens|named|called|in|mir|me|eine?n?|an?)"
    r"(?:\s+(?:neue[nr]?\s+|new\s+)?(?:\w+-)?(?:datei|file|dokument|document))?)\s*:?\s*$",
    re.IGNORECASE)
_FRAGE = re.compile(
    r"\s*(?:wie|was|warum|wieso|weshalb|wozu|wann|wo|wer|welche[rsnm]?|kann\s+(?:man|ich|aquaticy)|"
    r"darf|muss|soll|ist|sind|gibt\s+es|geht|brauche?\s+ich|how|what|why|when|where|who|which|is|"
    r"are|does|do|can\s+(?:i|one|you\s+(?:read|open|view))|should|must)\b"
    r"|[^.!?]{0,80}\b(?:lesen|(?:ö|oe)ffnen|ansehen|anschauen|verstehen|read|open|view)\s*\?",
    re.IGNORECASE)
#: Bleibt nur das uebrig, ist die Antwort davor gemeint.
_NUR_DAS = re.compile(
    r"(?:\s|[,.:!?]|\b(?:kannst|k(?:ö|oe)nntest|du|bitte|mir|uns|das|dies|daraus|draus|davon|"
    r"dies(?:e|es|en)|"
    r"es|die|den|deine|letzte|antwort|text|alles|ganze|noch|auch|mal|einmal|jetzt|nun|dann|und|ok|"
    r"okay|gern|gerne|fertig|geben?|gib|mach\w*|erstell\w*|speicher\w*|exportier\w*|schick\w*|"
    r"leg\w*|haben|will|m(?:ö|oe)chte|h(?:ä|ae)tte|ich|wandl\w*|wandel\w*|um|umwandeln|"
    r"konvertier\w*|pack\w*|can|could|you|please|me|this|that|it|the|answer|last|make|turn|"
    r"convert|save|export|give|create|put|now|also|as|i|want|need|would|like|have|whole|all)\b)*",
    re.IGNORECASE)


def gewuenscht(text: str) -> Wunsch | None:
    """Will der Nutzer eine Datei? "Wie macht man eine PDF?" ist kein Wunsch, sondern eine Frage."""
    roh = " ".join(str(text or "")[:2000].split())
    if not roh or _FRAGE.match(roh):
        return None
    genannt = _NAME.search(roh)
    if genannt and _VOR_NAME.search(roh[:genannt.start()]):
        vorn = re.sub(r"\b(?:als|as|namens|named|called|eine?\s+datei|a\s+file)\s*$", "",
                      roh[:genannt.start()], flags=re.IGNORECASE)
        rest = _aufraeumen(vorn + _ohne_mit(roh[genannt.end():]))
        return Wunsch(genannt[3].lower(), rest, bool(_NUR_DAS.fullmatch(rest)),
                      name_sauber(f"{genannt[1] or genannt[2]}.{genannt[3]}"))
    treffer = _ALS.search(roh)
    if treffer:
        ende = _format_von(treffer)
        rest = _aufraeumen(roh[:treffer.start()] + " " + roh[treffer.end():])
        return Wunsch(ende, rest, bool(_NUR_DAS.fullmatch(rest)))
    treffer = _EINE.search(roh)
    if treffer:
        rest = _aufraeumen(roh[:treffer.start("weg")] + _ohne_mit(roh[treffer.end():]))
        return Wunsch(_format_von(treffer), rest, bool(_NUR_DAS.fullmatch(rest)))
    treffer = _ALLEIN.fullmatch(roh)  # "PDF bitte"
    return Wunsch(_format_von(treffer), "", True) if treffer else None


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


def name_fuer(wunsch: Wunsch, ende: str, inhalt: str, frage: str = "") -> str:
    """Wie die Datei heisst: wie gewuenscht, sonst nach Ueberschrift, Betreff oder Frage."""
    if wunsch.name and endung(wunsch.name) == ende:
        return wunsch.name
    titel = (re.search(r"^\s{0,3}#{1,3}\s+(\S.*)$", inhalt[:20_000], re.MULTILINE)
             or re.search(r"^\**(?:Betreff|Subject):?\**:?\s+(\S.*)$", inhalt[:20_000],
                          re.MULTILINE | re.IGNORECASE))
    if titel:
        return name_aus(re.sub(r"[*_`#\[\]]+", "", titel[1]), ende)
    worte = wunsch.rest if not wunsch.davor else frage
    return name_aus(_ANFANG.sub("", worte, count=1), ende)


_BLOCK = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([\w+#.-]*)[^\n]*\n(.*?)\n[ \t]*\1[ \t]*$",
                    re.DOTALL | re.MULTILINE)
_SPRACHEN = {"py": ("py", "python", "python3"), "js": ("js", "javascript"), "sh": ("sh", "bash",
             "shell"), "html": ("html",), "css": ("css",), "json": ("json",), "sql": ("sql",),
             "csv": ("csv",), "md": ("md", "markdown")}


#: Was Aquaticy selbst unter eine Antwort setzt, gehoert nicht in die Datei.
_FUSSZEILE = re.compile(
    r"\n\n\*(?:Sätze aus dem Text ausgewählt|Sentences picked from the text|Eine feste Vorlage mit|"
    r"A fixed template with|Übrigens: Ich bin Aquaticy|Ich bin Aquaticy|I am Aquaticy|Aquaticy "
    r"Standard answers)[^\n]{0,500}\*\s*\Z")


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

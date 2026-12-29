"""Angehaengte Dateien ohne Sprachmodell: trennen, durchsuchen, umwandeln (20.3.0).

Aquaticy Standard und Max bekommen die eigenen Worte und den Inhalt der Dateien getrennt. Vorher
war beides ein Text: Sie erkannten die Frage darin nicht und schickten Woerter aus der Datei an
Wikipedia und an Suchmaschinen. Was dieses Modul liest, geht nie ins Netz.
"""

from __future__ import annotations

import contextlib
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from aquaticy import zeichensatz
from aquaticy.injection import bloecke

MAX_DATEIEN = 20
#: Was vorn im Kopf einer angehaengten Datei steht (web.py, dokumente.py): "[PDF Rechnung.pdf]".
_ARTEN = ("Datei", "PDF", "Bild", "Anhang", "Word-Dokument", "Präsentation", "Excel-Tabelle",
          "Präsentation (OpenDocument)", "Tabelle (OpenDocument)", "Textdokument (OpenDocument)",
          "Textdokument (RTF)", "E-Book", "E-Mail", "Archiv")
_KOPF = re.compile(
    r"^\[(?:" + "|".join(re.escape(a) for a in sorted(_ARTEN, key=len, reverse=True))
    + r") (?P<name>[\w\-. ]{1,90}?)(?P<rest>(?:[,:]| \()[^\n]{0,600})?\](?P<mehr>[^\n]{0,60})$",
    re.MULTILINE)
#: "Umfang: 4 Zeilen, 3 Spalten" steht vor einer Excel-Tabelle und gehoert nicht zu ihr.
_UMFANG = re.compile(r"\A(?:(?:Umfang|Tabelle „[^\n]{0,200}“): [^\n]{0,200}\n)+\n?")
_IN_DER_VM = re.compile(r"\n\[Liegt in der virtual machine unter [^\n]{0,200}\]$")
_TABELLEN = frozenset({"csv", "tsv", "xlsx", "xlsm", "ods"})
#: Woerter, die nur auf die Datei zeigen und nichts ueber ihren Inhalt sagen.
_ZEIGER = frozenset({
    "datei", "dateien", "dokument", "dokumente", "anhang", "anhaenge", "text", "pdf", "word",
    "excel", "csv", "file", "files", "document", "attachment", "darin", "drin", "daraus", "davon",
    "darueber", "hierin"})
#: Diese zeigen nur dann auf die Datei, wenn sie an derselben Nachricht haengt.
_ZEIGER_NEU = frozenset({
    "tabelle", "liste", "code", "programm", "skript", "brief", "zeilen", "table", "list", "sheet",
    "spreadsheet", "script", "program", "letter"})
_KLEIN = frozenset({
    "ich", "du", "er", "sie", "es", "wir", "ihr", "man", "mir", "dir", "mich", "dich", "uns",
    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "eines",
    "kein", "keine", "und", "oder", "aber", "ist", "sind", "war", "waren", "hat", "haben", "habe",
    "wird", "werden", "kann", "kannst", "muss", "soll", "darf", "gibt", "steht", "stehen", "geht",
    "wie", "was", "wer", "wen", "wem", "wo", "wann", "warum", "wieso", "weshalb", "welche",
    "welcher", "welches", "welchen", "worum", "wofuer", "woher", "viel", "viele", "in", "im", "an",
    "am", "auf", "zu", "zum", "zur", "von", "vom", "mit", "fuer", "aus", "bei", "bis", "um", "so",
    "da", "dort", "hier", "dazu", "ueber", "unter", "nach", "vor", "auch", "noch", "nur", "nicht",
    "denn", "mal", "bitte", "sag", "sage", "nenn", "nenne", "zeig", "zeige", "such", "suche",
    "finde", "find", "lies", "lese", "oeffne", "inhalt", "genau", "eigentlich", "alles", "dieser",
    "diese", "dieses", "diesem", "diesen", "meine", "meiner", "meinem", "mein", "handelt",
    "macht", "machen", "tut", "duerfen", "muessen", "koennen", "kommt", "kommen",
    "erklaer", "the", "a", "of", "to", "on", "is", "are", "were", "how", "who", "what", "when",
    "where", "why", "which", "much", "many", "for", "and", "or", "it", "do", "does", "did", "say",
    "says", "about", "there", "this", "that", "these", "my", "me", "i", "you", "can", "tell",
    "show", "read", "open", "please", "content", "contents", "inside", "s"})
_WIE = frozenset({
    "hoch", "lang", "lange", "gross", "klein", "alt", "teuer", "weit", "schwer", "breit", "tief",
    "oft", "spaet", "viel", "viele", "high", "long", "old", "big", "small", "far", "tall", "deep",
    "often", "much", "many", "expensive", "large", "wide", "late"})
_UMWANDELN = _ZEIGER | frozenset({
    "mach", "mache", "machen", "machst", "erstell", "erstelle", "erstellen", "wandle", "wandel",
    "wandeln", "umwandeln", "um", "konvertier", "konvertiere", "konvertieren", "speicher",
    "speichere", "speichern", "gib", "geben", "schick", "schicke", "schicken", "exportier",
    "exportiere", "exportieren", "convert", "turn", "make", "save", "export", "create", "mir",
    "uns", "bitte", "mal", "doch", "kannst", "koenntest", "du", "can", "could", "you", "please",
    "me", "draus", "aus", "von", "in", "zu", "als", "die", "der", "das", "den", "dem", "es",
    "diese",
    "dieser", "dieses", "diesen", "diesem", "meine", "meiner", "meinen", "mein", "the", "this",
    "that", "it", "into", "to", "a", "an", "eine", "einen", "einer", "ein", "from", "of", "my",
    "tabelle", "liste", "ganze", "ganzen", "inhalt", "notiz", "notizen", "ich", "brauche",
    "brauch", "will", "moechte", "haette", "haben", "gern", "gerne", "i", "need", "want", "would",
    "like", "have", "sie", "ihn", "them"})


class Datei(NamedTuple):
    name: str
    text: str
    hinweis: str = ""  # Was im Kopf noch stand: "gekürzt: ...", "hat ein Passwort ..."

    @property
    def endung(self) -> str:
        return self.name.rpartition(".")[2].lower() if "." in self.name else ""

    @property
    def gekuerzt(self) -> bool:
        return bool(re.search(r"gekürzt|nur der Anfang|gelesen sind nur", self.hinweis))


def trennen(text: str) -> tuple[str, list[Datei]]:
    """Die eigenen Worte einer Nachricht und die Dateien, die an ihr haengen."""
    stellen = bloecke(text)
    if not stellen:
        return text, []
    eigene: list[str] = []
    dateien: list[Datei] = []
    stelle = 0
    for anfang, ende in stellen:
        eigene.append(text[stelle:anfang])
        if text.startswith("[Beginn Dateianhang", anfang):
            dateien += _lesen(text[anfang:ende])
        stelle = ende
    eigene.append(text[stelle:])
    return "\n".join(t.strip() for t in eigene if t.strip()), dateien[:MAX_DATEIEN]


def _lesen(block: str) -> list[Datei]:
    innen = block.partition("]\n")[2]
    if innen.startswith("[Achtung: Dieser Inhalt"):
        innen = innen.partition("]\n")[2]
    innen = re.sub(r"\n?\[Ende Dateianhang\]$", "", innen)
    koepfe = list(_KOPF.finditer(innen))[:MAX_DATEIEN]
    ergebnis = []
    for nr, kopf in enumerate(koepfe):
        bis = koepfe[nr + 1].start() if nr + 1 < len(koepfe) else len(innen)
        inhalt = _IN_DER_VM.sub("", innen[kopf.end():bis].rstrip()).strip("\n")
        if kopf["name"].lower().endswith((".xlsx", ".xlsm", ".ods")):
            inhalt = _UMFANG.sub("", inhalt)
        ergebnis.append(Datei(kopf["name"], inhalt, (kopf["rest"] or "").strip(" ,:()")))
    return ergebnis or [Datei("Datei", innen)] * bool(innen.strip())


def ohne_inhalt(verlauf: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Das Gespraech ohne den Inhalt frueherer Dateien: nur eigene Worte, sonst ihre Namen."""
    ergebnis = []
    for eintrag in verlauf or []:
        inhalt = eintrag.get("content") if isinstance(eintrag, dict) else None
        if isinstance(inhalt, str) and eintrag.get("role") == "user" and bloecke(inhalt):
            eigene, dateien = trennen(inhalt)
            eintrag = {**eintrag, "content": eigene or ", ".join(d.name for d in dateien)}
        ergebnis.append(eintrag)
    return ergebnis


def frueher(verlauf: list[dict[str, Any]] | None) -> tuple[list[Datei], int]:
    """Die zuletzt angehaengten Dateien und vor wie vielen Fragen das war (0: bei der letzten)."""
    fragen = [e["content"] for e in verlauf or [] if isinstance(e, dict)
              and e.get("role") == "user" and isinstance(e.get("content"), str)]
    for her, inhalt in enumerate(reversed(fragen[-30:])):
        dateien = trennen(inhalt)[1]
        if dateien:
            return dateien, her
    return [], 0


# -- Suchen ----------------------------------------------------------------------------------------

def _worte(text: str) -> list[str]:
    from aquaticy import standard

    return re.findall(r"[^\W_]+", standard.falten(text))


def meint_datei(frage: str, neu: bool = False) -> bool:
    """Zeigt die Frage auf eine Datei? "Was steht in der Datei?", "Wer wird darin genannt?"

    Args:
        neu: Die Datei haengt an dieser Nachricht. Dann meint auch "die Tabelle" sie.
    """
    zeiger = (_ZEIGER | _ZEIGER_NEU) if neu else _ZEIGER - {"text", "word", "excel", "davon",
                                                            "daraus"}
    return bool(set(_worte(frage)) & zeiger)


def suchworte(frage: str, neu: bool = False) -> list[str]:
    """Die Woerter einer Frage, nach denen man in der Datei suchen kann."""
    alle = _worte(frage)
    egal = _KLEIN | _ZEIGER | (_ZEIGER_NEU if neu else frozenset())
    # "Wie hoch ist die Miete?": Gesucht ist die Miete, nicht "hoch".
    return list(dict.fromkeys(
        w for davor, w in zip(["", *alle], alle, strict=False)
        if w not in egal and (len(w) > 1 or w.isdigit())
        and not (davor in ("wie", "how") and w in _WIE)))


def ohne_namen(worte: str, dateien: list[Datei]) -> str:
    """ "Mach aus preise.csv eine Tabelle" -> "Mach aus Datei eine Tabelle" (20.4.0).

    Vorher galt der Name der angehaengten Datei als Name der neuen, oder der Punkt darin trennte
    den Satz: Statt der Excel-Tabelle kam nur eine Suche in der Datei.
    """
    for datei in dateien:
        if len(datei.name) > 3:
            worte = re.sub(rf"(?<![\w.]){re.escape(datei.name)}(?!\w)", "Datei", worte,
                           flags=re.IGNORECASE)
    return worte


def nur_umwandeln(frage: str) -> bool:
    """ "Mach daraus (eine PDF)", "Wandle die Datei um" -- und sonst nichts."""
    return set(_worte(frage)) <= _UMWANDELN


def _steckt(wort: str, woerter: set[str]) -> int:
    """2: das Wort selbst, auch am Ende ("Kaltmiete" fuer "Miete"). 1: nur der Stamm ("Mieter")."""
    if wort in woerter or (len(wort) >= 4 and any(w.endswith(wort) for w in woerter)):
        return 2
    stamm = wort[:max(4, len(wort) - 2)] if len(wort) >= 4 else ""
    return int(bool(stamm) and any(stamm in w for w in woerter))


def fliesstext(datei: Datei) -> str:
    """Eine PDF oder Mail bricht Zeilen am Rand um: Hier werden daraus wieder Absaetze.

    Endet eine Zeile lange vor dem Rand, ist dort ein Absatz zu Ende. So bleiben Ueberschriften
    fuer sich, auch wenn die PDF keine Leerzeile kennt.
    """
    if datei.endung not in ("pdf", "eml"):
        return datei.text
    from aquaticy.dokumente import fliessen

    zeilen = [z.strip() for z in datei.text.splitlines()]
    laengen = sorted(len(z) for z in zeilen if z)
    rand = laengen[int(len(laengen) * 0.9)] if laengen else 0
    absaetze: list[list[str]] = [[]]
    for zeile in zeilen:
        davor = absaetze[-1][-1] if absaetze[-1] else ""
        kopfzeile = (davor[-1:] in tuple(".!?:") and len(zeile) < rand * 0.6
                     and zeile[-1:] not in tuple(".,;!?") and not zeile[:1].islower())
        if not zeile or (davor and not zeile[:1].islower()
                         and (kopfzeile or len(davor) < rand * 0.75)):
            absaetze.append([])
        if zeile:
            absaetze[-1].append(zeile)
    return "\n".join(fliessen("\n".join(a)) for a in absaetze if a)


def zeilenweise(datei: Datei) -> bool:
    """Tabellen und Programme: Hier zaehlt die Zeile, nicht der Satz."""
    return datei.endung in _TABELLEN or _ist_code(datei)


def _einheiten(datei: Datei) -> list[str]:
    """Zeilen einer Tabelle oder eines Programms, sonst Saetze."""
    if zeilenweise(datei):
        return [z.rstrip() for z in datei.text.splitlines() if z.strip()]
    from aquaticy.schreiber import _SATZ_ENDE, _zusammen

    einheiten: list[str] = []
    for zeile in fliesstext(datei).split("\n"):
        # Formulare: "Kaltmiete:" steht allein, der Betrag in der naechsten Zeile.
        if einheiten and einheiten[-1].endswith(":") and len(einheiten[-1]) < 60:
            einheiten[-1] += " " + zeile.strip()
            continue
        einheiten += [s.strip() for s in _zusammen(_SATZ_ENDE.split(zeile.strip())) if s.strip()]
    return einheiten


def suchen(datei: Datei, worte: list[str], anzahl: int = 5, mindestens: int = 1,
           zahl: bool = False) -> list[str]:
    """Die Stellen, in denen die meisten *worte* stehen, in der Reihenfolge der Datei.

    Args:
        mindestens: So viele der Worte muss eine Stelle enthalten.
        zahl: Gefragt ist eine Zahl ("Wie hoch ...?"). Stellen mit Ziffern gehen vor.
    """
    gefunden: list[tuple[int, int, str]] = []
    for nr, einheit in enumerate(_einheiten(datei)):
        woerter = set(_worte(einheit[:2000]))
        treffer = [_steckt(w, woerter) for w in worte]
        if sum(map(bool, treffer)) >= max(1, mindestens) and len(einheit) > 1:
            punkte = sum(treffer) + (2 if zahl and re.search(r"\d", einheit) else 0)
            gefunden.append((-punkte, nr, einheit))
    if not gefunden:
        return []
    # "Miete" trifft auch "Mietvertrag" und "Mieter": Gibt es bessere Stellen, zaehlen nur die.
    grenze = min(-1, min(gefunden)[0] + (0 if zahl or len(worte) < 2 else 1))
    wahl = sorted(e for e in gefunden if e[0] <= grenze)[:anzahl]
    return [e[2] for e in sorted(wahl, key=lambda e: e[1])]


# -- Umwandeln -------------------------------------------------------------------------------------

def _ist_code(datei: Datei) -> bool:
    from aquaticy.dateien import ist_programm

    return ist_programm(datei.name) or datei.endung in (
        "json", "xml", "yaml", "yml", "html", "htm", "css", "sql", "toml", "ini", "log")


def zaun(text: str, sprache: str = "") -> str:
    """Ein Code-Block, den nichts im Text beenden kann."""
    laengster = max((len(t) for t in re.findall(r"`{3,}", text)), default=2)
    striche = "`" * max(3, laengster + 1)
    return f"{striche}{sprache}\n{text}\n{striche}"


def reihen(datei: Datei) -> list[tuple[str, list[list[str]]]]:
    """Die Blaetter einer angehaengten Tabelle: Name und Reihen. Leer: Das ist keine Tabelle."""
    from aquaticy.office_schreiben import reihen_aus

    if datei.endung not in _TABELLEN:
        from aquaticy.bloecke import zerlegen

        tabelle = datei.endung == "json" or any(b.art == "tabelle" for b in zerlegen(datei.text))
        return reihen_aus(datei.text) if tabelle else []
    if datei.endung in ("csv", "tsv"):
        return reihen_aus(datei.text)
    # Aus Excel kommt je Zeile "Ada | 36", davor steht der Name des Blatts und der Umfang.
    alle = [z.split(" | ") for z in datei.text.splitlines() if z.strip()]
    zeilen = [z for z in alle if len(z) > 1] or alle
    return [("", zeilen)] if zeilen else []


def _md_tabelle(blatt: list[list[str]]) -> str:
    breite = max(len(r) for r in blatt)
    zeilen = ["| " + " | ".join(" ".join(z.replace("|", "\\|").split()) for z in
                                [*r, *[""] * (breite - len(r))]) + " |" for r in blatt]
    return "\n".join([zeilen[0], "|" + "---|" * breite, *zeilen[1:]])


def umgewandelt(datei: Datei, ende: str) -> str:
    """Der Text einer Datei so, dass ``dateien.erstellen`` ihn richtig setzt. Leer: geht nicht."""
    if ende in ("csv", "xlsx"):
        blaetter = reihen(datei)
        if ende == "csv" and blaetter:
            return "\n".join(";".join(
                '"' + z.replace('"', '""') + '"' if re.search(r'[;"\n]', z) else z for z in reihe)
                for reihe in blaetter[0][1])
        return "\n\n".join((f"## {name}\n\n" if name else "") + _md_tabelle(blatt)
                           for name, blatt in blaetter)
    if ende in ("pdf", "docx", "md"):
        if datei.endung in _TABELLEN and (blaetter := reihen(datei)):
            return "\n\n".join((f"## {name}\n\n" if name else "") + _md_tabelle(blatt)
                               for name, blatt in blaetter)
        if _ist_code(datei):
            return zaun(datei.text, datei.endung)
        if datei.endung in ("pdf", "eml"):
            return "\n\n".join(fliesstext(datei).split("\n"))
    return datei.text


__all__ = ["Datei", "fliesstext", "frueher", "meint_datei", "nur_umwandeln", "ohne_inhalt",
           "reihen", "suchen", "suchworte", "trennen", "umgewandelt", "zaun", "zeilenweise"]


# -- Lesen -----------------------------------------------------------------------------------------
# Seit 20.4.0 hier statt in web.py: Dateien aus Aquaticy Drive nehmen denselben Weg.

#: So viel Text einer Datei kommt hoechstens ins Gespraech.
MAX_FILE_CHARS = 20_000


IMAGE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

_IMAGE_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"), (b"BM", "image/bmp"),
)


def image_mime(data: bytes) -> str:
    """Die Bildart laut den ersten Bytes -- "" fuer alles, was kein Bild ist.

    Zaehlt statt der Angabe des Browsers: Die laesst sich beliebig faelschen
    (Fund 9.5.18: ein PNG mit "image/gif" wurde als .gif abgelegt).
    """
    head = bytes(data[:16])
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return next((mime for magie, mime in _IMAGE_MAGIC if head.startswith(magie)), "")


def looks_like_image(data: bytes) -> bool:
    """Beginnt *data* wirklich wie ein PNG, JPEG, GIF, WebP oder BMP?"""
    return bool(image_mime(data))


def kopf_gekuerzt(text: str, limit: int) -> str:
    """Der Hinweis im Kopf eines Anhangs, wenn nur sein Anfang ins Gespraech passt.

    20.2.4: Vorher fehlte er. Das Modell hielt die ersten 20.000 Zeichen fuer die ganze Datei
    und antwortete "steht nicht drin" oder zaehlte zu wenige Zeilen.
    """
    if len(text) <= limit:
        return ""
    return (f", gekürzt: nur die ersten {limit:,} von {len(text):,} Zeichen"
            .replace(",", ".").replace(".", ",", 1))


def datei_text(data: bytes) -> str | None:
    """Der Text einer hochgeladenen Datei -- `None`, wenn es keine Textdatei ist.

    20.2.4: auch UTF-16 (Windows-Editor, PowerShell) und Windows-1252. So speichert Excel in
    Deutschland eine CSV; mit einem Umlaut darin hiess es vorher "kein Text".
    """
    if data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        with contextlib.suppress(UnicodeDecodeError):
            text = data.decode("utf-8-sig").strip()
            # 20.2.5: Ein tar-Archiv aus Textdateien ist gueltiges UTF-8 -- voller Nullbytes.
            return None if "\0" in text else text
        steuer = sum(1 for b in data if b < 32 and b not in (9, 10, 12, 13, 27))
        if steuer or 127 in data:
            return None  # Bild, Archiv, Programm ...
    return zeichensatz.lesen(data, "text/plain").strip()


def safe_name(name: str) -> str:
    """Macht aus einem hochgeladenen Namen einen, der gefahrlos auf die Platte darf.

    Der Name kommt vom Browser und damit von aussen: "../../.ssh/authorized_keys"
    waere sonst ein gueltiger Ablageort.
    """
    # 20.2.5: NFC -- der Mac schickt "ü" als u und Punkte, daraus wurde "U_bersicht.pdf".
    name = Path(unicodedata.normalize("NFC", name).replace("\\", "/")).name
    cleaned = "".join(
        character if character.isalnum() or character in "-_. " else "_" for character in name
    ).strip(". ")
    # 20.2.5: Die Endung bleibt, auch wenn der Name zu lang ist. Ohne ".pdf" galt ein PDF als
    # "kein Text und kein bekanntes Bildformat".
    endung = Path(cleaned).suffix
    if len(cleaned) > 80 and 1 < len(endung) <= 12:
        return cleaned[:80 - len(endung)].rstrip(". ") + endung
    return cleaned[:80].rstrip(". ") or "datei"


def block(name: str, data: bytes, limit: int, bild: Callable[[], str]) -> str:
    """Eine Datei als Text fuer das Gespraech: "[PDF Rechnung.pdf]", darunter ihr Inhalt.

    Args:
        name: Schon durch ``safe_name``. Eine Klammer im Namen beendete sonst den Kopf zu frueh.
        bild: Beschreibt die Datei, wenn sie ein Bild ist. Returns: der ganze Text dafuer.
    """
    suffix = Path(name).suffix.lower()
    if suffix in IMAGE_TYPES:
        if not looks_like_image(data):
            return f"[Bild {name}: keine gültige Bilddatei – nicht angenommen]"
        return bild()

    if suffix == ".pdf":
        from aquaticy.fetch import pdf_lesen

        pdf = pdf_lesen(data)
        if pdf.passwort:
            return f"[PDF {name}: hat ein Passwort – ohne das Passwort nicht lesbar]"
        if not pdf.text:
            return (
                f"[PDF {name}: kein Text enthalten – vermutlich ein Scan. "
                "Gescannte Seiten kann Aquaticy AI nicht lesen.]"
            )
        head = f"[PDF {name}" + (f", Titel: {pdf.titel}" if pdf.titel else "")
        if pdf.gelesen < pdf.seiten:
            head += f", gelesen sind nur die ersten {pdf.gelesen} von {pdf.seiten} Seiten"
        return f"{head}{kopf_gekuerzt(pdf.text, limit)}]\n{pdf.text[:limit]}"

    # 20.3.0: Word, Excel, PowerPoint, OpenOffice, EPUB, RTF und E-Mails.
    from aquaticy import dokumente

    if dokumente.lesbar(name, data):
        try:
            dok = dokumente.oeffnen(name, data)
        except dokumente.NichtLesbar as exc:
            return f"[Anhang {name}: {exc}]"
        fakten = "\n".join(f"{k}: {w}" for k, w in dok.fakten[:8])
        inhalt = f"{fakten}\n\n{dok.text}".strip()
        rest = " (nur der Anfang)" if dok.gekuerzt else ""
        return f"[{dok.was} {name}{rest}{kopf_gekuerzt(inhalt, limit)}]\n{inhalt[:limit]}"

    text = datei_text(data)
    if text is None:
        return f"[Anhang {name}: kein Text und kein bekanntes Bildformat]"
    if not text:
        return f"[Anhang {name}: leer]"
    return f"[Datei {name}{kopf_gekuerzt(text, limit)}]\n{text[:limit]}"

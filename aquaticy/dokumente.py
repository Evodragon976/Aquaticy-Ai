"""Liest Word, Excel, PowerPoint, OpenOffice, EPUB, RTF und E-Mails (20.3.0).

Fuer Dateien, die jemand an eine Nachricht haengt. PDF liest ``fetch.pdf_lesen``, Bilder sieht das
Vision-Modell an. Makros, Skripte und Verweise ins Netz werden nie ausgefuehrt oder geladen, XML
liest defusedxml (keine Entitaeten, keine DTD).

Der Leser stammt aus Aquaticy Drive (``drive/lesen.py``) und ist dort und hier derselbe. Ein Fehler
in einem von beiden steckt auch im anderen.
"""

from __future__ import annotations

import io
import math
import posixpath
import re
import sys
import zipfile
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import EmailPolicy
from functools import cached_property
from html.parser import HTMLParser
from itertools import groupby, islice
from typing import Any, cast
from urllib.parse import unquote

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring

from aquaticy import zeichensatz

MAX_ZEICHEN = 600_000
MAX_SEITEN = 400
MAX_XML = 40 * 1024 * 1024
MAX_ZEILEN = 20_000
#: So viel Text je Zelle einer Tabelle. Fehlt der Rest, steht dort "…".
MAX_ZELLE = 2_000


class NichtLesbar(ValueError):
    """Der Inhalt laesst sich nicht als Text lesen -- mit einem Satz, warum."""


@dataclass
class Dokument:
    """Was in der Datei steht. ``abschnitte``: (Ueberschrift, Text) je Seite, Folie, Blatt."""

    was: str
    abschnitte: list[tuple[str, str]] = field(default_factory=list)
    fakten: list[tuple[str, str]] = field(default_factory=list)
    tabelle: list[tuple[str, list[list[str]]]] = field(default_factory=list)
    hinweis: str = ""
    #: Stehen die Ueberschriften so in der Datei? "Seite 3" und "Folie 2" sind nur Zaehler.
    echte_titel: bool = False
    #: In ``abschnitte`` fehlt etwas vom Text (sehr lange Tabelle).
    gekuerzt: bool = False
    #: Zeilen koennen mitten im Satz enden (Textdatei, Mail). Beim Anzeigen bleiben sie so.
    umbrochen: bool = False

    @cached_property
    def teile(self) -> list[str]:
        """Der Text je Abschnitt zum Lesen in Saetzen, samt Ueberschrift. Seit 1.0.2: Ein
        Word-Dokument nur aus Ueberschriften (Tagesordnung, Aushang) hatte sonst "keinen Text"."""
        paare = [(k if self.echte_titel else "", ohne_umbruch(t) if self.umbrochen else t)
                 for k, t in self.abschnitte]
        return [z for paar in paare if (z := "\n".join(s for s in paar if s))]

    @property
    def text(self) -> str:
        return "\n\n".join(self.teile)[:MAX_ZEICHEN]


def _tag(element: Any) -> str:
    return str(element.tag).rpartition("}")[2]


def _angabe(element: Any, name: str) -> str:
    """Eine Angabe am Element, egal mit welchem Namensraum."""
    return next((str(w) for k, w in element.attrib.items() if k.rpartition("}")[2] == name), "")


#: "Vor-" am Ende der Zeile, "und Nachteile" am Anfang der naechsten: Dieser Strich trennt kein
#: Wort, er steht fuer eins.
_STRICH_BLEIBT = re.compile(r"(?:und|oder|sowie|and)\b|bzw\.")
#: Word malt Aufzaehlungspunkte mit Symbolschriften. Im PDF und im RTF steht dann ein Zeichen, das
#: sonst keine Schrift kennt.
_PUNKTE = re.compile("[\uf020-\uf0ff][ \t]*")


def fliessen(text: str) -> str:
    """Fuegt Zeilen zusammen, die nur wegen des Seitenrands umbrechen (PDF, Mails)."""
    absaetze: list[str] = []
    # Der offene Absatz in Stuecken, dazu seine Laenge. Eine Textdatei ohne Leerzeilen ist ein
    # einziger Absatz: Ihn je Zeile ganz anzusehen, dauerte bei 5 MB rund 25 Minuten.
    offen: list[str] = []
    laenge = 0
    for roh in _PUNKTE.sub("• ", _zeilenenden(text)).split("\n"):
        zeile = " ".join(roh.split())
        ende = offen[-1][-2:] if offen else ""
        if not zeile:
            if offen:
                absaetze.append("".join(offen))
            offen, laenge = [], 0
            continue
        if offen and re.fullmatch(r"[a-zäöüß]-", ende) and re.match(r"[a-zäöüß]", zeile):
            if _STRICH_BLEIBT.match(zeile):
                offen.append(" " + zeile)
            else:
                offen[-1] = offen[-1][:-1]
                offen.append(zeile)
                laenge -= 1
        elif offen and (re.match(r"(?:[-–•*▪]|\d{1,2}[.)]|[a-z]\))\s", zeile)
                        or (laenge < 60 and not re.search(r"[,;a-zäöüß]$", ende))
                        or (laenge < 50 and re.match(r"[A-ZÄÖÜ0-9]", zeile)
                            and ". " not in "".join(offen))):
            absaetze.append("".join(offen))
            offen, laenge = [zeile], 0
        else:
            offen.append(" " + zeile if offen else zeile)
        laenge += len(offen[-1])
    if offen:
        absaetze.append("".join(offen))
    return "\n".join(absaetze)


#: So lang sind die Zeilen eines Textes, der am Rand umbricht (72 Zeichen in Mails, 80 im Editor).
#: Kuerzere sind Notizen und Listen, laengere bricht niemand von Hand um.
RAND = (50, 160)


def ohne_umbruch(text: str, pdf: bool = False) -> str:
    """Wie :func:`fliessen`: Aus Zeilen, die nur am Rand umbrechen, werden wieder Absaetze.

    Eine Zeile, die lange vor dem Rand endet, endet mit Absicht. So bleiben Ueberschriften fuer
    sich, auch wenn die PDF keine Leerzeile kennt.

    Args:
        pdf: Hier bricht jede Zeile um, auch in einer schmalen Spalte.
    """
    zeilen = [" ".join(z.split()) for z in _zeilenenden(text).split("\n")]
    laengen = sorted(len(z) for z in zeilen if z)
    rand = laengen[int(len(laengen) * 0.9)] if laengen else 0
    if not pdf and not RAND[0] <= rand <= RAND[1]:
        return "\n".join(z for z in zeilen if z)
    gruppen: list[list[str]] = [[]]
    for zeile in zeilen:
        davor = gruppen[-1][-1] if gruppen[-1] else ""
        kopfzeile = (davor[-1:] in tuple(".!?:") and len(zeile) < rand * 0.6
                     and zeile[-1:] not in tuple(".,;!?"))
        if not zeile or (davor and not zeile[0].islower()
                         and (kopfzeile or len(davor) < rand * 0.75)):
            gruppen.append([])
        if zeile:
            gruppen[-1].append(zeile)
    return "\n".join(fliessen("\n".join(g)) for g in gruppen if g)


def lesbar(name: str, daten: bytes) -> bool:
    """Ist das etwas fuer dieses Modul? Es zaehlt der Inhalt, nur bei Mails die Endung."""
    return (daten[:4] in (b"PK\x03\x04", b"PK\x05\x06") or daten[:5] == b"{\\rtf"
            or daten[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or name.lower().endswith(".eml"))


def oeffnen(name: str, daten: bytes) -> Dokument:
    """Holt den Text aus einem Dokument.

    Raises:
        NichtLesbar: mit einem Satz, warum.
    """
    try:
        if daten[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
            dok = _zip(name.rpartition(".")[2].lower(), daten)
        elif daten[:5] == b"{\\rtf":
            dok = Dokument("Textdokument (RTF)", [("", _rtf(daten))])
        elif name.lower().endswith(".eml"):
            dok = _email(daten)
        else:
            raise NichtLesbar("Das ist ein altes Office-Format (vor 2007) oder ein Dokument mit "
                              "Passwort. Speichere es als .docx, .xlsx oder .pptx, dann kann ich "
                              "es lesen.")
    except NichtLesbar:
        raise
    except Exception as exc:  # Fremde Dateien enthalten jeden denkbaren Unsinn.
        print(f"  [Dokument] {type(exc).__name__}", file=sys.stderr, flush=True)
        raise NichtLesbar("Die Datei ist beschädigt oder hat ein Passwort.") from exc
    if not dok.text.strip():
        raise NichtLesbar("In der Datei steht kein Text.")
    return dok


def _eintrag(archiv: zipfile.ZipFile, name: str) -> bytes:
    with archiv.open(name) as quelle:
        daten = quelle.read(MAX_XML + 1)
    if len(daten) > MAX_XML:
        raise NichtLesbar("Das Dokument ist zu groß zum Lesen.")
    return daten


def _nummer(name: str) -> int:
    treffer = re.search(r"(\d+)\.xml$", name)
    return int(treffer.group(1)) if treffer else 0


def _zip(ende: str, daten: bytes) -> Dokument:
    archiv = zipfile.ZipFile(io.BytesIO(daten))
    namen = archiv.namelist()
    if "word/document.xml" in namen:
        return _docx(archiv)
    if "xl/workbook.xml" in namen:
        return _xlsx(archiv)
    if "ppt/presentation.xml" in namen:
        return _pptx(archiv, namen)
    if "content.xml" in namen and "mimetype" in namen:
        return _odf(ende, archiv)
    if "META-INF/container.xml" in namen and ende == "epub":
        return _epub(archiv, namen)
    dateien = [i for i in archiv.infolist() if not i.is_dir()]
    zeilen = "\n".join(f"{i.filename} – {groesse_text(i.file_size)}" for i in dateien[:300])
    rest = f"\n… und {len(dateien) - 300} weitere" if len(dateien) > 300 else ""
    return Dokument("Archiv", [("Inhalt", zeilen + rest)],
                    [("Dateien", str(len(dateien))),
                     ("Entpackt", groesse_text(sum(i.file_size for i in dateien)))])


#: Was nicht zum Text gehoert: dasselbe noch einmal fuer alte Programme, Geloeschtes und
#: Verschobenes, das Word oder Writer nur gemerkt hat, Notizen am Rand (samt Name und Datum) und die
#: Aussprache ueber japanischen Zeichen.
_DOPPELT = frozenset({"Fallback", "tracked-changes", "moveFrom", "annotation", "rt", "ruby-text"})
#: Zeichen, die als eigenes Element im Text stehen.
_ZEICHEN = {"tab": " ", "br": " ", "cr": " ", "s": " ", "line-break": " ", "noBreakHyphen": "-"}
#: Zeilen und Zellen einer Tabelle in Word, PowerPoint und OpenOffice.
_ZEILE = frozenset({"tr", "table-row"})
_ZELLE = frozenset({"tc", "table-cell", "covered-table-cell"})
#: Laengere Zeilen sind keine Tabelle: Damit ordnet jemand ganze Seiten an.
MAX_REIHE = 600


def _ueberspringen(element: Any, tag: str) -> bool:
    """Was nicht im Text steht -- auch die Beschreibung eines Bildes (``svg:desc``)."""
    return tag in _DOPPELT or (tag in ("title", "desc") and "svg" in str(element.tag))


def _absaetze(wurzel: Any, *, gemischt: bool = False) -> list[tuple[str, str, str]]:
    """Alle Absaetze der Reihe nach: (Element, Vorlage, Text). Eine Zeile einer Tabelle ist einer:
    "Schraube | 10 | 2,50 €".

    Ein Textfeld oder eine Fussnote steckt *in* einem anderen Absatz und zaehlt darum fuer sich --
    sonst stuende der Text mehrfach da. *gemischt*: Bei OpenOffice steht der Text direkt in den
    Elementen und dahinter, bei Word und PowerPoint nur in ``t``. Ein Durchgang ohne Rekursion:
    Auch tausende ineinander gesteckte Absaetze halten Drive nicht auf.
    """
    fertig: list[tuple[str, list[str], list[str]]] = []
    #: Zu jedem Absatz: Zeile und Zelle der aeussersten Tabelle, sonst (0, 0).
    orte: list[tuple[int, int]] = []
    reihe = zelle = tiefe = 0
    offen: list[tuple[str, list[str], list[str]]] = []
    stapel: list[tuple[Any, Iterator[Any]]] = [(None, iter((wurzel,)))]
    while stapel:
        eltern, kinder = stapel[-1]
        element = next(kinder, None)
        if element is None:
            stapel.pop()
            if eltern is not None and _tag(eltern) in ("p", "h"):
                offen.pop()
            elif eltern is not None and _tag(eltern) in _ZEILE:
                tiefe -= 1
        elif not _ueberspringen(element, tag := _tag(element)):
            if tag in _ZEILE:
                tiefe += 1
                reihe += tiefe == 1
            elif tag in _ZELLE and tiefe == 1:
                zelle += 1
            if tag in ("p", "h"):
                offen.append((tag, [], []))
                fertig.append(offen[-1])
                orte.append((reihe, zelle) if tiefe else (0, 0))
            if offen:
                if tag == "pStyle":
                    offen[-1][1].append(_angabe(element, "val"))
                offen[-1][2].append(_ZEICHEN.get(tag, ""))
                if element.text and (gemischt or tag == "t"):
                    offen[-1][2].append(element.text)
            stapel.append((element, iter(element)))
            continue
        else:
            eltern = element
        if gemischt and offen and eltern is not None and eltern.tail:
            offen[-1][2].append(eltern.tail)
    alle = [(ort, (tag, "".join(stil[:1]), zeile))
            for ort, (tag, stil, stuecke) in zip(orte, fertig, strict=True)
            if (zeile := " ".join("".join(stuecke).split()))]
    ergebnis: list[tuple[str, str, str]] = []
    for (nummer, _), gruppe in groupby(alle, key=lambda e: (e[0][0], 0)):
        absaetze = list(gruppe)
        zellen = [ort[1] for ort, _ in absaetze]
        if (nummer and 1 < len(zellen) == len(set(zellen))
                and sum(len(a[2]) for _, a in absaetze) <= MAX_REIHE):
            ergebnis.append(("p", "", " | ".join(a[2] for _, a in absaetze)))
        else:
            ergebnis += [a for _, a in absaetze]
    return ergebnis


#: Laenger ist keine Ueberschrift, sondern ein Absatz mit der falschen Vorlage.
MAX_TITEL = 200


def _docx(archiv: zipfile.ZipFile) -> Dokument:
    wurzel = fromstring(_eintrag(archiv, "word/document.xml"), forbid_dtd=True)
    abschnitte: list[tuple[str, list[str]]] = [("", [])]
    for _, stil, zeile in _absaetze(wurzel):
        if len(zeile) <= MAX_TITEL and re.match(
                r"(?i)(?:heading|berschrift|überschrift|title|titel)", stil):
            abschnitte.append((zeile, []))
        else:
            abschnitte[-1][1].append(zeile)
    fertig = [(k, "\n".join(z)) for k, z in abschnitte if k or z]
    return Dokument("Word-Dokument", fertig, echte_titel=True)


def _bezuege(archiv: zipfile.ZipFile, name: str) -> dict[str, str]:
    """Kennung -> Pfad im Archiv, aus einer ``.rels``-Datei."""
    ort = posixpath.dirname(posixpath.dirname(name))
    return {str(r.get("Id")): posixpath.normpath(posixpath.join(
                "/" + ort, str(r.get("Target") or ""))).lstrip("/")
            for r in fromstring(_eintrag(archiv, name), forbid_dtd=True)}


def _folien(archiv: zipfile.ZipFile, namen: list[str]) -> list[str]:
    """Die Folien, wie sie im Vortrag aufeinander folgen. Die Dateinamen zaehlen oft anders."""
    try:
        bezuege = _bezuege(archiv, "ppt/_rels/presentation.xml.rels")
        ablauf = fromstring(_eintrag(archiv, "ppt/presentation.xml"), forbid_dtd=True)
        # ``id`` ohne Namensraum ist eine Nummer. Gemeint ist die Kennung mit "}".
        folien = [bezuege.get(w, "") for e in ablauf.iter() if _tag(e) == "sldId"
                  for k, w in e.attrib.items() if k.endswith("}id")]
    except (KeyError, ParseError, DefusedXmlException):
        folien = []
    vorhanden = set(namen)
    return [f for f in folien if f in vorhanden] or sorted(
        (n for n in namen if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=_nummer)


def _pptx(archiv: zipfile.ZipFile, namen: list[str]) -> Dokument:
    folien = _folien(archiv, namen)
    dok = Dokument("Präsentation", fakten=[("Folien", str(len(folien)))])
    for i, name in enumerate(folien[:MAX_SEITEN], 1):
        absaetze = _absaetze(fromstring(_eintrag(archiv, name), forbid_dtd=True))
        dok.abschnitte.append((f"Folie {i}", "\n".join(zeile for _, _, zeile in absaetze)))
    return dok


def _spalte(bezug: str) -> int:
    zahl = 0
    # Mehr als drei Buchstaben hat keine Spalte ("XFD" ist die letzte).
    for buchstabe in re.match(r"[A-Z]{0,4}", bezug or "").group():  # type: ignore[union-attr]
        zahl = zahl * 26 + ord(buchstabe) - 64
    return zahl - 1


#: Eingebaute Formate fuer Datum und Uhrzeit (ECMA-376, 18.8.30). Eigene stehen in styles.xml.
_DATUMSFORMAT = {**dict.fromkeys((14, 15, 16, 17), "d.m.y"), 22: "d.m.y h:mm",
                 **dict.fromkeys((18, 19, 20, 21, 45, 47), "h:mm:ss"), 46: "[h]:mm:ss",
                 **dict.fromkeys((*range(27, 37), *range(50, 59)), "d.m.y"),
                 9: "0%", 10: "0.00%"}


def _formatart(code: str) -> str:
    """Was ein Zahlenformat meint: "datum", "zeit", "beides", "dauer", "prozent" oder ""."""
    erster = code.split(";")[0].lower()
    dauer = re.search(r"\[(?:h+|m+|s+)\]", erster)
    # Texte, Farben, Waehrungen und Bedingungen zaehlen nicht: "Red" enthaelt auch ein d.
    klar = re.sub(r'"[^"]*"|\\.|_.|\*.|\[[^\]]*\]|am/pm|a/p', "", erster)
    if dauer:
        return "dauer"
    zeit = bool(re.search(r"[hs]", klar))
    datum = bool(re.search(r"[dy]", klar)) or ("m" in klar and not zeit)
    if klar.strip() in ("general", "standard"):
        return ""
    if "%" in klar:
        return "prozent"
    return "beides" if datum and zeit else "datum" if datum else "zeit" if zeit else ""


def _zellformate(archiv: zipfile.ZipFile) -> list[str]:
    """Zu jeder Formatnummer einer Zelle (``s``), was die Zahl darin bedeutet."""
    if "xl/styles.xml" not in archiv.namelist():
        return []
    codes = dict(_DATUMSFORMAT)
    formate: list[str] = []
    for teil in fromstring(_eintrag(archiv, "xl/styles.xml"), forbid_dtd=True):
        if _tag(teil) == "numFmts":
            for eigenes in teil:
                nummer = str(eigenes.get("numFmtId") or "")
                if nummer.isdigit():
                    codes[int(nummer)] = str(eigenes.get("formatCode") or "")
        elif _tag(teil) == "cellXfs":
            for form in teil:
                nummer = str(form.get("numFmtId") or "0")
                formate.append(_formatart(codes.get(int(nummer), "") if nummer.isdigit() else ""))
    return formate


def _excelzahl(roh: str) -> str:
    """"19.989999999999998" -> "19,99". Excel zeigt hoechstens 15 Stellen, und mit Punkt gaelte
    "0.125" hinterher als 125."""
    try:
        zahl = float(roh)
    except ValueError:
        return roh
    if not math.isfinite(zahl) or not (zahl == 0 or 1e-9 <= abs(zahl) < 1e15):
        return roh.replace(".", ",")
    return format(Decimal(f"{zahl:.15g}"), "f").replace(".", ",")


def _excelwert(roh: str, art: str, ab_1904: bool) -> str:
    """Excel speichert ein Datum als Zahl der Tage seit 1900. Hier wird wieder ein Datum daraus."""
    try:
        zahl = float(roh)
    except ValueError:
        return roh
    if art == "prozent":
        return f"{zahl * 100:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " %"
    if not 0 <= zahl < 2_958_466:  # 31.12.9999
        return roh
    sekunden = round((zahl % 1) * 86_400)
    if art == "dauer":
        minuten = (int(zahl) * 86_400 + sekunden) // 60
        return f"{minuten // 60}:{minuten % 60:02d}"
    # Excel haelt 1900 fuer ein Schaltjahr: Bis zum 28.2.1900 zaehlt ein Tag weniger.
    beginn = datetime(1904, 1, 1) if ab_1904 else datetime(1899, 12, 31 if zahl < 60 else 30)
    wann = beginn + timedelta(days=int(zahl), seconds=sekunden)
    uhr = wann.strftime("%H:%M:%S" if wann.second else "%H:%M")
    if art == "zeit":
        return uhr
    tag = f"{wann.day:02d}.{wann.month:02d}.{wann.year}"
    return f"{tag} {uhr}" if art != "datum" and sekunden else tag


def _zelle(text: str) -> str:
    sauber = " ".join(text.split())
    return sauber if len(sauber) <= MAX_ZELLE else sauber[:MAX_ZELLE] + " …"


def _zelltext(element: Any) -> str:
    """Der Text in einer Zelle, ohne die Aussprache ueber japanischen Zeichen (``rPh``)."""
    return "".join(t.text or "" for teil in element if _tag(teil) != "rPh"
                   for t in teil.iter() if _tag(t) == "t")


def _zu_lang(dok: Dokument) -> None:
    dok.hinweis = f"Die Tabelle ist sehr lang. Gelesen habe ich {MAX_ZEILEN:,} Zeilen.".replace(
        ",", ".")


def _xlsx(archiv: zipfile.ZipFile) -> Dokument:
    texte: list[str] = []
    if "xl/sharedStrings.xml" in archiv.namelist():
        for si in fromstring(_eintrag(archiv, "xl/sharedStrings.xml"), forbid_dtd=True):
            texte.append(_zelle(_zelltext(si)))
    mappe = fromstring(_eintrag(archiv, "xl/workbook.xml"), forbid_dtd=True)
    formate = _zellformate(archiv)
    ab_1904 = any(_tag(e) == "workbookPr" and e.get("date1904") in ("1", "true") for e in mappe)
    bezuege = _bezuege(archiv, "xl/_rels/workbook.xml.rels")
    dok = Dokument("Excel-Tabelle")
    uebrig = MAX_ZEILEN
    for blatt in (b for b in mappe.iter() if _tag(b) == "sheet"):
        kennung = next((v for k, v in blatt.attrib.items() if k.endswith("}id")), "")
        pfad = bezuege.get(kennung, "")
        if pfad not in archiv.namelist() or "worksheets" not in pfad:
            continue
        zeilen: list[list[str]] = []
        for zeile in fromstring(_eintrag(archiv, pfad), forbid_dtd=True).iter():
            if _tag(zeile) != "row":
                continue
            if uebrig <= 0:
                _zu_lang(dok)
                break
            werte: list[str] = []
            for zelle in zeile:
                stelle = _spalte(str(zelle.get("r") or ""))
                if stelle > 200:
                    break
                while 0 <= len(werte) < stelle:
                    werte.append("")
                roh = "".join(_zelltext(t) if _tag(t) == "is" else t.text or ""
                              for t in zelle if _tag(t) in ("v", "is"))
                if zelle.get("t") == "s" and roh.isdigit() and int(roh) < len(texte):
                    werte.append(texte[int(roh)])  # derselbe Text, nicht noch einmal kopiert
                    continue
                if zelle.get("t") in (None, "n"):
                    nummer = str(zelle.get("s") or "")
                    stil = int(nummer) if re.fullmatch(r"[0-9]{1,6}", nummer) else -1
                    roh = (_excelwert(roh, formate[stil], ab_1904)
                           if roh and 0 <= stil < len(formate) and formate[stil]
                           else _excelzahl(roh))
                elif zelle.get("t") == "b":
                    roh = {"1": "WAHR", "0": "FALSCH"}.get(roh, roh)
                elif zelle.get("t") == "d":  # ein Datum nach ISO 8601, ganz ohne Zahl
                    roh = re.sub(r"^(\d{4})-(\d\d)-(\d\d)(?:T00:00(?::00)?)?", r"\3.\2.\1", roh)
                werte.append(_zelle(roh))
            if any(werte):
                zeilen.append(werte)
                uebrig -= 1
        if zeilen:
            dok.tabelle.append((str(blatt.get("name") or "Tabelle"), zeilen))
    _tabellentext(dok)
    return dok


def mal(zahl: int, eins: str, viele: str) -> str:
    """„1 Zeile“, „20.000 Zeilen“."""
    return f"1 {eins}" if zahl == 1 else f"{zahl:,} {viele}".replace(",", ".")


def _tabellentext(dok: Dokument) -> None:
    platz = MAX_ZEICHEN
    for name, zeilen in dok.tabelle:
        dok.fakten.append((f"Tabelle „{name}“" if len(dok.tabelle) > 1 else "Umfang",
                           mal(len(zeilen), "Zeile", "Zeilen") + ", "
                           + mal(max(len(z) for z in zeilen), "Spalte", "Spalten")))
        text = []
        for zeile in zeilen:
            text.append(" | ".join(zeile))
            platz -= len(text[-1]) + 1
            if platz <= 0:
                dok.gekuerzt = True
                break
        dok.abschnitte.append((name, "\n".join(text)))
        if platz <= 0:
            break


def _mal(element: Any, name: str) -> int:
    """Gleiche Nachbarn speichert OpenOffice nur einmal und schreibt dazu, wie oft sie vorkommen."""
    mal = _angabe(element, name)
    return int(mal) if re.fullmatch(r"[1-9][0-9]{0,8}", mal) else 1


def _ods_zeile(zeile: Any) -> list[str]:
    """Die Werte einer Tabellenzeile, jeder in seiner Spalte. Leer: Die Zeile ist leer."""
    werte: list[str] = []
    for zelle in zeile:
        # Verdeckt: Hier reicht eine verbundene Zelle hinein. Die Spalte zaehlt trotzdem.
        if _tag(zelle) in ("table-cell", "covered-table-cell") and len(werte) < 200:
            text = _zelle(" ".join(z for _, _, z in _absaetze(zelle, gemischt=True)))
            werte += [text] * min(_mal(zelle, "number-columns-repeated"), 200 - len(werte))
    while werte and not werte[-1]:
        werte.pop()
    return werte


def _odf(ende: str, archiv: zipfile.ZipFile) -> Dokument:
    wurzel = fromstring(_eintrag(archiv, "content.xml"), forbid_dtd=True)
    was = {"ods": "Tabelle (OpenDocument)", "odp": "Präsentation (OpenDocument)"}.get(
        ende, "Textdokument (OpenDocument)")
    if ende == "ods":
        dok = Dokument(was)
        for tabelle in (t for t in wurzel.iter() if _tag(t) == "table"):
            zeilen: list[list[str]] = []
            for zeile in (z for z in tabelle.iter() if _tag(z) == "table-row"):
                werte = _ods_zeile(zeile)
                if werte:
                    zeilen += [werte] * min(_mal(zeile, "number-rows-repeated"),
                                            MAX_ZEILEN - len(zeilen))
                if len(zeilen) >= MAX_ZEILEN:
                    _zu_lang(dok)
                    break
            if zeilen:
                name = next((v for k, v in tabelle.attrib.items() if k.endswith("}name")), "")
                dok.tabelle.append((name or "Tabelle", zeilen))
        _tabellentext(dok)
        return dok
    abschnitte: list[tuple[str, list[str]]] = [("", [])]
    for tag, _, zeile in _absaetze(wurzel, gemischt=True):
        if tag == "h" and len(zeile) <= MAX_TITEL:
            abschnitte.append((zeile, []))
        else:
            abschnitte[-1][1].append(zeile)
    return Dokument(was, [(k, "\n".join(z)) for k, z in abschnitte if k or z], echte_titel=True)


def _kapitel(archiv: zipfile.ZipFile, namen: list[str]) -> list[str]:
    """Die Kapitel, wie sie im Buch aufeinander folgen. Im Archiv liegen sie oft anders."""
    try:
        behaelter = fromstring(_eintrag(archiv, "META-INF/container.xml"), forbid_dtd=True)
        paket = next(unquote(_angabe(e, "full-path")) for e in behaelter.iter()
                     if _tag(e) == "rootfile")
        buch = fromstring(_eintrag(archiv, paket), forbid_dtd=True)
        ort = posixpath.dirname(paket)
        ziele = {e.get("id"): posixpath.normpath(posixpath.join(ort, unquote(_angabe(e, "href"))))
                 for e in buch.iter() if _tag(e) == "item"}
        reihe = [ziele.get(e.get("idref"), "") for e in buch.iter() if _tag(e) == "itemref"]
    except (KeyError, StopIteration, ParseError, DefusedXmlException):
        reihe = []
    vorhanden = set(namen)
    return [n for n in dict.fromkeys(reihe) if n in vorhanden] or [
        n for n in namen if n.lower().endswith((".xhtml", ".html", ".htm"))]


def _epub(archiv: zipfile.ZipFile, namen: list[str]) -> Dokument:
    dok = Dokument("E-Book")
    zeichen = 0
    for name in _kapitel(archiv, namen)[:MAX_SEITEN]:
        titel, text = _html_text(zeichensatz.lesen(_eintrag(archiv, name)))
        if text.strip():
            dok.abschnitte.append((titel or f"Kapitel {len(dok.abschnitte) + 1}", text))
            zeichen += len(text)
        if zeichen > MAX_ZEICHEN:
            dok.hinweis = "Das Buch ist sehr lang. Gelesen habe ich nur den Anfang."
            break
    dok.fakten.append(("Kapitel", str(len(dok.abschnitte))))
    return dok


#: Steht zwischen zwei Zellen, bis die Zeile fertig ist. Kommt in HTML nicht vor.
_TRENNER = "\x1f"


class _Html(HTMLParser):
    _AUS = frozenset({"script", "style", "noscript", "template", "svg", "head", "nav", "footer"})
    #: Alles andere beendet den Kopf, auch ohne </head> -- das darf in HTML fehlen.
    _IM_KOPF = frozenset({"head", "title", "meta", "link", "base", "style", "script", "noscript",
                          "template"})
    _BLOCK = frozenset((
        "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section",
        "article", "table", "ul", "ol", "blockquote", "header", "main", "dd", "dt"))

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stuecke: list[str] = []
        self.titel = ""
        # Was gerade nicht zaehlt, der Reihe nach, dazu die Anzahl je Tag. Die Reihe jedes Mal
        # abzusuchen, dauerte bei 100.000 offenen <svg> (500 KB) eine halbe Minute.
        self._aus: list[str] = []
        self._zahl: Counter[str] = Counter()
        self._im_titel = False
        self._fest = 0  # in <pre> zaehlt jeder Zeilenumbruch
        self._reihen: list[int] = []  # wo in ``stuecke`` die offenen Tabellenzeilen beginnen

    def _schliessen(self, tag: str) -> None:
        """Beendet das letzte offene *tag* und alles, was darin noch offen ist."""
        while self._aus:
            weg = self._aus.pop()
            self._zahl[weg] -= 1
            if weg == tag:
                return

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag not in self._IM_KOPF:
            while self._zahl["head"]:
                self._schliessen("head")
        if tag == "title" and not self.titel:
            self._im_titel = True
        if tag == "pre":
            self._fest += 1
        if tag in self._AUS:
            self._aus.append(tag)
            self._zahl[tag] += 1
        elif tag in self._BLOCK or tag == "pre":
            self.stuecke.append("\n")
            if tag == "tr":
                self._reihen.append(len(self.stuecke))
        elif tag in ("td", "th"):
            self.stuecke.append(_TRENNER)

    def _reihe_fertig(self) -> None:
        """Die Zellen einer kurzen Tabellenzeile kommen in eine Zeile: "Schraube | 10 | 2,50 €"."""
        von = self._reihen.pop()
        if len(self.stuecke) - von > 200:
            return
        zellen = [[z for roh in zelle.split("\n") if (z := " ".join(roh.split()))]
                  for zelle in "".join(self.stuecke[von:]).split(_TRENNER)]
        text = " | ".join(z[0] for z in zellen if z)
        if len(text) <= MAX_REIHE and all(len(z) < 2 for z in zellen):
            self.stuecke[von:] = [text]

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._im_titel = False
        if tag == "pre":
            self._fest = max(0, self._fest - 1)
        if self._zahl[tag]:
            self._schliessen(tag)
        elif tag in self._BLOCK or tag == "pre":
            if tag == "tr" and self._reihen:
                self._reihe_fertig()
            self.stuecke.append("\n")

    def handle_data(self, data: str) -> None:
        if self._im_titel:
            self.titel += data
        elif not self._aus:
            # Ein Zeilenumbruch im Quelltext ist nur ein Leerzeichen. Sonst zerfaellt jeder Satz,
            # den ein Programm nach 72 Zeichen umbricht.
            self.stuecke.append(data if self._fest else re.sub(r"\s+", " ", data))


def _html_text(quelle: str) -> tuple[str, str]:
    leser = _Html()
    leser.feed(quelle[:5_000_000])
    leser.close()  # Sonst fehlt der letzte Satz, wenn darin ein "&" steht.
    text = "".join(leser.stuecke).replace(_TRENNER, "\n")
    zeilen = (" ".join(z.split()) for z in text.split("\n"))
    return " ".join(leser.titel.split())[:200], "\n".join(z for z in zeilen if z)


#: Zeichen, fuer die RTF ein eigenes Wort hat.
_RTF_WORT = {"par": "\n", "line": "\n", "row": "\n", "sect": "\n", "page": "\n", "tab": " ",
             "cell": " ", "emspace": " ", "enspace": " ", "endash": "–", "emdash": "—",
             "bullet": "•", "lquote": "‘", "rquote": "’", "ldblquote": "“", "rdblquote": "”"}
_RTF_ZEICHEN = {"{": "{", "}": "}", "\\": "\\", "~": " ", "_": "-"}
_RTF_STUMM = frozenset({"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "header",
                        "footer"})


def _rtf(daten: bytes) -> str:
    text = daten[:10_000_000].decode("latin-1")
    aus: list[str] = []
    tiefe, stumm, seite = 0, 0, "cp1252"
    # Hinter jedem \u steht ein Ersatz fuer alte Programme ("\u252\'fc"). Wer \u kennt, laesst
    # ihn weg -- so viele Zeichen, wie \uc sagt. Sonst wird aus "Müller" ein "Müüller".
    ersatz, weg = [1], 0
    bytes_ = bytearray()
    for treffer in re.finditer(
            r"([{}])|\\'([0-9a-fA-F]{2})|\\([a-z]+)(-?\d{1,10})? ?|\\([^a-z])|([^{}\\]+)", text):
        klammer, hexa, wort, wert, zeichen, klar = treffer.groups()
        if bytes_ and (not hexa or weg):  # Chinesisch und Japanisch haben zwei Bytes je Zeichen.
            aus.append(bytes_.decode(seite, "replace"))
            bytes_.clear()
        if klammer:
            weg = 0
            if klammer == "{":
                tiefe += 1
                ersatz.append(ersatz[-1])
            else:
                tiefe -= 1
                stumm = 0 if tiefe < stumm else stumm
                del ersatz[max(1, len(ersatz) - 1):]
        elif stumm:
            continue
        elif zeichen == "*" or wort in _RTF_STUMM or (wort == "deleted" and wert != "0"):
            stumm = tiefe
        elif wort == "uc":
            ersatz[-1] = max(0, min(int(wert or 1), 10))
        elif wort == "ansicpg":
            seite = zeichensatz.alphabet(f"cp{wert}") or "cp1252"
        elif wort == "u":
            aus.append(chr(int(wert or 0) % 65536))
            weg = ersatz[-1]
        elif weg and (hexa or klar):
            if klar and len(klar) > weg:
                aus.append(klar[weg:].replace("\r", "").replace("\n", ""))
            weg = max(0, weg - len(klar or "x"))
        elif hexa:
            bytes_.append(int(hexa, 16))
        elif wort in _RTF_WORT:
            aus.append(_RTF_WORT[wort])
        elif zeichen in _RTF_ZEICHEN:
            aus.append(_RTF_ZEICHEN[zeichen])
        elif klar:
            aus.append(klar.replace("\r", "").replace("\n", ""))
    aus.append(bytes_.decode(seite, "replace"))
    # Ein Emoji steht als zwei Haelften da. Erst zusammen sind sie ein Zeichen.
    klar = "".join(aus).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    zeilen = (" ".join(z.split()) for z in _PUNKTE.sub("• ", klar).split("\n"))
    return "\n".join(z for z in zeilen if z)


#: So lang darf eine Kopfzeile einer Mail sein. Der Leser von Python wird mit ihrer Laenge
#: quadratisch langsam: 200 KB "a=b; a=b; ..." hielten den Server 24 Sekunden an, 2 MB Stunden.
MAX_KOPF = 2_000


class _KurzeKoepfe(EmailPolicy):
    def header_source_parse(self, sourcelines: Any) -> tuple[str, str]:
        name, wert = super().header_source_parse(sourcelines)
        return name[:200], wert[:MAX_KOPF]


def _zeilenenden(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _email(daten: bytes) -> Dokument:
    nachricht = cast(EmailMessage, BytesParser(policy=_KurzeKoepfe()).parsebytes(daten))
    dok = Dokument("E-Mail")
    for kopf, wie in (("from", "Von"), ("to", "An"), ("date", "Datum"), ("subject", "Betreff")):
        if nachricht.get(kopf):
            # 20.4.1: "22.12.2026, 10:00 Uhr" statt "Tue, 22 Dec 2026 10:00:00 +0100".
            wann = getattr(nachricht[kopf], "datetime", None)
            dok.fakten.append((wie, f"{wann:%d.%m.%Y, %H:%M} Uhr" if wann else
                               str(nachricht[kopf])[:300]))
    teil = nachricht.get_body(preferencelist=("plain", "html"))
    if teil is not None:
        roh = teil.get_payload(decode=True)
        # Nicht get_content(): Das nimmt jeden Zeichensatz, den die Mail nennt, auch "punycode".
        text = zeichensatz.lesen(roh if isinstance(roh, bytes) else b"",
                                 f"text/{teil.get_content_subtype()}; "
                                 f"charset={teil.get_content_charset() or 'utf-8'}")
        html = teil.get_content_subtype() == "html"
        dok.abschnitte.append(("", _html_text(text)[1] if html else _zeilenenden(text)))
        dok.umbrochen = not html
    anhaenge = [str(a.get_filename() or "ohne Namen")
                for a in islice(nachricht.iter_attachments(), 20)]
    if anhaenge:
        dok.fakten.append(("Anhänge", ", ".join(anhaenge)))
    return dok


def groesse_text(zahl: float) -> str:
    for einheit in ("Byte", "KB", "MB"):
        if zahl < 1000:
            return (f"{zahl:.0f}" if einheit == "Byte" or zahl >= 100 else
                    f"{zahl:.1f}".replace(".", ",")) + f" {einheit}"
        zahl /= 1000
    return f"{zahl:.2f} GB".replace(".", ",")

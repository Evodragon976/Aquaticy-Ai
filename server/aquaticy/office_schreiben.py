"""Schreibt Word- und Excel-Dateien -- ohne Office und ohne fremdes Paket (20.3.0).

Beide sind ZIP-Archive mit XML. Word entsteht aus denselben Bausteinen wie die PDF
(``bloecke.py``), Excel aus einer Tabelle: CSV, eine Markdown-Tabelle oder eine JSON-Liste.

Formeln kommen nur aus einer festen Liste in die Tabelle. Eine Zelle aus fremdem Text darf beim
Oeffnen nichts nachladen und nichts starten ("=WEBSERVICE(...)", "=cmd|...").
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape, quoteattr

from aquaticy.bloecke import Block, Lauf, erster_titel, klartext, zerlegen

MAX_REIHEN, MAX_SPALTEN, MAX_ZELLE = 100_000, 200, 32_000
_WORD_RAND = 1247
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_P = "http://schemas.openxmlformats.org/package/2006"
_KOPF = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
#: Was in XML 1.0 nicht vorkommen darf.
_UNGUELTIG = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")


class OfficeFehler(ValueError):
    """Daraus laesst sich keine Datei machen -- mit einem Satz, warum (deutsch, englisch)."""

    def __init__(self, text: str, en: str = "") -> None:
        super().__init__(text)
        self.en = en or text


def _xml(text: str) -> str:
    return escape(_UNGUELTIG.sub("", text))


def _archiv(teile: dict[str, str]) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as archiv:
        for name, inhalt in teile.items():
            # Ein festes Datum: Derselbe Text ergibt dieselbe Datei.
            eintrag = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            eintrag.compress_type = zipfile.ZIP_DEFLATED
            archiv.writestr(eintrag, inhalt.encode("utf-8"))
    return puffer.getvalue()


def _rahmen(teile: dict[str, str], haupt: str, art: str, titel: str,
            jetzt: datetime | None) -> dict[str, str]:
    """Was jede Office-Datei braucht: Inhaltsverzeichnis, Verweise und Angaben zum Dokument."""
    zeit = (jetzt or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    arten = "".join(
        f'<Override PartName="/{name}" ContentType="application/vnd.openxmlformats-officedocument.'
        f'{_ART[name.rpartition("/")[2] if "sheet" not in name else "sheet"]}+xml"/>'
        for name in teile if not name.endswith(".rels"))
    return {
        "[Content_Types].xml": (
            f'{_KOPF}<Types xmlns="{_P}/content-types"><Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default '
            f'Extension="xml" ContentType="application/xml"/>{arten}<Override '
            'PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.'
            'core-properties+xml"/></Types>'),
        "_rels/.rels": (
            f'{_KOPF}<Relationships xmlns="{_P}/relationships"><Relationship Id="rId1" '
            f'Type="{_R}/officeDocument" Target="{haupt}"/><Relationship Id="rId2" '
            f'Type="{_P}/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '</Relationships>'),
        "docProps/core.xml": (
            f'{_KOPF}<cp:coreProperties xmlns:cp="{_P}/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{_xml(titel or art)}</dc:title><dc:creator>Aquaticy</dc:creator>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{zeit}</dcterms:created>'
            '</cp:coreProperties>'),
        **teile}


_ART = {
    "document.xml": "wordprocessingml.document.main", "styles.xml": "wordprocessingml.styles",
    "numbering.xml": "wordprocessingml.numbering", "workbook.xml": "spreadsheetml.sheet.main",
    "tabelle-styles.xml": "spreadsheetml.styles", "sheet": "spreadsheetml.worksheet"}


# -- Word -----------------------------------------------------------------------------------------

def _word_laeufe(laeufe: list[Lauf], links: list[str]) -> str:
    fertig = []
    for lauf in laeufe:
        art = "".join((
            '<w:rStyle w:val="Hyperlink"/>' if lauf.link else "",
            '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>'
            if lauf.code else "",
            "<w:b/>" if lauf.fett else "", "<w:i/>" if lauf.kursiv else "",
            "<w:strike/>" if lauf.durch else ""))
        eigenschaft = f"<w:rPr>{art}</w:rPr>" if art else ""
        teile = "<w:br/>".join(f'<w:t xml:space="preserve">{_xml(z)}</w:t>' if z else ""
                               for z in lauf.text.split("\n"))
        stueck = f"<w:r>{eigenschaft}{teile}</w:r>"
        if lauf.link:
            if lauf.link not in links:
                links.append(lauf.link)
            stueck = f'<w:hyperlink r:id="link{links.index(lauf.link)}">{stueck}</w:hyperlink>'
        fertig.append(stueck)
    return "".join(fertig)


def _word_absatz(inhalt: str, vorlage: str = "", mehr: str = "") -> str:
    art = (f'<w:pStyle w:val="{vorlage}"/>' if vorlage else "") + mehr
    return f"<w:p>{f'<w:pPr>{art}</w:pPr>' if art else ''}{inhalt}</w:p>"


def _word_weiten(block: Block) -> list[int]:
    """Spaltenbreiten nach dem laengsten Text, zusammen hoechstens so breit wie die Seite."""
    laengen = [max(6, *(min(60, len(zeile)) for reihe in block.zeilen[:300]
                        for zeile in klartext(reihe[nr]).split("\n")))
               for nr in range(len(block.lage))]
    weiten = [laenge * 105 + 250 for laenge in laengen]
    ganz = 11906 - 2 * _WORD_RAND
    return weiten if sum(weiten) <= ganz else [w * ganz // sum(weiten) for w in weiten]


def _word_tabelle(block: Block, links: list[str]) -> str:
    seite = {"l": "left", "m": "center", "r": "right"}
    weiten = _word_weiten(block)
    reihen = []
    for nr, reihe in enumerate(block.zeilen):
        kopf = "<w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>" if nr == 0 else ""
        zellen = []
        for zelle, lage, weite in zip(reihe, block.lage, weiten, strict=True):
            inhalt = _word_laeufe([Lauf(z.text, True, z.kursiv, z.code, z.durch, z.link)
                                   for z in zelle] if nr == 0 else zelle, links)
            farbe = '<w:shd w:val="clear" w:color="auto" w:fill="EDEDED"/>' if nr == 0 else ""
            zellen.append(f'<w:tc><w:tcPr><w:tcW w:w="{weite}" w:type="dxa"/>{farbe}</w:tcPr>'
                          + _word_absatz(inhalt, "Tabellentext", f'<w:jc w:val="{seite[lage]}"/>')
                          + "</w:tc>")
        reihen.append(f"<w:tr>{kopf}{''.join(zellen)}</w:tr>")
    spalten = "".join(f'<w:gridCol w:w="{weite}"/>' for weite in weiten)
    # Zwei Tabellen direkt hintereinander verschmelzen in Word -- darum ein leerer Absatz danach.
    return ('<w:tbl><w:tblPr><w:tblStyle w:val="Tabelle"/><w:tblW w:w="0" w:type="auto"/>'
            f"</w:tblPr><w:tblGrid>{spalten}</w:tblGrid>{''.join(reihen)}</w:tbl>"
            + _word_absatz("", "Tabellentext"))


def _word_stil(kennung: str, name: str, absatz: str = "", zeichen: str = "",
               basis: str = "Standard", mehr: str = "") -> str:
    return (f'<w:style w:type="paragraph" w:styleId="{kennung}"><w:name w:val="{name}"/>'
            f'<w:basedOn w:val="{basis}"/>{mehr}<w:qFormat/><w:pPr>{absatz}</w:pPr>'
            f"<w:rPr>{zeichen}</w:rPr></w:style>")


def _word_vorlagen(sprache: str) -> str:
    titel = "".join(
        _word_stil(f"Titel{n}", f"heading {n}",
                   f'<w:keepNext/><w:spacing w:before="{vor}" w:after="{nach}"/>'
                   f'<w:outlineLvl w:val="{n - 1}"/>', f'<w:b/><w:sz w:val="{groesse}"/>',
                   mehr='<w:next w:val="Standard"/>')
        for n, groesse, vor, nach in ((1, 40, 240, 120), (2, 31, 280, 100), (3, 26, 220, 80),
                                      (4, 23, 180, 60)))
    rand = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="BFBFBF"/>'
                   for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
    land = "en-US" if sprache == "en" else "de-DE"
    return (
        f'{_KOPF}<w:styles xmlns:w="{_W}"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts '
        'w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei" w:cs="Arial"/>'
        f'<w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="{land}"/></w:rPr></w:rPrDefault>'
        '<w:pPrDefault><w:pPr><w:spacing w:after="140" w:line="276" w:lineRule="auto"/></w:pPr>'
        '</w:pPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" '
        'w:styleId="Standard"><w:name w:val="Normal"/><w:qFormat/></w:style>'
        f'{titel}' + _word_stil("Liste", "List Paragraph", '<w:spacing w:after="50"/>')
        + _word_stil("Zitat", "Quote", '<w:pBdr><w:left w:val="single" w:sz="18" w:space="10" '
                     'w:color="CCCCCC"/></w:pBdr><w:ind w:left="284"/>',
                     '<w:color w:val="595959"/>')
        + _word_stil("Code", "Code", '<w:keepLines/><w:shd w:val="clear" w:color="auto" '
                     'w:fill="F3F3F3"/><w:spacing w:before="60" w:after="160" w:line="240" '
                     'w:lineRule="auto"/>', '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" '
                     'w:cs="Consolas"/><w:sz w:val="18"/>')
        + _word_stil("Tabellentext", "Tabellentext",
                     '<w:spacing w:before="40" w:after="40" w:line="240" w:lineRule="auto"/>',
                     '<w:sz w:val="20"/>')
        + '<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:rPr>'
        '<w:color w:val="0B57B0"/><w:u w:val="single"/></w:rPr></w:style>'
        '<w:style w:type="table" w:styleId="Tabelle"><w:name w:val="Table Grid"/><w:tblPr>'
        f'<w:tblBorders>{rand}</w:tblBorders><w:tblCellMar><w:left w:w="100" w:type="dxa"/>'
        '<w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style></w:styles>')


def _word_listen(anfaenge: list[int]) -> str:
    """Nummerierung: Jede nummerierte Liste ist eine eigene, damit sie von vorn zaehlt."""
    def ebenen(nummern: bool) -> str:
        return "".join(
            f'<w:lvl w:ilvl="{n}"><w:start w:val="1"/><w:numFmt w:val='
            f'"{"decimal" if nummern else "bullet"}"/><w:lvlText w:val='
            f'"{f"%{n + 1}." if nummern else "•"}"/><w:lvlJc w:val="left"/><w:pPr><w:ind '
            f'w:left="{500 + 400 * n}" w:hanging="360"/></w:pPr></w:lvl>' for n in range(6))
    listen = "".join(
        f'<w:num w:numId="{nr}"><w:abstractNumId w:val="1"/>' + "".join(
            f'<w:lvlOverride w:ilvl="{n}"><w:startOverride w:val="{start}"/></w:lvlOverride>'
            for n in range(6)) + "</w:num>" for nr, start in enumerate(anfaenge, 2))
    return (f'{_KOPF}<w:numbering xmlns:w="{_W}"><w:abstractNum w:abstractNumId="0">'
            f'<w:multiLevelType w:val="hybridMultilevel"/>{ebenen(False)}</w:abstractNum>'
            '<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>'
            f'{ebenen(True)}</w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="0"/>'
            f"</w:num>{listen}</w:numbering>")


def word_aus(text: str, titel: str = "", *, sprache: str = "de",
             jetzt: datetime | None = None) -> bytes:
    """Macht aus Markdown ein Word-Dokument (.docx). *titel*: wenn der Text keinen hat."""
    bloecke = zerlegen(text)
    if not bloecke:
        raise OfficeFehler("Ohne Text gibt es keine Word-Datei.",
                           "There is no text for a Word file.")
    links: list[str] = []
    koerper: list[str] = []
    anfaenge: list[int] = []
    #: Ebene -> laufende nummerierte Liste (Kennung, letzte Nummer).
    offen: dict[int, tuple[int, int]] = {}
    for block in bloecke:
        if block.art != "punkt" and not (block.art == "code" and block.tiefe):
            offen.clear()
        inhalt = _word_laeufe(block.laeufe, links)
        if block.art == "titel":
            koerper.append(_word_absatz(inhalt, f"Titel{block.tiefe}"))
        elif block.art == "punkt":
            offen = {e: k for e, k in offen.items() if e <= block.tiefe}
            if block.marke[0].isdigit():
                zahl = int(block.marke.rstrip(".")[:9])
                kennung, letzte = offen.get(block.tiefe, (0, zahl - 1))
                if not kennung or zahl != letzte + 1:  # Word zaehlt selbst, "7." nach "2." nicht.
                    anfaenge.append(zahl)
                    kennung = len(anfaenge) + 1
                offen[block.tiefe] = kennung, zahl
            else:
                kennung = 1
                offen.pop(block.tiefe, None)
            art = (f'<w:numPr><w:ilvl w:val="{block.tiefe}"/><w:numId w:val="{kennung}"/>'
                   "</w:numPr>")
            if block.marke in "☐☑":
                inhalt = _word_laeufe([Lauf(block.marke + " ")], links) + inhalt
                art = f'<w:ind w:left="{500 + 400 * block.tiefe}" w:hanging="360"/>'
            koerper.append(_word_absatz(inhalt, "Liste", art))
        elif block.art == "code":
            koerper.append(_word_absatz(_word_laeufe([Lauf(block.text)], links), "Code"))
        elif block.art == "zitat":
            koerper.append(_word_absatz(inhalt, "Zitat"))
        elif block.art == "linie":
            koerper.append(_word_absatz("", "", '<w:pBdr><w:bottom w:val="single" w:sz="6" '
                                                'w:space="1" w:color="BFBFBF"/></w:pBdr>'))
        elif block.art == "tabelle":
            koerper.append(_word_tabelle(block, links))
        else:
            koerper.append(_word_absatz(inhalt))
    verweise = "".join(f'<Relationship Id="link{nr}" Type="{_R}/hyperlink" Target={quoteattr(ziel)}'
                       ' TargetMode="External"/>' for nr, ziel in enumerate(links))
    return _archiv(_rahmen({
        "word/document.xml": (
            f'{_KOPF}<w:document xmlns:w="{_W}" xmlns:r="{_R}"><w:body>{"".join(koerper)}'
            '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar ' + " ".join(
                f'w:{s}="{_WORD_RAND}"' for s in ("top", "right", "bottom", "left"))
            + ' w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
            "</w:body></w:document>"),
        "word/styles.xml": _word_vorlagen(sprache),
        "word/numbering.xml": _word_listen(anfaenge),
        "word/_rels/document.xml.rels": (
            f'{_KOPF}<Relationships xmlns="{_P}/relationships"><Relationship Id="rId1" '
            f'Type="{_R}/styles" Target="styles.xml"/><Relationship Id="rId2" '
            f'Type="{_R}/numbering" Target="numbering.xml"/>{verweise}</Relationships>'),
    }, "word/document.xml", "Document" if sprache == "en" else "Dokument",
        erster_titel(bloecke) or titel, jetzt))


# -- Tabellen -------------------------------------------------------------------------------------

#: Diese Funktionen rechnen nur mit der Tabelle selbst. Alles andere bleibt Text.
_FUNKTIONEN = frozenset((
    "SUM", "AVERAGE", "MIN", "MAX", "COUNT", "COUNTA", "COUNTIF", "SUMIF", "AVERAGEIF", "IF",
    "IFERROR", "AND", "OR", "NOT", "ROUND", "ROUNDUP", "ROUNDDOWN", "ABS", "INT", "MOD", "POWER",
    "SQRT", "MEDIAN", "PRODUCT", "SUMPRODUCT", "CONCATENATE", "LEFT", "RIGHT", "MID", "LEN",
    "TRIM", "UPPER", "LOWER", "DATE", "YEAR", "MONTH", "DAY", "TODAY"))
_DEUTSCH = {"SUMME": "SUM", "MITTELWERT": "AVERAGE", "ANZAHL": "COUNT", "ANZAHL2": "COUNTA",
            "WENN": "IF", "RUNDEN": "ROUND", "ZÄHLENWENN": "COUNTIF", "SUMMEWENN": "SUMIF",
            "PRODUKT": "PRODUCT", "HEUTE": "TODAY", "UND": "AND", "ODER": "OR", "NICHT": "NOT",
            "WURZEL": "SQRT", "POTENZ": "POWER", "REST": "MOD", "GANZZAHL": "INT"}
_TEIL = re.compile(r"\s*(?:(\"[^\"]{0,200}\")|([A-Za-zÄÖÜäöü][A-Za-zÄÖÜäöü0-9.]*)\s*(?=\()|"
                   r"(\$?[A-Za-z]{1,3}\$?[1-9]\d{0,6})|(\d+(?:\.\d+)?)|(<=|>=|<>|[-+*/^()<>=:,%&])|"
                   r"(TRUE|FALSE|WAHR|FALSCH))", re.IGNORECASE)
#: So faengt an, was eine Tabelle als Befehl verstehen kann.
_BEFEHL = re.compile(r"[=+\-@\t\r]")
_ZAHL_DE = re.compile(r"[-+]?(?:\d{1,3}(?:\.\d{3})+|\d+),\d+|[-+]?\d{1,3}(?:\.\d{3}){2,}")
_ZAHL_EN = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?")
_MIT_ZEICHEN = re.compile(r"([€$£])?\s?([-+]?[\d.,]{1,25})\s?(€|EUR|\$|£|%)?")


class _Formel:
    """Prueft eine Formel und schreibt sie so, wie sie in der Datei stehen muss (englisch).

    Eine Formel mit Fehler darf nicht in die Datei: Excel meldet sie dann als beschaedigt.
    """

    def __init__(self, text: str) -> None:
        self.teile: list[tuple[int, str]] = []
        roh = text.strip()
        if not roh.startswith("=") or len(roh) > 500:
            raise ValueError
        # Deutsche Schreibweise: Komma in der Zahl, Semikolon zwischen den Angaben.
        # 20.4.1: Text in Anfuehrungszeichen bleibt ("1,5 kg; klein").
        stuecke = re.split(r'("[^"]*")', roh[1:].rstrip())
        nackt = '""'.join(stuecke[::2])
        aussen = re.sub(r"\(.*\)", "", nackt, flags=re.DOTALL)
        if ";" in nackt or re.search(r"\d,\d", aussen):
            stuecke[::2] = [re.sub(r"(?<=\d),(?=\d)", ".", s).replace(";", ",")
                            for s in stuecke[::2]]
        roh = "".join(stuecke)
        stelle = 0
        while stelle < len(roh):
            teil = _TEIL.match(roh, stelle)
            if not teil or not teil.lastindex:
                raise ValueError
            self.teile.append((teil.lastindex, teil[teil.lastindex]))
            stelle = teil.end()
        self.nr = self.tief = 0
        self.text = self._ausdruck()
        if self.nr != len(self.teile):
            raise ValueError

    def _da(self, *zeichen: str) -> str:
        if self.nr < len(self.teile) and self.teile[self.nr][1] in zeichen:
            self.nr += 1
            return self.teile[self.nr - 1][1]
        return ""

    def _ausdruck(self) -> str:
        self.tief += 1
        if self.tief > 20:
            raise ValueError
        fertig = self._wert()
        while zeichen := self._da("+", "-", "*", "/", "^", "&", "=", "<", ">", "<=", ">=", "<>"):
            fertig += zeichen + self._wert()
        self.tief -= 1
        return fertig

    def _wert(self) -> str:
        vorzeichen = self._da("-", "+")
        if self.nr >= len(self.teile):
            raise ValueError
        art, wort = self.teile[self.nr]
        self.nr += 1
        if wort == "(":
            fertig = "(" + self._ausdruck() + ")"
            if not self._da(")"):
                raise ValueError
        elif art == 2:
            name = _DEUTSCH.get(wort.upper(), wort.upper())
            if name not in _FUNKTIONEN:
                raise ValueError
            self.nr += 1  # die Klammer, sonst waere es kein Name einer Funktion
            angaben: list[str] = []
            while not self._da(")"):
                if angaben and not self._da(","):
                    raise ValueError
                angaben.append(self._ausdruck())
            if not angaben and name != "TODAY":
                raise ValueError
            fertig = f"{name}({','.join(angaben)})"
        elif art == 3:
            fertig = wort.upper()
            if self._da(":"):
                if self.nr >= len(self.teile) or self.teile[self.nr][0] != 3:
                    raise ValueError
                fertig += ":" + self.teile[self.nr][1].upper()
                self.nr += 1
        elif art in (1, 4):
            fertig = wort
        elif art == 6:
            fertig = {"WAHR": "TRUE", "FALSCH": "FALSE"}.get(wort.upper(), wort.upper())
        else:
            raise ValueError
        return vorzeichen + fertig + ("%" if self._da("%") else "")


def formel(text: str) -> str:
    """Die Formel ohne "=", wenn sie nur mit der Tabelle rechnet. Sonst leer."""
    try:
        return _Formel(text).text
    except ValueError:
        return ""


_BEREICH = re.compile(r"(SUM|AVERAGE|MIN|MAX|COUNT)\((\$?[A-Z]+\$?\d+):(\$?[A-Z]+\$?\d+)\)")


def _ergebnis(rechnung: str, werte: dict[str, float], offen: dict[str, str]) -> float | None:
    """Rechnet die einfachen Formeln gleich aus: Summe, Mittelwert, Malnehmen und so weiter.

    Eine Vorschau (etwa auf dem Handy) rechnet nicht selbst und zeigte sonst leere Zellen. Zeigt
    die Formel auf eine andere, die noch nicht fertig ist (*offen*), geht es spaeter noch einmal.
    """
    from aquaticy.calc import calculate

    def wert(ort: str) -> float | None:
        if ort in offen:
            raise ValueError
        return werte.get(ort)

    def bereich(treffer: re.Match[str]) -> str:
        a, b = _ort(treffer[2]), _ort(treffer[3])
        if (abs(a[0] - b[0]) + 1) * (abs(a[1] - b[1]) + 1) > 50_000:
            raise ValueError
        zahlen = [w for zeile in range(min(a[1], b[1]), max(a[1], b[1]) + 1)
                  for spalte in range(min(a[0], b[0]), max(a[0], b[0]) + 1)
                  if (w := wert(f"{_spalte(spalte)}{zeile}")) is not None]
        art = treffer[1]
        if art in ("SUM", "COUNT"):
            return repr(float(sum(zahlen) if art == "SUM" else len(zahlen)))
        if not zahlen:
            raise ValueError
        return repr(float({"MIN": min(zahlen), "MAX": max(zahlen)}.get(
            art, sum(zahlen) / len(zahlen))))
    try:
        text = _BEREICH.sub(bereich, rechnung)
        text = re.sub(r"\$?[A-Z]{1,3}\$?\d+",
                      lambda t: repr(float(wert(t[0].replace("$", "")) or 0.0)), text)
        if not re.fullmatch(r"[-+*/().\de]+", text):
            return None
        return float(calculate(text))
    except (ValueError, ArithmeticError, TypeError):
        return None


def zelle_sicher(text: str) -> str:
    """Fuer CSV: Was eine Tabelle als Befehl versteht, bekommt ein ' davor und bleibt Text."""
    roh = text.lstrip()
    if (not roh or not _BEFEHL.match(roh) or _ZAHL_DE.fullmatch(roh.strip())
            or _ZAHL_EN.fullmatch(roh.strip()) or formel(roh)
            or (roh[0] in "+-" and not re.search(r"[(|!=@]", roh))):
        return text
    return "'" + text


#: Zahlen, die sich nur auf eine Art lesen lassen: "1,5" und "1.250,00" sind deutsch, "1.5",
#: "0.125" und "1,250.00" englisch. "1.250" und "1,250" sagen fuer sich allein nichts.
_NUR_DE = re.compile(r"[-+]?(?:\d+,(?!\d{3}$)\d+|0,\d+|\d{1,3}(?:\.\d{3})+,\d+|"
                     r"\d{1,3}(?:\.\d{3}){2,})")
_NUR_EN = re.compile(r"[-+]?(?:\d+\.(?!\d{3}$)\d+|0\.\d+|\d{1,3}(?:,\d{3})+\.\d+|"
                     r"\d{1,3}(?:,\d{3}){2,})")


def _mit_komma(reihen: list[list[str]]) -> bool:
    """Trennt das Komma hier die Nachkommastellen? Entscheiden die Zahlen nichts, dann ja.

    20.4.1: Vorher galt "0.125" als 125 und "$1,234" neben "$5.00" als 1,234.
    """
    alle = [z.strip(" €$£%EUR") for r in reihen[:2000] for z in r]
    return any(map(_NUR_DE.fullmatch, alle)) or not any(map(_NUR_EN.fullmatch, alle))


def _zahl(text: str, komma: bool) -> str | None:
    """Die Zahl in der Schreibweise der Datei -- oder None. *komma*: "1,5" ist anderthalb."""
    roh = text.strip()
    if len(roh) > 25 or re.match(r"[-+]?0\d", roh):  # "01234" ist eine Postleitzahl.
        return None
    if komma and _ZAHL_DE.fullmatch(roh):
        roh = roh.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[-+]?\d+(?:\.\d+)?", roh):
        if komma and re.fullmatch(r"[-+]?[1-9]\d{0,2}\.\d{3}", roh):  # nie "0.125"
            roh = roh.replace(".", "")
    elif not komma and _ZAHL_EN.fullmatch(roh):
        roh = roh.replace(",", "")
    else:
        return None
    return roh.lstrip("+") if len(re.sub(r"\D", "", roh)) <= 15 else None


def _betrag(text: str, komma: bool) -> tuple[str, int] | None:
    """Zahl und Vorlage, auch mit Zeichen dahinter: "89,90 €", "$5.00" oder "19 %"."""
    treffer = _MIT_ZEICHEN.fullmatch(text.strip())
    if not treffer or (treffer[1] and treffer[3]):
        return None
    zahl = _zahl(treffer[2], komma)
    if zahl is None:
        return None
    zeichen = treffer[1] or treffer[3] or ""
    if zeichen == "%":
        return repr(round(float(zahl) / 100, 12)), 6
    return zahl, {"": 0, "€": 3, "EUR": 3, "$": 4, "£": 5}[zeichen]


def reihen_aus(text: str) -> list[tuple[str, list[list[str]]]]:
    """Liest Tabellen aus CSV, TSV, Markdown oder JSON. Returns: Name und Reihen je Blatt."""
    return _tabellen(text)[0]


def _tabellen(text: str) -> tuple[list[tuple[str, list[list[str]]]], bool]:
    """Wie :func:`reihen_aus`, dazu: Ist die erste Reihe sicher eine Kopfzeile?"""
    text = text.strip("\n\ufeff")
    if text.lstrip()[:1] in ("[", "{"):
        try:
            wert = json.loads(text)
            felder = isinstance(wert, dict) or (isinstance(wert, list) and all(
                isinstance(r, dict) for r in wert))
            return _aus_json(wert), felder
        except (ValueError, RecursionError):
            pass
    blaetter: list[tuple[str, list[list[str]]]] = []
    name = ""
    for block in zerlegen(text):
        if block.art == "titel":
            name = klartext(block.laeufe)
        elif block.art == "tabelle":
            blaetter.append((name, [[klartext(z) for z in r] for r in block.zeilen]))
            name = ""
    if blaetter:
        return blaetter, True
    kopf = "\n".join(text.split("\n")[:20])
    trenner = max("\t;,", key=lambda z: (kopf.count(z) if z != "," else kopf.count(z) * 0.6))
    if text.lower().startswith("sep=") and len(text) > 4:
        trenner, _, text = text[4], *text.partition("\n")[1:]
    csv.field_size_limit(10_000_000)
    reihen = [r for r in csv.reader(io.StringIO(text), delimiter=trenner) if any(map(str.strip, r))]
    return [("", reihen)] if reihen else [], False


def _hat_kopf(reihen: list[list[str]], komma: bool) -> bool:
    """Steht in der ersten Reihe, was die Spalten bedeuten -- oder schon ein Eintrag?

    20.4.1: Aus "10", "20", "=SUMME(A1:A2)" wurde 20: Die erste Zahl galt als Ueberschrift, und
    Excel zaehlt Text nicht mit. Jahre ("Name;2025;2026") bleiben eine Kopfzeile.
    """
    erste = [z.strip() for z in reihen[0]]
    zahlen = {nr: zahl[0] for nr, z in enumerate(erste) if (zahl := _betrag(z, komma))}
    if not zahlen or len(reihen) < 2:
        return True
    if len(zahlen) == sum(map(bool, erste)) or any(
            "." in z or not z.lstrip("-").isdigit() for z in zahlen.values()):
        return False
    # "Miete;650" und unten "=SUMME(B1:B9)": Wer die Zeile 1 mitzaehlt, meint sie als Eintrag.
    gezaehlt = {_ort(o)[0] for reihe in reihen[1:] for z in reihe if z.lstrip()[:1] == "="
                for o in re.findall(r"\b\$?([A-Z]{1,3}\$?1)\b", formel(z.strip()))}
    return not any(nr in gezaehlt and not 1900 <= int(z) <= 2100 for nr, z in zahlen.items())


def _aus_json(wert: Any) -> list[tuple[str, list[list[str]]]]:
    def wort(w: Any) -> str:
        if w is None:
            return ""
        if isinstance(w, bool):
            return "ja" if w else "nein"
        if isinstance(w, float) and math.isfinite(w):
            # In JSON trennt der Punkt immer die Nachkommastellen: 1.234 ist nicht 1234.
            return format(Decimal(repr(w)), "f").replace(".", ",")
        return w if isinstance(w, str) else json.dumps(w, ensure_ascii=False)
    if isinstance(wert, dict):
        if wert and all(isinstance(w, list) for w in wert.values()):
            return [(str(k), b[1]) for k, w in wert.items() for b in _aus_json(w)]
        wert = [wert]
    if not isinstance(wert, list) or not wert:
        return []
    if all(isinstance(r, dict) for r in wert):
        kopf = list(dict.fromkeys(k for r in wert for k in r))
        return [("", [kopf, *([wort(r.get(k)) for k in kopf] for r in wert)])]
    return [("", [[wort(w) for w in r] if isinstance(r, list) else [wort(r)] for r in wert])]


def _spalte(nr: int) -> str:
    name = ""
    nr += 1
    while nr:
        nr, rest = divmod(nr - 1, 26)
        name = chr(65 + rest) + name
    return name


def _ort(name: str) -> tuple[int, int]:
    """ "$C$12" -> (2, 12): Spalte ab 0, Zeile ab 1."""
    treffer = re.fullmatch(r"([A-Z]+)(\d+)", name.replace("$", ""))
    buchstaben, ziffern = treffer.groups() if treffer else ("A", "1")
    nr = 0
    for b in buchstaben:
        nr = nr * 26 + ord(b) - 64
    return nr - 1, int(ziffern)


def _werte(reihen: list[list[str]], spalten: int, komma: bool,
           ab: int = 2) -> dict[str, float]:
    """Der Wert jeder Zelle: Zahlen, dann Formeln (auch solche, die auf Formeln zeigen)."""
    werte: dict[str, float] = {}
    offen: dict[str, str] = {}
    for nr, reihe in enumerate(reihen, 1):
        for s, roh in enumerate(reihe[:spalten]):
            text, ort = roh.strip(), f"{_spalte(s)}{nr}"
            rechnung = formel(text) if text[:1] == "=" else ""
            if rechnung:
                offen[ort] = rechnung
            elif nr >= ab and (zahl := _betrag(text, komma)):
                werte[ort] = float(zahl[0])
    # Formeln, die aufeinander zeigen, brauchen mehrere Durchgaenge.
    for _ in range(20 if len(offen) <= 2000 else 0):
        neu = {ort: wert for ort, rechnung in offen.items()
               if (wert := _ergebnis(rechnung, werte, offen)) is not None}
        if not neu:
            break
        werte |= neu
        offen = {ort: r for ort, r in offen.items() if ort not in neu}
    return werte


def _blatt(reihen: list[list[str]], hat_kopf: bool = False) -> str:
    """Ein Blatt. *hat_kopf*: Die erste Reihe ist sicher die Kopfzeile, sonst sagen es Zahlen."""
    spalten = min(MAX_SPALTEN, max(len(r) for r in reihen))
    komma = _mit_komma(reihen)
    ab = 2 if hat_kopf or _hat_kopf(reihen, komma) else 1  # Hier beginnen die Eintraege.
    breiten = [8.0] * spalten
    zeilen = []
    werte = _werte(reihen[:MAX_REIHEN], spalten, komma, ab)
    for nr, reihe in enumerate(reihen[:MAX_REIHEN], 1):
        zellen = []
        for s, roh in enumerate(reihe[:spalten]):
            text = _UNGUELTIG.sub("", roh)[:MAX_ZELLE]
            if not text:
                continue
            breiten[s] = max(breiten[s], min(60.0, max(map(len, text.split("\n"))) * 1.1 + 2))
            ort, stil = f"{_spalte(s)}{nr}", ' s="1"' if nr < ab else ""
            zahl = _betrag(text, komma) if nr >= ab else None
            rechnung = formel(text) if text.lstrip()[:1] == "=" else ""
            if zahl is not None:
                stil = f' s="{zahl[1]}"' if zahl[1] else ""
                zellen.append(f'<c r="{ort}"{stil}><v>{zahl[0]}</v></c>')
            elif rechnung:
                # Rechnet die Spalte darueber mit Euro, steht auch die Summe in Euro da.
                oben = _betrag(reihen[nr - 2][s], komma) if nr > ab and s < len(
                    reihen[nr - 2]) else None
                stil = stil or (f' s="{oben[1]}"' if oben and oben[1] else "")
                fertig = werte.get(ort)
                wert = f"<v>{fertig:.15g}</v>" if fertig is not None else ""
                zellen.append(f'<c r="{ort}"{stil}><f>{escape(rechnung)}</f>{wert}</c>')
            else:
                if "\n" in text and not stil:
                    stil = ' s="2"'
                zellen.append(f'<c r="{ort}"{stil} t="inlineStr"><is><t xml:space="preserve">'
                              f"{escape(text)}</t></is></c>")
        zeilen.append(f'<row r="{nr}">{"".join(zellen)}</row>')
    weiten = "".join(f'<col min="{n}" max="{n}" width="{b:.1f}" customWidth="1"/>'
                     for n, b in enumerate(breiten, 1))
    fest = ('<sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
            'activePane="bottomLeft" state="frozen"/></sheetView>' if len(reihen) >= ab == 2 else
            '<sheetView workbookViewId="0"/>')
    return (f'{_KOPF}<worksheet xmlns="{_S}"><sheetViews>{fest}</sheetViews><cols>{weiten}</cols>'
            f"<sheetData>{''.join(zeilen)}</sheetData></worksheet>")


def _blattname(name: str, nr: int, vergeben: set[str]) -> str:
    sauber = " ".join(re.sub(r"[\\/*?:\[\]']", " ", _UNGUELTIG.sub("", name)).split())[:28]
    frei = sauber or f"Tabelle {nr}"
    zahl = 2
    while frei.lower() in vergeben:
        frei, zahl = f"{(sauber or 'Tabelle')[:25]} {zahl}", zahl + 1
    vergeben.add(frei.lower())
    return frei


def excel_aus(text: str, titel: str = "", *, jetzt: datetime | None = None) -> bytes:
    """Macht aus CSV, Markdown-Tabellen oder JSON eine Excel-Datei (.xlsx), ein Blatt je Tabelle."""
    blaetter, hat_kopf = _tabellen(text)
    blaetter = blaetter[:50]
    if not blaetter:
        raise OfficeFehler("Für eine Excel-Datei brauche ich eine Tabelle: CSV, eine "
                           "Markdown-Tabelle oder eine JSON-Liste.",
                           "For an Excel file I need a table: CSV, a Markdown table or a JSON "
                           "list.")
    vergeben: set[str] = set()
    namen = [_blattname(name, nr, vergeben) for nr, (name, _) in enumerate(blaetter, 1)]
    verweise = "".join(f'<Relationship Id="rId{n}" Type="{_R}/worksheet" '
                       f'Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(namen) + 1))
    liste = "".join(f'<sheet name={quoteattr(name)} sheetId="{n}" r:id="rId{n}"/>'
                    for n, name in enumerate(namen, 1))
    return _archiv(_rahmen({
        "xl/workbook.xml": (f'{_KOPF}<workbook xmlns="{_S}" xmlns:r="{_R}"><sheets>{liste}</sheets>'
                            '<calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>'),
        "xl/_rels/workbook.xml.rels": (
            f'{_KOPF}<Relationships xmlns="{_P}/relationships">{verweise}<Relationship '
            f'Id="rId{len(namen) + 1}" Type="{_R}/styles" Target="tabelle-styles.xml"/>'
            "</Relationships>"),
        "xl/tabelle-styles.xml": (
            f'{_KOPF}<styleSheet xmlns="{_S}"><numFmts count="4"><numFmt numFmtId="164" '
            'formatCode="#,##0.00\\ &quot;€&quot;"/><numFmt numFmtId="165" '
            'formatCode="&quot;$&quot;#,##0.00"/><numFmt numFmtId="166" '
            'formatCode="&quot;£&quot;#,##0.00"/><numFmt numFmtId="167" formatCode="0.##%"/>'
            '</numFmts><fonts count="2"><font><sz val="11"/><name '
            'val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill '
            'patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor '
            'rgb="FFEDEDED"/></patternFill></fill></fills><borders count="1"><border><left/>'
            '<right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf '
            'numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="7">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" '
            'fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/><xf '
            'numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">'
            '<alignment vertical="top" wrapText="1"/></xf>' + "".join(
                f'<xf numFmtId="{n}" fontId="0" fillId="0" borderId="0" xfId="0" '
                'applyNumberFormat="1"/>' for n in (164, 165, 166, 167))
            + "</cellXfs></styleSheet>"),
        **{f"xl/worksheets/sheet{n}.xml": _blatt(reihen, hat_kopf)
           for n, (_, reihen) in enumerate(blaetter, 1)},
    }, "xl/workbook.xml", "Tabelle", titel, jetzt))

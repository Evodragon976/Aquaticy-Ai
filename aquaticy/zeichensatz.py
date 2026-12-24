"""Fremde Bytes als Text lesen: der Zeichensatz einer Webseite, einer Mail oder eines Feeds.

Seit 20.2.4. Viele aeltere Seiten nennen ihren Zeichensatz nur in der Seite selbst (``<meta
charset>`` oder ``<?xml encoding>``), nicht in der Kopfzeile. Vorher las Aquaticy sie als UTF-8,
und aus "München" wurde "M?nchen". Reihenfolge wie im Browser: Marke am Anfang (BOM), Kopfzeile,
Angabe in der Seite. Fehlt alles, entscheidet der Inhalt.

Sicherheit: nur Alphabete aus der Liste unten. Python kennt unter dem Namen eines Zeichensatzes
auch ganz andere Umwandlungen. "punycode" wird mit der Laenge quadratisch langsam -- eine einzige
fremde Mail hielt damit den Server minutenlang an.
"""

from __future__ import annotations

import codecs
import re

#: Name in Python -> womit gelesen wird. Browser lesen Latin-1 immer als Windows-1252.
_ALPHABETE = {
    "ascii": "cp1252", "iso8859-1": "cp1252", "iso8859-9": "cp1254", "iso8859-11": "cp874",
    "tis-620": "cp874", "gb2312": "gb18030", "gbk": "gb18030", "euc_kr": "cp949",
    "shift_jis": "cp932",
    **{name: name for name in (
        "utf-7", "utf-8", "utf-16", "utf-16-le", "utf-16-be", "cp437", "cp850", "cp852", "cp866",
        "cp874", "cp932", "cp949", "cp1250", "cp1251", "cp1252", "cp1253", "cp1254", "cp1255",
        "cp1256", "cp1257", "cp1258", "koi8-r", "koi8-u", "mac-roman", "gb18030", "big5",
        "big5hkscs", "euc_jp", "iso2022_jp", "iso8859-2", "iso8859-3", "iso8859-4", "iso8859-5",
        "iso8859-6", "iso8859-7", "iso8859-8", "iso8859-10", "iso8859-13", "iso8859-14",
        "iso8859-15", "iso8859-16")},
}
_IN_KOPFZEILE = re.compile(r"charset\s*=\s*[\"']?\s*([A-Za-z0-9._:-]{2,40})", re.IGNORECASE)
_IN_XML = re.compile(rb"\s{0,64}<\?xml\s[^>]{0,200}?encoding\s*=\s*[\"']([A-Za-z0-9._:-]{2,40})")
_IN_HTML = re.compile(rb"<meta\s[^>]{0,300}?charset\s*=\s*[\"']?\s*([A-Za-z0-9._:-]{2,40})",
                      re.IGNORECASE)
#: So weit vorn darf die Angabe stehen (Browser: 1024 Bytes).
_ANFANG = 4096


def alphabet(name: str) -> str:
    """Womit ein Text mit diesem Zeichensatz gelesen wird -- "" fuer alles Unbekannte."""
    try:
        return _ALPHABETE.get(codecs.lookup(name).name, "")
    except (LookupError, ValueError):
        return ""


def _angabe(daten: bytes, art: str) -> str:
    if daten.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    if daten.startswith(codecs.BOM_UTF8):
        return "utf-8"
    treffer = _IN_KOPFZEILE.search(art)
    if treffer and (gefunden := alphabet(treffer[1])):
        return gefunden
    if "text/plain" in art.lower():
        return ""  # In Klartext ist "<meta charset=...>" ein Beispiel, keine Angabe.
    vorn = daten[:_ANFANG]
    stelle = _IN_XML.match(vorn) or _IN_HTML.search(vorn)
    gefunden = alphabet(stelle[1].decode("ascii")) if stelle else ""
    # Laesst sich die Angabe "utf-16" lesen, ist der Text keines (so auch im Browser).
    return "utf-8" if gefunden.startswith("utf-16") else gefunden


def lesen(daten: bytes, art: str = "") -> str:
    """Der Text von *daten*. *art* ist die Kopfzeile ``Content-Type``, wenn es eine gibt."""
    angabe = _angabe(daten, art or "")
    if angabe not in ("", "utf-8"):
        return daten.decode(angabe, "replace").removeprefix("\ufeff")
    text = daten.decode("utf-8", "replace").removeprefix("\ufeff")
    # Ein paar kaputte Stellen machen aus UTF-8 noch kein altes Windows-Alphabet: Sonst stuende
    # wegen eines einzigen Bytes ueberall "Ã¼" statt "ü".
    kaputt = text.count("\ufffd")
    if kaputt and 2 * kaputt >= len(re.sub(r"[\x00-\x7f\ufffd]+", "", text)):
        return daten.decode("cp1252", "replace")
    return text


__all__ = ["alphabet", "lesen"]

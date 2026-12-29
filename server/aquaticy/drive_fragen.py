"""Was der Nutzer von seinem Drive will, und welche Datei er meint (20.4.0).

"Was liegt in meinem Drive?", "Fasse den Mietvertrag aus Drive zusammen", "Speichere das in Drive":
Solche klaren Auftraege gehen ohne Sprachmodell und mit jedem Modell gleich. Alles andere machen
Sprachmodelle mit den Werkzeugen (tools.py). Was hier unklar bleibt, wird gefragt, nie geraten.
"""

from __future__ import annotations

import re
import time
from typing import NamedTuple

from aquaticy.anhang import _KLEIN, _ZEIGER
from aquaticy.drive import Eintrag, Liste
from aquaticy.standard import falten

ZEIGEN = 20

# -- Ist Aquaticy Drive gemeint? ------------------------------------------------------------------

#: Andere Laufwerke und Fahrten: "Google Drive", "OneDrive", "hard drive", "a drive to Rome".
_ANDERES = re.compile(
    r"\b(?:google|g|one|i\s?cloud|next\s?cloud|proton|hard|disk|flash|thumb|usb|pen|ssd|hdd|nvme|"
    r"external|externe\w*|test|hyper|warp|type|tape|family|sunday|wheel|sex|left|right[-\s]hand)"
    r"[\s-]*drives?\b"
    r"|\bdrive(?:-(?:in|by|thru|through)|\s+(?:thru|through|time|safely|home|me|us|you|a|an|the|"
    r"to\s+(?!(?:den|dem|chat)\b)))\b|\bdrive(?:way|shaft|train|r|rs|n)\b"
    r"|\b(?:i|you|we|they|he|she|can|can't|will|would|must|should|let's|cannot|people|to\s+learn|"
    r"how\s+to|want\s+to|need\s+to|have\s+to|going\s+to|able\s+to|like\s+to|safe\s+to)\s+drive\b"
    r"|\b(?:gang|getriebe|automatik\w*|gangschaltung|schalthebel|gear\w*|transmission|"
    r"car\s+in|auto\s+in)\b", re.IGNORECASE)
_WORT = r"(?:aquaticy[\s-]*)?drive\b"
_EIGEN = r"(?:mein(?:e[mnrs]?)?|unser(?:e[mnrs]?)?|my|our)"
_SEIN = rf"(?:{_EIGEN}\s+(?:(?:eigene[mnrs]?|own)\s+)?)"
_KLAR = re.compile(rf"\baquaticy[\s-]*drive\b|\b{_SEIN}{_WORT}"
                   r"(?!\s+(?:to|from|home|back|was|took|along|through|here|there)\b)",
                   re.IGNORECASE)
_ORT = re.compile(r"\b(?:im|ins|in|aus|auf|aufs|vom|von|laut|from|on|onto|into|inside|to)\s+"
                  r"(?:(?:dem|das|den|the)\s+)?drive\b", re.IGNORECASE)
_WAS_LIEGT = re.compile(r"^(?:what(?:['’]?s|\s+is|\s+do\s+i\s+have)|show\s+me|list|search)\b.*"
                        r"\b(?:in|on|from)\s+(?:my|our)\s+drive\b", re.IGNORECASE)
_VERBINDEN = re.compile(
    r"\b(?:verbind\w*|verbunden|verkn(?:ü|ue)pf\w*|koppel\w*|anbind\w*|einbind\w*|connect\w*|"
    r"disconnect\w*|link|trenn\w*)\b", re.IGNORECASE)
_DATEIWORT = re.compile(
    r"\b(?:datei\w*|dokument\w*|ordner\w*|pdfs?|speicher\w*|hochlad\w*|hochgeladen|ablege\w*|"
    r"files?|folders?|documents?|save\w*|upload\w*|store)\b", re.IGNORECASE)


def gemeint(text: str, verbunden: bool = True) -> bool:
    """Geht es um Aquaticy Drive? Ist keins verbunden, muss die Frage deutlicher sein."""
    roh = " ".join(str(text or "").split())
    if not 4 < len(roh) <= 1500 or not re.search(r"\bdrive\b", roh, re.IGNORECASE):
        return False
    if re.search(r"\baquaticy[\s-]*drive\b", roh, re.IGNORECASE):
        return True
    if _ANDERES.search(roh):
        return False
    if _KLAR.search(roh):
        # "My drive is full" meint ohne Verbindung eher die Festplatte, "a car in my drive" die
        # Einfahrt. "What is in my drive?" meint Dateien.
        return bool(verbunden or not re.search(r"\b(?:my|our)\s+drive\b", roh, re.IGNORECASE)
                    or _DATEIWORT.search(roh) or _WAS_LIEGT.search(roh))
    if _VERBINDEN.search(roh) and len(roh) < 120:
        return True
    return bool(_ORT.search(roh) and (verbunden or _DATEIWORT.search(roh)))


# -- Was ist zu tun? ------------------------------------------------------------------------------

#: So viele Woerter sucht Aquaticy hoechstens in den Namen: Ein Drive hat bis zu 5000 Dateien.
MAX_WORTE = 30


class Auftrag(NamedTuple):
    """*art*: hilfe, trennen, verboten, platz, speichern, holen, liste oder lesen."""

    art: str
    worte: tuple[str, ...] = ()  # Woerter, die im Namen der Datei stehen koennten
    typ: str = ""  # "pdf", "bild" ... wenn nur solche Dateien gemeint sind
    zeit: str = ""  # "neu" (die letzte), "alt" (die aelteste), "heute" oder "gestern"
    alle: bool = False
    text: str = ""  # der Auftrag, gefaltet
    zeigt: bool = False  # speichern: Gemeint ist, was schon da ist ("Speichere das in Drive").
    wie: str = ""  # der Auftrag, wie er da stand


_HILFE = re.compile(
    r"\bwie\s+(?:kann|muss|soll|verbind|verkn|koppel|richte|nutz|benutz|funktionier|geht|mach|"
    r"bekomm)\w*\b.*\b(?:drive)\b.*(?:verbind|verkn|koppel|einricht|\ban\b|\bein\b|nutz|geht|"
    r"funktionier|zugreif|zugriff|\?|$)"
    r"|^(?:bitte\s+)?(?:verbinde?n?|verkn(?:ue)pfe?n?|kopple?|koppeln|connect|link)\b"
    r"|\bdrive\s+(?:verbinden|verknuepfen|koppeln|einrichten|anschliessen)\b"
    r"|\bwas\s+(?:ist|kann|macht)\s+(?:das\s+|dieses\s+)?(?:aquaticy\s+)?drive\b"
    r"|\bwhat\s+(?:is|does|can)\s+(?:aquaticy\s+)?drive\b"
    r"|\bhow\s+(?:do|can|to|does)\b.*\b(?:connect|link|use|set\s*up|work)\w*\b"
    r"|\b(?:kannst|hast|can|do)\s+(?:du|you)\b.*"
    r"\b(?:zugreifen|zugriff|access|verbunden|connect\w*)\b"
    r"|\b(?:ist|is)\s+(?:\w+\s+)?(?:aquaticy\s+)?drive\s+(?:\w+\s+)?(?:verbunden|connected)\b")
_TRENNEN = re.compile(r"^(?:bitte\s+)?(?:trenne?n?|disconnect|unlink)\b|\bdrive\s+trennen\b"
                      r"|\bverbindung\b.*\b(?:trenn|loesch|beend)\w*")
_VERBOTEN = re.compile(
    r"\b(?:loesch(?:e|en|st|t)?|entfern(?:e|en|st)?|umbenennen|benenne?n?\b.*\bum|leeren?|"
    r"teilen?|freigeben|delete|remove|erase|rename|share|empty)\b")
_PLATZ = re.compile(
    r"\bwie\s*viel\w*\s+(?:freie\w*\s+)?(?:platz|speicher\w*|gb|mb|gigabyte\w*|megabyte\w*)\b"
    r"|\bwie\s+voll\b|\bspeicherplatz\b|\bplatz\s+(?:ist|habe?|gibt|frei)\b"
    r"|\bhow\s+(?:much\s+(?:free\s+)?(?:space|storage|room)|full)\b"
    r"|\b(?:ist|is)\s+(?:mein|das|my|the)\s+(?:aquaticy\s+)?drive\s+(?:\w+\s+)?(?:voll|full|leer|"
    r"empty)\b")
#: "Speichere das in meinem Drive": Bei speichern passt auch der Dativ, sonst nur "in mein Drive".
_SICHERN = re.compile(r"\b(?:ab|zwischen)?(?:speichere?n?|speicherst|sichere?n?|sicherst|ablegen|"
                      r"hinterlege?n?|archiviere?n?|save|store|back\s?up|upload|hochladen)\b")
_BRINGEN = re.compile(
    r"\b(?:lege?n?|legst|packe?n?|packst|tue?n?|stecke?n?|schiebe?n?|verschiebe?n?|kopiere?n?|"
    r"lade?n?|laedst|stelle?n?|schreibe?n?|exportiere?n?|schicke?n?|sende?n?|bringe?n?|"
    r"uebertrage?n?|put|copy|move|export|send|add|write|drop)\b")
_HIN = re.compile(
    r"\b(?:ins|aufs|in\s+(?:mein|das|unser)|auf\s+(?:mein|das|unser)|in|(?:in)?to|onto|nach|zu)\s+"
    r"(?:(?:my|the|our)\s+)?(?:eigenes\s+)?(?:aquaticy[\s-]*)?drive\b")
_DORT = re.compile(rf"\b(?:im|in|on|auf)\s+(?:dem\s+|the\s+|{_EIGEN}\s+)?"
                   r"(?:aquaticy[\s-]*)?drive\b")
_HER = re.compile(rf"\b(?:aus|vom|von|from|out\s+of)\s+(?:dem\s+|the\s+|{_EIGEN}\s+)?"
                  r"(?:aquaticy[\s-]*)?drive\b")
_NEIN = re.compile(r"\b(?:nicht|nichts|nie|kein\w*|not|never|\w+n['’]t|dont|without)\b")
_ERSTELLEN = re.compile(
    r"\b(?:schreibe?n?|erstelle?n?|mache?n?|verfasse?n?|formuliere?n?|entwirf|erzeuge?n?|baue?n?|"
    r"programmiere?n?|uebersetze?n?|berechne?n?|recherchiere?n?|fasse?|suche?n?|wandle|"
    r"konvertiere?|"
    r"write|create|make|draft|generate|build|code|translate|summari[sz]e|research|convert|turn)\b")
_HOLEN = re.compile(
    r"\b(?:hole?n?|holst|bringe?n?|bringst|gib|geben|gibst|schicke?n?|schickst|sende?n?|lade?n?|"
    r"laedst|herunterladen|runterladen|download|get|give|send|fetch|grab|bring|pull)\b")
_IN_DEN_CHAT = re.compile(r"\bin\s+(?:den|unseren|diesen|the|this|our)\s+chat\b|\bhier\s*her\b"
                          r"|\bhier\s+rein\b|\bherunterladen\b|\brunterladen\b|\bdownload\b")
_NUR_LESEN = re.compile(
    r"\b(?:zusammen\w*|inhalt\w*|text|wortlaut|steht|erklaer\w*|uebersetz\w*|kurzfassung|"
    r"stichpunkt\w*|summar\w*|content\w*|explain\w*|translat\w*|says?|wie|was|wer|wen|wem|wann|wo|"
    r"warum|wieso|welche\w*|how|what|who|when|where|why|which|antwort\w*|tipps?)\b")
_SUCHEN = re.compile(
    r"\b(?:suche?n?|finde?n?|findest|such|search|find|look\s+for|hab(?:e)?\s+ich|haben\s+wir|"
    r"gibt\s+es|gibts|liegt|liegen|do\s+i\s+have|is\s+there|are\s+there|where\s+is|wo\s+ist|"
    r"wo\s+sind|wie\s*viele|how\s+many|liste|auflisten|list|welche\w*|which)\b")
_ALLE = re.compile(r"\b(?:alle[mnrs]?|beide[mnrs]?|saemtliche\w*|all|both|every)\b")
_NEU = re.compile(r"\b(?:neu(?:e)?ste\w*|letzte[mnrs]?|zuletzt|aktuellste\w*|juengste\w*|latest|"
                  r"newest|last|most\s+recent)\b")
_ALT = re.compile(r"\b(?:aelteste\w*|oldest)\b")

#: Welche Dateien "die PDFs" oder "meine Bilder" meint: Endungen oder die Art aus Drive.
_TYPEN: dict[str, tuple[str, frozenset[str]]] = {
    "pdf": (r"pdfs?", frozenset({"pdf"})),
    "word": (r"word|worddateien?|worddokumente?|docx?", frozenset({"doc", "docx", "odt", "rtf"})),
    "tabelle": (r"excel|exceldateien?|exceltabellen?|tabellen?|xlsx?|csvs?|spreadsheets?|sheets?",
                frozenset({"xls", "xlsx", "xlsm", "ods", "csv", "tsv"})),
    "folien": (r"powerpoints?|praesentation(?:en)?|folien|presentations?|slides?",
               frozenset({"ppt", "pptx", "odp"})),
    "bild": (r"bild(?:er|ern)?|fotos?|photos?|pictures?|images?|screenshots?", frozenset({"bild"})),
    "video": (r"videos?|filme?n?|movies?|clips?", frozenset({"video"})),
    "audio": (r"musik|lieder|songs?|audios?|audiodateien?|mp3s?|music|aufnahmen?|recordings?",
              frozenset({"audio"})),
    "python": (r"python|pythondateien?|pythonskripte?", frozenset({"py"})),
    "dokument": (r"dokumente?n?|documents?|docs", frozenset({"dokument"})),
}
_EGAL = _KLEIN | _ZEIGER | frozenset({
    "drive", "aquaticy", "ordner", "ordnern", "folder", "folders", "datei", "dateien", "speichere",
    "speicher", "speichern", "gespeichert", "ablegen", "abgelegt", "fasse", "fass", "zusammen",
    "zusammenfassen", "zusammenfassung", "zeig", "zeige", "zeigen", "lies", "lese", "lesen", "vor",
    "vorlesen", "oeffne", "oeffnen", "hol", "hole", "holen", "gib", "gibst", "geben", "schick",
    "schicke", "sende", "bring", "bringe", "lad", "lade", "laden", "hoch", "hochgeladen",
    "hochladen", "herunter", "herunterladen", "runter", "runterladen", "chat", "suche", "suchen",
    "such", "nach", "finde", "finden", "findest", "liegt", "liegen", "liste", "auf", "auflisten",
    "alle", "allen", "alles", "beide", "beiden", "neueste", "neuesten", "neuester", "neuestes",
    "neuste", "neusten", "letzte", "letzten", "letztes", "letzter", "zuletzt", "aktuellste",
    "aelteste", "aeltesten", "heute", "gestern", "ganz", "ganze", "ganzen", "bisher", "schon",
    "sage", "sagt", "sagen", "laut", "meinen", "meines", "unser", "unsere", "unseren", "unserem",
    "kurz", "genau", "einmal", "gerade", "jetzt", "eben", "vorhin", "dann", "danach",
    "anschliessend",
    "wird", "wurde", "wuerde", "wuerdest", "koenntest", "moechte", "brauche", "wissen",
    "erklaere", "erklaeren", "uebersetze", "uebersetzen", "analysiere", "pruefe", "check", "checke",
    "hier", "her", "rein", "davon", "habe", "hab", "haben", "hast", "vom", "beim", "ins",
    "summarize", "summarise", "summary", "explain", "translate", "save", "store", "upload", "put",
    "get", "give", "send", "fetch", "download", "search", "look", "list", "newest", "latest",
    "last", "oldest", "all", "both", "today", "yesterday", "from", "into", "onto", "with", "in",
    "have", "has", "any", "some", "our", "its", "their", "file", "please", "want", "need",
    "would", "like", "could", "should", "called", "named", "name", "namens", "heisst", "heissen",
    "titel", "stehen",
    "steht", "drin", "drinnen", "existiert", "mehr", "weniger", "etwas", "irgendwas", "irgendeine",
    "irgendwelche", "at", "by", "be", "been", "was", "will", "if", "then", "now", "just", "also"})


def _ohne_drive(text: str) -> str:
    """"Fasse den Mietvertrag aus meinem Drive zusammen" -> "Fasse den Mietvertrag zusammen"."""
    ohne = re.sub(
        r"\s*\b(?:(?:im|ins|in|aus|auf|aufs|vom|von|laut|from|on|onto|into|inside|out\s+of|to|nach)"
        rf"\s+)?(?:(?:dem|das|den|the)\s+)?{_SEIN}?(?:aquaticy[\s-]*)?\bdrive\b", " ", text,
        flags=re.IGNORECASE)
    ohne = re.sub(r"\s+([.,;:!?])", r"\1", " ".join(ohne.split()))
    return re.sub(r"^[\s,;:.!?-]+", "", ohne).strip()


def _namensteile(name: str) -> list[str]:
    """"MietvertragBerlin_2024.pdf" -> ["mietvertrag", "berlin", "2024"]."""
    stamm = name.rpartition(".")[0] or name
    stamm = re.sub(r"(?<=[a-zäöüß])(?=[A-ZÄÖÜ])|(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ",
                   stamm)
    return re.findall(r"[^\W_]+", falten(stamm))


def _typ_in(worte: list[str]) -> str:
    for typ, (muster, _) in _TYPEN.items():
        if any(re.fullmatch(muster, w) for w in worte):
            return typ
    return ""


def _von_typ(datei: Eintrag, typ: str) -> bool:
    passt = _TYPEN[typ][1] if typ in _TYPEN else frozenset()
    return not typ or datei.art in passt or datei.name.rpartition(".")[2].lower() in passt


def erkennen(text: str, verbunden: bool = True) -> Auftrag | None:
    """Was soll mit Drive geschehen? None: Es geht nicht um Aquaticy Drive.

    *text*: nur die eigenen Worte, ohne angehaengte Dateien.
    """
    if not gemeint(text, verbunden):
        return None
    t = falten(text)
    if _TRENNEN.search(t):
        return Auftrag("trennen", text=t)
    if _HILFE.search(t) and not _SICHERN.search(t):
        return Auftrag("hilfe", text=t)
    if _PLATZ.search(t):
        return Auftrag("platz", text=t)
    from aquaticy.dateien import gewuenscht

    # "Mach aus dem Vertrag in Drive eine PDF": Die PDF ist das Ziel und nicht der Name.
    wunsch = gewuenscht(text)
    if wunsch is not None and wunsch.rest and not wunsch.name:  # "main.py" ist oft die Quelle
        t = falten(wunsch.rest)
    sichern = ((_SICHERN.search(t) and (_HIN.search(t) or _DORT.search(t)))
               or (_BRINGEN.search(t) and _HIN.search(t))) and not _HER.search(t)
    if sichern and _NEIN.search(t):
        return None  # "Speichere das nicht in Drive"
    if sichern:
        davor = " ".join(_ohne_drive(t).split())
        neu = _ERSTELLEN.search(re.sub(r"\bschreibe?n?\s+(?:das|es|sie|ihn)\b", "", davor))
        return Auftrag("speichern", text=t, zeigt=not neu)
    ohne = _ohne_drive(t)
    alle_worte = re.findall(r"[^\W_]+", ohne)
    typ = _typ_in(alle_worte)
    worte = tuple(dict.fromkeys(
        w for w in alle_worte if w not in _EGAL and (len(w) > 1 or w.isdigit())))[:MAX_WORTE]
    zeit = ("neu" if _NEU.search(t) else "alt" if _ALT.search(t) else "heute"
            if re.search(r"\b(?:heute|today)\b", t) else "gestern"
            if re.search(r"\b(?:gestern|yesterday)\b", t) else "")
    mehr = {"typ": typ, "zeit": zeit, "alle": bool(_ALLE.search(t)), "text": t, "wie": text}
    if _VERBOTEN.search(t):
        return Auftrag("verboten", worte, **mehr)  # type: ignore[arg-type]
    if _HOLEN.search(t) and (_HER.search(t) or _IN_DEN_CHAT.search(t)) \
            and not _NUR_LESEN.search(ohne):
        return Auftrag("holen", worte, **mehr)  # type: ignore[arg-type]
    ohne_typ = [w for w in worte if not _typ_in([w])]
    zusammen = re.search(r"\b(?:fasse?|zusammen\w*|summar\w*|lies|lese|vorlesen|oeffnen?|read|open|"
                         r"erklaer\w*|uebersetz\w*|explain|translate)\b", t)
    if not zusammen and (not ohne_typ or _SUCHEN.search(ohne)):
        return Auftrag("liste", worte, **mehr)  # type: ignore[arg-type]
    return Auftrag("lesen", worte, **mehr)  # type: ignore[arg-type]


def suchauftrag(text: str) -> Auftrag:
    """Ein paar Suchwoerter statt eines ganzen Satzes: "PDF Rechnung Mai"."""
    t = falten(text)
    alle = re.findall(r"[^\W_]+", _ohne_drive(t))
    worte = tuple(dict.fromkeys(
        w for w in alle if w not in _EGAL and (len(w) > 1 or w.isdigit())))[:MAX_WORTE]
    zeit = "neu" if _NEU.search(t) else "alt" if _ALT.search(t) else ""
    return Auftrag("liste", worte, _typ_in(alle), zeit, bool(_ALLE.search(t)), t)


def typ_von(text: str) -> str:
    """"Leg die PDF in mein Drive" -> "pdf"."""
    return _typ_in(re.findall(r"[^\W_]+", falten(_ohne_drive(text))))


def passt_zum_typ(name: str, typ: str) -> bool:
    return _von_typ(Eintrag("", name, 0, "", "", 0, True), typ)


def sagt_datei(text: str) -> bool:
    return bool(re.search(r"\b(?:datei\w*|files?|dokument\w*|documents?)\b", falten(text)))


def will_ins_netz(text: str) -> bool:
    """"... und such im Internet, ob das ueblich ist": Dann darf das Modell auch suchen."""
    return bool(re.search(
        r"\b(?:internet|online|websuche|google|googl\w*|recherch\w*|wikipedia|"
        r"(?:im|ins|on\s+the|in\s+the)\s+(?:netz|web|internet))\b", falten(text)))


def umwandeln(text: str, datei: str) -> bool:
    """Soll aus der Datei eine andere werden ("als PDF"), oder sieht ihr Name nur so aus?"""
    from aquaticy.dateien import gewuenscht

    return (gewuenscht(_ohne_drive(text)) or gewuenscht(ohne_drive(text, datei))) is not None


#: "Schreib eine Kündigung und speichere sie in Drive": der hintere Teil.
#: "..., und speichere sie in Drive" -- nicht "das Speichern". Der Blick zurueck am Anfang haelt es
#: schnell: Sonst rechnete eine Nachricht aus lauter Kommas mehrere Sekunden.
_ZIEL = re.compile(
    r"(?<![\s,;.])[\s,;.]*"
    r"(?:\b(?:und|and|then|dann|danach|anschließend|anschliessend)\b[\s,;.]*)*"
    r"(?<!\bdas\s)(?<!\bdem\s)(?<!\bzum\s)(?<!\bbeim\s)(?<!\bvom\s)"
    r"\b(?:ab|zwischen)?(?:speicher\w*|sicher\w*|leg\w*|pack\w*|lad\w*|tu\w*|kopier\w*|schieb\w*|"
    r"save|store|upload|put|copy|move)\b[^.!?\n]*?\bdrive\b[^.!?\n]*", re.IGNORECASE)


def ohne_ziel(text: str) -> str:
    """"Schreib eine Kündigung und speichere sie in Drive." -> "Schreib eine Kündigung."."""
    ohne = " ".join(_ZIEL.sub("", text).split())
    return ohne or _ohne_drive(text) or text


def ohne_drive(text: str, datei: str = "") -> str:
    """Der Auftrag, wie er mit einer angehaengten Datei hiesse. So verstehen ihn Standard und Max.

    Args:
        datei: Ihr Name, wenn es nur ums Umwandeln geht: "Mach aus dem Mietvertrag in Drive eine
            PDF" heisst dann "Mach aus dem Datei eine PDF".
    """
    ohne = _ohne_drive(text) or text
    if datei:
        ohne = re.sub(re.escape(datei), "Datei", ohne, flags=re.IGNORECASE)
        teile = _namensteile(datei)
        ohne = re.sub(r"[^\W_][\w.-]*", lambda w: "Datei" if _passt(
            falten(w[0]), teile) >= 3 and falten(w[0]) not in _EGAL else w[0], ohne)
        ohne = re.sub(r"\bDatei(?:[\s,]+(?:(?:vom|von|aus|im|in|für|of|from|for)\s+)?"
                      r"(?:(?:dem|der|die|das|the)\s+)?Datei)+\b", "Datei", ohne)
    return ohne


def nur_der_name(auftrag: Auftrag, datei: Eintrag) -> bool:
    """Sagt die Frage nichts ueber den Inhalt? "Was steht in der Rechnung vom Juni?" """
    teile = _namensteile(datei.name)
    return all(_typ_in([w]) or _passt(w, teile) >= 3 for w in auftrag.worte)


# -- Welche Datei? --------------------------------------------------------------------------------

def _passt(wort: str, teile: list[str]) -> int:
    """6: genau dieses Wort, 4: der Anfang ("Rechnungen"), 3: ein Teil, 2: nur derselbe Stamm."""
    if wort in teile:
        return 6
    if len(wort) < 3 or wort.isdigit():
        return 0
    if any(len(t) >= 4 and (t.startswith(wort) or wort.startswith(t)) for t in teile):
        return 4
    if len(wort) >= 4 and any(wort in t or (len(t) >= 4 and t in wort) for t in teile):
        return 3
    stamm = wort[:max(4, len(wort) - 2)]
    return 2 if len(wort) >= 5 and any(t.startswith(stamm) for t in teile) else 0


def _punkte(auftrag: Auftrag, datei: Eintrag) -> tuple[int, int]:
    """Wie viele der Worte passen, und wie gut."""
    if len(datei.name) > 4 and falten(datei.name) in auftrag.text:
        return 99, 99  # der ganze Name, mit Endung
    teile, ort = _namensteile(datei.name), re.findall(r"[^\W_]+", falten(datei.ort))
    einzeln = []
    for wort in auftrag.worte:
        punkte = _passt(wort, teile) or min(2, _passt(wort, ort))
        if punkte:
            einzeln.append(punkte)
    genau = {t for t in teile if not t.isdigit()} <= set(auftrag.worte) and any(
        p == 6 for p in einzeln)
    return len(einzeln), sum(einzeln) + 4 * genau - (1 if genau and any(
        t.isdigit() for t in teile) else 0)


def _am(datei: Eintrag, wann: str) -> bool:
    if wann not in ("heute", "gestern"):
        return True
    tag = time.localtime(time.time() - (86_400 if wann == "gestern" else 0))
    return time.localtime(datei.hoch)[:3] == tag[:3]


def finden(auftrag: Auftrag, liste: Liste) -> list[Eintrag]:
    """Die Dateien, die am besten passen, die neueste zuerst. Mehrere: Es ist nicht eindeutig."""
    alle = [d for d in liste.dateien if _am(d, auftrag.zeit)]
    vom_typ = [d for d in alle if _von_typ(d, auftrag.typ)]
    ohne_typ = tuple(w for w in auftrag.worte if not _typ_in([w]))
    if not ohne_typ and vom_typ and auftrag.typ:
        treffer = vom_typ
    elif not auftrag.worte:
        treffer = alle
    else:
        bewertet = [(d, _punkte(auftrag, d)) for d in alle]
        if auftrag.typ:  # "das PDF vom Mietvertrag": erst unter den PDFs, sonst ueberall
            nur = [(d, p) for d, p in bewertet if p[0] and _von_typ(d, auftrag.typ)]
            bewertet = nur or bewertet
        bewertet = [(d, p) for d, p in bewertet if p[0]]
        if not bewertet:
            return []
        meiste = max(p[0] for _, p in bewertet)
        bewertet = [(d, p) for d, p in bewertet if p[0] == meiste]
        beste = max(p[1] for _, p in bewertet)
        treffer = [d for d, p in bewertet if p[1] >= beste - (0 if meiste == 99 else 3)]
    if auftrag.zeit in ("neu", "alt") and treffer and not auftrag.alle:
        return [treffer[0 if auftrag.zeit == "neu" else -1]]
    return treffer


def sicher(auftrag: Auftrag, datei: Eintrag) -> bool:
    """Heisst die Datei wirklich so? "Miete" fuer "Mietvertrag.pdf" ist nur aehnlich."""
    return not auftrag.worte or bool(auftrag.zeit) or max(
        (_passt(w, _namensteile(datei.name)) for w in auftrag.worte), default=0) >= 3 or \
        _punkte(auftrag, datei)[1] >= 6


def nur_namen(auftrag: Auftrag, liste: Liste) -> bool:
    """Beantworten die Namen allein die Frage? "Welche Rechnungen sind noch offen?" nicht."""
    teile = [_namensteile(d.name) + re.findall(r"[^\W_]+", falten(d.ort)) for d in liste.dateien]
    return all(_typ_in([w]) or any(_passt(w, t) for t in teile) for w in auftrag.worte)


def ordner_fuer(text: str, liste: Liste) -> tuple[str, str, str]:
    """"in Drive im Ordner Wohnung" -> (Kennung, Weg, ""). Fehlt er: ("", "", sein Name)."""
    treffer = re.search(r"\b(?:ordner|folder|unter|verzeichnis)\s+[„“\"'»]?"
                        r"([^\W_][\w &.+-]{0,60})", text, re.IGNORECASE)
    if not treffer:
        return "", "", ""
    gesucht = [w for w in re.findall(r"[^\W_]+", falten(treffer[1])) if w not in (
        "in", "im", "ab", "von", "drive", "meinem", "mein", "aquaticy", "speichern", "ablegen",
        "bitte", "und", "as", "als")]
    for anzahl in range(len(gesucht), 0, -1):
        for kennung, weg in liste.ordner.items():
            if re.findall(r"[^\W_]+", falten(weg.rpartition(" / ")[2])) == gesucht[:anzahl]:
                return kennung, weg, ""
    return "", "", (treffer[1].split() or [""])[0]


# -- Texte ----------------------------------------------------------------------------------------

def groesse(zahl: int, englisch: bool = False) -> str:
    for teiler, einheit in ((1_000_000_000, "GB"), (1_000_000, "MB"), (1000, "KB")):
        if zahl >= teiler:
            wert = f"{zahl / teiler:.1f}".removesuffix(".0")
            return f"{wert if englisch else wert.replace('.', ',')} {einheit}"
    return f"{zahl} Byte" + ("s" if englisch and zahl != 1 else "")


def tag(zeit: int, englisch: bool = False) -> str:
    if not zeit:
        return ""
    t = time.localtime(zeit)
    return f"{t.tm_year}-{t.tm_mon:02d}-{t.tm_mday:02d}" if englisch else \
        f"{t.tm_mday}.{t.tm_mon}.{t.tm_year}"


def zeile(d: Eintrag, englisch: bool = False) -> str:
    """Eine Datei als Listenpunkt."""
    ort = (f"folder {d.ort}" if englisch else f"Ordner {d.ort}") if d.ort else ""
    rest = ", ".join(t for t in (ort, groesse(d.groesse, englisch), tag(d.hoch, englisch)) if t)
    return f"- **{d.name}** ({rest})"


def auswahl(dateien: list[Eintrag], englisch: bool = False) -> dict[str, Eintrag]:
    """Antworten fuer die Frage "Welche Datei meinst du?". Jede kommt nur einmal vor."""
    antworten: dict[str, Eintrag] = {}
    for d in dateien:
        text = f"{d.name} ({', '.join(t for t in (d.ort, tag(d.hoch, englisch)) if t)})"
        while text in antworten:
            text += " *"
        antworten[text] = d
    return antworten


def uebersicht(auftrag: Auftrag, liste: Liste, treffer: list[Eintrag], englisch: bool) -> str:
    """Die Antwort auf "Was liegt in meinem Drive?" und "Habe ich dort einen Mietvertrag?"."""
    if not liste.dateien:
        return "Your Drive is empty." if englisch else "Dein Drive ist leer."
    gefragt = bool(auftrag.worte or auftrag.typ or auftrag.zeit in ("heute", "gestern"))
    if gefragt and not treffer:
        return nichts(auftrag, liste, englisch)
    anzahl = len(treffer)
    if englisch:
        kopf = (f"I found {anzahl} matching file{'s' * (anzahl != 1)} in your Drive:" if gefragt
                else f"There {'is 1 file' if anzahl == 1 else f'are {anzahl} files'} in your Drive"
                     + (f". The {ZEIGEN} newest:" if anzahl > ZEIGEN else ":"))
    else:
        viele = "eine Datei" if anzahl == 1 else f"{anzahl} Dateien"
        kopf = (f"Dazu {'passt' if anzahl == 1 else 'passen'} in deinem Drive {viele}:" if gefragt
                else f"In deinem Drive {'liegt' if anzahl == 1 else 'liegen'} {viele}"
                     + (f". Die {ZEIGEN} neuesten:" if anzahl > ZEIGEN else ":"))
    zeilen = [zeile(d, englisch) for d in treffer[:ZEIGEN]]
    schluss = ""
    if anzahl > ZEIGEN and gefragt:
        schluss = (f"\n\n… and {anzahl - ZEIGEN} more." if englisch
                   else f"\n\n… und {anzahl - ZEIGEN} weitere.")
    beispiel = next((d.name for d in treffer if d.art == "dokument"), "")
    if beispiel:
        schluss += (f"\n\nTry: “Summarize {beispiel} from my Drive.”" if englisch else
                    f"\n\nFrag zum Beispiel: „Fasse {beispiel} aus meinem Drive zusammen.“")
    return f"{kopf}\n\n" + "\n".join(zeilen) + schluss


def nichts(auftrag: Auftrag, liste: Liste, englisch: bool) -> str:
    """Es gibt keine passende Datei. Dazu die neuesten, damit man den Namen sieht."""
    worte = " ".join(w for w in re.findall(r"[^\W_]+", auftrag.wie) if falten(w) in auftrag.worte)
    worte = worte or " ".join(auftrag.worte)
    if not liste.dateien:
        return "Your Drive is empty." if englisch else "Dein Drive ist leer."
    kopf = ((f"I can't find a file for “{worte}” in your Drive." if worte else
             "I can't find a matching file in your Drive.") if englisch else
            (f"Zu „{worte}“ finde ich in deinem Drive keine Datei." if worte else
             "In deinem Drive finde ich keine passende Datei."))
    kopf += (" I only search the names of files and folders. The newest are:" if englisch else
             " Ich suche nur in den Namen von Dateien und Ordnern. Die neuesten sind:")
    return f"{kopf}\n\n" + "\n".join(zeile(d, englisch) for d in liste.dateien[:5])


def platz(liste: Liste, englisch: bool) -> str:
    belegt, grenze = groesse(liste.belegt, englisch), groesse(liste.grenze, englisch)
    prozent = round(100 * liste.belegt / liste.grenze) if liste.grenze else 0
    anzahl = len(liste.dateien)
    return (f"Your Drive uses {belegt} of {grenze} ({prozent} %), with {anzahl} files."
            if englisch else f"In deinem Drive sind {belegt} von {grenze} belegt ({prozent} %), "
                             f"mit {anzahl} {'Datei' if anzahl == 1 else 'Dateien'}.")


def hilfe(verbunden: bool, wo: tuple[str, str], englisch: bool) -> str:
    """"Wie verbinde ich Drive?" -- *wo*: Dort steht die Karte in dieser Ausgabe."""
    if englisch:
        if verbunden:
            return ("Your Aquaticy Drive is connected. Try: “What is in my Drive?”, “Summarize the "
                    "lease from my Drive” or “Save this to my Drive”. I can't delete, change or "
                    f"share anything there. You disconnect it {wo[1]}.")
        return ("Aquaticy Drive is a place for your files on the web. I can read them and save new "
                "ones once you connect it:\n\n1. In Drive, open “Einstellungen” and choose “App "
                f"verbinden”. Copy the key.\n2. Paste it here {wo[1]}.")
    if verbunden:
        return ("Dein Aquaticy Drive ist verbunden. Frag zum Beispiel: „Was liegt in meinem "
                "Drive?“, „Fasse den Mietvertrag aus meinem Drive zusammen“ oder „Speichere das in "
                "Drive“. Löschen, ändern und teilen kann ich dort nichts. Trennen kannst du es "
                f"{wo[0]}.")
    return ("Aquaticy Drive ist ein Ort für deine Dateien im Netz. Ich kann sie lesen und neue "
            "dort speichern, sobald du es verbindest:\n\n1. Öffne in Drive die „Einstellungen“ und "
            f"dort „App verbinden“. Kopier den Schlüssel.\n2. Füg ihn hier ein: {wo[0]}.")


def falscher_ort(wo: tuple[str, str], englisch: bool) -> str:
    """Der Schluessel stand im Chat (keyvault.ohne_drive_schluessel hat ihn entfernt)."""
    if englisch:
        return ("That was a key for your Aquaticy Drive. I removed it from your message and saved "
                f"it nowhere. Paste it {wo[1]} instead. Then your Drive is connected.")
    return ("Das war ein Schlüssel für dein Aquaticy Drive. Ich habe ihn aus deiner Nachricht "
            f"entfernt und nirgends gespeichert. Füg ihn stattdessen {wo[0]} ein. Dann ist dein "
            "Drive verbunden.")


def getrennt(wo: tuple[str, str], englisch: bool) -> str:
    """Drive ist gemeint, aber nicht verbunden."""
    return ("I can't look there yet: Your Aquaticy Drive isn't connected. " if englisch else
            "Da kann ich noch nicht nachsehen: Dein Aquaticy Drive ist nicht verbunden. ") + (
        f"In Drive, open “Einstellungen” and choose “App verbinden”. Then paste the key {wo[1]}."
        if englisch else "Öffne in Drive „Einstellungen“ und „App verbinden“. Füg den Schlüssel "
                         f"dann hier ein: {wo[0]}.")


def verboten(englisch: bool) -> str:
    return ("I can't delete, rename or share anything in your Drive. My key doesn't allow it, so "
            "nothing can get lost. You do that in Drive itself." if englisch else
            "In deinem Drive kann ich nichts löschen, umbenennen oder teilen. Mein Schlüssel "
            "erlaubt das nicht, damit nie etwas verloren geht. Das machst du in Drive selbst.")

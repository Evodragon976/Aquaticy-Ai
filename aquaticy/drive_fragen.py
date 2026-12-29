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

#: "(Translate the lease from my Drive) to German", "(copy it from my Drive) to the chat"
_INS = (r"(?:(?:the|this|our)\s+)?chat|(?:plain\s+|simple\s+|easy\s+)?(?:english|german|french|"
        r"spanish|italian|turkish|polish|russian|ukrainian|dutch|portuguese|arabic|chinese|"
        r"japanese)|(?:an?\s+)?(?:pdf|word|excel|csv|json|markdown|text)")
#: Andere Laufwerke und Fahrten: "Google Drive", "OneDrive", "hard drive", "a drive to Rome".
_ANDERES = re.compile(
    r"\b(?:google|g|one|i\s?cloud|next\s?cloud|proton|hard|disk|flash|thumb|usb|pen|ssd|hdd|nvme|"
    r"external|externe\w*|test|hyper|warp|type|tape|family|sunday|wheel|sex|left|"
    r"right[-\s]hand)[\s-]*drives?\b|\bdrive(?:-(?:in|by|thru|through)|\s+(?:thru|through|time|"
    r"safely|home|me|us|you|a|an|the|"
    rf"to\s+(?!(?:den|dem|{_INS})\b)))\b|\bdrive(?:way|shaft|train|r|rs|n)\b"
    r"|\b(?:i|you|we|they|he|she|can|can't|will|would|must|should|let's|cannot|people|to\s+learn|"
    r"how\s+to|want\s+to|need\s+to|have\s+to|going\s+to|able\s+to|like\s+to|safe\s+to)\s+drive\b"
    r"|\b(?:gang|getriebe|automatik\w*|gangschaltung|schalthebel|gear\w*|transmission|"
    r"car\s+in|auto\s+in)\b", re.IGNORECASE)
_WORT = r"(?:aquaticy[\s-]*)?drive\b"
_EIGEN = r"(?:mein(?:e[mnrs]?)?|unser(?:e[mnrs]?)?|my|our)"
_SEIN = rf"(?:{_EIGEN}\s+(?:(?:eigene[mnrs]?|own)\s+)?)"
_KLAR = re.compile(rf"\baquaticy[\s-]*drive\b|\b{_SEIN}{_WORT}"
                   rf"(?!\s+(?:to(?!\s+(?:{_INS})\b)|from|home|back|was|took|along|through|here|"
                   rf"there)\b)",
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
    """*art*: hilfe, ueber, trennen, verboten, aendern, platz, speichern, nichts, holen, ordner,
    angaben, liste oder lesen."""

    art: str
    worte: tuple[str, ...] = ()  # Woerter, die im Namen der Datei stehen koennten
    typ: str = ""  # "pdf", "bild" ... wenn nur solche Dateien gemeint sind
    zeit: str = ""  # "neu" (die letzte), "alt", "heute", "gestern" oder "tage:7"
    alle: bool = False
    text: str = ""  # der Auftrag, gefaltet
    zeigt: bool = False  # speichern: Gemeint ist, was schon da ist ("Speichere das in Drive").
    wie: str = ""  # der Auftrag, wie er da stand
    anzahl: int = 0  # "die letzten drei"
    nach: str = ""  # "gross" oder "klein": nach der Groesse
    janein: bool = False  # "Ist mein Zeugnis in Drive?"
    danach: bool = False  # "... und speichere das in Drive"


_HILFE = re.compile(
    r"\bwie\s+(?:kann|muss|soll|verbind|verkn|koppel|richte|nutz|benutz|funktionier|geht|mach|"
    r"bekomm|speicher|lade?)\w*\b(?!.*\blaut\b).*"
    r"\b(?:drive)\b.*(?:verbind|verkn|koppel|einricht|\ban\b|\bein\b|nutz|geht|"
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
    r"teilen?|freigeben|delete|remove|erase|rename|share|empty)\b"
    # 20.4.1: "Mach einen Link für X in Drive" -- auch das ist Teilen.
    r"|\b(?:einen?|den|nen|a|the)\s+(?:\w+\s+)?(?:(?:freigabe|download|teilen)[- ]?)?links?\b"
    r"(?!\s+(?:im|in\s+der|in\s+dem|aus)\b)")
#: Etwas in einer Datei aendern: Das geht nicht, denn neue Dateien ersetzen nie eine alte.
_AENDERN = re.compile(
    r"\b(?:fuege?|ergaenze?|haenge?|trage?|schreibe?)\b.*\b(?:in|zu[rm]?|an)\b.*\b(?:hinzu|ein|an|"
    r"rein|dazu)\b|\b(?:aendere?|bearbeite?n?|ueberschreibe?n?|korrigiere?|ersetze?|streiche?|"
    r"aktualisiere?|edit|change|update|overwrite|append|replace)\b|\badd\b.*\bto\b")
_VERSCHIEBEN = re.compile(r"\b(?:verschiebe?n?|verschiebst|schiebe?|move|umziehen)\b")
#: Fragen nach Drive selbst, nicht nach einer Datei.
_UEBER = re.compile(
    r"\bdrive\s+(?:(?:denn|eigentlich|auch|so|sehr|ganz|gerade|heute|really|very|so)\s+)*(?:sicher|"
    r"privat|verschluesselt|geschuetzt|langsam|kostenlos|gratis|kaputt|offline|down|weg|safe|"
    r"secure|private|encrypted|slow|free|broken)\b|\bist\s+(?:mein\s+|"
    r"das\s+)?(?:aquaticy\s+)?drive\s+(?:so\s+|sehr\s+)?langsam\b|\bwer\s+(?:kann|sieht|hat|darf|"
    r"alles)\b.*\bdrive\b|\bwho\s+(?:can|has|sees)\b.*\bdrive\b|\bwas\s+kostet\b.*\bdrive\b|"
    r"\bdrive\s+ist\s+(?:\w+\s+)?(?:langsam|kaputt|down|weg)\b")
#: So faengt eine Frage an. "Wann habe ich das in Drive hochgeladen?" will nichts speichern.
_FRAGT = re.compile(
    r"^(?:(?:und|and|ok|okay|sag\s+mir|weisst\s+du|tell\s+me)[\s,]+)*(?:wann|when|wo|where|wie|how|"
    r"was|what|welche\w*|which|wer|who|warum|why|hab(?:e)?\s+ich|haben\s+wir|hast\s+du|did|does|is|"
    r"are|ist|sind|liegt|liegen|gibt)\b")
_JANEIN = re.compile(
    r"^(?:(?:und|and|ok|okay)[\s,]+)*(?:ist|sind|liegt|liegen|hab(?:e)?\s+ich|haben\s+wir|"
    r"gibt\s+es|is|are|do\s+i\s+have|is\s+there|are\s+there)\b")
_ORDNERFRAGE = re.compile(r"\b(?:welche|wieviele|wie\s+viele|die|meine|alle|which|how\s+many|the|"
                          r"my|all)\s+(?:\w+\s+)?(?:ordner|unterordner|folders)\b(?!\s+(?!in\b|"
                          r"im\b|habe?\b|gibt\b|sind\b|liegen\b|auf\b|are\b|do\b|on\b|von\b|"
                          r"aus\b)\w)")
_GROESSE = re.compile(r"\bwie\s+gross\b|\bhow\s+(?:big|large)\b|\b(?:datei)?groesse\b|"
                      r"\bfile\s*size\b")
_WANN_DA = re.compile(r"\b(?:wann|when)\b.*\b(?:hochgeladen|gespeichert|abgelegt|hinzugefuegt|hoch|"
                      r"upload\w*|saved?|add(?:ed)?|put|stored?)\b")
_PLATZ = re.compile(
    r"\bwie\s*viel\w*\s+(?:freie\w*\s+)?(?:platz|speicher\w*|gb|mb|gigabyte\w*|megabyte\w*)\b"
    r"|\bwie\s+voll\b|\bspeicherplatz\b|\bplatz\s+(?:ist|habe?|gibt|frei)\b"
    r"|\bhow\s+(?:much\s+(?:free\s+)?(?:space|storage|room)|full)\b"
    r"|\b(?:ist|is)\s+(?:mein|das|my|the)\s+(?:aquaticy\s+)?drive\s+(?:\w+\s+)?(?:voll|full|leer|"
    r"empty)\b")
#: "Speichere das in meinem Drive": Bei speichern passt auch der Dativ, sonst nur "in mein Drive".
_SICHERN = re.compile(r"\b(?:ab|zwischen)?(?:speichere?n?|speicherst|sicher(?:e|n|st)|ablegen|"
                      r"hinterlege?n?|archiviere?n?|save|store|back\s?up|upload|hochladen)\b")
_KOPIEREN = re.compile(r"\b(?:kopiere?n?|lege?|packe?|stelle?|copy|put)\b")
#: "Ich brauche den Mietvertrag aus Drive": die Datei selbst, wenn sonst nichts gefragt ist.
_BRAUCHE = re.compile(r"^(?:ich\s+(?:brauche?|haette\s+gerne?|moechte|will)|i\s+(?:need|want)|"
                      r"i['’]?d\s+like)\b(?!.*\b(?:lesen|verstehen|wissen|sehen|ansehen|infos?|"
                      r"hilfe|informationen|angaben|details?|daten|read|see|know|help|info)\b)")
_ZEIGEN = re.compile(r"\b(?:zeige?|oeffne|show|open)\b")
_EIN_BILD = re.compile(r"\b(?:das|mein|the|my)\s+(?:\w+\s+)?(?:bild|foto|photo|picture|image|"
                       r"screenshot)\b")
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
    r"konvertiere?|write|create|make|draft|generate|build|code|translate|summari[sz]e|research|"
    r"convert|turn)\b")
_HOLEN = re.compile(
    r"\b(?:hole?n?|holst|bringe?n?|bringst|gib|geben|gibst|schicke?n?|schickst|sende?n?|lade?n?|"
    r"laedst|herunterladen|runterladen|download|get|give|send|fetch|grab|bring|pull)\b")
_IN_DEN_CHAT = re.compile(r"\bin\s+(?:den|unseren|diesen|the|this|our)\s+chat\b|\bhier\s*her\b"
                          r"|\bhier\s+rein\b|\bherunterladen\b|\brunterladen\b|\bdownload\b")
_NUR_LESEN = re.compile(
    r"\b(?:zusammen\w*|inhalt\w*|text|wortlaut|steht|erklaer\w*|uebersetz\w*|kurzfassung|"
    r"stichpunkt\w*|summar\w*|content\w*|explain\w*|translat\w*|says?|wie|was|wer|wen|wem|wann|wo|"
    r"warum|wieso|welche\w*|how|what|who|when|where|why|which|antwort\w*|tipps?|infos?)\b")
_SUCHEN = re.compile(
    r"\b(?:suche?n?|finde?n?|findest|such|search|find|look\s+for|hab(?:e)?\s+ich|haben\s+wir|"
    r"gibt\s+es|gibts|liegt|liegen|do\s+i\s+have|is\s+there|are\s+there|where\s+is|wo\s+ist|"
    r"wo\s+sind|wie\s*viele|how\s+many|liste|auflisten|list|welche\w*|which)\b")
_ALLE = re.compile(r"\b(?:alle[mnrs]?|beide[mnrs]?|saemtliche\w*|all|both|every|vergleich\w*|"
                   r"unterschiede?|compare|difference)\b")
_GROSS = re.compile(r"\b(?:groesste\w*|biggest|largest)\b")
_KLEINSTE = re.compile(r"\b(?:kleinste\w*|smallest)\b")
_ZAHLEN = {w: n for n, worte in enumerate((
    ("ein", "eine", "one"), ("zwei", "beiden", "two"), ("drei", "three"), ("vier", "four"),
    ("fuenf", "five"), ("sechs", "six"), ("sieben", "seven"), ("acht", "eight"), ("neun", "nine"),
    ("zehn", "ten")), 1) for w in worte}
_ZAHL = rf"(?P<n>\d{{1,3}}|{'|'.join(_ZAHLEN)})"
_REIHUNG = (r"(?:letzte[nr]?|neu(?:e)?ste[nr]?|aelteste[nr]?|groesste[nr]?|kleinste[nr]?|last|"
            r"latest|newest|oldest|biggest|largest|smallest)")
_ANZAHL = re.compile(rf"\b{_REIHUNG}\s+{_ZAHL}\b(?!\s+(?:tage|days|wochen|weeks|monate|months))|"
                     rf"\b{_ZAHL.replace('?P<n>', '?P<m>')}\s+{_REIHUNG}\b")
#: "diese Woche", "in den letzten 10 Tagen"
_SEIT = re.compile(r"\b(?:diese[rn]?|letzte[rn]?|vergangene[rn]?|this|last|past)\s+(?:"
                   rf"{_ZAHL}\s+)?(?P<was>tage?n?|days?|woche?n?|weeks?|monate?n?|months?)\b")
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
    "anschliessend", "wird", "wurde", "wuerde", "wuerdest", "koenntest", "moechte", "brauche",
    "wissen", "erklaere", "erklaeren", "uebersetze", "uebersetzen", "analysiere", "pruefe",
    "check", "checke", "hier", "her", "rein", "davon", "habe", "hab", "haben", "hast", "vom",
    "beim", "ins", "summarize", "summarise", "summary", "explain", "translate", "save", "store",
    "upload", "put", "get", "give", "send", "fetch", "download", "search", "look", "list",
    "newest", "latest", "last", "oldest", "all", "both", "today", "yesterday", "from", "into",
    "onto", "with", "in", "have", "has", "any", "some", "our", "its", "their", "file", "please",
    "want", "need", "would", "like", "could", "should", "called", "named", "name", "namens",
    "heisst", "heissen", "titel", "stehen", "steht", "drin", "drinnen", "existiert", "mehr",
    "weniger", "etwas", "irgendwas", "irgendeine", "irgendwelche", "at", "by", "be", "been", "was",
    "will", "if", "then", "now", "just", "also",
    # 20.4.1
    "schau", "schaue", "schauen", "guck", "gucke", "gucken", "sieh", "nachsehen", "nachschauen",
    "take", "groesste", "groessten", "groesster", "kleinste", "kleinsten", "biggest", "largest",
    "smallest", "unterordner", "kopiere", "kopier", "kopieren", "copy", "leg", "lege", "pack",
    "packe", "stell", "stelle", "gern", "gerne", "haette", "wann", "when", "did", "uploaded",
    "saved", "hinzugefuegt", "added", "groesse", "size", "big", "large", "small",
    "gross", "vergleich", "vergleiche", "vergleichen", "unterschied", "unterschiede", "compare",
    "difference", "between", "zwischen", "wandle", "wandel", "wandeln", "umwandeln", "convert",
    "turn", "mach", "mache", "bilde", "fuehre", "vorhanden", "da", "dabei", "wohl", "schnell",
    "bitteschoen", "danke", "hallo", "hi", "hey", "aquaticys", "speicherst", "bekomme",
    "bekommen", "kriege", "sehen", "ansehen", "anschauen", "zeigst", "display", "welchem"})
#: "ins Englische", "to German": wohin uebersetzt wird, steht nicht im Namen.
_SPRACHE = re.compile(
    r"\b(?:ins|auf|in|nach|to|into)\s+(?:plain\s+|simple\s+|easy\s+|einfaches?\s+|"
    r"leichtes?\s+)?(?:deutsche?|englische?|franzoesische?|spanische?|italienische?|tuerkische?|"
    r"polnische?|russische?|ukrainische?|niederlaendische?|portugiesische?|arabische?|chinesische?|"
    r"japanische?|german|english|french|spanish|italian|turkish|polish|russian|ukrainian|dutch|"
    r"portuguese|arabic|chinese|japanese)\b")
#: Endungen: Bei "Einkauf.txt" ist "txt" kein Wort, nach dem jemand fragt.
_ENDUNG = re.compile(r"(?<=[\w)])\.(?:pdf|docx?|odt|rtf|txt|md|csv|tsv|xlsx?|xlsm|ods|pptx?|odp|"
                     r"jpe?g|png|gif|webp|heic|heif|avif|tiff?|svg|mp3|m4a|wav|ogg|flac|mp4|mov|"
                     r"avi|mkv|webm|zip|py|"
                     r"js|ts|html?|css|json|xml|ya?ml|sql|sh|eml|ics|epub)\b", re.IGNORECASE)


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


_ZUSAMMEN = re.compile(
    r"\b(?:fasse?|zusammen\w*|summar\w*|lies|lese|vorlesen|oeffnen?|read|open|erklaer\w*|"
    r"uebersetz\w*|explain|translate|vergleich\w*|compare)\b")


def _zeit(t: str) -> str:
    seit = _SEIT.search(t)
    if seit:
        anzahl = _ZAHLEN.get(seit["n"] or "", 0) or int(seit["n"] or 1)
        je = 1 if seit["was"][0] in "td" else 7 if seit["was"][0] == "w" else 31
        return f"tage:{anzahl * je}"
    return ("neu" if _NEU.search(t) else "alt" if _ALT.search(t) else "heute"
            if re.search(r"\b(?:heute|today)\b", t) else "gestern"
            if re.search(r"\b(?:gestern|yesterday)\b", t) else "")


def _suchworte(t: str) -> tuple[list[str], tuple[str, ...]]:
    """Alle Woerter und die, die im Namen einer Datei stehen koennten."""
    ohne = _ohne_drive(t)
    alle = re.findall(r"[^\W_]+", ohne)
    klar = _SPRACHE.sub(" ", _ANZAHL.sub(" ", _SEIT.sub(" ", _ENDUNG.sub(" ", ohne))))
    return alle, tuple(dict.fromkeys(
        w for w in re.findall(r"[^\W_]+", klar)
        if w not in _EGAL and (len(w) > 1 or w.isdigit())))[:MAX_WORTE]


def erkennen(text: str, verbunden: bool = True) -> Auftrag | None:
    """Was soll mit Drive geschehen? None: Es geht nicht um Aquaticy Drive.

    *text*: nur die eigenen Worte, ohne angehaengte Dateien.
    """
    if not gemeint(text, verbunden):
        return None
    t = falten(text)
    fragt = bool(_FRAGT.match(t))
    if _TRENNEN.search(t):
        return Auftrag("trennen", text=t)
    if _UEBER.search(t) and not _SICHERN.search(t):
        return Auftrag("ueber", text=t)
    if _HILFE.search(t) and (fragt or not _SICHERN.search(t)):
        return Auftrag("hilfe", text=t)
    if _PLATZ.search(t):
        return Auftrag("platz", text=t)
    # "Fasse den Mietvertrag aus Drive zusammen und speichere das in Drive": erst das eine, dann
    # das andere. Vorher fiel das Speichern still weg (20.4.1).
    vorn = ohne_ziel(text)
    if vorn != text and not _NEIN.search(falten(ziel_teil(text))) and gemeint(vorn, verbunden):
        erst = erkennen(vorn, verbunden)
        if erst is not None and erst.art in ("lesen", "liste", "holen", "ordner"):
            return erst._replace(danach=True)
    from aquaticy.dateien import gewuenscht

    # "Mach aus dem Vertrag in Drive eine PDF": Die PDF ist das Ziel und nicht der Name.
    wunsch = gewuenscht(text)
    if wunsch is not None and wunsch.rest and "." not in wunsch.name:  # "main.py" ist die Quelle
        t = falten(wunsch.rest)
    sichern = ((_SICHERN.search(t) and (_HIN.search(t) or _DORT.search(t)))
               or (_BRINGEN.search(t) and _HIN.search(t))) and not _HER.search(t) and not fragt
    if sichern and _NEIN.search(t):
        return Auftrag("nichts", text=t)  # "Speichere das nicht in Drive"
    ohne = _ohne_drive(t)
    alle_worte, worte = _suchworte(t)
    typ = _typ_in(alle_worte)
    anzahl = _ANZAHL.search(t)
    zahl = (anzahl["n"] or anzahl["m"]) if anzahl else ""
    mehr = {"typ": typ, "zeit": _zeit(t), "alle": bool(_ALLE.search(t)), "text": t, "wie": text,
            "anzahl": _ZAHLEN.get(zahl, 0) or int(zahl or 0), "janein": bool(_JANEIN.match(t)),
            "nach": "gross" if _GROSS.search(t) else "klein" if _KLEINSTE.search(t) else ""}

    def auftrag(art: str) -> Auftrag:
        return Auftrag(art, worte, **mehr)  # type: ignore[arg-type]

    if sichern and _AENDERN.search(ohne) and worte and not _SICHERN.search(t):
        return auftrag("aendern")  # "Schreib Butter in die Einkaufsliste in Drive dazu"
    if sichern:
        davor = " ".join(ohne.split())
        neu = _ERSTELLEN.search(re.sub(r"\bschreibe?n?\s+(?:das|es|sie|ihn)\b", "", davor))
        return auftrag("speichern")._replace(zeigt=not neu)
    if _VERBOTEN.search(t):
        return auftrag("verboten")
    if _AENDERN.search(ohne) and not fragt:
        return auftrag("aendern")
    if _VERSCHIEBEN.search(t):
        return auftrag("verboten")
    if _ORDNERFRAGE.search(t):
        return auftrag("ordner")
    if (_GROESSE.search(t) and not mehr["nach"]) or _WANN_DA.search(t):
        return auftrag("angaben")
    chat = _IN_DEN_CHAT.search(t)
    her = _HER.search(t) or chat
    if her and not _NUR_LESEN.search(ohne) and (
            _HOLEN.search(t) or (chat and _KOPIEREN.search(t)) or _BRAUCHE.search(t)):
        return auftrag("holen")
    if _ZEIGEN.search(t) and _EIN_BILD.search(t) and not mehr["alle"]:
        return auftrag("holen")  # "Zeig mir das Foto aus Drive"
    ohne_typ = [w for w in worte if not _typ_in([w])]
    zusammen = _ZUSAMMEN.search(t)
    if not (worte or typ or mehr["zeit"] or mehr["nach"] or mehr["alle"]):
        return auftrag("liste")  # "Öffne mein Drive", "Schau mal in Drive nach"
    if not zusammen and (not ohne_typ or _SUCHEN.search(ohne) or mehr["janein"]):
        return auftrag("liste")
    return auftrag("lesen")


def suchauftrag(text: str) -> Auftrag:
    """Ein paar Suchwoerter statt eines ganzen Satzes: "PDF Rechnung Mai"."""
    t = falten(text)
    alle, worte = _suchworte(t)
    return Auftrag("liste", worte, _typ_in(alle), _zeit(t), bool(_ALLE.search(t)), t, wie=text)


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


def ziel_teil(text: str) -> str:
    """"Fasse X zusammen und speichere es in Drive im Ordner Y" -> "und speichere es ..."."""
    treffer = _ZIEL.search(text)
    return treffer[0] if treffer else ""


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


def zu_allen(auftrag: Auftrag) -> str:
    """ "Fasse die Rechnungen zusammen" -> "Fasse die Dateien zusammen": Alle haengen schon an."""
    wie = ohne_ziel(auftrag.wie) if auftrag.danach else auftrag.wie
    ohne = re.sub(r"[^\W_][\w.-]*", lambda w: "Dateien" if set(
        re.findall(r"[^\W_]+", falten(w[0]))) & set(auftrag.worte) else w[0], _ohne_drive(wie))
    return re.sub(r"\bDateien(?:[\s,]+(?:(?:und|and|mit|with|vom|von|aus|im|in|für|of|from|"
                  r"for)\s+)?"
                  r"(?:(?:dem|den|der|die|das|the)\s+)?Dateien)+\b", "Dateien", ohne)


def ohne_ordner(text: str, weg: str) -> str:
    """ "Was steht im Zeugnis im Ordner Schule?" -> "Was steht im Zeugnis?" """
    name = re.escape(weg.rpartition(" / ")[2])
    if not name:
        return text
    ohne = re.sub(rf"\s*\b(?:(?:im|in|aus|vom|von|from|unter)\s+)?(?:(?:dem|der|den|the|my|"
                  rf"meinem)\s+)?(?:(?:ordner|folder|verzeichnis|unter)\s+[„“\"'»]?{name}[“”\"'«]?|"
                  rf"{name}[ -]?(?:ordner|folder))(?!\w)", "", text, flags=re.IGNORECASE)
    return " ".join(ohne.split()) or text


def nur_zeigen(auftrag: Auftrag) -> bool:
    """ "Zeig mir das Urlaubsfoto" will es sehen, "Was ist auf dem Foto?" mehr wissen."""
    return not _NUR_LESEN.search(_ohne_drive(auftrag.text))


def will_inhalt(auftrag: Auftrag) -> bool:
    """ "Fasse alle Dateien zusammen" will den Inhalt, "Zeig mir alle Dateien" nur die Liste."""
    return bool(_ZUSAMMEN.search(auftrag.text) or re.search(
        r"\b(?:steht|stehen|inhalt|stichpunkte?|says?|content|contents)\b", auftrag.text))


def verschieben(auftrag: Auftrag) -> bool:
    return bool(_VERSCHIEBEN.search(auftrag.text) or re.search(r"\bkopiere?n?\b|"
                                                               r"\bcopy\b", auftrag.text))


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
    if wann.startswith("tage:"):
        return datei.hoch >= time.time() - int(wann[5:]) * 86_400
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
    if auftrag.nach and treffer:
        treffer = sorted(treffer, key=lambda d: d.groesse, reverse=auftrag.nach == "gross")
        return treffer[:auftrag.anzahl or 1]
    if auftrag.zeit in ("neu", "alt") and treffer and not auftrag.alle:
        einige = treffer if auftrag.zeit == "neu" else treffer[::-1]
        return einige[:auftrag.anzahl or 1]
    return treffer


def finden_je(auftrag: Auftrag, liste: Liste) -> list[Eintrag]:
    """ "den Mietvertrag und die Rechnung vom Mai": je Teil eine Datei (20.4.1).

    Vorher zaehlte nur, was am besten passte. Der Rest fehlte, ohne dass es jemand merkte. Leer:
    So laesst sich der Satz nicht teilen.
    """
    teile = re.split(r",|\bund\b|\band\b|\bmit\b|\bwith\b", _ohne_drive(auftrag.text))
    gefunden: list[Eintrag] = []
    for teil in teile[:6]:
        worte = _suchworte(teil)[1]
        einer = auftrag._replace(worte=worte, typ=_typ_in(re.findall(r"[^\W_]+", teil)), text=teil)
        treffer = finden(einer, liste) if worte else []
        if len(treffer) == 1 and sicher(einer, treffer[0]) and nur_der_name(einer, treffer[0]) \
                and treffer[0] not in gefunden:
            gefunden.append(treffer[0])
    return gefunden if len(gefunden) > 1 else []


#: So enden Mehrzahlen: Rechnung-en, Brief-e, Bild-er, Foto-s.
_ENDEN = ("innen", "nen", "en", "es", "er", "n", "e", "s")


def mehrzahl(auftrag: Auftrag, treffer: list[Eintrag]) -> bool:
    """ "Fasse die Rechnungen zusammen": Gemeint sind alle, nicht eine (20.4.1)."""
    def platt(wort: str) -> str:
        return wort.replace("ae", "a").replace("oe", "o").replace("ue", "u")

    teile = {platt(w) for d in treffer for w in _namensteile(d.name)}
    for wort in auftrag.worte:
        if platt(wort) in teile or re.search(rf"\b(?:des|eines|meines|"
                                             rf"dieses)\s+{re.escape(wort)}\b",
                                             auftrag.text):
            continue
        for ende in _ENDEN:
            stamm = platt(wort).removesuffix(ende)
            if platt(wort).endswith(ende) and len(stamm) >= 4 and sum(
                    any(platt(w).endswith(stamm) for w in _namensteile(d.name))
                    for d in treffer) == len(treffer) > 1:
                return True
    return bool(re.search(r"\b(?:bilder|fotos|photos|pictures|images|dateien|files|dokumente|"
                          r"documents|pdfs|tabellen|videos)\b", auftrag.text)) and len(treffer) > 1


def im_ordner(auftrag: Auftrag, liste: Liste) -> tuple[Auftrag, Liste, str, str]:
    """ "im Ordner Schule": nur die Dateien von dort, der Weg und ein Name, den es nicht gibt."""
    _, weg, fehlt = ordner_fuer(ohne_ziel(auftrag.wie) if auftrag.danach else auftrag.wie, liste)
    if not weg:  # "unter 5 MB" meint keinen Ordner.
        genannt = re.search(r"\b(?:ordner|folder|verzeichnis)\b", auftrag.text)
        return auftrag, liste, "", fehlt if genannt else ""
    worte = set(re.findall(r"[^\W_]+", falten(weg.rpartition(" / ")[2])))
    dort = [d for d in liste.dateien if d.ort == weg or d.ort.startswith(weg + " / ")]
    return (auftrag._replace(worte=tuple(w for w in auftrag.worte if w not in worte)),
            liste._replace(dateien=dort), weg, "")


def sicher(auftrag: Auftrag, datei: Eintrag) -> bool:
    """Heisst die Datei wirklich so? "Miete" fuer "Mietvertrag.pdf" ist nur aehnlich."""
    if auftrag.typ and all(_typ_in([w]) for w in auftrag.worte):
        return True  # "das Foto", und es gibt nur eins
    return not auftrag.worte or bool(auftrag.zeit) or max(
        (_passt(w, _namensteile(datei.name)) for w in auftrag.worte), default=0) >= 3 or \
        _punkte(auftrag, datei)[1] >= 6


def nur_namen(auftrag: Auftrag, liste: Liste) -> bool:
    """Beantworten die Namen allein die Frage? "Welche Rechnungen sind noch offen?" nicht."""
    teile = [_namensteile(d.name) + re.findall(r"[^\W_]+", falten(d.ort)) for d in liste.dateien]
    return all(_typ_in([w]) or any(_passt(w, t) for t in teile) for w in auftrag.worte)


_KEIN_ORDNER = _KLEIN | frozenset({
    "in", "im", "ab", "von", "drive", "meinem", "mein", "meinen", "aquaticy", "speichern",
    "ablegen", "bitte", "und", "as", "als", "liegt", "liegen", "sind", "ist", "habe", "hab",
    "gibt", "neuen", "neuer", "neues", "anderen", "another", "new", "welchen", "welchem",
    "welcher", "same",
    "alle", "alles", "aus", "zusammen", "auf", "an", "leer", "from", "on", "root", "one"})


def ordner_fuer(text: str, liste: Liste) -> tuple[str, str, str]:
    """"in Drive im Ordner Wohnung" -> (Kennung, Weg, ""). Fehlt er: ("", "", sein Name)."""
    def suche(worte: list[str]) -> tuple[str, str] | None:
        for anzahl in range(len(worte), 0, -1):
            for kennung, weg in liste.ordner.items():
                if re.findall(r"[^\W_]+", falten(weg.rpartition(" / ")[2])) == worte[:anzahl]:
                    return kennung, weg
        return None

    if re.search(r"\b(?:welche[mnrs]?|which|what)\s+(?:ordner|folder)\b", text, re.IGNORECASE):
        return "", "", ""  # "In welchem Ordner liegt der Mietvertrag?"
    # "im Ordner Wohnung", "unter Wohnung" -- und "im Wohnung-Ordner", "the School folder"
    treffer = re.search(r"\b(?:ordner|folder|unter|verzeichnis)\s+(?:namens\s+|called\s+|named\s+)?"
                        r"[„“\"'»]?([^\W_][\w &.+-]{0,60})", text, re.IGNORECASE)
    if treffer:
        gesucht = [w for w in re.findall(r"[^\W_]+", falten(treffer[1])) if w not in _KEIN_ORDNER]
        gefunden = suche(gesucht)
        if gefunden:
            return (*gefunden, "")
    davor = re.search(r"([^\W_][\w&+]{1,40})[ -]?(?:ordner|folder)\b", text, re.IGNORECASE)
    if davor:
        worte = re.findall(r"[^\W_]+", falten(davor[1]))
        gefunden = suche([w for w in worte if w not in _KEIN_ORDNER]) or suche(
            [w.removesuffix("s") for w in worte])
        if gefunden:
            return (*gefunden, "")
    if treffer and gesucht and gesucht[0] not in ("namen", "name", "dem", "the"):
        return "", "", next((w for w in re.findall(r"[^\W_][\w&+-]*", treffer[1])
                             if falten(w) in gesucht), "")
    return "", "", ""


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


def _kopf(auftrag: Auftrag, anzahl: int, gefragt: bool, wo: str, englisch: bool) -> str:
    """Der Satz ueber einer Liste: Was ist das hier?"""
    art = "gross" if auftrag.nach == "gross" else auftrag.nach or auftrag.zeit
    mehrere = anzahl != 1
    dort = (f" in the folder “{wo}”" if englisch else f" im Ordner „{wo}“") if wo else ""
    passend = bool(auftrag.worte or auftrag.typ)
    if art in ("neu", "alt", "gross", "klein") and not auftrag.alle:
        if englisch:
            wort = {"neu": "newest", "alt": "oldest", "gross": "largest", "klein": "smallest"}[art]
            return (f"The {f'{anzahl} ' if mehrere else ''}{wort} {'matching ' * passend}"
                    f"file{'s' * mehrere} in your Drive{dort}:")
        wort = {"neu": "neueste", "alt": "älteste", "gross": "größte", "klein": "kleinste"}[art]
        return (f"Die {anzahl} {wort}n {'passenden ' * passend}Dateien in deinem Drive{dort}:"
                if mehrere else f"Die {wort} {'passende ' * passend}Datei in deinem Drive{dort}:")
    if englisch:
        ja = "Yes. " * auftrag.janein
        return (f"{ja}I found {anzahl} matching file{'s' * mehrere} in your Drive{dort}:"
                if gefragt else f"There {f'are {anzahl} files' if mehrere else 'is 1 file'} in "
                                f"your Drive{dort}"
                                + (f". The {ZEIGEN} newest:" if anzahl > ZEIGEN else ":"))
    viele = f"{anzahl} Dateien" if mehrere else "eine Datei"
    return (("Ja. " * auftrag.janein) + f"Dazu {'passen' if mehrere else 'passt'} in deinem Drive"
            f"{dort} {viele}:" if gefragt else
            f"In deinem Drive {'liegen' if mehrere else 'liegt'}{dort} {viele}"
            + (f". Die {ZEIGEN} neuesten:" if anzahl > ZEIGEN else ":"))


def uebersicht(auftrag: Auftrag, liste: Liste, treffer: list[Eintrag], englisch: bool,
               wo: str = "") -> str:
    """Die Antwort auf "Was liegt in meinem Drive?" und "Habe ich dort einen Mietvertrag?".

    *wo*: Der Ordner, nach dem gefragt war. Dann sind in *liste* nur seine Dateien.
    """
    if not liste.dateien and wo:
        return (f"The folder “{wo}” in your Drive is empty." if englisch else
                f"Der Ordner „{wo}“ in deinem Drive ist leer.")
    if not liste.dateien:
        return "Your Drive is empty." if englisch else "Dein Drive ist leer."
    gefragt = bool(auftrag.worte or auftrag.typ or auftrag.zeit in ("heute", "gestern")
                   or auftrag.zeit.startswith("tage:"))
    if gefragt and not treffer:
        return nichts(auftrag, liste, englisch)
    anzahl = len(treffer)
    kopf = _kopf(auftrag, anzahl, gefragt, wo, englisch)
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


def ordner_liste(liste: Liste, englisch: bool) -> str:
    """Die Antwort auf "Welche Ordner habe ich in Drive?"."""
    wege = sorted(liste.ordner.values(), key=falten)
    if not wege:
        return ("There are no folders in your Drive yet." if englisch else
                "In deinem Drive gibt es noch keinen Ordner.")
    def drin(weg: str) -> str:
        zahl = sum(d.ort == weg for d in liste.dateien)
        return (f"{zahl} file{'s' * (zahl != 1)}" if englisch else
                f"{zahl} Datei{'en' * (zahl != 1)}") if zahl else "empty" if englisch else "leer"
    eins = len(wege) == 1
    kopf = (f"There {'is 1 folder' if eins else f'are {len(wege)} folders'} in your Drive:"
            if englisch else f"In deinem Drive gibt es {'einen' if eins else len(wege)} Ordner:")
    mehr = len(wege) - 50
    return (kopf + "\n\n" + "\n".join(f"- **{w}** ({drin(w)})" for w in wege[:50])
            + ((f"\n\n… and {mehr} more." if englisch else f"\n\n… und {mehr} weitere.")
               if mehr > 0 else ""))


def angaben(auftrag: Auftrag, treffer: list[Eintrag], englisch: bool) -> str:
    """Groesse und Tag einer Datei. Beides weiss Aquaticy, ohne sie zu oeffnen."""
    zeilen = []
    for d in treffer[:ZEIGEN]:
        wann, gross = tag(d.hoch, englisch), groesse(d.groesse, englisch)
        ort = (f", in the folder “{d.ort}”" if englisch else f", im Ordner „{d.ort}“") * bool(d.ort)
        zeilen.append(
            (f"**{d.name}** is {gross}" + (f" and has been in your Drive "
                                           f"since {wann}" if wann else "")
             + f"{ort}.") if englisch else
            (f"**{d.name}** ist {gross} groß" + (f" und liegt seit dem {wann} in deinem Drive"
                                                if wann else "") + f"{ort}."))
    return "\n\n".join(zeilen)


def nichts(auftrag: Auftrag, liste: Liste, englisch: bool) -> str:
    """Es gibt keine passende Datei. Dazu die neuesten, damit man den Namen sieht."""
    worte = " ".join(w for w in re.findall(r"[^\W_]+", auftrag.wie) if falten(w) in auftrag.worte)
    worte = worte or " ".join(auftrag.worte)
    if not liste.dateien:
        return "Your Drive is empty." if englisch else "Dein Drive ist leer."
    if (not worte and auftrag.zeit in ("heute", "gestern")) or auftrag.zeit.startswith("tage:"):
        tage = int(auftrag.zeit[5:]) if auftrag.zeit.startswith("tage:") else 0
        wann = ((f"in the last {tage} days" if tage else "today" if auftrag.zeit == "heute" else
                 "yesterday") if englisch else (f"in den letzten {tage} Tagen" if tage else
                                                auftrag.zeit))
        kopf = (f"Nothing was uploaded to your Drive {wann}. The newest are:" if englisch else
                f"In dein Drive kam {wann} nichts Neues. Die neuesten Dateien sind:")
        return f"{kopf}\n\n" + "\n".join(zeile(d, englisch) for d in liste.dateien[:5])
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
    return ("I can't delete, move, rename or share anything in your Drive. My key doesn't allow "
            "it, so nothing can get lost. You do that in Drive itself." if englisch else
            "In deinem Drive kann ich nichts löschen, verschieben, umbenennen oder teilen. Mein "
            "Schlüssel erlaubt das nicht, damit nie etwas verloren geht. Das machst du in Drive "
            "selbst.")


def aendern(englisch: bool) -> str:
    """ "Füge Butter zur Einkaufsliste in Drive hinzu" """
    return ("I can't change a file in your Drive, so nothing can get lost. I can bring it into the "
            "chat or save a new file there. For example: “Get the shopping list from my Drive”."
            if englisch else
            "Eine Datei in deinem Drive kann ich nicht ändern, damit nie etwas verloren geht. Ich "
            "kann sie dir in den Chat holen oder dort eine neue speichern. Sag zum Beispiel: „Hol "
            "mir die Einkaufsliste aus Drive“.")


def ueber(auftrag: Auftrag, verbunden: bool, englisch: bool) -> str:
    """Fragen nach Drive selbst: Wer sieht es, ist es sicher, warum ist es langsam?"""
    if re.search(r"\b(?:langsam|slow|kaputt|down|offline|weg|broken)\b", auftrag.text):
        return ("I can't see how fast your Drive is right now. Open it in the browser: If it is "
                "slow there too, it is the connection or Drive itself." if englisch else
                "Wie schnell dein Drive gerade ist, sehe ich nicht. Öffne es im Browser: Ist es "
                "auch dort langsam, liegt es an der Verbindung oder an Drive selbst.")
    if re.search(r"\b(?:kost\w*|kostenlos|gratis|free)\b", auftrag.text):
        return ("I don't know what your Drive costs. That depends on where it runs."
                if englisch else "Was dein Drive kostet, weiß ich nicht. Das hängt davon ab, wo es "
                                 "läuft.")
    app = ((" I am connected as an app: I may read and, if you allowed it, save new files."
            if englisch else " Ich bin als App verbunden: Ich darf lesen und, wenn du es erlaubt "
                             "hast, neue Dateien speichern.") if verbunden else "")
    return ("Only you see your Drive, with your account. Exceptions: files for which you made a "
            f"link, and whoever runs the server.{app} The files are stored encrypted. You see your "
            "links and connected apps in Drive." if englisch else
            "Dein Drive siehst nur du, mit deinem Konto. Ausnahmen: Dateien, für die du einen Link "
            f"gemacht hast, und wer den Server betreibt.{app} Gespeichert sind die Dateien "
            "verschlüsselt. Deine Links und verbundenen Apps siehst du in Drive.")

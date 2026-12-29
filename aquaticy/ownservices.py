"""Eigene Dienste: Fragen nach Mails, Terminen, Zuhause oder Lager erkennen (12.5.5 Terra).

"Was sind meine Mails?", "Welche Termine habe ich morgen?", "Schalte die Lichter im
Wohnzimmer an", "Was ist in meinem Lager?" -- die Antwort steht im eigenen Postfach,
im Kalender, in Home Assistant oder in der Lagerverwaltung. Im Netz steht sie nie.
Bis 12.5.5 Luna entschied das Modell selbst, wo es nachsieht, und der Planer
schickte bei "Strukturiert" oder im Pro-Modus Agenten ins Web.

Erkannt wird bewusst eng, mit einem Besitzwort ("meine Mails", "my calendar"),
"habe ich ..." oder einem Befehl am Satzanfang ("Schalte ..."). "Wie schreibe ich eine
gute E-Mail?" oder "Welche Termine hat das Bürgeramt?" bleiben normale Fragen.
"""

from __future__ import annotations

import re
from datetime import date

SOURCES = ("home", "storage", "calendar", "mail")

_BESITZ = r"(?:mein|meine|meinen|meinem|meiner|meines|my|unser|unsere|unseren|unserem|our)"

_LUECKE = r"(?:[\w'-]+\s+){0,3}"
_ICH_HABE = (r"(?:hab(?:e)?\s+ich|habe\s+ich|hast\s+du\s+(?:f(?:ü|ue)r\s+mich)|"
             r"do\s+i\s+have|have\s+i\s+(?:got|received)|did\s+i\s+(?:get|receive)|"
             r"gibt\s+es|is\s+there|are\s+there|any)")

_DAVOR_ICH = r"\s+(?:hab(?:e)?\s+ich|hast\s+du\s+f(?:ü|ue)r\s+mich|do\s+i\s+have)\b"

# 16.4.5: Nicht als Teil eines Wortes: "E-Mail-Programme" ist keine Frage ans Postfach.
_MAIL_WORT = r"(?:e-?mails?|mails?|posteingang|postfach|inbox|gmail)(?![-\w])"
#: "Gibt es Termine für die Impfung in Berlin?" fragt nach fremden Terminen, nicht nach den
#: eigenen -- dann ist das Netz gefragt.
_EIGEN = r"(?!mich\b|mir\b|me\b|uns\b|us\b|mein\w*|my\b|unser\w*|our\b)"
#: 19.0.2: auch mit ein paar Woertern dazwischen -- "Gibt es Termine am Samstag beim Bürgeramt?"
#: fragte vorher den eigenen Kalender.
#: 19.2.4: Eine Uhrzeit oder Tageszeit danach ist kein fremder Ort -- "Are there any meetings
#: tomorrow at 3pm?" und "Gibt es Termine morgen zum Mittag?" gingen seit 19.0.2 ins Web.
_ZEIT = (r"(?:\d|uhr\b|mittag\w*|abend\w*|morgen\w*|vormittag\w*|nachmittag\w*|nacht\w*|"
         r"fr(?:ü|ue)h\w*|wochenende\w*|noon|midnight|night|lunch\w*|dinner|breakfast|"
         r"(?:the\s+)?(?:morning|afternoon|evening|weekend)|"
         r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
         r"montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)")
_FREMD = (rf"(?!\s+(?:f(?:ü|ue)r|bei|beim|zur|zum|in|im|for|at|with|in)\s+{_EIGEN}(?!{_ZEIT}))"
          rf"(?!(?:\s+[\w'-]+){{1,4}}?\s+(?:f(?:ü|ue)r|bei|beim|zur|zum|for|at)\s+{_EIGEN}"
          rf"(?!{_ZEIT}))")
_ES_GIBT = r"(?:gibt\s+es|is\s+there|are\s+there|any)"
_MAIL = re.compile(
    rf"\b{_BESITZ}\s+{_LUECKE}{_MAIL_WORT}\b"
    rf"|\b(?!{_ES_GIBT}\b){_ICH_HABE}\s+{_LUECKE}{_MAIL_WORT}"
    rf"|\b{_ES_GIBT}\s+{_LUECKE}{_MAIL_WORT}{_FREMD}"
    rf"|\b{_MAIL_WORT}{_DAVOR_ICH}"
    rf"|\b(?:neue|neuen|ungelesene|ungelesenen|new|unread)\s+{_MAIL_WORT}\b"
    # 16.4.5: "Hat mir Peter geschrieben?", "Did Anna email me?" -- vorher Websuche.
    r"|^\s*hat\s+mir\s+(?:[\w'-]+\s+){1,3}(?:eine?\s+)?(?:e-?mail\s+|mail\s+)?"
    r"(?:geschrieben|gemailt|geantwortet)\s*[?.!]*\s*$"
    r"|^\s*(?:did|has)\s+(?:[\w'-]+\s+){1,3}(?:e-?mailed|written\s+to|wr(?:o|i)te\s+to|"
    r"replied\s+to|e-?mail)\s+me\b"
    rf"|^\s*(?:lies|lese|zeig|zeige|check|checke|pr(?:ü|ue)fe?|read|show|open|"
    rf"(?:ö|oe)ffne)\s+(?:mir\s+|me\s+)?(?:die\s+|the\s+)?{_LUECKE}{_MAIL_WORT}\b",
    re.IGNORECASE,
)

_TERMIN_WORT = (r"(?:termin\w*|kalender\w*|calendar|appointments?|meetings?|"
                r"besprechung\w*|verabredung\w*|events?|schedule|agenda)")
_KALENDER = re.compile(
    rf"\b{_BESITZ}\s+{_LUECKE}{_TERMIN_WORT}\b"
    rf"|\b(?!{_ES_GIBT}\b){_ICH_HABE}\s+{_LUECKE}{_TERMIN_WORT}\b"
    rf"|\b{_ES_GIBT}\s+{_LUECKE}{_TERMIN_WORT}\b{_FREMD}"
    rf"|\b{_TERMIN_WORT}{_DAVOR_ICH}"
    r"|\bwas\s+steht\s+(?:(?:heute|morgen|(?:ü|ue)bermorgen|diese\s+woche|am\s+\w+)\s+)?"
    r"(?:bei\s+mir\s+)?an\b"
    r"|\bwhat(?:'s|\s+is)\s+on\s+my\s+(?:calendar|schedule|agenda)\b"
    rf"|^\s*(?:trag|trage|zeig|zeige|lies|check|add|show)\s+(?:mir\s+|me\s+)?"
    rf"(?:die\s+|den\s+|einen\s+|the\s+|an?\s+)?{_LUECKE}{_TERMIN_WORT}\b",
    re.IGNORECASE,
)

_GERAET = (r"(?:licht\w*|lampe\w*|leuchte\w*|lights?|lamps?|steckdose\w*|plugs?|"
           r"heizung\w*|thermostat\w*|heating|rolll?(?:a|ä|ae)den\w*|rollo\w*|"
           r"jalousie\w*|blinds?|shutters?|ventilator\w*|fans?|klima\w*|"
           r"fernseher\w*|tv|staubsauger\w*|vacuum)")
_HAUS = re.compile(

    # 20.2.5: nur Befehle -- "Machen Ventilatoren krank?" und "Stellt Bosch Heizungen her?" sind
    # Fragen. Dafuer zaehlt jetzt auch "Kannst du das Licht ausschalten?".
    rf"^\s*(?:bitte\s+|please\s+|hey\s+aquaticy,?\s+)?(?:(?:schalt|mach|dimm|stell|dreh)e?|"
    rf"(?:schaltest|machst|dimmst|stellst|drehst)\s+du|(?:schalten|machen|dimmen|stellen|drehen)"
    rf"\s+(?:sie|wir)|turn|switch|dim|set(?!\s+up\b))\s+(?:[\w'-]+\s+){{0,6}}?{_GERAET}\b"
    rf"|^\s*(?:kannst|k(?:ö|oe)nntest|w(?:ü|ue)rdest)\s+du\s+(?:[\w'-]+\s+){{0,5}}?{_GERAET}\b.*"
    r"\b(?:an|aus|ein|um|hoch|runter|herunter|auf|zu)?(?:schalten|machen|dimmen|drehen|stellen|"
    r"fahren)\s*[?.!]*\s*$"
    rf"|^\s*(?:can|could|would)\s+you\s+(?:please\s+)?(?:turn|switch|dim|set)\s+"
    rf"(?:[\w'-]+\s+){{0,6}}?{_GERAET}\b"
    rf"|\b{_BESITZ}\s+{_LUECKE}{_GERAET}\b"
    rf"|\b(?:ist|sind|is|are)\s+(?:das|die|der|the)\s+{_GERAET}\s+"
    rf"(?:im|in\s+der|in\s+the|in)\s+\w+\s+(?:an|aus|on|off|offen|zu|open|closed)\b"
    r"|\b(?:(?:ü|ue)ber|via|mit|with|in)\s+home\s*assistant\b"
    # 16.4.5: "Ist die Heizung an?", "Welche Lampen sind an?", "Ist die Haustür abgeschlossen?",
    # "Wie warm ist es im Schlafzimmer?" -- vorher Websuche bzw. Wetter.
    rf"|^\s*(?:ist|sind|is|are)\s+(?:das|die|der|the)\s+{_GERAET}\s+(?:an|aus|on|off|offen|zu|"
    r"open|closed|eingeschaltet|ausgeschaltet)\s*[?.!]*\s*$"
    rf"|^\s*(?:welche|which)\s+{_GERAET}\s+(?:sind|ist|are|is)\s+(?:noch\s+|still\s+)?"
    r"(?:an|aus|on|off|offen|zu|open)\s*[?.!]*\s*$"
    r"|^\s*(?:ist|is)\s+(?:die|das|der|the)\s+(?:haust(?:ü|ue)r|wohnungst(?:ü|ue)r|"
    r"terrassent(?:ü|ue)r|garage(?:ntor)?|front\s+door|garage\s+door)\s+(?:noch\s+|still\s+)?"
    r"(?:offen|zu|auf|abgeschlossen|verschlossen|geschlossen|open|closed|locked|unlocked)\b"
    r"|\b(?:wie\s+(?:warm|kalt)\s+ist\s+es|temperatur|luftfeuchtigkeit|how\s+(?:warm|cold)\s+"
    r"is\s+it)\s+(?:im|in\s+der|in\s+the)\s+(?:wohn|schlaf|kinder|bade?|arbeits|g(?:ä|ae)ste|"
    r"ess)?(?:zimmer|k(?:ü|ue)che|keller|flur|living\s+room|bedroom|kitchen|bathroom|"
    r"basement)\s*[?.!]*\s*$",
    re.IGNORECASE,
)

_HAUS_NICHT = re.compile(r"\b(?:blender|unity|unreal|minecraft|photoshop|szene\s+in"
                         # 19.0.2: "Mach mir eine Liste der besten Fernseher" ist kein Befehl
                         # an Home Assistant. 19.2.4: "am besten" schon ("Stell die Heizung am
                         # besten auf 21 Grad"), ebenso "best" ohne "the" davor.
                         r"|(?<!\bam\s)beste[nrs]?|the\s+best|g(?:ü|ue)nstigste[nrs]?|kaufen"
                         r"|kauf\w+|buy"
                         r"|vergleich\w*|testsieger|angebot\w*|cheapest|comparison|compare"
                         # 20.2.5: "Mach ein Bild von einer Lampe", "Turn this photo into fan art".
                         r"|bild(?:er)?|fotos?|photos?|pictures?|images?|gedichte?|poem|geschichte"
                         r"|story|vorschl(?:ä|ae)ge?|ideen?|ideas?|suggestions?|eine\s+liste"
                         r"|a\s+list"
                         r"|skizze|zeichnung|drawing|logo|plakat|fan\s*(?:art|page|club|fiction)"
                         r"|stell\w*\s+(?:mir|uns|dir)\b.*\bvor)\b", re.IGNORECASE)

_LAGER_WORT = (r"(?:lager\w*|lagerverwaltung|vorrat\w*|vorr(?:ä|ae)te\w*|inventar\w*|"
               r"storage|inventory|bestand\w*)")
#: 19.2.4: Gemeint ist der Speicher eines Geraets ("my storage on my iPhone") -- nicht "in
#: meinem Lager auf Regal 3".
_GERAETESPEICHER = (r"(?:my\s+|mein\w*\s+|dem\s+|der\s+|the\s+)?(?:iphone|ipad|android|handy|"
                    r"smartphone|phone|laptop|notebook|pc|mac|computer|rechner|festplatte|ssd|"
                    r"hdd|disk|drive|tablet)\b")
_LAGER = re.compile(
    rf"\b{_BESITZ}\s+{_LAGER_WORT}\b(?!\s+(?:on|auf)\s+{_GERAETESPEICHER})"
    rf"|\b{_BESITZ}\s+{_LUECKE}{_LAGER_WORT}\b(?!\s+(?:on|auf)\s+{_GERAETESPEICHER})"
    # 20.2.5: "Sind in der Lagerung von Wein Fehler möglich?" fragt nicht nach dem eigenen Lager.
    r"|\b(?:im|ins|aus\s+dem)\s+(?:lager(?:raum|haus|regal|bestand|platz|system)?|vorrat\w*|"
    r"inventar|bestand|storage|inventory)\b"
    r"|\bin\s+der\s+(?:lagerverwaltung|lagerliste|inventarliste|vorratskammer)\b",
    re.IGNORECASE,
)
#: 19.0.2: "Wie war das Leben im Lager Buchenwald?" oder "my storage on my iPhone" sind keine
#: Fragen an die Lagerverwaltung.
_LAGER_NICHT = re.compile(
    r"\b(?:kz|konzentrations\w*|vernichtungs\w*|buchenwald|auschwitz|dachau|sachsenhausen"
    r"|bergen-belsen|ravensbr(?:ü|ue)ck|theresienstadt|gulag|internierungs\w*|gefangenen\w*"
    r"|fl(?:ü|ue)chtlings\w*|zeltlager|ferienlager|pfadfinder\w*|kugellager|lagerfeuer"
    # 20.2.5
    r"|bundeswehr|guant(?:á|a)namo|trainingslager|arbeitslager|gef(?:ä|ae)hrdet\w*|tierarten?"
    r"|bestand\s+in\s+(?:deutschland|(?:ö|oe)sterreich|der\s+schweiz|europa|der\s+eu|den\s+usa)"
    # 19.2.4: Geraete und Groessen nur zusammen mit "Speicher" -- "Haben wir noch einen Laptop
    # im Lager?" und "500 GB Festplatten in meinem Lager" fragen die Lagerverwaltung.
    rf"|(?:storage|speicher)\s+(?:on|auf|in|im|of)\s+{_GERAETESPEICHER}"
    r"|(?:iphone|ipad|android|handy|smartphone|phone|laptop|notebook|pc|mac|computer|tablet)"
    r"-?(?:speicher|storage)"
    r"|icloud|onedrive|dropbox|google\s+drive|speicherplatz"
    # 19.2.4: "Storage" mit Groesse oder "voll" meint Speicherplatz ("How many GB are left in
    # my storage?"). Mit "Lager", "Vorrat" oder "Inventar" bleibt es das Lager.
    r"|(?:storage|speicher\w*)\b.*\b(?:gb|tb|mb|gigabytes?|terabytes?|full|voll)"
    r"|(?:gb|tb|mb|gigabytes?|terabytes?)\b.*\b(?:storage|speicher\w*))\b",
    re.IGNORECASE,
)

#: 20.2.5: Hilfe und Anleitungen stehen im Netz, nicht im eigenen Postfach: "Wie sichere ich
#: meine Mails?", "Meine Mails kommen nicht an, was kann ich tun?". Vorher hiess es nur "nicht
#: verbunden, im Internet suche ich dafür nicht".
_HILFE = re.compile(
    r"\bwas\s+(?:kann|soll|muss|k(?:ö|oe)nnte)\s+(?:ich|man|wir|das)\b|\bwas\s+(?:tun|hilft)\b"
    r"|\bworan\s+(?:liegt|kann)\b"
    r"|\b(?:warum|wieso|weshalb|why)\b.*\b(?:nicht|kein\w*|so|immer|st(?:ä|ae)ndig|dauernd|not|"
    r"always|keeps?|\w+n't)\b"
    r"|\bwie\s+(?!viele?\b|hab)\w+e\s+ich\b"
    r"|\bwie\s+(?:kann|muss|soll|k(?:ö|oe)nnte)\s+(?:ich|man)\b"
    r"|\bwie\s+(?:ich|man)\b|\bhow\s+(?:do|can|could|should|would|to)\b"
    r"|\b(?:geh(?:t|en)|funktionier(?:t|en)|l(?:ä|ae)uft|laufen|reagier(?:t|en)|start(?:et|en)|"
    r"saug(?:t|en)|komm(?:t|en)|heiz(?:t|en)|leucht(?:et|en))\s+(?:\w+\s+){0,2}nicht\b"
    r"|\b(?:kaputt|defekt\w*|flacker\w*|ger(?:ä|ae)usche?|tropft|brummt|fehler(?:code|meldung)?|"
    r"broken|repair\w*|reparier\w*|troubleshoot\w*)\b"
    r"|\bkeinen?\s+(?:ton|bild|strom|empfang|signal|verbindung)\b"
    r"|\bno\s+(?:sound|picture|signal|power)\b"
    r"|\b(?:not|isn't|aren't|won't|doesn't|don't)\s+(?:work|turn|open|start|respond|sync|arriv)\w*",
    re.IGNORECASE)
#: Ein Befehl bleibt ein Befehl ("Mach das Licht aus, es flackert").
_BEFEHL = re.compile(
    r"^\s*(?:bitte\s+|please\s+|hey\s+aquaticy,?\s+)?(?:schalte?|mache?|dimme?|stelle?|drehe?|"
    r"turn|switch|dim|set|lies|lese|zeige?|check|checke|show|open|read|(?:ö|oe)ffne|sende?|"
    r"schicke?|gib|give|fasse?|trage?|add|liste?|list)\b", re.IGNORECASE)
_ANLEITUNG = re.compile(r"\bwie\s+(?:ich|man)\b|\bhow\s+(?:to|do|can)\b", re.IGNORECASE)

#: 20.2.5: "Korrigiere meine Mail: Hallo Herr Müller ..." ist Arbeit an einem Text -- er steht in
#: der Nachricht, nicht im Postfach. Mit "letzte", "von Anna" usw. ist das Postfach gemeint.
_TEXTARBEIT = re.compile(
    r"\b(?:korrigier\w*|verbesser\w*|(?:um)?formulier\w*|(?:ü|ue)bersetz\w*|(?:um)?schreib\w*|"
    r"verfass\w*|(?:ü|ue)berarbeit\w*|k(?:ü|ue)rz\w*|translat\w*|rewrit\w*|rephras\w*|"
    r"proofread\w*|correct\w*|improv\w*|writ(?:e|ing)|draft\w*|shorten\w*)\b", re.IGNORECASE)
_AUS_DEM_POSTFACH = re.compile(
    r"\b(?:letzte\w*|neue\w*|neueste\w*|ungelesen\w*|heutige\w*|gestrige\w*|erste\w*|zweite\w*|"
    r"last|latest|newest|new|unread|today's|postfach|posteingang|inbox|gmail|e-?mails|mails|alle|"
    r"(?:von|from)\s+(?!(?:deutsch|englisch|franz\w+|spanisch|italienisch|german|english|french|"
    r"spanish|italian)\b)[\w'-]+)\b", re.IGNORECASE)

_ZEITRAUM = (r"(?:(?:der|den|dem|die|das|the)\s+)?(?:heute|gestern|(?:ü|ue)bermorgen|today|"
             r"tomorrow|yesterday|(?:n(?:ä|ae)chst|kommend|folgend|letzt|dies|aktuell|laufend|"
             r"ganz)\w*|next|this|last|coming|woche\w*|monat\w*|tag\w*|jahr\w*|week\w*|"
             r"month\w*|day\w*|year\w*|"
             r"ostern|weihnachten|advent|ferien|urlaub|sommer|winter|herbst|fr(?:ü|ue)hling|"
             r"januar|februar|m(?:ä|ae)rz|april|mai|juni|juli|august|september|oktober|november|"
             r"dezember|january|february|march|may|june|july|october|december)")
_EIGENES = r"(?:mich|mir|me|uns|us|mein\w*|my|unser\w*|our)\b"
#: 20.2.5: "Zeig mir die Termine der Bundesliga" und "Show me events in London" fragen nach
#: fremden Terminen, nicht nach dem eigenen Kalender.
_FREMDE_TERMINE = re.compile(
    rf"\b{_TERMIN_WORT}\s+(?:der|des|von|vom|of|in|f(?:ü|ue)r|for|beim|bei|zum|zur|um|around)\s+"
    rf"(?!{_ZEIT}|{_ZEITRAUM}|{_EIGENES}|(?:the\s+)?(?:calendar|kalender))"
    rf"|\bevents?\b.*\b(?:near|nahe|around)\s+\w+"
    rf"|\bevents?\b.*\bin\s+(?!{_ZEIT}|{_ZEITRAUM}|{_EIGENES}|the\s+(?:morning|afternoon|"
    rf"evening|calendar)|(?:the\s+)?(?:calendar|kalender))\w+", re.IGNORECASE)
_EIGENE_TERMINE = re.compile(
    rf"\b{_BESITZ}\s+{_LUECKE}{_TERMIN_WORT}|\b{_BESITZ}\s+(?:calendar|schedule|agenda)\b"
    r"|\bhab(?:e)?\s+ich\b|\bdo\s+i\s+have\b|\bf(?:ü|ue)r\s+mich\b|\bbei\s+mir\b",
    re.IGNORECASE)


def _fremd(quelle: str, roh: str) -> bool:
    """Meint *roh* trotz passender Woerter etwas anderes als den eigenen Dienst? (20.2.5)"""
    if _HILFE.search(roh) and (not _BEFEHL.search(roh) or _ANLEITUNG.search(roh)):
        return True
    if quelle == "mail":
        return bool(_TEXTARBEIT.search(roh) and not _AUS_DEM_POSTFACH.search(roh))
    if quelle == "calendar":
        return bool(_FREMDE_TERMINE.search(roh) and not _EIGENE_TERMINE.search(roh))
    return False


# "Bitte sende mir den ganzen Text von der Email xy" (13.0.1 Luna): Ein Befehl, der eine Mail
# zeigen, vorlesen oder schicken soll -- mit Bitte davor und etwas mehr Platz bis zum Mail-Wort.
_MAIL_BEFEHL = re.compile(
    r"^\s*(?:(?:bitte|please|kannst\s+du|k(?:ö|oe)nntest\s+du|can\s+you|could\s+you)\s+)?"
    r"(?:lies|lese|zeig|zeige|sende|send|schick|schicke|gib|give|show|read|open|"
    r"(?:ö|oe)ffne|kopier\w*|copy|fass|fasse)\s+(?:mir\s+|me\s+)?(?:[\w'-]+\s+){0,6}"
    rf"{_MAIL_WORT}\b",
    re.IGNORECASE,
)

# "Kannst du mir die letzte Mail vorlesen?" -- das Verb steht am Ende.
_MAIL_BITTE = re.compile(
    r"\b(?:kannst|k(?:ö|oe)nntest|w(?:ü|ue)rdest)\s+du\s+(?:mir\s+)?(?:[\w'-]+\s+){0,4}"
    rf"{_MAIL_WORT}\s+(?:[\w'-]+\s+){{0,3}}(?:vor)?(?:lesen|zeigen|schicken|senden|geben|"
    r"(?:ö|oe)ffnen|kopieren)\b",
    re.IGNORECASE,
)

# Nach einer Antwort aus dem eigenen Postfach: "lies mir die zweite vor", "zeig den ganzen
# Text", "und die Nachricht von Anna?" -- gemeint ist dieselbe Post.
_POST_FOLGE = re.compile(
    # bestimmt: "die Mail von Anna", "diese Nachricht" -- nicht "eine gute E-Mail" und nicht
    # "die Nachrichten" (Neuigkeiten)
    r"\b(?:die|der|den|dem|diese\w*|jene\w*|the|that|this)\s+(?:[\w'-]+\s+){0,2}"
    r"(?:e-?mail|mail|nachricht|message)\b(?!en)"
    r"|\b(?:die|der|den|the)\s+(?:erste|zweite|dritte|vierte|f(?:ü|ue)nfte|letzte|neueste|"
    r"oberste|untere|first|second|third|fourth|fifth|last|latest|top)\b"
    r"|\b(?:ganzen?|vollst(?:ä|ae)ndig\w*|komplett\w*|full|whole|entire)\s+"
    r"(?:text|inhalt|content|wortlaut|body)\b"
    r"|\bvor(?:lesen)?\s*[.!?]?\s*$",
    re.IGNORECASE,
)

_MUSTER = {"home": _HAUS, "storage": _LAGER, "calendar": _KALENDER, "mail": _MAIL}


READ_TOOL = {"home": "ha_states", "storage": "storage_browse", "calendar": "calendar_events",
             "mail": "mail_search"}
#: 20.4.0: Aquaticy Drive erkennt drive_fragen.py, darum steht es nicht in SOURCES.
READ_TOOL["drive"] = "drive_files"
TOOLS = {
    "drive": frozenset({"drive_files", "drive_read", "drive_get", "drive_save"}),
    "home": frozenset({"ha_states", "ha_call"}),
    "storage": frozenset({"storage_find", "storage_browse", "storage_add", "storage_edit"}),
    "calendar": frozenset({"calendar_events", "calendar_add", "calendar_edit"}),
    "mail": frozenset({"mail_search", "mail_read", "mail_draft"}),
}


NAMES = {
    "de": {"home": "Home Assistant", "storage": "die Lagerverwaltung",
           "calendar": "dein Kalender", "mail": "dein Postfach", "drive": "dein Aquaticy Drive"},
    "en": {"home": "Home Assistant", "storage": "the storage manager",
           "calendar": "your calendar", "mail": "your mailbox", "drive": "your Aquaticy Drive"},
}


WHERE = {
    "de": {"home": "Zuhause & Netz", "storage": "Zuhause & Netz",
           "calendar": "Gmail & Kalender", "mail": "Gmail & Kalender", "drive": "Aquaticy Drive"},
    "en": {"home": "Home & network", "storage": "Home & network",
           "calendar": "Gmail & Calendar", "mail": "Gmail & Calendar", "drive": "Aquaticy Drive"},
}


def own_sources(text: str) -> tuple[str, ...]:
    """Welche eigenen Dienste meint *text*? Leer = keiner (eine normale Frage)."""
    roh = " ".join(str(text or "").split())
    if not roh or len(roh) > 300:
        return ()
    treffer = []
    for quelle in SOURCES:
        if not _MUSTER[quelle].search(roh) and not (
                quelle == "mail" and (_MAIL_BEFEHL.search(roh) or _MAIL_BITTE.search(roh))):
            continue
        if _fremd(quelle, roh):
            continue
        if quelle == "home" and _HAUS_NICHT.search(roh):
            continue
        if quelle == "storage" and _LAGER_NICHT.search(roh):
            continue
        treffer.append(quelle)
    return tuple(treffer)


def followup_sources(text: str, previous: tuple[str, ...] | list[str] = ()) -> tuple[str, ...]:
    """Wie :func:`own_sources` -- und eine Folgefrage zur eigenen Post (13.0.1 Luna).

    Kam die vorige Antwort aus dem eigenen Postfach, meint "lies mir die zweite vor" oder
    "schick mir den ganzen Text" dieselbe Post. Ohne so eine vorige Antwort bleibt es eine
    normale Frage.
    """
    eigene = own_sources(text)
    if eigene or "mail" not in tuple(previous or ()):
        return eigene
    roh = " ".join(str(text or "").split())
    if not roh or len(roh) > 300:
        return ()
    return ("mail",) if _POST_FOLGE.search(roh) else ()


_MONATE = ("januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september",
           "oktober", "november", "dezember")
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december")
_ZAHLWORT = {"ein": 1, "eine": 1, "einem": 1, "einer": 1, "a": 1, "an": 1, "one": 1, "zwei": 2,
             "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9,
             "zehn": 10, "vierzehn": 14, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
             "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_WOCHENTAGE = ("montag", "dienstag", "mittwoch", "donnerstag", "freitag", "samstag", "sonntag")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_FESTTAGE = {"heiligabend": (12, 24), "weihnachten": (12, 26), "christmas": (12, 26),
             "silvester": (12, 31), "new year's eve": (12, 31), "neujahr": (1, 1),
             "new year": (1, 1)}
_DATUM = re.compile(
    r"\b(?P<iso>\d{4})-(?P<im>\d{1,2})-(?P<it>\d{1,2})\b"
    r"|(?<![\d.])(?P<t>\d{1,2})\.\s?(?P<m>\d{1,2})\.(?:\s?(?P<j>\d{4}|\d{2})\b)?(?!\d)"
    r"|\b(?P<t2>\d{1,2})(?:\.|st|nd|rd|th)?\s+(?:of\s+)?(?P<mn>" + "|".join(_MONATE + _MONTHS)
    + r")\b(?:\s+(?P<j2>\d{4}))?"
    r"|\b(?P<mn3>" + "|".join(_MONTHS)
    + r")\s+(?P<t3>\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(?P<j3>\d{4}))?")


def _monatszahl(name: str) -> int:
    return (_MONATE.index(name) if name in _MONATE else _MONTHS.index(name)) + 1


def _letztes_datum(klein: str, heute: date) -> date | None:
    """Das spaeteste Datum im Text ("am 15. Januar", "3.2.", "January 15") -- sonst None."""
    spaetestes: date | None = None
    for treffer in _DATUM.finditer(klein):
        g = treffer.groupdict()
        try:
            if g["iso"]:
                tag = date(int(g["iso"]), int(g["im"]), int(g["it"]))
            else:
                zahl = int(g["t"] or g["t2"] or g["t3"])
                monat = int(g["m"]) if g["m"] else _monatszahl(g["mn"] or g["mn3"])
                jahr = g["j"] or g["j2"] or g["j3"]
                if jahr:
                    tag = date(int(jahr) + (2000 if len(jahr) == 2 else 0), monat, zahl)
                else:
                    tag = date(heute.year, monat, zahl)
                    if tag < heute:
                        tag = date(heute.year + 1, monat, zahl)
        except ValueError:
            continue
        if tag >= heute and (spaetestes is None or tag > spaetestes):
            spaetestes = tag
    return spaetestes


def _bis_monatsende(heute: date, weiter: int = 0) -> int:
    """Tage bis zum Ende des Monats, der *weiter* Monate nach diesem liegt."""
    nummer = heute.month - 1 + weiter + 1
    ende = date(heute.year + nummer // 12, nummer % 12 + 1, 1)
    return max(1, min((ende - heute).days, 365))


def calendar_days(text: str, heute: date | None = None) -> int:
    """Wie viele Tage der Kalender zeigen soll: heute 1, morgen 2, sonst eine Woche.

    16.4.5: "Termine im Dezember" (am 19. November), "nächste Woche" und "in zwei Wochen"
    reichten vorher nur sieben Tage weit -- die gesuchten Termine fehlten.
    """
    klein = str(text or "").lower()
    if heute is None:
        from aquaticy import zeit

        heute = zeit.jetzt().date()
    # 20.2.5: "am 15. Januar", "am 3.2.", "Ende Januar", "nächsten Monat", "übernächste Woche",
    # "in 3 Monaten", "dieses Jahr", "the day after tomorrow" -- vorher gab es dafuer sieben Tage
    # (oder zwei), und die gesuchten Termine fehlten.
    tag = _letztes_datum(klein, heute)
    if tag is not None:
        return max(1, min((tag - heute).days + 1, 365))
    for name, (m, t) in _FESTTAGE.items():
        if re.search(rf"\b{re.escape(name)}\b", klein):
            fest = date(heute.year, m, t)
            fest = fest if fest >= heute else date(heute.year + 1, m, t)
            return max(1, min((fest - heute).days + 1, 365))
    monat = re.search(r"\b(?:im|in|for|during|until|bis|ende|anfang|mitte|end\s+of|early|late|"
                      r"mid)\s+(?:ende\s+|anfang\s+|mitte\s+)?("
                      + "|".join(_MONATE + _MONTHS) + r")\b", klein)
    if monat:
        nummer = _monatszahl(monat.group(1))
        jahr = heute.year if nummer >= heute.month else heute.year + 1
        ende = date(jahr + (nummer == 12), nummer % 12 + 1, 1)
        return max(1, min((ende - heute).days, 365))
    menge = re.search(r"\b(?:in|innerhalb|n(?:ä|ae)chsten|next|within)\s+(?:den\s+|der\s+|the\s+)?"
                      r"(?:n(?:ä|ae)chsten\s+|next\s+)?"
                      r"(\d{1,3}|" + "|".join(sorted(_ZAHLWORT, key=len, reverse=True)) + r")\s+"
                      r"(tag(?:e|en)?|days?|woche(?:n)?|weeks?|monat(?:e|en)?|months?)\b", klein)
    if menge:
        n = _ZAHLWORT.get(menge.group(1)) or int(menge.group(1))
        einheit = menge.group(2)
        if einheit.startswith("mon"):
            return _bis_monatsende(heute, min(n, 12))
        tage = n + 1 if einheit.startswith(("tag", "day")) else n * 7 + 7
        return max(1, min(tage, 365))
    if re.search(r"\b(?:n(?:ä|ae)chste[ns]?|kommende[ns]?)\s+jahr\b|\bnext\s+year\b", klein):
        return 365
    if re.search(r"\b(?:diese[sm]?|laufende[ns]?|this)\s+(?:jahr|year)\b|\bjahresende\b", klein):
        return max(1, (date(heute.year, 12, 31) - heute).days + 1)
    if re.search(r"\b(?:n(?:ä|ae)chste[nrs]?|kommende[nrs]?)\s+monats?\b|\bnext\s+month\b", klein):
        return _bis_monatsende(heute, 1)
    if re.search(r"\b(?:monat|month)\b", klein):
        return 31
    if re.search(r"\b(?:ü|ue)bern(?:ä|ae)chste\w*\s+woche\b|\bweek\s+after\s+next\b", klein):
        return 21 - heute.weekday()
    if re.search(r"\bday\s+after\s+tomorrow\b", klein):
        return 3
    naechster = re.search(r"\b(?:n(?:ä|ae)chsten?|kommenden|next)\s+(" + "|".join(
        _WOCHENTAGE + _WEEKDAYS) + r")\b", klein)
    if naechster:
        name = naechster.group(1)
        ziel = _WOCHENTAGE.index(name) if name in _WOCHENTAGE else _WEEKDAYS.index(name)
        # "naechsten Freitag" meint mal diesen, mal den Freitag danach -- beide sind dabei.
        return ((ziel - heute.weekday()) % 7 or 7) + 8
    if re.search(r"\b(?:n(?:ä|ae)chste|kommende)\s+woche\b|\bnext\s+week\b", klein):
        return 14 - heute.weekday()
    if re.search(r"\b(?:wochenende|weekend)\b", klein):
        return 7 - heute.weekday()
    if re.search(r"\b(?:woche|week)\b", klein):
        return 7
    if re.search(r"\b(?:(?:ü|ue)bermorgen)\b", klein):
        return 3
    if re.search(r"\b(?:morgen|tomorrow)\b", klein):
        return 2
    if re.search(r"\b(?:heute|today|tonight)\b", klein):
        return 1
    return 7


def home_domain(text: str) -> str:
    """Der Home-Assistant-Bereich, nach dem zuerst gesehen wird -- "" = Uebersicht."""
    klein = str(text or "").lower()
    for muster, bereich in (
        (r"licht|lampe|leuchte|light|lamp", "light"),
        (r"heizung|thermostat|heating|klima", "climate"),
        (r"\broll(?:laden|o|os|läden)|jalousie|\bblinds?\b|shutter", "cover"),
        (r"ventilator|\bfans?\b", "fan"),
        (r"steckdose|\bplugs?\b", "switch"),
        (r"fernseher|\btv\b", "media_player"),
        (r"staubsauger|vacuum", "vacuum"),
    ):
        if re.search(muster, klein):
            return bereich
    return ""


def missing_text(sources: tuple[str, ...] | list[str], language: str = "de") -> str:
    """Der Satz, wenn keiner der gemeinten Dienste eingerichtet ist."""
    sprache = "en" if language == "en" else "de"
    namen = [NAMES[sprache][q] for q in sources]
    orte = list(dict.fromkeys(WHERE[sprache][q] for q in sources))
    if sprache == "en":
        was = " and ".join(namen)
        wo = " and ".join(f"“{o}”" for o in orte)
        verb, es = ("aren’t", "them") if len(namen) > 1 else ("isn’t", "it")
        return (f"I can’t look that up yet: {was} {verb} connected. "
                f"You can connect {es} in Settings under {wo}. "
                "I won’t search the internet for it, because the answer is only there.")
    was = " und ".join(namen)
    wo = " und ".join(f"„{o}“" for o in orte)
    verb = "sind" if len(namen) > 1 else "ist"
    return (f"Das kann ich noch nicht nachsehen: {was[0].upper() + was[1:]} {verb} nicht "
            f"verbunden. Das geht in den Einstellungen unter {wo}. Im Internet "
            "suche ich dafür nicht, denn die Antwort steht nur dort.")


def turn_note(sources: tuple[str, ...] | list[str]) -> str:
    """Der Hinweis fuer das Modell in diesem Turn."""
    werkzeuge = ", ".join(f"`{w}`" for q in sources for w in sorted(TOOLS[q]))
    return ("[Diese Frage betrifft die eigenen Dienste des Nutzers. Nimm dafür "
            f"{werkzeuge}. Such dafür nicht im Internet -- die Antwort steht nur dort.]")

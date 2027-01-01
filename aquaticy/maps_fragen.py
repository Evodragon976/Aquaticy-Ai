"""Versteht Fragen nach Zuegen, Bussen und Wegen -- ohne Modell (21.2.0).

"Wann fährt am Berlin Hbf ein Zug nach Hamburg?", "Wie lange brauche ich von Berlin nach München zu
Fuß?", "Wie komme ich vom Alexanderplatz zum Zoo?" Heraus kommt ein :class:`Wunsch` oder None.

Lieber None als falsch: Steht in der Frage noch etwas anderes ("und was kostet das?"), ist sie fuer
ein Sprachmodell. Es hat dafuer die Werkzeuge in maps_chat.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

MAX_ZEICHEN = 220
ZUEGE = ("fern", "regional", "sbahn")

_FLAGS = re.I | re.S


def _re(muster: str) -> re.Pattern[str]:
    return re.compile(muster, _FLAGS)


@dataclass(frozen=True)
class Wunsch:
    #: "tafel" (Abfahrten an einem Ort), "bahn" (Verbindung) oder "weg" (Auto, Rad, zu Fuss).
    was: str
    von: str = ""
    nach: str = ""
    wie: str = ""  # auto, rad, fuss oder bahn
    zeit: str = ""  # "2027-01-31T14:30", deutsche Zeit
    ankunft: bool = False
    arten: tuple[str, ...] = ()  # fern, regional, sbahn, ubahn, tram, bus, faehre
    linie: str = ""  # "U5", "M10", "RE1"


_FUSS = (r"(?:per\s+)?zu\s*(?:fu(?:ß|ss)|fuesse?n?)|per\s+pedes|on\s+foot|by\s+foot|"
         r"(?:by\s+)?walking|als\s+fu(?:ß|ss)g(?:ä|ae)nger(?:in)?")
_RAD = (r"(?:mit\s+(?:de[mn]|meinem)\s+|per\s+|by\s+|on\s+(?:a|my)\s+)"
        r"(?:fahrr(?:a|ä)d(?:ern)?|rad|e-?bike|bike|bicycle)|cycling")
_AUTO = (r"(?:mit\s+(?:de[mn]|meinem|einem)\s+|per\s+|im\s+|by\s+|in\s+(?:a|my|the)\s+)"
         r"(?:auto|pkw|wagen|car)|driving")
_VERKEHR = {
    "fern": r"(?:ice|ic|ec|eurocity|intercity|fernz(?:ug|üge)|railjet|nachtzug|flixtrain)s?",
    "regional": r"(?:re|rb|regionalz(?:ug|üge)|regional-?express|regionalbahn)s?",
    "sbahn": r"s-?\s?bahn(?:en)?",
    "ubahn": r"u-?\s?bahn(?:en)?|subway|underground|metro",
    "tram": r"tram(?:bahn)?s?|stra(?:ß|ss)enbahn(?:en)?",
    "bus": r"(?:fern|nacht|schnell|flix)?bus(?:se|sen|es)?",
    "faehre": r"f(?:ä|ae)hren?|ferr(?:y|ies)",
}
_ZUG = r"z(?:ug|üge|uege|ügen)|bahn(?:en)?|trains?"
_LINIE = r"(?:[sum]|str|re|rb|x|n)\s?\d{1,3}|(?:linie|line)\s+[a-z]{0,3}\s?\d{1,3}"
_ALLE = "|".join([_LINIE, _ZUG, *_VERKEHR.values()])
_OEPNV = (r"(?:mit\s+(?:de[mnr]|einem|einer)\s+|per\s+|by\s+|on\s+the\s+|mit\s+)"
          rf"(?:{_ALLE}|(?:ö|oe)pnv|(?:ö|oe)ffis?|(?:ö|oe)ffentlichen(?:\s+verkehrsmitteln)?|"
          r"public\s+transport(?:ation)?|public\s+transit)")

#: Davon handelt die Frage dann nicht -- oder Maps kann es nicht (Preise, Fluege, Sendungen).
_ANDERES = _re(
    r"\b(?:paket\w*|brief\w*|post|sendung\w*|lieferung\w*|versand|(?:ü|ue)berweis\w*|umzug|"
    r"fl(?:u|ü)g(?!h(?:a|ä)fen)\w*|flieg\w*|fliegt|flights?|fly\w*|raketen?|schiff\w*|"
    r"kreuzfahrt\w*|segel\w*|"
    r"kost(?:et|en)|preis\w*|ticket\w*|fahrkarten?|sparpreis\w*|buch(?:e|en|ung)|cost|price|fare|"
    r"mond|mars|erde|venus|jupiter|saturn|sonne|weltall|universum|moon|sun|earth|galaxi\w*|"
    r"wurden?|waren?|gegr(?:ü|ue)ndet\w*|er(?:ö|oe)ffnet\w*|abgeschafft|entst(?:and|ehen)\w*|"
    r"founded|"
    r"invented|streik\w*|entschädigung\w*|früher|damals|jahrhundert|napoleon|römer\w*|"
    r"kalender\w*|termine?|bundesliga|spielt|film\w*|song\w*|gedicht\w*|geschichte|erfunden|"
    r"gebaut|e-?mail\w*|"
    r"programm\w*|code|excel|datei\w*|deutsch|englisch|lichtjahre?)\b")

# -- Zeit -----------------------------------------------------------------------------------------

_TAGE = {"montag": 0, "dienstag": 1, "mittwoch": 2, "donnerstag": 3, "freitag": 4, "samstag": 5,
         "sonnabend": 5, "sonntag": 6, "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
         "friday": 4, "saturday": 5, "sunday": 6}
_TEILE = {"früh": 7, "frueh": 7, "morgen": 7, "vormittag": 9, "mittag": 12, "nachmittag": 14,
          "abend": 18, "nacht": 22, "morning": 7, "noon": 12, "afternoon": 14, "evening": 18,
          "night": 22}
_UHR = _re(
    r"(?:\b(?P<wie>(?:bis\s+(?:spätestens\s+)?|spätestens\s+(?:um\s+)?|vor\s+|by\s+|before\s+))|"
    r"\b(?:so\s+)?(?:um|ab|gegen|nach|at|around|after|from)\s+)?"
    r"(?<![\w.:,])(?P<h>[01]?\d|2[0-4])(?:[:.](?P<m>[0-5]\d))?\s*"
    r"(?P<art>uhr(?:\s+(?P<m2>[0-5]?\d)(?!\d))?|[ap]\.m\.|pm\b|"
    r"am(?=\s*(?:$|[?.,]|(?:from|to|on|tomorrow|today)\b))|o'?clock)")
_UHR_KURZ = _re(r"\b(?:(?P<wie>bis|vor|by|before)|um|ab|gegen|at|after)\s+"
                r"(?P<h>[01]?\d|2[0-3])(?::(?P<m>[0-5]\d))?(?![\d.:,]|\s*(?:km|min|std|stunden))\b")
_DATUM = _re(r"\b(?:am\s+|on\s+)?(?P<t>[0-3]?\d)\.\s?(?P<m>[01]?\d)\.(?P<j>\d{4}|\d{2})?(?!\d)")
_TAG = _re(
    r"\b(?:(?P<rel>übermorgen|uebermorgen|heute|morgen(?!s)|today|tomorrow|tonight)|"
    r"(?:(?:am|an\s+diesem|diesen|nächsten|kommenden|on|this|next)\s+)?"
    rf"(?P<wtag>{'|'.join(_TAGE)}))(?:\s+(?P<teil>{'|'.join(_TEILE)}))?\b")
_AM_TEIL = _re(r"\b(?:am|in\s+der|in\s+the|at)\s+(?:frühen\s+|späten\s+|early\s+|late\s+)?"
               rf"(?P<teil>{'|'.join(_TEILE)})\b")
_JETZT = _re(r"\b(?:jetzt|gerade|sofort|(?:right\s+)?now|als\s+n(?:ä|ae)chstes|demn(?:ä|ae)chst|"
             r"gleich|noch)\b")


def _zeit(text: str, jetzt: datetime) -> tuple[str, str, bool] | None:
    """(Text ohne Zeit, ISO-Zeit oder "", ist es die Ankunft?) -- None: Die Zeit ist keine."""
    tag = stunde = None
    minute, ankunft = 0, False
    if d := _DATUM.search(text):
        jahr = int(d["j"]) + (2000 if d["j"] and len(d["j"]) == 2 else 0) if d["j"] else jetzt.year
        try:
            tag = jetzt.replace(year=jahr, month=int(d["m"]), day=int(d["t"]))
            if not d["j"] and tag.date() < jetzt.date():
                tag = tag.replace(year=jahr + 1)
        except ValueError:
            return None
        text = text[:d.start()] + " " + text[d.end():]
    if u := _UHR.search(text) or _UHR_KURZ.search(text):
        gruppen = u.groupdict()
        stunde, minute = int(u["h"]), int(u["m"] or gruppen.get("m2") or 0)
        art = str(gruppen.get("art") or "").casefold()
        if art[:1] in ("a", "p"):
            if not 1 <= stunde <= 12:
                return None
            stunde = stunde % 12 + (12 if art[0] == "p" else 0)
        ankunft = bool(u["wie"])
        text = text[:u.start()] + " " + text[u.end():]
    if t := _TAG.search(text):
        rel, teil = (t["rel"] or "").casefold(), (t["teil"] or "").casefold()
        if rel:
            vor = {"heute": 0, "today": 0, "tonight": 0, "morgen": 1, "tomorrow": 1}.get(rel, 2)
            teil = teil or ("evening" if rel == "tonight" else "")
        else:
            vor = (_TAGE[t["wtag"].casefold()] - jetzt.weekday()) % 7 or 7
        tag = jetzt + timedelta(days=vor)
        text = text[:t.start()] + " " + text[t.end():]
        if teil:
            stunde, minute = _am_teil(stunde, minute, teil)
        elif stunde is None and vor:
            stunde = 6
    if t := _AM_TEIL.search(text):
        stunde, minute = _am_teil(stunde, minute, t["teil"].casefold())
        text = text[:t.start()] + " " + text[t.end():]
    text = _JETZT.sub(" ", text)
    if tag is None and stunde is None:
        return text, "", ankunft
    if stunde is None:
        if tag is None or tag.date() == jetzt.date():
            return text, "", ankunft
        stunde = 6
    ziel = (tag or jetzt) + timedelta(days=stunde // 24)
    ziel = ziel.replace(hour=stunde % 24, minute=minute, second=0, microsecond=0)
    if tag is None and ziel < jetzt - timedelta(minutes=30):
        # "um 8 Uhr", abends gefragt: morgen frueh. "um 8" um 15 Uhr: heute Abend oder morgen --
        # das waere geraten, also morgen.
        ziel += timedelta(days=1)
    if ziel - jetzt > timedelta(days=360):
        return None
    return text, ziel.strftime("%Y-%m-%dT%H:%M"), ankunft


def _am_teil(stunde: int | None, minute: int, teil: str) -> tuple[int, int]:
    """ "abends um 8" ist 20 Uhr. Ohne Uhrzeit gilt der Anfang des Tagesteils."""
    ab = _TEILE[teil]
    if stunde is None:
        return ab, 0
    return (stunde + 12 if ab >= 14 and 1 <= stunde < 12 else stunde), minute


# -- Orte -----------------------------------------------------------------------------------------

_ARTIKEL = r"(?:(?:de[rmn]|die|das|the|einem|einer)\s+)?"
_ENDE = _re(
    r"(?:[\s,]+(?:brauche?n?|braucht|dauert|dauern|f(?:ä|ae)hr(?:t|e|st)|fahren|fahre?|lauf(?:en|"
    r"e)|"
    r"l(?:ä|ae)uft|geh(?:en|t|e)|komm(?:en|t|e)|ab|an|los|hin|ich|man|wir|du|bitte|denn|eigentlich|"
    r"genau|ungef(?:ä|ae)hr|etwa|am\s+schnellsten|am\s+besten|am\s+einfachsten|weg|unterwegs|"
    r"ankommen|sein|da|es|so|mal|please|take|get|going|arriv(?:e|es|ing)|leav(?:e|es)|depart\w*|"
    r"there|quickest|f(?:ä|ae)llt\s+aus|ohne\s+umsteigen|direkt|mit\s+umsteigen|und|müssen|muss|"
    r"will|möchte|wollen|zeig(?:en|e)?|anzeigen|auf\s+der\s+karte|on\s+the\s+map|in\s+maps|"
    r"mit\s+karte|in\s+aquaticy\s+maps))+$")
_ANFANG = _re(r"^(?:(?:de[rmn]|die|das|the|meine[rmn]?|hause)\s+)")
_HIER = _re(r"^(?:hier(?:\s+aus)?|mir(?:\s+(?:aus|zu\s*hause))?|zu\s*hause|daheim|here|home|"
            r"my\s+place|meine[rmn]?\s+(?:standort|adresse|wohnung|haus)|my\s+location|da|dort|"
            r"there|uns)$")
_KEIN_ORT = _re(
    r"\b(?:ich|du|wir|ihr|mich|dich|wann|wie|was|warum|welche[rsnm]?|wenn|weil|dass|damit|aber|"
    r"oder|nicht|kein\w*|und|i|you|we|when|how|what|why|which|if|because|but|and|or|not|is|"
    r"ist|sind|hat|haben|war|zwischen|between|wird|werden|does|do|will|dauert|brauche)\b|"
    r"[?!:;<>{}\[\]|\n]")


#: "Frankfurt (Oder)": der Fluss, nicht das Wort.
_ODER = _re(r"(?:\(|/|\ban\s+der\s+|\ba\.?\s?d\.?\s?)oder\)?")


def _ort(text: str) -> str | None:
    """Ein Ort aus einer Frage. "" heisst: von hier. None: Das ist keiner."""
    ort = " ".join(text.split()).strip(" ,.?!\"'„“”»«")
    for _ in range(4):
        kurz = _ENDE.sub("", ort).strip(" ,.?!\"'„“”»«")
        if kurz == ort:
            break
        ort = kurz
    if _HIER.match(ort):
        return ""
    ort = _ANFANG.sub("", ort)
    if ort.count("(") != ort.count(")"):
        ort = ort.strip("()")
    if not 2 <= len(ort) <= 90 or not re.search(r"[^\W\d_]{2}", ort) or (
            _KEIN_ORT.search(_ODER.sub("", ort)) or _NIRGENDS.search(ort)):
        return None
    if len(ort.split()) > 9:
        return None
    return ort


_VON_NACH = _re(
    rf"\b(?:von|vom|aus|ab|from|zwischen)\s+{_ARTIKEL}(?P<von>.+?)\s+"
    rf"(?P<wort>nach|zu(?:m|r)?|bis\s+(?:nach|zu(?:m|r)?)|bis|in\s+die|in\s+den|an\s+den|an\s+die|"
    rf"to(?:\s+the)?|und)\s+(?P<nach>.+)$")
_NACH_VON = _re(
    rf"\b(?P<wort>nach|zu(?:m|r)|to)\s+{_ARTIKEL}(?P<nach>.+?)\s+"
    rf"(?:von|vom|ab|from)\s+{_ARTIKEL}(?P<von>.+)$")
_NUR_NACH = _re(rf"\b(?P<wort>nach|zu(?:m|r)|to)\s+{_ARTIKEL}(?P<nach>.+)$")
_AN_ORT = _re(
    r"\b(?:am|an\s+der\s+(?:haltestelle|station)|an\s+der|ab|von|vom|in|im|aus|bei|from|at|in|"
    rf"(?:haltestelle|station))\s+{_ARTIKEL}(?:(?:bahnhof|haltestelle|station)\s+(?=\w))?"
    r"(?P<ort>.+?)$")

# -- Was gefragt ist ------------------------------------------------------------------------------

_HOEFLICH = _re(
    r"^(?:(?:hallo|hi|hey|moin|guten\s+(?:tag|morgen|abend)|ok(?:ay)?|hello|aquaticy|bitte|please)"
    r"[\s,!.]+)+")
_BITTE = _re(
    r"^(?:(?:kannst|könntest|koenntest|can|could)\s+(?:du|you)\s+(?:mir\s+|me\s+)?(?:bitte\s+|"
    r"mal\s+|"
    r"please\s+)*(?:sagen,?\s+|tell\s+me\s+)?|(?:ich\s+(?:will|möchte|muss|wüsste\s+gern)|"
    r"i\s+(?:want|need|would\s+like)\s+to"
    r"(?:\s+know)?|i'd\s+like\s+to(?:\s+know)?)\s+(?:wissen,?\s+)?|(?:wei(?:ß|ss)t\s+du|sag\s+mir|"
    r"sagst\s+du\s+mir|do\s+you\s+know|tell\s+me),?\s+)")
_SCHLUSS = _re(r"[\s,.!]*(?:danke(?:\s*schön)?|bitte|please|thanks|thank\s+you)?[\s?.!]*$")

_TAFEL = _re(
    rf"^(?:"
    rf"(?:um\s+wie\s?viel\s+uhr|wann|when|what\s+time)\b.*?\b(?:{_ALLE})\b|"
    rf"(?:wann|when)\s+(?:fährt|fahren|kommt|geht|does|do)\b.*\b(?:ab|los|leave)\b|"
    rf"(?:gibt\s+es|fährt|fahren|geht|kommt|is\s+there|are\s+there)\b.*?\b(?:{_ALLE})\b|"
    rf"(?:zeig(?:e|st)?\s+(?:mir\s+)?|show\s+(?:me\s+)?|such(?:e|st)?\s+(?:mir\s+)?|"
    rf"finde?\s+(?:mir\s+)?|"
    rf"welche[rn]?\s+|which\s+|what\s+|was\s+ist\s+|what's\s+|what\s+is\s+)?"
    rf"(?:die\s+|der\s+|den\s+|das\s+|eine?n?\s+|the\s+|a\s+|alle\s+|all\s+)?"
    rf"(?:n(?:ä|ae)chste[rnsm]?\s+|next\s+|direkte?\s+)*"
    rf"(?:(?:{_ALLE})(?:verbindung(?:en)?|\s+connections?)?|abfahrten?|abfahrts(?:zeiten|tafel)|"
    rf"ank(?:u|ü)nfte?|ankunftszeiten|fahrplan|departures?|arrivals?|timetable|verbindung(?:en)?)\b"
    rf")")
_WEG = _re(
    r"^(?:"
    r"wie\s+(?:lange?|viele?\s+(?:zeit|stunden|minuten|tage))\s+(?:muss|müssen|brauch(?:e|en|t|"
    r"st)?|fahr(?:e|en|t|st)?|f(?:ä|ae)hr(?:t|st)|lauf(?:e|en|t|st)?|"
    r"l(?:ä|ae)uf(?:t|st)|geh(?:e|en|t|st)?|radel\w*|komm\w*|bin|ist|sind|w(?:ä|ae)re|ben(?:ö|"
    r"oe)tig\w*)\b"
    r".*?\b(?:ich|man|wir|du|es|einer|jemand)\b|"
    r"wie\s+lange?\s+(?:dauert|dauern|geht)\s+(?:es|das|(?:(?:die|der|eine?)\s+)?"
    r"(?:auto|bahn|zug|bus|rad|fahrrad)?-?(?:fahrt|weg|strecke|reise|wanderung|fu(?:ß|ss)weg|tour|"
    r"fu(?:ß|ss)marsch))\b|"
    r"wie\s+lange?\s+(?=zu\s*fu|von\b|mit\b)|"
    r"wie\s+(?:komm(?:e|en|t|st)?|fahr(?:e|en|t)?|f(?:ä|ae)hrt|lauf(?:e|en)?|geh(?:e|en|t)?|"
    r"gelange)\s+"
    r"(?:ich|man|wir|du)\b|"
    r"(?:zeig(?:e|st)?|show|such(?:e|st)?|finde?|plane?|berechne|navigiere?|bring|gib|give|f(?:ü|"
    r"ue)hre?)"
    r"\b.*?\b(?:weg|route|strecke|wegbeschreibung|directions|way)\b|"
    r"(?:navigiere?|navigate|bring|f(?:ü|ue)hre?)\s+(?:mich|me)\b|"
    r"(?:(?:was|welche[rs]?)\s+(?:ist\s+)?|what(?:'s|\s+is)\s+)?"
    r"(?:der\s+|den\s+|die\s+|the\s+|schnellste[rn]?\s+|k(?:ü|ue)rzeste[rn]?\s+|fastest\s+|"
    r"shortest\s+)*(?:weg|route|strecke|navigation|wegbeschreibung|fu(?:ß|ss)weg|directions|"
    r"radroute)\b|"
    r"how\s+long\s+(?:does\s+it\s+take|is\s+the\s+(?:drive|walk|ride|trip|way)|"
    r"(?:do|will|would)\s+(?:i|it|we))\b|how\s+(?:do|can|would)\s+(?:i|we|you)\s+(?:get|go|drive|"
    r"walk|cycle)\b)")
_WEIT = _re(r"^(?:wie\s+(?:weit|viele\s+(?:km|kilometer))|how\s+(?:far|"
            r"many\s+(?:km|kilometers|miles)))\b")
_ABLAUF = _re(r"\b(?:ank(?:u|ü)nfte?|ankunftszeiten|arrivals?|"
              r"kommt\b.*\ban$|kommen\b.*\ban$|arrive)\b")
_ZUGFAHRT = _re(r"\b(?:zug|bahn|bus)-?(?:fahrt|reise|strecke|verbindung(?:en)?)\b")
_LAUFEN = _re(r"\b(?:laufe?n?|l(?:ä|ae)uft|wander\w*|fu(?:ß|ss)weg|fu(?:ß|ss)marsch|walk)\b")
_RADELN = _re(r"\b(?:radel\w*|radroute|cycle)\b")
_FAHREN = _re(r"\b(?:autofahrt|drive)\b")
_BIS = _re(r"^bis\b|^und$|^an\b|^in\b")
#: Ohne Start und ohne Verkehrsmittel ist "Wie komme ich zum Erfolg?" keine Frage an die Karte.
_LENKT = _re(r"^(?:navig|bring|zeig|show|such|find|plan|berechn|f(?:ü|ue)hr|gib|give)|"
             r"\b(?:weg|route|strecke|navigation|directions)\b")
_STELLE = _re(r"\d|platz|stra(?:ß|ss)e|str\.|bahnhof|hbf|flughafen|hafen|rathaus|krankenhaus|"
              r"klinik|schloss|dom\b|kirche|museum|stadion|arena|zoo|park|markt|tor\b|br(?:ü|"
              r"ue)cke|turm|"
              r"see\b|strand|allee|ring\b|weg\b|center|zentrum|haltestelle|schule|messe|"
              r"theater|station")
_NIRGENDS = _re(r"^(?:oben|unten|links|rechts|vorne?|hinten|dr(?:ü|ue)ben|hause|innen|au(?:ß|ss)en|"
                r"deutschland|europa|(?:ö|oe)sterreich|schweiz|germany|europe)\b")
_NAME = r"[^\W\d_][\w.-]+(?:\s+(?:hbf|hauptbahnhof))?"
_ZWEI = _re(rf"^(?:[^\W\d_][\w-]*\s+)?(?:(?:{_ALLE}|strecke|route|weg)(?:verbindung(?:en)?)?|"
            rf"verbindung(?:en)?|fahrplan)\s+(?P<von>{_NAME})"
            rf"(?:\s*[–—→]\s*|\s+-\s+|\s*->\s*|\s+)(?P<nach>{_NAME})$")
#: "Bad Homburg" und "New York" sind je ein Ort.
_VORN = _re(r"^(?:bad|neu|alt|sankt|st\.?|new|los|san|santa|den|la|le|gro(?:ß|ss)|klein|ober|unter|"
            r"der|die|das|des|the|"
            r"frankfurt|halle|freiburg|limburg|rothenburg|im|in|am|an|zu[mr]?|nach|von|f(?:ü|ue)r|"
            r"mit)$")


def _arten(text: str) -> tuple[str, ...]:
    return tuple(art for art, muster in _VERKEHR.items()
                 if re.search(rf"\b(?:{muster})\b", text, _FLAGS))


def erkennen(worte: str, jetzt: datetime) -> Wunsch | None:
    """Die Frage nach einem Zug, einem Bus oder einem Weg -- oder None."""
    text = " ".join(str(worte or "").split())
    if not 6 <= len(text) <= MAX_ZEICHEN or "http" in text.casefold():
        return None
    text = _HOEFLICH.sub("", text)
    text = _SCHLUSS.sub("", _BITTE.sub("", text)).strip()
    if re.search(r"[?!]\s+\S|[^\d\s]{4,}\.\s+[A-ZÄÖÜ]", text) or _ANDERES.search(text):
        return None
    ist_weg, ist_tafel, ist_weit = (bool(m.match(text)) for m in (_WEG, _TAFEL, _WEIT))
    if not (ist_weg or ist_tafel or ist_weit):
        return None
    mit_zeit = _zeit(text, jetzt)
    if mit_zeit is None:
        return None
    text, zeit, ankunft = mit_zeit
    wie = ""
    arten = _arten(text)
    for name, muster in (("fuss", _FUSS), ("rad", _RAD), ("auto", _AUTO), ("bahn", _OEPNV)):
        neu, mal = re.subn(rf"(?<!\w)(?:{muster})(?!\w)", " ", text, flags=_FLAGS)
        if mal:
            if wie:
                return None  # "zu Fuß oder mit dem Auto?": zwei Fragen
            wie, text = name, neu
    if not wie:
        wie = ("fuss" if _LAUFEN.search(text) else "rad" if _RADELN.search(text)
               else "auto" if _FAHREN.search(text) else "bahn" if _ZUGFAHRT.search(text) else "")
    text = " ".join(text.split())
    if ist_weit and not wie:
        return None  # "Wie weit ist es von A nach B?" beantwortet Aquaticy Standard.
    linie = re.search(rf"(?<!\w)(?:{_LINIE})(?!\w)", text, _FLAGS)
    wunsch = Wunsch("weg", wie=wie, zeit=zeit, ankunft=ankunft, arten=arten, linie=re.sub(
        r"^(?:linie|line)|\s", "", linie[0], flags=_FLAGS).upper() if linie else "")
    if ist_tafel and not (ist_weg and wie and wie != "bahn"):
        return _tafel(text, wunsch)
    return _weg(text, wunsch)


def _strecke(text: str) -> tuple[str, str, str] | None:
    """(von, nach, Wort dazwischen). "von" leer: von hier. None: keine Strecke."""
    if (t := _ZWEI.match(text)) and not _VORN.match(t["von"]) and not _VORN.match(t["nach"]):
        von, nach = _ort(t["von"]), _ort(t["nach"])
        return (von, nach, "nach") if von and nach else None
    for muster in (_VON_NACH, _NACH_VON, _NUR_NACH):
        if t := muster.search(text):
            teile = t.groupdict()
            von = _ort(teile["von"]) if "von" in teile else ""
            nach = _ort(teile["nach"])
            if von is not None and nach:
                return von, nach, " ".join((teile.get("wort") or "nach").casefold().split())
    return None


def _weg(text: str, wunsch: Wunsch) -> Wunsch | None:
    strecke = _strecke(text)
    if strecke is None or strecke[0].casefold() == strecke[1].casefold():
        return None
    von, nach, wort = strecke
    if _BIS.match(wort) and not wunsch.wie:
        return None  # "von Montag bis Freitag"
    if not von and not wunsch.wie and (
            not _STELLE.search(nach) if wort in ("zum", "zur")
            else not _LENKT.search(text) and (wort != "nach" or nach[:1].islower())):
        return None
    if wunsch.wie == "bahn":
        return replace(wunsch, was="bahn", von=von, nach=nach)
    return replace(wunsch, von=von, nach=nach, wie=wunsch.wie or "auto")


def _tafel(text: str, wunsch: Wunsch) -> Wunsch | None:
    wunsch = replace(wunsch, was="tafel", wie="bahn")
    kommt_an = bool(_ABLAUF.search(text))
    # "am Berlin Hbf ein Zug nach Hamburg": Vor dem Zug steht der Bahnhof, dahinter das Ziel.
    mitte = re.search(rf"\b(?:am|an|in|im|ab|von|vom|at|from)\s+(?P<ort>.+?)\s+"
                      rf"(?:(?:de[rn]|die|das|eine?n?|the|a|an)\s+)?(?:(?:n(?:ä|ae)chste[rn]?|"
                      rf"next)\s+)*"
                      rf"(?:{_ALLE})\b(?P<rest>.*)$", text, _FLAGS)
    if mitte:
        ort, ziel = _ort(mitte["ort"]), _NUR_NACH.search(mitte["rest"])
        nach = _ort(ziel["nach"]) if ziel else ""
        if ort and nach is not None and (nach or not mitte["rest"].strip(" ?.!,")
                                         or _ENDE.sub("", " " + mitte["rest"].strip()) == ""):
            return replace(wunsch, von=ort, nach=nach)
    aus = re.search(rf"\b(?:aus|from|von)\s+{_ARTIKEL}(?P<von>.+?)\s+(?:in|am|at)\s+"
                    rf"{_ARTIKEL}(?P<nach>.+)$", text, _FLAGS) if kommt_an else None
    if aus and (von := _ort(aus["von"])) and (nach := _ort(aus["nach"])):
        return replace(wunsch, was="bahn", von=von, nach=nach)
    if re.search(r"\b(?:letzte|erste)[rn]?\b|\b(?:last|first)\b", text, _FLAGS):
        return None
    if re.search(rf"\b(?:{_VERKEHR['fern']}|{_ZUG})\s*(?:nr\.?\s*)?\d{{1,5}}\b", text, _FLAGS) and (
            not _strecke(text)):
        return None  # "Wann kommt der ICE 123 an?": Einzelne Zuege verfolgt Maps nicht.
    if strecke := _strecke(text):
        von, nach, wort = strecke
        if wort == "und" and "verbindung" not in text.casefold():
            return None
        if wunsch.ankunft:
            return replace(wunsch, was="bahn", von=von, nach=nach)
        return replace(wunsch, von=von, nach=nach)
    if t := _AN_ORT.search(text):
        if re.match(rf"(?:{_ALLE})\b", text, _FLAGS) and re.search(
                r"\b(?:in|im|bei)\b", text, _FLAGS):
            return None  # "Bus fahren mit Kindern in Berlin"
        if ort := _ort(t["ort"]):
            return replace(wunsch, von=ort, ankunft=kommt_an)
        return None
    # "Abfahrten Köln Hbf", "Fahrplan Alexanderplatz"
    t = _re(r"^(?:\w+\s+)*?(?:abfahrt(?:en|szeiten|stafel)?|ank(?:u|ü)nfte?|ankunftszeiten|"
            r"fahrplan|departures?|arrivals?|timetable)\s+(?P<ort>.+)$").match(text)
    ort = _ort(t["ort"]) if t else None
    return replace(wunsch, von=ort, ankunft=kommt_an) if ort else None

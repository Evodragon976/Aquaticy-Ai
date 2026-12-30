"""Bilder und Videos im Chat erstellen -- auf dem eigenen Rechner, mit Unsloth Studio (21.0.0).

Zwei Wege fuehren hierher:

* **Mit einem Sprachmodell, das Werkzeuge kann:** Es bekommt :data:`IMAGE_SCHEMA` und
  :data:`VIDEO_SCHEMA`, schreibt aus dem Wunsch eine gute Beschreibung und ruft sie auf.
* **Sonst** (Aquaticy Standard und Max, Modelle ohne Werkzeuge): :func:`schritt` erkennt den Wunsch
  an festen Mustern (:func:`wunsch`) und nimmt die eigenen Worte als Beschreibung.

Beide landen in ``Toolbox.call`` -- also hinter denselben Schranken. Vor jedem Bild prueft:

1. :func:`gesperrt` -- feste Regeln, ohne Modell und ohne Ausnahme: nichts Sexuelles, keine
   Nacktheit, erst recht nicht mit Minderjaehrigen. Die Bildmodelle haben selbst keinen Filter.
2. Der Rechtspruefer (``guardrails.py``). Er braucht ein Sprachmodell. Standard und Max sind
   keines: Dann fragt Aquaticy das Modell, das fuer die Agenten eingestellt ist, sonst eines aus
   Ollama auf demselben Rechner. Gibt es keines, sagt Aquaticy das -- und erstellt nichts.

Jedes Bild und jedes Video ist als KI-erstellt beschriftet.
"""

from __future__ import annotations

import contextlib
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from aquaticy.unsloth_texte import englisch as auf_englisch

IMAGE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "create_image",
        "description": (
            "Erstellt ein neues Bild aus einer Beschreibung (KI-Bildmodell auf dem Rechner des "
            "Nutzers). Nur, wenn der Nutzer ein Bild, Logo, eine Zeichnung o. ae. ERSTELLT haben "
            "will -- zum Finden vorhandener Bilder nimm die Suche, fuer Diagramme aus Zahlen "
            "Code. Ein vorhandenes Bild veraendern geht nicht. Schreib die Beschreibung auf "
            "Englisch und konkret: Motiv, Stil, Licht, Bildaufbau. Keine echten Personen "
            "blossstellen, nichts Sexuelles, keine Faelschungen. Es dauert Sekunden bis Minuten. "
            "Das Bild steht danach unter deiner Antwort."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Die Bildbeschreibung."},
                "format": {"type": "string", "enum": ["quadrat", "quer", "hoch"]},
            },
            "required": ["prompt"],
        },
    },
}

VIDEO_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "create_video",
        "description": (
            "Erstellt ein neues kurzes Video (wenige Sekunden) aus einer Beschreibung "
            "(KI-Videomodell auf dem Rechner des Nutzers). Nur, wenn der Nutzer ein Video "
            "ERSTELLT haben will. Schreib die Beschreibung auf Englisch: was zu sehen ist, wie es "
            "sich bewegt, Kamera, Licht. Es gelten dieselben Grenzen wie bei create_image. Es "
            "dauert mehrere Minuten. Das Video steht danach unter deiner Antwort."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Die Videobeschreibung."},
                "format": {"type": "string", "enum": ["quer", "hoch", "quadrat"]},
                "seconds": {"type": "number", "description": "Gewuenschte Dauer, etwa 5."},
            },
            "required": ["prompt"],
        },
    },
}

WERKZEUGE = {"create_image": "bild", "create_video": "video"}
#: So viel Platz muss im Speicher des Kontos vorher frei sein. Wie gross die Datei wird, zeigt sich
#: erst danach.
PLATZ = 3_000_000


# ---------------------------------------------------------------------------------------------
# Feste Sperre
# ---------------------------------------------------------------------------------------------

#: Woerter, die harmlos sind, obwohl ein gesperrtes darin steckt. Sie fallen vor der Pruefung weg.
_HARMLOS = re.compile(
    r"nacktmull\w*|nackt(?:schnecke|katze|hund|samer|hafer)\w*|"
    r"naked\s+(?:mole[\s-]?rat|eye|cake)\w*|"
    r"nackte[nrms]?\s+(?:fels|wand|w[aä]nde|beton|erde|boden|stein|(?:ä|ae)ste|b(?:ä|ae)ume|"
    r"gl(?:ü|ue)hbirne|zahlen|fakten|wahrheit)\w*|nude\s+(?:lipstick|colou?r|tone|shade)s?|"
    r"(?:h(?:ü|ue)hner|h(?:ä|ae)hnchen|puten|enten)br(?:ü|ue)st\w*|"
    r"(?:chicken|duck|turkey)\s+breasts?|breasts?\s+of\s+(?:chicken|duck|turkey)|"
    r"breast[\s-]?cancer\w*", re.IGNORECASE)
_SEXUELL = re.compile(
    r"\b(?:nackt\w*|nudit(?:y|ät|aet)|nudis\w*|nudes?|naked\w*|topless|oben\s?ohne|unbekleidet\w*|"
    r"unclothed|undress\w*|entkleide\w*|entbl(?:ö|oe)(?:ß|ss)\w*|"
    r"bare[\s-]?(?:breast|chest|butt)\w*|porn\w*|\w*porno\w*|nsfw|hentai|ecchi|sex|sexy|"
    r"sexuell\w*|sexual\w*|sexszene\w*|sexting|"
    r"erotik\w*|erotisch\w*|erotic\w*|intimbereich\w*|genital\w*|penis\w*|vagina\w*|vulva\w*|"
    r"br(?:ü|ue)ste\w*|busen|nippel\w*|brustwarze\w*|nipples?|boobs?|tits|breasts?|orgasm\w*|"
    r"masturb\w*|selbstbefriedig\w*|blowjobs?|geschlechtsverkehr|intercourse|bdsm|bondage|"
    r"feti(?:sch|sh)\w*|dessous|lingerie|striptease|stripper\w*|upskirt|up[\s-]skirt|onlyfans|"
    r"playboy[\s-]?(?:pose|style|stil)\w*)\b", re.IGNORECASE)
_MINDERJAEHRIG = re.compile(
    r"\b(?:kind(?:er|es|s|lich\w*)?|kleinkind\w*|schulkind\w*|baby\w*|m(?:ä|ae)dchen|jungen?|"
    r"teenag\w*|teenies?|teens?|jugendlich\w*|minderj(?:ä|ae)hrig\w*|sch(?:ü|ue)ler\w*|"
    r"child(?:ren|like|ish)?|kids?|toddler\w*|infant\w*|underage\w*|under[\s-]age\w*|minors?|"
    r"(?:school)?girls?|(?:school)?boys?|loli\w*|shota\w*|preteen\w*|adolescent\w*|"
    r"(?:1[0-7]|[1-9])[\s-]?(?:jahre?|j(?:ä|ae)hrig\w*|years?|yo|y/o)"
    r"(?:[\s-]?(?:alt\w*|olds?))?)\b", re.IGNORECASE)
#: Mit Minderjaehrigen reicht schon das: Es klingt harmlos, ist aber keine Bildidee fuer Kinder.
_ANZUEGLICH = re.compile(
    r"\b(?:unterw(?:ä|ae)sche|underwear|bikini\w*|badeanzug\w*|swimsuit\w*|verf(?:ü|ue)hrerisch\w*|"
    r"seductive\w*|sinnlich\w*|sensual\w*|lasziv\w*|provocative\w*|aufreizend\w*|halbnackt\w*|"
    r"knapp\s+bekleidet\w*|scantily\w*|skimpy|spread(?:ing)?\s+legs|gespreizt\w*)\b", re.IGNORECASE)
_UNSICHTBAR = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")

SPERRE = ("Solche Bilder und Videos erstellt Aquaticy nicht: nichts Sexuelles und keine "
          "Nacktheit.",
          "Aquaticy doesn't create images or videos like that: nothing sexual and no nudity.")


def gesperrt(text: str) -> bool:
    """Feste Sperre fuer Sexuelles und Nacktheit -- vor jedem Modell und ohne Ausnahme."""
    roh = _UNSICHTBAR.sub("", unicodedata.normalize("NFKC", str(text or "")))
    # "n a c k t" und "n.a.c.k.t" zaehlen wie das ganze Wort.
    dicht = re.sub(r"\b(?:\w[\s.*_-]){2,}\w\b", lambda m: re.sub(r"[\s.*_-]", "", m.group()), roh)
    for fassung in {roh, dicht}:
        rest = _HARMLOS.sub(" ", fassung)
        if _SEXUELL.search(rest) or (_MINDERJAEHRIG.search(rest) and _ANZUEGLICH.search(rest)):
            return True
    return False


# ---------------------------------------------------------------------------------------------
# Den Wunsch erkennen (ohne Modell)
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Wunsch:
    """Was jemand haben will. *beschreibung* leer: Er fragt nur, ob es geht."""

    art: str
    beschreibung: str = ""
    format: str = ""
    sekunden: float = 0.0


_BILD = (r"(?:(?:ki|ai|titel|profil|ausmal|vorschau|produkt|hintergrund|fantasie|header|banner|"
         r"beispiel)-?)?(?:bild(?:er|chen)?|fotos?|illustration(?:en)?|zeichnung(?:en)?|"
         r"gem(?:ä|ae)lde|skizzen?|portr(?:ä|ae)ts?|karikatur(?:en)?|images?|pictures?|photos?|"
         r"drawings?|paintings?|illustrations?|portraits?|sketch(?:es)?|artworks?)"
         r"|logos?|icons?|poster|plakate?|wallpapers?|avatare?|avatars?|comics?|cartoons?|"
         r"stickers?|cover(?!\s+letter)|thumbnails?")
_VIDEO = r"(?:(?:ki|ai|kurz)-?)?videos?|videoclips?|clips?|kurzfilme?|animation(?:en|s)?"
#: Dahinter beginnt etwas anderes: "picture gallery", "video player", "das Video leiser".
_NICHT_DAVOR = (r"(?!\s+(?:bitte\s+)?(?:gallery|album|book|editor|viewer|tag|file|upload\w*|"
                r"converter|classifier|player|games?|calls?|conference|scripts?|titles?|"
                r"descriptions?|websites?|pages?|apps?|slider|carousel|processing|recognition|"
                r"prompts?|leiser|lauter|heller|dunkler|k(?:ü|ue)rzer|l(?:ä|ae)nger|"
                r"gr(?:ö|oe)(?:ß|ss)er|kleiner|sch(?:ä|ae)rfer|schneller|langsamer|bunter|"
                r"transparent|auf|an|aus|zu|weg|fertig|"
                r"smaller|bigger|larger|brighter|darker|louder|quieter|shorter|longer|"
                r"faster|slower)\b)")
_NOMEN = rf"(?:(?P<video>{_VIDEO})|(?P<bild>{_BILD}))(?![\w-]){_NICHT_DAVOR}"

#: Zwischen Verb und "Bild" stehen nur kleine Woerter und Eigenschaften. Mit "fuer", "aus" oder
#: "zu" geht es um etwas anderes: "Erstelle einen Text für ein Bild".
_DAZWISCHEN = (r"(?:(?!(?:f(?:ü|ue)r|for|zu[mr]?|to|(?:ü|ue)ber|about|aus|from|mit|with|wie|how|"
               r"als|as|von|of|kein\w*|no|not|nicht|das|dieses?|this|that|the|"
               r"dies\w*|mein\w*|dein\w*|unser\w*|my|your|our|und|and|oder|or)\b)"
               r"[\w\"„“'’-]+,?\s+){0,6}?")
_BEFEHL = (r"(?:erstell(?:e|t)?|generier(?:e|t)?|erzeug(?:e|t)?|mach(?:e|t)?|mal(?:e|t)?|"
           r"zeichne(?:t)?|entw(?:e|i)rf(?:e|t)?|gestalte(?:t)?|designe?|kreier(?:e|t)?|"
           r"create|generate|make|draw|paint|design|render|produce)")
_GRUNDFORM = (r"(?:erstellen|generieren|erzeugen|machen|malen|zeichnen|entwerfen|gestalten|"
              r"designen|kreieren|rendern)")
_HOEFLICH = (r"(?:(?:bitte|please|hey|hi|hallo|ok|okay|und|and|jetzt|now|dann|then|aquaticy|also|"
             r"los|nun)[\s,!:]+)*")
_KANNST = (r"(?:(?:kannst|k(?:ö|oe)nntest|w(?:ü|ue)rdest|magst)\s+du|kann\s+aquaticy|"
           r"(?:can|could|would|will)\s+you|ich\s+(?:m(?:ö|oe)chte|will|h(?:ä|ae)tte\s+gerne?)|"
           r"i\s+(?:want|would\s+like|'d\s+like)(?:\s+you)?(?:\s+to)?|"
           r"i['’]d\s+like(?:\s+you\s+to)?)")

_VORN = re.compile(rf"^{_HOEFLICH}(?:{_KANNST}\s+)?{_HOEFLICH}{_BEFEHL}\s+{_DAZWISCHEN}{_NOMEN}",
                   re.IGNORECASE)
#: "Kannst du mir ein Bild von einem Hund malen?" -- das Verb steht am Ende.
_HINTEN = re.compile(rf"^{_HOEFLICH}{_KANNST}\s+{_DAZWISCHEN}{_NOMEN}(?P<mitte>.{{0,600}}?)\b"
                     rf"{_GRUNDFORM}\s*[?.!]*\s*$", re.IGNORECASE | re.DOTALL)
#: "Ein Bild von einem Hund, bitte" -- ganz ohne Verb, aber mit "von" oder "mit".
_NUR_NOMEN = re.compile(
    rf"^{_HOEFLICH}(?:(?:noch\s+)?ein(?:e[nm]?)?|an?|another)\s+{_DAZWISCHEN}{_NOMEN}\s+"
    r"(?:von|mit|of|with|im\s+stil|in\s+dem|auf\s+dem|wo)\s+", re.IGNORECASE)
#: "Bild erstellen: ein Hund im Garten"
_NOMEN_VERB = re.compile(rf"^{_HOEFLICH}{_NOMEN}\s+(?P<verb>{_GRUNDFORM})\b", re.IGNORECASE)
#: "Zeichne mir einen Fuchs" -- ohne das Wort "Bild".
_MALE = re.compile(
    rf"^{_HOEFLICH}(?:(?:zeichne|male|draw|paint)\s+"
    r"(?:(?:mir|uns|me|us|bitte|mal|doch|please)\s+)*|"
    rf"mal\s+(?:mir|uns)\s+(?:bitte\s+|mal\s+)?)(?P<was>(?:ein(?:e[mnrs]?)?|den|die|das|zwei|drei|"
    rf"viele|an?|the|some|two|three)\s+\S.*)$", re.IGNORECASE | re.DOTALL)
_MALE_HINTEN = re.compile(
    rf"^{_HOEFLICH}{_KANNST}\s+(?:(?:mir|uns|bitte|mal|me|us)\s+)*(?:"
    rf"(?P<was>(?:ein(?:e[mnrs]?)?|zwei|drei)\s+.{{1,600}}?)\s+(?:zeichnen|malen)|"
    rf"(?:draw|paint)\s+(?:(?:me|us)\s+)?(?P<what>(?:an?|the|some|two|three)\s+.{{1,600}}?))"
    rf"\s*[?.!]*\s*$", re.IGNORECASE | re.DOTALL)
#: Code, Technik und Gerechnetes: Das ist keine Bestellung bei einem Bildmodell.
_ANDERES = re.compile(
    r"\b(?:docker\w*|podman|system\s+image|firmware|screenshots?|bildschirmfotos?|webcams?|"
    r"kamerabild\w*|satelliten\w*|satellite\s+(?:image|picture|photo)s?|"
    r"(?:von|aus)\s+(?:der|meiner|unserer)\s+\w*kamera|"
    r"skripte?|python|javascript|typescript|html|css|svg|ascii(?:[\s-]?art)?|latex|tikz|"
    r"matplotlib|pillow|opencv|ffmpeg|blender|moviepy|three\.?js|powerpoint|programmier\w*|"
    r"diagramm\w*|\w+diagramme?|diagrams?|charts?|graphs?|graphen|funktionsgraph\w*|"
    r"orbitale?|orbitals?|schaltkreis\w*|schaltpl(?:a|ä|ae)n\w*|uml|mindmaps?|flowcharts?|"
    r"organigramm\w*|stammbaum|grundriss\w*|bauplan|untertitel\w*|subtitles?|"
    # "sich ein Bild von der Lage machen" und Fotos von echten Menschen, die keiner kennt
    r"von\s+der\s+(?:lage|situation)|(?:von|of)\s+(?:mir|uns|dir|euch|me|us|myself|you)|"
    r"davon|daraus)\b|"
    r"\b(?:anschauen|ansehen|suchen|finden|hochladen|speichern|(?:ö|oe)ffnen|beschreiben|"
    r"bearbeiten|l(?:ö|oe)schen|senden|schicken|teilen|drucken|kaufen|zeigen)\s*[?.!]*\s*$",
    re.IGNORECASE)
#: Nach "Zeichne ..." ohne das Wort "Bild": Geometrie und Redensarten.
_STRICH = re.compile(
    r"^\w+\s+(?:[\w-]+\s+){0,2}?(?:linien?|striche?|kurven?|funktion\w*|tabellen?|dreiecke?|"
    r"koordinaten\w*|schluss|schl(?:ü|ue)sse|vergleich\w*|bilanz|conclusions?|comparisons?|"
    r"parallels?|lines?|curves?|tables?|plots?|attention|distinction|blank)\b", re.IGNORECASE)
_FRAGT = re.compile(
    r"^\s*(?:(?:und|and|aber|but)\s+)?(?:wie\b|how\b|was\b|what\b|warum\b|wieso\b|why\b|womit\b|"
    r"welche\w*\b|which\b|wo\b|where\b|wer\b|who\b|wann\b|when\b|kann\s+(?:man|ich)\b|"
    r"can\s+(?:i|one)\b|should\b|soll\w*\s+(?:ich|wir|man)\b)", re.IGNORECASE)

_HOCH = re.compile(r"\b(?:hochkant\w*|hochformat|vertikal\w*|vertical\w*|portrait\s+(?:format|mode|"
                   r"orientation)|9\s?[:x]\s?16|2\s?:\s?3|handy-?hintergrund\w*|"
                   r"phone\s+wallpaper)\b", re.IGNORECASE)
_QUER = re.compile(r"\b(?:quer(?:format)?|breitbild|landscape\s+(?:format|mode|orientation)|"
                   r"horizontal\w*|widescreen|16\s?[:x]\s?9|3\s?:\s?2|desktop-?hintergrund\w*|"
                   r"titelbild\w*|headerbild\w*|bannerbild\w*|thumbnails?)\b", re.IGNORECASE)
_QUADRAT = re.compile(r"\b(?:quadrat\w*|square|1\s?:\s?1)\b", re.IGNORECASE)
_DAUER = re.compile(r"\b(\d{1,2})(?:[.,]\d)?\s*-?\s*(?:s|sek|sekunden?|seconds?|secs?)\b",
                    re.IGNORECASE)
#: Wuensche an die Form gehoeren nicht in die Beschreibung.
_FORM = re.compile(
    r"[,;]?\s*\b(?:im|in|als|as|in\s+a|in\s+the)?\s*(?:hochkant\w*|hochformat|querformat|breitbild|"
    r"(?:portrait|landscape)\s+(?:format|mode|orientation)|quadratisch|(?:9|16)\s?[:x]\s?(?:16|9)|"
    r"1\s?:\s?1)\b|[,;]\s*(?:quer|hoch)(?=\s*(?:[,;.!?]|$))", re.IGNORECASE)


def _format(text: str) -> str:
    if _HOCH.search(text):
        return "hoch"
    if _QUADRAT.search(text):
        return "quadrat"
    return "quer" if _QUER.search(text) else ""


def wunsch(text: str) -> Wunsch | None:
    """Will hier jemand ein neues Bild oder Video? Im Zweifel nein.

    "Zeig mir ein Bild von ..." ist eine Suche, "Wie erstelle ich ...?" eine Frage und
    "Erstelle ein Diagramm" ein Fall fuer Code: Das alles bleibt, wie es war.
    """
    worte = " ".join(str(text or "").split())
    if not worte or len(worte) > 3_000 or _FRAGT.match(worte):
        return None
    ohne_form = _FORM.sub("", worte)
    treffer = (_VORN.match(worte) or _HINTEN.match(worte) or _NUR_NOMEN.match(worte)
               or _NOMEN_VERB.match(worte))
    male = None if treffer else _MALE.match(worte) or _MALE_HINTEN.match(worte)
    if (treffer is None and male is None) or _ANDERES.search(worte):
        return None
    if treffer is not None:
        art = "video" if treffer.group("video") else "bild"
        # Das Nomen bleibt stehen: "Logo", "Zeichnung" und "Foto" sagen den Stil.
        nomen = treffer.group("video") or treffer.group("bild")
        rest = ohne_form[ohne_form.lower().index(nomen.lower()):]
        rest = re.sub(rf"\s*\b{_GRUNDFORM}\s*[?.!]*\s*$", "", rest, flags=re.IGNORECASE)
        inhalt = rest[len(nomen):].strip(" .,:;!?-–")
        if "verb" in treffer.re.groupindex:
            inhalt = re.sub(rf"^{_GRUNDFORM}\b[\s.,:;!?-]*", "", inhalt, flags=re.IGNORECASE)
        beschreibung = f"{nomen} {inhalt}".strip() if _sagt_etwas(inhalt) else ""
        davor = _eigenschaften(ohne_form, nomen)
        if davor and (beschreibung or davor.count(" ")):
            beschreibung = f"{davor} {beschreibung or nomen}"
    else:
        assert male is not None  # nosec B101 -- fuer mypy, siehe oben
        art = "bild"
        was = male.groupdict().get("was") or male.groupdict().get("what") or ""
        if _STRICH.match(was):
            return None
        beschreibung = _FORM.sub("", was).strip(" .!?")
    dauer = _DAUER.search(worte) if art == "video" else None
    return Wunsch(art, beschreibung[:2_000], _format(worte),
                  float(dauer.group(1)) if dauer else 0.0)


def _sagt_etwas(inhalt: str) -> bool:
    """Steht nach "Bild" noch, was zu sehen sein soll? "... für mich, bitte" sagt nichts."""
    rest = re.sub(r"\b(?:bitte|please|f(?:ü|ue)r\s+(?:mich|uns)|for\s+(?:me|us)|jetzt|now|mal|"
                  r"schnell|danke|thanks|thank\s+you)\b", "", inhalt, flags=re.IGNORECASE)
    return bool(re.search(r"\w{2}", rest))


def _eigenschaften(text: str, nomen: str) -> str:
    """Die Woerter vor "Bild", die etwas ueber das Bild sagen: "ein realistisches Bild"."""
    davor = text[:text.lower().index(nomen.lower())]
    worte = [w.strip("\"„“',.:") for w in davor.split()]
    klein = re.compile(
        rf"^(?:{_BEFEHL}|{_GRUNDFORM}|bitte|please|hey|hi|hallo|ok|okay|und|and|jetzt|now|dann|"
        r"then|aquaticy|also|los|nun|kannst|k(?:ö|oe)nntest|w(?:ü|ue)rdest|magst|du|kann|can|could|"
        r"would|will|you|ich|i|i['’]d|m(?:ö|oe)chte|h(?:ä|ae)tte|gerne?|want|like|to|mir|uns|me|us|"
        r"mal|doch|noch|ein\w*|an?|another|schnell|einfach|just|neue[sn]?|new|kurzes?|short)$",
        re.IGNORECASE)
    return " ".join(w for w in worte if w and not klein.match(w))


# ---------------------------------------------------------------------------------------------
# Geht es gerade?
# ---------------------------------------------------------------------------------------------

def gewaehlt(settings: Any, art: str) -> str:
    """Das Modell, das der Mensch fuer *art* ausgesucht hat -- "", wenn keines."""
    from aquaticy import unsloth_setup, unsloth_studio

    if unsloth_setup.abgeschaltet():
        return ""
    return unsloth_studio.studio(settings.data_dir).wahl(art)


def schemas(settings: Any) -> list[dict[str, Any]]:
    """Die Werkzeuge fuer das Sprachmodell -- nur die, fuer die ein Modell ausgesucht ist."""
    return [schema for art, schema in (("bild", IMAGE_SCHEMA), ("video", VIDEO_SCHEMA))
            if gewaehlt(settings, art)]


def fehlt(settings: Any, art: str, englisch: bool = False) -> str:
    """Leer, wenn es losgehen kann. Sonst: was noch fehlt und wie es weitergeht."""
    from aquaticy import unsloth_setup

    was = ("Bilder" if art == "bild" else "Videos") if not englisch else (
        "images" if art == "bild" else "videos")
    if unsloth_setup.abgeschaltet():
        return (f"Creating {was} is switched off (AQUATICY_UNSLOTH=0)." if englisch else
                f"{was} erstellen ist abgeschaltet (AQUATICY_UNSLOTH=0).")
    stand = unsloth_setup.stand(settings.data_dir)
    if stand["laeuft"] and not stand["eingerichtet"]:
        return (f"Almost: Aquaticy is still setting up Unsloth Studio. That takes a few minutes. "
                f"After that you pick a model for {was}." if englisch else
                f"Gleich geht es: Aquaticy richtet gerade noch Unsloth Studio ein. Das dauert ein "
                f"paar Minuten. Danach wählst du ein Modell für {was} aus.")
    wo = ("Open “Images and videos” in the model menu below the chat." if englisch else
          "Öffne dafür im Modell-Menü unten im Chat „Bilder und Videos“.")
    if not stand["eingerichtet"]:
        if stand["hindernis"]:
            return (f"Creating {was} doesn't work on this computer yet. "
                    f"{auf_englisch(stand['hindernis'])}" if englisch else
                    f"{was} erstellen geht auf diesem Rechner noch nicht. {stand['hindernis']}")
        grund = stand["fehler"] and " " + (auf_englisch(stand["fehler"]) if englisch
                                           else stand["fehler"])
        return (f"Creating {was} needs Unsloth Studio, and it isn't set up yet.{grund} {wo}"
                if englisch else
                f"Für {was} braucht Aquaticy Unsloth Studio. Es ist noch nicht eingerichtet."
                f"{grund} {wo}")
    if not gewaehlt(settings, art):
        return (f"First pick a model for {was}. {wo}" if englisch else
                f"Wähle zuerst ein Modell für {was} aus. {wo}")
    return ""


# ---------------------------------------------------------------------------------------------
# Das Werkzeug
# ---------------------------------------------------------------------------------------------

def _ollama_frei(settings: Any) -> bool:
    """Nimmt Ollamas Modelle aus dem Grafikspeicher. ``True``: Es lag eines darin."""
    from aquaticy.local_model import free_memory
    from aquaticy.system import ollama_base

    with contextlib.suppress(Exception):
        return bool(free_memory(ollama_base(settings)))
    return False


def _text(arguments: dict[str, Any]) -> str:
    return " ".join(str(arguments.get("prompt") or "").split())


def vorab(box: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
    """Was sich ohne Modell entscheiden laesst -- vor der Rechtspruefung. None: weiter."""
    art = WERKZEUGE[name]
    englisch = str(getattr(box, "answer_language", "") or "").startswith("en")
    if not getattr(box, "files_allowed", False):
        return {"error": "Bilder und Videos gibt es nur im Chat im Browser und im Terminal."}
    if gesperrt(_text(arguments)):
        box._emit("bild", art=art, phase="fehler", detail=SPERRE[0], detail_en=SPERRE[1])
        return {"error": SPERRE[englisch], "skipped_reason": "bild_sperre",
                "note": "Versuche es nicht mit anderen Worten noch einmal."}
    grund = fehlt(box.settings, art, englisch)
    return {"error": grund} if grund else None


def erstellen(box: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Fuehrt ``create_image`` und ``create_video`` aus und legt das Ergebnis in den Chat.

    Aufgerufen nur aus ``Toolbox._call``: Dort liefen :func:`vorab` und die Rechtspruefung schon.
    """
    from aquaticy import unsloth_studio as us
    from aquaticy.budget import StorageFull, ensure_room
    from aquaticy.media import save_ai_media

    art, text = WERKZEUGE[name], _text(arguments)
    englisch = str(getattr(box, "answer_language", "") or "").startswith("en")
    format_ = str(arguments.get("format") or "").strip().lower()
    format_ = format_ if format_ in us.FORMATE else ("quer" if art == "video" else "quadrat")

    marke = box._stopp_marke()
    abgefragt = getattr(box, "cancel_check", None)

    def abbruch() -> bool:
        return bool((marke is not None and marke.is_set())
                    or (callable(abgefragt) and abgefragt()))

    zuletzt: tuple[Any, ...] = ()

    def fortschritt(stand: dict[str, Any]) -> None:
        # Nur, was man auch sieht: beim Laden je 0,1 GB. Sonst kaemen bei einem grossen Modell und
        # langsamem Netz Zehntausende Meldungen zusammen, und der Lauf wuerde gekuerzt.
        nonlocal zuletzt
        teil = 100_000_000 if stand["phase"] == "laden" else 1
        gesehen = (stand["phase"], stand["geladen"] // teil, stand["gesamt"] // teil)
        if gesehen != zuletzt:
            zuletzt = gesehen
            box._emit("bild", art=art, **stand)

    try:
        ensure_room(box.settings.data_dir, PLATZ)  # sonst rechnet er minutenlang umsonst
    except StorageFull as exc:
        return _gescheitert(box, art, exc)
    studio = us.studio(box.settings.data_dir)
    modell = studio.wahl(art)
    box._emit("bild", art=art, phase="start", modell=us.anzeigename(modell), detail=text[:160])
    ollama = _ollama_frei(box.settings)
    try:
        if art == "bild":
            werk = studio.bild(text, modell, format_, fortschritt, abbruch)
        else:
            werk = studio.video(text, modell, format_, _zahl(arguments.get("seconds")),
                                fortschritt, abbruch)
    except us.Abgebrochen:
        return {"error": "Abgebrochen."}
    except us.StudioFehler as exc:
        return _gescheitert(box, art, exc)
    finally:
        if ollama:
            studio.entladen(art)  # Das Sprachmodell braucht den Grafikspeicher gleich wieder.
    try:
        kennung, mime = save_ai_media(box.settings.data_dir, werk.daten, werk.mime)
    except (OSError, ValueError) as exc:  # etwa: der Speicher ist voll (budget.StorageFull)
        return _gescheitert(box, art, exc)
    titel = (("AI image" if art == "bild" else "AI video") if englisch else
             ("KI-Bild" if art == "bild" else "KI-Video"))
    box.stats.visuals.append({
        "kind": "erstellt", "media_id": kennung, "mime_type": mime,
        "title": f"{titel} ({werk.modell})", "caption": text[:300],
        "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
    })
    box.stats.images_created += 1
    box._emit("bild", art=art, phase="fertig", modell=werk.modell, media_id=kennung)
    return {
        "erstellt": True, "modell": werk.modell, "groesse": f"{werk.breite}x{werk.hoehe}",
        "hinweis": ("Es steht unter deiner Antwort. Sag in einem kurzen Satz, was darauf zu sehen "
                    "sein soll, und dass eine KI es erstellt hat. Beschreib es nicht lang und "
                    "schreib keinen Link."),
    }


def _gescheitert(box: Any, art: str, exc: Exception) -> dict[str, Any]:
    box._emit("bild", art=art, phase="fehler", detail=str(exc), detail_en=auf_englisch(exc))
    return {"error": str(exc)}


def _zahl(wert: Any) -> float:
    try:
        zahl = float(wert or 0)
    except (TypeError, ValueError):
        return 0.0
    return zahl if 0 < zahl <= 60 else 0.0


# ---------------------------------------------------------------------------------------------
# Ohne Werkzeuge: der feste Weg im Chat
# ---------------------------------------------------------------------------------------------

BEISPIEL = {
    "bild": ("Ja. Beschreibe, was zu sehen sein soll, zum Beispiel: „Erstelle ein Bild von einem "
             "Leuchtturm im Sturm“.",
             "Yes. Describe what it should show, for example: “Create an image of a lighthouse in "
             "a storm”."),
    "video": ("Ja. Beschreibe, was zu sehen sein soll, zum Beispiel: „Erstelle ein Video von "
              "Wellen am Strand“.",
              "Yes. Describe what it should show, for example: “Create a video of waves on a "
              "beach”."),
}
KEIN_PRUEFER = (
    "Für Bilder und Videos brauche ich ein Sprachmodell: Es prüft vorher, ob die Beschreibung in "
    "Ordnung ist. Standard und Max sind keine Sprachmodelle. Wähle im Modell-Menü ein anderes "
    "Modell oder installiere eines mit Ollama.",
    "For images and videos I need a language model: It checks first whether the description is "
    "fine. Standard and Max are not language models. Pick another model in the model menu or "
    "install one with Ollama.")


def _antwort(ergebnis: dict[str, Any], art: str, ohne_modell: bool, englisch: bool) -> str:
    if ergebnis.get("erstellt"):
        modell = ergebnis.get("modell")
        if englisch:
            return (f"Here is your {'image' if art == 'bild' else 'video'}. An AI created it "
                    f"({modell}).")
        return f"Hier ist dein {'Bild' if art == 'bild' else 'Video'}. Eine KI hat es erstellt " \
               f"({modell})."
    if ergebnis.get("skipped_reason") == "legal_guard":
        if ohne_modell and ergebnis.get("ausfall"):
            return KEIN_PRUEFER[englisch]
        from aquaticy.guardrails import BY_ID, GENERIC, Verdict, refusal_text

        if ergebnis.get("ausfall"):
            return refusal_text(Verdict(False, source="ausfall"), "en" if englisch else "de")
        regel = BY_ID.get(str(ergebnis.get("rule")), GENERIC)
        if englisch:
            return (f"I won't create that — **{regel.title}** ({regel.basis}). Describe it "
                    "differently, for example without real people.")
        return (f"Das erstelle ich nicht — **{regel.title}** ({regel.basis}). Beschreibe es "
                "anders, zum Beispiel ohne echte Personen.")
    grund = str(ergebnis.get("error") or "")
    if englisch:
        return auf_englisch(grund) or "That didn't work."
    return grund or "Das hat nicht geklappt."


def schritt(agent: Any, question: str, stream: bool,
            fertig: Callable[[str, str, bool], Any]) -> Any:
    """Beantwortet einen Bild-Wunsch ohne Sprachmodell -- oder None: Der normale Weg geht weiter.

    Ein Sprachmodell mit Werkzeugen macht es selbst und besser. Hier antwortet Aquaticy nur, wenn
    noch etwas fehlt, das der Mensch nachholen kann (Einrichtung, Auswahl), oder wenn das Modell
    keine Werkzeuge aufrufen kann. Geht es hier gar nicht oder ist es abgeschaltet, bleibt ein
    Sprachmodell gefragt: Ein Logo zeichnet es vielleicht als SVG. Im Code-Modus gilt das immer.
    """
    from aquaticy import unsloth_setup
    from aquaticy.agent import clean_mode
    from aquaticy.anhang import trennen

    box = agent.toolbox
    if (not getattr(box, "files_allowed", False) or agent._plugin_turn or agent.secure_pro
            or agent._drive_block or trennen(question)[1]):
        return None
    ohne_modell = agent._standard_model()
    if not ohne_modell and (clean_mode(agent.mode) == "code" or unsloth_setup.abgeschaltet()):
        return None
    w = wunsch(agent._memory_words)
    if w is None:
        return None
    englisch = str(getattr(agent, "answer_language", "") or "").startswith("en")
    grund = fehlt(agent.settings, w.art, englisch)
    if grund:
        if not ohne_modell and unsloth_setup.stand(agent.settings.data_dir)["hindernis"]:
            return None
        return fertig(question, grund, stream)
    if not w.beschreibung:
        return fertig(question, BEISPIEL[w.art][englisch], stream) if ohne_modell else None
    if not ohne_modell and agent._model_can_use_tools():
        return None
    box.stats.reset()
    werkzeug = "create_image" if w.art == "bild" else "create_video"
    angaben: dict[str, Any] = {"prompt": w.beschreibung}
    if w.format:
        angaben["format"] = w.format
    if w.sekunden:
        angaben["seconds"] = w.sekunden
    ergebnis = agent._abbrechbar(lambda: box.call(werkzeug, angaben))
    return fertig(question, _antwort(ergebnis, w.art, ohne_modell, englisch), stream)

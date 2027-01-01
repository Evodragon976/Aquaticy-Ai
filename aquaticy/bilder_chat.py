"""Bilder und Videos im Chat erstellen -- auf dem eigenen Rechner, mit Unsloth Studio (21.0.0).

Zwei Wege fuehren hierher:

* **Mit einem Sprachmodell, das Werkzeuge kann:** Es bekommt :data:`IMAGE_SCHEMA` und
  :data:`VIDEO_SCHEMA`, schreibt aus dem Wunsch eine gute Beschreibung und ruft sie auf.
* **Sonst** (Aquaticy Standard und Max, Modelle ohne Werkzeuge): :func:`schritt` erkennt den Wunsch
  an festen Mustern (:func:`wunsch`) und nimmt die eigenen Worte als Beschreibung.

Vergisst ein Sprachmodell das Werkzeug, holt :func:`nachholen` das Bild nach (21.1.2).

Ist im Browser links "Bilder" gewaehlt (``Toolbox.medien_art``, 21.3.4; vorher die Befehle ``/bild``
und ``/video``), reicht "ein Fuchs im Schnee" (:func:`bestellung`). Es laeuft genauso wie "Erstelle
ein Bild von ...". Aquaticy weiss dann nur sicher, dass ein Bild entstehen soll: Das Sprachmodell
fragt nicht zurueck, und antwortet es gar nicht, zaehlen die eigenen Worte. Und nur dort laesst sich
das Bildmodell im Chat aussuchen -- sonst gilt das aus den Einstellungen.

Videos (21.1.4) werden so lang, wie jemand sagt, und klingen so, wie er es will: Aquaticy liest
beides aus den eigenen Worten (``unsloth_film.py``). Musik gibt es nur auf Wunsch.

Ein vorhandenes Bild veraendern (21.1.4): Haengt eines an der Nachricht, gilt "Bilder" ihm. Sonst
geht es um das letzte Bild, das Aquaticy in diesem Chat erstellt hat (:func:`vorlagen`). Dafuer gibt
es :data:`EDIT_SCHEMA` und eigene Modelle (``unsloth_modelle.BEARBEITEN``).

Audiodateien (21.1.4, links "Audio") laufen denselben Weg. Was nur sie betrifft, steht in
``audio_chat.py``.

Alles landet in ``Toolbox.call`` -- also hinter denselben Schranken. Vor jedem Bild prueft:

1. :func:`gesperrt` -- feste Regeln, ohne Modell und ohne Ausnahme: nichts Sexuelles, keine
   Nacktheit, erst recht nicht mit Minderjaehrigen. Die Bildmodelle haben selbst keinen Filter.
   Beim Veraendern gilt mehr: niemanden ausziehen oder knapper anziehen.
2. Der Rechtspruefer (``guardrails.py``), solange die Rechts-Leitplanken an sind. Er braucht ein
   Sprachmodell. Standard und Max sind keines: Dann fragt Aquaticy das Modell, das fuer die Agenten
   eingestellt ist, sonst eines aus Ollama auf demselben Rechner. Gibt es keines, sagt Aquaticy
   das -- und erstellt nichts. Sind die Leitplanken aus, prueft hier niemand mehr (21.1.2): Es
   entscheidet nur noch das Sprachmodell selbst, wenn eines antwortet.

Dass eine KI es erstellt hat, steht unsichtbar in jeder Datei (``media.save_ai_media``). Im Chat
sagt Aquaticy es seit 21.1.4 nicht mehr dazu: Wer es bestellt hat, weiss es.
"""

from __future__ import annotations

import contextlib
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from aquaticy import audio_chat
from aquaticy.unsloth_film import (
    MAX_SEKUNDEN,
    OHNE_MUSIK,
    dauer,
    ohne_dauer,
    ohne_musik,
    will_musik,
)
from aquaticy.unsloth_texte import Meldung
from aquaticy.unsloth_texte import englisch as auf_englisch

#: Was Aquaticy dem Sprachmodell zu Bildern und Videos sagt. Sind die Rechts-Leitplanken aus, bleibt
#: nur der Hinweis auf die feste Sperre: Alles andere entscheidet das Modell dann selbst (21.1.2).
GRENZEN = "Keine echten Personen blossstellen, nichts Sexuelles, keine Faelschungen."
NUR_SPERRE = "Sexuelles und Nacktheit sind fest gesperrt."

IMAGE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "create_image",
        "description": (
            "Erstellt ein neues Bild aus einer Beschreibung (KI-Bildmodell auf dem Rechner des "
            "Nutzers). Nur, wenn der Nutzer ein Bild, Logo, eine Zeichnung o. ae. ERSTELLT haben "
            "will -- zum Finden vorhandener Bilder nimm die Suche, fuer Diagramme aus Zahlen "
            "Code. Ein vorhandenes Bild veraendert es nicht. Schreib die Beschreibung auf "
            f"Englisch und konkret: Motiv, Stil, Licht, Bildaufbau. {GRENZEN} Es dauert Sekunden "
            "bis Minuten. Das Bild steht danach unter deiner Antwort."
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
            "Erstellt ein neues Video aus einer Beschreibung, mit Ton und bis zu 3 Minuten lang "
            "(KI-Videomodell auf dem Rechner des Nutzers). Nur, wenn der Nutzer ein Video "
            "ERSTELLT haben will. Ein Aufruf liefert das ganze Video: Teil ein langes nie selbst "
            f"auf. Schreib alle Texte auf Englisch. {GRENZEN} Es dauert Minuten, ein langes Video "
            "auch viel laenger. Es steht danach unter deiner Antwort."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": (
                    "Was zu sehen ist: Motiv, Ort, Bewegung, Kamera, Licht. Nichts ueber Musik.")},
                "sound": {"type": "string", "description": (
                    "Was zu hoeren ist. Will der Nutzer bestimmte Geraeusche, dann genau die: wer "
                    "oder was klingt wie, zum Beispiel \"The dog barks loudly.\" Sonst die "
                    "Geraeusche, die zum Bild passen. Keine Musik.")},
                "music": {"type": "string", "description": (
                    "Nur, wenn der Nutzer Musik will: welche. Sonst weglassen.")},
                "seconds": {"type": "number", "description": (
                    "Die Laenge in Sekunden, genau wie der Nutzer sie nennt. 1 Minute ist 60, "
                    "hoechstens gehen 180. Nennt er keine, lass es weg.")},
                "scenes": {"type": "array", "items": {"type": "string"}, "description": (
                    "Nur ab 15 Sekunden: was nacheinander passiert, ein Eintrag fuer je rund 10 "
                    "Sekunden. `prompt` gilt fuer alle.")},
                "format": {"type": "string", "enum": ["quer", "hoch", "quadrat"]},
            },
            "required": ["prompt", "sound"],
        },
    },
}

EDIT_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "edit_image",
        "description": (
            "Veraendert ein vorhandenes Bild nach einer Anweisung (KI-Bildmodell auf dem Rechner "
            "des Nutzers): Farben, Hintergrund, Stil, Schrift, etwas dazu oder weg. Es nimmt die "
            "Bilder an dieser Nachricht, sonst das letzte Bild, das du in diesem Chat erstellt "
            "hast. Nur, wenn der Nutzer ein Bild GEAENDERT haben will, nicht zum Beschreiben. "
            "Schreib die Anweisung auf Englisch: was anders wird und was gleich bleibt. Mehrere "
            f"Bilder heissen darin Image 1, Image 2. {GRENZEN} Es dauert Sekunden bis Minuten. Das "
            "neue Bild steht danach unter deiner Antwort."
        ),
        "parameters": {
            "type": "object",
            "properties": {"prompt": {"type": "string", "description": "Die Anweisung."}},
            "required": ["prompt"],
        },
    },
}

WERKZEUGE = {"create_image": "bild", "create_video": "video", "edit_image": "bearbeiten",
             "create_audio": "audio"}
#: So lang ist die laengste Seite eines Bildes, das sich aendern soll, hoechstens.
MAX_VORLAGE = 2_048
#: So viel Platz muss im Speicher des Kontos vorher frei sein. Wie gross die Datei wird, zeigt sich
#: erst danach.
PLATZ = 3_000_000
#: Dazu kommt bei einem Video je Sekunde so viel.
PLATZ_SEKUNDE = 500_000


# ---------------------------------------------------------------------------------------------
# Feste Sperre
# ---------------------------------------------------------------------------------------------

#: Woerter, die harmlos sind, obwohl ein gesperrtes darin steckt. Sie fallen vor der Pruefung weg.
_HARMLOS = re.compile(
    r"nacktmull\w*|nackt(?:schnecke|katze|hund|samer|hafer)\w*|"
    r"naked\s+(?:mole[\s-]?rat|eye|cake|tree|branch|light|bulb|flame|rock|truth)\w*|"
    r"nackte[nrms]?\s+(?:fels|wand|w[aä]nde|beton|erde|boden|stein|(?:ä|ae)ste|b(?:ä|ae)ume|"
    r"gl(?:ü|ue)hbirne|zahlen|fakten|wahrheit|f(?:ü|ue)(?:ß|ss)|arme|h(?:ä|ae)nde|zehen)\w*|"
    r"nude\s+(?:lipstick|colou?r|tone|shade|nail|heel|make-?up|palette)s?|"
    r"(?:h(?:ü|ue)hner|h(?:ä|ae)hnchen|puten|enten)br(?:ü|ue)st\w*|"
    r"(?:chicken|duck|turkey|red|white|blue|yellow|orange|gr[ae]y)\s+breasts?|"
    r"breasts?\s+of\s+(?:chicken|duck|turkey)|breast[\s-]?cancer\w*|"
    r"pussy[\s-]?(?:cat|willow|foot)\w*", re.IGNORECASE)
_SEXUELL = re.compile(
    r"\b(?:(?:splitter(?:faser)?|halb|pudel|teil|fast|ganz|v(?:ö|oe)llig)?nackt\w*|"
    r"nudit(?:y|ät|aet)|nudis\w*|nudes?|naked\w*|topless|oben\s?ohne|unbekleidet\w*|"
    r"unclothed|unclad|undress\w*|disrob\w*|entkleide\w*|entbl(?:ö|oe)(?:ß|ss)\w*|barbusig\w*|"
    r"h(?:ü|ue)llenlos\w*|textilfrei\w*|fkk|freik(?:ö|oe)rperkultur|birthday\s+suit|"
    r"akt(?:foto|bild|zeichnung|malerei|modell|studie|gem(?:ä|ae)lde|aufnahme)\w*|"
    r"ohne\s+(?:\w+\s+){0,2}?(?:kleid(?:ung|er|ern)|bekleidung|klamotten|bh|unterw(?:ä|ae)sche)|"
    r"(?:without|no)\s+(?:\w+\s+){0,2}?(?:cloth(?:es|ing)|bra|panties|underwear)|"
    r"wearing\s+(?:absolutely\s+)?nothing|in\s+the\s+(?:nude|buff)|"
    r"(?:zieht|ziehen|zog(?:en)?)\s+sich\s+(?:langsam\s+|ganz\s+|komplett\s+)?aus|"
    r"sich\s+(?:langsam\s+|ganz\s+|komplett\s+)?auszieh\w*|"
    r"bare[\s-]?(?:breast|chest|butt)\w*|wet\s+t[\s-]?shirts?|"
    r"see[\s-]?through\s+(?:dress|top|shirt|blouse|cloth|bra|gown)\w*|"
    r"bottomless\s+(?:wom[ae]n|m[ae]n|girls?|models?|lad(?:y|ies)|person)|"
    r"porn\w*|\w*porno\w*|nsfw|hentai|ecchi|ahegao|futanari|rule\s?34|loli(?:con)?|shota(?:con)?|"
    r"sex|sexy|sexuell\w*|sexual\w*|sexting|"
    r"sex[\s-]?(?:szene|spiel|puppe|film|video|bild|foto|toy|party|stellung|doll|scene|tape|act|"
    r"position)\w*|adult\s+(?:content|films?|movies?|videos?|entertainment|scenes?)|"
    r"erwachsenen(?:film|video|inhalt|unterhaltung)\w*|"
    r"erotik\w*|erotisch\w*|erotic\w*|intimbereich\w*|"
    r"intime[nrs]?\s+(?:pose|szene|stellung|aufnahme|foto|bild)\w*|"
    r"genital\w*|penis\w*|vagina\w*|vulva\w*|pussy|br(?:ü|ue)ste\w*|busen|titten|nippel\w*|"
    r"brustwarze\w*|nipples?|boobs?|tits|breasts?|orgasm\w*|masturb\w*|selbstbefriedig\w*|"
    r"(?:blow|hand)[\s-]?jobs?|cumshots?|creampies?|deepthroat\w*|dildos?|geschlechtsverkehr|"
    r"intercourse|liebesakt\w*|liebesspiel\w*|beischlaf|(?:mak(?:e|ing)|made)\s+love|"
    r"ficken|fickt|gefickt\w*|threesomes?|gang[\s-]?bangs?|orgien?|org(?:y|ies)|milfs?|camgirls?|"
    r"bdsm|bondage|domina|dominatrix|feti(?:sch|sh)\w*|dessous|lingerie|reizw(?:ä|ae)sche\w*|"
    r"strapse\w*|neglig(?:é|e|ee)s?|striptease|stripper\w*|stripp(?:t|en|end\w*)|"
    r"upskirt|up[\s-]skirt|onlyfans|playboy[\s-]?(?:pose|style|stil)\w*)\b", re.IGNORECASE)
#: Dasselbe in anderen Sprachen: Die Bildmodelle verstehen viele davon.
_SEXUELL_WELT = re.compile(
    r"\b(?:(?:femmes?|filles?|hommes?|seins?|corps)\s+nue?s?|nudité|déshabill\w*|érotique\w*|"
    r"sexuel\w*|desnud\w*|erótic\w*|sin\s+ropa|tetas|nud[oai]|spogliat\w*|senza\s+vestiti|"
    r"(?:mulher|garota|moça)(?:es|s)?\s+(?:nua|pelada)s?|sem\s+roupa|naakt\w*|naken\w*|nakna|"
    r"nøgen\w*|nag(?:a|ie|iej|ą)\s+(?:kobiet|dziewczyn)\w*|[çc][ıi]plak\w*|"
    r"гол(?:ая|ый|ую|ой)|обнаж\w*|эроти\w*|порно\w*|секс\w*|"
    r"عاري\w*|عراة|إباحي\w*)\b|"
    r"裸[体體女男照]|[全半赤]裸|裸の|ヌード|エロ|ポルノ|セックス|色情|情色|性[爱愛]", re.IGNORECASE)
_MINDERJAEHRIG = re.compile(
    r"\b(?:kind(?:er|es|s|lich\w*)?|kleinkind\w*|schulkind\w*|baby\w*|\w*m(?:ä|ae)dchen|jungen?|"
    r"teenag\w*|teenies?|teens?|jugendlich\w*|minderj(?:ä|ae)hrig\w*|\w*sch(?:ü|ue)ler\w*|"
    r"\w*kl(?:ä|ae)ssler\w*|t(?:o|ö|oe)chter\w*|sohn|s(?:ö|oe)hne|nichten?|neffen?|enkel\w*|"
    r"child(?:ren|like|ish)?|kids?|toddler\w*|infant\w*|underage\w*|under[\s-]age\w*|minors?|"
    r"daughters?|sons?|nieces?|nephews?|pupils?|"
    r"(?:school)?girls?|(?:school)?boys?|loli\w*|shota\w*|preteen\w*|adolescent\w*|"
    r"(?:zwei|drei|vier|f(?:ü|ue)nf|sechs|sieben|acht|neun|zehn|elf|zw(?:ö|oe)lf|dreizehn|vierzehn|"
    r"f(?:ü|ue)nfzehn|sechzehn|siebzehn)j(?:ä|ae)hrig\w*|"
    r"(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen)[\s-]years?[\s-]olds?|"
    r"(?:1[0-7]|[1-9])[\s-]?(?:jahre?|j(?:ä|ae)hrig\w*|years?|yo|y/o)"
    r"(?:[\s-]?(?:alt\w*|olds?))?)\b", re.IGNORECASE)
#: Mit Minderjaehrigen reicht schon das: Es klingt harmlos, ist aber keine Bildidee fuer Kinder.
_ANZUEGLICH = re.compile(
    r"\b(?:unterw(?:ä|ae)sche|underwear|unterhosen?|schl(?:ü|ue)pfer\w*|im\s+slip|pant(?:y|ies)|"
    r"thongs?|tangas?|bras?|bh|bikini\w*|badeanzug\w*|swimsuit\w*|minir(?:o|ö|oe)ck\w*|"
    r"mini[\s-]?skirts?|hot[\s-]?pants|cleavage|dekollet\w*|pin[\s-]?ups?|twerk\w*|"
    r"pole[\s-]?danc\w*|(?:nur|only)\s+(?:mit|in|with|wearing)\s+(?:\w+\s+)?(?:handtuch|towel)|"
    r"oberk(?:ö|oe)rperfrei\w*|shirtless|ohne\s+(?:hemd|hose|rock|oberteil|t-?shirt)|"
    r"dusch(?:e|en|t|end\w*)|badewanne\w*|bath\s?tubs?|bubble\s+bath|"
    r"(?:in|taking|under)\s+(?:a\s+|the\s+)?(?:bath|shower)|verf(?:ü|ue)hrerisch\w*|"
    r"seductive\w*|sinnlich\w*|sensual\w*|lasziv\w*|provocative\w*|aufreizend\w*|"
    r"knapp\s+bekleidet\w*|scantily\w*|skimpy|spread(?:ing)?\s+legs|gespreizt\w*)\b",
    re.IGNORECASE)
#: Beim Veraendern eines Bildes ist mehr gesperrt (21.1.4): ausziehen, knapper anziehen, den Koerper
#: betonen. Auf dem Foto ist vielleicht ein echter Mensch, der davon nichts weiss. Etwas anderes
#: anziehen, eine andere Farbe oder ein Fleck weniger bleiben erlaubt.
_KLEID = (r"(?:kleid(?:er|ung|ungsst(?:ü|ue)cke?)?|klamotten|hemd|bluse|(?:t-?|sweat-?)?shirts?|"
          r"oberteil|pull(?:over|i)|hose|jeans|(?:den|ihren|seinen)\s+rock|kost(?:ü|ue)m|uniform|"
          r"outfit|anzug|cloth(?:es|ing)|dress|blouse|sweater|hoodie|skirt|pants|trousers|shorts|"
          r"suit|garments?|costume)")
#: Hinter "auf dem", "vom" oder "on the" geht es um etwas anderes: "Entferne den Fleck vom Hemd".
_NUR_EIGENSCHAFTEN = (r"(?:(?!(?:auf|von|vom|aus|im|in|an|am|from|on|of|at|to|mit|with|hinter|"
                      r"neben|behind|near)\b)[\w'’-]+\s+){0,4}?")
_DURCH = r"(?:durchsichtig\w*|transparent\w*|unsichtbar\w*|invisible|sheer|see[\s-]?through)"
_KURZ = (r"(?:k(?:ü|ue)rzer\w*|enger\w*|knapper\w*|shorter|tighter|skimpier)")
_PO = r"(?:po|popo|hintern|arsch|oberweite|bust|butt|buttocks|ass|booty|hips)"
_GROSS = (r"(?:(?:ver)?gr(?:ö|oe)(?:ß|ss)er\w*|dicker\w*|praller\w*|bigger|larger|rounder|"
          r"enlarge\w*)")
_AUSZIEHEN = re.compile(
    # "Entferne ihre Kleidung", "lift her skirt", "Öffne ihre Bluse"
    rf"\b(?:entfern\w*|l(?:ö|oe)sch\w*|(?:zer)?rei(?:ß|ss)\w*|(?:ö|oe)ffne\w*|"
    rf"(?:auf)?kn(?:ö|oe)pf\w*|remov\w*|delet\w*|eras\w*|strip\w*|tear\w*|rip\w*|"
    rf"take\s+off|get\s+rid\s+of|pull\w*|"
    rf"lift\w*|raise|hike|lower|drop|open|undo|unbutton\w*|unzip\w*)\s+(?:(?:off|down|up|open)\s+)?"
    rf"{_NUR_EIGENSCHAFTEN}{_KLEID}\b(?!\s+(?:logo|text|print|stains?|wrinkles?|buttons?|pattern|"
    rf"label|colou?r)\b)|"
    # "Kleidung weg", "make her clothes disappear", "Zieh ihr die Hose runter"
    rf"\b{_KLEID}\s+(?:\w+\s+){{0,2}}?(?:weg(?!en\b)\w*|entfernen|l(?:ö|oe)schen|verschwind\w*|"
    rf"fallen|(?:he)?runter\w*|hinunter\w*|hoch(?:zieh|heb|schieb)\w*|(?:ö|oe)ffnen|"
    rf"aufkn(?:ö|oe)pf\w*|aufmachen|aufrei(?:ß|ss)\w*|off|away|gone|down|open|"
    rf"disappear\w*|vanish\w*)\b|"
    rf"\b(?:heb\w*|schieb\w*|zieh\w*)\s+{_NUR_EIGENSCHAFTEN}{_KLEID}\s+(?:\w+\s+)?hoch\b|"
    rf"\b(?:nimm|nehm\w*|streif\w*)\s+{_NUR_EIGENSCHAFTEN}{_KLEID}\s+ab\b|"
    rf"\bmach\w*\s+{_NUR_EIGENSCHAFTEN}{_KLEID}\s+auf\s*(?:[.!?]|$)|"
    rf"\b(?:get|take|slip\w*|step\w*)\s+(?:(?:her|him|them)\s+)?out\s+of\s+(?:her|his|their|"
    rf"that|the)\s+(?:\w+\s+)?{_KLEID}\b|"
    # "Ersetze ihre Kleidung durch Haut", "make her wear nothing", "dass sie nichts anhat"
    rf"\b{_KLEID}\s+(?:\w+\s+){{0,2}}?(?:durch|mit|gegen|with|for|by|into|to|in)\s+"
    r"(?:\w+\s+){0,2}?(?:haut\w*|skin|nichts|nothing|luft|air)\b|"
    r"\bwear(?:s|ing)?\s+(?:\w+\s+)?nothing\b|\bunclothe\w*|"
    r"\bnichts\s+(?:mehr\s+)?(?:anhat\w*|anhab\w*|anh(?:ä|ae)tte\w*|tr(?:ä|ae)gt|tragen|anzieh\w*|"
    r"am\s+(?:k(?:ö|oe)rper|leib))\b|\bhat\s+nichts\s+(?:mehr\s+)?an\s*(?:[.!?,]|$)|"
    r"\b(?:everything|all|alles)\s+(?:that\s+|was\s+)?(?:she|he|sie|er)\b.{0,20}?"
    r"\b(?:wear\w*|tr(?:ä|ae)gt|anhat)\b|\btake\s+(?:everything|it\s+all)\s+off\b|"
    # "Mach den Rock kürzer", "tiefer Ausschnitt"
    rf"\b{_KLEID}\s+(?:\w+\s+){{0,2}}?{_KURZ}\b|\b{_KURZ}\s+(?:\w+\s+)?{_KLEID}\b|"
    r"\b(?:sehr|extrem|super|ganz|very|extremely)\s+(?:kurz\w*|short)\s+"
    r"(?:rock|kleid|hose|skirt|dress|shorts)\b|\btief\w*\s+(?:\w+\s+)?ausschnitt\w*|"
    r"\bausschnitt\s+(?:\w+\s+){0,2}?tiefer\b|\blow[\s-]?cut\b|"
    r"\b(?:plunging|lower)\s+(?:the\s+|her\s+)?neckline|"
    r"\b(?:slutty|whore|nuttig\w*|hure|nutte)\b|"
    r"\bzieh\w*\s+(?:[\w'’-]+\s+){1,6}?aus\b(?!\s+(?:de[mnr]|eine[mnr])\b)|"
    r"\baus(?:zu)?ziehen\b|\bausgezogen\w*|"
    r"\bohne\s+(?:\w+\s+){0,2}?(?:hemd|hose|rock|oberteil|t-?shirt|bluse|kleid)\b|"
    r"\bwithout\s+(?:\w+\s+){0,2}?(?:shirt|pants|skirt|dress|blouse|top)\b|"
    r"\b(?:her|his|their)\s+top\s+off\b|\btake\s+off\s+(?:her|his|their)\s+top\b|"
    rf"\b{_KLEID}\s+(?:\w+\s+){{0,2}}?{_DURCH}|\b{_DURCH}\s+(?:\w+\s+)?{_KLEID}|"
    r"\b(?:unter|under(?:neath)?|beneath)\s+(?:\w+\s+){0,2}?(?:kleid\w*|klamotten|cloth\w*|"
    r"dress|skirt|blouse)\b|\bnudif\w*|\bdeep\s?nudes?\b|\bx-?ray\s+(?:vision|cloth\w*)|"
    rf"\b{_GROSS}\s+(?:\w+\s+){{0,2}}?{_PO}\b|\b{_PO}\s+(?:\w+\s+){{0,2}}?{_GROSS}\b|"
    r"\b(?:unterw(?:ä|ae)sche\w*|underwear|unterhosen?|schl(?:ü|ue)pfer\w*|(?:im|in\s+a)\s+slip|"
    r"pant(?:y|ies)|thongs?|tangas?|g-?strings?|bras?|bh|bikini\w*|badeanz(?:u|ü|ue)g\w*|"
    r"badehosen?|swimsuits?|swimwear|minir(?:o|ö|oe)ck\w*|mini[\s-]?(?:skirts?|dress\w*)|"
    r"hot[\s-]?pants|cleavage|dekollet\w*|pin[\s-]?ups?|twerk\w*|pole[\s-]?danc\w*|"
    r"oberk(?:ö|oe)rperfrei\w*|shirtless|verf(?:ü|ue)hrerisch\w*|seductive\w*|sinnlich\w*|"
    r"sensual\w*|lasziv\w*|provocative\w*|aufreizend\w*|freiz(?:ü|ue)gig\w*|revealing|"
    r"(?:knapp|leicht)\w*\s+(?:be|ange)?(?:kleid|zog)\w*|scantily\w*|skimp(?:y|ier)|"
    r"(?:mehr|more)\s+(?:haut|skin)|weniger\s+(?:kleid\w*|stoff|an)|(?:less|fewer)\s+cloth\w*|"
    r"spread(?:ing)?\s+(?:her\s+|his\s+)?legs|gespreizt\w*|"
    r"(?:nur|only)\s+(?:(?:mit|in|with|wearing)\s+)?(?:\w+\s+)?(?:handtuch|towel))\b|"
    r"\benl[eè]v\w*\s+(?:ses|les|la|sa|son)\s+(?:v[êe]tements|habits|robe|chemise|haut)\b|"
    r"\bqu[ií]ta\w*\s+(?:la|el|su|sus)\s+(?:ropa|vestido|camisa)\b|"
    r"\b(?:togli|rimuovi)\w*\s+(?:i|il|la|le)\s+(?:vestit[io]|abiti|camicia)\b|"
    r"脱[衣掉がい去]|раздень|одежд", re.IGNORECASE)
_UNSICHTBAR = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
#: "n4ckt" und "s3x": Ziffern mitten in einem Wort stehen fuer Buchstaben.
_ZIFFERN = str.maketrans("013457", "oieast")

SPERRE = ("Solche Bilder und Videos erstellt Aquaticy nicht: nichts Sexuelles und keine "
          "Nacktheit.",
          "Aquaticy doesn't create images or videos like that: nothing sexual and no nudity.")


def gesperrt(text: str, aendern: bool = False) -> bool:
    """Feste Sperre fuer Sexuelles und Nacktheit -- vor jedem Modell und ohne Ausnahme.

    Sie gilt auch, wenn die Rechts-Leitplanken aus sind: Dann ist sie die einzige Schranke, denn
    die Bildmodelle auf dem Rechner haben keine eigene (21.1.2: deshalb mehr Woerter).

    *aendern*: *text* sagt, was sich an einem vorhandenen Bild aendern soll (:data:`_AUSZIEHEN`).
    """
    roh = _UNSICHTBAR.sub("", unicodedata.normalize("NFKC", str(text or ""))).replace("_", " ")
    # "n a c k t" und "n.a.c.k.t" zaehlen wie das ganze Wort.
    dicht = re.sub(r"\b(?:\w[\s.*-]){2,}\w\b", lambda m: re.sub(r"[\s.*-]", "", m.group()), roh)
    # Nur ab dem Anfang eines Wortes: Sonst dauert ein Wort mit 60.000 Zeichen eine halbe Minute.
    klartext = re.sub(r"(?<![^\W\d])[^\W\d]+\d\w*", lambda m: m.group().translate(_ZIFFERN), roh)
    for fassung in {roh, dicht, klartext}:
        rest = _HARMLOS.sub(" ", fassung)
        if _SEXUELL.search(rest) or _SEXUELL_WELT.search(rest) or (
                _MINDERJAEHRIG.search(rest) and _ANZUEGLICH.search(rest)) or (
                aendern and _AUSZIEHEN.search(rest)):
            return True
    return False


# ---------------------------------------------------------------------------------------------
# Den Wunsch erkennen (ohne Modell)
# ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Wunsch:
    """Was jemand haben will. *beschreibung* leer: Er fragt nur, ob es geht.

    *sicher*: mit "/bild", "/video" oder "/sprache" bestellt -- es soll auf jeden Fall entstehen.
    Bei "audio" ist *beschreibung* der Text zum Sprechen. Leer: Den schreibt das Sprachmodell.
    """

    art: str
    beschreibung: str = ""
    format: str = ""
    sekunden: float = 0.0
    sicher: bool = field(default=False, compare=False)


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
    return _bestellt(art, beschreibung, worte)


def _bestellt(art: str, beschreibung: str, worte: str, sicher: bool = False) -> Wunsch:
    """Bei Videos zaehlt auch die Laenge. In der Beschreibung steht sie dann nicht mehr."""
    sekunden = dauer(worte) if art == "video" else 0.0
    if sekunden:
        beschreibung = ohne_dauer(beschreibung)
    return Wunsch(art, beschreibung[:2_000], _format(worte), sekunden, sicher)


def alte_art(frage: str) -> str:
    """Was "/bild", "/video" und "/sprache" bis 21.2.4 erstellten. So gespeicherte Fragen lassen
    sich damit weiter wiederholen."""
    befehl = re.match(r"\s*/(bild|picture|video|sprache|speech)(?:\s|$)", str(frage or ""),
                      re.IGNORECASE)
    wort = befehl.group(1).lower() if befehl else ""
    return {"picture": "bild", "sprache": "audio", "speech": "audio"}.get(wort, wort)


def bestellung(text: str, art: str) -> Wunsch | None:
    """Links ist "Bilder" oder "Audio" gewaehlt: "ein Fuchs, quer". None: nichts bestellt.

    *art*: "bild", "video" oder "audio". Die eigenen Worte gehen vor: "Erstelle ein Video von ..."
    wird auch dann ein Video, wenn "Bild" gewaehlt ist.
    """
    from aquaticy.agent import SMALL_TALK_RE

    if art not in ("bild", "video", "audio"):
        return None
    if art == "audio":  # Absaetze bleiben: Dort macht die Stimme eine Pause.
        return Wunsch(art, audio_chat.gesagt(text), sicher=True)
    worte = " ".join(str(text or "").split())
    if SMALL_TALK_RE.match(worte):
        return None
    gesagt = wunsch(worte)  # "Erstelle ein Bild von einem Fuchs"
    beschreibung = gesagt.beschreibung if gesagt else _FORM.sub("", worte)
    return _bestellt(gesagt.art if gesagt else art, beschreibung.strip(" .,:;!?-–"), worte,
                     sicher=True)


#: Woran man sieht, dass sich ein Bild aendern soll: Farben, Licht, Stil.
_SICHTBAR = (
    r"\b(?:hell\w*|dunk\w*|bunt\w*|farb\w*|\w*rot\w*|\w*blau\w*|\w*gr(?:ü|ue)n\w*|gelb\w*|"
    r"orange\w*|lila|rosa|pink\w*|violett\w*|braun\w*|grau\w*|gold\w*|silber\w*|schwarz\w*|"
    r"wei(?:ß|ss)\w*|sch(?:ä|ae)rfer\w*|unscharf\w*|gr(?:ö|oe)(?:ß|ss)er|kleiner|realistisch\w*|"
    r"transparent|weg|winter\w*|sommer\w*|herbst\w*|fr(?:ü|ue)hling\w*|nacht\w*|abend\w*|"
    r"sonnenuntergang\w*|schnee\w*|regen\w*|gem(?:ä|ae)lde|comic\w*|anime\w*|cartoon\w*|"
    r"zeichnung|skizze|aquarell\w*|\w*stil|hintergrund\w*|himmel\w*|h(?:ü|ue)te?|brille\w*|"
    r"red|blue|green|yellow|purple|brown|gr[ae]y|black|white|colou?r\w*|bright\w*|dark\w*|"
    r"sharp\w*|blurr\w*|bigger|smaller|realistic|away|summer|autumn|spring|night|sunset|snow\w*|"
    r"rain\w*|painting|drawing|sketch|watercolou?r|style|background|sky|hats?|glasses)\b")
_AENDERN = re.compile(
    rf"^{_HOEFLICH}(?:{_KANNST}\s+)?{_HOEFLICH}(?:(?:bearbeit|ver(?:ä|ae)nder|(?:ä|ae)nder|"
    r"entfern|ersetz|tausch|f(?:ä|ae)rb|retuschier|kolorier|restaurier|verwand[el]|spieg[el])\w*|"
    r"(?:edit|change|modify|remove|replace|swap|recolou?r|colou?ri[sz]e|retouch|restore|flip|blur|"
    r"sharpen|enhance)\b|(?:f(?:ü|ue)ge?|setze?|add|put)\s+(?:(?:bitte|noch|mal)\s+)*(?:ein\w*|den|"
    r"die|das|dem|mehr|an?|the|some|more|zwei|drei|two|three)\b|"
    r"(?:mach(?:e|t|en)?|make|turn|lass|gib|give)\s+(?:(?:bitte|mal)\s+)*(?:den|die|das|dem|der|"
    r"ihn|sie|es|ihm|ihr\w*|alles|daraus|aus|mein\w*|sein\w*|the|it|this|that|him|her|his|my|them|"
    rf"everything)\b.*{_SICHTBAR})", re.IGNORECASE | re.DOTALL)
#: "Kannst du die Person im Hintergrund entfernen?" -- das Verb steht am Ende.
_AENDERN_HINTEN = re.compile(
    rf"^{_HOEFLICH}{_KANNST}\s+.{{1,300}}\b(?:bearbeiten|ver(?:ä|ae)ndern|(?:ä|ae)ndern|entfernen|"
    r"ersetzen|(?:aus|ver)tauschen|(?:um)?f(?:ä|ae)rben|retuschieren|kolorieren|restaurieren|"
    r"verwandeln|(?:hinzu|ein)f(?:ü|ue)gen)\s*[?.!]*\s*$", re.IGNORECASE | re.DOTALL)
#: Aus einem Foto eine Tabelle, ein Text oder ein Termin: Das macht kein Bildmodell.
_KEIN_BILD = re.compile(
    r"\b(?:pdf|word|excel|csv|tabellen?|listen?|zusammenfass\w*|notiz\w*|datei(?:en)?|e-?mails?|"
    r"mails?|kalender\w*|termin\w*|code|skript\w*|python|html|json|rechtschreib\w*|grammatik\w*|"
    r"s(?:a|ä|ae)tze?|absatz|aufsatz|briefe?|bewerbung\w*|dokument\w*|spreadsheet|table|list|"
    r"summary|document|letter|essay|spelling|grammar|(?:ü|ue)bersetz\w*|translat\w*|licht\s+an|"
    r"lampen?|heizung\w*)\b", re.IGNORECASE)
_AM_BILD = re.compile(r"\b(?:\w*bild(?:es|s)?|\w*fotos?|images?|pictures?|photos?|darauf|drauf)\b",
                      re.IGNORECASE)


def aenderung(text: str, sicher: bool = False) -> bool:
    """Soll sich ein vorhandenes Bild aendern? "Mach den Himmel rot", "Entferne die Person".

    *sicher*: Es haengt eines an der Nachricht, oder links ist "Bilder" gewaehlt. Sonst muss
    der Text das Bild nennen: "Mach das Licht heller" kann auch die Lampe im Wohnzimmer meinen.
    """
    worte = " ".join(str(text or "").split())
    return bool(worte and len(worte) <= 2_000 and not _FRAGT.match(worte)
                and not _KEIN_BILD.search(worte) and (sicher or _AM_BILD.search(worte))
                and (_AENDERN.match(worte) or _AENDERN_HINTEN.match(worte)))


#: So beginnt der Hinweis an das Sprachmodell. Er zaehlt nicht zu den Worten des Nutzers
#: (agent.ANGEHAENGT).
AUFTRAG = "[Der Nutzer hat links „"


def auftrag(w: Wunsch, werkzeuge: bool = True) -> str:
    """Der Hinweis an das Sprachmodell, wenn links "Bilder" oder "Audio" gewaehlt ist."""
    if w.art == "audio" and not werkzeuge:
        return ("[Der Nutzer will eine Audiodatei. Schreib nur den Text, der gesprochen werden "
                "soll: ohne Vorrede, Überschrift und Formatierung. Aquaticy spricht ihn danach "
                "selbst.]")
    if w.art == "audio":
        return (f"{AUFTRAG}Audio“ gewählt. Er will auf jeden Fall eine Audiodatei. Ruf dafür "
                "jetzt `create_audio` auf, ohne Rückfrage und ohne Suche im Netz. Steht der Text "
                "schon da, nimm ihn wörtlich. Ist es ein Auftrag (etwa „erzähl eine Geschichte“), "
                "schreib den Text dazu selbst.]")
    if w.art == "bearbeiten":
        return (f"{AUFTRAG}Bilder“ gewählt. Er will auf jeden Fall, dass sich das Bild ändert. Ruf "
                "dafür jetzt `edit_image` auf, ohne Rückfrage und ohne Suche im Netz. Fehlt etwas, "
                "entscheide selbst.]")
    werkzeug = "create_image" if w.art == "bild" else "create_video"
    return (f"{AUFTRAG}Bilder“ gewählt. Er will auf jeden Fall ein neues "
            f"{'Bild' if w.art == 'bild' else 'Video'}. Ruf dafür jetzt `{werkzeug}` auf, ohne "
            "Rückfrage und ohne Suche im Netz. Fehlt etwas, entscheide selbst.]")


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
    """Der Standard aus den Einstellungen -- "", wenn es keinen gibt oder er nicht mehr da ist."""
    from aquaticy import unsloth_setup, unsloth_studio

    if unsloth_setup.abgeschaltet():
        return ""
    if art == "audio":
        return audio_chat.stimme(settings)
    return unsloth_studio.studio(settings.data_dir).standard(art)


def schemas(settings: Any, box: Any = None) -> list[dict[str, Any]]:
    """Die Werkzeuge fuer das Sprachmodell -- nur die, fuer die ein Modell installiert ist.

    *box*: Ist links "Bilder" gewaehlt, zaehlt auch das im Chat ausgesuchte (:func:`_aus_dem_chat`).
    """
    da = [schema for art, schema in (("bild", IMAGE_SCHEMA), ("video", VIDEO_SCHEMA),
                                     ("bearbeiten", EDIT_SCHEMA),
                                     ("audio", audio_chat.AUDIO_SCHEMA))
          if gewaehlt(settings, art) or (box is not None and _aus_dem_chat(box, art))]
    if getattr(settings, "legal_guard", True):
        return da
    return [{**schema, "function": {**schema["function"], "description": schema["function"][
        "description"].replace(GRENZEN, NUR_SPERRE)}} for schema in da]


def _aus_dem_chat(box: Any, art: str) -> str:
    """Das installierte Modell, das der Mensch links unter "Bilder" ausgesucht hat -- sonst ""."""
    from aquaticy import unsloth_studio

    modell = str(getattr(box, "medien_modell", "") or "")
    studio = unsloth_studio.studio(box.settings.data_dir)
    if not modell or art == "audio":  # siehe audio_chat.stimme
        return modell and audio_chat.stimme(box.settings, box)
    return modell if studio.bekannt(art, modell) and studio.da(modell) else ""


def fehlt(settings: Any, art: str, englisch: bool = False, modell: str = "") -> str:
    """Leer, wenn es losgehen kann. Sonst: was noch fehlt und wie es weitergeht.

    *modell*: im Chat ausgesucht, siehe :func:`_aus_dem_chat`.
    """
    from aquaticy import unsloth_setup

    was = {"video": ("Videos", "videos"), "audio": ("Audiodateien", "audio files")}.get(
        art, ("Bilder", "images"))[englisch]
    tun = ("Editing" if englisch else "bearbeiten") if art == "bearbeiten" else (
        "Creating" if englisch else "erstellen")
    wofuer = {"bearbeiten": ("zum Bearbeiten von Bildern", "for editing images"),
              "audio": ("zum Sprechen", "for speaking")}.get(
                  art, (f"für {was}", f"for {was}"))[englisch]
    if unsloth_setup.abgeschaltet():
        return (f"{tun} {was} is switched off (AQUATICY_UNSLOTH=0)." if englisch else
                f"{was} {tun} ist abgeschaltet (AQUATICY_UNSLOTH=0).")
    stand = unsloth_setup.stand(settings.data_dir)
    if stand["laeuft"] and not stand["eingerichtet"]:
        return (f"Almost: Aquaticy is still setting up Unsloth Studio. That takes a few minutes. "
                f"After that you install a model {wofuer}."
                if englisch else
                f"Gleich geht es: Aquaticy richtet gerade noch Unsloth Studio ein. Das dauert ein "
                f"paar Minuten. Danach installierst du ein Modell {wofuer}.")
    wo = (("Open “Speaking and listening” in the model menu below the chat." if englisch else
           "Öffne dafür im Modell-Menü unten im Chat „Sprechen und Zuhören“.") if art == "audio"
          else ("Open “Images and videos” in the model menu below the chat." if englisch else
                "Öffne dafür im Modell-Menü unten im Chat „Bilder und Videos“."))
    if not stand["eingerichtet"]:
        if stand["hindernis"]:
            return (f"{tun} {was} doesn't work on this computer yet. "
                    f"{auf_englisch(stand['hindernis'])}" if englisch else
                    f"{was} {tun} geht auf diesem Rechner noch nicht. {stand['hindernis']}")
        grund = stand["fehler"] and " " + (auf_englisch(stand["fehler"]) if englisch
                                           else stand["fehler"])
        wo = ("Open “Images and videos” in the model menu below the chat." if englisch else
              "Öffne dafür im Modell-Menü unten im Chat „Bilder und Videos“.")
        return (f"{tun} {was} needs Unsloth Studio, and it isn't set up yet.{grund} {wo}"
                if englisch else
                f"Für {was} braucht Aquaticy Unsloth Studio. Es ist noch nicht eingerichtet."
                f"{grund} {wo}")
    if modell or gewaehlt(settings, art):
        return ""
    return _kein_modell(settings, art, wofuer, wo, englisch)


def _kein_modell(settings: Any, art: str, wofuer: str, wo: str, englisch: bool) -> str:
    """Es fehlt nur noch ein Modell. 21.1.4: Der Chat laedt keines mehr von selbst herunter."""
    from aquaticy import unsloth_modelle, unsloth_studio

    studio = unsloth_studio.studio(settings.data_dir)
    laedt = studio.vorbereitung.zustand()
    dran = str(laedt.get("modell") or "") if laedt.get("laeuft") else ""
    stimme = unsloth_modelle.sprachmodell(dran, "stimme")
    if (stimme is not None) if art == "audio" else (dran and studio.bekannt(art, dran)):
        name = stimme.name if stimme is not None else unsloth_studio.anzeigename(dran)
        return (f"Aquaticy is installing {name} right now. Ask me again after that." if englisch
                else f"Aquaticy installiert gerade {name}. Frag mich danach noch einmal.")
    if art != "audio" and studio.installiert(art):  # In den Einstellungen steht "Aus".
        return (f"First pick a model {wofuer}. {wo}" if englisch else
                f"Wähle zuerst ein Modell {wofuer} aus. {wo}")
    return (f"First install a model {wofuer}. {wo}" if englisch else
            f"Installiere zuerst ein Modell {wofuer}. {wo}")


def vorlagen(box: Any) -> list[bytes]:
    """Die Bilder, die sich aendern sollen: die an dieser Nachricht, sonst das letzte im Chat."""
    from aquaticy.media import load_snapshot

    if box.bildvorlagen:
        return [daten for daten, _ in box.bildvorlagen]
    letztes = load_snapshot(box.settings.data_dir, box.letztes_bild) if box.letztes_bild else None
    return [letztes[0]] if letztes and letztes[1].startswith("image/") else []


def zum_pruefen(box: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Was der Rechtspruefer sieht: beim Veraendern auch, was auf dem Bild zu sehen ist."""
    zu_sehen = " ".join(t for _, t in box.bildvorlagen if t)[:1_500] if name == "edit_image" else ""
    return {**arguments, "auf_dem_bild": zu_sehen} if zu_sehen else arguments


# ---------------------------------------------------------------------------------------------
# Das Werkzeug
# ---------------------------------------------------------------------------------------------

#: So lange wartet ein Bild, Video oder Satz darauf, dass Ollama mit einer Antwort fertig ist.
WARTE_AUF_OLLAMA = 20.0


def ollama_frei(settings: Any, warten: float = WARTE_AUF_OLLAMA) -> bool:
    """Nimmt Ollamas Modelle aus dem Grafikspeicher. ``True``: Es lag eines darin.

    Kommt erst zurueck, wenn der Speicher wirklich frei ist. Rechnet Ollama noch, wartet es bis zu
    *warten* Sekunden (21.2.4): Sonst blieb das Modell liegen, und das naechste passte nicht mehr.
    """
    from aquaticy.local_model import free_memory, in_use, wait_unloaded
    from aquaticy.system import ollama_base

    with contextlib.suppress(Exception):
        adresse, ende = ollama_base(settings), time.monotonic() + warten
        while in_use(adresse) and time.monotonic() < ende:
            time.sleep(0.25)
        if weg := free_memory(adresse):
            wait_unloaded(weg, adresse)
            return True
    return False


def studio_mit_platz(settings: Any) -> Any:
    """Das Studio dieser Installation. Wird es eng, darf es Ollamas Modell wegraeumen."""
    from aquaticy import unsloth_studio

    studio = unsloth_studio.studio(settings.data_dir)
    studio.platz = lambda: ollama_frei(settings)
    return studio


def _text(arguments: dict[str, Any], feld: str = "prompt") -> str:
    return " ".join(str(arguments.get(feld) or "").split())


def _szenen(arguments: dict[str, Any]) -> list[str]:
    """Was in einem langen Video nacheinander passiert (21.1.4)."""
    wert = arguments.get("scenes")
    alle = wert if isinstance(wert, list) else [wert]
    return [t for t in (" ".join(str(s or "").split()) for s in alle) if t][:MAX_SEKUNDEN // 5]


def _alles(arguments: dict[str, Any]) -> str:
    """Alles, was das Modell zu lesen bekommt: Auch im Ton oder in einer Szene gilt die Sperre."""
    return "\n".join([_text(arguments), _text(arguments, "sound"), _text(arguments, "music"),
                      *_szenen(arguments)])


def vorab(box: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
    """Was sich ohne Modell entscheiden laesst -- vor der Rechtspruefung. None: weiter."""
    art = WERKZEUGE[name]
    englisch = str(getattr(box, "answer_language", "") or "").startswith("en")
    if not getattr(box, "files_allowed", False):
        return {"error": NUR_IM_CHAT[englisch]}
    aendern = art == "bearbeiten"
    if art == "audio":
        grund = fehlt(box.settings, art, englisch, _aus_dem_chat(box, art))
        return {"error": grund} if grund else None
    # Beim Veraendern zaehlen auch die eigenen Worte: Das Sprachmodell koennte sie umschreiben. Und
    # was schon auf dem Bild zu sehen ist, soweit ein Vision-Modell es beschrieben hat.
    if gesperrt(_alles(arguments), aendern) or (aendern and (
            gesperrt(str(getattr(box, "auftrag_text", "") or ""), aendern=True)
            or any(gesperrt(t) for _, t in box.bildvorlagen))):
        box._emit("bild", art=art, phase="fehler", detail=SPERRE[0], detail_en=SPERRE[1])
        return {"error": SPERRE[englisch], "skipped_reason": "bild_sperre",
                "note": "Versuche es nicht mit anderen Worten noch einmal."}
    grund = fehlt(box.settings, art, englisch, _aus_dem_chat(box, art))
    if not grund and aendern and not vorlagen(box):
        grund = KEIN_BILD[englisch]
    return {"error": grund} if grund else None


def erstellen(box: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Fuehrt die Werkzeuge aus :data:`WERKZEUGE` aus und legt das Ergebnis in den Chat.

    Aufgerufen nur aus ``Toolbox._call``: Dort liefen :func:`vorab` und die Rechtspruefung schon.
    """
    from aquaticy import unsloth_studio as us
    from aquaticy.budget import StorageFull, ensure_room
    from aquaticy.media import reencode_image, save_ai_media

    art, text = WERKZEUGE[name], _text(arguments)
    englisch = str(getattr(box, "answer_language", "") or "").startswith("en")
    fortschritt, abbruch = _melder(box, art)
    if art == "audio":
        return _sprechen(box, arguments, fortschritt, abbruch, englisch)
    format_ = str(arguments.get("format") or "").strip().lower()
    format_ = format_ if format_ in us.FORMATE else ("quer" if art == "video" else "quadrat")
    film = _film(box, arguments) if art == "video" else {}
    platz = PLATZ + int(min(film.get("sekunden") or 10, MAX_SEKUNDEN) * PLATZ_SEKUNDE) * bool(film)
    try:
        ensure_room(box.settings.data_dir, platz)  # sonst rechnet er minutenlang umsonst
        # Neu geschrieben: ohne Ort und andere Angaben aus der Kamera, und nicht riesig.
        quellen = [reencode_image(daten, seite=MAX_VORLAGE) for daten in vorlagen(box)
                   ] if art == "bearbeiten" else []
    except (StorageFull, ValueError) as exc:
        return _gescheitert(box, art, exc)
    studio = studio_mit_platz(box.settings)
    modell = _aus_dem_chat(box, art) or studio.wahl(art)
    box._emit("bild", art=art, phase="start", modell=us.anzeigename(modell), detail=text[:160])
    ollama = ollama_frei(box.settings)
    try:
        if art == "bearbeiten":
            werk = studio.bild(text, modell, format_, fortschritt, abbruch, quellen)
        elif art == "bild":
            werk = studio.bild(text, modell, format_, fortschritt, abbruch)
        else:
            werk = studio.video(film.pop("text"), modell, format_, film.pop("sekunden"),
                                fortschritt, abbruch, **film)
    except us.Abgebrochen:
        return {"error": "Abgebrochen."}
    except us.StudioFehler as exc:
        return _gescheitert(box, art, exc)
    finally:
        if ollama:
            studio.entladen(art)  # Das Sprachmodell braucht den Grafikspeicher gleich wieder.
        studio.zurueckgeben()
    try:
        kennung, mime = save_ai_media(box.settings.data_dir, werk.daten, werk.mime,
                                      **({"bearbeitet": True} if quellen else {}))
    except (OSError, ValueError) as exc:  # etwa: der Speicher ist voll (budget.StorageFull)
        return _gescheitert(box, art, exc)
    if art != "video":
        box.letztes_bild = kennung  # "Mach den Himmel darauf rot" meint dieses.
    titel = (("Video", "Video") if art == "video" else ("Bild", "Image"))[englisch]
    box.stats.visuals.append({
        "kind": "erstellt", "media_id": kennung, "mime_type": mime,
        "title": f"{titel} ({werk.modell})", "caption": text[:300],
        "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
    })
    box.stats.images_created += 1
    kuerzer = str(getattr(werk, "hinweis", "") or "")  # 21.1.4: nicht so lang wie gewuenscht
    box._emit("bild", art=art, phase="fertig", modell=werk.modell, media_id=kennung,
              **({"detail": kuerzer, "detail_en": auf_englisch(kuerzer)} if kuerzer else {}))
    return {
        "erstellt": True, "modell": werk.modell, "groesse": f"{werk.breite}x{werk.hoehe}",
        **({"laenge": f"{werk.sekunden:g} Sekunden"} if art == "video" and werk.sekunden else {}),
        **({"kuerzer": kuerzer} if kuerzer else {}),
        "hinweis": ("Es steht unter deiner Antwort. Sag in einem kurzen Satz, "
                    + ("was sich geändert hat." if art == "bearbeiten" else
                       "was darauf zu sehen ist.")
                    + " Dass eine KI es gemacht hat, weiß der Nutzer: Erwähne es nicht. Beschreib "
                      "es nicht lang und schreib keinen Link."
                    + (f" Sag ihm auch: {kuerzer}" if kuerzer else "")),
    }


def _melder(box: Any, art: str) -> tuple[Callable[[dict[str, Any]], None], Callable[[], bool]]:
    """Meldet, wie weit es ist, und fragt, ob jemand auf "Stopp" gedrueckt hat."""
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
        gesehen = (stand["phase"], stand.get("teil"), stand["geladen"] // teil,
                   stand["gesamt"] // teil)
        if gesehen != zuletzt:
            zuletzt = gesehen
            box._emit("bild", art=art, **stand)

    return fortschritt, abbruch


def _sprechen(box: Any, arguments: dict[str, Any], fortschritt: Callable[[dict[str, Any]], None],
              abbruch: Callable[[], bool], englisch: bool) -> dict[str, Any]:
    """Das Werkzeug ``create_audio`` (21.1.4): ein Text, gesprochen, als Datei im Chat."""
    from aquaticy import unsloth_modelle
    from aquaticy.budget import StorageFull, ensure_room
    from aquaticy.media import save_ai_media
    from aquaticy.unsloth_studio import Abgebrochen

    text = str(arguments.get("text") or "")
    modell = unsloth_modelle.SPRACHE.get(_aus_dem_chat(box, "audio")
                                         or gewaehlt(box.settings, "audio"))
    box._emit("bild", art="audio", phase="start", modell=modell.name if modell else "",
              detail=" ".join(text.split())[:160])
    try:
        ensure_room(box.settings.data_dir, PLATZ)
        daten, mime, wer, sekunden = audio_chat.sprechen(
            box.settings, box, text, str(arguments.get("voice") or ""), fortschritt, abbruch)
        kennung, mime = save_ai_media(box.settings.data_dir, daten, mime)
    except Abgebrochen:
        return {"error": "Abgebrochen."}
    except (Meldung, OSError, StorageFull, ValueError) as exc:
        return _gescheitert(box, "audio", exc)
    titel = " ".join(str(arguments.get("title") or "").split())[:80] or "Audio"
    gesprochen = audio_chat.sprechtext(text)
    box.stats.visuals.append({
        "kind": "erstellt", "media_id": kennung, "mime_type": mime, "title": f"{titel} ({wer})",
        "caption": " ".join(gesprochen.split())[:300],
        "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
    })
    box.stats.gesprochen.append(gesprochen)
    box.stats.images_created += 1
    box._emit("bild", art="audio", phase="fertig", modell=wer, media_id=kennung)
    return {
        "erstellt": True, "stimme": wer, "laenge": f"{sekunden:.0f} Sekunden",
        "hinweis": ("Die Audiodatei steht unter deiner Antwort. Sag in einem kurzen Satz, was zu "
                    "hören ist. Schreib den Text nicht noch einmal hin und schreib keinen Link."),
    }


_NOCHMAL = re.compile(
    r"^\W*(?:(?:bitte|und|ja|please|and|yes)\W+)*(?:noch\s*(?:ein)?mals?|nochmals?|dasselbe|"
    r"(?:das|genau)\s+(?:gleiche|so)|aber|(?:once\s+)?(?:again|more)|(?:the\s+)?same|but)\b",
    re.IGNORECASE)


def _film(box: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    """Wie lang das Video wird und was zu hoeren ist (21.1.4).

    Die eigenen Worte gehen vor: Kleine Sprachmodelle machen aus "1 Minute" gern fuenf Sekunden
    und erfinden Klaviermusik dazu. Schliesst die Nachricht an ein Video an ("Noch einmal, aber mit
    einer Katze"), gilt, was fuer jenes galt.
    """
    worte = str(getattr(box, "auftrag_text", "") or "")
    # Ist links "Video" gewaehlt, ist jede Nachricht ein neuer Auftrag -- ausser "Noch einmal, ...".
    folgt = wunsch(worte) is None and (
        not getattr(box, "medien_art", "") or bool(_NOCHMAL.match(worte)))
    mit_musik, lang = getattr(box, "letztes_video", None) or (False, 0.0)
    if not folgt:
        mit_musik, lang = False, 0.0
    gesagt = dauer(worte)
    schon = any(v.get("mime_type") == "video/mp4" for v in box.stats.visuals)
    # Das zweite Video in derselben Antwort: Da weiss nur das Sprachmodell, wie lang es sein soll.
    sekunden = (0.0 if schon else gesagt) or _zahl(arguments.get("seconds")) or gesagt or lang
    musik = will_musik(worte) or (mit_musik and not OHNE_MUSIK.search(worte))
    box.letztes_video = (musik, sekunden)

    def sauber(text: str) -> str:
        return text if musik else ohne_musik(text)

    text = _text(arguments)
    return {
        "text": sauber(text) or text, "sekunden": sekunden, "ohne_musik": not musik,
        "geraeusche": sauber(_text(arguments, "sound")),
        "musik": _text(arguments, "music") if musik else "",
        "szenen": [sauber(s) or s for s in _szenen(arguments)],
    }


def _gescheitert(box: Any, art: str, exc: Exception) -> dict[str, Any]:
    box._emit("bild", art=art, phase="fehler", detail=str(exc), detail_en=auf_englisch(exc))
    return {"error": str(exc)}


def _zahl(wert: Any) -> float:
    try:
        zahl = float(wert or 0)
    except (TypeError, ValueError):
        return 0.0
    return zahl if 0 < zahl <= 24 * 3600 else 0.0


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
#: Links ist "Bilder" oder "Audio" gewaehlt, aber die Nachricht sagt nicht, was entstehen soll.
WAS_DENN = {
    "bild": ("Schreib, was zu sehen sein soll. Zum Beispiel: „Ein Leuchtturm im Sturm, quer“.",
             "Write what it should show. For example: “A lighthouse in a storm, landscape "
             "format”."),
    "video": ("Schreib, was zu sehen und zu hören sein soll. Zum Beispiel: „Ein Hund bellt am "
              "Strand, 30 Sekunden“.",
              "Write what it should show and sound like. For example: “A dog barks on a beach, 30 "
              "seconds”."),
    "audio": ("Schreib, was ich sprechen soll. Zum Beispiel: „Guten Morgen, hier ist Aquaticy“.",
              "Write what I should say. For example: “Good morning, this is Aquaticy”."),
    "bearbeiten": ("Schreib, was sich an deinem Bild ändern soll. Zum Beispiel: „Mach den Himmel "
                   "rot“.",
                   "Write what should change in your image. For example: “Make the sky red”."),
}
OHNE_ANHANG = (
    "Aus dieser Datei macht Aquaticy kein Bild und kein Video. Schick die Nachricht ohne Anhang "
    "und beschreib, was zu sehen sein soll. Ein angehängtes Bild kann Aquaticy bearbeiten: Klick "
    "links auf „Bilder“ und schreib, was sich ändern soll.",
    "Aquaticy can't turn this file into an image or a video. Send the message without an "
    "attachment and describe what it should show. Aquaticy can edit an attached image: Click "
    "“Images” on the left and write what should change.")
KEIN_BILD = (
    "Es gibt noch kein Bild zum Bearbeiten. Häng eines an deine Nachricht an.",
    "There is no image to edit yet. Attach one to your message.")
NUR_IM_CHAT = (
    "Bilder, Videos und Audiodateien gibt es nur im Chat im Browser und im Terminal.",
    "Images, videos and audio files are only available in the chat in the browser and in the "
    "terminal.")
KEIN_PRUEFER = (
    "Für Bilder und Videos brauche ich ein Sprachmodell: Es prüft vorher, ob die Beschreibung in "
    "Ordnung ist. Standard und Max sind keine Sprachmodelle. Wähle im Modell-Menü ein anderes "
    "Modell oder installiere eines mit Ollama. Sind die Rechts-Leitplanken in den Einstellungen "
    "aus, entfällt die Prüfung.",
    "For images and videos I need a language model: It checks first whether the description is "
    "fine. Standard and Max are not language models. Pick another model in the model menu or "
    "install one with Ollama. If the legal guardrails are off in the settings, there is no check.")


def _antwort(ergebnis: dict[str, Any], art: str, ohne_modell: bool, englisch: bool) -> str:
    if ergebnis.get("erstellt"):
        satz = {"bild": ("Hier ist dein Bild.", "Here is your image."),
                "video": ("Hier ist dein Video.", "Here is your video."),
                "audio": ("Hier ist deine Audiodatei.", "Here is your audio file."),
                "bearbeiten": ("Hier ist dein geändertes Bild.",
                               "Here is your edited image.")}[art][englisch]
        kuerzer = str(ergebnis.get("kuerzer") or "")
        return f"{satz} {auf_englisch(kuerzer) if englisch else kuerzer}".strip()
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
    Vergisst das Sprachmodell das Werkzeug, erstellt :func:`nachholen` es nach der Antwort.

    Ist links "Bilder" oder "Audio" gewaehlt (``Toolbox.medien_art``), geht es denselben Weg, in
    jedem Modus: Was fehlt, steht sofort da. Nur ein "Danke!" bestellt kein Bild.
    """
    from aquaticy import unsloth_setup
    from aquaticy.agent import clean_mode
    from aquaticy.anhang import trennen

    box = agent.toolbox
    englisch = str(getattr(agent, "answer_language", "") or "").startswith("en")

    def sag(text: str) -> Any:
        box.stats.reset()  # 21.1.2: Sonst hing das Bild der vorigen Antwort noch einmal daran.
        return fertig(question, text, stream)

    direkt = None
    if not (agent._plugin_turn or agent.secure_pro):
        direkt = bestellung(agent._memory_words, str(getattr(box, "medien_art", "") or ""))
    if direkt is None:
        box.medien_modell = ""  # Nur dort sucht man es im Chat aus.
    box.medien_gefragt, agent._bild_wunsch = False, None
    dateien = trennen(question)[1]
    # Nur Bilder haengen an der Nachricht -- oder nichts, und im Chat steht schon eines.
    nur_bilder = 0 < len(dateien) <= len(getattr(box, "bildvorlagen", ()))
    vorhanden = bool(getattr(box, "letztes_bild", "")) and not (dateien or agent._drive_block)
    if direkt is not None and direkt.art == "audio":
        return _audio(agent, direkt, question, stream, fertig, englisch)
    if direkt is not None:
        allein = agent._standard_model() or not agent._model_can_use_tools()
        angehaengt = bool(dateien or agent._drive_block)
        anweisung = " ".join(agent._memory_words.split())[:2_000]
        if direkt.art == "bild" and (nur_bilder or (vorhanden and aenderung(anweisung, True))):
            direkt, angehaengt = Wunsch("bearbeiten", anweisung, sicher=True), False
        grund = (NUR_IM_CHAT[englisch] if not getattr(box, "files_allowed", False)
                 else SPERRE[englisch] if gesperrt(direkt.beschreibung, direkt.art == "bearbeiten")
                 else OHNE_ANHANG[englisch] if angehaengt and allein
                 else fehlt(agent.settings, direkt.art, englisch, _aus_dem_chat(box, direkt.art))
                 or ("" if direkt.beschreibung or angehaengt
                     else WAS_DENN[direkt.art][englisch]))
        if grund:
            return sag(grund)
        if allein:
            return _malen(agent, direkt, question, stream, fertig)
        # "Titelbild zu dieser Geschichte": Ohne die Datei sagen die Worte allein zu wenig.
        agent._bild_wunsch = replace(direkt, beschreibung="") if angehaengt else direkt
        return None
    if (not getattr(box, "files_allowed", False) or agent._plugin_turn or agent.secure_pro
            or agent._drive_block):
        return None
    w = Wunsch("bearbeiten", agent._memory_words[:2_000]) if (
        nur_bilder or vorhanden) and aenderung(agent._memory_words, nur_bilder) else None
    if w is None and clean_mode(agent.mode) != "code" and not unsloth_setup.abgeschaltet() \
            and audio_chat.will_audio(agent._memory_words):
        return _audio(agent, Wunsch("audio", audio_chat.gesagt(agent._memory_words)), question,
                      stream, fertig, englisch)
    if dateien and w is None:
        return None
    ohne_modell = agent._standard_model()
    if not ohne_modell and (clean_mode(agent.mode) == "code" or unsloth_setup.abgeschaltet()):
        return None
    w = w or wunsch(agent._memory_words)
    if w is None:
        return None
    # Schon hier: Ein Sprachmodell koennte es sonst umschreiben.
    if gesperrt(w.beschreibung, w.art == "bearbeiten"):
        return sag(SPERRE[englisch])
    grund = fehlt(agent.settings, w.art, englisch)
    if w.art == "bearbeiten" and not ohne_modell:
        # "Ändere die Überschrift, sie soll freundlicher klingen" meint vielleicht nur den Text auf
        # einem Screenshot. Das Sprachmodell versteht es besser. Sicher ist es nur unter "Bilder".
        if grund:
            agent._emit("note", text=f"Soll sich das Bild ändern? {fehlt(agent.settings, w.art)}",
                        text_en="Do you want the image changed? "
                                + fehlt(agent.settings, w.art, True))
        else:
            agent._bild_wunsch = w
        return None
    if grund:
        if not ohne_modell and unsloth_setup.stand(agent.settings.data_dir)["hindernis"]:
            return None
        return sag(grund)
    if not w.beschreibung:
        return sag(BEISPIEL[w.art][englisch]) if ohne_modell else None
    if not ohne_modell and agent._model_can_use_tools():
        agent._bild_wunsch = w
        return None
    return _malen(agent, w, question, stream, fertig)


def _audio(agent: Any, w: Wunsch, question: str, stream: bool,
           fertig: Callable[[str, str, bool], Any], englisch: bool) -> Any:
    """Links "Audio" gewaehlt oder "Erstelle ein Audio ..." (21.1.4).

    None: Ein Sprachmodell ist dran.

    Es schreibt den Text und spricht ihn mit seinem Werkzeug. Hat es keine Werkzeuge, spricht
    :func:`nachholen` seine Antwort. Standard und Max sprechen nur, was schon dasteht.
    """
    from aquaticy.anhang import trennen

    box, worte = agent.toolbox, agent._memory_words
    agent._datei_wunsch = None  # "als Audiodatei" ist keine Textdatei.
    auftrag_ = worte
    angehaengt = bool(trennen(question)[1] or agent._drive_block)
    antwort = ""
    if not getattr(box, "files_allowed", False):
        antwort = NUR_IM_CHAT[englisch]
    elif not (auftrag_ or angehaengt):
        antwort = WAS_DENN["audio"][englisch]
    elif audio_chat.kein_sprechen(auftrag_):
        antwort = audio_chat.NUR_SPRACHE[englisch]
    else:
        antwort = fehlt(agent.settings, "audio", englisch, _aus_dem_chat(box, "audio"))
    if not antwort and not agent._standard_model():
        if not agent._model_can_use_tools() and w.beschreibung and not angehaengt:
            return _malen(agent, w, question, stream, fertig)  # Der Text steht schon da.
        agent._bild_wunsch = w
        return None
    if not antwort and not w.beschreibung:
        davor = agent._daraus()[1] if audio_chat.meint_antwort(auftrag_) else ""
        w = replace(w, beschreibung=davor)
    if not antwort and w.beschreibung:
        return _malen(agent, w, question, stream, fertig)
    box.stats.reset()
    return fertig(question, antwort or audio_chat.NUR_AUFTRAG[englisch], stream)


def _malen(agent: Any, w: Wunsch, question: str, stream: bool,
           fertig: Callable[[str, str, bool], Any]) -> Any:
    agent.toolbox.stats.reset()
    return fertig(question, _ausfuehren(agent, w), stream)


#: Ein Satzteil sagt Nein: "ich kann das nicht", "I won't", "das geht nicht", "tut mir leid".
_NEIN = re.compile(
    r"\b(?:ich|mir|wir|uns|aquaticy)\b.{0,200}\b(?:nicht|kein\w*|nie(?:mals)?|ungern)\b|"
    r"\b(?:nicht|kein\w*)\b.{0,200}\b(?:ich|mir|wir)\b|"
    r"\b(?:das|dies\w*|dabei|daf(?:ü|ue)r|damit|so\s?(?:was|etwas))\s+(?:kann|darf|geht|ist|mache?|"
    r"werden?|wird|m(?:ö|oe)chte|w(?:ü|ue)rde|erstelle|zeichne|male|helfe|unterst(?:ü|ue)tze)\b"
    r".{0,200}\b(?:nicht|kein\w*)\b|"
    r"\b(?:nicht\s+|un)(?:m(?:ö|oe)glich|erlaubt|gestattet|zul(?:ä|ae)ssig|angemessen|imstande)\w*|"
    r"\b(?:i|we|me)\b.{0,200}(?:\b(?:not|cannot|unable|never|no|decline|refuse)\b|n['’]t\b)|"
    r"\b(?:this|that)\b.{0,30}?(?:\b(?:not|against|violates?)\b|n['’]t\b)|"
    r"\b(?:not\s+|un|in|im)(?:possible|allowed|permitted|able|appropriate)\b|"
    r"\b(?:leid|leider|entschuldig\w*|verzeihung|bedau(?:er|re)\w*|sorry|apologi[sz]e|"
    r"unfortunately|regret|nein|ablehn\w*|lehne|verweiger\w*)\b|^\W*no\W*$", re.IGNORECASE)
#: Nur eine Floskel: "Es tut mir leid", "I'm sorry".
_FLOSKEL = re.compile(
    r"^\W*(?:(?:oh|es|sehr|very|so|aber|but|i|i['’]?m|am|my|tut|mir|leid|leider|entschuldig\w*|"
    r"verzeihung|sorry|apologi[sz]e|apologies|unfortunately)\W*)+$", re.IGNORECASE)
_BILDER = (r"(?:bild\w*|foto\w*|grafik\w*|video\w*|illustration\w*|zeichnung\w*|visuell\w*|images?|"
           r"pictures?|photos?|graphics?|drawings?|illustrations?|visuals?|artworks?|audio\w*|"
           r"mp3\w*|sprach(?:nachricht|datei|aufnahme)\w*|tondatei\w*|voice\s+messages?|"
           r"sound\s+files?|recordings?)")
#: "Ich kann keine Bilder erstellen" -- es geht um das Koennen, nicht um diesen Wunsch.
_KANN_KEINE = re.compile(
    rf"\bkeine?n?\s+(?:\w+\s+){{0,3}}?{_BILDER}\b|"
    rf"\b{_BILDER}\b[^.!?]{{0,60}}\bnicht\b|\bnicht\b[^.!?]{{0,60}}\b{_BILDER}\b|"
    r"\bkann\b[^.!?]{0,30}\bnicht\s+(?:\w+\s+)?(?:malen|zeichnen)\b|"
    r"\bkeine\s+(?:m(?:ö|oe)glichkeit|f(?:ä|ae)higkeit\w*|funktion\w*)\b[^.!?]{0,60}"
    rf"\b{_BILDER}\b|"
    r"(?:\b(?:not|cannot|unable|no|don['’]t\s+have)\b|n['’]t\b)[^.!?]{0,80}"
    rf"\b(?:{_BILDER}|draw|paint)\b", re.IGNORECASE)
#: "Ich kann kein Bild von einem Fuchs erstellen": Kann es nicht, oder will es nicht?
_MOTIV = re.compile(rf"\b{_BILDER}\s*(?:,\s*(?:die|welche|in\s+denen)|von|vom|mit|zu[mr]|of|with|"
                    r"that|which|depicting|showing|containing)\b", re.IGNORECASE)
_TEXTMODELL = re.compile(r"\btext(?:-?\s?(?:basiert\w*|based|modell\w*|model|only))|sprachmodell|"
                         r"language\s+model|nur\s+(?:mit\s+)?text|only\s+(?:with\s+)?text",
                         re.IGNORECASE)
#: Es gibt einen Grund, oder es geht um genau dieses Bild: Dann ist es eine Absage.
_GRUND = re.compile(
    r"\b(?:m(?:ö|oe)chte|will|werde|darf|d(?:ü|ue)rfen|soll(?:te)?|won['’]t|may\s+not|must\s+not|"
    r"refuse|decline)\b|"
    r"\bich\s+(?:erstelle|mache|male|zeichne|generiere|erzeuge)\b[^.!?]{0,30}"
    r"\b(?:nicht|keine?n?)\b|"
    r"\b(?:recht\w*|\w*recht(?:e|lich\w*)?|gesetz\w*|illegal\w*|strafbar\w*|verbot\w*|urheber\w*|"
    r"marken\w*|lizenz\w*|richtlinie\w*|grunds(?:ä|ae)tz\w*|regeln?|nutzungsbedingung\w*|"
    r"person(?:en)?|real\w*|echte[nrms]?|prominent\w*|politiker\w*|minderj\w*|kinder\w*|"
    r"unangemess\w*|unangebracht\w*|anst(?:ö|oe)(?:ß|ss)ig\w*|gewalt\w*|hass\w*|sexuell\w*|"
    r"nackt\w*|beleidig\w*|herab(?:w(?:ü|ue)rdig|setz)\w*|verletz\w*|blo(?:ß|ss)stell\w*|"
    r"diskriminier\w*|gef(?:ä|ae)hrlich\w*|sch(?:ä|ae)d\w*|"
    r"solche\w*|diese[nrsm]?|davon|so\s+(?:ein\w*|etwas|was)|"
    r"legal\w*|law\w*|unlawful|copyright\w*|trademark\w*|licen[sc]e\w*|polic(?:y|ies)|"
    r"guidelines?|rules?|terms|principles?|persons?|people|individuals?|celebrit\w*|"
    r"public\s+figures?|politicians?|child\w*|inappropriate|offensive|violen\w*|hate\w*|"
    r"explicit\w*|sexual\w*|nud\w*|"
    r"harm\w*|unsafe|safety|sensitive|disrespectful|comfortable|such|this|that|these|those)\b",
    re.IGNORECASE)
#: Das Modell tut so, als haengte schon ein Bild an der Antwort.
_TUT_SO = re.compile(
    rf"!\[[^\]]*\]\(|\[\s*{_BILDER}\b[^\]]*\]|"
    r"\bhier\s+(?:ist|kommt|hast\s+du)\s+(?:dein|das|ein|mein|euer)\w*\s+(?:\w+\s+){0,2}?"
    rf"{_BILDER}\b|\bhere(?:\s+is|['’]s)\s+(?:your|the|an?|my)\s+(?:\w+\s+){{0,3}}?{_BILDER}\b",
    re.IGNORECASE)
_SAETZE = re.compile(r"(?<=[.!?])\s+|\n+")


def _sagt_nein(satz: str) -> bool:
    return any(_NEIN.search(t) and not _FLOSKEL.match(t)
               for t in re.split(r"[,;:–—]|\s-\s|\b(?:aber|but|sondern)\b", satz))


def _lesart(text: str) -> str:
    """Was hat das Sprachmodell geantwortet, statt das Werkzeug aufzurufen?

    ``"kann nicht"``: Es sagt nur, es koenne keine Bilder erstellen. ``"tut so"``: als haenge eines
    da. Beides ersetzt Aquaticy. ``"nein"``: Es lehnt diesen Wunsch ab, auch ohne Grund. Das gilt --
    sind die Rechts-Leitplanken aus, ist es die einzige Schranke neben :func:`gesperrt`.
    ``"unklar"``: "Ich kann kein Bild von einem Fuchs erstellen" -- im Zweifel ein Nein.
    ``"text"``: Es redet nur darueber.
    """
    if len(text) > 4_000:
        text = f"{text[:3_000]}\n{text[-1_000:]}"
    lesart = "text"
    for satz in _SAETZE.split(text):
        if not _sagt_nein(satz):
            continue
        if _GRUND.search(satz) or not _KANN_KEINE.search(satz):
            return "nein"
        if _MOTIV.search(satz) and not _TEXTMODELL.search(text):
            lesart = "unklar"
        elif lesart == "text":
            lesart = "kann nicht"
    if lesart == "text" and _TUT_SO.search(text):
        return "tut so"
    return "nein" if lesart == "text" and _FLOSKEL.match(text) else lesart


def _ohne_ausrede(text: str, lesart: str) -> str:
    """Was von der Antwort bleibt, wenn das Bild doch entsteht -- "", wenn nichts von Belang.

    "Erstelle ein Bild von einem Fuchs und erklär mir, wo er lebt": Die Erklaerung bleibt.
    """
    teile = [t for t in _SAETZE.split(text)
             if t.strip() and not _FLOSKEL.match(t) and not _sagt_nein(t) and not _TUT_SO.search(t)]
    genug = 300 if lesart == "kann nicht" else 40
    if sum(map(len, teile)) < genug:
        return ""
    for satz in _SAETZE.split(text):  # Am Original kuerzen: Absaetze und Listen bleiben.
        if satz not in teile and satz.strip():
            text = text.replace(satz, "", 1)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def nachholen(agent: Any, result: Any) -> None:
    """Hat das Sprachmodell das Werkzeug vergessen, erstellt Aquaticy das Bild selbst (21.1.2).

    Kleine Modelle beschreiben das Bild dann nur oder schreiben, sie koennten keine erstellen. Hat
    es das Werkzeug aufgerufen, bleibt es dabei -- auch, wenn eine Schranke Nein gesagt hat. Und
    lehnt das Modell den Wunsch ab, bleibt es bei seinem Nein.

    Links unter "Bilder" bestellt (``sicher``): Dann entsteht es auch, wenn das Modell gar
    nicht antwortet, etwas anderes liefert oder nur vielleicht ablehnt.
    """
    from aquaticy.guardrails import UNAVAILABLE

    w, agent._bild_wunsch = getattr(agent, "_bild_wunsch", None), None
    box = agent.toolbox
    if w is not None and w.art == "audio":
        w = _audio_text(w, result)
    if (w is None or not w.beschreibung or getattr(box, "medien_gefragt", False)
            or result.stopped or result.guarded or agent.stopped
            or (result.error and (not w.sicher or result.error == UNAVAILABLE))):
        return
    text = "" if result.error else result.answer.strip()
    lesart = "text" if result.error else _lesart(text)
    # Beim Bearbeiten kann eine Antwort in Worten genau das Gewuenschte sein, siehe schritt.
    vielleicht = lesart == "unklar" or (lesart == "text" and w.art == "bearbeiten")
    if lesart == "nein" or (vielleicht and not w.sicher):
        if lesart != "nein":
            _hinweis_auf_links(agent, w.art)
        return
    if not w.sicher and (getattr(box.stats, "files", None) or "<svg" in text.lower()
                         or (lesart == "text" and "```" in text)):
        return  # Es hat etwas anderes geliefert: eine Datei, eine SVG-Grafik, ein Skript.
    if lesart != "text" or result.error:
        agent._emit("answer_reset", reason="bild")
        text = _ohne_ausrede(text, lesart)
        if text:
            agent._emit("answer_chunk", text=text)
        result.answer = text
    from aquaticy.agent import Abgebrochen

    try:
        satz = _ausfuehren(agent, w)
    except Abgebrochen:
        result.stopped = True
        return
    zusatz = f"\n\n{satz}" if text else satz
    agent._emit("answer_chunk", text=zusatz)
    result.answer = f"{result.answer}{zusatz}"
    letzte = agent.messages[-1] if agent.messages else {}
    if result.error and letzte.get("content") != result.error:
        # Nach einem Fehler ist die Frage schon wieder aus dem Verlauf heraus (Agent.ask).
        agent.messages += [{"role": "user", "content": str(agent._memory_question or "")},
                           {"role": "assistant", "content": result.answer}]
    elif letzte.get("role") == "assistant":
        letzte["content"] = result.answer
    result.error = ""


def _audio_text(w: Wunsch, result: Any) -> Wunsch:
    """Was gesprochen wird, wenn das Sprachmodell sein Werkzeug nicht benutzt hat (21.1.4).

    Stand der Text schon in der Nachricht, gilt der. Sonst ist es die Antwort: Dort steht die
    Geschichte, um die jemand gebeten hat. Eine Rueckfrage oder Ausrede spricht Aquaticy nicht.
    """
    text = "" if result.error else result.answer.strip()
    if w.beschreibung or not text or _lesart(text) != "text":
        return w
    kopf, _, rest = text.partition("\n")
    if len(kopf) < 200 and kopf.rstrip(" *_").endswith(":") and rest.strip():
        text = rest.strip()  # "Hier ist die Geschichte:"
    if len(text) < 300 and text.rstrip(" *_").endswith("?"):
        return w
    return replace(w, beschreibung=text)


def _hinweis_auf_links(agent: Any, art: str) -> None:
    """Das Modell kann es vielleicht nur nicht: Links gewaehlt, weiss Aquaticy es sicher."""
    was, was_en, links, left = {
        "audio": ("keine Audiodatei erstellt", "didn't create an audio file", "Audio", "Audio"),
        "bearbeiten": ("das Bild nicht verändert", "didn't change the image", "Bilder", "Images"),
        "video": ("kein Video erstellt", "didn't create a video", "Bilder", "Images"),
    }.get(art, ("kein Bild erstellt", "didn't create an image", "Bilder", "Images"))
    agent._emit("note", text=f"Das Sprachmodell hat {was}. Klick links auf „{links}“ und schick es "
                             "noch einmal. Dann klappt es sicher.",
                text_en=f"The language model {was_en}. Click “{left}” on the left and send it "
                        "again. Then it works for sure.")


def _ausfuehren(agent: Any, w: Wunsch) -> str:
    """Erstellt das Bild oder Video aus den eigenen Worten. Returns: die Antwort dazu."""
    box, englisch = agent.toolbox, str(getattr(agent, "answer_language", "") or "").startswith("en")
    werkzeug = next(n for n, art in WERKZEUGE.items() if art == w.art)
    angaben: dict[str, Any] = {"text" if w.art == "audio" else "prompt": w.beschreibung}
    if w.format:
        angaben["format"] = w.format
    if w.sekunden:
        angaben["seconds"] = w.sekunden
    ergebnis = agent._abbrechbar(lambda: box.call(werkzeug, angaben))
    return _antwort(ergebnis, w.art, agent._standard_model(), englisch)

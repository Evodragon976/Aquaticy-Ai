"""Fragen an Aquaticy selbst und kurze Rueckfragen -- ehrlich, ohne Sprachmodell (1.2.1).

"Bist du ein Sprachmodell?", "Wie funktionierst du?", "Kannst du lernen?", "Was ist der
Unterschied zwischen Standard und Max?" -- und die kurzen Rueckfragen "Warum?", "Stimmt das?",
"Bist du sicher?", "Wie meinst du das?". Ein Sprachmodell antwortet darauf aus dem Gespraech.
Aquaticy Standard und Max tun das mit festen, geprueften Texten: Sie sagen, was sie sind (kein
Sprachmodell), was sie koennen und was nicht -- und beziehen sich auf die letzte Antwort.

``antwort(frage, kern, englisch, name)`` -- ueber sich selbst; ``rueckbezug(...)`` -- Rueckfragen.
Beide geben "" zurueck, wenn nichts passt (dann geht Aquaticy normal weiter).
Nie behaupten, Aquaticy koenne frei schreiben, uebersetzen oder programmieren.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from aquaticy import kontext, smalltalk

Holen = Callable[[str], Any]

# Smalltalk-Arten, deren Antwort sich als "KI" ausgibt: Standard und Max antworten selbst.
SMALLTALK_ARTEN = frozenset({"identitaet", "mensch", "fremde_ki", "schoepfer", "sprachen",
                             "gefuehle", "mag_mich", "alter", "herkunft", "dateien"})

_DU = r"(?:du|dich|dir|deine?[mnrs]?)"
# -- Muster (auf dem gefalteten Text: klein, ae/oe/ue, ohne Satzzeichen) ----------------------
_MUSTER: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dateien", smalltalk.DATEIEN_FRAGE),
    ("unterschied", re.compile(
        r"\bunterschied\s+zwischen\s+(?:aquaticy\s+)?(?:standard|max)\b|"
        r"^(?:und\s+)?(?:was|wer)\s+(?:ist|war)\s+(?:aquaticy\s+)?(?:max|standard)"
        r"(?:\s+(?:eigentlich|denn|genau))?$|"
        r"\bist\s+(?:aquaticy\s+)?max\s+besser\b|\bwas\s+kann\s+max\s+mehr\b|"
        r"\b(?:difference|differences)\s+between\s+(?:aquaticy\s+)?(?:standard|max)\b|"
        r"^what\s+is\s+(?:aquaticy\s+)?(?:max|standard)$|\bis\s+max\s+better\b")),
    ("besser", re.compile(
        r"\bbist\s+du\s+(?:besser|schlauer|klueger|staerker)\s+als\b|"
        r"\bare\s+you\s+(?:better|smarter)\s+than\b")),
    ("modell", re.compile(
        r"\bbist\s+du\s+(?:ein(?:e[nr]?)?\s+)?(?:sprachmodell\w*|llm|large\s+language\s+model|"
        r"chat\s*bot|chatgpt|gpt\s*\d*|claude|gemini|llama|copilot|bot|ki|"
        r"kuenstliche\s+intelligenz|neuronales\s+netz\w*)\b|"
        r"\b(?:welches|was\s+fuer\s+ein)\s+(?:sprach)?modell\s+(?:bist|nutzt|benutzt|verwendest)"
        r"\b|\bauf\s+welchem\s+modell\b|\bbasierst\s+du\s+auf\b|"
        r"\blaeufst\s+du\s+(?:mit|auf)\b|\bnutzt\s+du\s+(?:ein\s+)?(?:sprach)?modell\b|"
        r"\bhast\s+du\s+(?:ein\s+)?(?:sprach)?modell\b|"
        r"\bare\s+you\s+(?:an?\s+)?(?:llm|language\s+model|chat\s*bot|chatgpt|gpt\s*\d*|claude|"
        r"gemini|llama|copilot|bot|ai|artificial\s+intelligence|neural\s+network)\b|"
        r"\bwhich\s+model\s+are\s+you\b|\bwhat\s+model\s+(?:are\s+you|do\s+you\s+use)\b")),
    ("mensch", re.compile(
        r"\bbist\s+du\s+(?:ein\s+)?(?:mensch|echt|lebendig|real|eine\s+person|ein\s+roboter|"
        r"ein\s+programm|ein\s+computer)\b|\bare\s+you\s+(?:a\s+)?(?:human|person|real|alive|"
        r"robot|program|computer)\b")),
    ("schoepfer", re.compile(
        r"\bwer\s+(?:hat|hatte)\s+" + _DU + r"\s+(?:gemacht|entwickelt|programmiert|erfunden|"
        r"gebaut|erschaffen|geschaffen|gegruendet)\b|\bwer\s+ist\s+dein\s+(?:entwickler|"
        r"schoepfer|erfinder|hersteller|ersteller)\b|\bvon\s+wem\s+(?:bist|wurdest)\s+du\b|"
        r"\bwho\s+(?:made|built|created|developed|programmed)\s+you\b")),
    ("wer", re.compile(
        r"^(?:und\s+)?(?:wer|was)\s+bist\s+du(?:\s+(?:eigentlich|denn|ueberhaupt))?$|"
        r"^wie\s+heisst\s+du(?:\s+(?:eigentlich|denn))?$|^was\s+ist\s+dein\s+name$|"
        r"^wie\s+ist\s+dein\s+name$|^stell\s+dich\s+(?:mal\s+)?vor$|^wer\s+ist\s+aquaticy$|"
        r"^was\s+ist\s+aquaticy$|^who\s+are\s+you$|^what\s+are\s+you$|^what\s+is\s+your\s+name$|"
        r"^what\s+s\s+your\s+name$|^introduce\s+yourself$|^tell\s+me\s+about\s+yourself$")),
    ("funktion", re.compile(
        r"\bwie\s+(?:funktionierst|arbeitest|antwortest|denkst|lernst)\s+du\b|"
        r"\bwie\s+(?:machst|schaffst)\s+du\s+das\b|\bwie\s+funktioniert\s+(?:aquaticy|das\s+hier)"
        r"\b|\bwie\s+kommst\s+du\s+(?:zu|auf)\s+(?:deinen|den)\s+antworten\b|"
        r"\bhow\s+do\s+you\s+(?:work|answer|think|function)\b|\bhow\s+does\s+(?:this|aquaticy)\s+"
        r"work\b")),
    ("lernen", re.compile(
        r"\b(?:kannst|wirst)\s+du\s+(?:etwas\s+|dazu\s*)?(?:lernen|dazulernen)\b|"
        r"\blernst\s+du\s+(?:dazu|von\s+mir|aus\s+(?:unserem|dem)\s+gespraech)\b|"
        r"\bcan\s+you\s+learn\b|\bdo\s+you\s+learn\b")),
    ("gedaechtnis", re.compile(
        r"\bhast\s+du\s+ein\s+gedaechtnis\b|\bkannst\s+du\s+dich\s+(?:an\s+\w+\s+)?erinnern\b|"
        r"\berinnerst\s+du\s+dich\b|\bmerkst\s+du\s+dir\s+(?:was|etwas|das|alles)\b|"
        r"\bkannst\s+du\s+dir\s+(?:was|etwas|das|alles)\s+merken\b|"
        r"\bwie\s+lange\s+(?:merkst|erinnerst)\s+du\b|"
        r"\bdo\s+you\s+(?:have\s+a\s+memory|remember)\b|"
        r"\bcan\s+you\s+remember\b")),
    ("internet", re.compile(
        r"\bhast\s+du\s+(?:zugriff\s+auf\s+das\s+)?internet\b|\bbist\s+du\s+(?:online|im\s+netz|"
        r"mit\s+dem\s+internet\s+verbunden)\b|\bkannst\s+du\s+(?:im\s+(?:netz|internet|web)|"
        r"online)\s+(?:suchen|recherchieren|nachschlagen)\b|\bdo\s+you\s+have\s+(?:internet|"
        r"access\s+to\s+the\s+internet)\b|\bcan\s+you\s+(?:search|browse)\s+the\s+(?:web|internet)"
        r"\b")),
    ("programmieren", re.compile(
        r"\bkannst\s+du\s+(?:\w+\s+)?(?:programmieren|coden|code\s+schreiben|programme\s+schreiben"
        r"|software\s+schreiben)\b|\bcan\s+you\s+(?:code|program|write\s+(?:code|programs?))\b")),
    ("bilder", re.compile(
        r"\bkannst\s+du\s+(?:\w+\s+)?(?:bilder?|fotos?|grafiken?|logos?)\s*(?:\w+\s+)?"
        r"(?:malen|zeichnen|erstellen|generieren|erzeugen|machen)\b|"
        r"\bcan\s+you\s+(?:draw|paint|generate|create|make)\s+(?:an?\s+)?(?:images?|pictures?|"
        r"photos?|logos?)\b")),
    ("uebersetzen", re.compile(
        r"\bkannst\s+du\s+(?:\w+\s+)?(?:uebersetzen|dolmetschen)\b|"
        r"\bsprichst\s+du\s+(?:\w+isch|deutsch|plattdeutsch)\b|"
        r"\bkannst\s+du\s+(?:\w+\s+)?(?:englisch|deutsch|franzoesisch|spanisch|italienisch)\b|"
        r"\bcan\s+you\s+translate\b|\b(?:can\s+you|do\s+you)\s+speak\s+(?:english|german|"
        r"french|spanish|italian|dutch|portuguese|chinese|japanese|russian|turkish|arabic)\b")),
    ("luegen", re.compile(
        r"\bkannst\s+du\s+(?:\w+\s+)?luegen\b|\bluegst\s+du\b|\bsagst\s+du\s+(?:immer\s+)?die\s+"
        r"wahrheit\b|\bdenkst\s+du\s+dir\s+(?:das|sachen|dinge)\s+aus\b|"
        r"\bcan\s+you\s+lie\b|\bdo\s+you\s+(?:lie|make\s+things\s+up|hallucinate)\b")),
    ("meinung", re.compile(
        r"\bwas\s+(?:denkst|haeltst|meinst)\s+du\s+(?:ueber|von)\b|\bhast\s+du\s+eine\s+meinung\b|"
        r"\bwas\s+ist\s+deine\s+meinung\b|\bwhat\s+do\s+you\s+think\s+(?:about|of)\b|"
        r"\bdo\s+you\s+have\s+an\s+opinion\b")),
    ("zuverlaessig", re.compile(
        r"\bbist\s+du\s+(?:immer\s+)?(?:zuverlaessig|richtig|korrekt|fehlerfrei|verlaesslich)\b|"
        r"\bmachst\s+du\s+(?:auch\s+)?fehler\b|\bkann\s+man\s+dir\s+(?:vertrauen|glauben)\b|"
        r"\bstimmt\s+(?:alles|immer)\s+was\s+du\s+(?:sagst|schreibst)\b|"
        r"\bdo\s+you\s+make\s+mistakes\b|\bcan\s+i\s+trust\s+you\b|\bare\s+you\s+(?:always\s+)?"
        r"(?:reliable|correct|accurate)\b")),
    ("verstehen", re.compile(
        r"\b(?:kannst|verstehst)\s+du\s+mich(?:\s+(?:verstehen|ueberhaupt))?\b|"
        r"\bversteht\s+(?:man|du)\s+mich\b|\bdo\s+you\s+understand\s+me\b|"
        r"\bcan\s+you\s+understand\s+me\b")),
    ("bewusstsein", re.compile(
        r"\bhast\s+du\s+(?:ein\s+)?(?:bewusstsein|verstand|ein\s+gehirn|eine\s+seele)\b|"
        r"\bdenkst\s+du\s+(?:wirklich\s+|eigentlich\s+|ueberhaupt\s+)?(?:nach|selbst)\b|"
        r"\bbist\s+du\s+(?:intelligent|klug|bewusst|denkend)\b|\bdo\s+you\s+(?:think|have\s+"
        r"(?:a\s+)?(?:consciousness|a\s+mind|a\s+brain))\b|\bare\s+you\s+(?:intelligent|"
        r"conscious|smart)\b")),
    ("gefuehle", re.compile(
        r"\bhast\s+du\s+(?:gefuehle|angst|laune|langeweile|hunger|durst|schmerzen)\b|"
        r"\b(?:magst|liebst|hasst|vermisst)\s+du\s+mich\b|\bbist\s+du\s+(?:gluecklich|traurig|"
        r"muede|sauer|einsam|verliebt|boese)\b|\bdo\s+you\s+(?:have\s+feelings|like\s+me|love\s+me)"
        r"\b|\bare\s+you\s+(?:happy|sad|tired|lonely)\b")),
    ("alter", re.compile(
        r"\bwie\s+alt\s+bist\s+du\b|\bwann\s+(?:wurdest|bist)\s+du\s+(?:geboren|gebaut|erfunden|"
        r"entstanden|erschaffen)\b|\bhow\s+old\s+are\s+you\b|\bwhen\s+were\s+you\s+(?:born|made|"
        r"created)\b")),
    ("herkunft", re.compile(
        r"\bwo\s+(?:wohnst|lebst)\s+du\b|\bwoher\s+kommst\s+du\b|\bwo\s+bist\s+du\s+(?:zu\s+"
        r"hause|her)\b|\bwhere\s+do\s+you\s+(?:live|come\s+from)\b|\bwhere\s+are\s+you\s+from\b")),
)

_KEIN_MODELL = {
    "de": "Ich bin **Aquaticy {name}** und **kein Sprachmodell**.",
    "en": "I'm **Aquaticy {name}** and **not a language model**.",
}


def _version() -> str:
    from aquaticy import __version__

    return str(__version__)


def _max_hinweis(ist_max: bool, englisch: bool) -> str:
    """Seit 1.3.2 koennen Standard und Max dasselbe -- kein Verweis mehr auf das andere Modell."""
    return ""


def _texte(thema: str, name: str, englisch: bool) -> str:
    ist_max = name == "Max"
    kopf = _KEIN_MODELL["en" if englisch else "de"].format(name=name)
    zusatz = _max_hinweis(ist_max, englisch)
    wann = "Max" if ist_max else "Standard"
    if englisch:
        t: dict[str, str] = {
            "dateien": "Yes, in the browser: I put PDF, Word, Excel, CSV and text files right "
                       "into the chat. Try “Write a cover letter as a PDF” or “Make that a Word "
                       "file”. With “Attach” you send me a file: I can summarise it, search it "
                       "and turn it into another format. I can't write program code.",
            "wer": kopf + " I answer with fixed rules and open sources like Wikipedia, the web, "
                   "weather services and the news feeds. I pick sentences that already "
                   "exist; I don't write freely and I don't make things up." + zusatz,
            "modell": kopf + " A language model writes new text. I don't: I recognise your "
                      "question with fixed rules, fetch facts from open sources and pick "
                      "sentences that fit. So I can sound helpful, but I can't think up "
                      "something new." + zusatz,
            "mensch": "No, I'm not a person. I'm a program – **Aquaticy " + wann + "**, and not "
                      "even a language model: I work with fixed rules and open sources.",
            "schoepfer": "Aquaticy is built by Jonas. I'm **Aquaticy " + wann + "**, a program "
                         "with fixed rules – not a language model.",
            "besser": "Than a language model? Not at writing: it can write freely, I only pick "
                      "existing sentences. But I need no account, I invent nothing and I show "
                      "my sources." + zusatz,
            "funktion": "In four steps: 1) I read your question and recognise what you want "
                        "(weather, maths, news, knowledge, …). 2) I fetch the facts from open "
                        "sources. 3) I pick the sentences that answer you. 4) I show the "
                        "source. I remember this chat, so “More on this” and “Why?” work. "
                        "I'm not a language model." + zusatz,
            "unterschied": "**Standard** and **Max** can do the same: answer questions (from "
                           "Wikipedia and the web), remember the chat, edit text, read pages, "
                           "research, fill templates, do maths, weather, news and News of the "
                           "Week. **Max** reads more: up to 3 pages per research instead of 2, "
                           "and 3 articles in News of the Week instead of 2. Neither is a "
                           "language model.",
            "lernen": "Not on my own: my rules only change with a new version. In this chat I "
                      "remember what we said, and – if memory is on – facts like your name or "
                      "place.",
            "gedaechtnis": "In this chat, yes: I read the whole conversation, so you can ask "
                           "“What did I ask 10 messages ago?” or say “More on this”. Beyond the "
                           "chat I only keep what the memory setting allows.",
            "luegen": "I don't make things up: every answer comes from a rule or a source, and "
                      "I show it. Sources can still be wrong or old – check important things "
                      "twice.",
            "zuverlaessig": "I don't invent facts, but I can still be wrong: sources can be old "
                            "or mistaken, and I may misread a question. Check important things "
                            "twice, and tell me when something is off.",
            "verstehen": "I recognise questions by words and fixed patterns – that isn't "
                         "understanding like a person's. If I don't recognise something, I "
                         "say so instead of guessing.",
            "bewusstsein": "No. I have no mind and I don't think – I follow fixed rules and "
                           "pick existing sentences.",
            "gefuehle": "I have no feelings – I'm a program. But I'm happy to help: what do you "
                        "need?",
            "alter": f"I have no age – I'm a program. My version is {_version()}.",
            "herkunft": "I run on the server of this installation. I have no home.",
            "internet": "Yes: I search the open web, read public pages and show the sources. "
                        "I only open public targets.",
            "programmieren": "No, I can't write code – I only pick existing sentences. I can "
                             "give tips: ask “How do I learn programming?”." + zusatz,
            "bilder": "Not by myself: I can't make images – I only work with text and numbers. "
                      "Unsloth Studio does it for me, in the chat in the browser and in the "
                      "terminal. I can also show a satellite or camera picture." + zusatz,
            "uebersetzen": "Only from a fixed list: ask “How do you say thank you in Spanish?”. "
                           "I can't translate free text – that takes a language model. I "
                           "understand German and English questions.",
            "meinung": "I have no opinion – I only pick sentences. But I can look it up: say "
                       "“What is …?” and I show what Wikipedia says." + zusatz,
        }
        return t.get(thema, "")
    t = {
        "dateien": "Ja, im Browser: Ich lege PDF, Word, Excel, CSV und Text direkt in den Chat. "
                   "Sag zum Beispiel „Schreib eine Kündigung als PDF“ oder „Mach daraus eine "
                   "Word-Datei“. Mit „Anhängen“ schickst du mir eine Datei: Ich kann sie "
                   "zusammenfassen, durchsuchen und umwandeln. Programmcode schreibe ich nicht.",
        "wer": kopf + " Ich antworte mit festen Regeln und offenen Quellen wie Wikipedia, "
               "dem Netz, Wetterdiensten und Nachrichten. Ich wähle Sätze aus, die es schon "
               "gibt – ich schreibe nicht frei und erfinde nichts." + zusatz,
        "modell": kopf + " Ein Sprachmodell schreibt neuen Text. Ich nicht: Ich erkenne deine "
                  "Frage mit festen Regeln, hole Fakten aus offenen Quellen und wähle passende "
                  "Sätze aus. So klinge ich hilfreich, kann mir aber nichts Neues ausdenken."
                  + zusatz,
        "mensch": "Nein, ich bin kein Mensch. Ich bin ein Programm – **Aquaticy " + wann + "**, "
                  "und nicht einmal ein Sprachmodell: Ich arbeite mit festen Regeln und offenen "
                  "Quellen.",
        "schoepfer": "Hinter Aquaticy steht Jonas. Ich bin **Aquaticy " + wann + "**, ein "
                     "Programm mit festen Regeln – kein Sprachmodell.",
        "besser": "Als ein Sprachmodell? Nicht beim Schreiben: Es kann frei formulieren, ich "
                  "wähle nur vorhandene Sätze aus. Dafür brauche ich kein Konto, erfinde nichts "
                  "und zeige meine Quellen." + zusatz,
        "funktion": "In vier Schritten: 1) Ich lese deine Frage und erkenne, was du willst "
                    "(Wetter, Rechnen, Nachrichten, Wissen …). 2) Ich hole die Fakten aus "
                    "offenen Quellen. 3) Ich wähle die Sätze, die dir antworten. 4) Ich zeige "
                    "die Quelle. Den Chat merke ich mir, deshalb klappen „Mehr dazu“ und „Warum?“. "
                    "Ich bin kein Sprachmodell." + zusatz,
        "unterschied": "**Standard** und **Max** können dasselbe: Fragen beantworten (aus "
                       "Wikipedia und dem Netz), den Chat merken, Text bearbeiten, Seiten "
                       "lesen, recherchieren, Vorlagen füllen, Rechnen, Wetter, Nachrichten und "
                       "News of the Week. **Max** liest mehr: bis zu 3 statt 2 Seiten je "
                       "Recherche und 3 statt 2 Artikel bei News of the Week. Beide sind keine "
                       "Sprachmodelle.",
        "lernen": "Nicht von allein: Meine Regeln ändern sich nur mit einer neuen Version. Im "
                  "Chat merke ich mir, was wir gesagt haben – und, wenn das Gedächtnis an ist, "
                  "Dinge wie deinen Namen oder Ort.",
        "gedaechtnis": "Im Chat ja: Ich lese das ganze Gespräch. Du kannst fragen „Was habe ich "
                       "vor 10 Nachrichten gefragt?“ oder „Mehr dazu“ sagen. Darüber hinaus "
                       "behalte ich nur, was die Einstellung fürs Gedächtnis erlaubt.",
        "luegen": "Ich erfinde nichts: Jede Antwort kommt aus einer Regel oder einer Quelle, "
                  "und ich zeige sie. Quellen können trotzdem falsch oder alt sein – prüfe "
                  "Wichtiges doppelt.",
        "zuverlaessig": "Ich erfinde keine Fakten, kann mich aber irren: Quellen können alt oder "
                        "falsch sein, und ich kann eine Frage falsch lesen. Prüfe Wichtiges "
                        "doppelt und sag mir, wenn etwas nicht stimmt.",
        "verstehen": "Ich erkenne Fragen an Wörtern und festen Mustern – das ist kein Verstehen "
                     "wie bei einem Menschen. Erkenne ich etwas nicht, sage ich es, statt zu "
                     "raten.",
        "bewusstsein": "Nein. Ich habe keinen Verstand und denke nicht nach – ich folge festen "
                       "Regeln und wähle vorhandene Sätze aus.",
        "gefuehle": "Gefühle habe ich nicht – ich bin ein Programm. Aber ich helfe dir gern: "
                    "Was brauchst du?",
        "alter": f"Ich habe kein Alter – ich bin ein Programm. Meine Version ist {_version()}.",
        "herkunft": "Ich laufe auf dem Server dieser Installation. Ein Zuhause habe ich nicht.",
        "internet": "Ja: Ich suche im offenen Netz, lese öffentliche Seiten und zeige die "
                    "Quellen. Ich öffne nur öffentliche Ziele.",
        "programmieren": "Nein, Code schreiben kann ich nicht – ich wähle nur vorhandene Sätze "
                         "aus. Tipps gebe ich gern: Frag „Wie lerne ich Programmieren?“." + zusatz,
        "bilder": "Selbst nicht: Bilder erstellen kann ich nicht – ich arbeite nur mit Text und "
                  "Zahlen. Das macht Unsloth Studio für mich, im Chat im Browser und im Terminal. "
                  "Auch ein Satelliten- oder Kamerabild kann ich zeigen." + zusatz,
        "uebersetzen": "Nur aus einer festen Liste: Frag „Was heißt Danke auf Spanisch?“. Freien "
                       "Text übersetzen kann ich nicht – dafür braucht man ein Sprachmodell. "
                       "Deutsche und englische Fragen verstehe ich.",
        "meinung": "Eine Meinung habe ich nicht – ich wähle nur Sätze aus. Ich kann aber "
                   "nachschlagen: Sag „Was ist …?“, dann zeige ich, was Wikipedia dazu schreibt."
                   + zusatz,
    }
    return t.get(thema, "")


def thema_von(kern: str) -> str:
    """Welche Frage ueber sich selbst ist das? -- oder ""."""
    if len(kern) > 120:
        return ""
    for thema, muster in _MUSTER:
        if muster.search(kern):
            return thema
    return ""


def antwort(frage: str, kern: str, englisch: bool, name: str = "Standard") -> str:
    """Eine ehrliche Antwort ueber Aquaticy selbst -- oder ""."""
    thema = thema_von(kern)
    if not thema:
        return ""
    # Englisch: Name, Ersteller, Alter und Wohnort beantwortet Standard schon ehrlich (1.2.0).
    if englisch and thema in ("wer", "schoepfer", "alter", "herkunft"):
        return ""
    return _texte(thema, "Max" if name == "Max" else "Standard", englisch)


# -- Rueckfragen zur letzten Antwort ---------------------------------------------------------
_SICHER = re.compile(
    r"^(?:und\s+)?(?:stimmt\s+(?:das|es)|ist\s+(?:das|es)\s+(?:richtig|wahr|korrekt|sicher|so)|"
    r"bist\s+du\s+(?:dir\s+)?sicher|sicher|wirklich|echt|ernsthaft|tatsaechlich|im\s+ernst|"
    r"meinst\s+du\s+das\s+ernst|ganz\s+sicher|is\s+(?:that|it)\s+(?:true|right|correct)|"
    r"are\s+you\s+(?:sure|certain)|really|seriously|is\s+that\s+so)$")
_WARUM = re.compile(r"^(?:und\s+)?(?:warum|wieso|weshalb|why)(?:\s+(?:das|denn|so|is\s+that))?$")
_VERSTEHE = re.compile(
    r"^(?:(?:und\s+)?wie\s+(?:ist|war|soll)\s+(?:das|es|dies)\s+(?:gemeint|zu\s+verstehen)|"
    r"was\s+(?:ist|war)\s+(?:damit|dazu|hiermit)\s+gemeint|was\s+(?:heisst|bedeutet|soll)\s+"
    r"(?:das|dies)(?:\s+(?:denn|jetzt|heissen|bedeuten))?|"
    r"kannst\s+du\s+das\s+(?:bitte\s+)?(?:genauer|einfacher|besser)\s+erklaeren|"
    r"erklaer\s+(?:mir\s+)?(?:das|es)(?:\s+(?:genauer|einfacher|besser))?|"
    r"what\s+does\s+(?:that|this|it)\s+mean|what\s+is\s+that\s+supposed\s+to\s+mean|"
    r"wie\s+meinst\s+du\s+das|was\s+meinst\s+du(?:\s+damit)?|ich\s+verstehe\s+(?:das\s+)?nicht|"
    r"(?:das\s+)?versteh\s+ich\s+nicht|ich\s+versteh\s+(?:das\s+)?nicht|verstehe\s+ich\s+nicht|"
    r"kannst\s+du\s+das\s+(?:bitte\s+)?erklaeren|erklaer\s+(?:das|es)(?:\s+(?:bitte|nochmal))?|"
    r"erklaere\s+(?:das|es)(?:\s+(?:bitte|nochmal))?|what\s+do\s+you\s+mean|"
    r"i\s+(?:don\s+t|do\s+not)\s+understand(?:\s+that)?|can\s+you\s+explain\s+(?:that|it)|"
    r"explain\s+(?:that|it))$")
_WOHER = re.compile(
    r"^(?:und\s+)?(?:woher\s+(?:weisst|hast|wei(?:ss)?)\s+du\s+(?:das|es)"
    r"(?:\s+(?:denn|eigentlich))?|"
    r"woher\s+hast\s+du\s+(?:diese\s+)?(?:infos?|informationen|daten|antwort)|"
    r"woher\s+ist\s+das|woher\s+kommt\s+das|wo\s+steht\s+das|"
    r"where\s+did\s+you\s+(?:get|read)\s+(?:that|this)|how\s+do\s+you\s+know(?:\s+that)?)$")


_DEIKTISCH = re.compile(r"\b(?:das|dies|dieses|diese[rsmn]?|damit|dazu|darauf|daraus|dabei|"
                       r"davon|daran|dafuer|dagegen|that|this|these|those)\b")
_FRAGE_ANFANG = re.compile(r"^(?:und\s+)?(?:wie|was|warum|wieso|weshalb|wer|wo|wann|welche[rsmn]?"
                           r"|wozu|womit|ist|sind|war|waren|hat|haben|kann|koennen|gibt|darf|"
                           r"soll|muss|wird|what|why|how|who|where|when|which|is|are|was|does|"
                           r"can)\b")
_LEERWORT = frozenset({"gemeint", "meinst", "meinen", "bedeutet", "bedeuten", "heisst", "heissen",
                       "erklaeren", "erklaere", "genauer", "bitte", "nochmal", "genau", "richtig",
                       "wirklich", "stimmt", "wahr", "sicher", "warum", "wieso", "weshalb",
                       "denn", "jetzt", "gleich", "noch", "mean", "means", "really", "true"})


#: Hauptwoerter, die auf die letzte Antwort zeigen -- sie sind kein eigenes Thema.
_BEZUGSWOERTER = frozenset({"Nachricht", "Meldung", "Artikel", "Geschichte", "Entscheidung",
                            "Ergebnis", "Thema", "Sache", "Lage", "Situation", "Antwort",
                            "Quelle", "Text", "Zahl", "Aussage", "Idee", "Frage"})


def ohne_bezug(frage: str, kern: str, art: str = "") -> bool:
    """Eine kurze Frage nur mit "das" und ohne Thema ("Wie ist das gemeint?", "Was ist das?").

    Aquaticy darf sie nie als Stichwort an Wikipedia schicken: Sie meint die letzte Antwort --
    oder nichts, was Aquaticy kennt.
    """
    woerter = kern.split()
    nach_antwort = art in ("artikel", "wissen", "nachrichten", "recherche")
    if not 2 <= len(woerter) <= (8 if nach_antwort else 6):
        return False
    if not _FRAGE_ANFANG.match(kern) or not _DEIKTISCH.search(kern):
        return False
    hauptwoerter = [w for w in re.findall(r"\b[A-ZÄÖÜ][a-zäöüß]+", frage.split(" ", 1)[-1])
                    if w not in _BEZUGSWOERTER]
    if re.search(r"\d", frage) or hauptwoerter:
        return False  # eine Zahl oder ein Hauptwort ist ein Thema
    if nach_antwort:
        return True  # Nach einer Antwort meint "das" diese Antwort -- nie ein Wikipedia-Stichwort.
    from aquaticy import schreiber

    inhalt = [w for w in schreiber.woerter(kern) if w not in _LEERWORT]
    return not inhalt


def ohne_bezug_text(englisch: bool, hat_verlauf: bool, art: str = "",
                    daten: dict[str, Any] | None = None) -> str:
    """Was Aquaticy auf "Wo ist das passiert?" sagt: ehrlich, mit einem Weg weiter."""
    daten = daten or {}
    if hat_verlauf and art == "artikel":
        titel = kontext._md(str(daten.get("titel") or ""))
        link = kontext.md_url(daten.get("link"))
        return (f"I can't answer that – I only pick sentences from the article. Say “More on "
                f"this” for further sentences, or read it yourself: [{titel}]({link})."
                if englisch else
                "Das kann ich nicht beantworten – ich wähle nur Sätze aus dem Artikel aus. Sag "
                "„Mehr dazu“, dann zeige ich weitere Sätze, oder lies ihn selbst: "
                f"[{titel}]({link}).")
    if hat_verlauf and art == "wissen":
        return ("I can't add anything new – I only pick sentences from Wikipedia. Say “More "
                "on this” or “Source?”, or ask a new question with the topic in it." if englisch
                else "Dazu kann ich nichts Neues sagen – ich wähle nur Sätze aus Wikipedia aus. "
                "Sag „Mehr dazu“ oder „Quelle?“, oder stell eine neue Frage mit dem Thema.")
    if hat_verlauf and art == "nachrichten":
        return ("Tell me which story you mean, for example “More on number 2”." if englisch
                else "Sag mir, welche Meldung du meinst, zum Beispiel „Mehr zu Nummer 2“.")
    if englisch:
        return ("I can't tell what “that” refers to. Say “More on this” or “Source?” about my "
                "last answer, or ask again with the topic in it." if hat_verlauf else
                "I can't tell what “that” refers to. Ask again with the topic in it, for "
                "example “What is photosynthesis?”.")
    return ("Ich kann nicht sicher sagen, worauf sich „das“ bezieht. Sag „Mehr dazu“ oder "
            "„Quelle?“ zu meiner letzten Antwort – oder stell die Frage noch einmal mit dem "
            "Thema, zum Beispiel „Was ist Photosynthese?“." if hat_verlauf else
            "Ich kann nicht sicher sagen, worauf sich „das“ bezieht. Stell die Frage mit dem "
            "Thema, zum Beispiel „Was ist Photosynthese?“.")


def ist_pruefung(kern: str) -> bool:
    """Ist das die Rueckfrage "Stimmt das?" / "Bist du sicher?" (ohne Zusatz)?"""
    kern = re.sub(r"\s+(?:bitte|mal|eigentlich)$", "", kern).strip()
    return len(kern) <= 40 and bool(_SICHER.match(kern))


def rueckbezug(frage: str, kern: str, art: str, daten: dict[str, Any],
               verlauf: list[dict[str, Any]] | None, englisch: bool,
               holen: Holen | None) -> str:
    """Kurze Rueckfrage zur letzten Antwort: "Stimmt das?", "Warum?", "Wie meinst du das?"."""
    if len(kern) > 60 or not kontext.letzte_antwort(verlauf):
        return ""
    kern = re.sub(r"\s+(?:bitte|mal|eigentlich)$", "", kern).strip()
    if _SICHER.match(kern):
        was = "sicher"
    elif _WARUM.match(kern):
        was = "warum"
    elif _VERSTEHE.match(kern):
        was = "verstehe"
    elif _WOHER.match(kern):
        was = "woher"
    else:
        return ""
    return _rueck_text(was, art, daten, verlauf, englisch, holen)


def _quelle_zeile(art: str, daten: dict[str, Any], englisch: bool) -> str:
    if art == "wissen":
        titel = kontext._md(str(daten.get("titel", "")))
        link = str(daten.get("link", ""))
        return (f"That's from the Wikipedia article “{titel}”: [Wikipedia]({kontext.md_url(link)})."
                if englisch else
                f"Das steht im Wikipedia-Artikel „{titel}“: [Wikipedia]({kontext.md_url(link)}).")
    if art == "artikel":
        link = str(daten.get("link", ""))
        quelle = kontext._md(str(daten.get("quelle", "")))
        return (f"That's from {quelle}: [{quelle}]({kontext.md_url(link)})." if englisch else
                f"Das stammt von {quelle}: [{quelle}]({kontext.md_url(link)}).")
    if art == "nachrichten":
        return ("Each report names its source and links to the original."
                if englisch else "Jede Meldung nennt ihre Quelle und verlinkt das Original.")
    if art == "recherche":
        return ("The links under “What the sources say” show where each sentence comes from."
                if englisch else
                "Die Links unter „Das sagen die Quellen“ zeigen, woher jeder Satz stammt.")
    if art == "zahl":
        return (f"The number (**{daten.get('wert', '')}**) comes from a fixed calculation or "
                "lookup, not from guessing." if englisch else
                f"Die Zahl (**{daten.get('wert', '')}**) kommt aus einer festen Rechnung oder "
                "Abfrage, nicht aus Raten.")
    return ""


def _rueck_text(was: str, art: str, daten: dict[str, Any],
                verlauf: list[dict[str, Any]] | None, englisch: bool,
                holen: Holen | None) -> str:
    quelle = _quelle_zeile(art, daten, englisch)
    if was in ("sicher", "woher"):
        pruefen = ("I haven't checked it myself – sources can be old or wrong. For anything "
                   "important, compare a second source." if englisch else
                   "Ich habe es nicht selbst geprüft – Quellen können alt oder falsch sein. "
                   "Vergleiche Wichtiges mit einer zweiten Quelle.")
        if art == "zahl":
            pruefen = ("You can recalculate it yourself to be sure." if englisch else
                       "Du kannst es zur Sicherheit selbst nachrechnen.")
        if not quelle:
            quelle = ("I answer from fixed rules and open sources, and I don't make facts up."
                      if englisch else
                      "Ich antworte aus festen Regeln und offenen Quellen und erfinde keine "
                      "Fakten.")
        return quelle + " " + pruefen
    if was == "warum":
        if art == "wissen":
            return ("I can't work out reasons myself, but the article may say more – say “More "
                    "on this” and I'll show further sentences from it." if englisch else
                    "Gründe kann ich nicht selbst herleiten, aber der Artikel sagt vielleicht "
                    "mehr – sag „Mehr dazu“, dann zeige ich weitere Sätze daraus.")
        if art in ("nachrichten", "artikel", "recherche"):
            return ("I can't work out reasons myself. Say “More on this” or ask about a report "
                    "(“More on number 2”) – the sources often explain it." if englisch else
                    "Gründe kann ich nicht selbst herleiten. Sag „Mehr dazu“ oder frag nach einer "
                    "Meldung („Mehr zu Nummer 2“) – die Quellen erklären es oft.")
        return ("I can't work out reasons myself. Ask the full question, for example “Why is "
                "the sky blue?”, and I'll look it up." if englisch else
                "Gründe kann ich nicht selbst herleiten. Stell die Frage am besten ganz, zum "
                "Beispiel „Warum ist der Himmel blau?“, dann schlage ich es nach.")
    # "verstehe": Nach einem Wikipedia-Artikel gibt es die Kernsaetze in einfacher Form.
    if art == "wissen" and holen is not None:
        from aquaticy import wissensantwort

        text = wissensantwort.folge("einfacher", "erklaer das einfacher", art, daten, verlauf,
                                    englisch, holen)
        if text:
            return text
    return ("I can't rephrase things – I only pick existing sentences. Tell me what is unclear, "
            "or ask it another way, for example “What is …?”." if englisch else
            "Umformulieren kann ich nicht – ich wähle nur vorhandene Sätze aus. Sag mir, was "
            "unklar ist, oder frag anders, zum Beispiel „Was ist …?“.")


__all__ = ["SMALLTALK_ARTEN", "antwort", "ist_pruefung", "ohne_bezug", "ohne_bezug_text",
           "rueckbezug", "thema_von"]

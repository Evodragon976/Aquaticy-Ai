"""Audiodateien im Chat: Aquaticy spricht einen Text und legt ihn als MP3 ab (21.1.4).

Drei Wege fuehren hierher, wie bei Bildern (``bilder_chat.py``):

* links "Audio" gewaehlt (``Toolbox.medien_art``, 21.3.4; vorher der Befehl ``/sprache``),
* "Erstelle ein Audio ..." oder "Mach daraus eine Audiodatei" im normalen Chat,
* das Werkzeug ``create_audio``, wenn das Sprachmodell es selbst fuer noetig haelt.

Ein Sprachmodell schreibt den Text und spricht ihn. Aquaticy Standard und Max schreiben keine
eigenen Texte: Sie sprechen die eigenen Worte (:func:`gesagt`) oder die letzte Antwort.

Es geht nur gesprochene Sprache, keine Musik und keine Geraeusche. Die Stimmen sind die eingebauten
der Modelle aus ``unsloth_modelle.SPRACHE``; eine fremde Stimme nachmachen kann Aquaticy nicht.
Lange Texte spricht es in Stuecken (:func:`stuecke`) und fuegt sie zusammen.
"""

from __future__ import annotations

import io
import re
import wave
from collections.abc import Callable
from typing import Any

from aquaticy.unsloth_texte import Meldung

#: So viel spricht Aquaticy in eine Datei: rund eine Viertelstunde.
MAX_ZEICHEN = 12_000
#: So lang ist ein Stueck ungefaehr. In kurzen Stuecken klingen die Modelle am besten.
STUECK, LAENGSTES_STUECK = 320, 760
#: Der Auftrag ("Erstelle ein Audio ...") steht vorn. Danach kommt vielleicht ein langer Text.
KOPF = 600
#: So viele Sekunden Pause sind zwischen Stuecken und zwischen Absaetzen.
PAUSE, ABSATZ = 0.2, 0.6

AUDIO_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "create_audio",
        "description": (
            "Spricht einen Text mit einer Stimme und legt ihn als Audiodatei (MP3) in den Chat. "
            "Nur, wenn der Nutzer eine Audiodatei, Sprachnachricht oder Aehnliches haben will. "
            "Es geht nur gesprochene Sprache: Will er Musik oder Geraeusche, sag, dass das nicht "
            "geht. Die Datei steht danach unter deiner Antwort."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": (
                    "Der ganze Text, genau so, wie er gesprochen wird: ohne Ueberschrift, "
                    "Formatierung und Regieanweisungen. Gibt der Nutzer den Text vor, nimm ihn "
                    "woertlich. Sonst schreib ihn selbst, in der Sprache des Nutzers.")},
                "title": {"type": "string", "description": "Ein kurzer Titel."},
                "voice": {"type": "string", "enum": ["frau", "mann"], "description": (
                    "Nur, wenn der Nutzer es will.")},
            },
            "required": ["text"],
        },
    },
}

ZU_LANG = "Der Text ist zu lang. Höchstens {} Zeichen gehen in eine Audiodatei."
KEINE_SPRICHT = ("Keine installierte Stimme spricht diese Sprache. Supertonic 3 spricht viele "
                 "Sprachen. Du kannst es in den Einstellungen installieren.")
NUR_AUFTRAG = (
    "Standard und Max schreiben keine eigenen Texte. Schreib genau, was ich sprechen soll, zum "
    "Beispiel: „Erstelle ein Audio: Guten Morgen“. Oder wähle im Modell-Menü ein Sprachmodell, "
    "das den Text schreibt.",
    "Standard and Max don't write their own texts. Write exactly what I should say, for example: "
    "“Create an audio file: Good morning”. Or pick a language model in the model menu that writes "
    "the text.")
NUR_SPRACHE = (
    "Aquaticy kann Texte sprechen. Musik und Geräusche kann es nicht erzeugen.",
    "Aquaticy can speak texts. It can't create music or sounds.")

# ---------------------------------------------------------------------------------------------
# Den Wunsch erkennen
# ---------------------------------------------------------------------------------------------

_AUDIO = (r"(?:audios?(?:[\s-]?(?:datei(?:en)?|aufnahmen?|nachricht(?:en)?|spur(?:en)?|version|"
          r"fassung|files?|messages?|clips?|tracks?|recordings?))?|"
          r"mp3s?(?:-?\s?datei(?:en)?|\s+files?)?|"
          r"sprach(?:datei(?:en)?|nachricht(?:en)?|aufnahmen?|memos?)|"
          r"ton(?:datei(?:en)?|aufnahmen?)|h(?:ö|oe)rb(?:uch|ücher|uecher)|h(?:ö|oe)rdatei(?:en)?|"
          r"voice[\s-]?(?:messages?|memos?|notes?|overs?|recordings?)|sound\s?files?|"
          r"speech\s+(?:files?|recordings?))(?![\w-])")
#: "Erstelle ein Audio-Skript", "make an audio player": Dahinter beginnt etwas anderes.
_ANDERES = re.compile(
    rf"\b{_AUDIO}[\s-]+(?:player|spieler|converter|konverter|skripts?|scripts?|library|editor|"
    r"apps?|driver|treiber|ger(?:ä|ae)te?|einstellung\w*|settings?|books?|b(?:ü|ue)cher|guides?|"
    r"formate?|formats?|probleme?|abspielen|play|(?:mit|in|with|using|per)\s+(?:python|"
    r"javascript|ffmpeg|html|code|einem?\s+skript|a\s+script))\b", re.IGNORECASE)
#: "Transkribiere diese Audiodatei", "Ich will mein altes Audio löschen": Es gibt schon eines.
_TUN = (r"(?:umwandeln|wandel\w*|wandle|konvertier\w*|convert|transkribier\w*|transcribe|"
        r"abspielen|spiele?|play|herunterladen|download|schneiden|l(?:ö|oe)sch\w*|delete|such\w*|"
        r"finden?|kauf\w*|buy|anh(?:ö|oe)ren|listen|zusammenfassen|fasse?|summari[sz]e)")
_HOEFLICH = (r"(?:(?:bitte|please|hey|hi|hallo|ok|okay|und|and|jetzt|now|dann|then|aquaticy|also|"
             r"los|nun)[\s,!:]+)*")
_KANNST = (r"(?:(?:kannst|k(?:ö|oe)nntest|w(?:ü|ue)rdest)\s+du|kann\s+aquaticy|"
           r"(?:can|could|would|will)\s+you|ich\s+(?:m(?:ö|oe)chte|will|h(?:ä|ae)tte\s+gerne?)|"
           r"i\s+(?:want|would\s+like|'d\s+like)(?:\s+you)?(?:\s+to)?|"
           r"i['’]d\s+like(?:\s+you\s+to)?)")
_MACH = (r"(?:erstell(?:e|en|t)?|generier(?:e|en|t)?|erzeug(?:e|en|t)?|mach(?:e|en|t)?|"
         r"nimm|nehmen|aufnehmen|gib|geben|schick(?:e|en)?|sende?|leg(?:e|en)?|produzier(?:e|en)?|"
         r"create|generate|make|produce|record|give|send)")
_LIES = (r"(?:lies|lese|lesen|vorlesen|sprich|spreche|sprechen|sag|sage|sagen|einsprechen|"
         r"read|say|speak|narrate)")
#: Zwischen Verb und "Audio" stehen nur kleine Woerter und Eigenschaften, nie ein anderes Werk:
#: "Erstelle ein Video mit Audio", "Schreib eine Liste der Hörbücher".
_WORTE = (r"(?:(?!(?:f(?:ü|ue)r|for|zu[mr]?|to|(?:ü|ue)ber|about|mit|with|wie|how|als|as|von|of|"
          r"kein\w*|no|not|nicht|und|and|oder|or|\w*videos?|clips?|\w*filme?|\w*bild\w*|fotos?|"
          r"images?|pictures?|\w*listen?|lists?|tabellen?|tables?|pdfs?|word|excel|datei\w*|"
          r"files?|mein\w*|dein\w*|my|your)\b)[\w\"„“'’-]+,?\s+)")
#: "Erstelle ein Audio ...", "Mach mir bitte daraus eine MP3"
_ERSTELLE = re.compile(
    rf"^{_HOEFLICH}(?:{_KANNST}\s+)?{_HOEFLICH}(?:{_MACH}\s+)?{_WORTE}{{0,7}}?{_AUDIO}",
    re.IGNORECASE)
_MOECHTE = re.compile(rf"^{_HOEFLICH}(?:ich\s+(?:m(?:ö|oe)chte|will|h(?:ä|ae)tte\s+gerne?)|"
                      r"i\s+(?:want|would\s+like)|i['’]d\s+like)\b", re.IGNORECASE)
_VERB = re.compile(rf"\b(?:{_MACH}|{_LIES})\b", re.IGNORECASE)
#: "Lies das als Audiodatei vor", "Sprich diesen Text als MP3: ..."
_ALS = re.compile(
    rf"^{_HOEFLICH}(?:(?:{_KANNST}\s+)?{_HOEFLICH}(?:{_MACH}|{_LIES})\b|"
    rf"{_KANNST}\s+(?=.{{0,400}}\b(?:{_MACH}|{_LIES})\s*[?.!]*\s*$))"
    r".{0,400}?\b(?:als|as|in(?:\s+(?:eine[rmn]?|an?))?)\s+"
    rf"(?:(?:eine?n?|an?)\s+)?{_AUDIO}", re.IGNORECASE | re.DOTALL)
_GIBT_ES_SCHON = re.compile(
    rf"^{_HOEFLICH}(?:{_KANNST}\s+)?{_HOEFLICH}{_TUN}\b|\b{_TUN}\s*[?.!]*\s*$", re.IGNORECASE)
_FRAGT = re.compile(
    r"^\s*(?:wie\b|how\b|was\b|what\b|warum\b|wieso\b|why\b|womit\b|welche\w*\b|which\b|wo\b|"
    r"where\b|wer\b|who\b|wann\b|when\b|kann\s+(?:man|ich)\b|can\s+(?:i|one)\b)", re.IGNORECASE)
#: Darum geht es nicht: Musik und Geraeusche macht kein Sprachmodell.
_KEINE_STIMME = re.compile(
    r"\b(?:musik\w*|klavier\w*|melodie\w*|beats?|songs?|lied(?:er)?|music\w*|piano|melod\w*|"
    r"soundeffekte?|ger(?:ä|ae)usche?n?|gezwitscher|regen(?:rauschen)?|meeresrauschen|"
    r"sound\s+effects?|noises?|(?:bellt|miaut|barks?|barking|meows?)|vogelgezwitscher)\b",
    re.IGNORECASE)
_ZITAT = re.compile(r"[„“\"»«](?=\S)(.{2,}?)[“”\"«»](?!\w)", re.DOTALL)
#: "..., das Guten Morgen sagt", "that says hello"
_DAS_SAGT = re.compile(
    r"\b(?:das|die|in\s+de(?:m|r)|wo|worin)\s+(?:(?:du|aquaticy|eine?\s+stimme)\s+)?(.{2,}?)\s+"
    r"(?:sags?t|spricht|sprichst|gesagt\s+wird|gesprochen\s+wird)\s*[.!?]*\s*$|"
    r"\b(?:that|which|saying|where\s+you)\s*(?:says?|reads?)?\s+(.{2,}?)\s*$",
    re.IGNORECASE | re.DOTALL)
#: "Sag: ...", "Sprich den folgenden Text ..."
_SAG = re.compile(
    rf"^{_HOEFLICH}{_LIES}(?:\s+(?:bitte|mal|mir|uns|jetzt|nur|me|us|please|vor|aus|out|aloud|"
    r"loud))*(?:\s+(?:den|die|das|diesen|dieses|folgende[nsrm]?|the|this|following|text|satz|"
    r"s(?:ä|ae)tze|worte|sentence|words)\b)*\s*[:,-]?\s+(.+)$", re.IGNORECASE | re.DOTALL)
#: "Eine Geschichte über einen Fuchs", "Erzähl mir einen Witz": Den Text muss erst jemand schreiben.
_SCHREIB = re.compile(
    rf"^{_HOEFLICH}(?:{_KANNST}\s+)?{_HOEFLICH}(?:(?:erz(?:ä|ae)hl|schreib|erfind|dicht|reim|"
    r"erkl(?:ä|ae)r|beschreib|(?:ü|ue)bersetz|begr(?:ü|ue)(?:ß|ss)|gratulier)(?:e|en)?|fasse?|"
    r"denk\w*\s+dir|tell|write|invent|explain|describe|translate|summari[sz]e|greet|"
    r"(?:eine?n?|an?)\s+(?:[\w-]+\s+){0,3}?(?:\w*geschichte|gedicht|witz|m(?:ä|ae)rchen|"
    r"begr(?:ü|ue)(?:ß|ss)ung|\w*rede|ansage|vortrag|\w*zusammenfassung|h(?:ö|oe)rspiel|"
    r"erz(?:ä|ae)hlung|meditation|\w*gru(?:ß|ss)|story|poem|joke|greeting|speech|fairy\s?tale|"
    r"announcement|summary|bedtime\s+story))\b", re.IGNORECASE)
#: Damit ist die letzte Antwort gemeint.
_DAVOR = re.compile(
    r"^\W*(?:daraus|davon|das|dies(?:es)?|es|(?:deine?|die)\s+(?:letzte\s+)?antwort|"
    r"(?:den|diesen|die|diese|das)\s+(?:text|geschichte|gedicht|zusammenfassung|rezept|artikel|"
    r"mail|brief)|(?:it|that|this)|(?:your|the)\s+(?:last\s+)?answer|"
    r"(?:the|this|that)\s+(?:text|story|poem|summary|recipe|article|letter))\W*"
    r"(?:(?:vor|bitte|please|aus|out|aloud)\W*)*$", re.IGNORECASE)


def will_audio(text: str) -> bool:
    """Will hier jemand eine Audiodatei? Im Zweifel nein.

    "Lies mir das vor" allein ist keine Datei, und "Wie erstelle ich ein Audio?" ist eine Frage.
    """
    # Nur der Auftrag zaehlt, nicht der Text dahinter: "Erstelle ein Audio: Wir suchen den Fuchs."
    worte = " ".join(re.split(r"[:\n]", _ZITAT.sub(" ", str(text or "")).strip(), maxsplit=1)[0]
                     .split())[:KOPF]
    if (not worte or _FRAGT.match(worte) or _ANDERES.search(worte)
            or _GIBT_ES_SCHON.search(worte)):
        return False
    vorn = _ERSTELLE.match(worte)
    # Ohne Verb zaehlt es nur ganz vorn: "Eine Audiodatei mit ..." ja, "Ich mag Audio" nein.
    if vorn and (_VERB.search(vorn.group()) or _VERB.search(worte[vorn.end():][-20:])
                 or _MOECHTE.match(worte)
                 or re.match(rf"^{_HOEFLICH}(?:eine?n?|an?)\s+{_AUDIO}\s+(?:mit|von|aus|in|with|of|"
                             r"that|saying|das|die)\b", worte, re.IGNORECASE)):
        return True
    return bool(_ALS.match(worte))


def gesagt(text: str) -> str:
    """Der Text, der gesprochen werden soll, wenn er schon dasteht. Sonst "": Es ist ein Auftrag.

    "Erstelle ein Audio: Guten Morgen" -> "Guten Morgen", "... mit einer Geschichte" -> "".
    Ist links "Audio" gewaehlt, darf der Text auch ganz allein stehen.
    """
    roh = str(text or "").strip()
    flach = " ".join(roh.split())
    if not flach:
        return ""
    zitat = _ZITAT.search(roh)
    bestellt = will_audio(flach)
    lies = _SAG.match(roh)
    if zitat and (bestellt or lies):
        return zitat.group(1).strip()
    if meint_antwort(flach) or (not bestellt and _SCHREIB.match(flach[:KOPF])):
        return ""
    if bestellt:
        kopf, trenner, rest = roh.partition(":")
        if trenner and len(kopf) <= 200 and re.search(r"\w{2}", rest):
            return rest.strip()
        sagt = _DAS_SAGT.search(roh)
        return (sagt.group(1) or sagt.group(2) or "").strip() if sagt else ""
    return lies.group(1).strip() if lies else roh


def meint_antwort(text: str) -> bool:
    """ "Mach daraus ein Audio", "Lies deine letzte Antwort": Gemeint ist, was schon dasteht."""
    worte = " ".join(str(text or "").split())
    if _DAVOR.match(worte):
        return True
    ohne = re.sub(rf"\b(?:als|as|in|zu)?\s*(?:eine?[rnm]?|an?)?\s*{_AUDIO}|\b(?:{_MACH}|{_LIES})\b|"
                  rf"\b(?:{_KANNST}|mir|uns|me|us|bitte|please|mal|jetzt|vor|um|noch|auch|"
                  r"nochmal)\b", " ", worte, flags=re.IGNORECASE)
    return bool(_DAVOR.match(ohne.strip(" ?.!,:"))) if ohne != worte else False


def kein_sprechen(text: str) -> bool:
    """ "Erstelle ein Audio mit Klaviermusik": Das geht nicht."""
    worte = " ".join(str(text or "").split())
    vorn = _ERSTELLE.match(worte[:KOPF])
    if vorn is None or _ZITAT.search(worte) or ":" in worte:
        return False
    rest = worte[vorn.end():]
    # "... mit einer Geschichte ueber ein Klavier" ist gesprochen.
    return bool(_KEINE_STIMME.search(rest)) and not re.search(
        r"geschichte|gedicht|text|erkl(?:ä|ae)r|story|poem|begr(?:ü|ue)(?:ß|ss)ung|nachricht|"
        r"(?:ü|ue)ber\b|about\b|sagt|says?\b|spricht|vorlesen", rest, re.IGNORECASE)


# ---------------------------------------------------------------------------------------------
# Text in Stuecke, Ton zusammen
# ---------------------------------------------------------------------------------------------

#: Dahinter endet kein Satz: "Dr. Meier", "z. B. so", "am 3. Mai", "J. S. Bach".
_ABKUERZUNG = re.compile(
    r"(?:\b(?:dr|prof|hr|fr|frl|st|nr|abs|art|bd|bzw|ca|evtl|ggf|inkl|max|min|mind|sog|tel|usf|vgl|"
    r"zzgl|jan|feb|apr|jun|jul|aug|sep|sept|okt|oct|nov|dez|dec|mr|mrs|ms|vs|approx|dipl|ing|"
    r"d\.\s?h|z\.\s?b|u\.\s?a|o\.\s?ä|i\.\s?d\.\s?r|e\.\s?g|i\.\s?e|str|\w)|\d{1,3})\.$",
    re.IGNORECASE)
_SATZENDE = re.compile(r"(?<=[.!?…])[\"“”»)]*\s+")


def _saetze(absatz: str) -> list[str]:
    saetze, stand, anfang = [], 0, 0
    for luecke in _SATZENDE.finditer(absatz):
        stand = luecke.end()
        satz = absatz[anfang:stand].strip()
        if _ABKUERZUNG.search(satz[-12:]):
            continue
        saetze.append(satz)
        anfang = stand
    rest = absatz[anfang:].strip()
    return [*saetze, *([rest] if rest else [])]


def _kuerzer(satz: str) -> list[str]:
    """Teilt einen riesigen Satz: am Komma, sonst zwischen zwei Woertern."""
    teile = []
    while len(satz) > LAENGSTES_STUECK:
        stelle = max(satz.rfind(z, STUECK // 2, LAENGSTES_STUECK) for z in (", ", "; ", " – "))
        if stelle < 0:
            stelle = satz.rfind(" ", STUECK // 2, LAENGSTES_STUECK)
        stelle = stelle + 1 if stelle > 0 else LAENGSTES_STUECK
        teile.append(satz[:stelle].strip())
        satz = satz[stelle:].strip()
    return [*teile, satz]


def stuecke(text: str) -> list[tuple[str, float]]:
    """Teilt *text* an Satzenden. Returns: jedes Stueck und die Pause danach in Sekunden."""
    fertig: list[tuple[str, float]] = []
    for absatz in re.split(r"\n+", str(text or "")):
        teile: list[str] = []
        for satz in (k for s in _saetze(" ".join(absatz.split())) for k in _kuerzer(s)):
            if teile and len(teile[-1]) + len(satz) < STUECK:
                teile[-1] += " " + satz
            elif re.search(r"\w", satz):
                teile.append(satz)
        fertig += [(teil, PAUSE if nr < len(teile) else ABSATZ)
                   for nr, teil in enumerate(teile, 1)]
    return fertig


def verbinden(toene: list[bytes], pausen: list[float]) -> bytes:
    """Setzt gesprochene Stuecke (WAV) zu einer Aufnahme zusammen. Raises: ValueError."""
    ziel, form = io.BytesIO(), None
    try:
        with wave.open(ziel, "wb") as aus:
            for nr, daten in enumerate(toene):
                with wave.open(io.BytesIO(daten)) as ton:
                    neu = ton.getnchannels(), ton.getsampwidth(), ton.getframerate()
                    if form is None:
                        form = neu
                        aus.setnchannels(neu[0])
                        aus.setsampwidth(neu[1])
                        aus.setframerate(neu[2])
                    elif neu != form:
                        raise ValueError("Die Stücke passen nicht zusammen.")
                    aus.writeframes(ton.readframes(ton.getnframes()))
                if nr + 1 < len(toene):
                    aus.writeframes(bytes(int(pausen[nr] * neu[2]) * neu[0] * neu[1]))
    except (wave.Error, EOFError) as exc:
        raise ValueError("Der Ton ist nicht lesbar.") from exc
    return ziel.getvalue()


def sprechtext(text: str) -> str:
    """Der Text, wie man ihn spricht: ohne Markdown, ohne Adressen."""
    from aquaticy.bloecke import als_klartext

    klar = als_klartext(str(text or "")[:MAX_ZEICHEN * 3])
    klar = re.sub(r"\(https?://[^\s)]*\)|https?://\S+", "", klar)
    klar = re.sub(r"^[ \t]*(?:-{3,}|[-+| \t]*-\+-[-+| \t]*)$", "", klar, flags=re.MULTILINE)
    klar = re.sub(r"^[ \t]*[-•☐☑][ \t]+", "", klar, flags=re.MULTILINE).replace(" | ", ", ")
    klar = re.sub(r"[ \t]+(?=[.,;:!?](?:\s|$))", "", klar)
    return re.sub(r"\n{3,}", "\n\n", klar).strip()


# ---------------------------------------------------------------------------------------------
# Sprechen
# ---------------------------------------------------------------------------------------------

def stimme(settings: Any, box: Any = None, sprache: str = "") -> str:
    """Das Modell, das spricht: im Chat ausgesucht, der Standard, sonst ein installiertes.

    *sprache*: Nur eines, das sie kann. Returns: "", wenn es keines gibt.
    """
    from aquaticy import unsloth_modelle, unsloth_setup, unsloth_studio

    if unsloth_setup.abgeschaltet():
        return ""
    spricht = unsloth_studio.studio(settings.data_dir).sprache
    alle = [k for k, m in unsloth_modelle.SPRACHE.items() if m.art == "stimme"]
    aus_dem_chat = str(getattr(box, "medien_modell", "") or "")
    return next((k for k in (aus_dem_chat, spricht.standard("stimme"), *alle)
                 if k in alle and spricht.da(k) and (not sprache or spricht.spricht(sprache, k))),
                "")


def _sprecher(kennung: str, wunsch: str, gewaehlt: str) -> str:
    """Wer spricht: der aus den Einstellungen -- ausser jemand will eine Frau oder einen Mann."""
    from aquaticy import unsloth_modelle

    modell = unsloth_modelle.SPRACHE[kennung]
    frau = {"frau": True, "mann": False}.get(wunsch.strip().lower())
    dran = next((s for s in modell.stimmen if s.kennung == gewaehlt), None)
    if frau is None or (dran is not None and dran.frau == frau):
        return gewaehlt
    return next((s.kennung for s in modell.stimmen if s.frau == frau), gewaehlt)


def sprechen(settings: Any, box: Any, text: str, wer: str,
             fortschritt: Callable[[dict[str, Any]], None],
             abbruch: Callable[[], bool]) -> tuple[bytes, str, str, float]:
    """Spricht *text*. Returns: die Datei, ihr Typ, der Name der Stimme und die Laenge.

    Raises: Meldung (mit einem Satz, warum es nicht ging), auch bei "Abbrechen".
    """
    from aquaticy import (
        bilder_chat,
        unsloth_modelle,
        unsloth_schnitt,
        unsloth_setup,
        unsloth_studio,
    )
    from aquaticy.weltsprachen import sprache_von

    klar = sprechtext(text)
    if not re.search(r"\w", klar):
        raise Meldung("Es gibt nichts zu sprechen.")
    if len(klar) > MAX_ZEICHEN:
        raise Meldung(ZU_LANG.format(MAX_ZEICHEN))
    lang = sprache_von(klar[:600]) or (
        "en" if str(getattr(box, "answer_language", "") or "").startswith("en") else "de")
    kennung = stimme(settings, box, lang)
    if not kennung:
        raise Meldung(KEINE_SPRICHT)
    studio = bilder_chat.studio_mit_platz(settings)
    sprecher = _sprecher(kennung, wer, studio.sprache.sprecher(kennung))
    teile = stuecke(klar)
    toene = []
    try:
        for nr, (stueck, _) in enumerate(teile):
            fortschritt({"phase": "sprechen", "geladen": nr, "gesamt": len(teile)})
            toene.append(studio.sprache.sprechen(stueck, lang, kennung, sprecher))
            if abbruch():
                raise unsloth_studio.Abgebrochen("Abgebrochen.")
    finally:  # Musste das Sprachmodell weichen, bekommt es seinen Platz gleich wieder.
        studio.zurueckgeben()
    try:
        wav = verbinden(toene, [pause for _, pause in teile])
    except ValueError as exc:
        raise Meldung("Unsloth Studio hat keinen Ton geliefert.") from exc
    with wave.open(io.BytesIO(wav)) as ton:
        sekunden = ton.getnframes() / max(1, ton.getframerate())
    modell = unsloth_modelle.SPRACHE[kennung]
    name = next((s.name for s in modell.stimmen if s.kennung == sprecher), "")
    wer_spricht = f"{modell.name}, {name}" if name else modell.name
    python = unsloth_setup.python_programm(settings.data_dir)
    try:
        if python is None:
            raise unsloth_schnitt.SchnittFehler("Unsloth Studio fehlt.")
        return (unsloth_schnitt.ausfuehren(str(python), "mp3", [wav]), "audio/mpeg", wer_spricht,
                sekunden)
    except unsloth_schnitt.SchnittFehler:  # Dann eben groesser, aber ueberall abspielbar.
        return wav, "audio/wav", wer_spricht, sekunden

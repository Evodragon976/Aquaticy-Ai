"""Das Modell automatisch waehlen (Dev settings, fuer jedes Konto).

Ist der Schalter an, muss der Nutzer nur noch schreiben: Aquaticy sieht sich
die Nachricht an und nimmt als Hauptmodell (Master) das, das dafuer am besten
passt -- fuer Code das Code-Modell, fuer ein "Hallo" das schnelle kleine. Die Agenten (Subagenten)
bleiben, wie sie sind: sie haengen am eingestellten Modell, nicht an dieser
Wahl.

"Moeglichst schnell" heisst hier: **kein zusaetzlicher Modellaufruf.** Die
Einordnung ist eine Handvoll Muster ueber der Nachricht und dauert unter
einer Millisekunde; die Liste der erreichbaren Modelle wird fuer eine halbe
Minute gemerkt. Eine Frage, die in keine Schublade passt, bekommt das
staerkste Arbeitsmodell -- nie ein schwaecheres, als ohne den Schalter.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

KATEGORIEN: dict[str, str] = {
    "code": "Programmieren",
    "schnell": "kurze Unterhaltung",
    "schreiben": "Texte schreiben",
    "recherche": "Recherche und Fragen",
}

CODE_WORT_RE = re.compile(
    r"\b(python|javascript|typescript|java|kotlin|swift|c\+\+|c#|rust|golang|go-code|php|ruby|"
    r"sql|html|css|bash|shell-?skript|powershell|"
    r"programmier\w*|computerprogramm\w*|"
    r"code|coden|quellcode|bug|fehlermeldung|stacktrace|traceback|exception|"
    r"compiler|kompilier\w*|regex|api|json|yaml|dockerfile|docker|git|refactor\w*|"
    r"unit-?tests?|pytest|algorithmus|datenbank|endpoint|frontend|backend|react|django|flask)\b",
    re.IGNORECASE,
)
CODE_VERB_RE = re.compile(
    r"\b(schreib\w*|programmier\w*|implementier\w*|debug\w*|fix\w*|reparier\w*|bau\w*|"
    r"erstell\w*|optimier\w*|erkl[aä]r\w*|umschreib\w*|konvertier\w*|write|build|fix|"
    r"debug|implement|refactor)\b",
    re.IGNORECASE,
)
#: 20.2.5: Diese Woerter meinen nur dann Code, wenn man sie schreiben oder bauen soll: "Schreib
#: eine Funktion, die ..." -- nicht "Erkläre die Funktion der Leber" oder "eine Nachricht an die
#: Klasse". Vorher bekam beides das Code-Modell, und im Chat stand "Programmieren".
CODE_WERK_RE = re.compile(
    r"\b(?:schreib\w*|programmier\w*|implementier\w*|erstell\w*|bau\w*|optimier\w*|reparier\w*|"
    r"umschreib\w*|konvertier\w*|write|build|create|fix|debug\w*|refactor\w*)\s+"
    r"(?:(?:mir|uns|me|us|bitte|please|mal)\s+)*"
    r"(?:(?:eine?[nrs]?|die|das|den|diese?[nrs]?|meine?[nrs]?|a|an|the|this|my)\s+)?"
    r"(?:(?!f(?:ü|ue)r\b|an\b|(?:ü|ue)ber\b|zu[mr]?\b|for\b|about\b|to\b)[\w-]+\s+){0,2}"
    r"(?:[\w]+-)?(?:funktion|methode|klasse|programm|skript|script|function|method|class|program)"
    r"(?:en|n|e|s|es)?\b(?!\s+(?:der|des|von|vom|zum|zur|f(?:ü|ue)r)\b)"
    r"|\b\w+-(?:programm|skript|script|funktion|klasse)\b",
    re.IGNORECASE,
)
CODE_ZEICHEN_RE = re.compile(
    r"```|Traceback \(most recent call last\)|^\s*(def |class |import |from \w+ import |"
    r"function |const |let |#include|public static)",
    re.MULTILINE,
)
SCHNELL_RE = re.compile(
    r"^\s*(hallo|hi|hey|moin|servus|guten (morgen|tag|abend)|"
    r"(danke\w*|vielen dank)(,? (dir|euch|sch[oö]n|sehr|vielmals|das hilft))?|ok(ay)?|"
    r"super|cool|tsch[uü]ss|bis bald|wie geht'?s( dir)?|gute nacht|thanks?|thank you|"
    r"hello|bye)\b[\s!.?,:)]*$",
    re.IGNORECASE,
)
SCHREIBEN_RE = re.compile(
    r"\b(schreib\w*|formulier\w*|verfass\w*|[uü]bersetz\w*|uebersetz\w*|zusammenfass\w*|"
    r"korrigier\w*|umformulier\w*)\b.{0,80}\b(brief\w*|e-?mail\w*|mail|aufsatz|gedicht\w*|"
    r"geschichte\w*|bewerbung\w*|text\w*|rede|artikel\w*|beitrag\w*|nachricht\w*|"
    r"zusammenfassung|absatz|essay|lied\w*|songtext\w*|einladung\w*)\b"
    r"|\b([uü]bersetz\w*|uebersetz\w*|zusammenfass\w*)\b",
    re.IGNORECASE | re.DOTALL,
)


def kategorie(frage: str, mode: str = "normal") -> str:
    """Ordnet eine Nachricht ein -- ohne Modellaufruf."""
    text = (frage or "").strip()
    if mode == "code":
        return "code"
    if not text:
        return "recherche"
    code_word = CODE_WORT_RE.search(text) or re.search(r"(?<!\w)(?:c\+\+|c#)(?!\w)", text, re.I)
    insel = re.search(r"\bjava\b", text, re.I) and re.search(
        r"\binsel\b|\bisland\b|\bindonesi\w*|\bjakarta\b", text, re.I)
    if (CODE_ZEICHEN_RE.search(text) or CODE_WERK_RE.search(text)
            or (code_word and not insel and CODE_VERB_RE.search(text))):
        return "code"
    if SCHNELL_RE.match(text):
        return "schnell"
    if SCHREIBEN_RE.search(text):
        return "schreiben"
    return "recherche"


@dataclass
class Wahl:
    """Was der Router entschieden hat."""

    kategorie: str
    model: str
    grund: str
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def label(self) -> str:
        return self.model.split("/", 1)[-1] if self.model else ""


_CACHE_TTL = 30.0
_cache: dict[str, tuple[float, str]] = {}
_cache_lock = threading.Lock()


def _staerkstes(settings: Any, zweck: str) -> str:
    from aquaticy.judgecache import cache_key
    from aquaticy.system import strongest_model

    schluessel = cache_key(
        str(getattr(settings, "data_dir", "")), zweck,
        [getattr(settings, field, "") for field in (
            "model", "code_model", "subagent_model", "api_base", "api_base_for", "own_api_base")],
        getattr(settings, "api_keys", {}), sorted(getattr(settings, "own_key_names", ()) or ()))
    with _cache_lock:
        now = time.monotonic()
        expired = [key for key, (stamp, _) in _cache.items() if now - stamp >= _CACHE_TTL]
        for key in expired:
            _cache.pop(key, None)
        treffer = _cache.get(schluessel)
        if treffer and time.monotonic() - treffer[0] < _CACHE_TTL:
            return treffer[1]
    try:
        modell = strongest_model(settings, purpose=zweck)
    except Exception:
        modell = ""
    with _cache_lock:
        _cache[schluessel] = (time.monotonic(), modell)
        while len(_cache) > 256:
            oldest = min(_cache, key=lambda key: _cache[key][0])
            _cache.pop(oldest)
    return modell


def forget() -> None:
    with _cache_lock:
        _cache.clear()


def choose(settings: Any, frage: str, mode: str = "normal") -> Wahl:
    """Das beste Hauptmodell fuer diese Nachricht.

    Die Agenten sind nicht Teil der Wahl: sie laufen weiter mit dem
    eingestellten (bzw. dessen schnellem) Modell.
    """
    from aquaticy.system import fast_model

    eingestellt = str(getattr(settings, "model", "") or "")
    art = kategorie(frage, mode)
    grund = KATEGORIEN[art]
    if art == "code":
        return Wahl(art, _staerkstes(settings, "code") or eingestellt, grund)
    if art == "schnell":
        return Wahl(art, fast_model(settings) or eingestellt, grund)
    arbeit = _staerkstes(settings, "work") or eingestellt

    return Wahl(art, arbeit, grund)

"""Wann Aquaticy vor einer Aktion fragt -- und wann nicht (19.1.3).

Vorher fragte Aquaticy vor jeder folgenreichen Aktion, auch wenn der Auftrag schon in der
Nachricht stand ("Pushe das auf GitHub"). Jetzt gilt, in dieser Reihenfolge:

1. Sicherheitsrelevantes fragt immer: SSH-Befehle an Geraete im Heimnetz, private Inhalte
   nach aussen, Aenderungen an GitHub Actions, geloeschte Dateien. Ebenso jede Stelle, die
   (noch) keine Art traegt -- vergessen heisst fragen, nie still weiter.
2. Stand in diesem Gespraech fremder Text (Webseiten, Mails), wird gefragt. Er koennte den
   Auftrag untergeschoben haben (wie bei "Auf Befehl ohne Rückfrage" seit 12.5.6 Sol).
3. Rueckfragen "Mehr nachfragen" (Code-Modus) oder das Modell will sichergehen: fragen.
4. Steht genau dieser Auftrag in deiner eigenen Nachricht, ohne "nicht" und nicht als Frage
   ("soll ich ...?"), macht Aquaticy es ohne Rueckfrage. Nennst du ein Repo, muss es passen.
5. Hast du dieselbe Frage in diesem Chat schon beantwortet, gilt deine Antwort (Ja oder Nein).
6. Rueckfragen "Selbstständig" (Code-Modus): ohne Rueckfrage.
7. Sonst: fragen.

Was ohne Rueckfrage geschieht, steht als Hinweis im Chat.
"""

from __future__ import annotations

import re
import threading

MODI = ("nachfragen", "normal", "selbststaendig")
STANDARD = "normal"

#: Satzteile, die aus einem Auftrag eine Frage nach Rat machen.
_RAT = re.compile(
    r"\b(?:soll(?:te|ten|en)?\s+(?:ich|wir|man)|wie\s+(?:kann|k(?:ö|oe)nnte|mache?|geht|"
    r"funktioniert|pushe?|lade|trage)|was\s+meinst\s+du|w(?:ü|ue)rdest\s+du|ob\s+(?:ich|du|"
    r"wir)|should\s+(?:i|we)|how\s+(?:do|can|to|would)|would\s+you\s+recommend)\b",
    re.IGNORECASE)
_NEIN = re.compile(r"\b(?:nicht|nichts|kein\w*|nie|niemals|noch\s+nicht|not|don'?t|do\s+not|"
                   r"never|no)\b", re.IGNORECASE)

_VERBEN: dict[str, re.Pattern[str]] = {
    "github_push": re.compile(
        r"\b(?:push\w*|gepusht|hochlad\w*|lade?\s+(?:[\w/.-]+\s+){0,8}?hoch|commit\w*|"
        r"upload\w*|auf\s+github\s+(?:stell\w*|leg\w*|pack\w*|lad\w*|bring\w*))\b",
        re.IGNORECASE),
    "github_branch": re.compile(
        r"\b(?:branch\w*\s+(?:[\w/.-]+\s+){0,3}?(?:an(?:legen|lege|leg)|erstell\w*|create)|"
        r"(?:neue[nr]?|create\s+a)\s+branch|leg\w*\s+(?:[\w/.-]+\s+){0,4}?branch)\b",
        re.IGNORECASE),
    "github_pr": re.compile(r"\b(?:pull[\s-]?request|\bpr\b|merge[\s-]?request)\b",
                            re.IGNORECASE),
    "github_comment": re.compile(r"\b(?:kommentier\w*|comment\w*)\b", re.IGNORECASE),
    "calendar_add": re.compile(
        r"\b(?:trag\w*\s+(?:[\w.:-]+\s+){0,10}?ein|eintragen|termin\w*\s+(?:[\w.:-]+\s+){0,6}?"
        r"(?:an(?:legen|lege|leg)|erstell\w*|mach\w*)|add\s+(?:[\w.:-]+\s+){0,8}?"
        r"(?:calendar|event)|schedule\s+(?:a|an|the)\b)", re.IGNORECASE),
    "calendar_edit": re.compile(
        r"\b(?:verschieb\w*|verleg\w*|(?:ä|ae)nder\w*\s+(?:[\w.:-]+\s+){0,6}?termin\w*|"
        r"termin\w*\s+(?:[\w.:-]+\s+){0,6}?(?:ä|ae)nder\w*|reschedul\w*|move\s+(?:the|my)\s+"
        r"(?:meeting|appointment|event))\b", re.IGNORECASE),
    "mail_draft": re.compile(
        r"\b(?:entw(?:u|ü|ue)rf\w*|draft\w*|schreib\w*\s+(?:[\w.@-]+\s+){0,8}?(?:e-?mail|mail)|"
        r"verfass\w*|write\s+(?:[\w.@-]+\s+){0,6}?(?:e-?mail|mail))\b", re.IGNORECASE),
    "coworker": re.compile(
        r"\b(?:coworker\w*\s+(?:[\w.-]+\s+){0,4}?(?:an(?:legen|lege|leg)|erstell\w*|"
        r"einricht\w*|create|set\s+up)|(?:leg\w*|erstell\w*|richt\w*|create|set\s+up)\s+"
        r"(?:[\w.-]+\s+){0,4}?coworker)\b", re.IGNORECASE),
    "einstellung": re.compile(
        r"\b(?:stell\w*\s+(?:[\w.-]+\s+){0,8}?(?:um|ein|an|aus)|schalt\w*\s+(?:[\w.-]+\s+)"
        r"{0,8}?(?:ein|aus|an|ab)|aktivier\w*|deaktivier\w*|turn\s+(?:on|off)|enable|disable)\b",
        re.IGNORECASE),
}

#: "owner/name" oder eine GitHub-Adresse -- nicht "/work/Music-project".
_REPO = re.compile(r"(?:github\.com/)?(?<![/\w.-])([A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100})"
                   r"(?![/\w-])")


def sauber(modus: object) -> str:
    """Ein bekannter Modus -- alles andere wird "normal"."""
    wert = str(modus or "").strip().lower().replace("ä", "ae")
    return wert if wert in MODI else STANDARD


def _saetze(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;\n])\s+|\s+(?:und\s+dann|danach|then)\s+", text)
            if s.strip()]


def auftrag(art: str, text: str, ziel: str = "") -> bool:
    """Steht genau diese Aktion als Auftrag in *text* (den eigenen Worten dieser Nachricht)?

    Vage Bitten, Verneinungen und Fragen nach Rat zaehlen nicht. Nennt der Text ein Repo,
    muss es *ziel* sein.
    """
    muster = _VERBEN.get(art)
    text = " ".join(str(text or "").split())
    if muster is None or not text or len(text) > 4000:
        return False
    if ziel:
        genannt = {treffer.lower().rstrip(".").removesuffix(".git")
                   for treffer in _REPO.findall(text)}
        if genannt and ziel.lower() not in genannt:
            return False
    for satz in _saetze(text):
        if not muster.search(satz):
            continue
        return not (_RAT.search(satz) or _NEIN.search(satz))
    return False


class Gemerkt:
    """Antworten auf Rueckfragen in diesem Chat -- geteilt mit den Arbeitskopien des Agenten.

    Absichtlich kein dict am Werkzeugkasten: ``Agent._step_agent`` kopiert Woerterbuecher,
    und eine Antwort aus der Kopie waere danach verloren.
    """

    MAX = 200

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._antworten: dict[str, bool] = {}

    @staticmethod
    def schluessel(art: str, frage: str) -> str:
        return art + "\x00" + " ".join(str(frage or "").split())

    def holen(self, art: str, frage: str) -> bool | None:
        with self._lock:
            return self._antworten.get(self.schluessel(art, frage))

    def merken(self, art: str, frage: str, ja: bool) -> None:
        with self._lock:
            self._antworten[self.schluessel(art, frage)] = bool(ja)
            while len(self._antworten) > self.MAX:
                self._antworten.pop(next(iter(self._antworten)))

    def leeren(self) -> None:
        with self._lock:
            self._antworten.clear()

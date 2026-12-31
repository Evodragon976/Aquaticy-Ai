"""21.0.0: Jede Meldung rund um Unsloth Studio gibt es auch auf Englisch (unsloth_texte.py)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from aquaticy import bilder_chat, unsloth_setup, unsloth_sprache, unsloth_studio
from aquaticy.unsloth_texte import EN, MUSTER, englisch

PAKET = Path(unsloth_setup.__file__).parent
FEHLER = {"SetupFehler", "StudioFehler", "Abgebrochen", "Beschaeftigt", "Meldung"}
DEUTSCH = re.compile(r"[äöüß]|\b(?:nicht|ist|und|das|die|der|ein|zu|für|noch|kein|läuft|sind|es|du|"
                     r"Bilder|Fehler|Modell|hat|wird|gerade|Lade|Richte|Prüfe)\b", re.IGNORECASE)


def _satz(knoten: ast.expr) -> str:
    """Der Text eines Knotens. In jeder Luecke steht eine Zahl: So sieht der fertige Satz aus.

    Nach einem Punkt bleibt die Luecke leer: Dort haengt ein weiterer Satz, wenn es einen gibt.
    """
    if isinstance(knoten, ast.Constant) and isinstance(knoten.value, str):
        return knoten.value
    if isinstance(knoten, ast.JoinedStr):
        satz = ""
        for teil in knoten.values:
            satz += _satz(teil) if isinstance(teil, ast.Constant) else \
                "" if satz.endswith(".") else "7"
        return satz
    if isinstance(knoten, ast.BinOp):
        return _satz(knoten.left) + _satz(knoten.right)
    return ""


def _beide(knoten: ast.expr) -> list[str]:
    """"A" if ... else "B" -- beide Saetze zaehlen."""
    if isinstance(knoten, ast.IfExp):
        return _beide(knoten.body) + _beide(knoten.orelse)
    return [_satz(knoten)]


def _saetze() -> list[str]:
    """Alles, was die beiden Module und web.py als Fehler melden, und jeder Grund dagegen."""
    gefunden: set[str] = set()
    for name in ("unsloth_setup.py", "unsloth_studio.py", "unsloth_sprache.py", "web.py"):
        baum = ast.parse((PAKET / name).read_text(encoding="utf-8"))
        for knoten in ast.walk(baum):
            if isinstance(knoten, ast.Call) and knoten.args:
                ruf = knoten.func
                if (ruf.attr if isinstance(ruf, ast.Attribute) else getattr(ruf, "id", "")) \
                        in FEHLER:
                    gefunden.update(_beide(knoten.args[0]))
            if isinstance(knoten, ast.FunctionDef) and knoten.name in ("hindernis", "_lade_fehler"):
                for zeile in ast.walk(knoten):
                    if isinstance(zeile, ast.Return) and zeile.value is not None:
                        gefunden.update(_beide(zeile.value))
    gefunden.update(text for _, text in unsloth_setup.SCHRITTE)
    gefunden.update(unsloth_studio.PASST_NICHT.values())
    gefunden.update((unsloth_sprache.NOCH_NICHT, unsloth_sprache.KEIN_GEHOER,
                     unsloth_sprache.GERADE_BELEGT))
    return sorted(s for s in gefunden if s)


def test_the_list_is_complete() -> None:
    saetze = _saetze()
    assert len(saetze) > 60 and "Abgebrochen." in saetze
    assert any(s.startswith("Zu wenig Platz auf der Festplatte: 7 GB sind frei") for s in saetze)
    assert any(s.startswith("Dieser Rechner hat 7 GB") for s in saetze)


@pytest.mark.parametrize("satz", _saetze())
def test_every_message_has_an_english_version(satz) -> None:
    neu = englisch(satz)
    assert neu != satz, "fehlt in unsloth_texte.EN"
    assert not DEUTSCH.search(neu), neu


def test_no_entry_is_left_over() -> None:
    """Was niemand mehr sagt, soll hier auch nicht mehr stehen."""
    quelle = " ".join((PAKET / name).read_text(encoding="utf-8") for name in (
        "unsloth_setup.py", "unsloth_studio.py", "unsloth_sprache.py", "web.py", "media.py",
        "unsloth_film.py", "audio_chat.py"))
    flach = re.sub(r'"\s*(?:\n\s*)?f?"', "", quelle)  # ueber mehrere Zeilen verteilte Texte
    assert [satz for satz in EN if satz not in flach] == []


@pytest.mark.parametrize(("deutsch", "neu"), [
    ("Zu wenig Platz auf der Festplatte: 3 GB sind frei, 8 GB sollten es sein.",
     "Not enough disk space: 3 GB are free, it should be 8 GB."),
    ("Das Installationsprogramm endete mit Fehler 1. Letzte Meldung: no space",
     "The installer ended with error 1. Last message: no space"),
    ("Das Installationsprogramm endete mit Fehler 1.", "The installer ended with error 1."),
    ("Unsloth Studio ist installiert, läuft aber nicht. Unsloth Studio startet nicht.",
     "Unsloth Studio is installed but does not run. Unsloth Studio does not start."),
    ("Das Aktualisieren ist gescheitert. Die vorige Fassung läuft weiter. unsloth.ai antwortet mit "
     "Fehler 500.",
     "The update failed. The previous version keeps running. unsloth.ai answers with error 500."),
    ("Das Modell ließ sich nicht laden. Unsloth Studio meldet: bad file",
     "The model couldn't be loaded. Unsloth Studio reports: bad file"),
    ("Unsloth Studio meldet: Fehler 500", "Unsloth Studio reports: error 500"),
    ("unsloth.ai antwortet mit Fehler 404.", "unsloth.ai answers with error 404."),
    ("Dein Speicher ist voll (400 MB). Lösche alte Chats, Notizen oder hochgeladene Dateien in den "
     "Einstellungen unter Speicher.",
     "Your storage is full (400 MB). Delete old chats, notes or uploaded files in the settings "
     "under Storage."),
    ("Etwas ganz anderes.", "Etwas ganz anderes."), ("", ""), (None, "")])
def test_sentences_with_gaps(deutsch, neu) -> None:
    assert englisch(deutsch) == neu


def test_errors_know_both_languages() -> None:
    assert unsloth_studio.Abgebrochen("Abgebrochen.").en == "Cancelled."
    assert unsloth_setup.SetupFehler("unsloth.ai ist nicht erreichbar.").en == \
        "unsloth.ai can't be reached."
    assert all(muster.pattern.startswith("^") for muster, _ in MUSTER)
    assert all(len(paar) == 2 and all(paar) for paar in (
        bilder_chat.SPERRE, bilder_chat.KEIN_PRUEFER, *bilder_chat.BEISPIEL.values()))

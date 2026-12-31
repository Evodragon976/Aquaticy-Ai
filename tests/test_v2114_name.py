"""21.1.4: Aquaticy nennt den Namen des Nutzers nicht mehr in jeder Antwort.

Zwei Stellen sorgten dafuer: Die Anweisung an das Sprachmodell verlangte es ("sprich den Nutzer mit
Namen an"), und die Startseite tat es bei jedem zweiten neuen Chat. Die Startseite prueft
``tests/test_v1122.py``.
"""

from __future__ import annotations

import pytest

from aquaticy.agent import Agent
from tests.test_agent import ScriptedLLM, _message


@pytest.fixture
def louis(settings):
    settings.memory_enabled = True
    settings.model = "aquaticy/standard"
    Agent(settings, cache=None).ask("Ich heiße Louis und mag Pizza.", stream=False)
    return settings


def test_the_model_leaves_the_name_out(louis, monkeypatch) -> None:
    louis.model = "mistral/mistral-large-latest"
    modell = ScriptedLLM(_message("Nimm Tomaten."))
    monkeypatch.setattr("litellm.completion", modell)
    Agent(louis, cache=None).ask("Was koche ich heute?", stream=False)
    system = " ".join(str(modell.calls[0]["messages"][0]["content"]).split())
    assert "Louis" in system and "Pizza" in system, "es weiss weiter, wer da schreibt"
    assert "Seinen NAMEN laesst du weg, ausser" in system
    assert "Sprich den Nutzer nicht mit seinem Namen an, ausser er will es." in system
    assert "sprich den Nutzer mit Namen an" not in system


def test_fixed_answers_never_say_the_name(louis) -> None:
    agent = Agent(louis, cache=None)
    for satz in ("Hallo", "Guten Morgen", "Danke!", "Wie geht es dir?", "Was kannst du?", "Super",
                 "Was ist 3 mal 4?", "Gute Nacht", "Hello", "Thanks", "Tschüss"):
        assert "Louis" not in agent.ask(satz, stream=False).answer, satz
    assert "Louis" in agent.ask("Wie heiße ich?", stream=False).answer, "auf Nachfrage schon"

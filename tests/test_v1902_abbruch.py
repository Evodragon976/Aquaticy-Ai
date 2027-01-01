"""19.0.2: Nach "Abbrechen" sofort weiter schreiben -- und ein gut sichtbarer Download-Knopf.

Bis 19.0.1 wartete "Abbrechen" auf laufende Recherche-Agenten, die Planung und die
Bewertung des Masters. So lange hielt die Sitzung ihre Sperre, und die naechste Frage hing
in "Es läuft noch eine früher gestellte Anfrage". Jeder Test scheitert auf 19.0.1.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


def _antwort(text: str = "Neue Antwort.") -> Any:
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=text, tool_calls=None))])


def _forschung(settings: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    from aquaticy.agent import Agent

    settings.subagents_auto = True
    monkeypatch.setattr("aquaticy.agent.Agent._needs_research", lambda self, q: True)
    monkeypatch.setattr("litellm.completion", lambda **kw: _antwort('["Teil A", "Teil B"]'))
    return Agent(settings, cache=None)


def test_cancel_does_not_wait_for_running_research_agents(
        settings: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    gemeldet: list[str] = []

    def langsam(tasks: list[Any], *a: Any, on_event: Any = None, **k: Any) -> list[Any]:
        time.sleep(3)
        if on_event is not None:
            on_event("subagent_done", {"task": "spaet"})
        return []

    monkeypatch.setattr("aquaticy.subagents.run_subagents", langsam)
    agent = _forschung(settings, monkeypatch)
    agent.on_event = lambda name, payload: gemeldet.append(name)
    threading.Timer(0.5, agent.cancel).start()
    start = time.monotonic()
    ergebnis = agent.ask("Vergleiche die Wahlprogramme aller Parteien ausführlich.",
                         stream=False)
    assert ergebnis.stopped and time.monotonic() - start < 2.0
    monkeypatch.setattr("litellm.completion", lambda **kw: _antwort())
    monkeypatch.setattr("aquaticy.agent.Agent._needs_research", lambda self, q: False)
    zweite = agent.ask("Und was ist die Hauptstadt von Frankreich?", stream=False)
    assert zweite.answer == "Neue Antwort." and not zweite.stopped
    time.sleep(2.8)
    assert "subagent_done" not in gemeldet  # ein verlassener Agent meldet nichts mehr


def test_cancel_does_not_wait_for_the_planner(settings: Any,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy.agent import Agent

    def langsamer_plan(*a: Any, **k: Any) -> Any:
        time.sleep(3)
        return (False, [])

    settings.subagents_auto = True
    monkeypatch.setattr("aquaticy.subagents.plan_request", langsamer_plan)
    monkeypatch.setattr("litellm.completion", lambda **kw: _antwort())
    agent = Agent(settings, cache=None)
    threading.Timer(0.5, agent.cancel).start()
    start = time.monotonic()
    ergebnis = agent.ask("Welche Förderprogramme gibt es für Wärmepumpen in Bayern?",
                         stream=False)
    assert ergebnis.stopped and time.monotonic() - start < 2.0


def test_cancel_does_not_wait_for_the_master_review(settings: Any,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy import master
    from aquaticy.agent import Agent

    def langsame_bewertung(*a: Any, **k: Any) -> Any:
        time.sleep(3)
        return SimpleNamespace(ok=True, retries=[], verdict="ok", missing="")

    monkeypatch.setattr(master, "plan_mission", lambda *a, **k: SimpleNamespace(
        fallback=False, tasks=[SimpleNamespace(text="Teil A", strong=False)], plan="p"))
    monkeypatch.setattr(master, "review_results", langsame_bewertung)
    monkeypatch.setattr("aquaticy.agent.Agent._run_subagents", lambda self, tasks: [])
    monkeypatch.setattr("litellm.completion", lambda **kw: _antwort())
    agent = Agent(settings, cache=None)
    threading.Timer(0.5, agent.cancel).start()
    start = time.monotonic()
    agent._master_research("Vergleiche alle Wärmepumpen am Markt.", 10)
    assert time.monotonic() - start < 2.0


class _LangsamerStrom:
    """Ein Modell-Strom, der lange schweigt -- wie Ollama beim Einlesen eines langen Prompts."""

    def __init__(self) -> None:
        self.zu = threading.Event()
        self.zu_um = 0.0

    def __iter__(self) -> _LangsamerStrom:
        return self

    def __next__(self) -> Any:
        if self.zu.wait(5):
            raise StopIteration
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(delta=SimpleNamespace(
            content="Alt ", tool_calls=None, reasoning_content=None))])

    def close(self) -> None:
        if not self.zu.is_set():
            self.zu_um = time.monotonic()
        self.zu.set()


@pytest.mark.parametrize("letzte_antwort", [False, True])
def test_cancel_closes_an_open_model_stream_at_once(settings: Any,
                                                    monkeypatch: pytest.MonkeyPatch,
                                                    letzte_antwort: bool) -> None:
    """Vorher merkte der verlassene Schritt den Abbruch erst beim naechsten Stueck."""
    from aquaticy.agent import Agent

    stroeme: list[_LangsamerStrom] = []

    def modell(**kw: Any) -> Any:
        if not kw.get("stream"):
            return _antwort()
        stroeme.append(_LangsamerStrom())
        return stroeme[-1]

    monkeypatch.setattr("litellm.completion", modell)
    agent = Agent(settings, cache=None)
    abbruch = [0.0]

    def abbrechen() -> None:
        abbruch[0] = time.monotonic()
        agent.cancel()

    threading.Timer(0.6, abbrechen).start()
    if letzte_antwort:
        agent.messages.append({"role": "user", "content": "Fass alles zusammen."})
        agent._final_answer(stream=True)
    else:
        agent.ask("Erzähl mir eine sehr lange Geschichte über Wale.", stream=True)
    ende = time.monotonic() + 3
    while time.monotonic() < ende and not (stroeme and stroeme[0].zu.is_set()):
        time.sleep(0.05)
    assert stroeme and stroeme[0].zu.is_set()
    assert stroeme[0].zu_um - abbruch[0] < 1.0


def test_a_slash_command_can_be_stopped_too() -> None:
    befehl = SEITE[SEITE.index("async function runCommand(line"):]
    befehl = befehl[:befehl.index("\n}\n")]
    assert "running = new AbortController()" in befehl and "signal: running.signal" in befehl


# -- Download-Knopf bei Bildern ---------------------------------------------------------------


def test_the_image_download_button_has_the_aquaticy_colour() -> None:
    """Der Link hatte keine eigene Farbe (Browser-Blau) und war auf dunklem Grund kaum zu sehen."""
    assert 'holen.className = "source holen"' in SEITE
    regel = re.search(r"\.result-card \.holen\{([^}]*)\}", SEITE)
    assert regel is not None
    assert "background:var(--accent)" in regel.group(1)
    assert "color:var(--on-accent)" in regel.group(1)
    for thema in re.findall(r"--accent:(#[0-9a-fA-F]{6});[^}]*?--on-accent:(#[0-9a-fA-F]{6})",
                            SEITE):
        assert thema[0].lower() != thema[1].lower()

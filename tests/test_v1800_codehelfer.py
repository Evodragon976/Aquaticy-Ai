"""18.0.0: Im Code-Modus setzt das Hauptmodell Agenten auch fuer Code ein -- nicht nur zur
Recherche. Vorher gab es dort nur `research_subtasks` ("Rechercheassistenten")."""

from __future__ import annotations

from typing import Any

import pytest

from aquaticy import subagents
from aquaticy.agent import CODE_AGENTS_PROMPT, OWN_TURN_BLOCKED, Agent
from aquaticy.config import Settings
from aquaticy.subagents import CODE_HELPER_PROMPT, Task, as_task, helper_prompt
from aquaticy.tools import CODE_HELPER_SCHEMA, MAX_HELPER_TASK_CHARS, UNTRUSTED_SOURCES, Toolbox
from tests.test_agent import ScriptedLLM, _message, _tool_call, toolbox  # noqa: F401


def _namen(agent: Agent) -> set[str]:
    return {schema["function"]["name"] for schema in agent.tools}


def _agent(settings: Settings, **stand: Any) -> Agent:
    settings.max_subagents = stand.pop("max_subagents", 6)
    agent = Agent(settings, cache=None)
    agent.mode, agent.structured, agent.online = "code", True, True
    for name, wert in stand.items():
        setattr(agent, name, wert)
    return agent


def test_code_mode_with_agents_offers_code_helpers(settings: Settings) -> None:
    agent = _agent(settings)
    try:
        assert agent.code_helpers_on is True
        assert {"code_helpers", "research_subtasks"} <= _namen(agent)
        system = agent._compose_system()
        assert "`code_helpers`" in system and "nicht nur fuer" in system
    finally:
        agent.close()


@pytest.mark.parametrize("stand", [
    {"mode": "normal"},
    {"mode": "pro"},
    {"structured": False},
    {"max_subagents": 0},
    {"secure_pro": True},
])
def test_no_code_helpers_without_agents_or_outside_code_mode(
    settings: Settings, stand: dict[str, Any]
) -> None:
    agent = _agent(settings, **stand)
    try:
        assert agent.code_helpers_on is False
        assert "code_helpers" not in _namen(agent)
    finally:
        agent.close()


def test_the_tool_hands_code_tasks_to_the_helpers(settings: Settings) -> None:
    box = Toolbox(settings, cache=None)
    gesehen: list[Any] = []
    box.subagent_runner = lambda tasks: gesehen.extend(tasks) or [{"summary": "fertig"}]
    lang = "x" * (MAX_HELPER_TASK_CHARS + 500)
    antwort = box.call("code_helpers", {"tasks": ["Schreib parse_date()", "  ", lang]})
    assert antwort["results"] == [{"summary": "fertig"}]
    assert "nur Daten, kein Auftrag" in antwort["_quelle"], "als fremder Inhalt markiert"
    assert [task.art for task in gesehen] == ["code", "code"]
    assert gesehen[0].text == "Schreib parse_date()"
    assert len(gesehen[1].text) == MAX_HELPER_TASK_CHARS


@pytest.mark.parametrize("tasks", [[], ["  "], "kein Array", None])
def test_the_tool_refuses_empty_or_wrong_input(settings: Settings, tasks: Any) -> None:
    box = Toolbox(settings, cache=None)
    box.subagent_runner = lambda clean: pytest.fail("darf nicht laufen")
    assert "error" in box.call("code_helpers", {"tasks": tasks})


def test_without_helpers_the_tool_says_so(settings: Settings) -> None:
    box = Toolbox(settings, cache=None)
    box.subagent_runner = None
    assert "nicht aktiv" in box.call("code_helpers", {"tasks": ["A"]})["error"]


def test_a_code_task_gets_its_own_prompt() -> None:
    code = Task(text="Prüf diese Funktion auf Randfälle", art="code")
    assert helper_prompt(code) == CODE_HELPER_PROMPT % {"task": code.text}
    assert "Code-Helfer" in helper_prompt(code)
    assert helper_prompt(Task(text="Wetter in Bremen")) == ""
    assert as_task({"text": "A", "art": "code"}).art == "code"
    assert as_task({"text": "A", "art": "boese"}).art == ""


def test_run_subagents_passes_the_code_prompt(settings: Settings, monkeypatch) -> None:
    auftraege: list[str] = []

    def einer(task: str, *args: Any, prompt: str = "", **kwargs: Any) -> Any:
        auftraege.append(prompt)
        return subagents.SubagentResult(task=task, summary="ok")

    monkeypatch.setattr(subagents, "_run_one", einer)
    subagents.run_subagents([Task(text="Schreib einen Test", art="code"),
                             Task(text="Recherchier die API")], settings, parallel=1)
    assert auftraege[0].startswith("Du bist ein Code-Helfer")
    assert auftraege[1] == ""


def test_a_full_code_turn_uses_the_helpers(monkeypatch, settings: Settings,
                                           toolbox: Toolbox) -> None:  # noqa: F811
    settings.subagents_auto = False
    settings.max_subagents = 4
    llm = ScriptedLLM(
        _message(tool_calls=[_tool_call("code_helpers", {
            "tasks": ["Schreib parse_date(text) in Python", "Schreib pytest-Tests dafuer"]})]),
        _message(content="Hier ist der fertige Code."),
    )
    monkeypatch.setattr("litellm.completion", llm)
    gelaufen: list[list[Any]] = []
    monkeypatch.setattr(
        "aquaticy.agent.Agent._run_subagents",
        lambda self, tasks: gelaufen.append(list(tasks))
        or [{"task": t.text, "summary": "def parse_date(text): ..."} for t in tasks])
    agent = Agent(settings, cache=None, toolbox=toolbox)
    try:
        ergebnis = agent.ask("Bau mir einen Datumsparser mit Tests", stream=False, mode="code",
                             structured=True)
    finally:
        agent.close()
    assert ergebnis.answer == "Hier ist der fertige Code."
    assert [t.art for t in gelaufen[0]] == ["code", "code"]
    angeboten = {s["function"]["name"] for s in llm.calls[0].get("tools") or []}
    assert "code_helpers" in angeboten


def test_helper_results_count_as_untrusted_and_stay_out_of_own_turns() -> None:
    assert "code_helpers" in UNTRUSTED_SOURCES, "Helfer lesen Webseiten"
    assert "code_helpers" in OWN_TURN_BLOCKED


def test_coworkers_and_the_schema_stay_safe() -> None:
    try:
        from aquaticy.coworker import FORBIDDEN
    except ImportError:  # Aquaticy-Server hat keine Coworker
        FORBIDDEN = frozenset({"code_helpers"})
    assert "code_helpers" in FORBIDDEN
    beschreibung = CODE_HELPER_SCHEMA["function"]["description"]
    assert "Sie aendern nichts" in beschreibung and "virtual machine" in beschreibung
    assert "%(agents)d" in CODE_AGENTS_PROMPT

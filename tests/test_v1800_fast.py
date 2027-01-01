"""18.0.0: Fast-Modus -- der Blitz rechts neben der Modellwahl (nur Normal und Code).

Ist er an, schickt Aquaticy weniger Agenten los, denkt kurz und dreht keine zweite Runde:
etwas ungenauer, dafuer schneller.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from aquaticy import web
from aquaticy.agent import FAST_AGENTS, FAST_BUDGET, Agent
from aquaticy.uistate import clean
from tests.test_agent import _planner_llm, toolbox  # noqa: F401
from tests.test_web import FakeAgent, client, session, sse_events, web_settings  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


def test_the_switch_is_remembered_like_the_others() -> None:
    assert clean({})["fast"] is False
    assert clean({"fast": True})["fast"] is True
    assert clean({"fast": "vielleicht"}, base={"fast": True})["fast"] is True


@pytest.mark.parametrize("modus", ["normal", "code"])
def test_fast_sends_fewer_agents_with_less_work(settings, modus: str) -> None:
    agent = Agent(settings, cache=None)
    try:
        agent.mode = modus
        normal_grenze, normal_budget = agent.agent_limit, agent.subagent_budget
        agent.fast = True
        assert agent.fast_on is True
        assert agent.agent_limit <= FAST_AGENTS < normal_grenze
        assert agent.subagent_budget <= FAST_BUDGET <= normal_budget
        agent._agent_limit_override = 12
        assert agent.agent_limit == FAST_AGENTS, "auch, wenn die Seite zwoelf wuenscht"
    finally:
        agent.close()


def test_fast_does_not_touch_pro_mode(settings) -> None:
    agent = Agent(settings, cache=None)
    try:
        agent.mode = "pro"
        vorher = agent.agent_limit
        agent.fast = True
        assert agent.fast_on is False and agent.agent_limit == vorher
    finally:
        agent.close()


def test_fast_turns_down_thinking_and_the_second_round(settings, monkeypatch) -> None:
    agent = Agent(settings, cache=None)
    try:
        agent.recheck, agent.structured, agent.effort = True, True, "high"
        monkeypatch.setattr("aquaticy.agent.smalltalk_fuer", lambda a, q: "Hallo!")
        agent.ask("Hallo", stream=False, mode="normal", fast=True)
        assert (agent.effort, agent.recheck) == ("low", False)
        assert agent.structured is True, "sonst liefen gar keine Agenten"
    finally:
        agent.close()


def test_fast_research_does_not_pad_with_extra_agents(settings, monkeypatch) -> None:
    agent = Agent(settings, cache=None)
    try:
        agent.mode, agent.fast = "normal", True
        agent._planned_tasks = ["Erste Teilfrage"]
        gestartet: list[Any] = []
        monkeypatch.setattr(agent, "_run_subagents", lambda tasks: gestartet.extend(tasks) or [])
        agent._auto_research("Frage", 5)
        assert [getattr(t, "text", t) for t in gestartet] == ["Erste Teilfrage"]
    finally:
        agent.close()


def test_fast_still_sends_agents_through_a_real_turn(
    monkeypatch: pytest.MonkeyPatch, settings, toolbox  # noqa: F811
) -> None:
    """Ein ganzer Turn: Der Planer schreibt vier Teilfragen, im Fast-Modus laufen zwei."""
    settings.subagents_auto = True
    _planner_llm(monkeypatch, ["Teil A", "Teil B", "Teil C", "Teil D"], "Endantwort")
    gesehen: list[list[Any]] = []
    monkeypatch.setattr(
        "aquaticy.agent.Agent._run_subagents",
        lambda self, tasks: gesehen.append(list(tasks))
        or [{"task": getattr(t, "text", t), "summary": "ok"} for t in tasks])
    agent = Agent(settings, cache=None, toolbox=toolbox)
    try:
        ergebnis = agent.ask("Zusammengesetzte Frage", stream=False, mode="normal",
                             structured=True, fast=True)
    finally:
        agent.close()
    assert ergebnis.answer == "Endantwort"
    assert [getattr(t, "text", t) for t in gesehen[0]] == ["Teil A", "Teil B"]


def _frage(client, session, nutzlast: dict[str, Any]) -> FakeAgent:  # noqa: F811
    agent = FakeAgent([("answer_chunk", {"text": "Fertig."}),
                       ("done", {"tool_calls": 0, "hit_limit": False})])
    session._agent = agent
    status, body = client("POST", "/api/chat", {"message": "Was ist WireGuard?", **nutzlast})
    assert status == 200
    assert [e["type"] for e in sse_events(body)][-1] == "done"
    return agent


def test_the_server_applies_fast_in_normal_mode(client, session) -> None:  # noqa: F811
    agent = _frage(client, session, {"mode": "normal", "agents": 12, "effort": "high",
                                     "recheck": True, "structured": True, "fast": True})
    assert agent.seen_agent_limit == FAST_AGENTS
    assert agent.effort == "low" and agent.recheck is False
    assert agent.structured is True, "Strukturieren bleibt -- sonst gar keine Agenten"
    stand = web.ui_state().read()
    assert stand["fast"] is True
    assert stand["effort"] == "high" and stand["agents"] == 12, "die Schalter bleiben gemerkt"


def test_without_fast_nothing_changes(client, session) -> None:  # noqa: F811
    agent = _frage(client, session, {"mode": "normal", "agents": 12, "effort": "high",
                                     "fast": False})
    assert agent.seen_agent_limit == 12 and agent.effort == "high"


def test_the_server_ignores_fast_in_pro_mode(client, session) -> None:  # noqa: F811
    agent = _frage(client, session, {"mode": "pro", "agents": 30, "effort": "high",
                                     "fast": True})
    assert agent.seen_agent_limit == 50 and agent.effort == "xhigh"  # 21.3.4: "Extra High"


def test_the_button_sits_right_of_the_model_picker() -> None:
    zeile = SEITE[SEITE.index('id="btn-model"'):]
    zeile = zeile[:zeile.index('<span class="spacer"></span>')]
    assert 'id="btn-fast"' in zeile and 'aria-pressed="false"' in zeile
    assert 'class="blitz only-standard ' in zeile, "nicht mit Extra High"


def test_the_bolt_glows_yellow_when_on() -> None:
    assert ".blitz.an{color:var(--blitz,#f5b800)" in SEITE
    assert ".blitz.an svg{fill:currentColor}" in SEITE
    teil = SEITE[SEITE.index("function setFast("):]
    teil = teil[:teil.index("\n}\n")]
    assert 'knopf.classList.toggle("an", fast);' in teil
    assert "merkeZustand({ fast });" in teil
    assert "setFast(START.fast === true, { merken: false });" in SEITE


def test_the_page_sends_fast_with_every_question() -> None:
    teil = SEITE[SEITE.index('return api("/api/chat", {'):]
    assert " agents, fast," in teil[:400]


def test_the_texts_have_an_english_version() -> None:
    assert '"Fast-Modus": "Fast mode",' in SEITE
    assert ('"Fast-Modus: weniger Agenten, schnellere Antwort": '
            '"Fast mode: fewer agents, faster answer",') in SEITE


def test_prefs_accept_the_switch(client, session) -> None:  # noqa: F811
    status, body = client("POST", "/api/prefs", {"fast": True})
    assert status == 200, body
    assert web.ui_state().read()["fast"] is True
    assert json.loads(body).get("fast", True) is True

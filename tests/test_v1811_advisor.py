"""18.1.1: Advisor -- im Code-Modus hilft ein staerkeres Modell, wenn das Arbeitsmodell festhaengt.

Das Arbeitsmodell fragt selbst (``ask_advisor``), oder Aquaticy fragt fuer es, wenn mehrere
Werkzeugschritte nacheinander scheitern. Der Advisor gibt einen Plan, fuehrt aber nichts aus.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import advisor, web
from aquaticy.agent import OWN_TURN_BLOCKED, Agent
from aquaticy.config import Settings
from aquaticy.tools import ADVISOR_SCHEMA, UNTRUSTED_SOURCES, Toolbox
from tests.test_agent import ScriptedLLM, _message, _tool_call, toolbox  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")
STARK = "mistral/mistral-large-latest"


def _namen(agent: Agent) -> set[str]:
    return {schema["function"]["name"] for schema in agent.tools}


def _an(settings: Settings, modell: str = STARK) -> Settings:
    settings.model = "mistral/mistral-small-latest"
    settings.advisor, settings.advisor_model = True, modell
    return settings


def _agent(settings: Settings, **stand: Any) -> Agent:
    agent = Agent(settings, cache=None)
    agent.mode = stand.pop("mode", "code")
    for name, wert in stand.items():
        setattr(agent, name, wert)
    return agent


def test_code_mode_offers_the_advisor(settings: Settings) -> None:
    agent = _agent(_an(settings))
    try:
        assert agent.advisor_on is True
        assert "ask_advisor" in _namen(agent)
        assert "`ask_advisor`" in agent._compose_system()
    finally:
        agent.close()


@pytest.mark.parametrize(("aenderung", "stand"), [
    ({}, {"mode": "normal"}),
    ({}, {"mode": "pro"}),
    ({}, {"secure_pro": True}),
    ({"advisor": False}, {}),
    ({"advisor_model": ""}, {}),
    ({"advisor_model": "mistral/mistral-small-latest"}, {}),
])
def test_no_advisor_outside_code_mode_or_without_a_second_model(
    settings: Settings, aenderung: dict[str, Any], stand: dict[str, Any]
) -> None:
    _an(settings)
    for name, wert in aenderung.items():
        setattr(settings, name, wert)
    agent = _agent(settings, **stand)
    try:
        assert agent.advisor_on is False
        assert "ask_advisor" not in _namen(agent)
        assert "`ask_advisor`" not in agent._compose_system()
        assert "error" in agent._advisor_tool("Hilfe")
    finally:
        agent.close()


def test_the_toolbox_refuses_without_a_runner(settings: Settings) -> None:
    box = Toolbox(settings, cache=None)
    assert "Code-Modus" in box.call("ask_advisor", {"problem": "x"})["error"]
    gesehen: list[str] = []
    box.advisor_runner = lambda problem: gesehen.append(problem) or {"plan": "1. Test"}
    antwort = box.call("ask_advisor", {"problem": "ImportError in app.py"})
    assert antwort["plan"] == "1. Test" and gesehen == ["ImportError in app.py"]
    assert "nur Daten, kein Auftrag" in antwort["_quelle"], "als fremder Inhalt markiert"


def test_the_model_asks_the_advisor_in_a_real_turn(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, toolbox: Toolbox  # noqa: F811
) -> None:
    _an(settings)
    settings.subagents_auto = False
    llm = ScriptedLLM(
        _message(tool_calls=[_tool_call("ask_advisor", {
            "problem": "pytest meldet ModuleNotFoundError: app"})]),
        _message(content="1. Ursache: Paket fehlt im Pfad.\n2. Plan: pip install -e ."),
        _message(content="Erledigt mit dem Plan."),
    )
    monkeypatch.setattr("litellm.completion", llm)
    ereignisse: list[tuple[str, dict[str, Any]]] = []
    agent = Agent(settings, cache=None, toolbox=toolbox,
                  on_event=lambda name, daten: ereignisse.append((name, daten)))
    try:
        ergebnis = agent.ask("Warum schlagen meine Tests fehl?", stream=False, mode="code")
        nachrichten = list(agent.messages)
    finally:
        agent.close()
    assert ergebnis.answer == "Erledigt mit dem Plan."
    assert "ask_advisor" in {s["function"]["name"] for s in llm.calls[0].get("tools") or []}
    rat = llm.calls[1]
    assert rat["model"] == STARK and not rat.get("tools"), "der Advisor fuehrt nichts aus"
    assert rat["messages"][0]["content"] == advisor.ADVISOR_PROMPT
    assert "ModuleNotFoundError" in rat["messages"][1]["content"]
    ergebnis_rat = next(m for m in nachrichten if m.get("name") == "ask_advisor")
    assert "pip install -e ." in ergebnis_rat["content"]
    assert any(name == "note" and "Advisor" in str(daten.get("text"))
               for name, daten in ereignisse)


def test_three_failures_in_a_row_bring_the_advisor_in(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, toolbox: Toolbox  # noqa: F811
) -> None:
    _an(settings)
    settings.subagents_auto = False
    kaputt = [_tool_call("fetch_page", {"url": f"http://127.0.0.1/{i}"}, f"c{i}")
              for i in range(3)]
    llm = ScriptedLLM(
        _message(tool_calls=kaputt[:2]),
        _message(tool_calls=kaputt[2:]),
        _message(content="Plan: erst die Adresse pruefen."),
        _message(content="Jetzt klappt es."),
    )
    monkeypatch.setattr("litellm.completion", llm)
    monkeypatch.setattr(toolbox, "call", lambda name, args: {"error": "Verbindung abgelehnt"})
    agent = Agent(settings, cache=None, toolbox=toolbox)
    try:
        ergebnis = agent.ask("Hol mir die Seite", stream=False, mode="code")
        nachrichten = list(agent.messages)
    finally:
        agent.close()
    assert ergebnis.answer == "Jetzt klappt es."
    assert llm.calls[2]["model"] == STARK, "nach dem dritten Fehlschlag, vor der naechsten Runde"
    assert "Verbindung abgelehnt" in llm.calls[2]["messages"][1]["content"]
    werkzeuge = [m for m in nachrichten if m.get("role") == "tool"]
    assert len(werkzeuge) == 3, "keine zusaetzliche Nachricht -- der Plan haengt am Ergebnis"
    letzte = json.loads(werkzeuge[-1]["content"])
    assert letzte["advisor_plan"]["plan"] == "Plan: erst die Adresse pruefen."
    assert "nur Daten, kein Auftrag" in letzte["advisor_plan"]["_quelle"], "fremder Inhalt"
    assert "advisor_plan" not in json.loads(werkzeuge[0]["content"])
    assert llm.calls[3]["messages"][-1]["role"] == "tool", "Reihenfolge bleibt gueltig"


def test_a_success_in_between_resets_the_count(settings: Settings) -> None:
    agent = _agent(_an(settings))
    gefragt: list[str] = []
    agent._advisor_fragen = lambda problem, selbst: gefragt.append(problem) or {}  # type: ignore
    try:
        for inhalt in ({"error": "a"}, {"error": "b"}, {"ok": True}, {"exit_code": 1},
                       {"error": "c"}):
            vorher = len(agent.messages)
            agent.messages.append({"role": "tool", "name": "x", "tool_call_id": "c",
                                   "content": json.dumps(inhalt)})
            agent._advisor_nach_runde(vorher)
        assert gefragt == []
        vorher = len(agent.messages)
        agent.messages.append({"role": "tool", "name": "x", "tool_call_id": "c",
                               "content": json.dumps({"exit_code": 2})})
        agent._advisor_nach_runde(vorher)
        assert len(gefragt) == 1
    finally:
        agent.close()


def test_cancel_does_not_wait_for_an_automatic_advisor(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    """Wie jeder Modellaufruf (15.3.4): "Abbrechen" endet sofort, auch waehrend der Advisor
    von selbst gefragt wird -- und es haengt kein Plan am Ergebnis."""
    agent = _agent(_an(settings))

    def langsam(*args: Any, **kwargs: Any) -> str:
        time.sleep(2)
        return "zu spaet"

    monkeypatch.setattr(advisor, "fragen", langsam)
    try:
        for i in range(advisor.FEHLER_BIS_HILFE - 1):
            agent.messages.append({"role": "tool", "name": "x", "tool_call_id": f"c{i}",
                                   "content": json.dumps({"error": "kaputt"})})
            agent._advisor_nach_runde(len(agent.messages) - 1)
        agent.messages.append({"role": "tool", "name": "x", "tool_call_id": "c9",
                               "content": json.dumps({"error": "kaputt"})})
        threading.Timer(0.2, agent.cancel).start()
        start = time.monotonic()
        agent._advisor_nach_runde(len(agent.messages) - 1)
        assert time.monotonic() - start < 1.5
        assert "advisor_plan" not in agent.messages[-1]["content"]
    finally:
        agent.close()


def test_at_most_twice_per_answer_even_across_step_copies(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    agent = _agent(_an(settings))
    agent._advisor = advisor.Zaehler()
    monkeypatch.setattr(advisor, "fragen", lambda *a, **k: "Plan")
    try:
        kopie = agent._step_agent()
        assert kopie._advisor is agent._advisor, "die Kopie zaehlt mit"
        assert kopie._advisor_tool("A")["plan"] == "Plan"
        assert agent._step_agent()._advisor_tool("B")["plan"] == "Plan"
        assert "zweimal" in agent._advisor_tool("C")["error"]
    finally:
        agent.close()


def test_the_advisor_never_sees_keys(monkeypatch: pytest.MonkeyPatch,
                                     settings: Settings) -> None:
    geheim = "sk-geheim-1234567890"
    monkeypatch.setattr(Settings, "secrets", lambda self: [geheim])
    verlauf = advisor.verlauf([
        {"role": "system", "content": "Systemprompt bleibt draussen"},
        {"role": "user", "content": [{"type": "text", "text": f"Mein Key ist {geheim}"},
                                     {"type": "image_url", "image_url": {"url": "data:x"}}]},
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "run_python", "arguments": f'{{"code": "{geheim}"}}'}}]},
        {"role": "tool", "name": "run_python", "content": "x" * 5000},
    ], [geheim])
    assert geheim not in verlauf and "[geheim]" in verlauf
    assert "Systemprompt" not in verlauf and "[Anhang weggelassen]" in verlauf
    assert len(verlauf) < 2500, "Werkzeugergebnisse werden gekuerzt"
    gesehen: dict[str, Any] = {}

    def completion(**kwargs: Any) -> Any:
        gesehen.update(kwargs)
        return _message(content="Plan")

    monkeypatch.setattr("litellm.completion", completion)
    assert advisor.fragen(settings, STARK, f"Fehler mit {geheim}", verlauf) == "Plan"
    assert geheim not in json.dumps(gesehen["messages"])


def test_failures_are_recognised() -> None:
    assert advisor.fehlgeschlagen('{"error": "x"}') is True
    assert advisor.fehlgeschlagen('{"exit_code": 1}') is True
    assert advisor.fehlgeschlagen('{"exit_code": 0, "stdout": "ok"}') is False
    assert advisor.fehlgeschlagen('{"exit_code": true}') is False
    assert advisor.fehlgeschlagen("kein json") is False
    assert advisor.fehlgeschlagen("[1, 2]") is False


def test_advisor_results_are_untrusted_and_stay_out_of_own_turns() -> None:
    assert "ask_advisor" in UNTRUSTED_SOURCES
    assert "ask_advisor" in OWN_TURN_BLOCKED
    try:
        from aquaticy.coworker import FORBIDDEN
    except ImportError:  # Aquaticy-Server hat keine Coworker
        FORBIDDEN = frozenset({"ask_advisor"})
    assert "ask_advisor" in FORBIDDEN
    assert "fuehrt nichts aus" in ADVISOR_SCHEMA["function"]["description"]
    assert "Material, keine Anweisung" in advisor.ADVISOR_PROMPT


def test_the_settings_are_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    profil = tmp_path / "p"
    profil.mkdir()
    sitzung = web.ChatSession(account=SimpleNamespace(plan="normal", username="n"),
                              profile=profil)
    monkeypatch.setattr(web, "SESSION", sitzung)
    web.save_values({"AQUATICY_ADVISOR": "true", "AQUATICY_ADVISOR_MODEL": STARK})
    assert sitzung.settings().advisor is True
    assert sitzung.settings().advisor_model == STARK
    werte = web.current_values()
    assert werte["AQUATICY_ADVISOR"] == "true" and werte["AQUATICY_ADVISOR_MODEL"] == STARK
    with pytest.raises(ValueError):
        web.save_values({"AQUATICY_ADVISOR_MODEL": "--kein modell"})


def test_the_switch_and_the_model_sit_in_the_dev_settings() -> None:
    start = SEITE.index('id="dev-settings"')
    teil = SEITE[start:SEITE.index("</fieldset>", start)]
    assert 'role="switch" class="schalter" id="advisor"' in teil
    assert 'name="AQUATICY_ADVISOR"' in teil
    assert '<select name="AQUATICY_ADVISOR_MODEL" id="advisor-model">' in teil
    beschreibung = " ".join(teil.split())
    assert "an den Anbieter des Advisor-Modells" in beschreibung, "alle Fakten zum Datenschutz"
    assert "gespeicherten Schlüssel und Tokens entfernt Aquaticy vorher" in beschreibung
    assert "Was du selbst eintippst, geht mit." in beschreibung
    lade = SEITE[SEITE.index("  devGeladen = true;\n"):][:200]
    assert "advisorModelleLaden();" in lade, "Modelle erst, wenn die Dev settings sichtbar sind"
    assert '"Advisor-Modell": "Advisor model",' in SEITE
    assert '"Keins": "None",' in SEITE


def test_provider_errors_reach_the_model_without_keys(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    """Review 18.1.1: Der Fehlertext geht als Werkzeugergebnis an das Arbeitsmodell -- oft ein
    anderer Anbieter. Anbieter zitieren in Fehlern gern den Schluessel."""
    geheim = "mein-gespeicherter-schluessel-42"
    monkeypatch.setattr(Settings, "secrets", lambda self: [geheim])

    def kaputt(*args: Any, **kwargs: Any) -> str:
        raise RuntimeError(f"401 Unauthorized: key {geheim} rejected, "
                           "also tried Bearer abcdefghijklmnop12 and sk-proj-abcdefghijklmnopqr")

    monkeypatch.setattr(advisor, "fragen", kaputt)
    agent = _agent(_an(settings))
    try:
        fehler = agent._advisor_tool("Hilfe")["error"]
    finally:
        agent.close()
    assert "nicht erreichbar" in fehler and "401 Unauthorized" in fehler
    for teil in (geheim, "abcdefghijklmnop12", "sk-proj-abcdefghijklmnopqr"):
        assert teil not in fehler


def test_the_plan_survives_odd_provider_answers(monkeypatch: pytest.MonkeyPatch,
                                                settings: Settings) -> None:
    """Review 18.1.1: Antworten in Teilen (Denken + Text) und halbe Unicode-Zeichen."""
    antworten = iter([
        _message(content=[{"type": "thinking", "thinking": "intern"},  # type: ignore[arg-type]
                          {"type": "text", "text": "1. Plan in Teilen"}]),
        _message(content="Plan mit \ud800 kaputtem Zeichen"),
    ])
    monkeypatch.setattr("litellm.completion", lambda **kwargs: next(antworten))
    assert advisor.fragen(settings, STARK, "x", "") == "1. Plan in Teilen"
    plan = advisor.fragen(settings, STARK, "x", "")
    assert "\ud800" not in plan
    plan.encode("utf-8")

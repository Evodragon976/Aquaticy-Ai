"""20.2.5: der Agent -- Ortsfragen, gezielte Angaben, Nachtraege, Verlauf und Fehlerwege.

Jeder Test scheitert auf der Fassung davor, Gegenproben sind so benannt.
"""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import agent as agent_module
from aquaticy.agent import Agent, _Nachtraege, is_transient, needs_place
from aquaticy.cache import Cache
from aquaticy.config import Settings
from aquaticy.tools import Toolbox
from tests.test_agent import ScriptedLLM, _message, toolbox  # noqa: F401
from tests.test_v1140_terra import einstellungen  # noqa: F401
from tests.test_v1201 import NACHRICHTEN, _strukturiert

# -- Fragt nach dem Ort -- aber nur, wenn er fehlt ------------------------------------------------


@pytest.mark.parametrize("frage", [
    "Wetter Berlin", "wetter berlin morgen", "Kino Bremen heute", "Apotheke Köln Notdienst",
    "Wetter New York", "Wetter im Harz", "Wetter am Bodensee", "Wetter auf Sylt",
    "Wetter an der Ostsee", "Wetter in 28195", "Öffnungszeiten Ikea Bremen"])
def test_a_place_in_the_question_is_seen(frage: str) -> None:
    assert not needs_place(frage)


@pytest.mark.parametrize("frage", [
    "Wie entsteht Wetter?", "Was ist eine Apotheke?", "Wer hat das Kino erfunden?",
    "Warum ist das Wetter im Sommer wärmer?"])
def test_questions_about_facts_need_no_place(frage: str) -> None:
    assert not needs_place(frage)


@pytest.mark.parametrize("frage", ["Wie wird das Wetter für Montag?", "Wetter für Freitag"])
def test_a_weekday_is_no_place(frage: str) -> None:
    assert needs_place(frage)


@pytest.mark.parametrize("frage", [
    "Wie wird das Wetter am Samstag?", "Welche Kinos gibt es?", "Öffnungszeiten Aldi",
    "Zeig mir die Veranstaltungen im September", "Was läuft heute im Kino?"])
def test_counterpart_these_still_need_a_place(frage: str) -> None:
    assert needs_place(frage)


def test_a_saved_name_is_no_known_place(
        monkeypatch: pytest.MonkeyPatch, einstellungen: Settings,  # noqa: F811
        toolbox: Toolbox) -> None:  # noqa: F811
    """Im Vorspann der gemerkten Angaben steht "Anrede, Vorlieben, Ort"."""
    from dataclasses import replace

    from aquaticy.memory import Memory

    settings = replace(einstellungen, memory_enabled=True)
    speicher = Memory(settings.db_path, settings.data_dir, settings.memory_key)
    speicher.remember("Der Nutzer heißt Louis.", "person:name")
    agent = Agent(settings, cache=None, toolbox=toolbox)
    toolbox.memory_blocked = False
    toolbox._memory_store = speicher
    toolbox.settings = settings
    assert "Louis" in agent._person_prompt() and not agent._place_known()
    speicher.remember("Wohnt in Bremen.", "person:wohnort")
    assert agent._place_known(), "Gegenprobe"


def test_the_window_opens_only_without_a_place(
        monkeypatch: pytest.MonkeyPatch, einstellungen: Settings,  # noqa: F811
        toolbox: Toolbox) -> None:  # noqa: F811
    from aquaticy.subagents import Plan
    from tests.test_v1140_terra import _denken

    for frage, erwartet in (("Wetter Berlin", 0), (NACHRICHTEN, 1)):
        _strukturiert(monkeypatch, [Plan(True, ["x"])])
        gefragt: list[str] = []
        agent = Agent(_denken(einstellungen), cache=None, toolbox=toolbox)
        agent.set_ask_handler(lambda f, o, gefragt=gefragt: gefragt.append(f) or "Bremen")
        agent.ask(frage, stream=False, structured=True)
        assert len(gefragt) == erwartet, frage


# -- Welche Angabe ist gefragt? -------------------------------------------------------------------


@pytest.mark.parametrize("frage", [
    "Wie öffne ich das Menü in Word?", "Wo finde ich das Menü der App?",
    "Wann ist die Fähre auf Juist?", "Was ist los mit meinem PC?"])
def test_no_menu_card_for_a_program_menu(frage: str) -> None:
    assert agent_module.wanted_detail(frage) == ""


@pytest.mark.parametrize("frage,angabe", [
    ("Menü der Kantine heute", "Speisekarte"), ("Wann hat Aldi heute auf?", "Öffnungszeiten"),
    ("Was ist los am Wochenende?", "Veranstaltungen")])
def test_counterpart_real_details_are_still_wanted(frage: str, angabe: str) -> None:
    assert angabe in agent_module.wanted_detail(frage)


# -- Fehler: wiederholen oder nicht ---------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "BadRequestError: This model's maximum context length is 4096 tokens. You requested 5021",
    "AuthenticationError: Error code: 401 - request id 5035029"])
def test_a_number_is_no_gateway_error(text: str) -> None:
    assert not is_transient(text)


@pytest.mark.parametrize("text", ["HTTP 502 Bad Gateway", "Error code: 504", "503"])
def test_counterpart_gateway_errors_are_retried(text: str) -> None:
    assert is_transient(text)


# -- Nachtraege (/btw) ----------------------------------------------------------------------------


def test_an_addendum_keeps_its_lines_and_is_never_cut_silently() -> None:
    offen = _Nachtraege()
    offen.oeffnen()
    code = "Nimm das:\ndef f():\n    return 1"
    assert offen.dazu(code + "   \n") and offen.nehmen() == [code]
    assert not offen.dazu("x" * (offen.MAX_ZEICHEN + 1)), "die Seite schickt ihn danach ganz"
    assert not offen.dazu("  \n ") and offen.nehmen() == []


# -- Verlauf und Werkzeug-Ausgaben ----------------------------------------------------------------


def test_a_cut_tool_result_says_so(monkeypatch: pytest.MonkeyPatch, settings: Settings,
                                   toolbox: Toolbox) -> None:  # noqa: F811
    agent = Agent(settings, cache=None, toolbox=toolbox)
    lang = {"events": [{"titel": f"Termin {i}"} for i in range(3000)]}
    monkeypatch.setattr(toolbox, "call", lambda name, args: lang)
    aufruf = {"id": "a", "type": "function",
              "function": {"name": "calendar_events", "arguments": "{}"}}
    text = agent._tool_result(aufruf)["content"]
    assert "[gekürzt: Die Ausgabe war länger" in text[-120:] and len(text) == agent.blob_limit()
    monkeypatch.setattr(toolbox, "call", lambda name, args: {"events": []})
    assert json.loads(agent._tool_result(aufruf)["content"]) == {"events": []}, "Gegenprobe"


def test_code_in_tool_calls_counts_for_the_window(settings: Settings,
                                                  toolbox: Toolbox) -> None:  # noqa: F811
    agent = Agent(settings, cache=None, toolbox=toolbox)
    zeilen = "print('hallo')\n" * 3000
    for nummer in range(4):
        agent.messages += [
            {"role": "user", "content": f"Aufgabe {nummer}"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": f"c{nummer}", "type": "function", "function": {
                    "name": "vm_write",
                    "arguments": json.dumps({"path": f"a{nummer}.py", "text": zeilen})}}]},
            {"role": "tool", "tool_call_id": f"c{nummer}", "name": "vm_write",
             "content": '{"written": true}'},
            {"role": "assistant", "content": f"Datei {nummer} ist fertig."}]
    agent.messages.append({"role": "user", "content": "Und jetzt?"})
    agent._trim_history()
    voll = len(json.dumps(agent.messages, ensure_ascii=False))
    assert voll <= agent._budget_chars() * 1.1, "sonst wirft der Anbieter den Anfang weg"
    fragen = [m["content"] for m in agent.messages if m["role"] == "user"]
    assert fragen == [f"Aufgabe {i}" for i in range(4)] + ["Und jetzt?"]
    erste = json.loads(agent.messages[2]["tool_calls"][0]["function"]["arguments"])
    assert erste["path"] == "a0.py" and erste["text"].endswith("[…]"), "gueltiges JSON"


def test_stop_during_the_second_round_is_no_error(settings: Settings,
                                                  toolbox: Toolbox) -> None:  # noqa: F811
    meldungen: list[tuple[str, Any]] = []
    agent = Agent(settings, cache=None, toolbox=toolbox,
                  on_event=lambda name, daten: meldungen.append((name, daten)))
    agent._fresh_hits = lambda frage: ""  # type: ignore[method-assign]

    def abbruch(*a: Any, **kw: Any) -> Any:
        agent._stop.set()
        raise agent_module.Abgebrochen()

    agent._completion_with_retry = abbruch  # type: ignore[method-assign]
    agent._second_round(agent_module.AgentResult(answer="Alt"), question="x", stream=False)
    assert not [daten for name, daten in meldungen if name == "error"]


def test_reviewers_are_told_where_the_code_was_cut(settings: Settings,
                                                   toolbox: Toolbox) -> None:  # noqa: F811
    agent = Agent(settings, cache=None, toolbox=toolbox)
    agent.mode, agent.structured, agent.use_subagents = "code", True, True
    auftraege: list[Any] = []
    agent._run_subagents = lambda tasks: auftraege.extend(tasks) or []  # type: ignore
    agent._code_pruefen("Schreib", "```python\n" + "wert = 1234567890\n" * 900 + "```")
    assert auftraege and all("[Hier endet der Auszug." in a.text for a in auftraege)
    assert "wert = 1234567890\n\n[Hier endet" in auftraege[0].text, "an einer Zeile geschnitten"
    auftraege.clear()
    agent._code_pruefen("Schreib", "```python\n" + "x = 1\n" * 30 + "```")
    assert "[Hier endet" not in auftraege[0].text, "Gegenprobe"


@pytest.mark.parametrize("stream", [False, True])
def test_half_an_emoji_in_the_last_answer_does_not_break_the_stream(
        monkeypatch: pytest.MonkeyPatch, settings: Settings, toolbox: Toolbox,  # noqa: F811
        stream: bool) -> None:
    text = "Fertig \ud83d hier"
    antwort = (iter([SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(
        content=text, tool_calls=None))])]) if stream else _message(text))
    monkeypatch.setattr("litellm.completion", ScriptedLLM(antwort))
    stuecke: list[str] = []
    agent = Agent(settings, cache=None, toolbox=toolbox, on_event=lambda name, daten: (
        stuecke.append(daten["text"]) if name == "answer_chunk" else None))
    fertig = agent._final_answer_blocking(stream=stream)
    for teil in (fertig, *stuecke):
        teil.encode("utf-8")
    assert "Fertig" in fertig and stuecke


def test_a_locked_database_does_not_swallow_the_answer(
        monkeypatch: pytest.MonkeyPatch, settings: Settings,
        toolbox: Toolbox) -> None:  # noqa: F811
    monkeypatch.setattr("litellm.completion", ScriptedLLM(_message("Die Antwort.")))
    cache = Cache(settings.db_path)

    def gesperrt(*a: Any, **kw: Any) -> int:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cache, "add_history", gesperrt)
    meldungen: list[str] = []
    agent = Agent(settings, cache=cache, toolbox=toolbox, on_event=lambda name, daten: (
        meldungen.append(daten["message"]) if name == "error" else None))
    assert agent.ask("Erklär mir den Event-Loop", stream=False).answer == "Die Antwort."
    assert any("Nicht im Verlauf gespeichert" in text for text in meldungen)

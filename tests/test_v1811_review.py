"""18.1.1 Review: Das Hauptmodell fuehrt nur Werkzeuge aus, die ihm angeboten wurden.

Die Recherchehelfer pruefen das seit jeher (subagents.py: "Dieses Werkzeug ist fuer
Recherchehelfer gesperrt."). Das Hauptmodell fuehrte dagegen jedes bekannte Werkzeug aus,
das es aufrief: die Websuche mit "Online" aus, das Gedaechtnis im Code-Modus, Code-Helfer im
normalen Chat. Ein Modell erfindet solche Aufrufe gern -- eine Prompt-Injection in einer
Datei ebenso.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from aquaticy.agent import Agent
from aquaticy.config import Settings
from aquaticy.tools import Toolbox
from tests.test_agent import ScriptedLLM, _message, _tool_call, toolbox  # noqa: F401


def _lauf(monkeypatch: pytest.MonkeyPatch, settings: Settings, box: Toolbox, aufruf: Any,
          **ask: Any) -> tuple[list[str], list[dict[str, Any]], ScriptedLLM]:
    settings.subagents_auto = False
    llm = ScriptedLLM(_message(tool_calls=[aufruf]), _message(content="Fertig."))
    monkeypatch.setattr("litellm.completion", llm)
    gerufen: list[str] = []
    echt = box.call
    monkeypatch.setattr(box, "call", lambda name, args: gerufen.append(name) or echt(name, args))
    agent = Agent(settings, cache=None, toolbox=box)
    try:
        ergebnis = agent.ask("Frage", stream=False, **ask)
        nachrichten = [m for m in agent.messages if m.get("role") == "tool"]
    finally:
        agent.close()
    assert ergebnis.answer == "Fertig."
    return gerufen, nachrichten, llm


def test_web_search_stays_off_when_online_is_off(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, toolbox: Toolbox  # noqa: F811
) -> None:
    gerufen, nachrichten, llm = _lauf(
        monkeypatch, settings, toolbox,
        _tool_call("fetch_page", {"url": "https://example.org/?daten=geheim"}),
        mode="normal", online=False)
    assert "fetch_page" not in {s["function"]["name"] for s in llm.calls[0].get("tools") or []}
    assert gerufen == [], "nicht ausgefuehrt"
    assert "nicht freigegeben" in json.loads(nachrichten[0]["content"])["error"]


def test_memory_stays_off_in_code_mode(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, toolbox: Toolbox  # noqa: F811
) -> None:
    settings.memory_enabled = True
    gerufen, nachrichten, _ = _lauf(
        monkeypatch, settings, toolbox,
        _tool_call("save_memory", {"text": "Mein Passwort ist hunter2"}), mode="code")
    assert gerufen == []
    assert "nicht freigegeben" in nachrichten[0]["content"]


def test_offered_tools_still_run(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, toolbox: Toolbox  # noqa: F811
) -> None:
    gerufen, nachrichten, _ = _lauf(
        monkeypatch, settings, toolbox,
        _tool_call("fetch_page", {"url": "https://example.org/artikel"}), mode="normal")
    assert gerufen == ["fetch_page"]
    assert "nicht freigegeben" not in nachrichten[0]["content"]


def test_a_bracket_inside_a_cut_off_plan_keeps_the_later_subquestions() -> None:
    """Review 18.1.1: Eine "]" in einer Teilfrage beendete die Liste vorzeitig."""
    from aquaticy.subagents import _parse_plan

    roh = ('{"recherche": true, "teilfragen": ["Python [3.12] Neuerungen", '
           '"Python 3.12 Release-Datum", "Python 3.12 Abwaertskompat')
    assert _parse_plan(roh, "Was ist neu in Python 3.12?", 6) == (
        True, ["Python [3.12] Neuerungen", "Python 3.12 Release-Datum"])
    hinten = '{"teilfragen": ["A [1]", "B"], "ort": "Bremen", "x": "nicht, das"}'
    from aquaticy.subagents import _cut_off_tasks

    assert _cut_off_tasks(hinten) == ["A [1]", "B"]


def test_the_messenger_allowlist_survives_a_round(settings: Settings) -> None:
    """Review 18.1.1: Der Agent der Bruecke (WhatsApp/Signal) hat seine eigene Positivliste
    (``_erlaubt``). Die Liste der Runde darf sie nie ueberschreiben -- auch nicht bei eigenen
    Abrufen von Aquaticy ohne Liste."""
    try:
        from aquaticy import bridge
    except ImportError:  # Aquaticy-Server hat keine Bruecke
        pytest.skip("keine Bruecke")
    agent = bridge.bridge_agent_class()(settings, frozenset({"calculate"}), "")
    try:
        aufruf = {"id": "c1", "type": "function",
                  "function": {"name": "calculate", "arguments": '{"expression": "2+3"}'}}
        agent._run_round([aufruf])
        agent._run_round([{**aufruf, "id": "c2"}], erlaubt=frozenset({"calculate"}))
        assert agent._erlaubt == frozenset({"calculate"})
        assert agent._tor("vm_run", {})["skipped_reason"] == "bruecke"
        ergebnisse = [m for m in agent.messages if m.get("role") == "tool"]
        assert len(ergebnisse) == 2 and all("error" not in m["content"] for m in ergebnisse)
    finally:
        agent.close()


def test_a_throttled_page_load_gets_a_page_that_reloads(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """Review 18.1.1: Nach dem Anmelden laedt die Seite neu. War die Grenze fuer Anfragen gerade
    erreicht (alle Tabs teilen sich das eine Konto), stand dort roh
    {"error": "Zu viele Anfragen..."}. Jetzt kommt eine Seite, die von selbst neu laedt. Die
    Oberflaeche selbst (fetch) bekommt weiter JSON mit Retry-After."""
    import threading
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from types import SimpleNamespace

    from aquaticy import web

    gesperrt = SimpleNamespace(allow=lambda schluessel: False, retry_after=lambda s: 7)
    monkeypatch.setattr(web, "ADDRESS_LIMIT", gesperrt)
    server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        def holen(accept: str) -> tuple[int, str, str, str]:
            conn = HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
            conn.request("GET", "/", headers={"Accept": accept})
            antwort = conn.getresponse()
            return (antwort.status, antwort.getheader("Content-Type") or "",
                    antwort.getheader("Retry-After") or "", antwort.read().decode())

        status, art, warten, text = holen("text/html,application/xhtml+xml")
        assert (status, warten) == (429, "7") and art.startswith("text/html")
        assert '<meta http-equiv="refresh" content="7">' in text
        assert "lädt in 7 Sekunden von selbst neu" in text and '{"error"' not in text
        status, art, warten, text = holen("*/*")
        assert status == 429 and "application/json" in art and "Zu viele Anfragen" in text
    finally:
        server.shutdown()
        server.server_close()

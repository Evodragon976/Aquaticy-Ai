"""19.2.5 Server: Funde aus der Pruefung von 19.2.4 -- die Teile, die es im Server gibt.

Jeder Test scheitert auf 19.2.4 Server (cf957c2).
"""

from __future__ import annotations

import inspect
from typing import Any

# -- /btw: offene Nachtraege auf jedem Weg aus ask() ----------------------------------------------


def test_a_note_on_an_early_return_is_handed_back(settings, monkeypatch) -> None:
    """Rat der Modelle, Rechtspruefung, Quantenrechnen und leere Frage enden ohne _finish."""
    from aquaticy.agent import Agent, AgentResult

    agent = Agent(settings, cache=None)
    ereignisse: list[tuple[str, dict[str, Any]]] = []
    agent.on_event = lambda name, payload: ereignisse.append((name, payload))

    def frueh_zurueck(question: str, **kw: Any) -> AgentResult:
        assert agent.nachtrag("Und auch Spanien"), "waehrend der Aufgabe angenommen"
        return AgentResult(answer="Antwort des Rats")

    monkeypatch.setattr(agent, "_ask_turn", frueh_zurueck)
    agent.ask("Was ist die Hauptstadt von Frankreich?")
    assert ("btw_rest", {"texts": ["Und auch Spanien"], "zurueck": False}) in ereignisse
    assert not agent.nachtrag("Noch etwas"), "danach ist die Aufgabe zu"


def test_stop_during_the_check_hands_the_note_back(settings, monkeypatch) -> None:
    from aquaticy.agent import Agent

    agent = Agent(settings, cache=None)
    ereignisse: list[tuple[str, dict[str, Any]]] = []
    agent.on_event = lambda name, payload: ereignisse.append((name, payload))
    agent._nachtraege.oeffnen()
    agent.nachtrag("Erster Nachtrag")
    agent.nachtrag("Zweiter Nachtrag")

    def stopp_mitten_drin(text: str) -> str:
        agent.cancel()
        return "Abgebrochen."

    monkeypatch.setattr(agent, "_nachtrag_absage", stopp_mitten_drin)
    agent._nachtraege_aufnehmen()
    zurueck = [p for n, p in ereignisse if n == "btw_rest"]
    assert zurueck == [{"texts": ["Erster Nachtrag", "Zweiter Nachtrag"], "zurueck": True}]
    assert not any(n == "btw_done" for n, _ in ereignisse), "keine Absage"


# -- Keine virtual machine, auch nicht im Code (server/AGENTS.md) ----------------------------------


def test_no_vm_switch_code_for_btw_in_the_server() -> None:
    """19.2.4 hatte btw_als_neue_nachricht mit uebernommen -- im Server immer False, toter Code
    zu einer virtual machine, die es hier nicht gibt."""
    from aquaticy import web

    assert not hasattr(web, "btw_als_neue_nachricht")
    assert "workshop_on" not in inspect.getsource(web)

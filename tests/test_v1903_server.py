"""19.0.3 Server: Eine neue Frage wartet auf einen freien Schritt, statt abzubrechen.

Scheitert auf 19.0.2 Server.
"""

from __future__ import annotations

import threading


def test_a_new_question_waits_for_a_free_step_instead_of_failing(settings) -> None:
    """Nach ein paar schnellen Abbruechen waren alle Plaetze belegt -- die Frage brach ab."""
    from aquaticy.agent import Agent

    agent = Agent(settings, cache=None)
    for _ in range(4):
        assert agent._step_slots.acquire(blocking=False)
    threading.Timer(0.5, agent._step_slots.release).start()
    assert agent._abbrechbar(lambda: "fertig") == "fertig"

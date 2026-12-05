"""19.0.2 Server: Weitere Fehler (code-review). Jeder Test scheitert auf 19.0.1 Server."""

from __future__ import annotations

import pytest

from aquaticy.ownservices import own_sources


def test_appointments_at_an_office_are_no_question_to_my_calendar() -> None:
    assert own_sources("Gibt es Termine am Samstag beim Bürgeramt?") == ()


@pytest.mark.parametrize("frage", ["Gibt es Termine morgen bei mir?", "Gibt es heute Termine?",
                                   "Welche Termine habe ich morgen?"])
def test_own_appointments_still_go_to_my_calendar(frage: str) -> None:
    assert own_sources(frage) == ("calendar",)

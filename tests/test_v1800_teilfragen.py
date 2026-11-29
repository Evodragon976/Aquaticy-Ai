"""18.0.0: Die Agenten suchen, was zur Frage passt -- nicht immer Preise, Kritik, Aktuelles.

Gemeldet: Bei "geh auf GitHub und schau dir das Aquaticy-Ai-Repo an" zogen sechs Agenten los,
fuenf davon mit "Preise, Kosten und Gebuehren", "Erfahrungen, Kritik und bekannte Probleme" ...
Ursache: 200 Tokens fuer den Planer schnitten das JSON ab, und aufgefuellt wurde immer mit
derselben Liste, angehaengt an den ganzen Satz.
"""

from __future__ import annotations

from typing import Any

import pytest

from aquaticy.config import Settings
from aquaticy.subagents import (
    PLANNER_PROMPT,
    _parse_plan,
    plan_request,
    planner_tokens,
    search_core,
    spread_tasks,
    topic_of,
)
from tests.test_subagents import _reply

REPO_FRAGE = "bitte gehe auf github und gehe in das Aquaticy Ai repo und schaue es dir bitte an"


def _texte(frage: str, anzahl: int = 6) -> list[str]:
    return [task.text for task in spread_tasks(frage, [frage], anzahl)]


def test_a_repo_question_gets_no_price_or_review_agents() -> None:
    texte = _texte(REPO_FRAGE)
    assert len(texte) == 6
    zusammen = " ".join(texte).lower()
    for falsch in ("preise", "kosten", "gebuehren", "gebühren", "kritik"):
        assert falsch not in zusammen, (falsch, texte)
    assert any("Issues" in text for text in texte) and any("README" in text for text in texte)


def test_padding_uses_the_core_of_the_question_not_the_whole_sentence() -> None:
    kern = search_core(REPO_FRAGE)
    assert "bitte" not in kern and "schaue" not in kern and "gehe" not in kern
    assert "Aquaticy" in kern and "repo" in kern
    assert all(text.startswith(kern) for text in _texte(REPO_FRAGE)[1:])


@pytest.mark.parametrize(("frage", "thema"), [
    (REPO_FRAGE, "software"),
    ("Wer ist Ada Lovelace?", "person"),
    ("Gute Cafés mit WLAN in Bremen", "ort"),
    ("Bester Akkusauger unter 300 Euro", "produkt"),
    ("Was ist heute in Berlin passiert?", "nachricht"),
    ("Wie richte ich WireGuard auf dem Router ein?", "anleitung"),
    ("Warum ist der Himmel blau?", "allgemein"),
])
def test_the_angles_follow_the_topic(frage: str, thema: str) -> None:
    assert topic_of(frage) == thema


def test_a_product_question_still_looks_at_prices() -> None:
    zusammen = " ".join(_texte("Bester Akkusauger unter 300 Euro", 8))
    assert "Preise" in zusammen and "Tests" in zusammen


def test_different_questions_get_different_angles() -> None:
    a = [text.split(" -- ", 1)[1] for text in _texte(REPO_FRAGE)[1:]]
    b = [text.split(" -- ", 1)[1] for text in _texte("Wer ist Ada Lovelace?")[1:]]
    assert not set(a) & set(b), "kein festes Schema mehr"


def test_the_planner_gets_room_for_all_subquestions() -> None:
    assert planner_tokens(1) <= 200, "die Rueckfrage im Pro-Modus bleibt klein"
    assert planner_tokens(6) >= 400 and planner_tokens(12) >= 800
    assert planner_tokens(10_000) <= 1400


def test_the_planner_call_uses_the_room(monkeypatch: pytest.MonkeyPatch,
                                        settings: Settings) -> None:
    gesehen: dict[str, Any] = {}

    def completion(**kwargs: Any):
        gesehen.update(kwargs)
        return _reply(content='{"recherche": true, "teilfragen": ["A", "B"]}')

    monkeypatch.setattr("litellm.completion", completion)
    plan_request("Frage", settings, limit=12)
    assert gesehen["max_tokens"] == planner_tokens(12) > 200


def test_a_cut_off_plan_keeps_its_finished_subquestions() -> None:
    roh = ('{"recherche": true, "teilfragen": ["Aquaticy Ai GitHub README Zweck", '
           '"Aquaticy Ai offene Issues \\"Bug\\"", "Aquaticy Ai Rel')
    braucht, teile = _parse_plan(roh, REPO_FRAGE, 6)
    assert braucht is True
    assert teile == ["Aquaticy Ai GitHub README Zweck", 'Aquaticy Ai offene Issues "Bug"']


def test_a_cut_off_plan_without_subquestions_falls_back_to_the_question() -> None:
    assert _parse_plan('{"recherche": true, "teilfr', "Frage", 6) == (True, ["Frage"])
    assert _parse_plan('{"recherche": true, "teilfragen": ["Anf', "Frage", 6) == (
        True, ["Frage"])
    assert _parse_plan('kein json "teilfragen" x ["A", "B"', "Frage", 6) == (True, ["Frage"])


def test_the_prompt_no_longer_prescribes_one_list() -> None:
    assert "Preise und Kosten, Erfahrungen und Kritik" not in PLANNER_PROMPT
    assert "es gibt keine feste" in PLANNER_PROMPT
    assert "nur, wenn sie zur Frage passen" in PLANNER_PROMPT


def test_the_master_prompt_no_longer_prescribes_one_list() -> None:
    from aquaticy.master import PLAN_PROMPT

    assert "Preise und Kosten, Erfahrungen\n  und Kritik" not in PLAN_PROMPT
    assert "nicht nach einer festen Liste" in PLAN_PROMPT


def test_the_main_model_prompt_no_longer_prescribes_one_list() -> None:
    """Auch das Hauptmodell (Werkzeug `research_subtasks`) bekam dieselbe feste Liste."""
    from aquaticy.agent import AGENTS_PROMPT

    assert "Preise und Kosten, Erfahrungen und Kritik" not in " ".join(AGENTS_PROMPT.split())
    assert "es gibt keine feste" in AGENTS_PROMPT
    assert "wenn sie zur Frage passen" in AGENTS_PROMPT

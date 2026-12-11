"""19.1.3 Server: Rueckfragen und /btw (wie Aquaticy-Ai, nur mit den Teilen des Servers).

Jeder Test scheitert auf 19.0.3 Server.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from aquaticy import rueckfrage
from tests.test_agent import ScriptedLLM, _message
from tests.test_tools import SchreibenderGoogle, _google_box

SEITE = (Path(rueckfrage.__file__).with_name("webui.html")).read_text(encoding="utf-8")


def _box(settings: Any, text: str = "", modus: str = "normal") -> tuple[Any, Any, list[str]]:
    fake = SchreibenderGoogle()
    box = _google_box(settings, fake)
    settings.google_write = True
    fragen: list[str] = []
    box.ask_handler = lambda frage, optionen=None: fragen.append(frage) or "ja"
    box.auftrag_erlaubt, box.auftrag_text, box.rueckfragen = True, text, modus
    return box, fake, fragen


def test_an_explicit_order_needs_no_question(settings) -> None:
    box, fake, fragen = _box(settings, "Trag mir morgen um 9 Uhr Zahnarzt ein")
    assert box.calendar_add("Zahnarzt", "2026-12-07T09:00:00")["created"] is True
    assert fragen == [] and fake.calls


@pytest.mark.parametrize("text", ["Was steht morgen an?", "Trag mir nichts ein",
                                  "Soll ich den Zahnarzt eintragen?"])
def test_unclear_orders_still_ask(settings, text: str) -> None:
    box, _, fragen = _box(settings, text)
    box.calendar_add("Zahnarzt", "2026-12-07T09:00:00")
    assert len(fragen) == 1


def test_a_remembered_answer_counts_in_this_chat(settings) -> None:
    box, _, fragen = _box(settings)
    box.mail_draft("Betreff", "Text", to="wer@example.com")
    box.mail_draft("Betreff", "Text", to="wer@example.com")
    # 19.2.4: Ein zweiter Entwurf waere doppelt da -- dafuer gilt ein gemerktes Ja nicht mehr
    # (Fund N10). Ein gemerktes Nein gilt weiter fuer jede Art.
    assert len(fragen) == 2
    box.ask_handler = lambda frage, optionen=None: fragen.append(frage) or "nein"
    box.mail_draft("Anders", "Text", to="wer@example.com")
    zweites = box.mail_draft("Anders", "Text", to="wer@example.com")
    assert len(fragen) == 3 and "vorhin abgelehnt" in str(zweites)


def test_after_mail_or_web_content_it_always_asks(settings) -> None:
    box, _, fragen = _box(settings, "Trag mir morgen um 9 Uhr Zahnarzt ein", "selbststaendig")
    box.untrusted_seen = True
    box.calendar_add("Zahnarzt", "2026-12-07T09:00:00")
    assert len(fragen) == 1


def test_on_its_own_mode_skips_normal_questions(settings) -> None:
    box, _, fragen = _box(settings, "", "selbststaendig")
    box.mail_draft("Betreff", "Text", to="wer@example.com")
    assert fragen == []
    assert box._confirm("Etwas ohne Art?") == "" and len(fragen) == 1


def test_a_note_during_work_joins_the_running_task(settings, monkeypatch) -> None:
    from aquaticy.agent import NACHTRAG, Agent

    aufrufe: list[list[dict[str, Any]]] = []
    agent = Agent(settings, cache=None)

    def modell(**kw: Any) -> Any:
        aufrufe.append(list(kw["messages"]))
        if len(aufrufe) == 1:
            assert agent.nachtrag("Und nenne auch Madrid.")
            return _message("Paris.")
        return _message("Paris und Madrid.")

    monkeypatch.setattr("litellm.completion", modell)
    assert agent.ask("Hauptstadt von Frankreich?", stream=False).answer == "Paris und Madrid."
    assert any(m.get("content") == NACHTRAG + "Und nenne auch Madrid." for m in aufrufe[-1])


def test_the_page_has_the_shield_and_btw() -> None:
    knopf = SEITE.index('id="rueckfragen"')
    assert knopf < SEITE.index('<button class="mic" id="mic"')
    assert "const BTW_RE = " in SEITE and '"/api/btw"' in SEITE
    for text in ("Mehr nachfragen", "Selbstständig", "Nachtrag, während Aquaticy arbeitet"):
        assert f'"{text}":' in SEITE


# -- Chat zusammenfassen: derselbe Chat geht beliebig lange weiter ------------------------------


def _langer_chat(agent: Any, runden: int = 12) -> None:
    for nummer in range(runden):
        agent.messages.append({"role": "user", "content": f"Frage {nummer}: " + "Text " * 200})
        agent.messages.append({"role": "assistant", "content": f"Antwort {nummer}: " + "x " * 300})


def test_a_long_chat_is_summarised_and_goes_on(settings, monkeypatch) -> None:
    from aquaticy.agent import KOMPAKT_ANTWORT, KOMPAKT_BEHALTEN, KOMPAKT_PREFIX, Agent

    aufrufe: list[list[dict[str, Any]]] = []

    def modell(**kw: Any) -> Any:
        aufrufe.append(list(kw["messages"]))
        if len(aufrufe) == 1:
            return _message("Der Nutzer plant eine Reise nach Rom. Offen: Hotel buchen.")
        return _message("Gern, weiter mit dem Hotel.")

    monkeypatch.setattr("litellm.completion", modell)
    agent = Agent(settings, cache=None)
    monkeypatch.setattr(agent, "_budget_chars", lambda: 20_000)
    _langer_chat(agent)
    juengste = agent.messages[-KOMPAKT_BEHALTEN:]
    ereignisse: list[str] = []
    agent.on_event = lambda name, payload: ereignisse.append(name)
    agent.ask("Und welches Hotel nehmen wir?", stream=False)
    assert agent.messages[1]["content"].startswith(KOMPAKT_PREFIX)
    assert "Reise nach Rom" in agent.messages[1]["content"]
    assert agent.messages[2]["content"] == KOMPAKT_ANTWORT
    assert all(m in agent.messages for m in juengste), "die juengsten bleiben ganz"
    assert "compact_done" in ereignisse
    assert "Frage 0:" not in str(aufrufe[-1]), "der alte Anfang ist zusammengefasst"
    from aquaticy.agent import own_words

    assert own_words(agent.messages[1]["content"]) == "", "keine Worte des Nutzers"


def test_a_failed_summary_changes_nothing(settings, monkeypatch) -> None:
    from aquaticy.agent import Agent

    def kaputt(**kw: Any) -> Any:
        raise RuntimeError("Modell weg")

    monkeypatch.setattr("litellm.completion", kaputt)
    agent = Agent(settings, cache=None)
    monkeypatch.setattr(agent, "_budget_chars", lambda: 20_000)
    _langer_chat(agent)
    vorher = [dict(m) for m in agent.messages]
    assert agent.kompaktieren() is False
    assert agent.messages == vorher


def test_a_short_chat_is_not_summarised(settings, monkeypatch) -> None:
    from aquaticy.agent import Agent

    agent = Agent(settings, cache=None)
    _langer_chat(agent, runden=2)
    assert agent.kompaktieren(erzwingen=True) is False


def test_compact_is_a_command_on_the_page() -> None:
    assert '["compact", "Chat zusammenfassen und weiterschreiben"]' in SEITE
    assert '"Chat zusammenfassen und weiterschreiben":' in SEITE
    assert 'case "compact_done":' in SEITE


def test_the_summary_is_never_taken_as_the_users_own_words(settings, monkeypatch) -> None:
    """Sie kann Begriffe aus Mails oder privaten Repos enthalten -- dann fragt der Leak-Schutz."""
    from aquaticy.agent import KOMPAKT_ANTWORT, KOMPAKT_PREFIX, Agent

    monkeypatch.setattr("litellm.completion", lambda **kw: _message("ok"))
    agent = Agent(settings, cache=None)
    agent.messages[1:1] = [{"role": "user", "content": KOMPAKT_PREFIX + "Projekt Falkenhorst"},
                           {"role": "assistant", "content": KOMPAKT_ANTWORT}]
    agent.ask("Wie spät ist es in Tokio?", stream=False)
    assert "Falkenhorst" not in agent.toolbox.user_said
    assert "Tokio" in agent.toolbox.user_said


def test_the_summariser_sees_only_user_words_and_answers(settings, monkeypatch) -> None:
    from aquaticy.agent import NACHTRAG, PRE_RESEARCH_PREFIX, Agent

    eingaben: list[str] = []

    def modell(**kw: Any) -> Any:
        eingaben.append(str(kw["messages"][-1]["content"]))
        return _message("Zusammenfassung.")

    monkeypatch.setattr("litellm.completion", modell)
    agent = Agent(settings, cache=None)
    agent.messages.append({"role": "user", "content": PRE_RESEARCH_PREFIX + " GEHEIMWEB"})
    agent.messages.append({"role": "user", "content": NACHTRAG + "Und nimm Blau."})
    _langer_chat(agent)
    assert agent.kompaktieren(erzwingen=True)
    assert "GEHEIMWEB" not in eingaben[0]
    assert "Nutzer (Nachtrag): Und nimm Blau." in eingaben[0]


def test_an_old_summary_survives_a_very_long_chat(settings, monkeypatch) -> None:
    """Mehr als 60.000 Zeichen neuer Nachrichten: die alte Zusammenfassung geht ganz mit."""
    from aquaticy.agent import KOMPAKT_ANTWORT, KOMPAKT_PREFIX, Agent

    eingaben: list[str] = []

    def modell(**kw: Any) -> Any:
        eingaben.append(str(kw["messages"][-1]["content"]))
        return _message(f"Lieblingsfarbe Blau. Stand {len(eingaben)}.")

    monkeypatch.setattr("litellm.completion", modell)
    agent = Agent(settings, cache=None)
    agent.messages.append({"role": "user", "content": KOMPAKT_PREFIX + "Lieblingsfarbe Blau."})
    agent.messages.append({"role": "assistant", "content": KOMPAKT_ANTWORT})
    for nummer in range(40):
        agent.messages.append({"role": "user", "content": f"Frage {nummer}: " + "Wort " * 400})
        agent.messages.append({"role": "assistant", "content": "Antwort " * 400})
    assert agent.kompaktieren(erzwingen=True)
    assert len(eingaben) > 1, "in Stuecken"
    assert "Lieblingsfarbe Blau" in eingaben[0] and "Frage 0:" in eingaben[0]
    assert all("Lieblingsfarbe Blau" in e for e in eingaben), "die Zusammenfassung geht mit"
    ende = f"Lieblingsfarbe Blau. Stand {len(eingaben)}."
    # 19.2.4: Die Zusammenfassung steht als Daten im Verlauf (kompakt_nachricht).
    from aquaticy.agent import kompakt_nachricht, kompakt_text

    assert agent.messages[1]["content"] == kompakt_nachricht(ende)
    assert kompakt_text(agent.messages[1]["content"]) == ende


def test_after_a_failure_it_waits_a_few_questions(settings, monkeypatch) -> None:
    from aquaticy.agent import KOMPAKT_PAUSE, Agent

    aufrufe: list[int] = []

    def kaputt(**kw: Any) -> Any:
        aufrufe.append(1)
        raise RuntimeError("weg")

    monkeypatch.setattr("litellm.completion", kaputt)
    agent = Agent(settings, cache=None)
    monkeypatch.setattr(agent, "_budget_chars", lambda: 20_000)
    _langer_chat(agent)
    assert agent.kompaktieren() is False and len(aufrufe) == 1
    for _ in range(KOMPAKT_PAUSE):
        assert agent.kompaktieren() is False
    assert len(aufrufe) == 1, "keine neuen Versuche in der Pause"
    agent.kompaktieren()
    assert len(aufrufe) == 2


# -- Agenten auch beim Coden: Code-Pruefer ------------------------------------------------------

LANGER_CODE = "```python\n" + "\n".join(f"x{n} = {n}" for n in range(20)) + "\n```"


def _code_agent(settings: Any, monkeypatch: pytest.MonkeyPatch, befund: str,
                *antworten: Any) -> tuple[Any, list[list[Any]]]:
    from aquaticy.agent import Agent

    settings.max_subagents = 6
    monkeypatch.setattr("litellm.completion", ScriptedLLM(*antworten))
    agent = Agent(settings, cache=None)
    agent.mode, agent.structured, agent.online = "code", True, True
    auftraege: list[list[Any]] = []

    def helfer(self: Any, tasks: list[Any]) -> list[dict[str, Any]]:
        auftraege.append(tasks)
        return [{"task": t.text, "summary": befund} for t in tasks]

    monkeypatch.setattr(Agent, "_run_subagents", helfer)
    monkeypatch.setattr(Agent, "_needs_research", lambda self, q: False)
    return agent, auftraege


def test_code_is_checked_by_agents_and_fixed(settings, monkeypatch) -> None:
    from aquaticy.agent import CODE_PRUEF_NACHBESSERN

    agent, auftraege = _code_agent(
        settings, monkeypatch, "Zeile 3: x2 muss 3 sein. Korrektur: x2 = 3",
        _message(LANGER_CODE), _message("Korrigiert:\n" + LANGER_CODE))
    ergebnis = agent.ask("Schreib mir ein Skript mit zwanzig Variablen.", stream=False)
    assert ergebnis.answer.startswith("Korrigiert:")
    assert len(auftraege) == 1 and len(auftraege[0]) == 2
    assert {t.art for t in auftraege[0]} == {"pruefung"}
    assert any(str(m.get("content")).startswith(CODE_PRUEF_NACHBESSERN[:40])
               for m in agent.messages)


@pytest.mark.parametrize("fall", ["ok", "kurz", "normal_modus", "fast"])
def test_no_check_when_not_needed(settings, monkeypatch, fall: str) -> None:
    code = "```python\nprint(1)\n```" if fall == "kurz" else LANGER_CODE
    agent, auftraege = _code_agent(settings, monkeypatch, "OK" if fall == "ok" else "Fehler",
                                   _message(code), _message("zweite"))
    if fall == "normal_modus":
        agent.mode = "normal"
    if fall == "fast":
        agent.fast = True
    ergebnis = agent.ask("Schreib mir ein Skript.", stream=False,
                         mode="normal" if fall == "normal_modus" else "code")
    assert ergebnis.answer == code
    if fall != "ok":
        assert auftraege == []


def test_the_checker_gets_its_own_prompt() -> None:
    from aquaticy.subagents import Task, helper_prompt

    text = helper_prompt(Task(text="Pruefe das.", art="pruefung"))
    assert "Code-Pruefer" in text and "Pruefe das." in text

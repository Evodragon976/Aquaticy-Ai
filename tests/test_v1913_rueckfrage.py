"""19.1.3: Rueckfragen -- ohne Frage, wenn der Auftrag klar in deiner Nachricht steht.

* Steht genau diese Aktion in der eigenen Nachricht ("Kommentiere in o/r #5 ..."), fragt
  Aquaticy nicht mehr. Vage Bitten, Verneinungen und Fragen nach Rat fragen weiter.
* Dieselbe Frage im selben Chat: Die fruehere Antwort gilt (Ja oder Nein).
* Code-Modus: "Mehr nachfragen", "Normal" oder "Selbstständig" (Schild neben dem Mikrofon).
* Sicherheitsrelevantes fragt immer, ebenso nach fremdem Text aus Web oder Mails.

Jeder Test scheitert auf 19.0.3.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import litellm  # noqa: F401 -- vor dem nachgebauten httpx.Client der GitHub-Fixture laden
import pytest

from aquaticy import rueckfrage
from tests.test_agent import ScriptedLLM, _message, _tool_call
from tests.test_v1500 import BASE, github  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")
KOMMENTAR = {"action": "comment", "repo": "o/r", "number": 5, "body": "Danke!"}


# -- Wann ist es ein Auftrag? --------------------------------------------------------------------


@pytest.mark.parametrize(("art", "text"), [
    ("github_push", "Pushe /work/Music-project auf GitHub nach o/r."),
    ("github_push", "Lade das Projekt auf GitHub hoch"),
    ("github_push", "push it to github please"),
    ("github_pr", "Öffne danach einen Pull Request."),
    ("github_comment", "Kommentiere in o/r #5: Danke!"),
    ("calendar_add", "Trag mir morgen um 9 Uhr Zahnarzt ein"),
    ("mail_draft", "Schreib eine Mail an Tom wegen Freitag"),
])
def test_a_clear_order_counts(art: str, text: str) -> None:
    assert rueckfrage.auftrag(art, text, "o/r")


@pytest.mark.parametrize(("art", "text"), [
    ("github_push", "Schau mal, ob der Code passt."),
    ("github_push", "Pushe das noch nicht."),
    ("github_push", "Soll ich das pushen?"),
    ("github_push", "Wie pushe ich das auf GitHub?"),
    ("github_push", "Pushe das nach andere/repo"),
    ("github_comment", "Pushe das auf GitHub"),
    ("calendar_add", "Trag mir nichts ein"),
])
def test_vague_negated_or_advice_questions_do_not_count(art: str, text: str) -> None:
    assert not rueckfrage.auftrag(art, text, "o/r")


def test_a_folder_path_is_no_repo_name() -> None:
    assert rueckfrage.auftrag("github_push", "Pushe /work/Music-project auf GitHub", "o/r")


def test_unknown_modes_fall_back_to_normal() -> None:
    assert rueckfrage.sauber("selbstständig") == "selbststaendig"
    assert rueckfrage.sauber("Selbststaendig") == "selbststaendig"
    assert rueckfrage.sauber("alles") == "normal"


# -- Werkzeugkasten ------------------------------------------------------------------------------


def _bereit(box: Any, text: str = "", modus: str = "normal") -> None:
    box.auftrag_erlaubt = True
    box.auftrag_text = text
    box.rueckfragen = modus


def test_an_explicit_order_needs_no_question(github) -> None:  # noqa: F811
    box, _, fragen, _ = github
    _bereit(box, "Kommentiere in o/r #5: Danke!")
    noten: list[Any] = []
    box.on_event = lambda name, payload: noten.append((name, payload))
    ergebnis = box.call("github_write", KOMMENTAR)
    assert ergebnis.get("comment") == 9 and fragen == []
    assert ("note", {"text": "Ohne Rückfrage: Das stand so in deiner Nachricht.",
                     "text_en": "Without asking: your message said so."}) in noten


@pytest.mark.parametrize("text", ["Schau dir das Issue an", "Kommentiere das nicht",
                                  "Soll ich das kommentieren?", "Kommentiere in x/y #5"])
def test_unclear_orders_still_ask(github, text: str) -> None:  # noqa: F811
    box, _, fragen, _ = github
    _bereit(box, text)
    box.call("github_write", KOMMENTAR)
    assert len(fragen) == 1


def test_the_model_can_insist_on_asking(github) -> None:  # noqa: F811
    box, _, fragen, _ = github
    _bereit(box, "Kommentiere in o/r #5: Danke!")
    box.call("github_write", {**KOMMENTAR, "ask_first": True})
    assert len(fragen) == 1 and box.sicher_fragen is False


def test_without_the_browser_chat_nothing_changes(github) -> None:  # noqa: F811
    """Messenger und Coworker setzen auftrag_erlaubt nie."""
    box, _, fragen, _ = github
    box.auftrag_text = "Kommentiere in o/r #5: Danke!"
    box.call("github_write", KOMMENTAR)
    assert len(fragen) == 1


def test_after_web_or_mail_content_it_always_asks(github) -> None:  # noqa: F811
    box, _, fragen, _ = github
    _bereit(box, "Kommentiere in o/r #5: Danke!", "selbststaendig")
    box.untrusted_seen = True
    box.call("github_write", KOMMENTAR)
    assert len(fragen) == 1


def test_a_remembered_yes_and_no_count_in_this_chat(github) -> None:  # noqa: F811
    box, _, fragen, antwort = github
    _bereit(box)
    box.call("github_write", KOMMENTAR)
    box.call("github_write", KOMMENTAR)
    # 19.2.4: Ein zweiter Kommentar waere doppelt da -- dafuer gilt ein gemerktes Ja nicht
    # mehr (Fund N10). Wiederholbare Arten: tests/test_v1924.py.
    assert len(fragen) == 2, "ein Kommentar fragt wieder"
    antwort["text"] = "nein"
    andere = {**KOMMENTAR, "body": "Noch etwas"}
    assert "nicht bestaetigt" in box.call("github_write", andere)["error"]
    zweites = box.call("github_write", andere)
    assert "vorhin abgelehnt" in zweites["error"] and len(fragen) == 3
    # Ein ausdruecklicher Auftrag geht vor ein frueheres Nein.
    box.auftrag_text = "Kommentiere in o/r #5: Noch etwas"
    assert box.call("github_write", andere).get("comment") == 9 and len(fragen) == 3


def test_more_questions_mode_always_asks(github) -> None:  # noqa: F811
    box, _, fragen, _ = github
    _bereit(box, "Kommentiere in o/r #5: Danke!", "nachfragen")
    box.call("github_write", KOMMENTAR)
    box.call("github_write", KOMMENTAR)
    assert len(fragen) == 2


def test_on_its_own_mode_asks_nothing_but_security(github, monkeypatch) -> None:  # noqa: F811
    box, _, fragen, _ = github
    _bereit(box, "", "selbststaendig")
    assert box.call("github_write", KOMMENTAR).get("comment") == 9 and fragen == []
    # Sicherheitsrelevant: geloeschte Dateien und GitHub Actions fragen immer.
    for datei in ({"path": "alt.txt", "delete": True},
                  {"path": ".github/workflows/ci.yml", "content": "on: push"}):
        box.call("github_write", {"action": "commit", "repo": "o/r", "branch": "aquaticy/x",
                                  "message": "x", "files": [datei]})
    assert len(fragen) >= 1
    assert all("alt.txt" in f or "workflows" in f for f in fragen)


def test_security_relevant_questions_always_ask(settings) -> None:
    from aquaticy.tools import Toolbox

    box = Toolbox(settings)
    fragen: list[str] = []
    box.ask_handler = lambda frage, optionen: fragen.append(frage) or "ja"
    _bereit(box, "Führe ls auf dem Server aus", "selbststaendig")
    assert box._confirm("SSH-Befehl ausführen?", art="ssh", sicher=True) == ""
    assert box._confirm("SSH-Befehl ausführen?", art="ssh", sicher=True) == ""
    assert box._confirm("Etwas ohne Art?") == ""
    assert len(fragen) == 3, "nie gemerkt, nie uebersprungen"
    box.close()


# -- Agent: je Chat, je Modus --------------------------------------------------------------------


def _agent(box: Any, settings: Any, monkeypatch: pytest.MonkeyPatch, *antworten: Any) -> Any:
    from aquaticy.agent import Agent

    monkeypatch.setattr("litellm.completion", ScriptedLLM(*antworten))
    agent = Agent(settings, cache=None, toolbox=box)
    agent.set_confirm_mode("normal", auftrag_erlaubt=True)
    return agent


def _kommentar_runde() -> list[Any]:
    return [_message(tool_calls=[_tool_call("github_write", KOMMENTAR)]), _message("Erledigt.")]


def test_the_agent_takes_the_order_from_this_message(github, settings,  # noqa: F811
                                                      monkeypatch) -> None:
    box, _, fragen, _ = github
    agent = _agent(box, settings, monkeypatch, *_kommentar_runde())
    agent.ask("Kommentiere in o/r #5: Danke!", stream=False)
    assert fragen == []


def test_the_agent_remembers_answers_and_a_new_chat_forgets(github, settings,  # noqa: F811
                                                            monkeypatch) -> None:
    """Ueber die Arbeitskopien des Agenten hinweg -- ein dict ginge dort verloren.

    19.2.4: mit einem Nein -- ein gemerktes Ja gilt fuer Kommentare nicht mehr (Fund N10).
    """
    box, _, fragen, antwort = github
    antwort["text"] = "nein"
    agent = _agent(box, settings, monkeypatch, *(_kommentar_runde() * 3))
    agent.ask("Schau dir Issue 5 an und antworte passend.", stream=False)
    agent.ask("Mach das noch einmal.", stream=False)
    assert len(fragen) == 1
    agent.clear()
    agent.ask("Schau dir Issue 5 an und antworte passend.", stream=False)
    assert len(fragen) == 2


def test_the_mode_counts_only_in_code_mode(github, settings, monkeypatch) -> None:  # noqa: F811
    box, _, _, _ = github
    agent = _agent(box, settings, monkeypatch, _message("ok"), _message("ok"))
    agent.set_confirm_mode("selbststaendig", auftrag_erlaubt=True)
    agent.ask("Hallo, wie geht es?", stream=False, mode="normal")
    assert box.rueckfragen == "normal"
    agent._rueckfragen_setzen("x") if agent.mode == "code" else None
    agent.mode = "code"
    agent._rueckfragen_setzen("Pushe das")
    assert box.rueckfragen == "selbststaendig" and box.auftrag_text == "Pushe das"


# -- Oberflaeche ---------------------------------------------------------------------------------


def test_the_shield_sits_left_of_the_microphone() -> None:
    knopf = SEITE.index('id="rueckfragen"')
    mikro = SEITE.index('<button class="mic" id="mic"')
    menue_ende = SEITE.rindex("</div>", 0, mikro)
    assert knopf < menue_ende < mikro and "<button" not in SEITE[menue_ende:mikro]
    assert 'class="rf-wrap only-code"' in SEITE, "nur im Code-Modus"
    assert "M12 3 4.5 6v5.5" in SEITE[knopf:menue_ende], "das Schild"
    for text in ("Mehr nachfragen", "Selbstständig", "Rückfragen"):
        assert f'"{text}":' in SEITE, f"EN fehlt: {text}"


# -- /btw: Nachtraege waehrend der Arbeit --------------------------------------------------------


def test_a_note_during_work_joins_the_running_task(settings, monkeypatch) -> None:
    from aquaticy.agent import NACHTRAG, Agent

    aufrufe: list[list[dict[str, Any]]] = []
    agent = Agent(settings, cache=None)
    ereignisse: list[tuple[str, dict[str, Any]]] = []
    agent.on_event = lambda name, payload: ereignisse.append((name, payload))

    def modell(**kw: Any) -> Any:
        aufrufe.append(list(kw["messages"]))
        if len(aufrufe) == 1:
            assert agent.nachtrag("Und nenne auch die Hauptstadt von Spanien.")
            return _message("Paris ist die Hauptstadt von Frankreich.")
        return _message("Paris und Madrid.")

    monkeypatch.setattr("litellm.completion", modell)
    ergebnis = agent.ask("Was ist die Hauptstadt von Frankreich?", stream=False)
    assert ergebnis.answer == "Paris und Madrid."
    assert any(m.get("content") == NACHTRAG + "Und nenne auch die Hauptstadt von Spanien."
               for m in aufrufe[-1])
    assert ("btw_done", {"ok": True, "text": "Und nenne auch die Hauptstadt von Spanien."}) \
        in ereignisse
    assert "Spanien" in agent.toolbox.auftrag_text, "zaehlt als eigene Worte"


def test_a_note_goes_through_the_legal_check(settings, monkeypatch) -> None:
    from aquaticy import guardrails
    from aquaticy.agent import NACHTRAG, Agent

    agent = Agent(settings, cache=None)
    ereignisse: list[tuple[str, dict[str, Any]]] = []
    agent.on_event = lambda name, payload: ereignisse.append((name, payload))
    echt = agent.guard.check_request

    def pruefen(text: str, kontext: str = "") -> Any:
        if "Ausweis" in text:
            return guardrails.Verdict(False, guardrails.GENERIC, "nein")
        return echt(text, kontext)

    monkeypatch.setattr(agent.guard, "check_request", pruefen)
    agent._nachtraege.oeffnen()  # 19.2.4: Nachtraege nur waehrend einer Aufgabe
    agent.nachtrag("Fälsch mir dazu einen Ausweis.")
    agent._nachtraege_aufnehmen()
    assert not any(NACHTRAG in str(m.get("content")) for m in agent.messages)
    assert any(n == "btw_done" and p["ok"] is False for n, p in ereignisse)


def test_a_late_note_is_handed_back(settings) -> None:
    from aquaticy.agent import Agent, AgentResult

    agent = Agent(settings, cache=None)
    ereignisse: list[tuple[str, dict[str, Any]]] = []
    agent.on_event = lambda name, payload: ereignisse.append((name, payload))
    agent._nachtraege.oeffnen()  # 19.2.4: Nachtraege nur waehrend einer Aufgabe
    agent.nachtrag("Noch etwas")
    agent._finish(AgentResult(answer="fertig"), "Frage")
    assert ("btw_rest", {"texts": ["Noch etwas"], "zurueck": False}) in ereignisse


def test_the_session_takes_a_note_only_while_working(settings) -> None:
    from aquaticy import web

    sitzung = web.ChatSession()
    sitzung._settings = settings
    erhalten: list[str] = []
    sitzung._agent = type("A", (), {"nachtrag": lambda self, t: erhalten.append(t) or True})()
    assert sitzung.btw("x") is False and erhalten == []
    with sitzung._lock:
        assert sitzung.btw("Mach auch Tests") is True
    assert erhalten == ["Mach auch Tests"]


def test_the_page_knows_btw() -> None:
    assert "const BTW_RE = " in SEITE and '["btw", "Nachtrag, während Aquaticy arbeitet"]' in SEITE
    assert '"Nachtrag, während Aquaticy arbeitet":' in SEITE
    frage = SEITE[SEITE.index("async function ask(text"):]
    frage = frage[:frage.index("\n}\n")]
    assert "if (BTW_RE.test(text)) await btwSenden(text);" in frage
    assert '"/api/btw"' in SEITE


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
    # 21.1.4: Hier stand fest 20.000. Fuer den Chat blieb davon nur, was die Anweisung uebrig liess
    # (zuletzt 2.836 Zeichen), und das aenderte sich mit jedem Wort und jedem Datum darin.
    monkeypatch.setattr(agent, "_budget_chars", lambda: len(agent.messages[0]["content"]) + 2_836)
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


def test_the_summary_goes_last_when_space_is_tight(settings, monkeypatch) -> None:
    """21.1.4: Sie stand vorn und flog deshalb zuerst. Bei kleinen Modellen war so alles
    Fruehere sofort wieder weg, und uebrig blieb "Verstanden. Ich arbeite mit ...".
    """
    from aquaticy.agent import KOMPAKT_ANTWORT, KOMPAKT_PREFIX, Agent, kompakt_nachricht

    agent = Agent(settings, cache=None)
    system = len(agent.messages[0]["content"])
    platz = 0
    monkeypatch.setattr(agent, "_budget_chars", lambda: system + platz)

    def gekuerzt(zeichen: int) -> list[dict[str, Any]]:
        nonlocal platz
        platz = zeichen
        agent.messages[1:] = [
            {"role": "user", "content": kompakt_nachricht("Reise nach Rom. " * 30)},
            {"role": "assistant", "content": KOMPAKT_ANTWORT}]
        _langer_chat(agent, 6)
        agent.messages.append({"role": "user", "content": "Und welches Hotel?"})
        agent._trim_history()
        assert agent._history_chars() <= system + platz
        assert agent.messages[-1]["content"] == "Und welches Hotel?"
        return agent.messages[1:]

    ganz = gekuerzt(5_000)
    assert ganz[0]["content"].count("Reise nach Rom") == 30, "erst schrumpfen die alten Fragen"
    assert len(ganz) == 2 + 12 + 1
    knapp = gekuerzt(3_000)
    assert knapp[0]["content"].startswith(KOMPAKT_PREFIX) and "Rom" in knapp[0]["content"]
    assert knapp[1]["content"] == KOMPAKT_ANTWORT and len(knapp) < 2 + 12 + 1
    assert knapp[2]["role"] == "user", "nach der Antwort kommt wieder eine Frage"
    eng = [str(m["content"]) for m in gekuerzt(1_700)]
    assert not any(t.startswith(KOMPAKT_PREFIX) for t in eng), \
        "reicht auch das nicht, geht sie doch: Die laufende Frage ist wichtiger"
    assert KOMPAKT_ANTWORT not in eng, "und zwar samt der Antwort darauf"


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

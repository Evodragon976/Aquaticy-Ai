"""21.3.4: "Extra High" -- der fruehere Pro-Modus ist eine Denktiefe und schaltet alles an.

Sie gilt im normalen und im Code-Modus. Die eigenen Schalter bleiben gespeichert, wie sie sind.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from aquaticy import smalltalk, starttexte, web
from aquaticy.agent import Agent
from aquaticy.cache import Cache
from aquaticy.uistate import AGENT_COUNTS, UIState, clean, defaults, wirksam
from tests.test_agent import _planner_llm, toolbox  # noqa: F401
from tests.test_end_to_end import _req, server  # noqa: F401
from tests.test_v9530 import _chat_raw, _konto
from tests.test_web import agent, client, session, web_settings  # noqa: F401

ALLES_AUS = {"structured": False, "recheck": False, "online": False, "sandbox": False,
             "denken": False, "visual_sources": False, "agents": 3, "fast": True}


# -- Was damit gilt ---------------------------------------------------------------------------


def test_everything_is_on_in_the_normal_mode() -> None:
    gilt = wirksam({**defaults(), **ALLES_AUS, "mode": "normal", "effort": "xhigh"})
    assert gilt["agents"] == 50 == AGENT_COUNTS[-1]
    for name in ("structured", "recheck", "online", "denken", "visual_sources"):
        assert gilt[name] is True, name
    assert gilt["fast"] is False, "schnell und gruendlich geht nicht zugleich"


def test_everything_is_on_in_the_code_mode() -> None:
    gilt = wirksam({**defaults(), **ALLES_AUS, "mode": "code", "effort": "xhigh"})
    assert gilt["mode"] == "code" and gilt["agents"] == 50
    for name in ("structured", "recheck", "online", "denken", "sandbox"):
        assert gilt[name] is True, name
    assert gilt["visual_sources"] is False, "Webcams gibt es beim Programmieren nicht"


def test_without_a_model_that_sees_there_are_no_webcams() -> None:
    gilt = wirksam({**defaults(), "effort": "xhigh"}, bilder=False)
    assert gilt["visual_sources"] is False and gilt["structured"] is True


@pytest.mark.parametrize("tiefe", ["low", "medium", "high"])
def test_other_depths_change_nothing(tiefe) -> None:
    stand = {**defaults(), **ALLES_AUS, "effort": tiefe}
    assert wirksam(stand) == stand


def test_the_own_switches_come_back(tmp_path: Path) -> None:
    zustand = UIState(tmp_path / "ui.db")
    zustand.write(ALLES_AUS)
    zustand.write({"effort": "xhigh"})
    assert wirksam(zustand.read())["structured"] is True
    zustand.write({"effort": "low"})
    danach = zustand.read()
    assert {name: danach[name] for name in ALLES_AUS} == ALLES_AUS
    assert wirksam(danach) == danach


def test_the_old_pro_mode_becomes_extra_high() -> None:
    assert (clean({"mode": "pro"})["mode"], clean({"mode": "pro"})["effort"]) == (
        "normal", "xhigh")
    # Ein alter Tab schickt beides mit. Der Pro-Modus war dort gemeint.
    neu = clean({"mode": "pro", "effort": "medium"})
    assert (neu["mode"], neu["effort"]) == ("normal", "xhigh")


# -- Der Weg durch den Server -----------------------------------------------------------------


def _sag(client: Any, agent: Any, **werte: Any) -> Any:  # noqa: F811
    status, _ = client("POST", "/api/chat", {"message": "Was taugt der Markt?", **werte})
    assert status == 200
    return agent


@pytest.mark.parametrize(("modus", "vm"), [("normal", False), ("code", True)])
def test_the_agent_gets_everything(client, session, agent, modus, vm) -> None:  # noqa: F811
    UIState(session.settings().db_path).write(ALLES_AUS)
    _sag(client, agent, mode=modus, effort="xhigh")
    assert (agent.mode, agent.effort) == (modus, "xhigh")
    assert agent.structured is agent.recheck is agent.online is True
    assert bool(agent.sandbox) is vm and agent.seen_agent_limit == 50
    gemerkt = UIState(session.settings().db_path).read()
    assert gemerkt["structured"] is gemerkt["sandbox"] is False, "gespeichert bleibt das Eigene"
    assert gemerkt["fast"] is True and gemerkt["agents"] == 3


def test_afterwards_the_own_switches_count_again(client, session, agent) -> None:  # noqa: F811
    UIState(session.settings().db_path).write({**ALLES_AUS, "fast": False})
    _sag(client, agent, effort="xhigh")
    _sag(client, agent, effort="high")
    assert (agent.effort, agent.structured, agent.recheck) == ("high", False, False)
    assert agent.seen_agent_limit == 3


def test_the_header_names_it(client, session) -> None:  # noqa: F811
    UIState(session.settings().db_path).write({**ALLES_AUS, "effort": "xhigh"})
    kopf = json.loads(client("GET", "/api/header")[1])
    assert "Denktiefe Extra High" in kopf["status"] and "4 Prüfer" in kopf["status"]
    assert "Pro" not in kopf["status"].replace("Prüfer", "")


def test_it_loses_only_the_vm_without_ultra(server: tuple[int, Path]) -> None:  # noqa: F811
    """Ein Sicherheitsthema ohne Ultra: Die virtual machine hat nur "Extra High" angemacht.

    Dann laeuft die Frage im Code-Modus weiter, nur ohne sie. Vorher sprang der Chat in den
    normalen Modus, obwohl niemand die virtual machine eingeschaltet hatte.
    """
    port, _ = server
    cookie = _konto(port)
    _req(port, "POST", "/api/prefs", {"mode": "code", "sandbox": False, "effort": "xhigh"}, cookie)
    status, ereignisse = _chat_raw(port, cookie, "Erkläre mir Metasploit für einen Pentest")
    assert status == 200 and not any(e.get("type") == "mode_switch" for e in ereignisse)
    prefs = json.loads(_req(port, "GET", "/api/prefs", cookie=cookie)[2])
    assert (prefs["mode"], prefs["sandbox"]) == ("code", False)


def test_an_own_vm_switch_still_leads_to_the_normal_mode(
        server: tuple[int, Path]) -> None:  # noqa: F811
    port, _ = server
    cookie = _konto(port)
    _req(port, "POST", "/api/prefs", {"mode": "code", "sandbox": True, "effort": "xhigh"}, cookie)
    _, ereignisse = _chat_raw(port, cookie, "Erkläre mir Metasploit für einen Pentest")
    assert any(e.get("type") == "mode_switch" for e in ereignisse)


def test_secure_pro_stays_on_its_own(client, session, monkeypatch) -> None:  # noqa: F811
    """Dort entscheidet Secure Pro selbst, was an ist -- auch bei "Extra High"."""
    Cache(session.settings().db_path).mark_secure_chat(session.chat_id())
    UIState(session.settings().db_path).write({"effort": "xhigh"})
    gesehen: list[dict[str, Any]] = []
    monkeypatch.setattr(session, "current", lambda: session, raising=False)
    monkeypatch.setattr(web, "host_feature_owner", lambda _: True)
    monkeypatch.setattr(session, "ask", lambda *a, **k: gesehen.append(k))
    assert client("POST", "/api/chat", {"message": "Wer ist im Netz?", "media": "bild"})[0] == 200
    (gilt,) = gesehen
    assert gilt["structured"] is gilt["recheck"] is gilt["sandbox"] is False
    assert gilt["agents"] == 1 and not gilt.get("medien_art")


# -- Im Agenten -------------------------------------------------------------------------------


@pytest.mark.parametrize(("modus", "tiefe", "pro"), [
    ("normal", "xhigh", True), ("normal", "high", False), ("code", "xhigh", True),
    ("pro", "medium", True), ("code", "medium", False)])
def test_who_gets_the_full_team(settings, modus, tiefe, pro) -> None:
    einer = Agent(settings, cache=None)
    try:
        einer.mode, einer.effort, einer.fast = modus, tiefe, True
        assert einer.pro_mode is pro
        if pro:
            assert einer.fast_on is False
    finally:
        einer.close()


def test_secure_pro_never_gets_the_full_team(settings) -> None:
    """Die gespeicherte Denktiefe gilt weiter, aber nicht das grosse Aufgebot."""
    einer = Agent(settings, cache=None)
    try:
        einer.secure_pro, einer.mode, einer.effort = True, "normal", "xhigh"
        assert einer.pro_mode is False and einer._starkes_modell is False
        assert einer.agent_limit <= 12 and einer.checkers_on is False
    finally:
        einer.close()


@pytest.mark.parametrize("modus", ["normal", "code"])
def test_a_real_turn_without_podman_or_docker(settings, toolbox, monkeypatch,  # noqa: F811
                                              modus) -> None:
    """Extra High verlangt die virtual machine auch von Leuten, die sie nie eingeschaltet haben.

    Kann sie hier nicht starten, antwortet Aquaticy trotzdem -- mit Agenten, nur ohne sie.
    """
    settings.subagents_auto = True
    llm = _planner_llm(monkeypatch, ["Teil A", "Teil B"], *["Endantwort"] * 6)
    monkeypatch.setattr(Agent, "_vm_can_start", lambda self: False)
    grenzen: list[int] = []

    def laufen(self: Agent, tasks: list[Any]) -> list[dict[str, str]]:
        grenzen.append(self.agent_limit)
        return [{"task": getattr(t, "text", t), "summary": "ok"} for t in tasks]

    monkeypatch.setattr(Agent, "_run_subagents", laufen)
    einer = Agent(settings, cache=None, toolbox=toolbox)
    einer._agent_limit_override = 50
    fehler: list[Any] = []
    einer.on_event = lambda name, daten: name == "error" and fehler.append(daten)
    try:
        ergebnis = einer.ask("Zusammengesetzte Frage", stream=False, mode=modus, effort="xhigh",
                             structured=True, recheck=True, online=True, sandbox=True)
    finally:
        einer.close()
    assert ergebnis.answer == "Endantwort" and not ergebnis.error and not fehler
    assert einer.pro_mode and grenzen and min(grenzen) > 12
    werkzeuge = {w["function"]["name"] for c in llm.calls for w in c.get("tools") or []}
    assert werkzeuge and not {n for n in werkzeuge if n.startswith(("vm_", "desktop_"))}


# -- Begruessung und Vorschlaege ---------------------------------------------------------------


@pytest.mark.parametrize("art", ["bild", "video", "audio"])
def test_every_entry_has_greetings_and_suggestions(art) -> None:
    assert len(starttexte.SUGGESTIONS[art]) >= 12 and len(starttexte.GREETINGS[art]) >= 3
    assert len(set(starttexte.SUGGESTIONS[art])) == len(starttexte.SUGGESTIONS[art])
    for satz in starttexte.SUGGESTIONS[art]:
        assert len(satz) <= 80 and not satz.startswith("/"), satz


def test_the_suggestions_are_harmless_and_work() -> None:
    """Ein Klick darauf fuehrt zu einem Werk, nie zur Sperre oder zu Smalltalk."""
    from aquaticy.bilder_chat import bestellung, gesperrt

    for art in ("bild", "video", "audio"):
        for satz in starttexte.SUGGESTIONS[art]:
            wunsch = bestellung(satz, art)
            assert wunsch is not None and wunsch.art == art, satz
            assert not gesperrt(satz), satz


def test_the_capabilities_name_the_new_way() -> None:
    quelle = Path(smalltalk.__file__).read_text(encoding="utf-8")
    assert "/bild" not in quelle and "Pro-Modus" not in quelle

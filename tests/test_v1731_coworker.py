"""17.3.1 (Aquaticy-Ai): Coworker ein- und ausschalten und loeschen -- oben auf der Karte, und
beides haelt auch einen Schritt an, der gerade laeuft."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from aquaticy import coworker as cwm
from aquaticy import web
from tests.test_coworker import _neu, store  # noqa: F401
from tests.test_web import client, session, web_settings  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


class _Agent:
    def __init__(self) -> None:
        self.abgebrochen = 0

    def cancel(self) -> None:
        self.abgebrochen += 1


def test_the_scheduler_stops_exactly_that_coworker(settings) -> None:
    takt = cwm.Scheduler(lambda: settings, plan=lambda: "pro")
    assert takt.cancel_coworker(5) is False, "es laeuft niemand"
    stopp, agent = threading.Event(), _Agent()
    takt._laeuft, takt._agent = (5, stopp), agent
    assert takt.cancel_coworker(6) is False and not stopp.is_set(), "ein anderer laeuft"
    assert takt.cancel_coworker(5) is True
    assert stopp.is_set() and agent.abgebrochen == 1


def test_a_running_step_learns_that_it_was_stopped(
    monkeypatch, settings, store  # noqa: F811
) -> None:
    """Vorher bekam der Schritt nur den Stopp des ganzen Takts mit -- Pausieren lief zu Ende."""
    kollege = _neu(store)
    takt = cwm.Scheduler(lambda: settings, plan=lambda: "pro")
    gesehen: list[bool] = []

    def schritt(cw, s, plan, *, cancelled, **kw) -> str:
        bis = time.monotonic() + 3
        while not cancelled() and time.monotonic() < bis:
            time.sleep(0.02)
        gesehen.append(cancelled())
        return "angehalten"

    monkeypatch.setattr(cwm, "run_session", schritt)
    lauf = threading.Thread(target=takt.tick)
    lauf.start()
    bis = time.monotonic() + 3
    while takt._laeuft is None and time.monotonic() < bis:
        time.sleep(0.01)
    assert takt.cancel_coworker(kollege.id) is True
    lauf.join(5)
    assert gesehen == [True] and takt._laeuft is None


@pytest.mark.parametrize("aktion", ["pause", "delete"])
def test_pausing_and_deleting_stop_the_running_step(
    client, session, monkeypatch, aktion: str  # noqa: F811
) -> None:
    angehalten: list[int] = []

    class Takt:
        def cancel_coworker(self, nummer: int) -> bool:
            angehalten.append(nummer)
            return True

        def wake(self) -> None:
            pass

    monkeypatch.setattr(web, "_coworker_scheduler", lambda sitzung: Takt())
    monkeypatch.setattr(type(session), "plan", property(lambda self: "pro"))
    settings = session.settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    kollege = cwm.CoworkerStore(settings.db_path).add("Ava", "Fasse meine Mails zusammen.",
                                                      plan="pro")
    status, roh = client("POST", "/api/coworkers", {"action": aktion, "id": kollege.id})
    daten = json.loads(roh)
    assert status == 200 and daten["ok"] is True, daten
    assert angehalten == [kollege.id]
    if aktion == "pause":
        assert "hört mitten im Schritt auf" in daten["message"]
        assert cwm.CoworkerStore(settings.db_path).get(kollege.id).enabled is False
    else:
        assert cwm.CoworkerStore(settings.db_path).get(kollege.id) is None


def _karte() -> str:
    return SEITE[SEITE.index("function coworkerKarte(cw, d){"):SEITE.index(
        "function coworkerZeigen(")]


def test_the_switch_and_delete_sit_at_the_top_of_the_card() -> None:
    karte = _karte()
    kopf = karte[:karte.index('karte.append(kopf, cwElement("div", "cw-aufgabe", cw.goal));')]
    assert 'an.setAttribute("role", "switch");' in kopf and "an.checked = !!cw.enabled;" in kopf
    assert 'action: an.checked ? "resume" : "pause"' in kopf
    assert 'cwKnopf("Löschen", "danger cw-loeschen", (b) => coworkerLoeschen(cw, b))' in kopf
    assert "kopf.appendChild(steuer);" in kopf
    unten = karte[karte.index('const knoepfe = cwElement("div", "cw-knoepfe");'):]
    unten = unten[:unten.index("karte.appendChild(knoepfe);")]
    assert "Pausieren" not in unten and "Löschen" not in unten, "nicht doppelt unten"
    assert '(cw.enabled ? "" : " aus")' in karte
    assert ".cw-karte.aus .cw-aufgabe" in SEITE


def test_deleting_still_asks_first() -> None:
    teil = SEITE[SEITE.index("function coworkerLoeschen(cw, knopf){"):]
    teil = teil[:teil.index("\n}\n")]
    assert "frage(`${cw.name} löschen?`" in teil
    assert 'ja ? coworkerTun({ action: "delete", id: cw.id }, knopf) : null' in teil


def test_the_list_keeps_updating_after_a_switch_click() -> None:
    zeigen = SEITE[SEITE.index("function coworkerZeigen("):]
    zeigen = zeigen[:zeigen.index("const stand = JSON.stringify")]
    assert '&& fokus.type !== "checkbox") return;' in zeigen

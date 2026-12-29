"""20.4.1: Was die Seite tut, wenn der Server einen Fehler schickt oder ein Chat weg ist.

Vorher galt auch eine Fehlermeldung als Daten: Die Chatliste war leer, der Speicher stand als „aus“
da. Und ein geloeschter Chat, dessen Antwort noch niemand gesehen hatte, oeffnete sich eine Woche
lang bei jedem Laden -- als leere Seite.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from aquaticy import web
from aquaticy.cache import Cache
from aquaticy.uistate import UNTERBROCHEN_NACH, OffeneAntworten
from tests.seite import browser, gesendet, seite
from tests.test_web import client, session, web_settings  # noqa: F401

FEHLER = {"error": "Da ist etwas schiefgelaufen."}
A, B = "1700000000-aaaaaaaa", "1700000001-bbbbbbbb"
UNTERBROCHEN = "Diese Anfrage wurde unterbrochen, während du weg warst. Frag gern noch einmal."


@pytest.fixture(scope="module")
def offen() -> Iterator[Any]:
    with browser() as chromium:
        yield chromium


def _text(pg: Any, auswahl: str) -> str:
    return " ".join(str(pg.evaluate("(s) => $(s).textContent", auswahl)).split())


# -- Ein Fehler ist keine Antwort -----------------------------------------------------------------

@pytest.mark.parametrize("status", [400, 500, 503])
def test_an_error_does_not_empty_the_chat_list(offen: Any, status: int) -> None:
    """Danach ging die naechste Nachricht ohne Kennung hinaus: Der Server nahm den Chat, der bei
    ihm gerade gewaehlt war -- mit zwei offenen Fenstern der falsche."""
    with seite(offen) as pg:
        pg.tabelle["/api/chats"] = (status, FEHLER)
        pg.evaluate("loadRecents()")  # wartet auf die Antwort, nach 503 auch auf zwei neue Versuche
        assert pg.locator(".recent").count() == 2
        assert pg.evaluate("currentChat") == "c1"
        pg.evaluate("errorBox.classList.remove('open')")
        pg.fill("#input", "Und weiter?")
        with pg.expect_request("**/api/chat") as anfrage:
            pg.press("#input", "Enter")
        assert anfrage.value.headers.get("x-aquaticy-chat") == "c1"


def test_after_a_logout_the_list_is_empty(offen: Any) -> None:
    """Woanders abgemeldet: Die Namen der Chats bleiben nicht stehen."""
    with seite(offen) as pg:
        pg.tabelle["/api/chats"] = (401, {"error": "Melde dich an."})
        pg.evaluate("loadRecents()")
        assert pg.locator(".recent").count() == 0


def test_an_error_does_not_ask_for_consent_again(offen: Any) -> None:
    with seite(offen, {"/api/auth/status": (500, FEHLER)}, tuer="#login-card") as pg:
        assert not pg.is_visible("#consent-card")
        assert "nicht erreichbar" in _text(pg, "#auth-error")


def test_an_error_does_not_say_memory_is_off(offen: Any) -> None:
    """Da stand: „Der Speicher ist aus … und es steht auch nichts drin.“ Beides war falsch."""
    with seite(offen) as pg:
        pg.tabelle["/api/memory"] = (500, FEHLER)
        pg.evaluate("loadMemory()")
        assert _text(pg, "#merkliste") == "Der Speicher ließ sich nicht laden."
        # Gegenprobe: Ist er wirklich aus, steht das da.
        pg.tabelle["/api/memory"] = {"enabled": False}
        pg.evaluate("loadMemory()")
        assert "Der Speicher ist aus." in _text(pg, "#merkliste")


def test_an_error_keeps_the_name_of_the_model(offen: Any) -> None:
    with seite(offen) as pg:
        pg.wait_for_function("() => $('#model-name').textContent === 'Modell Y'")
        pg.tabelle["/api/header"] = (500, FEHLER)
        pg.evaluate("kopfNeuZeichnen()")
        pg.wait_for_timeout(500)  # der Name wechselt mit einer kleinen Bewegung
        assert _text(pg, "#model-name") == "Modell Y" and pg.evaluate("currentModel") == "x/y"


MODELLE = {"agent_model": "a/b", "agent_models": [{"id": "a/b", "label": "A"},
                                                  {"id": "c/d", "label": "C"}],
           "picker": {"heading": "Modell wählen", "models": [{"id": "x/y", "label": "Y"}]}}


def test_the_model_list_says_that_it_is_missing(offen: Any) -> None:
    """„Kein Modell gefunden.“ klang, als waeren die Modelle weg."""
    with seite(offen, {"/api/models": (500, FEHLER)}) as pg:
        satz = "Die Modelle ließen sich nicht laden. Versuch es gleich noch einmal."
        pg.evaluate("openPicker()")
        assert satz in _text(pg, "#picker-models .picker-foot")
        pg.wait_for_function("(satz) => $('#picker-agent-note').textContent === satz", arg=satz)


def test_a_refused_model_for_the_agents_says_why(offen: Any) -> None:
    """Die Auswahl sprang zurueck, und die Meldung war im selben Moment wieder weg."""
    with seite(offen, {"/api/models": MODELLE}) as pg:
        pg.evaluate("openPicker()")
        pg.wait_for_function("() => $('#picker-agent-model').value === 'a/b'")
        pg.tabelle["/api/config"] = (400, {"ok": False, "error": "Dieses Modell gibt es nicht."})
        pg.evaluate("""() => { const wahl = $('#picker-agent-model');
          wahl.value = 'c/d'; wahl.dispatchEvent(new Event('change')); }""")
        pg.wait_for_function("() => $('#picker-agent-model').value === 'a/b'")
        assert _text(pg, "#picker-agent-note") == "Dieses Modell gibt es nicht."
        # Beim naechsten Oeffnen ist sie weg.
        pg.evaluate("agentWahlLaden()")
        assert _text(pg, "#picker-agent-note") == ""


# -- Chats, die es nicht mehr gibt ----------------------------------------------------------------

def _antwort_wartet(settings: Any, lauf: str, chat: str, vor: float = 5.0,
                    fertig: bool = True) -> OffeneAntworten:
    import time

    marken = OffeneAntworten(settings.db_path)
    marken.begin(lauf, chat, jetzt=time.time() - vor)
    if fertig:
        marken.finish(lauf, chat)
    return marken


def _stand(client: Any) -> dict[str, Any]:  # noqa: F811
    return dict(json.loads(client("GET", "/api/runstate?offen=1")[1]))


def test_a_deleted_chat_does_not_come_back(client: Any,  # noqa: F811
                                           session: web.ChatSession) -> None:  # noqa: F811
    settings = session.settings()
    cache = Cache(settings.db_path, settings.cache_ttl_hours)
    for chat in (A, B):
        cache.add_history(chat, "Frage", "Antwort", {})
    _antwort_wartet(settings, "ab1", A)
    assert _stand(client)["chat"] == A
    assert client("POST", "/api/chat-edit", {"session_id": A, "action": "delete"})[0] == 200
    assert _stand(client)["resume"] is False
    with sqlite3.connect(settings.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM offene_antworten").fetchone() == (0,)


def test_an_old_mark_of_a_deleted_chat_goes_away(client: Any,  # noqa: F811
                                                 session: web.ChatSession) -> None:  # noqa: F811
    """Vor diesem Update geloescht: Die Marke liegt noch da. Die aeltere, echte Antwort zaehlt."""
    settings = session.settings()
    Cache(settings.db_path, settings.cache_ttl_hours).add_history(B, "Frage", "Antwort", {})
    _antwort_wartet(settings, "ab2", B, vor=60)
    marken = _antwort_wartet(settings, "ab1", A)
    assert _stand(client)["chat"] == B, "die geloeschte wird uebersprungen"
    assert marken.pending(chat=A) is None, "und vergessen"
    assert marken.pending(chat=B) is not None


def test_deleting_works_before_the_first_answer(tmp_path: Path) -> None:
    """Die Tabelle der Marken gibt es erst nach dem ersten Lauf."""
    cache = Cache(tmp_path / "a.sqlite3", 1)
    cache.add_history(A, "Frage", "Antwort", {})
    assert cache.delete_chat(A) == 1 and cache.chat_history(A) == []


def test_an_interrupted_first_question_has_no_chat(client: Any,  # noqa: F811
                                                   session: web.ChatSession) -> None:  # noqa: F811
    """Zum Beispiel, wenn der Server dabei neu startete: Der Chat hat noch keinen Verlauf."""
    settings = session.settings()
    _antwort_wartet(settings, "ab3", A, vor=UNTERBROCHEN_NACH + 60, fertig=False)
    stand = _stand(client)
    assert (stand["interrupted"], stand["chat"], stand["id"]) == (True, "", "ab3")
    assert client("POST", "/api/runstate", {"seen": "ab3"})[0] == 200
    assert _stand(client)["resume"] is False


def test_a_missing_chat_is_an_error(client: Any,  # noqa: F811
                                    session: web.ChatSession) -> None:  # noqa: F811
    status, roh = client("POST", "/api/open", {"session_id": A})
    assert status == 400 and json.loads(roh)["error"] == "Diesen Chat gibt es nicht mehr."
    # Der eigene, noch leere Chat ist kein Fehler.
    eigen = session.chat_id()
    status, roh = client("POST", "/api/open", {"session_id": eigen})
    assert status == 200 and json.loads(roh)["ok"] is True


def test_the_page_stays_when_a_chat_is_gone(offen: Any) -> None:
    """In einem anderen Fenster geloescht: Die Seite wurde ohne ein Wort leer."""
    with seite(offen, {"/api/open": (400, {"error": "Diesen Chat gibt es nicht mehr."})}) as pg:
        pg.tabelle["/api/chats"] = {"current": "c1", "chats": [
            {"session_id": "c1", "title": "Erster Chat", "turns": 2, "touched": 3, "kind": "chat",
             "mode": "normal", "group": "Heute"}]}
        pg.click(".recent >> nth=1")
        pg.wait_for_function("() => document.querySelectorAll('.recent').length === 1")
        assert _text(pg, "#toast") == "Diesen Chat gibt es nicht mehr."
        assert pg.evaluate("currentChat") == "c1"
        assert pg.evaluate("document.body.classList.contains('start')")


def test_the_page_tells_about_an_interrupted_question(offen: Any) -> None:
    """Vorher blieb die Seite leer: kein Gruss, kein Wort, bei jedem Laden."""
    wartet = {"running": False, "resume": True, "stored": True, "id": "ab3", "chat": "",
              "interrupted": True, "question": ""}
    with seite(offen, {"/api/runstate": lambda anfrage: wartet if "offen=1" in anfrage.url
                       else {"resume": False}}) as pg:
        pg.wait_for_function("(satz) => $('#toast').textContent === satz", arg=UNTERBROCHEN)
        assert pg.evaluate("document.body.classList.contains('start')")
        assert gesendet(pg, "/api/open") == []
        for _ in range(100):  # gleich danach meldet die Seite: gesehen
            if {"seen": "ab3"} in gesendet(pg, "/api/runstate"):
                break
            pg.wait_for_timeout(50)
        assert {"seen": "ab3"} in gesendet(pg, "/api/runstate")


# -- Die Antwort bleibt stehen --------------------------------------------------------------------

def test_the_page_does_not_jump_to_another_chat(offen: Any) -> None:
    """Neu geladen, waehrend Chat 1 noch schreibt. In Chat 2 wartet auch eine Antwort: Kaum war
    die erste fertig, stand die zweite da."""
    gesehen: list[Any] = []

    def stand(anfrage: Any) -> dict[str, Any]:
        if anfrage.method == "POST":
            gesehen.append(anfrage.post_data_json)
            return {"ok": True}
        if "offen=1" in anfrage.url:
            return {"running": False, "resume": True, "stored": True, "id": "ab2", "chat": "c2",
                    "interrupted": False, "question": ""}
        return {"resume": False} if gesehen else {
            "running": True, "resume": True, "id": "ab1", "chat": "c1", "question": "Frage 1"}

    strom = "".join(f"data: {json.dumps(ereignis)}\n\n" for ereignis in (
        {"type": "chat", "session_id": "c1"}, {"type": "chunk", "text": "Antwort 1"},
        {"type": "done"}))
    with seite(offen, {"/api/open": {"ok": True, "kind": "chat", "mode": "normal", "turns": [
            {"question": "Frage 2", "answer": "Antwort 2"}]}}) as pg:
        pg.route("**/api/run?**", lambda route: route.fulfill(
            status=200, content_type="text/event-stream", headers={"X-Aquaticy-Run": "ab1"},
            body=strom))
        pg.tabelle["/api/runstate"] = stand
        pg.reload()
        pg.wait_for_function("() => $('#toast').textContent.includes('in deiner Chatliste')")
        assert "Antwort 1" in _text(pg, "#thread") and "Antwort 2" not in _text(pg, "#thread")
        assert gesehen == [{"seen": "ab1"}], "die zweite bleibt fuer das naechste Mal vorgemerkt"
        # Gegenprobe: Steht noch nichts da, oeffnet die Seite den wartenden Chat wie bisher.
        pg.reload()
        pg.wait_for_function("() => $('#thread').textContent.includes('Antwort 2')")

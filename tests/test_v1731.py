"""17.3.1: Die Antwort steht da, auch wenn das Fenster zu war -- Tage spaeter, nach einem
Neustart oder auf einer anderen Vercel-Instanz."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from pathlib import Path

from aquaticy import web
from aquaticy.cache import Cache
from aquaticy.uistate import OFFEN_TAGE, UNTERBROCHEN_NACH, OffeneAntworten
from tests.test_web import FakeAgent, client, session, sse_events, web_settings  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


# -- Die Marke im Profil ------------------------------------------------------------------------

def test_a_finished_answer_stays_until_it_was_seen(tmp_path: Path) -> None:
    offen = OffeneAntworten(tmp_path / "a.sqlite3")
    offen.begin("ab12", "chat-1", jetzt=1000.0)
    assert offen.pending(jetzt=1010.0) is None, "noch nicht fertig und noch jung"
    offen.finish("ab12", "chat-1", jetzt=1020.0)
    stand = offen.pending(jetzt=1030.0)
    assert stand == {"running": False, "resume": True, "stored": True, "id": "ab12",
                     "chat": "chat-1", "interrupted": False, "question": ""}
    assert offen.pending(jetzt=1020.0 + 86400) is not None, "auch einen Tag spaeter"
    assert offen.seen("ab12") is True
    assert offen.pending(jetzt=1040.0) is None
    assert offen.seen("ab12") is False


def test_only_ids_and_times_are_stored(tmp_path: Path) -> None:
    offen = OffeneAntworten(tmp_path / "a.sqlite3")
    offen.begin("ab12", "chat-1")
    with sqlite3.connect(tmp_path / "a.sqlite3") as conn:
        spalten = [z[1] for z in conn.execute("PRAGMA table_info(offene_antworten)")]
    assert spalten == ["run", "chat", "started", "finished"], "keine Frage, keine Antwort"


def test_a_new_chat_gets_its_id_at_the_end(tmp_path: Path) -> None:
    offen = OffeneAntworten(tmp_path / "a.sqlite3")
    offen.begin("ab12", "", jetzt=1000.0)
    assert offen.pending(jetzt=1000.0 + UNTERBROCHEN_NACH + 1) is None, "ohne Chat nichts"
    offen.finish("ab12", "chat-neu", jetzt=1001.0)
    assert offen.pending(jetzt=1002.0)["chat"] == "chat-neu"


def test_a_run_without_end_counts_as_interrupted_only_later(tmp_path: Path) -> None:
    offen = OffeneAntworten(tmp_path / "a.sqlite3")
    offen.begin("ab12", "chat-1", jetzt=1000.0)
    assert offen.pending(jetzt=1000.0 + 300) is None, "Vercel-Grenze: kann noch laufen"
    spaet = 1000.0 + UNTERBROCHEN_NACH + 1
    assert offen.pending(lebt=lambda run: True, jetzt=spaet) is None, "laeuft ja noch"
    stand = offen.pending(lebt=lambda run: False, jetzt=spaet)
    assert stand is not None and stand["interrupted"] is True


def test_old_marks_disappear_after_a_week(tmp_path: Path) -> None:
    offen = OffeneAntworten(tmp_path / "a.sqlite3")
    offen.begin("ab12", "chat-1", jetzt=1000.0)
    offen.finish("ab12", "chat-1", jetzt=1001.0)
    assert offen.pending(jetzt=1000.0 + OFFEN_TAGE * 86400 + 1) is None


def test_the_newest_answer_comes_first_and_several_chats_are_kept(tmp_path: Path) -> None:
    offen = OffeneAntworten(tmp_path / "a.sqlite3")
    for nummer, chat in enumerate(("chat-a", "chat-b")):
        offen.begin(f"a{nummer}", chat, jetzt=1000.0 + nummer)
        offen.finish(f"a{nummer}", chat, jetzt=1010.0 + nummer)
    assert offen.pending(jetzt=1020.0)["chat"] == "chat-b"
    offen.seen("a1")
    assert offen.pending(jetzt=1020.0)["chat"] == "chat-a", "die aeltere geht nicht verloren"


def test_a_deleted_profile_is_not_recreated(tmp_path: Path) -> None:
    """Ein Gast wird geloescht, waehrend sein Lauf noch rechnet -- das Ende legt nichts neu an."""
    ordner = tmp_path / "gast"
    with contextlib.suppress(sqlite3.Error):
        OffeneAntworten(ordner / "a.sqlite3", anlegen=False).finish("ab12", "chat-1")
    assert not ordner.exists()


# -- Ueber den Server ---------------------------------------------------------------------------

def _frage(client, session: web.ChatSession):  # noqa: F811
    agent = FakeAgent([("answer_chunk", {"text": "Fertig."}),
                       ("done", {"tool_calls": 0, "hit_limit": False})])
    agent.session_id = "chat-17"  # wie beim echten Agenten
    session._agent = agent
    status, body = client("POST", "/api/chat", {"message": "Wie spät ist es?"})
    assert status == 200
    # Der echte Agent legt die Antwort in den Verlauf. Ohne Verlauf gibt es nichts zu oeffnen.
    Cache(session.settings().db_path, 1).add_history("chat-17", "Wie spät ist es?", "Fertig.", {})
    return sse_events(body)


def test_the_stream_names_its_run_and_the_mark_is_kept(
    client, session: web.ChatSession  # noqa: F811
) -> None:
    ereignisse = _frage(client, session)
    assert [e["type"] for e in ereignisse][-1] == "done"
    kennung = session.runs.latest().id if session.runs.latest() else web.RUNS.latest().id
    offen = OffeneAntworten(session.settings().db_path)
    stand = offen.pending()
    assert stand is not None and stand["id"] == kennung and stand["chat"] == "chat-17"
    # Der Lauf ist zu Ende gesehen, aber nicht bestaetigt: die Startabfrage nennt die Antwort.
    _, daten = client("GET", "/api/runstate?offen=1")
    assert json.loads(daten)["stored"] is True


def test_after_a_restart_the_answer_is_offered_again(
    client, session: web.ChatSession, monkeypatch  # noqa: F811
) -> None:
    """Neustart (oder andere Vercel-Instanz): nichts mehr im Arbeitsspeicher."""
    _frage(client, session)
    monkeypatch.setattr(web, "current_runs", lambda: web.RunBook())
    daten = json.loads(client("GET", "/api/runstate?offen=1")[1])
    assert daten["resume"] is True and daten["stored"] is True
    assert daten["chat"] and daten["interrupted"] is False


def test_the_browser_confirms_what_it_showed(
        client, session: web.ChatSession) -> None:  # noqa: F811
    _frage(client, session)
    kennung = OffeneAntworten(session.settings().db_path).pending()["id"]
    status, daten = client("POST", "/api/runstate", {"seen": kennung})
    assert status == 200 and json.loads(daten)["ok"] is True
    assert json.loads(client("GET", "/api/runstate?offen=1")[1])["resume"] is False
    for falsch in ("", "../x", "x" * 80, None, 5):
        assert client("POST", "/api/runstate", {"seen": falsch})[0] == 400


def test_the_run_id_travels_in_a_header() -> None:
    quelle = (ROOT / "aquaticy" / "web.py").read_text(encoding="utf-8")
    assert 'self.send_header("X-Aquaticy-Run", lauf.id)' in quelle


# -- Oberflaeche -------------------------------------------------------------------------------

def test_the_page_confirms_a_shown_answer() -> None:
    verfolge = SEITE[SEITE.index("async function verfolge("):SEITE.index("function thought(")]
    assert 'res.headers?.get?.("X-Aquaticy-Run")' in verfolge
    fertig = verfolge.index('if (!completed) throw new TypeError("Verbindung abgebrochen");')
    assert verfolge.index("await antwortGesehen(laufId);") > fertig
    assert "async function antwortGesehen(laufId){" in SEITE


def test_coming_back_opens_the_finished_chat() -> None:
    laden = SEITE[SEITE.index("async function gespeicherteAntwort(){"):]
    laden = laden[:laden.index("\n}\n")]
    assert 'api("/api/runstate?offen=1")' in laden
    assert "await openChat(stand.chat, { force: true });" in laden
    assert "  await wiederAufnehmen();\n  await gespeicherteAntwort();" in SEITE
    teil = SEITE[SEITE.index("async function wiederAufnehmen(){"):]
    teil = teil[:teil.index("\n}\n")]
    gespeichert = teil[teil.index("if (stand.stored){"):]
    assert "if (stand.chat !== currentChat) return;" in gespeichert[:400]
    assert "während du weg warst" in gespeichert[:900]
    assert "antwortGesehen(stand.id)" in gespeichert[:900]
    assert teil.count("antwortGesehen(stand.id)") == 2, "auch der stille Zweig bestaetigt"
    assert "|| stand.stored" in SEITE, "wiederAnhaengen haengt sich nicht an Vergangenes"


def test_there_are_no_guests_any_more() -> None:
    """18.0.0: In Aquaticy-Ai gibt es keine Gaeste mehr -- die Zusage fuer Gaeste (alles nur
    in diesem Tab) faellt mit dem Gastzugang weg. Aquaticy-Server behaelt sie."""
    assert "Ohne Konto gilt alles nur in diesem Tab." not in SEITE
    assert 'id="gast-los"' not in SEITE


def test_another_chat_does_not_see_the_stored_run(
    client, session: web.ChatSession  # noqa: F811
) -> None:
    """Wie test_v966: Wer einen anderen Chat zeigt, sieht den Lauf des vorigen nicht. Nur die
    Startabfrage der Seite (?offen=1) fragt nach allen Chats des Kontos."""
    _frage(client, session)
    # Ein anderer, gewaehlter Chat: siehe test_v966 (mit echten Konten und Chats).
    ohne = json.loads(client("GET", "/api/runstate")[1])
    assert ohne["resume"] is False and "stored" not in ohne
    gleich = json.loads(_mit_kopf(client, "/api/runstate", {"X-Aquaticy-Chat": "chat-17"}))
    assert gleich["stored"] is True and gleich["chat"] == "chat-17"


def _mit_kopf(client, pfad: str, kopf: dict[str, str]) -> str:  # noqa: F811
    from http.client import HTTPConnection

    verbindung = HTTPConnection("127.0.0.1", client.port, timeout=10)
    verbindung.request("GET", pfad, headers=kopf)
    antwort = verbindung.getresponse()
    daten = antwort.read().decode()
    verbindung.close()
    return daten


def test_a_cancelled_answer_is_confirmed_too() -> None:
    verfolge = SEITE[SEITE.index("async function verfolge("):SEITE.index("function thought(")]
    abbruch = verfolge[verfolge.index('if (err && err.name === "AbortError"'):]
    assert "antwortGesehen(laufId);" in abbruch[:300]
    assert '  let laufId = "";' in verfolge


def test_the_confirmation_does_not_eat_the_request_limit(
    client, session: web.ChatSession, monkeypatch  # noqa: F811
) -> None:
    """Rundgang: Die zusaetzliche Bestaetigung je Antwort brachte die Grenze je Konto zum
    Ueberlaufen -- danach scheiterte "Neuer Chat" mit 429."""
    gezaehlt: list[str] = []
    monkeypatch.setattr(web.REQUEST_LIMIT, "allow", lambda schluessel: gezaehlt.append(
        schluessel) or True)
    client("POST", "/api/runstate", {"seen": "ab12"})
    assert gezaehlt == []
    client("GET", "/api/runstate")
    assert len(gezaehlt) == 1, "nur die Bestaetigung ist ausgenommen"


def test_the_confirmation_ignores_an_unknown_chat(
    client, session: web.ChatSession  # noqa: F811
) -> None:
    """Live auf Vercel gefunden: Die Bestaetigung landete bei einer Instanz, die den neuen Chat
    nicht kannte -- 400 "Diesen Chat gibt es nicht mehr.", die Marke blieb stehen."""
    from http.client import HTTPConnection

    _frage(client, session)
    kennung = OffeneAntworten(session.settings().db_path).pending()["id"]
    verbindung = HTTPConnection("127.0.0.1", client.port, timeout=10)
    verbindung.request("POST", "/api/runstate", body=json.dumps({"seen": kennung}).encode(),
                       headers={"Content-Type": "application/json",
                                "X-Aquaticy-Chat": "1795965176-74216f46"})
    antwort = verbindung.getresponse()
    daten = json.loads(antwort.read())
    verbindung.close()
    assert antwort.status == 200 and daten["ok"] is True
    assert OffeneAntworten(session.settings().db_path).pending() is None

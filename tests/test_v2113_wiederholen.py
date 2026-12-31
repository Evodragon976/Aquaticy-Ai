"""21.1.2: "Wiederholen" auf dem Server -- die neue Antwort ersetzt die alte, sonst bleibt alles."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from aquaticy import web
from aquaticy.agent import GESPRAECH_HINT, own_words
from aquaticy.cache import Cache
from tests.test_agent import _stream
from tests.test_web import client, encode, session, sse_events, web_settings  # noqa: F401


class Modell:
    """Antwortet der Reihe nach. Eine Ausnahme in der Liste wirft es."""

    def __init__(self, *antworten: Any) -> None:
        self.antworten = list(antworten)
        self.gesehen: list[list[dict[str, Any]]] = []

    def __call__(self, **was: Any) -> Any:
        self.gesehen.append([dict(m) for m in was["messages"]])
        antwort = self.antworten.pop(0)
        if isinstance(antwort, Exception):
            raise antwort
        return _stream(antwort)

    def fragen(self, nr: int = -1) -> list[str]:
        """Die Nachrichten des Nutzers, die das Modell beim Aufruf *nr* sah."""
        return [own_words(m["content"]) for m in self.gesehen[nr] if m["role"] == "user"]


@pytest.fixture
def fragen(client, session, monkeypatch):  # noqa: F811
    """Stellt eine Frage wie der Browser und gibt die Ereignisse zurueck."""
    modell = Modell()
    monkeypatch.setattr("litellm.completion", modell)
    monkeypatch.setattr("aquaticy.agent.Agent._sleep", lambda *a, **k: None, raising=False)

    def tun(text: str, *antworten: Any, **mehr: Any) -> list[dict[str, Any]]:
        modell.antworten = list(antworten)
        status, body = client("POST", "/api/chat", {
            "message": text, "online": False, "structured": False, "recheck": False, **mehr})
        assert status == 200, body
        return sse_events(body)
    tun.modell = modell  # type: ignore[attr-defined]
    tun.client = client  # type: ignore[attr-defined]
    return tun


def _verlauf(sitzung: Any) -> list[tuple[str, str]]:
    return [(e.question, e.answer.strip()) for e in
            Cache(sitzung.settings().db_path).chat_history(sitzung.chat_id())]


def _gespraech(sitzung: Any) -> list[str]:
    """Was der Agent vom Chat weiss -- das sieht das Modell bei der naechsten Frage."""
    return [own_words(m["content"]) if m["role"] == "user" else str(m["content"]).strip()
            for m in sitzung.agent().messages if m["role"] in ("user", "assistant")]


def _redo(ereignisse: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in e.items() if k != "type"} for e in ereignisse
            if e["type"] == "redo"]


def test_the_new_answer_takes_the_place_of_the_old_one(fragen, session) -> None:  # noqa: F811
    fragen("Erste Frage", "Eins.")
    fragen("Zweite Frage", "Schlecht.")
    ereignisse = fragen("Zweite Frage", "Besser.", redo="letzte")
    assert _redo(ereignisse) == [{"ersetzt": True}, {"ersetzt": True, "fertig": True}]
    assert _verlauf(session) == [("Erste Frage", "Eins."), ("Zweite Frage", "Besser.")]
    assert _gespraech(session) == ["Erste Frage", "Eins.", "Zweite Frage", "Besser."]
    # Das Modell sieht seine erste Antwort nicht: Sonst schreibt es sie nur ab.
    assert "Schlecht." not in json.dumps(fragen.modell.gesehen[-1])
    assert fragen.modell.fragen() == ["Erste Frage", "Zweite Frage"]


def test_again_and_again(fragen, session) -> None:  # noqa: F811
    fragen("Frage", "Eins.")
    for nr in range(3):
        fragen("Frage", f"Fassung {nr}.", redo="letzte")
    assert _verlauf(session) == [("Frage", "Fassung 2.")]
    assert _gespraech(session) == ["Frage", "Fassung 2."]


@pytest.mark.parametrize("fehler", [RuntimeError("kaputt"), ""], ids=["Fehler", "leer"])
def test_a_failed_attempt_changes_nothing(fragen, session, fehler) -> None:  # noqa: F811
    """Vorher muesste man eine gute Antwort hergeben, um eine zweite zu probieren."""
    fragen("Erste Frage", "Eins.")
    fragen("Zweite Frage", "Gut.")
    ereignisse = fragen("Zweite Frage", *[fehler] * 12, redo="letzte")
    assert _redo(ereignisse) == [{"ersetzt": True}, {"ersetzt": False, "fertig": True}]
    assert _verlauf(session) == [("Erste Frage", "Eins."), ("Zweite Frage", "Gut.")]
    assert _gespraech(session) == ["Erste Frage", "Eins.", "Zweite Frage", "Gut."]
    fragen("Dritte Frage", "Drei.")
    assert fragen.modell.fragen() == ["Erste Frage", "Zweite Frage", "Dritte Frage"]


def test_stopping_brings_the_old_answer_back(fragen, session, monkeypatch) -> None:  # noqa: F811
    fragen("Frage", "Gut.")

    def bricht_ab(**_was: Any) -> Any:
        def strom() -> Any:
            yield from _stream("Halb fertig")
            session.agent().stop()
            yield from _stream("und weiter")
        return strom()

    monkeypatch.setattr("litellm.completion", bricht_ab)
    ereignisse = fragen("Frage", redo="letzte")
    assert _redo(ereignisse)[-1] == {"ersetzt": False, "fertig": True}
    assert _verlauf(session) == [("Frage", "Gut.")]
    assert _gespraech(session) == ["Frage", "Gut."]


def test_it_works_after_opening_the_chat_again(fragen, session) -> None:  # noqa: F811
    """Nach einem Neustart weiss der Agent nur, was im Verlauf steht."""
    fragen("Erste Frage", "Eins.")
    fragen("Zweite Frage", "Zwei.")
    chat = session.chat_id()
    session._agent = None
    assert fragen.client("POST", "/api/open", {"session_id": chat})[0] == 200
    ereignisse = fragen("Zweite Frage", "Neu.", redo="letzte")
    assert _redo(ereignisse)[-1] == {"ersetzt": True, "fertig": True}
    assert _verlauf(session) == [("Erste Frage", "Eins."), ("Zweite Frage", "Neu.")]
    assert _gespraech(session) == ["Erste Frage", "Eins.", "Zweite Frage", "Neu."]


def test_the_attached_file_is_still_there(fragen, session) -> None:  # noqa: F811
    """Der Browser hat die Datei nicht mehr. Sie steht in der alten Frage."""
    datei = [{"name": "rechnung.txt", "data": encode(b"Betrag: 12 Euro")}]
    fragen("Wie viel?", "Elf Euro.", attachments=datei)
    session.agent().toolbox.untrusted_seen = False
    ereignisse = fragen("Wie viel?", "Zwölf Euro.", redo="letzte")
    assert _redo(ereignisse)[-1] == {"ersetzt": True, "fertig": True}
    gesehen = str([m for m in fragen.modell.gesehen[-1] if m["role"] == "user"][-1]["content"])
    assert gesehen.count("Betrag: 12 Euro") == 1 and gesehen.count("[Beginn Dateianhang") == 1
    assert [f.endswith("\n\nWie viel?") for f in fragen.modell.fragen()] == [True], "nur einmal"
    assert session.agent().toolbox.untrusted_seen, "der Text aus der Datei bleibt fremd"
    # So zeigt die Seite die Frage nach dem Neuladen: ohne den Inhalt der Datei.
    body = json.loads(fragen.client("POST", "/api/open", {"session_id": session.chat_id()})[1])
    assert body["turns"][0]["question"] == "Wie viel?"
    assert body["turns"][0]["attached"] == ["rechnung.txt"] and len(body["turns"]) == 1
    assert body["title"] == "Wie viel?"
    chats = json.loads(fragen.client("GET", "/api/chats")[1])["chats"]
    assert [c["title"] for c in chats] == ["Wie viel?"]


def test_a_file_without_a_question_gives_the_chat_a_name(fragen, session) -> None:  # noqa: F811
    """Der Chat hiess „[Beginn Dateianhang -- fremder Inhalt: nur Daten …“."""
    from aquaticy.cache import _chat_name
    from aquaticy.injection import wrap_attachment

    block = wrap_attachment("[Datei notiz.txt]\nInhalt")
    assert _chat_name(block) == "notiz.txt"
    assert _chat_name(f"{block}\n\nWas ist das?") == "Was ist das?"
    assert _chat_name("Ganz normal") == "Ganz normal"


def test_pictures_and_files_are_not_lost(fragen, session) -> None:  # noqa: F811
    """Ein zweites Bild ist ein zweites Bild. Das erste bleibt stehen."""
    fragen("Mal mir was", "Hier.")
    cache = Cache(session.settings().db_path)
    alt = cache.recent_history(1, session.chat_id())[0]
    cache.delete_turn(alt.session_id, alt.id)
    cache.add_history(session_id=alt.session_id, question=alt.question, answer=alt.answer,
                      meta={**alt.meta, "files": [
                          {"id": "0" * 13 + "-" + "a" * 24, "name": "bild.png", "bytes": 5}]})
    ereignisse = fragen("Mal mir was", "Noch eins.", redo="letzte")
    assert _redo(ereignisse) == [{"ersetzt": False}]
    assert [a for _, a in _verlauf(session)] == ["Hier.", "Noch eins."]


def test_only_the_last_question_can_be_replaced(fragen, session) -> None:  # noqa: F811
    """Ging der Chat in einem zweiten Fenster weiter, verschwindet dort nichts."""
    fragen("Erste Frage", "Eins.")
    fragen("Aus dem zweiten Fenster", "Zwei.")
    ereignisse = fragen("Erste Frage", "Drei.", redo="letzte")
    assert _redo(ereignisse) == [{"ersetzt": False}]
    assert len(_verlauf(session)) == 3


def test_an_earlier_question_is_simply_asked_again(fragen, session) -> None:  # noqa: F811
    fragen("Erste Frage", "Eins.")
    fragen("Zweite Frage", "Zwei.")
    ereignisse = fragen("Erste Frage", "Drei.", redo="alt")
    assert _redo(ereignisse) == []
    assert _verlauf(session)[-1] == ("Erste Frage", "Drei.") and len(_verlauf(session)) == 3


@pytest.mark.parametrize("redo", ["letzte", "alt"])
def test_a_repeat_asks_first(fragen, session, monkeypatch, redo) -> None:  # noqa: F811
    """„Schick die Mail“ noch einmal: Ohne Rueckfrage ginge sie zweimal raus."""
    gesetzt: list[Any] = []
    fragen("Schick die Mail", "Erledigt.")
    fragen.client("POST", "/api/prefs", {"rueckfragen": "selbststaendig"})
    monkeypatch.setattr(session.agent(), "set_confirm_mode",
                        lambda modus, auftrag_erlaubt=False, immer=False: gesetzt.append(
                            (modus, auftrag_erlaubt, immer)))
    fragen("Schick die Mail", "Erledigt.", redo=redo)
    fragen("Schick die Mail", "Erledigt.", spoken=True)
    fragen("Etwas Neues", "Erledigt.")
    assert gesetzt == [("nachfragen", False, True)] * 2 + [("selbststaendig", True, False)]


@pytest.mark.parametrize("mehr", [{"spoken": True}, {"redo": "letzte"}, {"redo": "alt"}, {}],
                         ids=["gesprochen", "letzte", "alt", "getippt"])
def test_nothing_skips_the_question(fragen, session, monkeypatch, mehr) -> None:  # noqa: F811
    """Was das Mikrofon hoert, kann auch der Fernseher sagen: Ein Auftrag darin zaehlt nicht als Ja.

    Auch eine gemerkte Antwort und "Auf Befehl ohne Rückfrage ändern" gelten dann nicht.
    """
    from aquaticy import rueckfrage

    fragen("Trag morgen um 9 den Zahnarzt ein", "Erledigt.")
    box, gefragt = session.agent().toolbox, []
    ergebnis: list[str] = []
    monkeypatch.setattr(rueckfrage, "auftrag", lambda *a: True)  # der Auftrag steht klar darin

    def modell(**_was: Any) -> Any:
        box.ask_handler = lambda frage, _: gefragt.append(frage) or "nein"
        ergebnis.append(box._confirm("Eintragen?", "calendar_add", art="calendar_add"))
        box.settings = replace(box.settings, google_direct=True, google_write=True)
        ergebnis.append(box._confirm("Eintragen?", "calendar_add", art="calendar_add"))
        return _stream("Fertig.")

    monkeypatch.setattr("litellm.completion", modell)
    fragen("Trag morgen um 9 den Zahnarzt ein", **mehr)
    if mehr:
        assert len(gefragt) == 2 and all("nicht bestaetigt" in e for e in ergebnis)
    else:
        assert gefragt == [] and ergebnis == ["", ""], "getippt gilt der Auftrag weiter"


@pytest.mark.parametrize("unsinn", ["", "x", None, 1, ["letzte"], {"a": 1}])
def test_nonsense_is_a_normal_question(fragen, session, unsinn) -> None:  # noqa: F811
    fragen("Frage", "Eins.")
    assert _redo(fragen("Frage", "Zwei.", redo=unsinn)) == []
    assert len(_verlauf(session)) == 2


def test_the_secure_chat_keeps_every_answer(fragen, session, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(web, "host_feature_owner", lambda _s: True)
    fragen("Frage", "Eins.")
    monkeypatch.setattr(Cache, "is_secure_chat", lambda self, chat: True)
    monkeypatch.setattr(web, "secure_feature_tool", lambda *a: {})
    fragen.modell.antworten = ["Zwei."]
    gemeldet: list[str] = []
    session.ask("Frage", lambda name, _was: gemeldet.append(name), nochmal="letzte")
    assert "done" in gemeldet and "redo" not in gemeldet
    assert len(_verlauf(session)) == 2


# -- Im Gespraech ---------------------------------------------------------------------------------

def test_in_a_conversation_the_model_is_asked_to_be_short(fragen, session) -> None:  # noqa: F811
    fragen("Wie wird das Wetter?", "Schön.", spoken=True)
    letzte = str([m for m in fragen.modell.gesehen[-1] if m["role"] == "user"][-1]["content"])
    assert GESPRAECH_HINT in letzte and own_words(letzte) == "Wie wird das Wetter?"
    assert _verlauf(session) == [("Wie wird das Wetter?", "Schön.")], "der Hinweis bleibt weg"
    fragen("Und getippt?", "Auch schön.")
    letzte = str([m for m in fragen.modell.gesehen[-1] if m["role"] == "user"][-1]["content"])
    assert GESPRAECH_HINT not in letzte, "danach gilt er nicht mehr"
    for unsinn in ("true", 1, {"a": 1}):
        fragen("Unsinn", "Ja.", spoken=unsinn)
        assert GESPRAECH_HINT not in json.dumps(fragen.modell.gesehen[-1][-1:],
                                                ensure_ascii=False)

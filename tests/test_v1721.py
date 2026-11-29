"""17.2.1: Nutzung nur in Token mit Statistik, Modell fuer die Agenten in jedem Modus,
Gastzugang ohne eigene Zustimmung."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from aquaticy import metering, tools, web
from aquaticy.config import Settings
from aquaticy.usage import UsageLog, summary_view
from tests.test_agent import (  # noqa: F401
    ScriptedLLM,
    _stream,
    _stub_search,
    _tool_call,
    toolbox,
)
from tests.test_web import client, session, web_settings  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


# -- Werkzeug-Aufrufe zaehlen -------------------------------------------------------------------

def test_tool_calls_are_counted_by_name_only(tmp_path: Path) -> None:
    log = UsageLog(tmp_path / "a.sqlite3")
    for name in ("web_search", "web_search", "fetch_page", "Rm -rf /; DROP TABLE", ""):
        log.record_tool(name)
    with sqlite3.connect(tmp_path / "a.sqlite3") as conn:
        spalten = [z[1] for z in conn.execute("PRAGMA table_info(tool_usage)")]
        zeilen = dict(conn.execute("SELECT tool, SUM(calls) FROM tool_usage GROUP BY tool"))
    assert spalten == ["day", "tool", "calls"], "nur der Name, nie die Argumente"
    assert zeilen == {"web_search": 2, "fetch_page": 1, "andere": 2}
    zusammen = log.summary()
    assert zusammen["tool_calls"] == {"today": 5, "window": 5, "total": 5}
    assert [w["tool"] for w in zusammen["tools"]] == ["andere", "web_search", "fetch_page"]


def test_a_broken_database_costs_no_answer(tmp_path: Path) -> None:
    log = UsageLog(tmp_path / "a.sqlite3")
    (tmp_path / "a.sqlite3").write_bytes(b"kein sqlite")
    log.record_tool("web_search")  # darf nicht werfen
    zusammen = log.summary()
    assert zusammen["tools"] == [] and zusammen["tool_calls"]["total"] == 0


def test_the_toolbox_counts_every_call(
    monkeypatch: pytest.MonkeyPatch, web_settings: Settings  # noqa: F811
) -> None:
    gesehen: list[str] = []
    monkeypatch.setattr(metering, "record_tool", lambda settings, name: gesehen.append(name))
    box = tools.Toolbox(web_settings)
    monkeypatch.setattr(box, "_call", lambda name, arguments: {"ok": True})
    box.call("calculator", {"expression": "1+1"})
    assert gesehen == ["calculator"]


def test_a_cancelled_call_is_not_counted(
    monkeypatch: pytest.MonkeyPatch, web_settings: Settings  # noqa: F811
) -> None:
    gesehen: list[str] = []
    monkeypatch.setattr(metering, "record_tool", lambda settings, name: gesehen.append(name))
    box = tools.Toolbox(web_settings)
    box.cancel_check = lambda: True  # type: ignore[attr-defined]
    assert box.call("calculator", {})["error"] == "Abgebrochen."
    assert gesehen == []


def test_the_chart_has_seven_days_and_shares(tmp_path: Path) -> None:
    log = UsageLog(tmp_path / "a.sqlite3")
    log.record("mistral/mistral-large-latest", 300, 30)
    log.record("nvidia_nim/meta/llama", 100, 0)
    log.record_tool("web_search")
    grafik = summary_view(log.summary())["chart"]
    assert [z["key"] for z in grafik["periods"]] == ["today", "window", "total"]
    assert grafik["periods"][2] == {"key": "total", "tokens": 430, "tokens_in": 400,
                                    "tokens_out": 30, "calls": 2}
    assert grafik["models"][0]["name"] == "mistral/mistral-large-latest"
    assert grafik["models"][0]["share"] == 77 and grafik["models"][0]["bar"] == 100
    assert grafik["models"][1]["bar"] == 30
    assert len(grafik["days"]) == 7 and grafik["days"][-1]["tokens"] == 430
    assert all(t["tokens"] == 0 for t in grafik["days"][:-1]), "Tage ohne Verbrauch mit 0"
    assert grafik["tool_calls"]["total"] == 1 and grafik["model_calls"] == 2


def test_an_empty_log_draws_without_dividing_by_zero(tmp_path: Path) -> None:
    grafik = summary_view(UsageLog(tmp_path / "a.sqlite3").summary())["chart"]
    assert grafik["models"] == [] and grafik["tools"] == []
    assert all(t["bar"] == 0 for t in grafik["days"])


# -- Nutzung in den Einstellungen ---------------------------------------------------------------

def test_a_normal_account_now_sees_its_tokens(
    client, session: web.ChatSession, tmp_path: Path  # noqa: F811
) -> None:
    from aquaticy.quota import Quota

    session._settings.quota = Quota(tmp_path / "konten.sqlite3", "k", time.time() - 60)
    UsageLog(session._settings.db_path).record("mistral/mistral-large-latest", 1200, 34)
    zahlen = json.loads(client("GET", "/api/usage")[1])
    assert zahlen["stats"]["chart"]["tokens"]["total"] == 1234
    assert zahlen["limits"]["limited"] is True, "der Hinweis oben im Chat bleibt"


def test_the_usage_section_shows_only_tokens_and_a_chart_button() -> None:
    teil = SEITE[SEITE.index('<fieldset id="sec-nutzung">'):]
    teil = teil[:teil.index("</fieldset>")]
    assert 'id="limits"' not in teil and "Sitzung</b>" not in teil
    assert 'id="zaehler"' in teil
    assert 'id="usage-chart-btn" aria-expanded="false"' in teil
    assert 'aria-controls="usage-chart">Statistik anzeigen</button>' in teil
    assert '<div class="usage-chart" id="usage-chart" hidden></div>' in teil
    assert '"Statistik anzeigen": "Show statistics",' in SEITE
    js = SEITE[SEITE.index("function nutzungGrafik(){"):SEITE.index("async function loadUsage(")]
    assert "innerHTML = n" not in js and ".textContent = name" in js, "Namen nur als Text"
    assert 'sp("Statistik ausblenden", "Hide statistics")' in js


# -- Modell fuer die Agenten -------------------------------------------------------------------

def test_the_agent_model_list_offers_cloud_models(
    client, session: web.ChatSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Vorher nur lokale Modelle: mit Cloud-Schluesseln stand dort nur "Automatisch"."""
    monkeypatch.setattr("aquaticy.local_model.installed_models",
                        lambda base: ["gemma4:12b", "gpt-oss:120b-cloud"])
    session._settings.api_keys["MISTRAL_API_KEY"] = "m-test"
    daten = json.loads(client("GET", "/api/models?mode=pro")[1])
    ids = [m["id"] for m in daten["agent_models"]]
    assert "mistral/mistral-large-latest" in ids and "ollama_chat/gemma4:12b" in ids
    assert not any(i.endswith("-cloud") for i in ids)
    assert not any(i.startswith("aquaticy/") for i in ids), "Standard kann keine Werkzeuge"
    assert daten["agent_model"] == ""
    for modus in ("normal", "pro", "code"):
        assert json.loads(client("GET", f"/api/models?mode={modus}")[1])["agent_models"]


def test_aquaticy_standard_is_no_agent_model(
    client, session: web.ChatSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    """Live auf Vercel gefunden: Ist Aquaticy Standard das Hauptmodell (Gaeste), haengt
    available_models es an -- und es stand in der Agenten-Liste. Es kann keine Werkzeuge."""
    monkeypatch.setattr("aquaticy.local_model.installed_models", lambda base: [])
    session._settings.model = "aquaticy/standard"
    daten = json.loads(client("GET", "/api/models?mode=normal")[1])
    assert "aquaticy/standard" in [m["id"] for m in daten["models"]]
    assert "aquaticy/standard" not in [m["id"] for m in daten["agent_models"]]


def test_the_agent_model_list_respects_model_access(
    client, session: web.ChatSession, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    monkeypatch.setattr("aquaticy.local_model.installed_models", lambda base: ["gemma4:12b"])
    session._settings.api_keys["MISTRAL_API_KEY"] = "m-test"

    def nur_lokal(model: str) -> None:
        if not model.startswith("ollama_chat/"):
            raise ValueError("Dieses Modell gibt es für dein Konto nicht.")

    session._settings.model_access = nur_lokal
    ids = [m["id"] for m in json.loads(client("GET", "/api/models")[1])["agent_models"]]
    assert ids == ["ollama_chat/gemma4:12b"]
    status, daten = client("POST", "/api/config",
                           {"AQUATICY_SUBAGENT_MODEL": "mistral/mistral-large-latest"})
    assert status == 400 and "nicht" in json.loads(daten)["error"]


def test_the_agent_model_can_be_saved_alone(client, session: web.ChatSession) -> None:  # noqa: F811
    session._settings.api_keys["MISTRAL_API_KEY"] = "m-test"
    vorher = session.settings().model
    status, daten = client("POST", "/api/config",
                           {"AQUATICY_SUBAGENT_MODEL": "mistral/mistral-small-latest"})
    assert status == 200, daten
    assert session.settings().subagent_model == "mistral/mistral-small-latest"
    assert session.settings().model == vorher, "nur das Agenten-Modell ändert sich"
    assert json.loads(client("GET", "/api/models")[1])["agent_model"] == \
        "mistral/mistral-small-latest"
    assert client("POST", "/api/config", {"AQUATICY_SUBAGENT_MODEL": ""})[0] == 200
    assert session.settings().subagent_model == ""


def test_the_picker_has_the_agent_model_in_every_mode() -> None:
    picker = SEITE[SEITE.index('<div class="picker" id="picker-models"'):]
    picker = picker[:picker.index('<div class="picker-actions">')]
    zeile = picker[picker.index('<div class="picker-agent"'):]
    zeile = zeile[:zeile.index("</div>")]
    assert "only-code" not in zeile and "only-normal" not in zeile and " hidden" not in zeile
    assert '<select id="picker-agent-model">' in zeile
    assert "<b>Modell für die Agenten</b>" in zeile
    assert "agentWahlLaden();" in SEITE[SEITE.index("async function openPicker(){"):]
    assert "LOKALE_ANBIETER" not in SEITE, "keine Beschränkung auf lokale Modelle mehr"
    assert "body: JSON.stringify({AQUATICY_SUBAGENT_MODEL: wert})" in SEITE
    for text in ("Modell für die Agenten", "Damit suchen die Agenten für dich. Gilt in jedem "
                 "Modus."):
        assert f'"{text}": "' in SEITE, text


# -- Gastzugang -------------------------------------------------------------------------------

def test_the_guest_button_sits_left_of_the_login_button() -> None:
    karte = SEITE[SEITE.index('id="login-card"'):SEITE.index('id="leave-card"')]
    reihe = karte[karte.index('<div class="auth-actions">', karte.index('id="auth-error"')):]
    reihe = reihe[:reihe.index("</div>")]
    assert reihe.index('id="gast-los"') < reihe.index('id="auth-submit"')
    assert 'class="btn gast-knopf" hidden' in reihe
    assert ".auth-actions .gast-knopf{margin-right:auto}" in SEITE
    assert 'id="gast-terms"' not in SEITE, "keine zweite Zustimmung"
    assert '$("#gast-los").hidden = !gastErlaubt;' in SEITE


def test_the_guest_uses_the_consent_from_the_form() -> None:
    js = SEITE[SEITE.index("async function gastLos(){"):]
    js = js[:js.index("\n}\n")]
    assert 'if (!$("#auth-terms").checked){' in js
    assert '$("#terms-row").hidden = false;' in js, "beim Anmelden wird die Zustimmung sichtbar"
    assert js.index('$("#auth-terms").checked') < js.index('"/api/auth/guest"')


# -- Stabilitaet der Werkzeuge (mit kaputten Argumenten gefunden) -------------------------------

@pytest.mark.parametrize("name,args", [
    ("calculate", {"expression": "1+\ud800"}),
    ("fetch_page", {"url": "https://example.org/\ud800"}),
    ("web_search", {"query": "Wetter \ud800"}),
    ("search_news", {"query": "\ud800"}),
    ("local_places", {"what": "Café \ud800", "where": "Bremen"}),
])
def test_tools_survive_half_unicode_characters(
    name: str, args: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    web_settings: Settings,  # noqa: F811
) -> None:
    """Direkte Aufrufe mit halben Unicode-Zeichen: vorher UnicodeEncodeError (Rechner, Cache-
    Schluessel von Suche, Seite und Orten). Der Agent liest seine Argumente mit jsonutil.loads,
    das sie seit 16.4.5 ersetzt -- das hier ist die Haertung von Toolbox.call selbst."""
    import socket

    def kein_netz(*_: Any, **__: Any) -> Any:
        raise OSError("kein Netz im Test")

    monkeypatch.setattr(socket, "create_connection", kein_netz)
    box = tools.Toolbox(web_settings)
    antwort = box.call(name, args)
    assert isinstance(antwort, dict)
    json.dumps(antwort, ensure_ascii=False).encode("utf-8")


def test_forget_memory_with_a_huge_id(tmp_path: Path) -> None:
    """Vorher OverflowError aus SQLite (Python int too large to convert to SQLite INTEGER)."""
    einstellungen = Settings(model="mistral/mistral-large-latest", data_dir=tmp_path / "d",
                             env_path=tmp_path / ".env", memory_enabled=True,
                             subagents_auto=False)
    box = tools.Toolbox(einstellungen)
    for nummer in (10**30, 2**63, -(10**30)):
        antwort = box.forget_memory(nummer)
        assert antwort == {"error": "Eine Notiz mit dieser id gibt es nicht."}, nummer


def test_a_huge_search_query_is_shortened(web_settings: Settings) -> None:  # noqa: F811
    """Vorher InvalidURL ("URL component 'query' too long") bei 100 000 Zeichen."""
    box = tools.Toolbox(web_settings)
    anfragen = box._plan_queries("x" * 100_000, ["y" * 50_000])
    assert anfragen and all(len(a) <= tools.MAX_QUERY_CHARS + 40 for a in anfragen)
    quelle = Path(tools.__file__).read_text(encoding="utf-8")
    assert '(query or "").strip()[:MAX_QUERY_CHARS]' in quelle, "auch die Nachrichtensuche"


# -- Halbe Unicode-Zeichen im Ereignisstrom -----------------------------------------------------

def test_a_half_character_does_not_break_the_event_stream(
    client, session: web.ChatSession  # noqa: F811
) -> None:
    """Vorher kam nach ": los" nichts mehr: _sse brach mit UnicodeEncodeError ab."""
    from tests.test_web import FakeAgent, sse_events

    session._agent = FakeAgent([
        ("action", {"tool": "web_search", "arguments": {"query": "Wetter \ud800"}}),
        ("answer_chunk", {"text": "Antwort \udfff"}),
    ])
    status, body = client("POST", "/api/chat", {"message": "Hallo"})
    assert status == 200
    ereignisse = sse_events(body)
    assert [e["type"] for e in ereignisse] == ["action", "chunk", "done"]
    assert ereignisse[0]["arguments"]["query"] == "Wetter �"
    assert ereignisse[1]["text"] == "Antwort �"


def test_the_agent_cleans_the_streamed_answer(
    monkeypatch: pytest.MonkeyPatch, settings: Settings,
    toolbox: tools.Toolbox,  # noqa: F811
) -> None:
    """Ein Anbieter kann ein Emoji als Ersatzpaar auf zwei Stuecke verteilen -- dann steht im
    Stream ein halbes Zeichen. Vorher landete es so in Antwort und Ereignissen."""
    from aquaticy.agent import Agent

    llm = ScriptedLLM(
        _stream(tool_calls=[_tool_call("web_search", {"query": "Café \ud800"})]),
        _stream(content="Gern \ud83d"),
    )
    monkeypatch.setattr("litellm.completion", llm)
    gesehen: list[tuple[str, dict[str, Any]]] = []
    agent = Agent(settings, cache=None, toolbox=toolbox,
                  on_event=lambda name, payload: gesehen.append((name, payload)))
    ergebnis = agent.ask("Frage", stream=True)
    aktion = next(p for n, p in gesehen if n == "action")
    assert aktion["arguments"]["query"] == "Café �"
    assert "�" in ergebnis.answer
    ergebnis.answer.encode("utf-8")
    json.dumps([p for _, p in gesehen], ensure_ascii=False).encode("utf-8")


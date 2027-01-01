"""21.2.0: Aquaticy Maps im Chat -- Fragen verstehen, antworten, die Karte zeigen, das Add-on.

Maps ist nachgebaut (tests/maps_nachbau.py), das Sprachmodell gestellt.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from aquaticy import addons, bridge, injection, maps, maps_chat, maps_fragen, tools, web, zeit
from aquaticy.agent import Agent
from aquaticy.cache import Cache
from aquaticy.config import Settings
from aquaticy.maps import VORGABE, MapsFehler
from tests.maps_nachbau import MapsNachbau, einbauen
from tests.test_agent import ScriptedLLM, _message, _tool_call
from tests.test_web import json_request, port, raw_request, session, web_settings  # noqa: F401

FRAGEN = (Path(__file__).parent / "fixtures" / "maps_fragen.txt").read_text("utf-8").splitlines()
ZUG = "Wann fährt am Berlin Hbf ein Zug nach Hamburg?"
FUSS = "Wie lange brauche ich von Berlin nach München per zufuß"


@pytest.fixture
def dort(monkeypatch: pytest.MonkeyPatch) -> MapsNachbau:
    monkeypatch.setattr("litellm.completion", ScriptedLLM())
    return einbauen(monkeypatch)


def _agent(settings: Settings, model: str = "aquaticy/standard") -> Agent:
    settings.model = model
    neu = Agent(settings, cache=Cache(settings.db_path, 24))
    neu.toolbox.files_allowed = True
    return neu


@pytest.fixture
def agent(settings: Settings, dort: MapsNachbau) -> Agent:
    return _agent(settings)


def _frag(agent: Agent, text: str) -> Any:
    ergebnis = agent.ask(text, stream=False)
    assert not ergebnis.error, ergebnis.error
    return ergebnis


# -- Verstehen ------------------------------------------------------------------------------------

@pytest.mark.parametrize("zeile", FRAGEN)
def test_was_gemeint_ist(zeile: str) -> None:
    """Neue Fragen zuerst als Zeile in fixtures/maps_fragen.txt."""
    frage, soll = zeile.split(" => ")
    w = maps_fragen.erkennen(frage, datetime(2027, 1, 1, 15, tzinfo=zeit.BERLIN))
    ist = "nichts" if w is None else " | ".join([
        w.was, w.von or "?", w.nach or "-", w.wie, w.zeit or "-", "an" if w.ankunft else "ab",
        ",".join(w.arten) or "-", w.linie or "-"])
    assert ist == soll


# -- Die Adresse ----------------------------------------------------------------------------------

@pytest.mark.parametrize(("roh", "soll"), [
    ("maps.example.org", "https://maps.example.org"),
    (" https://Maps.Example.org/karte#x ", "https://maps.example.org"),
    ("https://maps.example.org:8443", "https://maps.example.org:8443"),
])
def test_adresse_wird_sauber(roh: str, soll: str) -> None:
    assert maps.adresse_sauber(roh) == soll


@pytest.mark.parametrize("roh", [
    "http://maps.example.org", "https://ich:geheim@maps.example.org", "https://192.168.1.4",
    "https://127.0.0.1", "javascript:alert(1)", "https://localhost", "https://[::1]", "",
    "https://a.example; script-src *", "https://a.example'",
])
def test_andere_adressen_nimmt_es_nicht(roh: str) -> None:
    with pytest.raises(MapsFehler):
        maps.adresse_sauber(roh)


# -- Antworten ohne Modell ------------------------------------------------------------------------

def test_der_zug_nach_hamburg(agent: Agent, dort: MapsNachbau) -> None:
    antwort = _frag(agent, ZUG)
    assert ("Der nächste Zug von **Berlin Hbf** nach **Hamburg** fährt um **08:17 Uhr**: "
            "**ICE 800**, Gleis 7") in antwort.answer
    assert "(geplant 07:37, +40 min)" in antwort.answer  # Die echte Abfahrt steht vorn.
    assert "| 09:16 | EC 174 | Hamburg Hbf | 8 |  | fällt aus |" in antwort.answer
    assert "| 08:37 | ICE 1704 | Hamburg-Altona | 6 | 10:25 |" in antwort.answer
    assert "Echte Zeiten von Deutsche Bahn, Stand 08:10 Uhr." in antwort.answer
    assert "http" not in antwort.answer  # Dafuer gibt es den Knopf.
    karte, = antwort.visuals
    assert karte == {
        "kind": "karte", "title": "Berlin Hbf → Hamburg", "caption": "ICE 800 · 08:17",
        "karte": "von=52.525590%2C13.369550%2CBerlin%20Hbf&nach=Hamburg&art=bahn",
        "seite": "abfahrten=52.525590%2C13.369550%2CBerlin%20Hbf&nach=Hamburg"}
    wirt, pfad, felder = dort.anfragen[0]
    assert (wirt, pfad) == ("aquaticy-maps.vercel.app", "/api/abfahrten")
    assert felder == {"ort": "Berlin Hbf", "nach": "Hamburg", "sprache": "de", "zahl": felder[
        "zahl"]}


def test_zu_fuss_nach_muenchen(agent: Agent, dort: MapsNachbau) -> None:
    antwort = _frag(agent, FUSS)
    assert ("Von **Berlin** nach **München** brauchst du zu Fuß etwa **136 Stunden**. Das sind "
            "604 km, über Feldweg, Hauptstraße.") in antwort.answer
    assert "ohne Pausen und Schlaf" in antwort.answer
    assert antwort.visuals[0]["caption"] == "Zu Fuß · 136 Stunden · 604 km"
    assert antwort.visuals[0]["karte"].endswith("&art=fuss")
    assert dort.anfragen[0][1:] == ("/api/weg", dort.anfragen[0][2])
    assert dort.anfragen[0][2]["art"] == "fuss"


def test_mit_dem_auto_samt_baustelle(agent: Agent) -> None:
    text = _frag(agent, "Route von Brandenburger Tor nach Alexanderplatz").answer
    assert "mit dem Auto etwa **2 Minuten**" in text and "Live-Verkehr kennt" in text
    assert "Baustellen und Sperrungen am Weg:\n- Baustelle am Weg: Spreeufer" in text


def test_verbindung_mit_schritten(agent: Agent) -> None:
    text = _frag(agent, "Wie komme ich vom Brandenburger Tor nach Hamburg mit dem Zug?").answer
    assert "etwa **2 Stunden 13 Minuten**" in text and "ohne Umsteigen" in text
    assert "- 10 Min. zu Fuß bis S+U Berlin Hauptbahnhof" in text
    assert "**ICE 1704** (Gleis 6) bis Hamburg Hauptbahnhof, an 10:25" in text


def test_auf_englisch(agent: Agent, dort: MapsNachbau) -> None:
    text = _frag(agent, "When does the next train leave from Berlin Hbf to Hamburg?").answer
    assert text.startswith("The next train from **Berlin Hbf** to **Hamburg** leaves at **08:17**")
    assert "| cancelled |" in text and "fällt" not in text
    assert dort.anfragen[0][2]["sprache"] == "en"


def test_nur_die_gefragte_linie(agent: Agent) -> None:
    assert "**M41**" in _frag(agent, "Wann fährt die M41 am Marktplatz?").answer


def test_antwort_gilt_fuer_jedes_modell(settings: Settings, dort: MapsNachbau) -> None:
    """Ohne einen einzigen Aufruf des Sprachmodells -- und mit einem Platz im Verlauf."""
    agent = _agent(settings, model="mistral/mistral-large-latest")
    assert "**ICE 800**" in _frag(agent, ZUG).answer
    assert agent.messages[-1]["role"] == "assistant"
    assert "ICE 800" in str(agent.messages[-1]["content"])


# -- Wenn etwas fehlt -----------------------------------------------------------------------------

def test_ohne_start_gilt_der_wohnort(settings: Settings, dort: MapsNachbau) -> None:
    settings.location = "Bremen"
    _frag(_agent(settings), "Wie komme ich nach Hamburg?")
    assert dort.anfragen[0][2]["von"] == "Bremen"


def test_wohnort_laesst_sich_sperren(settings: Settings, dort: MapsNachbau) -> None:
    settings.location = "Bremen"
    addons.set_rights(settings, "maps", {"ort": "nein"})
    antwort = _frag(_agent(settings), "Wie komme ich nach Hamburg?")
    assert antwort.answer.startswith("Von wo aus?")
    assert "Bremen" not in antwort.answer and not dort.anfragen


def test_sprachmodell_kennt_den_start_aus_dem_gespraech(
        settings: Settings, dort: MapsNachbau) -> None:
    settings.location = "Bremen"
    agent = _agent(settings, model="mistral/mistral-large-latest")
    agent._memory_words = "Wie komme ich nach Hamburg?"
    assert maps_chat.schritt(agent, "Wie komme ich nach Hamburg?", False) is None
    assert not dort.anfragen


@pytest.mark.parametrize("antwort", [
    httpx.Response(502, json={"fehler": "Die Dienste antworten nicht."}),
    httpx.Response(200, text="<html>Anmelden</html>"),
    httpx.Response(302, headers={"location": "https://boese.example/"}),
    httpx.Response(200, json={"zuege": [], "bahnhof": {"name": "Berlin Hbf"}, "ab": "x"}),
    httpx.Response(200, json=[1, 2]),
])
def test_hilft_maps_nicht_sucht_aquaticy_anders(
        agent: Agent, dort: MapsNachbau, antwort: httpx.Response,
        monkeypatch: pytest.MonkeyPatch) -> None:
    dort.sonst = {"/api/abfahrten": antwort, "/api/verbindungen": antwort}
    gesehen: list[dict[str, Any]] = []
    monkeypatch.setattr(agent, "_emit", lambda kind, **f: gesehen.append({"kind": kind, **f}))
    monkeypatch.setattr(agent, "_memory_words", ZUG, raising=False)
    assert maps_chat.schritt(agent, ZUG, False) is None
    assert any(g["kind"] == "note" and "suche anders" in g["text"] for g in gesehen)
    assert not agent.toolbox.stats.visuals
    assert {a[0] for a in dort.anfragen} == {"aquaticy-maps.vercel.app"}  # nie der Umleitung nach


def test_ausgeschaltet_fragt_es_nie(settings: Settings, dort: MapsNachbau) -> None:
    addons.set_enabled(settings, "maps", False, True)
    agent = _agent(settings)
    agent._memory_words = ZUG
    assert maps_chat.schritt(agent, ZUG, False) is None
    assert not dort.anfragen
    assert "maps_route" not in json.dumps(tools.addon_schemas_for(settings, ()))


def test_offline_und_im_code_modus_nicht(agent: Agent, dort: MapsNachbau) -> None:
    agent._memory_words = ZUG
    agent.mode = "code"
    assert maps_chat.schritt(agent, ZUG, False) is None and not agent._maps_an()
    agent.mode, agent.online = "auto", False
    assert maps_chat.schritt(agent, ZUG, False) is None and not agent._maps_an()
    assert not dort.anfragen


# -- Werkzeuge fuer Sprachmodelle -----------------------------------------------------------------

def test_sprachmodell_fragt_mit_dem_werkzeug(
        settings: Settings, dort: MapsNachbau, monkeypatch: pytest.MonkeyPatch) -> None:
    ruf = _tool_call("maps_route", {"from": "Berlin", "to": "München", "mode": "fuss"})
    llm = ScriptedLLM(_message(tool_calls=[ruf]), _message(content="136 Stunden."))
    monkeypatch.setattr("litellm.completion", llm)
    agent = _agent(settings, model="mistral/mistral-large-latest")
    antwort = _frag(agent, "Ich will wandern, erst Berlin, dann München. Wie lang ist das?")
    assert antwort.answer == "136 Stunden."
    assert antwort.visuals[0]["kind"] == "karte"
    erster = llm.calls[0]
    assert "maps_route" in {t["function"]["name"] for t in erster["tools"]}
    assert "Aquaticy Maps ist verbunden" in json.dumps(erster["messages"], ensure_ascii=False)
    assert agent.toolbox.untrusted_seen


def test_fremde_namen_werden_kein_markdown(agent: Agent, dort: MapsNachbau) -> None:
    tafel = dort.antworten["hamburg"][1]
    tafel["bahnhof"]["name"] = "Berlin [Klick](https://boese.example) | **X**"
    tafel["zuege"][0]["ziel"] = "Ham\nburg <img src=x> `a`"
    text = _frag(agent, ZUG).answer
    for boese in ("](", "<img", "`", "| X", "Ham\n"):
        assert boese not in text


def test_falsche_angaben(agent: Agent, dort: MapsNachbau) -> None:
    box = agent.toolbox
    assert "error" in maps_chat.werkzeug(box, "maps_route", {"from": "A", "to": "B", "mode": "zug"})
    assert "error" in maps_chat.werkzeug(box, "maps_route", {"from": "A", "mode": "auto"})
    assert "error" in maps_chat.werkzeug(box, "maps_departures", {"station": "A", "time": "8 Uhr"})
    assert not dort.anfragen


def test_ueberall_eingetragen() -> None:
    namen = {s["function"]["name"] for s in maps_chat.SCHEMAS}
    assert namen == set(maps_chat.WERKZEUGE)
    for name in namen:
        assert tools.ADDON_TOOLS[name] == "maps" and tools.WORK_TOOLS[name] == "suche"
        assert name in tools.UNTRUSTED_SOURCES and name in bridge.PUBLIC_TOOLS
        pflicht = set(injection.SEARCHES[name])
        schema = next(s for s in maps_chat.SCHEMAS if s["function"]["name"] == name)
        assert pflicht <= set(schema["function"]["parameters"]["properties"])


def test_ohne_oberflaeche_kommt_der_link_mit(agent: Agent) -> None:
    """Im Messenger gibt es keine Karte und keinen Knopf."""
    agent.toolbox.files_allowed = False
    assert ("In Aquaticy Maps öffnen: https://aquaticy-maps.vercel.app/#abfahrten="
            in _frag(agent, ZUG).answer)


def test_terminal_zeigt_den_link(agent: Agent, capsys: pytest.CaptureFixture[str]) -> None:
    from aquaticy import cli

    cli._karten_zeigen(agent, _frag(agent, ZUG))
    assert f"{VORGABE}/#abfahrten=" in capsys.readouterr().out.replace("\n", "")


def test_nichts_ueber_den_nutzer_geht_mit(agent: Agent, dort: MapsNachbau) -> None:
    agent.settings.location = "Kleinkleckersdorf"
    _frag(agent, ZUG)
    kopf = dort.koepfe[0]
    assert kopf["user-agent"].startswith("Aquaticy/") and "@" not in kopf["user-agent"]
    assert "Kleinkleckersdorf" not in json.dumps([dort.anfragen, kopf]) and "cookie" not in kopf


# -- Das Add-on -----------------------------------------------------------------------------------

def test_ab_werk_an_und_bleibt_aus(settings: Settings) -> None:
    assert maps.an(settings) and "maps" in addons.active_ids(settings, True)
    addons.set_enabled(settings, "maps", False, True)
    assert not maps.an(settings)
    addons.set_enabled(settings, "maps", True, True)
    addons.uninstall(settings, "maps")
    assert not addons.installed(settings, "maps") and not maps.an(settings)
    addons.install(settings, "maps", True)
    assert maps.an(settings)


def test_andere_addons_sind_nicht_von_selbst_da(settings: Settings) -> None:
    assert addons.active_ids(settings, True) == ("maps",) or addons.active_ids(
        settings, True) == ["maps"]


def test_eigene_adresse(settings: Settings, dort: MapsNachbau) -> None:
    addons.set_maps(settings, "maps.example.org")
    assert maps.adresse(settings) == "https://maps.example.org" and maps.an(settings)
    assert dort.anfragen == [("maps.example.org", "/api/status", {})]
    _frag(_agent(settings), ZUG)
    assert dort.anfragen[-1][0] == "maps.example.org"
    addons.set_maps(settings, "")
    assert maps.adresse(settings) == VORGABE


def test_adresse_ohne_maps_wird_nicht_gespeichert(settings: Settings, dort: MapsNachbau) -> None:
    dort.sonst["/api/status"] = httpx.Response(200, json={"dienst": "etwas anderes"})
    with pytest.raises(addons.AddOnError, match="läuft kein Aquaticy Maps"):
        addons.set_maps(settings, "https://maps.example.org")
    assert maps.adresse(settings) == VORGABE


# -- Die Seite ------------------------------------------------------------------------------------

def test_nur_die_hinterlegte_karte_darf_eingebettet_werden(
        port: int, session: web.ChatSession, web_settings: Settings,  # noqa: F811
        dort: MapsNachbau, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web, "get_settings", lambda: web_settings)
    regel = raw_request(port, "GET", "/")[1]["Content-Security-Policy"]
    assert f"frame-src {VORGABE};" in regel and "frame-ancestors 'none'" in regel
    status, _, daten = json_request(port, "POST", "/api/addons", {
        "action": "address", "id": "maps", "address": "maps.example.org"})
    assert status == 200 and daten["ok"], daten
    eintrag = next(a for a in daten["addons"] if a["id"] == "maps")
    assert eintrag["adresse"] == "https://maps.example.org" and eintrag["vorgabe"] == VORGABE
    _, kopf, seite = raw_request(port, "GET", "/")
    assert "frame-src https://maps.example.org;" in kopf["Content-Security-Policy"]
    assert b'__AQUATICY_MAPS__ = "https://maps.example.org"' in seite
    json_request(port, "POST", "/api/addons", {"action": "disable", "id": "maps"})
    _, kopf, seite = raw_request(port, "GET", "/")
    assert "frame-src 'none';" in kopf["Content-Security-Policy"]
    assert b'__AQUATICY_MAPS__ = ""' in seite


def test_nur_maps_hat_eine_adresse(port: int, session: web.ChatSession) -> None:  # noqa: F811
    status, _, daten = json_request(port, "POST", "/api/addons", {
        "action": "address", "id": "wetter", "address": "https://a.example"})
    assert status == 400 and "hat keine Adresse" in daten["error"]


def test_die_adresse_kommt_vom_addon_nicht_aus_dem_verlauf(
        session: web.ChatSession, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    alt = {"kind": "karte", "seite": "von=A&nach=B", "basis": "https://boese.example"}
    assert web.fuer_seite([alt, {"kind": "image"}]) == [
        {**alt, "basis": VORGABE}, {"kind": "image"}]
    assert web.fuer_seite(None) == []
    link = maps_chat.ziel(SimpleNamespace(data_dir=None), {"seite": "von=A B&nach=C"})
    assert link == f"{VORGABE}/#von=A%20B&nach=C"

"""21.3.4: Die Seitenleiste oben links: Code, Bilder, Audio und Coworker.

Wunsch: "anstatt die Modi" stehen dort die Funktionen, als luftige Liste mit Linien-Symbolen. Wer
auf "Bilder" oder "Audio" klickt, bekommt passende Vorschlaege.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import starttexte, web
from tests.seite import browser, gesendet, seite, vorn
from tests.test_v2112_befehle import GEWAEHLT, _wege
from tests.unsloth_stand import BILD

TEXTE = json.dumps({"suggestions": starttexte.SUGGESTIONS, "greetings": starttexte.GREETINGS,
                    "roles": {}, "verdicts": {}})
MIT_TEXTEN = f"window.__AQUATICY_TEXTS__ = {TEXTE};".replace("\\", "\\\\")
STUMM = (409, {"error": "Testende"})


@pytest.fixture(scope="module")
def offen() -> Any:
    with browser() as eins:
        yield eins


def _chips(pg: Any) -> list[str]:
    return [t.strip() for t in pg.locator("#chips .chip").all_inner_texts()]


def _vorn(pg: Any) -> None:
    pg.evaluate("document.body.classList.contains('start') || neuerChat()")
    pg.wait_for_selector("body.start")


def test_the_list_sits_on_top_and_replaces_the_modes(offen) -> None:
    with seite(offen, {**_wege(), "/api/coworkers": {"allowed": True, "badge": 2}}) as pg:
        pg.wait_for_selector("#btn-coworker:visible")
        namen = [" ".join(t.split()) for t in pg.locator("#punkte button:visible"
                                                         ).all_inner_texts()]
        assert [n.split()[0] for n in namen] == ["Code", "Bilder", "Audio", "Coworker"]
        for alt in ("#modes", "[data-mode]", "text=Normal >> visible=true"):
            assert pg.locator(f"aside {alt}" if alt[0] in "#[" else alt).count() == 0, alt
        lage = pg.evaluate("""() => ["#punkt-code", "#punkt-bilder", "#punkt-audio",
            "#btn-coworker", "#recents"].map(s => document.querySelector(s)
            .getBoundingClientRect().top)""")
        assert lage == sorted(lage) and len(set(lage)) == 5, "untereinander, darunter die Chats"
        # Jede Zeile hat links ein Linien-Symbol, das Vorlesegeraete ueberspringen.
        assert pg.locator("#punkte button svg[aria-hidden=true]").count() == 4


@pytest.mark.parametrize("hoehe", [360, 560])
def test_everything_is_reachable_on_a_low_screen(offen, hoehe) -> None:
    """Handy quer: Auch der letzte Knopf unten laesst sich erreichen."""
    with seite(offen, {**_wege(), "/api/coworkers": {"allowed": True, "badge": 0}}) as pg:
        pg.set_viewport_size({"width": 1000, "height": hoehe})
        for knopf in ("#punkt-code", "#btn-new", "#btn-settings"):
            pg.locator(knopf).scroll_into_view_if_needed()
            kasten = pg.locator(knopf).bounding_box()
            assert kasten and kasten["y"] >= 0, knopf
            assert kasten["y"] + kasten["height"] <= hoehe + 1, (knopf, kasten)
            assert vorn(pg, knopf), f"{knopf} liegt unter etwas anderem"


@pytest.mark.parametrize(("knopf", "art"), [("#punkt-bilder", "bild"), ("#punkt-audio", "audio")])
def test_a_click_shows_fitting_suggestions(offen, knopf, art) -> None:
    with seite(offen, _wege(), vorher=MIT_TEXTEN) as pg:
        _vorn(pg)
        pg.click(knopf)
        pg.wait_for_function("art => medienWahl === art", arg=art)
        chips = _chips(pg)
        assert len(chips) >= 3 and set(chips) <= set(starttexte.SUGGESTIONS[art])
        assert pg.is_visible("#hello-medien")
        pg.click("#chips .chip >> nth=0")
        assert pg.input_value("#input") == chips[0]
        pg.evaluate("setSprache('en')")
        pg.click(knopf)
        pg.click(knopf)
        englisch = _chips(pg)
        assert set(englisch) <= set(pg.evaluate(f"VORSCHLAEGE_EN.{art}"))
        assert not set(englisch) & set(starttexte.SUGGESTIONS[art])


def test_video_belongs_to_images_and_has_its_own_suggestions(offen) -> None:
    with seite(offen, _wege(), vorher=MIT_TEXTEN) as pg:
        _vorn(pg)
        pg.click("#punkt-bilder")
        pg.click("#medien-wahl [data-medien=video]")
        assert set(_chips(pg)) <= set(starttexte.SUGGESTIONS["video"])
        pg.click("#medien-wahl [data-medien='']")
        assert set(_chips(pg)) <= set(starttexte.SUGGESTIONS["normal"])
        assert pg.get_attribute("#punkt-bilder", "aria-pressed") == "false"


def test_code_a_new_chat_and_an_old_chat_end_the_choice(offen) -> None:
    with seite(offen, {**_wege(), "/api/clear": {"ok": True, "current": ""}}) as pg:
        for ende in ("document.querySelector('#punkt-code').click()",
                     "document.querySelector('#btn-new').click()", "openChat('c2')"):
            pg.evaluate("setMode('normal'); medienSetzen('bild')")
            assert pg.evaluate("medienWahl") == "bild"
            pg.evaluate(ende)
            pg.wait_for_function("() => medienWahl === ''")
        # Und umgekehrt: Aus dem Code-Modus fuehrt "Bilder" in den normalen Chat.
        pg.evaluate("setMode('code')")
        pg.click("#punkt-bilder")
        pg.wait_for_function("() => medienWahl === 'bild'")
        assert pg.evaluate("mode") == "normal"


def test_repeat_and_retry_keep_the_kind(offen) -> None:
    runden = [{"question": "/bild ein Fuchs", "medien": "bild", "answer": "Da."}]
    with seite(offen, {**_wege(), "/api/chat": STUMM, "/api/open": {
            "ok": True, "kind": "chat", "mode": "normal", "turns": runden}}) as pg:
        pg.evaluate("openChat('c2')")
        pg.wait_for_selector(".answer-tools", state="attached")
        pg.evaluate("wiederholen(document.querySelector('.msg.bot .bubble'), '/bild ein Fuchs')")
        pg.wait_for_function("() => !busy")
        eins = gesendet(pg, "/api/chat")[0]
        assert (eins["message"], eins["media"], eins["media_model"]) == ("ein Fuchs", "bild", BILD)
        assert not gesendet(pg, "/api/command"), "ein alter Befehl laeuft nicht ins Leere"


def test_the_server_remembers_the_kind() -> None:
    neu = web._frage_von(SimpleNamespace(question="ein Fuchs", meta={"medien": "video"}))
    alt = web._frage_von(SimpleNamespace(question="/sprache Hallo", meta={}))
    nichts = web._frage_von(SimpleNamespace(question="Hallo", meta=None))
    assert (neu["medien"], alt["medien"]) == ("video", "audio") and "medien" not in nichts


# -- "Extra High" in der Oberflaeche -----------------------------------------------------------


def _an(pg: Any) -> dict[str, bool]:
    return pg.evaluate("""() => Object.fromEntries(["#structure", "#recheck", "#online", "#denken",
        "#werkstatt"].map(s => [s, document.querySelector(s).checked]))""")


@pytest.mark.parametrize("modus", ["normal", "code"])
def test_extra_high_switches_everything_on_and_back(offen, modus) -> None:
    eigene = {"structured": False, "recheck": True, "online": False, "agents": 4, "mode": modus}
    with seite(offen, {**_wege(), "/api/chat": STUMM}, zustand=eigene) as pg:
        vorher = _an(pg)
        pg.click("#btn-model")
        pg.click("#btn-aufwand")
        assert pg.locator("#efforts .eff").all_inner_texts() == [
            "Low", "Medium", "High", "Extra High"]
        pg.click("#efforts [data-effort=xhigh]")
        assert all(_an(pg).values())
        assert pg.inner_text("#agents-value") == "50" and pg.is_disabled("#agents")
        assert pg.is_disabled("#structure") and pg.evaluate("mode") == modus
        pg.click("#efforts [data-effort=high]")
        assert _an(pg) == vorher and pg.inner_text("#agents-value") == "4"
        assert pg.is_enabled("#agents")
        geschickt = [i for i in gesendet(pg, "/api/prefs") if i]
        assert not any("structured" in i or "agents" in i for i in geschickt), \
            "gespeichert wird nur die Denktiefe"


def test_lookup_commands_are_gone_from_the_list(offen) -> None:
    with seite(offen, _wege()) as pg:
        namen = pg.evaluate("EINGEBAUT.map(e => e[0])")
        assert not {"wetter", "waehrung", "nachrichten", "feeds", "wikipedia", "feiertage",
                    "maps", "bild", "video", "sprache"} & set(namen)
        assert {"help", "notes", "export"} <= set(namen)


def test_the_page_knows_the_chosen_models(offen) -> None:
    with seite(offen, _wege()) as pg:
        pg.evaluate("medienOeffnen('bild')")
        pg.wait_for_function("id => medienModell('bild') === id", arg=GEWAEHLT["bild"])

"""21.4.4: runder Knopf fuer "Neuer Chat", Wasser-Animation beim Erstellen."""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.seite import browser, gesendet, seite, vorn


@pytest.fixture(scope="module")
def offen() -> Any:
    with browser() as b:
        yield b


def _karte(pg: Any, art: str, **stand: Any) -> None:
    pg.evaluate("""([art, stand]) => {
        document.body.classList.remove("start");
        $("#thread").innerHTML = "<div></div>";
        window.karte = new WerkKarte($("#thread").firstChild, art);
        window.karte.stand({ art, ...stand });
    }""", [art, stand])


def _kasten(pg: Any, auswahl: str) -> dict[str, float]:
    kasten = pg.locator(auswahl).bounding_box()
    assert kasten, auswahl
    return kasten


# -- Neuer Chat --------------------------------------------------------------------------------

@pytest.mark.parametrize("fassung", ["", "v21.4.4 → 21.10.12", "v21.4.4 Intern Beta 12"])
def test_the_button_is_right_of_the_version(offen, fassung) -> None:
    with seite(offen, {"/api/clear": {"ok": True, "current": ""}}) as pg:
        if fassung:
            pg.evaluate("t => { $('#version').textContent = t; $('#ban-info').hidden = false; }",
                        fassung)
        nummer, knopf = _kasten(pg, "#version"), _kasten(pg, "#btn-new")
        leiste = _kasten(pg, "aside")
        assert knopf["x"] >= nummer["x"] + nummer["width"]
        assert knopf["x"] + knopf["width"] <= leiste["x"] + leiste["width"] - 8
        mitte = knopf["y"] + knopf["height"] / 2
        assert nummer["y"] <= mitte <= nummer["y"] + nummer["height"]
        assert knopf["width"] == knopf["height"] == 40 and vorn(pg, "#btn-new")
        pg.click("#btn-new")
        pg.wait_for_selector("body.start")
        assert gesendet(pg, "/api/clear")


def test_the_button_has_a_name_in_both_languages(offen) -> None:
    with seite(offen) as pg:
        for sprache, normal, code in (("de", "Neuer Chat", "Neuer Code-Chat"),
                                      ("en", "New chat", "New code chat")):
            pg.evaluate("s => setSprache(s)", sprache)
            for modus, name in (("normal", normal), ("code", code)):
                pg.evaluate("m => { setMode(m); zeigeChatArt(); }", modus)
                pg.wait_for_function("n => $('#btn-new').title === n", arg=name)
                assert pg.get_by_role("button", name=name, exact=True).first.is_visible()


def test_the_button_on_a_phone(offen) -> None:
    with seite(offen, breite=390) as pg:
        assert pg.is_visible("#btn-new-top") and pg.locator("#btn-new-top svg").count() == 1


# -- Animation ---------------------------------------------------------------------------------

@pytest.mark.parametrize(("stand", "prozent"), [
    ({"phase": "rechnen", "geladen": 3, "gesamt": 8}, 37),
    ({"phase": "laden", "geladen": 2_200_000_000, "gesamt": 8_000_000_000}, 27),
    ({"phase": "rechnen", "geladen": 50, "gesamt": 100, "teil": 2, "teile": 4}, 37),
    ({"phase": "sprechen", "geladen": 2, "gesamt": 5}, 40),
    ({"phase": "rechnen", "geladen": 9, "gesamt": 8}, 100),
    # Nichts Echtes bekannt: lieber keine Zahl.
    ({"phase": "sprechen", "geladen": 0, "gesamt": 1}, None),
    ({"phase": "rechnen", "geladen": 0, "gesamt": 0}, None),
    ({"phase": "vorbereiten", "geladen": 0, "gesamt": 0}, None),
    ({"phase": "start"}, None),
])
def test_the_number_is_the_real_progress(offen, stand, prozent) -> None:
    with seite(offen) as pg:
        _karte(pg, "bild", **stand)
        assert pg.is_visible(".werk-zahl") == (prozent is not None)
        assert pg.get_attribute(".werk", "aria-valuenow") == (
            None if prozent is None else str(prozent))
        if prozent is not None:
            assert pg.inner_text(".werk-zahl") == f"{prozent} %"


@pytest.mark.parametrize("art", ["bild", "bearbeiten", "video", "audio"])
@pytest.mark.parametrize("breite", [320, 1280])
def test_the_water_moves_and_fits(offen, art, breite) -> None:
    with seite(offen, breite=breite) as pg:
        _karte(pg, art, phase="rechnen", geladen=1, gesamt=2)
        pg.wait_for_timeout(300)
        erstes = pg.evaluate("$('.werk canvas').toDataURL()")
        pg.wait_for_timeout(400)
        assert pg.evaluate("$('.werk canvas').toDataURL()") != erstes
        kasten = _kasten(pg, ".werk")
        assert kasten["x"] >= 0 and kasten["x"] + kasten["width"] <= breite
        assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_the_water_rises_with_the_progress(offen) -> None:
    """Ohne Zahl bleibt der Stand, sonst liefe es zwischen zwei Schritten leer."""
    with seite(offen) as pg:
        _karte(pg, "bild", phase="rechnen", geladen=1, gesamt=10)
        pg.wait_for_function("() => karte.pegel > .08")
        pg.evaluate("karte.stand({ art: 'bild', phase: 'rechnen', geladen: 9, gesamt: 10 })")
        pg.wait_for_function("() => karte.pegel > .8")
        pg.evaluate("karte.stand({ art: 'bild', phase: 'vorbereiten', geladen: 0, gesamt: 0 })")
        assert pg.evaluate("karte.anteil") == 0.9


@pytest.mark.parametrize("art", ["bild", "video", "audio"])
@pytest.mark.parametrize(("breite", "schrift"), [(320, 1.6), (1280, 1)])
def test_the_water_never_reaches_the_text(offen, art, breite, schrift) -> None:
    """Heller Text auf hellem Wasser waere nicht zu lesen."""
    with seite(offen, breite=breite) as pg:
        pg.emulate_media(reduced_motion="reduce")  # Den Zeitpunkt bestimmt hier der Test.
        pg.evaluate("s => document.documentElement.style.setProperty('--fs', s)", str(schrift))
        _karte(pg, art, phase="rechnen", geladen=1, gesamt=1)
        nass = pg.evaluate("""() => {
            const c = $(".werk canvas"), text = $(".werk-text"), pinsel = c.getContext("2d");
            const unten = text.offsetTop + text.offsetHeight;
            const hoehe = Math.floor(unten * c.height / c.clientHeight);
            let nass = 0;
            for (let t = 0; t < 60; t += .5){
                karte.male(t);
                nass += pinsel.getImageData(0, 0, c.width, hoehe).data.some(wert => wert);
            }
            return nass;
        }""")
        assert nass == 0
        text, zahl = _kasten(pg, ".werk-text"), _kasten(pg, ".werk-zahl")
        assert text["y"] + text["height"] <= zahl["y"], "Text und Zahl ueberdecken sich nicht"


def test_less_motion_keeps_the_water_still(offen) -> None:
    with seite(offen) as pg:
        pg.emulate_media(reduced_motion="reduce")
        _karte(pg, "bild", phase="rechnen", geladen=1, gesamt=4)
        erstes = pg.evaluate("$('.werk canvas').toDataURL()")
        pg.wait_for_timeout(300)
        assert pg.evaluate("$('.werk canvas').toDataURL()") == erstes
        pg.evaluate("karte.stand({ art: 'bild', phase: 'rechnen', geladen: 3, gesamt: 4 })")
        assert pg.evaluate("$('.werk canvas').toDataURL()") != erstes


@pytest.mark.parametrize("ende", ["fertig", "fehler", "abgerissen", "offen"])
def test_the_card_goes_when_the_work_is_done(offen, ende) -> None:
    """Auch wenn die Verbindung abreisst oder "fertig" ausbleibt: Nichts bleibt haengen."""
    kopf = {"type": "bild", "art": "bild"}
    ereignisse: list[dict[str, Any]] = [
        {"type": "chat", "session_id": "c1"}, {**kopf, "phase": "start", "modell": "Z"},
        {**kopf, "phase": "rechnen", "geladen": 4, "gesamt": 8}]
    if ende in ("fertig", "fehler"):
        ereignisse.append({**kopf, "phase": ende, "modell": "Z", "detail": ""})
    if ende != "abgerissen":
        ereignisse += [{"type": "chunk", "text": "Fertig."}, {"type": "done"}]
    strom = "".join(f"data: {json.dumps(e)}\n\n" for e in ereignisse)
    zaehlen = """window.__karten = 0; new MutationObserver(alle => alle.forEach(e =>
      e.addedNodes.forEach(n => { if (n.classList?.contains("werk")) window.__karten++; })
      )).observe(document, { childList: true, subtree: true });"""
    with seite(offen, vorher=zaehlen) as pg:
        pg.route("**/api/chat", lambda route: route.fulfill(
            status=200, content_type="text/event-stream", headers={"X-Aquaticy-Run": "ab1"},
            body=strom))
        pg.fill("#input", "Erstelle ein Bild")
        pg.press("#input", "Enter")
        pg.wait_for_function("() => window.__karten >= 1")
        pg.wait_for_function("() => !document.querySelector('.werk')")
        assert pg.evaluate("window.__karten") == 1

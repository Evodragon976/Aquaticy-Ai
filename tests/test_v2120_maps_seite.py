"""21.2.0: Die Karte von Aquaticy Maps in der Oberflaeche -- und ihre Adresse im Add-on."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from aquaticy import addons
from aquaticy.config import Settings
from aquaticy.maps import VORGABE
from tests.seite import browser, gesendet, seite

MAPS = f"window.__AQUATICY_MAPS__ = '{VORGABE}';"
KARTE = {"kind": "karte", "title": "Berlin → <b>München</b>", "caption": "Zu Fuß · 136 Stunden",
         "karte": "von=52.5,13.3,Berlin&nach=48.1,11.5,M%C3%BCnchen&art=fuss",
         "seite": "abfahrten=Berlin%20Hbf&nach=Hamburg", "basis": VORGABE}


@pytest.fixture(scope="module")
def offen() -> Iterator[Any]:
    with browser() as chromium:
        yield chromium


def _verlauf(*karten: dict[str, Any]) -> dict[str, Any]:
    return {"/api/open": {"ok": True, "kind": "chat", "mode": "normal", "turns": [
        {"question": "Weg?", "answer": "136 Stunden.", "visuals": list(karten)}]}}


def _auf(pg: Any) -> Any:
    pg.locator(".recent").first.click()
    pg.get_by_text("136 Stunden.", exact=True).wait_for()
    return pg.locator(".result-card.maps")


@pytest.mark.parametrize("breite", [1280, 360])
def test_karte_steht_auch_im_alten_chat(offen: Any, breite: int) -> None:
    with seite(offen, _verlauf(KARTE), vorher=MAPS) as pg:
        karte = _auf(pg)
        pg.set_viewport_size({"width": breite, "height": 800})
        rahmen = karte.locator("iframe")
        quelle = str(rahmen.get_attribute("src"))
        assert quelle.startswith(f"{VORGABE}/karte#von=52.5%2C13.3%2CBerlin&nach=")
        assert "art=fuss" in quelle and "farbe=hell" in quelle and "sprache=de" in quelle
        assert rahmen.get_attribute("sandbox") == "allow-scripts allow-same-origin allow-popups"
        assert rahmen.get_attribute("referrerpolicy") == "no-referrer"
        assert karte.locator(".title").inner_text() == "Berlin → <b>München</b>"  # nur Text
        knopf = karte.get_by_role("link", name="In Aquaticy Maps öffnen")
        assert knopf.get_attribute("href") == f"{VORGABE}/#abfahrten=Berlin+Hbf&nach=Hamburg"
        assert knopf.get_attribute("target") == "_blank"
        assert "noopener" in str(knopf.get_attribute("rel"))
        assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_englisch_und_dunkel(offen: Any) -> None:
    with seite(offen, _verlauf(KARTE), vorher=MAPS) as pg:
        pg.evaluate("themeMode = 'dark'; sprache = 'en'")
        karte = _auf(pg)
        quelle = str(karte.locator("iframe").get_attribute("src"))
        assert "farbe=schwarz" in quelle and "sprache=en" in quelle
        assert karte.get_by_role("link", name="Open in Aquaticy Maps").count() == 1


def test_fremde_adressen_bettet_sie_nie_ein(offen: Any) -> None:
    fremd = [{**KARTE, "basis": b} for b in (
        "javascript:alert(1)", "https://boese.example/weg", "", "http://maps.example")]
    andere = {**KARTE, "basis": "https://maps.example"}  # Adresse gewechselt, Seite noch alt
    with seite(offen, _verlauf(*fremd, andere), vorher=MAPS) as pg:
        karten = _auf(pg)
        assert karten.count() == 1 and pg.locator("iframe").count() == 0
        assert karten.locator("a").get_attribute("href") == (
            "https://maps.example/#abfahrten=Berlin+Hbf&nach=Hamburg")


def test_adresse_im_addon(offen: Any, settings: Settings) -> None:
    eintrag = next(a for a in addons.public_view(settings, True)["addons"] if a["id"] == "maps")
    assert eintrag["installed"] and eintrag["enabled"], "ab Werk an"
    eintrag["adresse"] = "https://maps.example"
    daten = {"ok": True, **addons.public_view(settings, True), "addons": [eintrag]}

    def antwort(anfrage: Any) -> Any:
        if anfrage.method == "GET":
            return daten
        if "falsch" in anfrage.post_data:
            return 400, {"ok": False, "error": "Unter falsch.example läuft kein Aquaticy Maps."}
        return {**daten, "message": "Gespeichert."}

    with seite(offen, {"/api/addons": antwort}, vorher=MAPS) as pg:
        pg.evaluate("document.querySelector('#btn-addons').click()")
        feld = pg.get_by_label("Adresse von Aquaticy Maps")
        feld.wait_for()
        assert feld.input_value() == "https://maps.example"
        feld.fill("falsch.example")
        pg.get_by_role("button", name="Adresse speichern").click()
        pg.get_by_text("Unter falsch.example läuft kein Aquaticy Maps.").first.wait_for()
        assert feld.input_value() == "falsch.example", "zum Verbessern bleibt es stehen"
        pg.get_by_role("button", name="Zurücksetzen").click()
        pg.wait_for_timeout(400)
        assert [g for g in gesendet(pg, "/api/addons") if g] == [
            {"action": "address", "id": "maps", "address": "falsch.example"},
            {"action": "address", "id": "maps", "address": ""}]

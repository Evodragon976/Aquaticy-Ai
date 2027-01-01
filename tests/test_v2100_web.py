"""21.0.0: Bilder und Videos in der Oberflaeche -- Wege des Servers und Verhalten der Seite."""

from __future__ import annotations

import json
import os
import threading
import time
from http.client import HTTPConnection
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import media, unsloth_setup, web
from aquaticy import unsloth_studio as us
from tests.seite import browser, gesendet, seite
from tests.test_web import client, session, web_settings  # noqa: F401
from tests.unsloth_nachbau import BILD, VIDEO, einbauen, mp4, png, rufe, verhalten

nur_mit_sh = pytest.mark.skipif(os.name == "nt", reason="Der Nachbau ist ein sh-Skript")

# -- Der Server ------------------------------------------------------------------------------------


@pytest.fixture
def besitzer(monkeypatch, web_settings):  # noqa: F811
    """Angemeldet als Besitzer, Unsloth (Nachbau) ist eingerichtet."""
    monkeypatch.delenv(unsloth_setup.SCHALTER, raising=False)
    monkeypatch.setattr(web, "host_feature_owner", lambda _sitzung: True)
    monkeypatch.setattr(web, "get_settings", lambda: web_settings)
    web_settings.data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HF_HOME", str(web_settings.data_dir.parent / "hf"))
    einbauen(web_settings.data_dir)
    studio = us.studio(web_settings.data_dir)
    studio.starten()
    yield studio
    studio.vorbereitung.abbrechen()
    studio.stoppen()
    us._studios.clear()


def _json(antwort: tuple[int, bytes]) -> tuple[int, dict[str, Any]]:
    return antwort[0], json.loads(antwort[1])


def test_only_the_owner_sees_and_changes_it(client, monkeypatch) -> None:  # noqa: F811
    gestartet: list[Any] = []
    monkeypatch.setattr(web, "unsloth_tun", lambda *a: gestartet.append(a) or {})
    assert _json(client("GET", "/api/unsloth")) == (200, {"ok": True, "erlaubt": False})
    for aktion in ("einrichten", "waehlen", "entfernen", "abbrechen"):
        status, body = _json(client("POST", "/api/unsloth", {"action": aktion}))
        assert status == 403 and "Besitzer" in body["error"] and "owner" in body["error_en"]
    assert gestartet == []


@nur_mit_sh
def test_the_state_has_everything_the_page_needs(client, besitzer) -> None:  # noqa: F811
    status, stand = _json(client("GET", "/api/unsloth"))
    assert status == 200 and stand["erlaubt"] and stand["einrichtung"]["eingerichtet"]
    assert {m["name"] for m in stand["modelle"]["bild"]} == {
        "Z-Image-Turbo", "Qwen-Image-2.1-Turbo", "FLUX.1-schnell",
        "Krea-2-Turbo", "FLUX.2-dev"}  # 21.1.2: diese beiden haengt Aquaticy selbst an
    assert stand["wahl"] == {"bild": "", "video": "", "bearbeiten": ""}
    assert stand["laden"] == {"laeuft": False}
    assert (stand["gpu"], stand["vram"], stand["video"]) == (
        "NVIDIA GeForce RTX 4070", 11.99, True)
    assert "schluessel" not in json.dumps(stand) and "passwort" not in json.dumps(stand)


@nur_mit_sh
def test_installing_and_the_standard(client, besitzer, web_settings) -> None:  # noqa: F811
    """21.1.4: Zum Standard wird nur, was installiert ist. Das erste wird es von selbst."""
    waehlen = {"action": "waehlen", "art": "bild", "modell": BILD}
    status, body = _json(client("POST", "/api/unsloth", waehlen))
    assert status == 409 and "noch nicht installiert" in body["error"]
    assert not rufe(web_settings.data_dir, "/images/load"), "waehlen laedt nichts mehr"
    status, stand = _json(client("POST", "/api/unsloth", {**waehlen, "action": "laden"}))
    assert status == 200 and stand["wahl"]["bild"] == ""
    ende = time.monotonic() + 15
    while not stand["laden"].get("fertig"):
        assert time.monotonic() < ende
        time.sleep(0.1)
        stand = _json(client("GET", "/api/unsloth"))[1]
    assert stand["wahl"]["bild"] == BILD and stand["wahl"]["video"] == ""
    assert [m["id"] for m in stand["modelle"]["bild"] if m["da"]] == [BILD]
    status, stand = _json(client("POST", "/api/unsloth", {**waehlen, "modell": ""}))
    assert status == 200 and stand["wahl"]["bild"] == ""
    assert _json(client("POST", "/api/unsloth", waehlen))[1]["wahl"]["bild"] == BILD
    status, stand = _json(client("POST", "/api/unsloth", {**waehlen, "action": "loeschen"}))
    assert status == 200 and stand["wahl"]["bild"] == ""
    assert not [m for m in stand["modelle"]["bild"] if m["da"]]


@nur_mit_sh
@pytest.mark.parametrize("daten", [
    {"action": "waehlen", "art": "bild", "modell": "boese/modell"},
    {"action": "waehlen", "art": "bild", "modell": VIDEO},
    {"action": "waehlen", "art": "../x", "modell": BILD}, {"action": "waehlen"},
    {"action": "laden", "art": "bild", "modell": "boese/modell"}, {"action": "laden"},
    {"action": "rm -rf"}, {}, {"action": ["einrichten"]}])
def test_nonsense_is_refused(client, besitzer, daten) -> None:  # noqa: F811
    status, body = _json(client("POST", "/api/unsloth", daten))
    assert status == 409 and body["ok"] is False and body["error"]
    assert body["error_en"] and body["error_en"] != body["error"], "die Seite gibt es auf Englisch"
    assert besitzer.wahl("bild") == "" and not besitzer.vorbereitung.zustand()["laeuft"]


@nur_mit_sh
def test_cancel_stops_a_download(client, besitzer, web_settings) -> None:  # noqa: F811
    verhalten(web_settings.data_dir, ladezeit=60)
    client("POST", "/api/unsloth", {"action": "laden", "art": "bild", "modell": BILD})
    status, stand = _json(client("POST", "/api/unsloth", {"action": "abbrechen"}))
    assert status == 200 and stand["laden"] == {"laeuft": False}


@nur_mit_sh
def test_updating_closes_studio_first(client, besitzer, monkeypatch) -> None:  # noqa: F811
    gestartet: list[Any] = []
    monkeypatch.setattr(unsloth_setup, "hindernis", lambda *a, **k: "")
    monkeypatch.setattr(unsloth_setup, "im_hintergrund", gestartet.append)
    assert client("POST", "/api/unsloth", {"action": "einrichten"})[0] == 200
    assert len(gestartet) == 1 and not besitzer.laeuft()
    monkeypatch.setattr(unsloth_setup, "hindernis", lambda *a, **k: "Es fehlt: curl.")
    status, body = _json(client("POST", "/api/unsloth", {"action": "einrichten"}))
    assert status == 409 and body["error"] == "Es fehlt: curl." and len(gestartet) == 1


@nur_mit_sh
@pytest.mark.parametrize("aktion", ["einrichten", "entfernen"])
def test_a_running_image_comes_first(client, besitzer, web_settings, monkeypatch,  # noqa: F811
                                     aktion) -> None:
    """Sonst waere das Bild, auf das jemand gerade wartet, mittendrin weg."""
    monkeypatch.setattr(unsloth_setup, "hindernis", lambda *a, **k: "")
    monkeypatch.setattr(unsloth_setup, "im_hintergrund", lambda *a: pytest.fail("zu frueh"))
    echt = besitzer._arbeit.acquire
    monkeypatch.setattr(besitzer, "_arbeit", SimpleNamespace(
        acquire=lambda timeout: echt(timeout=min(timeout, 0.3)), release=besitzer._arbeit.release))
    verhalten(web_settings.data_dir, rechenzeit=1.6)
    fertig: list[us.Werk] = []
    faden = threading.Thread(target=lambda: fertig.append(besitzer.bild("ein Fuchs", BILD)))
    faden.start()
    ende = time.monotonic() + 10
    while not rufe(web_settings.data_dir, "/images/generate") and time.monotonic() < ende:
        time.sleep(0.02)
    status, body = _json(client("POST", "/api/unsloth", {"action": aktion}))
    assert status == 409 and "arbeitet noch" in body["error"]
    assert body["error_en"].startswith("Unsloth Studio is still working")
    faden.join(20)
    assert len(fertig) == 1 and besitzer.laeuft()


@nur_mit_sh
def test_nothing_new_starts_while_it_is_updated(besitzer) -> None:
    """Zwischen "Studio beenden" und dem Beginn der Einrichtung darf kein Bild anfangen."""
    with besitzer.ruhe():
        assert not besitzer.laeuft()
        faden = threading.Thread(target=lambda: besitzer.vorbereiten("bild", BILD))
        faden.start()
        faden.join(0.6)
        assert faden.is_alive() and not besitzer.laeuft()
    faden.join(20)
    assert besitzer.laeuft()


@nur_mit_sh
def test_removing_and_the_switch(client, besitzer, web_settings, monkeypatch) -> None:  # noqa: F811
    status, stand = _json(client("POST", "/api/unsloth", {"action": "entfernen"}))
    assert status == 200 and stand["einrichtung"]["entfernt"]
    assert stand["modelle"] == {"bild": [], "video": [], "bearbeiten": []}
    assert not (web_settings.data_dir / "unsloth" / "studio").exists()
    monkeypatch.setenv(unsloth_setup.SCHALTER, "0")
    status, body = _json(client("POST", "/api/unsloth", {"action": "einrichten"}))
    assert status == 409 and "AQUATICY_UNSLOTH=0" in body["error"]


# -- Bilder und Videos ausliefern ------------------------------------------------------------------


def _hole(port: int, kennung: str, bereich: str = "") -> tuple[int, dict[str, str], bytes]:
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", f"/api/media?id={kennung}", headers={"Range": bereich} if bereich else {})
    antwort = conn.getresponse()
    inhalt = antwort.read()
    conn.close()
    return antwort.status, dict(antwort.getheaders()), inhalt


@pytest.fixture
def film(web_settings) -> str:  # noqa: F811
    web_settings.data_dir.mkdir(parents=True, exist_ok=True)
    return media.save_ai_media(web_settings.data_dir, mp4(), "video/mp4")[0]


@pytest.fixture
def ganz(film, web_settings) -> bytes:  # noqa: F811
    return media.load_snapshot(web_settings.data_dir, film)[0]


def test_a_video_plays_as_a_whole(client, film, ganz) -> None:  # noqa: F811
    status, kopf, inhalt = _hole(client.port, film)
    assert (status, inhalt) == (200, ganz) and len(ganz) > len(mp4())
    assert kopf["Content-Type"] == "video/mp4" and kopf["Accept-Ranges"] == "bytes"
    assert kopf["X-Content-Type-Options"] == "nosniff" and kopf["Cache-Control"] == "no-store"


@pytest.mark.parametrize(("bereich", "stueck"), [
    ("bytes=0-3", slice(0, 4)), ("bytes=10-", slice(10, None)), ("bytes=-5", slice(-5, None)),
    ("bytes=4-999999", slice(4, None)), ("bytes=0-", slice(0, None)),
    ("bytes=-999999", slice(0, None))])
def test_a_video_plays_in_pieces(client, film, ganz, bereich, stueck) -> None:  # noqa: F811
    """Safari fragt immer nach Stuecken und spielt sonst nichts ab."""
    status, kopf, inhalt = _hole(client.port, film, bereich)
    assert status == 206 and inhalt == ganz[stueck]
    anfang = ganz.index(inhalt) if len(inhalt) > 8 else (stueck.start or 0) % len(ganz)
    assert kopf["Content-Range"] == f"bytes {anfang}-{anfang + len(inhalt) - 1}/{len(ganz)}"
    assert kopf["Content-Length"] == str(len(inhalt))


@pytest.mark.parametrize(("bereich", "status"), [
    ("bytes=999999-", 416), ("bytes=5-2", 416), ("bytes=-0", 416), ("bytes=-", 200),
    ("bytes=a-b", 200), ("bytes=0-1,4-5", 200), ("items=0-1", 200), ("bytes=" + "9" * 40, 200)])
def test_strange_ranges_do_no_harm(client, film, bereich, status) -> None:  # noqa: F811
    assert _hole(client.port, film, bereich)[0] == status


def test_images_are_served_as_before(client, web_settings) -> None:  # noqa: F811
    web_settings.data_dir.mkdir(parents=True, exist_ok=True)
    kennung, _ = media.save_ai_media(web_settings.data_dir, png(20, 10), "image/png")
    status, kopf, inhalt = _hole(client.port, kennung, "bytes=0-3")
    assert status == 200 and kopf["Content-Type"] == "image/png" and inhalt[:4] == b"\x89PNG"


# -- Die Seite -------------------------------------------------------------------------------------

EINGERICHTET = {"an": True, "eingerichtet": True, "version": "2026.12.18", "laeuft": False,
                "schritt": "", "seit": 0, "fehler": "", "entfernt": False, "hindernis": ""}
LEER = {**EINGERICHTET, "eingerichtet": False, "version": ""}
MODELLE = {"bild": [{"id": BILD, "art": "bild", "name": "Z-Image-Turbo", "empfohlen": True},
                    {"id": "unsloth/FLUX.1-schnell-GGUF", "art": "bild", "name": "FLUX.1-schnell"}],
           "video": [{"id": VIDEO, "art": "video", "name": "Wan2.2-TI2V-5B", "empfohlen": True}]}


def _stand(einrichtung: dict[str, Any] | None = None, **werte: Any) -> dict[str, Any]:
    return {"ok": True, "erlaubt": True, "einrichtung": einrichtung or EINGERICHTET,
            "modelle": MODELLE, "wahl": {"bild": "", "video": ""}, "laden": {"laeuft": False},
            "gpu": "NVIDIA GeForce RTX 4070", "vram": 11.99, "beschleunigt": True, "video": True,
            **werte}


@pytest.fixture(scope="module")
def offen():
    with browser() as eins:
        yield eins


def _oeffnen(pg: Any) -> None:
    pg.click("#btn-model")
    pg.click("#btn-medien")
    pg.wait_for_selector("#modelbox.open")


@pytest.mark.parametrize(("stand", "text", "knoepfe", "gesperrt"), [
    (_stand(), "Unsloth Studio 2026.12.18 ist bereit. NVIDIA GeForce RTX 4070, 12 GB.",
     ["Unsloth entfernen", "Unsloth aktualisieren"], (False, False)),
    (_stand(beschleunigt=False, video=False, gpu="", vram=0),
     "Aquaticy findet keine Grafikkarte. Ein Bild dauert dann mehrere Minuten.",
     ["Unsloth entfernen", "Unsloth aktualisieren"], (False, True)),
    (_stand(LEER), "Unsloth Studio ist noch nicht eingerichtet.", ["Jetzt einrichten"],
     (True, True)),
    (_stand({**LEER, "entfernt": True}), "Unsloth Studio ist entfernt.", ["Jetzt einrichten"],
     (True, True)),
    (_stand({**LEER, "fehler": "unsloth.ai ist nicht erreichbar."}),
     "unsloth.ai ist nicht erreichbar.", ["Noch einmal versuchen"], (True, True)),
    (_stand({**LEER, "hindernis": "Es fehlt: curl."}), "Es fehlt: curl.", [], (True, True)),
    (_stand({**LEER, "an": False}), "Abgeschaltet mit AQUATICY_UNSLOTH=0.", [], (True, True)),
    (_stand({**LEER, "laeuft": True, "schritt": "Lade Unsloth …"}),
     "Aquaticy richtet Unsloth Studio ein. Das dauert einige Minuten.\nLade Unsloth …",
     ["Abbrechen"], (True, True)),
    (_stand(laden={"laeuft": False, "art": "bild", "modell": BILD, "fehler": "Zu wenig Platz."}),
     "Zu wenig Platz.", ["Unsloth entfernen", "Noch einmal versuchen", "Unsloth aktualisieren"],
     (False, False)),
    # Ein Aktualisieren ist gescheitert. Vorher stand da nur "ist bereit".
    (_stand({**EINGERICHTET, "fehler": "Das Aktualisieren ist gescheitert."}),
     "Das Aktualisieren ist gescheitert.", ["Unsloth entfernen", "Unsloth aktualisieren"],
     (False, False)),
    (_stand({**EINGERICHTET, "fehler": "Das Aktualisieren ist gescheitert."},
            laden={"laeuft": True, "art": "bild", "modell": BILD, "phase": "suchen"}),
     "Z-Image-Turbo: sucht das Modell", ["Abbrechen"], (False, False)),
    (_stand(laden={"laeuft": False, "art": "bild", "modell": BILD, "fertig": True,
                   "hinweis": "Die Grafikkarte rechnet nicht mit."}),
     "Z-Image-Turbo ist installiert. Die Grafikkarte rechnet nicht mit.",
     ["Unsloth entfernen", "Unsloth aktualisieren"], (False, False)),
])
def test_every_state_is_shown(offen, stand, text, knoepfe, gesperrt) -> None:
    with seite(offen, {"/api/unsloth": stand}) as pg:
        _oeffnen(pg)
        pg.wait_for_function("() => document.querySelector('#medien-stand').textContent !== ''")
        assert pg.inner_text("#medien-stand") == text
        assert pg.locator("#sec-medien .actions button:visible").all_inner_texts() == knoepfe
        assert tuple(pg.evaluate("""a => $("#medien-liste").hidden || [
            ...document.querySelectorAll(`#medien-liste [data-art=${a}]`)].every(k => k.disabled)
            """, art) for art in ("bild", "video")) == gesperrt


def test_others_do_not_see_the_section(offen) -> None:
    with seite(offen, {"/api/unsloth": {"ok": True, "erlaubt": False}}) as pg:
        _oeffnen(pg)
        pg.wait_for_timeout(300)
        assert not pg.is_visible("#sec-medien")


def test_installing_shows_the_download(offen) -> None:
    laedt = {"laeuft": True, "art": "bild", "modell": BILD, "phase": "laden",
             "geladen": 2_500_000_000, "gesamt": 10_000_000_000}
    da = {**MODELLE, "bild": [{**MODELLE["bild"][0], "da": True}, MODELLE["bild"][1]]}
    staende = [_stand(laden=laedt), _stand(wahl={"bild": BILD, "video": ""}, modelle=da, laden={
        "laeuft": False, "art": "bild", "modell": BILD, "fertig": True})]

    bestellt: list[Any] = []  # Die Seite fragt seit 21.3.4 schon beim Start einmal nach.

    def antwort(anfrage: Any) -> Any:
        if anfrage.method == "POST":
            bestellt.append(anfrage.post_data)
            return staende[0]
        return staende[1] if bestellt else _stand()

    with seite(offen, {"/api/unsloth": antwort}) as pg:
        _oeffnen(pg)
        pg.click(f'[data-tun=laden][data-modell="{BILD}"]')
        pg.wait_for_selector("#medien-lauf:not([hidden])")
        assert pg.inner_text("#medien-stand") == "Z-Image-Turbo: lädt 2,5 von 10,0 GB"
        assert pg.evaluate("document.querySelector('#medien-lauf span').style.width") == "25%"
        pg.wait_for_selector("#medien-stand.ok")
        assert pg.inner_text("#medien-stand") == "Z-Image-Turbo ist installiert."
        assert [i for i in gesendet(pg, "/api/unsloth") if i] == [
            {"action": "laden", "art": "bild", "modell": BILD}]
        assert pg.inner_text("#medien-liste .marke") == "Standard"


def test_the_last_click_counts(offen) -> None:
    """Zwei schnelle Klicks auf "Als Standard": Eine spaete Antwort sprang auf den ersten zurueck,
    und der Fokus war weg."""
    da = {"bild": [{**m, "da": True} for m in MODELLE["bild"]]}

    def antwort(anfrage: Any) -> Any:
        if anfrage.method != "POST":
            return _stand(modelle=da)
        modell = anfrage.post_data_json["modell"]
        if modell == BILD:  # Die erste Antwort trifft erst nach der zweiten ein.
            pg.wait_for_timeout(400)
        return _stand(modelle=da, wahl={"bild": modell, "video": ""})

    with seite(offen, {"/api/unsloth": antwort}) as pg:
        _oeffnen(pg)
        pg.wait_for_function("() => document.activeElement.dataset.tun === 'waehlen'")
        pg.evaluate("""() => { const alle = document.querySelectorAll("[data-tun=waehlen]");
            alle[0].click(); alle[1].focus(); alle[1].click(); }""")
        pg.wait_for_selector("#medien-liste .marke")
        pg.wait_for_timeout(600)
        zeile = "li:has(.marke)"
        assert pg.inner_text(f"#medien-liste {zeile} b") == "FLUX.1-schnell"
        assert pg.evaluate("document.activeElement.dataset.modell") == "unsloth/FLUX.1-schnell-GGUF"


def test_the_focus_stays_in_the_section(offen) -> None:
    laeuft = _stand({**LEER, "laeuft": True, "schritt": "Startet …"})
    with seite(offen, {"/api/unsloth": lambda a: laeuft if a.method == "POST" else _stand(LEER)
                       }) as pg:
        _oeffnen(pg)
        pg.wait_for_function("() => document.activeElement.id === 'medien-los'")
        pg.tabelle["/api/unsloth"] = laeuft
        pg.keyboard.press("Enter")  # "Jetzt einrichten" verschwindet, "Abbrechen" erscheint
        pg.wait_for_function("() => document.activeElement.id === 'medien-stopp'")


def test_an_error_stays_visible(offen) -> None:
    def antwort(anfrage: Any) -> Any:
        return (409, {"ok": False, "error": "Dieses Modell kennt Unsloth Studio nicht."}) \
            if anfrage.method == "POST" else _stand()

    with seite(offen, {"/api/unsloth": antwort}) as pg:
        _oeffnen(pg)
        pg.click(f'[data-tun=laden][data-modell="{VIDEO}"]')
        pg.wait_for_selector("#medien-stand.bad")
        assert pg.inner_text("#medien-stand") == "Dieses Modell kennt Unsloth Studio nicht."
        assert pg.inner_text(f'[data-tun=laden][data-modell="{VIDEO}"]') == "Installieren"


def test_the_page_only_asks_while_something_happens(offen) -> None:
    laeuft = _stand({**LEER, "laeuft": True, "schritt": "Lade Unsloth …"})
    with seite(offen, {"/api/unsloth": _stand()}) as pg:
        _oeffnen(pg)
        pg.wait_for_timeout(700)
        ruhig = len(gesendet(pg, "/api/unsloth"))
        assert ruhig <= 3, "einmal beim Start (21.3.4), dann beim Oeffnen"
        pg.wait_for_timeout(2200)
        assert len(gesendet(pg, "/api/unsloth")) == ruhig, "nichts laeuft: keine Nachfragen"
        pg.tabelle["/api/unsloth"] = laeuft
        pg.click("#medien-los")
        pg.wait_for_timeout(3500)
        assert len(gesendet(pg, "/api/unsloth")) >= ruhig + 3
        pg.click("#model-close")
        pg.wait_for_timeout(500)
        zu = len(gesendet(pg, "/api/unsloth"))
        pg.wait_for_timeout(2500)
        assert len(gesendet(pg, "/api/unsloth")) == zu, "Fenster zu: Ruhe"


def test_a_short_outage_does_not_stop_the_display(offen) -> None:
    laeuft = _stand({**LEER, "laeuft": True, "schritt": "Lade Unsloth …"})
    with seite(offen, {"/api/unsloth": laeuft}) as pg:
        _oeffnen(pg)
        pg.wait_for_function("() => document.querySelector('#medien-stand').textContent !== ''")
        pg.tabelle["/api/unsloth"] = "weg"
        pg.wait_for_timeout(2000)
        pg.tabelle["/api/unsloth"] = _stand()
        pg.wait_for_function(
            "() => document.querySelector('#medien-stand').textContent.includes('ist bereit')")


def test_removing_asks_first(offen) -> None:
    with seite(offen, {"/api/unsloth": _stand()}) as pg:
        _oeffnen(pg)
        pg.click("#medien-weg")
        pg.click("#guard-cancel")
        pg.wait_for_timeout(300)
        assert not [i for i in gesendet(pg, "/api/unsloth") if i]
        pg.click("#medien-weg")
        pg.click("#guard-ok")
        pg.wait_for_timeout(300)
        assert [i for i in gesendet(pg, "/api/unsloth") if i] == [{"action": "entfernen"}]


def test_an_opened_chat_shows_image_and_video(offen) -> None:
    def karte(nummer: int, ende: str, art: str) -> dict[str, str]:
        return {"kind": "erstellt", "media_id": f"1767000000{nummer:03d}-{'a' * 16}-ki.{ende}",
                "mime_type": art, "title": f"KI ({nummer})", "caption": "a red fox"}

    runden = [{"question": "Erstelle", "answer": "Da.", "visuals": [
        karte(1, "png", "image/png"), karte(2, "mp4", "video/mp4"),
        {**karte(3, "mp4", "video/mp4"), "media_id": "../../etc/passwd"}]}]
    with seite(offen, {"/api/open": {"ok": True, "kind": "chat", "mode": "normal",
                                     "turns": runden}}) as pg:
        pg.click(".recent .name >> nth=0")
        pg.wait_for_selector(".result-card.erstellt", state="attached")
        assert pg.locator(".result-card.erstellt").count() == 2, "nur eigene Dateien"
        assert pg.locator(".result-card.erstellt video").count() == 1
        film = pg.locator(".result-card.erstellt video")
        assert film.get_attribute("src") == \
            f"/api/media?id=1767000000002-{'a' * 16}-ki.mp4"
        assert film.get_attribute("controls") is not None
        assert film.get_attribute("autoplay") is None
        assert pg.locator(".holen").last.get_attribute("download") == "aquaticy-video.mp4"


@pytest.mark.parametrize(("stand", "text"), [
    (_stand(), "Unsloth Studio 2026.12.18 is ready. NVIDIA GeForce RTX 4070, 12 GB."),
    (_stand(LEER), "Unsloth Studio is not set up yet."),
    (_stand({**LEER, "entfernt": True}), "Unsloth Studio is removed."),
    (_stand({**LEER, "an": False}), "Switched off with AQUATICY_UNSLOTH=0."),
    (_stand({**LEER, "hindernis": "Es fehlt: curl.", "hindernis_en": "curl is missing."}),
     "curl is missing."),
    (_stand({**LEER, "fehler": "Abgebrochen.", "fehler_en": "Cancelled."}), "Cancelled."),
    (_stand({**LEER, "laeuft": True, "schritt": "Lade Node …", "schritt_en": "Downloading Node …"}),
     "Aquaticy is setting up Unsloth Studio. This takes a few minutes.\nDownloading Node …"),
    (_stand(laden={"laeuft": True, "art": "video", "modell": VIDEO, "phase": "laden",
                   "geladen": 1_500_000_000, "gesamt": 5_000_000_000}),
     "Wan2.2-TI2V-5B: downloads 1.5 of 5.0 GB"),
    (_stand(laden={"laeuft": False, "fehler": "Zu wenig Platz.", "fehler_en": "Not enough space."}),
     "Not enough space."),
])
def test_english_has_every_text(offen, stand, text) -> None:
    with seite(offen, {"/api/unsloth": stand}) as pg:
        pg.evaluate("setSprache('en')")
        _oeffnen(pg)
        pg.wait_for_function("() => document.querySelector('#medien-stand').textContent !== ''")
        assert pg.inner_text("#medien-stand") == text
        alles = pg.inner_text("#sec-medien")
        assert "Aquaticy creates images and videos" in alles
        assert ("For images" in alles) == stand["einrichtung"]["eingerichtet"]
        for deutsch in ("Modell", "Bilder", "Wähle", "empfohlen", "entfernen", "bereit", "Jetzt",
                        "Aus", "Abbrechen", "ü", "ö", "ä"):
            assert deutsch not in alles, deutsch


def test_changing_the_language_repaints_the_open_window(offen) -> None:
    with seite(offen, {"/api/unsloth": _stand()}) as pg:
        _oeffnen(pg)
        pg.wait_for_function("() => $('#medien-stand').textContent.includes('ist bereit')")
        pg.evaluate("setSprache('en')")
        pg.wait_for_function("() => $('#medien-stand').textContent.includes('is ready')")
        assert "recommended" in pg.inner_text("#medien-liste")
        pg.evaluate("setSprache('de')")
        pg.wait_for_function("() => $('#medien-stand').textContent.includes('ist bereit')")
        assert "empfohlen" in pg.inner_text("#medien-liste")


@pytest.mark.parametrize("sprache", ["de", "en"])
def test_a_screen_reader_hears_news_only_once(offen, sprache) -> None:
    """Die Seite fragt alle 1,5 Sekunden nach. Unveraendert heisst: nichts neu schreiben."""
    laeuft = _stand({**LEER, "laeuft": True, "schritt": "Lade Node …",
                     "schritt_en": "Downloading Node …"})
    with seite(offen, {"/api/unsloth": laeuft}) as pg:
        pg.evaluate(f"setSprache('{sprache}')")
        _oeffnen(pg)
        pg.wait_for_function("() => $('#medien-stand').children.length === 2")
        pg.evaluate("""() => { window.__neu = 0;
            new MutationObserver(e => window.__neu += e.length)
            .observe($("#medien-stand"), { childList: true, subtree: true, characterData: true });
          }""")
        vorher = len(gesendet(pg, "/api/unsloth"))
        pg.wait_for_timeout(3500)
        assert len(gesendet(pg, "/api/unsloth")) >= vorher + 2
        assert pg.evaluate("window.__neu") == 0
        assert pg.get_attribute("#medien-stand", "aria-live") == "polite"


# -- Waehrend das Bild entsteht --------------------------------------------------------------------

ID = f"1767000000001-{'a' * 16}-ki"
MITLESEN = """window.__texte = []; new MutationObserver(alle => alle.forEach(e =>
  e.addedNodes.forEach(n => window.__texte.push(n.textContent)))).observe(
  document, { childList: true, subtree: true });"""


def _antwort(pg: Any, ereignisse: list[dict[str, Any]], frage: str = "Erstelle ein Bild") -> None:
    strom = "".join(f"data: {json.dumps(e)}\n\n" for e in (
        {"type": "chat", "session_id": "c1"}, *ereignisse))
    pg.route("**/api/chat", lambda route: route.fulfill(
        status=200, content_type="text/event-stream", headers={"X-Aquaticy-Run": "ab1"},
        body=strom))
    pg.fill("#input", frage)
    pg.press("#input", "Enter")


@pytest.mark.parametrize("sprache", ["de", "en"])
def test_the_chat_shows_progress_and_then_the_image(offen, sprache) -> None:
    """Vorher brach die Seite hier ab: Die Karte fehlte, und vom Fortschritt war nichts zu sehen."""
    bild = {"kind": "erstellt", "media_id": ID + ".png", "mime_type": "image/png",
            "title": "KI-Bild (Z-Image-Turbo)", "caption": "a red fox"}
    modell = {"type": "bild", "art": "bild"}
    with seite(offen, vorher=MITLESEN) as pg:
        pg.evaluate(f"setSprache('{sprache}')")
        _antwort(pg, [
            {**modell, "phase": "start", "modell": "Z-Image-Turbo", "detail": "a red fox"},
            {**modell, "phase": "laden", "geladen": 2_200_000_000, "gesamt": 8_000_000_000},
            {**modell, "phase": "rechnen", "geladen": 4, "gesamt": 8},
            {**modell, "phase": "fertig", "modell": "Z-Image-Turbo", "media_id": ID + ".png"},
            {"type": "chunk", "text": "Hier ist dein Bild."}, {"type": "done", "visuals": [bild]}])
        pg.wait_for_selector(".result-card.erstellt", state="attached")
        texte = pg.evaluate("window.__texte")
        erwartet = {"de": ("lädt 2,2 von 8,0 GB", "Schritt 4 von 8", "Bild erstellen · Schritt 4"),
                    "en": ("downloads 2.2 of 8.0 GB", "step 4 of 8",
                           "Creating an image · step 4")}[sprache]
        for teil in erwartet:
            assert any(teil in t for t in texte), teil
        text = pg.inner_text(".result-card.erstellt")
        for teil in (("Bild (Z-Image-Turbo)", "a red fox", "Herunterladen") if sprache == "de" else
                     ("Bild (Z-Image-Turbo)", "a red fox", "Download")):
            assert teil in text
        assert "KI" not in text and "AI" not in text, "21.1.4: Wer es bestellt hat, weiss es"
        assert "Hier ist dein Bild." in pg.inner_text("#thread")


@pytest.mark.parametrize(("sprache", "text"), [
    ("de", "Unsloth Studio startet nicht."), ("en", "Unsloth Studio does not start.")])
def test_the_chat_shows_what_went_wrong(offen, sprache, text) -> None:
    with seite(offen, vorher=MITLESEN) as pg:
        pg.evaluate(f"setSprache('{sprache}')")
        _antwort(pg, [
            {"type": "bild", "art": "video", "phase": "start", "modell": "Wan", "detail": "x"},
            {"type": "bild", "art": "video", "phase": "fehler",
             "detail": "Unsloth Studio startet nicht.",
             "detail_en": "Unsloth Studio does not start."},
            {"type": "chunk", "text": "Das ging nicht."}, {"type": "done"}])
        pg.wait_for_function("() => $('#thread').textContent.includes('Das ging nicht.')")
        assert text in pg.evaluate("window.__texte")
        assert pg.locator(".result-card").count() == 0

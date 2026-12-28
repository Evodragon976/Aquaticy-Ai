"""20.2.5: Funde in Teilen, die es nur in Aquaticy gibt (Heimnetz, virtual machine, Add-ons)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import pytest

from aquaticy import autoort, secure_pro, web
from aquaticy import sandbox as werkstatt
from tests.test_addons import _sitzung
from tests.test_v1500 import NETZ, owner  # noqa: F401
from tests.test_web import encode, port, raw_request, session, web_settings  # noqa: F401


def test_the_gauges_show_german_numbers() -> None:
    stand = {"cpu": {"percent": 12.5, "cores": 8, "load": 0.52},
             "memory": {"percent": 50, "used_gb": 7.9, "total_gb": 15.6},
             "disk": {"percent": 10, "free_gb": 120.4, "total_gb": 250.0},
             "gpu": {"name": "RTX", "percent": 3, "used_gb": 3.5, "total_gb": 24.0},
             "storage": {"used_mb": 3.1, "limit_mb": 400, "entries": 1, "percent": 1}}
    texte = " | ".join(f"{a['value']} {a['sub']}" for a in web.system_gauges(stand))
    assert "." not in texte and "7,9 GB von 15,6 GB" in texte and "1 Notiz" in texte
    assert "1 Notizen" not in texte


def test_two_photos_with_the_same_name_both_reach_the_machine(
        session: web.ChatSession, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """Fotos vom iPhone heissen alle "image.jpg": Das zweite ueberschrieb das erste."""
    gelegt: dict[str, bytes] = {}

    def ablegen(pfad: str, daten: bytes) -> dict[str, Any]:
        gelegt[pfad] = daten
        return {"written": pfad}

    monkeypatch.setattr(werkstatt, "shared", lambda _s: SimpleNamespace(put_bytes=ablegen))
    monkeypatch.setattr(session, "_one_attachment", lambda agent, name, data: f"[{name}]")
    text = session.attachments_text(None, [
        {"name": "image.jpg", "data": encode(b"eins")},
        {"name": "Image.JPG", "data": encode(b"zwei")},
        {"name": "image.jpg", "data": encode(b"drei")}], lambda *a: None, workshop=True)
    assert sorted(gelegt.values()) == [b"drei", b"eins", b"zwei"]
    assert "eingang/image.jpg" in text and "eingang/image-3.jpg" in text


@pytest.mark.parametrize(("befehl", "erwartet"), [
    ("Status?", "Secure Pro ist an."), ("Status!", "Secure Pro ist an."),
    ("?", "Secure Pro ist an."), ("Stand der Dinge", "Secure Pro ist an."),
    ("Hilfe", "Schreib: Secure Pro Status")])
def test_secure_pro_understands_an_order_with_a_question_mark(
        owner, befehl, erwartet) -> None:  # noqa: F811
    sitzung, settings = owner
    secure_pro.configure(settings.data_dir, NETZ)
    secure_pro.set_options(settings.data_dir, {"messenger": True})
    assert web._secure_command(befehl)
    antwort = web.secure_messenger_order(sitzung, befehl, f"Secure Pro {befehl}")
    assert erwartet in antwort and "kenne ich nicht" not in antwort


def test_releasing_the_network_keeps_the_router(owner, monkeypatch) -> None:  # noqa: F811
    sitzung, settings = owner
    monkeypatch.setattr(web, "SECURE_WATCHER", None)
    netz, drin = NETZ, NETZ.rsplit(".", 1)[0] + ".1"
    secure_pro.configure(settings.data_dir, netz, router=drin)
    auftrag = {"action": "configure", "enabled": True, "consent": True, "subnet": netz}
    antwort, status = web.feature_action(sitzung, auftrag)
    assert status == 200 and antwort["router"] == drin
    # Ein anderes Netz: Der alte Router gehoert nicht mehr dazu.
    antwort, status = web.feature_action(sitzung, {**auftrag, "subnet": "10.77.0.0/24"})
    assert status == 200 and antwort["router"] == ""


def test_an_addon_waits_while_another_chat_uses_the_machine(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Alle Chats teilen sich die virtual machine. Geprueft wurde nur der eigene Chat."""
    sitzung = _sitzung(tmp_path, monkeypatch, "ultra")
    anderer = web.ChatSession(sitzung.account, sitzung.profile)
    anderer._owner = sitzung
    monkeypatch.setattr(anderer, "chat_id", lambda: "1700000000-0123abcd")
    sitzung._chat_sessions["1700000000-0123abcd"] = anderer
    neu_gebaut: list[bool] = []
    monkeypatch.setattr(sitzung, "reload", lambda workshop=False, **k: neu_gebaut.append(workshop))
    anderer._lock.acquire()
    try:
        antwort, status = web.addon_action({"action": "disable", "id": "whatsapp"})
    finally:
        anderer._lock.release()
    assert status == 409 and "muss dafür neu starten" in antwort["error"]
    assert neu_gebaut == []


def test_a_file_with_a_cyrillic_name_can_be_downloaded(
        port: int, session: web.ChatSession, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """Kopfzeilen koennen nur Latin-1: Der Download brach vor dem ersten Byte ab."""
    monkeypatch.setattr(werkstatt, "shared", lambda _s: SimpleNamespace(
        alive=True, get_bytes=lambda pfad: b"inhalt"))
    weg = "/api/werkstatt/datei?path=" + quote("/work/отчёт 2026.pdf")
    status, kopf, inhalt = raw_request(port, "GET", weg)
    assert status == 200 and inhalt == b"inhalt"
    art = kopf["Content-Disposition"]
    assert art.startswith('attachment; filename="') and art.endswith(
        "filename*=UTF-8''%D0%BE%D1%82%D1%87%D1%91%D1%82%202026.pdf")


def test_a_page_with_many_pictures_is_not_looked_up_name_by_name(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """80 Bilder auf 80 Domains mit langsamem DNS: Das dauerte bis zu 160 Sekunden."""
    from selectolax.parser import HTMLParser

    from aquaticy import netguard
    from aquaticy.fetch import Fetcher

    gefragt: list[str] = []
    monkeypatch.setattr(netguard, "_host_check",
                        lambda host, _port=None: gefragt.append(host) or ("", False))
    seite = "".join(f'<img src="https://h{i}.example/cam{i}.jpg">' for i in range(70))
    seite += '<img src="http://127.0.0.1/a.jpg"><img src="http://0x7f.1/b.jpg">'
    seite += '<img src="http://router.lan/c.jpg"><img src="ftp://x.example/d.jpg">'
    bilder = Fetcher._bild_kandidaten(HTMLParser(seite), "https://c.example/")
    assert gefragt == [] and len(bilder) == 70
    assert all(".example/cam" in b for b in bilder)


# -- Standard-Ort: nur echte Orte ----------------------------------------------------------------


@pytest.mark.parametrize("satz", [
    "Zeig mir Nachrichten in Kurzform", "Jobs in Teilzeit", "Jobs im Homeoffice",
    "Suche Jobs im Marketing", "Suche ein Hotel in Strandnähe", "Such Schuhe in Größe 42",
    "Zeig mir das in Tabellenform", "Gibt es Filme in Originalfassung"])
def test_these_words_never_become_the_default_place(satz: str, tmp_path: Path) -> None:
    aktuell = {"lang": "de", "country": "de", "location": ""}
    for _ in range(4):
        assert autoort.lernen(tmp_path, satz, aktuell) == []


@pytest.mark.parametrize("satz,ort", [
    ("Wetter in Köln Freitag", "Köln"), ("Finde Hotels in Hamburg Nähe Bahnhof", "Hamburg"),
    ("Apotheken in Bonn Notdienst", "Bonn")])
def test_the_place_ends_where_it_ends(satz: str, ort: str) -> None:
    assert autoort.orte_in(satz) == [ort]


@pytest.mark.parametrize("satz,ort", [
    ("Wetter im Allgäu", "Allgäu"), ("Events in Berlin Mitte", "Berlin Mitte"),
    ("Wetter in Melsungen", "Melsungen"), ("Hotels in Frankfurt am Main", "Frankfurt am Main"),
    ("Restaurants in San Francisco", "San Francisco"), ("Pizza in Essen", "Essen")])
def test_counterpart_real_places_still_count(satz: str, ort: str) -> None:
    assert autoort.orte_in(satz) == [ort]


# -- Zuhause und Lager: nur, was wirklich dort steht ---------------------------------------------


@pytest.mark.parametrize("frage", [
    "Mach mir Vorschläge für eine Lichterkette auf dem Balkon", "Set up a fan page for my band",
    "Stell mir den Fernseher Samsung QLED vor", "Turn this photo into fan art",
    "Machst du mir ein Gedicht über eine Lampe", "Mach ein Bild von einer Lampe",
    "Machen Ventilatoren krank?", "Stellt Bosch Heizungen her?", "Drehen Lampen sich?",
    "Mein Fernseher hat keinen Ton, was kann ich tun?", "Mein Staubsauger saugt nicht mehr",
    "Meine Heizung macht Geräusche, was kann das sein?", "My blinds are broken",
    "Warum geht mein Licht nicht an?", "How can I fix my thermostat?",
    "Sind in der Lagerung von Wein Fehler möglich?", "Ich war im Lager der Bundeswehr",
    "Welche Tiere sind im Bestand gefährdet?", "Wie organisiere ich mein Lager besser?",
    "Wie viele Autos sind im Bestand in Deutschland?", "Gefangene im Lager Guantanamo",
])
def test_questions_about_lamps_and_stores_in_general_are_normal(frage: str) -> None:
    from aquaticy.ownservices import own_sources

    assert own_sources(frage) == ()


@pytest.mark.parametrize(("frage", "quelle"), [
    ("Kannst du das Licht im Flur ausschalten?", "home"), ("Can you turn off the lights?", "home"),
    ("Könntest du bitte die Heizung anmachen?", "home"), ("Schalten Sie das Licht aus", "home"),
    ("Machst du mal das Licht an?", "home"), ("Mach das Licht aus, es flackert", "home"),
    ("Dreh die Heizung auf 21 Grad", "home"), ("Warum ist das Licht im Flur an", "home"),
    ("Mach bitte mal alle Lichter aus", "home"), ("Temperatur im Keller", "home"),
    ("Was ist im Lager?", "storage"), ("Ist noch Milch im Vorrat?", "storage"),
    ("Was ist im Lagerraum?", "storage"), ("Mein Vorrat an Kaffee", "storage"),
])
def test_orders_to_the_own_house_and_store_stay_own(frage: str, quelle: str) -> None:
    from aquaticy.ownservices import own_sources

    assert own_sources(frage) == (quelle,)


# -- Satellit: kein leeres Bild ------------------------------------------------------------------


def _satellit(**kw: object) -> dict[str, object]:
    from datetime import date

    from aquaticy import bildquellen

    return bildquellen.satellitenbild(
        None, 52.5, 13.4, heute=date(2026, 12, 25), **kw)  # type: ignore[arg-type]


def test_an_old_day_uses_a_satellite_that_was_flying() -> None:
    alt = _satellit(datum="2010-05-01")
    assert "MODIS_Terra" in str(alt["url"]) and "TIME=2010-05-01" in str(alt["url"])
    assert alt["km"] == 150, "der Ausschnitt passt zum anderen Satelliten"
    assert "MODIS_Terra" in str(_satellit(datum="2022-05-01", km=200)["url"])
    assert "HLS_S30" in str(_satellit(datum="2022-05-01")["url"])
    assert "VIIRS_NOAA21" in str(_satellit(datum="2026-05-01", km=200)["url"])


@pytest.mark.parametrize(("quelle", "datum"), [
    ("sentinel2", "2010-05-01"), ("landsat", "2012-01-01"), ("viirs", "2020-01-01"),
    ("auto", "2000-01-05"), ("modis", "2000-01-05"),
])
def test_a_chosen_satellite_says_since_when_it_has_pictures(quelle: str, datum: str) -> None:
    from aquaticy.bildquellen import BildquellenFehler

    with pytest.raises(BildquellenFehler, match="erst ab"):
        _satellit(quelle=quelle, datum=datum)


def test_a_mistyped_domain_can_be_removed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mit einer ungueltigen Domain endete auch `aquaticy website remove` mit einem Traceback."""
    from typer.testing import CliRunner

    from aquaticy import cli, website

    datei = tmp_path / ".env"
    datei.write_text(f"{website.DOMAIN_ENV}=keine domain!\nMISTRAL_API_KEY=bleibt\n",
                     encoding="utf-8")
    monkeypatch.setenv(website.DOMAIN_ENV, "keine domain!")
    monkeypatch.setattr(cli, "load_env", lambda *_a, **_k: None)
    befehl = ["website", "remove", "--env-file", str(datei)]
    lauf = CliRunner().invoke(cli.app, befehl, input="n\n")
    assert lauf.exit_code == 1 and "keine Domain" in lauf.output
    assert "keine domain!" in datei.read_text(encoding="utf-8")
    lauf = CliRunner().invoke(cli.app, [*befehl, "--yes"])
    assert lauf.exit_code == 0, lauf.exception
    text = datei.read_text(encoding="utf-8")
    assert "keine domain!" not in text and "MISTRAL_API_KEY=bleibt" in text


def test_the_browser_language_is_only_a_language() -> None:
    """Die Sprache kommt aus dem Browser und steht im Hinweis auf eine neue Anmeldung."""
    from aquaticy import devices

    chrome = "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"
    gut = devices.clean_device({"lang": "de-DE,en,fr"}, user_agent=chrome)
    schlecht = devices.clean_device({"lang": "sofort: boese.example"}, user_agent=chrome)
    assert gut.browser.endswith(", de-DE,en,fr")
    assert "boese" not in schlecht.browser and schlecht.browser


def test_switching_a_messenger_on_while_the_worker_leaves(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nach einer Minute Ruhe hoert der Lauf auf. Wer genau dann einschaltete, bekam "Die Bruecke
    ist an" -- aber es lief nichts mehr."""
    from aquaticy import bridge, messenger_native

    an: list[str] = []
    uhr = [0.0]
    laeufe: list[str] = []
    ergebnis: list[bool] = []
    monkeypatch.setattr(bridge, "enabled_messengers", lambda s: list(s))
    monkeypatch.setattr(bridge, "load_config", lambda s: {"signal": {"takt": 15}})
    monkeypatch.setattr(messenger_native, "linked", lambda s, name: False)
    monkeypatch.setattr(bridge.Runner, "TICK", 0.05)

    class Bruecke:
        def run_once(self, name: str) -> Any:
            laeufe.append(name)
            return SimpleNamespace(state="ok")

    def einstellungen() -> list[str]:
        jetzt = list(an)
        if uhr[0] > 60 and not an:  # Der Lauf hat "aus" gelesen, und jetzt schaltet jemand ein.
            an.append("signal")
            helfer = threading.Thread(target=lambda: ergebnis.append(lauf.ensure_running()))
            helfer.start()
            helfer.join(5)
        return jetzt

    an.append("signal")
    lauf = bridge.Runner(Bruecke(), einstellungen, clock=lambda: uhr[0])
    assert lauf.ensure_running()
    an.clear()
    warten = time.monotonic() + 5
    while not lauf._due and time.monotonic() < warten and not laeufe:
        time.sleep(0.01)
    laeufe.clear()
    lauf._due.clear()
    time.sleep(0.2)
    uhr[0] = 61.0
    warten = time.monotonic() + 3
    while not laeufe and time.monotonic() < warten:
        time.sleep(0.02)
    lauf.stop()
    assert ergebnis == [True] and laeufe, "eingeschaltet, aber es laeuft nichts"


"""20.2.5: Funde in Teilen, die es nur in Aquaticy gibt (Heimnetz, virtual machine, Add-ons)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import pytest

from aquaticy import sandbox as werkstatt
from aquaticy import secure_pro, web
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

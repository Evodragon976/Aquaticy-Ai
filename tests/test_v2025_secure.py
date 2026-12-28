"""20.2.5: Secure Pro -- Aufgaben, Meldungen, Pakete, nmap und Abwehr (nur Aquaticy).

Jeder Test scheitert auf 20.2.4, Gegenproben sind so benannt.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from aquaticy import lan, secure_defense, secure_network, secure_nmap, secure_packets, secure_pro
from aquaticy import secure_tasks as aufgaben

NETZ = "192.168.1.0/24"


# -- Aufgaben: verstehen, was da steht ------------------------------------------------------------


@pytest.mark.parametrize("text,ausloeser", [
    ("Melde dich, wenn mein Scanner 192.168.1.30 offline geht", "device_offline"),
    ("Melde dich, wenn mein Scanner 192.168.1.30 wieder online ist", "device_online"),
    ("Sag mir Bescheid, falls 192.168.1.20 nicht mehr erreichbar ist", "device_offline"),
    ("Melde dich, sobald 192.168.1.20 nicht mehr erreichbar ist", "device_offline"),
    ("Tell me if 192.168.1.20 is not reachable, it stops responding", "device_offline"),
])
def test_tasks_mean_what_they_say(text: str, ausloeser: str) -> None:
    assert aufgaben.parse(text)["trigger"] == ausloeser


@pytest.mark.parametrize("text", ["Warn mich, wenn jemand mein Netz scannt",
                                  "Melde jeden Scan", "Melde Scans in meinem Heimnetz"])
def test_counterpart_a_scan_is_still_an_attack(text: str) -> None:
    assert aufgaben.parse(text)["trigger"] == "attack"


@pytest.mark.parametrize("text,wort", [
    ("Melde dich, wenn 192.168.1.20 auf Port 80 nicht mehr erreichbar ist", "ganze Gerät"),
    ("Melde dich, wenn ein neues Gerät ins Netz 192.168.1.0/24 kommt", "ganzes Heimnetz"),
    ("Melde dich, wenn Port 22 bei 192.168.1.20 geschlossen wird", "aufhört"),
    ("Tell me when port 22 on 192.168.1.20 is no longer open", "aufhört"),
    ("Melde dich, falls kein neues Gerät ins Netz kommt", "Verneinte"),
])
def test_tasks_that_could_never_fire_are_refused_with_a_reason(text: str, wort: str) -> None:
    with pytest.raises(ValueError, match=wort):
        aufgaben.parse(text)


def test_counterpart_an_opening_port_and_a_single_address_still_work() -> None:
    offen = aufgaben.parse("Melde dich, wenn Port 22 bei 192.168.1.20 geöffnet wird")
    assert (offen["trigger"], offen["port"]) == ("new_port", 22)
    assert aufgaben.parse("Melde Angriffe auf 192.168.1.20/32")["host"] == "192.168.1.20"
    beides = aufgaben.parse("Melde dich, wenn Port 22 geöffnet oder geschlossen wird")
    assert beides["trigger"] == "new_port"


def test_stored_tasks_that_never_fired_work_now() -> None:
    alt = [{"id": "a" * 12, "text": "Melde dich, wenn 192.168.1.20 auf Port 80 nicht mehr "
                                    "erreichbar ist"},
           {"id": "b" * 12, "text": "Melde dich, wenn ein neues Gerät ins Netz 192.168.1.0/24 "
                                    "kommt"}]
    weg, neu = aufgaben.clean(alt)
    assert aufgaben.matches(weg, {"kind": "device_offline", "host": "192.168.1.20", "port": 0})
    assert aufgaben.matches(neu, {"kind": "new_device", "host": "192.168.1.77", "port": 0})


# -- Angriffe: beide Seiten, kein Fehlalarm, nicht immer wieder -----------------------------------


def _syn(src: str, dst: str, dport: int, sport: int = 40000, **mehr: Any) -> dict[str, Any]:
    return {"t": "tcp", "src": src, "dst": dst, "sport": sport, "dport": dport, "syn": True,
            "ack": False, "seq": sport * 7 + dport, **mehr}


def test_an_attack_names_both_sides() -> None:
    scan = [_syn("192.168.1.66", "192.168.1.20", port) for port in range(100, 130)]
    versuche = [_syn("192.168.1.66", "192.168.1.20", 22, sport=41000 + i) for i in range(30)]
    ziel = aufgaben.parse("Melde Angriffe auf 192.168.1.20")
    taeter = aufgaben.parse("Melde Angriffe von 192.168.1.66")
    for pakete, art in ((scan, "port_scan"), (versuche, "brute_force")):
        treffer = [e for e in secure_packets.analyze(pakete, NETZ) if e["kind"] == art]
        assert treffer and all(aufgaben.matches(ziel, e) and aufgaben.matches(taeter, e)
                               for e in treffer)
    fremd = aufgaben.parse("Melde Angriffe auf 192.168.1.99")
    assert not any(aufgaben.matches(fremd, e) for e in secure_packets.analyze(scan, NETZ))


@pytest.mark.parametrize("paket", [
    {"t": "udp", "src": "192.168.1.5", "dst": "9.9.9.9", "sport": 45700, "dport": 53},
    {"t": "udp", "src": "9.9.9.9", "dst": "192.168.1.5", "sport": 53, "dport": 45700},
    {"t": "udp", "src": "192.168.1.5", "dst": "93.184.216.34", "sport": 31337, "dport": 443},
    {"t": "tcp", "src": "93.184.216.34", "dst": "192.168.1.5", "sport": 443, "dport": 45700,
     "syn": True, "ack": True, "seq": 1}])
def test_a_random_client_port_is_no_malware(paket: dict[str, Any]) -> None:
    assert secure_packets.analyze([paket], NETZ) == []


def test_counterpart_traffic_to_a_malware_port_is_still_found() -> None:
    tcp = secure_packets.analyze([_syn("192.168.1.5", "93.184.216.34", 45700)], NETZ)
    udp = secure_packets.analyze([{"t": "udp", "src": "192.168.1.5", "dst": "93.184.216.34",
                                   "sport": 50001, "dport": 31337}], NETZ)
    assert tcp[0]["kind"] == udp[0]["kind"] == "malware"
    assert tcp[0]["level"] == udp[0]["level"] == "wichtig"


def _beobachter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                geraete: list[lan.Device]) -> tuple[secure_pro.Watcher, list[str], list[str]]:
    monkeypatch.setattr(lan, "scan", lambda *a, **kw: list(geraete))
    monkeypatch.setattr(secure_network, "neighbours", lambda subnet: [])
    monkeypatch.setattr(secure_pro, "own_addresses", lambda router="": frozenset())
    nachrichten: list[str] = []
    chat: list[str] = []
    watcher = secure_pro.Watcher(tmp_path, lambda text: nachrichten.append(text) or True,
                                 lambda text: chat.append(text) or True)
    return watcher, nachrichten, chat


def test_an_ongoing_attack_is_reported_once(tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    secure_pro.configure(tmp_path, NETZ, router="192.168.1.1")
    secure_pro.set_options(tmp_path, {"packets": True})
    laenge = [30]
    monkeypatch.setattr(secure_packets, "capture", lambda sekunden, **kw: [
        _syn("192.168.1.66", "192.168.1.2", port) for port in range(100, 100 + laenge[0])])
    watcher, nachrichten, chat = _beobachter(tmp_path, monkeypatch,
                                             [lan.Device("192.168.1.2", ports=[443])])
    for anzahl in (30, 47, 200):
        laenge[0] = anzahl
        watcher.tick()
    assert len(nachrichten) == len(chat) == 1, "derselbe Portscan, nur die Zahl ist anders"
    assert any("200 Ports" in text for text in watcher.snapshot()["findings"]), "Status aktuell"
    verlauf = secure_pro.read_history(tmp_path)["events"]
    assert sum("Portscan" in eintrag["text"] for eintrag in verlauf) == 1
    laenge[0] = 1
    watcher.tick()
    laenge[0] = 30
    watcher.tick()
    assert len(nachrichten) == 2, "ein neuer Angriff nach einer Pause zaehlt wieder"


# -- Einmalige Meldungen gehen nicht verloren -----------------------------------------------------


def test_one_time_events_wait_until_the_messenger_is_back(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secure_pro.configure(tmp_path, NETZ)
    secure_pro.add_task(tmp_path, "Melde dich, wenn ein neues Gerät ins Netz kommt")
    secure_pro.add_task(tmp_path, "Sag Bescheid, wenn 192.168.1.2 offline geht")
    geraete = [lan.Device("192.168.1.2", ports=[443])]
    watcher, nachrichten, chat = _beobachter(tmp_path, monkeypatch, geraete)
    watcher.tick()
    watcher.notify = lambda text: False
    geraete.append(lan.Device("192.168.1.9", ports=[80]))
    watcher.tick()
    del geraete[0]
    watcher.tick()
    assert nachrichten == [] and len(chat) == 2
    watcher.notify = lambda text: nachrichten.append(text) or True
    watcher.tick()
    assert len(nachrichten) == 1
    assert "Neues Gerät: 192.168.1.9" in nachrichten[0]
    assert "192.168.1.2 antwortet nicht mehr" in nachrichten[0]
    watcher.tick()
    assert len(nachrichten) == 1 and len(chat) == 2, "danach nicht noch einmal"


def test_a_state_that_is_over_is_not_reported_late(tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """Gegenprobe: Ein offener Dienst, der wieder zu ist, kommt nicht verspaetet."""
    secure_pro.configure(tmp_path, NETZ)
    geraete = [lan.Device("192.168.1.2", ports=[23])]
    watcher, nachrichten, _ = _beobachter(tmp_path, monkeypatch, geraete)
    watcher.notify = lambda text: False
    watcher.tick()
    geraete[0] = lan.Device("192.168.1.2", ports=[443])
    watcher.notify = lambda text: nachrichten.append(text) or True
    watcher.tick()
    assert nachrichten == []


# -- nmap und Abwehr ------------------------------------------------------------------------------


def test_a_whole_network_gets_the_time_for_a_whole_network(monkeypatch: pytest.MonkeyPatch) -> None:
    zeiten: list[float] = []
    monkeypatch.setattr(secure_nmap.shutil, "which", lambda name: "/usr/bin/nmap")
    monkeypatch.setattr(secure_nmap, "_execute", lambda args, zeit, allowed: (
        zeiten.append(zeit) or "<?xml version=\"1.0\"?><nmaprun></nmaprun>"))
    for modus in ("schwachstellen", "dienste"):
        assert secure_nmap.run(NETZ, [NETZ], modus)["mode"] == "dienste"
    assert zeiten == [600, 600]
    secure_nmap.run(NETZ, ["192.168.1.2"], "schwachstellen")
    assert zeiten[-1] == 320


@pytest.mark.parametrize("dienst", ["dropbear", "dropbear.service", "NetworkManager",
                                    "systemd-networkd.service", "networking", "tailscaled",
                                    "wpa_supplicant@wlan0"])
def test_services_the_device_needs_to_stay_reachable_are_never_stopped(dienst: str) -> None:
    with pytest.raises(ValueError, match="nie"):
        secure_defense.build("stop_service", host="192.168.1.20", service=dienst, subnet=NETZ)


def test_counterpart_an_ordinary_service_can_be_stopped() -> None:
    for dienst in ("telnet.socket", "vsftpd", "network-printer"):
        befehl = secure_defense.build("stop_service", host="192.168.1.20", service=dienst,
                                      subnet=NETZ)["command"]
        assert dienst in befehl

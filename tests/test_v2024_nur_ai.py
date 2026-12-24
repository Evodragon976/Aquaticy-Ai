"""20.2.4: Fehler in Teilen, die es nur in Aquaticy-Ai gibt -- Secure Pro, Bilder, Heimnetz."""

from __future__ import annotations

import io
import ipaddress
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from aquaticy import (
    coworker_schedule,
    fetch,
    homeassistant,
    homename,
    lan,
    network_router,
    secure_devices,
    secure_pro,
    storage,
    website,
)
from aquaticy.config import Settings
from aquaticy.tools import Toolbox

NETZ = "192.168.1.0/24"


def _programm(ordner: Path, name: str, skript: str) -> Path:
    datei = ordner / name
    datei.write_bytes(b"#!/bin/sh\n" + skript.encode())
    datei.chmod(0o755)
    return datei


def test_a_virus_cannot_silence_secure_pro_with_its_file_name(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """"M\\xfcller.exe" (alte Kodierung) brach die ganze Pruefung ab: kein Fund, keine Meldung."""
    _programm(tmp_path, "clamscan",
              "printf '/x/M\\374ller.exe: Win.Test.EICAR_HDB-1 FOUND\\n'; exit 1\n")
    monkeypatch.setenv("PATH", str(tmp_path), prepend=":")
    monkeypatch.setattr(lan, "scan", lambda *a, **kw: [lan.Device("192.168.1.20", ports=[443])])
    ordner = tmp_path / "dateien"
    ordner.mkdir()
    secure_pro.configure(tmp_path, NETZ, str(ordner))
    chat: list[str] = []
    wache = secure_pro.Watcher(tmp_path, lambda text: None, lambda text: bool(chat.append(text)
                                                                             or True))
    wache.tick()
    assert "ClamAV meldet mindestens einen Malwarefund" in "".join(chat)
    assert "EICAR" in (tmp_path / "secure-pro-report.json").read_text("utf-8")


@pytest.mark.parametrize("aus", ["192.168.1.2", "192.168.1.1"])
def test_one_silent_device_does_not_end_the_upnp_search(
        aus: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """macOS meldet "Host is down", Windows "Connection reset" -- danach suchte niemand weiter."""
    antworten: list[Any] = [
        ConnectionResetError(10054, "An existing connection was forcibly closed"),
        (b"HTTP/1.1 200 OK\r\nST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n",
         ("192.168.1.1", 1900))]

    class Sock:
        def __enter__(self) -> Sock:
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def setsockopt(self, *_: object) -> None:
            return None

        def settimeout(self, _: float) -> None:
            return None

        def sendto(self, _: bytes, ziel: tuple[str, int]) -> None:
            assert ipaddress.IPv4Address(ziel[0]) in ipaddress.IPv4Network(NETZ)
            if ziel[0] == aus:
                raise OSError(64, "Host is down")

        def recvfrom(self, _: int) -> tuple[bytes, tuple[str, int]]:
            if not antworten:
                raise TimeoutError
            antwort = antworten.pop(0)
            if isinstance(antwort, Exception):
                raise antwort
            return antwort

    monkeypatch.setattr(secure_devices.socket, "socket", lambda *_: Sock())
    assert secure_devices.upnp_gateways(NETZ, "192.168.1.1", 0.5) == ["192.168.1.1"]


@pytest.mark.parametrize(("srcset", "bild"), [
    ("https://b.example/w_400,h_300/cam.jpg 400w, https://b.example/w_800,h_600/cam.jpg 800w",
     "https://b.example/w_800,h_600/cam.jpg"),
    ("a.jpg 1x,b.jpg 2x", "b.jpg"), ("a.jpg, b.jpg 1.5x", "b.jpg"), ("a.jpg", "a.jpg"), ("", ""),
])
def test_a_comma_in_an_image_address_does_not_cut_it(srcset: str, bild: str) -> None:
    assert fetch._srcset_bild(srcset) == bild


@pytest.mark.parametrize(("roh", "text"), [
    ("2026-12-24T09:15:00.123456+00:00", "2026-12-24 10:15:00"),
    ("2026-07-24T22:30:00+00:00", "2026-07-25 00:30:00"),
    ("unbekannt", "unbekannt"), ("", ""), (None, ""),
])
def test_home_assistant_times_are_local_times(roh: Any, text: str) -> None:
    """Home Assistant nennt UTC. "Zuletzt geaendert um 9:15 Uhr" stimmte also nie."""
    geraet = homeassistant._entity({"entity_id": "light.flur", "state": "on",
                                    "last_changed": roh})
    assert geraet.changed == text


def test_a_long_storage_list_is_not_the_whole_list(settings: Settings,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """Ein Regal mit 80 Artikeln hatte laut Aquaticy genau 50."""
    settings.storage_url, settings.storage_access = "http://192.168.1.9:3000", "read"
    artikel = [{"id": n, "name": f"Artikel {n}"} for n in range(80)]
    monkeypatch.setattr(storage.Storage, "_request", lambda self, *_, **kw: (
        {"results": artikel[:kw["params"]["limit"]]} if "params" in kw else artikel))
    kiste = Toolbox(settings)
    regal = kiste.storage_browse(furniture_id=1)
    assert regal["count"] == 50 and "mindestens" in regal["note"]
    assert "mindestens" in kiste.storage_find("Artikel", limit=20)["note"]
    del artikel[7:]
    assert "note" not in kiste.storage_browse(furniture_id=1)
    assert kiste.storage_find("Artikel")["note"] == ""


@pytest.mark.parametrize("frage", [
    "Melde dich, wenn ein Laptop unter 1 500 € kostet", "höchstens 1'500 €",
    "maximal 1 500,00 Euro", "höchstens 1.500 €", "bis zu 1500 €"])
def test_a_price_limit_may_have_a_space(frage: str) -> None:
    """"unter 1 500 €" galt als "unter 1 €" -- der Preisalarm meldete sich nie."""
    def laptop(preis: str) -> list[Any]:
        return [SimpleNamespace(price=preis, currency="EUR")]

    assert coworker_schedule.price_condition_met(frage, laptop("1.299,00")) is True
    assert coworker_schedule.price_condition_met(frage, laptop("1.599,00")) is False


@pytest.mark.parametrize("name", ["JÖRG-PC", "Müllers-Rechner.fritz.box"])
def test_a_computer_name_with_umlauts_gets_a_certificate(
        name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mit einem Umlaut im Rechnernamen gab es gar kein HTTPS im Heimnetz."""
    monkeypatch.setattr(homename.socket, "gethostname", lambda: name)
    zertifikat, _ = homename.ensure_server_certificate(tmp_path, ["192.168.1.5"])
    assert homename._names_of(zertifikat) == {"aquaticy.local", "192.168.1.5"}


def test_a_long_domain_gets_a_certificate(tmp_path: Path) -> None:
    """Domains duerfen 253 Zeichen haben, der alte Name im Zertifikat nur 64."""
    domain = "chat.verein-fuer-kultur-und-heimatpflege-in-der-schoenen-musterstadt.de"
    assert len(website.clean_domain(domain)) > 64
    kontext, echt = website.tls_context(tmp_path, domain)
    assert kontext and not echt
    assert website._self_signed_unlocked(tmp_path, domain)[0].is_file()


@pytest.mark.parametrize(("ausgabe", "phase"), [
    (b"INF Registered tunnel connection connIndex=0 location=fra03\n", "laeuft"),
    (b"ERR Unable to reach the origin: no such host\n", "startet"),
    (b"INF Unregistered tunnel connection connIndex=0\n", "startet"),
])
def test_the_website_only_says_connected_when_it_is(ausgabe: bytes, phase: str,
                                                    tmp_path: Path) -> None:
    staende: list[str] = []

    class Strom(io.BytesIO):
        def read1(self, n: int | None = -1) -> bytes:
            staende.append(tunnel.phase)
            return super().read1(n)

    prozess = SimpleNamespace(stdout=Strom(ausgabe), wait=lambda timeout=None: 1,
                              poll=lambda: 1, terminate=lambda: None)
    tunnel = website.Tunnel(tmp_path, lambda: "token", locate=lambda: Path("/bin/true"),
                            popen=lambda *_, **__: prozess, sleep=lambda _: True)
    tunnel._run()
    assert staende == ["startet", phase]


def test_the_exception_for_pillow_stays_true() -> None:
    """CVE-2026-137940 steckt nur in ImageMath. Nur solange das hier niemand nutzt, darf die
    Sicherheitspruefung (security.yml) sie uebergehen."""
    wurzel = Path(fetch.__file__).parent
    assert [d.name for d in wurzel.rglob("*.py") if "ImageMath" in d.read_text("utf-8")] == []
    ablauf = (wurzel.parent / ".github" / "workflows" / "security.yml").read_text("utf-8")
    assert re.findall(r"--ignore-vuln (\S+)", ablauf) == ["CVE-2026-137940"]
    assert "pillow==13.0.0\n" in (wurzel.parent / "constraints.txt").read_text("utf-8")


@pytest.mark.parametrize("netz", ["192.168.1.256/24", "192.168.1.0-255", "31.02.2026",
                                  "192.168.1.0/33"])
def test_a_wrong_network_gets_a_german_answer(netz: str, tmp_path: Path) -> None:
    """Secure Pro zeigte: '…' does not appear to be an IPv4 or IPv6 network."""
    with pytest.raises(ValueError, match="ist kein Netz") as fehler:
        secure_pro.configure(tmp_path, netz)
    assert netz in str(fehler.value) and "Beispiel: 192.168.1.0/24" in str(fehler.value)
    assert "appear" not in str(fehler.value)


@pytest.mark.parametrize("adresse", ["", "abc", "192.168.1.999", "fe80::1", "8.8.8.8"])
def test_a_wrong_router_gets_a_german_answer(adresse: str) -> None:
    with pytest.raises(ValueError, match="Gib eine private IPv4-Adresse"):
        network_router.private_address(adresse)


@pytest.mark.parametrize("kopf", ["text/html", "text/html; charset=hex",
                                  "text/html; charset=iso-8859-1"])
def test_an_old_router_keeps_its_umlauts(kopf: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Titel im Heimnetz hiess "Ger?te", oder er fehlte ganz."""
    seite = ('<html><head><meta charset="iso-8859-1"><title>Geräte in der Küche</title>'
             "</head></html>").encode("latin-1")
    klient = httpx.Client(transport=httpx.MockTransport(
        lambda _: httpx.Response(200, content=seite, headers={"Content-Type": kopf})))
    monkeypatch.setattr(httpx, "stream", lambda art, url, **_: klient.stream(art, url))
    assert lan.web_title("192.168.1.7", 80) == "Geräte in der Küche"

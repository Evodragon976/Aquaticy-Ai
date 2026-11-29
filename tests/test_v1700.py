"""17.0.0: Gastzugang ("Ohne Anmeldung fortfahren") und ReDoS in Aquaticy Standard.

Ohne Netz und ohne Modell: ein echter Server im selben Prozess, Konten in ``tmp_path``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import datetime
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from aquaticy import standard, web
from aquaticy.auth import GAST_DOMAIN, AuthStore
from aquaticy.devices import clean_device, new_device_token
from aquaticy.legal import legal_page
from tests.anmeldung import AGENT, FETCH, SPRACHE, wie_die_app

ROOT = Path(__file__).resolve().parents[1]
PASSWORT = "ein-langes-Passwort-42"
JETZT = datetime(2026, 11, 24, 12, 0, tzinfo=ZoneInfo("Europe/Berlin"))
ADRESSE = "203.0.113.9"


# -- ReDoS (Punkt 7 der Angriffsliste) --------------------------------------------------------

@pytest.mark.parametrize("text", ["0" * 2000, "1" * 2000, "wie viele km sind " + "0" * 2000,
                                  "1." * 1000, "rechne " + "00" * 1000])
def test_long_digit_runs_no_longer_take_seconds(text: str) -> None:
    # Vorher rund 40 Sekunden: Zahl und Einheit durften sich Ziffern teilen (n hoch 3).
    start = time.perf_counter()
    standard._antwort(text, [], holen=lambda url: None, jetzt=JETZT)
    assert time.perf_counter() - start < 8


@pytest.mark.parametrize("frage, antwort", [
    ("5 km in meilen", "5 km sind **3,1069 Meilen**."),
    ("1.000 m in km", "1.000 m sind **1 km**."),
    ("2 stunden 30 minuten in minuten", "2 Std. 30 Min. sind **150 Minuten**."),
    ("1,5 h in min", "1,5 h sind **90 min**."),
    ("3 fuß 6 zoll in cm", "42 Zoll sind **106,68 cm**."),
    ("wie viele meter sind 3 km", "3 km sind **3.000 Meter**."),
    ("5 km sind wie viele meilen?", "5 km sind **3,1069 Meilen**."),
])
def test_units_still_work_after_the_fix(frage: str, antwort: str) -> None:
    # Dieselben Antworten wie vor 17.0.0: Der Treffer ganz links bleibt derselbe.
    assert standard._antwort(frage, [], holen=lambda url: None, jetzt=JETZT) == antwort


# -- Gaeste im Kontenspeicher -------------------------------------------------------------------

def _geraet() -> Any:
    return clean_device({}, user_agent=AGENT, accept_language=SPRACHE, cookie=new_device_token())


def test_a_guest_has_no_mail_no_password_and_a_reserved_name(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "konten", "PRO234567")
    gast = store.create_guest(ip=ADRESSE, terms_version="t")
    assert gast.guest and gast.plan == "normal" and gast.plan_label == "Gast"
    assert gast.email.endswith("@" + GAST_DOMAIN) and gast.username.startswith("Gast-")
    assert store.authenticate(gast.email, "irgendein-Passwort-123") is None
    assert store.login(gast.username, "irgendein-Passwort-123") is None
    with pytest.raises(ValueError, match="reserviert"):
        store.register("ana@example.org", PASSWORT, "normal", username="Gast-ABC123",
                       terms_accepted=True, terms_version="t")
    with pytest.raises(ValueError, match=r"Zustimmung|Stimm"):
        store.create_guest(ip=ADRESSE, terms_version="")


def test_a_new_guest_does_not_start_with_a_fresh_quota(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "konten", "PRO234567")
    eins = store.create_guest(ip=ADRESSE, terms_version="t")
    store.quota(eins).record(5000)
    store.remove_account(eins)
    zwei = store.create_guest(ip=ADRESSE, terms_version="t")
    assert store.quota(zwei).status()["_used"]["week"] >= 5000
    fremd = store.create_guest(ip="198.51.100.20", terms_version="t")
    assert store.quota(fremd).status()["_used"]["week"] == 0
    # IPv6: dasselbe /64-Netz ist derselbe Anschluss.
    a = store.create_guest(ip="2001:db8:1:2::1", terms_version="t")
    b = store.create_guest(ip="2001:db8:1:2::ffff", terms_version="t")
    assert a.guest_key == b.guest_key and a.guest_key != fremd.guest_key


def test_at_most_three_guests_per_address(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "konten", "PRO234567")
    for _ in range(3):
        store.create_guest(ip=ADRESSE, terms_version="t")
    with pytest.raises(ValueError, match="genug Gäste"):
        store.create_guest(ip=ADRESSE, terms_version="t")


def test_a_leftover_guest_does_not_block_the_real_registration(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "konten", "PRO234567")
    geraet = _geraet()
    store.create_guest(ip=ADRESSE, device=geraet, terms_version="t")
    store.register("ana@example.org", PASSWORT, "normal", username="Ana", terms_accepted=True,
                   terms_version="t", ip=ADRESSE, device=geraet)
    # Die Pruefung gegen mehrere Konten pro Geraet laeuft weiter.
    with pytest.raises(ValueError, match="schon ein Konto"):
        store.register("bo@example.org", PASSWORT, "normal", username="Bo", terms_accepted=True,
                       terms_version="t", ip=ADRESSE, device=geraet)


def test_the_single_owner_is_never_a_guest(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "konten", "PRO234567")
    store.create_guest(ip=ADRESSE, terms_version="t")
    store.register("ana@example.org", PASSWORT, "normal", username="Ana", terms_accepted=True,
                   terms_version="t")
    eins = store.owner()
    assert eins is not None and eins.username == "Ana"


def test_no_guests_with_a_single_account(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "konten", "PRO234567", single=True)
    with pytest.raises(ValueError, match="Einzelkonto"):
        store.create_guest(ip=ADRESSE, terms_version="t")


def test_old_guest_usage_is_forgotten_after_eight_days(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "konten", "PRO234567")
    gast = store.create_guest(ip=ADRESSE, terms_version="t")
    store.quota(gast).record(100)
    with sqlite3.connect(store.db_path) as conn:
        conn.execute("UPDATE token_usage SET at = at - 9 * 86400")
    store.forget_old_guest_usage()
    with sqlite3.connect(store.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM token_usage").fetchone()[0] == 0


# -- Ueber den echten Server ----------------------------------------------------------------

@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(web, "AUTH", AuthStore(tmp_path / "accounts", "PRO234567"))
    monkeypatch.setattr(web, "SESSIONS", web.SessionRegistry())
    monkeypatch.setattr(web, "SESSION", web.SessionProxy())
    monkeypatch.setattr(web, "strong_models", lambda *args, **kwargs: [])
    monkeypatch.setattr(web, "AIGUARD", None)
    monkeypatch.setattr(web, "AUTH_LIMIT", web.RateLimiter(attempts=100, window_seconds=60))
    monkeypatch.setattr(web, "_GAESTE_ZULETZT", [0.0])
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    faden = threading.Thread(target=httpd.serve_forever, daemon=True)
    faden.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


class Browser:
    def __init__(self, port: int) -> None:
        self.port = port
        self.kekse: dict[str, str] = {}
        self.roh: list[str] = []

    def __call__(self, methode: str, pfad: str, body: Any = None) -> tuple[int, dict[str, Any]]:
        conn = HTTPConnection("127.0.0.1", self.port, timeout=20)
        kopf = {"Content-Type": "application/json", "User-Agent": AGENT,
                "Accept-Language": SPRACHE, **FETCH}
        if self.kekse:
            kopf["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.kekse.items())
        conn.request(methode, pfad, body=None if body is None else json.dumps(body),
                     headers=kopf)
        antwort = conn.getresponse()
        roh = antwort.read()
        self.roh = []
        for name, wert in antwort.getheaders():
            if name.lower() == "set-cookie":
                self.roh.append(wert)
                schluessel, _, rest = wert.partition("=")
                if "Max-Age=0;" in wert:
                    self.kekse.pop(schluessel, None)
                else:
                    self.kekse[schluessel] = rest.split(";", 1)[0]
        conn.close()
        return antwort.status, (json.loads(roh) if roh else {})


def _ohne_anmeldung(browser: Browser) -> bool:
    return web.AUTH_COOKIE not in browser.kekse


def test_no_guest_access_with_a_single_account(server: int, tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """18.0.0: Den Gastzugang gibt es in Aquaticy-Ai nicht mehr -- die Wege sind zu."""
    monkeypatch.setattr(web, "AUTH", AuthStore(tmp_path / "einzel", "PRO234567", single=True))
    browser = Browser(server)
    browser("POST", "/api/consent", {"accepted": True})
    assert "guest_allowed" not in browser("GET", "/api/auth/status")[1]
    for weg in ("/api/auth/guest", "/api/auth/guest/end", "/api/auth/guest/pause",
                "/api/auth/guest/resume"):
        status, _ = browser("POST", weg, wie_die_app({"terms_accepted": True, "lang": "de"}))
        assert status == 401, weg
    assert web.AUTH.accounts() == [] and _ohne_anmeldung(browser)


# -- Oberflaeche und Datenschutz ----------------------------------------------------------------

def test_the_privacy_page_says_there_is_no_guest_access() -> None:
    """18.0.0: kein Gastzugang mehr -- die Seite sagt, was mit alten Gastkonten passiert."""
    text = legal_page("/privacy").decode("utf-8") if isinstance(
        legal_page("/privacy"), bytes) else str(legal_page("/privacy"))
    assert "Kein Gastzugang:" in text and "12 Stunden" in text and "acht Tage" in text
    assert "Ohne Anmeldung (Gast)" not in text


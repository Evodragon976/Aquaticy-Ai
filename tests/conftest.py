"""Gemeinsame Test-Fixtures."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("AQUATICY_KDF", "schnell")
# 21.0.0: Kein Test richtet nebenbei Unsloth Studio ein (2 GB). Wer es prueft, schaltet es mit dem
# Nachbau ein (tests/unsloth_nachbau.py).
os.environ.setdefault("AQUATICY_UNSLOTH", "0")

FIXTURE_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixture_html() -> callable:
    """Laedt eine HTML-Fixture nach Namen."""

    def _load(name: str) -> str:
        return (FIXTURE_DIR / name).read_text(encoding="utf-8")

    return _load


@pytest.fixture
def settings(tmp_path: Path):
    """Settings, die nichts ausserhalb von tmp_path anfassen."""
    from aquaticy.config import Settings

    return Settings(
        model="mistral/mistral-large-latest",
        data_dir=tmp_path / "data",
        request_delay_seconds=0.0,
        fetch_timeout=5.0,
        enable_playwright=False,


        subagents_auto=False,
    )


@pytest.fixture(autouse=True)
def _kein_echtes_netz(monkeypatch):
    """AGENTS.md: "Kein Schritt braucht Netz." Seit 20.2.4 gilt das auch, wenn es eines gibt.

    Vorher fragten einige Tests wirklich bei Wikipedia und beim Wetterdienst nach, weil sie den
    Abruf nicht gestellt hatten. Erlaubt ist nur der eigene Rechner.
    """
    import errno
    import ipaddress
    import socket

    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    echt = socket.socket.connect

    def nur_lokal(self, adresse):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            ziel = str(adresse[0]).split("%", 1)[0]
            try:
                lokal = ziel in ("", "localhost") or ipaddress.ip_address(ziel).is_loopback
            except ValueError:
                lokal = False
            if not lokal:
                raise OSError(errno.ENETUNREACH, "Tests gehen nicht ins Netz")
        return echt(self, adresse)

    monkeypatch.setattr(socket.socket, "connect", nur_lokal, raising=False)


@pytest.fixture(autouse=True)
def _rechtspruefer_ohne_netz(monkeypatch):
    """Der Rechtspruefer fragt sonst bei jeder Frage ein echtes Modell.

    Er wird gezielt in tests/test_guardrails.py geprueft -- dort mit eigenen
    Antworten. Ueberall sonst sagt er "zulaessig", damit Tests fuer andere
    Dinge weder ins Netz gehen noch ihre Aufrufe falsch zaehlen.
    """
    from aquaticy import guardrails

    guardrails.forget_verdicts()
    monkeypatch.setattr(
        guardrails,
        "_ask_model",
        lambda prompt, model, settings: ('{"zulaessig": true, "regel": "", "grund": "", '
                                         '"missbrauch": false, "missbrauch_art": "", '
                                         '"missbrauch_schwere": 0}'),
    )


@pytest.fixture(autouse=True)
def _antwort_engine_ohne_netz(monkeypatch):
    """Standard und Max suchen im Netz und lesen Seiten (seit 1.3.2 beide) -- nie in Tests.

    Die Netzsuche und das Lesen einer Seite finden hier nichts. Tests, die sie brauchen,
    geben eigene ``suche`` und ``seite`` mit (tests/test_max_110.py, test_kontext_120.py).
    """
    from aquaticy import max_antwort, schreiber

    monkeypatch.setattr(max_antwort, "_suche_standard", lambda sprache: (lambda frage: []))
    monkeypatch.setattr(schreiber, "_html_holen", lambda url, weiterleiten: "")


@pytest.fixture(autouse=True)
def _gedaechtnis_ohne_netz(monkeypatch):
    """Das Gedaechtnis fragt nach einer Antwort das schnelle Modell nach Beilaeufigem (15.3.4).

    Das geschieht in einem eigenen Thread und wuerde sonst vorbereitete Antworten anderer
    Tests verbrauchen oder ins Netz gehen. Hier findet es nichts; geprueft wird es gezielt
    in tests/test_v1534.py.
    """
    from aquaticy import memory_auto

    monkeypatch.setattr(memory_auto, "ask_model", lambda settings, prompt: '{"fakten": []}')


@pytest.fixture(autouse=True)
def _laufzeit_unbekannt(monkeypatch):
    """Jeder Test beginnt, ohne zu wissen, ob es Podman oder Docker gibt (11.2.2 Sol).

    Der Agent merkt sich das eine Minute lang in `aquaticy.sandbox`; ein frueherer
    Test haette sonst fuer den naechsten entschieden. "Unbekannt" heisst: die
    virtual machine wird angeboten, wie vor 11.2.2 Sol -- und ohne die Suche im
    Hintergrund, die mitten im Test umschalten koennte. Die echte Suche pruefen
    tests/test_v1122.py (runtime_known) und tests/test_v9518.py.
    """
    from aquaticy import sandbox

    monkeypatch.setattr(sandbox, "_LAUFZEIT",
                        {"bis": 0.0, "wert": None, "bekannt": False, "sucht": False})
    monkeypatch.setattr(sandbox, "runtime_known", lambda: (False, None))


@pytest.fixture(autouse=True)
def _keine_echte_env(monkeypatch, tmp_path_factory):
    """Kein Test schreibt in die echte `.env` -- und keiner erbt die eines anderen.

    Ohne Konto schreibt `save_values` in die erste gefundene `.env`, und das
    war bisher `~/.config/aquaticy/.env` des Menschen, der die Tests laufen
    laesst: sein Standard-Ort stand danach auf "Bremen", sein Kontextfenster
    auf 32000. Ausserdem laedt das Speichern die Datei mit `override` in die
    Prozessumgebung -- dort blieb der Wert fuer alle folgenden Tests stehen.
    """
    import os

    from aquaticy import cli, config, web

    ziel = tmp_path_factory.mktemp("env") / ".env"
    monkeypatch.setattr(config, "ENV_CANDIDATES", (ziel,))
    for modul in (config, web, cli):
        monkeypatch.setattr(modul, "DEFAULT_ENV_PATH", ziel)
    vorher = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(vorher)
    config.reset_settings_cache()



TEST_PUBLIC_IP = "93.184.216.34"


@pytest.fixture(autouse=True)
def _namensaufloesung_ohne_netz(monkeypatch):
    """Die Netzregel (aquaticy/netguard.py) loest jeden Namen auf.

    Im Test gibt es kein DNS. Erfundene Namen zeigen deshalb auf eine feste
    oeffentliche Adresse; Adressen in Ziffern bleiben, was sie sind -- so
    pruefen die SSRF-Tests die echte Regel. Wer einen Namen auf eine interne
    Adresse zeigen lassen will, ersetzt ``netguard.resolve`` im Test selbst.
    """
    import ipaddress

    from aquaticy import netguard

    def aufloesen(host: str, port: int | None) -> list[str]:
        try:
            ipaddress.ip_address(host.split("%", 1)[0])
        except ValueError:
            return [TEST_PUBLIC_IP]
        return [host]

    netguard.forget()
    monkeypatch.setattr(netguard, "resolve", aufloesen)
    yield
    netguard.forget()


@pytest.fixture(autouse=True)
def _frische_anfragegrenze(monkeypatch):
    """Jeder Test beginnt mit frischen Anfrage- und Fehlversuchsgrenzen.

    Die Grenzen gelten je Adresse und Minute -- und in den Tests kommt alles
    von 127.0.0.1. Seit die Tests schneller laufen (Argon2id "schnell",
    9.5.32), trafen spaetere Dateien sonst die Grenze der frueheren.
    """
    import sys

    web = sys.modules.get("aquaticy.web")
    if web is None:
        return
    monkeypatch.setattr(web, "REQUEST_LIMIT", web.RateLimiter(attempts=240, window_seconds=60))
    monkeypatch.setattr(web, "ADDRESS_LIMIT", web.RateLimiter(attempts=1200, window_seconds=60))
    monkeypatch.setattr(web, "AUTH_LIMIT", web.RateLimiter(attempts=8, window_seconds=60))
    monkeypatch.setattr(web, "LOGIN_FAILS", web.RateLimiter(attempts=10, window_seconds=15 * 60,
                                                         keep_full=True))

    monkeypatch.setattr(web, "BOT_FAILS", web.botguard.Failures())
    monkeypatch.setattr(web, "BOT_BANS", web.botguard.Bans())

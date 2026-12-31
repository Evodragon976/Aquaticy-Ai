"""18.0.0 (Aquaticy-Ai): genau ein Konto. Mehrere Konten, Gaeste, Tarife und Pro-Codes gibt es
nur noch in Aquaticy-Server. Und: Hinter der Version steht hier nie "Server"."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

import aquaticy
from aquaticy import cli, config, web
from aquaticy.auth import AuthStore
from tests.test_version import LABEL

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


def test_the_version_never_says_server() -> None:
    assert aquaticy.VERSION_LABEL == LABEL  # auch mit einem Namen wie "Stable" (21.0.2)
    assert "server" not in aquaticy.VERSION_LABEL.lower()
    assert f'window.__AQUATICY_VERSION__ || "{LABEL}"' in SEITE


def test_there_is_no_accounts_setting_any_more(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AQUATICY_ACCOUNTS", "true")
    config.reset_settings_cache()
    try:
        assert not hasattr(config.get_settings(), "accounts")
    finally:
        config.reset_settings_cache()


def test_the_server_always_starts_with_one_account() -> None:
    quelle = (ROOT / "aquaticy" / "web.py").read_text(encoding="utf-8")
    assert "AUTH = AuthStore(data_dir, code, ultra, single=True)" in quelle
    assert '"guest_allowed"' not in quelle and "def _gast_anlegen" not in quelle
    assert '"/api/auth/guest"' not in quelle


def test_the_banner_shows_no_pro_code(tmp_path: Path) -> None:
    store = AuthStore(tmp_path / "konten", "PRO123456", "ULTRA-CODE-1234", single=True)
    zeilen = "\n".join(web.auth_banner(store))
    assert "PRO123456" not in zeilen and "Einrichtungscode" in zeilen


def test_the_cli_has_no_accounts_option_and_no_pro_code() -> None:
    hilfe = CliRunner().invoke(cli.app, ["setup", "--help"]).output
    assert "--accounts" not in hilfe
    assert CliRunner().invoke(cli.app, ["pro-code"]).exit_code != 0
    assert "Einrichtungscode" in CliRunner().invoke(cli.app, ["ultra-code", "--help"]).output


def test_the_login_card_only_sets_up_or_signs_in() -> None:
    karte = SEITE[SEITE.index('id="login-card"'):SEITE.index('id="leave-card"')]
    for weg in ('id="auth-tabs"', 'id="plan-choice"', 'id="gast-los"', 'id="gast-bereich"',
                'id="auth-terms"', "Registrieren"):
        assert weg not in karte, weg
    assert '<span class="lbl" id="email-label">Nutzername</span>' in karte
    assert 'id="human-check"' in karte, "der Schutz beim Anmelden bleibt"
    for weg in ("gastLos", "gastWeiter", "gastMerker", "istGast", "einzelKonto ="):
        assert weg not in SEITE, weg
    assert "neuerBesuchsNachweis();" in SEITE and "zeigeMenschCheck(" in SEITE


def test_the_privacy_page_matches(tmp_path: Path) -> None:
    from aquaticy.legal import legal_page

    seite = legal_page("/privacy")
    text = seite.decode("utf-8") if isinstance(seite, bytes) else str(seite)
    assert "Kein Gastzugang:" in text and "Ohne Anmeldung (Gast)" not in text


def test_the_status_says_single(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer

    monkeypatch.setattr(web, "AUTH", AuthStore(tmp_path / "konten", "PRO234567", single=True))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        verbindung = HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
        verbindung.request("GET", "/api/auth/status")
        stand = json.loads(verbindung.getresponse().read())
        verbindung.close()
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert stand["single"] is True and stand["setup_needed"] is True
    assert "guest" not in stand and "guest_allowed" not in stand

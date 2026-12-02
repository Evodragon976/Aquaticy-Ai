"""18.2.2: Tunnel-Eingang, SearXNG, Rechte im Abbild und die Anleitung fuer den Container."""

from __future__ import annotations

import os
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from aquaticy import web

ROOT = Path(__file__).resolve().parent.parent


# -- Tunnel-Eingang: nur Prozesse des eigenen Benutzers -------------------------------------

def test_the_tunnel_entrance_knows_who_is_calling() -> None:
    """Eine echte lokale Verbindung: unter /proc/net/tcp steht unser eigener Benutzer."""
    if not Path("/proc/net/tcp").exists():
        pytest.skip("kein /proc/net/tcp (kein Linux)")
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        with socket.create_connection(server.getsockname()) as _client:
            verbindung, adresse = server.accept()
            with verbindung:
                assert web.peer_uid(adresse, server.getsockname()) == os.getuid()
                assert web.eigener_prozess(adresse, server.getsockname())


def test_a_foreign_user_is_recognised(tmp_path: Path) -> None:
    (tmp_path / "tcp").write_text(
        "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid\n"
        "   0: 0100007F:D431 0100007F:20FB 01 00000000:00000000 00:00000000 00000000  4242"
        "        0 12345 1\n")
    assert web.peer_uid(("127.0.0.1", 0xD431), ("127.0.0.1", 0x20FB), proc=tmp_path) == 4242
    assert web.peer_uid(("127.0.0.1", 1), ("127.0.0.1", 0x20FB), proc=tmp_path) is None


def test_the_entrance_drops_connections_from_other_users(monkeypatch) -> None:
    """Vorher glaubte der Eingang jedem Prozess auf dem Rechner CF-Connecting-IP."""
    geschlossen: list[bool] = []
    weiter: list[bool] = []
    anfrage = SimpleNamespace(close=lambda: geschlossen.append(True))
    eingang = web._PublicTLSServer.__new__(web._PublicTLSServer)
    eingang.server_address = ("127.0.0.1", 8443)
    eingang.context = SimpleNamespace(wrap_socket=lambda *a, **k: weiter.append(True))
    monkeypatch.setattr(web, "eigener_prozess", lambda client, server: False)
    eingang._serve_connection(anfrage, ("127.0.0.1", 50000))
    assert geschlossen == [True] and weiter == [], "nicht einmal TLS"
    assert web._PublicTLSServer.nur_eigener_nutzer and not web._TLSServer.nur_eigener_nutzer
    quelle = (ROOT / "aquaticy" / "web.py").read_text(encoding="utf-8")
    assert 'return _PublicTLSServer(("127.0.0.1", kandidat), PublicHandler, context)' in quelle


# -- SearXNG ---------------------------------------------------------------------------------

def test_searxng_never_runs_with_a_known_or_empty_secret() -> None:
    """Compose setzte SEARXNG_SECRET leer, wenn es fehlte -- SearXNG lief dann mit einem
    leeren Schluessel. "ultrasecretkey" lehnt SearXNG selbst ab (searx/webapp.py)."""
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "SEARXNG_SECRET: ${SEARXNG_SECRET:-ultrasecretkey}" in compose
    assert "${SEARXNG_SECRET:-}" not in compose
    einstellungen = (ROOT / "docker" / "searxng" / "settings.yml").read_text(encoding="utf-8")
    assert 'secret_key: "ultrasecretkey"' in einstellungen
    assert "bitte-aendern" not in einstellungen


def test_the_searxng_image_is_pinned() -> None:
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    zeile = next(z for z in compose.splitlines() if "image: searxng/searxng" in z)
    assert ":latest" not in zeile and "@sha256:" in zeile


# -- Abbild und Anleitung --------------------------------------------------------------------

def test_the_box_runs_with_the_users_own_id() -> None:
    """Darum bleibt chmod 0777: aquaticy-box startet mit id -u/-g. 0770 fuer 1000:1000 haette
    ein neues Daten-Volume fuer jede andere Kennung (Mac: 501) unbeschreibbar gemacht."""
    box = (ROOT / "aquaticy-box").read_text(encoding="utf-8")
    assert 'AQUATICY_UID="$(id -u)"' in box
    assert "chmod 0777 /data /work" in (ROOT / "Dockerfile").read_text(encoding="utf-8")


def test_the_vercel_page_starts_the_web_interface() -> None:
    """`docker compose up -d` startete nur den Chat im Terminal, ohne Port."""
    from aquaticy import vercel

    seite = vercel.PAGE.decode() if hasattr(vercel, "PAGE") else (
        ROOT / "aquaticy" / "vercel.py").read_text(encoding="utf-8")
    assert "docker compose -f compose.sandbox.yaml up -d" in seite
    assert "docker compose up -d</pre>" not in seite
    sandbox = (ROOT / "compose.sandbox.yaml").read_text(encoding="utf-8")
    assert "${AQUATICY_PORT:-8765}:8765" in sandbox and "target: web" in sandbox
    terminal = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert "ports:" not in terminal.split("searxng:")[0], "compose.yaml: der Chat hat keinen Port"


def test_the_readme_explains_which_compose_file_runs_the_web_interface() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "docker compose -f compose.sandbox.yaml up -d --build" in readme
    assert "docker compose up -d --force-recreate aquaticy" not in readme

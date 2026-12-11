"""18.0.0 (Aquaticy-Server): Das Repo heisst jetzt Aquaticy-Server. Hinter der Versionsnummer
steht im Browser und im Terminal immer "Server" -- nur hier, nicht in Aquaticy-Ai."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import aquaticy
from aquaticy import startup
from tests.test_version import NUMMER
from tests.test_web import client, session, web_settings  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


def test_the_version_says_server() -> None:
    assert f"{NUMMER} Server" == aquaticy.VERSION_LABEL
    assert aquaticy.__version__ == NUMMER, "die Paketversion bleibt eine reine Nummer"
    assert not aquaticy.INTERNAL


def test_the_terminal_shows_server() -> None:
    programm = ("import sys; from aquaticy import cli; sys.argv = ['aquaticy', '--version']; "
                "cli.main()")
    aus = subprocess.run([sys.executable, "-c", programm], cwd=ROOT, capture_output=True,
                         text=True, timeout=120)
    assert f"aquaticy {NUMMER} Server" in aus.stdout, (aus.stdout, aus.stderr)


def test_the_browser_shows_server(client, session) -> None:  # noqa: F811
    status, roh = client("GET", "/")
    body = roh.decode("utf-8") if isinstance(roh, bytes) else roh
    assert status == 200
    assert f'window.__AQUATICY_VERSION__ = "{NUMMER} Server";' in body
    assert f'window.__AQUATICY_VERSION__ || "{NUMMER} Server"' in SEITE


def test_the_test_badge_is_gone() -> None:
    assert 'id="test-ver"' not in SEITE and ".test-ver{" not in SEITE
    assert '"Test Version"' not in SEITE


def test_links_point_to_aquaticy_server() -> None:
    # 19.2.4: Der Server liegt in server/ von Aquaticy-Ai (vorher eigenes Repo Aquaticy-Server).
    assert startup.REPOSITORY == "https://github.com/Evodragon976/Aquaticy-Ai.git"
    assert startup.UNTERORDNER == "server"
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme.startswith(f"# Aquaticy AI {NUMMER} Server\n")
    assert "Aquaticy-Test" not in readme
    assert "aquaticy-test.vercel.app" in readme, "die Live-Adresse bleibt"
    assert "Evodragon976/Aquaticy-Ai" in readme and "install-server.sh" in readme
    assert "Aquaticy-Server.git" not in readme

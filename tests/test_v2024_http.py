"""20.2.4: Anfragen an den Server, die vorher falsch oder mit einem Absturz beantwortet wurden."""

from __future__ import annotations

from http.client import HTTPConnection

import pytest

from aquaticy import web
from tests.test_web import port, raw_request, session, web_settings  # noqa: F401

SEITEN = ["/", "/index.html", *sorted(web.LEGAL_ROUTES)]


@pytest.mark.parametrize("weg", SEITEN)
def test_head_answers_for_every_page_like_get(port: int, weg: str) -> None:  # noqa: F811
    """Ueberwachung und Linkpruefer fragen mit HEAD: 405 hiess fuer sie, die Seite ist kaputt."""
    kopf = {"Accept-Encoding": "identity"}
    get_status, get_kopf, inhalt = raw_request(port, "GET", weg, kopf)
    status, antwort, leer = raw_request(port, "HEAD", weg, kopf)
    assert status == get_status and leer == b""
    assert antwort["Content-Type"] == get_kopf["Content-Type"]
    assert int(antwort["Content-Length"]) == len(inhalt) > 0
    for name in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options"):
        assert name in antwort


def test_head_shows_nothing_that_get_would_refuse(
        port: int,  # noqa: F811
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Ohne Zugangswort bleibt es bei 401, und auch dann folgt auf HEAD kein Inhalt."""
    monkeypatch.setattr(web, "TOKEN", "nur-mit-diesem-wort")
    verbindung = HTTPConnection("127.0.0.1", port, timeout=10)
    verbindung.putrequest("HEAD", "/")
    verbindung.endheaders()
    roh = verbindung.sock.makefile("rb").read()
    verbindung.close()
    kopf, _, danach = roh.partition(b"\r\n\r\n")
    assert kopf.startswith(b"HTTP/1.0 401") and danach == b""


@pytest.mark.parametrize("weg", ["/api/config", "/api/chats", "/api/account", "/gibt-es-nicht"])
def test_head_still_does_not_reach_the_api(port: int, weg: str) -> None:  # noqa: F811
    status, kopf, inhalt = raw_request(port, "HEAD", weg)
    assert status == 405 and inhalt == b"" and kopf["Allow"] == "GET, POST, DELETE"

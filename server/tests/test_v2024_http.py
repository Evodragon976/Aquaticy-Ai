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


# -- Mails (nur Aquaticy-Server) -------------------------------------------------------------

@pytest.mark.parametrize("benutzer, passwort", [
    ("ich@example.org", "Schlüssel-2026"), ("jürgen@example.org", "geheim"),
])
def test_an_umlaut_in_the_mail_password_is_explained(
        monkeypatch: pytest.MonkeyPatch, benutzer: str, passwort: str) -> None:
    """SMTP kennt beim Anmelden nur ASCII: vorher HTTP 500 ohne Erklaerung, warum keine Codes
    ankommen. Hier antwortet ein echter kleiner SMTP-Dienst mit den Anmeldearten PLAIN und LOGIN."""
    import smtplib
    import socket
    import threading

    from aquaticy import mailversand

    dienst = socket.create_server(("127.0.0.1", 0))

    def bedienen() -> None:
        verbindung, _ = dienst.accept()
        with verbindung, verbindung.makefile("rwb") as datei:
            datei.write(b"220 test ESMTP\r\n")
            datei.flush()
            for zeile in datei:
                befehl = zeile.strip().upper()
                datei.write(b"250-test\r\n250 AUTH PLAIN LOGIN\r\n" if befehl.startswith(b"EHLO")
                            else b"221 tschuess\r\n" if befehl == b"QUIT" else b"535 nein\r\n")
                datei.flush()

    faden = threading.Thread(target=bedienen, daemon=True)
    faden.start()
    # Ohne TLS nur fuer den Test: der Weg dahinter ist derselbe.
    monkeypatch.setattr(smtplib, "SMTP_SSL",
                        lambda wirt, tor, timeout, context: smtplib.SMTP(wirt, tor, timeout))
    einrichtung = mailversand.Einrichtung(
        "127.0.0.1", dienst.getsockname()[1], benutzer, passwort, "ich@example.org", direkt=True)
    with pytest.raises(mailversand.MailFehler, match="Umlaute") as fehler:
        mailversand.senden(einrichtung, "du@example.org", "Code", "123456")
    assert passwort not in str(fehler.value) and benutzer not in str(fehler.value)
    dienst.close()

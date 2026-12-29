"""20.2.4: Anfragen an den Server, die vorher falsch oder mit einem Absturz beantwortet wurden."""

from __future__ import annotations

from http.client import HTTPConnection

import pytest

from aquaticy import anhang, web
from tests.test_web import json_request, port, raw_request, session, web_settings  # noqa: F401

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


# -- Cookies und Dateien -----------------------------------------------------------------------

@pytest.mark.parametrize("fremd", ['foo={"a":1,"b":[1,2]}', "nur_name", "user=Jörg", 'q=a"b',
                                   "x=1;", "a b=1", "=leer"])
def test_a_foreign_cookie_does_not_sign_anyone_out(
        port: int,  # noqa: F811
        monkeypatch: pytest.MonkeyPatch, fremd: str) -> None:
    """Auf localhost teilen sich alle Programme die Cookies. Stand ein fremder davor, den Python
    nicht versteht, blieb man trotz richtigem Zugangswort draussen."""
    monkeypatch.setattr(web, "TOKEN", "geheimes-wort")
    richtig = {"Cookie": f"{fremd}; {web.TOKEN_COOKIE}=geheimes-wort; noch={fremd}"}
    assert raw_request(port, "GET", "/", richtig)[0] == 200
    falsch = {"Cookie": f"{fremd}; {web.TOKEN_COOKIE}=falsch"}
    assert raw_request(port, "GET", "/", falsch)[0] == 401


def test_the_cookie_reader_only_takes_whole_names() -> None:
    kopf = 'x_sitzung=1; sitzung="a=b=="; sitzung2=3'
    assert web.cookie_wert(kopf, "sitzung") == "a=b=="
    assert web.cookie_wert(kopf, "sitz") == web.cookie_wert("", "x") == ""


def test_one_broken_byte_does_not_garble_an_attached_text() -> None:
    """Aus Aquaticy Drive uebernommen: vorher stand ueberall "GrÃ¼ÃŸe"."""
    text = "Grüße aus München, schöne Straße. " * 3
    assert "Grüße aus München" in (anhang.datei_text(text.encode() + b"\xff") or "")
    assert "Grüße aus München" in (anhang.datei_text(text.encode("cp1252")) or "")
    assert anhang.datei_text(b"\xff\xd8\xff\xe0\x00\x10JFIF") is None


@pytest.mark.parametrize("eingabe", ["http://[?state=x&code=y", "https://[domain]/google?state=x"])
def test_a_broken_google_address_gets_a_clear_answer(
        port: int, eingabe: str) -> None:  # noqa: F811
    """Wer die falsche Zeile einfuegt, bekam HTTP 500 ohne Erklaerung."""
    status, _, antwort = json_request(port, "POST", "/api/google",
                                      {"action": "finish", "code": eingabe})
    assert status == 200 and "gehört zu keiner Anmeldung" in antwort["error"]


def test_the_google_code_is_found_in_an_address_or_alone() -> None:
    from aquaticy.google import code_from

    assert code_from(" https://localhost/google?state=a&code=4%2Fabc ") == "4/abc"
    assert code_from("4/abc") == "4/abc" and code_from("") == code_from("http://[") == ""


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

"""17.3.1 (Aquaticy-Test): Auf Vercel wartet die Anfrage, die einen Lauf gestartet hat, auf ihn
-- auch wenn der Browser weg ist -- und sichert erst danach."""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from aquaticy import vercel, web


@pytest.fixture
def frische_laeufe(monkeypatch: pytest.MonkeyPatch) -> web.RunBook:
    buch = web.RunBook()
    monkeypatch.setattr(web, "RUNS", buch)
    return buch


def _spaeter_fertig(lauf: web.Run, sekunden: float) -> None:
    def ende() -> None:
        time.sleep(sekunden)
        lauf.finish()

    threading.Thread(target=ende, daemon=True).start()


def test_unfinished_runs_of_this_instance_are_found(frische_laeufe: web.RunBook) -> None:
    lauf = frische_laeufe.start("Frage")
    assert lauf.id in vercel.offene_laeufe()
    lauf.finish()
    assert lauf.id not in vercel.offene_laeufe()


def test_a_request_waits_only_for_its_own_run(frische_laeufe: web.RunBook) -> None:
    fremd = frische_laeufe.start("Frage eines anderen Kontos")
    vorher = set(vercel.offene_laeufe())
    eigen = frische_laeufe.start("meine Frage")
    _spaeter_fertig(eigen, 0.3)
    beginn = time.monotonic()
    vercel._eigene_abwarten(vorher, time.monotonic() + 10)
    dauer = time.monotonic() - beginn
    assert eigen.done and not fremd.done, "auf den fremden Lauf wird nicht gewartet"
    assert 0.25 <= dauer < 3


def test_other_requests_never_wait(frische_laeufe: web.RunBook) -> None:
    frische_laeufe.start("laeuft lange")
    beginn = time.monotonic()
    vercel._eigene_abwarten(None, time.monotonic() + 10)
    assert time.monotonic() - beginn < 0.1


def test_the_wait_stops_before_the_time_limit(frische_laeufe: web.RunBook) -> None:
    vorher = set(vercel.offene_laeufe())
    frische_laeufe.start("wird nie fertig")
    beginn = time.monotonic()
    vercel._eigene_abwarten(vorher, time.monotonic() + 0.4)
    assert 0.35 <= time.monotonic() - beginn < 2
    assert vercel.MAX_SEKUNDEN - vercel.RESERVE_SEKUNDEN <= 280


def _handler_mit_lauf(buch: web.RunBook, sekunden: float) -> tuple[Any, list[web.Run]]:
    """Wie web.Handler bei POST /api/chat: startet einen Lauf und antwortet (Stream-Anfang)."""
    gestartet: list[web.Run] = []

    def handler(sock: Any, adresse: Any, server: Any) -> None:
        roh = b""
        while b"\r\n\r\n" not in roh:  # wie web.Handler: erst die Anfrage lesen
            stueck = sock.recv(4096)
            if not stueck:
                break
            roh += stueck
        lauf = buch.start("Frage")
        gestartet.append(lauf)
        _spaeter_fertig(lauf, sekunden)
        sock.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n: los\n\n")

    return handler, gestartet


@pytest.mark.parametrize("browser_weg", [False, True])
def test_the_answer_is_saved_only_after_the_run_ends(
    frische_laeufe: web.RunBook, monkeypatch: pytest.MonkeyPatch, browser_weg: bool
) -> None:
    """Vorher sicherte die Funktion, sobald die Verbindung zu war -- der Lauf rechnete weiter,
    und Vercel fror die Instanz mitten in der Antwort ein."""
    gesichert: list[bool] = []
    handler, gestartet = _handler_mit_lauf(frische_laeufe, 0.4)
    monkeypatch.setattr(vercel, "save_if_changed",
                        lambda: gesichert.append(all(lauf.done for lauf in gestartet)))
    status: list[str] = []
    strom = vercel._weiterreichen(handler, b"POST /api/chat HTTP/1.1\r\n\r\n", "198.51.100.7",
                                  True, lambda s, k: status.append(s),
                                  vorher=set(vercel.offene_laeufe()),
                                  frist=time.monotonic() + 10)
    if browser_weg:
        next(strom)
        strom.close()  # Fenster zu: Vercel schliesst den Strom
    else:
        b"".join(strom)
    assert status == ["200 OK"]
    assert gesichert == [True], "erst gesichert, als die Antwort fertig war"


def test_without_a_started_run_nothing_waits(
    frische_laeufe: web.RunBook, monkeypatch: pytest.MonkeyPatch
) -> None:
    gesichert: list[bool] = []
    handler, gestartet = _handler_mit_lauf(frische_laeufe, 5)
    monkeypatch.setattr(vercel, "save_if_changed",
                        lambda: gesichert.append(all(lauf.done for lauf in gestartet)))
    beginn = time.monotonic()
    b"".join(vercel._weiterreichen(handler, b"GET / HTTP/1.1\r\n\r\n", "198.51.100.7", True,
                                   lambda s, k: None))
    assert time.monotonic() - beginn < 2 and gesichert == [False]


def test_only_post_chat_starts_the_wait() -> None:
    from pathlib import Path

    text = Path(vercel.__file__).read_text(encoding="utf-8")
    # 20.2.4: Die Vormerkung geschieht jetzt in _relay, sobald die Anfrage mitzaehlt.
    assert 'chat=methode == "POST" and str(environ.get("PATH_INFO") or "") == "/api/chat"' in text
    assert "vorher = set(offene_laeufe()) if chat else None" in text
    assert text.index("_eigene_abwarten(vorher, frist)") < text.index(
        "if (speichern or _gaeste_geloescht())")

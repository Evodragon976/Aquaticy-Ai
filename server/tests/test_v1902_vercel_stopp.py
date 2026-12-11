"""19.0.2 Server: "Abbrechen" erreicht den Lauf auch auf einer anderen Vercel-Instanz.

Vercel verteilt Anfragen auf Instanzen. Landete der Stopp woanders, fand er dort keinen Lauf --
die Anfrage rechnete bis zum Ende weiter, und die naechste Frage wartete darauf. Jeder Test
scheitert auf 19.0.1 Server.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import pytest

from aquaticy import vercel, web
from tests.test_end_to_end import server  # noqa: F401
from tests.test_v9532 import _post, _registrieren

SEITE = (Path(web.__file__).with_name("webui.html")).read_text(encoding="utf-8")


def test_a_stop_for_a_run_elsewhere_is_noted_for_my_account(
        server: tuple[int, Path], monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    port, _ = server
    vorgemerkt: list[tuple[str, str]] = []
    monkeypatch.setattr(web, "STOP_ANDERSWO",
                        lambda konto, kennung: vorgemerkt.append((konto, kennung)) or True)
    keks = _registrieren(port, "stopp1")
    status, antwort = _post(port, "/api/stop", {"run": "0123456789abcdef"}, keks)
    assert status == 200 and antwort == {"ok": True}
    assert len(vorgemerkt) == 1 and vorgemerkt[0][1] == "0123456789abcdef"
    assert vorgemerkt[0][0]  # die Kennung des Kontos, nicht leer
    for falsch in ("../../x", "0123", 7, "0123456789ABCDEF"):
        status, antwort = _post(port, "/api/stop", {"run": falsch}, keks)
        assert status == 200 and antwort == {"ok": False}
    assert len(vorgemerkt) == 1


class _Verbund:
    def __init__(self) -> None:
        self.merk: dict[str, bytes] = {}

    def cache_setzen(self, art: str, was: str, daten: bytes, sekunden: int) -> bool:
        self.merk[f"{art}|{was}"] = daten
        return True

    def cache_holen(self, art: str, was: str) -> bytes | None:
        return self.merk.get(f"{art}|{was}")


@pytest.fixture
def frische_laeufe(monkeypatch: pytest.MonkeyPatch) -> web.RunBook:
    buch = web.RunBook()
    monkeypatch.setattr(web, "RUNS", buch)
    return buch


def test_the_instance_with_the_run_stops_it(frische_laeufe: web.RunBook) -> None:
    verbund = _Verbund()
    fremd = frische_laeufe.start("lief schon vorher")
    vorher = set(vercel.offene_laeufe())
    eigen = frische_laeufe.start("meine Frage")
    angehalten: list[str] = []
    for lauf in (fremd, eigen):
        lauf.konto = "konto-a"
        lauf.stoppen = lambda lauf=lauf: angehalten.append(lauf.id)
    fertig = threading.Event()
    wache = threading.Thread(target=vercel._stopp_wache, args=(verbund, vorher, fertig, 0.05),
                             daemon=True)
    wache.start()
    # Ein Stopp fuer ein anderes Konto haelt nichts an.
    verbund.cache_setzen("stopp", f"konto-b:{eigen.id}", b"1", 60)
    time.sleep(0.3)
    assert angehalten == []
    verbund.cache_setzen("stopp", f"konto-a:{eigen.id}", b"1", 60)
    verbund.cache_setzen("stopp", f"konto-a:{fremd.id}", b"1", 60)
    ende = time.monotonic() + 3
    while not angehalten and time.monotonic() < ende:
        time.sleep(0.02)
    time.sleep(0.2)
    fertig.set()
    wache.join(timeout=2)
    assert angehalten == [eigen.id], "nur der eigene Lauf dieser Anfrage, und nur einmal"
    assert not wache.is_alive()


def test_vercel_notes_the_stop_in_the_verbund(monkeypatch: pytest.MonkeyPatch) -> None:
    quelle = Path(vercel.__file__).read_text(encoding="utf-8")
    assert "web.STOP_ANDERSWO = lambda konto, kennung: verbund.cache_setzen(" in quelle
    assert "target=_stopp_wache" in quelle


def test_the_page_sends_the_run_with_the_stop() -> None:
    stopp = SEITE[SEITE.index('$("#stop").addEventListener("click"'):]
    stopp = stopp[:stopp.index("});")]
    assert "JSON.stringify({ run: aktiverLauf })" in stopp
    assert "if (laufId) aktiverLauf = laufId;" in SEITE


def test_a_chat_run_knows_its_owner_and_how_to_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    lauf: Any = web.Run("0123456789abcdef", "Frage")
    assert lauf.konto == "" and lauf.stoppen is None
    quelle = Path(web.__file__).read_text(encoding="utf-8")
    assert "lauf.stoppen = session.stop" in quelle

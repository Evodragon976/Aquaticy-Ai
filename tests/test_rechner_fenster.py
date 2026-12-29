"""20.4.1: Virtual machine, Auslastung und Quantisieren (nur in Aquaticy) nach einem Fehler.

Vorher galt die Fehlermeldung des Servers als Daten: „Die virtual machine läuft gerade nicht“,
„undefined · Python undefined“, und der Fortschritt beim Quantisieren verschwand mittendrin.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.seite import browser, gesendet, seite

FEHLER = (500, {"error": "Da ist etwas schiefgelaufen."})


@pytest.fixture(scope="module")
def offen() -> Iterator[Any]:
    with browser() as chromium:
        yield chromium


def _text(pg: Any, auswahl: str) -> str:
    return " ".join(str(pg.evaluate("(s) => $(s).textContent", auswahl)).split())


def test_an_error_does_not_say_the_virtual_machine_is_off(offen: Any) -> None:
    with seite(offen) as pg:
        pg.tabelle["/api/werkstatt"] = FEHLER
        pg.evaluate("loadVm()")
        assert _text(pg, "#vmliste") == ""
        assert _text(pg, "#vm-note") == "Die virtual machine antwortet nicht."
        # Gegenprobe: Laeuft sie wirklich nicht, steht das da.
        pg.tabelle["/api/werkstatt"] = {"running": False}
        pg.evaluate("loadVm()")
        assert "läuft gerade nicht" in _text(pg, "#vmliste")


def test_the_switch_for_the_internet_waits_for_an_answer(offen: Any) -> None:
    """Nach einem Fehler fragte der Schalter nach Ultra -- auch wer Ultra hatte."""
    with seite(offen) as pg:
        pg.tabelle["/api/vm"] = FEHLER
        pg.evaluate("() => { mode = 'code'; sandbox = true; return zeigeVmNetz(); }")
        assert pg.evaluate("vmStand") is None
        pg.evaluate("$('#werkstatt-netz').click()")
        assert "nur mit einem Ultra-Konto" not in pg.inner_text("body")


def test_the_load_never_reads_undefined(offen: Any) -> None:
    with seite(offen) as pg:
        pg.tabelle["/api/system"] = FEHLER
        pg.evaluate("showLoad()")
        assert _text(pg, "#usage-note") == "Da ist etwas schiefgelaufen."


def test_quantizing_goes_on_after_a_failed_question(offen: Any) -> None:
    """Eine Abfrage ging schief: Der Fortschritt war weg, der Knopf wieder frei, und ob das Modell
    fertig wurde, stand nirgends mehr."""
    antworten = iter([
        {"ok": True, "laeuft": True, "ziel": "klein:q4", "status": "40 %"}, FEHLER,
        {"ok": True, "laeuft": False, "fertig": True, "modell": "klein:q4"}])
    with seite(offen, vorher="const _uhr = window.setTimeout;"
               "window.setTimeout = (was, ms, ...rest) => _uhr(was, ms >= 2000 ? 50 : ms, ...rest);"
               ) as pg:
        pg.click("#btn-settings")
        pg.wait_for_selector("#overlay.open")
        pg.tabelle["/api/quantize"] = lambda anfrage: next(
            antworten, {"ok": True, "fertig": True, "modell": "klein:q4"})
        pg.evaluate("quantLaden()")
        pg.wait_for_function("() => $('#quant-note').textContent.includes('Fertig: klein:q4')")
        assert len(gesendet(pg, "/api/quantize")) >= 3

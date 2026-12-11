"""18.1.1: Tippt man "/", geht die Liste der Befehle immer nach oben auf -- auch auf dem
Startbildschirm. Vorher klappte sie dort nach unten unter das Eingabefeld. Ein Klick fuellt den
Befehl ins Feld (im Browser geprueft im Rundgang, Abschnitt 19)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")
RUNDGANG = (ROOT / "tools" / "rundgang.py").read_text(encoding="utf-8")


def test_the_list_opens_upwards_everywhere() -> None:
    assert ".slash-liste{position:absolute;left:0;right:0;bottom:calc(100% + 8px);" in SEITE
    assert "body.start .slash-liste{top:calc(100% + 8px);bottom:auto}" not in SEITE
    start = SEITE[SEITE.index("body.start .slash-liste{"):]
    regel = start[:start.index("}")]
    assert "top:" not in regel and "bottom:auto" not in regel
    assert "max-height:" in regel, "passt auch auf dem Handy ueber das Feld"


def test_a_click_fills_the_command_into_the_input() -> None:
    teil = SEITE[SEITE.index("function slashNehmen(i){"):]
    teil = teil[:teil.index("\n}\n")]
    assert 'input.value = "/" + t.name + " ";' in teil
    assert 'slashListe.addEventListener("pointerdown", (e) => e.preventDefault());' in SEITE


def test_the_walkthrough_measures_it_in_every_size() -> None:
    assert "die Befehlsliste steht über dem Eingabefeld" in RUNDGANG
    assert "ein Klick füllt den Befehl ins Eingabefeld" in RUNDGANG

"""18.2.2: Texte der Oberflaeche, die in der englischen Fassung deutsch blieben."""

from __future__ import annotations

from pathlib import Path

SEITE = (Path(__file__).resolve().parent.parent / "aquaticy" / "webui.html").read_text(
    encoding="utf-8")


def test_an_empty_chat_search_speaks_english_too() -> None:
    """.recents-leer wird absichtlich nicht uebersetzt (der Suchbegriff bleibt) -- darum braucht
    der Text sp(). Vorher stand dort auch auf Englisch "Nichts gefunden zu ..." -- und das
    Zitat schloss mit einem geraden Anfuehrungszeichen."""
    stelle = SEITE.index('leer.className = "recents-leer";')
    teil = SEITE[stelle:stelle + 300]
    assert 'sp(`Nichts gefunden zu „${chatQuery}“.`' in teil
    assert '`Nothing found for “${chatQuery}”.`' in teil
    assert ".recents-leer" in SEITE[SEITE.index("const NICHT_UEBERSETZEN"):][:200]

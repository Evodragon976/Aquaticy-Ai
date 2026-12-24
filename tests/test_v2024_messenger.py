"""20.2.4: Messenger -- lange und kaputte Antworten halten den Server nicht mehr an."""

from __future__ import annotations

import pytest

from aquaticy import bridge
from tests.test_v2024_lange_texte import zeitgrenze


@pytest.mark.parametrize("stueck", ["\n", " \n", " ", "[x", "| ", "- "], ids=range(6))
def test_endless_whitespace_in_an_answer_is_fast(stueck: str) -> None:
    """Ein Modell kann sich in Leerzeilen verfangen -- 4.000 davon rechneten Minuten."""
    text = "Anfang" + stueck * 20_000 + "Ende"
    with zeitgrenze():
        assert bridge.to_chat_text(text).startswith(bridge.SIGNATURE + " Anfang")


def test_messenger_text_looks_the_same() -> None:
    text = bridge.to_chat_text(
        "# Titel\n\n\n\n**Fett** und [Link](https://a.de/x)\n\n- eins\n- zwei\n\n"
        "| A | B |\n|---|---|\n| 1 | 2 |\n\n```\nx  =  1\n```", wide=True)
    assert text == (f"{bridge.SIGNATURE} Titel\n\nFett und Link (https://a.de/x)\n• eins\n"
                    "• zwei\n\nA – B\n1 – 2\n\nx  =  1")


def test_a_table_keeps_its_rows_apart() -> None:
    """Vorher klebte die erste Zeile am Kopf: "Laden – PreisRewe – 2 €"."""
    text = bridge.to_chat_text("Preise:\n\n| Laden | Preis |\n|---|---|\n| Rewe | 2 € |\n"
                               "| Aldi | 1 € |\n\nEnde", wide=True)
    assert text.splitlines() == ["[Aquaticy] Preise:", "", "Laden – Preis", "Rewe – 2 €",
                                 "Aldi – 1 €", "", "Ende"]
    assert bridge.to_chat_text("A | B\n--- | ---\n1 | 2").splitlines() == [
        "[Aquaticy] A | B", "1 | 2"]


@pytest.mark.parametrize("linie", ["---", "- - -", "***", "___"])
def test_a_ruler_becomes_a_blank_line(linie: str) -> None:
    assert bridge.to_chat_text(f"a\n{linie}\nb") == "[Aquaticy] a\n\nb"

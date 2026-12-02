"""18.2.2: Was Aquaticy sich aus dem Chat merkt -- Redewendungen sind keine Fakten.

Vorher gespeichert: der Name "Dich", die Herkunft "aus dem Staunen nicht heraus" und der Wohnort
"einem Haus". Der Wohnort galt danach als Standard-Ort fuers Wetter.
"""

from __future__ import annotations

import pytest

from aquaticy import memory_auto


@pytest.mark.parametrize("satz", [
    "Ich heiße dich willkommen.", "Ich komme aus dem Staunen nicht heraus.",
    "Ich wohne in einem Haus.", "Ich wohne in einer WG.", "I live in a house.",
    "Ich wohne im dritten Stock.", "Ich wohne im 3. Stock.", "Ich komme aus dem Urlaub.",
    "Ich wohne im Haus meiner Eltern.",
])
def test_figures_of_speech_are_not_remembered(satz: str) -> None:
    assert memory_auto.extract(satz) == []


@pytest.mark.parametrize(("satz", "fakt"), [
    ("Ich heiße Max.", "Der Nutzer heißt Max."),
    ("Ich wohne in Berlin.", "Wohnt in Berlin."),
    ("I live in New York.", "Wohnt in New York."),
    ("Ich wohne in Stockholm.", "Wohnt in Stockholm."),
    ("Ich komme aus der Schweiz.", "Kommt ursprünglich aus der Schweiz."),
    ("Ich komme aus dem Ruhrgebiet.", "Kommt ursprünglich aus dem Ruhrgebiet."),
])
def test_real_facts_still_count(satz: str, fakt: str) -> None:
    assert [f.text for f in memory_auto.extract(satz)] == [fakt]


def test_a_height_is_not_a_place() -> None:
    """Vorher: "Wetter in Höhe von 2000 Metern" zaehlte "Höhe" als Ort -- dreimal gefragt, und
    "Höhe" waere der Standard-Ort geworden."""
    from aquaticy import autoort

    assert autoort.orte_in("Wetter in Höhe von 2000 Metern") == []
    assert autoort.orte_in("Wetter in Berlin") == ["Berlin"]

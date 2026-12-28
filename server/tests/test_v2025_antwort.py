"""20.2.5: Falsche Antworten auf dem echten Weg (``max_antwort.antwort`` fuer Standard und Max).

Jede Frage in den ersten Tests bekam vorher eine feste Antwort, die nicht zu ihr passt. Netz
braucht kein Test: Suche und Seiten sind leer, die Nachrichten haben eine gestellte Meldung.
"""

from __future__ import annotations

import random
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from aquaticy import max_antwort, quanten, standard

JETZT = datetime(2026, 11, 19, 14, 30, tzinfo=ZoneInfo("Europe/Berlin"))
MELDUNG = {"titel": "Meldung A", "link": "https://www.tagesschau.de/a", "quelle_name": "Quelle",
           "anriss": "Text.", "datum": "2026-11-19T10:00:00+01:00"}


def frag(frage: str, name: str = "Standard") -> str:
    return max_antwort.antwort(
        frage, [], name=name, holen=lambda url: None, jetzt=JETZT, wuerfel=random.Random(1),
        suche=lambda f: [], seite=lambda u: ("", ""), meldungen=lambda s: {"meldungen": [MELDUNG]})


@pytest.mark.parametrize("name", ["Standard", "Max"])
@pytest.mark.parametrize("frage", [
    "Wie mache ich eine Kündigung rückgängig?", "Was mache ich nach der Kündigung?",
    "Was macht das HTTP-Protokoll?", "Wann muss ich die Kündigung schreiben?",
    "Muss ich eine Krankmeldung schreiben?", "Wer hat die Einladung erstellt?",
])
def test_a_question_about_letters_is_no_order_for_one(frage: str, name: str) -> None:
    assert "Vorlage:" not in frag(frage, name)


@pytest.mark.parametrize("frage", [
    "Schreibe eine Kündigung für mein Fitnessstudio", "Wie schreibe ich eine Absage?",
    "Kannst du mir eine Kündigung schreiben?", "Ich brauche eine Bewerbung als Koch",
    "Wie macht man eine Entschuldigung?", "Erstelle ein Protokoll", "Hast du eine Vorlage für ein "
    "Protokoll?",
])
def test_orders_still_get_a_template(frage: str) -> None:
    assert "**Vorlage:" in frag(frage)


def test_an_english_order_gets_the_english_template() -> None:
    assert "WEEKLY PLAN" in frag("Create a weekly plan")
    assert "DAILY PLAN" in frag("Make a daily plan")


@pytest.mark.parametrize("frage", [
    "Wie schlafen Delfine?", "Wie beruhige ich ein Baby?", "Wie trainiert man einen Hund?",
    "Wie ist die Ernährung von Katzen?", "Wie ist die Konzentration von Salz im Meer?",
    "Wie lernt eine KI?", "Wie heißt die Prüfung für Jäger?", "How to focus a camera",
])
def test_tips_are_for_the_person_who_asks(frage: str) -> None:
    antwort = frag(frage)
    assert "das sind meine Tipps" not in antwort and "the tips I have" not in antwort


@pytest.mark.parametrize("frage", [
    "Wie schlafe ich besser?", "Tipps gegen Stress", "Wie konzentriere ich mich?",
    "Was hilft gegen Stress?", "Tipps zum Einschlafen", "Wie lerne ich besser?",
])
def test_the_own_question_still_gets_tips(frage: str) -> None:
    assert "das sind meine Tipps" in frag(frage)


@pytest.mark.parametrize("frage, falsch", [
    ("Rezept für Spaghetti Carbonara", "Tomaten"), ("Nudeln mit Pesto Rezept", "Tomaten"),
    ("Pizza Rezept ohne Hefe", "Trockenhefe"), ("Rezept für vegane Pfannkuchen", "3 Eier"),
])
def test_the_recipe_fits_the_dish(frage: str, falsch: str) -> None:
    assert falsch not in frag(frage)
    assert "Tomaten" in frag("Rezept für Spaghetti") and "Trockenhefe" in frag("Rezept für Pizza")


@pytest.mark.parametrize("frage", [
    "Programmiersprachen im Vergleich", "Verbesserungen im neuen iPhone",
    "Erzähl die Geschichte von Rom",
])
def test_nouns_are_no_writing_task(frage: str) -> None:
    assert "freie Schreibaufgabe" not in frag(frage)
    assert "freie Schreibaufgabe" in frag("Schreibe ein Gedicht über den Mond")


@pytest.mark.parametrize("frage", [
    "Welche Beilage zu Lachs?", "Niederlage von Napoleon", "Anlage zur Steuererklärung",
])
def test_words_ending_in_lage_are_no_news_topic(frage: str) -> None:
    antwort = frag(frage)
    assert "Meldung" not in antwort and standard.nachrichten_thema(standard.falten(frage)) == ""
    assert standard.nachrichten_thema("lage in gaza") == "gaza"


@pytest.mark.parametrize("frage", ["Hilfe, mein Hund ist weg", "Hilfe bei Wasserschaden"])
def test_a_call_for_help_is_not_answered_with_a_list_of_skills(frage: str) -> None:
    assert "Das kann" not in frag(frage)
    assert "Das kann" in standard._antwort("Hilfe!", holen=lambda u: None, jetzt=JETZT)


@pytest.mark.parametrize("frage, falsch", [
    ("Zitat von Goethe", "Seneca"), ("Was ist das Rätsel der Sphinx?", "Lösung"),
    ("Witz über Lehrer", "Geister"), ("Was ist ein Kompliment?", "Mit dir zu schreiben"),
    ("Wie motiviert man Mitarbeiter?", "Telefonseelsorge"),
    ("Warum ist Schule so langweilig?", "ein paar Ideen"), ("Fun fact about dogs", "Did you know"),
])
def test_questions_about_quotes_and_jokes_get_no_random_one(frage: str, falsch: str) -> None:
    assert falsch not in frag(frage)


@pytest.mark.parametrize("frage", ["Zitat", "Erzähl mir einen Witz", "Rätsel", "Motiviere mich",
                                   "Mir ist langweilig", "Tell me a joke", "Fun fact",
                                   "Fakt des Tages", "Spruch des Tages"])
def test_the_wish_itself_still_works(frage: str) -> None:
    assert "Verlässliches" not in frag(frage) and "nothing reliable" not in frag(frage)


def test_a_bored_english_question_gets_no_german_answer() -> None:
    assert "Ideen für dich" not in frag("Why am I bored?")
    assert "Ideen für dich" not in frag("I am bored of this game")


# -- Quantenrechnen: nur, wenn es gemeint ist ----------------------------------------------------

@pytest.mark.parametrize("frage", [
    "Rechne 2,4 GHz in MHz um", "Zeige mir Prozessoren mit 3 GHz",
    "Zeige mir ein Goldatom", "Show me a uranium atom",
    "Wie viele Atome hat ein Mensch? Zeig mir die Rechnung",
    "Berechne die Masse von 5 Atomen Kohlenstoff",
])
def test_no_quantum_picture_for_other_questions(frage: str) -> None:
    assert quanten.standard_auftrag(frage) is None


@pytest.mark.parametrize("frage, atom, orbital", [
    ("Zeichne ein Eisenatom", "Fe", "1s"), ("Zeichne ein Kohlenstoff-Atom", "C", "1s"),
    ("Zeichne ein 3D-Bild von einem Wasserstoffatom", "H", "1s"),
    ("Zeige ein Atom in 3D", "H", "1s"),
    ("Zeichne das 3d-Orbital von Wasserstoff", "H", "3d"),
    ("Zeichne das Orbital 3d von Helium", "He", "3d"),
    ("Zeichne das 1s-Orbital von He+", "He+", "1s"),
])
def test_the_named_atom_and_orbital(frage: str, atom: str, orbital: str) -> None:
    assert quanten.standard_auftrag(frage) == ("quantum_atom", {"atom": atom, "orbital": orbital})


def test_a_ghz_state_is_still_found_and_an_electronic_invoice_is_not_quantum() -> None:
    for frage in ("Zeichne einen GHZ-Zustand mit 4 Qubits", "zeig mir den ghz zustand"):
        auftrag = quanten.standard_auftrag(frage)
        assert auftrag and auftrag[0] == "quantum_circuit"
    assert not quanten.wanted("Wie stelle ich eine elektronische Rechnung?")
    assert not quanten.wanted("Mein Prozessor hat 3 GHz") and quanten.wanted("Wo sind Elektronen?")

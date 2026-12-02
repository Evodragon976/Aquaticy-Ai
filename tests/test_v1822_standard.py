"""18.2.2: Falsche Antworten von Aquaticy Standard (ohne Sprachmodell), gefunden beim Durchsehen.

Jeder Fall hier lieferte vorher eine falsche oder gar keine Antwort.
"""

from __future__ import annotations

import random
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from aquaticy import standard

JETZT = datetime(2026, 12, 2, 10, 0, tzinfo=ZoneInfo("Europe/Berlin"))


def frage(text: str) -> str:
    antwort = standard.antwort(text, jetzt=JETZT, holen=lambda url: None,
                               wuerfel=random.Random(1))
    return antwort.replace(standard.KEY_HINT, "").replace(standard.KEY_HINT_EN, "").strip()


@pytest.mark.parametrize(("text", "erwartet"), [
    ("Was ist 2 / 3 als Bruch?", "**2/3** lässt sich nicht weiter kürzen."),
    ("6/8 als Bruch", "6/8 ist gekürzt **3/4**."),
    ("4 / 2 als Bruch", "4/2 ist die ganze Zahl **2**."),
    ("0,75 als Bruch", "0,75 ist als Bruch **3/4**."),
])
def test_a_fraction_is_read_as_a_whole(text: str, erwartet: str) -> None:
    """Vorher: "2 / 3 als Bruch" -> "3 ist die ganze Zahl 3"."""
    assert frage(text) == erwartet


@pytest.mark.parametrize(("text", "erwartet"), [
    ("-5 in binär", "-5 ist binär **-101**."),
    ("-255 in hex", "-255 ist hexadezimal **-FF**."),
    ("What is -5 in binary?", "-5 in binary is **-101**."),
    ("What is -255 in hex?", "-255 in hexadecimal is **-FF**."),
    ("42 in binär", "42 ist binär **101010**."),
])
def test_the_sign_is_kept_in_other_number_systems(text: str, erwartet: str) -> None:
    """Vorher fiel das Minus still weg: "-5 in binaer" -> "5 ist binaer 101"."""
    assert frage(text) == erwartet


@pytest.mark.parametrize(("text", "erwartet"), [
    ("Welcher Tag des Jahres ist heute?", "Heute ist der **336. Tag** des Jahres 2026."),
    ("Der wievielte Tag des Jahres ist der 31.12.2028?",
     "Der 31.12.2028 ist der **366. Tag** des Jahres 2028 (von 366)."),
    ("Der wievielte Tag des Jahres war der 1.3.2026?",
     "Der 01.03.2026 war der **60. Tag** des Jahres 2026 (von 365)."),
])
def test_the_day_of_the_year(text: str, erwartet: str) -> None:
    """Vorher: nur das heutige Datum -- und fuer ein anderes Datum gar keine Antwort."""
    assert frage(text).startswith(erwartet)


@pytest.mark.parametrize(("text", "erwartet"), [
    ("Was ist 10 % von 10 % von 1000?", "10 % von 10 % von 1.000 sind **10**."),
    ("Was ist 50 % von 20 % von 1.000?", "50 % von 20 % von 1.000 sind **100**."),
    ("Wieviel ist 50 % von 50 %?", "50 % von 50 % sind **25 %**."),
])
def test_a_percentage_of_a_percentage_of_a_number(text: str, erwartet: str) -> None:
    """Vorher fiel "von 1000" weg: "10 % von 10 % von 1000" -> "sind 1 %"."""
    assert frage(text) == erwartet


@pytest.mark.parametrize(("text", "erwartet"), [
    ("Welcher Tag ist nächsten Montag?", "Nächster Montag ist der **07.12.2026** (KW 50)."),
    ("Welches Datum hat der kommende Sonntag?", "Nächster Sonntag ist der **06.12.2026**"),
    ("Welches Datum war letzten Sonntag?", "Letzter Sonntag war der **29.11.2026**"),
    ("Welcher Tag ist nächster Mittwoch?", "Nächster Mittwoch ist der **09.12.2026**"),
    ("Welches Datum war letzten Mittwoch?", "Letzter Mittwoch war der **25.11.2026**"),
    ("Wann ist nächster Freitag?", "Nächster Freitag ist der **04.12.2026**"),
])
def test_next_and_last_weekday(text: str, erwartet: str) -> None:
    """Vorher kam auf "Welcher Tag ist naechsten Montag?" das Datum von heute."""
    assert frage(text).startswith(erwartet)


@pytest.mark.parametrize(("text", "erwartet"), [
    ("Wie viele Tage bis Weihnachten 2027?",
     "Bis Weihnachten (24.12.2027) sind es noch **387 Tage**."),
    ("Wie viele Tage bis Silvester 2027?",
     "Bis Silvester (31.12.2027) sind es noch **394 Tage**."),
    ("Wie viele Tage bis Ostern 2028?", "Bis Ostern (16.04.2028) sind es noch **501 Tage**."),
    ("Wie viele Tage bis Weihnachten 2025?", "Weihnachten (24.12.2025) war vor **343 Tagen**."),
    ("Wie viele Tage bis Weihnachten?", "Bis Weihnachten (24.12.2026) sind es noch **22 Tage**."),
])
def test_days_until_a_feast_in_a_given_year(text: str, erwartet: str) -> None:
    """Vorher: nur das Datum (Weihnachten, Silvester) -- und bei Ostern 2028 Ostern 2027."""
    assert frage(text) == erwartet


def test_today_reads_as_a_sentence() -> None:
    """Vorher: "zum 02.12.2026 ist heute." -- klein und mit "zum" am Satzanfang."""
    assert frage("Wie viele Tage bis zum 2.12.?") == "Der 02.12.2026 ist **heute**."


@pytest.mark.parametrize(("text", "erwartet"), [
    ("-300 °C in Kelvin", "-300 °C gibt es nicht: Das liegt unter dem absoluten Nullpunkt"),
    ("-500 Fahrenheit in Celsius", "-500 °F gibt es nicht"),
    ("-10 Kelvin in Celsius", "-10 K gibt es nicht"),
    ("-300 degrees Celsius to Kelvin", "-300 °C does not exist: it is below absolute zero "
                                       "(-273.15 °C"),
    ("-273,15 °C in Kelvin", "-273,15 °C sind **0 K**."),
])
def test_nothing_is_colder_than_absolute_zero(text: str, erwartet: str) -> None:
    """Vorher: "-300 °C in Kelvin" -> "-26,85 K"."""
    assert frage(text).startswith(erwartet)


def test_yard_is_also_a_german_word() -> None:
    """Vorher bekam "1 Yard in Meter" eine englische Antwort ("1 yard is 0.9144 meter")."""
    assert frage("1 Yard in Meter") == "1 Yard ist **0,9144 Meter**."
    assert frage("100 yards in meters") == "100 yards is **91.44 meters**."


def test_a_year_has_365_days() -> None:
    """Vorher: "1 Jahr ist 365,25 Tage" (der Mittelwert der Umrechnung)."""
    assert frage("Wie viele Tage hat ein Jahr?") == "Ein Jahr hat **365 Tage**, ein Schaltjahr 366."


@pytest.mark.parametrize(("text", "erwartet"), [
    ("When is next Friday?", "Next Friday is **Friday, December 4, 2026**."),
    ("What date is next Monday?", "Next Monday is **Monday, December 7, 2026**."),
    ("What day was last Sunday?", "Last Sunday was **Sunday, November 29, 2026**."),
    ("What is next Monday's date?", "Next Monday is **Monday, December 7, 2026**."),
    ("What was yesterday's date?", "Yesterday was **Tuesday, 1 December 2026**."),
])
def test_next_and_last_weekday_in_english(text: str, erwartet: str) -> None:
    """Wie auf Deutsch -- vorher "Sorry, I can't answer that"."""
    assert frage(text) == erwartet

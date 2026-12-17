"""17.1.1 (Teil 3): Aquaticy Standard -- Funde 197 bis 220 (je nachgestellt, vorher falsch)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from aquaticy import standard

JETZT = datetime(2026, 11, 19, 10, 30, tzinfo=ZoneInfo("Europe/Berlin"))


def frag(frage: str) -> str:
    return standard._antwort(frage, [], holen=lambda url: None, jetzt=JETZT)


@pytest.mark.parametrize("frage, antwort", [
    # Fund 197: Zahlen vergleichen -- vorher Wikipedia oder "kann ich nicht".
    ("Was ist größer, 0,5 oder 0,45?", "**0,5** ist größer als 0,45."),
    ("Was ist größer: 3 oder 5?", "**5** ist größer als 3."),
    ("Welche Zahl ist größer, 7 oder 12?", "**12** ist größer als 7."),
    ("Was ist kleiner, -3 oder -5?", "**-5** ist kleiner als -3."),
    ("Was ist mehr, 3 oder 5?", "**5** ist größer als 3."),
    ("Ist 0,5 größer als 0,45?", "Ja, 0,5 ist **größer** als 0,45."),
    ("Ist 9,11 größer als 9,9?", "Nein, 9,11 ist **kleiner** als 9,9."),
    ("Was ist größer, 4 oder 4?", "Beide Zahlen sind gleich groß (4)."),
    ("Which is bigger, 0.5 or 0.45?", "**0.5** is bigger than 0.45."),
    ("Which is less, 3 or 5?", "**3** is smaller than 5."),
    ("Is 9.11 bigger than 9.9?", "No, 9.11 is **smaller** than 9.9."),
])
def test_comparing_numbers(frage: str, antwort: str) -> None:
    assert frag(frage) == antwort


@pytest.mark.parametrize("frage, antwort", [
    # Funde 198 bis 201: englische Fragen bekamen deutsche Meldungen ("... is nicht definiert").
    ("Calculate 5/0", "You can't divide by zero – the result is undefined."),
    ("What is 10 divided by 0?", "You can't divide by zero – the result is undefined."),
    ("What is the square root of -4?",
     "The square root of a negative number is not a real number."),
    ("What is 2^5000?", "That gets too big – I don't calculate powers that high."),
    ("What is 200!?", "That gets too big – I calculate factorials up to 100."),
    # Fund 202: "(-8)^0,5" ging als Thema zu Wikipedia.
    ("Was ist (-8)^0,5?", "Dafür gibt es keine reelle Zahl als Ergebnis."),
    ("What is (-8)^0.5?", "There is no real number as a result."),
    # Deutsche Meldungen bleiben deutsch.
    ("Was ist 10 geteilt durch 0?",
     "Durch null kann man nicht teilen – das Ergebnis ist nicht definiert."),
    ("Was ist 2^5000?", "Das wird mir zu groß – so hohe Potenzen rechne ich nicht aus."),
])
def test_calculation_messages(frage: str, antwort: str) -> None:
    assert frag(frage) == antwort


@pytest.mark.parametrize("frage, antwort", [
    # Fund 203: "Was ist in 100 Tagen?" ging zu Wikipedia.
    ("Was ist in 100 Tagen?", "In 100 Tagen ist **Samstag, der 27.02.2027**."),
    ("Was war vor 100 Tagen?", "Vor 100 Tagen war **Dienstag, der 11.08.2026**."),
    ("Was ist in 3 Wochen?", "In 3 Wochen ist **Donnerstag, der 10.12.2026**."),
    # Fund 204: "Wie lange dauert es bis 18 Uhr?", "Wie viele Minuten bis 18:30?".
    ("Wie lange dauert es bis 18 Uhr?",
     "Bis 18:00 Uhr sind es noch **7 Stunden und 30 Minuten**."),
    ("Wie viele Minuten bis 18:45?", "Bis 18:45 Uhr sind es noch **8 Stunden und 15 Minuten**."),
    ("Wie lange noch bis 18 Uhr?", "Bis 18:00 Uhr sind es noch **7 Stunden und 30 Minuten**."),
])
def test_relative_dates_and_times(frage: str, antwort: str) -> None:
    assert frag(frage) == antwort


@pytest.mark.parametrize("frage, anfang", [
    # Fund 205 bis 207: muede, gut drauf, eine Korrektur.
    ("Ich bin müde", "Dann tut dir vielleicht eine kurze Pause gut"),
    ("Ich bin glücklich", "Das freut mich!"),
    ("Mir geht es gut", "Das freut mich!"),
    ("Das stimmt nicht", "Danke für den Hinweis!"),
    ("Nein, das ist falsch", "Danke für den Hinweis!"),
    ("I'm happy", "That's great to hear!"),
    ("That is not correct", "Thanks for letting me know!"),
    # Fund 208: "That's wrong" galt als deutsch und bekam die deutsche Absage.
    ("That's wrong", "Thanks for letting me know!"),
    # Fund 209 bis 212: Fragen an Aquaticy selbst -- auf Deutsch gab es Antworten.
    ("Who made you?", "I was programmed by Jonas."),
    # 1.2.1: Standard nennt sich nicht mehr "AI assistant", sondern ehrlich ein Programm.
    ("Are you human?", "No, I'm not a person. I'm a program"),
    ("How old are you?", "I don't count years, but versions."),
    # 1.2.1: Auch hier kein "As an AI" mehr -- Standard ist kein Sprachmodell.
    ("Do you like me?", "I have no feelings – I'm a program."),
])
def test_small_talk(frage: str, anfang: str) -> None:
    assert frag(frage).startswith(anfang), frag(frage)


def test_sad_stays_sad() -> None:
    assert frag("Mir geht es nicht gut").startswith("Das tut mir leid zu hören.")
    assert frag("I am sad").startswith("I'm sorry to hear that.")


@pytest.mark.parametrize("frage, antwort", [
    # Waehrung auch im Englischen und im Plural (Erweiterung von Fund 194).
    ("What is 15% of 80 dollars?", "15 % of 80 $ is **12 $**."),
    ("What is 20% of 50 euros?", "20 % of 50 € is **10 €**."),
    ("What is 15% of 200?", "15 % of 200 is **30**."),
    # "Wann ist der …?" (Fund 195) genauer: Schaltjahr, ungueltige Tage, Zahlen-Datum, keine
    # Feiertage vor ihrer Einfuehrung.
    ("Wann ist der 29. Februar?", "Der 29.02.2028 ist ein **Dienstag** – in 467 Tagen."),
    ("Wann ist der 31. Februar?", "Einen 31. Februar gibt es nicht."),
    ("Wann ist der 24.12.?", "Der 24.12.2026 ist ein **Donnerstag** – in 35 Tagen."),
    ("Wann ist der 1. Mai 1900?", "Der 01.05.1900 ist ein **Dienstag** – vor 46.223 Tagen."),
])
def test_extensions_of_part_two(frage: str, antwort: str) -> None:
    assert frag(frage) == antwort


@pytest.mark.parametrize("frage, antwort", [
    # Fund 213: "man" und "ich" wurden mitbuchstabiert ("M – A – N – A – Q – …").
    ("Wie buchstabiert man Aquaticy?", "A – Q – U – A – T – I – C – Y"),
    ("Wie buchstabiere ich Rhythmus?", "R – H – Y – T – H – M – U – S"),
    ("Buchstabiere mir das Wort Haus", "H – A – U – S"),
    # Fund 214: "How do you spell …?" bekam "Sorry".
    ("How do you spell Aquaticy?", "A – Q – U – A – T – I – C – Y"),
    ("Spell Aquaticy", "A – Q – U – A – T – I – C – Y"),
    # Fund 215: "Zähle die Vokale in Banane" ging nicht.
    ("Zähle die Vokale in Banane", "„Banane“ hat **3 Vokale**."),
    ("Zähl mal die Konsonanten in Banane", "„Banane“ hat **3 Konsonanten**."),
])
def test_spelling_and_vowels(frage: str, antwort: str) -> None:
    assert frag(frage) == antwort


def test_spell_my_name_is_not_spelled() -> None:
    assert "M – Y" not in frag("Spell my name")


@pytest.mark.parametrize("frage, antwort", [
    # Fund 216: Palindrom auf Englisch ("Ist Anna ein Palindrom?" ging).
    ("Is racecar a palindrome?",
     "Yes, “racecar” is a palindrome – the same forwards and backwards."),
    ("Is hello a palindrome?",
     "No, “hello” is not a palindrome. Backwards it reads “olleh”."),
    # Fund 217: Gross- und Kleinschreibung auf Englisch.
    ("hello world in uppercase", "HELLO WORLD"),
    ("Convert hello to uppercase", "HELLO"),
    ("HELLO in lowercase", "hello"),
    # Fund 218: "How long until Friday?".
    ("How long until Friday?", "There is **1 day** until Friday."),
    ("How many days until Thursday?", "There are **7 days** until Thursday."),
    # Fund 219: "How long until 6 pm?".
    ("How long until 6 pm?", "There are **7 hours and 30 minutes** until 18:00."),
    ("How many hours until 18:00?", "There are **7 hours and 30 minutes** until 18:00."),
    ("How long until midnight?", "There are **13 hours and 30 minutes** until midnight."),
    # Fund 220: Hex auf Englisch klein ("ff"), auf Deutsch gross ("FF").
    ("What is 255 in hex?", "255 in hexadecimal is **FF**."),
    ("What is 3054 in hex?", "3,054 in hexadecimal is **BEE**."),
])
def test_english_forms_that_worked_in_german_part_three(frage: str, antwort: str) -> None:
    assert frag(frage) == antwort

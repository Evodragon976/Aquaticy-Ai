"""21.1.3: Was eine Stimme sonst verschluckt, schreibt Aquaticy vorher aus.

Am echten Studio nachgehoert: "12,50 €" klang wie "zwölf von fünfzig", "250 g Mehl" wie "Gemäl".
"""

from __future__ import annotations

import random
import time

import pytest

from aquaticy.aussprache import jahreszahl, sprechbar, zahlwort


@pytest.mark.parametrize(("n", "deutsch", "englisch"), [
    (0, "null", "zero"), (1, "eins", "one"), (7, "sieben", "seven"), (12, "zwölf", "twelve"),
    (16, "sechzehn", "sixteen"), (17, "siebzehn", "seventeen"), (21, "einundzwanzig", "twenty-one"),
    (30, "dreißig", "thirty"), (99, "neunundneunzig", "ninety-nine"),
    (101, "einhunderteins", "one hundred one"), (111, "einhundertelf", "one hundred eleven"),
    (1000, "eintausend", "one thousand"), (21_000, "einundzwanzigtausend", "twenty-one thousand"),
    (1_000_000, "eine Million", "one million"),
    (2_500_001, "zwei Millionen fünfhunderttausendeins",
     "two million five hundred thousand one"),
    (-5, "minus fünf", "minus five")])
def test_numbers_in_words(n: int, deutsch: str, englisch: str) -> None:
    assert zahlwort(n) == deutsch and zahlwort(n, "en") == englisch


@pytest.mark.parametrize(("n", "deutsch", "englisch"), [
    (1984, "neunzehnhundertvierundachtzig", "nineteen eighty-four"),
    (1901, "neunzehnhunderteins", "nineteen oh one"),
    (2005, "zweitausendfünf", "two thousand five"),
    (2026, "zweitausendsechsundzwanzig", "twenty twenty-six"),
    (800, "achthundert", "eight hundred")])
def test_years(n: int, deutsch: str, englisch: str) -> None:
    assert jahreszahl(n) == deutsch and jahreszahl(n, "en") == englisch


@pytest.mark.parametrize(("text", "gesagt"), [
    ("Das kostet z. B. 12,50 € im Monat.",
     "Das kostet zum Beispiel zwölf Euro fünfzig im Monat."),
    ("0,99 € oder 1 €", "neunundneunzig Cent oder ein Euro"),
    ("3,5 Mio. € und 2 Mrd. $", "drei Komma fünf Millionen Euro und zwei Milliarden Dollar"),
    ("1.200 EUR/Monat und 0,30 €/kWh",
     "eintausendzweihundert Euro pro Monat und dreißig Cent pro Kilowattstunde"),
    ("Es sind ca. -5 °C bei 15 km/h.",
     "Es sind etwa minus fünf Grad bei fünfzehn Kilometer pro Stunde."),
    ("Nimm 2 EL Öl und 250 g Mehl.", "Nimm zwei Esslöffel Öl und zweihundertfünfzig Gramm Mehl."),
    ("1 Tasse, 1 Ei und 1/2 TL Salz", "eine Tasse, ein Ei und ein halber Teelöffel Salz"),
    ("2½ Stunden, 1/2 h, ¼ l", "zweieinhalb Stunden, eine halbe Stunde, ein Viertel Liter"),
    ("Es dauert 1,5 Std.", "Es dauert eins Komma fünf Stunden."),
    ("85 % der 1. Klasse", "fünfundachtzig Prozent der ersten Klasse"),
    ("Am 31.12.2026 um 18:30 Uhr.",
     "Am einunddreißigsten Dezember zweitausendsechsundzwanzig um achtzehn Uhr dreißig."),
    ("Es ist 14:05 Uhr.", "Es ist vierzehn Uhr fünf."), ("um 1:00 Uhr", "um ein Uhr"),
    ("9:00–17:00 Uhr", "neun Uhr bis siebzehn Uhr"), ("8-12 Minuten", "acht bis zwölf Minuten"),
    ("Freitag, 1. Mai", "Freitag, erster Mai"), ("Am 3. und 4. Mai", "Am dritten und vierten Mai"),
    ("vom 24.12. bis 26.12.", "vom vierundzwanzigsten Dezember bis sechsundzwanzigsten Dezember"),
    ("Im 19. Jahrhundert, der 2. Weltkrieg",
     "Im neunzehnten Jahrhundert, der zweite Weltkrieg"),
    ("Es waren 3. Danach kam keiner.", "Es waren drei. Danach kam keiner."),
    ("1984 erschien es. 1984 Menschen kamen.", "neunzehnhundertvierundachtzig erschien es. "
     "eintausendneunhundertvierundachtzig Menschen kamen."),
    ("die 90er Jahre", "die neunziger Jahre"),
    ("Fassung 21.1.3 braucht Python 3.11.",
     "Fassung einundzwanzig Punkt eins Punkt drei braucht Python drei Punkt elf."),
    ("2.000.000 Menschen", "zwei Millionen Menschen"),
    ("Ruf 0151 23456 an.", "Ruf null eins fünf eins, zwei drei vier fünf sechs an."),
    ("5 * 3 = 15", "fünf mal drei ist gleich fünfzehn"),
    ("10 - 5 = 5", "zehn minus fünf ist gleich fünf"),
    ("Es endete 2:1.", "Es endete zwei zu eins."),
    ("GPT-4, 5G und H₂O", "GPT vier, fünf G und H zwei O"), ("3x täglich", "dreimal täglich"),
    ("Tom & Lisa, Goethestr. 12, Gleis 7 usw.",
     "Tom und Lisa, Goethestraße zwölf, Gleis sieben und so weiter."),
    ("Prof. Dr. Maier, S. 12, vgl. Abb. 3",
     "Professor Doktor Maier, Seite zwölf, vergleiche Abbildung drei"),
    ("Er sagte: „Ohne Zahl bleibt alles gleich.“", "Er sagte: Ohne Zahl bleibt alles gleich."),
])
def test_german(text: str, gesagt: str) -> None:
    assert sprechbar(text, "de") == gesagt


@pytest.mark.parametrize(("text", "gesagt"), [
    ("It costs $12.50, e.g. at 8:30 a.m.",
     "It costs twelve dollars fifty, for example at eight thirty a m"),
    ("$1, €5/month, £0.99", "one dollar, five euros per month, ninety-nine pence"),
    ("20 °C, 85% and 30 mph",
     "twenty degrees Celsius, eighty-five percent and thirty miles per hour"),
    ("On December 31, 2026 at 18:05.",
     "On December thirty-first, twenty twenty-six at eighteen oh five."),
    ("Since 1984, 1,250 people",
     "Since nineteen eighty-four, one thousand two hundred fifty people"),
    ("the 21st, 3.5 km", "the twenty-first, three point five kilometers"),
    ("Version 21.1.3 at 8:00", "Version twenty-one point one point three at eight o'clock"),
])
def test_english(text: str, gesagt: str) -> None:
    assert sprechbar(text, "en") == gesagt


def test_other_languages_stay_as_they_are() -> None:
    assert sprechbar("Il y a 12,50 € et 3 km.", "fr") == "Il y a 12,50 € et 3 km."


def test_nonsense_never_breaks_it() -> None:
    """Zufaellige Zeichen: kein Absturz, keine Ziffer uebrig, und es dauert nicht ewig."""
    wuerfel = random.Random(2113)
    zeichen = list("0123456789" * 3 + ".,:;-–/+*=%€$°²½ ()[]\n" + "abzuhrUhrMaigkmlEL&§@#x×~")
    beginn = time.monotonic()
    for _ in range(1500):
        text = "".join(wuerfel.choices(zeichen, k=wuerfel.randint(1, 90)))
        for sprache in ("de", "en"):
            gesagt = sprechbar(text, sprache)
            assert not any(z in "0123456789" for z in gesagt), (text, gesagt)
    for boese in ("1" * 800, "1." * 400, "1-" * 400, "0 1" * 260, "9:" * 400, "1/2 " * 200,
                  "31.12." * 130, " " * 800, "€" * 800, "1,1" * 260):
        sprechbar(boese, "de")
        sprechbar(boese, "en")
    assert time.monotonic() - beginn < 20

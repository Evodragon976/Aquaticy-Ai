"""19.0.1: Aquaticy Standard, Rechner, Smalltalk, Standard-Ort und Gedaechtnis.

Gefunden mit /code-review. Jeder Test scheitert auf dem Stand 19.0.0.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

from aquaticy import autoort, memory_auto, smalltalk, standard
from aquaticy.calc import calculate_pretty

JETZT = datetime(2026, 12, 4, 10, 0)


# -- Rechnen ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("frage", "antwort"), [
    ("sqrt(-4)", "Dafür gibt es keine reelle Zahl als Ergebnis."),
    ("log(-1)", "Dafür gibt es keine reelle Zahl als Ergebnis."),
    ("ln(0)", "Das ist für diese Zahl nicht definiert."),
    ("tan(90)", "Das ist für diese Zahl nicht definiert."),
])
def test_function_errors_are_not_called_division_by_zero(frage: str, antwort: str) -> None:
    assert standard.antwort(frage) == antwort


def test_tiny_function_results_are_computed() -> None:
    """repr(1.7e-06) hat ein "e" -- die Zeichenpruefung liess die Rechnung dann fallen."""
    assert standard.antwort("sin(0.0001)") == "**0,00000174533**"
    assert standard.antwort("sin(30)") == "**0,5**"


def test_a_too_long_expression_gets_an_answer() -> None:
    assert standard.antwort("Was ist 100! + 100!") == "Der Ausdruck ist mir zu lang."


def test_large_float_results_are_not_given_invented_digits() -> None:
    assert calculate_pretty("1000**12/1") == "1e+36"
    assert calculate_pretty("2**40") == "1099511627776"


def test_adding_zero_percent_is_called_plus() -> None:
    assert standard.antwort("100 plus 0 %").startswith("100 plus 0 %")


def test_a_tip_on_the_same_amount_as_the_percentage() -> None:
    text = standard.trinkgeld("15 % Trinkgeld auf 15 Euro")
    assert "15 % Trinkgeld auf 15,00 €" in text and "**2,25 €**" in text


# -- Kalender --------------------------------------------------------------------------------


@pytest.mark.parametrize("frage", ["Welche Einheit hat die Kraft?", "Was ist eine Maßeinheit?",
                                   "Wann wurde die Einheit Watt eingeführt?"])
def test_units_are_not_holidays(frage: str) -> None:
    assert standard.feiertag(frage, JETZT.date()) == ""


def test_the_day_of_german_unity_is_still_found() -> None:
    assert "03.10.2027" in standard.feiertag("Wann ist der Tag der Deutschen Einheit?",
                                             JETZT.date())


def test_new_year_with_a_year_is_that_new_year() -> None:
    text = standard.zeit("Wie viele Tage bis Neujahr 2028?", JETZT)
    assert "01.01.2028" in text and "393 Tage" in text


@pytest.mark.parametrize(("jahr", "tag"), [(2023, 22), (2024, 20), (2026, 18), (2028, 22),
                                           (2034, 22)])
def test_day_of_repentance_is_the_wednesday_before_23_november(jahr: int, tag: int) -> None:
    assert standard.anlaesse(jahr)["buss- und bettag"][1] == date(jahr, 11, tag)
    assert standard.anlaesse(jahr)["buss und bettag"][1] == date(jahr, 11, tag)


@pytest.mark.parametrize("frage", ["What day is Christmas 0000?",
                                   "When is Mother's Day 9999?"])
def test_english_years_outside_the_calendar_get_an_answer(frage: str) -> None:
    assert standard.antwort(frage) == standard.JAHR_AUSSERHALB_EN


# -- Waehrungen ------------------------------------------------------------------------------


@pytest.mark.parametrize(("frage", "code"), [("Kurs Euro dänische Krone", "DKK"),
                                             ("100 Euro in norwegische Kronen", "NOK"),
                                             ("100 Euro in schwedische Kronen", "SEK")])
def test_danish_and_norwegian_krone_are_not_swedish(frage: str, code: str) -> None:
    abgerufen: list[str] = []

    def holen(url: str) -> dict:
        abgerufen.append(url)
        return {"rates": {code: 7.5}, "amount": 1, "base": "EUR", "date": "2026-12-03"}

    assert code in standard.waehrung(frage, holen)
    assert abgerufen and abgerufen[-1].endswith("to=" + code)


# -- Sonne (englisch) ------------------------------------------------------------------------


def test_odd_sunrise_times_do_not_break_the_english_answer() -> None:
    def holen(url: str) -> dict:
        if "geocoding" in url:
            return {"results": [{"name": "Berlin", "latitude": 52.5, "longitude": 13.4,
                                 "country": "Deutschland", "timezone": "Europe/Berlin"}]}
        return {"daily": {"time": ["2026-12-04"], "sunrise": ["2026-12-04T08:1x"],
                          "sunset": ["2026-12-04T15:5x"], "temperature_2m_max": [3],
                          "temperature_2m_min": [-1], "precipitation_probability_max": [10],
                          "weather_code": [3], "wind_speed_10m_max": [10]},
                "current": {"temperature_2m": 2, "weather_code": 3}}

    text = standard.antwort("When is sunrise in Berlin?", holen=holen, jetzt=JETZT)
    assert text != standard.FEHLER_TEXT


# -- Smalltalk -------------------------------------------------------------------------------


def test_the_number_123_is_not_a_connection_test() -> None:
    assert smalltalk.art_von("123") is None
    assert smalltalk.art_von("1 2 3").name == "test"


# -- Standard-Ort ----------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["Finde den Fehler im Code", "Gibt es das auch in Blau?",
                                  "Zeig mir die Datei im Ordner Downloads"])
def test_ordinary_nouns_are_not_places(text: str) -> None:
    assert autoort.orte_in(text) == []


@pytest.mark.parametrize(("text", "ort"), [("Finde Hotels in Mexico City", "Mexico City"),
                                           ("Restaurants in Luxemburg", "Luxemburg")])
def test_cities_named_like_countries_are_places(text: str, ort: str) -> None:
    assert autoort.orte_in(text) == [ort]


def test_a_new_place_can_still_be_learned_after_twelve(tmp_path: Path) -> None:
    aktuell = {"lang": "de", "country": "de", "location": ""}
    for stadt in ("Aachen", "Bonn", "Celle", "Dresden", "Essen", "Fulda", "Gera", "Hagen",
                  "Jena", "Kiel", "Lahr", "Mainz"):
        autoort.lernen(tmp_path, f"Wetter in {stadt}", aktuell)
    ergebnis: list[dict[str, str]] = []
    for _ in range(5):
        ergebnis = autoort.lernen(tmp_path, "Wetter in Zwickau", aktuell) or ergebnis
    assert {"feld": "location", "wert": "Zwickau"} in ergebnis


def test_french_and_spanish_common_words_count() -> None:
    assert "aujourd'hui" in autoort.WOERTER["fr"]
    assert {"de", "en"} <= set(autoort.WOERTER["es"])


# -- Gedaechtnis -----------------------------------------------------------------------------


def test_the_home_town_ends_before_with_and_at() -> None:
    assert [f.text for f in memory_auto.extract("Ich wohne in Berlin mit meiner Familie.")] == [
        "Wohnt in Berlin."]
    assert [f.text for f in memory_auto.extract("Ich arbeite als Lehrer bei der Stadt Köln.")] \
        == ["Arbeitet als Lehrer."]


def test_approving_something_is_not_a_name() -> None:
    assert memory_auto.extract("Ich heiße Ihre Entscheidung gut.") == []
    assert memory_auto.extract("Ich heiße deinen Vorschlag gut.") == []
    assert [f.text for f in memory_auto.extract("Ich heiße Meinhard.")] == [
        "Der Nutzer heißt Meinhard."]

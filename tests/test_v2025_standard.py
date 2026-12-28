"""20.2.5: Falsche Antworten von Aquaticy Standard -- gefunden mit Fragen, deren Antwort feststeht.

Jede Zeile hier bekam vorher eine falsche Antwort (nicht nur "kann ich nicht"). Kein Test braucht
Netz: ``quelle`` spielt Ortssuche, Wetterdienst und Wechselkurse.
"""

from __future__ import annotations

import random
import re
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest

from aquaticy import faktenbank, kontext, nachrichten, standard, weltsprachen

#: Donnerstag, der 19. November 2026.
JETZT = datetime(2026, 11, 19, 14, 30, tzinfo=ZoneInfo("Europe/Berlin"))
HEUTE = JETZT.date()
KURSE = {"EUR": 1.0, "USD": 1.1, "GBP": 0.8, "CAD": 1.6, "AUD": 2.0, "CZK": 25.0, "TRY": 40.0,
         "SEK": 11.5}


def quelle(url: str) -> Any:
    """Tag i hat höchstens 20 + i Grad, tiefstens 10 + i, Regen 10 * i Prozent."""
    werte = parse_qs(urlsplit(url).query)
    if "geocoding" in url:
        name = werte["name"][0]
        zone = "Australia/Sydney" if name == "Sydney" else "Europe/Berlin"
        return {"results": [{"name": name, "latitude": 50 if name != "Sydney" else -33,
                             "longitude": 7.0, "timezone": zone}]}
    if "forecast" in url:
        # In Sydney ist es schon Freitag.
        beginn = HEUTE + timedelta(days=1 if "latitude=-33" in url else 0)
        tage = [(beginn + timedelta(days=i)).isoformat() for i in range(7)]
        return {"daily": {"time": tage, "weather_code": [3] * 7,
                          "temperature_2m_max": [20 + i for i in range(7)],
                          "temperature_2m_min": [10 + i for i in range(7)],
                          "precipitation_probability_max": [10 * i for i in range(7)],
                          "sunrise": [t + "T07:50" for t in tage],
                          "sunset": [t + "T16:30" for t in tage]},
                "current": {"temperature_2m": 15.0}}
    if "frankfurter" in url:
        von, nach = werte["from"][0], werte["to"][0]
        if von in KURSE and nach in KURSE:
            return {"date": "2026-11-18", "rates": {nach: KURSE[nach] / KURSE[von]}}
    if "tagesschau" in url:
        return {"news": [{"title": "Meldung A", "shareURL": "https://www.tagesschau.de/a"}]}
    return None


def frag(text: str, verlauf: list[dict[str, Any]] | None = None) -> str:
    return standard._antwort(text, verlauf or [], holen=quelle, jetzt=JETZT,
                             wuerfel=random.Random(1))


# -- Welcher Tag ---------------------------------------------------------------------------------

@pytest.mark.parametrize("frage", [
    "Wie war das Wetter gestern in Köln?", "Wie war das Wetter vorgestern in Köln?",
    "Wie war das Wetter letzte Woche in Köln?", "Wie war das Wetter vor drei Tagen in Köln?",
    "Wetter in Köln am 18.11.2026", "Wie war das Wetter 1990 in Köln?",
    "Wie war das Wetter gestern?",
])
def test_past_weather_is_not_answered_with_today(frage: str) -> None:
    assert frag(frage).startswith("Vergangenes Wetter kenne ich leider nicht")


@pytest.mark.parametrize("frage, grad", [
    ("Wetter am 22.11. in Köln", "13 bis 23 °C"),
    ("Wetter in Köln am 22. November", "13 bis 23 °C"),
    ("Wetter in Köln am 22.", "13 bis 23 °C"), ("Wetter Köln 21.11", "12 bis 22 °C"),
])
def test_a_calendar_date_shows_that_day(frage: str, grad: str) -> None:
    antwort = frag(frage)
    assert grad in antwort and "20 °C" not in antwort


@pytest.mark.parametrize("frage", [
    "Wetter am 24. Dezember in Köln", "Wetter an Weihnachten in Köln",
    "Wetter in Köln über Silvester",
    "Wetter in zwei Wochen in Köln", "Wetter in einem Monat in Köln",
    "Wetter übernächste Woche in Köln",
    "Wetter nächsten Donnerstag in Köln", "Wie warm ist es im Januar in Köln?",
    "Brauche ich in zehn Tagen in Köln einen Schirm?", "Was ziehe ich in zwei Wochen in Köln an?",
    "Wann geht am 24. Dezember die Sonne in Köln auf?", "Wetter am 31.11. in Köln",
])
def test_days_beyond_the_forecast_say_so(frage: str) -> None:
    assert "nicht vorausschauen – nur sieben Tage" in frag(frage)


@pytest.mark.parametrize("frage, tage", [
    ("heute und morgen", [0, 1]), ("morgen und übermorgen", [1, 2]),
    ("von Freitag bis Sonntag", [1, 2, 3]), ("bis Sonntag", [0, 1, 2, 3]),
    ("Samstag und Sonntag", [2, 3]), ("ab Samstag", [2, 3, 4, 5, 6]),
    ("in den nächsten 3 Tagen", [0, 1, 2]),
    ("heute Morgen", [0]), ("Samstag Morgen", [2]), ("Samstagabend", [2]), ("morgen früh", [1]),
    ("nächsten Donnerstag", [7]), ("am Donnerstag", [0]), ("nächsten Montag", [4]),
    ("übernächstes Wochenende", [9, 10]), ("am Wochenende", [2, 3]),
    ("Gestern hat es geregnet, wie wird es heute", [0]),
    ("heute vor einem Jahr", [-1]),
])
def test_the_meant_days(frage: str, tage: list[int]) -> None:
    assert standard.tage_aus(standard.falten(frage), HEUTE) == tage


def test_christmas_during_christmas_and_next_weekend_on_a_saturday() -> None:
    assert standard.tage_aus("an weihnachten", date(2026, 12, 25)) == [0]
    assert standard.tage_aus("naechstes wochenende", date(2026, 11, 21)) == [7, 8]


def test_the_first_forecast_day_is_today_at_the_place() -> None:
    antwort = frag("Wetter am Samstag in Sydney")
    assert "11 bis 21 °C" in antwort and "Morgen in Sydney" in antwort, "dort ist schon Freitag"


def test_several_places_show_every_asked_day() -> None:
    antwort = frag("Wetter am Wochenende in Köln und Berlin")
    assert antwort.count("bis 22 °C") == 2 and antwort.count("bis 23 °C") == 2


@pytest.mark.parametrize("frage, teil", [
    ("Weather in London on November 22", "13 – 23 °C"),
    ("Weather in London on Nov 22nd", "13 – 23 °C"),
    ("How was the weather in London yesterday?", "past weather"),
    ("Weather in London last week", "past weather"),
    ("Weather in London in two weeks", "seven days"),
    ("Weather in London at Christmas", "seven days"),
    ("Weather in London for the next 3 days", "12 – 22 °C"),
    ("Weather in London today and tomorrow", "11 – 21 °C"),
])
def test_english_days(frage: str, teil: str) -> None:
    assert teil in frag(frage)


# -- Welcher Ort ---------------------------------------------------------------------------------

@pytest.mark.parametrize("frage, orte", [
    # Artikel mitten im Namen
    ("Wetter in Rothenburg ob der Tauber", ["Rothenburg ob der Tauber"]),
    ("Wetter in Frankfurt an der Oder morgen", ["Frankfurt an der Oder"]),
    ("Wetter Bad Homburg vor der Höhe", ["Bad Homburg vor der Höhe"]),
    ("Wetter in Den Haag", ["Den Haag"]),
    # Klammer, Komma, Apostroph, Datum und Uhrzeit dahinter
    ("Wetter in Halle (Saale)", ["Halle (Saale)"]), ("Wetter in L'Aquila", ["L'Aquila"]),
    ("Wetter in Köln, Berlin und Hamburg", ["Köln", "Berlin", "Hamburg"]),
    ("Ich bin in Köln, wie wird das Wetter?", ["Köln"]),
    ("Wetter in Köln am 24. Dezember", ["Köln"]), ("Wetter in Köln um 20 Uhr", ["Köln"]),
    ("Wetter in 50667 Köln", ["Köln"]),
    # Verhaeltniswoerter gehoeren nicht zum Namen
    ("Wetter auf Mallorca", ["Mallorca"]), ("Wetter auf den Kanaren", ["Kanaren"]),
    ("Wetter an der Ostsee", ["Ostsee"]),
    ("Ich fahre morgen nach Köln, wie wird das Wetter?", ["Köln"]),
    # Was dahinter steht, auch nicht
    ("Kannst du mir das Wetter in Köln zeigen?", ["Köln"]),
    ("Wird es in Köln morgen schön?", ["Köln"]),
    ("Wird es morgen in Köln kälter als heute?", ["Köln"]),
    ("Regnet es in Köln oder nicht?", ["Köln"]),
    ("Kann ich heute in Köln draußen Wäsche trocknen?", ["Köln"]),
    # Orte, die wie Fuellwoerter heissen
    ("Wetter in Baden-Baden", ["Baden-Baden"]), ("Wetter in Baden bei Wien", ["Baden bei Wien"]),
    ("Wetter in Laufen", ["Laufen"]),
    # Zwei Namen mit "und", die ein Ort sind; und was kein Ort ist
    ("Wetter in Trinidad und Tobago", ["Trinidad und Tobago"]),
    ("Wetter für eine Radtour in Köln", ["Köln"]), ("Wetter in der Nähe von Aachen", ["Aachen"]),
    ("Wetter am Strand in Rimini", ["Rimini"]), ("Wetter in 3 Tagen", []), ("Wetter im Sommer", []),
    ("Was soll ich für die Party anziehen?", []), ("wetter in köln bitte", ["köln"]),
])
def test_the_place_of_a_question(frage: str, orte: list[str]) -> None:
    assert standard.orte_aus(frage) == orte


# -- Fragen, die gar nicht das Wetter, die Nachrichten oder ein Datum meinen ---------------------

ORT_FRAGEN = (standard.ORT_FRAGE, "For which place", "einen Ort namens")


@pytest.mark.parametrize("frage", [
    "Wer singt Sonne?", "Wie wasche ich eine Jacke?", "Was passiert bei einem Gewitter?",
    "Wie weit ist die Sonne entfernt?", "Bei wie viel Grad kocht Wasser?",
    "Wie wird es mit der Welt weitergehen?", "Ist es kalt auf dem Mars?",
    "Who sings Umbrella?", "What causes wind?", "How do I wash a jacket?", "Is it cold in space?",
])
def test_knowledge_questions_do_not_ask_for_a_place(frage: str) -> None:
    assert not any(t in frag(frage) for t in ORT_FRAGEN)


@pytest.mark.parametrize("frage", [
    "Was sind Fake News?", "Wem gehört Fox News?", "Was sind gute Nachrichten?",
    "What is fake news?",
    "Who owns Fox News?", "Is Fox News reliable?", "Schlagzeilen von 1989", "News from last year",
])
def test_these_are_no_requests_for_todays_headlines(frage: str) -> None:
    assert "Meldung A" not in frag(frage)
    assert "Meldung A" in frag("Was sind die neuesten Nachrichten?")


@pytest.mark.parametrize("frage, falsch", [
    ("Wie heißen die 3 Hexen in Macbeth?", "hexadezimal"),
    ("Nenne 5 römische Götter", "römisch **V"),
    ("Was sind 2 duale Studiengänge?", "binär"), ("Wer hat am 24. Dezember Geburtstag?", "deinem"),
    ("Warum ist der 3. Oktober ein Feiertag?", "Ja,"),
    ("Seit wann ist der 1. Mai ein Feiertag?", "Ja,"),
    ("Welches Sternzeichen hat Angela Merkel?", "Sag mir das Datum"),
    ("Schreibt man Haus groß?", "MAN"), ("Schreibt man heute klein?", "man heute"),
    ("Sortiere die Dateien nach Datum und Größe", "Sortiert"),
    ("Seid oder seit?", "Ich würde sagen"), ("Heißt es der oder das Laptop?", "Ich würde sagen"),
    ("Erzähl mir etwas über Würfel", "Gewürfelt"), ("Is a full moon dangerous?", "gibbous"),
    ("Wie viele Kalorien hat ein Kilo Körperfett?", "Das geht nicht"),
    ("Welche Währung hatte Italien vor dem Euro?", "bezahlt man mit"),
    ("Wie viele Einwohner hat die Hauptstadt von Japan?", "ist **Tokio**"),
    ("Wer hat die Hauptstadt von Brasilien geplant?", "**Brasília**"),
    ("Welche Sprachen lernt man in Deutschland in der Schule?", "Amtssprache"),
    ("Wie hoch ist die Schallgeschwindigkeit in Wasser?", "343"),
    ("Warum ist die Lichtgeschwindigkeit konstant?", "299.792.458"),
    ("Wie tief ist der größte Ozean?", "Pazifik"), ("Wie groß ist der größte Planet?", "Jupiter"),
    ("Wie viele Knochen hat ein Mensch bei der Geburt?", "206"),
])
def test_a_fixed_answer_only_for_its_own_question(frage: str, falsch: str) -> None:
    assert falsch not in frag(frage)


# -- Das bleibt ----------------------------------------------------------------------------------

@pytest.mark.parametrize("frage, teil", [
    ("Was ist die Hauptstadt der Schweiz?", "**Bern**"),
    ("Ist Sydney die Hauptstadt von Australien?",
                                                          "**Canberra**"),
    ("Womit bezahlt man in Polen?", "**Złoty**"),
    ("Welche Sprache spricht man in Marokko?", "Tamazight"),
    ("Welche Sprachen spricht man in Peru?", "Quechua"), ("Wie hoch ist die Lichtgeschwindigkeit?",
                                                           "299.792.458"),
    ("Wie viele Knochen hat ein Mensch?", "206"), ("Größter Ozean", "Pazifik"),
    ("25 in binär", "**11001**"), ("255 in hexadezimal", "**FF**"),
    ("2026 in römischen Zahlen", "MMXXVI"),
    ("Welches Sternzeichen bin ich?", "Sag mir das Datum"),
    ("Pizza oder Pasta?", "Ich würde sagen"),
    ("Schreibe hallo groß", "HALLO"), ("Sortiere Birne und Apfel", "Apfel, Birne"),
    ("Ist der 3. Oktober ein Feiertag?", "Ja"), ("Wann ist Vollmond?", "Vollmond"),
    ("Mein Geburtstag ist am 20.11.", "Morgen ist dein Geburtstag"),
])
def test_what_still_gets_its_fixed_answer(frage: str, teil: str) -> None:
    assert teil in frag(frage)


# -- Falsch gerechnet oder falsch gelesen --------------------------------------------------------

@pytest.mark.parametrize("frage, erwartet", [
    ("100 kanadische Dollar in Euro", "100 CAD sind **62,5 EUR**"),
    ("100 Euro in australische Dollar", "100 EUR sind **200 AUD**"),
    ("100 tschechische Kronen in Euro", "100 CZK sind **4 EUR**"),
    ("100 türkische Lira in Euro", "100 TRY sind **2,5 EUR**"),
    ("100 alte Dollar in Euro", "100 USD sind **90,91 EUR**"),
    ("100 ägyptische Pfund in Euro", "Für „ägyptische Pfund“ habe ich leider keinen Kurs"),
    ("100 Euro in Schweizer Franken", "Die Wechselkurse lassen sich gerade nicht abrufen"),
])
def test_the_currency_of_the_named_country(frage: str, erwartet: str) -> None:
    assert frag(frage).startswith(erwartet)


@pytest.mark.parametrize("frage, erwartet", [
    ("Fläche eines Dreiecks mit den Seiten 3, 4 und 5", "**6**"),
    ("Fläche eines Dreiecks mit den Seiten 5 cm, 6 cm und 7 cm", "**14,7**"),
    ("Fläche eines Dreiecks mit den Seiten 1, 2 und 9", "gibt es nicht"),
    ("Fläche eines Dreiecks mit Grundseite 4 und Höhe 5", "**10**"),
    ("Wie viele Kalorien hat ein Kilo Äpfel?", "**520 kcal**"),
    ("Wann war die letzte Zeitumstellung?", "**Sonntag, 25.10.2026**"),
    ("Welcher Wochentag war mein Geburtstag am 12.4.1985?", "**Freitag**"),
    ("Tom hat am 5. März Geburtstag", "Der 05.03. ist in 106 Tagen"),
    ("Sortiere absteigend: 3, 1, 2", "Sortiert: **3, 2, 1**"),
    ("Schreibe das Wort Hallo rückwärts", "„Hallo“ rückwärts ist **ollaH**."),
    ("Buchstabiere bitte Haus", "H – A – U – S"),
    ("Schreibe bitte hallo in Großbuchstaben", "HALLO"),
])
def test_the_right_result(frage: str, erwartet: str) -> None:
    assert erwartet in frag(frage)


def test_or_not_is_answered_with_yes_or_no() -> None:
    assert re.fullmatch(r"I'd say: \*\*(Yes|No)\*\*\.", frag("Should I text him or not?"))


@pytest.mark.parametrize("text, zitat", [
    ("Was ist 2*3?", "Was ist 2*3?"), ("my_func in C#", "my_func in C#"),
    ("__init__.py öffnen", "__init__.py öffnen"), ("**Fett** und *kursiv*", "Fett und kursiv"),
    ("# Titel\n- Punkt", "Titel\nPunkt"), ("5 > 3", "5 > 3"),
])
def test_a_quoted_message_keeps_its_characters(text: str, zitat: str) -> None:
    assert kontext._klar(text) == zitat


@pytest.mark.parametrize("titel, sprache, wert", [
    ("Skilled workers needed in Germany", "en", 0.0), ("Three killed in attack", "en", 5.0),
    ("Persischer Golf: Tanker beschossen", "de", 0.0), ("Masters: Golf in Augusta", "de", -2.0),
    ("Keine Einigung im Tarifstreit", "de", 0.0), ("Einigung im Tarifstreit", "de", 3.2),
    ("Lage ist hoffnungslos", "de", 0.0), ("Unzufriedenheit wächst", "de", 0.0),
    ("Medikament ist unwirksam", "de", 0.0), ("Peace talks collapse", "en", 0.0),
    ("Secured by design", "en", 0.0), ("Attentat auf Premierminister", "de", 5.0),
])
def test_the_weight_of_a_headline(titel: str, sprache: str, wert: float) -> None:
    assert nachrichten.wertung(titel, "", sprache) == wert


@pytest.mark.parametrize("thema, titel, passt", [
    ("usa", "Wir halten zusammen", False), ("usa", "Zölle der USA steigen", True),
    ("rom", "Strompreise steigen", False), ("rom", "Papst in Rom", True),
    ("iran", "Tirana feiert", False), ("iran", "Irans Präsident spricht", True),
    ("ukraine", "Ukrainischer Präsident", True),
])
def test_a_news_topic_matches_whole_words(thema: str, titel: str, passt: bool) -> None:
    assert standard._passt_zum_thema({"titel": titel}, thema) is passt


def test_the_fact_bank_knows_the_question() -> None:
    """Wissen ueber ein Land geht ans Lexikon, wenn nach etwas anderem gefragt ist."""
    for frage in ("Wann wurde Bern die Hauptstadt der Schweiz?",
    "Was war früher die Hauptstadt von "
                  "Deutschland?", "Welche Währung hatte Griechenland früher?"):
        assert faktenbank.antwort(frage, standard.falten(frage), False) == ""


# -- Andere Sprachen -----------------------------------------------------------------------------

@pytest.mark.parametrize("frage, code", [
    ("¿Cuánto tiempo dura un partido de fútbol?", "es"), ("No tengo tiempo", "es"),
    ("Combien de temps dure un match de football ?", "fr"), ("Je n'ai pas le temps", "fr"),
    ("À quelle heure ouvre le musée ?", "fr"), ("Quanto tempo dura una partita di calcio?", "it"),
    ("Quanto tempo dura um jogo de futebol?", "pt"), ("Hoe laat gaat het museum open?", "nl"),
    ("Müze saat kaçta açılıyor?", "tr"), ("Сколько времени длится матч?", "ru"),
])
def test_how_long_and_opening_hours_are_no_weather_question(frage: str, code: str) -> None:
    """Vorher suchte Standard das Wetter in "Cuánto dura un partido" und "ouvre musée"."""
    assert frag(frage) == weltsprachen.SPRACHEN[code].antworten["rueckfall"]


@pytest.mark.parametrize("frage, code", [
    ("¿Quién inventó el teléfono?", "es"), ("¿Cuál es la capital de Francia?", "es"),
    ("Kto wynalazł telefon?", "pl"), ("Jak długo trwa mecz?", "pl"),
])
def test_a_foreign_question_gets_no_german_refusal(frage: str, code: str) -> None:
    assert frag(frage) == weltsprachen.SPRACHEN[code].antworten["rueckfall"]


@pytest.mark.parametrize("frage", ["Crêpes", "Wer ist Lech Wałęsa?", "Señor Müller", "Smørrebrød"])
def test_a_single_foreign_word_changes_no_language(frage: str) -> None:
    assert weltsprachen.sprache_von(frage) in ("", "de")


@pytest.mark.parametrize("code, frage, ort", [
    ("en", "What time is it in Xi'an?", "Xi'an"),
    ("fr", "Quel temps fait-il à N'Djamena ?", "N'Djamena"),
    ("it", "Che tempo fa a L'Aquila?", "L'Aquila"), ("en", "What is London's weather?", "London"),
    ("tr", "Berlin'de hava nasıl?", "Berlin"),
])
def test_an_apostrophe_inside_a_place_name(code: str, frage: str, ort: str) -> None:
    sprache = weltsprachen.SPRACHEN[code]
    assert weltsprachen.ort_aus(frage, sprache, ("wetter", "zeit")) == ort


# -- Zahlen --------------------------------------------------------------------------------------

@pytest.mark.parametrize("frage, soll", [
    ("0.500 kg in g", "0,5 kg sind **500 g**."), ("0.125 * 8", "**1**"),
    ("50 % von 0.250", "**0,125**"), ("Was ist 1 % von 0,5?", "**0,005**"),
    ("1.000 + 1", "**1.001**"), ("1.000 yards in m", "**914,4 m**"),
    ("1.234,5 + 1", "**1.235,5**"),
])
def test_a_leading_zero_is_no_thousand(frage: str, soll: str) -> None:
    """Vorher waren 0.500 kg fünfhundert Kilo."""
    assert soll in frag(frage)


@pytest.mark.parametrize("frage, soll", [
    ("What is 1.125 * 2?", "**2.25**"), ("5.125 miles in km", "5.125 miles is **8.2479 km**."),
    ("1,000 meters in km", "1,000 meters is **1 km**."), ("What is 1,500.50 + 1?", "**1,501.5**"),
    ("Is 3.991 bigger than 3.994?", "No, 3.991 is **smaller** than 3.994."),
    ("What is 1,000 + 1?", "**1,001**"),
])
def test_english_numbers_use_the_dot_for_decimals(frage: str, soll: str) -> None:
    assert soll in frag(frage)


@pytest.mark.parametrize("frage, soll", [
    ("3,375 plus 10 %", "3,375 plus 10 % sind"), ("37,456 Grad Celsius in Fahrenheit", "37,456 °C"),
    ("Wie viel Prozent sind 0,125 von 0,5?", "0,125 von 0,5 sind **25 %**."),
    ("Was ist größer: 3,991 oder 3,994?", "**3,994** ist größer als 3,991."),
])
def test_the_number_in_the_question_is_not_rounded(frage: str, soll: str) -> None:
    assert soll in frag(frage)


@pytest.mark.parametrize("frage", ["What is 24/7?", "Was ist 9/11?", "Was bedeutet 24/7?"])
def test_a_figure_of_speech_is_no_division(frage: str) -> None:
    """Vorher: 3,428571 und 0,818182."""
    assert not re.search(r"\*\*\d", frag(frage))
    assert "**3,2**" in frag("24/7,5") and "**0,818182**" in frag("9/11")


# -- Nachrichten ---------------------------------------------------------------------------------

def _meldungen(anzahl: int) -> Any:
    alle = [{"titel": f"Stau in Köln, Teil {i}", "anriss": "Auf der A3.", "quelle_name": "WDR",
             "link": f"https://www.tagesschau.de/{i}", "datum": JETZT.isoformat()}
            for i in range(1, anzahl + 1)]
    return lambda sprache="de": {"meldungen": alle}


def test_the_topic_keeps_its_spelling_and_one_story_is_singular() -> None:
    """Vorher: "Aktuelles zu „koeln“ (1 Meldungen)" und "Mehr zu Nummer 2"."""
    def sag(text: str, anzahl: int) -> str:
        return standard._antwort(text, [], holen=quelle, jetzt=JETZT, meldungen=_meldungen(anzahl))

    eine = sag("Was gibt es Neues in Köln?", 1)
    assert eine.startswith("**Aktuelles zu „Köln“** (1 Meldung, Stand"), eine
    assert "Mehr zu Nummer 1“" in eine
    zwei = sag("Nachrichten aus Köln", 2)
    assert zwei.startswith("**Aktuelles zu „Köln“** (2 Meldungen, Stand") and "Nummer 2“" in zwei
    englisch = sag("news about Köln", 1)
    assert englisch.startswith("**Latest on “Köln”** (1 story, as of"), englisch
    assert "Stau in Köln" in sag("Was gibt es heute Neues?", 2)

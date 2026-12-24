"""20.2.4: Falsche Antworten von Standard und Max -- jede Frage stand vorher daneben.

Alles ohne Netz: ``holen`` ist gestellt, eine Netzsuche wird nur mitgeschrieben.
"""

from __future__ import annotations

import datetime
import random
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit
from zoneinfo import ZoneInfo

import pytest

from aquaticy import max_antwort, standard, texttools
from aquaticy.calc import calculate, calculate_pretty

BERLIN = ZoneInfo("Europe/Berlin")
JETZT = datetime.datetime(2026, 12, 24, 10, 15, tzinfo=BERLIN)
ORTE = {"tokyo": ("Tokyo", "Asia/Tokyo"), "tokio": ("Tokio", "Asia/Tokyo"),
        "berlin": ("Berlin", "Europe/Berlin")}


def holen(url: str) -> Any:
    if "geocoding" in url:
        name = parse_qs(urlsplit(url).query).get("name", [""])[0].lower()
        if name not in ORTE:
            return {"results": []}
        return {"results": [{"name": ORTE[name][0], "latitude": 52.5, "longitude": 13.4,
                             "timezone": ORTE[name][1]}]}
    if "forecast" in url:
        return {"daily": {"weather_code": [61, 0, 3], "temperature_2m_max": [9.4, 11, 8],
                          "temperature_2m_min": [3.1, 4, 2],
                          "precipitation_probability_max": [70, 10, 20]},
                "current": {"temperature_2m": 7.2}}
    if "opensearch" in url:
        begriff = parse_qs(urlsplit(url).query).get("search", [""])[0]
        return [begriff, [begriff], [""], [""]]
    if "summary" in url:
        titel = unquote(url.rsplit("/", 1)[-1]).replace("_", " ")
        return {"title": titel, "extract": f"{titel} ist ein Eintrag im Lexikon. Mehr steht da "
                "nicht.", "content_urls": {"desktop": {
                    "page": "https://de.wikipedia.org/wiki/X"}}}
    return None


def frag(text: str, verlauf: list[dict[str, Any]] | None = None, *,
         jetzt: datetime.datetime = JETZT) -> str:
    return standard.antwort(text, verlauf or [], holen=holen, jetzt=jetzt,
                            wuerfel=random.Random(1))


def frag_max(text: str) -> str:
    return max_antwort.antwort(text, [], name="Standard", holen=holen, jetzt=JETZT,
                               suche=lambda _f: [], seite=lambda _u: ("", ""),
                               meldungen=lambda _s: {"meldungen": [], "fehler": []})


def gespraech(*fragen: str) -> list[str]:
    """Ein Chat: jede Frage bekommt den Verlauf davor."""
    verlauf: list[dict[str, Any]] = []
    antworten = []
    for frage in fragen:
        antworten.append(frag(frage, verlauf))
        verlauf += [{"role": "user", "content": frage},
                    {"role": "assistant", "content": antworten[-1]}]
    return antworten


# -- Faktensammlung ------------------------------------------------------------------------------

@pytest.mark.parametrize(("frage", "teil"), [
    # Artikel und Endung der Waehrung
    ("Welche Währung hat Dänemark?", "mit der **Dänischen Krone**"),
    ("Welche Währung hat Kanada?", "mit dem **Kanadischen Dollar**"),
    ("Welche Währung hat die Schweiz?", "mit dem **Schweizer Franken**"),
    # Laender in der Mehrzahl
    ("Auf welchem Kontinent liegen die USA?", "Die USA liegen in **Nordamerika**"),
    ("Auf welchem Kontinent liegt Kenia?", "Kenia liegt in **Afrika**"),
    # Oesterreich hat eigene Bundeslaender
    ("Wie viele Bundesländer hat Österreich?", "**9 Bundesländer**"),
    ("Wie viele Bundesländer gibt es?", "**16 Bundesländer**"),
    # "1.000" ist tausend
    ("Fläche eines Kreises mit Radius 1.000 m", "**3.141.592,65**"),
    ("Fläche eines Rechtecks 1.000 mal 2.000", "**2.000.000**"),
    # Halbe Formen
    ("Fläche eines Halbkreises mit Radius 4", "**25,13**"),
    ("Volumen einer Halbkugel mit Radius 3", "**56,55**"),
    ("Fläche eines Kreises mit Radius 4", "**50,27**"),
    # "unter 7" ohne die 7
    ("Primzahlen unter 7", "**3 Primzahlen**: 2, 3, 5."),
    ("Primzahlen bis 7", "**4 Primzahlen**: 2, 3, 5, 7."),
    ("Primzahlen bis 1", "gibt es keine Primzahl"),
    # Kalorien fuer die genannte Menge
    ("Wie viele Kalorien haben 200 g Reis?", "**260 kcal**"),
    ("Wie viele Kalorien haben 3 Eier?", "**225 kcal**"),
])
def test_fixed_facts_are_right(frage: str, teil: str) -> None:
    assert teil in frag(frage), frag(frage)


@pytest.mark.parametrize(("frage", "falsch"), [
    ("Wo kann ich mein Geld in Deutschland anlegen?", "bezahlt man"),
    ("Wie viele Bundesländer grenzen an Bayern?", "16 Bundesländer"),
    ("Siedepunkt von Wasserstoff", "100 °C"),
    ("Flächeninhalt eines Kreissektors mit Radius 5 und 90 Grad", "78,54"),
    ("Wie groß ist die Fläche in Quadratmetern bei einem Raum mit Seite 4 und 5?", "**16**"),
    ("Macht Pizza dick?", "Das kann ich nicht – ich beantworte nur Fragen"),
    ("Spielt Musik eine Rolle beim Lernen?", "Das kann ich nicht – ich beantworte nur Fragen"),
    ("Was ist eine Aktie?", "Kurse von Kryptowährungen"),
    ("Wer hat Bitcoin erfunden?", "Kurse von Kryptowährungen"),
    ("Wie lange sind Eier haltbar?", "Eier kochen"),
    ("Wie viele Feiertage hat Japan?", "in Deutschland"),
    ("Haben Geschäfte am Feiertag offen?", "Die nächsten bundesweiten Feiertage"),
    ("Wer war der erste Mensch auf dem Mond?", "Vollmond"),
    ("Warum hat der Mond Phasen?", "Vollmond"),
    ("Seit wann gibt es die Sommerzeit?", "nächste Zeitumstellung"),
    ("Wer hat die Zeitumstellung erfunden?", "nächste Zeitumstellung"),
    ("Um wie viel Uhr beginnt das Spiel?", "10:15"),
    ("Wie spät geht die Sonne im Sommer unter?", "10:15"),
    ("Welcher Tag ist der beste zum Einkaufen?", "Heute ist"),
    ("Wie viel Trinkgeld gibt man in den USA?", "in Deutschland"),
])
def test_other_questions_with_the_same_words_get_no_wrong_answer(frage: str,
                                                                 falsch: str) -> None:
    assert falsch not in frag(frage), frag(frage)


@pytest.mark.parametrize("frage", [
    "Wie warm ist die Sonne?", "Wie viel Grad hat ein Kreis?", "Wie kalt ist es auf dem Mars?",
    "Bei welcher Temperatur schmilzt Eisen?", "Wer hat den Regenschirm erfunden?",
    "Was kostet ein Schirm?", "Wann wurde der Sturm auf die Bastille?"])
def test_general_questions_do_not_ask_for_a_place(frage: str) -> None:
    antwort = frag(frage)
    assert standard.ORT_FRAGE not in antwort and "Open-Meteo" not in antwort, antwort


@pytest.mark.parametrize("frage", [
    "Wie lösche ich Nachrichten auf WhatsApp?", "Wann läuft die Tagesschau?",
    "Wer moderiert die Nachrichten?"])
def test_questions_about_messages_are_not_the_news(frage: str) -> None:
    assert "Nachrichten lassen sich gerade nicht abrufen" not in frag(frage)


def test_the_real_questions_still_work() -> None:
    for frage, teil in (("Wie spät ist es?", "**10:15 Uhr**"),
                        ("Weißt du, wie spät es ist?", "**10:15 Uhr**"),
                        ("Kannst du mir die Uhrzeit sagen?", "**10:15 Uhr**"),
                        ("Welcher Tag ist heute?", "Donnerstag, der 24.12.2026"),
                        ("Der wievielte ist heute?", "Donnerstag, der 24.12.2026"),
                        ("Welche Mondphase haben wir?", "**Vollmond"),
                        ("Wie viele Feiertage hat Deutschland?", "**9 gesetzliche Feiertage**"),
                        ("Wann ist die nächste Zeitumstellung?", "28.03.2027"),
                        ("Wie viel Trinkgeld gibt man?", "5 bis 10 %"),
                        ("Wie steht der DAX?", "Kurse von Kryptowährungen"),
                        ("Mach das Licht an", "Das kann ich nicht"),
                        ("Wie lange kocht man Eier?", "**Eier kochen**")):
        assert teil in frag(frage), (frage, frag(frage))
    assert standard.ORT_FRAGE in frag("Wie warm wird es morgen?")


# -- Rechnen und Zeit ----------------------------------------------------------------------------

@pytest.mark.parametrize(("frage", "teil"), [
    ("0,3 - 0,1 - 0,2", "**0**"),
    ("0,1 * 3 - 0,3", "**0**"),
    ("3 Zoll in km", "**7,62 · 10⁻⁵ km**"),
    ("1 Watt in PS", "**0,00136 PS**"),
    ("1/7000", "**0,000142857**"),
    ("200 + 10% - 10%", "**198**"),
    ("200 + 10 %", "**220**"),
    ("5 · 3", "**15**"),
    ("Kannst du 5 + 3 ausrechnen?", "**8**"),
    ("Bitte rechne 5 mal 3 aus", "**15**"),
    ("rechne bitte 12 plus 13", "**25**"),
    ("How much is 100 divided by 4?", "**25**"),
    ("10^-3", "**0,001**"),
    ("1/2 Liter in ml", "**500 ml**"),
    ("1 1/2 Liter in ml", "**1.500 ml**"),
    ("1,2345 km in m", "1,2345 km sind **1.234,5 m**"),
    ("Wann ist der letzte Montag im August 2027?", "**30.08.2027**"),
    ("Wann ist der zweite Sonntag im Mai?", "**09.05.2027**"),
    ("Wann ist mein Kind 18, wenn es am 29.02.2020 geboren ist?", "01.03.2038"),
    ("Wann werde ich 18, wenn ich am 12.7.2010 geboren bin?", "12.07.2028"),
    ("Wie alt ist mein Sohn, wenn er am 3.4.2020 geboren ist?", "Das sind **6 Jahre**"),
    ("Wann ist die Zeitumstellung 2029?", "25.03.2029"),
    ("Wann endet die Sommerzeit?", "31.10.2027"),
    ("Wann beginnt die Winterzeit?", "31.10.2027"),
    ("What's the date in 90 days?", "March 24, 2027"),
])
def test_calculations_and_dates(frage: str, teil: str) -> None:
    assert teil in frag(frage), frag(frage)


def test_the_calculator_tool_is_exact() -> None:
    assert calculate("0.3 - 0.1 - 0.2") == 0
    assert calculate_pretty("0.1 + 0.2") == "0.3"
    assert calculate_pretty("4.35 * 100") == "435"
    assert calculate("10 ** -3") == 0.001
    # Bekanntes bleibt: Wurzeln in Gleitkomma, riesige Ergebnisse als Zehnerpotenz.
    assert calculate("2 ** 0.5") == pytest.approx(1.4142135623730951)
    assert calculate_pretty("1000**12/1") == "1e+36"


def test_hours_across_the_clock_change() -> None:
    abend = datetime.datetime(2027, 3, 27, 23, 0, tzinfo=BERLIN)  # nachts springt die Uhr vor
    assert "**05:00 Uhr**" in frag("Wie spät ist es in 5 Stunden?", jetzt=abend)
    assert "**8 Stunden**" in frag("Wie lange noch bis 8 Uhr?", jetzt=abend)
    herbst = datetime.datetime(2027, 10, 30, 23, 0, tzinfo=BERLIN)
    assert "**10 Stunden**" in frag("Wie lange noch bis 8 Uhr?", jetzt=herbst)


# -- Gespraech -----------------------------------------------------------------------------------

def test_english_results_keep_their_thousands() -> None:
    antworten = gespraech("What is 2,500 times 2?", "plus 1", "divided by 4")
    assert antworten == ["**5,000**", "**5,001**", "**1,250.25**"]
    assert gespraech("What is 7 divided by 2?", "plus 1,000")[-1] == "**1,003.5**"
    assert gespraech("Was ist 12 mal 12?", "mal 1.000", "die Hälfte")[1:] == [
        "**144.000**", "**72.000**"]


def test_there_means_the_place_we_talked_about() -> None:
    assert "18:15" in gespraech("What time is it in Tokyo?", "What time is it there?")[-1]
    assert "18:15" in gespraech("Weather in Tokyo", "What time is it there?")[-1]


def test_questions_about_the_chat_only_mean_this_chat() -> None:
    assert "gerade erst angefangen" in frag("Was war meine erste Frage?")
    antworten = gespraech("Was ist 5 + 5?", "Was war das Ergebnis?",
                          "Was war das Ergebnis der Bundestagswahl 2025?",
                          "Wer schickte die erste Nachricht per Telegraf?",
                          "Was war meine erste Frage?")
    assert "**10**" in antworten[1]
    assert "Das letzte Ergebnis" not in antworten[2] and "erste Nachricht war" not in antworten[3]
    assert "Was ist 5 + 5?" in antworten[4]


def test_yes_to_an_own_offer_is_understood() -> None:
    for angebot, teil in (("Soll ich auch nach morgen schauen?", "**Morgen in Berlin:**"),
                          ("Willst du wissen, was du am besten anziehst?", "**Berlin**")):
        verlauf = [{"role": "user", "content": "Wetter in Berlin"},
                   {"role": "assistant", "content": "**Heute in Berlin:** klar. " + angebot}]
        assert teil in frag("Ja", verlauf), angebot
        assert "Alles klar" in frag("Nein", verlauf)


# -- Texte und Vorlagen --------------------------------------------------------------------------

def bearbeite(text: str) -> str:
    return texttools.bearbeiten(text, standard.falten(text), False)


def test_lists_keep_their_numbers() -> None:
    assert "2 Brote\n3 Äpfel\n10 Eier" in bearbeite("Sortiere:\n10 Eier\n2 Brote\n3 Äpfel")
    assert "- 500 g Mehl" in bearbeite("Mach daraus eine Liste:\n2 Eier\n500 g Mehl")
    ohne = bearbeite("Entferne Duplikate:\n1 Apfel\n2 Apfel\n2 Apfel")
    assert "1 entfernt" in ohne and "1 Apfel\n2 Apfel" in ohne
    # Aufzaehlungszeichen fallen weiter weg.
    assert "- Eier\n- Mehl" in bearbeite("Mach daraus eine Liste:\n1. Eier\n2) Mehl")


@pytest.mark.parametrize(("auftrag", "teil"), [
    ("Sortiere: 900, 1.000, 50", "**50, 900, 1.000**"),
    ("Sortiere: 3,5; 1,2; 2,8", "**1,2; 2,8; 3,5**"),
    ("Schreibe in Titel: it's a dog's life", "It's A Dog's Life"),
    ("Entferne alle Leerzeichen: 12 34 56", "123456"),
    ("Entferne doppelte Leerzeichen: a  b   c", "a b c"),
])
def test_text_tools_do_what_they_say(auftrag: str, teil: str) -> None:
    assert teil in bearbeite(auftrag), bearbeite(auftrag)


def test_numbers_and_links_are_found_whole() -> None:
    zahlen = bearbeite("Finde alle Zahlen: 1.234,56 Euro, 10-20 Stück, -5 Grad am 24.12.2026")
    assert re.findall(r"(?m)^- (.+)$", zahlen) == ["1.234,56", "10", "20", "-5", "24.12.2026"]
    links = bearbeite("Finde alle Links: Siehe https://example.org/a, und https://example.org/b.")
    assert re.findall(r"(?m)^- (.+)$", links) == ["https://example.org/a", "https://example.org/b"]


@pytest.mark.parametrize(("frage", "teil", "nicht"), [
    ("Schreibe eine Entschuldigung für die Schule", "nicht am Unterricht teilnehmen",
     "es tut mir leid"),
    ("Schreibe eine Kündigung für meinen Mietvertrag", "kündige ich meinen Mietvertrag",
     "Vertrag für meinen"),
    ("Schreibe eine Kündigung für mein Fitnessstudio. Ich bin Student.", "[Dein Name]",
     "Student."),
    ("Schreibe eine Entschuldigung an Frau Meier wegen der Verspätung",
     "Ich hoffe, Sie können mir verzeihen", "du kannst"),
    ("Write a cancellation letter for my gym", "I am cancelling my contract for my gym", "resign"),
    ("Write an invitation to my birthday", "invite you to my birthday", "[event]"),
    ("Write congratulations for the wedding", "congratulations for the wedding!", "Glückwunsch"),
    ("Write a sick note", "can't come to work", "Krankmeldung"),
    ("Write a resignation letter", "I am writing to resign", "contract"),
])
def test_letter_templates(frage: str, teil: str, nicht: str) -> None:
    antwort = frag_max(frage)
    assert teil in antwort and nicht not in antwort, antwort


def test_a_comparison_uses_only_the_articles() -> None:
    antwort = frag_max("Vergleiche Hund und Katze")
    unten = antwort.split("**Nebeneinander:**")[1]
    assert not re.search(r"Möchtest|Quelle|https|wiki", unten.split("*Verglichen")[0]), antwort
    assert "Mehr dazu" not in antwort


@pytest.mark.parametrize(("frage", "teil", "nicht"), [
    ("Was heißt Hund auf Englisch?", "„Hund“ heißt auf Englisch: **Dog**", "„hund“"),
    ("How do you say thank you in Spanish?", "“thank you” in Spanish: **Gracias**", "danke"),
    ("Wie ist der Name vom Hund von Obelix?", "", "Namensideen"),
    ("Name für eine Katze", "**Namensideen für eine Katze:**", "Lexikon"),
    ("Wie entstehen Kopfschmerzen?", "", "das sind meine Tipps"),
    ("Was hilft gegen Kopfschmerzen?", "das sind meine Tipps", "Lexikon"),
    ("Wie mache ich Pizza warm?", "", "**Zutaten**"),
    ("Wie mache ich Pizza?", "**Zutaten**", "Lexikon"),
    ("Was ist der Unterschied zwischen dir und ChatGPT?", "arbeite ohne Sprachmodell", "Lexikon"),
    ("Kannst du singen?", "Checkliste geben", "Playlist"),
])
def test_advice_and_vocabulary(frage: str, teil: str, nicht: str) -> None:
    antwort = frag_max(frage)
    assert teil in antwort and nicht not in antwort, antwort

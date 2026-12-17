"""Aquaticy News 1.2.1: Standard und Max antworten ehrlich ueber sich selbst und wissen mehr.

Alles ohne Netz: Wikipedia, Suche, Ortssuche und Seiten sind nachgestellt.

* ``selbst``: "Bist du ein Sprachmodell?", "Wie funktionierst du?" -- und die Rueckfragen
  "Stimmt das?", "Warum?", "Wie meinst du das?" mit Bezug auf die letzte Antwort.
* Max prueft "Stimmt das?" nach einem Wikipedia-Artikel mit einer zweiten Quelle im Netz.
* ``faktenbank``: Laender, Kalorien, roemische Zahlen, Formen, Entfernungen, Anleitungen und
  ehrliche Absagen (Timer, Licht, Kurse).
"""

from __future__ import annotations

from typing import Any

import pytest

from aquaticy import faktenbank, kontext, max_antwort, nachrichten, schreiber, selbst, standard
from tests.test_kontext_120 import JETZT, Gespraech


@pytest.fixture(autouse=True)
def _kein_netz(monkeypatch: pytest.MonkeyPatch) -> None:
    nachrichten._SPEICHER.clear()
    monkeypatch.setattr(standard, "holen_json", lambda url: None)
    monkeypatch.setattr(max_antwort, "_suche_standard", lambda sprache: (lambda frage: []))
    monkeypatch.setattr(schreiber, "_html_holen", lambda url, weiterleiten: "")


# -- Fragen an Aquaticy selbst ---------------------------------------------------------------

@pytest.mark.parametrize("frage", [
    "Bist du ein Sprachmodell?", "Bist du ein LLM?", "Bist du eine KI?", "Bist du ChatGPT?",
    "Welches Modell bist du?", "Auf welchem Modell basierst du?", "Wer bist du?",
    "Wie heißt du?"])
def test_standard_says_it_is_not_a_language_model(frage: str) -> None:
    antwort = standard.antwort(frage, [], jetzt=JETZT)
    assert "kein Sprachmodell" in antwort and "Aquaticy Standard" in antwort, antwort
    # 1.3.2: Standard kann dasselbe wie Max -- kein Verweis mehr auf das "staerkere" Modell.
    assert "probier" not in antwort


def test_max_says_it_is_max_and_points_to_nothing_stronger() -> None:
    antwort = max_antwort.antwort("Bist du ein Sprachmodell?", [], jetzt=JETZT)
    assert "Aquaticy Max" in antwort and "kein Sprachmodell" in antwort
    assert "probier" not in antwort


@pytest.mark.parametrize("frage", ["Are you an LLM?", "Are you ChatGPT?"])
def test_english_questions_get_english_honest_answers(frage: str) -> None:
    antwort = standard.antwort(frage, [], jetzt=JETZT)
    assert "not a language model" in antwort and "Ich" not in antwort, antwort


def test_the_old_smalltalk_claim_of_being_an_ai_is_gone_for_standard_and_max(
        tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Die Smalltalk-Antwort nannte sich "KI" -- Standard und Max sind ehrlich anders."""
    from aquaticy.agent import Agent
    from aquaticy.cache import Cache
    from aquaticy.config import MAX_MODEL_ID, STANDARD_MODEL_ID, Settings

    monkeypatch.setattr("litellm.completion", lambda **kw: (_ for _ in ()).throw(
        AssertionError("LiteLLM darf nicht gerufen werden")))
    for modell, name in ((STANDARD_MODEL_ID, "Standard"), (MAX_MODEL_ID, "Max")):
        settings = Settings(model=modell, data_dir=tmp_path / name, memory_enabled=False,
                            enable_playwright=False, subagents_auto=False,
                            request_delay_seconds=0.0)
        agent = Agent(settings, cache=Cache(settings.db_path))
        for frage in ("Bist du ein Sprachmodell?", "Wer bist du?", "Bist du ChatGPT?",
                      "Hast du Gefühle?", "Wie alt bist du?"):
            antwort = agent.ask(frage, stream=False).answer
            assert f"Aquaticy {name}" in antwort or "Programm" in antwort, (name, frage, antwort)
            assert "Hier antwortet eine KI" not in antwort and "KI von Jonas" not in antwort
        assert "kein Sprachmodell" in agent.ask("Bist du ein Sprachmodell?", stream=False).answer


@pytest.mark.parametrize("frage,teil", [
    ("Wie funktionierst du?", "vier Schritten"),
    ("Was ist der Unterschied zwischen Standard und Max?", "**Max** liest mehr"),
    ("Kannst du lernen?", "neuen Version"),
    ("Hast du ein Gedächtnis?", "ganze Gespräch"),
    ("Hast du Internet?", "Ich suche im offenen Netz"),
    ("Kannst du programmieren?", "Code schreiben kann ich nicht"),
    ("Kannst du Bilder malen?", "Bilder erstellen kann ich nicht"),
    ("Kannst du Englisch?", "Freien Text übersetzen kann ich nicht"),
    ("Kannst du lügen?", "Ich erfinde nichts"),
    ("Machst du Fehler?", "kann mich aber irren"),
    ("Was denkst du über KI?", "Eine Meinung habe ich nicht"),
    ("Hast du ein Bewusstsein?", "denke nicht nach"),
    ("Magst du mich?", "Gefühle habe ich nicht"),
])
def test_questions_about_what_aquaticy_can_do_are_answered_honestly(frage: str, teil: str) -> None:
    assert teil in standard.antwort(frage, [], jetzt=JETZT)


def test_standard_and_max_both_know_they_can_search_the_web() -> None:
    assert "Ich suche im offenen Netz" in max_antwort.antwort("Hast du Internet?", [], jetzt=JETZT)
    assert "Ich suche im offenen Netz" in standard.antwort("Hast du Internet?", [], jetzt=JETZT)


def test_nothing_claims_free_writing_or_translation() -> None:
    alle = " ".join(selbst._texte(t, n, e) for t, _ in selbst._MUSTER
                    for n in ("Standard", "Max") for e in (False, True))
    for verboten in ("I can write freely", "Ich kann frei schreiben", "I can translate freely"):
        assert verboten not in alle


def test_questions_about_aquaticy_do_not_swallow_normal_questions() -> None:
    for frage in ("Wie funktioniert ein Kühlschrank?", "Wer hat die Glühbirne erfunden?",
                  "Was ist Max Planck?", "Wer war Max Frisch?", "What is Max Weber known for?",
                  "Wer war Goethe?", "Wie alt ist der Mond?"):
        assert selbst.thema_von(standard.falten(frage)) == "", frage


# -- Rueckfragen zur letzten Antwort -------------------------------------------------------------

def test_is_that_true_after_an_article_points_to_the_source() -> None:
    chat = Gespraech()
    chat.sag("Wie weit ist der Mond entfernt?")
    antwort = chat.sag("Stimmt das?")
    assert "[Wikipedia](https://de.wikipedia.org/wiki/Mond)" in antwort
    assert "nicht selbst geprüft" in antwort
    assert "Sprachmodell" not in antwort  # keine Absage


def test_why_after_an_article_offers_more_from_the_article() -> None:
    chat = Gespraech()
    chat.sag("Wie weit ist der Mond entfernt?")
    antwort = chat.sag("Warum?")
    assert "Mehr dazu" in antwort and "nicht selbst herleiten" in antwort


def test_are_you_sure_after_a_calculation_names_the_number() -> None:
    chat = Gespraech()
    chat.sag("Was ist 7 mal 8?")
    antwort = chat.sag("Bist du sicher?")
    assert "**56**" in antwort and "nachrechnen" in antwort


def test_really_after_the_news_does_not_dump_an_article() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    chat.sag("Mehr zu Nummer 3")
    antwort = chat.sag("Stimmt das?")
    assert "FAZ" in antwort and "Ich habe es nicht selbst geprüft" in antwort
    assert "Kurz gesagt" not in antwort and "Haushalt im Bundestag" not in antwort


def test_the_thread_survives_questions_about_the_answer() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    chat.sag("Wirklich?")
    chat.sag("Warum?")
    chat.sag("Bist du ein Sprachmodell?")
    assert "Haushalt im Bundestag" in chat.sag("Mehr zu Nummer 3")
    chat2 = Gespraech()
    chat2.sag("Wie weit ist der Mond entfernt?")
    chat2.sag("Stimmt das?")
    chat2.sag("Wie meinst du das?")
    assert "[Wikipedia](https://de.wikipedia.org/wiki/Mond)" in chat2.sag("Quelle?")


def test_what_do_you_mean_after_an_article_gives_the_key_sentences() -> None:
    chat = Gespraech()
    chat.sag("Wie weit ist der Mond entfernt?")
    antwort = chat.sag("Wie meinst du das?")
    assert "Umformulieren kann ich nicht" in antwort and "- " in antwort


def test_short_questions_without_a_chat_are_not_follow_ups() -> None:
    assert selbst.rueckbezug("Warum?", "warum", "", {}, [], False, None) == ""
    assert not standard.antwort("Warum?", [], jetzt=JETZT).startswith("Gründe kann ich")


def test_is_that_true_no_longer_turns_into_a_news_request() -> None:
    """Vor 1.2.1 galt "Stimmt das?" nach einer Meldung als "Erzaehl mehr dazu"."""
    assert "stimmt\\s+das" not in kontext._RE_PASSIERT.pattern


# -- Max: zweite Quelle im Netz ------------------------------------------------------------------

SUCHE = [{"title": "NASA Mond", "url": "https://moon.nasa.gov/x",
          "snippet": "Der Mond ist im Mittel 384 400 Kilometer von der Erde entfernt."},
         {"title": "Astro", "url": "https://astro.example.org/mond",
          "snippet": "Die Entfernung zum Mond schwankt zwischen 356 000 und 406 000 Kilometern."}]


def _max_chat(treffer: list[dict[str, str]], **kw: Any) -> Gespraech:
    chat = Gespraech(max_antwort, suche=lambda q: treffer, **kw)
    chat.kw.setdefault("seite", lambda url: ("", ""))
    chat.sag("Wie weit ist der Mond entfernt?")
    return chat


def test_max_checks_a_claim_against_a_second_source() -> None:
    antwort = _max_chat(SUCHE).sag("Stimmt das?")
    assert antwort.startswith("Ich habe im Netz eine zweite Quelle gesucht:")
    assert "moon.nasa.gov" in antwort and "**Die Zahl 384.400 steht auch dort.**" in antwort


def test_max_says_when_no_source_has_the_same_number() -> None:
    andere = [{"title": "Blog", "url": "https://blog.example.org/a",
               "snippet": "Der Mond ist sehr weit von der Erde entfernt."}]
    antwort = _max_chat(andere).sag("Bist du sicher?")
    assert "Ich vergleiche nur Zahlen" in antwort or "dieselbe Zahl" in antwort


def test_max_without_search_results_falls_back_to_the_honest_standard_answer() -> None:
    antwort = _max_chat([]).sag("Stimmt das?")
    assert "[Wikipedia](https://de.wikipedia.org/wiki/Mond)" in antwort
    assert "zweiten Quelle" in antwort and "Ich habe es nicht selbst geprüft" in antwort


def test_the_check_respects_the_tool_gate_and_sends_no_user_text() -> None:
    anfragen: list[str] = []

    def suche(q: str) -> list[dict[str, str]]:
        anfragen.append(q)
        return SUCHE

    chat = Gespraech(max_antwort, suche=suche, seite=lambda url: ("", ""))
    chat.sag("Ich heiße Erika Mustermann und wohne in Köln.")
    chat.sag("Wie weit ist der Mond entfernt?")
    anfragen.clear()
    chat.sag("Stimmt das?")
    assert anfragen and all("Mustermann" not in a and "Köln" not in a for a in anfragen)
    anfragen.clear()
    gesperrt = Gespraech(max_antwort, suche=suche, seite=lambda url: ("", ""),
                         erlaubt=lambda name, args: False)
    gesperrt.sag("Wie weit ist der Mond entfernt?")
    antwort = gesperrt.sag("Stimmt das?")
    assert not anfragen
    assert "nicht selbst geprüft" in antwort


def test_only_max_checks_standard_stays_with_the_source() -> None:
    chat = Gespraech()
    chat.sag("Wie weit ist der Mond entfernt?")
    assert "zweite Quelle gesucht" not in chat.sag("Stimmt das?")


# -- Fester Wissensbestand ---------------------------------------------------------------------

@pytest.mark.parametrize("frage,erwartet", [
    ("Wie heißt die Hauptstadt von Kanada?", "Die Hauptstadt von Kanada ist **Ottawa**."),
    ("Hauptstadt von Österreich", "**Wien**"),
    ("Welche Währung hat die Schweiz?", "In der Schweiz bezahlt man mit dem **Schweizer Franken**"),
    ("Welche Sprache spricht man in Brasilien?", "ist die Amtssprache **Portugiesisch**"),
    ("Welche Sprachen spricht man in Belgien?", "sind die Amtssprachen"),
    ("Auf welchem Kontinent liegt Ägypten?", "liegt in **Afrika**"),
    ("Auf welchem Kontinent liegt die Türkei?", "Die Türkei liegt in **Asien und Europa**"),
    ("Hauptstadt von den Niederlanden", "**Amsterdam**"),
    ("Wie viele Kalorien hat ein Apfel?", "**52 kcal**"),
    ("Wie viele Kalorien haben Nudeln?", "**Nudeln** haben etwa **158 kcal**"),
    ("Römische Zahl für 2024", "**MMXXIV**"),
    ("Wie viele Primzahlen gibt es unter 20?", "**8 Primzahlen**"),
    ("Fibonacci Zahl 10", "**55**"),
    ("Umfang eines Kreises mit Radius 5", "**31,42**"),
    ("Fläche eines Kreises mit Durchmesser 10", "**78,54**"),
    ("Fläche eines Rechtecks 4 mal 7", "**28**"),
    ("Volumen einer Kugel mit Radius 3", "**113,1**"),
    ("Fläche eines Dreiecks 6 mal 4", "**12**"),
])
def test_the_fact_bank_answers_exactly(frage: str, erwartet: str) -> None:
    assert erwartet in standard.antwort(frage, [], jetzt=JETZT), frage


def test_roman_numerals_have_limits_and_known_values() -> None:
    assert "nur von 1 bis 3999" in standard.antwort("Römische Zahl für 5000", [], jetzt=JETZT)
    bekannt = {1: "I", 4: "IV", 9: "IX", 14: "XIV", 40: "XL", 90: "XC", 400: "CD", 1994: "MCMXCIV",
               2024: "MMXXIV", 3999: "MMMCMXCIX"}
    for n, text in bekannt.items():
        assert faktenbank.roemisch(n) == text


def test_the_fact_bank_does_not_touch_ordinary_questions() -> None:
    for frage in ("Wie viele Zeichen hat ein Tweet?", "Was ist die Hauptstadt?",
                  "Wer war Goethe?", "Wie hoch ist der Mount Everest?"):
        assert faktenbank.antwort(frage, standard.falten(frage), False, None) == "", frage


@pytest.mark.parametrize("frage,teil", [
    ("Wie koche ich Reis?", "1 Teil Reis und 2 Teile Wasser"),
    ("Wie lange koche ich Eier?", "Hart: 9 bis 10 Minuten"),
    ("Was kann ich gegen Schluckauf tun?", "Hält der Schluckauf länger als zwei Tage"),
    ("Wie erkenne ich Phishing?", "Gib nie Passwörter"),
    ("Wie lösche ich meinen Cache?", "Strg + Umschalt + Entf"),
    ("Wie erkenne ich Fake News?", "mindestens zwei unabhängigen Medien"),
])
def test_short_guides_are_fixed_texts(frage: str, teil: str) -> None:
    assert teil in standard.antwort(frage, [], jetzt=JETZT), frage


def test_standard_and_max_say_honestly_what_they_do_not_do() -> None:
    for frage in ("Setz einen Timer auf 10 Minuten", "Stell mir einen Wecker für 7 Uhr",
                  "Erinnere mich morgen an den Arzt", "Mach das Licht an", "Spiel Musik",
                  "Bestell mir eine Pizza", "Ruf Mama an"):
        for modell in (standard, max_antwort):
            antwort = modell.antwort(frage, [], jetzt=JETZT)
            assert antwort.startswith("Das kann ich nicht – ich beantworte nur Fragen"), (
                modell.__name__, frage, antwort)
    assert "I can't do that" in standard.antwort("Set a timer for 10 minutes", [], jetzt=JETZT)
    assert "Kryptowährungen" in standard.antwort("Wie ist der Bitcoin Kurs?", [], jetzt=JETZT)


def test_questions_about_timers_and_letters_are_not_refused_as_actions() -> None:
    for frage in ("Schreib mir einen Brief an meinen Chef", "Wie stelle ich einen Wecker?",
                  "Was ist ein Timer?", "Mach eine Checkliste für meinen Umzug"):
        assert not standard.antwort(frage, [], jetzt=JETZT).startswith("Das kann ich nicht –")


def _ortssuche(url: str) -> Any:
    if "geocoding" in url:
        if "Berlin" in url:
            return {"results": [{"name": "Berlin", "latitude": 52.52, "longitude": 13.405}]}
        if "M%C3%BCnchen" in url or "Munich" in url:
            return {"results": [{"name": "München", "latitude": 48.137, "longitude": 11.575}]}
    return None


def test_distance_is_the_straight_line_between_two_places() -> None:
    for frage in ("Wie weit ist es von Berlin nach München?",
                  "Entfernung zwischen Berlin und München",
                  "Wie weit ist Berlin von München entfernt?"):
        antwort = standard.antwort(frage, [], holen=_ortssuche, jetzt=JETZT)
        assert "Luftlinie zwischen Berlin und München beträgt rund **504 km**" in antwort, frage
    assert "about **504 km** apart" in standard.antwort(
        "How far is it from Berlin to Munich?", [], holen=_ortssuche, jetzt=JETZT)


def test_distance_never_sends_private_places_to_the_place_search() -> None:
    aufrufe: list[str] = []

    def holen(url: str) -> Any:
        aufrufe.append(url)
        return _ortssuche(url)

    for frage in ("Wie weit ist es von mir nach Hause?",
                  "Wie weit ist es von meinem Haus nach Berlin?",
                  "Wie weit ist es von hier nach Berlin?",
                  "Entfernung zwischen Berlin und Berlin"):
        standard.antwort(frage, [], holen=holen, jetzt=JETZT)
    assert not [u for u in aufrufe if "geocoding" in u and
                any(w in u.lower() for w in ("mir", "hause", "meinem", "hier"))]
    assert faktenbank.entfernung("Wie weit ist es von A nach B?", "x", False, None) == ""


def test_the_country_list_has_unique_names_and_full_entries() -> None:
    namen = [n for eintrag in faktenbank._LAENDER for n in eintrag[0]]
    assert len(namen) == len(set(namen))
    assert all(all(feld for feld in eintrag[1:]) for eintrag in faktenbank._LAENDER)


def test_a_search_snippet_that_ends_with_a_dot_gets_no_second_dot() -> None:
    treffer = [{"title": "NASA", "url": "https://moon.nasa.gov/x",
                "snippet": "Der Mond kreist in 27 Tagen um die Erde und die Erde dreht sich."}]
    antwort = max_antwort._web_antwort("Wie lange braucht der Mond um die Erde?", False,
                                       lambda q: treffer, lambda url: ("", ""), None)
    assert ".." not in antwort and "27 Tagen" in antwort


def test_the_public_flag_skips_the_privacy_filter_only_for_wikipedia_text() -> None:
    """Der Filter fuer Privates wuerde "Seine mittlere Entfernung ..." verwerfen."""
    anfragen: list[str] = []

    def suche(q: str) -> list[dict[str, str]]:
        anfragen.append(q)
        return SUCHE

    ohne = max_antwort._web_antwort("Seine mittlere Entfernung zur Erde", False, suche,
                                    lambda url: ("", ""), None)
    mit = max_antwort._web_antwort("Mond Entfernung Erde Kilometer", False, suche,
                                   lambda url: ("", ""), None, oeffentlich=True)
    assert ohne == "" and mit and anfragen == ["Mond Entfernung Erde Kilometer"]

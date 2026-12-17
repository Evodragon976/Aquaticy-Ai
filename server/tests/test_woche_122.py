"""Aquaticy News 1.2.2: News of the Week, saubere Artikeltexte, Rueckfragen ohne Thema.

Alles ohne Netz: Meldungen, Wikipedia, Suche und Seiten sind nachgestellt.
"""

from __future__ import annotations

from typing import Any

import pytest

from aquaticy import fetch, kontext, max_antwort, nachrichten, schreiber, selbst, standard
from tests.test_kontext_120 import JETZT, Gespraech


@pytest.fixture(autouse=True)
def _kein_netz(monkeypatch: pytest.MonkeyPatch) -> None:
    nachrichten._SPEICHER.clear()
    monkeypatch.setattr(standard, "holen_json", lambda url: None)
    monkeypatch.setattr(max_antwort, "_suche_standard", lambda sprache: (lambda frage: []))
    monkeypatch.setattr(schreiber, "_html_holen", lambda url, weiterleiten: "")


# -- Fehler aus dem Betrieb: "Wie ist das gemeint?" ging an Wikipedia ---------------------------

@pytest.mark.parametrize("frage", [
    "wie ist das gemeint", "Wie ist das gemeint?", "Was ist damit gemeint?", "Was bedeutet das?",
    "Was heißt das?", "Was ist das?", "Warum ist das so?"])
def test_a_question_with_only_that_never_goes_to_wikipedia(frage: str) -> None:
    aufrufe: list[str] = []

    def holen(url: str) -> Any:
        aufrufe.append(url)
        return None

    antwort = standard.antwort(frage, [], holen=holen, jetzt=JETZT)
    assert "worauf sich „das“ bezieht" in antwort, antwort
    assert not [u for u in aufrufe if "wikipedia" in u]


def test_what_do_you_mean_after_a_news_article_is_a_follow_up_not_a_topic() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    chat.sag("Mehr zu Nummer 3")
    antwort = chat.sag("wie ist das gemeint")
    assert "Wikipedia" not in antwort and "Design" not in antwort
    assert "Umformulieren kann ich nicht" in antwort


def test_questions_with_a_topic_or_a_number_are_not_taken_for_follow_ups() -> None:
    for frage in ("Was ist das Wetter?", "Wie spät ist es?", "Wie viel ist das in Euro?",
                  "Was kostet das Brot?", "Wie wird das morgen?", "Was ist 5 mal das?"):
        assert not selbst.ohne_bezug(frage, standard.falten(frage)), frage


# -- Fehler aus dem Betrieb: zusammengeklebter Artikeltext --------------------------------------

def test_page_text_keeps_a_space_between_neighbouring_elements() -> None:
    html = ("<html><body><article><span>Dezember</span><h1>Hat Trump den Kanzler als "
            "Katastrophe bezeichnet?</h1><p>Eine Aussage von Trump bei einer Pressekonferenz."
            "<span>17:54 Uhr</span></p><a>Merz</a><a>US-Präsident Trump äußert sich.</a>"
            "</article></body></html>")
    text = fetch.extract_text(html, "https://example.org/a")
    assert "Dezember Hat" in text and "bezeichnet? Eine" in text and "Merz US-Präsident" in text
    assert "DezemberHat" not in text and "MerzUS" not in text


def test_sentences_with_pasted_words_and_clock_times_are_dropped() -> None:
    text = ("Der Bundestag hat am Freitag den Haushalt für das kommende Jahr beschlossen. "
            "DezemberHat Trump gesagt, dass MerzUS-Präsident Donald Trump gesprochen hat und mehr. "
            "17:54 Uhr – Dienstag, 15. Dezember, hier steht noch ein langer Satz dazu.")
    saetze = schreiber.saetze(text)
    assert saetze == ["Der Bundestag hat am Freitag den Haushalt für das kommende Jahr "
                      "beschlossen."]
    assert schreiber.saetze("Das ist eine Aussage bei einer Pressekonferenz am Ende.Eine zweite "
                            "Aussage kommt hier gleich danach im Text vor.")[0].endswith("Ende.")


# -- News of the Week -------------------------------------------------------------------------

@pytest.mark.parametrize("frage", [
    "News of the Week", "Nachrichten der Woche", "Wochenrückblick", "Was war diese Woche los?",
    "Fasse die Nachrichten der Woche zusammen", "Zusammenfassung der Woche",
    "What happened this week?", "Weekly news"])
def test_the_week_question_is_recognised(frage: str) -> None:
    from aquaticy import woche

    assert woche.ist_wochenfrage(standard.falten(frage)), frage


@pytest.mark.parametrize("frage", [
    "Nachrichten", "Was gibt es Neues?", "Wetter diese Woche in Berlin",
    "Wann ist die Woche zu Ende?", "Was kostet die Woche?"])
def test_other_questions_are_not_the_week_question(frage: str) -> None:
    from aquaticy import woche

    assert not woche.ist_wochenfrage(standard.falten(frage)), frage


def _woche(tage_alt: list[float]) -> dict[str, Any]:
    from tests.test_kontext_120 import _m

    quellen = [("tagesschau", "www.tagesschau.de"), ("zdf", "www.zdf.de"), ("faz", "www.faz.net"),
               ("sz", "www.sueddeutsche.de"), ("wdr", "www1.wdr.de"), ("welt", "www.welt.de")]
    titel = ["Krieg in der Ukraine: Angriffe", "Ukraine: Luftabwehr gefordert",
             "Haushalt im Bundestag beschlossen", "Waffenruhe in der Ukraine angekündigt",
             "Urteil in Münster", "Heilmittel gegen seltene Krankheit entdeckt"]
    meldungen = []
    for i, alter in enumerate(tage_alt):
        quelle, host = quellen[i % len(quellen)]
        meldungen.append(_m(i + 1, quelle, titel[i % len(titel)], f"Anriss {i}.", host,
                            alter * 24))
    return {"meldungen": meldungen, "stand": ""}


def test_the_week_lists_the_main_topics_with_sources_and_days() -> None:
    antwort = standard.antwort("News of the Week", [], meldungen=lambda s: _woche(
        [0.1, 0.5, 1, 2, 3, 6]), jetzt=JETZT)
    assert antwort.startswith("**News of the Week**")
    assert "6 stories from 6 sources" in antwort
    assert "1. **[" in antwort and "Also covered by:" in antwort
    de = standard.antwort("Nachrichten der Woche", [], meldungen=lambda s: _woche(
        [0.1, 0.5, 1, 2, 3, 6]), jetzt=JETZT)
    assert de.startswith("**Nachrichten der Woche**") and "Meldungen aus 6 Quellen" in de
    assert "Auch bei:" in de and "Mehr zu Nummer 2" in de
    assert "nicht eine volle Woche" not in de  # sechs Tage zurueck, aber nicht sieben


def test_the_week_is_honest_when_the_sources_reach_back_only_a_day() -> None:
    antwort = standard.antwort("Nachrichten der Woche", [], meldungen=lambda s: _woche(
        [0.1, 0.2, 0.3]), jetzt=JETZT)
    assert "nur den letzten Tag, nicht eine volle Woche" in antwort
    antwort = standard.antwort("Nachrichten der Woche", [], meldungen=lambda s: _woche(
        [0.1, 2.5, 3.5]), jetzt=JETZT)
    assert "die letzten 4 Tage, nicht eine volle Woche" in antwort


def test_stories_older_than_seven_days_do_not_count() -> None:
    antwort = standard.antwort("Nachrichten der Woche", [], meldungen=lambda s: _woche(
        [0.1, 9, 12, 20]), jetzt=JETZT)
    assert "1 Meldungen aus 1 Quellen" in antwort
    antwort = standard.antwort("Nachrichten der Woche", [], meldungen=lambda s: _woche(
        [9, 12]), jetzt=JETZT)
    assert "keine Meldungen mit Datum aus den letzten sieben Tagen" in antwort


def test_undated_stories_are_not_guessed_into_the_week() -> None:
    liste = _woche([0.1, 0.2])
    liste["meldungen"][0]["datum"] = ""
    liste["meldungen"][1]["datum"] = "kein Datum"
    antwort = standard.antwort("Nachrichten der Woche", [], meldungen=lambda s: liste,
                               jetzt=JETZT)
    assert "keine Meldungen mit Datum" in antwort


def test_the_week_list_can_be_followed_up_with_a_number() -> None:
    chat = Gespraech(meldungen=lambda s: _woche([0.1, 0.5, 1, 2, 3, 6]))
    chat.sag("Nachrichten der Woche")
    art, daten = kontext.letzte_art(chat.verlauf)
    assert art == "nachrichten" and len(daten["punkte"]) >= 3
    antwort = chat.sag("Mehr zu Nummer 3")
    assert "Kurz gesagt" in antwort or "Bundestag" in antwort


def test_the_week_never_dumps_unsafe_text() -> None:
    liste = _woche([0.1, 0.5])
    liste["meldungen"][0]["titel"] = "Titel [Klick](https://evil.example/x) mit Link"
    antwort = standard.antwort("Nachrichten der Woche", [], meldungen=lambda s: liste,
                               jetzt=JETZT)
    assert "](https://evil.example" not in antwort


def test_max_adds_one_sentence_per_top_topic_from_the_articles() -> None:
    gelesen: list[str] = []

    def seite(url: str) -> tuple[str, str]:
        gelesen.append(url)
        nr = len(gelesen)
        return "T", (f"Der Bundestag hat in Runde {nr} den Haushalt für das kommende Jahr "
                     "beschlossen und die Opposition kritisierte die neuen Schulden scharf.")

    antwort = max_antwort.antwort("Nachrichten der Woche", [], meldungen=lambda s: _woche(
        [0.1, 0.5, 1, 2, 3, 6]), jetzt=JETZT, seite=seite)
    assert "**Die drei wichtigsten Themen in je einem Satz**" in antwort
    assert 1 <= len(gelesen) <= 3 and all(u.startswith("https://") for u in gelesen)
    assert antwort.rstrip().endswith("genauer zusammen.")  # der Hinweis bleibt ganz unten
    ohne = standard.antwort("Nachrichten der Woche", [], meldungen=lambda s: _woche(
        [0.1, 0.5, 1, 2, 3, 6]), jetzt=JETZT)
    assert "in je einem Satz" not in ohne


def test_max_reads_no_article_when_the_tool_gate_says_no() -> None:
    gelesen: list[str] = []
    antwort = max_antwort.antwort(
        "Nachrichten der Woche", [], meldungen=lambda s: _woche([0.1, 0.5, 1]), jetzt=JETZT,
        seite=lambda url: gelesen.append(url) or ("T", "x"), erlaubt=lambda n, a: False)
    assert not gelesen and "in je einem Satz" not in antwort
    assert antwort.startswith("**Nachrichten der Woche**")


def test_max_reads_only_articles_of_the_fixed_sources() -> None:
    liste = _woche([0.1, 0.5, 1])
    liste["meldungen"][0]["link"] = "https://evil.example/x"
    gelesen: list[str] = []
    max_antwort.antwort("Nachrichten der Woche", [], meldungen=lambda s: liste, jetzt=JETZT,
                        seite=lambda url: gelesen.append(url) or ("T", "x"))
    assert all("evil.example" not in u for u in gelesen)
# -- Folgefragen nach einem Artikel ---------------------------------------------------------

def _artikel_chat(**kw: Any) -> Gespraech:
    chat = Gespraech(**kw)
    chat.sag("Was gibt es Neues?")
    chat.sag("Mehr zu Nummer 1")
    return chat


def test_when_did_that_happen_names_the_source_and_age() -> None:
    chat = _artikel_chat()
    antwort = chat.sag("Wann ist das passiert?")
    assert antwort == "Die Meldung ist von tagesschau, vor 1 Std."
    assert "Haushalt" in chat.sag("Mehr dazu") or "Mehr kann ich" in chat.sag("Mehr dazu")


def test_other_sources_shows_the_same_story_from_other_outlets() -> None:
    chat = _artikel_chat()
    antwort = chat.sag("Was sagen andere Quellen dazu?")
    assert antwort.startswith("**Das sagen andere Quellen:**")
    assert "ZDFheute" in antwort and "tagesschau" not in antwort.split("\n", 1)[1]
    assert "Dazu passt" in chat.sag("Gibt es dazu mehr?")  # der Faden reisst nicht ab


def test_shorter_after_an_article_gives_one_sentence_and_the_source() -> None:
    chat = _artikel_chat()
    antwort = chat.sag("Fass das kürzer zusammen")
    assert antwort.startswith("**[Krieg in der Ukraine: Neue Angriffe auf Kiew]")
    assert antwort.count("\n\n") == 1 and "Kurz gesagt" not in antwort
    assert chat.sag("Mehr dazu").startswith("**[Krieg in der Ukraine")


def test_a_question_that_cannot_be_answered_does_not_break_the_thread() -> None:
    chat = _artikel_chat()
    for frage in ("Wo ist das passiert?", "Wer ist daran beteiligt?",
                  "Ist das eine gute Nachricht?", "Was bedeutet das für mich?"):
        antwort = chat.sag(frage)
        assert antwort.startswith("Das kann ich nicht beantworten – ich wähle nur Sätze aus dem "
                                  "Artikel aus"), (frage, antwort)
        assert "Wikipedia" not in antwort
    assert "Dazu passt" in chat.sag("Gibt es dazu mehr?")


def test_failed_answers_do_not_cut_the_thread() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    chat.sag("Erzähl mir etwas Unbekanntes xyzzy")  # Absage
    assert "Haushalt im Bundestag" in chat.sag("Mehr zu Nummer 3")


def test_after_news_a_real_question_with_a_topic_is_still_answered() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    assert "Für welchen Ort" in chat.sag("Wie ist das Wetter morgen?")
    assert "12:00 Uhr" in chat.sag("Wie spät ist es?")


def test_after_a_wikipedia_answer_that_does_not_go_to_wikipedia_again() -> None:
    chat = Gespraech()
    chat.sag("Wie weit ist der Mond entfernt?")
    antwort = chat.sag("Wer ist daran beteiligt?")
    assert antwort.startswith("Dazu kann ich nichts Neues sagen")


# -- Max: Folgesuche -------------------------------------------------------------------------

TREFFER = [{"title": "tagesschau", "url": "https://www.tagesschau.de/x",
            "snippet": "An den Angriffen auf Kiew waren russische Raketen und Drohnen beteiligt."},
           {"title": "Anderes", "url": "https://a.example.org/b",
            "snippet": "Beteiligt sind Russland, die Ukraine und mehrere westliche Staaten."}]


def test_max_searches_the_web_for_a_follow_up_standard_cannot_answer() -> None:
    anfragen: list[str] = []

    def suche(q: str) -> list[dict[str, str]]:
        anfragen.append(q)
        return TREFFER

    chat = _artikel_chat_max(suche)
    antwort = chat.sag("Wer ist daran beteiligt?")
    assert antwort.startswith("Dazu habe ich im Netz zu „Krieg in der Ukraine: Neue Angriffe auf "
                              "Kiew“ gesucht:")
    assert "beteiligt" in antwort and "tagesschau" in antwort
    assert anfragen and anfragen[-1].startswith("Krieg in der Ukraine: Neue Angriffe auf Kiew")
    assert all("mich" not in a.split() for a in anfragen)


def _artikel_chat_max(suche: Any, **kw: Any) -> Gespraech:
    chat = Gespraech(max_antwort, suche=suche, seite=lambda url: ("", ""), **kw)
    chat.sag("Was gibt es Neues?")
    chat.sag("Mehr zu Nummer 1")
    return chat


def test_max_searches_nothing_without_a_content_word_or_when_the_gate_says_no() -> None:
    anfragen: list[str] = []

    def suche(q: str) -> list[dict[str, str]]:
        anfragen.append(q)
        return TREFFER

    chat = _artikel_chat_max(suche)
    anfragen.clear()
    antwort = chat.sag("Wo ist das?")
    assert not anfragen and antwort.startswith("Das kann ich nicht beantworten")
    gesperrt = _artikel_chat_max(suche, erlaubt=lambda n, a: False)
    anfragen.clear()
    antwort = gesperrt.sag("Wer ist daran beteiligt?")
    assert not anfragen and antwort.startswith("Das kann ich nicht beantworten")
    assert not standard.antwort("Wer ist daran beteiligt?", [], jetzt=JETZT).startswith(
        "Dazu habe ich im Netz")

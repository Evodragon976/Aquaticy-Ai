"""20.2.5: Was sich Aquaticy von allein merkt -- keine falschen Angaben, und "nicht merken" gilt.

Jeder Test scheitert auf der Fassung davor, Gegenproben sind so benannt.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from aquaticy import memory_auto as auto
from aquaticy.memory import Memory


def _store(settings: Any) -> Memory:
    return Memory(settings.db_path, settings.data_dir, settings.memory_key)


def _texte(satz: str) -> list[str]:
    return [fakt.text for fakt in auto.extract(satz)]


# -- Namen und Anrede -----------------------------------------------------------------------------


@pytest.mark.parametrize("satz,text", [
    ("Ich heiße übrigens Tom.", "Der Nutzer heißt Tom."),
    ("Ich heiße mit Vornamen Tom.", "Der Nutzer heißt Tom."),
    ("Nenn mich bitte Lou.", "Möchte mit „Lou“ angesprochen werden."),
    ("Ich heiße Dr. Meier.", "Der Nutzer heißt Dr. Meier."),
    ("Ich heiße Prof. Dr. Anna Schmidt.", "Der Nutzer heißt Prof. Dr. Anna Schmidt."),
    ("Sag einfach Lou zu mir.", "Möchte mit „Lou“ angesprochen werden."),
    ("I’m called Bob.", "Der Nutzer heißt Bob."),
])
def test_names_without_filler_words(satz: str, text: str) -> None:
    assert _texte(satz) == [text]


@pytest.mark.parametrize("satz", ["Call me tomorrow.", "Call me maybe", "Sag Hallo zu mir.",
                                  "Nenn mich verrückt, aber das stimmt."])
def test_phrases_are_no_form_of_address(satz: str) -> None:
    assert _texte(satz) == []


# -- Wohnort, Herkunft, Arbeit, Alter -------------------------------------------------------------


@pytest.mark.parametrize("satz,text", [
    ("Ich wohne in St. Gallen.", "Wohnt in St. Gallen."),
    ("Ich wohne in Frankfurt a. M.", "Wohnt in Frankfurt a. M."),
    ("Ich wohne im Moment in Leipzig.", "Wohnt in Leipzig."),
    ("Ich wohne seit zwei Jahren in Bremen.", "Wohnt in Bremen."),
    ("Ich bin nach drei Jahren wieder nach Köln gezogen.", "Wohnt in Köln."),
    ("Ich bin letztes Jahr nach Hamburg gezogen.", "Wohnt in Hamburg."),
    ("I moved to Berlin last year.", "Wohnt in Berlin."),
    ("I moved to Berlin two years ago.", "Wohnt in Berlin."),
])
def test_the_place_is_only_the_place(satz: str, text: str) -> None:
    assert _texte(satz) == [text]


@pytest.mark.parametrize("satz", [
    "Ich wohne in Zukunft in Rom.", "Ich wohne in Berlin nicht mehr.", "Ich lebe in Angst.",
    "Ich lebe in Trennung.", "Ich lebe im Hier und Jetzt.", "I live in fear.",
    "Ich bin nach Hause gezogen.", "Ich komme aus der Dusche.", "Ich komme aus dem Fitnessstudio.",
    "Ich komme aus Versehen zu spät.", "Ich komme aus einer großen Familie.",
    "Ich arbeite für drei Stunden.", "Ich arbeite bei Regen draußen.", "I work at night.",
    "Ich arbeite für meine Mutter.", "Ich bin 25 Jahre verheiratet.",
    "Ich bin 10 Jahre jünger als sie.", "Ich mag nicht aufstehen.",
    "Mein Lieblingsfilm ist nicht mehr zu finden.", "Ich spiele gern mit meinem Hund.",
    "I like to swim.", "Ich mag, wie du schreibst.", "Ich mag wie du schreibst.",
    "Ich spreche kein Englisch.", "Ich spreche leise.", "I speak slowly.",
    "Ich habe eine Katze gesehen.", "Ich habe einen Hund überfahren.",
])
def test_these_sentences_teach_nothing_wrong(satz: str) -> None:
    assert _texte(satz) == []


@pytest.mark.parametrize("satz,text", [
    ("Ich komme aus der Türkei.", "Kommt ursprünglich aus der Türkei."),
    ("Ich komme aus dem Allgäu.", "Kommt ursprünglich aus dem Allgäu."),
    ("Ich arbeite bei der Post.", "Arbeitet bei der Post."),
    ("Ich bin 25 Jahre und wohne in Rom.", "Wohnt in Rom."),
    ("Ich wohne in Köln, arbeite aber in Bonn.", "Wohnt in Köln."),
    ("Ich mag Pizza, Anna mag Pasta.", "Mag Pizza."),
    ("Ich mag Hunde, aber keine Katzen.", "Mag Hunde."),
    ("Ich habe einen Hund namens Bello.", "Hat einen Hund namens Bello."),
])
def test_counterpart_real_facts_still_count(satz: str, text: str) -> None:
    assert text in _texte(satz) and len(_texte(satz)) == (2 if "25 Jahre" in satz else 1)


@pytest.mark.parametrize("satz", [
    "Ich wurde am 15. März 2001 geboren.", "Ich bin am 15.03.2001 in Bremen geboren.",
    "I was born on March 15, 2001.", "I was born on 15 March 2001.",
    "Mein Geburtsdatum ist der 15.03.2001."])
def test_birth_dates_in_the_usual_spellings(satz: str) -> None:
    assert _texte(satz) == ["Geboren am 15.03.2001."]


def test_counterpart_other_dates_are_no_birth_date() -> None:
    assert _texte("Ich bin am 15.03.2001 nach Berlin geflogen.") == []
    assert _texte("Ich bin am 31.02.2001 geboren.") == []


# -- Vorlieben, Sprachen, Haustiere ---------------------------------------------------------------


@pytest.mark.parametrize("satz,texte", [
    ("Ich mag Hunde, Katzen und Pferde.", ["Mag Hunde.", "Mag Katzen.", "Mag Pferde."]),
    ("Ich mag Pilze und Zwiebeln nicht.", ["Mag Pilze nicht.", "Mag Zwiebeln nicht."]),
    ("I like pizza and pasta.", ["Mag pizza.", "Mag pasta."]),
    ("Meine Lieblingsbands sind Queen und Abba.", ["Lieblingsbands: Queen und Abba."]),
    ("Ich spreche Deutsch, Englisch und Französisch.",
     ["Spricht Deutsch, Englisch und Französisch."]),
    ("Ich spreche fließend Spanisch.", ["Spricht Spanisch."]),
    ("Ich spreche Deutsch, aber meine Frau spricht Polnisch.", ["Spricht Deutsch."]),
    ("Ich habe zwei Katzen.", ["Hat zwei Katzen."]),
])
def test_lists_languages_and_pets_are_complete(satz: str, texte: list[str]) -> None:
    assert _texte(satz) == texte


# -- Fremder Text, "nicht merken", heikle Themen --------------------------------------------------


@pytest.mark.parametrize("nachricht", [
    "Übersetze ins Englische:\nIch heiße Tom und wohne in Rom.",
    "Kannst du das übersetzen: Ich heiße Tom.",
    "Korrigiere diesen Satz: Ich wohne in Rom.",
    "Fass das zusammen: Liebe Oma, ich wohne in Rom. Dein Max",
    "Schreib den Satz um: Ich mag Pizza.",
])
def test_text_to_edit_is_not_about_the_user(nachricht: str) -> None:
    assert _texte(nachricht) == [] and not auto.worth_asking(nachricht)


def test_counterpart_own_words_before_the_task_count() -> None:
    assert _texte("Ich heiße Lisa. Korrigiere bitte: Ich wohne in Rom.") == [
        "Der Nutzer heißt Lisa."]
    assert _texte("Kürzlich bin ich umgezogen. Ich wohne in Bremen.") == ["Wohnt in Bremen."]


@pytest.mark.parametrize("bitte", [
    "Merk dir das bitte nicht.", "Merke dir das nicht.", "Speicher das bitte nicht.",
    "Notiere das nicht.", "Behalte das nicht.", "Das brauchst du dir nicht zu merken.",
    "Das soll nicht gespeichert werden.", "Merk dir bitte nichts.", "Don't save my name.",
    "Don’t remember this.", "Do not memorize this.", "Das bleibt unter uns."])
def test_asking_not_to_remember_always_counts(bitte: str) -> None:
    text = "Ich wohne in Berlin. " + bitte
    assert auto.opted_out(text) and _texte(text) == [] and not auto.worth_asking(text)


@pytest.mark.parametrize("text", [
    "Merk dir, dass ich Pilze nicht mag.", "Merk dir das ich pilze nicht mag",
    "Merk dir das nicht nur heute, sondern immer.", "I don't remember where I live."])
def test_counterpart_these_are_no_opt_out(text: str) -> None:
    assert not auto.opted_out(text)


@pytest.mark.parametrize("text", [
    "Ist vorbestraft.", "Hat Epilepsie.", "Hat Asthma.", "Ist suchtkrank.", "Ist Alkoholikerin.",
    "Has cancer.", "Ist homosexuell.", "Is Jewish.", "Ist Mitglied der Linkspartei.",
    "Nimmt Antidepressiva.", "Sitzt im Rollstuhl.", "Ist Zeugin Jehovas.", "Ist blind."])
def test_delicate_topics_are_never_learned_alone(text: str) -> None:
    assert auto.parse_llm(json.dumps({"fakten": [{"art": "sonstiges", "text": text}]})) == []


@pytest.mark.parametrize("text", ["Sucht eine neue Wohnung.", "Mag Christina.",
                                  "Arbeitet als Krankenschwester.", "Lieblingsstadt: Rom."])
def test_counterpart_ordinary_facts_are_not_delicate(text: str) -> None:
    assert not auto.sensitive(text)


def test_saving_a_file_is_no_consent_to_remember_health(settings: Any) -> None:
    assert not auto.explicit_request("Speichere die Datei als PDF.")
    assert not auto.explicit_request("Save the document as PDF, please.")
    for bitte in ("Speichere, dass ich Diabetes habe.", "Merk dir meinen Namen."):
        assert auto.explicit_request(bitte), "Gegenprobe"


# -- Vergessen ------------------------------------------------------------------------------------


@pytest.mark.parametrize("satz", ["Don't forget that I like pizza.",
                                  "Never forget that I like pizza.",
                                  "I always forget that I like pizza.",
                                  "Ich lösche das mit der Pizza."])
def test_dont_forget_never_deletes(settings: Any, satz: str) -> None:
    store = _store(settings)
    auto.store_facts(store, [auto.Fact("mag:pizza", "Mag pizza.")])
    wunsch = auto.forget_request(satz)
    assert wunsch == "" and store.count() == 1


@pytest.mark.parametrize("merken,vergessen", [
    ("Ich habe einen Hund.", "Vergiss das mit dem Hund."),
    ("Ich mag Pizza.", "Vergiss, was ich über Pizza gesagt habe."),
    ("Ich mag keine Pilze.", "Vergiss, dass ich keine Pilze mag."),
    ("I live in Bremen.", "Forget that I live in Bremen."),
    ("I work at Google.", "Forget that I work at Google."),
    ("Ich mag Pilze.", "Kannst du bitte vergessen, dass ich Pilze mag?"),
])
def test_forget_requests_find_the_entry(settings: Any, merken: str, vergessen: str) -> None:
    store = _store(settings)
    assert len(auto.store_facts(store, auto.extract(merken))) == 1
    andere = store.remember("Mag Musik.", topic="person:mag:musik")
    assert len(auto.forget_matching(store, auto.forget_request(vergessen))) == 1
    assert [eintrag.id for eintrag in store.all_entries()] == [andere.id]


# -- Fragen nach dem eigenen Wissen ---------------------------------------------------------------


@pytest.mark.parametrize("frage,antwort", [
    ("Wie heiße ich nochmal?", "Du heißt Louis."), ("Wie lautet mein Name?", "Du heißt Louis."),
    ("wie heiss ich", "Du heißt Louis."), ("What’s my name?", "Du heißt Louis."),
    ("Weißt du, wo ich wohne?", "Du wohnst in Bremen."),
    ("Wo wohne ich eigentlich?", "Du wohnst in Bremen."),
])
def test_questions_about_oneself_are_answered(settings: Any, frage: str, antwort: str) -> None:
    store = _store(settings)
    auto.store_facts(store, auto.extract("Ich heiße Louis. Ich wohne in Bremen."))
    assert auto.self_answer(frage, store) == antwort


def test_counterpart_other_questions_go_to_the_model() -> None:
    for frage in ("Wie heiße ich Gäste willkommen?", "Wo wohne ich am besten in Rom?",
                  "Wer bin ich?", "Wie alt bin ich in Hundejahren?"):
        assert auto.self_question(frage) == ""

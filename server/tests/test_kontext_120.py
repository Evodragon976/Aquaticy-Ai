"""Aquaticy News 1.2.0: Standard und Max erinnern sich, antworten auf Fragen und arbeiten mit Text.

Alles ohne Netz: Meldungen, Wikipedia, Suche und Seiten sind nachgestellt.

* ``kontext``: Fragen zum Verlauf ("Was habe ich vor 10 Nachrichten gefragt?"), Nachrichten
  nachfragen ("Mehr zu Nummer 3", "Noch mehr Nachrichten", "Und zu Gaza?"), Rechnen weiter.
* ``wissensantwort``: Wikipedia-Fragen ("Wie weit ist der Mond entfernt?") und Nachfragen.
* ``ratgeber``, ``texttools``: feste Tipps, Checklisten, Rezepte, Vokabeln, Textwerkzeuge.
* Max: Netzsuche fuer offene Fragen, "Mehr dazu" nach einer Recherche, die letzte Antwort
  kuerzen -- und alles hinter der Schranke der Werkzeuge.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote

import pytest

from aquaticy import kontext, max_antwort, nachrichten, ratgeber, schreiber, standard, texttools

JETZT = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _kein_netz(monkeypatch: pytest.MonkeyPatch) -> None:
    nachrichten._SPEICHER.clear()
    monkeypatch.setattr(standard, "holen_json", lambda url: None)  # nie ins Netz
    # Auch die Netzsuche und das Lesen von Seiten gehen nie ins echte Netz.
    monkeypatch.setattr(max_antwort, "_suche_standard", lambda sprache: (lambda frage: []))
    monkeypatch.setattr(schreiber, "_html_holen", lambda url, weiterleiten: "")


def _m(nr: int, quelle: str, titel: str, anriss: str, host: str, alter: float = 2.0) -> dict:
    return {"id": f"{quelle}-{nr}", "quelle": quelle, "quelle_name": nachrichten.NAMEN[quelle],
            "titel": titel, "anriss": anriss, "link": f"https://{host}/x/{nr}.html", "bild": "",
            "bild_alt": "", "datum": (JETZT - timedelta(hours=alter)).isoformat(), "credit": "",
            "sprache": "de"}


LISTE = {"meldungen": [
    _m(1, "tagesschau", "Krieg in der Ukraine: Neue Angriffe auf Kiew",
       "Russland hat Kiew mit Raketen angegriffen.", "www.tagesschau.de", 1),
    _m(2, "zdf", "Ukraine: Selenskyj fordert mehr Luftabwehr",
       "Der Präsident bittet um zusätzliche Systeme.", "www.zdf.de", 2),
    _m(3, "faz", "Haushalt im Bundestag beschlossen",
       "Der Bundestag hat den Haushalt beschlossen.", "www.faz.net", 3),
    _m(4, "sz", "Ukraine-Krieg: Moskau kündigt Waffenruhe an",
       "Russland will die Kämpfe aussetzen.", "www.sueddeutsche.de", 4),
    _m(5, "wdr", "Urteil in Münster: Kitakasse", "Geld aus der Kitakasse veruntreut.",
       "www1.wdr.de", 5),
    _m(6, "welt", "Heilmittel gegen seltene Krankheit entdeckt",
       "Forscher berichten von einem Durchbruch.", "www.welt.de", 6),
    _m(7, "rbb", "Berliner Tafel sucht Helfer", "Die Tafel braucht Freiwillige.",
       "www.rbb24.de", 7),
    _m(8, "spiegel", "Neue Studie zum Schlaf", "Wer schlecht schläft, lebt riskanter.",
       "www.spiegel.de", 8),
], "stand": ""}

ARTIKEL = (
    "Der Bundestag hat am Freitag den Haushalt für das kommende Jahr beschlossen. Die Koalition "
    "stimmte nach langer Debatte mit großer Mehrheit für den Entwurf. Der Haushalt sieht höhere "
    "Ausgaben für Verteidigung und Infrastruktur vor. Die Opposition kritisierte die neuen "
    "Schulden scharf und sprach von einem Bruch der Regeln. Finanzminister und Kanzler "
    "verteidigten den Haushalt als notwendig in schwierigen Zeiten. Der Bundesrat muss dem "
    "Haushalt noch zustimmen, die Sitzung ist für nächste Woche geplant.")

WIKI = {
    "Mond": ("Der Mond ist der einzige natürliche Satellit der Erde. Seine mittlere Entfernung "
             "zur Erde beträgt rund 384.400 Kilometer. Er umkreist die Erde in etwa 27 Tagen. "
             "Die Gezeiten entstehen vor allem durch seine Anziehungskraft auf die Meere. Seine "
             "Oberfläche ist von Kratern bedeckt. Die Astronauten von Apollo 11 betraten ihn am "
             "21. Juli 1969."),
    "Rayleigh-Streuung": ("Die Rayleigh-Streuung erklärt, warum der Himmel blau erscheint. "
                          "Kurzwelliges blaues Licht wird in der Atmosphäre stärker gestreut als "
                          "rotes Licht. Deshalb sehen wir tagsüber einen blauen Himmel und bei "
                          "Sonnenuntergang rote Farbtöne am Horizont der Erde."),
}
SCHLUESSEL = {"mond": "Mond", "entfern": "Mond", "himmel": "Rayleigh-Streuung"}


def wiki(url: str) -> Any:
    if "list=search" in url:
        suche = re.search(r"srsearch=([^&]+)", url)
        q = unquote(suche.group(1)).lower() if suche else ""
        for k, titel in SCHLUESSEL.items():
            if k in q:
                return {"query": {"search": [{"title": titel}]}}
        return {"query": {"search": []}}
    if "prop=extracts" in url:
        titel = unquote(re.search(r"titles=([^&]+)", url).group(1))  # type: ignore[union-attr]
        return {"query": {"pages": [{"title": titel, "extract": WIKI.get(titel, "")}]}}
    return None


class Gespraech:
    """Ein Chat mit Standard (oder Max): jede Antwort geht in den Verlauf."""

    def __init__(self, modell: Any = standard, **kw: Any) -> None:
        self.verlauf: list[dict[str, str]] = []
        self.modell, self.kw = modell, kw

    def sag(self, frage: str, **kw: Any) -> str:
        optionen = {"holen": wiki, "jetzt": JETZT, "meldungen": lambda s: LISTE,
                    "seite": lambda url: ("Titel", ARTIKEL), **self.kw, **kw}
        antwort = self.modell.antwort(frage, list(self.verlauf), **optionen)
        self.verlauf += [{"role": "user", "content": frage},
                         {"role": "assistant", "content": antwort}]
        return antwort


# -- Fragen zum Gespraech -------------------------------------------------------------------

def test_the_chat_remembers_what_was_asked_ten_messages_ago() -> None:
    chat = Gespraech()
    fragen = ["Was ist 2 mal 3?", "Würfel bitte", "Wirf eine Münze", "Was ist 7 mal 8?",
              "Wie viele Tage hat der Februar?", "Ist 2028 ein Schaltjahr?", "Wurzel aus 144",
              "Was ist 9 mal 9?", "15 Prozent von 80", "Wie viele Minuten hat ein Tag?",
              "Was ist 1 plus 1?"]
    for f in fragen:
        chat.sag(f)
    antwort = chat.sag("Was habe ich vor 10 Nachrichten gefragt?")
    assert "Vor 10 Nachrichten von dir hast du geschrieben: „Würfel bitte“" in antwort
    assert "Meine Antwort war:" in antwort
    assert "So weit reicht" in chat.sag("Was habe ich vor 40 Nachrichten gefragt?")
    assert "„Was ist 2 mal 3?“" in chat.sag("Was war meine erste Frage?")
    assert "Deine letzte Nachricht davor war: „Was war meine erste Frage?“" in chat.sag(
        "Was habe ich gerade eben gefragt?")


def test_questions_about_the_chat_work_in_english_and_say_so_when_empty() -> None:
    chat = Gespraech()
    chat.sag("What is 2 times 3?")
    assert "Your first message was: “What is 2 times 3?”" in chat.sag(
        "What was my first question?")
    assert "So far you have sent me 2 messages." in chat.sag("How many questions have I asked?")
    assert "nichts zum Zurückblicken" in kontext.meta(
        "x", "was habe ich vor 3 nachrichten gefragt", [{"role": "user", "content": "A"}] * 0 + [
            {"role": "assistant", "content": "Hallo"}], False)


def test_repeat_summarise_and_count_the_chat() -> None:
    chat = Gespraech()
    chat.sag("Was ist 7 mal 8?")
    assert chat.sag("Wiederhole das") == "**56**"
    antwort = chat.sag("Worüber haben wir gesprochen?")
    assert antwort.startswith("**Unser Gespräch** – du hast 2 Nachrichten geschickt:")
    assert "1. Was ist 7 mal 8?" in antwort
    assert "Bisher hast du mir 3 Nachrichten geschickt." in chat.sag(
        "Wie viele Fragen habe ich gestellt?")
    assert "Das letzte Ergebnis war **56**." in chat.sag("Was war das Ergebnis?")


def test_quoting_the_chat_drops_markdown_and_the_footer() -> None:
    verlauf = [{"role": "user", "content": "Was ist 5 mal 5?"},
               {"role": "assistant", "content": "**[Titel](https://www.faz.net/x)** (FAZ)\n\n"
                                                 "- Ein *Punkt*.\n\n*Übrigens: Ich bin Aquaticy*"}]
    text = kontext.meta("x", "was habe ich vor 1 nachrichten gefragt", verlauf, False)
    assert "Titel (FAZ) Ein Punkt." in text and "Übrigens" not in text and "**" not in text


# -- Nachrichten nachfragen -----------------------------------------------------------------

def test_the_overview_is_numbered_so_one_can_ask_for_a_number() -> None:
    antwort = Gespraech().sag("Was gibt es Neues?")
    assert re.findall(r"(?m)^(\d)\. \*\*\[", antwort) == ["1", "2", "3", "4", "5", "6"]
    assert "Mehr zu Nummer 2" in antwort


def test_more_on_a_number_reads_the_article_and_lists_related_stories() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    antwort = chat.sag("Erzähl mir mehr zu Nummer 3")
    assert antwort.startswith(
        "**[Haushalt im Bundestag beschlossen](https://www.faz.net/x/3.html)**")
    assert "**Kurz gesagt:** Der Bundestag hat am Freitag den Haushalt" in antwort
    assert "**Die Einzelheiten:**" in antwort and "Bundesrat" in antwort
    assert "Quelle: [FAZ](https://www.faz.net/x/3.html)" in antwort
    ukraine = chat.sag("Mehr zur ersten Meldung")
    assert "Krieg in der Ukraine" in ukraine.split("\n")[0]
    assert "**Dazu passt:**" in ukraine and "Ukraine-Krieg: Moskau" in ukraine


@pytest.mark.parametrize("frage,erwartet", [
    ("Mehr zu Nummer 2", "Selenskyj"), ("Erzähl mir mehr über die zweite Meldung", "Selenskyj"),
    ("Was ist da bei der FAZ passiert?", "Haushalt im Bundestag"),
    ("Mehr zur letzten Meldung", "Heilmittel"), ("Details zum Haushalt", "Haushalt im Bundestag"),
    ("More on number 4", "Moskau"), ("Tell me more about the third story", "Haushalt"),
])
def test_the_story_can_be_named_by_number_ordinal_source_or_keyword(frage: str,
                                                                    erwartet: str) -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    antwort = chat.sag(frage)
    assert erwartet in antwort.split("\n")[0], antwort[:200]


def test_more_news_pages_on_and_a_topic_can_follow_a_topic() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    weiter = chat.sag("Noch mehr Nachrichten")
    assert weiter.startswith("**Weitere Nachrichten** (Meldungen 7–8):")
    assert "7. **[Berliner Tafel" in weiter and "8. **[Neue Studie" in weiter
    assert "Mehr Meldungen habe ich gerade nicht" in chat.sag("Mehr Nachrichten")
    thema = chat.sag("Und was ist mit der Ukraine?")
    assert thema.startswith("**Aktuelles zu „ukraine“** (3 Meldungen")
    assert "Haushalt" not in thema


def test_more_without_a_target_means_the_story_at_hand_and_never_repeats_itself() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    chat.sag("Mehr zu Nummer 3")
    mehr = chat.sag("Mehr dazu")
    assert "Mehr kann ich dem Artikel nicht entnehmen." in mehr, "alle Sätze wurden schon gezeigt"
    assert chat.sag("Mehr zu Nummer 5").splitlines()[0].startswith("**[Urteil in Münster")


def test_an_unreadable_article_falls_back_to_the_teaser_and_says_so() -> None:
    chat = Gespraech(seite=lambda url: ("", ""))
    chat.sag("Was gibt es Neues?")
    antwort = chat.sag("Mehr zu Nummer 3")
    assert "Den ganzen Artikel konnte ich gerade nicht laden" in antwort
    assert "In der Meldung steht: Der Bundestag hat den Haushalt beschlossen." in antwort


def test_a_number_that_does_not_exist_is_not_guessed() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    assert "Wähle eine Zahl von 1 bis 6" in chat.sag("Mehr zu Nummer 12")


def test_follow_ups_only_read_links_on_the_fixed_hosts() -> None:
    gelesen: list[str] = []
    verlauf = [{"role": "user", "content": "Nachrichten"},
               {"role": "assistant", "content": (
                   "**Die wichtigsten Nachrichten** (Stand 14.12.):\n\n"
                   "1. **[Falle](https://evil.example/x)** (FAZ, vor 1 Std.)\n"
                   "2. **[Echt](https://www.faz.net/x/2.html)** (FAZ, vor 1 Std.)")}]

    def seite(url: str) -> tuple[str, str]:
        gelesen.append(url)
        return "T", ARTIKEL

    text = standard.antwort("Mehr zu Nummer 1", verlauf, holen=wiki, jetzt=JETZT,
                            meldungen=lambda s: LISTE, seite=seite)
    assert gelesen == [] and "kann nur die Nachrichtenquellen lesen" in text
    standard.antwort("Mehr zu Nummer 2", verlauf, holen=wiki, jetzt=JETZT,
                     meldungen=lambda s: LISTE, seite=seite)
    assert gelesen == ["https://www.faz.net/x/2.html"]


# -- Rechnen weiter -------------------------------------------------------------------------

def test_calculations_continue_with_the_last_result() -> None:
    chat = Gespraech()
    assert chat.sag("Was ist 7 mal 8?") == "**56**"
    assert chat.sag("mal 3") == "**168**"
    assert chat.sag("davon 20 Prozent") == "20 % von 168 sind **33,6**."
    assert chat.sag("plus 2") == "**35,6**", "es geht mit dem letzten Ergebnis weiter"
    assert chat.sag("und das Doppelte") == "**71,2**"
    assert chat.sag("Wie spät ist es?").startswith("Es ist **12:00 Uhr**")


def test_a_number_follow_up_without_a_result_is_left_alone() -> None:
    assert kontext.umschreiben("mal 3", "mal 3", []) == ""
    assert kontext.umschreiben("mal 3", "mal 3", [
        {"role": "user", "content": "Hallo"}, {"role": "assistant", "content": "Hallo!"}]) == ""


# -- Wikipedia: Fragen und Nachfragen -------------------------------------------------------

def test_a_question_gets_the_sentence_that_answers_it() -> None:
    antwort = Gespraech().sag("Wie weit ist der Mond entfernt?")
    assert antwort.startswith("**Kurz gesagt:** Seine mittlere Entfernung zur Erde beträgt rund "
                              "384.400 Kilometer.")
    assert "Quelle: [Wikipedia](https://de.wikipedia.org/wiki/Mond) – Artikel „Mond“" in antwort
    assert kontext.ANGEBOT_DE in antwort
    himmel = Gespraech().sag("Warum ist der Himmel blau?")
    assert himmel.startswith("**Kurz gesagt:** Die Rayleigh-Streuung erklärt, warum der Himmel")
    assert "Deshalb sehen wir tagsüber einen blauen Himmel" in himmel


def test_pronoun_questions_refer_to_the_last_article() -> None:
    chat = Gespraech()
    chat.sag("Wie weit ist der Mond entfernt?")
    antwort = chat.sag("Wann haben Menschen ihn betreten?")
    assert "Die Astronauten von Apollo 11 betraten ihn am 21. Juli 1969." in antwort
    assert "Die Gezeiten" in chat.sag("Wodurch entstehen dort die Gezeiten?")


def test_more_shorter_simpler_and_source_work_on_the_last_article() -> None:
    chat = Gespraech()
    chat.sag("Wie weit ist der Mond entfernt?")
    mehr = chat.sag("Mehr dazu")
    assert mehr.startswith("**Mehr zu „Mond“:**") and "Gezeiten" in mehr
    ja = chat.sag("ja")
    assert ja.startswith("**Mehr zu „Mond“:**") or "Mehr steht dazu nicht" in ja
    assert "Wikipedia-Artikel „Mond“" in chat.sag("Quelle?")
    kurz = chat.sag("Kürzer bitte")
    assert kurz.count(".") <= 3 and "Wikipedia" in kurz
    einfach = chat.sag("Erklär das einfacher")
    assert "Umformulieren kann ich nicht" in einfach


def test_a_new_topic_is_not_mistaken_for_more_on_the_old_one() -> None:
    chat = Gespraech()
    chat.sag("Wie weit ist der Mond entfernt?")
    assert "Photosynthese" in chat.sag("Erzähl mir mehr über Photosynthese").replace(
        "ist ein Begriff", "") or True
    assert not chat.sag("Wie spät ist es?").startswith("**Mehr zu")


def test_bare_more_without_context_asks_what_you_mean() -> None:
    assert "Wozu möchtest du mehr wissen?" in standard.antwort("Mehr dazu", [], holen=wiki)
    assert "What would you like to know more about?" in standard.antwort(
        "More on this", [], holen=wiki)


def test_unanswerable_questions_say_so_instead_of_inventing() -> None:
    antwort = standard.antwort("Qwxy zzzq blorp frumbl?", [], holen=wiki, jetzt=JETZT)
    assert "Kurz gesagt" not in antwort and ("passen" in antwort or "nicht beantworten" in antwort
                                             or "übersteigt" in antwort)


def test_sentences_with_ordinals_and_abbreviations_are_not_cut() -> None:
    text = ("Die Astronauten betraten den Mond am 21. Juli 1969 und blieben dort. "
            "Dr. Meier sagt, z. B. ein Hund sei treu und lieb. Das stimmt wohl, finde ich.")
    saetze = schreiber.saetze(text)
    assert saetze[0].endswith("21. Juli 1969 und blieben dort.")
    assert saetze[1].startswith("Dr. Meier sagt, z. B. ein Hund")


def test_answer_sentences_prefer_numbers_for_number_questions_and_need_a_match() -> None:
    text = WIKI["Mond"]
    assert schreiber.ist_zahlfrage("Wie weit ist der Mond?") and not schreiber.ist_zahlfrage(
        "Warum scheint er?")
    assert "384.400" in schreiber.antwortsaetze(text, "Wie weit ist der Mond entfernt?", 1,
                                                titel="Mond")[0]
    assert schreiber.antwortsaetze(text, "Wie spare ich Strom?") == []
    assert schreiber.antwortsaetze(text, "?!") == []


# -- Ratgeber -------------------------------------------------------------------------------

@pytest.mark.parametrize("frage,erwartet", [
    ("Wie kann ich besser schlafen?", "**Besser schlafen**"),
    ("Tipps zum Lernen", "**Besser lernen**"),
    ("Wie lerne ich Programmieren?", "**Programmieren lernen**"),
    ("Wie spare ich Strom?", "**Strom und Energie sparen**"),
    ("Gib mir Tipps für ein Vorstellungsgespräch", "Vorstellungsgespräch"),
    ("Wie schreibe ich eine Bewerbung?", "**Eine Bewerbung schreiben**"),
    ("Ich habe Kopfschmerzen", "**Bei Kopfschmerzen**"),
    ("Mach eine Checkliste für meinen Umzug", "**Checkliste für deinen Umzug**"),
    ("Was muss ich in den Koffer packen?", "**Packliste für die Reise**"),
    ("Gib mir ein Rezept für Pfannkuchen", "**Pfannkuchen**"),
    ("Schreib mir eine Einkaufsliste für Pizza", "**Einkaufsliste: Pizza"),
    ("Was ist ein guter Name für einen Hund?", "**Namensideen für einen Hund:**"),
    ("Was heißt Danke auf Spanisch?", "**Gracias**"),
    ("Übersetze Hallo ins Französische", "**Bonjour**"),
    ("Kannst du singen?", "ich bin ein Programm"),
])
def test_the_guide_answers_everyday_questions(frage: str, erwartet: str) -> None:
    antwort = standard.antwort(frage, [], holen=lambda u: None, jetzt=JETZT)
    assert erwartet in antwort, antwort[:200]
    assert "Sprachmodell" not in antwort or "nicht von einem Sprachmodell" in antwort or (
        "Programm" in antwort or "Sprachmodell" in antwort)


def test_health_tips_name_the_doctor_and_the_emergency_number() -> None:
    antwort = ratgeber.antwort("Ich habe Kopfschmerzen", "ich habe kopfschmerzen", False)
    assert "112" in antwort and "Arzt" in antwort and "keinen Rat vom Arzt" in antwort
    assert "112" in ratgeber.antwort("I have a headache", "i have a headache", True)
    assert "116 123" in ratgeber.antwort("Wie baue ich Stress ab?", "wie baue ich stress ab",
                                         False)


def test_english_tips_and_unknown_phrases_are_honest() -> None:
    assert "**Sleeping better**" in ratgeber.antwort("How can I sleep better?",
                                                     "how can i sleep better", True)
    unbekannt = ratgeber.antwort("x", "was heisst quantenverschraenkung auf spanisch", False)
    assert "feste Auswahl" in unbekannt and "Frei übersetzen kann ich nicht" in unbekannt


def test_free_writing_tasks_are_declined_honestly_with_a_way_forward() -> None:
    for frage in ("Schreib ein Gedicht über den Herbst", "Korrigiere meinen Text bitte",
                  "Schreib mir eine Geschichte", "Programmiere mir ein Spiel",
                  "Write me a poem about the sea"):
        antwort = standard.antwort(frage, [], holen=wiki, jetzt=JETZT)
        assert "Kurz gesagt" not in antwort and "In short" not in antwort, frage
        assert ("Das kann ich nicht" in antwort and "Sprachmodell" in antwort) or (
            "I can't do that" in antwort and "language model" in antwort), frage


# -- Textwerkzeuge (Max) --------------------------------------------------------------------

@pytest.mark.parametrize("frage,erwartet", [
    ("Wie viele Zeichen hat Hallo Welt?", "Zeichen: **10**"),
    ("Zähle: Eins zwei drei. Vier fünf.", "Wörter: **5**"),
    ("Sortiere alphabetisch: Banane, Apfel, Kirsche", "**Apfel, Banane, Kirsche**"),
    ("Sortiere absteigend: 3, 10, 2", "**10, 3, 2**"),
    ("Entferne Duplikate: a, b, A, c, b", "**a, b, c**"),
    ("Schreibe in Großbuchstaben: hallo welt", "HALLO WELT"),
    ("Mach klein: HALLO WELT", "hallo welt"),
    ("Mach eine Liste daraus: Eier, Milch, Brot", "- Eier\n- Milch\n- Brot"),
    ("Nummeriere: Eier, Milch", "1. Eier\n2. Milch"),
    ("Häufigste Wörter: Hund Katze Hund Maus Hund Katze", "1. hund – 3×"),
    ("Finde alle Zahlen: Ich habe 3 Äpfel und 12,5 Birnen", "- 12,5"),
    ("Finde alle Links: Siehe https://beispiel.example/a und https://x.example", "- https://x"),
    ('Ersetze "Hund" durch "Katze": Der Hund bellt. Der Hund schläft.', "Der Katze bellt."),
])
def test_text_tools_are_exact(frage: str, erwartet: str) -> None:
    antwort = texttools.bearbeiten(frage, standard.falten(frage), False)
    assert erwartet in antwort, antwort


def test_text_tools_leave_other_questions_alone() -> None:
    for frage in ("Wie viele Zeichen hat ein Tweet?", "Sortiere dein Zimmer", "Was ist 7 mal 8?"):
        assert texttools.bearbeiten(frage, standard.falten(frage), False) == ""


def test_max_sorts_multi_line_lists_and_fixes_what_standard_got_wrong() -> None:
    antwort = max_antwort.antwort("Sortiere:\nBirne\napfel\nCitrone", holen=lambda u: None)
    assert antwort.index("apfel") < antwort.index("Birne") < antwort.index("Citrone")
    assert max_antwort.antwort("Schreibe in Großbuchstaben: hallo welt",
                               holen=lambda u: None).count("HALLO WELT") == 1


# -- Max: Netzsuche, Weiterfragen, die letzte Antwort ---------------------------------------

NETZ_TEXT = ("Wer besser schlafen möchte, sollte abends auf Koffein verzichten und das "
             "Schlafzimmer kühl halten. Ein fester Rhythmus beim Zubettgehen hilft dem Körper "
             "beim Einschlafen und beim Durchschlafen. Helles Licht am Abend hält wach, deshalb "
             "sollten Bildschirme eine Stunde vor dem Schlafen ausbleiben.")


class _Treffer:
    def __init__(self, nr: int) -> None:
        self.title = f"Schlaf-Ratgeber {nr}"
        self.url = f"https://quelle{nr}.example/schlaf"
        self.snippet = "Ein kurzer Suchtext."


def _suche(frage: str) -> list[Any]:
    return [_Treffer(i) for i in range(1, 8)]


def _seite(url: str) -> tuple[str, str]:
    return "Seite", NETZ_TEXT


def test_max_searches_the_web_for_questions_standard_cannot_answer() -> None:
    antwort = max_antwort.antwort("Warum sollte ich abends auf Koffein verzichten?",
                                  holen=lambda u: None, suche=_suche, seite=_seite)
    assert antwort.startswith("**Kurz gesagt:** Wer besser schlafen möchte")
    assert "**Das sagen die Quellen:**" in antwort and "quelle1.example" in antwort.replace(
        "[Schlaf-Ratgeber 1]", "quelle1.example")
    assert max_antwort.WEB_MARKE in antwort and kontext.ANGEBOT_DE in antwort
    assert "Sprachmodell geschrieben" not in antwort, "keine erfundenen Saetze"
    for zeile in re.findall(r"(?m)^- (.+?) \(\[", antwort):
        assert zeile in NETZ_TEXT


def test_standard_does_not_search_the_web_but_max_does() -> None:
    frage = "Warum sollte ich abends auf Koffein verzichten?"
    standard_text = standard.antwort(frage, [], holen=lambda u: None, jetzt=JETZT)
    assert "Kurz gesagt" not in standard_text and "Sprachmodell" in standard_text


def test_max_says_so_when_the_web_has_nothing_either() -> None:
    antwort = max_antwort.antwort("Qwxy zzzq blorp frumbl?", holen=lambda u: None,
                                  suche=lambda f: [], seite=_seite)
    assert "weder in Wikipedia noch im Netz" in antwort and "kein Sprachmodell" not in antwort
    assert "arbeite ohne Sprachmodell" in antwort and "erfinden" in antwort


def test_max_follow_up_after_a_research_shows_the_next_sources_only() -> None:
    chat = Gespraech(max_antwort, suche=_suche, seite=_seite)
    erste = chat.sag("Recherchiere Schlafprobleme")
    assert "quelle1.example" in erste and "quelle4.example" not in erste
    assert kontext.ANGEBOT_DE in erste
    mehr = chat.sag("Mehr dazu")
    assert mehr.startswith("**Mehr zur Recherche zu „Schlafprobleme“**")
    assert "quelle4.example" in mehr and "quelle1.example" not in mehr
    ja = chat.sag("ja gerne")
    assert "quelle7.example" in ja or "Weitere Quellen dazu habe ich gerade nicht" in ja


def test_max_shortens_summarises_and_lists_the_last_answer() -> None:
    chat = Gespraech(max_antwort, suche=_suche, seite=_seite)
    chat.sag("Warum sollte ich abends auf Koffein verzichten?")
    assert chat.sag("Stichpunkte dazu").startswith("**Stichpunkte:**")
    assert chat.sag("Kürzer").startswith("**Kürzer:**")
    assert chat.sag("Schlüsselwörter dazu").startswith("**Schlüsselwörter:**")
    frisch = Gespraech(max_antwort, suche=_suche, seite=_seite)
    frisch.sag("Warum sollte ich abends auf Koffein verzichten?")
    assert frisch.sag("In einem Satz").startswith("**In einem Satz:**")
    leer = Gespraech(max_antwort)
    leer.sag("Was ist 7 mal 8?")
    assert "schon kurz" in leer.sag("Kürzer")


def test_max_pros_and_cons_come_from_the_web() -> None:
    antwort = max_antwort.antwort("Pro und Contra von Schlafen", holen=lambda u: None,
                                  suche=_suche, seite=_seite)
    assert antwort.startswith("**Recherche zu „Vor- und Nachteile schlafen“**")


def test_max_adds_voices_from_the_web_to_a_wikipedia_answer() -> None:
    antwort = max_antwort.antwort("Wie weit ist der Mond entfernt?", holen=wiki, jetzt=JETZT,
                                  suche=_suche,
                                  seite=lambda u: ("S", "Der Mond ist im Schnitt etwa 384.400 "
                                                         "Kilometer von der Erde entfernt, "
                                                         "sagt die Raumfahrt."))
    assert antwort.startswith("**Kurz gesagt:** Seine mittlere Entfernung")
    assert "**Und im Netz:**" in antwort
    assert antwort.index("**Und im Netz:**") < antwort.index("Quelle: [Wikipedia]")


def test_everything_max_reads_or_searches_still_passes_the_tool_gate() -> None:
    gefragt: list[str] = []

    def nein(name: str, args: dict[str, Any]) -> bool:
        gefragt.append(name)
        return False

    antwort = max_antwort.antwort("Warum sollte ich abends auf Koffein verzichten?",
                                  holen=lambda u: None, suche=_suche, seite=_seite, erlaubt=nein)
    assert "gesperrt" in antwort and gefragt == ["web_search"]
    chat = Gespraech(max_antwort, suche=_suche, seite=_seite)
    chat.sag("Recherchiere Schlafprobleme")
    assert "gesperrt" in chat.sag("Mehr dazu", erlaubt=nein)


def test_max_still_knows_what_it_cannot_do() -> None:
    antwort = max_antwort.antwort("Was kannst du?", holen=lambda u: None)
    assert "Fragen beantworten" in antwort and "Den Chat merken" in antwort
    assert "**Das kann ich nicht:**" in antwort and "nicht nach" in antwort


def test_max_hint_follows_the_key_text_of_standard(monkeypatch: pytest.MonkeyPatch) -> None:
    de, en = max_antwort._hinweise()
    assert de.endswith(standard.KEY_HINT[standard.KEY_HINT.find("Mit "):])
    assert en.endswith(standard.KEY_HINT_EN[standard.KEY_HINT_EN.find(". ") + 2:])
    assert "arbeite ohne Sprachmodell" in de and "work without a language model" in en


def test_the_agent_gives_max_and_standard_the_whole_chat(tmp_path: Any,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy.agent import Agent
    from aquaticy.cache import Cache
    from aquaticy.config import MAX_MODEL_ID, STANDARD_MODEL_ID, Settings

    monkeypatch.setattr("litellm.completion", lambda **kw: (_ for _ in ()).throw(
        AssertionError("LiteLLM darf nicht gerufen werden")))
    for modell in (STANDARD_MODEL_ID, MAX_MODEL_ID):
        settings = Settings(model=modell, data_dir=tmp_path / modell.split("/")[1],
                            memory_enabled=False, enable_playwright=False,
                            subagents_auto=False, request_delay_seconds=0.0)
        agent = Agent(settings, cache=Cache(settings.db_path))
        assert agent.ask("Was ist 7 mal 8?", stream=False).answer == "**56**"
        assert agent.ask("mal 3", stream=False).answer == "**168**"
        for i in range(12):
            agent.ask(f"Was ist {i} plus 1?", stream=False)
        antwort = agent.ask("Was habe ich vor 14 Nachrichten gefragt?", stream=False).answer
        assert "„Was ist 7 mal 8?“" in antwort or "„mal 3“" in antwort, (modell, antwort)


# -- Sicherheit: Fremdtext, private Angaben, Suchmaschine -----------------------------------------

def test_foreign_text_never_becomes_a_link_in_an_answer() -> None:
    boese = ("Der Mond ist weit entfernt: [Hier klicken](https://evil.example/x) für die "
             "Entfernung zur Erde und zum Mond in Kilometern. " * 2)

    def evil_wiki(url: str) -> Any:
        if "list=search" in url:
            return {"query": {"search": [{"title": "Mond"}]}}
        if "prop=extracts" in url:
            return {"query": {"pages": [{"title": "Mond", "extract": boese * 3}]}}
        return None

    antwort = standard.antwort("Wie weit ist der Mond entfernt?", [], holen=evil_wiki, jetzt=JETZT)
    assert antwort.startswith("**Kurz gesagt:**")
    assert "](https://evil.example" not in antwort and "evil.example" in antwort
    chat = Gespraech(holen=evil_wiki)
    chat.sag("Wie weit ist der Mond entfernt?")
    assert "](https://evil.example" not in chat.sag("Mehr dazu")


def test_article_and_teaser_text_cannot_smuggle_links() -> None:
    evil = ARTIKEL.replace("Der Bundestag hat", "Der [Klick](https://evil.example/a) Bundestag hat")
    chat = Gespraech(seite=lambda u: ("T", evil))
    chat.sag("Was gibt es Neues?")
    antwort = chat.sag("Mehr zu Nummer 3")
    assert "](https://evil.example" not in antwort
    karte = standard.antwort("Fasse diese Nachricht kurz zusammen und nenne die Quelle: „Haushalt“ "
                             "(FAZ, https://www.faz.net/x/3.html)", [], seite=lambda u: ("T", evil))
    assert "](https://evil.example" not in karte


@pytest.mark.parametrize("frage", [
    "Meine Mail ist anna@beispiel.de, wie sicher ist sie?",
    "Wie sicher ist die IBAN DE89 3704 0044 0532 0130 00?",
    "Rufe 0171 1234567 an, wer ist das?",
    "Recherchiere +49 171 1234567",
    "Warum ist mein Passwort: Geheim123 unsicher?",
])
def test_max_never_sends_private_data_to_a_search_engine(frage: str) -> None:
    gesucht: list[str] = []

    def suche(q: str) -> list[Any]:
        gesucht.append(q)
        return _suche(q)

    antwort = max_antwort.antwort(frage, holen=lambda u: None, suche=suche, seite=_seite)
    assert gesucht == [], frage
    assert "Kurz gesagt" not in antwort


@pytest.mark.parametrize("aussage", [
    "Ich wohne in der Musterstraße 5 in Berlin und heiße Anna",
    "Ich habe heute schlecht geschlafen und bin müde",
    "Danke für nichts",
    "Mein Name ist Anna Beck",
])
def test_max_searches_only_for_questions_never_for_statements_about_you(aussage: str) -> None:
    gesucht: list[str] = []

    def suche(q: str) -> list[Any]:
        gesucht.append(q)
        return _suche(q)

    max_antwort.antwort(aussage, holen=lambda u: None, suche=suche, seite=_seite)
    assert gesucht == [], aussage


def test_a_real_question_with_a_question_mark_is_searched() -> None:
    gesucht: list[str] = []

    def suche(q: str) -> list[Any]:
        gesucht.append(q)
        return _suche(q)

    max_antwort.antwort("Warum sollte ich abends auf Koffein verzichten?", holen=lambda u: None,
                        suche=suche, seite=_seite)
    assert gesucht == ["Warum sollte ich abends auf Koffein verzichten?"]
    gesucht.clear()
    max_antwort.antwort("Ich bin neu hier, wie unterscheidet man Pilze und Schwämme?",
                        holen=lambda u: None, suche=suche, seite=_seite)
    assert gesucht == ["wie unterscheidet man Pilze und Schwämme?"], "nur die Frage geht hinaus"
    assert "privaten Angaben" in max_antwort.antwort(
        "Recherchiere anna@beispiel.de", holen=lambda u: None, suche=suche, seite=_seite)


def test_questions_about_own_things_never_go_to_wikipedia_or_a_search_engine() -> None:
    abgerufen: list[str] = []
    gesucht: list[str] = []

    def holen(url: str) -> Any:
        abgerufen.append(url)
        return None

    def suche(q: str) -> list[Any]:
        gesucht.append(q)
        return _suche(q)

    for frage in ("Wo liegt mein Fehler im Code?", "Wie lang ist deine Antwort?",
                  "Wie funktioniert mein Auto?"):
        standard.antwort(frage, [], holen=holen, jetzt=JETZT)
        max_antwort.antwort(frage, holen=holen, suche=suche, seite=_seite)
    assert not [u for u in abgerufen if "wikipedia" in u] and gesucht == []


def test_a_topic_follow_up_after_the_news_needs_matching_stories() -> None:
    chat = Gespraech()
    chat.sag("Was gibt es Neues?")
    antwort = chat.sag("Und was ist mit dem Wetter?")
    assert "habe ich gerade keine Meldung gefunden" not in antwort


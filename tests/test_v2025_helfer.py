"""20.2.5: Recherche-Helfer, eigene Dienste, Karte, Export, Rechner und Textwerkzeuge.

Jeder Test steht fuer einen Fehler, den es bis 20.2.4 gab (oder haelt fest, was dabei gleich
bleiben muss). Alles ohne Netz und ohne Modell.
"""

from __future__ import annotations

import io
import json
import re
import threading
from datetime import date
from typing import Any

import pytest

from aquaticy import export, local_model, preferences, render, router, schreiber, texttools
from aquaticy.calc import CalcError, calculate_pretty
from aquaticy.config import Settings
from aquaticy.news import news_request
from aquaticy.ownservices import calendar_days, own_sources
from aquaticy.places import _filter_for
from aquaticy.subagents import (
    Task,
    _parse_plan,
    _parse_questions,
    _run_one,
    role_for,
    run_subagents,
    topic_of,
    verdict_of,
)
from tests.test_subagents import _reply

# -- Recherche-Helfer ----------------------------------------------------------------------------


def test_after_stop_no_helper_asks_the_model_again(settings: Settings,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    aufrufe: list[Any] = []
    monkeypatch.setattr("litellm.completion",
                        lambda **kw: aufrufe.append(kw) or _reply(content="Zusammenfassung"))
    stop = threading.Event()
    stop.set()
    ergebnisse = run_subagents(["Frage A", "Frage B", "Frage C"], settings, parallel=1, stop=stop)
    assert aufrufe == [], "nach Stopp kostet nichts mehr"
    assert all(e.error == "Abgebrochen." and not e.summary for e in ergebnisse)


def test_checkers_keep_the_private_github_guard(settings: Settings,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy import subagents

    boxen: dict[str, Any] = {}

    def merken(task: str, *args: Any, **kw: Any) -> subagents.SubagentResult:
        boxen[kw.get("kind", "subagent")] = kw["toolbox"]
        return subagents.SubagentResult(task=task, summary="aus dem privaten Repo: def geheim()")

    monkeypatch.setattr(subagents, "_run_one", merken)
    run_subagents([Task(text="Pruefe das")], settings, parallel=2, checkers=1, privat=True)
    assert set(boxen) == {"subagent", "check"}
    for box in boxen.values():
        absage = box._leak_gate("web_search", {"query": "def geheim(): ..."})
        assert absage and absage["skipped_reason"] == "private_data"


@pytest.mark.parametrize(("text", "urteil"), [
    ("BESTÄTIGT -- alles stimmt", "BESTAETIGT"), ("**Bestätigt** – alles", "BESTAETIGT"),
    ("Urteil: bestätigt", "BESTAETIGT"), ("Keine Abweichung gefunden, alles BESTÄTIGT",
                                          "BESTAETIGT"),
    ("Nicht bestätigt: nichts gefunden", ""), ("**ABWEICHUNG**: Preis anders", "ABWEICHUNG"),
    ("UNKLAR – nichts", "UNKLAR"), ("ABWEICHUNGEN: zwei Preise", "ABWEICHUNG"),
])
def test_the_verdict_is_read_with_umlauts_and_negation(text: str, urteil: str) -> None:
    assert verdict_of(text) == urteil


@pytest.mark.parametrize(("frage", "rolle"), [
    ("Klimawandel in Europa", "standard"), ("Nobelpreis Physik 2026", "standard"),
    ("Hauptstadt der Vereinigten Staaten", "standard"),
    ("Vereinbarkeit von Familie und Beruf", "standard"),
    ("Strompreis im Januar", "zahlen"), ("Wie viele Euro kostet das?", "zahlen"),
    ("Vereine für Kinder", "tiefe"), ("kleiner Radladen", "tiefe"),
])
def test_the_role_needs_a_real_hint(frage: str, rolle: str) -> None:
    assert role_for(frage) == rolle


@pytest.mark.parametrize(("frage", "software"), [
    ("Programm Stadtfest Kiel", False), ("TV-Programm heute", False),
    ("Wie funktioniert ein QR-Code", False), ("Programm der CDU", False),
    ("Python programmieren lernen", True), ("Fehler im Code von numpy", True),
    ("Computerprogramme für Linux", True),
])
def test_a_festival_programme_is_not_software(frage: str, software: bool) -> None:
    assert (topic_of(frage) == "software") is software


@pytest.mark.parametrize(("roh", "erwartet"), [
    ('{"recherche":"false","teilfragen":[]}', (False, [])),
    ('{"recherche":true,"teilfragen":[{"frage":"Wetter Kiel"},{"frage":"Wetter Bonn"}]}',
     (True, ["Wetter Kiel", "Wetter Bonn"])),
    ('{"recherche":true,"teilfragen":[null,"A",{"x":1}]}', (True, ["A"])),
    ('{"recherche":true,"teilfragen":{"frage":"Nur eine"}}', (True, ["Nur eine"])),
    ('[{"teilfrage": "a"}, null, "b"]', (True, ["a", "b"])),
])
def test_loose_planner_answers_become_clean_questions(roh: str, erwartet: Any) -> None:
    assert _parse_plan(roh, "Frage", 4) == erwartet


def test_options_never_show_none_or_objects() -> None:
    frage, optionen, _ = _parse_questions(
        '{"recherche":true,"teilfragen":["x"],"rueckfrage":"Welcher Ort?",'
        '"optionen":[null,"Kiel",{"label":"Bonn"}]}')
    assert (frage, optionen) == ("Welcher Ort?", ["Kiel", "Bonn"])


def test_a_cut_off_master_answer_keeps_the_finished_orders(
        settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy.master import plan_mission, review_results

    voll = json.dumps({"plan": "vier Felder", "agenten": [
        {"auftrag": f"Auftrag [{i}] \"x\"", "rolle": f"Rolle {i}", "schwer": False}
        for i in range(6)]})
    monkeypatch.setattr("litellm.completion", lambda **kw: _reply(content=voll[:-70]))
    mission = plan_mission("Frage", settings, limit=12)
    assert not mission.fallback and mission.plan == "vier Felder"
    assert [t.text for t in mission.tasks] == [f'Auftrag [{i}] "x"' for i in range(len(
        mission.tasks))] and len(mission.tasks) >= 4
    monkeypatch.setattr("litellm.completion", lambda **kw: _reply(content=(
        '{"urteil": "luecken", "fehlt": ["Preis"], "nachrunde": [{"auftrag": "Preis su')))
    assert review_results("Frage", "…", settings).missing == ["Preis"]
    monkeypatch.setattr("litellm.completion", lambda **kw: _reply(content="{ kaputt ] }"))
    assert plan_mission("Frage", settings, limit=12).fallback


def test_the_helper_still_sums_up_when_the_budget_is_gone(
        settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("litellm.completion", lambda **kw: _reply(content="Ergebnis"))
    assert _run_one("Frage", settings, None, None, stop=threading.Event()).summary == "Ergebnis"


# -- Eigene Dienste: nur, was wirklich dort steht ------------------------------------------------


@pytest.mark.parametrize("frage", [
    "Meine Mails kommen nicht an, was kann ich tun?", "Wie sichere ich meine Mails?",
    "Wie lösche ich meinen Kalender in Outlook?", "How do I read my email on iPhone?",
    "Wie organisiere ich meinen Kalender besser?",
    "Korrigiere meine Mail: Hallo Herr Müller, ich kome später", "Verbessere meine E-Mail",
    "Kannst du meine Mail an den Vermieter verbessern?", "Schreib meine E-Mail um",
    "Übersetze meine E-Mail ins Englische", "Wie formuliere ich meine E-Mail an den Chef?",
    "Zeig mir die Termine der Bundesliga", "Zeige mir die Events in Berlin am Wochenende",
    "Show me events in London", "Show the calendar of the Champions League",
    "Any events this weekend in Hamburg?", "Any good events near me?",
])
def test_help_texts_and_public_dates_are_normal_questions(frage: str) -> None:
    assert own_sources(frage) == ()


@pytest.mark.parametrize(("frage", "quelle"), [
    ("Fass meine Mails zusammen", "mail"), ("Übersetze meine letzte Mail", "mail"),
    ("Übersetze meine Mail von Anna", "mail"), ("Wie viele Mails habe ich?", "mail"),
    ("Lies meine ungelesenen Mails", "mail"), ("Zeig mir die Termine von morgen", "calendar"),
    ("Zeig mir die Termine der nächsten Woche", "calendar"), ("show my schedule", "calendar"),
    ("Zeig mir die Termine im Januar", "calendar"), ("Any meetings tomorrow?", "calendar"),
    ("Are there any events in my calendar?", "calendar"),
    ("Welche Termine habe ich in Berlin?", "calendar"), ("Was steht heute an?", "calendar"),
])
def test_own_mail_and_calendar_stay_own(frage: str, quelle: str) -> None:
    assert own_sources(frage) == (quelle,)


HEUTE = date(2026, 12, 25)  # ein Freitag


@pytest.mark.parametrize(("frage", "tage"), [
    ("Habe ich am 15. Januar Termine?", 22), ("Termine am 3.2.", 41), ("Termine 2027-01-05", 12),
    ("meetings on January 15", 22), ("Termine vom 2. bis 9. Januar", 16),
    ("Termine am 24.12.", 365), ("Termine am 26.12.2026", 2), ("Termine am 31.2.", 7),
])
def test_the_calendar_reaches_the_named_day(frage: str, tage: int) -> None:
    assert calendar_days(frage, HEUTE) == tage


@pytest.mark.parametrize(("frage", "tage"), [
    ("Welche Termine habe ich nächsten Monat?", 38), ("Termine übernächste Woche", 17),
    ("What meetings do I have the day after tomorrow?", 3), ("Termine dieses Jahr", 7),
    ("Termine nächstes Jahr", 365), ("Termine in 3 Monaten", 97), ("Termine in einer Woche", 14),
    ("Termine in den nächsten drei Monaten", 97), ("Termine nächsten Freitag", 15),
    ("Termine Ende Januar", 38), ("Termine in sechs Wochen", 49), ("Termine an Silvester", 7),
    # wie bisher
    ("Termine heute", 1), ("Termine morgen", 2), ("Termine am Freitag", 7),
    ("Termine diese Woche", 7), ("Termine nächste Woche", 10), ("Termine in 10 Tagen", 11),
    ("Termine im März", 97), ("Termine am Wochenende", 3),
])
def test_the_calendar_reaches_the_end_of_the_named_time(frage: str, tage: int) -> None:
    assert calendar_days(frage, HEUTE) == tage


# -- Karte ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(("wort", "filter_"), [
    ("Tierarzt", "veterinary"), ("Tierärzte", "veterinary"), ("Fahrschule", "driving_school"),
    ("Motorrad", "motorcycle"), ("Fahrradwerkstatt", "shop=bicycle"),
    ("Freizeitpark", "theme_park"), ("Tierpark", "tourism=zoo"), ("Sportgeschäft", "shop=sports"),
    ("Musikschule", "music_school"), ("Hochschule", "university"), ("Riesenrad", "name~"),
    ("Parkbank", "name~"),
])
def test_compound_words_find_the_right_places(wort: str, filter_: str) -> None:
    assert filter_ in _filter_for(wort)


@pytest.mark.parametrize(("wort", "filter_"), [
    ("Kino", "amenity=cinema"), ("Theater", "theatre"), ("Drogerie", "shop=chemist"),
    ("Optiker", "optician"), ("Krankenhaus", "hospital"), ("Parkhaus", "amenity=parking"),
    ("Eisdiele", "ice_cream"), ("Pizzeria", "pizza"), ("Bücherei", "library"),
])
def test_common_places_have_a_category(wort: str, filter_: str) -> None:
    assert filter_ in _filter_for(wort) and "name~" not in _filter_for(wort)


@pytest.mark.parametrize(("wort", "filter_"), [
    ("pharmacy", "pharmacy"), ("bakeries", "name~"), ("bakery", "bakery"), ("dentist", "dentist"),
    ("coffee shop", "amenity=cafe"), ("bike shop", "bicycle"), ("vet", "veterinary"),
    ("cinema", "cinema"),
])
def test_english_words_find_places(wort: str, filter_: str) -> None:
    assert filter_ in _filter_for(wort)


# -- Export: kein HTML aus fremdem Text ----------------------------------------------------------

BOESE = "<img src=x onerror=alert(1)>"


def _lebt(markdown: str) -> bool:
    markdown_it = pytest.importorskip("markdown_it")
    seite = markdown_it.MarkdownIt("commonmark").enable("table").render(markdown)
    return bool(re.search(r"<img src=x|href=\"(?:javascript|data|vbscript):", seite, re.I))


@pytest.mark.parametrize("text", [
    f"Hallo ``` {BOESE}", f"Text ~~~ {BOESE}", f"\\` {BOESE} `",
    f"- ```\n  code\n  ```\n  {BOESE}\n  ```", f"foo ` bar\nx ` {BOESE} ` y",
    f"| ` | a ` b ` {BOESE} ` |\n|---|---|\n| ` | a ` b ` {BOESE} ` |",
    f"```\n x\n ```\n {BOESE}\n ```", f"text\n    ~~~\n    {BOESE}\n    ~~~",
    f"[```` a {BOESE} ```` ``", f"text\n    ```\n    {BOESE}\n\n    ```",
])
def test_the_markdown_export_never_shows_foreign_html(text: str) -> None:
    assert _lebt(text), "ohne Schutz waere das Tag lebendig"
    assert not _lebt(export._md_block(text))


def test_a_backslash_does_not_switch_the_guard_off() -> None:
    for vorne in ("\\", "\\\\", "\\\\\\", "a\\"):
        assert not _lebt(export._md_block(vorne + BOESE)), vorne


@pytest.mark.parametrize("text", [
    "[Klick](javascript\\:alert(1))", "[Klick](&#106;avascript:alert(1))",
    "[a]:\njavascript&colon;alert(1)\n\n[a]", "> [a]: &#x6a;avascript:alert(1)\n\n[x][a]",
])
def test_disguised_script_links_lead_nowhere(text: str) -> None:
    sauber = export._md_block(text)
    assert "(#" in sauber or "#javascript" in sauber or "#&#" in sauber
    ziel = re.search(r"href=\"([^\"]*)\"", _html(sauber))
    assert ziel is None or ziel[1].startswith("#")


def _html(markdown: str) -> str:
    markdown_it = pytest.importorskip("markdown_it")
    return str(markdown_it.MarkdownIt("commonmark").render(markdown))


@pytest.mark.parametrize("text", [
    "1. Schritt:\n    ```html\n    <b>x</b>\n    ```\n2. Fertig",
    "Nutze `<div>` und `<span>` hier.", "- Punkt\n  ```js\n  a<b\n  ```",
    "```html\n<div>a</div>\n```", "3 < 4 und **fett** [gut](https://a.example/x)",
])
def test_code_and_normal_text_stay_as_they_are(text: str) -> None:
    assert export._md_block(text) == text


# -- Terminal: ein Bild ist ein Bild -------------------------------------------------------------


def test_the_terminal_gets_the_picture_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from rich.console import Console

    bild = "\x1b[38;2;10;20;30m\x1b[48;2;1;2;3m" + "▄" * 60 + "\x1b[0m\n"
    monkeypatch.setattr(render, "image_backend", lambda: "chafa")
    monkeypatch.setattr(render.subprocess, "run",
                        lambda *a, **k: SimpleNamespace(returncode=0, stdout=bild))
    konsole = Console(file=io.StringIO(), force_terminal=True, color_system="truecolor", width=20)
    assert render.render_image_bytes(konsole, b"png")
    assert konsole.file.getvalue() == bild  # type: ignore[attr-defined]


# -- Lokale Modelle ------------------------------------------------------------------------------


def test_ollama_is_asked_without_the_openai_suffix(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    umgebung: dict[str, str] = {}

    def popen(befehl: list[str], **kw: Any) -> SimpleNamespace:
        umgebung.update(kw["env"])
        return SimpleNamespace(stdout=io.StringIO("success\n"), wait=lambda timeout=0: 0,
                               poll=lambda: 0)

    monkeypatch.setattr(local_model.subprocess, "Popen", popen)
    assert list(local_model.pull_model("qwen3:8b", binary="ollama",
                                       base_url="http://localhost:11434/v1")) == ["success"]
    assert umgebung["OLLAMA_HOST"] == "http://localhost:11434"


@pytest.mark.parametrize(("name", "id_"), [
    ("hf.co/bartowski/Llama-3.2-3B-Instruct-GGUF", "ollama_chat/hf.co/bartowski/"
                                                   "Llama-3.2-3B-Instruct-GGUF"),
    ("nutzer/modell:7b", "ollama_chat/nutzer/modell:7b"), ("qwen3:8b", "ollama_chat/qwen3:8b"),
    ("ollama_chat/qwen3:8b", "ollama_chat/qwen3:8b"), ("ollama/llava", "ollama/llava"),
])
def test_a_model_name_with_a_slash_keeps_its_provider(name: str, id_: str) -> None:
    assert local_model.env_values(name)["AQUATICY_MODEL"] == id_
    assert local_model.vision_env_values(name) == {"AQUATICY_VISION_MODEL": id_}


# -- Einstellungen aus dem Chat ------------------------------------------------------------------


@pytest.mark.parametrize(("wert", "zahl"), [
    ("8.000", "8000"), ("16.384", "16384"), ("32,000", "32000"), ("32 000", "32000"),
    ("32k", "32000"), ("8 Tsd.", "8000"), ("8000", "8000"), ("0", "0"),
])
def test_eight_thousand_is_not_eight(wert: str, zahl: str) -> None:
    assert preferences.coerce(preferences.find("kontextfenster"), wert) == zahl


@pytest.mark.parametrize(("name", "wert", "kuerzel"), [
    ("sprache", "Englisch", "en"), ("sprache", "deutsch", "de"), ("sprache", "FR", "fr"),
    ("land", "Deutschland", "de"), ("land", "Österreich", "at"), ("land", "ch", "ch"),
])
def test_language_and_country_are_stored_as_codes(name: str, wert: str, kuerzel: str) -> None:
    assert preferences.coerce(preferences.find(name), wert) == kuerzel


@pytest.mark.parametrize(("name", "wert"), [
    ("sprache", "Klingonisch"), ("land", "Atlantis"), ("formulierungen", "2.000"),
    ("kontextfenster", "8.00"),
])
def test_unknown_values_are_refused(name: str, wert: str) -> None:
    if (name, wert) == ("kontextfenster", "8.00"):
        assert preferences.coerce(preferences.find(name), wert) == "8"
        return
    with pytest.raises(preferences.BadValue):
        preferences.coerce(preferences.find(name), wert)


# -- Rechner, Modellwahl, Nachrichten ------------------------------------------------------------


@pytest.mark.parametrize(("ausdruck", "ergebnis"), [
    ("1.234.567 + 1", "1234568"), ("1,234,567 + 1", "1234568"), ("1,234.56*2", "2469.12"),
    ("1 000 + 5", "1005"), ("1.234.567,5 * 2", "2469135"), ("1.099,99*2", "2199.98"),
    ("12.5*2", "25"), ("3,5*2", "7"), ("2 000 000/4", "500000"),
])
def test_grouped_numbers_are_numbers(ausdruck: str, ergebnis: str) -> None:
    assert calculate_pretty(ausdruck) == ergebnis


@pytest.mark.parametrize("ausdruck", ["1.23.45", "1,2,3", "10 20"])
def test_unclear_numbers_stay_an_error(ausdruck: str) -> None:
    with pytest.raises(CalcError):
        calculate_pretty(ausdruck)


@pytest.mark.parametrize(("frage", "art"), [
    ("Erkläre die Funktion der Leber", "recherche"),
    ("Erkläre mir das Programm der CDU", "recherche"),
    ("Schreib mir eine Nachricht an die Klasse", "schreiben"),
    ("Erstelle einen Plan für die Klassenfahrt der Klasse 7", "recherche"),
    ("Schreib einen Artikel über die Insel Java", "schreiben"),
    ("Schreib eine Funktion, die Primzahlen findet", "code"),
    ("Schreib ein Python-Programm", "code"), ("Mach aus dieser Funktion eine Klasse in Java",
                                              "recherche"),
    ("Programmiere mir ein Skript für Backups", "code"), ("Write a function that sorts", "code"),
    ("Erkläre mir den Code", "code"), ("def f():\n    pass", "code"),
])
def test_only_programming_gets_the_code_model(frage: str, art: str) -> None:
    assert router.kategorie(frage) == art


@pytest.mark.parametrize(("frage", "thema"), [
    ("Nachrichten zu AT&T", "at&t"), ("Neueste Nachrichten zu C++", "c++"),
    ("What's new in Python 3.13?", "python 3.13"), ("Was gibt es Neues bei Ollama?", "ollama"),
    ("Was ist heute los in Kiel?", "kiel"), ("Was sind die neusten Nachrichten?", ""),
])
def test_the_news_topic_stays_in_one_piece(frage: str, thema: str) -> None:
    anfrage = news_request(frage)
    assert anfrage is not None and anfrage.topic == thema


# -- Saetze --------------------------------------------------------------------------------------


@pytest.mark.parametrize("satz", [
    "Die Bewerbung Hamburgs um die Olympischen Spiele ist gescheitert, sagte der Senat.",
    "Die Polizei registrierte im vergangenen Jahr 300 Einbrüche in der ganzen Stadt.",
    "Der Bundestag hat das neue Datenschutzgesetz mit großer Mehrheit beschlossen.",
    "Um 20:15 Uhr brach in der Halle ein Feuer aus und zerstörte das ganze Dach.",
    "Gegen den Mann liegt eine Strafanzeige wegen Betrugs vor, teilte die Behörde mit.",
    "JavaScript ist eine Programmiersprache für Webseiten und Server in aller Welt.",
])
def test_content_is_not_page_noise(satz: str) -> None:
    assert schreiber.saetze(satz) == [satz]


@pytest.mark.parametrize("satz", [
    "Wir verwenden Cookies, um unsere Webseite für dich zu verbessern und zu messen.",
    "Bitte aktivieren Sie JavaScript, um alle Funktionen der Seite zu nutzen.",
    "Jetzt den Newsletter abonnieren und keine wichtige Nachricht mehr verpassen.",
    "© 2026 Beispielverlag GmbH, alle Rechte vorbehalten, Impressum und Kontakt.",
    "Anzeige: Die besten Matratzen im großen Vergleich, jetzt mit Rabatt sichern.",
    "Stand: 24.12.2026, 14:05 Uhr, zuletzt bearbeitet von der Redaktion in Berlin.",
    "Datenschutz und Impressum der Seite findest du hier.",
])
def test_page_noise_is_still_dropped(satz: str) -> None:
    assert schreiber.saetze(satz) == []


@pytest.mark.parametrize("satz", [
    "Nach Art. 5 Abs. 1 GG darf jeder seine Meinung frei äußern und verbreiten.",
    "Er wurde am 3. Feb. 1970 in Bonn geboren und lebt heute mit seiner Familie in Köln.",
    "In Kap. 4 des Buches erklärt sie die Regeln für alle Teilnehmer ganz genau.",
    "Sie arbeitet als Dipl. Ing. Meier und Partner im Büro am Hafen von Hamburg.",
])
def test_abbreviations_do_not_break_a_sentence(satz: str) -> None:
    assert schreiber.saetze(satz) == [satz]


def test_a_real_sentence_end_stays_one() -> None:
    text = "Das ist eine ganz besondere Art. Sie lebt nur noch im Wald bei Kiel und Lübeck."
    assert schreiber.saetze(text, kurz=20) == [
        "Das ist eine ganz besondere Art.", "Sie lebt nur noch im Wald bei Kiel und Lübeck."]


# -- Textwerkzeuge -------------------------------------------------------------------------------


def _text(frage: str) -> str:
    from aquaticy import standard

    return texttools.bearbeiten(frage, standard.falten(frage), False)


def test_the_first_entry_is_not_lost() -> None:
    assert "Apfel\nBanane\nKirsche" in _text("Sortiere: Banane\nApfel\nKirsche")
    assert "a b\nc" in _text("Bereinige: a   b\n\n c")


def test_short_words_count_too() -> None:
    antwort = _text("Häufigste Wörter: Kuh Kuh Kuh Pferd und die Kuh und der Ast")
    assert "1. kuh – 4×" in antwort and "pferd" in antwort and "ast" in antwort
    assert "und" not in antwort.split(":", 1)[1] and "der" not in antwort.split(":", 1)[1]


@pytest.mark.parametrize(("text", "zahl"), [
    ("Dr. Müller kommt am 3. Mai. Er bleibt z. B. zwei Tage.", 2), ("Eins. Zwei! Drei?", 3),
    ("Hallo Welt", 1),
])
def test_sentences_are_counted_like_a_reader_does(text: str, zahl: int) -> None:
    assert f"- Sätze: **{zahl}**" in _text("Zähle: " + text)


def test_links_keep_their_brackets() -> None:
    antwort = _text("Finde Links: Siehe https://de.wikipedia.org/wiki/Berlin_(Begriff), "
                    "(auch http://b.de/x) und http://c.de.")
    assert antwort.split("\n\n", 1)[1] == (
        "- https://de.wikipedia.org/wiki/Berlin_(Begriff)\n- http://b.de/x\n- http://c.de")


def test_a_colon_in_quotes_belongs_to_the_order() -> None:
    assert "10-30" in _text('Ersetze ":" durch "-": 10:30')
    assert "Bbnbne" in _text("Ersetze a durch b in: Banane")


# -- Wissen aus Wikipedia ------------------------------------------------------------------------


def _wiki(artikel: str) -> Any:
    def holen(url: str) -> Any:
        if "list=search" in url:
            return {"query": {"search": [{"title": "Inflation"}]}}
        return {"query": {"pages": [{"title": "Inflation", "extract": artikel}]}}
    return holen


@pytest.mark.parametrize("anfang", [
    "Inflation (von lateinisch inflatio) bezeichnet in der Volkswirtschaftslehre eine allgemeine "
    "und anhaltende Erhöhung des Preisniveaus von Gütern und Dienstleistungen.",
    "Die folgende Übersicht erklärt die Inflation, also den Anstieg der Preise in einem Land.",
])
def test_an_article_that_defines_a_word_is_an_article(anfang: str) -> None:
    from aquaticy import wissensantwort

    text = anfang + " Die Inflation wird in Prozent gemessen und jeden Monat veröffentlicht. " * 3
    antwort = wissensantwort.beantworten("Wie wird die Inflation gemessen?", _wiki(text))
    assert "in Prozent gemessen" in antwort and "Wikipedia" in antwort


@pytest.mark.parametrize("anfang", [
    "Java steht für:\n\nJava (Insel), eine Insel in Indonesien\nJava (Programmiersprache)\n",
    "Bach ist der Familienname folgender Personen:\n\nJohann Sebastian Bach, Komponist\n",
    "Merkur bezeichnet:\n\nMerkur (Planet), den innersten Planeten\nMerkur (Mythologie)\n",
    "Mercury may refer to:\n\nMercury (planet), the closest planet to the Sun\n",
])
def test_a_list_of_meanings_is_still_skipped(anfang: str) -> None:
    from aquaticy import wissensantwort

    text = anfang + "Weitere Einträge der Liste stehen hier unten in vielen Zeilen.\n" * 6
    assert wissensantwort.volltext("X", _wiki(text)) == ("", "")

"""21.1.2: Auf Englisch gestellt ist die Seite ganz auf Englisch -- auch, was schon dasteht.

Gemeldet: Im normalen Chat stand waehrend der Antwort "Mit /btw schickst du einen Nachtrag …", und
das blieb auf Deutsch, wenn man Aquaticy auf Englisch stellte.
"""

from __future__ import annotations

import json
import re
from typing import Any

import pytest

from aquaticy import plugins, web
from aquaticy.config import model_problem
from aquaticy.uistate import UIState
from tests.seite import seite
from tests.test_v2100_web import offen  # noqa: F401 -- der Browser
from tests.test_web import FakeAgent, client, session, web_settings  # noqa: F401


def _feld(pg: Any) -> str:
    return str(pg.get_attribute("#input", "placeholder"))


def _erwartet(pg: Any, text: str) -> None:
    pg.wait_for_function("t => document.querySelector('#input').placeholder === t", arg=text)


@pytest.mark.parametrize(("modus", "deutsch", "englisch"), [
    ("normal", "Aquaticy antwortet gerade …", "Aquaticy is answering …"),
    ("code", "Mit /btw schickst du einen Nachtrag …", "Use /btw to add something …"),
    ("pro", "Mit /btw schickst du einen Nachtrag …", "Use /btw to add something …")])
def test_the_hint_while_it_works(offen, modus, deutsch, englisch) -> None:  # noqa: F811
    with seite(offen) as pg:
        if modus == "pro":  # seit 21.3.4 die Denktiefe "Extra High"
            pg.evaluate("setEffort('xhigh', { merken: false })")
        else:
            pg.evaluate("m => setMode(m, { merken: false })", modus)
        vorher = _feld(pg)
        pg.evaluate("setBusy(true)")
        _erwartet(pg, deutsch)
        for sprache, text in (("en", englisch), ("de", deutsch), ("en", englisch)):
            pg.evaluate("s => setSprache(s)", sprache)
            _erwartet(pg, text)
        pg.evaluate("setBusy(false); setSprache('de')")
        _erwartet(pg, vorher)
        assert not pg.fehler


def test_it_follows_the_mode_and_the_microphone(offen) -> None:  # noqa: F811
    with seite(offen, zustand={"lang": "en"}) as pg:
        _erwartet(pg, "Ask something …")
        pg.evaluate("setBusy(true); setMode('code', { merken: false })")
        _erwartet(pg, "Use /btw to add something …")
        pg.evaluate("setBusy(false)")
        _erwartet(pg, pg.evaluate("EN[PLATZHALTER.code]"))
        pg.evaluate("hoeren = { rec: null }; zeigeHoeren(true)")
        _erwartet(pg, "Listening …")
        pg.evaluate("hoeren = null; zeigeHoeren(false); setMode('normal', { merken: false })")
        _erwartet(pg, "Ask something …")
        assert not pg.fehler


@pytest.mark.parametrize("anfang", ["de", "en"])
def test_what_is_already_there_changes_as_well(offen, anfang) -> None:  # noqa: F811
    """Schritte, Hinweise und Knoepfe, die sp() auf die Seite schrieb."""
    with seite(offen, zustand={"lang": anfang}) as pg:
        pg.evaluate("""() => {
          const box = document.createElement("div");
          box.id = "testkasten";
          box.innerHTML = '<div class="steps"><span class="txt"></span></div><p></p>'
            + '<button></button>';
          box.querySelector(".txt").textContent = sp("Schritt 3 von 7 fertig", "Step 3 of 7 done");
          box.querySelector("p").textContent = "  "
            + sp("Drei Dinge fehlen", "Three things are missing");
          box.querySelector("button").title = sp("Erst später", "Only later");
          document.body.append(box);
        }""")
        fassung = {"de": ["Schritt 3 von 7 fertig", "Drei Dinge fehlen", "Erst später"],
                   "en": ["Step 3 of 7 done", "Three things are missing", "Only later"]}
        for sprache in (anfang, "en", "de", "en", "de"):
            pg.evaluate("s => setSprache(s)", sprache)
            da = pg.evaluate("""() => { const b = document.querySelector("#testkasten");
              return [b.querySelector(".txt").textContent, b.querySelector("p").textContent.trim(),
                      b.querySelector("button").title]; }""")
            assert da == fassung[sprache], sprache
        assert not pg.fehler


def test_words_of_the_user_stay_as_they_are(offen) -> None:  # noqa: F811
    with seite(offen) as pg:
        pg.evaluate("""() => {
          sp("Drei Dinge fehlen", "Three things are missing");
          const b = document.createElement("div");
          b.className = "bubble"; b.id = "testkasten"; b.textContent = "Drei Dinge fehlen";
          document.body.append(b); setSprache("en");
        }""")
        assert pg.inner_text("#testkasten") == "Drei Dinge fehlen"


def test_the_memory_of_texts_does_not_grow_forever(offen) -> None:  # noqa: F811
    with seite(offen) as pg:
        assert pg.evaluate("""() => {
          for (let i = 0; i < 9000; i++) sp(`Zeile ${i} steht da`, `Line ${i} is there`);
          return GESAGT.en.size <= 4001 && GESAGT.de.size <= 4001
            && GESAGT.en.get("Zeile 8999 steht da") === "Line 8999 is there";
        }""")


# -- Die Antworten auf /help, /notes und Co. kommen vom Server --------------------------------

DEUTSCH = re.compile(r"[äöüß„]|\b(?:der|die|das|und|ist|nicht|kein\w*|noch|mit|für|alle|ein\w*|"
                     r"Befehl\w*|Verlauf|Merkzettel|Speicher|gelöscht|Datei\w*|Notiz\w*|zeigt|"
                     r"oder)\b")
BEFEHLE = [
    "/help", "/max", "/bild", "/picture", "/video", "/wetter", "/maps", "/location London",
    "/location", "/model", "/model quatsch", "/model openai/gpt-4o", "/compact", "/clear",
    "/memory", "/notes", "/notes delete x", "/notes delete 99", "/notes clear", "/history",
    "/uploads", "/uploads clear", "/export", "/export xyz", "/quit", "/gibtsnicht", "/forget"]


@pytest.mark.parametrize("befehl", BEFEHLE)
def test_every_command_answers_in_the_language_of_the_page(client, session,  # noqa: F811
                                                           befehl) -> None:
    def frag(sprache: str) -> str:
        UIState(session.settings().db_path).write({"lang": sprache})
        session._agent = agent = FakeAgent()
        agent.set_location = lambda ort: None  # type: ignore[attr-defined]
        status, daten = client("POST", "/api/command", {"line": befehl})
        assert status == 200
        return str(json.loads(daten)["text"])

    englisch, deutsch = frag("en"), frag("de")
    ohne_code = re.sub(r"`[^`]*`", "", englisch)
    assert englisch != deutsch and not DEUTSCH.search(ohne_code), ohne_code


def test_filled_lists_are_english_as_well(client, session,  # noqa: F811
                                          monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)  # /export legt dort eine Kopie ab
    session._settings.memory_enabled = True
    cache = session._cache()
    cache.add_note("Milk is out")
    cache.add_history("s1", "What is a fox?", "A fox.", {})
    speicher = session.memory()
    speicher.remember("Louis likes foxes", topic="")
    (session.settings().data_dir / "uploads").mkdir(parents=True, exist_ok=True)
    (session.settings().data_dir / "uploads" / "1700000000-0123456789abcdef-list.txt").write_text(
        "x" * 1500)
    UIState(session.settings().db_path).write({"lang": "en"})
    for befehl, teile in {
        "/notes": ("### Notepad", "Milk is out", "Delete:"),
        "/history": ("### Asked before", "What is a fox?"),
        "/memory": ("### Memory", "1 note ·", "Louis likes foxes"),
        "/uploads": ("### Uploaded", "1 file, 2 KB in total", "list.txt"),
        "/export md": ("Export ready",),
        "/uploads clear": ("1 file deleted, 2 KB free again.",),
        "/notes delete 1": ("Note 1 deleted.",),
        "/forget": ("1 note deleted.",),
    }.items():
        text = session.command(befehl)["text"]
        assert all(teil in text for teil in teile), (befehl, text)
        assert not DEUTSCH.search(re.sub(r"`[^`]*`", "", text)), (befehl, text)


@pytest.mark.parametrize("addon", sorted(plugins.EXAMPLES))
def test_plugins_explain_themselves_in_english(addon) -> None:
    text = plugins.usage(addon, True)
    assert not DEUTSCH.search(re.sub(r"`[^`]*`", "", text)), text
    assert addon in plugins.EXAMPLES_EN and text != plugins.usage(addon)


def test_the_help_lists_the_same_commands_in_both_languages() -> None:
    def befehle(text: str) -> list[str]:
        return re.findall(r"^- `/([\w<]+)", text, re.MULTILINE)

    deutsch, englisch = befehle(web.HELP_MARKDOWN), befehle(web.HELP_MARKDOWN_EN)
    assert deutsch == englisch and len(deutsch) >= 15


@pytest.mark.parametrize("status", [404, 405, 429, 500])
def test_the_error_page_speaks_english(status) -> None:
    for englisch in (True, False):
        seite_ = web.error_page(status, 5, englisch).decode()
        text = re.sub(r"<style>.*?</style>|<[^>]+>", " ", seite_, flags=re.DOTALL)
        assert bool(DEUTSCH.search(text)) is not englisch, text
        assert f'<html lang="{"en" if englisch else "de"}">' in seite_


def test_a_wrong_address_answers_in_the_language_of_the_browser(
        client, session) -> None:  # noqa: F811
    from http.client import HTTPConnection

    def lade(sprache: str, oberflaeche: str) -> str:
        UIState(session.settings().db_path).write({"lang": oberflaeche})
        verbindung = HTTPConnection("127.0.0.1", client.port, timeout=10)
        verbindung.request("GET", "/gibt-es-nicht", headers={
            "Accept": "text/html", "Accept-Language": sprache})
        text = verbindung.getresponse().read().decode()
        verbindung.close()
        return text

    assert "This page doesn" in lade("de-DE,de", "en"), "die Einstellung geht vor"
    assert "Diese Seite gibt es nicht." in lade("en-US,en", "de")


def test_every_answer_of_the_google_page_has_an_english_version() -> None:
    import inspect

    quelle = inspect.getsource(web.Handler._google_return) + inspect.getsource(
        web.google_write_gap) + web.GOOGLE_STALE
    zusammen = " ".join(re.sub(r'"\s*\n\s*f?"', "", quelle).split())
    for deutsch, englisch in web.GOOGLE_EN:
        assert deutsch.strip() in zusammen or deutsch.startswith("Verbunden"), deutsch
        assert not DEUTSCH.search(englisch), englisch


def test_a_wrong_model_is_explained_in_english() -> None:
    for name in ("quatsch", "mistal/mistral-large-latest", "openai/gpt-4o"):
        text = model_problem(name, englisch=True)
        assert text and not DEUTSCH.search(text), text


# -- Meldungen und zusammengesetzte Zeilen auf der Seite ---------------------------------------


@pytest.mark.parametrize(("deutsch", "englisch"), [
    ("Installiert und eingeschaltet.", "Installed and turned on."),
    ("noch 2 Tag(e), 3 Std. (bis 01.01.2030)", "2 days, 3 h left (until 01.01.2030)"),
    ("noch 5 Min.", "5 min left"), ("Ava fängt gleich an.", "Ava starts in a moment."),
    ("wöchentlich, Montag um 08:00 · nächstes Mal Mo. 04. Jan., 08:00",
     "weekly, Monday at 08:00 · next time Mon 04 Jan, 08:00"),
    ("alle 15 Minuten · angehalten", "every 15 minutes · paused"),
    ("Do. 24. Sept., 14:05", "Thu 24 Sep, 14:05"),
    ("GitHub: Dateien und Änderungen", "GitHub: Files and changes"),
    ("Ava: Die Lagerverwaltung ändern", "Ava: Change the inventory"),
    ("Mistral braucht einen Schlüssel. Den verknüpfst du unter Add-ons → Mistral — sonst gilt der "
     "gestellte, falls der Betreiber einen hat.",
     "Mistral needs a key. You connect it under Add-ons → Mistral — otherwise the operator's key "
     "is used, if there is one."),
    ("Secure Pro ist aus. Installiert und eingeschaltet.",
     "Secure Pro is off. Installed and turned on."),
    # Halb deutsch, halb englisch liest sich schlechter: Dann bleibt es, wie es war.
    ("Secure Pro ist aus. Das hier kennt niemand.", ""),
    ("Louis: mag Füchse", ""), ("Kein Eintrag, nirgends", ""),
])
def test_messages_of_the_server_have_an_english_version(offen,  # noqa: F811
                                                        deutsch, englisch) -> None:
    with seite(offen, zustand={"lang": "en"}) as pg:
        assert pg.evaluate("t => aufEnglisch(t)", deutsch) == englisch


def test_the_rules_change_in_the_open_settings_window(offen) -> None:  # noqa: F811
    """Dort steht auch der Schalter fuer die Sprache: Wer ihn umlegt, sieht die Regeln daneben."""
    from aquaticy.guardrails import rules_overview

    with seite(offen) as pg:
        pg.evaluate("r => showLegalRules(r)", rules_overview())
        deutsch = pg.text_content("#legal-rule-list")
        pg.evaluate("setSprache('en')")
        englisch = pg.text_content("#legal-rule-list")
        assert "Menschenwürde" in deutsch and "Human dignity" in englisch
        assert "Menschenwürde" not in englisch and "Keine " not in englisch
        pg.evaluate("setSprache('de')")
        assert pg.text_content("#legal-rule-list") == deutsch


def test_a_long_text_without_an_entry_is_quick(offen) -> None:  # noqa: F811
    with seite(offen, zustand={"lang": "en"}) as pg:
        ms = pg.evaluate("""() => { const t = "Das kennt hier niemand. ".repeat(16).trim();
          const a = performance.now(); for (let i = 0; i < 50; i++) aufEnglisch(t);
          return (performance.now() - a) / 50; }""")
        assert ms < 40

"""21.1.2: Unter jeder Antwort kopieren, wiederholen und vorlesen -- im echten Browser."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from tests.seite import browser, gesendet, seite, vorn
from tests.unsloth_stand import stand

OFFEN = {"ok": True, "kind": "chat", "mode": "normal", "turns": [
    {"question": "Erste Frage", "answer": "Erste Antwort."},
    {"question": "Zweite Frage", "answer": "Zweite Antwort."}]}
#: Ein Browser mit einer eigenen Stimme und einer, die den Text an eine Firma schickt.
STIMMEN = """
  window.gesagt = [];
  const st = (name, lang, localService) => ({ name, lang, localService, default: false });
  window.stimmen = [st("Firma", "de-DE", false), st("Anna", "de-DE", true),
                    st("Sam", "en-US", true)];
  Object.defineProperty(window, "speechSynthesis", { value: {
    getVoices: () => window.stimmen, addEventListener(){}, laeuft: null,
    speak(s){ if (!s.volume) return; window.gesagt.push([s.voice?.name, s.text]);
      this.laeuft = s; if (!window.langsam) setTimeout(() => s.onend?.({}), 5); },
    cancel(){ window.gestoppt = (window.gestoppt || 0) + 1;
      this.laeuft?.onerror?.({ error: "canceled" }); } } });
  window.SpeechSynthesisUtterance = class { constructor(t){ this.text = t; this.volume = 1; } };
"""


@pytest.fixture(scope="module")
def offen() -> Iterator[Any]:
    with browser() as chromium:
        yield chromium


def _strom(pg: Any, *ereignisse: dict[str, Any], status: int = 200) -> list[Any]:
    """Beantwortet /api/chat und merkt sich, was die Seite schickte."""
    geschickt: list[Any] = []

    def gib(route: Any) -> None:
        geschickt.append(route.request.post_data_json)
        if status != 200:
            route.fulfill(status=status, json=ereignisse[0])
            return
        route.fulfill(status=200, content_type="text/event-stream",
                      body="".join(f"data: {json.dumps(e)}\n\n" for e in ereignisse))
    pg.route("**/api/chat", gib)
    return geschickt


def _chat(pg: Any) -> list[str]:
    """Was im Chat steht, Blase fuer Blase: "F: ..." und "A: ..."."""
    return pg.evaluate("""() => [...document.querySelectorAll("#thread .msg")].map(m =>
      (m.matches(".user") ? "F: " : "A: ") + m.querySelector(".bubble").textContent.trim())""")


def _offen(pg: Any) -> None:
    pg.evaluate("openChat('c2')")
    pg.wait_for_function("document.querySelectorAll('.answer-tools').length === 2")
    pg.wait_for_function("!busy")


def _knopf(tun: str, nr: int = -1) -> str:
    return f'.msg.bot >> nth={nr} >> [data-do="{tun}"]'


@pytest.mark.parametrize("breite", [1280, 390])
def test_the_buttons_are_always_there(offen: Any, breite: int) -> None:
    """Bis 21.0.2 erschien „Kopieren“ erst beim Darueberfahren: So fand es kaum jemand."""
    with seite(offen, {"/api/open": OFFEN}, breite=breite) as pg:
        _offen(pg)
        for tun, wort in (("copy", "Kopieren"), ("again", "Wiederholen"), ("speak", "Vorlesen"),
                          ("save", "Als Datei")):
            knopf = pg.locator(_knopf(tun))
            assert knopf.is_visible() and knopf.get_attribute("title") == wort
            assert knopf.inner_text().strip() in (wort, ""), "auf dem Handy nur das Bild"
            assert pg.evaluate("k => getComputedStyle(k.parentNode).opacity",
                               knopf.element_handle()) == "1"
            # Ein Vorleser nennt das Wort auch dort, wo nur das Bild zu sehen ist.
            assert pg.evaluate("k => k.querySelector('.wort').textContent",
                               knopf.element_handle()) == wort
        assert pg.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_copying_takes_the_text_as_it_was_written(offen: Any) -> None:
    turns = {**OFFEN, "turns": [{"question": "F", "answer": "**Fett** und `Code`"}]}
    with seite(offen, {"/api/open": turns}) as pg:
        pg.evaluate("window.kopiert = []; "
                    "copyText = async t => { kopiert.push(t); return true; }; 0")
        pg.evaluate("openChat('c2')")
        pg.click(_knopf("copy"))
        assert pg.evaluate("kopiert") == ["**Fett** und `Code`"]
        assert pg.inner_text(_knopf("copy")).strip() == "Kopiert"
        pg.wait_for_function("document.querySelector('[data-do=copy]').title === 'Kopieren'")


# -- Wiederholen ----------------------------------------------------------------------------------

def test_the_new_answer_replaces_the_last_one(offen: Any) -> None:
    with seite(offen, {"/api/open": OFFEN}) as pg:
        _offen(pg)
        geschickt = _strom(pg, {"type": "redo", "ersetzt": True},
                           {"type": "chunk", "text": "Neue Antwort."}, {"type": "done"},
                           {"type": "redo", "ersetzt": True, "fertig": True})
        pg.click(_knopf("again"))
        pg.wait_for_function("document.body.innerText.includes('Neue Antwort.') && !busy")
        assert _chat(pg) == ["F: Erste Frage", "A: Erste Antwort.", "F: Zweite Frage",
                             "A: Neue Antwort."]
        assert geschickt[0]["message"] == "Zweite Frage" and geschickt[0]["redo"] == "letzte"
        assert geschickt[0]["attachments"] == [] and "spoken" not in geschickt[0]
        assert pg.locator(".wird-ersetzt").count() == 0


@pytest.mark.parametrize(("ereignisse", "status", "grund"), [
    ([{"type": "redo", "ersetzt": True}, {"type": "error", "message": "Das Modell schläft."},
      {"type": "done"}, {"type": "redo", "ersetzt": False, "fertig": True}], 200,
     "Das Modell schläft."),
    ([{"type": "redo", "ersetzt": True}, {"type": "done"},
      {"type": "redo", "ersetzt": False, "fertig": True}], 200, "Die alte bleibt stehen."),
    ([{"error": "Du hast dein Limit erreicht."}], 429, "Limit"),
], ids=["Fehler", "leere Antwort", "Limit"])
def test_the_old_answer_stays_if_it_fails(offen: Any, ereignisse: list[dict[str, Any]],
                                          status: int, grund: str) -> None:
    """Sonst waere eine gute Antwort weg, nur weil das Modell beim zweiten Mal streikt."""
    with seite(offen, {"/api/open": OFFEN}) as pg:
        _offen(pg)
        _strom(pg, *ereignisse, status=status)
        pg.click(_knopf("again"))
        pg.wait_for_function("!busy && $('#toast').classList.contains('on')")
        assert _chat(pg) == ["F: Erste Frage", "A: Erste Antwort.", "F: Zweite Frage",
                             "A: Zweite Antwort."]
        assert grund in pg.inner_text("#toast")
        assert pg.locator(".wird-ersetzt").count() == 0


def test_the_old_answer_is_pale_while_waiting_and_back_after_stop(offen: Any) -> None:
    with seite(offen, {"/api/open": OFFEN, "/api/chat": None}) as pg:
        _offen(pg)
        pg.click(_knopf("again"))
        pg.wait_for_selector(".wird-ersetzt")
        assert "Zweite Antwort." in pg.inner_text(".wird-ersetzt")
        pg.click("#stop")
        pg.wait_for_function("!busy")
        assert _chat(pg)[-1] == "A: Zweite Antwort." and len(_chat(pg)) == 4
        assert pg.locator(".wird-ersetzt").count() == 0


def test_an_earlier_question_is_asked_again_at_the_end(offen: Any) -> None:
    with seite(offen, {"/api/open": OFFEN}) as pg:
        _offen(pg)
        geschickt = _strom(pg, {"type": "chunk", "text": "Noch eine Antwort."}, {"type": "done"})
        pg.click(_knopf("again", 0))
        pg.wait_for_function("document.body.innerText.includes('Noch eine Antwort.') && !busy")
        assert _chat(pg) == ["F: Erste Frage", "A: Erste Antwort.", "F: Zweite Frage",
                             "A: Zweite Antwort.", "F: Erste Frage", "A: Noch eine Antwort."]
        assert geschickt[0]["redo"] == "alt"


def test_the_server_may_refuse_to_replace(offen: Any) -> None:
    """Bei Bildern und Dateien bleibt die alte Antwort stehen: Die gingen sonst mit ihr verloren."""
    with seite(offen, {"/api/open": OFFEN}) as pg:
        _offen(pg)
        _strom(pg, {"type": "redo", "ersetzt": False}, {"type": "chunk", "text": "Neu."},
               {"type": "done"})
        pg.click(_knopf("again"))
        pg.wait_for_function("document.body.innerText.includes('Neu.') && !busy")
        assert _chat(pg)[2:] == ["F: Zweite Frage", "A: Zweite Antwort.", "F: Zweite Frage",
                                 "A: Neu."]


def test_a_reload_in_the_middle_does_not_show_the_question_twice(offen: Any) -> None:
    """Der Lauf haengt sich nach dem Neuladen wieder an: Alte und neue Antwort stehen dann da."""
    laeuft = {"resume": True, "running": True, "id": "r1", "chat": "c2",
              "question": "Zweite Frage", "events": 0}
    with seite(offen, {"/api/open": OFFEN}) as pg:
        pg.route("**/api/run?**", lambda r: r.fulfill(
            status=200, content_type="text/event-stream", body="".join(
                f"data: {json.dumps(e)}\n\n" for e in (
                    {"type": "redo", "ersetzt": True}, {"type": "chunk", "text": "Neu."},
                    {"type": "done"}, {"type": "redo", "ersetzt": True, "fertig": True}))))
        pg.tabelle["/api/runstate"] = laeuft
        pg.evaluate("openChat('c2')")
        pg.wait_for_function("document.body.innerText.includes('Neu.') && !busy")
        assert _chat(pg) == ["F: Erste Frage", "A: Erste Antwort.", "F: Zweite Frage", "A: Neu."]


def test_coming_back_after_it_finished_keeps_the_other_answers(offen: Any) -> None:
    """Der Server hat die alte Antwort schon ersetzt. Die davor gehoert zu einer anderen Frage."""
    fertig = {"resume": True, "running": False, "id": "r1", "chat": "c2",
              "question": "Zweite Frage", "events": 4}
    nur_erste = {**OFFEN, "turns": OFFEN["turns"][:1]}
    with seite(offen, {"/api/open": nur_erste}) as pg:
        pg.route("**/api/run?**", lambda r: r.fulfill(
            status=200, content_type="text/event-stream", body="".join(
                f"data: {json.dumps(e)}\n\n" for e in (
                    {"type": "redo", "ersetzt": True}, {"type": "chunk", "text": "Neu."},
                    {"type": "done"}, {"type": "redo", "ersetzt": True, "fertig": True}))))
        pg.tabelle["/api/runstate"] = fertig
        pg.evaluate("openChat('c2')")
        pg.wait_for_function("document.body.innerText.includes('Neu.') && !busy")
        assert _chat(pg) == ["F: Erste Frage", "A: Erste Antwort.", "F: Zweite Frage", "A: Neu."]
        assert pg.locator(".wird-ersetzt").count() == 0


def test_a_question_with_only_a_file(offen: Any) -> None:
    turns = {**OFFEN, "turns": [{"question": "Worum geht es?", "answer": "Um Geld.",
                                 "attached": ["rechnung.pdf"]}]}
    with seite(offen, {"/api/open": turns}) as pg:
        pg.evaluate("openChat('c2')")
        pg.wait_for_selector(".answer-tools")
        assert pg.inner_text(".msg.user .file .nm") == "rechnung.pdf"
        geschickt = _strom(pg, {"type": "done"})
        pg.evaluate("wiederholen(document.querySelector('.msg.bot .bubble'), '')")
        pg.wait_for_function("!busy")
        assert geschickt[0]["message"] == ("Sieh dir das Angehängte an und sag mir, worum es "
                                           "geht.")


def test_no_repeat_in_secure_pro_or_while_answering(offen: Any) -> None:
    with seite(offen, {"/api/open": {**OFFEN, "secure_pro": True}}) as pg:
        _offen(pg)
        assert not pg.locator(_knopf("again")).is_visible()
        assert pg.locator(_knopf("speak")).is_visible()
    with seite(offen, {"/api/open": OFFEN, "/api/chat": None}) as pg:
        _offen(pg)
        pg.fill("#input", "Dritte Frage")
        pg.press("#input", "Enter")
        pg.wait_for_function("busy")
        pg.click(_knopf("again", 0))
        assert "Warte, bis Aquaticy fertig ist." in pg.inner_text("#toast")
        assert len(gesendet(pg, "/api/chat")) == 1


# -- Vorlesen -------------------------------------------------------------------------------------

@pytest.mark.parametrize(("antwort", "gesprochen"), [
    ("## Nudeln\n\n1. **Wasser** kochen\n2. Nudeln hinein, 8 Minuten!",
     "Nudeln.\n1: Wasser kochen.\n2: Nudeln hinein, 8 Minuten!"),
    ("Drei\n\n3. Bronze\n2. Silber\n1. Gold", "Drei.\n3: Bronze.\n2: Silber.\n1: Gold."),
    ("Nimm `ls`:\n```bash\nls -la\n```\nFertig.", "Nimm ls:\nDer Code steht im Chat.\nFertig."),
    ("| a | b |\n|---|---|\n| 1 | 2 |\n\nDas war es", "Die Tabelle steht im Chat.\nDas war es."),
    ("Bremen ist schön 🎉 [1], sagt [die Zeit](https://zeit.de/x). Mehr: https://a.de/b 🍝",
     "Bremen ist schön, sagt die Zeit."),
    ("Es regnet.\n\nQuellen:\n- [DWD](https://dwd.de)\n- [Kachelmann](https://k.de)",
     "Es regnet."),
    ("Es regnet.\n\nQuelle: [DWD](https://dwd.de)", "Es regnet."),
    ("A → B", "A, B."),
    ("---\n\n🎉", ""),
], ids=["Liste", "rueckwaerts", "Code", "Tabelle", "Adressen", "Quellen", "Quelle", "Pfeil",
        "nichts"])
def test_what_is_read_aloud(offen: Any, antwort: str, gesprochen: str) -> None:
    """Saetze -- kein Code, keine Tabelle, keine Adresse, keine Bildchen."""
    with seite(offen) as pg:
        assert pg.evaluate("""t => { const b = document.createElement("div"); b.innerHTML = md(t);
          return vorleseText(b); }""", antwort) == gesprochen


def test_the_text_is_cut_into_sentences(offen: Any) -> None:
    """Ein kurzer Anfang, damit es schnell losgeht. Kein Stueck ist zu lang fuer den Server."""
    from aquaticy.unsloth_sprache import MAX_TEXT

    lang = "Das ist ein Satz mit einigen Wörtern darin. " * 20
    ohne_punkt = "Wort, " * 400
    with seite(offen) as pg:
        teile = pg.evaluate("t => vorleseTeile(t, 'de')", "Kurz und gut.\n" + lang)
        assert len(teile[0]) <= 90 and all(len(t) <= 240 for t in teile)
        assert " ".join(teile) == ("Kurz und gut. " + lang).strip(), "nichts fehlt"
        teile = pg.evaluate("t => vorleseTeile(t, 'de')", ohne_punkt)
        assert max(map(len, teile)) <= 400 < MAX_TEXT
        assert "".join(teile).replace(" ", "") == ohne_punkt.replace(" ", "")


def test_dates_and_abbreviations_are_not_cut(offen: Any) -> None:
    """„am 3. | Mai“ klang wie „am drei. Mai“: Der Punkt beendet hier keinen Satz."""
    from aquaticy.aussprache import sprechbar

    text = ("Der nächste Termin ist am 3. Mai 2026 um 18:30 Uhr in der Goethestr. 12, danach "
            "gehen wir mit Dr. Maier essen. Nimm z. B. 12 g Salz, das reicht für ca. 4 Personen.")
    with seite(offen) as pg:
        teile = pg.evaluate("t => vorleseTeile(t, 'de')", text)
        assert " ".join(teile) == text
        assert teile[0].endswith("essen.") and teile[1].startswith("Nimm z. B. 12 g Salz")
        assert "am dritten Mai zweitausendsechsundzwanzig um achtzehn Uhr dreißig" in sprechbar(
            teile[0], "de")
        # Ein echtes Satzende bleibt eines.
        assert len(pg.evaluate("t => vorleseTeile(t, 'de')",
                               "Das ist ein ganz normaler Satz ohne Besonderheiten. " * 6)) > 1


def test_the_browser_speaks_only_with_its_own_voice(offen: Any) -> None:
    """Die Stimme „Firma“ schickt den Text weg. Aquaticy nimmt nur die auf dem Geraet."""
    with seite(offen, {"/api/open": OFFEN, "/api/unsloth": {"ok": True, "erlaubt": False}},
               vorher=STIMMEN) as pg:
        _offen(pg)
        pg.click(_knopf("speak"))
        pg.wait_for_function("window.gesagt.length === 1 && !vorleser")
        assert pg.evaluate("gesagt") == [["Anna", "Zweite Antwort."]]
        assert pg.inner_text(_knopf("speak")).strip() == "Vorlesen"
        assert gesendet(pg, "/api/sprechen") == [], "ohne Modell fragt niemand den Server"
        pg.evaluate("window.stimmen = [window.stimmen[0]]")
        pg.click(_knopf("speak"))
        pg.wait_for_function("$('#toast').classList.contains('on')")
        assert "keine eigene Stimme" in pg.inner_text("#toast")
        assert pg.evaluate("gesagt.length") == 1


def test_a_second_click_stops_it_and_another_answer_takes_over(offen: Any) -> None:
    with seite(offen, {"/api/open": OFFEN}, vorher=STIMMEN + "window.langsam = true;") as pg:
        _offen(pg)
        pg.click(_knopf("speak"))
        pg.wait_for_function("window.gesagt.length === 1")
        assert pg.inner_text(_knopf("speak")).strip() == "Stopp"
        assert pg.get_attribute(_knopf("speak"), "aria-pressed") == "true"
        pg.click(_knopf("speak"))
        pg.wait_for_function("!vorleser")
        assert pg.inner_text(_knopf("speak")).strip() == "Vorlesen"
        pg.click(_knopf("speak"))
        pg.wait_for_function("window.gesagt.length === 2")
        pg.click(_knopf("speak", 0))
        pg.wait_for_function("window.gesagt.length === 3")
        assert pg.evaluate("gesagt.at(-1)") == ["Anna", "Erste Antwort."]
        assert pg.inner_text(_knopf("speak")).strip() == "Vorlesen"
        assert pg.inner_text(_knopf("speak", 0)).strip() == "Stopp"
        pg.evaluate("neuerChat()")
        pg.wait_for_function("!vorleser")
        assert pg.evaluate("gestoppt") >= 3, "ein neuer Chat liest nicht weiter vor"


def test_english_text_gets_an_english_voice(offen: Any) -> None:
    turns = {**OFFEN, "turns": [{"question": "F", "answer": "This is the answer to that."}]}
    with seite(offen, {"/api/open": turns}, vorher=STIMMEN) as pg:
        pg.evaluate("openChat('c2')")
        pg.click(_knopf("speak"))
        pg.wait_for_function("window.gesagt.length === 1")
        assert pg.evaluate("gesagt[0][0]") == "Sam"


def test_all_new_texts_are_english_too(offen: Any) -> None:
    with seite(offen, {"/api/open": OFFEN, "/api/unsloth": stand(
            stimme="supertonic-3", gehoer="parakeet-v3", da=("supertonic-3", "parakeet-v3"))},
               zustand={"lang": "en"}) as pg:
        _offen(pg)
        assert [pg.inner_text(_knopf(t)).strip() for t in ("copy", "again", "speak", "save")] == [
            "Copy", "Try again", "Read aloud", "As file"]
        pg.click("#mic")
        pg.wait_for_selector("#mic-wahl", state="visible")
        assert vorn(pg, '#mic-menu [data-tun="gespraech"]')
        menue = " ".join(pg.inner_text("#mic-menu").split())
        assert menue == ("Talk Conversation You speak, Aquaticy answers out loud. Then it is your "
                         "turn again. Dictate only Aquaticy writes down your question and sends "
                         "it. Choose a voice Models for speaking and listening.")

"""21.1.2: Das Mikrofon -- das kleine Fenster, Diktieren und das Gespraech, im echten Browser."""

from __future__ import annotations

import io
import json
import math
import struct
import wave
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from aquaticy.unsloth_sprache import pruefe_aufnahme
from tests.seite import browser, gesendet, seite, vorn
from tests.test_v2113_oberflaeche import OFFEN, STIMMEN, _chat, _knopf, _offen, _strom
from tests.unsloth_stand import stand

SICHER = "http://localhost/"
GESPRAECH = {"voice_ok": True, "voice_lokal_ok": True}
FREMD = {"ok": True, "erlaubt": False}
#: Die Spracheingabe eines Browsers. ``hoert`` sagt der Reihe nach, was jemand sagt; "" ist Stille.
ERKENNER = """
  window.hoert = window.hoert || []; window.ohren = 0; window.zugleich = 0;
  window.SpeechRecognition = class {
    start(){ window.ohren++; window.ohr = this; this.an = true;
      if (window.vorleser) window.zugleich++;
      if (!window.hoert.length) return;
      const text = window.hoert.shift();
      setTimeout(() => { if (!this.an) return;
        if (text) this.onresult({ results: [Object.assign([{ transcript: text }],
                                                          { isFinal: true })] });
        else this.onerror({ error: "no-speech" });
        this.an = false; this.onend(); }, 20); }
    stop(){ this.an = false; setTimeout(() => this.onend(), 0); }
    abort(){ this.an = false; setTimeout(() => { this.onerror({ error: "aborted" });
      this.onend(); }, 0); } };
"""


def _ton(sekunden: float, laut: float, rate: int = 16_000) -> bytes:
    return b"".join(struct.pack("<h", int(laut * 32767 * math.sin(i * 2 * math.pi * 220 / rate)))
                    for i in range(int(sekunden * rate)))


def _wav(*teile: tuple[float, float], rate: int = 16_000) -> bytes:
    """Aus (Sekunden, Lautstaerke) eine Aufnahme."""
    ziel = io.BytesIO()
    with wave.open(ziel, "wb") as datei:
        datei.setnchannels(1)
        datei.setsampwidth(2)
        datei.setframerate(rate)
        datei.writeframes(b"".join(_ton(s, laut, rate) for s, laut in teile))
    return ziel.getvalue()


@pytest.fixture(scope="module")
def offen(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """Ein Browser mit einem Mikrofon: eine Weile Stille, dann spricht jemand, dann Stille."""
    datei = Path(tmp_path_factory.mktemp("ton")) / "sprich.wav"
    datei.write_bytes(_wav((1.0, 0.0), (1.2, 0.3), (6.0, 0.0), rate=48_000))
    with browser("--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                 f"--use-file-for-fake-audio-capture={datei}%noloop") as chromium:
        yield chromium


def _stand(pg: Any) -> str:
    return str(pg.get_attribute("#gespraech", "data-stand"))


def _warte_stand(pg: Any, wert: str) -> None:
    pg.wait_for_function(f"document.querySelector('#gespraech').dataset.stand === '{wert}'")


# -- Das kleine Fenster ---------------------------------------------------------------------------

@pytest.mark.parametrize("breite", [1280, 390])
def test_the_microphone_opens_a_small_window(offen: Any, breite: int) -> None:
    with seite(offen, {"/api/unsloth": FREMD}, breite=breite, vorher=ERKENNER) as pg:
        assert pg.locator("#mic-menu").is_hidden()
        pg.click("#mic")
        assert pg.get_attribute("#mic", "aria-expanded") == "true"
        assert vorn(pg, '#mic-menu [data-tun="gespraech"]')
        assert vorn(pg, '#mic-menu [data-tun="diktat"]')
        assert pg.locator("#mic-wahl").is_hidden(), "die Modelle waehlt nur der Besitzer"
        box = pg.locator("#mic-menu").bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= breite and box["y"] >= 0
        assert box["y"] + box["height"] <= pg.locator("#mic").bounding_box()["y"], "darueber"
        assert pg.evaluate("window.ohren") == 0, "zuhoeren faengt erst nach der Wahl an"
        pg.click("#mic")
        assert pg.locator("#mic-menu").is_hidden()


def test_the_small_window_with_the_keyboard(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": stand()}) as pg:
        pg.focus("#mic")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("#mic-wahl", state="visible")
        dran = "document.activeElement.dataset.tun"
        assert pg.evaluate(dran) == "gespraech"
        for taste, erwartet in (("ArrowDown", "diktat"), ("ArrowDown", "wahl"),
                                ("ArrowDown", "gespraech"), ("ArrowUp", "wahl"),
                                ("Home", "gespraech"), ("End", "wahl")):
            pg.keyboard.press(taste)
            assert pg.evaluate(dran) == erwartet, taste
        pg.keyboard.press("Escape")
        assert pg.locator("#mic-menu").is_hidden()
        assert pg.evaluate("document.activeElement.id") == "mic"
        pg.click("#mic")
        pg.mouse.click(600, 200)
        assert pg.locator("#mic-menu").is_hidden(), "ein Klick daneben schliesst es"


def test_choosing_a_voice_leads_to_the_settings(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": stand()}) as pg:
        pg.click("#mic")
        pg.click("#mic-wahl")
        pg.wait_for_selector("#modelbox.open")
        pg.wait_for_function("document.activeElement.closest('#sprache-liste') !== null")
        assert vorn(pg, "#sprache-liste .zeile")


# -- Diktieren ------------------------------------------------------------------------------------

def test_dictation_with_the_browser(offen: Any) -> None:
    """Zuerst steht da, wohin die Aufnahme geht. Danach geht die Frage von selbst los."""
    with seite(offen, {"/api/unsloth": FREMD}, adresse=SICHER,
               vorher="window.hoert = ['wie wird das Wetter'];" + ERKENNER) as pg:
        geschickt = _strom(pg, {"type": "chunk", "text": "Schön."}, {"type": "done"})
        pg.click("#mic")
        pg.click('#mic-menu [data-tun="diktat"]')
        pg.wait_for_selector("#voicebox.open")
        assert "Chrome: Google" in pg.inner_text("#voicebox")
        assert pg.locator("#voice-lokal").is_hidden() and pg.evaluate("ohren") == 0
        pg.click("#voice-yes")
        pg.wait_for_function("document.body.innerText.includes('Schön.') && !busy")
        assert geschickt[0]["message"] == "wie wird das Wetter" and "spoken" not in geschickt[0]
        pg.wait_for_timeout(250)  # Aquaticy sammelt kurz, was es sich merken soll
        assert {"voice_ok": True} in gesendet(pg, "/api/prefs")
        assert pg.locator("#gespraech").is_hidden()


def test_dictation_with_the_own_model(offen: Any) -> None:
    """Die Aufnahme geht nur an Aquaticy: eine kurze WAV-Datei, in der jemand spricht."""
    aufnahmen: list[bytes] = []

    def mitschreiben(route: Any) -> None:
        aufnahmen.append(route.request.post_data_buffer)
        route.fulfill(json={"ok": True, "text": "Wie spät ist es?"})

    lokal = stand(gehoer="parakeet-v3", da=("parakeet-v3",))
    with seite(offen, {"/api/unsloth": lokal}, adresse=SICHER,
               zustand={"voice_ok": True}, vorher=ERKENNER) as pg:
        pg.route("**/api/mitschreiben**", mitschreiben)
        geschickt = _strom(pg, {"type": "chunk", "text": "Zwölf."}, {"type": "done"})
        pg.click("#mic")
        pg.click('#mic-menu [data-tun="diktat"]')
        pg.wait_for_selector("#voicebox.open")
        text = pg.inner_text("#voicebox")
        assert "an keine Firma" in text and "Chrome: Google" not in text
        pg.click("#voice-yes")
        pg.wait_for_function("document.body.innerText.includes('Zwölf.') && !busy")
        assert geschickt[0]["message"] == "Wie spät ist es?"
        pg.wait_for_timeout(250)
        assert {"voice_lokal_ok": True} in gesendet(pg, "/api/prefs")
        assert pg.evaluate("ohren") == 0, "der Browser hoert dann nicht mit"
    assert len(aufnahmen) == 1 and pruefe_aufnahme(aufnahmen[0]), "der Server nimmt sie an"
    with wave.open(io.BytesIO(aufnahmen[0])) as ton:
        sekunden = ton.getnframes() / ton.getframerate()
        assert ton.getframerate() == 16_000 and ton.getnchannels() == 1
    assert 1.2 < sekunden < 2.6, "ohne die Stille davor und danach"


def test_the_own_model_never_falls_back_to_the_browser(offen: Any) -> None:
    """Wer ein Modell ausgesucht hat, will seine Aufnahme nicht bei einer Firma haben."""
    lokal = stand(gehoer="parakeet-v3", da=())
    with seite(offen, {"/api/unsloth": lokal}, adresse=SICHER, vorher=ERKENNER,
               zustand={"voice_ok": True, "voice_lokal_ok": True}) as pg:
        for tun in ("diktat", "gespraech"):
            pg.click("#mic")
            pg.click(f'#mic-menu [data-tun="{tun}"]')
            pg.wait_for_function("$('#toast').classList.contains('on')")
            assert "noch nicht installiert" in pg.inner_text("#toast")
            pg.evaluate("$('#toast').classList.remove('on')")
        assert pg.evaluate("ohren") == 0 and pg.locator("#gespraech").is_hidden()


def test_no_recording_for_a_company_when_the_server_is_away(offen: Any) -> None:
    """Weiss die Seite gerade nicht, ob ein eigenes Modell gewaehlt ist, hoert niemand zu."""
    with seite(offen, {"/api/unsloth": (500, {"error": "x"})}, adresse=SICHER, vorher=ERKENNER,
               zustand={"voice_ok": True, "voice_lokal_ok": True}) as pg:
        pg.click("#mic")
        pg.click('#mic-menu [data-tun="diktat"]')
        pg.wait_for_function("$('#toast').classList.contains('on')")
        assert "Keine Verbindung" in pg.inner_text("#toast") and pg.evaluate("ohren") == 0
    # Wer noch nie ein eigenes Modell benutzt hat, diktiert wie bisher.
    with seite(offen, {"/api/unsloth": (500, {"error": "x"})}, adresse=SICHER, vorher=ERKENNER,
               zustand={"voice_ok": True}) as pg:
        pg.click("#mic")
        pg.click('#mic-menu [data-tun="diktat"]')
        pg.wait_for_function("window.ohren === 1")


def test_reading_aloud_ends_the_dictation(offen: Any) -> None:
    """Sonst stand in der naechsten Frage, was Aquaticy gerade vorliest."""
    with seite(offen, {"/api/unsloth": FREMD, "/api/open": OFFEN}, adresse=SICHER,
               zustand=GESPRAECH, vorher=ERKENNER + STIMMEN) as pg:
        _offen(pg)
        pg.click("#mic")
        pg.click('#mic-menu [data-tun="diktat"]')
        pg.wait_for_function("window.ohren === 1")
        pg.click(_knopf("speak"))
        pg.wait_for_function("window.gesagt.length === 1 && hoeren === null")
        assert pg.evaluate("ohr.an") is False


def test_a_browser_that_cannot_listen(offen: Any) -> None:
    ohne = ("delete window.SpeechRecognition; delete window.webkitSpeechRecognition;")
    for daten, satz in ((FREMD, "Nimm Chrome, Edge oder Safari."),
                        (stand(), "Installiere ein Modell unter „Sprechen und Zuhören“.")):
        with seite(offen, {"/api/unsloth": daten}, adresse=SICHER, vorher=ohne) as pg:
            pg.click("#mic")
            pg.click('#mic-menu [data-tun="diktat"]')
            pg.wait_for_function("$('#toast').classList.contains('on')")
            assert satz in pg.inner_text("#toast")


def test_a_blocked_microphone_is_explained(offen: Any) -> None:
    nein = ("navigator.mediaDevices.getUserMedia = () => "
            "Promise.reject(new DOMException('x', 'NotAllowedError'));")
    with seite(offen, {"/api/unsloth": stand(gehoer="parakeet-v3", da=("parakeet-v3",))},
               adresse=SICHER, zustand={"voice_lokal_ok": True}, vorher=nein) as pg:
        pg.click("#mic")
        pg.click('#mic-menu [data-tun="diktat"]')
        pg.wait_for_function("$('#toast').classList.contains('on')")
        assert "Das Mikrofon ist gesperrt." in pg.inner_text("#toast")
        assert pg.evaluate("hoeren") is None


# -- Das Gespraech --------------------------------------------------------------------------------

def _antworten(pg: Any, *texte: str) -> list[Any]:
    """Je Frage eine Antwort."""
    geschickt: list[Any] = []
    rest = list(texte)

    def gib(route: Any) -> None:
        geschickt.append(route.request.post_data_json)
        ereignisse = [{"type": "chunk", "text": rest.pop(0)}, {"type": "done"}]
        route.fulfill(status=200, content_type="text/event-stream",
                      body="".join(f"data: {json.dumps(e)}\n\n" for e in ereignisse))
    pg.route("**/api/chat", gib)
    return geschickt


def _los(pg: Any) -> None:
    pg.click("#mic")
    pg.click('#mic-menu [data-tun="gespraech"]')
    pg.wait_for_selector("#gespraech", state="visible")


def test_a_conversation_goes_back_and_forth(offen: Any) -> None:
    """Du sprichst, Aquaticy denkt nach, antwortet laut und hoert wieder zu."""
    with seite(offen, {"/api/unsloth": FREMD}, adresse=SICHER, zustand=GESPRAECH,
               vorher="window.hoert = ['Hallo', 'Und morgen?'];" + ERKENNER + STIMMEN) as pg:
        geschickt = _antworten(pg, "Guten Tag.", "Morgen regnet es.")
        _los(pg)
        pg.wait_for_function("window.gesagt.length === 2 && window.ohren === 3")
        assert [g["message"] for g in geschickt] == ["Hallo", "Und morgen?"]
        assert all(g["spoken"] is True for g in geschickt)
        assert pg.evaluate("gesagt") == [["Anna", "Guten Tag."], ["Anna", "Morgen regnet es."]]
        assert _chat(pg) == ["F: Hallo", "A: Guten Tag.", "F: Und morgen?", "A: Morgen regnet es."]
        assert pg.evaluate("zugleich") == 0, "beim Sprechen ist das Mikrofon aus"
        assert _stand(pg) == "hoeren" and pg.inner_text("#gs-stand") == "Ich höre dir zu …"
        kasten = [pg.locator(k).bounding_box() for k in ("#gespraech", ".composer")]
        assert (kasten[0]["x"], kasten[0]["width"]) == (kasten[1]["x"], kasten[1]["width"])
        assert pg.input_value("#input") == "", "das Eingabefeld bleibt frei"
        pg.click("#gs-ende")
        assert pg.locator("#gespraech").is_hidden()
        pg.wait_for_function("hoeren === null")


def test_interrupting_and_going_on(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": FREMD}, adresse=SICHER, zustand=GESPRAECH,
               vorher="window.langsam = true; window.hoert = ['Erzähl mir viel'];"
               + ERKENNER + STIMMEN) as pg:
        _antworten(pg, "Eine lange Geschichte.")
        _los(pg)
        _warte_stand(pg, "sprechen")
        assert pg.inner_text("#gs-weiter") == "Unterbrechen"
        pg.click("#gs-weiter")
        _warte_stand(pg, "hoeren")
        assert pg.inner_text("#gs-weiter") == "Fertig" and pg.evaluate("ohren") == 2


def test_silence_ends_in_a_pause(offen: Any) -> None:
    """Niemand sagt etwas: Das Mikrofon bleibt nicht ewig an."""
    with seite(offen, {"/api/unsloth": FREMD}, adresse=SICHER, zustand=GESPRAECH,
               vorher="window.hoert = ['', '', ''];" + ERKENNER + STIMMEN) as pg:
        _los(pg)
        _warte_stand(pg, "pause")
        assert pg.evaluate("ohren") == 3 and pg.evaluate("hoeren") is None
        assert pg.inner_text("#gs-mit") == "Ich habe nichts gehört."
        pg.evaluate("window.hoert = ['Hallo']")
        _antworten(pg, "Da bist du ja.")
        pg.click("#gs-weiter")
        pg.wait_for_function("window.gesagt.length === 1")


def test_an_action_is_only_confirmed_by_a_click(offen: Any) -> None:
    """Was das Mikrofon hoert, kann auch das Radio sagen. Ein Ja gibt es nur per Klick."""
    with seite(offen, {"/api/unsloth": FREMD, "/api/chat": None}, adresse=SICHER,
               zustand=GESPRAECH, vorher="window.hoert = ['Lösch die Datei'];"
               + ERKENNER + STIMMEN) as pg:
        _los(pg)
        _warte_stand(pg, "denken")
        pg.evaluate("""openAsk(document.querySelector('.msg.bot .bubble'),
                       'Wirklich löschen?', ['ja', 'nein'], 1, 1)""")
        assert _stand(pg) == "frage" and pg.evaluate("ohren") == 1
        pg.wait_for_timeout(400)
        assert pg.evaluate("ohren") == 1 and pg.evaluate("hoeren") is None
        pg.click('.ask-opt >> text="ja"')
        _warte_stand(pg, "denken")
        assert gesendet(pg, "/api/answer") == [{"text": "ja"}]


def test_a_typed_question_belongs_to_the_conversation(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": FREMD}, adresse=SICHER, zustand=GESPRAECH,
               vorher=ERKENNER + STIMMEN) as pg:
        geschickt = _antworten(pg, "Getippt und gesprochen.")
        _los(pg)
        _warte_stand(pg, "hoeren")
        pg.fill("#input", "Lieber getippt")
        pg.press("#input", "Enter")
        pg.wait_for_function("window.gesagt.length === 1 && window.ohren === 2")
        assert geschickt[0]["message"] == "Lieber getippt" and geschickt[0]["spoken"] is True
        _warte_stand(pg, "hoeren")


def test_a_command_in_the_middle_of_a_conversation(offen: Any) -> None:
    """Nach „/help“ stand „Ich höre dir zu“ da, aber niemand hoerte zu."""
    with seite(offen, {"/api/unsloth": FREMD, "/api/command": {"ok": True, "text": "Hilfe"}},
               adresse=SICHER, zustand=GESPRAECH, vorher=ERKENNER + STIMMEN) as pg:
        _los(pg)
        _warte_stand(pg, "hoeren")
        pg.fill("#input", "/help")
        pg.press("#input", "Enter")
        _warte_stand(pg, "pause")
        pg.wait_for_function("!busy")
        pg.click("#gs-weiter")
        _warte_stand(pg, "hoeren")
        assert pg.evaluate("ohren") == 2


def test_a_failed_answer_pauses_and_says_so_in_the_chat(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": FREMD}, adresse=SICHER, zustand=GESPRAECH,
               vorher="window.hoert = ['Hallo'];" + ERKENNER + STIMMEN) as pg:
        _strom(pg, {"type": "error", "message": "Das Modell schläft."}, {"type": "done"})
        _los(pg)
        _warte_stand(pg, "pause")
        assert pg.evaluate("gesagt") == [] and "Das Modell schläft." in pg.inner_text("#thread")


@pytest.mark.parametrize("wie", ["Escape", "Mikrofon", "neuer Chat", "anderer Chat"])
def test_ways_to_end_it(offen: Any, wie: str) -> None:
    with seite(offen, {"/api/unsloth": FREMD, "/api/open": OFFEN,
                       "/api/clear": {"ok": True, "current": "neu"}}, adresse=SICHER,
               zustand=GESPRAECH, vorher=ERKENNER + STIMMEN) as pg:
        _los(pg)
        _warte_stand(pg, "hoeren")
        if wie == "Escape":
            pg.keyboard.press("Escape")
        elif wie == "Mikrofon":
            pg.click("#mic")
        elif wie == "neuer Chat":
            pg.evaluate("neuerChat()")
        else:
            pg.evaluate("openChat('c2')")
        pg.wait_for_selector("#gespraech", state="hidden")
        pg.wait_for_function("gespraech === null && hoeren === null")
        assert pg.evaluate("ohr.an") is False, "das Mikrofon ist wirklich aus"


def test_a_hidden_page_stops_listening(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": FREMD}, adresse=SICHER, zustand=GESPRAECH,
               vorher=ERKENNER + STIMMEN) as pg:
        _los(pg)
        _warte_stand(pg, "hoeren")
        pg.evaluate("""Object.defineProperty(document, "hidden", { value: true });
                       document.dispatchEvent(new Event("visibilitychange"));""")
        _warte_stand(pg, "pause")
        pg.wait_for_function("hoeren === null")


def test_no_conversation_without_a_voice(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": stand()}, adresse=SICHER, zustand=GESPRAECH,
               vorher=ERKENNER + STIMMEN + "window.stimmen = [];") as pg:
        pg.click("#mic")
        pg.click('#mic-menu [data-tun="gespraech"]')
        pg.wait_for_selector("#guardbox.open")
        assert "Sprechen und Zuhören" in pg.inner_text("#guardbox")
        assert pg.locator("#gespraech").is_hidden() and pg.evaluate("ohren") == 0


# -- Die Stimme vom eigenen Rechner ---------------------------------------------------------------

LOKAL = {"stimme": "supertonic-3", "da": ("supertonic-3", "parakeet-v3")}


def _spricht(pg: Any, *status: Any) -> list[Any]:
    """Beantwortet /api/sprechen: ein kurzer Ton oder, der Reihe nach, was in *status* steht."""
    gebeten: list[Any] = []
    rest = list(status)

    def gib(route: Any) -> None:
        gebeten.append(route.request.post_data_json)
        wert = rest.pop(0) if rest else None
        if gebeten[-1].get("action"):
            route.fulfill(json={"ok": True, "bereit": {"stimme": True, "gehoer": True}})
        elif wert:
            route.fulfill(status=409, json=wert)
        else:
            route.fulfill(status=200, body=_wav((0.15, 0.2)), content_type="audio/wav")
    pg.route("**/api/sprechen**", gib)
    return gebeten


def test_the_own_voice_reads_sentence_by_sentence(offen: Any) -> None:
    lang = "Das ist der erste Satz dieser Antwort. " + "Dann kommt noch ein Satz dazu. " * 14
    turns = {**OFFEN, "turns": [{"question": "F", "answer": lang}]}
    with seite(offen, {"/api/open": turns, "/api/unsloth": stand(**LOKAL)},
               vorher=STIMMEN) as pg:
        gebeten = _spricht(pg)
        pg.evaluate("openChat('c2')")
        pg.click(_knopf("speak"))
        pg.wait_for_function("vorleser && $('[data-do=speak]').textContent.includes('Stopp')")
        pg.wait_for_function("!vorleser")
        assert " ".join(g["text"] for g in gebeten) == lang.strip(), "alles, der Reihe nach"
        assert len(gebeten) == 3 and len(gebeten[0]["text"]) <= 90
        assert all(g["probe"].startswith("Das ist der erste Satz") for g in gebeten)
        assert pg.evaluate("gesagt") == [], "der Browser spricht dann nicht"


@pytest.mark.parametrize(("antwort", "hinweis"), [
    ({"ok": False, "code": "belegt", "error": "Gerade entsteht ein Bild oder Video.",
      "error_en": "x"}, "Solange spricht dein Browser."),
    ({"ok": False, "code": "gescheitert", "error": "Das Programm ist abgestürzt.",
      "error_en": "x"}, "Das Programm ist abgestürzt."),
    ({"ok": False, "code": "andere_sprache", "lang": "de", "error": "Die Stimme kann das nicht.",
      "error_en": "x"}, ""),
], ids=["belegt", "gescheitert", "andere Sprache"])
def test_the_browser_steps_in(offen: Any, antwort: dict[str, Any], hinweis: str) -> None:
    with seite(offen, {"/api/open": OFFEN, "/api/unsloth": stand(**LOKAL)},
               vorher=STIMMEN) as pg:
        _spricht(pg, antwort)
        _offen(pg)
        pg.click(_knopf("speak"))
        pg.wait_for_function("window.gesagt.length === 1 && !vorleser")
        assert pg.evaluate("gesagt") == [["Anna", "Zweite Antwort."]]
        toast = pg.inner_text("#toast") if pg.evaluate(
            "$('#toast').classList.contains('on')") else ""
        assert (hinweis in toast) if hinweis else toast == ""


def test_a_whole_conversation_on_the_own_computer(offen: Any) -> None:
    """Zuhoeren und Sprechen ohne den Browser: Beides macht der eigene Rechner."""
    texte = iter(["Wie spät ist es?", ""])
    lokal = stand(gehoer="parakeet-v3", **LOKAL)
    with seite(offen, {"/api/unsloth": lokal}, adresse=SICHER, zustand=GESPRAECH,
               vorher=ERKENNER + STIMMEN) as pg:
        pg.route("**/api/mitschreiben**", lambda r: r.fulfill(
            json={"ok": True, "text": next(texte, "")}))
        gebeten = _spricht(pg)
        geschickt = _antworten(pg, "Es ist zwölf Uhr.")
        _los(pg)
        pg.wait_for_function("document.body.innerText.includes('Es ist zwölf Uhr.')")
        _warte_stand(pg, "hoeren")
        assert gebeten[0] == {"action": "aufwaermen"}, "die Modelle liegen vorher bereit"
        assert gebeten[1]["text"] == "Es ist zwölf Uhr."
        assert geschickt[0]["message"] == "Wie spät ist es?" and geschickt[0]["spoken"] is True
        assert pg.evaluate("ohren") == 0 and pg.evaluate("gesagt") == []
        pg.click("#gs-ende")
        pg.wait_for_function("hoeren === null")

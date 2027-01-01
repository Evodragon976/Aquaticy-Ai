"""21.1.4: "Erstelle ein Audio ..." -- Aquaticy legt einen gesprochenen Text in den Chat.

Seit 21.3.4 geht das auch links mit "Audio". Davor war das der Befehl ``/sprache``.
"""

from __future__ import annotations

import io
import json
import time
import wave
from typing import Any

import pytest

from aquaticy import (
    audio_chat,
    bilder_chat,
    coworker,
    media,
    memory_auto,
    plugins,
    unsloth_setup,
)
from aquaticy.agent import Agent, own_words
from aquaticy.audio_chat import (
    ABSATZ,
    PAUSE,
    gesagt,
    kein_sprechen,
    meint_antwort,
    sprechtext,
    stuecke,
    verbinden,
    will_audio,
)
from aquaticy.bilder_chat import Wunsch, bestellung
from aquaticy.unsloth_texte import englisch
from tests.seite import browser, seite
from tests.test_agent import ScriptedLLM, _message
from tests.test_v2100_bilder import (  # noqa: F401
    _agent,
    _aufruf,
    _frag,
    bereit,
    links,
    nur_mit_sh,
)
from tests.test_v2113_sprache import _da
from tests.test_web import client, session, web_settings  # noqa: F401
from tests.unsloth_nachbau import rufe, verhalten, wav
from tests.unsloth_stand import stand

SUPERTONIC, KOKORO, POCKET = "supertonic-3", "kokoro", "pocket-tts-de"
FERTIG = "Hier ist deine Audiodatei."


@pytest.fixture
def mit_stimme(settings, bereit):  # noqa: F811
    settings.legal_guard = False
    _da(SUPERTONIC)
    bereit.sprache.waehlen("stimme", SUPERTONIC)
    return bereit


def _gesprochen(settings: Any) -> list[dict[str, Any]]:
    return [r["koerper"] for r in rufe(settings.data_dir, "/audio/run")]


def _texte(settings: Any) -> list[str]:
    return [r["text"] for r in _gesprochen(settings)]


# -- Den Wunsch verstehen ---------------------------------------------------------------------


@pytest.mark.parametrize("satz", [
    "Erstelle ein Audio mit einer Geschichte über einen Fuchs", "Mach daraus eine Audiodatei",
    "Erstelle eine Audiodatei: Hallo Welt", "Lies das als MP3 vor", "Gib mir das als MP3",
    "Erstelle eine Sprachnachricht für Oma", "erstelle ein Audio...",
    "Kannst du das als Audiodatei machen?", "Kannst du mir die Geschichte als Audio geben?",
    "Eine Audiodatei mit einem Gutenachtgruß", "Ich möchte eine Audiodatei mit einem Gedicht",
    "Bitte erstelle mir ein Hörbuch über Drachen", "Sprich den Text als Audio: Guten Tag",
    "Create an audio file that says hello", "Make a voice message for my mom",
    "Read this as an mp3", "Lies mir die Zusammenfassung als Audiodatei vor"])
def test_wishes_are_understood(satz) -> None:
    assert will_audio(satz)


@pytest.mark.parametrize("satz", [
    "Wie erstelle ich ein Audio?", "Lies mir das vor", "Ich mag Audio", "Was ist MP3?", "",
    "Erstelle einen Audio-Player", "Transkribiere diese Audiodatei", "Mein Audio geht nicht",
    "Wandle das Video in MP3 um", "Erstelle ein Video mit Audio", "Fasse das Hörbuch zusammen",
    "Erstelle ein Python Skript für Audio", "Erstelle eine Liste der besten Hörbücher",
    "Ist MP3 besser als WAV?", "Ich will mein altes Audio löschen", "Schick mir eine Nachricht",
    "Schreib mir eine Mail, dass ich die Datei als MP3 schicke", "Erstelle ein Bild von Bob"])
def test_other_sentences_are_no_wish(satz) -> None:
    assert not will_audio(satz)


@pytest.mark.parametrize(("text", "gesprochen"), [
    ("Guten Morgen, hier ist Aquaticy.", "Guten Morgen, hier ist Aquaticy."),
    ("Erstelle ein Audio: Guten Morgen", "Guten Morgen"),
    ("Erstelle ein Audio mit dem Text „Guten Morgen“", "Guten Morgen"),
    ("Erstelle ein Audio, das Guten Morgen sagt", "Guten Morgen"),
    ("Create an audio file that says hello world", "hello world"),
    ("Sag: Hallo Oma", "Hallo Oma"), ("Um 10:30 Uhr geht es los", "Um 10:30 Uhr geht es los"),
    ("Sprich den folgenden Text: Es regnet.", "Es regnet."),
    ("Alles Gute!\n\nDein Louis", "Alles Gute!\n\nDein Louis"),
    # Das sind Auftraege: Den Text schreibt ein Sprachmodell, oder er steht schon im Chat.
    ("Erstelle ein Audio mit einer Geschichte", ""), ("Erstelle ein Audio...", ""),
    ("Mach daraus ein Audio", ""), ("Lies deine letzte Antwort vor", ""), ("daraus", ""),
    ("Eine lustige Geschichte über einen Fuchs", ""), ("Erzähl mir einen Witz", ""),
    ("Kannst du bitte ein Gedicht über den Mond schreiben", ""), ("a bedtime story", ""),
    ("Die Geschichte ist vorbei.", "Die Geschichte ist vorbei."),
    # Nur der Auftrag zaehlt, nicht der Text dahinter. Gefunden bei der Probe am echten Studio:
    # Wegen "suchen" sprach Aquaticy "Erstelle ein Audio" mit.
    ("Erstelle ein Audio: Um 10:30 Uhr suchen wir ein Audio.\n\nLöschen?",
     "Um 10:30 Uhr suchen wir ein Audio.\n\nLöschen?"),
    ("Sprich „Wir suchen dich“ als MP3", "Wir suchen dich")])
def test_the_text_to_speak(text, gesprochen) -> None:
    assert gesagt(text) == gesprochen


def test_what_points_to_the_last_answer() -> None:
    for text in ("Mach daraus ein Audio", "Lies die Geschichte vor", "daraus",
                 "Kannst du das als Audiodatei machen?", "Read this as an mp3"):
        assert meint_antwort(text), text
    for text in ("Erstelle ein Audio mit einer Geschichte", "Guten Morgen", "Das ist ein Test"):
        assert not meint_antwort(text), text


def test_it_can_only_speak() -> None:
    assert kein_sprechen("Erstelle ein Audio mit Klaviermusik")
    assert kein_sprechen("Erstelle ein Audio mit Vogelgezwitscher")
    assert not kein_sprechen("Erstelle ein Audio mit einer Geschichte über ein Klavier")
    assert not kein_sprechen("Erstelle ein Audio: Musik ist schön")


def test_audio_is_chosen_on_the_left() -> None:
    assert bestellung("Erstelle ein Audio: Hallo", "audio") == Wunsch("audio", "Hallo")
    assert bestellung("Hello there", "audio") == Wunsch("audio", "Hello there")
    assert bestellung("Hallo.\n\nBis bald.", "audio") == Wunsch("audio", "Hallo.\n\nBis bald."), \
        "an einem Absatz macht die Stimme eine Pause"
    assert bestellung("", "audio") == Wunsch("audio") and bestellung("Hallo Oma", "") is None
    assert bestellung("x", "audio").sicher


def test_very_long_texts_do_not_hang() -> None:
    beginn = time.monotonic()
    for text in ("bitte " * 2_000, "erstelle " * 1_500, "„" * 6_000, "Dr. " * 3_000, "a, " * 4_000,
                 "| a " * 3_000, "1" * 12_000, "lies den text " * 900):
        for pruefen in (will_audio, gesagt, meint_antwort, kein_sprechen, stuecke, sprechtext):
            pruefen(text)
    assert time.monotonic() - beginn < 8


# -- Text und Ton -----------------------------------------------------------------------------


def test_sentences_stay_whole() -> None:
    satz = "Dann ging er nach Hause und schlief ein. "
    text = "Am 3. Mai kam Dr. Meier. Er sagte z. B. nichts. " + satz * 12 + "\n\nEnde?\n***\n"
    fertig = stuecke(text)
    assert [pause for _, pause in fertig] == [PAUSE, ABSATZ, ABSATZ]
    assert all(t.endswith((".", "?")) and len(t) <= audio_chat.STUECK for t, _ in fertig)
    assert " ".join(t for t, _ in fertig) == " ".join(text.replace("***", "").split())
    lang = "wort " * 1_000
    assert all(0 < len(t) <= audio_chat.LAENGSTES_STUECK for t, _ in stuecke(lang))
    assert " ".join(t for t, _ in stuecke(lang)) == lang.strip()


def test_markdown_is_not_read_aloud() -> None:
    assert sprechtext("# Titel\n\n**Hallo** [Welt](https://x.y/z).\n\n- eins\n- zwei\n\n"
                      "| a | b |\n|---|---|\n| 1 | 2 |\n\nMehr: https://example.com/a") == \
        "Titel\n\nHallo Welt.\n\neins\nzwei\n\na, b\n\n1, 2\n\nMehr:"


def test_the_pieces_become_one_recording() -> None:
    eins, zwei = wav(sekunden=0.5), wav(sekunden=0.25)
    with wave.open(io.BytesIO(verbinden([eins, zwei], [0.2, 9.0]))) as ton:
        assert round(ton.getnframes() / ton.getframerate(), 2) == 0.95, "hinten keine Pause"
        assert (ton.getframerate(), ton.getnchannels(), ton.getsampwidth()) == (16_000, 1, 2)
    for kaputt in ([eins, b"nichts"], [b""], [eins, wav(rate=8_000)]):
        with pytest.raises(ValueError):
            verbinden(kaputt, [0.1, 0.1])


def test_the_file_says_who_made_it(settings) -> None:
    """Unsichtbar, wie bei Bildern und Videos. Und eine hochgeladene Audiodatei nimmt niemand an."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    mp3 = b"\xff\xfb\x90\x00" + bytes(400)
    alt = b"ID3\x04\0\0\0\0\0\x0a" + b"ALTEANGABE" + mp3
    for daten, typ, ende in ((mp3, "audio/mpeg", ".mp3"), (alt, "audio/mpeg", ".mp3"),
                             (wav(), "audio/wav", ".wav")):
        kennung, art = media.save_ai_media(settings.data_dir, daten, typ)
        fertig, gelesen = media.load_snapshot(settings.data_dir, kennung)
        assert kennung.endswith("-ki" + ende) and art == gelesen == typ
        assert media.KI_VERMERK.encode() in fertig and b"ALTEANGABE" not in fertig
        assert media.media_ids_in({"a": [kennung]}) == {kennung}
    assert mp3 in media.load_snapshot(settings.data_dir, media.save_ai_media(
        settings.data_dir, alt, "audio/mpeg")[0])[0]
    with wave.open(io.BytesIO(fertig)) as ton:
        assert ton.getnframes() > 0, "die Marke stoert beim Abspielen nicht"
    for daten, typ in ((b"kein Ton", "audio/mpeg"), (b"", "audio/wav"), (b"RIFF", "audio/wav")):
        with pytest.raises(ValueError):
            media.save_ai_media(settings.data_dir, daten, typ)
    with pytest.raises(ValueError):
        media.save_snapshot(settings.data_dir, mp3, "audio/mpeg")


# -- Mit einem Sprachmodell -------------------------------------------------------------------


@nur_mit_sh
@pytest.mark.parametrize("frage", [("audio", "Erstelle ein Audio mit einer Geschichte"),
                                   "Erstelle ein Audio mit einer Geschichte"])
def test_a_model_writes_and_speaks(settings, mit_stimme, monkeypatch, frage) -> None:
    llm = ScriptedLLM(_aufruf("create_audio", text="Es war einmal ein **Fuchs**.\n\nEnde.",
                              title="Der Fuchs"),
                      _message(content="Die Geschichte vom Fuchs."))
    monkeypatch.setattr("litellm.completion", llm)
    ereignisse: list[Any] = []
    ergebnis = _frag(_agent(settings, ereignisse=ereignisse), frage)
    assert ergebnis.answer == "Die Geschichte vom Fuchs."
    (ton,) = ergebnis.visuals
    assert ton["mime_type"] == "audio/mpeg" and ton["title"] == "Der Fuchs (Supertonic 3, Frau 1)"
    assert ton["caption"] == "Es war einmal ein Fuchs. Ende."
    daten, _ = media.load_snapshot(settings.data_dir, ton["media_id"])
    assert media.KI_VERMERK.encode() in daten
    assert _texte(settings) == ["Es war einmal ein Fuchs.", "Ende."]
    assert "create_audio" in {w["function"]["name"] for w in llm.calls[0]["tools"]}
    hinweis = llm.calls[0]["messages"][-1]["content"]
    assert ("auf jeden Fall eine Audiodatei" in hinweis) == (not isinstance(frage, str))
    assert own_words(hinweis) == "Erstelle ein Audio mit einer Geschichte", \
        "der Hinweis zaehlt nicht zu den eigenen Worten"
    phasen = [w["phase"] for n, w in ereignisse if n == "bild"]
    assert phasen[0] == "start" and phasen[-1] == "fertig" and "sprechen" in phasen
    # In Studio bleibt nichts liegen.
    assert len([r for r in rufe(settings.data_dir, "/audio/gallery/") if r["methode"] == "DELETE"]
               ) == 2


@nur_mit_sh
def test_a_model_that_forgets_the_tool(settings, mit_stimme, monkeypatch) -> None:
    """Es schreibt die Geschichte nur hin. Dann spricht Aquaticy sie eben selbst."""
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _message(content="Hier ist die Geschichte:\n\nEs war einmal ein Fuchs.")))
    ergebnis = _frag(_agent(settings), ("audio", "eine Geschichte über einen Fuchs"))
    assert ergebnis.answer.startswith("Hier ist die Geschichte:") and len(ergebnis.visuals) == 1
    assert ergebnis.answer.endswith(FERTIG)
    assert _texte(settings) == ["Es war einmal ein Fuchs."], "ohne die Vorrede"
    # Steht der Text schon da, gilt er -- nicht, was das Modell darauf antwortet.
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _message(content="Guten Morgen! Womit kann ich dir heute helfen?")))
    links(_agent(settings), "audio").ask("Guten Morgen, Oma", stream=False)
    assert _texte(settings)[-1] == "Guten Morgen, Oma"


@nur_mit_sh
@pytest.mark.parametrize("antwort", [
    "Worüber soll die Geschichte sein?", "Ich kann leider keine Audiodateien erstellen.",
    "Das mache ich nicht, denn es verletzt Rechte."])
def test_a_question_or_a_no_is_not_spoken(settings, mit_stimme, monkeypatch, antwort) -> None:
    monkeypatch.setattr("litellm.completion", ScriptedLLM(_message(content=antwort)))
    ergebnis = _agent(settings).ask("Erstelle ein Audio mit einer Geschichte", stream=False)
    assert ergebnis.answer == antwort and not ergebnis.visuals and not _gesprochen(settings)


@nur_mit_sh
def test_a_model_without_tools(settings, mit_stimme, monkeypatch) -> None:
    monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    llm = ScriptedLLM(_message(content="Es war einmal ein Fuchs."))
    monkeypatch.setattr("litellm.completion", llm)
    agent = _agent(settings)
    ergebnis = agent.ask("Erstelle ein Audio mit einer Geschichte", stream=False)
    assert ergebnis.answer == f"Es war einmal ein Fuchs.\n\n{FERTIG}"
    assert _texte(settings) == ["Es war einmal ein Fuchs."]
    assert "Schreib nur den Text" in llm.calls[0]["messages"][-1]["content"]
    # Steht der Text schon da, braucht es das Sprachmodell gar nicht.
    ergebnis = links(agent, "audio").ask("Guten Morgen", stream=False)
    assert ergebnis.answer == FERTIG and len(llm.calls) == 1
    assert _texte(settings)[-1] == "Guten Morgen"


# -- Standard und Max -------------------------------------------------------------------------


@nur_mit_sh
@pytest.mark.parametrize("modell", ["aquaticy/standard", "aquaticy/max"])
def test_standard_speaks_what_is_written(settings, mit_stimme, modell) -> None:
    agent = _agent(settings, modell)
    ergebnis = _frag(agent, ("audio", "Erstelle ein Audio: Guten Morgen. Das kostet 3 €."))
    assert ergebnis.answer == FERTIG and len(ergebnis.visuals) == 1
    assert _texte(settings) == ["Guten Morgen. Das kostet drei Euro."]
    assert _frag(agent, ("audio", "Erstelle ein Audio mit einer Geschichte")).answer == \
        audio_chat.NUR_AUFTRAG[0]
    assert agent.ask("Erstelle ein Audio mit Klaviermusik", stream=False).answer == \
        audio_chat.NUR_SPRACHE[0]
    assert links(agent, "audio").ask("", stream=False).answer == bilder_chat.WAS_DENN["audio"][0]
    assert len(_gesprochen(settings)) == 1


@nur_mit_sh
def test_the_last_answer_becomes_audio(settings, mit_stimme) -> None:
    agent = _agent(settings, "aquaticy/standard")
    agent.messages += [{"role": "user", "content": "Was ist ein Fuchs?"},
                       {"role": "assistant", "content": "Ein **Fuchs** ist ein Raubtier."}]
    ergebnis = agent.ask("Mach daraus eine Audiodatei", stream=False)
    assert ergebnis.answer == FERTIG and _texte(settings) == ["Ein Fuchs ist ein Raubtier."]


# -- Stimmen und Grenzen ----------------------------------------------------------------------


@nur_mit_sh
def test_who_speaks(settings, mit_stimme) -> None:
    box = _agent(settings).toolbox
    box.files_allowed = True

    def wer(**mehr: Any) -> str:
        assert box.call("create_audio", {"text": "Guten Morgen zusammen.", **mehr})["erstellt"]
        return _gesprochen(settings)[-1]["options"]["voice"]

    assert wer() == "F1" and wer(voice="mann") == "M1" and wer(voice="frau") == "F1"
    mit_stimme.sprache.sprecher_waehlen(SUPERTONIC, "M3")
    assert wer() == "M3" and wer(voice="mann") == "M3" and wer(voice="frau") == "F1"
    assert wer(voice="Angela Merkel") == "M3", "eine fremde Stimme gibt es nicht"


@nur_mit_sh
def test_the_voice_fits_the_language(settings, mit_stimme) -> None:
    """Pocket TTS spricht nur Deutsch. Ein englischer Text bekommt eine andere Stimme."""
    _da(POCKET)
    mit_stimme.sprache.waehlen("stimme", POCKET)
    box = _agent(settings).toolbox
    box.files_allowed = True
    deutsch = "Guten Morgen zusammen, heute scheint die Sonne und wir gehen alle nach draußen."
    fremd = "Good morning everyone, the sun is shining today and we are all going outside."
    assert "Pocket TTS" in box.call("create_audio", {"text": deutsch})["stimme"]
    assert "Supertonic 3" in box.call("create_audio", {"text": fremd})["stimme"]
    assert _gesprochen(settings)[-1]["language"] == "en"
    mit_stimme.sprache.waehlen("stimme", "")
    assert audio_chat.stimme(settings) == SUPERTONIC, "auch wenn der Browser der Standard ist"
    box.medien_modell = POCKET
    assert audio_chat.stimme(settings, box) == POCKET, "im Chat ausgesucht"
    (next((settings.data_dir.parent / "hf").rglob("supertonic-3-q8_0.gguf"))).unlink()
    antwort = box.call("create_audio", {"text": fremd})
    assert antwort["error"] == audio_chat.KEINE_SPRICHT
    assert englisch(antwort["error"]).startswith("No installed voice speaks this language.")


@nur_mit_sh
def test_the_limits(settings, mit_stimme) -> None:
    box = _agent(settings).toolbox
    box.files_allowed = False
    assert box.call("create_audio", {"text": "Hallo"})["error"] == bilder_chat.NUR_IM_CHAT[0]
    box.files_allowed = True
    for text, satz in ((" \n", "nichts zu sprechen"), ("***", "nichts zu sprechen"),
                       ("x " * 6_001, "zu lang")):
        fehler = box.call("create_audio", {"text": text})["error"]
        assert satz in fehler and englisch(fehler) != fehler, text
    assert not _gesprochen(settings) and not box.stats.visuals


@nur_mit_sh
def test_without_the_encoder_it_is_a_wav(settings, mit_stimme) -> None:
    verhalten(settings.data_dir, schnittfehler=["mp3"])
    (ton,) = _frag(_agent(settings, "aquaticy/standard"), ("audio", "Hallo")).visuals
    assert ton["mime_type"] == "audio/wav" and ton["media_id"].endswith("-ki.wav")


@nur_mit_sh
def test_stop_between_two_sentences(settings, mit_stimme) -> None:
    box = _agent(settings).toolbox
    box.files_allowed = True
    box.cancel_check = lambda: len(_gesprochen(settings)) >= 2
    text = "\n".join(f"Satz Nummer {n}." for n in range(9))
    assert box.call("create_audio", {"text": text}) == {"error": "Abgebrochen."}
    assert len(_gesprochen(settings)) == 2 and not box.stats.visuals


@nur_mit_sh
def test_ai_guard_reads_what_is_spoken(settings, mit_stimme, monkeypatch) -> None:
    """Sonst ginge eine Beleidigung als Audiodatei an der letzten Pruefung vorbei."""
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _aufruf("create_audio", text="BELEIDIGUNG"), _message(content="Fertig.")))
    gelesen: list[str] = []
    monkeypatch.setattr("aquaticy.aiguard.answer_problem",
                        lambda text, *a, **k: gelesen.append(text) or "Beleidigung")
    monkeypatch.setattr(Agent, "_answer_check_enabled", lambda self: True)
    agent = _agent(settings)
    ergebnis = agent.ask("Erstelle ein Audio mit einem Witz", stream=False)
    assert "BELEIDIGUNG" in gelesen[0] and "Fertig" not in ergebnis.answer
    assert not ergebnis.visuals and not list((settings.data_dir / "media").glob("*-ki.*"))
    assert agent.toolbox.stats.gesprochen == []


@nur_mit_sh
def test_what_is_missing_is_said(settings, bereit, monkeypatch) -> None:  # noqa: F811
    agent = _agent(settings, "aquaticy/standard")
    fehlt = links(agent, "audio").ask("Hallo", stream=False).answer
    assert fehlt == ("Installiere zuerst ein Modell zum Sprechen. Öffne dafür im Modell-Menü unten "
                     "im Chat „Sprechen und Zuhören“.")
    assert "create_audio" not in {s["function"]["name"] for s in bilder_chat.schemas(settings)}
    monkeypatch.setattr(bereit.vorbereitung, "zustand", lambda: {
        "laeuft": True, "art": "stimme", "modell": SUPERTONIC})
    assert links(agent, "audio").ask("Hallo", stream=False).answer == (
        "Aquaticy installiert gerade Supertonic 3. Frag mich danach noch einmal.")
    monkeypatch.setenv(unsloth_setup.SCHALTER, "0")
    assert "abgeschaltet" in links(agent, "audio").ask("Hallo", stream=False).answer


# -- Ausliefern und anzeigen ------------------------------------------------------------------


def test_the_browser_plays_it_in_pieces(client, web_settings) -> None:  # noqa: F811
    from http.client import HTTPConnection

    web_settings.data_dir.mkdir(parents=True, exist_ok=True)
    kennung, _ = media.save_ai_media(web_settings.data_dir, wav(), "audio/wav")
    for bereich, status in (("", 200), ("bytes=0-3", 206), ("bytes=9999999-", 416)):
        verbindung = HTTPConnection("127.0.0.1", client.port, timeout=10)
        verbindung.request("GET", f"/api/media?id={kennung}", headers={"Range": bereich}
                           if bereich else {})
        antwort = verbindung.getresponse()
        inhalt = antwort.read()
        verbindung.close()
        assert (antwort.status, antwort.getheader("Content-Type")) == (status, "audio/wav")
        assert inhalt[:4] == (b"RIFF" if status != 416 else b"")


@pytest.fixture(scope="module")
def offen():
    with browser() as eins:
        yield eins


@pytest.mark.parametrize("sprache", ["de", "en"])
def test_the_chat_shows_a_player(offen, sprache) -> None:
    ton = {"kind": "erstellt", "media_id": f"1767000000001-{'a' * 16}-ki.mp3",
           "mime_type": "audio/mpeg", "title": "Der Fuchs (Supertonic 3, Frau 1)",
           "caption": "Es war einmal ein Fuchs."}
    melden = {"type": "bild", "art": "audio"}
    strom = "".join(f"data: {json.dumps(e)}\n\n" for e in (
        {"type": "chat", "session_id": "c1"},
        {**melden, "phase": "start", "modell": "Supertonic 3", "detail": "Es war einmal"},
        {**melden, "phase": "sprechen", "geladen": 1, "gesamt": 4},
        {**melden, "phase": "fertig", "modell": "Supertonic 3", "media_id": ton["media_id"]},
        {"type": "chunk", "text": FERTIG}, {"type": "done", "visuals": [ton]}))
    from tests.test_v2100_web import MITLESEN

    with seite(offen, {"/api/unsloth": stand(stimme=SUPERTONIC, da=(SUPERTONIC,))},
               vorher=MITLESEN) as pg:
        pg.evaluate(f"setSprache('{sprache}')")
        pg.route("**/api/chat", lambda route: route.fulfill(
            status=200, content_type="text/event-stream", body=strom))
        pg.click("#punkt-audio")
        pg.click("#input")
        pg.keyboard.type("Hallo")
        pg.wait_for_function("() => document.querySelector('#model-art').textContent === 'Audio'")
        assert "Supertonic 3" in pg.inner_text("#btn-model")
        pg.keyboard.press("Enter")
        pg.wait_for_selector(".result-card.erstellt audio", state="attached")
        texte = pg.evaluate("window.__texte")
        assert any(("spricht Teil 2 von 4" if sprache == "de" else "speaks part 2 of 4") in t
                   for t in texte)
        player = pg.locator(".result-card audio")
        assert player.get_attribute("src") == f"/api/media?id={ton['media_id']}"
        assert player.get_attribute("controls") is not None
        assert pg.get_attribute(".holen", "download") == "aquaticy-audio.mp3"
        assert "Der Fuchs (Supertonic 3, Frau 1)" in pg.inner_text(".result-card.erstellt")


def test_the_terminal_and_the_server_know_it(settings, tmp_path, monkeypatch, capsys) -> None:
    from types import SimpleNamespace

    from aquaticy import cli

    monkeypatch.chdir(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    kennung, _ = media.save_ai_media(settings.data_dir, wav(), "audio/wav")
    cli._erstelltes_ablegen(SimpleNamespace(settings=settings), SimpleNamespace(
        visuals=[{"kind": "erstellt", "media_id": kennung}]))
    assert "Audio: exports/aquaticy-audio.wav" in capsys.readouterr().out
    # 21.3.4: Den Befehl gibt es nicht mehr. Wer ihn noch tippt, liest, wie es jetzt geht.
    assert "links auf „Audio“" in plugins.weggefallen("sprache")
    assert "“Audio” on the left" in plugins.weggefallen("speech", True)


def test_a_coworker_makes_no_media() -> None:
    from aquaticy.tools import MEDIEN_WERKZEUGE

    assert set(bilder_chat.WERKZEUGE) == set(MEDIEN_WERKZEUGE) <= coworker.FORBIDDEN


def test_standard_and_max_ask_no_model_for_the_memory(settings, monkeypatch) -> None:
    """Fund der echten Probe: Nach "Audio: ... suchen wir den Fuchs" stand eine rote Zeile von
    LiteLLM im Terminal. Das Gedaechtnis hatte im Hintergrund "aquaticy/standard" gerufen.
    """
    gerufen: list[Any] = []
    monkeypatch.setattr(memory_auto, "schedule_learning", gerufen.append)
    settings.memory_enabled = True
    assert memory_auto.cloud_model(settings), "ein Sprachmodell in der Cloud lernt mit"
    for modell in ("aquaticy/standard", "aquaticy/max"):
        settings.model = modell
        assert memory_auto.cloud_model(settings) is False
        Agent(settings, cache=None).ask("Ich arbeite als Koch.", stream=False)
    assert not gerufen

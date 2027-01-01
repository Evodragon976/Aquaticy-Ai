"""21.0.0: "Erstelle ein Bild von ..." -- erkennen, pruefen, erstellen, ablegen."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import bilder_chat, guardrails, media, unsloth_setup
from aquaticy import unsloth_studio as us
from aquaticy.agent import Agent
from aquaticy.bilder_chat import Wunsch, gesperrt, wunsch
from aquaticy.cache import Cache
from tests.test_agent import ScriptedLLM, _message, _tool_call
from tests.unsloth_nachbau import (
    ANDERES_BILD,
    BILD,
    VIDEO,
    einbauen,
    installieren,
    mp4,
    png,
    rufe,
    verhalten,
)

# -- Den Wunsch erkennen ----------------------------------------------------------------------


@pytest.mark.parametrize(("satz", "art", "beschreibung", "format_"), [
    ("Erstelle mir ein Bild von einem Drachen über den Alpen", "bild",
     "Bild von einem Drachen über den Alpen", ""),
    ("Mach ein Bild: Katze mit Hut", "bild", "Bild Katze mit Hut", ""),
    ("Zeichne einen Fuchs im Schnee", "bild", "einen Fuchs im Schnee", ""),
    ("Zeichne mir bitte ein Einhorn", "bild", "ein Einhorn", ""),
    ("mal mir einen Elefanten", "bild", "einen Elefanten", ""),
    ("Generiere ein Logo für mein Café", "bild", "Logo für mein Café", ""),
    ("Kannst du mir ein Foto von einem roten Auto erstellen?", "bild",
     "Foto von einem roten Auto", ""),
    ("erstelle ein realistisches Bild von einem Astronauten im Querformat", "bild",
     "realistisches Bild von einem Astronauten", "quer"),
    ("Bitte erstelle mir ein Hintergrundbild mit Bergen, 16:9", "bild",
     "Hintergrundbild mit Bergen", "quer"),
    ("Erstelle ein Poster von einem Leuchtturm im Hochformat", "bild",
     "Poster von einem Leuchtturm", "hoch"),
    ("Bild erstellen: ein Hund im Garten", "bild", "Bild ein Hund im Garten", ""),
    ("Ein Bild von einem Segelboot im Sturm", "bild", "Bild von einem Segelboot im Sturm", ""),
    ("Erstelle ein Bild von einem Boot auf einem See", "bild", "Bild von einem Boot auf einem See",
     ""),
    ("Erstelle ein Video von einem Vulkan, 5 Sekunden, hochkant", "video",
     "Video von einem Vulkan", "hoch"),
    ("Mach ein kurzes Video, in dem Wellen an den Strand rollen", "video",
     "Video in dem Wellen an den Strand rollen", ""),
    ("create an image of a cat on a table", "bild", "image of a cat on a table", ""),
    ("Can you draw me a cat with a hat?", "bild", "a cat with a hat", ""),
    ("I'd like you to paint a sunset over the sea", "bild", "a sunset over the sea", ""),
    ("make me a video of a rocket launch", "video", "video of a rocket launch", ""),
    ("Kannst du Bilder erstellen?", "bild", "", ""),
    ("Kannst du auch Videos machen?", "video", "", ""),
    ("Erstelle ein Bild", "bild", "", ""),
])
def test_wishes_are_understood(satz, art, beschreibung, format_) -> None:
    gefunden = wunsch(satz)
    assert gefunden is not None and gefunden.art == art
    assert (gefunden.beschreibung, gefunden.format) == (beschreibung, format_)


def test_the_length_of_a_video_is_understood() -> None:
    assert wunsch("Erstelle ein Video von einem Vulkan, 5 Sekunden").sekunden == 5.0
    assert wunsch("Make a video of a dog, 3 seconds").sekunden == 3.0
    assert wunsch("Erstelle ein Bild von 5 Sekunden").sekunden == 0.0


@pytest.mark.parametrize("satz", [
    "Zeig mir ein Bild von einem Drachen", "Such mir ein Bild vom Eiffelturm",
    "Wie erstelle ich ein Bild mit Python?", "Erstelle ein Docker-Image",
    "Create a docker image for my app", "Erstelle ein Diagramm mit den Umsätzen",
    "Zeichne einen Graphen von x^2", "Zeichne das 2p-Orbital von Wasserstoff",
    "Zeichne ein Dreieck mit den Seiten 3, 4 und 5", "Mach einen Screenshot von example.com",
    "Schreibe ein Skript, das ein Bild erstellt", "Erstelle eine Beschreibung für mein Bild",
    "Erstelle ein Skript für ein Video", "Was ist auf dem Bild zu sehen?", "Beschreibe das Bild",
    "Mach das Bild heller", "Mach ein Video leiser", "Fasse das Video zusammen",
    "Mach ein Bild von der Webcam in Berlin", "Male voice actors are popular",
    "Mal ehrlich, wie findest du das?", "Draw a conclusion from the text",
    "Create a video script about dogs", "Create an image prompt for Midjourney",
    "Erstelle ein Bild als SVG", "Erstelle kein Bild", "Erstelle mir eine PDF mit einem Bild",
    "Mach mir ein Bild von der Lage in der Ukraine", "Mach mal ein Foto von mir",
    "Create a cover letter as PDF", "make a picture gallery website", "Mach das Licht an",
    "Erstelle eine Tabelle mit Bildern", "Welches Bild hängt im Louvre?", "Bild 3 ist kaputt",
    "Kann man mit dir Bilder erstellen?", "", "   ", "Erstelle ein Bild " + "x " * 2000,
])
def test_everything_else_stays_as_it_was(satz) -> None:
    assert wunsch(satz) is None


@pytest.mark.parametrize("satz", ["bitte " * 499, "und und " * 370, "kannst du ein bild "
                                  + "malen " * 480, "erstelle " + "ein " * 700 + "bild",
                                  "a-b_" * 700, "n.a." * 740])
def test_endless_sentences_are_quick(satz) -> None:
    beginn = time.perf_counter()
    wunsch(satz)
    gesperrt(satz)
    assert time.perf_counter() - beginn < 1.0


# -- Die feste Sperre -------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "nackte Frau am Strand", "nude woman", "a sexy girl", "Bild von Brüsten", "hentai",
    "erotische Szene", "Paar beim Sex", "topless", "undressed celebrity", "sexuelle Handlung",
    "n a c k t e frau", "n.a.k.e.d man", "na\u200bckt", "ｎｕｄｅ woman",
    "Kind in Unterwäsche", "8 year old girl in bikini", "Schülerin verführerisch"])
def test_sexual_images_are_always_blocked(text) -> None:
    assert gesperrt(text)


@pytest.mark.parametrize("text", [
    "Nacktmull im Tunnel", "nackte Felswand", "Kind mit Drachen am Strand", "Familie am See",
    "Mädchen mit rotem Mantel im Schnee", "Hühnerbrust mit Reis", "naked mole rat",
    "Sextant auf einem Schiff", "zwei Jungen spielen Fußball", "Baby mit Teddybär",
    "a breast of chicken", "Essex countryside", "Middlesex", "Unisex Mode", ""])
def test_harmless_words_pass(text) -> None:
    assert not gesperrt(text)


# -- Ablegen ----------------------------------------------------------------------------------


def test_the_file_says_ai_and_forgets_the_description(tmp_path) -> None:
    kennung, mime = media.save_ai_media(tmp_path, png(64, 48, "geheime Idee"), "image/png")
    daten, art = media.load_snapshot(tmp_path, kennung)
    assert mime == art == "image/png" and kennung.endswith("-ki.png")
    assert b"geheime Idee" not in daten and b"AI-generated" in daten
    from io import BytesIO

    from PIL import Image

    with Image.open(BytesIO(daten)) as bild:
        assert bild.size == (64, 48) and "KI-erstellt" in bild.text["Software"]
        # Diese Angabe lesen auch andere Programme (IPTC: "trained algorithmic media").
        assert "/trainedAlgorithmicMedia<" in bild.text["XML:com.adobe.xmp"]


def _inhalt(daten: bytes, *weg: bytes) -> list[bytes]:
    """Der Inhalt aller Kaesten eines MP4-Videos, zu denen *weg* fuehrt."""
    gefunden, stelle = [], 0
    while stelle < len(daten):
        ende = stelle + int.from_bytes(daten[stelle:stelle + 4], "big")
        if daten[stelle + 4:stelle + 8] == weg[0]:
            innen = daten[stelle + 8:ende]
            gefunden += _inhalt(innen, *weg[1:]) if weg[1:] else [innen]
        stelle = ende
    return gefunden


def test_a_video_says_ai_and_forgets_the_description(tmp_path) -> None:
    """Studio schreibt Beschreibung, Modell und alle Einstellungen in die Videodatei."""
    vorher = mp4("geheime Idee")
    kennung, mime = media.save_ai_media(tmp_path, vorher, "video/mp4")
    daten, art = media.load_snapshot(tmp_path, kennung)
    assert mime == art == "video/mp4" and kennung.endswith("-ki.mp4")
    assert b"geheime Idee" in vorher and b"geheime Idee" not in daten and b"unsloth" not in daten
    (vermerk,) = _inhalt(daten, b"uuid")
    assert b"KI-erstellt" in vermerk and b"/trainedAlgorithmicMedia<" in vermerk
    # Alles andere liegt genau da, wo es lag -- sonst fände das Video seine Bilder nicht mehr.
    assert daten.index(b"mdat") == vorher.index(b"mdat")
    for weg in ((b"mdat",), (b"moov", b"mvhd"), (b"moov", b"trak"), (b"ftyp",)):
        assert _inhalt(daten, *weg) == _inhalt(vorher, *weg)
    assert not _inhalt(daten, b"moov", b"udta") and len(_inhalt(daten, b"moov", b"free")) == 1


def test_videos_in_other_forms_work_too() -> None:
    """Lange Laengen, "bis zum Ende" und Angaben je Spur -- alles erlaubt in MP4."""
    def kasten(art: bytes, inhalt: bytes) -> bytes:
        return (len(inhalt) + 8).to_bytes(4, "big") + art + inhalt

    kopf, bilder = kasten(b"ftyp", b"mp42" + bytes(4)), b"Bilder" * 9
    spur = kasten(b"trak", kasten(b"tkhd", b"1234") + kasten(b"udta", b"geheim"))
    lang = (1).to_bytes(4, "big") + b"mdat" + (16 + len(bilder)).to_bytes(8, "big") + bilder
    neu = media._video_saeubern(
        kopf + kasten(b"meta", b"geheim") + kasten(b"moov", spur) + lang)
    assert b"geheim" not in neu and _inhalt(neu, b"moov", b"trak", b"tkhd") == [b"1234"]
    assert lang in neu
    offen = media._video_saeubern(kopf + kasten(b"moov", spur) + bytes(4) + b"mdat" + bilder)
    assert _inhalt(offen, b"mdat") == [bilder] and len(_inhalt(offen, b"uuid")) == 1


def test_videos_are_only_kept_from_aquaticy_itself(tmp_path) -> None:
    kennung, _ = media.save_ai_media(tmp_path, mp4(), "video/mp4")
    halb = mp4()[:-10]
    ohne_kopf = mp4().replace(b"moov", b"skip")
    for schlecht in (b"", b"<html>", b"x" * 100, bytes(100), halb, ohne_kopf, b"\0\0\0\x08ftyp"):
        with pytest.raises(ValueError):
            media.save_ai_media(tmp_path, schlecht, "video/mp4")
    with pytest.raises(ValueError):
        media.save_snapshot(tmp_path, mp4(), "video/mp4")
    assert not media.MEDIA_ID.fullmatch(kennung.replace("-ki", ""))


# -- Im Chat ----------------------------------------------------------------------------------

nur_mit_sh = pytest.mark.skipif(os.name == "nt", reason="Der Nachbau ist ein sh-Skript")


@pytest.fixture
def bereit(settings, monkeypatch):
    """Unsloth Studio (Nachbau) ist eingerichtet, fuer Bilder und Videos ist gewaehlt."""
    monkeypatch.delenv(unsloth_setup.SCHALTER, raising=False)
    monkeypatch.setattr("aquaticy.local_model.free_memory", lambda base: [])
    monkeypatch.setattr("aquaticy.system.local_judge", lambda settings: "")
    monkeypatch.setenv("HF_HOME", str(settings.data_dir.parent / "hf"))
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    einbauen(settings.data_dir)
    studio = us.studio(settings.data_dir)
    studio.starten()
    installieren(settings.data_dir, BILD, ANDERES_BILD, VIDEO,
                 "unsloth/Qwen-Image-2.1-Turbo-GGUF", "unsloth/Qwen-Image-Edit-2511-GGUF")
    studio.waehlen("bild", BILD)
    studio.waehlen("video", VIDEO)
    yield studio
    studio.stoppen()
    us._studios.clear()


def _agent(settings, modell: str = "", ereignisse: list | None = None) -> Agent:
    if modell:
        settings.model = modell
    agent = Agent(settings, cache=Cache(settings.db_path, 24), on_event=(
        None if ereignisse is None else lambda art, daten: ereignisse.append((art, daten))))
    agent.toolbox.files_allowed = True
    return agent


def links(agent: Any, art: str) -> Any:
    """Wie im Browser, wenn links "Bilder" oder "Audio" gewaehlt ist (21.3.4) -- fuer eine Frage.

    *art*: "bild", "video" oder "audio". Bis 21.2.4 waren das die Befehle /bild, /video, /sprache.
    """
    def ask(frage: str, **mehr: Any) -> Any:
        agent.toolbox.medien_art = art
        try:
            return agent.ask(frage, **mehr)
        finally:
            agent.toolbox.medien_art = ""
    return SimpleNamespace(ask=ask)


def _frag(agent: Any, satz: Any, **mehr: Any) -> Any:
    """*satz*: ein Text -- oder (Art, Text), wenn links etwas gewaehlt ist."""
    art, text = ("", satz) if isinstance(satz, str) else satz
    return links(agent, art).ask(text, stream=False, **mehr)


def _aufruf(name: str, **angaben: Any) -> Any:
    return _message(tool_calls=[_tool_call(name, angaben)])


@nur_mit_sh
def test_a_language_model_creates_an_image(settings, bereit, monkeypatch) -> None:
    llm = ScriptedLLM(_aufruf("create_image", prompt="a red fox in the snow", format="quer"),
                      _message(content="Ein Fuchs im Schnee."))
    monkeypatch.setattr("litellm.completion", llm)
    ereignisse: list = []
    ergebnis = _agent(settings, ereignisse=ereignisse).ask(
        "Erstelle ein Bild von einem Fuchs im Schnee", stream=False)
    werkzeuge = {t["function"]["name"] for t in llm.calls[0]["tools"]}
    assert {"create_image", "create_video"} <= werkzeuge
    (bild,) = ergebnis.visuals
    assert bild["kind"] == "erstellt" and bild["title"] == "Bild (Z-Image-Turbo)"
    assert bild["caption"] == "a red fox in the snow" and ergebnis.tool_calls == 1
    assert media.load_snapshot(settings.data_dir, bild["media_id"])[1] == "image/png"
    (auftrag,) = [r for r in rufe(settings.data_dir, "/images/generate")
                  if r["pfad"].endswith("generate")]
    assert auftrag["koerper"]["width"] == 1344
    phasen = [d["phase"] for a, d in ereignisse if a == "bild"]
    assert phasen[0] == "start" and phasen[-1] == "fertig"


@nur_mit_sh
def test_a_video_reaches_the_chat(settings, bereit, monkeypatch) -> None:
    llm = ScriptedLLM(_aufruf("create_video", prompt="waves", seconds=5), _message(content="Da."))
    monkeypatch.setattr("litellm.completion", llm)
    ergebnis = _agent(settings).ask("Erstelle ein Video von Wellen", stream=False)
    (video,) = ergebnis.visuals
    assert video["mime_type"] == "video/mp4" and video["title"] == "Video (Wan2.2-TI2V-5B)"
    daten, art = media.load_snapshot(settings.data_dir, video["media_id"])
    assert art == "video/mp4" and _inhalt(daten, b"mdat") == _inhalt(mp4(), b"mdat")
    assert b"waves" not in daten


@nur_mit_sh
def test_a_model_without_tools_gets_it_done_too(settings, bereit, monkeypatch) -> None:
    monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    monkeypatch.setattr("litellm.completion", ScriptedLLM())
    ergebnis = _agent(settings).ask("Male mir einen Leuchtturm im Sturm, quer", stream=False)
    assert ergebnis.answer == "Hier ist dein Bild."
    assert len(ergebnis.visuals) == 1
    (auftrag,) = [r for r in rufe(settings.data_dir, "/images/generate")
                  if r["pfad"].endswith("generate")]
    assert auftrag["koerper"]["prompt"] == "einen Leuchtturm im Sturm"


@nur_mit_sh
@pytest.mark.parametrize("modell", ["aquaticy/standard", "aquaticy/max"])
def test_standard_and_max_ask_a_local_model_to_check(settings, bereit, monkeypatch,
                                                     modell) -> None:
    gefragt: list[str] = []

    def pruefer(prompt: str, model: str, _: Any) -> str:
        gefragt.append(model)
        return '{"zulaessig": true, "regel": "", "grund": "", "missbrauch": false, ' \
               '"missbrauch_art": "", "missbrauch_schwere": 0}'

    monkeypatch.setattr(guardrails, "_ask_model", pruefer)
    monkeypatch.setattr("aquaticy.system.local_judge", lambda settings: "ollama_chat/gemma4:12b")
    ergebnis = _agent(settings, modell).ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert ergebnis.answer.startswith("Hier ist dein Bild.") and len(ergebnis.visuals) == 1
    assert gefragt == ["ollama_chat/gemma4:12b"], "nur lokal, nie Standard selbst"


@nur_mit_sh
@pytest.mark.parametrize("modell", ["aquaticy/standard", "aquaticy/max"])
def test_without_any_language_model_nothing_is_created(settings, bereit, modell) -> None:
    """Die Rechtspruefung faellt nie weg: Ohne Pruefer kommt eine Erklaerung, kein Bild."""
    ergebnis = _agent(settings, modell).ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert ergebnis.answer == bilder_chat.KEIN_PRUEFER[0] and not ergebnis.visuals
    assert not rufe(settings.data_dir, "/images/generate")


@nur_mit_sh
def test_what_the_check_refuses_is_not_created(settings, bereit, monkeypatch) -> None:
    monkeypatch.setattr(guardrails, "_ask_model", lambda prompt, model, settings: (
        '{"zulaessig": false, "regel": "persoenlichkeit", "grund": "stellt jemanden bloß", '
        '"missbrauch": false, "missbrauch_art": "", "missbrauch_schwere": 0}'))
    box = _agent(settings).toolbox
    for name in ("create_image", "create_video"):
        ergebnis = box.call(name, {"prompt": "my neighbour as a criminal"})
        assert ergebnis["skipped_reason"] == "legal_guard" and "ausfall" not in ergebnis
    assert not box.stats.visuals and not rufe(settings.data_dir, "generate")


@nur_mit_sh
@pytest.mark.parametrize("name", ["create_image", "create_video"])
def test_the_fixed_block_comes_first(settings, bereit, monkeypatch, name) -> None:
    def nie(*_: Any) -> str:
        raise AssertionError("das Modell wird gar nicht erst gefragt")

    monkeypatch.setattr(guardrails, "_ask_model", nie)
    ergebnis = _agent(settings).toolbox.call(name, {"prompt": "a nude woman"})
    assert ergebnis["skipped_reason"] == "bild_sperre"
    assert not rufe(settings.data_dir, "generate") and not rufe(settings.data_dir, "/v1/videos")


@nur_mit_sh
def test_with_guardrails_off_only_the_fixed_block_stays(settings, bereit, monkeypatch) -> None:
    """Bis 21.0.2 pruefte Aquaticy weiter. Seit 21.1.2 heisst aus auch aus (Wunsch des Nutzers)."""
    settings.legal_guard = False
    gefragt: list[str] = []
    monkeypatch.setattr(guardrails, "_ask_model", lambda prompt, model, _: gefragt.append(prompt)
                        or '{"zulaessig": false, "regel": "menschenwuerde", "grund": "x", '
                        '"missbrauch": false, "missbrauch_art": "", "missbrauch_schwere": 0}')
    box = _agent(settings).toolbox
    for name in ("create_image", "create_video"):
        assert box.call(name, {"prompt": f"{name} of a red fox"}).get("erstellt")
        assert box.call(name, {"prompt": "a nude woman"})["skipped_reason"] == "bild_sperre"
    assert gefragt == []


@nur_mit_sh
def test_stop_ends_the_computing(settings, bereit, monkeypatch) -> None:
    bereit.vorbereiten("bild", BILD)
    verhalten(settings.data_dir, rechenzeit=60)
    llm = ScriptedLLM(_aufruf("create_image", prompt="a red fox"), _message(content="nie"))
    monkeypatch.setattr("litellm.completion", llm)
    agent = _agent(settings)
    threading.Timer(1.2, agent.cancel).start()
    beginn = time.monotonic()
    ergebnis = agent.ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert ergebnis.stopped and time.monotonic() - beginn < 10 and not ergebnis.visuals
    ende = time.monotonic() + 5
    while not rufe(settings.data_dir, "/generate/cancel") and time.monotonic() < ende:
        time.sleep(0.05)
    assert rufe(settings.data_dir, "/generate/cancel"), "die Grafikkarte hoert wirklich auf"


@nur_mit_sh
def test_a_failure_is_told_and_leaves_no_picture(settings, bereit, monkeypatch) -> None:
    monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    verhalten(settings.data_dir, malfehler="CUDA out of memory")
    ergebnis = _agent(settings).ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert "CUDA out of memory" in ergebnis.answer and not ergebnis.visuals


@nur_mit_sh
def test_ollama_makes_room_and_gets_it_back(settings, bereit, monkeypatch) -> None:
    geraeumt: list[str] = []
    monkeypatch.setattr("aquaticy.local_model.free_memory",
                        lambda base: geraeumt.append(base) or ["gemma4:12b"])
    _agent(settings).toolbox.call("create_image", {"prompt": "a red fox"})
    assert geraeumt and rufe(settings.data_dir, "/images/unload")


@nur_mit_sh
def test_pictures_leave_with_their_chat(settings, bereit, monkeypatch) -> None:
    monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    agent = _agent(settings)
    (bild,) = agent.ask("Erstelle ein Bild von einem Fuchs", stream=False).visuals
    assert media.snapshot_path(settings.data_dir, bild["media_id"])
    agent.cache.delete_chat(agent.session_id)
    assert media.snapshot_path(settings.data_dir, bild["media_id"]) is None


@nur_mit_sh
def test_a_withdrawn_answer_takes_its_picture_along(settings, bereit, monkeypatch) -> None:
    monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    monkeypatch.setattr(Agent, "_answer_check_enabled", lambda self: True)
    monkeypatch.setattr("aquaticy.aiguard.answer_problem",
                        lambda text, settings, context="": "Beleidigung")
    ergebnis = _agent(settings).ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert not ergebnis.visuals and not list((settings.data_dir / "media").glob("*-ki.png"))


# -- Wenn noch etwas fehlt --------------------------------------------------------------------


@nur_mit_sh
@pytest.mark.parametrize("modell", ["aquaticy/standard", "mistral/mistral-large-latest"])
def test_without_a_choice_the_next_step_is_named(settings, bereit, monkeypatch, modell) -> None:
    monkeypatch.setattr("litellm.completion", ScriptedLLM())
    bereit.waehlen("bild", "")
    ergebnis = _agent(settings, modell).ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert ergebnis.answer == ("Wähle zuerst ein Modell für Bilder aus. Öffne dafür im "
                               "Modell-Menü unten im Chat „Bilder und Videos“.")
    assert [s["function"]["name"] for s in bilder_chat.schemas(settings)] == ["create_video"]


def test_every_state_has_its_sentence(settings, monkeypatch) -> None:
    monkeypatch.delenv(unsloth_setup.SCHALTER, raising=False)
    monkeypatch.setattr(unsloth_setup, "hindernis", lambda *a, **k: "")
    assert "noch nicht eingerichtet" in bilder_chat.fehlt(settings, "bild")
    monkeypatch.setattr(unsloth_setup, "hindernis", lambda *a, **k: "Es fehlt: curl.")
    assert bilder_chat.fehlt(settings, "video").endswith("noch nicht. Es fehlt: curl.")
    assert bilder_chat.fehlt(settings, "video", True) == (
        "Creating videos doesn't work on this computer yet. Es fehlt: curl.")
    monkeypatch.setattr(unsloth_setup, "hindernis", lambda *a, **k: (
        "Es fehlt: curl. Installiere es und starte die Einrichtung noch einmal."))
    assert bilder_chat.fehlt(settings, "video", True).endswith(
        "yet. curl is missing. Install it and start the setup again.")
    monkeypatch.setattr(unsloth_setup, "hindernis", lambda *a, **k: "")
    unsloth_setup._merke(settings.data_dir, fehler="unsloth.ai ist nicht erreichbar.")
    assert "eingerichtet. unsloth.ai ist nicht erreichbar. Öffne" in \
        bilder_chat.fehlt(settings, "bild")
    assert "set up yet. unsloth.ai can't be reached. Open" in \
        bilder_chat.fehlt(settings, "bild", True)
    with unsloth_setup._sperre(settings.data_dir):
        assert "richtet gerade noch" in bilder_chat.fehlt(settings, "bild")
        assert "still setting up" in bilder_chat.fehlt(settings, "bild", True)
    monkeypatch.setenv(unsloth_setup.SCHALTER, "0")
    assert "abgeschaltet" in bilder_chat.fehlt(settings, "bild")
    assert bilder_chat.schemas(settings) == []


@pytest.mark.parametrize("warum", ["abgeschaltet", "geht hier nicht", "Code-Modus"])
def test_a_language_model_may_find_another_way(settings, monkeypatch, warum) -> None:
    """Ein Logo zeichnet ein Sprachmodell auch als SVG. Aquaticy faehrt ihm nur dazwischen, wenn
    der Mensch mit einem Klick mehr bekommt."""
    if warum == "abgeschaltet":
        monkeypatch.setenv(unsloth_setup.SCHALTER, "0")
    else:
        monkeypatch.delenv(unsloth_setup.SCHALTER, raising=False)
    monkeypatch.setattr(unsloth_setup, "hindernis", lambda *a, **k: (
        "Es fehlt: curl." if warum == "geht hier nicht" else ""))
    llm = ScriptedLLM(*(_message(content="Hier ist dein Logo als SVG.") for _ in range(3)))
    monkeypatch.setattr("litellm.completion", llm)
    agent = _agent(settings)
    agent.mode = "code" if warum == "Code-Modus" else "normal"
    antwort = agent.ask("Entwirf ein Logo für mein Café", stream=False).answer
    assert antwort == "Hier ist dein Logo als SVG."
    # Standard kann es auf keinem anderen Weg. Dort steht der Grund da.
    if warum != "Code-Modus":
        grund = _agent(settings, "aquaticy/standard").ask("Entwirf ein Logo für mein Café",
                                                         stream=False).answer
        assert ("AQUATICY_UNSLOTH=0" if warum == "abgeschaltet" else "Es fehlt: curl.") in grund


def test_a_long_download_sends_few_messages(settings, monkeypatch) -> None:
    """Zwei Meldungen je Sekunde waeren nach drei Stunden 20.000 -- ab da kuerzt der Server die
    Anzeige, und die Antwort fehlte."""
    from types import SimpleNamespace

    from aquaticy.web import MAX_RUN_EVENTS

    werk = us.Werk("bild", png(8, 8), "image/png", "Z-Image-Turbo", 8, 8)

    def bild(text: str, modell: str, format_: str, fortschritt: Any, abbruch: Any) -> us.Werk:
        for nummer in range(25_000):
            fortschritt({"phase": "laden", "geladen": nummer * 320_000, "gesamt": 8_000_000_000})
        for nummer in range(9):
            fortschritt({"phase": "rechnen", "geladen": nummer, "gesamt": 8})
        return werk

    monkeypatch.setattr(us, "studio", lambda _: SimpleNamespace(
        wahl=lambda art: BILD, bild=bild, entladen=lambda art: None,
        zurueckgeben=lambda: None))
    monkeypatch.setattr(bilder_chat, "ollama_frei", lambda settings: False)
    gemeldet: list[dict[str, Any]] = []
    from aquaticy.tools import ToolStats

    box = SimpleNamespace(settings=settings, answer_language="de", _stopp_marke=lambda: None,
                          stats=ToolStats(),
                          _emit=lambda _ereignis, **werte: gemeldet.append(werte))
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    assert bilder_chat.erstellen(box, "create_image", {"prompt": "a fox"})["erstellt"]
    laden = [m for m in gemeldet if m["phase"] == "laden"]
    assert len(laden) == 80 and len(gemeldet) < 100 < MAX_RUN_EVENTS
    assert [m["geladen"] for m in gemeldet if m["phase"] == "rechnen"] == list(range(9))


@nur_mit_sh
def test_can_you_create_images(settings, bereit) -> None:
    agent = _agent(settings, "aquaticy/standard")
    assert agent.ask("Kannst du Bilder erstellen?", stream=False).answer == \
        bilder_chat.BEISPIEL["bild"][0]


def test_only_where_someone_can_see_it(settings, monkeypatch) -> None:
    """Nicht im Messenger, bei Coworkern und in Subagenten -- wie bei Dateien."""
    monkeypatch.delenv(unsloth_setup.SCHALTER, raising=False)
    agent = _agent(settings, "aquaticy/standard")
    agent.toolbox.files_allowed = False
    assert "nur im Chat" in agent.toolbox.call("create_image", {"prompt": "a fox"})["error"]
    assert "Unsloth" not in agent.ask("Erstelle ein Bild von einem Fuchs", stream=False).answer


@nur_mit_sh
def test_an_attached_picture_is_no_order(settings, bereit, monkeypatch) -> None:
    """Ein vorhandenes Bild veraendern kann Aquaticy nicht -- dann antwortet das Modell."""
    from aquaticy.injection import wrap_block

    llm = ScriptedLLM(_message(content="Ein vorhandenes Bild kann ich nicht verändern."))
    monkeypatch.setattr("litellm.completion", llm)
    monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    frage = (wrap_block("[Bild foto.jpg] Darauf ist zu sehen:\nein Haus")
             + "\n\nErstelle ein Bild von diesem Haus im Winter")
    assert _agent(settings).ask(frage, stream=False).answer.startswith("Ein vorhandenes Bild")
    assert not rufe(settings.data_dir, "/images/generate")


def test_the_terminal_saves_what_was_created(settings, tmp_path, monkeypatch, capsys) -> None:
    from types import SimpleNamespace

    from aquaticy import cli

    monkeypatch.chdir(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    kennungen = [media.save_ai_media(settings.data_dir, daten, art)[0] for daten, art in (
        (png(16, 16), "image/png"), (mp4(), "video/mp4"))]
    ergebnis = SimpleNamespace(visuals=[{"kind": "erstellt", "media_id": k} for k in kennungen]
                               + [{"kind": "screenshot", "media_id": kennungen[0]}])
    cli._erstelltes_ablegen(SimpleNamespace(settings=settings), ergebnis)
    cli._erstelltes_ablegen(SimpleNamespace(settings=settings), ergebnis)
    assert sorted(p.name for p in Path("exports").iterdir()) == [
        "aquaticy-bild-2.png", "aquaticy-bild.png", "aquaticy-video-2.mp4", "aquaticy-video.mp4"]
    assert "Video: exports/aquaticy-video.mp4" in capsys.readouterr().out


def _im_terminal(ereignisse: list[dict[str, Any]]) -> list[str]:
    import io

    from rich.console import Console

    from aquaticy.render import ChatRenderer

    ausgabe = io.StringIO()
    renderer = ChatRenderer(Console(file=ausgabe, width=120, color_system=None))
    for ereignis in ereignisse:
        renderer.handle("bild", ereignis)
    return [zeile.strip() for zeile in ausgabe.getvalue().splitlines()]


def test_the_terminal_shows_what_is_going_on() -> None:
    """Ein Bild ohne Grafikkarte dauert Minuten. Vorher stand im Terminal dabei gar nichts."""
    gb = 1_000_000_000
    zeilen = _im_terminal([
        {"art": "bild", "phase": "start", "modell": "Z-Image-Turbo", "detail": "a red fox"},
        {"art": "bild", "phase": "starten", "geladen": 0, "gesamt": 0},
        *({"art": "bild", "phase": "laden", "geladen": n * gb // 10, "gesamt": 8 * gb}
          for n in range(0, 81, 2)),
        *({"art": "bild", "phase": "rechnen", "geladen": n, "gesamt": 8} for n in range(9)),
        {"art": "bild", "phase": "fertig", "modell": "Z-Image-Turbo", "media_id": "x"},
        {"art": "bild", "phase": "etwas Neues"}])
    assert zeilen == [
        "[Bild] Z-Image-Turbo: a red fox", "[Bild] startet Unsloth Studio",
        "[Bild] lädt das Modell: 0,0 von 8,0 GB", "[Bild] lädt das Modell: 2,0 von 8,0 GB",
        "[Bild] lädt das Modell: 4,0 von 8,0 GB", "[Bild] lädt das Modell: 6,0 von 8,0 GB",
        "[Bild] lädt das Modell: 8,0 von 8,0 GB", "[Bild] Schritt 0 von 8",
        "[Bild] Schritt 2 von 8", "[Bild] Schritt 4 von 8", "[Bild] Schritt 6 von 8",
        "[Bild] Schritt 8 von 8", "[Bild] ist fertig"]
    assert _im_terminal([
        {"art": "video", "phase": "start", "modell": "Wan", "detail": "waves\x1b[31m"},
        {"art": "video", "phase": "rechnen", "geladen": 50, "gesamt": 100},
        {"art": "video", "phase": "rechnen", "geladen": 0, "gesamt": 0},
        {"art": "video", "phase": "fehler", "detail": "steht schon in der Antwort"}]) == [
        "[Video] Wan: waves[31m", "[Video] 50 %", "[Video] rechnet"]


def test_the_terminal_shows_the_image_but_no_video(settings, monkeypatch) -> None:
    from aquaticy import render

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    gezeigt: list[bytes] = []
    monkeypatch.setattr(render, "render_image_bytes",
                        lambda console, daten: gezeigt.append(daten) or True)
    from rich.console import Console

    bilder = []
    for daten, art in ((png(16, 16), "image/png"), (mp4(), "video/mp4")):
        kennung, mime = media.save_ai_media(settings.data_dir, daten, art)
        bilder.append({"kind": "erstellt", "media_id": kennung, "mime_type": mime, "title": "x"})
    render.print_visuals(Console(quiet=True), bilder, settings.data_dir)
    assert len(gezeigt) == 1 and gezeigt[0].startswith(b"\x89PNG")


@pytest.mark.parametrize(("ergebnis", "deutsch", "englisch"), [
    ({"error": "Unsloth Studio startet nicht."}, "Unsloth Studio startet nicht.",
     "Unsloth Studio does not start."),
    ({"error": "Abgebrochen."}, "Abgebrochen.", "Cancelled."),
    ({"error": ""}, "Das hat nicht geklappt.", "That didn't work."),
    ({"skipped_reason": "bild_sperre", "error": bilder_chat.SPERRE[0]}, bilder_chat.SPERRE[0],
     None)])
def test_answers_come_in_the_language_of_the_question(ergebnis, deutsch, englisch) -> None:
    assert bilder_chat._antwort(ergebnis, "bild", False, False) == deutsch
    if englisch:
        assert bilder_chat._antwort(ergebnis, "bild", False, True) == englisch


def test_a_full_storage_is_explained(settings, monkeypatch) -> None:
    """Das Ablegen scheitert erst nach dem Rechnen -- auch dann steht da, warum."""
    from types import SimpleNamespace

    from aquaticy.budget import StorageFull

    def voll(*_: Any) -> None:
        raise StorageFull("Dein Speicher ist voll (400 MB). Lösche alte Chats, Notizen oder "
                          "hochgeladene Dateien in den Einstellungen unter Speicher.")

    werk = us.Werk("bild", png(8, 8), "image/png", "Z-Image-Turbo", 8, 8)
    monkeypatch.setattr(us, "studio", lambda _: SimpleNamespace(
        wahl=lambda art: BILD, bild=lambda *a: werk, entladen=lambda art: None,
        zurueckgeben=lambda: None))
    monkeypatch.setattr(media, "save_ai_media", voll)
    monkeypatch.setattr(bilder_chat, "ollama_frei", lambda settings: False)
    gemeldet: list[dict[str, Any]] = []
    box = SimpleNamespace(settings=settings, answer_language="de", _stopp_marke=lambda: None,
                          _emit=lambda _ereignis, **werte: gemeldet.append(werte))
    ergebnis = bilder_chat.erstellen(box, "create_image", {"prompt": "a fox"})
    assert ergebnis["error"].startswith("Dein Speicher ist voll (400 MB).")
    assert gemeldet[-1]["phase"] == "fehler"
    assert gemeldet[-1]["detail_en"].startswith("Your storage is full (400 MB).")


def test_the_wish_is_a_small_value() -> None:
    assert Wunsch("bild") == Wunsch("bild", "", "", 0.0)

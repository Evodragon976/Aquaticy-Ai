"""21.1.4: Modelle installiert man in den Einstellungen. Der Chat laedt nie von selbst eines.

Vorher lud "/bild" ein ausgesuchtes Modell ohne Vorwarnung herunter, oft 12 GB, und die Auswahl im
Chat zeigte auch Modelle, die es auf dem Rechner gar nicht gab. Die Einstellungen selbst prueft
``tests/test_v2113_einstellungen.py`` im Browser.
"""

from __future__ import annotations

import json
import shutil
import time
from typing import Any

import pytest

from aquaticy import bilder_chat, web
from aquaticy import unsloth_studio as us
from aquaticy.agent import Agent
from aquaticy.unsloth_texte import englisch
from tests.seite import browser, seite
from tests.test_agent import ScriptedLLM, _message
from tests.test_v2100_bilder import _agent, bereit, nur_mit_sh  # noqa: F401
from tests.test_v2113_sprache import _da
from tests.unsloth_nachbau import (
    ANDERES_BILD,
    BILD,
    VIDEO,
    einbauen,
    installieren,
    modell_ordner,
    rufe,
    verhalten,
)
from tests.unsloth_stand import stand

TURBO, EDIT = "unsloth/Qwen-Image-2.1-Turbo-GGUF", "unsloth/Qwen-Image-Edit-2511-GGUF"


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    einbauen(tmp_path)
    eines = us.studio(tmp_path)
    eines.starten()
    yield eines
    eines.vorbereitung.abbrechen()
    eines.stoppen()
    us._studios.clear()


def _installiere(studio: us.Studio, art: str, modell: str) -> dict[str, Any]:
    studio.vorbereitung.starten(art, modell)
    ende = time.monotonic() + 20
    while (zustand := studio.vorbereitung.zustand())["laeuft"]:
        assert time.monotonic() < ende, zustand
        time.sleep(0.03)
    return zustand


# -- Installiert heisst: Es liegt auf der Platte ----------------------------------------------


@nur_mit_sh
def test_only_an_installed_model_becomes_the_standard(studio) -> None:
    assert studio.installiert("bild") == [] and not studio.da(BILD)
    with pytest.raises(us.StudioFehler, match="noch nicht installiert") as fehler:
        studio.waehlen("bild", BILD)
    assert fehler.value.en == "This model isn't installed yet."
    assert _installiere(studio, "bild", BILD)["fertig"]
    assert studio.da(BILD) and studio.installiert("bild") == [BILD]
    assert studio.standard("bild") == BILD, "das erste wird von selbst zum Standard"
    assert _installiere(studio, "bild", ANDERES_BILD)["fertig"]
    assert studio.standard("bild") == BILD and len(studio.installiert("bild")) == 2
    studio.waehlen("bild", ANDERES_BILD)
    assert studio.standard("bild") == ANDERES_BILD


@nur_mit_sh
def test_one_model_for_two_things(studio) -> None:
    """Qwen-Image 2.1 erstellt Bilder und bearbeitet sie auch."""
    _installiere(studio, "bild", BILD)
    _installiere(studio, "bearbeiten", TURBO)
    assert (studio.standard("bild"), studio.standard("bearbeiten")) == (BILD, TURBO)
    assert studio.installiert("bild") == [BILD, TURBO], "installiert ist es fuer beides"
    studio.loeschen("bild", BILD)
    studio.waehlen("bild", "")
    _installiere(studio, "bild", TURBO)
    assert studio.standard("bild") == TURBO and studio.standard("video") == ""


@nur_mit_sh
def test_a_file_that_is_gone_is_not_installed(studio, tmp_path) -> None:
    """Jemand raeumt seinen Ordner von Hugging Face auf. Vorher galt das Modell weiter als da."""
    _installiere(studio, "bild", BILD)
    shutil.rmtree(modell_ordner())
    assert not studio.da(BILD) and studio.standard("bild") == "" and studio.wahl("bild") == BILD
    _installiere(studio, "bild", BILD)
    assert studio.standard("bild") == BILD


@nur_mit_sh
def test_a_model_in_an_unknown_place_still_counts(studio, tmp_path, monkeypatch) -> None:
    """Legt Studio die Modelle woanders ab, sieht Aquaticy die Datei nie. Dann gilt, was es sich
    nach dem Laden gemerkt hat -- sonst liesse sich dort kein Modell mehr benutzen."""
    monkeypatch.setattr(us, "modell_ordner", lambda: tmp_path / "woanders")
    assert _installiere(studio, "bild", BILD)["fertig"]
    assert studio.da(BILD) and studio.standard("bild") == BILD
    monkeypatch.undo()
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    studio.entladen("bild")
    _installiere(studio, "bild", BILD)
    assert json.loads((tmp_path / "unsloth" / "verborgen.json").read_text()) == {"modelle": []}
    studio.loeschen("bild", BILD)
    assert not studio.da(BILD)


@nur_mit_sh
def test_a_failed_install_leaves_no_standard(studio, tmp_path) -> None:
    verhalten(tmp_path, ladefehler="CUDA out of memory")
    assert "Speicher reicht" in _installiere(studio, "bild", BILD)["fehler"]
    assert studio.installiert("bild") == [] and studio.wahl("bild") == ""


@nur_mit_sh
def test_a_voice_is_the_standard_after_the_install(studio) -> None:
    assert _installiere(studio, "stimme", "supertonic-3")["fertig"]
    assert studio.sprache.standard("stimme") == "supertonic-3"
    _installiere(studio, "stimme", "kokoro")
    assert studio.sprache.standard("stimme") == "supertonic-3", "das zweite kommt nur dazu"
    studio.sprache.waehlen("stimme", "")
    assert studio.sprache.standard("stimme") == "", "zurueck zur Stimme des Browsers"
    with pytest.raises(us.StudioFehler, match="noch nicht installiert"):
        studio.sprache.waehlen("gehoer", "parakeet-v3")


@nur_mit_sh
def test_the_ear_stays_local_even_without_its_file(studio, monkeypatch) -> None:
    """Wer ein Modell zum Zuhoeren gewaehlt hat, will nicht, dass still der Browser zuhoert: Der
    schickt die Stimme vielleicht ins Netz. Die Seite bekommt die Wahl deshalb weiter genannt."""
    from types import SimpleNamespace

    _da("parakeet-v3")
    studio.sprache.waehlen("gehoer", "parakeet-v3")
    shutil.rmtree(modell_ordner())
    monkeypatch.setattr(web, "host_feature_owner", lambda _: True)
    monkeypatch.setattr(web, "get_settings", lambda: SimpleNamespace(data_dir=studio.data_dir))
    sitzung = SimpleNamespace(settings=lambda: SimpleNamespace(legal_guard=True))
    gezeigt = web.unsloth_stand(sitzung)["sprache"]
    assert gezeigt["wahl"]["gehoer"] == "parakeet-v3"
    assert not next(m for m in gezeigt["modelle"]["gehoer"] if m["id"] == "parakeet-v3")["da"]


# -- Im Chat ----------------------------------------------------------------------------------


@nur_mit_sh
@pytest.mark.parametrize("frage", ["/bild ein Fuchs", "Erstelle ein Bild von einem Fuchs"])
@pytest.mark.parametrize("modell", ["mistral/mistral-large-latest", "aquaticy/standard"])
def test_the_chat_never_downloads(settings, studio, monkeypatch, frage, modell) -> None:
    settings.data_dir, settings.legal_guard = studio.data_dir, False
    monkeypatch.delenv("AQUATICY_UNSLOTH", raising=False)
    monkeypatch.setattr("litellm.completion", ScriptedLLM(_message(content="…")))
    agent = _agent(settings, modell)
    agent.toolbox.medien_modell = BILD  # im Chat ausgesucht, aber nicht mehr da
    antwort = agent.ask(frage, stream=False).answer
    assert antwort == ("Installiere zuerst ein Modell für Bilder. Öffne dafür im Modell-Menü unten "
                       "im Chat „Bilder und Videos“.")
    assert not [r for r in rufe(studio.data_dir) if r["pfad"].endswith(("/load", "/download"))]
    assert bilder_chat.schemas(settings) == [], "und das Sprachmodell bekommt kein Werkzeug"


@nur_mit_sh
def test_what_the_chat_says_while_installing(settings, studio, monkeypatch) -> None:
    settings.data_dir = studio.data_dir
    monkeypatch.delenv("AQUATICY_UNSLOTH", raising=False)
    verhalten(studio.data_dir, ladezeit=60)
    studio.vorbereitung.starten("bearbeiten", TURBO)
    for art in ("bild", "bearbeiten"):  # Es kann beides.
        assert bilder_chat.fehlt(settings, art) == (
            "Aquaticy installiert gerade Qwen-Image-2.1-Turbo. Frag mich danach noch einmal.")
    assert bilder_chat.fehlt(settings, "video", englisch=True) == (
        "First install a model for videos. Open “Images and videos” in the model menu below the "
        "chat.")
    assert bilder_chat.fehlt(settings, "bearbeiten", englisch=True).startswith(
        "Aquaticy is installing Qwen-Image-2.1-Turbo right now.")


@nur_mit_sh
def test_switched_off_is_not_the_same_as_missing(settings, bereit) -> None:  # noqa: F811
    bereit.waehlen("bild", "")
    assert bilder_chat.fehlt(settings, "bild").startswith("Wähle zuerst ein Modell für Bilder aus.")
    installieren(settings.data_dir, VIDEO)
    assert bilder_chat.fehlt(settings, "video") == ""


# -- Der Name und die KI ----------------------------------------------------------------------


def test_the_name_is_not_in_every_answer(settings) -> None:
    """Das Sprachmodell sollte "den Nutzer mit Namen ansprechen" -- und tat es staendig."""
    from aquaticy.agent import MEMORY_PROMPT
    from aquaticy.memory import Memory
    from aquaticy.tools import Toolbox

    assert "Seinen NAMEN laesst du weg, ausser er gruesst dich" in MEMORY_PROMPT
    assert "mit Namen an, wo es" not in MEMORY_PROMPT
    settings.memory_enabled = True
    toolbox = Toolbox(settings, cache=None)
    speicher = Memory(settings.db_path, settings.data_dir, settings.memory_key)
    speicher.remember("Der Nutzer heisst Jonas.", topic="person")
    toolbox._memory_store = speicher
    text = Agent(settings, cache=None, toolbox=toolbox)._person_prompt()
    assert "Jonas" in text, "wissen soll es den Namen weiter"
    assert "nicht mit seinem Namen an" in text and "Anrede" not in text


@nur_mit_sh
def test_nobody_says_that_an_ai_made_it(settings, bereit) -> None:  # noqa: F811
    settings.legal_guard = False
    agent = _agent(settings, "aquaticy/standard")
    for frage in ("/bild ein Fuchs", "/video Wellen"):
        ergebnis = agent.ask(frage, stream=False)
        werk = ergebnis.visuals[0]
        for text in (ergebnis.answer, werk["title"], werk["caption"]):
            assert "KI" not in text, frage
    assert englisch("Dieses Modell ist noch nicht installiert.") == \
        "This model isn't installed yet."


@pytest.fixture(scope="module")
def offen():
    with browser() as eins:
        yield eins


def test_old_chats_lose_the_label_too(offen) -> None:
    def werk(nummer: int, titel: str) -> dict[str, str]:
        return {"kind": "erstellt", "media_id": f"1767000000{nummer:03d}-{'a' * 16}-ki.png",
                "mime_type": "image/png", "title": titel, "caption": "a red fox"}

    alt = ["KI-Bild (Z-Image-Turbo)", "KI-Video (LTX-2.5)", "Mit KI bearbeitet (Qwen)",
           "AI image (Z-Image-Turbo)", "AI video (LTX-2.5)", "Edited with AI (Qwen)"]
    runden = [{"question": "Alt", "answer": "Da.",
               "visuals": [werk(n, t) for n, t in enumerate(alt)]}]
    with seite(offen, {"/api/unsloth": stand(), "/api/open": {
            "ok": True, "kind": "chat", "mode": "normal", "turns": runden}}) as pg:
        pg.click(".recent .name >> nth=0")
        pg.wait_for_selector(".result-card.erstellt", state="attached")
        assert pg.locator(".result-card .title").all_inner_texts() == [
            "Bild (Z-Image-Turbo)", "Video (LTX-2.5)", "Bild (Qwen)", "Image (Z-Image-Turbo)",
            "Video (LTX-2.5)", "Image (Qwen)"]
        assert set(pg.locator(".result-card .meta").all_inner_texts()) == {"a red fox"}

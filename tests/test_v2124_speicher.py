"""21.2.4: Sprechen, Bild und Video machen sich im Grafikspeicher Platz.

Vorher blieb das Modell aus dem Chat (Qwen in Ollama) beim Sprechen auf der Karte liegen, und die
Stimme passte nicht mehr hinein. Umgekehrt konnte die Stimme ein Video-Modell verdraengen.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from aquaticy import bilder_chat, local_model
from aquaticy import unsloth_sprache as sp
from aquaticy import unsloth_studio as us
from aquaticy.unsloth_texte import englisch
from tests.test_v2100_bilder import _agent, bereit, links, nur_mit_sh  # noqa: F401
from tests.test_v2113_sprache import (  # noqa: F401
    STIMME,
    _bereit,
    _roh,
    besitzer,
    daten,
    studio,
)
from tests.test_web import client, session, web_settings  # noqa: F401
from tests.unsloth_nachbau import BILD, gesprochen, rufe, verhalten

LADEN, WEG = "/api/inference/load", "/api/inference/unload"


@pytest.fixture(autouse=True)
def _aufraeumen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(local_model, "BEFORE_USE", [])
    monkeypatch.setattr(sp, "NACHLAUF", 0.05)


class Karte:
    """Ollamas Modell auf der Karte: eine Datei, die auch das nachgebaute Studio sieht."""

    def __init__(self, ort: Path, data_dir: Path, **werte: Any) -> None:
        self.datei, self.geraeumt = ort / "qwen-liegt-hier", 0
        self.datei.write_text("")
        verhalten(data_dir, voll=str(self.datei), **werte)

    def raeumen(self, *_: Any) -> list[str]:
        lag = self.datei.exists()
        self.datei.unlink(missing_ok=True)
        self.geraeumt += lag
        return ["qwen3:8b"] if lag else []


def _ollama(monkeypatch: pytest.MonkeyPatch, karte: Karte) -> None:
    monkeypatch.setattr(local_model, "free_memory", karte.raeumen)
    monkeypatch.setattr(local_model, "loaded_models",
                        lambda *_: ["qwen3:8b"] if karte.datei.exists() else [])


# -- Der gemeldete Fehler -------------------------------------------------------------------------

@nur_mit_sh
@pytest.mark.parametrize("spaet", [False, True])
def test_a_test_sentence_with_qwen_on_the_card(client, besitzer, web_settings,  # noqa: F811
                                               monkeypatch, tmp_path, spaet) -> None:
    """Probehoeren in den Einstellungen, waehrend Qwen die Karte fuellt."""
    _bereit(besitzer, STIMME)
    karte = Karte(tmp_path, web_settings.data_dir, spaet=spaet)
    _ollama(monkeypatch, karte)
    status, _, ton = _roh(client, "/api/sprechen?lang=de", json.dumps(
        {"text": "Guten Tag.", "modell": STIMME}).encode(), "application/json")
    assert status == 200, ton
    assert gesprochen(ton)["text"] == "Guten Tag." and karte.geraeumt == 1
    assert besitzer.eng


@nur_mit_sh
def test_then_a_video_model_still_fits(studio, daten, monkeypatch, tmp_path) -> None:  # noqa: F811
    """Die Stimme bleibt nicht liegen -- auch, wenn Aquaticy von ihr gar nichts weiss."""
    _bereit(studio, STIMME)
    verhalten(daten, stimme_stoert=True)
    studio.sprache.sprechen("Hallo")
    studio.sprache.im_speicher = ""  # so war es nach einem Laden, das zu lange dauerte
    assert studio.bild("ein Fuchs", BILD).daten
    assert [r["pfad"] for r in rufe(daten) if r["pfad"] in (LADEN, WEG)] == [LADEN, WEG]


@nur_mit_sh
def test_a_model_gets_a_second_try(studio, daten, monkeypatch, tmp_path) -> None:  # noqa: F811
    """Ollama kam zwischendurch zurueck: Dann raeumt Aquaticy noch einmal auf."""
    karte = Karte(tmp_path, daten)
    studio.platz = lambda: bool(karte.raeumen())
    assert studio.bild("ein Fuchs", BILD).daten and karte.geraeumt == 1


@nur_mit_sh
def test_memory_runs_out_while_speaking(studio, daten, tmp_path) -> None:  # noqa: F811
    _bereit(studio, STIMME)
    karte = Karte(tmp_path, daten, eng_fuer=["sprechen"])
    studio.platz = lambda: bool(karte.raeumen())
    assert gesprochen(studio.sprache.sprechen("Hallo"))["text"] == "Hallo"
    assert karte.geraeumt == 1


@nur_mit_sh
def test_a_conversation_gets_its_voice(studio, daten, tmp_path) -> None:  # noqa: F811
    """Auch das Aufwaermen vor einem Gespraech macht Platz."""
    _bereit(studio, STIMME)
    karte = Karte(tmp_path, daten)
    studio.platz = lambda: bool(karte.raeumen())
    assert studio.sprache.aufwaermen()["stimme"] and karte.geraeumt == 1


# -- Nur, wenn es noetig ist ----------------------------------------------------------------------

@nur_mit_sh
def test_if_it_fits_ollama_stays(studio, daten) -> None:  # noqa: F811
    """Passt beides hinein, bleibt das Gespraech flott."""
    _bereit(studio, STIMME)
    gefragt: list[int] = []
    studio.platz = lambda: bool(gefragt.append(1))
    studio.sprache.sprechen("Hallo")
    assert not gefragt and not studio.eng


@nur_mit_sh
def test_another_error_clears_nothing(studio, daten) -> None:  # noqa: F811
    _bereit(studio, STIMME)
    gefragt: list[int] = []
    studio.platz = lambda: bool(gefragt.append(1))
    verhalten(daten, sprechfehler="The engine stopped.")
    with pytest.raises(us.StudioFehler, match="The engine stopped"):
        studio.sprache.sprechen("Hallo")
    assert not gefragt


@nur_mit_sh
def test_a_card_that_is_too_small_is_explained(studio, daten, tmp_path) -> None:  # noqa: F811
    """Hilft das Aufraeumen nicht, sagt Aquaticy, was man tun kann. Endlos probiert es nicht."""
    _bereit(studio, STIMME)
    Karte(tmp_path, daten)
    studio.platz = lambda: True  # Ollama ging, aber ein anderes Programm fuellt die Karte
    with pytest.raises(us.StudioFehler) as fehler:
        studio.sprache.sprechen("Hallo")
    assert str(fehler.value).startswith("Der Grafikspeicher reicht für diese Stimme nicht.")
    assert "graphics memory for this voice" in englisch(str(fehler.value))
    assert len(rufe(daten, LADEN)) == 3


@nur_mit_sh
def test_an_image_in_progress_is_left_alone(studio, daten, tmp_path) -> None:  # noqa: F811
    """Entsteht gerade ein Bild, nimmt ihm niemand den Speicher weg."""
    _bereit(studio, STIMME)
    studio.sprache.sprechen("Hallo")
    karte = Karte(tmp_path, daten, eng_fuer=["sprechen"])
    studio.platz = lambda: bool(karte.raeumen())
    with studio._arbeit, pytest.raises(us.Beschaeftigt, match="Bild oder Video"):
        studio.sprache.sprechen("Geht nicht")
    assert karte.geraeumt == 0


# -- Zurueckgeben ---------------------------------------------------------------------------------

@nur_mit_sh
def test_an_audio_file_gives_the_memory_back(settings, bereit, monkeypatch,  # noqa: F811
                                             tmp_path) -> None:
    settings.legal_guard = False
    _bereit(bereit, STIMME)
    karte = Karte(tmp_path, settings.data_dir)
    _ollama(monkeypatch, karte)
    ergebnis = links(_agent(settings), "audio").ask("Guten Morgen", stream=False)
    assert len(ergebnis.visuals) == 1 and karte.geraeumt == 1
    reihe = [r["pfad"] for r in rufe(settings.data_dir)]
    assert reihe.index(WEG) > reihe.index("/api/inference/audio/run") and not bereit.eng


@nur_mit_sh
def test_ollama_gets_its_place_before_it_answers(studio, daten, monkeypatch,  # noqa: F811
                                                 tmp_path) -> None:
    _bereit(studio, STIMME)
    karte = Karte(tmp_path, daten)
    studio.platz = lambda: bool(karte.raeumen())
    studio.sprache.sprechen("Hallo")
    with local_model.model_use("ollama/qwen3:8b"):
        assert not rufe(daten, WEG), "beim Vorlesen folgt gleich der naechste Satz"
    monkeypatch.setattr(us, "RUHE_SEKUNDEN", 0.0)
    with local_model.model_use("ollama/qwen3:8b"):
        assert len(rufe(daten, WEG)) == 1 and not studio.eng
    with local_model.model_use("ollama/qwen3:8b"):
        assert len(rufe(daten, WEG)) == 1, "nur einmal"


# -- Ollama ---------------------------------------------------------------------------------------

def test_waiting_until_ollama_is_really_gone(settings, monkeypatch) -> None:
    """Ollama sagt sofort „ja“ und raeumt erst danach auf."""
    frei_ab = time.monotonic() + 0.5
    monkeypatch.setattr(local_model, "free_memory", lambda _: ["qwen3:8b"])
    monkeypatch.setattr(local_model, "loaded_models",
                        lambda _: [] if time.monotonic() > frei_ab else ["qwen3:8b"])
    assert bilder_chat.ollama_frei(settings) and time.monotonic() >= frei_ab


def test_waiting_for_an_answer_in_progress(settings, monkeypatch) -> None:
    """Rechnet Ollama noch, wartet Aquaticy kurz, statt es gleich aufzugeben."""
    from aquaticy.system import ollama_base

    monkeypatch.setattr(local_model, "loaded_models", lambda _: [])
    monkeypatch.setattr(local_model, "free_memory", lambda b: [] if local_model.in_use(b)
                        else ["qwen3:8b"])
    laeuft = threading.Event()

    def antworten() -> None:
        with local_model.model_use("ollama/qwen3:8b", ollama_base(settings)):
            laeuft.set()
            time.sleep(0.5)

    faden = threading.Thread(target=antworten)
    faden.start()
    assert laeuft.wait(5)
    assert not bilder_chat.ollama_frei(settings, warten=0), "so war es vorher"
    assert bilder_chat.ollama_frei(settings)
    faden.join(5)


def test_waiting_has_an_end(monkeypatch) -> None:
    monkeypatch.setattr(local_model, "loaded_models", lambda _: ["qwen3:8b"])
    assert not local_model.wait_unloaded(["qwen3:8b"], "http://x", 0.3)
    assert local_model.wait_unloaded(["ein-anderes"], "http://x", 0.3)

"""18.1.1: Quantisierung -- ein lokales Ollama-Modell kleiner machen (Dev settings, nur Ai).

Ollama rechnet selbst (``/api/create`` mit ``quantize``), aber nur aus 16 oder 32 Bit. Geprueft
mit dem nachgebauten Ollama aus ``tests/ollama_nachbau.py``.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from aquaticy import quantisierung as q
from aquaticy import web
from aquaticy.config import Settings
from tests.ollama_nachbau import Ollama
from tests.test_web import client, session, web_settings  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")
F16 = "llama3.1:8b-fp16"


@pytest.fixture
def ollama() -> Iterator[Ollama]:
    nachbau = Ollama()
    try:
        yield nachbau
    finally:
        nachbau.stop()


@pytest.mark.parametrize(("quelle", "stufe", "ziel"), [
    ("llama3.1:8b-fp16", "q4_K_M", "llama3.1:8b-q4_k_m"),
    ("llama3.1:8b-instruct-bf16", "q8_0", "llama3.1:8b-instruct-q8_0"),
    ("mistral", "q4_K_S", "mistral:q4_k_s"),
    ("mistral:latest", "q4_K_M", "mistral:q4_k_m"),
])
def test_the_copy_gets_its_own_name(quelle: str, stufe: str, ziel: str) -> None:
    assert q.ziel_name(quelle, stufe) == ziel


def test_a_16_bit_model_is_quantized(ollama: Ollama) -> None:
    stand = list(q.quantisieren(F16, "q4_K_M", ollama.url))
    assert stand[0] == "quantizing F16 model to Q4_K_M" and stand[-1] == "success"
    assert ollama.erstellt == [{"model": "llama3.1:8b-q4_k_m", "from": F16,
                                "quantize": "q4_K_M", "stream": True}]
    assert "llama3.1:8b-q4_k_m" in ollama.installiert, "die Kopie ist da, das Original bleibt"
    assert F16 in ollama.stufe


def test_an_already_small_model_is_not_quantized_again(ollama: Ollama) -> None:
    with pytest.raises(q.QuantError, match="schon verkleinert \\(Q4_K_M\\)"):
        q.pruefen("qwen3:8b", "q4_K_M", ollama.url)
    assert ollama.erstellt == []


@pytest.mark.parametrize(("name", "stufe", "meldung"), [
    ("gibt-es-nicht:1b", "q4_K_M", "kennt das Modell"),
    (F16, "q2_K", "Wähl zuerst eine Stufe"),
    (F16, "", "Wähl zuerst eine Stufe"),
    ("-rf", "q4_K_M", "kein gültiger"),
    ("../x", "q4_K_M", "kein gültiger"),
])
def test_wrong_input_is_refused_before_anything_happens(ollama: Ollama, name: str, stufe: str,
                                                        meldung: str) -> None:
    with pytest.raises(q.QuantError, match=meldung):
        list(q.quantisieren(name, stufe, ollama.url))
    assert ollama.erstellt == []


def test_an_old_ollama_without_details_is_refused() -> None:
    nachbau = Ollama(alt=True)
    try:
        with pytest.raises(q.QuantError, match="sagt nicht, wie"):
            q.pruefen(F16, "q8_0", nachbau.url)
    finally:
        nachbau.stop()


def test_ollama_breaking_off_is_reported(ollama: Ollama) -> None:
    ollama.create_fehler = "no space left on device"
    with pytest.raises(q.QuantError, match="abgebrochen: no space left"):
        list(q.quantisieren(F16, "q8_0", ollama.url))


def test_an_unreachable_ollama_is_reported() -> None:
    with pytest.raises(q.QuantError, match="nicht erreichbar"):
        q.pruefen(F16, "q8_0", "http://127.0.0.1:9")


def test_one_job_at_a_time(ollama: Ollama) -> None:
    auftrag = q.Auftrag()
    stand = auftrag.starten(F16, "q8_0", ollama.url, "ollama_chat", lauf=lambda arbeit: arbeit())
    assert stand["modell"] == "ollama_chat/llama3.1:8b-q8_0"
    assert stand["fertig"] is True and stand["laeuft"] is False and not stand["fehler"]
    auftrag.stand["laeuft"] = True
    with pytest.raises(q.QuantError, match="schon ein Modell"):
        auftrag.starten(F16, "q4_K_M", ollama.url, "ollama_chat", lauf=lambda arbeit: None)


def test_a_failed_job_never_stays_running(ollama: Ollama) -> None:
    ollama.create_fehler = "kaputt"
    auftrag = q.Auftrag()
    stand = auftrag.starten(F16, "q8_0", ollama.url, "ollama", lauf=lambda arbeit: arbeit())
    assert stand["laeuft"] is False and "kaputt" in stand["fehler"]


def _local(tmp_path: Path, ollama: Ollama, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("OLLAMA_API_BASE", ollama.url)
    monkeypatch.setattr(web, "_QUANT_AUFTRAG", None)
    return Settings(model=f"ollama_chat/{F16}", data_dir=tmp_path / "d",
                    env_path=tmp_path / ".env", quantization="q4_K_M")


def test_the_server_quantizes_the_local_main_model(tmp_path: Path, ollama: Ollama,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _local(tmp_path, ollama, monkeypatch)
    assert web.quantisieren_stand(settings)["lokal"] is True
    stand = web.quantisieren_starten(settings, {"action": "start"})
    assert stand["ziel"] == "llama3.1:8b-q4_k_m", "die Stufe aus den Dev settings"
    frist = time.monotonic() + 10
    while web.quantisieren_stand(settings)["laeuft"] and time.monotonic() < frist:
        time.sleep(0.05)
    ende = web.quantisieren_stand(settings)
    assert ende["fertig"] is True and ende["modell"] == "ollama_chat/llama3.1:8b-q4_k_m"


def test_the_server_refuses_a_cloud_model(tmp_path: Path, ollama: Ollama,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _local(tmp_path, ollama, monkeypatch)
    settings.model = "mistral/mistral-large-latest"
    assert web.quantisieren_stand(settings)["lokal"] is False
    with pytest.raises(q.QuantError, match="nur mit einem lokalen Modell"):
        web.quantisieren_starten(settings, {"action": "start", "stufe": "q8_0"})
    with pytest.raises(q.QuantError, match="Unbekannte Aktion"):
        web.quantisieren_starten(settings, {"action": "loeschen"})
    assert ollama.erstellt == []


def test_the_api_answers(client, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    # 19.0.1: Quantisieren darf nur der Besitzer (test_v1901_netz_web prueft die Sperre).
    monkeypatch.setattr(web, "host_feature_owner", lambda sitzung: True)
    status, body = client("GET", "/api/quantize")
    assert status == 200 and json.loads(body)["lokal"] is False
    status, body = client("POST", "/api/quantize", {"action": "start", "stufe": "q8_0"})
    assert status == 409 and "lokalen Modell" in json.loads(body)["error"]


def test_the_setting_is_saved_and_checked(tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    profil = tmp_path / "p"
    profil.mkdir()
    sitzung = web.ChatSession(account=SimpleNamespace(plan="normal", username="n"),
                              profile=profil)
    monkeypatch.setattr(web, "SESSION", sitzung)
    web.save_values({"AQUATICY_QUANTIZATION": "q4_K_M"})
    assert sitzung.settings().quantization == "q4_K_M"
    assert web.current_values()["AQUATICY_QUANTIZATION"] == "q4_K_M"
    with pytest.raises(ValueError):
        web.save_values({"AQUATICY_QUANTIZATION": "q2_K"})


def test_the_cli_quantizes(ollama: Ollama, monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy import cli

    monkeypatch.setattr(cli, "_ollama_basis", lambda: ollama.url)
    ergebnis = CliRunner().invoke(cli.app, ["quantize", F16, "--stufe", "q8_0"])
    assert ergebnis.exit_code == 0, ergebnis.output
    assert "ollama_chat/llama3.1:8b-q8_0" in ergebnis.output
    ergebnis = CliRunner().invoke(cli.app, ["quantize", "qwen3:8b", "--stufe", "q8_0"])
    assert ergebnis.exit_code == 1 and "schon verkleinert" in ergebnis.output


def test_the_page_has_the_setting_in_the_dev_settings() -> None:
    start = SEITE.index('id="dev-settings"')
    teil = SEITE[start:SEITE.index("</fieldset>", start)]
    assert '<select name="AQUATICY_QUANTIZATION" id="quantisierung">' in teil
    for stufe in ("q8_0", "q4_K_M", "q4_K_S"):
        assert f'<option value="{stufe}">' in teil
    assert 'id="quant-start"' in teil and 'id="quant-use" hidden' in teil
    assert "Das Original bleibt." in teil
    laden = SEITE[SEITE.index("async function quantLaden(){"):][:300]
    assert "document.hidden" in laden, "fragt in versteckten Tabs nicht nach"
    assert '"Jetzt quantisieren": "Quantize now",' in SEITE
    assert '"Quantisierung": "Quantization",' in SEITE


def test_an_existing_model_is_never_overwritten(ollama: Ollama) -> None:
    """Review 18.1.1: Ollama ueberschreibt beim Anlegen ohne Rueckfrage -- auch ein Modell, das
    du fertig geladen hast."""
    list(q.quantisieren(F16, "q8_0", ollama.url))
    with pytest.raises(q.QuantError, match="gibt es schon"):
        list(q.quantisieren(F16, "q8_0", ollama.url))
    assert len(ollama.erstellt) == 1


def test_the_state_stays_readable_while_ollama_is_checked(
    ollama: Ollama, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 18.1.1: Die Pruefung fragt Ollama bis zu 10 s -- die Seite liest den Stand derweil."""
    import threading

    freigabe, drin = threading.Event(), threading.Event()
    echt = q.pruefen

    def langsam(*args: object) -> str:
        drin.set()
        freigabe.wait(5)
        return echt(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(q, "pruefen", langsam)
    auftrag = q.Auftrag()
    faden = threading.Thread(target=lambda: auftrag.starten(
        F16, "q8_0", ollama.url, "ollama", lauf=lambda arbeit: None))
    faden.start()
    assert drin.wait(5)
    start = time.monotonic()
    stand = auftrag.zustand()
    assert time.monotonic() - start < 1 and stand["laeuft"] is True
    with pytest.raises(q.QuantError, match="schon ein Modell"):
        auftrag.starten(F16, "q4_K_M", ollama.url, "ollama", lauf=lambda arbeit: None)
    freigabe.set()
    faden.join(5)
    assert auftrag.zustand()["ziel"] == "llama3.1:8b-q8_0"


def test_a_failed_check_frees_the_job(ollama: Ollama) -> None:
    auftrag = q.Auftrag()
    with pytest.raises(q.QuantError, match="schon verkleinert"):
        auftrag.starten("qwen3:8b", "q8_0", ollama.url, "ollama", lauf=lambda arbeit: arbeit())
    stand = auftrag.zustand()
    assert stand["laeuft"] is False and "schon verkleinert" in stand["fehler"]

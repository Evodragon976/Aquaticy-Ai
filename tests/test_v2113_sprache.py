"""21.1.2: Sprechen und Zuhoeren mit Unsloth Studio -- Modelle, Ton, Aufnahmen, mehrere zugleich."""

from __future__ import annotations

import io
import json
import os
import re
import threading
import time
import wave
from collections.abc import Iterator
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

import pytest

from aquaticy import unsloth_modelle as um
from aquaticy import unsloth_setup, web
from aquaticy import unsloth_sprache as sp
from aquaticy import unsloth_studio as us
from aquaticy.unsloth_texte import Meldung
from tests.test_web import client, session, web_settings  # noqa: F401
from tests.unsloth_nachbau import (
    BILD,
    SPRACHDATEIEN,
    einbauen,
    gesprochen,
    rufe,
    sprachdatei,
    studio_ordner,
    verhalten,
    wav,
)

nur_mit_sh = pytest.mark.skipif(os.name == "nt", reason="Der Nachbau ist ein sh-Skript")
STIMME, OHR = "supertonic-3", "parakeet-v3"


@pytest.fixture
def daten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv(unsloth_setup.SCHALTER, raising=False)
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    return tmp_path / "data"


@pytest.fixture
def studio(daten: Path) -> Iterator[us.Studio]:
    einbauen(daten)
    eines = us.studio(daten)
    yield eines
    eines.vorbereitung.abbrechen()
    eines.stoppen()
    us._studios.clear()


def _da(kennung: str) -> None:
    """Legt die Datei eines Modells hin, als waere es schon geladen."""
    modell = um.SPRACHE[kennung]
    datei = sprachdatei(modell.ordner, modell.variante)
    datei.parent.mkdir(parents=True, exist_ok=True)
    datei.write_bytes(b"GGUF")


def _bereit(studio: us.Studio, *kennungen: str) -> None:
    for kennung in kennungen:
        _da(kennung)
        studio.sprache.waehlen(um.SPRACHE[kennung].art, kennung)


def _warte(studio: us.Studio, frist: float = 20.0) -> dict[str, Any]:
    ende = time.monotonic() + frist
    while (stand := studio.vorbereitung.zustand())["laeuft"]:
        assert time.monotonic() < ende, stand
        time.sleep(0.03)
    return stand


# -- Die Liste ------------------------------------------------------------------------------------

def test_every_model_has_a_real_file() -> None:
    """Name, Fassung und Datei passen zu dem, was Studio anbietet (dort nachgesehen)."""
    for kennung, modell in um.SPRACHE.items():
        assert SPRACHDATEIEN[(modell.ordner, modell.variante)] == modell.datei, kennung
        assert modell.art in um.SPRACH_ARTEN and 0 < modell.gb < 10
        assert modell.satz and modell.satz_en and modell.satz != modell.satz_en
        assert bool(modell.stimmen) == (modell.art == "stimme")
        assert len({s.kennung for s in modell.stimmen}) == len(modell.stimmen)
    for art in um.SPRACH_ARTEN:
        for karte in (True, False):
            assert um.SPRACHE[um.empfohlen(art, karte)].art == art
    assert not um.SPRACHE[um.empfohlen("stimme", False)].karte, "ohne Grafikkarte keine langsame"


def test_the_model_the_user_asked_for_is_there() -> None:
    qwen = um.SPRACHE["qwen3-tts-1.7b"]
    assert qwen.name == "Qwen3-TTS 1.7B" and {"de", "en"} <= set(qwen.sprachen)
    assert um.empfohlen("stimme", True) == "qwen3-tts-1.7b"


def test_no_voice_can_be_copied() -> None:
    """Eine fremde Stimme nachmachen: Dafuer gibt es keinen Weg, auch keinen versteckten."""
    quelle = Path(sp.__file__).read_text(encoding="utf-8")
    assert re.findall(r'"workflow": "(\w+)"', quelle) == ["speak"], "Studio nennt es „clone“"
    assert re.findall(r'"options": \{([^{}(]*)', quelle) == ['"voice": dran.stimme'], (
        "nur der Name einer eingebauten Stimme, nie eine Aufnahme")
    assert all("Base" not in m.ordner for m in um.SPRACHE.values() if m.art == "stimme")


# -- Sprechen -------------------------------------------------------------------------------------

@nur_mit_sh
def test_a_sentence_becomes_sound_and_nothing_stays(studio, daten) -> None:
    _bereit(studio, STIMME)
    ton = studio.sprache.sprechen("Hallo  Welt,\n wie geht es?", "de")
    with wave.open(io.BytesIO(ton)) as datei:
        assert datei.getnframes() > 0
    assert gesprochen(ton) == {"text": "Hallo Welt, wie geht es?", "stimme": "F1"}
    ruf = rufe(daten, "/audio/run")[-1]["koerper"]
    assert ruf["language"] == "de" and ruf["workflow"] == "speak" and ruf["part"] is True
    # Studio hebt jeden Satz samt Text auf. Aquaticy raeumt ihn sofort weg.
    assert list((studio_ordner(daten) / "audio").iterdir()) == []


@nur_mit_sh
def test_it_is_deleted_even_if_the_sound_is_broken(studio, daten) -> None:
    _bereit(studio, STIMME)
    verhalten(daten, kaputt=True)
    with pytest.raises(us.StudioFehler, match="keinen Ton"):
        studio.sprache.sprechen("Geheimer Satz")
    assert list((studio_ordner(daten) / "audio").iterdir()) == []
    verhalten(daten, kaputt=False, ablage_voll=True)
    assert gesprochen(studio.sprache.sprechen("Direkt geliefert"))["text"] == "Direkt geliefert"


@nur_mit_sh
def test_the_chosen_speaker_is_remembered(studio) -> None:
    _bereit(studio, STIMME)
    studio.sprache.sprecher_waehlen(STIMME, "M3")
    assert gesprochen(studio.sprache.sprechen("Hallo"))["stimme"] == "M3"
    assert us.Studio(studio.data_dir).sprache.sprecher(STIMME) == "M3", "auch nach einem Neustart"
    assert gesprochen(studio.sprache.sprechen("Probe", stimme="F2"))["stimme"] == "F2"
    assert studio.sprache.sprecher(STIMME) == "M3", "Probehoeren aendert nichts"
    for modell, stimme in ((STIMME, "gibtsnicht"), ("gibtsnicht", "F1"), (OHR, "F1")):
        with pytest.raises(us.StudioFehler):
            studio.sprache.sprecher_waehlen(modell, stimme)


@nur_mit_sh
def test_the_limits(studio, daten) -> None:
    with pytest.raises(us.StudioFehler, match="noch nicht geladen"):
        studio.sprache.sprechen("Hallo")
    _bereit(studio, STIMME)
    for text, satz in (("", "nichts vorzulesen"), ("   \n", "nichts vorzulesen"),
                       ("x" * (sp.MAX_TEXT + 1), "zu lang")):
        with pytest.raises(us.StudioFehler, match=satz):
            studio.sprache.sprechen(text)
    assert rufe(daten, "/audio/run") == []


@nur_mit_sh
def test_studio_says_why_it_failed(studio, daten) -> None:
    _bereit(studio, STIMME)
    verhalten(daten, sprechfehler="The engine crashed.")
    with pytest.raises(Meldung):
        studio.sprache.sprechen("Hallo")
    verhalten(daten, sprechfehler="")
    assert studio.sprache.sprechen("Hallo"), "danach geht es wieder"


# -- Zuhoeren -------------------------------------------------------------------------------------

@nur_mit_sh
def test_a_recording_becomes_text(studio, daten) -> None:
    _bereit(studio, OHR)
    assert studio.sprache.mitschreiben(wav("Wie wird das\n Wetter?"), "de") == \
        "Wie wird das Wetter?"
    ruf = rufe(daten, "/transcribe/raw")[-1]
    assert ruf["frage"]["device"] == ["cpu"] and ruf["frage"]["language"] == ["de"]
    # Stille geht gar nicht erst hin: Manche Modelle erfinden dann einen Satz.
    vorher = len(rufe(daten, "/transcribe/raw"))
    assert studio.sprache.mitschreiben(wav("erfunden", laut=20)) == ""
    assert studio.sprache.mitschreiben(wav(sekunden=0.05)) == ""
    assert len(rufe(daten, "/transcribe/raw")) == vorher


@pytest.mark.parametrize("aufnahme", [
    b"", b"RIFF", b"kein Ton" * 100, wav()[:30],
    wav(rate=96_000), wav(rate=4_000), wav(sekunden=sp.MAX_AUFNAHME_SEKUNDEN + 1, rate=8_000),
], ids=["leer", "nur RIFF", "Unsinn", "abgeschnitten", "zu fein", "zu grob", "zu lang"])
def test_only_a_proper_recording_is_accepted(aufnahme: bytes) -> None:
    with pytest.raises(us.StudioFehler):
        sp.pruefe_aufnahme(aufnahme)


def test_a_huge_recording_is_refused_before_reading_it() -> None:
    with pytest.raises(us.StudioFehler, match="zu lang"):
        sp.pruefe_aufnahme(b"RIFF" + b"\0" * sp.MAX_AUFNAHME)


# -- Laden, mehrere Modelle, Loeschen -------------------------------------------------------------

@nur_mit_sh
def test_choosing_downloads_it_and_reports_progress(studio, daten) -> None:
    verhalten(daten, ladezeit=0.8)
    gesehen: list[str] = []
    studio.sprache.bereitstellen(STIMME, lambda s: gesehen.append(s["phase"]), lambda: False)
    assert studio.sprache.da(STIMME)
    assert list(dict.fromkeys(gesehen)) == ["starten", "laden", "vorbereiten"]
    assert studio.sprache.im_speicher.endswith("Supertonic-3-GGUF")


@nur_mit_sh
def test_an_older_installation_gets_the_missing_program(daten) -> None:
    """Bis 21.0.2 richtete Aquaticy Studio ohne das Sprachprogramm ein."""
    einbauen(daten, sprachprogramm=False)
    studio = us.studio(daten)
    try:
        assert not unsloth_setup.sprachprogramm_da(daten)
        studio.sprache.bereitstellen(STIMME, lambda s: None, lambda: False)
        assert unsloth_setup.sprachprogramm_da(daten) and studio.sprache.da(STIMME)
        assert len([r for r in rufe(daten) if r["methode"] == "SKRIPT"]) == 1
    finally:
        studio.stoppen()
        us._studios.clear()


@nur_mit_sh
def test_a_failed_download_is_explained(studio, daten) -> None:
    verhalten(daten, ohne_netz=True)
    with pytest.raises(us.StudioFehler):
        studio.sprache.bereitstellen(STIMME, lambda s: None, lambda: False)
    verhalten(daten, ohne_netz=False, ladefehler="disk full")
    with pytest.raises(us.StudioFehler):
        studio.sprache.bereitstellen(STIMME, lambda s: None, lambda: False)
    assert not studio.sprache.da(STIMME)


@nur_mit_sh
def test_several_models_one_after_the_other(studio, daten) -> None:
    """Bis 21.0.2 brach eine zweite Auswahl den Download der ersten ab."""
    verhalten(daten, ladezeit=0.4)
    laden = studio.vorbereitung
    for art, modell in (("stimme", STIMME), ("gehoer", OHR), ("stimme", "kokoro")):
        laden.starten(art, modell)
    laden.starten("gehoer", OHR)  # doppelt angeklickt
    stand = laden.zustand()
    assert stand["modell"] == STIMME and stand["schlange"] == [OHR, "kokoro"]
    laden.abbrechen("kokoro")  # nur dieses eine
    assert laden.zustand()["schlange"] == [OHR]
    ende = time.monotonic() + 20
    while not (studio.sprache.da(STIMME) and studio.sprache.da(OHR)):
        assert time.monotonic() < ende
        time.sleep(0.05)
    _warte(studio)
    assert not studio.sprache.da("kokoro") and laden.zustand()["fertig"]


@nur_mit_sh
def test_a_failure_does_not_stop_the_others(studio, daten) -> None:
    verhalten(daten, ladefehler="broken")
    studio.vorbereitung.starten("stimme", STIMME)
    ende = time.monotonic() + 15
    while STIMME not in studio.vorbereitung.zustand().get("gescheitert", {}):
        assert time.monotonic() < ende
        time.sleep(0.03)
    verhalten(daten, ladefehler=None)
    studio.vorbereitung.starten("gehoer", OHR)
    stand = _warte(studio)
    assert studio.sprache.da(OHR) and list(stand["gescheitert"]) == [STIMME]
    studio.vorbereitung.starten("stimme", STIMME)
    assert "gescheitert" not in _warte(studio), "beim zweiten Mal ging es"


@nur_mit_sh
def test_cancelling_the_running_one_goes_on_with_the_next(studio, daten) -> None:
    verhalten(daten, ladezeit=30)
    studio.vorbereitung.starten("stimme", STIMME)
    studio.vorbereitung.starten("gehoer", OHR)
    time.sleep(0.5)
    verhalten(daten, ladezeit=0)
    studio.vorbereitung.abbrechen(STIMME)
    stand = _warte(studio)
    assert studio.sprache.da(OHR) and not studio.sprache.da(STIMME)
    assert stand["modell"] == OHR and stand["fertig"]


@nur_mit_sh
def test_deleting_gives_the_space_back(studio) -> None:
    _bereit(studio, STIMME, OHR)
    studio.sprache.sprechen("Hallo")
    studio.loeschen("stimme", STIMME)
    assert not studio.sprache.da(STIMME) and studio.sprache.da(OHR)
    assert studio.sprache.im_speicher == ""
    with pytest.raises(us.StudioFehler):
        studio.loeschen("stimme", "../../etc/passwd")
    with pytest.raises(us.StudioFehler):
        studio.loeschen("gehoer", STIMME)


# -- Neben Bildern und Videos ---------------------------------------------------------------------

@nur_mit_sh
def test_speaking_while_an_image_is_made(studio, daten) -> None:
    """Liegt die Stimme schon im Speicher, spricht sie. Sonst sagt Aquaticy sofort, was los ist."""
    _bereit(studio, STIMME)
    studio.sprache.sprechen("Aufwärmen")
    studio._arbeit.acquire()  # so sieht es aus, waehrend ein Bild entsteht
    try:
        assert gesprochen(studio.sprache.sprechen("Mittendrin"))["text"] == "Mittendrin"
        studio._json_ruf("POST", "/api/inference/unload", json={"model_path": "x"})
        beginn = time.monotonic()
        with pytest.raises(us.Beschaeftigt, match="Bild oder Video"):
            studio.sprache.sprechen("Geht nicht")
        assert time.monotonic() - beginn < 2, "niemand wartet auf das Bild"
    finally:
        studio._arbeit.release()


@nur_mit_sh
def test_an_image_gets_the_memory_back(studio, daten) -> None:
    _bereit(studio, STIMME)
    studio.sprache.sprechen("Hallo")
    studio.bild("ein Fuchs", BILD)
    reihenfolge = [r["pfad"] for r in rufe(daten) if r["pfad"].endswith(
        ("/inference/unload", "/images/generate"))]
    assert reihenfolge == ["/api/inference/unload", "/api/inference/images/generate"]
    assert gesprochen(studio.sprache.sprechen("Und wieder"))["text"] == "Und wieder"


@nur_mit_sh
def test_two_sentences_wait_for_each_other(studio, daten) -> None:
    _bereit(studio, STIMME)
    verhalten(daten, sprechzeit=0.3)
    fertig: list[str] = []
    faeden = [threading.Thread(target=lambda n=n: fertig.append(
        gesprochen(studio.sprache.sprechen(f"Satz {n}"))["text"])) for n in range(3)]
    for faden in faeden:
        faden.start()
    for faden in faeden:
        faden.join(20)
    assert sorted(fertig) == ["Satz eins", "Satz null", "Satz zwei"], "Zahlen als Woerter"


# -- Die Wege des Servers -------------------------------------------------------------------------

@pytest.fixture
def besitzer(client, web_settings, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.delenv(unsloth_setup.SCHALTER, raising=False)
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    monkeypatch.setattr(web, "host_feature_owner", lambda _sitzung: True)
    monkeypatch.setattr(web, "get_settings", lambda: web_settings)
    web_settings.data_dir.mkdir(parents=True, exist_ok=True)
    einbauen(web_settings.data_dir)
    studio = us.studio(web_settings.data_dir)
    yield studio
    studio.vorbereitung.abbrechen()
    studio.stoppen()
    us._studios.clear()


def _roh(client: Any, pfad: str, koerper: bytes,  # noqa: F811
         art: str = "audio/wav") -> tuple[int, dict[str, str], bytes]:
    conn = HTTPConnection("127.0.0.1", client.port, timeout=20)
    conn.request("POST", pfad, body=koerper, headers={"Content-Type": art})
    antwort = conn.getresponse()
    daten = antwort.read()
    conn.close()
    return antwort.status, dict(antwort.getheaders()), daten


def _json(antwort: tuple[int, bytes]) -> tuple[int, dict[str, Any]]:
    return antwort[0], json.loads(antwort[1])


@nur_mit_sh
def test_speaking_over_http(client, besitzer) -> None:  # noqa: F811
    _bereit(besitzer, STIMME)
    status, kopf, ton = _roh(client, "/api/sprechen?lang=de", json.dumps({
        "text": "Guten Tag.", "probe": "Guten Tag. Wie geht es dir heute?"}).encode(),
        "application/json")
    assert status == 200 and kopf["Content-Type"] == "audio/wav"
    assert kopf["Cache-Control"] == "no-store" and gesprochen(ton)["text"] == "Guten Tag."
    assert _json(client("POST", "/api/sprechen", {"action": "aufwaermen"})) == (
        200, {"ok": True, "bereit": {"stimme": True, "gehoer": False}})


@nur_mit_sh
def test_the_answer_decides_the_language(client, besitzer, web_settings) -> None:  # noqa: F811
    """„OK.“ ist in jeder Sprache gleich. Der Anfang der Antwort sagt, welche es ist."""
    _bereit(besitzer, STIMME)
    englisch = "This is the weather for tomorrow and the days after that. It will rain."
    _roh(client, "/api/sprechen?lang=de", json.dumps({"text": "OK.", "probe": englisch}).encode(),
         "application/json")
    assert rufe(web_settings.data_dir, "/audio/run")[-1]["koerper"]["language"] == "en"
    besitzer.sprache.waehlen("stimme", "pocket-tts-de")
    status, body = _json(client("POST", "/api/sprechen", {"text": "It will rain.",
                                                          "probe": englisch}))
    assert status == 409 and body["code"] == "andere_sprache" and body["lang"] == "en"
    assert body["error"] != body["error_en"]


@nur_mit_sh
def test_listening_over_http(client, besitzer) -> None:  # noqa: F811
    status, _, body = _roh(client, "/api/mitschreiben?lang=de", wav("Hallo"))
    assert status == 409 and json.loads(body)["code"] == "gescheitert", "noch kein Modell"
    _bereit(besitzer, OHR)
    status, _, body = _roh(client, "/api/mitschreiben?lang=de", wav("Wie spät ist es?"))
    assert (status, json.loads(body)) == (200, {"ok": True, "text": "Wie spät ist es?"})
    status, _, body = _roh(client, "/api/mitschreiben", b"kein Ton")
    assert status == 409 and json.loads(body)["error_en"]


def test_only_the_owner_may_speak_and_listen(client, monkeypatch) -> None:  # noqa: F811
    """Sonst rechnete der Rechner des Besitzers fuer jedes Konto."""
    monkeypatch.setattr(us, "studio", lambda *_: pytest.fail("zu weit gekommen"))
    assert client("POST", "/api/sprechen", {"text": "Hallo"})[0] == 403
    status, _, body = _roh(client, "/api/mitschreiben", wav("Hallo"))
    assert status == 403 and "Besitzer" in json.loads(body)["error"]


@nur_mit_sh
def test_a_huge_recording_is_refused_by_the_server(client, besitzer) -> None:  # noqa: F811
    _bereit(besitzer, OHR)
    try:
        status = _roh(client, "/api/mitschreiben", b"\0" * (sp.MAX_AUFNAHME + 1))[0]
    except (BrokenPipeError, ConnectionResetError):
        return  # Der Server hat aufgelegt, bevor alles da war.
    assert status in (400, 413)


@nur_mit_sh
def test_the_settings_can_do_everything(client, besitzer) -> None:  # noqa: F811
    def tun(**was: Any) -> tuple[int, dict[str, Any]]:
        return _json(client("POST", "/api/unsloth", was))

    status, stand = tun(action="laden", art="stimme", modell=STIMME)
    assert status == 200 and stand["sprache"]["wahl"]["stimme"] == "", "laden waehlt nichts aus"
    _warte(besitzer)
    status, stand = tun(action="waehlen", art="stimme", modell=STIMME)
    assert stand["sprache"]["wahl"]["stimme"] == STIMME
    _warte(besitzer)
    status, stand = tun(action="sprecher", modell=STIMME, stimme="M2")
    eintrag = next(m for m in stand["sprache"]["modelle"]["stimme"] if m["id"] == STIMME)
    assert eintrag["sprecher"] == "M2" and eintrag["da"] is True and eintrag["gb"] == 0.2
    status, stand = tun(action="loeschen", art="stimme", modell=STIMME)
    assert status == 200 and stand["sprache"]["wahl"]["stimme"] == "", "geloescht ist abgewaehlt"
    for unsinn in ({"action": "laden", "art": "stimme", "modell": "x"},
                   {"action": "laden", "art": "stimme", "modell": ""},
                   {"action": "laden", "art": "", "modell": STIMME},
                   {"action": "laden", "art": "gehoer", "modell": STIMME},
                   {"action": "waehlen", "art": "stimme", "modell": "../x"},
                   {"action": "loeschen", "art": "bild", "modell": "boese/modell"},
                   {"action": "sprecher", "modell": STIMME, "stimme": "x"}):
        status, body = tun(**unsinn)
        assert status == 409 and body["error"] and body["error_en"] != body["error"], unsinn


@nur_mit_sh
def test_the_state_never_contains_what_was_said(client, besitzer, web_settings,  # noqa: F811
                                                capsys) -> None:
    _bereit(besitzer, STIMME, OHR)
    client("POST", "/api/sprechen", {"text": "Mein Geheimnis lautet Seerose."})
    _roh(client, "/api/mitschreiben", wav("Mein Geheimnis lautet Seerose."))
    stand = _json(client("GET", "/api/unsloth"))[1]
    assert "Seerose" not in json.dumps(stand) and "Seerose" not in "".join(capsys.readouterr())
    eigene = [d for d in web_settings.data_dir.rglob("*") if d.is_file()
              and d.name != "nachbau.log"]  # darin steht, was der Nachbau gefragt wurde
    assert all(b"Seerose" not in d.read_bytes() for d in eigene)

"""21.0.0: Unsloth Studio ansteuern -- mit dem Nachbau aus ``unsloth_nachbau.py``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from aquaticy import unsloth_setup as setup
from aquaticy import unsloth_studio as us
from tests import unsloth_nachbau as nachbau
from tests.unsloth_nachbau import (
    ANDERES_BILD,
    BILD,
    VIDEO,
    einbauen,
    installieren,
    rufe,
    verhalten,
)

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Der Nachbau ist ein sh-Skript")


@pytest.fixture
def studio(tmp_path):
    einbauen(tmp_path)
    eines = us.Studio(tmp_path)
    yield eines
    eines.stoppen()


def _prozesse(ordner: Path) -> int:
    """Wie viele Nachbauten aus diesem Ordner laufen."""
    anzahl = 0
    for eintrag in Path("/proc").iterdir():
        if eintrag.name.isdigit():
            try:
                umgebung = (eintrag / "environ").read_bytes()
                befehl = (eintrag / "cmdline").read_bytes()
            except OSError:
                continue
            anzahl += str(ordner / "studio").encode() in umgebung and b"nachbau" in befehl
    return anzahl


# -- Starten, anmelden, beenden ---------------------------------------------------------------


def test_it_starts_signs_in_and_stops(studio, tmp_path) -> None:
    assert not studio.laeuft()
    studio.starten()
    assert studio.laeuft()
    (start,) = rufe(tmp_path, "studio -H")
    assert "-H 127.0.0.1 -p 0 --api-only --disable-tools --no-cloudflare" in start["pfad"]
    # Verschluesselt, nur fuer diesen Benutzer -- und ohne Passwort im Klartext.
    datei = tmp_path / "unsloth" / "zugang.json"
    zugang = studio._zugang()
    assert len(zugang["passwort"]) >= 32 and zugang["schluessel"].startswith("sk-")
    assert zugang["passwort"].encode() not in datei.read_bytes()
    assert datei.stat().st_mode & 0o077 == 0
    studio.stoppen()
    assert not studio.laeuft() and _prozesse(tmp_path / "unsloth") == 0


def test_the_second_start_uses_the_same_key(studio, tmp_path) -> None:
    studio.starten()
    schluessel = studio._zugang()["schluessel"]
    studio.stoppen()
    studio.starten()
    assert studio._zugang()["schluessel"] == schluessel
    assert len(rufe(tmp_path, "/api/auth/login")) == 1, "nur beim ersten Mal mit Passwort"
    # Das Passwort steht nur beim allerersten Start in der Umgebung.
    erster, zweiter = rufe(tmp_path, "studio -H")
    assert "UNSLOTH_STUDIO_PASSWORD" in erster["umgebung"]
    assert "UNSLOTH_STUDIO_PASSWORD" not in zweiter["umgebung"]


@pytest.mark.parametrize("schaden", ["weg", "schluessel", "passwort", "kaputt"])
def test_a_lost_key_heals_itself(studio, tmp_path, schaden) -> None:
    studio.starten()
    zugang = studio._zugang()
    studio.stoppen()
    datei = tmp_path / "unsloth" / "zugang.json"
    if schaden == "weg":
        datei.unlink()
    elif schaden == "kaputt":  # etwa nach dem Beitritt zu einem Verbund: anderer Hauptschluessel
        datei.write_bytes(datei.read_bytes()[:-3] + b"xyz")
    else:
        studio._zugang_merken("falsch" if schaden == "passwort" else zugang["passwort"], "sk-alt")
    studio.starten()
    assert studio.laeuft()
    assert studio._ruf("GET", "/api/inference/images/status").status_code == 200


def test_secrets_never_reach_studio(studio, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MISTRAL_API_KEY", "geheim")
    monkeypatch.setenv("AQUATICY_GITHUB_TOKEN", "geheim")
    monkeypatch.setenv("HF_TOKEN", "geheim")
    studio.starten()
    (start,) = rufe(tmp_path, "studio -H")
    assert not {"MISTRAL_API_KEY", "AQUATICY_GITHUB_TOKEN", "HF_TOKEN"} & set(start["umgebung"])
    assert {"UNSLOTH_DISABLE_STATISTICS", "HF_HUB_DISABLE_TELEMETRY"} <= set(start["umgebung"])


def test_it_ends_with_aquaticy_even_after_kill_9(tmp_path) -> None:
    einbauen(tmp_path)
    code = ("import sys, time\nfrom aquaticy import unsloth_studio as us\n"
            f"us.studio({str(tmp_path)!r}).starten()\nprint('bereit', flush=True)\n"
            "time.sleep(60)\n")
    kind = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE,
                            cwd=Path(__file__).parent.parent)
    try:
        assert kind.stdout.readline() == b"bereit\n"
        assert _prozesse(tmp_path / "unsloth") >= 1
    finally:
        kind.kill()
        kind.wait()
        kind.stdout.close()
    ende = time.monotonic() + 10
    while _prozesse(tmp_path / "unsloth") and time.monotonic() < ende:
        time.sleep(0.05)
    assert _prozesse(tmp_path / "unsloth") == 0


def test_a_broken_program_says_so(studio, tmp_path) -> None:
    verhalten(tmp_path, startet_nicht=True)
    with pytest.raises(us.StudioFehler, match="startet nicht"):
        studio.starten()
    assert not studio.laeuft()
    assert "kaputt" in (tmp_path / "unsloth" / "studio.log").read_text()


def test_stop_works_while_it_still_starts(studio, tmp_path) -> None:
    verhalten(tmp_path, startzeit=30)
    beginn = time.monotonic()
    with pytest.raises(us.Abgebrochen):
        studio.starten(abbruch=lambda: time.monotonic() - beginn > 0.3)
    assert time.monotonic() - beginn < 10
    assert _prozesse(tmp_path / "unsloth") == 0


def test_not_without_setup_and_not_during_setup(tmp_path) -> None:
    with pytest.raises(us.StudioFehler, match="noch nicht eingerichtet"):
        us.Studio(tmp_path).starten()
    einbauen(tmp_path)
    with setup._sperre(tmp_path) as frei:
        assert frei
        with pytest.raises(us.StudioFehler, match="gerade eingerichtet"):
            us.Studio(tmp_path).starten()


def test_it_stops_when_nobody_needs_it(studio, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(us, "LEERLAUF_SEKUNDEN", 0.3)
    studio.starten()
    ende = time.monotonic() + 10
    while studio.laeuft() and time.monotonic() < ende:
        time.sleep(0.05)
    assert not studio.laeuft() and _prozesse(tmp_path / "unsloth") == 0


# -- Katalog und Auswahl ----------------------------------------------------------------------


def test_the_catalog_only_offers_models_that_create(studio) -> None:
    studio.starten()
    bilder = {m["id"]: m for m in studio.modelle("bild")}
    assert BILD in bilder and bilder[BILD] == {
        "id": BILD, "art": "bild", "name": "Z-Image-Turbo", "empfohlen": True}
    assert not [i for i in bilder if "Edit" in i or "Kontext" in i or "Layered" in i]
    assert [m["name"] for m in studio.modelle("video") if m.get("empfohlen")] == [
        "Wan2.2-TI2V-5B"]
    katalog = studio.katalog()
    assert katalog["gpu"] == "NVIDIA GeForce RTX 4070" and katalog["video"] is True
    studio.stoppen()
    assert studio.modelle("bild"), "die Auswahl braucht kein laufendes Studio"


def test_only_known_models_can_be_chosen(studio, tmp_path) -> None:
    studio.starten()
    installieren(tmp_path, BILD, VIDEO)
    studio.waehlen("bild", BILD)
    assert studio.wahl("bild") == BILD and studio.wahl("video") == ""
    for fremd in ("boese/modell", "../../etc/passwd", "https://boese.example/x", VIDEO,
                  "unsloth/Qwen-Image-Edit-2511-GGUF"):
        with pytest.raises(us.StudioFehler):
            studio.waehlen("bild", fremd)
    with pytest.raises(us.StudioFehler):
        studio.waehlen("ton", BILD)
    assert studio.wahl("bild") == BILD
    studio.waehlen("bild", "")
    assert studio.wahl("bild") == ""


def test_a_choice_from_a_changed_file_is_not_trusted(studio, tmp_path) -> None:
    (tmp_path / "unsloth" / "wahl.json").write_text(json.dumps({"bild": "../../x", "video": 5}))
    assert studio.wahl("bild") == "" and studio.wahl("video") == ""
    studio.starten()
    (tmp_path / "unsloth" / "wahl.json").write_text(json.dumps({"bild": "fremd/modell"}))
    with pytest.raises(us.StudioFehler, match="kennt Unsloth Studio nicht"):
        studio.bild("ein Fuchs", studio.wahl("bild"))
    assert not rufe(tmp_path, "/images/load")


# -- Laden ------------------------------------------------------------------------------------


def test_loading_reports_progress(studio, tmp_path) -> None:
    verhalten(tmp_path, ladezeit=1.6)
    staende: list[dict] = []
    studio.vorbereiten("bild", BILD, staende.append)
    phasen = [s["phase"] for s in staende]
    assert phasen[:2] == ["starten", "suchen"] and "laden" in phasen
    geladen = [s["geladen"] for s in staende if s["phase"] == "laden"]
    assert geladen == sorted(geladen) and geladen[-1] > 0
    assert {s["gesamt"] for s in staende if s["phase"] == "laden"} == {8_000_000_000}
    (auftrag,) = rufe(tmp_path, "/images/load")[:1]
    assert auftrag["koerper"]["model_path"] == BILD
    assert auftrag["koerper"]["gguf_filename"] == "Z-Image-Turbo-Q4_K_M.gguf"


def test_a_loaded_model_is_not_loaded_again(studio, tmp_path) -> None:
    studio.vorbereiten("bild", BILD)
    studio.vorbereiten("bild", BILD)
    assert len([r for r in rufe(tmp_path, "/images/load") if r["pfad"].endswith("/load")]) == 1


def test_without_internet_the_known_file_still_works(studio, tmp_path) -> None:
    studio.vorbereiten("bild", BILD)
    studio.stoppen()
    verhalten(tmp_path, ohne_netz=True)
    assert studio.bild("ein Fuchs", BILD).daten.startswith(b"\x89PNG")
    with pytest.raises(us.StudioFehler, match="Internetverbindung"):
        studio.vorbereiten("bild", ANDERES_BILD)


@pytest.mark.parametrize(("stellung", "text"), [
    ({"passt_nicht": "x", "passt_nicht_code": "unified-memory-load"}, "Speicher"),
    ({"passt_nicht": "x", "passt_nicht_code": "needs_pytorch"}, "PyTorch"),
    ({"passt_nicht": "This GGUF needs /home/anna/geheim/x.gguf"}, "Unsloth Studio meldet"),
    ({"fehlt_bytes": 10**18}, "Zu wenig Platz"),
    ({"ladefehler": "ProxyError: 403 Forbidden"}, "Internetverbindung"),
    ({"ladefehler": "CUDA out of memory"}, "Speicher reicht"),
    ({"ladefehler": "Unknown tensor"}, "ließ sich nicht laden"),
])
def test_problems_are_named_in_plain_words(studio, tmp_path, stellung, text) -> None:
    verhalten(tmp_path, **stellung)
    with pytest.raises(us.StudioFehler, match=text) as fehler:
        studio.vorbereiten("bild", BILD)
    assert "/home/anna" not in str(fehler.value), "keine Pfade in Meldungen"


def test_cancelling_a_download_tells_studio(studio, tmp_path) -> None:
    verhalten(tmp_path, ladezeit=60)
    stopp = threading.Event()
    threading.Timer(1.0, stopp.set).start()
    beginn = time.monotonic()
    with pytest.raises(us.Abgebrochen):
        studio.vorbereiten("bild", BILD, abbruch=stopp.is_set)
    assert time.monotonic() - beginn < 8
    (auftrag,) = [r for r in rufe(tmp_path, "/images/load") if r["pfad"].endswith("/load")]
    (ende,) = rufe(tmp_path, "/images/unload")
    assert ende["koerper"] == {"expected_load_id": auftrag["koerper"]["load_token"]}


# -- Bilder -----------------------------------------------------------------------------------


@pytest.mark.parametrize(("format_", "masse"), [
    ("quadrat", (1024, 1024)), ("quer", (1344, 768)), ("hoch", (768, 1344)),
    ("unsinn", (1024, 1024))])
def test_an_image_has_the_wanted_shape(studio, tmp_path, format_, masse) -> None:
    werk = studio.bild("ein Fuchs im Schnee", BILD, format_)
    assert (werk.breite, werk.hoehe) == masse and werk.mime == "image/png"
    assert werk.modell == "Z-Image-Turbo"
    (auftrag,) = [r for r in rufe(tmp_path, "/images/generate") if r["pfad"].endswith("generate")]
    assert auftrag["koerper"] == {"prompt": "ein Fuchs im Schnee", "width": masse[0],
                                  "height": masse[1]}


def test_without_a_graphics_card_images_are_smaller(studio, tmp_path) -> None:
    verhalten(tmp_path, gpu=False)
    werk = studio.bild("ein Fuchs", BILD, "quer")
    assert (werk.breite, werk.hoehe) == (640, 384)


def test_a_graphics_card_is_found_without_pytorch(studio, tmp_path) -> None:
    """Studio nennt dann "device_backend: cpu", obwohl die Karte rechnet. Vorher hiess das bei
    Aquaticy: keine Grafikkarte, also kleine Bilder und eine falsche Meldung."""
    studio.starten()
    assert studio.katalog()["beschleunigt"] and studio.katalog()["video"]
    assert studio.bild("ein Fuchs", BILD, "quer").breite == 1344
    assert studio.vorbereiten("bild", BILD) == ""


def test_an_unused_graphics_card_is_explained(studio, tmp_path) -> None:
    """Etwa bei einem alten Treiber: Studio rechnet dann mit dem Prozessor, also kleiner."""
    verhalten(tmp_path, karte_steht="The CUDA build of the engine does not run on this PC.")
    studio.vorbereitung.starten("bild", BILD)
    ende = time.monotonic() + 15
    while not studio.vorbereitung.zustand().get("fertig"):
        assert time.monotonic() < ende
        time.sleep(0.05)
    assert studio.vorbereitung.zustand()["hinweis"] == (
        "Die Grafikkarte rechnet nicht mit, deshalb dauert es länger. Unsloth Studio meldet: The "
        "CUDA build of the engine does not run on this PC.")
    assert studio.bild("ein Fuchs", BILD, "quer").breite == 640


def test_nothing_stays_behind_in_studio(studio, tmp_path) -> None:
    studio.bild("ein Fuchs", BILD)
    (weg,) = [r for r in rufe(tmp_path, "/images/gallery/") if r["methode"] == "DELETE"]
    kennung = weg["pfad"].rsplit("/", 1)[1]
    assert studio._ruf("GET", f"/api/inference/images/gallery/{kennung}/file").status_code == 404


def test_leftovers_from_a_crash_disappear(studio, tmp_path) -> None:
    """Wird Aquaticy mitten im Rechnen beendet, holt das fertige Bild niemand mehr ab."""
    ordner = setup.studio_ordner(tmp_path)
    alt, neu = time.time() - us.RESTE_SEKUNDEN - 60, time.time() - 600
    zeiten = {"images/alt.png": alt, "images/neu.png": neu, "videos/alt.mp4": alt,
              "videos/.jobs/alt.json": alt, "videos/.jobs/neu.json": neu, "logs/alt.log": alt}
    for name, zeit in zeiten.items():
        datei = ordner / name
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_text("die Beschreibung")
        os.utime(datei, (zeit, zeit))
    studio.starten()
    assert {name for name in zeiten if (ordner / name).exists()} == {
        "images/neu.png", "videos/.jobs/neu.json", "logs/alt.log"}
    assert max(us.BILD_SEKUNDEN, us.VIDEO_SEKUNDEN) < us.RESTE_SEKUNDEN


def test_progress_while_it_computes(studio, tmp_path) -> None:
    verhalten(tmp_path, rechenzeit=1.6)
    staende: list[dict] = []
    studio.bild("ein Fuchs", BILD, fortschritt=staende.append)
    rechnen = [s for s in staende if s["phase"] == "rechnen"]
    assert rechnen and {s["gesamt"] for s in rechnen} == {8}


def test_stop_reaches_the_graphics_card(studio, tmp_path) -> None:
    studio.vorbereiten("bild", BILD)
    verhalten(tmp_path, rechenzeit=60)
    stopp = threading.Event()
    threading.Timer(0.8, stopp.set).start()
    beginn = time.monotonic()
    with pytest.raises(us.Abgebrochen):
        studio.bild("ein Fuchs", BILD, abbruch=stopp.is_set)
    assert time.monotonic() - beginn < 8 and rufe(tmp_path, "/images/generate/cancel")
    verhalten(tmp_path, rechenzeit=0)
    assert studio.bild("ein Fuchs", BILD).daten, "danach geht es normal weiter"


def test_if_stop_is_ignored_studio_is_closed(studio, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(us, "STOPP_SEKUNDEN", 0.5)
    studio.vorbereiten("bild", BILD)
    verhalten(tmp_path, rechenzeit=60, stopp_wirkt_nicht=True)
    beginn = time.monotonic()
    with pytest.raises(us.Abgebrochen):
        studio.bild("ein Fuchs", BILD, abbruch=lambda: time.monotonic() - beginn > 0.6)
    assert not studio.laeuft() and _prozesse(tmp_path / "unsloth") == 0


@pytest.mark.parametrize(("stellung", "text"), [
    ({"malfehler": "Out of memory"}, "Out of memory"), ({"kaputt": True}, "kein Bild"),
    ({"stirbt": True}, "unerwartet zu Ende")])
def test_a_failed_image_is_an_error_not_a_picture(studio, tmp_path, stellung, text) -> None:
    studio.vorbereiten("bild", BILD)
    verhalten(tmp_path, **stellung)
    with pytest.raises(us.StudioFehler, match=text):
        studio.bild("ein Fuchs", BILD)


def test_after_a_crash_the_next_image_works(studio, tmp_path) -> None:
    studio.vorbereiten("bild", BILD)
    verhalten(tmp_path, stirbt=True)
    with pytest.raises(us.StudioFehler):
        studio.bild("ein Fuchs", BILD)
    verhalten(tmp_path, stirbt=False)
    assert studio.bild("ein Fuchs", BILD).daten.startswith(b"\x89PNG")


@pytest.mark.parametrize("text", ["", "   ", "x" * 2001])
def test_empty_and_endless_descriptions_are_refused(studio, tmp_path, text) -> None:
    with pytest.raises(us.StudioFehler):
        studio.bild(text, BILD)
    assert not rufe(tmp_path)


def test_two_wishes_wait_for_each_other(studio, tmp_path) -> None:
    studio.vorbereiten("bild", BILD)
    verhalten(tmp_path, rechenzeit=1.0)
    ergebnis: list[int] = []
    gesehen: list[str] = []
    zwei = [threading.Thread(target=lambda: ergebnis.append(len(studio.bild(
        "ein Fuchs", BILD, fortschritt=lambda s: gesehen.append(s["phase"])).daten)))
        for _ in range(2)]
    for faden in zwei:
        faden.start()
    for faden in zwei:
        faden.join(20)
    assert len(ergebnis) == 2 and "warten" in gesehen


# -- Videos -----------------------------------------------------------------------------------


@pytest.mark.parametrize(("format_", "sekunden", "groesse", "dauer"), [
    ("quer", 0, "1280x704", "5"), ("hoch", 5, "704x1280", "5"), ("quadrat", 4, "1280x704", "4"),
    ("quer", 2.4, "1280x704", "2.4")])
def test_a_video_uses_what_the_model_offers(studio, tmp_path, format_, sekunden, groesse,
                                            dauer) -> None:
    werk = studio.video("Wellen am Strand", VIDEO, format_, sekunden)
    assert werk.mime == "video/mp4" and werk.daten == nachbau.mp4("Wellen am Strand")
    (auftrag,) = [r for r in rufe(tmp_path, "/v1/videos") if r["methode"] == "POST"]
    assert auftrag["koerper"]["size"] == groesse
    assert auftrag["koerper"].get("seconds") == dauer
    assert [r for r in rufe(tmp_path, "/v1/videos/") if r["methode"] == "DELETE"]


def test_a_video_needs_a_graphics_card(studio, tmp_path) -> None:
    verhalten(tmp_path, gpu=False)
    with pytest.raises(us.StudioFehler, match="Grafikkarte"):
        studio.video("Wellen", VIDEO)
    assert not rufe(tmp_path, "/video/load")


def test_stopping_a_video_stops_the_computer(studio, tmp_path) -> None:
    studio.vorbereiten("video", VIDEO)
    verhalten(tmp_path, rechenzeit=60)
    beginn = time.monotonic()
    with pytest.raises(us.Abgebrochen):
        studio.video("Wellen", VIDEO, abbruch=lambda: time.monotonic() - beginn > 0.5)
    assert rufe(tmp_path, "/video/generate/cancel")
    assert [r for r in rufe(tmp_path, "/v1/videos/") if r["methode"] == "DELETE"]


@pytest.mark.parametrize(("stellung", "text"), [({"malfehler": "Out of memory"}, "nicht gelungen"),
                                                ({"kaputt": True}, "kein Video")])
def test_a_failed_video_is_an_error(studio, tmp_path, stellung, text) -> None:
    verhalten(tmp_path, **stellung)
    with pytest.raises(us.StudioFehler, match=text):
        studio.video("Wellen", VIDEO)


# -- Installieren -----------------------------------------------------------------------------


def _warte(bedingung, sekunden: float = 15) -> None:
    ende = time.monotonic() + sekunden
    while not bedingung():
        assert time.monotonic() < ende, "dauert zu lange"
        time.sleep(0.05)


def test_a_model_installs_in_the_background(studio, tmp_path) -> None:
    verhalten(tmp_path, ladezeit=1.2)
    lader = studio.vorbereitung
    lader.starten("bild", BILD)
    assert lader.zustand()["laeuft"] is True
    _warte(lambda: lader.zustand().get("phase") == "laden")
    _warte(lambda: lader.zustand().get("fertig"))
    assert lader.zustand()["laeuft"] is False and not lader.zustand()["fehler"]


def test_the_first_model_stays_the_standard(studio, tmp_path) -> None:
    """21.1.4: Installieren macht nur das erste zum Standard. Ein zweites kommt dazu."""
    verhalten(tmp_path, ladezeit=1.0)
    lader = studio.vorbereitung
    lader.starten("bild", BILD)
    _warte(lambda: lader.zustand().get("phase") == "laden")
    lader.starten("bild", ANDERES_BILD)
    _warte(lambda: lader.zustand().get("fertig"))
    assert lader.zustand()["modell"] == ANDERES_BILD
    assert studio.installiert("bild") == [BILD, ANDERES_BILD] and studio.standard("bild") == BILD
    _warte(lambda: not studio._geladen("bild")["loaded"])  # Den Grafikspeicher braucht es nicht.


def test_cancel_and_errors_while_loading(studio, tmp_path) -> None:
    verhalten(tmp_path, ladezeit=60)
    lader = studio.vorbereitung
    lader.starten("bild", BILD)
    _warte(lambda: lader.zustand().get("phase") == "laden")
    lader.abbrechen()
    assert lader.zustand() == {"laeuft": False}
    _warte(lambda: rufe(tmp_path, "/images/unload"))
    verhalten(tmp_path, ladezeit=0, ladefehler="CUDA out of memory")
    lader.starten("bild", BILD)
    _warte(lambda: not lader.zustand()["laeuft"])
    assert "Speicher reicht" in lader.zustand()["fehler"]


# -- Kleine Helfer ----------------------------------------------------------------------------


def test_messages_from_studio_lose_their_paths() -> None:
    assert us.meldung("Failed: /home/anna/.cache/hub/x.gguf missing") == "Failed: …/x.gguf missing"
    assert us.meldung(r"Failed: C:\Users\Anna\x.gguf") == "Failed: …/x.gguf"
    assert len(us.meldung("x" * 999)) == 300 and us.meldung(None) == ""


@pytest.mark.parametrize(("kennung", "name"), [
    ("unsloth/Z-Image-Turbo-GGUF", "Z-Image-Turbo"), ("unsloth/LTX-2.5-GGUF", "LTX-2.5"),
    ("a/b_gguf", "b"), ("ohne", "ohne")])
def test_names_are_short(kennung, name) -> None:
    assert us.anzeigename(kennung) == name

"""21.0.2: Die Grafikkarte wurde erkannt, und trotzdem liess sich kein Modell laden.

"The native engine could not start: sd-cli is a build this device already recorded as unable to
run." Studios Bildprogramm braucht ``libgomp.so.1`` und bringt sie nicht mit. Auf vielen
Linux-Rechnern fehlt sie. llama.cpp liegt daneben und hat eine Kopie: Die bekommt Studio jetzt.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

import pytest

from aquaticy import unsloth_setup as setup
from aquaticy import unsloth_studio as us
from tests.seite import gesendet, seite
from tests.test_v2100_setup import _an, _client  # noqa: F401 -- _an gilt fuer jeden Test hier
from tests.test_v2100_web import _oeffnen, _stand, offen  # noqa: F401 -- offen ist der Browser
from tests.unsloth_nachbau import (
    BILD,
    GESPERRT,
    OHNE_GOMP,
    VIDEO,
    einbauen,
    rufe,
    studio_ordner,
    verhalten,
)

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Der Nachbau ist ein sh-Skript")
STARTET_NICHT = "Das Bildprogramm von Unsloth Studio startet nicht. "
DOES_NOT_START = "Unsloth Studio's image program does not start. "


def _llama(data_dir: Path, inhalt: bytes = b"gomp", name: str = setup.GOMP) -> Path:
    """llama.cpp, wie der echte Installer es ablegt: die Bibliothek zwischen vielen anderen."""
    ordner = studio_ordner(data_dir) / "llama.cpp" / "build" / "bin"
    ordner.mkdir(parents=True, exist_ok=True)
    for andere in ("libggml-base.so.0", "libggml-cuda.so", "llama-server"):
        (ordner / andere).write_bytes(b"passt nicht zum Bildprogramm")
    datei = ordner / name
    datei.write_bytes(inhalt)
    os.utime(datei, ns=(1_700_000_000_123_456_789,) * 2)
    return datei


def _bibliotheken(data_dir: Path) -> Path:
    return data_dir / "unsloth" / "bibliotheken"


@pytest.fixture
def ohne_gomp(monkeypatch, tmp_path):
    """Ein Linux ohne libgomp, auch wenn dieser Rechner sie hat."""
    monkeypatch.delenv("LD_LIBRARY_PATH", raising=False)
    monkeypatch.setattr(setup, "linux_fehlt", lambda bibliothek, umgebung: True)
    einbauen(tmp_path, gomp_fehlt=True)


@pytest.fixture
def paketverwaltung(monkeypatch):
    """Ein Linux mit genau dieser Paketverwaltung (oder ohne)."""
    echt = shutil.which

    def stelle(name: str) -> None:
        monkeypatch.setattr(us.shutil, "which", lambda programm, *a, **k: (
            (f"/usr/bin/{name}" if programm == name else None)
            if programm in us.PAKETE else echt(programm, *a, **k)))

    return stelle


def _waehlen(data_dir: Path, art: str = "bild", modell: str = BILD) -> dict[str, object]:
    """Waehlt ein Modell wie in den Einstellungen und wartet, bis es geladen ist oder nicht."""
    studio = us.Studio(data_dir)
    try:
        studio.vorbereitung.starten(art, modell)
        ende = time.monotonic() + 20
        while studio.vorbereitung.zustand()["laeuft"]:
            assert time.monotonic() < ende, "dauert zu lange"
            time.sleep(0.05)
        return studio.vorbereitung.zustand()
    finally:
        studio.stoppen()


def _fehler(data_dir: Path, art: str = "bild", modell: str = BILD) -> us.StudioFehler:
    studio = us.Studio(data_dir)
    try:
        with pytest.raises(us.StudioFehler) as fehler:
            studio.laden(art, modell)
        return fehler.value
    finally:
        studio.stoppen()


# -- Der Fehler selbst ------------------------------------------------------------------------


@pytest.mark.parametrize(("art", "modell"), [("bild", BILD), ("video", VIDEO)])
def test_a_model_loads_although_linux_lacks_the_library(tmp_path, ohne_gomp, art, modell) -> None:
    _llama(tmp_path)
    stand = _waehlen(tmp_path, art, modell)
    assert stand["fertig"] and not stand["fehler"], stand


def test_after_many_failed_tries_it_simply_works(tmp_path, ohne_gomp) -> None:
    """So sah es beim Nutzer aus: Studio hat das Programm gesperrt, auch ueber Neustarts hinaus."""
    for _ in range(3):
        assert "libgomp.so.1" in str(_waehlen(tmp_path)["fehler"])
    assert (studio_ordner(tmp_path) / "gesperrt").exists()
    _llama(tmp_path)
    studio = us.Studio(tmp_path)
    try:
        werk = studio.bild("ein Fuchs", BILD)
        assert werk.daten.startswith(b"\x89PNG") and werk.breite == 1024, "die Karte rechnet mit"
        assert studio.katalog()["beschleunigt"] and studio.katalog()["video"]
    finally:
        studio.stoppen()


# -- Hat Linux die Bibliothek? ----------------------------------------------------------------


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Fragt den Lader von Linux")
def test_linux_itself_says_whether_it_is_missing(tmp_path, monkeypatch) -> None:
    """Ohne Nachbau, mit dem echten Lader: einmal da, einmal nicht, einmal nur als Kopie da."""
    ctypes.CDLL("libm.so.6")
    echte = re.search(r"\S+/libm[-.]\S+", Path("/proc/self/maps").read_text(encoding="utf-8"))
    assert echte
    umgebung = setup.umgebung(tmp_path)
    assert not setup.linux_fehlt("libm.so.6", umgebung)
    assert setup.linux_fehlt("libgibtesnicht.so.1", umgebung)
    monkeypatch.setattr(setup, "GOMP", "libgibtesnicht.so.1")
    _llama(tmp_path, Path(echte.group()).read_bytes(), "libgibtesnicht.so.1")
    ordner = setup.bibliotheken(tmp_path)
    assert not setup.linux_fehlt("libgibtesnicht.so.1", {**umgebung, "LD_LIBRARY_PATH": ordner})


@pytest.mark.parametrize("system", ["darwin", "win32"])
def test_only_linux_is_asked(monkeypatch, system) -> None:
    monkeypatch.setattr(setup.sys, "platform", system)
    monkeypatch.setattr(setup.subprocess, "run", None)
    assert setup.linux_fehlt(setup.GOMP, {}) is False


def test_no_answer_counts_as_there(monkeypatch) -> None:
    """Dann bleibt alles, wie es ist -- ein Start scheitert nie an dieser Frage."""
    def kaputt(*_: object, **__: object) -> None:
        raise OSError("kein /bin/sh")

    monkeypatch.setattr(setup.sys, "platform", "linux")
    monkeypatch.setattr(setup.subprocess, "run", kaputt)
    assert setup.linux_fehlt(setup.GOMP, {}) is False


# -- Die Kopie --------------------------------------------------------------------------------


@pytest.mark.parametrize("vorher", ["", "/opt/eigenes", "/opt/eigenes:/opt/zwei"])
def test_the_own_search_path_stays_in_front(tmp_path, monkeypatch, ohne_gomp, vorher) -> None:
    """Ein leerer Eintrag hiesse "der aktuelle Ordner" -- den gibt es nie."""
    monkeypatch.setenv("LD_LIBRARY_PATH", vorher)
    _llama(tmp_path)
    assert _waehlen(tmp_path)["fertig"]
    (start,) = rufe(tmp_path, "studio -H")
    assert start["suchpfad"].split(":") == [
        *(p for p in vorher.split(":") if p), str(_bibliotheken(tmp_path))]


def test_a_linux_with_the_library_stays_as_it_is(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("LD_LIBRARY_PATH", raising=False)
    monkeypatch.setattr(setup, "linux_fehlt", lambda bibliothek, umgebung: False)
    einbauen(tmp_path)
    _llama(tmp_path)
    assert _waehlen(tmp_path)["fertig"]
    (start,) = rufe(tmp_path, "studio -H")
    assert start["suchpfad"] is None and not _bibliotheken(tmp_path).exists()


def test_only_this_one_file_and_only_when_it_changes(tmp_path) -> None:
    """Studio sperrt ein Programm, das nicht startete, bis sich eine Bibliothek aendert.

    Bekaeme sie bei jedem Start ein neues Datum, pruefte Studio jedes Mal alles von vorn.
    """
    einbauen(tmp_path)
    assert setup.bibliotheken(tmp_path) == "", "Niemand hat eine Kopie."
    vorbild, ordner = _llama(tmp_path), _bibliotheken(tmp_path)
    assert setup.bibliotheken(tmp_path) == str(ordner)
    kopie = ordner / setup.GOMP
    erste = kopie.stat()
    assert [p.name for p in ordner.iterdir()] == [setup.GOMP] and ordner.stat().st_mode & 0o077 == 0
    assert kopie.read_bytes() == b"gomp" and erste.st_mtime_ns == vorbild.stat().st_mtime_ns
    assert setup.bibliotheken(tmp_path) == str(ordner)
    assert (kopie.stat().st_ino, kopie.stat().st_ctime_ns) == (erste.st_ino, erste.st_ctime_ns)
    _llama(tmp_path, b"eine neue Fassung von Unsloth")
    assert setup.bibliotheken(tmp_path) == str(ordner)
    assert kopie.read_bytes() == b"eine neue Fassung von Unsloth"
    assert not list((tmp_path / "unsloth").glob(".gomp*")), "nichts bleibt liegen"


def test_a_full_disk_is_no_reason_not_to_start(tmp_path, monkeypatch, ohne_gomp,
                                               paketverwaltung) -> None:
    _llama(tmp_path)
    paketverwaltung("apt-get")

    def voll(quelle: Path, ziel: Path) -> None:
        ziel.write_bytes(b"halb")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(setup.shutil, "copy2", voll)
    assert "libgomp1" in str(_fehler(tmp_path)), "Dann sagt Aquaticy, was fehlt."
    assert not list((tmp_path / "unsloth").glob(".gomp*"))


def test_removing_unsloth_removes_the_copy(tmp_path) -> None:
    einbauen(tmp_path)
    _llama(tmp_path)
    assert setup.bibliotheken(tmp_path)
    setup.entfernen(tmp_path)
    assert not _bibliotheken(tmp_path).exists()


# -- Nach dem Aktualisieren versucht Studio es noch einmal ------------------------------------


@pytest.mark.parametrize("aelter", [False, True])
def test_the_setup_lifts_the_lock(tmp_path, aelter) -> None:
    skript = {"nachher": 'echo \'{"ohne_sperre": true}\' > "$UNSLOTH_STUDIO_HOME/nachbau.json"'}
    setup.einrichten(tmp_path, client=_client(**(skript if aelter else {})))
    (ruf,) = rufe(tmp_path, "/api/settings/diffusion-accelerator-fallback")
    assert ruf["methode"] == "DELETE"
    assert setup.stand(tmp_path)["eingerichtet"] and not setup.stand(tmp_path)["fehler"]


# -- Was Aquaticy sagt, wenn es nicht geht ----------------------------------------------------


@pytest.mark.parametrize(("name", "befehl"), [
    ("apt-get", "sudo apt-get update && sudo apt-get install -y libgomp1"),
    ("dnf", "sudo dnf install -y libgomp"), ("pacman", "sudo pacman -S gcc-libs"),
    ("zypper", "sudo zypper install libgomp1")])
def test_the_missing_library_and_its_command(tmp_path, ohne_gomp, paketverwaltung, name,
                                             befehl) -> None:
    paketverwaltung(name)
    for _ in range(2):  # Beim zweiten Mal ist das Programm gesperrt und der Grund gekuerzt.
        fehler = _fehler(tmp_path)
        assert str(fehler) == (f"{STARTET_NICHT}Deinem Linux fehlt libgomp.so.1. "
                               f"Installiere es im Terminal mit: {befehl}")
        assert fehler.en == (f"{DOES_NOT_START}Your Linux is missing libgomp.so.1. "
                             f"Install it in the terminal with: {befehl}")


@pytest.mark.parametrize("laenge", range(300, 401, 20))
def test_the_reason_may_be_cut_anywhere(tmp_path, paketverwaltung, laenge) -> None:
    """Je laenger der Pfad, desto weniger bleibt vom Grund: "libgomp.so.1: cannot open )"."""
    einbauen(tmp_path)
    paketverwaltung("apt-get")
    grund = f"{'x' * 300}: {OHNE_GOMP}"[:laenge]
    (tmp_path / "unsloth" / "studio.log").write_text(json.dumps({"event": (
        f"the cpu stable-diffusion.cpp build cannot start on this PC ({grund}); it is "
        "downloaded again after an update")}) + "\n", encoding="utf-8")
    fehler = str(us.Studio(tmp_path)._bildprogramm_fehler(us.StudioFehler(GESPERRT)))
    ganz = "libgomp.so.1:" in grund
    assert ("sudo apt-get install -y libgomp1" in fehler) is ganz
    assert fehler.startswith(STARTET_NICHT + ("Deinem Linux" if ganz else "Aktualisiere Unsloth"))


@pytest.mark.parametrize(("grund", "deutsch", "englisch"), [
    ("error while loading shared libraries: libselten.so.3: cannot open shared object file: No "
     "such file or directory",
     "Deinem Linux fehlt libselten.so.3. Installiere das Paket dazu und versuche es noch einmal.",
     "Your Linux is missing libselten.so.3. Install the package for it and try again."),
    ("/lib/x86_64-linux-gnu/libc.so.6: version `GLIBC_2.34' not found (required by sd-cli)",
     "Dein Linux ist dafür zu alt. Es braucht etwa Ubuntu 22.04, Debian 12 oder neuer.",
     "Your Linux is too old for it. It needs something like Ubuntu 22.04, Debian 12 or newer."),
    ("Permission denied",
     "Aktualisiere Unsloth und versuche es noch einmal. Unsloth Studio meldet: the dynamic loader "
     "refused it: …/sd-cli: Permission denied",
     "Update Unsloth and try again. Unsloth Studio reports: the dynamic loader refused it: "
     "…/sd-cli: Permission denied"),
])
def test_other_reasons_in_plain_words(tmp_path, grund, deutsch, englisch) -> None:
    einbauen(tmp_path, bildprogramm=grund)
    for art, modell in (("bild", BILD), ("bild", BILD)):
        fehler = _fehler(tmp_path, art, modell)
        assert str(fehler) == STARTET_NICHT + deutsch
        assert fehler.en == DOES_NOT_START + englisch


def test_without_any_reason_it_still_helps(tmp_path) -> None:
    einbauen(tmp_path, ladefehler=GESPERRT)
    fehler = _fehler(tmp_path)
    assert str(fehler) == STARTET_NICHT + "Aktualisiere Unsloth und versuche es noch einmal."
    assert fehler.en == DOES_NOT_START + "Update Unsloth and try again."


@pytest.mark.parametrize("grund", [
    "stable-diffusion.cpp: unknown tensor", "Corrupt GGUF header",
    "The native engine could not be installed: GitHub asks for a pause"])
def test_other_errors_stay_as_they_are(tmp_path, grund) -> None:
    einbauen(tmp_path, ladefehler=grund)
    assert str(_fehler(tmp_path)).endswith(f"Unsloth Studio meldet: {grund}")


def test_after_installing_it_works_without_the_copy(tmp_path, monkeypatch, ohne_gomp) -> None:
    assert "libgomp.so.1" in str(_waehlen(tmp_path)["fehler"])
    monkeypatch.setattr(setup, "linux_fehlt", lambda bibliothek, umgebung: False)
    verhalten(tmp_path, gomp_fehlt=False)
    assert _waehlen(tmp_path)["fertig"]


# -- Die Karte ist da, rechnet aber nicht -----------------------------------------------------


def test_videos_name_the_true_reason(tmp_path, ohne_gomp, paketverwaltung) -> None:
    """Vorher: "Aquaticy findet hier keine" Grafikkarte -- obwohl sie danebenstand."""
    paketverwaltung("apt-get")
    for _ in range(3):  # beim Laden, und danach, weil Studio Videos fuer unmoeglich haelt
        assert "sudo apt-get install -y libgomp1" in str(_fehler(tmp_path, "video", VIDEO))
    assert us.Studio(tmp_path).katalog()["gpu"] == "NVIDIA GeForce RTX 4070"


def test_a_card_that_does_not_compute_is_not_missing(tmp_path) -> None:
    einbauen(tmp_path, bildprogramm="Permission denied")
    assert "Permission denied" in str(_fehler(tmp_path, "video", VIDEO))
    fehler = _fehler(tmp_path, "video", VIDEO)
    assert str(fehler).startswith("Unsloth Studio rechnet nicht auf deiner Grafikkarte.")
    assert fehler.en.startswith("Unsloth Studio does not compute on your graphics card.")


def test_after_an_update_the_card_counts_again(tmp_path, monkeypatch) -> None:
    """Der Nutzer aktualisiert Aquaticy: Die alte Auskunft "keine Karte" gilt dann nicht mehr."""
    einbauen(tmp_path, bildprogramm="Permission denied")
    _fehler(tmp_path)
    _fehler(tmp_path)
    studio = us.Studio(tmp_path)
    assert not studio.katalog()["beschleunigt"] and not studio.katalog()["video"]
    monkeypatch.setattr(us, "__version__", "99.0.0")
    assert studio.katalog()["beschleunigt"] and studio.katalog()["video"]
    _fehler(tmp_path)  # Jetzt hat auch die neue Fassung nachgesehen.
    assert not studio.katalog()["beschleunigt"] and not studio.katalog()["video"]


def test_without_a_card_an_update_does_not_invent_one(tmp_path, monkeypatch) -> None:
    einbauen(tmp_path, gpu=False)
    assert _waehlen(tmp_path)["fertig"]
    monkeypatch.setattr(us, "__version__", "99.0.0")
    assert not us.Studio(tmp_path).katalog()["beschleunigt"]
    assert "Aquaticy findet hier keine." in str(_fehler(tmp_path, "video", VIDEO))


# -- In den Einstellungen ---------------------------------------------------------------------


@pytest.mark.parametrize(("sprache", "text"), [
    ("de", "Noch einmal versuchen"), ("en", "Try again")])
def test_the_same_model_can_be_tried_again(offen, sprache, text) -> None:  # noqa: F811
    """In der Auswahl steht es schon. Noch einmal waehlen konnte man es deshalb nicht."""
    gescheitert = _stand(wahl={"bild": BILD, "video": ""}, laden={
        "laeuft": False, "art": "bild", "modell": BILD, "fehler": "Zu wenig Platz."})
    fertig = _stand(wahl={"bild": BILD, "video": ""}, laden={
        "laeuft": False, "art": "bild", "modell": BILD, "fertig": True})
    with seite(offen, {"/api/unsloth": lambda a: fertig if a.method == "POST" else gescheitert
                       }) as pg:
        pg.evaluate(f"setSprache('{sprache}')")
        _oeffnen(pg)
        pg.click(f"#medien-nochmal:has-text('{text}')")
        pg.wait_for_function("() => $('#medien-stand').classList.contains('ok')")
        assert [inhalt for inhalt in gesendet(pg, "/api/unsloth") if inhalt] == [
            {"action": "waehlen", "art": "bild", "modell": BILD}]
        assert not pg.is_visible("#medien-nochmal")


def test_the_settings_do_not_deny_the_card(offen) -> None:  # noqa: F811
    with seite(offen, {"/api/unsloth": _stand(beschleunigt=False, video=False)}) as pg:
        _oeffnen(pg)
        pg.wait_for_function("() => $('#medien-stand').textContent !== ''")
        assert pg.inner_text("#medien-stand") == (
            "Unsloth Studio rechnet nicht auf deiner Grafikkarte. Ein Bild dauert dann mehrere "
            "Minuten.")
        assert pg.inner_text("#medien-video-why") == (
            "Unsloth Studio rechnet nicht auf deiner Grafikkarte. Deshalb gehen hier keine Videos.")

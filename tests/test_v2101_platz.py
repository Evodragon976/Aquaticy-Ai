"""21.0.1: "Die Einrichtung ist gescheitert (StorageFull)" -- obwohl die Festplatte Platz hatte.

Aquaticys eigene Grenze von 400 MB gilt fuer Chats, Bilder und Dateien eines Kontos. Beim Einrichten
von Unsloth Studio zaehlte sie den ganzen Datenordner, samt Programmen und Sicherungen.
"""

from __future__ import annotations

import errno
import json
import os
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import bilder_chat, budget, media, messenger_install, privacy, sharding, website
from aquaticy import unsloth_setup as setup
from aquaticy import unsloth_studio as us
from tests.test_v2100_setup import _an, _client  # noqa: F401 -- _an gilt fuer jeden Test hier
from tests.unsloth_nachbau import BILD, einbauen, png, rufe, verhalten

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Der Nachbau ist ein sh-Skript")

GRENZE = 60_000


def _voll(data_dir: Path, name: str, teil: float = 3.0) -> Path:
    """Das Dreifache der Grenze (oder *teil* davon) in einem Ordner namens *name*."""
    datei = data_dir / name / "gross.bin"
    datei.parent.mkdir(parents=True, exist_ok=True)
    datei.write_bytes(b"x" * int(teil * GRENZE))
    budget.forget()
    return datei


def _eigenes(data_dir: Path, groesse: int = 100) -> list[Path]:
    """Was dem Nutzer gehoert und beim Aufraeumen als Erstes ginge."""
    dateien = [data_dir / "uploads" / "alt.png", data_dir / "dateien" / "bericht.pdf",
               data_dir / "media" / f"0000000000001-{'a' * 16}{media.AI_MARK}.png"]
    for datei in dateien:
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_bytes(b"x" * groesse)
    with sqlite3.connect(data_dir / "aquaticy.sqlite3") as db:
        db.execute("CREATE TABLE cache (key TEXT, value TEXT, expires_at REAL)")
        db.execute("INSERT INTO cache VALUES ('suche', 'treffer', 1)")
    db.close()
    return dateien


def _suche(data_dir: Path) -> int:
    db = sqlite3.connect(data_dir / "aquaticy.sqlite3")
    try:
        return int(db.execute("SELECT COUNT(*) FROM cache").fetchone()[0])
    finally:
        db.close()


# -- Einrichten -------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["llama.cpp", "signal-cli", "cloudflared", "cluster/backup-1",
                                  "sonstwas"])
def test_a_big_data_folder_does_not_stop_the_setup(tmp_path, monkeypatch, name) -> None:
    monkeypatch.setattr(budget, "MAX_BYTES", GRENZE)
    eigenes = _eigenes(tmp_path)
    gross = _voll(tmp_path, name)
    setup.einrichten(tmp_path, client=_client())
    stand = setup.stand(tmp_path)
    assert stand["eingerichtet"] and not stand["fehler"]
    assert us.Studio(tmp_path)._zugang()["schluessel"].startswith("sk-")
    assert all(datei.exists() for datei in (*eigenes, gross)), "dafuer raeumt niemand auf"
    assert _suche(tmp_path) == 1


def test_after_the_update_it_repairs_itself(tmp_path) -> None:
    """Genau der Stand nach dem Fehler: Das Programm ist da, der Zugang ging verloren."""
    ordner = einbauen(tmp_path)
    (tmp_path / "unsloth" / "fertig.json").unlink()
    (ordner / "auth").mkdir()
    (ordner / "auth" / "auth.json").write_text(json.dumps(
        {"passwort": "kennt niemand mehr", "schluessel": ["sk-weg"]}))
    (tmp_path / "unsloth" / "stand.json").write_text(json.dumps({
        "fassung": "21.0.0", "zeit": time.time(),
        "fehler": "Die Einrichtung ist gescheitert (StorageFull).", "abgebrochen": False}))
    assert "StorageFull" in setup.stand(tmp_path)["fehler"]
    assert setup.faellig(tmp_path), "die neue Fassung versucht es gleich beim ersten Start"
    setup.einrichten(tmp_path, client=_client())
    stand = setup.stand(tmp_path)
    assert stand["eingerichtet"] and not stand["fehler"]
    studio = us.Studio(tmp_path)
    try:
        assert studio.bild("ein Fuchs", BILD).daten.startswith(b"\x89PNG")
    finally:
        studio.stoppen()


def test_unsloth_may_live_on_another_disk(tmp_path) -> None:
    """Wer wenig Platz hat, legt den Ordner woanders hin und verweist darauf."""
    platte, daten = tmp_path / "platte", tmp_path / "daten"
    platte.mkdir()
    daten.mkdir()
    (daten / "unsloth").symlink_to(platte, target_is_directory=True)
    setup.einrichten(daten, client=_client())
    assert setup.stand(daten)["eingerichtet"] and (platte / "studio").is_dir()


def test_studio_runs_even_if_its_access_cannot_be_saved(tmp_path, monkeypatch) -> None:
    einbauen(tmp_path)
    studio = us.Studio(tmp_path)

    def kein_platz(*_: Any, **__: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(privacy, "write_private", kein_platz)
    try:
        for _ in range(2):  # Der zweite Start kennt den Zugang nicht und legt einen neuen an.
            studio.starten()
            assert studio.laeuft()
            studio.stoppen()
    finally:
        studio.stoppen()
    assert not (tmp_path / "unsloth" / "zugang.json").exists()
    assert len(rufe(tmp_path, "/api/auth/login")) == 2


# -- Was wirklich zum Speicher eines Kontos zaehlt --------------------------------------------


def test_programs_and_backups_are_not_personal_data(tmp_path) -> None:
    verbund = SimpleNamespace(dir=tmp_path / "cluster")
    orte = [messenger_install.managed_dir(tmp_path), website.managed_cloudflared(tmp_path),
            setup.wurzel(tmp_path), sharding.Manager(verbund, lambda: "").llama.root, verbund.dir]
    for ort in orte:
        assert ort.relative_to(tmp_path).parts[0] in budget.NICHT_GEZAEHLT, ort
        _voll(tmp_path, str(ort.relative_to(tmp_path)))
    (tmp_path / "notiz.txt").write_bytes(b"x" * 1000)
    assert budget.used_bytes(tmp_path, fresh=True) == 1000


@pytest.mark.parametrize("teil", [0.75, 3.0])
def test_programs_cost_no_pictures_in_the_terminal(tmp_path, monkeypatch, teil) -> None:
    """Im Terminal ist der Datenordner das Profil. Ein Programm darin verdraengte alte Uploads --
    oder es liess sich gar nichts mehr speichern.
    """
    monkeypatch.setattr(budget, "MAX_BYTES", GRENZE)
    eigenes = _eigenes(tmp_path, GRENZE // 15)
    _voll(tmp_path, "llama.cpp", teil)
    kennung, _ = media.save_ai_media(tmp_path, png(16, 16), "image/png")
    assert (tmp_path / "media" / kennung).exists() and all(d.exists() for d in eigenes)


def test_the_limit_itself_still_holds(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(budget, "MAX_BYTES", GRENZE)
    _voll(tmp_path, "sonstwas")
    with pytest.raises(budget.StorageFull):
        privacy.write_private(tmp_path / "notiz", b"x", tmp_path)
    konto = tmp_path / "users" / ("a" * 32)
    _voll(konto, "uploads/ordner")
    with pytest.raises(budget.StorageFull):
        media.save_ai_media(konto, png(16, 16), "image/png")


def test_a_full_storage_is_noticed_before_the_work(settings, monkeypatch) -> None:
    """Vorher rechnete der Rechner minutenlang, und dann ging das Bild verloren."""
    monkeypatch.setattr(budget, "MAX_BYTES", GRENZE)
    _voll(settings.data_dir, "sonstwas")
    monkeypatch.setattr(us, "studio", lambda _: pytest.fail("faengt gar nicht erst an"))
    gemeldet: list[dict[str, Any]] = []
    box = SimpleNamespace(settings=settings, answer_language="de", _stopp_marke=lambda: None,
                          _emit=lambda _ereignis, **werte: gemeldet.append(werte))
    ergebnis = bilder_chat.erstellen(box, "create_image", {"prompt": "a fox"})
    assert ergebnis["error"].startswith("Dein Speicher ist voll")
    assert [e["phase"] for e in gemeldet] == ["fehler"]
    assert gemeldet[0]["detail_en"].startswith("Your storage is full")


# -- Die Festplatte ---------------------------------------------------------------------------


@pytest.mark.parametrize("zeile", [
    "error: failed to copy file: No space left on device (os error 28)",
    "OSError: [Errno 122] Disk quota exceeded",
    "There is not enough space on the disk. (os error 112)",
    "Es steht nicht genug Speicherplatz auf dem Datenträger zur Verfügung. (os error 112)"])
def test_a_full_disk_is_named(tmp_path, zeile) -> None:
    """Der Grund steht irgendwo in der Ausgabe, nicht immer in der letzten Zeile."""
    danach = "; ".join(["echo 'cleaning up'"] * 20)
    with pytest.raises(setup.SetupFehler) as fehler:
        setup.einrichten(tmp_path, client=_client(vorher=f"echo '{zeile}'; {danach}; exit 1"))
    satz = "Die Festplatte ist voll. Schaffe Platz und starte die Einrichtung noch einmal."
    assert str(fehler.value) == setup.stand(tmp_path)["fehler"] == satz
    assert fehler.value.en == "The disk is full. Free up some space and start the setup again."


def test_cancelling_stays_cancelling(tmp_path) -> None:
    skript = ('echo "No space left on device"; sleep 0.2; '
              'touch "$UNSLOTH_STUDIO_HOME/../stopp"; sleep 30')
    with pytest.raises(setup.SetupFehler, match="Abgebrochen"):
        setup.einrichten(tmp_path, client=_client(vorher=skript))
    assert not setup.faellig(tmp_path)


@pytest.mark.parametrize(("exc", "deutsch", "englisch"), [
    (OSError(errno.ENOSPC, "No space left on device"), "Die Festplatte ist voll.",
     "The disk is full."),
    (PermissionError(errno.EACCES, "Permission denied"),
     "Aquaticy darf in seinem Datenordner nicht schreiben.",
     "Aquaticy may not write to its data folder."),
    (FileNotFoundError(errno.ENOENT, "No such file or directory"),
     "Die Einrichtung ist gescheitert (No such file or directory).",
     "The setup failed (No such file or directory)."),
    (budget.StorageFull("Dein Speicher ist voll."),
     "Die Einrichtung ist gescheitert (Dein Speicher ist voll.).", "The setup failed (")])
def test_no_message_shows_the_name_of_an_error(tmp_path, monkeypatch, exc, deutsch,
                                               englisch) -> None:
    def scheitert(*_: Any) -> str:
        raise exc

    monkeypatch.setattr(setup, "_einrichten", scheitert)
    with pytest.raises(setup.SetupFehler) as fehler:
        setup.einrichten(tmp_path)
    assert str(fehler.value).startswith(deutsch) and fehler.value.en.startswith(englisch)
    assert type(exc).__name__ not in str(fehler.value)


def test_a_second_try_needs_less_space(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(setup, "frei_gb", lambda ordner: 5.0)
    assert setup.hindernis(tmp_path).endswith("5 GB sind frei, 8 GB sollten es sein.")
    einbauen(tmp_path)
    assert setup.hindernis(tmp_path) == "", "die zwei Gigabyte liegen ja schon da"
    monkeypatch.setattr(setup, "frei_gb", lambda ordner: 2.0)
    assert setup.hindernis(tmp_path).endswith("2 GB sind frei, 3 GB sollten es sein.")


def test_an_unreadable_folder_is_no_crash(tmp_path, monkeypatch) -> None:
    def verboten(self: Path) -> bool:
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.undo()  # frei_gb ist sonst gestellt
    monkeypatch.setattr(Path, "exists", verboten)
    assert setup.frei_gb(tmp_path) is None


@pytest.mark.parametrize(("umgebung", "ordner"), [
    ({}, "heim/.cache/huggingface/hub"),
    ({"XDG_CACHE_HOME": "cache"}, "cache/huggingface/hub"),
    ({"XDG_CACHE_HOME": "cache", "HF_HOME": "hf"}, "hf/hub"),
    ({"HF_HOME": "hf", "HUGGINGFACE_HUB_CACHE": "alt"}, "alt"),
    ({"HF_HOME": "hf", "HUGGINGFACE_HUB_CACHE": "alt", "HF_HUB_CACHE": "neu"}, "neu")])
def test_the_space_is_checked_where_the_models_go(tmp_path, monkeypatch, umgebung,
                                                  ordner) -> None:
    for name in ("HF_HOME", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "XDG_CACHE_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "heim"))
    for name, wert in umgebung.items():
        monkeypatch.setenv(name, str(tmp_path / wert))
    assert us.modell_ordner() == tmp_path / ordner
    gefragt: list[Path] = []
    monkeypatch.setattr(setup, "frei_gb", lambda wo: gefragt.append(wo) or 1.0)
    einbauen(tmp_path)
    verhalten(tmp_path, fehlt_bytes=12_000_000_000)
    studio = us.Studio(tmp_path)
    try:
        with pytest.raises(us.StudioFehler, match="Es fehlen noch 12 GB vom Modell, frei sind 1"):
            studio.vorbereiten("bild", BILD)
    finally:
        studio.stoppen()
    assert gefragt[-1] == tmp_path / ordner

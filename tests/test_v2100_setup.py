"""21.0.0: Unsloth Studio von selbst einrichten -- ohne Netz, mit einem gestellten Installer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from aquaticy import VERSION_LABEL, budget, cli, cluster
from aquaticy import unsloth_setup as setup
from tests.unsloth_nachbau import VERSION, einbauen, rufe, starter

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Der Nachbau ist ein sh-Skript")

SKRIPT = """#!/bin/sh
# Unsloth Studio Installer (Nachbau) UNSLOTH_NO_TORCH UNSLOTH_SKIP_AUTOSTART
printf '  venv           creating Python 3.13 virtual environment\\n'
env | sort > "$UNSLOTH_STUDIO_HOME/../umgebung.txt"
printf '\\033[1m                 installing unsloth\\033[0m\\r deps  [===] 3/14\\n'
%s
mkdir -p "$UNSLOTH_STUDIO_HOME/unsloth_studio/bin"
cat > "$UNSLOTH_STUDIO_HOME/unsloth_studio/bin/python" <<'ENDE'
%s
ENDE
chmod 755 "$UNSLOTH_STUDIO_HOME/unsloth_studio/bin/python"
%s
echo '  Unsloth Studio Installed'
"""


def _skript(vorher: str = "", nachher: str = "") -> bytes:
    return (SKRIPT % ('mkdir -p "$UNSLOTH_STUDIO_HOME"\n' + vorher, starter(), nachher)).replace(
        'env | sort', 'mkdir -p "$UNSLOTH_STUDIO_HOME"; env | sort').encode()


def _client(antworten: dict[str, httpx.Response] | None = None, **skript: str) -> httpx.Client:
    """Ein Netz, in dem es nur unsloth.ai gibt."""
    tabelle = antworten or {
        "https://unsloth.ai/install.sh": httpx.Response(200, content=_skript(**skript))}

    def gib(anfrage: httpx.Request) -> httpx.Response:
        gefunden = tabelle.get(str(anfrage.url))
        if gefunden is None:
            raise httpx.ConnectError("kein Netz", request=anfrage)
        return httpx.Response(gefunden.status_code, headers=gefunden.headers,
                              content=gefunden.content)

    return httpx.Client(transport=httpx.MockTransport(gib), follow_redirects=False)


@pytest.fixture(autouse=True)
def _an(monkeypatch):
    monkeypatch.delenv(setup.SCHALTER, raising=False)
    monkeypatch.setattr("aquaticy.boxed.in_a_box", lambda: False)
    monkeypatch.setattr("aquaticy.local_model.total_memory_gb", lambda: 16.0)
    monkeypatch.setattr("aquaticy.local_model.gpu_vram_gb", lambda: None)
    monkeypatch.setattr(setup, "frei_gb", lambda ordner: 100.0)


# -- Einrichten -------------------------------------------------------------------------------


def test_setup_installs_checks_and_knows_the_models(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MISTRAL_API_KEY", "geheim")
    monkeypatch.setenv("DRIVE_SECRET", "geheim")
    schritte: list[str] = []
    assert setup.einrichten(tmp_path, schritte.append, _client()) == VERSION
    assert schritte[0].startswith("Lade das Installationsprogramm")
    assert "Richte Python ein …" in schritte and "Lade Unsloth …" in schritte
    assert schritte[-1] == "Prüfe das Programm …"
    stand = setup.stand(tmp_path)
    assert stand["eingerichtet"] and stand["version"] == VERSION and not stand["fehler"]
    # Das Programm lief wirklich einmal: Die Modelle stehen schon bereit, bevor jemand sucht.
    from aquaticy.unsloth_studio import Studio

    assert Studio(tmp_path).modelle("bild") and Studio(tmp_path).modelle("video")
    umgebung = (tmp_path / "unsloth" / "umgebung.txt").read_text()
    assert "geheim" not in umgebung and "MISTRAL" not in umgebung
    for zeile in ("UNSLOTH_NO_TORCH=1", "UNSLOTH_SKIP_AUTOSTART=1",
                  f"UNSLOTH_STUDIO_HOME={tmp_path / 'unsloth' / 'studio'}"):
        assert zeile in umgebung.splitlines()
    assert not list((tmp_path / "unsloth").glob("install.*")), "das Skript bleibt nicht liegen"
    assert "installing unsloth" in (tmp_path / "unsloth" / "protokoll.log").read_text()


def test_nothing_lands_outside_of_aquaticys_folder(tmp_path) -> None:
    setup.einrichten(tmp_path, client=_client())
    assert {p.name for p in tmp_path.iterdir()} <= {"unsloth", "data.key"}


def test_a_second_run_updates_in_place(tmp_path) -> None:
    setup.einrichten(tmp_path, client=_client())
    vorher = (tmp_path / "unsloth" / "zugang.json").read_bytes()
    setup.einrichten(tmp_path, client=_client())
    assert (tmp_path / "unsloth" / "zugang.json").read_bytes() == vorher


def test_a_failed_update_keeps_what_still_runs(tmp_path, monkeypatch) -> None:
    """Vorher stand danach nur "ist bereit" da -- auch, wenn das Programm kaputt war."""
    setup.einrichten(tmp_path, client=_client())
    with pytest.raises(setup.SetupFehler, match="Die vorige Fassung läuft weiter"):
        setup.einrichten(tmp_path, client=_client(vorher="echo 'no space'; exit 3"))
    stand = setup.stand(tmp_path)
    assert stand["eingerichtet"] and stand["version"] == VERSION
    assert stand["fehler"].startswith("Das Aktualisieren ist gescheitert. Die vorige Fassung")
    assert "Letzte Meldung: no space" in stand["fehler"] and not setup.faellig(tmp_path)
    echt = time.time
    monkeypatch.setattr(time, "time", lambda: echt() + setup.GRUND_SEKUNDEN + 1)
    assert setup.stand(tmp_path)["fehler"] == "", "nicht fuer immer: Es laeuft ja"


@pytest.mark.parametrize("schaden", [
    'rm "$UNSLOTH_STUDIO_HOME/unsloth_studio/bin/python"; exit 1',
    'echo \'{"startet_nicht": true}\' > "$UNSLOTH_STUDIO_HOME/nachbau.json"; exit 1'])
def test_an_update_that_breaks_it_says_so(tmp_path, schaden) -> None:
    setup.einrichten(tmp_path, client=_client())
    with pytest.raises(setup.SetupFehler):
        setup.einrichten(tmp_path, client=_client(vorher=schaden))
    stand = setup.stand(tmp_path)
    assert not stand["eingerichtet"] and "endete mit Fehler 1" in stand["fehler"]
    assert "vorige Fassung" not in stand["fehler"]
    setup.einrichten(tmp_path, client=_client(
        vorher='rm -f "$UNSLOTH_STUDIO_HOME/nachbau.json"'))
    assert setup.stand(tmp_path)["eingerichtet"] and not setup.stand(tmp_path)["fehler"]


def test_a_cancelled_update_changes_nothing(tmp_path) -> None:
    setup.einrichten(tmp_path, client=_client())
    fehler: list[str] = []

    def nochmal() -> None:
        try:
            setup.einrichten(tmp_path, client=_client(vorher="sleep 30"))
        except setup.SetupFehler as exc:
            fehler.append(str(exc))

    faden = threading.Thread(target=nochmal)
    faden.start()
    ende = time.monotonic() + 10
    while setup.stand(tmp_path)["eingerichtet"] and time.monotonic() < ende:
        time.sleep(0.02)
    assert setup.stand(tmp_path)["laeuft"], "solange gilt es als nicht eingerichtet"
    assert setup.abbrechen(tmp_path)
    faden.join(20)
    stand = setup.stand(tmp_path)
    assert fehler == ["Abgebrochen."]
    assert stand["eingerichtet"] and not stand["fehler"] and not stand["laeuft"]


def test_a_power_cut_during_an_update_repairs_itself(tmp_path) -> None:
    """Der Prozess ist mittendrin weg: Niemand startet dann ein halbes Programm."""
    setup.einrichten(tmp_path, client=_client())
    echt = setup._einrichten
    try:
        setup._einrichten = lambda *a: os._exit(9)
        kind = os.fork()
        if kind == 0:  # pragma: no cover - laeuft nur im Kind
            setup.einrichten(tmp_path)
            os._exit(0)
        os.waitpid(kind, 0)
    finally:
        setup._einrichten = echt
    datei = tmp_path / "unsloth" / "stand.json"
    datei.write_text(json.dumps({"schritt": "Lade Unsloth …", "seit": 1, "zeit": 1}))
    stand = setup.stand(tmp_path)
    assert not stand["eingerichtet"] and stand["fehler"] == "Die Einrichtung wurde unterbrochen."
    assert setup.faellig(tmp_path), "beim naechsten Start macht Aquaticy weiter"


def test_an_account_shares_the_setup_of_the_installation(tmp_path) -> None:
    konto = tmp_path / "users" / ("a" * 32)
    assert setup.wurzel(konto) == setup.wurzel(tmp_path) == tmp_path / "unsloth"


@pytest.mark.parametrize(("skript", "text"), [
    ({"vorher": "echo 'ERROR: No space left'; exit 3"}, "Fehler 3. Letzte Meldung: ERROR: No sp"),
    ({"nachher": 'rm "$UNSLOTH_STUDIO_HOME/unsloth_studio/bin/python"'}, "startet aber nicht"),
    ({"nachher": 'echo \'{"startet_nicht": true}\' > "$UNSLOTH_STUDIO_HOME/nachbau.json"'},
     "läuft aber nicht"),
])
def test_a_failed_setup_says_why_and_waits(tmp_path, monkeypatch, skript, text) -> None:
    with pytest.raises(setup.SetupFehler, match=text):
        setup.einrichten(tmp_path, client=_client(**skript))
    stand = setup.stand(tmp_path)
    assert not stand["eingerichtet"] and text.split(".")[0] in stand["fehler"]
    assert not setup.faellig(tmp_path), "nicht bei jedem Start noch einmal zwei Gigabyte"
    echt = time.time
    monkeypatch.setattr(time, "time", lambda: echt() + setup.PAUSE_NACH_FEHLER + 1)
    assert setup.faellig(tmp_path)


def test_a_new_version_tries_again_at_once(tmp_path) -> None:
    with pytest.raises(setup.SetupFehler):
        setup.einrichten(tmp_path, client=_client(vorher="exit 1"))
    datei = tmp_path / "unsloth" / "stand.json"
    datei.write_text(json.dumps({**json.loads(datei.read_text()), "fassung": "1.0.0"}))
    assert setup.faellig(tmp_path)


def test_cancel_from_another_process(tmp_path) -> None:
    fertig: list[Exception] = []

    def lauf() -> None:
        try:
            setup.einrichten(tmp_path, client=_client(vorher="echo $$ > ../pid; sleep 60"))
        except setup.SetupFehler as exc:
            fertig.append(exc)

    faden = threading.Thread(target=lauf)
    faden.start()
    ende = time.monotonic() + 10
    while not (tmp_path / "unsloth" / "protokoll.log").exists() and time.monotonic() < ende:
        time.sleep(0.05)
    assert setup.laeuft(tmp_path) and setup.stand(tmp_path)["laeuft"]
    befehl = ("from aquaticy import unsloth_setup as s; "
              f"print(s.laeuft({str(tmp_path)!r}), s.abbrechen({str(tmp_path)!r}))")
    anderer = subprocess.run([sys.executable, "-c", befehl], capture_output=True, text=True,
                             cwd=Path(__file__).parent.parent, timeout=30, check=True)
    assert anderer.stdout.split() == ["True", "True"]
    faden.join(20)
    assert not faden.is_alive() and "Abgebrochen" in str(fertig[0])
    assert not setup.laeuft(tmp_path)
    assert not setup.faellig(tmp_path), "Abbrechen heisst: nicht von selbst wieder anfangen"


def test_only_one_setup_at_a_time(tmp_path) -> None:
    with setup._sperre(tmp_path) as frei:
        assert frei
        with pytest.raises(setup.SetupFehler, match="schon eingerichtet"):
            setup.einrichten(tmp_path, client=_client())
        with pytest.raises(setup.SetupFehler, match="Brich das zuerst ab"):
            setup.entfernen(tmp_path)


def test_a_crash_shows_up_and_continues_next_time(tmp_path) -> None:
    setup._merke(tmp_path, schritt="Lade Unsloth …", seit=time.time() - 100)
    assert setup.stand(tmp_path)["fehler"] == "Die Einrichtung wurde unterbrochen."
    assert setup.faellig(tmp_path)


# -- Das Skript -------------------------------------------------------------------------------

UMLEITUNG = {"Location": "https://raw.githubusercontent.com/unslothai/unsloth/main/install.sh"}


def test_the_script_may_move_to_github_but_nowhere_else() -> None:
    gut = _client({"https://unsloth.ai/install.sh": httpx.Response(302, headers=UMLEITUNG),
                   UMLEITUNG["Location"]: httpx.Response(200, content=_skript())})
    assert setup.skript_holen("sh", gut).startswith(b"#!/bin/sh")


@pytest.mark.parametrize("ziel", [
    "http://unsloth.ai/install.sh", "https://boese.example/install.sh",
    "https://unsloth.ai.boese.example/x", "https://unsloth.ai:8443/x",
    "https://a:b@unsloth.ai/x", "file:///etc/passwd"])
def test_foreign_redirects_are_refused(ziel) -> None:
    client = _client({"https://unsloth.ai/install.sh": httpx.Response(
        302, headers={"Location": ziel}), ziel: httpx.Response(200, content=_skript())})
    with pytest.raises(setup.SetupFehler):
        setup.skript_holen("sh", client)


@pytest.mark.parametrize("inhalt", [
    b"<!doctype html><html>unsloth UNSLOTH_STUDIO_HOME", b"", b"#!/bin/sh\necho unsloth\n",
    b"\xff\xfe\x00kaputt", _skript().replace(b"UNSLOTH_NO_TORCH", b"ANDERS")])
def test_something_else_is_never_run(tmp_path, inhalt) -> None:
    client = _client({"https://unsloth.ai/install.sh": httpx.Response(200, content=inhalt)})
    with pytest.raises(setup.SetupFehler, match="kein Installationsskript"):
        setup.einrichten(tmp_path, client=client)
    assert not (tmp_path / "unsloth" / "protokoll.log").exists()


def test_a_huge_script_is_refused(monkeypatch) -> None:
    monkeypatch.setattr(setup, "MAX_SKRIPT", 100)
    with pytest.raises(setup.SetupFehler, match="groß"):
        setup.skript_holen("sh", _client())


def test_the_repo_helps_when_the_site_is_down() -> None:
    zweite = setup.SKRIPTE["sh"][1]
    client = _client({"https://unsloth.ai/install.sh": httpx.Response(503),
                      zweite: httpx.Response(200, content=_skript())})
    assert setup.skript_holen("sh", client) == _skript()
    with pytest.raises(setup.SetupFehler, match="Fehler 503"):
        setup.skript_holen("sh", _client({
            "https://unsloth.ai/install.sh": httpx.Response(503)}))


# -- Wo es nicht geht -------------------------------------------------------------------------


def test_obstacles_are_named(tmp_path, monkeypatch) -> None:
    assert setup.hindernis(tmp_path) == ""
    monkeypatch.setattr("aquaticy.boxed.in_a_box", lambda: True)
    assert "Container" in setup.hindernis(tmp_path)
    monkeypatch.setattr("aquaticy.boxed.in_a_box", lambda: False)
    monkeypatch.setattr(setup, "frei_gb", lambda ordner: 3.0)
    assert "Zu wenig Platz" in setup.hindernis(tmp_path)
    monkeypatch.setattr(setup, "frei_gb", lambda ordner: 100.0)
    monkeypatch.setattr(setup.platform, "machine", lambda: "armv7l")
    assert "64-Bit" in setup.hindernis(tmp_path)
    monkeypatch.setattr(setup.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(setup.platform, "system", lambda: "FreeBSD")
    assert "dieses System nicht" in setup.hindernis(tmp_path)


def test_without_curl_and_wget_it_never_starts(tmp_path, monkeypatch) -> None:
    """Sonst wuerde das Skript nach sudo fragen."""
    monkeypatch.setattr(setup.shutil, "which", lambda name: None)
    with pytest.raises(setup.SetupFehler, match="Es fehlt: curl"):
        setup.einrichten(tmp_path, client=_client())


@pytest.mark.parametrize(("speicher", "karte", "grund"), [
    (3.9, None, "hat 4 GB Arbeitsspeicher. Bilder brauchen mindestens 8 GB."),
    (3.9, 12.0, "hat 4 GB Arbeitsspeicher. Bilder brauchen mindestens 8 GB."),
    # Ohne Karte liegt das ganze Modell im Arbeitsspeicher.
    (7.6, None, "Ohne Grafikkarte von NVIDIA brauchen Bilder mindestens 16 GB."),
    (7.6, 8.0, ""), (15.5, None, ""), (None, None, "")])
def test_small_computers_are_spared_but_may_try(tmp_path, monkeypatch, speicher, karte,
                                                grund) -> None:
    monkeypatch.setattr("aquaticy.local_model.total_memory_gb", lambda: speicher)
    monkeypatch.setattr("aquaticy.local_model.gpu_vram_gb", lambda: karte)
    assert setup.faellig(tmp_path) == (not grund)
    assert setup.hindernis(tmp_path, von_selbst=True).endswith(grund)
    assert setup.hindernis(tmp_path) == "", "auf eigenen Wunsch schon"


# -- Von selbst -------------------------------------------------------------------------------


@pytest.fixture
def gestartet(monkeypatch):
    """Statt eines echten Prozesses: was gestartet worden waere."""
    alle: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(setup.subprocess, "Popen", lambda befehl, **kw: alle.append((befehl, kw)))
    return alle


def test_the_first_start_sets_it_up_in_the_background(tmp_path, gestartet) -> None:
    assert setup.beim_start(tmp_path) is True
    ((befehl, angaben),) = gestartet
    assert befehl == [sys.executable, "-m", "aquaticy.cli", "install-unsloth"]
    assert angaben["env"]["AQUATICY_DATA_DIR"] == str(tmp_path)
    assert angaben["start_new_session"] is True, "laeuft weiter, wenn Aquaticy endet"
    stand = setup.stand(tmp_path)
    assert stand["laeuft"] and stand["schritt"] == "Startet …" and not stand["fehler"]
    assert setup.beim_start(tmp_path) is False, "ein zweiter Start beginnt nichts doppelt"
    assert len(gestartet) == 1


@pytest.mark.parametrize("wert", ["0", "aus", "off", "nein", "FALSE"])
def test_the_switch_turns_it_off(tmp_path, monkeypatch, gestartet, wert) -> None:
    monkeypatch.setenv(setup.SCHALTER, wert)
    assert not setup.beim_start(tmp_path) and not gestartet
    assert setup.stand(tmp_path)["an"] is False


def test_what_is_there_stays(tmp_path, gestartet) -> None:
    einbauen(tmp_path)
    assert not setup.beim_start(tmp_path) and not gestartet


def test_a_removed_unsloth_does_not_come_back(tmp_path, gestartet) -> None:
    einbauen(tmp_path)
    (tmp_path / "unsloth" / "wahl.json").write_text("{}")
    setup.entfernen(tmp_path)
    assert not (tmp_path / "unsloth" / "studio").exists()
    assert not (tmp_path / "unsloth" / "wahl.json").exists()
    stand = setup.stand(tmp_path)
    assert stand["entfernt"] and not stand["eingerichtet"] and not stand["fehler"]
    assert not setup.beim_start(tmp_path) and not gestartet


def test_removing_follows_no_link(tmp_path) -> None:
    fremd = tmp_path / "fremd"
    fremd.mkdir()
    (fremd / "wichtig.txt").write_text("bleibt")
    (tmp_path / "unsloth").mkdir()
    (tmp_path / "unsloth" / "studio").symlink_to(fremd)
    setup.entfernen(tmp_path)
    assert (fremd / "wichtig.txt").exists() and not (tmp_path / "unsloth" / "studio").exists()


def test_a_running_studio_is_closed_before_an_update(tmp_path) -> None:
    ordner = einbauen(tmp_path)
    (ordner / "studio.pid").write_text("1")
    setup.einrichten(tmp_path, client=_client())
    assert rufe(tmp_path, "studio stop")


# -- Kommandozeile ----------------------------------------------------------------------------


@pytest.fixture
def ruf(tmp_path, monkeypatch):
    monkeypatch.setenv("AQUATICY_DATA_DIR", str(tmp_path))
    from aquaticy.config import reset_settings_cache

    reset_settings_cache()
    monkeypatch.setattr(setup, "skript_holen", lambda art, client=None: _skript())
    return lambda *worte: CliRunner().invoke(cli.app, ["install-unsloth", *worte])


def test_the_command_installs_and_removes(tmp_path, ruf) -> None:
    ergebnis = ruf()
    assert ergebnis.exit_code == 0 and f"Bereit: Unsloth Studio {VERSION}" in ergebnis.output
    assert setup.eingerichtet(tmp_path)
    assert ruf("--auto").output.strip() == "", "mit --auto nur, wenn es fehlt"
    assert "gelöscht" in ruf("--remove").output and not setup.eingerichtet(tmp_path)


def test_auto_names_the_obstacle_but_never_fails(ruf, monkeypatch) -> None:
    monkeypatch.setattr("aquaticy.local_model.total_memory_gb", lambda: 2.0)
    ergebnis = ruf("--auto")
    assert ergebnis.exit_code == 0 and "Arbeitsspeicher" in ergebnis.output
    assert "Trotzdem versuchen: aquaticy install-unsloth" in ergebnis.output
    monkeypatch.setattr(setup, "hindernis", lambda *a, **k: "Es fehlt: curl.")
    ergebnis = ruf("--auto")
    assert "Es fehlt: curl." in ergebnis.output and "Trotzdem" not in ergebnis.output


def test_the_command_reports_errors(ruf, monkeypatch) -> None:
    monkeypatch.setattr(setup, "skript_holen", lambda art, client=None: _skript("exit 7"))
    ergebnis = ruf()
    assert ergebnis.exit_code == 1
    assert "Fehler 7" in ergebnis.output and "aquaticy install-unsloth" in ergebnis.output


def test_starting_aquaticy_mentions_it_once(tmp_path, settings, capsys, gestartet) -> None:
    object.__setattr__(settings, "data_dir", tmp_path)
    cli._unsloth_beim_start(settings)
    cli._unsloth_beim_start(settings)
    ausgabe = capsys.readouterr().out
    assert ausgabe.count("Bilder und Videos:") == 1 and "AQUATICY_UNSLOTH=0" in ausgabe


def test_web_setup_and_chat_all_call_it() -> None:
    quelle = Path(cli.__file__).read_text(encoding="utf-8")
    assert quelle.count("_unsloth_beim_start(") == 4, "die Funktion und drei Aufrufe"


# -- Rundherum --------------------------------------------------------------------------------


def test_the_program_does_not_fill_the_storage_limit(tmp_path) -> None:
    ordner = einbauen(tmp_path)
    (ordner / "gross.bin").write_bytes(b"x" * 2_000_000)
    (tmp_path / "notiz.txt").write_bytes(b"x" * 1000)
    assert budget.used_bytes(tmp_path, fresh=True) == 1000


def test_a_cluster_leaves_it_on_its_computer() -> None:
    assert "unsloth" in cluster._NODE_LOCAL


@pytest.mark.parametrize("ende", [0, 1])
def test_the_installer_runs_it_and_survives_a_failure(tmp_path, ende) -> None:
    from tests.test_v1924_umzug import ROOT, _quelle, _umgebung

    quelle = _quelle(tmp_path)
    umgebung = _umgebung(tmp_path, quelle)
    (tmp_path / "bin" / "aquaticy").write_text(
        f'#!/bin/sh\necho "aquaticy $*" >> "{tmp_path}/uv.log"\n'
        f'[ "$1" = install-unsloth ] && exit {ende}\nexit 0\n')
    lauf = subprocess.run(["sh", str(ROOT / "install.sh"), str(tmp_path / "ziel")], env=umgebung,
                          capture_output=True, text=True, timeout=120, check=False)
    assert lauf.returncode == 0, lauf.stderr
    zeilen = (tmp_path / "uv.log").read_text().splitlines()
    assert "aquaticy install-unsloth --auto" in zeilen
    assert "Fertig." in lauf.stdout


def test_the_windows_installer_does_the_same() -> None:
    from tests.test_v1924_umzug import ROOT

    text = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert "install-unsloth --auto" in text
    assert "install-unsloth" not in (ROOT / "install-server.sh").read_text(encoding="utf-8")
    assert "install-unsloth" not in (ROOT / "install-server.ps1").read_text(encoding="utf-8")


def test_the_state_names_the_version_that_wrote_it(tmp_path) -> None:
    setup._merke(tmp_path, fertig=True)
    # Mit Namen (21.0.2 Stable): "21.0.2" und "21.0.2 Stable" sind zwei Fassungen.
    stand = json.loads((tmp_path / "unsloth" / "stand.json").read_text())
    assert stand["fassung"] == VERSION_LABEL

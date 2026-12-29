"""20.4.0: Die virtual machine kann bauen: mit git, drei Minuten Zeit und einem echten Stopp.

Gemeldet am 29.12.2026: Eine Flipper-App liess sich nicht bauen, weil ein Unterprojekt der Firmware
fehlte. Im Abbild gab es kein git (ein ZIP von GitHub enthaelt keine Unterprojekte), und jeder
Befehl brach nach 30 Sekunden ab.
"""

from __future__ import annotations

import io
import re
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from rich.console import Console

from aquaticy import sandbox
from aquaticy.agent import FLIPPER_HINT, Agent, own_words
from aquaticy.cache import Cache
from aquaticy.config import Settings
from aquaticy.render import ChatRenderer
from aquaticy.tools import Toolbox
from tests.test_sandbox import FakeRun, box  # noqa: F401

ORDNER = Path(__file__).resolve().parent.parent
DOCKER = sandbox.Runtime("docker", "docker", "Docker")


@pytest.mark.parametrize(("befehl", "verlangt", "sekunden"), [
    ("python loesung.py", 0, 180), ("python loesung.py", 5, 180), ("sleep 1", 900, 600),
    ("git clone --recursive https://github.com/x/y fw", 30, 180),
    ("git clone https://x/y", 600, 600), ("bash bauen.sh", 60, 180), ("make 2>&1 | tail", 20, 180),
    ("cd fw && ./fbt fap_garagentor", 60, 180), ("curl 'https://x.example/?a=1&b=2'", 30, 180),
    # Neben einem eigenen Server im Hintergrund gilt auch weniger: Er endet nicht von selbst.
    ("python app.py & sleep 1; curl http://localhost:8000/", 10, 10), ("python app.py &", 0, 180)])
def test_a_command_gets_at_least_three_minutes(befehl: str, verlangt: int, sekunden: int) -> None:
    assert sandbox.frist(befehl, verlangt) == sekunden


def test_three_minutes_reach_the_container(
        box: tuple[sandbox.Sandbox, FakeRun], settings: Settings,  # noqa: F811
        monkeypatch: pytest.MonkeyPatch) -> None:
    fristen: list[float] = []

    def lauf(binary: str, *args: str, timeout: float, stop: Any = None) -> Any:
        fristen.append(timeout)
        return subprocess.CompletedProcess([binary, *args], 0, "ok", "")
    monkeypatch.setattr(sandbox, "_runs_capped", lauf)
    kasten = Toolbox(settings, cache=None)
    monkeypatch.setattr(kasten, "_sandbox", lambda stop=None: box[0])
    kasten.call("vm_run", {"command": "python lang.py"})
    kasten.call("vm_run", {"command": "bash bauen.sh", "timeout": 30})
    kasten.call("vm_run", {"command": "bash bauen.sh", "timeout": 600})
    assert fristen == [185, 185, 605], "das Sprachmodell kann nur mehr verlangen, nie weniger"
    kasten.review_mode = True  # type: ignore[attr-defined]
    kasten.vm_run("pytest -q", 600)
    box[0].run("rm -f a", timeout=30)
    assert fristen[3:] == [25, 35], "Prüfläufe und eigene Handgriffe bleiben kurz"


def test_a_cancelled_clone_says_that_parts_are_missing(
        box: tuple[sandbox.Sandbox, FakeRun],  # noqa: F811
        monkeypatch: pytest.MonkeyPatch) -> None:
    def zu_lang(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("podman", 185, output="Cloning into 'fw'...")
    monkeypatch.setattr(sandbox, "_runs_capped", zu_lang)
    antwort = box[0].run("git clone --recursive https://example.org/fw").as_dict()
    assert antwort["exit_code"] == 124 and "unvollständig" in antwort["note"]
    assert "timeout=600" in antwort["note"] and "submodule update --init" in antwort["note"]
    assert "submodule" not in box[0].run("python lang.py").as_dict()["note"]


def test_stop_ends_the_command_at_once() -> None:
    """Mit einem echten Programm: Vorher lief es bis zu seinem Zeitlimit weiter."""
    marke = threading.Event()
    threading.Timer(0.4, marke.set).start()
    beginn = time.monotonic()
    with pytest.raises(sandbox.Gestoppt):
        sandbox._runs_capped("sleep", "30", timeout=30, stop=marke)
    assert time.monotonic() - beginn < 5
    fertig = sandbox._runs_capped("echo", "hallo", timeout=5, stop=threading.Event())
    assert fertig.stdout == "hallo\n" and fertig.returncode == 0


def test_stop_clears_the_machine_and_only_its_own_question(
        box: tuple[sandbox.Sandbox, FakeRun],  # noqa: F811
        settings: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    aufgeraeumt: list[bool] = []
    monkeypatch.setattr(box[0], "_kill_processes", lambda: aufgeraeumt.append(True))

    def gestoppt(*args: Any, stop: threading.Event, **kwargs: Any) -> Any:
        assert stop.is_set()
        raise sandbox.Gestoppt
    monkeypatch.setattr(sandbox, "_runs_capped", gestoppt)
    agent = Agent(settings, cache=Cache(settings.db_path, 24))
    monkeypatch.setattr(agent.toolbox, "_sandbox", lambda: box[0])
    agent.cancel()
    antwort = agent.toolbox.vm_run("sleep 100")
    assert antwort["exit_code"] == 130 and "gestoppt" in antwort["stderr"] and aufgeraeumt
    alt = agent.toolbox._stopp_marke()
    agent._neue_marke()
    assert alt.is_set() and not agent.toolbox._stopp_marke().is_set()


# -- Das Abbild: git, curl und pip ----------------------------------------------------------------

def test_the_image_has_the_tools_the_model_is_told_about() -> None:
    rezept = (ORDNER / "docker" / "workshop-desktop.Dockerfile").read_text(encoding="utf-8")
    pakete = set(re.findall(r"[\w.+-]+", rezept))
    assert {"git", "curl", "wget", "unzip", "make", "python3-pip", "python3-venv"} <= pakete
    assert "PIP_BREAK_SYSTEM_PACKAGES=1" in rezept, "sonst lehnt Ubuntu jedes pip install ab"
    assert f'LABEL org.aquaticy.stand="{sandbox.DESKTOP_STAND}"' in rezept
    # Eigene Schicht nach dem grossen Teil: So geht das Erneuern schnell.
    assert rezept.index("libreoffice-writer") < rezept.index("git curl wget") < rezept.index(
        "COPY docker/desktop/aquaticy-desktop")


class Abbild:
    """Ein Docker, das nur das Desktop-Abbild und sein Label kennt."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, stand: str | None, klappt: bool = True,
                 dauer: float = 0.0) -> None:
        self.stand, self.klappt, self.dauer = stand, klappt, dauer
        self.gebaut = 0
        monkeypatch.setattr(sandbox, "_erneuern_ab", 0.0)
        monkeypatch.setattr(sandbox, "_runs", self.lauf)
        monkeypatch.setattr(sandbox, "build_desktop_image", self.bauen)

    def lauf(self, binary: str, *args: str, timeout: float = 8.0) -> Any:
        assert args[:2] == ("image", "inspect"), args
        da = self.stand is not None
        return subprocess.CompletedProcess(args, 0 if da else 1, f"{self.stand}\n", "")

    def bauen(self, runtime: Any, stop: threading.Event | None = None) -> None:
        self.gebaut += 1
        ende = time.monotonic() + self.dauer
        while time.monotonic() < ende:
            if stop is not None and stop.wait(0.02):
                raise sandbox.Gestoppt
        if not self.klappt:
            raise sandbox.SandboxUnavailable("kein Internet")
        self.stand = sandbox.DESKTOP_STAND


@pytest.mark.parametrize("stand", ["", "<no value>", "1"])
def test_an_old_image_is_renewed_once(monkeypatch: pytest.MonkeyPatch, stand: str) -> None:
    abbild, gemeldet = Abbild(monkeypatch, stand), []
    assert sandbox.renew_desktop_image(DOCKER, gemeldet.append) is True
    assert sandbox.renew_desktop_image(DOCKER, gemeldet.append) is False
    assert abbild.gebaut == 1 and gemeldet == ["alt", "fertig"]


def test_without_internet_the_old_image_keeps_working(monkeypatch: pytest.MonkeyPatch) -> None:
    abbild, gemeldet = Abbild(monkeypatch, "", klappt=False), []
    for _ in range(3):
        assert sandbox.renew_desktop_image(DOCKER, gemeldet.append) is False
    assert abbild.gebaut == 1 and gemeldet == ["alt", "gescheitert"], "nicht bei jedem Start"
    monkeypatch.setattr(sandbox, "_erneuern_ab", time.monotonic() - 1)
    sandbox.renew_desktop_image(DOCKER, gemeldet.append)
    assert abbild.gebaut == 2, "eine Stunde spaeter noch einmal"


def test_a_missing_image_is_built_and_a_failure_is_told(monkeypatch: pytest.MonkeyPatch) -> None:
    abbild, gemeldet = Abbild(monkeypatch, None), []
    assert sandbox.renew_desktop_image(DOCKER, gemeldet.append) is True
    assert abbild.gebaut == 1 and gemeldet == ["fehlt", "fertig"]
    Abbild(monkeypatch, None, klappt=False)
    with pytest.raises(sandbox.SandboxUnavailable, match="kein Internet"):
        sandbox.renew_desktop_image(DOCKER, gemeldet.append)


def test_stop_ends_building_and_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    abbild, gemeldet = Abbild(monkeypatch, "", dauer=20), []
    eins, zwei = threading.Event(), threading.Event()
    fehler: list[str] = []

    def lauf(stop: threading.Event) -> None:
        try:
            sandbox.renew_desktop_image(DOCKER, gemeldet.append, stop)
        except sandbox.Gestoppt as exc:
            fehler.append(str(exc))
    beginn = time.monotonic()
    erster = threading.Thread(target=lauf, args=(eins,))
    erster.start()
    while not abbild.gebaut:
        time.sleep(0.01)
    zweiter = threading.Thread(target=lauf, args=(zwei,))
    zweiter.start()
    while "wartet" not in gemeldet:
        time.sleep(0.01)
    zwei.set()
    zweiter.join(5)
    assert fehler == ["Vom Nutzer gestoppt."] and erster.is_alive(), "der andere baut weiter"
    eins.set()
    erster.join(5)
    assert len(fehler) == 2 and time.monotonic() - beginn < 10
    assert abbild.gebaut == 1 and gemeldet == ["alt", "wartet"]
    abbild.dauer = 0.0
    assert sandbox.renew_desktop_image(DOCKER, gemeldet.append) is True, "danach geht es wieder"


def test_the_build_itself_can_be_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    """Mit einem echten Programm statt docker."""
    marke = threading.Event()
    threading.Timer(0.4, marke.set).start()
    lange = SimpleNamespace(binary="sh")
    echt = sandbox._runs_capped
    monkeypatch.setattr(sandbox, "_runs_capped", lambda binary, *args, **kw: echt(
        "sleep", "30", **kw))
    beginn = time.monotonic()
    with pytest.raises(sandbox.Gestoppt):
        sandbox.build_desktop_image(lange, marke)  # type: ignore[arg-type]
    assert time.monotonic() - beginn < 5


def test_the_chat_prepares_the_image_before_the_first_command(
        settings: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    abbild, gemeldet = Abbild(monkeypatch, ""), []
    kiste = sandbox.Sandbox(internet=True, headless=True)
    kiste.runtime = DOCKER
    agent = Agent(settings, cache=Cache(settings.db_path, 24),
                  on_event=lambda name, werte: gemeldet.append((name, werte.get("stand"))))
    agent.toolbox._sandbox_box = kiste
    assert agent.toolbox._sandbox() is kiste and abbild.gebaut == 1
    assert ("vm_image", "alt") in gemeldet and ("vm_image", "fertig") in gemeldet
    # Laeuft sie schon, oder hat der Nutzer ein eigenes Abbild, baut Aquaticy nichts.
    abbild.stand = ""
    kiste._name = "aquaticy-werkstatt-laeuft"
    agent.toolbox._sandbox()
    eigenes = sandbox.Sandbox(image="meins:1", internet=True, headless=True)
    eigenes.runtime = DOCKER
    agent.toolbox._sandbox_box = eigenes
    agent.toolbox._sandbox()
    assert abbild.gebaut == 1
    # Nach "Stopp" kommt eine klare Antwort statt eines Fehlers.
    kiste._name = ""
    agent.toolbox._sandbox_box = kiste
    agent.cancel()
    assert agent.toolbox.vm_run("git --version") == {"error": "Vom Nutzer gestoppt."}
    assert agent.toolbox.vm_write("a.txt", "x") == {"error": "Vom Nutzer gestoppt."}


def test_a_missing_image_is_named_instead_of_dockers_riddle(
        monkeypatch: pytest.MonkeyPatch) -> None:
    def lauf(binary: str, *args: str, timeout: float = 8.0) -> Any:
        fehlt = args[0] in ("run", "image")
        return subprocess.CompletedProcess(args, 125 if fehlt else 0, "",
                                           "pull access denied" if fehlt else "")
    monkeypatch.setattr(sandbox, "_runs", lauf)
    kiste = sandbox.Sandbox(internet=True, headless=True)
    kiste.runtime = DOCKER
    with pytest.raises(sandbox.SandboxUnavailable, match="gibt es auf diesem Rechner noch nicht"):
        kiste.ensure()
    assert not kiste.alive


def test_programs_from_pip_are_found_but_never_first(
        box: tuple[sandbox.Sandbox, FakeRun]) -> None:  # noqa: F811
    box[0].ensure()
    pfad = next(teil for teil in box[1].zeile("--detach") if teil.startswith("PATH="))
    assert pfad == "PATH=/usr/local/bin:/usr/bin:/bin:/work/.local/bin"


def test_page_and_terminal_say_why_it_takes_long() -> None:
    seite = (ORDNER / "aquaticy" / "webui.html").read_text(encoding="utf-8")
    stelle = seite[seite.index('case "vm_image"'):][:1500]
    aus = io.StringIO()
    anzeige = ChatRenderer(Console(file=aus, width=200))
    for stand in ("fehlt", "alt", "wartet", "fertig", "gescheitert"):
        assert re.search(rf"\b{stand}: sp\(", stelle), stand
        vorher = len(aus.getvalue())
        anzeige._on_vm_image({"stand": stand})
        assert len(aus.getvalue()) > vorher, stand


# -- Flipper --------------------------------------------------------------------------------------

@pytest.mark.parametrize(("gesagt", "hinweis"), [
    ("Bau mir eine Flipper-App für mein Garagentor", True), ("Schick mir Garagentor.fap", True),
    ("Bau mir eine Flipper-Zero-App. Versuch es noch mal", True), ("Bau mir einen Rechner", False)])
def test_flipper_apps_are_built_without_the_whole_firmware(
        settings: Any, monkeypatch: pytest.MonkeyPatch, gesagt: str, hinweis: bool) -> None:
    agent = Agent(settings, cache=Cache(settings.db_path, 24))
    monkeypatch.setattr(agent, "_vm_ready", lambda: True)
    agent.toolbox.user_said = gesagt
    text = agent._with_context("Versuch es noch mal")
    assert (FLIPPER_HINT in text) is hinweis
    assert own_words(text) == "Versuch es noch mal", "der Hinweis ist kein Wort des Nutzers"
    monkeypatch.setattr(agent, "_vm_ready", lambda: False)
    assert FLIPPER_HINT not in agent._with_context("Versuch es noch mal")
    for wort in ("ufbt create", "timeout=600", "vm_send_file", "application.fam"):
        assert wort in FLIPPER_HINT


def test_the_model_knows_the_new_limits() -> None:
    from aquaticy.agent import VM_PROMPT
    from aquaticy.tools import VM_RUN_SCHEMA

    text = VM_RUN_SCHEMA["function"]["parameters"]["properties"]["timeout"]["description"]
    assert str(sandbox.MAX_TIMEOUT) in text and str(sandbox.COMMAND_TIMEOUT) in text
    assert str(sandbox.MAX_TIMEOUT) in VM_PROMPT and "halb fertig" in VM_PROMPT


def test_aquaticys_own_note_is_no_attack() -> None:
    """Das Modell meldete den Vermerk an jedem Ergebnis als Angriff einer fremden Quelle."""
    from aquaticy import injection

    ergebnis, arten = injection.mark("vm_run", {"stdout": "scons: *** missing file"})
    assert not arten and "_warnung" not in ergebnis and "_quelle" in ergebnis
    regeln = " ".join(injection.RULES.split())
    assert "`_quelle`" in regeln and "kein Angriff" in regeln and "`_warnung`" in regeln
    assert SimpleNamespace(**ergebnis)._quelle.startswith("Fremder Inhalt aus")

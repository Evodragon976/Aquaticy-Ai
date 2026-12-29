"""20.3.0, nur Aquaticy: Dateien aus der virtual machine in den Chat."""

from __future__ import annotations

import subprocess
from typing import Any

import pytest

from aquaticy import dateien, tools
from aquaticy.agent import Agent
from aquaticy.config import Settings
from aquaticy.sandbox import SandboxUnavailable
from aquaticy.tools import Toolbox
from tests.test_agent import toolbox  # noqa: F401


class Kiste:
    """Eine virtual machine aus einem Woerterbuch."""

    def __init__(self, inhalt: dict[str, bytes], fehler: Exception | None = None) -> None:
        self.inhalt, self.fehler, self.grenzen = inhalt, fehler, []

    def get_bytes(self, pfad: str, grenze: int) -> bytes:
        self.grenzen.append(grenze)
        if self.fehler:
            raise self.fehler
        if pfad not in self.inhalt:
            raise FileNotFoundError(f"{pfad} gibt es nicht.")
        return self.inhalt[pfad]


@pytest.fixture
def kasten(toolbox: Toolbox) -> Toolbox:  # noqa: F811
    toolbox.files_allowed = True
    return toolbox


def _mit(kasten: Toolbox, *args: Any, **kwargs: Any) -> Kiste:
    kiste = Kiste(*args, **kwargs)
    kasten._sandbox = lambda: kiste  # type: ignore[method-assign,assignment,return-value]
    return kiste


def test_a_file_from_the_vm_lands_in_the_chat(kasten: Toolbox) -> None:
    kiste = _mit(kasten, {"/work/ausgabe/bild 1.png": b"\x89PNG..."})
    antwort = kasten.call("vm_send_file", {"path": "ausgabe/bild 1.png"})
    assert (antwort["sent"], antwort["filename"]) == ("/work/ausgabe/bild 1.png", "bild 1.png")
    datei, = kasten.stats.files
    assert (datei["name"], datei["art"], datei["bytes"]) == ("bild 1.png", "Bild", 7)
    assert dateien.laden(kasten.settings.data_dir, datei["id"]) == ("bild 1.png", b"\x89PNG...")
    assert kiste.grenzen == [dateien.hoechstens()], "gelesen wird nur bis zur Grenze"


@pytest.mark.parametrize("pfad", ["", "  ", "../etc/passwd", "/etc/passwd", "/work/../etc/shadow",
                                  "/work/fehlt.txt"])
def test_only_files_under_work_can_be_sent(kasten: Toolbox, pfad: str) -> None:
    _mit(kasten, {"/etc/passwd": b"root", "/etc/shadow": b"x"})
    assert "error" in kasten.call("vm_send_file", {"path": pfad})
    assert not kasten.stats.files


@pytest.mark.parametrize("fehler", [
    SandboxUnavailable("Docker läuft nicht."), subprocess.TimeoutExpired("docker", 5),
    ValueError("zu gross")])
def test_a_broken_vm_gives_a_sentence(kasten: Toolbox, fehler: Exception) -> None:
    _mit(kasten, {}, fehler)
    assert len(kasten.call("vm_send_file", {"path": "a.txt"})["error"]) > 5


def test_a_program_from_the_vm_needs_a_yes_after_outside_text(kasten: Toolbox) -> None:
    _mit(kasten, {"/work/start.bat": b"del *", "/work/liste.csv": b"a;b"})
    fragen: list[str] = []
    kasten.ask_handler = lambda frage, _: fragen.append(frage) or "nein"
    kasten.untrusted_seen = True
    assert "error" in kasten.call("vm_send_file", {"path": "start.bat"}) and len(fragen) == 1
    assert "error" not in kasten.call("vm_send_file", {"path": "liste.csv"}) and len(fragen) == 1


def test_the_tool_is_only_offered_with_vm_and_chat(settings: Settings,
                                                   toolbox: Toolbox,  # noqa: F811
                                                   monkeypatch: Any) -> None:
    def namen(vm: bool, chat: bool) -> set[str]:
        toolbox.files_allowed = chat
        monkeypatch.setattr(Agent, "_vm_ready", lambda self: vm)
        return {s["function"]["name"] for s in Agent(settings, cache=None, toolbox=toolbox).tools}
    assert "vm_send_file" in namen(True, True)
    assert "vm_send_file" not in namen(False, True)
    assert "vm_send_file" not in namen(True, False)
    assert "error" in toolbox.call("vm_send_file", {"path": "a.txt"}), "ohne Chat nie"
    assert "vm_send_file" in tools.WORK_TOOLS

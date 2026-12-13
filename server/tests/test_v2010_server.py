"""20.1.0 Server: Aquaticy-Server auf dem Mac.

* Arbeitsspeicher: macOS hat kein /proc -- belegt laut vm_stat, gesamt laut sysctl.
* `aquaticy voice` bietet auf dem Mac Homebrew an (ffmpeg, espeak-ng); vorher brach es ohne
  apt-get ab.
* Installiert wird mit constraints.txt (install-server.sh, install-server.ps1).

Die Tests stellen macOS nach und laufen ueberall. Die mit "echt" im Namen laufen nur auf einem
Mac (Workflow macos.yml im Hauptordner). Jeder andere scheitert auf 20.0.0 Server.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import cli, system

ROOT = Path(__file__).resolve().parents[1]
MAC = platform.system() == "Darwin"

VM_STAT = """\
Mach Virtual Memory Statistics: (page size of 4096 bytes)
Pages free:                               200000.
Pages active:                             500000.
Pages inactive:                           100000.
Pages speculative:                         20000.
Pages wired down:                         300000.
"""


def test_memory_on_a_mac_comes_from_sysctl_and_vm_stat(monkeypatch) -> None:
    gesamt = 8 * 1024 ** 3

    def lauf(befehl: list[str], **_kw: Any) -> Any:
        if Path(befehl[0]).name == "sysctl":
            return SimpleNamespace(returncode=0, stdout=f"{gesamt}\n")
        return SimpleNamespace(returncode=0, stdout=VM_STAT)

    monkeypatch.setattr(system.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(system.subprocess, "run", lauf)
    werte = system.memory_use()
    frei = (200000 + 100000 + 20000) * 4096
    assert werte["total_gb"] == round(gesamt / 1e9, 1)
    assert werte["used_gb"] == round((gesamt - frei) / 1e9, 1)


def test_broken_mac_tools_fall_back_quietly(monkeypatch) -> None:
    def kaputt(*_a: Any, **_kw: Any) -> Any:
        raise subprocess.TimeoutExpired("vm_stat", 3)

    monkeypatch.setattr(system.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(system.subprocess, "run", kaputt)
    assert system._mac_memory() == {}


def test_voice_setup_installs_with_homebrew_on_a_mac(monkeypatch, settings) -> None:
    befehle: list[list[str]] = []
    vorhanden = {"brew": "/opt/homebrew/bin/brew", "uv": "/opt/homebrew/bin/uv"}

    def lauf(befehl: list[str], **_kw: Any) -> Any:
        befehle.append(befehl)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(cli.platform, "system", lambda: "Darwin")
    monkeypatch.setattr("shutil.which", lambda name: vorhanden.get(name))
    monkeypatch.setattr(cli.os, "geteuid", lambda: 501, raising=False)
    monkeypatch.setattr(cli.subprocess, "run", lauf)
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    eingeschaltet: list[bool] = []
    monkeypatch.setattr("aquaticy.voice.configure", lambda _d, an: eingeschaltet.append(an))
    cli._setup_voice(assume_yes=True)
    assert befehle == [["/opt/homebrew/bin/brew", "install", "ffmpeg", "espeak-ng"]]
    assert eingeschaltet == [True]


def test_without_homebrew_the_mac_gets_a_clear_hint(monkeypatch) -> None:
    monkeypatch.setattr(cli.platform, "system", lambda: "Darwin")
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr(cli.os, "geteuid", lambda: 501, raising=False)
    befehl, hinweis = cli._paket_befehl(["ffmpeg", "espeak-ng"])
    assert befehl == [] and "brew install ffmpeg espeak-ng" in hinweis


def test_linux_keeps_apt_get_with_sudo(monkeypatch) -> None:
    vorhanden = {"apt-get": "/usr/bin/apt-get", "sudo": "/usr/bin/sudo"}
    monkeypatch.setattr(cli.platform, "system", lambda: "Linux")
    monkeypatch.setattr("shutil.which", lambda name: vorhanden.get(name))
    monkeypatch.setattr(cli.os, "geteuid", lambda: 1000, raising=False)
    assert cli._paket_befehl(["ffmpeg"]) == (
        ["sudo", "/usr/bin/apt-get", "install", "-y", "ffmpeg"], "")


def test_the_server_is_installed_with_the_tested_versions() -> None:
    for skript in ("install-server.sh", "install-server.ps1"):
        text = (ROOT.parent / skript).read_text(encoding="utf-8")
        assert "tool install --force --reinstall -c constraints.txt ." in text, skript


@pytest.mark.skipif(not MAC, reason="nur auf einem Mac")
def test_echt_memory_on_this_mac() -> None:
    werte = system.memory_use()
    assert werte["total_gb"] > 1 and 0 < werte["used_gb"] <= werte["total_gb"]
    assert shutil.which("vm_stat") and shutil.which("sysctl")

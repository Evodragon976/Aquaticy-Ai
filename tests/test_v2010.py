"""20.1.0: Aquaticy auf dem Mac.

* install.sh prueft auf dem Mac die Xcode Command Line Tools (sonst ist git nur ein Platzhalter)
  und schlaegt fuer uv Homebrew vor. Beide sh-Skripte installieren mit constraints.txt.
* Die Nachbartabelle (`arp -an`) schreibt auf dem Mac MAC-Adressen ohne fuehrende Nullen.
* Arbeitsspeicher: macOS hat kein /proc -- belegt laut vm_stat.
* `aquaticy setup` bietet auf dem Mac Homebrew an (ffmpeg, espeak-ng, nmap).
* Ein eigener Workflow installiert und startet beide Ausgaben auf einem echten Mac.

Die Tests stellen macOS nach und laufen ueberall. Die mit "echt" im Namen laufen nur auf einem
Mac (im Workflow macos.yml) gegen die echten Programme. Jeder andere scheitert auf 20.0.0 --
ausser dem Gegentest, dass Linux und Windows weiter gehen.
"""

from __future__ import annotations

import math
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import cli, secure_network, system

from .test_v1924_umzug import _quelle, _umgebung, _uv

ROOT = Path(__file__).resolve().parents[1]
MAC = platform.system() == "Darwin"


def _mac_umgebung(tmp_path: Path, quelle: Path, *, xcode: bool, uv: bool = True
                  ) -> dict[str, str]:
    """Ein gestelltes macOS: uname sagt Darwin, xcode-select gibt es oder nicht."""
    umgebung = _umgebung(tmp_path, quelle)
    bin_dir = tmp_path / "bin"
    (bin_dir / "uname").write_text('#!/bin/sh\necho Darwin\n')
    (bin_dir / "xcode-select").write_text(
        "#!/bin/sh\n" + ('echo /Library/Developer/CommandLineTools\n' if xcode else "exit 2\n"))
    for name in ("uname", "xcode-select"):
        (bin_dir / name).chmod(0o755)
    if not uv:
        (bin_dir / "uv").unlink()
        # Ein echtes uv darf nicht im PATH stehen -- nur das Noetigste fuer das Skript.
        sauber = tmp_path / "sauber"
        sauber.mkdir()
        for name in ("git", "sh", "tr", "printf", "cat", "dirname"):
            gefunden = shutil.which(name)
            if gefunden:
                (sauber / name).symlink_to(gefunden)
        umgebung["PATH"] = f"{bin_dir}{os.pathsep}{sauber}"
    return umgebung


@pytest.mark.skipif(shutil.which("git") is None, reason="git fehlt")
@pytest.mark.parametrize("skript", ["install.sh", "install-server.sh"])
def test_on_a_mac_the_scripts_ask_for_the_command_line_tools_first(tmp_path, skript) -> None:
    quelle = _quelle(tmp_path)
    ohne = _mac_umgebung(tmp_path, quelle, xcode=False)
    lauf = subprocess.run(["sh", str(ROOT / skript), str(tmp_path / "ziel")], env=ohne,
                          capture_output=True, text=True, timeout=120, check=False)
    assert lauf.returncode == 1
    assert "Xcode Command Line Tools" in lauf.stderr and "xcode-select --install" in lauf.stderr
    assert not (tmp_path / "ziel").exists(), "nichts geladen, bevor git sicher da ist"

    mit = _mac_umgebung(tmp_path, quelle, xcode=True)
    lauf = subprocess.run(["sh", str(ROOT / skript), str(tmp_path / "ziel")], env=mit,
                          capture_output=True, text=True, timeout=120, check=False)
    assert lauf.returncode == 0, lauf.stderr
    (installiert,) = _uv(tmp_path)
    assert "tool install --force --reinstall -c constraints.txt ." in installiert


@pytest.mark.skipif(shutil.which("git") is None, reason="git fehlt")
def test_on_a_mac_a_missing_uv_points_to_homebrew(tmp_path) -> None:
    quelle = _quelle(tmp_path)
    umgebung = _mac_umgebung(tmp_path, quelle, xcode=True, uv=False)
    lauf = subprocess.run(["sh", str(ROOT / "install.sh"), str(tmp_path / "ziel")],
                          env=umgebung, capture_output=True, text=True, timeout=120, check=False)
    assert lauf.returncode == 1
    assert "brew install uv" in lauf.stderr


def test_every_install_script_uses_the_tested_versions() -> None:
    for skript in ("install.sh", "install-server.sh", "install.ps1", "install-server.ps1"):
        text = (ROOT / skript).read_text(encoding="utf-8")
        befehle = re.findall(r"uv tool install[^\n]*", text)
        assert befehle and all("-c constraints.txt" in b for b in befehle), skript


# -- Nachbartabelle -------------------------------------------------------------------------

ARP_MAC = """\
? (192.168.1.1) at 0:1b:63:84:45:e6 on en0 ifscope [ethernet]
? (192.168.1.20) at a4:83:e7:2:3:4f on en0 ifscope [ethernet]
? (192.168.1.30) at (incomplete) on en0 ifscope [ethernet]
? (192.168.1.255) at ff:ff:ff:ff:ff:ff on en0 ifscope [ethernet]
? (10.0.0.9) at 0:11:22:33:44:55 on en1 ifscope [ethernet]
"""


def test_the_mac_neighbour_table_is_read_with_short_mac_blocks(monkeypatch) -> None:
    gesehen: list[list[str]] = []

    def arp(befehl: list[str], **_kw: Any) -> Any:
        gesehen.append(befehl)
        return SimpleNamespace(returncode=0, stdout=ARP_MAC)

    monkeypatch.setattr(secure_network.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(secure_network.subprocess, "run", arp)
    geraete = {g["address"]: g["mac"] for g in secure_network.neighbours("192.168.1.0/24")}
    assert gesehen == [["arp", "-an"]]
    assert geraete == {"192.168.1.1": "00:1b:63:84:45:e6", "192.168.1.20": "a4:83:e7:02:03:4f"}


def test_linux_and_windows_neighbour_tables_still_work(monkeypatch) -> None:
    windows = "  192.168.1.7     10-22-33-44-55-66     dynamisch\n"
    monkeypatch.setattr(secure_network.platform, "system", lambda: "Windows")
    monkeypatch.setattr(secure_network.subprocess, "run",
                        lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=windows))
    assert [g["mac"] for g in secure_network.neighbours("192.168.1.0/24")] == [
        "10:22:33:44:55:66"]
    for falsch in ("fe80::1:2:3:4:5:6", "1:2:3:4:5:6:7", "aa:bb-cc:dd:ee:ff"):
        assert secure_network.MAC.search(falsch) is None, falsch


# -- Arbeitsspeicher ------------------------------------------------------------------------

VM_STAT = """\
Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               100000.
Pages active:                             300000.
Pages inactive:                           150000.
Pages speculative:                         50000.
Pages throttled:                               0.
Pages wired down:                         200000.
"""


def test_memory_on_a_mac_comes_from_sysctl_and_vm_stat(monkeypatch) -> None:
    gesamt = 16 * 1024 ** 3

    def lauf(befehl: list[str], **_kw: Any) -> Any:
        name = Path(befehl[0]).name
        if name == "sysctl":
            assert befehl[1:] == ["-n", "hw.memsize"]
            return SimpleNamespace(returncode=0, stdout=f"{gesamt}\n")
        assert name == "vm_stat"
        return SimpleNamespace(returncode=0, stdout=VM_STAT)

    monkeypatch.setattr(system.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(system.subprocess, "run", lauf)
    werte = system.memory_use()
    frei = (100000 + 150000 + 50000) * 16384
    assert werte["total_gb"] == round(gesamt / 1e9, 1)
    assert werte["used_gb"] == round((gesamt - frei) / 1e9, 1)
    assert 0 < werte["percent"] < 100


def test_broken_mac_tools_fall_back_quietly(monkeypatch) -> None:
    def kaputt(*_a: Any, **_kw: Any) -> Any:
        raise subprocess.CalledProcessError(1, "sysctl")

    monkeypatch.setattr(system.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(system.subprocess, "run", kaputt)
    assert system._mac_memory() == {}
    assert isinstance(system.memory_use(), dict)


# -- Programme installieren -----------------------------------------------------------------

def _wo(vorhanden: dict[str, str]):
    return lambda name: vorhanden.get(name)


@pytest.mark.parametrize(("os_name", "root", "vorhanden", "erwartet"), [
    ("Darwin", False, {"brew": "/opt/homebrew/bin/brew"},
     ["/opt/homebrew/bin/brew", "install", "nmap"]),
    ("Darwin", False, {"brew": "/opt/homebrew/bin/brew", "apt-get": "/usr/bin/apt-get"},
     ["/opt/homebrew/bin/brew", "install", "nmap"]),
    ("Linux", False, {"apt-get": "/usr/bin/apt-get", "sudo": "/usr/bin/sudo"},
     ["sudo", "/usr/bin/apt-get", "install", "-y", "nmap"]),
    ("Linux", True, {"apt-get": "/usr/bin/apt-get"},
     ["/usr/bin/apt-get", "install", "-y", "nmap"]),
    ("Linux", False, {"brew": "/home/linuxbrew/.linuxbrew/bin/brew"},
     ["/home/linuxbrew/.linuxbrew/bin/brew", "install", "nmap"]),
])
def test_package_commands_use_homebrew_on_a_mac(monkeypatch, os_name, root, vorhanden,
                                                erwartet) -> None:
    monkeypatch.setattr(cli.platform, "system", lambda: os_name)
    monkeypatch.setattr("shutil.which", _wo(vorhanden))
    monkeypatch.setattr(cli.os, "geteuid", lambda: 0 if root else 501, raising=False)
    assert cli._paket_befehl(["nmap"]) == (erwartet, "")


def test_without_a_package_manager_there_is_a_clear_hint(monkeypatch) -> None:
    monkeypatch.setattr("shutil.which", _wo({}))
    monkeypatch.setattr(cli.os, "geteuid", lambda: 501, raising=False)
    monkeypatch.setattr(cli.platform, "system", lambda: "Darwin")
    befehl, hinweis = cli._paket_befehl(["ffmpeg", "espeak-ng"])
    assert befehl == [] and "brew install ffmpeg espeak-ng" in hinweis and "brew.sh" in hinweis
    # Homebrew laeuft nie als root -- es verweigert das selbst.
    monkeypatch.setattr("shutil.which", _wo({"brew": "/opt/homebrew/bin/brew"}))
    monkeypatch.setattr(cli.os, "geteuid", lambda: 0, raising=False)
    assert cli._paket_befehl(["nmap"])[0] == []
    monkeypatch.setattr(cli.platform, "system", lambda: "Linux")
    monkeypatch.setattr("shutil.which", _wo({"apt-get": "/usr/bin/apt-get"}))
    monkeypatch.setattr(cli.os, "geteuid", lambda: 1000, raising=False)
    assert cli._paket_befehl(["nmap"]) == ([], "Installiere nmap als Administrator.")


def test_setup_installs_nmap_with_homebrew_on_a_mac(monkeypatch) -> None:
    befehle: list[list[str]] = []
    vorhanden = {"brew": "/opt/homebrew/bin/brew"}

    def lauf(befehl: list[str], **_kw: Any) -> Any:
        befehle.append(befehl)
        vorhanden["nmap"] = "/opt/homebrew/bin/nmap"
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(cli.platform, "system", lambda: "Darwin")
    monkeypatch.setattr("shutil.which", _wo(vorhanden))
    monkeypatch.setattr(cli.os, "geteuid", lambda: 501, raising=False)
    monkeypatch.setattr(cli.subprocess, "run", lauf)
    assert cli._install_nmap(assume_yes=True) is True
    assert befehle == [["/opt/homebrew/bin/brew", "install", "nmap"]]


# -- Workflow -------------------------------------------------------------------------------

def test_a_workflow_installs_and_starts_both_editions_on_a_real_mac() -> None:
    text = (ROOT / ".github/workflows/macos.yml").read_text(encoding="utf-8")
    assert "runs-on: macos-latest" in text
    assert "permissions:\n  contents: read" in text
    uses = re.findall(r"uses:\s*(\S+)", text)
    assert uses and all(re.fullmatch(r"actions/[\w-]+@[0-9a-f]{40}", u) for u in uses), uses
    for teil in ("skript: install.sh", "skript: install-server.sh", '/aquaticy" web',
                 "/api/auth/status", "tests/test_v2010.py", "tests/test_v2010_server.py"):
        assert teil in text, teil
    # Nichts aus Commits, Branch-Namen oder Pull Requests landet in einem Befehl.
    for zeile in text.splitlines():
        if "${{" in zeile:
            assert "github.event" not in zeile and "head_ref" not in zeile, zeile
    assert (ROOT / "server/tests/test_v2010_server.py").exists()


# -- echt auf dem Mac (nur im Workflow macos.yml) -------------------------------------------

@pytest.mark.skipif(not MAC, reason="nur auf einem Mac")
def test_echt_memory_on_this_mac() -> None:
    werte = system.memory_use()
    assert werte["total_gb"] > 1 and 0 < werte["used_gb"] <= werte["total_gb"]


@pytest.mark.skipif(not MAC, reason="nur auf einem Mac")
def test_echt_the_neighbour_table_can_be_read_on_this_mac() -> None:
    assert isinstance(secure_network.neighbours("192.168.0.0/24"), list)
    assert shutil.which("arp") and shutil.which("vm_stat") and shutil.which("sysctl")


# -- Funde aus dem Review von 20.0.0 -------------------------------------------------------

def test_landsat_never_takes_a_sentinel2_day(monkeypatch) -> None:
    from datetime import date

    from aquaticy import bildquellen as bq

    def nie(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("der Sentinel-2-Katalog passt nicht zu Landsat")

    monkeypatch.setattr(bq, "_json", nie)
    plan = bq.satellitenbild(None, 48.1, 11.6, quelle="landsat",  # type: ignore[arg-type]
                             heute=date(2026, 12, 10))
    assert plan["datum"] == "2026-12-07" and "8 Tage" in plan["hinweis"]


@pytest.mark.parametrize(("lat", "lon"), [(-17.7, 179.99), (10.0, -179.95), (89.99, 0.0),
                                          (-89.99, 10.0)])
def test_the_box_stays_square_at_the_date_line_and_the_poles(lat, lon) -> None:
    from aquaticy import bildquellen as bq

    west, sued, ost, nord = bq.kasten(lat, lon, 100)
    _, s0, _, n0 = bq.kasten(lat if abs(lat) < 80 else 0.0, 0.0, 100)
    assert -180 <= west < ost <= 180 and -90 <= sued < nord <= 90
    assert abs((nord - sued) - (n0 - s0)) < 1e-9
    breite = 100 / (111.32 * max(0.05, math.cos(math.radians(lat))))
    assert abs((ost - west) - min(360.0, breite)) < 1e-6


def test_a_radius_of_zero_means_the_smallest_area(monkeypatch) -> None:
    from aquaticy import bildquellen as bq

    bq._SPEICHER.clear()
    kameras = [{"id": n, "name": f"K{n}", "is_on": True, "should_appear": True,
                "location": {"coordinates": [-123.1 + n * 0.01, 49.3]}} for n in range(1, 5)]
    monkeypatch.setattr(bq, "_json", lambda *a, **k: kameras)
    ergebnis = bq.webcams_suchen(None, 49.3, -123.1, radius_km=0, anzahl=0)  # type: ignore
    assert [k["name"] for k in ergebnis["kameras"]] == ["K1"]
    bq._SPEICHER.clear()

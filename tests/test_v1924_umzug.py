"""19.2.4: Aquaticy-Server liegt jetzt in server/ dieses Repos.

Es gibt weiter zwei Ausgaben -- Aquaticy (Hauptordner) und Aquaticy-Server (server/) -- mit
je einem Install-Skript. Jedes laedt und installiert nur seine Ausgabe, nie die andere.
Diese Tests laufen die Skripte echt durch: mit einem lokalen Git-Repo und einem gestellten
``uv``, das nur aufschreibt, wo es installieren sollte.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BRANCH = "Aquaticy-ai"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
       "-c", "init.defaultBranch=" + BRANCH]

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git fehlt")


def _quelle(tmp_path: Path) -> Path:
    """Ein Repo mit beiden Ausgaben -- wie Aquaticy-Ai seit 19.2.4."""
    quelle = tmp_path / "Aquaticy-Ai"
    for unter in ("", "server"):
        (quelle / unter / "aquaticy").mkdir(parents=True)
        (quelle / unter / "aquaticy/__init__.py").write_text(f'ausgabe = "{unter or "ai"}"\n')
        (quelle / unter / "pyproject.toml").write_text("[project]\nname = 'aquaticy'\n")
    for skript in ("install.sh", "install-server.sh", "install.ps1", "install-server.ps1"):
        shutil.copy(ROOT / skript, quelle / skript)
    subprocess.run([*GIT, "init", "-q"], cwd=quelle, check=True)
    subprocess.run([*GIT, "add", "."], cwd=quelle, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "beide"], cwd=quelle, check=True)
    return quelle


def _umgebung(tmp_path: Path, quelle: Path) -> dict[str, str]:
    """Ein gestelltes uv und aquaticy: Sie schreiben nur auf, wo sie aufgerufen wurden."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    protokoll = tmp_path / "uv.log"
    for name in ("uv", "aquaticy"):
        datei = bin_dir / name
        datei.write_text(f'#!/bin/sh\necho "{name} $PWD $*" >> "{protokoll}"\n')
        datei.chmod(0o755)
    return {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "HOME": str(tmp_path / "home"), "AQUATICY_REPO": quelle.as_uri(),
            "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"), "GIT_TERMINAL_PROMPT": "0"}


def _inhalt(ordner: Path) -> list[str]:
    return sorted(p.name for p in ordner.iterdir())


def _uv(tmp_path: Path) -> list[str]:
    return [z for z in (tmp_path / "uv.log").read_text().splitlines() if z.startswith("uv ")]


@pytest.mark.parametrize("skript", ["install.sh", "install-server.sh"])
def test_each_script_fetches_and_installs_only_its_edition(tmp_path, skript) -> None:
    quelle = _quelle(tmp_path)
    umgebung = _umgebung(tmp_path, quelle)
    ziel = tmp_path / "ziel"
    lauf = subprocess.run(["sh", str(ROOT / skript), str(ziel)], env=umgebung,
                          capture_output=True, text=True, timeout=120, check=False)
    assert lauf.returncode == 0, lauf.stderr
    (installiert,) = _uv(tmp_path)
    if skript == "install.sh":
        assert "server" not in _inhalt(ziel), "der Server-Teil wird nicht geladen"
        assert "aquaticy" in _inhalt(ziel)
        assert installiert.startswith(f"uv {ziel} tool install")
    else:
        assert _inhalt(ziel) == [".git", "server"], "nur der Server-Teil"
        assert installiert.startswith(f"uv {ziel / 'server'} tool install")
    # 20.1.0: mit den getesteten Versionen (constraints.txt), wie das Auto-Update.
    assert "--force --reinstall -c constraints.txt ." in installiert

    # Noch einmal = aktualisieren: holt Neues und bleibt bei der eigenen Ausgabe.
    (quelle / "neu.txt").write_text("neu\n")
    (quelle / "server" / "neu.txt").write_text("neu\n")
    subprocess.run([*GIT, "add", "."], cwd=quelle, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "neu"], cwd=quelle, check=True)
    lauf = subprocess.run(["sh", str(ROOT / skript), str(ziel)], env=umgebung,
                          capture_output=True, text=True, timeout=120, check=False)
    assert lauf.returncode == 0, lauf.stderr
    if skript == "install.sh":
        assert (ziel / "neu.txt").exists() and not (ziel / "server").exists()
    else:
        assert (ziel / "server" / "neu.txt").exists() and not (ziel / "neu.txt").exists()


def test_an_old_server_clone_is_not_touched(tmp_path) -> None:
    quelle = _quelle(tmp_path)
    umgebung = _umgebung(tmp_path, quelle)
    alt = tmp_path / "Aquaticy-Server"
    subprocess.run([*GIT, "init", "-q", str(alt)], check=True)
    subprocess.run(["git", "-C", str(alt), "remote", "add", "origin",
                    "https://github.com/Evodragon976/Aquaticy-Server.git"], check=True)
    lauf = subprocess.run(["sh", str(ROOT / "install-server.sh"), str(alt)], env=umgebung,
                          capture_output=True, text=True, timeout=60, check=False)
    assert lauf.returncode != 0 and "anderer Klon" in lauf.stderr
    assert not (tmp_path / "uv.log").exists(), "nichts installiert"


def _klein_geschrieben(quelle: Path) -> Path:
    """Dasselbe Repo unter kleingeschriebenem Namen (20.2.2).

    macOS unterscheidet Gross- und Kleinschreibung im Dateisystem meist nicht: Dort ist
    ``aquaticy-ai`` schon dasselbe wie ``Aquaticy-Ai``, und ein Link daneben warf
    ``FileExistsError``. Ein Link entsteht nur, wo es den Namen noch nicht gibt (Linux).
    """
    klein = quelle.with_name(quelle.name.lower())
    if not klein.exists():
        klein.symlink_to(quelle)
    return klein


def test_lowercase_name_works_where_it_already_exists(tmp_path) -> None:
    """Wie auf macOS: Der kleingeschriebene Name gibt es schon -- kein Fehler, dasselbe Repo."""
    quelle = tmp_path / "Aquaticy-Ai"
    quelle.mkdir()
    # Unter Linux steht ein Link fuer das Dateisystem von macOS. Dort gibt es den Namen schon.
    if not (tmp_path / "aquaticy-ai").exists():
        (tmp_path / "aquaticy-ai").symlink_to(quelle)
    klein = _klein_geschrieben(quelle)
    assert klein.name == "aquaticy-ai"
    # Derselbe Ordner. Der Pfad behaelt auf dem Mac seine Schreibweise, auch nach resolve().
    assert klein.samefile(quelle)


@pytest.mark.parametrize("skript", ["install.sh", "install-server.sh"])
def test_a_clone_with_other_letter_case_is_updated(tmp_path, skript) -> None:
    """Klone mit kleingeschriebener Adresse (github.com/x/aquaticy-ai) sind dieselben -- die
    .sh-Skripte verglichen vorher mit Gross- und Kleinschreibung, PowerShell nicht."""
    quelle = _quelle(tmp_path)
    umgebung = _umgebung(tmp_path, quelle)
    ziel = tmp_path / "ziel"
    subprocess.run(["sh", str(ROOT / skript), str(ziel)], env=umgebung, check=True,
                   capture_output=True, timeout=120)
    klein = _klein_geschrieben(quelle)
    subprocess.run(["git", "-C", str(ziel), "remote", "set-url", "origin", klein.as_uri()],
                   check=True)
    lauf = subprocess.run(["sh", str(ROOT / skript), str(ziel)], env=umgebung,
                          capture_output=True, text=True, timeout=120, check=False)
    assert lauf.returncode == 0, lauf.stderr
    assert len(_uv(tmp_path)) == 2, "zweimal installiert: neu und aktualisiert"


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell fehlt")
@pytest.mark.parametrize("skript", ["install.ps1", "install-server.ps1"])
def test_the_powershell_scripts_do_the_same(tmp_path, skript) -> None:
    quelle = _quelle(tmp_path)
    umgebung = _umgebung(tmp_path, quelle)
    ziel = tmp_path / "ziel"
    lauf = subprocess.run(["pwsh", "-NoLogo", "-NoProfile", "-File", str(ROOT / skript),
                           "-Ziel", str(ziel)], env=umgebung, capture_output=True, text=True,
                          timeout=180, check=False)
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    eintraege = _uv(tmp_path)
    if skript == "install.ps1":
        assert "server" not in _inhalt(ziel)
        assert eintraege[0].startswith(
            f"uv {ziel} tool install --force --reinstall -c constraints.txt .")
    else:
        assert _inhalt(ziel) == [".git", "server"]
        assert eintraege[0].startswith(
            f"uv {ziel / 'server'} tool install --force --reinstall -c constraints.txt .")


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell fehlt")
def test_powershell_errors_never_close_the_window(tmp_path) -> None:
    """Mit irm | iex liefe ein exit im Fenster des Nutzers -- und schloesse es."""
    for skript in ("install.ps1", "install-server.ps1"):
        text = (ROOT / skript).read_text(encoding="utf-8")
        assert "exit" not in text.replace("# Mit irm | iex: Fehler enden mit throw, nie mit "
                                          "exit (das schloesse das Fenster).", "")


# -- Pakete: keine Ausgabe nimmt die andere mit ---------------------------------------------------


def test_the_normal_package_leaves_server_out() -> None:
    daten = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    bau = daten["tool"]["hatch"]["build"]["targets"]
    assert bau["wheel"]["packages"] == ["aquaticy"]
    assert "/server" in bau["sdist"]["exclude"]


def test_the_server_package_is_its_own() -> None:
    daten = tomllib.loads((ROOT / "server" / "pyproject.toml").read_text(encoding="utf-8"))
    assert daten["project"]["urls"]["Homepage"].endswith("Evodragon976/Aquaticy-Ai")
    assert daten["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == ["aquaticy"]


# -- GitHub Actions: beide Ausgaben, feste Commits ------------------------------------------------


def test_the_workflow_checks_both_editions_with_pinned_actions() -> None:
    import re

    text = (ROOT / ".github/workflows/security.yml").read_text(encoding="utf-8")
    assert "working-directory: server" in text
    uses = re.findall(r"uses:\s*(\S+)", text)
    assert len(uses) == 4
    assert all(re.fullmatch(r"actions/[\w-]+@[0-9a-f]{40}", eintrag) for eintrag in uses), uses
    assert not (ROOT / "server" / ".github").exists(), "GitHub liest nur den Hauptordner"

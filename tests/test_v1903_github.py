"""19.0.3: Aquaticy pusht auch ein neues Projekt aus der virtual machine zu GitHub.

Bis 19.0.2 nahm github_write action=push nur Ordner, die vorher mit checkout aus GitHub kamen.
Ein neues Projekt in /work (etwa /work/Music-project) lehnte es ab. Das Modell versuchte es
dann mit git in der VM, wo es absichtlich keinen Schluessel gibt, und erfand einen Grund
("Problem im Dateisystem"). Jeder Test scheitert auf 19.0.2.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from aquaticy import addons, github_write
from tests.test_v1500 import BASE, FakeBox, github  # noqa: F401

NEU = "5" * 40
MP3 = b"ID3\x04\x00" + bytes(range(256)) * 40


class ProjektBox(FakeBox):
    """Eine VM mit einem eigenen Projekt in /work/Music-project -- nie von GitHub geholt."""

    def __init__(self, *, ohne_ordner: bool = False, ohne_liste: bool = False) -> None:
        super().__init__()
        self.ohne_ordner = ohne_ordner
        self.ohne_liste = ohne_liste
        self.dateien = {"/work/Music-project/README.md": b"# Musik\n",
                        "/work/Music-project/songs/lied.mp3": MP3,
                        "/work/Music-project/play.py": b"print('spielt')\n"}
        self.alle = [{"path": "README.md", "status": "neu", "mode": "100644", "size": 8},
                     {"path": "play.py", "status": "neu", "mode": "100755", "size": 15},
                     {"path": "songs/lied.mp3", "status": "neu", "mode": "100644",
                      "size": len(MP3)}]

    def run(self, command: str, timeout: int = 0) -> Any:
        self.befehle.append(command)
        if command.endswith(" all"):
            if self.ohne_ordner:
                return SimpleNamespace(exit_code=6, stdout='{"error": "ordner"}')
            return SimpleNamespace(exit_code=0, stdout=json.dumps({"changes": self.alle}))
        if command.endswith(" diff") and self.ohne_liste:
            return SimpleNamespace(exit_code=5, stdout='{"error": "manifest"}')
        return super().run(command, timeout)


def _push(box: Any, **extra: Any) -> dict[str, Any]:
    return box.call("github_write", {"action": "push", "repo": "o/r", "dir": "Music-project",
                                     "message": "Musikprojekt", **extra})


def test_a_new_project_from_the_vm_is_pushed_to_its_own_branch(
        github, monkeypatch) -> None:  # noqa: F811
    box, fake, fragen, _ = github
    vm = ProjektBox()
    box.github_vm_ready = lambda: True
    monkeypatch.setattr(box, "_sandbox", lambda: vm)
    ergebnis = _push(box)
    assert ergebnis.get("commit") == NEU, ergebnis
    assert ergebnis["branch"].startswith("aquaticy/") and ergebnis["new_branch"]
    assert "kommt nicht von GitHub" in fragen[-1] and "songs/lied.mp3" in fragen[-1]
    commit = next(c[2] for c in fake.writes() if c[1].endswith("/git/commits"))
    assert commit["parents"] == [BASE], "auf dem Stand des Standard-Branches"
    baum = next(c[2] for c in fake.writes() if c[1].endswith("/git/trees"))
    assert {e["path"] for e in baum["tree"]} == {"README.md", "play.py", "songs/lied.mp3"}
    assert all(e["sha"] for e in baum["tree"]), "nichts wird geloescht"
    assert next(e for e in baum["tree"] if e["path"] == "play.py")["mode"] == "100755"
    assert not any(c[1].endswith("/refs/heads/main") for c in fake.writes()), "nie main"
    eintrag = json.loads((box.settings.data_dir / "github-checkouts.json").read_text())
    assert eintrag["/work/Music-project"]["repo"] == "o/r"
    assert eintrag["/work/Music-project"]["sha"] == NEU
    assert any(" ack " in befehl for befehl in vm.befehle), "die Dateiliste wird gemerkt"


def test_the_second_push_builds_on_the_first(github, monkeypatch) -> None:  # noqa: F811
    box, fake, fragen, _ = github
    vm = ProjektBox()
    box.github_vm_ready = lambda: True
    monkeypatch.setattr(box, "_sandbox", lambda: vm)
    erster = _push(box)
    vm.diff = [{"path": "play.py", "status": "geändert", "mode": "100755", "size": 15}]
    zweiter = _push(box, message="Mehr Musik")
    assert zweiter.get("commit") == NEU and zweiter["branch"] == erster["branch"], zweiter
    commits = [c[2] for c in fake.writes() if c[1].endswith("/git/commits")]
    assert commits[-1]["parents"] == [NEU], "baut auf dem ersten Push auf"
    assert any(c[0] == "PATCH" for c in fake.writes()), "derselbe Branch, ohne force"
    assert "kommt nicht von GitHub" not in fragen[-1]


def test_a_vm_that_was_reset_pushes_the_folder_again(github, monkeypatch) -> None:  # noqa: F811
    """Die Zuordnung liegt noch beim Rechner, die Dateiliste in der VM ist weg."""
    box, _, _, _ = github
    box.github_vm_ready = lambda: True
    box._github_checkout_merken("/work/Music-project", {"repo": "o/r", "sha": BASE})
    monkeypatch.setattr(box, "_sandbox", lambda: ProjektBox(ohne_liste=True))
    assert _push(box).get("commit") == NEU


def test_an_empty_repo_gets_a_clear_message(github, monkeypatch) -> None:  # noqa: F811
    box, fake, _, _ = github
    box.github_vm_ready = lambda: True
    monkeypatch.setattr(box, "_sandbox", lambda: ProjektBox())
    echt = fake.__call__

    def leer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and "/commits/" in request.url.path:
            return httpx.Response(409, json={"message": "Git Repository is empty."})
        return echt(request)

    monkeypatch.setattr(type(fake), "__call__", lambda self, request: leer(request))
    ergebnis = _push(box)
    assert "noch leer" in ergebnis["error"] and not fake.writes()


def test_a_missing_folder_is_named(github, monkeypatch) -> None:  # noqa: F811
    box, fake, _, _ = github
    box.github_vm_ready = lambda: True
    monkeypatch.setattr(box, "_sandbox", lambda: ProjektBox(ohne_ordner=True))
    ergebnis = _push(box)
    assert "gibt es in der VM nicht" in ergebnis["error"] and not fake.writes()


def test_a_folder_from_another_repo_is_not_pushed_here(github, monkeypatch) -> None:  # noqa: F811
    box, fake, _, _ = github
    box.github_vm_ready = lambda: True
    box._github_checkout_merken("/work/Music-project", {"repo": "o/anders", "sha": BASE})
    monkeypatch.setattr(box, "_sandbox", lambda: ProjektBox())
    assert "gehört zu o/anders" in _push(box)["error"] and not fake.writes()


# -- git push in der VM: ein klarer Weg statt eines erfundenen Grundes ---------------------------


class _Lauf:
    def run(self, command: str, timeout: int = 0, stop: Any = None) -> Any:
        from aquaticy.sandbox import RunResult

        return RunResult(128, "", "fatal: could not read Username for 'https://github.com'",
                         0.2)


@pytest.mark.parametrize("befehl", [
    "cd /work/Music-project && git init && git add . && git commit -m x && git push -u origin main",
    "git -C /work/Music-project remote add origin https://github.com/o/r.git",
    "gh repo create o/r --push",
])
def test_git_push_in_the_vm_points_to_github_write(
        github, monkeypatch, befehl: str) -> None:  # noqa: F811
    box, _, _, _ = github
    box.github_vm_ready = lambda: True
    monkeypatch.setattr(box, "_sandbox", lambda: _Lauf())
    hinweis = box.vm_run(befehl)["hinweis"]
    assert "keinen GitHub-Zugang" in hinweis and "github_write action=push" in hinweis


def test_the_hint_names_the_real_reason(github, monkeypatch, settings) -> None:  # noqa: F811
    box, _, _, _ = github
    monkeypatch.setattr(box, "_sandbox", lambda: _Lauf())
    box.github_vm_ready = lambda: False
    assert "Code-Chat" in box.vm_run("git push")["hinweis"]
    addons.set_rights(settings, "github", {"inhalte": "ja"})
    assert "Lesen und ändern" in box.vm_run("git push")["hinweis"]
    settings.github_token = ""
    assert "GitHub-Add-on ein" in box.vm_run("git push")["hinweis"]
    assert "hinweis" not in box.vm_run("python3 play.py")


def test_the_tool_description_offers_push_for_own_folders() -> None:
    from aquaticy.tools import GITHUB_WRITE_SCHEMA

    text = GITHUB_WRITE_SCHEMA["function"]["description"]
    assert "ohne checkout" in text and "Nie git push in der VM" in text


# -- Der Helfer in der VM, echt ausgefuehrt --------------------------------------------------------


def _helfer(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-I", "-c", github_write.MANIFEST, *args],
                          capture_output=True, text=True, timeout=30, check=False)


def test_the_vm_helper_lists_a_new_folder_without_git_and_manifest(tmp_path: Path) -> None:
    ordner = tmp_path / "Music-project"
    (ordner / "songs").mkdir(parents=True)
    (ordner / "songs" / "lied.mp3").write_bytes(MP3)
    (ordner / "README.md").write_text("# Musik\n")
    (ordner / ".git").mkdir()
    (ordner / ".git" / "config").write_text("[core]\n")
    skip = json.dumps(list(github_write.SKIP))
    lauf = _helfer(str(ordner), skip, "all")
    assert lauf.returncode == 0, lauf.stderr
    pfade = [c["path"] for c in json.loads(lauf.stdout)["changes"]]
    assert pfade == ["README.md", "songs/lied.mp3"]
    assert _helfer(str(tmp_path / "fehlt"), skip, "all").returncode == 6
    # Der erste "ack" legt die Dateiliste an (vorher brach er ohne Liste ab).
    gemerkt = _helfer(str(ordner), skip, "ack", json.dumps({"README.md": ["a" * 40, "100644", 8]}))
    assert gemerkt.returncode == 0, gemerkt.stderr
    assert json.loads((ordner / ".aquaticy-github.json").read_text()) == {
        "README.md": ["a" * 40, "100644", 8]}
    assert os.path.exists(ordner / ".aquaticy-github.json")


def test_audio_files_are_not_taken_for_secrets() -> None:
    assert github_write.secret_problem("songs/lied.mp3", MP3) == ""
    assert github_write.secret_problem("songs/rauschen.wav", os.urandom(300_000)) == ""


# -- Weitere Funde (19.0.3) ----------------------------------------------------------------------


def test_firewalld_blocks_survive_a_restart() -> None:
    """firewalld-Sperren galten nur bis zum Neustart (ohne --permanent)."""
    from aquaticy import secure_defense

    for action, extra in (("block_port", {"port": 8080}),
                          ("block_ip", {"address": "192.168.1.9", "router": "192.168.1.1"})):
        befehl = secure_defense.build(action, host="192.168.1.5", subnet="192.168.1.0/24",
                                      **extra)["command"]
        assert "firewall-cmd --permanent --add-rich-rule=" in befehl
    aufheben = secure_defense.build("unblock_ip", host="192.168.1.5", address="192.168.1.9",
                                    subnet="192.168.1.0/24")["command"]
    assert "firewall-cmd --permanent --remove-rich-rule=" in aufheben


def test_a_new_question_waits_for_a_free_step_instead_of_failing(settings) -> None:
    """Nach ein paar schnellen Abbruechen waren alle Plaetze belegt -- die Frage brach ab."""
    import threading

    from aquaticy.agent import Agent

    agent = Agent(settings, cache=None)
    for _ in range(4):
        assert agent._step_slots.acquire(blocking=False)
    threading.Timer(0.5, agent._step_slots.release).start()
    assert agent._abbrechbar(lambda: "fertig") == "fertig"

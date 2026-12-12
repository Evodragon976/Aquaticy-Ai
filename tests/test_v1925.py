"""19.2.5: Funde aus der Pruefung von 19.2.4.

Jeder Test scheitert auf 19.2.4 (cf957c2).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any

import pytest

from aquaticy import secure_pro

# -- /btw: offene Nachtraege auf jedem Weg aus ask() ----------------------------------------------


def test_a_note_on_an_early_return_is_handed_back(settings, monkeypatch) -> None:
    """Rat der Modelle, Rechtspruefung, Quantenrechnen und leere Frage enden ohne _finish."""
    from aquaticy.agent import Agent, AgentResult

    agent = Agent(settings, cache=None)
    ereignisse: list[tuple[str, dict[str, Any]]] = []
    agent.on_event = lambda name, payload: ereignisse.append((name, payload))

    def frueh_zurueck(question: str, **kw: Any) -> AgentResult:
        assert agent.nachtrag("Und auch Spanien"), "waehrend der Aufgabe angenommen"
        return AgentResult(answer="Antwort des Rats")

    monkeypatch.setattr(agent, "_ask_turn", frueh_zurueck)
    agent.ask("Was ist die Hauptstadt von Frankreich?")
    assert ("btw_rest", {"texts": ["Und auch Spanien"], "zurueck": False}) in ereignisse
    assert not agent.nachtrag("Noch etwas"), "danach ist die Aufgabe zu"


def test_stop_during_the_check_hands_the_note_back(settings, monkeypatch) -> None:
    from aquaticy.agent import Agent

    agent = Agent(settings, cache=None)
    ereignisse: list[tuple[str, dict[str, Any]]] = []
    agent.on_event = lambda name, payload: ereignisse.append((name, payload))
    agent._nachtraege.oeffnen()
    agent.nachtrag("Erster Nachtrag")
    agent.nachtrag("Zweiter Nachtrag")

    def stopp_mitten_drin(text: str) -> str:
        agent.cancel()
        return "Abgebrochen."

    monkeypatch.setattr(agent, "_nachtrag_absage", stopp_mitten_drin)
    agent._nachtraege_aufnehmen()
    zurueck = [p for n, p in ereignisse if n == "btw_rest"]
    assert zurueck == [{"texts": ["Erster Nachtrag", "Zweiter Nachtrag"], "zurueck": True}]
    assert not any(n == "btw_done" for n, _ in ereignisse), "keine Absage"


# -- Eigene Dienste: Speicherplatz ist kein Lager -------------------------------------------------


@pytest.mark.parametrize("text", [
    "How many GB are left in my storage?",
    "Mein Storage hat nur noch 5 GB frei, was tun?",
    "Is my storage full?",
])
def test_device_storage_questions_go_to_the_web(text: str) -> None:
    from aquaticy.ownservices import own_sources

    assert "storage" not in own_sources(text)


def test_inventory_questions_with_sizes_stay_in_the_inventory() -> None:
    from aquaticy.ownservices import own_sources

    assert "storage" in own_sources("Wie viele 500 GB Festplatten sind in meinem Lager?")


# -- Secure Pro: halbe Sperre ist keine Sperre ----------------------------------------------------


@pytest.mark.skipif(shutil.which("bash") is None or not hasattr(os, "geteuid")
                    or os.geteuid() != 0, reason="braucht bash und root")
def test_a_failed_ipv6_block_ends_with_the_partial_code(tmp_path) -> None:
    from aquaticy import secure_defense

    befehl = secure_defense.build("block_port", host="192.168.1.5", port=8080,
                                  subnet="192.168.1.0/24")["command"]
    ordner = tmp_path / "bin"
    ordner.mkdir()
    regeln = tmp_path / "v4"
    for name, skript in (("iptables", f'case "$1" in -C) exit 1 ;; -I) echo "$*" >> {regeln} ;;'
                                      " esac\n"),
                         ("ip6tables", "echo 'Permission denied' >&2; exit 4\n")):
        (ordner / name).write_text("#!/bin/sh\n" + skript)
        (ordner / name).chmod(0o755)
    lauf = subprocess.run(["bash", "-c", befehl], capture_output=True, text=True, timeout=20,
                          env={**os.environ, "PATH": f"{ordner}:/usr/bin:/bin"}, check=False)
    assert lauf.returncode == secure_defense.TEILWEISE, lauf.stderr
    assert "--dport 8080" in regeln.read_text() and "Nur IPv4" in lauf.stderr


def test_the_tool_never_reports_a_partial_block_as_done(settings, monkeypatch) -> None:
    from aquaticy import secure_defense
    from aquaticy.tools import Toolbox

    monkeypatch.setattr(secure_pro, "own_addresses", lambda router="": frozenset())
    box = Toolbox(settings)
    box.secure_mode = True
    box.secure_provider = lambda name, args: ({"ok": True, "subnet": "192.168.1.0/24",
                                               "router": "192.168.1.1"}
                                              if name == "secure_vm" else {"allowed": True})
    box.lan_ssh = lambda **kw: {"exit_code": secure_defense.TEILWEISE}  # type: ignore
    try:
        ergebnis = box.call("secure_defend", {"action": "block_port", "host": "192.168.1.20",
                                              "user": "pi", "server_key": "ssh-ed25519 AAAA",
                                              "port": 4444})
        assert "Nur teilweise" in ergebnis.get("error", ""), ergebnis
    finally:
        box.close()


# -- virtual machine: ein wartender Timer loescht keine frisch genutzte Box ----------------------


def test_a_stale_idle_timer_keeps_a_box_that_was_just_used(monkeypatch) -> None:
    import time

    from aquaticy import sandbox

    box = sandbox.Sandbox(headless=True)
    box.runtime = sandbox.Runtime(binary="/usr/bin/docker", kind="docker", label="Docker")
    box._name = "aquaticy-test-box"
    geloescht: list[str] = []
    monkeypatch.setattr(box, "_destroy_locked", lambda grund: geloescht.append(grund))
    box.last_used = time.time()  # eben noch benutzt (touch nach dem Start des alten Timers)
    box._idle_out()
    assert geloescht == []
    box.last_used = time.time() - box.idle_seconds - 1
    box._idle_out()
    assert geloescht, "nach echten 20 Minuten Ruhe raeumt er auf"


# -- Install-Skripte: Klon auf einem anderen Branch -----------------------------------------------


@pytest.mark.skipif(shutil.which("git") is None, reason="git fehlt")
@pytest.mark.parametrize("skript", ["install.sh", "install-server.sh"])
def test_a_clone_on_another_branch_is_switched_and_updated(tmp_path, skript) -> None:
    from tests.test_v1924_umzug import GIT, ROOT, _quelle, _umgebung, _uv

    quelle = _quelle(tmp_path)
    subprocess.run([*GIT, "branch", "main"], cwd=quelle, check=True)
    umgebung = _umgebung(tmp_path, quelle)
    ziel = tmp_path / "ziel"
    subprocess.run(["sh", str(ROOT / skript), str(ziel)], env=umgebung, check=True,
                   capture_output=True, timeout=120)
    subprocess.run(["git", "-C", str(ziel), "fetch", "-q", "origin", "main"], check=True)
    subprocess.run(["git", "-C", str(ziel), "switch", "-q", "-c", "main", "FETCH_HEAD"],
                   check=True)
    (quelle / "neu.txt").write_text("neu\n")
    (quelle / "server" / "neu.txt").write_text("neu\n")
    subprocess.run([*GIT, "add", "."], cwd=quelle, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "neu"], cwd=quelle, check=True)
    lauf = subprocess.run(["sh", str(ROOT / skript), str(ziel)], env=umgebung,
                          capture_output=True, text=True, timeout=120, check=False)
    assert lauf.returncode == 0, lauf.stderr
    zweig = subprocess.run(["git", "-C", str(ziel), "branch", "--show-current"],
                           capture_output=True, text=True, check=True).stdout.strip()
    assert zweig == "Aquaticy-ai" and len(_uv(tmp_path)) == 2
    assert (ziel / ("neu.txt" if skript == "install.sh" else "server/neu.txt")).exists()


def test_the_docker_build_leaves_the_server_out() -> None:
    from tests.test_v1924_umzug import ROOT

    zeilen = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "server" in zeilen


@pytest.mark.skipif(shutil.which("git") is None or shutil.which("pwsh") is None,
                    reason="git oder PowerShell fehlt")
@pytest.mark.parametrize("skript", ["install.ps1", "install-server.ps1"])
def test_powershell_switches_a_clone_on_another_branch(tmp_path, skript) -> None:
    from tests.test_v1924_umzug import GIT, ROOT, _quelle, _umgebung, _uv

    quelle = _quelle(tmp_path)
    subprocess.run([*GIT, "branch", "main"], cwd=quelle, check=True)
    umgebung = _umgebung(tmp_path, quelle)
    ziel = tmp_path / "ziel"
    aufruf = ["pwsh", "-NoLogo", "-NoProfile", "-File", str(ROOT / skript), "-Ziel", str(ziel)]
    subprocess.run(aufruf, env=umgebung, check=True, capture_output=True, timeout=180)
    subprocess.run(["git", "-C", str(ziel), "fetch", "-q", "origin", "main"], check=True)
    subprocess.run(["git", "-C", str(ziel), "switch", "-q", "-c", "main", "FETCH_HEAD"],
                   check=True)
    lauf = subprocess.run(aufruf, env=umgebung, capture_output=True, text=True, timeout=180,
                          check=False)
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    zweig = subprocess.run(["git", "-C", str(ziel), "branch", "--show-current"],
                           capture_output=True, text=True, check=True).stdout.strip()
    assert zweig == "Aquaticy-ai"
    assert len([z for z in _uv(tmp_path) if " tool install " in z]) == 2

"""19.0.2: Weitere Fehler und Sicherheitsluecken (code-review, security-review).

Jeder Test scheitert auf dem Stand 19.0.1.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from aquaticy import secure_defense

NETZ = "192.168.1.0/24"


# -- Secure Pro: Abwehr ---------------------------------------------------------------------


def test_no_device_is_blocked_without_a_stored_router() -> None:
    """Ohne gespeicherten Router war er nicht geschuetzt -- die Sperre konnte ihn treffen."""
    with pytest.raises(ValueError, match="Router-IP"):
        secure_defense.build("block_ip", host="192.168.1.5", address="192.168.1.1",
                             subnet=NETZ, router="")
    # Aufheben geht weiter -- auch ohne Router.
    assert secure_defense.build("unblock_ip", host="192.168.1.5", address="192.168.1.9",
                                subnet=NETZ, router="")["command"]
    assert secure_defense.build("block_ip", host="192.168.1.5", address="192.168.1.9",
                                subnet=NETZ, router="192.168.1.1")["command"]


def _schale(tmp_path: Path, befehl: str) -> list[str]:
    """Fuehrt den Abwehr-Befehl mit einem nachgebauten iptables/ip6tables aus."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    regeln = tmp_path / "regeln"
    regeln.touch()
    for name in ("iptables", "ip6tables"):
        skript = bin_dir / name
        skript.write_text(f"""#!/bin/sh
art="$1"; shift 2; regel="{name} $*"
case "$art" in
  -C) grep -qxF "$regel" "{regeln}" ;;
  -I) echo "$regel" >> "{regeln}" ;;
  -D) grep -qxF "$regel" "{regeln}" || exit 1
      grep -vxF "$regel" "{regeln}" > "{regeln}.neu"; n=$(grep -cxF "$regel" "{regeln}")
      mv "{regeln}.neu" "{regeln}"; i=1
      while [ "$i" -lt "$n" ]; do echo "$regel" >> "{regeln}"; i=$((i+1)); done ;;
esac
""")
        skript.chmod(0o755)
    umgebung = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin"}
    for name in ("sudo", "ufw", "firewall-cmd"):
        assert shutil.which(name, path="/usr/bin:/bin") in (None, f"/usr/bin/{name}")
    lauf = subprocess.run(["bash", "-c", befehl.replace("sudo -n", "")], env=umgebung,
                          capture_output=True, text=True, timeout=20, check=False)
    assert lauf.returncode == 0, lauf.stderr
    return regeln.read_text().splitlines()


@pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt", reason="braucht bash")
@pytest.mark.skipif(os.geteuid() != 0 if hasattr(os, "geteuid") else True,
                    reason="aquaticy_priv ruft ohne root sudo")
def test_blocking_twice_makes_one_rule_and_unblocking_removes_it(tmp_path: Path) -> None:
    sperren = secure_defense.build("block_ip", host="192.168.1.5", address="192.168.1.9",
                                   subnet=NETZ, router="192.168.1.1")["command"]
    aufheben = secure_defense.build("unblock_ip", host="192.168.1.5", address="192.168.1.9",
                                    subnet=NETZ)["command"]
    _schale(tmp_path, sperren)
    assert _schale(tmp_path, sperren) == ["iptables -s 192.168.1.9 -j DROP"]
    assert _schale(tmp_path, aufheben) == []


@pytest.mark.skipif(shutil.which("bash") is None or os.name == "nt", reason="braucht bash")
@pytest.mark.skipif(os.geteuid() != 0 if hasattr(os, "geteuid") else True,
                    reason="aquaticy_priv ruft ohne root sudo")
def test_a_blocked_port_is_closed_for_ipv6_too(tmp_path: Path) -> None:
    sperren = secure_defense.build("block_port", host="192.168.1.5", port=8080,
                                   subnet=NETZ)["command"]
    assert sorted(_schale(tmp_path, sperren)) == [
        "ip6tables -p tcp --dport 8080 -j DROP", "iptables -p tcp --dport 8080 -j DROP"]
    aufheben = secure_defense.build("unblock_port", host="192.168.1.5", port=8080,
                                    subnet=NETZ)["command"]
    assert _schale(tmp_path, aufheben) == []


def test_ufw_without_rules_still_blocks() -> None:
    """``ufw insert 1`` scheitert, solange es keine Regel gibt -- dann hinten anfuegen."""
    befehl = secure_defense.build("block_port", host="192.168.1.5", port=8080,
                                  subnet=NETZ)["command"]
    assert "ufw insert 1 deny 8080/tcp 2>/dev/null || aquaticy_priv ufw deny 8080/tcp" in befehl
    befehl = secure_defense.build("block_ip", host="192.168.1.5", address="192.168.1.9",
                                  subnet=NETZ, router="192.168.1.1")["command"]
    assert ("ufw insert 1 deny from 192.168.1.9 2>/dev/null || aquaticy_priv ufw deny from "
            "192.168.1.9") in befehl


# -- virtual machine: Ruhe-Timer ------------------------------------------------------------


def test_the_idle_timer_does_not_delete_a_box_while_a_command_runs(monkeypatch) -> None:
    """Die Installations-Box (Blender, gut 350 MB) wurde nach 20 Minuten mitten im Download
    geloescht: Der Ruhe-Timer lief auch, waehrend der Befehl noch arbeitete."""
    import threading

    from aquaticy import sandbox

    box = sandbox.Sandbox(headless=True)
    box.runtime = sandbox.Runtime(binary="/usr/bin/docker", kind="docker", label="Docker")
    box._name = "aquaticy-test-box"
    monkeypatch.setattr(box, "ensure", lambda: box._name)
    geloescht: list[str] = []
    monkeypatch.setattr(box, "_destroy_locked", lambda grund: geloescht.append(grund))
    laeuft, weiter = threading.Event(), threading.Event()

    def langsam(*a, **k):
        laeuft.set()
        weiter.wait(5)
        return subprocess.CompletedProcess(a, 0, "{}", "")

    monkeypatch.setattr(sandbox, "_runs", langsam)
    faden = threading.Thread(target=box.addon_helper, args=("install", "blender", "/x"))
    faden.start()
    try:
        assert laeuft.wait(5)
        box._idle_out()  # 20 Minuten sind um -- der Download laeuft noch
        assert geloescht == []
    finally:
        weiter.set()
        faden.join(5)
        if box._timer is not None:
            box._timer.cancel()
    # 19.2.4: Der Timer prueft auch die Uhr (letzte Nutzung). 20 Minuten Ruhe nachstellen.
    box.last_used -= box.idle_seconds
    box._idle_out()
    assert geloescht  # danach raeumt der Timer wie gewohnt auf


# -- Eigene Dienste: keine fremden Fragen ans eigene Lager, Haus oder an den Kalender --------


@pytest.mark.parametrize("frage", [
    "Wie war das Leben im Lager Buchenwald?",
    "my storage on my iPhone is full",
    "Mach mir eine Liste der besten Fernseher",
    "Welche Fernseher kann ich kaufen?",
    "Gibt es Termine am Samstag beim Bürgeramt?",
])
def test_normal_questions_do_not_go_to_own_services(frage: str) -> None:
    from aquaticy.ownservices import own_sources

    assert own_sources(frage) == ()


@pytest.mark.parametrize(("frage", "quelle"), [
    ("Was liegt in meinem Lager?", "storage"),
    ("Wie viele Schrauben habe ich im Lager?", "storage"),
    ("Mach den Fernseher aus", "home"),
    ("Liste meine Lampen auf", "home"),
    ("Gibt es Termine morgen bei mir?", "calendar"),
    ("Gibt es heute Termine?", "calendar"),
])
def test_own_questions_still_go_to_own_services(frage: str, quelle: str) -> None:
    from aquaticy.ownservices import own_sources

    assert own_sources(frage) == (quelle,)

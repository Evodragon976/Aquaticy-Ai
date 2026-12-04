"""19.0.1: Weitere Funde der zweiten Suchrunde.

Jeder Test scheitert auf dem Stand 19.0.0.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from aquaticy import github_repo, keyvault, linked, plugins

ROOT = Path(__file__).resolve().parents[1]
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


def test_more_hints_have_no_please() -> None:
    """AGENTS.md (Einfache Sprache): ohne „bitte“ in Hinweisen und Knöpfen."""
    quelle = (ROOT / "aquaticy" / "keyvault.py").read_text(encoding="utf-8")
    assert "Bitte einen Schlüssel einfügen." not in quelle
    assert "Füg einen Schlüssel ein." in quelle
    fehler = linked._rejected("Mistral") if hasattr(linked, "_rejected") else None
    quelle = (ROOT / "aquaticy" / "linked.py").read_text(encoding="utf-8")
    assert "bitte prüfen" not in quelle and (fehler is None or "bitte" not in str(fehler))
    sichtbar = re.sub(r"const EN = \{.*?\n\};", "", SEITE, flags=re.S)
    assert not re.search(r"\b[Bb]itte\b", sichtbar)
    assert not re.search(r'"[^"\n]*\b[Bb]itte\b[^"\n]*":', SEITE)
    assert keyvault is not None


def test_the_github_plugin_does_not_claim_read_only() -> None:
    hinweis = plugins.TOOL_HINTS["github"]
    assert "nur lesend" not in hinweis and "github_write" in hinweis


@pytest.mark.parametrize("adresse", ["https://[github.com/o/r", "https://github.com]/o/r"])
def test_a_broken_github_address_gets_a_clear_message(adresse: str) -> None:
    with pytest.raises(github_repo.GitHubError, match="HTTPS-Adresse"):
        github_repo.target(adresse)


# -- Zweite Runde: Secure Pro, virtual machine, eigene Dienste --------------------------------


class _SshBox:
    name, lan, netz_offen, alive = "aquaticy-werkstatt-ssh", True, True, True

    def __init__(self) -> None:
        self.befehle: list[str] = []

    def ensure(self) -> str:
        return self.name

    def run(self, command: str, timeout: int) -> Any:
        from aquaticy import sandbox

        self.befehle.append(command)
        return sandbox.RunResult(0, "", "", 0.1)


def test_ssh_has_its_own_box_away_from_vm_run(settings, monkeypatch) -> None:
    """Der SSH-Schluessel lag in der Box von vm_run -- Code dort kam ohne Ja an die Geraete."""
    from aquaticy import sandbox, vm_ssh
    from aquaticy.tools import Toolbox

    settings.vm_lan = settings.lan_enabled = True
    assert sandbox.ssh_box(settings) is not sandbox.shared(settings)
    ssh, gemeinsam = _SshBox(), _SshBox()
    monkeypatch.setattr(sandbox, "ssh_box", lambda *a, **k: ssh)
    kasten = Toolbox(settings)
    kasten._sandbox_box = gemeinsam
    kasten.ssh_allowed = lambda: True
    try:
        kasten.lan_ssh(action="inspect", host="192.168.1.2", port=22)
    finally:
        kasten._sandbox_box = None
        kasten.close()
        sandbox.forget_shared(settings)
    assert ssh.befehle and not gemeinsam.befehle
    befehl = vm_ssh.vm_command({"action": "key", "key_file": vm_ssh.KEY_FILE})
    assert "python3 -I -c" in befehl


def test_a_slow_clamav_does_not_throw_away_the_network_check(tmp_path, monkeypatch) -> None:
    import subprocess

    from aquaticy import secure_pro
    from tests.test_v1401_sol import prepare_folder

    prepare_folder(tmp_path, monkeypatch)

    def langsam(*a: Any, **k: Any) -> Any:
        raise subprocess.TimeoutExpired("clamscan", 120)

    monkeypatch.setattr(secure_pro.subprocess, "run", langsam)
    waechter = secure_pro.Watcher(tmp_path, lambda text: True)
    waechter.tick()
    assert any("ClamAV" in t and "zu lange" in t for t in waechter.last_findings)
    assert waechter.known, "die Netzpruefung zaehlt trotzdem"


def test_browsing_is_no_worm(monkeypatch) -> None:
    from aquaticy import secure_packets

    surfen = [{"t": "tcp", "src": "192.168.1.10", "dst": f"93.184.216.{n}", "dport": 443,
               "sport": 50000 + n, "syn": True} for n in range(14)]
    assert not [e for e in secure_packets.analyze(surfen, "192.168.1.0/24")
                if e["kind"] == "port_scan"]
    wurm = [dict(r, dst=f"192.168.1.{100 + n}") for n, r in enumerate(surfen)]
    assert [e for e in secure_packets.analyze(wurm, "192.168.1.0/24")
            if e["kind"] == "port_scan"]


@pytest.mark.parametrize("text", ["Melde jeden Malware-Verdacht bei 192.168.1.20.",
                                  "Melde dich, wenn dieses Gerät offline geht: 192.168.1.20."])
def test_an_address_at_the_end_of_a_sentence_counts(text: str) -> None:
    from aquaticy import secure_tasks

    assert secure_tasks.parse(text)["host"] == "192.168.1.20"


def test_binary_output_of_the_vm_does_not_crash() -> None:
    import sys

    from aquaticy import sandbox

    schreiben = "import sys; sys.stdout.buffer.write(b'Bild \\xff\\xfe' + 'ä'.encode()[:1])"
    lauf = sandbox._runs(sys.executable, "-c", schreiben)
    assert lauf.returncode == 0 and lauf.stdout.startswith("Bild ")


def test_vm_messages_use_real_umlauts() -> None:
    import ast

    quelle = (ROOT / "aquaticy" / "sandbox.py").read_text(encoding="utf-8")
    texte = [c.value for k in ast.walk(ast.parse(quelle)) if isinstance(k, ast.Call)
             and getattr(k.func, "id", "") == "SandboxUnavailable"
             for c in ast.walk(k) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
    alt = re.compile(r"\b(laeuft|liess|fuer|fuers|Datentraeger|Ungueltiger|unvollstaendig|"
                     r"gross|wuerde|zusaetzlich|fuehre|Geraet|erklaert)\b")
    assert texte and not [t for t in texte if alt.search(t)]


def test_agent_task_texts_use_real_umlauts() -> None:
    from aquaticy import subagents

    text = " ".join(subagents.SOURCES)
    assert "Das Örtliche" in text and not re.search(r"Oertlich|Aushaenge|blaettern|\bueber", text)


def test_an_attachment_does_not_decide_where_aquaticy_looks(settings, monkeypatch) -> None:
    """Ein langer Anhang liess "Welche Termine habe ich morgen?" als normale Frage ins Web."""
    from aquaticy.agent import Agent
    from aquaticy.injection import wrap_attachment
    from tests.test_agent import ScriptedLLM, _message

    monkeypatch.setattr("litellm.completion", ScriptedLLM(*[_message(content="ok")] * 6))
    agent = Agent(settings, cache=None)
    try:
        anhang = wrap_attachment("Protokoll der Sitzung. " * 30)
        agent.ask(f"{anhang}\n\nWelche Termine habe ich morgen?", stream=False)
        assert agent._eigene == ("calendar",)
        brief = wrap_attachment("Hallo Tom, hast du meine Mail bekommen? Viele Grüße")
        agent.ask(f"{brief}\n\nFasse den Brief zusammen.", stream=False)
        assert agent._eigene == ()
    finally:
        agent.close()

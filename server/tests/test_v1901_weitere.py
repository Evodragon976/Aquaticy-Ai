"""19.0.1: Weitere Funde der zweiten Suchrunde.

Jeder Test scheitert auf dem Stand 19.0.0.
"""

from __future__ import annotations

import re
from pathlib import Path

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


# -- Zweite Runde: eigene Dienste und Agenten-Texte -------------------------------------------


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

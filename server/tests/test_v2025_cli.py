"""20.2.5: Das Terminal -- Namen mit Klammern, Strg+C, Schreibfehler, Zahlen ohne Grenze."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from aquaticy import cli, legal
from aquaticy import export as export_mod
from aquaticy.auth import AuthStore, pro_code_for
from aquaticy.cache import Cache
from aquaticy.config import Settings

LAUF = CliRunner()


class Ergebnis:
    def __init__(self, error: str = "") -> None:
        self.answer, self.error = ("" if error else "ok"), error
        self.products = self.visuals = self.sources = self.searches = []
        self.skipped: dict[str, int] = {}


class StellAgent:
    """Ein Agent ohne Modell: „abbruch“ bricht mitten in einem Werkzeugaufruf ab."""

    letzter: StellAgent
    fehler = ""

    def __init__(self, settings: Settings, **_: Any) -> None:
        self.settings = settings
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": "s"}]
        self.gefragt: list[str] = []
        StellAgent.letzter = self

    def __getattr__(self, name: str) -> Any:
        if name.startswith("set_") or name in ("close", "clear", "_refresh_system"):
            return lambda *_: None
        raise AttributeError(name)

    def describe_image(self, bild: Path) -> str:
        if "gesperrt" in bild.name:
            raise PermissionError(13, "Permission denied")
        return "abbruch" if "abbruch" in bild.name else "Ein Bild"

    def ask(self, frage: str, **_: Any) -> Ergebnis:
        self.gefragt.append(frage)
        self.messages.append({"role": "user", "content": frage})
        if "abbruch" in frage:
            self.messages.append({"role": "assistant", "tool_calls": [{"id": "1"}]})
            raise KeyboardInterrupt
        self.messages.append({"role": "assistant", "content": "ok"})
        return Ergebnis(self.fehler)


@pytest.fixture
def terminal(settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    from aquaticy import agent

    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(agent, "Agent", StellAgent)
    monkeypatch.setattr(cli, "_warn_if_unconfigured", lambda _: None)
    monkeypatch.setattr(StellAgent, "fehler", "")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COLUMNS", "200")
    return settings


def konto(settings: Settings, name: str) -> AuthStore:
    store = AuthStore(settings.data_dir, pro_code_for(settings.data_dir))
    store.register(f"{len(name)}@example.org", "Sehr-Langes-Passwort-7", "normal", username=name,
                   terms_accepted=True, terms_version=legal.LEGAL_VERSION, trusted=True)
    return store


def test_a_name_with_brackets_does_not_hide_the_accounts(terminal: Settings) -> None:
    """Ein Konto namens „[/x]“ liess `aquaticy list` abstuerzen: Der Betreiber sah keins mehr."""
    konto(terminal, "[/x]")
    for befehl in (["list"], ["ban", "[/x]"], ["aiguard", "--konto", "[/x]"], ["unban", "[/x]"]):
        lauf = LAUF.invoke(cli.app, befehl)
        assert lauf.exit_code == 0 and "[/x]" in lauf.output, befehl
    lauf = LAUF.invoke(cli.app, ["ban", "[/niemand]"])
    assert lauf.exit_code == 1 and "„[/niemand]“" in lauf.output


def test_uploads_show_the_whole_file_name(terminal: Settings) -> None:
    """Aus „Foto [kopie].png“ wurde in der Liste „Foto .png“."""
    ordner = terminal.data_dir / "uploads"
    ordner.mkdir(parents=True)
    (ordner / "17-Foto [kopie].png").write_bytes(b"x")
    lauf = LAUF.invoke(cli.app, ["chat"], input="/uploads\n/quit\n")
    assert "Foto [kopie].png" in lauf.output


def test_a_stopped_answer_does_not_end_the_chat(terminal: Settings, tmp_path: Path) -> None:
    """Strg+C bei /image beendete den ganzen Chat samt Verlauf."""
    (tmp_path / "abbruch.png").write_bytes(b"x")
    lauf = LAUF.invoke(cli.app, ["chat"], input="/image abbruch.png\nund jetzt?\n/quit\n")
    assert lauf.exit_code == 0 and "Abgebrochen." in lauf.output
    assert StellAgent.letzter.gefragt[-1] == "und jetzt?"
    assert [m["role"] for m in StellAgent.letzter.messages] == ["system", "user", "assistant"]


def test_a_stopped_plugin_leaves_nothing_half_done(terminal: Settings,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """Der halbe Werkzeugaufruf blieb im Verlauf: Der Anbieter lehnte danach jede Frage ab."""
    monkeypatch.setattr(cli, "_plugin_options",
                        lambda zeile, _: ({"structured": False} if zeile.startswith("/wet")
                                          else None))
    lauf = LAUF.invoke(cli.app, ["chat"], input="/wetter abbruch\nund jetzt?\n/quit\n")
    assert lauf.exit_code == 0 and "Abgebrochen." in lauf.output
    assert not any("tool_calls" in m for m in StellAgent.letzter.messages)


def test_an_unreadable_picture_does_not_end_the_chat(terminal: Settings, tmp_path: Path) -> None:
    (tmp_path / "gesperrt.png").write_bytes(b"x")
    lauf = LAUF.invoke(cli.app, ["chat"], input="/image gesperrt.png\nund jetzt?\n/quit\n")
    assert lauf.exit_code == 0, lauf.exception
    assert "gesperrt.png lässt sich nicht lesen." in lauf.output
    assert StellAgent.letzter.gefragt == ["und jetzt?"]


def test_export_without_write_access_says_so(terminal: Settings,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    """Ein Ordner ohne Schreibrecht: Absturz mit Traceback, der Chat war weg."""
    def zu(*_: Any, **__: Any) -> Path:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(export_mod, "export", zu)
    lauf = LAUF.invoke(cli.app, ["chat"], input="eine Frage\n/export html\nund jetzt?\n/quit\n")
    assert lauf.exit_code == 0, lauf.exception
    assert "darfst du nicht schreiben" in lauf.output and "Permission" not in lauf.output
    assert StellAgent.letzter.gefragt == ["eine Frage", "und jetzt?"]
    Cache(terminal.db_path, terminal.cache_ttl_hours).add_history("s", "Frage", "Antwort")
    lauf = LAUF.invoke(cli.app, ["export", "html"])
    assert lauf.exit_code == 1 and "darfst du nicht schreiben" in lauf.output


def test_a_failed_question_is_a_failed_command(terminal: Settings,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """`aquaticy "Frage"` endete bei einem Fehler mit 0: Ein Skript hielt ihn fuer die Antwort."""
    assert LAUF.invoke(cli.app, ["chat", "Wie warm ist es?"]).exit_code == 0
    monkeypatch.setattr(StellAgent, "fehler", "Der Schlüssel ist ungültig.")
    lauf = LAUF.invoke(cli.app, ["chat", "Wie warm ist es?"])
    assert lauf.exit_code == 1 and "Der Schlüssel ist ungültig." in lauf.output


@pytest.mark.parametrize("befehl", [
    ["ban", "Anna", "--tage", "-3"], ["web", "--no-open", "--port", "70000"],
    ["stop", "--port", "-1"], ["search", "x", "--count", "-4"], ["history", "--limit", "-1"],
    ["export", "md", "--limit", "0"], ["chat", "x", "--max-calls", "-5"]])
def test_numbers_have_limits(terminal: Settings, befehl: list[str]) -> None:
    """„--tage -3“ sperrte fuer immer, „--port 70000“ endete mit einem Traceback."""
    from aquaticy.aiguard import guard_for

    konto(terminal, "Anna")
    lauf = LAUF.invoke(cli.app, befehl)
    assert lauf.exit_code == 2 and "Invalid value" in lauf.output, lauf.exception
    assert guard_for(terminal.data_dir).bans() == []

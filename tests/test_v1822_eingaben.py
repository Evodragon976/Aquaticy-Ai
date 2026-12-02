"""18.2.2: Eingaben, die vorher mit einer Ablaufverfolgung statt einer Meldung endeten."""

from __future__ import annotations

from pathlib import Path

import pytest

from aquaticy.cache import Cache


def test_a_huge_note_number_is_simply_not_found(tmp_path: Path) -> None:
    """Vorher: OverflowError (Python int too large to convert to SQLite INTEGER)."""
    cache = Cache(tmp_path / "c.sqlite3", 24)
    assert cache.delete_note(10**21) is False
    assert cache.delete_note(2**63) is False
    assert cache.delete_note(-1) is False


def test_the_cli_says_the_note_does_not_exist(tmp_path: Path, monkeypatch) -> None:
    from typer.testing import CliRunner

    from aquaticy import cli

    monkeypatch.setenv("AQUATICY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AQUATICY_AUTO_UPDATE", "0")
    ergebnis = CliRunner().invoke(cli.app, ["notes", "--delete", "999999999999999999999"])
    assert ergebnis.exception is None or isinstance(ergebnis.exception, SystemExit), \
        repr(ergebnis.exception)
    assert "Keine Notiz mit Nummer" in ergebnis.output


@pytest.mark.parametrize("nummer", ["²", "①", "99999999999999999999999"])
def test_slash_notes_delete_with_odd_digits(nummer: str, settings, monkeypatch) -> None:
    """"²".isdigit() ist wahr, int("²") wirft ValueError -- vorher brach /notes ab."""
    from aquaticy import web

    sitzung = web.ChatSession()
    sitzung._settings = settings
    antwort = sitzung._notes(f"delete {nummer}")
    assert "Notiz" in antwort


@pytest.mark.parametrize("eingabe", ["²", "①"])
def test_cli_number_prompts_do_not_crash_on_odd_digits(eingabe: str) -> None:
    quelle = (Path(__file__).resolve().parent.parent / "aquaticy" / "cli.py").read_text(
        encoding="utf-8")
    assert eingabe.isdigit()
    # Jede Abfrage einer Zahl im Terminal prueft zuerst auf ASCII-Ziffern.
    for zeile in quelle.splitlines():
        if ".isdigit()" in zeile and "int(" in zeile:
            assert ".isascii()" in zeile, zeile

"""18.0.1: Teile ohne Funktion sind weg -- nirgends aufgerufen, nirgends gelesen."""

from __future__ import annotations

import importlib

import pytest

WEG = [
    ("aquaticy.agent", "TRIAGE_PROMPT"), ("aquaticy.agent", "standard_chat_reply"),
    ("aquaticy.auth", "GAST_PAUSE_SEKUNDEN"), ("aquaticy.github_write", "MAX_TEXT"),
    ("aquaticy.web", "job_abuse"), ("aquaticy.web", "TEXT_TYPES"),
    ("aquaticy.tools", "looks_like_product_page"), ("aquaticy.queries", "quoted_phrase"),
    ("aquaticy.sandbox", "addon_volumes"), ("aquaticy.local_model", "as_json"),
    ("aquaticy.standard", "WETTERCODES_EN"), ("aquaticy.standard", "TRINKGELD"),
]


@pytest.mark.parametrize(("modul", "name"), WEG)
def test_leftovers_are_gone(modul: str, name: str) -> None:
    assert not hasattr(importlib.import_module(modul), name)


def test_guest_session_pause_is_gone() -> None:
    """18.0.0 entfernte den Gastzugang aus Aquaticy-Ai; die Pause der Gastsitzung blieb liegen."""
    from aquaticy.auth import AuthStore

    assert not hasattr(AuthStore, "guest_session_pause")


def test_no_setting_without_effect() -> None:
    from aquaticy.config import Settings

    assert "triage_timeout" not in Settings.__dataclass_fields__

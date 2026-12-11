"""18.0.1: Teile ohne Funktion sind weg -- nirgends aufgerufen, nirgends gelesen."""

from __future__ import annotations

import importlib

import pytest

WEG = [
    ("aquaticy.web", "INPUT_KEYS"), ("aquaticy.web", "MAX_INPUT_CHARS"),
    ("aquaticy.secure_chat", "DEFENSE"), ("aquaticy.secure_chat", "DEFENSE_SCHEMAS"),
    ("aquaticy.agent", "TRIAGE_PROMPT"), ("aquaticy.agent", "standard_chat_reply"),
    ("aquaticy.agent", "FALLBACK_VISUAL_TRIES"), ("aquaticy.cli", "VM_INSTALL_NEIN"),
    ("aquaticy.plugins", "is_review_prompt"), ("aquaticy.local_model", "as_json"),
    ("aquaticy.standard", "WETTERCODES_EN"), ("aquaticy.standard", "TRINKGELD"),
]


@pytest.mark.parametrize(("modul", "name"), WEG)
def test_leftovers_are_gone(modul: str, name: str) -> None:
    assert not hasattr(importlib.import_module(modul), name)


def test_the_handler_has_no_unused_flag() -> None:
    from aquaticy import web

    assert not any("public_entry" in vars(k) for k in vars(web).values() if isinstance(k, type))

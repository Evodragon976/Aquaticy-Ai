"""20.2.5: Die Skripte neben dem Paket -- Container starten und in der virtual machine tippen."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

WURZEL = Path(__file__).resolve().parent.parent
BASH = shutil.which("bash")

#: Ein nachgebautes Docker: "setup" schreibt wie das echte in die Datei, die schon da ist.
DOCKER = """#!/bin/sh
case "$*" in
  *" setup "*)
    [ -n "$ABBRUCH" ] && exit 1
    touch exports/.env
    grep -v '^AQUATICY_MODEL=' exports/.env > exports/neu || true
    echo 'AQUATICY_MODEL=neu' >> exports/neu
    mv exports/neu exports/.env ;;
esac
"""


def skript(tmp_path: Path, name: str, *args: str, **umgebung: str) -> Any:
    (tmp_path / "bin").mkdir(exist_ok=True)
    docker = tmp_path / "bin" / "docker"
    docker.write_text(DOCKER, encoding="utf-8")
    docker.chmod(0o755)
    ziel = tmp_path / name
    shutil.copy(WURZEL / name, ziel)
    return subprocess.run(
        [str(BASH), str(ziel), *args], capture_output=True, text=True, timeout=30, check=False,
        env={**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}", **umgebung})


@pytest.mark.skipif(BASH is None, reason="keine bash")
def test_an_unknown_option_lists_the_commands(tmp_path: Path) -> None:
    """Vorher: sechs leere Zeilen."""
    fertig = skript(tmp_path, "aquaticy-sandbox", "--hilfe")
    assert fertig.returncode == 2
    for option in ("--build", "--stop", "--logs", "--check"):
        assert option in fertig.stderr


@pytest.mark.skipif(BASH is None, reason="keine bash")
def test_a_second_setup_keeps_the_other_settings(tmp_path: Path) -> None:
    alt = "BRAVE_API_KEY=geheim\nAQUATICY_MODEL=alt\nAQUATICY_LOCATION=Köln\n"
    (tmp_path / ".env").write_text(alt, encoding="utf-8")
    assert skript(tmp_path, "aquaticy-box", "--setup").returncode == 0
    neu = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "BRAVE_API_KEY=geheim" in neu and "AQUATICY_LOCATION=Köln" in neu
    assert "AQUATICY_MODEL=neu" in neu and "AQUATICY_MODEL=alt" not in neu
    assert not (tmp_path / "exports" / ".env").exists(), "die Kopie mit den Schlüsseln bleibt nicht"


@pytest.mark.skipif(BASH is None, reason="keine bash")
def test_an_aborted_setup_changes_nothing_and_leaves_no_copy(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("BRAVE_API_KEY=geheim\n", encoding="utf-8")
    assert skript(tmp_path, "aquaticy-box", "--setup", ABBRUCH="1").returncode != 0
    assert (tmp_path / ".env").read_text(encoding="utf-8") == "BRAVE_API_KEY=geheim\n"
    assert not (tmp_path / "exports" / ".env").exists()


class Tastatur:
    """Ein nachgebautes xmodmap und xdotool: wenige freie Tasten, und was je Taste liegt."""

    def __init__(self, tasten: int) -> None:
        self.belegt: dict[int, int] = {}
        self.nummern = list(range(200, 200 + tasten))
        self.getippt: list[str] = []
        self.falsch: list[str] = []

    def rufe(self, *args: str, eingabe: bytes | None = None, zeit: float = 30) -> Any:
        ausgabe = ""
        if args[:2] == ("xmodmap", "-pke"):
            ausgabe = "keycode  38 = a A\n" + "".join(
                f"keycode {n} = {'U%04X' % (self.belegt[n] & 0xFFFF) if n in self.belegt else ''}\n"
                for n in self.nummern)
        elif args[:2] == ("xmodmap", "-pk"):
            ausgabe = "There are 7 KeySyms per KeyCode; KeyCodes range from 8 to 255.\n" + "".join(
                f"    {n}    \t" + (f"0x{self.belegt[n]:04x} (x)\t0x{self.belegt[n]:04x} (x)\t"
                                    if n in self.belegt else "") + "\n" for n in self.nummern)
        elif args[0] == "xmodmap":
            for nummer, wert in re.findall(r"keycode (\d+) = 0x([0-9a-f]+)", " ".join(args)):
                self.belegt[int(nummer)] = int(wert, 16)
        elif args[:2] == ("xdotool", "type"):
            text = (eingabe or b"").decode()
            self.getippt.append(text)
            da = set(self.belegt.values())
            self.falsch += [z for z in text if ord(z) > 0x7E
                            and (ord(z) if ord(z) < 0x100 else 0x1000000 + ord(z)) not in da]
        return SimpleNamespace(returncode=0, stdout=ausgabe.encode(), stderr=b"")


@pytest.fixture
def helfer(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    lader = importlib.machinery.SourceFileLoader(
        "aquaticy_desktop_tippen", str(WURZEL / "docker" / "desktop" / "aquaticy-desktop"))
    bauplan = importlib.util.spec_from_loader(lader.name, lader)
    assert bauplan is not None
    modul = importlib.util.module_from_spec(bauplan)
    lader.exec_module(modul)
    monkeypatch.setattr(modul.time, "sleep", lambda _: None)
    return modul


def tippe(modul: ModuleType, tastatur: Tastatur, text: str,
          monkeypatch: pytest.MonkeyPatch) -> int:
    monkeypatch.setattr(modul, "rufe", tastatur.rufe)
    monkeypatch.setattr(modul.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(text.encode())))
    return int(modul.main(["type"]))


def test_special_characters_still_work_after_many_texts(
        helfer: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Vorher waren die freien Tasten nach dem dritten Text weg: "Ärger" kam als "ärger" an."""
    tastatur = Tastatur(8)
    texte = ["Grüße aus Köln für 5 €", "Ärger über Öl, Übermut", "Crème brûlée à la Zoé",
             "Łódź, Škoda", "Grüße aus Köln für 5 €"] * 4
    for text in texte:
        assert tippe(helfer, tastatur, text, monkeypatch) == 0
    assert tastatur.falsch == []
    assert "".join(tastatur.getippt) == "".join(texte)


def test_more_special_characters_than_keys_are_typed_in_parts(
        helfer: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    tastatur, text = Tastatur(5), "Быстрая коричневая лиса прыгает через ленивую собаку"
    assert tippe(helfer, tastatur, text, monkeypatch) == 0
    assert len(tastatur.getippt) > 1 and "".join(tastatur.getippt) == text
    assert tastatur.falsch == []
    assert helfer.stuecke("nur ASCII", 3) == ["nur ASCII"]

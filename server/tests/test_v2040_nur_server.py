"""20.4.0, Server und News: kein Drive auf dem Rechner des Servers, keine Verbindung fuer Gaeste."""

from __future__ import annotations

from pathlib import Path

import pytest

from aquaticy import drive, web
from aquaticy.config import DRIVE_KEY_NAME, DRIVE_LOKAL, Settings
from aquaticy.drive import DriveFehler
from tests.drive_nachbau import MARKE, DriveNachbau, einbauen, schluessel
from tests.test_v1700 import _gast, _gast_id, server  # noqa: F401


@pytest.mark.parametrize("wirt", ["http://localhost:8770", "http://127.0.0.1:9", "http://[::1]"])
def test_no_key_opens_the_computer_of_the_server(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wirt: str) -> None:
    """„localhost“ waere hier der Server: Jedes Konto koennte seine inneren Dienste abfragen."""
    assert DRIVE_LOKAL is False and Settings().drive_lokal is False
    monkeypatch.setattr(web, "AUTH", None)
    for plan in ("normal", "pro", "ultra"):
        profil = tmp_path / plan
        profil.mkdir()
        settings = web._profile_settings(profil, plan)
        with pytest.raises(DriveFehler, match="einzelnen Rechner"):
            drive.verbinden(settings, schluessel(wirt))
        settings.drive_key = schluessel(wirt)
        assert not drive.verbunden(settings), plan


def test_a_guest_can_not_connect_a_drive(server: int,  # noqa: F811
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    """Ein Gast ist nach dem Tab weg. Sein Schluessel laege sonst weiter auf dem Server."""
    dort = einbauen(monkeypatch, DriveNachbau())
    browser, _ = _gast(server)
    status, daten = browser("GET", "/api/drive")
    assert status == 200 and daten["gast"] is True and daten["verbunden"] is False
    for auftrag in ({"action": "link", "key": schluessel()}, {"action": "unlink"}):
        status, daten = browser("POST", "/api/drive", auftrag)
        assert status == 403 and daten["error"] == web.GAST_NUR_KONTO
    assert dort.anfragen == [] and web.AUTH is not None
    konto = web.AUTH.account(_gast_id())
    assert web.AUTH.vault(konto).secret(DRIVE_KEY_NAME) == ""


def test_accounts_do_not_share_a_drive(server: int,  # noqa: F811
                                       monkeypatch: pytest.MonkeyPatch) -> None:
    """Mit echten Konten: Was Ana verbindet, sieht Bo nicht. Der Schluessel liegt verschluesselt."""
    einbauen(monkeypatch, DriveNachbau())
    assert web.AUTH is not None
    konten = [web.AUTH.register(f"{name}@example.org", "ein-langes-Passwort-42", "normal",
                                username=name, terms_accepted=True, terms_version="t",
                                ip=f"203.0.113.{nr}") for nr, name in enumerate(("Ana", "Bo"), 20)]
    stand = [web._profile_settings(web.AUTH.profile_dir(k.id), "normal", k) for k in konten]
    drive.verbinden(stand[0], schluessel())
    neu = [web._profile_settings(web.AUTH.profile_dir(k.id), "normal", k) for k in konten]
    assert [drive.verbunden(s) for s in neu] == [True, False]
    assert MARKE.encode() not in web.AUTH.db_path.read_bytes()
    drive.trennen(neu[0])
    assert not drive.verbunden(web._profile_settings(
        web.AUTH.profile_dir(konten[0].id), "normal", konten[0]))

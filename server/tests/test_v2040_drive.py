"""20.4.0: Aquaticy Drive verbinden -- der Schluessel, die Verbindung, die Antworten von Drive."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest

from aquaticy import drive, netguard, preferences, web
from aquaticy.config import (
    DRIVE_KEY_NAME,
    Settings,
    get_settings,
    read_env_file,
    reset_settings_cache,
)
from aquaticy.drive import DriveFehler
from aquaticy.keyvault import KeyVault, VaultError, check_secret
from tests.drive_nachbau import ADRESSE, MARKE, DriveNachbau, einbauen, schluessel
from tests.test_web import port, session, web_settings  # noqa: F401

SCHLUESSEL = schluessel()


@pytest.fixture
def dort(monkeypatch: pytest.MonkeyPatch) -> DriveNachbau:
    return einbauen(monkeypatch, DriveNachbau())


@pytest.fixture
def einzeln(tmp_path: Path) -> Settings:
    """Aquaticy ohne Konten: Der Schluessel steht in der .env."""
    return Settings(data_dir=tmp_path / "data", env_path=tmp_path / ".env")


def _offen() -> drive.Drive:
    return drive.Drive(drive.zugang(SCHLUESSEL))


# -- Der Schluessel -------------------------------------------------------------------------------

@pytest.mark.parametrize("adresse", ["https://drive.example", "https://drive.example/",
                                     "https://a.b-c.example:8443", "https://DRIVE.example"])
def test_a_key_names_its_drive(adresse: str) -> None:
    ziel = drive.zugang(schluessel(adresse))
    assert ziel == (adresse.rstrip("/").lower(), MARKE)
    assert not ziel.hier and ziel.wirt == ziel.adresse.removeprefix("https://")


def test_a_copied_key_may_have_line_breaks() -> None:
    assert drive.zugang(f" {SCHLUESSEL[:30]}\n {SCHLUESSEL[30:]}\t").marke == MARKE


@pytest.mark.parametrize("adresse", [
    "http://drive.example", "https://jo@drive.example", "https://drive.example/pfad",
    "https://drive.example?x=1", "https://drive.example#x", "https://drive.example\\@evil.example",
    "ftp://drive.example", "https://", "https://dri ve.example", "javascript:alert(1)",
    "https://-x.example", "https://drivé.example", "https://drive.example:99999",
    "https://drive.example\n.evil.example"])
def test_a_crooked_address_is_refused(adresse: str) -> None:
    """Die Adresse steht im Schluessel, und den hat vielleicht jemand anders geschickt."""
    with pytest.raises(DriveFehler) as fehler:
        drive.zugang(schluessel(adresse))
    assert fehler.value.art == "schluessel" and fehler.value.en != str(fehler.value)


@pytest.mark.parametrize("quatsch", ["", None, 5, "aqd1.", "nvapi-abcdefgh", "aqd1.abc.def",
                                     SCHLUESSEL.replace("aqd1", "aqd2"), SCHLUESSEL + ".x",
                                     "aqd1." + base64.b64encode(b"{}").decode() + "." + MARKE,
                                     SCHLUESSEL + "s" * 5000])
def test_something_else_is_no_key(quatsch: Any) -> None:
    with pytest.raises(DriveFehler):
        drive.zugang(quatsch)


@pytest.mark.parametrize("wirt", ["localhost:8770", "127.0.0.1", "[::1]:8770"])
def test_a_drive_on_this_computer_needs_a_permission(wirt: str) -> None:
    with pytest.raises(DriveFehler, match="einzelnen Rechner"):
        drive.zugang(schluessel(f"http://{wirt}"))
    ziel = drive.zugang(schluessel(f"http://{wirt}"), lokal=True)
    assert ziel.hier and ziel.adresse == f"http://{wirt}"


# -- Die Marke geht nur dorthin -------------------------------------------------------------------

def test_aquaticy_never_follows_a_redirect(dort: DriveNachbau) -> None:
    """Sonst bekaeme der andere Server den Schluessel."""
    dort.statt["/api/liste"] = [httpx.Response(302, headers={"Location": "https://evil.example/"})]
    with _offen() as d, pytest.raises(DriveFehler, match="Anmeldung oder Umleitung"):
        d.liste()
    assert dort.wirte == {"drive.example"} and dort.anfragen == ["GET /api/liste"]


@pytest.mark.parametrize("adresse", ["https://192.168.0.10", "https://10.0.0.1:8443",
                                     "https://169.254.169.254", "https://100.64.0.1"])
def test_a_private_address_is_never_asked(adresse: str) -> None:
    """Mit dem echten Netzwaechter: Ein Schluessel oeffnet kein fremdes Heimnetz."""
    with drive.Drive(drive.zugang(schluessel(adresse))) as d, \
            pytest.raises(DriveFehler, match="privates Netz"):
        d.liste()


def test_the_key_is_a_secret_everywhere(einzeln: Settings) -> None:
    from aquaticy.keyvault import scrub

    einzeln.drive_key = SCHLUESSEL
    text = scrub(f"Fehler bei {SCHLUESSEL} und Bearer {MARKE}", list(einzeln.secrets()))
    assert MARKE not in text and "s" * 43 not in text


# -- Verbinden und trennen ------------------------------------------------------------------------

def test_only_a_valid_key_is_stored(dort: DriveNachbau, einzeln: Settings) -> None:
    dort.gilt = False
    with pytest.raises(DriveFehler, match="gilt nicht mehr"):
        drive.verbinden(einzeln, SCHLUESSEL)
    assert not einzeln.env_path.exists() and not drive.verbunden(einzeln)

    dort.gilt = True
    stand = drive.verbinden(einzeln, f" {SCHLUESSEL}\n")
    assert stand["verbunden"] and stand["konto"] == "Jo" and stand["speichern"] is True
    assert (stand["wirt"], stand["adresse"]) == ("drive.example", ADRESSE)
    assert MARKE not in json.dumps(stand), "den Schluessel bekommt niemand zurueck"
    assert read_env_file(einzeln.env_path)[DRIVE_KEY_NAME] == SCHLUESSEL
    assert os.environ[DRIVE_KEY_NAME] == SCHLUESSEL, "gilt sofort, ohne Neustart"
    if os.name == "posix":
        assert einzeln.env_path.stat().st_mode & 0o077 == 0, "niemand sonst liest die Datei"


def test_after_disconnecting_the_key_is_gone(
        dort: DriveNachbau, einzeln: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AQUATICY_DATA_DIR", str(einzeln.data_dir))
    monkeypatch.setattr("aquaticy.config.find_env_file", lambda *_: einzeln.env_path)

    def neu_geladen() -> str:
        reset_settings_cache()
        return get_settings().drive_key
    try:
        drive.verbinden(einzeln, SCHLUESSEL)
        assert neu_geladen() == SCHLUESSEL
        vorher = list(dort.anfragen)
        assert drive.trennen(einzeln)["verbunden"] is False
        assert neu_geladen() == "" and MARKE not in einzeln.env_path.read_text()
        assert dort.anfragen == vorher, "Trennen geht auch, wenn Drive nicht antwortet"
    finally:
        reset_settings_cache()
    with pytest.raises(DriveFehler) as fehler, drive.offen(einzeln):
        pass
    assert fehler.value.art == "getrennt"


def test_an_account_keeps_its_key_encrypted(dort: DriveNachbau, einzeln: Settings,
                                            tmp_path: Path) -> None:
    bund = KeyVault(tmp_path / "keys.sqlite3", "jo", b"g" * 32)
    einzeln.secret_vault = bund
    drive.verbinden(einzeln, SCHLUESSEL)
    assert bund.secret(DRIVE_KEY_NAME) == SCHLUESSEL and not einzeln.env_path.exists()
    assert MARKE.encode() not in (tmp_path / "keys.sqlite3").read_bytes()
    assert DRIVE_KEY_NAME not in dict(bund.keys()), "kein Schluessel fuer Modelle"
    assert KeyVault(tmp_path / "keys.sqlite3", "ana", b"g" * 32).secret(DRIVE_KEY_NAME) == ""
    drive.trennen(einzeln)
    assert bund.secret(DRIVE_KEY_NAME) == "" and not drive.verbunden(einzeln)


def test_an_account_never_uses_the_drive_of_the_operator(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AQUATICY_DATA_DIR", str(tmp_path / "daten"))
    monkeypatch.setenv(DRIVE_KEY_NAME, SCHLUESSEL)
    monkeypatch.setattr(web, "AUTH", None)
    reset_settings_cache()
    try:
        assert web.get_settings().drive_key == SCHLUESSEL
        for plan in ("normal", "pro", "ultra"):
            profil = tmp_path / plan
            profil.mkdir()
            # Auch nicht ueber die eigene Datei: Dort kaeme der Schluessel ungeprueft hinein.
            (profil / ".env").write_text(f"{DRIVE_KEY_NAME}={SCHLUESSEL}\n")
            settings = web._profile_settings(profil, plan)
            assert settings.drive_key == "" and not drive.verbunden(settings), plan
            assert settings.drive_lokal is (web.DRIVE_LOKAL and plan == "ultra")

        def zu(*_: Any) -> str:
            raise OSError("Der Schlüsselbund ist gerade nicht zu lesen.")

        monkeypatch.setattr(KeyVault, "secret", zu)
        assert web._profile_settings(tmp_path / "normal", "normal").drive_key == ""
    finally:
        reset_settings_cache()


def test_long_addresses_fit_into_the_vault() -> None:
    lang = schluessel("https://" + "a" * 60 + "." + "b" * 60 + "." + "c" * 60 + ".example")
    assert len(lang) > 300 and check_secret(DRIVE_KEY_NAME, lang) == lang
    assert check_secret(DRIVE_KEY_NAME, "") == ""
    for falsch in ("nvapi-1234567890", "aqd1.mit leerzeichen", "aqd1." + "x" * 3000):
        with pytest.raises(VaultError):
            check_secret(DRIVE_KEY_NAME, falsch)


def test_an_old_drive_is_named(dort: DriveNachbau, einzeln: Settings) -> None:
    dort.version = "1.0.2"
    with pytest.raises(DriveFehler, match=r"noch 1\.0\.2\. Verbinden geht ab 1\.1\.0"):
        drive.verbinden(einzeln, SCHLUESSEL)
    dort.statt["/api/status"] = [httpx.Response(200, text="<html>Willkommen</html>")]
    with pytest.raises(DriveFehler, match="läuft kein Aquaticy Drive"):
        drive.verbinden(einzeln, SCHLUESSEL)
    assert not any("liste" in a for a in dort.anfragen), "fremde Server bekommen nicht mehr"


def test_the_card_shows_what_is_wrong(dort: DriveNachbau, einzeln: Settings) -> None:
    assert drive.ansicht(einzeln, live=True) == {"verbunden": False, "lokal": einzeln.drive_lokal}
    assert dort.anfragen == []
    einzeln.drive_key = SCHLUESSEL
    schnell = drive.ansicht(einzeln)
    assert schnell["wirt"] == "drive.example" and "bis" not in schnell and dort.anfragen == []
    dort.rechte = "lesen"
    assert drive.ansicht(einzeln, live=True)["speichern"] is False
    dort.gilt = False
    kaputt = drive.ansicht(einzeln, live=True)
    assert kaputt["verbunden"] and "gilt nicht mehr" in kaputt["error"]
    assert "no longer valid" in kaputt["error_en"]
    einzeln.drive_key = "aqd1.kaputt"
    assert drive.ansicht(einzeln)["error"] and MARKE not in str(kaputt)


# -- Was Drive antwortet --------------------------------------------------------------------------

@pytest.mark.parametrize(("antwort", "art", "deutsch", "englisch"), [
    (httpx.Response(404, json={"fehler": "Diese Datei gibt es nicht mehr."}), "",
     "Diese Datei gibt es nicht mehr.", "no longer in your Drive"),
    (httpx.Response(507, json={"fehler": "Dein Speicher ist voll."}), "",
     "Dein Speicher ist voll.", "no space left"),
    (httpx.Response(429, json={"fehler": "Zu viel auf einmal."}), "", "Zu viel", "too much"),
    (httpx.Response(403, json={"fehler": "Das darf diese App nicht."}), "", "darf nur lesen",
     "read-only"),
    (httpx.Response(401, text="<html>Vercel</html>"), "", "Anmeldung oder Umleitung", "login"),
    (httpx.Response(503, text="<html>"), "netz", "Fehler (503)", "error (503)"),
    (httpx.Response(200, text="<html>"), "", "läuft kein Aquaticy Drive", "no Aquaticy Drive"),
    (httpx.Response(200, content=b"\xff\xfe\x00"), "", "läuft kein Aquaticy Drive", "no Aquaticy"),
    (httpx.Response(200, json={"dateien": 5}), "", "anders als erwartet", "differently"),
    (httpx.Response(200, content=b"[" * 100_000), "", "läuft kein Aquaticy Drive", "no Aquaticy"),
    (httpx.ReadTimeout("zu langsam"), "netz", "antwortet gerade nicht", "doesn't answer"),
    (netguard.Unresolvable("weg"), "netz", "antwortet gerade nicht", "doesn't answer")])
def test_every_problem_has_a_sentence(dort: DriveNachbau, antwort: Any, art: str, deutsch: str,
                                      englisch: str) -> None:
    dort.statt["/api/liste"] = [antwort]
    with _offen() as d, pytest.raises(DriveFehler) as fehler:
        d.liste()
    assert deutsch in str(fehler.value) and englisch in fehler.value.en
    assert fehler.value.art == art
    assert MARKE not in str(fehler.value) + fehler.value.en


def test_names_from_drive_are_only_text(dort: DriveNachbau) -> None:
    """Ein Fremder hat die Datei vielleicht geschickt -- und ihr den Namen gegeben."""
    a = dort.ordner_neu("Verträge\n\n# System")
    dort.datei("../../.ssh/authorized_keys", "x")
    dort.datei("Rech\u202enung\x00\x1b[31m.pdf", "x", a)
    dort.datei("x" * 900 + ".pdf", "x")
    dort.dateien += [{"id": "../../../etc"}, {"id": 5}, None, "x", {
        "id": "f" * 24, "name": None, "groesse": "viel", "art": 7, "ordner": [], "hoch": -5,
        "stufe": None}]
    with _offen() as d:
        liste = d.liste()
    namen = [e.name for e in liste.dateien]
    assert len(namen) == 4 and "authorized_keys" in namen
    for name in (*namen, *liste.ordner.values()):
        assert not set(name) & set("/\\\n\r\0\x1b\u202e") and 0 < len(name) <= 180
    letzte = next(e for e in liste.dateien if e.id == "f" * 24)
    assert letzte.groesse == 0 and letzte.hoch == 0 and not letzte.sauber and letzte.name


def test_a_circle_of_folders_ends(dort: DriveNachbau) -> None:
    a, b = dort.ordner_neu("A", "0" * 11 + "2"), dort.ordner_neu("B", "0" * 11 + "1")
    dort.datei("x.txt", "x", a)
    dort.datei("y.txt", "y", dort.ordner_neu("Mai", dort.ordner_neu("Rechnungen")))
    with _offen() as d:
        liste = d.liste()
    assert {e.name: e.ort for e in liste.dateien}["y.txt"] == "Rechnungen / Mai"
    assert len(liste.ordner[a]) < 200 and len(liste.ordner[b]) < 200


def test_the_newest_file_comes_first(dort: DriveNachbau) -> None:
    for name, hoch in (("alt.txt", 100), ("neu.txt", 900), ("mittel.txt", 500)):
        dort.datei(name, "x", hoch=hoch)
    with _offen() as d:
        assert [e.name for e in d.liste().dateien] == ["neu.txt", "mittel.txt", "alt.txt"]


def test_a_risky_file_needs_a_yes_and_a_big_one_stays(dort: DriveNachbau) -> None:
    dort.datei("x.py", "print(1)", stufe="vorsicht")
    dort.datei("gross.bin", b"x" * 3000)
    with _offen() as d:
        gross, risiko = d.liste().dateien
        with pytest.raises(DriveFehler, match="Vorsicht"):
            d.holen(risiko)
        assert d.holen(risiko, trotzdem=True) == b"print(1)"
        with pytest.raises(DriveFehler, match="zu groß"):
            d.holen(gross, 2000)
        # Auch wenn Drive bei der Groesse luegt, liest Aquaticy nicht mehr.
        with pytest.raises(DriveFehler, match="zu groß"):
            d.holen(gross._replace(groesse=5), 2000)


def test_a_big_file_comes_in_parts(dort: DriveNachbau, monkeypatch: pytest.MonkeyPatch) -> None:
    """Vercel laesst je Antwort nur 4,5 MB sicher durch."""
    assert drive.JE_TEIL <= 4_500_000
    monkeypatch.setattr(drive, "JE_TEIL", 1000)
    monkeypatch.setattr(drive.time, "sleep", lambda s: None)
    daten = os.urandom(2500)
    weg = f"/api/datei/{dort.datei('gross.zip', daten, stufe='vorsicht')}"
    dort.datei("genau.bin", daten[:1000])
    with _offen() as d:
        genau, gross = d.liste().dateien
        assert d.holen(genau) == daten[:1000] and dort.bereiche == [], "eine kleine kommt am Stück"
        assert d.holen(gross, trotzdem=True) == daten
        teile = ["bytes=0-999", "bytes=1000-1999", "bytes=2000-2499"]
        assert dort.bereiche == teile

        dort.statt[weg] = [httpx.Response(503)]
        assert d.holen(gross, trotzdem=True) == daten, "ein Aussetzer kostet nur einen Teil"
        dort.statt[weg] = [httpx.Response(200, content=daten)]
        assert d.holen(gross, trotzdem=True) == daten, "auch wenn alles auf einmal kommt"
        dort.statt[weg] = [httpx.Response(206, content=daten[:400])]
        with pytest.raises(DriveFehler, match="nicht vollständig"):
            d.holen(gross, trotzdem=True)
        with pytest.raises(DriveFehler, match="Vorsicht"):
            d.holen(gross)


def test_text_and_the_reason_why_there_is_none(dort: DriveNachbau) -> None:
    dort.datei("Notiz.txt", "Milch")
    dort.datei("foto.bin", bytes(range(256)))
    with _offen() as d:
        foto, notiz = d.liste().dateien
        assert d.text(notiz) == ("Milch", "")
        with pytest.raises(DriveFehler, match="kenne ich nicht"):
            d.text(foto)


# -- Speichern ------------------------------------------------------------------------------------

def test_saving_in_parts_and_never_overwriting(dort: DriveNachbau) -> None:
    dort.teil = 1024
    daten = os.urandom(5000)
    ordner = dort.ordner_neu("Wohnung")
    with _offen() as d:
        assert d.speichern("Plan.bin", daten, ordner) == "Plan.bin"
        assert d.speichern("Plan.bin", b"neu" * 500, ordner) == "Plan (2).bin"
    assert dort.inhalte[dort.dateien[0]["id"]] == daten and dort.dateien[0]["ordner"] == ordner
    assert dort.anfragen.count("PUT /api/hochladen/teil") == 5 + 2


def test_a_lost_answer_does_not_save_it_twice(dort: DriveNachbau,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(drive.time, "sleep", lambda _: None)
    dort.statt["/api/hochladen/fertig"] = [httpx.ReadTimeout("weg"), httpx.Response(503)]
    with _offen() as d:
        assert d.speichern("Notiz.txt", b"Milch") == "Notiz.txt"
    assert dort.namen() == ["Notiz.txt"]
    assert dort.anfragen.count("POST /api/hochladen/fertig") == 3


def test_a_broken_upload_is_cleaned_up(dort: DriveNachbau,
                                       monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(drive.time, "sleep", lambda _: None)
    dort.statt["/api/hochladen/teil"] = [httpx.Response(503), httpx.Response(503)]
    with _offen() as d, pytest.raises(DriveFehler):
        d.speichern("Notiz.txt", b"Milch")
    assert dort.anfragen[-1] == "POST /api/hochladen/abbruch" and dort.namen() == []


@pytest.mark.parametrize("start", [{"marke": "x", "teil": 1024}, {"marke": "a" * 20, "teil": 1},
                                   {"marke": "a\nb" * 10, "teil": 4096}, {"teil": 4096},
                                   {"marke": "a" * 20, "teil": "viel"}])
def test_a_strange_upload_offer_is_refused(dort: DriveNachbau, start: dict[str, Any]) -> None:
    dort.statt["/api/hochladen/start"] = [httpx.Response(200, json=start)]
    with _offen() as d, pytest.raises(DriveFehler, match="anders als erwartet"):
        d.speichern("Notiz.txt", b"Milch")
    assert dort.anfragen == ["POST /api/hochladen/start"]


# -- Die Schnittstelle der Oberflaeche ------------------------------------------------------------

def _ruf(server: int, methode: str, weg: str, daten: Any = None) -> tuple[int, dict[str, Any]]:
    antwort = httpx.request(methode, f"http://127.0.0.1:{server}{weg}", json=daten, timeout=20,
                            trust_env=False)
    return antwort.status_code, antwort.json()


def test_connect_and_disconnect_in_the_settings(
        dort: DriveNachbau, port: int, session: web.ChatSession,  # noqa: F811
        web_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    monkeypatch.setattr(web, "KEY_TEST_LIMIT", web.RateLimiter(attempts=5, window_seconds=60))
    geladen: list[bool] = []
    monkeypatch.setattr(session, "reload", lambda *a, **k: geladen.append(True))
    assert _ruf(port, "GET", "/api/drive") == (200, {
        "ok": True, "verbunden": False, "lokal": web_settings.drive_lokal, "gast": False})

    status, falsch = _ruf(port, "POST", "/api/drive", {"action": "link", "key": "nvapi-xyz"})
    assert status == 400 and "kein Schlüssel aus Aquaticy Drive" in falsch["error"]
    assert "not a key" in falsch["error_en"] and not geladen

    status, da = _ruf(port, "POST", "/api/drive", {"action": "link", "key": SCHLUESSEL})
    assert status == 200 and da["verbunden"] and da["konto"] == "Jo" and geladen == [True]
    status, stand = _ruf(port, "GET", "/api/drive?live=1")
    assert stand["speichern"] and stand["bis"] and MARKE not in json.dumps([da, stand])
    assert MARKE not in json.dumps(_ruf(port, "GET", "/api/config")[1])

    status, weg = _ruf(port, "POST", "/api/drive", {"action": "unlink"})
    assert status == 200 and weg["verbunden"] is False and geladen == [True, True]
    assert _ruf(port, "POST", "/api/drive", {"action": "alles"})[0] == 400
    for _ in range(3):
        status, _antwort = _ruf(port, "POST", "/api/drive", {"action": "link", "key": "x"})
    status, viel = _ruf(port, "POST", "/api/drive", {"action": "link", "key": SCHLUESSEL})
    assert status == 429 and "zu viele Versuche" in viel["error"]
    assert _ruf(port, "POST", "/api/drive", {"action": "unlink"})[0] == 200, "Trennen geht immer"


def test_the_key_can_not_come_in_another_way(
        dort: DriveNachbau, port: int, web_settings: Settings,  # noqa: F811
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Weder ueber die Einstellungen noch ueber den Chat: Dort waere er ungeprueft."""
    from aquaticy.tools import Toolbox

    _ruf(port, "POST", "/api/config", {DRIVE_KEY_NAME: SCHLUESSEL})
    assert DRIVE_KEY_NAME not in read_env_file(web_settings.env_path)
    assert not web_settings.drive_key and not os.environ.get(DRIVE_KEY_NAME)
    for name in ("drive_key", "AQUATICY_DRIVE_KEY", "drive"):
        antwort = Toolbox(web_settings, cache=None).change_setting(name, SCHLUESSEL)
        assert "welches Aquaticy Drive verbunden ist" in antwort["error"], name
    assert DRIVE_KEY_NAME in preferences.PROTECTED

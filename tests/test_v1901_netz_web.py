"""19.0.1: Verbund, Netz, Webserver, Konten, Kommandozeile und Export.

Gefunden mit /code-review und /security-review. Jeder Test scheitert auf dem Stand 19.0.0.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpcore
import pytest
from rich.console import Console

from aquaticy import auth, budget, cli, cluster, export, netguard, render, sharding, web
from aquaticy.auth import AuthStore
from aquaticy.export import Turn

ROOT = Path(__file__).resolve().parents[1]
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


# -- Verbund ---------------------------------------------------------------------------------


def test_a_crashed_split_server_is_reported_and_waits(tmp_path: Path) -> None:
    """Vorher startete ein abgestuerzter llama-server alle 3 s neu, ohne Meldung."""
    verbund = SimpleNamespace(dir=tmp_path, enabled=True, joined=True, is_master=True,
                              split=lambda: {"on": True, "model": "demo", "at": 1},
                              loads={}, peers=lambda: [], alive=lambda node: False)
    manager = sharding.Manager(verbund, lambda: "http://127.0.0.1:9")
    manager._wunsch = ("demo", 1)
    manager._fassung = lambda: "b1"  # type: ignore[method-assign]
    manager._karte = lambda: True  # type: ignore[method-assign]
    manager.worker = SimpleNamespace(stop=lambda: None, ensure=lambda: None, ready=False)
    starts: list[Any] = []
    manager._starten = lambda *a: starts.append(a)  # type: ignore[method-assign]
    manager.server._proc = SimpleNamespace(poll=lambda: 1)  # type: ignore[assignment]
    manager.server.phase = "bereit"
    manager._tick()
    assert manager.server.phase == "fehler" and "beendet" in manager.server.message
    assert manager.server.failures == 1 and starts == []


def test_a_list_as_answer_is_a_clear_cluster_error() -> None:
    with pytest.raises(cluster.ClusterError, match="ungültig"):
        cluster._objekt(["kein", "objekt"])
    assert cluster._objekt({"ok": 1}) == {"ok": 1}


def test_foreign_triggers_survive_the_cluster_log(tmp_path: Path) -> None:
    """'_cl_%' ohne ESCAPE traf auch "aclx_merken" (ein _ steht fuer ein beliebiges Zeichen)."""
    pfad = tmp_path / "a.db"
    with sqlite3.connect(pfad) as conn:
        conn.execute("CREATE TABLE notiz (id INTEGER PRIMARY KEY, text TEXT)")
        conn.execute("CREATE TABLE spur (text TEXT)")
        conn.execute("CREATE TRIGGER aclx_merken AFTER INSERT ON notiz BEGIN "
                     "INSERT INTO spur VALUES (NEW.text); END")
    log = cluster.SharedDb(pfad)
    log.install()
    log.uninstall()
    with sqlite3.connect(pfad) as conn:
        namen = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE "
                                             "type='trigger'")}
    assert namen == {"aclx_merken"}


def test_the_cluster_messages_have_no_please() -> None:
    quelle = (ROOT / "aquaticy" / "cluster.py").read_text(encoding="utf-8")
    assert "bitte neu verbinden" not in quelle
    assert "Verbinde ihn neu." in quelle and "Verbinde ihn neu." in SEITE


# -- Netz ------------------------------------------------------------------------------------


class _Strom:
    def __init__(self, antwort: bytes | None) -> None:
        self.antwort, self.zu = antwort, False

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        pass

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        if self.antwort is None:
            raise httpcore.ReadTimeout("still")
        antwort, self.antwort = self.antwort, b""
        return antwort

    def close(self) -> None:
        self.zu = True


def test_a_silent_proxy_falls_back_to_the_next_address(monkeypatch) -> None:
    stroeme = [_Strom(None), _Strom(b"HTTP/1.1 200 Connection established\r\n\r\n")]
    ausgegeben = list(stroeme)
    monkeypatch.setattr(netguard, "checked_addresses",
                        lambda host, port: ["93.184.216.34", "93.184.216.35"])
    monkeypatch.setattr(netguard, "upstream_proxy", lambda: ("proxy.example", 3128, ""))
    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp",
                        lambda self, *a, **k: ausgegeben.pop(0))
    ergebnis = netguard._GuardedBackend().connect_tcp("example.org", 443, timeout=5)
    assert ergebnis._inner is stroeme[1] and stroeme[0].zu


@pytest.mark.parametrize("wert", ["http://proxy.example:99999", "http://proxy.example:abc"])
def test_a_proxy_with_a_broken_port_is_a_setup_error(monkeypatch, wert: str) -> None:
    monkeypatch.setenv("AQUATICY_PROXY", wert)
    with pytest.raises(netguard.ProxySetupError, match="Port"):
        netguard.upstream_proxy()


def test_pictures_respect_the_blocklist_on_every_hop(monkeypatch) -> None:
    from aquaticy.fetch import Fetcher

    holer = Fetcher("aquaticy-test/0.1", timeout=5, delay_seconds=0)
    gesperrt = sorted(holer.rules.known_blocking_domains)
    if not gesperrt:
        pytest.skip("keine Sperrliste")
    monkeypatch.setattr(netguard, "url_allowed", lambda url: True)
    monkeypatch.setattr(holer.robots, "allows", lambda url: True)
    abgerufen: list[str] = []
    monkeypatch.setattr(netguard, "get", lambda *a, **k: abgerufen.append(str(a[1])))
    bild, grund = holer.load_public_visual(f"https://{gesperrt[0]}/bild.png")
    assert bild is None and "keine automatischen Abrufe" in grund and abgerufen == []


def test_search_and_network_texts_use_real_umlauts() -> None:
    from aquaticy import lan, search

    with pytest.raises(search.SearchError) as fehler:
        search.search_web("test", backend="gibtsnicht")
    assert "Verfügbar:" in str(fehler.value)
    with pytest.raises(lan.NotPrivate) as zu_gross:
        lan.parse_subnet("10.0.0.0/16")
    assert "Höchstens" in str(zu_gross.value)
    quelle = "".join((ROOT / "aquaticy" / d).read_text(encoding="utf-8")
                     for d in ("search.py", "lan.py"))
    for alt in ("Verfuegbar ohne Key", "gezielt waehlen", "(verfuegbar:", "eigene laeuft mit",
                "Aquaticy AI laeuft in einem", "Hoechstens {MAX_HOSTS}"):
        assert alt not in quelle, alt


# -- Konten ----------------------------------------------------------------------------------


def test_one_lock_per_account_whatever_the_spelling(tmp_path: Path) -> None:
    store = AuthStore(tmp_path, "TESTCODE", single=True)
    store.reset_owner("admin", "ein-langes-passwort-1")
    schluessel = {store.login_key(n) for n in ("admin", "ADMIN", "ａｄｍｉｎ", " admin ")}
    assert len(schluessel) == 1 and next(iter(schluessel)).startswith("konto:")
    assert store.login_key("jemand") != store.login_key("admin")
    quelle = (ROOT / "aquaticy" / "web.py").read_text(encoding="utf-8")
    assert "AUTH.login_key(" in quelle


def test_legacy_password_check_does_not_hold_the_account_lock(tmp_path, monkeypatch) -> None:
    store = AuthStore(tmp_path, "TESTCODE")
    alt = "old-password-123"
    konto = store.register("race@example.org", alt, "normal", username="Race",
                           terms_accepted=True, terms_version="1")
    salz = b"s" * 16
    with store._connect() as conn:
        conn.execute("UPDATE users SET password_hash=?,password_salt=? WHERE id=?",
                     (auth._password_hash(alt, salz), salz, konto.id))
    original_hash, original_verify = auth._argon_hash, auth._argon_verify
    gesperrt: list[bool] = []

    def hash_und_vorgreifen(password, salt, pepper, *rest):
        ergebnis = original_hash(password, salt, pepper, *rest)
        if password == alt and salt != b"\0" * 16 and not gesperrt:
            # Eine zweite Anmeldung schreibt den Hash gerade selbst um (Wettlauf).
            neu = original_hash(alt, b"t" * 16, pepper)
            with store._connect() as conn:
                conn.execute("UPDATE users SET password_hash=?,password_salt=? WHERE id=?",
                             (neu, b"t" * 16, konto.id))
        return ergebnis

    def verify(password, salt, pepper, stored):
        frei: list[bool] = []

        def probieren() -> None:
            if store._lock.acquire(timeout=0.5):
                store._lock.release()
                frei.append(True)

        probe = threading.Thread(target=probieren)
        probe.start()
        probe.join()
        gesperrt.append(not frei)
        return original_verify(password, salt, pepper, stored)

    monkeypatch.setattr(auth, "_argon_hash", hash_und_vorgreifen)
    monkeypatch.setattr(auth, "_argon_verify", verify)
    gefunden = store.authenticate("race@example.org", alt)
    assert gefunden is not None and gefunden.id == konto.id
    assert gesperrt == [False]


@pytest.mark.parametrize("datei", ["web.py", "auth.py"])
def test_hints_of_the_server_have_no_please(datei: str) -> None:
    """AGENTS.md (Einfache Sprache): ohne „bitte“ in Hinweisen."""
    quelle = (ROOT / "aquaticy" / datei).read_text(encoding="utf-8")
    texte = re.findall(r'"([^"\n]*\b[Bb]itte\b[^"\n]*)"', quelle)
    assert texte == []


def test_english_has_no_key_with_two_meanings() -> None:
    """ "Prüfen" stand zweimal im Woerterbuch -- der Knopf hiess dann "Checking"."""
    roh = re.search(r"const EN = (\{.*?\n\});", SEITE, re.S)
    assert roh
    gesehen: dict[str, str] = {}
    doppelt = []
    for schluessel, wert in re.findall(r'^"((?:[^"\\]|\\.)*)": "((?:[^"\\]|\\.)*)",?$',
                                       roh.group(1), re.M):
        if schluessel in gesehen and gesehen[schluessel] != wert:
            doppelt.append(schluessel)
        gesehen[schluessel] = wert
    assert doppelt == []
    assert gesehen["Jetzt prüfen"] == "Check now"


# -- Webserver -------------------------------------------------------------------------------


@pytest.fixture
def server_port(monkeypatch, tmp_path: Path):
    from http.server import ThreadingHTTPServer

    from aquaticy.config import Settings

    sitzung = web.ChatSession()
    sitzung._settings = Settings(data_dir=tmp_path / "d", env_path=tmp_path / ".env")
    monkeypatch.setattr(web, "SESSION", sitzung)
    server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    faden = threading.Thread(target=server.serve_forever, daemon=True)
    faden.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def _anfrage(port: int, methode: str, pfad: str, daten: dict | None = None):
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    roh = json.dumps(daten).encode() if daten is not None else None
    conn.request(methode, pfad, body=roh,
                 headers={"Content-Type": "application/json"} if roh else {})
    antwort = conn.getresponse()
    inhalt = antwort.read()
    conn.close()
    return antwort.status, dict(antwort.getheaders()), inhalt


def test_only_the_owner_may_shrink_models(server_port: int, monkeypatch) -> None:
    gestartet: list[Any] = []
    monkeypatch.setattr(web, "quantisieren_starten", lambda *a: gestartet.append(a) or {})
    status, _, inhalt = _anfrage(server_port, "POST", "/api/quantize", {"action": "start"})
    assert status == 403 and "Besitzer" in json.loads(inhalt)["error"] and gestartet == []
    assert "Nur der Besitzer kann lokale Modelle verkleinern." in SEITE


def test_busy_password_hashing_says_so_and_when_to_retry(server_port: int, monkeypatch) -> None:
    def voll(settings: Any) -> dict:
        raise auth.KdfBusy("Gerade melden sich sehr viele an. Versuch es gleich noch einmal.")

    monkeypatch.setattr(web, "header_for", voll)
    status, kopf, inhalt = _anfrage(server_port, "GET", "/api/header")
    assert status == 503 and kopf.get("Retry-After") == "5"
    assert "sehr viele" in json.loads(inhalt)["error"]


def test_an_unknown_tunnel_sender_is_refused(monkeypatch) -> None:
    if not Path("/proc/net/tcp").exists():
        pytest.skip("nur Linux")
    monkeypatch.setattr(web, "peer_uid", lambda *a, **k: None)
    assert web.eigener_prozess(object(), object()) is False


def test_a_broken_forwarded_header_does_not_trust_x_real_ip(monkeypatch) -> None:
    monkeypatch.setenv("AQUATICY_TRUSTED_PROXIES", "127.0.0.1/32")
    assert web.client_ip("127.0.0.1", "kaputt", "6.6.6.6") == "127.0.0.1"
    assert web.client_ip("127.0.0.1", "198.51.100.7, kaputt", "6.6.6.6") == "127.0.0.1"
    assert web.client_ip("127.0.0.1", "", "198.51.100.8") == "198.51.100.8"


def test_making_room_measures_the_profile_once(tmp_path: Path, monkeypatch) -> None:
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    for nummer in range(60):
        (uploads / f"datei-{nummer:02d}.bin").write_bytes(b"x" * 1000)
    monkeypatch.setattr(budget, "grenze", lambda ordner: 40_000)
    original = budget.used_bytes
    gezaehlt: list[int] = []

    def messen(ordner, *, fresh: bool = False) -> int:
        gezaehlt.append(1)
        return original(ordner, fresh=fresh)

    monkeypatch.setattr(budget, "used_bytes", messen)
    budget.make_room(tmp_path)
    assert original(tmp_path, fresh=True) <= 40_000 * budget.CLEANUP_TO
    assert len(gezaehlt) < 12, len(gezaehlt)


# -- Kommandozeile ---------------------------------------------------------------------------


@pytest.fixture
def konsole(monkeypatch) -> Console:
    aufnahme = Console(record=True, width=120, force_terminal=False)
    monkeypatch.setattr(cli, "console", aufnahme)
    return aufnahme


def test_questions_from_the_model_are_not_markup(konsole: Console, monkeypatch) -> None:
    monkeypatch.setattr(konsole, "input", lambda *a, **k: "1")
    gewaehlt = cli._console_ask("Welche [/bold] Datei?", ["[link=https://böse.example]a",
                                                          "b [/x]"])
    text = konsole.export_text()
    assert gewaehlt == "[link=https://böse.example]a"
    assert "Welche [/bold] Datei?" in text and "b [/x]" in text


@pytest.mark.parametrize("zeile", ["/location [/bold]", "/[/x]", "/model [/x]"])
def test_slash_commands_do_not_crash_on_brackets(konsole: Console, zeile: str) -> None:
    agent = SimpleNamespace(set_location=lambda ort: None, set_model=lambda m: None)
    settings = SimpleNamespace(model="m", route=lambda m: ("", {}))
    cli._handle_slash(zeile, agent, settings, [], None)  # type: ignore[arg-type]
    assert "[/" in konsole.export_text()


def test_the_help_shows_the_clear_option(konsole: Console) -> None:
    konsole.print(cli.HELP_TEXT)
    text = konsole.export_text()
    assert "/uploads [clear]" in text and "Übersicht" in text and "Uebersicht" not in text


def test_the_setup_choice_never_counts_backwards() -> None:
    quelle = (ROOT / "aquaticy" / "cli.py").read_text(encoding="utf-8")
    assert "MODEL_PRESETS[int(choice) - 1]" not in quelle
    assert "1 <= nummer <= len(MODEL_PRESETS)" in quelle


def _verbund_ordner(tmp_path: Path, monkeypatch) -> Path:
    ordner = tmp_path / "cluster"
    ordner.mkdir()
    (ordner / "state.json").write_text("{}", encoding="utf-8")
    (ordner / "pending.json").write_text(json.dumps([{
        "id": "e1", "status": "pending", "peer": {"name": "Master", "address": "10.0.0.2"}}]),
        encoding="utf-8")
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    return ordner


def test_yes_is_not_a_wrong_code_and_answers_appear_whole(tmp_path, monkeypatch,
                                                          konsole: Console) -> None:
    ordner = _verbund_ordner(tmp_path, monkeypatch)
    eingaben = iter(["yes", "ja", "123 456"])
    monkeypatch.setattr(cli.typer, "prompt", lambda *a, **k: next(eingaben))
    geschrieben: list[str] = []
    original_replace = cli.os.replace

    def ersetzen(quelle, ziel):
        geschrieben.append(Path(ziel).name)
        assert Path(quelle).name.endswith(".json.tmp") and Path(ziel).suffix == ".json"
        original_replace(quelle, ziel)

    monkeypatch.setattr(cli.os, "replace", ersetzen)
    monkeypatch.setattr(cli, "_verbund_stand",
                        lambda o, e, datei: {"status": "accepted", "code": "987654"})
    cli.cluster_command()
    antworten = [json.loads(p.read_text(encoding="utf-8"))
                 for p in (ordner / "answers").glob("*.json")]
    assert [a["code"] for a in antworten] == ["123 456"] and len(geschrieben) == 1
    assert "Angenommen" in konsole.export_text()


def test_texts_from_home_assistant_are_not_markup(konsole: Console, monkeypatch,
                                                  tmp_path: Path) -> None:
    from aquaticy import homeassistant

    class Haus:
        def __init__(self, url: str, token: str) -> None:
            pass

        def ping(self) -> str:
            return "[/bold] Haus"

        def states(self) -> list:
            return []

        def domains(self) -> dict:
            return {"[link=https://x.example]licht": 1}

    monkeypatch.setattr(homeassistant, "HomeAssistant", Haus)
    monkeypatch.setattr(cli.typer, "confirm", lambda *a, **k: False)
    monkeypatch.setattr(cli, "write_env_file", lambda values, target: tmp_path / ".env")
    monkeypatch.setattr(cli, "load_env", lambda *a, **k: None)
    cli.connect_ha_command(url="192.168.1.5:8123", token="t", env_file=tmp_path / ".env")
    text = konsole.export_text()
    assert "Verbunden mit [/bold] Haus" in text and "[link=https://x.example]licht" in text


def test_cli_and_config_hints_have_no_please() -> None:
    for datei in ("cli.py", "config.py"):
        quelle = (ROOT / "aquaticy" / datei).read_text(encoding="utf-8")
        assert re.findall(r'"([^"\n]*\b[Bb]itte\b[^"\n]*)"', quelle) == [], datei


# -- Export und Terminal-Ausgabe -------------------------------------------------------------


def test_a_broken_picture_address_does_not_stop_the_export(tmp_path: Path, monkeypatch) -> None:
    from aquaticy.models import Product

    zug = Turn(question="q", answer="a", products=[
        Product(name="A", url="https://shop.example/a", image_url="https://[::1"),
        Product(name="B", url="https://shop.example/b", image_url="https://bild.example/b.png")])

    def holen(client, url: str, **k):
        if "[" in url:
            import httpx

            raise httpx.InvalidURL("kaputt")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(netguard, "get", holen)
    assert export.download_images([zug], tmp_path / "bilder") == {}


def test_markdown_export_keeps_markdown_but_no_html_or_script_links() -> None:
    from markdown_it import MarkdownIt

    zug = Turn(question="Was ist <img src=x onerror=alert(1)>?",
               answer="**Fett** [gut](https://a.example) [böse](javascript:alert(2))\n"
                      "<script>alert(3)</script>\n```html\n<div>Code</div>\n```",
               skipped={"https://x.example/[k](javascript:alert(4))": "<img src=y onerror=z>"})
    md = export.to_markdown([zug])
    assert "](javascript:" not in md.lower() and not re.search(r"(?<!\\)<script", md)
    assert "<div>Code</div>" in md, "Code bleibt, wie er ist"
    html = MarkdownIt("commonmark").render(md)
    assert "<img" not in html and "<script" not in html and "onerror" not in html.replace(
        "onerror=alert(1)&gt;", "").replace("onerror=z&gt;", "")
    assert '<a href="https://a.example">gut</a>' in html and "<strong>Fett</strong>" in html


def test_terminal_and_export_texts_use_real_umlauts() -> None:
    assert render.SKIP_LABELS["timeout"] == "Zeitüberschreitung"
    assert render.SKIP_LABELS["not_public"] == "keine öffentliche Adresse"
    zug = Turn(question="q", answer="a", skipped={"https://x.example": "kein HTML"})
    assert "**Übersprungen:**" in export.to_markdown([zug])
    assert "Übersprungen:" in export.to_html([zug])
    for datei in ("render.py", "export.py"):
        quelle = (ROOT / "aquaticy" / datei).read_text(encoding="utf-8")
        assert not re.search(r'"[^"\n]*(Pruefer|laenger|Geraete?\b|Uebersprungen|Verfuegbar)',
                             quelle), datei

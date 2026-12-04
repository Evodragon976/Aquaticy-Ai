"""19.0.1: Coworker, Messenger, GitHub, Google, Add-ons, Lager und Home Assistant.

Gefunden mit /code-review und /security-review. Jeder Test scheitert auf dem Stand 19.0.0.
"""

from __future__ import annotations

import dataclasses
import json
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from aquaticy import addons, bridge, bridge_native, coworker_schedule, github_repo, review_scan
from aquaticy import coworker as cwm
from aquaticy.agent import AgentResult
from aquaticy.config import Settings

ROOT = Path(__file__).resolve().parents[1]
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


@pytest.fixture
def store(settings: Settings) -> cwm.CoworkerStore:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return cwm.CoworkerStore(settings.db_path)


# -- Coworker --------------------------------------------------------------------------------


def test_user_mode_does_not_block_every_vm_step(settings: Settings, store, monkeypatch) -> None:
    """Der Agent bekommt eine Kopie ohne User mode -- das Tor hielt das fuer "geaendert"."""
    settings.vm_user_mode = True
    kollege = store.add("Ava", "Baue ein kleines Skript.", plan="ultra")
    store.set_rules(kollege.id, {"werkstatt": "erlauben"}, ultra=True)
    ergebnisse: list[Any] = []

    class Agent:
        toolbox = None

        def __init__(self, agent_settings: Any, sitzung: Any) -> None:
            self.on_event = None
            self.agent_settings, self.sitzung = agent_settings, sitzung

        def ask(self, *a: Any, **k: Any) -> AgentResult:
            kasten = SimpleNamespace(settings=self.agent_settings, untrusted_seen=False)
            ergebnisse.append(self.sitzung.gate(kasten, "vm_run", {"code": "print(1)"}))
            return AgentResult(answer="fertig")

        def close(self) -> None: ...

    cwm.run_session(store.get(kollege.id), settings, "ultra", store=store, agent_factory=Agent,
                    vm=True, current_settings=lambda: settings)
    assert ergebnisse == [None]


def test_a_changed_vm_network_still_blocks(settings: Settings, store) -> None:
    settings.vm_internet = True
    kollege = store.add("Ava", "Baue ein kleines Skript.", plan="ultra")
    store.set_rules(kollege.id, {"werkstatt": "erlauben"}, ultra=True)
    jetzt = dataclasses.replace(settings, vm_internet=False)
    sitzung = cwm.Session(store=store, cw=store.get(kollege.id), vm=True, plan="ultra",
                          current_settings=lambda: jetzt, netzrechte=(True, False))
    ergebnis = sitzung.gate(SimpleNamespace(settings=settings, untrusted_seen=False),
                            "vm_run", {"code": "print(1)"})
    assert ergebnis and "Netzrechte" in ergebnis["error"]


def test_a_schedule_from_a_failed_migration_can_be_repaired(store) -> None:
    kollege = store.add("Alt", "Prüfe die Preise.", plan="pro",
                        schedule={"kind": "research"})
    kaputt = store._seal(json.dumps({"migration_data": {"rhythm": "stuendlich"}}),
                         "coworkers.schedule")
    with store._connect() as conn:
        conn.execute("UPDATE coworkers SET schedule = ? WHERE id = ?", (kaputt, kollege.id))
    store.set_preferences(kollege.id, {"schedule": {"kind": "research", "rhythm": "daily",
                                                    "hour": 9, "minute": 0}})
    plan = store.get(kollege.id).schedule
    assert plan["kind"] == "research" and plan["hour"] == 9 and "migration_data" not in plan


@pytest.mark.parametrize("stunde", ["8.5", None, "neun"])
def test_odd_hours_give_a_german_message(stunde: Any) -> None:
    with pytest.raises(ValueError, match="ganze Zahlen"):
        coworker_schedule.clean_schedule({"kind": "research", "hour": stunde})


def test_a_failed_chat_entry_does_not_keep_a_finished_job_running(settings: Settings, store,
                                                                   monkeypatch) -> None:
    kollege = store.add("Preis", "Melde, wenn der Preis fällt.", plan="pro",
                        schedule={"kind": "research"})
    original = cwm.Session

    def mit_bericht(**kw: Any) -> cwm.Session:
        sitzung = original(**kw)
        sitzung.reports.append({"titel": "Treffer", "text": "Gefunden.", "frage": False})
        return sitzung

    def kaputt(*a: Any, **k: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(cwm, "Session", mit_bericht)
    monkeypatch.setattr(coworker_schedule, "run_job", lambda *a, **k: ("erfüllt", ""))
    monkeypatch.setattr(cwm, "post_to_chat", kaputt)
    monkeypatch.setattr(cwm, "push_to_messenger", lambda *a, **k: None)
    assert cwm.run_scheduled(store.get(kollege.id), settings, "pro", store=store) == "erfüllt"
    assert not store.get(kollege.id).enabled


def test_waking_a_resting_coworker_says_so(settings: Settings, store, monkeypatch) -> None:
    from aquaticy import web

    kollege = store.add("Ava", "Fasse meine Mails zusammen.", plan="pro")
    store.postpone(kollege.id, 30, "Kontingent erreicht")
    assert store.wake(kollege.id) is False
    monkeypatch.setattr(web, "AIGUARD", None)
    monkeypatch.setattr(web, "coworkers_view", lambda session, **k: {})
    sitzung = SimpleNamespace(settings=lambda: settings, account=None, ultra=False)
    antwort, status = web.coworker_action({"action": "wake", "id": kollege.id}, None,
                                          session=sitzung)
    assert status == 200 and "ruht bis" in antwort["message"]
    assert "legt gleich los" not in antwort["message"]
    frei = store.add("Bea", "Fasse meine Termine zusammen.", plan="pro")
    assert store.wake(frei.id) is True


def test_vacuum_runs_once_even_while_the_checkpoint_is_busy(settings: Settings, store,
                                                            monkeypatch) -> None:
    import sqlite3

    with sqlite3.connect(settings.db_path) as conn:
        conn.execute("DELETE FROM coworker_privacy WHERE version IN (2, 4)")
    befehle: list[str] = []
    echt = sqlite3.connect

    class Verbindung:
        def __init__(self, inner: sqlite3.Connection) -> None:
            self._inner = inner

        def execute(self, sql: str, *a: Any) -> Any:
            befehle.append(sql)
            if sql.startswith("PRAGMA wal_checkpoint"):
                return SimpleNamespace(fetchone=lambda: (1, 0, 0))  # busy
            return self._inner.execute(sql, *a)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

        def __setattr__(self, name: str, value: Any) -> None:
            if name == "_inner":
                object.__setattr__(self, name, value)
            else:
                setattr(self._inner, name, value)

    monkeypatch.setattr(cwm.sqlite3, "connect", lambda *a, **k: Verbindung(echt(*a, **k)))
    for _ in range(3):
        cwm.CoworkerStore(settings.db_path)
    assert befehle.count("VACUUM") == 1


def test_coworker_hints_have_no_please() -> None:
    quelle = (ROOT / "aquaticy" / "coworker.py").read_text(encoding="utf-8")
    sichtbar = [t for t in re.findall(r'"([^"\n]*\b[Bb]itte\b[^"\n]*)"', quelle)
                if not t.startswith("minuten ")]  # an das Modell, kein Hinweis
    assert sichtbar == []


# -- Messenger -------------------------------------------------------------------------------


def test_a_number_with_the_domestic_zero_matches() -> None:
    assert bridge.matches_number("+49 170 1234567", "+49 (0) 170 1234567")
    assert bridge.matches_number("+49 170 1234567", "0049 (0) 170 1234567")
    assert not bridge.matches_number("0170 1234567", "+49 (0) 170 1234567")


def test_coworker_messages_stay_within_the_limit() -> None:
    for text in ("wort " * 2000, "x" * 5000):
        nachricht = bridge_native.coworker_text("Ava" * 20, "Titel", text, frage=True,
                                                auftrag="y" * 400)
        assert len(nachricht) <= bridge_native.COWORKER_REPLY_CHARS
        assert nachricht.endswith("(Mehr in der App.)")


def test_a_long_word_does_not_swallow_the_message() -> None:
    adresse = "https://example.org/" + "a" * 3000
    text = bridge.to_chat_text("Hier ist der Link: " + adresse + " Ende")
    assert "Hier ist der Link" in text and len(text) > 1000


# -- GitHub ----------------------------------------------------------------------------------


def _pr_hole(dateien: int, abgerufen: list[dict[str, Any]]):
    kopf = "a" * 40

    def hole(pfad: str, **params: Any) -> Any:
        abgerufen.append({"pfad": pfad, **params})
        if pfad == "/repos/o/r":
            return {"private": False}
        if pfad == "/repos/o/r/pulls/5":
            return {"head": {"sha": kopf, "repo": {"full_name": "o/r"}}, "base": {"sha": kopf}}
        if pfad == "/repos/o/r/pulls/5/files":
            seite, je = int(params["page"]), int(params["per_page"])
            alle = [{"filename": f"src/d{n:03d}.py", "patch": "+x", "status": "modified"}
                    for n in range(dateien)]
            return alle[(seite - 1) * je:seite * je]
        if pfad.startswith("/repos/o/r/contents/"):
            return {"type": "file", "encoding": "base64", "content": "eA==", "size": 1,
                    "path": pfad.split("/contents/", 1)[1]}
        raise AssertionError(pfad)

    return hole


def test_a_file_late_in_a_pull_request_is_found(monkeypatch) -> None:
    abgerufen: list[dict[str, Any]] = []
    monkeypatch.setattr(github_repo, "read_file",
                        lambda hole, repo, pfad, ref, **k: {"datei": pfad, "text": "x"})
    ergebnis = github_repo.review(_pr_hole(250, abgerufen), "o/r", "", "", 1, 5,
                                  ["src/d240.py"])
    assert [d["datei"] for d in ergebnis["dateien"]] == ["src/d240.py"]


def test_redacted_lines_keep_their_line_endings() -> None:
    text = "a\r-----BEGIN RSA PRIVATE KEY-----\rMII\r-----END RSA PRIVATE KEY-----\rb\r" \
           + "A" * 44 + "\x0cc"
    geschwaerzt = github_repo.redact(text)
    assert geschwaerzt.count("\r") == text.count("\r") and "\x0c" in geschwaerzt
    assert geschwaerzt.splitlines()[5] == "[Mögliches Schlüsselmaterial verdeckt]"


def test_one_very_long_line_still_moves_on() -> None:
    ergebnis = github_repo.bound({"datei": "a.js", "start_line": 5, "next_line": None,
                                  "text": "x" * 50_000 + "\nzweite"}, 3000)
    assert ergebnis["next_line"] == 6 and ergebnis["end_line"] == 5


def test_sql_in_triple_quoted_f_strings_is_found() -> None:
    code = ('```python\n'
            'def f(cur, name):\n'
            '    """Holt den Nutzer: SELECT * FROM users WHERE x = \'{name}\'."""\n'
            '    cur.execute(f"""\n'
            '        SELECT * FROM users WHERE name = \'{name}\'\n'
            '    """)\n'
            '```')
    treffer = [h for h in review_scan.scan(code) if h.rule == "CWE-89"]
    assert treffer and treffer[0].lines == (3,)


def test_the_github_fallback_counts_its_requests(monkeypatch) -> None:
    gezaehlt: list[str] = []
    monkeypatch.setattr(addons, "_takt", lambda host, abstand=1.05: gezaehlt.append(host))

    def antwort(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    client = httpx.Client(transport=httpx.MockTransport(antwort))
    ergebnis = addons.github_call("t", "datei", repo="o/r", path="a.py", ref="main",
                                  client=client)
    anfragen = len(gezaehlt)
    assert "error" in ergebnis and anfragen >= 4, anfragen


def test_another_repo_with_the_same_prefix_gets_no_fallback(monkeypatch) -> None:
    monkeypatch.setattr(addons, "_takt", lambda host, abstand=1.05: None)
    gesehen: list[tuple[str, bool]] = []

    def antwort(request: httpx.Request) -> httpx.Response:
        gesehen.append((request.url.path, "authorization" in request.headers))
        if request.url.path == "/repos/o/r":
            return httpx.Response(200, json={"full_name": "o/r", "private": False,
                                             "default_branch": "main"})
        if request.url.path == "/repos/o/r/pulls/1":
            return httpx.Response(200, json={"head": {"sha": "a" * 40, "repo": {
                "full_name": "o/r-fork"}}, "base": {"sha": "b" * 40}})
        return httpx.Response(404, json={"message": "Not Found"})

    client = httpx.Client(transport=httpx.MockTransport(antwort))
    addons.github_call("t", "review", repo="o/r", number=1, client=client)
    assert ("/repos/o/r-fork", True) in gesehen, gesehen
    assert not [p for p, auth in gesehen if p.startswith("/repos/o/r-") and not auth]


def test_the_token_warning_tells_the_truth() -> None:
    quelle = (ROOT / "aquaticy" / "addons.py").read_text(encoding="utf-8")
    assert "Aquaticy nutzt es nur lesend —" not in quelle and "fragt vor jedem Schritt" in quelle
    assert "Haupt-Branch schreibt es nie" in SEITE


def test_two_installs_of_the_same_add_on_do_not_run_at_once(settings: Settings,
                                                            monkeypatch) -> None:
    gestartet: list[str] = []
    halt = threading.Event()

    def job(settings: Any, addon: Any, on_done: Any) -> None:
        gestartet.append(addon.id)
        halt.wait(5)

    addon = next(a for a in addons.CATALOG.values() if a.programm)
    monkeypatch.setattr(addons, "_install_job", job)
    monkeypatch.setattr(addons, "_check_allowed", lambda *a: None)
    original = addons.installing
    beide = threading.Barrier(2)

    def installing(settings: Any, addon_id: str) -> bool:
        ergebnis = original(settings, addon_id)
        with __import__("contextlib").suppress(threading.BrokenBarrierError):
            beide.wait(0.5)
        return ergebnis

    monkeypatch.setattr(addons, "installing", installing)
    fehler: list[Exception] = []

    def los() -> None:
        try:
            addons.install(settings, addon.id, True)
        except addons.AddOnError as exc:
            fehler.append(exc)

    faeden = [threading.Thread(target=los) for _ in range(2)]
    for faden in faeden:
        faden.start()
    for faden in faeden:
        faden.join(5)
    halt.set()
    assert gestartet == [addon.id] and len(fehler) == 1


def test_a_failed_web_app_reset_is_reported(settings: Settings, monkeypatch) -> None:
    from aquaticy import sandbox

    monkeypatch.setattr(sandbox, "find_runtime", lambda: SimpleNamespace(binary="podman"))
    laeufe = iter([SimpleNamespace(returncode=0, stdout=""),
                   SimpleNamespace(returncode=1, stdout="kaputt")])
    monkeypatch.setattr(sandbox, "_runs", lambda *a, **k: next(laeufe))
    webapp = next(a for a in addons.CATALOG.values() if a.programm == "webapp")
    with pytest.raises(addons.AddOnError, match="Web-App"):
        addons._reset_profile(settings, webapp)


# -- Google, Lager, Home Assistant -----------------------------------------------------------


def test_whole_day_events_end_on_the_last_day() -> None:
    from aquaticy import google

    start, ende = google._times("2026-12-20", "2026-12-24", True)
    assert start == {"date": "2026-12-20"} and ende == {"date": "2026-12-25"}
    assert google._times("2026-12-24", "2026-12-24", True)[1] == {"date": "2026-12-25"}
    with pytest.raises(google.GoogleError):
        google._times("2026-12-24", "2026-12-23", True)
    gelesen = google._event({"start": {"date": "2026-12-20"}, "end": {"date": "2026-12-25"}})
    assert gelesen["end"] == "2026-12-24"
    assert google._end_time("2026-12-24", True) == {"date": "2026-12-25"}


@pytest.mark.parametrize("modul", ["homeassistant", "storage"])
def test_an_address_with_a_lone_colon_gets_the_default_port(modul: str) -> None:
    import importlib

    normalisieren = importlib.import_module(f"aquaticy.{modul}").normalize_url
    adresse = normalisieren("haus.local:")
    assert "::" not in adresse and re.fullmatch(r"http://haus\.local:\d+", adresse)


def test_hints_in_add_ons_and_services_use_umlauts_and_no_please() -> None:
    texte = {d: (ROOT / "aquaticy" / d).read_text(encoding="utf-8")
             for d in ("storage.py", "homeassistant.py", "google.py", "addons.py")}
    for alt in ("Aendern laesst sich", "laeuft keine Lagerverwaltung", "nichts zum Aendern",
                'f"Ziele ueber', "keine Entitaet", "nur Entitaeten", "Versuch es bitte",
                "Rechte bitte als", "Feeds bitte als"):
        assert not any(alt in t for t in texte.values()), alt
    assert time.time() > 0

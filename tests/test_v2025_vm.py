"""20.2.5: virtual machine, User mode, Haus, Lager und Coworker (nur Aquaticy, nicht Server).

Jeder Test scheitert auf 20.2.4.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from aquaticy.config import Settings
from aquaticy.desktop import Desktop, DesktopError, payment_data
from aquaticy.tools import Toolbox
from tests.test_desktop import _desktop, _json
from tests.test_tools import _html_handler, _mock_fetcher


def _kasten(settings: Settings) -> Toolbox:
    return Toolbox(settings, cache=None, fetcher=_mock_fetcher(_html_handler("<html></html>")))


# -- User mode: Tasten der Reihe nach -------------------------------------------------------------


@pytest.mark.parametrize("tasten", ["Tab Return", "Return Return", "ctrl+Tab space"])
def test_every_submitting_key_is_checked_where_it_is_pressed(tasten: str) -> None:
    zweimal = tasten.startswith("Return")
    d, box, auge, _ = _desktop(
        *([_json(was="Zeile", art="harmlos")] if zweimal else []),
        _json(was="kauft den Warenkorb", art="kaufen"))
    antwort = d.key(tasten)
    assert antwort["skipped_reason"] == "needs_confirmation"
    erste, zweite = tasten.split()
    gedrueckt = [a[1:] for a, _ in box.aufrufe if a[0] == "key"]
    assert gedrueckt == [(erste,)], "die erste Taste ist gedrueckt, die zweite nicht"
    assert antwort["gedrueckt"] == [erste] and (zweimal or zweite not in antwort["gedrueckt"])
    assert len(auge.gesehen) == (2 if zweimal else 1)


def test_letters_and_digits_as_keys_follow_the_typing_rules() -> None:
    d, box, _, _ = _desktop('{"feld": "passwort", "art": "harmlos"}')
    assert d.key("g e h e i m")["skipped_reason"] == "login"
    d, box, _, _ = _desktop(*(['{"feld": "dokument", "art": "harmlos"}'] * 9))
    ziffern = "4111111111111111"
    antworten = [d.key(" ".join(ziffern[i:i + 8])) for i in (0, 8)]
    assert antworten[1]["skipped_reason"] == "payment"
    assert box.befehle().count("key") == 1


def test_a_card_number_in_two_halves_is_refused() -> None:
    d, box, _, _ = _desktop(*(['{"feld": "dokument", "art": "harmlos"}'] * 3))
    assert d.type("4111 1111")["getippt"] == 9
    assert d.type("1111 1111")["skipped_reason"] == "payment"
    assert box.befehle().count("type") == 1


@pytest.mark.parametrize("text", [
    "4111\u00a01111\u00a01111\u00a01111", "4111  1111  1111  1111", "4111.1111.1111.1111",
    "4111 1111\n1111 1111", "DE89-3704-0044-0532-0130-00",
    "DE89\u00a03704\u00a00044\u00a00532\u00a00130\u00a000", "4111\u200b111111111111",
])
def test_payment_data_in_any_spelling(text: str) -> None:
    assert payment_data(text)


def test_an_unknown_window_is_not_treated_as_harmless() -> None:
    d, box, _, _ = _desktop(_json(was="x", art="harmlos"))

    def kaputt(*args: str, stdin: Any = None, timeout: float = 60) -> Any:
        box.aufrufe.append((args, stdin))
        return subprocess.CompletedProcess(args, 1 if args[0] == "windows" else 0, b"{}", b"x")

    box.desktop = kaputt  # type: ignore[method-assign]
    with pytest.raises(DesktopError):
        d.type("hallo")
    assert "type" not in box.befehle()


def test_the_question_in_the_virtual_machine_is_english_too() -> None:
    from tests.test_desktop import Auge, Box

    gefragt: list[str] = []
    d = Desktop(Box(), Settings(), vision=Auge(_json(was="Send", art="senden")), englisch=True,
                ask=lambda frage, optionen: gefragt.append(frage) or "yes")
    assert d.key("Return")["gedrueckt"] == ["Return"]
    assert gefragt[0].startswith("May I press Return") and "sends something" in gefragt[0]


# -- Zahlen vom Modell ----------------------------------------------------------------------------


@pytest.mark.parametrize(("wert", "sekunden"), [("60s", 60), ("2 min", 120), ("45", 45), (30, 30),
                                                ("bald", 0), (None, 0)])
def test_time_limits_are_read_or_ignored(settings: Settings, monkeypatch: Any, wert: Any,
                                         sekunden: int) -> None:
    box = _kasten(settings)
    gesehen: list[int] = []
    monkeypatch.setattr(box, "vm_run", lambda command, timeout: gesehen.append(timeout) or {})
    monkeypatch.setattr(box, "blender_run",
                        lambda script, filename, timeout: gesehen.append(timeout) or {})
    box._call("vm_run", {"command": "ls", "timeout": wert})
    box._call("blender_run", {"script": "x", "timeout": wert})
    assert gesehen == [sekunden, sekunden]
    box.close()


def test_empty_storage_fields_mean_not_given(settings: Settings, monkeypatch: Any) -> None:
    class Lager:
        def __init__(self) -> None:
            self.rufe: list[Any] = []

        def add_item(self, *a: Any) -> dict[str, Any]:
            self.rufe.append(("add", *a))
            return {}

        def update_item(self, *a: Any, **k: Any) -> dict[str, Any]:
            self.rufe.append(("update", *a, k))
            return {}

    box, lager = _kasten(settings), Lager()
    monkeypatch.setattr(box, "_storage_ready", lambda *a, **k: "")
    monkeypatch.setattr(box, "_storage", lambda: lager)
    antwort = box._call("storage_add", {"name": "Kabel", "furniture_id": 3, "room_id": None,
                                        "quantity": None})
    assert "error" not in antwort and lager.rufe[-1] == ("add", 3, "Kabel", 1)
    antwort = box._call("storage_edit", {"item_id": 7, "name": "Neu", "quantity": None,
                                         "delta": None})
    assert "error" not in antwort and lager.rufe[-1][1] == 7
    box.close()


def test_a_coworker_starts_at_the_hour_you_named(settings: Settings) -> None:
    box = _kasten(settings)
    angelegt: list[dict[str, Any]] = []
    box.coworker_creator = lambda nutzlast: angelegt.append(nutzlast) or {"ok": True}
    box.ask_handler = lambda frage, optionen: "ja"
    auftrag = {"name": "Ava", "goal": "Lies die Nachrichten", "rhythm": "daily"}
    box.coworker_create({**auftrag, "hour": "18", "minute": 30.0})
    assert (angelegt[0]["schedule"]["hour"], angelegt[0]["schedule"]["minute"]) == (18, 30)
    assert "hour" in box.coworker_create({**auftrag, "hour": 25})["error"]
    assert len(angelegt) == 1
    box.close()


# -- Haus und Heimnetz ----------------------------------------------------------------------------


def test_a_silent_dns_server_does_not_hold_up_the_answer(settings: Settings,
                                                         monkeypatch: Any) -> None:
    import socket

    from aquaticy import dns_lookup

    settings.lan_enabled = True
    monkeypatch.setattr(dns_lookup, "TIMEOUT", 0.2)
    monkeypatch.setattr(dns_lookup.call, "__kwdefaults__", {"timeout": 0.2})
    monkeypatch.setattr(socket, "gethostbyname", lambda host: time.sleep(4) or "192.168.1.5")
    box = _kasten(settings)
    beginn = time.monotonic()
    antwort = box.lan_check("drucker.fritz.box")
    assert antwort["reachable"] is False and time.monotonic() - beginn < 2
    box.close()


# -- Ausgaben, Dateinamen, Platz ------------------------------------------------------------------


def _box(monkeypatch: Any, antwort: Any) -> tuple[Any, list[list[str]]]:
    """Eine Box, deren Laufzeit nachgestellt ist. *antwort* bekommt die Befehlszeile."""
    from aquaticy import sandbox

    aufrufe: list[list[str]] = []

    def lauf(args: list[str], **kwargs: Any) -> Any:
        aufrufe.append(list(args))
        if "inspect" in args:
            return subprocess.CompletedProcess(args, 0, "true\n", "")
        ergebnis = antwort(args, kwargs)
        return ergebnis or subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "run", lauf)
    box = sandbox.Sandbox(image="python:3.12-slim")
    box.runtime = sandbox.Runtime("docker", "docker", "Docker")
    return box, aufrufe


def test_the_end_of_a_long_output_is_kept() -> None:
    from aquaticy import sandbox

    done = sandbox._runs_capped(sys.executable, "-c", (
        "import sys; print('ANFANG'); print('x' * 400000); print('3 failed, 97 passed')"),
        timeout=20)
    assert done.stdout.startswith("ANFANG") and "3 failed, 97 passed" in done.stdout
    assert "gekürzt" in done.stdout and len(done.stdout) <= sandbox.MAX_OUTPUT * 2
    text, gekuerzt = sandbox._cut(done.stdout)
    assert gekuerzt and "3 failed, 97 passed" in text
    # Gegenprobe: Was hineinpasst, kommt unveraendert an.
    kurz = sandbox._runs_capped(sys.executable, "-c", "print('ä' * 6000)", timeout=20)
    assert kurz.stdout == "ä" * 6000 + "\n"


def test_output_before_the_time_limit_is_not_lost(monkeypatch: Any) -> None:
    from aquaticy import sandbox

    with pytest.raises(subprocess.TimeoutExpired) as fehler:
        sandbox._runs_capped(sys.executable, "-u", "-c",
                             "import time; print('Schritt 1 fertig'); time.sleep(30)", timeout=1.5)
    assert "Schritt 1 fertig" in str(fehler.value.output)
    box, _ = _box(monkeypatch, lambda args, k: None)

    def zu_lang(binary: str, *args: str, **k: Any) -> Any:
        raise subprocess.TimeoutExpired(args, 5, output="Schritt 1 fertig\n", stderr="Warnung")

    monkeypatch.setattr(sandbox, "_runs_capped", zu_lang)
    ergebnis = box.run("make test", timeout=1)
    assert ergebnis.timed_out and "Schritt 1 fertig" in ergebnis.stdout
    assert "Warnung" in ergebnis.stderr


@pytest.mark.parametrize("name", ["Übung.pdf", "Rechnung (1).pdf", "日本.txt", "a+b, c.csv"])
def test_ordinary_file_names_work_and_never_enter_the_command(monkeypatch: Any,
                                                              name: str) -> None:
    from aquaticy import sandbox

    assert sandbox.safe_path(name) == f"/work/{name}"
    box, aufrufe = _box(monkeypatch, lambda args, k: subprocess.CompletedProcess(args, 0, b"", b"")
                        if "sh" in args and k.get("input") is not None else None)
    assert box.write(name, "x")["written"] == f"/work/{name}"
    zeile = next(a for a in aufrufe if any("cat >" in teil for teil in a))
    befehl = zeile[zeile.index("-c") + 1]
    assert name not in befehl and zeile[-1] == f"/work/{name}"


@pytest.mark.parametrize("name", ['a"; rm -rf /work; "', "$(id)", "`id`", "a;b", "a|b", "a\nb",
                                  "a>b", "../x", "a*"])
def test_shell_characters_in_paths_stay_forbidden(name: str) -> None:
    from aquaticy import sandbox

    with pytest.raises(ValueError):
        sandbox.safe_path(name)


def test_slow_measuring_does_not_end_the_disk_guard(monkeypatch: Any) -> None:
    mal = {"n": 0}

    def antwort(args: list[str], kwargs: Any) -> Any:
        if any("du -sk" in teil for teil in args):
            mal["n"] += 1
            if mal["n"] == 1:
                raise subprocess.TimeoutExpired(args, 30)
            return subprocess.CompletedProcess(args, 0, f"{30 * 1024 * 1024}\n", "")
        return None

    box, _ = _box(monkeypatch, antwort)
    box.ensure()
    box.WATCH_SECONDS = 0.01
    beendet: list[bool] = []
    monkeypatch.setattr(box, "_kill_processes", lambda: beendet.append(True))
    import threading

    box._watch_disk(threading.Event())
    assert beendet and box._over_quota


def test_a_dead_container_leaves_nothing_behind(monkeypatch: Any) -> None:
    laeuft = {"ja": True}
    box, aufrufe = _box(monkeypatch, lambda args, k: None)
    monkeypatch.setattr(box, "_running", lambda: laeuft["ja"])
    alt = box.ensure()
    laeuft["ja"] = False
    neu = box.ensure()
    assert neu != alt
    assert ["docker", "rm", "--force", "--volumes", alt] in aufrufe
    assert ["docker", "volume", "rm", "--force", alt] in aufrufe


def test_stopping_one_machine_does_not_hold_up_the_others(monkeypatch: Any,
                                                          tmp_path: Path) -> None:
    import threading

    from aquaticy import coworker, sandbox

    a, b = Settings(data_dir=tmp_path / "a"), Settings(data_dir=tmp_path / "b")
    haengt, weiter = threading.Event(), threading.Event()

    def stop(self: Any, reason: str = "") -> None:
        haengt.set()
        weiter.wait(5)

    monkeypatch.setattr(sandbox.Sandbox, "stop", stop)
    for vorgang, danach in (
        (lambda: (sandbox.shared(a), sandbox.forget_shared(a)), lambda: sandbox.shared(b)),
        (lambda: (coworker._box(a, 1), setattr(a, "vm_cpus", 3), coworker._box(a, 1)),
         lambda: coworker._box(b, 1)),
    ):
        haengt.clear()
        weiter.clear()
        faden = threading.Thread(target=vorgang, daemon=True)
        faden.start()
        assert haengt.wait(5)
        fertig = threading.Event()
        threading.Thread(target=lambda d=danach, f=fertig: (d(), f.set()), daemon=True).start()
        try:
            assert fertig.wait(1), "das andere Konto wartet nicht"
        finally:
            weiter.set()
            faden.join(5)
    sandbox._shared.clear()
    coworker._BOXES.clear()


def test_a_question_about_a_lock_names_every_detail(settings: Settings, monkeypatch: Any) -> None:
    from aquaticy import homeassistant

    class Haus:
        configured = True
        control = True

        def call(self, *a: Any) -> list[Any]:
            raise AssertionError("ohne Ja darf nichts geschaltet werden")

    settings.ha_control = True
    monkeypatch.setattr(homeassistant, "from_settings", lambda s: Haus())
    box = _kasten(settings)
    gefragt: list[str] = []
    box.ask_handler = lambda frage, optionen: gefragt.append(frage) or "nein"
    antwort = box.ha_call("lock", "unlock", "lock.haustuer", {"code": "4711"})
    assert gefragt, antwort
    assert "4711" in gefragt[0] and "lock.haustuer" in gefragt[0]
    box.close()


# -- Add-ons und GitHub schreiben -----------------------------------------------------------------


def test_uninstalling_says_when_the_login_could_not_be_deleted(settings: Settings,
                                                              monkeypatch: Any) -> None:
    from aquaticy import addons, sandbox

    addons.mark_installed(settings, "whatsapp")
    monkeypatch.setattr(sandbox, "find_runtime",
                        lambda: sandbox.Runtime("docker", "docker", "Docker"))
    monkeypatch.setattr(sandbox, "_runs", lambda *a, **k: subprocess.CompletedProcess(
        a, 1, "", "volume is in use"))
    with pytest.raises(addons.AddOnError, match="ließ sich nicht löschen"):
        addons.uninstall(settings, "whatsapp")
    assert addons.installed(settings, "whatsapp"), "es steht weiter als installiert da"


def test_signing_out_says_when_the_key_is_still_there(settings: Settings,
                                                      monkeypatch: Any) -> None:
    from aquaticy import addons

    addons.mark_installed(settings, "github")
    settings.github_token = "ghp_" + "t" * 36

    def voll(*a: Any, **k: Any) -> None:
        raise OSError("kein Platz")

    monkeypatch.setattr(addons, "_write_secret", voll)
    with pytest.raises(addons.AddOnError, match="nicht löschen"):
        addons.logout(settings, "github")


@pytest.mark.parametrize("fehler", ["ReadTimeout", "ReadError", "RemoteProtocolError"])
def test_a_lost_answer_from_github_is_not_a_failed_step(fehler: str) -> None:
    import httpx

    from aquaticy import github_write as gw

    def antwort(request: httpx.Request) -> httpx.Response:
        raise getattr(httpx, fehler)("weg", request=request)

    with httpx.Client(transport=httpx.MockTransport(antwort)) as client:
        api = gw.Api(client, {}, throttle=lambda host: None)
        with pytest.raises(gw.WriteError, match="Unklar, ob"):
            api.send("POST", "/repos/o/r/issues/5/comments", {"body": "Danke"})


@pytest.mark.parametrize(("name", "gut"), [
    ("feature/c++", True), ("fix#12", True), ("änderung", True), ("a;b", False), ("a b", False),
    ("$(id)", False), ("@", False), ("a..b", False)])
def test_branch_names_follow_git(name: str, gut: bool) -> None:
    from aquaticy import github_write as gw

    assert gw.valid_branch(name) is gut


# -- Agent: Ruhezeit, Bildadressen, Antwortsprache ------------------------------------------------


@pytest.mark.parametrize("minuten,text", [(120, "wird 120 Minuten"), (20, "wird zwanzig Minuten")])
def test_the_model_knows_the_real_idle_time(settings: Settings, minuten: int, text: str) -> None:
    from aquaticy.agent import Agent

    settings.vm_idle_minutes = minuten
    agent = Agent(settings, cache=None, toolbox=_kasten(settings))
    agent.mode, agent.sandbox, agent._vm_da = "code", True, True
    assert text in agent._compose_system()


@pytest.mark.parametrize("text,adresse", [
    ("**https://www.foto-webcam.eu/webcam/x/**", "https://www.foto-webcam.eu/webcam/x/"),
    ("[Bremen](https://de.wikipedia.org/wiki/Bremen_(Stadt))",
     "https://de.wikipedia.org/wiki/Bremen_(Stadt)"),
    ("Schau auf _https://a.example/cam_.", "https://a.example/cam"),
    ("(siehe https://a.example/b)", "https://a.example/b"),
    ("[a](https://a.example/1),[b](https://b.example/2)", "https://a.example/1")])
def test_addresses_are_read_whole(text: str, adresse: str) -> None:
    from aquaticy.agent import answer_urls

    assert answer_urls(text)[0] == adresse


@pytest.mark.parametrize("sprache,satz", [
    ("en", "I could not get an image. I tried: https://a.example/cam."),
    ("de", "Ein eigenes Bild kam nicht zustande. Versucht habe ich: https://a.example/cam.")])
def test_the_picture_note_speaks_the_language_of_the_chat(
        settings: Settings, monkeypatch: pytest.MonkeyPatch, sprache: str, satz: str) -> None:
    from aquaticy.agent import Agent, AgentResult

    kasten = _kasten(settings)
    fragen: list[str] = []
    monkeypatch.setattr(kasten, "call", lambda name, args: (
        fragen.append(args["question"]) or {"error": "kein Bild"}))
    agent = Agent(settings, cache=None, toolbox=kasten)
    agent.visual_sources, agent.answer_language = True, sprache
    ergebnis = AgentResult(answer="Live: https://a.example/cam")
    agent._fallback_visual(ergebnis)
    assert ergebnis.answer.endswith(satz) and "haben keins" not in ergebnis.answer
    assert fragen[0].startswith("What can" if sprache == "en" else "Was ist")

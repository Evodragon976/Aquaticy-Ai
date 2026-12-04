"""19.0.1: Fehler im Code von 19.0.0 -- gefunden mit /code-review und /security-review.

Jeder Test scheitert auf dem Stand 19.0.0.
"""

from __future__ import annotations

import io
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from aquaticy import quanten
from aquaticy.config import STANDARD_MODEL_ID, Settings
from aquaticy.tools import Toolbox

ROOT = Path(__file__).resolve().parent.parent


# -- Quanten: nur bei Quanten-Fragen ---------------------------------------------------------


@pytest.mark.parametrize("frage", [
    "Zeig mir die Atomkraftwerke in Deutschland",
    "Zeig mir Nachrichten zum Atomausstieg",
    "Was ist ein Atom normalerweise?",
    "Wie hoch ist die Energie, die ein Atomkraftwerk erzeugt?",
    "Ich brauche H2 für meine Brennstoffzelle, zeig mir Anbieter",
])
def test_standard_does_not_compute_for_everyday_questions(frage: str) -> None:
    assert quanten.standard_auftrag(frage) is None


@pytest.mark.parametrize(("frage", "erwartet"), [
    ("Welche Quantität Mehl brauche ich?", False),
    ("Wann wurde das Atomkraftwerk abgeschaltet?", False),
    ("Quantity of flour for a cake", False),
    ("Berechne das Wasserstoffatom", True),
    ("Wie funktioniert ein Quantencomputer?", True),
    ("Atome und Moleküle", True),
])
def test_quantum_words_are_matched_as_words(frage: str, erwartet: bool) -> None:
    assert quanten.wanted(frage) is erwartet


def test_the_quantum_tools_end_with_the_chat(settings: Settings) -> None:
    from aquaticy.agent import Agent

    agent = Agent(settings, cache=None, toolbox=Toolbox(settings, cache=None))
    agent._quanten_an = True
    agent.clear()
    assert agent._quanten_an is False
    agent.resume("s1", [("Simuliere einen Bell-Zustand", "…")])
    assert agent._quanten_an is True
    agent.resume("s2", [("Wie backe ich Brot?", "…")])
    assert agent._quanten_an is False


def test_charts_follow_the_answer_language(settings: Settings) -> None:
    """settings.lang ist die Suchsprache. Englische Antworten bekamen deutsche Grafiken."""
    from aquaticy.agent import Agent

    settings.lang = "de"
    box = Toolbox(settings, cache=None)
    Agent(settings, cache=None, toolbox=box).set_answer_language("en")
    box.call("quantum_circuit", {"qubits": 2, "gates": [["h", 0]]})
    assert box.stats.visuals[-1]["title"] == "Quantum circuit · 2 qubits"
    assert box.stats.visuals[-1]["caption"] in ("built-in simulator",) or \
        box.stats.visuals[-1]["caption"].startswith("Qiskit")


def test_standard_respects_the_tool_gate(tmp_path: Path) -> None:
    """Im Messenger oder in einem Coworker gesperrt heisst: auch Aquaticy Standard rechnet nicht."""
    from aquaticy.agent import Agent

    settings = Settings(model=STANDARD_MODEL_ID, data_dir=tmp_path / "d")
    agent = Agent(settings, cache=None)
    gefragt: list[str] = []

    def tor(name: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        gefragt.append(name)
        return {"error": "nicht freigegeben"} if name.startswith("quantum") else None

    agent.toolbox.gate = tor  # type: ignore[attr-defined]
    ergebnis = agent.ask("Berechne das Wasserstoffatom", stream=False)
    assert gefragt and gefragt[0] == "quantum_atom"
    assert ergebnis.visuals == [] and "Orbital 1s" not in ergebnis.answer


# -- Screenshots -----------------------------------------------------------------------------


def test_screenshots_go_through_the_legal_check_and_not_to_coworkers() -> None:
    from aquaticy import coworker, guardrails

    assert "screenshot_page" in guardrails.SENSITIVE_TOOLS
    assert "screenshot_page" in coworker.FORBIDDEN


def test_a_screenshot_is_not_a_page_that_was_read(settings: Settings) -> None:
    from aquaticy.fetch import PublicVisual

    puffer = io.BytesIO()
    Image.new("RGB", (20, 10)).save(puffer, format="JPEG")

    class Holer:
        def __init__(self, bild: Any, fehler: str = "") -> None:
            self.bild, self.fehler = bild, fehler

        def screenshot(self, url: str, full_page: bool = False) -> Any:
            return self.bild, self.fehler

    ereignisse: list[tuple[str, dict]] = []
    box = Toolbox(settings, cache=None, fetcher=Holer(  # type: ignore[arg-type]
        PublicVisual("https://example.org/", puffer.getvalue(), "image/jpeg")),
        on_event=lambda name, daten: ereignisse.append((name, daten)))
    box.call("screenshot_page", {"url": "https://example.org/"})
    assert box.stats.fetched == [], "das Modell hat nichts gelesen"
    assert [n for n, _ in ereignisse if n in ("fetch", "screenshot")] == ["screenshot"]
    box = Toolbox(settings, cache=None, fetcher=Holer(None, "zu langsam"),  # type: ignore[arg-type]
                  on_event=lambda name, daten: ereignisse.append((name, daten)))
    box.call("screenshot_page", {"url": "https://example.org/"})
    assert ("skip", {"url": "https://example.org/", "reason": "zu langsam"}) in ereignisse


def test_own_pictures_do_not_count_as_a_found_public_image(settings: Settings) -> None:
    from aquaticy.agent import Agent

    agent = Agent(settings, cache=None, toolbox=Toolbox(settings, cache=None))
    agent.visual_sources, agent.online, agent.mode = True, True, "normal"
    agent.toolbox.stats.visuals.append({"kind": "quanten", "media_id": "x"})
    assert agent._should_force_visual() is True
    agent.toolbox.stats.visuals.append({"kind": "public_visual", "url": "https://a.example"})
    assert agent._should_force_visual() is False


def test_a_visual_watch_needs_a_real_public_image(tmp_path: Path, monkeypatch) -> None:
    """Ein Screenshot der Seite ist kein geprueftes Bild -- die Beobachtung gilt nicht als
    erfuellt (vorher reichte, dass ueberhaupt etwas in visuals stand)."""
    from aquaticy import coworker_schedule as cs

    monkeypatch.setattr("aquaticy.metering.check", lambda s: None)
    job = cs.Job(id=1, question="Liegt Schnee?", rhythm="taeglich", hour=8, minute=0,
                 weekday=0, enabled=True, structured=False, created_at=0, next_run=0,
                 last_run=0, last_state="", last_chat="", kind="visual",
                 source_url="https://cam.example/")
    ziel = SimpleNamespace(db_path=tmp_path / "j.db", cache_ttl_hours=1, quota=None)

    class Agent:
        session_id = "s"

        def __init__(self, *a: Any, **k: Any) -> None:
            pass

        def ask(self, *a: Any, **k: Any) -> Any:
            return SimpleNamespace(answer="BEDINGUNG ERFÜLLT\nSchnee.", error="",
                                   stopped=False, guarded="", sources=[],
                                   visuals=[{"kind": "screenshot", "media_id": "m"}])

    zustand, _ = cs.run_job(job, ziel, agent_factory=Agent)
    assert zustand == "kein Bild gefunden"


def _fetcher(monkeypatch) -> Any:
    from aquaticy import netguard
    from aquaticy.fetch import Fetcher

    holer = Fetcher("aquaticy-test/0.1", timeout=5, delay_seconds=0, enable_browser=True)
    monkeypatch.setattr(netguard, "url_allowed", lambda url: True)
    monkeypatch.setattr(holer.robots, "allows", lambda url: True)
    monkeypatch.setattr("importlib.util.find_spec", lambda name, *a: object())
    return holer


def test_a_screenshot_does_not_follow_redirects_to_blocked_sites(monkeypatch) -> None:
    holer = _fetcher(monkeypatch)
    monkeypatch.setattr(holer, "_get_following",
                        lambda url: (SimpleNamespace(url=url), "blocked_by_list"))
    bild, grund = holer.screenshot("https://erlaubt.example/weiter")
    assert bild is None and "keine automatischen Abrufe" in grund


def test_a_redirect_inside_the_browser_is_checked_too(monkeypatch) -> None:
    holer = _fetcher(monkeypatch)
    gesperrt = sorted(holer.rules.known_blocking_domains)
    if not gesperrt:
        pytest.skip("keine Sperrliste")
    monkeypatch.setattr(holer, "_get_following", lambda url: (SimpleNamespace(url=url), ""))
    monkeypatch.setattr("aquaticy.browser.screenshot_page",
                        lambda *a, **k: (b"\xff\xd8bild", f"https://{gesperrt[0]}/x"))
    bild, grund = holer.screenshot("https://erlaubt.example/")
    assert bild is None and "keine automatischen Abrufe" in grund


def test_a_failed_screenshot_names_the_right_reason(monkeypatch) -> None:
    holer = _fetcher(monkeypatch)
    monkeypatch.setattr(holer, "_get_following", lambda url: (SimpleNamespace(url=url), ""))
    monkeypatch.setattr("aquaticy.browser.screenshot_page", lambda *a, **k: None)
    bild, grund = holer.screenshot("https://erlaubt.example/")
    assert bild is None and "Playwright" not in grund and "rechtzeitig" in grund
    monkeypatch.setattr("importlib.util.find_spec", lambda name, *a: None)
    assert "Playwright" in holer.screenshot("https://erlaubt.example/")[1]


def test_the_page_dedups_screenshots_by_picture_not_by_page() -> None:
    seite = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")
    teil = seite[seite.index('if (visual?.kind === "screenshot"){'):]
    teil = teil[:teil.index("return;\n    }")]
    assert "seen.has(shotId)" in teil and "seen.has(url)" not in teil


# -- Bilder ----------------------------------------------------------------------------------


def _png(breite: int, hoehe: int) -> bytes:
    puffer = io.BytesIO()
    Image.new("RGB", (breite, hoehe), (200, 30, 30)).save(puffer, format="PNG")
    return puffer.getvalue()


def test_any_pillow_error_becomes_a_clear_message(monkeypatch) -> None:
    from PIL import ImageFile

    from aquaticy import media

    echt = ImageFile.ImageFile.load
    aufrufe: list[int] = []

    def kaputt(self: Any) -> Any:
        aufrufe.append(1)
        if len(aufrufe) == 1:
            raise struct.error("unpack requires a buffer")
        return echt(self)

    monkeypatch.setattr(ImageFile.ImageFile, "load", kaputt)
    with pytest.raises(ValueError, match="kein lesbares Bild"):
        media.reencode_image(_png(10, 10))


def test_photos_keep_their_orientation_and_huge_pictures_shrink() -> None:
    from aquaticy import media

    puffer = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6  # um 90 Grad gedreht aufgenommen
    Image.new("RGB", (40, 20)).save(puffer, format="JPEG", exif=exif.tobytes())
    daten, _, breite, hoehe = media.reencode_image(puffer.getvalue())
    assert (breite, hoehe) == (20, 40) and Image.open(io.BytesIO(daten)).size == (20, 40)
    gross = media.reencode_image(_png(6000, 3000))
    assert max(Image.open(io.BytesIO(gross[0])).size) <= media.MAX_SEITE


# -- Texte, Terminal, Coworker, Verbund ------------------------------------------------------


def test_the_pairing_note_is_plain_language() -> None:
    seite = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")
    hinweis = seite[seite.index("Verbinde nur deine eigenen Server."):]
    hinweis = hinweis[:hinweis.index("</div>")]
    assert "X25519" not in hinweis and "ML-KEM" not in hinweis
    assert "Quantenrechnern" in hinweis


def test_the_terminal_does_not_promise_the_web_interface(settings: Settings) -> None:
    from rich.console import Console

    from aquaticy import media, render

    media_id = media.save_snapshot(settings.data_dir, _png(10, 10), "image/png")
    konsole = Console(file=io.StringIO(), width=120)
    render.print_visuals(konsole, [{"kind": "quanten", "media_id": media_id, "title": "x"}])
    text = konsole.file.getvalue()  # type: ignore[attr-defined]
    assert "Weboberfläche" not in text and "chafa" in text


def test_the_coworker_knows_its_real_vm_time_and_tools() -> None:
    from aquaticy import coworker

    cw = coworker.Coworker(id=1, name="Ava", avatar="", goal="Preise beobachten",
                           enabled=True, rules={}, notes="", created_at=0, next_wake=0,
                           wake_reason="", last_run=0, last_state="", runs=0, runs_day="",
                           runs_today=0, chat="")
    text = coworker.build_prompt(cw, messages=[], decisions=[], verbindungen=[], vm=True,
                                 vm_minuten=45)
    assert "45 Minuten" in text and "vm_show_image" in text


def test_the_ml_kem_hint_matches_the_package_floor(monkeypatch) -> None:
    from cryptography.hazmat.primitives.asymmetric import mlkem

    from aquaticy import cluster

    gezaehlt: list[int] = []

    echt = mlkem.MLKEM1024PrivateKey.generate
    monkeypatch.setattr(cluster, "_MLKEM_GEPRUEFT", [])
    monkeypatch.setattr(mlkem.MLKEM1024PrivateKey, "generate",
                        staticmethod(lambda: gezaehlt.append(1) or echt()))
    cluster.mlkem()
    cluster.mlkem()
    assert gezaehlt == [1], "die Probe laeuft einmal"
    quelle = (ROOT / "aquaticy" / "cluster.py").read_text(encoding="utf-8")
    assert "cryptography (ab 50)" in quelle and "(ab 47)" not in quelle


def test_no_code_line_is_longer_than_100_characters() -> None:
    """AGENTS.md: "Zeilen höchstens 100 Zeichen." ruff zaehlt Zeilen mit Pragma nicht mit."""
    zu_lang = []
    for ordner in ("aquaticy", "tests", "tools"):
        for datei in sorted((ROOT / ordner).glob("*.py")):
            for nummer, zeile in enumerate(datei.read_text(encoding="utf-8").splitlines(), 1):
                if len(zeile) > 100:
                    zu_lang.append(f"{ordner}/{datei.name}:{nummer} ({len(zeile)})")
    assert not zu_lang, zu_lang

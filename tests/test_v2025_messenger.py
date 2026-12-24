"""20.2.5: Messenger, Sprachnachrichten und Coworker (nur Aquaticy).

Jeder Test scheitert auf 20.2.4. Kein Test verbindet sich mit WhatsApp oder Signal.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import voice
from aquaticy.bridge import SIGNATURE, decide, to_chat_text
from aquaticy.coworker import CoworkerStore
from aquaticy.coworker_schedule import JobStore, next_time, price_condition_met, verified_offer_url
from tests.test_bridge import cfg

# -- Text fuer den Messenger ----------------------------------------------------------------------


@pytest.mark.parametrize(("antwort", "erwartet"), [
    ("2 * 3 * 4 = 24", "2 * 3 * 4 = 24"),
    ("a ** 2 + b ** 2", "a ** 2 + b ** 2"),
    ("#1 der Charts", "#1 der Charts"),
    ("#Bremen ist schön", "#Bremen ist schön"),
    ("**Wichtig:** *sehr* gut", "Wichtig: sehr gut"),
    ("## Titel\nText", "Titel\nText"),
])
def test_signs_that_are_no_markdown_stay(antwort: str, erwartet: str) -> None:
    assert to_chat_text(antwort) == f"{SIGNATURE} {erwartet}"


# -- Wem Aquaticy private Dienste zeigt -----------------------------------------------------------


def test_a_profile_name_on_signal_opens_no_private_services() -> None:
    konfig = cfg(wer="nummern", nummern=["Mama", "+49 151 23456789"])
    fremd = decide(konfig, "Mama", False, False, "signal")
    assert fremd.allow and not fremd.trusted
    # Gegenproben: die echte Nummer zaehlt, und WhatsApp zeigt fremde Namen mit einer Tilde.
    assert decide(konfig, "+49 151 23456789", False, False, "signal").trusted
    assert decide(konfig, "Mama", False, False, "whatsapp").trusted
    assert not decide(konfig, "~Mama", False, False, "whatsapp").allow


# -- Signal bleibt verbunden ----------------------------------------------------------------------


class Halt:
    """Wie threading.Event, aber ohne echte Wartezeit."""

    def __init__(self) -> None:
        self.an = False

    def is_set(self) -> bool:
        return self.an

    def set(self) -> None:
        self.an = True

    def clear(self) -> None:
        self.an = False

    def wait(self, timeout: float | None = None) -> bool:
        return self.an


def _signal(tmp_path: Path, dauer: float) -> tuple[Any, list[float]]:
    from aquaticy.messenger_native import SignalTransport

    uhr = [1000.0]
    signal = SignalTransport(tmp_path, lambda m: None, binary="signal-cli",
                             popen=lambda *a, **k: None, clock=lambda: uhr[0])
    signal.store.set("signal", "+4915100000000")
    signal._stopping = Halt()
    laeufe: list[float] = []

    def daemon(nummer: str) -> str:
        laeufe.append(uhr[0])
        uhr[0] += dauer
        if len(laeufe) >= 12:
            signal._stopping.set()
        return "weg"

    signal._daemon = daemon
    return signal, laeufe


def test_signal_reconnects_after_weeks_of_single_drops(tmp_path: Path) -> None:
    signal, laeufe = _signal(tmp_path, dauer=6 * 86400.0)
    signal._run()
    assert len(laeufe) == 12, "jeder Abbruch nach langer Zeit zaehlt als der erste"
    # Gegenprobe: Bricht es dauernd sofort ab, ist nach vier Versuchen Schluss.
    signal, laeufe = _signal(tmp_path, dauer=1.0)
    signal._run()
    assert len(laeufe) == 1 + signal.RESTARTS


# -- Sprachnachrichten ----------------------------------------------------------------------------


def _hoeren(monkeypatch: Any, tmp_path: Path, ergebnis: Any) -> None:
    (tmp_path / "voice-models").mkdir(exist_ok=True)
    monkeypatch.setattr(voice, "root", lambda: tmp_path)
    monkeypatch.setattr(voice, "enabled", lambda: True)

    def lauf(args: list[str], **kwargs: Any) -> Any:
        if isinstance(ergebnis, Exception):
            raise ergebnis
        return subprocess.CompletedProcess(args, 0, ergebnis, "")

    monkeypatch.setattr(subprocess, "run", lauf)


def test_a_long_voice_message_is_answered_with_the_reason(monkeypatch: Any,
                                                          tmp_path: Path) -> None:
    from aquaticy.bridge_native import NativeResponder

    _hoeren(monkeypatch, tmp_path, subprocess.CalledProcessError(
        1, "x", stderr=f"ValueError: {getattr(voice, 'LAENGER', '')}"))
    nachricht = SimpleNamespace(audio={"id": "a1"}, from_me=False, messenger="signal")
    transport = SimpleNamespace(voice_download=lambda msg: b"ton")
    responder = object.__new__(NativeResponder)
    antwort = responder._reply("", SimpleNamespace(selbst=True, group=False, trusted=True), {},
                               "k", nachricht, transport)
    assert "90 Sekunden" in antwort and "Versuch es gleich noch einmal" not in antwort
    _hoeren(monkeypatch, tmp_path, "  \n")
    antwort = responder._reply("", SimpleNamespace(selbst=True, group=False, trusted=True), {},
                               "k", nachricht, transport)
    assert "nichts verstanden" in antwort


@pytest.mark.parametrize(("text", "erwartet"), [
    ("The weather in Bremen is nice today and you can go outside.", "en"),
    ("Das Wetter in Bremen ist heute schön und du kannst rausgehen.", "de"),
    ("Le temps est très beau aujourd'hui et vous pouvez sortir.", "fr"),
])
def test_the_voice_fits_the_language(monkeypatch: Any, tmp_path: Path, text: str,
                                     erwartet: str) -> None:
    monkeypatch.setattr(voice, "enabled", lambda: True)
    monkeypatch.setattr(voice, "root", lambda: tmp_path)
    stimmen: list[str] = []

    def lauf(args: list[str], **kwargs: Any) -> Any:
        if args[0] == "espeak-ng":
            stimmen.append(args[args.index("-v") + 1])
        else:
            Path(args[-1]).write_bytes(b"ton")
        return subprocess.CompletedProcess(args, 0, b"RIFF", b"")

    monkeypatch.setattr(subprocess, "run", lauf)
    assert voice.synthesize(text) == b"ton"
    assert stimmen == [erwartet]


# -- Coworker: Preise und Zeitplan ----------------------------------------------------------------

EURO = [SimpleNamespace(price="450", currency="EUR")]


@pytest.mark.parametrize(("frage", "erfuellt"), [
    ("günstiger als 500 €", True), ("nicht mehr als 500 €", True), ("max. 500 €", True),
    ("Preis < 500 €", True), ("notify me when it is below €500", True), ("under 400 €", False),
    ("450 € oder weniger", True), ("440 € or less", False), ("unter 1,5 Tsd. €", True),
])
def test_price_limits_in_other_words(frage: str, erfuellt: bool) -> None:
    assert price_condition_met(frage, EURO) is erfuellt


@pytest.mark.parametrize(("frage", "erfuellt"), [
    ("wenn der Preis über 400 € steigt", True), ("mindestens 460 €", False), ("ab 450 €", True),
])
def test_rising_prices_count_too(frage: str, erfuellt: bool) -> None:
    assert price_condition_met(frage, EURO) is erfuellt


def test_another_currency_is_not_compared_with_euros() -> None:
    assert price_condition_met("unter 500 CHF", EURO) is None
    franken = [SimpleNamespace(price="480", currency="CHF")]
    assert price_condition_met("unter 500 Franken", [*EURO, *franken]) is True
    assert price_condition_met("unter 460 CHF", [*EURO, *franken]) is False


@pytest.mark.parametrize("satz", [
    "Angebot: **https://shop.de/x**", "Hier: `https://shop.de/x`", "Seite: _https://shop.de/x_",
    "https://shop.de/x!", "(siehe https://shop.de/x)", "Zum Shop: https://shop.de/x…",
])
def test_an_offer_address_counts_whatever_surrounds_it(satz: str) -> None:
    quellen = [{"url": "https://shop.de/x"}, {"url": "https://shop.de/a_(b)"}]
    assert verified_offer_url(satz, quellen).rstrip("_") == "https://shop.de/x"
    assert verified_offer_url("https://shop.de/a_(b)", quellen) == "https://shop.de/a_(b)"
    assert not verified_offer_url("https://shop.de/x und https://boese.de/y", quellen)


def test_a_scheduled_coworker_waits_for_its_time_after_switching_on(tmp_path: Path) -> None:
    jobs = JobStore(tmp_path / "a.sqlite3")
    job = jobs.add("Neues zur KI", rhythm="weekly", hour=8, minute=0, weekday=0)
    jobs.set_enabled(job.id, False)
    jobs.set_enabled(job.id, True)
    termin = jobs.get(job.id).next_run
    assert termin == next_time("weekly", 8, 0, 0) and termin > time.time()
    assert jobs.due() == []
    # Gegenprobe: Ein selbststaendiger Coworker arbeitet gleich weiter.
    store = CoworkerStore(tmp_path / "a.sqlite3")
    freier = store.add("Ava", "Beobachte die Nachrichten zu Bremen", plan="pro")
    store.set_enabled(freier.id, False)
    store.set_enabled(freier.id, True)
    assert store.get(freier.id).next_wake <= time.time() + 1


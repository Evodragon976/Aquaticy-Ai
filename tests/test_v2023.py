"""20.2.3: Fehler- und Sicherheitssuche.

- Adressen mit ungueltigem Port (":99999", ":abc") warfen ValueError statt abgelehnt zu werden:
  in Feeds fiel die ganze Quelle aus, im Chat antworteten Standard und Max nur "Da ist bei mir
  gerade etwas schiefgegangen".
- "ersetze X durch Y in: ..." machte aus 20 KB Anfrage eine Antwort mit 75 MB; bei 200 KB
  dauerte schon das Zusammensetzen fast eine Minute.
- Die Mail-Erkennung (Schutz privater Angaben, "finde E-Mails") war bei einem langen Wort
  ohne "@" quadratisch: 80.000 Zeichen kosteten 16 Sekunden.
"""

from __future__ import annotations

import io
import time
from contextlib import redirect_stdout
from datetime import UTC, datetime
from typing import Any

import pytest

from aquaticy import llamacpp, max_antwort, nachrichten, netguard, schreiber, texttools
from tests.test_artikel_142 import _ORIGINAL_HOLEN, LINK, _abrufe, _Antwort

JETZT = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
KAPUTT = ["https://www.faz.net:99999/x.html", "https://www.faz.net:abc/x.html",
          "https://www.faz.net:-1/x.html"]


def _frag(frage: str, name: str = "Max") -> tuple[str, str]:
    puffer = io.StringIO()
    with redirect_stdout(puffer):
        antwort = max_antwort.antwort(frage, [], name=name, jetzt=JETZT, holen=lambda u: None,
                                      meldungen=lambda s: {"meldungen": []},
                                      suche=lambda q: [], seite=lambda u: ("", ""))
    return antwort, puffer.getvalue()


# -- Ungueltige Ports ---------------------------------------------------------------------------

@pytest.mark.parametrize("adresse", KAPUTT)
def test_a_feed_link_with_a_broken_port_is_refused(adresse: str) -> None:
    assert nachrichten._https_auf(adresse, nachrichten.LINK_HOSTS["faz"]) == ""
    assert nachrichten.quelle_zu_link(adresse) == ""


def test_one_broken_link_does_not_take_down_the_source() -> None:
    gut = nachrichten._meldung("faz", "de", "Gut", "", LINK, "", "", "")
    kaputt = nachrichten._meldung("faz", "de", "Kaputt", "", KAPUTT[0], "", "", "")
    assert gut is not None and kaputt is None


@pytest.mark.parametrize("adresse", [*KAPUTT, "https://example.org:99999/"])
def test_reading_a_page_with_a_broken_port_says_nothing(adresse: str) -> None:
    assert schreiber.seite_lesen(adresse) == ("", "")


@pytest.mark.parametrize("ziel", ["https://www.faz.net:99999/x", "https://www.faz.net:abc/x",
                                  "https://[::1/x"])
def test_a_broken_redirect_is_refused(monkeypatch: pytest.MonkeyPatch, ziel: str) -> None:
    gerufen = _abrufe(monkeypatch, {LINK: _Antwort(302, ziel)})
    assert _ORIGINAL_HOLEN(LINK, weiterleiten=False, hosts=nachrichten.LINK_HOSTS["faz"]) == ""
    assert gerufen == [LINK]


@pytest.mark.parametrize("name", ["Standard", "Max"])
def test_the_chat_does_not_break_on_a_broken_port(name: str) -> None:
    for frage in ("Fasse https://www.faz.net:99999/x.html zusammen",
                  "Fasse https://example.org:99999/ zusammen"):
        antwort, log = _frag(frage, name)
        assert "schiefgegangen" not in antwort
        assert "ValueError" not in log


def test_llama_download_refuses_a_broken_port(tmp_path) -> None:
    asset = {"digest": "sha256:" + "0" * 64, "size": 10,
             "browser_download_url": "https://github.com:99999/x.zip"}
    with pytest.raises(llamacpp.LlamaError):
        llamacpp.download(asset, tmp_path / "x.zip", http=None)  # type: ignore[arg-type]


# -- Ersetzen ohne Speicher zu sprengen -----------------------------------------------------------

def test_replacing_cannot_blow_up_the_answer() -> None:
    frage = "ersetze a durch " + "b" * 900 + " in: " + "a" * 15000  # vorher 13,5 MB Antwort
    antwort = texttools.bearbeiten(frage, "", False)
    assert len(antwort) < 1000 and "zu lang" in antwort
    englisch = texttools.bearbeiten(frage.replace("ersetze", "replace").replace("durch", "with"),
                                    "", True)
    assert len(englisch) < 1000 and "too long" in englisch


def test_normal_replacing_still_works() -> None:
    antwort = texttools.bearbeiten("ersetze Hund durch Katze in: Der Hund bellt. Hund!", "", False)
    assert "Der Katze bellt. Katze!" in antwort and "(2×)" in antwort


def test_the_largest_replacement_is_refused_quickly() -> None:
    start = time.monotonic()
    antwort, _ = _frag("ersetze a durch " + "b" * 99_000 + " in: " + "a" * 99_000)
    assert time.monotonic() - start < 3, "vorher fast eine Minute"
    assert len(antwort) < 2000


# -- Mail-Erkennung linear ------------------------------------------------------------------------

def test_a_long_word_without_at_is_fast() -> None:
    start = time.monotonic()
    _frag("kannst du " + "x" * 80_000)
    assert time.monotonic() - start < 3, "vorher 16 Sekunden"
    start = time.monotonic()
    texttools.bearbeiten("finde alle e-mails: " + "x" * 80_000, "", False)
    assert time.monotonic() - start < 1


@pytest.mark.parametrize("text", ["schreib an a.b+c@x.de", "x a-foo+bar@ex.co.uk y",
                                  "mail@beispiel.de", "(info@firma.com)"])
def test_mail_addresses_are_still_found(text: str) -> None:
    assert max_antwort._PRIVAT.search(text)
    antwort = texttools.bearbeiten(f"finde alle e-mails: {text}", "", False)
    assert "@" in antwort and "(1)" in antwort


def test_suche_does_not_send_private_mail(monkeypatch: pytest.MonkeyPatch) -> None:
    gesucht: list[Any] = []
    puffer = io.StringIO()
    with redirect_stdout(puffer):
        max_antwort.antwort("Wer ist max.muster@example.org?", [], name="Max", jetzt=JETZT,
                            holen=lambda u: None, meldungen=lambda s: {"meldungen": []},
                            suche=lambda q: gesucht.append(q) or [],
                            seite=lambda u: ("", ""))
    assert not any("@" in str(q) for q in gesucht)


def test_netguard_is_untouched() -> None:
    # Die Fixes aendern keine Schranke: netguard wird weiter fuer jeden Abruf benutzt.
    import inspect

    assert "netguard.get" in inspect.getsource(_ORIGINAL_HOLEN)
    assert netguard.guarded_client

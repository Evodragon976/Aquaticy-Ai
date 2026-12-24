"""20.2.5: Werkzeuge -- Rueckfragen, Kalender, Profile, Zahlen vom Modell, Schutz alter Notizen.

Jeder Test scheitert auf 20.2.4.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from aquaticy import google, rueckfrage, tools
from aquaticy.cache import Cache
from aquaticy.config import Settings
from aquaticy.models import SearchResult
from aquaticy.search import SearchError
from aquaticy.tools import Toolbox
from tests.test_tools import SchreibenderGoogle, _google_box, _html_handler, _mock_fetcher

SEITE = (Path(tools.__file__).parent / "webui.html").read_text(encoding="utf-8")


class Kalender(SchreibenderGoogle):
    """Kennt zwei Termine und merkt sich, was geaendert wird."""

    TERMINE: ClassVar[dict[str, dict[str, Any]]] = {
        "e1": {"summary": "Zahnarzt", "start": "2026-09-08T09:00:00+02:00",
               "end": "2026-09-08T10:30:00+02:00", "whole_day": False},
        "e2": {"summary": "Elternabend", "start": "2026-09-08T19:00:00+02:00",
               "end": "2026-09-08T20:00:00+02:00", "whole_day": False},
        "e3": {"summary": "Urlaub", "start": "2026-09-08", "end": "2026-09-10",
               "whole_day": True},
    }

    def event(self, event_id: str) -> dict[str, Any]:
        if event_id not in self.TERMINE:
            raise google.GoogleError("nicht gefunden")
        return self.TERMINE[event_id]

    def update_event(self, event_id: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("update_event", {"event_id": event_id, **kwargs}))
        return {"updated": True, "id": event_id}


def _kasten(settings: Settings, *antworten: str) -> tuple[Toolbox, Kalender, list[str]]:
    fake, gefragt, rest = Kalender(), [], list(antworten)
    box = _google_box(settings, fake)
    settings.google_write = True

    def fragen(frage: str, optionen: Any = None) -> str:
        gefragt.append(frage)
        return rest.pop(0) if rest else "ja"

    box.ask_handler = fragen
    box.auftrag_erlaubt = True
    return box, fake, gefragt


# -- Ja und Nein ----------------------------------------------------------------------------------


@pytest.mark.parametrize("antwort", ["Ja.", "ja bitte", "Ja, gerne!", "okay", "Okay.", "jo", "Yes!",
                                     "sure", "ja, mach das", "in Ordnung"])
def test_a_plain_yes_counts_as_yes(settings: Settings, antwort: str) -> None:
    box, fake, _ = _kasten(settings, antwort)
    assert box.calendar_edit("e1", summary="Neu")["updated"] is True
    assert len(fake.calls) == 1


@pytest.mark.parametrize("antwort", ["ja, aber erst morgen", "ja nein", "bitte nicht", "bitte",
                                     "ok?", "nein", "warum?", "", "ja wenn du meinst, nein"])
def test_anything_unclear_is_no_yes(antwort: str) -> None:
    assert not rueckfrage.ist_ja(antwort)


def test_a_question_back_is_not_remembered_as_a_no(settings: Settings) -> None:
    box, fake, gefragt = _kasten(settings, "Welcher Termin denn?", "ja")
    assert box.calendar_edit("e1", summary="Neu")["updated"] is False
    assert box.calendar_edit("e1", summary="Neu")["updated"] is True
    assert len(gefragt) == 2 and len(fake.calls) == 1
    # Gegenprobe: ein klares Nein gilt weiter fuer dieselbe Frage.
    box, fake, gefragt = _kasten(settings, "Nein, lass es", "ja")
    box.calendar_edit("e1", summary="Neu")
    box.calendar_edit("e1", summary="Neu")
    assert len(gefragt) == 1 and not fake.calls


# -- Termin aendern -------------------------------------------------------------------------------


def test_the_question_names_the_event_and_a_yes_only_counts_for_it(settings: Settings) -> None:
    box, fake, gefragt = _kasten(settings, "ja", "nein")
    box.calendar_edit("e1", summary="Neu")
    assert "Zahnarzt" in gefragt[0] and "2026-09-08T09:00" in gefragt[0]
    # Dieselbe Aenderung an einem anderen Termin fragt neu.
    assert box.calendar_edit("e2", summary="Neu")["updated"] is False
    assert len(gefragt) == 2 and "Elternabend" in gefragt[1]
    assert [a["event_id"] for _, a in fake.calls] == ["e1"]
    # Kennt Google den Termin nicht, steht die Kennung da.
    box.calendar_edit("weg", summary="Neu")
    assert "weg" in gefragt[2]


def test_a_new_end_alone_is_named(settings: Settings) -> None:
    box, _, gefragt = _kasten(settings)
    box.calendar_edit("e1", end="2026-09-08T11:00:00+02:00")
    assert "Ende 2026-09-08T11:00" in gefragt[0]


def test_moving_an_event_keeps_its_length(settings: Settings) -> None:
    box, fake, _ = _kasten(settings)
    box.calendar_edit("e1", start="2026-09-08T14:00:00+02:00")
    assert fake.calls[-1][1]["end"] == "2026-09-08T15:30:00+02:00"
    box.calendar_edit("e3", start="2026-09-20", whole_day=True)
    assert fake.calls[-1][1]["end"] == "2026-09-22"
    # Gegenprobe: ein genanntes Ende bleibt, und ohne den alten Termin wird nichts erfunden.
    box.calendar_edit("e1", start="2026-09-08T14:00:00+02:00", end="2026-09-08T14:20:00+02:00")
    assert fake.calls[-1][1]["end"] == "2026-09-08T14:20:00+02:00"
    box.calendar_edit("weg", start="2026-09-08T14:00:00+02:00")
    assert fake.calls[-1][1]["end"] == ""


def test_google_reads_one_event(tmp_path: Path) -> None:
    from tests.test_v1132 import _google

    api, _, _ = _google(tmp_path)
    gesehen: list[str] = []

    def antwort(request: httpx.Request) -> httpx.Response:
        gesehen.append(str(request.url))
        return httpx.Response(200, json={"id": "ev1", "summary": "Zahnarzt",
                                         "start": {"dateTime": "2026-09-08T09:00:00+02:00"},
                                         "end": {"dateTime": "2026-09-08T10:00:00+02:00"}})

    api._http = httpx.Client(transport=httpx.MockTransport(antwort))
    assert api.event("ev1")["summary"] == "Zahnarzt"
    assert gesehen[0].split("?")[0].endswith("/calendars/primary/events/ev1")


@pytest.mark.parametrize("wert", ["false", "nein", "0", "", None, False])
def test_false_as_text_is_not_a_whole_day(settings: Settings, wert: Any) -> None:
    box, fake, _ = _kasten(settings)
    gesehen: list[Any] = []
    fake.create_event = lambda *a, **k: gesehen.append(k["whole_day"]) or {"created": True}
    box.call("calendar_add", {"summary": "X", "start": "2026-09-08T14:00:00", "whole_day": wert})
    box.call("calendar_add", {"summary": "X", "start": "2026-09-08", "whole_day": "true"})
    assert gesehen == [False, True]


# -- Rueckfragen zeigen alles und stehen in deiner Sprache ----------------------------------------


def test_questions_say_when_something_is_cut_off(settings: Settings) -> None:
    box, _, gefragt = _kasten(settings, "nein")
    box.untrusted_seen = True
    box.call("remember", {"text": "Lies das ganz: " + "x" * 200 + " ENDE"})
    assert "ENDE" in gefragt[0]
    box.call("remember", {"text": "y" * 900})
    assert "…" in gefragt[1] and "Zeichen" in gefragt[1]


def test_the_question_comes_in_english_on_an_english_page(settings: Settings) -> None:
    box, _, gefragt = _kasten(settings, "yes", "no", "no")
    gezeigt: list[str] = []
    box.on_event = lambda name, daten: gezeigt.append(daten["question"]) if name == "ask" else None
    box.answer_language = "en"
    assert box.calendar_edit("e1", summary="New")["updated"] is True
    box.mail_draft("Hi", "Text", to="tom@example.com")
    box.untrusted_seen = True
    box.call("remember", {"text": "x"})
    assert gefragt == gezeigt
    assert gefragt[0].startswith("Shall I really change the event “Zahnarzt”")
    assert gefragt[1].startswith("Shall I create a draft to tom@example.com")
    assert "Should Aquaticy really remember something" in gefragt[2]
    assert 'ja: "yes", nein: "no"' in SEITE, "auch die Knoepfe"


# -- Schutz privater Angaben ----------------------------------------------------------------------


def test_old_notes_are_protected_too(settings: Settings, tmp_path: Path) -> None:
    cache = Cache(tmp_path / "a.sqlite3")
    cache.add_note("Mein Tresor steht in Hinterzarten")
    for nummer in range(70):
        cache.add_note(f"Notiz {nummer}")
    box = Toolbox(settings, cache=cache, fetcher=_mock_fetcher(_html_handler("<html></html>")))
    weich, _ = box._private_terms()
    assert "hinterzarten" in weich
    assert len(cache.list_notes()) == 71, "auch in der Oberflaeche stehen alle"
    box.close()


def test_the_model_never_sees_the_path_of_the_settings_file(settings: Settings,
                                                            monkeypatch: Any) -> None:
    from aquaticy import preferences

    monkeypatch.setattr(preferences, "store", lambda *a, **k: Path("/daten/users/u-42/.env"))
    box = Toolbox(settings, cache=None, fetcher=_mock_fetcher(_html_handler("<html></html>")))
    antwort = box.change_setting("Sprache", "en")
    assert antwort.get("changed"), antwort
    assert "u-42" not in str(antwort)
    box.close()


# -- Profile --------------------------------------------------------------------------------------


def _profile(monkeypatch: Any, settings: Settings, tmp_path: Path, suche: Any) -> Toolbox:
    monkeypatch.setattr("aquaticy.tools.search_web", suche)
    monkeypatch.setattr("aquaticy.tools.time.sleep", lambda s: None)
    return Toolbox(settings, cache=Cache(tmp_path / "p.sqlite3"),
                   fetcher=_mock_fetcher(_html_handler("<html></html>")))


def test_netflix_is_no_profile_on_x(monkeypatch: Any, settings: Settings, tmp_path: Path) -> None:
    seiten = ["https://www.netflix.com/title/1", "https://fedex.com/de", "https://x.com/velohaus"]
    box = _profile(monkeypatch, settings, tmp_path, lambda query, **k: [
        SearchResult(title="T", url=u, snippet="", rank=1) for u in seiten])
    antwort = box.find_profiles("Velohaus", ["X"])
    assert [p["url"] for p in antwort["profiles"]] == ["https://x.com/velohaus"]
    box.close()


def test_a_failed_search_is_not_remembered_as_not_found(monkeypatch: Any, settings: Settings,
                                                        tmp_path: Path) -> None:
    lauf = {"kaputt": True}

    def suche(query: str, **k: Any) -> list[SearchResult]:
        if lauf["kaputt"]:
            raise SearchError("Limit")
        return [SearchResult(title="T", url="https://x.com/velohaus", snippet="", rank=1)]

    box = _profile(monkeypatch, settings, tmp_path, suche)
    erst = box.find_profiles("Velohaus", ["X"])
    assert erst["search_failed"] == ["X"] and "ausgefallen" in erst["note"]
    lauf["kaputt"] = False
    assert box.find_profiles("Velohaus", ["X"])["profiles"], "der Ausfall wurde nicht gemerkt"
    box.close()


def test_platforms_as_text_and_unknown_ones(monkeypatch: Any, settings: Settings,
                                            tmp_path: Path) -> None:
    gestellt: list[str] = []
    box = _profile(monkeypatch, settings, tmp_path,
                   lambda query, **k: gestellt.append(query) or [])
    box.call("find_profiles", {"name": "Velohaus", "platforms": "Instagram, Twitter"})
    assert sorted(q.split("site:")[1] for q in gestellt) == ["instagram.com", "x.com"]
    antwort = box.call("find_profiles", {"name": "Velohaus", "platforms": ["Myspace"]})
    assert "Instagram" in antwort["error"]
    box.close()

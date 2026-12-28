"""20.2.5: weitere behobene Fehler, gleich in Aquaticy, Aquaticy-Server und Aquaticy News.

Jeder Test scheitert auf der Fassung davor, Gegenproben sind so benannt.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from aquaticy import config, queries, search, secure_knowledge
from aquaticy.cache import Cache

# -- Sicherheitswissen: Fuellwoerter und halbe Woerter sind keine Treffer -------------------------


@pytest.mark.parametrize("frage", ["Ist Port 443 gefährlich?", "Mein Fernseher ist langsam",
                                   "What is this service on my network?"])
def test_filler_words_never_name_malware(frage: str) -> None:
    assert secure_knowledge.lookup(frage)["results"] == []


@pytest.mark.parametrize("frage,erster", [
    ("Was macht ein Krypto-Miner?", "Krypto-Miner (XMRig und andere)"),
    ("Was ist ein RAT?", "DarkComet-RAT"), ("Ist Memcached offen?", "Memcached"),
    ("What is ransomware?", "Erpressersoftware (Ransomware)"), ("SMB", "SMB (Windows-Freigabe)"),
])
def test_the_entry_with_the_word_in_its_name_comes_first(frage: str, erster: str) -> None:
    namen = [str(eintrag.get("name")) for eintrag in secure_knowledge.lookup(frage)["results"]]
    assert namen[0] == erster
    assert erster != "DarkComet-RAT" or not any("Stratum" in name for name in namen)


def test_counterpart_ports_and_keywords_are_still_found() -> None:
    assert secure_knowledge.lookup("was ist der Port 23")["results"][0]["name"] == "Telnet"
    assert len(secure_knowledge.lookup("Passwort", limit=20)["results"]) > 8


# -- Verlauf: lange Chats vollstaendig, Suche ueber Zeilenumbrueche -------------------------------


def test_long_chats_open_and_export_from_the_first_question(tmp_path: Path) -> None:
    cache = Cache(tmp_path / "a.sqlite3")
    for nummer in range(130):
        cache.add_history("lang", f"Frage {nummer}", f"Antwort {nummer}")
    verlauf = cache.chat_history("lang")
    assert [verlauf[0].question, verlauf[-1].question] == ["Frage 0", "Frage 129"]
    assert len(verlauf) == 130


def test_the_model_still_gets_only_the_last_hundred(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from aquaticy import web

    bekommen: list[Any] = []
    agent = SimpleNamespace(resume=lambda chat, turns, untrusted=False: bekommen.extend(turns))
    web._resume(agent, "x", [SimpleNamespace(question=f"F{i}", answer="A", meta={})
                             for i in range(130)], False)
    assert len(bekommen) == 100 and bekommen[-1][0] == "F129"


def test_the_chat_search_ignores_line_breaks(tmp_path: Path) -> None:
    cache = Cache(tmp_path / "a.sqlite3")
    cache.add_history("a", "Der neue Mietvertrag\nläuft  bald aus", "Prüfe die\nKündigungsfrist.")
    for suche in ("Mietvertrag läuft", "läuft bald", "die Kündigungsfrist"):
        assert [chat["session_id"] for chat in cache.search_chats(suche)] == ["a"]
    assert cache.search_chats("Mietvertrag aus") == [], "Gegenprobe"


# -- Suche ----------------------------------------------------------------------------------------


def test_ads_are_no_search_results() -> None:
    seite = ('<div class="result result--ad"><a class="result__a" href="https://duckduckgo.com/'
             'y.js?ad_domain=shop.example&amp;ad_provider=x">Jetzt kaufen</a></div>'
             '<div class="result"><a class="result__a" href="//duckduckgo.com/l/?uddg='
             'https%3A%2F%2Fecht.example%2F">Echt</a><a class="result__snippet">Text</a></div>')
    leser = search._DuckDuckGoHTML()
    leser.feed(seite)
    assert [treffer["url"] for treffer in leser.results] == ["https://echt.example/"]


def test_an_empty_result_list_is_not_kept_for_a_day(settings: Any,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy import tools
    from aquaticy.models import SearchResult

    antworten = [[], [SearchResult(title="Da", url="https://a.example/", snippet="x")]]
    monkeypatch.setattr(tools, "search_web", lambda *a, **kw: antworten[0])
    settings.search_variants = 1
    kasten = tools.Toolbox(settings, cache=Cache(settings.db_path))
    assert kasten.web_search("Bremer Stadtmusikanten")["results"] == []
    del antworten[0]
    assert len(kasten.web_search("Bremer Stadtmusikanten")["results"]) == 1
    antworten[0] = []
    assert kasten.web_search("Bremer Stadtmusikanten").get("cached"), "Gegenprobe: Treffer schon"


# -- .env aus Windows -----------------------------------------------------------------------------


@pytest.mark.parametrize("art", ["cp1252", "utf-16", "utf-8-sig"])
def test_an_env_file_saved_by_windows_does_not_stop_the_start(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, art: str) -> None:
    datei = tmp_path / ".env"
    datei.write_bytes("AQUATICY_LOCATION=Köln\r\nAQUATICY_COUNTRY=de\r\n".encode(art))
    assert config.read_env_file(datei) == {"AQUATICY_LOCATION": "Köln", "AQUATICY_COUNTRY": "de"}
    monkeypatch.delenv("AQUATICY_LOCATION", raising=False)
    monkeypatch.setenv("AQUATICY_COUNTRY", "at")
    config.load_env(datei)
    assert os.environ.pop("AQUATICY_LOCATION") == "Köln" and os.environ["AQUATICY_COUNTRY"] == "at"
    config.write_env_file({"AQUATICY_LANG": "en"}, datei)
    assert config.read_env_file(datei)["AQUATICY_LOCATION"] == "Köln"
    assert "Köln".encode() in datei.read_bytes(), "danach ist es UTF-8"


# -- Suchanfragen: Verneinung und Ort -------------------------------------------------------------


@pytest.mark.parametrize("frage,stichworte", [
    ("Rezept für Apfelkuchen ohne Ei", "Rezept Apfelkuchen ohne Ei"),
    ("Welches Handy ohne Vertrag?", "Handy ohne Vertrag"),
    ("Warum startet mein PC nicht?", "startet PC nicht"),
    ("Which phone without contract?", "phone without contract")])
def test_a_negation_stays_in_the_search(frage: str, stichworte: str) -> None:
    assert queries.keywords(frage) == stichworte


@pytest.mark.parametrize("ort,name", [
    ("Frankfurt an der Oder", "Frankfurt an der Oder"),
    ("Neustadt an der Weinstraße, Deutschland", "Neustadt an der Weinstraße"),
    ("Rothenburg ob der Tauber", "Rothenburg ob der Tauber"),
    ("Musterstraße 12, 28195 Bremen", "Bremen"), ("Goethestr. 5a, Köln", "Köln"),
    ("Unter den Linden 1, 10117 Berlin", "Berlin"), ("D-28195 Bremen", "Bremen")])
def test_the_search_gets_the_whole_name_of_the_town(ort: str, name: str) -> None:
    assert queries.place_of(ort) == name
    assert queries.with_place("Pizzeria", ort) == f"Pizzeria {name}"


@pytest.mark.parametrize("ort,name", [
    ("Bremen, Deutschland", "Bremen"), ("28195 Bremen", "Bremen"), ("", ""),
    ("New York City, USA", "New York City"), ("Zürich 8001, Schweiz", "Zürich")])
def test_counterpart_ordinary_places_stay_as_they_were(ort: str, name: str) -> None:
    assert queries.place_of(ort) == name

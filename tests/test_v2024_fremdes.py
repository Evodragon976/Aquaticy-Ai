"""20.2.4: Fremde Daten in schlechtem Zustand -- Mails, Kalender, Nachrichten, Seiten.

Jeder Fall hier liess vorher etwas Groesseres scheitern: Eine kaputte Mail die ganze Suche.
"""

from __future__ import annotations

import base64
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from aquaticy import (
    export,
    extract,
    fetch,
    google,
    local_model,
    max_antwort,
    nachrichten,
    netguard,
    places,
    queries,
    schreiber,
    webview,
    zeichensatz,
    zeit,
)
from aquaticy.models import PageResult

_ECHT_HOLEN = schreiber._html_holen  # vor der Sperre aus tests/conftest.py


def _b64(text: str, alphabet: str = "utf-8") -> str:
    return base64.urlsafe_b64encode(text.encode(alphabet)).decode().rstrip("=")


class _Postfach(google.Google):
    """Drei Mails, die mittlere ist kaputt."""

    KOEPFE = ("=?utf-8?B?UmVjaG51bmc=?=", "=?utf-8?B?R2V3aW5uIGbDvHIgZGlja?=",
              "Termin am Montag")

    def __init__(self) -> None:
        pass

    def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        if url.endswith("/messages"):
            return {"messages": [{"id": str(n)} for n in range(3)]}
        kopf = self.KOEPFE[int(url.rsplit("/", 1)[1])]
        return {"payload": {"headers": [{"name": "Subject", "value": kopf}]}}


def test_one_broken_subject_does_not_stop_the_mail_search() -> None:
    betreffe = [m["subject"] for m in _Postfach().search_mail("neu")]
    assert betreffe == ["Rechnung", "Gewinn für dic", "Termin am Montag"]


@pytest.mark.parametrize(("kopf", "text"), [
    ("=?utf-8?B?a?=", ""), ("Rechnung =?utf-8?B?SGFsb?= Ende", "Rechnung Hal Ende"),
    ("=?x-unbekannt?B?SGFsbG8=?=", "Hallo"), ("=?utf-8?Q?Gr=C3=BC=C3=9Fe?=", "Grüße"),
    ("Ganz normal", "Ganz normal"), ("=?undefined?B?SGFsbG8=?=", "Hallo"),
])
def test_broken_mail_headers_are_read_as_far_as_possible(kopf: str, text: str) -> None:
    assert google._header_text(kopf) == text


@pytest.mark.parametrize("alphabet", ["undefined", "a\x00b", "idna", "x-unbekannt", "utf-8"])
def test_a_strange_alphabet_never_hides_the_text_of_a_mail(alphabet: str) -> None:
    """Mit ``charset=undefined`` hiess es, die Mail habe keinen Text."""
    teil = {"mimeType": "text/plain", "body": {"data": _b64("Hallo Welt, bis morgen.")},
            "headers": [{"name": "Content-Type", "value": f"text/plain; charset={alphabet}"}]}
    assert google._body_text(teil) == "Hallo Welt, bis morgen."


# -- Zeichensatz -------------------------------------------------------------------------------

SATZ = "Die Straße in München ist schön und führt über Österreich nach Süden. "


def _seite(kopf: str = "", titel: str = "Reise") -> str:
    return (f"<html><head>{kopf}<title>{titel}</title></head><body><article><h1>{titel}</h1><p>"
            + SATZ * 12 + "</p></article></body></html>")


def _netz(monkeypatch: pytest.MonkeyPatch, inhalt: bytes, art: str) -> httpx.Client:
    """Jede Adresse liefert *inhalt* -- ohne echtes Netz."""
    monkeypatch.setattr(netguard, "url_check", lambda url: ("", False))
    monkeypatch.setattr(netguard, "check_url", lambda url: None)
    return httpx.Client(transport=httpx.MockTransport(
        lambda _: httpx.Response(200, headers={"content-type": art}, content=inhalt)))


def _holen(monkeypatch: pytest.MonkeyPatch, inhalt: bytes, art: str,
           url: str = "https://www.example.org/seite") -> PageResult:
    leser = fetch.Fetcher("Aquaticy/1", delay_seconds=0, respect_robots=False,
                          enable_browser=False)
    leser._client = _netz(monkeypatch, inhalt, art)
    return leser.fetch(url)


ALTE_SEITEN = [
    (_seite('<meta charset="iso-8859-1">').encode("latin-1"), "text/html"),
    (_seite('<meta http-equiv="Content-Type" content="text/html; charset=windows-1252">')
     .encode("cp1252"), "text/html"),
    (('<?xml version="1.0" encoding="ISO-8859-15"?>' + _seite()).encode("iso8859-15"),
     "application/xhtml+xml"),
    (_seite().encode("latin-1"), "text/html"),
    (_seite().encode("latin-1"), "text/html; charset=ISO-8859-1"),
    (_seite().encode("utf-16"), "text/html"),
]


@pytest.mark.parametrize(("inhalt", "art"), ALTE_SEITEN, ids=[
    "meta", "http-equiv", "xml", "ohne-angabe", "kopfzeile", "utf-16"])
def test_old_pages_keep_their_umlauts(inhalt: bytes, art: str,
                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """Den Zeichensatz nennen viele Seiten nur in der Seite selbst: "M?nchen" statt "München"."""
    seite = _holen(monkeypatch, inhalt, art)
    assert "Die Straße in München ist schön" in seite.text and "\ufffd" not in seite.text
    client = _netz(monkeypatch, inhalt, art)
    monkeypatch.setattr(netguard, "guarded_client", lambda **_: client)
    assert "Straße in München" in _ECHT_HOLEN("https://www.example.org/seite", weiterleiten=True)


def test_one_broken_byte_does_not_change_the_alphabet_of_a_page(
        monkeypatch: pytest.MonkeyPatch) -> None:
    inhalt = _seite().encode().replace(b"</p>", b" Ende\xff</p>")
    assert "Straße in München" in _holen(monkeypatch, inhalt, "text/html").text


def test_a_feed_in_latin_1_keeps_its_umlauts(monkeypatch: pytest.MonkeyPatch) -> None:
    feed = ('<?xml version="1.0" encoding="ISO-8859-1"?><rss><channel><item>'
            "<title>Müller gewinnt für München</title><link>https://www.faz.net/a</link>"
            "</item></channel></rss>").encode("latin-1")
    client = _netz(monkeypatch, feed, "text/xml")
    meldungen = nachrichten._eine_quelle(client, "faz", "de", "https://www.faz.net/rss/aktuell/")
    assert [m.titel for m in meldungen] == ["Müller gewinnt für München"]


def test_a_mail_cannot_pick_an_alphabet_that_stops_the_server() -> None:
    """``charset=punycode`` rechnet quadratisch: 600 KB hielten den Server 9 Sekunden an."""
    daten = base64.urlsafe_b64encode(b"a" * 300_000 + b"-" + b"b9" * 150_000).decode()
    teil = {"mimeType": "text/html", "body": {"data": daten},
            "headers": [{"name": "Content-Type", "value": "text/html; charset=punycode"}]}
    beginn = time.perf_counter()
    assert google._body_text(teil).startswith("aaaa")
    assert time.perf_counter() - beginn < 3
    for name in ("punycode", "unicode_escape", "idna", "zlib", "undefined", "", "a\x00b"):
        assert zeichensatz.alphabet(name) == ""


# -- Seiten, die keine normale HTML-Seite sind ---------------------------------------------------

def test_a_page_whose_address_ends_with_pdf_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wikipedia und GitHub zeigen unter ".../Bericht.pdf" eine normale Seite."""
    seite = _holen(monkeypatch, _seite(titel="Datei Bericht").encode(), "text/html; charset=utf-8",
                   "https://de.example.org/wiki/Datei:Bericht.pdf")
    assert seite.ok and seite.title == "Datei Bericht" and "München" in seite.text


def test_plain_text_keeps_everything_in_angle_brackets(monkeypatch: pytest.MonkeyPatch) -> None:
    quelltext = ("#include <stdio.h>\n#include <stdlib.h>\n\n/* Fragen an <hilfe@example.org> */\n"
                 "std::vector<int> werte;\n\nif (a < b && c > d) { printf(\"kleiner\"); }\n" * 4)
    seite = _holen(monkeypatch, quelltext.encode(), "text/plain; charset=utf-8",
                   "https://raw.example.org/projekt/haupt%20datei.c")
    assert seite.ok and seite.text == quelltext.strip() and seite.title == "haupt datei.c"


@pytest.mark.parametrize(("html", "angaben"), [
    ("<table><tr><td>Breite</td><td><b>60</b> cm</td></tr></table>", {"Breite": "60 cm"}),
    ("<table><tr><td>Speicher</td><td>16 GB<br>DDR5</td></tr></table>",
     {"Speicher": "16 GB DDR5"}),
    ("<dl><dt>Farbe</dt><dd><p>Rot</p><p>Blau</p></dd></dl>", {"Farbe": "Rot Blau"}),
    ("<table><tr><td>Fläche</td><td>12 m<sup>2</sup></td></tr></table>", {"Fläche": "12 m2"}),
])
def test_words_in_a_product_table_stay_apart(html: str, angaben: dict[str, str]) -> None:
    seite = ('<div itemscope itemtype="https://schema.org/Product"><h1 itemprop="name">Bosch '
             f'<b>GSR</b> 12V</h1><span itemprop="price">99,00 €</span></div>{html}')
    produkt = extract.extract_product(seite, "https://shop.example.org/")
    assert produkt is not None and produkt.name == "Bosch GSR 12V"
    assert produkt.specs == angaben


# -- Nachrichten ---------------------------------------------------------------------------------

@pytest.mark.parametrize("datum", ["0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00"])
def test_an_impossible_date_does_not_remove_the_whole_source(datum: str) -> None:
    eintrag = ("<item><title>{0}</title><link>https://www.faz.net/{0}</link>"
               "<pubDate>{1}</pubDate></item>")
    feed = ("<rss><channel>" + eintrag.format("Eins", datum)
            + eintrag.format("Zwei", "Thu, 24 Dec 2026 10:00:00 +0100") + "</channel></rss>")
    meldungen = nachrichten.lies_rss(feed, "faz", "de")
    assert [(m.titel, m.datum) for m in meldungen] == [
        ("Eins", ""), ("Zwei", "2026-12-24T09:00:00+00:00")]


def test_the_german_word_war_is_not_a_war() -> None:
    """"So war das Finale" stand auf der Startseite so weit oben wie ein Krieg."""
    assert nachrichten.wertung("Das war zwar knapp") == 0
    assert nachrichten.wertung("So war das Finale der Tanzshow") < 0
    assert nachrichten.wertung("Krieg in der Ukraine") >= 5
    assert nachrichten.wertung("War in Ukraine enters new phase", "", "en") >= 5
    # Auf Englisch ist "show" meist ein Verb und keine Unterhaltung.
    assert nachrichten.wertung("Figures show the inflation", "", "en") > 0
    assert nachrichten.wertung("The best TV show of the year", "", "en") < 0


@pytest.mark.parametrize(("titel", "thema"), [
    ("Commerzbank baut Stellen ab", ""), ("Schmerzmittel werden knapp", ""),
    ("Neuer Transport nach Tirana", ""), ("Strumpfhosen im Test", ""),
    ("Ansturm auf die Apokalypse", ""), ("Merz' Rede", "bund"), ("Trumps Zölle", "usa"),
    ("Iranische Drohnen", "nahost"), ("Streit um US-Iran-Abkommen", "nahost"),
    ("Wintersport im Harz", "sport"), ("DFB-Pokal: Bayern weiter", "sport"),
    ("Hitzewelle im Süden", "wetter"), ("Sturm an der Küste", "wetter"),
])
def test_topics_are_whole_words(titel: str, thema: str) -> None:
    """"Commerzbank" zaehlte wegen "merz" zur Bundespolitik, "Transport" zum Sport."""
    assert nachrichten._themen(titel, "")[0] == ({thema} if thema else set())


# -- Datum ---------------------------------------------------------------------------------------

def test_dates_follow_german_time_and_not_the_clock_of_the_server(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """In der Cloud laeuft die Uhr auf UTC: Nach Mitternacht stand ueberall der Vortag."""
    monkeypatch.setenv("TZ", "UTC")
    if hasattr(time, "tzset"):
        time.tzset()
    try:
        assert webview.date_text("2026-12-24 23:30:00") == "25. Dez. 2026"
        assert webview.date_text("2026-12-24 22:30:00") == "24. Dez. 2026"
        assert webview.date_text("0001-01-01T00:00:00+14:00").startswith("0001")
    finally:
        monkeypatch.undo()
        if hasattr(time, "tzset"):
            time.tzset()
    nachts = datetime(2027, 1, 1, 0, 30, tzinfo=zeit.BERLIN)
    monkeypatch.setattr(zeit, "jetzt", lambda: nachts)
    assert "01.01.2027" in max_antwort.antwort("Schreib eine Kündigung für meinen Handyvertrag")


# -- Andere Programme ----------------------------------------------------------------------------

def test_a_download_survives_the_progress_bar(tmp_path: Path) -> None:
    """Ollama zeichnet seinen Balken aus Zeichen, die die Tabelle von Windows nicht kennt."""
    programm = tmp_path / "ollama"
    programm.write_bytes(b"#!/bin/sh\nprintf 'pulling \\342\\226\\225\\342\\226\\217 50%%\\n'\n"
                         b"printf '\\377\\n'\nprintf 'success\\n'\n")
    programm.chmod(0o755)
    zeilen = list(local_model.pull_model("llama3", str(programm)))
    assert zeilen[0] == "pulling \u2595\u258f 50%" and zeilen[-1] == "success"


# -- Karte ---------------------------------------------------------------------------------------

def _karte(eintraege: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    """Nominatim und Overpass: Ausgegeben wird nach Kennung, hoechstens so viel wie verlangt."""
    def antwort(anfrage: httpx.Request) -> httpx.Response:
        if "nominatim" in anfrage.url.host:
            return httpx.Response(200, json=[{"lat": "51.08", "lon": "6.32"}])
        frage = parse_qs(anfrage.content.decode())["data"][0]
        passend = [e for e in eintraege if "[name]" not in frage or e["tags"].get("name")]
        grenze = int(frage.rsplit("tags ", 1)[1].rstrip(";"))
        return httpx.Response(200, json={"elements": passend[:grenze]})

    monkeypatch.setattr(places, "_client", lambda agent, zeit: httpx.Client(
        transport=httpx.MockTransport(antwort)))
    monkeypatch.setattr(places, "MIN_INTERVAL", 0.0)


def test_the_nearest_places_come_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Server nennt die aeltesten Eintraege zuerst, auch die ohne Namen."""
    ohne = [{"id": n, "lat": 51.08, "lon": 6.32, "tags": {"leisure": "playground"}}
            for n in range(40)]
    fern = [{"id": 100 + n, "lat": 51.2, "lon": 6.5, "tags": {"name": f"Fern {n}"}}
            for n in range(40)]
    nah = [{"id": 999, "type": "way", "center": {"lat": 51.081, "lon": 6.321},
            "tags": {"name": "Um die Ecke"}}]
    _karte([*ohne, *fern, *nah], monkeypatch)
    orte, _ = places.find_places("Spielplatz", "Erkelenz", "Test/1")
    assert orte[0].name == "Um die Ecke" and len(orte) == places.MAX_PLACES


@pytest.mark.parametrize(("frage", "findet", "nicht"), [
    ("H&M", ["H&M", "H&M Home"], ["Böhm Optik"]), ("dm", ["dm-drogerie markt"], ["Goldmann"]),
    ("McDonald's", ["McDonald's", "McDonald’s", "McDonalds"], ["Donald"]),
    ("Dr. Oetker Shop", ["Dr. Oetker Shop"], ["Dra Oetker Shop"]),
    ("Segelmacher", ["Segelmacher Meier"], []),
])
def test_special_characters_belong_to_a_name(frage: str, findet: list[str],
                                             nicht: list[str]) -> None:
    muster = re.search(r'name~"([^"]*)",i', places._filter_for(frage))
    assert muster is not None
    assert all(re.search(muster[1], name, re.I) for name in findet)
    assert not any(re.search(muster[1], name, re.I) for name in nicht)


@pytest.mark.parametrize("frage", ['a"];out;//', "\\", '"', "a\\", "((((", "[[", "a{9999}"])
def test_no_name_can_end_the_map_query(frage: str) -> None:
    gebaut = places._filter_for(frage)
    assert gebaut.count('"') in (0, 2) and "\\" not in gebaut and ";" not in gebaut


# -- Suchanfragen --------------------------------------------------------------------------------

@pytest.mark.parametrize(("frage", "stichworte"), [
    ("Wie lange bekommt das iPhone 5 noch Updates?", "lange bekommt iPhone 5 Updates"),
    ("Was unterscheidet Vitamin C und Vitamin D?", "unterscheidet Vitamin C Vitamin D"),
    ("Lerne ich besser C++ oder C#?", "Lerne besser C++ C#"),
    ("Wo gibt es H&M in Köln?", "H&M Köln"),
])
def test_short_names_stay_in_the_search(frage: str, stichworte: str) -> None:
    """Aus "Vitamin C und Vitamin D" wurde die Suche "Vitamin Vitamin"."""
    assert queries.variants(frage) == [frage, stichworte]
    assert queries.variants("Wie viel ist 7 mal 8") == ["Wie viel ist 7 mal 8"]


# -- Export --------------------------------------------------------------------------------------

def test_a_search_query_cannot_put_html_into_the_export() -> None:
    """Fremde Seiten koennen das Modell zu so einer Suche bringen. Ein Markdown-Betrachter, der
    HTML zeigt, fuehrte es aus."""
    zug = export.Turn("Frage", "Antwort", searches=["a` <img src=x onerror=alert(1)> `b\n<b>", "c"])
    zeile = next(z for z in export.to_markdown([zug]).splitlines() if "Suchanfragen" in z)
    assert zeile == "**Suchanfragen:** `a' <img src=x onerror=alert(1)> 'b <b>`, `c`"

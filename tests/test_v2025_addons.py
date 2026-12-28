"""20.2.5: Add-ons -- Wetter, Feiertage, Feeds und GitHub lesen.

Jeder Test scheitert auf 20.2.4. Kein Test geht ins Netz.
"""

from __future__ import annotations

import base64
from typing import Any

import httpx
import pytest

from aquaticy import addons, github_repo

TOKEN = "ghp_" + "t" * 36


@pytest.fixture(autouse=True)
def _ohne_takt(monkeypatch: Any) -> None:
    monkeypatch.setattr(addons, "_takt", lambda *a, **k: None)


# -- Wetter ---------------------------------------------------------------------------------------

ORTE = [
    {"id": 1, "name": "Paris", "country": ("Frankreich", "France"), "country_code": "FR",
     "admin1": "Île-de-France", "latitude": 48.9, "longitude": 2.3},
    {"id": 2, "name": "Paris", "country": ("Vereinigte Staaten", "United States"),
     "country_code": "US", "admin1": "Texas", "latitude": 33.7, "longitude": -95.6},
    {"id": 3, "name": "Berlin", "country": ("Deutschland", "Germany"), "country_code": "DE",
     "admin1": "Berlin", "latitude": 52.5, "longitude": 13.4},
    *[{"id": 10 + n, "name": "Neustadt", "country": ("Deutschland", "Germany"),
       "country_code": "DE", "admin1": "Hessen", "latitude": 50.0 + n, "longitude": 9.0}
      for n in range(8)],
    {"id": 30, "name": "Neustadt", "country": ("Deutschland", "Germany"), "country_code": "DE",
     "admin1": "Sachsen", "latitude": 51.0, "longitude": 14.2},
]


def _open_meteo() -> httpx.Client:
    def antwort(request: httpx.Request) -> httpx.Response:
        frage = request.url.params
        if "geocoding" in request.url.host:
            englisch = frage["language"] == "en"
            orte = [{**o, "country": o["country"][englisch]} for o in ORTE
                    if o["name"] == frage["name"]][:int(frage["count"])]
            return httpx.Response(200, json={"results": orte} if orte else {})
        return httpx.Response(200, json={"current": {"temperature_2m": float(frage["latitude"])},
                                         "daily": {"time": []}})

    return httpx.Client(transport=httpx.MockTransport(antwort))


@pytest.mark.parametrize(("ort", "breite"), [
    ("Paris, Texas, USA", 33.7), ("Paris, USA", 33.7), ("Berlin, Germany", 52.5),
    ("Neustadt, Sachsen", 51.0), ("Paris, FR", 48.9), ("Paris", 48.9),
])
def test_places_with_an_addition_are_found(ort: str, breite: float) -> None:
    with _open_meteo() as client:
        antwort = addons.weather(ort, client=client)
        assert "error" not in antwort and antwort["jetzt"]["temperatur_c"] == breite
        assert "kennt Open-Meteo nicht" in addons.weather("Paris, Mars", client=client)["error"]


# -- Feiertage ------------------------------------------------------------------------------------


def _nager() -> httpx.Client:
    tage = [{"date": "2027-01-01", "localName": "Neujahr", "global": True, "types": ["Public"]},
            {"date": "2027-01-06", "localName": "Heilige Drei Könige", "global": False,
             "counties": ["DE-BW", "DE-BY", "DE-ST"], "types": ["Public"]}]
    return httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=tage)))


@pytest.mark.parametrize(("gebiet", "tage"), [
    ("Bayern", 2), ("BY", 2), ("DE-BY", 2), ("Baden-Württemberg", 2), ("sachsen anhalt", 2),
    ("Bremen", 1), ("Bavaria", 2),
])
def test_a_state_can_be_named_in_full(gebiet: str, tage: int) -> None:
    with _nager() as client:
        assert len(addons.holidays("DE", 2027, gebiet, client=client)["feiertage"]) == tage


def test_an_unknown_state_is_said_and_not_ignored() -> None:
    with _nager() as client:
        assert "Atlantis" in addons.holidays("DE", 2027, "Atlantis", client=client)["error"]


# -- Feeds ----------------------------------------------------------------------------------------

FEED = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>KI schreibt Gedichte</title><link>https://a.example/1</link>
<description><![CDATA[Der Code beginnt mit <!DOCTYPE html> und <!ENTITY x "y">.]]></description>
</item><item><title>Die Bahn kommt später</title><link>https://a.example/2</link></item>
<item><title>Die Skier sind da</title><link>https://a.example/3</link></item>
</channel></rss>""".encode()


EINFACH = FEED[:FEED.index(b"<description>")] + FEED[FEED.index(b"</description>") + 14:]


def test_html_inside_an_article_does_not_block_the_feed() -> None:
    assert len(addons.parse_feed(FEED, "https://a.example/feed")) == 3
    # Gegenprobe: eine echte DTD bleibt verboten, auch neben CDATA.
    boese = FEED.replace(b"<rss", b'<!DOCTYPE rss [<!ENTITY a "b">]><rss', 1)
    with pytest.raises(ValueError):
        addons.parse_feed(boese, "https://a.example/feed")


@pytest.mark.parametrize(("frage", "titel"), [
    ("KI", ["KI schreibt Gedichte"]),
    ("die Bahn", ["Die Bahn kommt später"]),
    ("Neues über Skier", ["Die Skier sind da"]),
    ("", ["KI schreibt Gedichte", "Die Bahn kommt später", "Die Skier sind da"]),
])
def test_short_words_filter_the_feeds(monkeypatch: Any, frage: str, titel: list[str]) -> None:
    from aquaticy import fetch

    monkeypatch.setattr(fetch, "public_web_url", lambda url: True)
    monkeypatch.setattr(fetch.RobotsPolicy, "allows", lambda self, url: True)
    with httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=EINFACH))) as client:
        antwort = addons.read_feeds(["https://a.example/feed"], frage, client=client)
    assert [e["titel"] for e in antwort["eintraege"]] == titel, antwort


# -- GitHub ---------------------------------------------------------------------------------------


def _github(antworten: Any) -> tuple[httpx.Client, list[httpx.Request]]:
    gefragt: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        gefragt.append(request)
        inhalt = antworten(request)
        return (httpx.Response(200, json=inhalt) if inhalt is not None
                else httpx.Response(404, json={}))

    return httpx.Client(transport=httpx.MockTransport(handler)), gefragt


def _rufe(client: httpx.Client, aktion: str, **mehr: Any) -> dict[str, Any]:
    return addons.github_call(TOKEN, aktion, repo=mehr.pop("repo", "o/r"), client=client, **mehr)


def test_issues_are_found_behind_many_pull_requests() -> None:
    def antworten(request: httpx.Request) -> Any:
        if not request.url.path.endswith("/issues"):
            return {"private": False}
        seite = int(request.url.params.get("page", 1))
        anzahl = int(request.url.params["per_page"])
        alle = [{"number": n, "pull_request": {}} for n in range(200, 155, -1)] + [
            {"number": n, "title": f"Fehler {n}"} for n in range(155, 150, -1)]
        return alle[(seite - 1) * anzahl:seite * anzahl]

    client, _ = _github(antworten)
    with client:
        antwort = _rufe(client, "issues")
    assert [i["nummer"] for i in antwort["issues"]] == [155, 154, 153, 152, 151]
    assert antwort["next_page"] is None


@pytest.mark.parametrize(("aktion", "liste"), [("issues", "issues"), ("pulls", "pulls")])
def test_the_page_counts_for_issues_and_pull_requests(aktion: str, liste: str) -> None:
    def antworten(request: httpx.Request) -> Any:
        if "/issues" not in request.url.path and "/pulls" not in request.url.path:
            return {"private": False}
        seite = int(request.url.params.get("page", 1))
        anzahl = int(request.url.params["per_page"])
        return [{"number": n} for n in range(100)][(seite - 1) * anzahl:seite * anzahl]

    client, _ = _github(antworten)
    with client:
        erste, zweite = _rufe(client, aktion), _rufe(client, aktion, page=2)
    assert erste["next_page"] == 2
    assert not {i["nummer"] for i in erste[liste]} & {i["nummer"] for i in zweite[liste]}


def test_an_issue_says_how_many_comments_there_are() -> None:
    def antworten(request: httpx.Request) -> Any:
        if request.url.path.endswith("/comments"):
            seite = int(request.url.params.get("page", 1))
            return [{"body": f"K{n}"} for n in range(45)][(seite - 1) * 20:seite * 20]
        return {"number": 5, "comments": 45, "private": False}

    client, _ = _github(antworten)
    with client:
        erste, dritte = _rufe(client, "issue", number=5), _rufe(client, "issue", number=5, page=3)
    assert (erste["kommentare_gesamt"], erste["next_page"]) == (45, 2)
    assert [k["text"] for k in dritte["kommentare"]] == ["K40", "K41", "K42", "K43", "K44"]
    assert dritte["next_page"] is None


@pytest.mark.parametrize("ref", ["feature/c++", "fix#12", "änderung/größe", "release@2"])
def test_ordinary_branch_names_are_allowed(ref: str) -> None:
    client, gefragt = _github(lambda r: [{"sha": "a" * 40}] if "commits" in r.url.path
                              else {"private": False})
    with client:
        assert "error" not in _rufe(client, "commits", ref=ref)
    assert any(r.url.params.get("sha") == ref for r in gefragt)


@pytest.mark.parametrize("ref", ["../x", "a..b", "a b", "a;b", "$(id)", "a~1", "x@{1}", "a\nb"])
def test_impossible_branch_names_stay_forbidden(ref: str) -> None:
    with pytest.raises(github_repo.GitHubError):
        github_repo.target("o/r", ref)


def test_an_issue_address_from_the_browser_works() -> None:
    assert github_repo.target("https://github.com/o/r/issues/12")[3] == "12"
    assert github_repo.target("https://github.com/o/r/commit/abc123")[1] == "abc123"
    assert github_repo.target("https://github.com/o/r/pulls")[0] == "o/r"


def test_line_numbers_match_the_ones_on_github() -> None:
    text = "eins\x0c\nzwei\u2028weiter\ndrei\nvier\n"
    daten = {"content": base64.b64encode(text.encode()).decode(), "encoding": "base64",
             "size": len(text.encode())}
    antwort = github_repo.read_file(lambda *a, **k: daten, "o/r", "a.txt", "", start=3, lines=1)
    assert antwort["text"] == "drei\n" and antwort["total_lines"] == 4


# -- Preise aus Shop-Seiten -----------------------------------------------------------------------


@pytest.mark.parametrize(("angebot", "preis", "waehrung"), [
    ({"@type": "Offer", "priceSpecification": [
        {"@type": "UnitPriceSpecification", "price": "24.99", "priceCurrency": "EUR",
         "priceType": "https://schema.org/ListPrice"},
        {"@type": "UnitPriceSpecification", "price": "19.99", "priceCurrency": "EUR"}]},
     "19.99", "EUR"),
    ({"@type": "AggregateOffer", "priceCurrency": "CHF",
      "offers": [{"@type": "Offer", "price": "89.00"}]}, "89.00", "CHF"),
    ({"@type": "Offer", "price": "5.00", "priceCurrency": "EUR"}, "5.00", "EUR"),
])
def test_prices_in_nested_offers_are_found(angebot: dict[str, Any], preis: str,
                                           waehrung: str) -> None:
    import json

    from selectolax.parser import HTMLParser

    from aquaticy.extract import product_from_jsonld

    seite = json.dumps({"@type": "Product", "name": "Lampe", "offers": angebot})
    produkt = product_from_jsonld(HTMLParser(
        f'<script type="application/ld+json">{seite}</script>'), "https://shop.example/lampe")
    assert produkt is not None and (produkt.price, produkt.currency) == (preis, waehrung)


# -- Abmelden -------------------------------------------------------------------------------------

def test_signing_out_says_when_the_key_is_still_there(settings: Any, monkeypatch: Any) -> None:
    """Vorher hiess es "abgemeldet", und der Schluessel fuer GitHub lag weiter da."""
    addons.mark_installed(settings, "github")
    settings.github_token = TOKEN

    def voll(*a: Any, **k: Any) -> None:
        raise OSError("kein Platz")

    monkeypatch.setattr(addons, "_write_secret", voll)
    with pytest.raises(addons.AddOnError, match="nicht löschen"):
        addons.logout(settings, "github")

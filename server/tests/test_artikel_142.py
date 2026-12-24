"""Aquaticy News 1.4.2: Jede Meldung zusammenfassen, einfacher sagen oder erklären.

Vorher hieß es oft „Den ganzen Artikel konnte ich gerade nicht laden“. Jetzt:
* Weiterleitungen auf derselben Quelle werden gefolgt (nie auf einen anderen Host).
* Ist der Artikel kurz oder gesperrt, hilft die Beschreibung der Seite und der Anriss.
* Gesperrt: Was andere feste Quellen dazu melden, und (Standard und Max) was im Netz dazu steht.
* „Erklär das einfacher“: die einfachsten Sätze aus dem Artikel und schwierige Wörter erklärt.
Alles ohne Netz: Abrufe, Suche und Wikipedia sind nachgestellt.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import unquote

import pytest

from aquaticy import max_antwort, nachrichten, netguard, schreiber, standard
from tests.test_kontext_120 import ARTIKEL, JETZT, LISTE, Gespraech

_ORIGINAL_HOLEN = schreiber._html_holen  # vor der Sperre aus tests/conftest.py
LINK = "https://www.faz.net/aktuell/politik/haushalt-100.html"
FRAGE = ("Fasse diese Nachricht kurz zusammen und nenne die Quelle: „Haushalt im Bundestag "
         f"beschlossen“ (FAZ, {LINK})")


@pytest.fixture(autouse=True)
def _kein_netz(monkeypatch: pytest.MonkeyPatch) -> None:
    nachrichten._SPEICHER.clear()
    monkeypatch.setattr(standard, "holen_json", lambda url: None)


def _speicher(*meldungen: dict[str, Any]) -> None:
    nachrichten._SPEICHER["de"] = (0.0, {"meldungen": list(meldungen)})


def _faz(**extra: Any) -> dict[str, Any]:
    return {**LISTE["meldungen"][2], "link": LINK, "quelle": "faz", "quelle_name": "FAZ",
            **extra}


# -- Weiterleitungen und Beschreibung der Seite -------------------------------------------------

class _Antwort:
    def __init__(self, status: int, ort: str = "", text: str = "") -> None:
        self.status_code = status
        self.headers = {"location": ort, "content-type": "text/html; charset=utf-8"}
        self.text, self.content = text, text.encode()


class _Client:
    def __enter__(self) -> _Client:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _abrufe(monkeypatch: pytest.MonkeyPatch, kette: dict[str, _Antwort]) -> list[str]:
    gerufen: list[str] = []
    monkeypatch.setattr(netguard, "guarded_client", lambda **kw: _Client())

    def get(client: Any, url: str, **kw: Any) -> _Antwort:
        gerufen.append(url)
        return kette[url]

    monkeypatch.setattr(netguard, "get", get)
    return gerufen


def test_a_redirect_on_the_same_source_is_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    ziel = "https://www.faz.net/aktuell/politik/haushalt-100.html?ganz=1"
    gerufen = _abrufe(monkeypatch, {LINK: _Antwort(301, ziel),
                                    ziel: _Antwort(200, text="<p>Der Artikel.</p>")})
    html = _ORIGINAL_HOLEN(LINK, weiterleiten=False, hosts=nachrichten.LINK_HOSTS["faz"])
    assert html == "<p>Der Artikel.</p>" and gerufen == [LINK, ziel]


@pytest.mark.parametrize("ziel", [
    "https://evil.example/x", "http://www.faz.net/x", "https://user:pw@www.faz.net/x",
    "https://www.faz.net:8443/x", "https://127.0.0.1/x"])
def test_a_redirect_to_another_host_or_scheme_is_refused(monkeypatch: pytest.MonkeyPatch,
                                                         ziel: str) -> None:
    gerufen = _abrufe(monkeypatch, {LINK: _Antwort(302, ziel),
                                    ziel: _Antwort(200, text="<p>fremd</p>")})
    assert _ORIGINAL_HOLEN(LINK, weiterleiten=False, hosts=nachrichten.LINK_HOSTS["faz"]) == ""
    assert gerufen == [LINK]


def test_redirects_stop_after_three_hops(monkeypatch: pytest.MonkeyPatch) -> None:
    kette = {f"https://www.faz.net/{i}": _Antwort(302, f"https://www.faz.net/{i + 1}")
             for i in range(10)}
    gerufen = _abrufe(monkeypatch, kette)
    assert _ORIGINAL_HOLEN("https://www.faz.net/0", weiterleiten=False,
                           hosts=nachrichten.LINK_HOSTS["faz"]) == ""
    assert len(gerufen) == 1 + schreiber.MAX_WEITER


def test_without_fixed_hosts_nothing_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fremde Seiten (Max: "Fasse https://... zusammen") folgen weiter netguard selbst."""
    gerufen = _abrufe(monkeypatch, {"https://a.example/": _Antwort(302, "https://b.example/")})
    assert _ORIGINAL_HOLEN("https://a.example/", weiterleiten=True) == ""
    assert gerufen == ["https://a.example/"]


def test_the_page_description_helps_when_the_article_text_is_short() -> None:
    html = ('<html><head><title>T</title><meta property="og:description" content="Der Bundestag '
            'hat den Haushalt für das kommende Jahr mit großer Mehrheit beschlossen."></head>'
            '<body><p>Bitte stimmen Sie zu.</p></body></html>')
    _, text = schreiber.seite_lesen(LINK, hosts=nachrichten.LINK_HOSTS["faz"],
                                    holen=lambda url: html)
    assert text.startswith("Der Bundestag hat den Haushalt")
    assert schreiber._beschreibung('<meta name="description" content="<b>x</b> zu kurz">') == ""


# -- Zusammenfassen: nie mehr nur „konnte ich nicht laden“ ---------------------------------------

def test_a_short_text_with_the_teaser_is_still_summarised() -> None:
    kurz = ("Der Bundestag hat am Freitag den Haushalt für das kommende Jahr beschlossen. Die "
            "Koalition stimmte mit großer Mehrheit für den Entwurf der Regierung.")
    _speicher(_faz(anriss="Die Opposition kritisierte die neuen Schulden scharf und sprach von "
                          "einem Bruch der Regeln im Haushalt."))
    text = standard.antwort(FRAGE, seite=lambda url: ("T", kurz))
    assert "konnte ich gerade nicht laden" not in text and "Bundestag" in text
    assert "Erklär das einfacher" in text


def test_a_blocked_article_shows_what_other_sources_report() -> None:
    andere = {**LISTE["meldungen"][0], "titel": "Bundestag beschließt Haushalt für 2027",
              "link": "https://www.tagesschau.de/x/9.html", "quelle": "tagesschau",
              "quelle_name": "tagesschau", "anriss": "Mit großer Mehrheit."}
    _speicher(_faz(titel="Haushalt im Bundestag beschlossen"), andere)
    text = standard.antwort(FRAGE, seite=lambda url: ("", ""))
    assert "Den ganzen Artikel konnte ich gerade nicht laden" in text  # weiter ehrlich
    assert "**Dazu berichten auch:**" in text and "tagesschau.de/x/9.html" in text
    assert text.index("Dazu berichten auch") < text.index("Quelle: [FAZ]")


def test_standard_and_max_look_up_a_blocked_article_on_the_web() -> None:
    _speicher(_faz())
    anfragen: list[str] = []
    treffer = [{"title": "DLF", "url": "https://www.deutschlandfunk.de/haushalt",
                "snippet": "Der Bundestag hat den Haushalt beschlossen, die Opposition "
                           "kritisierte die Schulden."}]

    def suche(q: str) -> list[dict[str, str]]:
        anfragen.append(q)
        return treffer

    for modell in ("Standard", "Max"):
        text = max_antwort.antwort(FRAGE, [], name=modell, jetzt=JETZT, suche=suche,
                                   seite=lambda url: ("", ""))
        assert "**Im Netz dazu:**" in text and "deutschlandfunk.de" in text, modell
        assert text.index("Im Netz dazu") < text.index("Quelle: [FAZ]")
    assert anfragen and all(a.startswith("Haushalt im Bundestag beschlossen") for a in anfragen)


def test_the_web_lookup_respects_the_tool_gate() -> None:
    _speicher(_faz())
    anfragen: list[str] = []
    text = max_antwort.antwort(FRAGE, [], name="Standard", jetzt=JETZT,
                               suche=lambda q: anfragen.append(q) or [],
                               seite=lambda url: ("", ""), erlaubt=lambda n, a: False)
    assert not anfragen and "Im Netz dazu" not in text
    assert "Den ganzen Artikel konnte ich gerade nicht laden" in text


# -- „Erklär das einfacher“ ----------------------------------------------------------------------

def _wiki(url: str) -> Any:
    if "page/summary" in url:
        titel = unquote(url.rsplit("/", 1)[1]).replace("_", " ")
        return {"title": titel, "type": "standard",
                "extract": f"{titel} ist ein Begriff aus der Politik. Er wird oft genutzt.",
                "content_urls": {"desktop": {"page": "https://de.wikipedia.org/wiki/"
                                                     + titel.replace(" ", "_")}}}
    if "opensearch" in url:
        wort = unquote(url.split("search=", 1)[1].split("&", 1)[0])
        return [wort, [wort]]
    return None


@pytest.mark.parametrize("frage", [
    "Erklär das einfacher", "Schreib das einfacher", "Kannst du das einfacher erklären?",
    "Erklär mir das", "In einfacher Sprache", "Einfacher bitte", "Erkläre den Artikel"])
def test_explain_it_more_simply_gives_the_simplest_sentences(frage: str) -> None:
    chat = Gespraech(holen=_wiki)
    chat.sag("Was gibt es Neues?")
    chat.sag("Mehr zu Nummer 3")
    antwort = chat.sag(frage)
    assert antwort.startswith("**[Haushalt im Bundestag beschlossen](https://www.faz.net/x/3.html)")
    assert "**Einfacher gesagt** (die einfachsten Sätze aus dem Artikel):" in antwort
    punkte = antwort.split("**Einfacher gesagt**", 1)[1].split("\n\n", 1)[0]
    assert 1 <= punkte.count("\n- ") <= 3 and "Kurz gesagt:" not in punkte
    assert "Umformulieren kann ich nicht" in antwort
    assert "**Schwierige Wörter:**" in antwort
    assert "([Wikipedia](https://de.wikipedia.org" in antwort


def test_explaining_keeps_the_thread_and_works_without_wikipedia() -> None:
    chat = Gespraech(holen=lambda url: None)
    chat.sag("Was gibt es Neues?")
    chat.sag("Mehr zu Nummer 3")
    antwort = chat.sag("Erklär das einfacher")
    assert "Einfacher gesagt" in antwort and "Schwierige Wörter" not in antwort
    assert chat.sag("Wann ist das passiert?").startswith("Die Meldung ist von FAZ")


def test_explain_it_simply_works_in_english() -> None:
    chat = Gespraech(holen=lambda url: None)
    chat.sag("Was gibt es Neues?")
    chat.sag("Mehr zu Nummer 3")
    assert "**Put simply**" in chat.sag("Explain it more simply")


def test_a_tapped_card_can_be_explained_too() -> None:
    _speicher(_faz())
    chat = Gespraech(seite=lambda url: ("T", ARTIKEL), holen=lambda url: None)
    chat.sag(FRAGE)
    assert "Einfacher gesagt" in chat.sag("Erklär das einfacher")

"""Aquaticy 20.2.0: Nachrichten aus festen Quellen (aquaticy/nachrichten.py), ohne Netz.

* Feste offizielle Quellen: Links und Bilder nur per https auf den Hosts ihrer Quelle, Text ohne
  HTML, RSS/Atom/RDF nur mit defusedxml. Feindliche Eintraege werden abgelehnt.
* Rangfolge: Schweres und Gutes nach oben, gleiche Themen nicht hintereinander, Favoriten
  unsichtbar. Zehn Minuten gemerkt, ohne Hintergrund-Thread. Al Jazeera, NPR und DW fehlen.

Die Quellen sind nachgestellt.
"""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from aquaticy import nachrichten as n

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _leer() -> None:
    n._SPEICHER.clear()


TAGESSCHAU = {"news": [
    {"type": "story", "title": "Haushalt beschlossen", "topline": "Bundestag",
     "firstSentence": "Der Bundestag hat <b>den Haushalt</b> &amp; mehr beschlossen.",
     "date": "2026-12-12T11:00:00.000+01:00",
     "shareURL": "https://www.tagesschau.de/inland/haushalt-100.html",
     "teaserImage": {"alttext": "Reichstag", "imageVariants": {
         "16x9-960": "https://images.tagesschau.de/image/abc/16x9-960.jpg"}}},
    {"type": "video", "title": "Nur Video", "shareURL": "https://www.tagesschau.de/v.html"},
    {"type": "story", "title": "Fremder Link", "shareURL": "https://evil.example/x.html"},
    {"type": "story", "title": "Bild von woanders",
     "shareURL": "https://www.tagesschau.de/b.html",
     "teaserImage": {"imageVariants": {"16x9-960": "https://evil.example/x.jpg"}}},
    "Unsinn",
]}

BBC = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:media="http://search.yahoo.com/mrss/" version="2.0"><channel>
<item><title><![CDATA[Ceasefire talks resume]]></title>
<description><![CDATA[Leaders <b>meet</b> again.]]></description>
<link>https://www.bbc.com/news/articles/c123?at_medium=RSS</link>
<pubDate>Sat, 12 Dec 2026 10:30:00 GMT</pubDate>
<media:thumbnail width="240" height="135"
  url="https://ichef.bbci.co.uk/ace/standard/240/cpsprodpb/abc.jpg"/></item>
<item><title>Skript</title><link>javascript:alert(1)</link></item>
<item><title>Klartext</title><link>http://www.bbc.com/news/x</link></item>
<item><title>Bild per http</title><link>https://www.bbc.co.uk/news/y</link>
<media:thumbnail url="http://ichef.bbci.co.uk/y.jpg"/></item>
</channel></rss>"""

ZDF = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:media="http://search.yahoo.com/mrss/" version="2.0"><channel>
<item><title>Klimagipfel endet</title><description>Einigung in letzter Minute</description>
<link>https://www.zdfheute.de/politik/klimagipfel-100.html</link>
<pubDate>Sat, 12 Dec 2026 09:00:00 GMT</pubDate>
<enclosure url="https://www.zdfheute.de/assets/klima-120~384x216" type="image/jpeg"
 length="1"/></item>
</channel></rss>"""


def _quellen(monkeypatch: pytest.MonkeyPatch, *, kaputt: str = "") -> list[str]:
    geholt: list[str] = []

    def eine(client: Any, quelle: str, sprache: str, url: str) -> list[n.Meldung]:
        geholt.append(url)
        if quelle == kaputt:
            raise n.NachrichtenFehler("Die Quelle ist gerade nicht erreichbar.")
        if quelle == "tagesschau":
            return n.lies_tagesschau(TAGESSCHAU)
        if quelle in ("bbc", "zdf"):
            return n.lies_rss(BBC if quelle == "bbc" else ZDF, quelle, sprache)
        return []

    monkeypatch.setattr(n, "_eine_quelle", eine)
    return geholt


# -- Quellen lesen -------------------------------------------------------------------------

def test_tagesschau_stories_keep_only_safe_links_and_pictures() -> None:
    meldungen = n.lies_tagesschau(TAGESSCHAU)
    assert [m.titel for m in meldungen] == ["Bundestag: Haushalt beschlossen", "Bild von woanders"]
    erste = meldungen[0]
    assert erste.anriss == "Der Bundestag hat den Haushalt & mehr beschlossen."
    assert erste.bild == "https://images.tagesschau.de/image/abc/16x9-960.jpg"
    assert erste.datum == "2026-12-12T10:00:00+00:00"
    assert meldungen[1].bild == "", "ein Bild von einem fremden Host faellt weg"
    assert "nicht kommerziell" in erste.credit


def test_rss_keeps_only_https_links_on_the_source_and_bigger_bbc_pictures() -> None:
    meldungen = n.lies_rss(BBC, "bbc", "en")
    assert [m.titel for m in meldungen] == ["Ceasefire talks resume", "Bild per http"]
    assert meldungen[0].bild == "https://ichef.bbci.co.uk/ace/standard/480/cpsprodpb/abc.jpg"
    assert meldungen[0].anriss == "Leaders meet again."
    assert meldungen[1].bild == ""
    zdf = n.lies_rss(ZDF, "zdf", "de")
    assert zdf[0].bild == "https://www.zdfheute.de/assets/klima-120~384x216"
    assert zdf[0].sprache == "de"


@pytest.mark.parametrize("boese", [
    '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><rss><channel><item>'
    "<title>&a;</title><link>https://www.zdfheute.de/x</link></item></channel></rss>",
    '<?xml version="1.0"?><!DOCTYPE r SYSTEM "file:///etc/passwd"><rss></rss>',
    "<rss><channel><item><title>kaputt",
])
def test_hostile_or_broken_feeds_are_refused(boese: str) -> None:
    with pytest.raises(n.NachrichtenFehler):
        n.lies_rss(boese, "zdf", "de")


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "http://www.tagesschau.de/x", "https://user:pw@www.tagesschau.de/x",
    "https://www.tagesschau.de:8443/x", "https://www.tagesschau.de.evil.example/x",
    'https://www.tagesschau.de/x"onerror="y', "https://www.tagesschau.de/x y", "",
])
def test_only_clean_https_links_on_the_source_host_pass(url: str) -> None:
    assert n._https_auf(url, n.LINK_HOSTS["tagesschau"]) == ""


def test_text_never_contains_html_and_stays_short() -> None:
    text = n._text("<script>alert(1)</script>" + "x" * 900, 400)
    assert "<" not in text and len(text) <= 400


# -- Liste, Zwischenspeicher -----------------------------------------------------------------

def test_the_list_is_kept_for_ten_minutes_per_language(monkeypatch) -> None:
    geholt = _quellen(monkeypatch)
    ergebnis = n.neueste("de", client=object(), jetzt=1000.0)  # type: ignore[arg-type]
    titel = {m["titel"] for m in ergebnis["meldungen"]}
    assert {"Bundestag: Haushalt beschlossen", "Klimagipfel endet"} <= titel
    # 1.1.0: 18 deutschsprachige Quellen (parallel geholt, also in beliebiger Reihenfolge).
    de = [url for _, _, url in n.quellen_fuer("de")]
    assert sorted(geholt) == sorted(de) and len(de) == 18 and de[0] == n.TAGESSCHAU
    n.neueste("de", client=object(), jetzt=1000.0 + n.TTL - 1)  # type: ignore[arg-type]
    assert len(geholt) == 18, "zehn Minuten aus dem Speicher"
    englisch = n.neueste("en", client=object(), jetzt=1000.0)  # type: ignore[arg-type]
    en = [url for _, _, url in n.quellen_fuer("en")]
    assert sorted(geholt[18:]) == sorted(en) and len(en) == 4
    assert n.BBC_WORLD in en and n.TAGESSCHAU not in en
    assert englisch["meldungen"][0]["titel"] == "Ceasefire talks resume"
    n.neueste("de", client=object(), jetzt=1000.0 + n.TTL + 1)  # type: ignore[arg-type]
    assert len(geholt) == 18 + 4 + 18


def test_one_broken_source_does_not_hide_the_others(monkeypatch) -> None:
    _quellen(monkeypatch, kaputt="zdf")
    ergebnis = n.neueste("de", client=object(), jetzt=5.0)  # type: ignore[arg-type]
    assert {m["quelle"] for m in ergebnis["meldungen"]} == {"tagesschau"}
    assert ergebnis["fehler"] == ["ZDFheute: Die Quelle ist gerade nicht erreichbar."]


def test_no_background_thread_and_only_fixed_sources() -> None:
    quelle = (ROOT / "aquaticy" / "nachrichten.py").read_text(encoding="utf-8")
    assert "Thread(" not in quelle and "daemon" not in quelle
    assert "xml.etree" not in quelle, "RSS nur mit defusedxml"
    for quelle, _, url in n.quellen_fuer("de") + n.quellen_fuer("en"):
        # 1.1.0: Euronews braucht eine feste Abfrage (?format=mrss...) -- sie steht als Text im
        # Modul, nichts darin kommt von aussen. Jede Adresse liegt auf einem eigenen Feed-Host.
        assert url.startswith("https://") and f'"{url}"' in quelle_text(url)
        assert quelle in n.NAMEN and quelle in n.LINK_HOSTS and quelle in n.BILD_HOSTS
    assert not n.TAGESSCHAU.endswith("/"), "mit Schraegstrich leitet tagesschau.de weiter (308)"


def quelle_text(url: str) -> str:
    return (ROOT / "aquaticy" / "nachrichten.py").read_text(encoding="utf-8")


# 1.1.0: die Formate der neuen Quellen, nachgebaut nach dem Stand vom 14.12.2026.
NDR_RDF = """<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
 xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"
 xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel rdf:about="https://www.ndr.de/"><title>NDR</title></channel>
<item rdf:about="https://www.ndr.de/nachrichten/schule100.html">
<title>Viele Lehrkr&#228;fte krank</title><link>https://www.ndr.de/nachrichten/schule100.html</link>
<description>An einigen Schulen ist jede vierte Lehrkraft erkrankt.</description>
<content:encoded>&lt;img src="https://images.ndr.de/image/schule.jpg" alt=""&gt;</content:encoded>
<dc:date>2026-12-14T06:00:33+01:00</dc:date></item>
</rdf:RDF>"""

DLF = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<item><title>Mieten steigen</title><link>https://www.deutschlandfunk.de/mieten-100.html</link>
<description><![CDATA[<img src="https://bilder.deutschlandfunk.de/41/miete-1920x1920.jpg"
 alt="Altbau"><br/><p>Die Mieten in Gro&szlig;st&auml;dten steigen weiter.</p>]]></description>
<pubDate>Mon, 14 Dec 2026 11:30:17 +0100</pubDate></item>
<item><title>Fremdes Bild</title><link>https://www.deutschlandfunk.de/x.html</link>
<description><![CDATA[<img src="https://evil.example/x.jpg">Text]]></description></item>
</channel></rss>"""

SRF = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<item><title>Spitzensport</title><link>https://www.srf.ch/news/sport-1</link>
<description>&lt;img src="https://www.srf.ch/static/cms/images/320ws/0b2379.webp" hspace="5"
 align="left" &gt;F&#252;r den Erfolg braucht es die richtigen Leute.</description>
<pubDate>Mon, 14 Dec 2026 10:00:00 +0100</pubDate></item></channel></rss>"""

EURONEWS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
<item><title>EU-Gipfel</title><link>https://de.euronews.com/2026/12/14/eu-gipfel</link>
<description>Die Staats- und Regierungschefs treffen sich.</description>
<media:content url="https://images.euronews.com/articles/1/1024x576_cmsv2.jpg"
 type="image/jpeg" medium="image" width="1024" height="576"/>
<pubDate>Mon, 14 Dec 2026 11:42:22 +0100</pubDate></item></channel></rss>"""


def test_rdf_feeds_and_pictures_in_the_description_are_read() -> None:
    ndr = n.lies_rss(NDR_RDF, "ndr", "de")
    assert [m.titel for m in ndr] == ["Viele Lehrkräfte krank"]
    assert ndr[0].bild == "https://images.ndr.de/image/schule.jpg"
    assert ndr[0].datum == "2026-12-14T05:00:33+00:00"
    dlf = n.lies_rss(DLF, "dlf", "de")
    assert dlf[0].bild == "https://bilder.deutschlandfunk.de/41/miete-1920x1920.jpg"
    assert dlf[0].anriss == "Die Mieten in Großstädten steigen weiter."
    assert dlf[1].bild == "", "ein Bild von einem fremden Host faellt weg"
    srf = n.lies_rss(SRF, "srf", "de")
    assert srf[0].bild.startswith("https://www.srf.ch/static/") and "<" not in srf[0].anriss
    euro = n.lies_rss(EURONEWS, "euronews", "de")
    assert euro[0].bild == "https://images.euronews.com/articles/1/1024x576_cmsv2.jpg"
    assert euro[0].quelle_name == "Euronews"


def test_a_slow_source_stops_at_the_time_limit(monkeypatch) -> None:
    import time

    def eine(client: Any, quelle: str, sprache: str, url: str) -> list[n.Meldung]:
        if quelle == "faz":
            time.sleep(1.5)
        return n.lies_tagesschau(TAGESSCHAU) if quelle == "tagesschau" else []

    monkeypatch.setattr(n, "_eine_quelle", eine)
    monkeypatch.setattr(n, "ZEIT_GESAMT", 0.3)
    start = time.monotonic()
    ergebnis = n.neueste("de", client=object(), jetzt=1.0)  # type: ignore[arg-type]
    assert time.monotonic() - start < 1.2, "die langsame Quelle haelt die Liste nicht auf"
    assert ergebnis["fehler"] == ["FAZ: Diesmal keine Zeit mehr, gleich wieder."]
    assert ergebnis["meldungen"], "was schnell war, ist da"


# -- 1.1.0: neue Quellen und Rangfolge ------------------------------------------------------------

WDR_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>WDR</title>
<entry><title>Urteil in Münster: Geld aus Kitakasse veruntreut</title>
<link rel="alternate" href="https://www1.wdr.de/nrw/muenster/kitakasse-100.html" />
<id>https://www1.wdr.de/nrw/muenster/kitakasse-100.html</id>
<updated>2026-12-14T13:51:00Z</updated><published>2026-12-14T13:51:06Z</published>
<content type="html">Er war Vater eines Kitakindes und hat Geld veruntreut.</content></entry>
<entry><title>Fremder Link</title><link rel="alternate" href="https://evil.example/x" /></entry>
</feed>"""

SZ = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
<item><title><![CDATA[Krieg in der Ukraine: Russland kündigt Waffenruhe an]]></title>
<description><![CDATA[<img src="https://www.sueddeutsche.de/2024/06/26/x.jpeg?rect=3&width=1"
 data-portal-copyright="Foto: AP" />
<p>Russland wird über Weihnachten eine Waffenruhe einhalten.</p>]]></description>
<link>https://www.sueddeutsche.de/politik/ukraine-100</link>
<pubDate>Mon, 14 Dec 2026 13:43:50 GMT</pubDate></item></channel></rss>"""

FR_RDF = """<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"
 xmlns:media="http://search.yahoo.com/mrss/">
<item rdf:about="https://www.fr.de/politik/haushalt-100.html"><title>Haushalt im Bundestag</title>
<link>https://www.fr.de/politik/haushalt-100.html</link>
<media:thumbnail url="https://www.fr.de/assets/images/45/248/4524840.jpg"/></item></rdf:RDF>"""


def test_atom_rdf_and_description_pictures_of_the_new_portals_are_read() -> None:
    wdr = n.lies_rss(WDR_ATOM, "wdr", "de")
    assert [m.titel for m in wdr] == ["Urteil in Münster: Geld aus Kitakasse veruntreut"]
    assert wdr[0].link == "https://www1.wdr.de/nrw/muenster/kitakasse-100.html"
    assert wdr[0].datum == "2026-12-14T13:51:06+00:00" and wdr[0].anriss.startswith("Er war")
    sz = n.lies_rss(SZ, "sz", "de")
    assert sz[0].bild.startswith("https://www.sueddeutsche.de/2024/06/26/x.jpeg")
    assert sz[0].anriss == "Russland wird über Weihnachten eine Waffenruhe einhalten."
    fr = n.lies_rss(FR_RDF, "fr", "de")
    assert fr[0].bild == "https://www.fr.de/assets/images/45/248/4524840.jpg"


def test_al_jazeera_npr_and_dw_are_gone_for_good() -> None:
    quelle = (ROOT / "aquaticy" / "nachrichten.py").read_text(encoding="utf-8")
    alle = [q for sprache in ("de", "en") for q, _, _ in n.quellen_fuer(sprache)]
    for weg in ("aljazeera", "npr", "dw"):
        assert weg not in alle
        for tabelle in (n.LINK_HOSTS, n.BILD_HOSTS, n.NAMEN, n.CREDITS, n.GEWICHT_QUELLE):
            assert weg not in tabelle, (weg, tabelle)
    for adresse in ("aljazeera.com", "npr.org", "dw.com", "feeds.npr.org", "rss.dw.com"):
        assert adresse not in quelle, adresse
    for neu in ("wdr", "faz", "fr", "zeit", "sz", "spiegel", "welt", "tagesspiegel"):
        assert neu in alle, neu


def _m(nr: int, quelle: str, titel: str, alter: float, anriss: str = "") -> n.Meldung:
    from datetime import timedelta

    jetzt = _JETZT
    return n.Meldung(id=f"{quelle}-{nr}", quelle=quelle, quelle_name=quelle, titel=titel,
                     anriss=anriss, link="https://www.tagesschau.de/x", bild="", bild_alt="",
                     datum=(jetzt - timedelta(hours=alter)).isoformat(), credit="",
                     sprache="de")


from datetime import UTC, datetime  # noqa: E402

_JETZT = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def _titel(liste: list[n.Meldung]) -> list[str]:
    return [m.titel for m in n.rangfolge(liste, _JETZT)]


def test_a_war_comes_before_the_olympics_and_good_news_come_early() -> None:
    liste = [
        _m(1, "tagesschau", "Olympische Spiele: Der Medaillenspiegel", 0.5),
        _m(2, "sz", "Krieg in der Ukraine: Neue Angriffe auf Kiew", 8),
        _m(3, "faz", "Heilmittel gegen seltene Krankheit entdeckt: Durchbruch", 20),
        _m(4, "welt", "Bundesliga: Die Tabelle nach dem Spieltag", 0.5),
        _m(5, "rbb", "Berliner Tafel sucht Helfer", 0.5),
    ]
    reihe = _titel(liste)
    assert reihe[0].startswith("Krieg in der Ukraine"), reihe
    assert reihe.index("Heilmittel gegen seltene Krankheit entdeckt: Durchbruch") < reihe.index(
        "Berliner Tafel sucht Helfer"), "Gute Nachrichten stehen vor Unwichtigem, auch aeltere"
    assert reihe.index("Berliner Tafel sucht Helfer") < reihe.index(
        "Olympische Spiele: Der Medaillenspiegel"), "Sport kommt nach dem Neutralen"
    assert n.wertung("Erdbeben: Viele Tote") > n.wertung("Haushalt beschlossen") > n.wertung(
        "Berliner Tafel sucht Helfer") > n.wertung("Olympia: Gold fuer Deutschland")


def test_favorites_are_ahead_by_a_little_but_never_as_a_block() -> None:
    from aquaticy.nachrichten import GEWICHT_QUELLE

    assert GEWICHT_QUELLE["tagesschau"] > GEWICHT_QUELLE["wdr"] > GEWICHT_QUELLE["srf"]
    assert GEWICHT_QUELLE["zdf"] > GEWICHT_QUELLE["faz"]
    assert GEWICHT_QUELLE["bundesregierung"] > GEWICHT_QUELLE["spiegel"]
    # Gleich wichtige, gleich frische Meldungen: Die Favoriten fuehren, stehen aber nicht
    # nebeneinander, weil dieselbe Quelle nicht hintereinander steht.
    themen = ["Bahn startet neue Tarife", "Schulen testen Handyverbot", "Stadt plant neue Brücke",
              "Museum eröffnet Sonderschau", "Bibliothek verlängert Öffnungszeiten",
              "Zoo meldet Nachwuchs", "Flughafen baut Terminal aus", "Post erhöht Gebühren"]
    quellen = ["tagesschau", "tagesschau", "zdf", "zdf", "bundesregierung", "wdr", "faz", "zeit"]
    liste = [_m(i, q, t, 3.0) for i, (q, t) in enumerate(zip(quellen, themen, strict=True))]
    reihe = n.rangfolge(liste, _JETZT)
    assert reihe[0].quelle in {"tagesschau", "zdf"}
    for a, b in pairwise(reihe):
        assert not (a.quelle == b.quelle and a.quelle in {"tagesschau", "zdf"}), [
            m.quelle for m in reihe]


def test_the_same_topic_is_not_repeated_back_to_back() -> None:
    liste = [
        _m(1, "sz", "Krieg in der Ukraine: Russland greift Kiew an", 2),
        _m(2, "zdf", "Ukraine-Krieg: Neue Angriffe auf Energieanlagen", 2),
        _m(3, "spiegel", "Ukraine: Putin kündigt Waffenruhe an", 3),
        _m(4, "faz", "Selenskyj fordert mehr Luftabwehr", 3),
        _m(5, "welt", "Bundesregierung beschließt Haushalt", 3),
        _m(6, "wdr", "Urteil in Münster: Kita-Kasse veruntreut", 2),
        _m(7, "ndr", "Sturm trifft die Küste", 3),
        _m(8, "swr", "Neue Zahlen zur Inflation", 3),
    ]
    reihe = n.rangfolge(liste, _JETZT)
    titel = [m.titel for m in reihe]
    ukraine = [i for i, t in enumerate(titel) if "Ukraine" in t or "Selenskyj" in t]
    assert len(ukraine) == 4
    for a, b in pairwise(ukraine):
        assert b - a >= 2, ("Dasselbe Thema direkt hintereinander", titel)
    assert titel[0].startswith(("Krieg", "Ukraine")), "das Schlimmste bleibt trotzdem vorn"


def test_the_ranking_is_stable_hides_nothing_and_labels_nothing() -> None:
    liste = [_m(i, q, t, h) for i, (q, t, h) in enumerate([
        ("tagesschau", "A", 1), ("zdf", "B", 2), ("sz", "C", 50), ("faz", "D", 500)])]
    liste.append(n.Meldung(id="x", quelle="rbb", quelle_name="rbb", titel="Ohne Datum",
                           anriss="", link="https://www.rbb24.de/x", bild="", bild_alt="",
                           datum="", credit="", sprache="de"))
    erste = n.rangfolge(liste, _JETZT)
    assert [m.id for m in erste] == [m.id for m in n.rangfolge(liste, _JETZT)]
    assert sorted(m.id for m in erste) == sorted(m.id for m in liste), "nichts geht verloren"
    assert "favorit" not in " ".join(n.asdict(erste[0])).lower()
    assert set(n.asdict(erste[0])) == {
        "id", "quelle", "quelle_name", "titel", "anriss", "link", "bild", "bild_alt", "datum",
        "credit", "sprache"}, "kein Feld verraet, wer bevorzugt wird"


def test_finden_takes_only_ids_from_the_list(monkeypatch) -> None:
    _quellen(monkeypatch)
    ergebnis = n.neueste("de", client=object(), jetzt=1.0)  # type: ignore[arg-type]
    erste = ergebnis["meldungen"][0]
    assert n.finden(erste["id"])["link"] == erste["link"]
    assert n.finden("https://evil.example/") is None

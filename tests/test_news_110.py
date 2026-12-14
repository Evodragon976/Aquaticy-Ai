"""Aquaticy News 1.1.0: Aquaticy Standard schreibt Nachrichten, ohne Sprachmodell.

* ``schreiber`` waehlt die Saetze, die einen Text tragen, kuerzt und liest Seiten sicher.
* Standard schreibt einen Nachrichtenueberblick (auch zu einem Thema) aus den Meldungen der
  festen Quellen und fasst einen Artikel zusammen, wenn man eine Meldung antippt -- nur fuer
  Links auf den Hosts der Quellen.

Alles ohne Netz: Meldungen und Seiten sind nachgestellt.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from aquaticy import nachrichten as n
from aquaticy import schreiber, standard

JETZT = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

ARTIKEL = (
    "Der Bundestag hat am Freitag den Haushalt für das kommende Jahr beschlossen. "
    "Die Koalition stimmte nach langer Debatte mit großer Mehrheit für den Entwurf. "
    "Der Haushalt sieht höhere Ausgaben für Verteidigung und Infrastruktur vor. "
    "Die Opposition kritisierte die neuen Schulden scharf und sprach von einem Bruch der Regeln. "
    "Finanzminister und Kanzler verteidigten den Haushalt als notwendig in schwierigen Zeiten. "
    "Zum Seitenanfang. Jetzt Newsletter abonnieren und keine Meldung verpassen. "
    "Am Wetter ändert der Beschluss nichts, es bleibt in weiten Teilen des Landes trocken. "
    "Der Bundesrat muss dem Haushalt noch zustimmen, die Sitzung ist für nächste Woche geplant."
)


def _m(nr: int, quelle: str, titel: str, anriss: str, alter: float = 2.0) -> dict[str, Any]:
    return {"id": f"{quelle}-{nr}", "quelle": quelle, "quelle_name": n.NAMEN[quelle],
            "titel": titel, "anriss": anriss, "link": f"https://www.tagesschau.de/x/{nr}.html",
            "bild": "", "bild_alt": "", "datum": (JETZT - timedelta(hours=alter)).isoformat(),
            "credit": "", "sprache": "de"}


LISTE = {"meldungen": [
    _m(1, "tagesschau", "Krieg in der Ukraine: Neue Angriffe auf Kiew",
       "Russland hat Kiew in der Nacht mit Raketen angegriffen. Es gab mehrere Verletzte.", 1),
    _m(2, "zdf", "Ukraine: Selenskyj fordert mehr Luftabwehr",
       "Der ukrainische Präsident bittet die Verbündeten um mehr Systeme zur Luftabwehr.", 2),
    _m(3, "faz", "Haushalt im Bundestag beschlossen",
       "Der Bundestag hat den Haushalt für das nächste Jahr mit der Mehrheit der Koalition "
       "beschlossen.", 3),
    _m(4, "sz", "Ukraine-Krieg: Moskau kündigt Waffenruhe an",
       "Russland will über Weihnachten die Kämpfe in der Ukraine aussetzen.", 4),
    _m(5, "wdr", "Urteil in Münster: Geld aus Kitakasse veruntreut",
       "Er war Vater eines Kitakindes und hat fast 700.000 Euro veruntreut.", 5),
    _m(6, "welt", "Heilmittel gegen seltene Krankheit entdeckt",
       "Forscher berichten von einem Durchbruch bei einer bisher unheilbaren Krankheit.", 6),
    _m(7, "rbb", "Berliner Tafel sucht Helfer", "", 7),
], "stand": "2026-12-14T11:00:00+00:00"}


def _meldungen(sprache: str) -> dict[str, Any]:
    return LISTE


@pytest.fixture(autouse=True)
def _leer(monkeypatch: pytest.MonkeyPatch) -> None:
    n._SPEICHER.clear()
    monkeypatch.setattr(standard, "holen_json", lambda url: None)  # nie ins Netz


# -- schreiber -----------------------------------------------------------------------------

def test_the_key_sentences_carry_the_text_and_keep_its_order() -> None:
    kern = schreiber.kernsaetze(ARTIKEL, anzahl=3)
    assert len(kern) == 3 and all(s in ARTIKEL for s in kern), "nichts wird erfunden"
    assert [ARTIKEL.index(s) for s in kern] == sorted(ARTIKEL.index(s) for s in kern)
    text = " ".join(kern)
    assert "Haushalt" in text
    assert "Newsletter" not in text and "Seitenanfang" not in text, "Zeilenmuell faellt weg"


def test_a_question_pulls_matching_sentences_up() -> None:
    kern = schreiber.kernsaetze(ARTIKEL, anzahl=1, frage="Was sagt die Opposition?")
    assert "Opposition" in kern[0]


def test_summary_bullets_and_keywords_are_short_and_stable() -> None:
    assert schreiber.zusammenfassung(ARTIKEL, 2) == schreiber.zusammenfassung(ARTIKEL, 2)
    punkte = schreiber.stichpunkte(ARTIKEL, 4)
    assert 1 <= len(punkte) <= 4 and all(len(p) <= 171 for p in punkte)
    assert "Haushalt" in schreiber.schluesselwoerter(ARTIKEL, 5)
    assert schreiber.kuerzen("Ein langer Satz " * 20, 40).endswith("…")
    assert len(schreiber.kuerzen("Ein langer Satz " * 20, 40)) <= 40
    assert schreiber.kernsaetze("") == [] and schreiber.zusammenfassung("zu kurz") == ""


def test_pages_are_only_read_from_https_on_allowed_hosts() -> None:
    html = "<html><head><title>Titel</title></head><body><article>" + "".join(
        f"<p>{s}</p>" for s in ARTIKEL.split(". ")) + "</article></body></html>"
    gerufen: list[str] = []

    def holen(url: str) -> str:
        gerufen.append(url)
        return html

    titel, text = schreiber.seite_lesen("https://www.tagesschau.de/a.html",
                                        hosts=("www.tagesschau.de",), holen=holen)
    assert titel == "Titel" and "Haushalt" in text and gerufen
    gerufen.clear()
    for url in ("http://www.tagesschau.de/a.html", "https://evil.example/a.html",
                "https://user:pw@www.tagesschau.de/a.html", "https://www.tagesschau.de:8443/a",
                "ftp://www.tagesschau.de/a", "javascript:alert(1)", ""):
        assert schreiber.seite_lesen(url, hosts=("www.tagesschau.de",), holen=holen) == ("", "")
    assert gerufen == [], "ausserhalb der Hosts wird nichts abgerufen"
    assert schreiber.seite_lesen("https://www.tagesschau.de/a",
                                 hosts=("www.tagesschau.de",),
                                 holen=lambda u: 1 / 0) == ("", ""), "nie eine Ausnahme"


# -- Standard schreibt Nachrichten -------------------------------------------------------------

def test_standard_writes_an_overview_with_an_intro_sentence_and_sources() -> None:
    text = standard.antwort("Was gibt es Neues?", meldungen=_meldungen, jetzt=JETZT)
    assert text.startswith("**Die wichtigsten Nachrichten** (Stand 14.12., 12:00 Uhr):")
    assert "Im Mittelpunkt steht heute die Lage in der Ukraine: 3 Meldungen" in text
    erste = text.index("Krieg in der Ukraine")
    assert erste < text.index("Haushalt im Bundestag") < text.index("Heilmittel")
    assert "[Krieg in der Ukraine: Neue Angriffe auf Kiew](https://www.tagesschau.de/x/1.html)" \
        in text
    assert "(tagesschau, vor 1 Std.)" in text
    assert "Quellen: tagesschau, ZDFheute" in text and "fasse ich den Artikel" in text
    assert text.count("](https://") == 6, "sechs Meldungen, jede ein Link auf ihre Quelle"
    assert "Berliner Tafel" not in text, "mehr als sechs zeigt die Übersicht nicht"


def test_standard_writes_a_topic_digest_with_a_short_summary() -> None:
    text = standard.antwort("Nachrichten zur Ukraine", meldungen=_meldungen, jetzt=JETZT)
    assert text.startswith("**Aktuelles zu „ukraine“** (3 Meldungen")
    assert "**Kurz gesagt:**" in text
    assert "Haushalt" not in text and "Kitakasse" not in text, "nur passende Meldungen"
    text = standard.antwort("Was ist in der Ukraine passiert?", meldungen=_meldungen, jetzt=JETZT)
    assert "Aktuelles zu „ukraine“" in text


def test_a_topic_without_a_story_says_so_honestly() -> None:
    text = standard.antwort("Nachrichten zu Quantenfußball", meldungen=_meldungen, jetzt=JETZT)
    assert "keine Meldung gefunden" in text and "quantenfussball" in text


def test_the_english_overview_and_topic_digest() -> None:
    text = standard.antwort("news about Ukraine", meldungen=_meldungen, jetzt=JETZT)
    assert text.startswith("**Latest on “ukraine”**") and "In short:" in text
    text = standard.antwort("What's the latest news?", meldungen=_meldungen, jetzt=JETZT)
    assert text.startswith("**Top news**") and "Sources:" in text


def test_without_meldungen_the_old_fixed_tagesschau_path_still_works() -> None:
    def holen(url: str) -> Any:
        return {"news": [{"title": "Alte Meldung", "shareURL": "https://www.tagesschau.de/a"}]}

    text = standard.antwort("Nachrichten", holen=holen)
    assert "Alte Meldung" in text and "tagesschau.de" in text


def test_an_empty_list_falls_back_to_the_old_path() -> None:
    def holen(url: str) -> Any:
        return {"news": [{"title": "Rueckfall", "shareURL": "https://www.tagesschau.de/a"}]}

    text = standard.antwort("Nachrichten", holen=holen, meldungen=lambda s: {"meldungen": []})
    assert "Rueckfall" in text


# -- Standard fasst eine Meldung zusammen ------------------------------------------------------

FRAGE = ("Fasse diese Nachricht kurz zusammen und nenne die Quelle: „Haushalt im Bundestag "
         "beschlossen“ (FAZ, https://www.faz.net/aktuell/politik/haushalt-100.html)")


def test_tapping_a_story_summarises_the_article_with_its_source() -> None:
    gelesen: list[str] = []

    def seite(url: str) -> tuple[str, str]:
        gelesen.append(url)
        return "Seitentitel", ARTIKEL

    text = standard.antwort(FRAGE, seite=seite)
    assert gelesen == ["https://www.faz.net/aktuell/politik/haushalt-100.html"]
    assert text.startswith("**[Haushalt im Bundestag beschlossen](https://www.faz.net/aktuell/")
    assert "Haushalt" in text and "Newsletter" not in text
    assert "Quelle: [FAZ](https://www.faz.net/aktuell/politik/haushalt-100.html)" in text
    assert "ohne Sprachmodell ausgewählt" in text, "ehrlich, wer hier schreibt"


def test_a_story_that_cannot_be_loaded_shows_its_teaser_and_says_so() -> None:
    link = "https://www.faz.net/aktuell/politik/haushalt-100.html"
    n._SPEICHER["de"] = (0.0, {"meldungen": [{**LISTE["meldungen"][2], "link": link,
                                                "quelle": "faz", "quelle_name": "FAZ"}]})
    text = standard.antwort(FRAGE, seite=lambda url: ("", ""))
    assert "Den ganzen Artikel konnte ich gerade nicht laden" in text
    assert "In der Meldung steht: Der Bundestag hat den Haushalt" in text


def test_the_english_card_question_gets_an_english_summary() -> None:
    frage = ('Summarize this news story briefly and name the source: "Budget passed" '
             "(BBC World, https://www.bbc.com/news/articles/c123)")
    text = standard.antwort(frage, seite=lambda url: ("T", ARTIKEL))
    assert "Source: [BBC World](https://www.bbc.com/news/articles/c123)" in text
    assert "Written by Aquaticy Standard" in text


@pytest.mark.parametrize("link", [
    "https://evil.example/artikel", "http://www.faz.net/aktuell/x",
    "https://www.faz.net.evil.example/x", "https://user:pw@www.faz.net/x",
    "https://www.faz.net:8443/x", "https://169.254.169.254/latest", "https://localhost/x",
])
def test_only_links_on_the_hosts_of_the_sources_are_ever_read(link: str) -> None:
    gelesen: list[str] = []

    def seite(url: str) -> tuple[str, str]:
        gelesen.append(url)
        return "T", ARTIKEL

    standard.antwort(f"Fasse das zusammen: {link}", seite=seite, holen=lambda u: None)
    assert gelesen == [], "eine fremde Adresse aus der Frage wird nie geladen"

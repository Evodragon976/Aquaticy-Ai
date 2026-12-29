"""20.4.1: Fragen an eine Datei -- Betraege, Fristen, Tabellen, Bilder, ohne Sprachmodell."""

from __future__ import annotations

import io
import time
from typing import Any

import pytest

from aquaticy import anhang, dokumente, max_antwort, schreiber, tabellen, web
from aquaticy.agent import Agent
from aquaticy.injection import wrap_attachment
from tests.test_agent import toolbox  # noqa: F401
from tests.test_v2030_anhang import LISTE, VERTRAG, Netz, _daran
from tests.test_v2030_dateien import ereignisse, mensch  # noqa: F401

RECHNUNG = """Stadtwerke Bremen
Musterweg 1, 28195 Bremen

Rechnung Nr. 4711

Strom 210 kWh 63,00 €
19 % MwSt. 14,35 €
Rechnungsbetrag 89,85 €

Bitte überweisen Sie bis zum 29.12.2026 auf DE02 1203 0000 0000 2020 51.
Tel. 0421 123456
"""
LEBENSLAUF = ("Lebenslauf\n\nMax Muster, geboren am 3. Mai 1990 in Bremen.\nAusbildung zum Koch "
              "von 2008 bis 2011.\nSprachen: Deutsch, Englisch, Spanisch.\n")
VEREIN = ("Der Verein wurde im Jahr 1950 von zwölf Eisenbahnern gegründet, die nach der\nArbeit "
          "gemeinsam Musik machen wollten. Heute hat er 240 Mitglieder. Die\ngrößte Abteilung ist "
          "das Blasorchester. Es probt im 2. Obergeschoss links.\n\nDer Beitrag beträgt 60 Euro "
          "im Jahr. Der Eintritt zum Konzert ist frei.\n")
MIETE = ("Vermietet wird die Wohnung in der Hauptstraße 12, 28195 Bremen, 2. Obergeschoss links. "
         "Sie hat 3 Zimmer und ist 74 m² groß.\nDer Mieter kann mit einer Frist von drei Monaten "
         "kündigen.\nHunde brauchen die Zustimmung der Vermieterin.\nBitte geben Sie beim Auszug "
         "alle Schlüssel zurück.\n")
REZEPT = ("Apfelkuchen\n\nZutaten:\n- 250 g Mehl\n- 5 Äpfel\n\nZubereitung:\nMehl und Butter "
          "verkneten.\nBei 180 Grad 45 Minuten backen.\n")


@pytest.mark.parametrize(("name", "text", "frage", "drin", "nicht"), [
    # Woerter aus dem Namen der Datei zaehlten vorher als gesuchte Woerter.
    ("Rechnung Mai.txt", RECHNUNG, "Wann ist die Rechnung vom Mai fällig?", "29.12.2026", "4711"),
    ("Rechnung Mai.txt", RECHNUNG, "Wie hoch ist die Rechnung?", "89,85 €", "4711"),
    ("scan.txt", RECHNUNG, "Wie hoch ist die Rechnung?", "89,85 €", "4711"),
    ("Lebenslauf.txt", LEBENSLAUF, "Welche Sprachen spricht Max?", "Spanisch", "Koch"),
    # Fuellwoerter ebenso.
    ("Vertrag.txt", VERTRAG, "Kannst du mir sagen, was zur Kündigung drinsteht?",
     "drei Monate zum Monatsende", "Kaution"),
    ("Vertrag.txt", VERTRAG, "Schau nach, wie hoch die Kaution ist", "1.950,00 €", "Kaltmiete"),
    # Dasselbe mit anderen Worten.
    ("a.txt", RECHNUNG, "Bis wann muss ich zahlen?", "29.12.2026", "Tel."),
    ("a.txt", RECHNUNG, "Wie hoch ist die Mehrwertsteuer?", "14,35 €", "63,00"),
    ("a.txt", RECHNUNG, "Welche Telefonnummer steht da?", "0421 123456", "MwSt."),
    ("a.txt", RECHNUNG, "Gib mir die IBAN", "DE02 1203", "MwSt."),
    ("a.txt", LEBENSLAUF, "Wann hat er Geburtstag?", "3. Mai 1990", "2008"),
    # Zahlwoerter sind auch Zahlen, die Nummer eines Paragrafen ist keine Antwort.
    ("a.txt", VERTRAG, "In wie vielen Raten kann ich die Kaution zahlen?", "drei Raten", "§"),
    ("a.txt", VERTRAG, "Bis wann muss die Miete gezahlt werden?", "dritten Werktag", "650"),
    # Zu einer Ueberschrift gehoert, was darunter steht.
    ("a.txt", REZEPT, "Welche Zutaten brauche ich?", "Zutaten: 250 g Mehl, 5 Äpfel", "backen"),
    ("a.txt", REZEPT, "Wie viel Mehl brauche ich?", "250 g Mehl", "verkneten"),
    ("a.txt", RECHNUNG, "Von wem ist die Rechnung?", "Stadtwerke Bremen", "MwSt."),
    ("a.txt", RECHNUNG, "Bis wann muss ich die Rechnung zahlen?", "bis zum 29.12.2026", "4711"),
    ("a.txt", "Milch\nBrot\n12 Eier\nKäse\n", "Wie viele Eier brauche ich?", "- 12 Eier", "Käse"),
    # Die Zeilen einer Textdatei enden mitten im Satz.
    ("a.txt", VEREIN, "Wann wurde der Verein gegründet?", "die nach der Arbeit gemeinsam", "240"),
    ("a.txt", VEREIN, "Wo wird geprobt?", "Es probt im 2. Obergeschoss links.", "1950"),
    ("a.txt", VEREIN, "Was kostet der Eintritt?", "Der Eintritt zum Konzert ist frei.", "60 Euro"),
    # Ein Mass, eine Zahl davor, ein Wort in zwei Teilen.
    ("a.txt", MIETE, "Wie groß ist die Wohnung?", "74 m² groß", "Frist"),
    ("a.txt", MIETE, "Wie viele Zimmer hat die Wohnung?", "Sie hat 3 Zimmer", "Hauptstraße"),
    ("a.txt", MIETE, "Wie lange ist die Kündigungsfrist?", "Frist von drei Monaten", "Zimmer"),
    ("a.txt", MIETE, "Was muss ich zurückgeben?", "geben Sie beim Auszug alle Schlüssel zurück",
     "Hunde")])
def test_the_answer_stands_in_the_file(name: str, text: str, frage: str, drin: str,
                                       nicht: str) -> None:
    netz = Netz()
    antwort = netz.frag(_daran(name, text) + "\n\n" + frage)
    assert drin in antwort and nicht not in antwort, antwort
    assert not netz.gesehen


@pytest.mark.parametrize("frage", [
    "Wie hoch ist der Rabatt?", "Wer ist der Anwalt?", "Was steht zu Haustieren drin?",
    "Welche Hausnummer hat das Finanzamt?", "Wann ist die Hochzeit?", "Ist Rauchen erlaubt?"])
def test_what_is_not_there_is_not_made_up(frage: str) -> None:
    antwort = Netz().frag(_daran("Rechnung.txt", RECHNUNG) + "\n\n" + frage)
    assert "Dazu steht in" not in antwort, antwort


def test_as_many_sentences_as_asked() -> None:
    """Vorher waren es immer drei Saetze und fuenf Stichpunkte."""
    text = "\n".join((
        "Absatz: Der Garten hinter dem alten Rathaus bekommt im Frühling neue Bäume.",
        "Absatz: Im Hafen liegen zurzeit zwölf Schiffe aus verschiedenen Ländern.",
        "Absatz: Das Museum zeigt Bilder einer Malerin, die kaum jemand kennt.",
        "Absatz: Am Bahnhof fahren wegen Bauarbeiten weniger Züge nach Hamburg.",
        "Absatz: Das Theater sucht Kinder für ein Stück über Piraten und Sterne.",
        "Absatz: Die Stadt rechnet mit höheren Ausgaben für Schulen und Straßen."))
    for frage, anzahl in (("Fass das in zwei Sätzen zusammen", 2), ("Zusammenfassung in 4 "
                                                                    "Sätzen", 4),
                          ("Fass das in einem Satz zusammen", 1), ("Fasse zusammen", 3),
                          ("Summarize this in two sentences", 2)):
        antwort = Netz().frag(_daran("a.txt", text) + "\n\n" + frage)
        assert antwort.count("Absatz") == anzahl, (frage, antwort)
    assert Netz().frag(f"3 Stichpunkte:\n{text}").count("\n- ") == 3


def test_empty_lines_count_too() -> None:
    code = "import x\n\n\ndef a(b):\n    return b\n\n\nclass C:\n    pass\n"
    assert "hat **9 Zeilen**" in Netz().frag(_daran("a.py", code) + "\n\nWie viele Zeilen hat der "
                                                                    "Code?")
    assert "a(b)\nclass C" in Netz().frag(_daran("a.py", code) + "\n\nWelche Funktionen gibt es?")
    assert "Zeilen: **3**" in Netz().frag("Zähle:\nEins\n\nZwei")
    assert "weiß ich nicht" in Netz().frag(_daran("a.txt", code) + "\n\nWie viele Seiten hat das?")


# -- Tabellen -------------------------------------------------------------------------------------

UMSATZ = ("Produkt;Umsatz;Datum\nTee;1.250,50 €;03.02.2026\nKaffee;980,00 €;11.01.2026\nKakao;12,"
          "00 €;")


@pytest.mark.parametrize(("tabelle", "frage", "drin"), [
    (LISTE, "Sortiere nach Betrag", "Name;Ort;Betrag\nBob;Bremen;5,00\nMüller;Köln;12,50\nAda;"),
    (LISTE, "Sortiere nach Betrag absteigend", "Name;Ort;Betrag\nAda;London;36,00\nMüller;"),
    (LISTE, "Sortiere die Tabelle alphabetisch", "Name;Ort;Betrag\nAda;London;36,00\nBob;"),
    (UMSATZ, "Sortiere nach Datum", "Kaffee;980,00 €;11.01.2026\nTee;1.250,50 €;03.02.2026\nKakao"),
    (LISTE, "Wer hat den höchsten Betrag?", "Betrag: 36,00**\n\n```\nName;Ort;Betrag\nAda;London"),
    (LISTE, "Wer hat am wenigsten?", "Bob;Bremen;5,00"),
    (LISTE, "Was ist die Summe der Beträge?", "**Summe von Betrag: 53,50** (3 Werte)"),
    (LISTE, "Wie hoch ist der Durchschnitt?", "**Durchschnitt von Betrag: 17,83**"),
    (UMSATZ, "Was ist der Umsatz insgesamt?", "**Summe von Umsatz: 2.242,50 €**"),
    (LISTE, "Wie viele Kunden sind es?", "**3 Einträge**"),
    (LISTE, "Wie viele Spalten hat die Tabelle?", "**3 Spalten**"),
    (LISTE, "Wer wohnt in Köln?", "Müller;Köln;12,50"),
    ("Item,Price\nTea,2.50\nCake,4.00", "What is the most expensive item?", "Price: 4.00")])
def test_a_table_can_count(tabelle: str, frage: str, drin: str) -> None:
    """Vorher: nach dem Alphabet sortiert, die Kopfzeile am Ende, zum Höchsten nur der Kopf."""
    netz = Netz()
    antwort = netz.frag(_daran("liste.csv", tabelle) + "\n\n" + frage)
    assert drin in antwort, antwort
    assert not netz.gesehen


def test_a_table_does_not_guess() -> None:
    zwei = anhang.Datei("a.csv", "Name;Menge;Gewicht\nA;1;5\nB;2;4")
    assert tabellen.antwort("Was ist am höchsten?", zwei, False) == "", "welche Spalte?"
    assert "Menge: 3" in tabellen.antwort("Summe?", zwei, False) and "Gewicht: 9" in \
        tabellen.antwort("Summe?", zwei, False)
    assert tabellen.antwort("Fass die Tabelle zusammen", zwei, False) == ""
    assert tabellen.antwort("Sortiere nach Farbe", zwei, False) == ""
    boese = anhang.Datei("a.csv", "[x](https://b.example);Wert\nA;5\nB;7")
    assert "](" not in tabellen.antwort("Was ist die Summe?", boese, False)


@pytest.mark.parametrize("stueck", ["a;", "1;2\n", "=SUM(1;", "x\n", "9" * 50 + ";"])
def test_a_huge_table_does_not_stall(stueck: str) -> None:
    import time

    beginn = time.perf_counter()
    datei = anhang.Datei("a.csv", (stueck * 20_000)[:20_000])
    for frage in ("Summe?", "Sortiere nach Spalte", "Wie viele Einträge?", "Was ist am höchsten?"):
        tabellen.antwort(frage, datei, False)
    assert time.perf_counter() - beginn < 3


def test_two_files_are_shown_side_by_side() -> None:
    zwei = wrap_attachment("[Datei a.txt]\nMiete 500 Euro.\n\n[Datei b.txt]\nMiete 700 Euro.")
    antwort = Netz().frag(zwei + "\n\nVergleiche die beiden Dateien")
    assert "kein Sprachmodell" in antwort and "500 Euro" in antwort and "700 Euro" in antwort


# -- Bilder ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("modell", ["aquaticy/standard", "aquaticy/max"])
def test_a_picture_without_a_vision_model(mensch: Agent, modell: str) -> None:  # noqa: F811
    """Vorher stand "litellm.BadRequestError: LLM Provider NOT provided" im Chat."""
    from PIL import Image

    puffer = io.BytesIO()
    Image.new("RGB", (4, 3), "blue").save(puffer, "JPEG")
    mensch.settings.model = modell
    block = web.ChatSession()._one_attachment(mensch, "foto.jpg", puffer.getvalue())
    assert "litellm" not in block and "Provider" not in block
    antwort = mensch.ask(f"{wrap_attachment(block)}\n\nWas ist auf dem Bild?", stream=False).answer
    assert "**foto.jpg** kann ich nicht ansehen. Dafür brauche ich ein Vision-Modell." in antwort
    englisch = Netz().frag(f"{wrap_attachment(block)}\n\nWhat is in this picture?")
    assert "I need a vision model" in englisch


def test_a_failing_vision_model_gives_a_short_reason(monkeypatch: Any,
                                                     mensch: Agent) -> None:  # noqa: F811
    from aquaticy import metering

    def kaputt(*_: Any, **__: Any) -> Any:
        raise RuntimeError("Zeile eins\nZeile zwei " + "x" * 5000)
    monkeypatch.setattr(metering, "completion", kaputt)
    block = web.ChatSession()._one_attachment(mensch, "a.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    assert "\n" not in block and len(block) < 400, "der Kopf einer Datei ist eine Zeile"
    assert max_antwort.anhang.trennen(wrap_attachment(block))[1][0].name == "a.png"


# -- Was nicht drinsteht --------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "frage", "antwort"), [
    # Vorher: "Hunde und Katzen brauchen die Zustimmung".
    (VERTRAG, "Darf ich rauchen?", "Zu „rauchen“ finde ich in der Datei nichts."),
    (MIETE, "Was steht auf Seite 2?", "Wo in **a.txt** eine Seite beginnt, weiß ich nicht."),
    # Ein Einkaufszettel ist so kurz, dass er sich selbst zeigt.
    ("Milch\nBrot\n", "Was muss ich kaufen?", "Dazu finde ich in der Datei nichts.\n\n**Das steht "
                                              "in a.txt:**\n\nMilch\n\nBrot")])
def test_own_questions_stay_with_the_file(text: str, frage: str, antwort: str) -> None:
    """Zu diesen Fragen suchte Aquaticy vorher im Netz: "kaufen", "Was steht auf Seite 2?" """
    netz = Netz()
    assert netz.frag(f"{_daran('a.txt', text)}\n\n{frage}").startswith(antwort)
    assert not netz.gesehen


def test_general_questions_still_use_the_web() -> None:
    netz = Netz()
    netz.frag(f"{_daran('a.txt', MIETE)}\n\nWer hat die Glühbirne erfunden?")
    assert netz.gesehen


@pytest.mark.parametrize(("frage", "antwort"), [
    ("Wie viele Bananen sind es?",
     "„Bananen“ steht nicht in der Tabelle. Sie hat insgesamt **3 Einträge**."),
    ("How many bananas are there?",
     "The table doesn't mention “bananas”. It has **3 entries** in total."),
    ("Wie viele Kunden wohnen in Köln?", "**1 von 3 Einträgen passt:**")])
def test_a_table_does_not_count_what_is_not_there(frage: str, antwort: str) -> None:
    """Vorher: "Die Tabelle hat 3 Einträge." """
    assert Netz().frag(f"{_daran('kunden.csv', LISTE)}\n\n{frage}").startswith(antwort)


# -- Lesen in Saetzen -----------------------------------------------------------------------------

@pytest.mark.parametrize("satz", [
    "Sie wohnt in 28195 Bremen, 2. Stock.", "Dazu kommen 19 % MwSt. 14,35 Euro.",
    "Er schrieb über den 2. Weltkrieg."])
def test_a_dot_is_not_always_the_end(satz: str) -> None:
    assert schreiber.saetze(f"{satz} Danach kam nichts mehr hinzu.", kurz=10) == [
        satz, "Danach kam nichts mehr hinzu."]
    assert schreiber.saetze("Die Miete kommt am 2. Der Mieter zahlt sie immer.", kurz=10) == [
        "Die Miete kommt am 2.", "Der Mieter zahlt sie immer."]


def test_a_page_full_of_dots_does_not_stop_the_server() -> None:
    """Eine Webseite aus lauter "A. A. A." (40 KB) hielt Aquaticy 30 Sekunden an."""
    beginn = time.monotonic()
    for muster in ("A. ", "1. ", "Dr. ", "Nr. 1 ", "im 2. "):
        schreiber.saetze(muster * (40_000 // len(muster)))
    assert time.monotonic() - beginn < 5


def test_a_greeting_is_no_keyword() -> None:
    brief = "Sehr geehrte Frau Muster,\n\n" + VEREIN * 2 + "\nMit freundlichen Grüßen\nAnna Huber"
    worte = {w.lower() for w in schreiber.schluesselwoerter(brief, 12)}
    assert "verein" in worte and not worte & {"sehr", "geehrte", "frau", "grüßen", "freundlichen"}
    # Dieselben Woerter mitten im Text zaehlen weiter.
    satz = "Das Kind bekommt Kindergeld. Für jedes Kind gibt es Geld. Das Kind geht zur Schule."
    assert schreiber.schluesselwoerter(satz, 1) == ["Kind"]


def test_love_and_children_are_not_filler_words() -> None:
    liebe = "Liebe ist ein starkes Gefühl der Zuneigung zu einem anderen Menschen."
    assert schreiber.antwortsaetze(f"{liebe} Der Begriff ist alt.", "Was ist Liebe?", 1) == [liebe]
    satz = "Die Frau rettete ihr Kind aus dem Fluss."
    assert schreiber.kernsaetze(satz, 1) == [satz]


def test_the_date_of_a_mail_can_be_read() -> None:
    mail = ("From: Anna <anna@example.com>\nSubject: Treffen\nDate: Tue, 22 Dec 2026 10:00:00 "
            "+0100\n\nHallo Max,\nwir treffen uns.\nAnna\n")
    dok = dokumente.oeffnen("a.eml", mail.encode())
    assert dict(dok.fakten)["Datum"] == "22.12.2026, 10:00 Uhr"
    assert dok.text.split("\n") == ["Hallo Max,", "wir treffen uns.", "Anna"]

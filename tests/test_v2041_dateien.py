"""20.4.1: Dateien im Chat -- was gemeint ist, was in die Datei kommt und was nie eine wird."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import anhang, dateien, drive_chat, web
from aquaticy.agent import Agent
from aquaticy.config import Settings
from aquaticy.dateien import Wunsch, erstellen, gewuenscht, name_fuer, ohne_inhalt
from tests.test_agent import ScriptedLLM, _message, _tool_call, toolbox  # noqa: F401
from tests.test_v2030_anhang import _daran
from tests.test_v2030_dateien import ereignisse, mensch  # noqa: F401

# -- Was ist gemeint? -----------------------------------------------------------------------------


@pytest.mark.parametrize(("satz", "ende"), [
    ("Kann ich das als PDF haben?", "pdf"), ("Könnte ich das bitte als Word bekommen?", "docx"),
    ("Gibt es das auch als PDF?", "pdf"), ("Geht das auch als Word?", "docx"),
    ("Hast du das auch als PDF?", "pdf"), ("Kann ich davon eine PDF haben?", "pdf"),
    ("Can I have that as a PDF?", "pdf"), ("Do you have that as a PDF?", "pdf"),
    ("Schick mir das per PDF", "pdf"), ("Druck das als PDF", "pdf"), ("Nochmal als Word", "docx"),
    ("Bitte noch mal, aber als PDF", "pdf"), ("Das bitte im PDF-Format", "pdf"),
    ("Mir wäre das als PDF lieber", "pdf"), ("Und jetzt noch als Word-Datei", "docx"),
    ("Trag das in eine Excel-Tabelle ein", "xlsx"), ("Das bitte als Tabelle in Excel", "xlsx"),
    ("Schick mir das nicht als PDF, sondern als Word", "docx"),
    ("Turn this into a Word file", "docx")])
def test_the_last_answer_is_meant(satz: str, ende: str) -> None:
    wunsch = gewuenscht(satz)
    assert wunsch is not None and (wunsch.ende, wunsch.davor) == (ende, True)


@pytest.mark.parametrize(("satz", "ende", "rest"), [
    ("Erstelle eine Einladung zum Geburtstag im PDF-Format", "pdf",
     "Erstelle eine Einladung zum Geburtstag"),
    ("Schreib einen Brief und mach eine PDF daraus", "pdf", "Schreib einen Brief"),
    ("Schreib einen Brief an Oma und speichere ihn als PDF", "pdf", "Schreib einen Brief an Oma"),
    ("Ich möchte, dass du mir eine Kündigung als PDF schreibst", "pdf",
     "Ich möchte, dass du mir eine Kündigung schreibst"),
    ("Mach mir aus einer Excel-Datei eine PDF", "pdf", "Mach mir aus einer Excel-Datei"),
    ("Schreib die Planeten in eine Excel-Tabelle", "xlsx", "Schreib die Planeten"),
    ("Schreib eine Urkunde mit dem Namen Anna als PDF", "pdf",
     "Schreib eine Urkunde mit dem Namen Anna"),
    ("Schreib einen Brief an eine Firma namens Müller als PDF", "pdf",
     "Schreib einen Brief an eine Firma namens Müller"),
    ("Ich habe Hunger und brauche ein Rezept als PDF", "pdf",
     "Ich habe Hunger und brauche ein Rezept")])
def test_the_order_stays_whole(satz: str, ende: str, rest: str) -> None:
    wunsch = gewuenscht(satz)
    assert wunsch is not None and (wunsch.ende, wunsch.rest, wunsch.davor) == (ende, rest, False)


@pytest.mark.parametrize("satz", [
    "Ich habe die Rechnung als PDF bekommen, was soll ich tun?",
    "Ich habe den Vertrag als PDF, kannst du ihn zusammenfassen?",
    "Mein Chef will das als PDF, was sage ich ihm?", "Ich möchte eine PDF bearbeiten",
    "Kannst du eine PDF bearbeiten?", "Kannst du eine PDF unterschreiben?",
    "Suche ein Programm, das eine PDF in Word umwandelt",
    "Schreib mir ein Skript, das CSV-Dateien in PDF umwandelt",
    "Schreib ein Programm, das die Ergebnisse in eine CSV-Datei schreibt",
    "Schreibe eine Geschichte über eine Datei, die verloren ging",
    "Zeig mir, wie ich eine Webseite als PDF speichere", "Erkläre mir den SVERWEIS in Excel",
    "Nenne mir 10 Tastenkürzel in Excel", "Ich brauche Hilfe mit einer Excel-Datei",
    "Ich schreibe gerade eine Bewerbung in Word", "Stelle mir Fragen zum Word-Dokument",
    "Ich mache eine Liste in Excel. Welche Spalten brauche ich?",
    "Füge Butter zur Datei hinzu", "Mach Stichpunkte zur Datei", "Bitte nicht als PDF",
    "Gibt es das Buch auch als PDF?", "Kann ich eine PDF als Word speichern?",
    "Write a script to convert CSV to PDF", "Describe the movie in a word",
    "I got the invoice as a PDF, what should I do?", "I need help with an Excel file",
    "Create a link to the file"])
def test_a_mention_is_no_wish(satz: str) -> None:
    """Vorher legte Aquaticy mit jedem Modell ungefragt eine Datei unter die Antwort."""
    assert gewuenscht(satz) is None


@pytest.mark.parametrize(("satz", "ende", "name", "davor"), [
    ("Mach daraus eine PDF mit dem Namen Einkauf", "pdf", "Einkauf", True),
    ("Nenn die Datei Einkauf und mach eine PDF daraus", "pdf", "Einkauf", True),
    ("Speichere es unter dem Namen Einkauf.pdf", "pdf", "Einkauf.pdf", True),
    ("Speichere das unter Einkauf.pdf ab", "pdf", "Einkauf.pdf", True),
    ("Schreib das in Einkauf.txt", "txt", "Einkauf.txt", True),
    ("Schreib eine Einladung als PDF und nenne sie Feier", "pdf", "Feier", False),
    ("Schreib einen Brief und nenn die Datei Oma.pdf", "pdf", "Oma.pdf", False),
    ("Save it as a PDF called Shopping", "pdf", "Shopping", True)])
def test_the_file_gets_the_name_you_say(satz: str, ende: str, name: str, davor: bool) -> None:
    wunsch = gewuenscht(satz)
    assert wunsch is not None
    assert (wunsch.ende, wunsch.name, wunsch.davor) == (ende, name, davor)
    assert name_fuer(wunsch, ende, "# Titel\n\nText").startswith(name.partition(".")[0] + ".")


def test_several_formats_at_once() -> None:
    def formate(satz: str) -> tuple[str, ...]:
        wunsch = gewuenscht(satz)
        return (wunsch.ende, *wunsch.mehr) if wunsch and wunsch.davor else ()
    assert formate("Mach daraus eine PDF und eine Word-Datei") == ("pdf", "docx")
    assert formate("Als PDF und als Word bitte") == ("pdf", "docx")
    assert formate("Mach daraus eine PDF, eine Word-Datei und eine Excel-Tabelle") == (
        "pdf", "docx", "xlsx")
    assert formate("Mach daraus eine PDF oder Word-Datei") == ("pdf",), "eine reicht"


@pytest.mark.parametrize(("frage", "inhalt", "name"), [
    ("Schreib eine Kündigung", "Betreff: Kündigung [Vertrag angeben]\n\nText", "Kündigung.pdf"),
    ("Kannst du mir eine Packliste machen?", "Zelt und Kocher", "Packliste.pdf"),
    ("Was brauche ich?", "**Packliste für die Reise**\n\n1. Ausweis", "Packliste für die "
                                                                      "Reise.pdf"),
    ("Schreib eine Packliste als PDF", "Zelt und Kocher", "Packliste.pdf"),
    ("Lies [das](https://a.example)", "# Der [Link](https://a.example)\n\nText",
     "Der Link https a.example.pdf")])
def test_a_file_name_says_what_is_inside(frage: str, inhalt: str, name: str) -> None:
    """Vorher: "Kündigung Vertrag angeben.pdf" und "Packliste machen.docx"."""
    assert name_fuer(Wunsch("pdf", "", True), "pdf", inhalt, frage) == name


@pytest.mark.parametrize("stueck", ["noch ", "eine pdf und ", "habe ", "in word ", "wie ich ",
                                    "ein skript in pdf ", "nenn die datei ", ", was ", "die liste ",
                                    "nicht als pdf, sondern ", "mit dem text ", "möchte eine pdf "])
def test_no_built_message_stalls(stueck: str) -> None:
    beginn = time.perf_counter()
    for vorn in ("", "Erstelle ", "Kann ich das ", "Ich möchte eine PDF "):
        gewuenscht(vorn + stueck * (2000 // len(stueck)))
        ohne_inhalt(stueck * 5000)
    assert time.perf_counter() - beginn < 2


# -- Was nie eine Datei wird ----------------------------------------------------------------------

@pytest.mark.parametrize("frage", [
    "Wetter in Berlin als PDF", "Nachrichten von heute als Word-Datei",
    "Wie spät ist es in Tokio als PDF", "Weather in London as a PDF", "Latest news as a PDF",
    "100 Euro in Dollar als PDF", "Schreib ein Gedicht über den Herbst als PDF",
    "Mach eine Tabelle mit den Planeten als Excel", "Vergleiche Hund und Katze als PDF"])
@pytest.mark.parametrize("modell", ["aquaticy/standard", "aquaticy/max"])
def test_an_error_or_refusal_never_becomes_a_file(mensch: Agent, modell: str,  # noqa: F811
                                                  frage: str) -> None:
    """Vorher lag "Der Wetterdienst antwortet gerade nicht" als "Wetter in Berlin.pdf" im Chat."""
    mensch.settings.model = modell
    ergebnis = mensch.ask(frage, stream=False)
    assert ergebnis.answer and ergebnis.files == [], ergebnis.answer
    assert ohne_inhalt(ergebnis.answer)


DORT: Any = SimpleNamespace(ziel=SimpleNamespace(adresse="https://d.example"))


@pytest.mark.parametrize("antwort", [
    "Dabei kann ich dir leider nicht helfen.", "I'm sorry, but I can't help with that request.",
    "Fertig. **Brief.pdf** liegt unten zum Herunterladen.", "Das liegt schon in deinem Drive.",
    drive_chat.gespeichert([("Brief.pdf", "Wohnung")], DORT, False),
    drive_chat.gespeichert([("a.pdf", ""), ("b.pdf", "")], DORT, True),
    "Hier ist **Mietvertrag.txt** aus deinem Drive.", str(drive_chat.NUR_LESEN)])
def test_a_short_notice_has_no_content(antwort: str) -> None:
    assert ohne_inhalt(antwort)


@pytest.mark.parametrize("antwort", [
    "Das sind **144** Euro.", "# Packliste\n\n- Zelt\n- Schlafsack",
    "Sehr geehrte Damen und Herren,\n\nleider kann ich nicht helfen, weil ich an dem Tag "
    "verreist bin.\n\nViele Grüße", "Heute sind es in Berlin 5 Grad und es regnet.",
    "Dear Anna,\n\nI'm sorry, but I can't help with the move on Saturday.\n\nBest, Tom",
    "Fertig werden ist schwer. Hier sind fünf Tipps gegen Aufschieben: Fang klein an."])
def test_a_real_text_still_becomes_one(antwort: str) -> None:
    assert not ohne_inhalt(antwort)


# -- "Mach daraus eine Word-Datei" ----------------------------------------------------------------

def _text(agent: Agent, datei: dict[str, Any]) -> str:
    name, daten = dateien.laden(agent.settings.data_dir, datei["id"]) or ("", b"")
    return dateien.als_text(name, daten) or ""


def test_the_file_is_meant_not_the_sentence_about_it(monkeypatch: Any,
                                                     mensch: Agent) -> None:  # noqa: F811
    """Vorher stand in der Word-Datei nur "Fertig! Die Packliste liegt als PDF im Chat."."""
    llm = ScriptedLLM(
        _message(tool_calls=[_tool_call("create_file", {
            "filename": "Packliste.pdf", "content": "# Packliste\n\n- Zelt\n- Schlafsack\n\n"
                                                    "| A | B |\n|---|---|\n| 1 | 2 |"})]),
        _message(content="Fertig! Die Packliste liegt als PDF im Chat."),
        _message(content="Gern! Sag einfach Bescheid, wenn du noch etwas brauchst."))
    monkeypatch.setattr("litellm.completion", llm)
    mensch.ask("Schreib mir eine Packliste fürs Zelten als PDF", stream=False)
    ergebnis = mensch.ask("Mach daraus eine Word-Datei", stream=False)
    assert [f["name"] for f in ergebnis.files] == ["Packliste.docx"] and len(llm.calls) == 2
    assert "Schlafsack" in _text(mensch, ergebnis.files[0])
    mensch.ask("Danke", stream=False)
    ergebnis = mensch.ask("Und jetzt noch als Excel", stream=False)
    assert "1 | 2" in _text(mensch, ergebnis.files[0]), "die Tabelle aus derselben Datei"


def test_after_reopening_the_chat_it_is_still_that_file(
        settings: Settings, mensch: Agent) -> None:  # noqa: F811
    fertig = erstellen("Plan.pdf", "# Plan\n\nMontag: Sport")
    eintrag = dateien.ablegen(settings.data_dir, fertig.name, fertig.daten, fertig.quelle)
    web._resume(mensch, "s1", [SimpleNamespace(question="Mach einen Plan als PDF", answer="Fertig!",
                                               meta={"files": [eintrag]})], False)
    ergebnis = mensch.ask("Mach daraus eine Word-Datei", stream=False)
    assert [f["name"] for f in ergebnis.files] == ["Plan.docx"]
    assert "Montag: Sport" in _text(mensch, ergebnis.files[0])


def test_the_text_behind_a_pdf_stays_private(tmp_path: Path) -> None:
    fertig = erstellen("Geheim.pdf", "# Geheim\n\nZimt und Zucker")
    eintrag = dateien.ablegen(tmp_path, fertig.name, fertig.daten, fertig.quelle)
    roh = (tmp_path / "dateien" / eintrag["id"]).read_bytes()
    assert b"Zimt" not in roh and "quelle" not in eintrag
    assert dateien.umformen(tmp_path, eintrag["id"], "docx") == ("Geheim.pdf", fertig.quelle)
    assert dateien.umformen(tmp_path, "0" * 13 + "-" + "a" * 24, "pdf") is None


def test_standard_goes_through_all_formats(mensch: Agent) -> None:  # noqa: F811
    mensch.settings.model = "aquaticy/standard"
    mensch.ask("Schreib eine Kündigung für mein Fitnessstudio", stream=False)
    for satz, namen in (
            ("Kann ich das als PDF haben?", ["Kündigung für mein Fitnessstudio.pdf"]),
            ("Mach daraus eine PDF und eine Word-Datei", [
                "Kündigung für mein Fitnessstudio.pdf", "Kündigung für mein Fitnessstudio.docx"]),
            ("Mach daraus eine PDF mit dem Namen Studio", ["Studio.pdf"]),
            ("Schreib das in Studio.txt", ["Studio.txt"]),
            ("Gib mir die Kündigung nochmal als Word", ["Studio.docx"])):
        ergebnis = mensch.ask(satz, stream=False)
        assert [f["name"] for f in ergebnis.files] == namen, ergebnis.answer
        assert "hiermit kündige ich" in _text(mensch, ergebnis.files[0])


def test_with_a_model_a_polite_question_goes_to_the_model(monkeypatch: Any,
                                                          mensch: Agent) -> None:  # noqa: F811
    """ "Gibt es das auch als PDF?" kann ein Formular im Netz meinen."""
    llm = ScriptedLLM(_message(content="Den Antrag bekommst du beim Bürgeramt."),
                      _message(content="Ja, auf der Seite der Stadt gibt es ihn als PDF."))
    monkeypatch.setattr("litellm.completion", llm)
    mensch.ask("Wo bekomme ich den Antrag?", stream=False)
    ergebnis = mensch.ask("Gibt es den auch als PDF?", stream=False)
    assert len(llm.calls) == 2 and ergebnis.files == []


def test_own_words_go_straight_into_the_file(mensch: Agent) -> None:  # noqa: F811
    mensch.settings.model = "aquaticy/standard"
    ergebnis = mensch.ask("Erstelle notizen.txt mit dem Text Hallo Welt", stream=False)
    assert [f["name"] for f in ergebnis.files] == ["notizen.txt"]
    assert _text(mensch, ergebnis.files[0]) == "Hallo Welt"
    ergebnis = mensch.ask("Erstelle eine PDF mit dem Inhalt: „Milch, Brot“", stream=False)
    assert [f["name"] for f in ergebnis.files] == ["Milch, Brot.pdf"]


def test_missing_signs_are_told_in_the_chat(mensch: Agent) -> None:  # noqa: F811
    mensch.settings.model = "aquaticy/standard"
    antwort = mensch.ask("Erstelle eine PDF mit dem Text: Milch 🥛 kaufen", stream=False).answer
    assert "kann die PDF nicht zeigen: 🥛" in antwort
    assert "can't show these characters: 🥛" in erstellen("a.pdf", "Milk 🥛", sprache="en").hinweis
    assert "Python reports an error in line 1" in erstellen("a.py", "def f(:", sprache="en").hinweis


# -- Umwandeln ------------------------------------------------------------------------------------

def test_json_is_json(mensch: Agent) -> None:  # noqa: F811
    """Vorher stand die CSV unveraendert in der JSON-Datei."""
    mensch.settings.model = "aquaticy/standard"
    csv = _daran("preise.csv", "Name;Preis\nApfel;1,50\nBirne;2,00\n")
    ergebnis = mensch.ask(f"{csv}\n\nMach daraus eine JSON-Datei", stream=False)
    assert json.loads(_text(mensch, ergebnis.files[0])) == [
        {"Name": "Apfel", "Preis": "1,50"}, {"Name": "Birne", "Preis": "2,00"}]
    krumm = anhang.Datei("a.csv", "A;A;\n1;2;3;4")
    assert json.loads(anhang.umgewandelt(krumm, "json")) == [
        {"A": "1", "A 2": "2", "Spalte 3": "3", "Spalte 4": "4"}], "nichts geht verloren"


@pytest.mark.parametrize("satz", ["Mach daraus eine HTML-Datei", "Mach daraus eine Python-Datei"])
def test_what_does_not_work_is_said(
        monkeypatch: Any, mensch: Agent, satz: str) -> None:  # noqa: F811
    """Vorher kam eine .html oder .py, in der nur die Einkaufsliste stand."""
    zettel = _daran("notiz.txt", "Milch\nBrot\n")
    llm = ScriptedLLM(_message(content="Mach ich."))
    monkeypatch.setattr("litellm.completion", llm)
    mensch.ask(f"{zettel}\n\n{satz}", stream=False)
    assert len(llm.calls) == 1, "ein Sprachmodell schreibt sie selbst"
    mensch.clear()
    mensch.settings.model = "aquaticy/standard"
    ergebnis = mensch.ask(f"{zettel}\n\n{satz}", stream=False)
    assert ergebnis.files == [] and "Es gehen PDF, Word" in ergebnis.answer


def test_a_date_is_no_ending() -> None:
    assert erstellen("Protokoll 28.12.2026", "Text").name == "Protokoll 28.12.2026.txt"
    assert erstellen("Version 1.2", "Text").name == "Version 1.2.txt"
    assert erstellen("archiv.001", "Text").name == "archiv.001"

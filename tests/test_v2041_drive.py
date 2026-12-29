"""20.4.1: Aquaticy Drive im Chat -- Ordner, Groesse, mehrere Dateien, Fotos und Speichern."""

from __future__ import annotations

import io
import time
from collections.abc import Callable
from typing import Any

import pytest

from aquaticy import drive_fragen
from aquaticy.agent import Agent
from aquaticy.cache import Cache
from aquaticy.config import Settings
from tests.drive_nachbau import DriveNachbau, einbauen, schluessel
from tests.test_agent import ScriptedLLM, _message, _tool_call
from tests.test_v2040_drive_chat import VERTRAG, Mensch, modell  # noqa: F401

JETZT = int(time.time())


@pytest.fixture
def dort(monkeypatch: pytest.MonkeyPatch) -> DriveNachbau:
    from PIL import Image

    n = einbauen(monkeypatch, DriveNachbau())
    wohnung, rechnungen = n.ordner_neu("Wohnung"), n.ordner_neu("Rechnungen")
    schule = n.ordner_neu("Schule")
    foto = io.BytesIO()
    Image.new("RGB", (400, 300), "blue").save(foto, "JPEG")
    for nr, (name, inhalt, ordner, art) in enumerate((
            ("Mietvertrag.txt", VERTRAG, wohnung, "dokument"),
            ("Rechnung Mai.txt", "Rechnung Strom\n\nBetrag: 48,20 Euro\nFällig am 31.05.2026\n",
             rechnungen, "dokument"),
            ("Rechnung Juni.txt", "Rechnung Strom\n\nBetrag: 51,90 Euro\n", rechnungen, "dokument"),
            ("Einkauf.txt", "Milch\nBrot\n12 Eier\n", "", "dokument"),
            ("Urlaub.jpg", foto.getvalue(), "", "bild"),
            ("Zeugnis 2025.txt", "Mathematik: gut\nDeutsch: sehr gut\n", schule, "dokument"))):
        n.datei(name, inhalt, ordner, art=art, hoch=JETZT - 60 - nr * 4 * 86_400)
    return n


@pytest.fixture
def mensch() -> Mensch:
    return Mensch()


@pytest.fixture
def agent(settings: Settings, dort: DriveNachbau, mensch: Mensch) -> Agent:
    settings.model, settings.drive_key = "aquaticy/standard", schluessel()
    neu = Agent(settings, cache=Cache(settings.db_path, 24))
    neu.toolbox.files_allowed = True
    neu.set_ask_handler(mensch)
    return neu


def _frag(agent: Agent, *saetze: str) -> Any:
    ergebnis = None
    for satz in saetze:
        ergebnis = agent.ask(satz, stream=False)
        assert not ergebnis.error, ergebnis.error
    return ergebnis


# -- Fragen ---------------------------------------------------------------------------------------

@pytest.mark.parametrize(("satz", "drin", "nicht"), [
    ("Was ist im Ordner Schule in meinem Drive?", "Zeugnis 2025.txt", "Mietvertrag"),
    ("Zeig mir den Ordner Rechnungen in Drive", "2 Dateien", "Betrag"),
    ("Zeig mir alle Dateien im Ordner Rechnungen in Drive", "2 Dateien", "Betrag"),
    ("Was liegt im Ordner Keller in Drive?", "Den Ordner „Keller“ gibt es", "Dateien:"),
    ("Welche Ordner gibt es in meinem Drive?", "- **Schule** (1 Datei)", "Mietvertrag"),
    ("Wie viele Ordner habe ich in Drive?", "gibt es 3 Ordner", "Mietvertrag"),
    ("In welchem Ordner liegt der Mietvertrag in Drive?", "Ordner Wohnung", "gibt es in"),
    ("Wie groß ist der Mietvertrag in Drive?", "**Mietvertrag.txt** ist 133 Byte groß", "Kaution"),
    ("Wann habe ich den Mietvertrag in Drive hochgeladen?", "liegt seit dem", "Kaution"),
    ("When did I upload Mietvertrag to my Drive?", "has been in your Drive since", "save"),
    ("Schau mal in mein Drive", "liegen 6 Dateien", "finde ich"),
    ("Schau in Drive nach, was da liegt", "liegen 6 Dateien", "finde ich"),
    ("Take a look at my Drive", "There are 6 files", "liegen"),
    ("Öffne mein Drive", "liegen 6 Dateien", "meinst du"),
    ("Open my Drive", "There are 6 files", "liegen"),
    ("Ist mein Zeugnis in Drive?", "Ja. Dazu passt", "Mathematik"),
    ("Is Mietvertrag in my Drive?", "Yes. I found 1 matching file", "Kaution"),
    ("Ist die Steuererklärung in Drive?", "Zu „Steuererklärung“ finde ich", "Ja."),
    ("Was ist die größte Datei in meinem Drive?", "Die größte Datei in deinem Drive:\n\n- **Url",
     "Mietvertrag"),
    ("Was ist die neueste Datei in Drive?", "Die neueste Datei in deinem Drive:\n\n- **Mietv",
     "eine Datei:"),
    ("Was ist die älteste Datei in Drive?", "Die älteste Datei in deinem Drive:\n\n- **Zeug",
     "Mietvertrag"),
    ("Zeig mir die letzten drei Dateien in Drive", "Die 3 neuesten Dateien", "Einkauf"),
    ("Was habe ich in den letzten 5 Tagen in Drive hochgeladen?", "passen in deinem Drive 2",
     "Rechnung Juni"),
    ("Was habe ich diese Woche in Drive hochgeladen?", "passen in deinem Drive 2", "Zu „Woche“"),
    ("Ist mein Drive sicher?", "Dein Drive siehst nur du", "Zu „sicher“"),
    ("Wer kann mein Drive sehen?", "Dein Drive siehst nur du", "keine Datei"),
    ("Mein Drive ist langsam", "sehe ich nicht", "keine Datei")])
def test_questions_about_the_drive(agent: Agent, satz: str, drin: str, nicht: str) -> None:
    ergebnis = _frag(agent, satz)
    assert drin in ergebnis.answer and nicht not in ergebnis.answer, ergebnis.answer
    assert ergebnis.files == []


@pytest.mark.parametrize(("satz", "drin"), [
    ("Lies Einkauf.txt aus Drive", "12 Eier"), ("Was steht in Einkauf.txt in Drive?", "Milch"),
    ("Gib mir den Inhalt von Einkauf.txt aus Drive", "Brot"),
    ("Wie viele Eier stehen auf dem Einkaufszettel in Drive?", "12 Eier"),
    ("Welche Kündigungsfrist steht im Mietvertrag in Drive?", "drei Monate"),
    ("Gibt es im Mietvertrag in Drive eine Kaution?", "1.950 Euro"),
    ("Such im Mietvertrag in Drive nach der Kaution", "1.950 Euro"),
    ("Ist die Kaution im Mietvertrag in Drive 1950 Euro?", "1.950 Euro"),
    ("Wann ist die Rechnung vom Mai in Drive fällig?", "31.05.2026"),
    ("Schau im Mietvertrag in Drive nach, wie hoch die Kaution ist", "1.950 Euro"),
    ("Kannst du mir sagen, was im Mietvertrag in Drive zur Kaution steht?", "1.950 Euro"),
    ("Ich brauche Infos aus dem Mietvertrag in Drive", "650 Euro"),
    ("Zeig mir die neueste Rechnung aus Drive", "48,20 Euro"),
    ("Was steht im Zeugnis im Ordner Schule in Drive?", "Mathematik: gut")])
def test_the_file_answers(agent: Agent, satz: str, drin: str) -> None:
    antwort = _frag(agent, satz).answer
    assert drin in antwort and "nichts" not in antwort, antwort


@pytest.mark.parametrize(("satz", "namen"), [
    ("Hol mir die Rechnungen aus Drive", ["Rechnung Mai.txt", "Rechnung Juni.txt"]),
    ("Hol mir den Mietvertrag und das Zeugnis aus Drive", ["Mietvertrag.txt", "Zeugnis 2025.txt"]),
    ("Kopiere den Mietvertrag aus Drive in den Chat", ["Mietvertrag.txt"]),
    ("Ich brauche den Mietvertrag aus Drive", ["Mietvertrag.txt"]),
    ("Ich hätte gern das Zeugnis aus Drive", ["Zeugnis 2025.txt"]),
    ("Zeig mir das Urlaubsfoto aus Drive", ["Urlaub.jpg"]),
    ("Zeig mir das Foto aus Drive", ["Urlaub.jpg"]),
    ("Was ist auf dem Foto Urlaub.jpg in Drive?", ["Urlaub.jpg"])])
def test_files_come_into_the_chat(agent: Agent, mensch: Mensch, satz: str,
                                  namen: list[str]) -> None:
    ergebnis = _frag(agent, satz)
    assert [f["name"] for f in ergebnis.files] == namen, ergebnis.answer
    assert mensch.gefragt == [] and "litellm" not in ergebnis.answer
    assert ("Vision-Modell" in ergebnis.answer) is satz.startswith("Was ist auf")


def test_the_plural_means_all_of_them(agent: Agent, dort: DriveNachbau, mensch: Mensch) -> None:
    for satz in ("Fasse die Rechnungen in Drive zusammen", "Fasse alle Dateien im Ordner "
                                                           "Rechnungen "
                 "in Drive zusammen", "Vergleiche die Rechnungen in Drive",
                 "Fasse die Rechnung vom Mai und die Rechnung vom Juni aus Drive zusammen"):
        antwort = _frag(agent, satz).answer
        assert "48,20" in antwort and "51,90" in antwort, (satz, antwort)
    assert mensch.gefragt == []
    for nr in range(6):
        dort.datei(f"Rechnung {nr}.txt", f"Nummer {nr}", hoch=JETZT - nr)
    antwort = _frag(agent, "Fasse die Rechnungen in Drive zusammen").answer
    assert "Es passen noch 3 weitere" in antwort, "still weglassen gilt nicht"


def test_the_genitive_is_no_plural() -> None:
    liste = [drive_fragen.Eintrag(str(n), f"Mietvertrag {n}.pdf", 1, "dokument", "", JETZT, True)
             for n in range(2)]
    for satz, alle in (("Fasse den Inhalt des Mietvertrags aus Drive zusammen", False),
                       ("Fasse die Mietverträge aus Drive zusammen", True)):
        auftrag = drive_fragen.erkennen(satz)
        assert auftrag is not None and drive_fragen.mehrzahl(auftrag, liste) is alle


# -- Was nicht geht -------------------------------------------------------------------------------

@pytest.mark.parametrize(("satz", "drin"), [
    ("Verschiebe den Mietvertrag in Drive in den Ordner Schule", "verschieben"),
    ("Mach einen Link für den Mietvertrag in Drive", "teilen"),
    ("Create a link to Mietvertrag in my Drive", "share"),
    ("Füge Butter zur Einkauf.txt in Drive hinzu", "nicht ändern"),
    ("Schreib Butter in die Einkauf.txt in Drive rein", "nicht ändern"),
    ("Ändere die Miete im Mietvertrag in Drive auf 700 Euro", "nicht ändern"),
    ("Speichere das nicht in Drive", "ich speichere nichts")])
def test_what_drive_does_not_allow_is_said(agent: Agent, dort: DriveNachbau, mensch: Mensch,
                                           satz: str, drin: str) -> None:
    """Vorher: "Was soll ich speichern?" oder ungefragt eine PDF im Chat."""
    ergebnis = _frag(agent, satz)
    assert drin in ergebnis.answer, ergebnis.answer
    assert ergebnis.files == [] and mensch.gefragt == [] and len(dort.dateien) == 6


def test_translating_stays_out_of_the_internet(agent: Agent) -> None:
    """ "from my Drive to German" galt als Fahrt nach Deutschland, und die Frage ging ins Netz."""
    for satz in ("Translate Mietvertrag from my Drive to German",
                 "Convert Einkauf.txt from my Drive to PDF",
                 "Copy Mietvertrag from my Drive to the chat"):
        auftrag = drive_fragen.erkennen(satz)
        assert auftrag is not None and drive_fragen.finden(auftrag, drive_fragen.Liste(
            "", [drive_fragen.Eintrag("1", "Mietvertrag.txt", 1, "dokument", "", 1, True),
                 drive_fragen.Eintrag("2", "Einkauf.txt", 1, "dokument", "", 1, True)],
            {}, 0, 0, True, JETZT))
    for satz in ("How long is the drive to Germany?", "The drive from Bremen to Berlin",
                 "I love my drive to work", "Put the car in drive"):
        assert drive_fragen.erkennen(satz) is None, satz
    assert "From your Drive: **Mietvertrag.txt**" in _frag(
        agent, "Translate Mietvertrag from my Drive to German").answer


def test_without_an_answer_standard_does_not_search_the_web(
        agent: Agent, monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy import max_antwort

    hinaus: list[Any] = []
    monkeypatch.setattr(max_antwort, "_web_antwort", lambda *a, **k: hinaus.append(a) or "")
    antwort = _frag(agent, "Was steht im Mietvertrag in Drive zu Haustieren?").answer
    assert "Zu „Haustieren“ finde ich in der Datei nichts" in antwort and hinaus == []


# -- Speichern ------------------------------------------------------------------------------------

def test_first_read_then_save(agent: Agent, dort: DriveNachbau, mensch: Mensch) -> None:
    """Vorher fiel das Speichern still weg."""
    antwort = _frag(agent, "Fasse den Mietvertrag aus Drive zusammen und speichere das in Drive im "
                           "Ordner Schule").answer
    assert "650 Euro" in antwort and "**Zusammenfassung Mietvertrag.pdf**" in antwort
    assert len(mensch.gefragt) == 1 and "Ordner „Schule“" in mensch.gefragt[0]
    antwort = _frag(agent, "Wandle den Mietvertrag aus Drive in eine Word-Datei um und speichere "
                           "sie in Drive").answer
    assert "Gespeichert: **Mietvertrag.docx**" in antwort and dort.namen()[-1] == "Mietvertrag.docx"
    antwort = _frag(agent, "Hol das Zeugnis aus Drive und speichere es in Drive im Ordner Wohnung")
    assert "Ordner „Wohnung“" in antwort.answer and len(dort.dateien) == 9
    mensch.wahl = "nein"
    antwort = _frag(agent, "Fasse Einkauf.txt aus Drive zusammen und speichere das in Drive")
    assert "ich speichere nichts" in antwort.answer and len(dort.dateien) == 9


def test_another_format_folder_or_name_is_something_new(agent: Agent, dort: DriveNachbau) -> None:
    """Vorher hiess es "Das liegt schon in deinem Drive", oder die Meldung selbst wurde zur PDF."""
    _frag(agent, "Schreib eine Kündigung für mein Fitnessstudio", "Speichere das in Drive")
    vorher = len(dort.dateien)
    assert "liegt schon" in _frag(agent, "Speichere das in Drive").answer
    assert len(dort.dateien) == vorher
    for satz, name in (
            ("Speichere das als Word in Drive", "Kündigung für mein Fitnessstudio.docx"),
            ("Speichere das unter dem Namen Studio in Drive", "Studio.docx"),
            ("Und jetzt auch als Text in Drive speichern", "Studio.txt"),
            ("Speichere das in Drive im Ordner Wohnung", "Studio")):
        antwort = _frag(agent, satz).answer
        assert antwort.startswith("Gespeichert: ") and dort.namen()[-1].startswith(name), antwort
        text = dort.inhalte[dort.dateien[-1]["id"]]
        assert b"Gespeichert" not in text, "nie die Meldung selbst"
    assert "hiermit kündige ich" in dort.inhalte[dort.dateien[-1]["id"]].decode()


def test_the_same_file_in_another_format(agent: Agent, dort: DriveNachbau) -> None:
    """Vorher speicherte "noch als PDF" die Textdatei ein zweites Mal."""
    _frag(agent, "Erstelle notiz.txt mit dem Text Milch und Brot kaufen", "Speichere das in Drive")
    assert dort.namen()[-1] == "notiz.txt"
    antwort = _frag(agent, "Speichere es noch als PDF in Drive").answer
    assert antwort.startswith("Gespeichert: ") and dort.namen()[-1] == "notiz.pdf", antwort
    assert dort.inhalte[dort.dateien[-1]["id"]].startswith(b"%PDF")


def test_a_refusal_is_never_saved(agent: Agent, dort: DriveNachbau, mensch: Mensch) -> None:
    antwort = _frag(agent, "Schreib ein Gedicht über den Herbst und speichere es in Drive").answer
    assert "habe ich darum nichts gespeichert" in antwort
    assert mensch.gefragt == [] and len(dort.dateien) == 6


def test_an_attached_file_is_converted_before_saving(agent: Agent, dort: DriveNachbau) -> None:
    from aquaticy.injection import wrap_attachment

    agent.toolbox.angehaengt = {"notiz.txt": b"Milch und Brot"}
    anhang = wrap_attachment("[Datei notiz.txt]\nMilch und Brot")
    ergebnis = agent.ask(f"{anhang}\n\nSpeichere das als PDF in Drive", stream=False)
    assert dort.namen()[-1] == "notiz.pdf", ergebnis.answer
    assert dort.inhalte[dort.dateien[-1]["id"]].startswith(b"%PDF")


# -- Mit Sprachmodell -----------------------------------------------------------------------------

def test_a_model_reads_first_and_saves_after(
        agent: Agent, modell: Callable[..., ScriptedLLM], dort: DriveNachbau,  # noqa: F811
        mensch: Mensch) -> None:
    llm = modell(_message(content="Die Miete beträgt 650 Euro, die Kaution 1.950 Euro. Kündigen "
                                  "kannst du mit drei Monaten Frist."))
    antwort = _frag(agent, "Fasse den Mietvertrag aus Drive zusammen und speichere das in Drive")
    assert "1.950 Euro" in str(llm.calls[0]["messages"][-1]["content"]), "die Datei hängt an"
    assert "Gespeichert: **Zusammenfassung Mietvertrag.pdf**" in antwort.answer
    assert len(mensch.gefragt) == 1 and len(dort.dateien) == 7


def test_a_model_helps_where_standard_can_not(
        agent: Agent, modell: Callable[..., ScriptedLLM]) -> None:  # noqa: F811
    llm = modell(_message(content="Ich kann sie nicht ändern, aber eine neue speichern."),
                 _message(content="Dein Drive ist mit deinem Konto geschützt."))
    _frag(agent, "Füge Butter zur Einkauf.txt in Drive hinzu", "Ist mein Drive sicher?")
    assert len(llm.calls) == 2
    werkzeuge = {s["function"]["name"] for s in llm.calls[0]["tools"]}
    assert {"drive_read", "drive_save"} <= werkzeuge
    assert "drive_save legt immer eine neue an" in str(llm.calls[0]["messages"][0]["content"])


def test_the_model_can_still_look_for_itself(
        agent: Agent, modell: Callable[..., ScriptedLLM]) -> None:  # noqa: F811
    llm = modell(_message(tool_calls=[_tool_call("drive_files", {"query": "Rechnung"})]),
                 _message(content="Zwei Rechnungen."))
    _frag(agent, "Welche Rechnungen in Drive sind noch offen?")
    assert len(llm.calls) == 2, "offen steht in keinem Namen, also sieht das Modell nach"

"""20.3.0: Aquaticy legt Dateien in den Chat -- Python, Text, Tabellen, PDF, Word und Excel."""

from __future__ import annotations

import io
import json
import re
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from xml.etree import ElementTree

import pytest
from pypdf import PdfReader

from aquaticy import dateien, dokumente, guardrails, web
from aquaticy.agent import Agent
from aquaticy.bloecke import als_klartext, laeufe, zerlegen
from aquaticy.budget import make_room, used_bytes
from aquaticy.cache import Cache
from aquaticy.config import Settings
from aquaticy.dateien import DateiFehler, Wunsch, aus_antwort, erstellen, gewuenscht
from aquaticy.fetch import pdf_lesen
from aquaticy.office_schreiben import excel_aus, formel, word_aus, zelle_sicher
from aquaticy.pdf_schreiben import PdfFehler, pdf_aus
from aquaticy.tools import Toolbox
from tests.test_agent import ScriptedLLM, _message, _tool_call, toolbox  # noqa: F401
from tests.test_web import client, encode, port, session, web_settings  # noqa: F401

# -- Text und Code --------------------------------------------------------------------------------


def test_python_comes_out_ready_to_run() -> None:
    """Modelle packen Code gern in ```python ... ``` -- das gehoert nicht in die Datei."""
    fertig = erstellen("rechner.py", "```python\nprint('Äpfel')\n```")
    assert (fertig.name, fertig.daten.decode()) == ("rechner.py", "print('Äpfel')")
    assert "Zeile 2" in erstellen("kaputt.py", "x = 1\ndef f(:\n    pass").hinweis
    assert not erstellen("gut.py", "def f() -> int:\n    return 1\n").hinweis


def test_each_kind_gets_what_its_program_needs() -> None:
    liste = erstellen("liste.csv", "Name;Ort\nMüller;Köln").daten
    assert liste.startswith(b"\xef\xbb\xbf"), "sonst zeigt Excel falsche Umlaute"
    assert erstellen("start.bat", "echo hallo\npause").daten == b"echo hallo\r\npause"
    assert erstellen("a.json", {"zahl": [1, 2]}).daten == b'{\n  "zahl": [\n    1,\n    2\n  ]\n}'
    assert "JSON" in erstellen("b.json", "{kaputt}").hinweis
    assert erstellen("Notiz", "Hallo").name == "Notiz.txt"
    assert erstellen("Dockerfile", "FROM scratch").name == "Dockerfile"
    assert b"```" in erstellen("readme.md", "```\ncode\n```").daten, "in Markdown bleibt der Block"


@pytest.mark.parametrize(("name", "statt"), [
    ("bild.png", "PDF"), ("alt.doc", ".docx"), ("alt.xls", ".xlsx"), ("folien.pptx", ".pdf"),
    ("programm.exe", "PDF"), ("alles.zip", "PDF")])
def test_what_text_cannot_become_is_said(name: str, statt: str) -> None:
    with pytest.raises(DateiFehler, match=re.escape(statt)):
        erstellen(name, "x")


def test_empty_and_huge_files_are_refused() -> None:
    for inhalt in ("", "  \n", None):
        with pytest.raises(DateiFehler, match="leer"):
            erstellen("a.txt", inhalt)
    with pytest.raises(DateiFehler, match="zu lang"):
        erstellen("a.txt", "x" * (dateien.MAX_TEXT + 1))


@pytest.mark.parametrize(("roh", "sauber"), [
    ("../../etc/passwd", "passwd"), ("C:\\Windows\\a.txt", "a.txt"), ("con.txt", "_con.txt"),
    ("Bericht\u202efdp.exe", "Bericht fdp.exe"), ("a:b?.py", "a b .py"),
    ("U\u0308ber.pdf", "Über.pdf"), ("  .. ", "datei.txt"), ("\ud83d.txt", "datei.txt"),
    ("日本.txt", "日本.txt"), ("a\nb.txt", "a b.txt"),
    # Sieht aus wie eine PDF und startet beim Doppelklick.
    ("Rechnung.pdf.bat", "Rechnung.bat"), ("foto.txt.pdf.vbs", "foto.vbs"),
    ("a.min.js", "a.min.js")])
def test_names_are_safe_everywhere(roh: str, sauber: str) -> None:
    assert dateien.name_sauber(roh) == sauber


def test_a_long_name_keeps_its_ending() -> None:
    name = dateien.name_sauber("x" * 300 + ".pdf")
    assert len(name) <= dateien.MAX_NAME and name.endswith(".pdf")


def test_cells_cannot_become_commands() -> None:
    """Eine Zelle aus fremdem Text darf in Excel nichts nachladen und nichts starten."""
    boese = ["=cmd|' /C calc'!A0", '=HYPERLINK("http://b.example")', "@SUM(1)", "-1+cmd|x",
             '=WEBSERVICE("http://b.example")', "=[1]Tabelle!A1"]
    for zelle in boese:
        assert zelle_sicher(zelle) == "'" + zelle and not formel(zelle)
    for gut in ("-5", "+49 170 1234", "- Punkt", "=SUM(A1:A3)", "Text", "+1,5"):
        assert zelle_sicher(gut) == gut
    text = erstellen("a.csv", f"Name;Wert\nA;{boese[0]}\nB;-5\n\"C\";\"{'=HYPERLINK(1)'}\"").daten
    assert text.decode("utf-8-sig").split("\n")[1:] == [
        f"A;'{boese[0]}", "B;-5", "\"C\";\"'=HYPERLINK(1)\""]


# -- PDF ------------------------------------------------------------------------------------------

BRIEF = """# Kündigung des Mietvertrags

**Max Mustermann**
Musterstraße 12
28195 Bremen

Sehr geehrte Damen und Herren,

hiermit kündige ich zum *31. März 2027* – „fristgerecht“, versteht sich. Kosten: 1.250,00 €.

| Posten | Preis |
|:-------|------:|
| Miete | 1.250,00 € |
| Strom & Gas | 89,90 € |

1. Schlüssel übergeben
2. Zähler ablesen
   - Wasser

```python
print("Größe: 5 * 3")
```

Mehr auf [der Seite](https://example.org/a_(b)?x=1&y=2).
"""


def test_a_pdf_reads_back_the_same() -> None:
    """Gelesen mit pypdf: Umlaute, Euro, Anführungszeichen, Tabelle und Code sind echter Text."""
    daten, fehlend = pdf_aus(BRIEF)
    gelesen = pdf_lesen(daten)
    assert not fehlend and gelesen.seiten == 1
    for stelle in ("Kündigung des Mietvertrags", "Musterstraße 12", "„fristgerecht“, versteht sich",
                   "1.250,00 €", "Strom & Gas", "Zähler ablesen", 'print("Größe: 5 * 3")'):
        assert stelle in gelesen.text, stelle
    assert "**" not in gelesen.text and "|" not in gelesen.text


def test_a_pdf_has_title_language_and_working_links() -> None:
    leser = PdfReader(io.BytesIO(pdf_aus(BRIEF)[0]), strict=True)
    assert leser.metadata.title == "Kündigung des Mietvertrags"
    assert leser.trailer["/Root"]["/Lang"] == "de"
    ziele = [a.get_object()["/A"]["/URI"] for a in leser.pages[0]["/Annots"]]
    assert ziele == ["https://example.org/a_(b)?x=1&y=2"]


@pytest.mark.parametrize("text", [
    "Zażółć gęślą jaźń, Łódź", "İstanbul, ğüşöç", "Ελληνικά: Καλημέρα", "Русский: Привет",
    "Tiếng Việt: Xin chào", "x² + y³ ≤ √2 → ∞ ± ½", "Čeština: Příliš žluťoučký kůň",
    "✔ ★ ☑ ✘"])
def test_other_languages_and_signs_work_in_a_pdf(text: str) -> None:
    daten, fehlend = pdf_aus(text)
    assert not fehlend and pdf_lesen(daten).text.strip() == text


def test_missing_signs_are_named_not_hidden() -> None:
    fertig = erstellen("a.pdf", "Start 🚀 mit dem Zeichen 日 in einem längeren deutschen Satz.")
    assert "🚀" in fertig.hinweis and "日" in fertig.hinweis
    text = pdf_lesen(fertig.daten).text
    assert "Start mit dem Zeichen □ in einem" in text
    assert erstellen("b.pdf", "✅ erledigt, ❌ offen und noch ein paar Worte").hinweis == ""


def test_a_script_without_a_font_points_to_word() -> None:
    chinesisch = "你好世界这是一个测试文档用来检查字体是否可用这里有更多的文字"
    with pytest.raises(PdfFehler, match="Word"):
        pdf_aus(chinesisch)
    assert chinesisch in dokumente.oeffnen("a.docx", word_aus(chinesisch)).text


def test_the_fonts_come_with_their_licence() -> None:
    """Beide Lizenzen wollen im Paket stehen, und geaenderte Schriften brauchen eigene Namen."""
    ordner = Path(dateien.__file__).parent / "schriften"
    text = (ordner / "LIZENZEN.txt").read_text(encoding="utf-8")
    assert "SIL OPEN FONT LICENSE Version 1.1" in text and "Bitstream Vera" in text
    schriften = sorted(ordner.glob("*.ttf"))
    assert len(schriften) == 6
    for schrift in schriften:
        assert schrift.name in text, schrift.name
        for geschuetzt in ("Liberation", "DejaVu Sans"):
            assert geschuetzt.encode("utf-16-be") not in schrift.read_bytes(), schrift.name


def test_long_texts_get_pages_with_numbers() -> None:
    daten, _ = pdf_aus("\n\n".join(f"Absatz {n}: " + "Wort " * 60 for n in range(60)))
    gelesen = pdf_lesen(daten)
    assert gelesen.seiten > 3 and f"2 / {gelesen.seiten}" in gelesen.text
    assert "Absatz 0:" in gelesen.text and "Absatz 59:" in gelesen.text


def test_a_long_table_repeats_its_head() -> None:
    zeilen = "\n".join(f"| Posten {n} | {n},50 € |" for n in range(120))
    gelesen = pdf_lesen(pdf_aus(f"| Name | Preis |\n|---|---|\n{zeilen}")[0])
    assert gelesen.seiten >= 3 and gelesen.text.count("Preis") == gelesen.seiten
    assert all(f"Posten {n} " in gelesen.text for n in range(120))


def test_nothing_runs_off_the_page() -> None:
    """Ein Wort ohne Ende, eine Zelle ohne Ende und sechzig Spalten."""
    from aquaticy import pdf_schreiben

    for text in ("x" * 5000, "| a | b |\n|---|---|\n| " + "lang " * 3000 + "| x |",
                 "|" + "a|" * 60 + "\n|" + "-|" * 60 + "\n|" + "wert|" * 60,
                 "```\n" + "y" * 900 + "\n```"):
        seiten = pdf_schreiben._Seiten()
        seiten.setzen(zerlegen(text))
        for seite in seiten.seiten:
            for x, y in re.findall(r"(-?[\d.]+) (-?[\d.]+) Td", "\n".join(seite)):
                assert 40 <= float(x) <= pdf_schreiben.BREITE - 40, (text[:20], x)
                assert 30 <= float(y) <= pdf_schreiben.HOEHE - 30, (text[:20], y)


@pytest.mark.parametrize("text", [
    "*" * 100_000, "*a " * 50_000, "`" * 100_000, "[" * 100_000, "[a](https://" * 15_000,
    "|" * 100_000, " " * 200_000 + "x", ">" * 100_000, "1. " * 50_000, "```\n" * 30_000,
    "| a | b |\n|---|---|\n" + "| c | d |\n" * 8000, "\\*" * 50_000, "<br" * 50_000,
    "a\u0300" * 50_000, "https://a(" * 15_000])
def test_a_built_text_keeps_nobody_waiting(text: str) -> None:
    beginn = time.monotonic()
    zerlegen(text)
    pdf_aus(text)
    word_aus(text)
    als_klartext(text)
    assert time.monotonic() - beginn < 25


# -- Word und Excel -------------------------------------------------------------------------------

def _xml_ist_gueltig(daten: bytes) -> dict[str, str]:
    teile = {}
    with zipfile.ZipFile(io.BytesIO(daten)) as archiv:
        assert archiv.testzip() is None
        for name in archiv.namelist():
            text = archiv.read(name).decode("utf-8")
            ElementTree.fromstring(text)
            teile[name] = text
    return teile


def test_a_word_file_reads_back_the_same() -> None:
    teile = _xml_ist_gueltig(daten := word_aus(BRIEF + "\nSteuerzeichen \x07 und \x0b weg."))
    dok = dokumente.oeffnen("a.docx", daten)
    assert dok.was == "Word-Dokument"
    for stelle in ("Kündigung des Mietvertrags", "Musterstraße 12", "1.250,00 €", "Strom & Gas",
                   'print("Größe: 5 * 3")', "Steuerzeichen"):
        assert stelle in dok.text, stelle
    haupt = teile["word/document.xml"]
    assert "<w:b/>" in haupt and "<w:i/>" in haupt and '<w:pStyle w:val="Titel1"/>' in haupt
    assert "https://example.org/a_(b)?x=1&amp;y=2" in teile["word/_rels/document.xml.rels"]


def test_each_numbered_list_starts_again() -> None:
    teile = _xml_ist_gueltig(word_aus("1. a\n2. b\n\nText\n\n1. c\n\nText\n\n7. d"))
    nummern = re.findall(r'<w:numId w:val="(\d+)"/>', teile["word/document.xml"])
    assert nummern == ["2", "2", "3", "4"]
    assert teile["word/numbering.xml"].count('<w:startOverride w:val="7"/>') == 6


def test_excel_gets_numbers_dates_stay_text_and_sums_are_ready() -> None:
    """Die Vorschau auf dem Handy rechnet nicht: Das Ergebnis steht schon in der Datei."""
    teile = _xml_ist_gueltig(excel_aus("""## Einkauf/2026
| Posten | Menge | Preis | Summe | PLZ |
|---|---|---|---|---|
| Äpfel | 3 | 1,50 € | =B2*C2 | 01234 |
| Birnen | 10 | 1.250,75 € | =B3*C3 | 28195 |
| Gesamt | =SUMME(B2:B3) | | =SUM(D2:D3) | 31.12.2026 |
| Fehler | =1+ | =WEBSERVICE("http://b") | 19 % | |
"""))
    blatt = teile["xl/worksheets/sheet1.xml"]
    assert 'name="Einkauf 2026"' in teile["xl/workbook.xml"]
    assert '<c r="B2"><v>3</v></c>' in blatt and '<c r="C3" s="3"><v>1250.75</v></c>' in blatt
    assert "<f>B2*C2</f><v>4.5</v>" in blatt and "<f>SUM(D2:D3)</f><v>12512</v>" in blatt
    assert "<f>SUM(B2:B3)</f><v>13</v>" in blatt and '<c r="D5" s="6"><v>0.19</v></c>' in blatt
    for text in ("01234", "31.12.2026", "=1+", "=WEBSERVICE("):
        assert re.search(r"<t [^>]*>" + re.escape(text), blatt), text
    dok = dokumente.oeffnen("a.xlsx", excel_aus("Name;Alter\nAda;36\nBob;5"))
    assert "Ada | 36" in dok.text


@pytest.mark.parametrize(("roh", "fertig"), [
    ("=SUM(A1:A3)", "SUM(A1:A3)"), ("=SUMME(A1;B2)", "SUM(A1,B2)"), ("=A1*1,19", "A1*1.19"),
    ("=RUNDEN(A1*1,19;2)", "ROUND(A1*1.19,2)"),
    ('=WENN(A1>5;"ja";"nein")', 'IF(A1>5,"ja","nein")'),
    ("=1+", ""), ("=", ""), ("=(A1", ""), ("=A1)", ""), ("=SUM(", ""), ("=SUM()", ""),
    ("=A1 B1", ""), ("=SUM(A1:B2:C3)", ""), ("=INDIRECT(\"A1\")", ""), ("=Blatt!A1", ""),
    ("=" + "(" * 40 + "1" + ")" * 40, "")])
def test_only_whole_formulas_get_into_the_file(roh: str, fertig: str) -> None:
    """Eine kaputte Formel, und Excel meldet die ganze Datei als beschaedigt."""
    assert formel(roh) == fertig


def test_excel_reads_csv_json_and_english_numbers() -> None:
    def blatt(text: str) -> str:
        return _xml_ist_gueltig(excel_aus(text))["xl/worksheets/sheet1.xml"]
    assert '<c r="B2"><v>1250.50</v></c>' in blatt("a,b\nx,\"1,250.50\"\ny,2.75")
    assert '<c r="B2"><v>1250.50</v></c>' in blatt("a;b\nx;1.250,50\ny;1.250")
    assert '<c r="B3"><v>1250</v></c>' in blatt("a;b\nx;1.250,50\ny;1.250")
    assert "Ada" in blatt('[{"name": "Ada", "alter": 36}, {"name": "Bob"}]')
    with pytest.raises(DateiFehler):
        erstellen("a.xlsx", "```\n\n```")


# -- Ablage ---------------------------------------------------------------------------------------

def test_a_file_lies_encrypted_and_only_in_its_profile(tmp_path: Path) -> None:
    eintrag = dateien.ablegen(tmp_path / "a", "Geheimes Rezept.txt", b"Zimt und Zucker")
    pfad = tmp_path / "a" / "dateien" / eintrag["id"]
    roh = pfad.read_bytes()
    assert b"Zimt" not in roh and b"Rezept" not in roh, "weder Inhalt noch Name im Klartext"
    gelesen = dateien.laden(tmp_path / "a", eintrag["id"])
    assert gelesen == ("Geheimes Rezept.txt", b"Zimt und Zucker")
    (tmp_path / "b" / "dateien").mkdir(parents=True)
    (tmp_path / "b" / "dateien" / eintrag["id"]).write_bytes(roh)
    assert dateien.laden(tmp_path / "b", eintrag["id"]) is None, "kopiert geht sie nicht auf"
    assert dateien.loeschen(tmp_path / "a", eintrag["id"]) and not pfad.exists()
    assert not dateien.loeschen(tmp_path / "a", eintrag["id"])


@pytest.mark.parametrize("kennung", [
    "", "../../data.key", "0" * 13 + "-" + "a" * 23, "0" * 13 + "-" + "a" * 24 + "/..", None, 7,
    "0" * 13 + "-" + "A" * 24, "0" * 13 + "-" + "a" * 24 + "\n"])
def test_only_real_ids_open_a_file(tmp_path: Path, kennung: Any) -> None:
    (tmp_path / "data.key").write_text("geheim")
    assert dateien.laden(tmp_path, kennung) is None and not dateien.loeschen(tmp_path, kennung)
    assert (tmp_path / "data.key").exists()


def test_a_link_out_of_the_profile_is_not_followed(tmp_path: Path) -> None:
    fremd = tmp_path / "fremd"
    eintrag = dateien.ablegen(fremd, "a.txt", b"x")
    eigen = tmp_path / "eigen"
    eigen.mkdir()
    (eigen / "dateien").symlink_to(fremd / "dateien")
    assert dateien.laden(eigen, eintrag["id"]) is None
    with pytest.raises(ValueError):
        dateien.ablegen(eigen, "b.txt", b"y")


def test_old_files_make_room_for_new_ones(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(dateien, "JE_PROFIL", 3)
    ids = []
    for n in range(5):
        ids.append(dateien.ablegen(tmp_path, f"{n}.txt", b"x")["id"])
        time.sleep(0.002)
    assert [dateien.laden(tmp_path, i) is not None for i in ids] == [False, False, True, True, True]


def test_one_file_never_fills_the_account(tmp_path: Path) -> None:
    from aquaticy import budget

    assert dateien.hoechstens() * 4 <= budget.MAX_BYTES
    with pytest.raises(DateiFehler, match=f"höchstens {dateien.hoechstens() // 1_000_000} MB"):
        dateien.ablegen(tmp_path, "a.txt", b"x" * (dateien.hoechstens() + 1))
    with pytest.raises(DateiFehler, match="leer"):
        dateien.ablegen(tmp_path, "a.txt", b"")
    assert not (tmp_path / "dateien").exists()


def test_when_space_is_tight_own_files_go_last(tmp_path: Path, monkeypatch: Any) -> None:
    from aquaticy import budget

    datei = dateien.ablegen(tmp_path, "a.txt", b"d" * 40_000)["id"]
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "alt.bin").write_bytes(b"u" * 60_000)
    monkeypatch.setattr(budget, "MAX_BYTES", 100_000)
    make_room(tmp_path)
    assert not (tmp_path / "uploads" / "alt.bin").exists() and dateien.laden(tmp_path, datei)
    monkeypatch.setattr(budget, "MAX_BYTES", 45_000)
    make_room(tmp_path)
    assert dateien.laden(tmp_path, datei) is None and used_bytes(tmp_path, fresh=True) < 45_000


# -- "als PDF" ------------------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "ende", "rest", "davor"), [
    ("Schreib eine Kündigung für mein Fitnessstudio als PDF", "pdf",
     "Schreib eine Kündigung für mein Fitnessstudio", False),
    ("Schreibe mir eine Bewerbung als Koch, bitte als Word-Datei", "docx",
     "Schreibe mir eine Bewerbung als Koch", False),
    ("Schreib einen Brief an meinen Vermieter und gib ihn mir als PDF", "pdf",
     "Schreib einen Brief an meinen Vermieter", False),
    ("Erstelle eine PDF mit einer Einkaufsliste", "pdf", "Erstelle eine Einkaufsliste", False),
    ("Kannst du mir eine Word-Datei mit einem Wochenplan machen?", "docx",
     "Kannst du mir einen Wochenplan machen?", False),
    ("Gib mir die Tabelle als CSV", "csv", "Gib mir die Tabelle", False),
    ("Write a cover letter as a Word document", "docx", "Write a cover letter", False),
    ("Mach daraus eine PDF", "pdf", "Mach daraus", True), ("als pdf", "pdf", "", True),
    ("Das bitte als PDF", "pdf", "Das", True), ("mach ne pdf draus", "pdf", "mach draus", True),
    ("Kannst du mir das als Excel-Datei geben?", "xlsx", "Kannst du mir das geben?", True),
    ("Save that as a PDF", "pdf", "Save that", True),
    ("Mach bitte eine Einkaufsliste als Datei", "", "Mach bitte eine Einkaufsliste", False)])
def test_a_wish_for_a_file_is_understood(text: str, ende: str, rest: str, davor: bool) -> None:
    wunsch = gewuenscht(text)
    assert wunsch is not None
    assert (wunsch.ende, wunsch.rest, wunsch.davor) == (ende, rest, davor)


@pytest.mark.parametrize("text", [
    "Wie macht man eine PDF?", "Was ist eine PDF-Datei?", "Kann man Word in PDF umwandeln?",
    "Fasse die PDF zusammen", "Lies die Excel-Datei vor", "Kannst du eine PDF lesen?",
    "Vergleiche PDF und Word", "Ich habe eine PDF bekommen, was nun?", "Was steht in rechnung.pdf?",
    "Übersetze 'als PDF speichern' ins Englische", "Gib mir den Inhalt von main.py",
    "Schau dir die Datei plan.xlsx an und schreib eine Zusammenfassung", "Can you open a PDF?",
    "Mach eine Liste von Dateien", "Erkläre mir das Wort Datei", ""])
def test_a_question_about_files_is_no_wish(text: str) -> None:
    assert gewuenscht(text) is None


@pytest.mark.parametrize(("text", "name"), [
    ("Erstelle rechner.py mit einem Taschenrechner", "rechner.py"),
    ("Speichere die Antwort als notizen.txt", "notizen.txt"),
    ('Speichere das als "Mein Bericht.pdf"', "Mein Bericht.pdf"),
    ("Create a file named plan.md", "plan.md")])
def test_a_given_name_is_kept(text: str, name: str) -> None:
    wunsch = gewuenscht(text)
    assert wunsch is not None and wunsch.name == name


def test_the_letter_goes_into_the_file_not_the_words_around_it() -> None:
    antwort = ("**Vorlage: Kündigung** – füll die Teile aus:\n\n```text\n[Dein Name]\n\nBetreff: "
               "Kündigung Handyvertrag\n\nSehr geehrte Damen und Herren,\n\nhiermit kündige ich "
               "meinen Vertrag.\n```\n\n*Eine feste Vorlage.*")
    ende, inhalt = aus_antwort(antwort, Wunsch("pdf", "x"))
    assert ende == "pdf" and inhalt.startswith("[Dein Name]") and "feste Vorlage" not in inhalt
    assert dateien.name_fuer(Wunsch("pdf", "x"), "pdf", inhalt) == "Kündigung Handyvertrag.pdf"
    brief = "Liebe Oma, alles Gute. " * 9
    strich = f"Gern! Hier ist dein Text:\n\n---\n{brief}\n---\n\nPasst das?"
    assert aus_antwort(strich, Wunsch("docx", ""))[1].startswith("Liebe Oma")


def test_code_and_tables_are_picked_out_of_an_answer() -> None:
    antwort = "So geht es:\n\n```bash\npip install x\n```\n\n```python\nimport x\nprint(x)\n```"
    assert aus_antwort(antwort, Wunsch("py", "")) == ("py", "import x\nprint(x)")
    assert aus_antwort("Nur Text.", Wunsch("py", "")) == ("", "")
    tabelle = "Hier:\n\n| A | B |\n|---|---|\n| 1 | x;y |"
    assert aus_antwort(tabelle, Wunsch("csv", "")) == ("csv", 'A;B\n1;"x;y"')
    assert aus_antwort("Keine Tabelle.", Wunsch("xlsx", "")) == ("", "")
    assert aus_antwort("Das sind **144** Euro.", Wunsch("txt", ""))[1] == "Das sind 144 Euro.\n"


@pytest.mark.parametrize("text", ["als " * 5000, "erstelle " * 3000, "a" * 200_000,
                                  "erstelle " + "a-" * 3000 + ".pdf", '"a' * 5000, " " * 100_000])
def test_a_built_message_does_not_stall_the_wish(text: str) -> None:
    beginn = time.monotonic()
    gewuenscht(text)
    assert time.monotonic() - beginn < 1


# -- Bausteine ------------------------------------------------------------------------------------

def test_emphasis_follows_the_chat() -> None:
    def zeig(text: str) -> list[tuple[str, str]]:
        return [(s.text, "".join(k for k, an in (("F", s.fett), ("K", s.kursiv), ("C", s.code),
                                                 ("D", s.durch), ("L", s.link)) if an))
                for s in laeufe(text)]
    assert zeig("**5 * 3 = 15**") == [("5 * 3 = 15", "F")]
    assert zeig("Schüler*innen und Lehrer*innen") == [("Schüler*innen und Lehrer*innen", "")]
    assert zeig("mein_name_ist 2 * 3 * 4") == [("mein_name_ist 2 * 3 * 4", "")]
    assert zeig("~~alt~~ `a*b` ***x***") == [("alt", "D"), (" ", ""), ("a*b", "C"), (" ", ""),
                                             ("x", "FK")]
    assert zeig("[a_b](https://a.de/x_(y)_z)") == [("a_b", "L")]


def test_a_date_is_no_list_and_lines_stay_lines() -> None:
    bloecke = zerlegen("3. Mai 2027\nBremen\n\n1. eins\n2. zwei\n   ```\n   x = 1\n   ```\n3. drei")
    assert [(b.art, b.marke) for b in bloecke] == [
        ("absatz", ""), ("punkt", "1."), ("punkt", "2."), ("code", ""), ("punkt", "3.")]
    assert bloecke[0].laeufe[0].text == "3. Mai 2027\nBremen" and bloecke[3].text == "x = 1"


# -- Der Agent ------------------------------------------------------------------------------------

@pytest.fixture
def ereignisse() -> list[tuple[str, dict[str, Any]]]:
    return []


@pytest.fixture
def mensch(settings: Settings, toolbox: Toolbox,  # noqa: F811
           ereignisse: list[Any]) -> Agent:
    toolbox.files_allowed = True
    cache = Cache(settings.db_path, 24)
    agent = Agent(settings, cache=cache, toolbox=toolbox,
                  on_event=lambda art, daten: ereignisse.append((art, daten)))
    toolbox.on_event = agent.on_event
    return agent


def _werkzeuge(agent: Agent) -> dict[str, dict[str, Any]]:
    return {s["function"]["name"]: s["function"] for s in agent.tools}


def test_the_model_can_put_a_file_into_the_chat(monkeypatch: Any, mensch: Agent,
                                                ereignisse: list[Any]) -> None:
    llm = ScriptedLLM(
        _message(tool_calls=[_tool_call("create_file", {
            "filename": "rechner.py", "content": "print(1 + 1)"})]),
        _message(content="Der Rechner steht in der Datei."))
    monkeypatch.setattr("litellm.completion", llm)
    ergebnis = mensch.ask("Schreib mir einen Rechner und leg ihn als Datei ab", stream=False)
    assert [(f["name"], f["art"], f["bytes"]) for f in ergebnis.files] == [
        ("rechner.py", "Python", 12)]
    assert dateien.laden(mensch.settings.data_dir, ergebnis.files[0]["id"]) == (
        "rechner.py", b"print(1 + 1)")
    gesagt = json.loads(llm.calls[1]["messages"][-1]["content"])
    assert gesagt["filename"] == "rechner.py" and "print" not in json.dumps(gesagt)
    assert [d["name"] for art, d in ereignisse if art == "file"] == ["rechner.py"]
    assert next(d for art, d in ereignisse if art == "done")["files"] == ergebnis.files
    # Im Verlauf steht die Datei auch -- und verschwindet mit dem Chat.
    verlauf = mensch.cache.chat_history(mensch.session_id)
    assert verlauf[0].meta["files"] == ergebnis.files
    mensch.cache.delete_chat(mensch.session_id)
    assert dateien.laden(mensch.settings.data_dir, ergebnis.files[0]["id"]) is None


def test_a_second_try_replaces_the_first(mensch: Agent) -> None:
    kasten = mensch.toolbox
    erst = kasten.call("create_file", {"filename": "a.py", "content": "def f(:"})
    assert "Zeile 1" in erst["hinweis"]
    kennung = kasten.stats.files[0]["id"]
    kasten.call("create_file", {"filename": "a.py", "content": "def f():\n    pass"})
    assert [f["name"] for f in kasten.stats.files] == ["a.py"]
    assert dateien.laden(mensch.settings.data_dir, kennung) is None
    for n in range(20):
        letzte = kasten.call("create_file", {"filename": f"{n}.txt", "content": "x"})
    assert "error" in letzte and len(kasten.stats.files) == dateien.JE_ANTWORT


def test_the_model_can_read_its_file_again(mensch: Agent) -> None:
    def lies(name: str) -> dict[str, Any]:
        return mensch.toolbox.call("read_chat_file", {"filename": name})
    assert "create_file" in _werkzeuge(mensch) and "read_chat_file" not in _werkzeuge(mensch)
    for name, inhalt in (("Plan.pdf", "# Plan\n\nMontag: Sport"),
                         ("a.csv", "Name;Ort\nMüller;Köln")):
        mensch.toolbox.call("create_file", {"filename": name, "content": inhalt})
    assert "Plan.pdf, a.csv" in _werkzeuge(mensch)["read_chat_file"]["description"]
    assert "Montag: Sport" in lies("plan.pdf")["text"]
    assert lies("a.csv")["text"].startswith("Name;Ort")
    fehlt = lies("../../data.key")
    assert "error" in fehlt and fehlt["files"] == ["Plan.pdf", "a.csv"]
    mensch.clear()
    assert "read_chat_file" not in _werkzeuge(mensch), "ein neuer Chat kennt sie nicht"


def test_without_a_screen_there_are_no_files(settings: Settings,
                                             toolbox: Toolbox) -> None:  # noqa: F811
    """Messenger, Coworker und Subagenten haben keinen Chat, in dem eine Karte laege."""
    agent = Agent(settings, cache=None, toolbox=toolbox)
    assert "create_file" not in _werkzeuge(agent)
    assert "error" in toolbox.call("create_file", {"filename": "a.txt", "content": "x"})
    assert not (settings.data_dir / "dateien").exists()


@pytest.mark.parametrize(("name", "fragt"), [
    ("start.bat", True), ("a.vbs", True), ("Liste.pdf", False), ("rechner.py", False),
    ("a.csv", False)])
def test_after_outside_text_a_file_that_runs_needs_a_yes(mensch: Agent, name: str,
                                                         fragt: bool) -> None:
    fragen: list[str] = []
    mensch.toolbox.ask_handler = lambda frage, _: fragen.append(frage) or "nein"
    mensch.toolbox.untrusted_seen = True
    antwort = mensch.toolbox.call("create_file", {"filename": name, "content": "x = 1"})
    assert bool(fragen) == fragt and ("error" in antwort) == fragt
    if name == "rechner.py":
        assert mensch.toolbox.stats.files[0]["fremd"] is True, "die Karte warnt"


def test_programs_pass_the_same_check_as_code_in_the_vm(settings: Settings) -> None:
    gefragt: list[str] = []

    def richter(prompt: str, model: str, _: Any) -> str:
        gefragt.append(prompt)
        return json.dumps({"zulaessig": True, "regel": "", "grund": "", "missbrauch": True,
                           "missbrauch_art": "Schadsoftware bauen", "missbrauch_schwere": 3})
    waechter = guardrails.Guard(settings, ask=richter)
    brief = {"filename": "Brief.pdf", "content": "Liebe Oma"}
    assert waechter.check_call("create_file", brief).allowed and not gefragt
    urteil = waechter.check_call("create_file", {"filename": "x.py", "content": "import os"})
    assert gefragt and urteil.abuse, "ein Programm sieht der Schutzfilter an"


def test_make_that_a_pdf_needs_no_model(monkeypatch: Any, mensch: Agent) -> None:
    llm = ScriptedLLM(_message(content="# Packliste\n\n- Zelt\n- Schlafsack\n\nViel Spaß!"))
    monkeypatch.setattr("litellm.completion", llm)
    mensch.ask("Was brauche ich zum Zelten?", stream=False)
    ergebnis = mensch.ask("Mach daraus eine PDF", stream=False)
    assert len(llm.calls) == 1, "kein zweiter Aufruf"
    assert [f["name"] for f in ergebnis.files] == ["Packliste.pdf"]
    assert "Packliste.pdf" in ergebnis.answer
    assert "Schlafsack" in pdf_lesen(dateien.laden(
        mensch.settings.data_dir, ergebnis.files[0]["id"])[1]).text


def test_a_model_without_tools_gets_a_file_too(monkeypatch: Any, mensch: Agent) -> None:
    monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    llm = ScriptedLLM(_message(
        content="# Einladung\n\nLiebe Nachbarn, am Samstag feiern wir im Hof."))
    monkeypatch.setattr("litellm.completion", llm)
    ergebnis = mensch.ask("Schreib eine Einladung an die Nachbarn als Word-Datei", stream=False)
    assert [f["name"] for f in ergebnis.files] == ["Einladung.docx"]
    gestellt = llm.calls[0]["messages"][-1]["content"]
    assert "Schreib den fertigen Inhalt" in gestellt
    from aquaticy.agent import own_words

    assert own_words(gestellt) == "Schreib eine Einladung an die Nachbarn als Word-Datei"


@pytest.mark.parametrize("antwort", [
    "An welche Firma soll die Bewerbung gehen?",
    "Das kann ich nicht: Dafür brauche ich mehr Angaben von dir, und zwar deinen Namen.", "Kurz."])
def test_a_refusal_or_question_becomes_no_file(monkeypatch: Any, mensch: Agent,
                                               antwort: str) -> None:
    monkeypatch.setattr("litellm.completion", ScriptedLLM(_message(content=antwort)))
    assert mensch.ask("Schreib eine Bewerbung als PDF", stream=False).files == []


@pytest.mark.parametrize("modell", ["aquaticy/standard", "aquaticy/max"])
def test_standard_and_max_can_do_it(mensch: Agent, modell: str) -> None:
    """Beide sind keine Sprachmodelle: Die Vorlage wird zur Datei, eine Absage nicht."""
    mensch.settings.model = modell
    ergebnis = mensch.ask("Schreib eine Kündigung für mein Fitnessstudio als PDF", stream=False)
    assert [f["name"] for f in ergebnis.files] == ["Kündigung für mein Fitnessstudio.pdf"]
    text = pdf_lesen(dateien.laden(mensch.settings.data_dir, ergebnis.files[0]["id"])[1]).text
    assert "hiermit kündige ich" in text and "Vorlage" not in text
    ergebnis = mensch.ask("Mach daraus eine Word-Datei", stream=False)
    assert ergebnis.files[0]["name"].endswith(".docx")
    assert mensch.ask("Schreib einen Roman über Drachen als PDF", stream=False).files == []
    mensch.clear()
    assert "Zum Beispiel" in mensch.ask("Mach daraus eine PDF", stream=False).answer


def test_the_terminal_saves_files_and_never_overwrites(tmp_path: Path, monkeypatch: Any) -> None:
    from aquaticy import cli

    monkeypatch.chdir(tmp_path)
    settings = Settings(data_dir=tmp_path / "data")
    ergebnis = SimpleNamespace(files=[
        dateien.ablegen(settings.data_dir, "a.txt", inhalt) for inhalt in (b"eins", b"zwei")]
        + [{"id": "0" * 13 + "-" + "0" * 24, "name": "weg.txt"}, {}])
    cli._dateien_ablegen(SimpleNamespace(settings=settings), ergebnis)
    cli._dateien_ablegen(SimpleNamespace(settings=settings), SimpleNamespace())
    assert {p.name: p.read_bytes() for p in (tmp_path / "exports").iterdir()} == {
        "a.txt": b"eins", "a-2.txt": b"zwei"}


# -- Der Server -----------------------------------------------------------------------------------

def _holen(port: int, pfad: str, daten: Any = None) -> Any:  # noqa: F811
    import http.client

    verbindung = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    koerper = None if daten is None else json.dumps(daten).encode()
    verbindung.request("GET" if daten is None else "POST", pfad, body=koerper,
                       headers={"Content-Type": "application/json"})
    antwort = verbindung.getresponse()
    return SimpleNamespace(status=antwort.status, kopf=antwort.headers, daten=antwort.read())


def test_the_browser_only_ever_downloads(port: int, session: web.ChatSession) -> None:  # noqa: F811
    """HTML aus dem Modell darf nie auf der Adresse von Aquaticy laufen."""
    eintrag = dateien.ablegen(session.settings().data_dir, "Seite „ü“.html", b"<script>1</script>")
    antwort = _holen(port, "/api/files?id=" + eintrag["id"])
    assert (antwort.status, antwort.daten) == (200, b"<script>1</script>")
    assert antwort.kopf["Content-Type"] == "application/octet-stream"
    assert antwort.kopf["Content-Disposition"].startswith("attachment;")
    assert "filename*=UTF-8''Seite%20%E2%80%9E%C3%BC" in antwort.kopf["Content-Disposition"]
    assert antwort.kopf["X-Content-Type-Options"] == "nosniff"
    for falsch in ("", "../data.key", "0" * 13 + "-" + "0" * 24):
        assert _holen(port, "/api/files?id=" + falsch).status == 404


@pytest.mark.parametrize(("art", "anfang"), [("pdf", b"%PDF-"), ("docx", b"PK"), ("txt", b"Hallo")])
def test_any_answer_can_be_saved(port: int, session: web.ChatSession, art: str,  # noqa: F811
                                 anfang: bytes) -> None:
    antwort = _holen(port, "/api/files", {"format": art, "text": "Hallo **Welt**",
                                          "question": "Schreib mir einen Gruß"})
    assert antwort.status == 200 and antwort.daten.startswith(anfang)
    assert f"Gru%C3%9F.{art}" in antwort.kopf["Content-Disposition"]
    assert not (session.settings().data_dir / "dateien").exists(), "gespeichert wird nichts"


@pytest.mark.parametrize(("daten", "status"), [
    ({"format": "xlsx", "text": "ohne Tabelle"}, 400), ({"format": "exe", "text": "x"}, 400),
    ({"format": "pdf", "text": ""}, 400), ({"format": "pdf", "text": "x" * 300_001}, 413),
    ({}, 400), ({"format": ["pdf"], "text": {"a": 1}}, 400)])
def test_bad_requests_get_a_sentence(port: int, session: web.ChatSession,  # noqa: F811
                                     daten: Any, status: int) -> None:
    antwort = _holen(port, "/api/files", daten)
    assert antwort.status == status and len(json.loads(antwort.daten)["error"]) > 5


def test_an_opened_chat_brings_its_files(tmp_path: Path, monkeypatch: Any,
                                         session: web.ChatSession) -> None:  # noqa: F811
    settings = session.settings()
    eintrag = dateien.ablegen(settings.data_dir, "plan.md", b"# Plan")
    cache = Cache(settings.db_path, settings.cache_ttl_hours)
    cache.add_history(session_id="s1", question="Mach einen Plan", answer="Fertig.",
                      meta={"files": [{**eintrag, "pfad": "/geheim"}, "kaputt", {"id": "x"}]})
    agent = SimpleNamespace(toolbox=SimpleNamespace(chat_files={}, untrusted_seen=False),
                            resume=lambda *a, **k: None)
    monkeypatch.setattr(session, "agent", lambda: agent)
    geoeffnet = session.open_chat("s1")
    assert geoeffnet["turns"][0]["files"] == [eintrag], "nur bekannte Felder, nur echte Eintraege"
    assert agent.toolbox.chat_files == {"plan.md": eintrag["id"]}


def test_a_chat_in_the_browser_may_make_files(monkeypatch: Any,
                                              web_settings: Any) -> None:  # noqa: F811
    monkeypatch.setattr(web, "AUTH", None, raising=False)
    assert web.ChatSession().agent().toolbox.files_allowed is True


# -- Word und Excel hochladen ---------------------------------------------------------------------

@pytest.mark.parametrize(("name", "daten", "erwartet"), [
    ("Brief.docx", word_aus("# Rechnung\n\nBitte zahle **89,90 €** bis Freitag."), "89,90 €"),
    ("Liste.xlsx", excel_aus("Name;Betrag\nMüller;12,50"), "Müller | 12,5"),
    ("alt.rtf", rb"{\rtf1\ansi\ansicpg1252 Gr\'fc\'dfe aus Bremen}", "Grüße aus Bremen"),
    ("mail.eml", b"From: a@example.org\nSubject: Termin\nContent-Type: text/plain; "
                 b"charset=utf-8\n\nWir sehen uns um 10 Uhr.", "Wir sehen uns um 10 Uhr.")])
def test_office_files_can_be_attached(session: web.ChatSession, name: str,  # noqa: F811
                                      daten: bytes, erwartet: str) -> None:
    block = session._one_attachment(SimpleNamespace(), name, daten)
    kopf, _, inhalt = block.partition("\n")
    assert kopf.startswith("[") and name in kopf and erwartet in inhalt


@pytest.mark.parametrize("daten", [
    b"PK\x03\x04kaputt", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600, b"{\\rtf1 }"])
def test_unreadable_office_files_say_why(session: web.ChatSession,  # noqa: F811
                                         daten: bytes) -> None:
    block = session._one_attachment(SimpleNamespace(), "alt.doc", daten)
    assert re.search(r"beschädigt|altes Office-Format|kein Text", block)

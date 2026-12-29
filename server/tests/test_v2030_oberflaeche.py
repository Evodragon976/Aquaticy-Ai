"""20.3.0: Dateien im Chat, im echten Browser -- Karten, Ansehen, Herunterladen, „Als Datei“."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from aquaticy import web
from aquaticy.dateien import ablegen, erstellen
from tests.seite import HTML, browser, gesendet, seite
from tests.test_web import port, session, web_settings  # noqa: F401

QUELLE = HTML.read_text(encoding="utf-8")
CODE = "0" * 13 + "-" + "a" * 24
PDF = "0" * 13 + "-" + "b" * 24
BOESE = "<img src=x onerror=window.boese=1>"
DATEIEN = [
    {"id": CODE, "name": "rechner.py", "bytes": 4300, "art": "Python"},
    {"id": PDF, "name": "Kündigung für mein Fitnessstudio.pdf", "bytes": 21_000, "art": "PDF"}]


@pytest.fixture(scope="module")
def offen() -> Iterator[Any]:
    with browser() as chromium:
        yield chromium


def _antwortet(pg: Any, text: str, dateien: list[dict[str, Any]]) -> None:
    """Eine Antwort, wie der Server sie schickt: Stueck fuer Stueck, am Ende „done“."""
    ereignisse = [{"type": "file", **d} for d in dateien] + [
        {"type": "chunk", "text": text}, {"type": "done", "files": dateien}]
    pg.route("**/api/chat", lambda route: route.fulfill(
        status=200, content_type="text/event-stream",
        body="".join(f"data: {json.dumps(e)}\n\n" for e in ereignisse)))
    pg.fill("#input", "Schreib mir einen Rechner")
    pg.press("#input", "Enter")
    pg.wait_for_selector(".answer-tools")


def _liefert(pg: Any, inhalt: bytes, name: str = "x", status: int = 200) -> list[Any]:
    """Beantwortet /api/files wie der Server und merkt sich die Anfragen."""
    anfragen: list[Any] = []

    def gib(route: Any) -> None:
        anfragen.append(route.request.post_data_json if route.request.method == "POST"
                        else route.request.url)
        route.fulfill(status=status, body=inhalt, headers={
            "Content-Type": "application/json" if status != 200 else "application/octet-stream",
            "Content-Disposition": f"attachment; filename=\"x\"; filename*=UTF-8''{name}"})
    pg.route("**/api/files**", gib)
    return anfragen


def test_files_stand_under_the_answer(offen: Any) -> None:
    with seite(offen) as pg:
        _antwortet(pg, "Der Rechner ist fertig.", DATEIEN)
        karten = pg.evaluate("""() => [...document.querySelectorAll(".file-card")].map(k => ({
          art: k.querySelector(".art").textContent, name: k.querySelector(".name").textContent,
          gross: k.querySelector(".groesse").textContent,
          knoepfe: [...k.querySelectorAll(".tun > *")].map(b => b.textContent),
          laden: k.querySelector("a").getAttribute("download"),
          ziel: k.querySelector("a").getAttribute("href")}))""")
        assert karten == [
            {"art": "Python", "name": "rechner.py", "gross": "4 KB",
             "knoepfe": ["Ansehen", "Herunterladen"], "laden": "rechner.py",
             "ziel": "/api/files?id=" + CODE},
            {"art": "PDF", "name": DATEIEN[1]["name"], "gross": "21 KB",
             "knoepfe": ["Herunterladen"], "laden": DATEIEN[1]["name"],
             "ziel": "/api/files?id=" + PDF}]
        assert pg.evaluate("""() => { const b = $(".file-card").closest(".msg, .turn, article")
          || document.body; return b.textContent.indexOf("Der Rechner ist fertig.")
          < b.textContent.indexOf("Herunterladen"); }"""), "erst die Antwort, dann die Dateien"


def test_the_download_really_arrives(offen: Any, port: int,  # noqa: F811
                                     session: web.ChatSession) -> None:  # noqa: F811
    """Mit dem echten Server: Name mit Umlaut und jedes Byte kommen an, die Seite bleibt stehen."""
    daten = erstellen("Kündigung.pdf", "Hiermit kündige ich.").daten
    eintrag = ablegen(session.settings().data_dir, "Kündigung.pdf", daten)
    kontext = offen.new_context(locale="de-DE")
    try:
        pg = kontext.new_page()
        pg.goto(f"http://127.0.0.1:{port}/")
        pg.evaluate("""(datei) => { document.body.innerHTML = "<div><p></p></div>";
          renderFiles(document.querySelector("p"), [datei]); }""", eintrag)
        with pg.expect_download() as laden:
            pg.click(".file-card .holen")
        with open(laden.value.path(), "rb") as datei:
            assert datei.read() == daten
        assert laden.value.suggested_filename == "Kündigung.pdf"
        assert pg.url == f"http://127.0.0.1:{port}/" and pg.locator(".file-card").count() == 1
    finally:
        kontext.close()


def test_code_can_be_read_in_the_chat(offen: Any) -> None:
    """Der Inhalt ist nur Text: HTML darin laeuft nie."""
    with seite(offen) as pg:
        _antwortet(pg, "Fertig.", DATEIEN[:1])
        _liefert(pg, b"\xef\xbb\xbf" + f"print('Äpfel')\n{BOESE}".encode())
        knopf = pg.locator(".file-card .tun button")
        assert knopf.get_attribute("aria-expanded") == "false"
        knopf.click()
        pg.wait_for_selector(".file-card pre")
        assert pg.evaluate("$('.file-card pre').textContent") == f"print('Äpfel')\n{BOESE}"
        assert (knopf.text_content(), knopf.get_attribute("aria-expanded")) == ("Schließen", "true")
        assert not pg.evaluate("!!window.boese || !!$('.file-card img')")
        knopf.click()
        assert pg.locator(".file-card pre").count() == 0
        assert (knopf.text_content(), knopf.get_attribute("aria-expanded")) == ("Ansehen", "false")


def test_a_deleted_file_says_so(offen: Any) -> None:
    with seite(offen) as pg:
        _antwortet(pg, "Fertig.", DATEIEN[:1])
        _liefert(pg, json.dumps({"error": "Diese Datei gibt es nicht mehr."}).encode(), status=404)
        pg.click(".file-card .tun button")
        pg.wait_for_selector("#guard-ok", state="visible")
        assert "Diese Datei gibt es nicht mehr." in pg.inner_text("body")
        assert pg.locator(".file-card pre").count() == 0


def test_a_name_is_only_text(offen: Any) -> None:
    """Der Name kommt vom Modell -- und das kann fremden Text gelesen haben."""
    boese = [{"id": CODE, "name": BOESE + ".txt", "bytes": 5, "art": BOESE, "fremd": True},
             {"id": "../../x", "name": "a.txt", "bytes": 1, "art": "Text"},
             {"id": PDF, "name": "", "bytes": 1, "art": "Text"}, None, "x"]
    with seite(offen) as pg:
        pg.evaluate("""(dateien) => { const h = document.createElement("div");
          h.innerHTML = "<p></p>"; document.body.appendChild(h);
          renderFiles(h.firstChild, dateien); renderFiles(h.firstChild, "quatsch");
          renderFiles(h.firstChild, dateien); }""", boese)
        assert pg.locator(".file-card").count() == 1
        assert pg.evaluate("$('.file-card .name').textContent") == BOESE + ".txt"
        assert not pg.evaluate("!!window.boese || !!$('.file-card img')")
        assert "Prüfe die Datei" in pg.inner_text(".file-card .warnung")


def test_an_answer_can_be_saved_in_every_format(offen: Any) -> None:
    tabelle = "Hier:\n\n| A | B |\n|---|---|\n| 1 | 2 |"
    with seite(offen) as pg:
        _antwortet(pg, tabelle, [])
        assert pg.locator(".file-card, .result-files").count() == 0, "ohne Datei keine Karte"
        anfragen = _liefert(pg, b"%PDF-", "Rechner.pdf")
        knopf = pg.locator('.answer-tools [data-do="save"]')
        knopf.click()
        formate = pg.locator(".answer-tools .format")
        assert formate.all_text_contents() == ["PDF", "Word", "Excel", "Text", "Markdown"]
        assert pg.evaluate("document.activeElement.textContent") == "PDF"
        with pg.expect_download() as laden:
            formate.nth(0).click()
        assert laden.value.suggested_filename == "Rechner.pdf"
        assert anfragen == [{"format": "pdf", "text": tabelle, "lang": "de",
                             "question": "Schreib mir einen Rechner"}]
        with pg.expect_download() as laden:
            formate.nth(4).click()
        assert laden.value.suggested_filename == "schreib-mir-einen-rechner.md"
        assert len(anfragen) == 1, "Markdown macht die Seite selbst"
        knopf.click()
        assert formate.count() == 0 and knopf.get_attribute("aria-expanded") == "false"


def test_excel_is_only_offered_for_a_table(offen: Any) -> None:
    with seite(offen) as pg:
        _antwortet(pg, "Nur ein Satz – ohne | Tabelle.", [])
        pg.click('.answer-tools [data-do="save"]')
        assert "Excel" not in pg.locator(".answer-tools .format").all_text_contents()


def test_a_failed_file_gets_a_sentence(offen: Any) -> None:
    with seite(offen) as pg:
        _antwortet(pg, "你好", [])
        _liefert(pg, json.dumps({"error": "Diese Schrift kann ich nicht als PDF schreiben. "
                                          "Als Word-Datei geht es."}).encode(), status=400)
        pg.click('.answer-tools [data-do="save"]')
        pg.click(".answer-tools .format")
        pg.wait_for_selector("#guard-ok", state="visible")
        assert "Als Word-Datei geht es." in pg.inner_text("body")
        assert pg.locator(".answer-tools .format").first.is_enabled()


def test_an_old_chat_still_shows_its_files(offen: Any) -> None:
    offener = {"ok": True, "kind": "chat", "mode": "normal", "turns": [
        {"question": "Mach mir einen Plan", "answer": "Fertig.", "files": DATEIEN[:1]},
        {"question": "Danke", "answer": "Gern."}]}
    with seite(offen, {"/api/open": offener}) as pg:
        pg.evaluate("openChat('c2')")
        pg.wait_for_selector(".file-card")
        assert pg.locator(".file-card").count() == 1
        assert gesendet(pg, "/api/open")


@pytest.mark.parametrize("breite", [320, 390, 768])
def test_a_long_name_fits_on_a_phone(offen: Any, breite: int) -> None:
    lang = [{"id": CODE, "name": "Sehr_langer_Dateiname_ohne_jede_Luecke_" * 3 + ".py",
             "bytes": 1_900_000, "art": "JavaScript", "fremd": True}, *DATEIEN]
    with seite(offen, breite=breite) as pg:
        _antwortet(pg, "Fertig.", lang)
        _liefert(pg, b"x = '" + b"lang " * 300 + b"'")
        pg.locator(".file-card .tun button").first.click()
        pg.wait_for_selector(".file-card pre")
        raus = pg.evaluate("""() => [...document.querySelectorAll(".file-card, .file-card *")]
          .filter(el => el.getBoundingClientRect().right > innerWidth + 1
                        && !el.closest("pre")).map(el => el.className)""")
        assert raus == [] and pg.evaluate("document.documentElement.scrollWidth") <= breite


def test_the_english_page_speaks_english(offen: Any) -> None:
    with seite(offen, zustand={"lang": "en"}) as pg:
        _antwortet(pg, "Done.", [{**DATEIEN[0], "fremd": True},
                                 {"id": PDF, "name": "a.png", "bytes": 9, "art": "Bild"}])
        pg.click('.answer-tools [data-do="save"]')
        pg.wait_for_function("!$('.answer-tools').textContent.includes('Als Datei')")
        text = pg.inner_text(".result-files") + pg.inner_text(".answer-tools")
        for englisch in ("Image", "Download", "View", "Check the file", "As file", "Copy"):
            assert englisch in text, englisch
        for deutsch in ("Bild", "Herunterladen", "Ansehen", "Prüfe", "Als Datei", "Kopieren"):
            assert deutsch not in text, deutsch


def test_every_kind_of_file_can_be_picked() -> None:
    """Mit einer Liste erlaubter Endungen waren .py und .docx auf dem Handy ausgegraut."""
    import re

    feld = re.search(r'<input[^>]*id="picker"[^>]*>', QUELLE)
    assert feld and "accept" not in feld.group(0) and "multiple" in feld.group(0)

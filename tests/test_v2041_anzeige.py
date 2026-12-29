"""20.4.1: Wie der Chat eine Antwort zeigt -- Listen, Datum, Zitate, Links -- und „Als PDF“."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import unquote

import pytest

from aquaticy import web
from aquaticy.bloecke import zerlegen
from tests.test_v1645 import _md


def _text(html: str) -> list[str]:
    """Was dasteht: jede Zeile mit ihrer Nummer, so wie der Browser sie zaehlt."""
    zeilen: list[str] = []
    zaehler: list[int | None] = []
    for marke, text in re.findall(r"(<[^>]*>)|([^<]+)", html):
        if marke.startswith("<ol"):
            zaehler.append(int(re.findall(r'start="(\d+)"', marke)[0]) - 1)
        elif marke == "<ul>":
            zaehler.append(None)
        elif marke in ("</ol>", "</ul>"):
            zaehler.pop()
        elif marke.startswith("<li"):
            wert, hoch = re.findall(r'value="(\d+)"', marke), zaehler[-1]
            if hoch is not None:
                zaehler[-1] = int(wert[0]) if wert else hoch + 1
            zeilen.append("  " * (len(zaehler) - 1) + (f"{zaehler[-1]}. " if hoch is not None
                                                       else "• "))
        elif marke in ("<p>", "<h3>", "<blockquote>", "<br>"):
            zeilen.append("")
        elif text.strip() and zeilen:
            zeilen[-1] += text
    return [z for z in zeilen if z.strip()]


# -- Listen ---------------------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "soll"), [
    # Vorher: 3. Oktober, 4. Oktober, 5. November.
    ("3. Oktober: Einheit\n31. Oktober: Reformation\n1. November: Allerheiligen",
     ["3. Oktober: Einheit", "31. Oktober: Reformation", "1. November: Allerheiligen"]),
    # Vorher: 3, 4, 5.
    ("3. Bronze\n2. Silber\n1. Gold", ["3. Bronze", "2. Silber", "1. Gold"]),
    ("5) fünf\n7) sieben\n12) zwölf", ["5. fünf", "7. sieben", "12. zwölf"]),
    ("2019. Umzug\n2023. Neubau", ["2019. Umzug", "2023. Neubau"]),
    ("1. a\n2. b\n1. x\n2. y", ["1. a", "2. b", "1. x", "2. y"]),
    # "1. 1. 1." heisst: zaehl selbst. Auch wenn Code dazwischen steht.
    ("1. a\n1. b\n1. c", ["1. a", "2. b", "3. c"]),
    ("1. a\n1. b\n2. c", ["1. a", "2. b", "3. c"]),
    ("1. eins\n\n2. zwei\n\n3. drei", ["1. eins", "2. zwei", "3. drei"]),
    # Ebenen: Vorher standen alle Punkte gleich weit links.
    ("1. Erstens\n   - Punkt a\n     - tief\n   - Punkt b\n2. Zweitens",
     ["1. Erstens", "  • Punkt a", "    • tief", "  • Punkt b", "2. Zweitens"]),
    ("- A\n  1. eins\n  2. zwei\n- B", ["• A", "  1. eins", "  2. zwei", "• B"]),
    ("- a\n - b\n- c", ["• a", "• b", "• c"]),
    ("- [ ] offen\n- [x] fertig", ["• ☐ offen", "• ☑ fertig"]),
    ("1. eins\n   mehr dazu\n2. zwei", ["1. eins", "mehr dazu", "2. zwei"]),
])
def test_a_list_keeps_its_numbers(text: str, soll: list[str]) -> None:
    html = _md(text)
    assert _text(html) == soll
    assert [html.count(f"<{t}") for t in ("ol", "ul", "li")] == [
        html.count(f"</{t}>") for t in ("ol", "ul", "li")], "jede Liste geht wieder zu"


def test_steps_with_code_between_them_count_on() -> None:
    html = _md("1. Erst:\n```sh\nls\n```\n1. Dann:\n```sh\npwd\n```\n1. Fertig")
    assert re.findall(r'<ol start="(\d)"><li>([^<]+)', html) == [
        ("1", "Erst:"), ("2", "Dann:"), ("3", "Fertig")]


@pytest.mark.parametrize(("text", "nummern"), [
    ("3. c\n2. b\n1. a", ["3.", "2.", "1."]), ("1. a\n1. b\n1. c", ["1.", "2.", "3."]),
    ("1. a\n2. b\n1. x", ["1.", "2.", "1."]), ("5) f\n7) s", ["5.", "7."]),
    ("1. a\n   ```\n   x\n   ```\n1. b", ["1.", "2."])])
def test_pdf_and_word_count_like_the_chat(text: str, nummern: list[str]) -> None:
    assert [b.marke for b in zerlegen(text) if b.art == "punkt"] == nummern


# -- Zeichen und Links ----------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "html"), [
    (r"5 \* 3 und datei\_name", "<p>5 * 3 und datei_name</p>"),
    (r"1\. kein Punkt", "<p>1. kein Punkt</p>"), (r"C:\Max\.config", r"<p>C:\Max\.config</p>"),
    ("~~alt~~ neu", "<p><del>alt</del> neu</p>"), ("##### Klein", "<h3>Klein</h3>"),
    ("## Titel ##", "<h3>Titel</h3>"), ("# C# lernen", "<h3>C# lernen</h3>"),
    ("> eins\n> zwei\n\nEnde", "<blockquote>eins<br>zwei</blockquote><p>Ende</p>"),
    ("[Einleitung](#einleitung) und [Plan](plan.pdf)", "<p>Einleitung und Plan</p>"),
    ("[Mail](mailto:a@b.de)", '<p><a href="mailto:a@b.de">Mail</a></p>')])
def test_no_raw_signs_in_the_answer(text: str, html: str) -> None:
    assert _md(text) == html


def test_links_and_pictures() -> None:
    def ziele(text: str) -> list[tuple[str, str]]:
        return re.findall(r'<a href="([^"]*)"[^>]*>([^<]*)</a>', _md(text))
    assert ziele("Siehe <https://a.example/x>.") == [("https://a.example/x", "https://a.example/x")]
    # Aquaticy laedt nie von selbst ein Bild aus dem Netz. Es bleibt ein Link, ohne "!" davor.
    assert ziele("![Karte](https://a.example/k.png)") == [("https://a.example/k.png", "Karte")]
    assert ziele("[![Bau](https://a.example/b.svg)](https://b.example)") == [
        ("https://b.example", "Bau")]
    html = _md("![Karte](https://a.example/k.png) [x](javascript:alert(1)) [y](data:text/html,x)")
    assert "<img" not in html and "!" not in html and html.count("<a ") == 1
    assert not re.search(r'href="(?!https?:|mailto:|tel:)', _md(
        '[a](mailto:x@y.z"onclick=1) [b](tel:+49"x) <https://a.example/"onmouseover="1>'))
    assert "onclick=" not in re.sub(r">[^<]*<", "><", _md('[a](mailto:x@y.z"onclick=1)'))


# -- Knopf „Als PDF“ ------------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "sprache", "hinweis"), [
    ("Hallo heißt 你好.", "de", "Diese Zeichen kann die PDF nicht zeigen: 你 好. "
                               "In einer Word-Datei bleiben sie."),
    ("Hello is 你好.", "en",
     "The PDF can't show these characters: 你 好. A Word file keeps them."),
    ("Schönen Tag 🎉", "de", ""), ("Привет, a → b", "de", "")])
def test_the_pdf_button_says_what_is_missing(monkeypatch: Any, text: str, sprache: str,
                                             hinweis: str) -> None:
    """Vorher fehlten die Zeichen in der PDF, ohne ein Wort. Ein Emoji ist kein Verlust."""
    kopf: dict[str, str] = {}
    handler = object.__new__(web.Handler)
    monkeypatch.setattr(handler, "send_response", lambda *_: None, raising=False)
    monkeypatch.setattr(handler, "send_header", lambda k, w: kopf.__setitem__(k, w), raising=False)
    monkeypatch.setattr(handler, "_flush_headers", lambda: None, raising=False)
    monkeypatch.setattr(handler, "end_headers", lambda: None, raising=False)
    monkeypatch.setattr(handler, "_inhalt", lambda daten: None, raising=False)
    handler._answer_file(json.loads(json.dumps({"format": "pdf", "text": text, "lang": sprache})))
    assert kopf["Content-Disposition"].startswith("attachment")
    assert unquote(kopf.get("X-Aquaticy-Hinweis", "")) == hinweis

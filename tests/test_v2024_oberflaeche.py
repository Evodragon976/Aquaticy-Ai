"""20.2.4: Die Oberflaeche ist mit Vorleseprogramm und Fingern gut zu bedienen.

Gefunden mit axe-core: ein Attribut, das am Eingabefeld nicht erlaubt ist (die Liste der Befehle
blieb stumm), zu blasser Hinweis zur KI, zu kleine Links und eine Seite ohne Hauptueberschrift.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import ClassVar

import pytest

from tests.test_v1122 import _en, _ui
from tests.test_v1645 import _md

#: Diese ARIA-Angaben kennt ein Textfeld (WAI-ARIA 1.2, Rolle textbox) zusaetzlich zu den globalen.
AM_TEXTFELD = {
    "aria-activedescendant", "aria-autocomplete", "aria-controls", "aria-describedby",
    "aria-haspopup", "aria-label", "aria-labelledby", "aria-multiline", "aria-placeholder",
    "aria-readonly", "aria-required",
}


class _Seite(HTMLParser):
    """Sammelt Tags mit ihren Attributen und dem Weg dorthin."""

    LEER: ClassVar[set[str]] = {
        "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
            "track", "wbr", "path", "circle", "rect", "line", "polyline", "polygon", "ellipse"}

    def __init__(self) -> None:
        super().__init__()
        self.weg: list[tuple[str, dict[str, str | None]]] = []
        self.alle: list[tuple[str, dict[str, str | None], list]] = []

    def handle_starttag(self, tag, attrs):
        eintrag = (tag, dict(attrs))
        self.alle.append((*eintrag, list(self.weg)))
        if tag not in self.LEER:
            self.weg.append(eintrag)

    def handle_startendtag(self, tag, attrs):
        self.alle.append((tag, dict(attrs), list(self.weg)))

    def handle_endtag(self, tag):
        while self.weg and self.weg.pop()[0] != tag:
            pass


@pytest.fixture(scope="module")
def seite() -> _Seite:
    leser = _Seite()
    leser.feed(_ui())
    return leser


def _mit_id(seite: _Seite, name: str):
    return next(eintrag for eintrag in seite.alle if eintrag[1].get("id") == name)


def test_the_input_only_uses_attributes_a_text_field_may_have(seite):
    """``aria-expanded`` gibt es am Textfeld nicht: Vorleser liessen die Befehlsliste weg."""
    _, angaben, _ = _mit_id(seite, "input")
    fremd = {name for name in angaben if name.startswith("aria-")} - AM_TEXTFELD
    assert not fremd
    assert angaben["aria-haspopup"] == "listbox"
    assert angaben["aria-controls"] == "slash-liste"
    im_programm = set(re.findall(r'\binput\.setAttribute\("(aria-[a-z]+)"', _ui()))
    assert im_programm and not im_programm - AM_TEXTFELD


def _farbe(text: str) -> tuple[float, float, float]:
    r, g, b = (int(text[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return r, g, b


def _hell(farbe: tuple[float, float, float]) -> float:
    r, g, b = (w / 12.92 if w <= 0.04045 else ((w + 0.055) / 1.055) ** 2.4 for w in farbe)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.parametrize("dunkel", [False, True])
def test_the_note_about_ai_is_readable(dunkel):
    """Kleine Schrift braucht 4,5:1. Durchsichtig waren es nur 3,7:1 und 4,1:1."""
    text = _ui()
    anfang = text.index(':root[data-theme="dark"]{') if dunkel else text.index("--bg:")
    werte = {name: re.search(rf"--{name}:(#[0-9a-f]{{6}})", text[anfang:]).group(1)
             for name in ("bg", "text-3")}
    regel = re.search(r"\n\.ki-hinweis\{([^}]*)\}", text).group(1)
    deckt = float((re.search(r"opacity:([\d.]+)", regel) or [0, "1"])[1])
    vorn, hinten = _farbe(werte["text-3"]), _farbe(werte["bg"])
    gemischt = tuple(v * deckt + h * (1 - deckt) for v, h in zip(vorn, hinten, strict=True))
    oben, unten = sorted((_hell(gemischt), _hell(hinten)), reverse=True)
    assert (oben + 0.05) / (unten + 0.05) >= 4.5


def test_the_page_always_has_one_visible_main_heading(seite):
    """Im Chat verschwindet die Begruessung und mit ihr die einzige Hauptueberschrift."""
    ueberschriften = [(angaben, weg) for tag, angaben, weg in seite.alle
                      if tag == "h1" and any(t == "main" for t, _ in weg)]
    assert {a.get("id") for a, _ in ueberschriften} == {"greeting", "chat-titel"}
    text = _ui()
    assert "body.start .nur-vorlesen{display:none}" in text
    # Unsichtbar fuer die Augen, aber nicht mit display:none auch fuer Vorleser weg.
    regel = re.search(r"\n\.nur-vorlesen\{([^}]*)\}", text).group(1)
    assert "clip-path" in regel and "display" not in regel and "visibility" not in regel
    assert _en()["Chat mit Aquaticy"] == "Chat with Aquaticy"


def test_sign_in_and_consent_sit_in_a_named_region(seite):
    """Ohne Bereich findet ein Vorleser den Einstieg nicht."""
    _, angaben, _ = _mit_id(seite, "auth-gate")
    assert angaben["role"] == "region" and angaben["aria-label"] in _en()
    _, _, weg = _mit_id(seite, "consent-card")
    assert any(a.get("id") == "auth-gate" for _, a in weg)


def test_the_legal_links_are_large_enough_to_tap():
    """Mindestens 24 px hoch (WCAG 2.5.8), sonst trifft man am Handy den falschen."""
    text = _ui()
    if ".legal-links a" not in text:
        assert 'class="legal-links"' not in text
        return
    regeln = re.findall(r"\n[^\n{]*\.legal-links a[^{]*\{([^}]*)\}", text)
    hoehe = [int(z) for r in regeln for z in re.findall(r"min-height:(\d+)px", r)]
    assert hoehe and max(hoehe) >= 24 and any("inline-flex" in r for r in regeln)


# -- Antworten: Tabellen und lange Adressen --------------------------------------------------
@pytest.mark.parametrize("text, kopf, zeilen", [
    ("| Stadt | Zahl |\n|---|---:|\n| Berlin | 3 |\n| Köln | 1 |\n\nEnde",
     ["Stadt", "Zahl"], [["Berlin", "3"], ["Köln", "1"]]),
    ("a | b\n--- | :-:\n1 | 2\nText danach", ["a", "b"], [["1", "2"]]),
    ("|A|B|\r\n|-|-|\r\n|`x|y`|c\\|d|\r\n|nur eine|", ["A", "B"],
     [["<code>x|y</code>", "c|d"], ["nur eine", ""]]),
    ("| A |\n|---|\n| eins<br>zwei |", ["A"], [["eins<br>zwei"]]),
])
def test_tables_in_answers_are_tables(text, kopf, zeilen):
    """Fuer Tabellen gab es Farben und Linien, im Chat standen aber die rohen Striche."""
    html = _md(text)
    assert re.findall(r"<th(?: [^>]*)?>(.*?)</th>", html) == kopf
    koerper = html[html.index("<tbody>"):html.index("</tbody>")]
    reihen = [re.findall(r"<td(?: [^>]*)?>(.*?)</td>", z) for z in koerper.split("</tr>")]
    assert reihen[:-1] == zeilen
    assert "|---" not in html and "<p>|" not in html


@pytest.mark.parametrize("text", [
    "Entweder a | b\noder c | d", "| a | b |\n|---|\n| 1 | 2 |", "- a | b\n- c | d",
    "```\n| a | b |\n|---|---|\n```", "| a | b |", "Titel\n---\na | b"])
def test_not_every_line_with_a_bar_is_a_table(text):
    assert "<table" not in _md(text)


def test_table_cells_never_carry_html():
    html = _md("| <img src=x onerror=alert(1)> | b |\n|---|---|\n"
               '| "><script>1</script> | <br onload=x> |')
    assert re.findall(r"<(\w+)", html) == ["table", "thead", "tr", "th", "th", "tbody", "tr",
                                          "td", "td"]


def test_long_words_break_instead_of_pushing_the_chat_aside():
    """Eine lange Adresse schob den ganzen Chat zur Seite."""
    text = _ui()
    assert re.search(r"\n\.bubble\{[^}]*overflow-wrap:anywhere", text)
    # In Tabellen nur, wenn es sein muss -- sonst wird jede Spalte einen Buchstaben breit.
    assert re.search(r"\n\.bubble table\{[^}]*overflow-wrap:break-word", text)


def test_every_text_field_has_the_same_look(seite):
    """Zahl, Uhrzeit und Adresse hatten das nackte Aussehen des Browsers."""
    regel = re.search(r"\n(input\[type=text\][^{]*)\{", _ui()).group(1)
    ohne = {"checkbox", "radio", "range", "file", "hidden", "color", "search"}
    arten = {a.get("type") or "text" for tag, a, _ in seite.alle if tag == "input"} - ohne
    assert arten >= {"text", "password"}
    assert {art for art in arten if f"input[type={art}]" not in regel} == set()


def test_no_field_makes_the_iphone_zoom_in():
    """Unter 16 px vergroessert Safari beim Antippen die ganze Seite."""
    assert re.search(r"\n  input,select\{font-size:max\(16px, [^;}]+\) !important\}", _ui())


def test_the_browser_knows_that_the_design_is_dark():
    """In WebKit war die Auswahl im dunklen Design weiss mit heller, unsichtbarer Schrift."""
    text = _ui()
    hell = text[text.index("\n:root{"):]
    dunkel = text[text.index('\n:root[data-theme="dark"]{'):]
    assert "color-scheme:light;" in hell[:hell.index("}")]
    assert "color-scheme:dark;" in dunkel[:dunkel.index("}")]

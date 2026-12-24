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

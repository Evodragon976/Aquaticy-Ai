"""18.1.2: Fast-Modus an heisst nur noch: der Blitz ist gelb.

Vorher leuchtete der ganze Knopf -- gelber Rand, gelblicher Hintergrund und ein Schein drumherum.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")


def _regel(auswahl: str) -> str:
    start = SEITE.index(auswahl + "{")
    return SEITE[start:SEITE.index("}", start) + 1]


def test_only_the_bolt_is_yellow() -> None:
    an = _regel(".blitz.an")
    assert an == ".blitz.an{color:var(--blitz,#f5b800)}"
    for leuchten in ("box-shadow", "background", "border"):
        assert leuchten not in an, leuchten
    assert ".blitz.an svg{fill:currentColor}" in SEITE, "der Blitz selbst ist ausgefuellt"


def test_nothing_glows_on_hover_either() -> None:
    assert "box-shadow" not in _regel(".blitz")
    hover = SEITE[SEITE.index(".blitz:hover{"):]
    assert "#f5b800" not in hover[:hover.index("}")]


# -- Durchsicht 18.1.2: Folgenreiche Google-Aktionen stehen im Ablauf ------------------------

def _faelle() -> str:
    start = SEITE.index('      case "mail": step(steps, "[Mail]", ev.query); break;')
    return SEITE[start:start + 2000]


def test_google_writes_and_profile_searches_show_up_in_the_page() -> None:
    """Vorher kamen calendar_write, mail_write & Co. in keinem `case` an: Was nach deinem Ja bei
    Google geschah, stand nirgends im Ablauf. Die Profilsuche ebenso."""
    teil = _faelle()
    for ereignis in ("calendar_write", "calendar_written", "mail_write", "mail_written",
                     "profiles", "profiles_done"):
        assert f'case "{ereignis}":' in teil, ereignis
    assert 'sp("Entwurf gespeichert (nicht verschickt): "' in teil


def test_every_tool_event_reaches_the_page() -> None:
    """Jedes Ereignis, das tools.py mit festem Namen meldet, hat in der Seite einen `case`."""
    import re

    quelle = (ROOT / "aquaticy" / "tools.py").read_text(encoding="utf-8")
    gemeldet = set(re.findall(r'self\._emit\(\s*"([a-z_]+)"', quelle))
    behandelt = set(re.findall(r'case "([a-z_]+)":', SEITE))
    # Mit Absicht nicht im Ablauf: "abuse" nimmt der Server fuer den Ai-guard ab (web.py),
    # "fetch_done" -- die Seiten zaehlt schon "fetch".
    intern = {"abuse", "fetch_done"}
    assert not gemeldet - behandelt - intern, sorted(gemeldet - behandelt - intern)


def test_the_terminal_shows_notes_and_google_writes() -> None:
    import io

    from rich.console import Console

    from aquaticy.render import ChatRenderer

    puffer = io.StringIO()
    anzeige = ChatRenderer(Console(file=puffer, width=120), show_images=False)
    anzeige.handle("note", {"text": "Der Advisor hilft."})
    anzeige.handle("calendar_write", {"what": "anlegen", "summary": "Zahnarzt"})
    anzeige.handle("calendar_written", {"summary": "Zahnarzt"})
    anzeige.handle("mail_write", {"subject": "Angebot"})
    anzeige.handle("mail_written", {"subject": "Angebot"})
    text = puffer.getvalue()
    assert "[Hinweis] Der Advisor hilft." in text
    assert "Trage ein: Zahnarzt" in text and "Eingetragen: Zahnarzt" in text
    assert "Entwurf gespeichert (nicht verschickt): Angebot" in text


def test_turning_voice_off_says_so(tmp_path, monkeypatch) -> None:
    """Vorher blieb `aquaticy voice --disable` stumm -- `secure-pro --disable` sagte es."""
    from typer.testing import CliRunner

    from aquaticy import cli, voice

    monkeypatch.setenv("AQUATICY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "get_settings", lambda: type("S", (), {"data_dir": tmp_path})())
    monkeypatch.setattr(voice, "configure", lambda ordner, an: None)
    ergebnis = CliRunner().invoke(cli.app, ["voice", "--disable"])
    assert ergebnis.exit_code == 0 and "Sprachnachrichten sind aus." in ergebnis.output


# -- Durchsicht 18.1.2: Steuerzeichen aus Modell- und Fremdtext nie ins Terminal -------------

BOESE = "a\x1b]0;Fenstertitel\x07b\x1b[2Jc\x9b31md\r\x08e"
# Ohne die Steuerzeichen bleibt nur harmloser, sichtbarer Text uebrig.
SICHTBAR = "a]0;Fenstertitelb[2Jc31mde"


def test_no_escape_sequence_reaches_the_terminal() -> None:
    """Rich filtert nur BEL, BS, VT, FF und CR. Ein ESC aus einer Suchanfrage, einem Termin oder
    der Antwort haette Titel, Links oder den ganzen Bildschirm verstellt."""
    import io

    from rich.console import Console

    from aquaticy.render import ChatRenderer

    puffer = io.StringIO()
    anzeige = ChatRenderer(Console(file=puffer, width=200, color_system=None),
                           show_images=False)
    for ereignis, schluessel in (("search", "query"), ("note", "text"),
                                 ("calendar_write", "summary"), ("mail_written", "subject"),
                                 ("error", "message"), ("answer_chunk", "text")):
        anzeige.handle(ereignis, {schluessel: BOESE})
    anzeige.handle("done", {})
    text = puffer.getvalue()
    assert text.count(SICHTBAR) == 6, text
    for zeichen in ("\x1b", "\x9b", "\x07", "\x08", "\r"):
        assert zeichen not in text, repr(zeichen)


def test_answer_products_and_errors_are_clean_too() -> None:
    import io

    from rich.console import Console

    from aquaticy.models import Product
    from aquaticy.render import ChatRenderer, ohne_steuerzeichen, print_products

    puffer = io.StringIO()
    konsole = Console(file=puffer, width=200, color_system=None)
    ChatRenderer(konsole, show_images=False).print_answer(BOESE)
    print_products(konsole, [Product(name=BOESE, url="https://example.com/p",
                                     price="9", specs={"Farbe": BOESE})], show_images=False)
    text = puffer.getvalue()
    assert "\x1b" not in text and "\x9b" not in text
    assert text.count(SICHTBAR) >= 3, "Antwort, Produktname und Spec"
    assert ohne_steuerzeichen({"a": [BOESE, 3], "b": "Zeile\n\tzwei"}) == {
        "a": [SICHTBAR, 3], "b": "Zeile\n\tzwei"}, "Zeilenumbruch und Tab bleiben"

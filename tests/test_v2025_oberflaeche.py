"""20.2.5: Die Oberflaeche im echten Browser -- Tippen, Umbenennen, Kopieren, Englisch."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.seite import HTML, browser, gesendet, seite, vorn

QUELLE = HTML.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def offen() -> Iterator[Any]:
    with browser() as chromium:
        yield chromium


def test_an_address_keeps_its_brackets(offen: Any) -> None:
    """„…/wiki/Merkur_(Planet)“ ohne Link-Text verlor die Klammer und fuehrte ins Leere."""
    with seite(offen) as pg:
        links = pg.evaluate("""() => {
          const teil = document.createElement("div");
          teil.innerHTML = md("Siehe https://de.wikipedia.org/wiki/Merkur_(Planet), auch "
            + "(https://example.com/a) und **https://example.com/b**.");
          return [...teil.querySelectorAll("a")].map(a => a.getAttribute("href"));
        }""")
    assert links == ["https://de.wikipedia.org/wiki/Merkur_(Planet)", "https://example.com/a",
                     "https://example.com/b"]


def test_code_as_link_text_is_shown(offen: Any) -> None:
    """`[`foo()`](https://…)` zeigte „C0“ statt des Codes."""
    with seite(offen) as pg:
        html = pg.evaluate("md('[`foo()`](https://example.com/doc) und [x](https://a/`b`)')")
    assert '<a href="https://example.com/doc"' in html and "<code>foo()</code></a>" in html
    assert "C0" not in html and "C1" not in html and "\0" not in html


@pytest.mark.parametrize(("text", "html"), [
    ("Also **5 * 3 = 15** Meter", "<p>Also <strong>5 * 3 = 15</strong> Meter</p>"),
    ("**sehr *wichtig* hier**", "<p><strong>sehr <em>wichtig</em> hier</strong></p>"),
    ("***beides*** und **eins** und *zwei*",
     "<p><strong><em>beides</em></strong> und <strong>eins</strong> und <em>zwei</em></p>"),
    ("5 * 3 * 2 und a ** b", "<p>5 * 3 * 2 und a ** b</p>"),
])
def test_a_star_inside_bold_text(offen: Any, text: str, html: str) -> None:
    """„**5 * 3 = 15**“ stand samt Sternen da."""
    with seite(offen) as pg:
        assert pg.evaluate("(t) => md(t)", text) == html


def test_lines_and_underscores(offen: Any) -> None:
    """Modelle trennen Abschnitte gern mit „---“. Die Striche standen roh in der Antwort."""
    with seite(offen) as pg:
        assert pg.evaluate("md('Eins\\n\\n---\\n\\nZwei')") == "<p>Eins</p><hr><p>Zwei</p>"
        assert pg.evaluate("md('- a\\n* * *\\n- b')") == (
            "<ul><li>a</li></ul><hr><ul><li>b</li></ul>")
        assert pg.evaluate("md('Das ist _wichtig_, sagt sie.')") == (
            "<p>Das ist <em>wichtig</em>, sagt sie.</p>")
        # Gegenprobe: Namen, Adressen und Tabellen bleiben, wie sie sind.
        for text in ("MAX_ZEILEN_JE_BLATT und _privat_name", "a -- b", "--"):
            assert pg.evaluate("(t) => md(t)", text) == f"<p>{text}</p>"
        assert "/_foo_/bar" in pg.evaluate("md('https://example.com/_foo_/bar')")
        assert "<table>" in pg.evaluate("md('| a | b |\\n|---|---|\\n| 1 | 2 |')")


BLOCK = """(t) => {
  const teil = document.createElement("div");
  teil.innerHTML = md(t);
  return [...teil.querySelectorAll(".codeblock")].map(b =>
    [b.querySelector(".lang").textContent, b.querySelector("code").textContent]);
}"""


@pytest.mark.parametrize(("text", "bloecke"), [
    ("1. Erst:\n   ```python\n   if True:\n       print(1)\n   ```\n2. Dann",
     [["python", "if True:\n    print(1)"]]),
    ("- ```bash\n  ls\n  ```", [["bash", "ls"]]),
], ids=["Liste", "gleich hinter dem Punkt"])
def test_code_in_a_list_can_be_copied(offen: Any, text: str, bloecke: list[list[str]]) -> None:
    """Der Code behielt die Einrueckung der Liste: Python meldet dann „unexpected indent“."""
    with seite(offen) as pg:
        assert pg.evaluate(BLOCK, text) == bloecke


def test_code_on_one_line_keeps_its_first_word(offen: Any) -> None:
    """„```pip install x```“ wurde ein Block „install x“ in der Sprache „pip“."""
    with seite(offen) as pg:
        text = "Nutze ```pip install x``` oder ``a ` b`` dafür."
        assert pg.evaluate(BLOCK, text) == []
        assert pg.evaluate("(t) => md(t)", text) == (
            "<p>Nutze <code>pip install x</code> oder <code>a ` b</code> dafür.</p>")


@pytest.mark.parametrize(("text", "bloecke"), [
    ("````markdown\n# Titel\n```bash\nnpm i\n```\n````\nEnde",
     [["markdown", "# Titel\n```bash\nnpm i\n```"]]),
    ('```python\ns = "```"\nprint(s)\n```\nEnde', [["python", 's = "```"\nprint(s)']]),
], ids=["README mit vier Strichen", "Striche in einer Zeichenkette"])
def test_code_may_contain_the_sign_for_code(offen: Any, text: str,
                                            bloecke: list[list[str]]) -> None:
    """Der Block endete beim naechsten „```“, egal wo. Der Rest stand als Text daneben."""
    with seite(offen) as pg:
        assert pg.evaluate(BLOCK, text) == bloecke
        assert pg.evaluate("(t) => md(t)", text).endswith("<p>Ende</p>")


@pytest.mark.parametrize(("text", "bloecke"), [
    ('```python title="a.py"\nx = 1\n```', [["python", "x = 1"]]),
    ("~~~\nx = 1\n~~~", [["Code", "x = 1"]]), ("```\n```", [["Code", ""]]),
    ("Hier:\n```js\nlet a = 1;", [["js", "let a = 1;"]]),
    ("Beispiel: ```c++\nint a;```", [["c++", "int a;"]]),
    ("```js\na\n```\nText\n```js\n  b\n```", [["js", "a"], ["js", "  b"]]),
    ("```html\n<b>x</b>\n```", [["html", "<b>x</b>"]]),
])
def test_all_kinds_of_code_blocks(offen: Any, text: str, bloecke: list[list[str]]) -> None:
    with seite(offen) as pg:
        assert pg.evaluate(BLOCK, text) == bloecke


def test_the_file_name_keeps_umlauts(offen: Any) -> None:
    """„Als Datei“ machte aus „Rezept für Kürbissuppe“ „rezept-fu-r-ku-rbissuppe“."""
    with seite(offen) as pg:
        assert pg.evaluate("dateiname('Rezept für Kürbissuppe?')") == "rezept-für-kürbissuppe"


def test_a_reload_does_not_interrupt_renaming(offen: Any) -> None:
    """Die Liste laedt jede Minute neu. Dabei wurde der halb getippte Name gespeichert."""
    with seite(offen, {"/api/chat-edit": {"ok": True, "title": "Neuer Name"}}) as pg:
        pg.click(".recent .more")
        pg.click(".chatmenu [data-do=rename]")
        pg.fill(".recent .rename", "Neuer Na")
        pg.evaluate("loadRecents()")
        pg.wait_for_timeout(300)
        assert gesendet(pg, "/api/chat-edit") == []
        pg.type(".recent .rename", "me")
        pg.press(".recent .rename", "Enter")
        pg.wait_for_selector(".recent .rename", state="detached")
        assert [e["title"] for e in gesendet(pg, "/api/chat-edit")] == ["Neuer Name"]
        assert pg.inner_text(".recent .name") == "Neuer Name"


def test_the_menu_works_after_a_reload(offen: Any) -> None:
    """Menue offen, Liste neu geladen: „Umbenennen“ tat nichts."""
    with seite(offen) as pg:
        pg.click(".recent .more")
        pg.evaluate("loadRecents()")
        pg.wait_for_timeout(300)
        pg.click(".chatmenu [data-do=rename]")
        assert pg.locator(".recent .rename").count() == 1


def test_the_menu_stays_inside_the_window(offen: Any) -> None:
    """Ganz unten in der Liste lag „Loeschen“ ausserhalb des Fensters."""
    with seite(offen) as pg:
        pg.evaluate("""() => {
          const zeile = document.querySelector(".recent");
          zeile.style.cssText = "position:fixed;left:8px;bottom:0;width:200px;height:34px";
          chatMenu(zeile, chats[0]);
        }""")
        rand = pg.evaluate("document.querySelector('.chatmenu').getBoundingClientRect().bottom")
        assert rand <= 800
        assert pg.evaluate("document.querySelector('.chatmenu').getBoundingClientRect().top") >= 0


def test_saving_without_a_connection_says_so(offen: Any) -> None:
    """Riss die Verbindung ab, stand fuer immer „Speichere …“ da."""
    with seite(offen) as pg:
        pg.click("#btn-settings")
        pg.wait_for_selector("#overlay.open")
        pg.tabelle["/api/config"] = "weg"
        pg.evaluate("form.requestSubmit()")
        pg.wait_for_function("$('#savenote').textContent.startsWith('Keine Verbindung')")
        assert pg.evaluate("$('#savenote').className") == "note bad"


def test_try_again_sends_the_files_and_keeps_what_you_type(offen: Any) -> None:
    """„Erneut versuchen“ schickte die Frage ohne Datei und leerte das Eingabefeld."""
    with seite(offen, {"/api/chat": (400, {"error": "Das Modell antwortet nicht."})}) as pg:
        pg.set_input_files("#picker", {"name": "notiz.txt", "mimeType": "text/plain",
                                       "buffer": b"geheim"})
        pg.wait_for_selector("#files .file")
        pg.fill("#input", "Was steht in der Datei?")
        pg.press("#input", "Enter")
        pg.wait_for_selector(".retry")
        pg.fill("#input", "Schon die naechste Frage")
        pg.click(".retry")
        pg.wait_for_selector(".retry")
        anfragen = gesendet(pg, "/api/chat")
        assert [a["message"] for a in anfragen] == ["Was steht in der Datei?"] * 2
        assert [[d["name"] for d in a["attachments"]] for a in anfragen] == [["notiz.txt"]] * 2
        assert pg.input_value("#input") == "Schon die naechste Frage"


def test_a_note_never_goes_to_another_chat(offen: Any) -> None:
    """Ein /btw, das zu spaet kam, ging nach dem Wechsel im falschen Chat raus."""
    with seite(offen, {"/api/chat": None, "/api/btw": (409, {"ok": False})}) as pg:
        pg.fill("#input", "Lange Aufgabe")
        pg.press("#input", "Enter")
        pg.wait_for_function("busy")
        pg.fill("#input", "/btw nur fuer den ersten Chat")
        pg.press("#input", "Enter")
        pg.wait_for_function("btwDanach.length === 1")
        pg.fill("#input", "angefangen")
        pg.evaluate("openChat('c2')")
        pg.wait_for_timeout(500)
        assert [a["message"] for a in gesendet(pg, "/api/chat")] == ["Lange Aufgabe"]
        assert pg.evaluate("chatDrafts.get('c1').text") == \
            "nur fuer den ersten Chat\nangefangen", "nichts geht verloren"


def test_a_draft_stays_in_its_chat_when_the_secure_chat_opens(offen: Any) -> None:
    """Angefangener Text landete im Secure-Pro-Chat und fehlte im alten."""
    with seite(offen, {"/api/features": {"allowed": True, "session_id": "s9"}}) as pg:
        pg.fill("#input", "Privater Entwurf")
        pg.evaluate("openSecureChat()")
        pg.wait_for_function("chatDrafts.has('c1')")
        assert pg.evaluate("chatDrafts.get('c1').text") == "Privater Entwurf"
        assert pg.input_value("#input") == ""


def test_enter_that_confirms_a_character_does_not_send(offen: Any) -> None:
    """Japanisch, Chinesisch, Koreanisch: Enter der Eingabehilfe schickte den halben Satz ab."""
    taste = """(hilfe) => input.dispatchEvent(new KeyboardEvent("keydown",
      { key: "Enter", isComposing: hilfe, bubbles: true, cancelable: true }))"""
    with seite(offen, {"/api/chat": None}) as pg:
        pg.fill("#input", "にほん")
        pg.evaluate(taste, True)
        pg.wait_for_timeout(200)
        assert gesendet(pg, "/api/chat") == [] and pg.input_value("#input") == "にほん"
        pg.evaluate(taste, False)
        pg.wait_for_function("busy")


def test_code_can_be_copied_without_https(offen: Any) -> None:
    """Im Heimnetz (http) ging „Kopieren“ am Code nicht, unter der Antwort schon."""
    with seite(offen) as pg:
        assert pg.evaluate("typeof navigator.clipboard") == "undefined"
        pg.evaluate("""() => { addBot().bubble.innerHTML = md("```js\\nlet a = 1;\\n```");
          document.addEventListener("copy",
            () => { window.kopiert = document.activeElement.value; }); }""")
        pg.click(".code-head .copy")
        pg.wait_for_function("document.querySelector('.code-head .copy').textContent "
                             "=== 'Kopiert'")
        assert pg.evaluate("window.kopiert") == "let a = 1;"


def _addon(kennung: str, **mehr: Any) -> dict[str, Any]:
    return {"id": kennung, "name": kennung.title(), "summary": "", "group": "Dienste",
            "installed": True, "enabled": True, "usable": True, "status": "", "rechte": {},
            "login": {"state": "", "token_set": False}, "login_kind": "keine", **mehr}


def test_typing_survives_while_another_add_on_installs(offen: Any) -> None:
    """Beim Installieren laedt die Liste alle 2 Sekunden neu -- getippte Feeds waren weg."""
    daten = {"ok": True, "pro": True, "addons": [
        _addon("rss", login_kind="feeds", feeds=[], anmelden="Trag Feeds ein"),
        _addon("wetter", installed=False, status="installiert gerade", message="Lädt 10 %")]}
    with seite(offen, {"/api/addons": daten}) as pg:
        pg.evaluate("addonsOeffnen()")
        pg.click(".addon textarea")
        pg.keyboard.type("https://www.beispiel.de/")
        pg.tabelle["/api/addons"] = {**daten, "addons": [
            daten["addons"][0], {**daten["addons"][1], "message": "Lädt 80 %"}]}
        pg.wait_for_function("$('#addon-list').textContent.includes('Lädt 80 %')")
        pg.keyboard.type("feed")
        assert pg.input_value(".addon textarea") == "https://www.beispiel.de/feed"


def test_arrow_keys_change_a_choice_in_the_model_window(offen: Any) -> None:
    """Pfeil nach unten sprang aus dem Auswahlfeld, statt den naechsten Eintrag zu nehmen."""
    modelle = {"picker": {"models": [{"id": "a/b", "label": "B", "kind": "Cloud"}],
                          "field": "AQUATICY_MODEL"},
               "agent_models": [{"id": "a/1", "label": "Eins"}], "agent_model": ""}
    with seite(offen, {"/api/models": modelle}) as pg:
        pg.click("#btn-model")
        pg.wait_for_selector(".pick")
        pg.wait_for_function("$('#picker-agent-model').options.length === 2")
        pg.focus("#picker-agent-model")
        pg.keyboard.press("ArrowDown")
        assert pg.evaluate("$('#picker-agent-model').value") == "a/1"
        pg.wait_for_function("document.activeElement.id === 'picker-agent-model' "
                             "&& !document.activeElement.disabled")


def test_the_chat_list_is_english_on_the_english_page(offen: Any) -> None:
    """Vorgelesene Namen und Hinweise der Chatliste blieben deutsch."""
    hole = """() => [...document.querySelectorAll(".recent *")]
      .flatMap(e => [e.title, e.getAttribute("aria-label")]).filter(Boolean).join(" | ")"""
    with seite(offen, zustand={"lang": "en"}) as pg:
        text = pg.evaluate(hole)
        assert "Open chat: Erster Chat" in text and "Erster Chat  (2 questions)" in text
        for deutsch in ("öffnen", "Fragen", "Mehr", "Modus"):
            assert deutsch not in text
        pg.evaluate("setSprache('de')")
        assert "Chat öffnen: Erster Chat" in pg.evaluate(hole)


def test_a_linked_key_is_english_line_by_line(offen: Any) -> None:
    """Fuenf Zeilen in einem Text: Nur „Linked“ war Englisch, der Rest blieb deutsch."""
    konto = {"linked": True, "tier": "", "models": ["mistral-small"], "checked": "",
             "tokens": {"remaining": 499800, "limit": 500000, "per": "Minute"},
             "warning": "Kein Guthaben mehr auf dem Mistral-Konto."}
    daten = {"ok": True, "addons": [_addon("mistral", login_kind="apikey", konto=konto)]}
    with seite(offen, {"/api/addons": daten}, zustand={"lang": "en"}) as pg:
        pg.evaluate("addonsOeffnen()")
        pg.wait_for_selector(".addon-konto .info")
        pg.wait_for_function("$('.addon-konto .info').textContent.startsWith('Linked')")
        assert pg.inner_text(".addon-konto .info").split("\n") == [
            "Linked", "Tokens free: 499,800 of 500,000 per minute", "Models: mistral-small",
            "No credit left on the Mistral account."]


def test_the_microphone_stays_off_after_cancelling(offen: Any) -> None:
    """Waehrend der Browser noch nachsah, wurde das Abbrechen vergessen: Er hoerte dann doch zu."""
    vorher = """window.gestartet = 0; window.nachsehen = null;
      window.SpeechRecognition = class { constructor(){ this.processLocally = false; }
        static available(){ return new Promise(f => { window.nachsehen = f; }); }
        start(){ window.gestartet++; } stop(){} abort(){} };"""
    with seite(offen, zustand={"voice_ok": True}, vorher=vorher,
               adresse="http://localhost/") as pg:
        diktat = '#mic-menu [data-tun="diktat"]'  # 21.1.2: Zuerst oeffnet sich das kleine Fenster
        pg.click("#mic")
        pg.click(diktat)
        pg.wait_for_function("!!window.nachsehen")
        pg.click("#mic")
        pg.evaluate("window.nachsehen('available')")
        pg.wait_for_timeout(200)
        assert pg.evaluate("window.gestartet") == 0 and pg.evaluate("hoeren") is None
        pg.evaluate("window.nachsehen = null")
        pg.click("#mic")
        pg.click(diktat)
        pg.wait_for_function("!!window.nachsehen")
        pg.evaluate("window.nachsehen('available')")
        pg.wait_for_function("window.gestartet === 1")


def test_short_messages_are_announced(offen: Any) -> None:
    """Ein Vorleser sagt nur an, was in einem schon vorhandenen Statusbereich steht."""
    with seite(offen) as pg:
        assert pg.get_attribute("#toast", "role") == "status"
        assert pg.get_attribute("#overlay .sheet", "role") == "dialog"
        name = pg.get_attribute("#overlay .sheet", "aria-labelledby")
        assert pg.evaluate("(id) => document.getElementById(id).tagName", name) == "H2"


def test_errors_are_visible_on_the_sign_in_page(offen: Any) -> None:
    """Fehlerfenster und „Keine Verbindung“ lagen hinter der Anmeldeseite.

    Das Fenster war nicht zu sehen, hielt aber die Tab-Taste fest: Ohne Maus kam man nicht mehr
    zum Passwort zurueck.
    """
    fremd = {"consent": True, "authenticated": False}
    with seite(offen, {"/api/auth/status": fremd, "/api/auth/challenge": (404, {})},
               tuer="#login-card:not([hidden])") as pg:
        pg.evaluate("zeigeFehler()")
        pg.wait_for_selector("#errorbox.open")
        assert vorn(pg, "#error-ok")
    with seite(offen, {"/api/auth/status": {**fremd, "consent": False}, "/api/consent": "weg"},
               tuer="#consent-card:not([hidden])") as pg:
        pg.evaluate("$('#consent-yes').click()")
        pg.wait_for_selector("#offline-hinweis:not([hidden])")
        assert vorn(pg, "#offline-hinweis")


def test_a_closed_sidebar_is_out_of_reach(offen: Any) -> None:
    """Am Rechner lief die Tab-Taste bei zugeklappter Leiste durch 16 unsichtbare Knoepfe."""
    with seite(offen) as pg:
        pg.click("#btn-side")
        pg.wait_for_function("getComputedStyle(document.querySelector('aside')).visibility "
                             "=== 'hidden'")
        pg.focus(".skip-link")
        for _ in range(8):
            pg.keyboard.press("Tab")
            assert not pg.evaluate("!!document.activeElement.closest('aside')")
        pg.click("#btn-side")
        assert pg.evaluate("getComputedStyle(document.querySelector('aside')).visibility") == \
            "visible"


# -- Nur in Aquaticy: Secure Pro, Auslastung, Bildschirm der virtual machine --------------------


@pytest.mark.skipif('id="secure-devices"' not in QUELLE, reason="Secure Pro gibt es nur dort")
def test_a_device_can_be_named_in_peace(offen: Any) -> None:
    """Die Geraeteliste laedt alle 5 Sekunden neu -- das Feld war dann samt Text weg."""
    stand = {"allowed": True, "secure": True, "router": "192.168.1.1", "checked": 1,
             "subnet": "192.168.1.0/24", "devices": [
                 {"address": "192.168.1.5", "mac": "aa:bb", "active": True, "ports": []}]}
    with seite(offen, {"/api/features": stand}) as pg:
        pg.evaluate("(stand) => { openOverlay(secureBox); secureRender(stand); }", stand)
        pg.click("#secure-devices button")
        pg.fill("#secure-devices input", "Drucker im Bu")
        pg.evaluate("(stand) => secureRender(stand)", stand)
        pg.type("#secure-devices input", "ero")
        pg.press("#secure-devices input", "Enter")
        pg.wait_for_function("!document.querySelector('#secure-devices input:not([hidden])')")
        assert gesendet(pg, "/api/features")[-1]["name"] == "Drucker im Buero"


@pytest.mark.skipif('id="showload"' not in QUELLE, reason="Auslastung gibt es nur dort")
def test_the_load_switch_keeps_its_state(offen: Any) -> None:
    """Einschalten, Fenster zu, Fenster auf: Der Schalter stand wieder auf Aus."""
    system = {"gauges": [], "system": "Linux", "python": "3.12"}
    with seite(offen, {"/api/system": system}) as pg:
        for an in (True, False):
            pg.click("#btn-settings")
            pg.wait_for_selector("#overlay.open")
            pg.wait_for_function("$('#account-username').textContent === 'Anna'")
            pg.evaluate("""(an) => { const s = $("#showload"); s.checked = an;
              s.dispatchEvent(new Event("change")); closeSettings(); }""", an)
            pg.wait_for_selector("#overlay.open", state="detached")
            pg.click("#btn-settings")
            pg.wait_for_selector("#overlay.open")
            assert pg.evaluate("$('#showload').checked") is an
            pg.evaluate("closeSettings()")
            pg.wait_for_selector("#overlay.open", state="detached")


@pytest.mark.skipif('id="screen-img"' not in QUELLE, reason="virtual machine gibt es nur dort")
def test_the_screen_waits_for_the_last_picture(offen: Any) -> None:
    """Dauerte ein Bild laenger als 1,5 Sekunden, brach das naechste es ab: nie ein Bild."""
    with seite(offen, {"/api/werkstatt/bildschirm": None}) as pg:
        pg.evaluate("bildschirmOeffnen(null)")
        pg.wait_for_timeout(3400)
        assert len(gesendet(pg, "/api/werkstatt/bildschirm")) == 1


@pytest.mark.skipif('id="qrbox"' not in QUELLE, reason="Messenger gibt es nur dort")
def test_the_qr_code_is_in_front_of_the_add_ons(offen: Any) -> None:
    """„Verbinden“ (WhatsApp, Signal) oeffnete das QR-Fenster unsichtbar hinter den Add-ons."""
    karte = _addon("whatsapp", native={"available": True, "linked": False, "state": ""})
    with seite(offen, {"/api/addons": {"ok": True, "addons": [karte]},
                       "/api/messenger/native": {"ok": True, "state": "start"}}) as pg:
        pg.evaluate("addonsOeffnen()")
        pg.click(".addon-native .btn")
        pg.wait_for_selector("#qrbox.open")
        pg.wait_for_timeout(400)
        assert vorn(pg, "#qr-title") and vorn(pg, "#qr-close")

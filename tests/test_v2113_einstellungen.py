"""21.1.2: Mehrere Modelle laden und loeschen, Stimme und Zuhoeren waehlen -- im echten Browser."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from aquaticy import unsloth_modelle as um
from tests.seite import browser, gesendet, seite, vorn
from tests.test_v2113_gespraech import LOKAL, _spricht
from tests.test_v2113_oberflaeche import STIMMEN
from tests.unsloth_stand import BILD, stand

ANDERES = "unsloth/Qwen-Image-2512-GGUF"
FILM = "unsloth/LTX-2.5-GGUF"
WAN = "QuantStack/Wan2.2-T2V-A14B-GGUF"


@pytest.fixture(scope="module")
def offen() -> Iterator[Any]:
    with browser() as chromium:
        yield chromium


def _auf(pg: Any, liste: str = "medien") -> None:
    pg.evaluate("spracheOeffnen()")
    pg.wait_for_selector("#modelbox.open")
    pg.wait_for_function("document.activeElement.id === 'sprache-stimme'")
    pg.evaluate(f"document.querySelector('#{liste}-mehr').open = true")


def _zeile(modell: str) -> str:
    return f'.modell-liste li:has([data-modell="{modell}"])'


def _tun(pg: Any) -> list[Any]:
    return [d for d in gesendet(pg, "/api/unsloth") if d]


@pytest.mark.parametrize("breite", [1280, 390])
def test_every_model_is_in_the_list(offen: Any, breite: int) -> None:
    with seite(offen, {"/api/unsloth": stand()}, breite=breite) as pg:
        _auf(pg)
        gezeigt = pg.eval_on_selector_all(".modell-liste [data-modell]",
                                          "k => k.map(b => b.dataset.modell)")
        assert set(gezeigt) == set(um.MEDIEN) | set(um.SPRACHE), "keines fehlt"
        assert pg.eval_on_selector_all(".modell-liste .gruppe", "g => g.map(x => x.textContent)"
                                       ) == ["Für Bilder", "Zum Bearbeiten von Bildern",
                                             "Für Videos", "Zum Vorlesen", "Zum Zuhören"]
        zeile = " ".join(pg.inner_text(_zeile(BILD)).split())
        assert zeile == ("Z-Image-Turbo Alibaba · 12,2 GB · schnell · empfohlen auf deinem "
                         "Rechner · ausgewählt Löschen")
        assert "nur privat, nicht für Geld" in pg.inner_text(_zeile("unsloth/FLUX.2-dev-GGUF"))
        assert pg.inner_text(_zeile(WAN) + " button") == "Laden", "das Videomodell von Alibaba"
        assert pg.evaluate("$('#modelbox .sheet').scrollWidth <= $('#modelbox .sheet').clientWidth")


def test_loading_more_than_one(offen: Any) -> None:
    """Eine zweite Auswahl brach den ersten Download frueher ab."""
    antworten = [stand(laden={"laeuft": True, "art": "bild", "modell": ANDERES, "phase": "laden",
                              "geladen": 4_200_000_000, "gesamt": 18_200_000_000}),
                 stand(laden={"laeuft": True, "art": "bild", "modell": ANDERES, "phase": "laden",
                              "geladen": 4_300_000_000, "gesamt": 18_200_000_000,
                              "schlange": [FILM]}), stand()]
    jetzt = {"stand": stand()}

    def unsloth(anfrage: Any) -> Any:
        if anfrage.method == "POST":
            jetzt["stand"] = antworten.pop(0)
        return jetzt["stand"]

    with seite(offen, {"/api/unsloth": unsloth}) as pg:
        _auf(pg)
        pg.click(_zeile(ANDERES) + " button")
        pg.wait_for_function("document.body.innerText.includes('lädt 4,2 von 18,2 GB')")
        assert pg.inner_text(_zeile(ANDERES) + " button") == "Abbrechen"
        assert "Qwen-Image-2512: lädt" in pg.inner_text("#medien-stand")
        pg.click(_zeile(FILM) + " button")
        pg.wait_for_function("document.body.innerText.includes('wartet, bis das vorige')")
        # Der Fokus bleibt beim selben Modell, obwohl sich die Liste aendert.
        assert pg.evaluate("document.activeElement.dataset.modell") == FILM
        pg.click(_zeile(FILM) + " button")
        pg.wait_for_function("!document.body.innerText.includes('wartet, bis')")
        assert _tun(pg) == [{"action": "laden", "art": "bild", "modell": ANDERES},
                            {"action": "laden", "art": "video", "modell": FILM},
                            {"action": "abbrechen", "modell": FILM}]


def test_deleting_asks_first(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": stand(da=(BILD, "supertonic-3"))}) as pg:
        _auf(pg)
        for knopf, geschickt in (("#guard-cancel", []), (
                "#guard-ok", [{"action": "loeschen", "art": "bild", "modell": BILD}])):
            pg.click(_zeile(BILD) + " button")
            pg.wait_for_selector("#guardbox.open")
            assert "Z-Image-Turbo löschen?" in pg.inner_text("#guardbox")
            assert "Du kannst es später wieder laden." in pg.inner_text("#guardbox")
            pg.click(knopf)
            pg.wait_for_selector("#guardbox.open", state="detached")
            pg.wait_for_timeout(150)
            assert _tun(pg) == geschickt


def test_a_failed_model_says_why_and_can_be_tried_again(offen: Any) -> None:
    kaputt = {"laeuft": False, "gescheitert": {FILM: "Zu wenig Platz auf der Festplatte."},
              "gescheitert_en": {FILM: "Not enough disk space."}}
    with seite(offen, {"/api/unsloth": stand(laden=kaputt)}) as pg:
        _auf(pg)
        assert pg.inner_text(_zeile(FILM) + " .bad") == "Zu wenig Platz auf der Festplatte."
        assert pg.inner_text(_zeile(FILM) + " button") == "Noch einmal"
    with seite(offen, {"/api/unsloth": stand(laden=kaputt)}, zustand={"lang": "en"}) as pg:
        _auf(pg)
        assert pg.inner_text(_zeile(FILM) + " .bad") == "Not enough disk space."
        assert pg.inner_text(_zeile(FILM) + " button") == "Try again"
        assert "12.2 GB · fast · recommended" in pg.inner_text(_zeile(BILD))


def test_videos_need_a_graphics_card(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": stand(karte=False)}) as pg:
        _auf(pg)
        assert pg.locator(_zeile(FILM) + " button").is_disabled()
        assert "braucht eine Grafikkarte" in pg.inner_text(_zeile(FILM))
        assert pg.locator(_zeile(ANDERES) + " button").is_enabled()
        _auf(pg, "sprache")
        assert "empfohlen" in pg.inner_text(_zeile("supertonic-3"))
        assert "empfohlen" not in pg.inner_text(_zeile("qwen3-tts-1.7b"))


# -- Stimme und Zuhoeren --------------------------------------------------------------------------

def test_choosing_a_voice_and_who_speaks(offen: Any) -> None:
    jetzt = {"stand": stand(da=("supertonic-3", "parakeet-v3"))}

    def unsloth(anfrage: Any) -> Any:
        was = anfrage.post_data_json if anfrage.method == "POST" else {}
        if was.get("action") == "waehlen":
            jetzt["stand"] = stand(stimme=was["modell"], da=("supertonic-3", "parakeet-v3"))
        if was.get("action") == "sprecher":
            modelle = jetzt["stand"]["sprache"]["modelle"]["stimme"]
            next(m for m in modelle if m["id"] == was["modell"])["sprecher"] = was["stimme"]
        return jetzt["stand"]

    with seite(offen, {"/api/unsloth": unsloth}, vorher=STIMMEN) as pg:
        gebeten = _spricht(pg)
        _auf(pg, "sprache")
        assert pg.input_value("#sprache-stimme") == "", "ohne Wahl spricht der Browser"
        assert pg.locator("#sprache-wer").is_hidden()
        pg.click("#sprache-probe")
        pg.wait_for_function("window.gesagt.length === 1")
        assert pg.evaluate("gesagt[0]")[0] == "Anna" and gebeten == []
        pg.select_option("#sprache-stimme", "supertonic-3")
        pg.wait_for_selector("#sprache-wer", state="visible")
        assert "auch ohne Grafikkarte" in pg.inner_text("#sprache-stimme-why")
        assert pg.eval_on_selector_all("#sprache-sprecher option",
                                       "o => o.map(x => x.textContent)")[:2] == ["Frau 1", "Frau 2"]
        pg.select_option("#sprache-sprecher", "M2")
        for _ in range(200):  # erst merkt es sich die Stimme, dann ist sie zu hoeren
            if gebeten:
                break
            pg.wait_for_timeout(50)
        pg.wait_for_function("!vorleser && $('#sprache-probe').textContent === 'Probehören'")
        assert _tun(pg) == [{"action": "waehlen", "art": "stimme", "modell": "supertonic-3"},
                            {"action": "sprecher", "modell": "supertonic-3", "stimme": "M2"}]
        assert (gebeten[-1]["modell"], gebeten[-1]["stimme"]) == ("supertonic-3", "M2")
        assert "Aquaticy" in gebeten[-1]["text"]


def test_a_sample_never_uses_another_voice(offen: Any) -> None:
    """Sonst glaubte man, das Modell klinge wie der Browser."""
    with seite(offen, {"/api/unsloth": stand(**LOKAL)}, vorher=STIMMEN) as pg:
        _spricht(pg, {"ok": False, "code": "belegt", "error": "Gerade entsteht ein Bild.",
                      "error_en": "x"})
        _auf(pg, "sprache")
        pg.click("#sprache-probe")
        pg.wait_for_function("$('#sprache-stand').textContent.includes('Gerade entsteht ein Bild')")
        assert pg.evaluate("gesagt") == []
        assert pg.inner_text("#sprache-probe") == "Probehören"


def test_a_slow_voice_is_named(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": stand(stimme="qwen3-tts-1.7b", da=("qwen3-tts-1.7b",),
                                             karte=False)}) as pg:
        _auf(pg, "sprache")
        assert "langsamer, als sie spricht" in pg.inner_text("#sprache-stand")
        assert "Sohee (Frau)" in pg.inner_text("#sprache-sprecher")


@pytest.mark.parametrize("lang", ["de", "en"])
def test_loading_a_voice_is_shown_in_its_own_section(offen: Any, lang: str) -> None:
    laeuft = {"laeuft": True, "art": "stimme", "modell": "qwen3-tts-1.7b", "phase": "laden",
              "geladen": 1_400_000_000, "gesamt": 2_800_000_000}
    with seite(offen, {"/api/unsloth": stand(stimme="qwen3-tts-1.7b", laden=laeuft)},
               zustand={"lang": lang}) as pg:
        _auf(pg, "sprache")
        text = "lädt 1,4 von 2,8 GB" if lang == "de" else "downloads 1.4 of 2.8 GB"
        assert pg.inner_text("#sprache-stand") == f"Qwen3-TTS 1.7B: {text}"
        assert "Qwen3" not in pg.inner_text("#medien-stand")
        assert pg.locator("#medien-stopp").is_hidden() and vorn(pg, "#sprache-stopp")
        assert pg.evaluate("$('#sprache-lauf span').style.width") == "50%"
        assert pg.locator("#sprache-probe").is_disabled()


def test_without_unsloth_it_says_what_to_do(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": stand(eingerichtet=False)}) as pg:
        pg.evaluate("spracheOeffnen()")
        pg.wait_for_selector("#sec-sprache", state="visible")
        pg.wait_for_function("$('#sprache-stand').textContent.includes('Richte es oben')")
        assert pg.locator("#sprache-stimme").is_disabled()
        assert pg.locator("#sprache-mehr").is_hidden() and pg.locator("#medien-mehr").is_hidden()
        assert pg.locator("#sprache-probe").is_enabled(), "die Stimme des Browsers geht trotzdem"


def test_other_accounts_do_not_see_it(offen: Any) -> None:
    with seite(offen, {"/api/unsloth": {"ok": True, "erlaubt": False}}) as pg:
        pg.evaluate("spracheOeffnen()")
        pg.wait_for_selector("#modelbox.open")
        pg.wait_for_timeout(200)
        assert pg.locator("#sec-sprache").is_hidden() and pg.locator("#sec-medien").is_hidden()

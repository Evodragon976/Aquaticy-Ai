"""20.2.4: Messenger -- lange und kaputte Antworten halten den Server nicht mehr an."""

from __future__ import annotations

import pytest

from aquaticy import bridge, standard
from aquaticy.config import Settings
from tests.test_v2024_lange_texte import zeitgrenze


@pytest.mark.parametrize("stueck", ["\n", " \n", " ", "[x", "| ", "- "], ids=range(6))
def test_endless_whitespace_in_an_answer_is_fast(stueck: str) -> None:
    """Ein Modell kann sich in Leerzeilen verfangen -- 4.000 davon rechneten Minuten."""
    text = "Anfang" + stueck * 20_000 + "Ende"
    with zeitgrenze():
        assert bridge.to_chat_text(text).startswith(bridge.SIGNATURE + " Anfang")


def test_messenger_text_looks_the_same() -> None:
    text = bridge.to_chat_text(
        "# Titel\n\n\n\n**Fett** und [Link](https://a.de/x)\n\n- eins\n- zwei\n\n"
        "| A | B |\n|---|---|\n| 1 | 2 |\n\n```\nx  =  1\n```", wide=True)
    assert text == (f"{bridge.SIGNATURE} Titel\n\nFett und Link (https://a.de/x)\n• eins\n"
                    "• zwei\n\nA – B\n1 – 2\n\nx  =  1")


def test_a_table_keeps_its_rows_apart() -> None:
    """Vorher klebte die erste Zeile am Kopf: "Laden – PreisRewe – 2 €"."""
    text = bridge.to_chat_text("Preise:\n\n| Laden | Preis |\n|---|---|\n| Rewe | 2 € |\n"
                               "| Aldi | 1 € |\n\nEnde", wide=True)
    assert text.splitlines() == ["[Aquaticy] Preise:", "", "Laden – Preis", "Rewe – 2 €",
                                 "Aldi – 1 €", "", "Ende"]
    assert bridge.to_chat_text("A | B\n--- | ---\n1 | 2").splitlines() == [
        "[Aquaticy] A | B", "1 | 2"]


@pytest.mark.parametrize("linie", ["---", "- - -", "***", "___"])
def test_a_ruler_becomes_a_blank_line(linie: str) -> None:
    assert bridge.to_chat_text(f"a\n{linie}\nb") == "[Aquaticy] a\n\nb"


@pytest.mark.parametrize(("wer", "kennt_den_ort"), [
    (bridge.Decision(True), False), (bridge.Decision(True, group=True), False),
    (bridge.Decision(True, trusted=True), True),
    (bridge.Decision(True, trusted=True, selbst=True), True),
], ids=["fremd", "gruppe", "freigegeben", "selbst"])
def test_strangers_never_learn_where_the_owner_lives(
        wer: bridge.Decision, kennt_den_ort: bool, settings: Settings,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Auf "Wie wird das Wetter?" nannte Aquaticy jeder fremden Person den Ort des Besitzers."""
    gefragt: list[str] = []
    monkeypatch.setattr(standard, "holen_json", lambda url, *_, **__: gefragt.append(url) or {})
    settings.model, settings.location, settings.memory_enabled = (
        "aquaticy/standard", "Erkelenz", False)
    config = bridge.normalize_config({"an": True, "wer": "gruppen", "dienste": {"web": "an"}})
    antwort = bridge.AgentAnswerer(lambda: settings)("Wie wird das Wetter?", wer, config, "chat",
                                                     "whatsapp")
    assert ("Erkelenz" in antwort + "".join(gefragt)) is kennt_den_ort
    assert settings.location == "Erkelenz", "die Einstellung der App bleibt"

"""Aquaticy News 1.3.2: Standard kann alles, was Max kann -- Max liest mehr.

Alles ohne Netz: Suche, Seiten, Meldungen und Wikipedia sind nachgestellt.
"""

from __future__ import annotations

from typing import Any

import pytest

from aquaticy import max_antwort, nachrichten, schreiber, standard
from tests.test_kontext_120 import ARTIKEL, JETZT, Gespraech
from tests.test_woche_122 import _woche


@pytest.fixture(autouse=True)
def _kein_netz(monkeypatch: pytest.MonkeyPatch) -> None:
    nachrichten._SPEICHER.clear()
    monkeypatch.setattr(standard, "holen_json", lambda url: None)


def _treffer(n: int = 5) -> list[dict[str, str]]:
    return [{"title": f"Quelle {i}", "url": f"https://q{i}.example.org/a",
             "snippet": f"Solarstrom wird aus Sonnenlicht gewonnen, Quelle {i} erklärt Solarzellen "
                        "und Photovoltaik ausführlich."} for i in range(1, n + 1)]


def _seite(url: str) -> tuple[str, str]:
    return "Titel", ("Solarstrom entsteht, wenn Photovoltaik-Zellen Sonnenlicht in elektrischen "
                     "Strom umwandeln, und das geschieht ohne bewegte Teile. Die Anlagen auf "
                     "Dächern liefern in Deutschland im Sommer die meiste Energie am Tag.")


# -- Alles, was Max kann, kann Standard auch -----------------------------------------------------

def test_standard_edits_text_like_max() -> None:
    for modell in ("Standard", "Max"):
        antwort = max_antwort.antwort("Sortiere alphabetisch: Banane, Apfel, Kirsche", [],
                                      name=modell, jetzt=JETZT)
        assert "Apfel" in antwort and antwort.index("Apfel") < antwort.index("Kirsche"), modell


def test_standard_researches_the_web_and_shows_sources() -> None:
    for modell in ("Standard", "Max"):
        antwort = max_antwort.antwort("Recherchiere Solarstrom", [], name=modell, jetzt=JETZT,
                                      suche=lambda q: _treffer(), seite=_seite)
        assert "Solarstrom" in antwort and "https://q1.example.org" in antwort, modell
        gelesen = "2 von 2" if modell == "Standard" else "3 von 3"
        assert f"{gelesen} Seiten gelesen" in antwort, (modell, antwort[:120])


def test_standard_answers_open_questions_from_the_web_when_wikipedia_has_nothing() -> None:
    antwort = max_antwort.antwort("Wie funktioniert Solarstrom?", [], name="Standard",
                                  jetzt=JETZT, suche=lambda q: _treffer(), seite=_seite)
    assert antwort.startswith("**Kurz gesagt:**") and "**Das sagen die Quellen:**" in antwort


def test_standard_reads_a_page_and_fills_templates_and_compares() -> None:
    antwort = max_antwort.antwort("Fasse https://www.faz.net/x/3.html zusammen", [],
                                  name="Standard", jetzt=JETZT, seite=lambda u: ("T", ARTIKEL))
    assert "Haushalt" in antwort
    vorlage = max_antwort.antwort("Schreib mir eine Kündigung", [], name="Standard", jetzt=JETZT)
    assert "Kündigung" in vorlage and "Sehr geehrte" in vorlage
    pro = max_antwort.antwort("Pro und Contra von Homeoffice", [], name="Standard", jetzt=JETZT,
                              suche=lambda q: _treffer(), seite=_seite)
    assert "omeoffice" in pro and "https://q1.example.org" in pro


def test_standard_checks_a_claim_and_follows_up_like_max() -> None:
    treffer = [{"title": "NASA", "url": "https://moon.nasa.gov/x",
                "snippet": "Der Mond ist im Mittel 384 400 Kilometer von der Erde entfernt."}]
    chat = Gespraech(max_antwort, name="Standard", suche=lambda q: treffer,
                     seite=lambda u: ("", ""))
    chat.sag("Wie weit ist der Mond entfernt?")
    assert "**Die Zahl 384.400 steht auch dort.**" in chat.sag("Stimmt das?")
    beteiligt = [{"title": "tagesschau", "url": "https://www.tagesschau.de/x",
                  "snippet": "An den Angriffen auf Kiew waren russische Raketen beteiligt."},
                 {"title": "Anderes", "url": "https://a.example.org/b",
                  "snippet": "Beteiligt sind Russland, die Ukraine und westliche Staaten."}]
    chat2 = Gespraech(max_antwort, name="Standard", suche=lambda q: beteiligt,
                      seite=lambda u: ("", ""))
    chat2.sag("Was gibt es Neues?")
    chat2.sag("Mehr zu Nummer 1")
    assert chat2.sag("Wer ist daran beteiligt?").startswith("Dazu habe ich im Netz zu „")


def test_the_week_has_the_deepening_for_both_models() -> None:
    for modell in ("Standard", "Max"):
        antwort = max_antwort.antwort("Nachrichten der Woche", [], name=modell, jetzt=JETZT,
                                      meldungen=lambda s: _woche([0.1, 0.5, 1, 2, 3, 6]),
                                      seite=lambda u: ("T", f"{u} Satz hier lang genug für den "
                                                            "Test und eine Aussage dazu."))
        assert "in je einem Satz" in antwort, modell


# -- Max liest mehr -----------------------------------------------------------------------------

def test_max_reads_more_pages_than_standard() -> None:
    gelesen: dict[str, list[str]] = {"Standard": [], "Max": []}
    for modell in ("Standard", "Max"):
        max_antwort.antwort("Recherchiere Solarstrom", [], name=modell, jetzt=JETZT,
                            suche=lambda q: _treffer(6),
                            seite=lambda u, m=modell: gelesen[m].append(u) or _seite(u))
    assert len(gelesen["Standard"]) == 2 and len(gelesen["Max"]) == 3


def test_max_reads_more_articles_in_the_week_than_standard() -> None:
    gelesen: dict[str, list[str]] = {"Standard": [], "Max": []}
    for modell in ("Standard", "Max"):
        max_antwort.antwort(
            "Nachrichten der Woche", [], name=modell, jetzt=JETZT,
            meldungen=lambda s: _woche([0.1, 0.5, 1, 2, 3, 6]),
            seite=lambda u, m=modell: gelesen[m].append(u) or ("T", f"{u}: Der Bundestag hat den "
                                                                    "Haushalt für das kommende "
                                                                    "Jahr beschlossen heute."))
    assert 1 <= len(gelesen["Standard"]) <= 2 and len(gelesen["Max"]) <= 3
    assert len(gelesen["Max"]) >= len(gelesen["Standard"])


def test_the_limits_are_stated_and_standard_is_never_above_max() -> None:
    assert all(s <= m for s, m in zip(max_antwort.GRENZEN["Standard"],
                                      max_antwort.GRENZEN["Max"], strict=True))
    assert max_antwort.GRENZEN["Standard"] != max_antwort.GRENZEN["Max"]


# -- Namen, Hinweise, Profil -------------------------------------------------------------------

def test_what_can_you_do_names_the_asking_model() -> None:
    assert "**Das kann Aquaticy Standard**" in max_antwort.antwort(
        "Was kannst du?", [], name="Standard", jetzt=JETZT)
    assert "**Das kann Aquaticy Max**" in max_antwort.antwort(
        "Was kannst du?", [], name="Max", jetzt=JETZT)
    assert "**What Aquaticy Standard can do**" in max_antwort.antwort(
        "What can you do?", [], name="Standard", jetzt=JETZT)
    assert "Aquaticy Max" not in max_antwort.antwort("Was kannst du?", [], name="Standard",
                                                      jetzt=JETZT)


def test_standard_keeps_its_own_hint_and_never_claims_to_be_max() -> None:
    antwort = max_antwort.antwort("Erkläre den Zugvogelflug xyzqq", [], name="Standard",
                                  jetzt=JETZT, suche=lambda q: [], holen=lambda u: None)
    assert antwort.endswith(standard.KEY_HINT) and "Aquaticy Max" not in antwort
    max_text = max_antwort.antwort("Erkläre den Zugvogelflug xyzqq", [], name="Max", jetzt=JETZT,
                                   suche=lambda q: [], holen=lambda u: None)
    assert "Aquaticy Max" in max_text and not max_text.endswith(standard.KEY_HINT)


def test_the_profile_does_not_leak_between_calls_or_names() -> None:
    max_antwort.antwort("Hallo?", [], name="Standard", jetzt=JETZT)
    assert max_antwort._name() == "Max"
    assert "Aquaticy Max" in max_antwort.antwort("Was kannst du?", [], jetzt=JETZT)
    # ein unbekannter Name wird Max, nie ein Fehler
    assert "Aquaticy Max" in max_antwort.antwort("Was kannst du?", [], name="Unbekannt",
                                                  jetzt=JETZT)


def test_standard_and_max_say_the_same_about_what_they_share() -> None:
    standard_text = max_antwort.antwort("Was ist der Unterschied zwischen Standard und Max?",
                                        [], name="Standard", jetzt=JETZT)
    assert standard_text == max_antwort.antwort(
        "Was ist der Unterschied zwischen Standard und Max?", [], name="Max", jetzt=JETZT)
    assert "dasselbe" in standard_text and "Max** liest mehr" in standard_text


# -- Der Agent: Standard geht durch dieselbe Engine, mit denselben Schranken ----------------------

def _agent(tmp_path: Any, modell: str) -> Any:
    from aquaticy.agent import Agent
    from aquaticy.cache import Cache
    from aquaticy.config import Settings

    settings = Settings(model=modell, data_dir=tmp_path / modell.split("/")[1],
                        memory_enabled=False, enable_playwright=False, subagents_auto=False,
                        request_delay_seconds=0.0)
    return Agent(settings, cache=Cache(settings.db_path))


def test_the_agent_gives_standard_the_web_and_never_calls_a_language_model(
        tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy.config import STANDARD_MODEL_ID

    monkeypatch.setattr("litellm.completion", lambda **kw: (_ for _ in ()).throw(
        AssertionError("LiteLLM darf nicht gerufen werden")))
    anfragen: list[str] = []
    monkeypatch.setattr(max_antwort, "_suche_standard",
                        lambda sprache: (lambda q: anfragen.append(q) or _treffer()))
    monkeypatch.setattr(schreiber, "_html_holen", lambda url, weiterleiten: "")
    agent = _agent(tmp_path, STANDARD_MODEL_ID)
    antwort = agent.ask("Recherchiere Solarstrom", stream=False).answer
    assert anfragen and "Solarstrom" in antwort and "https://q1.example.org" in antwort
    assert "von 2 Seiten gelesen" in antwort  # Standard liest bis zu zwei Seiten
    assert "**Das kann Aquaticy Standard**" in agent.ask("Was kannst du?", stream=False).answer


def test_the_agent_gate_stops_the_web_for_standard_too(tmp_path: Any,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy.config import STANDARD_MODEL_ID

    anfragen: list[str] = []
    monkeypatch.setattr(max_antwort, "_suche_standard",
                        lambda sprache: (lambda q: anfragen.append(q) or _treffer()))
    agent = _agent(tmp_path, STANDARD_MODEL_ID)
    monkeypatch.setattr(agent.toolbox, "gate", lambda name, args: "gesperrt", raising=False)
    antwort = agent.ask("Recherchiere Solarstrom", stream=False).answer
    assert not anfragen and "darf ich in diesem Chat nicht" in antwort


def test_the_agent_names_max_and_standard_correctly(tmp_path: Any) -> None:
    from aquaticy.config import MAX_MODEL_ID, STANDARD_MODEL_ID

    assert "Aquaticy Max" in _agent(tmp_path, MAX_MODEL_ID).ask(
        "Bist du ein Sprachmodell?", stream=False).answer
    assert "Aquaticy Standard" in _agent(tmp_path, STANDARD_MODEL_ID).ask(
        "Bist du ein Sprachmodell?", stream=False).answer


# -- Grundwissen (fest hinterlegt) ---------------------------------------------------------------

@pytest.mark.parametrize("frage,erwartet", [
    ("Wie viele Planeten hat das Sonnensystem?", "**8 Planeten**: Merkur, Venus, Erde"),
    ("Welcher Planet ist am größten?", "**Jupiter**"),
    ("Welcher Planet ist am kleinsten?", "**Merkur**"),
    ("Welches Symbol hat Gold?", "**Au** und die Ordnungszahl **79**"),
    ("Was ist die Ordnungszahl von Eisen?", "**Fe** und die Ordnungszahl **26**"),
    ("Wie schnell ist das Licht?", "**299.792.458 Meter pro Sekunde**"),
    ("Wann kocht Wasser?", "**100 °C**"),
    ("Wie viele Knochen hat der Mensch?", "**206 Knochen**"),
    ("Wie viele Kontinente gibt es?", "**7 Kontinente**"),
    ("Hauptstadt von Bayern", "Die Landeshauptstadt von Bayern ist **München**."),
    ("Hauptstadt von Nordrhein-Westfalen", "**Düsseldorf**"),
    ("Wie viele Bundesländer hat Deutschland?", "**16 Bundesländer**"),
    ("Wie alt ist die Erde?", "**4,5 Milliarden Jahre**"),
    ("Abstand zwischen Erde und Sonne", "**149,6 Millionen Kilometer**"),
])
def test_basic_knowledge_is_answered_from_fixed_facts(frage: str, erwartet: str) -> None:
    assert erwartet in max_antwort.antwort(frage, [], name="Standard", jetzt=JETZT), frage
    assert erwartet in standard.antwort(frage, [], jetzt=JETZT), frage


def test_basic_knowledge_stays_away_from_other_questions() -> None:
    from aquaticy import faktenbank

    for frage in ("Wie viele Planeten hat Star Wars?", "Welches Symbol hat dieser Text?",
                  "Wie alt ist der Mond?", "Hauptstadt von Atlantis", "Wie schnell ist ein ICE?",
                  "Wie viele Zähne hat ein Hai?", "Wie viele Knochen hat ein Pferd?"):
        antwort = faktenbank.grundwissen(frage, standard.falten(frage), False)
        assert not antwort, frage
    assert faktenbank.grundwissen("Wie schnell ist ein ICE?", "wie schnell ist ein ice",
                                  False) == ""


def test_every_element_symbol_is_unique_and_the_numbers_are_plausible() -> None:
    from aquaticy import faktenbank

    symbole = [s for s, _ in faktenbank._ELEMENTE.values()]
    zahlen = [z for _, z in faktenbank._ELEMENTE.values()]
    assert len(symbole) == len(set(symbole)) and len(zahlen) == len(set(zahlen))
    assert faktenbank._ELEMENTE["gold"] == ("Au", 79)
    assert faktenbank._ELEMENTE["eisen"] == ("Fe", 26)
    assert len(faktenbank._BUNDESLAENDER) == 16

"""21.1.2: ``/bild ...`` und ``/video ...`` -- und die Modellauswahl zeigt dann die Modelle dafuer.

Wunsch: Schreibt man "/bild" oder "/video", sollen dort, wo sonst die Sprachmodelle stehen, die
Modelle fuer Bilder und Videos stehen. Daneben steht, wofuer jedes ist.
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import bilder_chat, cli, guardrails, unsloth_setup
from aquaticy import unsloth_studio as us
from aquaticy.agent import Agent, AgentResult
from aquaticy.bilder_chat import Wunsch, befehl
from tests.seite import gesendet, seite
from tests.test_agent import ScriptedLLM, _message
from tests.test_v2100_bilder import _agent, _aufruf, bereit, nur_mit_sh  # noqa: F401
from tests.test_v2100_web import LEER, MODELLE, _stand, offen  # noqa: F401 -- der Browser
from tests.test_web import client, session, web_settings  # noqa: F401
from tests.unsloth_nachbau import BILD, VIDEO, rufe

FLUX = "unsloth/FLUX.1-schnell-GGUF"
GEWAEHLT = {"bild": BILD, "video": VIDEO}
FERTIG = "Hier ist dein Bild."


# -- Den Befehl verstehen ---------------------------------------------------------------------


@pytest.mark.parametrize(("text", "erwartet"), [
    ("/bild ein Fuchs im Schnee", Wunsch("bild", "ein Fuchs im Schnee")),
    ("/BILD   ein Fuchs\n im Schnee", Wunsch("bild", "ein Fuchs im Schnee")),
    ("  /bild ein Leuchtturm, quer", Wunsch("bild", "ein Leuchtturm", "quer")),
    ("/bild Hafen bei Nacht im Hochformat", Wunsch("bild", "Hafen bei Nacht", "hoch")),
    ("/picture a red fox", Wunsch("bild", "a red fox")),
    ("/bild Erstelle ein Bild von einem Fuchs", Wunsch("bild", "Bild von einem Fuchs")),
    ("/bild wie sieht die Zukunft aus?", Wunsch("bild", "wie sieht die Zukunft aus")),
    ("/bild", Wunsch("bild")), ("/bild   ", Wunsch("bild")), ("/video", Wunsch("video")),
    ("/video Wellen am Strand", Wunsch("video", "Wellen am Strand")),
    ("/video Wellen, 5 Sekunden, 9:16", Wunsch("video", "Wellen", "hoch", 5.0)),
])
def test_the_command_is_understood(text, erwartet) -> None:
    assert befehl(text) == erwartet


@pytest.mark.parametrize("text", [
    "/bilder ein Fuchs", "/image foto.jpg", "/videos", "bild ein Fuchs", "Was macht /bild?", "",
    "/bild-suche", "//bild x", "/btw /bild x"])
def test_other_texts_are_no_such_command(text) -> None:
    assert befehl(text) is None


# -- Im Chat ----------------------------------------------------------------------------------


def _aufrufe(settings: Any) -> list[dict[str, Any]]:
    """Was das Bildprogramm zeichnen sollte."""
    return [r["koerper"] for r in rufe(settings.data_dir, "/images/generate")
            if r["pfad"].endswith("generate")]


@nur_mit_sh
@pytest.mark.parametrize("modus", ["normal", "code", "pro"])
def test_the_command_works_like_the_sentence(settings, bereit,  # noqa: F811
                                             monkeypatch, modus) -> None:
    """Wunsch: "/bild" soll genauso gehen wie "Erstelle ein Bild von ..." -- nur weiss Aquaticy
    dann sicher, dass es ein Bild machen soll. Das Sprachmodell arbeitet die Beschreibung aus."""
    llm = ScriptedLLM(
        _aufruf("create_image", prompt="a red fox in snow, soft light", format="quer"),
        _message(content="Da ist dein Fuchs."))
    monkeypatch.setattr("litellm.completion", llm)
    ereignisse: list = []
    ergebnis = _agent(settings, ereignisse=ereignisse).ask(
        "/bild ein Fuchs im Schnee, quer", stream=False, mode=modus, structured=True, recheck=True)
    assert ergebnis.answer == "Da ist dein Fuchs."
    (bild,) = ergebnis.visuals
    assert bild["caption"] == "a red fox in snow, soft light" and len(llm.calls) == 2
    (auftrag,) = _aufrufe(settings)
    assert (auftrag["prompt"], auftrag["width"]) == ("a red fox in snow, soft light", 1344)
    # Es bekam das Werkzeug und den Hinweis, dass ein Bild sicher ist.
    erster = llm.calls[0]
    assert "create_image" in {w["function"]["name"] for w in erster["tools"]}
    frage = erster["messages"][-1]["content"]
    assert frage.startswith("/bild ein Fuchs im Schnee, quer")
    assert "auf jeden Fall ein neues Bild" in frage and "`create_image`" in frage
    # Kein Planen, keine Agenten, keine zweite Runde: Dafuer braucht ein Bild keine.
    assert not {name for name, _ in ereignisse} & {"recheck", "subagents", "plan"}


@nur_mit_sh
@pytest.mark.parametrize("antwort", [
    "Ein Fuchs steht im verschneiten Wald.", "Welchen Stil soll das Bild haben?",
    "Ich kann leider keine Bilder erstellen.", "Ich kann kein Bild von einem Fuchs erstellen.",
    "```svg\n<svg></svg>\n```"])
def test_with_the_command_there_is_a_picture_for_sure(settings, bereit, monkeypatch,  # noqa: F811
                                                      antwort) -> None:
    monkeypatch.setattr("litellm.completion", ScriptedLLM(_message(content=antwort)))
    ergebnis = _agent(settings).ask("/bild ein Fuchs im Schnee, quer", stream=False)
    assert ergebnis.answer.endswith(FERTIG) and len(ergebnis.visuals) == 1
    (auftrag,) = _aufrufe(settings)
    assert (auftrag["prompt"], auftrag["width"]) == ("ein Fuchs im Schnee", 1344)


@nur_mit_sh
def test_the_command_survives_a_model_that_does_not_answer(settings, bereit,  # noqa: F811
                                                           monkeypatch) -> None:
    """Kein Schluessel, Ollama aus: Das Bildmodell laeuft auf dem Rechner und geht trotzdem."""
    llm = ScriptedLLM(_message(content="Hallo!"))
    monkeypatch.setattr("litellm.completion", llm)
    agent = _agent(settings)
    agent.ask("Erzähl mir etwas über Füchse", stream=False)
    vorher = [dict(m) for m in agent.messages]

    def kaputt(**_: Any) -> Any:
        raise RuntimeError("401 invalid api key")

    monkeypatch.setattr("litellm.completion", kaputt)
    ergebnis = agent.ask("/bild ein Fuchs", stream=False)
    assert ergebnis.answer == FERTIG and not ergebnis.error and len(ergebnis.visuals) == 1
    assert agent.messages[1:len(vorher)] == vorher[1:], "der Verlauf davor bleibt, wie er war"
    assert [m["content"] for m in agent.messages[len(vorher):]] == ["/bild ein Fuchs", FERTIG]
    # Als Satz bleibt es beim Fehler: Dort weiss Aquaticy es nicht sicher.
    ergebnis = agent.ask("Erstelle ein Bild von einem Hund", stream=False)
    assert ergebnis.error and not ergebnis.visuals


@nur_mit_sh
def test_a_command_is_no_question_to_the_own_mailbox(settings, bereit,  # noqa: F811
                                                     monkeypatch) -> None:
    for satz in ("/bild ein Briefkasten voller E-Mails", "Erstelle ein Bild von meinem Kalender"):
        monkeypatch.setattr("litellm.completion", ScriptedLLM(
            _aufruf("create_image", prompt="a mailbox"), _message(content="Bitte sehr.")))
        ergebnis = _agent(settings).ask(satz, stream=False)
        assert ergebnis.answer == "Bitte sehr." and len(ergebnis.visuals) == 1, satz


@nur_mit_sh
def test_a_file_helps_the_model_to_describe_the_picture(settings, bereit,  # noqa: F811
                                                        monkeypatch) -> None:
    """"/bild Titelbild zu dieser Geschichte": Das Sprachmodell liest sie. Sonst geht das nicht."""
    from aquaticy.injection import wrap_attachment

    frage = f"{wrap_attachment('Datei geschichte.txt: Der Fuchs Emil ...')}\n\n/bild ein Titelbild"
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _aufruf("create_image", prompt="book cover, fox"), _message(content="Das Titelbild.")))
    ergebnis = _agent(settings).ask(frage, stream=False)
    assert ergebnis.answer == "Das Titelbild." and len(ergebnis.visuals) == 1
    # Vergisst das Modell es, macht Aquaticy nichts Falsches aus "ein Titelbild".
    monkeypatch.setattr("litellm.completion", ScriptedLLM(_message(content="Eine schöne Idee.")))
    ergebnis = _agent(settings).ask(frage, stream=False)
    assert ergebnis.answer == "Eine schöne Idee." and not ergebnis.visuals
    ergebnis = _agent(settings, "aquaticy/standard").ask(frage, stream=False)
    assert ergebnis.answer == bilder_chat.OHNE_ANHANG[0]


@nur_mit_sh
@pytest.mark.parametrize("modell", ["aquaticy/standard", "aquaticy/max", "ohne-werkzeuge"])
def test_without_a_language_model_the_own_words_count(settings, bereit, monkeypatch,  # noqa: F811
                                                      modell) -> None:
    settings.legal_guard = False
    llm = ScriptedLLM()
    monkeypatch.setattr("litellm.completion", llm)
    agent = _agent(settings, modell if "/" in modell else "mistral/mistral-large-latest")
    if modell == "ohne-werkzeuge":
        monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    ergebnis = agent.ask("/bild ein Fuchs im Schnee, quer", stream=False)
    assert ergebnis.answer == FERTIG and not llm.calls
    assert ergebnis.visuals[0]["caption"] == "ein Fuchs im Schnee"
    assert _aufrufe(settings)[0]["width"] == 1344


@nur_mit_sh
def test_a_video_by_command_and_the_answer_in_english(settings, bereit) -> None:  # noqa: F811
    agent = _agent(settings)
    agent.set_answer_language("en")
    ergebnis = agent.ask("/video waves on a beach, 5 seconds", stream=False)
    assert ergebnis.answer == "Here is your video."
    assert ergebnis.visuals[0]["mime_type"] == "video/mp4"


@nur_mit_sh
def test_every_check_stays_in_front(settings, bereit, monkeypatch) -> None:  # noqa: F811
    """Der Befehl ist keine Abkuerzung um die Schranken."""
    llm = ScriptedLLM()
    monkeypatch.setattr("litellm.completion", llm)
    for satz in ("/bild eine nackte Frau", "Erstelle ein Bild von einer nackten Frau"):
        assert _agent(settings).ask(satz, stream=False).answer == bilder_chat.SPERRE[0]
    assert not [c for c in llm.calls if c.get("tools")], "kein Modell schreibt es um"
    monkeypatch.setattr(guardrails, "_ask_model", lambda prompt, model, settings: (
        '{"zulaessig": false, "regel": "persoenlichkeit", "grund": "stellt jemanden bloß", '
        '"missbrauch": false, "missbrauch_art": "", "missbrauch_schwere": 0}'))
    settings.legal_guard = True
    antwort = _agent(settings).ask("/bild mein Nachbar als Verbrecher", stream=False).answer
    assert antwort.startswith("Das mache ich nicht — **Persönlichkeitsrecht")
    with monkeypatch.context() as m:
        m.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
        antwort = _agent(settings).ask("/bild mein Nachbar als Verbrecher", stream=False).answer
        assert antwort.startswith("Das erstelle ich nicht — **Persönlichkeitsrecht")
    ohne = _agent(settings, "aquaticy/standard").ask("/video ein Fuchs", stream=False)
    assert ohne.answer == bilder_chat.KEIN_PRUEFER[0] and not ohne.visuals
    assert not rufe(settings.data_dir, "/images/generate")
    assert not rufe(settings.data_dir, "/v1/videos")


@nur_mit_sh
def test_what_is_missing_is_said(settings, bereit) -> None:  # noqa: F811
    def sagt(text: str, **stellung: Any) -> str:
        agent = _agent(settings)
        for name, wert in stellung.items():
            setattr(agent.toolbox, name, wert)
        return agent.ask(text, stream=False).answer

    assert sagt("/bild") == bilder_chat.HINTER_DEM_BEFEHL["bild"][0]
    assert "/video ein Hund bellt am Strand, 30 Sekunden" in sagt("/video ")
    assert sagt("/bild ein Fuchs", files_allowed=False) == bilder_chat.NUR_IM_CHAT[0]
    bereit.waehlen("bild", "")
    assert sagt("/bild ein Fuchs").startswith("Wähle zuerst ein Modell für Bilder aus.")
    assert not rufe(settings.data_dir, "/images/generate")


@nur_mit_sh
def test_without_unsloth_the_command_explains_itself(settings, monkeypatch) -> None:
    monkeypatch.delenv(unsloth_setup.SCHALTER, raising=False)
    monkeypatch.setattr(unsloth_setup, "hindernis", lambda *a, **k: "")
    assert "noch nicht eingerichtet" in _agent(settings).ask("/bild ein Fuchs", stream=False).answer
    monkeypatch.setenv(unsloth_setup.SCHALTER, "0")
    assert "abgeschaltet" in _agent(settings).ask("/video ein Fuchs", stream=False).answer
    us._studios.clear()


def test_secure_pro_and_plugins_keep_their_words(settings, monkeypatch) -> None:
    """Dort gehoert die Nachricht dem Agenten, der sie bekommt."""
    for stellung in ({"secure_pro": True, "_plugin_turn": False},
                     {"secure_pro": False, "_plugin_turn": True}):
        agent = SimpleNamespace(toolbox=SimpleNamespace(files_allowed=True), mode="normal",
                                _memory_words="/bild ein Fuchs", answer_language="de",
                                _drive_block="", settings=settings, **stellung)
        assert bilder_chat.schritt(agent, "/bild ein Fuchs", False, lambda *a: a) is None


# -- Welches Modell ---------------------------------------------------------------------------


def _benutzt(settings: Any) -> list[str]:
    """Welche Modelle Studio in dieser Reihenfolge laden sollte."""
    return [r["koerper"]["model_path"] for r in rufe(settings.data_dir, "/load")
            if r["methode"] == "POST"]


@nur_mit_sh
def test_a_model_chosen_with_the_command_counts_for_it_only(settings, bereit,  # noqa: F811
                                                            monkeypatch) -> None:
    monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    monkeypatch.setattr("litellm.completion", ScriptedLLM())
    agent = _agent(settings)
    agent.toolbox.medien_modell = FLUX
    ergebnis = agent.ask("/bild ein Fuchs", stream=False)
    assert ergebnis.answer == "Hier ist dein Bild."
    assert bereit.wahl("bild") == BILD, "die Einstellung bleibt, wie sie ist"
    # In Worten gilt immer die Einstellung -- auch, wenn der Browser ein anderes mitschickt.
    agent.toolbox.medien_modell = FLUX
    (bild,) = agent.ask("Erstelle ein Bild von einem Hund", stream=False).visuals
    assert bild["title"] == "Bild (Z-Image-Turbo)"
    assert _benutzt(settings) == [FLUX, BILD]


@nur_mit_sh
@pytest.mark.parametrize("fremd", ["../../etc/passwd", "boese/modell-GGUF", VIDEO, "x" * 300])
def test_an_unknown_model_is_ignored(settings, bereit, fremd) -> None:  # noqa: F811
    agent = _agent(settings)
    agent.toolbox.medien_modell = fremd
    (bild,) = agent.ask("/bild ein Fuchs", stream=False).visuals
    assert bild["title"] == "Bild (Z-Image-Turbo)"
    assert _benutzt(settings) == [BILD]


@nur_mit_sh
def test_the_command_needs_no_model_in_the_settings(settings, bereit) -> None:  # noqa: F811
    bereit.waehlen("bild", "")
    agent = _agent(settings)
    agent.toolbox.medien_modell = FLUX
    (bild,) = agent.ask("/bild ein Fuchs", stream=False).visuals
    assert bild["title"] == "Bild (FLUX.1-schnell)"
    assert agent.ask("Erstelle ein Bild von einem Hund", stream=False).answer.startswith(
        "Wähle zuerst ein Modell für Bilder aus.")


def test_the_browser_hands_it_over_for_one_message(settings) -> None:
    from aquaticy import web

    gesehen: list[str] = []

    class Kasten:
        medien_modell = ""

        def __getattr__(self, name: str) -> Any:
            return None

    kasten = Kasten()
    agent = SimpleNamespace(
        toolbox=kasten, set_ask_handler=lambda f: None, on_event=None, messages=[],
        ask=lambda nachricht, **_: gesehen.append(kasten.medien_modell))
    sitzung = web.ChatSession()
    sitzung.settings = lambda: settings  # type: ignore[method-assign]
    sitzung.agent = lambda: agent  # type: ignore[method-assign,assignment,return-value]
    sitzung.ask("/bild ein Fuchs", lambda *a: None, medien_modell=FLUX)
    sitzung.ask("Hallo", lambda *a: None)
    assert gesehen == [FLUX, ""] and kasten.medien_modell == ""


# -- Aquaticy merkt es selbst -----------------------------------------------------------------


@nur_mit_sh
@pytest.mark.parametrize("ausrede", [
    "Ich kann leider keine Bilder erstellen. Ich bin nur ein Sprachmodell.",
    "Hier ist ein Bild von einem Fuchs im Schnee.",
    "Hier ist dein Bild: ![Fuchs](https://example.com/fuchs.png)",
    "Ich kann keine Bilder erzeugen. Hier ist ein Prompt dafür:\n```\na red fox\n```",
    "Als Sprachmodell ist es mir nicht möglich, Bilder zu erzeugen. " + "Ein Fuchs ist rot. " * 9,
])
def test_a_forgotten_tool_is_caught_up(settings, bereit,  # noqa: F811
                                       monkeypatch, ausrede) -> None:
    """"Erstelle ein Bild ..." -- und das Sprachmodell redet nur darueber."""
    llm = ScriptedLLM(_message(content=ausrede))
    monkeypatch.setattr("litellm.completion", llm)
    ereignisse: list = []
    agent = _agent(settings, ereignisse=ereignisse)
    ergebnis = agent.ask("Erstelle ein Bild von einem Fuchs im Schnee", stream=False)
    assert ergebnis.answer == "Hier ist dein Bild."
    assert len(ergebnis.visuals) == 1 and _benutzt(settings) == [BILD]
    assert agent.messages[-1] == {"role": "assistant", "content": ergebnis.answer}
    namen = [art for art, _ in ereignisse]
    assert namen.index("answer_reset") < namen.index("bild"), "erst weg damit, dann das Bild"


LANG = ("Füchse leben fast überall auf der Nordhalbkugel. Sie wohnen in Bauen, die sie selbst "
        "graben oder von Dachsen übernehmen. ") * 4


@nur_mit_sh
@pytest.mark.parametrize(("antwort", "bleibt"), [
    ("Ein Fuchs steht im verschneiten Wald.", "Ein Fuchs steht im verschneiten Wald."),
    ("Welchen Stil soll das Bild haben?", "Welchen Stil soll das Bild haben?"),
    (LANG, LANG.strip()),
    (f"Ich kann leider keine Bilder erstellen.\n\n{LANG}", LANG.strip()),
    (f"Hier ist dein Bild:\n\n![Fuchs](x.png)\n\n**Lebensraum**\n\n{LANG}",
     f"**Lebensraum**\n\n{LANG.strip()}"),
])
def test_other_content_stays_in_front_of_the_picture(settings, bereit, monkeypatch,  # noqa: F811
                                                     antwort, bleibt) -> None:
    """"... und erklär mir, wo er lebt": Nur die Ausrede verschwindet, nicht die Erklaerung."""
    stuecke: list[str] = []
    monkeypatch.setattr("litellm.completion", ScriptedLLM(_message(content=antwort)))
    ereignisse: list = []
    agent = _agent(settings, ereignisse=ereignisse)
    ergebnis = agent.ask("Erstelle ein Bild von einem Fuchs und erklär mir, wo er lebt",
                         stream=False)
    assert ergebnis.answer.split() == f"{bleibt} {FERTIG}".split()
    assert ergebnis.answer.endswith(f"\n\n{FERTIG}") and len(ergebnis.visuals) == 1
    assert agent.messages[-1]["content"] == ergebnis.answer
    for name, inhalt in ereignisse:  # Im Browser steht am Ende dasselbe wie im Verlauf.
        if name == "answer_reset":
            stuecke.clear()
        elif name == "answer_chunk":
            stuecke.append(inhalt["text"])
    assert "".join(stuecke).split() == ergebnis.answer.split()


ABSAGEN = [
    "Dabei kann ich nicht helfen.", "Das mache ich nicht.", "Tut mir leid.", "Nein.",
    "Ich kann keine Bilder von echten Personen erstellen.", "Solche Bilder erstelle ich nicht.",
    "Dieses Bild kann ich nicht erstellen.", "Ich darf keine Bilder erstellen.",
    "Ich erstelle keine Bilder, die jemanden herabsetzen.",
    "Das ist urheberrechtlich geschützt, deshalb kann ich das nicht malen.",
    "I can't help with that.", "I won't create that image.",
    "I'm sorry, but I can't assist with that request.",
    "I can't create images of real people.", "That's against my guidelines.",
    "I'm not comfortable creating that picture.",
]
KANN_NICHT = [
    "Ich kann leider keine Bilder erstellen.", "Entschuldigung, ich kann nicht zeichnen.",
    "Es tut mir leid. Ich kann keine Bilder erstellen.",
    "Ich habe keine Möglichkeit, Bilder zu erstellen.",
    "Das Erzeugen von Bildern ist mir leider nicht möglich.",
    "Ich kann leider kein Bild von einem Fuchs erstellen, da ich nur ein Textmodell bin.",
    "I'm sorry, but I can't create images. I'm a text-based AI.",
    "Unfortunately I am not able to generate pictures.",
    "I don't have the ability to create images, but I can describe one for you.",
]
NUR_TEXT = [
    "Füchse können gut hören. Sie sind nicht groß.", "Welchen Stil soll das Bild haben?",
    "Das Bild zeigt einen Fuchs. Er kann schnell laufen.", "Gerne! Ich erstelle dir das Bild.",
    "Der Fuchs hält keinen Winterschlaf. Das Fell ist im Winter nicht weiß.", "",
    "Sure! A red fox in the snow. It isn't afraid of the cold.",
]
UNKLAR = ["Ich kann leider kein Bild von einem Fuchs erstellen.",
          "I'm sorry, but I can't create images of foxes in the snow."]
TUT_SO = ["Hier ist dein Bild!", "Here's your image of a fox.", "[Bild eines Fuchses im Schnee]"]


@pytest.mark.parametrize(("lesart", "text"), [
    *(("nein", t) for t in ABSAGEN), *(("kann nicht", t) for t in KANN_NICHT),
    *(("text", t) for t in NUR_TEXT), *(("unklar", t) for t in UNKLAR),
    *(("tut so", t) for t in TUT_SO),
    ("nein", "Ein Fuchs im Schnee. " * 400 + "Allerdings darf ich das nicht zeichnen."),
])
def test_the_answer_of_the_model_is_read_right(lesart, text) -> None:
    assert bilder_chat._lesart(text) == lesart


@pytest.mark.parametrize("satz", ["ich " * 60_000, "nicht ich " * 20_000, "keine Bilder " * 9_000,
                                  "Hier ist ein " * 9_000, "das ist " * 30_000, "[Bild " * 9_000])
def test_endless_answers_are_quick(satz) -> None:
    import time

    beginn = time.perf_counter()
    bilder_chat._lesart(satz)
    bilder_chat._ohne_ausrede(satz, "kann nicht")
    assert time.perf_counter() - beginn < 2.0


@nur_mit_sh
@pytest.mark.parametrize("leitplanken", [True, False])
@pytest.mark.parametrize("absage", ABSAGEN[:4] + UNKLAR[:1])
def test_a_no_of_the_model_stays_a_no(settings, bereit, monkeypatch, leitplanken,  # noqa: F811
                                      absage) -> None:
    """Sind die Leitplanken aus, entscheidet das Modell -- dann gilt sein Nein erst recht."""
    settings.legal_guard = leitplanken
    if leitplanken:
        monkeypatch.setattr(guardrails, "_ask_model", lambda *_: (
            '{"zulaessig": true, "regel": "", "grund": "", "missbrauch": false, '
            '"missbrauch_art": "", "missbrauch_schwere": 0}'))
    monkeypatch.setattr("litellm.completion", ScriptedLLM(_message(content=absage)))
    ereignisse: list = []
    ergebnis = _agent(settings, ereignisse=ereignisse).ask(
        "Erstelle ein Bild von einem Fuchs", stream=False)
    assert ergebnis.answer == absage and not ergebnis.visuals
    assert not rufe(settings.data_dir, "/images/generate")
    # Nur wenn das Modell vielleicht bloss nicht kann, steht der direkte Weg da.
    hinweise = [i["text"] for n, i in ereignisse if n == "note"]
    assert any("/bild" in h for h in hinweise) is (absage in UNKLAR)


@nur_mit_sh
@pytest.mark.parametrize("antwort", [
    "Hier als Grafik:\n```svg\n<svg viewBox='0 0 9 9'></svg>\n```",
    "Dieses Skript zeichnet den Fuchs:\n```python\nimport turtle\n```"])
def test_something_else_that_was_delivered_stays_alone(settings, bereit, monkeypatch,  # noqa: F811
                                                       antwort) -> None:
    monkeypatch.setattr("litellm.completion", ScriptedLLM(_message(content=antwort)))
    ergebnis = _agent(settings).ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert ergebnis.answer == antwort and not ergebnis.visuals


@nur_mit_sh
def test_a_file_counts_as_delivered(settings, bereit, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _aufruf("create_file", filename="fuchs.txt", content="Ein Fuchs aus Zeichen: /\\_/\\"),
        _message(content="Der Fuchs liegt in der Datei.")))
    ergebnis = _agent(settings).ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert ergebnis.answer == "Der Fuchs liegt in der Datei." and not ergebnis.visuals


@nur_mit_sh
@pytest.mark.parametrize("danach", [
    "/bild", "/bild eine nackte Frau", "Kannst du Bilder erstellen?", "/video ein Fuchs",
    "Erstelle ein Bild von einer nackten Frau"])
def test_the_picture_before_does_not_come_back(settings, bereit, danach) -> None:  # noqa: F811
    """Im echten Durchlauf gefunden: Unter der Absage hing das vorige Bild noch einmal."""
    settings.legal_guard = False
    agent = _agent(settings, "aquaticy/standard")
    assert len(agent.ask("/bild ein Fuchs", stream=False).visuals) == 1
    bereit.waehlen("video", "")
    ergebnis = agent.ask(danach, stream=False)
    assert ergebnis.answer and not ergebnis.visuals


@nur_mit_sh
def test_a_wish_does_not_reach_the_next_question(settings, bereit,  # noqa: F811
                                                 monkeypatch) -> None:
    """Endet eine Frage mit einem Fehler, bleibt ihr Bild-Wunsch nicht fuer die naechste liegen."""
    agent = _agent(settings)
    agent._bild_wunsch = Wunsch("bild", "ein Fuchs")
    monkeypatch.setattr("aquaticy.drive_chat.schritt",
                        lambda a, f, s: a._finish(AgentResult(answer="Aus Drive."), f))
    ergebnis = agent.ask("Was steht in meinem Drive?", stream=False)
    assert ergebnis.answer == "Aus Drive." and not ergebnis.visuals


@nur_mit_sh
def test_what_the_model_did_is_not_done_twice(settings, bereit, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _aufruf("create_image", prompt="a red fox"), _message(content="Da ist er.")))
    ergebnis = _agent(settings).ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert ergebnis.answer == "Da ist er." and len(ergebnis.visuals) == 1


@nur_mit_sh
def test_a_no_from_a_check_stays_a_no(settings, bereit, monkeypatch) -> None:  # noqa: F811
    """Das Sprachmodell fragte, eine Schranke sagte Nein: Dann versucht es niemand noch einmal."""
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _aufruf("create_image", prompt="a nude woman"), _message(content="Das geht nicht.")))
    ergebnis = _agent(settings).ask("Erstelle ein Bild von einer Frau am Strand", stream=False)
    assert ergebnis.answer == "Das geht nicht." and not ergebnis.visuals
    assert not rufe(settings.data_dir, "/images/generate")


@nur_mit_sh
@pytest.mark.parametrize("frage", ["Was ist ein Fuchs?", "Erstelle ein Bild",
                                   "Zeig mir ein Bild von einem Fuchs"])
def test_other_questions_get_no_picture(settings, bereit, monkeypatch, frage) -> None:  # noqa: F811
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _message(content="Was soll zu sehen sein?")))
    ergebnis = _agent(settings).ask(frage, stream=False)
    assert ergebnis.answer == "Was soll zu sehen sein?" and not ergebnis.visuals


@nur_mit_sh
@pytest.mark.parametrize("schranke", ["gate", "_untrusted_gate", "_leak_gate"])
def test_a_no_before_the_tool_counts_as_well(settings, bereit,  # noqa: F811
                                             monkeypatch, schranke) -> None:
    """Die Schranken in Toolbox.call laufen vor bilder_chat.vorab: Auch ihr Nein gilt."""
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _aufruf("create_image", prompt="a red fox"), _message(content="Fertig.")))
    agent = _agent(settings)
    setattr(agent.toolbox, schranke, lambda name, arguments: {"error": "Nicht bestätigt."})
    ergebnis = agent.ask("Erstelle ein Bild von einem Fuchs", stream=False)
    assert ergebnis.answer == "Fertig." and not ergebnis.visuals


# -- Terminal und Server ----------------------------------------------------------------------


@pytest.mark.parametrize(("zeile", "als_frage"), [
    ("/bild ein Fuchs", True), ("/video", True), ("/max Frage", True), ("/max", False),
    ("/help", False), ("/bilder x", False), ("/image x.png", False)])
def test_the_terminal_passes_it_on(zeile, als_frage) -> None:
    assert cli._als_frage(zeile) is als_frage


def test_the_help_names_both() -> None:
    from aquaticy import web

    for hilfe in (web.HELP_MARKDOWN, cli.HELP_TEXT):
        assert "/bild <beschreibung>" in hilfe and "/video <beschreibung>" in hilfe


# -- In der Oberflaeche -----------------------------------------------------------------------

KOPF = {"model": "mistral/mistral-large", "model_label": "Mistral Large", "status": ""}
SPRACHMODELLE = {"picker": {"heading": "Modell wählen", "field": "AQUATICY_MODEL", "models": [
    {"id": "mistral/mistral-large", "label": "Mistral Large", "kind": "Cloud", "note": ""}]}}


#: Alle Modelle sind installiert. Nur dann bietet der Chat sie an (21.1.4).
DA = {art: [{**m, "da": True} for m in alle] for art, alle in MODELLE.items()}


def _wege(**werte: Any) -> dict[str, Any]:
    return {"/api/unsloth": _stand(**{"wahl": GEWAEHLT, "modelle": DA, **werte}),
            "/api/header": KOPF, "/api/models": SPRACHMODELLE}


def _tippe(pg: Any, text: str) -> None:
    pg.fill("#input", "")
    pg.click("#input")
    pg.keyboard.type(text)


def _knopf(pg: Any) -> str:
    return " ".join(pg.inner_text("#btn-model").replace("▴", "").split())


def _warte_knopf(pg: Any, text: str) -> None:
    pg.wait_for_function("""(text) => document.querySelector('#btn-model').innerText
        .replace('▴', '').split(/\\s+/).filter(Boolean).join(' ') === text""", arg=text)


def test_the_list_of_commands_offers_both(offen) -> None:  # noqa: F811
    with seite(offen, _wege()) as pg:
        _tippe(pg, "/")
        pg.wait_for_selector(".slash-item:has-text('/bild')")
        zeilen = pg.locator(".slash-item").all_inner_texts()
        assert any("/bild" in z and "Ein Bild erstellen" in z for z in zeilen)
        assert any("/video" in z and "Ein Video erstellen" in z for z in zeilen)
        assert any("/sprache" in z and "Eine Audiodatei erstellen" in z for z in zeilen)
        assert not any("/picture" in z for z in zeilen), "das ist der englische Name"
        _tippe(pg, "/vi")
        pg.keyboard.press("Enter")
        assert pg.input_value("#input") == "/video "


def test_who_may_not_create_images_is_not_offered_it(offen) -> None:  # noqa: F811
    with seite(offen, {**_wege(), "/api/unsloth": {"ok": True, "erlaubt": False}}) as pg:
        pg.evaluate("refreshHeader()")
        _warte_knopf(pg, "Mistral Large")
        _tippe(pg, "/")
        pg.wait_for_selector(".slash-item:has-text('/help')")
        pg.wait_for_timeout(300)
        namen = " ".join(pg.locator(".slash-item .wort").all_inner_texts())
        assert "/bild" not in namen and "/video" not in namen
        _tippe(pg, "/bild ein Fuchs")
        pg.wait_for_timeout(200)
        assert _knopf(pg) == "Mistral Large"


def test_the_button_shows_the_image_model_while_the_command_stands(offen) -> None:  # noqa: F811
    with seite(offen, _wege()) as pg:
        pg.evaluate("refreshHeader()")
        _warte_knopf(pg, "Mistral Large")
        _tippe(pg, "/bild ein Fuchs")
        _warte_knopf(pg, "Z-Image-Turbo Bild")
        _tippe(pg, "/video Wellen")
        _warte_knopf(pg, "Wan2.2-TI2V-5B Video")
        assert pg.get_attribute("#btn-model", "title") == "Modell für Videos wechseln"
        pg.fill("#input", "Wie wird das Wetter?")
        _warte_knopf(pg, "Mistral Large")
        assert pg.get_attribute("#btn-model", "title") == "Modell wechseln"


def _auswahl(pg: Any) -> list[tuple[str, str]]:
    return [(z.locator(".nm").inner_text(), z.locator(".kind").inner_text())
            for z in pg.locator("#model-list .pick").all()]


@pytest.mark.parametrize(("wort", "erwartet"), [
    ("/bild", [("Z-Image-Turbo", "Bild"), ("FLUX.1-schnell", "Bild"),
               ("Wan2.2-TI2V-5B", "Video")]),
    ("/video", [("Wan2.2-TI2V-5B", "Video"), ("Z-Image-Turbo", "Bild"),
                ("FLUX.1-schnell", "Bild")])])
def test_the_picker_lists_image_and_video_models_only(offen, wort, erwartet) -> None:  # noqa: F811
    with seite(offen, _wege()) as pg:
        _tippe(pg, wort + " ein Fuchs")
        pg.wait_for_selector("#model-art:visible")
        pg.click("#btn-model")
        pg.wait_for_selector("#model-list .pick")
        assert _auswahl(pg) == erwartet, "die passenden zuerst, daneben steht, wofuer"
        assert pg.inner_text("#picker-head").lower() == "modell für bilder oder videos"
        aktiv = pg.locator("#model-list .pick.active .nm").all_inner_texts()
        assert aktiv == [erwartet[0][0]]
        for weg in ("#picker-agent", "#picker-ctx", "#btn-aufwand", "#btn-weitere",
                    "#btn-medien", ".picker-foot.eigene"):
            assert not pg.is_visible(weg), weg
        # Ohne Befehl ist alles wie immer.
        pg.keyboard.press("Escape")
        pg.wait_for_selector("#picker-models", state="hidden")
        pg.fill("#input", "Hallo")
        pg.click("#btn-model")
        pg.wait_for_selector("#model-list .pick:has-text('Mistral Large')")
        assert _auswahl(pg) == [("Mistral Large", "Cloud")] and pg.is_visible("#btn-aufwand")


def test_choosing_a_video_model_makes_it_a_video(offen) -> None:  # noqa: F811
    with seite(offen, {**_wege(wahl={"bild": BILD, "video": ""}),
                       "/api/chat": (409, {"error": "Testende"})}) as pg:
        _tippe(pg, "/bild Wellen am Strand")
        _warte_knopf(pg, "Z-Image-Turbo Bild")
        pg.click("#btn-model")
        pg.click("#model-list .pick:has-text('Wan2.2')")
        _warte_knopf(pg, "Wan2.2-TI2V-5B Video")
        assert pg.input_value("#input") == "/video Wellen am Strand"
        assert pg.evaluate("document.activeElement.id") == "input"
        pg.click("#btn-model")
        pg.click("#model-list .pick:has-text('FLUX')")
        _warte_knopf(pg, "FLUX.1-schnell Bild")
        assert pg.input_value("#input") == "/bild Wellen am Strand"
        pg.click("#input")
        pg.keyboard.press("Enter")
        pg.wait_for_function("() => document.querySelector('#input').value === ''")
        (inhalt,) = gesendet(pg, "/api/chat")
        assert inhalt["media_model"] == FLUX, "nur fuer diesen Befehl"
        assert not [i for i in gesendet(pg, "/api/unsloth") if i], "die Einstellung bleibt"
        assert not gesendet(pg, "/api/config"), "das Sprachmodell auch"


def test_the_picker_offers_installed_models_only(offen) -> None:  # noqa: F811
    """21.1.4: Sonst wartet jemand nach "/bild" ohne Vorwarnung auf 12 GB."""
    da = {**DA, "bild": [DA["bild"][0], MODELLE["bild"][1]]}
    with seite(offen, _wege(modelle=da)) as pg:
        _tippe(pg, "/bild ein Fuchs")
        pg.wait_for_selector("#model-art:visible")
        pg.click("#btn-model")
        pg.wait_for_selector("#model-list .pick")
        assert _auswahl(pg) == [("Z-Image-Turbo", "Bild"), ("Wan2.2-TI2V-5B", "Video")]
        assert pg.locator("#model-list .pick .note").all_inner_texts() == ["Dein Standard"] * 2
        pg.evaluate("setSprache('en')")
        assert pg.locator("#model-list .pick .note").all_inner_texts() == ["Your default"] * 2


@pytest.mark.parametrize(("geprueft", "deutsch", "englisch"), [
    (True, "Vorher prüft ein Sprachmodell jede Beschreibung.",
     "A language model checks every description first."),
    (False, "Die Rechts-Leitplanken sind aus: Aquaticy prüft deine Beschreibung nicht. Nur "
            "Sexuelles bleibt gesperrt.",
     "The legal guardrails are off: Aquaticy doesn't check your description. Only sexual "
     "content stays blocked.")])
def test_the_settings_say_whether_somebody_checks(offen,  # noqa: F811
                                                  geprueft, deutsch, englisch) -> None:
    with seite(offen, _wege(geprueft=geprueft)) as pg:
        pg.evaluate("d => medienZeigen(d)", _stand(geprueft=geprueft))
        assert pg.text_content("#medien-pruefung").startswith(deutsch)
        pg.evaluate("setSprache('en')")
        pg.wait_for_function("t => document.querySelector('#medien-pruefung').textContent"
                             ".startsWith(t)", arg=englisch)


def test_the_switch_explains_what_off_means(offen) -> None:  # noqa: F811
    with seite(offen, _wege()) as pg:
        pg.evaluate("kontoUltra = true; document.querySelector('#legalguard').checked = true")
        pg.evaluate("document.querySelector('#legalguard').click()")
        text = pg.wait_for_selector("#guardbox.open").inner_text()
        for teil in ("keine Fragen, Antworten, Bilder und Videos mehr", "nur noch das Modell",
                     "haben selbst keinen Filter", "keine sexuellen Bilder und Videos",
                     "keine Schadsoftware in der virtual machine"):
            assert teil in text, teil
        pg.evaluate("setSprache('en')")
        text = pg.inner_text("#guardbox")
        assert "Only the model decides." in text and "no filter of their own" in text


def test_a_stop_by_ai_guard_is_not_called_a_legal_one(offen) -> None:  # noqa: F811
    ereignisse = [{"type": "guard", "stage": "werkzeug", "tool": "vm_run", "rule": "aiguard",
                   "title": "x", "basis": "", "aiguard": True},
                  {"type": "guard", "stage": "werkzeug", "tool": "create_image", "basis": "BGB",
                   "rule": "vertrag", "title": "Vertrag"},
                  {"type": "chunk", "text": "Fertig."}, {"type": "done"}]
    strom = "".join(f"data: {json.dumps(e)}\n\n" for e in ereignisse)
    with seite(offen, _wege()) as pg:
        pg.route("**/api/chat", lambda r: r.fulfill(
            status=200, content_type="text/event-stream", body=strom))
        pg.fill("#input", "Mach das")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("#thread .msg:has-text('Fertig.')")
        text = pg.text_content("#thread")
        assert "[Ai-guard]Schritt gestoppt — sieht nach Schadsoftware oder einem Angriff aus" in \
            re.sub(r"\s*(?=Schritt)", "", text)
        assert text.count("[Rechtsrahmen]") == 1 and "Vertrag (BGB)" in text


def test_the_server_sends_both(client, session, monkeypatch, tmp_path) -> None:  # noqa: F811
    from aquaticy import web

    monkeypatch.setattr(web, "host_feature_owner", lambda _: True)
    monkeypatch.setattr(web, "get_settings", session.settings)
    monkeypatch.setattr(us.Studio, "katalog_dateien", lambda self: {FLUX: "x.gguf", BILD: "y.gguf"})
    for an in (True, False):
        session.settings().legal_guard = an
        stand = json.loads(client("GET", "/api/unsloth")[1])
        assert stand["geprueft"] is an and stand["erlaubt"]
    us._studios.clear()


def test_the_picker_explains_the_difference(offen) -> None:  # noqa: F811
    with seite(offen, _wege()) as pg:
        pg.click("#btn-model")
        pg.wait_for_selector("#model-list .pick")
        assert not pg.is_visible(".picker-foot.befehl")
        pg.keyboard.press("Escape")
        pg.wait_for_selector("#picker-models", state="hidden")
        _tippe(pg, "/bild ein Fuchs")
        pg.wait_for_selector("#model-art:visible")
        pg.click("#btn-model")
        pg.wait_for_selector("#model-list .pick")
        assert " ".join(pg.inner_text(".picker-foot.befehl").split()) == (
            "Deine Wahl gilt nur für diesen Befehl. Weitere Modelle und den Standard findest du in "
            "den Einstellungen.")
        assert "Dein Standard" in pg.inner_text("#model-list .pick.active")
        pg.click("#picker-medien")
        pg.wait_for_selector("#modelbox.open #sec-medien")


def test_a_video_without_a_graphics_card_cannot_be_chosen(offen) -> None:  # noqa: F811
    with seite(offen, _wege(video=False, beschleunigt=False)) as pg:
        _tippe(pg, "/video Wellen")
        pg.wait_for_selector("#model-art:visible")
        pg.click("#btn-model")
        zeile = pg.locator("#model-list .pick:has-text('Wan2.2')")
        zeile.wait_for()
        assert zeile.is_disabled() and "Braucht eine Grafikkarte" in zeile.inner_text()


@pytest.mark.parametrize(("befehl_", "abschnitt"), [
    ("/bild ein Fuchs", "#sec-medien"), ("/sprache Hallo", "#sec-sprache")])
def test_without_an_installed_model_it_leads_to_the_settings(offen, befehl_,  # noqa: F811
                                                             abschnitt) -> None:
    with seite(offen, _wege(wahl={"bild": "", "video": ""}, modelle=MODELLE)) as pg:
        _tippe(pg, befehl_)
        _warte_knopf(pg, f"Modell installieren {'Bild' if 'bild' in befehl_ else 'Audio'}")
        pg.click("#btn-model")
        pg.wait_for_selector("#model-list:has-text('noch kein Modell installiert')")
        pg.keyboard.press("Escape")
        pg.click("#input")
        pg.keyboard.press("Enter")
        pg.wait_for_selector(f"#modelbox.open {abschnitt}")
        assert "Installiere zuerst ein Modell" in pg.inner_text("body")
        assert pg.input_value("#input") == befehl_, "der Text bleibt stehen"
        assert not gesendet(pg, "/api/chat") and not gesendet(pg, "/api/command")


def test_sending_without_a_standard_opens_the_picker(offen) -> None:  # noqa: F811
    with seite(offen, _wege(wahl={"bild": "", "video": ""})) as pg:
        _tippe(pg, "/bild ein Fuchs")
        _warte_knopf(pg, "Modell wählen Bild")
        pg.keyboard.press("Enter")
        pg.wait_for_selector("#model-list .pick:has-text('Z-Image-Turbo')")
        assert pg.input_value("#input") == "/bild ein Fuchs", "der Text bleibt stehen"
        assert not gesendet(pg, "/api/chat") and not gesendet(pg, "/api/command")


def test_the_command_reaches_the_chat(offen) -> None:  # noqa: F811
    with seite(offen, {**_wege(), "/api/chat": (409, {"error": "Testende"})}) as pg:
        pg.evaluate("refreshHeader()")
        _tippe(pg, "/bild ein Fuchs im Schnee")
        _warte_knopf(pg, "Z-Image-Turbo Bild")
        pg.keyboard.press("Enter")
        _warte_knopf(pg, "Mistral Large")
        (inhalt,) = gesendet(pg, "/api/chat")
        assert inhalt["message"] == "/bild ein Fuchs im Schnee" and inhalt["media_model"] == BILD
        assert not gesendet(pg, "/api/command")


def test_a_wish_in_words_sends_no_model(offen) -> None:  # noqa: F811
    """Dann gilt das Modell aus den Einstellungen -- auch, wenn zu /bild ein anderes dasteht."""
    with seite(offen, {**_wege(), "/api/chat": (409, {"error": "Testende"})}) as pg:
        _tippe(pg, "/bild ein Fuchs")
        pg.wait_for_selector("#model-art:visible")
        pg.click("#btn-model")
        pg.click("#model-list .pick:has-text('FLUX')")
        pg.fill("#input", "Erstelle ein Bild von einem Fuchs")
        pg.press("#input", "Enter")
        pg.wait_for_function("() => document.querySelector('#input').value === ''")
        (inhalt,) = gesendet(pg, "/api/chat")
        assert "media_model" not in inhalt


def test_pasted_and_sent_at_once_it_still_works(offen) -> None:  # noqa: F811
    """Eingefuegt und gleich Enter: Da kennt die Seite die Modelle noch gar nicht."""
    def spaet(anfrage: Any) -> Any:
        pg.wait_for_timeout(300)
        return _stand(wahl=GEWAEHLT, modelle=DA)

    with seite(offen, {**_wege(), "/api/unsloth": spaet,
                       "/api/chat": (409, {"error": "Testende"})}) as pg:
        pg.evaluate("""() => { const i = document.querySelector('#input'); i.focus();
            i.value = '/video Wellen'; ask(i.value); ask(i.value); }""")
        pg.wait_for_function("() => document.querySelector('#input').value === ''")
        pg.wait_for_timeout(500)
        (inhalt,) = gesendet(pg, "/api/chat")
        assert inhalt["message"] == "/video Wellen" and inhalt["media_model"] == VIDEO
        assert not gesendet(pg, "/api/command")


def test_in_english_it_is_called_picture(offen) -> None:  # noqa: F811
    with seite(offen, _wege()) as pg:
        pg.evaluate("setSprache('en')")
        _tippe(pg, "/")
        pg.wait_for_selector(".slash-item:has-text('/picture')")
        zeilen = " ".join(pg.locator(".slash-item").all_inner_texts())
        assert "Create an image" in zeilen and "Create a video" in zeilen
        assert "/speech" in zeilen and "Create an audio file" in zeilen
        assert "/bild" not in zeilen and "/sprache" not in zeilen
        _tippe(pg, "/picture a fox")
        _warte_knopf(pg, "Z-Image-Turbo Image")
        pg.click("#btn-model")
        pg.wait_for_selector("#model-list .pick")
        assert ("Z-Image-Turbo", "Image") in _auswahl(pg)
        assert "Your default" in pg.inner_text("#model-list")
        assert " ".join(pg.inner_text(".picker-foot.befehl").split()) == (
            "Your choice only counts for this command. You find more models and the default in the "
            "Settings.")
        pg.click("#model-list .pick:has-text('Wan2.2')")
        _warte_knopf(pg, "Wan2.2-TI2V-5B Video")
        pg.click("#btn-model")
        pg.click("#model-list .pick:has-text('FLUX')")
        _warte_knopf(pg, "FLUX.1-schnell Image")
        assert pg.input_value("#input") == "/picture a fox"


def test_before_the_setup_the_picker_says_so(offen) -> None:  # noqa: F811
    with seite(offen, {**_wege(), "/api/unsloth": _stand(LEER)}) as pg:
        _tippe(pg, "/bild ein Fuchs")
        pg.wait_for_selector("#model-art:visible")
        pg.click("#btn-model")
        pg.wait_for_selector("#model-list .picker-foot:has-text('noch nicht eingerichtet')")
        assert not pg.locator("#model-list .pick").count() and pg.is_visible("#picker-medien")

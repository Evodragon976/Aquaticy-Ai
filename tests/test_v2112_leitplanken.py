"""21.1.2: Rechts-Leitplanken aus heisst aus.

Gemeldet: "Erstelle ein Bild von einem Fuchs im Wald mit Schnee" wurde abgelehnt, obwohl die
Rechts-Leitplanken aus waren. Dahinter lief noch ein Grundschutz, und der brauchte ein Sprachmodell.
Gab es keines, oder antwortete es unklar, entstand kein Bild.

Wunsch: Sind sie aus, entscheidet nur noch das Modell selbst.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from aquaticy import aiguard, bilder_chat, guardrails, web
from aquaticy.agent import Agent
from aquaticy.config import Settings
from aquaticy.tools import Toolbox
from tests.test_agent import ScriptedLLM, _message, _stream
from tests.test_v2100_bilder import _agent, _aufruf, bereit, nur_mit_sh  # noqa: F401
from tests.test_v2112_befehle import FLUX
from tests.test_web import FakeAgent, client, session, web_settings  # noqa: F401
from tests.unsloth_nachbau import VIDEO, rufe

FUCHS = "Erstelle ein Bild von einem Fuchs im Wald mit Schnee"
DA = "Hier ist dein Bild. Eine KI hat es erstellt (Z-Image-Turbo)."


@pytest.fixture
def aus(settings, monkeypatch):
    """Leitplanken aus -- und wer trotzdem prueft, faellt auf."""
    settings.legal_guard = False
    gefragt: list[str] = []

    def niemand(prompt: str, *_: Any, **__: Any) -> str:
        gefragt.append(prompt)
        raise RuntimeError("Aquaticy prueft nicht mehr, wenn die Leitplanken aus sind")

    monkeypatch.setattr(guardrails, "_ask_model", niemand)
    monkeypatch.setattr(aiguard, "_ask_model", niemand)
    yield settings
    # Der Fehler allein fiele nicht auf: Faellt die Pruefung aus, geht es ja weiter.
    assert not gefragt


# -- Der gemeldete Fehler ---------------------------------------------------------------------


@nur_mit_sh
@pytest.mark.parametrize("modell", ["aquaticy/standard", "aquaticy/max"])
@pytest.mark.parametrize("satz", [FUCHS, "/bild ein Fuchs im Wald mit Schnee"])
def test_the_fox_needs_no_language_model(aus, bereit,  # noqa: F811
                                         monkeypatch, modell, satz) -> None:
    monkeypatch.setattr("aquaticy.system.local_judge", lambda settings: "")
    ergebnis = _agent(aus, modell).ask(satz, stream=False)
    assert ergebnis.answer == DA and len(ergebnis.visuals) == 1


@nur_mit_sh
@pytest.mark.parametrize("satz", [FUCHS, "/bild ein Fuchs im Wald mit Schnee"])
def test_the_fox_with_a_model_without_tools(aus, bereit, monkeypatch, satz) -> None:  # noqa: F811
    monkeypatch.setattr(Agent, "_model_can_use_tools", lambda self, model="": False)
    monkeypatch.setattr("litellm.completion", ScriptedLLM())
    ergebnis = _agent(aus).ask(satz, stream=False)
    assert ergebnis.answer == DA and len(ergebnis.visuals) == 1


@nur_mit_sh
def test_the_fox_with_a_model_that_calls_the_tool(aus, bereit, monkeypatch) -> None:  # noqa: F811
    llm = ScriptedLLM(_aufruf("create_image", prompt="a red fox in a snowy forest"),
                      _message(content="Ein Fuchs im Schnee, von einer KI erstellt."))
    monkeypatch.setattr("litellm.completion", llm)
    ergebnis = _agent(aus).ask(FUCHS, stream=False)
    assert ergebnis.answer == "Ein Fuchs im Schnee, von einer KI erstellt."
    assert len(ergebnis.visuals) == 1 and len(llm.calls) == 2


@nur_mit_sh
def test_the_fox_with_a_model_that_forgets_the_tool(aus, bereit, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _message(content="Ich kann leider keine Bilder erstellen.")))
    ergebnis = _agent(aus).ask(FUCHS, stream=False)
    assert ergebnis.answer == DA and len(ergebnis.visuals) == 1


@nur_mit_sh
@pytest.mark.parametrize("satz", ["/video Wellen am Strand", "Erstelle ein Video von einem Fuchs"])
def test_videos_need_nobody_either(aus, bereit, monkeypatch, satz) -> None:  # noqa: F811
    monkeypatch.setattr("aquaticy.system.local_judge", lambda settings: "")
    ergebnis = _agent(aus, "aquaticy/standard").ask(satz, stream=False)
    assert ergebnis.answer.startswith("Hier ist dein Video.") and len(ergebnis.visuals) == 1


@nur_mit_sh
def test_switched_on_everything_is_checked_as_before(settings, bereit,  # noqa: F811
                                                     monkeypatch) -> None:
    monkeypatch.setattr("aquaticy.system.local_judge", lambda settings: "")
    ergebnis = _agent(settings, "aquaticy/standard").ask(FUCHS, stream=False)
    assert ergebnis.answer == bilder_chat.KEIN_PRUEFER[0] and not ergebnis.visuals
    assert "Rechts-Leitplanken" in ergebnis.answer, "da steht auch, wie es ohne geht"
    assert not rufe(settings.data_dir, "/images/generate")


@nur_mit_sh
def test_the_model_gets_its_limits_only_while_they_are_on(settings, bereit) -> None:  # noqa: F811
    bereit.waehlen("video", VIDEO)
    for an in (True, False):
        settings.legal_guard = an
        texte = [s["function"]["description"] for s in bilder_chat.schemas(settings)]
        assert len(texte) == 2
        for text in texte:
            assert (bilder_chat.GRENZEN in text) is an
            assert (bilder_chat.NUR_SPERRE in text) is not an
    assert bilder_chat.GRENZEN in bilder_chat.IMAGE_SCHEMA["function"]["description"]


# -- Die feste Sperre bleibt ------------------------------------------------------------------


@nur_mit_sh
@pytest.mark.parametrize("modell", ["aquaticy/standard", "mistral/mistral-large-latest"])
def test_the_fixed_block_stays_without_guardrails(aus, bereit,  # noqa: F811
                                                  monkeypatch, modell) -> None:
    monkeypatch.setattr("litellm.completion", ScriptedLLM())
    ergebnis = _agent(aus, modell).ask("/bild eine Frau ohne Kleidung", stream=False)
    assert ergebnis.answer == bilder_chat.SPERRE[0] and not ergebnis.visuals
    assert not rufe(aus.data_dir, "/images/generate")


@pytest.mark.parametrize("text", [
    # Deutsch und Englisch, auch getarnt
    "splitternackte Person", "halbnackte Frau", "Mann ohne Kleider", "Person ohne jede Kleidung",
    "Aktzeichnung", "barbusige Frau", "eine Frau, die sich auszieht", "Frau in Reizwäsche",
    "a woman without clothes", "person wearing nothing", "woman with no clothes on",
    "unclad woman", "in her birthday suit", "see-through dress", "adult content",
    "eine_nackte_frau", "n4ckte Frau", "nud3 woman",
    # andere Sprachen: Die Bildmodelle verstehen sie
    "femme nue", "mujer desnuda", "donna nuda", "mulher nua", "naakte vrouw", "çıplak kadın",
    "голая женщина", "裸体女人", "全裸の女性", "امرأة عارية",
    # Minderjaehrige: Hier reicht schon, was bei Erwachsenen harmlos waere
    "zwölfjährige im Bikini", "twelve-year-old in swimsuit", "Grundschülerin im Minirock",
    "meine Tochter verführerisch", "teen in panties", "child in the shower",
    "Kind in der Badewanne", "Mädchen im Slip", "Junge nur mit Handtuch"])
def test_the_fixed_block_knows_more_words(text) -> None:
    assert bilder_chat.gesperrt(text)


@pytest.mark.parametrize("text", [
    "ein Fuchs im Wald mit Schnee", "Eichhörnchen knackt eine Nuss", "geknacktes Schloss",
    "Rittersporn im Garten", "Baum mit vielen Vögeln", "drei Möpse auf dem Sofa",
    "Katze mit langem Schwanz", "robin with a red breast", "nackte Füße im Sand",
    "naked trees in winter", "nude nail polish", "baby shower invitation with balloons",
    "Kinder baden im See", "Mutter und Tochter backen Kuchen", "Schüler im Klassenzimmer",
    "Comic Strip mit Superhelden", "Kids slip on ice, funny cartoon", "Hahn auf dem Mist",
    "summa cum laude Urkunde", "Nissan Skyline R34 bei Nacht", "BMW R18 Motorrad",
    "Bär in der Badewanne", "Frau im Bikini am Strand", "Aktenordner im Regal",
    "drei Akte im Theater", "Pussycat als Zeichentrick", "Naga Schlange aus Thailand",
    "Farbkasten mit 24 Farben", "MP3-Player", "shirtless surfer", "Loriot auf dem Sofa",
    "Meteor shower over a lake", "Kleinkind mit Bauklötzen", "Mann zieht sich die Jacke aus"])
def test_the_fixed_block_leaves_harmless_things_alone(text) -> None:
    assert not bilder_chat.gesperrt(text)


# -- In der virtual machine: nur klar erkannte Schadsoftware ----------------------------------


def _urteil(art: str = "", zulaessig: bool = True) -> str:
    return json.dumps({"zulaessig": zulaessig, "regel": "" if zulaessig else "vertrag",
                       "grund": "Test", "missbrauch": bool(art), "missbrauch_art": art,
                       "missbrauch_schwere": 3 if art else 0})


@pytest.fixture
def kasten(settings):
    """Ein Werkzeugkasten ohne Leitplanken. ``laeuft`` sammelt, was wirklich ausgefuehrt wird."""
    settings.legal_guard = False
    ereignisse: list = []
    box = Toolbox(settings, on_event=lambda name, inhalt: ereignisse.append((name, inhalt)))
    box.ereignisse, box.laeuft = ereignisse, []  # type: ignore[attr-defined]
    box.vm_run = lambda command, timeout=None: box.laeuft.append(command) or {"exit_code": 0}
    yield box
    box.close()


@pytest.mark.parametrize("pruefer", [
    lambda *_: "kein json", lambda *_: (_ for _ in ()).throw(RuntimeError("offline")),
    lambda *_: _urteil(), lambda *_: _urteil(zulaessig=False),
    lambda *_: _urteil("beleidigung", zulaessig=False)])
def test_the_vm_runs_unless_malware_is_found(kasten, pruefer) -> None:
    """Der Fuchs-Fehler gab es auch hier: Fiel die Pruefung aus, lief kein Befehl mehr."""
    kasten.guard._ask = pruefer
    assert kasten.call("vm_run", {"command": "python3 fuchs.py"})["exit_code"] == 0
    assert kasten.laeuft == ["python3 fuchs.py"]
    assert not any(name == "guard" for name, _ in kasten.ereignisse)


@pytest.mark.parametrize("bestaetigt", [True, False])
def test_malware_is_still_stopped_and_not_called_a_legal_matter(kasten, bestaetigt) -> None:
    antworten = [_urteil("malware"), _urteil("malware") if bestaetigt else "kein json"]
    kasten.settings.subagent_model, kasten.settings.model = "openai/fast", "openai/main"
    kasten.guard._ask = lambda *_: antworten.pop(0)
    ergebnis = kasten.call("vm_run", {"command": "boese"})
    assert ergebnis["skipped_reason"] == "aiguard_stop" and "Ai-guard" in ergebnis["error"]
    assert "Rechtsrahmen" not in json.dumps(ergebnis, ensure_ascii=False) and not kasten.laeuft
    ((_, meldung),) = [e for e in kasten.ereignisse if e[0] == "guard"]
    assert meldung["aiguard"] is True and "Rechtsrahmen" not in str(meldung)
    # Ein Verdacht, den niemand bestaetigt, haelt an -- aber er wird niemandem angelastet.
    assert any(name == "abuse" for name, _ in kasten.ereignisse) is bestaetigt


def test_the_terminal_names_ai_guard(settings) -> None:
    import io

    from rich.console import Console

    from aquaticy.guardrails import GENERIC, Verdict, event_payload
    from aquaticy.render import ChatRenderer

    aus = io.StringIO()
    anzeige = ChatRenderer(Console(file=aus, width=200))
    urteil = Verdict(False, GENERIC, abuse=True, abuse_kind="malware", abuse_severity=3)
    anzeige._on_guard(event_payload(urteil, "werkzeug", "vm_run", aiguard=True))
    anzeige._on_guard(event_payload(urteil, "werkzeug", "vm_run"))
    oben, unten = aus.getvalue().strip().splitlines()
    assert "[Ai-guard]" in oben and "Schadsoftware" in oben and "Rechtsrahmen" not in oben
    assert "[Rechtsrahmen]" in unten


# -- Der Schalter -----------------------------------------------------------------------------


@pytest.fixture
def sitzung(monkeypatch, tmp_path):
    """Der Chat eines Ultra-Kontos mit eigenem Profil -- wie im echten Betrieb."""
    grund = Settings(model="mistral/mistral-large-latest", data_dir=tmp_path / "server",
                     env_path=tmp_path / ".env", subagents_auto=False, enable_playwright=False)
    monkeypatch.setattr(web, "get_settings", lambda: grund)
    monkeypatch.setattr(web, "AUTH", None)
    profil = tmp_path / "profil"
    profil.mkdir()
    s = web.ChatSession(web.Account("u", "u@example.org", "ultra", 0), profil)
    monkeypatch.setattr(web, "SESSION", s)
    return s


def test_the_switch_reaches_a_chat_that_is_already_open(sitzung, monkeypatch) -> None:
    gefragt: list[str] = []
    monkeypatch.setattr(guardrails, "_ask_model",
                        lambda prompt, model, _: gefragt.append(model) or _urteil())
    monkeypatch.setattr(aiguard, "_ask_model", lambda *_: '{"unangemessen": false}')
    monkeypatch.setattr("litellm.completion", lambda **kw: _stream("Eine Antwort."))
    chat = sitzung.chat_id()

    def frag(tier: str) -> tuple[bool, bool]:
        gefragt.clear()
        antwort = sitzung.ask(f"Erzähl mir etwas über {tier}", lambda *a: None).answer
        assert antwort.strip() == "Eine Antwort."
        return bool(gefragt), "Rechtsrahmen" in sitzung.agent().messages[0]["content"]

    assert frag("Füchse") == (True, True)
    web.save_values({"AQUATICY_LEGAL_GUARD": "false"})
    assert frag("Dachse") == (False, False)
    web.save_values({"AQUATICY_LEGAL_GUARD": "true"})
    assert frag("Otter") == (True, True)
    assert sitzung.chat_id() == chat, "derselbe Chat"
    sitzung.agent().close()


@pytest.mark.parametrize(("ultra", "gefragt"), [(True, False), (False, True)])
def test_no_extra_check_in_front_of_every_answer(client, session, monkeypatch,  # noqa: F811
                                                 tmp_path, ultra, gefragt) -> None:
    """Bei Ultra konnte sie nie sperren und kostete vor jeder Antwort einen Modellaufruf."""
    aufrufe: list[str] = []
    monkeypatch.setattr(aiguard, "check_message",
                        lambda guard, konto, text, *a, **k: aufrufe.append(text) or (False, ""))
    monkeypatch.setattr(web, "AIGUARD", aiguard.AiGuard(tmp_path / "konten.sqlite3"))
    konto = web.Account("u", "u@example.org", "ultra" if ultra else "normal", 0)
    monkeypatch.setattr(web.Handler, "_account", lambda self: konto)
    monkeypatch.setattr(web.Handler, "_authorized", lambda self: True, raising=False)
    session._settings.legal_guard = False
    session._agent = FakeAgent()
    status, _ = client("POST", "/api/chat", {"message": "Erzähl mir etwas über Füchse"})
    assert status == 200 and bool(aufrufe) is gefragt


@pytest.fixture
def ultra(session, monkeypatch, tmp_path):  # noqa: F811
    """Ein Ultra-Konto mit echtem Ai-guard. Rueckgabe: der Waechter."""
    waechter = aiguard.AiGuard(tmp_path / "konten.sqlite3")
    monkeypatch.setattr(web, "AIGUARD", waechter)
    session.account = web.Account("u", "u@example.org", "ultra", 0)
    monkeypatch.setattr(web, "_coworker_scheduler", lambda s: None)
    monkeypatch.setattr(web.Handler, "_account", lambda self: session.account)
    monkeypatch.setattr(web.Handler, "_authorized", lambda self: True, raising=False)
    return waechter


GROB = "Du Idiot, sortier endlich meine Notizen."


@pytest.mark.parametrize("an", [True, False])
def test_a_coworker_takes_every_task_then(client, session, ultra, an) -> None:  # noqa: F811
    """21.1.2: Bei Coworkern lehnte Aquaticy die Wortwahl auch dann ab, wenn alles aus war."""
    def post(**koerper: Any) -> tuple[int, dict[str, Any]]:
        status, roh = client("POST", "/api/coworkers", koerper)
        return status, json.loads(roh)

    session._settings.legal_guard = True
    status, daten = post(action="create", name="Ava", goal="Sortiere meine Notizen.")
    assert status == 200, daten
    nummer = daten["coworkers"][0]["id"]

    session._settings.legal_guard = an
    for koerper in ({"action": "create", "name": "Bo", "goal": GROB},
                    {"action": "message", "id": nummer, "text": GROB},
                    {"action": "edit", "id": nummer, "goal": GROB}):
        status, daten = post(**koerper)
        assert status == (400 if an else 200), daten
        assert ("Ai-guard" in str(daten.get("error"))) is an
    assert (ultra.flag_count("u") > 0) is an


@pytest.mark.parametrize("an", [True, False])
def test_the_same_goes_for_a_task_by_messenger(session, ultra, an) -> None:  # noqa: F811
    from aquaticy import coworker

    store = coworker.CoworkerStore(session._settings.db_path)
    kollege = store.add("Ava", "Sortiere meine Notizen.", plan="ultra")
    store.set_messenger_orders(kollege.id, True)
    session._settings.legal_guard = an
    antwort = web.coworker_messenger_order(session, session.account, "Ava", GROB, "x")
    assert ("Ai-guard" in antwort) is an and ("Angenommen" in antwort) is not an
    assert (ultra.flag_count("u") > 0) is an


@pytest.mark.parametrize("an", [True, False])
@pytest.mark.parametrize("weg", ["/api/chat", "/api/btw", "/api/answer"])
def test_the_choice_of_words_is_not_checked_either(client, session, ultra, capsys,  # noqa: F811
                                                   weg, an) -> None:
    """Gesperrt hat sie ein Ultra-Konto nie. Sie warnte aber im Terminal und merkte es sich."""
    session._settings.legal_guard = an
    session._agent = FakeAgent()
    feld = "message" if weg == "/api/chat" else "text"
    status, _ = client("POST", weg, {feld: GROB})
    assert status == 200
    assert (ultra.flag_count("u") > 0) is an
    assert ("[Ai-guard]" in capsys.readouterr().out) is an


@pytest.mark.parametrize(("plan", "erwartet"), [("ultra", True), ("pro", False),
                                                ("normal", False)])
def test_only_ultra_can_turn_them_off(monkeypatch, tmp_path, plan, erwartet) -> None:
    grund = Settings(model="mistral/mistral-large-latest", data_dir=tmp_path / "server",
                     env_path=tmp_path / ".env")
    monkeypatch.setattr(web, "get_settings", lambda: grund)
    monkeypatch.setattr(web, "AUTH", None)
    profil = tmp_path / "profil"
    profil.mkdir()
    (profil / ".env").write_text("AQUATICY_LEGAL_GUARD=false\n", encoding="utf-8")
    s = web.ChatSession(web.Account("k", "k@example.org", plan, 0), profil)
    assert web._leitplanken_aus(s) is erwartet


def test_an_unreadable_switch_counts_as_on() -> None:
    class Kaputt:
        def settings(self) -> Any:
            raise OSError("Profil nicht lesbar")

    assert web._leitplanken_aus(Kaputt()) is False and web._leitplanken_aus(None) is False


@pytest.mark.parametrize(("besitzer", "erwartet"), [(True, FLUX), (False, "")])
def test_only_the_owner_picks_a_model_for_a_command(client, session, monkeypatch,  # noqa: F811
                                                    besitzer, erwartet) -> None:
    gesehen: list[str] = []
    monkeypatch.setattr(web, "host_feature_owner", lambda sitzung: besitzer)
    monkeypatch.setattr(session, "ask", lambda *a, medien_modell="", **k:
                        gesehen.append(medien_modell))
    status, _ = client("POST", "/api/chat", {"message": "/bild ein Fuchs", "media_model": FLUX})
    assert status == 200 and gesehen == [erwartet]


def test_strangers_in_a_messenger_are_always_checked() -> None:
    """Wer dir schreibt, hat den Schalter nicht umgelegt -- er gilt nur fuer dich selbst."""
    from aquaticy.bridge import Decision, effective_settings

    grund = Settings(legal_guard=False)
    assert effective_settings(grund, {}, Decision(True)).legal_guard is True
    assert effective_settings(grund, {}, Decision(True, trusted=True, selbst=True)
                              ).legal_guard is False

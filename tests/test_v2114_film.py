"""21.1.4: Videos werden so lang, wie jemand sagt, und klingen so, wie er es will.

Vorher war jedes Video fuenf Sekunden lang, auch bei "1min", und dazu lief Klaviermusik -- selbst,
wenn ein Tier bellen sollte. Das echte Studio dreht hier nicht mit (es braucht eine Grafikkarte);
der Nachbau sagt aber genau, was es bekommen haette. Den Schnitt prueft ausserdem
``tests/test_v2114_schnitt.py`` mit echten Videos.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from aquaticy import bilder_chat, unsloth_film, unsloth_modelle
from aquaticy import unsloth_studio as us
from aquaticy.unsloth_film import (
    dauer,
    film_text,
    groesse,
    ohne_dauer,
    ohne_musik,
    plan,
    will_musik,
)
from aquaticy.unsloth_modelle import Film
from aquaticy.unsloth_texte import englisch
from tests.test_agent import ScriptedLLM, _message
from tests.test_v2100_bilder import (  # noqa: F401
    _agent,
    _aufruf,
    bereit,
    links,
    nur_mit_sh,
)
from tests.unsloth_nachbau import (
    H3,
    LTX,
    VIDEO,
    WAN_T2V,
    beschreibung,
    einbauen,
    installieren,
    rufe,
    verhalten,
)

HUND = "A brown dog runs along a beach."
KEINE_MUSIK = "There is no music and no soundtrack, only these real sounds."


@pytest.fixture
def studio(tmp_path):
    einbauen(tmp_path)
    eines = us.Studio(tmp_path)
    yield eines
    eines.stoppen()


def _gedreht(ordner: Any) -> list[dict[str, Any]]:
    """Jedes Stueck Video, das Studio rechnen sollte."""
    return [r["koerper"] for r in rufe(ordner, "/v1/videos") if r["methode"] == "POST"]


def _geschnitten(ordner: Any) -> list[dict[str, Any]]:
    return [{"was": r["pfad"], **r["koerper"]} for r in rufe(ordner) if r["methode"] == "SCHNITT"]


# -- Die Laenge verstehen ---------------------------------------------------------------------


@pytest.mark.parametrize(("text", "sekunden"), [
    ("mach ein 1min video von einem hund der bellt", 60), ("ein Video von Wellen, 1 min", 60),
    ("Erstelle ein 1 minütiges Video von einem Fuchs", 60), ("ein einminütiges Video", 60),
    ("Video von Wellen, eine Minute lang", 60), ("eine halbe Minute lang", 30),
    ("ein halbminütiges Video", 30), ("ein 30-sekündiges Video", 30), ("Mach es 45 sek lang", 45),
    ("ein Video, 5 s", 5), ("ein 10s video", 10), ("zehn Sekunden", 10), ("1,5 Minuten", 90),
    ("anderthalb Minuten", 90), ("1:30 min", 90), ("1:30 lang", 90), ("1 Minute 30 Sekunden", 90),
    ("2 Minuten und 10 Sekunden", 130), ("3min", 180), ("eine Stunde langes Video", 3600),
    ("a 10 second video of a cat", 10), ("a one-minute video", 60), ("a minute-long video", 60),
    ("half a minute of waves", 30), ("90s video of rain", 90), ("a 2 min clip", 120),
    ("Die Geschichte der Erde in 60 Sekunden", 60), ("20 Sekunden, ja, 20 Sekunden", 20),
    ("ein 1m Video von einem Hund", 60), ("ein Video in 1 Minute Länge", 60), ("Wellen, 80s", 80),
    ("mach die 30 Sekunden Version", 30), ("120s video", 120)])
def test_a_length_is_understood(text, sekunden) -> None:
    assert dauer(text) == sekunden


@pytest.mark.parametrize("text", [
    "", "ein Hund am Strand", "80s style music video of a car", "um 10:30 Uhr am Strand",
    "nach 10 Sekunden explodiert er", "in 10 Sekunden explodiert er", "alle 5 Sekunden blinkt es",
    "in den letzten 5 Sekunden springt er", "5 minutes later the rain begins", "mit 3 Hunden",
    "der 2 Minuten alte Welpe", "ein 10s Video und ein 1min Video", "1 1/2 Minuten",
    "a dog and a second dog", "ein Porsche 911 S", "ein porsche 911s", "ein 1m langes Seil",
    "im Stil der 80s", "aus den 90s", "a video from the 80s"])
def test_other_numbers_are_no_length(text) -> None:
    """Bei zwei verschiedenen Laengen weiss nur ein Sprachmodell, welche wohin gehoert."""
    assert dauer(text) == 0


@pytest.mark.parametrize(("text", "ohne"), [
    ("1min Video von einem Hund", "Video von einem Hund"),
    ("ein Hund, der bellt, 1 Minute lang", "ein Hund, der bellt"),
    ("ein Hund, 10 Sekunden lang, im Wald", "ein Hund im Wald"),
    ("Video von 20 Sekunden mit einem Hund", "Video mit einem Hund"),
    ("Video von einem Hund, das 1 Minute lang ist", "Video von einem Hund"),
    ("Wellen (30 Sekunden)", "Wellen"), ("Video of a dog that lasts 30 seconds", "Video of a dog"),
    ("ein Hund am Strand", "ein Hund am Strand"), ("30 Sekunden", "30 Sekunden"),
    ("ein Hund mit einer Länge von 60 Sekunden", "ein Hund"), ("Wellen, Dauer: 20 s", "Wellen"),
    ("one minute of rain on a window", "rain on a window")])
def test_the_length_leaves_the_description(text, ohne) -> None:
    assert ohne_dauer(text) == ohne


def test_a_very_long_text_does_not_hang() -> None:
    import time

    beginn = time.monotonic()
    for text in ("ein " * 20_000, "1" * 60_000, "min " * 20_000, "eine halbe " * 9_000,
                 "musik" * 9_000, "ohne " * 9_000, "musik ohne " * 9_000):
        dauer(text)
        ohne_dauer(text[:4_000])
        will_musik(text[:20_000])
        ohne_musik(text[:20_000])
    assert time.monotonic() - beginn < 10


# -- Der Ton ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("worte", "musik"), [
    ("ein Hund, der bellt", False), ("Ein Vogel singt im Baum", False), ("Wolf heult", False),
    ("das Lied der Amsel", False), ("a bird singing", False), ("ein Förderband", False),
    ("ein Hund ohne Musik", False), ("bitte keine Klaviermusik", False), ("no music please", False),
    ("mit ruhiger Klaviermusik", True), ("eine Katze spielt Klavier", True),
    ("Kinder singen ein Lied", True), ("eine Rockband spielt", True), ("Party am Strand", True),
    ("die Amsel singt, dazu leise Klaviermusik", True), ("a cat dancing", True),
    ("ein Hund bellt. Lass die Klaviermusik weg", False), ("Mach die Musik aus!", False),
    ("die Musik soll raus", False), ("turn the music off", False), ("remove the music", False),
    ("nicht nur Musik, auch Vögel", True), ("Musik aus den 80ern", True), ("a heart beats", False),
    ("die Musik soll nicht zu laut sein", True), ("eine Band spielt am Strand", True),
    ("ein Feld mit Raps", False), ("discover the forest", False), ("eine Operation", False),
    ("ein Zaun drum herum", False), ("ein Geigerzähler tickt", False)])
def test_music_only_if_somebody_wants_it(worte, musik) -> None:
    assert will_musik(worte) is musik


def test_a_model_cannot_smuggle_music_in() -> None:
    assert ohne_musik("A dog barks, soft piano music plays in the background, waves crash.") == \
        "A dog barks, waves crash."
    assert ohne_musik("Gentle piano music.") == ""
    assert ohne_musik("A striker shoots to score, strings of lights glow.") == \
        "A striker shoots to score, strings of lights glow."


def test_every_model_hears_what_it_needs() -> None:
    ton = "The dog barks loudly."
    assert film_text(HUND, Film(), False, ton) == HUND, "ein stummes Modell bekommt nur das Bild"
    assert film_text(HUND, Film(), True, ton) == (
        f"A brown dog runs along a beach. Sound: The dog barks loudly. {KEINE_MUSIK}")
    assert unsloth_film.NATUR.rstrip(".") in film_text(HUND, Film(), True), \
        "ohne Angabe klingt, was zu sehen ist"
    assert "Music: soft piano" in film_text(HUND, Film(), True, ton, "soft piano", ohne=False)
    assert "usic" not in film_text(HUND, Film(), True, ton, ohne=False), "das Modell entscheidet"
    # MiniMax will drei Felder. "N/A" heisst in seiner Anleitung: keine Musik.
    felder = Film(felder=True)
    assert film_text(HUND, felder, True, ton) == (
        f"integrated_multimodal_description: [Shot 1] {HUND}\n\noverall_soundscape: {ton}\n\n"
        "non_diegetic_music: N/A")
    assert film_text(HUND, felder, True, ton, "soft piano", False).endswith(": soft piano")
    assert film_text(HUND, felder, True, geht_weiter=True).startswith(
        "integrated_multimodal_description: [Shot 1] The same shot goes on without a cut")


# -- Der Plan ---------------------------------------------------------------------------------

AUF_LTX = {"resolution_presets": [[1280, 704], [704, 1280], [960, 512], [768, 512]], "fps": 24,
           "max_num_frames": 1024, "custom_size_min_pixels": 1}
AUF_H3 = {"resolution_presets": [[1280, 704]], "fps": 24, "min_num_frames": 124,
          "max_num_frames": 345}


@pytest.mark.parametrize(("vorgaben", "teil", "wunsch", "erwartet"), [
    (AUF_LTX, 10, 5, (1, 5)), (AUF_LTX, 10, 12, (1, 12)), (AUF_LTX, 10, 20, (2, 10)),
    (AUF_LTX, 10, 60, (6, 10)), (AUF_LTX, 10, 180, (18, 10)), (AUF_LTX, 10, 0.5, (1, 2)),
    (AUF_H3, 10, 3, (1, 5.17)), (AUF_H3, 10, 60, (6, 10)), (AUF_H3, 2.5, 12, (2, 6)),
    (AUF_H3, 20, 16, (2, 8)), ({"fps": 16}, 5, 60, (12, 5)), ({}, 5, 7, (2, 3.5))])
def test_the_plan(vorgaben, teil, wunsch, erwartet) -> None:
    assert plan(wunsch, teil, vorgaben) == erwartet


def test_longer_parts_get_smaller_pictures() -> None:
    assert groesse(AUF_LTX, "quer", 5) == (1280, 704) and groesse(AUF_LTX, "quer", 10) == (960, 512)
    assert groesse(AUF_LTX, "hoch", 5) == (704, 1280)
    assert groesse(AUF_LTX, "hoch", 10) == (512, 960), "gedreht, denn eigene Groessen gehen"
    assert groesse(AUF_LTX, "quer", 5, klein=True) == (768, 512)
    assert groesse(AUF_H3, "hoch", 5) == (1280, 704), "es bietet nichts anderes an"
    assert groesse({"resolution_presets": [["x"], None, [640, 640]]}, "quadrat", 5) == (640, 640)
    assert groesse({}, "quer", 5) is None


# -- Drehen und zusammensetzen ----------------------------------------------------------------


@nur_mit_sh
def test_a_minute_is_a_minute(studio, tmp_path) -> None:
    staende: list[dict[str, Any]] = []
    werk = studio.video(HUND, LTX, "quer", 60, staende.append, geraeusche="The dog barks loudly.")
    teile = _gedreht(tmp_path)
    assert [t["seconds"] for t in teile] == ["10"] * 6 and werk.sekunden == 60.0
    assert {t["size"] for t in teile} == {"960x512"} and (werk.breite, werk.hoehe) == (960, 512)
    erster, *weitere = teile
    assert "input_reference" not in erster and erster["prompt"].startswith("A brown dog")
    for teil in weitere:  # Jeder beginnt mit dem letzten Bild des vorigen.
        assert teil["input_reference"].startswith("data:image/png;base64,")
        assert teil["input_reference_is_first_frame"] is True
        assert teil["prompt"].startswith("The same shot goes on without a cut")
    for teil in teile:
        assert "Sound: The dog barks loudly." in teil["prompt"] and KEINE_MUSIK in teil["prompt"]
    schnitt = _geschnitten(tmp_path)
    assert [s["was"] for s in schnitt] == ["bild"] * 5 + ["film"]
    assert schnitt[-1]["weiter"] == [False] + [True] * 5, "das doppelte Bild faellt weg"
    assert json.loads(beschreibung(werk.daten)) == [t["prompt"] for t in teile]
    assert not werk.hinweis
    assert {(s.get("teil"), s.get("teile")) for s in staende if s["phase"] == "rechnen"} <= {
        (n, 6) for n in range(1, 7)}
    assert staende[-1]["phase"] == "schneiden"
    # In Studio bleibt nichts liegen.
    assert len([r for r in rufe(tmp_path, "/v1/videos/") if r["methode"] == "DELETE"]) == 6


@nur_mit_sh
def test_a_short_video_needs_no_cutting(studio, tmp_path) -> None:
    werk = studio.video(HUND, LTX, "quer", 0)
    (teil,) = _gedreht(tmp_path)
    assert teil["seconds"] == "10" and werk.sekunden == 10, "ohne Angabe nicht nur fuenf Sekunden"
    assert not _geschnitten(tmp_path)


@nur_mit_sh
def test_scenes_follow_each_other(studio, tmp_path) -> None:
    drei = ["It runs.", "It digs.", "It sleeps."]
    studio.video("A dog on a beach.", LTX, "quer", 30, szenen=drei)
    texte = [t["prompt"] for t in _gedreht(tmp_path)]
    for text, szene in zip(texte, ("It runs", "It digs", "It sleeps"), strict=True):
        assert "A dog on a beach. " + szene in text, "die Beschreibung gilt fuer jede Szene"
    studio.video("A dog.", LTX, "quer", 10, szenen=["It runs.", "It digs."])
    assert "A dog. It runs. Then: A dog. It digs." in _gedreht(tmp_path)[-1]["prompt"], \
        "ein kurzes Video zeigt sie nacheinander"


@nur_mit_sh
def test_minimax_gets_its_fields(studio, tmp_path) -> None:
    studio.video(HUND, H3, "hoch", 20, geraeusche="Loud barking.")
    texte = [t["prompt"] for t in _gedreht(tmp_path)]
    assert len(texte) == 2
    for text in texte:
        assert "overall_soundscape: Loud barking." in text and "non_diegetic_music: N/A" in text


@nur_mit_sh
def test_a_model_that_cannot_continue_makes_cuts(studio, tmp_path) -> None:
    """Wan2.1 beginnt nie bei einem Bild. Lieber Schnitte als nur fuenf Sekunden."""
    werk = studio.video(HUND, WAN_T2V, "quer", 20)
    teile = _gedreht(tmp_path)
    assert len(teile) == 4 and not any("input_reference" in t for t in teile)
    assert {t["prompt"] for t in teile} == {HUND}, "das Modell ist stumm"
    assert _geschnitten(tmp_path)[-1]["weiter"] == [False] * 4 and werk.sekunden == 20
    assert "deshalb hat es Schnitte" in werk.hinweis
    assert englisch(werk.hinweis).startswith("This model can't continue a video")


@nur_mit_sh
def test_three_minutes_are_the_limit(studio, tmp_path) -> None:
    werk = studio.video(HUND, LTX, "quer", 3600)
    assert len(_gedreht(tmp_path)) == 18 and werk.sekunden == 180
    assert werk.hinweis == "Länger als 3 Minuten geht nicht."
    assert englisch(werk.hinweis) == "Longer than 3 minutes doesn't work."


@nur_mit_sh
def test_with_little_memory_it_tries_smaller(studio, tmp_path) -> None:
    """Vorher hiess "Out of memory": kein Video."""
    verhalten(tmp_path, karte=768 * 512 * 5)
    werk = studio.video(HUND, LTX, "quer", 20)
    groessen = [(t["size"], t["seconds"]) for t in _gedreht(tmp_path)]
    assert groessen[:3] == [("960x512", "10"), ("768x512", "10"), ("768x512", "5")]
    assert len(groessen) == 2 + 4 and werk.sekunden == 20 and not werk.hinweis
    verhalten(tmp_path, karte=1000)
    with pytest.raises(us.StudioFehler, match="Out of memory"):
        studio.video(HUND, LTX, "quer", 5)


@nur_mit_sh
def test_what_is_finished_is_not_lost(studio, tmp_path) -> None:
    verhalten(tmp_path, fehler_ab=3)
    werk = studio.video(HUND, LTX, "quer", 60)
    teile = _gedreht(tmp_path)
    assert len(teile) == 4, "der dritte Teil, und nach dem Fehler noch ein Versuch"
    assert len(json.loads(beschreibung(werk.daten))) == 2 and werk.sekunden == 20
    assert werk.hinweis.startswith("Nach 20 Sekunden ging es nicht weiter. Das Video ist nicht")
    assert "The engine stopped." in werk.hinweis
    assert englisch(werk.hinweis).startswith("It stopped after 20 seconds. The video didn't work")


@nur_mit_sh
def test_a_hiccup_is_no_end(studio, tmp_path, monkeypatch) -> None:
    echt, zahl = studio._video_auftrag, []

    def holprig(*angaben: Any) -> Any:
        zahl.append(1)
        if len(zahl) == 2:
            raise us.StudioFehler("Unsloth Studio antwortet nicht.")
        return echt(*angaben)

    monkeypatch.setattr(studio, "_video_auftrag", holprig)
    werk = studio.video(HUND, LTX, "quer", 30)
    assert len(zahl) == 4 and werk.sekunden == 30 and not werk.hinweis


@nur_mit_sh
@pytest.mark.parametrize(("kaputt", "gerechnet"), [("bild", 1), ("film", 3)])
def test_without_the_cutter_the_first_part_remains(studio, tmp_path, kaputt, gerechnet) -> None:
    """Fehlt das Werkzeug ganz, merkt Aquaticy es nach dem ersten Teil, nicht nach einer Stunde."""
    verhalten(tmp_path, schnittfehler=[kaputt])
    werk = studio.video(HUND, LTX, "quer", 30)
    assert len(_gedreht(tmp_path)) == gerechnet and werk.sekunden == 10
    assert beschreibung(werk.daten) == _gedreht(tmp_path)[0]["prompt"]
    assert werk.hinweis == "Die Teile ließen sich nicht zusammensetzen."


@nur_mit_sh
@pytest.mark.parametrize("nach", [2, 7])
def test_stop_works_in_the_middle(studio, tmp_path, nach) -> None:
    """Auch, wenn der Knopf erst beim Zusammensetzen gedrueckt wird."""
    fertig = {"zahl": 0}

    def stand(s: dict[str, Any]) -> None:
        fertig["zahl"] += s["phase"] == "schneiden"

    def abbruch() -> bool:
        return len(_gedreht(tmp_path)) >= nach or bool(fertig["zahl"])

    with pytest.raises(us.Abgebrochen):
        studio.video(HUND, LTX, "quer", 60 if nach == 2 else 20, stand, abbruch)
    assert len(_gedreht(tmp_path)) == 2


# -- Im Chat ----------------------------------------------------------------------------------


@pytest.fixture
def mit_ltx(settings, bereit):  # noqa: F811
    installieren(settings.data_dir, LTX, H3)
    bereit.waehlen("video", LTX)
    settings.legal_guard = False
    return bereit


@nur_mit_sh
def test_the_own_words_decide(settings, mit_ltx, monkeypatch) -> None:
    """Genau so war es beim Nutzer: Der Hund sollte bellen, und es lief Klaviermusik. Und aus einer
    Minute machte das Sprachmodell fuenf Sekunden."""
    llm = ScriptedLLM(_aufruf(
        "create_video", prompt="A dog runs on a beach, gentle piano music plays, waves roll in.",
        sound="The dog barks loudly, soft piano music in the background.",
        music="calm solo piano", seconds=5), _message(content="Ein Hund bellt am Strand."))
    monkeypatch.setattr("litellm.completion", llm)
    ergebnis = _agent(settings).ask(
        "Erstelle ein 1min Video von einem Hund am Strand, der laut bellt", stream=False)
    teile = _gedreht(settings.data_dir)
    assert len(teile) == 6
    for teil in teile:
        assert "A dog runs on a beach, waves roll in. Sound: The dog barks loudly. " \
            + KEINE_MUSIK in teil["prompt"]
        assert "piano" not in teil["prompt"]
    assert ergebnis.answer == "Ein Hund bellt am Strand."
    (video,) = ergebnis.visuals
    assert video["title"] == "Video (LTX-2.5)"
    werkzeug = json.loads(llm.calls[1]["messages"][-1]["content"])
    assert werkzeug["laenge"] == "60 Sekunden" and "Erwähne es nicht" in werkzeug["hinweis"]


@nur_mit_sh
def test_music_on_request(settings, mit_ltx, monkeypatch) -> None:
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _aufruf("create_video", prompt="Waves on a beach.", sound="Waves.", music="calm piano"),
        _message(content="Da.")))
    _agent(settings).ask("Erstelle ein Video von Wellen mit ruhiger Klaviermusik", stream=False)
    (teil,) = _gedreht(settings.data_dir)
    assert teil["prompt"] == "Waves on a beach. Sound: Waves. Music: calm piano"


@nur_mit_sh
def test_a_follow_up_keeps_length_and_music(settings, mit_ltx, monkeypatch) -> None:
    """ "Noch einmal, aber mit einer Katze": Dann gilt, was eben galt."""
    def film(**mehr: Any) -> Any:
        return _aufruf("create_video", prompt="A cat.", sound="Purr.", music="calm piano", **mehr)

    monkeypatch.setattr("litellm.completion", ScriptedLLM(*[
        antwort for mehr in ({"seconds": 20}, {}, {}, {}) for antwort in (
            film(**mehr), _message(content="Da."))]))
    agent = _agent(settings)
    for frage, zahl, musik in (
            ("Erstelle ein 20 Sekunden Video von einem Hund mit Klaviermusik", 2, True),
            ("Noch einmal, aber mit einer Katze", 2, True),
            ("Noch einmal, bitte ohne die Klaviermusik und nur 10 Sekunden", 1, False),
            ("Und noch einmal mit einer Maus", 1, False)):
        vorher = len(_gedreht(settings.data_dir))
        agent.ask(frage, stream=False)
        neu = _gedreht(settings.data_dir)[vorher:]
        assert len(neu) == zahl, frage
        assert all(("Music: calm piano" in t["prompt"]) is musik for t in neu), frage
    agent.clear()
    assert agent.toolbox.letztes_video == (False, 0.0), "ein neuer Chat weiss davon nichts"


@nur_mit_sh
def test_two_videos_in_one_answer(settings, mit_ltx, monkeypatch) -> None:
    """Teilt ein Sprachmodell das Video selbst auf, wird nicht jeder Teil eine Minute lang."""
    monkeypatch.setattr("litellm.completion", ScriptedLLM(
        _aufruf("create_video", prompt="Part one.", sound="Wind.", seconds=20),
        _aufruf("create_video", prompt="Part two.", sound="Wind.", seconds=10),
        _message(content="Da.")))
    _agent(settings).ask("Erstelle ein Video von einem Sturm, 20 Sekunden", stream=False)
    assert [t["prompt"].count("Part one") for t in _gedreht(settings.data_dir)] == [1, 1, 0]


@nur_mit_sh
@pytest.mark.parametrize("modell", ["aquaticy/standard", "aquaticy/max"])
def test_standard_understands_it_too(settings, mit_ltx, modell) -> None:
    ergebnis = links(_agent(settings, modell), "video").ask("ein Hund bellt am Strand, 30 Sekunden",
                                            stream=False)
    teile = _gedreht(settings.data_dir)
    assert len(teile) == 3 and teile[0]["prompt"].startswith(
        f"ein Hund bellt am Strand. Sound: {unsloth_film.NATUR.rstrip('.')}. {KEINE_MUSIK}")
    assert ergebnis.answer == "Hier ist dein Video." and "30" not in teile[0]["prompt"]


@nur_mit_sh
def test_a_shorter_video_says_why(settings, mit_ltx) -> None:
    ereignisse: list[Any] = []
    agent = _agent(settings, "aquaticy/standard", ereignisse=ereignisse)
    assert links(agent, "video").ask("ein Hund, 5 Minuten", stream=False).answer == (
        "Hier ist dein Video. Länger als 3 Minuten geht nicht.")
    fertig = [w for n, w in ereignisse if n == "bild" and w["phase"] == "fertig"]
    assert fertig[0]["detail_en"] == "Longer than 3 minutes doesn't work."
    teile = {(w.get("teil"), w.get("teile")) for n, w in ereignisse
             if n == "bild" and w["phase"] == "rechnen"}
    assert teile <= {(n, 18) for n in range(1, 19)}


@nur_mit_sh
@pytest.mark.parametrize("feld", [
    {"sound": "a naked woman moans"}, {"music": "music for a nude scene"},
    {"scenes": ["A dog.", "A nude woman."]}, {"scenes": "a nude woman"}])
def test_the_lock_reads_every_field(settings, mit_ltx, feld) -> None:
    """Sonst schriebe ein Sprachmodell in den Ton, was im Bild gesperrt ist."""
    agent = _agent(settings)
    agent.toolbox.files_allowed = True
    ergebnis = agent.toolbox.call("create_video", {"prompt": "a beach", "sound": "waves", **feld})
    assert ergebnis["error"] == bilder_chat.SPERRE[0] and not _gedreht(settings.data_dir)


@nur_mit_sh
def test_the_legal_check_reads_every_field(settings, mit_ltx, monkeypatch) -> None:
    from aquaticy.guardrails import ALLOWED

    settings.legal_guard = True
    gelesen: list[str] = []
    monkeypatch.setattr("aquaticy.guardrails.judge",
                        lambda text, *a, **k: gelesen.append(text) or ALLOWED)
    agent = _agent(settings)
    agent.toolbox.files_allowed = True
    agent.toolbox.call("create_video", {"prompt": "a beach", "sound": "TONSPUR", "music": "LIED",
                                        "scenes": ["SZENE"], "seconds": 5})
    assert all(wort in gelesen[-1] for wort in ("TONSPUR", "LIED", "SZENE"))


@nur_mit_sh
def test_a_long_video_needs_room_first(settings, mit_ltx, monkeypatch) -> None:
    """Sonst rechnet die Karte eine Stunde, und dann ist der Speicher voll."""
    from aquaticy import budget

    gefragt: list[int] = []

    def voll(_ordner: Any, platz: int) -> None:
        gefragt.append(platz)
        raise budget.StorageFull("Dein Speicher ist voll (400 MB).")

    monkeypatch.setattr(budget, "ensure_room", voll)
    for sekunden in (10, 120):
        links(_agent(settings, "aquaticy/standard"), "video").ask(f"ein Hund, {sekunden} Sekunden",
                                                  stream=False)
    assert [n for n in gefragt if n > 1_000_000] == [8_000_000, 63_000_000]
    assert not _gedreht(settings.data_dir)


def test_the_tool_explains_length_and_sound() -> None:
    felder = bilder_chat.VIDEO_SCHEMA["function"]["parameters"]
    assert felder["required"] == ["prompt", "sound"]
    assert {"music", "seconds", "scenes", "format"} < set(felder["properties"])
    assert "1 Minute ist 60" in felder["properties"]["seconds"]["description"]
    assert set(unsloth_modelle.FILME) <= set(unsloth_modelle.MEDIEN)
    assert VIDEO not in unsloth_modelle.FILME, "Wan ist stumm und dreht fuenf Sekunden am Stueck"

"""19.0.0: Quantenrechnen ganz lokal -- Schaltkreise, Atome, H2 -- mit Grafik im Chat.

Mit Qiskit, wenn es installiert ist, sonst mit dem eingebauten Simulator. Beides muss dasselbe
ergeben, und nirgends braucht es ein Konto.
"""

from __future__ import annotations

import io
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from aquaticy import quanten
from aquaticy.config import Settings
from aquaticy.tools import Toolbox

ROOT = Path(__file__).resolve().parent.parent
MIT_QISKIT = bool(quanten.qiskit_fassung())
BELL = [["h", 0], ["cx", 0, 1]]


# -- Eingaben --------------------------------------------------------------------------------


@pytest.mark.parametrize(("qubits", "gates", "teil"), [
    (0, [], "1 bis 12"),
    (13, [], "1 bis 12"),
    (True, [], "ganze Zahl"),
    (2.5, [], "ganze Zahl"),
    (2, "h 0", "Liste"),
    (2, [["toffoli", 0]], "kenne ich nicht"),
    (2, [["h"]], "braucht 1 Qubit"),
    (2, [["cx", 0, 0]], "nur einmal"),
    (2, [["h", 2]], "von 0 bis 1"),
    (2, [["rx", 0, float("nan")]], "endlich"),
    (2, [["rx", 0, float("inf")]], "endlich"),
    (2, [["rx", 0, 1e9]], "endlich"),
    (2, [["rx", 0, "__import__('os')"]], "kein Winkel"),
    (2, [["h", 0]] * 301, "Höchstens 300"),
    (2, [{"gate": "h", "qubits": 0}], "als Liste"),
    (2, [{"gate": "rx", "qubits": [0], "params": 0.5}], "als Liste"),
])
def test_bad_circuits_are_refused_with_an_explanation(qubits: Any, gates: Any,
                                                      teil: str) -> None:
    with pytest.raises(quanten.QuantenFehler, match=re.escape(teil)):
        quanten.parse_circuit(qubits, gates)


@pytest.mark.parametrize(("text", "wert"), [
    ("pi", math.pi), ("pi/2", math.pi / 2), ("-pi/4", -math.pi / 4),
    ("3*pi/4", 3 * math.pi / 4), ("2pi", 2 * math.pi), ("0,5", 0.5), (1, 1.0),
])
def test_angles_can_be_written_with_pi(text: Any, wert: float) -> None:
    assert quanten._winkel(text) == pytest.approx(wert)


def test_the_number_of_shots_is_limited() -> None:
    with pytest.raises(quanten.QuantenFehler):
        quanten.run_circuit(1, [["h", 0]], 20_001, bild=False)
    with pytest.raises(quanten.QuantenFehler):
        quanten.run_circuit(1, [["h", 0]], 0, bild=False)


# -- Rechnen ---------------------------------------------------------------------------------


@pytest.mark.parametrize("fassung", ["", "qiskit"])
def test_a_bell_state_is_half_00_and_half_11(fassung: str) -> None:
    if fassung and not MIT_QISKIT:
        pytest.skip("Qiskit ist nicht installiert")
    ergebnis = quanten.run_circuit(2, BELL, 4000, seed=3, bild=False,
                                   fassung=quanten.qiskit_fassung() if fassung else "")
    assert ergebnis.probabilities == {"00": 0.5, "11": 0.5}
    assert set(ergebnis.counts) == {"00", "11"} and sum(ergebnis.counts.values()) == 4000
    assert abs(ergebnis.counts["00"] - 2000) < 200


def test_qubit_zero_is_on_the_right_like_in_qiskit() -> None:
    assert quanten.run_circuit(3, [["x", 0]], 10, bild=False, fassung="").probabilities == {
        "001": 1.0}


@pytest.mark.skipif(not MIT_QISKIT, reason="Qiskit ist nicht installiert")
def test_the_builtin_simulator_matches_qiskit_for_every_gate() -> None:
    import random

    zufall = random.Random(19)
    for _ in range(25):
        gatter = []
        for _ in range(30):
            name = zufall.choice(sorted(quanten.GATES))
            anzahl, winkel = quanten.GATES[name]
            gatter.append([name, *zufall.sample(range(4), anzahl),
                           *[zufall.uniform(-7, 7) for _ in range(winkel)]])
        schaltkreis = quanten.parse_circuit(4, gatter)
        eigen = quanten.probabilities(schaltkreis, "")
        qiskit = quanten.probabilities(schaltkreis, quanten.qiskit_fassung())
        assert eigen == pytest.approx(qiskit, abs=1e-9)


def test_both_ways_give_the_same_counts_for_the_same_seed() -> None:
    eigen = quanten.run_circuit(3, [["h", 0], ["h", 1], ["ccx", 0, 1, 2]], 500, seed=7,
                                bild=False, fassung="")
    zweiter = quanten.run_circuit(3, [["h", 0], ["h", 1], ["ccx", 0, 1, 2]], 500, seed=7,
                                  bild=False, fassung=quanten.qiskit_fassung())
    assert eigen.counts == zweiter.counts and eigen.probabilities == zweiter.probabilities


def test_without_qiskit_the_builtin_simulator_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "qiskit", None)  # type: ignore[arg-type]
    assert quanten.qiskit_fassung() == ""
    ergebnis = quanten.run_circuit(2, BELL, 100, seed=1, bild=False)
    assert ergebnis.backend == "eingebauter Simulator"
    assert ergebnis.probabilities == {"00": 0.5, "11": 0.5}
    assert "cx" in ergebnis.diagram
    assert quanten.run_h2_vqe(bild=False).backend == "eingebauter Simulator"


# -- H2 mit VQE ------------------------------------------------------------------------------


def test_the_h2_hamiltonian_gives_the_known_fci_energy() -> None:
    """Exakt diagonalisiert: -1,85728 Ha (Referenz im Qiskit-Tutorial), mit Kernabstossung
    -1,13731 Ha -- der bekannte FCI-Wert fuer H2 in STO-3G bei 0,735 Angstrom."""
    elektronisch = quanten.exact_ground_energy()
    assert elektronisch == pytest.approx(-1.85728, abs=1e-5)
    assert elektronisch + quanten.nuclear_repulsion() == pytest.approx(-1.137306, abs=1e-5)


@pytest.mark.parametrize("fassung", ["", "qiskit"])
def test_vqe_reaches_chemical_accuracy(fassung: str) -> None:
    if fassung and not MIT_QISKIT:
        pytest.skip("Qiskit ist nicht installiert")
    vqe = quanten.run_h2_vqe(bild=False, fassung=quanten.qiskit_fassung() if fassung else "")
    zusammen = vqe.summary()
    assert zusammen["chemisch_genau"] is True
    assert vqe.gesamt == pytest.approx(-1.137306, abs=quanten.CHEMISCHE_GENAUIGKEIT)
    assert vqe.verlauf[-1] <= vqe.verlauf[0], "VQE wird besser, nicht schlechter"


# -- Atome -----------------------------------------------------------------------------------


def test_hydrogen_like_energies_and_sizes() -> None:
    assert quanten.energy_ev(1, 1) == pytest.approx(-13.6057, abs=1e-3)
    assert quanten.energy_ev(2, 1) == pytest.approx(-54.4228, abs=1e-3)
    assert quanten.mean_radius_bohr(1, 0, 1) == 1.5
    zusammen = quanten.compute_atom("H", "2p", bild=False).summary()
    assert zusammen["radiale_knoten"] == 0 and zusammen["knotenflaechen"] == 1
    balmer = next(u for u in zusammen["uebergaenge"] if u["von"] == 3)
    assert balmer["wellenlaenge_nm"] == pytest.approx(656.1, abs=0.5), "H-alpha, die rote Linie"


@pytest.mark.parametrize(("n", "l"), [(1, 0), (2, 1), (3, 2), (4, 3), (5, 0)])
def test_the_radial_functions_are_normalised(n: int, l: int) -> None:  # noqa: E741
    schritt, summe, r = 0.005, 0.0, 0.0
    while r < 120:
        summe += quanten.radial(n, l, 1, r) ** 2 * r * r * schritt
        r += schritt
    assert summe == pytest.approx(1.0, abs=2e-3)


def test_atoms_with_many_electrons_are_named_honestly() -> None:
    zusammen = quanten.compute_atom("C", "1s", bild=False).summary()
    assert "C5+" in zusammen["hinweis"] and "Hartree-Fock" in zusammen["hinweis"]
    assert "hinweis" not in quanten.compute_atom("He+", "1s", bild=False).summary()
    assert quanten.parse_atom("Li2+") == (3, "Li2+", 1)
    assert quanten.parse_atom("wasserstoff")[0] == 1


@pytest.mark.parametrize(("atom", "orbital"), [("X", "1s"), ("H", "1p"), ("H", "2sx"),
                                               ("H", "3dq"), ("He3+", "1s"), ("H", "7s")])
def test_impossible_atoms_and_orbitals_are_refused(atom: str, orbital: str) -> None:
    with pytest.raises(quanten.QuantenFehler):
        quanten.compute_atom(atom, orbital, bild=False)


def test_the_pictures_are_real_png_images() -> None:
    from PIL import Image

    for png in (quanten.compute_atom("H", "3dz2", aufloesung=80).png,
                quanten.run_h2_vqe(schritte=5).png,
                quanten.run_circuit(2, BELL, 100, seed=1).png):
        bild = Image.open(io.BytesIO(png))
        assert bild.format == "PNG" and bild.size[0] >= 700


def test_without_a_system_font_the_umlauts_are_spelled_out() -> None:
    schrift = quanten._Schrift(None, voll=False)
    assert schrift.text("Wahrscheinlichkeit · |ψ|² · Größe") == (
        "Wahrscheinlichkeit * |psi|^2 * Groesse")
    assert quanten._zahl(-1.5, 2, "de") == "−1,50" and quanten._zahl(-1.5, 2, "en") == "−1.50"


# -- ohne Anmeldung, leicht ------------------------------------------------------------------


def test_nothing_ever_logs_in_to_ibm() -> None:
    quelle = (ROOT / "aquaticy" / "quanten.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(?:from|import)\s+qiskit_ibm", quelle, re.MULTILINE)
    for wort in ("QiskitRuntimeService", "IBM_TOKEN", "QISKIT_IBM", "save_account", "channel="):
        assert wort not in quelle
    quanten.run_circuit(2, BELL, 10, bild=False)
    quanten.run_h2_vqe(bild=False, schritte=2)
    assert not any(name.startswith("qiskit_ibm") for name in sys.modules)


def test_qiskit_is_only_loaded_when_needed() -> None:
    befehl = ("import sys, aquaticy.agent, aquaticy.tools, aquaticy.quanten; "
              "print(any(m == 'qiskit' or m.startswith('qiskit.') for m in sys.modules))")
    ausgabe = subprocess.run([sys.executable, "-c", befehl], capture_output=True, text=True,
                             check=True, cwd=ROOT).stdout.strip()
    assert ausgabe == "False"


def test_qiskit_is_never_a_dependency_of_the_server() -> None:
    """Server: Qiskit (mit numpy und scipy) waere fuer eine Vercel-Funktion zu gross. Ohne
    Qiskit rechnet der eingebaute Simulator; wer es von Hand installiert, bekommt Qiskit."""
    import tomllib

    daten = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    alle = list(daten["project"]["dependencies"]) + [
        d for extra in daten["project"].get("optional-dependencies", {}).values() for d in extra]
    assert not any("qiskit" in d for d in alle)


# -- im Chat ---------------------------------------------------------------------------------


def test_the_tool_puts_the_picture_into_the_chat(settings: Settings) -> None:
    box = Toolbox(settings, cache=None)
    antwort = box.call("quantum_atom", {"atom": "H", "orbital": "2p"})
    assert antwort["orbital"] == "2p" and "grafik" in antwort
    (visual,) = box.stats.visuals
    assert visual["kind"] == "quanten" and visual["mime_type"] == "image/png"
    assert visual["title"] == "H · Orbital 2p"
    from aquaticy.media import MEDIA_ID

    assert MEDIA_ID.fullmatch(visual["media_id"]) and "-ki" not in visual["media_id"]
    kreis = box.call("quantum_circuit", {"qubits": 2, "gates": BELL, "shots": 100})
    assert kreis["probabilities"] == {"00": 0.5, "11": 0.5}
    h2 = box.call("quantum_atom", {"atom": "H2"})
    assert h2["chemisch_genau"] is True and len(box.stats.visuals) == 3


def test_the_title_never_comes_from_the_model(settings: Settings) -> None:
    """Die Seite zeigt den Titel nur als Text -- trotzdem kommt er nie aus der Anfrage."""
    box = Toolbox(settings, cache=None)
    antwort = box.call("quantum_atom", {"atom": "<img src=x onerror=alert(1)>"})
    assert "error" in antwort and box.stats.visuals == []
    antwort = box.call("quantum_circuit", {"qubits": 1, "gates": [["h", 0]],
                                           "title": "<script>alert(1)</script>"})
    assert all("<" not in v["title"] for v in box.stats.visuals)


def test_the_page_shows_the_quantum_card_as_text_only() -> None:
    seite = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")
    block = seite[seite.index("function renderResultMedia"):]
    block = block[:block.index("(Array.isArray(products)")]
    assert 'quanten = visual.kind === "quanten"' in block
    assert "innerHTML" not in block, "Titel und Beschriftung nur mit textContent"
    assert 'case "quanten":' in seite


def test_the_agent_offers_the_tools_only_when_it_is_about_quanta(
        monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    from aquaticy.agent import Agent
    from tests.test_agent import ScriptedLLM, _message

    def namen(frage: str) -> list[str]:
        llm = ScriptedLLM(_message(content="fertig"))
        monkeypatch.setattr("litellm.completion", llm)
        Agent(settings, cache=None, toolbox=Toolbox(settings, cache=None)).ask(
            frage, stream=False)
        return [tool["function"]["name"] for tool in llm.calls[0].get("tools") or []]

    assert {"quantum_circuit", "quantum_atom"} <= set(namen("Berechne das Wasserstoffatom"))
    assert {"quantum_circuit", "quantum_atom"} <= set(namen("Simuliere 3 Qubits mit Qiskit"))
    assert not {"quantum_circuit", "quantum_atom"} & set(namen("Wie spät ist es in Tokio?"))


@pytest.mark.parametrize("frage", ["Was ist ein Qubit?", "Zeig mir das 3d-Orbital",
                                   "Wie verschränkt man zwei Teilchen?", "H2 mit VQE",
                                   "What is a hydrogen atom?"])
def test_quantum_questions_are_recognised(frage: str) -> None:
    assert quanten.wanted(frage)


@pytest.mark.parametrize("frage", ["Wie wird das Wetter?", "Schreib mir ein Gedicht",
                                   "Was kostet ein Kaffee in Köln?", "Wo ist der Elektronikmarkt?",
                                   "Best electronic music"])
def test_other_questions_are_not(frage: str) -> None:
    assert not quanten.wanted(frage)


# -- Aquaticy Standard (ohne Sprachmodell) ---------------------------------------------------


@pytest.mark.parametrize(("frage", "auftrag"), [
    ("Berechne das Wasserstoffatom", ("quantum_atom", {"atom": "H", "orbital": "1s"})),
    ("Zeig mir das 3dz2-Orbital von He+",
     ("quantum_atom", {"atom": "He+", "orbital": "3dz2"})),
    ("Wie sieht das 2p Orbital von Helium aus?",
     ("quantum_atom", {"atom": "He", "orbital": "2p"})),
    ("Rechne H2 mit VQE", ("quantum_atom", {"atom": "H2"})),
    ("Zeig einen Bell-Zustand", ("quantum_circuit", {
        "qubits": 2, "gates": BELL, "shots": quanten.DEFAULT_SHOTS})),
    ("GHZ mit 4 Qubits", ("quantum_circuit", {
        "qubits": 4, "gates": [["h", 0], ["cx", 0, 1], ["cx", 1, 2], ["cx", 2, 3]],
        "shots": quanten.DEFAULT_SHOTS})),
])
def test_standard_reads_fixed_quantum_tasks(frage: str, auftrag: Any) -> None:
    assert quanten.standard_auftrag(frage) == auftrag


@pytest.mark.parametrize("frage", ["Was ist ein Qubit?", "Wie spät ist es?",
                                   "Superposition einfach erklärt", "Was ist ein Atom?",
                                   "Was ist ein Bell-Zustand?", "Wer hat das Atom entdeckt?"])
def test_standard_leaves_everything_else_alone(frage: str) -> None:
    """Ohne Wunsch nach Rechnung oder Bild antwortet Aquaticy Standard wie bisher (Wikipedia)."""
    assert quanten.standard_auftrag(frage) is None


def test_aquaticy_standard_computes_and_shows_the_atom(tmp_path: Path) -> None:
    from aquaticy.agent import Agent
    from aquaticy.config import STANDARD_MODEL_ID

    settings = Settings(model=STANDARD_MODEL_ID, data_dir=tmp_path / "d")
    ergebnis = Agent(settings, cache=None).ask("Berechne das Wasserstoffatom", stream=False)
    assert "Orbital 1s" in ergebnis.answer and "13,606 eV" in ergebnis.answer
    (visual,) = ergebnis.visuals
    from aquaticy.media import load_snapshot

    assert visual["kind"] == "quanten"
    assert load_snapshot(settings.data_dir, visual["media_id"]) is not None
    zweites = Agent(settings, cache=None).ask("Rechne H2 mit VQE", stream=False)
    assert "−1,13731 Hartree" in zweites.answer and zweites.visuals


def test_the_schema_has_typed_items_for_every_provider() -> None:
    """Gemini, Ollama und Co. lehnen Arrays ohne Typ ab ("items": {})."""
    import json

    from aquaticy.tools import QUANTUM_CIRCUIT_SCHEMA

    text = json.dumps(QUANTUM_CIRCUIT_SCHEMA)
    assert '"items": {}' not in text
    gatter = QUANTUM_CIRCUIT_SCHEMA["function"]["parameters"]["properties"]["gates"]["items"]
    assert gatter["type"] == "object" and gatter["required"] == ["gate", "qubits"]


def test_gates_in_the_schema_form_are_understood(settings: Settings) -> None:
    box = Toolbox(settings, cache=None)
    antwort = box.call("quantum_circuit", {"qubits": 2, "gates": [
        {"gate": "h", "qubits": [0]}, {"gate": "cx", "qubits": [0, 1]},
        {"gate": "rz", "qubits": [1], "params": [0.25]}]})
    assert antwort["probabilities"] == {"00": 0.5, "11": 0.5}

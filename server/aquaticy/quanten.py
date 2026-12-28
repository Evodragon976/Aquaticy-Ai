"""Quantenrechnen ganz lokal: Schaltkreise, Atom-Orbitale und H2 -- mit Qiskit oder ohne (19.0.0).

Was hier laeuft:

* **Schaltkreise** mit bis zu 12 Qubits. Ist Qiskit installiert (``pip install
  "aquaticy[quantum]"``), rechnet ``qiskit.quantum_info.Statevector`` den Zustand aus und
  Qiskit zeichnet den Schaltkreis. Sonst rechnet ein kleiner eingebauter Simulator dasselbe.
  Gleiche Grenzen, gleiche Gatter, gleiche Ergebnisse -- egal, was installiert ist.
* **Atome**: Orbitale wasserstoffaehnlicher Atome (ein Elektron: H, He+, Li2+, ...) exakt
  aus der Schroedinger-Gleichung, als Bild der Aufenthaltswahrscheinlichkeit, dazu die
  Energieniveaus. Fuer Atome mit mehreren Elektronen braeuchte es Naeherungen (Hartree-Fock,
  DFT) -- das sagt das Ergebnis ehrlich.
* **H2-Molekuel** mit VQE (Variational Quantum Eigensolver): der Hamilton-Operator mit zwei
  Qubits aus dem Qiskit-Tutorial (STO-3G, 0,735 Angstrom, Parity-Abbildung), gerechnet mit
  dem ``StatevectorEstimator`` von Qiskit oder dem eingebauten Simulator.

**Ohne Anmeldung.** Alles laeuft auf diesem Rechner. Es gibt keinen Zugang zu IBM Quantum,
kein Token, kein Konto: ``qiskit_ibm_runtime`` wird nie geladen.

Qiskit und numpy werden erst geladen, wenn sie gebraucht werden (``Leicht bleiben``).
"""

from __future__ import annotations

import cmath
import io
import math
import random
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

MAX_QUBITS = 12
MAX_GATES = 300
MAX_SHOTS = 20_000
DEFAULT_SHOTS = 1024
MAX_PARAM = 1000.0
#: So viele Zustaende kommen ins Ergebnis und ins Bild (die wahrscheinlichsten).
TOP_STATES = 16

#: Gatter -> (Zahl der Qubits, Zahl der Winkel). Namen wie in Qiskit.
GATES: dict[str, tuple[int, int]] = {
    "id": (1, 0), "h": (1, 0), "x": (1, 0), "y": (1, 0), "z": (1, 0), "s": (1, 0),
    "sdg": (1, 0), "t": (1, 0), "tdg": (1, 0), "sx": (1, 0),
    "rx": (1, 1), "ry": (1, 1), "rz": (1, 1), "p": (1, 1),
    "cx": (2, 0), "cy": (2, 0), "cz": (2, 0), "swap": (2, 0),
    "crx": (2, 1), "cry": (2, 1), "crz": (2, 1), "cp": (2, 1),
    "ccx": (3, 0),
}

HARTREE_EV = 27.211386245988
RYDBERG_EV = HARTREE_EV / 2
BOHR_ANGSTROM = 0.529177210903
HC_EV_NM = 1239.841984

#: H2 bei 0,735 Angstrom, STO-3G, Parity-Abbildung mit Zwei-Qubit-Reduktion. Die Werte stehen
#: so im Qiskit-Tutorial "VQE simulation with noise" (qiskit-algorithms, Referenz -1,85728 Ha).
#: Exakt diagonalisiert plus Kernabstossung: -1,13731 Ha, der bekannte FCI-Wert (STO-3G).
H2_ABSTAND = 0.735
H2_TERME: tuple[tuple[str, float], ...] = (
    ("II", -1.052373245772859),
    ("IZ", 0.39793742484318045),
    ("ZI", -0.39793742484318045),
    ("ZZ", -0.01128010425623538),
    ("XX", 0.18093119978423156),
)
#: 1 kcal/mol: die "chemische Genauigkeit" (etwa 1,6 mHa).
CHEMISCHE_GENAUIGKEIT = 0.0016

ELEMENTE = (
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si", "P", "S",
    "Cl", "Ar", "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Ga",
    "Ge", "As", "Se", "Br", "Kr",
)
L_BUCHSTABE = "spdf"

#: Reelle Orbitale: Name -> (m, Ebene). m < 0 ist der Sinus-Teil.
ORBITAL_FORMEN: dict[str, tuple[int, str]] = {
    "": (0, "xz"), "z": (0, "xz"), "x": (1, "xz"), "y": (-1, "yz"),
    "z2": (0, "xz"), "xz": (1, "xz"), "yz": (-1, "yz"), "x2-y2": (2, "xy"), "xy": (-2, "xy"),
    "z3": (0, "xz"), "xz2": (1, "xz"), "yz2": (-1, "yz"),
}


#: Klingt die Frage nach Quanten, Atomen oder Qiskit? Dann bietet der Agent die Werkzeuge an.
#: 19.0.1: "quant" traf auch Quantität/quantity, "atom" auch Atomkraft und Atommüll.
QUANTEN_RE = re.compile(
    r"quant(?:en|um)|qubit|qiskit|atom(?:e|s|en)?\b|orbital|wasserstoff|hydrogen"
    # 20.2.5: ohne "elektronische Rechnung"; "GHZ" nur gross -- "3 GHz" sind Gigahertz.
    r"|elektron(?!i[ks])|electron(?!ic)|molek[üu]l|molecul"
    r"|\bh2\b|h₂|\bvqe\b|superposition|verschr[aä]nk|entangl|bell[- ]?zustand|bell state"
    r"|\b(?-i:GHZ)\b|\bghz[- ]?(?:zustand|state)"
    r"|grover|hadamard|schr[oö]e?dinger|energieniveau|energy level|spektrallinie"
    r"|spectral line|balmer|lyman", re.IGNORECASE)


def wanted(text: str) -> bool:
    """Geht es um Quanten? (Nur die eigenen Worte des Nutzers pruefen.)"""
    return bool(QUANTEN_RE.search(str(text or "")[:4000]))


class QuantenFehler(ValueError):
    """Eine Eingabe, die sich nicht rechnen laesst -- die Meldung erklaert es."""


# -- Qiskit (optional) -----------------------------------------------------------------------


def qiskit_fassung() -> str:
    """Die installierte Qiskit-Fassung -- "" ohne Qiskit."""
    try:
        import qiskit
    except ImportError:
        return ""
    return str(getattr(qiskit, "__version__", "") or "")


def backend_name(fassung: str, lang: str = "de") -> str:
    if fassung:
        return f"Qiskit {fassung}"
    return "built-in simulator" if str(lang).lower().startswith("en") else "eingebauter Simulator"


# -- Eingaben --------------------------------------------------------------------------------

_PI = re.compile(r"^\s*(-)?\s*(\d+(?:\.\d+)?)?\s*\*?\s*(pi|π)\s*(?:/\s*(\d+(?:\.\d+)?))?\s*$",
                 re.IGNORECASE)


def _winkel(wert: Any) -> float:
    """Ein Winkel im Bogenmass: Zahl oder "pi", "pi/2", "-3*pi/4"."""
    if isinstance(wert, bool):
        raise QuantenFehler("Ein Winkel muss eine Zahl sein.")
    if isinstance(wert, (int, float)):
        zahl = float(wert)
    else:
        text = str(wert or "").strip()
        treffer = _PI.fullmatch(text)
        if treffer:
            faktor = float(treffer.group(2) or 1.0)
            teiler = float(treffer.group(4) or 1.0)
            if teiler == 0:
                raise QuantenFehler("Durch 0 teilen geht nicht.")
            zahl = (-1 if treffer.group(1) else 1) * faktor * math.pi / teiler
        else:
            try:
                zahl = float(text.replace(",", "."))
            except ValueError as exc:
                raise QuantenFehler(f"„{text[:20]}“ ist kein Winkel.") from exc
    if not math.isfinite(zahl) or abs(zahl) > MAX_PARAM:
        raise QuantenFehler(f"Ein Winkel muss endlich sein und darf höchstens {MAX_PARAM:g} "
                            "betragen.")
    return zahl


@dataclass(frozen=True)
class Gatter:
    name: str
    qubits: tuple[int, ...]
    winkel: tuple[float, ...] = ()


@dataclass
class Schaltkreis:
    qubits: int
    gatter: list[Gatter] = field(default_factory=list)


def _ganze_zahl(wert: Any, was: str) -> int:
    if isinstance(wert, bool) or not isinstance(wert, (int, float, str)):
        raise QuantenFehler(f"{was} muss eine ganze Zahl sein.")
    try:
        zahl = float(wert)
    except ValueError as exc:
        raise QuantenFehler(f"{was} muss eine ganze Zahl sein.") from exc
    if not math.isfinite(zahl) or zahl != int(zahl):
        raise QuantenFehler(f"{was} muss eine ganze Zahl sein.")
    return int(zahl)


def parse_circuit(qubits: Any, gates: Any) -> Schaltkreis:
    """Prueft einen Schaltkreis aus der Anfrage des Modells -- streng, mit festen Grenzen.

    Ein Gatter ist eine Liste: Name, Qubits, Winkel. Beispiele: ``["h", 0]``,
    ``["cx", 0, 1]``, ``["rx", 0, "pi/2"]``, ``["crz", 0, 1, 0.5]``.

    Raises:
        QuantenFehler: mit einer Erklaerung, was nicht passt.
    """
    n = _ganze_zahl(qubits, "Die Zahl der Qubits")
    if not 1 <= n <= MAX_QUBITS:
        raise QuantenFehler(f"Es gehen 1 bis {MAX_QUBITS} Qubits.")
    if not isinstance(gates, list):
        raise QuantenFehler("Die Gatter kommen als Liste.")
    if len(gates) > MAX_GATES:
        raise QuantenFehler(f"Höchstens {MAX_GATES} Gatter.")
    schaltkreis = Schaltkreis(n)
    for nummer, roh in enumerate(gates, 1):
        if isinstance(roh, dict):
            ziele = roh.get("qubits", [])
            winkel_roh = roh.get("params", [roh["theta"]] if "theta" in roh else [])
            if not isinstance(ziele, list) or not isinstance(winkel_roh, list):
                raise QuantenFehler(f"Gatter {nummer}: Qubits und Winkel kommen als Liste.")
            roh = [roh.get("gate") or roh.get("name"), *ziele, *winkel_roh]
        if not isinstance(roh, list) or not roh:
            raise QuantenFehler(f"Gatter {nummer}: Erwartet wird eine Liste wie [\"h\", 0].")
        name = str(roh[0] or "").strip().lower()
        if name not in GATES:
            raise QuantenFehler(f"Gatter {nummer}: „{name[:12]}“ kenne ich nicht. Erlaubt: "
                                + ", ".join(sorted(GATES)) + ".")
        anzahl, winkel = GATES[name]
        if len(roh) != 1 + anzahl + winkel:
            raise QuantenFehler(f"Gatter {nummer} ({name}) braucht {anzahl} Qubit(s)"
                                + (f" und {winkel} Winkel" if winkel else "") + ".")
        ziele = tuple(_ganze_zahl(q, f"Gatter {nummer}: Ein Qubit") for q in roh[1:1 + anzahl])
        if any(not 0 <= q < n for q in ziele):
            raise QuantenFehler(f"Gatter {nummer}: Qubits gehen von 0 bis {n - 1}.")
        if len(set(ziele)) != len(ziele):
            raise QuantenFehler(f"Gatter {nummer}: Ein Qubit darf nur einmal vorkommen.")
        schaltkreis.gatter.append(
            Gatter(name, ziele, tuple(_winkel(w) for w in roh[1 + anzahl:])))
    return schaltkreis


# -- eingebauter Simulator -------------------------------------------------------------------

Matrix = tuple[complex, complex, complex, complex]


def _matrix(name: str, winkel: Sequence[float]) -> Matrix:
    """Die 2x2-Matrix eines Gatters (zeilenweise) -- wie in Qiskit definiert."""
    w = winkel[0] if winkel else 0.0
    c, s = math.cos(w / 2), math.sin(w / 2)
    wurzel = 1 / math.sqrt(2)
    tabelle: dict[str, Matrix] = {
        "id": (1, 0, 0, 1), "x": (0, 1, 1, 0), "y": (0, -1j, 1j, 0), "z": (1, 0, 0, -1),
        "h": (wurzel, wurzel, wurzel, -wurzel), "s": (1, 0, 0, 1j), "sdg": (1, 0, 0, -1j),
        "t": (1, 0, 0, cmath.exp(1j * math.pi / 4)), "tdg": (1, 0, 0, cmath.exp(-1j * math.pi / 4)),
        "sx": ((1 + 1j) / 2, (1 - 1j) / 2, (1 - 1j) / 2, (1 + 1j) / 2),
        "rx": (c, -1j * s, -1j * s, c), "ry": (c, -s, s, c),
        "rz": (cmath.exp(-1j * w / 2), 0, 0, cmath.exp(1j * w / 2)),
        "p": (1, 0, 0, cmath.exp(1j * w)),
    }
    return tabelle[name]


_EINFACH = {"cx": "x", "cy": "y", "cz": "z", "crx": "rx", "cry": "ry", "crz": "rz", "cp": "p",
            "ccx": "x"}


def _anwenden(zustand: list[complex], ziel: int, m: Matrix, maske: int) -> None:
    """Eine 2x2-Matrix auf Qubit *ziel*, nur wo alle Kontroll-Bits (*maske*) gesetzt sind."""
    bit = 1 << ziel
    m00, m01, m10, m11 = m
    for i in range(len(zustand)):
        if i & bit or (i & maske) != maske:
            continue
        j = i | bit
        a, b = zustand[i], zustand[j]
        zustand[i] = m00 * a + m01 * b
        zustand[j] = m10 * a + m11 * b


def simulate(schaltkreis: Schaltkreis) -> list[complex]:
    """Der Zustandsvektor -- Index-Bit q ist Qubit q (wie in Qiskit, Qubit 0 rechts)."""
    zustand = [0j] * (1 << schaltkreis.qubits)
    zustand[0] = 1 + 0j
    for g in schaltkreis.gatter:
        if g.name == "swap":
            a, b = 1 << g.qubits[0], 1 << g.qubits[1]
            for i in range(len(zustand)):
                if i & a and not i & b:
                    j = (i & ~a) | b
                    zustand[i], zustand[j] = zustand[j], zustand[i]
        elif g.name in _EINFACH:
            maske = 0
            for kontrolle in g.qubits[:-1]:
                maske |= 1 << kontrolle
            _anwenden(zustand, g.qubits[-1], _matrix(_EINFACH[g.name], g.winkel), maske)
        else:
            _anwenden(zustand, g.qubits[0], _matrix(g.name, g.winkel), 0)
    return zustand


def _qiskit_circuit(schaltkreis: Schaltkreis) -> Any:
    from qiskit import QuantumCircuit

    qc = QuantumCircuit(schaltkreis.qubits)
    for g in schaltkreis.gatter:
        getattr(qc, g.name)(*g.winkel, *g.qubits)
    return qc


def probabilities(schaltkreis: Schaltkreis, fassung: str) -> list[float]:
    """Die Wahrscheinlichkeit jedes Grundzustands -- mit Qiskit oder dem eigenen Simulator."""
    if fassung:
        from qiskit.quantum_info import Statevector

        werte = Statevector(_qiskit_circuit(schaltkreis)).probabilities()
        return [float(p) for p in werte]
    return [abs(a) ** 2 for a in simulate(schaltkreis)]


def text_diagram(schaltkreis: Schaltkreis, fassung: str) -> str:
    """Der Schaltkreis als Text -- von Qiskit gezeichnet oder eine einfache Liste."""
    if fassung:
        with _ohne_fehler():
            text = str(_qiskit_circuit(schaltkreis).draw(output="text", fold=-1))
            if len(text) <= 4000:
                return text
    zeilen = []
    for g in schaltkreis.gatter[:60]:
        winkel = "(" + ", ".join(f"{w:.4g}" for w in g.winkel) + ")" if g.winkel else ""
        zeilen.append(f"{g.name}{winkel} " + ",".join(f"q{q}" for q in g.qubits))
    if len(schaltkreis.gatter) > 60:
        zeilen.append(f"… und {len(schaltkreis.gatter) - 60} weitere")
    return "\n".join(zeilen) or "(leer)"


class _ohne_fehler:
    """Zeichnen ist Beiwerk: scheitert es, bleibt die einfache Liste."""

    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: object) -> bool:
        return True


def sample(werte: Sequence[float], shots: int, rng: random.Random) -> dict[int, int]:
    """Messungen aus den genauen Wahrscheinlichkeiten -- fuer beide Rechenwege gleich."""
    indizes = [i for i, p in enumerate(werte) if p > 1e-12]
    gewichte = [werte[i] for i in indizes]
    zaehler: dict[int, int] = {}
    for i in rng.choices(indizes, weights=gewichte, k=shots):
        zaehler[i] = zaehler.get(i, 0) + 1
    return zaehler


@dataclass
class CircuitResult:
    backend: str
    qubits: int
    shots: int
    probabilities: dict[str, float]
    counts: dict[str, int]
    diagram: str
    png: bytes = b""

    def summary(self) -> dict[str, Any]:
        return {"backend": self.backend, "qubits": self.qubits, "shots": self.shots,
                "probabilities": self.probabilities, "counts": self.counts,
                "diagram": self.diagram,
                "note": "Bitfolgen wie in Qiskit: Qubit 0 steht rechts."}


def run_circuit(qubits: Any, gates: Any, shots: Any = DEFAULT_SHOTS, *, seed: int | None = None,
                lang: str = "de", bild: bool = True,
                fassung: str | None = None) -> CircuitResult:
    """Rechnet einen Schaltkreis: genaue Wahrscheinlichkeiten, Messungen, Bild."""
    schaltkreis = parse_circuit(qubits, gates)
    anzahl = DEFAULT_SHOTS if shots in (None, "") else _ganze_zahl(shots, "Die Zahl der Messungen")
    if not 1 <= anzahl <= MAX_SHOTS:
        raise QuantenFehler(f"Es gehen 1 bis {MAX_SHOTS} Messungen.")
    fassung = qiskit_fassung() if fassung is None else fassung
    werte = probabilities(schaltkreis, fassung)
    n = schaltkreis.qubits
    oben = sorted(range(len(werte)), key=lambda i: (-werte[i], i))[:TOP_STATES]
    genau = {format(i, f"0{n}b"): round(werte[i], 6) for i in oben if werte[i] > 1e-9}
    gezaehlt = sample(werte, anzahl, random.Random(seed))
    zaehlung = {format(i, f"0{n}b"): k
                for i, k in sorted(gezaehlt.items(), key=lambda e: (-e[1], e[0]))[:TOP_STATES]}
    ergebnis = CircuitResult(backend_name(fassung, lang), n, anzahl, genau, zaehlung,
                             text_diagram(schaltkreis, fassung))
    if bild:
        ergebnis.png = histogram_png(genau, zaehlung, anzahl, ergebnis.backend, lang)
    return ergebnis


# -- Atome -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Orbital:
    n: int
    l: int  # noqa: E741 -- so heisst die Drehimpulsquantenzahl
    m: int
    ebene: str
    name: str


_ORBITAL = re.compile(r"^\s*([1-6])\s*([spdf])\s*([a-z0-9\-]*)\s*$", re.IGNORECASE)
_ATOM = re.compile(r"^\s*([A-Z][a-z]?)\s*(?:(\d*)\s*\+)?\s*$")


def parse_atom(text: Any) -> tuple[int, str, int]:
    """Element oder Ion -> (Kernladung Z, Name, Zahl der Elektronen im Ausgangsstoff).

    "H" -> (1, "H", 1), "He+" -> (2, "He+", 1), "Li2+" -> (3, "Li2+", 1), "C" -> (6, "C", 6).
    """
    roh = str(text or "H").strip()
    namen = {"wasserstoff": "H", "hydrogen": "H", "helium": "He", "lithium": "Li",
             "beryllium": "Be", "bor": "B", "boron": "B", "kohlenstoff": "C", "carbon": "C",
             "stickstoff": "N", "nitrogen": "N", "sauerstoff": "O", "oxygen": "O"}
    roh = namen.get(roh.lower(), roh)
    treffer = _ATOM.fullmatch(roh)
    if not treffer or treffer.group(1) not in ELEMENTE:
        raise QuantenFehler(f"„{roh[:12]}“ kenne ich nicht. Nimm ein Elementsymbol bis Kr "
                            "(z. B. H, He+, Li2+).")
    z = ELEMENTE.index(treffer.group(1)) + 1
    ladung = 0
    if treffer.group(2) is not None:
        ladung = int(treffer.group(2) or 1)
    if not 0 <= ladung < z:
        raise QuantenFehler("So viele Elektronen kann das Atom nicht abgeben.")
    return z, roh, z - ladung


def parse_orbital(text: Any) -> Orbital:
    """"1s", "2p", "2px", "3dz2", "3dxy", "4f" ... -> Quantenzahlen und Bild-Ebene."""
    roh = str(text or "1s").strip().lower().replace("²", "2").replace("_", "")
    treffer = _ORBITAL.fullmatch(roh)
    if not treffer:
        raise QuantenFehler(f"„{roh[:12]}“ ist kein Orbital. Beispiele: 1s, 2p, 3dz2, 4f.")
    n, l = int(treffer.group(1)), L_BUCHSTABE.index(treffer.group(2))  # noqa: E741
    form = treffer.group(3)
    if l >= n:
        raise QuantenFehler(f"Ein {treffer.group(2)}-Orbital gibt es erst ab n = {l + 1}.")
    if l == 0 and form:
        raise QuantenFehler("Ein s-Orbital hat keine Ausrichtung.")
    erlaubt = {0: {""}, 1: {"", "x", "y", "z"},
               2: {"", "z2", "xz", "yz", "x2-y2", "xy"}, 3: {"", "z3", "xz2", "yz2"}}[l]
    if form not in erlaubt:
        raise QuantenFehler(f"Diese Ausrichtung gibt es beim {treffer.group(2)}-Orbital nicht.")
    m, ebene = ORBITAL_FORMEN[form]
    return Orbital(n, l, m, ebene, f"{n}{treffer.group(2)}{form}")


def _laguerre(k: int, alpha: int, x: float) -> float:
    """Zugeordnetes Laguerre-Polynom L_k^alpha(x) (Rekursion)."""
    if k == 0:
        return 1.0
    vorher, jetzt = 1.0, 1.0 + alpha - x
    for i in range(1, k):
        vorher, jetzt = jetzt, ((2 * i + 1 + alpha - x) * jetzt - (i + alpha) * vorher) / (i + 1)
    return jetzt


def _legendre(l: int, m: int, x: float) -> float:  # noqa: E741
    """Zugeordnetes Legendre-Polynom P_l^m(x), m >= 0 (ohne Condon-Shortley-Vorzeichen)."""
    pmm = 1.0
    if m > 0:
        wurzel = math.sqrt(max(0.0, 1 - x * x))
        faktor = 1.0
        for _ in range(m):
            pmm *= faktor * wurzel
            faktor += 2
    if l == m:
        return pmm
    pmm1 = x * (2 * m + 1) * pmm
    if l == m + 1:
        return pmm1
    for ll in range(m + 2, l + 1):
        pmm, pmm1 = pmm1, (x * (2 * ll - 1) * pmm1 - (ll + m - 1) * pmm) / (ll - m)
    return pmm1


def radial(n: int, l: int, z: int, r: float) -> float:  # noqa: E741
    """Normierte Radialfunktion R_nl(r) in atomaren Einheiten (r in Bohr)."""
    rho = 2 * z * r / n
    norm = math.sqrt((2 * z / n) ** 3 * math.factorial(n - l - 1)
                     / (2 * n * math.factorial(n + l)))
    return norm * math.exp(-rho / 2) * rho ** l * _laguerre(n - l - 1, 2 * l + 1, rho)


def wavefunction(orbital: Orbital, z: int, x: float, y: float, zz: float) -> float:
    """Reelle Wellenfunktion (bis auf einen festen Faktor im Winkelteil) am Punkt (x, y, z)."""
    r = math.sqrt(x * x + y * y + zz * zz)
    if r == 0:
        return radial(orbital.n, orbital.l, z, 0.0) if orbital.l == 0 else 0.0
    cos_t = zz / r
    phi = math.atan2(y, x)
    winkel = _legendre(orbital.l, abs(orbital.m), cos_t)
    if orbital.m > 0:
        winkel *= math.cos(orbital.m * phi)
    elif orbital.m < 0:
        winkel *= math.sin(-orbital.m * phi)
    return radial(orbital.n, orbital.l, z, r) * winkel


def energy_ev(z: int, n: int) -> float:
    """Energie eines wasserstoffaehnlichen Niveaus: -13,6 eV * Z^2 / n^2."""
    return -RYDBERG_EV * z * z / (n * n)


def mean_radius_bohr(n: int, l: int, z: int) -> float:  # noqa: E741
    """Mittlerer Abstand vom Kern: <r> = (3 n^2 - l (l+1)) / (2 Z) Bohr."""
    return (3 * n * n - l * (l + 1)) / (2 * z)


def nodes(n: int, l: int) -> tuple[int, int]:  # noqa: E741
    """(radiale Knoten, Knotenflaechen durch den Kern)."""
    return n - l - 1, l


@dataclass
class AtomResult:
    z: int
    atom: str
    elektronen: int
    orbital: Orbital
    png: bytes = b""

    def summary(self) -> dict[str, Any]:
        n, l = self.orbital.n, self.orbital.l  # noqa: E741
        radial_knoten, winkel_knoten = nodes(n, l)
        uebergaenge = []
        for oben, unten, name in ((2, 1, "Lyman-alpha"), (3, 2, "Balmer-alpha (H-alpha)"),
                                  (4, 2, "Balmer-beta")):
            delta = energy_ev(self.z, oben) - energy_ev(self.z, unten)
            uebergaenge.append({"von": oben, "nach": unten, "name": name,
                                "energie_eV": round(delta, 4),
                                "wellenlaenge_nm": round(HC_EV_NM / delta, 2)})
        ergebnis: dict[str, Any] = {
            "atom": self.atom, "kernladung_Z": self.z, "orbital": self.orbital.name,
            "quantenzahlen": {"n": n, "l": l, "m_reell": self.orbital.m},
            "energie_eV": round(energy_ev(self.z, n), 4),
            "energie_Hartree": round(-self.z * self.z / (2 * n * n), 6),
            "ionisierungsenergie_eV": round(-energy_ev(self.z, n), 4),
            "mittlerer_abstand_angstrom": round(mean_radius_bohr(n, l, self.z) * BOHR_ANGSTROM,
                                                4),
            "radiale_knoten": radial_knoten, "knotenflaechen": winkel_knoten,
            "uebergaenge": uebergaenge,
            "methode": "exakte Lösung der Schrödinger-Gleichung (ein Elektron, Kern als Punkt, "
                       "ohne Spin-Bahn und Relativistik)",
            "bild": f"Aufenthaltswahrscheinlichkeit in der {self.orbital.ebene}-Ebene, "
                    "Farbe = Vorzeichen der Wellenfunktion",
        }
        if self.elektronen > 1:
            ion = ELEMENTE[self.z - 1] + (f"{self.z - 1}+" if self.z > 2 else "+")
            ergebnis["hinweis"] = (
                f"{self.atom} hat {self.elektronen} Elektronen. Exakt lösbar ist nur ein "
                f"Elektron: gerechnet ist das wasserstoffähnliche Ion {ion} (Z = {self.z}). "
                "Für mehrere Elektronen braucht es Näherungen wie Hartree-Fock oder DFT.")
        return ergebnis


def compute_atom(atom: Any = "H", orbital: Any = "1s", *, lang: str = "de",
                 bild: bool = True, aufloesung: int = 220) -> AtomResult:
    """Ein wasserstoffaehnliches Atom: Orbital, Energien, Bild."""
    z, name, elektronen = parse_atom(atom)
    orb = parse_orbital(orbital)
    ergebnis = AtomResult(z, name, elektronen, orb)
    if bild:
        ergebnis.png = atom_png(ergebnis, lang, aufloesung)
    return ergebnis


# -- H2 mit VQE ------------------------------------------------------------------------------


def nuclear_repulsion(abstand_angstrom: float = H2_ABSTAND) -> float:
    """Abstossung der beiden Protonen in Hartree (1 / R in Bohr)."""
    return 1.0 / (abstand_angstrom / BOHR_ANGSTROM)


def _pauli(label: str) -> list[list[complex]]:
    """Die 4x4-Matrix eines Pauli-Produkts (Qiskit-Reihenfolge: rechts ist Qubit 0)."""
    einzeln = {"I": ((1, 0), (0, 1)), "X": ((0, 1), (1, 0)), "Z": ((1, 0), (0, -1)),
               "Y": ((0, -1j), (1j, 0))}
    links, rechts = einzeln[label[0]], einzeln[label[1]]
    return [[complex(links[i // 2][j // 2] * rechts[i % 2][j % 2]) for j in range(4)]
            for i in range(4)]


def h2_matrix() -> list[list[complex]]:
    matrix = [[0j] * 4 for _ in range(4)]
    for label, faktor in H2_TERME:
        teil = _pauli(label)
        for i in range(4):
            for j in range(4):
                matrix[i][j] += faktor * teil[i][j]
    return matrix


def exact_ground_energy() -> float:
    """Kleinster Eigenwert des H2-Operators (elektronisch, Hartree) -- ohne numpy.

    Der Operator mischt nur |01> mit |10> und |00> mit |11>: zwei 2x2-Bloecke.
    """
    m = h2_matrix()
    werte = []
    for a, b in ((0, 3), (1, 2)):
        p, q, r = m[a][a].real, m[b][b].real, m[a][b].real
        mitte, halb = (p + q) / 2, math.hypot((p - q) / 2, r)
        werte += [mitte - halb, mitte + halb]
    return min(werte)


def ansatz(theta: float) -> Schaltkreis:
    """X auf Qubit 1, RY(theta) auf Qubit 0, CX(0, 1): cos(t/2)|10> + sin(t/2)|01>."""
    return Schaltkreis(2, [Gatter("x", (1,)), Gatter("ry", (0,), (theta,)),
                           Gatter("cx", (0, 1))])


def _energie_eigen(theta: float) -> float:
    zustand = simulate(ansatz(theta))
    m = h2_matrix()
    return sum((zustand[i].conjugate() * m[i][j] * zustand[j]).real
               for i in range(4) for j in range(4))


def _energie_qiskit() -> Callable[[float], float]:
    from qiskit.primitives import StatevectorEstimator
    from qiskit.quantum_info import SparsePauliOp

    operator = SparsePauliOp.from_list(list(H2_TERME))
    schaetzer = StatevectorEstimator()

    def energie(theta: float) -> float:
        auftrag = schaetzer.run([(_qiskit_circuit(ansatz(theta)), operator)])
        return float(auftrag.result()[0].data.evs)

    return energie


@dataclass
class VqeResult:
    backend: str
    theta: float
    elektronisch: float
    exakt_elektronisch: float
    verlauf: list[float]
    png: bytes = b""

    @property
    def gesamt(self) -> float:
        return self.elektronisch + nuclear_repulsion()

    @property
    def exakt_gesamt(self) -> float:
        return self.exakt_elektronisch + nuclear_repulsion()

    def summary(self) -> dict[str, Any]:
        abweichung = self.gesamt - self.exakt_gesamt
        return {
            "molekuel": "H2", "abstand_angstrom": H2_ABSTAND, "basis": "STO-3G",
            "abbildung": "Parity mit Zwei-Qubit-Reduktion (2 Qubits)",
            "backend": self.backend, "methode": "VQE mit Parameter-Shift-Gradienten",
            "energie_Hartree": round(self.gesamt, 6),
            "energie_eV": round(self.gesamt * HARTREE_EV, 4),
            "exakt_Hartree": round(self.exakt_gesamt, 6),
            "abweichung_mHa": round(abweichung * 1000, 4),
            "chemisch_genau": abs(abweichung) <= CHEMISCHE_GENAUIGKEIT,
            "kernabstossung_Hartree": round(nuclear_repulsion(), 6),
            "theta": round(self.theta, 6), "schritte": len(self.verlauf) - 1,
            "quelle": "Hamilton-Operator aus dem Qiskit-Tutorial „VQE simulation with noise“",
        }


def run_h2_vqe(*, lang: str = "de", bild: bool = True, schritte: int = 40,
               fassung: str | None = None) -> VqeResult:
    """VQE fuer H2: Parameter-Shift-Gradient, gleiche Schritte fuer beide Rechenwege."""
    fassung = qiskit_fassung() if fassung is None else fassung
    energie = _energie_qiskit() if fassung else _energie_eigen
    theta, lernrate = 0.0, 0.5
    verlauf = [energie(theta)]
    for _ in range(max(1, min(int(schritte), 200))):
        gradient = (energie(theta + math.pi / 2) - energie(theta - math.pi / 2)) / 2
        theta -= lernrate * gradient
        verlauf.append(energie(theta))
    ergebnis = VqeResult(backend_name(fassung, lang), theta, verlauf[-1], exact_ground_energy(),
                         verlauf)
    if bild:
        ergebnis.png = vqe_png(ergebnis, lang)
    return ergebnis


# -- Bilder (Pillow) -------------------------------------------------------------------------

_SCHRIFTEN = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "C:\\Windows\\Fonts\\arial.ttf",
)
_ERSATZ = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
                         "ß": "ss", "ψ": "psi", "²": "^2", "Å": "A", "−": "-", "θ": "theta",
                         "·": "*", "…": "..."})

TEXTE = {
    "de": {"wahrscheinlichkeit": "Wahrscheinlichkeit", "zustand": "Zustand (Qubit 0 rechts)",
           "messungen": "Messungen", "genau": "genau", "gemessen": "gemessen",
           "energie": "Energie (Hartree)", "schritt": "VQE-Schritt", "exakt": "exakt",
           "niveaus": "Energieniveaus (eV)", "ebene": "Ebene", "abstand": "Abstand (Å)",
           "orbital": "Orbital", "rechnung": "gerechnet mit"},
    "en": {"wahrscheinlichkeit": "Probability", "zustand": "State (qubit 0 on the right)",
           "messungen": "shots", "genau": "exact", "gemessen": "measured",
           "energie": "Energy (Hartree)", "schritt": "VQE step", "exakt": "exact",
           "niveaus": "Energy levels (eV)", "ebene": "plane", "abstand": "Distance (Å)",
           "orbital": "Orbital", "rechnung": "computed with"},
}


@dataclass
class _Schrift:
    font: Any
    voll: bool

    def text(self, wert: str) -> str:
        return wert if self.voll else wert.translate(_ERSATZ)


def _schrift(groesse: int) -> _Schrift:
    from PIL import ImageFont

    for pfad in _SCHRIFTEN:
        try:
            return _Schrift(ImageFont.truetype(pfad, groesse), True)
        except OSError:
            continue
    return _Schrift(ImageFont.load_default(size=groesse), False)


def _zahl(wert: float, stellen: int, lang: str) -> str:
    """Zahl mit Dezimalkomma auf Deutsch, Punkt auf Englisch; echtes Minuszeichen."""
    text = f"{wert:.{stellen}f}".replace("-", "−")
    return text if str(lang).lower().startswith("en") else text.replace(".", ",")


def _texte(lang: str) -> dict[str, str]:
    return TEXTE["en" if str(lang).lower().startswith("en") else "de"]


def _png(bild: Any) -> bytes:
    puffer = io.BytesIO()
    bild.save(puffer, format="PNG", optimize=True)
    return puffer.getvalue()


HINTERGRUND = (250, 251, 253)
TINTE = (32, 38, 52)
LEISE = (120, 128, 145)
BLAU = (52, 110, 220)
ORANGE = (235, 130, 40)


def histogram_png(genau: dict[str, float], gezaehlt: dict[str, int], shots: int,
                  backend: str, lang: str = "de") -> bytes:
    """Balken: genaue Wahrscheinlichkeit und gemessener Anteil je Zustand."""
    from PIL import Image, ImageDraw

    t = _texte(lang)
    zustaende = list(genau)[:TOP_STATES] or list(gezaehlt)[:TOP_STATES]
    breite, hoehe = 760, 420
    links, rechts, oben, unten = 70, 20, 40, 110
    bild = Image.new("RGB", (breite, hoehe), HINTERGRUND)
    d = ImageDraw.Draw(bild)
    klein, normal = _schrift(12), _schrift(15)
    d.text((links, 10), normal.text(f"{t['wahrscheinlichkeit']} · {shots} {t['messungen']} · "
                                    f"{t['rechnung']} {backend}"), font=normal.font, fill=TINTE)
    flaeche = hoehe - oben - unten
    d.line((links, oben, links, oben + flaeche), fill=LEISE)
    d.line((links, oben + flaeche, breite - rechts, oben + flaeche), fill=LEISE)
    for stufe in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = oben + flaeche - stufe * flaeche
        d.line((links - 4, y, links, y), fill=LEISE)
        d.text((10, y - 7), klein.text(_zahl(stufe, 2, lang)), font=klein.font, fill=LEISE)
    spalte = (breite - links - rechts) / max(1, len(zustaende))
    balken = max(4.0, min(22.0, spalte / 3))
    for k, zustand in enumerate(zustaende):
        x = links + spalte * k + spalte / 2
        p = genau.get(zustand, 0.0)
        q = gezaehlt.get(zustand, 0) / shots if shots else 0.0
        d.rectangle((x - balken - 1, oben + flaeche - p * flaeche, x - 1, oben + flaeche),
                    fill=BLAU)
        d.rectangle((x + 1, oben + flaeche - q * flaeche, x + balken + 1, oben + flaeche),
                    fill=ORANGE)
        laenge = d.textlength(zustand, font=klein.font)
        if laenge + 6 <= spalte:
            d.text((x - laenge / 2, oben + flaeche + 6), zustand, font=klein.font, fill=TINTE)
        else:
            # Senkrecht, von der Achse nach unten lesbar.
            beschriftung = Image.new("RGBA", (96, 16), (0, 0, 0, 0))
            ImageDraw.Draw(beschriftung).text((96 - laenge, 0), zustand, font=klein.font,
                                              fill=TINTE)
            gedreht = beschriftung.rotate(90, expand=True)
            bild.paste(gedreht, (int(x - 8), oben + flaeche + 4), gedreht)
    d.rectangle((breite - 230, hoehe - 26, breite - 218, hoehe - 14), fill=BLAU)
    d.text((breite - 212, hoehe - 28), normal.text(t["genau"]), font=klein.font, fill=TINTE)
    d.rectangle((breite - 130, hoehe - 26, breite - 118, hoehe - 14), fill=ORANGE)
    d.text((breite - 112, hoehe - 28), normal.text(t["gemessen"]), font=klein.font, fill=TINTE)
    d.text((links, hoehe - 28), normal.text(t["zustand"]), font=klein.font, fill=LEISE)
    return _png(bild)


def _farbe(wert: float, groesste: float) -> tuple[int, int, int]:
    """Orange fuer positive, blau fuer negative Wellenfunktion; hell = wahrscheinlich."""
    if groesste <= 0:
        return HINTERGRUND
    anteil = min(1.0, (wert * wert / groesste) ** 0.45)
    ziel = ORANGE if wert >= 0 else BLAU
    dunkel = (14, 18, 30)

    def kanal(i: int) -> int:
        farbe = dunkel[i] + (ziel[i] - dunkel[i]) * min(1.0, anteil * 1.25)
        return min(255, int(farbe + (255 - ziel[i]) * max(0.0, anteil - 0.8) * 2.5))

    return kanal(0), kanal(1), kanal(2)


def atom_png(ergebnis: AtomResult, lang: str = "de", aufloesung: int = 220) -> bytes:
    """Links das Orbital (Schnitt durch den Kern), rechts die Energieniveaus."""
    from PIL import Image, ImageDraw

    t = _texte(lang)
    orb, z = ergebnis.orbital, ergebnis.z
    seite = max(60, min(int(aufloesung), 400))
    reichweite = (2.2 * orb.n * orb.n + 4) / z
    werte: list[list[float]] = []
    for zeile in range(seite):
        v = reichweite - 2 * reichweite * (zeile + 0.5) / seite
        reihe = []
        for spalte in range(seite):
            u = -reichweite + 2 * reichweite * (spalte + 0.5) / seite
            punkt = {"xz": (u, 0.0, v), "yz": (0.0, u, v), "xy": (u, v, 0.0)}[orb.ebene]
            reihe.append(wavefunction(orb, z, *punkt))
        werte.append(reihe)
    groesste = max(w * w for reihe in werte for w in reihe)
    karte = Image.new("RGB", (seite, seite))
    karte.putdata([_farbe(w, groesste) for reihe in werte for w in reihe])
    gross = 360
    karte = karte.resize((gross, gross), Image.Resampling.BICUBIC)

    breite, hoehe = 760, 450
    bild = Image.new("RGB", (breite, hoehe), HINTERGRUND)
    d = ImageDraw.Draw(bild)
    klein, normal = _schrift(12), _schrift(16)
    x0, y0 = 50, 46
    bild.paste(karte, (x0, y0))
    d.rectangle((x0 - 1, y0 - 1, x0 + gross, y0 + gross), outline=LEISE)
    titel = f"{ergebnis.atom} · {t['orbital']} {orb.name} · Z = {z}"
    d.text((x0, 14), normal.text(titel), font=normal.font, fill=TINTE)
    achse = {"xz": ("x", "z"), "yz": ("y", "z"), "xy": ("x", "y")}[orb.ebene]
    rand = reichweite * BOHR_ANGSTROM
    d.text((x0, y0 + gross + 6), klein.text(_zahl(-rand, 1, lang)), font=klein.font,
           fill=LEISE)
    d.text((x0 + gross - 30, y0 + gross + 6), klein.text(_zahl(rand, 1, lang)),
           font=klein.font, fill=LEISE)
    d.text((x0 + gross / 2 - 60, y0 + gross + 6),
           klein.text(f"{achse[0]}: {t['abstand']}"), font=klein.font, fill=LEISE)
    d.text((8, y0 + gross / 2 - 7), klein.text(achse[1]), font=klein.font, fill=LEISE)
    d.text((x0, y0 + gross + 24), klein.text(f"|ψ|² · {orb.ebene}-{t['ebene']}"),
           font=klein.font, fill=LEISE)

    # Energieniveaus
    lx, ly, lh = 470, 60, 340
    d.text((lx, 14), normal.text(t["niveaus"]), font=normal.font, fill=TINTE)
    unterste = energy_ev(z, 1)
    for n in range(1, 7):
        e = energy_ev(z, n)
        y = ly + lh * (e / unterste)
        farbe = ORANGE if n == orb.n else TINTE
        d.line((lx, y, lx + 160, y), fill=farbe, width=3 if n == orb.n else 1)
        if n <= 4 or n == orb.n:
            d.text((lx + 170, y - 8), klein.text(f"n = {n}: {_zahl(e, 2, lang)} eV"),
                   font=klein.font, fill=farbe)
    d.text((lx, ly + lh + 14), klein.text(f"E = {_zahl(-13.6, 1, lang)} eV · {z}² / n²"),
           font=klein.font, fill=LEISE)
    return _png(bild)


def vqe_png(ergebnis: VqeResult, lang: str = "de") -> bytes:
    """Wie VQE Schritt fuer Schritt zur exakten Energie findet."""
    from PIL import Image, ImageDraw

    t = _texte(lang)
    breite, hoehe = 760, 420
    links, rechts, oben, unten = 90, 30, 50, 60
    bild = Image.new("RGB", (breite, hoehe), HINTERGRUND)
    d = ImageDraw.Draw(bild)
    klein, normal = _schrift(12), _schrift(16)
    kern = nuclear_repulsion()
    punkte = [e + kern for e in ergebnis.verlauf]
    exakt = ergebnis.exakt_gesamt
    hoch, tief = max(*punkte, exakt), min(*punkte, exakt)
    spanne = max(hoch - tief, 1e-3)
    hoch, tief = hoch + spanne * 0.08, tief - spanne * 0.08
    fw, fh = breite - links - rechts, hoehe - oben - unten

    def xy(i: int, e: float) -> tuple[float, float]:
        return (links + fw * i / max(1, len(punkte) - 1), oben + fh * (hoch - e) / (hoch - tief))

    titel = (f"H2 · VQE · {_zahl(H2_ABSTAND, 3, lang)} Å · STO-3G · {t['rechnung']} "
             f"{ergebnis.backend}")
    d.text((links, 14), normal.text(titel), font=normal.font, fill=TINTE)
    d.line((links, oben, links, oben + fh), fill=LEISE)
    d.line((links, oben + fh, links + fw, oben + fh), fill=LEISE)
    for k in range(5):
        e = tief + (hoch - tief) * k / 4
        y = xy(0, e)[1]
        d.text((8, y - 7), klein.text(_zahl(e, 4, lang)), font=klein.font, fill=LEISE)
        d.line((links - 4, y, links, y), fill=LEISE)
    ye = xy(0, exakt)[1]
    for x in range(links, links + fw, 12):
        d.line((x, ye, x + 6, ye), fill=ORANGE, width=2)
    d.text((links + fw - 190, ye - 20),
           normal.text(f"{t['exakt']}: {_zahl(exakt, 5, lang)} Ha"), font=klein.font,
           fill=ORANGE)
    d.line([xy(i, e) for i, e in enumerate(punkte)], fill=BLAU, width=3)
    for i, e in enumerate(punkte):
        px, py = xy(i, e)
        d.ellipse((px - 3, py - 3, px + 3, py + 3), fill=BLAU)
    d.text((links + fw / 2 - 40, hoehe - 40), normal.text(t["schritt"]), font=klein.font,
           fill=LEISE)
    d.text((links + 8, oben + 6), normal.text(f"VQE: {_zahl(punkte[-1], 5, lang)} Ha"),
           font=klein.font, fill=BLAU)
    d.text((8, oben - 22), normal.text(t["energie"]), font=klein.font, fill=LEISE)
    return _png(bild)


# -- Aquaticy Standard: feste Wege ohne Sprachmodell -----------------------------------------

_NAMEN_ATOM = {
    "wasserstoff": "H", "hydrogen": "H", "helium": "He", "lithium": "Li", "beryllium": "Be",
    "bor": "B", "boron": "B", "kohlenstoff": "C", "carbon": "C", "stickstoff": "N",
    "nitrogen": "N", "sauerstoff": "O", "oxygen": "O", "fluor": "F", "fluorine": "F",
    "neon": "Ne", "natrium": "Na", "sodium": "Na", "magnesium": "Mg", "aluminium": "Al",
    "aluminum": "Al", "silizium": "Si", "silicium": "Si", "silicon": "Si", "phosphor": "P",
    "phosphorus": "P", "schwefel": "S", "sulfur": "S", "sulphur": "S", "chlor": "Cl",
    "chlorine": "Cl", "argon": "Ar", "kalium": "K", "potassium": "K", "calcium": "Ca",
    "kalzium": "Ca", "scandium": "Sc", "titan": "Ti", "titanium": "Ti", "vanadium": "V",
    "chrom": "Cr", "chromium": "Cr", "mangan": "Mn", "manganese": "Mn", "eisen": "Fe",
    "iron": "Fe", "kobalt": "Co", "cobalt": "Co", "nickel": "Ni", "kupfer": "Cu", "copper": "Cu",
    "zink": "Zn", "zinc": "Zn", "gallium": "Ga", "germanium": "Ge", "arsen": "As",
    "arsenic": "As", "selen": "Se", "selenium": "Se", "brom": "Br", "bromine": "Br",
    "krypton": "Kr",
}
_NAME_IM_TEXT = re.compile(r"(?<![a-zäöüß])(" + "|".join(sorted(_NAMEN_ATOM, key=len, reverse=True))
                           + r")(?=-?atom|s?(?![a-zäöüß]))")
#: 20.2.5: Fuer schwerere Elemente gibt es kein Bild -- "Zeig mir ein Goldatom" zeigte Wasserstoff.
_FREMDES_ATOM = re.compile(
    r"(?<![a-zäöüß])(?!(?:ein|eine|einem|einen|eines|kein|keine|das|dem|des|dieses|the|this|an|one|"
    r"single|einzelnes|einfaches|simple|some|jedes|every)(?:\s|-?atom))([a-zäöüß]{3,})"
    r"(?:-?atom(?:e|s|en)?|\s+atoms?)\b|"
    r"\b(?:gold|silber|silver|uran|uranium|blei|lead|quecksilber|mercury|platin|platinum|zinn|tin|"
    r"iod|jod|iodine|plutonium|radium|wolfram|tungsten|xenon|radon|barium|c[aä]sium|thorium)\b")
#: Fragen zu Zahl und Masse von Atomen, keine Bitte um ein Bild.
_ANDERE_ATOMFRAGE = re.compile(r"\bwie\s*viele?\b|\bhow\s+many\b|\bmasse\b|\bgewicht\b|\bmass\b|"
                               r"\bweight\b|periodensystem|periodic\s+table", re.IGNORECASE)
_H2 = re.compile(r"\bh2\b|h₂|wasserstoff[- ]?molek|hydrogen molecule|\bvqe\b", re.IGNORECASE)
#: 19.0.1: Ein blosses "H2" ist noch keine VQE-Rechnung ("H2 fuer die Brennstoffzelle").
_H2_RECHNUNG = re.compile(r"\bvqe\b|grundzustand|ground state|bindungsenergie|binding energy"
                          r"|quant(?:en|um)|qiskit|hartree|molek[üu]l|molecul", re.IGNORECASE)
_ORBITAL_IN_TEXT = re.compile(r"\b([1-6])\s*-?\s*([spdf])(x2-y2|xy|xz2|yz2|xz|yz|z2|z3|x|y|z)?"
                              r"(?=[\s-]*orbital|\b)", re.IGNORECASE)
_ION_IN_TEXT = re.compile(r"(?<![A-Za-z])(He|Li|Be|B|C|N|O|F|Ne)(\d?)\+")
_BELL = re.compile(r"bell[- ]?(?:zustand|state|paar|pair)", re.IGNORECASE)
#: 20.2.5: "Rechne 2,4 GHz in MHz um" bekam vorher einen verschraenkten GHZ-Zustand.
_GHZ = re.compile(r"\b(?-i:GHZ)\b|\bghz[- ]?(?:zustand|state)", re.IGNORECASE)
_SUPER = re.compile(r"superposition|überlagerung|ueberlagerung", re.IGNORECASE)
_QUBITS = re.compile(r"\b(\d{1,2})\s*qubits?\b", re.IGNORECASE)
_ATOM_WORT = re.compile(r"atom(?:e|s|en)?\b|orbital|energieniveau|energy level|spektrallinie"
                        r"|balmer|lyman", re.IGNORECASE)
#: Ohne Wunsch nach Rechnung oder Bild bleibt es bei der ueblichen Antwort: "Was ist ein Atom?"
#: beantwortet Wikipedia besser als eine Rechnung zum Wasserstoff.
#: 19.0.1: ohne "male" (normalerweise) und ohne "energie" (Energie eines Kraftwerks).
_RECHNEN = re.compile(r"berechn|\brechne|\bzeig|\bzeichne|simulier|darstell|visualisier"
                      r"|\bplott|\bcompute|\bcalculate|\bshow\b|\bdraw\b|\bsimulate|\bplot\b"
                      r"|visuali[sz]e|grundzustand|ground state", re.IGNORECASE)


def _orbital_im_text(text: str) -> re.Match[str] | None:
    """Das genannte Orbital -- "3D-Bild" und "in 3D" meinen keins (20.2.5)."""
    for treffer in _ORBITAL_IN_TEXT.finditer(text):
        dreid = treffer.group(1) == "3" and treffer.group(2).lower() == "d" and not treffer.group(3)
        if not dreid or re.match(r"[\s-]*orbital", text[treffer.end():], re.IGNORECASE) or (
                re.search(r"orbital\w*\s+$", text[:treffer.start()], re.IGNORECASE)):
            return treffer
    return None


def standard_auftrag(frage: str) -> tuple[str, dict[str, Any]] | None:
    """Ein fester Weg fuer Aquaticy Standard: (Werkzeug, Argumente) -- oder None.

    Nur was sich sicher aus der Frage lesen laesst. Alles andere geht den ueblichen Weg.
    """
    text = str(frage or "")[:2000]
    if not wanted(text):
        return None
    orbital = _orbital_im_text(text) if _ATOM_WORT.search(text) else None
    if not _RECHNEN.search(text) and not orbital and not _QUBITS.search(text) \
            and not re.search(r"\bvqe\b", text, re.IGNORECASE):
        return None
    if _H2.search(text) and _H2_RECHNUNG.search(text):
        return "quantum_atom", {"atom": "H2"}
    if _BELL.search(text):
        return "quantum_circuit", {"qubits": 2, "gates": [["h", 0], ["cx", 0, 1]],
                                   "shots": DEFAULT_SHOTS}
    anzahl = _QUBITS.search(text)
    n = min(MAX_QUBITS, max(1, int(anzahl.group(1)))) if anzahl else 0
    if _GHZ.search(text):
        n = max(n, 3)
        return "quantum_circuit", {"qubits": n, "gates": [["h", 0]] + [
            ["cx", k, k + 1] for k in range(n - 1)], "shots": DEFAULT_SHOTS}
    if _SUPER.search(text) and n:
        return "quantum_circuit", {"qubits": n, "gates": [["h", k] for k in range(n)],
                                   "shots": DEFAULT_SHOTS}
    if not _ATOM_WORT.search(text):
        return None
    atom = "H"
    ion = _ION_IN_TEXT.search(text)
    klein = text.lower()
    genannt = _NAME_IM_TEXT.search(klein)
    if ion:
        atom = f"{ion.group(1)}{ion.group(2)}+"
    elif genannt:
        atom = _NAMEN_ATOM[genannt.group(1)]
    elif _FREMDES_ATOM.search(klein):
        return None
    if not orbital and _ANDERE_ATOMFRAGE.search(text):
        return None  # "Wie viele Atome hat ein Mensch?" ist keine Bitte um ein Bild
    return "quantum_atom", {
        "atom": atom,
        "orbital": (orbital.group(1) + orbital.group(2) + (orbital.group(3) or "")).lower()
        if orbital else "1s"}


def standard_text(name: str, ergebnis: dict[str, Any], lang: str = "de") -> str:
    """Eine kurze Antwort in einfacher Sprache aus dem Ergebnis eines Werkzeugs."""
    en = str(lang).lower().startswith("en")
    if "error" in ergebnis:
        return str(ergebnis["error"])
    if name == "quantum_circuit":
        wahrscheinlich = ", ".join(f"|{z}⟩: {p * 100:.1f} %"
                                   for z, p in list(ergebnis["probabilities"].items())[:6])
        if en:
            return (f"I simulated the circuit with {ergebnis['qubits']} qubits locally "
                    f"({ergebnis['backend']}, {ergebnis['shots']} shots). Probabilities: "
                    f"{wahrscheinlich}. Qubit 0 is on the right. The chart is shown below.")
        return (f"Ich habe den Schaltkreis mit {ergebnis['qubits']} Qubits lokal gerechnet "
                f"({ergebnis['backend']}, {ergebnis['shots']} Messungen). Wahrscheinlichkeiten: "
                f"{wahrscheinlich.replace('.', ',')}. Qubit 0 steht rechts. Das Diagramm "
                "siehst du unten.")
    if ergebnis.get("molekuel") == "H2":
        energie = ergebnis["energie_Hartree"]
        if en:
            return (f"H2 ground state with VQE ({ergebnis['backend']}): {energie:.5f} Hartree "
                    f"(exact: {ergebnis['exakt_Hartree']:.5f}, off by "
                    f"{ergebnis['abweichung_mHa']:.3f} mHa). Bond length 0.735 Å, STO-3G basis. "
                    "The chart below shows how VQE gets there step by step.")
        werte = [f"{w:.5f}".replace(".", ",").replace("-", "−")
                 for w in (energie, ergebnis["exakt_Hartree"])]
        abweichung = f"{ergebnis['abweichung_mHa']:.3f}".replace(".", ",")
        return (f"Grundzustand von H2 mit VQE ({ergebnis['backend']}): "
                f"{werte[0]} Hartree (exakt: {werte[1]}, "
                f"Abweichung {abweichung} mHa). Abstand 0,735 Å, Basis "
                "STO-3G. Das Diagramm unten zeigt, wie VQE Schritt für Schritt dorthin "
                "kommt.")
    hinweis = (" " + str(ergebnis["hinweis"])) if ergebnis.get("hinweis") and not en else ""
    if en:
        return (f"{ergebnis['atom']}, orbital {ergebnis['orbital']}: energy "
                f"{ergebnis['energie_eV']:.3f} eV, mean distance from the nucleus "
                f"{ergebnis['mittlerer_abstand_angstrom']:.3f} Å, "
                f"{ergebnis['radiale_knoten']} radial node(s). The picture below shows where "
                "the electron is likely to be (colour = sign of the wave function) and the "
                "energy levels."
                + (" Exact for one electron only: computed as a one-electron ion."
                   if ergebnis.get("hinweis") else ""))
    energie = f"{ergebnis['energie_eV']:.3f}".replace(".", ",")
    abstand = f"{ergebnis['mittlerer_abstand_angstrom']:.3f}".replace(".", ",")
    return (f"{ergebnis['atom']}, Orbital {ergebnis['orbital']}: Energie {energie} eV, "
            f"mittlerer Abstand zum Kern {abstand} Å, {ergebnis['radiale_knoten']} radiale "
            "Knoten. Das Bild unten zeigt, wo das Elektron wahrscheinlich ist (Farbe = "
            f"Vorzeichen der Wellenfunktion), dazu die Energieniveaus.{hinweis}")

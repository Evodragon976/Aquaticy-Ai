"""20.0.0 Server: schneller auf Vercel.

* Funktionen laufen in Frankfurt (fra1) -- dort liegen die Datenbanken (vorher iad1, USA:
  jede Rundreise ueber den Atlantik). Fluid Compute: eine Instanz bedient parallele Anfragen.
* Beim Kaltstart legt jede Datenbank Schema und Tabellen in einer Rundreise an (vorher drei).
* Vercel installiert dieselben Pakete wie die Tests (constraints.txt) und laesst ungenutzte
  Teile weg. Vorher: neueste Pakete, 350 MB -- ueber der Grenze, also Installation bei jedem
  Kaltstart.
* LiteLLM holt beim Import nichts mehr von GitHub.

Jeder Test scheitert auf 19.2.5 Server.
"""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Any

from aquaticy import vercel_verbund as vv

ROOT = Path(__file__).resolve().parents[1]


def test_vercel_runs_next_to_the_databases() -> None:
    einstellungen = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert einstellungen["regions"] == ["fra1"]
    assert einstellungen["fluid"] is True
    regeln = (ROOT / ".vercelignore").read_text(encoding="utf-8").splitlines()
    assert "vercel.json" not in regeln


class _Zeiger:
    description = None

    def fetchall(self) -> list[Any]:
        return []


class _Verbindung:
    closed = False

    def __init__(self) -> None:
        self.anweisungen: list[str] = []

    def execute(self, sql: str, werte: Any = None) -> _Zeiger:
        self.anweisungen.append(sql)
        return _Zeiger()

    def close(self) -> None:
        self.closed = True


def test_a_cold_start_creates_the_tables_in_one_round_trip(monkeypatch) -> None:
    verbindung = _Verbindung()
    db = vv.Datenbank("STORAGE_", "postgresql://x@example.invalid/db")
    monkeypatch.setattr(db, "_verbinden", lambda: verbindung)
    db.ausfuehren("SELECT 1")
    assert len(verbindung.anweisungen) == 2, verbindung.anweisungen
    assert all(t in verbindung.anweisungen[0] for t in vv.TABELLEN)
    db.ausfuehren("SELECT 2")
    assert len(verbindung.anweisungen) == 3, "danach nur noch die Abfrage"


def _festgelegt() -> list[str]:
    zeilen = (ROOT / "constraints.txt").read_text(encoding="utf-8").splitlines()
    return [z.strip() for z in zeilen if "==" in z and not z.startswith("#")]


def test_vercel_installs_the_versions_the_tests_use() -> None:
    projekt = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    liste = projekt["tool"]["uv"]["constraint-dependencies"]
    assert liste == _festgelegt()
    assert "litellm==1.102.2" in liste


def test_no_yanked_av_version() -> None:
    # av 18.1.0 wurde zurueckgezogen (Speicherfehler beim Dekodieren), 18.1.1 behebt das.
    assert "av==18.1.0" not in _festgelegt()


def _klammern(muster: str) -> list[str]:
    """Loest {a,b}-Klammern auf wie die Glob-Muster von Vercel (auch verschachtelt)."""
    start = muster.find("{")
    if start < 0:
        return [muster]
    tiefe, teile, anfang = 0, [], start + 1
    for i in range(start, len(muster)):
        zeichen = muster[i]
        if zeichen == "{":
            tiefe += 1
        elif zeichen == "}":
            tiefe -= 1
            if tiefe == 0:
                teile.append(muster[anfang:i])
                ende = i
                break
        elif zeichen == "," and tiefe == 1:
            teile.append(muster[anfang:i])
            anfang = i + 1
    vorn, hinten = muster[:start], muster[ende + 1:]
    return [x for teil in teile for x in _klammern(vorn + teil + hinten)]


def test_vercel_leaves_unused_package_parts_out() -> None:
    einstellungen = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    weg = einstellungen["functions"]["aquaticy/vercel.py"]["excludeFiles"]
    # Vercel lehnt laengere Muster ab (der erste Versuch fuer 20.0.0 scheiterte daran).
    assert len(weg) <= 256
    muster = set(_klammern(weg))
    for ort in ("_vendor", "**/site-packages"):
        for teil in ("litellm/proxy/_experimental/**", "litellm/proxy/swagger/**",
                     "botocore/**", "boto3/**", "s3transfer/**", "hf_xet/**",
                     "babel/locale-data/[!der]*.dat"):
            assert f"{ort}/{teil}" in muster, (ort, teil)
    # litellm.proxy selbst laedt LiteLLM beim Import -- nur die Oberflaeche darf weg. Die
    # Rust-Bruecke ist erst ab LiteLLM 1.113 Pflicht, bleibt aber drin: faellt die feste
    # Version einmal weg, startet der Server trotzdem. Babel behaelt de, en und root.
    for eintrag in muster:
        assert "rust_bridge" not in eintrag
        assert not eintrag.endswith(("litellm/proxy/**", "litellm/**", "babel/**"))
        assert not eintrag.endswith("locale-data/**")


def test_litellm_does_not_fetch_from_github_at_import() -> None:
    import aquaticy  # noqa: F401  -- setzt die Voreinstellung

    assert os.environ.get("LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS") == "True"
    assert os.environ.get("LITELLM_LOCAL_MODEL_COST_MAP") == "True"


def test_starting_does_not_load_the_page_extractor() -> None:
    import subprocess
    import sys

    code = ("import sys, aquaticy.web, aquaticy.vercel, aquaticy.agent, aquaticy.tools; "
            "print(sorted(m for m in ('trafilatura', 'lxml', 'litellm') if m in sys.modules))")
    aus = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=ROOT, check=True, timeout=120)
    assert aus.stdout.strip() == "[]", aus.stdout + aus.stderr


def test_unused_heavy_packages_stay_out_on_vercel() -> None:
    projekt = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    weg = projekt["tool"]["uv"]["override-dependencies"]
    assert "boto3; sys_platform == 'never'" in weg
    assert "huggingface-hub; sys_platform == 'never'" in weg
    # Was Aquaticy wirklich braucht, darf nie so wegfallen.
    for paket in ("litellm", "tokenizers", "openai", "trafilatura", "psycopg", "babel"):
        assert not any(z.split(";")[0].strip().lower() == paket for z in weg), paket


def test_courlan_without_babel_saves_33_mb() -> None:
    # 20.0.0: courlan 1.5.0 braucht Babel nicht mehr (33 MB Sprachdaten weniger).
    zeilen = (ROOT / "constraints.txt").read_text(encoding="utf-8").splitlines()
    assert "courlan==1.5.0" in zeilen
    assert not any(z.startswith("babel==") for z in zeilen)

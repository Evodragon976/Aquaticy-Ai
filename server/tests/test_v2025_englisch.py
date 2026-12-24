"""20.2.5: Die englische Seite zeigt Kontingent, Uhrzeiten und Zahlen auf Englisch."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from aquaticy import quota, web
from tests.test_v1122 import _en, _ui

STUNDE = 3600


def englisch(tmp_path: Path, *texte: str) -> list[str]:
    """Was die Seite auf Englisch aus diesen Texten macht (unveraendert, wenn nichts passt)."""
    html = _ui()
    skript = tmp_path / "pruef.js"
    skript.write_text("\n".join((
        "const EN = " + json.dumps(_en(), ensure_ascii=False) + ";",
        'const schluessel = text => text.replace(/\\s+/g, " ").trim();',
        html[html.index("const EN_MUSTER = ["):html.index("function enOderDe(")],
        f"console.log(JSON.stringify({json.dumps(texte)}.map(t => aufEnglisch(t) || t)));",
    )), encoding="utf-8")
    lauf = subprocess.run(["node", str(skript)], capture_output=True, text=True, timeout=30,
                          check=True)
    ergebnis: list[str] = json.loads(lauf.stdout)
    return ergebnis


@pytest.mark.parametrize("tage", [0.1, 0.9, 1.0, 4.0])
def test_the_quota_warning_is_english_on_the_english_page(tmp_path: Path, tage: float) -> None:
    """Der Hinweis ab 80 % und der Satz bei erreichtem Limit blieben deutsch."""
    jetzt = time.time()
    wann = quota.reset_text(jetzt + tage * 86400, jetzt)
    knapp = web._usage_warning({"week": {"percent": 85, "resets_text": wann}})
    voll = web._usage_warning({"session": {"exhausted": True, "resets_text": wann}})
    for text in englisch(tmp_path, knapp, voll):
        assert "it resets " in text
        for deutsch in ("setzt", "Std.", "Min.", "Tag", "morgen", "tag,", " um "):
            assert deutsch not in text, text


def test_the_used_up_quota_is_english_on_the_english_page(tmp_path: Path) -> None:
    grenze = quota.Quota(tmp_path / "k.sqlite3", "konto", time.time() - 3 * 86400)
    grenze.record(grenze.session_tokens)
    with pytest.raises(quota.QuotaExceeded) as fehler:
        grenze.check()
    text, = englisch(tmp_path, str(fehler.value))
    assert text.startswith("This 5-hour session's quota is used up. It resets in 5 h (at ")
    assert text.endswith("A Pro account has more, an Ultra account has no limit at all.")


def test_numbers_get_a_point_in_english(tmp_path: Path) -> None:
    faelle = {
        "3,1 von 400 MB belegt · 1 Notiz": "3.1 of 400 MB used · 1 note",
        "7,9 GB": "7.9 GB",
        "120,4 GB frei": "120.4 GB free",
        "von 15,6 GB": "of 15.6 GB",
        "8 Kerne · Last 0,52": "8 cores · load 0.52",
        "von 400 MB · 1 Notiz": "of 400 MB · 1 note",
        "Sitzung 85 % · Woche 12 %": "Session 85 % · Week 12 %",
        "Stand: 14:32": "As of 14:32",
    }
    assert englisch(tmp_path, *faelle) == list(faelle.values())

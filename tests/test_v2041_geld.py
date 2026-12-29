"""20.4.1: Aquaticy Standard rechnet mit Geld -- vorher "dafür bräuchte ich ein Sprachmodell"."""

from __future__ import annotations

import pytest

from aquaticy import standard


@pytest.mark.parametrize(("frage", "antwort"), [
    ("Wie viel ist 3 mal 2,50 Euro?", "3 × 2,50 € = **7,50 €**"),
    ("Was kosten 3 Stück zu je 19,99 €?", "3 × 19,99 € = **59,97 €**"),
    ("Was kosten 3 Brötchen zu je 0,45 €?", "3 × 0,45 € = **1,35 €**"),
    ("2,5 kg à 3,99 €/kg", "2,5 × 3,99 € = **9,98 €**"),
    ("1,5 Stunden zu 45 Euro", "1,5 × 45 € = **67,50 €**"),
    ("Teile 84,50 Euro durch 3 Personen", "84,50 € : 3 = **28,17 €**"),
    ("84,50 € auf 3 Leute aufteilen", "84,50 € : 3 = **28,17 €**"),
    ("12,50 € + 3,20 €", "**15,70 €**"), ("45 Euro mal 1,5", "**67,50 €**"),
    ("What is 3 times 2.50 euros?", "3 × 2.50 € = **7.50 €**"),
    # Prozente: Das "€" fiel weg, und aus 59,90 wurde 59,9.
    ("59,90 € minus 20 %", "59,90 € minus 20 % sind **47,92 €** (Unterschied: 11,98 €)."),
    ("20 % von 59,90 €", "20 % von 59,90 € sind **11,98 €**."),
    ("200 € + 10% - 10%", "200 € + 10 % − 10 % sind **198 €** (der Reihe nach gerechnet)."),
    ("20 % Rabatt auf 50 €", "20 % Rabatt auf 50 € sind **40 €** (Unterschied: 10 €)."),
    # Ohne Mehrwertsteuer: Mit "119 Euro ohne MwSt" suchte Standard auf Wikipedia.
    ("Wie viel sind 200 Euro ohne 19 % Mehrwertsteuer?",
     "200 € ohne Mehrwertsteuer sind **168,07 €** (19 % MwSt.: 31,93 €)."),
    ("Was sind 119 Euro ohne MwSt?",
     "119 € ohne Mehrwertsteuer sind **100 €** (19 % MwSt.: 19 €)."),
    ("Wie viel sind 107 Euro ohne 7 % MwSt?",
     "107 € ohne Mehrwertsteuer sind **100 €** (7 % MwSt.: 7 €)."),
    ("200 Euro brutto, wie viel ist das netto?",
     "200 € brutto sind **168,07 € netto** (19 % MwSt.: 31,93 €)."),
    ("Wie viel netto sind 200 € brutto?",
     "200 € brutto sind **168,07 € netto** (19 % MwSt.: 31,93 €)."),
    ("How much is 200 euros without 19% VAT?",
     "200 € without VAT is **168.07 €** (19 % VAT: 31.93 €).")])
def test_standard_can_handle_money(frage: str, antwort: str) -> None:
    assert standard.antwort(frage) == antwort


def test_a_salary_is_not_a_price() -> None:
    antwort = standard.antwort("Wie viel netto bleiben von 3000 Euro brutto?")
    assert antwort.startswith("3.000 € brutto sind **2.521,01 € netto** (19 % MwSt.: 478,99 €).")
    assert "Beim Gehalt gilt das nicht" in antwort
    assert "Gehalt" not in standard.antwort("3000 Euro brutto in netto, MwSt 19 %")


@pytest.mark.parametrize("frage", [
    "Wie viel ist 100 Euro in Dollar?", "3 Euro mal 2 Euro", "5 Euro durch 0 Personen",
    "100 Euro plus 20 Dollar", "Was kosten 2 Kugeln Eis?", "Wie viel ist 1 Euro?", "5 Euro",
    "Ich habe 3 Kinder und 50 Euro", "3 Tage zu Hause für 50 Euro"])
def test_not_every_euro_is_a_calculation(frage: str) -> None:
    assert standard.geld_rechnen(frage) == ""

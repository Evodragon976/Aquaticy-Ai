"""20.2.4: In der englischen Oberflaeche bleibt keine Meldung deutsch, und die Umlaute stimmen.

Rund 100 Meldungen des Servers standen nicht im Woerterbuch der Oberflaeche: Wer Englisch
eingestellt hatte, las etwa beim Anmelden weiter Deutsch. Dieser Test findet neue Luecken selbst.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from pathlib import Path

import pytest

import aquaticy
from tests.test_v1122 import _en, _ui

PAKET = Path(aquaticy.__file__).parent
#: Hier kommen Meldungen her, die in der Oberflaeche landen.
MODULE = ("auth", "coworker", "export", "keyvault", "linked", "mailversand", "preferences",
          "quota", "web", "website", "zweifaktor")
#: Nur im Terminal, im Protokoll oder fuer das Modell -- nie in der Oberflaeche.
NICHT_IM_BROWSER = (
    "aquaticy list", "AQUATICY_ULTRA_CODE", "mit diesem Datenordner schon", "Tunnel-Protokoll",
    "Persönliche Chatdaten", "Beobachtungen melden", "Dieses Werkzeug gibt es",
    "Das gehört zu Ultra", "Die Netzrechte der virtual machine",
)


def _meldungen() -> dict[str, str]:
    """Feste deutsche Texte aus ``raise Fehler("...")`` und ``{"error": "..."}``."""
    gefunden: dict[str, str] = {}
    for name in MODULE:
        datei = PAKET / f"{name}.py"
        if not datei.exists():
            continue
        for knoten in ast.walk(ast.parse(datei.read_text(encoding="utf-8"))):
            werte: list[ast.expr] = []
            if isinstance(knoten, ast.Raise) and isinstance(knoten.exc, ast.Call):
                werte = knoten.exc.args[:1]
            elif isinstance(knoten, ast.Dict):
                werte = [w for k, w in zip(knoten.keys, knoten.values, strict=True)
                         if isinstance(k, ast.Constant) and k.value == "error"]
            for wert in werte:
                if isinstance(wert, ast.Call) and getattr(wert.func, "id", "") == "Hinweis":
                    wert = wert.args[0]  # 20.2.5: web.Hinweis("...") ist derselbe Satz
                if isinstance(wert, ast.Constant) and isinstance(wert.value, str) and re.search(
                        r"[äöüß]|\b(?:nicht|ist|der|die|das|ein|eine|keine?|gibt|nur)\b",
                        wert.value):
                    gefunden[" ".join(wert.value.split())] = f"{name}.py:{wert.lineno}"
    return gefunden


def test_every_server_message_has_an_english_text() -> None:
    en = _en()
    fehlt = {text: wo for text, wo in _meldungen().items()
             if text not in en and not any(teil in text for teil in NICHT_IM_BROWSER)}
    assert not fehlt, fehlt


def test_visible_messages_use_real_umlauts() -> None:
    """AGENTS.md: sichtbare Texte mit echten Umlauten."""
    alt = re.compile(r"\b(?:fuer|Fuer|laeuft|zu gross|groesser|ausserhalb|moeglich|Moeglich|"
                     r"oeffnet|oeffentlich|gehoert|laesst|schliessen|Weboberflaeche|bestaetigen|"
                     r"Hoechstens|verschluesselt\)|Waehrungen|uebersprungen:|Praefix|loeschen)\b")
    schlecht = {t: wo for t, wo in _meldungen().items() if alt.search(t)}
    assert not schlecht, schlecht
    for name in ("boxed", "calc", "lan", "sandbox", "storage", "desktop"):
        datei = PAKET / f"{name}.py"
        if datei.exists():
            baum = ast.parse(datei.read_text(encoding="utf-8"))
            beschreibungen = {id(k.value) for k in ast.walk(baum) if isinstance(k, ast.Expr)}
            texte = [k.value for k in ast.walk(baum)
                     if isinstance(k, ast.Constant) and isinstance(k.value, str)
                     and id(k) not in beschreibungen
                     and "\n" not in k.value and " " in k.value and "\\" not in k.value]
            assert not [t for t in texte if re.search(
                r"\b(?:laeuft|zu gross|ausserhalb|gehaertet|Weboberflaeche|Moebel)\b", t)], name


def test_composed_lines_are_translated_as_a_whole() -> None:
    """Vorher uebersetzte die erste Regel nur den Anfang einer zusammengesetzten Zeile."""
    faelle = {
        "Zuletzt genutzte Adresse: 1.2.3.4 · angemeldet auf 2 Gerät(en)":
            "Last used address: 1.2.3.4 · signed in on 2 device(s)",
        "12 Einträge · 3 von 50 MB belegt": "12 entries · 3 of 50 MB used",
        "1 Eintrag · 0,1 von 50 MB belegt": "1 entry · 0.1 of 50 MB used",
        "Bearbeiter: A · Prüfer: B · Richter: C": "Workers: A · Reviewer: B · Judge: C",
        "Im Chat:": "In the chat:",
        "Feeds speichern": "Save feeds",
    }
    html = _ui()
    skript = "\n".join((
        "const EN = " + json.dumps(_en(), ensure_ascii=False) + ";",
        'const schluessel = text => text.replace(/\\s+/g, " ").trim();',
        html[html.index("const EN_MUSTER = ["):html.index("function enOderDe(")],
        f"const faelle = {json.dumps(list(faelle), ensure_ascii=False)};",
        "console.log(JSON.stringify(faelle.map((t) => aufEnglisch(t))));"))
    try:
        lauf = subprocess.run(["node"], input=skript, capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        pytest.skip("node fehlt")
    assert dict(zip(faelle, json.loads(lauf.stdout), strict=True)) == faelle

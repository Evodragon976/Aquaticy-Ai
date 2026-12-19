"""20.2.2: Funde aus der CI und aus dem Code.

- pip-audit: filelock 4.2.4 und lxml-html-clean 0.4.5 hatten bekannte Luecken.
- Markdown-Links: Ein ")" in der Adresse beendete den Link zu frueh.
- Max und Standard: Fehler in Zusatzschritten wurden lautlos verschluckt.
- XML nur ueber defusedxml, SQL in aiguard und auth ohne zusammengesetzte Teile.
- Die Vercel-Seite nennt die Install-Skripte mit den geprueften Fassungen.
- GitHub Actions auf Node.js 24, bandit laeuft auch nach einem pip-audit-Fund.
"""

from __future__ import annotations

import inspect
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from aquaticy import addons, aiguard, auth, kontext, max_antwort, secure_nmap, standard, woche

ROOT = Path(__file__).resolve().parents[1]
JETZT = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def _fassung(datei: Path, paket: str) -> tuple[int, ...]:
    text = datei.read_text(encoding="utf-8")
    treffer = re.search(rf'^\s*"?{re.escape(paket)}==([\d.]+)"?,?$', text, re.M)
    assert treffer, f"{paket} fehlt in {datei}"
    return tuple(int(x) for x in treffer.group(1).split("."))


@pytest.mark.parametrize("datei", ["constraints.txt", "server/constraints.txt",
                                   "server/pyproject.toml"])
def test_pins_are_past_the_known_vulnerabilities(datei: str) -> None:
    # pip-audit in der CI brach mit Exit-Code 1 ab: filelock 4.2.4 (30 CVEs, behoben ab 4.3.0)
    # und lxml-html-clean 0.4.5 (CVE-2026-141555, behoben ab 0.4.7).
    assert _fassung(ROOT / datei, "filelock") >= (4, 3, 0)
    assert _fassung(ROOT / datei, "lxml-html-clean") >= (0, 4, 7)


# -- Markdown-Links -----------------------------------------------------------------------------

def test_md_url_encodes_brackets_and_spaces() -> None:
    assert kontext.md_url("https://x.de/a)b c") == "https://x.de/a%29b%20c"
    assert kontext.md_url("https://x.de/(1)") == "https://x.de/%281%29"
    assert kontext.md_url("http://x.de/") == ""
    assert kontext.md_url("javascript:alert(1)") == ""
    assert kontext.md_url(None) == ""
    # Zweimal kodieren aendert nichts mehr.
    assert kontext.md_url(kontext.md_url("https://x.de/a)b")) == "https://x.de/a%29b"


MELDUNG = {"titel": "Haushalt beschlossen", "link": "https://www.tagesschau.de/a)b",
           "quelle_name": "tagesschau", "datum": "2026-12-19T10:00:00+00:00", "anriss": ""}


def test_news_of_the_week_line_keeps_the_link_whole() -> None:
    zeile = woche._zeile(1, MELDUNG, [], JETZT, False)
    assert "[Haushalt beschlossen](https://www.tagesschau.de/a%29b)" in zeile


def test_news_line_keeps_the_link_whole() -> None:
    zeile = standard._meldungszeile(MELDUNG, JETZT, False, 1)
    assert "[Haushalt beschlossen](https://www.tagesschau.de/a%29b)" in zeile


def test_max_link_uses_the_same_rules() -> None:
    assert max_antwort._link("T", "https://x.de/a)b") == "[T](https://x.de/a%29b)"
    assert max_antwort._link("T", "ftp://x.de/") == "T"


# -- Fehler nicht mehr lautlos verschlucken -------------------------------------------------------

def test_a_failing_extra_step_is_logged_and_the_answer_stays(monkeypatch, capsys) -> None:
    def kaputt(*_args, **_kwargs):
        raise RuntimeError("geheim: die Frage")

    monkeypatch.setattr(max_antwort, "_anreichern", kaputt)
    text = max_antwort._antwort("Was ist 2 + 2?", [], holen=lambda url: None, jetzt=JETZT,
                                suche=lambda q: [], seite=lambda u: ("", ""))
    assert "4" in text
    log = capsys.readouterr().out
    assert "RuntimeError bei einer Ergaenzung" in log
    assert "geheim" not in log, "nur die Art des Fehlers, nie der Inhalt"


def test_versucht_gives_back_the_fallback() -> None:
    def kaputt() -> str:
        raise ValueError

    assert max_antwort._versucht("x", "vorher", kaputt) == "vorher"
    assert max_antwort._versucht("x", "vorher", lambda: "neu") == "neu"


def test_pro_contra_returns_the_research_as_it_is(monkeypatch) -> None:
    # Der tote Zweig ist weg: Was die Recherche liefert, kommt unveraendert zurueck.
    for antwort in ("Die Seite ist gesperrt.", "Ich habe nichts gefunden.", "**Ergebnis**"):
        monkeypatch.setattr(max_antwort, "_recherche", lambda *a, _t=antwort: _t)
        assert max_antwort._pro_contra("pro und contra von homeoffice", False, None, None,
                                       None) == antwort
    assert "gesperrt" not in inspect.getsource(max_antwort._pro_contra)


# -- XML und SQL ----------------------------------------------------------------------------------

def test_feeds_and_nmap_are_read_with_defusedxml() -> None:
    for funktion in (addons.parse_feed, secure_nmap.parse):
        quelle = inspect.getsource(funktion)
        assert "defusedxml" in quelle and "ET.fromstring(" not in quelle


def test_nmap_output_with_an_entity_is_still_refused() -> None:
    boese = ('<?xml version="1.0"?><!DOCTYPE nmaprun><!DOCTYPE x [<!ENTITY a "b">]>'
             "<nmaprun>&a;</nmaprun>")
    with pytest.raises(secure_nmap.NmapError):
        secure_nmap.parse(boese)


def test_feed_still_reads_normally() -> None:
    feed = (b'<?xml version="1.0"?><rss version="2.0"><channel><item><title>Hallo</title>'
            b"<link>https://example.org/a</link></item></channel></rss>")
    eintraege = addons.parse_feed(feed, "Test")
    assert eintraege and eintraege[0]["titel"] == "Hallo"


def test_pattern_sql_has_one_placeholder_per_kind() -> None:
    assert aiguard._MUSTER_SQL.count("?") == len(aiguard._MUSTER_ARTEN) + 2


def test_bans_are_found_by_device_account_and_address(tmp_path) -> None:
    guard = aiguard.AiGuard(tmp_path / "accounts.sqlite3")
    geraet = "a" * 64
    assert guard.is_banned(user_id="u1", ip="203.0.113.7", device=geraet) is None
    guard.ban_device(geraet)
    assert guard.is_banned(device=geraet) is not None
    assert guard.is_banned(user_id="u2", ip="203.0.113.7", device=geraet) is not None
    guard.ban_user("u3")
    assert guard.is_banned(user_id="u3") is not None
    assert guard.is_banned(user_id="u4", ip="203.0.113.7") is None
    guard.ban_ip("203.0.113.7")
    assert guard.is_banned(user_id="u4", ip="203.0.113.7") is not None


def test_account_deletion_has_a_fixed_statement_for_every_table() -> None:
    quelle = inspect.getsource(auth)
    paare = set()
    for kopf in re.finditer(r"for table, column in \((.*?)\):\n", quelle, re.S):
        paare |= set(re.findall(r'\("([a-z_]+)", "([a-z_]+)"\)', kopf.group(1)))
    assert paare and paare <= set(auth._LOESCHEN)
    for (tabelle, spalte), befehl in auth._LOESCHEN.items():
        assert befehl == f"DELETE FROM {tabelle} WHERE {spalte}=?"
    assert 'f"DELETE FROM {table}' not in quelle


@pytest.mark.parametrize("ordner", [".", "server"])
def test_baseline_no_longer_hides_these_findings(ordner: str) -> None:
    daten = json.loads((ROOT / ordner / "tools/bandit-baseline.json").read_text())
    eintraege = {(r["test_id"], r["filename"]) for r in daten["results"]}
    assert ("B608", "aquaticy/aiguard.py") not in eintraege
    assert ("B314", "aquaticy/addons.py") not in eintraege
    assert ("B314", "aquaticy/secure_nmap.py") not in eintraege
    # Nur noch die Migration der Kontentabelle (Spalten aus der festen Liste USERS_COLUMNS).
    assert sum(1 for r in daten["results"] if r["filename"] == "aquaticy/auth.py") == 2
    # Keine Eintraege fuer Dateien, die es in dieser Ausgabe gar nicht gibt.
    for _, datei in eintraege:
        assert (ROOT / ordner / datei).is_file(), datei


# -- Vercel-Seite und Workflows -------------------------------------------------------------------

def test_vercel_page_installs_with_the_checked_versions() -> None:
    from aquaticy import vercel

    seite = vercel.PAGE.decode()
    assert "uv tool install git+" not in seite
    assert "/install.sh | sh" in seite and "/install.ps1 | iex" in seite
    assert "-c constraints.txt" in (ROOT / "install.sh").read_text(encoding="utf-8")
    assert "-c constraints.txt" in (ROOT / "install.ps1").read_text(encoding="utf-8")


@pytest.mark.parametrize("datei", ["security.yml", "macos.yml"])
def test_actions_run_on_node_24(datei: str) -> None:
    text = (ROOT / ".github/workflows" / datei).read_text(encoding="utf-8")
    assert "11d5960a326750d5838078e36cf38b85af677262" not in text, "checkout v4.4.0 (Node 20)"
    assert "a26af69be951a213d495a4c3e4e4022e16d87065" not in text, "setup-python v5.6.0"
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in text
    assert "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0" in text


def test_bandit_runs_even_when_pip_audit_finds_something() -> None:
    text = (ROOT / ".github/workflows/security.yml").read_text(encoding="utf-8")
    teile = text.split("- name: Code mit bandit pruefen (nur neue Hinweise)")
    assert len(teile) == 3, "beide Jobs"
    for teil in teile[1:]:
        assert teil.lstrip("\n").split("\n")[1].strip() == "if: ${{ !cancelled() }}"


def test_walkthrough_waits_for_the_request_limit_and_never_changes_it(monkeypatch) -> None:
    # In der vollen Testsuite meldete der Rundgang "429 (Too Many Requests)" in der Konsole: Er
    # schickte in der ersten Minute rund 260 Anfragen bei einer Grenze von 240.
    import importlib.util
    import time
    from collections import deque

    from aquaticy import web
    from aquaticy.auth import RateLimiter

    spec = importlib.util.spec_from_file_location("rundgang_2022", ROOT / "tools/rundgang.py")
    assert spec and spec.loader
    rundgang = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rundgang)
    grenze = RateLimiter(attempts=240, window_seconds=60)
    monkeypatch.setattr(web, "REQUEST_LIMIT", grenze)
    jetzt = time.monotonic()
    grenze._events["konto:x"] = deque([jetzt - 59.4] * 151 + [jetzt] * 10)
    start = time.monotonic()
    rundgang.luft_holen()
    assert 0.4 <= time.monotonic() - start < 5, "gewartet, bis die Minute Luft hat"
    assert grenze.attempts == 240 and len(grenze._events["konto:x"]) == 161, "Grenze unveraendert"
    assert "luft_holen()" in inspect.getsource(rundgang.Protokoll.abschnitt)

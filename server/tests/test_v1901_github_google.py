"""19.0.1: GitHub, Google und Add-ons.

Gefunden mit /code-review und /security-review. Jeder Test scheitert auf dem Stand 19.0.0.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from aquaticy import addons, github_repo, review_scan

ROOT = Path(__file__).resolve().parents[1]
SEITE = (ROOT / "aquaticy" / "webui.html").read_text(encoding="utf-8")






# -- GitHub ----------------------------------------------------------------------------------


def _pr_hole(dateien: int, abgerufen: list[dict[str, Any]]):
    kopf = "a" * 40

    def hole(pfad: str, **params: Any) -> Any:
        abgerufen.append({"pfad": pfad, **params})
        if pfad == "/repos/o/r":
            return {"private": False}
        if pfad == "/repos/o/r/pulls/5":
            return {"head": {"sha": kopf, "repo": {"full_name": "o/r"}}, "base": {"sha": kopf}}
        if pfad == "/repos/o/r/pulls/5/files":
            seite, je = int(params["page"]), int(params["per_page"])
            alle = [{"filename": f"src/d{n:03d}.py", "patch": "+x", "status": "modified"}
                    for n in range(dateien)]
            return alle[(seite - 1) * je:seite * je]
        if pfad.startswith("/repos/o/r/contents/"):
            return {"type": "file", "encoding": "base64", "content": "eA==", "size": 1,
                    "path": pfad.split("/contents/", 1)[1]}
        raise AssertionError(pfad)

    return hole


def test_a_file_late_in_a_pull_request_is_found(monkeypatch) -> None:
    abgerufen: list[dict[str, Any]] = []
    monkeypatch.setattr(github_repo, "read_file",
                        lambda hole, repo, pfad, ref, **k: {"datei": pfad, "text": "x"})
    ergebnis = github_repo.review(_pr_hole(250, abgerufen), "o/r", "", "", 1, 5,
                                  ["src/d240.py"])
    assert [d["datei"] for d in ergebnis["dateien"]] == ["src/d240.py"]


def test_redacted_lines_keep_their_line_endings() -> None:
    text = "a\r-----BEGIN RSA PRIVATE KEY-----\rMII\r-----END RSA PRIVATE KEY-----\rb\r" \
           + "A" * 44 + "\x0cc"
    geschwaerzt = github_repo.redact(text)
    assert geschwaerzt.count("\r") == text.count("\r") and "\x0c" in geschwaerzt
    assert geschwaerzt.splitlines()[5] == "[Mögliches Schlüsselmaterial verdeckt]"


def test_one_very_long_line_still_moves_on() -> None:
    ergebnis = github_repo.bound({"datei": "a.js", "start_line": 5, "next_line": None,
                                  "text": "x" * 50_000 + "\nzweite"}, 3000)
    assert ergebnis["next_line"] == 6 and ergebnis["end_line"] == 5


def test_sql_in_triple_quoted_f_strings_is_found() -> None:
    code = ('```python\n'
            'def f(cur, name):\n'
            '    """Holt den Nutzer: SELECT * FROM users WHERE x = \'{name}\'."""\n'
            '    cur.execute(f"""\n'
            '        SELECT * FROM users WHERE name = \'{name}\'\n'
            '    """)\n'
            '```')
    treffer = [h for h in review_scan.scan(code) if h.rule == "CWE-89"]
    assert treffer and treffer[0].lines == (3,)


def test_the_github_fallback_counts_its_requests(monkeypatch) -> None:
    gezaehlt: list[str] = []
    monkeypatch.setattr(addons, "_takt", lambda host, abstand=1.05: gezaehlt.append(host))

    def antwort(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    client = httpx.Client(transport=httpx.MockTransport(antwort))
    ergebnis = addons.github_call("t", "datei", repo="o/r", path="a.py", ref="main",
                                  client=client)
    anfragen = len(gezaehlt)
    assert "error" in ergebnis and anfragen >= 4, anfragen


def test_another_repo_with_the_same_prefix_gets_no_fallback(monkeypatch) -> None:
    monkeypatch.setattr(addons, "_takt", lambda host, abstand=1.05: None)
    gesehen: list[tuple[str, bool]] = []

    def antwort(request: httpx.Request) -> httpx.Response:
        gesehen.append((request.url.path, "authorization" in request.headers))
        if request.url.path == "/repos/o/r":
            return httpx.Response(200, json={"full_name": "o/r", "private": False,
                                             "default_branch": "main"})
        if request.url.path == "/repos/o/r/pulls/1":
            return httpx.Response(200, json={"head": {"sha": "a" * 40, "repo": {
                "full_name": "o/r-fork"}}, "base": {"sha": "b" * 40}})
        return httpx.Response(404, json={"message": "Not Found"})

    client = httpx.Client(transport=httpx.MockTransport(antwort))
    addons.github_call("t", "review", repo="o/r", number=1, client=client)
    assert ("/repos/o/r-fork", True) in gesehen, gesehen
    assert not [p for p, auth in gesehen if p.startswith("/repos/o/r-") and not auth]


def test_the_token_warning_tells_the_truth() -> None:
    quelle = (ROOT / "aquaticy" / "addons.py").read_text(encoding="utf-8")
    assert "Aquaticy nutzt es nur lesend —" not in quelle and "fragt vor jedem Schritt" in quelle
    assert "Haupt-Branch schreibt es nie" in SEITE


# -- Google -----------------------------------------------------------------------------


def test_whole_day_events_end_on_the_last_day() -> None:
    from aquaticy import google

    start, ende = google._times("2026-12-20", "2026-12-24", True)
    assert start == {"date": "2026-12-20"} and ende == {"date": "2026-12-25"}
    assert google._times("2026-12-24", "2026-12-24", True)[1] == {"date": "2026-12-25"}
    with pytest.raises(google.GoogleError):
        google._times("2026-12-24", "2026-12-23", True)
    gelesen = google._event({"start": {"date": "2026-12-20"}, "end": {"date": "2026-12-25"}})
    assert gelesen["end"] == "2026-12-24"
    assert google._end_time("2026-12-24", True) == {"date": "2026-12-25"}


def test_hints_in_add_ons_and_google_have_no_please() -> None:
    texte = {d: (ROOT / "aquaticy" / d).read_text(encoding="utf-8")
             for d in ("google.py", "addons.py")}
    for alt in ("Versuch es bitte", "Rechte bitte als", "Feeds bitte als"):
        assert not any(alt in t for t in texte.values()), alt
    assert time.time() > 0

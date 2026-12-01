"""18.0.1: Fehler und Sicherheitsluecken aus der Suche nach 18.0.0."""

from __future__ import annotations

from tests.test_v1500 import github  # noqa: F401


def test_a_github_comment_is_confirmed_in_full(github) -> None:  # noqa: F811
    """Vorher zeigte die Rueckfrage nur die ersten 600 Zeichen -- gepostet wurden bis zu 20.000.
    Was nach Zeichen 600 stand, sah niemand, bevor es bei GitHub landete."""
    box, fake, fragen, _ = github
    versteckt = "a" * 700 + " VERSTECKTER-TEIL"
    ergebnis = box.call("github_write", {"action": "comment", "repo": "o/r", "number": 5,
                                         "body": versteckt})
    assert ergebnis.get("comment") == 9
    assert "VERSTECKTER-TEIL" in fragen[-1]
    gepostet = next(c[2] for c in fake.writes() if c[1].endswith("/comments"))
    assert gepostet["body"] == versteckt


def test_a_long_commit_message_is_confirmed_in_full(github) -> None:  # noqa: F811
    """Vorher: nur die ersten 300 von bis zu 4.000 Zeichen der Commit-Nachricht."""
    box, _, fragen, _ = github
    nachricht = "Fix\n\n" + "b" * 400 + " ENDE-DER-NACHRICHT"
    box.call("github_write", {"action": "commit", "repo": "o/r", "branch": "aquaticy/fix",
                              "message": nachricht,
                              "files": [{"path": "src/a.py", "content": "print(1)\n"}]})
    assert fragen and "ENDE-DER-NACHRICHT" in fragen[0]

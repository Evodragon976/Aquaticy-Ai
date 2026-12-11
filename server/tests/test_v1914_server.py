"""19.1.4 Server: doppelte Suchtreffer und `npm test` im Worker.

Gemeldet von aussen, nachgestellt. Jeder Test scheitert auf 19.1.3 Server.
"""

from __future__ import annotations

import json
from pathlib import Path

from aquaticy.models import SearchResult, canonical_url
from aquaticy.queries import fuse
from aquaticy.search import _dedupe

ROOT = Path(__file__).resolve().parents[1]
GLEICH = ("http://www.x.de/a/?utm_source=n", "https://x.de/a")


def test_one_page_in_two_spellings_is_listed_once() -> None:
    treffer = [SearchResult(title="A", url=GLEICH[0]), SearchResult(title="B", url=GLEICH[1])]
    assert len(_dedupe(treffer, 10)) == 1
    assert canonical_url(GLEICH[0]) == canonical_url(GLEICH[1]) == "https://x.de/a"


def test_votes_of_one_page_are_not_split() -> None:
    """Steht dieselbe Seite in zwei Listen verschieden geschrieben, zaehlt sie doppelt."""
    eins = [SearchResult(title="Andere", url="https://y.de/b"),
            SearchResult(title="X", url=GLEICH[0], snippet="lang")]
    zwei = [SearchResult(title="Noch eine", url="https://z.de/c"),
            SearchResult(title="X", url=GLEICH[1])]
    liste = fuse([eins, zwei], 5)
    assert liste[0].title == "X"
    assert len([t for t in liste if canonical_url(t.url) == "https://x.de/a"]) == 1


def test_npm_test_finds_the_worker_tests() -> None:
    """Das Muster stand in Anfuehrungszeichen: Node 20 loeste es nicht auf."""
    skript = json.loads((ROOT / "worker" / "package.json").read_text())["scripts"]["test"]
    assert '"' not in skript and "test/*.test.js" in skript

"""20.3.0, nur Aquaticy-Server und Aquaticy News: die Cloudflare-Fassung und Dateien."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_worker_promises_no_files() -> None:
    """Der Worker kann keine Dateien anlegen. Er sagte sonst „Ja! Ich lege dir Dateien ...“."""
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import worker_bauen
    finally:
        sys.path.pop(0)
    assert "dateien" not in {art["name"] for art in worker_bauen.daten()["smalltalk"]}
    assert "Ich lege dir Dateien" not in (ROOT / "worker" / "src" / "erzeugt.js").read_text(
        encoding="utf-8")

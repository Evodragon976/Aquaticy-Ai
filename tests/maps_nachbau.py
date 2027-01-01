"""Ein nachgebautes Aquaticy Maps fuer Tests ohne Netz.

Die Antworten in ``fixtures/maps_antworten.json`` stammen von der echten App (1.0.1), die dabei mit
ihren eigenen gestellten Diensten lief. Es ist dort Freitag, der 1. Januar 2027, 8:10 Uhr.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from aquaticy import netguard, zeit

JETZT = datetime(2027, 1, 1, 8, 10, tzinfo=zeit.BERLIN)
_DATEI = Path(__file__).parent / "fixtures" / "maps_antworten.json"


def antworten() -> dict[str, list[Any]]:
    return json.loads(_DATEI.read_text("utf-8"))


class MapsNachbau:
    """Antwortet wie Aquaticy Maps und merkt sich, was gefragt wurde."""

    def __init__(self) -> None:
        self.antworten = antworten()
        self.anfragen: list[tuple[str, str, dict[str, Any]]] = []  # Wirt, Weg, Felder
        self.koepfe: list[dict[str, str]] = []
        #: Diese Wege antworten anders als sonst.
        self.sonst: dict[str, httpx.Response] = {}

    def __call__(self, anfrage: httpx.Request) -> httpx.Response:
        pfad = anfrage.url.path
        f = json.loads(anfrage.content or b"{}")
        self.anfragen.append((anfrage.url.host, pfad, f))
        self.koepfe.append(dict(anfrage.headers))
        if pfad in self.sonst:
            return self.sonst[pfad]
        name = {"/api/status": "status", "/api/verbindungen": "bahn"}.get(pfad, "")
        if pfad == "/api/weg":
            name = "fuss" if f["art"] == "fuss" else "auto"
        elif pfad == "/api/abfahrten":
            name = ("hamburg" if f.get("nach") == "Hamburg" else "umsteigen" if f.get("nach")
                    else "unbekannt" if f["ort"] != "Berlin Hbf" else "alle")
        if not name:
            return httpx.Response(404, json={"fehler": "Das gibt es hier nicht."})
        status, inhalt = self.antworten[name]
        return httpx.Response(status, json=inhalt)


def einbauen(monkeypatch: pytest.MonkeyPatch, nachbau: MapsNachbau | None = None) -> MapsNachbau:
    """Alles, was ins Netz will, landet beim Nachbau. Die Uhr steht."""
    nachbau = nachbau or MapsNachbau()
    monkeypatch.setattr(netguard, "guarded_client",
                        lambda **_: httpx.Client(transport=httpx.MockTransport(nachbau)))
    monkeypatch.setattr(zeit, "jetzt", lambda: JETZT)
    return nachbau

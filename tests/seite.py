"""Die Oberflaeche im echten Browser, ohne Server: Jede Anfrage beantwortet der Test.

``seite(...)`` oeffnet ``webui.html`` als angemeldetes Konto. ``antworten`` ersetzt einzelne
Antworten: ein dict (JSON), ein Paar aus Status und dict, ``"weg"`` (keine Verbindung), ``None``
(die Anfrage bleibt offen) oder eine Funktion, die eines davon liefert.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

HTML = Path(__file__).resolve().parent.parent / "aquaticy" / "webui.html"
CHATS = [
    {"session_id": "c1", "title": "Erster Chat", "turns": 2, "touched": 3, "kind": "chat",
     "mode": "normal", "group": "Heute"},
    {"session_id": "c2", "title": "Zweiter Chat", "turns": 1, "touched": 2, "kind": "chat",
     "mode": "pro", "group": "Gestern"},
]
KONTO = {"username": "Anna", "ultra": True, "plan": "ultra"}
GRUND: dict[str, Any] = {
    "/api/auth/status": {"consent": True, "authenticated": True, "account": KONTO},
    "/api/header": {"model": "x/y", "model_label": "Modell Y", "status": "bereit"},
    "/api/chats": {"current": "c1", "chats": CHATS},
    "/api/runstate": {"resume": False},
    "/api/account": {"usage": {"limited": False}, "ban": {"banned": False}},
    "/api/plugins": {"commands": []},
    "/api/coworkers": {"allowed": False, "badge": 0},
    "/api/config": {"ok": True, "values": {}, "account": KONTO, "providers": []},
    "/api/open": {"ok": True, "kind": "chat", "mode": "normal", "turns": []},
    "/api/features": {"allowed": True},
    "/api/learning": {"version": "1", "enabled": False},
    "/api/memory": {"enabled": True, "entries": [], "usage": {}},
    "/api/account/security": {"devices": [], "sessions": 1},
    "/api/cluster": {"enabled": False},
}


@contextlib.contextmanager
def browser(*schalter: str) -> Iterator[Any]:
    """Chromium aus Playwright; fehlt es, wird der Test uebersprungen."""
    api = pytest.importorskip("playwright.sync_api")
    with api.sync_playwright() as pw:
        try:
            offen = pw.chromium.launch(args=list(schalter))
        except api.Error:
            pytest.skip("Chromium fehlt")
        try:
            yield offen
        finally:
            offen.close()


@contextlib.contextmanager
def seite(offen: Any, antworten: dict[str, Any] | None = None, *,
          zustand: dict[str, Any] | None = None, vorher: str = "",
          adresse: str = "http://aquaticy.test/", tuer: str = "",
          breite: int = 1280) -> Iterator[Any]:
    """Eine geladene Seite. ``pg.log`` nennt jede Anfrage: (Weg, Inhalt, Kopfzeilen).

    Fuer den Browser ist die Leitung nicht sicher (http); ``http://localhost/`` gilt als sicher.
    Mit ``tuer`` bleibt die Seite vor der Anmeldung stehen, bis dieses Element zu sehen ist.
    """
    html = re.sub(r"<script>", "<script>window.__AQUATICY_STATE__ = "
                  + json.dumps(zustand or {}) + ";" + vorher + "</script><script>",
                  HTML.read_text(encoding="utf-8"), count=1)
    tabelle = {**GRUND, **(antworten or {})}
    kontext = offen.new_context(viewport={"width": breite, "height": 800}, locale="de-DE")
    pg = kontext.new_page()
    pg.set_default_timeout(10_000)
    pg.log, pg.tabelle, pg.fehler = [], tabelle, []
    # Eine abgerissene Verbindung ist kein Fehler der Seite (sie zeigt dafuer einen Hinweis).
    pg.on("pageerror", lambda fehler: "Failed to fetch" in str(fehler)
          or pg.fehler.append(str(fehler)))

    def gib(route: Any) -> None:
        anfrage = route.request
        weg = "/" + anfrage.url.split("/", 3)[3]
        pfad = weg.split("?")[0]
        if pfad == "/":
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
            return
        try:
            inhalt = anfrage.post_data_json
        except ValueError:
            inhalt = anfrage.post_data
        pg.log.append((weg, inhalt, anfrage.headers))
        antwort = tabelle.get(pfad, {} if pfad.startswith("/api/") else (404, {}))
        if callable(antwort):
            antwort = antwort(anfrage)
        if antwort is None:
            return
        if antwort == "weg":
            route.abort()
            return
        status, daten = antwort if isinstance(antwort, tuple) else (200, antwort)
        route.fulfill(status=status, json=daten)

    pg.route("**/*", gib)
    try:
        pg.goto(adresse)
        if tuer:
            pg.wait_for_selector(tuer)
        else:
            pg.wait_for_selector("#auth-gate", state="hidden")
            pg.wait_for_selector(".recent", state="attached")
        yield pg
        assert pg.fehler == [], "Fehler im JavaScript der Seite"
    finally:
        kontext.close()


def gesendet(pg: Any, pfad: str) -> list[Any]:
    """Was die Seite an *pfad* geschickt hat."""
    return [inhalt for weg, inhalt, _ in pg.log if weg.split("?")[0] == pfad]


def vorn(pg: Any, auswahl: str) -> bool:
    """Liegt das Element ganz oben, trifft ein Klick in seine Mitte also wirklich dorthin?"""
    return bool(pg.evaluate("""(auswahl) => {
      const ziel = document.querySelector(auswahl), r = ziel.getBoundingClientRect();
      const oben = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      return ziel === oben || ziel.contains(oben); }""", auswahl))

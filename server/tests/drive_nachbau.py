"""Ein nachgebautes Aquaticy Drive 1.1.0 fuer Tests ohne Netz: nur, was verbundene Apps duerfen.

Felder, Nummern und Saetze sind die des echten (dort ``drive/app.py`` und ``drive/apps.py``).
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx
import pytest

from aquaticy import netguard

ADRESSE = "https://drive.example"
MARKE = "eyJrIjoiamRva2MiLCJhIjoiMDAifQ." + "s" * 43


def schluessel(adresse: str = ADRESSE, marke: str = MARKE) -> str:
    """Ein Schluessel, wie Drive ihn unter „App verbinden“ zeigt."""
    ort = base64.urlsafe_b64encode(adresse.encode()).decode().rstrip("=")
    return f"aqd1.{ort}.{marke}"


class DriveNachbau:
    """Beantwortet Anfragen wie ein echtes Drive und merkt sich, wer was wollte."""

    def __init__(self, rechte: str = "speichern") -> None:
        self.rechte, self.version, self.gilt = rechte, "1.1.0", True
        self.teil = 4 * 1024 * 1024
        self.dateien: list[dict[str, Any]] = []
        self.inhalte: dict[str, bytes] = {}
        self.ordner: list[dict[str, str]] = []
        self.anfragen: list[str] = []
        self.wirte: set[str] = set()
        self.bereiche: list[str] = []  # "bytes=0-4194303", wenn nur ein Teil gefragt war
        #: Diese Wege antworten anders als sonst: {"/api/liste": [httpx.Response(503)]}, der Reihe
        #: nach. Danach kommt wieder die echte Antwort.
        self.statt: dict[str, list[httpx.Response | Exception]] = {}
        self._hoch: dict[str, dict[str, Any]] = {}

    # -- Was dort liegt ---------------------------------------------------------------------------

    def ordner_neu(self, name: str, darin: str = "") -> str:
        kennung = f"{len(self.ordner) + 1:012x}"
        self.ordner.append({"id": kennung, "name": name, "in": darin})
        return kennung

    def datei(self, name: str, inhalt: bytes | str = b"", ordner: str = "",
              stufe: str = "sauber", art: str = "dokument", hoch: int = 0) -> str:
        kennung = f"{len(self.dateien) + 1:024x}"
        daten = inhalt.encode() if isinstance(inhalt, str) else inhalt
        self.inhalte[kennung] = daten
        self.dateien.append({"id": kennung, "name": name, "groesse": len(daten), "art": art,
                             "ordner": ordner, "hoch": hoch or 1_798_000_000 + len(self.dateien),
                             "fav": False, "stufe": stufe})
        return kennung

    def namen(self) -> list[str]:
        return [str(d["name"]) for d in self.dateien]

    # -- Wie es antwortet -------------------------------------------------------------------------

    def __call__(self, anfrage: httpx.Request) -> httpx.Response:
        weg = anfrage.url.path
        self.anfragen.append(f"{anfrage.method} {weg}")
        self.wirte.add(anfrage.url.host)
        assert "aquaticy" in anfrage.headers["User-Agent"].lower()
        if self.statt.get(weg):
            anders = self.statt[weg].pop(0)
            if isinstance(anders, Exception):
                raise anders
            if weg != "/api/hochladen/fertig":
                return anders
            self._antwort(anfrage, weg)  # Fertig ist es trotzdem, nur die Antwort ging verloren.
            return anders
        return self._antwort(anfrage, weg)

    def _antwort(self, anfrage: httpx.Request, weg: str) -> httpx.Response:
        if weg == "/api/status":
            return httpx.Response(200, json={"version": self.version, "adresse": "",
                                             "angemeldet": False})
        if not self.gilt or anfrage.headers.get("Authorization") != f"Bearer {MARKE}":
            return _fehler(401, "Dieser Schlüssel gilt nicht mehr. Verbinde die App in Aquaticy "
                                "Drive neu.")
        if anfrage.headers.get("X-Drive") != "1":
            return _fehler(403, "Diese Anfrage kommt nicht aus der App.")
        if weg == "/api/liste":
            belegt = sum(map(len, self.inhalte.values()))
            return httpx.Response(200, json={
                "nr": len(self.dateien), "name": "Jo", "ordner": self.ordner,
                "dateien": self.dateien, "max_datei": 100_000_000,
                "speicher": {"belegt": belegt, "grenze": 1_000_000_000, "schwelle": 0.8,
                             "frei": 1_000_000_000 - belegt},
                "app": {"name": "Aquaticy", "rechte": self.rechte, "bis": 1_830_000_000}})
        if weg == "/api/lesen":
            return self._lesen(json.loads(anfrage.content))
        if treffer := re.fullmatch(r"/api/datei/([0-9a-f]{24})", weg):
            return self._holen(treffer[1], anfrage.url.params.get("trotzdem") == "1",
                               anfrage.headers.get("Range", ""))
        if weg.startswith("/api/hochladen/") and self.rechte == "speichern":
            return self._hochladen(weg.rpartition("/")[2], anfrage)
        return _fehler(403, "Das darf diese App nicht.")

    def _lesen(self, d: dict[str, Any]) -> httpx.Response:
        assert d["was"] == "text"
        if d["id"] not in self.inhalte:
            return _fehler(404, "Diese Datei gibt es nicht mehr.")
        try:
            text = self.inhalte[d["id"]].decode()
        except UnicodeDecodeError:
            return httpx.Response(200, json={"bloecke": [{"art": "hinweis", "text": (
                "Dieses Format kenne ich nicht. Ich finde darin keinen lesbaren Text.")}]})
        return httpx.Response(200, json={"abschnitte": [{"titel": "", "text": text}],
                                         "hinweis": ""})

    def _holen(self, kennung: str, trotzdem: bool, bereich: str) -> httpx.Response:
        datei = next((d for d in self.dateien if d["id"] == kennung), None)
        if datei is None:
            return _fehler(404, "Diese Datei gibt es nicht mehr.")
        if datei["stufe"] != "sauber" and not trotzdem:
            return _fehler(409, "Ai-guard rät zur Vorsicht. Bestätige das Herunterladen in der "
                                "App.")
        inhalt = self.inhalte[kennung]
        if treffer := re.fullmatch(r"bytes=(\d+)-(\d+)", bereich):
            self.bereiche.append(bereich)
            return httpx.Response(206, content=inhalt[int(treffer[1]):int(treffer[2]) + 1])
        return httpx.Response(200, content=inhalt)

    def _hochladen(self, was: str, anfrage: httpx.Request) -> httpx.Response:
        if was == "start":
            d = json.loads(anfrage.content)
            marke = f"hochladen-{len(self._hoch) + 1:06d}"
            self._hoch[marke] = {**d, "teile": {}}
            return httpx.Response(200, json={
                "marke": marke, "teil": self.teil, "teile": -(-d["groesse"] // self.teil),
                "geloescht": []})
        if was == "teil":
            laden = self._hoch[anfrage.headers["X-Marke"]]
            laden["teile"][int(anfrage.url.params["n"])] = anfrage.content
            return httpx.Response(200, json={"ok": True})
        laden = self._hoch[json.loads(anfrage.content)["marke"]]
        if was == "abbruch":
            laden["teile"].clear()
            return httpx.Response(200, json={"ok": True})
        if "id" not in laden:  # Ein zweites "fertig" mit derselben Marke legt nichts doppelt an.
            inhalt = b"".join(laden["teile"][n] for n in sorted(laden["teile"]))
            assert len(inhalt) == laden["groesse"]
            stamm, punkt, endung = str(laden["name"]).rpartition(".")
            name, nr = laden["name"], 1
            while name in self.namen():
                nr += 1
                name = f"{stamm} ({nr}){punkt}{endung}"
            laden["name"] = name
            laden["id"] = self.datei(name, inhalt, laden["ordner"])
        return httpx.Response(200, json={"id": laden["id"], "name": laden["name"],
                                         "geloescht": []})


def _fehler(status: int, satz: str) -> httpx.Response:
    return httpx.Response(status, json={"fehler": satz})


def einbauen(monkeypatch: pytest.MonkeyPatch, nachbau: DriveNachbau) -> DriveNachbau:
    """Ab jetzt antwortet unter jeder oeffentlichen Adresse dieses Drive."""
    monkeypatch.setattr(netguard, "guarded_client", lambda **_: httpx.Client(
        transport=httpx.MockTransport(nachbau)))
    return nachbau

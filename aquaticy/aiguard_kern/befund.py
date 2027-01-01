"""Was eine Pruefung findet: Hinweise mit Punkten, daraus Funde mit einer Stufe."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

SAUBER, VORSICHT, GEFAHR = "sauber", "vorsicht", "gefahr"
RANG = {SAUBER: 0, VORSICHT: 1, GEFAHR: 2}

#: Ab so vielen Punkten ist etwas verdaechtig, ab so vielen gefaehrlich.
AB_VORSICHT, AB_GEFAHR = 50, 100


@dataclass(frozen=True)
class Hinweis:
    """Ein einzelnes Anzeichen. Erst mehrere zusammen ergeben einen Fund."""

    name: str
    punkte: int
    de: str
    en: str
    #: Von mehreren Hinweisen derselben Gruppe zaehlt nur der staerkste.
    gruppe: str = ""


@dataclass(frozen=True)
class Fund:
    stufe: str
    #: "signatur" (bekannte Schadsoftware), "regel", "modell" (gelernt), "aufbau" oder "name"
    quelle: str
    name: str
    de: str
    en: str
    #: Wo im Archiv: "rechnung.zip » rechnung.exe"
    ort: str = ""

    def als_dict(self) -> dict[str, str]:
        return {"stufe": self.stufe, "quelle": self.quelle, "name": self.name, "de": self.de,
                "en": self.en, "ort": self.ort}


@dataclass
class Ergebnis:
    """Das Ergebnis fuer eine Datei mit allem, was darin steckt."""

    name: str = ""
    groesse: int = 0
    sha256: str = ""
    typ: str = ""
    typname: str = ""
    funde: list[Fund] = field(default_factory=list)
    #: So viele Dateien wurden angesehen -- auch die in Archiven.
    geprueft: int = 0
    #: Warum nicht alles geprueft ist: "groesse", "zeit", "passwort", "format", "tiefe"
    luecken: list[str] = field(default_factory=list)
    dauer: float = 0.0
    signaturen: str = ""
    #: Wie sicher sich das gelernte Modell ist (0 bis 1). None: Es gibt keines fuer diesen Typ.
    bewertung: float | None = None

    @property
    def stufe(self) -> str:
        return max((f.stufe for f in self.funde), key=RANG.__getitem__, default=SAUBER)

    def dazu(self, fund: Fund) -> None:
        if len(self.funde) < 60 and fund not in self.funde:
            self.funde.append(fund)

    def luecke(self, grund: str) -> None:
        if grund not in self.luecken:
            self.luecken.append(grund)

    def sortiert(self) -> list[Fund]:
        reihe = {"signatur": 0, "regel": 1, "name": 2, "aufbau": 3, "modell": 4}
        return sorted(self.funde, key=lambda f: (-RANG[f.stufe], reihe.get(f.quelle, 9)))

    def als_dict(self) -> dict[str, object]:
        return {"name": self.name, "groesse": self.groesse, "sha256": self.sha256,
                "typ": self.typ, "typname": self.typname, "stufe": self.stufe,
                "funde": [f.als_dict() for f in self.sortiert()], "geprueft": self.geprueft,
                "luecken": self.luecken, "dauer": round(self.dauer, 3),
                "signaturen": self.signaturen, "bewertung": self.bewertung}


def bewerten(hinweise: Iterable[Hinweis], titel: str, ort: str,
             quelle: str = "regel") -> list[Fund]:
    """Zaehlt die Punkte zusammen. Genannt werden die staerksten Hinweise zuerst."""
    beste: dict[str, Hinweis] = {}
    for h in hinweise:
        schluessel = h.gruppe or h.name
        if schluessel not in beste or h.punkte > beste[schluessel].punkte:
            beste[schluessel] = h
    reihe = sorted(beste.values(), key=lambda h: -h.punkte)
    summe = sum(h.punkte for h in reihe)
    if summe < AB_VORSICHT:
        return []
    stufe = GEFAHR if summe >= AB_GEFAHR else VORSICHT
    # Bei Gefahr zaehlen nur die Gruende, die sie tragen -- nicht jede Kleinigkeit.
    return [Fund(stufe, quelle, f"AG.{titel}.{h.name}", h.de, h.en, ort)
            for h in reihe[:4] if h.punkte >= 10]

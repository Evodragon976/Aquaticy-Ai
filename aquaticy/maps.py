"""Aquaticy Maps verbinden: Wege, Zuege und Busse abfragen, ohne Konto und ohne Schluessel (21.2.0).

Maps ist eine eigene Website. Welche, steht im Add-on "Aquaticy Maps" und laesst sich dort aendern.
Ohne eigene Angabe ist es ``VORGABE``. Erlaubt sind nur oeffentliche https-Adressen (netguard), und
einer Umleitung folgt Aquaticy nie. Hin gehen nur Start, Ziel, Zeit und Verkehrsmittel.

Was zurueckkommt, ist fremder Text. Welche Frage gemeint ist, findet maps_fragen.py heraus.
"""

from __future__ import annotations

import contextlib
import json
import re
import time
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx

from aquaticy import __version__, netguard

VORGABE = "https://aquaticy-maps.vercel.app"
#: Auto, Rad, zu Fuss, Bahn und Bus.
ARTEN = ("auto", "rad", "fuss", "bahn")

_WIRT = re.compile(r"(?=.{4,253}$)[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?"
                   r"(?:\.[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?)+")


class MapsFehler(ValueError):
    """Maps hilft gerade nicht weiter -- mit einem Satz, warum (deutsch, englisch).

    *art*: "netz" (keine oder eine kaputte Antwort), "ort" (Maps kennt den Ort nicht) oder leer.
    """

    def __init__(self, text: str, en: str = "", art: str = "") -> None:
        super().__init__(text)
        self.en = en or text
        self.art = art

    def satz(self, englisch: bool) -> str:
        return self.en if englisch else str(self)


def adresse_sauber(text: Any) -> str:
    """ "maps.example.de/" -> "https://maps.example.de". Nur https, ohne Pfad und Zugangsdaten."""
    roh = str(text or "").strip()
    falsch = MapsFehler("Das ist keine gültige Adresse. Nutze zum Beispiel "
                        f"{VORGABE}.", f"That is not a valid address. Use {VORGABE}, for example.")
    if not roh or len(roh) > 300 or re.search(r"[\s\\\x00-\x1f]", roh):
        raise falsch
    if "://" not in roh:
        roh = "https://" + roh
    try:
        teile = urlsplit(roh)
        port = teile.port
    except ValueError:
        raise falsch from None
    wirt = (teile.hostname or "").casefold()
    if teile.scheme.casefold() != "https" or teile.username or teile.password or (
            not _WIRT.fullmatch(wirt) or re.fullmatch(r"[\d.]+", wirt)):
        raise falsch
    return f"https://{wirt}" + (f":{port}" if port not in (None, 443) else "")


def adresse(settings: Any) -> str:
    """Die Website mit der Karte: die hinterlegte oder die von Aquaticy."""
    from aquaticy import addons

    if not getattr(settings, "data_dir", None):
        return VORGABE
    eigene = (addons.load_state(settings).get("maps") or {}).get("adresse")
    with contextlib.suppress(MapsFehler):
        if eigene:
            return adresse_sauber(eigene)
    return VORGABE


def an(settings: Any) -> bool:
    """Ist das Add-on eingeschaltet? Ab Werk ja, denn es braucht keine Anmeldung."""
    from aquaticy import addons

    return bool(getattr(settings, "data_dir", None)) and addons.active(settings, "maps")


def link(basis: str, **felder: str) -> str:
    """Die Website mit genau diesem Weg."""
    return f"{basis}/#{urlencode({k: v for k, v in felder.items() if v}, quote_via=quote)}"


class Maps:
    """Fragt eine Maps-Website -- nur ueber ihre festen Wege."""

    def __init__(self, basis: str, englisch: bool = False,
                 client: httpx.Client | None = None) -> None:
        self.basis = basis
        self.wirt = urlsplit(basis).netloc
        self.englisch = englisch
        self._client = client or netguard.guarded_client()

    def __enter__(self) -> Maps:
        return self

    def __exit__(self, *_: object) -> None:
        self._client.close()

    def _stumm(self) -> MapsFehler:
        return MapsFehler(f"Aquaticy Maps antwortet gerade nicht ({self.wirt}).",
                          f"Aquaticy Maps doesn't answer right now ({self.wirt}).", "netz")

    def _fremd(self) -> MapsFehler:
        return MapsFehler(f"Unter {self.wirt} läuft kein Aquaticy Maps.",
                          f"There is no Aquaticy Maps at {self.wirt}.", "netz")

    def _ruf(self, pfad: str, felder: dict[str, Any] | None, frist: float = 45.0) -> dict[str, Any]:
        kopf = {"User-Agent": f"Aquaticy/{__version__}", "Accept": "application/json"}
        roh = None
        if felder is not None:
            sauber = {k: v for k, v in felder.items() if v not in (None, "", [])}
            sauber["sprache"] = "en" if self.englisch else "de"
            roh = json.dumps(sauber, ensure_ascii=False).encode("utf-8", "replace")
            kopf["Content-Type"] = "application/json"
        try:
            anfrage = self._client.build_request(
                "GET" if roh is None else "POST", self.basis + pfad, content=roh, headers=kopf,
                timeout=httpx.Timeout(frist, connect=8.0))
            with contextlib.closing(self._client.send(anfrage, stream=True,
                                                      follow_redirects=False)) as antwort:
                inhalt = netguard.read_response(antwort, 6_000_000, time.monotonic() + frist + 5)
                status = antwort.status_code
        except (httpx.HTTPError, httpx.InvalidURL, OSError):
            raise self._stumm() from None
        try:
            d = json.loads(inhalt)
        except (ValueError, RecursionError):
            d = None
        if 200 <= status < 300 and isinstance(d, dict):
            return d
        satz = d.get("fehler") if isinstance(d, dict) else None
        if isinstance(satz, str) and satz.strip():
            satz = " ".join(satz.split())[:300]
            raise MapsFehler(satz, satz, "ort" if status in (400, 404) else "netz")
        raise self._stumm() if status >= 500 or status == 429 else self._fremd()

    def pruefen(self) -> str:
        """Laeuft dort wirklich Aquaticy Maps? Returns: seine Fassung."""
        d = self._ruf("/api/status", None, 15.0)
        if d.get("dienst") != "aquaticy-maps":
            raise self._fremd()
        return str(d.get("version") or "")[:20]

    def weg(self, von: str, nach: str, art: str) -> dict[str, Any]:
        d = self._ruf("/api/weg", {"von": von, "nach": nach, "art": art, "schritte": False})
        if not _liste(d, "wege") or len(_liste(d, "orte")) < 2:
            raise self._fremd()
        return d

    def verbindungen(self, von: str, nach: str, zeit: str = "", ankunft: bool = False,
                     arten: list[str] | None = None) -> dict[str, Any]:
        return self._ruf("/api/verbindungen", {"von": von, "nach": nach, "zeit": zeit, "zahl": 4,
                                               "ankunft": ankunft or None, "arten": arten})

    def abfahrten(self, ort: str, nach: str = "", zeit: str = "", ankunft: bool = False,
                  arten: list[str] | None = None) -> dict[str, Any]:
        return self._ruf("/api/abfahrten", {"ort": ort, "nach": nach, "zeit": zeit, "zahl": 8,
                                            "ankunft": ankunft or None, "arten": arten})


def _liste(d: Any, name: str) -> list[dict[str, Any]]:
    """Eine Liste aus der Antwort -- nur Eintraege in der richtigen Form."""
    wert = d.get(name) if isinstance(d, dict) else None
    return [x for x in wert if isinstance(x, dict)] if isinstance(wert, list) else []


liste = _liste


def offen(settings: Any, englisch: bool = False) -> Maps:
    return Maps(adresse(settings), englisch)

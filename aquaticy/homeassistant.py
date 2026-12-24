"""Home Assistant anbinden -- ueber die REST-Schnittstelle, ohne Zusatzpaket.

Home Assistant bringt eine schlichte REST-Schnittstelle mit, die alles kann,
was aquaticy braucht: Zustaende lesen und Dienste aufrufen. Angemeldet wird sich
mit einem langlebigen Zugriffstoken, das man sich im eigenen Profil anlegt.

Zwei Vorsichtsmassnahmen sind eingebaut:

* **Lesen ist frei, Schalten nicht.** Ohne `AQUATICY_HA_CONTROL=true` beantwortet
  aquaticy Fragen ueber das Haus, aber schaltet nichts.
* **Empfindliches immer mit Rueckfrage.** Schloesser, Alarmanlagen, Tore und
  Heizungen bleiben auch mit erlaubtem Schalten bestaetigungspflichtig. Ein
  falsch verstandener Satz soll nicht die Haustuer aufschliessen.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
import weakref
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from aquaticy import dns_lookup, zeit

COMMON_URLS: tuple[str, ...] = (
    "http://homeassistant.local:8123",
    "http://homeassistant:8123",
    "http://hassio.local:8123",
    "http://localhost:8123",
)


HA_PORT = 8123


PROTECTED_DOMAINS: frozenset[str] = frozenset(
    {"lock", "alarm_control_panel", "cover", "water_heater", "climate", "vacuum",

     "script", "scene", "button"}
)


NAME_RE = re.compile(r"^[a-z0-9_]{1,64}$")


ENTITY_RE = re.compile(r"^[a-z0-9_]{1,64}\.[a-z0-9_]{1,128}$")


TARGET_KEYS: frozenset[str] = frozenset({"area_id", "device_id", "floor_id", "label_id",
                                         "target"})


ALLOWED_DOMAINS: frozenset[str] = frozenset(
    {
        "light",
        "switch",
        "fan",
        "media_player",
        "scene",
        "script",
        "input_boolean",
        "climate",
        "cover",
        "lock",
        "alarm_control_panel",
        "vacuum",
        "humidifier",
        "water_heater",
        "button",
    }
)


DIRECT_DOMAINS: frozenset[str] = frozenset(
    {"light", "switch", "fan", "input_boolean", "media_player"})
DIRECT_SERVICES: frozenset[str] = frozenset({"turn_on", "turn_off", "toggle"})

MAX_DIRECT_TARGETS = 10

DIRECT_LIGHT_DATA: dict[str, tuple[float, float]] = {
    "brightness_pct": (0, 100), "brightness": (0, 255), "color_temp_kelvin": (1000, 10000),
    "kelvin": (1000, 10000), "transition": (0, 300),
}


def direct_allowed(arguments: dict[str, Any]) -> bool:
    """Ist das ein Befehl, der ohne Rueckfrage laufen darf (12.5.5 Sol)?

    Nur wenn ALLES passt: ein harmloser Bereich, an/aus/umschalten, bis zu zehn
    genau benannte Geraete aus demselben Bereich -- nie "all", nie Raum oder
    Etikett -- und als Zusatz bei Lampen nur Helligkeit und Farbe als Zahl.
    """
    if set(arguments) - {"domain", "service", "entity_id", "data"}:
        return False
    domain, service = arguments.get("domain"), arguments.get("service")
    if (not isinstance(domain, str) or not isinstance(service, str)
            or domain not in DIRECT_DOMAINS or domain in PROTECTED_DOMAINS
            or service not in DIRECT_SERVICES):
        return False
    entity = arguments.get("entity_id")
    if not isinstance(entity, str):
        return False
    ziele = _entities(entity)
    if not 1 <= len(ziele) <= MAX_DIRECT_TARGETS or any(
            not ENTITY_RE.fullmatch(z) or not z.startswith(domain + ".") for z in ziele):
        return False
    data = arguments.get("data")
    if data in (None, {}):
        return True
    if domain != "light" or not isinstance(data, dict):
        return False
    for key, wert in data.items():
        if key == "rgb_color":
            if not (isinstance(wert, list) and len(wert) == 3 and all(
                    isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 255
                    for x in wert)):
                return False
        elif key in DIRECT_LIGHT_DATA:
            niedrig, hoch = DIRECT_LIGHT_DATA[key]
            if (isinstance(wert, bool) or not isinstance(wert, int | float)
                    or not niedrig <= wert <= hoch):
                return False
        else:
            return False
    return True


STATES_TTL = 10.0


_states_cache: dict[tuple[str, str, str], tuple[float, list[Entity]]] = {}
_states_lock = threading.Lock()
_states_generation = 0
_state_fills: weakref.WeakValueDictionary[tuple[str, str, str], Any] = weakref.WeakValueDictionary()
MAX_STATE_CACHES = 128


def forget_states(profile: Path | str | None = None) -> None:
    """Zustaende bei Aenderungen und beim Loeschen eines Profils vergessen."""
    global _states_generation

    scope = str(Path(profile).resolve()) if profile is not None else None
    with _states_lock:
        _states_generation += 1
        for key in list(_states_cache):
            if scope is None or key[0] == scope:
                _states_cache.pop(key, None)


MAX_ENTITIES = 60


class HomeAssistantError(RuntimeError):
    """Etwas an der Verbindung oder der Anfrage stimmt nicht."""


@dataclass
class Entity:
    """Ein Geraet oder Wert aus Home Assistant."""

    entity_id: str
    state: str
    name: str = ""
    unit: str = ""
    changed: str = ""

    @property
    def domain(self) -> str:
        return self.entity_id.split(".", 1)[0]

    def as_dict(self) -> dict[str, str]:
        out = {"entity_id": self.entity_id, "name": self.name, "state": self.state}
        if self.unit:
            out["unit"] = self.unit
        if self.changed:
            out["changed"] = self.changed
        return out

    def __str__(self) -> str:
        value = f"{self.state} {self.unit}".strip()
        return f"{self.name or self.entity_id}: {value}"


def normalize_url(url: str) -> str:
    """Macht aus "192.168.1.5" oder "ha.local" eine benutzbare Adresse."""
    url = (url or "").strip().rstrip("/")
    if not url:
        return ""
    if "://" not in url:
        url = f"http://{url}"

    from urllib.parse import urlparse

    if any(ord(zeichen) < 33 or ord(zeichen) == 127 for zeichen in url):
        return ""
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    if (parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment):
        return ""
    if parsed.netloc.endswith(":"):
        # 19.0.1: "host:" ohne Zahl -- vorher wurde daraus "http://host::{port}".
        parsed = parsed._replace(netloc=parsed.netloc.rstrip(":"))
        url = parsed.geturl()
    if port is None and parsed.scheme == "http" and parsed.hostname:
        url = parsed._replace(netloc=f"{parsed.netloc}:{HA_PORT}").geturl()
    return url


class HomeAssistant:
    """Schmaler Client fuer die REST-Schnittstelle."""

    def __init__(self, url: str, token: str, timeout: float = 10.0, *,
                 profile: Path | str | None = None) -> None:
        self.url = normalize_url(url)
        self.token = (token or "").strip()
        self.timeout = timeout
        self._scope = str(Path(profile).resolve()) if profile is not None else ""

    def _cache_key(self) -> tuple[str, str, str]:
        return self._scope, self.url, hashlib.sha256(self.token.encode("utf-8")).hexdigest()

    @property
    def configured(self) -> bool:
        return bool(self.url and self.token)

    def _request(self, method: str, path: str, payload: Any = None) -> Any:
        if not self.configured:
            raise HomeAssistantError(
                "Home Assistant ist nicht eingerichtet. `aquaticy connect-ha` verbindet dich."
            )
        try:
            response = httpx.request(
                method,
                f"{self.url}/api/{path.lstrip('/')}",
                headers={"Authorization": f"Bearer {self.token}"},
                json=payload,
                timeout=self.timeout,

                trust_env=False,
            )
        except httpx.HTTPError as exc:
            raise HomeAssistantError(f"{self.url} nicht erreichbar: {exc}") from exc
        except (httpx.InvalidURL, ValueError, UnicodeError) as exc:
            raise HomeAssistantError("Die Adresse von Home Assistant ist ungültig.") from exc
        if response.status_code == 401:
            raise HomeAssistantError(
                "Das Zugriffstoken wird abgelehnt. Ein neues gibt es in Home Assistant "
                "unter Profil - Sicherheit - Langlebige Zugriffstokens."
            )
        if response.status_code == 404:
            raise HomeAssistantError(f"Unbekannter Aufruf: {path}")
        if not 200 <= response.status_code < 300:
            raise HomeAssistantError(f"Home Assistant antwortet mit {response.status_code}.")
        try:
            return response.json()
        except ValueError:
            return response.text

    def ping(self) -> str:
        """Prueft die Verbindung und gibt die Version zurueck."""
        self._request("GET", "/")
        config = self._request("GET", "config")
        if not isinstance(config, dict) or not isinstance(config.get("version"), str):
            raise HomeAssistantError("Unter dieser Adresse antwortet keine Home-Assistant-API.")
        name = str(config.get("location_name") or "")
        version = str(config["version"])
        if not version.strip():
            raise HomeAssistantError("Home Assistant hat keine gültige Version geliefert.")
        return f"{name} {version}".strip()

    def states(self, *, fresh: bool = False) -> list[Entity]:
        with _states_lock:
            lock = _state_fills.setdefault(self._cache_key(), threading.RLock())
        with lock:
            return self._states(fresh=fresh)

    def _states(self, *, fresh: bool = False) -> list[Entity]:
        """Alle Entitaeten mit ihrem aktuellen Zustand.

        Kurz zwischengespeichert -- siehe :data:`STATES_TTL`.
        """
        key = self._cache_key()
        with _states_lock:
            now = time.monotonic()
            for expired, (at, _) in list(_states_cache.items()):
                if now - at >= STATES_TTL:
                    _states_cache.pop(expired, None)
            cached = _states_cache.get(key)
            if cached and not fresh:
                return [replace(entity) for entity in cached[1]]
            generation = _states_generation
        raw = self._request("GET", "states")
        if not isinstance(raw, list):
            raise HomeAssistantError("Unerwartete Antwort auf die Zustandsabfrage.")
        entities = [_entity(item) for item in raw if isinstance(item, dict)]
        with _states_lock:
            if generation == _states_generation:
                _states_cache.pop(key, None)
                while len(_states_cache) >= MAX_STATE_CACHES:
                    _states_cache.pop(next(iter(_states_cache)))
                _states_cache[key] = (time.monotonic(), [replace(entity) for entity in entities])
        return entities

    def find(self, search: str = "", domain: str = "", limit: int = MAX_ENTITIES) -> list[Entity]:
        """Sucht Entitaeten nach Name, Kennung oder Bereich."""
        needle = (search or "").strip().lower()
        wanted = (domain or "").strip().lower()
        found = []
        for entity in self.states():
            if wanted and entity.domain != wanted:
                continue
            if needle and needle not in f"{entity.entity_id} {entity.name}".lower():
                continue
            found.append(entity)
        return found[: max(1, limit)]

    def domains(self) -> dict[str, int]:
        """Welche Bereiche gibt es, und wie viele Entitaeten je Bereich?"""
        counts: dict[str, int] = {}
        for entity in self.states():
            counts[entity.domain] = counts.get(entity.domain, 0) + 1
        return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))

    def call(self, domain: str, service: str, entity_id: str = "", data: Any = None) -> list[Any]:
        """Ruft einen Dienst auf, etwa `light.turn_on`.

        Raises:
            HomeAssistantError: Wenn Bereich, Dienst oder Ziel nicht zusammenpassen
                (siehe :func:`check_call`).
        """
        payload = check_call(domain, service, entity_id, data)
        result = self._request("POST", f"services/{domain}/{service}", payload)

        forget_states(self._scope or None)
        return result if isinstance(result, list) else []


def _entities(value: Any) -> list[str]:
    if isinstance(value, str):
        return [teil.strip() for teil in value.split(",") if teil.strip()]
    if isinstance(value, list | tuple):
        return [str(teil).strip() for teil in value]
    return [str(value)]


def check_call(domain: str, service: str, entity_id: str = "", data: Any = None) -> dict[str, Any]:
    """Prueft einen Dienstaufruf und gibt die Nutzlast zurueck.

    Bereich und Dienst muessen reine Namen sein, und jedes Ziel muss im
    selben Bereich liegen: ``light.turn_on`` schaltet Lichter, nie ein
    Schloss. Ziele ueber Raum, Geraet oder Etikett gibt es nicht -- sie
    wuerden alles darin schalten.

    Raises:
        HomeAssistantError: Bei allem, was nicht genau so aussieht.
    """
    if not NAME_RE.fullmatch(domain or "") or not NAME_RE.fullmatch(service or ""):
        raise HomeAssistantError(
            "Bereich und Dienst duerfen nur aus Kleinbuchstaben, Ziffern und _ bestehen.")
    if data is not None and not isinstance(data, dict):
        raise HomeAssistantError("Zusatzdaten müssen ein JSON-Objekt sein.")
    payload: dict[str, Any] = dict(data) if isinstance(data, dict) else {}
    verboten = sorted(TARGET_KEYS & set(payload))
    if verboten:
        raise HomeAssistantError(
            f"Ziele über {', '.join(verboten)} gibt es nicht. Nenne einzelne Entitäten.")
    ziele = _entities(entity_id) if entity_id else []
    if "entity_id" in payload:
        ziele += _entities(payload["entity_id"])
    if not ziele:
        raise HomeAssistantError("Nenne die einzelnen Entitäten, die geschaltet werden sollen.")
    for ziel in ziele:
        if not ENTITY_RE.fullmatch(ziel):
            raise HomeAssistantError(f"'{ziel[:80]}' ist keine Entität (bereich.name).")
        if ziel.split(".", 1)[0] != domain:
            raise HomeAssistantError(
                f"'{ziel}' liegt nicht im Bereich '{domain}' -- {domain}.{service} "
                "schaltet nur Entitäten aus diesem Bereich.")
    if ziele:
        payload["entity_id"] = ziele[0] if len(ziele) == 1 else ziele
    return payload


def _entity(raw: dict[str, Any]) -> Entity:
    attributes = raw.get("attributes") or {}
    if not isinstance(attributes, dict):
        attributes = {}
    return Entity(
        entity_id=str(raw.get("entity_id") or ""),
        state=str(raw.get("state") or ""),
        name=str(attributes.get("friendly_name") or ""),
        unit=str(attributes.get("unit_of_measurement") or ""),
        changed=_ortszeit(raw.get("last_changed")),
    )


def _ortszeit(roh: Any) -> str:
    """20.2.4: Home Assistant nennt UTC. Ohne Umrechnung ging das Licht "um 9:15" statt 10:15 an."""
    text = str(roh or "")
    try:
        zeitpunkt = datetime.fromisoformat(text)
        if zeitpunkt.tzinfo is None:
            zeitpunkt = zeitpunkt.replace(tzinfo=UTC)
        return zeitpunkt.astimezone(zeit.BERLIN).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError):
        return text[:19].replace("T", " ")


def from_settings(settings: Any) -> HomeAssistant:
    """Baut den Client aus den Einstellungen."""
    return HomeAssistant(getattr(settings, "ha_url", ""), getattr(settings, "ha_token", ""),
                         profile=getattr(settings, "data_dir", None))


def discover(subnet: str = "", timeout: float = 1.0) -> list[str]:
    """Sucht erreichbare Instanzen -- erst die ueblichen Namen, dann das Netz.

    Der Namensweg kostet Millisekunden und trifft in den meisten Haushalten;
    der Netzdurchlauf ist der Rueckfall fuer alle anderen.
    """
    found: list[str] = []
    for url in COMMON_URLS:
        host = url.split("://", 1)[1].split(":")[0]
        try:
            import socket

            address = dns_lookup.call(socket.gethostbyname, host)
        except OSError:
            continue
        import ipaddress

        from aquaticy.lan import HOME_NETWORKS, port_open

        ip = ipaddress.ip_address(address)
        if not ip.is_loopback and not any(ip in net for net in HOME_NETWORKS):
            continue
        if port_open(address, HA_PORT, timeout=timeout):
            found.append(url)

    from aquaticy.lan import NotPrivate, find_port

    try:
        for address in find_port(HA_PORT, subnet):
            candidate = f"http://{address}:{HA_PORT}"
            if candidate not in found:
                found.append(candidate)
    except (NotPrivate, ValueError):
        pass
    return found

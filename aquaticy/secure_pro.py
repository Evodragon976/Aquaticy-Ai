"""Freiwillige defensive Heimnetzpruefung und lokale ClamAV-Befunde.

Seit 14.1.3 Luna: Secure Pro ueberwacht nach Zeitplan (wie ein Coworker), liest auf Wunsch
Paket-Kopfdaten, kennt Malware-Ports und erfuellt Aufgaben wie "Melde dich bei neuen
Geraeten". In den Chat und an den Messenger geht nur Wichtiges und was eine Aufgabe
verlangt. Alles andere steht im Status, wenn du fragst.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import re
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aquaticy import dns_lookup, private_json

LOG = logging.getLogger(__name__)
_CONFIG_LOCK = threading.RLock()
RISK_PORTS = {21: "FTP", 23: "Telnet", 1433: "Microsoft SQL", 2375: "Docker-API",
              3389: "Fernwartung", 5900: "VNC", 6379: "Redis", 3306: "MySQL",
              5432: "PostgreSQL", 9200: "Elasticsearch", 11211: "Memcached",
              27017: "MongoDB"}
# Wie oft Secure Pro prueft, in Sekunden (wie bei den Coworkern waehlbar). 0 = die ganze
# Zeit: nach jeder Pruefung nur eine kurze Pause (14.1.3 Terra).
INTERVALS = (0, 30, 60, 120, 300, 900, 1800, 3600, 10800, 21600, 43200, 86400)
DEFAULT_INTERVAL = 900
CONTINUOUS_PAUSE = 5.0
# nmap prueft ein Geraet erneut, wenn es neu ist, neue Ports hat oder nach einem Tag.
NMAP_AGAIN = 86400.0
NMAP_PER_CHECK = 4
PACKET_SECONDS = 15.0
SCOPE = ("enabled", "subnet", "router", "folder")
WICHTIG, HINWEIS = "wichtig", "hinweis"
# Kennung im Messenger (14.4.4): so sieht man, dass Secure Pro schreibt.
SIGNATURE = "[Aquaticy Secure Pro]"
# 20.2.5: Befunde, die es nur in dieser einen Pruefung gibt. Kommen sie nicht an, bleiben sie
# offen -- in der naechsten Pruefung waeren sie sonst einfach weg.
EINMALIG = frozenset({"new_device", "new_port", "mac_change", "arp_spoof", "port_scan",
                      "brute_force"})
MAX_OFFEN = 100
# Zahlen und Ziele, die sich bei einem andauernden Angriff staendig aendern.
_ANZAHL = re.compile(r"\b\d+(?= (?:Ports|Geräten|Mailservern|Namen|Adressen)\b|-mal\b)|"
                     r"(?<=ins Internet auf \()[\d.]+(?=\))")


def _kern(text: str) -> str:
    """Ein Befund ohne seine Zahlen: "prüft 35 Ports" und "prüft 812 Ports" sind derselbe."""
    return _ANZAHL.sub("#", text)


def read(directory: Path) -> dict[str, Any]:
    try:
        value = json.loads((directory / "secure-pro.json").read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def scope(config: dict[str, Any]) -> dict[str, Any]:
    """Nur was festlegt, WAS geprueft wird. Zeitplan und Aufgaben gehoeren nicht dazu."""
    return {key: config.get(key) for key in SCOPE}


def config_token(config: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(scope(config), sort_keys=True).encode()).hexdigest()


def grant_active(directory: Path, config: dict[str, Any], capability: str = "") -> bool:
    current = read(directory)
    return (current.get("enabled") is True and scope(current) == scope(config)
            and (not capability or current.get(capability) is True))


def options(config: dict[str, Any]) -> dict[str, Any]:
    """Zeitplan, Paketpruefung, VM und Aufgaben -- mit sicheren Standardwerten."""
    from aquaticy import secure_tasks

    sekunden = config.get("seconds")
    if type(sekunden) is not int or sekunden not in INTERVALS:
        # Bis 14.1.3 Luna stand der Abstand in Minuten unter "interval".
        alt = config.get("interval")
        sekunden = alt * 60 if type(alt) is int and alt * 60 in INTERVALS else DEFAULT_INTERVAL
    return {
        "watch": config.get("watch", True) is not False,
        "seconds": sekunden,
        "packets": config.get("packets") is True,
        "vm": config.get("vm") is True,
        "nmap": config.get("nmap") is True,
        # Auftraege aus dem eigenen WhatsApp/Signal-Chat ("Secure Pro prüfen"), 14.4.4.
        "messenger": config.get("messenger") is True,
        # Bekannte Geraete mit Namen (15.0.0): MAC oder IP -> Name.
        "known": _known(config.get("known")),
        "tasks": secure_tasks.clean(config.get("tasks", [])),
    }


def _known(roh: Any) -> dict[str, str]:
    from aquaticy.secure_devices import clean_known

    return clean_known(roh)


def name_device(directory: Path, address: str, mac: str, name: str) -> dict[str, str]:
    """Merkt sich ein Geraet mit Namen -- leerer Name vergisst es wieder.

    Raises:
        ValueError: Secure Pro ist aus oder das Geraet liegt ausserhalb der Freigabe.
    """
    with _CONFIG_LOCK:
        import ipaddress

        from aquaticy.secure_devices import clean_name, known_key

        config = read(directory)
        if config.get("enabled") is not True:
            raise ValueError("Gib zuerst dein Netz in den Secure-Pro-Einstellungen frei.")
        try:
            if ipaddress.IPv4Address(str(address)) not in ipaddress.IPv4Network(config["subnet"]):
                raise ValueError
        except (ValueError, KeyError) as exc:
            raise ValueError("Das Gerät liegt außerhalb des freigegebenen Netzes.") from exc
        neu = options(config)
        schluessel = known_key({"address": str(address), "mac": str(mac or "")})
        sauber = clean_name(name)
        if sauber:
            if schluessel not in neu["known"] and len(neu["known"]) >= 256:
                raise ValueError("Höchstens 256 bekannte Geräte.")
            neu["known"][schluessel] = sauber
        else:
            neu["known"].pop(schluessel, None)
        private_json.write(directory / "secure-pro.json", {**scope(config), **neu})
        return neu["known"]


def history_path(directory: Path) -> Path:
    return directory / "secure-pro-log.json"


def read_history(directory: Path) -> dict[str, Any]:
    """Verlauf: Befunde mit Zeit und die letzten Sicherheitswerte (lokal, nur fuer dich)."""
    try:
        daten = json.loads(history_path(directory).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"events": [], "scores": []}
    if not isinstance(daten, dict):
        return {"events": [], "scores": []}
    raw_events, raw_scores = daten.get("events"), daten.get("scores")
    def valid_time(value: Any) -> bool:
        return type(value) in (int, float) and 0 <= value <= 253402300799

    events = [{"t": e["t"], "level": e["level"], "text": e["text"][:500]}
              for e in raw_events if isinstance(e, dict) and valid_time(e.get("t"))
              and e.get("level") in (WICHTIG, HINWEIS) and isinstance(e.get("text"), str)][-300:] \
        if isinstance(raw_events, list) else []
    scores = [s for s in raw_scores if isinstance(s, list) and len(s) == 2
              and valid_time(s[0])
              and type(s[1]) is int and 0 <= s[1] <= 100][-60:] \
        if isinstance(raw_scores, list) else []
    return {"events": events, "scores": scores}


def configure(directory: Path, subnet: str, folder: str = "", *, router: str = "") -> None:
    with _CONFIG_LOCK:
        from aquaticy.lan import parse_subnet

        network = parse_subnet(subnet)
        if network.num_addresses > 256:
            raise ValueError("Secure Pro prüft höchstens 256 Adressen.")
        if router:
            import ipaddress

            from aquaticy.network_router import private_address

            router = private_address(router)
            if ipaddress.IPv4Address(router) not in network:
                raise ValueError("Der Router muss im freigegebenen Netz liegen.")
        target = Path(folder).expanduser().resolve() if folder else None
        if target is not None and (not target.is_dir() or not shutil.which("clamscan")):
            raise ValueError("Für lokale Dateien braucht Secure Pro einen Ordner und ClamAV.")
        vorher = read(directory)
        private_json.write(directory / "secure-pro.json", {
            **(options(vorher) if vorher.get("enabled") is True else {}),
            "enabled": True, "subnet": str(network), "router": router,
            "folder": str(target) if target else ""})


def disable(directory: Path) -> None:
    """Widerruft die Freigabe und loescht den Verlauf atomar gegenueber laufenden Scans."""
    with _CONFIG_LOCK:
        (directory / "secure-pro.json").unlink(missing_ok=True)
        history_path(directory).unlink(missing_ok=True)
        (directory / "secure-pro-report.json").unlink(missing_ok=True)


def set_options(directory: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Aendert Zeitplan, Paketpruefung, nmap und VM-Nutzung.

    Raises:
        ValueError: Secure Pro ist aus, oder ein Wert ist ungueltig.
    """
    with _CONFIG_LOCK:
        config = read(directory)
        if config.get("enabled") is not True:
            raise ValueError("Gib zuerst dein Netz in den Secure-Pro-Einstellungen frei.")
        neu = options(config)
        for key in ("watch", "packets", "vm", "nmap", "messenger"):
            if key in payload:
                if not isinstance(payload[key], bool):
                    raise ValueError("Wähle an oder aus.")
                neu[key] = payload[key]
        if "seconds" in payload:
            wert = payload["seconds"]
            if type(wert) is not int or wert not in INTERVALS:
                raise ValueError("Wähle einen der angebotenen Abstände.")
            neu["seconds"] = wert
        private_json.write(directory / "secure-pro.json", {**scope(config), **neu})
        return neu


def add_task(directory: Path, text: str) -> dict[str, Any]:
    """Neue Aufgabe. Raises ValueError, wenn sie nicht verstaendlich ist."""
    with _CONFIG_LOCK:
        from aquaticy import secure_tasks

        config = read(directory)
        if config.get("enabled") is not True:
            raise ValueError("Gib zuerst dein Netz in den Secure-Pro-Einstellungen frei.")
        neu = options(config)
        if len(neu["tasks"]) >= secure_tasks.MAX_TASKS:
            raise ValueError("Höchstens 20 Aufgaben.")
        aufgabe = secure_tasks.parse(text)
        if aufgabe["host"]:
            import ipaddress

            if ipaddress.IPv4Address(aufgabe["host"]) not in ipaddress.IPv4Network(
                    config["subnet"]):
                raise ValueError("Das Gerät liegt außerhalb des freigegebenen Netzes.")
        neu["tasks"].append(aufgabe)
        private_json.write(directory / "secure-pro.json", {**scope(config), **neu})
        return aufgabe


def remove_task(directory: Path, task_id: str) -> bool:
    with _CONFIG_LOCK:
        config = read(directory)
        if config.get("enabled") is not True:
            return False
        neu = options(config)
        rest = [task for task in neu["tasks"] if task["id"] != str(task_id)]
        if len(rest) == len(neu["tasks"]):
            return False
        neu["tasks"] = rest
        private_json.write(directory / "secure-pro.json", {**scope(config), **neu})
        return True


def own_addresses(router: str = "") -> frozenset[str]:
    """Adressen dieses Rechners -- seine eigenen Pruefungen sind kein Angriff."""
    adressen: set[str] = set()
    with contextlib.suppress(OSError):
        adressen.update(dns_lookup.call(socket.gethostbyname_ex, socket.gethostname())[2])
    if router:
        with contextlib.suppress(OSError), socket.socket(socket.AF_INET,
                                                         socket.SOCK_DGRAM) as probe:
            probe.connect((router, 9))
            adressen.add(probe.getsockname()[0])
    return frozenset(a for a in adressen if not a.startswith("127."))


class Watcher:
    def __init__(self, directory: Path, notify: Callable[[str], bool | None],
                 report: Callable[[str], bool] | None = None) -> None:
        self.directory = directory
        self.notify = notify
        self.report = report
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.known: set[str] | None = None
        self.announced: set[str] = set()
        # 15.5.5: getrennt -- was im Chat steht, kann am Messenger noch fehlen.
        self.messaged: set[str] = set()
        # 20.2.5: Was auf einem Weg noch aussteht -- Text und ob es ihn nur einmal gab.
        self._offen: dict[str, dict[str, bool]] = {"Chat": {}, "Messenger": {}}
        self._delivery_progress: dict[str, tuple[str, set[int]]] = {}
        self.wake = threading.Event()
        self.last_findings: list[str] = []
        self.important: list[str] = []
        self.events: list[dict[str, Any]] = []
        self.last_checked = 0.0
        self.next_check = 0.0
        self.positives: list[str] = []
        self.packet_status = ""
        self.error = ""
        self.scanning = False
        self._network = ""
        self._result_subnet = ""
        self._configuration = ""
        self.devices: list[dict[str, Any]] = []
        self._inventory: dict[str, dict[str, Any]] | None = None
        self._offline: set[str] = set()
        self._history_inventory: dict[str, dict[str, Any]] = {}
        self._requested = 0.0
        self._fehler_gemeldet = False
        self._logged: set[str] = set()
        self.score: int | None = None
        self.grade = ""
        self.trend = 0
        self._upnp: tuple[float, list[str]] = (0.0, [])
        self._nmap_seen: dict[str, tuple[float, tuple[int, ...]]] = {}
        self._nmap_services: dict[str, list[str]] = {}
        self._nmap_hosts: dict[str, dict[str, Any]] = {}
        self._nmap_events: list[dict[str, Any]] = []
        self.nmap_status = ""
        self._lock = threading.Lock()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {"findings": list(self.last_findings), "positives": list(self.positives),
                    "important": list(self.important),
                    "events": [dict(item) for item in self.events],
                    "checked": self.last_checked, "next_check": self.next_check,
                    "scanning": self.scanning, "error": self.error,
                    "packet_status": self.packet_status, "nmap_status": self.nmap_status,
                    "score": self.score, "grade": self.grade, "trend": self.trend,
                    "scope": self._result_subnet, "configuration": self._configuration,
                    "devices": [{**item, "ports": list(item["ports"])} for item in self.devices]}

    def start(self) -> None:
        with self._lock:
            if read(self.directory).get("enabled") is not True:
                return
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._run, name="aquaticy-secure-pro",
                                               daemon=True)
                self.thread.start()

    def request(self) -> bool:
        with self._lock:
            now = time.monotonic()
            if self._requested and now - self._requested < 60:
                return False
            self._requested = now
        self.wake.set()
        self.start()
        return True

    def stop(self) -> None:
        self.stop_event.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=3)

    def _packets(self, config: dict[str, Any], network: str,
                 known: dict[str, str]) -> list[dict[str, Any]]:
        """Liest kurz Kopfdaten und sucht Angriffe. Fehlt das Recht, steht das im Status."""
        from aquaticy import secure_packets

        if not options(config)["packets"]:
            with self._lock:
                self.packet_status = ""
            return []
        router = str(config.get("router") or "")
        def allowed() -> bool:
            return (not self.stop_event.is_set()
                    and grant_active(self.directory, config, "packets"))
        try:
            records = secure_packets.capture(PACKET_SECONDS, subnet=network, allowed=allowed)
        except secure_packets.Unavailable as exc:
            with self._lock:
                self.packet_status = str(exc)
            return []
        if not allowed():
            return []
        events = secure_packets.analyze(records, network, router=router, known_macs=known,
                                        own=own_addresses(router))
        with self._lock:
            self.packet_status = secure_packets.summary(records, PACKET_SECONDS)
        return events

    def _nmap(self, config: dict[str, Any], network: str,
              devices: list[Any]) -> list[dict[str, Any]]:
        """nmap-Schwachstellenpruefung fuer neue oder geaenderte Geraete (14.1.3 Terra).

        Je Pruefung hoechstens NMAP_PER_CHECK Geraete; jedes hoechstens einmal am Tag, ausser
        es hat neue Ports. Ergebnisse alter Laeufe bleiben als Befund, bis das Geraet wieder
        geprueft wurde.
        """
        from aquaticy import secure_nmap

        if not options(config)["nmap"]:
            with self._lock:
                self.nmap_status = ""
            return []
        if not secure_nmap.available():
            with self._lock:
                self.nmap_status = "nmap fehlt. Installiere es mit: sudo apt install nmap"
            return []
        jetzt = time.time()
        faellig = []
        for device in devices:
            ports = tuple(sorted(device.ports))
            zuletzt = self._nmap_seen.get(device.address)
            if zuletzt is None or zuletzt[1] != ports or jetzt - zuletzt[0] > NMAP_AGAIN:
                faellig.append((zuletzt[0] if zuletzt else 0.0, device.address, ports))
        faellig.sort()
        ziele = faellig[:NMAP_PER_CHECK]
        if ziele:
            try:
                ergebnis = secure_nmap.run(
                    network, [z[1] for z in ziele], "schwachstellen",
                    allowed=lambda: (not self.stop_event.is_set()
                                     and grant_active(self.directory, config, "nmap")))
            except (secure_nmap.NmapError, ValueError) as exc:
                if not grant_active(self.directory, config, "nmap"):
                    return []
                with self._lock:
                    self.nmap_status = str(exc)
                return self._nmap_events
            if not grant_active(self.directory, config, "nmap"):
                return []
            gefunden = {host["address"]: host for host in ergebnis["hosts"]}
            for _, address, ports in ziele:
                self._nmap_seen[address] = (jetzt, ports)
                host = gefunden.get(address, {"address": address, "ports": []})
                self._nmap_services[address] = [
                    f"{p['port']}/{p['proto']} " + " ".join(
                        x for x in (p["service"], p["product"], p["version"]) if x)
                    for p in host["ports"]][:30]
                self._nmap_hosts[address] = host
        aktiv = {device.address for device in devices}
        self._nmap_hosts = {a: h for a, h in self._nmap_hosts.items() if a in aktiv}
        self._nmap_events = secure_nmap.events(list(self._nmap_hosts.values()))
        with self._lock:
            self.nmap_status = (f"nmap: {len(self._nmap_hosts)} Geräte mit sicheren "
                                "Prüfskripten untersucht. Kein Treffer heißt nicht sicher.")
        return self._nmap_events

    def tick(self) -> list[str]:
        from aquaticy import lan, secure_tasks
        from aquaticy.secure_knowledge import MALWARE_PORTS
        from aquaticy.secure_packets import STRONG_PORTS

        config = read(self.directory)
        if config.get("enabled") is not True or self.stop_event.is_set():
            return []
        token = config_token(config)
        with self._lock:
            if self._configuration != token:
                self._configuration = token
                self.announced.clear()
                self.messaged.clear()
                self._offen = {"Chat": {}, "Messenger": {}}
                self._delivery_progress.clear()
                self.last_findings = []
                self.important = []
                self.events = []
                self.positives = []
                self.last_checked = 0
                self.error = ""
                self.devices = []
                self._inventory = None
                self._offline = set()
                self._history_inventory.clear()
                self._nmap_seen = {}
                self._nmap_services = {}
                self._nmap_hosts = {}
                self._nmap_events = []
                self._upnp = (0.0, [])
                self._logged.clear()
                self.score, self.grade, self.trend = None, "", 0
        network = lan.parse_subnet(config.get("subnet", ""))
        if network.num_addresses > 256:
            raise ValueError("Netz zu groß.")
        if str(network) != self._network:
            self.known = None
            self.announced.clear()
            self.messaged.clear()
            self._offen = {"Chat": {}, "Messenger": {}}
            self._network = str(network)
        from aquaticy.secure_network import neighbours

        vorher_macs: dict[str, str] = {}
        if options(config)["packets"]:
            vorher_macs = {address: str(item.get("mac") or "") for address, item in
                           (self._inventory or {}).items() if item.get("mac")}
            if not vorher_macs:
                vorher_macs = {item["address"]: item["mac"]
                               for item in neighbours(str(network))}
        packet_events = self._packets(config, str(network), vorher_macs)
        if not grant_active(self.directory, config) or self.stop_event.is_set():
            return []
        ports = tuple(sorted(set(lan.FULL_PORTS) | set(RISK_PORTS) | set(MALWARE_PORTS)))
        devices = lan.scan(str(network), quick=False, with_titles=False, with_names=False,
                           ports=ports, allowed=lambda: (
                               not self.stop_event.is_set()
                               and grant_active(self.directory, config)))
        if not grant_active(self.directory, config) or self.stop_event.is_set():
            return []
        inventory = {item["address"]: item for item in neighbours(str(network))}
        for device in devices:
            item = inventory.setdefault(device.address, {"address": device.address, "mac": ""})
            item.update(ports=list(device.ports), active=True, source="TCP-Antwort")
        # Jeder Befund hat eine Stufe: Wichtiges geht in Chat und Messenger, Hinweise
        # stehen nur im Status.
        befunde: dict[str, dict[str, Any]] = {}

        beteiligt: dict[str, list[str]] = {}

        def befund(text: str, kind: str, level: str, host: str = "", port: int = 0) -> None:
            alt = befunde.get(text)
            if alt is None or (level == WICHTIG and alt["level"] != WICHTIG):
                befunde[text] = {"kind": kind, "level": level, "text": text, "host": host,
                                 "port": port}

        # Geraete erkennen und benennen (15.0.0): Hersteller, Art, bekannter Name.
        from aquaticy import secure_devices

        bekannt = options(config)["known"]
        router_ip = str(config.get("router") or "")
        for item in inventory.values():
            item.update(secure_devices.describe(item, router_ip))
            name = bekannt.get(secure_devices.known_key(item)) or bekannt.get(item["address"])
            if name:
                item["name"] = name
            else:
                item.pop("name", None)

        def bekanntes(address: str) -> bool:
            return bool(inventory.get(address, {}).get("name"))

        def merkmal(address: str) -> str:
            item = inventory.get(address, {})
            was = item.get("vendor") or item.get("kind") or ""
            return f" ({was})" if was else ""

        ereignisse: list[dict[str, Any]] = []
        positives = [("Der Prüfbereich bleibt privat und umfasst 1 Adresse."
                      if network.num_addresses == 1 else
                      "Der Prüfbereich bleibt privat und umfasst "
                      f"{network.num_addresses} Adressen.")]
        changed = False
        router = str(config.get("router") or "")
        if self._inventory is not None:
            for address, item in inventory.items():
                old = self._history_inventory.get(address)
                if old is None and bekanntes(address):
                    pass
                elif old is None:
                    befund(f"Neu in der lokalen Beobachtung: {address}{merkmal(address)}. "
                           "Das kann ein eigenes Gerät oder ein alter Nachbareintrag sein.",
                           "new_device", HINWEIS, address)
                elif old.get("mac") and item.get("mac") and old["mac"] != item["mac"]:
                    changed = True
                    if address == router:
                        befund(f"Die Hardware-Adresse des Routers {address} hat sich "
                               f"geändert. Das kann ARP-Spoofing sein. Prüfe, ob du den "
                               "Router getauscht hast.", "arp_spoof", WICHTIG, address)
                    befund(f"Geänderte Geräteadresse bei {address}. "
                           "Prüfe DHCP und das Gerät; das allein belegt keinen Angriff.",
                           "mac_change", HINWEIS, address)
                if old and old.get("active") and item.get("active"):
                    added = sorted(set(item["ports"]) - set(old["ports"]))
                    if added:
                        changed = True
                        riskant = any(p in RISK_PORTS or p in MALWARE_PORTS for p in added)
                        befund(f"Neue antwortende Dienste bei {address}: {added}. "
                               "Prüfe, ob du diese Änderung erwartet hast.",
                               "new_port", WICHTIG if riskant else HINWEIS, address, added[0])
                        ereignisse.extend({"kind": "new_port", "level": HINWEIS, "text": "",
                                           "host": address, "port": port} for port in added)
        current = {d.address for d in devices}
        if self.known is not None:
            for ip in sorted(current - self._history_inventory.keys() - self.known):
                if not bekanntes(ip):
                    befund(f"Neues Gerät: {ip}{merkmal(ip)}", "new_device", HINWEIS, ip)
            for ip in sorted(self.known - current):
                self._offline.add(ip)
                ereignisse.append({"kind": "device_offline", "level": HINWEIS, "host": ip,
                                   "port": 0, "text": f"{ip} antwortet nicht mehr."})
            for ip in sorted(current & self._offline):
                self._offline.discard(ip)
                ereignisse.append({"kind": "device_online", "level": HINWEIS, "host": ip,
                                   "port": 0, "text": f"{ip} antwortet wieder."})
            if current and current == self.known and not changed:
                positives.append("Die erreichbaren Geräte sind seit der letzten Prüfung "
                                 "unverändert.")
        if devices:
            if not any(set(device.ports) & set(RISK_PORTS) for device in devices):
                positives.append(
                    "Bei einem erreichbaren Gerät antwortet keiner der geprüften Risikodienste."
                    if len(devices) == 1 else
                    f"Bei {len(devices)} erreichbaren Geräten antwortet keiner der "
                    "geprüften Risikodienste.")
            if not any(set(device.ports) & {21, 23} for device in devices):
                positives.append("Bei den erreichbaren Geräten antworten weder FTP noch Telnet.")
            if not any(set(device.ports) & set(MALWARE_PORTS) for device in devices):
                positives.append("Kein Gerät antwortet auf einem der bekannten Malware-Ports.")
            tls_ports = sum(bool(set(device.ports) & {443, 8443}) for device in devices)
            if tls_ports:
                positives.append(
                    ("Bei einem Gerät antwortet Port 443 oder 8443. "
                     "Dort sind oft verschlüsselte Weboberflächen erreichbar. "
                     "TLS und Zertifikate wurden nicht geprüft.") if tls_ports == 1 else
                    (f"Bei {tls_ports} Geräten antwortet Port 443 oder 8443. "
                     "Dort sind oft verschlüsselte Weboberflächen erreichbar. "
                     "TLS und Zertifikate wurden nicht geprüft."))
        else:
            befund("Keine Geräte über die geprüften TCP-Ports erreichbar. "
                   "Prüfe Netz, Router und Container-Anbindung. "
                   "Das ist kein sauberes Ergebnis.", "error", WICHTIG)
        for device in devices:
            for port in device.ports:
                if port in RISK_PORTS:
                    befund(f"Prüfhinweis: {device.address}, {RISK_PORTS[port]} "
                           f"(Port {port}). "
                           "Offen heißt nicht verwundbar oder infiziert.",
                           "risk_port", WICHTIG, device.address, port)
                elif port in MALWARE_PORTS:
                    name = MALWARE_PORTS[port][0]
                    befund(f"Verdacht: {device.address} antwortet auf Port {port} ({name}). "
                           "Das kann auch ein harmloses Programm sein. Prüfe, was dort läuft.",
                           "malware", WICHTIG if port in STRONG_PORTS else HINWEIS,
                           device.address, port)
        for event in packet_events if grant_active(self.directory, config, "packets") else []:
            befund(event["text"], event["kind"], event["level"], event["host"], event["port"])
            beteiligt[event["text"]] = list(event.get("others", ()))
            if event.get("dns_names"):
                befunde[event["text"]]["dns_names"] = list(event["dns_names"])
        for event in self._nmap(config, str(network), devices):
            befund(event["text"], event["kind"], event["level"], event["host"], event["port"])
        for address, dienste in self._nmap_services.items():
            if address in inventory:
                inventory[address]["services"] = list(dienste)
        # UPnP am Router (15.0.0): mit dem nmap-Schalter, hoechstens einmal je Stunde.
        if router_ip and options(config)["nmap"] and time.time() - self._upnp[0] > 3600:
            try:
                self._upnp = (time.time(), secure_devices.upnp_gateways(str(network),
                    router_ip, 1.5, allowed=lambda: (
                        not self.stop_event.is_set()
                        and grant_active(self.directory, config, "nmap"))))
            except (OSError, ValueError):
                self._upnp = (time.time(), [])
        for gateway in self._upnp[1] if options(config)["nmap"] else []:
            befund(f"UPnP ist an bei {gateway}. Geräte können damit selbst Ports ins "
                   "Internet öffnen. Schalte UPnP am Router aus, wenn du es nicht brauchst.",
                   "upnp", HINWEIS, gateway)
        if not grant_active(self.directory, config) or self.stop_event.is_set():
            return []
        folder = config.get("folder", "")
        target = Path(folder) if folder else None
        result: subprocess.CompletedProcess[str] | None = None
        if target and (not target.is_dir() or target.resolve() != target):
            befund("Der freigegebene Dateiordner wurde verschoben oder ersetzt. "
                   "Die Dateiprüfung ist nicht erfolgt. Gib den Ordner erneut frei.",
                   "error", WICHTIG)
        elif folder and not shutil.which("clamscan"):
            befund("ClamAV fehlt. Die freigegebene Dateiprüfung ist nicht erfolgt. "
                   "Installiere ClamAV erneut.", "error", WICHTIG)
        elif target:
            try:
                result = subprocess.run(
                    ["clamscan", "--recursive", "--infected", "--no-summary",
                     "--follow-dir-symlinks=0", "--follow-file-symlinks=0",
                     "--max-filesize=20M", "--max-scansize=100M", "--max-files=10000",
                     str(target)], capture_output=True, encoding="utf-8",
                    # 20.2.4: Dateinamen koennen beliebige Bytes enthalten. Hiess eine infizierte
                    # Datei "M\\xfcller.exe", brach vorher die ganze Pruefung ab -- ohne Meldung.
                    errors="replace", timeout=120, check=False)
            except (subprocess.TimeoutExpired, OSError):
                # 19.0.1: Vorher warf das den ganzen Durchgang weg -- auch alle Netzbefunde,
                # und neue Geraete oder Ports fielen nie auf, solange der Ordner gross war.
                result = None
                befund("Die ClamAV-Prüfung dauerte zu lange oder brach ab. Es liegt kein "
                       "sauberes Ergebnis vor.", "error", WICHTIG)
        if result is not None:
            with _CONFIG_LOCK:
                if self.stop_event.is_set() or config_token(read(self.directory)) != token:
                    return []
                private_json.write(self.directory / "secure-pro-report.json", {
                    "status": result.returncode, "scanned_at": int(time.time()),
                    "truncated": len(result.stdout) > 50000, "findings": result.stdout[:50000]})
            if result.returncode == 1:
                befund("ClamAV meldet mindestens einen Malwarefund im freigegebenen "
                       "lokalen Ordner. Öffne das lokale Secure-Pro-Protokoll.",
                       "malware", WICHTIG)
            elif result.returncode != 0:
                befund("ClamAV-Prüfung fehlgeschlagen. Es liegt kein sauberes Ergebnis vor.",
                       "error", WICHTIG)
            else:
                positives.append("ClamAV meldet in den geprüften lokalen Dateien keinen Fund. "
                                 "Dateien außerhalb der Scan-Grenzen wurden nicht geprüft.")
        if self.stop_event.is_set() or config_token(read(self.directory)) != token:
            return []
        findings = set(befunde)
        # Eine TCP-Antwort ("Neues Gerät") sagt mehr als ein Eintrag der Nachbartabelle.
        alle = sorted(list(befunde.values()) + ereignisse,
                      key=lambda item: not str(item["text"]).startswith("Neues Gerät"))
        # Aufgaben: "Melde dich, wenn ...". Jede passende Beobachtung wird gemeldet.
        # Einmalig: Diesen Text gibt es nur jetzt (alles aus den Paketen und jedes Ereignis).
        einmalig = {text for text, item in befunde.items()
                    if item["kind"] in EINMALIG or text in beteiligt}
        aufgaben: list[str] = []
        gemeldet: set[tuple[str, str, str, int]] = set()
        for task in options(read(self.directory))["tasks"]:
            for event in alle:
                schluessel = (task["id"], event["kind"], event["host"], int(event["port"]))
                if schluessel in gemeldet or not secure_tasks.matches(
                        task, {**event, "others": beteiligt.get(event["text"], [])}):
                    continue
                gemeldet.add(schluessel)
                was = event["text"] or (f"{event['host']}: neuer Dienst auf Port "
                                        f"{event['port']}.")
                aufgaben.append(f"Aufgabe „{task['text']}“: {was}")
                if event["text"] not in befunde or event["text"] in einmalig:
                    einmalig.add(aufgaben[-1])
        self.known = current
        self._inventory = inventory
        for address, item in inventory.items():
            old = self._history_inventory.get(address, {})
            if not old.get("active") or item.get("active"):
                self._history_inventory[address] = dict(item)
        wichtig = sorted(text for text, item in befunde.items() if item["level"] == WICHTIG)
        aktuell = findings | set(aufgaben)
        self.announced.intersection_update({_kern(text) for text in aktuell})
        self.messaged.intersection_update({_kern(text) for text in aktuell})
        with self._lock:
            self.last_findings = sorted(findings)[:200]
            self.important = wichtig[:200]
            self.events = sorted(befunde.values(), key=lambda item: (
                item["level"] != WICHTIG, item["text"]))[:200]
            self.positives = positives
            self.last_checked = time.time()
            self._result_subnet = str(network)
            self.error = ""
            self.devices = sorted(inventory.values(), key=lambda item: tuple(
                int(part) for part in item["address"].split(".")))[:256]
        self._remember(befunde, options(read(self.directory)), config=config)
        alle_neu = list(dict.fromkeys(wichtig + aufgaben))
        new = self._faellig("Chat", alle_neu, self.announced, aktuell, einmalig)
        fehlt_messenger = self._faellig("Messenger", alle_neu, self.messaged, aktuell, einmalig)
        if ((new or fehlt_messenger) and not self.stop_event.is_set()
                and config_token(read(self.directory)) == token):
            def abwehr(texte: list[str]) -> bool:
                return any(befunde.get(text, {}).get("kind") in (
                    "malware", "arp_spoof", "port_scan", "brute_force", "risk_port",
                    "vulnerability") for text in texte)

            if new and self._deliver(new, abwehr(new), self.report, "Chat", config=config):
                self._erledigt("Chat", new, self.announced, aktuell)
            if fehlt_messenger and self._deliver(fehlt_messenger, abwehr(fehlt_messenger),
                                                 self.notify, "Messenger", config=config):
                self._erledigt("Messenger", fehlt_messenger, self.messaged, aktuell)
        return new

    def _faellig(self, name: str, neu: list[str], schon: set[str], aktuell: set[str],
                 einmalig: set[str]) -> list[str]:
        """Was auf diesem Weg noch fehlt: Neues und Einmaliges aus frueheren Pruefungen.

        20.2.5: "Ein neues Gerät ist da" gibt es nur in einer Pruefung. War der Messenger
        gerade nicht erreichbar, kam die Meldung vorher nie an.
        """
        offen = {text: nur_jetzt for text, nur_jetzt in self._offen[name].items()
                 if nur_jetzt or text in aktuell}
        kerne = {_kern(text) for text in offen}
        for text in neu:
            if _kern(text) not in schon and _kern(text) not in kerne:
                offen[text] = text in einmalig
                kerne.add(_kern(text))
        self._offen[name] = dict(list(offen.items())[-MAX_OFFEN:])
        return list(self._offen[name])[:20]

    def _erledigt(self, name: str, texte: list[str], schon: set[str],
                  aktuell: set[str]) -> None:
        """Zugestellt. Als bekannt gilt nur, was noch gilt -- sonst fehlte es beim naechsten Mal."""
        for text in texte:
            self._offen[name].pop(text, None)
        schon.update(_kern(text) for text in texte if text in aktuell)

    def _remember(self, befunde: dict[str, dict[str, Any]], gewaehlt: dict[str, Any], *,
                  config: dict[str, Any] | None = None) -> None:
        """Sicherheitswert und Verlauf (15.0.0). Der Verlauf bleibt lokal und privat."""
        from aquaticy import secure_devices

        with _CONFIG_LOCK:
            config = config if config is not None else read(self.directory)
            if self.stop_event.is_set() or not grant_active(self.directory, config):
                return
            wert, note = secure_devices.score(list(befunde.values()), self.devices, gewaehlt)
            verlauf = read_history(self.directory)
            jetzt = time.time()
            vorher = verlauf["scores"][-1] if verlauf["scores"] else None
            with self._lock:
                self.trend = wert - int(vorher[1]) if vorher else 0
                self.score, self.grade = wert, note
            neu = [item for text, item in befunde.items() if _kern(text) not in self._logged]
            if not neu and vorher and vorher[1] == wert and jetzt - float(vorher[0]) < 3600:
                return
            verlauf["events"].extend({"t": int(jetzt), "level": item["level"],
                                      "text": item["text"][:500]} for item in neu)
            if not vorher or vorher[1] != wert or jetzt - float(vorher[0]) >= 3600:
                verlauf["scores"].append([int(jetzt), wert])
            if not grant_active(self.directory, config):
                return
            try:
                private_json.write(history_path(self.directory), {
                    "events": verlauf["events"][-300:], "scores": verlauf["scores"][-60:]})
                self._logged = {_kern(text) for text in befunde}
            except OSError:
                LOG.warning("Der Secure-Pro-Verlauf ließ sich nicht speichern.")

    def rename(self, bekannt: dict[str, str]) -> None:
        """Neue Namen gleich in der Geraeteliste zeigen, nicht erst nach der Pruefung."""
        from aquaticy.secure_devices import known_key

        with self._lock:
            for item in self.devices:
                name = bekannt.get(known_key(item)) or bekannt.get(item["address"])
                if name:
                    item["name"] = name
                else:
                    item.pop("name", None)

    def _deliver(self, lines: list[str], abwehr: bool,
                 weg: Callable[[str], bool | None] | None, name: str, *,
                 config: dict[str, Any] | None = None) -> bool:
        """Meldet Wichtiges auf einem Weg (Messenger oder Chat). True, wenn es dort ankam.

        Gibt der Weg None zurueck (kein Messenger gekoppelt), gilt das als erledigt. Scheitert
        Messenger, bleibt die Meldung offen und geht bei der naechsten Pruefung erneut raus
        (15.5.5; vorher genuegte der Chat, und der Messenger bekam sie nie).
        """
        prefix = SIGNATURE + "\n"
        suffix = ("\nSchreib im Secure-Pro-Chat, was ich tun soll, zum Beispiel "
                  "„Sperre Port 4444 auf 192.168.1.20“. Jede Abwehr braucht dein Ja."
                  if abwehr else "")
        body = "\n".join(lines)
        size = 2900 - len(prefix) - len(suffix)
        if weg is None or not body:
            return False  # kein Weg: nichts zugestellt (bleibt offen, falls er dazukommt)
        digest = hashlib.sha256((body + suffix).encode()).hexdigest()
        previous = self._delivery_progress.get(name)
        done = previous[1] if previous is not None and previous[0] == digest else set()
        self._delivery_progress[name] = (digest, done)
        for offset in range(0, len(body), size):
            if self.stop_event.is_set() or (config is not None
                                            and not grant_active(self.directory, config)):
                self._delivery_progress.pop(name, None)
                return False
            if offset in done:
                continue
            message = prefix + body[offset:offset + size] + suffix
            try:
                ergebnis = weg(message)
            except Exception:
                ergebnis = False
            if ergebnis is None:
                if name == "Messenger":
                    LOG.info("Secure Pro: kein Messenger gekoppelt -- die Meldung steht im "
                             "Secure-Pro-Chat.")
                self._delivery_progress.pop(name, None)
                return True
            if not ergebnis:
                LOG.warning("Secure-Pro-Hinweis (%s) konnte nicht zugestellt werden; "
                            "nächster Versuch bei der nächsten Prüfung.", name)
                return False
            done.add(offset)
        self._delivery_progress.pop(name, None)
        return True

    def _wait_seconds(self) -> float | None:
        """Wie lange bis zur naechsten Pruefung -- None: nur auf Anfrage."""
        config = read(self.directory)
        gewaehlt = options(config)
        if not gewaehlt["watch"]:
            return None
        return float(gewaehlt["seconds"]) or CONTINUOUS_PAUSE

    def _run(self) -> None:
        while not self.stop_event.is_set():
            self.wake.clear()
            if self.stop_event.is_set():
                break
            if read(self.directory).get("enabled") is not True:
                self.next_check = 0.0
                self.wake.wait()
                continue
            try:
                with self._lock:
                    self.scanning = True
                findings = self.tick()
                self._fehler_gemeldet = False
                if findings:
                    LOG.warning("Secure Pro: %s", "; ".join(findings))
            except Exception:
                with self._lock:
                    self.error = ("Die Prüfung ist fehlgeschlagen. "
                                  "Es liegt kein sauberes Ergebnis vor.")
                LOG.warning("Secure-Pro-Prüfung fehlgeschlagen; kein sauberes Ergebnis.")
                # Nur einmal melden, bis eine Pruefung wieder klappt -- sonst kaeme bei
                # "die ganze Zeit" alle paar Sekunden dieselbe Warnung.
                if (not self.stop_event.is_set() and not self._fehler_gemeldet
                        and read(self.directory).get("enabled") is True):
                    try:
                        result = self.notify(f"{SIGNATURE} Die Prüfung ist fehlgeschlagen. "
                                    "Es liegt kein sauberes Ergebnis vor. "
                                    "Prüfe das lokale Protokoll.")
                        self._fehler_gemeldet = result is not False
                    except Exception:
                        LOG.warning("Secure-Pro-Warnung konnte nicht versendet werden.")
            finally:
                with self._lock:
                    self.scanning = False
            pause = self._wait_seconds()
            self.next_check = time.time() + pause if pause else 0.0
            if pause is None:
                self.wake.wait()
            else:
                self.wake.wait(pause)

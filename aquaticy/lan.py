"""Das eigene Netz erkunden -- ohne nmap, nur mit der Standardbibliothek.

aquaticy soll auch Fragen beantworten koennen, die nicht im Web stehen: "laeuft
mein Drucker noch", "welche Geraete haengen hier eigentlich drin", "ist Home
Assistant erreichbar". Dafuer reicht ein einfacher TCP-Verbindungstest ueber
das eigene Subnetz -- parallel, mit kurzem Zeitlimit.

Zwei Grenzen sind bewusst hart gezogen:

* **Nur private Netze.** 10/8, 172.16/12, 192.168/16 und der Tailscale-Bereich
  100.64/10. Ein Scan fremder Adressen waere weder gewollt noch in Ordnung.
* **Nur die Frage "antwortet da etwas".** aquaticy klopft an, liest den Titel
  einer Weboberflaeche und geht weiter. Keine Passwortversuche, keine
  Schwachstellensuche, keine Sicherheitspruefung.
"""

from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from aquaticy import dns_lookup

DNS_TIMEOUT = dns_lookup.TIMEOUT

KNOWN_PORTS: dict[int, str] = {
    21: "FTP",
    22: "SSH",
    23: "Telnet",
    53: "DNS",
    80: "Webseite",
    139: "Windows-Freigabe",
    443: "Webseite (verschlüsselt)",
    445: "Windows-Freigabe",
    515: "Drucker",
    554: "Kamera (RTSP)",
    631: "Drucker (IPP)",
    1883: "MQTT",
    3000: "Weboberfläche",
    3306: "MySQL",
    3389: "Windows-Fernwartung",
    5000: "Weboberfläche (Synology/UPnP)",
    5432: "PostgreSQL",
    5900: "Bildschirmfreigabe (VNC)",
    6379: "Redis",
    8006: "Proxmox",
    8080: "Weboberfläche",
    8096: "Jellyfin",
    8123: "Home Assistant",
    8443: "Weboberfläche (verschlüsselt)",
    9000: "Weboberfläche (Portainer)",
    9100: "Drucker (RAW)",
    11434: "Ollama",
    32400: "Plex",
}


QUICK_PORTS: tuple[int, ...] = (22, 80, 443, 445, 631, 1883, 8006, 8080, 8123, 9100, 11434, 32400)


FULL_PORTS: tuple[int, ...] = tuple(sorted(KNOWN_PORTS))


CONNECT_TIMEOUT = 0.35


WORKERS = 200


MAX_HOSTS = 512


@dataclass
class Device:
    """Ein Geraet, das im Netz geantwortet hat."""

    address: str
    name: str = ""
    ports: list[int] = field(default_factory=list)
    services: list[str] = field(default_factory=list)

    title: str = ""

    def as_dict(self) -> dict[str, object]:
        return {
            "address": self.address,
            "name": self.name,
            "ports": self.ports,
            "services": self.services,
            "title": self.title,
        }

    @property
    def label(self) -> str:
        return self.title or self.name or self.address


HOME_NETWORKS: tuple[ipaddress.IPv4Network, ...] = tuple(
    ipaddress.IPv4Network(netz)
    for netz in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
)


MAX_TITLE_BYTES = 256_000


class NotPrivate(ValueError):
    """Die Adresse liegt ausserhalb der privaten Netze."""


def is_private_net(network: ipaddress.IPv4Network | ipaddress.IPv6Network) -> bool:
    """Liegt *network* vollstaendig in einem privaten Bereich?

    Tailscale (100.64/10) zaehlt mit: fuer den Nutzer ist das sein eigenes
    Netz, auch wenn die Adressen offiziell dem Provider-Bereich gehoeren.
    """

    if not isinstance(network, ipaddress.IPv4Network):
        return False

    return any(network.subnet_of(bereich) for bereich in HOME_NETWORKS)


def in_container() -> bool:
    """Laeuft Aquaticy AI in einem Container?"""
    if Path("/.dockerenv").exists():
        return True
    try:
        cgroup = Path("/proc/1/cgroup").read_text()
    except OSError:
        return False
    return any(marker in cgroup for marker in ("docker", "containerd", "kubepods", "lxc"))


def container_hint(subnet: str = "") -> str:
    """Sagt es, wenn aquaticy im Container am eigenen Netz vorbeisieht.

    Ein Container haengt normalerweise in Dockers eigenem Bruecken-Netz. Von
    dort ist das Heimnetz nicht zu sehen -- die Suche findet dann schlicht
    nichts, und niemand weiss warum. Also sagen wir es.
    """
    if not in_container():
        return ""
    address = (subnet or own_subnet()).split("/")[0]
    docker_ranges = ipaddress.ip_network("172.16.0.0/12")
    try:
        inside = ipaddress.ip_address(address) in docker_ranges
    except ValueError:
        inside = False
    if not inside:
        return ""
    return (
        "Aquaticy AI läuft in einem Container und sieht nur dessen eigenes Netz "
        f"({subnet or address}), nicht dein Heimnetz. Abhilfe: den Container mit "
        "`docker compose -f compose.yaml -f compose.host.yaml` starten "
        "bzw. `--network host` (docker run) -- oder aquaticy direkt auf "
        "dem Rechner laufen lassen."
    )


def own_subnet() -> str:
    """Das eigene /24, abgeleitet aus der Adresse zur Standardroute.

    Gibt "" zurueck, wenn keine private Adresse gefunden wird -- dann kann
    aquaticy nicht raten, welches Netz gemeint ist, und fragt lieber nach.
    """
    from aquaticy.web import lan_address

    address = lan_address()
    if not address:
        return ""
    try:
        interface = ipaddress.ip_interface(f"{address}/24")
    except ValueError:
        return ""
    network = interface.network
    return str(network) if is_private_net(network) else ""


def parse_subnet(subnet: str) -> ipaddress.IPv4Network:
    """Nimmt "192.168.1.0/24", "192.168.1.5" oder "192.168.1." entgegen.

    Raises:
        NotPrivate: Bei oeffentlichen Adressen oder zu grossen Netzen.
        ValueError: Wenn sich daraus kein Netz lesen laesst.
    """
    text = (subnet or "").strip().rstrip(".")
    if not text:
        raise ValueError("Kein Netz angegeben.")
    if "/" not in text:
        parts = text.split(".")
        if len(parts) == 3:
            text = f"{text}.0/24"
        elif len(parts) == 4:
            text = f"{text}/24"
        else:
            raise ValueError(f"Damit kann Aquaticy AI nichts anfangen: {subnet}")
    try:
        network = ipaddress.ip_network(text, strict=False)
    except ValueError:
        # 20.2.4: Die Meldung der Bibliothek ist englisch. Secure Pro zeigte sie so an.
        raise ValueError(f"„{str(subnet)[:60]}“ ist kein Netz. Beispiel: 192.168.1.0/24.") from None
    if not isinstance(network, ipaddress.IPv4Network):
        raise ValueError("Nur IPv4-Netze.")
    if not is_private_net(network):
        raise NotPrivate(
            f"{network} ist kein privates Netz. Aquaticy AI durchsucht nur das eigene "
            "Heimnetz (10.x, 172.16-31.x, 192.168.x) und das Tailnet."
        )
    if network.num_addresses > MAX_HOSTS:
        raise NotPrivate(
            f"{network} hat {network.num_addresses} Adressen -- das dauert zu lange. "
            f"Höchstens {MAX_HOSTS} auf einmal, also etwa ein /24."
        )
    return network


def port_open(address: str, port: int, timeout: float = CONNECT_TIMEOUT) -> bool:
    """Nimmt jemand auf *port* eine Verbindung an?"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(timeout)
        return probe.connect_ex((address, port)) == 0


def hostname_of(address: str) -> str:
    """Rueckwaerts-Aufloesung, wenn der Router sie anbietet."""
    try:
        name = dns_lookup.call(socket.gethostbyaddr, address, timeout=DNS_TIMEOUT)[0]
    except (OSError, socket.herror):
        return ""
    return "" if name == address else name


def web_title(address: str, port: int, timeout: float = 1.5) -> str:
    """Holt den Titel einer Weboberflaeche -- der beste Hinweis aufs Geraet."""
    import httpx

    scheme = "https" if port in (443, 8443) else "http"
    url = f"{scheme}://{address}:{port}/"
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return ""
    if not isinstance(ip, ipaddress.IPv4Address) or not any(ip in n for n in HOME_NETWORKS):
        return ""

    try:
        frist = time.monotonic() + max(5.0, 3 * float(timeout))
        with httpx.stream("GET", url, timeout=timeout, verify=False,
                          headers={"Accept-Encoding": "gzip, deflate"},
                          follow_redirects=False, trust_env=False) as response:
            if response.status_code >= 500:
                return ""
            from aquaticy import zeichensatz
            from aquaticy.netguard import read_response

            daten = read_response(response, MAX_TITLE_BYTES, frist, truncate=True)
            text = zeichensatz.lesen(daten, response.headers.get("Content-Type") or "")
    except Exception:
        return ""
    from selectolax.parser import HTMLParser

    try:
        node = HTMLParser(text).css_first("title")
    except Exception:
        return ""
    return " ".join((node.text() or "").split())[:80] if node else ""


def check_host(
    address: str, ports: tuple[int, ...] = FULL_PORTS, *, with_title: bool = True,
    with_names: bool = True,
) -> Device | None:
    """Prueft ein einzelnes Geraet. `None`, wenn kein Port antwortet."""
    with ThreadPoolExecutor(max_workers=min(len(ports), 32)) as pool:
        found = [
            port
            for port, is_open in zip(
                ports, pool.map(lambda p: port_open(address, p), ports), strict=True
            )
            if is_open
        ]
    if not found:
        return None
    device = Device(
        address=address,
        name=hostname_of(address) if with_names else "",
        ports=found,
        services=[KNOWN_PORTS[port] for port in found if port in KNOWN_PORTS],
    )
    if with_title:
        for port in (8123, 80, 8080, 443, 8443, 3000, 5000, 8006, 9000):
            if port in found:
                device.title = web_title(address, port)
                if device.title:
                    break
    return device


def scan(
    subnet: str = "",
    *,
    quick: bool = True,
    with_titles: bool = True,
    with_names: bool = True,
    on_device: object = None,
    ports: tuple[int, ...] | None = None,
    allowed: Callable[[], bool] | None = None,
) -> list[Device]:
    """Erkundet ein privates Netz; eine entzogene Freigabe stoppt neue Anfragen."""
    network = parse_subnet(subnet or own_subnet())
    if ports is None:
        ports = QUICK_PORTS if quick else FULL_PORTS
    elif not ports or len(ports) > 128 or not all(1 <= int(p) <= 65535 for p in ports):
        raise ValueError("Höchstens 128 gültige Ports je Scan.")
    addresses = [str(host) for host in network.hosts()] or [str(network.network_address)]
    pairs = [(address, port) for address in addresses for port in ports]
    observed: dict[str, list[int]] = {}

    def probe(pair: tuple[str, int]) -> bool:
        return (allowed is None or allowed()) and port_open(*pair)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for (address, port), is_open in zip(pairs, pool.map(probe, pairs), strict=True):
            if is_open:
                observed.setdefault(address, []).append(port)

    def describe(address: str) -> Device:
        found = observed[address]
        device = Device(address=address, ports=found,
                        services=[KNOWN_PORTS[p] for p in found if p in KNOWN_PORTS])
        if with_names and (allowed is None or allowed()):
            device.name = hostname_of(address)
        if with_titles:
            for port in (8123, 80, 8080, 443, 8443, 3000, 5000, 8006, 9000):
                if allowed is not None and not allowed():
                    break
                if port in found:
                    device.title = web_title(address, port)
                    if device.title:
                        break
        return device

    devices: list[Device] = []
    with ThreadPoolExecutor(max_workers=min(max(len(observed), 1), 32)) as pool:
        for device in pool.map(describe, observed):
            devices.append(device)
            if callable(on_device):
                on_device(device)
    devices.sort(key=lambda item: tuple(int(part) for part in item.address.split(".")))
    return devices


def find_port(port: int, subnet: str = "") -> list[str]:
    """Alle Adressen im Netz, auf denen *port* offen ist.

    Damit findet aquaticy Home Assistant (8123) oder Ollama (11434), ohne das
    ganze Netz einzusammeln.
    """
    network = parse_subnet(subnet or own_subnet())
    addresses = [str(host) for host in network.hosts()]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return [
            address
            for address, is_open in zip(
                addresses, pool.map(lambda a: port_open(a, port), addresses), strict=True
            )
            if is_open
        ]

"""Abwehr fuer Secure Pro: feste Befehle, die ueber SSH aus der VM laufen.

Das Modell waehlt nur eine Massnahme und ihre Werte. Den Befehl baut dieser Code aus
festen Vorlagen: Port sperren, Adresse sperren, Dienst stoppen, offene Dienste zeigen --
und jede Sperre wieder aufheben. Jeder Befehl braucht dein Ja (aquaticy/tools.py lan_ssh).
Der Router, dieser Rechner und das Zielgeraet selbst werden nie gesperrt.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

from aquaticy.lan import parse_subnet

ACTIONS: dict[str, str] = {
    "listeners": "Offene Dienste und ihre Programme zeigen (nur lesen).",
    "block_port": "Eingehende Verbindungen auf einen Port sperren.",
    "unblock_port": "Die Sperre eines Ports aufheben.",
    "block_ip": "Ein Gerät aus dem Heimnetz aussperren.",
    "unblock_ip": "Die Sperre eines Geräts aufheben.",
    "stop_service": "Einen Dienst stoppen und beim Start auslassen.",
}
SYSTEMS = ("linux", "windows")
_UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,79}")
# 20.2.5: Ohne diese Dienste ist das Geraet nicht mehr erreichbar -- wie bei SSH.
_ZUGANG = frozenset({"dropbear", "tinysshd", "network", "networking", "networkmanager",
                     "systemd-networkd", "netplan", "dhcpcd", "wpa_supplicant", "tailscaled",
                     "iwd", "connman", "dhcp", "dnscache", "nsi", "netman", "wlansvc"})


_UFW_ACTIVE = ("command -v ufw >/dev/null 2>&1 && "
               "LC_ALL=C sudo -n ufw status | grep -q '^Status: active$'")
_FIREWALL_ACTIVE = ("command -v firewall-cmd >/dev/null 2>&1 && "
                    "sudo -n firewall-cmd --state >/dev/null 2>&1")


#: 19.2.4: Rueckgabewert, wenn nur IPv4 gesperrt (oder aufgehoben) wurde und IPv6 nicht.
TEILWEISE = 3


def _iptables(regel: str, block: bool, *, v6: bool) -> str:
    """19.0.2: Der Rueckfall ohne ufw/firewalld -- nie doppelt, beim Aufheben ganz weg.

    Vorher legte jede Sperre eine neue Regel an (``-I`` ohne ``-C``), und Aufheben loeschte nur
    eine davon: Das Geraet blieb gesperrt. Ports gelten mit *v6* auch fuer IPv6 (ip6tables,
    wenn vorhanden) -- sonst blieb der Port ueber IPv6 offen.

    19.2.4: Aufheben prueft danach, ob die Regel wirklich weg ist (vorher meldete es immer
    Erfolg, auch wenn sudo scheiterte). Geht ip6tables hier nicht (Container ohne IPv6-Modul),
    steht die IPv4-Sperre trotzdem. Das meldet Aquaticy als "nur teilweise" (Code TEILWEISE),
    nie als erledigt: Ueber IPv6 bleibt der Port sonst offen.
    """
    v4 = _iptables_eine("iptables", regel, block)
    if not v6:
        return v4
    v6_befehl = _iptables_eine("ip6tables", regel, block)
    # Teilweise heisst nicht erledigt: Code 3 (TEILWEISE), die Werkzeuge melden es so.
    hinweis = ("{ echo 'Nur IPv4 gesperrt: Die IPv6-Sperre ging nicht (ip6tables).' >&2; "
               f"exit {TEILWEISE}; }}" if block else
               "{ echo 'Nur IPv4 aufgehoben: Die IPv6-Regel ist vielleicht noch da "
               f"(ip6tables).' >&2; exit {TEILWEISE}; }}")
    return (f"{v4} && {{ if command -v ip6tables >/dev/null 2>&1; then "
            f"{{ {v6_befehl}; }} || {hinweis}; fi; }}")


def _iptables_eine(tabelle: str, regel: str, block: bool) -> str:
    if block:
        return (f"{{ sudo -n {tabelle} -C INPUT {regel} 2>/dev/null || "
                f"sudo -n {tabelle} -I INPUT {regel}; }}")
    # Erst die Rechte pruefen: Ohne sie scheitert auch -C, und "Regel weg" waere gelogen.
    return (f"sudo -n {tabelle} -S INPUT >/dev/null 2>&1 && "
            f"{{ while sudo -n {tabelle} -D INPUT {regel} 2>/dev/null; do :; done; "
            f"! sudo -n {tabelle} -C INPUT {regel} 2>/dev/null; }}")


def _firewalld(regel: str, block: bool) -> str:
    """19.0.3: firewalld sofort UND dauerhaft (vorher nur sofort: nach Neustart weg).

    Beim Aufheben beide Stellen -- fehlt die Regel an einer, ist das kein Fehler. 19.2.4:
    Danach prueft Aquaticy, ob sie an beiden wirklich weg ist (vorher immer "erfolgreich").
    """
    if block:
        return (f"sudo -n firewall-cmd --add-rich-rule='{regel}' && "
                f"sudo -n firewall-cmd --permanent --add-rich-rule='{regel}'")
    # Die Rechte hat schon "firewall-cmd --state" davor geprueft.
    return (f"{{ sudo -n firewall-cmd --remove-rich-rule='{regel}'; "
            f"sudo -n firewall-cmd --permanent --remove-rich-rule='{regel}'; "
            f"! sudo -n firewall-cmd --query-rich-rule='{regel}' && "
            f"! sudo -n firewall-cmd --permanent --query-rich-rule='{regel}'; }}")


def _ufw_einfuegen(regel: str) -> str:
    """19.0.2: ``ufw insert 1`` scheitert ohne vorhandene Regel -- dann hinten anfuegen."""
    return f"{{ sudo -n ufw insert 1 {regel} 2>/dev/null || sudo -n ufw {regel}; }}"


def _port_regel(port: int, proto: str) -> str:
    return f'rule port port="{port}" protocol="{proto}" drop'


def _ip_regel(address: str) -> str:
    return f'rule family="ipv4" source address="{address}" drop'


def _linux_port(port: int, proto: str, block: bool) -> str:
    regel = f"-p {proto} --dport {port} -j DROP"
    if block:
        return (f"if {_UFW_ACTIVE}; then {_ufw_einfuegen(f'deny {port}/{proto}')}; "
                f"elif {_FIREWALL_ACTIVE}; then "
                f"{_firewalld(_port_regel(port, proto), True)}; "
                f"else {_iptables(regel, True, v6=True)}; fi")
    return (f"if {_UFW_ACTIVE}; then sudo -n ufw delete deny {port}/{proto}; "
            f"elif {_FIREWALL_ACTIVE}; then "
            f"{_firewalld(_port_regel(port, proto), False)}; "
            f"else {_iptables(regel, False, v6=True)}; fi")


def _linux_ip(address: str, block: bool) -> str:
    regel = f"-s {address} -j DROP"
    if block:
        return (f"if {_UFW_ACTIVE}; then {_ufw_einfuegen(f'deny from {address}')}; "
                f"elif {_FIREWALL_ACTIVE}; then "
                f"{_firewalld(_ip_regel(address), True)}; "
                f"else {_iptables(regel, True, v6=False)}; fi")
    return (f"if {_UFW_ACTIVE}; then sudo -n ufw delete deny from {address}; "
            f"elif {_FIREWALL_ACTIVE}; then "
            f"{_firewalld(_ip_regel(address), False)}; "
            f"else {_iptables(regel, False, v6=False)}; fi")


def _windows(script: str) -> str:
    return ('powershell -NoProfile -NonInteractive -Command '
            f'"Set-Variable -Name ErrorActionPreference -Value Stop; {script}"')


def build(action: str, *, system: str = "linux", host: str, port: Any = 0,
          proto: str = "tcp", address: str = "", service: str = "", subnet: str,
          router: str = "", own: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Baut den Befehl fuer eine Abwehr-Massnahme.

    Raises:
        ValueError: Bei unbekannter Massnahme oder Werten ausserhalb der Grenzen.
    """
    if action not in ACTIONS:
        raise ValueError("Massnahme: " + ", ".join(ACTIONS) + ".")
    if system not in SYSTEMS:
        raise ValueError("System: linux oder windows.")
    network = parse_subnet(subnet)
    if network.num_addresses > 256:
        raise ValueError("Secure Pro prüft höchstens 256 Adressen.")
    ziel = ipaddress.IPv4Address(host)
    if ziel not in network:
        raise ValueError("Das Gerät liegt außerhalb des freigegebenen Netzes.")
    data: dict[str, Any] = {"action": action, "system": system, "host": str(ziel),
                            "label": ACTIONS[action]}
    if action in ("block_port", "unblock_port"):
        try:
            if type(port) not in (int, str):
                raise ValueError
            nummer = int(port)
        except (TypeError, ValueError) as exc:
            raise ValueError("Nenne einen Port zwischen 1 und 65535.") from exc
        if not 1 <= nummer <= 65535:
            raise ValueError("Nenne einen Port zwischen 1 und 65535.")
        if proto not in ("tcp", "udp"):
            raise ValueError("Protokoll: tcp oder udp.")
        if nummer == 22 and action == "block_port":
            raise ValueError("Port 22 sperrt Secure Pro nicht: Sonst kommt auch die Abwehr "
                             "nicht mehr auf das Gerät.")
        data.update(port=nummer, proto=proto)
        sperren = action == "block_port"
        if system == "linux":
            data["command"] = _linux_port(nummer, proto, sperren)
        else:
            name = f"Aquaticy Secure Pro {proto.upper()} {nummer}"
            data["command"] = _windows(
                f"New-NetFirewallRule -DisplayName '{name}' -Direction Inbound -Protocol "
                f"{proto.upper()} -LocalPort {nummer} -Action Block" if sperren else
                f"Remove-NetFirewallRule -DisplayName '{name}'")
    elif action in ("block_ip", "unblock_ip"):
        try:
            fremd = ipaddress.IPv4Address(str(address).strip())
        except ValueError as exc:
            raise ValueError("Nenne die IP-Adresse des Geräts, das gesperrt werden soll.") from exc
        if fremd not in network:
            raise ValueError("Secure Pro sperrt nur Geräte im freigegebenen Netz.")
        if action == "block_ip" and not router.strip():
            # 19.0.2: Ohne gespeicherten Router war er nicht geschuetzt (und dieser Rechner
            # oft auch nicht: own_addresses findet seine Adresse im Heimnetz ueber den Router).
            raise ValueError("Trag zuerst die Router-IP in Secure Pro ein. Ohne sie sperrt "
                             "Secure Pro keine Geräte, damit es nie den Router trifft.")
        geschuetzt = {str(ziel), router, *own}
        if action == "block_ip" and str(fremd) in geschuetzt:
            raise ValueError("Den Router, diesen Rechner oder das Gerät selbst sperrt "
                             "Secure Pro nie.")
        data["address"] = str(fremd)
        sperren = action == "block_ip"
        if system == "linux":
            data["command"] = _linux_ip(str(fremd), sperren)
        else:
            name = f"Aquaticy Secure Pro {fremd}"
            data["command"] = _windows(
                f"New-NetFirewallRule -DisplayName '{name}' -Direction Inbound "
                f"-RemoteAddress {fremd} -Action Block" if sperren else
                f"Remove-NetFirewallRule -DisplayName '{name}'")
    elif action == "stop_service":
        name = str(service or "").strip()
        kern = re.sub(r"\.(?:service|socket|target)$", "", name.lower()).partition("@")[0]
        if not _UNIT.fullmatch(name) or kern.startswith(("ssh", "sshd", "openssh")):
            raise ValueError("Nenne einen gültigen Dienstnamen. SSH stoppt Secure Pro nie.")
        if kern in _ZUGANG:
            raise ValueError("Diesen Dienst stoppt Secure Pro nie: Ohne ihn ist das Gerät nicht "
                             "mehr erreichbar.")
        data["service"] = name
        data["command"] = (f"sudo -n systemctl disable --now {name}" if system == "linux"
                           else _windows(f"Stop-Service -Name '{name}'; Set-Service -Name "
                                         f"'{name}' -StartupType Disabled"))
    else:
        data["command"] = ("ss -tulpn 2>/dev/null || netstat -tulpn 2>/dev/null"
                           if system == "linux" else
                           _windows("Get-NetTCPConnection -State Listen | Select-Object "
                                    "LocalAddress,LocalPort,OwningProcess"))
    if system == "linux" and "sudo -n" in data["command"]:
        prefix = ('aquaticy_priv() { if [ "$(id -u)" = 0 ]; then "$@"; '
                  'else sudo -n "$@"; fi; }; ')
        data["command"] = prefix + data["command"].replace("sudo -n", "aquaticy_priv")
    return data

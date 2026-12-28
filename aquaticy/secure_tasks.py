"""Aufgaben fuer Secure Pro: "Melde dich, wenn ein neues Geraet ins Netz kommt".

Der Text wird fest ausgewertet, ohne Modell. So ist klar, was Secure Pro tut: Es meldet
sich, wenn das genannte Ereignis passiert. Eine Aufgabe kann nichts schalten, sperren
oder ausfuehren -- Abwehr braucht immer dein Ja im Secure-Pro-Chat.
"""

from __future__ import annotations

import ipaddress
import re
import secrets
from typing import Any

from aquaticy.lan import is_private_net

MAX_TASKS = 20

# Ereignis -> Beschreibung, wie sie in der Oberflaeche steht.
TRIGGERS: dict[str, str] = {
    "new_device": "Ein neues Gerät kommt ins Netz.",
    "device_offline": "Ein Gerät ist nicht mehr erreichbar.",
    "device_online": "Ein Gerät ist wieder erreichbar.",
    "new_port": "Ein Gerät öffnet einen neuen Dienst.",
    "malware": "Ein Malware-Verdacht taucht auf.",
    "vulnerability": "nmap findet eine Schwachstelle.",
    "attack": "Ein Angriff wird erkannt (Portscan, ARP-Spoofing, Passwort-Angriffe).",
    "any": "Es gibt einen neuen Prüfhinweis.",
}

# 19.0.1: Ein Punkt am Satzende gehoert nicht zur Adresse ("... bei 192.168.1.20.").
_IP = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
_PORT = re.compile(r"\bport\s*(\d+)\b", re.I)
# 20.2.5: "192.168.1.0/24" ist ein Netz, kein Geraet. /32 meint genau eine Adresse.
_NETZ = re.compile(_IP.pattern + r"/(?!32\b)\d{1,2}\b")
# 20.2.5: nicht nur "wenn": Mit "falls" und "sobald" fing die Bedingung sonst nie an.
_BEDINGUNG = r"\b(?:wenn|falls|sobald|when|whenever|if|once|as soon as)\b"
_SCHLIESST = re.compile(r"geschlossen|schlie(?:ß|ss)|\bzu(?:geht| ist)\b|\bclos(?:es|ed|ing)\b|"
                        r"nicht mehr (?:offen|antwort|erreichbar)|no longer open", re.I)
_OEFFNET = re.compile(r"(?:ö|oe)ffnet|\baufgeht\b|\bneue\w*|\bopens?\b|\bnew\b", re.I)

# Reihenfolge zaehlt: das Genaueste zuerst.
_REGELN: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("malware", re.compile(r"malware|virus|viren|trojaner|schadsoftware|schadprogramm|"
                           r"miner|ransomware|erpress|hintert(?:ü|ue)r|backdoor|botnet",
                           re.I)),
    ("vulnerability", re.compile(r"schwachstelle|sicherheitsl(?:ü|ue)cke|\bl(?:ü|ue)cke|"
                                 r"\bcve\b|vulnerab|nmap", re.I)),
    # 20.2.5: "Scanner" ist ein Geraet, kein Scan ("wenn mein Scanner offline geht").
    ("attack", re.compile(r"angriff|angegriffen|attack|portscan|port-scan|\bscan(?!ner)\w*|spoof|"
                          r"eindring|hack|brute|passwort-?versuch|einbruch|intrusion",
                          re.I)),
    ("device_offline", re.compile(r"offline|nicht (?:mehr )?erreichbar|ausf(?:ä|ae)ll|"
                                  r"f(?:ä|ae)llt aus|ausgeht|verschwind|weg ist|goes down|"
                                  r"unreachable|stops? responding", re.I)),
    ("device_online", re.compile(r"wieder (?:da|online|erreichbar)|online geht|"
                                 r"angeschaltet|comes? (?:back|online)|back online", re.I)),
    ("new_port", re.compile(r"neue[rn]? (?:offene[rn]? )?(?:port|dienst)|port (?:öffnet|"
                            r"oeffnet|aufgeht)|(?:öffnet|oeffnet) .{0,20}port|new (?:open )?"
                            r"(?:port|service)|opens? .{0,20}port|\bport\s*\d{1,5}\b", re.I)),
    ("new_device", re.compile(r"neue[sr]? ger(?:ä|ae)t|neue ger(?:ä|ae)te|unbekannte[sr]? "
                              r"ger(?:ä|ae)t|fremde[sr]? ger(?:ä|ae)t|einlogg|ins (?:w?lan|"
                              r"netz|wlan)|verbindet sich|new device|unknown device|joins?|"
                              r"connects? to (?:the |my )?(?:network|wifi)", re.I)),
    ("any", re.compile(r"(?:jede[nrs]?|alle[n]?|irgendein\w*) (?:pr(?:ü|ue)fhinweis\w*|"
                       r"befund\w*|auff(?:ä|ae)llig\w*|ereignis\w*)|any (?:finding|event)|"
                       r"etwas auff(?:ä|ae)llig", re.I)),
)


def parse(text: str, *, gespeichert: bool = False) -> dict[str, Any]:
    """Wertet eine Aufgabe aus.

    Args:
        gespeichert: Die Aufgabe steht schon in den Einstellungen. Was heute abgelehnt wird,
            weil es nie ausloesen konnte, gilt dann so weit wie moeglich weiter.

    Raises:
        ValueError: Wenn der Text leer, zu lang oder nicht verstaendlich ist.
    """
    roh = " ".join(str(text or "").split())
    if not roh or len(roh) > 300 or not all(c.isprintable() for c in roh):
        raise ValueError("Beschreib die Aufgabe in einem Satz mit höchstens 300 Zeichen.")
    prefix = re.split(_BEDINGUNG, roh, maxsplit=1, flags=re.I)[0]
    if (re.search(r"(?:melde|benachrichtig|sag).{0,35}\bnicht\b|"
                  r"\b(?:do not|don't|never)\s+(?:notify|tell|alert)", prefix, re.I)
            or re.search(_BEDINGUNG + r"\s+(?:kein|keine|keinen|no)\b", roh, re.I)):
        raise ValueError("Verneinte Benachrichtigungen sind keine Aufgabe. "
                         "Lösche die alte Aufgabe.")
    if re.search(r"[0-9a-f]*:[0-9a-f:]*:[0-9a-f:]+", roh, re.I):
        raise ValueError("Aufgaben unterstützen derzeit nur IPv4-Adressen im Heimnetz.")
    trigger = next((name for name, muster in _REGELN if muster.search(roh)), "")
    if not trigger:
        raise ValueError("Das verstehe ich nicht. Beispiele: „Melde dich, wenn ein neues "
                         "Gerät ins Netz kommt.“ „Sag Bescheid, wenn 192.168.1.20 offline "
                         "geht.“ „Melde jeden Malware-Verdacht.“")
    if trigger == "new_port" and not gespeichert and _SCHLIESST.search(roh) and not (
            _OEFFNET.search(_SCHLIESST.sub(" ", roh))):
        # 20.2.5: Vorher wurde daraus "Ein Gerät öffnet einen neuen Dienst" -- das Gegenteil.
        raise ValueError("Secure Pro meldet einen Dienst, wenn er dazukommt, nicht wenn er "
                         "aufhört.")
    host = ""
    netze = _NETZ.findall(roh)
    if netze and not gespeichert:
        # Vorher galt die Aufgabe nur fuer die Adresse x.x.x.0 und loeste nie aus.
        raise ValueError("Nenne ein einzelnes Gerät oder lass die Adresse weg. Ohne Adresse "
                         "gilt die Aufgabe für dein ganzes Heimnetz.")
    addresses = list(dict.fromkeys(_IP.findall(_NETZ.sub(" ", roh))))
    if len(addresses) > 1:
        raise ValueError("Lege für jedes Gerät eine eigene Aufgabe an.")
    for treffer in addresses:
        try:
            adresse = ipaddress.IPv4Address(treffer)
        except ValueError as exc:
            raise ValueError("Die genannte IP-Adresse ist ungültig.") from exc
        if not is_private_net(ipaddress.IPv4Network(f"{adresse}/32")):
            raise ValueError("Aufgaben gelten nur für Geräte in deinem Heimnetz.")
        host = str(adresse)
        break
    port = 0
    if (gefunden := _PORT.search(roh)) is not None:
        port = int(gefunden.group(1))
        if not 1 <= port <= 65535:
            raise ValueError("Ein Port liegt zwischen 1 und 65535.")
    if trigger in ("device_offline", "device_online") and not host:
        raise ValueError("Nenne die IP-Adresse des Geräts, zum Beispiel 192.168.1.20.")
    if port and trigger in ("device_offline", "device_online"):
        # 20.2.5: Diese Ereignisse gelten dem ganzen Geraet und haben keinen Port. Mit Port
        # loeste die Aufgabe nie aus.
        if not gespeichert:
            raise ValueError("Das meldet Secure Pro nur für das ganze Gerät, nicht für einen "
                             "einzelnen Port. Lass den Port weg.")
        port = 0
    label = TRIGGERS[trigger]
    return {"id": secrets.token_hex(6), "text": roh, "trigger": trigger, "host": host,
            "port": port, "label": label}


def clean(tasks: Any) -> list[dict[str, Any]]:
    """Gespeicherte Aufgaben pruefen. Kaputte Eintraege fallen weg."""
    sauber: list[dict[str, Any]] = []
    if not isinstance(tasks, list):
        return sauber
    for eintrag in tasks[:MAX_TASKS]:
        if not isinstance(eintrag, dict):
            continue
        try:
            neu = parse(str(eintrag.get("text", "")), gespeichert=True)
        except ValueError:
            continue
        kennung = str(eintrag.get("id", ""))
        if re.fullmatch(r"[0-9a-f]{12}", kennung):
            neu["id"] = kennung
        sauber.append(neu)
    return sauber


def matches(task: dict[str, Any], event: dict[str, Any]) -> bool:
    """Passt ein Ereignis zu einer Aufgabe?"""
    trigger = task.get("trigger")
    art = event.get("kind")
    # 20.2.5: Bei einem Angriff zaehlen beide Seiten, der Angreifer und das Ziel. Vorher blieb
    # "Melde Angriffe auf 192.168.1.20" bei einem Portscan gegen dieses Geraet still.
    if task.get("host") and task["host"] not in (event.get("host"), *event.get("others", ())):
        return False
    if task.get("port") and int(event.get("port") or 0) != int(task["port"]):
        return False
    if trigger == "any":
        return True
    if trigger == "attack":
        return art in ("port_scan", "arp_spoof", "brute_force")
    if trigger == "malware":
        return art == "malware"
    if trigger == "new_port":
        return art == "new_port"
    return bool(trigger == art)

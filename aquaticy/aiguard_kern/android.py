"""Prueft Android-Apps: Rechte, Aufbau und Programmcode, ohne die App zu installieren.

Kein Recht ist fuer sich verboten -- viele ehrliche Apps lesen SMS oder nutzen die
Bedienungshilfen. Verdaechtig wird erst die Mischung, die typisch fuer Banking-Trojaner,
Abofallen, Spionage-Apps und Erpresser ist.
"""

from __future__ import annotations

import hashlib
import re
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field

from .befund import Hinweis

_NAMENSRAUM = "http://schemas.android.com/apk/res/android"
MAX_TEXTE = 200_000


# --- AndroidManifest.xml (gepacktes XML) --------------------------------------

@dataclass
class Knoten:
    name: str
    werte: dict[str, str] = field(default_factory=dict)
    kinder: list[Knoten] = field(default_factory=list)

    def alle(self, name: str) -> Iterator[Knoten]:
        for kind in self.kinder:
            if kind.name == name:
                yield kind
            yield from kind.alle(name)


#: Die Nummern der wichtigsten Angaben. Manche Schad-Apps entfernen die Namen, die Nummern bleiben.
_NUMMERN = {
    0x01010003: "name", 0x01010006: "permission", 0x01010001: "label", 0x01010010: "exported",
    0x0101001C: "priority", 0x0101000F: "debuggable", 0x0101020C: "minSdkVersion",
    0x01010270: "targetSdkVersion", 0x0101021B: "versionCode", 0x0101021C: "versionName",
    0x01010024: "value", 0x01010025: "resource", 0x0101000E: "enabled", 0x01010002: "icon",
    0x010104EC: "usesCleartextTraffic", 0x01010271: "maxSdkVersion",
}


def _texte(daten: bytes, ort: int) -> list[str]:
    """Die Tabelle aller Texte am Anfang der Datei."""
    zahl, _, merkmale, beginn = struct.unpack_from("<IIII", daten, ort + 8)
    kopf = struct.unpack_from("<H", daten, ort + 2)[0]
    acht = bool(merkmale & 0x100)
    fertig = []
    for i in range(min(zahl, MAX_TEXTE)):
        stelle = ort + beginn + struct.unpack_from("<I", daten, ort + kopf + 4 * i)[0]
        try:
            if acht:
                stelle += 2 if daten[stelle] & 0x80 else 1
                laenge = daten[stelle]
                stelle += 1
                if laenge & 0x80:
                    laenge = (laenge & 0x7F) << 8 | daten[stelle]
                    stelle += 1
                fertig.append(daten[stelle:stelle + laenge].decode("utf-8", "replace"))
            else:
                laenge = struct.unpack_from("<H", daten, stelle)[0]
                stelle += 2
                if laenge & 0x8000:
                    laenge = (laenge & 0x7FFF) << 16 | struct.unpack_from("<H", daten, stelle)[0]
                    stelle += 2
                fertig.append(daten[stelle:stelle + 2 * laenge].decode("utf-16-le", "replace"))
        except (IndexError, struct.error):
            fertig.append("")
    return fertig


def manifest(daten: bytes) -> Knoten | None:
    """Liest das gepackte XML. None, wenn es keines ist."""
    if len(daten) < 8 or struct.unpack_from("<H", daten, 2)[0] != 8:
        return None
    wurzel = Knoten("")
    stapel, texte, nummern = [wurzel], list[str](), list[int]()
    ort = 8
    while ort + 8 <= len(daten) and len(stapel) < 200:
        art, kopf, laenge = struct.unpack_from("<HHI", daten, ort)
        if laenge < 8 or ort + laenge > len(daten):
            break
        try:
            if art == 0x0001 and not texte:
                texte = _texte(daten, ort)
            elif art == 0x0180:
                nummern = list(struct.unpack_from(f"<{(laenge - 8) // 4}I", daten, ort + 8))
            elif art == 0x0102:
                knoten = _element(daten, ort + kopf, texte, nummern)
                stapel[-1].kinder.append(knoten)
                stapel.append(knoten)
            elif art == 0x0103 and len(stapel) > 1:
                stapel.pop()
        except (struct.error, IndexError):
            pass
        ort += laenge
    return wurzel.kinder[0] if wurzel.kinder else None


def _element(daten: bytes, ort: int, texte: list[str], nummern: list[int]) -> Knoten:
    def text(nr: int) -> str:
        return texte[nr] if nr < len(texte) else ""

    _, name, anfang, groesse, zahl = struct.unpack_from("<IIHHH", daten, ort)
    knoten = Knoten(text(name))
    for i in range(min(zahl, 256)):
        stelle = ort + anfang + (groesse or 20) * i
        _, attribut, roh, _, _, art, wert = struct.unpack_from("<IIIHBBI", daten, stelle)
        schluessel = _NUMMERN.get(nummern[attribut], "") if attribut < len(nummern) else ""
        schluessel = schluessel or text(attribut)
        if art == 3:
            inhalt = text(wert)
        elif art == 0x12:
            inhalt = "true" if wert else "false"
        elif art == 1:
            inhalt = f"@{wert:08x}"
        elif art in (0x10, 0x11):
            inhalt = str(wert - (1 << 32) if wert >> 31 else wert)
        else:
            inhalt = text(roh) if roh != 0xFFFFFFFF else str(wert)
        knoten.werte.setdefault(schluessel, inhalt)
    return knoten


# --- Programmcode (DEX) -------------------------------------------------------

@dataclass
class Code:
    texte: set[str] = field(default_factory=set)
    aufrufe: set[str] = field(default_factory=set)  # "Landroid/telephony/SmsManager;->sendTextMessage"
    klassen: set[str] = field(default_factory=set)


def _uleb(daten: bytes, ort: int) -> int:
    """Ueberspringt eine Zahl veraenderlicher Laenge."""
    while daten[ort] & 0x80:
        ort += 1
    return ort + 1


def code_lesen(daten: bytes, ziel: Code) -> None:
    """Texte, Klassen und aufgerufene Funktionen einer ``classes.dex``."""
    if daten[:4] not in (b"dex\n", b"dey\n") or len(daten) < 112:
        return
    tzahl, tort, kzahl, kort, _, _, _, _, mzahl, mort, czahl, cort = struct.unpack_from(
        "<12I", daten, 56)
    tzahl, kzahl, mzahl = min(tzahl, 1 << 20), min(kzahl, 1 << 17), min(mzahl, 1 << 17)
    try:
        orte = struct.unpack_from(f"<{tzahl}I", daten, tort)
        typen = struct.unpack_from(f"<{kzahl}I", daten, kort)
        methoden = struct.unpack_from("<" + "HHI" * mzahl, daten, mort)
        eigene = {struct.unpack_from("<I", daten, cort + 32 * i)[0]
                  for i in range(min(czahl, 1 << 17))}
    except struct.error:
        return
    texte: list[str] = []
    for ort in orte:
        try:
            anfang = _uleb(daten, ort)
            texte.append(daten[anfang:daten.index(b"\0", anfang)].decode("utf-8", "replace"))
        except (IndexError, ValueError):
            texte.append("")

    def typ(nr: int) -> str:
        return texte[typen[nr]] if nr < kzahl and typen[nr] < tzahl else ""

    ziel.texte.update(texte)
    ziel.klassen.update(typ(nr) for nr in eigene)
    for i in range(mzahl):
        klasse, _, name = methoden[3 * i:3 * i + 3]
        if klasse not in eigene and name < tzahl:
            ziel.aufrufe.add(f"{typ(klasse)}->{texte[name]}")


# --- Bewertung ----------------------------------------------------------------

@dataclass
class App:
    paket: str = ""
    name: str = ""
    fassung: str = ""
    rechte: set[str] = field(default_factory=set)
    dienste: set[str] = field(default_factory=set)  # Rechte, die ihre Dienste verlangen
    ereignisse: dict[str, int] = field(default_factory=dict)  # Ereignis -> Vorrang
    symbol: bool = False  # taucht in der App-Uebersicht auf
    ziel: int = 0
    fehlersuche: bool = False
    code: Code = field(default_factory=Code)
    dateien: set[str] = field(default_factory=set)
    zertifikat: str = ""


def lesen(eintraege: dict[str, bytes], namen: set[str]) -> App:
    """``eintraege``: Manifest, Programmcode und Zertifikat der App. ``namen``: alle Eintraege."""
    app = App(dateien=namen)
    baum = manifest(eintraege.get("AndroidManifest.xml", b""))
    if baum is not None:
        _aus_manifest(app, baum)
    for name, inhalt in eintraege.items():
        if name.endswith(".dex") or inhalt[:4] == b"dex\n":
            code_lesen(inhalt, app.code)
        elif re.fullmatch(r"META-INF/[^/]+\.(?:RSA|DSA|EC)", name, re.IGNORECASE):
            app.zertifikat = _zertifikat(inhalt)
    return app


def _aus_manifest(app: App, baum: Knoten) -> None:
    app.paket = baum.werte.get("package", "")
    app.fassung = baum.werte.get("versionName", "")
    kurz = "android.permission."
    for art in ("uses-permission", "uses-permission-sdk-23"):
        app.rechte.update(k.werte.get("name", "").removeprefix(kurz) for k in baum.alle(art))
    for k in baum.alle("uses-sdk"):
        ziel = k.werte.get("targetSdkVersion", "0")
        app.ziel = int(ziel) if ziel.isdigit() else 0
    for k in baum.alle("application"):
        app.name = k.werte.get("label", "")
        app.fehlersuche = k.werte.get("debuggable") == "true"
    for art in ("service", "receiver", "activity", "activity-alias"):
        for k in baum.alle(art):
            app.dienste.add(k.werte.get("permission", "").removeprefix(kurz))
            for filter_ in k.alle("intent-filter"):
                vorrang = filter_.werte.get("priority", "0")
                zahl = int(vorrang) if vorrang.lstrip("-").isdigit() else 0
                for tat in filter_.alle("action"):
                    name = tat.werte.get("name", "")
                    app.ereignisse[name] = max(zahl, app.ereignisse.get(name, 0))
                app.symbol |= any(c.werte.get("name", "").endswith("category.LAUNCHER")
                                  for c in filter_.alle("category"))
    app.dienste.discard("")


#: Der oeffentliche Testschluessel von Android: Damit kann jeder unterschreiben.
_TESTSCHLUESSEL = "a40da80a59d170caa950cf15c18c454d47a39b26989d8b640ecd745ba71bf5dc"


def _zertifikat(pkcs7: bytes) -> str:
    """Pruefsumme des ersten Zertifikats in einer PKCS7-Unterschrift."""
    ort = pkcs7.find(b"\x30\x82", 40)
    while 0 <= ort < 200:
        laenge = int.from_bytes(pkcs7[ort + 2:ort + 4], "big") + 4
        if pkcs7[ort + 4:ort + 6] == b"\x30\x82" and laenge > 300:
            return hashlib.sha256(pkcs7[ort:ort + laenge]).hexdigest()
        ort = pkcs7.find(b"\x30\x82", ort + 1)
    return ""


_BANK = ("com.paypal", "com.google.android.apps.authenticator", "com.binance", "com.coinbase",
         "de.sparkasse", "com.starfinanz", "de.postbank", "de.commerzbank", "com.db.pwcc",
         "de.dkb", "de.number26.android", "com.ing.diba", "com.revolut", "piuk.blockchain",
         "io.metamask", "com.wallet.crypto.trustapp", "com.bankofamerica", "com.chase",
         "com.wf.wellsfargomobile", "com.barclays", "com.santander", "com.bbva", "com.unicredit",
         "com.garanti", "com.akbank", "com.ykb", "com.ziraat")
_PACKER = {"libjiagu": "Jiagu", "libsecexe": "Bangcle", "libDexHelper": "Bangcle",
           "libshell": "Tencent", "libexec.so": "Ijiami", "libchaosvmp": "Nagapt",
           "libddog": "Nagapt", "libbaiduprotect": "Baidu", "libtup.so": "Tencent",
           "libmobisec": "Alibaba", "libdexprotector": "DexProtector", "libapkprotect": "APKProtect"}


def bewerten(app: App) -> list[Hinweis]:
    """Alle Anzeichen, die zusammen auf Schadsoftware deuten."""
    r, d, e, a = app.rechte, app.dienste, app.ereignisse, app.code.aufrufe
    fertig: list[Hinweis] = []

    def dazu(name: str, punkte: int, de: str, en: str, gruppe: str = "") -> None:
        fertig.append(Hinweis(name, punkte, de, en, gruppe))

    def ruft(*stuecke: str) -> bool:
        return any(any(s in x for s in stuecke) for x in a)

    hilfe = "BIND_ACCESSIBILITY_SERVICE" in d
    verwalter = "BIND_DEVICE_ADMIN" in d
    mitlesen = "BIND_NOTIFICATION_LISTENER_SERVICE" in d
    sms_an = "android.provider.Telephony.SMS_RECEIVED" in e
    sms = {"RECEIVE_SMS", "READ_SMS"} & r
    ueber = "SYSTEM_ALERT_WINDOW" in r or "SYSTEM_OVERLAY_WINDOW" in r
    nachladen = "REQUEST_INSTALL_PACKAGES" in r
    laedt_code = ruft("Ldalvik/system/DexClassLoader;", "Ldalvik/system/InMemoryDexClassLoader;",
                      "Ldalvik/system/DexFile;->loadDex")
    versteckt = not app.symbol or ruft("->setComponentEnabledSetting")
    schickt_sms = "SEND_SMS" in r and ruft("Landroid/telephony/SmsManager;->send")
    texte = app.code.texte
    klein = {t.lower() for t in texte if 4 <= len(t) <= 200}

    if hilfe and sms and (ueber or mitlesen):
        dazu("Bankdieb", 70, "Sie kann Eingaben mitlesen, sich über andere Apps legen und SMS lesen. "
             "So arbeiten Banking-Trojaner.",
             "It can read what you type, cover other apps and read text messages. "
             "Banking trojans work like this.")
    elif hilfe and sms:
        dazu("Mitlesen", 45, "Sie kann Eingaben mitlesen und SMS lesen.",
             "It can read what you type and read text messages.")
    elif hilfe and ueber:
        dazu("Fernsteuern", 30, "Sie kann andere Apps bedienen und überdecken.",
             "It can operate and cover other apps.")
    ziele = [b for b in _BANK if any(t.startswith(b) for t in klein)]
    if len(ziele) >= 4 and (hilfe or ueber or sms):
        dazu("Banklisten", 60, "Sie enthält eine Liste von Bank-Apps, die sie beobachtet.",
             "It contains a list of banking apps that it watches.")
    if sms_an and e.get("android.provider.Telephony.SMS_RECEIVED", 0) >= 999:
        dazu("SmsAbfangen", 35, "Sie will SMS vor allen anderen Apps bekommen.",
             "It wants to get text messages before any other app.")
    if ruft("->abortBroadcast") and sms_an:
        dazu("SmsVerstecken", 45, "Sie kann SMS verstecken, bevor du sie siehst.",
             "It can hide text messages before you see them.")
    if schickt_sms and sms_an and versteckt and not app.symbol:
        dazu("SmsVersand", 50, "Sie verschickt SMS, ohne in der App-Übersicht zu erscheinen.",
             "It sends text messages without showing up in the app drawer.")
    elif schickt_sms and any(re.fullmatch(r"\d{4,5}", t) for t in texte) and len(texte) < 6000:
        dazu("Abofalle", 40, "Sie schickt SMS an Kurznummern. Das kann teuer werden.",
             "It sends texts to short numbers. That can get expensive.")
    if verwalter and ruft("DevicePolicyManager;->lockNow", "DevicePolicyManager;->resetPassword"):
        dazu("Sperren", 40, "Sie kann das Handy sperren und das Passwort ändern.",
             "It can lock the phone and change the password.", "verwalter")
    elif verwalter:
        dazu("Verwalter", 15, "Sie will Geräte-Administrator werden und lässt sich dann schwer "
             "löschen.", "It wants to be device administrator, which makes it hard to remove.",
             "verwalter")
    if ruft("Ljavax/crypto/Cipher;") and any(
            w in t for t in klein for w in ("your files have been", "files are encrypted",
                                            "bitcoin address", "pay the ransom")):
        dazu("Erpresser", 100, "Sie verschlüsselt Dateien und verlangt Geld.",
             "It encrypts files and demands money.")
    if not app.symbol and "INTERNET" in r and "android.intent.action.BOOT_COMPLETED" in e:
        dazu("Unsichtbar", 30, "Sie startet mit dem Handy, taucht aber nicht in der App-Übersicht "
             "auf.", "It starts with the phone but does not show up in the app drawer.")
    if ruft("->setComponentEnabledSetting") and (sms or hilfe):
        dazu("Verstecken", 25, "Sie kann ihr eigenes Symbol verstecken.",
             "It can hide its own icon.")
    if nachladen and laedt_code:
        dazu("Nachladen", 25, "Sie kann weitere Apps und Programmcode nachladen.",
             "It can load more apps and program code.")
    elif laedt_code and len(app.code.klassen) < 60:
        dazu("CodeLaden", 40, "Sie besteht fast nur aus einem Lader für versteckten Code.",
             "It is little more than a loader for hidden code.")
    spion = {"RECORD_AUDIO", "READ_CONTACTS", "ACCESS_FINE_LOCATION", "READ_CALL_LOG", "READ_SMS",
             "CAMERA", "PROCESS_OUTGOING_CALLS"} & r
    if len(spion) >= 5 and versteckt and not app.symbol:
        dazu("Spion", 70, "Sie überwacht Standort, Gespräche und Nachrichten und versteckt sich.",
             "It watches location, calls and messages and hides itself.")
    elif len(spion) >= 6:
        dazu("VieleRechte", 20, "Sie will auf fast alles zugreifen.",
             "It wants access to almost everything.")
    if any(t.startswith(("https://api.telegram.org/bot", "api.telegram.org/bot")) for t in klein) and (
            sms or mitlesen):
        dazu("Telegram", 60, "Sie schickt Nachrichten an einen fremden Telegram-Kanal.",
             "It sends your messages to a stranger's Telegram channel.")
    if ruft("Ljava/lang/Runtime;->exec") and any(t in klein for t in ("/system/bin/su", "/system/xbin/su",
                                                                     "su -c")):
        dazu("Root", 15, "Sie versucht, volle Kontrolle über das Handy zu bekommen.",
             "It tries to get full control of the phone.")
    if any(w in t for t in klein for w in ("stratum+" "tcp://", "coinhive", "xmrig")):
        dazu("Schürfer", 90, "Sie berechnet heimlich Kryptogeld.", "It secretly mines cryptocurrency.")
    for datei, packer in _PACKER.items():
        if any(datei in n for n in app.dateien):
            dazu("Verpackt", 25, f"Ihr Code ist mit „{packer}“ verpackt und nicht einsehbar.",
                 f"Its code is packed with “{packer}” and cannot be inspected.")
            break
    if app.zertifikat == _TESTSCHLUESSEL and (sms or hilfe or nachladen):
        dazu("Testschlüssel", 35, "Sie ist mit einem öffentlichen Testschlüssel unterschrieben.",
             "It is signed with a public test key.")
    if app.ziel and app.ziel < 23 and (sms or ueber or "READ_CONTACTS" in r):
        dazu("AltesZiel", 20, "Sie ist für ein sehr altes Android gebaut und bekommt so alle Rechte "
             "ohne Nachfrage.",
             "It targets a very old Android and so gets every permission without asking.")
    return fertig

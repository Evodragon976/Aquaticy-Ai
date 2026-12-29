"""Aquaticy Drive verbinden: eigene Dateien dort finden, lesen, holen und neue speichern (20.4.0).

Drive macht in seinen Einstellungen einen Schluessel fuer Aquaticy: ``aqd1.<Adresse>.<Marke>``. Die
Marke geht nur an genau diese Adresse. Weiterleitungen folgt Aquaticy nie, und erlaubt sind nur
oeffentliche https-Adressen (netguard) -- in Aquaticy mit Ultra auch ein Drive auf diesem Rechner.

Was aus Drive kommt, ist privat und zugleich fremder Text. Was daraus folgt, steht in tools.py
(``privat_gelesen``). Welche Datei gemeint ist, findet drive_fragen.py heraus.
"""

from __future__ import annotations

import base64
import contextlib
import json
import re
import time
from collections.abc import Iterator
from typing import Any, NamedTuple
from urllib.parse import urlsplit

import httpx

from aquaticy import __version__, netguard
from aquaticy.config import DRIVE_KEY_NAME
from aquaticy.dateien import DateiFehler, name_sauber

#: Erst seit dieser Fassung macht Drive Schluessel fuer Apps.
AB_VERSION = (1, 1, 0)
#: Groessere Dateien holt Aquaticy nicht ganz, es liest nur ihren Text.
MAX_HOLEN = 25_000_000
#: In so grossen Teilen holt Aquaticy eine Datei. So liegt sie auch in Drive, und Vercel laesst je
#: Antwort nur 4,5 MB sicher durch.
JE_TEIL = 4 * 1024 * 1024
#: So viele Dateien hat ein Drive hoechstens.
MAX_DATEIEN = 5000
HIER = frozenset({"localhost", "127.0.0.1", "::1"})

_SCHLUESSEL = re.compile(
    r"aqd1\.([A-Za-z0-9_-]{8,700})\.([A-Za-z0-9_-]{10,1000}\.[A-Za-z0-9_-]{10,200})")
_WIRT = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
_KENNUNG = re.compile(r"[0-9a-f]{24}")


class DriveFehler(DateiFehler):
    """Drive geht gerade nicht -- mit einem Satz, warum (deutsch, englisch).

    *art*: "getrennt" (kein Schluessel), "schluessel" (gilt nicht mehr), "netz" (keine oder eine
    kaputte Antwort: noch einmal versuchen lohnt sich) oder leer.
    """

    def __init__(self, text: str, en: str = "", art: str = "") -> None:
        super().__init__(text, en)
        self.art = art


class Zugang(NamedTuple):
    adresse: str  # "https://drive.example", ohne Schraegstrich am Ende
    marke: str

    @property
    def wirt(self) -> str:
        return urlsplit(self.adresse).netloc

    @property
    def hier(self) -> bool:
        """Laeuft dieses Drive auf demselben Rechner?"""
        return (urlsplit(self.adresse).hostname or "") in HIER


def _kaputt() -> DriveFehler:
    return DriveFehler("Dieser Schlüssel ist beschädigt. Kopier ihn in Aquaticy Drive noch einmal.",
                       "This key is damaged. Copy it from Aquaticy Drive again.", "schluessel")


def zugang(schluessel: object, lokal: bool = False) -> Zugang:
    """Zerlegt einen Schluessel aus Drive.

    Die Adresse darin ist fremde Eingabe: Es zaehlt nur die Herkunft, kein Pfad und kein Name.

    Args:
        lokal: Ist auch ein Drive auf diesem Rechner erlaubt?
    """
    treffer = _SCHLUESSEL.fullmatch("".join(str(schluessel or "").split()))
    if not treffer:
        raise DriveFehler(
            "Das ist kein Schlüssel aus Aquaticy Drive. Er beginnt mit „aqd1.“ und steht dort "
            "unter „Einstellungen“, „App verbinden“.",
            "That is not a key from Aquaticy Drive. It starts with “aqd1.” and you get it there "
            "under “Einstellungen”, “App verbinden”.", "schluessel")
    try:
        roh = base64.urlsafe_b64decode(treffer[1] + "=" * (-len(treffer[1]) % 4)).decode("ascii")
        teile = urlsplit(roh)
        wirt, port = (teile.hostname or "").lower(), teile.port
    except ValueError:
        raise _kaputt() from None
    if (not re.fullmatch(r"[\x21-\x7e]{1,300}", roh) or "\\" in roh or "@" in teile.netloc
            or teile.path not in ("", "/") or teile.query or teile.fragment
            or teile.scheme not in ("http", "https")
            or not (wirt in HIER or _WIRT.fullmatch(wirt))):
        raise _kaputt()
    if wirt in HIER and not lokal:
        raise DriveFehler(
            "Dieses Drive läuft nur auf einem einzelnen Rechner. Von hier aus ist es nicht zu "
            "erreichen. Das geht nur mit Aquaticy auf demselben Rechner und mit Ultra.",
            "This Drive only runs on a single computer and can't be reached from here. That only "
            "works with Aquaticy on the same computer and with Ultra.", "schluessel")
    if wirt not in HIER and teile.scheme != "https":
        raise DriveFehler("Die Adresse deines Drives muss mit https beginnen. Sonst könnte jeder "
                          "auf dem Weg den Schlüssel mitlesen.",
                          "The address of your Drive must start with https. Otherwise anyone on "
                          "the way could read the key.", "schluessel")
    name = f"[{wirt}]" if ":" in wirt else wirt
    return Zugang(f"{teile.scheme}://{name}" + (f":{port}" if port else ""), treffer[2])


def von(settings: Any) -> Zugang:
    """Der Zugang aus den Einstellungen. Die Adresse wird jedes Mal neu geprueft."""
    schluessel = str(getattr(settings, "drive_key", "") or "").strip()
    if not schluessel:
        raise DriveFehler("Aquaticy Drive ist nicht verbunden.",
                          "Aquaticy Drive is not connected.", "getrennt")
    return zugang(schluessel, bool(getattr(settings, "drive_lokal", False)))


def verbunden(settings: Any) -> bool:
    """Ist ein Drive eingetragen? Fragt nicht nach, ob es gerade antwortet."""
    try:
        return bool(von(settings))
    except DriveFehler:
        return False


# -- Was Drive zurueckgibt ------------------------------------------------------------------------

class Eintrag(NamedTuple):
    """Eine Datei in Drive."""

    id: str
    name: str
    groesse: int
    art: str  # bild, video, dokument, audio, andere
    ort: str  # "Wohnung / Verträge", leer: ganz oben
    hoch: int  # wann hochgeladen (Sekunden seit 1970)
    sauber: bool  # Ai-guard und ClamAV haben nichts gefunden


class Liste(NamedTuple):
    konto: str
    dateien: list[Eintrag]  # die neueste zuerst
    ordner: dict[str, str]  # Kennung -> "Wohnung / Verträge"
    belegt: int
    grenze: int
    speichern: bool  # Darf Aquaticy dort neue Dateien ablegen?
    bis: int  # So lange gilt der Schluessel.


def _zahl(wert: Any) -> int:
    return wert if isinstance(wert, int) and not isinstance(wert, bool) \
        and 0 <= wert < 2 ** 53 else 0


def _worte(wert: Any, hoechstens: int = 180) -> str:
    """Ein Name aus Drive. Er kann von einem Fremden stammen, der die Datei geschickt hat."""
    from aquaticy.injection import clean_text

    return " ".join(clean_text(str(wert or "")).split())[:hoechstens] \
        if isinstance(wert, str) else ""


def _ordnerwege(roh: Any) -> dict[str, str]:
    namen: dict[str, tuple[str, str]] = {}
    for o in roh if isinstance(roh, list) else []:
        if isinstance(o, dict) and isinstance(o.get("id"), str) and _worte(o.get("name")):
            namen[o["id"]] = (_worte(o["name"], 80), str(o.get("in") or ""))
    wege = {}
    for kennung in list(namen)[:MAX_DATEIEN]:
        weg: list[str] = []
        stelle = kennung
        while stelle in namen and len(weg) < 20:  # Ein Kreis endet hier.
            weg.insert(0, namen[stelle][0])
            stelle = namen[stelle][1]
        wege[kennung] = " / ".join(weg)
    return wege


def _liste_aus(d: dict[str, Any]) -> Liste:
    app, platz = d.get("app"), d.get("speicher")
    if not isinstance(d.get("dateien"), list) or not isinstance(app, dict):
        raise DriveFehler("Dein Drive antwortet anders als erwartet. Vielleicht ist es eine alte "
                          "Fassung.", "Your Drive answers differently than expected. Maybe it is "
                          "an old version.")
    platz = platz if isinstance(platz, dict) else {}
    wege = _ordnerwege(d.get("ordner"))
    dateien = []
    for f in d["dateien"][:MAX_DATEIEN]:
        if not isinstance(f, dict) or not _KENNUNG.fullmatch(str(f.get("id") or "")):
            continue
        dateien.append(Eintrag(f["id"], name_sauber(_worte(f.get("name")), "Datei"),
                               _zahl(f.get("groesse")), _worte(f.get("art"), 20),
                               wege.get(str(f.get("ordner") or ""), ""), _zahl(f.get("hoch")),
                               f.get("stufe") == "sauber"))
    dateien.sort(key=lambda e: (-e.hoch, e.name.casefold()))
    return Liste(_worte(d.get("name"), 60), dateien, wege, _zahl(platz.get("belegt")),
                 _zahl(platz.get("grenze")), app.get("rechte") == "speichern",
                 _zahl(app.get("bis")))


# -- Verbindung -----------------------------------------------------------------------------------

#: Was Drive mit diesen Nummern meint. Den deutschen Satz nimmt Aquaticy von Drive selbst.
_ENGLISCH = {
    404: "This file is no longer in your Drive.",
    409: "Ai-guard advises caution with this file. Look at it in Aquaticy Drive first.",
    413: "The file is too big for your Drive (100 MB at most).",
    422: "Ai-guard in your Drive deleted the file because it looks dangerous.",
    429: "That was too much at once for your Drive. Wait a moment.",
    507: "There is no space left in your Drive, or its free monthly quota is used up.",
}


class Drive:
    """Spricht mit einem Drive -- nur ueber die Wege, die es fuer Apps freigibt."""

    def __init__(self, ziel: Zugang, client: httpx.Client | None = None) -> None:
        self.ziel = ziel
        # trust_env=False: Ueber einen Proxy aus der Umgebung ginge die Marke sonst offen hinaus.
        self._client = client or (httpx.Client(trust_env=False) if ziel.hier
                                  else netguard.guarded_client())

    def __enter__(self) -> Drive:
        return self

    def __exit__(self, *_: object) -> None:
        self._client.close()

    def _ruf(self, methode: str, pfad: str, *, daten: Any = None, roh: bytes | None = None,
             kopf: dict[str, str] | None = None, frist: float = 45.0,
             hoechstens: int = 12_000_000) -> bytes:
        kopfzeilen = {"Authorization": f"Bearer {self.ziel.marke}", "X-Drive": "1",
                      "User-Agent": f"Aquaticy/{__version__}", **(kopf or {})}
        if daten is not None:
            roh = json.dumps(daten, ensure_ascii=False).encode("utf-8", "replace")
            kopfzeilen["Content-Type"] = "application/json"
        try:
            anfrage = self._client.build_request(
                methode, self.ziel.adresse + pfad, content=roh, headers=kopfzeilen,
                timeout=httpx.Timeout(frist, connect=10.0))
            with contextlib.closing(self._client.send(anfrage, stream=True,
                                                      follow_redirects=False)) as antwort:
                inhalt = netguard.read_response(antwort, hoechstens,
                                                time.monotonic() + frist + 15)
                status = antwort.status_code
        except netguard.TooLarge:
            raise DriveFehler("Diese Datei ist zu groß.", "This file is too big.") from None
        except netguard.Unresolvable:
            raise self._stumm() from None
        except netguard.BlockedTarget:
            raise DriveFehler("Die Adresse deines Drives führt in ein privates Netz. Das ist "
                              "nicht erlaubt.", "The address of your Drive leads into a private "
                              "network. That is not allowed.") from None
        except (httpx.HTTPError, httpx.InvalidURL, OSError):
            raise self._stumm() from None
        if 200 <= status < 300:
            return inhalt
        raise self._abgelehnt(status, inhalt)

    def _stumm(self) -> DriveFehler:
        if self.ziel.hier:
            return DriveFehler(
                f"Dein Drive auf diesem Rechner antwortet nicht ({self.ziel.wirt}). Starte es mit "
                "`python tools/start.py`.", f"Your Drive on this computer doesn't answer "
                f"({self.ziel.wirt}). Start it with `python tools/start.py`.", "netz")
        return DriveFehler(
            f"Dein Drive antwortet gerade nicht ({self.ziel.wirt}). Versuch es gleich noch einmal.",
            f"Your Drive doesn't answer right now ({self.ziel.wirt}). Try again in a moment.",
            "netz")

    def _abgelehnt(self, status: int, inhalt: bytes) -> DriveFehler:
        satz = ""
        with contextlib.suppress(ValueError, RecursionError, TypeError, KeyError):
            satz = _worte(json.loads(inhalt)["fehler"], 300)
        if status == 401 and satz:
            return DriveFehler(
                "Der Schlüssel für dein Drive gilt nicht mehr. Mach in Drive einen neuen und "
                "verbinde es noch einmal.", "The key for your Drive is no longer valid. Create a "
                "new one in Drive and connect it again.", "schluessel")
        if status == 401 or 300 <= status < 400:
            return DriveFehler(
                f"Unter {self.ziel.wirt} antwortet nicht dein Drive, sondern eine Anmeldung oder "
                "Umleitung davor. Öffne Drive über seine Hauptadresse und mach dort einen neuen "
                "Schlüssel.", f"At {self.ziel.wirt} it is not your Drive that answers but a login "
                "or redirect in front of it. Open Drive at its main address and create a new key "
                "there.")
        if status == 403:
            return DriveFehler(
                "Das darf dein Schlüssel für Drive nicht. Er darf nur lesen. Mach in Drive einen "
                "neuen mit „Lesen und neue Dateien speichern“.", "Your Drive key may not do that. "
                "It is read-only. Create a new one in Drive with “Lesen und neue Dateien "
                "speichern”.")
        if satz and status in _ENGLISCH:
            return DriveFehler(satz, _ENGLISCH[status])
        return DriveFehler(
            f"Dein Drive meldet einen Fehler ({status}). Versuch es gleich noch einmal.",
            f"Your Drive reports an error ({status}). Try again in a moment.",
            "netz" if status >= 500 else "")

    def _json(self, methode: str, pfad: str, **mehr: Any) -> dict[str, Any]:
        inhalt = self._ruf(methode, pfad, **mehr)
        try:
            d = json.loads(inhalt)
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            d = None
        if not isinstance(d, dict):
            raise DriveFehler(f"Unter {self.ziel.wirt} läuft kein Aquaticy Drive.",
                              f"There is no Aquaticy Drive at {self.ziel.wirt}.")
        return d

    # -- Lesen ------------------------------------------------------------------------------------

    def version_pruefen(self) -> None:
        text = str(self._json("GET", "/api/status").get("version") or "")
        treffer = re.fullmatch(r"(\d{1,4})\.(\d{1,4})\.(\d{1,4})", text)
        if not treffer:
            raise DriveFehler(f"Unter {self.ziel.wirt} läuft kein Aquaticy Drive.",
                              f"There is no Aquaticy Drive at {self.ziel.wirt}.")
        if tuple(int(z) for z in treffer.groups()) < AB_VERSION:
            ab = ".".join(map(str, AB_VERSION))
            raise DriveFehler(f"Dein Drive ist noch {text}. Verbinden geht ab {ab}.",
                              f"Your Drive is still {text}. Connecting works from {ab}.")

    def liste(self, frisch: bool = False) -> Liste:
        """Alle Dateien. Ohne *frisch* darf sie bis zu einer Minute alt sein, das kostet Drive
        nichts von seiner freien Menge."""
        return _liste_aus(self._json("GET", "/api/liste" + ("?frisch=1" if frisch else "")))

    def text(self, datei: Eintrag) -> tuple[str, str]:
        """Der Text eines Dokuments, wie Drive ihn liest, und ein Hinweis dazu."""
        d = self._json("POST", "/api/lesen", daten={"id": datei.id, "was": "text"}, frist=90.0)
        abschnitte = d.get("abschnitte")
        if not isinstance(abschnitte, list):
            bloecke = d.get("bloecke")
            erster = bloecke[0] if isinstance(bloecke, list) and bloecke else {}
            grund = _worte(erster.get("text"), 300) if isinstance(erster, dict) else ""
            raise DriveFehler(grund or f"{datei.name} hat keinen Text.",
                              f"There is no text to read in {datei.name}.")
        teile = []
        for a in abschnitte:
            if isinstance(a, dict):
                titel, inhalt = _worte(a.get("titel")), str(a.get("text") or "")
                egal = re.fullmatch(r"(?:Seite|Tabelle|Folie)(?: \d+)?", titel)
                teile.append("\n".join(t for t in ("" if egal else titel, inhalt) if t))
        return "\n\n".join(t for t in teile if t.strip()), _worte(d.get("hinweis"), 300)

    def holen(self, datei: Eintrag, hoechstens: int = MAX_HOLEN, trotzdem: bool = False) -> bytes:
        """Die Datei selbst. *trotzdem*: Der Mensch will sie, obwohl Ai-guard zur Vorsicht raet."""
        if datei.groesse > hoechstens:
            grenze = hoechstens // 1_000_000
            raise DriveFehler(f"{datei.name} ist zu groß (höchstens {grenze} MB).",
                              f"{datei.name} is too big ({grenze} MB at most).")
        weg = f"/api/datei/{datei.id}" + ("?trotzdem=1" if trotzdem else "")

        def ruf(**kopf: str) -> bytes:
            return self._ruf("GET", weg, kopf=kopf, frist=90.0, hoechstens=hoechstens)
        if datei.groesse <= JE_TEIL:
            return ruf()
        daten = bytearray()
        while len(daten) < datei.groesse:
            von, bis = len(daten), min(len(daten) + JE_TEIL, datei.groesse) - 1
            teil: bytes = self._mehrmals(lambda v=von, b=bis: ruf(Range=f"bytes={v}-{b}"), 2)
            if not daten and len(teil) == datei.groesse:
                return teil  # Unterwegs hat jemand die Bitte um einen Teil ueberhoert.
            if len(teil) != bis - von + 1:
                raise DriveFehler(f"{datei.name} kam nicht vollständig an. Versuch es gleich noch "
                                  "einmal.", f"{datei.name} did not arrive completely. Try again "
                                  "in a moment.", "netz")
            daten += teil
        return bytes(daten)

    # -- Speichern --------------------------------------------------------------------------------

    def speichern(self, name: str, daten: bytes, ordner: str = "") -> str:
        """Legt eine neue Datei in Drive ab. Returns: wie sie dort heisst.

        Gibt es den Namen schon, nennt Drive sie "Notiz (2).txt". Ueberschrieben wird nie etwas.
        """
        start = self._json("POST", "/api/hochladen/start",
                           daten={"name": name, "groesse": len(daten), "ordner": ordner})
        marke, teil = str(start.get("marke") or ""), _zahl(start.get("teil"))
        if not re.fullmatch(r"[\x21-\x7e]{10,4000}", marke) or not 1024 <= teil <= 64_000_000:
            raise DriveFehler("Dein Drive antwortet anders als erwartet.",
                              "Your Drive answers differently than expected.")
        try:
            for nr, stelle in enumerate(range(0, len(daten), teil)):
                self._mehrmals(lambda n=nr, s=stelle: self._ruf(
                    "PUT", f"/api/hochladen/teil?n={n}", roh=daten[s:s + teil],
                    kopf={"X-Marke": marke}, frist=90.0), 2)
        except DriveFehler:
            with contextlib.suppress(DriveFehler):  # Sonst raeumt Drive den Rest nachts weg.
                self._ruf("POST", "/api/hochladen/abbruch", daten={"marke": marke}, frist=15.0)
            raise
        # Hier prueft Drive auf Viren, das dauert. Geht nur die Antwort verloren, fragt Aquaticy mit
        # derselben Marke nach. Ein neuer Anfang ergaebe die Datei doppelt.
        fertig = self._mehrmals(lambda: self._json(
            "POST", "/api/hochladen/fertig", daten={"marke": marke}, frist=150.0), 3)
        return name_sauber(_worte(fertig.get("name")), name)

    @staticmethod
    def _mehrmals(tun: Any, oft: int) -> Any:
        for versuch in range(1, oft + 1):
            try:
                return tun()
            except DriveFehler as exc:
                if exc.art != "netz" or versuch == oft:
                    raise
                time.sleep(0.7 * versuch)
        return None


@contextlib.contextmanager
def offen(settings: Any) -> Iterator[Drive]:
    """Das verbundene Drive: ``with drive.offen(settings) as d: d.liste()``."""
    with Drive(von(settings)) as d:
        yield d


# -- Einstellungen --------------------------------------------------------------------------------

def _merken(settings: Any, schluessel: str) -> None:
    """Speichert den Schluessel: bei Konten im Schluesselbund, sonst in der .env. Leer: weg."""
    tresor = getattr(settings, "secret_vault", None)
    if tresor is not None:
        tresor.set_secret(DRIVE_KEY_NAME, schluessel)
    else:
        from aquaticy.config import DEFAULT_ENV_PATH, find_env_file, load_env, write_env_file

        datei = write_env_file({DRIVE_KEY_NAME: schluessel},
                               settings.env_path or find_env_file() or DEFAULT_ENV_PATH)
        load_env(datei, override=True)  # Sonst gaelte der alte Schluessel bis zum Neustart.
    settings.drive_key = schluessel


def _kurz(ziel: Zugang, liste: Liste) -> dict[str, Any]:
    return {"wirt": ziel.wirt, "adresse": ziel.adresse, "konto": liste.konto,
            "speichern": liste.speichern, "bis": liste.bis, "dateien": len(liste.dateien)}


def verbinden(settings: Any, schluessel: object) -> dict[str, Any]:
    """Prueft einen Schluessel bei seinem Drive und merkt ihn sich, wenn er gilt.

    Raises:
        DriveFehler: Der Schluessel gilt nicht, oder Drive antwortet nicht.
    """
    ziel = zugang(schluessel, bool(getattr(settings, "drive_lokal", False)))
    with Drive(ziel) as d:
        d.version_pruefen()
        liste = d.liste(frisch=True)
    _merken(settings, "".join(str(schluessel).split()))
    return ansicht(settings) | _kurz(ziel, liste)


def trennen(settings: Any) -> dict[str, Any]:
    """Vergisst den Schluessel. Ungueltig macht ihn nur Drive selbst."""
    _merken(settings, "")
    return ansicht(settings)


def ansicht(settings: Any, live: bool = False) -> dict[str, Any]:
    """Der Stand fuer die Einstellungen. Der Schluessel selbst ist nie dabei.

    Ohne *live* nur das, was hier gespeichert ist: Das geht sofort. Mit *live* fragt Aquaticy bei
    Drive nach, ob der Schluessel noch gilt und was er darf.
    """
    da = bool(str(getattr(settings, "drive_key", "") or "").strip())
    stand: dict[str, Any] = {"verbunden": da,
                             "lokal": bool(getattr(settings, "drive_lokal", False))}
    if not da:
        return stand
    try:
        ziel = von(settings)
        stand |= {"wirt": ziel.wirt, "adresse": ziel.adresse}
        if live:
            with Drive(ziel) as d:
                stand |= _kurz(ziel, d.liste())
    except DriveFehler as exc:
        stand |= {"error": str(exc), "error_en": exc.en}
    return stand

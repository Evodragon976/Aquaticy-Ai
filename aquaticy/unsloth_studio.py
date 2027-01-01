"""Unsloth Studio ansteuern: starten, Modell laden, Bild oder Video erstellen (21.0.0).

Alles laeuft auf dem eigenen Rechner. Was dabei gilt:

* **Nur bei Bedarf.** Studio startet, wenn jemand ein Modell waehlt oder ein Bild will, und endet
  nach :data:`LEERLAUF_SEKUNDEN` ohne Arbeit. So bleibt der Grafikspeicher frei. Endet Aquaticy,
  endet Studio mit (``unsloth_waechter.py``).
* **Nur fuer diesen Rechner.** Studio lauscht auf 127.0.0.1, auf einem Port, den das System
  waehlt. Er steht auf Studios eigener Ausgabe -- so spricht Aquaticy nie mit einem fremden
  Programm. Studios Werkzeuge (Websuche, Code ausfuehren) und der Cloudflare-Tunnel sind aus.
* **Mit Schluessel.** Beim ersten Start legt Aquaticy ein zufaelliges Passwort und damit einen
  Schluessel an. Beides liegt verschluesselt in ``<Datenordner>/unsloth/zugang.json``.
* **Nur bekannte Modelle.** Geladen wird nur, was in Studios eigenem Katalog steht oder in den
  festen Listen von ``unsloth_modelle.py`` (21.1.2) -- nie eine beliebige Adresse.
* **Installiert wird nur in den Einstellungen** (21.1.4). Dort steht auch, welches Modell der
  Standard ist (:meth:`Studio.standard`). Der Chat laedt nie von selbst eines herunter.
* **Nichts bleibt liegen.** Fertige Bilder und Videos holt Aquaticy ab und loescht sie in Studio.
  Verschluesselt liegen sie dann in Aquaticy, beim Chat.

Ein Auftrag laeuft gleichzeitig. :meth:`Studio.bild` und :meth:`Studio.video` hoeren auf
*abbruch* und sagen dem Rechner dann wirklich Bescheid, statt im Hintergrund weiterzurechnen.
"""

from __future__ import annotations

import atexit
import base64
import contextlib
import json
import math
import os
import re
import secrets
import shutil
import subprocess  # nosec B404 -- startet nur das eigene Studio, ohne Shell
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aquaticy import VERSION_LABEL, unsloth_modelle
from aquaticy import unsloth_setup as setup
from aquaticy.unsloth_modelle import SPRACH_ARTEN
from aquaticy.unsloth_sprache import Sprache
from aquaticy.unsloth_texte import SPEICHER, Meldung

#: So lange darf Studio ohne Arbeit laufen.
LEERLAUF_SEKUNDEN = 10 * 60
#: So lange ist Ruhe, bevor die Stimme Ollama weicht. Beim Vorlesen folgt Satz auf Satz.
RUHE_SEKUNDEN = 3.0
#: Der erste Start laedt viele Pakete -- auf langsamen Platten dauert das.
START_SEKUNDEN = 240.0
#: Ein Modell laden: der groesste Teil ist der einmalige Download.
LADE_SEKUNDEN = 6 * 3600.0
#: Beim ersten Mal holt Studio vorher noch sein Bildprogramm, rund 150 MB. Erst danach antwortet es.
PROGRAMM_SEKUNDEN = 45 * 60.0
#: Ein Bild auf einem Rechner ohne Grafikkarte kann lange dauern, ein Video erst recht.
BILD_SEKUNDEN = 45 * 60.0
VIDEO_SEKUNDEN = 3 * 3600.0
#: So lange wartet ein zweiter Auftrag auf den ersten.
WARTE_SEKUNDEN = 30 * 60.0
#: So oft hintereinander darf Studio auf die Frage nach dem Stand nicht antworten.
AUSSETZER = 6
#: So lange darf Studio nach "Abbrechen" noch zu Ende rechnen. Danach beendet Aquaticy es.
STOPP_SEKUNDEN = 30.0
#: Danach gehoert ein Werk in Studios Ordner zu keinem Auftrag mehr -- laenger rechnet keiner.
RESTE_SEKUNDEN = 4 * 3600.0

MAX_BILD = 40 * 1024 * 1024
MAX_VIDEO = 150 * 1024 * 1024
MAX_BESCHREIBUNG = 2_000

BENUTZER = "unsloth"
MODELL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
DATEI_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ /-]{0,199}\.gguf$", re.IGNORECASE)

#: "bild", "video" und "bearbeiten" bei Aquaticy -- und wie Studio sie nennt.
WEGE = {"bild": "images", "video": "video", "bearbeiten": "images"}
_JE_WEG = ("bild", "video")  # jeder Weg einmal
KATALOG_ART = {"image": "bild", "video": "video"}
#: Modelle, die ein vorhandenes Bild veraendern. Aus einer Beschreibung machen sie nichts. Welche
#: davon Aquaticy zum Bearbeiten anbietet, steht in ``unsloth_modelle.BEARBEITEN``.
NUR_BEARBEITEN = re.compile(r"edit|kontext|layered|inpaint|fill|upscal|control", re.IGNORECASE)
#: Was Aquaticy vorschlaegt -- das erste, das der Katalog kennt.
EMPFOHLEN = {
    "bild": ("unsloth/Z-Image-Turbo-GGUF", "unsloth/Qwen-Image-2.1-Turbo-GGUF",
             "unsloth/FLUX.1-schnell-GGUF"),
    "video": ("unsloth/Wan2.2-TI2V-5B-GGUF", "unsloth/LTX-2.5-GGUF", "unsloth/LTX-2.3-GGUF"),
}

#: Warum ein Modell hier nicht laeuft -- zu Studios festen Kennungen.
PASST_NICHT = {
    "needs_pytorch": "Dieses Modell braucht PyTorch. Das richtet Aquaticy nicht ein. Wähle ein "
                     "anderes Modell.",
    "no-engine-package": "Für dieses System gibt es noch kein Programm, das Bilder rechnet.",
    "unified-memory-load": "Der Speicher dieses Rechners reicht für dieses Modell nicht. Wähle "
                           "ein kleineres.",
}

FORMATE = ("quadrat", "quer", "hoch")
#: Seitenlaengen in Vielfachen von 64: Das nimmt jedes Modell im Katalog.
GROESSEN: dict[str, tuple[int, int]] = {
    "quadrat": (1024, 1024), "quer": (1344, 768), "hoch": (768, 1344)}
#: Ohne Grafikkarte kleiner: Ein Viertel der Pixel ist rund ein Viertel der Zeit.
GROESSEN_CPU: dict[str, tuple[int, int]] = {
    "quadrat": (512, 512), "quer": (640, 384), "hoch": (384, 640)}

#: Beim Bearbeiten behaelt das Bild seine Form. So viele Pixel hat es: dies mal dies.
SEITE, SEITE_CPU = 1024, 512

#: Ein Bild als Vorlage: Bytes, Typ, Breite und Hoehe (``media.reencode_image``).
Vorlage = tuple[bytes, str, int, int]
Fortschritt = Callable[[dict[str, Any]], None]
Abbruch = Callable[[], bool]


#: So nennt Studio sein Bildprogramm, und so sagt es, dass es nicht startet.
BILDPROGRAMM = re.compile(r"native engine|stable-diffusion\.cpp|\bsd-(?:cli|server)\b")
STARTET_NICHT = re.compile(r"could not start|cannot start")
#: Der wahre Grund steht im Protokoll. Ist das Programm schon gesperrt, kuerzt Studio ihn: Hinter
#: dem Namen der Bibliothek kann mitten im Wort Schluss sein.
FEHLT = re.compile(r"\bsd-(?:cli|server): error while loading shared libraries: "
                   r"(lib[\w+.-]*?\.so[\d.]*):")
ZU_ALT = re.compile(r"version .(?:GLIBC|GLIBCXX|CXXABI)_\d")
GRUND = re.compile(r'.*cannot start on this (?:host: |PC \()(.+?)(?:\. Kept the|\); it is|"|$)')
#: Damit kommt libgomp dazu -- je nachdem, was dieses Linux zum Installieren hat.
PAKETE = {
    "apt-get": "sudo apt-get update && sudo apt-get install -y libgomp1",
    "dnf": "sudo dnf install -y libgomp", "pacman": "sudo pacman -S gcc-libs",
    "zypper": "sudo zypper install libgomp1",
}


class StudioFehler(Meldung):
    """Es ging nicht -- der Text ist fuer Menschen gedacht."""


class Abgebrochen(StudioFehler):
    """Der Nutzer hat abgebrochen."""


class Beschaeftigt(StudioFehler):
    """Es laeuft schon ein Auftrag."""


@dataclass(frozen=True)
class Werk:
    """Ein fertiges Bild oder Video."""

    art: str
    daten: bytes
    mime: str
    modell: str
    breite: int
    hoehe: int
    sekunden: float = 0.0
    hinweis: str = ""  # 21.1.4: warum ein Video kuerzer ist als gewuenscht


def anzeigename(modell: str) -> str:
    """``unsloth/Z-Image-Turbo-GGUF`` -> ``Z-Image-Turbo``: der Name, unter dem man es kennt."""
    return re.sub(r"[-_.]?GGUF$", "", modell.rsplit("/", 1)[-1], flags=re.IGNORECASE) or modell


def modell_ordner() -> Path:
    """Der Ordner der Modelle. Ohne eigene Angabe ist das ``~/.cache/huggingface/hub``.

    21.0.1: Bis 21.0.0 zaehlte nur ``HF_HOME``. Lagen die Modelle mit einem der anderen Namen auf
    einer zweiten Festplatte, pruefte Aquaticy den Platz auf der falschen.
    """
    fest = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    if fest:
        return Path(fest).expanduser()
    daheim = os.environ.get("HF_HOME") or Path(
        os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache", "huggingface")
    return Path(daheim).expanduser() / "hub"


def _grund(antwort: Any) -> str:
    """Studios Fehlermeldung in einem Satz -- ohne Pfade dieses Rechners."""
    try:
        wert = antwort.json()
    except ValueError:
        wert = {}
    return _grund_aus(wert) or f"Fehler {antwort.status_code}"


def _grund_aus(wert: Any) -> str:
    detail: Any = wert.get("detail") if isinstance(wert, dict) else ""
    if not detail and isinstance(wert, dict):
        fehler = wert.get("error")
        detail = fehler.get("message") if isinstance(fehler, dict) else fehler
    if isinstance(detail, dict):
        detail = detail.get("message") or detail.get("error") or ""
    return meldung(detail)


def meldung(text: Any) -> str:
    """Macht aus einer Meldung von Studio eine kurze Zeile ohne Pfade."""
    zeile = " ".join(str(text or "").split())
    zeile = re.sub(r"(?:[A-Za-z]:)?[\\/](?:[^\\/\s'\"]+[\\/])+", "…/", zeile)
    return zeile if len(zeile) <= 300 else zeile[:299] + "…"


def _still(_: dict[str, Any]) -> None:
    pass


def _nie() -> bool:
    return False


class Studio:
    """Das eine Unsloth Studio dieser Installation."""

    def __init__(self, data_dir: Path | str) -> None:
        self.ordner = setup.wurzel(data_dir)
        self.data_dir = self.ordner.parent
        self._lock = threading.RLock()
        self._arbeit = threading.Lock()
        self._prozess: subprocess.Popen[bytes] | None = None
        self._client: Any = None
        self._uhr: threading.Timer | None = None
        self._geprueft: set[tuple[str, str]] = set()
        #: Nimmt Ollamas Modell aus dem Grafikspeicher und sagt, ob eines dort lag. Das setzt, wer
        #: die Einstellungen kennt (``bilder_chat.studio_mit_platz``).
        self.platz: Callable[[], bool] | None = None
        #: Ollama musste weichen: Vor seiner naechsten Antwort gibt Studio den Speicher zurueck.
        self.eng = False
        #: Diese Bibliothek fehlt Linux, und auch llama.cpp hat keine Kopie.
        self._fehlt = ""
        self.vorbereitung = Vorbereitung(self)
        self.sprache = Sprache(self)

    # -- Zugang und Katalog (Dateien) ----------------------------------------------------------

    @property
    def _zugang_datei(self) -> Path:
        return self.ordner / "zugang.json"

    @property
    def _katalog_datei(self) -> Path:
        return self.ordner / "modelle.json"

    def _zugang(self) -> dict[str, str]:
        """Passwort und Schluessel. Leer, wenn es keine gibt oder sie nicht mehr aufgehen."""
        from aquaticy.memory import CipherError
        from aquaticy.privacy import read_private

        try:
            wert = json.loads(read_private(self._zugang_datei, self.data_dir))
        except (OSError, ValueError, CipherError):
            return {}
        return {k: str(v) for k, v in wert.items()} if isinstance(wert, dict) else {}

    def _zugang_merken(self, passwort: str, schluessel: str) -> None:
        """Legt den Zugang ab. Klappt das nicht, laeuft Studio trotzdem: Der naechste Start legt
        dann einen neuen an.

        21.0.1: Er zaehlt nicht zu den 400 MB eines Kontos. Der Ordner hier ist der ganze
        Datenordner, und darin liegen auch Programme und Sicherungen. War er groesser, scheiterte
        an diesen paar Bytes die Einrichtung ("StorageFull").
        """
        from aquaticy.privacy import write_private

        with contextlib.suppress(OSError, ValueError):  # ValueError: Der Ordner ist ein Verweis
            write_private(self._zugang_datei,
                          json.dumps({"passwort": passwort, "schluessel": schluessel}).encode(),
                          self.data_dir, zaehlt=False)

    def katalog(self) -> dict[str, Any]:
        """Der zuletzt gelesene Katalog: ``{"modelle": [...], "gpu": ..., ...}`` -- ohne Start."""
        werte = setup.json_lesen(self._katalog_datei)
        if werte.get("gpu") and werte.get("fassung") != VERSION_LABEL:
            # Die vorige Fassung von Aquaticy bekam die Karte vielleicht nicht zum Rechnen. Diese
            # hat es noch nicht versucht: Bis zum naechsten Start zaehlt die Karte (21.0.2).
            werte.update(beschleunigt=True, video=True)
        return werte

    def modelle(self, art: str) -> list[dict[str, Any]]:
        alle = [m for m in self.katalog().get("modelle") or [] if isinstance(m, dict)]
        if art == "bearbeiten":  # eine feste Liste, damit sie gleich nach dem Update da ist
            return [{"id": k, "art": art, "name": anzeigename(k), **({"empfohlen": True} if not nr
                     else {})} for nr, k in enumerate(unsloth_modelle.BEARBEITEN)] if alle else []
        return [m for m in alle if m.get("art") == art]

    def wahl(self, art: str) -> str:
        """Das Modell, das fuer *art* (:data:`WEGE`) gemerkt ist -- sonst ""."""
        wert = str(setup.json_lesen(self.ordner / "wahl.json").get(art) or "")
        return wert if art in WEGE and MODELL_RE.fullmatch(wert) else ""

    def standard(self, art: str) -> str:
        """Das Modell, das der Chat fuer *art* nimmt: das gemerkte, wenn es installiert ist."""
        modell = self.wahl(art)
        return modell if modell and self.da(modell) else ""

    def waehlen(self, art: str, modell: str) -> None:
        """Macht ein installiertes Modell zum Standard. Leer: aus. Raises: StudioFehler."""
        if art not in WEGE:
            raise StudioFehler("Das gibt es nicht.")
        kennung = str(modell or "").strip()
        if kennung and not self.bekannt(art, kennung):
            raise StudioFehler("Dieses Modell kennt Unsloth Studio nicht. Wähle ein anderes.")
        if kennung and not self.da(kennung):
            raise StudioFehler("Dieses Modell ist noch nicht installiert.")
        datei = self.ordner / "wahl.json"
        try:
            setup.json_schreiben(datei, {**setup.json_lesen(datei), art: kennung})
        except OSError as exc:
            raise StudioFehler("Die Auswahl ließ sich nicht speichern.") from exc

    def installiert(self, art: str) -> list[str]:
        """Alle Modelle fuer *art*, die auf der Platte liegen."""
        return [str(m["id"]) for m in self.modelle(art) if self.da(str(m["id"]))]

    def nach_dem_installieren(self, art: str, modell: str) -> None:
        """Gibt es noch keinen Standard, ist es jetzt dieses Modell -- auch zum Bearbeiten, wenn es
        beides kann.
        """
        if art in SPRACH_ARTEN:
            if not self.sprache.standard(art):
                self.sprache.waehlen(art, modell)
            return
        for eine in WEGE:
            if self.bekannt(eine, modell) and not self.standard(eine):
                self.waehlen(eine, modell)

    def bekannt(self, art: str, modell: str) -> bool:
        """Steht *modell* fuer *art* im Katalog? Nur dann laedt Aquaticy es."""
        return bool(MODELL_RE.fullmatch(modell)) and \
            modell in {str(m.get("id")) for m in self.modelle(art)}

    def pruefe(self, art: str, modell: str) -> None:
        """Gibt es das Modell, auch unter denen fuer Sprache (21.1.2)? Raises: StudioFehler."""
        bekannt = (unsloth_modelle.sprachmodell(modell, art) is not None if art in SPRACH_ARTEN
                   else self.bekannt(art, modell))
        if not bekannt:
            raise StudioFehler("Dieses Modell kennt Unsloth Studio nicht. Wähle ein anderes.")

    # -- Prozess -------------------------------------------------------------------------------

    def laeuft(self) -> bool:
        prozess = self._prozess
        return self._client is not None and prozess is not None and prozess.poll() is None

    @contextlib.contextmanager
    def ruhe(self) -> Iterator[None]:
        """Zum Aktualisieren und Entfernen: Studio ist beendet, und kein Auftrag beginnt.

        Das Laden eines Modells bricht dafuer ab. Ein Bild oder Video, auf das jemand wartet, geht
        vor. Raises: Beschaeftigt.
        """
        self.vorbereitung.abbrechen()
        if not self._arbeit.acquire(timeout=10):
            raise Beschaeftigt("Unsloth Studio arbeitet noch an etwas anderem. Versuche es später "
                               "noch einmal.")
        try:
            with self.sprache._reihe():  # erst zu Ende sprechen
                self.stoppen()
            yield
        finally:
            self._arbeit.release()

    def starten(self, abbruch: Abbruch = _nie) -> None:
        """Startet Studio, wenn es nicht laeuft, und meldet sich an. Raises: StudioFehler."""
        with self._lock:
            if self.laeuft():
                self._uhr_stellen()
                return
            if setup.stand(self.data_dir)["laeuft"]:  # auch, wenn sie gerade erst anlaeuft
                raise StudioFehler("Unsloth Studio wird gerade eingerichtet. Danach geht es los.")
            if not setup.eingerichtet(self.data_dir):
                raise StudioFehler("Unsloth Studio ist noch nicht eingerichtet.")
            self._starten(abbruch)

    def erstes_mal(self) -> None:
        """Nach der Einrichtung: einmal starten, anmelden, den Katalog lesen und beenden.

        So stehen die Modelle in den Einstellungen, bevor jemand sie sucht -- und Aquaticy weiss,
        dass das Programm auf diesem Rechner wirklich laeuft. Raises: StudioFehler.
        """
        with self._lock:
            try:
                self._starten(_nie)
                # Ein Bildprogramm, das einmal nicht startete, sperrt Studio. Nach dem Aktualisieren
                # soll es das noch einmal versuchen (21.0.2).
                with contextlib.suppress(StudioFehler):
                    self._ruf("DELETE", "/api/settings/diffusion-accelerator-fallback")
            finally:
                self.stoppen()
        if not self.katalog().get("modelle"):
            raise StudioFehler("Unsloth Studio nennt keine Modelle.")

    def _starten(self, abbruch: Abbruch) -> None:
        with self._lock:
            self._aufraeumen()
            self._reste_loeschen()
            zugang = self._zugang()
            for versuch in range(2):
                neu = not zugang.get("passwort")
                if neu:
                    # Ohne Passwort kommt niemand mehr hinein -- dann beginnt Studios Anmeldung
                    # von vorn. Bilder oder Modelle gehen dabei nicht verloren.
                    shutil.rmtree(setup.studio_ordner(self.data_dir) / "auth", ignore_errors=True)
                    zugang = {"passwort": secrets.token_urlsafe(32), "schluessel": ""}
                self._hochfahren(zugang["passwort"] if neu else "", abbruch)
                if self._anmelden(zugang):
                    break
                self._beenden()
                if versuch:
                    raise StudioFehler("Die Anmeldung bei Unsloth Studio klappt nicht.")
                zugang = {}
            self._katalog_holen()
            self._uhr_stellen()

    def _hochfahren(self, passwort: str, abbruch: Abbruch) -> None:
        import httpx

        python = setup.python_programm(self.data_dir)
        if python is None:
            raise StudioFehler("Unsloth Studio ist noch nicht eingerichtet.")
        umgebung = setup.umgebung(self.data_dir)
        self._fehlt = setup.GOMP if setup.linux_fehlt(setup.GOMP, umgebung) else ""
        kopie = setup.bibliotheken(self.data_dir) if self._fehlt else ""
        if kopie:
            self._fehlt = ""
            umgebung["LD_LIBRARY_PATH"] = os.pathsep.join(
                p for p in (umgebung.get("LD_LIBRARY_PATH"), kopie) if p)
        if passwort:
            umgebung["UNSLOTH_STUDIO_PASSWORD"] = passwort
        befehl = [str(python), "-I", "-X", "utf8", "-m", "unsloth_cli", "studio",
                  "-H", "127.0.0.1", "-p", "0", "--api-only", "--disable-tools",
                  "--no-cloudflare", "--silent"]
        extra: dict[str, Any] = {}
        if os.name == "nt":  # pragma: no cover - nur unter Windows
            extra["creationflags"] = 0x08000000 | 0x00000200
        else:
            extra["start_new_session"] = True
        waechter = Path(__file__).with_name("unsloth_waechter.py")
        try:
            prozess = subprocess.Popen(  # nosec B603
                [sys.executable, "-I", str(waechter), str(self.ordner / "studio.log"), *befehl],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env=umgebung, cwd=self.ordner, **extra)
        except OSError as exc:
            raise StudioFehler("Unsloth Studio startet nicht.") from exc
        self._prozess = prozess
        port = self._port(prozess, abbruch)
        self._client = httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                                    follow_redirects=False, timeout=60)

    def _port(self, prozess: subprocess.Popen[bytes], abbruch: Abbruch) -> int:
        """Wartet, bis Studio seinen Port nennt."""
        gefunden: list[int] = []
        bereit = threading.Event()

        def lesen() -> None:
            for zeile in prozess.stdout or ():
                treffer = re.fullmatch(rb"PORT=(\d{1,5})\s*", zeile)
                if treffer:
                    gefunden.append(int(treffer.group(1)))
                    bereit.set()
            bereit.set()  # Studio ist zu Ende

        threading.Thread(target=lesen, daemon=True, name="aquaticy-unsloth-port").start()
        ende = time.monotonic() + START_SEKUNDEN
        while not bereit.wait(0.25):
            if abbruch():
                self._beenden()
                raise Abgebrochen("Abgebrochen.")
            if time.monotonic() > ende:
                self._beenden()
                raise StudioFehler("Unsloth Studio braucht zu lange zum Starten.")
        if not gefunden:
            self._beenden()
            raise StudioFehler("Unsloth Studio startet nicht. Der Grund steht im Protokoll "
                               "studio.log im Ordner unsloth.")
        return gefunden[0]

    def _anmelden(self, zugang: dict[str, str]) -> bool:
        """Meldet Aquaticy an. ``False``: Passwort und Schluessel gelten nicht mehr."""
        schluessel = zugang.get("schluessel", "")
        if schluessel:
            self._client.headers["Authorization"] = f"Bearer {schluessel}"
            if self._ruf("GET", "/api/inference/images/status").status_code != 401:
                return True
            del self._client.headers["Authorization"]
        antwort = self._ruf("POST", "/api/auth/login",
                            json={"username": BENUTZER, "password": zugang["passwort"]})
        if antwort.status_code != 200:
            return False
        marke = str(antwort.json().get("access_token") or "")
        antwort = self._ruf("POST", "/api/auth/api-keys", json={"name": "Aquaticy"},
                            headers={"Authorization": f"Bearer {marke}"})
        schluessel = str(antwort.json().get("key") or "") if antwort.status_code == 200 else ""
        if not schluessel:
            return False
        self._client.headers["Authorization"] = f"Bearer {schluessel}"
        self._zugang_merken(zugang["passwort"], schluessel)
        return True

    def _aufraeumen(self) -> None:
        """Wirft die Reste eines Laufs weg, der schon zu Ende ist."""
        if self._prozess is not None:
            self._beenden()

    def _reste_loeschen(self) -> None:
        """Endete Aquaticy mitten in einem Auftrag, liegt das Werk noch in Studio -- samt
        Beschreibung. Juengere Dateien bleiben: Vielleicht rechnet ein zweites Aquaticy (im
        Terminal) gerade daran.
        """
        alt = time.time() - RESTE_SEKUNDEN
        for name, muster in (("images", "*"), ("videos", "*"), ("audio", "part-*")):
            for datei in (setup.studio_ordner(self.data_dir) / name).rglob(muster):
                with contextlib.suppress(OSError):
                    if not datei.is_dir() and datei.lstat().st_mtime < alt:
                        datei.unlink()

    def _beenden(self) -> None:
        client, prozess = self._client, self._prozess
        self._client = self._prozess = None
        self._geprueft.clear()
        self.sprache.im_speicher = ""
        self.eng = False
        if client is not None:
            with contextlib.suppress(Exception):
                client.close()
        if prozess is None:
            return
        with contextlib.suppress(OSError):
            if prozess.stdin is not None:
                prozess.stdin.close()  # Der Waechter beendet Studio, sobald die Leitung zu ist.
        try:
            prozess.wait(timeout=25)
        except subprocess.TimeoutExpired:  # pragma: no cover - der Waechter haengt
            prozess.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                prozess.wait(timeout=5)
        with contextlib.suppress(OSError, ValueError):
            if prozess.stdout is not None:
                prozess.stdout.close()

    def stoppen(self) -> None:
        """Beendet Studio und gibt den Grafikspeicher frei."""
        with self._lock:
            if self._uhr is not None:
                self._uhr.cancel()
                self._uhr = None
            self._beenden()

    def _uhr_stellen(self) -> None:
        """Stellt die Uhr fuer den Leerlauf neu. Sie gibt es nur, solange Studio laeuft."""
        with self._lock:
            if self._uhr is not None:
                self._uhr.cancel()
                self._uhr = None
            if not self.laeuft():
                return
            uhr = threading.Timer(LEERLAUF_SEKUNDEN, self._leerlauf)
            uhr.daemon = True
            uhr.name = "aquaticy-unsloth-leerlauf"
            uhr.start()
            self._uhr = uhr

    def _leerlauf(self) -> None:
        if self.sprache.beschaeftigt() or not self._arbeit.acquire(blocking=False):
            self._uhr_stellen()
            return
        try:
            self.stoppen()
        finally:
            self._arbeit.release()

    # -- Rufe ----------------------------------------------------------------------------------

    def _ruf(self, methode: str, pfad: str, **angaben: Any) -> Any:
        """Ein Aufruf an Studio. Raises: StudioFehler, wenn es nicht antwortet."""
        import httpx

        client = self._client
        if client is None:
            raise StudioFehler("Unsloth Studio läuft nicht mehr.")
        try:
            return client.request(methode, pfad, **angaben)
        except (httpx.HTTPError, RuntimeError) as exc:
            raise self._keine_antwort(isinstance(exc, httpx.TimeoutException)) from exc

    def _keine_antwort(self, zu_langsam: bool) -> StudioFehler:
        """Haengt Studio nur, oder gibt es es nicht mehr?

        Bricht die Leitung, ist Studio meist gerade abgestuerzt (kein Speicher mehr). Bis der
        Waechter das gemeldet hat, vergeht ein Moment -- ohne ihn abzuwarten, spraeche der naechste
        Auftrag mit einem Programm, das es nicht mehr gibt.
        """
        prozess = self._prozess
        if prozess is not None and not zu_langsam:
            with contextlib.suppress(subprocess.TimeoutExpired):
                prozess.wait(timeout=3)
        if self.laeuft():
            return StudioFehler("Unsloth Studio antwortet nicht.")
        return StudioFehler("Unsloth Studio ist unerwartet zu Ende. Vielleicht reicht der "
                            "Speicher nicht.")

    def _json_ruf(self, methode: str, pfad: str, **angaben: Any) -> dict[str, Any]:
        antwort = self._ruf(methode, pfad, **angaben)
        if antwort.status_code >= 400:
            raise StudioFehler(f"Unsloth Studio meldet: {_grund(antwort)}")
        try:
            wert = antwort.json()
        except ValueError:
            wert = None
        if not isinstance(wert, dict):
            raise StudioFehler("Unsloth Studio hat unerwartet geantwortet.")
        # Dauert es laenger als 15 Sekunden, schickt Studio schon einmal "200". Geht es danach
        # schief, steht das nur im Inhalt (21.2.4).
        spaeter = wert.get("_deferred_error")
        if isinstance(spaeter, dict):
            raise StudioFehler(f"Unsloth Studio meldet: {_grund_aus(spaeter)}")
        return wert

    def _nachfragen(self, pfad: str, **angaben: Any) -> dict[str, Any]:
        """Wie weit ist es? Bleibt eine Antwort aus, ist noch nichts verloren (21.0.2 Stable).

        Vorher brach ein einziger Aussetzer einen Download von 20 GB ab -- oder ein Video, das schon
        eine halbe Stunde rechnete.
        """
        for versuch in range(1, AUSSETZER + 1):
            try:
                return self._json_ruf("GET", pfad, timeout=20, **angaben)
            except StudioFehler:
                if versuch == AUSSETZER or not self.laeuft():
                    raise
                time.sleep(0.5)
        raise AssertionError  # pragma: no cover - die Schleife endet immer vorher

    def _katalog_holen(self) -> None:
        """Merkt sich, welche Modelle es gibt und was dieser Rechner kann."""
        try:
            roh = self._json_ruf("GET", "/api/inference/media/catalog").get("models") or []
            geraet = self._json_ruf("GET", "/api/system/hardware")
        except StudioFehler:
            return  # der alte Katalog bleibt
        modelle: list[dict[str, Any]] = []
        for eintrag in roh if isinstance(roh, list) else []:
            if not isinstance(eintrag, dict):
                continue
            kennung, art = str(eintrag.get("id") or ""), KATALOG_ART.get(str(eintrag.get("kind")))
            familie = str(eintrag.get("family") or "")
            if art is None or not MODELL_RE.fullmatch(kennung) or \
                    NUR_BEARBEITEN.search(f"{familie} {kennung}"):
                continue
            modelle.append({"id": kennung, "art": art, "name": anzeigename(kennung)})
        bekannte = {m["id"] for m in modelle}
        modelle += [{"id": kennung, "art": art, "name": anzeigename(kennung)}
                    for art, kennung in unsloth_modelle.ZUSATZ
                    if bekannte and kennung not in bekannte]
        for art, kandidaten in EMPFOHLEN.items():
            bekannt = {m["id"]: m for m in modelle if m["art"] == art}
            bester = next((k for k in kandidaten if k in bekannt), "")
            if bester:
                bekannt[bester]["empfohlen"] = True
        gpu = geraet.get("gpu") if isinstance(geraet.get("gpu"), dict) else {}
        werte = {
            "zeit": time.time(), "fassung": VERSION_LABEL, "modelle": modelle,
            "gpu": str((gpu or {}).get("gpu_name") or "")[:120],
            "vram": float((gpu or {}).get("vram_total_gb") or 0),
            # "device_backend" fragt PyTorch, und das gibt es hier nicht: Da steht auch mit
            # Grafikkarte "cpu". Videos gibt es dagegen genau dann, wenn eine Karte rechnet.
            "beschleunigt": bool(geraet.get("video_supported"))
            or str(geraet.get("device_backend") or "cpu") != "cpu",
            "video": bool(geraet.get("video_supported")),
        }
        if modelle:
            with contextlib.suppress(OSError):
                setup.json_schreiben(self._katalog_datei, werte)

    # -- Modell laden --------------------------------------------------------------------------

    def _datei(self, modell: str) -> str:
        """Welche Fassung (Quantisierung) des Modells zu diesem Rechner passt."""
        gemerkt = self.katalog_dateien().get(modell, "")
        antwort = self._ruf("GET", "/api/hub/gguf-variants", params={"repo_id": modell},
                            timeout=60)
        if antwort.status_code >= 400:
            if gemerkt:
                return gemerkt  # ohne Netz: die Datei, die schon einmal lief
            raise StudioFehler("Das Modell lässt sich gerade nicht finden. Prüfe die "
                               "Internetverbindung.")
        wert = antwort.json()
        varianten = [v for v in wert.get("variants") or [] if isinstance(v, dict)
                     and DATEI_RE.fullmatch(str(v.get("filename") or ""))
                     and ".." not in str(v.get("filename"))]
        namen = {str(v["filename"]): v for v in varianten}
        if gemerkt in namen and namen[gemerkt].get("downloaded"):
            return gemerkt
        fest = unsloth_modelle.DATEI.get(modell, "")
        if fest in namen:
            return fest
        vorgabe = str(wert.get("default_variant") or "")
        for name, eintrag in namen.items():
            if vorgabe and vorgabe in (name, str(eintrag.get("quant") or "")):
                return name
        if not namen:
            raise StudioFehler("Dieses Modell hat keine Datei, die Aquaticy laden kann.")
        geladen = [n for n, v in namen.items() if v.get("downloaded")]
        return (geladen or sorted(namen, key=lambda n: _naehe(namen[n])))[0]

    @property
    def _dateien_datei(self) -> Path:
        return self.ordner / "dateien.json"

    def katalog_dateien(self) -> dict[str, str]:
        """Welche Datei eines Modells schon einmal lief: ``{Modell: Dateiname}``."""
        return {k: str(v) for k, v in setup.json_lesen(self._dateien_datei).items()
                if MODELL_RE.fullmatch(k) and DATEI_RE.fullmatch(str(v))}

    def _geladen(self, art: str) -> dict[str, Any]:
        return self._json_ruf("GET", f"/api/inference/{WEGE[art]}/status")

    def laden(self, art: str, modell: str, fortschritt: Fortschritt = _still,
              abbruch: Abbruch = _nie) -> dict[str, Any]:
        """Wie :meth:`_laden`. Reicht der Speicher nicht, macht Aquaticy Platz und versucht es
        noch einmal (21.2.4). Nur mit ``_arbeit``."""
        try:
            return self._laden(art, modell, fortschritt, abbruch)
        except Abgebrochen:
            raise
        except StudioFehler as exc:
            if not SPEICHER.search(str(exc)) or abbruch() or not self.platz_machen():
                raise
        return self._laden(art, modell, fortschritt, abbruch)

    def platz_machen(self, auch_stimme: bool = True) -> bool:
        """Raeumt den Grafikspeicher. Returns: ob dort etwas lag. Nur mit ``_arbeit``.

        Wer gerade spricht, haelt das Schloss der Stimme und laesst sie aus (*auch_stimme*).
        """
        etwas = False
        if self.laeuft():
            for art in _JE_WEG:
                with contextlib.suppress(StudioFehler):
                    if self._geladen(art).get("loaded"):
                        self.entladen(art)
                        etwas = True
            if auch_stimme:
                etwas = self.sprache.entladen() or etwas
        if self.platz is not None and self.platz():
            from aquaticy.local_model import BEFORE_USE

            self.eng = etwas = True
            if _alle_zurueck not in BEFORE_USE:
                BEFORE_USE.append(_alle_zurueck)
        return etwas

    def zurueckgeben(self, ruhe: float = 0.0) -> None:
        """Gibt den Speicher her, wenn Ollama dafuer weichen musste. Wartet auf niemanden.

        *ruhe*: So viele Sekunden muss der letzte Satz her sein. Beim Vorlesen folgt sonst gleich
        der naechste, und die Stimme muesste jedes Mal neu in den Speicher.
        """
        if not self.eng or not self._arbeit.acquire(blocking=False):
            return
        try:
            if self.sprache.beschaeftigt() or self.sprache.still_seit() < ruhe:
                return
            self.eng = False
            for art in _JE_WEG:
                self.entladen(art)
            self.sprache.entladen()
        finally:
            self._arbeit.release()

    def _laden(self, art: str, modell: str, fortschritt: Fortschritt,
               abbruch: Abbruch) -> dict[str, Any]:
        """Sorgt dafuer, dass *modell* bereit ist. Beim ersten Mal laedt Studio es aus dem Netz.

        *fortschritt* bekommt ``{"phase", "geladen", "gesamt"}``. Returns: Studios Stand.
        Raises: StudioFehler, Abgebrochen.
        """
        kennung = str(modell or "").strip()
        if not kennung:
            raise StudioFehler({
                "bild": "Es ist noch kein Modell für Bilder ausgewählt.",
                "video": "Es ist noch kein Modell für Videos ausgewählt."}.get(
                    art, "Es ist noch kein Modell zum Bearbeiten ausgewählt."))
        fortschritt({"phase": "starten", "geladen": 0, "gesamt": 0})
        self.starten(abbruch)
        if not self.bekannt(art, kennung):
            raise StudioFehler("Dieses Modell kennt Unsloth Studio nicht. Wähle ein anderes.")
        if art == "video" and not self.katalog().get("video"):
            fehler = self._keine_videos()
            if self.katalog().get("gpu"):
                self.stoppen()  # siehe unten
            raise fehler
        stand = self._geladen(art)
        if stand.get("loaded") and kennung in (stand.get("repo_id"), stand.get("display_repo_id")):
            return stand
        fortschritt({"phase": "suchen", "geladen": 0, "gesamt": 0})
        self.sprache.entladen()
        datei = self._datei(kennung)
        koerper = {"model_path": kennung, "gguf_filename": datei, "model_kind": "gguf"}
        self._platz_pruefen(art, koerper, kennung)
        if abbruch():
            raise Abgebrochen("Abgebrochen.")
        marke = "aquaticy-" + secrets.token_hex(12)
        try:
            self._bestellen(art, {**koerper, "load_token": marke}, fortschritt, abbruch)
            self._auf_laden_warten(art, fortschritt, abbruch)
        except BaseException as exc:
            with contextlib.suppress(StudioFehler):
                self._ruf("POST", f"/api/inference/{WEGE[art]}/unload",
                          json={"expected_load_id": marke}, timeout=60)
            if not isinstance(exc, StudioFehler):
                raise
            fehler = self._bildprogramm_fehler(exc)
            if fehler is exc:
                raise
            # Was dem Rechner fehlt und ob die Karte rechnet, sieht Aquaticy nur beim Start nach.
            # Studio endet deshalb: Der naechste Versuch beginnt von vorn (21.0.2 Stable).
            self.stoppen()
            raise fehler from None
        stand = self._geladen(art)
        if not stand.get("loaded"):
            raise StudioFehler("Das Modell ließ sich nicht laden.")
        with contextlib.suppress(OSError):
            setup.json_schreiben(self._dateien_datei, {**self.katalog_dateien(), kennung: datei})
            if self._liegt_da(kennung, datei) == (kennung in self._verborgen()):
                rest = self._verborgen() ^ {kennung}
                setup.json_schreiben(self._verborgen_datei, {"modelle": sorted(rest)})
        return stand

    def _bestellen(self, art: str, koerper: dict[str, Any], fortschritt: Fortschritt,
                   abbruch: Abbruch) -> None:
        """Laesst Studio das Modell laden. Es antwortet erst, wenn sein Bildprogramm da ist.

        Das holt es beim ersten Mal aus dem Netz. Bis 21.0.2 wartete Aquaticy darauf hoechstens
        fuenf Minuten, und "Abbrechen" wirkte so lange nicht.
        """
        ergebnis: list[BaseException] = []
        fertig = threading.Event()
        stand = {"phase": "vorbereiten", "geladen": 0, "gesamt": 0}
        fortschritt(stand)  # vorher: Dann ist die Grafikkarte frei, siehe Vorbereitung.starten

        def rufen() -> None:
            try:
                self._json_ruf("POST", f"/api/inference/{WEGE[art]}/load", json=koerper,
                               timeout=PROGRAMM_SEKUNDEN)
            except BaseException as exc:
                ergebnis.append(exc)
            finally:
                fertig.set()

        threading.Thread(target=rufen, daemon=True, name="aquaticy-unsloth-bestellung").start()
        while not fertig.wait(0.25):
            if abbruch():
                self.stoppen()  # Sonst laedt Studio danach noch das ganze Modell.
                raise Abgebrochen("Abgebrochen.")
            fortschritt(stand)
        if ergebnis:
            raise ergebnis[0]

    def _platz_pruefen(self, art: str, koerper: dict[str, str], modell: str) -> None:
        """Passt das Modell zu diesem Rechner und auf die Platte?"""
        if (art, modell) in self._geprueft:
            return
        plan = self._json_ruf("POST", f"/api/inference/{WEGE[art]}/download-plan", json=koerper,
                              timeout=120)
        grund = meldung(plan.get("incompatible_reason"))
        if grund:
            raise StudioFehler(PASST_NICHT.get(str(plan.get("incompatible_code") or "")) or
                               f"Dieses Modell läuft hier nicht. Unsloth Studio meldet: {grund}")
        braucht = float(plan.get("total_bytes") or 0) / 1e9  # nur, was noch fehlt
        frei = setup.frei_gb(modell_ordner())
        if braucht and frei is not None and frei < braucht + 1:
            raise StudioFehler(f"Zu wenig Platz auf der Festplatte: Es fehlen noch "
                               f"{braucht:.0f} GB vom Modell, frei sind {frei:.0f} GB.")
        self._geprueft.add((art, modell))
        self._teile_merken(modell, plan.get("entries"))

    # -- Mehrere Modelle (21.1.2) --------------------------------------------------------------

    @property
    def _teile_datei(self) -> Path:
        return self.ordner / "teile.json"

    def _teile_merken(self, modell: str, eintraege: Any) -> None:
        """Welche Teile dieses Modell gleich mitbringt (Textmodell, Farbmodell).

        Nur die loescht Aquaticy mit ihm wieder: Der Ordner von Hugging Face gehoert auch anderen
        Programmen, und was schon vorher da war, geht Aquaticy nichts an.
        """
        neu = {str(e.get("repo_id")) for e in eintraege or [] if isinstance(e, dict)}
        neu = {n for n in neu if MODELL_RE.fullmatch(n) and n != modell}
        alle = setup.json_lesen(self._teile_datei)
        gemerkt = alle.get(modell)
        bisher = {str(n) for n in gemerkt} if isinstance(gemerkt, list) else set()
        if neu - bisher:
            with contextlib.suppress(OSError):
                setup.json_schreiben(self._teile_datei, {**alle, modell: sorted(neu | bisher)})

    def loeschen(self, art: str, modell: str) -> None:
        """Loescht ein geladenes Modell von der Platte. Raises: StudioFehler, Beschaeftigt.

        Nur Modelle aus Aquaticys Listen. Teile, die sich mehrere Modelle teilen, bleiben, solange
        eines sie braucht -- das weiss Studio.
        """
        self.pruefe(art, modell)
        sprache = unsloth_modelle.sprachmodell(modell, art)
        self.vorbereitung.abbrechen(modell)
        if not self._arbeit.acquire(timeout=5):
            raise Beschaeftigt("Unsloth Studio arbeitet noch an etwas anderem. Versuche es später "
                               "noch einmal.")
        try:
            self.starten()
            if sprache is not None:
                with self.sprache._reihe():
                    self.sprache.vergessen(sprache)
                    self._von_der_platte(sprache.studio_id, sprache.variante)
                return
            self.entladen(art)
            self._von_der_platte(modell)
            teile = setup.json_lesen(self._teile_datei)
            eigene = teile.pop(modell, None)
            dateien = {k: v for k, v in self.katalog_dateien().items() if k != modell}
            with contextlib.suppress(OSError):
                setup.json_schreiben(self._teile_datei, teile)
                setup.json_schreiben(self._dateien_datei, dateien)
            andere = {str(n) for liste in teile.values() if isinstance(liste, list) for n in liste}
            for teil in eigene if isinstance(eigene, list) else []:
                if MODELL_RE.fullmatch(str(teil)) and teil not in andere:
                    with contextlib.suppress(StudioFehler):  # Braucht es noch jemand, bleibt es.
                        self._von_der_platte(str(teil))
            self._geprueft = {g for g in self._geprueft if g[1] != modell}
        finally:
            self._arbeit.release()
            self._uhr_stellen()

    def _von_der_platte(self, kennung: str, variante: str = "") -> None:
        auftrag = {"repo_id": kennung, **({"variant": variante} if variante else {})}
        folgen = self._json_ruf("POST", "/api/hub/delete-impact", json=auftrag, timeout=60)
        if folgen.get("blocked_by"):
            raise StudioFehler("Ein anderes Modell braucht dieses noch. Lösche zuerst das andere.")
        antwort = self._ruf("DELETE", "/api/models/delete-cached", json=auftrag, timeout=300)
        if antwort.status_code not in (200, 404):  # 404: Es ist schon weg.
            raise StudioFehler(f"Unsloth Studio meldet: {_grund(antwort)}")

    def da(self, modell: str) -> bool:
        """Ist ein Modell fuer Bilder oder Videos installiert?

        21.1.4: Fehlt die Datei, ist es das nicht. Nur wenn Aquaticy sie schon nach dem Laden nicht
        fand (Studio legt sie auf diesem Rechner woanders ab), gilt, was es sich gemerkt hat.
        """
        datei = self.katalog_dateien().get(modell, "")
        return bool(datei) and (self._liegt_da(modell, datei) or modell in self._verborgen())

    @staticmethod
    def _liegt_da(modell: str, datei: str) -> bool:
        with contextlib.suppress(OSError):
            staende = modell_ordner() / f"models--{modell.replace('/', '--')}" / "snapshots"
            return any((stand / datei).is_file() for stand in staende.iterdir())
        return False

    @property
    def _verborgen_datei(self) -> Path:
        return self.ordner / "verborgen.json"

    def _verborgen(self) -> set[str]:
        """Modelle, die Studio geladen hat und deren Datei Aquaticy trotzdem nicht sah."""
        liste = setup.json_lesen(self._verborgen_datei).get("modelle")
        return {str(m) for m in liste} if isinstance(liste, list) else set()

    def _auf_laden_warten(self, art: str, fortschritt: Fortschritt, abbruch: Abbruch) -> None:
        ende = time.monotonic() + LADE_SEKUNDEN
        leer = 0
        while True:
            if abbruch():
                raise Abgebrochen("Abgebrochen.")
            if time.monotonic() > ende:
                raise StudioFehler("Das Laden des Modells dauert zu lange.")
            wert = self._nachfragen(f"/api/inference/{WEGE[art]}/load-progress")
            phase = wert.get("phase")
            if phase == "error":
                raise StudioFehler(_lade_fehler(meldung(wert.get("error"))))
            if phase == "ready":
                return
            leer = leer + 1 if phase is None else 0
            if leer >= 4:  # nichts mehr im Gang: Der Stand sagt, ob es geklappt hat
                return
            geladen = wert.get("bytes_downloaded", wert.get("downloaded_bytes"))
            gesamt = wert.get("bytes_total", wert.get("expected_bytes"))
            fortschritt({"phase": "laden" if phase == "downloading" else "vorbereiten",
                         "geladen": int(geladen or 0), "gesamt": int(gesamt or 0)})
            time.sleep(0.5)

    def _bildprogramm_fehler(self, exc: StudioFehler) -> StudioFehler:
        """Startet Studios Bildprogramm nicht, steht der wahre Grund nur im Protokoll (21.0.2).

        Studio raet dann, einen Ordner zu loeschen. Das hilft nicht, wenn dem Rechner etwas fehlt.
        """
        text, protokoll = str(exc), ""
        if not BILDPROGRAMM.search(text):
            return exc
        with contextlib.suppress(OSError):
            protokoll = (self.ordner / "studio.log").read_text(encoding="utf-8", errors="replace")
        fehlt = (FEHLT.findall(protokoll) or [self._fehlt])[-1]
        if fehlt:
            return _fehlt_etwas(fehlt)
        if ZU_ALT.search(protokoll):
            return StudioFehler("Das Bildprogramm von Unsloth Studio startet nicht. Dein Linux ist "
                                "dafür zu alt. Es braucht etwa Ubuntu 22.04, Debian 12 oder neuer.")
        if not STARTET_NICHT.search(text):
            return exc
        grund = meldung((GRUND.findall(protokoll) or [""])[-1])
        return StudioFehler("Das Bildprogramm von Unsloth Studio startet nicht. Aktualisiere "
                            "Unsloth und versuche es noch einmal."
                            + (f" Unsloth Studio meldet: {grund}" if grund else ""))

    def _keine_videos(self) -> StudioFehler:
        """Warum Studio hier keine Videos erstellt. Eine Karte zu sehen reicht nicht: Startet das
        Bildprogramm nicht, rechnet sie auch nicht (21.0.2)."""
        if self._fehlt:
            return _fehlt_etwas(self._fehlt)
        if self.katalog().get("gpu"):
            return StudioFehler("Unsloth Studio rechnet nicht auf deiner Grafikkarte. Deshalb "
                                "gehen hier keine Videos. Oft hilft ein neuer Treiber für die "
                                "Karte.")
        return StudioFehler("Videos brauchen eine Grafikkarte von NVIDIA, AMD oder Intel oder "
                            "einen Mac mit Apple-Chip. Aquaticy findet hier keine.")

    def entladen(self, art: str) -> None:
        """Nimmt das Modell aus dem Grafikspeicher -- damit das Sprachmodell wieder Platz hat."""
        if self.laeuft():
            with contextlib.suppress(StudioFehler):
                self._ruf("POST", f"/api/inference/{WEGE[art]}/unload", json={}, timeout=60)

    # -- Auftraege -----------------------------------------------------------------------------

    @contextlib.contextmanager
    def _auftrag(self, fortschritt: Fortschritt, abbruch: Abbruch) -> Iterator[None]:
        """Ein Auftrag gleichzeitig -- fuer Bilder, Videos und das Laden zusammen."""
        ende = time.monotonic() + WARTE_SEKUNDEN
        while not self._arbeit.acquire(timeout=0.25):
            if abbruch():
                raise Abgebrochen("Abgebrochen.")
            # Laedt gerade das eben gewaehlte Modell, geht es voran: Dann zeigt auch der Chat, wie
            # weit es ist, und die Zeit laeuft erst danach (21.0.2 Stable).
            davor = self.vorbereitung.zustand()
            laedt = bool(davor.get("laeuft")) and davor.get("phase") == "laden"
            if laedt:
                ende = time.monotonic() + WARTE_SEKUNDEN
            if time.monotonic() > ende:
                raise Beschaeftigt("Unsloth Studio arbeitet noch an etwas anderem. Versuche es "
                                   "später noch einmal.")
            fortschritt({"phase": "laden", "geladen": davor["geladen"], "gesamt": davor["gesamt"]}
                        if laedt else {"phase": "warten", "geladen": 0, "gesamt": 0})
        try:
            yield
        finally:
            self._arbeit.release()
            self._uhr_stellen()

    def vorbereiten(self, art: str, modell: str, fortschritt: Fortschritt = _still,
                    abbruch: Abbruch = _nie) -> str:
        """Installiert ein Modell und prueft dabei, ob es auf diesem Rechner laeuft.

        Returns: warum die Grafikkarte nicht mitrechnet (etwa ein alter Treiber), sonst "".
        """
        if art in SPRACH_ARTEN:
            self.sprache.bereitstellen(modell, fortschritt, abbruch)
            return ""
        with self._auftrag(fortschritt, abbruch):
            if not self.da(modell):
                self.entladen(art)  # Liegt es nur noch im Speicher, holte Studio die Datei nicht.
            stand = self.laden(art, modell, fortschritt, abbruch)
        grund = meldung(stand.get("processor_notice"))
        return ("Die Grafikkarte rechnet nicht mit, deshalb dauert es länger. Unsloth Studio "
                f"meldet: {grund}") if grund else ""

    def bild(self, beschreibung: str, modell: str, format_: str = "quadrat",
             fortschritt: Fortschritt = _still, abbruch: Abbruch = _nie,
             vorlagen: Sequence[Vorlage] = ()) -> Werk:
        """Erstellt ein Bild. Mit *vorlagen* veraendert es das erste davon (21.1.4), die uebrigen
        sieht das Modell dazu. Dann ist *beschreibung* die Anweisung.

        Raises: StudioFehler, Abgebrochen, Beschaeftigt.
        """
        text = _beschreibung(beschreibung)
        hoechstens = unsloth_modelle.BEARBEITEN.get(modell, 1)
        if len(vorlagen) > hoechstens:
            raise StudioFehler(f"Dieses Modell nimmt höchstens {hoechstens} Bilder auf einmal.")
        with self._auftrag(fortschritt, abbruch):
            stand = self.laden("bearbeiten" if vorlagen else "bild", modell, fortschritt, abbruch)
            schnell = self.katalog().get("beschleunigt") and not stand.get("processor_notice")
            groessen = GROESSEN if schnell else GROESSEN_CPU
            breite, hoehe = groessen.get(format_, groessen["quadrat"])
            koerper: dict[str, Any] = {"prompt": text}
            if vorlagen:
                breite, hoehe = _form(*vorlagen[0][2:], SEITE if schnell else SEITE_CPU)
                quellen = [f"data:{mime};base64,{base64.b64encode(daten).decode()}"
                           for daten, mime, _, _ in vorlagen]
                koerper |= {"workflow": "edit", "init_image": quellen[0]}
                if quellen[1:]:
                    koerper["reference_images"] = quellen[1:]
            koerper |= {"width": breite, "height": hoehe}
            wert = self._erzeugen(koerper, fortschritt, abbruch)
            bilder = wert.get("images")
            erstes = bilder[0] if isinstance(bilder, list) and bilder else {}
            kennung = str(erstes.get("id") or "") if isinstance(erstes, dict) else ""
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", kennung):
                raise StudioFehler("Unsloth Studio hat kein Bild geliefert.")
            pfad = f"/api/inference/images/gallery/{kennung}"
            try:
                daten = self._holen(pfad + "/file", MAX_BILD)
            finally:
                with contextlib.suppress(StudioFehler):
                    self._ruf("DELETE", pfad)
            if not daten.startswith(b"\x89PNG\r\n\x1a\n"):
                raise StudioFehler("Unsloth Studio hat kein Bild geliefert.")
            return Werk("bild", daten, "image/png", anzeigename(modell), breite, hoehe)

    def _erzeugen(self, koerper: dict[str, Any], fortschritt: Fortschritt,
                  abbruch: Abbruch) -> dict[str, Any]:
        """Studio antwortet erst, wenn das Bild fertig ist. Daneben laeuft der Fortschritt."""
        ergebnis: dict[str, Any] = {}
        fertig = threading.Event()

        def rufen() -> None:
            try:
                ergebnis["wert"] = self._json_ruf("POST", "/api/inference/images/generate",
                                                  json=koerper, timeout=BILD_SEKUNDEN)
            except BaseException as exc:
                ergebnis["fehler"] = exc
            finally:
                fertig.set()

        threading.Thread(target=rufen, daemon=True, name="aquaticy-unsloth-bild").start()
        gestoppt = 0.0
        while not fertig.wait(0.5):
            if not gestoppt and abbruch():
                gestoppt = time.monotonic()
                self._stopp("images")
            elif gestoppt:
                if time.monotonic() - gestoppt > STOPP_SEKUNDEN:
                    self.stoppen()  # rechnet trotzdem weiter: dann das ganze Programm beenden
                    break
            else:
                with contextlib.suppress(StudioFehler):
                    stand = self._json_ruf("GET", "/api/inference/images/generate-progress",
                                           timeout=10)
                    if stand.get("active"):
                        fortschritt({"phase": "rechnen", "geladen": int(stand.get("step") or 0),
                                     "gesamt": int(stand.get("total_steps") or 0)})
        if gestoppt or abbruch():
            raise Abgebrochen("Abgebrochen.")
        if "fehler" in ergebnis:
            raise ergebnis["fehler"]
        return dict(ergebnis["wert"])

    def _stopp(self, weg: str) -> None:
        with contextlib.suppress(StudioFehler):
            self._ruf("POST", f"/api/inference/{weg}/generate/cancel", timeout=30)

    def video(self, beschreibung: str, modell: str, format_: str = "quer", sekunden: float = 0,
              fortschritt: Fortschritt = _still, abbruch: Abbruch = _nie, *,
              szenen: Sequence[str] = (), geraeusche: str = "", musik: str = "",
              ohne_musik: bool = True) -> Werk:
        """Erstellt ein Video, so lang wie gewuenscht (``unsloth_film.py``, 21.1.4).

        Args:
            szenen: Was nacheinander passiert. *beschreibung* gilt fuer alle.
            geraeusche: Was zu hoeren ist. *musik*: welche Musik, wenn jemand welche will.
            ohne_musik: Das Modell soll keine eigene Musik dazu erfinden.

        Raises: StudioFehler, Abgebrochen, Beschaeftigt.
        """
        from aquaticy.unsloth_film import Dreh

        text = _beschreibung(beschreibung)
        texte = [f"{text.rstrip(' .')}. {_beschreibung(s)}" for s in szenen] or [text]
        with self._auftrag(fortschritt, abbruch):
            stand = self.laden("video", modell, fortschritt, abbruch)
            return Dreh(self, modell, stand, fortschritt, abbruch).drehen(
                texte, format_, sekunden, " ".join(geraeusche.split()), " ".join(musik.split()),
                ohne_musik)

    def _video_auftrag(self, koerper: dict[str, Any], fortschritt: Fortschritt,
                       abbruch: Abbruch) -> tuple[bytes, dict[str, Any]]:
        """Laesst Studio ein Stueck Video rechnen. Returns: das Video und Studios Angaben dazu."""
        auftrag = self._json_ruf("POST", "/v1/videos", json=koerper, timeout=300)
        kennung = str(auftrag.get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", kennung):
            raise StudioFehler("Unsloth Studio hat das Video nicht angenommen.")
        try:
            auftrag = self._auf_video_warten(auftrag, kennung, fortschritt, abbruch)
            daten = self._holen(f"/v1/videos/{kennung}/content", MAX_VIDEO)
        except BaseException:
            self._stopp("video")
            raise
        finally:
            with contextlib.suppress(StudioFehler):
                self._ruf("DELETE", f"/v1/videos/{kennung}")
        if daten[4:8] != b"ftyp":
            raise StudioFehler("Unsloth Studio hat kein Video geliefert.")
        return daten, auftrag

    def _auf_video_warten(self, auftrag: dict[str, Any], kennung: str, fortschritt: Fortschritt,
                          abbruch: Abbruch) -> dict[str, Any]:
        ende = time.monotonic() + VIDEO_SEKUNDEN
        while auftrag.get("status") not in ("completed", "failed"):
            if abbruch():
                raise Abgebrochen("Abgebrochen.")
            if time.monotonic() > ende:
                raise StudioFehler("Das Video dauert zu lange. Aquaticy hat es abgebrochen.")
            fortschritt({"phase": "rechnen", "geladen": int(auftrag.get("progress") or 0),
                         "gesamt": 100})
            time.sleep(1.0)
            auftrag = self._nachfragen(f"/v1/videos/{kennung}")
        if auftrag.get("status") == "failed":
            fehler = auftrag.get("error")
            grund = meldung(fehler.get("message") if isinstance(fehler, dict) else fehler)
            raise StudioFehler("Das Video ist nicht gelungen."
                               + (f" Unsloth Studio meldet: {grund}" if grund else ""))
        return auftrag

    def _holen(self, pfad: str, grenze: int) -> bytes:
        """Laedt eine Datei aus Studio -- hoechstens *grenze* Bytes."""
        import httpx

        client = self._client
        if client is None:
            raise StudioFehler("Unsloth Studio läuft nicht mehr.")
        teile: list[bytes] = []
        gesamt = 0
        try:
            with client.stream("GET", pfad, timeout=300) as antwort:
                if antwort.status_code != 200:
                    raise StudioFehler("Unsloth Studio gibt das Ergebnis nicht heraus.")
                for stueck in antwort.iter_bytes():
                    gesamt += len(stueck)
                    if gesamt > grenze:
                        raise StudioFehler("Das Ergebnis ist zu groß für den Chat.")
                    teile.append(stueck)
        except (httpx.HTTPError, RuntimeError) as exc:
            if isinstance(exc, StudioFehler):
                raise
            raise self._keine_antwort(isinstance(exc, httpx.TimeoutException)) from exc
        return b"".join(teile)


def _naehe(variante: dict[str, Any]) -> tuple[int, int]:
    """Ohne Vorschlag von Studio: Q4_K_M zuerst, dann die uebrigen Q4 -- ein guter Mittelweg."""
    name = str(variante.get("quant") or variante.get("filename") or "").upper()
    rang = 0 if "Q4_K_M" in name else 1 if "Q4" in name else 2
    return rang, int(variante.get("size_bytes") or 0)


def _fehlt_etwas(bibliothek: str) -> StudioFehler:
    """Diesem Linux fehlt *bibliothek*. Der Befehl dazu steht dabei, wenn er bekannt ist."""
    befehl = next((b for programm, b in PAKETE.items() if shutil.which(programm)), "") \
        if bibliothek == setup.GOMP else ""
    return StudioFehler(
        f"Das Bildprogramm von Unsloth Studio startet nicht. Deinem Linux fehlt {bibliothek}. "
        f"Installiere es im Terminal mit: {befehl}" if befehl else
        f"Das Bildprogramm von Unsloth Studio startet nicht. Deinem Linux fehlt {bibliothek}. "
        "Installiere das Paket dazu und versuche es noch einmal.")


def _lade_fehler(grund: str) -> str:
    klein = grund.lower()
    if any(w in klein for w in ("connect", "resolve", "timed out", "proxyerror", "offline",
                                "network", "max retries")):
        return "Das Modell lässt sich gerade nicht laden. Prüfe die Internetverbindung."
    if "memory" in klein:
        return f"Der Speicher reicht für dieses Modell nicht. Unsloth Studio meldet: {grund}"
    return "Das Modell ließ sich nicht laden." + (f" Unsloth Studio meldet: {grund}"
                                                  if grund else "")


def _beschreibung(text: str) -> str:
    sauber = " ".join(str(text or "").split())
    if not sauber:
        raise StudioFehler("Beschreibe kurz, was zu sehen sein soll.")
    if len(sauber) > MAX_BESCHREIBUNG:
        raise StudioFehler(f"Die Beschreibung ist zu lang. Höchstens {MAX_BESCHREIBUNG} Zeichen "
                           "gehen.")
    return sauber


def _form(breite: int, hoehe: int, seite: int) -> tuple[int, int]:
    """Die Form des Bildes mit rund *seite* mal *seite* Pixeln. Vielfache von 32: Das nehmen alle
    Modelle zum Bearbeiten.
    """
    form = min(max(breite / max(1, hoehe), 1 / 3), 3.0)
    return (round(seite * math.sqrt(form) / 32) * 32, round(seite / math.sqrt(form) / 32) * 32)


class Vorbereitung:
    """Installiert Modelle im Hintergrund -- mit Stand fuer die Seite.

    Eines nach dem anderen (21.1.2). Bis 21.0.2 brach eine zweite Auswahl den Download der ersten
    ab: Wer zwei Modelle haben wollte, musste danebensitzen.
    """

    def __init__(self, studio_: Studio) -> None:
        self._studio = studio_
        self._lock = threading.Lock()
        self._stopp = threading.Event()
        self._stand: dict[str, Any] = {"laeuft": False}
        self._schlange: list[tuple[str, str, Callable[[], bool] | None]] = []
        self._gescheitert: dict[str, str] = {}

    def starten(self, art: str, modell: str, platz: Callable[[], bool] | None = None) -> None:
        """Laedt *modell*. Laeuft schon ein Laden, kommt es danach dran.

        *platz* raeumt den Grafikspeicher, bevor das Modell dorthin kommt, und sagt, ob dort etwas
        lag. Dann gibt Studio ihn danach auch wieder her (21.0.2 Stable): Beim Laden aus den
        Einstellungen stritten sich sonst Ollamas Modell und das Bildmodell um die Karte.
        """
        with self._lock:
            self._gescheitert.pop(modell, None)
            if not self._stand.get("laeuft"):
                self._beginnen(art, modell, platz)
            elif modell not in (self._stand.get("modell"), *(m for _, m, _ in self._schlange)):
                self._schlange.append((art, modell, platz))

    def _beginnen(self, art: str, modell: str, platz: Callable[[], bool] | None) -> None:
        stopp = self._stopp = threading.Event()
        self._stand = {"laeuft": True, "art": art, "modell": modell, "phase": "starten",
                       "geladen": 0, "gesamt": 0, "fertig": False, "fehler": "", "hinweis": ""}
        threading.Thread(target=self._arbeiten, args=(art, modell, platz, stopp), daemon=True,
                         name="aquaticy-unsloth-laden").start()

    def _arbeiten(self, art: str, modell: str, platz: Callable[[], bool] | None,
                  stopp: threading.Event) -> None:
        lag_etwas, vorige = False, ""

        def fortschritt(stand: dict[str, Any]) -> None:
            nonlocal lag_etwas, vorige
            # Zweimal: vor dem Bestellen und nach dem Download. Der dauert vielleicht eine Stunde.
            if platz is not None and stand["phase"] == "vorbereiten" != vorige:
                lag_etwas = platz() or lag_etwas
            vorige = str(stand["phase"])
            with self._lock:
                if self._stopp is stopp:  # sonst ist schon das naechste Modell dran
                    self._stand.update(stand)

        ergebnis: dict[str, Any] = {}
        try:
            hinweis = self._studio.vorbereiten(art, modell, fortschritt, stopp.is_set)
            self._studio.nach_dem_installieren(art, modell)
            # Nicht der Standard: Dann braucht es niemand im Grafikspeicher.
            if art in WEGE and (lag_etwas or self._studio.wahl(art) != modell):
                self._studio.entladen(art)
            self._studio.zurueckgeben()
            ergebnis = {"fertig": True, "hinweis": hinweis}
        except Abgebrochen:
            pass
        except StudioFehler as exc:
            ergebnis = {"fehler": str(exc)}
        except Exception:  # pragma: no cover - der Stand bleibt nie auf "laeuft" stehen
            ergebnis = {"fehler": "Das Modell ließ sich nicht laden."}
        with self._lock:
            if self._stopp is not stopp:
                return
            if ergebnis.get("fehler"):
                self._gescheitert[modell] = ergebnis["fehler"]
            self._stand.update(laeuft=False, phase="", **ergebnis)
            if self._schlange:
                self._beginnen(*self._schlange.pop(0))

    def abbrechen(self, modell: str = "") -> None:
        """Hoert auf zu laden und vergisst, was war (auch ein altes "ist bereit").

        Mit *modell* gilt das nur fuer dieses eine; die uebrigen laedt Aquaticy weiter.
        """
        with self._lock:
            self._gescheitert = {m: f for m, f in self._gescheitert.items()
                                 if modell and m != modell}
            if modell and modell != self._stand.get("modell"):
                self._schlange = [e for e in self._schlange if e[1] != modell]
                return
            self._stopp.set()
            rest, self._schlange = self._schlange if modell else [], []
            self._stand = {"laeuft": False}
            if rest:
                self._schlange = rest[1:]
                self._beginnen(*rest[0])

    def zustand(self) -> dict[str, Any]:
        with self._lock:
            wert = dict(self._stand)
            if self._schlange:
                wert["schlange"] = [m for _, m, _ in self._schlange]
            if self._gescheitert:
                wert["gescheitert"] = dict(self._gescheitert)
            return wert


# ---------------------------------------------------------------------------------------------
# Eines je Installation
# ---------------------------------------------------------------------------------------------

_studios: dict[str, Studio] = {}
_studios_lock = threading.Lock()


def studio(data_dir: Path | str) -> Studio:
    schluessel = str(setup.wurzel(data_dir))
    with _studios_lock:
        if schluessel not in _studios:
            _studios[schluessel] = Studio(data_dir)
        return _studios[schluessel]


def _alle_zurueck() -> None:
    """Vor jeder Antwort von Ollama (``local_model.BEFORE_USE``)."""
    with _studios_lock:
        enge = [s for s in _studios.values() if s.eng]
    for eines in enge:
        eines.zurueckgeben(RUHE_SEKUNDEN)


def stoppe_alle() -> None:
    """Beim Ende von Aquaticy: Studio beenden, bevor der Prozess geht."""
    with _studios_lock:
        alle = list(_studios.values())
    for eines in alle:
        if eines._prozess is not None:
            eines.stoppen()


atexit.register(stoppe_alle)

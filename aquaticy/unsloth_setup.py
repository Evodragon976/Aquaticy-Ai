"""Unsloth Studio einrichten -- das Programm, mit dem Aquaticy Bilder und Videos macht (21.0.0).

Der Auftrag des Nutzers: Aquaticy soll ``curl -fsSL https://unsloth.ai/install.sh | sh`` selbst
erledigen, beim ersten Installieren und beim Upgrade. Danach waehlt man nur noch ein Modell.
Was dabei gilt:

* **Eigener Ordner.** Alles liegt unter ``<Datenordner>/unsloth``. Wer Unsloth schon selbst
  benutzt (``~/.unsloth/studio``), behaelt seins unveraendert. Es gibt keinen Dienst, keine
  Verknuepfung und keinen Eintrag im PATH.
* **Nur das offizielle Skript.** Es kommt ueber HTTPS von unsloth.ai (hoechstens von dort zu
  GitHub umgeleitet), wird erst ganz geladen und geprueft und dann als Datei ausgefuehrt -- nie
  in eine Shell geleitet. Eine Unterschrift veroeffentlicht Unsloth nicht: Das Vertrauen ist
  dasselbe wie beim Befehl oben.
* **Saubere Umgebung.** Das Skript sieht nur, was es braucht (:data:`UMGEBUNG`) -- nie die
  Schluessel aus Aquaticys ``.env``.
* **Ohne Verwalterrechte.** Fehlen curl und wget, wuerde das Skript nach sudo fragen. Dann
  startet Aquaticy es gar nicht erst und sagt, was fehlt.
* **Ohne PyTorch.** Bilder und Videos rechnet Studio dann mit stable-diffusion.cpp. Das spart
  mehrere Gigabyte und laeuft mit NVIDIA, AMD, Intel und Apple.
* **Abschaltbar.** ``AQUATICY_UNSLOTH=0`` stellt alles ab. :func:`entfernen` loescht das Programm
  wieder; von selbst kommt es dann nicht zurueck.

Der Stand liegt in Dateien (``stand.json``, ``sperre``), nicht im Speicher: Die Einrichtung laeuft
in einem eigenen Prozess weiter, wenn man Aquaticy schliesst, und jede Oberflaeche sieht sie.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import platform
import re
import shutil
import signal
import subprocess  # nosec B404 -- feste Befehle, ohne Shell
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aquaticy.unsloth_texte import Meldung

ORDNER = "unsloth"
#: Diese Bibliothek braucht Studios Bildprogramm, bringt sie aber nicht mit. Auf vielen
#: Linux-Rechnern fehlt sie. llama.cpp liegt daneben und hat eine Kopie (21.0.2).
GOMP = "libgomp.so.1"
SCHALTER = "AQUATICY_UNSLOTH"
AUS = frozenset({"0", "aus", "off", "no", "nein", "false"})

#: Erst die offizielle Adresse, dann dasselbe Skript aus dem Repo von Unsloth.
SKRIPTE: dict[str, tuple[str, ...]] = {
    "sh": ("https://unsloth.ai/install.sh",
           "https://raw.githubusercontent.com/unslothai/unsloth/main/install.sh"),
    "ps1": ("https://unsloth.ai/install.ps1",
            "https://raw.githubusercontent.com/unslothai/unsloth/main/install.ps1"),
}
SKRIPT_HOSTS = frozenset({"unsloth.ai", "www.unsloth.ai", "raw.githubusercontent.com"})
MAX_SKRIPT = 8 * 1024 * 1024
#: Diese Schalter muss das Skript kennen. Sonst landete Unsloth woanders oder startete sich selbst.
BRAUCHT = ("UNSLOTH_STUDIO_HOME", "UNSLOTH_NO_TORCH", "UNSLOTH_SKIP_AUTOSTART")

#: So lange darf die Einrichtung hoechstens dauern (langsames Netz).
FRIST_SEKUNDEN = 3 * 3600
#: So viel muss auf der Platte frei sein: rund 2 GB Programm und dazu ein erstes Modell. Liegt das
#: Programm schon da (Aktualisieren, zweiter Versuch), reicht der Platz fuer die neuen Pakete.
PLATZ_GB = 8
PLATZ_NOCHMAL_GB = 3
#: Mit weniger Arbeitsspeicher laedt Aquaticy das Programm nicht von selbst. Ohne Grafikkarte
#: liegt das ganze Bildmodell darin, schon der Teil fuer die Sprache hat rund 8 GB. Die Werte
#: liegen knapp unter 8 und 16: So viel meldet ein Rechner, der "8 GB" oder "16 GB" hat.
RAM_GB = 7.0
RAM_OHNE_KARTE_GB = 15.0
#: Nach einem Fehler versucht es Aquaticy beim naechsten Start erst nach dieser Zeit wieder.
PAUSE_NACH_FEHLER = 12 * 3600
#: So lange steht nach einem gescheiterten Aktualisieren der Grund da. Unsloth laeuft ja weiter.
GRUND_SEKUNDEN = 24 * 3600
#: So lange braucht der eigene Prozess hoechstens, bis er die Sperre hat.
ANLAUF_SEKUNDEN = 30.0
STARTET = "Startet …"

#: Was das Skript und Studio aus der Umgebung sehen -- keine Schluessel, keine Tokens.
UMGEBUNG = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM",
    "TMPDIR", "TEMP", "TMP", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
    # Windows
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE", "USERNAME",
    "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
    "PROGRAMFILES(X86)", "PROGRAMW6432", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS",
    # Netz
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy",
    "all_proxy", "no_proxy", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS",
    # Grafikkarte
    "CUDA_VISIBLE_DEVICES", "NVIDIA_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES",
    "ROCR_VISIBLE_DEVICES", "HSA_OVERRIDE_GFX_VERSION", "LD_LIBRARY_PATH",
    "VK_ICD_FILENAMES", "VK_DRIVER_FILES",
    # Wo die Modelle liegen
    "HF_HOME", "HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE", "HF_ENDPOINT",
)

#: Was die Einrichtung gerade tut -- aus den Zeilen des Skripts, der Reihe nach.
SCHRITTE: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(muster, re.IGNORECASE), text) for muster, text in (
        (r"installing uv", "Lade das Werkzeug uv …"),
        (r"^venv\s+creating", "Richte Python ein …"),
        (r"installing unsloth", "Lade Unsloth …"),
        (r"running unsloth studio update", "Richte Unsloth Studio ein …"),
        (r"installing isolated node", "Lade Node …"),
        (r"^deps\s+\[", "Lade Zusatzpakete …"),
        (r"installing prebuilt llama", "Lade llama.cpp …"),
        (r"^(?:whisper|audio)\.cpp\b", "Richte das Sprachprogramm ein …"),
        (r"falling back to source build|building \(", "Baue llama.cpp. Das dauert etwas …"),
        (r"unsloth studio installed", "Fast fertig …"),
    ))
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
#: So melden Linux, macOS und Windows (auch ein deutsches) eine volle Festplatte.
_VOLL = re.compile(r"no space left on device|disk quota exceeded|not enough space on the disk|"
                   r"nicht genug speicherplatz auf dem datentr", re.IGNORECASE)

#: Studios Programm zum Sprechen und Zuhoeren (21.2.0). Bis 21.1.2 richtete Aquaticy es nicht mit
#: ein. Wo es fehlt, holt es Unsloths eigenes Skript nach -- es liegt schon bei Studio.
SPRACHPROGRAMM = "audio.cpp"
SPRACH_SKRIPT = "install_audio_cpp_prebuilt.py"
#: So erkennt Unsloths Installationsskript seine eigenen Ordner. Ohne die Marke braeche es ab.
EIGENTUM = ".unsloth-studio-owned"

_prozess_lock = threading.Lock()


class SetupFehler(Meldung):
    """Etwas ging schief -- der Text ist fuer Menschen gedacht."""


# ---------------------------------------------------------------------------------------------
# Wo was liegt
# ---------------------------------------------------------------------------------------------

def wurzel(data_dir: Path | str) -> Path:
    """``<Datenordner>/unsloth`` -- einmal je Installation, auch wenn es Konten gibt."""
    from aquaticy.privacy import key_root

    return key_root(data_dir)[0] / ORDNER


def studio_ordner(data_dir: Path | str) -> Path:
    return wurzel(data_dir) / "studio"


def python_programm(data_dir: Path | str) -> Path | None:
    """Das Python von Unsloth Studio.

    Aquaticy startet Studio darueber und nicht ueber ``unsloth.exe``: Die ist nicht signiert,
    und manche Windows-Rechner sperren sie.
    """
    umgebung = studio_ordner(data_dir) / "unsloth_studio"
    pfad = umgebung / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return pfad if pfad.is_file() else None


def _studio_skript(data_dir: Path | str, name: str) -> Path | None:
    """Ein Skript, das mit Studio kam."""
    umgebung = studio_ordner(data_dir) / "unsloth_studio"
    for muster in ("lib/python3*/site-packages/studio", "Lib/site-packages/studio"):
        for ordner in sorted(umgebung.glob(muster)):
            if (ordner / name).is_file():
                return ordner / name
    return None


def sprachprogramm_da(data_dir: Path | str) -> bool:
    """Ist Studios Programm zum Sprechen und Zuhoeren schon da?"""
    ordner = studio_ordner(data_dir) / SPRACHPROGRAMM
    name = "audiocpp_server" + (".exe" if os.name == "nt" else "")
    gemerkt = json_lesen(ordner / "UNSLOTH_AUDIO_CPP_PREBUILT_INFO.json").get("server_relpath")
    wege = [name, f"bin/{name}", f"build/bin/{name}", f"build/bin/Release/{name}"]
    if isinstance(gemerkt, str) and gemerkt and ".." not in Path(gemerkt).parts:
        wege.append(gemerkt)
    return any((ordner / weg).is_file() for weg in wege)


def _marke(data_dir: Path | str) -> Path:
    return wurzel(data_dir) / "fertig.json"


def json_lesen(pfad: Path) -> dict[str, Any]:
    try:
        wert = json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return wert if isinstance(wert, dict) else {}


def json_schreiben(pfad: Path, wert: dict[str, Any]) -> None:
    pfad.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    deskriptor, name = tempfile.mkstemp(prefix=".stand-", dir=pfad.parent)
    try:
        with os.fdopen(deskriptor, "w", encoding="utf-8") as datei:
            json.dump(wert, datei, ensure_ascii=False)
        os.replace(name, pfad)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(name)
        raise


def eingerichtet(data_dir: Path | str) -> bool:
    return python_programm(data_dir) is not None and bool(json_lesen(_marke(data_dir)))


def abgeschaltet() -> bool:
    """``AQUATICY_UNSLOTH=0`` stellt Einrichtung und Bilderstellung ganz ab."""
    return os.environ.get(SCHALTER, "").strip().lower() in AUS


def umgebung(data_dir: Path | str, **extra: str) -> dict[str, str]:
    """Die Umgebung fuer das Skript und fuer Studio: nur bekannte Namen, eigener Ordner."""
    werte = {name: os.environ[name] for name in UMGEBUNG if os.environ.get(name)}
    werte.update(UNSLOTH_STUDIO_HOME=str(studio_ordner(data_dir)), NO_COLOR="1",
                 PYTHONUTF8="1", UNSLOTH_DISABLE_STATISTICS="1", DO_NOT_TRACK="1",
                 HF_HUB_DISABLE_TELEMETRY="1")
    werte.update(extra)
    return werte


def linux_fehlt(bibliothek: str, umgebung_: dict[str, str]) -> bool:
    """Findet Linux *bibliothek* nicht, wenn ein Programm sie braucht?

    Das beantwortet Linux selbst, an einem Programm, das nichts tut. Studios Python taugt dafuer
    nicht: Stammt es aus conda, hat es eine eigene Kopie -- und das Bildprogramm stuende ohne da.
    """
    if not sys.platform.startswith("linux"):
        return False
    try:
        lauf = subprocess.run(  # nosec B603
            ["/bin/sh", "-c", ":"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, timeout=30, check=False,
            env={**umgebung_, "LD_PRELOAD": bibliothek, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return False
    return bibliothek.encode() in lauf.stderr


def bibliotheken(data_dir: Path | str) -> str:
    """Ein Ordner nur mit :data:`GOMP`, kopiert aus llama.cpp. Leer: Dort liegt keine.

    21.0.2: Ohne sie startet weder das Bildprogramm fuer die Grafikkarte noch das fuer den
    Prozessor -- die Karte wurde erkannt, und trotzdem liess sich kein Modell laden. Kopiert wird
    nur diese eine Datei: Neben ihr liegen bei llama.cpp Bibliotheken, die so heissen wie die des
    Bildprogramms, aber anders sind. Das Datum bleibt gleich: Studio sperrt ein Programm, das nicht
    startete, bis sich eine Bibliothek aendert.
    """
    ziel = wurzel(data_dir) / "bibliotheken" / GOMP
    zwischen = wurzel(data_dir) / f".gomp-{os.getpid()}"
    try:
        vorbild = min((studio_ordner(data_dir) / "llama.cpp").rglob(GOMP), default=None)
        if vorbild is None:
            return ""
        neu, alt = vorbild.stat(), ziel.stat() if ziel.exists() else None
        if alt is None or (alt.st_size, alt.st_mtime_ns) != (neu.st_size, neu.st_mtime_ns):
            ziel.parent.mkdir(mode=0o700, exist_ok=True)
            shutil.copy2(vorbild, zwischen)
            os.replace(zwischen, ziel)
    except OSError:
        with contextlib.suppress(OSError):
            zwischen.unlink(missing_ok=True)
        return ""
    return str(ziel.parent)


# ---------------------------------------------------------------------------------------------
# Geht es auf diesem Rechner?
# ---------------------------------------------------------------------------------------------

def frei_gb(ordner: Path) -> float | None:
    try:
        while not ordner.exists() and ordner.parent != ordner:
            ordner = ordner.parent
        return shutil.disk_usage(ordner).free / 1e9
    except OSError:
        return None


def hindernis(data_dir: Path | str, *, von_selbst: bool = False) -> str:
    """Leer, wenn die Einrichtung hier gehen kann; sonst ein Satz, was dagegen spricht.

    *von_selbst*: strenger -- Aquaticy laedt keine zwei Gigabyte auf einen Rechner, der danach
    kein Bild schafft. Wer den Befehl selbst gibt, darf es trotzdem versuchen.
    """
    from aquaticy.boxed import in_a_box

    if in_a_box():
        return ("Aquaticy läuft in einem Container. Bilder und Videos gehen nur, wenn du "
                "Aquaticy direkt auf dem Rechner installierst.")
    system, maschine = platform.system(), platform.machine().lower()
    if system not in ("Linux", "Darwin", "Windows") or "ANDROID_ROOT" in os.environ:
        return "Unsloth Studio gibt es für dieses System nicht."
    if maschine not in ("x86_64", "amd64", "arm64", "aarch64") or sys.maxsize < 2**32:
        return "Unsloth Studio braucht einen 64-Bit-Rechner."
    if system == "Windows":
        if _powershell() is None:
            return "PowerShell fehlt. Ohne sie lässt sich Unsloth Studio nicht einrichten."
    elif not (shutil.which("curl") or shutil.which("wget")):
        return "Es fehlt: curl. Installiere es und starte die Einrichtung noch einmal."
    frei = frei_gb(wurzel(data_dir))
    noetig = PLATZ_GB if python_programm(data_dir) is None else PLATZ_NOCHMAL_GB
    if frei is not None and frei < noetig:
        return (f"Zu wenig Platz auf der Festplatte: {frei:.0f} GB sind frei, "
                f"{noetig} GB sollten es sein.")
    if von_selbst:
        from aquaticy.local_model import gpu_vram_gb, total_memory_gb

        speicher = total_memory_gb()
        if speicher is not None and speicher < RAM_GB:
            return (f"Dieser Rechner hat {speicher:.0f} GB Arbeitsspeicher. Bilder brauchen "
                    "mindestens 8 GB.")
        if speicher is not None and speicher < RAM_OHNE_KARTE_GB and gpu_vram_gb() is None:
            return (f"Dieser Rechner hat {speicher:.0f} GB Arbeitsspeicher. Ohne Grafikkarte von "
                    "NVIDIA brauchen Bilder mindestens 16 GB.")
    return ""


def _powershell() -> str | None:
    fest = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"),
                "System32/WindowsPowerShell/v1.0/powershell.exe")
    return str(fest) if fest.is_file() else shutil.which("powershell")


# ---------------------------------------------------------------------------------------------
# Sperre und Stand
# ---------------------------------------------------------------------------------------------

def _sperren(datei: Any, an: bool) -> None:
    if sys.platform == "win32":  # pragma: no cover - nur unter Windows
        import msvcrt

        datei.seek(0)
        msvcrt.locking(datei.fileno(), msvcrt.LK_NBLCK if an else msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(datei.fileno(), (fcntl.LOCK_EX | fcntl.LOCK_NB) if an else fcntl.LOCK_UN)


@contextlib.contextmanager
def _sperre(data_dir: Path | str, versuche: int = 1) -> Iterator[bool]:
    """Haelt die Einrichtung fuer genau einen Prozess. ``False``: Ein anderer hat sie.

    Das Betriebssystem gibt die Sperre frei, sobald der Prozess endet -- auch nach einem Absturz.
    """
    ordner = wurzel(data_dir)
    ordner.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(ordner / "sperre", "a+b") as datei:
        frei = False
        for versuch in range(versuche):
            if versuch:
                time.sleep(0.2)
            try:
                _sperren(datei, True)
                frei = True
                break
            except OSError:
                continue
        try:
            yield frei
        finally:
            if frei:
                with contextlib.suppress(OSError):
                    _sperren(datei, False)


def laeuft(data_dir: Path | str) -> bool:
    """Richtet gerade irgendein Prozess Unsloth ein?"""
    if not (wurzel(data_dir) / "sperre").exists():
        return False
    try:
        with _sperre(data_dir) as frei:
            return not frei
    except OSError:
        return False


def _stand_datei(data_dir: Path | str) -> Path:
    return wurzel(data_dir) / "stand.json"


def _merke(data_dir: Path | str, **werte: Any) -> None:
    """Schreibt den Stand. Scheitert das (volle Platte), laeuft die Einrichtung trotzdem weiter."""
    from aquaticy import VERSION_LABEL

    with contextlib.suppress(OSError):
        json_schreiben(_stand_datei(data_dir),
                        {"fassung": VERSION_LABEL, "zeit": time.time(), **werte})


def _laeuft_an(gemerkt: dict[str, Any]) -> bool:
    """Der eigene Prozess ist gestartet, hat die Sperre aber noch nicht."""
    return gemerkt.get("schritt") == STARTET and \
        0 <= time.time() - float(gemerkt.get("seit") or 0) < ANLAUF_SEKUNDEN


def stand(data_dir: Path | str) -> dict[str, Any]:
    """Alles, was Oberflaeche und Kommandozeile ueber die Einrichtung zeigen."""
    gemerkt, fertig = json_lesen(_stand_datei(data_dir)), eingerichtet(data_dir)
    aktiv = laeuft(data_dir) or _laeuft_an(gemerkt)
    fehler = "" if aktiv else str(gemerkt.get("fehler") or "")
    if not aktiv and gemerkt.get("schritt") and not fehler:
        fehler = "Die Einrichtung wurde unterbrochen."
    if fertig and time.time() - float(gemerkt.get("zeit") or 0) > GRUND_SEKUNDEN:
        fehler = ""
    return {
        "an": not abgeschaltet(),
        "eingerichtet": fertig,
        "version": str(json_lesen(_marke(data_dir)).get("version") or "") if fertig else "",
        "laeuft": aktiv,
        "schritt": str(gemerkt.get("schritt") or "") if aktiv else "",
        "seit": float(gemerkt.get("seit") or 0) if aktiv else 0.0,
        "fehler": fehler,
        "entfernt": bool(gemerkt.get("entfernt")) and not fertig and not aktiv,
        "hindernis": "" if fertig or aktiv else hindernis(data_dir),
    }


# ---------------------------------------------------------------------------------------------
# Das Skript
# ---------------------------------------------------------------------------------------------

def _erlaubt(url: str) -> bool:
    teile = urlsplit(url)
    return (teile.scheme == "https" and (teile.hostname or "") in SKRIPT_HOSTS
            and teile.port in (None, 443) and not teile.username and not teile.password)


def _laden(url: str, client: Any) -> bytes:
    for _ in range(5):
        if not _erlaubt(url):
            raise SetupFehler("Die Adresse des Installationsskripts führt zu einem fremden "
                              "Server. Aquaticy lädt es deshalb nicht.")
        with client.stream("GET", url) as antwort:
            if antwort.next_request is not None:
                url = str(antwort.next_request.url)
                continue
            if antwort.status_code != 200:
                raise SetupFehler(f"{urlsplit(url).hostname} antwortet mit Fehler "
                                  f"{antwort.status_code}.")
            daten = b""
            for stueck in antwort.iter_bytes():
                daten += stueck
                if len(daten) > MAX_SKRIPT:
                    raise SetupFehler("Das Installationsskript ist unerwartet groß.")
            return daten
    raise SetupFehler("Die Adresse des Installationsskripts leitet zu oft weiter.")


def pruefe_skript(daten: bytes, art: str) -> None:
    """Ist das wirklich der Installer von Unsloth Studio -- und kennt er unsere Schalter?"""
    try:
        text = daten.decode("utf-8")
    except UnicodeDecodeError:
        raise SetupFehler("unsloth.ai hat kein Installationsskript geschickt.") from None
    kopf = text[:400].lstrip("\ufeff")
    echt = kopf.startswith("#!") if art == "sh" else kopf.startswith("#")
    if not echt or "unsloth" not in kopf.lower() or any(name not in text for name in BRAUCHT):
        raise SetupFehler("unsloth.ai hat kein Installationsskript geschickt, das Aquaticy kennt.")


def skript_holen(art: str, client: Any = None) -> bytes:
    """Holt den offiziellen Installer. Raises: SetupFehler."""
    import httpx

    eigener = client is None
    client = client or httpx.Client(timeout=60, follow_redirects=False,
                                    headers={"User-Agent": "curl/8.0", "Accept": "*/*"})
    grund = SetupFehler("unsloth.ai ist nicht erreichbar.")
    try:
        for url in SKRIPTE[art]:
            try:
                daten = _laden(url, client)
                pruefe_skript(daten, art)
                return daten
            except httpx.HTTPError:
                continue
            except SetupFehler as exc:
                grund = exc
        raise grund
    finally:
        if eigener:
            client.close()


# ---------------------------------------------------------------------------------------------
# Einrichten
# ---------------------------------------------------------------------------------------------

def _stopp_datei(data_dir: Path | str) -> Path:
    return wurzel(data_dir) / "stopp"


def abbrechen(data_dir: Path | str) -> bool:
    """Bittet die laufende Einrichtung aufzuhoeren -- auch wenn ein anderer Prozess sie macht."""
    if not laeuft(data_dir):
        return False
    with contextlib.suppress(OSError):
        _stopp_datei(data_dir).touch()
    return True


def _toeten(prozess: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":  # pragma: no cover - nur unter Windows
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(prozess.pid)],  # nosec B603 B607
                       check=False, capture_output=True)
    else:
        for zeichen, warten in ((signal.SIGTERM, 10.0), (signal.SIGKILL, 5.0)):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(prozess.pid, zeichen)
            with contextlib.suppress(subprocess.TimeoutExpired):
                prozess.wait(timeout=warten)
                break
    with contextlib.suppress(subprocess.TimeoutExpired):
        prozess.wait(timeout=5)


def _mitlesen(prozess: subprocess.Popen[bytes], protokoll: Path,
              zeile: Callable[[str], None]) -> None:
    """Liest die Ausgabe des Skripts Stueck fuer Stueck und schreibt sie ins Protokoll."""
    rest = b""
    deskriptor = os.open(protokoll, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(deskriptor, "wb") as datei:
        while True:
            stueck = os.read(prozess.stdout.fileno(), 4096) if prozess.stdout else b""
            if not stueck:
                break
            with contextlib.suppress(OSError):
                datei.write(stueck)
                datei.flush()
            *fertige, rest = re.split(rb"[\r\n]+", rest + stueck)
            for roh in fertige:
                text = _ANSI.sub("", roh.decode("utf-8", "replace")).strip()
                if text:
                    zeile(text)
            rest = rest[-4096:]


def _ausfuehren(befehl: list[str], data_dir: Path | str, zeile: Callable[[str], None],
                umgebung_: dict[str, str], abbruch: Callable[[], bool] = lambda: False) -> int:
    """Fuehrt das Skript aus. Raises: SetupFehler bei Abbruch oder Zeitueberschreitung."""
    extra: dict[str, Any] = {}
    if os.name == "nt":  # pragma: no cover - nur unter Windows
        extra["creationflags"] = 0x08000000 | 0x00000200
    else:
        extra["start_new_session"] = True
    ordner = wurzel(data_dir)
    prozess = subprocess.Popen(befehl, stdin=subprocess.DEVNULL,  # nosec B603
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               env=umgebung_, cwd=ordner, **extra)
    leser = threading.Thread(target=_mitlesen, args=(prozess, ordner / "protokoll.log", zeile),
                             daemon=True, name="aquaticy-unsloth-setup")
    leser.start()
    ende = time.monotonic() + FRIST_SEKUNDEN
    try:
        while prozess.poll() is None:
            if abbruch() or _stopp_datei(data_dir).exists():
                raise SetupFehler("Abgebrochen.")
            if time.monotonic() > ende:
                raise SetupFehler("Die Einrichtung hat zu lange gedauert.")
            with contextlib.suppress(subprocess.TimeoutExpired):
                prozess.wait(timeout=0.5)
    except BaseException:
        _toeten(prozess)
        raise
    finally:
        leser.join(timeout=5)
    return int(prozess.returncode or 0)


def _rufen(data_dir: Path | str, *argumente: str, sekunden: float = 180) -> bytes | None:
    """Ruft das installierte Programm auf. ``None``: Es fehlt, scheitert oder haengt."""
    python = python_programm(data_dir)
    if python is None:
        return None
    try:
        ergebnis = subprocess.run(  # nosec B603
            [str(python), "-I", "-X", "utf8", "-m", "unsloth_cli", *argumente],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=sekunden, check=False,
            env=umgebung(data_dir), cwd=wurzel(data_dir))
    except (OSError, subprocess.SubprocessError):
        return None
    return ergebnis.stdout if ergebnis.returncode == 0 else None


def _version(data_dir: Path | str) -> str:
    treffer = re.search(rb"\d+(?:\.\d+){1,3}\S*", _rufen(data_dir, "--version") or b"")
    return treffer.group().decode("ascii", "replace") if treffer else ""


def _studio_beenden(data_dir: Path | str) -> None:
    """Beendet jedes Studio aus Aquaticys Ordner -- auch das eines anderen Aquaticy-Prozesses.

    Sonst tauschte die Einrichtung Dateien aus, mit denen gerade jemand rechnet.
    """
    if (studio_ordner(data_dir) / "studio.pid").exists():
        _rufen(data_dir, "studio", "stop", sekunden=60)


def _schreibfehler(exc: OSError) -> SetupFehler:
    """Was beim Schreiben schiefging -- in Worten, nie mit dem Namen aus dem Programm (21.0.1)."""
    if exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
        return SetupFehler("Die Festplatte ist voll. Schaffe Platz und starte die Einrichtung "
                           "noch einmal.")
    if isinstance(exc, PermissionError):
        return SetupFehler("Aquaticy darf in seinem Datenordner nicht schreiben. Vielleicht "
                           "gehört er einem anderen Benutzer.")
    return SetupFehler(f"Die Einrichtung ist gescheitert ({exc.strerror or exc}).")


def einrichten(data_dir: Path | str, melden: Callable[[str], None] | None = None,
               client: Any = None) -> str:
    """Richtet Unsloth Studio ein (oder aktualisiert es) und wartet, bis es fertig ist.

    Returns: die Fassung von Unsloth. Raises: SetupFehler.
    """
    grund = hindernis(data_dir)
    if grund:
        raise SetupFehler(grund)
    with _prozess_lock, _sperre(data_dir, versuche=10) as frei:
        if not frei:
            raise SetupFehler("Unsloth wird gerade schon eingerichtet.")
        _stopp_datei(data_dir).unlink(missing_ok=True)
        seit, letzter, voll = time.time(), "", False

        def schritt(text: str) -> None:
            nonlocal letzter
            if text != letzter:
                letzter = text
                _merke(data_dir, schritt=text, seit=seit)
                if melden is not None:
                    melden(text)

        letzte: list[str] = []
        _studio_beenden(data_dir)
        # Bis alles geprueft ist, gilt Unsloth als nicht eingerichtet. Faellt mittendrin der Strom
        # aus, startet so niemand ein halbes Programm.
        vorher = json_lesen(_marke(data_dir))
        _marke(data_dir).unlink(missing_ok=True)

        def zeile(text: str) -> None:
            nonlocal voll
            voll = voll or _VOLL.search(text) is not None
            letzte.append(text)
            del letzte[:-12]
            for muster, meldung in SCHRITTE:
                if muster.search(text):
                    schritt(meldung)
                    break

        try:
            version = _einrichten(data_dir, schritt, zeile, letzte, client)
            json_schreiben(_marke(data_dir), {"version": version, "zeit": time.time()})
        except (SetupFehler, OSError) as exc:
            abbruch = _stopp_datei(data_dir).exists()
            _stopp_datei(data_dir).unlink(missing_ok=True)
            if not isinstance(exc, SetupFehler):
                fehler = _schreibfehler(exc)
            elif voll and not abbruch:  # So stand es in der Ausgabe des Skripts.
                fehler = _schreibfehler(OSError(errno.ENOSPC, ""))
            else:
                fehler = exc
            if not vorher or not _laeuft_noch(data_dir, vorher):
                _merke(data_dir, fehler=str(fehler), abgebrochen=abbruch)
                raise fehler from exc
            if abbruch:  # so gewollt, und es laeuft alles wie vorher
                _merke(data_dir, fertig=True)
                raise fehler from exc
            fehler = SetupFehler(f"Das Aktualisieren ist gescheitert. Die vorige Fassung läuft "
                                 f"weiter. {fehler}")
            _merke(data_dir, fehler=str(fehler))
            raise fehler from exc
        _merke(data_dir, fertig=True)
        return version


def _laeuft_noch(data_dir: Path | str, vorher: dict[str, Any]) -> bool:
    """Das Aktualisieren ist gescheitert. Laeuft das Programm trotzdem noch, gilt es weiter."""
    from aquaticy import unsloth_studio

    version = _version(data_dir)
    if not version:
        return False
    try:
        unsloth_studio.studio(data_dir).erstes_mal()
        json_schreiben(_marke(data_dir), {**vorher, "version": version})
    except (unsloth_studio.StudioFehler, OSError):
        return False
    return True


def _einrichten(data_dir: Path | str, schritt: Callable[[str], None],
                zeile: Callable[[str], None], letzte: list[str], client: Any) -> str:
    windows = os.name == "nt"
    art = "ps1" if windows else "sh"
    schritt("Lade das Installationsprogramm von unsloth.ai …")
    daten = skript_holen(art, client)
    ziel = wurzel(data_dir) / f"install.{art}"
    ziel.unlink(missing_ok=True)
    deskriptor = os.open(ziel, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(deskriptor, "wb") as datei:
        datei.write(daten)
    befehl = ["sh", str(ziel)]
    if windows:  # pragma: no cover - nur unter Windows
        befehl = [_powershell() or "powershell", "-NoProfile", "-NonInteractive",
                  "-ExecutionPolicy", "Bypass", "-File", str(ziel)]
    werte = umgebung(data_dir, UNSLOTH_NO_TORCH="1", UNSLOTH_SKIP_AUTOSTART="1")
    try:
        code = _ausfuehren(befehl, data_dir, zeile, werte)
    finally:
        ziel.unlink(missing_ok=True)
    if code:
        grund = f" Letzte Meldung: {letzte[-1][:200]}" if letzte else ""
        raise SetupFehler(f"Das Installationsprogramm endete mit Fehler {code}.{grund}")
    schritt("Prüfe das Programm …")
    version = _version(data_dir)
    if not version:
        raise SetupFehler("Unsloth Studio ist installiert, startet aber nicht.")
    from aquaticy import unsloth_studio

    try:
        unsloth_studio.studio(data_dir).erstes_mal()
    except unsloth_studio.StudioFehler as exc:
        raise SetupFehler(f"Unsloth Studio ist installiert, läuft aber nicht. {exc}") from exc
    return version


def sprachprogramm(data_dir: Path | str, abbruch: Callable[[], bool] = lambda: False) -> None:
    """Holt Studios Programm zum Sprechen und Zuhoeren nach, wenn es fehlt (21.2.0).

    Studio muss dabei beendet sein: Es merkt sich beim Start, was es findet. Scheitert es, bleibt
    alles andere, wie es ist. Raises: SetupFehler.
    """
    if sprachprogramm_da(data_dir):
        return
    python, skript = python_programm(data_dir), _studio_skript(data_dir, SPRACH_SKRIPT)
    if python is None:
        raise SetupFehler("Unsloth Studio ist noch nicht eingerichtet.")
    if skript is None:
        raise SetupFehler("Diese Fassung von Unsloth Studio kann noch nicht sprechen. "
                          "Aktualisiere Unsloth.")
    ziel, letzte = studio_ordner(data_dir) / SPRACHPROGRAMM, [""]

    def zeile(text: str) -> None:
        letzte[0] = text

    with _prozess_lock, _sperre(data_dir, versuche=10) as frei:
        if not frei:
            raise SetupFehler("Unsloth wird gerade schon eingerichtet.")
        _stopp_datei(data_dir).unlink(missing_ok=True)
        _merke(data_dir, schritt="Richte das Sprachprogramm ein …", seit=time.time())
        try:
            # Ohne "-I": Das Skript laedt seine Helfer aus dem eigenen Ordner.
            code = _ausfuehren([str(python), "-X", "utf8", str(skript), "--install-dir",
                                str(ziel)], data_dir, zeile, umgebung(data_dir), abbruch)
            if ziel.is_dir():
                (ziel / EIGENTUM).touch()
        except OSError as exc:
            raise _schreibfehler(exc) from exc
        finally:
            _stopp_datei(data_dir).unlink(missing_ok=True)
            _merke(data_dir, fertig=True)
    if code or not sprachprogramm_da(data_dir):
        grund = f" Letzte Meldung: {letzte[0][:200]}" if letzte[0] else ""
        raise SetupFehler(f"Das Sprachprogramm ließ sich nicht einrichten.{grund}")


# ---------------------------------------------------------------------------------------------
# Von selbst: beim ersten Start einer neuen Fassung
# ---------------------------------------------------------------------------------------------

def faellig(data_dir: Path | str) -> bool:
    """Soll Aquaticy Unsloth jetzt von selbst einrichten?

    Nein, wenn es schon da ist, abgeschaltet wurde, gerade laeuft oder hier nicht geht. Nein auch
    nach "Abbrechen" und "Entfernen" -- und nach einem Fehler erst nach einer Pause wieder.
    """
    if abgeschaltet() or eingerichtet(data_dir) or laeuft(data_dir):
        return False
    gemerkt = json_lesen(_stand_datei(data_dir))
    if gemerkt.get("abgebrochen") or gemerkt.get("entfernt") or _laeuft_an(gemerkt):
        return False
    if gemerkt.get("fehler"):
        from aquaticy import VERSION_LABEL

        alter = time.time() - float(gemerkt.get("zeit") or 0)
        if gemerkt.get("fassung") == VERSION_LABEL and 0 <= alter < PAUSE_NACH_FEHLER:
            return False
    return not hindernis(data_dir, von_selbst=True)


def im_hintergrund(data_dir: Path | str) -> None:
    """Startet die Einrichtung als eigenen Prozess. Er laeuft weiter, wenn Aquaticy endet."""
    if laeuft(data_dir) or _laeuft_an(json_lesen(_stand_datei(data_dir))):
        return
    ordner = wurzel(data_dir)
    ordner.mkdir(parents=True, exist_ok=True, mode=0o700)
    flags: dict[str, Any] = {}
    if os.name == "nt":  # pragma: no cover - nur unter Windows
        flags["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000
    else:
        flags["start_new_session"] = True
    werte = dict(os.environ, AQUATICY_STARTUP_CHILD="1",
                 AQUATICY_DATA_DIR=str(ordner.parent))
    _merke(data_dir, schritt=STARTET, seit=time.time())
    subprocess.Popen([sys.executable, "-m", "aquaticy.cli", "install-unsloth"],  # nosec B603
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, env=werte, **flags)


def beim_start(data_dir: Path | str) -> bool:
    """Richtet Unsloth im Hintergrund ein, wenn es faellig ist. Returns: Wurde es gestartet?"""
    try:
        if not faellig(data_dir):
            return False
        im_hintergrund(data_dir)
    except OSError:
        return False
    return True


def entfernen(data_dir: Path | str) -> None:
    """Loescht Unsloth Studio aus Aquaticys Ordner. Die geladenen Modelle bleiben liegen.

    Raises: SetupFehler, solange die Einrichtung noch laeuft.
    """
    with _prozess_lock, _sperre(data_dir, versuche=5) as frei:
        if not frei:
            raise SetupFehler("Unsloth wird gerade eingerichtet. Brich das zuerst ab.")
        from aquaticy import unsloth_studio

        unsloth_studio.studio(data_dir).stoppen()
        _studio_beenden(data_dir)
        ordner = wurzel(data_dir)
        _marke(data_dir).unlink(missing_ok=True)
        for name in ("zugang.json", "modelle.json", "wahl.json", "dateien.json", "teile.json",
                     "protokoll.log", "studio.log"):
            (ordner / name).unlink(missing_ok=True)
        shutil.rmtree(ordner / "bibliotheken", ignore_errors=True)
        ziel = studio_ordner(data_dir)
        if ziel.is_symlink():
            ziel.unlink()
        else:
            shutil.rmtree(ziel, ignore_errors=True)
        _merke(data_dir, entfernt=True)
        if ziel.exists():
            raise SetupFehler("Ein Teil von Unsloth ließ sich nicht löschen. Beende Aquaticy, "
                              "starte es neu und versuch es noch einmal.")

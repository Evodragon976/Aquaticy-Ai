"""Ein nachgebautes Unsloth Studio -- nur fuer Tests (21.0.0).

Es ist ein echter, kleiner HTTP-Server mit den Wegen, die Aquaticy benutzt. Die Antworten sind so
geformt, wie Unsloth Studio 2026.12.18 sie wirklich gab (selbst nachgesehen, kein fremder Code).
Damit laufen die Tests ohne Netz, ohne Grafikkarte und ohne zwei Gigabyte Programm.

* :func:`einbauen` legt es an die Stelle, an der sonst Studios Python liegt. ``unsloth_studio.py``
  startet es wie das echte: mit dem Waechter, Port 0 und ``TAURI_PORT=`` auf der Ausgabe.
* Was es tun soll, steht in ``nachbau.json`` in Studios Ordner (:func:`verhalten`). Was Aquaticy
  aufrief, steht danach in ``nachbau.log`` (:func:`rufe`).
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import secrets
import shutil
import struct
import sys
import threading
import time
import wave
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

VERSION = "2026.12.18"
BILD = "unsloth/Z-Image-Turbo-GGUF"
ANDERES_BILD = "unsloth/FLUX.1-schnell-GGUF"
VIDEO = "unsloth/Wan2.2-TI2V-5B-GGUF"
KATALOG = [
    ("image", "z-image", BILD), ("image", "qwen-image-2.1", "unsloth/Qwen-Image-2.1-Turbo-GGUF"),
    ("image", "flux.1", ANDERES_BILD),
    ("image", "qwen-image-edit", "unsloth/Qwen-Image-Edit-2511-GGUF"),
    ("image", "flux.1-kontext", "unsloth/FLUX.1-Kontext-dev-GGUF"),
    ("image", "qwen-image-layered", "unsloth/Qwen-Image-Layered-GGUF"),
    ("video", "ltx-2.5", "unsloth/LTX-2.5-GGUF"), ("video", "wan2.2-ti2v-5b", VIDEO),
    ("video", "minimax-h3", "unsloth/MiniMax-H3-GGUF"),
]
#: Was ein echtes Linux sagt, dem libgomp fehlt.
OHNE_GOMP = ("error while loading shared libraries: libgomp.so.1: cannot open shared object file: "
             "No such file or directory")
#: So antwortet das echte Studio (2026.12.18), wenn sein Bildprogramm nicht startet. Das erste sah
#: ein Nutzer (21.0.2). Warum es nicht startet, steht nur im Protokoll.
GESPERRT = (
    "This device has no GPU PyTorch can use, so GGUF image models run only on the native engine "
    "(sd.cpp). The native engine could not start: sd-cli is a build this device already recorded "
    "as unable to run. Delete Studio's stable-diffusion.cpp folder so it reinstalls on the next "
    "load, then load again.")
GESPERRT_VIDEO = (
    "The stable-diffusion.cpp engine that renders video could not be installed or started: %s. "
    "Check that this computer can reach github.com, then load the model again")
#: So heissen die Sprachmodelle bei Studio, und diese Datei gehoert dazu (selbst nachgesehen).
SPRACH_REPO = "audio-cpp/audio.cpp-gguf"
SPRACHDATEIEN = {
    ("Supertonic-3-GGUF", "Q8_0"): "supertonic-3-q8_0.gguf",
    ("Qwen3-TTS-12Hz-1.7B-CustomVoice-GGUF", "Q8_0"): "qwen3-tts-12hz-1.7b-customvoice-q8_0.gguf",
    ("PocketTTS-GGUF", "german/Q8_0"): "german/pocket-tts-german-q8_0.gguf",
    ("Kokoro-82M-GGUF", "kokoro-82m/Q8_0"): "kokoro-82m-q8_0.gguf",
    ("Parakeet-TDT-0.6B-v3-GGUF", "parakeet-tdt-0.6b-v3/Q8_0"): "parakeet-tdt-0.6b-v3-q8_0.gguf",
    ("Qwen3-ASR-0.6B-GGUF", "Q8_0"): "qwen3-asr-0.6b-q8_0.gguf",
    ("Qwen3-ASR-1.7B-GGUF", "Q8_0"): "qwen3-asr-1.7b-q8_0.gguf",
}
SPRACH_SKRIPT = "install_audio_cpp_prebuilt.py"
VORGABEN = {"resolution_presets": [[1280, 704], [704, 1280], [832, 480]],
            "duration_presets": [2.0, 3.0, 5.0], "fps": 24}
LTX = "unsloth/LTX-2.5-GGUF"
H3 = "unsloth/MiniMax-H3-GGUF"
WAN_T2V = "samuelchristlie/Wan2.1-T2V-1.3B-GGUF"
#: Was Studio zu einem Videomodell sagt, wenn es geladen ist (21.1.4, selbst nachgesehen).
FILME = {
    LTX: {"has_audio": True, "supports_first_frame": True, "defaults": {
        "resolution_presets": [[1280, 704], [704, 1280], [960, 512], [768, 512]],
        "duration_presets": [1.0, 2.0, 3.0, 5.0], "fps": 24, "max_num_frames": 1024,
        "custom_size_min_pixels": 1}},
    H3: {"has_audio": True, "supports_first_frame": True, "defaults": {
        "resolution_presets": [[1280, 704], [704, 1280]], "duration_presets": [5.0, 10.0, 14.4],
        "fps": 24, "min_num_frames": 124, "max_num_frames": 345}},
    WAN_T2V: {"has_audio": False, "supports_first_frame": False, "defaults": {
        "resolution_presets": [[832, 480], [480, 832]], "fps": 16, "max_num_frames": 1024}},
}
SCHNITT = "unsloth_schnitt.py"


# ---------------------------------------------------------------------------------------------
# Fuer die Tests
# ---------------------------------------------------------------------------------------------

def studio_ordner(data_dir: Path | str) -> Path:
    return Path(data_dir) / "unsloth" / "studio"


def einbauen(data_dir: Path | str, **verhalten_: Any) -> Path:
    """Legt den Nachbau in den Datenordner, als haette Aquaticy Unsloth eingerichtet."""
    ordner = studio_ordner(data_dir)
    programm = ordner / "unsloth_studio" / "bin" / "python"
    programm.parent.mkdir(parents=True, exist_ok=True)
    programm.write_text(starter(), encoding="utf-8")
    programm.chmod(0o755)
    skripte = ordner / "unsloth_studio" / "lib" / "python3.13" / "site-packages" / "studio"
    skripte.mkdir(parents=True, exist_ok=True)
    (skripte / SPRACH_SKRIPT).write_text("# Unsloths Skript; im Nachbau macht main() die Arbeit\n")
    if verhalten_.pop("sprachprogramm", True):
        sprachprogramm(ordner / "audio.cpp")
    (ordner.parent / "fertig.json").write_text(json.dumps({"version": VERSION, "zeit": 1}))
    verhalten(data_dir, **verhalten_)
    return ordner


def mediendatei(kennung: str, fassung: str = "Q4_K_M") -> str:
    """So heisst die Datei eines Modells fuer Bilder oder Videos im Nachbau."""
    name = kennung.split("/")[1].removesuffix("-GGUF").removesuffix("-gguf")
    return f"{name}-{fassung}.gguf"


def auf_die_platte(kennung: str, datei: str) -> None:
    """Legt ein Modell dorthin, wo Hugging Face es ablegt -- wenn der Test einen Ordner hat."""
    if os.environ.get("HF_HOME"):
        ziel = (modell_ordner() / f"models--{kennung.replace('/', '--')}" / "snapshots" / "abc123"
                / datei)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        ziel.write_bytes(b"GGUF")


def installieren(data_dir: Path | str, *kennungen: str) -> None:
    """Als haette Aquaticy diese Modelle fuer Bilder und Videos schon installiert (21.1.4)."""
    ordner = studio_ordner(data_dir).parent
    for name, werte in (("dateien.json", {k: mediendatei(k) for k in kennungen}),
                        ("verborgen.json", {"modelle": sorted(kennungen)})):
        datei = ordner / name
        alt = json.loads(datei.read_text()) if datei.exists() else {}
        if "modelle" in alt:
            werte["modelle"] = sorted({*alt["modelle"], *kennungen})
        datei.write_text(json.dumps({**alt, **werte}))
    for kennung in kennungen:
        auf_die_platte(kennung, mediendatei(kennung))


def sprachprogramm(ziel: Path) -> None:
    ziel.mkdir(parents=True, exist_ok=True)
    (ziel / "audiocpp_server").write_text("#!/bin/sh\n")


def modell_ordner() -> Path:
    """Wo Hugging Face die Modelle ablegt. Tests setzen HF_HOME auf ihren eigenen Ordner."""
    return Path(os.environ["HF_HOME"]) / "hub"


def sprachdatei(ordner: str, variante: str) -> Path:
    return (modell_ordner() / f"models--{SPRACH_REPO.replace('/', '--')}" / "snapshots" / "abc123"
            / ordner / SPRACHDATEIEN[(ordner, variante)])


def wav(text: str = "", stimme: str = "", sekunden: float = 0.4, laut: int = 9000,
        rate: int = 16000) -> bytes:
    """Ein echter Ton. Was gesprochen wurde, steht dahinter -- so kann der Nachbau es "hoeren"."""
    puffer = io.BytesIO()
    with wave.open(puffer, "wb") as ton:
        ton.setnchannels(1)
        ton.setsampwidth(2)
        ton.setframerate(rate)
        ton.writeframes(struct.pack("<hh", laut, -laut) * int(rate * sekunden / 2))
    daten = puffer.getvalue()
    if text:
        merker = json.dumps({"text": text, "stimme": stimme}).encode()
        merker += b"\0" * (len(merker) % 2)
        daten += b"note" + struct.pack("<I", len(merker)) + merker
        daten = daten[:4] + struct.pack("<I", len(daten) - 8) + daten[8:]
    return daten


def gesprochen(ton: bytes) -> dict[str, str]:
    """Was :func:`wav` hinter den Ton geschrieben hat."""
    stelle = ton.rfind(b"note")
    return dict(json.loads(ton[stelle + 8:].rstrip(b"\0"))) if stelle > 0 else {}


def starter() -> str:
    # Das Schnittprogramm laeuft ohne Studios Umgebung. Wo es liegt, sagt dann der eigene Pfad.
    return ('#!/bin/sh\n: "${UNSLOTH_STUDIO_HOME:=$(dirname "$0")/../..}"\n'
            "export UNSLOTH_STUDIO_HOME\n"
            f'exec "{sys.executable}" "{Path(__file__).resolve()}" "$@"\n')


def verhalten(data_dir: Path | str, **werte: Any) -> None:
    """Stellt den Nachbau ein -- gilt sofort, auch wenn er schon laeuft."""
    datei = studio_ordner(data_dir) / "nachbau.json"
    alt = json.loads(datei.read_text()) if datei.exists() else {}
    neu = datei.with_suffix(".neu")
    neu.write_text(json.dumps({**alt, **werte}))
    os.replace(neu, datei)


def rufe(data_dir: Path | str, pfad: str = "") -> list[dict[str, Any]]:
    """Was Aquaticy aufrief: ``{"methode", "pfad", "koerper"}``, auf Wunsch nur zu einem Weg."""
    datei = studio_ordner(data_dir) / "nachbau.log"
    if not datei.exists():
        return []
    alle = [json.loads(z) for z in datei.read_text(encoding="utf-8").splitlines()]
    return [r for r in alle if pfad in r["pfad"]]


def png(breite: int, hoehe: int, text: str = "") -> bytes:
    """Ein echtes PNG mit Farbverlauf -- und der Beschreibung im Text, wie Studio es macht."""
    def stueck(art: bytes, daten: bytes) -> bytes:
        return struct.pack(">I", len(daten)) + art + daten + struct.pack(
            ">I", zlib.crc32(art + daten))

    zeilen = b"".join(b"\0" + bytes((40, y * 255 // hoehe, 180)) * breite for y in range(hoehe))
    return (b"\x89PNG\r\n\x1a\n" + stueck(b"IHDR", struct.pack(">IIBBBBB", breite, hoehe, 8, 2,
                                                             0, 0, 0))
            + (stueck(b"tEXt", b"parameters\0" + text.encode("latin-1", "replace"))
               if text else b"")
            + stueck(b"IDAT", zlib.compress(zeilen)) + stueck(b"IEND", b""))


def mp4(text: str = "") -> bytes:
    """Aufgebaut wie ein MP4-Video -- und mit der Beschreibung darin, wie Studio es macht."""
    def kasten(art: bytes, *teile: bytes) -> bytes:
        inhalt = b"".join(teile)
        return struct.pack(">I", len(inhalt) + 8) + art + inhalt

    angaben = json.dumps({"unsloth": {"prompt": text, "seed": 7}}).encode()
    marken = kasten(b"udta", kasten(b"meta", bytes(4), kasten(b"ilst", kasten(
        b"\xa9cmt", kasten(b"data", struct.pack(">II", 1, 0), angaben)))))
    return (kasten(b"ftyp", b"mp42", bytes(4), b"mp42isom")
            + kasten(b"moov", kasten(b"mvhd", bytes(100)), kasten(b"trak", bytes(0)),
                     marken if text else b"")
            + kasten(b"mdat", bytes(range(256)) * 16))


# ---------------------------------------------------------------------------------------------
# Das Programm
# ---------------------------------------------------------------------------------------------

STIMME_PASST_NICHT = {"code": "out_of_memory", "message": (
    "The voice model ran out of memory. Free GPU memory, choose a smaller variant, or set the "
    "audio device to CPU.")}


class Kern:
    """Der Zustand des Nachbaus."""

    def __init__(self, ordner: Path) -> None:
        self.ordner = ordner
        self.lock = threading.RLock()
        self.geladen: dict[str, dict[str, Any]] = {}
        self.laedt: dict[str, dict[str, Any]] = {}
        self.bilder: dict[str, bytes] = {}
        self.videos: dict[str, dict[str, Any]] = {}
        self.schritt, self.schritte, self.rechnet = 0, 0, False
        self.stopp = threading.Event()
        self.absage, self.gefragt = "", 0
        self.sperre = ordner / "gesperrt"
        self.stimme: dict[str, str] = {}
        self.gehoer = ""
        self.downloads: dict[tuple[str, str], dict[str, Any]] = {}
        self.gedreht = 0

    def karte_voll(self, wofuer: str) -> bool:
        """``voll``: Solange es diese Datei gibt, liegt Ollamas Modell auf der Karte (21.2.4).

        ``eng_fuer``: dafuer reicht der Platz dann nicht. ``stimme_stoert``: Solange die Stimme im
        Speicher liegt, passt kein Bild und kein Video hinein.
        """
        voll = bool(self.will("voll")) and Path(self.will("voll")).exists()
        return (voll and wofuer in self.will("eng_fuer", ["stimme", "bild", "video"])) or (
            bool(self.will("stimme_stoert")) and wofuer in ("bild", "video") and bool(self.stimme))

    def will(self, name: str, sonst: Any = None) -> Any:
        try:
            return json.loads((self.ordner / "nachbau.json").read_text()).get(name, sonst)
        except (OSError, ValueError):
            return sonst

    def notieren(self, **eintrag: Any) -> None:
        with self.lock, (self.ordner / "nachbau.log").open("a", encoding="utf-8") as datei:
            datei.write(json.dumps(eintrag) + "\n")

    def setzt_aus(self) -> bool:
        """Mit ``aussetzer: 3`` bleiben die ersten drei Fragen nach dem Stand ohne Antwort."""
        self.gefragt += 1
        return self.gefragt <= int(self.will("aussetzer", 0))

    def grund(self) -> str:
        """Warum das Bildprogramm hier nicht startet. Leer: Es startet.

        Mit ``gomp_fehlt`` hat Linux die Bibliothek nicht. Dann hilft nur LD_LIBRARY_PATH.
        """
        ordner = [o for o in os.environ.get("LD_LIBRARY_PATH", "").split(os.pathsep) if o]
        fehlt = self.will("gomp_fehlt") and not any(
            Path(o, "libgomp.so.1").is_file() for o in ordner)
        return str(self.will("bildprogramm") or (OHNE_GOMP if fehlt else ""))

    def startfehler(self) -> str:
        """Schreibt den Grund ins Protokoll, so wie das echte Studio.

        Beim ersten Mal steht er ganz da. Danach ist das Programm gesperrt, auch nach einem
        Neustart, und vom Grund bleiben 400 Zeichen.
        """
        paket = "sd-master-982-0518b34-ufd67052-bin-Linux-Ubuntu-22.04-x86_64"
        grund = (f"{paket}.zip: sd-cli cannot start on this host: the dynamic loader refused it: "
                 f"{self.ordner / '.sd-cpp-verify-uewl34q8' / paket / 'sd-cli'}: {self.grund()}")
        if self.sperre.exists():
            grund = ("the cpu stable-diffusion.cpp build cannot start on this PC "
                     f"({grund[:400]}); it is downloaded again after an engine, driver, PyTorch or "
                     "library update")
        else:
            self.sperre.touch()
            grund += ". Kept the existing install."
        print(json.dumps({"level": "warning", "event": f"sd-cli auto-install failed: {grund}"}),
              flush=True)
        return grund

    # Anmeldung: Passwort und Schluessel liegen wie im echten Studio im Ordner auth.
    def anmeldung(self) -> dict[str, Any]:
        try:
            return dict(json.loads((self.ordner / "auth" / "auth.json").read_text()))
        except (OSError, ValueError):
            return {}

    def anmeldung_merken(self, **werte: Any) -> None:
        (self.ordner / "auth").mkdir(exist_ok=True)
        (self.ordner / "auth" / "auth.json").write_text(
            json.dumps({**self.anmeldung(), **werte}))


class Weg(BaseHTTPRequestHandler):
    kern: Kern
    protocol_version = "HTTP/1.1"

    def log_message(self, *_: Any) -> None:
        pass

    def antwort(self, status: int, wert: Any) -> None:
        self.roh(status, json.dumps(wert).encode(), "application/json")

    def roh(self, status: int, daten: bytes, art: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", art)
        self.send_header("Content-Length", str(len(daten)))
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(daten)

    def do_GET(self) -> None:
        self.alles()

    do_POST = do_DELETE = do_GET

    def alles(self) -> None:
        k, teile = self.kern, urlsplit(self.path)
        laenge = int(self.headers.get("Content-Length") or 0)
        roh = self.rfile.read(laenge) if laenge else b""
        ton = (self.headers.get("Content-Type") or "").startswith("audio/")
        koerper = {"bytes": len(roh)} if ton else json.loads(roh or b"{}")
        pfad, frage = teile.path, parse_qs(teile.query)
        k.notieren(methode=self.command, pfad=pfad, frage=frage,
                   koerper={**koerper, **({"password": "***"} if "password" in koerper else {})})
        marke = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        if pfad == "/api/auth/login":
            if koerper.get("password") != k.anmeldung().get("passwort"):
                return self.antwort(401, {"detail": "Incorrect password."})
            return self.antwort(200, {"access_token": "sitzung-" + k.anmeldung()["passwort"][:4]})
        if pfad == "/api/auth/api-keys":
            if not marke.startswith("sitzung-"):
                return self.antwort(401, {"detail": "Not authenticated"})
            schluessel = "sk-unsloth-" + secrets.token_hex(8)
            k.anmeldung_merken(schluessel=[*k.anmeldung().get("schluessel", []), schluessel])
            return self.antwort(200, {"key": schluessel, "api_key": {"name": koerper["name"]}})
        if marke not in k.anmeldung().get("schluessel", []):
            return self.antwort(401, {"detail": "Invalid Bearer token in Authorization header"})
        if pfad.startswith("/v1/videos"):
            return self.videos(pfad, koerper)
        if pfad == "/api/inference/media/catalog":
            return self.antwort(200, {"models": [
                {"id": i, "kind": art, "family": f, "display_name": i.split("/")[1],
                 "size_bytes": 0, "low_vram": True} for art, f, i in KATALOG]})
        if pfad == "/api/system/hardware":
            gpu = k.will("gpu", True)
            # Ist das Bildprogramm gesperrt, nennt Studio die Karte und rechnet doch nicht auf ihr.
            video = bool(gpu) and not (k.grund() and k.sperre.exists())
            return self.antwort(200, {
                "gpu": {"gpu_name": "NVIDIA GeForce RTX 4070" if gpu else None,
                        "vram_total_gb": 11.99 if gpu else None, "vram_free_gb": None},
                # Ohne PyTorch steht hier immer "cpu", auch mit Grafikkarte (so im echten Studio).
                "device_backend": "cpu", "video_supported": video,
                "video_unsupported_message": None if video else "Video generation requires a GPU."})
        if pfad == "/api/hub/gguf-variants":
            if k.will("ohne_netz"):
                return self.antwort(500, {"detail": "Failed to list GGUF variants: offline"})
            repo = frage["repo_id"][0]
            return self.antwort(200, {"default_variant": "Q4_K_M", "variants": [
                {"filename": mediendatei(repo, q), "quant": q, "size_bytes": 4_000_000_000,
                 "downloaded": False} for q in ("Q8_0", "Q4_K_M", "Q2_K")]})
        if pfad == "/api/settings/diffusion-accelerator-fallback":
            if k.will("ohne_sperre"):  # eine aeltere Fassung kennt den Weg nicht
                return self.antwort(404, {"detail": "Not Found"})
            k.sperre.unlink(missing_ok=True)
            return self.antwort(200, {"records": [], "enabled": True, "diverting": False})
        if pfad.startswith(("/api/hub/", "/api/models/")):
            return self.dateien(pfad, koerper, {k: v[0] for k, v in frage.items()})
        if pfad.startswith("/api/inference/audio/") or pfad.count("/") == 3:
            return self.sprache(pfad.removeprefix("/api/inference/"), koerper, roh,
                                {k: v[0] for k, v in frage.items()})
        art = {"images": "bild", "video": "video"}.get(pfad.split("/")[3])
        assert art, pfad
        rest = "/".join(pfad.split("/")[4:])
        return self.medien(art, rest, koerper)

    def medien(self, art: str, rest: str, koerper: dict[str, Any]) -> None:
        k = self.kern
        if rest == "download-plan":
            return self.antwort(200, {
                "entries": [], "plan_failed": False, "total_bytes": k.will("fehlt_bytes", 1000),
                "required_bytes": 7_000_000_000,
                "incompatible_reason": k.will("passt_nicht"),
                "incompatible_code": k.will("passt_nicht_code")})
        if rest == "load":  # Beim ersten Mal holt Studio dabei sein Bildprogramm.
            time.sleep(float(k.will("bestellzeit", 0.0)))
        if rest == "load" and k.grund():
            grund = k.startfehler()
            if art == "bild":
                return self.antwort(400, {"detail": GESPERRT})
            k.absage = GESPERRT_VIDEO % grund  # Bei Videos merkt Studio es erst beim Laden.
            return self.antwort(200, {"loaded": False})
        if rest == "load":
            with k.lock:
                k.laedt[art] = {"seit": time.monotonic(), **koerper}
                k.geladen.pop(art, None)
            return self.antwort(200, {"loaded": False})
        if rest == "load-progress":
            if k.setzt_aus():
                return self.antwort(500, {"detail": "busy"})
            return self.antwort(200, self.laden_stand(art))
        if rest == "status":
            stand = k.geladen.get(art)
            return self.antwort(200, {
                "loaded": bool(stand), "repo_id": (stand or {}).get("model_path"),
                "device": "cpu" if stand else None,  # auch mit Karte, siehe oben
                "processor_notice": k.will("karte_steht") if stand else None,
                "gguf_filename": (stand or {}).get("gguf_filename"),
                **({"defaults": None, "supports_first_frame": False, "has_audio": False,
                    **(({"defaults": VORGABEN, "supports_first_frame": True}
                        | FILME.get(stand["model_path"], {})) if stand else {})}
                   if art == "video" else {})})
        if rest == "unload":
            with k.lock:
                weg = koerper.get("expected_load_id")
                laedt = k.laedt.get(art)
                if weg is None or (laedt and laedt["load_token"] == weg):
                    k.laedt.pop(art, None)
                    k.geladen.pop(art, None)
            return self.antwort(200, {"unloaded": True})
        if rest == "generate/cancel":
            lief = k.rechnet
            if not k.will("stopp_wirkt_nicht"):
                k.stopp.set()
            return self.antwort(200, {"cancelled": lief})
        if rest == "generate-progress":
            return self.antwort(200, {"active": k.rechnet, "step": k.schritt,
                                      "total_steps": k.schritte})
        if rest == "generate":
            return self.malen(koerper)
        if rest.startswith("gallery/"):
            kennung = rest.split("/")[1]
            if kennung not in k.bilder:
                return self.antwort(404, {"detail": "Image not found."})
            if self.command == "DELETE":
                del k.bilder[kennung]
                return self.antwort(200, {"deleted": True})
            return self.roh(200, k.bilder[kennung], "image/png")
        return self.antwort(404, {"detail": "Not Found"})

    # -- Sprache (21.1.2) ----------------------------------------------------------------------

    def dateien(self, pfad: str, koerper: dict[str, Any], frage: dict[str, str]) -> None:
        """Herunterladen und Loeschen."""
        k = self.kern
        repo = str(koerper.get("repo_id") or frage.get("repo_id") or "")
        variante = str(koerper.get("gguf_variant") or koerper.get("variant")
                       or frage.get("gguf_variant") or frage.get("variant") or "")
        ordner = repo.removeprefix(SPRACH_REPO + "/")
        gibt_es = (ordner, variante) in SPRACHDATEIEN
        if pfad == "/api/hub/delete-impact":
            return self.antwort(200, {"repo_id": repo, "reclaimed_bytes": 1000,
                                      "retained_companions": [], "freeable_companions": [],
                                      "blocked_by": (k.will("gebraucht") or {}).get(repo, [])})
        if pfad == "/api/models/delete-cached":
            ziel = sprachdatei(ordner, variante) if gibt_es else \
                modell_ordner() / f"models--{repo.replace('/', '--')}"
            if not ziel.exists():
                return self.antwort(404, {"detail": "Model not found in cache"})
            shutil.rmtree(ziel) if ziel.is_dir() else ziel.unlink()
            return self.antwort(200, {"status": "deleted", "repo_id": repo})
        if not gibt_es or k.will("ohne_netz"):
            return self.antwort(404, {"detail": f"No downloadable GGUF variant in {repo}."})
        lauf = k.downloads.setdefault((repo, variante), {"state": "idle", "seit": 0.0})
        dauer = float(k.will("ladezeit", 0.0))
        if pfad == "/api/hub/download":
            lauf.update(state="running", seit=time.monotonic())
            return self.antwort(202, {"state": "running", "accepted": True})
        if pfad == "/api/hub/download/cancel":
            lauf["state"] = "cancelled"
            return self.antwort(202, {"state": "cancelling"})
        vorbei = time.monotonic() - lauf["seit"]
        if lauf["state"] == "running" and k.will("ladefehler"):
            lauf["state"] = "error"
        elif lauf["state"] == "running" and vorbei >= dauer:
            datei = sprachdatei(ordner, variante)
            datei.parent.mkdir(parents=True, exist_ok=True)
            datei.write_bytes(b"GGUF")
            lauf["state"] = "complete"
        if pfad == "/api/hub/download-status":
            return self.antwort(200, {"state": lauf["state"], "attempt": 1, "error":
                                      k.will("ladefehler") if lauf["state"] == "error" else None})
        assert pfad == "/api/models/gguf-download-progress", pfad
        gesamt = int(frage["expected_bytes"])
        return self.antwort(200, {"expected_bytes": gesamt, "completed_bytes": 0,
                                  "downloaded_bytes": int(gesamt * min(1, vorbei / (dauer or 1)))})

    def sprache(self, weg: str, koerper: dict[str, Any], roh: bytes,
                frage: dict[str, str]) -> None:
        k = self.kern
        if weg == "status":
            return self.antwort(200, {
                "active_model": k.stimme.get("model_path"), "is_audio": bool(k.stimme),
                "gguf_variant": k.stimme.get("gguf_variant"), "loaded": list(k.stimme)[:1]})
        if weg == "load":
            ordner = koerper["model_path"].removeprefix(SPRACH_REPO + "/")
            if not sprachdatei(ordner, koerper["gguf_variant"]).exists():
                return self.antwort(404, {"detail": "Model not found."})
            time.sleep(float(k.will("stimme_ladezeit", 0.0)))
            if k.karte_voll("stimme"):
                # Bei einem langen Laden hat Studio schon "200" geschickt (21.2.4).
                return self.antwort(*((200, {"_deferred_error": {
                    "status_code": 507, "detail": STIMME_PASST_NICHT}}) if k.will("spaet")
                    else (507, {"detail": STIMME_PASST_NICHT})))
            k.stimme = dict(koerper)
            return self.antwort(200, {"is_audio": True, "audio_type": "audiocpp_tts"})
        if weg == "unload":
            k.stimme = {}
            return self.antwort(200, {"status": "unloaded", "model": koerper["model_path"]})
        if weg == "audio/stt/status":
            return self.antwort(200, {"audiocpp": {"available": True,
                                                   "loaded_model": k.gehoer or None}})
        if weg == "audio/stt/load":
            k.gehoer = koerper["model"]
            return self.antwort(200, {"loaded_model": k.gehoer, "device": koerper["device"]})
        if weg == "audio/stt/unload":
            k.gehoer = ""
            return self.antwort(200, {"loaded_model": None, "released": True})
        if weg == "audio/transcribe/raw":
            assert roh[:4] == b"RIFF" and frage["engine"] == "audiocpp"
            k.gehoer = frage["model"]
            text = k.will("gehoert", gesprochen(roh).get("text", ""))
            return self.antwort(200, {"text": text, "language": None, "duration": 1.0})
        if weg == "audio/run":
            if not k.stimme:
                return self.antwort(400, {"detail": "No model loaded."})
            if k.karte_voll("sprechen"):
                return self.antwort(507, {"detail": STIMME_PASST_NICHT})
            if k.will("sprechfehler"):
                return self.antwort(500, {"detail": k.will("sprechfehler")})
            time.sleep(float(k.will("sprechzeit", 0.0)))
            daten = b"kein Ton" if k.will("kaputt") else wav(
                koerper["text"], (koerper.get("options") or {}).get("voice", ""))
            if k.will("ablage_voll"):  # dann schickt Studio den Ton gleich mit
                return self.antwort(200, {"clips": [], "audio": {
                    "data": base64.b64encode(daten).decode(), "sample_rate": 16000}})
            kennung = "part-" + secrets.token_hex(16)
            (k.ordner / "audio").mkdir(exist_ok=True)
            (k.ordner / "audio" / f"{kennung}.wav").write_bytes(daten)
            return self.antwort(200, {"clips": [{"id": kennung, "role": "output"}], "audio": None,
                                      "ignored_options": [], "warnings": []})
        if weg.startswith("audio/gallery/"):
            datei = k.ordner / "audio" / f"{weg.split('/')[2]}.wav"
            if not datei.exists():
                return self.antwort(404, {"detail": "Audio not found."})
            if self.command == "DELETE":
                datei.unlink()
                return self.antwort(200, {"deleted": True})
            return self.roh(200, datei.read_bytes(), "audio/wav")
        return self.antwort(404, {"detail": "Not Found"})

    def laden_stand(self, art: str) -> dict[str, Any]:
        k = self.kern
        dauer = float(k.will("ladezeit", 0.0))
        with k.lock:
            if art == "video" and k.absage:
                absage, k.absage = k.absage, ""
                return {"phase": "error", "error": absage}
            auftrag = k.laedt.get(art)
            if auftrag is None:
                return {"phase": "ready" if art in k.geladen else None}
            if k.will("ladefehler"):
                k.laedt.pop(art)
                return {"phase": "error", "error": k.will("ladefehler")}
            vorbei = time.monotonic() - auftrag["seit"]
            if vorbei >= dauer and k.karte_voll(art):
                k.laedt.pop(art)
                return {"phase": "error", "error": "CUDA out of memory: failed to allocate."}
            if vorbei >= dauer:
                k.geladen[art] = k.laedt.pop(art)
                auf_die_platte(k.geladen[art]["model_path"], k.geladen[art]["gguf_filename"])
                return {"phase": "ready"}
        namen = (("bytes_downloaded", "bytes_total") if art == "bild"
                 else ("downloaded_bytes", "expected_bytes"))
        return {"phase": "downloading", namen[0]: int(8e9 * vorbei / dauer), namen[1]: int(8e9)}

    def malen(self, koerper: dict[str, Any]) -> None:
        k = self.kern
        if "bild" not in k.geladen:
            return self.antwort(409, {"detail": "No diffusion model is loaded."})
        if k.will("malfehler"):
            return self.antwort(500, {"detail": k.will("malfehler")})
        kopf, _, vorlage = str(koerper.get("init_image") or "").partition(";base64,")
        if koerper.get("workflow") == "edit":  # 21.1.4
            if not kopf.startswith("data:image/") or not base64.b64decode(vorlage, validate=True):
                return self.antwort(400, {"detail": "The edit workflow requires a source image "
                                                    "(init_image)."})
        elif "-Edit-" in k.geladen["bild"]["model_path"]:
            return self.antwort(400, {"detail": "qwen-image-edit is an image-editing model: "
                                                "provide an input image."})
        if k.will("stirbt"):
            os._exit(1)
        k.stopp.clear()
        k.schritt, k.schritte, k.rechnet = 0, 8, True
        try:
            for schritt in range(1, 9):
                if k.stopp.wait(float(k.will("rechenzeit", 0.0)) / 8):
                    return self.antwort(409, {"detail": "Generation cancelled"})
                k.schritt = schritt
        finally:
            k.rechnet = False
        kennung = secrets.token_hex(8)
        breite, hoehe = koerper["width"], koerper["height"]
        k.bilder[kennung] = b"kein Bild" if k.will("kaputt") else png(breite, hoehe,
                                                                     koerper["prompt"])
        self.antwort(200, {"images": [{"id": kennung, "url": f"/x/{kennung}", "seed": 7,
                                       "width": breite, "height": hoehe}]})

    def filmfehler(self, auftrag: dict[str, Any]) -> str:
        """``malfehler``: immer. ``fehler_ab: 3``: das dritte Video und alle danach. ``karte: n``:
        Mehr als n Pixel mal Sekunden passen nicht in den Speicher."""
        k = self.kern
        breite, hoehe = (int(n) for n in auftrag["size"].split("x"))
        if k.will("karte") and breite * hoehe * float(auftrag["seconds"]) > k.will("karte"):
            return "Out of memory: the video does not fit in VRAM."
        if k.will("fehler_ab") and auftrag["nr"] >= k.will("fehler_ab"):
            return "The engine stopped."
        return str(k.will("malfehler") or "")

    def videos(self, pfad: str, koerper: dict[str, Any]) -> None:
        k = self.kern
        teile = pfad.split("/")
        if self.command == "POST":
            if "video" not in k.geladen:
                return self.antwort(503, {"error": {"message": "No video model loaded."}})
            kennung = "video_" + secrets.token_hex(8)
            k.stopp.clear()
            k.videos[kennung] = {"seit": time.monotonic(), "id": kennung, "status": "queued",
                                 "prompt": koerper["prompt"],
                                 "size": koerper.get("size") or "1280x704",
                                 "seconds": koerper.get("seconds") or "5", "progress": 0,
                                 "nr": k.gedreht + 1}
            k.gedreht += 1
            return self.antwort(200, k.videos[kennung])
        auftrag = k.videos.get(teile[3])
        if auftrag is None:
            return self.antwort(404, {"error": {"message": "No video found."}})
        if self.command == "DELETE":
            del k.videos[teile[3]]
            return self.antwort(200, {"id": teile[3], "deleted": True})
        if len(teile) > 4:
            return self.roh(200, b"kein Video" if k.will("kaputt") else
                            mp4(auftrag["prompt"]), "video/mp4")
        if k.setzt_aus():
            return self.antwort(500, {"detail": "busy"})
        dauer = float(k.will("rechenzeit", 0.0))
        vorbei = time.monotonic() - auftrag["seit"]
        fehler = self.filmfehler(auftrag)
        if fehler:
            auftrag.update(status="failed", error={"message": fehler})
        elif vorbei >= dauer:
            auftrag.update(status="completed", progress=100)
        else:
            auftrag.update(status="in_progress", progress=int(100 * vorbei / dauer))
        return self.antwort(200, auftrag)


def schneiden(kern: Kern) -> int:
    """Statt ``unsloth_schnitt.py``: Es braucht PyAV, und das gibt es nur im echten Studio.

    Ein "Film" ist hier ein Video, in dessen Beschreibung die der Teile stehen.
    """
    ein = sys.stdin.buffer
    auftrag = json.loads(ein.readline())
    teile = [ein.read(n) for n in auftrag["teile"]]
    kern.notieren(methode="SCHNITT", pfad=auftrag["was"], koerper={
        "weiter": auftrag["weiter"], "teile": [beschreibung(t) for t in teile]
        if auftrag["was"] != "mp3" else [gesprochen(t) for t in teile]})
    if auftrag["was"] in (kern.will("schnittfehler") or ()):
        print("ModuleNotFoundError: No module named 'av'", file=sys.stderr)
        return 1
    fertig = {"bild": lambda: png(8, 8, "Ende von: " + beschreibung(teile[0])),
              "film": lambda: mp4(json.dumps([beschreibung(t) for t in teile])),
              "mp3": lambda: b"\xff\xfb\x90\x00" + teile[0]}[auftrag["was"]]()
    sys.stdout.buffer.write(fertig)
    return 0


def beschreibung(video: bytes) -> str:
    """Was :func:`mp4` in das Video geschrieben hat."""
    stelle = video.find(b'{"unsloth"')
    if stelle < 0:
        return ""
    wert, _ = json.JSONDecoder().raw_decode(video[stelle:].decode("utf-8", "replace"))
    return str(wert["unsloth"]["prompt"])


def main(argumente: list[str]) -> int:
    while argumente and argumente[0] in ("-I", "-X", "utf8", "-m", "unsloth_cli"):
        argumente = argumente[1:]
    if argumente == ["--version"]:
        print(f"unsloth {VERSION}")
        return 0
    ordner = Path(os.environ["UNSLOTH_STUDIO_HOME"])
    kern = Kern(ordner)
    if any(a.endswith(SPRACH_SKRIPT) for a in argumente):
        kern.notieren(methode="SKRIPT", pfad=SPRACH_SKRIPT, koerper={})
        time.sleep(float(kern.will("skriptzeit", 0.0)))
        if kern.will("skriptfehler"):
            print(kern.will("skriptfehler"))
            return 1
        sprachprogramm(Path(argumente[argumente.index("--install-dir") + 1]))
        print("audio.cpp: installed")
        return 0
    if argumente and argumente[0].endswith(SCHNITT):
        return schneiden(kern)
    kern.notieren(methode="START", pfad=" ".join(argumente), koerper={},
                  umgebung=sorted(os.environ), suchpfad=os.environ.get("LD_LIBRARY_PATH"))
    if argumente[:2] == ["studio", "stop"]:
        return 0
    if argumente[:1] != ["studio"] or kern.will("startet_nicht"):
        print("kaputt")
        return 1
    passwort = os.environ.get("UNSLOTH_STUDIO_PASSWORD")
    if passwort:
        if kern.anmeldung():
            print("A password is already set.")
            return 1
        kern.anmeldung_merken(passwort=passwort, schluessel=[])
    time.sleep(float(kern.will("startzeit", 0.0)))
    Weg.kern = kern
    server = ThreadingHTTPServer(("127.0.0.1", 0), Weg)
    server.daemon_threads = True
    print("INFO: Unsloth Studio (Nachbau)")
    print(f"TAURI_PORT={server.server_address[1]}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

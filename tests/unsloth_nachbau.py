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

import contextlib
import json
import os
import secrets
import struct
import sys
import threading
import time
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
VORGABEN = {"resolution_presets": [[1280, 704], [704, 1280], [832, 480]],
            "duration_presets": [2.0, 3.0, 5.0], "fps": 24}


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
    (ordner.parent / "fertig.json").write_text(json.dumps({"version": VERSION, "zeit": 1}))
    verhalten(data_dir, **verhalten_)
    return ordner


def starter() -> str:
    return f'#!/bin/sh\nexec "{sys.executable}" "{Path(__file__).resolve()}" "$@"\n'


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
        koerper = json.loads(self.rfile.read(laenge) or b"{}") if laenge else {}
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
            name = frage["repo_id"][0].split("/")[1].removesuffix("-GGUF")
            return self.antwort(200, {"default_variant": "Q4_K_M", "variants": [
                {"filename": f"{name}-{q}.gguf", "quant": q, "size_bytes": 4_000_000_000,
                 "downloaded": False} for q in ("Q8_0", "Q4_K_M", "Q2_K")]})
        if pfad == "/api/settings/diffusion-accelerator-fallback":
            if k.will("ohne_sperre"):  # eine aeltere Fassung kennt den Weg nicht
                return self.antwort(404, {"detail": "Not Found"})
            k.sperre.unlink(missing_ok=True)
            return self.antwort(200, {"records": [], "enabled": True, "diverting": False})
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
                **({"defaults": VORGABEN if stand else None} if art == "video" else {})})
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
            if vorbei >= dauer:
                k.geladen[art] = k.laedt.pop(art)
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
                                 "seconds": koerper.get("seconds") or "5", "progress": 0}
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
        if k.will("malfehler"):
            auftrag.update(status="failed", error={"message": k.will("malfehler")})
        elif vorbei >= dauer:
            auftrag.update(status="completed", progress=100)
        else:
            auftrag.update(status="in_progress", progress=int(100 * vorbei / dauer))
        return self.antwort(200, auftrag)


def main(argumente: list[str]) -> int:
    while argumente and argumente[0] in ("-I", "-X", "utf8", "-m", "unsloth_cli"):
        argumente = argumente[1:]
    if argumente == ["--version"]:
        print(f"unsloth {VERSION}")
        return 0
    ordner = Path(os.environ["UNSLOTH_STUDIO_HOME"])
    kern = Kern(ordner)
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

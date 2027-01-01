"""Lokales Modell einrichten -- ohne API-Key, ohne Konto, ohne Cloud.

aquaticy benutzt dafuer [Ollama](https://ollama.com). Dieses Modul kuemmert
sich um alles, was dazu noetig ist: Ollama finden oder installieren, den
Server starten, ein Modell laden und -- das Entscheidende -- pruefen, ob
das Modell wirklich Tool-Calling beherrscht. Ohne das kann der Agent weder
suchen noch Seiten lesen.

Nichts hier laeuft ungefragt: Der Installationsbefehl wird angezeigt und
muss bestaetigt werden.
"""

from __future__ import annotations

import json
import math
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

DEFAULT_OLLAMA_URL = "http://localhost:11434"


MODEL_PREFIX = "ollama_chat"


@dataclass(frozen=True, slots=True)
class LocalModel:
    """Ein Modellvorschlag aus dem Ollama-Katalog."""

    name: str

    size_gb: float

    needs_gb: int
    note: str

    tools: bool = True

    vision: bool = False

    @property
    def model_id(self) -> str:
        """Die ID, wie sie in die `.env` gehoert."""
        return f"{MODEL_PREFIX}/{self.name}"

    @property
    def does_everything(self) -> bool:
        """Deckt dieses Modell Recherche UND Bilder ab?"""
        return self.tools and self.vision


DUAL_MODELS: tuple[LocalModel, ...] = (
    LocalModel("gemma4:12b", 6.6, 10, "Vision + Werkzeuge, guter Allrounder", vision=True),
    LocalModel("qwen3-vl:8b", 6.1, 12, "Vision + Werkzeuge, sehr langer Kontext", vision=True),
    LocalModel("gemma4:e4b", 3.5, 6, "Kompakt, läuft auch auf kleinen Karten", vision=True),
    LocalModel("qwen3-vl:4b", 3.3, 6, "Kleinste Vision-Variante mit Werkzeugen", vision=True),
    LocalModel("gemma4:26b", 16.0, 24, "Deutlich stärker, braucht eine große Karte", vision=True),
)


LOCAL_MODELS: tuple[LocalModel, ...] = (
    LocalModel("qwen3:8b", 5.2, 8, "Sehr zuverlässig beim Werkzeugaufruf"),
    LocalModel("qwen2.5:7b", 4.7, 8, "Bewährt, guter Kompromiss"),
    LocalModel("llama3.1:8b", 4.9, 8, "Breit getestet"),
    LocalModel("qwen2.5:14b", 9.0, 16, "Stärker, braucht mehr Speicher"),
    LocalModel("qwen2.5:3b", 1.9, 4, "Notlösung für schwache Rechner"),
)

DEFAULT_MODEL = LOCAL_MODELS[0]


VISION_MODELS: tuple[LocalModel, ...] = (
    LocalModel(
        "gemma3:4b", 3.3, 6, "Offizielles Google-Modell, sieht gut", tools=False, vision=True
    ),
    LocalModel("qwen3-vl:4b", 3.3, 6, "Klein und aktuell", tools=False, vision=True),
    LocalModel(
        "gemma3:12b", 8.1, 12, "Größere offizielle Gemma-Variante", tools=False, vision=True
    ),
    LocalModel(
        "llava:7b", 4.7, 8, "Bewährt, versteht Fotos und Schilder", tools=False, vision=True
    ),
    LocalModel("minicpm-v", 5.5, 8, "Stark bei Text im Bild", tools=False, vision=True),
    LocalModel("moondream", 1.7, 3, "Winzig, für schwache Rechner", tools=False, vision=True),
)


SUBAGENT_MODELS: tuple[LocalModel, ...] = (
    LocalModel("qwen3:1.7b", 1.4, 3, "Klein und flink, ruft zuverlässig Werkzeuge auf"),
    LocalModel("qwen2.5:3b", 1.9, 4, "Etwas größer, etwas gründlicher"),
    LocalModel("gemma4:e2b", 1.8, 3, "Sparsamste Gemma-Variante"),
    LocalModel("qwen3:4b", 2.5, 5, "Merklich besser, wenn Platz ist"),
    LocalModel("qwen3:0.6b", 0.5, 2, "Winzig – nur für sehr enge Teilfragen"),
)


class LocalModelError(RuntimeError):
    """Etwas an der lokalen Einrichtung ist schiefgegangen."""


def ollama_binary() -> str | None:
    """Pfad zur `ollama`-Datei, oder `None`."""
    found = shutil.which("ollama")
    if found:
        return found

    if platform.system() == "Windows":
        local = os.environ.get("LOCALAPPDATA", "")
        if local:
            candidate = Path(local) / "Programs" / "Ollama" / "ollama.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def install_command() -> list[str] | None:
    """Der plattformabhaengige Installationsbefehl.

    Returns:
        Der Befehl als Liste, oder `None`, wenn wir ihn nicht kennen.
    """
    system = platform.system()
    if system == "Linux":
        return ["sh", "-c", 'set -eu\n'
                'installer=$(mktemp)\n'
                'trap \'rm -f "$installer"\' EXIT\n'
                'curl --proto "=https" --proto-redir "=https" --tlsv1.2 '
                '-fsSL https://ollama.com/install.sh -o "$installer"\n'
                'sh "$installer"']
    if system == "Darwin":
        if shutil.which("brew"):
            return ["brew", "install", "ollama"]
        return None
    if system == "Windows" and shutil.which("winget"):
        return ["winget", "install", "--id", "Ollama.Ollama", "-e", "--source", "winget",
                "--accept-package-agreements", "--accept-source-agreements"]
    return None


def install_hint() -> str:
    """Was der Nutzer tun soll, wenn wir nicht automatisch installieren koennen."""
    system = platform.system()
    if system == "Darwin":
        return "Lade Ollama von https://ollama.com/download -- oder `brew install ollama`."
    if system == "Windows":
        return (
            "Installiere Ollama mit `winget install Ollama.Ollama` oder lade den "
            "Installer von https://ollama.com/download herunter."
        )
    return "Anleitung: https://ollama.com/download"


def native_base(base_url: str) -> str:
    """Ollamas native API liegt neben dem optionalen OpenAI-Praefix /v1."""
    return str(base_url).strip().rstrip("/").removesuffix("/v1")


MAX_MODEL_LIST_BYTES = 2 * 1024 * 1024


def _model_list(base_url: str, path: str, timeout: float = 5.0) -> list[dict[str, Any]] | None:
    from aquaticy.jsonutil import loads
    from aquaticy.netguard import read_response

    try:
        deadline = time.monotonic() + timeout
        with httpx.stream("GET", f"{native_base(base_url)}{path}", timeout=timeout,
                          trust_env=False) as response:
            if response.status_code != 200:
                return None
            payload = loads(read_response(response, MAX_MODEL_LIST_BYTES, deadline))
        rows = payload.get("models") if isinstance(payload, dict) else None
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else None
    except (httpx.HTTPError, ValueError):
        return None


def server_running(base_url: str = DEFAULT_OLLAMA_URL, timeout: float = 3.0) -> bool:
    """Antwortet ein Ollama-Server mit einer begrenzten, gueltigen Modellliste?"""
    return _model_list(base_url, "/api/tags", timeout) is not None


def _tag_list(base_url: str) -> list[dict[str, Any]]:
    return _model_list(base_url, "/api/tags") or []


def installed_models(base_url: str = DEFAULT_OLLAMA_URL) -> list[str]:
    """Namen der bereits geladenen Modelle."""
    return [str(item.get("name", "")) for item in _tag_list(base_url) if item.get("name")]


def start_server(base_url: str = DEFAULT_OLLAMA_URL, wait_seconds: float = 20.0) -> bool:
    """Startet `ollama serve` im Hintergrund und wartet, bis es antwortet."""
    from urllib.parse import urlsplit

    from aquaticy.ollama_setup import PARALLEL, _parallel

    try:
        parsed = urlsplit(base_url)
        if (parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1", "::1")
                or parsed.username or parsed.password or parsed.path not in ("", "/")
                or parsed.query or parsed.fragment or not parsed.port):
            return False
        host = "[::1]" if parsed.hostname == "::1" else "127.0.0.1"
        environment = dict(os.environ, OLLAMA_HOST=f"{host}:{parsed.port}")
    except ValueError:
        return False
    value = environment.get("OLLAMA_NUM_PARALLEL", "")
    if not _parallel(value):
        environment["OLLAMA_NUM_PARALLEL"] = str(PARALLEL)
    if server_running(base_url):
        return True
    binary = ollama_binary()
    if binary is None:
        return False

    extra: dict[str, Any] = {}
    if platform.system() == "Windows":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NO_WINDOW", 0
        )
        if flags:
            extra["creationflags"] = flags
    else:
        extra["start_new_session"] = True

    try:
        subprocess.Popen(
            [binary, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=environment,
            **extra,
        )
    except (OSError, ValueError):
        return False

    return wait_for_server(base_url, wait_seconds)


def wait_for_server(base_url: str = DEFAULT_OLLAMA_URL, wait_seconds: float = 20.0) -> bool:
    """Wartet auch auf einen Dienststart, ohne einen zweiten Server zu erzeugen."""
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if server_running(base_url, timeout=1.5):
            return True
        time.sleep(0.5)
    return False


def install_ollama(runner: Callable[[list[str]], int] | None = None) -> bool:
    """Fuehrt den Installationsbefehl aus. Gibt `True` bei Erfolg zurueck."""
    command = install_command()
    if command is None:
        return False
    run = runner or _default_runner
    return run(command) == 0


def _default_runner(command: list[str]) -> int:
    try:
        return subprocess.run(command, check=False, timeout=1800).returncode
    except (OSError, subprocess.SubprocessError):
        return 1


def _pull_http(name: str, base_url: str) -> Iterator[str]:
    pending = b""
    successful = False
    deadline = time.monotonic() + 3600
    try:
        with httpx.stream("POST", f"{native_base(base_url)}/api/pull",
                          json={"model": name, "stream": True}, timeout=60,
                          trust_env=False, follow_redirects=False,
                          headers={"Accept-Encoding": "identity"}) as response:
            if not 200 <= response.status_code < 300:
                raise LocalModelError(f"Ollama antwortet mit {response.status_code}.")
            for chunk in response.iter_bytes(chunk_size=4096):
                if time.monotonic() >= deadline:
                    raise LocalModelError("Der Modell-Download hat zu lange gebraucht.")
                pending += chunk
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    if len(line) > 65536:
                        raise LocalModelError("Die Ollama-Antwort ist zu groß.")
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if not isinstance(data, dict):
                        raise LocalModelError("Ollama hat keinen Download-Status geliefert.")
                    if data.get("error"):
                        raise LocalModelError(str(data["error"]))
                    status = str(data.get("status") or "")
                    successful = status == "success"
                    if status:
                        yield status
                if len(pending) > 65536:
                    raise LocalModelError("Die Ollama-Antwort ist zu groß.")
            if pending.strip():
                data = json.loads(pending)
                if not isinstance(data, dict) or data.get("error"):
                    raise LocalModelError("Ollama konnte das Modell nicht laden.")
                status = str(data.get("status") or "")
                successful = status == "success"
                if status:
                    yield status
    except (httpx.HTTPError, ValueError, UnicodeError) as exc:
        raise LocalModelError("Der Ollama-Download ist fehlgeschlagen.") from exc
    if not successful:
        raise LocalModelError("Ollama hat den Download nicht abgeschlossen.")


def pull_model(
    name: str, binary: str | None = None, *, base_url: str = DEFAULT_OLLAMA_URL
) -> Iterator[str]:
    """Laedt *name* per `ollama pull` und liefert die Fortschrittszeilen.

    Raises:
        LocalModelError: Wenn Ollama fehlt oder der Download scheitert.
    """
    executable = binary or ollama_binary()
    if not name or name.startswith("-") or any(ord(char) < 32 for char in name):
        raise LocalModelError("Ungültiger Ollama-Modellname.")
    if executable is None:
        yield from _pull_http(name, base_url)
        return
    process = subprocess.Popen(
        [executable, "pull", name],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        # 20.2.4: Ollama schreibt UTF-8. Mit der Zeichentabelle von Windows brach der Download
        # schon am ersten Zeichen des Fortschrittsbalkens ab.
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        # 20.2.5: ohne "/v1" -- damit fragte Ollama unter /v1/api/pull und fand nichts.
        env=dict(os.environ, OLLAMA_HOST=native_base(base_url)),
    )
    try:
        assert process.stdout is not None
        last_line = ""
        for line in process.stdout:
            line = line.strip()
            if line:
                last_line = line
                yield line
        if process.wait() != 0:
            raise LocalModelError(
                f"`ollama pull {name}` fehlgeschlagen: {last_line or 'kein Grund'}")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        if process.stdout is not None:
            process.stdout.close()


def local_name(model_id: str) -> str:
    """Der blanke Modellname, wenn *model_id* ein oertliches Modell ist.

    Ein Wolkenmodell hat nichts zu laden; nur die oertlichen muessen erst in
    den Speicher. Leerer String heisst also: geht uns nichts an.
    """
    text = str(model_id or "").strip()
    for prefix in (f"{MODEL_PREFIX}/", "ollama/"):
        if text.startswith(prefix):
            return text[len(prefix):]
    return ""


def _ohne_latest(name: str) -> str:
    """`gemma3` und `gemma3:latest` sind dasselbe Modell."""
    text = str(name or "").strip()
    if text.lower().startswith("registry.ollama.ai/"):
        text = text[len("registry.ollama.ai/"):]
    text = text.removeprefix("library/")
    return text[: -len(":latest")] if text.endswith(":latest") else text


def is_installed(name: str, installed: list[str]) -> bool:
    """Steht *name* in der Liste von Ollama? `gemma3` und `gemma3:latest` sind dasselbe."""
    gesucht = _ohne_latest(name)
    return bool(gesucht) and any(_ohne_latest(eintrag) == gesucht for eintrag in installed)


def model_is_loaded(model_id: str, base_url: str = DEFAULT_OLLAMA_URL) -> bool | None:
    """Liegt das Modell schon im Speicher?

    Returns:
        `True`/`False` fuer oertliche Modelle, `None` fuer alles andere --
        bei einem Wolkenmodell gibt es nichts zu warten.
    """
    name = local_name(model_id)
    if not name:
        return None
    geladen = {_ohne_latest(eintrag) for eintrag in loaded_models(base_url)}
    return _ohne_latest(name) in geladen


def loaded_models(base_url: str = DEFAULT_OLLAMA_URL) -> list[str]:
    """Modelle, die gerade im Speicher liegen (`ollama ps`)."""
    return [str(item["name"]) for item in _model_list(base_url, "/api/ps") or []
            if item.get("name")]


def unload_model(name: str, base_url: str = DEFAULT_OLLAMA_URL) -> bool:
    """Wirft *name* aus dem Speicher (keep_alive=0).

    Zwei Modelle gleichzeitig sprengen auf vielen Rechnern den VRAM -- der
    Ollama-Runner stirbt dann mitten im Aufruf. Vor dem Sehtest raeumen wir
    deshalb auf. Fehler sind egal: schlimmstenfalls bleibt alles geladen.
    """
    try:
        response = httpx.post(
            f"{native_base(base_url)}/api/generate",
            json={"model": name, "keep_alive": 0},
            timeout=30, trust_env=False,
        )
    except httpx.HTTPError:
        return False
    return response.status_code == 200


class _OllamaUse:
    """Aktive Aufrufe und Bereinigung an EINEM Ollama-Endpunkt."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.active = 0


_USES: dict[str, _OllamaUse] = {}
_USES_LOCK = threading.Lock()


def _use_for(base_url: str) -> _OllamaUse:
    with _USES_LOCK:
        name = native_base(base_url)
        if name not in _USES:
            _USES[name] = _OllamaUse()
        return _USES[name]


def in_use(base_url: str = DEFAULT_OLLAMA_URL) -> bool:
    """Rechnet gerade jemand an diesem Endpunkt? Dann laesst :func:`free_memory` alles liegen."""
    use = _use_for(base_url)
    with use.lock:
        return use.active > 0


def wait_unloaded(names: list[str], base_url: str = DEFAULT_OLLAMA_URL,
                  seconds: float = 10.0) -> bool:
    """Wartet, bis *names* wirklich aus dem Speicher sind (21.2.4).

    Ollama antwortet auf das Entladen sofort und raeumt erst danach auf. Wer gleich ein anderes
    Modell laedt, findet die Karte noch voll.
    """
    ende = time.monotonic() + seconds
    while set(names) & set(loaded_models(base_url)):
        if time.monotonic() > ende:
            return False
        time.sleep(0.2)
    return True


#: Laeuft vor jedem Aufruf an Ollama (21.2.4). Hier gibt Unsloth Studio den Grafikspeicher zurueck,
#: wenn Ollama dafuer weichen musste (``unsloth_studio._alle_zurueck``).
BEFORE_USE: list[Callable[[], None]] = []


@contextmanager
def model_use(model: str, base_url: str = "") -> Iterator[None]:
    """Schuetzt Ollama vor einer Bereinigung waehrend anderer Modellaufrufe.

    Bei Streams muss der Aufrufer den Schutz bis zum Schliessen des Streams
    halten (Agent._completion). Die Aufrufe selbst laufen weiter parallel.
    """
    if not model.startswith(("ollama/", "ollama_chat/")):
        yield
        return
    for vorher in tuple(BEFORE_USE):
        with suppress(Exception):
            vorher()
    use = _use_for(base_url or os.environ.get("OLLAMA_API_BASE") or DEFAULT_OLLAMA_URL)
    with use.lock:
        use.active += 1
    try:
        yield
    finally:
        with use.lock:
            use.active -= 1


def free_memory(base_url: str = DEFAULT_OLLAMA_URL) -> list[str]:
    """Entlaedt Modelle nur, wenn kein anderer Aufruf diesen Endpunkt benutzt."""
    use = _use_for(base_url)
    with use.lock:
        if use.active:
            return []

        return [name for name in loaded_models(base_url) if unload_model(name, base_url)]


def model_size_gb(name: str, base_url: str = DEFAULT_OLLAMA_URL) -> float | None:
    """Tatsaechliche Groesse eines geladenen Modells in GB."""
    for item in _tag_list(base_url):
        if is_installed(name, [str(item.get("name", ""))]):
            size = item.get("size")
            if isinstance(size, (int, float)) and size > 0:
                return round(size / 1_000_000_000, 1)
    return None


CAPABILITY_TTL = 600.0

_CAPS: dict[tuple[str, str], tuple[float, frozenset[str] | None]] = {}

_SHOW: dict[tuple[str, str], tuple[float, dict[str, Any] | None]] = {}


_MERK_MAX = 256

MAX_MODEL_INFO_BYTES = 8 * 1024 * 1024

_FEHLT: dict[tuple[str, str, str], tuple[float, set[str]]] = {}
_CAPS_LOCK = threading.Lock()
_SHOW_FILLS: weakref.WeakValueDictionary[tuple[str, str], Any] = weakref.WeakValueDictionary()


_FEHLT_RE = re.compile(r"does not support (thinking|tools)", re.IGNORECASE)


def _show(name: str, base_url: str = DEFAULT_OLLAMA_URL,
          timeout: float = 3.0) -> dict[str, Any] | None:
    key = (native_base(base_url), _ohne_latest(name))
    with _CAPS_LOCK:
        lock = _SHOW_FILLS.setdefault(key, threading.RLock())
    with lock:
        return _show_once(name, base_url, timeout)


#: 20.2.5: So lange (Sekunden) gilt "keine Antwort". Vorher galt auch das zehn Minuten: Wer Ollama
#: erst nach Aquaticy startete, hatte so lange ein Modell ohne bekannte Faehigkeiten.
OHNE_ANTWORT_TTL = 15.0


def _show_once(name: str, base_url: str = DEFAULT_OLLAMA_URL,
               timeout: float = 3.0) -> dict[str, Any] | None:
    """Die Antwort von ``/api/show`` zu *name* -- zehn Minuten gemerkt, None ohne Antwort.

    Seit 11.3.0 Luna eine Abfrage fuer beides: die Faehigkeiten und den Aufbau
    des Modells (Schichten, Koepfe), aus dem sich der Speicher je Token ergibt.
    """
    schluessel = (native_base(base_url), _ohne_latest(name))
    jetzt = time.monotonic()
    with _CAPS_LOCK:
        gemerkt = _SHOW.get(schluessel)
    if gemerkt is not None and jetzt - gemerkt[0] < (
            CAPABILITY_TTL if gemerkt[1] is not None else OHNE_ANTWORT_TTL):
        return gemerkt[1]
    daten: dict[str, Any] | None = None
    try:
        from aquaticy.jsonutil import loads
        from aquaticy.netguard import read_response

        frist = time.monotonic() + timeout
        with httpx.stream("POST", f"{schluessel[0]}/api/show", json={"model": name},
                          timeout=timeout, trust_env=False) as antwort:
            roh = loads(read_response(antwort, MAX_MODEL_INFO_BYTES, frist)) \
                if antwort.status_code == 200 else None
        if isinstance(roh, dict):
            info = roh.get("model_info")
            arch = info.get("general.architecture") if isinstance(info, dict) else None
            aufbau: dict[str, Any] = {}
            if isinstance(info, dict) and isinstance(arch, str) and 0 < len(arch) <= 64:
                aufbau["general.architecture"] = arch
                for feld in ("block_count", "context_length", "embedding_length",
                             "attention.head_count", "attention.head_count_kv",
                             "attention.key_length", "attention.value_length"):
                    wert = info.get(f"{arch}.{feld}")
                    if isinstance(wert, (int, float)) or (
                            isinstance(wert, list) and len(wert) <= 4096
                            and all(isinstance(x, (int, float)) for x in wert)):
                        aufbau[f"{arch}.{feld}"] = wert
            caps = roh.get("capabilities")
            daten = {"model_info": aufbau, "capabilities": (
                [x for x in caps[:64] if isinstance(x, str) and len(x) <= 100]
                if isinstance(caps, list) else None)}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, UnicodeError):
        daten = None
    with _CAPS_LOCK:
        if len(_SHOW) >= _MERK_MAX:
            _SHOW.clear()
        _SHOW[schluessel] = (jetzt, daten)
    return daten


def ollama_capabilities(name: str, base_url: str = DEFAULT_OLLAMA_URL,
                        timeout: float = 3.0) -> frozenset[str] | None:
    """Was Ollama zu *name* als Faehigkeit fuehrt ("tools", "thinking", ...).

    Aus ``/api/show`` (Ollama 0.9+), zehn Minuten gemerkt. ``None``, wenn
    Ollama es nicht sagt (aelter, nicht erreichbar, Modell unbekannt) --
    dann gilt das Gelernte aus :func:`note_missing`.
    """
    schluessel = (native_base(base_url), _ohne_latest(name))
    jetzt = time.monotonic()
    with _CAPS_LOCK:
        gemerkt = _CAPS.get(schluessel)
    if gemerkt is not None and jetzt - gemerkt[0] < CAPABILITY_TTL:
        return gemerkt[1]
    daten = _show(name, base_url, timeout)
    if daten is None:
        return None
    liste = daten.get("capabilities")
    faehig = (frozenset(str(x).lower() for x in liste if isinstance(x, str))
              if isinstance(liste, list) else None)
    with _CAPS_LOCK:
        if len(_CAPS) >= _MERK_MAX:
            _CAPS.clear()
        _CAPS[schluessel] = (jetzt, faehig)
    return faehig


CONTEXT_RAM_BYTES = 5 * 1024 ** 3

CONTEXT_MIN = 2048

CONTEXT_UNKNOWN_MAX = 16384

_KV_BYTES = 2


class ContextLimitError(ValueError):
    """Selbst ein Token passt laut Modellangaben nicht in das Speicherlimit."""


def _zahl(wert: Any) -> int:
    """Eine positive ganze Zahl aus der Antwort von Ollama -- sonst 0.

    JSON darf auch ``NaN`` und ``Infinity`` enthalten; ``int()`` darauf warf bis
    zur Pruefung fuer 11.3.0 Luna. Negative Werte zaehlen ebenso wenig: zwei davon
    ergaeben zusammen eine kleine positive Zahl und damit ein riesiges Fenster.
    """
    if isinstance(wert, bool) or not isinstance(wert, (int, float)):
        return 0
    if isinstance(wert, float) and (not math.isfinite(wert) or not wert.is_integer()):
        return 0
    return int(wert) if wert > 0 else 0


def kv_bytes_per_token(name: str, base_url: str = DEFAULT_OLLAMA_URL) -> int:
    """Wie viele Bytes das Kontextfenster je Token belegt -- 0, wenn unbekannt.

    Je Schicht ein Schluessel und ein Wert fuer jeden KV-Kopf:
    Schichten x KV-Koepfe x (Schluessel- + Wertlaenge) x 2 Byte. Zaehlt Ollama
    die KV-Koepfe je Schicht einzeln auf, wird ueber die Schichten summiert.
    """
    daten = _show(name, base_url)
    info = daten.get("model_info") if daten else None
    if not isinstance(info, dict):
        return 0
    arch = str(info.get("general.architecture") or "")

    def feld(endung: str) -> Any:
        return info.get(f"{arch}.{endung}")

    schichten = _zahl(feld("block_count"))
    koepfe = feld("attention.head_count")
    kv = feld("attention.head_count_kv")
    breite = _zahl(feld("embedding_length"))
    if not schichten or schichten > 4096:
        return 0
    heads = [_zahl(k) for k in koepfe] if isinstance(koepfe, list) \
        else [_zahl(koepfe)] * schichten
    if len(heads) != schichten or not all(heads):
        return 0

    kv_heads = (kv if isinstance(kv, list) and len(kv) == schichten else
                [(_zahl(kv) or h) if not isinstance(kv, list) else h for h in heads])
    summe = 0
    for h, k in zip(heads, kv_heads, strict=True):
        schluessel = _zahl(feld("attention.key_length")) or breite // h
        wert = _zahl(feld("attention.value_length")) or schluessel
        if not schluessel:
            return 0
        anzahl = _zahl(k) if not isinstance(k, bool) and (k == 0 or _zahl(k)) else h
        summe += anzahl * (schluessel + wert) * _KV_BYTES
    return summe


def trained_context(name: str, base_url: str = DEFAULT_OLLAMA_URL) -> int:
    """Wie lang das Modell trainiert wurde (Tokens) -- 0, wenn unbekannt."""
    daten = _show(name, base_url)
    info = daten.get("model_info") if daten else None
    if not isinstance(info, dict):
        return 0
    return _zahl(info.get(f"{info.get('general.architecture') or ''}.context_length"))


def context_limit(name: str, base_url: str = DEFAULT_OLLAMA_URL) -> int:
    """Das groesste Kontextfenster fuer *name*, das hoechstens 5 GB belegt.

    Ab 1024 Tokens abgerundet auf ganze 1024, nie ueber die trainierte Laenge.
    Verraet Ollama den Aufbau nicht, gilt der bisherige Standard (16384).
    """
    je_token = kv_bytes_per_token(name, base_url)
    grenze = (CONTEXT_RAM_BYTES // je_token) if je_token else CONTEXT_UNKNOWN_MAX
    trainiert = trained_context(name, base_url)
    if trainiert:
        grenze = min(grenze, trainiert)
    if grenze < 1:
        raise ContextLimitError("Dieses Modell braucht mehr Speicher, als erlaubt ist.")

    return grenze // 1024 * 1024 if grenze >= 1024 else grenze


def missing_capability(detail: str) -> str:
    """Was ein Modell laut Fehlermeldung nicht kann: "thinking", "tools" oder ""."""
    treffer = _FEHLT_RE.search(str(detail or ""))
    return treffer.group(1).lower() if treffer else ""


def note_missing(model_id: str, faehigkeit: str,
                 base_url: str = DEFAULT_OLLAMA_URL, scope: str = "") -> bool:
    """Merkt sich, dass *model_id* *faehigkeit* nicht kann. True, wenn das neu ist."""
    with _CAPS_LOCK:
        key = (scope, native_base(base_url), str(model_id))
        if key not in _FEHLT and len(_FEHLT) >= _MERK_MAX:
            _FEHLT.pop(next(iter(_FEHLT)))
        now = time.monotonic()
        cached = _FEHLT.get(key)
        bekannt = cached[1] if cached is not None and now - cached[0] < CAPABILITY_TTL else set()
        if faehigkeit in bekannt:
            return False
        bekannt.add(faehigkeit)
        _FEHLT[key] = (now, bekannt)
        return True


def can(model_id: str, faehigkeit: str, base_url: str = DEFAULT_OLLAMA_URL,
        scope: str = "") -> bool | None:
    """Kann das oertliche *model_id* *faehigkeit*? None = unbekannt (kein Ollama-Modell
    oder Ollama sagt es nicht)."""
    with _CAPS_LOCK:
        key = (scope, native_base(base_url), str(model_id))
        cached = _FEHLT.get(key)
        if cached is not None:
            if time.monotonic() - cached[0] >= CAPABILITY_TTL:
                _FEHLT.pop(key, None)
            elif faehigkeit in cached[1]:
                return False
    name = local_name(model_id)
    if not name:
        return None
    faehig = ollama_capabilities(name, base_url)
    return None if faehig is None else faehigkeit in faehig


PROBE_TOOL = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": "Sucht im Web und liefert Treffer.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Die Suchanfrage."}},
            "required": ["query"],
        },
    },
}

PROBE_MESSAGE = (
    "Suche im Web nach dem aktuellen Wetter in Berlin. "
    "Benutze dafuer das Werkzeug web_search."
)


def verify_tool_calling(model_id: str, api_base: str = DEFAULT_OLLAMA_URL) -> tuple[bool, str]:
    """Prueft an einem echten Aufruf, ob *model_id* Werkzeuge aufrufen kann.

    Das ist die Bedingung, unter der aquaticy ueberhaupt recherchieren kann --
    ein Modell ohne Tool-Calling wuerde aus dem Gedaechtnis antworten.
    """
    try:
        import litellm

        litellm.suppress_debug_info = True
        from aquaticy import llmcall

        response = llmcall.completion(
            model=model_id,
            messages=[{"role": "user", "content": PROBE_MESSAGE}],
            tools=[PROBE_TOOL],
            tool_choice="auto",
            api_base=api_base,
            timeout=180,
        )
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        if resource_problem(detail):
            return False, (
                "Der Ollama-Runner ist abgestuerzt -- dem Rechner ging der Speicher aus. "
                "Ein kleineres Modell sollte durchlaufen."
            )
        return False, detail

    message = response.choices[0].message
    calls = getattr(message, "tool_calls", None) or []
    if not calls:
        text = (getattr(message, "content", "") or "").strip()
        return False, (
            "Das Modell hat geantwortet, aber kein Werkzeug aufgerufen"
            + (f": {text[:120]}" if text else ".")
        )

    name = ""
    first = calls[0]
    function = getattr(first, "function", None)
    if function is not None:
        name = getattr(function, "name", "") or ""
    elif isinstance(first, dict):
        name = str(first.get("function", {}).get("name", ""))
    return True, f"Werkzeug aufgerufen: {name or '(ohne Namen)'}"


def total_memory_gb() -> float | None:
    """Gesamter Arbeitsspeicher in GB, soweit ermittelbar."""
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            for line in meminfo.read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    from aquaticy.resources import memory_limit

                    total = int(line.split()[1]) * 1024
                    limit = memory_limit()
                    return round(min(total, limit or total) / 1_073_741_824, 1)
        except (OSError, ValueError, IndexError):
            return None
    if platform.system() == "Darwin":
        try:
            output = subprocess.run(
                ["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=False
            )
            return round(int(output.stdout.strip()) / 1_073_741_824, 1)
        except (OSError, ValueError):
            return None
    if platform.system() == "Windows":
        return _windows_memory_gb()
    return None


def _windows_memory_gb() -> float | None:
    """Arbeitsspeicher unter Windows ueber GlobalMemoryStatusEx."""
    try:
        import ctypes

        class MemoryStatusEx(ctypes.Structure):
            _fields_ = (
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            )

        status = MemoryStatusEx()
        status.dwLength = ctypes.sizeof(MemoryStatusEx)

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined,unused-ignore]
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return round(status.ullTotalPhys / 1_073_741_824, 1)
    except (AttributeError, OSError, ValueError):
        return None


def _recommend(models: tuple[LocalModel, ...], memory_gb: float | None) -> LocalModel:
    """Groesstes Modell aus *models*, das in den Speicher passt."""
    available = memory_gb if memory_gb is not None else total_memory_gb()
    if available is None:
        return models[0]
    fitting = [model for model in models if model.needs_gb <= available]
    if not fitting:
        return min(models, key=lambda model: model.needs_gb)
    return max(fitting, key=lambda model: model.size_gb)


def recommend_model(memory_gb: float | None = None) -> LocalModel:
    """Waehlt das groesste Textmodell, das in den Speicher passt."""
    return _recommend(LOCAL_MODELS, memory_gb)


def recommend_vision_model(memory_gb: float | None = None) -> LocalModel:
    """Waehlt das groesste Vision-Modell, das in den Speicher passt."""
    return _recommend(VISION_MODELS, memory_gb)


def recommend_dual_model(memory_gb: float | None = None) -> LocalModel:
    """Waehlt das groesste Modell, das Werkzeuge UND Bilder beherrscht."""
    return _recommend(DUAL_MODELS, memory_gb)


def recommend_subagent_model(
    memory_gb: float | None = None, main: LocalModel | None = None
) -> LocalModel:
    """Waehlt ein leichtes Modell fuer die Subagenten.

    Gerechnet wird mit dem Platz, der neben dem Hauptmodell uebrig bleibt --
    beide liegen im Betrieb gleichzeitig im Speicher.
    """
    available = memory_gb if memory_gb is not None else usable_memory_gb()
    if available is not None and main is not None:
        available = max(1.0, available - main.size_gb - 1.0)
    return _recommend(SUBAGENT_MODELS, available)


def known_model(name: str) -> LocalModel | None:
    """Findet *name* im Katalog -- oder `None` bei einem freien Namen."""
    bare = name.split("/", 1)[-1].strip()
    for model in (*DUAL_MODELS, *LOCAL_MODELS, *VISION_MODELS, *SUBAGENT_MODELS):
        if model.name == bare:
            return model
    return None


def too_big(name: str, memory_gb: float | None = None) -> str:
    """Warnt, wenn ein Modell nicht in den Speicher passt.

    Returns:
        Leerer String, wenn alles passt oder die Groesse unbekannt ist --
        bei freien Namen raten wir nicht.
    """
    model = known_model(name)
    if model is None:
        return ""
    available = memory_gb if memory_gb is not None else usable_memory_gb()
    if available is None or model.needs_gb <= available:
        return ""
    return (
        f"{model.name} braucht etwa {model.needs_gb} GB, verfuegbar sind {available} GB. "
        "Der Ollama-Runner stirbt dann meist mitten im Aufruf."
    )


def fits_together(main: LocalModel, vision: LocalModel, memory_gb: float | None) -> bool:
    """Passen zwei Modelle gleichzeitig in den Speicher?

    aquaticy entlaedt zwar zwischen den Aufrufen, aber wer beides parallel
    halten kann, spart bei jedem Bild das Nachladen.
    """
    if memory_gb is None:
        return False

    return main.size_gb + vision.size_gb + 1.5 <= memory_gb


def plan_setup(memory_gb: float | None = None) -> tuple[LocalModel, LocalModel | None, str]:
    """Schlaegt eine Aufteilung vor: (Hauptmodell, Vision-Modell, Begruendung).

    Ist das Hauptmodell selbst bildfaehig, entfaellt das zweite Modell -- das
    ist auf knappen Karten deutlich sparsamer.
    """
    available = memory_gb if memory_gb is not None else usable_memory_gb()

    dual = recommend_dual_model(available)
    if available is not None and dual.needs_gb <= available:
        return dual, None, (
            f"{dual.name} kann Werkzeuge und Bilder -- ein Modell reicht "
            f"({dual.size_gb} GB statt zwei getrennter)."
        )

    main = recommend_model(available)
    vision = recommend_vision_model(available)
    if fits_together(main, vision, available):
        return main, vision, (
            f"{main.name} und {vision.name} passen zusammen in {available} GB."
        )
    return main, vision, (
        "Beide Modelle passen nicht gleichzeitig hinein -- Aquaticy AI laedt sie "
        "abwechselnd, das kostet bei jedem Bild ein paar Sekunden."
    )


def gpu_vram_gb() -> float | None:
    """Groesster freier VRAM einer NVIDIA-Karte in GB, sonst `None`.

    Fuer die Modellwahl zaehlt der VRAM, nicht der Arbeitsspeicher: laeuft ein
    Modell nicht vollstaendig auf der Karte, wird es zaeh oder stirbt.
    """
    if not shutil.which("nvidia-smi"):
        return None
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    sizes: list[float] = []
    for line in output.stdout.strip().splitlines():
        try:
            sizes.append(int(line.strip()) / 1024)
        except ValueError:
            continue
    return round(max(sizes), 1) if sizes else None


def usable_memory_gb() -> float | None:
    """Wonach sich die Modellwahl richtet: VRAM, sonst Arbeitsspeicher."""
    vram = gpu_vram_gb()
    if vram:
        return vram
    memory = total_memory_gb()

    return round(memory * 0.7, 1) if memory else None


def gpu_hint() -> str:
    """Kurze Notiz zur erkannten GPU, falls `nvidia-smi` vorhanden ist."""
    if not shutil.which("nvidia-smi"):
        return ""
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    line = output.stdout.strip().splitlines()
    return line[0].strip() if line else ""


RESOURCE_MARKERS = (
    "model runner has unexpectedly stopped",
    "resource limitations",
    "out of memory",
    "cudamalloc",
    "insufficient memory",
    "failed to allocate",

    "requires more system memory",
    "more memory than is available",
)


def resource_problem(detail: str) -> bool:
    """Deutet die Fehlermeldung auf zu wenig Speicher hin?"""
    lowered = detail.lower()
    return any(marker in lowered for marker in RESOURCE_MARKERS)


PROBE_COLOR = (220, 20, 20)
PROBE_COLOR_WORDS = ("rot", "red", "rouge", "rosso")

VISION_PROBE_MESSAGE = (
    "Welche Farbe hat dieses Bild? Antworte mit einem einzigen Wort."
)


def solid_png(rgb: tuple[int, int, int] = PROBE_COLOR, size: int = 64) -> bytes:
    """Erzeugt ein einfarbiges PNG -- ohne zusaetzliche Abhaengigkeit.

    Damit laesst sich pruefen, ob ein Modell das Bild tatsaechlich sieht:
    Die richtige Antwort ist bekannt.
    """
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    scanline = b"\x00" + bytes(rgb) * size
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(scanline * size, 9))
        + chunk(b"IEND", b"")
    )


def verify_vision(model_id: str, api_base: str = DEFAULT_OLLAMA_URL) -> tuple[bool, str]:
    """Prueft an einem echten Bild, ob *model_id* sehen kann.

    Gezeigt wird ein rotes Quadrat und nach der Farbe gefragt. Nennt das
    Modell die Farbe, schaut es das Bild wirklich an -- ein Textmodell kann
    das nicht.
    """
    import base64

    encoded = base64.b64encode(solid_png()).decode("ascii")
    try:
        import litellm

        from aquaticy import llmcall

        litellm.suppress_debug_info = True
        response = llmcall.completion(
            model=model_id,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": VISION_PROBE_MESSAGE},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{encoded}"},
                        },
                    ],
                }
            ],
            api_base=api_base,
            max_tokens=20,
            timeout=180,
        )
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}"
        if resource_problem(detail):
            return False, (
                "Der Ollama-Runner ist abgestuerzt -- dem Rechner ging der Speicher aus. "
                "Das sagt nichts darueber, ob das Modell sehen kann."
            )
        return False, detail

    answer = (response.choices[0].message.content or "").strip()
    if not answer:
        return False, "Das Modell hat nichts geantwortet."
    colours = r"(?:rot(?:e|en|er|es|em)?|red|rouge|rosso)"
    negated = re.search(r"\b(?:nicht|not|kein(?:e[rmns]?)?|no|non|pas)\s+" + colours
                        + r"\b", answer, re.I)
    if re.search(r"\b" + colours + r"\b", answer, re.I) and not negated:
        return True, f"Testbild erkannt (Antwort: {answer[:40]})"
    return False, (
        f"Das Modell hat das Testbild nicht erkannt (Antwort: {answer[:60]}). "
        "Vermutlich kann es keine Bilder sehen."
    )


def _mit_anbieter(model: LocalModel | str) -> str:
    """Die ID mit "ollama_chat/" davor.

    20.2.5: Auch Ollama-Namen haben Schraegstriche ("hf.co/bartowski/...", "nutzer/modell").
    Vorher blieben sie ohne Anbieter stehen, und kein Aufruf ging mehr.
    """
    model_id = model.model_id if isinstance(model, LocalModel) else str(model)
    if model_id.startswith((f"{MODEL_PREFIX}/", "ollama/")):
        return model_id
    return f"{MODEL_PREFIX}/{model_id}"


def vision_env_values(model: LocalModel | str) -> dict[str, str]:
    """Der `.env`-Eintrag fuer das Vision-Modell."""
    return {"AQUATICY_VISION_MODEL": _mit_anbieter(model)}


def env_values(model: LocalModel | str, base_url: str = DEFAULT_OLLAMA_URL) -> dict[str, str]:
    """Die `.env`-Eintraege fuer ein lokales Modell."""
    return {
        "AQUATICY_MODEL": _mit_anbieter(model),
        "AQUATICY_API_BASE": native_base(base_url),
    }



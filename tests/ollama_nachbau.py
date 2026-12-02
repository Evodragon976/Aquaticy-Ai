"""Ein nachgebautes Ollama fuer Tests (11.2.2 Terra).

Verhaelt sich bei ``think`` und ``tools`` wie das echte Ollama 0.9+: Ein Modell,
das etwas nicht kann, bekommt eine Anfrage damit mit HTTP 400 abgelehnt --
'"qwen2.5-coder:14b" does not support thinking'. ``/api/show`` nennt die
Faehigkeiten; mit ``alt=True`` kennt es sie nicht (aelteres Ollama).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

FAEHIGKEITEN = {
    "qwen2.5-coder:14b": ["completion", "tools", "insert"],
    "gemma3:4b": ["completion", "vision"],
    "qwen3:8b": ["completion", "tools", "thinking"],
}

#: 18.1.1: So speichert der Nachbau die Modelle (``details.quantization_level``). Die
#: 16-Bit-Fassung steht nicht in FAEHIGKEITEN, damit /api/tags und /api/ps gleich bleiben.
STUFE = {"qwen2.5-coder:14b": "Q4_K_M", "gemma3:4b": "Q4_K_M", "qwen3:8b": "Q4_K_M",
         "llama3.1:8b-fp16": "F16"}

MODELLINFO = {
    "qwen2.5-coder:14b": {"general.architecture": "qwen2", "qwen2.block_count": 48,
                          "qwen2.attention.head_count": 40,
                          "qwen2.attention.head_count_kv": 8,
                          "qwen2.embedding_length": 5120, "qwen2.context_length": 32768},
    "gemma3:4b": {"general.architecture": "gemma3", "gemma3.block_count": 34,
                  "gemma3.attention.head_count": 8, "gemma3.attention.head_count_kv": 4,
                  "gemma3.attention.key_length": 256, "gemma3.attention.value_length": 256,
                  "gemma3.embedding_length": 2560, "gemma3.context_length": 131072},
    "qwen3:8b": {"general.architecture": "qwen3", "qwen3.block_count": 36,
                 "qwen3.attention.head_count": 32, "qwen3.attention.head_count_kv": 8,
                 "qwen3.attention.key_length": 128, "qwen3.attention.value_length": 128,
                 "qwen3.embedding_length": 4096, "qwen3.context_length": 40960},
}


class Ollama:
    """Startet den Nachbau auf einem freien Port; ``url``, ``anfragen``, ``stop()``."""

    def __init__(self, *, alt: bool = False, max_ctx: int = 0) -> None:
        self.alt = alt

        self.max_ctx = max_ctx
        self.anfragen: list[dict[str, Any]] = []

        self.installiert: list[str] = list(FAEHIGKEITEN)

        self.details: list[dict[str, Any]] = []
        #: 18.1.1: Jede Anfrage an /api/create; ``create_fehler`` bricht mitten drin ab.
        self.erstellt: list[dict[str, Any]] = []
        self.create_fehler = ""
        self.stufe = dict(STUFE)
        nachbau = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _json(self, code: int, daten: Any) -> None:
                body = json.dumps(daten).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path == "/api/tags":
                    self._json(200, {"models": [{"name": n, "size": 1}
                                                for n in nachbau.installiert]})
                elif self.path == "/api/ps":
                    self._json(200, {"models": [{"name": n, "size": 1} for n in FAEHIGKEITEN]})
                else:
                    self._json(404, {"error": "not found"})

            def do_POST(self) -> None:
                daten = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))
                                   or b"{}")
                name = str(daten.get("model") or "")
                if self.path == "/api/show":
                    if nachbau.alt or name not in nachbau.stufe:
                        self._json(200 if nachbau.alt else 404, {"modelfile": ""})
                    else:
                        self._json(200, {"capabilities": FAEHIGKEITEN.get(name, ["completion"]),
                                         "model_info": MODELLINFO.get(name, {}),
                                         "details": {"quantization_level": nachbau.stufe[name]}})
                    return
                if self.path == "/api/create":
                    nachbau.erstellt.append(daten)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.end_headers()
                    quelle = nachbau.stufe.get(str(daten.get("from")), "?")
                    zeilen: list[dict[str, Any]] = [
                        {"status": f"quantizing {quelle} model "
                                   f"to {str(daten.get('quantize')).upper()}"}]
                    if nachbau.create_fehler:
                        zeilen.append({"error": nachbau.create_fehler})
                    else:
                        zeilen += [{"status": "writing manifest"}, {"status": "success"}]
                        nachbau.stufe[name] = str(daten.get("quantize")).upper()
                        nachbau.installiert.append(name)
                    for zeile in zeilen:
                        self.wfile.write((json.dumps(zeile) + "\n").encode())
                    return
                if self.path != "/api/chat":
                    self._json(200, {"done": True})
                    return
                optionen = daten.get("options") or {}
                system = next((str(m.get("content") or "") for m in daten.get("messages") or []
                               if m.get("role") == "system"), "")
                nachbau.anfragen.append({"model": name, "think": daten.get("think"),
                                         "tools": bool(daten.get("tools")),
                                         "num_ctx": optionen.get("num_ctx")})
                nachbau.details.append({
                    "werkzeuge": [t["function"]["name"] for t in daten.get("tools") or []],
                    "system": system})
                if nachbau.max_ctx and int(optionen.get("num_ctx") or 0) > nachbau.max_ctx:
                    self._json(500, {"error": "model requires more system memory (12.5 GiB) "
                                              "than is available (8.0 GiB)"})
                    return
                faehig = FAEHIGKEITEN.get(name, [])
                if daten.get("think") is True and "thinking" not in faehig:
                    self._json(400, {"error": f'"{name}" does not support thinking'})
                    return
                if daten.get("tools") and "tools" not in faehig:
                    self._json(400, {"error": f"registry.ollama.ai/library/{name} "
                                              "does not support tools"})
                    return
                antwort = {"model": name, "created_at": "2026-10-15T00:00:00Z",
                           "message": {"role": "assistant", "content": "Fertig."},
                           "done": True, "done_reason": "stop",
                           "prompt_eval_count": 10, "eval_count": 2}
                if daten.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.end_headers()
                    self.wfile.write((json.dumps(antwort) + "\n").encode())
                    return
                self._json(200, antwort)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

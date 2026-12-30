"""Haelt Unsloth Studio genau so lange am Leben wie Aquaticy (21.0.0).

Aquaticy startet dieses kleine Programm, und dieses startet Studio. Endet Aquaticy -- auch durch
einen Absturz oder ``kill -9`` --, schliesst das Betriebssystem die Leitung zwischen beiden. Dann
beendet der Waechter Studio samt allem, was Studio gestartet hat. Ohne ihn bliebe ein Programm mit
mehreren Gigabyte im Grafikspeicher liegen, das niemand mehr sieht.

Der Waechter braucht nur Pythons Standardbibliothek und laeuft als Datei mit ``python -I``:

    python -I unsloth_waechter.py <Protokoll> <Programm> [Argumente ...]

Auf seiner Ausgabe steht genau, was Aquaticy wissen muss: ``PORT=<nummer>``, sobald Studio
bereit ist, und am Ende ``ENDE=<code>``. Alles andere landet im Protokoll.
"""

from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess  # nosec B404 -- startet nur, was Aquaticy uebergibt, ohne Shell
import sys
import threading
from typing import Any

PORT_RE = re.compile(rb"^TAURI_PORT=(\d{1,5})\s*$")
#: So gross wird das Protokoll eines Laufs hoechstens.
MAX_PROTOKOLL = 4 * 1024 * 1024
#: So lange darf Studio beim Beenden aufraeumen (Grafikspeicher freigeben).
FRIST = 15.0


def beenden(kind: subprocess.Popen[bytes], frist: float = FRIST) -> None:
    """Beendet Studio mit allen Kindern -- erst freundlich, dann endgueltig."""
    if os.name == "nt":  # pragma: no cover - nur unter Windows
        with contextlib.suppress(OSError):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(kind.pid)], check=False,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        return
    for zeichen, warten in ((signal.SIGTERM, frist), (signal.SIGKILL, 5.0)):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(kind.pid, zeichen)
        with contextlib.suppress(subprocess.TimeoutExpired):
            kind.wait(timeout=warten)
            break
    # Studio ist weg -- was es selbst gestartet hat (llama.cpp, stable-diffusion.cpp), auch.
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(kind.pid, signal.SIGKILL)


def _sagen(text: str) -> None:
    """Eine Zeile an Aquaticy. Ist dort niemand mehr, ist das kein Fehler."""
    with contextlib.suppress(OSError, ValueError):
        sys.stdout.write(text + "\n")
        sys.stdout.flush()


def _mitschreiben(kind: subprocess.Popen[bytes], protokoll: str) -> None:
    geschrieben = 0
    deskriptor = os.open(protokoll, os.O_WRONLY | os.O_CREAT | os.O_TRUNC
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(deskriptor, "wb") as datei:
        for zeile in kind.stdout or ():
            treffer = PORT_RE.match(zeile)
            if treffer:
                _sagen(f"PORT={int(treffer.group(1))}")
            if geschrieben < MAX_PROTOKOLL:
                geschrieben += len(zeile)
                with contextlib.suppress(OSError):  # volle Platte: Studio laeuft trotzdem weiter
                    datei.write(zeile)
                    datei.flush()


def main(argumente: list[str]) -> int:
    protokoll, *befehl = argumente
    extra: dict[str, Any] = {}
    if os.name == "nt":  # pragma: no cover - nur unter Windows
        extra["creationflags"] = 0x08000000 | 0x00000200  # kein Fenster, eigene Gruppe
    else:
        extra["start_new_session"] = True
    kind = subprocess.Popen(befehl, stdin=subprocess.DEVNULL,  # nosec B603
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **extra)

    def auf_ende_warten() -> None:
        # Kommt nichts mehr aus der Leitung, gibt es Aquaticy nicht mehr (oder es will Schluss).
        # os.read statt sys.stdin: An dessen Sperre haengt Python sonst beim Beenden fest.
        with contextlib.suppress(OSError):
            while os.read(0, 4096):
                pass
        beenden(kind)

    threading.Thread(target=auf_ende_warten, daemon=True).start()
    try:
        _mitschreiben(kind, protokoll)
        code = kind.wait()
    except BaseException:
        beenden(kind)
        raise
    beenden(kind)  # Studio ist weg: auch das, was es gestartet hat
    _sagen(f"ENDE={code}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

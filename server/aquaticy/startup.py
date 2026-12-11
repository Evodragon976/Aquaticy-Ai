"""Einmaliger Hintergrundbetrieb und Updates beim Programmstart."""

from __future__ import annotations

import ast
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPOSITORY = "https://github.com/Evodragon976/Aquaticy-Ai.git"
#: 19.2.4: Aquaticy und Aquaticy-Server liegen im selben Repo -- der Server in server/. Jede
#: Ausgabe holt beim Update nur ihren Teil (sparse checkout) und installiert nur ihn.
UNTERORDNER = "server"
BRANCH = "Aquaticy-ai"


def background(arguments: list[str], directory: Path, console: Any) -> None:
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    log = directory / "background.log"
    flags: dict[str, Any] = {}
    if os.name == "nt":
        flags["creationflags"] = 0x00000008 | 0x00000200
    else:
        flags["start_new_session"] = True
    env = dict(os.environ, AQUATICY_STARTUP_CHILD="1")
    descriptor = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(descriptor, "ab") as output:
        with contextlib.suppress(OSError):
            log.chmod(0o600)
        process = subprocess.Popen(
            [sys.executable, "-m", "aquaticy.cli", *arguments],
            stdin=subprocess.DEVNULL, stdout=output, stderr=output, env=env, **flags)
    console.print(f"Hintergrundprozess: {process.pid}. Protokoll: {log}", markup=False)
    console.print("Strg+C schließt nur diese Anzeige. Beenden: Prozess im System beenden.")
    console.print("Nach dem Herunterfahren startest du Aquaticy wieder selbst.")
    try:
        code = process.wait()
    except KeyboardInterrupt:
        console.print(f"Aquaticy läuft weiter (Prozess {process.pid}).", markup=False)
        return
    if code:
        raise RuntimeError(f"Hintergrundprozess beendet (Code {code}). Protokoll: {log}")


#: 18.2.2: Erlaubte Signaturschluessel fuer Updates, im Format von git "allowed signers"
#: (``<name> ssh-ed25519 AAAA...``). Die Datei liegt im *installierten* Paket -- nie im
#: geholten Stand, den ein Angreifer mit Zugriff auf GitHub ja selbst bestimmt. Steht dort
#: ein Schluessel, wird nur ein Stand installiert, dessen letzter Commit damit signiert ist.
SIGNERS_FILE = Path(__file__).with_name("update_signers")

AUS = frozenset({"0", "aus", "off", "no", "nein", "false"})


class InstallAbgebrochen(RuntimeError):
    """Das Update brach *beim Installieren* ab -- die Installation kann unvollstaendig sein."""


def abgeschaltet() -> bool:
    """``AQUATICY_AUTO_UPDATE=0`` stellt die Pruefung ganz ab (18.2.2)."""
    return os.environ.get("AQUATICY_AUTO_UPDATE", "").strip().lower() in AUS


def signers() -> list[str]:
    """Die festen Schluessel aus :data:`SIGNERS_FILE` (ohne Kommentare und Leerzeilen)."""
    try:
        zeilen = SIGNERS_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [z.strip() for z in zeilen if z.strip() and not z.strip().startswith("#")]


def _signatur_ok(git: str, checkout: Path, env: dict[str, str]) -> bool:
    """Ist der geholte Commit mit einem der festen Schluessel signiert (SSH-Signatur)?

    Geprueft wird immer mit ``ssh-keygen`` -- nicht mit dem, was die git-Konfiguration als
    Signaturprogramm eintraegt. Fehlt ssh-keygen, gilt der Stand als nicht signiert.
    """
    keygen = shutil.which("ssh-keygen")
    if not keygen:
        return False
    try:
        ergebnis = subprocess.run(
            [git, "-C", str(checkout), "-c", "gpg.format=ssh", "-c", f"gpg.ssh.program={keygen}",
             "-c", f"gpg.ssh.allowedSignersFile={SIGNERS_FILE}", "verify-commit", "HEAD"],
            capture_output=True, timeout=30, check=False, env=env)
    except (OSError, subprocess.SubprocessError):
        return False
    return ergebnis.returncode == 0


def sparse_muster() -> list[str]:
    """19.2.4: Was diese Ausgabe aus dem Repo holt -- nie den Teil der anderen."""
    return ["/server/"] if UNTERORDNER else ["/*", "!/server/"]


def _holen(git: str, checkout: Path, env: dict[str, str]) -> None:
    """Holt den Update-Branch -- nur den eigenen Teil (Teil-Klon mit sparse checkout).

    Kennt git ``sparse-checkout --no-cone`` nicht (aelter als 2.35), wird alles ausgecheckt;
    installiert wird trotzdem nur der eigene Ordner.
    """
    subprocess.run([git, "clone", "--depth", "1", "--filter=blob:none", "--sparse",
                    "--single-branch", "--branch", BRANCH, REPOSITORY, str(checkout)],
                   capture_output=True, timeout=90, check=True, env=env)
    try:
        subprocess.run([git, "-C", str(checkout), "sparse-checkout", "set", "--no-cone",
                        *sparse_muster()], capture_output=True, timeout=90, check=True, env=env)
    except subprocess.CalledProcessError:
        subprocess.run([git, "-C", str(checkout), "sparse-checkout", "disable"],
                       capture_output=True, timeout=90, check=True, env=env)


def _frage_im_terminal(text: str) -> bool | None:
    """Ja/Nein im Terminal. None: kein Terminal (Container, Dienst, Hintergrund)."""
    if not (sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty()):
        return None
    try:
        antwort = input(f"{text} [j/N]: ").strip().lower()
    except (EOFError, OSError):
        return None
    return antwort in {"j", "ja", "y", "yes"}


def update_at_start(console: Any, frage: Callable[[str], bool | None] | None = None) -> bool:
    """Sucht beim Start nach einer neuen Fassung -- installiert sie nur nach deinem Ja.

    18.2.2: Vorher installierte Aquaticy jede neue Fassung sofort und ohne Rueckfrage. Wer an
    das GitHub-Konto kam, haette beim naechsten Start auf jeder Installation eigenen Code
    ausgefuehrt. Jetzt: Ohne Terminal nur ein Hinweis, mit Terminal eine Frage (Standard:
    nein), ``AQUATICY_AUTO_UPDATE=0`` stellt die Pruefung ab, und mit einem Schluessel in
    :data:`SIGNERS_FILE` kommt nur ein signierter Stand in Frage.
    """
    from aquaticy import VERSION_LABEL

    if os.environ.get("AQUATICY_STARTUP_CHILD") == "1" or abgeschaltet():
        return False
    git = shutil.which("git")
    if not git:
        console.print("Updateprüfung nicht möglich: Git fehlt. Aquaticy startet trotzdem.")
        return False
    # Nie nach Zugangsdaten fragen: Gibt es das Repo nicht (mehr), haette git sonst bei jedem
    # Start im Terminal nach einem Benutzernamen gefragt und bis zu 90 s gewartet.
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    root = Path(__file__).resolve().parent.parent
    # 19.2.4: Der Server liegt in server/ -- die .git-Mappe dann eine Ebene hoeher.
    if (root / ".git").exists() or (UNTERORDNER and (root.parent / ".git").exists()):
        status = subprocess.run([git, "-C", str(root), "status", "--porcelain"],
                                capture_output=True, text=True, timeout=15, check=True,
                                env=env)
        if status.stdout.strip():
            console.print("Lokale Codeänderungen vorhanden. Automatisches Update ausgelassen.")
            return False
    console.print("Prüfe Aquaticy auf Updates …")
    with tempfile.TemporaryDirectory(prefix="aquaticy-update-") as temp:
        checkout = Path(temp) / "source"
        _holen(git, checkout, env)
        quelle = checkout / UNTERORDNER if UNTERORDNER else checkout
        values: dict[str, str] = {}
        for node in ast.parse((quelle / "aquaticy/__init__.py").read_text()).body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                for target in node.targets:
                    if isinstance(target, ast.Name) and isinstance(node.value.value, str):
                        values[target.id] = node.value.value
        remote = " ".join(t for t in (values.get("__version__", ""),
                                      values.get("__codename__", ""),
                                      values.get("__stage__", "")) if t)
        if remote == VERSION_LABEL:
            console.print("Aquaticy ist aktuell.")
            return False
        local_number = tuple(int(n) for n in VERSION_LABEL.split()[0].split("."))
        remote_number = tuple(int(n) for n in str(values.get("__version__", "")).split("."))
        if remote_number < local_number:
            console.print("Die lokale Version ist neuer als der Update-Branch.")
            return False
        # Erst pruefen, dann bauen: pip fuehrt beim Installieren Code aus dem Stand aus.
        if signers() and not _signatur_ok(git, checkout, env):
            console.print(f"Aquaticy {remote} ist nicht mit deinem Schlüssel signiert (oder "
                          "ssh-keygen fehlt). Nichts installiert.", markup=False)
            return False
        antwort = (frage or _frage_im_terminal)(f"Aquaticy {remote} ist da. Jetzt installieren?")
        if antwort is None:
            console.print(f"Aquaticy {remote} ist da. Zum Installieren starte Aquaticy im "
                          "Terminal oder nutze: aquaticy update", markup=False)
            return False
        if not antwort:
            console.print("Update ausgelassen. Aquaticy startet mit der vorhandenen Version.")
            return False
        constraints = str(quelle / "constraints.txt")
        uv = shutil.which("uv")
        # Nur Aquaticy neu, die Abhaengigkeiten nur, wenn sie sich aendern. Vorher installierte
        # --force-reinstall bzw. --reinstall jedes Mal alles neu; brach das ab, blieb mehr
        # kaputt zurueck als noetig.
        if uv:
            befehle = [[uv, "pip", "install", "--python", sys.executable,
                        "--reinstall-package", "aquaticy", "-c", constraints, str(quelle)]]
        else:
            pip = [sys.executable, "-m", "pip", "install"]
            befehle = [[*pip, "--upgrade", "-c", constraints, str(quelle)]]
            if remote_number == local_number:
                befehle.append([*pip, "--force-reinstall", "--no-deps", str(quelle)])
        console.print(f"Installiere Aquaticy {remote} …", markup=False)
        for befehl in befehle:
            try:
                subprocess.run(befehl, capture_output=True, timeout=600, check=True, env=env)
            except (OSError, subprocess.SubprocessError) as exc:
                raise InstallAbgebrochen(" ".join(befehl[:4])) from exc
    return True

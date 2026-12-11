"""18.2.2: Updates nur nach deinem Ja, abschaltbar, auf Wunsch nur signiert.

Vorher holte Aquaticy bei jedem Start den Update-Branch und installierte ihn sofort mit
``--force-reinstall``: keine Rueckfrage, kein Schalter, keine Signatur. Wer an das GitHub-Konto
kam, haette beim naechsten Start auf jeder Installation eigenen Code ausgefuehrt.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from aquaticy import VERSION_LABEL, startup


class Konsole:
    def __init__(self) -> None:
        self.zeilen: list[str] = []

    def print(self, text: str, **kwargs: object) -> None:
        self.zeilen.append(str(text))

    @property
    def text(self) -> str:
        return "\n".join(self.zeilen)


def _gestellt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, version: str = "99.0.0",
              fehler_bei: str = "") -> list[tuple[list[str], dict]]:
    """git und Installation gestellt; liefert die Liste der Aufrufe."""
    monkeypatch.delenv("AQUATICY_STARTUP_CHILD", raising=False)
    monkeypatch.delenv("AQUATICY_AUTO_UPDATE", raising=False)
    monkeypatch.setattr(startup, "__file__", str(tmp_path / "pkg/startup.py"))
    monkeypatch.setattr(startup.shutil, "which", lambda name: "/bin/" + name)
    aufrufe: list[tuple[list[str], dict]] = []

    def run(args: list[str], **kwargs: object) -> SimpleNamespace:
        aufrufe.append((list(args), dict(kwargs)))
        if fehler_bei and fehler_bei in args:
            raise subprocess.TimeoutExpired(args, 600)
        if "clone" in args:
            # 19.2.4: Der Server liegt im Repo in server/ (startup.UNTERORDNER).
            ziel = Path(args[-1]) / startup.UNTERORDNER
            (ziel / "aquaticy").mkdir(parents=True)
            (ziel / "aquaticy/__init__.py").write_text(f'__version__ = "{version}"\n')
        return SimpleNamespace(stdout="", returncode=0)

    monkeypatch.setattr(startup.subprocess, "run", run)
    return aufrufe


def _installs(aufrufe: list[tuple[list[str], dict]]) -> list[list[str]]:
    return [a for a, _ in aufrufe if "install" in a]


def test_without_a_terminal_nothing_is_installed(tmp_path, monkeypatch) -> None:
    aufrufe = _gestellt(tmp_path, monkeypatch)
    konsole = Konsole()
    assert startup.update_at_start(konsole, frage=lambda text: None) is False
    assert not _installs(aufrufe)
    assert "aquaticy update" in konsole.text


def test_no_means_no(tmp_path, monkeypatch) -> None:
    aufrufe = _gestellt(tmp_path, monkeypatch)
    gefragt: list[str] = []
    assert startup.update_at_start(Konsole(), frage=lambda text: gefragt.append(text) or False
                                   ) is False
    assert not _installs(aufrufe) and "99.0.0" in gefragt[0]


def test_the_terminal_question_defaults_to_no(monkeypatch) -> None:
    class Tty:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(startup.sys, "stdin", Tty())
    monkeypatch.setattr(startup.sys, "stdout", Tty())
    monkeypatch.setattr("builtins.input", lambda text: "")
    assert startup._frage_im_terminal("Installieren?") is False
    monkeypatch.setattr("builtins.input", lambda text: "j")
    assert startup._frage_im_terminal("Installieren?") is True


@pytest.mark.parametrize("wert", ["0", "aus", "off", "false"])
def test_the_switch_turns_the_check_off_completely(tmp_path, monkeypatch, wert) -> None:
    aufrufe = _gestellt(tmp_path, monkeypatch)
    monkeypatch.setenv("AQUATICY_AUTO_UPDATE", wert)
    assert startup.update_at_start(Konsole(), frage=lambda text: True) is False
    assert aufrufe == [], "nicht einmal geklont"


def test_git_never_asks_for_a_password(tmp_path, monkeypatch) -> None:
    """Gab es das Repo nicht, fragte git bei jedem Start im Terminal nach einem Benutzernamen."""
    aufrufe = _gestellt(tmp_path, monkeypatch)
    startup.update_at_start(Konsole(), frage=lambda text: False)
    klon = next(kw for a, kw in aufrufe if "clone" in a)
    assert klon["env"]["GIT_TERMINAL_PROMPT"] == "0"


def test_only_aquaticy_is_reinstalled(tmp_path, monkeypatch) -> None:
    aufrufe = _gestellt(tmp_path, monkeypatch)
    assert startup.update_at_start(Konsole(), frage=lambda text: True) is True
    (uv,) = _installs(aufrufe)
    assert "--reinstall" not in uv and uv[uv.index("--reinstall-package") + 1] == "aquaticy"


def test_pip_upgrades_without_force_reinstalling_everything(tmp_path, monkeypatch) -> None:
    aufrufe = _gestellt(tmp_path, monkeypatch)
    monkeypatch.setattr(startup.shutil, "which",
                        lambda name: None if name == "uv" else "/bin/" + name)
    assert startup.update_at_start(Konsole(), frage=lambda text: True) is True
    (pip,) = _installs(aufrufe)
    assert "--force-reinstall" not in pip and "--upgrade" in pip and "-c" in pip


def test_an_aborted_install_is_reported_honestly(tmp_path, monkeypatch) -> None:
    """Vorher hiess es "startet mit der vorhandenen Version" -- auch wenn pip mitten im
    Installieren abbrach und die vorhandene Version gar nicht mehr ganz da war."""
    _gestellt(tmp_path, monkeypatch, fehler_bei="install")
    with pytest.raises(startup.InstallAbgebrochen):
        startup.update_at_start(Konsole(), frage=lambda text: True)


def test_the_cli_says_the_install_may_be_incomplete(monkeypatch) -> None:
    from typer.testing import CliRunner

    from aquaticy import cli

    def abbruch(console: object, frage: object = None) -> bool:
        raise startup.InstallAbgebrochen("uv pip install")

    monkeypatch.delenv("AQUATICY_AUTO_UPDATE", raising=False)
    monkeypatch.setattr(startup, "update_at_start", abbruch)
    ergebnis = CliRunner().invoke(cli.app, ["update", "--yes"])
    assert ergebnis.exit_code == 1
    assert "brach beim Installieren ab" in ergebnis.output
    assert "vorhandenen Version" not in ergebnis.output
    assert "update" in cli.COMMANDS, "sonst landet `aquaticy update` als Frage im Chat"


def test_the_signers_come_from_the_installed_package() -> None:
    assert startup.SIGNERS_FILE.parent == Path(startup.__file__).parent
    assert startup.SIGNERS_FILE.is_file()


def test_the_update_source_matches_the_readme() -> None:
    """Die Quelle bleibt, wie die README sie nennt. Gibt es das Repo (noch) nicht, haelt
    GIT_TERMINAL_PROMPT=0 den Start nicht mehr mit einer Frage auf.

    19.2.4: Beide Ausgaben liegen in Aquaticy-Ai, der Server in server/ (vorher ein eigenes
    Repo Aquaticy-Server).
    """
    assert startup.REPOSITORY == "https://github.com/Evodragon976/Aquaticy-Ai.git"
    erwartet = "server" if "Server" in VERSION_LABEL else ""
    assert erwartet == startup.UNTERORDNER


# -- echte Signaturpruefung mit git und ssh-keygen ------------------------------------------

def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.mark.skipif(not (shutil.which("git") and shutil.which("ssh-keygen")),
                    reason="git oder ssh-keygen fehlt")
@pytest.mark.parametrize("signiert", ["richtig", "fremd", "gar nicht"])
def test_only_a_commit_signed_with_the_pinned_key_is_installed(tmp_path, monkeypatch,
                                                              signiert) -> None:
    schluessel = {}
    for name in ("eigen", "fremd"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name,
                        "-f", str(tmp_path / name)], check=True, capture_output=True)
        schluessel[name] = (tmp_path / f"{name}.pub").read_text().strip()
    quelle = tmp_path / "quelle"
    (quelle / startup.UNTERORDNER / "aquaticy").mkdir(parents=True)
    (quelle / startup.UNTERORDNER / "aquaticy/__init__.py").write_text(
        '__version__ = "99.0.0"\n')
    _git("init", "-q", "-b", startup.BRANCH, cwd=quelle)
    _git("add", ".", cwd=quelle)
    # Eigene git-Konfiguration der Umgebung (Signaturprogramm, commit.gpgsign) gilt hier nicht.
    commit = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
              "commit", "-q", "-m", "x"]
    if signiert != "gar nicht":
        key = tmp_path / ("eigen" if signiert == "richtig" else "fremd")
        commit = ["-c", "gpg.format=ssh", "-c", "gpg.ssh.program=ssh-keygen",
                  "-c", f"user.signingkey={key}", *commit, "-S"]
    _git(*commit, cwd=quelle)

    signers = tmp_path / "update_signers"
    signers.write_text(f"# fest\nt@example.com {schluessel['eigen']}\n")
    monkeypatch.setattr(startup, "SIGNERS_FILE", signers)
    monkeypatch.setattr(startup, "REPOSITORY", str(quelle))
    monkeypatch.setattr(startup, "__file__", str(tmp_path / "pkg/startup.py"))
    monkeypatch.delenv("AQUATICY_STARTUP_CHILD", raising=False)
    monkeypatch.delenv("AQUATICY_AUTO_UPDATE", raising=False)
    echt = subprocess.run
    installiert: list[list[str]] = []

    def run(args: list[str], **kwargs: object):
        if "install" in args:
            installiert.append(list(args))
            return SimpleNamespace(stdout="", returncode=0)
        return echt(args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(startup.subprocess, "run", run)
    konsole = Konsole()
    ergebnis = startup.update_at_start(konsole, frage=lambda text: True)
    assert ergebnis is (signiert == "richtig"), konsole.text
    assert bool(installiert) is (signiert == "richtig")
    if signiert != "richtig":
        assert "nicht mit deinem Schlüssel signiert" in konsole.text


# -- Umzug: beide Ausgaben in einem Repo, jede holt nur ihren Teil --------------------------------


@pytest.mark.skipif(not shutil.which("git"), reason="git fehlt")
def test_the_update_fetches_and_installs_only_its_own_edition(tmp_path, monkeypatch) -> None:
    import subprocess
    from types import SimpleNamespace

    from aquaticy import startup

    quelle = tmp_path / "quelle"
    for unter, version in (("", "98.0.0"), ("server", "99.0.0")):
        (quelle / unter / "aquaticy").mkdir(parents=True)
        (quelle / unter / "aquaticy/__init__.py").write_text(f'__version__ = "{version}"\n')
        (quelle / unter / "constraints.txt").write_text("")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
           "-c", "commit.gpgsign=false"]
    subprocess.run([*git, "init", "-q", "-b", startup.BRANCH], cwd=quelle, check=True)
    subprocess.run([*git, "add", "."], cwd=quelle, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "beide"], cwd=quelle, check=True)
    keine = tmp_path / "update_signers"
    keine.write_text("# keine\n")
    monkeypatch.setattr(startup, "SIGNERS_FILE", keine)
    monkeypatch.setattr(startup, "REPOSITORY", quelle.as_uri())
    monkeypatch.setattr(startup, "__file__", str(tmp_path / "pkg/startup.py"))
    monkeypatch.delenv("AQUATICY_STARTUP_CHILD", raising=False)
    monkeypatch.delenv("AQUATICY_AUTO_UPDATE", raising=False)
    echt = subprocess.run
    gesehen: dict[str, object] = {}

    def run(args, **kwargs):
        if "install" in args:
            ziel = Path(args[-1])
            gesehen["ziel"] = ziel
            gesehen["inhalt"] = sorted(p.name for p in ziel.parent.iterdir())
            gesehen["klon"] = sorted(p.name for p in (
                ziel.parent if startup.UNTERORDNER else ziel).iterdir())
            return SimpleNamespace(stdout="", returncode=0)
        return echt(args, **kwargs)

    monkeypatch.setattr(startup.subprocess, "run", run)
    gefragt: list[str] = []
    assert startup.update_at_start(Konsole(), frage=lambda t: gefragt.append(t) or True)
    ziel = gesehen["ziel"]
    assert isinstance(ziel, Path)
    if startup.UNTERORDNER:
        assert ziel.name == "server" and "99.0.0" in gefragt[0]
        assert gesehen["klon"] == [".git", "server"], "nur der Server-Teil geholt"
    else:
        assert ziel.name == "source" and "98.0.0" in gefragt[0]
        assert "server" not in gesehen["klon"], "der Server-Teil bleibt draussen"
        assert "aquaticy" in gesehen["klon"]

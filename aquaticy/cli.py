"""Kommandozeile von aquaticy: Chat-Loop, Slash-Befehle, Setup."""

from __future__ import annotations

import contextlib
import difflib
import errno
import os
import platform
import re
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from aquaticy import VERSION_LABEL
from aquaticy import zeit as deutsche_zeit
from aquaticy.cache import Cache
from aquaticy.config import (
    DEFAULT_ENV_PATH,
    SEARCH_BACKEND_KEYS,
    Settings,
    api_key_name_for,
    find_env_file,
    get_settings,
    load_env,
    model_problem,
    reset_settings_cache,
    write_env_file,
)
from aquaticy.probe import check_llm, check_search
from aquaticy.search import OPEN_ENGINES

app = typer.Typer(
    add_completion=False,
    no_args_is_help=False,
    help="aquaticy – Aquaticy AI, der Rechercheagent für die Kommandozeile.",
    context_settings={"help_option_names": ["-h", "--help"]},
)
console = Console()


MODEL_PRESETS: list[tuple[str, str]] = [
    ("mistral/mistral-large-latest", "Mistral Large – schnell, Server in der EU"),
    ("nvidia_nim/nvidia/llama-3.3-nemotron-super-49b-v1.5",
     "NVIDIA NIM – Nemotron, großzügiges Freikontingent"),
    ("ollama_chat/qwen2.5:7b", "Lokal via Ollama – kein API-Key nötig"),
]


LOCAL_CHOICE = 3


TOOL_CALL_WARNING = (
    "Das Modell muss Tool-Calling (Function Calling) beherrschen – sonst kann "
    "der Agent weder suchen noch Seiten lesen."
)


_probe_llm = check_llm
_probe_search = check_search


@app.command("setup")
def setup_command(
    env_file: Path | None = typer.Option(
        None, "--env-file", help="Zieldatei für die .env (Default: ~/.config/aquaticy/.env)."
    ),
    no_probe: bool = typer.Option(False, "--no-probe", help="Keine Testanfragen schicken."),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Lokale Installation und Modellauswahl vorab bestätigen."
    ),
    ollama: bool = typer.Option(
        True, "--ollama/--no-ollama", help="Ollama bei Bedarf installieren und starten."
    ),
    voice: bool = typer.Option(False, "--voice", help="Lokale Sprachnachrichten einrichten."),
    secure_pro: bool = typer.Option(False, "--secure-pro", help="Secure Pro einrichten."),
) -> None:
    """Ersteinrichtung: Modell, Schlüssel und auf Wunsch eine eigene Domain."""
    load_env()
    target = env_file or find_env_file() or DEFAULT_ENV_PATH
    console.print(
        Panel.fit(
            "[bold]aquaticy setup[/bold]\n"
            f"Konfiguration wird geschrieben nach: [cyan]{target}[/cyan]",
            border_style="cyan",
        )
    )
    ollama_ready = False
    if ollama:
        ollama_ready = _ensure_ollama(assume_yes=yes)
        if not ollama_ready:
            console.print("[yellow]Ollama-Einrichtung nicht abgeschlossen. "
                          "Für reinen Cloudbetrieb: aquaticy setup --no-ollama.[/yellow]")
            raise typer.Exit(code=1)

    console.print("\n[bold]1. LLM-Anbieter[/bold]")
    local_api_base = ""
    table = Table(show_header=False, box=None, pad_edge=False)
    for index, (model_id, label) in enumerate(MODEL_PRESETS, start=1):
        table.add_row(f"  [cyan]{index}[/cyan]", f"[bold]{model_id}[/bold]", label)
    table.add_row("  [cyan]0[/cyan]", "[bold]eigenes Modell[/bold]", "beliebige LiteLLM-Modell-ID")
    console.print(table)

    choice = typer.prompt("Auswahl", default="1")
    if choice.strip() == "0":
        console.print(f"  [dim]{TOOL_CALL_WARNING}[/dim]")
        model = typer.prompt(
            "Modell-ID im LiteLLM-Format, z.B. nvidia_nim/nvidia/llama-3.3-nemotron-super-49b-v1.5"
        )
    elif choice.strip() == str(LOCAL_CHOICE):
        local_id = _run_local_setup(assume_yes=yes, ollama_ready=ollama_ready)
        if not local_id:
            console.print("[yellow]Lokale Einrichtung abgebrochen.[/yellow]")
            raise typer.Exit(code=1)

        model = local_id
        local_api_base = _ollama_basis()
    else:
        # 19.0.1: "0" oder "-1" waehlte per negativem Index stillschweigend ein anderes Modell.
        wahl = choice.strip()
        nummer = int(wahl) if wahl.isascii() and wahl.isdigit() else 0
        model = MODEL_PRESETS[nummer - 1][0] if 1 <= nummer <= len(MODEL_PRESETS) \
            else MODEL_PRESETS[0][0]
    from aquaticy.web import fix_model_id

    corrected = fix_model_id(model)
    if corrected != model:
        console.print(f"  [dim]Anbieter-Kürzel ergänzt: {_roh(model)} -> {_roh(corrected)}[/dim]")
        model = corrected
    console.print(f"  Modell: [bold cyan]{model}[/bold cyan]")
    model_issue = model_problem(model)
    if model_issue:
        console.print(f"  [yellow]{model_issue}[/yellow]")

    key_name = api_key_name_for(model)
    api_key = ""
    api_base = local_api_base
    if local_api_base:
        console.print("  [dim]Läuft lokal – kein API-Key nötig.[/dim]")
    elif key_name:
        current = os.environ.get(key_name, "")
        api_key = current
        console.print("  [dim]Den Schlüssel verknüpfst du in der Weboberfläche "
                      "(aquaticy web) unter Add-ons → "
                      f"{'Mistral' if key_name == 'MISTRAL_API_KEY' else 'NVIDIA NIM'}."
                      + (" Einer ist schon da." if current else "") + "[/dim]")
    else:
        console.print("  [dim]Dieses Modell braucht keinen API-Key.[/dim]")
        default_base = "http://localhost:11434" if model.startswith("ollama") else ""
        api_base = typer.prompt(
            "API-Basis-URL (leer lassen für Default)", default=default_base
        ).strip()

    console.print("\n[bold]2. Suchmaschine[/bold]")
    console.print(
        "  [cyan]1[/cyan] offene Metasuche  [green]kein Key[/green] "
        f"[dim]({', '.join(OPEN_ENGINES[:4])} ...)[/dim]"
    )
    console.print(
        "  [cyan]2[/cyan] SearXNG           [green]kein Key[/green] "
        "[dim]eigene oder fremde Instanz[/dim]"
    )
    console.print(
        "  [cyan]3[/cyan] Brave Search      [dim]BRAVE_API_KEY, https://brave.com/search/api/[/dim]"
    )
    console.print(
        "  [cyan]4[/cyan] Tavily            [dim]TAVILY_API_KEY, https://tavily.com/[/dim]"
    )
    backend_choice = typer.prompt("Auswahl", default="1").strip()
    backend = {"1": "duckduckgo", "2": "searxng", "3": "brave", "4": "tavily"}.get(
        backend_choice, "duckduckgo"
    )

    backend_key_name = SEARCH_BACKEND_KEYS.get(backend, "")
    backend_key = ""
    engines = ""
    searxng_url = ""

    if backend == "duckduckgo":
        console.print("  [dim]Mischt die Treffer mehrerer offener Suchmaschinen.[/dim]")
        engines = typer.prompt(
            f"  Engines einschränken? ({', '.join(OPEN_ENGINES)}) – leer = alle",
            default="",
        ).strip()
    elif backend == "searxng":
        console.print(
            "  [dim]SearXNG ist eine freie Metasuchmaschine zum Selberhosten:[/dim]\n"
            "  [dim]  docker run -d -p 8080:8080 searxng/searxng[/dim]\n"
            "  [dim]In der settings.yml muss unter `search.formats` der Eintrag "
            "`json` stehen.[/dim]"
        )
        searxng_url = typer.prompt(
            "  Adresse der Instanz", default=os.environ.get("AQUATICY_SEARXNG_URL", "")
            or "http://localhost:8080"
        ).strip()
    elif backend_key_name:
        current = os.environ.get(backend_key_name, "")
        console.print(f"  [dim]Wo bekomme ich den? {_key_hint(backend_key_name)}[/dim]")
        backend_key = typer.prompt(
            backend_key_name, default=current, hide_input=not current
        ).strip()

    # Die Agenten (Fragen aufteilen) sind ab 14.1.3 Luna immer an. Ausschalten geht in der
    # Weboberflaeche unter Einstellungen -> Helfer & Grenzen.
    console.print("\n[bold]3. Voreinstellungen[/bold]")
    location = typer.prompt("Standard-Ort (optional, z.B. Mönchengladbach)", default="").strip()
    lang = typer.prompt("Sprache (ISO-Code)", default="de").strip() or "de"
    country = typer.prompt("Land (ISO-Code)", default="de").strip() or "de"

    console.print("\n[bold]4. Eigene Website[/bold] [dim](optional)[/dim]")
    website_values = _ask_website(no_probe=no_probe)

    if not no_probe:
        console.print("\n[bold]5. Verbindungstest[/bold]")
        if api_key:
            os.environ[key_name] = api_key
        if backend_key:
            os.environ[backend_key_name] = backend_key

        if key_name and not api_key:
            llm_ok, llm_msg = True, "noch kein Schlüssel — erst unter Add-ons verknüpfen"
            console.print(f"  [yellow]--[/yellow]  LLM: {llm_msg}")
        else:
            with console.status("  Teste LLM ..."):
                llm_ok, llm_msg = _probe_llm(model, api_key, api_base)
            console.print(f"  {'[green]OK[/green]' if llm_ok else '[red]FEHLER[/red]'}  "
                          f"LLM: {llm_msg}")

        with console.status("  Teste Suche ..."):
            search_ok, search_msg = _probe_search(backend, backend_key, engines, searxng_url)
        marker = "[green]OK[/green]" if search_ok else "[red]FEHLER[/red]"
        console.print(f"  {marker}  Suche: {search_msg}")

        if not (llm_ok and search_ok):
            console.print(
                "\n[yellow]Ein Test ist fehlgeschlagen.[/yellow] Gespeichert wird trotzdem. "
                "Ändern: [bold]aquaticy setup[/bold]."
            )

    values: dict[str, str] = {
        "AQUATICY_MODEL": model,
        "AQUATICY_SEARCH_BACKEND": backend,
        "AQUATICY_LOCATION": location,
        "AQUATICY_LANG": lang,
        "AQUATICY_COUNTRY": country,
    }
    if backend_key_name and backend_key:
        values[backend_key_name] = backend_key
    if engines:
        values["AQUATICY_SEARCH_ENGINES"] = engines
    if searxng_url:
        values["AQUATICY_SEARXNG_URL"] = searxng_url
    if api_base:
        values["AQUATICY_API_BASE"] = api_base
    values.update(website_values)
    run_background = False if yes else typer.confirm(
        "Soll die Weboberfläche im Hintergrund über Heimnetz und Tailscale erreichbar bleiben?",
        default=False)
    values["AQUATICY_BACKGROUND"] = "true" if run_background else "false"

    written = write_env_file(values, target)
    load_env(written, override=True)
    reset_settings_cache()
    if voice is True:
        _setup_voice(assume_yes=yes)
    if secure_pro is True:
        _setup_secure_pro()
    if not (voice or secure_pro):
        console.print("[dim]Später: aquaticy voice (Sprache), aquaticy secure-pro "
                      "(Netzschutz).[/dim]")
    console.print(
        Panel.fit(
            f"Gespeichert in [cyan]{written}[/cyan]\n\n"
            "Jetzt loslegen:\n"
            '  [bold]aquaticy[/bold]                     Chat starten\n'
            '  [bold]aquaticy web[/bold]                 Oberfläche im Browser\n'
            '  [bold]aquaticy "deine Frage"[/bold]       einmalige Recherche',
            title="fertig",
            border_style="green",
        )
    )

    _einzelkonto_einrichten(get_settings())
    _vm_beim_start(get_settings())
    _messenger_beim_start(get_settings())
    _unsloth_beim_start(get_settings())
    if run_background:
        web_command(port=8765, host="", lan=True, open_browser=True, token="", background=True)


def _paket_befehl(pakete: list[str]) -> tuple[list[str], str]:
    """20.1.0: Befehl zum Installieren von Programmen -- apt-get (mit sudo) oder Homebrew.

    Gibt (Befehl, "") zurueck oder ([], Hinweis), wenn sich nichts anbieten laesst. Homebrew
    laeuft nie mit sudo (es verweigert das selbst) und ist der Weg auf dem Mac.
    """
    import shutil

    root = hasattr(os, "geteuid") and os.geteuid() == 0
    apt = shutil.which("apt-get")
    brew = shutil.which("brew")
    if apt and not (platform.system() == "Darwin" and brew):
        if not root and not shutil.which("sudo"):
            return [], f"Installiere {' und '.join(pakete)} als Administrator."
        return [*([] if root else ["sudo"]), apt, "install", "-y", *pakete], ""
    if brew and not root:
        return [brew, "install", *pakete], ""
    if platform.system() == "Darwin":
        return [], (f"Installiere {' und '.join(pakete)} mit Homebrew (https://brew.sh): "
                    f"brew install {' '.join(pakete)}")
    return [], f"Installiere {' und '.join(pakete)} und starte erneut."


def _setup_voice(*, assume_yes: bool = False) -> None:
    import importlib.util
    import shutil

    from aquaticy import voice

    console.print("Sprache bleibt lokal. Das Whisper-Modell wird einmalig heruntergeladen.")
    console.print("Sprachnachrichten: höchstens 90 Sekunden, nur freigegebene Einzelchats.")
    if not (assume_yes or typer.confirm("Lokale Sprachverarbeitung einrichten?", default=False)):
        return
    missing = [name for name in ("ffmpeg", "espeak-ng") if not shutil.which(name)]
    if missing:
        command, hinweis = _paket_befehl(["ffmpeg", "espeak-ng"])
        if not command:
            raise typer.BadParameter(hinweis)
        console.print("Installationsbefehl: " + " ".join(command), markup=False)
        if not (assume_yes or typer.confirm("Programme installieren?", default=False)):
            return
        subprocess.run(command, check=True)
    if importlib.util.find_spec("faster_whisper") is None:
        uv = shutil.which("uv")
        command = ([uv, "pip", "install", "--python", sys.executable] if uv else
                   [sys.executable, "-m", "pip", "install"])
        subprocess.run([*command, "faster-whisper>=1.2,<2", "numpy>=1.24,<2.4", "av>=18,<19"],
                       check=True, timeout=600)
    voice.configure(get_settings().data_dir, True)
    console.print("Sprachnachrichten sind an. Verbinde WhatsApp/Signal und aktiviere die Brücke.")


def _setup_secure_pro() -> None:
    from aquaticy import lan, secure_pro

    console.print("Secure Pro prüft dein freigegebenes Heimnetz, ab Werk alle 15 Minuten.")
    console.print("Es meldet Malware-Zeichen, Angriffe und riskante Dienste. Es nutzt keine "
                  "Lücken aus.")
    subnet = typer.prompt("Eigenes Netz (CIDR)", default=lan.own_subnet() or "192.168.1.0/24")
    if not typer.confirm("Gehört dir dieses Netz oder darfst du es ausdrücklich prüfen?",
                         default=False):
        return
    folder = typer.prompt("Lokaler Ordner für ClamAV (leer: keine Dateiprüfung)", default="")
    try:
        secure_pro.configure(get_settings().data_dir, subnet, folder)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    _install_nmap()
    console.print("Secure Pro ist an. Wichtiges steht im Secure-Pro-Chat und kommt per "
                  "WhatsApp/Signal.")
    console.print("Zeitplan, Paketprüfung, nmap, VM und Aufgaben: Einstellungen → Zuhause & "
                  "Netz → Secure Pro.")
    console.print("Läuft die Weboberfläche schon, starte sie neu.")


def _install_nmap(*, assume_yes: bool = False) -> bool:
    """Bietet nmap fuer die Schwachstellenpruefung von Secure Pro an (14.1.3 Terra)."""
    import shutil

    if shutil.which("nmap"):
        console.print("nmap ist da. Schalte es unter Einstellungen → Zuhause & Netz → Secure Pro "
                      "ein.")
        return True
    command, hinweis = _paket_befehl(["nmap"])
    if not command:
        console.print("nmap fehlt. " + hinweis, markup=False)
        return False
    console.print("Installationsbefehl: " + " ".join(command), markup=False)
    if not (assume_yes or typer.confirm("nmap für die Schwachstellenprüfung installieren?",
                                        default=False)):
        return False
    try:
        subprocess.run(command, check=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as exc:
        console.print(f"[red]nmap ließ sich nicht installieren:[/red] {exc}", markup=False)
        return False
    return shutil.which("nmap") is not None


@app.command("voice")
def voice_command(disable: bool = typer.Option(False, "--disable", help="Sprache ausschalten.")):
    """Lokale Sprachnachrichten einrichten oder ausschalten."""
    from aquaticy import voice

    if disable:
        voice.configure(get_settings().data_dir, False)
        console.print("Sprachnachrichten sind aus.")  # 18.1.2: vorher ohne Rueckmeldung
    else:
        _setup_voice()


@app.command("secure-pro")
def secure_pro_command(disable: bool = typer.Option(False, "--disable", help="Überwachung aus.")):
    """Defensive Netzueberwachung fuer den eigenen Rechner einrichten."""
    if disable:
        path = get_settings().data_dir / "secure-pro.json"
        path.unlink(missing_ok=True)
        (get_settings().data_dir / "secure-pro-log.json").unlink(missing_ok=True)
        console.print("Secure Pro ist aus.")
    else:
        _setup_secure_pro()


def _einzelkonto_store(settings: Any) -> Any:
    from aquaticy.auth import AuthStore, pro_code_for, ultra_code_for

    ordner = Path(settings.data_dir)
    return AuthStore(ordner, pro_code_for(ordner), ultra_code_for(ordner), single=True)


def _konto_abfragen(store: Any, vorschlag: str = "") -> Any:
    """Fragt Nutzername und Passwort ab und speichert sie. Returns: das Konto oder None."""
    for _ in range(3):
        name = typer.prompt("  Nutzername", default=vorschlag or None).strip()
        passwort = typer.prompt("  Passwort (mindestens 12 Zeichen)", hide_input=True,
                                confirmation_prompt="  Passwort noch einmal")
        try:
            return store.reset_owner(name, passwort)
        except ValueError as exc:
            console.print(f"  [red]{exc}[/red]")
    return None


def _einzelkonto_einrichten(settings: Any) -> None:
    """Nach dem Setup: Gibt es das eine Konto? Sonst jetzt anlegen.

    Nur mit einem Menschen am Terminal. Sonst steht da, wie es geht: ``aquaticy account``
    oder beim ersten Öffnen im Browser mit dem Einrichtungscode.
    """
    try:
        store = _einzelkonto_store(settings)
        eins = store.ensure_owner_ultra()
    except Exception as exc:  # pragma: no cover - kaputte Datenbank: das Setup bleibt gültig
        console.print(f"[yellow]Konto:[/yellow] {type(exc).__name__}: {exc}")
        return
    if eins is not None:
        console.print(f"[green]Konto:[/green] {eins.username} (Ultra). "
                      "Neues Passwort: [bold]aquaticy account[/bold]")
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        console.print("[yellow]Konto:[/yellow] noch keins. Leg es mit "
                      "[bold]aquaticy account[/bold] an – oder beim ersten Öffnen im Browser "
                      "mit dem Einrichtungscode aus dem Terminal.")
        return
    console.print("\n[bold]Dein Konto[/bold]")
    konto = _konto_abfragen(store)
    if konto is not None:
        console.print(f"[green]Konto angelegt:[/green] {konto.username} (Ultra)")


@app.command("account")
def account_command(
    use: str = typer.Option("", "--use", help="Ein vorhandenes Konto wird das eine Konto "
                            "(Name oder E-Mail; Konten aus Fassungen vor 18.0.0)."),
) -> None:
    """Das eine Konto: anlegen oder Nutzername und Passwort neu setzen."""
    load_env()
    settings = get_settings()
    store = _einzelkonto_store(settings)
    if use.strip():
        try:
            gewaehlt = store.choose_owner(use)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from None
        console.print(f"[green]Das eine Konto ist jetzt:[/green] {gewaehlt.username} (Ultra)")
        return
    eins = store.owner()
    if eins is None:
        console.print("Noch kein Konto. Leg es jetzt an – es hat alle Rechte (Ultra).")
    else:
        console.print(f"Konto: [bold]{eins.username}[/bold]. Neues Passwort setzen – danach "
                      "sind alle Geräte abgemeldet.")
    konto = _konto_abfragen(store, eins.username if eins is not None else "")
    if konto is None:
        raise typer.Exit(code=1)
    console.print(f"[green]Gespeichert:[/green] {konto.username} (Ultra)")

def _ask_website(*, no_probe: bool = False) -> dict[str, str]:
    """Fragt nach Domain und Cloudflare-Token und richtet alles ein.

    Returns: die Werte für die ``.env`` – leer, wenn keine Domain gewünscht ist.
    """
    from aquaticy import website as website_mod

    console.print("  [dim]Mit eigener Domain ist Aquaticy auch im Internet erreichbar. Die Domain "
                  "muss bei Cloudflare liegen.[/dim]")
    jetzt = os.environ.get(website_mod.DOMAIN_ENV, "")
    while True:
        roh = typer.prompt("  Domain (leer = keine)", default=jetzt, show_default=bool(jetzt))
        if not roh.strip():
            return {}
        try:
            domain = website_mod.clean_domain(roh)
            break
        except website_mod.WebsiteError as exc:
            console.print(f"  [red]{exc}[/red]")
    console.print(
        "  [dim]Leg bei Cloudflare ein API-Token an: dash.cloudflare.com/profile/api-tokens\n"
        "  Rechte: " + ", ".join(website_mod.TOKEN_RIGHTS) + "[/dim]"
    )
    alt = os.environ.get(website_mod.TOKEN_ENV, "")
    while True:
        token = typer.prompt("  Cloudflare-Token", default=alt, hide_input=True,
                             show_default=False).strip()
        try:
            website_mod.clean_token(token)
            break
        except website_mod.WebsiteError as exc:
            console.print(f"  [red]{exc}[/red]")

    email = os.environ.get(website_mod.EMAIL_ENV, "").strip()
    werte = {website_mod.DOMAIN_ENV: domain, website_mod.TOKEN_ENV: token}
    if not no_probe:
        _set_up_website(website_mod.SiteConfig(domain=domain, token=token, email=email))
    return werte


def _set_up_website(config: object) -> bool:
    """Tunnel, Domain und Zertifikat einrichten – mit Fortschritt im Terminal."""
    from aquaticy import website as website_mod

    assert isinstance(config, website_mod.SiteConfig)
    data_dir = get_settings().data_dir
    console.print("  [dim]Mit dem Zertifikat stimmst du den Bedingungen von Let's Encrypt zu: "
                  "letsencrypt.org/repository[/dim]")
    try:
        with console.status("  Richte die Website ein …") as anzeige:
            zustand = website_mod.provision(
                config, data_dir, config.public_port,
                progress=lambda text: anzeige.update(f"  {text}"))
            anzeige.update("  Hole das Zertifikat von Let's Encrypt …")
            ablauf = website_mod.obtain_certificate(config, data_dir, zustand.zone_id)
    except website_mod.WebsiteError as exc:
        console.print(f"  [red]Nicht geklappt:[/red] {exc}")
        console.print("  [dim]Gespeichert wird trotzdem. `aquaticy web` versucht es beim Start "
                      "noch einmal, `aquaticy website setup` fragt neu.[/dim]")
        return False
    console.print(f"  [green]OK[/green]  https://{config.domain}/ "
                  f"[dim](Zertifikat bis {ablauf:%d.%m.%Y})[/dim]")
    return True


def _roh(text: object) -> str:
    """18.1.2: Fremder Text (Webseite, Modell, Geraet im Netz) fuer ``console.print``.

    Kein Rich-Markup, keine Steuerzeichen. Vorher brach ``aquaticy fetch`` an einem "[/bold]"
    im Seitentext ab (MarkupError), und "[link=...]" legte einen fremden Link ins Terminal.
    """
    from rich.markup import escape

    from aquaticy.render import ohne_steuerzeichen

    return escape(ohne_steuerzeichen(str(text if text is not None else "")))


def _roh_text(text: object) -> str:
    """Wie :func:`_roh`, aber fuer ``Text(...)``, das ohnehin kein Markup liest."""
    from aquaticy.render import ohne_steuerzeichen

    return ohne_steuerzeichen(str(text if text is not None else ""))


def _key_hint(key_name: str) -> str:
    return {
        "BRAVE_API_KEY": "https://brave.com/search/api/",
        "TAVILY_API_KEY": "https://app.tavily.com/home",
    }.get(key_name, "siehe Doku des Anbieters")


@app.command("config")
def config_command() -> None:
    """Zeigt die aktive Konfiguration und meldet fehlende Angaben."""
    settings = get_settings()
    table = Table(title="aquaticy-Konfiguration", show_header=False, title_justify="left")
    table.add_column(style="cyan", no_wrap=True)
    table.add_column()
    table.add_row(".env", str(settings.env_path or "(keine gefunden)"))
    table.add_row("Modell", settings.model)
    table.add_row("Vision-Modell", settings.effective_vision_model)
    table.add_row(
        "Suchmaschine",
        settings.search_backend
        + (f" ({settings.search_engines})" if settings.search_engines else "")
        + (f" @ {settings.searxng_url}" if settings.searxng_url else ""),
    )
    table.add_row("Ort", settings.location or "(keiner)")
    table.add_row("Sprache / Land", f"{settings.lang} / {settings.country}")
    table.add_row("Max. Tool-Calls", str(settings.max_tool_calls))
    table.add_row("Cache-TTL", f"{settings.cache_ttl_hours} h")
    table.add_row("Datenverzeichnis", str(settings.data_dir))
    key_name = settings.api_key_name
    if key_name:
        key = settings.api_key
        table.add_row(key_name, f"gesetzt (...{key[-4:]})" if key else "[red]fehlt[/red]")
    console.print(table)

    cache = Cache(settings.db_path, settings.cache_ttl_hours)
    stats = cache.stats()
    if stats:
        console.print(
            "Cache: " + ", ".join(f"{kind}={count}" for kind, count in sorted(stats.items()))
        )

    problems = settings.missing_requirements()
    if problems:
        console.print("\n[yellow]Fehlende Angaben:[/yellow]")
        for problem in problems:
            console.print(f"  - {problem}")
        console.print("Behebe sie mit [bold]aquaticy setup[/bold].")
    else:
        console.print("\n[green]Konfiguration vollständig.[/green]")


@app.command("search")
def search_command(
    query: str = typer.Argument(..., help="Die Suchanfrage."),
    count: int = typer.Option(8, "--count", "-n", min=1, help="Anzahl Treffer."),
    country: str = typer.Option("", "--country", help="ISO-Ländercode, z.B. de."),
    lang: str = typer.Option("", "--lang", help="ISO-Sprachcode, z.B. de."),
    no_cache: bool = typer.Option(False, "--no-cache", help="Cache umgehen."),
) -> None:
    """Führt `web_search` einmal direkt aus – zum Testen ohne LLM."""
    from aquaticy.tools import Toolbox

    settings = get_settings()
    cache = None if no_cache else Cache(settings.db_path, settings.cache_ttl_hours)
    box = Toolbox(settings, cache=cache)
    try:
        payload = box.web_search(query, count=count, country=country, lang=lang)
    finally:
        box.close()

    if payload.get("error"):
        console.print(f"[red]Fehler:[/red] {_roh(payload['error'])}")
        raise typer.Exit(code=1)

    results = payload["results"]
    console.print(
        f"[dim]{len(results)} Treffer für[/dim] [bold]{_roh(query)}[/bold] "
        f"[dim]({payload['country']}/{payload['lang']})[/dim]\n"
    )
    for item in results:
        console.print(f"[cyan]{item['rank']:>2}.[/cyan] [bold]{_roh(item['title'])}[/bold]")
        console.print(f"    [blue]{_roh(item['url'])}[/blue]")
        if item["snippet"]:
            console.print(f"    [dim]{_roh(item['snippet'][:220])}[/dim]")
        console.print()


@app.command("fetch")
def fetch_command(
    url: str = typer.Argument(..., help="Die abzurufende URL."),
    chars: int = typer.Option(2000, "--chars", "-c", min=1, help="Wie viel Text anzeigen?"),
    no_cache: bool = typer.Option(False, "--no-cache", help="Cache umgehen."),
    products: bool = typer.Option(True, "--products/--no-products", help="Produktdaten ziehen."),
) -> None:
    """Führt `fetch_page` einmal direkt aus – zum Testen ohne LLM."""
    from aquaticy.tools import Toolbox

    settings = get_settings()
    cache = None if no_cache else Cache(settings.db_path, settings.cache_ttl_hours)
    box = Toolbox(settings, cache=cache)
    try:
        payload = box.fetch_page(url)
    finally:
        box.close()

    if not payload.get("ok"):
        console.print(
            f"[yellow]übersprungen[/yellow] ({_roh(payload.get('skipped_reason'))}): "
            f"{_roh(payload.get('note', ''))}"
        )
        raise typer.Exit(code=2)

    console.print(f"[bold]{_roh(payload['title'])}[/bold]")
    console.print(
        f"[dim]{_roh(payload['url'])} · {_roh(payload['domain'])} · {payload['word_count']} "
        f"Wörter · via {_roh(payload['via'])}[/dim]\n"
    )
    if products and payload.get("products"):
        for product in payload["products"]:
            table = Table(title=_roh(product["name"]), show_header=False,
                          title_justify="left")
            table.add_column(style="cyan", no_wrap=True)
            table.add_column()
            for key in ("price", "currency", "rating", "availability", "image_url"):
                if product.get(key) is not None:
                    table.add_row(key, _roh(product[key]))
            for key, value in (product.get("specs") or {}).items():
                table.add_row(_roh(key), _roh(value))
            console.print(table)
            console.print()
    text = payload["text"]
    console.print(_roh(text[:chars]))
    if len(text) > chars or payload.get("truncated"):
        console.print(f"\n[dim]... gekürzt (insgesamt {len(text)} Zeichen)[/dim]")


@app.command("cache")
def cache_command(
    clear: bool = typer.Option(False, "--clear", help="Cache komplett leeren."),
    kind: str = typer.Option("", "--kind", help="Nur eine Art leeren: search oder page."),
) -> None:
    """Zeigt oder leert den Response-Cache."""
    settings = get_settings()
    cache = Cache(settings.db_path, settings.cache_ttl_hours)
    if clear:
        removed = cache.clear(kind or None)
        console.print(f"[green]{removed} Einträge gelöscht.[/green]")
        return
    purged = cache.purge_expired()
    stats = cache.stats()
    console.print(f"Datei: [cyan]{settings.db_path}[/cyan]")
    console.print(f"TTL: {settings.cache_ttl_hours} h, abgelaufen entfernt: {purged}")
    console.print(
        "Gültige Einträge: "
        + (", ".join(f"{name}={count}" for name, count in sorted(stats.items())) or "keine")
    )


@app.command("version")
def version_command() -> None:
    """Gibt die Version aus."""
    console.print(f"aquaticy {VERSION_LABEL}")


@app.command("sandbox")
def sandbox_command() -> None:
    """Zeigt, ob Aquaticy eingeschlossen läuft und was daran offen steht."""
    from aquaticy.boxed import describe, posture

    stand = posture()
    for zeile in describe(stand):
        if zeile.startswith("LOCH:"):
            console.print(f"  [bold red]{zeile}[/]")
        elif zeile.startswith("offen:"):
            console.print(f"  [dim]{zeile}[/]")
        else:
            console.print(f"  {zeile}")
    if stand.holes:
        raise typer.Exit(1)


@app.command("list")
def list_users_command() -> None:
    """Listet Konten mit Kontingent (in Prozent) und Speicherverbrauch."""
    from aquaticy.auth import AuthStore, folder_bytes, pro_code_for
    from aquaticy.memory import human_size

    settings = get_settings()
    from aquaticy.aiguard import guard_for

    store = AuthStore(settings.data_dir, pro_code_for(settings.data_dir))
    guard = guard_for(settings.data_dir)
    accounts = store.accounts()
    from aquaticy.privacy import short_tag

    table = Table("Nutzername", "E-Mail", "Konto", "Adresse", "Geräte",
                  "Sitzung (5 Std.)", "Woche", "Eigene Schlüssel", "Speicher", "Ai-guard",
                  box=None, pad_edge=False)
    for account in accounts:
        profile = store.profile_dir(account.id)

        if account.ultra:
            sitzung = woche = "kein Limit"
        else:
            stand = store.quota(account).status()
            sitzung = (f"{stand['session']['percent']} %" if stand["session"]["active"]
                       else "—")
            woche = f"{stand['week']['percent']} %"

        try:
            eigene = str(store.vault(account).count())
        except Exception:
            eigene = "?"

        adresse = short_tag(account.last_ip)
        try:
            geraete = str(store.device_count(account.id))
        except Exception:
            geraete = "?"
        gesperrt = guard.is_banned(user_id=account.id, ip=account.last_ip)
        punkte = guard.flag_count(account.id)

        stand_guard = (f"[red]gesperrt ({gesperrt.remaining_text()})[/red]"
                       if gesperrt is not None
                       else f"[yellow]{punkte} Anhaltspunkt(e)[/yellow]" if punkte
                       else "ok")
        table.add_row(  # 20.2.5: Namen roh -- "[/x]" liess die ganze Liste abstuerzen
            _roh(account.username),
            _roh(account.email),
            account.plan_label,
            adresse,
            geraete,
            sitzung,
            woche,
            eigene,
            human_size(folder_bytes(profile)),
            stand_guard,
        )
    if accounts:
        console.print(table)
    else:
        console.print("[dim]Noch keine Konten angelegt.[/dim]")


@app.command("remove")
def remove_command(
    account: str = typer.Argument(..., help="Nutzername oder E-Mail-Adresse des Kontos."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Ohne Rückfrage löschen."),
) -> None:
    """Löscht ein Konto mit Sitzungen, Verbrauch und privaten Daten."""
    from aquaticy.auth import AuthStore, pro_code_for

    settings = get_settings()
    store = AuthStore(settings.data_dir, pro_code_for(settings.data_dir))
    try:
        konto = store.account_by_name(account)
        if konto is None:
            raise ValueError("Kein Konto mit diesem Nutzernamen oder dieser E-Mail-Adresse.")

        if not yes and not typer.confirm(
            f"Konto „{konto.username}“ ({konto.email}, {konto.plan_label}) samt Chats, "
            "Speicher und Dateien endgültig löschen?", default=False
        ):
            console.print("[yellow]Nichts gelöscht.[/yellow]")
            raise typer.Exit(code=1)
        store.remove_account(konto)
    except (ValueError, OSError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print("[green]Konto und private Daten gelöscht.[/green]")


def _ist_adresse(wert: str) -> bool:
    import ipaddress

    try:
        ipaddress.ip_address(wert.split("%", 1)[0].strip())
    except ValueError:
        return False
    return True


@app.command("ban")
def ban_command(
    wen: str = typer.Argument(..., help="Nutzername, E-Mail, IP-Adresse oder #-Kürzel."),
    grund: str = typer.Option("", "--grund", help="Kurzer Vermerk."),
    tage: int = typer.Option(0, "--tage", min=0, help="Dauer in Tagen; 0 = für immer."),
) -> None:
    """Sperrt ein Konto oder eine IP-Adresse (Ai-guard).

    aquaticy ban "anna"  ·  aquaticy ban "anna" --tage 7  ·  aquaticy ban 203.0.113.7
    ·  aquaticy ban "#1a2b3c4d" (das Adress-Kürzel aus aquaticy list)
    """
    import time as _zeit

    from aquaticy.aiguard import guard_for
    from aquaticy.auth import AuthStore, pro_code_for

    settings = get_settings()
    guard = guard_for(settings.data_dir)
    wen = wen.strip()
    bis = _zeit.time() + tage * 86400 if tage > 0 else 0.0
    dauer = f" für {tage} Tag(e)" if tage > 0 else " dauerhaft"
    if _ist_adresse(wen):
        adresse = guard.ban_ip(wen, reason=grund, until=bis)
        console.print(f"[green]Adresse {adresse}{dauer} gesperrt.[/green]" if adresse
                      else "[red]Das ist keine gültige Adresse.[/red]")
        return
    store = AuthStore(settings.data_dir, pro_code_for(settings.data_dir))
    if wen.startswith("#"):
        _ban_tag(store, guard, wen, grund, bis, dauer)
        return
    try:
        konto = store.account_by_name(wen)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    if konto is None:
        console.print(f"[yellow]Kein Konto mit Name oder E-Mail „{_roh(wen)}“.[/yellow]")
        raise typer.Exit(code=1)
    guard.ban_user(konto.id, reason=grund, until=bis)
    console.print(f"[green]Konto {_roh(konto.username)} ({_roh(konto.email)}){dauer} "
                  "gesperrt.[/green]")


def _ban_tag(store: object, guard: object, kuerzel: str, grund: str, bis: float,
             dauer: str) -> None:
    """Sperrt eine Adresse über ihr Kürzel aus `aquaticy list` (9.5.32)."""
    treffer = store.ip_hashes_with_prefix(kuerzel)  # type: ignore[attr-defined]
    if len(treffer) != 1:
        console.print("[red]Kein eindeutiges Adress-Kürzel — nimm die acht Zeichen "
                      "aus aquaticy list.[/red]")
        raise typer.Exit(code=1)
    adresse = guard.ban_ip(  # type: ignore[attr-defined]
        next(iter(treffer)), reason=grund, until=bis)
    console.print(f"[green]Adresse {adresse}{dauer} gesperrt.[/green]")


@app.command("unban")
def unban_command(
    wen: str = typer.Argument(..., help="Nutzername, E-Mail oder IP-Adresse."),
) -> None:
    """Gibt ein gesperrtes Konto oder eine Adresse wieder frei (Ai-guard)."""
    from aquaticy.aiguard import guard_for
    from aquaticy.auth import AuthStore, pro_code_for

    settings = get_settings()
    guard = guard_for(settings.data_dir)
    wen = wen.strip()
    if wen.startswith("#"):
        anfang = wen.lstrip("#").lower()
        treffer = [b.subject for b in guard.bans()
                   if b.subject.startswith("ip:#" + anfang)] if len(anfang) >= 6 else []
        frei = len(treffer) == 1 and guard.unban_ip(treffer[0][4:])
        console.print("[green]Adresse wieder frei.[/green]" if frei
                      else "[yellow]Keine eindeutige gesperrte Adresse mit diesem Kürzel.[/yellow]")
        return
    if _ist_adresse(wen):
        frei = guard.unban_ip(wen)
        console.print("[green]Adresse wieder frei.[/green]" if frei
                      else "[yellow]Diese Adresse war nicht gesperrt.[/yellow]")
        return
    store = AuthStore(settings.data_dir, pro_code_for(settings.data_dir))
    try:
        konto = store.account_by_name(wen)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    if konto is None:
        console.print(f"[yellow]Kein Konto mit Name oder E-Mail „{_roh(wen)}“.[/yellow]")
        raise typer.Exit(code=1)
    frei = guard.unban_user(konto.id)
    console.print(f"[green]Konto {_roh(konto.username)} wieder frei.[/green]" if frei
                  else f"[yellow]{_roh(konto.username)} war nicht gesperrt.[/yellow]")


@app.command("aiguard")
def aiguard_command(
    text: str = typer.Argument("", help="Ein Satz, den Ai-guard einschätzen soll."),
    konto: str = typer.Option("", "--konto", help="Vorfälle dieses Kontos zeigen."),
) -> None:
    """Prüft einen Satz wie Ai-guard – oder zeigt die Vorfälle eines Kontos.

    aquaticy aiguard "du Idiot"  ·  aquaticy aiguard --konto "anna"

    Der Satz wird nur eingeschätzt, nicht vermerkt: niemand wird dadurch gesperrt.
    """
    import time as _zeit

    from aquaticy.aiguard import decide, guard_for, insult_level

    if text.strip():
        stufe = insult_level(text)
        namen = {0: "keine Beleidigung", 1: "leicht (abfällig)", 2: "mittel (Schimpfwort)",
                 3: "schwer (grob/vulgär)", 4: "sehr schwer (Drohung)"}
        console.print(f"Stufe {stufe}: {namen[stufe]}")
        if stufe:
            massnahme = decide("beleidigung", stufe)
            folge = ("nur dieser Chat wird gesperrt" if massnahme.kind == "chat"
                     else "Bann für immer" if massnahme.days <= 0
                     else f"Bann für {massnahme.days} Tag(e)")
            console.print(f"Folge bei Normal/Pro: {folge} · bei Ultra: nur eine Warnung")
    if not konto.strip():
        if not text.strip():
            console.print("[yellow]Gib einen Satz oder --konto an.[/yellow]")
        return
    from aquaticy.auth import AuthStore, pro_code_for

    settings = get_settings()
    store = AuthStore(settings.data_dir, pro_code_for(settings.data_dir))
    try:
        gefunden = store.account_by_name(konto.strip())
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    if gefunden is None:
        console.print(f"[yellow]Kein Konto mit Name oder E-Mail „{_roh(konto)}“.[/yellow]")
        raise typer.Exit(code=1)
    guard = guard_for(settings.data_dir)
    vorfaelle = guard.flags(gefunden.id)
    sperre = guard.is_banned(user_id=gefunden.id)
    console.print(f"{gefunden.username}: {len(vorfaelle)} Vorfall/Vorfälle"
                  + (f" · gesperrt ({sperre.remaining_text()}): {sperre.reason}" if sperre else ""),
                  markup=False)
    for vorfall in vorfaelle[-20:]:
        wann = _zeit.strftime("%d.%m.%Y %H:%M", _zeit.localtime(vorfall.at))
        console.print(f"  {wann}  {vorfall.kind}  {vorfall.detail}", markup=False)


@app.command("ultra-code")
def ultra_code_command() -> None:
    """Zeigt den Einrichtungscode, mit dem man das eine Konto im Browser anlegt."""
    from aquaticy.auth import ultra_code_for

    settings = get_settings()
    console.print(ultra_code_for(settings.data_dir))


@app.command("notes")
def notes_command(
    delete: int = typer.Option(0, "--delete", help="Notiz mit dieser Nummer löschen."),
    clear: bool = typer.Option(False, "--clear", help="Alle Notizen löschen."),
) -> None:
    """Zeigt oder pflegt den dauerhaften Merkzettel."""
    settings = get_settings()
    cache = Cache(settings.db_path, settings.cache_ttl_hours)
    if clear:
        console.print(f"[green]{cache.clear_notes()} Notizen gelöscht.[/green]")
        return
    if delete:
        if cache.delete_note(delete):
            console.print(f"[green]Notiz {delete} gelöscht.[/green]")
        else:
            console.print(f"[yellow]Keine Notiz mit Nummer {delete}.[/yellow]")
        return
    notes = cache.list_notes()
    if not notes:
        console.print('[dim]Der Merkzettel ist leer. Im Chat: "merk dir ..."[/dim]')
        return
    for note in notes:
        when = deutsche_zeit.aus_stempel(note.created_at).strftime("%d.%m.%Y")
        console.print(f"  [cyan]{note.id:>3}[/cyan]  [dim]{when}[/dim]  {_roh(note.text)}")


@app.command("history")
def history_command(
    limit: int = typer.Option(20, "--limit", "-n", min=1, help="Wie viele Einträge?"),
) -> None:
    """Zeigt vergangene Recherchen."""
    from aquaticy.anhang import zeigen

    settings = get_settings()
    entries = Cache(settings.db_path, settings.cache_ttl_hours).recent_history(limit=limit)
    if not entries:
        console.print("[dim]Noch keine Recherchen gespeichert.[/dim]")
        return
    for entry in entries:
        when = deutsche_zeit.aus_stempel(entry.created_at).strftime("%d.%m.%Y %H:%M")
        console.print(f"[dim]{when}[/dim]  [bold]{_roh(zeigen(entry.question)[0])}[/bold]")
        first_line = entry.answer.strip().splitlines()[0] if entry.answer.strip() else ""
        console.print(f"    [dim]{_roh(first_line[:110])}[/dim]")


def _altes_aquaticy(port: int) -> None:
    """Laeuft auf *port* schon ein anderer Aquaticy-Prozess? Dann wird er beendet (15.0.0).

    So zeigt der Browser unter der gewohnten Adresse immer die gerade gestartete Version
    (vorher: "Terminal 15.0.0, Browser 14.3.4", weil der alte Hintergrundprozess weiterlief
    und der neue auf einen anderen Port auswich). Beendet werden nur eigene Prozesse, die
    wirklich Aquaticy sind -- nie ein fremdes Programm auf dem Port.
    """
    from aquaticy import old_server

    laeuft = old_server.running_version(port)
    # 15.5.6: Auch ohne Versionsnummer pruefen. Mit Konten zeigt der alte Server nur die
    # Anmeldeseite, und die nennt keine Version. Dann blieb er laufen, die neue Version wich
    # auf den naechsten Port aus, und der Browser zeigte unter der gewohnten Adresse weiter
    # die alte ("Terminal 15.5.6, Website 15.4.4"). Der Prozess selbst verraet es sicher.
    prozesse = [pid for pid in old_server.listener_pids(port) if old_server.is_aquaticy(pid)]
    if not laeuft and not prozesse:
        return
    laeuft = laeuft or "ältere Version"
    if not prozesse:
        console.print(f"[yellow]Auf Port {port} läuft Aquaticy {laeuft}, aber der Prozess "
                      "lässt sich hier nicht beenden. Beende ihn selbst.[/yellow]")
        return
    if all(old_server.stop(pid) for pid in prozesse):
        console.print(f"Anderer Aquaticy-Prozess ({laeuft}) beendet. Aquaticy {VERSION_LABEL} "
                      "startet.", markup=False)
    else:
        console.print(f"[yellow]Der andere Aquaticy-Prozess ({laeuft}) reagiert nicht. "
                      f"Beende ihn mit: kill {' '.join(map(str, prozesse))}[/yellow]")


@app.command("stop")
def stop_command(
    port: int = typer.Option(0, "--port", "-p", min=0, max=65535,
                             help="Nur den Server auf diesem Port."),
) -> None:
    """Beendet laufende Aquaticy-Server, auch im Hintergrund (15.0.1)."""
    from aquaticy import old_server

    if os.name == "nt":
        console.print("Unter Windows beendest du Aquaticy im Task-Manager (python.exe mit "
                      "„aquaticy web“).")
        raise typer.Exit(code=1)
    prozesse = ([pid for pid in old_server.listener_pids(port) if old_server.is_aquaticy(pid)]
                if port else old_server.aquaticy_servers())
    if not prozesse:
        console.print("Es läuft kein Aquaticy-Server.")
        return
    beendet = [pid for pid in prozesse if old_server.stop(pid)]
    for pid in prozesse:
        console.print(f"Aquaticy (Prozess {pid}) "
                      + ("ist beendet." if pid in beendet else "reagiert nicht."), markup=False)
    if len(beendet) != len(prozesse):
        raise typer.Exit(code=1)


@app.command("web")
def web_command(
    port: int = typer.Option(8765, "--port", "-p", min=0, max=65535,
                             help="Port für die Oberfläche."),
    host: str = typer.Option("", "--host", help="Adresse. Default: nur der eigene Rechner."),
    lan: bool = typer.Option(
        False, "--lan",
        help="Auch im Heimnetz und über Tailscale erreichbar. Mit eigener Domain immer.",
    ),
    open_browser: bool = typer.Option(
        True, "--open/--no-open", help="Browser automatisch öffnen."
    ),
    token: str = typer.Option(
        "",
        "--token",
        help="Freiwilliges Zugangswort. Ohne kommt jeder rein, der die Adresse erreicht.",
    ),
    background: bool | None = typer.Option(
        None, "--background/--foreground", help="Im Hintergrund mit Heimnetz und Tailscale laufen."
    ),
) -> None:
    """Startet die Weboberfläche – derselbe Agent im Browser.

    Mit eigener Domain (aquaticy website setup) ist Aquaticy im Heimnetz, über
    Tailscale und unter der Domain erreichbar. Ohne Domain nur auf diesem
    Rechner; --lan oder Hintergrundbetrieb öffnen es dann fürs Heimnetz.
    """
    from aquaticy import website as website_mod
    from aquaticy.web import (
        AlreadyRunning,
        addresses_for,
        free_port,
        is_public_host,
        serve,
        token_problem,
    )

    load_env()
    try:
        seite = website_mod.SiteConfig.from_env()
    except website_mod.WebsiteError as exc:
        console.print(f"[yellow]Website: {exc}[/yellow]")
        seite = None

    in_background = background if isinstance(background, bool) else (
        os.environ.get("AQUATICY_BACKGROUND", "").lower() in {"true", "1", "yes", "on"})
    bind = host or ("0.0.0.0" if (lan or seite or in_background) else "127.0.0.1")

    gewuenscht = port
    _altes_aquaticy(port)
    with contextlib.suppress(OSError):
        port = free_port(bind, port)
    public = is_public_host(bind)
    access = token.strip() or os.environ.pop("AQUATICY_BACKGROUND_TOKEN", "")
    problem = token_problem(access)
    if problem:
        console.print(f"[red]{problem}[/red]")
        raise typer.Exit(code=2)

    settings = get_settings()
    found = addresses_for(bind, port, access) if port else []
    width = max((len(url) for url, _ in found), default=0)
    lines = [f"[bold]Aquaticy AI[/bold] [dim]{VERSION_LABEL}[/dim]"]
    if public:
        lines.append("[dim]Im Browser öffnen:[/dim]")
    if seite is not None:
        found.insert(0, (f"https://{seite.domain}/", "über deine Domain"))
        width = max(width, len(found[0][0]))
    lines += [f"  [green]{url:<{width}}[/green]  [dim]{note}[/dim]" for url, note in found]
    if not port:
        lines.append("[dim]Die Adresse steht nach dem Start hier.[/dim]")
    lines.append(f"[dim]Modell {settings.model} · Suche {settings.search_backend}[/dim]")
    if public and access:
        lines.append("[dim]Das Zugangswort steckt in der Adresse.[/dim]")
    elif public:
        lines.append("[dim]Kein Zugangswort nötig, die Adresse reicht.[/dim]")
    if in_background:
        lines.append("[dim]Strg+C schließt die Anzeige. "
                     "Aquaticy läuft im Hintergrund weiter.[/dim]")
    else:
        lines.append("[dim]Einstellungen findest du in der Oberfläche. Beenden: Strg+C.[/dim]")
    if port != gewuenscht:
        lines.append(f"[yellow]Port {gewuenscht} ist belegt – "
                     f"Aquaticy nimmt Port {port}.[/yellow]")
    console.print(Panel.fit("\n".join(line for line in lines if line), border_style="green"))

    if in_background:
        from aquaticy.startup import background as run_background

        arguments = ["web", "--foreground", "--host", bind, "--port", str(port),
                     "--open" if open_browser else "--no-open"]
        if not host or lan:
            arguments.append("--lan")
        if access:
            os.environ["AQUATICY_BACKGROUND_TOKEN"] = access
        try:
            run_background(arguments, settings.data_dir, console)
        except (OSError, RuntimeError) as exc:
            console.print(str(exc), markup=False)
            raise typer.Exit(code=1) from exc
        finally:
            os.environ.pop("AQUATICY_BACKGROUND_TOKEN", None)
        return

    problems = settings.missing_requirements()
    if problems:
        console.print(
            "[yellow]Hinweis:[/yellow] "
            + "; ".join(problems)
            + "\n[dim]Lässt sich in der Oberfläche unter Einstellungen beheben.[/dim]"
        )

    _vm_beim_start(settings)
    _messenger_beim_start(settings)
    _unsloth_beim_start(settings)

    _ollama_beim_start(settings)
    import time as _time

    neustarts: list[float] = []
    while True:
        try:
            serve(host=bind, port=port, open_browser=open_browser, token=access)
            break
        except AlreadyRunning as exc:
            console.print(f"[red]{exc}[/red]")
            console.print("[dim]Das laufende findest du unter der Adresse, die es beim "
                          "Start angezeigt hat.[/dim]")
            raise typer.Exit(code=1) from exc
        except OSError as exc:
            console.print(f"[red]Start fehlgeschlagen:[/red] {type(exc).__name__}")
            console.print(
                f"[dim]Läuft aquaticy schon? Sonst anderen Port: --port {port + 1}[/dim]"
            )
            raise typer.Exit(code=1) from exc
        except Exception as exc:
            jetzt = _time.monotonic()
            neustarts = [t for t in neustarts if jetzt - t < 600]
            if len(neustarts) >= 5:
                console.print("[red]Aquaticy ist wiederholt abgestürzt und bleibt aus.[/red]")
                raise typer.Exit(code=1) from exc
            neustarts.append(jetzt)
            console.print(f"[yellow]Aquaticy ist abgestürzt ({type(exc).__name__}) – "
                          "starte in 2 Sekunden neu ...[/yellow]")
            open_browser = False
            _time.sleep(2)
    console.print("[dim]Beendet.[/dim]")


website_app = typer.Typer(
    help="Eigene Website: Aquaticy unter deiner Domain, über Cloudflare.",
    invoke_without_command=True,
    no_args_is_help=False,
)
app.add_typer(website_app, name="website")


@website_app.callback()
def website_command(ctx: typer.Context) -> None:
    """Zeigt, wie es um die Website steht."""
    if ctx.invoked_subcommand is not None:
        return
    from aquaticy import website as website_mod

    load_env()
    try:
        config = website_mod.SiteConfig.from_env()
    except website_mod.WebsiteError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    if config is None:
        console.print("Keine eigene Domain eingerichtet. Einrichten: "
                      "[bold]aquaticy website setup[/bold]")
        return
    data_dir = get_settings().data_dir
    zustand = website_mod.load_state(data_dir, config.domain)
    ablauf = website_mod.certificate_expiry(data_dir, config.domain)
    programm = website_mod.find_cloudflared(data_dir)
    zeilen = [
        f"Domain:      https://{config.domain}/",
        "Tunnel:      " + (f"eingerichtet ({zustand.tunnel_id[:8]}…)" if zustand
                           else "noch nicht eingerichtet"),
        "Zertifikat:  " + (f"gültig bis {ablauf:%d.%m.%Y}" if ablauf
                           else "noch keins (kommt beim Start)"),
        "cloudflared: " + (str(programm) if programm else "wird beim Start geladen"),
        f"Eingang:     127.0.0.1:{config.public_port} (nur für den Tunnel)",
    ]
    console.print(Panel.fit("\n".join(zeilen), title="Website", border_style="cyan"))
    console.print("[dim]Gestartet wird sie mit [bold]aquaticy web[/bold].[/dim]")


@website_app.command("setup")
def website_setup_command(
    env_file: Path | None = typer.Option(None, "--env-file", help="Ziel-.env."),
) -> None:
    """Domain und Cloudflare einrichten (ohne den Rest des Setups)."""
    load_env()
    werte = _ask_website()
    if not werte:
        console.print("[dim]Nichts geändert.[/dim]")
        return
    ziel = write_env_file(werte, env_file or find_env_file() or DEFAULT_ENV_PATH)
    reset_settings_cache()
    console.print(f"[dim]Gespeichert in {ziel}. Starten mit [bold]aquaticy web[/bold].[/dim]")


@website_app.command("remove")
def website_remove_command(
    yes: bool = typer.Option(False, "--yes", "-y", help="Ohne Rückfrage."),
    env_file: Path | None = typer.Option(None, "--env-file", help="Ziel-.env."),
) -> None:
    """Tunnel und DNS-Eintrag bei Cloudflare löschen und die Domain austragen."""
    from aquaticy import website as website_mod

    load_env()
    ziel = env_file or find_env_file() or DEFAULT_ENV_PATH
    leer = {website_mod.DOMAIN_ENV: "", website_mod.TOKEN_ENV: "", website_mod.EMAIL_ENV: ""}
    try:
        config = website_mod.SiteConfig.from_env()
    except website_mod.WebsiteError as exc:
        # 20.2.5: Mit einer vertippten Domain liess sie sich gar nicht mehr austragen.
        console.print(f"[yellow]{_roh(exc)}[/yellow]")
        if not yes and not typer.confirm("Diese Angaben trotzdem austragen?", default=False):
            raise typer.Exit(code=1) from exc
        write_env_file(leer, ziel)
        reset_settings_cache()
        console.print("Ausgetragen. Bei Cloudflare wurde nichts geändert.")
        return
    if config is None:
        console.print("Keine eigene Domain eingerichtet.")
        return
    if not yes and not typer.confirm(f"Website {config.domain} wirklich entfernen?",
                                     default=False):
        raise typer.Exit(code=1)
    data_dir = get_settings().data_dir
    zustand = website_mod.load_state(data_dir, config.domain)
    if zustand is not None and config.token:
        try:
            with website_mod.Cloudflare(config.token) as cf:
                cf.remove_domain(zustand.zone_id, config.domain, zustand.tunnel_id)
                cf.delete_tunnel(zustand.account_id, zustand.tunnel_id)
        except website_mod.WebsiteError as exc:
            console.print(f"[yellow]Bei Cloudflare nicht alles gelöscht:[/yellow] {exc}")
    website_mod.forget_state(data_dir)
    write_env_file(leer, ziel)
    reset_settings_cache()
    console.print("Website entfernt. [bold]aquaticy web[/bold] läuft jetzt wieder nur "
                  "auf diesem Rechner (oder mit --lan im Heimnetz).")


def _verbund_stand(ordner: Path, einladung: str, datei: Path) -> dict[str, Any]:
    """Wartet, bis der Server die Antwort *datei* verarbeitet hat (bis 10 s), und liefert den
    Stand der Einladung aus ``pending.json`` -- ``{}``, wenn der Server nicht reagiert."""
    import json as _json
    import time as _time

    for _ in range(20):
        if not datei.exists():
            with contextlib.suppress(OSError, ValueError):
                for e in _json.loads((ordner / "pending.json").read_text(encoding="utf-8")):
                    if e.get("id") == einladung:
                        return dict(e)
            return {"status": "gone"}
        _time.sleep(0.5)
    return {}


@app.command("cluster")
def cluster_command() -> None:
    """Server-Verbund: offene Anfragen zum Verbinden beantworten (Code oder no), Stand zeigen.

    Fuer Server ohne offenes Terminal, etwa im Container:
    ``docker compose exec aquaticy aquaticy cluster``.
    """
    import json as _json
    import secrets as _secrets

    ordner = get_settings().data_dir / "cluster"
    try:
        zustand = _json.loads((ordner / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        zustand = {}
    verbund = zustand.get("cluster") or {}
    if not zustand.get("enabled"):
        console.print("Der Server-Verbund ist aus (Einstellungen → Dev settings, nur Ultra).")
    elif verbund:
        console.print(f"Im Verbund mit {len(verbund.get('members', []))} Servern.")
        roh = verbund.get("split")
        aufteilen: dict[str, Any] = roh if isinstance(roh, dict) else {}
        if aufteilen.get("on"):
            from aquaticy import llamacpp, sharding

            console.print(f"Serverlast aufteilen: an ({aufteilen.get('model') or '?'}).")
            fassung = str(aufteilen.get("llama") or "")
            eintrag = None
            if llamacpp.TAG_RE.fullmatch(fassung):
                eintrag = llamacpp.Installer(get_settings().data_dir / "llama.cpp",
                                             gpu=sharding.nvidia_card).installed(fassung)
            for name, env, namen, feld in (
                    ("rpc-server", sharding.RPC_ENV, sharding.RPC_NAMES, "rpc_server"),
                    ("llama-server", sharding.SERVER_ENV, sharding.SERVER_NAMES,
                     "llama_server")):
                da = sharding.find_binary(env, namen) if os.environ.get(env, "").strip() \
                    else (str(getattr(eintrag, feld)) if eintrag is not None
                          else sharding.find_binary(env, namen))
                console.print(f"[dim]  {name}: {da or 'wird beim Start geladen'}[/dim]")
            if eintrag is not None:
                console.print(f"[dim]  {eintrag.label()}[/dim]")
    else:
        console.print("Der Server-Verbund ist an, aber noch nicht verbunden.")
    try:
        offen = _json.loads((ordner / "pending.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        offen = []
    offen = [e for e in offen if isinstance(e, dict) and e.get("status") == "pending"]
    if not offen:
        console.print("[dim]Keine offenen Anfragen.[/dim]")
        return
    (ordner / "answers").mkdir(parents=True, exist_ok=True)
    for einladung in offen:
        peer = einladung.get("peer") or {}
        console.print(f"\nServer „{_roh(peer.get('name') or '?')}“ "
                      f"({_roh(peer.get('address'))}) möchte "
                      "diesen Server in seinen Verbund aufnehmen und wird Master.")
        console.print("[dim]Die bisherigen Daten dieses Servers werden gesichert und durch "
                      "die des Verbunds ersetzt.[/dim]")
        # 18.2.2: Annehmen nur mit dem Code, den der Master zeigt -- vorher reichte "yes".
        from aquaticy.cluster import CODE_TRIES

        versuche = 0
        while versuche < CODE_TRIES:
            antwort = typer.prompt("Zum Annehmen gib den Code ein, den der Master zeigt "
                                   "(ablehnen: no)").strip().lower()
            nein = antwort in ("no", "n", "nein")
            if not nein and not any(z.isdigit() for z in antwort):
                # 19.0.1: "yes" ist kein Code. Der Server zaehlt das nicht als Fehlversuch --
                # vorher zaehlte es hier, und nach dreimal "yes" war das Terminal fertig.
                console.print("[yellow]Gib den Code aus Ziffern ein, den der Master "
                              "zeigt.[/yellow]")
                continue
            versuche += 1
            datei = ordner / "answers" / f"{_secrets.token_hex(6)}.json"
            # 19.0.1: erst ganz schreiben, dann umbenennen. Der Server liest jede *.json und
            # loescht sie danach -- eine halb geschriebene Datei ging samt Code verloren.
            halb = datei.with_name(datei.name + ".tmp")
            halb.write_text(_json.dumps({"id": einladung.get("id"),
                                         "answer": "no" if nein else "yes",
                                         "code": "" if nein else antwort}), encoding="utf-8")
            os.replace(halb, datei)
            if nein:
                console.print("Abgelehnt.")
                break
            stand = _verbund_stand(ordner, str(einladung.get("id")), datei)
            if stand.get("status") == "accepted":
                console.print(f"Angenommen. Gib auf dem Master diesen Code ein: "
                              f"[bold]{_roh(stand.get('code', ''))}[/bold]")
                break
            if stand.get("status") == "failed":
                console.print("[red]Dreimal ein falscher Code. Die Server werden nicht "
                              "verbunden.[/red]")
                break
            if not stand:
                console.print("Der Server hat nicht geantwortet. Läuft er noch?")
                break
            if stand.get("status") == "gone":
                console.print("Die Anfrage ist abgelaufen.")
                break
            console.print("[yellow]Der Code stimmt nicht.[/yellow]")


@app.command("google")
def google_command(
    client_id: str = typer.Option("", "--client-id", help="OAuth-Client-ID der Anwendung."),
    client_secret: str = typer.Option("", "--client-secret", help="Zugehöriges Secret."),
    disconnect: bool = typer.Option(False, "--trennen", help="Konto wieder entfernen."),
    write: bool = typer.Option(
        False,
        "--aendern",
        help="Auch Termine anlegen/ändern und Mail-Entwürfe schreiben dürfen.",
    ),
    env_file: Path | None = typer.Option(None, "--env-file", help="Zieldatei für die .env."),
) -> None:
    """Verbindet Gmail und den Google Kalender.

    Danach beantwortet Aquaticy AI Fragen nach Terminen und Mails aus dem eigenen
    Konto und kann die Angaben für eine Recherche nutzen. Standardmaessig
    ausschliesslich lesend.

    Mit `--aendern` kommen zwei Rechte dazu: Termine anlegen und ändern, und
    Mail-ENTWUERFE schreiben. Verschickt wird auch dann nie etwas – dafür
    holt Aquaticy sich das Recht gar nicht erst --, und vor jeder Änderung
    fragt er nach.
    """
    load_env()
    settings = get_settings()

    from aquaticy.google import GoogleError, TokenStore, code_from, consent_url, exchange_code
    from aquaticy.web import DEFAULT_PORT, google_client

    if disconnect:
        client = google_client(settings)
        try:
            client.disconnect()
        finally:
            client.close()
        console.print("[green]Konto getrennt.[/green] Die Anmeldedaten sind gelöscht.")
        return

    client_id = client_id.strip() or settings.google_client_id
    client_secret = client_secret.strip() or settings.google_client_secret
    if not client_id or not client_secret:
        console.print(
            Panel.fit(
                "[bold]Einmalige Einrichtung bei Google[/bold]\n\n"
                "1. [cyan]console.cloud.google.com[/cyan] öffnen, oben links ein neues\n"
                "   Projekt anlegen (Name egal).\n"
                "2. [bold]APIs und Dienste -> Bibliothek[/bold]: [cyan]Gmail API[/cyan]\n"
                "   aktivieren, dann [cyan]Google Calendar API[/cyan].\n"
                "3. [bold]OAuth-Zustimmungsbildschirm[/bold]: Nutzertyp [cyan]Extern[/cyan],\n"
                "   Name und Mailadresse eintragen – und dich selbst als\n"
                "   [bold]Testnutzer[/bold] hinzufügen. Ohne das lehnt Google später ab.\n"
                "4. [bold]Anmeldedaten -> OAuth-Client-ID[/bold], Typ [cyan]Desktop-App[/cyan].\n"
                f"   Weiterleitungs-URI: [cyan]http://localhost:{DEFAULT_PORT}/google[/cyan]\n"
                "5. Client-ID und Secret hier eingeben.",
                border_style="cyan",
            )
        )
        client_id = client_id or typer.prompt("Client-ID").strip()
        client_secret = client_secret or typer.prompt("Client-Secret", hide_input=True).strip()
    if not client_id or not client_secret:
        console.print("[yellow]Ohne Client-ID und Secret geht es nicht.[/yellow]")
        raise typer.Exit(code=1)

    redirect = f"http://localhost:{DEFAULT_PORT}/google"
    try:
        url = consent_url(client_id, redirect, write=write)
    except GoogleError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    console.print("\nÖffne diese Adresse und stimme zu:\n")
    console.print(f"  [cyan]{url}[/cyan]\n")
    console.print(
        "[dim]Danach landest du auf einer Adresse, die mit localhost beginnt. Der\n"
        "Browser zeigt dort eine Fehlerseite – das ist richtig so. Kopiere die\n"
        "ganze Adresse aus der Adresszeile.[/dim]\n"
    )
    with contextlib.suppress(Exception):
        import webbrowser

        webbrowser.open(url)

    pasted = typer.prompt("Adresse oder Code").strip()
    if not code_from(pasted):
        console.print("[yellow]Darin steckt kein Code.[/yellow]")
        raise typer.Exit(code=1)

    try:
        tokens = exchange_code(client_id, client_secret, pasted, redirect)
    except GoogleError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    store = TokenStore(settings.data_dir, settings.memory_key)
    from aquaticy.google import Google

    connection = Google(client_id, client_secret, store)
    try:
        connection.remember(tokens)
        account = connection.account()
    finally:
        connection.close()

    target = env_file or find_env_file() or DEFAULT_ENV_PATH
    written = write_env_file(
        {
            "AQUATICY_GOOGLE": "true",
            "AQUATICY_GOOGLE_WRITE": "true" if write else "false",
            "GOOGLE_CLIENT_ID": client_id,
            "GOOGLE_CLIENT_SECRET": client_secret,
        },
        target,
    )
    console.print(
        f"\n[green]Verbunden{f' als {account}' if account else ''}.[/green] "
        f"Eingetragen in {written}."
    )
    console.print(
        "[dim]Aquaticy darf hier "
        + (
            "auch Termine anlegen/ändern und Entwürfe schreiben – "
            "verschickt wird nie etwas, und vor jeder Änderung wird gefragt."
            if write
            else "nur lesen. Ändern erlaubst du mit: aquaticy google --aendern"
        )
        + "[/dim]"
    )
    console.print(
        "[dim]Probier es aus:[/dim]\n"
        '  [bold]aquaticy "was habe ich diese Woche vor"[/bold]\n'
        '  [bold]aquaticy "habe ich eine Mail von der Bahn bekommen"[/bold]'
    )
    console.print("[dim]Wieder loswerden: aquaticy google --trennen[/dim]")


@app.command("connect-ha")
def connect_ha_command(
    url: str = typer.Option("", "--url", help="Adresse der Instanz, z.B. 192.168.1.5:8123."),
    token: str = typer.Option("", "--token", help="Langlebiges Zugriffstoken."),
    env_file: Path | None = typer.Option(None, "--env-file", help="Zieldatei für die .env."),
) -> None:
    """Verbindet aquaticy mit Home Assistant – sucht die Instanz selbst.

    Danach kann aquaticy Fragen über das eigene Haus beantworten: Temperaturen,
    Lichter, Fenster, Anwesenheit.
    """
    from aquaticy.homeassistant import HomeAssistant, HomeAssistantError, discover, normalize_url

    load_env()
    console.print(
        Panel.fit(
            "[bold]Home Assistant verbinden[/bold]\n"
            "[dim]Zwei Angaben: die Adresse und ein Zugriffstoken.[/dim]",
            border_style="green",
        )
    )

    if not url:
        with console.status("  Suche Home Assistant im Netz ..."):
            found = discover()
        if found:
            console.print("\n[bold]Gefunden:[/bold]")
            for index, candidate in enumerate(found, start=1):
                console.print(f"  [cyan]{index}[/cyan]  {_roh(candidate)}")
            choice = typer.prompt("Auswahl (oder eigene Adresse)", default="1").strip()
            if choice.isascii() and choice.isdigit() and 1 <= int(choice) <= len(found):
                url = found[int(choice) - 1]
            else:
                url = choice
        else:
            from aquaticy.lan import container_hint

            console.print(
                "\n[yellow]Nichts gefunden.[/yellow] "
                "[dim]Die Adresse steht in der Browserzeile, wenn du Home Assistant "
                "offen hast.[/dim]"
            )
            hint = container_hint()
            if hint:
                console.print(f"  [yellow]{hint}[/yellow]")
            url = typer.prompt("Adresse", default="homeassistant.local:8123").strip()
    url = normalize_url(url)
    console.print(f"  Adresse: [bold cyan]{_roh(url)}[/bold cyan]")

    if not token:
        console.print(
            "\n[bold]Zugriffstoken[/bold]\n"
            "  [dim]In Home Assistant: unten links auf deinen Namen klicken →\n"
            "  Reiter [bold]Sicherheit[/bold] → ganz unten [bold]Langlebige "
            "Zugriffstokens[/bold]\n"
            "  → [bold]Token erstellen[/bold], Namen vergeben (z.B. Aquaticy AI), kopieren.[/dim]"
        )
        console.print(f"  [dim]Direkt dorthin: {_roh(url)}/profile/security[/dim]")
        token = typer.prompt("Token einfügen", hide_input=True).strip()
    if not token:
        console.print("[red]Ohne Token geht es nicht.[/red]")
        raise typer.Exit(code=1)

    client = HomeAssistant(url, token)
    try:
        with console.status("  Teste die Verbindung ..."):
            hello = client.ping()
            entities = client.states()
    except HomeAssistantError as exc:
        console.print(f"\n[red]Fehlgeschlagen:[/red] {_roh(exc)}")
        raise typer.Exit(code=1) from exc

    # 19.0.1: Name, Fehlertext und Bereiche kommen vom Geraet im Netz -- roh ausgeben.
    counts = client.domains()
    console.print(f"\n[green]Verbunden mit {_roh(hello)}[/green]")
    console.print(f"  [dim]{len(entities)} Entitäten in {len(counts)} Bereichen:[/dim]")
    top = ", ".join(f"{name} ({number})" for name, number in list(counts.items())[:6])
    console.print(f"  [dim]{_roh(top)}[/dim]")

    console.print(
        "\n[bold]Darf Aquaticy AI auch schalten?[/bold]\n"
        "  [dim]Nein = er sieht nur nach (Temperaturen, Zustände, ob etwas an ist).\n"
        "  Ja = er darf Licht, Steckdosen und Szenen bedienen. Schlösser, Alarm,\n"
        "  Tore und Heizung fragen auch dann jedes Mal nach.[/dim]"
    )
    control = typer.confirm("  Schalten erlauben?", default=False)

    values = {
        "AQUATICY_HA_URL": url,
        "HA_TOKEN": token,
        "AQUATICY_HA_CONTROL": str(control).lower(),
    }
    target = env_file or find_env_file() or DEFAULT_ENV_PATH
    written = write_env_file(values, target)
    load_env(written, override=True)
    reset_settings_cache()
    console.print(
        Panel.fit(
            f"Gespeichert in [cyan]{written}[/cyan]\n\n"
            "Probier es aus:\n"
            '  [bold]aquaticy "wie warm ist es im Wohnzimmer"[/bold]\n'
            '  [bold]aquaticy "welche Lichter sind gerade an"[/bold]'
            + ("\n  [bold]aquaticy \"mach das Licht im Flur aus\"[/bold]" if control else ""),
            title="fertig",
            border_style="green",
        )
    )


@app.command("lan")
def lan_command(
    subnet: str = typer.Option("", "--subnet", help="Netz, z.B. 192.168.1.0/24. Leer = eigenes."),
    thorough: bool = typer.Option(False, "--thorough", help="Alle bekannten Ports prüfen."),
) -> None:
    """Zeigt, welche Geräte im eigenen Netz erreichbar sind."""
    from aquaticy.lan import NotPrivate, own_subnet, scan

    settings = get_settings()
    target = subnet or settings.lan_subnet or own_subnet()
    if not target:
        console.print("[red]Kein eigenes Netz erkennbar.[/red]")
        console.print("[dim]Gib es an: aquaticy lan --subnet 192.168.1.0/24[/dim]")
        raise typer.Exit(code=1)

    console.print(f"[dim]Durchsuche {target} ...[/dim]")
    try:
        with console.status("  klopfe an ..."):
            devices = scan(target, quick=not thorough)
    except (NotPrivate, ValueError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if not devices:
        from aquaticy.lan import container_hint

        console.print("[yellow]Nichts gefunden.[/yellow]")
        hint = container_hint(target)
        if hint:
            console.print(f"[yellow]{hint}[/yellow]")
        console.print("[dim]Mit --thorough werden alle bekannten Ports geprüft.[/dim]")
        return

    table = Table(box=None, pad_edge=False)
    table.add_column("Adresse", style="cyan", no_wrap=True)
    table.add_column("Name")
    table.add_column("Läuft dort", style="dim")
    for device in devices:
        services = ", ".join(dict.fromkeys(device.services)) or ", ".join(
            str(port) for port in device.ports
        )
        table.add_row(_roh(device.address), _roh(device.title or device.name or "-"),
                      _roh(services))
    console.print(table)
    console.print(f"\n[dim]{len(devices)} Geräte erreichbar.[/dim]")


@app.command("install-browser")
def install_browser_command() -> None:
    """Installiert Playwright samt Chromium für den JavaScript-Fallback (Stufe 3)."""
    import subprocess

    try:
        import playwright  # noqa: F401
    except ImportError:
        console.print("[yellow]Playwright fehlt.[/yellow] Installiere es mit:")
        console.print('  [bold]uv tool install --with playwright aquaticy[/bold]')
        console.print("  [dim]oder: pip install \'aquaticy[browser]\'[/dim]")
        raise typer.Exit(code=1) from None

    console.print("Lade Chromium herunter ...")
    result = subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium"], check=False
    )
    if result.returncode == 0:
        console.print("[green]Fertig.[/green] Der Browser-Fallback ist jetzt aktiv.")
    else:
        console.print("[red]Installation fehlgeschlagen.[/red]")
        raise typer.Exit(code=result.returncode)


VM_INSTALL_NEIN = "vm-install-abgelehnt"


def _ensure_vm(assume_yes: bool = False) -> str:
    """Sorgt dafuer, dass es Podman (oder Docker) gibt und es laeuft.

    Wie bei Ollama: Jeder Befehl wird gezeigt, und ohne ``--yes`` wird gefragt.
    Returns: "bereit", "abgelehnt", "fehlgeschlagen" oder "unbekannt" (kein Weg).
    """
    from aquaticy import sandbox, vm_install

    laufzeit = sandbox.find_runtime()
    if laufzeit is not None:
        console.print(f"[green]virtual machine bereit:[/green] {laufzeit.label}")
        return "bereit"
    if vm_install.podman_installed() and vm_install.start_machine():
        console.print("[green]Podman-Maschine gestartet.[/green]")
        return "bereit"
    schritte = vm_install.install_steps()
    if schritte is None:
        console.print(f"[yellow]Podman fehlt.[/yellow] {vm_install.install_hint()}")
        return "unbekannt"
    console.print("\n[bold]Podman für die virtual machine installieren[/bold]")
    console.print("  [dim]Ohne Podman oder Docker bleibt Code im Code-Modus ungetestet. "
                  "Diese Befehle würden ausgeführt:[/dim]")
    for befehl in schritte:
        console.print(f"  [cyan]{' '.join(befehl)}[/cyan]")
    if not (assume_yes or typer.confirm("  Ausführen?", default=True)):
        console.print("  [dim]Abgebrochen. Später: aquaticy install-vm[/dim]")
        return "abgelehnt"
    if not vm_install.run_steps(schritte, on_step=lambda b: console.print(
            f"  [dim]→ {' '.join(b)}[/dim]")):
        console.print(f"[red]Installation fehlgeschlagen.[/red] {vm_install.install_hint()}")
        return "fehlgeschlagen"
    laufzeit = sandbox.find_runtime()
    if laufzeit is None:
        console.print("[yellow]Podman ist installiert, antwortet aber noch nicht.[/yellow] "
                      "Nach einem Neustart des Rechners geht es meist.")
        return "fehlgeschlagen"
    console.print(f"[green]virtual machine bereit:[/green] {laufzeit.label}")
    return "bereit"


@app.command("install-vm")
def install_vm_command(
    yes: bool = typer.Option(False, "--yes", "-y", help="Ohne Rückfrage installieren."),
) -> None:
    """Richtet Podman für die virtual machine ein (Code im Code-Modus wirklich ausführen)."""
    load_env()
    settings = get_settings()
    with contextlib.suppress(OSError):
        (Path(settings.data_dir) / VM_INSTALL_NEIN).unlink(missing_ok=True)
    if _ensure_vm(assume_yes=yes) != "bereit":
        raise typer.Exit(code=1)


def _vm_beim_start(settings: Any) -> None:
    """Beim Start von `aquaticy web`: fehlt Podman, wird es angeboten -- einmal.

    Nur mit einem Menschen am Terminal. Als Dienst (ohne Terminal) steht nur der
    Befehl da; nach einem Nein fragt Aquaticy nicht wieder.
    """
    from aquaticy import sandbox, vm_install

    try:
        if sandbox.find_runtime() is not None:
            return

        if vm_install.podman_installed() and vm_install.start_machine():
            console.print("[green]Podman-Maschine gestartet[/green] [dim](virtual machine)[/dim]")
            return
    except Exception:
        return
    nein = Path(settings.data_dir) / VM_INSTALL_NEIN
    terminal = sys.stdin.isatty() and sys.stdout.isatty()
    if not terminal or nein.exists() or vm_install.install_steps() is None:
        console.print("[yellow]virtual machine:[/yellow] Podman oder Docker fehlt – "
                      "[bold]aquaticy install-vm[/bold] richtet es ein.")
        return

    if _ensure_vm() == "abgelehnt":
        with contextlib.suppress(OSError):
            nein.parent.mkdir(parents=True, exist_ok=True)
            nein.write_text("Podman beim Start nicht installieren.\n", encoding="utf-8")


def _ensure_messenger(assume_yes: bool = False) -> str:
    """Richtet die Direktverbindung zu WhatsApp und Signal ein (12.7.8 Terra v2).

    WhatsApp: libmagic per Paketmanager (Befehle werden gezeigt, ohne --yes wird gefragt).
    Signal: signal-cli von GitHub, mit Pruefsumme, ohne Verwalterrechte.
    Returns: "bereit", "abgelehnt" oder "fehlgeschlagen".
    """
    from aquaticy import messenger_install as mi

    ergebnis = "bereit"
    problem = mi.whatsapp_problem()
    if not problem:
        console.print("[green]WhatsApp direkt:[/green] bereit")
    else:
        schritte = mi.libmagic_steps()
        if "libmagic" not in problem or schritte is None:
            console.print(f"[yellow]WhatsApp direkt:[/yellow] {problem}")
            if "libmagic" in problem:
                console.print(f"  {mi.libmagic_hint()}")
            ergebnis = "fehlgeschlagen"
        else:
            console.print("\n[bold]libmagic für WhatsApp installieren[/bold]")
            console.print("  [dim]Diese Befehle würden ausgeführt:[/dim]")
            for befehl in schritte:
                console.print(f"  [cyan]{' '.join(befehl)}[/cyan]")
            if not (assume_yes or typer.confirm("  Ausführen?", default=True)):
                console.print("  [dim]Abgebrochen. Später: aquaticy install-messenger[/dim]")
                ergebnis = "abgelehnt"
            elif mi.install_libmagic(on_step=lambda b: console.print(
                    f"  [dim]→ {' '.join(b)}[/dim]")):
                console.print("[green]WhatsApp direkt:[/green] bereit")
            else:
                console.print(f"[red]Installation fehlgeschlagen.[/red] {mi.libmagic_hint()}")
                ergebnis = "fehlgeschlagen"

    if mi.find_signal_cli() is not None:
        console.print("[green]Signal direkt:[/green] bereit")
        return ergebnis
    name, art = mi.signal_asset_name("v0.0.0")
    if not name:
        console.print(f"[yellow]Signal direkt:[/yellow] {mi.signal_hint()}")
        return "fehlgeschlagen"
    console.print("\n[bold]signal-cli für Signal laden[/bold]")
    java = "ohne Java" if art == "native" else "mit Java"
    console.print(f"  [dim]Von github.com/AsamK/signal-cli ({java}), mit geprüfter Prüfsumme. "
                  "Dafür brauchst du keine Verwalterrechte.[/dim]")
    if not (assume_yes or typer.confirm("  Laden?", default=True)):
        console.print("  [dim]Abgebrochen. Später: aquaticy install-messenger[/dim]")
        return "abgelehnt" if ergebnis == "bereit" else ergebnis
    settings = get_settings()
    try:
        with console.status("  lade signal-cli ..."):
            mi.install_signal_cli(Path(settings.data_dir))
    except mi.InstallError as exc:
        console.print(f"[red]signal-cli:[/red] {exc}")
        return "fehlgeschlagen"
    console.print("[green]Signal direkt:[/green] bereit")
    return ergebnis


@app.command("install-messenger")
def install_messenger_command(
    yes: bool = typer.Option(False, "--yes", "-y", help="Ohne Rückfrage installieren."),
) -> None:
    """Richtet WhatsApp und Signal für die Direktverbindung ein (ohne virtual machine)."""
    load_env()
    settings = get_settings()
    with contextlib.suppress(OSError):
        (Path(settings.data_dir) / "messenger-install-abgelehnt").unlink(missing_ok=True)
    if _ensure_messenger(assume_yes=yes) != "bereit":
        raise typer.Exit(code=1)


def _messenger_beim_start(settings: Any) -> None:
    """Beim Start von `aquaticy web` und nach `aquaticy setup`: fehlt etwas, wird es angeboten.

    Wie bei Podman: einmal, nur mit einem Menschen am Terminal. Nach einem Nein fragt
    Aquaticy nicht wieder; der Befehl `aquaticy install-messenger` bleibt.
    """
    from aquaticy import messenger_install as mi

    try:
        fehlt = [t for t in mi.status(Path(settings.data_dir)).values() if t]
    except Exception:
        return
    if not fehlt:
        return
    nein = Path(settings.data_dir) / mi.NEIN
    terminal = sys.stdin.isatty() and sys.stdout.isatty()
    if not terminal or nein.exists():
        console.print("[dim]WhatsApp und Signal direkt verbinden: "
                      "[bold]aquaticy install-messenger[/bold] richtet es ein.[/dim]")
        return
    if _ensure_messenger() == "abgelehnt":
        with contextlib.suppress(OSError):
            nein.parent.mkdir(parents=True, exist_ok=True)
            nein.write_text("WhatsApp und Signal beim Start nicht einrichten.\n", encoding="utf-8")


def _unsloth_beim_start(settings: Any) -> None:
    """Beim ersten Start nach Installation oder Upgrade: Unsloth Studio einrichten (21.0.0).

    Anders als bei Podman und libmagic ohne Rueckfrage: So will es der Nutzer, und es braucht
    keine Verwalterrechte. Es laeuft in einem eigenen Prozess weiter -- Aquaticy startet sofort.
    Nach einem Fehler, nach "Abbrechen" und nach "Entfernen" siehe unsloth_setup.faellig.
    """
    from aquaticy import unsloth_setup

    try:
        gestartet = unsloth_setup.beim_start(settings.data_dir)
    except Exception:
        return
    if gestartet:
        console.print("[green]Bilder und Videos:[/green] Aquaticy richtet im Hintergrund Unsloth "
                      "Studio ein (rund 2 GB). [dim]Danach wählst du in der Oberfläche ein "
                      f"Modell. Abschalten: {unsloth_setup.SCHALTER}=0[/dim]")


@app.command("install-unsloth")
def install_unsloth_command(
    auto: bool = typer.Option(False, "--auto", help="Nur einrichten, wenn es noch fehlt und "
                                                    "dieser Rechner es schafft."),
    remove: bool = typer.Option(False, "--remove", help="Unsloth Studio wieder löschen."),
) -> None:
    """Richtet Unsloth Studio ein: Damit erstellt Aquaticy Bilder und Videos."""
    from aquaticy import unsloth_setup

    load_env()
    data_dir = get_settings().data_dir
    try:
        if remove:
            unsloth_setup.entfernen(data_dir)
            console.print("Unsloth Studio ist gelöscht. Geladene Modelle liegen noch im Ordner "
                          "von Hugging Face (~/.cache/huggingface).")
            return
        if auto and not unsloth_setup.faellig(data_dir):
            grund = "" if unsloth_setup.abgeschaltet() or unsloth_setup.eingerichtet(data_dir) \
                else unsloth_setup.hindernis(data_dir, von_selbst=True)
            if grund:
                console.print(f"[yellow]Bilder und Videos:[/yellow] {_roh(grund)}")
                if not unsloth_setup.hindernis(data_dir):  # nur zu wenig Speicher
                    console.print("[dim]Trotzdem versuchen: aquaticy install-unsloth[/dim]")
            return
        console.print("[bold]Unsloth Studio einrichten[/bold] [dim](für Bilder und Videos, rund "
                      "2 GB, ein paar Minuten)[/dim]")
        version = unsloth_setup.einrichten(
            data_dir, lambda schritt: console.print(f"  [dim]{_roh(schritt)}[/dim]"))
    except unsloth_setup.SetupFehler as exc:
        console.print(f"[yellow]Nicht eingerichtet.[/yellow] {_roh(str(exc))}")
        console.print("[dim]Noch einmal: aquaticy install-unsloth[/dim]")
        raise typer.Exit(code=1) from exc
    except KeyboardInterrupt:
        console.print("\n[yellow]Unterbrochen.[/yellow] Beim nächsten Start macht Aquaticy weiter.")
        raise typer.Exit(code=1) from None
    console.print(f"[green]Bereit:[/green] Unsloth Studio {_roh(version)}. Wähle in der "
                  "Oberfläche unter „Bilder und Videos“ ein Modell.")


def _ollama_beim_start(settings: Any) -> list[str]:
    """Beim Start von `aquaticy web`: was hat Ollama gerade? (11.3.0 Luna)

    Jeder Start fragt neu -- ein Modell, das seit dem letzten Mal mit
    `ollama pull` dazukam, steht damit gleich in der Auswahl (die fragt beim
    Oeffnen ohnehin jedes Mal live). Ist das Hauptmodell lokal und Ollama
    installiert, laeuft aber nicht, wird es gestartet: sonst antwortete die
    erste Frage mit einem Verbindungsfehler. Gibt die gefundenen Namen zurueck.
    """
    from urllib.parse import urlsplit

    from aquaticy import local_model as lm
    from aquaticy.system import model_usable, ollama_base

    basis = ollama_base(settings)
    lokal = any(lm.local_name(str(getattr(settings, attr, "") or ""))
                for attr in ("model", "vision_model", "subagent_model", "code_model"))
    try:
        laeuft = lm.server_running(basis, timeout=2.0)
        hier = urlsplit(basis).hostname in ("localhost", "127.0.0.1", "::1")
        if not laeuft and lokal and hier and lm.ollama_binary() is not None:
            with console.status("  starte Ollama ..."):
                laeuft = lm.start_server(basis, wait_seconds=15.0)
        modelle = lm.installed_models(basis) if laeuft else []
    except Exception:
        return []
    if modelle:
        namen = ", ".join(modelle[:6]) + (f" und {len(modelle) - 6} weitere"
                                         if len(modelle) > 6 else "")
        console.print(f"[green]Ollama:[/green] {len(modelle)} "
                      f"{'Modell' if len(modelle) == 1 else 'Modelle'} [dim]({namen})[/dim]")
    elif laeuft and lokal:
        console.print("[yellow]Ollama:[/yellow] läuft, aber ohne Modell – "
                      "[bold]aquaticy install-model[/bold] lädt eins.")
    elif lokal:
        console.print("[yellow]Ollama:[/yellow] nicht erreichbar – das lokale Modell antwortet "
                      "erst, wenn Ollama läuft ([bold]ollama serve[/bold]).")
    if lokal and modelle and not model_usable(settings, settings.model, modelle):
        console.print(f"[yellow]Hinweis:[/yellow] {settings.model} ist in Ollama nicht "
                      "installiert. In der Oberfläche ein anderes Modell wählen.")
    return modelle


def _ollama_basis() -> str:
    from aquaticy.local_model import native_base
    from aquaticy.system import ollama_base

    return native_base(ollama_base(get_settings()))


def _ensure_ollama(assume_yes: bool = False) -> bool:
    """Sorgt dafür, dass Ollama installiert ist und läuft.

    Der Installationsbefehl wird immer angezeigt und muss bestaetigt werden --
    hier laedt nichts ungefragt etwas aus dem Netz und fuehrt es aus.
    """
    from aquaticy import local_model as lm

    basis = _ollama_basis()
    if lm.server_running(basis):
        console.print("  [green]Ollama erreichbar.[/green]")
        return True
    from urllib.parse import urlsplit

    if urlsplit(basis).hostname not in {"localhost", "127.0.0.1", "::1"}:
        console.print("Der eingestellte Ollama-Server ist nicht erreichbar.", markup=False)
        return False
    if lm.ollama_binary() is None:
        command = lm.install_command()
        if command is None:
            console.print(f"[yellow]Ollama fehlt.[/yellow] {lm.install_hint()}")
            return False
        console.print("\n[bold]1. Ollama installieren[/bold]")
        console.print("  [dim]Ollama fehlt. Dieser Befehl würde ausgeführt:[/dim]")
        shown = " ".join(command)
        console.print(f"  [cyan]{shown}[/cyan]")
        if not (assume_yes or typer.confirm("  Ausführen?", default=True)):
            console.print(f"  [dim]Abgebrochen. Von Hand: {lm.install_hint()}[/dim]")
            return False
        if not lm.install_ollama():
            console.print("[red]Installation fehlgeschlagen.[/red]")
            return False
        if lm.ollama_binary() is None:
            console.print("[red]Ollama wurde nach der Installation nicht gefunden.[/red] "
                          "Prüf den Programmpfad und starte die Einrichtung neu.")
            return False
        console.print("  [green]Ollama installiert.[/green]")
    else:
        console.print(
            f"\n[bold]1. Ollama[/bold]  [green]gefunden[/green] [dim]({lm.ollama_binary()})[/dim]"
        )

    console.print("\n[bold]2. Server[/bold]")
    with console.status("  starte ollama serve ..."):
        started = lm.start_server(basis)
    if not started:
        console.print(
            "  [red]Server startet nicht.[/red] Starte ihn von Hand: [bold]ollama serve[/bold]"
        )
        return False
    console.print("  [green]Ollama erreichbar.[/green]")
    return True


def _pick_local_model(
    models, recommended, already: set[str], label: str, assume_yes: bool = False
) -> str:
    """Zeigt eine Modellauswahl und gibt den gewaehlten Ollama-Namen zurueck.

    Mit *assume_yes* wird nicht gefragt, sondern die Empfehlung genommen --
    sonst haenge `--yes` an einer Rückfrage, die es gerade abschalten soll.
    """
    if assume_yes:
        console.print(f"  [dim]Ohne Rückfrage gewählt:[/dim] [bold]{recommended.name}[/bold]")
        return recommended.name
    table = Table(show_header=True, box=None, header_style="dim")
    table.add_column(" ", style="cyan", no_wrap=True)
    table.add_column(label)
    table.add_column("Größe", justify="right")
    table.add_column("Kann")
    table.add_column("")
    for index, candidate in enumerate(models, start=1):
        marker = []
        if candidate.name in already:
            marker.append("[green]geladen[/green]")
        if candidate.name == recommended.name:
            marker.append("[cyan]empfohlen[/cyan]")
        can = []
        if candidate.tools:
            can.append("Suche")
        if candidate.vision:
            can.append("Bilder")
        table.add_row(
            str(index),
            candidate.name,
            f"~{candidate.size_gb} GB",
            "+".join(can),
            f"{candidate.note} {' '.join(marker)}".strip(),
        )
    console.print(table)
    default_index = str(list(models).index(recommended) + 1)
    answer = typer.prompt("  Auswahl (oder eigener Ollama-Name)", default=default_index).strip()
    if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(models):
        return models[int(answer) - 1].name
    return answer


def _note_size(name: str, budget: float | None) -> None:
    """Weist darauf hin, wenn ein Modell knapp werden koennte.

    Es bleibt bei einem Hinweis: Was installiert wird, entscheidet der
    Nutzer. Die Hardware liefert nur Empfehlungen, keine Sperren – ein
    Modell läuft notfalls auch teilweise auf der CPU, das ist langsam,
    aber nicht verboten.
    """
    from aquaticy import local_model as lm

    warning = lm.too_big(name, budget)
    if warning:
        console.print(f"  [yellow]Hinweis:[/yellow] {warning}")
        console.print("  [dim]Wird trotzdem geladen – du hast es so gewählt.[/dim]")


def _pull_if_needed(name: str, already: set[str]) -> bool:
    """Laedt *name*, falls noch nicht vorhanden. `False` bei Fehler."""
    from aquaticy import local_model as lm

    if name in already:
        console.print(f"  [green]{name} ist bereits geladen.[/green]")
        return True
    console.print(f"  Lade [bold]{name}[/bold] – das dauert beim ersten Mal.")
    try:
        with console.status(f"  ollama pull {name} ...") as status:
            for line in lm.pull_model(name, base_url=_ollama_basis()):
                status.update(f"  {line[:90]}")
    except lm.LocalModelError as exc:
        console.print(f"  [red]{exc}[/red]")
        console.print(
            "  [dim]Gibt es den Namen noch? Katalog: https://ollama.com/library[/dim]"
        )
        return False
    size = lm.model_size_gb(name, base_url=_ollama_basis())
    suffix = f" [dim]({size} GB)[/dim]" if size else ""
    console.print(f"  [green]geladen[/green]{suffix}")
    return True


def _run_subagent_setup(model_name: str = "", assume_yes: bool = False) -> str:
    """Richtet ein leichtes Modell für die Subagenten ein.

    Sie bearbeiten eng umrissene Teilfragen – dafür reicht ein kleines
    Modell, und es läuft neben dem Hauptmodell im Speicher.
    """
    from aquaticy import local_model as lm

    console.print("\n[bold]6. Modell für die Subagenten[/bold] [dim](optional)[/dim]")
    console.print(
        "  [dim]Teilfragen sind eng umrissen – ein kleines Modell reicht dafür "
        "und läuft neben dem Hauptmodell.[/dim]"
    )
    if not (model_name or assume_yes) and not typer.confirm(
        "  Eigenes, leichtes Modell dafür laden?", default=True
    ):
        console.print("  [dim]Übersprungen – die Subagenten nutzen das Hauptmodell.[/dim]")
        return ""

    already = set(lm.installed_models(_ollama_basis()))
    if model_name:
        chosen = model_name
        _note_size(chosen, lm.usable_memory_gb())
    else:
        main = lm.known_model(_current_main_model())
        recommended = lm.recommend_subagent_model(lm.usable_memory_gb(), main)
        chosen = _pick_local_model(
            lm.SUBAGENT_MODELS, recommended, already, "Subagenten-Modell", assume_yes
        )

    if not _pull_if_needed(chosen, already):
        return ""

    model_id = f"{lm.MODEL_PREFIX}/{chosen}"
    lm.free_memory(_ollama_basis())
    console.print("  [dim]Tool-Calling prüfen ...[/dim]")
    works, detail = lm.verify_tool_calling(model_id, api_base=_ollama_basis())
    if works:
        console.print(f"  [green]OK[/green]  {detail}")
        return model_id
    console.print(f"  [red]FEHLER[/red]  {detail}")
    console.print(
        "  [yellow]Ohne Werkzeugaufrufe kann ein Subagent nicht recherchieren.[/yellow] "
        "[dim]Die Subagenten nutzen weiter das Hauptmodell.[/dim]"
    )
    return ""


_MAIN_MODEL_NAME = ""


def _current_main_model() -> str:
    return _MAIN_MODEL_NAME


def _run_vision_setup(
    model_name: str = "", assume_yes: bool = False, main_can_see: bool = False
) -> str:
    """Richtet ein lokales Vision-Modell ein. Gibt die Modell-ID zurueck, sonst "".

    Vision-Modelle brauchen kein Tool-Calling – sie beschreiben nur, was auf
    dem Bild zu sehen ist. Die Recherche danach macht das Hauptmodell.
    """
    from aquaticy import local_model as lm

    console.print("\n[bold]5. Vision-Modell[/bold] [dim](für aquaticy --image und /image)[/dim]")
    if main_can_see:
        console.print(
            "  [green]Das Hauptmodell kann selbst Bilder ansehen[/green] – "
            "kein zweites Modell nötig."
        )
        return ""
    if not (model_name or assume_yes) and not typer.confirm(
        "  Auch Bilder als Eingabe nutzen?", default=True
    ):
        console.print("  [dim]Übersprungen. Später: aquaticy install-model --vision-only[/dim]")
        return ""

    already = set(lm.installed_models(_ollama_basis()))
    if model_name:
        chosen = model_name
        _note_size(chosen, lm.usable_memory_gb())
    else:
        recommended = lm.recommend_vision_model(lm.usable_memory_gb())
        chosen = _pick_local_model(
            lm.VISION_MODELS, recommended, already, "Vision-Modell", assume_yes
        )

    if not _pull_if_needed(chosen, already):
        return ""

    model_id = f"{lm.MODEL_PREFIX}/{chosen}"

    freed = lm.free_memory(_ollama_basis())
    if freed:
        console.print(f"  [dim]Speicher freigegeben: {', '.join(freed)}[/dim]")

    console.print("  [dim]Sehtest: das Modell bekommt ein rotes Bild gezeigt.[/dim]")
    with console.status("  teste ..."):
        works, detail = lm.verify_vision(model_id, api_base=_ollama_basis())
    if works:
        console.print(f"  [green]OK[/green]  {detail}")
        return model_id

    console.print(f"  [red]FEHLER[/red]  {detail}")

    if lm.resource_problem(detail) and not model_name:
        smaller = min(lm.VISION_MODELS, key=lambda candidate: candidate.size_gb)
        if smaller.name != chosen:
            console.print(
                f"  [yellow]Zu wenig Speicher für {chosen}.[/yellow] "
                f"[bold]{smaller.name}[/bold] ist mit ~{smaller.size_gb} GB deutlich kleiner."
            )
            if assume_yes or typer.confirm(f"  Stattdessen {smaller.name} nehmen?", default=True):
                return _run_vision_setup(smaller.name, assume_yes=True)
        console.print(
            "  [dim]Sonst: andere Programme schließen, oder in der .env "
            "OLLAMA_KEEP_ALIVE=0 setzen, damit Ollama Modelle sofort entlädt.[/dim]"
        )
        return ""

    if assume_yes or typer.confirm("  Trotzdem eintragen?", default=False):
        return model_id
    return ""


def _run_local_setup(
    model_name: str = "", assume_yes: bool = False, *, ollama_ready: bool = False
) -> str:
    """Richtet ein lokales Modell ein. Gibt die Modell-ID zurueck, sonst "".

    Der Ablauf: Ollama finden oder installieren, Server starten, Modell laden,
    Tool-Calling an einem echten Aufruf prüfen.
    """
    from aquaticy import local_model as lm

    console.print(
        Panel.fit(
            "[bold]Lokales Modell einrichten[/bold]\n"
            "[dim]Läuft komplett auf diesem Rechner – kein API-Key, kein Konto.[/dim]",
            border_style="cyan",
        )
    )

    if not ollama_ready and not _ensure_ollama(assume_yes=assume_yes):
        return ""

    console.print("\n[bold]3. Modell[/bold]")
    memory = lm.total_memory_gb()
    vram = lm.gpu_vram_gb()
    gpu = lm.gpu_hint()
    if gpu:
        console.print(f"  [dim]GPU: {gpu}[/dim]")
    if memory:
        console.print(f"  [dim]Arbeitsspeicher: {memory} GB[/dim]")
    budget = lm.usable_memory_gb()
    if budget:
        quelle = "VRAM" if vram else "Arbeitsspeicher, ohne GPU"
        console.print(f"  [dim]Nutzbar für Modelle: {budget} GB ({quelle})[/dim]")

    already = set(lm.installed_models(_ollama_basis()))
    if model_name:
        chosen = model_name
        _note_size(chosen, budget)
    else:
        main, _, why = lm.plan_setup(budget)
        console.print(f"  [cyan]{why}[/cyan]")

        candidates = tuple(lm.DUAL_MODELS) + tuple(lm.LOCAL_MODELS)
        chosen = _pick_local_model(candidates, main, already, "Modell", assume_yes)
        _note_size(chosen, budget)

    if not _pull_if_needed(chosen, already):
        return ""

    global _MAIN_MODEL_NAME
    _MAIN_MODEL_NAME = chosen
    model_id = f"{lm.MODEL_PREFIX}/{chosen}"
    lm.free_memory(_ollama_basis())
    console.print("\n[bold]4. Tool-Calling prüfen[/bold]")
    console.print("  [dim]Ohne Werkzeugaufrufe kann der Agent weder suchen noch lesen.[/dim]")
    with console.status("  teste ..."):
        works, detail = lm.verify_tool_calling(model_id, api_base=_ollama_basis())
    if works:
        console.print(f"  [green]OK[/green]  {detail}")
    else:
        console.print(f"  [red]FEHLER[/red]  {detail}")
        console.print(
            "  [yellow]Dieses Modell kann keine Werkzeuge aufrufen.[/yellow] "
            "Nimm ein anderes aus der Liste – Aquaticy AI würde sonst aus dem "
            "Gedächtnis antworten statt aus dem Web."
        )
        if not (assume_yes or typer.confirm("  Trotzdem eintragen?", default=False)):
            return ""

    return model_id


@app.command("install-model")
def install_model_command(
    model: str = typer.Option("", "--model", "-m", help="Ollama-Modellname, z.B. qwen2.5:7b."),
    vision_model: str = typer.Option(
        "", "--vision-model", help="Vision-Modell, z.B. llava:7b."
    ),
    vision: bool = typer.Option(
        True, "--vision/--no-vision", help="Auch ein Vision-Modell einrichten."
    ),
    vision_only: bool = typer.Option(
        False, "--vision-only", help="Nur das Vision-Modell einrichten."
    ),
    subagent_model: str = typer.Option(
        "", "--subagent-model", help="Leichtes Modell für die Subagenten, z.B. qwen3:1.7b."
    ),
    subagents: bool = typer.Option(
        True, "--subagents/--no-subagents", help="Eigenes Modell für die Subagenten laden."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Rückfragen überspringen."),
    env_file: Path | None = typer.Option(None, "--env-file", help="Zieldatei für die .env."),
) -> None:
    """Installiert lokale Modelle und trägt sie ein – ohne API-Key."""
    from aquaticy.local_model import env_values, vision_env_values

    values: dict[str, str] = {}

    if vision_only:
        if not _ensure_ollama(assume_yes=yes):
            raise typer.Exit(code=1)
        vision_id = _run_vision_setup(vision_model, assume_yes=True)
        if not vision_id:
            raise typer.Exit(code=1)
        values.update(vision_env_values(vision_id))
    else:
        model_id = _run_local_setup(model, assume_yes=yes)
        if not model_id:
            raise typer.Exit(code=1)
        values.update(env_values(model_id, _ollama_basis()))

        from aquaticy.local_model import DUAL_MODELS

        bare = model_id.split("/", 1)[-1]
        main_can_see = any(candidate.name == bare for candidate in DUAL_MODELS)
        if main_can_see:
            values.update(vision_env_values(model_id))

        if not main_can_see and (vision_model or (vision and not yes)):
            vision_id = _run_vision_setup(vision_model, assume_yes=yes)
            if vision_id:
                values.update(vision_env_values(vision_id))
        elif main_can_see:
            _run_vision_setup(assume_yes=True, main_can_see=True)

        if subagent_model or (subagents and not yes):
            helper = _run_subagent_setup(subagent_model, assume_yes=yes)
            if helper:
                values["AQUATICY_SUBAGENT_MODEL"] = helper

    target = env_file or find_env_file() or DEFAULT_ENV_PATH
    written = write_env_file(values, target)
    reset_settings_cache()

    lines = [f"{key.removeprefix('AQUATICY_')}: [bold cyan]{value}[/bold cyan]"
             for key, value in values.items() if key.endswith("MODEL")]
    console.print(
        Panel.fit(
            "\n".join(lines)
            + f"\nEingetragen in [cyan]{written}[/cyan]\n\n"
            "Loslegen:\n"
            "  [bold]aquaticy[/bold]                     Chat\n"
            "  [bold]aquaticy web[/bold]                 Oberfläche im Browser\n"
            '  [bold]aquaticy "deine Frage"[/bold]       einmalige Recherche\n'
            + (
                "  [bold]aquaticy --image foto.jpg[/bold]  Bild als Ausgangspunkt"
                if "AQUATICY_VISION_MODEL" in values
                else ""
            ),
            title="fertig",
            border_style="green",
        )
    )


HELP_TEXT = """\
[bold]Slash-Befehle (Terminal und Website)[/bold]
  [cyan]/location <ort>[/cyan]      Ortsfilter setzen (leer = aufheben)
  [cyan]/model <name>[/cyan]        Modell wechseln, z.B. mistral/mistral-large-latest
  [cyan]/max <frage>[/cyan]         mit voller Mannschaft recherchieren (Pro-Modus)
  [cyan]/export html|md|csv[/cyan]  Recherche dieser Sitzung speichern
  [cyan]/bild <beschreibung>[/cyan] Ein Bild erstellen (mit Unsloth Studio)
  [cyan]/video <beschreibung>[/cyan]  Ein Video erstellen, z.B. mit „30 Sekunden“
  [cyan]/sprache <text>[/cyan]      Eine Audiodatei erstellen
  [cyan]/image <pfad>[/cyan]        Bild beschreiben lassen und danach recherchieren
  [cyan]/history[/cyan]             Frühere Recherchen anzeigen
  [cyan]/notes[/cyan]               Merkzettel anzeigen; Website: delete <Nr>, clear
  [cyan]/clear[/cyan]               Gesprächsverlauf verwerfen
  [cyan]/memory[/cyan]              Langzeitspeicher anzeigen
  [cyan]/forget[/cyan]              Langzeitspeicher leeren
  [cyan]/uploads \\[clear][/cyan]     Hochgeladenes anzeigen oder löschen
  [cyan]/help[/cyan]                Diese Übersicht
  [cyan]/quit, /exit, /q[/cyan]     Terminal beenden; im Browser Fenster schließen
  [cyan]/<plugin> <text>[/cyan]     Ein eingeschaltetes Plugin nutzen, z.B. /code-review,
                         /security-review, /github, /wetter (Add-ons)

[bold]Terminal-Befehle[/bold]
  aquaticy chat                 Interaktiver Chat
  aquaticy setup                Ersteinrichtung
  aquaticy config               Konfiguration zeigen
  aquaticy search               Websuche
  aquaticy fetch                Webseite lesen
  aquaticy cache                Cache verwalten
  aquaticy version              Versionsnummer
  aquaticy sandbox              Sandbox-Status
  aquaticy list                 Konten und Nutzung
  aquaticy remove KONTONAME     Konto und private Daten löschen
  aquaticy ban                  Konto oder Adresse sperren
  aquaticy unban                Konto oder Adresse freigeben
  aquaticy aiguard              Satz wie Ai-guard einstufen / Vorfälle eines Kontos
  aquaticy ultra-code           Einrichtungscode für das Konto anzeigen
  aquaticy notes                Notizen verwalten
  aquaticy history              Verlauf anzeigen
  aquaticy web                  Browseroberfläche starten
  aquaticy google               Google-Verbindung verwalten
  aquaticy connect-ha           Home Assistant verbinden
  aquaticy lan                  LAN-Funktionen
  aquaticy install-browser      Browser einrichten
  aquaticy install-model        Lokales Modell einrichten
  aquaticy quantize [MODELL]    lokales Modell verkleinern (--stufe q4_K_M, --use)
  aquaticy install-vm           Podman für die virtual machine einrichten
  aquaticy account              Dein Konto: anlegen oder Passwort neu setzen
  aquaticy install-messenger    WhatsApp und Signal direkt verbinden (ohne virtual machine)
  aquaticy install-unsloth      Bilder und Videos einrichten (--remove löscht es wieder)
  aquaticy export               Recherchen exportieren
  aquaticy cluster              Server-Verbund: Anfrage annehmen (Code vom Master) oder no
  aquaticy website              eigene Domain: Stand, setup, remove
  aquaticy stop                 laufende Aquaticy-Server beenden (auch im Hintergrund)
  aquaticy voice                lokale Sprachnachrichten einrichten; --disable schaltet sie aus
  aquaticy secure-pro           defensive Netzprüfung einrichten; --disable schaltet sie aus
  aquaticy update               neue Fassung suchen und nach deinem Ja installieren
"""


def _banner(settings: Settings) -> Panel:
    location = _roh(settings.location or "kein Ortsfilter")
    return Panel.fit(
        f"[bold]Aquaticy AI[/bold] [dim]{VERSION_LABEL}[/dim]\n"
        f"[dim]Modell {settings.model} · Suche {settings.search_backend} · {location}[/dim]\n"
        "[dim]Frag einfach los. /help zeigt die Befehle.[/dim]",
        border_style="cyan",
    )


def _apply_overrides(
    settings: Settings, location: str, lang: str, country: str, model: str, max_calls: int
) -> None:
    if location:
        settings.location = location
    if lang:
        settings.lang = lang.lower()
    if country:
        settings.country = country.lower()
    if model:
        settings.model = model
    if max_calls:
        settings.max_tool_calls = max_calls


def _warn_if_unconfigured(settings: Settings) -> None:
    problems = settings.missing_requirements()
    if problems:
        console.print(
            Panel.fit(
                "\n".join(problems)
                + "\n\nRichte aquaticy mit [bold]aquaticy setup[/bold] ein."
                + "\n[dim]Keinen API-Key? [bold]aquaticy install-model[/bold] richtet ein "
                "lokales Modell ein – läuft ohne Key und ohne Konto.[/dim]",
                title="Konfiguration unvollständig",
                border_style="red",
            )
        )
        raise typer.Exit(code=1)


def _record_turn(turns: list, question: str, result) -> None:
    from aquaticy.export import Turn

    turns.append(
        Turn(
            question=question,
            answer=result.answer,
            sources=result.sources,
            products=result.products,
            searches=result.searches,
            skipped=result.skipped,
        )
    )


def _schreibfehler(exc: OSError) -> str:
    """Warum sich eine Datei nicht anlegen liess, in einem Satz."""
    if exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return "In diesen Ordner darfst du nicht schreiben. Nimm einen anderen."
    if exc.errno == errno.ENOSPC:
        return "Der Speicher ist voll."
    return "Diesen Ordner gibt es nicht. Nimm einen anderen."


def _do_export(turns: list, fmt: str, settings: Settings) -> None:
    from aquaticy.export import export

    try:
        path = export(
            turns,
            fmt,
            directory=Path.cwd(),
            with_images=settings.download_images,
        )
    except ValueError as exc:
        console.print(f"[yellow]{_roh(exc)}[/yellow]")
        return
    except OSError as exc:  # 20.2.5: kein Schreibrecht, Platte voll -- der Chat laeuft weiter
        console.print(f"[yellow]Nicht gespeichert. {_schreibfehler(exc)}[/yellow]")
        return
    console.print(f"[green]Gespeichert:[/green] {_roh(path)}")


def _dateien_ablegen(agent: Any, result: Any) -> None:
    """20.3.0: Dateien aus der Antwort landen im Terminal in ``./exports``, nie ueber andere."""
    from aquaticy import dateien

    for eintrag in getattr(result, "files", None) or ():
        datei = dateien.laden(agent.settings.data_dir, eintrag.get("id"))
        if datei is None:
            continue
        _in_exports(datei[0], datei[1], "Datei")


def _in_exports(name: str, daten: bytes, was: str) -> None:
    """Schreibt nach ``./exports`` -- mit einer Nummer, wenn es den Namen schon gibt."""
    ordner, stamm, punkt = Path("exports"), Path(name).stem, Path(name).suffix
    try:
        ordner.mkdir(exist_ok=True)
        for nummer in range(1, 1000):
            ziel = ordner / (name if nummer == 1 else f"{stamm}-{nummer}{punkt}")
            try:
                with ziel.open("xb") as neu:
                    neu.write(daten)
                break
            except FileExistsError:
                continue
    except OSError as exc:
        console.print(f"[yellow]Nicht gespeichert. {_schreibfehler(exc)}[/yellow]")
        return
    console.print(f"[green]{was}:[/green] {_roh(ziel)}")


def _erstelltes_ablegen(agent: Any, result: Any) -> None:
    """21.0.0: Bilder, Videos und Audiodateien landen im Terminal auch in ``./exports``."""
    from aquaticy.media import load_snapshot

    for bild in getattr(result, "visuals", None) or ():
        if bild.get("kind") != "erstellt":
            continue
        geladen = load_snapshot(agent.settings.data_dir, str(bild.get("media_id") or ""))
        if geladen is None:
            continue
        art = {"video": "Video", "audio": "Audio"}.get(geladen[1].partition("/")[0], "Bild")
        ende = str(bild["media_id"]).rpartition(".")[2]
        _in_exports(f"aquaticy-{art.lower()}.{ende}", geladen[0], art)


def _karten_zeigen(agent: Any, result: Any) -> None:
    """21.2.0: Das Terminal zeigt keine Karte, aber den Link dazu."""
    from aquaticy import maps_chat

    for v in getattr(result, "visuals", None) or ():
        if v.get("kind") == "karte":
            console.print(f"In Aquaticy Maps öffnen: {maps_chat.ziel(agent.settings, v)}",
                          markup=False, highlight=False, soft_wrap=True, style="blue")


def _run_turn(agent, renderer, question: str, stream: bool, show_images: bool,
              **optionen: object) -> object:
    """Eine Frage durchlaufen lassen und die Ausgabe erzeugen."""
    renderer.reset()
    console.print()
    if getattr(agent, "toolbox", None) is not None:
        agent.toolbox.files_allowed = True  # 20.3.0
    result = agent.ask(question, stream=stream, **optionen)
    if not stream:
        renderer.print_answer(result.answer)
    if result.error:
        from rich.markup import escape

        from aquaticy.render import ohne_steuerzeichen

        console.print(f"[red]Fehler:[/red] {escape(ohne_steuerzeichen(str(result.error)))}")
        return result
    if result.products:
        from aquaticy.render import print_products

        print_products(console, result.products, show_images=show_images)
    if show_images and result.visuals:
        from aquaticy.render import print_visuals

        print_visuals(console, result.visuals,
                      getattr(getattr(agent, "settings", None), "data_dir", None))
    _dateien_ablegen(agent, result)
    _erstelltes_ablegen(agent, result)
    _karten_zeigen(agent, result)
    console.print()
    return result


@contextlib.contextmanager
def _nur_diese_antwort(agent: Any, renderer: Any) -> Iterator[None]:
    """Strg+C beendet nur diese eine Zeile -- der Chat und sein Verlauf bleiben (20.2.5).

    Vorher war bei /image der ganze Chat weg. Bei einem Plugin blieb ein halber Werkzeugaufruf
    im Verlauf stehen, und der Anbieter lehnte danach jede Frage ab.
    """
    verlauf = getattr(agent, "messages", None)
    vorher = len(verlauf) if isinstance(verlauf, list) else -1
    try:
        yield
    except KeyboardInterrupt:
        renderer.reset()
        if vorher >= 0 and isinstance(getattr(agent, "messages", None), list):
            del agent.messages[vorher:]
        console.print("\n[yellow]Abgebrochen.[/yellow]")


def _plugin_options(line: str, settings: object) -> dict[str, object] | None:
    """``/code-review ...``, ``/github ...`` – ein Plugin im Terminal (11.0.0 Luna).

    Returns: None (kein Plugin), {} (nur erklaert, wie es geht) oder die
    Optionen für genau diesen einen Turn.
    """
    from aquaticy import plugins

    turn = plugins.match(line, settings, True)
    if turn is None:
        return None
    auftrag = turn.argument or plugins.DEFAULT_QUESTIONS.get(turn.addon, "")
    if not auftrag:
        from rich.markdown import Markdown

        console.print(Markdown(plugins.usage(turn.addon)))
        return {}
    optionen: dict[str, object] = {
        "plugin_prompt": plugins.prompt(turn, auftrag, settings, True),
        "structured": False, "recheck": False,
    }
    if turn.mode:
        optionen["mode"] = turn.mode
    if turn.online is not None:
        optionen["online"] = turn.online
    if turn.sandbox is not None:
        optionen["sandbox"] = turn.sandbox
    return optionen


def _plugin_turn(agent, renderer, line: str, optionen: dict[str, object], stream: bool,
                 show_images: bool) -> object:
    """Ein Plugin-Turn – danach arbeitet der Chat wie vorher weiter."""
    felder = ("mode", "structured", "recheck", "online", "sandbox")
    vorher = {feld: getattr(agent, feld, None) for feld in felder}
    try:
        return _run_turn(agent, renderer, line, stream, show_images, **optionen)
    finally:
        if any(getattr(agent, feld, None) != wert for feld, wert in vorher.items()):
            for feld, wert in vorher.items():
                setattr(agent, feld, wert)
            with contextlib.suppress(Exception):
                agent._refresh_system()


@app.command("quantize")
def quantize_command(
    model: str = typer.Argument("", help="Ollama-Modell, z.B. llama3.1:8b-instruct-fp16. "
                                         "Leer: das lokale Hauptmodell."),
    stufe: str = typer.Option("", "--stufe", "-s", help="q8_0, q4_K_M oder q4_K_S."),
    use: bool = typer.Option(False, "--use", help="Die Kopie danach als Hauptmodell nehmen."),
) -> None:
    """Verkleinert ein lokales Ollama-Modell (z. B. von 16 auf 4 Bit). Das Original bleibt."""
    from aquaticy.config import provider_of
    from aquaticy.quantisierung import QuantError, quantisieren, ziel_name

    settings = get_settings()
    stufe = (stufe or settings.quantization or "q4_K_M").strip()
    modell = (model or "").strip()
    anbieter = "ollama_chat"
    if not modell:
        haupt = str(settings.model or "")
        if provider_of(haupt) not in ("ollama", "ollama_chat"):
            console.print("[red]Dein Hauptmodell läuft nicht lokal. Nenn ein Ollama-Modell.[/red]")
            raise typer.Exit(code=1)
        anbieter, _, modell = haupt.partition("/")
        basis = settings.ollama_base(haupt)
    else:
        basis = _ollama_basis()
    try:
        for status in quantisieren(modell, stufe, basis):
            console.print(f"  {status}")
    except QuantError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None
    ziel = f"{anbieter}/{ziel_name(modell, stufe)}"
    console.print(f"[green]Fertig:[/green] {ziel}")
    if use:
        write_env_file({"AQUATICY_MODEL": ziel}, find_env_file() or DEFAULT_ENV_PATH)
        reset_settings_cache()
        console.print("Ab jetzt ist das dein Hauptmodell.")


@app.command("chat")
def chat_command(
    question: str | None = typer.Argument(
        None, help="Einmalige Frage. Ohne Angabe startet der Chat."
    ),
    location: str = typer.Option("", "--location", "-L", help="Ortsfilter, z.B. Mönchengladbach."),
    lang: str = typer.Option("", "--lang", help="Sprache der Suche, z.B. de."),
    country: str = typer.Option("", "--country", help="Land der Suche, z.B. de."),
    model: str = typer.Option("", "--model", "-m", help="Modell im LiteLLM-Format."),
    image: Path | None = typer.Option(None, "--image", help="Bild als Ausgangspunkt."),
    max_calls: int = typer.Option(0, "--max-calls", min=0,
                                  help="Werkzeug-Budget (Default 20)."),
    stream: bool = typer.Option(True, "--stream/--no-stream", help="Antwort streamen."),
    show_images: bool = typer.Option(
        True, "--images/--no-images", help="Produktbilder im Terminal anzeigen."
    ),
    download_images: bool = typer.Option(
        False, "--download-images", help="Bilder beim Export mitspeichern."
    ),
) -> None:
    """Startet den Chat – oder beantwortet mit Argument eine einzelne Frage."""
    from aquaticy.agent import Agent
    from aquaticy.render import ChatRenderer

    settings = get_settings()
    _apply_overrides(settings, location, lang, country, model, max_calls)
    settings.download_images = download_images
    _warn_if_unconfigured(settings)
    if settings.model.startswith(("ollama/", "ollama_chat/")):
        _ollama_beim_start(settings)

    cache = Cache(settings.db_path, settings.cache_ttl_hours)
    renderer = ChatRenderer(console, show_images=show_images)
    agent = Agent(settings, cache=cache, on_event=renderer.handle)
    turns: list = []

    try:
        prefix = ""
        if image is not None:
            beschreibung = _describe_image(agent, image)
            if beschreibung is None:
                raise typer.Exit(code=1)
            prefix = beschreibung

        if question:
            full = f"{prefix}\n\n{question}".strip() if prefix else question
            result = _run_turn(agent, renderer, full, stream, show_images)
            _record_turn(turns, question, result)
            if getattr(result, "error", ""):
                raise typer.Exit(code=1)  # 20.2.5: ein Skript hielt den Fehler fuer eine Antwort
            return

        agent.set_ask_handler(_console_ask)

        threading.Thread(target=_preload_llm, daemon=True).start()
        console.print(_banner(settings))
        _unsloth_beim_start(settings)
        if prefix:
            with _nur_diese_antwort(agent, renderer):
                result = _run_turn(agent, renderer, prefix, stream, show_images)
                _record_turn(turns, "Bildrecherche", result)

        _enable_readline()
        while True:
            try:
                line = console.input("\n[bold cyan]>[/bold cyan] ").strip()
            except (EOFError, KeyboardInterrupt):
                console.print("\n[dim]Bis dann.[/dim]")
                break
            if not line:
                continue

            with _nur_diese_antwort(agent, renderer):
                plugin = _plugin_options(line, settings) if line.startswith("/") else None
                if plugin is not None:
                    if plugin:
                        result = _plugin_turn(agent, renderer, line, plugin, stream, show_images)
                        _record_turn(turns, line, result)
                    continue
                if line.startswith("/") and not _als_frage(line):
                    if _handle_slash(line, agent, settings, turns, renderer, stream, show_images):
                        break
                    continue
                result = _run_turn(agent, renderer, line, stream, show_images)
                _record_turn(turns, line, result)
    finally:
        renderer.reset()
        agent.close()


IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic", ".heif")


def _images_in(directory: Path) -> list[Path]:
    """Bilddateien eines Ordners, neueste zuerst."""
    found = [
        entry
        for entry in directory.iterdir()
        if entry.is_file() and entry.suffix.lower() in IMAGE_SUFFIXES
    ]
    return sorted(found, key=lambda entry: entry.stat().st_mtime, reverse=True)


def _resolve_image(path: Path) -> Path | None:
    """Loest eine Bildangabe auf – Datei oder Ordner.

    Zeigt *path* auf einen Ordner, sucht aquaticy darin nach Bildern: bei genau
    einem nimmt er es, bei mehreren fragt er nach (neueste zuerst).
    """
    target = path.expanduser()

    if target.is_file():
        if target.suffix.lower() not in IMAGE_SUFFIXES:
            console.print(f"[red]{_roh(target.name)} ist kein Bild.[/red]")
            console.print(f"[dim]Bilder sind: {', '.join(IMAGE_SUFFIXES)}[/dim]")
            return None
        return target

    if target.is_dir():
        images = _images_in(target)
        if not images:
            console.print(f"[red]Keine Bilder in {_roh(target)} gefunden.[/red]")
            console.print(f"[dim]Gesucht wurde nach: {', '.join(IMAGE_SUFFIXES)}[/dim]")
            return None
        if len(images) == 1:
            console.print(f"[dim]Ein Bild gefunden: {_roh(images[0].name)}[/dim]")
            return images[0]

        console.print(f"[bold]{len(images)} Bilder in {_roh(target)}[/bold] "
                      "[dim](neueste zuerst)[/dim]")
        table = Table(show_header=False, box=None, pad_edge=False)
        table.add_column(style="cyan", no_wrap=True)
        table.add_column()
        table.add_column(style="dim", justify="right")
        for index, image in enumerate(images[:15], start=1):
            when = deutsche_zeit.aus_stempel(image.stat().st_mtime).strftime("%d.%m.%Y %H:%M")
            table.add_row(str(index), _roh(image.name), when)
        console.print(table)
        answer = typer.prompt("  Welches Bild?", default="1").strip()
        if not (answer.isascii() and answer.isdigit()) or not 1 <= int(answer) <= len(images[:15]):
            console.print("[yellow]Keine gültige Auswahl.[/yellow]")
            return None
        return images[int(answer) - 1]

    console.print(f"[red]Bild nicht gefunden: {_roh(target)}[/red]")
    return None


def _describe_image(agent, image: Path) -> str | None:
    """Bild beschreiben lassen; `None` bei Fehler.

    *image* darf eine Datei oder ein Ordner sein – siehe :func:`_resolve_image`.
    """
    resolved = _resolve_image(image)
    if resolved is None:
        return None
    image = resolved
    try:
        with console.status(f"  Sehe mir {_roh(image.name)} an ..."):
            description = agent.describe_image(image)
    except FileNotFoundError as exc:
        console.print(Text(str(exc), style="red"))
        return None
    except (OSError, ValueError):  # 20.2.5: kein Leserecht, kaputt -- der Chat laeuft weiter
        console.print(Text(f"{image.name} lässt sich nicht lesen.", style="red"))
        return None
    except RuntimeError as exc:
        console.print(Text(str(exc), style="red"))
        console.print(
            "[dim]Kann dein Modell überhaupt Bilder sehen? Ein eigenes Vision-Modell "
            "richtet [bold]aquaticy install-model --vision-only[/bold] ein.[/dim]"
        )
        return None
    console.print(Panel(Text(_roh_text(description)), title=Text(f"[Bild] {image.name}"),
                        border_style="cyan"))
    return f"Auf dem Bild ist Folgendes zu sehen:\n{description}"


def _als_frage(line: str) -> bool:
    """Befehle, die der Agent selbst beantwortet: ``/max <frage>``, ``/bild``, ``/video`` und
    ``/sprache``.
    """
    from aquaticy.bilder_chat import befehl

    return befehl(line) is not None or bool(re.match(r"^/max\s+\S", line, re.IGNORECASE))


def _handle_slash(
    line: str,
    agent,
    settings: Settings,
    turns: list,
    renderer,
    stream: bool = True,
    show_images: bool = True,
) -> bool:
    """Führt einen Slash-Befehl aus. Gibt `True` zurueck, wenn beendet werden soll."""
    parts = line[1:].split(None, 1)
    command = parts[0].lower() if parts else ""
    argument = parts[1].strip() if len(parts) == 2 else ""

    if command in ("quit", "exit", "q"):
        console.print("[dim]Bis dann.[/dim]")
        return True

    if command == "help":
        console.print(HELP_TEXT)
    elif command == "max":
        console.print(
            "[bold]/max[/bold] stellt im Pro-Modus die volle Mannschaft auf. "
            "Schreib die Frage dahinter:\n"
            "  [cyan]/max Welche Fahrradläden in Bremen reparieren Lastenräder?[/cyan]\n"
            "[dim]Den Pro-Modus gibt es in der Weboberfläche; im Terminal "
            "recherchiert Aquaticy ohnehin mit allen eingestellten Agenten.[/dim]"
        )
    elif command == "location":
        agent.set_location(argument)
        console.print(
            f"[green]Ortsfilter:[/green] {_roh(argument)}"
            if argument
            else "[green]Ortsfilter aufgehoben.[/green]"
        )
    elif command == "model":
        if not argument:
            console.print(f"Aktuelles Modell: [bold]{_roh(settings.model)}[/bold]")
        else:
            from aquaticy.web import fix_model_id

            fixed = fix_model_id(argument)
            problem = model_problem(fixed, settings.route(fixed)[0])
            if problem:
                console.print(f"[yellow]{_roh(problem)}[/yellow]")
                console.print(f"[dim]Weiter mit {_roh(settings.model)}.[/dim]")
            else:
                agent.set_model(fixed)
                if fixed != argument:
                    console.print(f"[green]Modell:[/green] {_roh(fixed)} "
                                  "[dim](Kürzel ergänzt)[/dim]")
                else:
                    console.print(f"[green]Modell:[/green] {_roh(fixed)}")
    elif command == "export":
        _do_export(turns, argument or "html", settings)
    elif command == "image":
        if not argument:
            console.print("[yellow]Nutzung: /image pfad/zum/bild.jpg[/yellow]")
        else:
            description = _describe_image(agent, Path(argument))
            if description:
                result = _run_turn(agent, renderer, description, stream, show_images)
                _record_turn(turns, f"Bild: {argument}", result)
    elif command == "history":
        history_command(limit=15)
    elif command == "notes":
        notes_command(delete=0, clear=False)
    elif command == "memory":
        _show_memory(settings)
    elif command == "forget":
        _clear_memory(settings)
    elif command == "uploads":
        _show_uploads(settings, argument)
    elif command == "clear":
        agent.clear()
        turns.clear()
        console.print("[green]Verlauf verworfen.[/green]")
    else:
        console.print(f"[yellow]Unbekannter Befehl '/{_roh(command)}'.[/yellow] "
                      "/help zeigt alle.")
    return False


def _open_memory(settings: Settings):
    """Den Langzeitspeicher öffnen."""
    from aquaticy.memory import Memory

    return Memory(settings.db_path, settings.data_dir, settings.memory_key)


def _show_memory(settings: Settings) -> None:
    """Zeigt, was im Langzeitspeicher liegt."""
    if not settings.memory_enabled:
        console.print("[yellow]Der Speicher ist ausgeschaltet.[/yellow]")
        console.print("[dim]Einschalten mit AQUATICY_MEMORY=true in der .env.[/dim]")
        return
    from aquaticy.memory import human_size

    store = _open_memory(settings)
    usage = store.usage()
    entries = store.all_entries(limit=30)
    console.print(
        f"[bold]Speicher[/bold] [dim]{usage['entries']} Notizen · "
        f"{usage['used_mb']} von {usage['limit_mb']} MB ({usage['percent']} %), "
        f"davon {human_size(int(usage['uploads']))} Dateien[/dim]"
    )
    if not entries:
        console.print("[dim]Noch nichts abgelegt.[/dim]")
        return
    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column(style="cyan", no_wrap=True)
    table.add_column()
    for entry in entries:
        table.add_row(_roh(entry.topic or "-"), _roh(entry.text))
    console.print(table)
    mehr = int(usage["entries"]) - len(entries)
    if mehr > 0:
        console.print(f"[dim]… und {mehr} ältere. Alle stehen in den Einstellungen.[/dim]")


def _clear_memory(settings: Settings) -> None:
    """Leert den Langzeitspeicher."""
    if not settings.memory_enabled:
        console.print("[yellow]Der Speicher ist ausgeschaltet.[/yellow]")
        return
    count = _open_memory(settings).clear()
    with contextlib.suppress(Exception):  # 16.0.0: auch die Zaehler fuer Sprache und Ort
        from aquaticy import autoort

        autoort.vergessen(settings.data_dir)
    if count:
        console.print(f"[green]{count} Notizen gelöscht.[/green]")
        console.print("[dim]Hochgeladene Dateien bleiben – /uploads clear.[/dim]")
    else:
        console.print("[dim]Der Speicher war schon leer.[/dim]")


def _show_uploads(settings: Settings, argument: str) -> None:
    """Zeigt Hochgeladenes oder loescht es."""
    from aquaticy.memory import human_size

    store = _open_memory(settings)
    if argument.strip().lower() in ("clear", "loeschen", "löschen", "weg"):
        count, freed = store.clear_uploads()
        if count:
            word = "Datei" if count == 1 else "Dateien"
            console.print(f"[green]{count} {word} gelöscht[/green], {human_size(freed)} frei.")
        else:
            console.print("[dim]Es liegt nichts Hochgeladenes herum.[/dim]")
        return

    folder = settings.data_dir / "uploads"
    files = [item for item in sorted(folder.iterdir())] if folder.is_dir() else []
    files = [item for item in files if item.is_file()]
    if not files:
        console.print("[dim]Es liegt nichts Hochgeladenes herum.[/dim]")
        return
    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column()
    table.add_column(style="dim", justify="right")
    for item in files[-30:]:
        table.add_row(_roh(item.name.split("-", 1)[-1]), human_size(item.stat().st_size))
    console.print(table)
    total = human_size(sum(item.stat().st_size for item in files))
    console.print(f"[dim]{len(files)} Dateien, zusammen {total}. Löschen: /uploads clear[/dim]")


def _console_ask(question: str, options: list[str]) -> str:
    """Rückfrage des Agenten im Terminal stellen."""
    # 19.0.1: Frage und Optionen kommen vom Modell -- also roh, ohne Rich-Markup.
    console.print(f"\n[bold yellow]?[/bold yellow] [bold]{_roh(question)}[/bold]")
    for index, option in enumerate(options, start=1):
        console.print(f"    [cyan]{index}[/cyan]  {_roh(option)}")
    hint = "Zahl oder eigene Antwort" if options else "Antwort"
    try:
        answer = console.input(f"  [dim]{hint} (Enter = überspringen):[/dim] ").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("  [dim]übersprungen[/dim]")
        return ""
    if options and answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(options):
        return options[int(answer) - 1]
    return answer


def _preload_llm() -> None:
    """Laedt LiteLLM im Hintergrund, damit die erste Frage nicht wartet."""
    with contextlib.suppress(Exception):
        import litellm  # noqa: F401


def _enable_readline() -> None:
    """Pfeiltasten und Eingabe-History, wenn readline verfügbar ist."""
    with contextlib.suppress(ImportError):
        import readline  # noqa: F401


def _produkte(roh: object) -> list:
    """Produkte aus dem gespeicherten Verlauf – Kaputtes wird übersprungen."""
    from pydantic import ValidationError

    from aquaticy.models import Product

    produkte = []
    for eintrag in roh if isinstance(roh, list) else []:
        if isinstance(eintrag, dict):
            with contextlib.suppress(ValidationError, TypeError):
                produkte.append(Product(**eintrag))
    return produkte

@app.command("export")
def export_command(
    fmt: str = typer.Argument("html", help="html, md oder csv."),
    limit: int = typer.Option(1, "--limit", "-n", min=1,
                              help="Wie viele Einträge aus dem Verlauf?"),
    out: Path | None = typer.Option(None, "--out", "-o", help="Zieldatei."),
) -> None:
    """Exportiert die letzten Recherchen aus dem Verlauf."""
    from aquaticy.export import Turn, export

    settings = get_settings()
    entries = Cache(settings.db_path, settings.cache_ttl_hours).recent_history(limit=limit)
    if not entries:
        console.print("[yellow]Der Verlauf ist leer.[/yellow]")
        raise typer.Exit(code=1)

    turns = [
        Turn(
            question=entry.question,
            answer=entry.answer,
            sources=entry.meta.get("sources", []),
            searches=entry.meta.get("searches", []),
            skipped=entry.meta.get("skipped", {}),

            products=_produkte(entry.meta.get("products", [])),
        )
        for entry in entries
    ]
    try:
        path = export(turns, fmt, path=out, directory=Path.cwd())
    except ValueError as exc:
        console.print(f"[red]{_roh(exc)}[/red]")
        raise typer.Exit(code=1) from exc
    except OSError as exc:
        console.print(f"[red]Nicht gespeichert. {_schreibfehler(exc)}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(f"[green]Gespeichert:[/green] {_roh(path)}")


def _update_abgebrochen() -> None:
    """18.2.2: Brach die Installation ab, kann sie unvollstaendig sein -- das sagen wir."""
    console.print("[yellow]Das Update brach beim Installieren ab.[/yellow] Aquaticy startet mit "
                  "dem, was jetzt installiert ist. Läuft etwas nicht, starte das Update noch "
                  "einmal: [bold]aquaticy update[/bold]")


@app.command("update")
def update_command(
    yes: bool = typer.Option(False, "--yes", "-y", help="Ohne Rückfrage installieren."),
) -> None:
    """Sucht nach einer neuen Fassung und installiert sie nach deinem Ja (18.2.2)."""
    from aquaticy import startup

    if startup.abgeschaltet():
        console.print("Updates sind aus (AQUATICY_AUTO_UPDATE=0).")
        raise typer.Exit(1)
    try:
        neu = startup.update_at_start(console, frage=(lambda text: True) if yes else None)
    except startup.InstallAbgebrochen:
        _update_abgebrochen()
        raise typer.Exit(1) from None
    except (OSError, ValueError, SyntaxError, subprocess.SubprocessError):
        console.print("Update nicht möglich. Die vorhandene Version bleibt.")
        raise typer.Exit(1) from None
    if neu:
        console.print("[green]Installiert.[/green] Starte Aquaticy neu, damit es gilt.")


def _command_names() -> set[str]:
    """Die Namen aller Unterbefehle – direkt bei Typer erfragt.

    Früher stand hier eine Liste von Hand. Die ging beim ersten neuen Befehl
    prompt auseinander: `aquaticy google` landete im Chat, statt sich zu
    verbinden. Abgeleitet kann das nicht mehr passieren.
    """
    names = set()
    for command in app.registered_commands:
        if command.name:
            names.add(command.name)
        elif command.callback is not None:
            names.add(command.callback.__name__.replace("_", "-"))

    for group in app.registered_groups:
        if group.name:
            names.add(group.name)
    return names


COMMANDS = _command_names()


SUBCOMMAND_LIKE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)+$")


def _unknown_command(name: str) -> None:
    """Meldet einen unbekannten Unterbefehl, statt ihn ans LLM zu schicken."""
    console.print(f"[red]Unbekannter Befehl '{_roh(name)}'.[/red]")
    close = difflib.get_close_matches(name, sorted(COMMANDS), n=2, cutoff=0.5)
    if close:
        console.print("Meintest du: " + ", ".join(f"[bold]{item}[/bold]" for item in close))
        console.print(
            f"[dim]Kennt deine Installation '{name}' noch nicht? "
            "Dann ist sie veraltet – siehe README, Abschnitt Quickstart.[/dim]"
        )
    console.print("[dim]Alle Befehle: " + ", ".join(sorted(COMMANDS)) + "[/dim]")
    console.print(
        f'[dim]War das als Frage gemeint? Dann in Anführungszeichen: aquaticy "{name}"[/dim]'
    )


def main() -> None:
    """Einstiegspunkt: `aquaticy` und `aquaticy "Frage"` landen im Chat.

    Der Befehl heisst aquaticy; `aquaticy` bleibt als zweiter Name bestehen,
    damit bestehende Skripte und Dienste weiterlaufen.
    """
    argv = sys.argv[1:]
    if argv and argv[0] in ("--version", "-V"):
        console.print(f"aquaticy {VERSION_LABEL}")
        return

    if (not argv or argv[0] in {"web", "chat"} or argv[0] not in COMMANDS) and (
            not any(arg in {"--help", "-h"} for arg in argv)
            and os.environ.pop("AQUATICY_UPDATED", "") != "1"):
        from aquaticy.startup import InstallAbgebrochen, update_at_start

        try:
            updated = update_at_start(console)
        except InstallAbgebrochen:
            _update_abgebrochen()
            updated = False
        except (OSError, ValueError, SyntaxError, subprocess.SubprocessError):
            console.print("Update nicht möglich. Aquaticy startet mit der vorhandenen Version.")
            updated = False
        if updated:
            os.environ["AQUATICY_UPDATED"] = "1"
            os.execv(sys.executable, [sys.executable, "-m", "aquaticy.cli", *argv])

    if (
        len(argv) == 1
        and argv[0] not in COMMANDS
        and not argv[0].startswith("-")
        and SUBCOMMAND_LIKE.match(argv[0])
    ):
        _unknown_command(argv[0])
        raise SystemExit(2)
    if not argv or (argv[0] not in COMMANDS and argv[0] not in ("--help", "-h")):
        sys.argv.insert(1, "chat")
    app()


if __name__ == "__main__":
    main()

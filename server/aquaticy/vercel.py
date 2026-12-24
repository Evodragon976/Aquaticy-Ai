"""Aquaticy auf Vercel: die ganze Oberflaeche als WSGI-Funktion (Vercel-Modus, Aquaticy-Test).

Vercel startet Python als kurzlebige Funktion: kein dauerhafter Prozess, nur /tmp ist
beschreibbar. Dieser Einstieg reicht jede Anfrage an denselben ``web.Handler`` weiter, den
``aquaticy web`` benutzt -- dieselbe Anmeldung, dieselben Regeln (netguard, injection,
aiguard, guardrails). Nichts davon wird hier abgeschwaecht.

Anders als am eigenen Rechner:

* **Anmeldung:** Kontensystem ohne Code. Das erste Konto bekommt Ultra (der Besitzer), jedes
  weitere Pro -- ohne Token-Grenze. Was in der App an Ultra haengt, weil es Sicherheit
  betrifft (Rechts-Leitplanken abschalten, eigene Adressen fuer Modell oder Suche, nie vom
  Missbrauchsschutz gesperrt werden), bleibt beim Besitzer.
* **Daten:** liegen in /tmp und werden nach jeder Aenderung verschluesselt gesichert. Sind
  Postgres-Datenbanken verbunden (Neon, Supabase), teilt der Speicher-Verbund sie auf
  (``vercel_verbund.py``, 16.1.3): Konten, Profile je Konto und ein Cache. Sonst geht alles
  als ein Archiv in den privaten Blob-Speicher (``vercel_blob.py``). Ohne
  ``AQUATICY_VERCEL_SECRET`` gibt es keine Sicherung: Beim naechsten Kaltstart ist alles weg.
* **Aus:** virtual machine, WhatsApp/Signal, Secure Pro, Coworker-Zeitplan, Werkstatt,
  Plugins, Heimnetz-Dienste, Server-Verbund, lokale Modelle und deren Upgrades. Das braucht
  einen Rechner, der dauerhaft laeuft.
* **Modelle:** Voreingestellt ist Aquaticy Standard (aquaticy/standard.py): antwortet ohne
  Sprachmodell und ohne Schluessel. Mit eigenem Schluessel waehlt jedes Konto Mistral oder
  NVIDIA NIM (zum Beispiel Gemma 4) in der Modellauswahl.
* **Schluessel nur im eigenen Konto (16.0.0):** Jedes Konto traegt seine API-Schluessel selbst
  ein; sie liegen verschluesselt nur in diesem Konto. Schluessel aus der Umgebung von Vercel oder
  aus der gemeinsamen .env nimmt Aquaticy beim Start heraus -- sonst naehme LiteLLM sie fuer jedes
  Konto als Rueckfall.
* **Adresse des Besuchers:** aus ``x-real-ip``, das Vercel am Rand selbst setzt. Niemand gilt
  hier als Heimnetz oder als 127.0.0.1.
"""

from __future__ import annotations

import contextlib
import ipaddress
import os
import socket
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

HOME = Path(os.environ.get("AQUATICY_VERCEL_HOME") or tempfile.gettempdir()) / "aquaticy-home"
PRESET_MODEL = "aquaticy/standard"
MAX_BODY = 64 * 1024 * 1024
#: Diese Teile gibt es in Aquaticy-Test nicht mehr (16.0.1). Die Sperre bleibt als zweite
#: Wand -- falls ein alter Browser-Tab sie noch aufruft, kommt eine klare Meldung.
BLOCKED = ("/api/cluster", "/api/messenger/", "/api/addons/qr", "/api/werkstatt", "/api/vm",
           "/api/coworkers", "/api/upgrades", "/api/ha", "/api/storage", "/api/system",
           "/cluster/")
#: /api/features: nur "Secure-Pro-Chat oeffnen" -- Netz, Pruefung und Abwehr gibt es nicht.
FEATURES_ALLOWED = frozenset({"open"})
BLOCKED_TEXT = "Das gibt es auf Vercel nicht. Dafür brauchst du Aquaticy auf deinem Rechner."
HOP_BY_HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade",
              "proxy-connection", "expect"}
#: 17.3.1: So lange darf eine Funktion auf Vercel laufen (Standard 300 s). Wer einen Lauf
#: gestartet hat, wartet hoechstens bis kurz davor auf ihn -- dann bleibt Zeit zum Sichern.
MAX_SEKUNDEN = 300.0
RESERVE_SEKUNDEN = 25.0
#: Nur fuer den Blob-Speicher -- geht nicht an web.Handler weiter.
PRIVATE_HEADERS = {"x-vercel-oidc-token"}
#: 16.1.6: Diese GET-Adressen schreiben Daten (der Rueckweg von Google speichert die
#: Zugangsdaten). Danach wird gesichert wie nach POST und DELETE -- sonst waeren sie beim
#: naechsten Kaltstart weg.
SAVE_AFTER_GET = frozenset({"/google"})
#: 19.0.2: So oft sieht eine Instanz nach, ob ein Stopp fuer ihren Lauf anderswo ankam.
STOPP_TAKT = 1.5
#: So lange bleibt ein vorgemerkter Stopp liegen (laenger laeuft keine Funktion).
STOPP_SEKUNDEN = 600

def new_state() -> dict[str, Any]:
    """Der Zustand einer frischen Instanz (auch fuer Tests)."""
    return {"error": "", "error_bis": 0.0, "web": None, "handler": None, "stand": None,
            "verbund": None, "aktiv": 0, "frischt": False}


#: 16.1.5: Scheitert das Laden beim Start, versucht es die Instanz nach so vielen Sekunden
#: wieder. Vorher blieb sie bis zu ihrem Ende bei der Fehlermeldung.
START_PAUSE = 30.0


_STATE: dict[str, Any] = new_state()
_START_LOCK = threading.Lock()
_SAVE_LOCK = threading.Lock()
#: 20.2.4: Das Tor fuer Anfragen: "aktiv" zaehlt die laufenden, "frischt" heisst, dass gerade
#: Dateien ausgetauscht werden. So lange wartet eine neue Anfrage hoechstens davor.
_TOR = threading.Condition()
TOR_SEKUNDEN = 25.0


def _prepare_env() -> None:
    """Pfade nach /tmp, bevor ein Modul von Aquaticy sie liest."""
    import logging

    # 16.1.6: Vercel schreibt INFO ins Protokoll. httpx meldet dort jede Adresse, die Aquaticy
    # abruft -- mit Suchanfragen und Seiten der Nutzer im Klartext. Nur Warnungen bleiben.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.environ["HOME"] = str(HOME)
    os.environ["AQUATICY_DATA_DIR"] = str(HOME / ".aquaticy")
    os.environ["AQUATICY_VERCEL"] = "1"
    os.environ.setdefault("AQUATICY_ENABLE_PLAYWRIGHT", "0")
    os.environ["AQUATICY_ACCOUNTS"] = "1"


def _env_file() -> Path:
    return HOME / ".config" / "aquaticy" / ".env"


def preset_model() -> str:
    """Das Modell fuer den ersten Start: Aquaticy Standard -- "" heisst, schon gewaehlt."""
    if os.environ.get("AQUATICY_MODEL", "").strip():
        return ""
    datei = _env_file()
    if datei.is_file() and any(zeile.strip().startswith("AQUATICY_MODEL=")
                               for zeile in datei.read_text(encoding="utf-8").splitlines()):
        return ""
    return PRESET_MODEL


def _fingerprint() -> tuple[tuple[str, int, int], ...]:
    """Was gerade in /tmp liegt -- ohne Aenderung keine neue Sicherung."""
    stand = []
    for datei in sorted(HOME.rglob("*")):
        with contextlib.suppress(OSError):
            if datei.is_file() and not datei.is_symlink():
                info = datei.stat()
                stand.append((str(datei), info.st_mtime_ns, info.st_size))
    return tuple(stand)


def start() -> str:
    """Einmal je Kaltstart: Sicherung holen, Konten laden. Returns: "" oder der Fehler."""
    with _START_LOCK:
        if _STATE["handler"] is not None:
            return ""
        if _STATE["error"] and time.monotonic() < _STATE["error_bis"]:
            return str(_STATE["error"])
        _STATE["error"] = ""
        _prepare_env()
        from aquaticy import vercel_blob, vercel_verbund

        uebernahme = False
        verbund = None
        try:
            # 19.0.1: im try -- ein kaputter Blob-Token warf hier vorher bei jeder Anfrage einen
            # rohen 500, ohne Pause und ohne Meldung.
            verbund = vercel_verbund.aus_umgebung(HOME)
            # 16.1.3: Erst im Speicher-Verbund nachsehen. Ist er noch leer, kommt der Stand
            # einmalig aus dem Blob-Speicher und geht danach in die Datenbanken.
            if verbund is None or not verbund.start_laden():
                vercel_blob.restore(HOME)
                uebernahme = verbund is not None
        except Exception as exc:
            # Nie mit leeren Daten weitermachen: die naechste Sicherung loeschte sonst alles.
            _STATE["error"] = f"Die Sicherung ließ sich nicht laden: {exc}"
            _STATE["error_bis"] = time.monotonic() + START_PAUSE
            return str(_STATE["error"])
        _STATE["verbund"] = verbund
        modell = preset_model()
        from aquaticy.config import write_env_file

        if modell:
            write_env_file({"AQUATICY_MODEL": modell}, _env_file())
        namen = shared_key_names()
        for name in namen:
            os.environ.pop(name, None)
        if _env_file().is_file():
            write_env_file({}, _env_file(), remove=set(namen))
        from aquaticy import web
        from aquaticy.aiguard import guard_for
        from aquaticy.auth import AuthStore, pro_code_for, ultra_code_for

        if verbund is not None:
            web.STOP_ANDERSWO = lambda konto, kennung: verbund.cache_setzen(
                "stopp", f"{konto}:{kennung}", b"1", STOPP_SEKUNDEN)
        from aquaticy.config import get_settings

        data_dir = get_settings().data_dir
        web.AUTH = _auth_class(AuthStore)(
            data_dir, upgrade_code(pro_code_for, "AQUATICY_PRO_CODE", data_dir),
            upgrade_code(ultra_code_for, "AQUATICY_ULTRA_CODE", data_dir), single=False)
        # Pro ohne Token-Grenze: ohne Kontingent rechnet die App wie bei Ultra.
        web.account_quota = lambda profile, account=None: None
        web._profile_settings = _only_own_keys(web._profile_settings)
        web.AIGUARD = guard_for(data_dir)
        web.TOKEN = ""
        if verbund is not None:
            # 16.5.7: Codes und Versuche der Bestaetigung in zwei Schritten in Postgres --
            # der Teil "kern" ist eine Einheit, ein Zaehler darin waere nicht sicher.
            from aquaticy.zweifaktor import PostgresAblage, SqliteAblage, ZweiFaktor

            web.ZWEI_FAKTOR = ZweiFaktor(web.AUTH, PostgresAblage(verbund.konten),
                                         kopie=SqliteAblage(web.AUTH.db_path))
        _STATE["web"] = web
        _STATE["handler"] = _handler_class(web)
        # Den Stand des ganzen Ordners braucht nur die Sicherung als ein Archiv (ohne Verbund).
        _STATE["stand"] = _fingerprint() if verbund is None else None
        if verbund is not None:
            _cache_einbinden(web, verbund)
            if uebernahme:
                verbund.alles_bekannt()
                teile = verbund.sichern()
                vercel_verbund.melde(f"Übernahme aus dem Blob-Speicher: {teile} Teile.")
            auskunft = verbund.auskunft()
            vercel_verbund.melde(
                f"Hauptspeicher {auskunft['haupt']}. "
                f"{auskunft['datenbanken']} Datenbanken: Konten {auskunft['konten']}, Profile "
                f"{', '.join(auskunft['profile'])}, Cache {auskunft['cache']}.")
        return ""


#: Wie lange ein Abruf von Aquaticy Standard im Cache bleibt (Sekunden), je Dienst.
CACHE_DAUER = (("geocoding-api.open-meteo.com", 30 * 86400), ("api.open-meteo.com", 600),
               ("wikipedia.org", 86400), ("api.frankfurter.app", 3600),
               ("www.tagesschau.de", 300))
BILD_DAUER = 86400


def _cache_einbinden(web: Any, verbund: Any) -> None:
    """Stellt den gemeinsamen Cache vor oeffentliche Abrufe (16.1.3).

    Nur Oeffentliches, das fuer alle gleich ist: Bilder der Bildvorschau und die Abrufe von
    Aquaticy Standard (Wetter, Orte, Wikipedia, Kurse, Nachrichten). Nichts aus einem Konto.
    """
    import json
    from urllib.parse import urlsplit

    from aquaticy import standard

    def dauer(adresse: str) -> int:
        host = urlsplit(adresse).hostname or ""
        return next((sek for name, sek in CACHE_DAUER if host.endswith(name)), 0)

    echt_holen = standard.holen_json

    def roh_holen(adresse: str) -> bytes | None:
        daten = echt_holen(adresse)
        return None if daten is None else json.dumps(daten).encode("utf-8")

    gemerkt = verbund.gemerkt("standard", dauer, roh_holen)

    def holen_json(url: str) -> Any:
        roh = gemerkt(url)
        if roh is None:
            return None
        try:
            return json.loads(roh)
        except ValueError:
            return None

    standard.holen_json = holen_json

    echt_bild = web.media_by_url

    def media_by_url(settings: Any, target: str) -> tuple[int, bytes, str]:
        vorhanden = verbund.cache_holen("bild", target)
        if vorhanden is not None and b"\n" in vorhanden:
            art, _, inhalt = vorhanden.partition(b"\n")
            return 200, inhalt, art.decode("ascii", "replace")
        status, inhalt, art = echt_bild(settings, target)
        if status == 200 and inhalt and art.startswith("image/") and "\n" not in art:
            verbund.cache_setzen("bild", target, art.encode("ascii", "replace") + b"\n" + inhalt,
                                 BILD_DAUER)
        return status, inhalt, art

    web.media_by_url = media_by_url


def shared_key_names() -> set[str]:
    """Alle Namen, unter denen ein Schluessel fuer Modell oder Suche fuer alle gelten koennte."""
    from aquaticy.config import GENERIC_KEY_NAME, PROVIDER_KEYS, SEARCH_BACKEND_KEYS
    from aquaticy.keyvault import SLOTS

    namen = {*PROVIDER_KEYS.values(), *SEARCH_BACKEND_KEYS.values(), GENERIC_KEY_NAME}
    namen |= {slot.name for slot in SLOTS}
    return {name for name in namen if name}


def _only_own_keys(original: Callable[..., Any]) -> Callable[..., Any]:
    """Ein Konto sieht nur die Schluessel aus seinem eigenen Schluesselbund."""

    def einstellungen(*args: Any, **kwargs: Any) -> Any:
        settings = original(*args, **kwargs)
        eigene = set(getattr(settings, "own_key_names", ()) or ())
        settings.api_keys = {k: v for k, v in settings.api_keys.items() if k in eigene}
        settings.search_keys = {k: v for k, v in settings.search_keys.items() if k in eigene}
        return settings

    return einstellungen


_FIRST_ACCOUNT = threading.Lock()


def _auth_class(basis: type) -> type:
    class VercelAuthStore(basis):
        """Konten ohne Code: das erste Ultra, jedes weitere Pro."""

        auto_plan = True

        def profile_dir(self, user_id: str) -> Path:
            # 16.1.3: Das Profil kommt erst aus dem Speicher-Verbund, wenn es gebraucht wird.
            verbund = _STATE.get("verbund")
            if verbund is not None:
                verbund.konto_laden(str(user_id))
            ordner: Path = super().profile_dir(user_id)
            return ordner

        def register(self, email: str, password: str, plan: str, pro_code: str = "",
                     **kwargs: Any) -> Any:
            with _FIRST_ACCOUNT:
                # 17.0.0: Gaeste zaehlen nicht -- sonst bekaeme das erste echte Konto kein
                # Ultra, nur weil gerade ein Gast da ist.
                erstes = not [konto for konto in self.accounts() if not konto.guest]
                if erstes:
                    return super().register(email, password, "ultra", self.ultra_code,
                                            **kwargs)
            return super().register(email, password, "pro", self.pro_code, **kwargs)

    return VercelAuthStore


def upgrade_code(lesen: Callable[[Path], str], name: str, data_dir: Path) -> str:
    """Der interne Code fuer Pro oder Ultra: aus *name* -- passt der nicht, ein geheimer.

    Niemand muss ihn eingeben (register setzt ihn selbst). Ein falsch eingetragener Wert bei
    Vercel soll aber nicht die ganze Seite stoppen.
    """
    try:
        return lesen(data_dir)
    except ValueError:
        print(f"  [Vercel] {name} passt nicht -- ich nehme einen geheimen Code.")
        os.environ.pop(name, None)
        return lesen(data_dir)


def _handler_class(web: Any) -> type:
    class VercelHandler(web.PublicHandler):
        """Wie der Eingang fuer den Tunnel -- nur ohne das, was Vercel nicht kann."""

        def _client_ip(self) -> str:
            return str(self.client_address[0])

        def _blocked(self) -> bool:
            route = self._route()
            gesperrt = route.startswith(BLOCKED)
            if route == "/api/features":
                gesperrt = self.command != "POST" or self._feature_action() not in FEATURES_ALLOWED
            if not gesperrt:
                return False
            self.responded = False
            self._json({"ok": False, "error": BLOCKED_TEXT}, 404)
            return True

        def _feature_action(self) -> str:
            """Liest die Aktion aus dem Koerper -- und legt ihn fuer web.Handler zurueck."""
            import io
            import json

            try:
                laenge = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return ""
            roh = self.rfile.read(max(0, min(laenge, 65536)))
            setattr(self, "rfile", io.BytesIO(roh))  # noqa: B010 -- mypy kennt rfile hier nicht
            try:
                daten = json.loads(roh or b"{}")
            except ValueError:
                return ""
            return str(daten.get("action", "")) if isinstance(daten, dict) else ""

        def do_GET(self) -> None:
            if not self._blocked():
                super().do_GET()

        def do_POST(self) -> None:
            if not self._blocked():
                super().do_POST()

        def do_DELETE(self) -> None:
            if not self._blocked():
                super().do_DELETE()

    return VercelHandler


def visitor_ip(environ: dict[str, Any]) -> str:
    """Die Adresse des Besuchers: von Vercel gesetzt, nie 127.0.0.1. "" heisst: ablehnen."""
    roh = str(environ.get("HTTP_X_REAL_IP") or "").strip()
    if not roh:
        roh = str(environ.get("HTTP_X_FORWARDED_FOR") or "").split(",")[0].strip()
    if not roh and not os.environ.get("VERCEL"):
        roh = str(environ.get("REMOTE_ADDR") or "")
    try:
        adresse = ipaddress.ip_address(roh.split("%", 1)[0])
    except ValueError:
        return ""
    if adresse.is_loopback or adresse.is_unspecified:
        return ""
    return str(adresse)


def _raw_request(environ: dict[str, Any], body: bytes) -> bytes:
    """Die Anfrage so, wie sie ueber eine Verbindung kaeme -- fuer web.Handler."""
    from urllib.parse import quote

    # 16.1.6: Vercel reicht den Pfad entschluesselt weiter (%0d%0a -> Zeilenumbruch). Was in der
    # Anfragezeile nichts zu suchen hat (Steuerzeichen, Leerzeichen, Nicht-ASCII), geht wieder
    # verschluesselt hinein. "%" bleibt, damit nichts doppelt verschluesselt wird.
    pfad = quote(str(environ.get("PATH_INFO") or "/").encode("latin-1", "replace"),
                 safe="/%!$&'()*+,;=:@-._~")
    abfrage = quote(str(environ.get("QUERY_STRING") or "").encode("latin-1", "replace"),
                    safe="/%!$&'()*+,;=:@-._~?[]")
    ziel = (pfad if pfad.startswith("/") else "/" + pfad) + (f"?{abfrage}" if abfrage else "")
    methode = str(environ.get("REQUEST_METHOD") or "GET").upper()
    zeilen = [f"{methode} {ziel} HTTP/1.1"]
    for key, value in environ.items():
        if key.startswith("HTTP_"):
            name = key[5:].replace("_", "-").title()
        elif key == "CONTENT_TYPE" and value:
            name = "Content-Type"
        else:
            continue
        wert = str(value)
        if name.lower() in HOP_BY_HOP | PRIVATE_HEADERS or name.lower() == "content-length":
            continue
        if "\r" in wert or "\n" in wert:
            continue
        zeilen.append(f"{name}: {wert}")
    zeilen += [f"Content-Length: {len(body)}", "Connection: close"]
    return ("\r\n".join(zeilen) + "\r\n\r\n").encode("latin-1", "replace") + body


def _plain(start_response: Callable[..., Any], status: str, text: str) -> list[bytes]:
    daten = text.encode("utf-8")
    start_response(status, [("Content-Type", "text/plain; charset=utf-8"),
                            ("Content-Length", str(len(daten))),
                            ("Cache-Control", "no-store"),
                            ("X-Content-Type-Options", "nosniff")])
    return [daten]


def save_if_changed() -> None:
    """Nach einer Aenderung: neue Sicherung, aber nur wenn sich in /tmp etwas getan hat."""
    from aquaticy import vercel_blob

    verbund = _STATE.get("verbund")
    if verbund is not None:
        with _SAVE_LOCK:
            try:
                verbund.sichern()
            except Exception as exc:
                print(f"  [Vercel] Sicherung fehlgeschlagen: {type(exc).__name__}: {exc}")
        return
    with _SAVE_LOCK:
        stand = _fingerprint()
        if stand == _STATE["stand"]:
            return
        try:
            if vercel_blob.save(HOME):
                _STATE["stand"] = stand
        except Exception as exc:
            print(f"  [Vercel] Sicherung fehlgeschlagen: {type(exc).__name__}: {exc}")


def app(environ: dict[str, Any],
        start_response: Callable[[str, list[tuple[str, str]]], Any]) -> Iterable[bytes]:
    """WSGI-Einstieg fuer Vercel (pyproject: ``[tool.vercel] entrypoint``)."""
    from aquaticy import vercel_blob

    beginn = time.monotonic()
    oidc = str(environ.get("HTTP_X_VERCEL_OIDC_TOKEN") or "").strip()
    if oidc:
        vercel_blob.OIDC_TOKEN = oidc
    fehler = start()
    if fehler:
        return _plain(start_response, "503 Service Unavailable", fehler)
    ip = visitor_ip(environ)
    if not ip:
        return _plain(start_response, "400 Bad Request", "Unbekannte Adresse.")
    try:
        laenge = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        laenge = -1
    if laenge < 0 or laenge > MAX_BODY:
        return _plain(start_response, "413 Content Too Large", "Die Anfrage ist zu groß.")
    body = environ["wsgi.input"].read(laenge) if laenge else b""
    methode = str(environ.get("REQUEST_METHOD") or "GET").upper()
    speichern = methode in ("POST", "DELETE") or (
        methode == "GET" and str(environ.get("PATH_INFO") or "") in SAVE_AFTER_GET)
    roh = _raw_request(environ, body)
    _eintreten(_STATE.get("verbund"), speichern)
    # 17.3.1: Startet diese Anfrage einen Lauf, wartet sie auf ihn (siehe _eigene_abwarten).
    lauf = _relay(roh, ip, speichern, start_response,
                  chat=methode == "POST" and str(environ.get("PATH_INFO") or "") == "/api/chat",
                  frist=beginn + MAX_SEKUNDEN - RESERVE_SEKUNDEN)
    # Bis zum ersten Halt laufen lassen: Ab dort raeumt sein "finally" in jedem Fall auf, auch
    # wenn der Server die Antwort nie abholt. Sonst zaehlte die Anfrage fuer immer als laufend.
    next(lauf)
    return lauf


def _eintreten(verbund: Any, speichern: bool) -> None:
    """Laesst eine Anfrage hinein und holt vorher, was andere Instanzen geaendert haben.

    Dateien tauscht Aquaticy nur aus, wenn gerade keine andere Anfrage laeuft. 20.2.4: Nachsehen,
    Tauschen und Mitzaehlen haengen jetzt zusammen. Vorher zaehlte eine Anfrage erst mit, wenn
    ihre Antwort begann -- eine zweite sah davor "keine laeuft" und tauschte ihr die Datenbanken
    unter den Haenden aus. Was die erste danach schrieb, war weg.
    """
    with _TOR:
        _TOR.wait_for(lambda: not _STATE["frischt"], timeout=TOR_SEKUNDEN)
        if verbund is None or _STATE["aktiv"] or _STATE["frischt"]:
            _STATE["aktiv"] += 1
            return
        _STATE["frischt"] = True
    try:
        # 17.1.1: Vor einer Anfrage, die speichert, immer (nicht nur alle paar Sekunden).
        with contextlib.suppress(Exception), _SAVE_LOCK:
            if verbund.auffrischen(sofort=speichern):
                # 17.1.0: Eine fremde Fassung (etwa von einer alten Instanz waehrend eines Deploys)
                # kann neue Spalten noch nicht haben -- nachziehen, bevor jemand sie liest.
                from aquaticy import web

                if web.AUTH is not None:
                    web.AUTH.ensure_schema()
    finally:
        with _TOR:
            _STATE["frischt"] = False
            _STATE["aktiv"] += 1
            _TOR.notify_all()


def offene_laeufe() -> dict[str, Any]:
    """17.3.1: Alle Laeufe dieser Instanz, die noch rechnen -- Kennung -> Lauf."""
    from aquaticy import web

    sitzungen = [web.DEFAULT_SESSION]
    with web.SESSIONS._lock:
        sitzungen += list(web.SESSIONS._sessions.values())
    buecher = [web.RUNS]
    for sitzung in sitzungen:
        with contextlib.suppress(Exception):
            buecher += [chat.runs for chat in sitzung.chat_sessions()]
    offen: dict[str, Any] = {}
    for buch in buecher:
        with buch._lock:
            offen.update({k: lauf for k, lauf in buch._runs.items() if not lauf.done})
    return offen


def _eigene_abwarten(vorher: set[str] | None, frist: float) -> None:
    """17.3.1: Wartet auf die Laeufe, die diese Anfrage gestartet hat -- nur auf die.

    Laeuft gleichzeitig der Lauf eines anderen Kontos, wartet diese Anfrage nicht darauf.
    """
    if vorher is None:
        return
    eigene = [lauf for kennung, lauf in offene_laeufe().items() if kennung not in vorher]
    while eigene and time.monotonic() < frist:
        eigene = [lauf for lauf in eigene if not lauf.done]
        if eigene:
            time.sleep(min(0.25, max(0.0, frist - time.monotonic())))


def _relay(roh: bytes, ip: str, speichern: bool,
           start_response: Callable[..., Any], *, chat: bool = False,
           frist: float = 0.0) -> Iterator[bytes]:
    """Laesst web.Handler die Anfrage ueber ein Socket-Paar beantworten.

    Die Anfrage zaehlt schon mit (:func:`_eintreten`). Der erste Halt gehoert zu :func:`app`.
    """
    fertig = threading.Event()
    try:
        yield b""
        handler = _STATE["handler"]
        verbund = _STATE.get("verbund")
        vorher = set(offene_laeufe()) if chat else None
        if vorher is not None and verbund is not None:
            threading.Thread(target=_stopp_wache, args=(verbund, vorher, fertig),
                             name="aquaticy-stoppwache", daemon=True).start()
        yield from _weiterreichen(handler, roh, ip, speichern, start_response,
                                  vorher=vorher, frist=frist)
    finally:
        fertig.set()
        with _TOR:
            _STATE["aktiv"] -= 1


def _stopp_wache(verbund: Any, vorher: set[str], fertig: threading.Event,
                 takt: float = STOPP_TAKT) -> None:
    """19.0.2: Haelt den eigenen Lauf an, wenn "Abbrechen" auf einer anderen Instanz ankam.

    Vercel verteilt Anfragen auf Instanzen. Landete der Stopp woanders, fand er dort keinen
    Lauf, und dieser rechnete bis zum Ende weiter -- die naechste Frage wartete darauf. Die
    andere Instanz merkt den Stopp im Speicher-Verbund vor (je Konto und Lauf); hier wird
    nachgesehen, solange die Anfrage laeuft. Endet mit ihr.
    """
    angehalten: set[str] = set()
    while not fertig.wait(takt):
        for kennung, lauf in offene_laeufe().items():
            if kennung in vorher or kennung in angehalten:
                continue
            konto, stoppen = getattr(lauf, "konto", ""), getattr(lauf, "stoppen", None)
            if not konto or stoppen is None:
                continue
            with contextlib.suppress(Exception):
                if verbund.cache_holen("stopp", f"{konto}:{kennung}") is not None:
                    angehalten.add(kennung)
                    stoppen()


def _weiterreichen(handler: Any, roh: bytes, ip: str, speichern: bool,
                   start_response: Callable[..., Any], *, vorher: set[str] | None = None,
                   frist: float = 0.0) -> Iterator[bytes]:
    innen, aussen = socket.socketpair()

    def bedienen() -> None:
        try:
            handler(innen, (ip, 0), _FakeServer())
        except Exception as exc:  # pragma: no cover - Fehler landen im Log
            print(f"  [Vercel] Anfrage: {type(exc).__name__}")
        finally:
            with contextlib.suppress(OSError):
                innen.shutdown(socket.SHUT_RDWR)
            innen.close()

    def schreiben() -> None:
        with contextlib.suppress(OSError):
            aussen.sendall(roh)

    faden = threading.Thread(target=bedienen, daemon=True)
    faden.start()
    threading.Thread(target=schreiben, daemon=True).start()
    datei = aussen.makefile("rb")
    status_zeile = datei.readline(65537).decode("latin-1").strip()
    teile = status_zeile.split(" ", 2)
    if len(teile) < 2 or not teile[1].isdigit():
        aussen.close()
        yield from _plain(start_response, "502 Bad Gateway", "Keine Antwort von Aquaticy.")
        return
    status = f"{teile[1]} {teile[2] if len(teile) > 2 else ''}".strip()
    kopf: list[tuple[str, str]] = []
    while True:
        zeile = datei.readline(65537).decode("latin-1")
        if zeile in ("\r\n", "\n", ""):
            break
        name, _, wert = zeile.partition(":")
        if name.strip().lower() not in HOP_BY_HOP:
            kopf.append((name.strip(), wert.strip()))
    start_response(status, kopf)
    try:
        while True:
            stueck = datei.read1(65536) if hasattr(datei, "read1") else datei.read(65536)
            if not stueck:
                break
            yield stueck
    finally:
        datei.close()
        aussen.close()
        faden.join(timeout=5)
        # 17.3.1: Ist der Browser weg (Fenster zu), rechnet der Lauf noch -- erst fertig werden
        # lassen, dann sichern. Sonst friert Vercel die Instanz mitten in der Antwort ein.
        _eigene_abwarten(vorher, frist)
        # 17.1.0: Hat das Aufraeumen (auch bei GET) Gaeste geloescht, gilt das ueberall.
        if (speichern or _gaeste_geloescht()) and int(teile[1]) < 500:
            save_if_changed()


def _gaeste_geloescht() -> bool:
    """17.1.0: Hat web.gaeste_aufraeumen() bei dieser Anfrage Gaeste geloescht?"""
    from aquaticy import web

    return bool(web.gaeste_geloescht_abholen())


class _FakeServer:
    """web.Handler fragt den Server nichts -- BaseRequestHandler will trotzdem einen."""

    server_address = ("vercel", 443)

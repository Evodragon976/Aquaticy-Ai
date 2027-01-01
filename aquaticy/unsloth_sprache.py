"""Sprechen und Zuhoeren mit Unsloth Studio, ganz auf dem eigenen Rechner (21.1.2).

Studio bringt dafuer ein eigenes kleines Programm mit (audio.cpp). Aquaticy spricht nur ueber HTTP
damit, wie bei Bildern und Videos. Was dabei gilt:

* **Nur feste Modelle und eingebaute Stimmen** (``unsloth_modelle.SPRACHE``). Eine fremde Stimme
  nachmachen kann Aquaticy nicht.
* **Nichts bleibt liegen.** Studio hebt jeden gesprochenen Satz samt Text auf. Aquaticy holt den
  Ton ab und loescht beides sofort. Aufnahmen vom Mikrofon speichert niemand.
* **Niemand wartet auf ein Video.** Sprechen und Zuhoeren haben ein eigenes Schloss. Muss Aquaticy
  dafuer erst ein Modell in den Speicher holen, waehrend ein Bild oder Video entsteht, sagt es das
  sofort (``Beschaeftigt``) -- die Seite nimmt dann die Stimme des Browsers.
* **Zuhoeren rechnet auf dem Prozessor.** Das reicht dafuer, und die Grafikkarte bleibt frei.
"""

from __future__ import annotations

import base64
import contextlib
import io
import re
import secrets
import threading
import time
import wave
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from aquaticy import unsloth_modelle as modelle
from aquaticy import unsloth_setup as setup
from aquaticy.aussprache import sprechbar
from aquaticy.unsloth_modelle import SPRACH_ARTEN, SPRACH_REPO, SPRACHE, Sprachmodell
from aquaticy.unsloth_texte import SPEICHER

T = TypeVar("T")

if TYPE_CHECKING:
    from aquaticy.unsloth_studio import Studio

#: So viel spricht Aquaticy auf einmal. Die Seite schickt eine Antwort Satz fuer Satz.
MAX_TEXT = 800
#: So lang darf eine Aufnahme sein. Die Seite schickt 16.000 Werte je Sekunde, einkanalig.
MAX_AUFNAHME_SEKUNDEN = 180
MAX_AUFNAHME = 12 * 1024 * 1024
MAX_TON = 60 * 1024 * 1024
#: Leiser als das ist Stille. Die Skala geht bis 32767.
STILLE = 250
#: So lange wartet ein Satz auf den davor.
WARTE_SEKUNDEN = 60.0
SPRECH_SEKUNDEN = 180.0
#: So lange wartet der letzte Versuch, wenn der Speicher noch nicht frei ist.
NACHLAUF = 2.0
KENNUNG_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")

NOCH_NICHT = ("Diese Stimme ist noch nicht installiert. Das geht in den Einstellungen unter "
              "„Sprechen und Zuhören“.")
KEIN_GEHOER = ("Das Modell zum Zuhören ist noch nicht installiert. Das geht in den Einstellungen "
               "unter „Sprechen und Zuhören“.")
ZU_ENG = ("Der Grafikspeicher reicht für diese Stimme nicht. Wähle eine kleinere Stimme oder "
          "schließe andere Programme.")
GERADE_BELEGT = ("Gerade entsteht ein Bild oder Video. Danach hat Aquaticy wieder Zeit zum "
                 "Sprechen und Zuhören.")


class Sprache:
    """Was Studio spricht und hoert. Gehoert zu genau einem :class:`Studio`."""

    def __init__(self, studio: Studio) -> None:
        self._studio = studio
        self._lock = threading.Lock()
        #: Die Stimme, die gerade im Speicher ist. Leer nach jedem Start von Studio.
        self.im_speicher = ""
        self._zuletzt = 0.0

    # -- Auswahl -------------------------------------------------------------------------------

    @property
    def _wahl_datei(self) -> Path:
        return self._studio.ordner / "wahl.json"

    def wahl(self, art: str) -> str:
        """Das ausgesuchte Modell fuer "stimme" oder "gehoer" -- sonst ""."""
        wert = str(setup.json_lesen(self._wahl_datei).get(art) or "")
        return wert if modelle.sprachmodell(wert, art) else ""

    def standard(self, art: str) -> str:
        """Das ausgesuchte Modell, wenn es installiert ist. Sonst "": Der Browser macht es."""
        kennung = self.wahl(art)
        return kennung if kennung and self.da(kennung) else ""

    def sprecher(self, kennung: str) -> str:
        """Welche Stimme der Mensch fuer das Modell *kennung* ausgesucht hat."""
        modell = modelle.sprachmodell(kennung, "stimme")
        alle = setup.json_lesen(self._wahl_datei).get("sprecher")
        gemerkt = alle.get(kennung) if isinstance(alle, dict) else ""
        return modell.stimme(str(gemerkt or "")) if modell else ""

    def _merken(self, **werte: Any) -> None:
        from aquaticy.unsloth_studio import StudioFehler

        try:
            setup.json_schreiben(self._wahl_datei,
                                 {**setup.json_lesen(self._wahl_datei), **werte})
        except OSError as exc:
            raise StudioFehler("Die Auswahl ließ sich nicht speichern.") from exc

    def waehlen(self, art: str, kennung: str) -> None:
        """Macht ein installiertes Modell zum Standard. Leer: der Browser. Raises: StudioFehler."""
        from aquaticy.unsloth_studio import StudioFehler

        if art not in SPRACH_ARTEN:
            raise StudioFehler("Das gibt es nicht.")
        if kennung and modelle.sprachmodell(kennung, art) is None:
            raise StudioFehler("Dieses Modell kennt Aquaticy nicht. Wähle ein anderes.")
        if kennung and not self.da(kennung):
            raise StudioFehler("Dieses Modell ist noch nicht installiert.")
        self._merken(**{art: kennung})

    def sprecher_waehlen(self, kennung: str, stimme: str) -> None:
        """Merkt sich die Stimme zu einem Modell. Raises: StudioFehler."""
        from aquaticy.unsloth_studio import StudioFehler

        modell = modelle.sprachmodell(kennung, "stimme")
        if modell is None or modell.stimme(stimme) != stimme:
            raise StudioFehler("Diese Stimme gibt es nicht.")
        alle = setup.json_lesen(self._wahl_datei).get("sprecher")
        self._merken(sprecher={**(alle if isinstance(alle, dict) else {}), kennung: stimme})

    def da(self, kennung: str) -> bool:
        """Liegt das Modell schon auf der Platte?"""
        from aquaticy.unsloth_studio import modell_ordner

        modell = SPRACHE.get(kennung)
        if modell is None:
            return False
        ordner = modell_ordner() / f"models--{SPRACH_REPO.replace('/', '--')}" / "snapshots"
        with contextlib.suppress(OSError):
            return any((stand / modell.ordner / modell.datei).is_file()
                       for stand in ordner.iterdir())
        return False

    # -- Laden ---------------------------------------------------------------------------------

    def bereitstellen(self, kennung: str, fortschritt: Callable[[dict[str, Any]], None],
                      abbruch: Callable[[], bool]) -> None:
        """Holt Programm und Modell und laedt es in den Speicher. Raises: StudioFehler, Abgebrochen.

        Laeuft als Auftrag wie das Laden eines Bildmodells: hoechstens einer gleichzeitig.
        """
        from aquaticy.unsloth_studio import StudioFehler

        modell = SPRACHE.get(kennung)
        if modell is None:
            raise StudioFehler("Dieses Modell kennt Aquaticy nicht. Wähle ein anderes.")
        with self._studio._auftrag(fortschritt, abbruch):
            fortschritt({"phase": "starten", "geladen": 0, "gesamt": 0})
            self._programm(abbruch)
            self._studio.starten(abbruch)
            if not self.da(kennung):
                self._herunterladen(modell, fortschritt, abbruch)
            fortschritt({"phase": "vorbereiten", "geladen": 0, "gesamt": 0})
            with self._reihe():
                self._mit_platz(lambda: self._in_den_speicher(modell), arbeit=True)

    def _programm(self, abbruch: Callable[[], bool]) -> None:
        """Bis 21.0.2 richtete Aquaticy Studio ohne das Sprachprogramm ein."""
        from aquaticy.unsloth_studio import Abgebrochen, StudioFehler

        if setup.sprachprogramm_da(self._studio.data_dir):
            return
        self._studio.stoppen()
        try:
            setup.sprachprogramm(self._studio.data_dir, abbruch)
        except setup.SetupFehler as exc:
            if abbruch():
                raise Abgebrochen("Abgebrochen.") from exc
            raise StudioFehler(str(exc)) from exc

    def _herunterladen(self, modell: Sprachmodell, fortschritt: Callable[[dict[str, Any]], None],
                       abbruch: Callable[[], bool]) -> None:
        from aquaticy.unsloth_studio import (
            LADE_SEKUNDEN,
            Abgebrochen,
            StudioFehler,
            _lade_fehler,
            meldung,
            modell_ordner,
        )

        studio, gesamt = self._studio, int(modell.gb * 1e9)
        frei = setup.frei_gb(modell_ordner())
        if frei is not None and frei < modell.gb + 1:
            raise StudioFehler(f"Zu wenig Platz auf der Festplatte: Es fehlen noch "
                               f"{modell.gb:.1f} GB vom Modell, frei sind {frei:.0f} GB.")
        auftrag = {"repo_id": modell.studio_id, "gguf_variant": modell.variante}
        try:
            studio._json_ruf("POST", "/api/hub/download", json=auftrag, timeout=120)
        except StudioFehler as exc:
            raise StudioFehler(_lade_fehler(str(exc).partition(": ")[2])) from exc
        ende = time.monotonic() + LADE_SEKUNDEN
        while True:
            if abbruch() or time.monotonic() > ende:
                with contextlib.suppress(StudioFehler):
                    studio._ruf("POST", "/api/hub/download/cancel", json=auftrag, timeout=30)
                if abbruch():
                    raise Abgebrochen("Abgebrochen.")
                raise StudioFehler("Das Laden des Modells dauert zu lange.")
            stand = studio._nachfragen("/api/hub/download-status", params=auftrag)
            if stand.get("state") != "running":
                break
            wert = studio._nachfragen("/api/models/gguf-download-progress", params={
                "repo_id": modell.studio_id, "variant": modell.variante,
                "expected_bytes": gesamt})
            fortschritt({"phase": "laden", "geladen": int(wert.get("downloaded_bytes") or 0),
                         "gesamt": int(wert.get("expected_bytes") or gesamt)})
            time.sleep(0.5)
        if stand.get("state") not in ("complete", "completed", "idle") or stand.get("error"):
            raise StudioFehler(_lade_fehler(meldung(stand.get("error"))))

    def _in_den_speicher(self, modell: Sprachmodell) -> None:
        """Laedt *modell*, wenn es noch nicht dran ist. Das dauert ein paar Sekunden."""
        studio = self._studio
        if modell.art == "gehoer":
            studio._json_ruf("POST", "/api/inference/audio/stt/load", timeout=300, json={
                "model": modell.studio_id, "engine": "audiocpp", "device": "cpu"})
            return
        stand = studio._json_ruf("GET", "/api/inference/status", timeout=30)
        if stand.get("active_model") != modell.studio_id or \
                stand.get("gguf_variant") != modell.variante:
            studio._json_ruf("POST", "/api/inference/load", timeout=300, json={
                "model_path": modell.studio_id, "gguf_variant": modell.variante})
        self.im_speicher = modell.studio_id

    def entladen(self) -> bool:
        """Nimmt die Stimme aus dem Grafikspeicher, bevor ein Bild oder Video ihn braucht.

        Was dort liegt, sagt Studio selbst (21.2.4): Dauerte das Laden zu lange, wusste Aquaticy
        nichts davon, und die Stimme blieb liegen. Returns: ob etwas dort lag.
        """
        from aquaticy.unsloth_studio import StudioFehler

        if not self._studio.laeuft():
            return False
        with contextlib.suppress(StudioFehler), self._reihe():  # erst den Satz zu Ende
            stand = self._studio._json_ruf("GET", "/api/inference/status", timeout=30)
            aktiv = str(stand.get("active_model") or "") or self.im_speicher
            if aktiv:
                self._studio._json_ruf("POST", "/api/inference/unload",
                                       json={"model_path": aktiv}, timeout=60)
            self.im_speicher = ""
            return bool(aktiv)
        return False

    def still_seit(self) -> float:
        """Sekunden seit dem letzten Satz."""
        return time.monotonic() - self._zuletzt

    def vergessen(self, modell: Sprachmodell) -> None:
        """Vor dem Loeschen: raus aus dem Speicher. Nur in :meth:`_reihe`."""
        from aquaticy.unsloth_studio import StudioFehler

        with contextlib.suppress(StudioFehler):
            if modell.art == "gehoer":
                self._studio._ruf("POST", "/api/inference/audio/stt/unload", timeout=60)
            elif self.im_speicher == modell.studio_id:
                self._studio._ruf("POST", "/api/inference/unload",
                                  json={"model_path": modell.studio_id}, timeout=60)
                self.im_speicher = ""

    # -- Sprechen und Zuhoeren -----------------------------------------------------------------

    def beschaeftigt(self) -> bool:
        return self._lock.locked()

    @contextlib.contextmanager
    def _reihe(self) -> Iterator[None]:
        """Ein Satz nach dem anderen."""
        from aquaticy.unsloth_studio import Beschaeftigt

        if not self._lock.acquire(timeout=WARTE_SEKUNDEN):
            raise Beschaeftigt("Aquaticy spricht oder hört noch zu. Versuche es gleich noch "
                               "einmal.")
        try:
            yield
        finally:
            self._zuletzt = time.monotonic()
            self._lock.release()
            self._studio._uhr_stellen()

    def _mit_platz(self, tun: Callable[[], T], arbeit: bool = False) -> T:
        """Macht *tun*. Reicht der Grafikspeicher nicht, raeumt Aquaticy auf und versucht es noch
        einmal (21.2.4). Vorher lag dort oft noch das Modell aus dem Chat.

        Nur in :meth:`_reihe`. *arbeit*: Der Aufrufer hat ``_arbeit`` schon.
        """
        from aquaticy.unsloth_studio import Beschaeftigt, StudioFehler

        studio = self._studio
        for versuch in range(3):
            try:
                return tun()
            except Beschaeftigt:
                raise
            except StudioFehler as exc:
                if not SPEICHER.search(str(exc)):
                    raise
                grund = exc
            if versuch == 0:
                # Entsteht gerade ein Bild oder Video, bleibt alles, wo es ist.
                if not arbeit and not studio._arbeit.acquire(blocking=False):
                    raise Beschaeftigt(GERADE_BELEGT) from grund
                try:
                    if not studio.platz_machen(auch_stimme=False):
                        break
                finally:
                    if not arbeit:
                        studio._arbeit.release()
            elif versuch == 1:
                time.sleep(NACHLAUF)  # Der Treiber gibt den Speicher manchmal etwas spaeter frei.
        genau = str(grund).partition("Unsloth Studio meldet: ")[2]
        raise StudioFehler(ZU_ENG + (f" Unsloth Studio meldet: {genau}" if genau else ""))

    def _bereit(self, art: str, kennung: str) -> Sprachmodell:
        """Das Modell ist im Speicher -- oder es gibt einen klaren Grund, warum nicht."""
        from aquaticy.unsloth_studio import Beschaeftigt, StudioFehler

        modell = modelle.sprachmodell(kennung or self.wahl(art), art)
        if modell is None or not self.da(kennung or self.wahl(art)):
            raise StudioFehler(NOCH_NICHT if art == "stimme" else KEIN_GEHOER)
        studio = self._studio
        # Rechnet gerade ein Bild oder Video, darf nichts mehr in den Speicher. Ist das Modell
        # schon dort, geht es trotzdem.
        frei = studio._arbeit.acquire(blocking=False)
        try:
            if not frei and (not studio.laeuft() or not self._im_speicher(modell)):
                raise Beschaeftigt(GERADE_BELEGT)
            if frei:
                studio.starten()
                self._in_den_speicher(modell)
        finally:
            if frei:
                studio._arbeit.release()
        return modell

    def _im_speicher(self, modell: Sprachmodell) -> bool:
        if modell.art == "gehoer":
            stand = self._studio._json_ruf("GET", "/api/inference/audio/stt/status", timeout=30,
                                           params={"check_transformers": "false"})
            programm = stand.get("audiocpp")
            return isinstance(programm, dict) and programm.get("loaded_model") == modell.studio_id
        stand = self._studio._json_ruf("GET", "/api/inference/status", timeout=30)
        return (stand.get("active_model"), stand.get("gguf_variant")) == \
            (modell.studio_id, modell.variante)

    def aufwaermen(self) -> dict[str, bool]:
        """Vor einem Gespraech: beide Modelle in den Speicher. Returns: was davon bereit ist."""
        from aquaticy.unsloth_studio import StudioFehler

        fertig = {}
        for art in SPRACH_ARTEN:
            fertig[art] = False
            if self.wahl(art) and self.da(self.wahl(art)):
                with contextlib.suppress(StudioFehler), self._reihe():
                    self._mit_platz(lambda art=art: self._bereit(art, ""))  # type: ignore[misc]
                    fertig[art] = True
        return fertig

    def spricht(self, sprache: str, modell: str = "") -> bool:
        """Kann die Stimme diese Sprache? Ohne ausgesuchtes Modell stellt sich die Frage nicht."""
        dran = modelle.sprachmodell(modell or self.wahl("stimme"), "stimme")
        return dran is None or not dran.sprachen or sprache in dran.sprachen

    def sprechen(self, text: str, sprache: str = "de", modell: str = "",
                 stimme: str = "") -> bytes:
        """Spricht *text* und gibt den Ton als WAV zurueck. Raises: StudioFehler, Beschaeftigt."""
        from aquaticy.unsloth_studio import StudioFehler

        sauber = " ".join(str(text or "").split())
        if not sauber:
            raise StudioFehler("Es gibt nichts vorzulesen.")
        if len(sauber) > MAX_TEXT:
            raise StudioFehler(f"Der Text ist zu lang. Höchstens {MAX_TEXT} Zeichen gehen auf "
                               "einmal.")

        def satz() -> dict[str, Any]:
            dran = self._bereit("stimme", modell)
            kennung = modell or self.wahl("stimme")
            kann = _sprache(dran, sprache)
            return self._studio._json_ruf(
                "POST", "/api/inference/audio/run", timeout=SPRECH_SEKUNDEN, json={
                    "workflow": "speak", "text": sprechbar(sauber, kann), "part": True,
                    "language": kann,
                    "options": {"voice": dran.stimme(stimme or self.sprecher(kennung))},
                    "cancel_id": "aquaticy-" + secrets.token_hex(12)})

        with self._reihe():
            return self._abholen(self._mit_platz(satz))

    def _abholen(self, wert: dict[str, Any]) -> bytes:
        """Holt den Ton und loescht ihn samt Text in Studio."""
        from aquaticy.unsloth_studio import StudioFehler

        clips, ton = wert.get("clips"), wert.get("audio")
        erster = clips[0] if isinstance(clips, list) and clips else {}
        kennung = str(erster.get("id") or "") if isinstance(erster, dict) else ""
        if KENNUNG_RE.fullmatch(kennung):
            pfad = f"/api/inference/audio/gallery/{kennung}"
            try:
                daten = self._studio._holen(pfad + "/file", MAX_TON)
            finally:
                with contextlib.suppress(StudioFehler):
                    self._studio._ruf("DELETE", pfad, timeout=30)
        else:  # Studio konnte ihn nicht ablegen und schickt ihn gleich mit
            daten = b""
            with contextlib.suppress(ValueError, TypeError):
                daten = base64.b64decode(str((ton or {}).get("data") or ""), validate=True)
        if daten[:4] != b"RIFF" or daten[8:12] != b"WAVE":
            raise StudioFehler("Unsloth Studio hat keinen Ton geliefert.")
        return daten

    def mitschreiben(self, aufnahme: bytes, sprache: str = "de") -> str:
        """Macht aus einer Aufnahme (WAV) Text. Leer: Es war nichts zu hoeren. Raises:
        StudioFehler, Beschaeftigt.
        """
        if not pruefe_aufnahme(aufnahme):
            return ""
        with self._reihe():
            modell = self._bereit("gehoer", "")
            wert = self._studio._json_ruf(
                "POST", "/api/inference/audio/transcribe/raw", timeout=SPRECH_SEKUNDEN,
                params={"model": modell.studio_id, "engine": "audiocpp", "device": "cpu",
                        "language": _sprache(modell, sprache)},
                content=aufnahme, headers={"Content-Type": "audio/wav"})
        return " ".join(str(wert.get("text") or "").split())[:4000]


def _sprache(modell: Sprachmodell, sprache: str) -> str:
    """Die Sprache, wenn das Modell sie kann -- sonst seine erste."""
    kurz = str(sprache or "").lower()[:2]
    return kurz if not modell.sprachen or kurz in modell.sprachen else modell.sprachen[0]


def pruefe_aufnahme(daten: bytes) -> bool:
    """Ist das eine WAV-Aufnahme, wie die Seite sie schickt? Returns: Ist darauf etwas zu hoeren?

    Raises: StudioFehler, wenn sie zu gross, zu lang oder keine ist.
    """
    from aquaticy.unsloth_studio import StudioFehler

    if len(daten) > MAX_AUFNAHME:
        raise StudioFehler("Die Aufnahme ist zu lang. Sprich in kürzeren Teilen.")
    try:
        with wave.open(io.BytesIO(daten)) as ton:
            passt = (ton.getnchannels(), ton.getsampwidth()) == (1, 2) and \
                8_000 <= ton.getframerate() <= 48_000
            sekunden = ton.getnframes() / max(1, ton.getframerate())
            werte = ton.readframes(ton.getnframes())
    except (wave.Error, EOFError, ValueError):
        passt, sekunden, werte = False, 0.0, b""
    if not passt:
        raise StudioFehler("Das ist keine Aufnahme, die Aquaticy versteht.")
    if sekunden > MAX_AUFNAHME_SEKUNDEN:
        raise StudioFehler("Die Aufnahme ist zu lang. Sprich in kürzeren Teilen.")
    if sekunden < 0.2:
        return False
    zahlen = memoryview(werte[:len(werte) // 2 * 2]).cast("h")
    return max(max(zahlen), -min(zahlen)) >= STILLE

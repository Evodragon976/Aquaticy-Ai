"""Quantisierung (18.1.1): ein lokales Ollama-Modell kleiner machen, z. B. von 16 auf 4 Bit.

Ollama rechnet das selbst (``/api/create`` mit ``from`` und ``quantize``). Das geht nur aus einer
Fassung mit 16 oder 32 Bit (F16, BF16, F32). Die meisten fertigen Modelle bei Ollama sind schon
mit 4 Bit gespeichert -- dann sagt Aquaticy das, statt ein zweites Mal zu verkleinern.
Die Kopie bekommt einen eigenen Namen; das Original bleibt, wie es ist.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

#: Die Stufen, die Ollama beim Anlegen kennt. Der Wert ist die Zeile in der Einstellung.
STUFEN: dict[str, str] = {
    "q8_0": "8 Bit",
    "q4_K_M": "4 Bit",
    "q4_K_S": "4 Bit, kleiner",
}
#: Aus diesen Fassungen kann Ollama quantisieren.
QUELLEN = frozenset({"F16", "BF16", "F32"})
#: Ungefaehr so viel Speicher bleibt je Stufe uebrig (16 Bit = 1,0).
ANTEIL = {"q8_0": 0.53, "q4_K_M": 0.30, "q4_K_S": 0.28}
FRIST_SEKUNDEN = 6 * 3600
MAX_ZEILE = 65536
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
_BREITE = re.compile(r"-?(fp16|f16|bf16|fp32|f32)$", re.IGNORECASE)


class QuantError(ValueError):
    """Etwas, das der Mensch wissen muss -- in einem Satz, ohne Technik."""


def gueltiger_name(name: str) -> bool:
    """Wie ``local_model.pull_model``: kein Strich am Anfang, keine Steuerzeichen."""
    return bool(_NAME.fullmatch(name or "")) and ".." not in name


def ziel_name(quelle: str, stufe: str) -> str:
    """Der Name der verkleinerten Kopie: ``llama3.1:8b-fp16`` wird ``llama3.1:8b-q4_k_m``."""
    name, _, tag = quelle.partition(":")
    tag = "" if tag == "latest" else _BREITE.sub("", tag)
    zusatz = stufe.lower()
    return f"{name}:{tag}-{zusatz}" if tag else f"{name}:{zusatz}"


def _native(base_url: str) -> str:
    from aquaticy.local_model import native_base

    return native_base(base_url)


def _zeige(name: str, base_url: str, timeout: float = 10.0) -> dict[str, Any] | None:
    """Ollamas ``/api/show`` fuer *name* -- None, wenn Ollama das Modell nicht kennt.

    Eigene Abfrage: Der Zwischenspeicher in ``local_model`` behaelt die Angaben nicht.

    Raises:
        QuantError: Wenn Ollama nicht erreichbar ist.
    """
    from aquaticy.jsonutil import loads
    from aquaticy.netguard import read_response

    try:
        frist = time.monotonic() + timeout
        with httpx.stream("POST", f"{_native(base_url)}/api/show", json={"model": name},
                          timeout=timeout, trust_env=False) as antwort:
            if antwort.status_code == 404:
                return None
            if antwort.status_code != 200:
                return {}
            daten = loads(read_response(antwort, 4 * 1024 * 1024, frist))
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, UnicodeError) as exc:
        raise QuantError("Ollama ist nicht erreichbar.") from exc
    return daten if isinstance(daten, dict) else {}


def quell_stufe(name: str, base_url: str, timeout: float = 10.0) -> str:
    """Wie *name* gespeichert ist ("F16", "Q4_K_M" ...) -- "" wenn Ollama es nicht sagt."""
    daten = _zeige(name, base_url, timeout)
    if daten is None:
        raise QuantError(f"Ollama kennt das Modell {name} nicht.")
    details = daten.get("details")
    stufe = details.get("quantization_level") if isinstance(details, dict) else None
    return str(stufe).strip().upper()[:32] if isinstance(stufe, str) else ""


def pruefen(quelle: str, stufe: str, base_url: str) -> str:
    """Prueft vorher, ob es geht. Returns: der Name der Kopie. Raises: QuantError."""
    if stufe not in STUFEN:
        raise QuantError("Wähl zuerst eine Stufe: 8 Bit oder 4 Bit.")
    if not gueltiger_name(quelle):
        raise QuantError("Das ist kein gültiger Ollama-Modellname.")
    jetzt = quell_stufe(quelle, base_url)
    if jetzt and jetzt not in QUELLEN:
        raise QuantError(
            f"{quelle} ist schon verkleinert ({jetzt}). Ollama verkleinert nur Modelle mit "
            "16 oder 32 Bit. Lade die 16-Bit-Fassung (oft mit „fp16“ im Namen) und "
            "quantisiere die.")
    if not jetzt:
        raise QuantError(f"Ollama sagt nicht, wie {quelle} gespeichert ist. Quantisieren geht "
                         "nur mit einem Modell in 16 oder 32 Bit.")
    ziel = ziel_name(quelle, stufe)
    # Ollama ueberschreibt beim Anlegen ein Modell mit demselben Namen ohne Rueckfrage --
    # auch eines, das du fertig geladen hast.
    if _zeige(ziel, base_url) is not None:
        raise QuantError(f"Ein Modell {ziel} gibt es schon. Du kannst es direkt wählen. Neu "
                         f"anlegen: erst in Ollama löschen (ollama rm {ziel}).")
    return ziel


def quantisieren(quelle: str, stufe: str, base_url: str, *,
                 frist_sekunden: float = FRIST_SEKUNDEN) -> Iterator[str]:
    """Legt die verkleinerte Kopie an und liefert Ollamas Fortschritt Zeile fuer Zeile.

    Raises:
        QuantError: Wenn es nicht geht oder Ollama abbricht.
    """
    ziel = pruefen(quelle, stufe, base_url)
    ende = time.monotonic() + frist_sekunden
    rest = b""
    fertig = False

    def zeile_lesen(roh: bytes) -> str:
        nonlocal fertig
        from aquaticy.jsonutil import loads

        daten = loads(roh)
        if not isinstance(daten, dict):
            raise QuantError("Ollama hat keinen Stand geliefert.")
        if daten.get("error"):
            raise QuantError("Ollama hat abgebrochen: " + str(daten["error"])[:300])
        status = str(daten.get("status") or "")[:300]
        fertig = fertig or status == "success"
        return status

    try:
        with httpx.stream("POST", f"{_native(base_url)}/api/create",
                          json={"model": ziel, "from": quelle, "quantize": stufe,
                                "stream": True},
                          timeout=120, trust_env=False, follow_redirects=False,
                          headers={"Accept-Encoding": "identity"}) as antwort:
            if not 200 <= antwort.status_code < 300:
                raise QuantError(f"Ollama antwortet mit {antwort.status_code}.")
            for stueck in antwort.iter_bytes(chunk_size=4096):
                if time.monotonic() >= ende:
                    raise QuantError("Das Quantisieren hat zu lange gedauert.")
                rest += stueck
                while b"\n" in rest:
                    zeile, rest = rest.split(b"\n", 1)
                    if len(zeile) > MAX_ZEILE:
                        raise QuantError("Die Antwort von Ollama ist zu groß.")
                    if zeile.strip():
                        status = zeile_lesen(zeile)
                        if status:
                            yield status
                if len(rest) > MAX_ZEILE:
                    raise QuantError("Die Antwort von Ollama ist zu groß.")
            if rest.strip():
                status = zeile_lesen(rest)
                if status:
                    yield status
    except (httpx.HTTPError, ValueError, UnicodeError) as exc:
        if isinstance(exc, QuantError):
            raise
        raise QuantError("Das Quantisieren ist fehlgeschlagen.") from exc
    if not fertig:
        raise QuantError("Ollama hat das Quantisieren nicht abgeschlossen.")


class Auftrag:
    """Hoechstens ein Quantisieren gleichzeitig -- im Hintergrund, mit Stand fuer die Seite."""

    def __init__(self) -> None:
        import threading

        self._lock = threading.Lock()
        self.stand: dict[str, Any] = {"laeuft": False}

    def starten(self, quelle: str, stufe: str, base_url: str, provider: str,
                lauf: Callable[[Callable[[], None]], None] | None = None) -> dict[str, Any]:
        """Prueft und startet. Returns: der neue Stand. Raises: QuantError."""
        with self._lock:
            if self.stand.get("laeuft"):
                raise QuantError("Es wird schon ein Modell quantisiert. Warte, bis es fertig ist.")
            self.stand = {"laeuft": True, "quelle": quelle, "stufe": stufe, "ziel": "",
                          "modell": "", "status": "Startet …", "fertig": False, "fehler": ""}
        # Die Pruefung fragt Ollama (bis zu 10 s je Abfrage) -- ohne die Sperre, damit die
        # Seite den Stand derweil lesen kann. "laeuft" haelt einen zweiten Start fern.
        try:
            ziel = pruefen(quelle, stufe, base_url)
        except BaseException as exc:
            with self._lock:
                self.stand.update(laeuft=False, status="", fehler=(
                    str(exc) if isinstance(exc, QuantError)
                    else "Das Quantisieren ist fehlgeschlagen."))
            raise
        with self._lock:
            self.stand.update(ziel=ziel, modell=f"{provider}/{ziel}")

        def arbeit() -> None:
            try:
                for status in quantisieren(quelle, stufe, base_url):
                    with self._lock:
                        self.stand["status"] = status
                with self._lock:
                    self.stand.update(laeuft=False, fertig=True, status="Fertig.")
            except QuantError as exc:
                with self._lock:
                    self.stand.update(laeuft=False, fehler=str(exc), status="")
            except Exception:  # pragma: no cover - der Stand bleibt nie auf "laeuft" stehen
                with self._lock:
                    self.stand.update(laeuft=False, fehler="Das Quantisieren ist fehlgeschlagen.",
                                      status="")

        if lauf is None:
            import threading

            threading.Thread(target=arbeit, daemon=True, name="aquaticy-quantisieren").start()
        else:
            lauf(arbeit)
        return self.zustand()

    def zustand(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.stand)

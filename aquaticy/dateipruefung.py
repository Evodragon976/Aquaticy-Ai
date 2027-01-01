"""Schnelle Pruefung angehaengter Dateien auf Schadsoftware -- lokal, mit Ai-guard.

Die Maschine dahinter (``aiguard_kern/``) ist dieselbe wie im Aquaticy-Defender und in Aquaticy
Drive, hier ohne die grossen Listen bekannter Viren: nur Regeln und gelernte Modelle. Sie startet
nie etwas, braucht kein Netz und ist nach hoechstens fuenf Sekunden fertig. Wer es gruendlich will,
nimmt den Virenscanner in Aquaticy Drive.
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Final

SAUBER: Final = "sauber"
#: Auffaellig, aber nicht sicher. Die Datei kommt an, und das Modell liest den Hinweis mit.
VORSICHT: Final = "vorsicht"
#: Sicher genug: Aquaticy nimmt die Datei nicht an.
GEFAHR: Final = "gefahr"
#: Nicht ganz geprueft. Das heisst nie "sauber".
OFFEN: Final = "offen"

GEDULD = 5.0
ENTPACKT = 80_000_000


@dataclass(frozen=True)
class Urteil:
    stufe: str = SAUBER
    de: str = ""
    en: str = ""


_OFFEN = Urteil(OFFEN, "Ai-guard konnte die Datei nicht ganz prüfen.",
                "Ai-guard could not check the whole file.")
_schloss = threading.Lock()
_gemerkt: OrderedDict[str, Urteil] = OrderedDict()
#: Mehr als zwei Pruefungen auf einmal wuerden sich nur gegenseitig ausbremsen.
_plaetze = threading.BoundedSemaphore(2)


def pruefen(name: str, daten: bytes) -> Urteil:
    """Das Urteil zu einer Datei. Wirft nie.

    *name* ist der Name, wie er ankam: "rechnung.pdf.exe" faellt nur so auf. Beim Anhaengen und beim
    Absenden fragt die Seite nach derselben Datei, darum merkt sich Aquaticy die letzten Urteile.
    """
    summe = hashlib.sha256(name.encode("utf-8", "replace") + b"\0")
    summe.update(daten)
    kennung = summe.hexdigest()
    with _schloss:
        if kennung in _gemerkt:
            _gemerkt.move_to_end(kennung)
            return _gemerkt[kennung]
    if not _plaetze.acquire(timeout=GEDULD * 3):
        return _OFFEN
    try:
        urteil = _pruefen(name, daten)
    except Exception:  # Eine kaputte Datei darf die Nachricht nicht verhindern.
        urteil = _OFFEN
    finally:
        _plaetze.release()
    if urteil.stufe != OFFEN:
        with _schloss:
            _gemerkt[kennung] = urteil
            while len(_gemerkt) > 128:
                _gemerkt.popitem(last=False)
    return urteil


def _pruefen(name: str, daten: bytes) -> Urteil:
    from aquaticy.aiguard_kern import Pruefer

    ergebnis = Pruefer(geduld=GEDULD, gesamt=ENTPACKT).pruefe(daten, name)
    for fund in ergebnis.sortiert():
        if fund.stufe == SAUBER:
            continue
        # Ein gelerntes Modell schaetzt nur. Darauf allein lehnt Aquaticy nie eine Datei ab.
        sicher = fund.stufe == GEFAHR and fund.quelle != "modell"
        return Urteil(GEFAHR if sicher else VORSICHT, fund.de, fund.en)
    return _OFFEN if "zeit" in ergebnis.luecken else Urteil()


def absage(name: str, urteil: Urteil) -> tuple[str, str]:
    """Warum Aquaticy die Datei nicht annimmt, auf Deutsch und Englisch."""
    return (f"Ai-guard nimmt „{name}“ nicht an: {urteil.de} Öffne die Datei nicht.",
            f"Ai-guard does not accept “{name}”: {urteil.en} Do not open the file.")

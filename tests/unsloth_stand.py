"""Was ``GET /api/unsloth`` liefert, fertig zum Aendern -- fuer die Tests der Oberflaeche."""

from __future__ import annotations

from typing import Any

from aquaticy import unsloth_modelle as m

BILD = "unsloth/Z-Image-Turbo-GGUF"
VIDEO = "unsloth/Wan2.2-TI2V-5B-GGUF"


def stand(*, bild: str = BILD, video: str = "", bearbeiten: str = "", stimme: str = "",
          gehoer: str = "",
          da: tuple[str, ...] = (BILD,), laden: dict[str, Any] | None = None,
          karte: bool = True, eingerichtet: bool = True, **mehr: Any) -> dict[str, Any]:
    """So antwortet ``web.unsloth_stand`` -- mit allen Modellen, die Aquaticy kennt."""
    videos = {"unsloth/Wan2.2-TI2V-5B-GGUF", "QuantStack/Wan2.2-T2V-A14B-GGUF",
              "city96/Wan2.1-T2V-14B-gguf", "samuelchristlie/Wan2.1-T2V-1.3B-GGUF",
              "unsloth/LTX-2.5-GGUF", "unsloth/LTX-2.3-GGUF", "unsloth/MiniMax-H3-GGUF"}

    def medien(art: str) -> list[dict[str, Any]]:
        return [{"id": k, "name": k.split("/")[1].removesuffix("-GGUF").removesuffix("-gguf"),
                 "art": art, "empfohlen": k in (BILD, VIDEO), **m.angaben(k), "da": k in da}
                for k in (m.BEARBEITEN if art == "bearbeiten" else m.MEDIEN)
                if art == "bearbeiten" or ((k in videos) == (art == "video") and "-Edit-" not in k)
                ] if eingerichtet else []

    def sprache(art: str) -> list[dict[str, Any]]:
        return [{"id": k, "name": w.name, "gb": w.gb, "satz": w.satz, "satz_en": w.satz_en,
                 "karte": w.karte, "da": k in da, "empfohlen": k == m.empfohlen(art, karte),
                 "stimmen": [{"id": s.kennung, "name": s.name, "frau": s.frau} for s in w.stimmen],
                 "sprecher": w.stimme("")}
                for k, w in m.SPRACHE.items() if w.art == art] if eingerichtet else []

    return {
        "ok": True, "erlaubt": True,
        "einrichtung": {"an": True, "eingerichtet": eingerichtet, "laeuft": False,
                        "version": "2026.12.18" if eingerichtet else "", "schritt": "",
                        "fehler": "", "hindernis": "", "entfernt": False},
        "modelle": {art: medien(art) for art in ("bild", "bearbeiten", "video")},
        "wahl": {"bild": bild, "video": video, "bearbeiten": bearbeiten},
        "geladen": sorted(k for k in da if k in m.MEDIEN),
        "sprache": {"modelle": {art: sprache(art) for art in m.SPRACH_ARTEN},
                    "wahl": {"stimme": stimme, "gehoer": gehoer}},
        "geprueft": True, "laden": laden or {"laeuft": False},
        "gpu": "NVIDIA GeForce RTX 4070" if karte else "", "vram": 12.0 if karte else 0,
        "beschleunigt": karte, "video": karte, **mehr}

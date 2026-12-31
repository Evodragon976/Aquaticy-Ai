"""Welche Modelle es fuer Bilder, Videos und Sprache gibt, und was Aquaticy dazu weiss (21.1.2).

Geladen wird nur, was in Studios eigenem Katalog steht oder in einer der festen Listen hier -- nie
eine beliebige Adresse.

* :data:`MEDIEN` sagt zu den Modellen fuer Bilder und Videos, wie viel sie laden und von wem sie
  sind. Die Groesse nennt Studio selbst (``download-plan``, abgelesen am 31.12.2026).
* :data:`ZUSATZ` sind Modelle, die Studios Katalog nicht nennt, sein Bildprogramm aber kennt: Es
  nimmt sie an und nennt ihre Groesse. Gerechnet hat sie hier noch keiner.
* :data:`BEARBEITEN` sind die Modelle von Qwen, die ein vorhandenes Bild veraendern (21.1.4).
* :data:`FILME` sagt, wie lang die Videomodelle am Stueck drehen (21.1.4).
* :data:`SPRACHE` sind die Modelle zum Sprechen und Zuhoeren, mit fester Datei. Alle ausser
  Qwen3-ASR 1.7B liefen am echten Studio, auf Deutsch und Englisch. Nicht dabei ist, was dort
  auffiel: Canary uebersetzte deutsche Saetze still ins Englische.

Eine Stimme nachmachen (Studio nennt es "clone") bietet Aquaticy nicht an, nur eingebaute Stimmen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: So heisst der Ordner mit allen Sprachmodellen. Dahinter kommt der Name des Modells.
SPRACH_REPO = "audio-cpp/audio.cpp-gguf"


@dataclass(frozen=True)
class Medium:
    """Ein Modell fuer Bilder oder Videos."""

    gb: float  # alles zusammen: das Modell und die Teile, die es dazu braucht
    von: str = ""
    schnell: bool = False  # rechnet nur wenige Schritte
    privat: bool = False  # die Lizenz erlaubt keine Nutzung fuer Geld


MEDIEN: dict[str, Medium] = {
    "unsloth/Z-Image-Turbo-GGUF": Medium(12.2, "Alibaba", schnell=True),
    "unsloth/Z-Image-GGUF": Medium(12.2, "Alibaba"),
    "unsloth/MiniMax-H3-Image-GGUF": Medium(34.2, "MiniMax"),
    "unsloth/flux-3-image-klein-GGUF": Medium(8.5, "Black Forest Labs", schnell=True),
    "unsloth/flux-3-image-klein-base-GGUF": Medium(8.5, "Black Forest Labs"),
    "unsloth/MOSS-Image-SFT-GGUF": Medium(13.2),
    "unsloth/MOSS-Image-Base-GGUF": Medium(13.2),
    "unsloth/Qwen-Image-2.1-GGUF": Medium(11.2, "Alibaba", privat=True),
    "unsloth/Qwen-Image-2.1-Turbo-GGUF": Medium(11.2, "Alibaba", schnell=True, privat=True),
    "unsloth/Qwen-Image-2512-GGUF": Medium(18.2, "Alibaba"),
    "unsloth/Qwen-Image-GGUF": Medium(17.8, "Alibaba"),
    "unsloth/Qwen-Image-Edit-2511-GGUF": Medium(19.1, "Alibaba"),
    "unsloth/Qwen-Image-Edit-2509-GGUF": Medium(19.1, "Alibaba"),
    "unsloth/FLUX.1-schnell-GGUF": Medium(17.5, "Black Forest Labs", schnell=True),
    "unsloth/FLUX.1-dev-GGUF": Medium(17.0, "Black Forest Labs", privat=True),
    "QuantStack/FLUX.1-Krea-dev-GGUF": Medium(17.0, "Black Forest Labs", privat=True),
    "unsloth/FLUX.2-klein-4B-GGUF": Medium(11.0, "Black Forest Labs", schnell=True),
    "unsloth/FLUX.2-klein-9B-GGUF": Medium(22.4, "Black Forest Labs", schnell=True, privat=True),
    "vantagewithai/Krea-2-Turbo-GGUF": Medium(12.3, "Krea", schnell=True),
    "unsloth/FLUX.2-dev-GGUF": Medium(45.4, "Black Forest Labs", privat=True),
    "unsloth/Wan2.2-TI2V-5B-GGUF": Medium(10.9, "Alibaba"),
    "QuantStack/Wan2.2-T2V-A14B-GGUF": Medium(25.6, "Alibaba"),
    "city96/Wan2.1-T2V-14B-gguf": Medium(16.4, "Alibaba"),
    "samuelchristlie/Wan2.1-T2V-1.3B-GGUF": Medium(7.3, "Alibaba"),
    "unsloth/LTX-2.5-GGUF": Medium(43.1, "Lightricks", schnell=True),
    "unsloth/LTX-2.3-GGUF": Medium(25.9, "Lightricks", schnell=True),
    "unsloth/MiniMax-H3-GGUF": Medium(33.6, "MiniMax"),
}

#: Diese Modelle nennt Studios Katalog nicht. Aquaticy haengt sie an, solange er selbst etwas nennt.
ZUSATZ: tuple[tuple[str, str], ...] = (
    ("bild", "vantagewithai/Krea-2-Turbo-GGUF"),
    ("bild", "unsloth/FLUX.2-dev-GGUF"),
    ("video", "QuantStack/Wan2.2-T2V-A14B-GGUF"),
    ("video", "city96/Wan2.1-T2V-14B-gguf"),
    ("video", "samuelchristlie/Wan2.1-T2V-1.3B-GGUF"),
)

#: Diese Modelle veraendern ein vorhandenes Bild -- mit so vielen Bildern auf einmal. Die beiden 2.1
#: erstellen auch neue, die beiden "Edit" nicht. Das erste schlaegt Aquaticy vor: Es rechnet nur
#: wenige Schritte und ist viel kleiner.
BEARBEITEN: dict[str, int] = {
    "unsloth/Qwen-Image-2.1-Turbo-GGUF": 10,
    "unsloth/Qwen-Image-2.1-GGUF": 10,
    "unsloth/Qwen-Image-Edit-2511-GGUF": 3,
    "unsloth/Qwen-Image-Edit-2509-GGUF": 3,
}


@dataclass(frozen=True)
class Film:
    """Wie ein Videomodell am besten arbeitet (21.1.4), siehe ``unsloth_film.py``."""

    teil: float = 5.0  # so viele Sekunden dreht es am Stueck. Laenger wird es in Teilen.
    sonst: float = 5.0  # so lang wird es, wenn niemand etwas dazu sagt
    felder: bool = False  # will Bild, Geraeusche und Musik in drei Feldern (MiniMax)


#: LTX und MiniMax-H3 sind fuer laengere Videos gemacht und bringen Ton mit. Wan (ohne Eintrag) ist
#: stumm und hat mit fuenf Sekunden gelernt; mehr am Stueck wird dort unruhig.
FILME: dict[str, Film] = {
    "unsloth/LTX-2.5-GGUF": Film(teil=10, sonst=10),
    "unsloth/LTX-2.3-GGUF": Film(teil=10, sonst=10),
    "unsloth/MiniMax-H3-GGUF": Film(teil=10, sonst=10, felder=True),
}

#: Hier nennt Studio keine Fassung, die als Vorgabe taugt. Dann nimmt Aquaticy diese Datei.
DATEI: dict[str, str] = {
    "QuantStack/Wan2.2-T2V-A14B-GGUF": "HighNoise/Wan2.2-T2V-A14B-HighNoise-Q4_K_M.gguf",
}


@dataclass(frozen=True)
class Stimme:
    kennung: str
    name: str
    frau: bool


@dataclass(frozen=True)
class Sprachmodell:
    """Ein Modell zum Sprechen ("stimme") oder zum Zuhoeren ("gehoer")."""

    art: str
    name: str
    ordner: str  # in SPRACH_REPO
    variante: str  # so nennt Studio die Fassung
    datei: str  # im Ordner -- daran sieht Aquaticy, ob das Modell da ist
    gb: float
    satz: str
    satz_en: str
    sprachen: tuple[str, ...] = ()  # leer: fast alle
    stimmen: tuple[Stimme, ...] = ()
    karte: bool = False  # ohne Grafikkarte langsamer, als jemand zuhoert

    @property
    def studio_id(self) -> str:
        return f"{SPRACH_REPO}/{self.ordner}"

    def stimme(self, kennung: str) -> str:
        """*kennung*, wenn es diese Stimme gibt -- sonst die erste."""
        alle = [s.kennung for s in self.stimmen]
        return kennung if kennung in alle else (alle or [""])[0]


def _stimmen(frauen: str, maenner: str) -> tuple[Stimme, ...]:
    """Aus ``"af_heart=Heart ..."`` -- ohne "=" ist der Name die Kennung mit grossem Anfang."""
    fertig = []
    for text, frau in ((frauen, True), (maenner, False)):
        for eintrag in text.split():
            kennung, _, name = eintrag.partition("=")
            fertig.append(Stimme(kennung, (name or kennung.capitalize()).replace("_", " "), frau))
    return tuple(fertig)


SPRACHE: dict[str, Sprachmodell] = {
    "supertonic-3": Sprachmodell(
        "stimme", "Supertonic 3", "Supertonic-3-GGUF", "Q8_0", "supertonic-3-q8_0.gguf", 0.2,
        "Sehr schnell, auch ohne Grafikkarte. Spricht Deutsch, Englisch und viele andere Sprachen.",
        "Very fast, even without a graphics card. Speaks German, English and many other languages.",
        sprachen=("en", "ko", "ja", "ar", "bg", "cs", "da", "de", "el", "es", "et", "fi", "fr",
                  "hi", "hr", "hu", "id", "it", "lt", "lv", "nl", "pl", "pt", "ro", "ru", "sk",
                  "sl", "sv", "tr", "uk", "vi"),
        stimmen=_stimmen("F1=Frau_1 F2=Frau_2 F3=Frau_3 F4=Frau_4 F5=Frau_5",
                         "M1=Mann_1 M2=Mann_2 M3=Mann_3 M4=Mann_4 M5=Mann_5")),
    "qwen3-tts-1.7b": Sprachmodell(
        "stimme", "Qwen3-TTS 1.7B", "Qwen3-TTS-12Hz-1.7B-CustomVoice-GGUF", "Q8_0",
        "qwen3-tts-12hz-1.7b-customvoice-q8_0.gguf", 2.8,
        "Das große Sprachmodell von Qwen. Braucht eine Grafikkarte. Die Stimmen kommen aus anderen "
        "Ländern und können auf Deutsch einen Akzent haben.",
        "Qwen's large speech model. Needs a graphics card. The voices come from other countries "
        "and may have an accent in German.",
        sprachen=("de", "en", "zh", "ja", "ko", "fr", "ru", "pt", "es", "it"),
        stimmen=_stimmen("sohee vivian serena ono_anna=Ono_Anna",
                         "ryan aiden eric dylan uncle_fu=Uncle_Fu"),
        karte=True),
    "pocket-tts-de": Sprachmodell(
        "stimme", "Pocket TTS Deutsch", "PocketTTS-GGUF", "german/Q8_0",
        "german/pocket-tts-german-q8_0.gguf", 0.3,
        "Klein und schnell, auch ohne Grafikkarte. Spricht nur Deutsch.",
        "Small and fast, even without a graphics card. Speaks only German.",
        sprachen=("de",),
        stimmen=_stimmen("alba anna eve jane lola mary vera",
                         "charles george juergen=Jürgen michael paul rafael")),
    "kokoro": Sprachmodell(
        "stimme", "Kokoro", "Kokoro-82M-GGUF", "kokoro-82m/Q8_0", "kokoro-82m-q8_0.gguf", 0.2,
        "Klein und schnell, auch ohne Grafikkarte. Spricht nur Englisch.",
        "Small and fast, even without a graphics card. Speaks only English.",
        sprachen=("en",),
        stimmen=_stimmen("af_heart=Heart af_bella=Bella af_nova=Nova bf_emma=Emma bf_lily=Lily",
                         "am_michael=Michael am_fenrir=Fenrir bm_george=George bm_fable=Fable")),
    "parakeet-v3": Sprachmodell(
        "gehoer", "Parakeet v3", "Parakeet-TDT-0.6B-v3-GGUF", "parakeet-tdt-0.6b-v3/Q8_0",
        "parakeet-tdt-0.6b-v3-q8_0.gguf", 0.9,
        "Sehr schnell, auch ohne Grafikkarte. Versteht Deutsch, Englisch und 23 andere Sprachen "
        "aus Europa.",
        "Very fast, even without a graphics card. Understands German, English and 23 other "
        "European languages.",
        sprachen=("en", "es", "fr", "de", "bg", "hr", "cs", "da", "nl", "et", "fi", "el", "hu",
                  "it", "lv", "lt", "mt", "pl", "pt", "ro", "sk", "sl", "sv", "ru", "uk")),
    "qwen3-asr-0.6b": Sprachmodell(
        "gehoer", "Qwen3-ASR 0.6B", "Qwen3-ASR-0.6B-GGUF", "Q8_0", "qwen3-asr-0.6b-q8_0.gguf", 1.2,
        "Versteht auch Sprachen außerhalb von Europa. Braucht etwas länger.",
        "Also understands languages from outside Europe. Takes a little longer."),
    "qwen3-asr-1.7b": Sprachmodell(
        "gehoer", "Qwen3-ASR 1.7B", "Qwen3-ASR-1.7B-GGUF", "Q8_0", "qwen3-asr-1.7b-q8_0.gguf", 2.5,
        "Die große Fassung. Braucht am längsten.",
        "The large version. Takes the longest."),
}

#: Zum Sprechen und zum Zuhoeren.
SPRACH_ARTEN = ("stimme", "gehoer")
#: Was Aquaticy vorschlaegt: mit und ohne Grafikkarte.
EMPFOHLEN = {"stimme": ("qwen3-tts-1.7b", "supertonic-3"), "gehoer": ("parakeet-v3",) * 2}


def empfohlen(art: str, karte: bool) -> str:
    """Welches Sprachmodell Aquaticy auf diesem Rechner vorschlaegt."""
    return EMPFOHLEN[art][0 if karte else 1]


def sprachmodell(kennung: str, art: str = "") -> Sprachmodell | None:
    modell = SPRACHE.get(str(kennung or ""))
    return modell if modell is not None and art in ("", modell.art) else None


def angaben(modell: str) -> dict[str, Any]:
    """Was die Seite neben einem Modell fuer Bilder oder Videos zeigt. Unbekannt: nichts."""
    wert = MEDIEN.get(modell)
    if wert is None:
        return {}
    return {"gb": wert.gb, "von": wert.von, "schnell": wert.schnell, "privat": wert.privat,
            "ton": modell in FILME}

"""Einstellungen, die Aquaticy auf Bitte selbst aendern darf.

"Mach den Hintergrund weiss", "such lieber auf Englisch", "nimm weniger
Subagenten" -- solche Bitten sollen im Gespraech erledigt sein und nicht in
einem Formular. Dieses Modul sagt, welche Einstellungen dafuer in Frage
kommen, wie ein Wert dafuer aussehen muss, und schreibt ihn weg.

**Die Grenze.** Aenderbar ist, was Geschmack, Sprache und Aufwand betrifft.
Nicht aenderbar ist alles, was Aquaticy mehr Zugriff auf fremdes Eigentum gaebe:

* API-Schluessel und Zugangstoken jeder Art,
* ob er im Haus schalten darf (``HA_CONTROL``),
* ob er Mail und Kalender lesen darf (``GOOGLE``),
* ob und wie er ins Lager schreiben darf (``STORAGE_ACCESS``),
* ob er ins Heimnetz sehen darf (``LAN_ENABLED``),
* ob er sich Dinge merken darf (``MEMORY``),
* ob er sich an die Rechts-Leitplanken haelt (``LEGAL_GUARD``) -- die schaltet
  nur ein Ultra-Konto in den Einstellungen ab, nie ein Satz im Chat,
* ob die virtual machine ins Internet darf und er sie bedient wie ein Mensch
  (``VM_USER_MODE``), und welches Abbild dort laeuft.

Das ist kein Misstrauen gegen das Modell, sondern eine Bauweise: Wer die
Rechte vergibt, darf nicht derselbe sein, der sie bekommt. Sonst waere die
dreistufige Rechteauswahl beim Lager eine Verabredung statt einer Grenze --
ein Satz im Chat wuerde genuegen, um sie aufzuheben. Diese Schalter bleiben
beim Menschen vor der Oberflaeche.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

APPEARANCE = "aussehen"


PALETTE = "farbschema"


PALETTE_IDS: dict[str, str] = {
    "standard": "",
    "schlicht": "mono",
}


class BadValue(ValueError):
    """Der Wert passt nicht zu dieser Einstellung."""


@dataclass(frozen=True)
class Preference:
    """Eine Einstellung, die im Gespraech geaendert werden darf."""

    name: str
    key: str
    kind: str
    label: str
    choices: tuple[str, ...] = ()
    low: int = 0
    high: int = 0
    aliases: tuple[str, ...] = field(default_factory=tuple)


CATALOGUE: tuple[Preference, ...] = (
    Preference(
        APPEARANCE,
        "",
        "auswahl",
        "Erscheinungsbild",
        choices=("hell", "dunkel"),
        aliases=("hintergrund", "farbe", "theme", "design", "modus"),
    ),
    Preference(
        PALETTE,
        "",
        "auswahl",
        "Farbschema",
        choices=tuple(PALETTE_IDS),
        aliases=("farbschemata", "farben", "farbmuster", "farbkombination", "schema"),
    ),
    Preference(
        "ort",
        "AQUATICY_LOCATION",
        "text",
        "Standard-Ort",
        aliases=("standort", "stadt", "ortsfilter"),
    ),
    Preference("sprache", "AQUATICY_LANG", "text", "Sprache der Suche"),
    Preference("land", "AQUATICY_COUNTRY", "text", "Land der Suche"),
    Preference(
        "suchmaschine",
        "AQUATICY_SEARCH_BACKEND",
        "auswahl",
        "Suchmaschine",
        choices=("duckduckgo", "searxng", "brave", "tavily"),
    ),
    Preference(
        "formulierungen",
        "AQUATICY_SEARCH_VARIANTS",
        "zahl",
        "Formulierungen je Suche",
        low=1,
        high=3,
    ),
    Preference(
        "kontextfenster",
        "AQUATICY_CONTEXT_TOKENS",
        "zahl",
        "Kontextfenster lokaler Modelle",
        low=0,
        high=200_000,
    ),
    Preference(
        "browser_fallback",
        "AQUATICY_ENABLE_PLAYWRIGHT",
        "schalter",
        "Seiten notfalls im Browser laden",
        aliases=("playwright",),
    ),
    Preference("modell", "AQUATICY_MODEL", "modell", "Hauptmodell", aliases=("ki", "llm")),
)


PROTECTED: dict[str, str] = {
    "AQUATICY_HA_CONTROL": "ob ich im Haus schalten darf",
    "AQUATICY_HA_DIRECT": "ob ich im Haus ohne Rückfrage schalten darf",
    "AQUATICY_GOOGLE": "ob ich Mail und Kalender lesen darf",
    "AQUATICY_GOOGLE_WRITE": "ob ich bei Google etwas ändern darf",
    "AQUATICY_GOOGLE_DIRECT": "ob ich bei Google ohne Rückfrage etwas ändern darf",
    "AQUATICY_STORAGE_ACCESS": "was ich im Lager darf",
    "AQUATICY_STORAGE_URL": "welches Lager angebunden ist",
    "AQUATICY_LAN_ENABLED": "ob ich ins Heimnetz sehen darf",
    "AQUATICY_HA_URL": "welches Zuhause angebunden ist",
    "AQUATICY_MEMORY": "ob ich mir Dinge merken darf",
    "AQUATICY_LEGAL_GUARD": "ob ich mich an die Leitplanken nach Grundgesetz und BGB halte",
    "AQUATICY_VM_USER_MODE": (
        "ob ich die virtual machine mit Internet bediene wie ein Mensch (User mode)"
    ),
    "AQUATICY_VM_INTERNET": "ob die virtual machine ins Internet darf (nur Ultra)",
    "AQUATICY_VM_LAN": "ob die virtual machine auch ins lokale Netz darf (nur Ultra)",
    "AQUATICY_VM_DESKTOP_IMAGE": "welches Abbild der User mode benutzt",
    "AQUATICY_VM_IMAGE": "welches Abbild die virtual machine benutzt",
    "AQUATICY_GITHUB_TOKEN": "mit welchem Zugang ich GitHub lese",
    "AQUATICY_DRIVE_KEY": "welches Aquaticy Drive verbunden ist",
    "AQUATICY_ADDONS": (
        "welche Add-ons installiert, eingeschaltet und angemeldet sind (GitHub, "
        "WhatsApp, Signal, Blender, Wetter, Feeds)"
    ),
}


PROTECTED_ALIASES: dict[str, str] = {
    "AQUATICY_RECHTSRAHMEN": "AQUATICY_LEGAL_GUARD",
    "AQUATICY_LEITPLANKEN": "AQUATICY_LEGAL_GUARD",
    "AQUATICY_RECHTS_LEITPLANKEN": "AQUATICY_LEGAL_GUARD",
    "AQUATICY_GUARDRAILS": "AQUATICY_LEGAL_GUARD",
    "AQUATICY_RECHTSPRUEFUNG": "AQUATICY_LEGAL_GUARD",
    "AQUATICY_RECHTSPRÜFUNG": "AQUATICY_LEGAL_GUARD",
    "AQUATICY_USER_MODE": "AQUATICY_VM_USER_MODE",
    "AQUATICY_USERMODE": "AQUATICY_VM_USER_MODE",
    "AQUATICY_WERKSTATT_INTERNET": "AQUATICY_VM_INTERNET",
    "AQUATICY_VM_NETZ": "AQUATICY_VM_INTERNET",
    "AQUATICY_VM_NET": "AQUATICY_VM_INTERNET",
    "AQUATICY_VM_HEIMNETZ": "AQUATICY_VM_LAN",
    "AQUATICY_VM_LOKALES_NETZ": "AQUATICY_VM_LAN",
    "AQUATICY_DESKTOP": "AQUATICY_VM_USER_MODE",
    "AQUATICY_GITHUB": "AQUATICY_GITHUB_TOKEN",
    "AQUATICY_DRIVE": "AQUATICY_DRIVE_KEY",
    "AQUATICY_ADDON": "AQUATICY_ADDONS",
    "AQUATICY_ADD_ONS": "AQUATICY_ADDONS",
    "AQUATICY_ERWEITERUNGEN": "AQUATICY_ADDONS",
    "AQUATICY_WHATSAPP": "AQUATICY_ADDONS",
    "AQUATICY_SIGNAL": "AQUATICY_ADDONS",
    "AQUATICY_TELEGRAM": "AQUATICY_ADDONS",
    "AQUATICY_BLENDER": "AQUATICY_ADDONS",
    "AQUATICY_LOGIN_APPS": "AQUATICY_ADDONS",
}

_YES = frozenset({"an", "ein", "ja", "true", "1", "aktiv", "on", "yes"})
_NO = frozenset({"aus", "nein", "false", "0", "inaktiv", "off", "no"})


_LIGHT = frozenset({"hell", "weiss", "weiß", "light", "tag", "hellmodus"})
_DARK = frozenset({"dunkel", "schwarz", "dark", "nacht", "dunkelmodus"})


def find(name: str) -> Preference | None:
    """Sucht eine Einstellung ueber ihren Namen oder einen gelaeufigen Zweitnamen."""
    wanted = (name or "").strip().lower().replace(" ", "_").replace("-", "_")
    if not wanted:
        return None
    for preference in CATALOGUE:
        if wanted == preference.name or wanted in preference.aliases:
            return preference
    return None


def refusal(name: str) -> str:
    """Die Begruendung, wenn *name* absichtlich nicht aenderbar ist.

    Leerer String heisst: der Name ist einfach unbekannt, keine Grenze.
    """
    wanted = (name or "").strip().upper().replace(" ", "_").replace("-", "_")
    if not wanted.startswith("AQUATICY_"):
        wanted = f"AQUATICY_{wanted}"
    reason = PROTECTED.get(PROTECTED_ALIASES.get(wanted, wanted))
    if reason:
        return (
            f"Das ändere ich nicht aus dem Gespräch heraus -- es entscheidet, "
            f"{reason}. Wer Rechte vergibt, darf nicht derselbe sein, der sie "
            f"bekommt. Das steht in den Einstellungen und gehört dorthin."
        )
    if "KEY" in wanted or "TOKEN" in wanted or "SECRET" in wanted:
        return (
            "Zugangsdaten trage ich nicht aus dem Gespräch heraus ein. Sie "
            "gehören in die Einstellungen, wo sie niemand mitliest."
        )
    return ""


#: 20.2.5: Sprache und Land speichert die Suche als Kuerzel. "Englisch" oder "Deutschland" standen
#: vorher woertlich in der Einstellung, und jede Suche lief mit einer Region, die es nicht gibt.
_SPRACHEN = {
    "deutsch": "de", "german": "de", "englisch": "en", "english": "en",
    "französisch": "fr", "franzoesisch": "fr", "french": "fr", "spanisch": "es",
    "spanish": "es", "italienisch": "it", "italian": "it", "niederländisch": "nl",
    "niederlaendisch": "nl", "holländisch": "nl", "dutch": "nl", "polnisch": "pl",
    "polish": "pl", "türkisch": "tr", "tuerkisch": "tr", "turkish": "tr", "russisch": "ru",
    "russian": "ru", "ukrainisch": "uk", "ukrainian": "uk", "portugiesisch": "pt",
    "portuguese": "pt", "dänisch": "da", "daenisch": "da", "danish": "da", "schwedisch": "sv",
    "swedish": "sv", "norwegisch": "no", "norwegian": "no", "finnisch": "fi", "finnish": "fi",
    "tschechisch": "cs", "czech": "cs", "slowakisch": "sk", "slowenisch": "sl",
    "ungarisch": "hu", "hungarian": "hu", "griechisch": "el", "greek": "el", "rumänisch": "ro",
    "rumaenisch": "ro", "romanian": "ro", "bulgarisch": "bg", "kroatisch": "hr",
    "croatian": "hr", "serbisch": "sr", "arabisch": "ar", "arabic": "ar", "hebräisch": "he",
    "hebrew": "he", "japanisch": "ja", "japanese": "ja", "koreanisch": "ko", "korean": "ko",
    "chinesisch": "zh", "chinese": "zh", "hindi": "hi",
}
_LAENDER = {
    "deutschland": "de", "germany": "de", "österreich": "at", "oesterreich": "at",
    "austria": "at", "schweiz": "ch", "switzerland": "ch", "liechtenstein": "li",
    "luxemburg": "lu", "luxembourg": "lu", "usa": "us", "vereinigte staaten": "us",
    "united states": "us", "amerika": "us", "großbritannien": "gb", "grossbritannien": "gb",
    "england": "gb", "uk": "gb", "vereinigtes königreich": "gb", "united kingdom": "gb",
    "irland": "ie", "ireland": "ie", "frankreich": "fr", "france": "fr", "spanien": "es",
    "spain": "es", "italien": "it", "italy": "it", "portugal": "pt", "niederlande": "nl",
    "netherlands": "nl", "holland": "nl", "belgien": "be", "belgium": "be", "polen": "pl",
    "poland": "pl", "tschechien": "cz", "dänemark": "dk", "daenemark": "dk", "denmark": "dk",
    "schweden": "se", "sweden": "se", "norwegen": "no", "norway": "no", "finnland": "fi",
    "finland": "fi", "türkei": "tr", "tuerkei": "tr", "turkey": "tr", "griechenland": "gr",
    "greece": "gr", "ungarn": "hu", "hungary": "hu", "rumänien": "ro", "romania": "ro",
    "bulgarien": "bg", "kroatien": "hr", "croatia": "hr", "ukraine": "ua", "kanada": "ca",
    "canada": "ca", "australien": "au", "australia": "au", "japan": "jp", "südkorea": "kr",
    "china": "cn", "indien": "in", "india": "in", "brasilien": "br", "brazil": "br",
    "mexiko": "mx", "mexico": "mx",
}
_KUERZEL: dict[str, dict[str, str]] = {"sprache": _SPRACHEN, "land": _LAENDER}


def _kuerzel(preference: Preference, raw: str) -> str:
    """"Englisch" -> "en", "Deutschland" -> "de". Ein Kuerzel bleibt, wie es ist."""
    klein = " ".join(raw.lower().split())
    if not klein:
        raise BadValue(f"{preference.label}: dafür braucht es einen Wert.")
    gefunden = _KUERZEL[preference.name].get(klein, klein)
    if not re.fullmatch(r"[a-z]{2}", gefunden):
        beispiel = "en" if preference.name == "sprache" else "at"
        raise BadValue(f"{preference.label}: ein Kürzel mit zwei Buchstaben, z. B. {beispiel}.")
    return gefunden


def coerce(preference: Preference, value: str) -> str:
    """Macht aus einer Nutzereingabe den Wert, der gespeichert wird.

    Raises:
        BadValue: Wenn der Wert nicht zu dieser Einstellung passt.
    """
    raw = str(value if value is not None else "").strip()

    from aquaticy.config import env_value_problem

    problem = env_value_problem(raw)
    if problem:
        raise BadValue(f"{preference.label}: {problem}")
    if preference.kind == "text" and len(raw) > 200:
        raise BadValue(f"{preference.label}: höchstens 200 Zeichen.")

    if preference.name == APPEARANCE:
        low = raw.lower()
        if low in _LIGHT:
            return "hell"
        if low in _DARK:
            return "dunkel"
        raise BadValue("Für das Erscheinungsbild geht 'hell' oder 'dunkel'.")

    if preference.name == PALETTE:
        raw = (
            raw.lower()
            .replace("é", "e")
            .replace(" ", "_")
            .replace("-", "_")
        )
        if raw in ("gruen", "grün", "jetzig", "normal"):
            raw = "standard"
        if raw in ("mono", "schwarz_weiss", "schwarzweiss", "sw", "einfach", "minimal"):
            raw = "schlicht"

    if preference.kind == "schalter":
        low = raw.lower()
        if low in _YES:
            return "true"
        if low in _NO:
            return "false"
        raise BadValue(f"{preference.label}: 'an' oder 'aus'.")

    if preference.name in _KUERZEL:
        return _kuerzel(preference, raw)

    if preference.kind == "zahl":
        # 20.2.5: "8.000" ist achttausend. Vorher wurde daraus 8 -- ein Kontextfenster, in das
        # kein Satz passt.
        if re.fullmatch(r"\d{1,3}(?:[.,' \u00a0\u202f]\d{3})+", raw):
            raw = re.sub(r"\D", "", raw)
        elif re.fullmatch(r"\d{1,6}\s*(?:k|tsd\.?|tausend)", raw, re.IGNORECASE):
            raw = re.sub(r"\D", "", raw) + "000"
        try:
            parsed = Decimal(raw)
            if not parsed.is_finite() or parsed != parsed.to_integral_value():
                raise ValueError
            if not preference.low <= parsed <= preference.high:
                raise ValueError
            number = int(parsed)
        except (ValueError, OverflowError, InvalidOperation):
            raise BadValue(
                f"{preference.label}: eine Zahl zwischen {preference.low} und "
                f"{preference.high}."
            ) from None
        if not preference.low <= number <= preference.high:
            raise BadValue(
                f"{preference.label}: nur zwischen {preference.low} und {preference.high} "
                f"({number} liegt daneben)."
            )
        return str(number)

    if preference.kind == "auswahl":
        low = raw.lower()
        if low not in preference.choices:
            raise BadValue(
                f"{preference.label}: möglich ist {', '.join(preference.choices)}."
            )
        return low

    if preference.kind == "modell":
        from aquaticy.config import model_problem
        from aquaticy.web import fix_model_id

        model = fix_model_id(raw)
        problem = model_problem(model)
        if problem:
            raise BadValue(problem.replace("\n", " "))
        return model

    if not raw:
        raise BadValue(f"{preference.label}: dafür braucht es einen Wert.")
    return raw


def store(preference: Preference, value: str, profile_env: Path | None = None) -> Path:
    """Schreibt den Wert in die `.env` und laedt sie neu.

    Args:
        profile_env: Die `.env` eines Kontos. Dann wird NUR dorthin geschrieben
            -- nie in die `.env` des Servers und nie in dessen Umgebung. Sonst
            aenderte ein Satz im Chat eines Kontos die Grundeinstellungen aller
            anderen Konten (bis 9.5.10 war genau das der Fall).

    Returns:
        Die Datei, in die geschrieben wurde.
    """
    from aquaticy.config import (
        DEFAULT_ENV_PATH,
        find_env_file,
        load_env,
        reset_settings_cache,
        write_env_file,
    )

    if profile_env is not None:
        from aquaticy.memory import secure_file

        written = write_env_file({preference.key: value}, profile_env)
        secure_file(written)
        return written
    target = find_env_file() or DEFAULT_ENV_PATH
    written = write_env_file({preference.key: value}, target)

    load_env(written, override=True)
    reset_settings_cache()
    return written


def catalogue_names() -> list[str]:
    """Die Namen, die das Modell benutzen darf."""
    return [preference.name for preference in CATALOGUE]

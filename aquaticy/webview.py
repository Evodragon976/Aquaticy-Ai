"""Was die Oberflaeche anzeigt -- fertig gerechnet und formuliert auf dem Server.

Seit 9.5.14 zeichnet der Browser nur noch. Bis dahin stand in webui.html eine
ganze Reihe von Entscheidungen und Rechnungen, die dort nicht hingehoeren:

* welches Modell gerade *wirklich* antwortet (Code und "Extra High" nehmen das
  staerkste) und was in der Statuszeile steht,
* die Liste der Anbieter mit Schluesselnamen und Beispielmodell -- eine
  zweite Kopie dessen, was der Server ohnehin weiss,
* welcher Suchdienst welchen Schluessel braucht,
* wie ein Chat nach Datum einsortiert wird ("Heute", "Gestern" ...),
* Zeitangaben, Dateigroessen und die Beschreibung eines Auftrags,
* die Beschriftung von Rollen und Pruefurteilen,
* Vorschlaege und Begruessungssaetze.

All das steht jetzt hier; der Browser bekommt die fertigen Texte. Im Browser
bleibt nur, was dort laufen muss: zeichnen, auf Klicks reagieren, den
Antwortstrom live darstellen (Markdown), und die Tageszeit des Nutzers fuer
"Guten Morgen" -- die kennt nur sein Geraet.
"""

from __future__ import annotations

import math
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from aquaticy import zeit as deutsche_zeit

WOCHENTAGE = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
WOCHENTAGE_KURZ = ("Mo.", "Di.", "Mi.", "Do.", "Fr.", "Sa.", "So.")
MONATE_KURZ = ("Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sept.",
               "Okt.", "Nov.", "Dez.")


PROVIDERS: tuple[tuple[str, str, str, str, str], ...] = (
    ("nvidia_nim", "NVIDIA NIM", "NVIDIA_NIM_API_KEY",
     "nvidia_nim/nvidia/llama-3.3-nemotron-super-49b-v1.5", "nvapi-…"),
    ("mistral", "Mistral", "MISTRAL_API_KEY", "mistral/mistral-large-latest", ""),
    ("ollama_chat", "Ollama (lokal)", "", "ollama_chat/gemma4:12b", ""),
)


ROLE_LABELS = {"zahlen": "Zahlen", "gegenstimmen": "Gegenstimmen", "frisch": "Aktuelles",
               "tiefe": "Spurensuche"}

VERDICT_LABELS = {"BESTAETIGT": "bestätigt", "ABWEICHUNG": "Abweichung gefunden",
                  "UNKLAR": "nichts Belastbares gefunden"}

ROLE_LABELS_EN = {"zahlen": "numbers", "gegenstimmen": "counter-voices", "frisch": "latest",
                  "tiefe": "deep dive"}
VERDICT_LABELS_EN = {"BESTAETIGT": "confirmed", "ABWEICHUNG": "found a difference",
                     "UNKLAR": "nothing solid found"}


from aquaticy.starttexte import GREETINGS, SUGGESTIONS  # noqa: E402


def start_texts() -> dict[str, Any]:
    """Vorschlaege, Begruessungen und Beschriftungen -- einmal mit der Seite."""
    return {
        "suggestions": {mode: list(texte) for mode, texte in SUGGESTIONS.items()},
        "greetings": {mode: list(texte) for mode, texte in GREETINGS.items()},
        "roles": dict(ROLE_LABELS),
        "verdicts": dict(VERDICT_LABELS),
        "roles_en": dict(ROLE_LABELS_EN),
        "verdicts_en": dict(VERDICT_LABELS_EN),
    }


def size_text(nbytes: Any) -> str:
    """1234567 -> "1,2 MB"."""
    try:
        n = max(0, int(nbytes or 0))
    except (TypeError, ValueError, OverflowError):
        n = 0
    if n >= 1_000_000:
        return f"{n / 1e6:.1f}".replace(".", ",") + " MB"
    if n >= 1_000:
        return f"{round(n / 1e3)} kB"
    return f"{n} B"


def date_text(roh: Any) -> str:
    """Ein Datum aus dem Speicher ("2026-09-24 13:44:18", UTC) -> "24. Sept. 2026"."""
    text = str(roh or "").strip()
    if not text:
        return ""
    try:
        zeit = datetime.fromisoformat(text.replace(" ", "T"))
    except ValueError:
        return text
    if zeit.tzinfo is None:
        zeit = zeit.replace(tzinfo=UTC)
    # 20.2.4: deutsche Zeit, nicht die Uhr des Servers. In der Cloud (UTC) stand sonst bei allem,
    # was kurz nach Mitternacht gespeichert wurde, der Vortag.
    try:
        zeit = zeit.astimezone(deutsche_zeit.BERLIN)
    except OverflowError:
        return text
    return f"{zeit.day:02d}. {MONATE_KURZ[zeit.month - 1]} {zeit.year}"


def moment_text(stempel: Any) -> str:
    """Ein Zeitpunkt (Sekunden) -> "Do. 24. Sept., 14:05"."""
    try:
        wert = float(stempel or 0)
    except (TypeError, ValueError):
        return ""
    if wert <= 0 or not math.isfinite(wert):
        return ""
    try:
        zeit = deutsche_zeit.aus_stempel(wert)
    except (OSError, OverflowError, ValueError):
        return ""
    return (f"{WOCHENTAGE_KURZ[zeit.weekday()]} {zeit.day:02d}. "
            f"{MONATE_KURZ[zeit.month - 1]}, {zeit:%H:%M}")


def iso_moment_text(roh: Any) -> str:
    """Ein ISO-Zeitpunkt ("2026-09-24T13:44:18+00:00") -> "Do. 24. Sept., 15:44"."""
    try:
        zeit = datetime.fromisoformat(str(roh or "").strip())
    except ValueError:
        return ""
    if zeit.tzinfo is None:
        zeit = zeit.replace(tzinfo=UTC)
    return moment_text(zeit.timestamp())


def chat_group(touched: Any, now: float | None = None) -> str:
    """In welche Gruppe ein Chat in der Seitenleiste gehoert."""
    now = time.time() if now is None else now
    try:
        wann = float(touched or 0)
    except (TypeError, ValueError):
        wann = 0.0
    mitternacht = deutsche_zeit.aus_stempel(now).replace(hour=0, minute=0, second=0,
                                                      microsecond=0).timestamp()
    tag = 86400
    if wann >= mitternacht:
        return "Heute"
    gestern = (deutsche_zeit.aus_stempel(mitternacht) - timedelta(days=1)).timestamp()
    if wann >= gestern:
        return "Gestern"
    if wann >= now - 7 * tag:
        return "Letzte 7 Tage"
    if wann >= now - 30 * tag:
        return "Letzte 30 Tage"
    return "Älter"


def with_groups(chats: list[dict[str, Any]], now: float | None = None) -> list[dict[str, Any]]:
    """Haengt jedem Chat seine Gruppe an."""
    return [{**chat, "group": chat_group(chat.get("touched"), now)} for chat in chats]


def _hhmm(stunde: Any, minute: Any) -> str:
    return f"{int(stunde or 0):02d}:{int(minute or 0):02d}"


def job_view(job: dict[str, Any]) -> dict[str, Any]:
    """Ein Auftrag mit fertigen Texten: was, wie oft, wann zuletzt und als naechstes."""
    art = {"visual": "Bildbeobachtung", "price": "Preisbeobachtung",
           "image": "Bildsuche"}.get(str(job.get("kind") or ""), "Recherche")
    minuten = {"minutes5": 5, "minutes15": 15, "minutes30": 30}.get(str(job.get("rhythm")))
    rhythmus = str(job.get("rhythm") or "")

    if rhythmus == "always":
        takt = "die ganze Zeit"
    elif rhythmus == "minutes1":
        takt = "jede Minute"
    elif minuten:
        takt = f"alle {minuten} Minuten"
    elif rhythmus == "hourly":
        takt = f"stündlich zur Minute {int(job.get('minute') or 0):02d}"
    elif rhythmus == "weekly":
        tag = int(job.get("weekday") or 0)
        takt = (f"wöchentlich, {WOCHENTAGE[tag] if 0 <= tag < 7 else 'Montag'} um "
                f"{_hhmm(job.get('hour'), job.get('minute'))}")
    else:
        takt = f"täglich um {_hhmm(job.get('hour'), job.get('minute'))}"
    teile = [takt]
    teile.append(f"nächstes Mal {moment_text(job.get('next_run'))}" if job.get("enabled")
                 else "angehalten")
    if job.get("last_run"):
        teile.append(f"zuletzt {moment_text(job.get('last_run'))} — {job.get('last_state')}")
    return {**job, "title": f"{art}: {job.get('question', '')}", "when_text": " · ".join(teile),
            "toggle_label": "Anhalten" if job.get("enabled") else "Weiter"}


def provider_view() -> list[dict[str, str]]:
    """Die Anbieter mit dem Satz, der unter der Auswahl steht."""
    liste = []
    for kennung, name, schluessel, beispiel, form in PROVIDERS:
        if schluessel:
            hinweis = (f"{name} braucht einen Schlüssel"
                       + (f" (beginnt mit {form})" if form else "")
                       + f". Den verknüpfst du unter Add-ons → {name} — sonst gilt der "
                       "gestellte, falls der Betreiber einen hat.")
        else:
            hinweis = f"{name} läuft auf deinem Rechner. Kein Schlüssel nötig."
        liste.append({
            "id": kennung, "label": name, "key": schluessel, "example": beispiel,
            "key_label": f"({schluessel})" if schluessel else "(nicht nötig)",
            "placeholder": (f"{form}  (leer lassen = unverändert)" if form
                            else "leer lassen = unverändert"),
            "note": hinweis,
        })
    return liste


def header_view(
    settings: Any,
    stand: dict[str, Any],
    *,
    strong_model: str = "",
    strong_code_model: str = "",
    ha_connected: bool = False,
    problems: list[str] | None = None,
) -> dict[str, Any]:
    """Was oben steht: das Modell, das wirklich antwortet, und die Statuszeile.

    Im Code-Modus und mit "Extra High" antwortet das staerkste erreichbare Modell, sonst
    das eingestellte. *stand* ist der Zustand der Oberflaeche, wie ihn der
    Server fuehrt (aquaticy/uistate.py).
    """
    from aquaticy.uistate import wirksam

    modus = str(stand.get("mode") or "normal")
    extra = stand.get("effort") == "xhigh"
    stand = wirksam(stand, bilder=False)  # Die Webcams nennt die Zeile nur, wer sie selbst anhat.
    eingestellt = str(getattr(settings, "model", "") or "")
    if modus == "code":
        modell = strong_code_model or strong_model or eingestellt
    elif extra:
        modell = strong_model or eingestellt
    else:
        modell = eingestellt
    auto = bool(getattr(settings, "auto_model", False)) and modus == "normal" and not extra
    name = modell.split("/")[-1] if modell else ""
    teile = [str(getattr(settings, "location", "") or "") or "kein Ortsfilter"]
    if modus == "code" and stand.get("sandbox"):
        teile.append("virtual machine")
    elif modus != "code" and stand.get("online") is False:
        teile.append("ohne Web")
    if modus != "code" and stand.get("visual_sources"):
        teile.append("Webcams & Satelliten")
    if stand.get("structured"):
        teile.append("strukturiert")
    if stand.get("recheck"):
        teile.append("4 Prüfer" if extra else "gegenprüfen")
    if str(stand.get("effort") or "medium") != "medium":
        teile.append(f"Denktiefe {'Extra High' if extra else stand.get('effort')}")
    if ha_connected:
        teile.append("Zuhause verbunden")
    if getattr(settings, "memory_enabled", False):
        teile.append("Speicher an")
    return {
        "model": modell,
        "model_label": (("Auto · " if auto else "") + name) if name else "Modell wählen",
        "status": " · ".join(teile),
        "status_title": "; ".join(problems or []),
    }


def export_filename(title: str, suffix: str = "md") -> str:
    """Ein Dateiname aus einem Titel -- nur Zeichen, die jedes Dateisystem mag."""
    import re
    import unicodedata

    roh = unicodedata.normalize("NFC", str(title or "aquaticy"))
    rein = re.sub(r"[^\w]+", "-", roh, flags=re.UNICODE).strip("-_")[:60].strip("-_")
    return f"{rein or 'aquaticy'}.{suffix}"


def picker_view(mode: str, models: list[dict[str, Any]],
                strong: list[dict[str, Any]], limited: bool = True) -> dict[str, Any]:
    """Die Modellauswahl je Modus: Ueberschrift, Liste und welches Feld sie setzt.

    Im Code-Modus und mit "Extra High" (*mode* "pro") antwortet das staerkste erreichbare Modell --
    dort stehen Empfehlungen und alle verfuegbaren lokalen Modelle zur Wahl.
    Die Wahl setzt das starke Modell (AQUATICY_CODE_MODEL), nicht das allgemeine. Sonst haette
    sie beim naechsten Wechsel in den Standardmodus alles umgestellt.
    """
    nur_starke = mode in ("code", "pro")
    liste = list(strong if nur_starke else models)
    if nur_starke:
        ids = {model.get("id") for model in liste}
        liste.extend(model for model in models
                     if str(model.get("id", "")).startswith(("ollama_chat/", "ollama/"))
                     and model.get("id") not in ids)
    eigene = [m for m in liste if m.get("source") == "own"]
    gruppen: list[dict[str, Any]] = [
        {"title": "Mit deinem Schlüssel",

         "note": "zählt nicht in dein Limit" if limited else "auf deine Rechnung beim Anbieter",
         "models": eigene},
        {"title": "Gestellt", "note": "", "models": [m for m in liste if m.get("source") != "own"]},
    ] if eigene else []
    return {
        "heading": ("Stärkstes Code-Modell wählen" if mode == "code"
                    else "Stärkstes Modell wählen" if nur_starke else "Modell wählen"),
        "models": liste,
        "groups": [g for g in gruppen if g["models"]],
        "field": "AQUATICY_CODE_MODEL" if nur_starke else "AQUATICY_MODEL",
        "empty": ("Kein Modell gefunden. Trag unter Chat → Modelle und Verbindungen einen eigenen "
                  "Schlüssel ein oder installiere ein Modell mit aquaticy install-model."),
    }

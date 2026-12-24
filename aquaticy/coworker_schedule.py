"""Zeitplaene und Beobachtungen der Coworker (12.2.1 Luna).

Manche Fragen stellt man nicht einmal, sondern immer wieder -- "was ist in
meiner Branche passiert?", "gibt es Neues zu diesem Gesetz?". Ein Auftrag ist
genau das: eine gespeicherte Frage mit einem Rhythmus. Aquaticy stellt sie sich
selbst, recherchiert und legt die Antwort als Chat ab. Beim naechsten Oeffnen
steht sie in der Seitenleiste, als haette man sie selbst gestellt.

Zwei Entscheidungen, die den Rest erklaeren:

* **Ein eigener Agent je Lauf.** Ein Auftrag darf das laufende Gespraech nicht
  anfassen -- weder seinen Verlauf noch seine Einstellungen. Er baut sich also
  seinen eigenen Agenten, laesst ihn arbeiten und wirft ihn weg.
* **Verpasste Laeufe werden nicht nachgeholt.** Wer den Rechner eine Woche aus
  hat, will beim Einschalten nicht sieben Recherchen auf einmal. Der naechste
  Termin wird von jetzt an neu berechnet.
"""

from __future__ import annotations

import contextlib
import logging
import operator
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from aquaticy import zeit

LOG = logging.getLogger("aquaticy.coworker.schedule")


RHYTHMS = (
    "always", "minutes1", "minutes5", "minutes15", "minutes30",
    "hourly", "daily", "weekly",
)


RHYTHM_NAMES = {
    "always": "die ganze Zeit",
    "minutes1": "jede Minute",
    "minutes5": "alle 5 Minuten",
    "minutes15": "alle 15 Minuten",
    "minutes30": "alle 30 Minuten",
    "hourly": "stündlich",
    "daily": "täglich",
    "weekly": "wöchentlich",
}


TICK_SECONDS = 20


MAX_JOBS = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    question   TEXT    NOT NULL,
    rhythm     TEXT    NOT NULL DEFAULT 'daily',
    hour       INTEGER NOT NULL DEFAULT 8,
    minute     INTEGER NOT NULL DEFAULT 0,
    weekday    INTEGER NOT NULL DEFAULT 0,
    enabled    INTEGER NOT NULL DEFAULT 1,
    structured INTEGER NOT NULL DEFAULT 1,
    created_at REAL    NOT NULL DEFAULT 0,
    next_run   REAL    NOT NULL DEFAULT 0,
    last_run   REAL    NOT NULL DEFAULT 0,
    last_state TEXT    NOT NULL DEFAULT '',
    last_chat  TEXT    NOT NULL DEFAULT ''
);
"""


KINDS = ("research", "visual", "price", "image")


MONITORING = ("visual", "price", "image")


SHORT_RHYTHMS = frozenset({"always", "minutes1", "minutes5", "minutes15", "minutes30"})


def rhythm_for(kind: str, rhythm: str) -> str:
    """Der Takt, der fuer diese Auftragsart gilt (siehe SHORT_RHYTHMS)."""
    takt = clean_rhythm(rhythm)
    if str(kind or "research") not in MONITORING and takt in SHORT_RHYTHMS:
        return "hourly"
    return takt


def claim_run(db_path: Any, job_id: int) -> bool:
    from aquaticy.coworker import claim

    return claim(db_path, job_id)


def release_run(db_path: Any, job_id: int) -> None:
    from aquaticy.coworker import release

    release(db_path, job_id)


GUARD_STATE = "abgelehnt nach Rechtsrahmen"


TOKEN_LIMIT_STATE = "Kontingent erreicht"


def _number(value: str) -> float | None:
    """Eine Zahl aus einem Preis oder einer Preisgrenze.

    Der schwierige Fall ist ein einzelnes Trennzeichen: ``1.500`` heisst in
    Deutschland eintausendfuenfhundert, in England eins Komma fuenf. Hier
    entscheidet die Gruppengroesse -- genau drei Ziffern dahinter sind eine
    Tausendergruppe, alles andere sind Nachkommastellen. Preise haben nie
    drei Nachkommastellen, also ist das eindeutig genug. Eine fuehrende
    Null (``0.500``) bleibt ein Komma: Tausendergruppen fangen nicht mit
    einer allein stehenden Null an.
    """
    raw = re.sub(r"[^0-9,.]", "", str(value or ""))
    if not raw:
        return None
    if "," in raw and "." in raw:
        decimal = "," if raw.rfind(",") > raw.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        raw = raw.replace(thousands, "").replace(decimal, ".")
    elif "," in raw or "." in raw:
        trenner = "," if "," in raw else "."
        teile = raw.split(trenner)
        if len(teile[-1]) == 3 and teile[0] not in ("", "0"):
            raw = raw.replace(trenner, "")
        else:
            raw = "".join(teile[:-1]) + "." + teile[-1]
    try:
        return float(raw)
    except ValueError:
        return None


_ZAHL = (r"(?P<zahl>[0-9]{1,3}(?:[ \u00a0\u202f'’][0-9]{3})+(?![0-9])(?:[.,][0-9]{1,2})?"
         r"|[0-9][0-9.,]*)(?:\s*(?P<mal>k|tsd\.?|tausend|mio\.?|million(?:en)?)(?![a-zäöüß]))?")
_WAEHRUNGEN = {
    "EUR": r"€|eur|euros?", "USD": r"us-?\$|\$|usd|us-dollar|dollars?",
    "GBP": r"£|gbp|pfund|pounds?",
    "CHF": r"chf|sfr\.?|franken|francs?", "PLN": r"zł|pln|złoty|zloty", "CZK": r"kč|czk|kronen",
    "DKK": r"dkk", "SEK": r"sek", "NOK": r"nok", "JPY": r"¥|jpy|yen",
}
_WAEHRUNG = "|".join(_WAEHRUNGEN.values())
#: Zahlen mit diesen Einheiten sind kein Preis ("unter 2 kg", "bis 20 Uhr").
_EINHEIT = (r"zoll|ms|hz|khz|mhz|ghz|gb|tb|mb|kg|g|cm|mm|m|km|l|ml|w|kw|kwh|v|mah|jahre?n?|"
            r"monate?n?|wochen?|tage?n?|stunden?|minuten?|sekunden?|personen|stück|mal|sternen?|"
            r"uhr|h|prozent|%|\"|''")
#: 20.2.5: Womit eine Preisgrenze anfaengt. Vorher galten nur "unter", "weniger als",
#: "höchstens", "maximal" und "bis" -- bei "günstiger als 500 €", "max. 500 €" oder "below
#: €500" meldete sich der Preisalarm nie.
_VERGLEICH = {
    "<": r"unter(?:halb)?(?:\s+von)?|(?:weniger|günstiger|guenstiger|billiger|kleiner|niedriger)\s+"
         r"als|(?:less|cheaper|lower)\s+than|under|below|<(?!=)",
    "<=": r"höchstens|hoechstens|maximal|maximum|max\.?|nicht\s+(?:mehr|teurer|höher)\s+als|"
          r"nicht\s+über|bis(?:\s+zu)?|at\s+most|(?:no|not)\s+more\s+than|up\s+to|<=|≤",
    ">": r"über|ueber|oberhalb(?:\s+von)?|(?:mehr|teurer|höher|hoeher)\s+als|"
         r"(?:more|higher)\s+than|over|above|>(?!=)",
    ">=": r"mindestens|wenigstens|ab|at\s+least|nicht\s+(?:unter|weniger\s+als)|>=|≥",
}
_WORTE = "|".join(f"(?P<v{n}>{muster})" for n, muster in enumerate(
    (_VERGLEICH["<="], _VERGLEICH[">="], _VERGLEICH["<"], _VERGLEICH[">"])))
_GRENZE = re.compile(
    rf"(?<![\wäöüß])(?:{_WORTE})\s*(?:zu\s*)?(?P<vorn>{_WAEHRUNG})?\s*{_ZAHL}"
    rf"(?:\s*(?:(?P<hinten>{_WAEHRUNG})|(?P<einheit>{_EINHEIT}))(?![a-zäöüß]))?")
_NACHGESTELLT = re.compile(
    rf"(?P<vorn>{_WAEHRUNG})?\s*{_ZAHL}\s*(?P<hinten>{_WAEHRUNG})?\s+(?:oder|or)\s+"
    r"(?P<richtung>weniger|günstiger|billiger|less|lower|mehr|teurer|more|higher)(?![a-zäöüß])")


def _waehrung(treffer: re.Match[str]) -> str:
    genannt = treffer["vorn"] or treffer["hinten"] or ""
    return next((code for code, muster in _WAEHRUNGEN.items()
                 if genannt and re.fullmatch(muster, genannt)), "")


def _grenzwert(treffer: re.Match[str]) -> float | None:
    zahl = _number(treffer["zahl"])
    mal = treffer["mal"] or ""
    return None if zahl is None else zahl * (
        1_000_000 if mal.startswith("mi") else 1000 if mal else 1)


def price_condition_met(question: str, products: list[Any]) -> bool | None:
    """Ist die Preisbedingung erfuellt? None, wenn es keine Grenze oder keinen Preis gibt.

    20.2.5: auch fuer steigende Preise ("über 400 €"), "450 € oder weniger" und andere
    Waehrungen. "Unter 500 CHF" verglich vorher mit Euro-Preisen.
    """
    text = question.lower()
    grenzen: list[tuple[int, str, float, str]] = []
    for treffer in _GRENZE.finditer(text):
        wert = _grenzwert(treffer)
        if treffer["einheit"] or wert is None:
            continue
        art = next(a for n, a in enumerate(("<=", ">=", "<", ">")) if treffer[f"v{n}"])
        if re.search(r"\bnicht\s+$", text[:treffer.start()]):
            art = {"<": ">=", "<=": ">", ">": "<=", ">=": "<"}[art]
        grenzen.append((treffer.start(), art, wert, _waehrung(treffer)))
    for treffer in _NACHGESTELLT.finditer(text):
        wert = _grenzwert(treffer)
        if wert is not None:
            weniger = treffer["richtung"] in ("weniger", "günstiger", "billiger", "less", "lower")
            grenzen.append((treffer.start(), "<=" if weniger else ">=", wert, _waehrung(treffer)))
    grenzen = [g for g in grenzen if g[3]] or grenzen
    if not grenzen:
        return None
    _, art, grenze, waehrung = max(grenzen)
    preise = [_number(str(getattr(product, "price", "") or "")) for product in products
              if not waehrung
              or str(getattr(product, "currency", "") or "EUR").upper() == waehrung]
    bekannt = [preis for preis in preise if preis is not None]
    if not bekannt:
        return None
    pruefen: dict[str, Any] = {"<": operator.lt, "<=": operator.le, ">": operator.gt,
                               ">=": operator.ge}
    return any(pruefen[art](preis, grenze) for preis in bekannt)


@dataclass(slots=True)
class Job:
    """Ein Auftrag, so wie er in der Datenbank steht."""

    id: int
    question: str
    rhythm: str
    hour: int
    minute: int
    weekday: int
    enabled: bool
    structured: bool
    created_at: float
    next_run: float
    last_run: float
    last_state: str
    last_chat: str
    kind: str = "research"
    source_url: str = ""
    image_id: str = ""
    image_note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "rhythm": self.rhythm,
            "rhythm_name": RHYTHM_NAMES.get(self.rhythm, self.rhythm),
            "hour": self.hour,
            "minute": self.minute,
            "weekday": self.weekday,
            "enabled": self.enabled,
            "structured": self.structured,
            "created_at": self.created_at,
            "next_run": self.next_run,
            "last_run": self.last_run,
            "last_state": self.last_state,
            "last_chat": self.last_chat,
            "kind": self.kind,
            "source_url": self.source_url,
            "image_id": self.image_id,
            "image_note": self.image_note,
        }


def clean_rhythm(value: str) -> str:
    wanted = (value or "").strip().lower()
    return wanted if wanted in RHYTHMS else "daily"


def next_time(rhythm: str, hour: int, minute: int, weekday: int, now: float = 0.0) -> float:
    """Wann der Auftrag das naechste Mal faellig ist.

    Gerechnet wird in deutscher Zeit (15.5.5, vorher die Uhr des Servers, im Container
    meist UTC): wer "jeden Morgen um acht" sagt, meint acht Uhr in Deutschland, im Sommer
    wie im Winter.
    """
    from aquaticy.zeit import BERLIN

    stempel = now or time.time()
    jetzt = datetime.fromtimestamp(stempel, BERLIN)
    rhythm = clean_rhythm(rhythm)
    hour = max(0, min(23, int(hour)))
    minute = max(0, min(59, int(minute)))

    if rhythm == "always":
        return stempel

    intervals = {"minutes1": 1, "minutes5": 5, "minutes15": 15, "minutes30": 30}
    if rhythm in intervals:
        return (stempel // 60 + intervals[rhythm]) * 60

    if rhythm == "hourly":
        ziel = jetzt.replace(minute=minute, second=0, microsecond=0)
        for offset in (0, 1, 2):
            candidate = ziel + timedelta(hours=offset)
            future = [candidate.replace(fold=fold).timestamp() for fold in (0, 1)
                      if candidate.replace(fold=fold).timestamp() > stempel]
            if future:
                return min(future)
        raise ValueError("Der nächste stündliche Termin ließ sich nicht bestimmen.")

    ziel = jetzt.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if rhythm == "daily":
        if ziel <= jetzt:
            ziel += timedelta(days=1)
        return ziel.timestamp()

    wunsch = max(0, min(6, int(weekday)))
    vorlauf = (wunsch - ziel.weekday()) % 7
    ziel = (ziel + timedelta(days=vorlauf)).replace(fold=jetzt.fold)
    if ziel.timestamp() <= stempel:
        ziel += timedelta(days=7)
    return ziel.timestamp()


class JobStore:
    """Zeitplan-Ansicht auf den gemeinsamen Coworker-Speicher.

    Job bezeichnet hier einen einzelnen geplanten Arbeitsschritt. Es gibt
    weder eine zweite Tabelle noch einen eigenen Auftragsdienst.
    """

    def __init__(self, db_path: Path | str) -> None:
        from aquaticy.coworker import CoworkerStore

        self._store = CoworkerStore(db_path)
        self.db_path = self._store.db_path
        self._lock = self._store._lock

    def _connect(self) -> Any:
        return self._store._connect()

    @staticmethod
    def _row(cw: Any) -> Job:
        data = cw.schedule
        return Job(id=cw.id, question=cw.goal, rhythm=data["rhythm"],
                   hour=data["hour"], minute=data["minute"], weekday=data["weekday"],
                   enabled=cw.enabled, structured=data["structured"], created_at=cw.created_at,
                   next_run=cw.next_wake, last_run=cw.last_run, last_state=cw.last_state,
                   last_chat=cw.chat, kind=data["kind"], source_url=data["source_url"],
                   image_id=data["image_id"], image_note=data.get("image_note", ""))

    def all_jobs(self) -> list[Job]:
        return sorted((self._row(cw) for cw in self._store.all() if cw.schedule),
                      key=lambda job: job.next_run)

    def get(self, job_id: int) -> Job | None:
        cw = self._store.get(job_id)
        return self._row(cw) if cw is not None and cw.schedule else None

    def add(self, question: str, *, rhythm: str = "daily", hour: int = 8,
            minute: int = 0, weekday: int = 0, structured: bool = True,
            kind: str = "research", source_url: str = "", image_id: str = "") -> Job:
        schedule = clean_schedule(dict(rhythm=rhythm, hour=hour, minute=minute,
                                       weekday=weekday, structured=structured, kind=kind,
                                       source_url=source_url, image_id=image_id))
        cw = self._store.add(str(question)[:40], question, plan="normal", schedule=schedule)
        return self._row(cw)

    def set_enabled(self, job_id: int, enabled: bool) -> bool:
        return self._store.set_enabled(job_id, enabled) if self.get(job_id) else False

    def set_image_note(self, job_id: int, note: str) -> None:
        self._store.set_image_note(job_id, note)

    def delete(self, job_id: int) -> bool:
        return self._store.delete(job_id) if self.get(job_id) else False

    def due(self, now: float = 0.0) -> list[Job]:
        return [self._row(cw) for cw in self._store.due(now) if cw.schedule]

    def note_run(self, job_id: int, state: str, chat: str = "") -> None:
        cw = self._store.get(job_id)
        if cw is None or not cw.schedule:
            return
        data = cw.schedule
        self._store.note_run(job_id, state=state, notes=None,
                             next_wake=next_time(data["rhythm"], data["hour"],
                                                 data["minute"], data["weekday"]),
                             reason="Zeitplan", chat=chat)


def clean_schedule(raw: Any) -> dict[str, Any]:
    """Ein vollstaendiger, validierter Zeitplan; leeres Dict heisst selbststaendig."""
    if not isinstance(raw, dict):
        raise ValueError("Der Zeitplan muss ein Objekt sein.")
    if not raw:
        return {}
    for key in ("hour", "minute", "weekday"):
        value = raw.get(key)
        if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
            raise ValueError("Uhrzeit und Wochentag brauchen ganze Zahlen.")
    kind = str(raw.get("kind") or "research").strip().lower()
    if kind not in KINDS:
        raise ValueError("Diese Art Beobachtung gibt es nicht.")
    source = str(raw.get("source_url") or "").strip()[:2000]
    image = str(raw.get("image_id") or "").strip()[:80]
    if kind == "image" and not image:
        raise ValueError("Für die Bildsuche fehlt das hochgeladene Bild.")
    if kind in ("visual", "price") and not source:
        raise ValueError("Eine Beobachtung braucht die öffentliche Quelladresse.")
    if source:
        try:
            parsed = urlsplit(source)
            if (parsed.scheme not in ("http", "https") or not parsed.hostname
                    or parsed.username or parsed.password or any(ord(c) < 33 for c in source)):
                raise ValueError
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("Die Quelladresse muss eine vollständige http(s)-Adresse sein.") \
                from exc
    try:
        stunde, minute = int(raw.get("hour", 8)), int(raw.get("minute", 0))
        wochentag = int(raw.get("weekday", 0))
    except (TypeError, ValueError, OverflowError) as exc:
        # 19.0.1: "8.5" oder null gab vorher einen englischen Python-Fehler zurueck.
        raise ValueError("Uhrzeit und Wochentag brauchen ganze Zahlen.") from exc
    return {"kind": kind, "rhythm": rhythm_for(kind, str(raw.get("rhythm") or "daily")),
            "hour": max(0, min(23, stunde)),
            "minute": max(0, min(59, minute)),
            "weekday": max(0, min(6, wochentag)),
            "structured": raw.get("structured", True) is True, "source_url": source,
            "image_id": image, "image_note": str(raw.get("image_note") or "")[:6000]}


OFFER_URL_RE = re.compile(r"https?://[^\s<>\]\"'`|]{6,}")


def _genannte_adressen(text: str) -> list[str]:
    """Die Adressen in einer Antwort -- ohne das, was zum Satz oder zur Auszeichnung gehoert.

    20.2.5: "**https://shop.de/x**" und "https://shop.de/x!" sind dieselbe Seite wie
    https://shop.de/x. Vorher hiess es dann "kein Angebot gefunden".
    """
    adressen = []
    for treffer in OFFER_URL_RE.finditer(text or ""):
        url = treffer.group(0)
        while url and (url[-1] in ".,;:!?*…~" or (
                url[-1] == ")" and url.count(")") > url.count("("))):
            url = url[:-1]
        adressen.append(url)
    return adressen


TRACKING_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "utm_id", "gclid", "gbraid", "wbraid", "fbclid", "msclkid", "igshid",
    "mc_cid", "mc_eid", "yclid", "dclid",
})


def _offer_identity(url: str) -> tuple[str, str, int, str, str] | None:
    """Vergleicht gelesene Adressen ohne Fragmente und bekannte Tracking-Parameter.

    Hostnamen, Gross-/Kleinschreibung und abschliessende Schraegstriche des Pfads
    bleiben erhalten: Nur ein tatsaechlich beobachtetes Redirect belegt eine Gleichheit.
    """
    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https") or not parsed.hostname:
            return None
        if parsed.username is not None or parsed.password is not None:
            return None
        port = parsed.port
        host = parsed.hostname.lower()
        felder = [
            (name, wert)
            for name, wert in parse_qsl(parsed.query, keep_blank_values=True)
            if name.lower() not in TRACKING_PARAMS
        ]
        return (
            scheme, host,
            port if port is not None else (443 if scheme == "https" else 80),
            parsed.path or "/", urlencode(sorted(felder, key=lambda pair: pair[0])),
        )
    except ValueError:
        return None


def verified_offer_url(text: str, sources: list[Any]) -> str:
    """Die genannte Angebotsadresse -- aber nur, wenn sie gelesen wurde.

    Geprueft wird die LETZTE Adresse im Text, nicht irgendeine. Das Modell
    wird angewiesen, Produktname, Haendler, Preis und dann die Adresse der
    Seite zu nennen; das Angebot steht also am Ende. Wer stattdessen die
    erste passende nimmt, laesst sich von einer nebenbei zitierten -- und
    tatsaechlich gelesenen -- Nachrichtenseite einen Fund vortaeuschen und
    schickt dem Nutzer einen Artikel statt eines Ladens.
    """
    read = set()
    for source in sources:
        url = source.get("url", "") if isinstance(source, dict) else getattr(source, "url", "")
        identity = _offer_identity(str(url or ""))
        if identity is not None:
            read.add(identity)
    genannt = _genannte_adressen(text)
    if not genannt:
        return ""
    # Ein Unterstrich am Ende kann zur Adresse gehoeren oder zu "_kursiv_": beides versuchen.
    for angebot in (genannt[-1], genannt[-1].rstrip("_")):
        if _offer_identity(angebot) in read:
            return angebot
    return ""


def describe_job_image(agent: Any, job: Job, settings: Any) -> str:
    """Laesst das Vision-Modell beschreiben, was auf dem Auftragsbild liegt.

    Das Bild gehoert dem Konto und liegt in dessen Datenordner. Ohne
    ausdruecklich bildfaehiges Modell wird gar nicht erst gefragt: ein
    Textmodell wuerde die Datei nicht sehen, sondern raten.
    """
    from aquaticy.config import selected_vision_model
    from aquaticy.media import snapshot_path

    if not selected_vision_model(settings):
        return ""
    pfad = snapshot_path(settings.data_dir, job.image_id)
    if pfad is None:
        return ""
    try:
        return str(agent.describe_image(pfad) or "").strip()
    except Exception:
        return ""


def run_job(job: Job, settings: Any, on_abuse: Any = None, *,
            agent_factory: Any = None, context: str = "", active: Any = None,
            chat_id: str = "", on_answer: Any = None) -> tuple[str, str]:
    """Fuehrt einen Auftrag aus. Returns: (Zustand, Chat-Kennung).

    Der Agent ist ein eigener: das laufende Gespraech des Nutzers bleibt
    unberuehrt, und die Antwort landet als eigener Chat im Verlauf.

    Rueckfragen kann ein Auftrag nicht stellen -- es sitzt ja niemand davor.
    Der Agent bekommt deshalb keinen Rueckfrage-Empfaenger und muss mit dem
    auskommen, was in der Frage steht.
    """
    from aquaticy import metering
    from aquaticy.agent import Agent
    from aquaticy.cache import Cache
    from aquaticy.guardrails import UNAVAILABLE

    try:
        metering.check(settings)
    except metering.QuotaExceeded:
        return (TOKEN_LIMIT_STATE, "")

    cache = Cache(settings.db_path, settings.cache_ttl_hours)
    monitoring = job.kind in MONITORING

    def ereignis(name: str, payload: dict[str, Any]) -> None:
        if name == "abuse" and on_abuse is not None:
            try:
                on_abuse(job, payload)
            except Exception:
                LOG.exception("Aufträge: Ai-guard-Meldung zu %s fehlgeschlagen", job.id)

    factory = agent_factory or Agent
    agent = factory(settings, cache=None if monitoring else cache)
    if chat_id:
        agent.session_id = chat_id
    if on_abuse is not None:
        agent.on_event = ereignis
    try:
        frage = job.question
        if job.kind == "image":
            gesehen = job.image_note.strip()
            if not gesehen:
                gesehen = describe_job_image(agent, job, settings)
                if active is not None and not active():
                    return ("angehalten", "")
                if gesehen:
                    with contextlib.suppress(Exception):
                        JobStore(settings.db_path).set_image_note(job.id, gesehen)
            if not gesehen:
                return ("Bild nicht lesbar", "")
            wo = (
                f"\nSuche zuerst auf dieser Seite: {job.source_url}"
                if job.source_url
                else "\nSuche im offenen Web, bevorzugt bei bekannten Händlern und "
                     "Marktplaetzen."
            )
            frage = (
                "Dies ist eine automatische Suche nach einem Gegenstand, den der Nutzer "
                "fotografiert hat. Auf dem Bild ist zu sehen:\n" + gesehen
                + "\n\nFinde heraus, um welches Modell es sich handelt, und suche ein "
                  "aktuelles Angebot dafür." + wo
                + "\nZusaetzliche Bedingung des Nutzers: " + job.question
                + "\nDie erste Zeile muss exakt BEDINGUNG ERFÜLLT oder BEDINGUNG NICHT "
                  "ERFÜLLT lauten. Erfüllt ist sie nur, wenn du eine konkrete Angebots- "
                  "oder Produktseite wirklich geöffnet und gelesen hast. Nenne danach "
                  "Produktname, Händler, Preis und die vollständige Adresse der Seite. "
                  "Die Adresse der Angebotsseite steht als Letztes in deiner Antwort – "
                  "daran wird geprüft, ob du sie wirklich gelesen hast. "
                  "Rate nicht und erfinde keine Adresse."
            )
        if job.kind == "visual":
            frage = (
                "Dies ist eine automatische Beobachtung. Öffne zuerst mit "
                "inspect_public_visual genau diese öffentliche Quelle: " + job.source_url
                + "\nPrüfe nur diese Bedingung: " + job.question
                + "\nDie erste Zeile muss exakt BEDINGUNG ERFÜLLT oder BEDINGUNG NICHT ERFÜLLT "
                  "lauten. Danach beschreibe knapp das sichtbare Bild, die Quelle und das "
                  "Aufnahmedatum. Rate nicht."
            )
        elif job.kind == "price":
            frage = (
                "Dies ist eine automatische Preisbeobachtung. Öffne mit fetch_page genau "
                "diese öffentliche Produkt- oder Marktseite: " + job.source_url
                + "\nPrüfe diese Bedingung: " + job.question
                + "\nDie erste Zeile muss exakt BEDINGUNG ERFÜLLT oder BEDINGUNG NICHT ERFÜLLT "
                  "lauten. Verwende nur einen aktuell sichtbaren Preis, nenne Produkt, Preis, "
                  "Quelle und Prüfzeit. Rate nicht."
            )
        result = agent.ask(
            (context + "\n\n## Zeitplan: aktuelle Prüfung\n" if context else "") + frage,
            stream=False,
            mode="normal",
            structured=False if monitoring else job.structured,
            recheck=False,
            online=True if monitoring else None,
            visual_sources=True if job.kind == "visual" else None,
        )
        if active is not None and not active():
            return ("angehalten", "")
        antwort = str(getattr(result, "answer", "") or "").strip()
        chat = str(getattr(agent, "session_id", ""))
        if str(getattr(result, "error", "") or "") == UNAVAILABLE:
            return (UNAVAILABLE, "")
        if getattr(result, "error", "") or getattr(result, "stopped", False):
            return ("Fehler: Antwort nicht abgeschlossen", "")
        regel = str(getattr(result, "guarded", "") or "")
        if regel:
            return (f"{GUARD_STATE}: {regel}", "")
        if not antwort:
            return ("ohne Antwort", chat)
        if monitoring:
            first = antwort.splitlines()[0].strip(" *#`:\t").upper()
            matched = first.startswith("BEDINGUNG ERFÜLLT")
            # 19.0.1: Nur ein geprueftes oeffentliches Bild zaehlt -- kein Screenshot, keine
            # Quanten-Grafik (die stehen seit 19.0.0 auch in visuals).
            from aquaticy.tools import ist_oeffentliches_bild

            if job.kind == "visual" and not any(
                    ist_oeffentliches_bild(v) for v in getattr(result, "visuals", []) or []):
                return ("kein Bild gefunden", "")
            if job.kind == "price":
                wanted = _offer_identity(job.source_url)
                allowed_sources = {wanted}
                for source in getattr(result, "sources", []) or []:
                    if (isinstance(source, dict) and source.get("requested_url")
                            and _offer_identity(source["requested_url"]) == wanted):
                        allowed_sources.add(_offer_identity(str(source.get("url") or "")))
                allowed_sources.discard(None)
                verified = price_condition_met(
                    job.question, [p for p in getattr(result, "products", []) or []
                                   if _offer_identity(str(getattr(p, "url", "")))
                                   in allowed_sources])
                if verified is None:
                    return ("kein prüfbarer Preis gefunden", "")
                matched = verified

            if job.kind == "image" and not verified_offer_url(
                antwort, list(getattr(result, "sources", []) or [])
            ):
                return ("kein Angebot gefunden", "")
            if not matched:
                return ("noch nicht erfüllt", "")
            meta = result.meta() if hasattr(result, "meta") else {}
            checked = zeit.jetzt().isoformat(timespec="seconds")
            meta["monitor_checked_at"] = checked
            if agent_factory is not None:
                meta["coworker"] = job.id
            cache.add_history(chat, job.question, antwort, meta)
            with contextlib.suppress(Exception):
                cache.mark_unread(chat, reason="beobachtung")
            if on_answer is not None:
                with contextlib.suppress(Exception):
                    on_answer(antwort)
            return ("erfüllt", chat)
        if agent_factory is not None:
            meta = result.meta() if hasattr(result, "meta") else {}
            meta["coworker"] = job.id
            cache.add_history(chat, job.question, antwort, meta)

        with contextlib.suppress(Exception):
            cache.mark_unread(chat, reason="auftrag")
        if on_answer is not None:
            with contextlib.suppress(Exception):
                on_answer(antwort)
        return ("fertig", chat)
    except Exception as exc:  # pragma: no cover
        return (f"Fehler: {type(exc).__name__}", "")
    finally:
        with contextlib.suppress(Exception):
            agent.close()


class Scheduler:
    """Interne Zeitplan-Ansicht desselben Coworker-Taktgebers."""

    def __init__(self, settings_getter: Any, on_run: Any = None, paused: Any = None,
                 on_abuse: Any = None) -> None:
        from aquaticy.coworker import Scheduler as CoworkerScheduler

        self._scheduler = CoworkerScheduler(settings_getter, plan=lambda: "normal",
                                           paused=paused, on_abuse=on_abuse,
                                           on_run=on_run, scheduled_only=True)

    def start(self) -> None:
        self._scheduler.start()

    def stop(self) -> None:
        self._scheduler.stop()

    def tick(self) -> int:
        return self._scheduler.tick()

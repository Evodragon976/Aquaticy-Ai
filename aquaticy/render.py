"""Terminal-Ausgabe: Live-Zwischenschritte, gestreamte Antwort, Produktkarten."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import tempfile
from typing import Any

from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from aquaticy.models import Product

SKIP_LABELS: dict[str, str] = {
    "blocked_by_list": "auf der Blockerliste",
    "blocked_bot_wall": "Bot-Prüfung",
    "consent_required": "Zustimmung erforderlich",
    "paywall": "Bezahlschranke",
    "robots_disallowed": "per robots.txt gesperrt",
    "timeout": "Zeitüberschreitung",
    "http_error": "Serverfehler",
    "empty": "kein Inhalt",
    "unsupported_content_type": "kein HTML",
    "network_error": "Netzwerkfehler",
    "invalid_url": "ungültige URL",
    "not_public": "keine öffentliche Adresse",
    "too_large": "zu groß",
}


def skip_label(reason: str) -> str:
    """Das kurze Wort zu einem Abbruchgrund -- auch fuer die HTTP-Nummern."""
    if reason in SKIP_LABELS:
        return SKIP_LABELS[reason]
    if reason.startswith("blocked_http_"):
        return f"abgewiesen ({reason.rsplit('_', 1)[-1]})"
    return reason


def shorten(text: str, limit: int = 70) -> str:
    """Kuerzt an der Wortgrenze statt mitten im Wort."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    return f"{cut.rstrip(',;.')}…"


def _domain(url: str) -> str:
    from aquaticy.models import domain_of

    return domain_of(url) or url


# 18.1.2: Was im Terminal steht, kommt oft vom Modell oder aus fremden Seiten und Mails.
# Rich filtert selbst nur BEL, BS, VT, FF und CR. Ein ESC (oder CSI 0x9b) haette Fenstertitel,
# Links oder den ganzen Bildschirm verstellen koennen. Zeilenumbruch und Tab bleiben.
_STEUERZEICHEN = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def ohne_steuerzeichen(wert: Any, _tiefe: int = 0) -> Any:
    """Entfernt Steuerzeichen aus jedem Text in ``wert`` (auch in Listen und dicts)."""
    if isinstance(wert, str):
        return _STEUERZEICHEN.sub("", wert)
    if _tiefe < 6 and isinstance(wert, dict):
        return {k: ohne_steuerzeichen(v, _tiefe + 1) for k, v in wert.items()}
    if _tiefe < 6 and isinstance(wert, list):
        return [ohne_steuerzeichen(v, _tiefe + 1) for v in wert]
    return wert


class ChatRenderer:
    """Uebersetzt Agenten-Ereignisse in Terminalausgabe.

    Zwischenschritte erscheinen live (`[Suche] ...`, `[Lese] 4 Seiten...`),
    die Antwort wird als Markdown gestreamt.
    """

    def __init__(self, console: Console, show_images: bool = True) -> None:
        self.console = console
        self.show_images = show_images
        self._live: Live | None = None
        self._answer: list[str] = []
        self._fetch_count = 0
        self._skips: list[str] = []
        self._streaming_answer = False
        self._bild_stand: tuple[str, int] = ("", 0)

    def handle(self, event: str, payload: dict[str, Any]) -> None:
        handler = getattr(self, f"_on_{event}", None)
        if handler is not None:
            handler(ohne_steuerzeichen(payload))

    def _on_model_loading(self, payload: dict[str, Any]) -> None:
        """Der erste Satz an ein oertliches Modell dauert -- das gehoert gesagt.

        Ohne Modellnamen: der sagt niemandem etwas, der ihn nicht selbst
        eingestellt hat, und ist bei jedem Modell ein anderer.
        """
        self._flush_reading()
        self.console.print(
            Text.assemble(
                ("  [Modell] ", "bold cyan"),
                ("wird noch geladen -- der erste Satz dauert deshalb länger ...", "white"),
            )
        )

    def _on_model_ready(self, payload: dict[str, Any]) -> None:
        sekunden = payload.get("seconds")
        self.console.print(
            Text.assemble(
                ("  [Modell] ", "bold cyan"),
                (f"ist bereit{f' ({sekunden}s)' if sekunden else ''}", "white"),
            )
        )

    def _on_guard(self, payload: dict[str, Any]) -> None:
        """Eine Absage nach dem Rechtsrahmen -- mit Regel und Rechtsgrundlage."""
        self._flush_reading()
        wo = "Werkzeug " + str(payload.get("tool") or "") if payload.get("tool") else "Anfrage"
        if payload.get("aiguard"):
            self.console.print(Text.assemble(
                ("  [Ai-guard] ", "bold yellow"),
                (f"{wo} gestoppt -- {payload.get('title', '')}", "white")))
            return
        self.console.print(
            Text.assemble(
                ("  [Rechtsrahmen] ", "bold yellow"),
                (
                    f"{wo} abgelehnt -- {payload.get('title', '')} "
                    f"({payload.get('basis', '')})",
                    "white",
                ),
            )
        )

    def _on_vm_net(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(
                ("  [virtual machine] ", "bold cyan"), ("Internet an, Heimnetz gesperrt", "white")
            )
        )

    def _on_vm_image(self, payload: dict[str, Any]) -> None:
        """20.4.0: Aquaticy baut oder erneuert das Abbild -- das dauert, also steht es da."""
        self._flush_reading()
        text = {
            "fehlt": "wird eingerichtet. Das dauert einmal 5 bis 20 Minuten.",
            "alt": "bekommt neue Programme (git, curl, pip). Das dauert einmal ein paar Minuten.",
            "wartet": "wird noch eingerichtet.",
            "fertig": "ist eingerichtet.",
            "gescheitert": "Neue Programme ließen sich nicht laden. Es geht mit dem alten Stand "
                           "weiter.",
        }.get(str(payload.get("stand")))
        if text:
            self.console.print(Text.assemble(("  [virtual machine] ", "bold cyan"),
                                             (text, "white")))

    def _on_model_auto(self, payload: dict[str, Any]) -> None:
        """Automatische Modellwahl (Dev settings): welches Modell, warum."""
        self._flush_reading()
        modell = str(payload.get("model", "")).split("/")[-1]
        self.console.print(
            Text.assemble(("  [Modell] ", "bold cyan"),
                          (f"automatisch: {modell} — {payload.get('grund', '')}", "white"))
        )

    def _on_desktop(self, payload: dict[str, Any]) -> None:
        """Was Aquaticy im User mode auf dem Desktop der virtual machine tut."""
        self._flush_reading()
        aktion = str(payload.get("action", ""))
        warnung = aktion in ("abgelehnt", "nicht bestaetigt")
        self.console.print(
            Text.assemble(
                ("  [Desktop] ", "bold yellow" if warnung else "bold cyan"),
                (f"{aktion}: {payload.get('detail', '')}", "white"),
            )
        )

    def _on_search(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(("  [Suche] ", "bold cyan"), (payload.get("query", ""), "white"))
        )

    def _on_fetch(self, payload: dict[str, Any]) -> None:
        self._fetch_count += 1
        self._update_reading()

    def _on_screenshot(self, payload: dict[str, Any]) -> None:
        """19.0.1: Ein Screenshot ist kein gelesener Text -- eigene Zeile statt [Lese]."""
        self._flush_reading()
        self.console.print(Text.assemble(("  [Bildschirmfoto] ", "bold cyan"),
                                         (_domain(payload.get("url", "")), "white")))

    def _on_skip(self, payload: dict[str, Any]) -> None:
        reason = skip_label(str(payload.get("reason", "")))
        self._skips.append(f"{_domain(payload.get('url', ''))} übersprungen: {reason}")
        self._update_reading()

    def _on_setting(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(
                ("  [Stelle um] ", "bold magenta"),
                (f"{payload.get('label', '')}: {payload.get('value', '')}", "white"),
            )
        )

    def _on_storage(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(
                ("  [Lager] ", "bold cyan"),
                (f"{payload.get('action', '')} {payload.get('detail', '')}".strip(), "white"),
            )
        )

    def _on_calendar(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        wanted = payload.get("query") or f"{payload.get('days', 7)} Tage"
        self.console.print(
            Text.assemble(("  [Termine] ", "bold cyan"), (str(wanted), "white"))
        )

    def _on_mail(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(("  [Mail] ", "bold cyan"), (str(payload.get("query", "")), "white"))
        )

    def _on_planning(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(("  [Plane] ", "bold magenta"), ("lese die Anfrage ...", "dim"))
        )

    def _on_triage(self, payload: dict[str, Any]) -> None:
        """Nur melden, wenn KEINE Recherche folgt -- sonst spricht [Teile]."""
        if payload.get("decision") != "chat":
            return
        self._flush_reading()
        if payload.get("source") == "heuristik":
            return
        seconds = payload.get("seconds")
        suffix = f" ({seconds}s)" if seconds else ""
        self.console.print(
            Text.assemble(
                ("  [Ohne Suche]", "dim"),
                (f" direkt beantwortet{suffix}", "dim"),
            )
        )

    def _on_subagents(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        tasks = payload.get("tasks", [])
        if payload.get("direct"):
            self.console.print(
                Text.assemble(("  [Direkt] ", "bold magenta"), ("ohne Zerlegen", "white"))
            )
            return
        self.console.print(
            Text.assemble(("  [Teile] ", "bold magenta"), (f"{len(tasks)} Teilfragen", "white"))
        )
        from aquaticy.subagents import ROLE_LABELS

        rollen = payload.get("roles") or []
        for position, task in enumerate(tasks):
            label = ROLE_LABELS.get(str(rollen[position]) if position < len(rollen) else "", "")
            zusatz = f"  · {label}" if label else ""
            self.console.print(f"          [dim]{_fremd(shorten(task, 80))}{_fremd(zusatz)}[/dim]")

    def _on_checkers(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        anzahl = int(payload.get("count", 0) or 0)
        self.console.print(
            Text.assemble(
                ("  [Prüfer] ", "bold magenta"),
                (f"{anzahl} prüfen mit, während die anderen suchen", "white"),
            )
        )

    def _on_check(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            f"  [magenta]\\[Prüfer][/magenta] [dim]prüft: "
            f"{_fremd(shorten(payload.get('task', ''), 62))}[/dim]"
        )

    def _on_check_done(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        urteile = {
            "BESTAETIGT": ("bestätigt", "green"),
            "ABWEICHUNG": ("Abweichung gefunden", "yellow"),
            "UNKLAR": ("nichts Belastbares", "dim"),
        }
        text, farbe = urteile.get(str(payload.get("verdict", "")), ("geprüft", "dim"))
        self.console.print(
            Text.assemble(
                ("  [Prüfer] ", "bold magenta"),
                (shorten(payload.get("task", ""), 52), "white"),
                (f"  {text}", farbe),
            )
        )

    def _on_checks_done(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        geprueft = int(payload.get("checked", 0) or 0)
        abweichungen = int(payload.get("deviations", 0) or 0)
        text = (
            f"{geprueft} Teilergebnisse gegengeprüft, {abweichungen} mit Abweichung"
            if abweichungen
            else f"{geprueft} Teilergebnisse gegengeprüft, keine Widersprüche"
        )
        self.console.print(Text.assemble(("  [Gegenprobe] ", "bold green"), (text, "white")))

    def _on_subagent_done(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        task = shorten(payload.get("task", ""), 62)
        if payload.get("error"):
            self.console.print(
                f"  [yellow]\\[Teil][/yellow] {_fremd(task)} [red](fehlgeschlagen)[/red]")
        else:
            calls = int(payload.get("tool_calls", 0) or 0)
            wort = "Aufruf" if calls == 1 else "Aufrufe"
            self.console.print(
                Text.assemble(
                    ("  [Fertig] ", "bold green"),
                    (task, "white"),
                    (f"  ({calls} {wort})", "dim"),
                )
            )

    def _on_fallback(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            f"  [yellow][Ausweich][/yellow] {_fremd(payload.get('source', ''))} -> "
            f"{_fremd(payload.get('target', ''))}"
        )

    def _on_quanten(self, payload: dict[str, Any]) -> None:
        """19.0.0: Eine Quanten-Rechnung -- die Grafik liegt im Chat der Seite."""
        self._flush_reading()
        detail = shorten(str(payload.get("detail", "")), 70)
        self.console.print(Text.assemble(("  [Quanten] ", "bold cyan"), (detail, "white")))

    def _on_calculate(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        expression = shorten(payload.get("expression", ""), 70)
        self.console.print(Text.assemble(("  [Rechne] ", "bold cyan"), (expression, "white")))

    def _on_remember(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        text = shorten(payload.get("text", ""), 70)
        self.console.print(Text.assemble(("  [Merke]  ", "bold green"), (text, "white")))

    def _on_retry(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        detail = payload.get("detail", "")
        suffix = f" -- {detail}" if detail else ""
        self.console.print(
            f"  [yellow][Neuer Versuch {_fremd(payload.get('attempt'))}][/yellow] "
            f"{_fremd(payload.get('reason', ''))}{_fremd(suffix)}"
        )

    def _on_memory_save(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(
                ("  [Merke] ", "bold cyan"), (str(payload.get("text", ""))[:70], "white")
            )
        )

    def _on_memory_read(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(
                ("  [Speicher] ", "bold cyan"), (str(payload.get("query", "")), "white")
            )
        )

    def _on_lan_scan(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(("  [Netz]  ", "bold cyan"), (f"{payload.get('subnet', '')} ...", "dim"))
        )

    def _on_lan_done(self, payload: dict[str, Any]) -> None:
        count = int(payload.get("found", 0) or 0)
        word = "Gerät" if count == 1 else "Geräte"
        self.console.print(
            Text.assemble(("  [Netz]  ", "bold cyan"), (f"{count} {word} erreichbar", "white"))
        )

    def _on_lan_check(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(("  [Netz]  ", "bold cyan"), (str(payload.get("host", "")), "white"))
        )

    def _on_ha_read(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(
            Text.assemble(("  [Haus]  ", "bold cyan"), (str(payload.get("search", "")), "white"))
        )

    def _on_ha_call(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        target = payload.get("entity_id") or payload.get("domain", "")
        self.console.print(
            Text.assemble(
                ("  [Haus]  ", "bold yellow"),
                (f"{payload.get('domain')}.{payload.get('service')} -> {target}", "white"),
            )
        )

    def _on_ask(self, payload: dict[str, Any]) -> None:
        """Vor einer Rueckfrage muss die Live-Anzeige weg.

        Sonst schreibt rich weiter in denselben Bereich, in dem gerade die
        Eingabeaufforderung steht -- die Frage waere dann nicht mehr lesbar.
        """
        self._stop_live()
        self._streaming_answer = False
        self._fetch_count = 0
        self._skips.clear()

    def _on_note(self, payload: dict[str, Any]) -> None:
        """18.1.2: Hinweise (Advisor, AI Council, virtual machine) auch im Terminal."""
        self._flush_reading()
        self.console.print(Text.assemble(("  [Hinweis] ", "bold yellow"),
                                         (str(payload.get("text") or ""), "white")))

    def _zeile(self, marke: str, text: str) -> None:
        self._flush_reading()
        self.console.print(Text.assemble((f"  {marke} ", "bold cyan"), (text, "white")))

    def _on_bild(self, payload: dict[str, Any]) -> None:
        """21.0.0: Ein Bild oder Video entsteht. Das dauert, also steht da, was gerade geschieht.

        Studio meldet zweimal je Sekunde. Eine neue Zeile gibt es nur bei etwas Neuem und nach
        jedem Viertel.
        """
        phase, film = str(payload.get("phase") or ""), payload.get("art") == "video"
        marke = {"video": "[Video]", "audio": "[Audio]"}.get(str(payload.get("art")), "[Bild]")
        if phase == "start":
            self._bild_stand = ("", 0)
            self._zeile(marke, f"{payload.get('modell', '')}: "
                               f"{shorten(str(payload.get('detail') or ''), 70)}")
            return
        fertig, gesamt = int(payload.get("geladen") or 0), int(payload.get("gesamt") or 0)
        teil, teile = payload.get("teil"), payload.get("teile")  # 21.1.4: ein langes Video
        stand = (f"{phase}{teil or ''}", 4 * fertig // gesamt if gesamt else 0)
        if stand == self._bild_stand:
            return
        self._bild_stand = stand
        gb = f"{fertig / 1e9:.1f} von {gesamt / 1e9:.1f} GB".replace(".", ",")
        text = {
            "warten": "wartet, bis das vorige fertig ist",
            "starten": "startet Unsloth Studio",
            "suchen": "sucht das Modell",
            "laden": f"lädt das Modell: {gb}" if gesamt else "lädt das Modell",
            "vorbereiten": "macht das Modell bereit",
            "rechnen": "rechnet" if not gesamt else f"{fertig} %" if film
                       else f"Schritt {fertig} von {gesamt}",
            "schneiden": "setzt die Teile zusammen",
            "sprechen": f"spricht Teil {fertig + 1} von {gesamt}" if gesamt > 1 else "spricht",
            "fertig": " ".join(["ist fertig.", str(payload.get("detail") or "")]).strip(" ."),
        }.get(phase)
        if text:
            self._zeile(marke, f"Teil {teil} von {teile}: {text}" if teile else text)

    def _on_btw_done(self, payload: dict[str, Any]) -> None:
        """19.1.3: /btw -- ob der Nachtrag uebernommen wurde."""
        text = str(payload.get("text") or "")
        self._zeile("[Nachtrag]", ("übernommen: " + text) if payload.get("ok")
                    else "nicht übernommen: " + str(payload.get("reason") or ""))

    def _on_btw_rest(self, payload: dict[str, Any]) -> None:
        texte = " / ".join(str(t) for t in payload.get("texts") or [])
        if payload.get("zurueck"):
            # 19.2.4: nach Stopp oder Fehler -- der Text steht hier, damit er nicht verloren geht.
            self._zeile("[Nachtrag]", "nicht mehr übernommen: " + texte)
            return
        self._zeile("[Nachtrag]", "kam nach der Antwort -- schick ihn als neue Nachricht.")

    def _on_code_check(self, payload: dict[str, Any]) -> None:
        """19.1.3: Agenten pruefen den Code."""
        self._zeile("[Prüfer]", f"{payload.get('helpers', 0)} Agenten prüfen den Code "
                    "(Fehler, Sicherheit)")

    def _on_code_check_done(self, payload: dict[str, Any]) -> None:
        self._zeile("[Prüfer]", "etwas gefunden, Aquaticy bessert nach"
                    if payload.get("findings") else "nichts gefunden")

    def _on_compact_start(self, payload: dict[str, Any]) -> None:
        """19.1.3: Chat zusammenfassen."""
        self._zeile("[Kompakt]", "fasst ältere Nachrichten zusammen …")

    def _on_compact_done(self, payload: dict[str, Any]) -> None:
        self._zeile("[Kompakt]", "ältere Nachrichten zusammengefasst" if payload.get("ok")
                    else "Zusammenfassen ging nicht, alte Nachrichten werden gekürzt")

    def _on_calendar_write(self, payload: dict[str, Any]) -> None:
        """18.1.2: Was nach dem Ja bei Google geschieht, steht auch im Terminal."""
        self._flush_reading()
        was = "Ändere" if payload.get("what") == "aendern" else "Trage ein"
        self.console.print(Text.assemble(("  [Termine] ", "bold yellow"),
                                         (f"{was}: {payload.get('summary', '')}", "white")))

    def _on_calendar_written(self, payload: dict[str, Any]) -> None:
        self.console.print(Text.assemble(("  [Termine] ", "bold green"),
                                         (f"Eingetragen: {payload.get('summary', '')}", "white")))

    def _on_mail_write(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(Text.assemble(("  [Mail] ", "bold yellow"),
                                         (f"Lege Entwurf an: {payload.get('subject', '')}",
                                          "white")))

    def _on_mail_written(self, payload: dict[str, Any]) -> None:
        self.console.print(Text.assemble(
            ("  [Mail] ", "bold green"),
            (f"Entwurf gespeichert (nicht verschickt): {payload.get('subject', '')}", "white")))

    def _on_answer_reset(self, payload: dict[str, Any]) -> None:
        """18.1.2: Aquaticy schreibt die Antwort neu (Rueckfrage, Bildquelle, virtual machine).

        Vorher klebte die alte Antwort im Terminal vor der neuen: "Erste.Zweite."
        """
        if self._live is not None:
            self._live.update(Markdown(""))
        self._stop_live()
        self._answer.clear()
        self._streaming_answer = False

    def _on_injection(self, payload: dict[str, Any]) -> None:
        """18.1.2: Die Warnung vor Befehlen in fremdem Text stand nur in der Seite."""
        self._flush_reading()
        text = ("Eine private Angabe würde nach außen gehen. Aquaticy fragt dich vorher."
                if "private Angabe nach aussen" in (payload.get("kinds") or [])
                else "Eine Quelle wollte der KI Befehle geben. Aquaticy hat sie ignoriert.")
        self.console.print(Text.assemble(("  [Schutz] ", "bold yellow"), (text, "white")))

    def _on_profiles(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(Text.assemble(("  [Suche] ", "bold cyan"),
                                         (f"Profile von {payload.get('name', '')}", "white")))

    def _on_places(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        wo = payload.get("where")
        self.console.print(Text.assemble(
            ("  [Karte] ", "bold cyan"),
            (f"{payload.get('what', '')}{' in ' + str(wo) if wo else ''}", "white")))

    def _on_memory_forget(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(Text.assemble(("  [Vergessen] ", "bold yellow"),
                                         (str(payload.get("text", "")), "white")))

    def _on_messenger_send(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        name = "Signal" if payload.get("messenger") == "signal" else "WhatsApp"
        self.console.print(Text.assemble(("  [Messenger] ", "bold yellow"),
                                         (f"Nachricht über {name} gesendet", "white")))

    def _on_drive(self, payload: dict[str, Any]) -> None:
        self._zeile("[Drive]", f"{payload.get('action')} {payload.get('detail') or ''}".strip())

    def _on_file(self, payload: dict[str, Any]) -> None:
        self._zeile("[Datei]", str(payload.get("name") or ""))  # 20.3.0

    def _on_image(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(Text.assemble(("  [Bild] ", "bold cyan"),
                                         (str(payload.get("path", "")), "white")))

    def _on_recheck(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(Text.assemble(
            ("  [Gegenprobe] ", "bold cyan"),
            (f"andere Quellen als die {payload.get('sources', 0)} gelesenen", "white")))

    def _on_autosetting(self, payload: dict[str, Any]) -> None:
        wort = {"location": "Standard-Ort", "lang": "Sprache", "country": "Land"}.get(
            str(payload.get("field", "")), str(payload.get("label", "")))
        self._flush_reading()
        self.console.print(Text.assemble(
            ("  [Gemerkt]  ", "bold cyan"),
            (f"{wort}: {payload.get('value', '')} (aus deinem Chat)", "white")))

    def _on_error(self, payload: dict[str, Any]) -> None:
        self._flush_reading()
        self.console.print(f"  [red]\\[Fehler][/red] {_fremd(payload.get('message', ''))}")

    def _on_answer_chunk(self, payload: dict[str, Any]) -> None:
        if not self._streaming_answer:
            self._flush_reading()
            self.console.print()
            self._streaming_answer = True
            self._live = Live(
                Markdown(""),
                console=self.console,
                refresh_per_second=8,
                vertical_overflow="visible",
            )
            self._live.start()
        self._answer.append(payload.get("text", ""))
        if self._live is not None:
            self._live.update(Markdown("".join(self._answer)))

    def _on_done(self, payload: dict[str, Any]) -> None:
        self._stop_live()
        self._streaming_answer = False
        if payload.get("hit_limit"):
            self.console.print(
                f"\n  [yellow]Limit von {payload.get('tool_calls')} Werkzeug-Aufrufen erreicht "
                "-- oben steht der Zwischenstand.[/yellow]"
            )

    def _reading_text(self) -> Text:
        text = Text.assemble(
            ("  [Lese]  ", "bold cyan"), (f"{self._fetch_count} Seiten...", "white")
        )
        if self._skips:
            text.append(f"  ({'; '.join(self._skips[-2:])})", style="dim yellow")
        return text

    def _update_reading(self) -> None:
        if self._streaming_answer:
            return
        if self._live is None:
            self._live = Live(self._reading_text(), console=self.console, refresh_per_second=8)
            self._live.start()
        else:
            self._live.update(self._reading_text())

    def _flush_reading(self) -> None:
        """Beendet die Live-Zeile und laesst sie stehen."""
        if self._live is not None and not self._streaming_answer:
            self._live.update(self._reading_text())
            self._stop_live()
            self._fetch_count = 0
            self._skips.clear()

    def _stop_live(self) -> None:
        if self._live is not None:
            self._live.stop()
            self._live = None

    def reset(self) -> None:
        self._stop_live()
        self._answer.clear()
        self._fetch_count = 0
        self._skips.clear()
        self._streaming_answer = False

    def print_answer(self, text: str) -> None:
        """Antwort ausgeben -- aber nur, wenn sie nicht schon durchgelaufen ist."""
        if self._answer:
            return
        if text.strip():
            self.console.print()
            self.console.print(Markdown(ohne_steuerzeichen(text)))


def image_backend() -> str:
    """Welche Bildausgabe kann dieses Terminal? `term-image`, `chafa` oder `none`."""
    term = os.environ.get("TERM", "")
    term_program = os.environ.get("TERM_PROGRAM", "")
    capable = (
        "kitty" in term
        or bool(os.environ.get("KITTY_WINDOW_ID"))
        or term_program in {"iTerm.app", "WezTerm"}
        or bool(os.environ.get("WEZTERM_PANE"))
        or os.environ.get("TERM_PROGRAM") == "ghostty"
    )
    if not capable:
        return "none"
    try:
        import term_image  # noqa: F401

        return "term-image"
    except ImportError:
        pass
    if shutil.which("chafa"):
        return "chafa"
    return "none"


def render_image(console: Console, url: str, width: int = 34) -> bool:
    """Zeigt ein Bild im Terminal an. Gibt `False` zurueck, wenn das nicht geht."""
    backend = image_backend()
    if backend == "none" or not url:
        return False
    try:
        from aquaticy import netguard

        with netguard.image_client(timeout=10) as client:
            response = netguard.get(client, url, max_bytes=8_000_000)
        if response.status_code != 200:
            return False
        return render_image_bytes(console, response.content, width)
    except Exception:
        return False


def _roh_ausgeben(console: Console, text: str) -> None:
    """Ein fertig gezeichnetes Bild unveraendert ausgeben (20.2.5).

    Vorher ging es durch ``console.print``: Rich faerbte die Zahlen in den Steuerfolgen und
    brach sie an der Fensterbreite um. Statt eines Bilds stand Zeichensalat im Terminal.
    """
    console.file.write(text if text.endswith("\n") else text + "\n")
    console.file.flush()


def render_image_bytes(console: Console, daten: bytes, width: int = 34) -> bool:
    """19.0.0: Zeigt ein Bild aus dem Speicher im Terminal (Quanten-Grafik, VM-Bild, ...)."""
    backend = image_backend()
    if backend == "none" or not daten:
        return False
    try:
        if backend == "term-image":
            from term_image.image import from_file

            with tempfile.NamedTemporaryFile(suffix=".img", delete=True) as handle:
                handle.write(daten)
                handle.flush()
                image = from_file(handle.name, width=width)
                _roh_ausgeben(console, str(image))
            return True
        if backend == "chafa":
            with tempfile.NamedTemporaryFile(suffix=".img", delete=True) as handle:
                handle.write(daten)
                handle.flush()
                output = subprocess.run(
                    ["chafa", f"--size={width}x{width // 2}", handle.name],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
            if output.returncode == 0:
                _roh_ausgeben(console, output.stdout)
                return True
    except Exception:
        return False
    return False


def _fremd(text: object) -> str:
    """Text aus einer fremden Seite -- nie als Rich-Markup gelesen (seit 9.5.16).

    Bis dahin brach ein Produktname mit ``[/]`` die Ausgabe ab (MarkupError),
    und ``[link=...]`` legte einen fremden Link ins Terminal.
    """
    return escape(str(text if text is not None else ""))


def product_card(product: Product) -> Panel:
    """Eine Produktkarte mit Preis, Bild-URL und Specs."""
    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column(style="cyan", no_wrap=True, width=12)
    table.add_column(overflow="fold")
    if product.image_url:
        table.add_row(Text("[Bild]"), Text(product.image_url, style="blue"))
    if product.rating is not None:
        table.add_row("Bewertung", _fremd(product.rating))
    if product.availability:
        table.add_row("Verfügbar", Text(product.availability))
    for key, value in list(product.specs.items())[:12]:
        table.add_row(Text(key), Text(value))
    table.add_row("Quelle", Text(product.source_domain, style="dim"))
    title = f"{_fremd(product.name)}  [bold green]{_fremd(product.price_display())}[/bold green]"
    return Panel(Group(table), title=title, title_align="left", border_style="cyan")


def comparison_table(products: list[Product]) -> Table:
    """Vergleichstabelle mit denselben Spec-Zeilen fuer alle Kandidaten."""
    table = Table(title="Vergleich", title_justify="left", header_style="bold cyan")
    table.add_column("", style="cyan", no_wrap=True)
    for product in products:
        table.add_column(Text(product.name[:28]), overflow="fold")

    table.add_row("Preis", *[Text(product.price_display()) for product in products])
    table.add_row(
        "Bewertung",
        *[str(product.rating) if product.rating is not None else "–" for product in products],
    )

    keys: list[str] = []
    for product in products:
        for key in product.specs:
            if key not in keys:
                keys.append(key)
    for key in keys[:14]:
        table.add_row(Text(key), *[Text(product.specs.get(key, "–")) for product in products])

    table.add_row("Quelle", *[Text(product.source_domain or "–") for product in products])
    return table


def print_products(console: Console, products: list[Product], show_images: bool = True) -> None:
    """Gibt Produktkarten und -- ab zwei Produkten -- eine Vergleichstabelle aus."""
    if not products:
        return
    # 18.1.2: Name, Preis und Specs stammen aus fremden Shopseiten.
    products = [p.model_copy(update=ohne_steuerzeichen(p.model_dump())) for p in products[:6]]
    console.print()
    for product in products[:6]:
        if show_images and product.image_url:
            render_image(console, product.image_url)
        console.print(product_card(product))
    if len(products) > 1:
        console.print()
        console.print(comparison_table(products[:6]))


#: 19.0.0: Diese Bilder liegen nur im eigenen Bilderordner -- es gibt keine Adresse dafuer.
EIGENE_BILDER = frozenset({"quanten", "vm_bild", "screenshot", "desktop", "erstellt"})


def print_visuals(console: Console, visuals: list[dict[str, str]],
                  data_dir: Any = None) -> None:
    """Zeigt geprüfte öffentliche Bilder und eigene Grafiken (seit 19.0.0) im Terminal."""
    for visual in visuals[:6]:
        if str(visual.get("mime_type") or "").startswith(("video/", "audio/")):
            continue  # 21.0.0: Das zeigt kein Terminal. Es liegt in ./exports.
        if visual.get("kind") in EIGENE_BILDER and visual.get("media_id"):
            titel = ohne_steuerzeichen(str(visual.get("title") or "Bild"))[:100]
            geladen = None
            if data_dir is not None:
                from aquaticy.media import load_snapshot

                with contextlib.suppress(Exception):
                    geladen = load_snapshot(data_dir, str(visual["media_id"]))
            console.print()
            if not (geladen and render_image_bytes(console, geladen[0])):
                # 19.0.1: Vorher hiess es "in der Weboberflaeche zu sehen" -- die Weboberflaeche
                # kennt die Chats des Terminals aber nicht.
                titel += " – dieses Terminal zeigt keine Bilder (mit chafa geht es)"
            console.print(Text.assemble(("[Bild] ", ""), (titel, "white")))
            continue
        url = ohne_steuerzeichen(str(visual.get("url") or ""))
        if not url:
            continue
        console.print()
        render_image(console, url)
        console.print(Text.assemble(("[Bild] ", ""), (url, "blue")))

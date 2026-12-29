"""Aquaticy Drive im Chat (20.4.0): Auftraege ohne Modell und Werkzeuge fuer Sprachmodelle.

Klare Auftraege erledigt :func:`schritt` selbst, mit jedem Modell gleich: zeigen, was dort liegt,
eine Datei in den Chat holen, etwas dort speichern. Bei "Fasse den Mietvertrag aus meinem Drive
zusammen" haengt er die Datei an die Nachricht -- ab da ist es derselbe Weg wie bei einer Datei vom
Geraet. Fuer den Rest bekommen Sprachmodelle die Werkzeuge in ``SCHEMAS``.

Gespeichert wird nur eine Datei, die es im Chat schon gibt, und nie ohne ein Ja.
"""

from __future__ import annotations

import contextlib
import re
import secrets
import time
from dataclasses import replace
from typing import Any

from aquaticy import anhang, dateien, drive
from aquaticy import drive_fragen as fragen
from aquaticy.dateien import DateiFehler, warum
from aquaticy.drive import Drive, DriveFehler, Eintrag, Liste

#: So viele Dateien haengen hoechstens an einer Nachricht (wie beim Hochladen).
MAX_DATEIEN = 5
#: So viel Text bekommt ein Sprachmodell auf einmal.
JE_ABSCHNITT = 40_000
TREFFER = 30

NUR_IM_CHAT = DriveFehler(
    "Auf dein Aquaticy Drive greife ich nur im Browser und im Terminal zu, nicht hier.",
    "I only use your Aquaticy Drive in the browser and in the terminal, not here.")
NUR_LESEN = DriveFehler(
    "Mein Schlüssel für dein Drive darf nur lesen. Mach in Drive unter „Einstellungen“ einen neuen "
    "mit „Lesen und neue Dateien speichern“ und verbinde es noch einmal.",
    "My key for your Drive is read-only. In Drive, open “Einstellungen”, create a new one with "
    "“Lesen und neue Dateien speichern” and connect it again.")

PROMPT = """

Der Nutzer hat sein Aquaticy Drive verbunden, seinen eigenen Speicher fuer Dateien im Netz:
- `drive_files(query)` -- Dateien suchen, nach Namen und Ordnern. Ohne query die neuesten.
- `drive_read(id)` -- den Text einer Datei lesen.
- `drive_get(id)` -- die Datei selbst als Karte in den Chat legen.
- `drive_save(filename, folder)` -- eine Datei aus diesem Chat dort speichern. Gibt es sie noch \
nicht, erst `create_file`. Aquaticy fragt den Nutzer vorher.
Loeschen, umbenennen, verschieben und teilen geht nur in Drive selbst. Eine Datei dort aendern \
geht nicht: drive_save legt immer eine neue an. Google Drive ist etwas anderes, darauf \
hast du keinen Zugriff. Sag dem Nutzer, aus welcher Datei etwas stammt.
"""

#: Haengt die Datei schon an, braucht das Modell kein Werkzeug mehr.
ANGEHAENGT = ("[Die Datei aus dem Aquaticy Drive des Nutzers haengt schon an dieser Nachricht. "
              "Antworte daraus und such dafuer nicht im Internet.]")


def _schema(name: str, text: str, felder: dict[str, str], noetig: list[str]) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": text, "parameters": {
        "type": "object", "properties": {f: {"type": "string", "description": t}
                                         for f, t in felder.items()}, "required": noetig}}}


SCHEMAS: tuple[dict[str, Any], ...] = (
    _schema("drive_files",
            "Sucht im Aquaticy Drive des Nutzers nach Dateien. Gesucht wird nur in den Namen von "
            "Dateien und Ordnern, nicht im Inhalt. Liefert die id fuer drive_read und drive_get.",
            {"query": "Woerter aus dem Namen oder Ordner, zum Beispiel 'Mietvertrag' oder 'PDF "
                      "Rechnung'. Leer: die neuesten Dateien."}, []),
    _schema("drive_read",
            "Liest den Text einer Datei aus dem Aquaticy Drive des Nutzers (PDF, Word, Excel, "
            "Text, Code). Bilder beschreibt das Vision-Modell.",
            {"id": "id aus drive_files.",
             "offset": "Ab welchem Zeichen. Nur bei langen Dateien, siehe 'weiter_ab'."}, ["id"]),
    _schema("drive_get",
            "Holt eine Datei aus dem Aquaticy Drive des Nutzers und legt sie als Karte zum "
            "Herunterladen in den Chat.", {"id": "id aus drive_files."}, ["id"]),
    _schema("drive_save",
            "Speichert eine Datei aus diesem Chat im Aquaticy Drive des Nutzers. Nur, wenn er es "
            "will. Aquaticy fragt ihn vorher.",
            {"filename": "Name der Datei im Chat, so wie bei create_file.",
             "folder": "Name eines Ordners, den es in Drive schon gibt. Leer: ganz oben."},
            ["filename"]),
)


# -- Bausteine ------------------------------------------------------------------------------------

def _gelesen(box: Any) -> None:
    """Ab jetzt steht Privates und zugleich Fremdes im Gespraech."""
    box.privat_gelesen.add("Drive")
    box.untrusted_seen = True


def _finde(d: Drive, gesucht: str) -> Eintrag:
    """Eine Datei nach ihrer id oder ihrem genauen Namen."""
    wort = gesucht.strip()
    for frisch in (False, True):
        for datei in d.liste(frisch).dateien:
            if wort and (datei.id == wort or datei.name.casefold() == wort.casefold()):
                return datei
    raise DriveFehler("Diese Datei gibt es in deinem Drive nicht.",
                      "This file is not in your Drive.")


def _bild(agent: Any, name: str, daten: bytes) -> str:
    """Laesst das Vision-Modell ein Bild aus Drive ansehen. Es bleibt danach nicht liegen."""
    from aquaticy.privacy import write_private

    ordner = agent.settings.data_dir / "uploads"
    pfad = ordner / f"{int(time.time() * 1000)}-{secrets.token_hex(8)}-{name}"
    try:
        ordner.mkdir(parents=True, exist_ok=True)
        write_private(pfad, daten, agent.settings.data_dir)
        return f"[Bild {name}] Darauf ist zu sehen:\n{agent.describe_image(pfad)}"
    except Exception as exc:
        return f"[Bild {name}: konnte nicht angesehen werden – {exc}]"
    finally:
        with contextlib.suppress(OSError):
            pfad.unlink()


def block(agent: Any, d: Drive, datei: Eintrag, limit: int) -> str:
    """Eine Datei aus Drive als Text fuer das Gespraech, so wie eine angehaengte (anhang.block)."""
    # Drive nennt die zweite "Notiz (2).csv". Eine Klammer beendete den Kopf des Anhangs.
    name = anhang.safe_name(datei.name)
    agent.toolbox._emit("drive", action="liest", detail=datei.name)
    if datei.art in ("video", "audio"):
        raise DriveFehler(f"{datei.name} kann ich nicht öffnen: Videos und Musik verstehe ich "
                          "nicht. Ich kann dir die Datei aber in den Chat holen.",
                          f"I can't open {datei.name}: I don't understand videos and music. But I "
                          "can bring the file into the chat.")
    if datei.sauber and datei.groesse <= drive.MAX_HOLEN:
        daten = d.holen(datei)
        return anhang.block(name, daten, limit, lambda: _bild(agent, name, daten))
    # Sehr gross, oder Ai-guard raet dort zur Vorsicht: Dann gibt Drive nur den Text heraus.
    text, hinweis = d.text(datei)
    kopf = f", {hinweis}" if hinweis else ""
    return f"[Datei {name}{kopf}{anhang.kopf_gekuerzt(text, limit)}]\n{text[:limit]}"


def _in_den_chat(box: Any, d: Drive, datei: Eintrag) -> dict[str, Any]:
    if not datei.sauber and (box.ask_handler is None or box._confirm(
            f"Ai-guard in deinem Drive rät bei „{datei.name}“ zur Vorsicht, zum Beispiel weil es "
            "ein Programm ist. Trotzdem in den Chat holen?", sicher=True,
            en=f"Ai-guard in your Drive advises caution with “{datei.name}”, for example because "
               "it is a program. Bring it into the chat anyway?")):
        raise DriveFehler(f"Gut, {datei.name} bleibt in deinem Drive.",
                          f"Okay, {datei.name} stays in your Drive.", "nein")
    box._emit("drive", action="holt", detail=datei.name)
    eintrag: dict[str, Any] = box.put_file(
        datei.name, d.holen(datei, dateien.hoechstens(), trotzdem=not datei.sauber))
    return eintrag


def _im_chat(box: Any, name: str) -> tuple[str, bytes] | None:
    """Eine Datei aus diesem Chat: angehaengt an diese Nachricht oder von Aquaticy erstellt."""
    gesucht = name.strip().casefold()
    for n, daten in getattr(box, "angehaengt", {}).items():
        if n.casefold() == gesucht:
            return n, daten
    kennung = next((i for n, i in reversed(list(box.chat_files.items()))
                    if n.casefold() == gesucht), "")
    return dateien.laden(box.settings.data_dir, kennung) if kennung else None


def ablegen(box: Any, d: Drive, name: str, daten: bytes, ordner: str = "",
            liste: Liste | None = None) -> tuple[str, str]:
    """Speichert eine Datei in Drive -- nach Rueckfrage. Returns: ihr Name dort und der Ordner.

    Raises:
        DriveFehler: Es geht nicht, oder der Nutzer will nicht (*art* "nein").
    """
    liste = liste or d.liste()
    if not liste.speichern:
        raise NUR_LESEN
    kennung, weg, fehlt = fragen.ordner_fuer(ordner, liste) if ordner else ("", "", "")
    if fehlt:
        raise DriveFehler(
            _kein_ordner(fehlt, liste, False) + ("" if liste.ordner else " Leg ihn dort zuerst "
                                                                         "an."),
            _kein_ordner(fehlt, liste, True) + ("" if liste.ordner else " Create it there first."))
    if box.ask_handler is None:
        raise DriveFehler("Zum Speichern in Drive brauche ich dein Ja, und hier kann gerade "
                          "niemand antworten.", "I need your OK to save to Drive, and nobody can "
                          "answer here right now.")
    gross, big = fragen.groesse(len(daten)), fragen.groesse(len(daten), True)
    in_ordner, in_folder = (f", im Ordner „{weg}“", f", in the folder “{weg}”") if weg else ("", "")
    nein = box._confirm(
        f"„{name}“ ({gross}) in deinem Drive speichern{in_ordner}? Ziel: {d.ziel.wirt}",
        sicher=True, en=f"Save “{name}” ({big}) to your Drive{in_folder}? Target: {d.ziel.wirt}")
    box.drive_gefragt = True
    if nein:
        raise DriveFehler("Gut, ich speichere nichts in deinem Drive.",
                          "Okay, I won't save anything to your Drive.", "nein")
    box._emit("drive", action="speichert", detail=name)
    return d.speichern(name, daten, kennung), weg


# -- Werkzeuge fuer Sprachmodelle -----------------------------------------------------------------

def werkzeug(box: Any, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Fuehrt ein Werkzeug aus ``SCHEMAS`` aus (tools.py)."""
    if not box.files_allowed:
        return {"error": str(NUR_IM_CHAT)}
    try:
        with drive.offen(box.settings) as d:
            if name == "drive_files":
                return _suchen(box, d, str(arguments.get("query") or ""))
            if name == "drive_read":
                return _lesen(box, d, str(arguments.get("id") or ""), arguments.get("offset"))
            if name == "drive_get":
                eintrag = _in_den_chat(box, d, _finde(d, str(arguments.get("id") or "")))
                return {"filename": eintrag["name"], "bytes": eintrag["bytes"],
                        "chat": "Die Datei liegt als Karte im Chat."}
            if name == "drive_save":
                return _speichern(box, d, str(arguments.get("filename") or ""),
                                  str(arguments.get("folder") or ""))
    except (DateiFehler, OSError) as exc:  # auch DriveFehler und StorageFull
        nein = getattr(exc, "art", "") == "nein"
        return {"error": str(exc), **({"bestaetigung": False} if nein else {})}
    return {"error": f"Dieses Werkzeug gibt es nicht: {name}"}


def _suchen(box: Any, d: Drive, query: str) -> dict[str, Any]:
    box._emit("drive", action="sucht", detail=query[:80])
    auftrag = fragen.suchauftrag(query)
    liste = d.liste()
    treffer = fragen.finden(auftrag, liste)
    if not treffer:
        liste = d.liste(frisch=True)
        treffer = fragen.finden(auftrag, liste)
    gezeigt = treffer or liste.dateien
    antwort: dict[str, Any] = {
        "dateien": [{"id": e.id, "name": e.name, "ordner": e.ort, "art": e.art,
                     "groesse": fragen.groesse(e.groesse), "hochgeladen": fragen.tag(e.hoch)}
                    for e in gezeigt[:TREFFER]],
        "treffer": len(treffer), "dateien_insgesamt": len(liste.dateien),
        "speichern_erlaubt": liste.speichern}
    if not treffer:
        antwort["hinweis"] = "Kein Name passt dazu. Das hier sind die neuesten Dateien."
    elif len(treffer) > TREFFER:
        antwort["hinweis"] = f"Nur die {TREFFER} neuesten von {len(treffer)}. Such genauer."
    return antwort


def _lesen(box: Any, d: Drive, gesucht: str, offset: Any) -> dict[str, Any]:
    datei = _finde(d, gesucht)
    if datei.id not in box.drive_texte:
        lesen = box.drive_lesen
        if lesen is None:
            raise NUR_IM_CHAT
        box.drive_texte[datei.id] = lesen(d, datei, 2_000_000)
    text = box.drive_texte[datei.id]
    try:
        ab = max(0, int(offset or 0))
    except (TypeError, ValueError):
        ab = 0
    antwort = {"name": datei.name, "ordner": datei.ort, "text": text[ab:ab + JE_ABSCHNITT]}
    if ab + JE_ABSCHNITT < len(text):
        antwort |= {"weiter_ab": ab + JE_ABSCHNITT, "zeichen_insgesamt": len(text)}
    return antwort


def _speichern(box: Any, d: Drive, name: str, ordner: str) -> dict[str, Any]:
    quelle = _im_chat(box, name)
    if quelle is None:
        return {"error": "Diese Datei gibt es in diesem Chat nicht. Leg sie zuerst mit create_file "
                         "an.", "files": list(box.chat_files)[-20:]}
    grund = box.inhalt_pruefen(dateien.als_text(*quelle) or "") if box.inhalt_pruefen else ""
    if grund:
        return {"error": f"Ai-guard hat den Inhalt beanstandet ({grund}). Das speichere ich nicht."}
    neu, weg = ablegen(box, d, quelle[0], quelle[1], f"Ordner {ordner}" if ordner else "")
    return {"gespeichert": neu, "ordner": weg, "drive": d.ziel.wirt}


# -- Ohne Modell ----------------------------------------------------------------------------------

class _Fertig(Exception):
    """Die Antwort steht fest."""


_NUR_DE = re.compile(r"\b(?:der|die|das|den|dem|mein\w*|aus|ist|sind|ins?|im|und|ich|du|was|wie|wo|"
                     r"wann|welche\w*|zeig\w*|fass\w*|hol\w*|öffne|speicher\w*|mir|habe?|gibt|nach|"
                     r"vom?|auf|bitte|mach\w*|lies|such\w*)\b(?!\s+my\b)", re.IGNORECASE)
_NUR_EN = re.compile(r"\b(?:my|the|from|is|are|open|read|show|what|which|how|where|when|save|put|"
                     r"get|give|find|search|list|file|files|folder|this|that|summari[sz]e|"
                     r"translate|explain|does|"
                     r"did|can|please)\b", re.IGNORECASE)


def _englisch(agent: Any, worte: str) -> bool:
    """Soll die Antwort englisch sein? "Open my Drive" ist kurz, aber eindeutig (20.4.1)."""
    from aquaticy.weltsprachen import sprache_von

    return (str(getattr(agent, "answer_language", "") or "").startswith("en")
            or sprache_von(worte) == "en"
            or (len(_NUR_EN.findall(worte)) > 1 and not _NUR_DE.search(worte)))


def schritt(agent: Any, question: str, stream: bool) -> Any:
    """Der erste Blick auf jede Nachricht: Geht es um Aquaticy Drive?

    Returns: die fertige Antwort -- oder None. Dann gilt, was hier am Agenten steht:
        ``_drive_block``: Dateien aus Drive, die an die Nachricht gehoeren.
        ``_drive_worte``: der Auftrag ohne "aus meinem Drive", fuer Standard, Max und "als PDF".
        ``_drive_ziel``: Die Antwort soll danach in Drive landen (:func:`nachholen`).
    """
    agent._drive_block = agent._drive_worte = ""
    agent._drive_ziel = None
    agent._drive_netz = False
    agent._drive_namen = []
    agent._drive_rest = ""
    box, worte = agent.toolbox, str(getattr(agent, "_memory_words", "") or "")
    box.drive_gefragt = False
    box.drive_texte = {}
    if not worte or agent._plugin_turn or agent.secure_pro:
        return None
    from aquaticy.config import DRIVE_WO
    from aquaticy.keyvault import DRIVE_ERSATZ

    if DRIVE_ERSATZ in worte:
        box.stats.reset()
        return agent._datei_antwort_fertig(question, fragen.falscher_ort(DRIVE_WO, _englisch(
            agent, worte.replace(DRIVE_ERSATZ, ""))), stream)
    da = drive.verbunden(agent.settings)
    auftrag = fragen.erkennen(worte, da)
    if auftrag is None:
        return None
    from aquaticy.agent import Abgebrochen, AgentResult

    englisch = _englisch(agent, worte)
    box.stats.reset()
    try:
        if not getattr(box, "files_allowed", False):
            raise NUR_IM_CHAT
        if auftrag.art in ("hilfe", "trennen"):
            raise _Fertig(fragen.hilfe(da, DRIVE_WO, englisch))
        if not da:
            raise _Fertig(fragen.getrennt(DRIVE_WO, englisch))
        if auftrag.art == "verboten":
            raise _Fertig(fragen.verboten(englisch))
        # Ein Sprachmodell hilft hier weiter: Es liest die Datei und schlaegt eine neue vor.
        if auftrag.art == "aendern" and not _mit_werkzeug(agent):
            raise _Fertig(fragen.aendern(englisch))
        if auftrag.art == "nichts" and not _mit_werkzeug(agent):
            raise _Fertig("Okay, I won't save anything to your Drive." if englisch else
                          "Gut, ich speichere nichts in deinem Drive.")
        if auftrag.art == "nichts":
            return None
        if auftrag.art == "ueber":
            if _mit_werkzeug(agent):
                return None
            raise _Fertig(fragen.ueber(auftrag, da, englisch))
        with drive.offen(agent.settings) as d:
            _tun(agent, d, auftrag, worte, englisch, question)
    except _Fertig as fertig:
        if auftrag.danach and box.stats.files:  # "Hol X aus Drive und speichere ihn in Drive in Y"
            agent._drive_ziel = auftrag
        return agent._datei_antwort_fertig(question, str(fertig), stream)
    except (DateiFehler, OSError) as exc:
        return agent._datei_antwort_fertig(question, warum(exc, englisch), stream)
    except Abgebrochen:
        return agent._finish(AgentResult(answer="", stopped=True), question)
    if auftrag.danach:  # "... und speichere das in Drive": nach der Antwort (:func:`nachholen`)
        agent._drive_ziel = auftrag
    agent._drive_netz = fragen.will_ins_netz(worte)
    if (agent._drive_block or agent._drive_ziel is None) and not agent._drive_netz:
        # Ohne Block war es zu verwickelt fuer hier: Dann sieht das Sprachmodell selbst nach. Das
        # Netz bleibt in dieser Runde zu, die Antwort steht in Drive.
        agent._eigene = (*agent._eigene, "drive")
    return None


def _mit_werkzeug(agent: Any) -> bool:
    """Antwortet ein Sprachmodell, das selbst in Drive nachsehen kann?"""
    return bool(not agent._standard_model() and agent._model_can_use_tools())


def _tun(agent: Any, d: Drive, auftrag: fragen.Auftrag, worte: str, englisch: bool,
         question: str) -> None:
    box = agent.toolbox
    if auftrag.art == "speichern":
        _speichern_auftrag(agent, d, auftrag, worte, englisch, question)
        return
    box._emit("drive", action="sucht", detail=" ".join(auftrag.worte)[:80])
    ganz: Liste = agent._abbrechbar(d.liste)
    _gelesen(box)
    selbst = not _mit_werkzeug(agent)
    if auftrag.art == "platz":
        raise _Fertig(fragen.platz(ganz, englisch))
    if auftrag.art == "ordner":
        raise _Fertig(fragen.ordner_liste(ganz, englisch))
    if auftrag.art == "aendern":
        return  # Das Sprachmodell sieht selbst nach.

    def finde(alles: Liste) -> tuple[fragen.Auftrag, Liste, str, str, list[Eintrag]]:
        genau, liste, wo, fehlt = fragen.im_ordner(auftrag, alles)
        treffer = fragen.finden_je(genau, liste) or fragen.finden(genau, liste)
        return genau, liste, wo, fehlt, treffer

    genau, liste, wo, fehlt, treffer = finde(ganz)
    if not treffer or auftrag.zeit:  # Vielleicht ist sie erst eine Minute da.
        ganz = agent._abbrechbar(lambda: d.liste(frisch=True))
        genau, liste, wo, fehlt, treffer = finde(ganz)
    if fehlt and selbst:
        raise _Fertig(str(_kein_ordner(fehlt, ganz, englisch)))
    namen = bool(treffer) and fragen.nur_namen(genau, liste)
    art = genau.art
    if wo and not genau.worte and art == "lesen" and not fragen.will_inhalt(genau):
        art = "liste"  # "Zeig mir den Ordner Rechnungen": Er selbst ist gemeint.
    if art == "angaben":
        if treffer and all(fragen.nur_der_name(genau, e) for e in treffer):
            raise _Fertig(fragen.angaben(genau, treffer, englisch))
        art = "lesen"  # "Wie groß ist die Wohnung laut Mietvertrag?" steht in der Datei.
    if art == "liste":
        if namen or (selbst and not (treffer and genau.worte)):
            raise _Fertig(fragen.uebersicht(genau, liste, treffer, englisch, wo))
        if not selbst:
            return
        # "Gibt es im Mietvertrag in Drive eine Kaution?" fragt nach dem Inhalt (20.4.1).
    if not treffer and not selbst:
        return
    wahl = _welche(agent, genau, treffer, liste, englisch)
    bilder = [e for e in wahl if e.art == "bild"]
    if art == "holen" or (len(bilder) == len(wahl) and not _sieht_bilder(agent)):
        namen_neu = [f"**{agent._abbrechbar(lambda e=e: _in_den_chat(box, d, e))['name']}**"
                     for e in wahl]
        und = " and " if englisch else " und "
        alle = und.join([", ".join(namen_neu[:-1]), namen_neu[-1]]) if len(namen_neu) > 1 \
            else namen_neu[0]
        ein = len(namen_neu) == 1
        satz = (f"Here {'is' if ein else 'are'} {alle} from your Drive." if englisch else
                f"Hier {'ist' if ein else 'sind'} {alle} aus deinem Drive.")
        if art != "holen" and not fragen.nur_zeigen(genau):
            satz += (" I can't tell what is in it: For that I need a vision model." if englisch else
                     " Was darauf zu sehen ist, weiß ich nicht: Dafür brauche ich ein "
                     "Vision-Modell.")
        raise _Fertig(satz + _rest(len(treffer) - len(wahl), englisch))
    grenze = min(anhang.MAX_FILE_CHARS, agent.blob_limit())
    teile = [agent._abbrechbar(lambda e=e: block(agent, d, e, grenze)) for e in wahl]
    from aquaticy.injection import wrap_attachment

    agent._drive_block = wrap_attachment("\n\n".join(teile))
    agent._drive_namen = [e.name for e in wahl]
    agent._drive_rest = _rest(len(treffer) - len(wahl), englisch) if len(wahl) > 1 else ""
    # "Was steht in der Rechnung?" fragt nach der ganzen Datei, nicht nach dem Wort Rechnung.
    name = wahl[0].name if len(wahl) == 1 and (
        fragen.nur_der_name(genau, wahl[0]) or fragen.umwandeln(worte, wahl[0].name)) else ""
    vorn = fragen.ohne_ziel(worte) if auftrag.danach else worte
    if len(wahl) > 1 and all(any(fragen.nur_der_name(genau._replace(worte=(w,)), e) for e in wahl)
                             for w in genau.worte):
        agent._drive_worte = fragen.zu_allen(genau)
    else:
        agent._drive_worte = fragen.ohne_ordner(fragen.ohne_drive(vorn, name), wo)


def _rest(anzahl: int, englisch: bool) -> str:
    """Aquaticy nimmt hoechstens fuenf Dateien auf einmal -- und sagt, wenn es mehr gibt."""
    if anzahl <= 0:
        return ""
    return (f" {anzahl} more match. I take {MAX_DATEIEN} at a time, the newest first." if englisch
            else f" Es passen noch {anzahl} weitere. Ich nehme höchstens {MAX_DATEIEN} auf einmal, "
                 "die neuesten zuerst.")


def _sieht_bilder(agent: Any) -> bool:
    from aquaticy.config import OHNE_MODELL_IDS

    return str(agent.settings.effective_vision_model or "").strip() not in OHNE_MODELL_IDS


def _kein_ordner(name: str, liste: Liste, englisch: bool) -> str:
    da = ", ".join(list(liste.ordner.values())[:12])
    if englisch:
        return f"There is no folder “{name}” in your Drive." + (f" There are: {da}." if da else "")
    return f"Den Ordner „{name}“ gibt es in deinem Drive nicht." + (
        f" Dort gibt es: {da}." if da else "")


def mit_quelle(agent: Any, antwort: str) -> str:
    """Standard und Max sagen dazu, aus welcher Datei die Antwort stammt."""
    from aquaticy.weltsprachen import sprache_von

    fehlt = [n for n in getattr(agent, "_drive_namen", []) if n not in antwort]
    rest = str(getattr(agent, "_drive_rest", "") or "")
    if not antwort or not (fehlt or rest):
        return antwort
    if not fehlt:
        return f"{antwort}\n\n{rest.strip()}"
    englisch = _englisch(agent, str(agent._memory_words)) or sprache_von(antwort) == "en"
    namen = ", ".join(f"**{n}**" for n in fehlt)
    return f"{antwort}\n\n" + (f"From your Drive: {namen}" if englisch
                               else f"Aus deinem Drive: {namen}") + ("." + rest if rest else "")


def _welche(agent: Any, auftrag: fragen.Auftrag, treffer: list[Eintrag], liste: Liste,
            englisch: bool) -> list[Eintrag]:
    """Welche Datei ist gemeint? Passen mehrere, fragt Aquaticy nach. Es raet nie."""
    if not treffer:
        raise _Fertig(fragen.nichts(auftrag, liste, englisch))
    if auftrag.alle or fragen.finden_je(auftrag, liste) or fragen.mehrzahl(auftrag, treffer) or (
            1 < len(treffer) <= auftrag.anzahl):
        return treffer[:MAX_DATEIEN]
    if len(treffer) == 1 and fragen.sicher(auftrag, treffer[0]):
        return treffer
    antworten = fragen.auswahl(treffer[:6], englisch)
    frage = "Which file in your Drive do you mean?" if englisch else \
        "Welche Datei in deinem Drive meinst du?"
    gesagt = agent.toolbox.ask_user(frage, list(antworten))
    antwort = str(gesagt.get("answer") or "").strip() if isinstance(gesagt, dict) else ""
    if antwort in antworten:
        return [antworten[antwort]]
    if antwort:  # selbst getippt: "die vom Mai"
        noch = fragen.finden(fragen.suchauftrag(antwort), liste._replace(dateien=treffer)) or \
            fragen.finden(fragen.suchauftrag(antwort), liste)
        if len(noch) == 1:
            return noch
    kopf = ("Several files match. Tell me the name of the one you mean:" if englisch else
            "Das passt auf mehrere Dateien. Sag mir den Namen der richtigen:") \
        if len(treffer) > 1 else ("This sounds similar. If you mean it, tell me the name:"
                                  if englisch else "Ähnlich klingt diese. Meinst du sie, sag mir "
                                                   "den Namen:")
    raise _Fertig(kopf + "\n\n" + "\n".join(fragen.zeile(e, englisch) for e in treffer[:10]))


def _speichern_auftrag(agent: Any, d: Drive, auftrag: fragen.Auftrag, worte: str,
                       englisch: bool, question: str) -> None:
    """"Speichere das in Drive": die angehaengte Datei, die letzte Datei oder die letzte Antwort."""
    box = agent.toolbox
    if not auftrag.zeigt:  # "Schreib eine Kündigung und speichere sie in Drive"
        agent._drive_ziel, agent._drive_worte = auftrag, fragen.ohne_ziel(worte)
        return
    liste: Liste = agent._abbrechbar(d.liste)
    if fragen.verschieben(auftrag) and _liegt_nur_dort(box, auftrag, liste):
        raise _Fertig(fragen.verboten(englisch))
    if not liste.speichern:
        raise NUR_LESEN
    wunsch = _wunsch(fragen.ohne_drive(worte))
    if _schon_gespeichert(agent, wunsch, worte, liste):
        raise _Fertig("That is already in your Drive." if englisch else
                      "Das liegt schon in deinem Drive.")
    fertig = []
    for name in _was_speichern(agent, wunsch, worte, question, englisch)[:MAX_DATEIEN]:
        quelle = _im_chat(box, name)
        if quelle is not None:
            fertig.append(agent._abbrechbar(
                lambda q=quelle: ablegen(box, d, q[0], q[1], worte, liste)))
    if not fertig:
        raise DriveFehler("Diese Datei gibt es in diesem Chat nicht mehr.",
                          "This file is no longer in this chat.")
    raise _Fertig(gespeichert(fertig, d, englisch))


def _wunsch(auftrag: str) -> Any:
    """Format und Name, wenn sie genannt sind. Ohne Format bleibt ``ende`` leer."""
    from aquaticy.dateien import Wunsch

    wunsch = dateien.gewuenscht(auftrag)
    name = dateien.wunschname(auftrag)
    return wunsch if wunsch is not None or not name else Wunsch("", "", True, name)


def _liegt_nur_dort(box: Any, auftrag: fragen.Auftrag, liste: Liste) -> bool:
    """ "Verschiebe den Mietvertrag in Drive in den Ordner Wohnung": Er liegt schon in Drive."""
    genau = fragen.im_ordner(auftrag, liste)[0]
    if not genau.worte:
        return False
    hier = [Eintrag("", n, 0, "", "", 0, True) for n in (*box.angehaengt, *box.chat_files)]
    return bool(fragen.finden(genau, liste)) and not any(
        fragen.nur_der_name(genau, e) for e in hier)


def _letzte_antwort(agent: Any) -> str:
    return next((str(m.get("content") or "").strip() for m in reversed(agent.messages)
                 if m.get("role") == "assistant" and str(m.get("content") or "").strip()), "")


def _schon_gespeichert(agent: Any, wunsch: Any, worte: str, liste: Liste) -> bool:
    """Ging genau das schon in der letzten Antwort nach Drive?

    20.4.1: "... als Word", "... im Ordner Wohnung" oder ein neuer Name sind etwas anderes. Vorher
    hiess es auch dann, es liege schon dort.
    """
    letzte = _letzte_antwort(agent)
    if not letzte.startswith(SCHON_DORT) or getattr(agent.toolbox, "angehaengt", None):
        return False
    namen = re.findall(r"\*\*([^*\n]+)\*\*", letzte)
    war = re.search(r"im Ordner „([^“]*)“|in the folder “([^”]*)”", letzte)
    _, weg, fehlt = fragen.ordner_fuer(worte, liste)
    if fehlt or (weg and weg != ((war[1] or war[2]) if war else "")):
        return False
    return wunsch is None or (not wunsch.name and all(
        dateien.endung(n) in (wunsch.ende, *wunsch.mehr, "") for n in namen) and not wunsch.mehr)


def _was_speichern(agent: Any, wunsch: Any, worte: str, question: str, englisch: bool) -> list[str]:
    """Die Namen der Dateien im Chat, die nach Drive sollen. Fehlt eine, entsteht sie hier."""
    from aquaticy.dateien import Wunsch

    box = agent.toolbox
    if getattr(box, "angehaengt", None):
        return _angehaengt(agent, wunsch, question)
    if wunsch is None:
        letzte = [str(f.get("name")) for f in getattr(agent.last_result, "files", None) or []]
        if letzte:
            return letzte
        typ = fragen.typ_von(worte)  # "die PDF" von weiter oben
        alle = [n for n in box.chat_files if fragen.passt_zum_typ(n, typ)]
        if alle and (typ or fragen.sagt_datei(worte)):
            return alle[-1:]
    datei, text, frage = agent._daraus()
    if datei and wunsch is None:
        return [datei]
    if wunsch is not None and not wunsch.ende:  # nur ein neuer Name
        ende = dateien.endung(wunsch.name) or dateien.endung(datei) or "pdf"
        wunsch = replace(wunsch, ende=ende)
    if not datei and not text:
        raise DriveFehler("Was soll ich speichern? Häng eine Datei an, oder lass mich zuerst etwas "
                          "schreiben.", "What should I save? Attach a file or let me write "
                          "something first.")
    davor_war = fragen.erkennen(frage)
    if davor_war is not None and davor_war.art in ("liste", "ordner"):
        frage = "Files in Drive" if englisch else "Dateien in Drive"
    else:
        frage = fragen.ohne_drive(frage)  # Der Name soll sagen, worum es geht, nicht woher.
    # Ohne andere Angabe wird aus einer Antwort eine PDF.
    namen: list[str] = agent._dateien_aus(wunsch or Wunsch("pdf", "", True), text, frage, datei)[0]
    if not namen:
        raise DriveFehler("In meiner letzten Antwort steht nichts, was in so eine Datei passt.",
                          "There is nothing in my last answer for such a file.")
    return namen


def _angehaengt(agent: Any, wunsch: Any, question: str) -> list[str]:
    """Angehaengte Dateien, wie sie sind -- oder als PDF, wenn jemand das dazusagt."""
    box = agent.toolbox
    namen = list(box.angehaengt)
    if wunsch is None or not wunsch.ende or all(
            dateien.endung(n) == wunsch.ende for n in namen):
        return namen
    fertig: list[str] = []
    for datei in anhang.trennen(question)[1][:MAX_DATEIEN]:
        inhalt = anhang.umgewandelt(datei, wunsch.ende)
        if not inhalt.strip():
            raise agent._geht_nicht(datei.name, wunsch.ende)
        name = wunsch.name if wunsch.name and len(namen) == 1 else datei.name.rpartition(".")[0]
        neu = dateien.erstellen(dateien.mit_endung(name or datei.name, wunsch.ende), inhalt)
        fertig.append(str(box.put_file(neu.name, neu.daten, neu.quelle)["name"]))
    return fertig or namen


#: So beginnt die Antwort von :func:`gespeichert`.
SCHON_DORT = ("Gespeichert: **", "Saved: **")


def gespeichert(fertig: list[tuple[str, str]], d: Drive, englisch: bool) -> str:
    """"**Kündigung.pdf** liegt jetzt in deinem Drive.", mit einem Link dorthin."""
    from aquaticy.kontext import md_url

    namen = ", ".join(f"**{name}**" for name, _ in fertig)
    weg = fertig[0][1]
    ein = len(fertig) == 1
    link = md_url(d.ziel.adresse)
    if englisch:
        satz = (f"Saved: {namen} {'is' if ein else 'are'} now in your Drive"
                + (f", in the folder “{weg}”" if weg else "") + ".")
        return satz + (f" [Open Drive]({link})" if link else "")
    satz = (f"Gespeichert: {namen} {'liegt' if ein else 'liegen'} jetzt in deinem Drive"
            + (f", im Ordner „{weg}“" if weg else "") + ".")
    return satz + (f" [Drive öffnen]({link})" if link else "")


def _thema(agent: Any, worte: str) -> str:
    """Wonach die Datei heisst: "Zusammenfassung Mietvertrag", sonst der Auftrag selbst."""
    auftrag = fragen.ohne_drive(fragen.ohne_ziel(worte))
    namen = getattr(agent, "_drive_namen", None) or []
    if len(namen) != 1:
        return auftrag
    stamm = namen[0].rpartition(".")[0] or namen[0]
    if not re.search(r"zusammen|summar|kurz|short", auftrag, re.IGNORECASE):
        return stamm
    return f"{'Summary' if _englisch(agent, worte) else 'Zusammenfassung'} {stamm}"


def nachholen(agent: Any, result: Any, question: str) -> None:
    """Nach der Antwort: "... und speichere sie in Drive" (:func:`schritt` hat es vorgemerkt).

    Das Ergebnis steht am Ende der Antwort -- auch, wenn es nicht geklappt hat.
    """
    ziel, agent._drive_ziel = getattr(agent, "_drive_ziel", None), None
    box = agent.toolbox
    if (ziel is None or getattr(box, "drive_gefragt", False) or result.error or result.stopped
            or result.guarded or agent.stopped or not result.answer.strip()):
        return
    worte = str(getattr(agent, "_memory_words", "") or "")
    englisch = _englisch(agent, worte)
    text = result.answer.strip()
    try:
        namen = [str(f["name"]) for f in box.stats.files]
        if not namen and text.endswith("?") and len(text) < 600:
            return  # Aquaticy fragt noch nach.
        if not namen and (len(text) < 40 or dateien.ohne_inhalt(text)):
            # 20.4.1: Vorher bot Aquaticy seine eigene Absage als PDF zum Speichern an.
            raise DriveFehler("In deinem Drive habe ich darum nichts gespeichert.",
                              "So I saved nothing to your Drive.")
        name = dateien.wunschname(fragen.ohne_drive(fragen.ziel_teil(worte)))
        if not namen:
            neu = dateien.Wunsch("pdf", _thema(agent, worte), name=name)
            namen = agent._dateien_aus(neu, text)[0]
        with drive.offen(agent.settings) as d:
            fertig = [ablegen(box, d, quelle[0], quelle[1], fragen.ziel_teil(worte) or worte)
                      for name in namen[:MAX_DATEIEN]
                      if (quelle := _im_chat(box, name)) is not None]
            satz = gespeichert(fertig, d, englisch) if fertig else ""
    except (DateiFehler, OSError) as exc:
        satz = warum(exc, englisch)
    if satz:
        zusatz = f"\n\n{satz}"
        agent._emit("answer_chunk", text=zusatz)
        result.answer += zusatz
        if agent.messages and agent.messages[-1].get("role") == "assistant":
            agent.messages[-1]["content"] = f"{agent.messages[-1].get('content') or ''}{zusatz}"

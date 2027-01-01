"""Aquaticy Maps im Chat (21.2.0): Antworten ohne Modell, Werkzeuge fuer Sprachmodelle, die Karte.

Klare Fragen ("Wann fährt am Berlin Hbf ein Zug nach Hamburg?") beantwortet :func:`schritt` selbst,
mit jedem Modell gleich. Sonst fragt das Sprachmodell mit den Werkzeugen in ``SCHEMAS``. In beiden
Faellen liegt danach die Karte unter der Antwort (``kind: "karte"``), mit dem Knopf zur Website.
Darin steht nie eine Adresse, nur Start und Ziel: Welche Website es ist, sagt allein das Add-on.

Hilft Maps nicht weiter, gibt es hier keine Antwort. Dann sucht Aquaticy wie sonst im Internet.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode

from aquaticy import maps
from aquaticy import maps_fragen as fragen
from aquaticy.maps import MapsFehler, liste
from aquaticy.maps_fragen import Wunsch

WERKZEUGE = ("maps_route", "maps_departures")
#: So viele Zuege oder Verbindungen nennt eine Antwort.
ZEIGEN = 5

PROMPT = """

Aquaticy Maps ist verbunden (Karte, Wege, Fahrplaene, ohne Anmeldung):
- `maps_departures(station, to, time)` -- wann an einem Bahnhof oder einer Haltestelle Zuege, \
Busse und Bahnen fahren, mit Gleis und Verspaetung.
- `maps_route(from, to, mode)` -- Weg, Dauer und Entfernung mit dem Auto, dem Rad, zu Fuss oder \
mit Bahn und Bus.
Nimm sie IMMER zuerst, wenn es um Zuege, Busse, Fahrzeiten oder den Weg von A nach B geht. Erst \
wenn sie nichts finden, such im Internet. Die Karte und der Knopf "In Aquaticy Maps öffnen" stehen \
danach von selbst unter deiner Antwort: Setz keinen Link und beschreib die Karte nicht. Rate nie \
eine Uhrzeit.
"""


def _schema(name: str, text: str, felder: dict[str, dict[str, Any]], noetig: list[str]
            ) -> dict[str, Any]:
    return {"type": "function", "function": {"name": name, "description": text, "parameters": {
        "type": "object", "properties": felder, "required": noetig}}}


def _text(beschreibung: str, **mehr: Any) -> dict[str, Any]:
    return {"type": "string", "description": beschreibung, **mehr}


_ZEIT = _text("Wann, in deutscher Zeit, zum Beispiel 2027-01-31T14:30. Leer: jetzt.")
SCHEMAS: tuple[dict[str, Any], ...] = (
    _schema("maps_departures",
            "Abfahrten an einem Bahnhof oder einer Haltestelle: Zuege, S-Bahn, U-Bahn, Tram, Bus. "
            "Mit Gleis, Verspaetung und Ausfaellen, soweit bekannt.",
            {"station": _text("Bahnhof oder Haltestelle, zum Beispiel 'Berlin Hbf'."),
             "to": _text("Wohin, zum Beispiel 'Hamburg'. Leer: alle Richtungen."),
             "time": _ZEIT}, ["station"]),
    _schema("maps_route",
            "Weg von A nach B mit Dauer und Entfernung, samt Sperrungen und Baustellen. Mit "
            "mode=bahn die Verbindungen mit Bahn und Bus.",
            {"from": _text("Start: Ort, Adresse oder Bahnhof."),
             "to": _text("Ziel: Ort, Adresse oder Bahnhof."),
             "mode": _text("auto, rad, fuss oder bahn.", enum=list(maps.ARTEN)),
             "time": _ZEIT}, ["from", "to", "mode"]),
)


# -- Aus der Antwort von Maps das Wichtige nehmen ------------------------------------------------

def _wort(wert: Any, laenge: int = 90) -> str:
    """Ein Name von aussen: eine Zeile, ohne Zeichen, die im Chat etwas bedeuten."""
    text = "".join(z if z.isprintable() else " " for z in str(wert or ""))
    return " ".join(re.sub(r"[\[\]<>*_`|\\#]", " ", text).split())[:laenge]


def _namen(wert: Any) -> str:
    return ", ".join(_wort(x, 40) for x in wert[:3]) if isinstance(wert, list) else _wort(wert)


def _wann(wert: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(wert))
    except ValueError:
        return None


def _zahl(wert: Any) -> int:
    return int(wert) if isinstance(wert, (int, float)) and abs(wert) < 1e9 else 0


def _objekt(wert: Any) -> dict[str, Any]:
    return wert if isinstance(wert, dict) else {}


def _uhr(wert: Any) -> str:
    zeit = _wann(wert)
    return zeit.strftime("%H:%M") if zeit else ""


def _zug(z: dict[str, Any]) -> dict[str, Any]:
    an = _objekt(z.get("ankunft"))
    plan = z.get("plan") or z.get("zeit")
    zeit = _wann(plan)
    return {"zug": _wort(z.get("zug"), 40), "art": _wort(z.get("art"), 20), "ab": _uhr(plan),
            "tag": zeit.date().isoformat() if zeit else "",
            "verspaetung": _zahl(z["verspaetung"]) if z.get("verspaetung") is not None else None,
            "gleis": _wort(z.get("gleis"), 12), "gleis_neu": bool(z.get("gleis_neu")),
            "ziel": _wort(z.get("ziel") or z.get("von")), "an": _uhr(an.get("plan")),
            "halt": _wort(z.get("halt")) if an else "",
            "faellt_aus": bool(z.get("faellt_aus") or z.get("haelt_nicht"))}


def _teil(t: dict[str, Any]) -> dict[str, Any]:
    von, nach = _objekt(t.get("von")), _objekt(t.get("nach"))
    if t.get("art") == "fuss":
        return {"zu_fuss_minuten": max(1, round(_zahl(t.get("dauer")) / 60)),
                "nach": _wort(nach.get("name"))}
    return {"zug": _wort(t.get("zug"), 40), "richtung": _wort(t.get("richtung")),
            "von": _wort(von.get("name")), "ab": _uhr(von.get("plan") or von.get("zeit")),
            "gleis": _wort(von.get("gleis"), 12), "verspaetung": von.get("verspaetung") and _zahl(
                von.get("verspaetung")),
            "nach": _wort(nach.get("name")), "an": _uhr(nach.get("plan") or nach.get("zeit")),
            "faellt_aus": bool(t.get("faellt_aus"))}


def _reise(r: dict[str, Any]) -> dict[str, Any]:
    ab = _wann(r.get("ab"))
    return {"ab": _uhr(r.get("ab")), "tag": ab.date().isoformat() if ab else "",
            "an": _uhr(r.get("an")), "dauer_minuten": round(_zahl(r.get("dauer")) / 60),
            "umstiege": _zahl(r.get("umstiege")),
            "faellt_aus": bool(r.get("faellt_aus")), "anschluss_weg": bool(r.get("anschluss_weg")),
            "teile": [_teil(t) for t in liste(r, "teile")[:14]]}


def _punkt(ort: dict[str, Any], sonst: str) -> str:
    """Ein Ort fuer den Link: "52.525000,13.369000,Berlin Hbf", ohne Stelle nur der Name."""
    name = _wort(ort.get("name")) or sonst
    try:
        breite, laenge = float(ort["lat"]), float(ort["lon"])
    except (KeyError, TypeError, ValueError):
        return name
    return f"{breite:.6f},{laenge:.6f},{name}"


def _hash(**felder: str) -> str:
    return urlencode({k: v for k, v in felder.items() if v}, quote_via=quote)


def _karte(box: Any, titel: str, zeile: str, karte: str, seite: str) -> str:
    """Legt die Karte unter die Antwort. Returns: der Link zur Website, wenn es hier keine gibt."""
    eintrag = {"kind": "karte", "title": titel[:200], "caption": zeile[:200],
               "karte": karte[:900], "seite": seite[:900]}
    if eintrag not in box.stats.visuals:
        box.stats.visuals.append(eintrag)
    return "" if getattr(box, "files_allowed", False) else ziel(box.settings, eintrag)


def ziel(settings: Any, eintrag: dict[str, Any]) -> str:
    """Die Adresse hinter dem Knopf -- mit der Website aus dem Add-on, nie aus dem Verlauf."""
    felder = parse_qsl(str(eintrag.get("seite") or ""), max_num_fields=12)
    return maps.link(maps.adresse(settings), **dict(felder))


# -- Die beiden Werkzeuge ------------------------------------------------------------------------

def _passend(zuege: list[dict[str, Any]], arten: tuple[str, ...], linie: str
             ) -> list[dict[str, Any]]:
    if linie:
        return [z for z in zuege if re.sub(r"^(?:Bus|STR|Tram|Linie)?\s*|\s", "", z["zug"],
                                           flags=re.I).upper() == linie]
    return [z for z in zuege if not arten or z["art"] in arten or (
        "bus" in arten and z["art"] == "fernbus")]


def _tafel(box: Any, m: maps.Maps, w: Wunsch) -> dict[str, Any]:
    nur_zug = all(a in fragen.ZUEGE for a in w.arten)
    if w.nach and (w.ankunft or not nur_zug):
        return _bahn(box, m, w)
    d = m.abfahrten(w.von, w.nach, w.zeit, w.ankunft, list(w.arten) if nur_zug else None)
    zuege = _passend([_zug(z) for z in liste(d, "zuege")[:40]], w.arten, w.linie)
    bahnhof = _objekt(d.get("bahnhof"))
    if not zuege and w.nach:
        v = _objekt(d.get("verbindungen"))
        return _bahn(box, m, w, v) if liste(v, "reisen") else _bahn(box, m, w)
    if not zuege:
        raise MapsFehler("Dafür finde ich keine Abfahrten.", "I can't find departures for this.",
                         "ort")
    name = _wort(bahnhof.get("name")) or w.von
    ort = _punkt(bahnhof, w.von)
    erster = next((z for z in zuege if not z["faellt_aus"]), zuege[0])
    link = _karte(
        box, f"{name} → {w.nach}" if w.nach else name,
        " · ".join(x for x in (erster["zug"], _echt(erster) if erster["ab"] else "") if x),
        _hash(von=ort, nach=w.nach, art="bahn", zeit=w.zeit) if w.nach else _hash(ort=ort),
        _hash(abfahrten=ort, nach=w.nach))
    ergebnis = {"was": "ankuenfte" if w.ankunft else "abfahrten", "bahnhof": name, "nach": w.nach,
                "zuege": zuege[:ZEIGEN + 1], "echtzeit": bool(d.get("echtzeit")),
                "quelle": _wort(d.get("quelle"), 60)}
    return ergebnis | ({"link": link} if link else {})


def _bahn(box: Any, m: maps.Maps, w: Wunsch, d: dict[str, Any] | None = None) -> dict[str, Any]:
    if d is None:
        d = m.verbindungen(w.von, w.nach, w.zeit, w.ankunft, list(w.arten) or None)
        if not liste(d, "reisen") and w.arten:
            d = m.verbindungen(w.von, w.nach, w.zeit, w.ankunft)
    reisen = [r for r in (_reise(r) for r in liste(d, "reisen")[:ZEIGEN]) if r["ab"] and r["teile"]]
    if not reisen:
        raise MapsFehler("Dafür finde ich keine Verbindung.", "I can't find a connection for this.",
                         "ort")
    orte = [*liste(d, "orte"), {}, {}]
    von, nach = _wort(orte[0].get("name")) or w.von, _wort(orte[1].get("name")) or w.nach
    felder = _hash(von=_punkt(orte[0], w.von), nach=_punkt(orte[1], w.nach), art="bahn",
                   zeit=w.zeit if not w.ankunft else "")
    link = _karte(box, f"{von} → {nach}", f"{reisen[0]['ab']} – {reisen[0]['an']}", felder, felder)
    return {"was": "verbindungen", "von": von, "nach": nach, "reisen": reisen,
            "quelle": ", ".join(_wort(q, 40) for q in (d.get("quellen") or [])[:4]),
            **({"link": link} if link else {})}


def _weg(box: Any, m: maps.Maps, w: Wunsch, englisch: bool) -> dict[str, Any]:
    d = m.weg(w.von, w.nach, w.wie)
    orte, wege = liste(d, "orte"), liste(d, "wege")
    von, nach = _wort(orte[0].get("name")) or w.von, _wort(orte[-1].get("name")) or w.nach
    sauber: list[dict[str, Any]] = [
        {"dauer": dauer(_zahl(g.get("dauer")), englisch),
         "km": strecke(_zahl(g.get("meter")), englisch), "ueber": _namen(g.get("ueber"))}
        for g in wege[:3]]
    felder = _hash(von=_punkt(orte[0], w.von), nach=_punkt(orte[-1], w.nach), art=w.wie)
    link = _karte(box, f"{von} → {nach}", " · ".join(
        (ARTEN[w.wie][englisch], str(sauber[0]["dauer"]), str(sauber[0]["km"]))), felder, felder)
    return {"was": "weg", "von": von, "nach": nach, "art": w.wie, "wege": sauber,
            "hinweise": [_wort(h, 300) for h in (d.get("hinweise") or [])[:4]],
            "sperrungen": [" – ".join(x for x in (_wort(s.get("titel"), 120),
                                                  _wort(s.get("richtung"), 80)) if x)
                           for s in liste(wege[0], "sperrungen")[:20]],
            "quelle": ", ".join(_wort(q, 40) for q in (d.get("quellen") or [])[:4]),
            **({"link": link} if link else {})}


ARTEN = {"auto": ("Mit dem Auto", "By car"), "rad": ("Mit dem Rad", "By bike"),
         "fuss": ("Zu Fuß", "On foot"), "bahn": ("Mit Bahn und Bus", "By train and bus")}


def _lang(kurz: str) -> str:
    """ "2 Std. 13 Min." im Satz: "2 Stunden 13 Minuten"."""
    for wort, eins, viele in (("Std.", "Stunde", "Stunden"), ("Min.", "Minute", "Minuten"),
                              ("hr", "hour", "hours"), ("min", "minute", "minutes")):
        kurz = re.sub(rf"\b1 {re.escape(wort)}(?= |$)", f"1 {eins}", kurz)
        kurz = re.sub(rf"(\d) {re.escape(wort)}(?= |$)", rf"\1 {viele}", kurz)
    return kurz


def dauer(sekunden: int, englisch: bool = False) -> str:
    minuten = max(1, round(sekunden / 60))
    stunden, rest = divmod(minuten, 60)
    if stunden >= 24:
        return f"{round(minuten / 60)} {'hours' if englisch else 'Stunden'}"
    teile = [f"{stunden} {'hr' if englisch else 'Std.'}"] if stunden else []
    return " ".join([*teile, *([f"{rest} {'min' if englisch else 'Min.'}"] if rest else [])])


def strecke(meter: int, englisch: bool = False) -> str:
    if meter < 1000:
        return f"{round(meter, -1)} m"
    km = f"{meter / 1000:.1f}" if meter < 20_000 else str(round(meter / 1000))
    return (km if englisch else km.replace(".", ",")) + " km"


def werkzeug(box: Any, name: str, a: dict[str, Any]) -> dict[str, Any]:
    """``maps_departures`` und ``maps_route``. Auch :func:`schritt` geht hier durch."""
    englisch = str(a.get("lang") or getattr(box, "answer_language", "") or "").startswith("en")

    def feld(*namen: str) -> str:
        return next((" ".join(str(a[n]).split())[:200] for n in namen if a.get(n)), "")

    zeit = feld("time")
    if zeit and _wann(zeit) is None:
        return {"error": "time braucht die Form 2027-01-31T14:30."}
    arten = tuple(x for x in (a.get("kinds") or ()) if isinstance(x, str))
    w = Wunsch("tafel", feld("station", "from"), feld("to"), "bahn", zeit,
               a.get("arrive") is True, arten, feld("line"))
    if name == "maps_route":
        wie = feld("mode") or "auto"
        if wie not in maps.ARTEN:
            return {"error": "mode ist auto, rad, fuss oder bahn."}
        w = Wunsch("bahn" if wie == "bahn" else "weg", w.von, w.nach, wie, zeit, w.ankunft, arten)
    if not w.von or (name == "maps_route" and not w.nach):
        return {"error": "Start und Ziel fehlen." if name == "maps_route" else
                         "Der Bahnhof oder die Haltestelle fehlt."}
    box._emit("maps", action=w.was, detail=(f"{w.von} → {w.nach}" if w.nach else w.von)[:120])
    try:
        with maps.offen(box.settings, englisch) as m:
            if w.was == "weg":
                return _weg(box, m, w, englisch)
            return (_tafel if w.was == "tafel" else _bahn)(box, m, w)
    except MapsFehler as exc:
        return {"error": exc.satz(englisch), "rat": "Such die Angabe jetzt im Internet."}


# -- Der Satz dazu --------------------------------------------------------------------------------

_TAGE = (("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"),
         ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"))
_MONATE = (("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
            "Oktober", "November", "Dezember"),
           ("January", "February", "March", "April", "May", "June", "July", "August", "September",
            "October", "November", "December"))
_FAHRZEUG = {"bus": ("Der nächste Bus", "The next bus"),
             "fernbus": ("Der nächste Bus", "The next bus"),
             "sbahn": ("Die nächste S-Bahn", "The next S-Bahn"),
             "ubahn": ("Die nächste U-Bahn", "The next underground"),
             "tram": ("Die nächste Straßenbahn", "The next tram"),
             "faehre": ("Die nächste Fähre", "The next ferry")}


def _tag(tag: str, heute: datetime, englisch: bool) -> str:
    """ "" fuer heute, sonst "morgen" oder "am Samstag, 6. Februar,"."""
    zeit = _wann(tag)
    abstand = (zeit.date() - heute.date()).days if zeit else 0
    if not zeit or abstand == 0:
        return ""
    if abstand == 1:
        return "tomorrow " if englisch else "morgen "
    wtag, monat = _TAGE[englisch][zeit.weekday()], _MONATE[englisch][zeit.month - 1]
    return (f"on {wtag}, {zeit.day} {monat}, " if englisch
            else f"am {wtag}, {zeit.day}. {monat}, ")


def _lage(z: dict[str, Any], englisch: bool) -> str:
    if z["faellt_aus"]:
        return "cancelled" if englisch else "fällt aus"
    spaet = z.get("verspaetung")
    if spaet is None:
        return ""
    return f"+{spaet} min" if spaet > 0 else "on time" if englisch else "pünktlich"


def _echt(z: dict[str, Any]) -> str:
    """Wann er wirklich faehrt: geplante Zeit und Verspaetung."""
    if not z["ab"] or (z.get("verspaetung") or 0) <= 0:
        return str(z["ab"])
    return (datetime.strptime(z["ab"], "%H:%M") + timedelta(minutes=z["verspaetung"])
            ).strftime("%H:%M")


def _gleis(z: dict[str, Any], englisch: bool) -> str:
    return f"{'platform' if englisch else 'Gleis'} {z['gleis']}" if z.get("gleis") else ""


def text(e: dict[str, Any], heute: datetime, englisch: bool = False) -> str:
    """Das Ergebnis eines Werkzeugs als fertige Antwort."""
    satz = {"weg": _weg_text, "verbindungen": _bahn_text}.get(e["was"], _tafel_text)
    zeilen = satz(e, heute, englisch)
    if e.get("link"):
        zeilen.append(("Open in Aquaticy Maps: " if englisch else "In Aquaticy Maps öffnen: ")
                      + e["link"])
    return "\n\n".join(z for z in zeilen if z)


def _tafel_text(e: dict[str, Any], heute: datetime, en: bool) -> list[str]:
    zuege = e["zuege"]
    z = next((z for z in zuege if not z["faellt_aus"]), zuege[0])
    an = e["was"] == "ankuenfte"
    wer = _FAHRZEUG.get(z["art"], ("Der nächste Zug", "The next train"))[en]
    lage, gleis, tag = _lage(z, en), _gleis(z, en), _tag(z["tag"], heute, en)
    uhr = _echt(z)
    if uhr != z["ab"]:
        lage = f"{'planned' if en else 'geplant'} {z['ab']}, {lage}"
    if en:
        erst = (f"{wer} {'arrives at' if an else 'from'} **{e['bahnhof']}**"
                + (f" to **{e['nach']}**" if e["nach"] else "")
                + ("" if an else " leaves") + f" {tag}at **{uhr}**: **{z['zug']}**"
                + (f", {gleis}" if gleis else "")
                + (f", {'from' if an else 'towards'} {z['ziel']}" if z["ziel"] else "")
                + (f". It gets to {z['halt'] or e['nach']} at {z['an']}" if z["an"] else "")
                + (f" ({lage})" if lage else "") + ".")
    else:
        erst = (f"{wer} {'kommt in' if an else 'von'} **{e['bahnhof']}**"
                + (f" nach **{e['nach']}**" if e["nach"] else "")
                + ("" if an else " fährt") + f" {tag}um **{uhr} Uhr**"
                + (" an" if an else "") + f": **{z['zug']}**" + (f", {gleis}" if gleis else "")
                + (f", {'aus' if an else 'Richtung'} {z['ziel']}" if z["ziel"] else "")
                + (f". Ankunft in {z['halt'] or e['nach']} um {z['an']} Uhr" if z["an"] else "")
                + (f" ({lage})" if lage else "") + ".")
    mit_an, mit_lage = any(z["an"] for z in zuege), any(_lage(z, en) for z in zuege)
    kopf = (["Time", "Line", "From" if an else "To", "Platform"] if en else
            ["Zeit", "Linie", "Aus" if an else "Richtung", "Gleis"])
    kopf += (["Arrival"] if en else ["Ankunft"]) if mit_an else []
    kopf += (["Status"] if en else ["Lage"]) if mit_lage else []
    reihen = [[z["ab"], z["zug"], z["ziel"], z["gleis"] + (" (neu)" if z["gleis_neu"] and not en
                                                           else " (new)" if z["gleis_neu"] else "")]
              + ([z["an"]] if mit_an else []) + ([_lage(z, en)] if mit_lage else [])
              for z in zuege]
    return [erst, _tabelle(kopf, reihen) if len(zuege) > 1 else "", _stand(e, heute, en)]


def _tabelle(kopf: list[str], reihen: list[list[str]]) -> str:
    return "\n".join("| " + " | ".join(r) + " |" for r in (kopf, ["---"] * len(kopf), *reihen))


def _stand(e: dict[str, Any], heute: datetime, en: bool) -> str:
    quelle, uhr = e.get("quelle") or "Aquaticy Maps", heute.strftime("%H:%M")
    if e.get("echtzeit"):
        return (f"Live data from {quelle}, as of {uhr}." if en
                else f"Echte Zeiten von {quelle}, Stand {uhr} Uhr.")
    return (f"Timetable from {quelle}, without live delays." if en
            else f"Fahrplan von {quelle}, ohne Verspätungen.")


def _bahn_text(e: dict[str, Any], heute: datetime, en: bool) -> list[str]:
    reisen = e["reisen"]
    r = next((r for r in reisen if not r["faellt_aus"] and not r["anschluss_weg"]), reisen[0])
    tag, lang = _tag(r["tag"], heute, en), _lang(dauer(r["dauer_minuten"] * 60, en))
    um = r["umstiege"]
    if en:
        wechsel = "without changing" if not um else f"with {um} change{'s' if um > 1 else ''}"
        erst = (f"From **{e['von']}** to **{e['nach']}** it takes about **{lang}** by public "
                f"transport. The next connection leaves {tag}at **{r['ab']}** and arrives at "
                f"**{r['an']}**, {wechsel}:")
    else:
        erst = (f"Von **{e['von']}** nach **{e['nach']}** brauchst du mit Bahn und Bus etwa "
                f"**{lang}**. Die nächste Verbindung fährt {tag}um **{r['ab']} Uhr** ab und ist um "
                f"**{r['an']} Uhr** da, {'ohne Umsteigen' if not um else f'{um}× umsteigen'}:")
    schritte = []
    for t in r["teile"]:
        if "zu_fuss_minuten" in t:
            schritte.append(f"- {t['zu_fuss_minuten']} min on foot to {t['nach']}" if en else
                            f"- {t['zu_fuss_minuten']} Min. zu Fuß bis {t['nach']}")
            continue
        mehr = [x for x in (_gleis(t, en), _lage(t, en)) if x]
        schritte.append(f"- **{t['ab']}** {t['von']}: **{t['zug']}**"
                        + (f" ({', '.join(mehr)})" if mehr else "")
                        + (f" to {t['nach']}, arrives {t['an']}" if en else
                           f" bis {t['nach']}, an {t['an']}"))
    andere = [a for a in reisen if a is not r][:3]
    spaeter = ", ".join(f"{a['ab']}–{a['an']}" for a in andere)
    return [erst, "\n".join(schritte),
            (("Other connections: " if en else "Andere Verbindungen: ") + spaeter + ".")
            if spaeter else "",
            ("Data: " if en else "Daten: ") + (e.get("quelle") or "Aquaticy Maps") + "."]


_MIT = {"auto": ("mit dem Auto", "by car"), "rad": ("mit dem Rad", "by bike"),
        "fuss": ("zu Fuß", "on foot")}


def _weg_text(e: dict[str, Any], heute: datetime, en: bool) -> list[str]:
    g, mit = e["wege"][0], _MIT[e["art"]][en]
    ueber = (f", {'via' if en else 'über'} {g['ueber']}") if g["ueber"] else ""
    erst = (f"From **{e['von']}** to **{e['nach']}** it takes about **{_lang(g['dauer'])}** {mit}. "
            f"That's {g['km']}{ueber}." if en else
            f"Von **{e['von']}** nach **{e['nach']}** brauchst du {mit} etwa "
            f"**{_lang(g['dauer'])}**. "
            f"Das sind {g['km']}{ueber}.")
    andere = "; ".join(f"{a['dauer']}, {a['km']}" + (
        f" ({'via' if en else 'über'} {a['ueber']})" if a["ueber"] else "") for a in e["wege"][1:])
    sperren = e["sperrungen"]
    rest = len(sperren) - 3
    return [erst, " ".join(h if h.endswith((".", "!", "?")) else h + "." for h in e["hinweise"]),
            (("Other ways: " if en else "Andere Wege: ") + andere + ".") if andere else "",
            "\n".join([("Roadworks and closures on the way:" if en else
                        "Baustellen und Sperrungen am Weg:"), *(f"- {s}" for s in sperren[:3]),
                       *([f"- {'and' if en else 'und'} {rest} {'more' if en else 'weitere'}"]
                         if rest > 0 else [])]) if sperren else "",
            ("Map: " if en else "Karte: ") + (e.get("quelle") or "© OpenStreetMap") + "."]


# -- Der erste Blick auf jede Nachricht ----------------------------------------------------------

def _aufruf(w: Wunsch) -> tuple[str, dict[str, Any]]:
    mehr = {"time": w.zeit, "arrive": w.ankunft, "kinds": list(w.arten), "line": w.linie}
    if w.was == "tafel":
        name, a = "maps_departures", {"station": w.von, "to": w.nach, **mehr}
    else:
        name, a = "maps_route", {"from": w.von, "to": w.nach, "mode": w.wie, **mehr}
    return name, {k: v for k, v in a.items() if v}


def schritt(agent: Any, question: str, stream: bool) -> Any:
    """Die fertige Antwort auf eine klare Frage nach Zug, Bus oder Weg -- sonst None."""
    from aquaticy import zeit
    from aquaticy.agent import Abgebrochen, AgentResult
    from aquaticy.anhang import trennen
    from aquaticy.drive_chat import _englisch

    box = agent.toolbox
    if (getattr(agent, "_plugin_turn", None) or agent._drive_block
            or agent._datei_wunsch is not None or agent._bild_wunsch is not None
            or trennen(question)[1]):
        return None
    worte = str(getattr(agent, "_memory_words", "") or "")
    jetzt = zeit.jetzt()
    w = fragen.erkennen(worte, jetzt)
    if w is None or not agent._maps_an():
        return None
    englisch = _englisch(agent, worte)
    if not w.von:
        if not agent._standard_model():
            return None  # Das Sprachmodell kennt das Gespraech und fragt sonst nach.
        from aquaticy.addons import rights_of

        if rights_of(agent.settings, "maps")["ort"] == "ja":
            w = replace(w, von=agent._wohnort())
        if not w.von:
            box.stats.reset()
            return agent._datei_antwort_fertig(question, (
                "Where do you start? Write it like this: " if englisch else
                "Von wo aus? Schreib es zum Beispiel so: ") + _beispiel(w, englisch), stream)
    name, argumente = _aufruf(w)
    argumente["lang"] = "en" if englisch else "de"
    gate = getattr(box, "gate", None)
    if gate is not None and gate(name, dict(argumente)) is not None:
        return None
    box.stats.reset()
    try:
        ergebnis = agent._abbrechbar(lambda: box.call(name, argumente))
    except Abgebrochen:
        return agent._finish(AgentResult(answer="", stopped=True), question)
    if not isinstance(ergebnis, dict) or ergebnis.get("error") or "was" not in ergebnis:
        box.stats.reset()
        agent._emit("note", text="Aquaticy Maps hilft hier nicht weiter. Ich suche anders.",
                    text_en="Aquaticy Maps can't help here. I'll look elsewhere.")
        return None
    return agent._datei_antwort_fertig(question, text(ergebnis, jetzt, englisch), stream)


def _beispiel(w: Wunsch, englisch: bool) -> str:
    if w.wie == "bahn":
        return (f"Train from Berlin to {w.nach}" if englisch else f"Zug von Berlin nach {w.nach}")
    mit = _MIT[w.wie][englisch]
    return (f"Route from Berlin to {w.nach} {mit}" if englisch
            else f"Route von Berlin nach {w.nach} {mit}")

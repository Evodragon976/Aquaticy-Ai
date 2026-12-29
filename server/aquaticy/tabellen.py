"""Fragen an eine Tabelle ohne Sprachmodell: sortieren, groesster Wert, Summe, zaehlen (20.4.1).

"Wer hat den höchsten Betrag?" zeigte vorher nur die Kopfzeile, und "Sortiere nach Betrag" ordnete
ganze Zeilen nach dem Alphabet, mit der Kopfzeile am Ende. Passt hier nichts, sucht
``anhang.suchen`` wie bei jeder anderen Datei.
"""

from __future__ import annotations

import re

from aquaticy import anhang
from aquaticy.office_schreiben import _betrag, _hat_kopf, _mit_komma

Reihen = list[list[str]]

_SORTIEREN = re.compile(r"\b(?:sortier\w*|ordne|sort|order)\b")
_ABWAERTS = re.compile(
    r"\b(?:absteigend|rueckwaerts|umgekehrt|descending|reverse|z\s*-\s*a)\b|"
    r"\b(?:groesste\w*|hoechste\w*|meiste\w*|teuerste\w*|neueste\w*|largest|highest|newest)\s+"
    r"(?:zuerst|first|oben)\b")
_GROSS = re.compile(r"\b(?:hoechste\w*|groesste\w*|meiste[nrs]?|teuerste\w*|laengste\w*|"
                    r"aelteste\w*|schwerste\w*|maximum|maximal\w*|highest|largest|biggest|most|"
                    r"longest|oldest)\b|\bam\s+(?:teuersten|hoechsten|groessten|meisten|laengsten|"
                    r"aeltesten)\b")
_KLEIN = re.compile(r"\b(?:niedrigste\w*|kleinste\w*|wenigste\w*|guenstigste\w*|billigste\w*|"
                    r"kuerzeste\w*|juengste\w*|minimum|minimal\w*|lowest|smallest|least|cheapest|"
                    r"shortest|youngest)\b")
_SUMME = re.compile(r"\b(?:summe|summiere|gesamt\w*|insgesamt|addiere?|total|sum|altogether)\b|"
                    r"\balles?\s+zusammen\b|\bzusammen\s*\?")
_MITTEL = re.compile(r"\b(?:durchschnitt\w*|mittelwert|im\s+schnitt|average|mean)\b")
_WIE_VIELE = re.compile(r"\b(?:wie\s*viele|how\s+many|anzahl|zaehle?)\b")
#: Zu diesen Fragen gehoert eine bestimmte Spalte, auch wenn sie niemand nennt.
_GELD = re.compile(r"betrag|preis|kosten|summe|umsatz|gehalt|euro|eur\b|€|price|amount|cost|total|"
                   r"salary")
_GELDFRAGE = re.compile(r"\b(?:teuer\w*|guenstig\w*|billig\w*|kost\w*|preis\w*|geld|expensive|"
                        r"cheap\w*)")
_ALTER = re.compile(r"\b(?:aelteste\w*|juengste\w*|aeltesten|oldest|youngest)\b")


def _wert(zelle: str, komma: bool) -> float | None:
    fund = _betrag(zelle, komma)
    if fund is None:
        return None
    return float(fund[0]) * (100 if fund[1] == 6 else 1)  # Prozente als Prozente


def _tag(zelle: str) -> tuple[int, int, int] | None:
    treffer = re.fullmatch(r"\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s*", zelle)
    if treffer:
        return int(treffer[3]), int(treffer[2]), int(treffer[1])
    treffer = re.fullmatch(r"\s*(\d{4})-(\d{2})-(\d{2})\s*", zelle)
    return (int(treffer[1]), int(treffer[2]), int(treffer[3])) if treffer else None


def _zahlspalten(zeilen: Reihen, breite: int, komma: bool) -> list[int]:
    fertig = []
    for nr in range(breite):
        texte = [z[nr] for z in zeilen if nr < len(z) and z[nr].strip()]
        zahlen = sum(_wert(t, komma) is not None for t in texte)
        if zahlen and zahlen >= 0.8 * len(texte):
            fertig.append(nr)
    return fertig


def _spalte(worte: list[str], kopf: list[str]) -> int:
    """Die Spalte, von der die Frage spricht. -1: keine."""
    beste, wo = 0, -1
    for nr, name in enumerate(kopf):
        teile = set(anhang._worte(name))
        punkte = sum(anhang._steckt(w, teile, name) for w in worte)
        if punkte > beste:
            beste, wo = punkte, nr
    return wo


def _schoen(wert: float, muster: list[str], komma: bool, englisch: bool) -> str:
    """Eine Zahl so, wie sie in der Spalte steht: gleiche Stellen, gleiches Zeichen."""
    stellen = max((len(t[1]) for z in muster if (t := re.search(
        r"[.,](\d{1,4})\D*$", z)) and len(t[1]) != 3), default=0)
    text = f"{wert:,.{max(stellen, 0 if float(wert).is_integer() else 2)}f}"
    if komma and not englisch:
        text = text.replace(",", "§").replace(".", ",").replace("§", ".")
    zeichen = {z.strip()[-1:] for z in muster if z.strip()} & {"€", "$", "£", "%"}
    return f"{text} {zeichen.pop()}" if len(zeichen) == 1 else text


def _zeigen(kopf: list[str], zeilen: Reihen, trenner: str, hoechstens: int = 30) -> str:
    alle = [trenner.join(z)[:300] for z in ([kopf] if kopf else []) + zeilen[:hoechstens]]
    return anhang.zaun("\n".join(alle)) + (
        f"\n\n… {len(zeilen) - hoechstens}" if len(zeilen) > hoechstens else "")


def antwort(frage: str, datei: anhang.Datei, englisch: bool) -> str:
    """Eine Antwort aus der ersten Tabelle der Datei -- oder leer: Das ist keine solche Frage."""
    from aquaticy import standard

    t = standard.falten(frage)
    if re.search(r"\bfass\w*\b|\bzusammenfass|\bsummar", t):
        return ""
    blaetter = anhang.reihen(datei)
    alle = [z for z in blaetter[0][1] if any(map(str.strip, z))] if blaetter else []
    if len(alle) < 2:
        return ""
    komma = _mit_komma(alle)
    mit_kopf = _hat_kopf(alle, komma)
    kopf, zeilen = (alle[0], alle[1:]) if mit_kopf else ([], alle)
    breite = max(map(len, alle))
    trenner = ";" if ";" in datei.text[:2000] else ", "
    if datei.endung in ("xlsx", "xlsm", "ods"):
        trenner = " | "
    worte = anhang.suchworte(frage, True, (datei.name,))
    zahlen = _zahlspalten(zeilen, breite, komma)
    genannt = _spalte(worte, kopf)

    def wert(zeile: list[str], nr: int) -> float | None:
        return _wert(zeile[nr], komma) if nr < len(zeile) else None

    def name(nr: int) -> str:
        return anhang.klar(kopf[nr]) if nr < len(kopf) and kopf[nr].strip() else (
            f"column {nr + 1}" if englisch else f"Spalte {nr + 1}")

    def zahlspalte() -> int:
        if genannt in zahlen:
            return genannt
        geld = [nr for nr in zahlen if nr < len(kopf) and _GELD.search(standard.falten(kopf[nr]))]
        if _GELDFRAGE.search(t):
            return geld[0] if len(geld) == 1 else -1
        return zahlen[0] if len(zahlen) == 1 else geld[0] if len(geld) == 1 else -1

    if _SORTIEREN.search(t):
        nach = re.search(r"\b(?:nach|by)\s+(.*)$", t)
        nr = _spalte(anhang.suchworte(nach[1], True), kopf) if nach else -1
        if nach and nr < 0 and not re.search(r"alphabet|name", nach[1]):
            return ""
        nr = max(nr, 0)

        def schluessel(zeile: list[str]) -> tuple[int, float, tuple[int, int, int], str]:
            zelle = zeile[nr].strip() if nr < len(zeile) else ""
            zahl, tag = _wert(zelle, komma), _tag(zelle)
            return (0 if zahl is not None else 1 if tag else 2, zahl or 0.0, tag or (0, 0, 0),
                    standard.falten(zelle))
        voll = [z for z in zeilen if nr < len(z) and z[nr].strip()]
        leer = [z for z in zeilen if z not in voll]
        geordnet = sorted(voll, key=schluessel, reverse=bool(_ABWAERTS.search(t))) + leer
        satz = f"**Sorted by {name(nr)}:**" if englisch else f"**Sortiert nach {name(nr)}:**"
        return f"{satz}\n\n{_zeigen(kopf, geordnet, trenner, 100)}"

    gross = bool(_GROSS.search(t))
    if gross or _KLEIN.search(t):
        nr = zahlspalte()
        werte = [(w, z) for z in zeilen if (w := wert(z, nr)) is not None] if nr >= 0 else []
        if not werte:
            return ""
        beste = (max if gross else min)(w for w, _ in werte)
        treffer = [z for w, z in werte if w == beste]
        zahl = treffer[0][nr].strip()
        satz = (f"**{'Highest' if gross else 'Lowest'} value in {name(nr)}: {anhang.klar(zahl)}**"
                if englisch else
                f"**{'Höchster' if gross else 'Niedrigster'} Wert bei {name(nr)}: "
                f"{anhang.klar(zahl)}**")
        return f"{satz}\n\n{_zeigen(kopf, treffer, trenner, 10)}"

    mittel = bool(_MITTEL.search(t))
    if (mittel or _SUMME.search(t)) and not _WIE_VIELE.search(t):
        nr = zahlspalte()
        spalten = [nr] if nr >= 0 else zahlen
        saetze = []
        for nr in spalten[:8]:
            zellen = [z[nr] for z in zeilen if wert(z, nr) is not None]
            summe = sum(_wert(z, komma) or 0.0 for z in zellen)
            if mittel:
                summe /= len(zellen)
            art = (("Average" if mittel else "Sum") if englisch else
                   "Durchschnitt" if mittel else "Summe")
            von = "of" if englisch else "von"
            anzahl = (f"{len(zellen)} values" if englisch else f"{len(zellen)} Werte")
            saetze.append(f"**{art} {von} {name(nr)}: "
                          f"{_schoen(round(summe, 10), zellen, komma, englisch)}** ({anzahl})")
        return "\n\n".join(saetze)

    if _WIE_VIELE.search(t):
        if re.search(r"\b(?:spalten|columns)\b", t):
            return f"**{breite} columns**" if englisch else f"**{breite} Spalten**"
        rest = [w for w in worte if not re.fullmatch(
            r"eintraege?n?|zeilen|reihen|datensaetze?|entries|rows|lines|anzahl|sind|gibt|"
            r"zaehle?|stueck|wohn\w+|leb(?:en|t)|live", w)]
        passend = [z for z in zeilen if rest and all(
            anhang._steckt(w, set(anhang._worte(" ".join(z))), " ".join(z)) == 2 for w in rest)]
        if passend:
            satz = (f"**{len(passend)} of {len(zeilen)} entries match:**" if englisch else
                    f"**{len(passend)} von {len(zeilen)} "
                    f"Einträgen {'passt' if len(passend) == 1 else 'passen'}:**")
            return f"{satz}\n\n{_zeigen(kopf, passend, trenner)}"
        if len(rest) <= 1 and (not rest or re.search(
                r"\b(?:wie\s*viele|how\s+many)\s+\w+\s+(?:sind|gibt|hat|stehen|enthaelt|are|does|"
                r"do)\b", t)):
            zahl = (f"**{len(zeilen)} entries**" if englisch else
                    f"**{len(zeilen)} {'Eintrag' if len(zeilen) == 1 else 'Einträge'}**")
            if not rest or _spalte(rest, kopf) >= 0:  # "Wie viele Kunden?" -- so heisst die Spalte
                return f"The table has {zahl}." if englisch else f"Die Tabelle hat {zahl}."
            wort = anhang.klar(next((w for w in re.findall(r"[^\W_]+", frage)
                                     if standard.falten(w) == rest[0]), rest[0]))
            return (f"The table doesn't mention “{wort}”. It has {zahl} in total." if englisch else
                    f"„{wort}“ steht nicht in der Tabelle. Sie hat insgesamt {zahl}.")
    return ""

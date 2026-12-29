"""Zerlegt Markdown in Bausteine (Titel, Absatz, Liste, Tabelle, Code) -- fuer PDF und Word.

Eine Zeile bleibt eine Zeile, wie im Chat: Die Anschrift in einem Brief laeuft sonst zusammen.
Alles laeuft in einem Durchgang ueber den Text; Muster mit fester Laenge, damit ein gebauter Text
niemanden warten laesst (siehe tests/test_v2030_dateien.py).
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field, replace

#: So lang darf ein Text sein, aus dem ein Dokument wird.
MAX_TEXT = 500_000
#: Laengere Zeilen bekommen keine Betonung mehr -- sie sind kein Fliesstext.
MAX_BETONT = 20_000


@dataclass(frozen=True)
class Lauf:
    """Ein Stueck Text mit einer einzigen Auszeichnung."""

    text: str
    fett: bool = False
    kursiv: bool = False
    code: bool = False
    durch: bool = False
    link: str = ""


@dataclass
class Block:
    """``art``: titel, absatz, punkt, code, tabelle, zitat, linie."""

    art: str
    laeufe: list[Lauf] = field(default_factory=list)
    #: Titel: 1 bis 4. Punkt: wie weit eingerueckt (0 = aussen).
    tiefe: int = 0
    #: Vor einem Punkt: "•" oder "3.".
    marke: str = ""
    #: Tabelle: Zeilen aus Zellen, die erste ist der Kopf. ``lage``: l, m oder r je Spalte.
    zeilen: list[list[list[Lauf]]] = field(default_factory=list)
    lage: str = ""
    #: Code: der Text, wie er dasteht.
    text: str = ""


_ZAUN = re.compile(r"^(\s{0,12}(?:(?:[-*•+]|\d{1,9}[.)])\s+)?)(`{3,}|~{3,})([^`]*)$")
_TITEL = re.compile(r"^\s{0,3}(#{1,6})\s+(.*)$")
_LINIE = re.compile(r"^\s{0,3}(?:(?:-[ \t]*){3,200}|(?:\*[ \t]*){3,200}|(?:_[ \t]*){3,200})$")
#: "3. Mai 2027" am Anfang einer Zeile ist ein Datum, kein dritter Punkt. "- Mai" ist einer.
_PUNKT = re.compile(
    r"^(\s*)([-*•+]|\d{1,9}[.)](?!\s+(?:Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|"
    r"September|Oktober|November|Dezember)\b))\s+(\S.*)?$")
_ZITAT = re.compile(r"^\s{0,3}>\s?(.*)$")
_TRENNER = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*){0,60}\|?\s*$")
_BR = re.compile(r"<br ?/?>", re.IGNORECASE)
_KAESTCHEN = re.compile(r"^\[([ xX])\]\s+")

_LINK = re.compile(
    r"!?\[([^\[\]\n]{0,500})\]\(<?((?:https?://|mailto:)"
    r"[^\s()<>]{1,2000}(?:\([^\s()<>]{0,300}\)[^\s()<>]{0,500}){0,3})>?(?:\s+\"[^\"\n]{0,200}\")?\)"
    r"|<?(https?://[^\s<>()|]{1,2000}(?:\([^\s<>()|]{0,300}\)[^\s<>()|]{0,500}){0,3})>?"
    # 20.4.1: "[Einleitung](#einleitung)" und "[Plan](plan.pdf)" fuehren im Dokument nirgendwohin.
    # Vorher stand das Ziel samt Klammern im Text.
    r"|!?\[([^\[\]\n]{1,500})\]\((?:(tel:\+?[\d()/-]{3,30})|(?:#|\.{0,2}/|tel:|[\w-]{1,80}\."
    r"[a-z]{2,5}\b)[^\s()]{0,500})\)")
_LAUF = re.compile(r"(\\[!-/:-@\[-`{-~])|(\*{1,3}|_{1,3}|~~)")


def laeufe(text: str) -> list[Lauf]:
    """Fett, kursiv, durchgestrichen, Code und Links in einer oder mehreren Zeilen."""
    fertig: list[Lauf] = []
    for stueck, code in _code_teile(_BR.sub("\n", text)):
        if code:
            fertig.append(Lauf(stueck, code=True))
            continue
        stelle = 0
        # Links zuerst: In einer Adresse ist ein Unterstrich keine Betonung.
        teile: list[Lauf] = []
        for treffer in _LINK.finditer(stueck):
            teile.append(Lauf(stueck[stelle:treffer.start()]))
            if treffer[3]:
                adresse = treffer[3]
                rest = re.search(r"[.,;:!?'\"]+$", adresse)
                ende = len(adresse) - len(rest[0]) if rest else len(adresse)
                teile.append(Lauf(adresse[:ende], link=adresse[:ende]))
                teile.append(Lauf(adresse[ende:]))
            elif treffer[4]:
                teile.append(Lauf(treffer[4], link=treffer[5] or ""))
            else:
                teile.append(Lauf(treffer[1] or treffer[2], link=treffer[2]))
            stelle = treffer.end()
        teile.append(Lauf(stueck[stelle:]))
        fertig.extend(t for t in teile if t.text)
    return _zusammen(_betonen(fertig))


def _code_teile(text: str) -> list[tuple[str, bool]]:
    """Trennt `Code` vom Rest. Das Ende hat genauso viele Striche wie der Anfang."""
    striche = [(t.start(), t.end()) for t in re.finditer("`+", text)]
    je_laenge: dict[int, deque[int]] = {}
    for nr, (a, b) in enumerate(striche):
        je_laenge.setdefault(b - a, deque()).append(nr)
    teile: list[tuple[str, bool]] = []
    stelle, nr = 0, 0
    while nr < len(striche):
        a, b = striche[nr]
        partner = je_laenge[b - a]
        while partner and partner[0] <= nr:
            partner.popleft()
        if not partner:
            nr += 1
            continue
        ende = partner[0]
        teile.append((text[stelle:a], False))
        innen = text[b:striche[ende][0]].replace("\n", " ")
        teile.append((innen.strip() or innen, True))
        stelle, nr = striche[ende][1], ende + 1
    teile.append((text[stelle:], False))
    return [t for t in teile if t[0]]


def _betonen(teile: list[Lauf]) -> list[Lauf]:
    """Loest ``**``, ``*``, ``_`` und ``~~`` auf -- auch ueber Links und Code hinweg."""
    if sum(len(t.text) for t in teile) > MAX_BETONT:
        return teile
    # Alles in eine Reihe: Text oder Zeichen mit (Art, Anzahl, kann oeffnen, kann schliessen).
    reihe: list[Lauf | list[object]] = []
    alles = "".join(t.text for t in teile)
    stelle = 0
    for teil in teile:
        if teil.code or teil.link:
            reihe.append(teil)
            stelle += len(teil.text)
            continue
        von = 0
        for treffer in _LAUF.finditer(teil.text):
            if treffer.start() > von:
                reihe.append(replace(teil, text=teil.text[von:treffer.start()]))
            if treffer[1]:
                reihe.append(replace(teil, text=treffer[1][1]))
            else:
                a, b = stelle + treffer.start(), stelle + treffer.end()
                davor, danach = alles[a - 1:a], alles[b:b + 1]
                zeichen = treffer[2]
                # Ein einzelner Stern im Wort ("Schüler*innen") ist keine Betonung, ein
                # Unterstrich im Wort ("mein_name") nie.
                eng = zeichen[0] == "_" or zeichen == "*"
                auf = bool(danach.strip()) and not (eng and davor.isalnum())
                zu = bool(davor.strip()) and not (eng and danach.isalnum())
                reihe.append([zeichen, auf, zu])
            von = treffer.end()
        if von < len(teil.text):
            reihe.append(replace(teil, text=teil.text[von:]))
        stelle += len(teil.text)
    offen: list[int] = []
    paare: dict[int, tuple[str, bool]] = {}  # Stelle -> (Zeichen, faengt an)
    for nr, teil_ in enumerate(reihe):
        if isinstance(teil_, Lauf):
            continue
        zeichen, auf, zu = str(teil_[0]), bool(teil_[1]), bool(teil_[2])
        if zu:
            partner = next((o for o in reversed(offen[-50:]) if o + 1 < nr
                            and reihe[o][0] == zeichen), None)  # type: ignore[index]
            if partner is not None:
                paare[partner], paare[nr] = (zeichen, True), (zeichen, False)
                del offen[offen.index(partner):]
                continue
        if auf:
            offen.append(nr)
    fertig: list[Lauf] = []
    an = {"fett": 0, "kursiv": 0, "durch": 0}
    for nr, teil_ in enumerate(reihe):
        if isinstance(teil_, Lauf):
            fertig.append(replace(teil_, fett=an["fett"] > 0, kursiv=an["kursiv"] > 0,
                                  durch=an["durch"] > 0))
        elif nr in paare:
            zeichen, beginnt = paare[nr]
            for art in (("durch",) if zeichen == "~~" else
                        ("fett", "kursiv") if len(zeichen) == 3 else
                        ("fett",) if len(zeichen) == 2 else ("kursiv",)):
                an[art] += 1 if beginnt else -1
        else:
            fertig.append(Lauf(str(teil_[0]), fett=an["fett"] > 0, kursiv=an["kursiv"] > 0,
                               durch=an["durch"] > 0))
    return fertig


def _zusammen(teile: list[Lauf]) -> list[Lauf]:
    fertig: list[Lauf] = []
    for teil in teile:
        if fertig and replace(fertig[-1], text="") == replace(teil, text="") and not teil.link:
            fertig[-1] = replace(teil, text=fertig[-1].text + teil.text)
        elif teil.text:
            fertig.append(teil)
    return fertig


def klartext(stuecke: list[Lauf]) -> str:
    return "".join(s.text for s in stuecke)


def _zellen(zeile: str) -> list[str]:
    innen = zeile.strip().replace("\\|", "\0").removeprefix("|")
    if innen.endswith("|"):
        innen = innen[:-1]
    return [z.strip().replace("\0", "|") for z in innen.split("|")]


def _tabelle(zeilen: list[str], nr: int) -> tuple[Block, int] | None:
    """Eine Tabelle ab Zeile *nr* -- oder None. Returns: Block und die Zeile danach."""
    if "|" not in zeilen[nr] or nr + 1 >= len(zeilen) or not _TRENNER.match(zeilen[nr + 1]):
        return None
    kopf, strich = _zellen(zeilen[nr]), _zellen(zeilen[nr + 1])
    if len(kopf) != len(strich) or not all(re.fullmatch(r":?-+:?", s) for s in strich):
        return None
    lage = "".join("m" if s[0] == s[-1] == ":" and len(s) > 1 else "r" if s[-1] == ":" else "l"
                   for s in strich)
    reihen = [kopf]
    ende = nr + 2
    while ende < len(zeilen) and "|" in zeilen[ende] and zeilen[ende].strip():
        zellen = _zellen(zeilen[ende])[:len(kopf)]
        reihen.append(zellen + [""] * (len(kopf) - len(zellen)))
        ende += 1
    return Block("tabelle", zeilen=[[laeufe(z) for z in r] for r in reihen], lage=lage), ende


def zerlegen(text: str) -> list[Block]:
    """Markdown (oder schlichter Text) als Liste von Bausteinen."""
    zeilen = re.sub(r"\r\n?", "\n", text.replace("\0", ""))[:MAX_TEXT].expandtabs(4).split("\n")
    bloecke: list[Block] = []
    absatz: list[str] = []
    zitat: list[str] = []
    #: Einrueckungen der offenen Listen, von aussen nach innen.
    tiefen: list[int] = []

    def fertig() -> None:
        if absatz:
            bloecke.append(Block("absatz", laeufe("\n".join(absatz))))
            absatz.clear()
        if zitat:
            bloecke.append(Block("zitat", laeufe("\n".join(zitat).strip("\n"))))
            zitat.clear()

    nr = 0
    while nr < len(zeilen):
        zeile = zeilen[nr].rstrip()
        zaun = _ZAUN.match(zeile)
        if zaun and not zaun[3].strip().count("`"):
            fertig()
            davor, strich = zaun[1], zaun[2]
            if davor.strip():  # "1. ```python": Die Nummer bleibt stehen.
                punkt = _PUNKT.match(davor + "x")
                if punkt:
                    bloecke.append(_punkt(punkt, "", tiefen))
            code: list[str] = []
            nr += 1
            ende = re.compile(rf"^\s*{re.escape(strich[0])}{{{len(strich)},}}\s*$")
            while nr < len(zeilen) and not ende.match(zeilen[nr]):
                roh = zeilen[nr]
                rand = min(len(davor), len(roh) - len(roh.lstrip(" ")))
                code.append(roh[rand:])
                nr += 1
            bloecke.append(Block("code", text="\n".join(code).strip("\n"),
                                 tiefe=len(tiefen) if len(davor) >= 2 else 0))
            nr += 1
            continue
        if not zeile.strip():
            fertig()
            nr += 1
            continue
        zitiert = _ZITAT.match(zeile)
        if zitiert:
            if absatz:
                fertig()
            zitat.append(zitiert[1])
            nr += 1
            continue
        tabelle = _tabelle(zeilen, nr)
        if tabelle:
            fertig()
            tiefen.clear()
            bloecke.append(tabelle[0])
            nr = tabelle[1]
            continue
        titel = _TITEL.match(zeile)
        if titel or (len(absatz) == 1 and re.fullmatch(r"\s{0,3}={3,}", zeile)):
            if titel:
                fertig()
                worte, stufe = re.sub(r"\s+#+$", "", titel[2]), min(4, len(titel[1]))
            else:
                worte, stufe = absatz.pop(), 1
            tiefen.clear()
            bloecke.append(Block("titel", laeufe(worte.strip()), tiefe=stufe))
        elif _LINIE.match(zeile):
            fertig()
            tiefen.clear()
            bloecke.append(Block("linie"))
        elif punkt := _PUNKT.match(zeile):
            fertig()
            bloecke.append(_punkt(punkt, punkt[3] or "", tiefen))
        elif zitat:
            zitat.append(zeile.strip())
        elif (tiefen and zeile.startswith("  ") and not absatz and bloecke
              and bloecke[-1].art == "punkt"):
            letzter = bloecke[-1]
            letzter.laeufe = [*letzter.laeufe, *laeufe("\n" + zeile.strip())]
        else:
            if not zeile.startswith("  "):
                tiefen.clear()
            absatz.append(zeile.strip())
        nr += 1
    fertig()
    return _gezaehlt(bloecke)


def _gezaehlt(bloecke: list[Block]) -> list[Block]:
    """ "1. 1. 1." zaehlt weiter wie im Chat: 1, 2, 3 (20.4.1). Nach einem Absatz geht es neu.

    Jede andere Zahl steht so da wie im Text: "Platz 3, 2, 1" bleibt 3, 2, 1.
    """
    zuletzt: dict[int, tuple[int, int]] = {}  # je Ebene: Zahl im Text und wie viel dazukommt
    for block in bloecke:
        if block.art != "punkt":
            if not (block.art == "code" and block.tiefe):
                zuletzt.clear()
            continue
        for ebene in [e for e in zuletzt if e > block.tiefe]:
            del zuletzt[ebene]
        if block.marke[:1].isdigit():
            nr = int(block.marke.rstrip("."))
            davor, dazu = zuletzt.get(block.tiefe, (-1, 0))
            dazu = dazu + 1 if nr == davor else dazu if nr > davor else 0
            block.marke, zuletzt[block.tiefe] = f"{nr + dazu}.", (nr, dazu)
        else:
            zuletzt.pop(block.tiefe, None)
    return bloecke


def _punkt(treffer: re.Match[str], worte: str, tiefen: list[int]) -> Block:
    """Ein Punkt einer Liste. *tiefen* merkt sich, wie weit die aeusseren eingerueckt sind."""
    rand = len(treffer[1])
    while tiefen and tiefen[-1] > rand:
        tiefen.pop()
    if not tiefen or tiefen[-1] < rand:
        # Eine Luecke von einem Zeichen ist noch dieselbe Ebene.
        if tiefen and rand - tiefen[-1] < 2:
            tiefen[-1] = rand
        else:
            tiefen.append(rand)
    marke = treffer[2] if treffer[2][0].isdigit() else "•"
    haken = _KAESTCHEN.match(worte)
    if haken:
        marke, worte = ("☑" if haken[1].strip() else "☐"), worte[haken.end():]
    return Block("punkt", laeufe(worte), tiefe=min(5, len(tiefen) - 1),
                 marke=marke.replace(")", "."))


def erster_titel(bloecke: list[Block]) -> str:
    """Die erste Ueberschrift, wenn das Dokument mit einer anfaengt."""
    return " ".join(klartext(bloecke[0].laeufe).split())[:200] if (
        bloecke and bloecke[0].art == "titel") else ""


def als_klartext(text: str) -> str:
    """Markdown als schlichter Text: ohne Sterne und Rauten, Listen und Tabellen bleiben lesbar."""
    def worte(stuecke: list[Lauf]) -> str:
        return "".join(s.text if not s.link or s.link == s.text else f"{s.text} ({s.link})"
                       for s in stuecke)
    teile: list[str] = []
    davor = ""
    for block in zerlegen(text):
        if block.art == "punkt":
            inhalt = "  " * block.tiefe + f"{block.marke.replace('•', '-')} {worte(block.laeufe)}"
        elif block.art == "code":
            inhalt = block.text
        elif block.art == "linie":
            inhalt = "-" * 40
        elif block.art == "tabelle":
            zellen = [[worte(z).replace("\n", " ") for z in reihe] for reihe in block.zeilen]
            breit = [max(len(r[s]) for r in zellen) for s in range(len(block.lage))]
            zeilen = [" | ".join(z.ljust(b) for z, b in zip(r, breit, strict=True)).rstrip()
                      for r in zellen]
            inhalt = "\n".join([zeilen[0], "-+-".join("-" * b for b in breit), *zeilen[1:]])
        else:
            inhalt = worte(block.laeufe)
        if teile:
            teile.append("\n" if block.art == davor == "punkt" else "\n\n")
        teile.append(inhalt)
        davor = block.art
    return "".join(teile) + "\n"

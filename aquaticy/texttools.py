"""Textwerkzeuge fuer Aquaticy Max: genau, schnell und ohne Sprachmodell (1.2.0).

Was ein Sprachmodell oft ungenau macht, rechnet das hier exakt: Woerter und Zeichen zaehlen,
sortieren, doppelte Zeilen entfernen, Gross- und Kleinschreibung, Listen, haeufigste Woerter,
Zahlen oder Adressen finden, Woerter ersetzen. Der Text steht nach einem Doppelpunkt oder in den
Zeilen darunter ("Sortiere:\\nBanane\\nApfel").

``bearbeiten(frage, kern, englisch)`` -> Antwort oder "" (dann war es kein Textauftrag).
"""

from __future__ import annotations

import re
from collections import Counter

MAX_TEXT = 200_000
_FENCE = "```"


_ZITAT = re.compile(r"\"[^\"\n]*\"|„[^“”\n]*[“”]|“[^”\n]*”|'[^'\n]{1,40}'")


def _am_doppelpunkt(zeile: str) -> tuple[str, str]:
    """Teilt am ersten Doppelpunkt, der nicht in Anfuehrungszeichen steht (20.2.5).

    'Ersetze ":" durch "-": 10:30' trennte vorher mitten in der Anweisung.
    """
    zitate = [m.span() for m in _ZITAT.finditer(zeile)]
    for stelle, zeichen in enumerate(zeile):
        if zeichen == ":" and not any(a <= stelle < b for a, b in zitate):
            return zeile[:stelle], zeile[stelle + 1:]
    return zeile, ""


def _teilen(frage: str) -> tuple[str, str]:
    """(Anweisung, Text): die erste Zeile oder das, was vor dem ersten Doppelpunkt steht."""
    kopf, _, rest = frage.partition("\n")
    if rest.strip():
        # 20.2.5: "Sortiere: Banane" und darunter der Rest -- vorher fehlte die Banane.
        vorn, erste = _am_doppelpunkt(kopf)
        if erste.strip() and vorn.strip():
            return vorn.strip(), (erste.strip() + "\n" + rest).strip("\n")
        return kopf.strip(), rest.strip("\n")
    vorn, text = _am_doppelpunkt(frage)
    if text.strip():
        return vorn.strip(), text.strip()
    return frage.strip(), ""


def _falten(text: str) -> str:
    from aquaticy import standard

    return standard.falten(text)


def _stuecke(text: str) -> list[str]:
    """Die Eintraege einer Liste: Zeilen -- oder, bei einer Zeile, durch Komma/Semikolon."""
    zeilen = [z.strip() for z in text.splitlines() if z.strip()]
    if len(zeilen) > 1:
        # 20.2.4: nur echte Aufzaehlungszeichen weg ("- ", "1. ", "2) "). Vorher verlor
        # "10 Eier" seine Zahl, und "Entferne Duplikate" loeschte "2 Aepfel" neben "1 Aepfel".
        return [_AUFZAEHLUNG.sub("", z).strip() or z for z in zeilen]
    # Mit Semikolon ist das Komma ein Dezimalkomma ("3,5; 1,2") -- vorher wurden vier Zahlen.
    trenner = r"\s*;\s*" if ";" in text else r"\s*,\s*|\s+und\s+"
    return [t.strip() for t in re.split(trenner, text) if t.strip()]


_AUFZAEHLUNG = re.compile(r"^(?:[-*•–]\s+|\d{1,3}[.)]\s+)")


def _als_zahl(text: str) -> float:
    """"1.000" ist tausend und "3,5" dreieinhalb (20.2.4) -- ``ValueError``, wenn keine Zahl."""
    from aquaticy import standard

    if not re.fullmatch(r"-?\d[\d.,]*", text):
        raise ValueError(text)
    return standard.zahl(text)


def _block(zeilen: list[str], komma: bool) -> str:
    if komma:
        # "1,2; 2,8": mit Komma getrennt liesse sich nicht mehr sagen, wo eine Zahl aufhoert.
        return "**" + ("; " if any("," in z for z in zeilen) else ", ").join(zeilen) + "**"
    return f"{_FENCE}text\n" + "\n".join(zeilen) + f"\n{_FENCE}"


def _zaehlen(text: str, englisch: bool) -> str:
    from aquaticy import schreiber

    woerter = re.findall(r"\b[\w'’-]+\b", text, re.UNICODE)
    # 20.2.5: "Dr. Müller kommt am 3. Mai." ist ein Satz, nicht drei.
    saetze = [s for s in schreiber._zusammen(re.split(r"(?<=[.!?…])\s+", text.strip()))
              if s.strip()]
    zeilen = text.strip("\n").splitlines()  # 20.4.1: auch leere, wie in jedem Editor
    absaetze = [a for a in re.split(r"\n\s*\n", text) if a.strip()]
    zeichen = len(text)
    ohne = len(re.sub(r"\s", "", text))
    buchstaben = sum(1 for c in text if c.isalpha())
    minuten = max(1, round(len(woerter) / 200)) if woerter else 0
    if englisch:
        return (f"**Text statistics**\n- Words: **{len(woerter)}**\n- Characters: **{zeichen}** "
                f"({ohne} without spaces)\n- Letters: **{buchstaben}**\n- Sentences: "
                f"**{len(saetze)}**\n- Lines: **{len(zeilen)}**\n- Paragraphs: "
                f"**{len(absaetze)}**\n- Reading time: about **{minuten} min**")
    return (f"**Textstatistik**\n- Wörter: **{len(woerter)}**\n- Zeichen: **{zeichen}** "
            f"({ohne} ohne Leerzeichen)\n- Buchstaben: **{buchstaben}**\n- Sätze: "
            f"**{len(saetze)}**\n- Zeilen: **{len(zeilen)}**\n- Absätze: **{len(absaetze)}**\n"
            f"- Lesezeit: etwa **{minuten} Min.**")


def _reihenfolge(text: str) -> list[tuple[int, int, str]]:
    """Wie ein Mensch sortiert: Zahlen nach Wert -- "2 Brote" steht vor "10 Eier" (20.2.4)."""
    return [(0, int(s), "") if s.isdecimal() else (1, 0, s)
            for s in re.split(r"(\d{1,18})", _falten(text)) if s]


def _sortieren(anweisung: str, text: str, englisch: bool) -> str:
    stuecke = _stuecke(text)
    if len(stuecke) < 2:
        return ""
    komma = "\n" not in text.strip()
    rueck = bool(re.search(
        r"\b(?:absteigend|rueckwaerts|umgekehrt|descending|reverse|z\s*-?\s*a)\b", anweisung))
    nach_laenge = bool(re.search(r"\b(?:laenge|length)\b", anweisung))
    try:
        zahlen = [_als_zahl(s) for s in stuecke]
        geordnet = [s for _, s in sorted(zip(zahlen, stuecke, strict=True))]
    except ValueError:
        if nach_laenge:
            geordnet = sorted(stuecke, key=lambda s: (len(s), _falten(s)))
        else:
            geordnet = sorted(stuecke, key=_reihenfolge)
    if rueck:
        geordnet.reverse()
    kopf = "**Sorted:**" if englisch else "**Sortiert:**"
    trenner = " " if komma else "\n\n"
    return f"{kopf}{trenner}" + _block(geordnet, komma)


def _duplikate(text: str, englisch: bool) -> str:
    stuecke = _stuecke(text)
    komma = "\n" not in text.strip()
    gesehen: set[str] = set()
    neu: list[str] = []
    for s in stuecke:
        schluessel = s.casefold()
        if schluessel not in gesehen:
            gesehen.add(schluessel)
            neu.append(s)
    entfernt = len(stuecke) - len(neu)
    kopf = (f"**Duplicates removed** ({entfernt} removed, {len(neu)} left):" if englisch
            else f"**Duplikate entfernt** ({entfernt} entfernt, {len(neu)} übrig):")
    return f"{kopf}\n\n" + _block(neu, komma)


def _schreibung(art: str, text: str) -> str:
    if art.startswith("gross") or art in ("upper", "uppercase", "capital"):
        return text.upper()
    if art.startswith("klein") or art in ("lower", "lowercase"):
        return text.lower()
    if art in ("titel", "title"):
        # 20.2.4: str.title() macht aus "it's" ein "It'S".
        return re.sub(r"[^\W\d_]+(?:['’][^\W\d_]+)*",
                      lambda w: w.group(0)[:1].upper() + w.group(0)[1:].lower(), text)
    return ""


def _liste(anweisung: str, text: str, englisch: bool) -> str:
    stuecke = _stuecke(text)
    if len(stuecke) < 2:
        return ""
    nummeriert = bool(re.search(r"\b(?:nummerier\w*|numbered|nummer\w*)\b", anweisung))
    zeilen = [f"{i}. {s}" if nummeriert else f"- {s}" for i, s in enumerate(stuecke, 1)]
    kopf = "**List:**" if englisch else "**Liste:**"
    return f"{kopf}\n\n" + "\n".join(zeilen)


_KURZ_STOPP = frozenset("""
    der die das den dem des ein und ist in im zu zum zur mit auf für fuer von vom an am als bei aus
    so es er sie wir ihr ihn ihm ich du man war hat bin um ob nur ab wie was wer wo da mir mich dir
    dich uns sein bis nun
    the and of to it is on for at by be as or if we he she you my me no do up us our his her its
    are was not but all can had has how who an
""".split())  # noqa: SIM905


def _haeufig(text: str, englisch: bool) -> str:
    from aquaticy import schreiber

    # 20.2.5: auch kurze Woerter -- "Kuh Kuh Kuh Pferd" zaehlte vorher nur das Pferd.
    zaehler = Counter(w for roh in re.findall(r"[^\W\d_]{2,}", text)
                      if (w := roh.lower()) not in schreiber._STOPP and w not in _KURZ_STOPP)
    if not zaehler:
        return ""
    zeilen = [f"{i}. {w} – {n}×" for i, (w, n) in enumerate(zaehler.most_common(8), 1)]
    kopf = ("**Most common words** (without filler words):" if englisch
            else "**Häufigste Wörter** (ohne Füllwörter):")
    return f"{kopf}\n\n" + "\n".join(zeilen)


_FINDEN = {
    # 20.2.4: "1.234,56" ist eine Zahl, "10-20" sind zwei positive, ein Datum bleibt ganz.
    "zahlen": (r"\b\d{1,2}\.\d{1,2}\.\d{2,4}\b|(?<![\w.,])[-−]?\d{1,3}(?:[.,]\d{3})+"
               r"(?:[.,]\d+)?(?![\d])|(?<![\w.,])[-−]?\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?",
               "Zahlen", "Numbers"),
    # 20.2.3: nur ab Wortanfang -- sonst quadratisch bei langen Woertern ohne "@".
    "mails": (r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "E-Mail-Adressen", "E-mail addresses"),
    # 20.2.5: Eine Klammer, die in der Adresse aufgeht, gehoert dazu ("/wiki/Berlin_(Begriff)").
    "links": (r"https?://(?:[^\s<>\"'()\]]|\([^\s<>\"'()]*\))+", "Links", "Links"),
    "hashtags": (r"#\w+", "Hashtags", "Hashtags"),
}


def _finden(art: str, text: str, englisch: bool) -> str:
    muster, de, en = _FINDEN[art]
    funde = re.findall(muster, text)
    if art == "links":  # 20.2.4: Komma und Punkt am Satzende gehoeren nicht zur Adresse
        funde = [f.rstrip(".,;:!?") for f in funde]
    treffer = list(dict.fromkeys(funde))
    if not treffer:
        return (f"I found no {en.lower()} in the text." if englisch
                else f"Ich finde keine {de} im Text.")
    kopf = f"**{en}** ({len(treffer)}):" if englisch else f"**{de}** ({len(treffer)}):"
    return f"{kopf}\n\n" + "\n".join(f"- {t}" for t in treffer[:50])


def bearbeiten(frage: str, kern: str, englisch: bool) -> str:
    """Fuehrt einen Textauftrag aus -- oder gibt "" zurueck."""
    if len(frage) > MAX_TEXT:
        return ""
    anweisung, text = _teilen(frage)
    a = _falten(anweisung)
    # "Wie viele Woerter hat <Text>?" -- der Text steht hinter "hat".
    treffer = re.match(r"^wie\s*viele\s+(?:woerter|zeichen|buchstaben|saetze|zeilen|absaetze)\s+"
                       r"(?:hat|haben|hat\s+der\s+text|hat\s+dieser\s+text|enthaelt)\s*(.*)$", a)
    if treffer and not text:
        artikel = re.match(r"(?:ein|eine|einen|einem|der|die|das|dem|den|mein|meine|dein|deine|"
                           r"a|an|the|my)\s", _falten(treffer.group(1)) + " ")
        if artikel and not re.search(r"\b(?:der|dieser)\s+text\b|[\"„“]", anweisung):
            return ""  # "Wie viele Zeichen hat ein Tweet?" ist eine Wissensfrage
        text = re.sub(r"^(?:wie\s*viele\s+\w+\s+(?:hat|haben|enthaelt)\s+(?:der\s+text\s*|"
                      r"dieser\s+text\s*)?)", "", anweisung, flags=re.IGNORECASE).strip(" ?:\"„“")
        a = "wie viele woerter"
    if re.match(r"^(?:how\s+many\s+(?:words|characters|letters|sentences|lines))\b", a) and (
            ":" in frage or "\n" in frage) and text:
        return _zaehlen(text, englisch)
    if text and re.match(r"^(?:zaehle|zaehl|statistik|analysiere|analyse|count|text\s+statistics?|"
                         r"wie\s*viele\s+(?:woerter|zeichen|buchstaben|saetze|zeilen))", a):
        return _zaehlen(text, englisch)
    if text and re.match(r"^(?:sortier\w*|sort\b|order\s+alphabetically)", a):
        return _sortieren(a, text, englisch)
    if text and re.match(
            r"^(?:entferne|loesche|streiche|remove|delete)\s+(?:alle\s+)?"
            r"(?:doppelte\w*(?!\w|\s+leerzeichen)|duplikate?|"
            r"dubletten|duplicates?)|^dedupli\w*|^unique\b", a):
        return _duplikate(text, englisch)
    treffer = re.match(r"^(?:schreib\w*|mach\w*|konvertier\w*|wandle?\w*|convert|make|write|"
                       r"change)\s+(?:den\s+text\s+|das\s+|alles\s+|it\s+|this\s+|the\s+text\s+)?"
                       r"(?:in\s+|to\s+|into\s+)?(grossbuchstaben|kleinbuchstaben|gross|klein|"
                       r"titel|title|uppercase|lowercase|upper|lower|capital\s+letters)\b", a)
    if treffer and text:
        art = treffer.group(1).split()[0]
        ergebnis = _schreibung(art, text)
        if ergebnis:
            kopf = "**Converted:**" if englisch else "**Umgewandelt:**"
            return f"{kopf}\n\n{_FENCE}text\n{ergebnis}\n{_FENCE}"
    if text and re.match(r"^(?:mach\w*\s+(?:daraus\s+)?(?:eine?\s+)?(?:liste|aufzaehlung)|"
                         r"nummerier\w*|liste\s+daraus|als\s+liste|aufzaehlung|bullet\s+list|"
                         r"make\s+(?:a\s+)?list|numbered\s+list|number\s+(?:it|these|the))", a):
        return _liste(a, text, englisch)
    if text and re.match(r"^(?:haeufigste\w*\s+woerter|wortfrequenz|wort\s*haeufigkeit|"
                         r"most\s+common\s+words|word\s+frequency)", a):
        return _haeufig(text, englisch)
    finden = re.match(
        r"^(?:finde|extrahier\w*|liste|zeige|find|extract|list)\s+(?:mir\s+)?(?:alle\s+)?"
        r"(zahlen|numbers|e-?mails?|mailadressen|e-?mail-?adressen|emails|links|urls?|hashtags)\b",
        a)
    if finden and text:
        wort = finden.group(1)
        art = ("zahlen" if wort in ("zahlen", "numbers") else
               "mails" if "mail" in wort else "links" if wort in ("links", "url", "urls")
               else "hashtags")
        return _finden(art, text, englisch)
    ersetzt = re.match(r"^(?:ersetze|replace)\s+[\"„“']?(.+?)[\"“”']?\s+(?:durch|mit|by|with)\s+"
                       r"[\"„“']?(.+?)[\"“”']?(?:\s+(?:in|im\s+text|in\s+the\s+text))?$",
                       anweisung.strip(), re.IGNORECASE)
    if ersetzt and text:
        alt, neu = ersetzt.group(1), ersetzt.group(2)
        anzahl = text.count(alt)
        if not anzahl:
            return (f"“{alt}” doesn't appear in the text." if englisch
                    else f"„{alt}“ kommt im Text nicht vor.")
        # 20.2.3: Vorher wurde aus 20 KB Anfrage eine Antwort mit 75 MB ("ersetze a durch
        # <5000 Zeichen> in: <15000-mal a>") -- bei 200 KB genug, um den Server zu sprengen (und
        # das Zusammensetzen allein dauerte fast eine Minute).
        if len(text) + anzahl * (len(neu) - len(alt)) > MAX_TEXT:
            return ("The result would be too long (over 200,000 characters). Replace fewer "
                    "places or use a shorter text." if englisch else
                    "Das Ergebnis wäre zu lang (über 200.000 Zeichen). Ersetze weniger Stellen "
                    "oder nimm einen kürzeren Text.")
        kopf = (f"**Replaced** “{alt}” with “{neu}” ({anzahl}×):" if englisch
                else f"**Ersetzt:** „{alt}“ durch „{neu}“ ({anzahl}×):")
        return f"{kopf}\n\n{_FENCE}text\n{text.replace(alt, neu)}\n{_FENCE}"
    if text and re.match(r"^(?:entferne|loesche|remove|delete)\s+(?:alle\s+|all\s+)?"
                         r"(?:leerzeichen|spaces)\b", a):
        # 20.2.4: vorher blieben alle Leerzeichen stehen, und oben stand "Bereinigt".
        ohne = re.sub(r"[ \t\u00a0]+", "", text)
        return (("**Spaces removed:**" if englisch else "**Leerzeichen entfernt:**")
                + f"\n\n{_FENCE}text\n{ohne}\n{_FENCE}")
    if text and re.match(r"^(?:bereinige|saeubere|clean\s+up|tidy)\b|^entferne\s+(?:alle\s+)?"
                         r"(?:leerzeilen|doppelte\s+leerzeichen)", a):
        sauber = "\n".join(" ".join(z.split()) for z in text.splitlines() if z.strip())
        return (("**Cleaned up:**" if englisch else "**Bereinigt:**")
                + f"\n\n{_FENCE}text\n{sauber}\n{_FENCE}")
    return ""

"""Aus einer Frage mehrere Suchanfragen machen -- und die Trefferlisten mischen.

Hintergrund: Eine einzige Formulierung findet immer nur das, was zufaellig
genau so im Netz steht. Wer dieselbe Frage zwei- oder dreimal anders stellt,
deckt deutlich mehr ab -- das ist der Kern dessen, was in der Literatur
"query fan-out" oder "multi-query retrieval" heisst.

Drei Erkenntnisse aus der Recherche stecken hier drin:

1. **Kurze Stichwortanfragen schlagen ganze Saetze.** Drei bis sechs
   inhaltstragende Woerter, das Hauptthema in jeder Variante. Ein
   ausgeschriebener Fragesatz verwaessert die Anfrage nur.
2. **Massvolle Auffaecherung.** Zwei bis drei Varianten bringen mehr Treffer;
   ab der vierten kippt es und die Ergebnisse werden beliebiger. Deshalb ist
   hier bei drei Schluss.
3. **Reciprocal Rank Fusion (RRF)** zum Mischen. Die Listen verschiedener
   Anfragen lassen sich nicht ueber ihre Punktzahlen vergleichen -- die
   bedeuten je Engine etwas anderes. RRF rechnet nur mit dem Platz:
   `1 / (k + Rang)`, aufsummiert ueber alle Listen. Was in mehreren Listen
   weit oben steht, gewinnt. Genau dafuer wurde es gebaut.

Alles hier ist reine Textarbeit -- kein Modellaufruf, kein Netz. Damit kostet
die bessere Suche keine Wartezeit und funktioniert auch mit einem kleinen
lokalen Modell.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from aquaticy.models import SearchResult, canonical_url, domain_of

RRF_K = 60


MAX_VARIANTS = 3


PER_DOMAIN = 2


_STOPWORD_TEXT = """
    aber alle allem allen aller alles als also am an andere anderem anderen ander
    auch auf aus bei beim bin bis bist da damit dann das dass dem den denn der
    deren des dessen die dies diese diesem diesen dieser dieses doch dort du
    durch ein eine einem einen einer eines er es etwa etwas euch euer fuer für
    gab gibt hab habe haben hat hatte hier hin ich ihm ihn ihnen ihr ihre im in
    ins ist ja jede jedem jeden jeder jedes jetzt kann kannst kein keine koennen
    können könnte legen machen mal man mehr mein meine mich mir mit muss musst
    nach nicht nichts noch nun nur ob oder ohne schon sehr sein seine seit sich
    sie sind so soll sollen sollte sondern um und uns unser unter viel viele vom
    von vor waere wäre war waren was wann warum weil welche welchem welchen
    welcher welches wenn wer werde werden wie wieso wieviel will wir wird wirst
    wo wollen worden wurde wurden zu zum zur zwar zwischen
    a about all an and any are as at be been but by can could did do does for
    from get give had has have how i in into is it its me most my no not of on
    or our should so some tell than that the their them there these they this
    to was we were what when where which who why will with would you your
"""
#: 20.2.5: Eine Verneinung ist kein Fuellwort. Aus "Apfelkuchen ohne Ei" wurde sonst die Suche
#: "Apfelkuchen Ei" -- das Gegenteil.
NEGATIONS = frozenset({"ohne", "nicht", "kein", "keine", "keinen", "keiner", "without", "not",
                       "no"})
STOPWORDS = frozenset(_STOPWORD_TEXT.split()) - NEGATIONS


_STARTER_TEXT = """
    was wer wie wo wann warum wieso weshalb welche welcher welches welchem
    welchen wieviel wieviele gibt kennst suche finde zeig zeige nenne erklaer
    erklaere erkläre sag sage brauche moechte möchte will
"""
QUESTION_STARTERS = frozenset(_STARTER_TEXT.split())

#: 20.2.4: mit "+", "#" und "&". Vorher blieb von "C++ oder C#" gar nichts uebrig.
_WORD = re.compile(r"[\w\-äöüÄÖÜß.+#&]+", re.UNICODE)


_PROPER = re.compile(r"\b([A-ZÄÖÜ][\wäöüß\-]+(?:\s+[A-ZÄÖÜ0-9][\wäöüß\-]*){1,3})")


def content_words(query: str) -> list[str]:
    """Die inhaltstragenden Woerter einer Anfrage, in ihrer Reihenfolge."""
    words = []
    for roh in _WORD.findall(query):
        # Ein Punkt am Ende ist Satzzeichen ("Bremen."), ausser das Wort hat noch einen
        # ("e.V." bleibt, "3.5" bleibt).
        word = roh.rstrip(".") if roh.count(".") == 1 and roh.endswith(".") else roh
        words.append(word)
    # 20.2.4: Eine einzelne Ziffer oder ein grosser Buchstabe gehoert zum Namen ("iPhone 5",
    # "Vitamin C"). Ohne sie suchte die zweite Anfrage nach etwas anderem.
    return [word for word in words if word.lower() not in STOPWORDS
            and any(z.isalnum() for z in word)
            and (len(word) > 1 or word.isdigit() or word.isupper())]


def keywords(query: str, keep: int = 6) -> str:
    """Die Anfrage auf ihre Stichwoerter eindampfen.

    "Wie viel kostet ein gebrauchtes Lastenrad in Bremen?" wird zu
    "kostet gebrauchtes Lastenrad Bremen". Drei bis sechs Woerter sind das
    Mass, das sich in der Praxis bewaehrt hat.
    """
    words = content_words(query)
    while words and words[0].lower() in QUESTION_STARTERS:
        words.pop(0)
    return " ".join(words[:keep])


#: Danach geht der Ortsname weiter ("Frankfurt an der Oder", "Rothenburg ob der Tauber").
_NAME_GEHT_WEITER = frozenset(("am", "an", "auf", "bei", "de", "del", "der", "dem", "den", "di",
                               "im", "in", "la", "le", "ob", "of", "on", "the", "unter", "upon",
                               "vor"))
_STRASSE = re.compile(r"(?i)(?:\s\d{1,3}\s*[a-z]?|(?<!an der wein)stra(?:ß|ss)e|"
                      r"(?:str\.?|weg|platz|allee|gasse|chaussee|damm|ufer))$")


def place_of(location: str) -> str:
    """Der Ortsname allein -- ohne Land, Postleitzahl und Beiwerk.

    Aus "Bremen, Deutschland" wird "Bremen", aus "28195 Bremen" ebenfalls.
    Was in eine Suchanfrage gehoert, ist der Name, nicht die Adresse.
    20.2.5: auch aus "Musterstraße 12, 28195 Bremen" (vorher "Musterstraße"), und
    "Frankfurt an der Oder" bleibt ganz (vorher "Frankfurt an der").
    """
    text = " ".join((location or "").replace(";", ",").split())
    teile = [teil.strip() for teil in text.split(",") if teil.strip()]
    if not teile:
        return ""
    ort = teile[1] if len(teile) > 1 and _STRASSE.search(teile[0]) else teile[0]
    woerter = [wort for wort in ort.split()
               if not wort.isdigit() and not re.fullmatch(r"(?i)[a-z]{1,2}-\d{4,5}", wort)]
    name = woerter[:3]
    while len(name) < min(len(woerter), 6) and name[-1].lower() in _NAME_GEHT_WEITER:
        name.append(woerter[len(name)])
    return " ".join(name)


def mentions_place(query: str, location: str) -> bool:
    """Steht der Ort schon in der Anfrage?"""
    ort = place_of(location).lower()
    if not ort:
        return True
    text = (query or "").lower()
    if re.search(r"(?<!\w)" + re.escape(ort) + r"(?!\w)", text):
        return True

    first = ort.split()[0]
    return bool(len(first) > 3 and re.search(r"(?<!\w)" + re.escape(first) + r"(?!\w)", text))


def with_place(query: str, location: str) -> str:
    """Die Anfrage mit dem Ort dahinter -- oder unveraendert.

    Der Ortsfilter war bisher eine Bitte im Systemtext: "baue den Ort in die
    Suchanfragen ein". Modelle tun das mal und mal nicht, und Subagenten sahen
    den Filter ueberhaupt nie. Hier passiert es mechanisch, an der einzigen
    Stelle, durch die jede Suche geht.
    """
    ort = place_of(location)
    query = " ".join((query or "").split())
    if not ort or not query or mentions_place(query, location):
        return query
    return f"{query} {ort}"


def variants(query: str, extra: int = 2) -> list[str]:
    """Die Anfrage plus bis zu *extra* andere Formulierungen.

    Die erste bleibt immer das Original -- das Modell hat sich etwas dabei
    gedacht, und manchmal ist der ganze Satz genau richtig. Dazu kommt die
    Stichwortfassung. Mehr raet aquaticy nicht: weitere Formulierungen kommen
    vom Modell selbst, das dafuer mehrere Anfragen auf einmal stellen kann --
    Semantik kann es, Wortlisten sind Handarbeit.
    """
    query = " ".join((query or "").split())
    if not query:
        return []
    out = [query]
    if extra <= 0 or '"' in query:
        return out
    candidate = keywords(query).strip()
    if re.search(r"[^\W\d_]", candidate) and candidate.lower() != query.lower():
        out.append(candidate)
    return out[: 1 + max(0, extra)][:MAX_VARIANTS]


def fuse(
    lists: Sequence[Iterable[SearchResult]],
    count: int,
    *,
    per_domain: int = PER_DOMAIN,
) -> list[SearchResult]:
    """Mehrere Trefferlisten zu einer machen (Reciprocal Rank Fusion).

    Jeder Treffer bekommt je Liste `1 / (RRF_K + Platz)` gutgeschrieben. Was
    mehrere Anfragen uebereinstimmend weit oben haben, steigt nach vorne --
    ohne dass Punktzahlen verschiedener Engines verglichen werden muessten,
    die ohnehin nichts miteinander zu tun haben.

    Danach wird die Domainvielfalt begrenzt: hoechstens *per_domain* Treffer
    je Seite, damit nicht ein Portal die Liste fuellt. Reicht es dann nicht
    fuer *count*, werden die uebriggebliebenen der Reihe nach nachgefuellt --
    lieber ein zweiter Treffer derselben Seite als eine halbe Liste.
    """
    scores: dict[str, float] = {}
    best: dict[str, SearchResult] = {}
    for results in lists:
        seen: set[str] = set()
        for result in results:
            if not (result.url or "").strip():
                continue
            # 16.0.0: Schreibweisen derselben Seite zaehlen als eine -- sonst teilen sich ihre
            # Stimmen auf, und sie steht mehrfach in der Liste.
            url = canonical_url(result.url)
            if url not in seen:
                scores[url] = scores.get(url, 0.0) + 1.0 / (RRF_K + len(seen) + 1)
                seen.add(url)
            keep = best.get(url)

            if keep is None or len(result.snippet or "") > len(keep.snippet or ""):
                if keep is not None and not (result.title or "").strip():
                    continue
                best[url] = result.model_copy()

    reihenfolge = sorted(best.items(), key=lambda eintrag: -scores[eintrag[0]])
    order = [eintrag[1] for eintrag in reihenfolge]
    picked: list[SearchResult] = []
    spare: list[SearchResult] = []
    per_host: dict[str, int] = {}
    for result in order:
        host = result.source_domain or domain_of(result.url)
        if per_host.get(host, 0) >= per_domain:
            spare.append(result)
            continue
        per_host[host] = per_host.get(host, 0) + 1
        picked.append(result)

    picked.extend(spare)
    picked = picked[:count]
    for position, result in enumerate(picked, start=1):
        result.rank = position
        result.source_domain = result.source_domain or domain_of(result.url)
    return picked

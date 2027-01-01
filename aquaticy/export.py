"""Rechercheergebnisse als HTML, Markdown oder CSV sichern."""

from __future__ import annotations

import contextlib
import csv
import html
import os
import re
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import httpx

from aquaticy import netguard, zeit
from aquaticy.models import Product

FORMATS = ("html", "md", "csv")


@contextmanager
def _atomic_output(path: Path) -> Iterator[Path]:
    from aquaticy.memory import secure_file

    descriptor, name = tempfile.mkstemp(prefix=".aquaticy-export-", dir=path.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        secure_file(temporary)
        yield temporary
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _unique_path(base: Path) -> Path:
    target = base
    counter = 1
    while True:
        try:
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(descriptor)
            return target
        except FileExistsError:
            counter += 1
            target = base.with_name(f"{base.stem}-{counter}{base.suffix}")


def write_copy(content: str, path: Path) -> Path:
    target = _unique_path(path)
    try:
        with _atomic_output(target) as temporary:
            temporary.write_text(content, encoding="utf-8")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


@dataclass
class Turn:
    """Ein Frage/Antwort-Paar samt Belegen."""

    question: str
    answer: str
    sources: list[dict[str, str]] = field(default_factory=list)
    products: list[Product] = field(default_factory=list)
    searches: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    created_at: datetime = field(default_factory=datetime.now)


def _slug(text: str, limit: int = 40) -> str:
    slug = re.sub(r"[^\w]+", "-", text.lower(), flags=re.UNICODE).strip("-")
    return (slug[:limit].rstrip("-")) or "recherche"


FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")


def csv_cell(value: object) -> object:
    """Entschaerft eine Zelle: Text, der wie eine Formel beginnt, bekommt ein ' davor.

    Zahlen bleiben Zahlen -- nur Text kann eine Formel sein.
    """
    if isinstance(value, str) and value.lstrip(" ").startswith(FORMULA_START):
        return "'" + value
    return value


class _SafeCsv:
    """Ein csv.writer, der jede Zelle entschaerft."""

    def __init__(self, writer: object) -> None:
        self._writer = writer

    def writerow(self, row: Sequence[object]) -> None:
        self._writer.writerow([csv_cell(zelle) for zelle in row])  # type: ignore[attr-defined]


def default_path(turns: list[Turn], fmt: str, directory: Path) -> Path:
    """Baut einen Dateinamen aus Zeitstempel und erster Frage."""
    stamp = zeit.jetzt().strftime("%Y%m%d-%H%M%S")
    topic = _slug(turns[0].question) if turns else "recherche"
    return directory / f"aquaticy-{stamp}-{topic}.{fmt}"


MAX_IMAGE_BYTES = 8_000_000


IMAGE_SUFFIXES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
                  "image/gif": ".gif", "image/avif": ".avif"}


def safe_link(url: object) -> str:
    """Eine Adresse, die als Link taugt: nur http(s) -- sonst leer (seit 9.5.16).

    Produkt- und Quellenadressen stammen aus fremden Seiten; ein
    ``javascript:``-Link im exportierten HTML liefe beim Klick lokal an.
    """
    text = str(url or "").strip()
    try:
        parsed = httpx.URL(text)
        schema = parsed.scheme.lower()
        # 16.4.5: .host wirft bei kaputtem Punycode erst hier -- der Export brach ab.
        rechner = parsed.host
    except (httpx.InvalidURL, TypeError, ValueError):
        return ""
    return text if schema in ("http", "https") and rechner else ""


def download_images(turns: list[Turn], directory: Path, timeout: float = 15.0) -> dict[str, str]:
    """Laedt Produktbilder in *directory* und gibt {url: dateiname} zurueck."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    mapping: dict[str, str] = {}

    counter = 0

    with netguard.image_client(timeout=timeout) as client:
        for turn in turns:
            for product in turn.products:
                url = product.image_url
                if not url or url in mapping:
                    continue
                try:
                    response = netguard.get(client, url, max_bytes=MAX_IMAGE_BYTES)
                    if response.status_code != 200:
                        continue
                    art = response.headers.get("content-type", "").split(";", 1)[0]
                    suffix = IMAGE_SUFFIXES.get(art.strip().lower(), "")
                    if not suffix:
                        continue
                    name = f"{_slug(product.name, 30)}-{counter}{suffix}"
                    counter += 1
                    target = _unique_path(directory / name)
                    try:
                        with _atomic_output(target) as temporary:
                            temporary.write_bytes(response.content)
                    except BaseException:
                        target.unlink(missing_ok=True)
                        raise
                    mapping[url] = target.name
                except (httpx.HTTPError, httpx.InvalidURL, OSError):
                    # 19.0.1: Eine kaputte Bildadresse ("https://[::1") oder eine volle Platte
                    # liess vorher den ganzen Export abstuerzen -- jetzt fehlt nur dieses Bild.
                    continue
    return mapping


def _md_text(text: object) -> str:
    """Linktext aus fremden Seiten: Klammern maskiert (9.5.34).

    Ein Seitentitel "Klick](javascript:alert(1))" baute sonst einen eigenen
    Link -- an safe_link vorbei.
    """
    return re.sub(r"([\\\[\]()<>`])", r"\\\1", " ".join(str(text or "").split()))


def _md_url(target: str) -> str:
    """Adresszeichen, die Markdown-Struktur bilden koennten, als URL-Daten erhalten."""
    return quote(target, safe="/:?#[]@!$&'*+,;=%~._-")


#: 20.2.4: "(?:<\s*)?" statt "<?\s*" -- sonst zaehlt derselbe Leerraum zweimal, und "](" mit
#: 98.000 Leerzeichen hielt den Export (und mit ihm den ganzen Server) Minuten lang an.
_SKRIPT_SCHEMA = (r"(?:<\s*)?(?:j\s*a\s*v\s*a\s*s\s*c\s*r\s*i\s*p\s*t|v\s*b\s*s\s*c\s*r\s*i\s*p\s*t"
                  r"|d\s*a\s*t\s*a|f\s*i\s*l\s*e)\s*:")
_LINK_ZIEL = re.compile(r"\]\(\s*" + _SKRIPT_SCHEMA, re.I)
_VERWEIS_ZIEL = re.compile(r"^(\s{0,3}\[[^\]\n]+\]:\s*)" + _SKRIPT_SCHEMA, re.I | re.M)
#: 20.2.5: Was nach "](" oder "]:" steht -- entschluesselt geprueft, denn Markdown liest dort
#: auch "javascript\:" und "&#106;avascript:" als Skript-Adresse.
_ZIEL_ANFANG = re.compile(r"(\]\(|\]:)([ \t]*\n?[ \t]*<?)([^\n]{0,200})")
_SCHEMA_ANFANG = re.compile(r"(?:javascript|vbscript|data|file):", re.I)
_ZAUN = re.compile(r"^( *)(`{3,}|~{3,})(.*)$")
#: Ein Zaun, der in einer Liste oder einem Zitat beginnt ("- ```") oder mit Tab eingerueckt ist.
_ZAUN_UNKLAR = re.compile(r"^[\s>*+\-\d.)]*(?:`{3,}|~{3,})")
_MAX_ZAUN_SCHRITTE = 200_000


def _md_block(text: object) -> str:
    """19.0.1: Frage und Antwort fuer die Markdown-Datei -- Markdown bleibt, HTML nicht.

    Die Antwort stammt vom Modell, das fremde Seiten liest. Vorher stand sie roh in der
    Datei: ``<img src=x onerror=...>`` oder ``[Klick](javascript:...)`` liefen in einem
    Markdown-Betrachter, der HTML zeigt. Jetzt beginnt ausserhalb von Code kein HTML-Tag
    mehr, und Links mit Skript-Schema zeigen ins Leere.

    20.2.5: Als Code zaehlt nur, was jeder Betrachter als Code liest. Vorher reichte ein "```"
    mitten in der Zeile oder ein maskiertes "\\`" -- alles danach blieb unbehandelt.
    """
    zeilen = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    code = _code_zeilen(zeilen)
    ergebnis: list[str] = []
    block: list[str] = []

    def fertig() -> None:
        if block:
            ergebnis.append(_text_block("\n".join(block)))
            block.clear()

    for zeile, ist_code in zip(zeilen, code, strict=True):
        if ist_code:
            fertig()
            ergebnis.append(zeile)
        else:
            block.append(zeile)
    fertig()
    return "\n".join(ergebnis)


def _code_zeilen(zeilen: list[str]) -> list[bool]:
    """Welche Zeilen sicher in einem Codeblock stehen. Ab der ersten unklaren Stelle: keine mehr.

    Sicher ist ein Block mit Anfang und Ende auf eigenen, gleich eingerueckten Zeilen, dessen
    Inhalt mindestens so weit eingerueckt ist (sonst endet er in einer Liste schon vorher).
    """
    code = [False] * len(zeilen)
    stelle = schritte = 0
    while stelle < len(zeilen):
        zeile = zeilen[stelle]
        treffer = _ZAUN.match(zeile)
        if treffer is None:
            if _ZAUN_UNKLAR.match(zeile):
                return code
            stelle += 1
            continue
        einzug, zaun, rest = len(treffer[1]), treffer[2], treffer[3]
        if zaun[0] == "`" and "`" in rest:  # "```a``` b" ist kein Zaun, sondern Text
            stelle += 1
            continue
        ende = None
        for j in range(stelle + 1, len(zeilen)):
            schritte += 1
            inhalt = zeilen[j]
            if schritte > _MAX_ZAUN_SCHRITTE or (
                    inhalt.strip() and len(inhalt) - len(inhalt.lstrip(" ")) < einzug):
                break
            schluss = _ZAUN.match(inhalt)
            if schluss is None or schluss[2][0] != zaun[0] or schluss[3].strip():
                if "\t" in inhalt[:einzug + 4] and _ZAUN_UNKLAR.match(inhalt):
                    break
                continue
            if len(schluss[2]) < len(zaun):
                continue
            gleich = schluss[2] == zaun and zaun[0] == "`"
            if len(schluss[1]) == einzug and (einzug <= 3 or gleich):
                ende = j
            break
        if ende is None or (einzug > 3 and not _eindeutig(zeilen, stelle, ende)):
            return code
        code[stelle:ende + 1] = [True] * (ende + 1 - stelle)
        stelle = ende + 1
    return code


def _eindeutig(zeilen: list[str], stelle: int, ende: int) -> bool:
    """Ein Zaun mit vier und mehr Leerzeichen steht in einer Liste -- oder er setzt nur den
    Absatz davor fort. Dann zaehlen seine ` als Code in der Zeile, und jedes weitere ` stoert."""
    inhalt = zeilen[stelle + 1:ende]
    if any("```" in z for z in inhalt):
        return False
    oben = stelle - 1
    if oben >= 0 and zeilen[oben].strip() and not all(z.strip() for z in inhalt):
        return False  # die Leerzeile beendet den Absatz, bevor sich der Zaun schliesst
    while oben >= 0 and zeilen[oben].strip():
        if "`" in zeilen[oben]:
            return False
        oben -= 1
    unten = ende + 1
    while unten < len(zeilen) and zeilen[unten].strip():
        if "`" in zeilen[unten]:
            return False
        unten += 1
    return True


def _text_block(text: str) -> str:
    """Text ausserhalb von Codebloecken: Links pruefen, HTML-Tags maskieren.

    Kurzer Code in der Zeile (`<div>`) bleibt, wenn die Zeile eindeutig ist: kein Rest eines
    offenen ` im selben Absatz und kein | darin (in einer Tabelle endet dort die Zelle).
    """
    text = _LINK_ZIEL.sub("](#", text)
    text = _VERWEIS_ZIEL.sub(r"\1#", text)
    text = _ZIEL_ANFANG.sub(_ziel_entschaerfen, text)
    absaetze = re.split(r"(\n[ \t]*\n)", text)
    for nummer in range(0, len(absaetze), 2):
        zeilen = [_zeile_mit_code(z) for z in absaetze[nummer].split("\n")]
        # Ein offenes ` kann ueber Zeilen reichen, und manche Betrachter lesen dann auch die
        # geschlossenen davor als Text. Deshalb zaehlt der Absatz ganz oder gar nicht.
        absaetze[nummer] = (_ohne_tags(absaetze[nummer]) if any(z is None for z in zeilen)
                            else "\n".join(z for z in zeilen if z is not None))
    return "".join(absaetze)


def _ohne_tags(text: str) -> str:
    """Maskiert jedes "<", das ein Tag beginnen koennte -- ausser es ist schon maskiert.

    20.2.5: Aus "\\<img ...>" machte ein weiterer Backslash "\\\\<img ...>": ein maskierter
    Backslash und dahinter ein lebendiges Tag.
    """
    return re.sub(r"(\\*)<(?=[A-Za-z/!?])",
                  lambda m: m[0] if len(m[1]) % 2 else f"{m[1]}\\<", text)


def _zeile_mit_code(zeile: str) -> str | None:
    """Eine Zeile mit `Code`, Tags davor und dahinter maskiert -- None, wenn sie unklar ist."""
    teile: list[str] = []
    ab = 0
    laeufe = [(m.start(), len(m[0])) for m in re.finditer(r"`+", zeile)]
    nummer = 0
    while nummer < len(laeufe):
        start, laenge = laeufe[nummer]
        davor = zeile[:start]
        if (len(davor) - len(davor.rstrip("\\"))) % 2:  # maskiert: \\` ist kein Code
            return None
        partner = next((n for n in range(nummer + 1, len(laeufe)) if laeufe[n][1] == laenge), None)
        if partner is None or "|" in zeile[start:laeufe[partner][0]]:
            return None
        ende = laeufe[partner][0] + laenge
        teile.append(_ohne_tags(zeile[ab:start]) + zeile[start:ende])
        ab = ende
        nummer = partner + 1
    return "".join(teile) + _ohne_tags(zeile[ab:])


def _ziel_entschaerfen(treffer: re.Match[str]) -> str:
    """Setzt ein # vor eine verkleidete Skript-Adresse -- dann zeigt der Link ins Leere."""
    ziel = html.unescape(html.unescape(treffer[3]))
    ziel = re.sub(r"\\(?=[!-/:-@\[-`{-~])", "", ziel)
    ziel = re.sub(r"[\x00-\x20\x7f-\xa0\u200b-\u200f\u2028\u2029\ufeff<]+", "", ziel)
    if _SCHEMA_ANFANG.match(ziel):
        return f"{treffer[1]}#{treffer[3]}"
    return treffer[0]


def to_markdown(turns: list[Turn], image_map: dict[str, str] | None = None) -> str:
    """Markdown mit Bild-Links."""
    image_map = image_map or {}
    lines: list[str] = ["# aquaticy-Recherche", ""]
    lines.append(f"_{zeit.jetzt().strftime('%d.%m.%Y %H:%M')}_")
    lines.append("")

    for turn in turns:
        lines.append(f"## {_md_block(' '.join(str(turn.question or '').split()))}")
        lines.append("")
        lines.append(_md_block(turn.answer.strip()))
        lines.append("")

        for product in turn.products:
            lines.append(f"### {_md_text(product.name)}")
            if product.image_url:
                target = image_map.get(product.image_url) or safe_link(product.image_url)
                if target:
                    lines.append(f"![{_md_text(product.name)}]({_md_url(target)})")
                    lines.append("")
            lines.append(f"- **Preis:** {_md_text(product.price_display())}")
            if product.rating is not None:
                lines.append(f"- **Bewertung:** {product.rating}")
            if product.availability:
                lines.append(f"- **Verfügbarkeit:** {_md_text(product.availability)}")
            for key, value in product.specs.items():
                lines.append(f"- **{_md_text(key)}:** {_md_text(value)}")
            label = product.source_domain or safe_link(product.url) or 'Quelle'
            lines.append(f"- **Quelle:** [{_md_text(label)}]"
                         f"({_md_url(safe_link(product.url))})")
            lines.append("")

        if turn.searches:
            # 20.2.4: Eine Suchanfrage mit ` beendete den Code-Teil. Was danach kam, war HTML.
            lines.append("**Suchanfragen:** " + ", ".join(
                "`" + " ".join(str(q).split()).replace("`", "'") + "`" for q in turn.searches))
            lines.append("")
        if turn.sources:
            lines.append("**Gelesene Quellen:**")
            for source in turn.sources:
                title = source.get("title") or source.get("url", "")
                target = _md_url(safe_link(source.get("url", "")))
                lines.append(f"- [{_md_text(title)}]({target})")
            lines.append("")
        if turn.skipped:
            lines.append("**Übersprungen:**")
            for url, reason in turn.skipped.items():
                lines.append(f"- {_md_text(url)} — {_md_text(reason)}")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


HTML_STYLE = """
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
       max-width: 62rem; margin: 0 auto; padding: 2rem 1.25rem 4rem;
       line-height: 1.6; background: #fbfbfa; color: #1c1c1a; }
@media (prefers-color-scheme: dark) { body { background: #17171a; color: #e9e9e6; }
  .card, .turn { background: #202024; border-color: #33333a; }
  th { background: #26262b; } a, .price { color: #a4c6e8; } }
h1 { font-size: 1.6rem; margin-bottom: .2rem; }
h2 { font-size: 1.25rem; margin-top: 2.5rem; }
.meta { color: #77776f; font-size: .85rem; }
.turn { background: #fff; border: 1px solid #e6e6e0; border-radius: .75rem;
        padding: 1.25rem 1.5rem; margin: 1rem 0 2rem; }
.answer { white-space: pre-wrap; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(17rem, 1fr));
         gap: 1rem; margin: 1.5rem 0; }
.card { background: #fff; border: 1px solid #e6e6e0; border-radius: .75rem;
        padding: 1rem; }
.card img { width: 100%; height: 11rem; object-fit: contain; background: #f4f4f0;
            border-radius: .5rem; }
.card h3 { font-size: 1rem; margin: .75rem 0 .25rem; }
.price { font-weight: 700; color: #374760; }
table { border-collapse: collapse; width: 100%; margin: .75rem 0; font-size: .9rem;
        display: block; overflow-x: auto; }
th, td { border: 1px solid #e6e6e0; padding: .4rem .6rem; text-align: left;
         vertical-align: top; }
th { background: #f4f4f0; font-weight: 600; }
ul { padding-left: 1.2rem; }
.skip { color: #a06b00; font-size: .9rem; }
code { background: #efefe9; padding: .1rem .3rem; border-radius: .25rem; }
@media (prefers-color-scheme: dark) {
  .card, .turn { background: #202024; border-color: #33333a; }
  th { background: #26262b; }
  code { background: #2a2a30; }
}
"""


def _e(value: object) -> str:
    return html.escape(str(value if value is not None else ""))


def _spec_matrix(products: list[Product]) -> tuple[list[str], list[list[str]]]:
    keys: list[str] = []
    for product in products:
        for key in product.specs:
            if key not in keys:
                keys.append(key)
    rows = [[product.specs.get(key, "–") for product in products] for key in keys]
    return keys, rows


def to_html(turns: list[Turn], image_map: dict[str, str] | None = None) -> str:
    """Eigenstaendige HTML-Datei mit Produktbildern, Specs-Tabelle und Links."""
    image_map = image_map or {}
    parts: list[str] = [
        "<!doctype html>",
        '<html lang="de"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>aquaticy-Recherche</title>",
        f"<style>{HTML_STYLE}</style></head><body>",
        "<h1>aquaticy-Recherche</h1>",
        f'<p class="meta">{_e(zeit.jetzt().strftime("%d.%m.%Y %H:%M"))}</p>',
    ]

    for turn in turns:
        parts.append('<section class="turn">')
        parts.append(f"<h2>{_e(turn.question)}</h2>")
        parts.append(f'<div class="answer">{_e(turn.answer.strip())}</div>')

        if turn.products:
            parts.append('<div class="cards">')
            for product in turn.products:
                parts.append('<article class="card">')
                src = (image_map.get(product.image_url) or safe_link(product.image_url)
                       if product.image_url else "")
                if src:
                    parts.append(f'<img src="{_e(src)}" alt="{_e(product.name)}" loading="lazy">')
                parts.append(f"<h3>{_e(product.name)}</h3>")
                parts.append(f'<p class="price">{_e(product.price_display())}</p>')
                if product.rating is not None:
                    parts.append(f"<p>Bewertung: {_e(product.rating)}</p>")
                if product.specs:
                    parts.append("<table>")
                    for key, value in product.specs.items():
                        parts.append(f"<tr><th>{_e(key)}</th><td>{_e(value)}</td></tr>")
                    parts.append("</table>")
                parts.append(
                    f'<p><a href="{_e(safe_link(product.url))}" rel="noopener noreferrer">'
                    f"{_e(product.source_domain or safe_link(product.url) or 'Quelle')}</a></p>"
                )
                parts.append("</article>")
            parts.append("</div>")

            if len(turn.products) > 1:
                keys, rows = _spec_matrix(turn.products)
                parts.append("<h3>Vergleich</h3><table><tr><th></th>")
                parts.extend(f"<th>{_e(product.name)}</th>" for product in turn.products)
                parts.append("</tr>")
                parts.append(
                    "<tr><th>Preis</th>"
                    + "".join(f"<td>{_e(p.price_display())}</td>" for p in turn.products)
                    + "</tr>"
                )
                for key, row in zip(keys, rows, strict=True):
                    parts.append(
                        f"<tr><th>{_e(key)}</th>"
                        + "".join(f"<td>{_e(cell)}</td>" for cell in row)
                        + "</tr>"
                    )
                parts.append("</table>")

        if turn.searches:
            queries = ", ".join(f"<code>{_e(query)}</code>" for query in turn.searches)
            parts.append(f'<p class="meta">Suchanfragen: {queries}</p>')
        if turn.sources:
            parts.append("<h3>Gelesene Quellen</h3><ul>")
            for source in turn.sources:
                url = source.get("url", "")
                title = source.get("title") or url
                parts.append(f'<li><a href="{_e(safe_link(url))}" rel="noopener noreferrer">'
                             f"{_e(title)}</a></li>")
            parts.append("</ul>")
        if turn.skipped:
            items = "".join(
                f"<li>{_e(url)} — {_e(reason)}</li>" for url, reason in turn.skipped.items()
            )
            parts.append(f'<p class="skip">Übersprungen:</p><ul class="skip">{items}</ul>')
        parts.append("</section>")

    parts.append("</body></html>")
    return "\n".join(parts)


def write_csv(turns: list[Turn], path: Path) -> Path:
    with _atomic_output(path) as temporary:
        _write_csv(turns, temporary)
    return path


def _write_csv(turns: list[Turn], path: Path) -> Path:
    """Eine Zeile je Produkt; Specs werden zu Spalten."""
    products = [product for turn in turns for product in turn.products]
    spec_keys: list[str] = []
    for product in products:
        for key in product.specs:
            if key not in spec_keys:
                spec_keys.append(key)

    header = [
        "name",
        "preis",
        "waehrung",
        "bewertung",
        "verfuegbarkeit",
        "bild_url",
        "quelle",
        "url",
        *spec_keys,
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = _SafeCsv(csv.writer(handle))
        if not products:
            writer.writerow(["frage", "antwort", "quellen"])
            for turn in turns:
                writer.writerow(
                    [
                        turn.question,
                        turn.answer,
                        " | ".join(source.get("url", "") for source in turn.sources),
                    ]
                )
            return path
        writer.writerow(header)
        for product in products:
            writer.writerow(
                [
                    product.name,
                    product.price or "",
                    product.currency or "",
                    product.rating if product.rating is not None else "",
                    product.availability or "",
                    product.image_url or "",
                    product.source_domain,
                    product.url,
                    *[product.specs.get(key, "") for key in spec_keys],
                ]
            )
    return path


def export(
    turns: list[Turn],
    fmt: str,
    path: Path | None = None,
    directory: Path | None = None,
    with_images: bool = False,
) -> Path:
    """Schreibt die Recherche im gewuenschten Format und gibt den Pfad zurueck.

    Raises:
        ValueError: Bei unbekanntem Format oder leerer Recherche.
    """
    fmt = (fmt or "").lower().lstrip(".")
    if fmt not in FORMATS:
        raise ValueError(f"Unbekanntes Format '{fmt}'. Möglich: {', '.join(FORMATS)}")
    if not turns:
        raise ValueError("Es gibt noch nichts zu exportieren.")

    target = path or default_path(turns, fmt, directory or Path.cwd())
    target.parent.mkdir(parents=True, exist_ok=True)
    if path is None:
        target = _unique_path(target)
    try:
        image_map: dict[str, str] = {}
        if with_images and fmt in ("html", "md"):
            asset_dir = target.with_suffix("") / "bilder"
            image_map = {

                url: (Path(asset_dir.parent.name) / "bilder" / name).as_posix()
                for url, name in download_images(turns, asset_dir).items()
            }

        if fmt == "csv":
            return write_csv(turns, target)
        content = to_html(turns, image_map) if fmt == "html" else to_markdown(turns, image_map)
        with _atomic_output(target) as temporary:
            temporary.write_text(content, encoding="utf-8")
        return target
    except BaseException:
        if path is None:
            with contextlib.suppress(OSError):
                target.unlink()
        raise

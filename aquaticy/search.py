"""Websuche hinter einer einzigen Funktion.

Voreinstellung ist eine **schluessellose Metasuche** ueber offene Engines
(DuckDuckGo, Mojeek, Startpage, Brave-HTML, Yahoo, Wikipedia) -- nichts davon
braucht einen API-Key oder ein Konto.

Wer lieber eine eigene Instanz betreibt, nimmt `searxng`; wer kommerzielle
APIs mag, `brave` oder `tavily`. Ein Wechsel aendert nur diese Datei --
`search_web()` bleibt fuer den Rest identisch.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from aquaticy.models import SearchResult, canonical_url, domain_of
from aquaticy.queries import fuse

STAGGER_SECONDS = 0.35


OPEN_ENGINES = ("duckduckgo", "mojeek", "startpage", "brave", "yahoo", "wikipedia")


KEYLESS_BACKENDS = ("duckduckgo", "ddg", "open", "searxng")


OPEN_BACKEND_NAMES = frozenset({"duckduckgo", "ddg", "open"})


class _DuckDuckGoHTML(HTMLParser):
    """Liest die kleine HTML-Ergebnisliste ohne einen weiteren Parser.

    Dieser Weg ist absichtlich schlicht: Er ist nur der Ausweichweg, wenn
    `ddgs` und damit dessen Rust-/HTTP2-Client von einem Server ohne sauberen
    TLS-Abschluss getrennt wurde.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._field = ""
        self._depth = 0
        self._item: dict[str, str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = (dict(attrs).get("class") or "").split()
        if tag == "a" and "result__a" in classes:
            href = dict(attrs).get("href") or ""
            self._item = {"title": "", "url": _result_url(href), "snippet": ""}
            self._field, self._depth = "title", 1
        elif self._item is not None and "result__snippet" in classes:
            self._field, self._depth = "snippet", 1
        elif self._field and tag not in _LEERE_TAGS:
            self._depth += 1

    def handle_endtag(self, tag: str) -> None:
        if not self._field or tag in _LEERE_TAGS:
            return
        self._depth -= 1
        if self._depth > 0:
            return
        if self._field == "title" and self._item and self._item["url"]:
            self.results.append(self._item)
        self._field = ""

    def handle_data(self, data: str) -> None:
        if self._field and self._item is not None:
            self._item[self._field] += data


_LEERE_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
                         "meta", "source", "track", "wbr"})


def _result_url(value: str) -> str:
    """Entpackt DuckDuckGos Weiterleitungs-URL, falls eine geliefert wird."""
    value = unescape(value).strip()
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    host = (parsed.hostname or "").lower().rstrip(".")
    if host == "duckduckgo.com" or host.endswith(".duckduckgo.com"):
        if parsed.path.startswith("/l/"):
            return (parse_qs(parsed.query).get("uddg") or [""])[0]
        if parsed.path == "/y.js":
            return ""  # 20.2.5: Werbung ist kein Treffer
    return value


def _search_duckduckgo_html(query: str, options: SearchOptions) -> list[SearchResult]:
    """HTTP/1.1-Ausweichsuche fuer defekte HTTP/2-/TLS-Verbindungen."""
    response = httpx.get(
        "https://html.duckduckgo.com/html/",
        params={"q": query, "kl": _ddg_region(options.country, options.lang)},
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": "Mozilla/5.0 (compatible; Aquaticy/9.2)",
        },
        timeout=20,
        follow_redirects=True,
    )
    response.raise_for_status()
    from aquaticy.zeichensatz import lesen

    parser = _DuckDuckGoHTML()
    parser.feed(lesen(response.content, response.headers.get("content-type", "")))
    parsed = [
        SearchResult(
            title=item["title"].strip(), url=item["url"].strip(), snippet=item["snippet"].strip()
        )
        for item in parser.results
        if item["title"].strip() and item["url"].strip()
    ]
    if not parsed:
        raise SearchError("DuckDuckGo lieferte keine lesbaren Treffer.")
    return parsed[: max(options.count, 5)]


def _region(country: str, lang: str) -> str:
    """`de` + `de` -> `de-de`, wie es die Engines als Region erwarten."""
    country = (country or "de").lower()
    lang = (lang or country).lower()
    return f"{country}-{lang}"


#: Die Regionen der DuckDuckGo-Seite (kl): Land-Sprache in der Schreibweise von DuckDuckGo.
DDG_REGIONEN = frozenset({
    "ar-es", "at-de", "au-en", "be-fr", "be-nl", "br-pt", "bg-bg", "ca-en", "ca-fr", "ch-de",
    "ch-fr", "ch-it", "cl-es", "cn-zh", "co-es", "cz-cs", "de-de", "dk-da", "ee-et", "es-ca",
    "es-es", "fi-fi", "fr-fr", "gr-el", "hk-tzh", "hr-hr", "hu-hu", "id-en", "id-id", "ie-en",
    "il-he", "in-en", "it-it", "jp-jp", "kr-kr", "lt-lt", "lv-lv", "mx-es", "my-en", "my-ms",
    "nl-nl", "no-no", "nz-en", "pe-es", "ph-en", "ph-tl", "pl-pl", "pt-pt", "ro-ro", "ru-ru",
    "se-sv", "sg-en", "sk-sk", "sl-sl", "th-th", "tr-tr", "tw-tzh", "ua-uk", "uk-en", "us-en",
    "us-es", "vn-vi", "xa-ar", "xa-en", "xl-es", "za-en",
})
#: Wo DuckDuckGo andere Kuerzel nimmt als ISO.
_DDG_LAND = {"gb": "uk"}
_DDG_SPRACHE = {"ja": "jp", "ko": "kr"}


def _ddg_region(country: str, lang: str) -> str:
    """Die kl-Angabe fuer DuckDuckGo: das Paar, wenn es das dort gibt -- sonst die Region
    des Landes, sonst ``wt-wt`` (ohne Region). Aus `de` + `ja` wird so `de-de` statt `de-ja`."""
    land = (country or "de").lower()
    land = _DDG_LAND.get(land, land)
    sprache = (lang or land).lower()
    paar = f"{land}-{_DDG_SPRACHE.get(sprache, sprache)}"
    if paar in DDG_REGIONEN:
        return paar
    return next((r for r in sorted(DDG_REGIONEN) if r.startswith(land + "-")), "wt-wt")


class SearchError(RuntimeError):
    """Die Suche konnte nicht ausgefuehrt werden."""


@dataclass(slots=True)
class SearchOptions:
    """Alles, was ein Backend ausser der Anfrage noch braucht."""

    count: int = 8
    country: str = "de"
    lang: str = "de"

    api_key: str | None = None

    engines: str = ""

    instance_url: str = ""

    notes: list[str] = field(default_factory=list)


def _dedupe(results: list[SearchResult], count: int) -> list[SearchResult]:
    """Doppelte URLs entfernen und Raenge neu vergeben."""
    seen: set[str] = set()
    out: list[SearchResult] = []
    for result in results:
        url = result.url.strip()
        schluessel = canonical_url(url)  # 16.0.0: dieselbe Seite in anderer Schreibweise
        if not url or schluessel in seen:
            continue
        seen.add(schluessel)
        result.rank = len(out) + 1
        result.source_domain = result.source_domain or domain_of(url)
        out.append(result)
        if len(out) >= count:
            break
    return out


def _search_open(query: str, options: SearchOptions) -> list[SearchResult]:
    """Metasuche ueber offene Engines -- kein API-Key, kein Konto.

    `ddgs` fragt mehrere Suchmaschinen per HTML ab und mischt die Treffer.
    Faellt eine Engine aus (Rate-Limit, Umbau), uebernehmen die anderen.
    """
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    engines = [name.strip() for name in (options.engines or "").split(",") if name.strip()]
    unknown = [name for name in engines if name not in OPEN_ENGINES]
    if unknown:
        raise SearchError(
            f"Unbekannte Engine(s): {', '.join(unknown)}. "
            f"Verfügbar ohne Key: {', '.join(OPEN_ENGINES)}"
        )
    backend = ",".join(engines) if engines else "auto"

    try:
        raw = DDGS(timeout=20).text(
            query,
            region=_region(options.country, options.lang),
            safesearch="moderate",
            max_results=max(options.count, 5),
            backend=backend,
        )
    except DDGSException as exc:
        try:
            return _search_duckduckgo_html(query, options)
        except (httpx.HTTPError, SearchError) as fallback:
            raise SearchError(
                f"Suche fehlgeschlagen: {exc}\n"
                f"Auch der HTTP/1.1-Ausweichweg war nicht erreichbar: {fallback}. "
                f"Einzelne Engines lassen sich mit AQUATICY_SEARCH_ENGINES gezielt wählen "
                f"(verfügbar: {', '.join(OPEN_ENGINES)}), oder du nimmst mit "
                "AQUATICY_SEARCH_BACKEND=searxng eine eigene Instanz."
            ) from exc

    return [
        SearchResult(
            title=_plain(item.get("title")),
            url=(item.get("href") or item.get("url") or "").strip(),
            snippet=(item.get("body") or item.get("description") or "").strip(),
        )
        for item in raw
    ]


def _search_searxng(query: str, options: SearchOptions) -> list[SearchResult]:
    """SearXNG -- freie Metasuchmaschine, selbst hostbar, ohne Key.

    Die Instanz muss die JSON-Ausgabe erlauben (in `settings.yml` unter
    `search.formats` den Eintrag `json` ergaenzen). Bei eigenen Instanzen ist
    das eine Zeile; viele oeffentliche Instanzen haben JSON abgeschaltet.
    """
    base = (options.instance_url or os.environ.get("AQUATICY_SEARXNG_URL", "")).strip()
    if not base:
        raise SearchError(
            "AQUATICY_SEARXNG_URL fehlt. Trage die Adresse deiner SearXNG-Instanz ein, "
            "z.B. http://localhost:8080 -- eine eigene läuft mit "
            "`docker run -p 8080:8080 searxng/searxng`."
        )

    try:
        response = httpx.get(
            f"{base.rstrip('/')}/search",
            params={
                "q": query,
                "format": "json",
                "language": (options.lang or "de").lower(),
                "categories": "general",
                "safesearch": 1,
            },
            headers={"Accept": "application/json"},
            timeout=25,
            follow_redirects=True,
        )
    except httpx.HTTPError as exc:
        raise SearchError(f"SearXNG unter {base} nicht erreichbar: {exc}") from exc

    if response.status_code == 403:
        raise SearchError(
            f"SearXNG unter {base} lehnt die Anfrage ab (403). Meist ist die JSON-Ausgabe "
            "abgeschaltet -- ergaenze in der settings.yml unter `search.formats` den "
            "Eintrag `json`."
        )
    if response.status_code != 200:
        raise SearchError(f"SearXNG antwortete mit {response.status_code}")

    try:
        payload = response.json().get("results", [])
    except ValueError as exc:
        raise SearchError(
            f"SearXNG unter {base} lieferte kein JSON. Aktiviere `json` in "
            "`search.formats` der settings.yml."
        ) from exc

    return [
        SearchResult(
            title=_plain(item.get("title")),
            url=(item.get("url") or "").strip(),
            snippet=_plain(item.get("content")),
        )
        for item in payload
    ]


def _plain(value: Any) -> str:
    class Text(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.parts: list[str] = []

        def handle_data(self, data: str) -> None:
            self.parts.append(data)

        def handle_starttag(self, tag: str, attrs: Any) -> None:
            if tag in {"p", "br", "div", "li"}:
                self.parts.append(" ")

        def handle_endtag(self, tag: str) -> None:
            if tag in {"p", "br", "div", "li"}:
                self.parts.append(" ")

    parser = Text()
    parser.feed(str(value or ""))
    parser.close()
    return " ".join("".join(parser.parts).split())


def _search_brave(query: str, options: SearchOptions) -> list[SearchResult]:
    key = options.api_key if options.api_key is not None else os.environ.get(
        "BRAVE_API_KEY", "")
    if not key:
        raise SearchError("BRAVE_API_KEY fehlt -- setze ihn per `aquaticy setup`.")
    response = httpx.get(
        "https://api.search.brave.com/res/v1/web/search",
        params={
            "q": query,
            "count": min(max(options.count, 1), 20),
            "country": (options.country or "de").upper(),
            "search_lang": (options.lang or "de").strip().lower(),
        },
        headers={"Accept": "application/json", "X-Subscription-Token": key},
        timeout=20,
    )
    if response.status_code != 200:
        raise SearchError(f"Brave-Suche antwortete mit {response.status_code}")
    payload = response.json().get("web", {}).get("results", [])
    return [
        SearchResult(
            title=_plain(item.get("title")),
            url=(item.get("url") or "").strip(),
            snippet=_plain(item.get("description")),
        )
        for item in payload
    ]


def _search_tavily(query: str, options: SearchOptions) -> list[SearchResult]:
    key = options.api_key if options.api_key is not None else os.environ.get(
        "TAVILY_API_KEY", "")
    if not key:
        raise SearchError("TAVILY_API_KEY fehlt -- setze ihn per `aquaticy setup`.")
    response = httpx.post(
        "https://api.tavily.com/search",
        json={"api_key": key, "query": query, "max_results": min(max(options.count, 1), 20)},
        timeout=25,
    )
    if response.status_code != 200:
        raise SearchError(f"Tavily-Suche antwortete mit {response.status_code}")
    return [
        SearchResult(
            title=_plain(item.get("title")),
            url=(item.get("url") or "").strip(),
            snippet=_plain(item.get("content")),
        )
        for item in response.json().get("results", [])
    ]


Backend = Callable[[str, SearchOptions], list[SearchResult]]

BACKENDS: dict[str, Backend] = {
    "duckduckgo": _search_open,
    "ddg": _search_open,
    "open": _search_open,
    "searxng": _search_searxng,
    "brave": _search_brave,
    "tavily": _search_tavily,
}


def search_web(
    query: str,
    count: int = 8,
    country: str = "de",
    lang: str = "de",
    *,
    backend: str = "duckduckgo",
    api_key: str | None = None,
    engines: str = "",
    instance_url: str = "",
) -> list[SearchResult]:
    """Schickt *query* an die konfigurierte Suchmaschine.

    Args:
        query: Die Suchanfrage.
        count: Gewuenschte Trefferzahl (1--20).
        country: ISO-Laendercode fuer den Ortsfilter der API.
        lang: ISO-Sprachcode.
        backend: Name aus :data:`BACKENDS`. Ohne Key laufen `open`
            (Metasuche, Default) und `searxng` (eigene Instanz).
        api_key: Der Key. ``None`` = aus der Umgebung; ein Text (auch leer) gilt
            genau so -- ein Konto ohne eigenen Key bekommt nie den des Servers.
        engines: Komma-Liste offener Engines, z.B. `"duckduckgo,mojeek"`.
        instance_url: Basis-URL der SearXNG-Instanz.

    Raises:
        SearchError: Wenn das Backend unbekannt ist oder die Suche scheitert.
    """
    query = query.strip()
    if not query:
        return []
    count = min(max(int(count or 8), 1), 20)
    runner = BACKENDS.get((backend or "duckduckgo").lower())
    if runner is None:
        raise SearchError(
            f"Unbekannte Suchmaschine '{backend}'. Verfügbar: {', '.join(sorted(BACKENDS))} "
            f"(ohne Key: {', '.join(KEYLESS_BACKENDS)})"
        )
    options = SearchOptions(
        count=count,
        country=country,
        lang=lang,
        api_key=api_key,
        engines=engines,
        instance_url=instance_url,
    )
    try:
        roh = runner(query, options)
    except SearchError:
        raise
    except (httpx.HTTPError, ValueError, AttributeError, TypeError, KeyError) as exc:
        raise SearchError(f"Die Suche ist gerade gestört ({type(exc).__name__}).") from exc
    return _dedupe(roh, count)


def search_news(
    query: str,
    count: int = 8,
    country: str = "de",
    lang: str = "de",
) -> list[SearchResult]:
    """Sucht in Nachrichten -- immer ueber die offene Metasuche, ohne Key.

    Fuer "was ist diese Woche passiert" liefert die normale Websuche zu viel
    Altes; die News-Vertikale sortiert nach Aktualitaet und traegt ein Datum.

    Raises:
        SearchError: Wenn keine Engine erreichbar ist.
    """
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException

    query = query.strip()
    if not query:
        return []
    count = min(max(int(count or 8), 1), 20)
    try:
        raw = DDGS(timeout=20).news(
            query,
            region=_region(country, lang),
            safesearch="moderate",
            max_results=max(count, 5),
        )
    except DDGSException as exc:
        raise SearchError(f"News-Suche fehlgeschlagen: {exc}") from exc

    results = []
    for item in raw:
        snippet = (item.get("body") or item.get("excerpt") or "").strip()
        date = (item.get("date") or "").strip()
        source = (item.get("source") or "").strip()
        prefix = " · ".join(part for part in (date[:10], source) if part)
        results.append(
            SearchResult(
                title=_plain(item.get("title")),
                url=(item.get("url") or item.get("href") or "").strip(),
                snippet=f"[{prefix}] {snippet}" if prefix else snippet,
            )
        )
    return _dedupe(results, count)


def search_broadly(
    queries: Sequence[str],
    count: int,
    runner: Callable[[str, int], list[SearchResult]],
    *,
    stagger: float = STAGGER_SECONDS,
) -> tuple[list[SearchResult], list[str]]:
    """Mehrere Anfragen auf einmal stellen und die Listen mischen.

    Welche Suchmaschine dahintersteckt, ist hier egal -- *runner* nimmt eine
    Anfrage samt Trefferzahl und liefert eine Liste. Diese Funktion kuemmert
    sich nur um das Nebeneinander und das Mischen.

    Die Anfragen laufen parallel, aber leicht versetzt: gleichzeitig
    losgeschickt handelt man sich bei den offenen Engines schnell ein
    Rate-Limit ein, und dann hat man statt drei Listen gar keine. Der Versatz
    kostet ein paar Zehntelsekunden und spart den Aerger.

    Faellt eine Anfrage aus, zaehlen die anderen trotzdem; erst wenn *keine*
    durchkommt, fliegt der Fehler nach oben.

    Returns:
        Die gemischte Trefferliste und die Anfragen, die etwas geliefert haben.

    Raises:
        SearchError: Wenn keine einzige Anfrage durchkam.
    """
    wanted = [query.strip() for query in queries if query and query.strip()]
    if not wanted:
        return [], []
    if len(wanted) == 1:
        return runner(wanted[0], count), wanted

    per_query = min(count + 4, 20)

    def one(position: int, query: str) -> list[SearchResult]:
        if position and stagger > 0:
            time.sleep(position * stagger)
        return runner(query, per_query)

    lists: list[list[SearchResult]] = []
    problems: list[str] = []
    used: set[str] = set()
    with ThreadPoolExecutor(max_workers=len(wanted)) as pool:
        jobs = {pool.submit(one, i, q): q for i, q in enumerate(wanted)}
        for job in as_completed(jobs):
            try:
                lists.append(job.result())
            except SearchError as exc:
                problems.append(str(exc))
            else:
                used.add(jobs[job])

    if not lists:
        raise SearchError(problems[0] if problems else "Keine Suchanfrage kam durch.")
    return fuse(lists, count), [query for query in wanted if query in used]

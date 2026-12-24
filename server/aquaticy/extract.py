"""Strukturierte Produktdaten aus HTML ziehen.

Reihenfolge der Quellen (die erste, die etwas liefert, gewinnt -- fehlende
Felder werden aus den nachfolgenden Quellen aufgefuellt):

1. JSON-LD (`<script type="application/ld+json">`, `@type: Product`)
2. Open-Graph-Tags (`og:image`, `og:title`, `product:price:amount`)
3. Microdata (`itemprop="image"`, `itemprop="price"`)
4. Spec-Tabellen (`<table>` / `<dl>` unter "Technische Daten" o.ae.)

Ein LLM-Fallback existiert zusaetzlich in :mod:`aquaticy.tools`, wenn hier
nichts herauskommt.
"""

from __future__ import annotations

import math
import re
from typing import Any
from urllib.parse import urljoin, urlparse

from selectolax.parser import HTMLParser, Node

from aquaticy.jsonutil import loads
from aquaticy.models import Product, domain_of

SPEC_HEADINGS = (
    "technische daten",
    "technische details",
    "spezifikation",
    "specifications",
    "specs",
    "tech specs",
    "datenblatt",
    "produktdetails",
    "product details",
    "eigenschaften",
    "merkmale",
    "ausstattung",
)


SPEC_KEY_BLOCKLIST = ("cookie", "newsletter", "datenschutz", "impressum", "versand nach")

MAX_SPECS = 40
MAX_SPEC_VALUE_LEN = 160


_PRICE_RE = re.compile(
    r"([+-]?(?:\d{1,3}(?:[.,\s]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
    r"(?:[eE][+-]?\d+)?)(?!\d)"
)
_CURRENCY_SYMBOLS = {"ca$": "CAD", "c$": "CAD", "au$": "AUD", "a$": "AUD",
                     "nz$": "NZD", "€": "EUR", "$": "USD", "£": "GBP",
                     "chf": "CHF", "fr.": "CHF"}


#: Ein Zeilenumbruch oder ein neuer Block trennt Woerter, auch ohne Leerzeichen im HTML.
_BLOCK = re.compile(r"(?=<(?:br|/?(?:p|div|li|ul|ol|dl|dt|dd|tr|td|th|table|h[1-6]))[\s/>])",
                    re.IGNORECASE)


def _text(node: Node | None) -> str:
    """Der Text mit den Leerzeichen der Seite (20.2.4: vorher "60cm" aus "<b>60</b> cm")."""
    return re.sub(r"\s+", " ", node.text(deep=True, strip=False)).strip() if node else ""


def _absolute(url: Any, base_url: str) -> str | None:
    """Eine absolute http(s)-Adresse -- alles andere (``JavaScript:``, ``data:``) faellt weg.

    Bis 9.5.15 wurde nur klein geschriebenes ``javascript:`` erkannt.
    """
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        ziel = urljoin(base_url, url.strip())
        parsed = urlparse(ziel)
        _ = parsed.port
        return ziel if parsed.scheme.lower() in ("http", "https") and parsed.hostname else None
    except ValueError:
        return None


def _text_or_none(value: Any) -> str | None:
    """Ein Feld aus fremdem JSON-LD als Text -- ein Objekt oder eine Liste ist keiner.

    Seiten schreiben dort, was sie wollen: ``"priceCurrency": {"@id": ...}``
    oder ``"availability": ["InStock"]``. Bis 9.5.15 brach daran der ganze
    Seitenabruf ab (ValidationError), und der Text der Seite ging verloren.
    """
    if isinstance(value, list | tuple) and value:
        value = value[0]
    if isinstance(value, dict):
        value = value.get("@id") or value.get("name") or value.get("@value")
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float | str):
        text = str(value).strip()
        return text[:MAX_SPEC_VALUE_LEN] or None
    return None


def parse_price(raw: Any) -> tuple[str | None, str | None]:
    """Trennt `"1.099,00 €"` in `("1.099,00", "EUR")`."""
    if raw is None:
        return None, None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        from decimal import Decimal

        number = Decimal(str(raw))
        if not number.is_finite():
            return None, None
        text = format(number, "f")
    else:
        text = str(raw).strip()
    if not text:
        return None, None
    if len(text) > 2000:
        return None, None

    currency: str | None = None
    lowered = text.lower()
    for symbol, code in _CURRENCY_SYMBOLS.items():
        if symbol in lowered:
            currency = code
            break
    match = re.search(r"\b(EUR|USD|GBP|CHF|PLN|SEK|DKK|CAD|AUD|NZD|JPY|CNY|NOK)\b",
                      text, re.IGNORECASE)
    if match:
        currency = match.group(1).upper()

    price_match = _PRICE_RE.search(text.replace(" ", " "))
    price = price_match.group(1).strip() if price_match else None
    if price and re.search(r"[eE]", price):
        from decimal import Decimal, InvalidOperation

        try:
            number = Decimal(price.replace(",", "."))
            if not number.is_finite() or abs(number.adjusted()) > 1000:
                return None, currency
            price = format(number, "f")
        except InvalidOperation:
            return None, currency
    return price, currency


def _as_float(value: Any) -> float | None:
    try:
        result = float(str(value).replace(",", "."))
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _iter_jsonld_objects(tree: HTMLParser) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    for node in tree.css('script[type="application/ld+json"]'):
        raw = node.text(deep=True, strip=False) or ""
        if not raw.strip():
            continue
        try:
            data = loads(raw)
        except (ValueError, RecursionError):
            try:
                data = loads(f"[{raw.strip().rstrip(',')}]")
            except (ValueError, RecursionError):
                continue
        _flatten_jsonld(data, objects)
    return objects


def _flatten_jsonld(data: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(data, list):
        for item in data:
            _flatten_jsonld(item, out)
    elif isinstance(data, dict):
        out.append(data)
        for key in ("@graph", "mainEntity", "itemListElement", "item", "hasVariant"):
            if key in data:
                _flatten_jsonld(data[key], out)


def _is_product(obj: dict[str, Any]) -> bool:
    type_field = obj.get("@type")
    types = type_field if isinstance(type_field, list) else [type_field]
    return any(str(t).lower().removeprefix("https://schema.org/").removeprefix(
        "http://schema.org/") in {"product", "productmodel", "individualproduct"} for t in types)


def _first_image(value: Any, base_url: str) -> str | None:
    if isinstance(value, str):
        return _absolute(value, base_url)
    if isinstance(value, list) and value:
        return next((image for item in value if (image := _first_image(item, base_url))), None)
    if isinstance(value, dict):
        return _first_image(value.get("url") or value.get("contentUrl"), base_url)
    return None


def _angebots_preis(offer: dict[str, Any], tiefe: int = 0) -> tuple[str | None, str | None]:
    """Preis und Waehrung eines Angebots.

    20.2.5: auch aus "priceSpecification" (WooCommerce schreibt ihn nur dorthin) und aus den
    einzelnen Angeboten eines AggregateOffer. Vorher stand bei solchen Shops kein Preis da.
    """
    for feld in ("price", "lowPrice", "minPrice"):
        price, currency = parse_price(offer.get(feld))
        if price is not None:
            return price, _text_or_none(offer.get("priceCurrency")) or currency
    if tiefe >= 3:
        return None, None
    for feld in ("priceSpecification", "offers"):
        innen = offer.get(feld)
        for teil in innen[:50] if isinstance(innen, list) else [innen]:
            if not isinstance(teil, dict):
                continue
            # Der durchgestrichene Listenpreis ist nicht der Preis.
            if re.search(r"ListPrice|Strikethrough|SRP", str(teil.get("priceType") or "")):
                continue
            price, currency = _angebots_preis(teil, tiefe + 1)
            if price is not None:
                return price, currency or _text_or_none(offer.get("priceCurrency"))
    return None, None


def _offer_fields(obj: dict[str, Any]) -> tuple[str | None, str | None, str | None]:
    offers = obj.get("offers")
    if isinstance(offers, list):
        candidates = [item for item in offers if isinstance(item, dict)]
        offers = next((item for item in candidates if _angebots_preis(item)[0] is not None),
                      candidates[0] if candidates else None)
    if not isinstance(offers, dict):
        return None, None, None
    price, currency = _angebots_preis(offers)
    availability = _text_or_none(offers.get("availability"))
    if availability:
        availability = availability.rsplit("/", 1)[-1]
    return price, (currency or None), (availability or None)


def product_from_jsonld(tree: HTMLParser, base_url: str) -> Product | None:
    """Baut ein :class:`Product` aus dem ersten JSON-LD-Produktobjekt."""
    for obj in _iter_jsonld_objects(tree):
        if not _is_product(obj):
            continue
        name = _text_or_none(obj.get("name")) or ""
        if not name:
            continue
        price, currency, availability = _offer_fields(obj)
        rating = None
        aggregate = obj.get("aggregateRating")
        if isinstance(aggregate, dict):
            rating = _as_float(aggregate.get("ratingValue"))

        specs: dict[str, str] = {}
        raw_brand = obj.get("brand")
        if isinstance(raw_brand, list) and raw_brand:
            raw_brand = raw_brand[0]
        if isinstance(raw_brand, dict) and raw_brand.get("name"):
            raw_brand = raw_brand["name"]
        brand = _text_or_none(raw_brand)
        if brand:
            specs["Marke"] = brand
        for key, label in (("gtin13", "GTIN"), ("gtin", "GTIN"), ("sku", "SKU"), ("mpn", "MPN")):
            wert = _text_or_none(obj.get(key))
            if wert:
                specs.setdefault(label, wert)
        eigenschaften = obj.get("additionalProperty") or []
        if isinstance(eigenschaften, dict):
            eigenschaften = [eigenschaften]
        for prop in eigenschaften if isinstance(eigenschaften, list) else []:
            if len(specs) >= MAX_SPECS:
                break
            if isinstance(prop, dict) and _text_or_none(prop.get("name")):
                specs[str(_text_or_none(prop["name"]))[:80]] = (
                    _text_or_none(prop.get("value")) or "")

        return Product(
            name=name,
            url=base_url,
            image_url=_first_image(obj.get("image"), base_url),
            price=price,
            currency=currency,
            rating=rating,
            specs=specs,
            availability=availability,
            source_domain=domain_of(base_url),
        )
    return None


def _meta(tree: HTMLParser, *names: str) -> str | None:
    for name in names:
        for selector in (f'meta[property="{name}"]', f'meta[name="{name}"]'):
            node = tree.css_first(selector)
            if node:
                content = (node.attributes.get("content") or "").strip()
                if content:
                    return content
    return None


def product_from_opengraph(tree: HTMLParser, base_url: str) -> Product | None:
    """Fallback ueber Open-Graph- und Twitter-Card-Tags."""
    name = _meta(tree, "og:title", "twitter:title")
    if not name:
        return None
    price_raw = _meta(tree, "product:price:amount", "og:price:amount", "twitter:data1")
    price, currency = parse_price(price_raw)
    currency = _meta(tree, "product:price:currency", "og:price:currency") or currency
    return Product(
        name=name.strip(),
        url=base_url,
        image_url=_absolute(_meta(tree, "og:image", "twitter:image"), base_url),
        price=price,
        currency=currency,
        availability=_meta(tree, "product:availability", "og:availability"),
        source_domain=domain_of(base_url),
    )


def _itemprop(tree: HTMLParser | Node, prop: str) -> str | None:
    nested = {
        "price": {"Offer", "AggregateOffer"},
        "priceCurrency": {"Offer", "AggregateOffer"},
        "availability": {"Offer", "AggregateOffer"},
        "ratingValue": {"AggregateRating"},
    }.get(prop, set())
    node = None
    for candidate in tree.css(f'[itemprop~="{prop}"]'):
        if isinstance(tree, Node):
            parent = candidate.parent
            blocked = False
            while parent is not None and parent.mem_id != tree.mem_id:
                if "itemscope" in parent.attributes:
                    types = (parent.attributes.get("itemtype") or "").split()
                    allowed = {f"{scheme}://schema.org/{kind}"
                               for scheme in ("http", "https") for kind in nested}
                    if not set(types) & allowed:
                        blocked = True
                        break
                parent = parent.parent
            if blocked or parent is None:
                continue
        node = candidate
        break
    if node is None:
        return None
    attrs = node.attributes
    for attr in ("content", "src", "href", "data-src"):
        value = attrs.get(attr)
        if value and value.strip():
            return value.strip()
    return _text(node) or None


def product_from_microdata(tree: HTMLParser, base_url: str) -> Product | None:
    """Fallback ueber `itemprop`-Attribute."""
    scope = tree.css_first('[itemscope][itemtype~="https://schema.org/Product"], '
                           '[itemscope][itemtype~="http://schema.org/Product"]')
    context: HTMLParser | Node = scope if scope is not None else tree
    name = _itemprop(context, "name")
    if not name:
        return None
    price, currency = parse_price(_itemprop(context, "price"))
    return Product(
        name=name.strip(),
        url=base_url,
        image_url=_absolute(_itemprop(context, "image"), base_url),
        price=price,
        currency=_itemprop(context, "priceCurrency") or currency,
        rating=_as_float(_itemprop(context, "ratingValue")),
        availability=_itemprop(context, "availability"),
        source_domain=domain_of(base_url),
    )


def _clean_spec(key: str, value: str) -> tuple[str, str] | None:
    key = key.strip().rstrip(":").strip()
    value = value.strip()
    if not key or not value or key.lower() == value.lower():
        return None
    if len(key) > 80 or len(value) > 400:
        return None
    lowered = key.lower()
    if any(blocked in lowered for blocked in SPEC_KEY_BLOCKLIST):
        return None
    return key, value[:MAX_SPEC_VALUE_LEN]


def extract_spec_tables(tree: HTMLParser) -> dict[str, str]:
    """Sammelt Key-Value-Paare aus Tabellen und Definitionslisten."""
    specs: dict[str, str] = {}

    for table in tree.css("table"):
        for row in table.css("tr"):
            cells = row.css("th, td")
            if len(cells) != 2:
                continue
            pair = _clean_spec(_text(cells[0]), _text(cells[1]))
            if pair and pair[0] not in specs:
                specs[pair[0]] = pair[1]
            if len(specs) >= MAX_SPECS:
                return specs

    for definition_list in tree.css("dl"):
        terms = definition_list.css("dt")
        definitions = definition_list.css("dd")
        for term, definition in zip(terms, definitions, strict=False):
            pair = _clean_spec(_text(term), _text(definition))
            if pair and pair[0] not in specs:
                specs[pair[0]] = pair[1]
            if len(specs) >= MAX_SPECS:
                return specs

    return specs


def has_spec_heading(tree: HTMLParser) -> bool:
    """Gibt es auf der Seite eine Ueberschrift wie "Technische Daten"?"""
    for node in tree.css("h1, h2, h3, h4, caption, summary, legend"):
        if any(heading in _text(node).lower() for heading in SPEC_HEADINGS):
            return True
    return False


def _merge(base: Product, extra: Product | None) -> Product:
    """Fuellt leere Felder von *base* aus *extra* auf."""
    if extra is None:
        return base
    currency_matches = (not base.price or not extra.price or base.price == extra.price)
    for field in ("image_url", "price", "currency", "rating", "availability"):
        if field == "currency" and not currency_matches:
            continue
        if getattr(base, field) is None:
            setattr(base, field, getattr(extra, field))
    for key, value in extra.specs.items():
        base.specs.setdefault(key, value)
    return base


def extract_product(html: str, base_url: str) -> Product | None:
    """Zieht Produktdaten aus *html*; `None`, wenn die Seite kein Produkt zeigt.

    Args:
        html: Roh-HTML der Seite.
        base_url: Endgueltige URL -- fuer das Aufloesen relativer Bild-URLs.
    """
    if not html:
        return None
    tree = HTMLParser(_BLOCK.sub(" ", html))

    product = product_from_jsonld(tree, base_url)
    from_og = product_from_opengraph(tree, base_url)
    from_micro = product_from_microdata(tree, base_url)

    if product is None:
        candidate = from_micro or from_og
        if candidate is None:
            return None
        looks_like_product = bool(
            candidate.price
            or has_spec_heading(tree)
            or tree.css_first('[itemtype*="schema.org/Product" i]')
        )
        if not looks_like_product:
            return None
        product = candidate

    product = _merge(product, from_micro)
    product = _merge(product, from_og)

    for key, value in extract_spec_tables(tree).items():
        if len(product.specs) >= MAX_SPECS:
            break
        product.specs.setdefault(key, value)

    return product

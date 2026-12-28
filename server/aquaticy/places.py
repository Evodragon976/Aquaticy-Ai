"""Kleine Laeden, die keine Suchmaschine kennt -- aus der Karte.

Das haerteste Suchproblem ist nicht die grosse Frage, sondern die kleine:
der Fahrradladen in der Nebenstrasse, die virtual machine ohne Website, das Cafe,
das nur auf einem Zettel im Schaufenster wirbt. Suchmaschinen kennen sie
nicht oder erst auf Seite vier, weil niemand fuer sie optimiert.

In OpenStreetMap stehen sie trotzdem -- eingetragen von Leuten vor Ort, mit
Adresse, Oeffnungszeiten, Telefonnummer und, wenn es eine gibt, der Website.
Diese Datei fragt genau das ab: erst den Ort (Nominatim), dann die Umgebung
(Overpass).

**Wie hier mit fremden Diensten umgegangen wird.** Beide Dienste gehoeren
der OpenStreetMap Foundation und sind gespendete Rechenzeit, keine
Selbstbedienung. Ihre Nutzungsregeln stehen nicht nur im Kommentar, sie sind
hier eingebaut:

* **Ein Aufruf pro Sekunde**, dienstweit, ueber ein Schloss -- auch wenn
  vierundvierzig Agenten gleichzeitig fragen.
* **Ehrlicher User-Agent** aus den Einstellungen. Keine Tarnung als Browser.
* **Keine systematischen Abfragen.** Es wird immer genau eine Umgebung zu
  einer Frage eines Menschen abgefragt, nie ein Raster, nie eine Liste aller
  Postleitzahlen. Ohne Ort gibt es kein Ergebnis, keinen Rundumschlag.
* **Enge Grenzen**: ein Umkreis, eine Kategorie, hoechstens `MAX_PLACES`
  Treffer, harte Zeitlimits.

Faellt einer der Dienste aus, ist das kein Fehler, sondern ein leeres
Ergebnis mit Begruendung: die Antwort entsteht dann eben aus dem Web.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"


OVERPASS_MIRRORS = (
    OVERPASS_URL,
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)


OVERPASS_TRY_SECONDS = 11.0


GEOCODE_TRY_SECONDS = 8.0


GEOCODE_TRIES = 2


MIN_INTERVAL = 1.05
_takt = threading.Lock()
_zuletzt = 0.0


MAX_PLACES = 30
#: So viele Eintraege holt eine Suche, um daraus die naechsten zu waehlen.
MAX_ELEMENTE = 300
MAX_RADIUS_M = 15000
DEFAULT_RADIUS_M = 4000


CATEGORIES: dict[str, str] = {
    "cafe": 'nwr[amenity=cafe]',
    "café": 'nwr[amenity=cafe]',
    "kaffee": 'nwr[amenity=cafe]',
    "restaurant": 'nwr[amenity=restaurant]',
    "essen": 'nwr[amenity~"^(restaurant|fast_food|cafe)$"]',
    "imbiss": 'nwr[amenity=fast_food]',
    "bar": 'nwr[amenity~"^(bar|pub)$"]',
    "kneipe": 'nwr[amenity~"^(bar|pub)$"]',
    "baecker": 'nwr[shop=bakery]',
    "bäcker": 'nwr[shop=bakery]',
    "metzger": 'nwr[shop=butcher]',
    "supermarkt": 'nwr[shop~"^(supermarket|convenience)$"]',
    "supermaerkte": 'nwr[shop~"^(supermarket|convenience)$"]',
    "apotheke": 'nwr[amenity=pharmacy]',
    "arzt": 'nwr[amenity~"^(doctors|clinic)$"]',
    "zahnarzt": 'nwr[amenity=dentist]',
    "friseur": 'nwr[shop=hairdresser]',
    "fahrrad": 'nwr[shop=bicycle]',
    "rad": 'nwr[shop=bicycle]',
    "werkstatt": 'nwr[shop=car_repair]',
    "auto": 'nwr[shop~"^(car|car_repair)$"]',
    "buchladen": 'nwr[shop=books]',
    "buch": 'nwr[shop=books]',
    "blumen": 'nwr[shop=florist]',
    "hotel": 'nwr[tourism~"^(hotel|guest_house|hostel)$"]',
    "pension": 'nwr[tourism~"^(guest_house|hostel)$"]',
    "museum": 'nwr[tourism=museum]',
    "spielplatz": 'nwr[leisure=playground]',
    "park": 'nwr[leisure=park]',
    "schwimmbad": 'nwr[~"^(leisure|sport)$"~"^(swimming_pool|water_park|swimming)$"]',
    "sport": 'nwr[leisure~"^(sports_centre|fitness_centre)$"]',
    "schule": 'nwr[amenity=school]',
    "kindergarten": 'nwr[amenity=kindergarten]',
    "bibliothek": 'nwr[amenity=library]',
    "handwerk": 'nwr[craft]',
    "schreiner": 'nwr[craft~"^(carpenter|joiner)$"]',
    "elektriker": 'nwr[craft=electrician]',
    "maler": 'nwr[craft=painter]',
    "sanitaer": 'nwr[craft=plumber]',
    "baumarkt": 'nwr[shop=doityourself]',
    "kiosk": 'nwr[shop=kiosk]',
    "post": 'nwr[amenity=post_office]',
    "bank": 'nwr[amenity=bank]',
    "tankstelle": 'nwr[amenity=fuel]',
    "werkstatt fahrrad": 'nwr[shop=bicycle]',
    # 20.2.5: Diese Woerter enden auf ein anderes Kategorienwort. "Tierarzt" fand vorher Aerzte
    # fuer Menschen, "Fahrschule" Schulen, "Motorrad" Fahrradlaeden und "Freizeitpark" Parks.
    "tierarzt": 'nwr[amenity=veterinary]',
    "tierärzte": 'nwr[amenity=veterinary]',
    "tierklinik": 'nwr[amenity=veterinary]',
    "fahrschule": 'nwr[amenity=driving_school]',
    "musikschule": 'nwr[amenity=music_school]',
    "tanzschule": 'nwr[leisure=dance]',
    "sprachschule": 'nwr[amenity=language_school]',
    "hundeschule": 'nwr[amenity=animal_training]',
    "volkshochschule": 'nwr[name~"volkshochschule|(^| )vhs( |$)",i]',
    "hochschule": 'nwr[amenity~"^(university|college)$"]',
    "universität": 'nwr[amenity~"^(university|college)$"]',
    "baumschule": 'nwr[shop=garden_centre]',
    "gärtnerei": 'nwr[shop=garden_centre]',
    "motorrad": 'nwr[shop~"^(motorcycle|motorcycle_repair)$"]',
    "motorradladen": 'nwr[shop~"^(motorcycle|motorcycle_repair)$"]',
    "motorradwerkstatt": 'nwr[shop~"^(motorcycle|motorcycle_repair)$"]',
    "fahrradwerkstatt": 'nwr[shop=bicycle]',
    "freizeitpark": 'nwr[tourism=theme_park]',
    "vergnügungspark": 'nwr[tourism=theme_park]',
    "tierpark": 'nwr[tourism=zoo]',
    "zoo": 'nwr[tourism=zoo]',
    "skatepark": 'nwr[sport=skateboard]',
    "sportgeschäft": 'nwr[shop=sports]',
    "sportladen": 'nwr[shop=sports]',
    "sportshop": 'nwr[shop=sports]',
    # Dafuer gab es keine Kategorie: "Kino" suchte nach dem Namen und fand "CinemaxX" nicht.
    "kino": 'nwr[amenity=cinema]',
    "theater": 'nwr[amenity=theatre]',
    "drogerie": 'nwr[shop=chemist]',
    "optiker": 'nwr[shop=optician]',
    "eisdiele": 'nwr[amenity=ice_cream]',
    "eiscafé": 'nwr[amenity=ice_cream]',
    "eiscafe": 'nwr[amenity=ice_cream]',
    "pizzeria": 'nwr[cuisine~"pizza"]',
    "pizza": 'nwr[cuisine~"pizza"]',
    "krankenhaus": 'nwr[amenity=hospital]',
    "klinik": 'nwr[amenity~"^(hospital|clinic)$"]',
    "parkhaus": 'nwr[amenity=parking]',
    "parkplatz": 'nwr[amenity=parking]',
    "ladesäule": 'nwr[amenity=charging_station]',
    "getränkemarkt": 'nwr[shop=beverages]',
    "bücherei": 'nwr[amenity=library]',
    "autohaus": 'nwr[shop=car]',
    "freibad": 'nwr[~"^(leisure|sport)$"~"^(swimming_pool|water_park|swimming)$"]',
    "hallenbad": 'nwr[~"^(leisure|sport)$"~"^(swimming_pool|water_park|swimming)$"]',
}

#: 20.2.5: Englische Suchwoerter. Vorher suchte Aquaticy einen Laden, der "pharmacy" heisst.
_ENGLISCH = {
    "bakery": "bäcker", "butcher": "metzger", "pharmacy": "apotheke", "drugstore": "drogerie",
    "doctor": "arzt", "dentist": "zahnarzt", "vet": "tierarzt", "veterinarian": "tierarzt",
    "hairdresser": "friseur", "barber": "friseur", "supermarket": "supermarkt",
    "grocery store": "supermarkt", "coffee shop": "cafe", "coffee": "cafe", "pub": "bar",
    "bike shop": "fahrrad", "bicycle shop": "fahrrad", "bookshop": "buch", "bookstore": "buch",
    "library": "bibliothek", "playground": "spielplatz", "swimming pool": "schwimmbad",
    "school": "schule", "driving school": "fahrschule", "university": "universität",
    "cinema": "kino", "movie theater": "kino", "theatre": "theater", "gas station": "tankstelle",
    "petrol station": "tankstelle", "post office": "post", "hardware store": "baumarkt",
    "florist": "blumen", "hospital": "krankenhaus", "optician": "optiker", "gym": "sport",
    "ice cream": "eisdiele", "car repair": "werkstatt", "plumber": "sanitaer",
    "electrician": "elektriker", "carpenter": "schreiner", "car park": "parkhaus",
    "parking": "parkplatz", "charging station": "ladesäule", "food": "essen",
}

#: Woerter, die auf ein Kategorienwort enden und doch etwas anderes meinen (20.2.5).
_KEIN_GRUNDWORT = frozenset({
    "riesenrad", "zahnrad", "mühlrad", "muehlrad", "lenkrad", "parkbank", "sitzbank", "gartenbank",
    "blutbank", "datenbank", "samenbank", "werkbank", "gewerbepark", "technologiepark",
    "industriepark", "businesspark", "windpark", "solarpark", "fuhrpark", "minibar",
})


@dataclass
class Place:
    """Ein Ort, wie ihn die Karte kennt."""

    name: str
    kind: str = ""
    address: str = ""
    website: str = ""
    phone: str = ""
    opening_hours: str = ""
    lat: float = 0.0
    lon: float = 0.0
    tags: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        payload = {
            "name": self.name,
            "kind": self.kind,
            "address": self.address,
            "website": self.website,
            "phone": self.phone,
            "opening_hours": self.opening_hours,
        }
        return {name: wert for name, wert in payload.items() if wert}


class PlacesError(RuntimeError):
    """Die Karte hat nicht geantwortet -- kein Grund, die Antwort abzubrechen."""


def _warte() -> None:
    """Haelt den Takt von einem Aufruf je Sekunde ein -- fuer alle Threads."""
    global _zuletzt
    with _takt:
        rest = MIN_INTERVAL - (time.monotonic() - _zuletzt)
        if rest > 0:
            time.sleep(rest)
        _zuletzt = time.monotonic()


def _client(user_agent: str, timeout: float) -> httpx.Client:
    from aquaticy import netguard

    return netguard.guarded_client(
        headers={"User-Agent": user_agent, "Accept": "application/json"},
        timeout=timeout,
        follow_redirects=True,
    )


def geocode(place: str, user_agent: str, timeout: float = 15.0) -> tuple[float, float, str]:
    """Sucht die Koordinaten eines Ortes.

    Raises:
        PlacesError: Wenn der Ort leer ist oder nichts gefunden wurde.
    """
    place = " ".join((place or "").split())
    if not place:
        raise PlacesError("Ohne Ort gibt es nichts nachzuschlagen.")
    frist = min(timeout, GEOCODE_TRY_SECONDS)
    treffer: Any = None
    letzter: Exception | None = None

    for _ in range(GEOCODE_TRIES):
        _warte()
        try:
            with _client(user_agent, frist) as client:
                antwort = client.get(
                    NOMINATIM_URL,
                    params={"q": place, "format": "jsonv2", "limit": 1, "addressdetails": 0},
                )
                antwort.raise_for_status()
                treffer = antwort.json()
            break
        except Exception as exc:
            letzter = exc
    if letzter is not None and treffer is None:
        raise PlacesError(
            f"Ortssuche fehlgeschlagen: {type(letzter).__name__}"
        ) from letzter
    if not isinstance(treffer, list) or not treffer:
        raise PlacesError(f"Den Ort '{place}' kennt die Karte nicht.")
    erster = treffer[0]
    try:
        lat, lon = float(erster["lat"]), float(erster["lon"])
        if not math.isfinite(lat) or not math.isfinite(lon) or not -90 <= lat <= 90 \
                or not -180 <= lon <= 180:
            raise ValueError("Ungültige Koordinaten")
        return lat, lon, str(erster.get("display_name", place))
    except (KeyError, TypeError, ValueError) as exc:
        raise PlacesError("Die Ortssuche gab etwas Unerwartetes zurück.") from exc


_ENDUNGEN = ("", "s", "e", "es", "n", "en", "er", "ern", "ei", "erei", "laden", "läden",
             "geschäft", "geschaeft", "shop", "shops", "handel", "handlung", "praxis")
_UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def _kategorie(text: str) -> str:
    """Die Kategorie zu einem Suchtext -- ganze Woerter, laengstes zuerst (9.5.34).

    Vorher reichte ein Teilstueck: "Zahnarzt" landete bei "arzt",
    "Radiologie" bei Fahrradlaeden, "Barbier" bei Bars, "Parkhaus" bei Parks.
    Jetzt zaehlt ein Wort, wenn es das Kategorienwort ist, mit einer gaengigen
    Endung ("Cafés", "Bäckerei") oder als Grundwort hinten ("Kinderarzt", "Rennrad").
    """
    import re

    for englisch in sorted(_ENGLISCH, key=len, reverse=True):
        if re.search(rf"(?<!\w){englisch}s?(?!\w)", text):
            return CATEGORIES[_ENGLISCH[englisch]]
    woerter = re.findall(r"[^\W\d_]+", text)
    irregular = {"ärzte": "arzt", "aerzte": "arzt", "zahnärzte": "zahnarzt",
                 "zahnaerzte": "zahnarzt", "bücher": "buch", "buecher": "buch",
                 "museen": "museum", "schwimmbäder": "schwimmbad",
                 "schwimmbaeder": "schwimmbad"}
    woerter += [irregular[w] for w in list(woerter) if w in irregular]
    woerter += [w.translate(_UMLAUTE) for w in woerter]
    for schluessel in sorted(CATEGORIES, key=len, reverse=True):
        if " " in schluessel and re.search(r"(?<!\w)" + re.escape(schluessel) + r"(?!\w)", text):
            return CATEGORIES[schluessel]
        for wort in woerter:
            if wort == schluessel or any(wort == schluessel + e for e in _ENDUNGEN) or (
                    len(wort) > len(schluessel) + 2 and wort.endswith(schluessel)
                    and wort not in _KEIN_GRUNDWORT):
                return CATEGORIES[schluessel]
    return ""


def _filter_for(what: str) -> str:
    """Der Overpass-Filter zu einem Suchwort."""
    text = " ".join((what or "").split()).lower()
    if not text:
        return "nwr[shop]"
    gefunden = _kategorie(text)
    if gefunden:
        return gefunden

    muster = _name_muster(text)
    return f'nwr[name~"{muster}",i]' if muster else "nwr[shop]"


def _name_muster(text: str) -> str:
    """Ein Name als Suchmuster fuer Overpass. Nichts darin kann die Abfrage beenden.

    20.2.4: Sonderzeichen gehoeren zum Namen. Vorher wurde aus "H&M" ein "hm" und fand
    "Böhm Optik", und "McDonald's" fand als "mcdonalds" gar nichts.
    """
    teile = []
    for zeichen in text.strip()[:40]:
        if zeichen.isalnum() or zeichen in " -&":
            teile.append(zeichen)
        elif zeichen in "'’`´":
            teile.append(".{0,3}")  # gerades, rundes oder gar kein Apostroph
        elif zeichen in ".+!":
            teile.append(f"[{zeichen}]")
    muster = "".join(teile)
    if not any(zeichen.isalnum() for zeichen in text):
        return ""
    # Ein kurzer Name ("dm") steckt sonst in halben Woertern ("Goldmann").
    return f"(^|[ -]){muster}([ -]|$)" if len(text.strip()) <= 3 else muster


def find_places(
    what: str,
    where: str,
    user_agent: str,
    *,
    radius_m: int = DEFAULT_RADIUS_M,
    limit: int = MAX_PLACES,
    timeout: float = 25.0,
) -> tuple[list[Place], str]:
    """Sucht Orte in der Umgebung von *where*.

    Returns:
        Die Treffer und den ausgeschriebenen Ortsnamen.

    Raises:
        PlacesError: Wenn Ort oder Karte nicht antworten.
    """
    radius = max(200, min(int(radius_m or DEFAULT_RADIUS_M), MAX_RADIUS_M))
    limit = max(1, min(int(limit or MAX_PLACES), MAX_PLACES))
    mitte_lat, mitte_lon, gefunden = geocode(where, user_agent, timeout=min(timeout, 15.0))

    frist = min(timeout, OVERPASS_TRY_SECONDS)

    # 20.2.4: Der Server gibt die aeltesten Eintraege zuerst aus, nicht die naechsten, und auch
    # die ohne Namen. Bei 30 Eintraegen fehlte so oft genau der Laden um die Ecke.
    abfrage = (
        f"[out:json][timeout:{max(5, int(frist))}];"
        f"{_filter_for(what)}[name](around:{radius},{mitte_lat},{mitte_lon});"
        f"out center tags {MAX_ELEMENTE};"
    )
    daten: Any = None
    letzter: Exception | None = None
    for server in OVERPASS_MIRRORS:
        _warte()
        try:
            with _client(user_agent, frist) as client:
                antwort = client.post(server, data={"data": abfrage})
                antwort.raise_for_status()
                geladen = antwort.json()
            fehler = _overpass_fehler(geladen)
            if fehler:
                raise PlacesError(fehler)
            daten = geladen
            break
        except Exception as exc:
            letzter = exc
    if daten is None:
        raise PlacesError(
            "Die Karte antwortet gerade auf keinem ihrer Server "
            f"({len(OVERPASS_MIRRORS)} versucht): {type(letzter).__name__}"
        ) from letzter

    if not isinstance(daten, dict):
        raise PlacesError("Die Karte gab etwas Unerwartetes zurück.")
    elements = daten.get("elements", [])
    if not isinstance(elements, list):
        raise PlacesError("Die Karte gab etwas Unerwartetes zurück.")

    orte: list[Place] = []
    for eintrag in elements:
        if not isinstance(eintrag, dict):
            continue
        raw_tags = eintrag.get("tags") or {}
        if not isinstance(raw_tags, dict):
            continue
        tags = {str(k): str(v) for k, v in raw_tags.items()}
        name = tags.get("name", "").strip()
        if not name:
            continue
        mitte = eintrag.get("center") or {}
        if not isinstance(mitte, dict):
            mitte = {}
        try:
            lat = float(eintrag["lat"] if eintrag.get("lat") is not None
                        else mitte.get("lat") or 0.0)
            lon = float(eintrag["lon"] if eintrag.get("lon") is not None
                        else mitte.get("lon") or 0.0)
            if not math.isfinite(lat) or not math.isfinite(lon) \
                    or not -90 <= lat <= 90 or not -180 <= lon <= 180:
                raise ValueError("Ungültige Koordinaten")
        except (KeyError, TypeError, ValueError):
            lat, lon = 0.0, 0.0
        orte.append(
            Place(
                name=name,
                kind=(
                    tags.get("shop")
                    or tags.get("amenity")
                    or tags.get("craft")
                    or tags.get("tourism")
                    or tags.get("leisure")
                    or ""
                ),
                address=_address(tags),
                website=(tags.get("website") or tags.get("contact:website") or "").strip(),
                phone=(tags.get("phone") or tags.get("contact:phone") or "").strip(),
                opening_hours=tags.get("opening_hours", "").strip(),
                lat=lat,
                lon=lon,
                tags=tags,
            )
        )
    breite = math.cos(math.radians(mitte_lat))
    orte.sort(key=lambda ort: math.hypot(ort.lat - mitte_lat, (ort.lon - mitte_lon) * breite))
    return orte[:limit], gefunden


def _overpass_fehler(daten: Any) -> str:
    """Der Fehler, den Overpass in einer Antwort mit Status 200 meldet -- oder ""."""
    if not isinstance(daten, dict):
        return ""
    hinweis = str(daten.get("remark") or "")
    if "error" in hinweis.lower():
        return f"Die Karte ist gerade überlastet ({hinweis[:120]})."
    return ""


def _address(tags: dict[str, str]) -> str:
    """Baut aus den Adressfeldern eine Zeile."""
    strasse = " ".join(
        teil for teil in (tags.get("addr:street") or tags.get("addr:place", ""),
                          tags.get("addr:housenumber", "")) if teil
    ).strip()
    ort = " ".join(
        teil for teil in (tags.get("addr:postcode", ""), tags.get("addr:city", "")) if teil
    ).strip()
    return ", ".join(teil for teil in (strasse, ort) if teil)

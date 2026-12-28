"""Satellitenbilder und Webcams ohne Schluessel -- feste offizielle Quellen (20.0.0).

Angelehnt an "God's Eye View" (MIT): Aquaticy baut Bildadressen nur aus festen Hosts und
geprueften Kennungen. Nichts aus einem Katalog kann den Abruf auf einen fremden Host lenken.

* Satellit: NASA GIBS (WMS, ohne Konto; Ebenen wie bei God's Eye View). VIIRS und MODIS
  zeigen jeden Tag die ganze Erde (rund 250 m je Bildpunkt). HLS (Sentinel-2 und Landsat,
  30 m) zeigt Orte schaerfer, aber nur alle paar Tage. Den klarsten Tag der letzten Wochen
  sucht der Sentinel-2-Katalog von Element 84 Earth Search (STAC, Wolkenanteil je Aufnahme).
  Esri World Imagery ist noch schaerfer, aber aelter und ohne Datum.
* Webcams: offizielle Kataloge von Verkehrsbehoerden mit Koordinaten -- Fintraffic
  (Finnland), Transport for London, DriveBC (British Columbia) und NYC DOT. Geladen wird ein
  Katalog nur, wenn der Ort in seiner Gegend liegt; er bleibt eine Stunde im Speicher.

Alle Abrufe laufen ueber netguard (nur oeffentliche Ziele, Groessengrenzen). Bilder holt der
Fetcher selbst (robots.txt, Drossel, Bildgrenze). Personen werden nie erkannt.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx

from aquaticy import netguard

GIBS_WMS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi"
ESRI_EXPORT = ("https://services.arcgisonline.com/arcgis/rest/services/World_Imagery/"
               "MapServer/export")
STAC_SEARCH = "https://earth-search.aws.element84.com/v1/search"
GEOCODER = "https://geocoding-api.open-meteo.com/v1/search"


@dataclass(frozen=True)
class Satellit:
    """Eine Bildquelle aus dem Weltraum."""

    name: str
    layer: str
    km_standard: float
    km_min: float
    km_max: float
    tage_verzug: int
    quelle: str
    format: str = "image/jpeg"
    #: 20.2.5: Ab diesem Tag gibt es sicher Bilder. Davor flog der Satellit nicht (oder die Karte
    #: von NASA GIBS hat seine Bilder nicht) -- das Bild waere leer.
    ab: date = date(2000, 2, 24)


SATELLITEN: dict[str, Satellit] = {
    "viirs": Satellit("VIIRS (NOAA-21), Echtfarben, täglich",
                      "VIIRS_NOAA21_CorrectedReflectance_TrueColor", 150, 20, 2000, 1,
                      "NASA GIBS / Worldview (VIIRS NOAA-21)", ab=date(2024, 2, 1)),
    "modis": Satellit("MODIS (Terra), Echtfarben, täglich",
                      "MODIS_Terra_CorrectedReflectance_TrueColor", 150, 20, 2000, 1,
                      "NASA GIBS / Worldview (MODIS Terra)"),
    "sentinel2": Satellit("Sentinel-2 (HLS S30), 30 m, alle paar Tage",
                          "HLS_S30_Nadir_BRDF_Adjusted_Reflectance", 12, 2, 100, 3,
                          "NASA GIBS (HLS S30, Copernicus Sentinel-2)", "image/png",
                          date(2015, 11, 28)),
    "landsat": Satellit("Landsat 8/9 (HLS L30), 30 m, alle paar Tage",
                        "HLS_L30_Nadir_BRDF_Adjusted_Reflectance", 12, 2, 100, 3,
                        "NASA GIBS (HLS L30, USGS Landsat)", "image/png", date(2013, 4, 11)),
    "esri": Satellit("Esri World Imagery, sehr scharf, ohne Datum (oft Monate bis Jahre alt)",
                     "", 2, 0.2, 20, 0,
                     "Esri, Maxar, Earthstar Geographics und GIS User Community"),
}

BILD_PIXEL = 1024
MAX_KATALOG_BYTES = 8 * 1024 * 1024
MAX_JSON_BYTES = 1024 * 1024
KATALOG_TTL = 3600.0
MAX_WEBCAMS = 5
MAX_RADIUS_KM = 100.0
STAC_TAGE = 30
STAC_MAX_WOLKEN = 60.0
DATUM_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class BildquellenFehler(Exception):
    """Eine Bildquelle laesst sich nicht nutzen; der Text ist fuer den Nutzer."""


# -- Orte -------------------------------------------------------------------------------------

def koordinaten(lat: Any, lon: Any) -> tuple[float, float]:
    """Prueft Breite und Laenge.

    Raises:
        BildquellenFehler: Wenn eine Zahl fehlt oder ausserhalb der Erde liegt.
    """
    try:
        breite, laenge = float(lat), float(lon)
    except (TypeError, ValueError):
        raise BildquellenFehler("Breite und Länge fehlen oder sind keine Zahlen.") from None
    if not (math.isfinite(breite) and math.isfinite(laenge)):
        raise BildquellenFehler("Breite und Länge müssen endliche Zahlen sein.")
    if not (-90 <= breite <= 90 and -180 <= laenge <= 180):
        raise BildquellenFehler("Breite liegt zwischen -90 und 90, Länge zwischen -180 und 180.")
    return breite, laenge


def ort_finden(client: httpx.Client, name: str, sprache: str = "de") -> dict[str, Any]:
    """Findet einen Ort per Open-Meteo (ohne Schluessel).

    Raises:
        BildquellenFehler: Wenn nichts gefunden wurde.
    """
    name = " ".join(str(name or "").split())[:120]
    if not name:
        raise BildquellenFehler("Ohne Ort oder Koordinaten geht es nicht.")
    url = GEOCODER + "?" + urlencode({"count": 1, "language": sprache[:2] or "de",
                                      "name": name})
    daten = _json(client, url, MAX_JSON_BYTES)
    treffer = (daten or {}).get("results") if isinstance(daten, dict) else None
    if not isinstance(treffer, list) or not treffer or not isinstance(treffer[0], dict):
        raise BildquellenFehler(f"Den Ort „{name}“ finde ich nicht.")
    erster = treffer[0]
    breite, laenge = koordinaten(erster.get("latitude"), erster.get("longitude"))
    teile = [str(erster.get(k) or "") for k in ("name", "admin1", "country")]
    return {"lat": breite, "lon": laenge,
            "name": ", ".join(t for t in teile if t)[:160] or name}


def entfernung_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Entfernung auf der Kugel (Haversine)."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def kasten(lat: float, lon: float, km: float) -> tuple[float, float, float, float]:
    """Quadrat mit Seite `km` um den Punkt: (west, sued, ost, nord) in Grad."""
    halb = km / 2.0
    dlat = min(90.0, halb / 111.32)
    dlon = min(180.0, halb / (111.32 * max(0.05, math.cos(math.radians(lat)))))
    # 20.1.0: An Pol und Datumsgrenze den Kasten verschieben statt kappen -- sonst ist er nicht
    # mehr quadratisch, und das Bild wird verzerrt.
    sued, nord = lat - dlat, lat + dlat
    if sued < -90.0:
        sued, nord = -90.0, -90.0 + 2 * dlat
    elif nord > 90.0:
        sued, nord = 90.0 - 2 * dlat, 90.0
    west, ost = lon - dlon, lon + dlon
    if west < -180.0:
        west, ost = -180.0, -180.0 + 2 * dlon
    elif ost > 180.0:
        west, ost = 180.0 - 2 * dlon, 180.0
    return west, sued, ost, nord


# -- Satellit ---------------------------------------------------------------------------------

def satellit_waehlen(quelle: str, km: float | None) -> Satellit:
    """Waehlt die Quelle; "auto" nimmt fuer kleine Ausschnitte Sentinel-2, sonst VIIRS."""
    schluessel = str(quelle or "auto").strip().lower()
    if schluessel in ("", "auto"):
        schluessel = "sentinel2" if km is None or km <= 60 else "viirs"
    if schluessel not in SATELLITEN:
        raise BildquellenFehler(f"Quellen: auto, {', '.join(SATELLITEN)}.")
    return SATELLITEN[schluessel]


def ausschnitt_km(sat: Satellit, km: Any) -> float:
    """Kantenlaenge in km, begrenzt auf das, was die Quelle sinnvoll zeigt."""
    try:
        wert = float(km) if km not in (None, "") else sat.km_standard
    except (TypeError, ValueError):
        wert = sat.km_standard
    if not math.isfinite(wert):
        wert = sat.km_standard
    return min(sat.km_max, max(sat.km_min, wert))


def tag_pruefen(text: Any, heute: date | None = None) -> date | None:
    """Ein Datum JJJJ-MM-TT, nicht in der Zukunft und nicht vor 2000.

    Raises:
        BildquellenFehler: Wenn das Datum nicht passt.
    """
    roh = str(text or "").strip()
    if not roh:
        return None
    if not DATUM_RE.fullmatch(roh):
        raise BildquellenFehler("Das Datum braucht die Form JJJJ-MM-TT.")
    try:
        tag = date.fromisoformat(roh)
    except ValueError:
        raise BildquellenFehler(f"Den Tag {roh} gibt es nicht.") from None
    heute = heute or datetime.now(UTC).date()
    if tag > heute or tag.year < 2000:
        raise BildquellenFehler("Das Datum liegt in der Zukunft oder vor 2000.")
    return tag


def gibs_url(sat: Satellit, lat: float, lon: float, km: float, tag: date) -> str:
    """GetMap-Adresse bei NASA GIBS (WMS 1.1.1, EPSG:4326)."""
    west, sued, ost, nord = kasten(lat, lon, km)
    breite = max(1e-9, ost - west)
    hoehe = max(1e-9, nord - sued)
    if breite >= hoehe:
        w, h = BILD_PIXEL, max(64, round(BILD_PIXEL * hoehe / breite))
    else:
        w, h = max(64, round(BILD_PIXEL * breite / hoehe)), BILD_PIXEL
    werte = {
        "SERVICE": "WMS", "REQUEST": "GetMap", "VERSION": "1.1.1",
        "LAYERS": sat.layer, "STYLES": "", "SRS": "EPSG:4326",
        "BBOX": f"{west:.6f},{sued:.6f},{ost:.6f},{nord:.6f}",
        "WIDTH": str(w), "HEIGHT": str(h), "FORMAT": sat.format,
        "TIME": tag.isoformat(),
    }
    return GIBS_WMS + "?" + urlencode(werte)


def esri_url(lat: float, lon: float, km: float) -> str:
    """Export-Adresse fuer Esri World Imagery (ohne Schluessel, ohne Datum)."""
    west, sued, ost, nord = kasten(lat, lon, km)
    werte = {"bbox": f"{west:.6f},{sued:.6f},{ost:.6f},{nord:.6f}", "bboxSR": "4326",
             "imageSR": "3857", "size": f"{BILD_PIXEL},{BILD_PIXEL}", "format": "jpg",
             "f": "image"}
    return ESRI_EXPORT + "?" + urlencode(werte)


def klarster_tag(client: httpx.Client, lat: float, lon: float, bis: date,
                 tage: int = STAC_TAGE) -> tuple[date, float] | None:
    """Sucht im Sentinel-2-Katalog den Tag mit den wenigsten Wolken ueber dem Punkt.

    Gibt (Tag, Wolken in Prozent) zurueck oder None, wenn nichts Brauchbares da ist.
    """
    von = bis - timedelta(days=max(1, int(tage)))
    west, sued, ost, nord = kasten(lat, lon, 0.5)
    werte = {
        "collections": "sentinel-2-l2a",
        "bbox": f"{west:.5f},{sued:.5f},{ost:.5f},{nord:.5f}",
        "datetime": f"{von.isoformat()}T00:00:00Z/{bis.isoformat()}T23:59:59Z",
        "limit": "40",
    }
    daten = _json(client, STAC_SEARCH + "?" + urlencode(werte), MAX_KATALOG_BYTES)
    eintraege = daten.get("features") if isinstance(daten, dict) else None
    if not isinstance(eintraege, list):
        return None
    beste: tuple[float, date] | None = None
    for eintrag in eintraege:
        if not isinstance(eintrag, dict):
            continue
        werte_e = _dict(eintrag.get("properties"))
        wolken = _zahl(werte_e.get("eo:cloud_cover"))
        try:
            tag = date.fromisoformat(str(werte_e.get("datetime", ""))[:10])
        except ValueError:
            continue
        if wolken is None or wolken > STAC_MAX_WOLKEN or tag > bis:
            continue
        # Bei gleichem Wolkenanteil gewinnt der neuere Tag.
        if beste is None or (wolken, -tag.toordinal()) < (beste[0], -beste[1].toordinal()):
            beste = (wolken, tag)
    return (beste[1], beste[0]) if beste else None


def satellitenbild(client: httpx.Client, lat: float, lon: float, *, quelle: str = "auto",
                   km: Any = None, datum: Any = None,
                   heute: date | None = None) -> dict[str, Any]:
    """Plant ein Satellitenbild: Adresse, Tag, Ausschnitt und Quellenangabe.

    Raises:
        BildquellenFehler: Bei falschen Angaben.
    """
    breite, laenge = koordinaten(lat, lon)
    try:
        km_wunsch = float(km) if km not in (None, "") else None
    except (TypeError, ValueError):
        km_wunsch = None
    sat = satellit_waehlen(quelle, km_wunsch)
    heute = heute or datetime.now(UTC).date()
    tag = tag_pruefen(datum, heute)
    if tag is not None and sat.layer and tag < sat.ab:
        gewuenscht = str(quelle or "auto").strip().lower() not in ("", "auto")
        if gewuenscht or tag < SATELLITEN["modis"].ab:
            raise BildquellenFehler(
                f"{sat.name.split(',')[0]} hat erst ab {sat.ab:%d.%m.%Y} Bilder. Für ältere Tage "
                "(ab 24.02.2000) nimm quelle=modis.")
        sat = SATELLITEN["modis"]
    kante = ausschnitt_km(sat, km)
    hinweis = ""
    if not sat.layer:
        return {"url": esri_url(breite, laenge, kante), "quelle": sat.name,
                "credit": sat.quelle, "km": kante, "datum": "",
                "hinweis": "Esri zeigt kein Aufnahmedatum; das Bild kann alt sein."}
    # Nur Sentinel-2: Landsat fliegt an anderen Tagen -- ein Sentinel-2-Tag gaebe dort ein
    # leeres Bild (20.1.0).
    if tag is None and sat.layer.startswith("HLS_S30"):
        try:
            klar = klarster_tag(client, breite, laenge, heute - timedelta(days=sat.tage_verzug))
        except BildquellenFehler:
            klar = None
        if klar:
            tag = klar[0]
            hinweis = (f"Klarster Tag der letzten {STAC_TAGE} Tage laut Sentinel-2-Katalog: "
                       f"etwa {klar[1]:.0f} % Wolken über der Kachel.")
        else:
            hinweis = "Kein wolkenarmer Tag im Katalog gefunden; das Bild ist vielleicht leer."
    if tag is None and sat.layer.startswith("HLS_L30"):
        hinweis = ("Landsat überfliegt einen Ort nur etwa alle 8 Tage. Ohne Datum ist das Bild "
                   "vielleicht leer; nimm dann ein Datum oder sentinel2.")
    if tag is None:
        tag = heute - timedelta(days=sat.tage_verzug)
    return {"url": gibs_url(sat, breite, laenge, kante, tag), "quelle": sat.name,
            "credit": sat.quelle, "km": kante, "datum": tag.isoformat(), "hinweis": hinweis}


# -- Webcams ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Kamera:
    """Eine Webcam aus einem offiziellen Katalog."""

    kennung: str
    name: str
    lat: float
    lon: float
    bild: str
    anbieter: str


@dataclass(frozen=True)
class Katalog:
    """Ein offizieller Kamera-Katalog mit seiner Gegend (west, sued, ost, nord)."""

    name: str
    url: str
    gegend: tuple[float, float, float, float]
    credit: str
    lesen: Callable[[Any], list[Kamera]]
    kopf: tuple[tuple[str, str], ...] = ()


def _dict(wert: Any) -> dict[str, Any]:
    return wert if isinstance(wert, dict) else {}


def _zahl(wert: Any) -> float | None:
    try:
        zahl = float(wert)
    except (TypeError, ValueError):
        return None
    return zahl if math.isfinite(zahl) else None


def _in(lat: float | None, lon: float | None,
        gegend: tuple[float, float, float, float]) -> bool:
    if lat is None or lon is None:
        return False
    west, sued, ost, nord = gegend
    return sued <= lat <= nord and west <= lon <= ost


def _name(wert: Any, ersatz: str) -> str:
    text = " ".join(str(wert or "").split())[:120]
    return text or ersatz


FINNLAND = (19.0, 59.5, 32.0, 70.5)
LONDON = (-0.6, 51.25, 0.4, 51.75)
BRITISH_COLUMBIA = (-139.5, 48.0, -114.0, 60.5)
NEW_YORK = (-74.3, 40.45, -73.65, 40.95)

FINTRAFFIC_BILD = "https://weathercam.digitraffic.fi/"
TFL_BILD = "https://s3-eu-west-1.amazonaws.com/jamcams.tfl.gov.uk/"
DRIVEBC_BILD = "https://www.drivebc.ca/images/"
NYC_BILD = "https://webcams.nyctmc.org/api/cameras/"
_FINTRAFFIC_ID = re.compile(r"^C\d{7}$")
_TFL_DATEI = re.compile(r"^[0-9]{5}\.[0-9]{5}\.(?:jpg|jpeg)$", re.IGNORECASE)
_NYC_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def lies_fintraffic(daten: Any) -> list[Kamera]:
    """Fintraffic/Digitraffic: Stationen mit Voreinstellungen, Bild = Kennung + .jpg."""
    kameras: list[Kamera] = []
    eintraege = daten.get("features") if isinstance(daten, dict) else None
    for eintrag in eintraege if isinstance(eintraege, list) else []:
        if not isinstance(eintrag, dict):
            continue
        werte = _dict(eintrag.get("properties"))
        station = str(werte.get("id") or "").strip()
        if not station or str(werte.get("collectionStatus") or "").upper() != "GATHERING":
            continue
        punkt = _dict(eintrag.get("geometry")).get("coordinates")
        if not isinstance(punkt, list) or len(punkt) < 2:
            continue
        lon, lat = _zahl(punkt[0]), _zahl(punkt[1])
        if not _in(lat, lon, FINNLAND) or lat is None or lon is None:
            continue
        for preset in werte.get("presets") or []:
            if not isinstance(preset, dict) or preset.get("inCollection") is not True:
                continue
            kennung = str(preset.get("id") or "").strip()
            if not _FINTRAFFIC_ID.fullmatch(kennung) or not kennung.startswith(station):
                continue
            kameras.append(Kamera("fi-" + kennung.lower(), _name(werte.get("name"), kennung),
                                  lat, lon, f"{FINTRAFFIC_BILD}{kennung}.jpg", "Fintraffic"))
    return kameras


def lies_tfl(daten: Any) -> list[Kamera]:
    """Transport for London JamCams: Bild nur aus dem offiziellen Bucket."""
    kameras: list[Kamera] = []
    for ort in daten if isinstance(daten, list) else []:
        if not isinstance(ort, dict):
            continue
        werte: dict[str, Any] = {}
        for eigenschaft in ort.get("additionalProperties") or []:
            if isinstance(eigenschaft, dict) and eigenschaft.get("key"):
                werte[str(eigenschaft["key"])] = eigenschaft.get("value")
        if str(werte.get("available", "")).lower() != "true":
            continue
        lat, lon = _zahl(ort.get("lat")), _zahl(ort.get("lon"))
        if not _in(lat, lon, LONDON) or lat is None or lon is None:
            continue
        bild = str(werte.get("imageUrl") or "").strip()
        if not bild.startswith(TFL_BILD):
            continue
        datei = bild[len(TFL_BILD):]
        if not _TFL_DATEI.fullmatch(datei):
            continue
        kennung = str(ort.get("id") or "").removeprefix("JamCams_")[:40]
        kameras.append(Kamera("tfl-" + kennung, _name(ort.get("commonName"), kennung), lat, lon,
                              TFL_BILD + datei, "Transport for London"))
    return kameras


def lies_drivebc(daten: Any) -> list[Kamera]:
    """DriveBC: Bild aus der Zahl der Kamera auf dem festen Host."""
    kameras: list[Kamera] = []
    for zeile in daten if isinstance(daten, list) else []:
        if not isinstance(zeile, dict):
            continue
        if zeile.get("is_on") is not True or zeile.get("should_appear") is not True:
            continue
        nummer = zeile.get("id")
        if not isinstance(nummer, int) or isinstance(nummer, bool) or not 0 < nummer < 10**9:
            continue
        punkt = _dict(zeile.get("location")).get("coordinates")
        if not isinstance(punkt, list) or len(punkt) < 2:
            continue
        lon, lat = _zahl(punkt[0]), _zahl(punkt[1])
        if not _in(lat, lon, BRITISH_COLUMBIA) or lat is None or lon is None:
            continue
        kameras.append(Kamera(f"drivebc-{nummer}", _name(zeile.get("name"), str(nummer)),
                              lat, lon, f"{DRIVEBC_BILD}{nummer}.jpg", "DriveBC"))
    return kameras


def lies_nyc(daten: Any) -> list[Kamera]:
    """NYC DOT: Bild aus der UUID der Kamera; die Bildadresse im Katalog zaehlt nicht."""
    kameras: list[Kamera] = []
    for zeile in daten if isinstance(daten, list) else []:
        if not isinstance(zeile, dict):
            continue
        online = zeile.get("isOnline")
        if not (online is True or str(online).strip().lower() == "true"):
            continue
        kennung = str(zeile.get("id") or "").strip()
        if not _NYC_ID.fullmatch(kennung):
            continue
        lat, lon = _zahl(zeile.get("latitude")), _zahl(zeile.get("longitude"))
        if not _in(lat, lon, NEW_YORK) or lat is None or lon is None:
            continue
        kameras.append(Kamera("nyc-" + kennung.lower(), _name(zeile.get("name"), kennung[:8]),
                              lat, lon, f"{NYC_BILD}{kennung.lower()}/image", "NYC DOT"))
    return kameras


KATALOGE: tuple[Katalog, ...] = (
    Katalog("Fintraffic (Finnland)", "https://tie.digitraffic.fi/api/weathercam/v1/stations",
            FINNLAND, "Fintraffic / digitraffic.fi, Lizenz CC BY 4.0", lies_fintraffic,
            (("Digitraffic-User", "Aquaticy"),)),
    Katalog("Transport for London", "https://api.tfl.gov.uk/Place/Type/JamCam", LONDON,
            "Powered by TfL Open Data", lies_tfl),
    Katalog("DriveBC (British Columbia)", "https://www.drivebc.ca/api/webcams/",
            BRITISH_COLUMBIA, "DriveBC, Government of British Columbia", lies_drivebc),
    Katalog("NYC DOT", "https://webcams.nyctmc.org/api/cameras", NEW_YORK,
            "New York City Department of Transportation", lies_nyc),
)

_SPEICHER: dict[str, tuple[float, list[Kamera]]] = {}
_SPERRE = threading.Lock()


def katalog_laden(client: httpx.Client, katalog: Katalog,
                  jetzt: float | None = None) -> list[Kamera]:
    """Laedt einen Katalog oder nimmt ihn aus dem Speicher (eine Stunde)."""
    jetzt = time.monotonic() if jetzt is None else jetzt
    with _SPERRE:
        gemerkt = _SPEICHER.get(katalog.url)
        if gemerkt and jetzt - gemerkt[0] < KATALOG_TTL:
            return gemerkt[1]
    kameras = katalog.lesen(_json(client, katalog.url, MAX_KATALOG_BYTES,
                                  dict(katalog.kopf)))
    with _SPERRE:
        _SPEICHER[katalog.url] = (jetzt, kameras)
    return kameras


def webcams_suchen(client: httpx.Client, lat: float, lon: float, *, radius_km: Any = 25,
                   anzahl: Any = 3) -> dict[str, Any]:
    """Die naechsten Webcams aus den offiziellen Katalogen.

    Raises:
        BildquellenFehler: Bei falschen Koordinaten.
    """
    breite, laenge = koordinaten(lat, lon)
    # 20.1.0: 0 heisst "so klein wie moeglich", nicht "Standard".
    radius = _zahl(radius_km)
    radius = min(MAX_RADIUS_KM, max(1.0, 25.0 if radius is None else radius))
    zahl = _zahl(anzahl)
    wieviel = int(3 if zahl is None else zahl)
    wieviel = min(MAX_WEBCAMS, max(1, wieviel))
    passend = [k for k in KATALOGE
               if _in(breite, laenge, _gross(k.gegend, radius))]
    if not passend:
        return {"kameras": [], "hinweis": (
            "Für diesen Ort hat Aquaticy keinen offiziellen Kamera-Katalog (bisher: "
            + ", ".join(k.name for k in KATALOGE) + "). Suche dann nach der offiziellen "
            "Webcam-Seite der Stadt oder des Betreibers und öffne sie mit "
            "inspect_public_visual.")}
    treffer: list[tuple[float, Kamera, Katalog]] = []
    fehler: list[str] = []
    for katalog in passend:
        try:
            kameras = katalog_laden(client, katalog)
        except BildquellenFehler as exc:
            fehler.append(f"{katalog.name}: {exc}")
            continue
        for kamera in kameras:
            abstand = entfernung_km(breite, laenge, kamera.lat, kamera.lon)
            if abstand <= radius:
                treffer.append((abstand, kamera, katalog))
    treffer.sort(key=lambda t: t[0])
    ergebnis: dict[str, Any] = {"kameras": [
        {"name": k.name, "anbieter": k.anbieter, "abstand_km": round(a, 2),
         "lat": round(k.lat, 5), "lon": round(k.lon, 5), "bild": k.bild, "credit": kat.credit}
        for a, k, kat in treffer[:wieviel]]}
    if fehler:
        ergebnis["fehler"] = fehler
    if not treffer and not fehler:
        ergebnis["hinweis"] = f"Im Umkreis von {radius:.0f} km steht keine Kamera im Katalog."
    return ergebnis


def _gross(gegend: tuple[float, float, float, float],
           radius_km: float) -> tuple[float, float, float, float]:
    """Erweitert die Gegend um den Suchradius (grob in Grad)."""
    rand = radius_km / 111.0
    west, sued, ost, nord = gegend
    return west - rand * 2, sued - rand, ost + rand * 2, nord + rand


# -- Netz -------------------------------------------------------------------------------------

def _json(client: httpx.Client, url: str, grenze: int,
          kopf: dict[str, str] | None = None) -> Any:
    """JSON ueber netguard holen.

    Raises:
        BildquellenFehler: Wenn die Quelle nicht antwortet oder kein JSON liefert.
    """
    try:
        antwort = netguard.get(client, url, max_bytes=grenze, follow_redirects=False,
                               headers={"Accept": "application/json", **(kopf or {})})
    except netguard.BlockedTarget:
        raise BildquellenFehler("Die Quelle ist nicht öffentlich erreichbar.") from None
    except netguard.TooLarge:
        raise BildquellenFehler("Die Antwort der Quelle ist zu groß.") from None
    except httpx.HTTPError:
        raise BildquellenFehler("Die Quelle ist gerade nicht erreichbar.") from None
    if antwort.status_code != 200:
        raise BildquellenFehler(f"Die Quelle antwortet mit HTTP {antwort.status_code}.")
    try:
        return antwort.json()
    except ValueError:
        raise BildquellenFehler("Die Quelle liefert kein gültiges JSON.") from None


def client(user_agent: str = "") -> httpx.Client:
    """Ein abgesicherter Client fuer Kataloge, Ortssuche und den Sentinel-2-Katalog."""
    kopf = {"User-Agent": user_agent or "Aquaticy"}
    return netguard.guarded_client(timeout=20.0, headers=kopf, follow_redirects=False)

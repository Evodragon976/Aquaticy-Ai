"""20.0.0: Satellitenbilder und Webcams wie bei God's Eye View -- ohne Konto, ohne Schluessel.

Dazu: LiteLLM holt beim Import nichts mehr von GitHub, av ohne zurueckgezogene Fassung.
Alles ohne Netz: die Kataloge sind nachgestellt (auch mit feindlichen Eintraegen).
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from aquaticy import bildquellen as bq
from aquaticy.config import Settings
from aquaticy.fetch import PublicVisual
from aquaticy.tools import Toolbox

ROOT = Path(__file__).resolve().parents[1]
HEUTE = date(2026, 12, 10)
KEIN: Any = None  # ohne Netz: _json ist in jedem Test ersetzt


@pytest.fixture(autouse=True)
def _leerer_speicher() -> None:
    bq._SPEICHER.clear()


def _abfrage(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query, keep_blank_values=True).items()}


# -- ohne Konto und ohne Schluessel --------------------------------------------------------

def test_every_source_works_without_login_or_api_key() -> None:
    adressen = [bq.GIBS_WMS, bq.ESRI_EXPORT, bq.STAC_SEARCH, bq.GEOCODER,
                *(k.url for k in bq.KATALOGE),
                bq.gibs_url(bq.SATELLITEN["viirs"], 52.5, 13.4, 100, HEUTE),
                bq.esri_url(52.5, 13.4, 2)]
    for adresse in adressen:
        assert adresse.startswith("https://"), adresse
        teile = urlsplit(adresse)
        assert not teile.username and not teile.password
        schluessel = {k.lower() for k in _abfrage(adresse)}
        assert not schluessel & {"key", "api_key", "apikey", "app_key", "token",
                                 "access_token", "client_id"}, adresse
    for katalog in bq.KATALOGE:
        for name, _wert in katalog.kopf:
            assert "auth" not in name.lower() and "key" not in name.lower()


# -- Satellit -------------------------------------------------------------------------------

def test_gibs_snapshot_url_has_layer_box_and_day() -> None:
    url = bq.gibs_url(bq.SATELLITEN["sentinel2"], 50.0, 8.0, 12, date(2026, 12, 1))
    assert url.startswith(bq.GIBS_WMS + "?")
    werte = _abfrage(url)
    assert werte["LAYERS"] == "HLS_S30_Nadir_BRDF_Adjusted_Reflectance"
    assert werte["TIME"] == "2026-12-01"
    assert werte["SRS"] == "EPSG:4326"
    assert werte["FORMAT"] == "image/png", "HLS gibt es bei GIBS als PNG"
    viirs = _abfrage(bq.gibs_url(bq.SATELLITEN["viirs"], 50.0, 8.0, 100, date(2026, 12, 1)))
    assert viirs["LAYERS"] == "VIIRS_NOAA21_CorrectedReflectance_TrueColor"
    assert viirs["FORMAT"] == "image/jpeg"
    west, sued, ost, nord = (float(x) for x in werte["BBOX"].split(","))
    assert west < 8.0 < ost and sued < 50.0 < nord
    assert abs((nord - sued) * 111.32 - 12) < 0.1
    assert int(werte["WIDTH"]) <= bq.BILD_PIXEL and int(werte["HEIGHT"]) <= bq.BILD_PIXEL


def test_wrong_places_and_days_are_refused() -> None:
    for lat, lon in ((91, 0), (0, 181), ("x", 1), (float("nan"), 1), (None, None)):
        with pytest.raises(bq.BildquellenFehler):
            bq.koordinaten(lat, lon)
    for tag in ("2026-12-11", "1999-12-31", "2026-02-30", "gestern", "2026-1-1"):
        with pytest.raises(bq.BildquellenFehler):
            bq.tag_pruefen(tag, HEUTE)
    with pytest.raises(bq.BildquellenFehler):
        bq.satellit_waehlen("spionage", None)


def test_size_is_clamped_to_what_the_source_can_show() -> None:
    sat = bq.SATELLITEN["sentinel2"]
    assert bq.ausschnitt_km(sat, 100000) == sat.km_max
    assert bq.ausschnitt_km(sat, 0) == sat.km_min
    assert bq.ausschnitt_km(sat, "quatsch") == sat.km_standard
    assert bq.ausschnitt_km(sat, float("inf")) == sat.km_standard
    assert bq.satellit_waehlen("auto", None).layer.startswith("HLS_S30")
    assert bq.satellit_waehlen("auto", 500).layer.startswith("VIIRS")


def test_the_clearest_recent_day_is_chosen_from_the_sentinel2_catalog(monkeypatch) -> None:
    gesehen: list[str] = []

    def katalog(client: Any, url: str, grenze: int, kopf: Any = None) -> Any:
        gesehen.append(url)
        return {"features": [
            {"properties": {"datetime": "2026-12-01T10:00:00Z", "eo:cloud_cover": 80}},
            {"properties": {"datetime": "2026-11-20T10:00:00Z", "eo:cloud_cover": 3.5}},
            {"properties": {"datetime": "2026-11-25T10:00:00Z", "eo:cloud_cover": 3.5}},
            {"properties": {"datetime": "2027-01-01T10:00:00Z", "eo:cloud_cover": 0}},
            {"properties": {"datetime": "kaputt", "eo:cloud_cover": 0}},
            {"properties": {"datetime": "2026-11-21T10:00:00Z", "eo:cloud_cover": "NaN"}},
            "Unsinn",
        ]}

    monkeypatch.setattr(bq, "_json", katalog)
    plan = bq.satellitenbild(KEIN, 48.1, 11.6, quelle="sentinel2", heute=HEUTE)
    assert gesehen and gesehen[0].startswith(bq.STAC_SEARCH + "?")
    assert _abfrage(gesehen[0])["collections"] == "sentinel-2-l2a"
    # gleich wenig Wolken: der neuere Tag; die Zukunft und Kaputtes zaehlen nicht
    assert plan["datum"] == "2026-11-25"
    assert _abfrage(plan["url"])["TIME"] == "2026-11-25"
    assert "4 % Wolken" in plan["hinweis"]
    assert "Copernicus" in plan["credit"]


def test_a_given_day_skips_the_catalog_and_esri_has_no_day(monkeypatch) -> None:
    def nie(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("kein Katalog noetig")

    monkeypatch.setattr(bq, "_json", nie)
    plan = bq.satellitenbild(KEIN, 0, 0, quelle="landsat", datum="2026-06-01",
                             heute=HEUTE)
    assert plan["datum"] == "2026-06-01"
    esri = bq.satellitenbild(KEIN, 0, 0, quelle="esri", heute=HEUTE)
    assert esri["url"].startswith(bq.ESRI_EXPORT + "?")
    assert esri["datum"] == "" and "kein Aufnahmedatum" in esri["hinweis"]
    viirs = bq.satellitenbild(KEIN, 0, 0, quelle="viirs", heute=HEUTE)
    assert viirs["datum"] == "2026-12-09"


# -- Webcams --------------------------------------------------------------------------------

FINTRAFFIC = {"features": [
    {"geometry": {"coordinates": [24.94, 60.17, 0]},
     "properties": {"id": "C01234", "name": "Helsinki Kehä", "collectionStatus": "GATHERING",
                    "presets": [{"id": "C0123401", "inCollection": True},
                                {"id": "C0123402", "inCollection": False},
                                {"id": "../../evil", "inCollection": True},
                                {"id": "C9999901", "inCollection": True}]}},
    {"geometry": {"coordinates": [24.95, 60.18]},
     "properties": {"id": "C05555", "collectionStatus": "REMOVED_TEMPORARILY",
                    "presets": [{"id": "C0555501", "inCollection": True}]}},
    {"geometry": {"coordinates": [13.4, 52.5]},
     "properties": {"id": "C07777", "collectionStatus": "GATHERING",
                    "presets": [{"id": "C0777701", "inCollection": True}]}},
]}

TFL = [
    {"id": "JamCams_00001.01234", "commonName": "Tower Bridge", "lat": 51.5055, "lon": -0.0754,
     "additionalProperties": [
         {"key": "available", "value": "true"},
         {"key": "imageUrl", "value": bq.TFL_BILD + "00001.01234.jpg"}]},
    {"id": "JamCams_00001.06666", "commonName": "Boese", "lat": 51.5, "lon": -0.1,
     "additionalProperties": [
         {"key": "available", "value": "true"},
         {"key": "imageUrl", "value": "https://evil.example/00001.06666.jpg"}]},
    {"id": "JamCams_00001.07777", "commonName": "Pfad", "lat": 51.5, "lon": -0.1,
     "additionalProperties": [
         {"key": "available", "value": "true"},
         {"key": "imageUrl", "value": bq.TFL_BILD + "../x/00001.07777.jpg"}]},
    {"id": "JamCams_00001.08888", "commonName": "Aus", "lat": 51.5, "lon": -0.1,
     "additionalProperties": [{"key": "available", "value": "false"}]},
]

DRIVEBC = [
    {"id": 42, "name": "Lions Gate", "is_on": True, "should_appear": True,
     "location": {"coordinates": [-123.13, 49.31]}},
    {"id": "42; rm", "is_on": True, "should_appear": True,
     "location": {"coordinates": [-123.13, 49.31]}},
    {"id": True, "is_on": True, "should_appear": True,
     "location": {"coordinates": [-123.13, 49.31]}},
    {"id": 7, "is_on": False, "should_appear": True,
     "location": {"coordinates": [-123.13, 49.31]}},
]

NYC = [
    {"id": "0BF6A5E2-1111-2222-3333-444455556666", "name": "5 Av @ 42 St", "isOnline": "true",
     "latitude": 40.7527, "longitude": -73.9813, "imageUrl": "https://evil.example/x.jpg"},
    {"id": "nicht-uuid", "isOnline": True, "latitude": 40.75, "longitude": -73.98},
]


def test_catalog_parsers_build_image_urls_only_on_fixed_official_hosts() -> None:
    fi = bq.lies_fintraffic(FINTRAFFIC)
    assert [k.bild for k in fi] == [bq.FINTRAFFIC_BILD + "C0123401.jpg"]
    tfl = bq.lies_tfl(TFL)
    assert [k.bild for k in tfl] == [bq.TFL_BILD + "00001.01234.jpg"]
    bc = bq.lies_drivebc(DRIVEBC)
    assert [k.bild for k in bc] == [bq.DRIVEBC_BILD + "42.jpg"]
    ny = bq.lies_nyc(NYC)
    assert [k.bild for k in ny] == [bq.NYC_BILD + "0bf6a5e2-1111-2222-3333-444455556666/image"]
    for liste in (fi, tfl, bc, ny):
        for kamera in liste:
            assert "evil" not in kamera.bild and ".." not in kamera.bild
    for leser in (bq.lies_fintraffic, bq.lies_tfl, bq.lies_drivebc, bq.lies_nyc):
        assert leser(None) == [] and leser("x") == [] and leser({"features": 5}) == []


def test_only_catalogs_for_the_region_are_loaded_and_kept_for_an_hour(monkeypatch) -> None:
    geladen: list[str] = []
    daten = {k.url: d for k, d in zip(bq.KATALOGE, (FINTRAFFIC, TFL, DRIVEBC, NYC), strict=True)}

    def katalog(client: Any, url: str, grenze: int, kopf: Any = None) -> Any:
        geladen.append(url)
        assert grenze == bq.MAX_KATALOG_BYTES
        return daten[url]

    monkeypatch.setattr(bq, "_json", katalog)
    ergebnis = bq.webcams_suchen(KEIN, 51.5074, -0.1278, radius_km=10)
    assert geladen == ["https://api.tfl.gov.uk/Place/Type/JamCam"]
    assert [k["name"] for k in ergebnis["kameras"]] == ["Tower Bridge"]
    assert ergebnis["kameras"][0]["credit"] == "Powered by TfL Open Data"
    assert 0 < ergebnis["kameras"][0]["abstand_km"] < 10
    bq.webcams_suchen(KEIN, 51.5074, -0.1278)
    assert len(geladen) == 1, "eine Stunde aus dem Speicher"
    berlin = bq.webcams_suchen(KEIN, 52.52, 13.40)
    assert berlin["kameras"] == [] and "inspect_public_visual" in berlin["hinweis"]
    assert len(geladen) == 1, "ohne passenden Katalog kein Abruf"


def test_radius_and_count_are_limited(monkeypatch) -> None:
    viele = [{"id": n, "name": f"Kamera {n}", "is_on": True, "should_appear": True,
              "location": {"coordinates": [-123.1 + n / 1000, 49.3]}} for n in range(1, 40)]
    monkeypatch.setattr(bq, "_json", lambda *a, **k: viele)
    ergebnis = bq.webcams_suchen(KEIN, 49.3, -123.1, radius_km=10**6, anzahl=999)
    namen = [k["name"] for k in ergebnis["kameras"]]
    assert len(namen) == bq.MAX_WEBCAMS
    assert namen[0] == "Kamera 1", "die naechste zuerst"


# -- Werkzeuge ------------------------------------------------------------------------------

class _BildFetcher:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def load_public_visual(self, url: str) -> tuple[PublicVisual, str]:
        self.urls.append(url)
        return PublicVisual(url, b"jpeg", "image/jpeg"), ""


def test_satellite_tool_shows_the_image_with_source_day_and_credit(
        settings: Settings, monkeypatch) -> None:
    monkeypatch.setattr(bq, "_json", lambda *a, **k: {"features": [
        {"properties": {"datetime": "2026-11-30T10:00:00Z", "eo:cloud_cover": 1}}]})
    fetcher = _BildFetcher()
    fragen: list[str] = []
    box = Toolbox(settings, fetcher=fetcher,
                  visual_inspector=lambda url, frage: fragen.append(frage) or "Felder, ein See")
    ergebnis = box.call("satellite_image", {"lat": 47.6, "lon": 9.4, "question": "Ist Eis da?"})
    assert ergebnis["observation"] == "Felder, ein See"
    assert fetcher.urls[0].startswith(bq.GIBS_WMS + "?")
    assert ergebnis["aufnahmetag"] == "2026-11-30"
    assert "NASA GIBS" in ergebnis["credit"]
    assert fragen == ["Ist Eis da?"]
    assert "2026-11-30" in box.stats.visuals[0]["title"]
    assert "NASA GIBS" in box.stats.visuals[0]["title"]
    falsch = box.call("satellite_image", {"lat": 100, "lon": 0, "question": "x"})
    assert "error" in falsch and len(fetcher.urls) == 1


def test_webcam_tool_lists_cameras_and_checks_the_nearest(
        settings: Settings, monkeypatch) -> None:
    monkeypatch.setattr(bq, "_json", lambda *a, **k: NYC)
    fetcher = _BildFetcher()
    box = Toolbox(settings, fetcher=fetcher,
                  visual_inspector=lambda url, frage: "nasse Straße")
    nur_liste = box.call("webcams_near", {"lat": 40.75, "lon": -73.98})
    assert nur_liste["kameras"][0]["anbieter"] == "NYC DOT" and fetcher.urls == []
    mit_frage = box.call("webcams_near", {"lat": 40.75, "lon": -73.98,
                                          "question": "Regnet es?"})
    assert mit_frage["beobachtung"]["observation"] == "nasse Straße"
    assert fetcher.urls == [bq.NYC_BILD + "0bf6a5e2-1111-2222-3333-444455556666/image"]


def test_new_tools_follow_the_same_safety_rules_as_inspect_public_visual() -> None:
    from aquaticy import agent, coworker, guardrails, injection, tools

    for name in ("satellite_image", "webcams_near"):
        assert tools.WORK_TOOLS[name] == "seite"
        assert name in tools.UNTRUSTED_SOURCES, "Kataloge und Bilder sind fremder Inhalt"
        assert name in agent.WEB_TOOLS
        assert name in coworker.FORBIDDEN
        assert name in guardrails.SENSITIVE_TOOLS
        assert injection.OUTBOUND[name] == {"place": "text"}
    assert "Personen" in tools.SATELLITE_SCHEMA["function"]["description"]
    assert "Personen" in tools.WEBCAMS_SCHEMA["function"]["description"]


def test_tools_are_offered_only_with_visual_sources_switched_on(settings: Settings) -> None:
    from aquaticy.agent import Agent

    bot = Agent(settings, cache=None)
    bot.online = True
    bot.visual_sources = False
    namen = {s["function"]["name"] for s in bot.tools}
    assert "satellite_image" not in namen and "webcams_near" not in namen
    bot.visual_sources = True
    namen = {s["function"]["name"] for s in bot.tools}
    assert {"satellite_image", "webcams_near", "inspect_public_visual"} <= namen


# -- leichter und schneller -----------------------------------------------------------------

def test_litellm_does_not_fetch_from_github_at_import() -> None:
    import aquaticy  # noqa: F401

    assert os.environ.get("LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS") == "True"


def test_no_yanked_av_version() -> None:
    zeilen = (ROOT / "constraints.txt").read_text(encoding="utf-8").splitlines()
    assert "av==18.1.0" not in zeilen


def test_starting_does_not_load_the_page_extractor() -> None:
    import subprocess
    import sys

    code = ("import sys, aquaticy.web, aquaticy.agent, aquaticy.tools, aquaticy.cli; "
            "print(sorted(m for m in ('trafilatura', 'lxml', 'litellm') if m in sys.modules))")
    aus = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=ROOT, check=True, timeout=120)
    assert aus.stdout.strip() == "[]", aus.stdout + aus.stderr


def test_courlan_without_babel_saves_33_mb() -> None:
    # 20.0.0: courlan 1.5.0 braucht Babel nicht mehr (33 MB Sprachdaten weniger).
    zeilen = (ROOT / "constraints.txt").read_text(encoding="utf-8").splitlines()
    assert "courlan==1.5.0" in zeilen
    assert not any(z.startswith("babel==") for z in zeilen)

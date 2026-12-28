"""20.2.5: Funde aus dem Lesen von netguard.py, fetch.py und auth.py."""

from __future__ import annotations

import gzip
import io
import time
from pathlib import Path

import httpx
import pytest

from aquaticy import fetch, netguard
from aquaticy.auth import AuthStore
from aquaticy.devices import clean_device, new_device_token


@pytest.fixture(autouse=True)
def _oeffentlich(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(netguard, "_host_check", lambda *a, **k: ("", False))


def _client(koerper: bytes, kopf: dict[str, str], status: int = 200) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(
        lambda _r: httpx.Response(status, headers=kopf, stream=httpx.ByteStream(koerper))))


def _abrufer(antworten: dict[str, httpx.Response]) -> fetch.Fetcher:
    abrufer = fetch.Fetcher("AquaticyBot/1.0", delay_seconds=0, enable_browser=False)
    abrufer._client = httpx.Client(transport=httpx.MockTransport(
        lambda r: antworten.get(r.url.path) or httpx.Response(404)))
    abrufer.robots = fetch.RobotsPolicy(abrufer._client, "AquaticyBot/1.0")
    return abrufer


# -- gzip -----------------------------------------------------------------------------------------

def test_an_answer_of_several_gzip_parts_is_read_to_the_end() -> None:
    """RFC 1952 erlaubt mehrere Teile hintereinander. Vorher endete die Seite nach dem ersten."""
    koerper = b"".join(gzip.compress(f"Teil {n} ".encode()) for n in range(5))
    antwort = netguard.get(_client(koerper, {"content-encoding": "gzip"}),
                           "https://example.org/x", max_bytes=1000)
    assert antwort.content == b"Teil 0 Teil 1 Teil 2 Teil 3 Teil 4 "
    with pytest.raises(netguard.TooLarge):
        netguard.get(_client(koerper, {"content-encoding": "gzip"}), "https://example.org/x",
                     max_bytes=20)


def test_countless_empty_gzip_parts_are_refused() -> None:
    koerper = gzip.compress(b"") * 5000 + gzip.compress(b"ende")
    with pytest.raises(httpx.DecodingError):
        netguard.get(_client(koerper, {"content-encoding": "gzip"}), "https://example.org/x",
                     max_bytes=1000)


@pytest.mark.parametrize("status", [200, 404])
def test_an_empty_body_with_a_gzip_header_is_just_empty(status: int) -> None:
    """Manche Server schicken bei 404 den Kopf, aber keinen Inhalt: Das war ein Lesefehler."""
    antwort = netguard.get(_client(b"", {"content-encoding": "gzip"}, status),
                           "https://example.org/x", max_bytes=1000)
    assert antwort.status_code == status and antwort.content == b""


def test_a_cut_off_gzip_answer_is_still_an_error() -> None:
    with pytest.raises(httpx.DecodingError):
        netguard.get(_client(gzip.compress(b"x" * 500)[:-12], {"content-encoding": "gzip"}),
                     "https://example.org/x", max_bytes=1000)


# -- Zeichensatz, den die Quelle nennt ------------------------------------------------------------

def test_a_foreign_robots_file_cannot_choose_a_slow_charset() -> None:
    """"charset=punycode" rechnet quadratisch: 300 KB hielten Aquaticy viele Sekunden an."""
    boese = httpx.Response(200, headers={"content-type": "text/plain; charset=punycode"},
                           content=b"a-" + b"b" * 300_000)
    abrufer = _abrufer({"/robots.txt": boese, "/x": httpx.Response(
        200, headers={"content-type": "text/plain"}, text="Wort " * 100)})
    beginn = time.monotonic()
    assert abrufer.fetch("https://a.example/x").ok
    assert time.monotonic() - beginn < 1.5


def test_a_picture_page_cannot_choose_a_slow_charset() -> None:
    boese = httpx.Response(200, headers={"content-type": "text/html; charset=punycode"},
                           content=b"a-" + b"b" * 300_000)
    beginn = time.monotonic()
    _abrufer({"/x": boese}).load_public_visual("https://b.example/x")
    assert time.monotonic() - beginn < 1.5


# -- PDF ------------------------------------------------------------------------------------------

def _pdf(inhalt: bytes, formular: bytes = b"") -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    n = NameObject
    schrift = DictionaryObject({n("/F1"): DictionaryObject({
        n("/Type"): n("/Font"), n("/Subtype"): n("/Type1"), n("/BaseFont"): n("/Helvetica")})})
    quellen = DictionaryObject({n("/Font"): schrift})
    schreiber = PdfWriter()
    if formular:
        kiste = DecodedStreamObject()
        kiste.set_data(formular)
        kiste.update({n("/Type"): n("/XObject"), n("/Subtype"): n("/Form"),
                      n("/Resources"): DictionaryObject({n("/Font"): schrift})})
        quellen[n("/XObject")] = DictionaryObject(
            {n("/X"): schreiber._add_object(kiste.flate_encode())})
    for text in (inhalt, b"BT /F1 12 Tf (Seite zwei) Tj ET"):
        seite = schreiber.add_blank_page(200, 200)
        strom = DecodedStreamObject()
        strom.set_data(text)
        seite[n("/Contents")] = schreiber._add_object(strom.flate_encode())
        seite[n("/Resources")] = quellen
    puffer = io.BytesIO()
    schreiber.write(puffer)
    return puffer.getvalue()


def test_the_time_limit_also_holds_inside_one_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """Eine Grafik, die eine Seite tausendmal zeichnet: 1 KB PDF rechnete minutenlang."""
    monkeypatch.setattr(fetch, "PDF_ZEIT", 0.5)
    daten = _pdf(b"/X Do " * 4000, b"BT /F1 12 Tf " + b"(a) Tj " * 1000 + b"ET")
    assert len(daten) < 3000
    beginn = time.monotonic()
    ergebnis = fetch.pdf_lesen(daten)
    assert time.monotonic() - beginn < 3
    assert ergebnis.seiten == 2 and ergebnis.gelesen == 0


def test_a_page_with_countless_commands_does_not_cost_the_other_pages() -> None:
    ergebnis = fetch.pdf_lesen(_pdf(b"BT /F1 12 Tf " + b"(a) Tj " * 400_000 + b"ET"))
    assert ergebnis.text == "Seite zwei" and ergebnis.gelesen == 2


# -- Anmeldung ------------------------------------------------------------------------------------

@pytest.mark.parametrize("einzel", [True, False])
def test_the_own_device_is_known_when_signing_in_with_the_user_name(
        tmp_path: Path, einzel: bool) -> None:
    """Sonst kostet jeder Tippfehler im Passwort eine "Bist du ein Mensch?"-Aufgabe."""
    store = AuthStore(tmp_path, "pro-code-123", "ultra-code-1234", single=einzel)
    konto = store.register("a@example.org", "ein-langes-passwort", "normal", "ultra-code-1234",
                           username="Anna Muster", terms_accepted=True, terms_version="x")
    geraet = clean_device({}, user_agent="Mozilla/5.0 Firefox/140.0", cookie=new_device_token())
    assert not store.seen_device_for_login("anna muster", geraet)
    store.note_device(konto.id, geraet)
    assert store.seen_device_for_login(" anna  MUSTER ", geraet)
    assert store.seen_device_for_login("a@example.org", geraet)
    assert not store.seen_device_for_login("jemand", geraet)
    fremd = clean_device({}, user_agent="Mozilla/5.0 Firefox/140.0", cookie=new_device_token())
    assert not store.seen_device_for_login("Anna Muster", fremd)


# -- Grosse PDF ohne passende Angabe --------------------------------------------------------------

@pytest.mark.parametrize("art", ["", "application/force-download", "application/download"])
def test_a_big_pdf_without_the_right_type_is_not_cut(art: str) -> None:
    """Nach 4 MB abgeschnitten, liess sich die PDF nicht mehr oeffnen."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject

    satz = b"(Alles da, von der ersten bis zur letzten Seite im Bericht.) Tj "
    schreiber = PdfWriter(clone_from=io.BytesIO(_pdf(b"BT /F1 12 Tf " + satz * 9 + b"ET")))
    ballast = DecodedStreamObject()
    ballast.set_data(b"%" + bytes(range(256)) * 18_000)
    schreiber._add_object(ballast)
    puffer = io.BytesIO()
    schreiber.write(puffer)
    daten = puffer.getvalue()
    assert len(daten) > fetch.MAX_HTML_BYTES
    ergebnis = _abrufer({"/bericht": httpx.Response(
        200, content=daten, headers={"content-type": art} if art else {})}).fetch(
            "https://example.org/bericht")
    assert "Alles da" in ergebnis.text, ergebnis.skipped_reason


def test_other_big_files_are_still_cut() -> None:
    """Gegenprobe: Von Webseiten, Bildern und Videos kommen hoechstens 4 MB."""
    for art in ("text/html; charset=utf-8", "application/xhtml+xml", "application/json",
                "video/mp4", "image/png", "text/plain"):
        assert fetch._page_limit(httpx.Headers({"content-type": art})) == (
            fetch.MAX_HTML_BYTES, True)


def test_a_page_full_of_pictures_does_not_ask_for_every_name(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """80 Bilder auf 80 fremden Domains: Jeder Name wurde einzeln aufgeloest, je bis zu 2 s."""
    gefragt: list[str] = []

    def pruefen(name: str, *_: object, **__: object) -> tuple[str, bool]:
        gefragt.append(name)
        return ("nicht oeffentlich", False) if name.startswith("bild") else ("", False)

    monkeypatch.setattr(netguard, "_host_check", pruefen)
    seite = "<html><body>" + "".join(
        f'<img src="https://bild{n}.example/a.jpg">' for n in range(80)) + "</body></html>"
    abrufer = _abrufer({"/galerie": httpx.Response(200, html=seite)})
    abrufer.load_public_visual("https://example.org/galerie")
    assert 0 < len({n for n in gefragt if n.startswith("bild")}) <= 3

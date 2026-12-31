"""Private, user-scoped snapshots used by visual research and monitoring."""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from pathlib import Path

MIME_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    # 21.0.0: Videos gibt es nur von Aquaticy selbst (Marke -ki) -- nie hochgeladen. Ebenso
    # Audiodateien (21.1.4).
    "video/mp4": ".mp4",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
}
#: Diese Typen spielt die Seite ab. Der Browser holt sie in Abschnitten (``web.video_bereich``).
ZUM_ABSPIELEN = ("video/mp4", "audio/mpeg", "audio/wav")
MEDIA_ID = re.compile(r"^[0-9]{13}-[0-9a-f]{16}(?:(?:-fest|-ki)?\.(?:jpg|png|webp|gif)|"
                      r"-ki\.(?:mp4|mp3|wav))$")
MAX_SNAPSHOTS = 200


AI_MARK = "-ki"
MAX_AI_IMAGES = 300


MAX_KEPT = 200


KEEP_MARK = "-fest"


#: 19.0.0: so viele Pixel hat ein Bild aus der virtual machine hoechstens (Schutz vor
#: "Dekompressionsbomben": ein kleines PNG, das beim Oeffnen Gigabytes braucht).
MAX_PIXELS = 40_000_000
#: 19.0.1: so lang ist die laengste Seite eines Bildes fuer den Chat hoechstens.
MAX_SEITE = 4096


class BildFehler(ValueError):
    """Ein Bild, das sich nicht zeigen laesst -- die Meldung ist fuer Menschen."""


def reencode_image(data: bytes, max_pixels: int = MAX_PIXELS,
                   seite: int = MAX_SEITE) -> tuple[bytes, str, int, int]:
    """Prueft ein Rasterbild und schreibt es neu (PNG, grosse Fotos als JPEG).

    Neu geschrieben ist es ein sauberes Bild: ohne EXIF (etwa GPS), ohne angehaengte Daten,
    ohne zweites Format in derselben Datei. SVG und alles andere ausser Rasterbildern geht nicht.

    Raises:
        ValueError: kein (unterstuetztes) Bild oder zu gross.
    """
    import io

    from PIL import Image, ImageOps

    erlaubt = {"PNG", "JPEG", "GIF", "WEBP", "BMP"}
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.format not in erlaubt:
                raise BildFehler("Nur PNG, JPEG, GIF, WebP oder BMP.")
            breite, hoehe = probe.size
            if breite * hoehe > max_pixels:
                raise BildFehler("Das Bild ist zu groß.")
            probe.verify()
        with Image.open(io.BytesIO(data)) as bild:
            bild.seek(0)
            bild.load()
            # 19.0.1: erst nach der EXIF-Angabe drehen -- sonst lag ein Handyfoto quer, weil
            # beim Neuschreiben auch die Drehung wegfiel.
            gedreht = ImageOps.exif_transpose(bild) or bild
            modus = "RGBA" if gedreht.mode in ("RGBA", "LA", "P", "PA") else "RGB"
            sauber = gedreht.convert(modus)
            breite, hoehe = sauber.size
            # Riesige Bilder fuer den Chat verkleinern: ein 40-MPx-PNG waere sonst 100 MB.
            sauber.thumbnail((seite, seite))
    except BildFehler:
        raise
    except Exception as exc:
        # 19.0.1: Pillow wirft bei kaputten Dateien auch struct.error, IndexError, KeyError ...
        raise ValueError("Das ist kein lesbares Bild.") from exc
    puffer = io.BytesIO()
    sauber.save(puffer, format="PNG", optimize=True)
    if puffer.tell() > 6_000_000 and modus == "RGB":
        puffer = io.BytesIO()
        sauber.save(puffer, format="JPEG", quality=85)
        return puffer.getvalue(), "image/jpeg", breite, hoehe
    return puffer.getvalue(), "image/png", breite, hoehe


def _directory(data_dir: Path | str) -> Path:
    path = Path(data_dir) / "media"
    if path.is_symlink() or path.resolve().parent != Path(data_dir).resolve():
        raise ValueError("Der Bilderordner liegt außerhalb deines Profils.")
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_snapshot(
    data_dir: Path | str, content: bytes, content_type: str, *, keep: bool = False,
    ai: bool = False,
) -> str:
    """Store the exact inspected frame and return an opaque media id.

    Mit *keep* bleibt das Bild vom Aufraeumen verschont -- fuer alles, worauf
    sich spaeter noch etwas beruft (Auftraege; hoechstens ``MAX_KEPT``).
    Mit *ai* ist es ein KI-Bild: es gehoert zu seinem Chat, geht mit ihm und
    zaehlt zu hoechstens ``MAX_AI_IMAGES``.

    Raises:
        ValueError: kein unterstuetztes Bild, oder zu viele festgehaltene.
        StorageFull: der gemeinsame 400-MB-Deckel ist erreicht (aquaticy/budget.py).
    """
    from aquaticy.budget import forget

    mime = str(content_type or "").split(";", 1)[0].lower()
    extension = MIME_EXTENSIONS.get(mime)
    if not extension or not content or (mime in ZUM_ABSPIELEN and not ai):
        raise ValueError("Nicht unterstütztes oder leeres Bild.")
    directory = _directory(data_dir)
    if keep and sum(1 for n in _names(directory) if KEEP_MARK in n) >= MAX_KEPT:
        raise ValueError(
            f"Es sind schon {MAX_KEPT} Bilder für Aufträge abgelegt -- lösche erst alte Aufträge."
        )
    digest = hashlib.sha256(content).hexdigest()[:16]
    marke = KEEP_MARK if keep else AI_MARK if ai else ""
    media_id = f"{int(time.time() * 1000):013d}-{digest}{marke}{extension}"
    target = directory / media_id
    if not target.exists():
        from aquaticy.privacy import write_private

        write_private(target, content, data_dir)
    forget(data_dir)
    _rotate(directory, lambda n: KEEP_MARK not in n and AI_MARK not in n, MAX_SNAPSHOTS)
    _rotate(directory, lambda n: AI_MARK in n, MAX_AI_IMAGES)
    return media_id


def save_ai_media(data_dir: Path | str, content: bytes, content_type: str, *,
                  bearbeitet: bool = False) -> tuple[str, str]:
    """Legt ein Bild, Video oder Audio ab, das Aquaticy erstellt hat (21.0.0). Returns: Kennung,
    Typ.

    Unsloth Studio steckt die ganze Beschreibung, das Modell und alle Einstellungen in die Datei.
    Wer das Bild weitergibt, soll das nicht mitgeben: Es kommt heraus. Dafuer steht darin, dass
    eine KI es erstellt hat -- fuer Menschen und fuer Programme (:data:`_KI_XMP`). *bearbeitet*
    (21.1.4): Es war vorher schon ein Bild, vielleicht ein echtes Foto. Auch das steht dann darin.

    Raises:
        ValueError: Die Datei ist nicht lesbar. StorageFull: Der Speicher ist voll.
    """
    if content_type.startswith("audio/"):
        sauber = _ton_markieren(content, content_type)
        return save_snapshot(data_dir, sauber, content_type, ai=True), content_type
    if content_type == "video/mp4":
        sauber = _video_saeubern(content)
        return save_snapshot(data_dir, sauber, content_type, ai=True), content_type
    sauber, mime, _, _ = reencode_image(content)
    if mime == "image/png":
        sauber = _als_ki_markieren(sauber, bearbeitet)
    return save_snapshot(data_dir, sauber, mime, ai=True), mime


KI_VERMERK = "Aquaticy (KI-erstellt / AI-generated)"
BEARBEITET_VERMERK = "Aquaticy (mit KI bearbeitet / edited with AI)"
#: "Von einer KI erstellt", wie es der Presseverband IPTC fuer alle Programme festgelegt hat.
_KI_XMP = (
    '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description '
    'rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
    'xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/" '
    f'xmp:CreatorTool="{KI_VERMERK}"><Iptc4xmpExt:DigitalSourceType>'
    "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
    "</Iptc4xmpExt:DigitalSourceType></rdf:Description></rdf:RDF></x:xmpmeta>"
    '<?xpacket end="r"?>').encode()
#: Unter dieser Nummer steht XMP in einer MP4-Datei.
_XMP_NUMMER = bytes.fromhex("be7acfcb97a942e89c71999491e3afac")


def _als_ki_markieren(png: bytes, bearbeitet: bool = False) -> bytes:
    """Schreibt "KI-erstellt" in die PNG-Datei selbst -- so bleibt es beim Weitergeben dabei."""
    import zlib

    vermerk, xmp = KI_VERMERK, _KI_XMP
    if bearbeitet:  # "Ein Bild, in das eine KI etwas eingefuegt hat" -- so nennt es der IPTC.
        vermerk = BEARBEITET_VERMERK
        xmp = xmp.replace(KI_VERMERK.encode(), vermerk.encode()).replace(
            b"/trainedAlgorithmicMedia", b"/compositeWithTrainedAlgorithmicMedia")
    stuecke = b""
    for art, inhalt in ((b"tEXt", b"Software\0" + vermerk.encode()),
                        (b"iTXt", b"XML:com.adobe.xmp" + bytes(5) + xmp)):
        stuecke += len(inhalt).to_bytes(4, "big") + art + inhalt
        stuecke += zlib.crc32(art + inhalt).to_bytes(4, "big")
    return png[:33] + stuecke + png[33:]  # gleich nach dem Kopf (Signatur 8 + IHDR 25)


def _ton_markieren(daten: bytes, typ: str) -> bytes:
    """Schreibt "KI-erstellt" in eine Audiodatei (21.1.4). Raises: ValueError: Sie ist keine."""
    if typ == "audio/wav":
        if daten[:4] != b"RIFF" or daten[8:12] != b"WAVE":
            raise ValueError("Das ist keine lesbare Audiodatei.")
        vermerk = KI_VERMERK.encode()
        vermerk += bytes(1 + (len(vermerk) + 1) % 2)
        info = b"INFOICMT" + len(vermerk).to_bytes(4, "little") + vermerk
        ganz = daten + bytes(len(daten) % 2) + b"LIST" + len(info).to_bytes(4, "little") + info
        return ganz[:4] + (len(ganz) - 8).to_bytes(4, "little") + ganz[8:]
    # Der Kodierer schreibt vorn eine eigene Marke (ID3) dazu. An ihre Stelle kommt diese.
    if daten[:3] == b"ID3" and len(daten) > 10:
        laenge = 0
        for byte in daten[6:10]:
            laenge = laenge << 7 | byte & 0x7F
        daten = daten[10 + laenge:]
    if len(daten) < 4 or daten[0] != 0xFF or daten[1] & 0xE0 != 0xE0:
        raise ValueError("Das ist keine lesbare Audiodatei.")
    inhalt = b"\x03AI\0" + KI_VERMERK.encode()
    feld = b"TXXX" + _siebener(len(inhalt)) + bytes(2) + inhalt
    return b"ID3\x04\0\0" + _siebener(len(feld)) + feld + daten


def _siebener(zahl: int) -> bytes:
    """So schreibt ID3 Laengen: sieben Bit je Byte."""
    return bytes(zahl >> stelle & 0x7F for stelle in (21, 14, 7, 0))


def _kaesten(daten: bytearray, anfang: int, ende: int) -> Iterator[tuple[bytes, int, int, int]]:
    """Die Kaesten, aus denen ein MP4-Video besteht: Art, Beginn, Beginn des Inhalts, Ende.

    Raises: ValueError, wenn die Laengen nicht aufgehen (etwa bei einer halben Datei).
    """
    while anfang < ende:
        laenge, inhalt = int.from_bytes(daten[anfang:anfang + 4], "big"), anfang + 8
        if laenge == 1:  # Die lange Fassung steht dahinter.
            laenge, inhalt = int.from_bytes(daten[inhalt:inhalt + 8], "big"), anfang + 16
        elif laenge == 0:  # Der Kasten reicht bis zum Ende.
            laenge = ende - anfang
        if inhalt > anfang + laenge or anfang + laenge > ende:
            raise ValueError("Das ist kein lesbares Video.")
        yield bytes(daten[anfang + 4:anfang + 8]), anfang, inhalt, anfang + laenge
        anfang += laenge


def _video_saeubern(mp4: bytes) -> bytes:
    """Nimmt alle Angaben aus einem Video und schreibt "KI-erstellt" ans Ende.

    Die Angaben werden mit Nullen ueberschrieben, nicht herausgeschnitten: So liegt alles andere
    noch genau da, wo das Video es erwartet.
    """
    daten = bytearray(mp4)
    oben = list(_kaesten(daten, 0, len(daten)))
    if not oben or oben[0][0] != b"ftyp" or b"moov" not in [art for art, *_ in oben]:
        raise ValueError("Das ist kein lesbares Video.")
    offen = list(oben)
    while offen:
        art, anfang, inhalt, ende = offen.pop()
        if art in (b"udta", b"meta", b"uuid"):
            daten[anfang + 4:anfang + 8] = b"free"
            daten[inhalt:ende] = bytes(ende - inhalt)
        elif art in (b"moov", b"trak"):
            offen.extend(_kaesten(daten, inhalt, ende))
    _, anfang, _, ende = oben[-1]
    if not any(daten[anfang:anfang + 4]):  # "bis zum Ende" gilt nicht mehr: Es kommt etwas dazu.
        daten[anfang:anfang + 4] = (ende - anfang).to_bytes(4, "big")
    vermerk = _XMP_NUMMER + _KI_XMP
    return bytes(daten) + (len(vermerk) + 8).to_bytes(4, "big") + b"uuid" + vermerk


def _names(directory: Path) -> list[str]:
    return [item.name for item in directory.iterdir()
            if not item.is_symlink() and item.is_file()
            and MEDIA_ID.fullmatch(item.name)]


def _rotate(directory: Path, passt: Callable[[str], bool], behalten: int) -> None:
    """Loescht die aeltesten Bilder einer Art ueber *behalten* hinaus."""
    def alter(item: Path) -> float:
        try:
            return item.stat().st_mtime
        except OSError:
            return 0.0

    bilder = sorted((directory / n for n in _names(directory) if passt(n)),
                    key=alter, reverse=True)
    for old in bilder[behalten:]:
        with suppress(OSError):
            old.unlink()


def media_ids_in(value: object) -> set[str]:
    """Alle Bildkennungen in einem Verlaufseintrag (meta) -- fuer das Loeschen mit dem Chat."""
    gefunden: set[str] = set()
    if isinstance(value, dict):
        for inhalt in value.values():
            gefunden |= media_ids_in(inhalt)
    elif isinstance(value, list):
        for inhalt in value:
            gefunden |= media_ids_in(inhalt)
    elif isinstance(value, str) and MEDIA_ID.fullmatch(value.strip()):
        gefunden.add(value.strip())
    return gefunden


def snapshot_path(data_dir: Path | str, media_id: str) -> Path | None:
    """Der Dateipfad eines Schnappschusses -- oder `None`.

    Gebraucht dort, wo nicht die Bytes, sondern eine Datei erwartet wird:
    ein Bildauftrag reicht sein Vergleichsbild an das Vision-Modell weiter.
    Dieselbe strenge Pruefung wie beim Lesen -- ein Name mit Schraegstrichen
    oder Punkten kommt hier gar nicht erst durch.
    """
    wanted = str(media_id or "").strip()
    if not MEDIA_ID.fullmatch(wanted):
        return None
    directory = Path(data_dir) / "media"
    path = directory / wanted
    if directory.is_symlink() or directory.resolve().parent != Path(data_dir).resolve():
        return None
    return path if not path.is_symlink() and path.is_file() else None


def delete_snapshot(data_dir: Path | str, media_id: str) -> bool:
    """Loescht einen Schnappschuss. `False`, wenn es ihn nicht gab.

    Gedacht fuer den Fall, dass das, was sich darauf berief, verschwindet --
    ein geloeschter Auftrag zum Beispiel. Ein festgehaltenes Bild wird sonst
    nie wieder aufgeraeumt.
    """
    path = snapshot_path(data_dir, media_id)
    if path is None:
        return False
    with suppress(OSError):
        path.unlink()
        return True
    return False


def load_snapshot(data_dir: Path | str, media_id: str) -> tuple[bytes, str] | None:
    """Read one snapshot without accepting paths or cross-user locations."""
    wanted = str(media_id or "").strip()
    if not MEDIA_ID.fullmatch(wanted):
        return None
    path = snapshot_path(data_dir, wanted)
    if path is None:
        return None
    from aquaticy.memory import CipherError
    from aquaticy.privacy import read_private

    try:
        data = read_private(path, data_dir)
    except (OSError, CipherError):
        return None
    extension = path.suffix.lower()
    mime = next((kind for kind, ext in MIME_EXTENSIONS.items() if ext == extension), "")
    return (data, mime) if data and mime else None

"""Private, user-scoped snapshots used by visual research and monitoring."""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

MIME_EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
MEDIA_ID = re.compile(r"^[0-9]{13}-[0-9a-f]{16}(?:-fest|-ki)?\.(?:jpg|png|webp|gif)$")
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


def reencode_image(data: bytes, max_pixels: int = MAX_PIXELS) -> tuple[bytes, str, int, int]:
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
            sauber.thumbnail((MAX_SEITE, MAX_SEITE))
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
    if not extension or not content:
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

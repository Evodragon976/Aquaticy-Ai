"""Setzt die Teile eines langen Videos zusammen (21.1.4). Laeuft mit dem Python von Unsloth Studio.

Ein Videomodell schafft am Stueck nur einige Sekunden. Ein laengeres Video entsteht deshalb in
Teilen, und jeder Teil beginnt mit dem letzten Bild des vorigen. Dieses Programm macht daraus eines:
Das doppelte Bild faellt weg, und der Ton blendet an der Naht kurz aus und wieder ein. Aus einer
Aufnahme (WAV) macht es ausserdem eine MP3-Datei.

Aquaticy startet es als eigenes Programm (:func:`ausfuehren`), denn die Bibliothek dafuer (PyAV)
liegt nur bei Studio. Aus Studio selbst wird hier nichts benutzt. Alles laeuft durch die Leitung:
zuerst eine Zeile JSON, dann die Dateien. Auf der Platte landet nichts.

Auftrag: ``{"was": "bild" | "film" | "mp3", "teile": [Laenge, ...], "weiter": [bool, ...]}``
* ``bild``: das letzte Bild eines Videos als PNG. * ``film``: alle Teile als ein MP4.
"""

import io
import json
import subprocess  # nosec B404 -- startet nur dieses Programm, ohne Shell
import sys

#: So viele Werte je Sekunde hat der Ton im fertigen Video, und so lange blendet er an der Naht.
RATE, BLENDE = 48_000, 0.04
MAX_AUSGABE = 200 * 1024 * 1024


class SchnittFehler(RuntimeError):
    """Es ging nicht. Der Text ist nur fuers Protokoll."""


def ausfuehren(python: str, was: str, teile: list[bytes], weiter: list[bool] | None = None,
               frist: float = 900.0) -> bytes:
    """Startet dieses Programm mit *python* und gibt zurueck, was es liefert. Raises:
    SchnittFehler.
    """
    kopf = json.dumps({"was": was, "teile": [len(t) for t in teile],
                       "weiter": weiter or [False] * len(teile)}).encode() + b"\n"
    try:
        lauf = subprocess.run(  # nosec B603
            [python, "-I", "-X", "utf8", __file__], input=kopf + b"".join(teile),
            capture_output=True, timeout=frist, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # Windows: kein Fenster
    except (OSError, subprocess.SubprocessError) as exc:
        raise SchnittFehler(str(exc)) from exc
    if lauf.returncode or not lauf.stdout:
        zeilen = lauf.stderr.decode("utf-8", "replace").strip().splitlines()
        raise SchnittFehler(zeilen[-1] if zeilen else f"Ende mit {lauf.returncode}")
    return lauf.stdout


# -- Ab hier laeuft es mit Studios Python ----------------------------------------------------------

def _letztes_bild(daten):
    import av

    bild = None
    with av.open(io.BytesIO(daten)) as quelle:
        for rahmen in quelle.decode(video=0):
            bild = rahmen
    if bild is None:
        raise SchnittFehler("Das Video hat kein Bild.")
    ziel = io.BytesIO()
    bild.to_image().save(ziel, format="PNG")
    return ziel.getvalue()


def _ton(quelle):
    """Der Ton eines Teils: zwei Kanaele mit je RATE Werten in der Sekunde. None: Es gibt keinen."""
    import av
    import numpy as np

    if not quelle.streams.audio:
        return None
    wandler = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
    stuecke = [r.to_ndarray() for rahmen in (*quelle.decode(audio=0), None)
               for r in wandler.resample(rahmen)]
    return np.concatenate(stuecke, axis=1) if stuecke else None


def _passend(ton, werte, vorn, hinten):
    """Genau *werte* lang, damit Ton und Bild zusammenbleiben. An einer Naht mit Blende."""
    import numpy as np

    fertig = np.zeros((2, werte), dtype=np.float32)
    if ton is None:
        return fertig
    lang = min(werte, ton.shape[1])
    fertig[:, :lang] = ton[:, :lang]
    kurz = min(int(RATE * BLENDE), lang // 2)
    if kurz and vorn:
        fertig[:, :kurz] *= np.linspace(0, 1, kurz, dtype=np.float32)
    if kurz and hinten:
        fertig[:, lang - kurz:lang] *= np.linspace(1, 0, kurz, dtype=np.float32)
    return fertig


def _film(teile, weiter):
    from fractions import Fraction

    import av
    import numpy as np

    takt, masse, farben, bilder, toene = None, (0, 0), {}, [], []
    for nr, daten in enumerate(teile):  # Erst zaehlen: Danach steht fest, wie lang der Ton ist.
        with av.open(io.BytesIO(daten)) as quelle:
            spur = quelle.streams.video[0]
            if takt is None:
                takt = Fraction(spur.average_rate or 24).limit_denominator(1001)
                masse = spur.width, spur.height
                farben = {f: getattr(spur.codec_context, f) for f in (
                    "color_range", "color_primaries", "color_trc", "colorspace")}
            zahl = sum(1 for paket in quelle.demux(spur) if paket.size)
            bilder.append(zahl - (1 if weiter[nr] else 0))
        with av.open(io.BytesIO(daten)) as quelle:
            ton = _ton(quelle)
            toene.append(ton[:, round(RATE / takt):] if ton is not None and weiter[nr] else ton)
    if takt is None or min(bilder) < 1:
        raise SchnittFehler("Es gibt nichts zusammenzusetzen.")
    grenzen = [round(sum(bilder[:n]) / takt * RATE) for n in range(len(bilder) + 1)]
    mit_ton = any(ton is not None for ton in toene)
    alles = np.concatenate([
        _passend(ton, bis - von, nr > 0, nr + 1 < len(teile))
        for nr, (ton, von, bis) in enumerate(zip(toene, grenzen, grenzen[1:], strict=False))
    ], axis=1) if mit_ton else np.zeros((2, 0), dtype=np.float32)

    ziel, nummer = io.BytesIO(), 0
    with av.open(ziel, "w", format="mp4") as aus:
        film = aus.add_stream("libx264", rate=takt)
        film.width, film.height = masse
        film.pix_fmt = "yuv420p"
        film.options = {"crf": "18", "preset": "medium"}
        film.codec_context.time_base = 1 / takt
        for name, wert in farben.items():
            setattr(film.codec_context, name, wert)
        tonspur = _tonspur(aus, "aac", RATE, 2) if mit_ton else None
        rest = _rahmen(alles, RATE, 1024)
        for nr, daten in enumerate(teile):
            with av.open(io.BytesIO(daten)) as quelle:
                for stelle, rahmen in enumerate(quelle.decode(video=0)):
                    if stelle == 0 and weiter[nr]:
                        continue  # dasselbe Bild wie das letzte davor
                    if (rahmen.width, rahmen.height) != masse or rahmen.format.name != "yuv420p":
                        rahmen = rahmen.reformat(*masse, "yuv420p")
                    rahmen.pts, rahmen.time_base = nummer, 1 / takt
                    rahmen.pict_type = 0  # der Kodierer entscheidet neu
                    aus.mux(film.encode(rahmen))
                    nummer += 1
                    while tonspur is not None and (stueck := next(rest, None)) is not None:
                        aus.mux(tonspur.encode(stueck))
                        if stueck.pts >= nummer / takt * RATE:
                            break
        for stueck in rest if tonspur is not None else ():
            aus.mux(tonspur.encode(stueck))
        aus.mux(film.encode(None))
        if tonspur is not None:
            aus.mux(tonspur.encode(None))
    return ziel.getvalue()


def _tonspur(aus, name, rate, kanaele):
    spur = aus.add_stream(name, rate=rate)
    spur.layout = "stereo" if kanaele == 2 else "mono"
    spur.bit_rate = 160_000 if kanaele == 2 else 96_000
    return spur


def _rahmen(werte, rate, schritt):
    """Der Ton in den Stuecken, die der Kodierer haben will."""
    from fractions import Fraction

    import av
    import numpy as np

    for stelle in range(0, werte.shape[1], schritt):
        stueck = np.ascontiguousarray(werte[:, stelle:stelle + schritt], dtype=np.float32)
        rahmen = av.AudioFrame.from_ndarray(
            stueck, format="fltp", layout="stereo" if werte.shape[0] == 2 else "mono")
        rahmen.sample_rate, rahmen.pts, rahmen.time_base = rate, stelle, Fraction(1, rate)
        yield rahmen


def _mp3(daten):
    import wave

    import av
    import numpy as np

    with wave.open(io.BytesIO(daten)) as ton:
        rate, kanaele, breite = ton.getframerate(), ton.getnchannels(), ton.getsampwidth()
        roh = ton.readframes(ton.getnframes())
    if breite != 2 or kanaele not in (1, 2):
        raise SchnittFehler("Diese Aufnahme geht nicht.")
    werte = np.frombuffer(roh, dtype="<i2").reshape(-1, kanaele).T.astype(np.float32) / 32768
    ziel = io.BytesIO()
    with av.open(ziel, "w", format="mp3") as aus:
        neu = next((r for r in (16_000, 22_050, 24_000, 32_000, 44_100, 48_000) if r >= rate),
                   48_000)
        spur = _tonspur(aus, "libmp3lame", neu, kanaele)
        if neu != rate:
            wandler = av.AudioResampler(format="fltp", layout=spur.layout.name, rate=neu)
            rahmen = av.AudioFrame.from_ndarray(np.ascontiguousarray(werte), format="fltp",
                                                layout=spur.layout.name)
            rahmen.sample_rate = rate
            werte = np.concatenate([r.to_ndarray() for teil in (rahmen, None)
                                    for r in wandler.resample(teil)], axis=1)
        for stueck in _rahmen(werte, neu, 1152):
            aus.mux(spur.encode(stueck))
        aus.mux(spur.encode(None))
    return ziel.getvalue()


def _haupt():
    ein = sys.stdin.buffer
    auftrag = json.loads(ein.readline())
    teile = [ein.read(int(laenge)) for laenge in auftrag["teile"]]
    fertig = {"bild": lambda: _letztes_bild(teile[0]), "mp3": lambda: _mp3(teile[0]),
              "film": lambda: _film(teile, auftrag["weiter"])}[auftrag["was"]]()
    if len(fertig) > MAX_AUSGABE:
        raise SchnittFehler("Das Ergebnis ist zu gross.")
    sys.stdout.buffer.write(fertig)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    _haupt()

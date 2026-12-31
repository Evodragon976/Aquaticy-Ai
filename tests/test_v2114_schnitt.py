"""21.1.4: Der Schnitt mit echten Videos -- ``unsloth_schnitt.py`` als eigenes Programm.

Aquaticy startet es mit dem Python von Unsloth Studio, denn dort liegt PyAV. Hier uebernimmt das
eigene Python. Am echten Studio (PyAV 15.1) lief dasselbe einmal von Hand.
"""

from __future__ import annotations

import io
import math
import struct
import sys
import wave
from fractions import Fraction
from typing import Any

import av
import numpy as np
import pytest
from PIL import Image

from aquaticy import unsloth_schnitt
from aquaticy.media import KI_VERMERK, _ton_markieren
from aquaticy.unsloth_schnitt import SchnittFehler, ausfuehren

BREITE, HOEHE, TAKT = 64, 48, 24


def film(farben: list[tuple[int, int, int]], ton: int = 0, rate: int = 44_100) -> bytes:
    """Ein Video mit einem Bild je Farbe -- und einem Ton in dieser Hoehe, wenn einer da ist."""
    puffer = io.BytesIO()
    with av.open(puffer, "w", format="mp4") as aus:
        bild = aus.add_stream("libx264", rate=TAKT)
        bild.width, bild.height, bild.pix_fmt = BREITE, HOEHE, "yuv420p"
        spur = aus.add_stream("aac", rate=rate) if ton else None
        if spur is not None:
            spur.layout = "mono"
        for nummer, farbe in enumerate(farben):
            rahmen = av.VideoFrame.from_ndarray(
                np.full((HOEHE, BREITE, 3), farbe, dtype=np.uint8), format="rgb24")
            rahmen.pts, rahmen.time_base = nummer, Fraction(1, TAKT)
            aus.mux(bild.encode(rahmen))
        aus.mux(bild.encode(None))
        if spur is not None:
            zahl = len(farben) * rate // TAKT
            werte = (0.5 * np.sin(2 * math.pi * ton * np.arange(zahl) / rate)).astype(np.float32)
            for stelle in range(0, zahl, 1024):
                stueck = av.AudioFrame.from_ndarray(
                    np.ascontiguousarray(werte[None, stelle:stelle + 1024]), format="fltp",
                    layout="mono")
                stueck.sample_rate, stueck.pts, stueck.time_base = rate, stelle, Fraction(1, rate)
                aus.mux(spur.encode(stueck))
            aus.mux(spur.encode(None))
    return puffer.getvalue()


def lesen(daten: bytes) -> tuple[list[tuple[int, ...]], Any]:
    """Die Farbe jedes Bildes und der Ton (oder None)."""
    with av.open(io.BytesIO(daten)) as quelle:
        farben = [tuple(int(w) for w in b.to_ndarray(format="rgb24").mean(axis=(0, 1)))
                  for b in quelle.decode(video=0)]
    with av.open(io.BytesIO(daten)) as quelle:
        if not quelle.streams.audio:
            return farben, None
        return farben, np.concatenate([r.to_ndarray() for r in quelle.decode(audio=0)], axis=1)


def _nahe(farbe: tuple[int, ...], soll: tuple[int, int, int]) -> bool:
    return all(abs(a - b) < 14 for a, b in zip(farbe, soll, strict=True))


ROT, GRUEN, BLAU = (200, 40, 40), (40, 160, 40), (40, 40, 200)


def test_the_last_picture() -> None:
    daten = ausfuehren(sys.executable, "bild", [film([ROT] * 20 + [BLAU])])
    with Image.open(io.BytesIO(daten)) as bild:
        assert bild.format == "PNG" and bild.size == (BREITE, HOEHE)
        assert _nahe(bild.convert("RGB").getpixel((30, 20)), BLAU)


def test_the_parts_become_one_video() -> None:
    """Jeder Teil beginnt mit dem letzten Bild des vorigen. Das doppelte faellt weg."""
    teile = [film([ROT] * 24, 440), film([ROT] + [GRUEN] * 24, 880), film([GRUEN] + [BLAU] * 24)]
    fertig = ausfuehren(sys.executable, "film", teile, [False, True, True])
    assert fertig[4:8] == b"ftyp"
    farben, ton = lesen(fertig)
    assert len(farben) == 72, "24 + 24 + 24 Bilder, keines doppelt"
    for nummer, soll in ((5, ROT), (23, ROT), (30, GRUEN), (47, GRUEN), (50, BLAU), (71, BLAU)):
        assert _nahe(farben[nummer], soll), nummer
    # Der Ton ist so lang wie das Bild, und jede Sekunde klingt wie ihr Teil.
    assert ton.shape[0] == 2 and abs(ton.shape[1] / unsloth_schnitt.RATE - 3) < 0.1
    for sekunde, hoehe in ((0, 440), (1, 880)):
        mitte = ton[0, int((sekunde + 0.3) * 48_000):int((sekunde + 0.8) * 48_000)]
        spektrum = np.abs(np.fft.rfft(mitte))
        assert abs(np.fft.rfftfreq(len(mitte), 1 / 48_000)[spektrum.argmax()] - hoehe) < 5
    assert np.abs(ton[:, int(2.3 * 48_000):]).max() < 0.01, "der dritte Teil war stumm"
    # An der Naht blendet der Ton aus und wieder ein: kein Knacken.
    naht = ton[0, 48_000 - 60:48_000 + 60]
    assert np.abs(naht).max() < 0.12


def test_cuts_keep_every_picture_and_silence_stays_silent() -> None:
    fertig = ausfuehren(sys.executable, "film", [film([ROT] * 12), film([BLAU] * 12)])
    farben, ton = lesen(fertig)
    assert len(farben) == 24 and ton is None
    assert _nahe(farben[11], ROT) and _nahe(farben[13], BLAU)


@pytest.mark.parametrize(("was", "daten"), [
    ("bild", b""), ("film", b"kein Video"), ("mp3", b"RIFF"), ("anders", b"x")])
def test_broken_input_is_an_error(was, daten) -> None:
    with pytest.raises(SchnittFehler):
        ausfuehren(sys.executable, was, [daten])


def test_a_missing_program_is_an_error(tmp_path) -> None:
    with pytest.raises(SchnittFehler):
        ausfuehren(str(tmp_path / "python"), "bild", [b"x"])


def _wav(rate: int, kanaele: int = 1, sekunden: float = 1.0) -> bytes:
    puffer = io.BytesIO()
    with wave.open(puffer, "wb") as aus:
        aus.setnchannels(kanaele)
        aus.setsampwidth(2)
        aus.setframerate(rate)
        for n in range(int(rate * sekunden)):
            aus.writeframesraw(struct.pack(
                "<h", int(12_000 * math.sin(2 * math.pi * 440 * n / rate))) * kanaele)
    return puffer.getvalue()


@pytest.mark.parametrize(("rate", "kanaele"), [(44_100, 1), (24_000, 1), (12_000, 1), (48_000, 2)])
def test_a_recording_becomes_mp3(rate, kanaele) -> None:
    fertig = _ton_markieren(ausfuehren(sys.executable, "mp3", [_wav(rate, kanaele)]), "audio/mpeg")
    with av.open(io.BytesIO(fertig)) as quelle:
        spur = quelle.streams.audio[0]
        assert spur.codec_context.name.startswith("mp3") and spur.codec_context.channels == kanaele
        assert quelle.metadata.get("AI") == KI_VERMERK, "unsichtbar, wie bei Bildern und Videos"
        ton = np.concatenate([r.to_ndarray() for r in quelle.decode(audio=0)], axis=1)
    assert abs(ton.shape[1] / spur.rate - 1) < 0.15
    mitte = ton[0, spur.rate // 4:spur.rate * 3 // 4]
    hoehe = np.fft.rfftfreq(len(mitte), 1 / spur.rate)[np.abs(np.fft.rfft(mitte)).argmax()]
    assert abs(hoehe - 440) < 5, "gleich hoch, also gleich schnell"

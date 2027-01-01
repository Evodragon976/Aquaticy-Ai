"""Die eigentliche Pruefung: nimmt eine Datei auseinander und fragt alle Pruefer.

Reihenfolge fuer jedes Stueck: bekannte Pruefsummen, Name, Aufbau und Regeln, gelerntes Modell,
Muster aus dem Signatur-Paket -- und dann dasselbe fuer alles, was darin steckt. Nichts davon wird
ausgefuehrt.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from . import android, betrug, dokumente, merkmale, modell, programme, programmregeln, skripte, typen
from .adressen import Adressen
from .auspacken import KAPUTT, Entpacker, Grenzen, Inhalt
from .befund import GEFAHR, VORSICHT, Ergebnis, Fund, Hinweis, bewerten
from .muster import Sicht
from .signaturen import Paket, PaketFehler, Sammlung, Suche, durchsuchen
from .typen import Typ, endung

#: Groessere Dateien liest Ai-guard nur am Anfang und am Ende.
MAX_ANFANG = 100 * 1024 * 1024
MAX_ENDE = 20 * 1024 * 1024
MAX_TIEFE = 8
#: Von Bildern, Ton und Video zaehlt nur der Anfang: Dort stehen Angriffe auf Anzeigeprogramme.
MEDIEN_BIS = 256 * 1024

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$" + b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"

_HARMLOS = frozenset("jpg jpeg png gif webp bmp pdf doc docx xls xlsx ppt pptx txt mp3 mp4 mov rtf odt "
                     "zip heic avi wav csv epub".split())
_STARTBAR = frozenset(
    "exe scr com pif msi msp cpl dll apk jar app dmg pkg deb rpm appimage msix appx js jse vbs vbe wsf wsh "
    "hta ps1 bat cmd sh command lnk url reg inf sct iso img vhd vhdx".split())
#: Davon stecken Tausende in jeder App. Ausfuehren kann sie niemand.
_UNWICHTIG = frozenset("png webp jpg jpeg gif 9 ttf otf mp3 ogg wav mp4 arsc json properties kotlin_builtins "
                       "kotlin_module version txt proto mf sf rsa ec".split())
_RICHTUNG = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069]")

_LINK = re.compile(rb"https?://(?:[^\s/@\"'<>()\\]{1,64}@)?([a-z0-9][a-z0-9.-]{2,250}[a-z0-9])", re.IGNORECASE)

#: Ab diesen Werten meldet sich das gelernte Modell. Gemessen an Dateien aus spaeteren Wochen als
#: denen, mit denen es gelernt hat: rund ein Fehlalarm auf 2000 harmlose Dateien.
SCHWELLEN = {"windows": 0.985, "linux": 0.99995, "android": 0.984, "pdf": 0.9875}

_ARTEN = (
    ("ransom", "Erpresser-Software", "ransomware"), ("worm", "ein Wurm", "a worm"),
    ("downloader", "ein Nachlader für Schadsoftware", "a malware downloader"),
    ("dropper", "ein Nachlader für Schadsoftware", "a malware dropper"),
    ("backdoor", "eine Hintertür", "a back door"), ("rootkit", "ein Rootkit", "a rootkit"),
    ("infostealer", "ein Datendieb", "a data thief"), ("spyware", "Spionage-Software", "spyware"),
    ("keylogger", "ein Tasten-Mitleser", "a keylogger"), ("coinminer", "ein Krypto-Schürfer",
                                                         "a crypto miner"),
    ("exploit", "ein Angriff auf eine Sicherheitslücke", "an exploit"),
    ("phishing", "ein Phishing-Versuch", "a phishing attempt"), ("trojan", "ein Trojaner", "a trojan"),
    ("virus", "ein Virus", "a virus"), ("adware", "aufdringliche Werbung", "adware"),
    ("tool", "ein Angriffswerkzeug", "a hacking tool"),
)


class Abbruch(Exception):
    """Die Zeit ist um."""


@dataclass
class _Lauf:
    """Was fuer eine Datei mit allem darin gilt."""

    ergebnis: Ergebnis
    ende: float
    grenzen: Grenzen
    #: Schon gepruefte Stuecke: Viele Archive enthalten dieselbe Datei mehrmals.
    gesehen: set[bytes] = field(default_factory=set)
    #: Regeln und gelernte Modelle weglassen: Es zaehlt nur, was als Schadsoftware bekannt ist.
    nur_bekannt: bool = False

    def zeit(self) -> None:
        if time.monotonic() > self.ende:
            raise Abbruch

    def knapp(self) -> bool:
        return time.monotonic() > self.ende


class Pruefer:
    """Ein Virenscanner. Einmal anlegen, dann beliebig viele Dateien pruefen."""

    def __init__(self, pakete: Sequence[Paket] = (), *, modelle: bool = True, geduld: float = 60.0,
                 gesamt: int = 400 * 1024 * 1024, erlaubt: Callable[[str], bool] | None = None,
                 suche: Suche = durchsuchen, knapp: bool = False, adressen: Adressen | None = None) -> None:
        """``knapp``: laesst in Apps Bilder, Schriften und Aehnliches aus. Fuer Handys.
        ``adressen``: bekannte Betrugsseiten. Dann fallen auch Dokumente mit Links dorthin auf."""
        self.sammlung = Sammlung(pakete, suche)
        self.modelle, self.geduld, self.gesamt = modelle, geduld, gesamt
        self._erlaubt = erlaubt
        self._knapp = knapp
        self._adressen = adressen

    @classmethod
    def aus_ordner(cls, ordner: Path, **mehr: object) -> Pruefer:
        """Nimmt alle Signatur-Pakete (``*.agp``) und die Liste der Betrugsseiten aus einem Ordner."""
        pakete = []
        for pfad in sorted(ordner.glob("*.agp")) if ordner.is_dir() else []:
            try:
                pakete.append(Paket(pfad))
            except PaketFehler:
                continue
        mehr.setdefault("adressen", Adressen.aus_ordner(ordner))
        return cls(pakete, **mehr)  # type: ignore[arg-type]

    @property
    def stand(self) -> str:
        return self.sammlung.stand

    @property
    def signaturen(self) -> int:
        return self.sammlung.zahl

    # --- Einstieg ---------------------------------------------------------------

    def pruefe_datei(self, pfad: Path, *, nur_bekannt: bool = False) -> Ergebnis:
        """Prueft eine Datei auf der Festplatte."""
        groesse = pfad.stat().st_size
        summen = [hashlib.md5(usedforsecurity=False), hashlib.sha1(usedforsecurity=False),
                  hashlib.sha256()]
        with pfad.open("rb") as datei:
            daten = datei.read(MAX_ANFANG)
            for summe in summen:
                summe.update(daten)
            if groesse > len(daten):
                rest = b""
                while stueck := datei.read(1 << 22):
                    for summe in summen:
                        summe.update(stueck)
                    rest = (rest + stueck)[-MAX_ENDE:]
                daten += rest
        md5, sha1, sha256 = (s.digest() for s in summen)
        return self.pruefe(daten, pfad.name, summen=(md5, sha1, sha256), groesse=groesse,
                           nur_bekannt=nur_bekannt)

    def pruefe(self, daten: bytes, name: str = "", *, summen: tuple[bytes, bytes, bytes] | None = None,
               groesse: int | None = None, nur_bekannt: bool = False) -> Ergebnis:
        """Prueft Bytes. ``summen``: Pruefsummen der ganzen Datei, wenn ``daten`` nur ein Teil ist.
        ``nur_bekannt``: nur Signaturen, keine Regeln und keine Modelle. Fuer Teile des Systems."""
        beginn = time.monotonic()
        summen = summen or _summen(daten)
        typ = typen.erkennen(daten, name)
        ergebnis = Ergebnis(name=name, groesse=len(daten) if groesse is None else groesse,
                            sha256=summen[2].hex(), typ=typ.art, typname=typ.name,
                            signaturen=self.stand)
        lauf = _Lauf(ergebnis, beginn + self.geduld, Grenzen(gesamt=self.gesamt), nur_bekannt=nur_bekannt)
        if groesse is not None and groesse > len(daten):
            ergebnis.luecke("groesse")
        if self._erlaubt is None or not self._erlaubt(ergebnis.sha256):
            try:
                self._stueck(lauf, name, daten, typ, summen, "", "", 0)
            except Abbruch:
                ergebnis.luecke("zeit")
        ergebnis.dauer = time.monotonic() - beginn
        return ergebnis

    # --- Ein Stueck -----------------------------------------------------------------

    def _stueck(self, lauf: _Lauf, name: str, daten: bytes, typ: Typ,
                summen: tuple[bytes, bytes, bytes], huelle: str, ort: str, tiefe: int,
                herkunft: str = "eintrag") -> None:
        lauf.zeit()
        e = lauf.ergebnis
        e.geprueft += 1
        if self.sammlung.erlaubt(*summen):
            return
        if EICAR in daten[:128]:
            e.dazu(Fund(GEFAHR, "signatur", "Eicar-Test-Signature",
                        "Das ist die harmlose Testdatei für Virenscanner (EICAR).",
                        "This is the harmless test file for antivirus software (EICAR).", ort))
            return
        if bekannt := self.sammlung.bekannt(*summen):
            e.dazu(_signaturfund(bekannt, ort))
            return
        if herkunft in ("eintrag", "anhang"):
            for h in _namen(name, typ, tiefe):
                e.dazu(Fund(GEFAHR if h.punkte >= 100 else VORSICHT, "name", f"AG.Name.{h.name}",
                            h.de, h.en, ort))
        try:
            sicht, ziel, hinweise, titel = self._aufbau(lauf, name, daten, typ, ort, huelle, herkunft)
        except (*KAPUTT, RecursionError):  # absichtlich verdreht: Der Rest wird trotzdem geprueft
            sicht, ziel, hinweise, titel = Sicht(daten), typ.ziel, [], "Datei"
            e.luecke("format")
        if not any(f.quelle == "signatur" and f.ort == ort for f in e.funde):
            self._muster(lauf, sicht, daten, typ, ziel, huelle, ort)
        self._innen(lauf, name, daten, typ, ort, tiefe, hinweise, titel)

    def _aufbau(self, lauf: _Lauf, name: str, daten: bytes, typ: Typ, ort: str, huelle: str,
                herkunft: str) -> tuple[Sicht, int, list[Hinweis], str]:
        """Sieht sich den Aufbau an. Rueckgabe: Sicht und Ziel fuer die Muster, Hinweise, Titel."""
        sicht, ziel = Sicht(daten), typ.ziel
        hinweise: list[Hinweis] = []
        titel = "Datei"
        if typ.art == "pe":
            titel = "Windows"
            if p := programme.windows(daten):
                sicht = Sicht(daten, p.start, tuple(
                    (t.ort & ~0x1FF, (t.groesse + 0x1FF) & ~0x1FF) for t in p.teile))
                self._teile(lauf, sicht, ort)
                hinweise = programmregeln.windows(p, daten, sicht.klein)
                self._gelernt(lauf, "windows", daten, p, hinweise, ort)
        elif typ.art == "elf":
            titel = "Linux"
            if q := programme.linux(daten):
                sicht = Sicht(daten, q.start, tuple((t.ort, t.groesse) for t in q.teile))
                if lauf.nur_bekannt:
                    return sicht, ziel, [], titel
                hinweise = programmregeln.linux(q, daten, sicht.klein)
                self._gelernt(lauf, "linux", daten, None, hinweise, ort)
        elif typ.art in ("macho", "machofett"):
            for m in programme.macos(daten)[:1]:
                sicht = Sicht(daten, m.start, tuple((t.ort, t.groesse) for t in m.teile))
        elif typ.art == "lnk":
            hinweise, titel = dokumente.verknuepfung(daten), "Verknüpfung"
        elif typ.art == "rtf":
            hinweise, titel = dokumente.rtf(daten), "Dokument"
        elif typ.art == "onenote":
            hinweise, titel = dokumente.onenote(daten), "Dokument"
        elif lauf.nur_bekannt and typ.art in ("html", "svg", "mail", "skript"):
            return sicht, ziel, [], titel
        elif typ.art in ("html", "svg", "mail"):
            hinweise, titel = self._seite(daten, typ, name)
            hinweise += self._boese_links(daten)
        elif typ.art in ("skript", "text"):
            if herkunft == "strom" and huelle in ("CL_TYPE_MSOLE2", "CL_TYPE_PDF"):
                ziel = 2 if huelle == "CL_TYPE_MSOLE2" else 10
            elif typ.art == "skript" or skripte.sprache(typen.als_text(daten[:8192]), name):
                hinweise, sprache = skripte.pruefen(daten, name)
                titel = "Skript" + (f".{sprache.upper()}" if sprache else "")
        elif herkunft == "strom" and not ziel:
            ziel = {"CL_TYPE_MSOLE2": 2, "CL_TYPE_PDF": 10}.get(huelle, 0)
        return sicht, ziel, hinweise, titel

    @staticmethod
    def _seite(daten: bytes, typ: Typ, name: str) -> tuple[list[Hinweis], str]:
        hinweise, _ = skripte.pruefen(daten, name, "hta" if endung(name) == "hta" else "html")
        if typ.art == "html":
            hinweise += betrug.seite_pruefen(typen.als_text(daten[:2_000_000])).hinweise
        if typ.art == "svg" and re.search(rb"<script|\son[a-z]+\s*=|javascript:", daten, re.IGNORECASE):
            hinweise.append(Hinweis("SkriptImBild", 50, "In dem Bild (SVG) steckt ein Skript.",
                                    "The image (SVG) contains a script."))
        return hinweise, "Seite"

    def _boese_links(self, *stuecke: bytes) -> list[Hinweis]:
        """Fuehrt ein Link in einem Dokument zu einer bekannten Betrugsseite?"""
        if self._adressen is None:
            return []
        gesehen: set[bytes] = set()
        for stueck in stuecke:
            for m in _LINK.finditer(stueck[:3_000_000]):
                rechner = m[1].lower()
                if rechner in gesehen:
                    continue
                gesehen.add(rechner)
                if len(gesehen) > 1500:  # Eine Sammlung von Links ist selbst keine Falle.
                    return []
                if name := self._adressen.boese(rechner.decode("ascii")):
                    return [Hinweis("Betrugslink", 60, f"Ein Link darin führt zur Betrugsseite {name}.",
                                    f"A link inside leads to the scam site {name}.")]
        return []

    def _teile(self, lauf: _Lauf, sicht: Sicht, ort: str) -> None:
        """Die Abschnitte eines Windows-Programms: Viele Schaedlinge teilen sich dieselben."""
        blick = memoryview(sicht.daten)
        for anfang, laenge in sicht.teile:
            stueck = blick[anfang:anfang + laenge]
            if stueck and (name := self.sammlung.teil_bekannt(stueck)):
                lauf.ergebnis.dazu(_signaturfund(name, ort))
                return

    def _gelernt(self, lauf: _Lauf, was: str, daten: bytes, p: programme.Windows | None,
                 hinweise: list[Hinweis], ort: str) -> None:
        """Fragt das gelernte Modell. Allein reicht seine Meinung nie fuer "Gefahr"."""
        m = modell.laden(was) if self.modelle and not lauf.nur_bekannt else None
        if m is None or len(daten) > merkmale.MAX_GROESSE or len(daten) < 64:
            return
        wert = m.bewerten(merkmale.vektor(merkmale.messen(daten, p), was == "windows"))
        if not ort:
            lauf.ergebnis.bewertung = wert
        if wert > SCHWELLEN[was]:
            hinweise.append(Hinweis(
                "Modell", 60, "Aufbau und Inhalt ähneln stark bekannter Schadsoftware.",
                "Its structure and content closely resemble known malware."))

    def _muster(self, lauf: _Lauf, sicht: Sicht, daten: bytes, typ: Typ, ziel: int, huelle: str,
                ort: str) -> None:
        sichten = [(sicht, ziel)]
        if typ.gruppe in ("bild", "ton"):
            sichten = [(Sicht(daten[:MEDIEN_BIS]), ziel)]
        elif typ.art in ("html", "svg"):
            sichten = [(Sicht(daten), 0), (Sicht(_seite_glatt(daten)), 3)]
        elif typ.gruppe in ("text", "skript") and typ.art != "lnk" and ziel == 7:
            sichten = [(Sicht(daten), 0), (Sicht(_text_glatt(daten)), 7)]
        for blick, nummer in sichten:
            if name := self.sammlung.muster(blick, nummer, huelle, lauf.knapp):
                lauf.ergebnis.dazu(_signaturfund(name, ort))
                return

    # --- Was darin steckt -------------------------------------------------------------

    def _innen(self, lauf: _Lauf, name: str, daten: bytes, typ: Typ, ort: str, tiefe: int,
               hinweise: list[Hinweis], titel: str) -> None:
        e = lauf.ergebnis
        if tiefe >= MAX_TIEFE:
            e.luecke("tiefe")
            self._abschluss(lauf, hinweise, titel, ort)
            return
        entpacker = Entpacker(lauf.grenzen)
        makros: list[str] = []
        stroeme: list[bytes] = []
        app: dict[str, bytes] = {}
        for teil in entpacker.auspacken(daten, typ, name):
            lauf.zeit()
            if teil.art == "makro":
                makros.append(typen.als_text(teil.daten))
            elif typ.art == "pdf" and teil.art == "strom":
                stroeme.append(teil.daten)
            if typ.art in ("docx", "xlsx", "pptx"):
                hinweise += dokumente.office_teil(teil.name, teil.daten)
                if teil.name.endswith(".rels"):
                    hinweise += self._boese_links(teil.daten)
                titel = "Dokument"
            if typ.art in ("ole", "msg") and teil.name.lower() in ("workbook", "book"):
                hinweise += dokumente.excel_alt(teil.daten)
            if typ.art == "apk" and (teil.name == "AndroidManifest.xml" or teil.name.endswith(".dex")
                                     or teil.name.startswith("META-INF/")):
                app[teil.name] = teil.daten
            self._teil(lauf, teil, typ, name, ort, tiefe)
        b = entpacker.befund
        if typ.art == "apk" and app and not lauf.nur_bekannt:
            titel = "Android"
            hinweise += android.bewerten(android.lesen(app, set(b.namen)))
            self._gelernt(lauf, "android", daten, None, hinweise, ort)
        elif typ.art == "pdf":
            titel = "PDF"
            hinweise += dokumente.pdf(daten, stroeme) + self._boese_links(daten, *stroeme)
            self._gelernt(lauf, "pdf", daten, None, hinweise, ort)
        elif typ.art in ("ole", "msg", "msi"):
            titel = "Dokument"
            hinweise += dokumente.ole(b.namen, daten)
        if makros:
            hinweise += dokumente.makros("\n".join(makros))
        self._auffaellig(lauf, entpacker, typ, ort)
        self._abschluss(lauf, hinweise, titel, ort)

    def _teil(self, lauf: _Lauf, teil: Inhalt, typ: Typ, name: str, ort: str, tiefe: int) -> None:
        if self._knapp and typ.art in ("apk", "jar", "appbund") and endung(teil.name) in _UNWICHTIG:
            return
        summen = _summen(teil.daten)
        if summen[0] in lauf.gesehen:
            return
        lauf.gesehen.add(summen[0])
        if teil.art == "makro":
            art = typen.typ("text")
            innen = f"{ort} » {teil.name}" if ort else teil.name
            self._muster(lauf, Sicht(teil.daten), teil.daten, art, 2, typ.clam, innen)
            return
        art = typen.erkennen(teil.daten, teil.name if teil.art != "strom" else "")
        kurz = re.split(r"[\\/]", teil.name)[-1][:80] or "inhalt"
        innen = f"{ort} » {kurz}" if ort else kurz
        self._stueck(lauf, teil.name, teil.daten, art, summen, typ.clam, innen, tiefe + 1, teil.art)

    @staticmethod
    def _auffaellig(lauf: _Lauf, entpacker: Entpacker, typ: Typ, ort: str) -> None:
        """Bomben, Passwoerter und Archive, die aus ihrem Ordner ausbrechen."""
        e, b = lauf.ergebnis, entpacker.befund
        if b.bombe:
            e.dazu(Fund(GEFAHR, "aufbau", "AG.Archiv.Bombe",
                        "Das Archiv bläht sich beim Entpacken riesig auf (ZIP-Bombe).",
                        "The archive blows up to a huge size when unpacked (zip bomb).", ort))
        if any(n.startswith(("/", "\\")) or ".." in re.split(r"[/\\]", n) for n in b.namen) and (
                typ.gruppe == "archiv" and typ.art not in ("cpio", "rpm", "deb", "ar")):
            e.dazu(Fund(GEFAHR, "aufbau", "AG.Archiv.Ausbruch",
                        "Das Archiv will Dateien außerhalb seines Ordners ablegen.",
                        "The archive tries to put files outside its folder.", ort))
        if b.verschluesselt:
            e.luecke("passwort")
            startbar = [n for n in b.namen if endung(n) in _STARTBAR]
            if startbar:
                e.dazu(Fund(VORSICHT, "aufbau", "AG.Archiv.Geschützt",
                            "In dem Archiv mit Passwort steckt ein Programm. So umgehen Angreifer "
                            "Virenscanner.",
                            "The password-protected archive contains a program. Attackers use this to "
                            "get past antivirus software.", ort))
        elif b.unvollstaendig:
            e.luecke("format")

    @staticmethod
    def _abschluss(lauf: _Lauf, hinweise: list[Hinweis], titel: str, ort: str) -> None:
        if lauf.nur_bekannt:
            return
        for fund in bewerten(hinweise, titel, ort):
            if fund.name.endswith(".Modell"):
                fund = Fund(fund.stufe, "modell", fund.name, fund.de, fund.en, fund.ort)
            lauf.ergebnis.dazu(fund)


# --- Helfer ------------------------------------------------------------------------------

def _summen(daten: bytes) -> tuple[bytes, bytes, bytes]:
    return (hashlib.md5(daten, usedforsecurity=False).digest(),
            hashlib.sha1(daten, usedforsecurity=False).digest(), hashlib.sha256(daten).digest())


def _signaturfund(name: str, ort: str) -> Fund:
    klein = name.lower()
    de, en = next(((d, e) for w, d, e in _ARTEN if w in klein), ("Schadsoftware", "malware"))
    return Fund(GEFAHR, "signatur", name, f"Bekannt als Schadsoftware: {de}." if de != "Schadsoftware"
                else "Bekannt als Schadsoftware.", f"Known malware: {en}." if en != "malware"
                else "Known malware.", ort)


def _namen(name: str, typ: Typ, tiefe: int) -> list[Hinweis]:
    """Tarnung im Namen: zwei Endungen, unsichtbare Zeichen, falsche Endung."""
    teile = re.split(r"[\\/]", name.lower())[-1].split(".")
    ende = endung(name)
    fertig = []
    if _RICHTUNG.search(name):
        fertig.append(Hinweis("Unsichtbar", 100, "Der Name enthält unsichtbare Zeichen, die die echte "
                              "Endung verstecken.",
                              "The name contains invisible characters that hide the real extension."))
    if ende in _STARTBAR and len(teile) > 2 and teile[-2].strip() in _HARMLOS:
        fertig.append(Hinweis("ZweiEndungen", 100, f"Sie tarnt sich: Hinter „.{teile[-2].strip()}“ steht "
                              f"noch „.{ende}“.",
                              f"It is disguised: “.{ende}” follows “.{teile[-2].strip()}”."))
    elif re.search(r"\s{8,}\.\w+$", name):
        fertig.append(Hinweis("Leerzeichen", 100, "Viele Leerzeichen verstecken die echte Endung.",
                              "Lots of spaces hide the real extension."))
    if typ.art in ("pe", "elf", "macho", "lnk", "msi") and ende in _HARMLOS:
        fertig.append(Hinweis("FalscheEndung", 100, f"Sie sieht aus wie „.{ende}“, ist aber ein "
                              "Programm.", f"It looks like “.{ende}” but is a program."))
    return fertig


def _ohne_utf16(daten: bytes) -> bytes:
    """Zwei Bytes je Zeichen werden eines. Sonst bleiben die Bytes, wie sie sind."""
    daten = daten[:8_000_000]
    if daten[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\0" in daten[:512]:
        return typen.als_text(daten).encode("utf-8", "replace")
    return daten


def _text_glatt(daten: bytes) -> bytes:
    """Wie ClamAV Text vergleicht: klein geschrieben, jeder Leerraum nur ein Zeichen."""
    return re.sub(rb"\s+", b" ", _ohne_utf16(daten).lower())


_ZEICHEN = {b"amp": b"&", b"lt": b"<", b"gt": b">", b"quot": b'"', b"apos": b"'", b"nbsp": b" "}


def _zeichen(m: re.Match[bytes]) -> bytes:
    """``&#104;`` -> ``h``: So verstecken manche Seiten ihre Woerter."""
    wort = m[1].lower()
    if wort[:1] != b"#":
        return _ZEICHEN.get(wort, m[0])
    try:
        nummer = int(wort[2:], 16) if wort[1:2] == b"x" else int(wort[1:])
    except ValueError:
        return m[0]
    return bytes([nummer]).lower() if 0 < nummer < 256 else m[0]


def _seite_glatt(daten: bytes) -> bytes:
    """Eine Seite ohne Kommentare, dann nur ihr Text, dann ihre Skripte."""
    ohne = re.sub(rb"<!--.*?-->", b"", _ohne_utf16(daten).lower(), flags=re.DOTALL)
    glatt = re.sub(rb"\s+", b" ", re.sub(rb"&(#?\w{1,8});", _zeichen, ohne))
    nur_text = re.sub(rb"\s+", b" ", re.sub(rb"<[^>]{0,5000}>", b" ", glatt))
    skript = b" ".join(re.findall(rb"<script[^>]{0,2000}>(.*?)</script", ohne, re.DOTALL))
    return b"\n".join((glatt, nur_text, re.sub(rb"\s+", b"", skript)))


__all__ = ["KAPUTT", "Ergebnis", "Fund", "Pruefer"]

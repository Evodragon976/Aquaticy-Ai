"""Videos in der gewuenschten Laenge und mit dem gewuenschten Ton (21.1.4).

Drei Dinge gingen bis dahin schief:

* **Nie mehr als fuenf Sekunden.** Aquaticy nahm nur Laengen aus Studios kurzer Vorschlagsliste,
  und "1min" verstand es gar nicht. Jetzt zaehlt, was jemand sagt (:func:`dauer`). Ein langes Video
  entsteht in Teilen (:class:`Dreh`): Jeder beginnt mit dem letzten Bild des vorigen, und
  ``unsloth_schnitt.py`` setzt sie zusammen. Kann ein Modell das nicht, hat das Video Schnitte.
* **Immer Klaviermusik.** Ueber den Ton sagte Aquaticy dem Modell nichts, und dann denkt es sich
  einen aus. Jetzt steht in jedem Auftrag, was zu hoeren ist (:func:`film_text`). Musik gibt es
  nur, wenn jemand welche will (:func:`will_musik`).
* **Zu wenig Speicher hiess: kein Video.** Jetzt werden die Bilder kleiner und die Teile kuerzer.

Scheitert ein spaeterer Teil, geht nichts verloren: Aquaticy liefert, was bis dahin fertig ist, und
sagt es dazu.
"""

from __future__ import annotations

import base64
import contextlib
import math
import re
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from aquaticy import unsloth_modelle, unsloth_schnitt
from aquaticy import unsloth_setup as setup
from aquaticy.unsloth_modelle import Film

if TYPE_CHECKING:
    from aquaticy.unsloth_studio import Studio, Werk

#: Laenger wird kein Video. Eine Minute dauert mit einer Grafikkarte schon viele Minuten.
MAX_SEKUNDEN = 180
#: Kuerzer wird kein Teil, auch wenn der Speicher knapp ist.
KUERZESTER_TEIL = 2.0

# ---------------------------------------------------------------------------------------------
# Wie lang soll es werden?
# ---------------------------------------------------------------------------------------------

_ZAHLWORT = {
    "halbe": 0.5, "halben": 0.5, "halb": 0.5, "half a": 0.5, "ein": 1, "eine": 1, "einer": 1,
    "einen": 1, "one": 1, "a": 1, "an": 1, "anderthalb": 1.5, "eineinhalb": 1.5, "zwei": 2,
    "two": 2, "drei": 3, "three": 3, "vier": 4, "four": 4, "fünf": 5, "fuenf": 5, "five": 5,
    "sechs": 6, "six": 6, "sieben": 7, "seven": 7, "acht": 8, "eight": 8, "neun": 9, "nine": 9,
    "zehn": 10, "ten": 10, "zwölf": 12, "zwoelf": 12, "twelve": 12, "fünfzehn": 15,
    "fuenfzehn": 15, "fifteen": 15, "zwanzig": 20, "twenty": 20, "fünfundzwanzig": 25,
    "fuenfundzwanzig": 25, "dreißig": 30, "dreissig": 30, "thirty": 30, "vierzig": 40,
    "forty": 40, "fünfundvierzig": 45, "fuenfundvierzig": 45, "fünfzig": 50, "fuenfzig": 50,
    "fifty": 50, "sechzig": 60, "sixty": 60, "neunzig": 90, "ninety": 90,
}
_WERT = (r"(?:\d{1,3}(?:[.,]\d{1,2})?|"
         + "|".join(sorted((w.replace(" ", r"\s+") for w in _ZAHLWORT), key=len, reverse=True))
         + ")")
_MINUTEN = r"(?:min(?:uten?|utes?|s|(?:ü|ue)tig\w*)?\b\.?|m(?=[\s-]+(?:video|clip|film)))"
_SEKUNDEN = r"(?:s|sek(?:unden?|(?:ü|ue)ndig\w*)?|secs?|seconds?)\b\.?"
#: Eine Stunde geht nicht. Aber wer sie will, soll das erfahren.
_STUNDEN = (r"(?:st(?:ü|ue)ndig\w*|(?:stunden?|std\.?|hours?)[\s-]+"
            r"(?:lang\w*|long|video\w*|clip\w*|film\w*))")
#: "80s style" und "die 80s" sind die Achtziger, keine achtzig Sekunden.
_JAHRZEHNT = (r"(?!(?:[2-9]0)s\s+(?:style|stil|look|retro|vibe|fashion|cars?|music|neon|disco|"
              r"party|aesthetics?|(?:ä|ae)sthetik|mode|anime|cartoons?)\b)"
              r"(?:(?![2-9]0s\b)|(?<!\bder )(?<!\bden )(?<!\bdie )(?<!\bretro ))")
#: "Porsche 911 S" und "a second dog" sind auch keine Laengen.
_KEINE_LAENGE = re.compile(r"^(?:\d+\s*-?\s*(?-i:S)|(?:[3-9]\d\d|\d{4,})\s*-?\s*s|"
                           r"(?:an?|one)\s+second)$", re.IGNORECASE)
_LAENGE = re.compile(
    rf"(?<![\w:,./])(?:(?P<uhr_m>\d{{1,2}}):(?P<uhr_s>[0-5]\d)\s*(?:{_MINUTEN}|lang\w*|long\b)|"
    rf"(?P<min>{_WERT})\s*-?\s*{_MINUTEN}"
    rf"(?:\s*(?:und|and|,)?\s*(?P<rest>\d{{1,2}})\s*-?\s*{_SEKUNDEN})?|"
    rf"(?P<std>{_WERT})\s*-?\s*{_STUNDEN}|"
    rf"{_JAHRZEHNT}(?P<sek>{_WERT})\s*-?\s*{_SEKUNDEN})", re.IGNORECASE)
#: "nach 10 Sekunden explodiert er", "die letzten 5 Minuten": Das ist Handlung, keine Laenge.
_HANDLUNG_DAVOR = re.compile(
    r"\b(?:letzte[nr]?|erste[nr]?|n(?:ä|ae)chste[nr]?|vor|nach|seit|alle|jede\w*|binnen|the|"
    r"last|first|next|after|before|within|every|since|per|pro)\s+$", re.IGNORECASE)
_HANDLUNG_DANACH = re.compile(
    r"^\s*(?:sp(?:ä|ae)ter|vor|nach(?:dem)?|bevor|bis|later|ago|before|after|until|eine[srm]|des|"
    r"der|alt\w*|old|of\s+(?:the|an?|his|her))\b", re.IGNORECASE)
#: "Die Geschichte der Erde in 60 Sekunden" ist eine Laenge, "in 10 Sekunden platzt er" nicht.
_IN_DAVOR = re.compile(r"\bin\s+$", re.IGNORECASE)
_SCHLUSS = re.compile(r"^\s*(?:$|[.,;:!?)–-]|l(?:ä|ae)nge\b)", re.IGNORECASE)


def _treffer(text: str) -> list[re.Match[str]]:
    gefunden = []
    for stelle in _LAENGE.finditer(text):
        davor, danach = text[:stelle.start()], text[stelle.end():]
        if _KEINE_LAENGE.match(stelle[0]) or _HANDLUNG_DAVOR.search(davor) or (
                _HANDLUNG_DANACH.search(danach)) or (
                _IN_DAVOR.search(davor) and not _SCHLUSS.match(danach)):
            continue
        gefunden.append(stelle)
    return gefunden


def _zahl(wort: str) -> float:
    klein = " ".join(wort.lower().split())
    return float(_ZAHLWORT[klein]) if klein in _ZAHLWORT else float(klein.replace(",", "."))


def _sekunden(treffer: re.Match[str]) -> float:
    if treffer["uhr_m"]:
        return int(treffer["uhr_m"]) * 60.0 + int(treffer["uhr_s"])
    if treffer["min"]:
        return _zahl(treffer["min"]) * 60 + float(treffer["rest"] or 0)
    if treffer["std"]:
        return _zahl(treffer["std"]) * 3600
    return _zahl(treffer["sek"])


def dauer(text: str) -> float:
    """Wie viele Sekunden will jemand? "1min" -> 60, "eine halbe Minute" -> 30. Nichts gesagt: 0.

    Stehen verschiedene Laengen da ("ein Video mit 10 Sekunden und eins mit 1 Minute"), ist es auch
    0: Zu welchem Video welche gehoert, versteht nur ein Sprachmodell.
    """
    alle = {_sekunden(t) for t in _treffer(" ".join(str(text or "").split())[:4_000])}
    return alle.pop() if len(alle) == 1 else 0.0


def ohne_dauer(text: str) -> str:
    """*text* ohne die Laenge: Sonst schreibt das Modell sie womoeglich ins Bild."""
    treffer = _treffer(text)
    if len(treffer) != 1:
        return text
    davor, danach = text[:treffer[0].start()], text[treffer[0].end():]
    danach = re.sub(r"^[\s-]*(?:lang\w*|long|l(?:ä|ae)nge)\b", "", danach, flags=re.IGNORECASE)
    if not davor.strip():  # "one minute of rain"
        danach = re.sub(r"^\s*(?:of|von)\b", "", danach, flags=re.IGNORECASE)
    davor = re.sub(r"[\s,;(-]*(?:\b(?:(?:(?:einer|der|a|the)\s+)?(?:l(?:ä|ae)nge|dauer|length|"
                   r"duration)|von|mit|in|f(?:ü|ue)r|of|for|with|etwa|circa|ca\.?|rund|about|"
                   r"genau|exactly|that|which|is|lasts|lasting|das)[\s:]*)*$", " ", davor,
                   flags=re.IGNORECASE)
    danach = re.sub(r"^[\s,;)]*(?:\b(?:dauert|geht|ist|lasts)\b)?[\s,;)]*", "", danach,
                    flags=re.IGNORECASE)
    rest = " ".join(f"{davor} {danach}".split()).strip(" ,;-")
    return rest if re.search(r"\w{2}", rest) else text


# ---------------------------------------------------------------------------------------------
# Was soll zu hoeren sein?
# ---------------------------------------------------------------------------------------------

_MUSIK = re.compile(  # Mit \b davor: Sonst haelt ein Wort mit 20.000 Zeichen alles auf.
    r"\b\w*musik\w*|\bmusic\w*|\bmelod\w*|\bsongs?\b|\blied(?:er|ern|chen)?\b|\bsoundtracks?\b|"
    r"\b\w*klavier\w*|\bpian\w+|\b\w*gitarre\w*|\bguitar\w*|\bgeig(?!erz)\w*|\bviolin\w*|"
    r"\bcello\w*|\bfl(?:ö|oe)te\w*|\bflutes?\b|\btrompet\w*|\btrumpet\w*|\bschlagzeug\w*|"
    r"\bdrum(?:s|m\w*)\b|\borchest\w*|(?<!heart )\bbeats?\b|\brapp?(?:t|en|er|ing)?\b|"
    r"\bsing(?:t|en|s|ing|er\w*)?\b|\bgesang\w*|\bchor\w*|\bchoir\w*|\bkonzert\w*|"
    r"\bconcert\w*|\bdjs?\b|\btanz\w*|"
    r"\bt(?:ä|ae)nz\w*|\bdanc\w*|\bdisco(?!ver)\w*|\bjazz\w*|\btechno\w*|\boper(?:n\w*|as?)?\b|"
    r"\bfestival\w*|\bpart(?:y\w*|ies)\b|\bball?ett?\w*|\bkarneval\w*|\bmusical\w*|"
    r"\b(?:rock|live|blas|jazz|punk|metal|boy|girl|marching\s)-?band\w*|"
    r"\bbands?\s+(?:spiel\w*|play\w*)", re.IGNORECASE)
_EINE_MUSIK = (r"(?:\w*musik\w*|music\w*|songs?|lied(?:er)?|soundtracks?|\w*klavier\w*|piano\w*|"
               r"melod\w*)")
#: "Ohne Musik", "lass die Musik weg", "turn the music off". "Nicht nur Musik" will welche.
OHNE_MUSIK = re.compile(
    rf"\b(?:ohne|kein\w*|nicht(?!\s+nur)|no|without|not?\s+any|don['’]?t|remove|mute|drop|"
    rf"stop|entfern\w*)\s+(?:\w+\s+){{0,2}}?{_EINE_MUSIK}|"
    rf"\b{_EINE_MUSIK}\s+(?:\w+\s+){{0,2}}?(?:weg\w*|raus\w*|entfern\w*|stumm|off|"
    r"(?:aus|nicht)(?=\s*(?:$|[.,;!?])))", re.IGNORECASE)
#: "Ein Vogel singt" und "das Lied der Amsel": Das sind Tiere, keine Musik.
_TIER_SINGT = re.compile(
    r"\b\w*v(?:o|ö|oe)gel\w*|\b(?:amsel|nachtigall|rotkehlchen|meise|lerche|zikade|grille|frosch|"
    r"fr(?:ö|oe)sche|buckelwal|w(?:o|ö|oe)lf\w*|canar\w*|kanarien)\w*|\bwale?s?\b|\b\w*birds?\b|"
    r"\b(?:nightingale|robin|lark|whale|cricket|cicada|frog)s?\b", re.IGNORECASE)
_GESANG = re.compile(r"\bsing\w*|\bgesang\w*|\blied(?:er|chen)?\b|\bsongs?\b|\bchor\b|"
                     r"\bkonzert\b|\bmelod\w*", re.IGNORECASE)
#: So schmuggelt ein Sprachmodell Musik hinein, um die niemand gebeten hat.
_HINTERGRUND = re.compile(
    r"\bmusic(?:al)?\b|\bsoundtrack\w*|\b(?:film|movie|orchestral|cinematic|epic|emotional)\s+"
    r"score\b|\bpiano\b|\bmelod(?:y|ies)\b|\borchestra\w*|\bsynth\w*|\bviolins?\b|\bguitars?\b|"
    r"\bbackground\s+songs?\b|\bbgm\b|\b\w*musik\w*|\b\w*klavier\w*", re.IGNORECASE)
NATUR = ("Everything that lives, moves or speaks in this scene is clearly heard, together with the "
         "quiet sounds of the place.")


def will_musik(worte: str) -> bool:
    """Kommt in den eigenen Worten Musik vor? "Ohne Musik" zaehlt nicht, ein Vogel auch nicht."""
    text = OHNE_MUSIK.sub(" ", str(worte or ""))
    if _TIER_SINGT.search(text):
        text = _GESANG.sub(" ", text)
    return bool(_MUSIK.search(text))


def ohne_musik(beschreibung: str) -> str:
    """Nimmt Halbsaetze mit Musik heraus: "..., soft piano music plays in the background"."""
    teile = re.split(r"(?<=[.!?;,])\s+", str(beschreibung or ""))
    return " ".join(t for t in teile if not _HINTERGRUND.search(t)).rstrip(" ,;")


def film_text(bild: str, film: Film, hat_ton: bool, geraeusche: str = "", musik: str = "",
              ohne: bool = True, geht_weiter: bool = False) -> str:
    """Die ganze Beschreibung fuer das Modell: Bild, Geraeusche und Musik.

    Args:
        ohne: Niemand will Musik. Das muss dastehen, sonst spielt das Modell welche.
        geht_weiter: Der Teil beginnt mit dem letzten Bild des vorigen.
    """
    if geht_weiter:
        bild = f"The same shot goes on without a cut from its first frame. {bild}"
    if not hat_ton:
        return bild
    zu_hoeren = geraeusche or NATUR
    if film.felder:  # So will es MiniMax in seiner Anleitung. "N/A" heisst: keine Musik.
        klang = musik or ("N/A" if ohne else "The music named in the description.")
        return (f"integrated_multimodal_description: [Shot 1] {bild}\n\n"
                f"overall_soundscape: {zu_hoeren}\n\nnon_diegetic_music: {klang}")
    klang = f" Music: {musik}" if musik else (
        " There is no music and no soundtrack, only these real sounds." if ohne else "")
    return f"{bild.rstrip(' .')}. Sound: {zu_hoeren.rstrip(' .')}.{klang}"


# ---------------------------------------------------------------------------------------------
# Drehen
# ---------------------------------------------------------------------------------------------

#: Daran erkennt man in Studios Meldung, dass der Speicher nicht reicht.
SPEICHER = re.compile(r"\bmemory\b|\bvram\b|does not fit|ran out of|speicher", re.IGNORECASE)
MASSE = re.compile(r"(\d{2,5})x(\d{2,5})")
Masse = tuple[int, int]


def plan(wunsch: float, teil: float, vorgaben: dict[str, Any]) -> tuple[int, float]:
    """In wie vielen Teilen entsteht das Video, und wie viele Sekunden hat jeder?

    *teil*: so lang soll ein Teil hoechstens sein.
    """
    fps = float(vorgaben.get("fps") or 24)
    am_stueck = float(vorgaben.get("max_num_frames") or 1024) / fps
    kuerzester = max(KUERZESTER_TEIL, float(vorgaben.get("min_num_frames") or 1) / fps)
    laengster = max(kuerzester, min(teil, am_stueck))
    # Ein paar Sekunden mehr am Stueck sind besser als eine Naht.
    if wunsch <= min(laengster * 1.25, max(am_stueck, laengster)):
        return 1, round(max(kuerzester, wunsch), 2)
    teile = math.ceil(wunsch / laengster - 0.01)
    while teile > 1 and wunsch / teile < kuerzester:
        teile -= 1
    return teile, round(max(kuerzester, wunsch / teile), 2)


def groesse(vorgaben: dict[str, Any], format_: str, sekunden: float,
            klein: bool = False) -> Masse | None:
    """Die Bildgroesse. Laengere Teile bekommen kleinere Bilder: Fuenf Sekunden im groessten Format
    laufen auf der Karte, mehr Rechenarbeit als das soll ein Teil nicht machen.
    """
    paare: list[Masse] = []
    for eintrag in vorgaben.get("resolution_presets") or []:
        with contextlib.suppress(TypeError, ValueError, IndexError):
            paare.append((int(eintrag[0]), int(eintrag[1])))
    if not paare:
        return None
    if vorgaben.get("custom_size_min_pixels"):  # Hochkant gibt es oft nur gross: also gedreht
        paare += [(h, b) for b, h in paare if (h, b) not in paare]
    passt = {"quer": lambda b, h: b > h, "hoch": lambda b, h: h > b,
             "quadrat": lambda b, h: b == h}.get(format_, lambda b, h: b > h)
    richtige = [p for p in paare if passt(*p)] or paare[:1]
    kleinste = min(richtige, key=lambda p: p[0] * p[1])
    grenze = max(b * h for b, h in paare) * min(1.0, 5.0 / max(sekunden, 0.1)) * 1.2
    if klein:
        return kleinste
    return next((p for p in richtige if p[0] * p[1] <= grenze), kleinste)


class Dreh:
    """Ein Video, vom Auftrag bis zur fertigen Datei. Nur innerhalb von ``Studio._auftrag``."""

    def __init__(self, studio: Studio, modell: str, stand: dict[str, Any],
                 fortschritt: Callable[[dict[str, Any]], None],
                 abbruch: Callable[[], bool]) -> None:
        self.studio, self.modell, self.stand = studio, modell, stand
        self.fortschritt, self.abbruch = fortschritt, abbruch
        self.film = unsloth_modelle.FILME.get(modell, Film())

    @property
    def vorgaben(self) -> dict[str, Any]:
        wert = self.stand.get("defaults")
        return wert if isinstance(wert, dict) else {}

    def drehen(self, szenen: Sequence[str], format_: str, sekunden: float, geraeusche: str,
               musik: str, ohne: bool) -> Werk:
        """Raises: StudioFehler, Abgebrochen."""
        from aquaticy.unsloth_studio import MAX_VIDEO, StudioFehler, Werk, anzeigename

        # Kann das Modell bei einem Bild beginnen? Sonst ist jeder Teil eine neue Einstellung.
        weiter = bool(self.stand.get("supports_first_frame"))
        gewollt = sekunden if sekunden > 0 else self.film.sonst

        def text(nr: int, teile: int) -> str:
            von, bis = (n * len(szenen) // teile for n in (nr, nr + 1))
            return film_text(" Then: ".join(szenen[von:max(bis, von + 1)]), self.film,
                             bool(self.stand.get("has_audio")), geraeusche, musik, ohne,
                             weiter and nr > 0)

        teile, laenge, masse, erster = self._anfang(min(gewollt, MAX_SEKUNDEN), format_, text)
        fertig, hinweis = [erster], ""
        for nr in range(1, teile):
            try:
                self._halt()
                bild = self._schnitt("bild", [fertig[-1][0]])
                fertig.append(self._nochmal(text(nr, teile), masse, laenge, nr, teile,
                                            bild if weiter else b""))
            except unsloth_schnitt.SchnittFehler:  # Dann ginge es auch am Ende nicht.
                hinweis = "Die Teile ließen sich nicht zusammensetzen."
                break
            except StudioFehler as exc:
                self._halt(exc)
                hinweis = (f"Nach {sum(f[2] for f in fertig):.0f} Sekunden ging es nicht weiter. "
                           f"{exc}")
                break
        daten, lang = erster[0], erster[2]
        if len(fertig) > 1:
            self.fortschritt({"phase": "schneiden", "geladen": 0, "gesamt": 0})
            try:
                daten = self._schnitt("film", [f[0] for f in fertig],
                                      [weiter and n > 0 for n in range(len(fertig))])
                if len(daten) > MAX_VIDEO:
                    raise unsloth_schnitt.SchnittFehler("Das Ergebnis ist zu gross.")
                lang = sum(f[2] for f in fertig)
            except unsloth_schnitt.SchnittFehler:
                daten, hinweis = erster[0], "Die Teile ließen sich nicht zusammensetzen."
            self._halt()
        if not hinweis and gewollt > MAX_SEKUNDEN:
            hinweis = f"Länger als {MAX_SEKUNDEN // 60} Minuten geht nicht."
        elif not hinweis and teile > 1 and not weiter:
            hinweis = ("Dieses Modell kann ein Video nicht fortsetzen, deshalb hat es Schnitte. "
                       "Ohne Schnitte geht es mit LTX, MiniMax-H3 oder Wan2.2-TI2V-5B.")
        return Werk("video", daten, "video/mp4", anzeigename(self.modell), *erster[1],
                    round(lang, 1), hinweis)

    def _halt(self, exc: Exception | None = None) -> None:
        """Hat jemand abgebrochen? Dann ist hier Schluss."""
        from aquaticy.unsloth_studio import Abgebrochen

        if self.abbruch() or isinstance(exc, Abgebrochen):
            raise Abgebrochen("Abgebrochen.") from exc

    def _anfang(self, wunsch: float, format_: str, text: Callable[[int, int], str]) -> tuple[
            int, float, Masse | None, tuple[bytes, Masse, float]]:
        """Dreht den ersten Teil. Reicht der Speicher nicht, werden erst die Bilder kleiner und
        dann die Teile kuerzer. Returns: Zahl, Laenge und Groesse der Teile und den ersten.
        """
        from aquaticy.unsloth_studio import StudioFehler

        stufen: list[tuple[int, float, Masse | None]] = []
        for bruch, klein in ((1.0, False), (1.0, True), (0.5, True), (0.25, True)):
            teile, laenge = plan(wunsch, self.film.teil * bruch, self.vorgaben)
            stufe = (teile, laenge, groesse(self.vorgaben, format_, laenge, klein))
            if stufe not in stufen:
                stufen.append(stufe)
        for nr, (teile, laenge, masse) in enumerate(stufen, 1):
            try:
                return teile, laenge, masse, self._teil(text(0, teile), masse, laenge, 0, teile)
            except StudioFehler as exc:
                self._halt(exc)
                if nr == len(stufen) or not SPEICHER.search(str(exc)):
                    raise
                self._neu_laden()
        raise AssertionError  # pragma: no cover - die letzte Stufe wirft vorher

    def _neu_laden(self) -> None:
        """Nach einem Fehler: Vielleicht ist Studio beendet oder das Modell nicht mehr geladen."""
        self.stand = self.studio.laden("video", self.modell, self.fortschritt, self.abbruch)

    def _nochmal(self, *angaben: Any) -> tuple[bytes, Masse, float]:
        """Ein spaeterer Teil: Nach einem Aussetzer lohnt sich ein zweiter Versuch."""
        from aquaticy.unsloth_studio import StudioFehler

        try:
            return self._teil(*angaben)
        except StudioFehler as exc:
            self._halt(exc)
            self._neu_laden()
            return self._teil(*angaben)

    def _teil(self, text: str, masse: Masse | None, laenge: float, nr: int, teile: int,
              anfang: bytes = b"") -> tuple[bytes, Masse, float]:
        """Dreht einen Teil. Returns: das Video, seine Groesse und seine Laenge."""
        def fortschritt(stand: dict[str, Any]) -> None:
            if teile > 1 and stand.get("phase") == "rechnen":
                stand = {**stand, "teil": nr + 1, "teile": teile}
            self.fortschritt(stand)

        auftrag: dict[str, Any] = {"prompt": text, "seconds": f"{laenge:g}"}
        if masse:
            auftrag["size"] = f"{masse[0]}x{masse[1]}"
        if anfang:
            auftrag["input_reference"] = \
                "data:image/png;base64," + base64.b64encode(anfang).decode()
            auftrag["input_reference_is_first_frame"] = True
        daten, fertig = self.studio._video_auftrag(auftrag, fortschritt, self.abbruch)
        treffer = MASSE.fullmatch(str(fertig.get("size") or ""))
        with contextlib.suppress(TypeError, ValueError):
            laenge = float(fertig.get("seconds") or laenge)
        return daten, ((int(treffer[1]), int(treffer[2])) if treffer else masse or (0, 0)), laenge

    def _schnitt(self, was: str, teile: list[bytes], weiter: list[bool] | None = None) -> bytes:
        python = setup.python_programm(self.studio.data_dir)
        if python is None:
            raise unsloth_schnitt.SchnittFehler("Unsloth Studio fehlt.")
        return unsloth_schnitt.ausfuehren(str(python), was, teile, weiter)

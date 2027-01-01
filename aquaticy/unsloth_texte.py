"""Die englische Fassung aller Meldungen rund um Unsloth Studio (21.0.0).

``unsloth_setup.py`` und ``unsloth_studio.py`` melden sich auf Deutsch. Fuer die englische
Oberflaeche und fuer Antworten auf Englisch steht hier zu jedem Satz der englische. Wer dort einen
Satz aendert, aendert ihn auch hier -- ``tests/test_v2100_texte.py`` geht alle durch.
"""

from __future__ import annotations

import re

EN: dict[str, str] = {
    # Was die Einrichtung gerade tut
    "Startet …": "Starting …",
    "Lade das Installationsprogramm von unsloth.ai …":
        "Downloading the installer from unsloth.ai …",
    "Lade das Werkzeug uv …": "Downloading the tool uv …",
    "Richte Python ein …": "Setting up Python …",
    "Lade Unsloth …": "Downloading Unsloth …",
    "Richte Unsloth Studio ein …": "Setting up Unsloth Studio …",
    "Lade Node …": "Downloading Node …",
    "Lade Zusatzpakete …": "Downloading extra packages …",
    "Lade llama.cpp …": "Downloading llama.cpp …",
    "Baue llama.cpp. Das dauert etwas …": "Building llama.cpp. This takes a while …",
    "Fast fertig …": "Almost done …",
    "Richte das Sprachprogramm ein …": "Setting up the speech program …",
    "Prüfe das Programm …": "Checking the program …",
    # Was hier dagegen spricht
    "Aquaticy läuft in einem Container. Bilder und Videos gehen nur, wenn du Aquaticy direkt auf "
    "dem Rechner installierst.":
        "Aquaticy runs in a container. Images and videos only work if you install Aquaticy "
        "directly on the computer.",
    "Unsloth Studio gibt es für dieses System nicht.":
        "Unsloth Studio is not available for this system.",
    "Unsloth Studio braucht einen 64-Bit-Rechner.": "Unsloth Studio needs a 64-bit computer.",
    "PowerShell fehlt. Ohne sie lässt sich Unsloth Studio nicht einrichten.":
        "PowerShell is missing. Without it, Unsloth Studio can't be set up.",
    "Es fehlt: curl. Installiere es und starte die Einrichtung noch einmal.":
        "curl is missing. Install it and start the setup again.",
    "Bilder und Videos sind abgeschaltet (AQUATICY_UNSLOTH=0).":
        "Images and videos are switched off (AQUATICY_UNSLOTH=0).",
    # Fehler beim Einrichten und Entfernen
    "Die Einrichtung wurde unterbrochen.": "The setup was interrupted.",
    "Die Adresse des Installationsskripts führt zu einem fremden Server. Aquaticy lädt es deshalb "
    "nicht.":
        "The address of the install script leads to a foreign server. So Aquaticy does not "
        "download it.",
    "Das Installationsskript ist unerwartet groß.": "The install script is unexpectedly large.",
    "Die Adresse des Installationsskripts leitet zu oft weiter.":
        "The address of the install script redirects too often.",
    "unsloth.ai hat kein Installationsskript geschickt.":
        "unsloth.ai did not send an install script.",
    "unsloth.ai hat kein Installationsskript geschickt, das Aquaticy kennt.":
        "unsloth.ai did not send an install script that Aquaticy knows.",
    "unsloth.ai ist nicht erreichbar.": "unsloth.ai can't be reached.",
    "Abgebrochen.": "Cancelled.",
    "Die Einrichtung hat zu lange gedauert.": "The setup took too long.",
    "Die Festplatte ist voll. Schaffe Platz und starte die Einrichtung noch einmal.":
        "The disk is full. Free up some space and start the setup again.",
    "Aquaticy darf in seinem Datenordner nicht schreiben. Vielleicht gehört er einem anderen "
    "Benutzer.":
        "Aquaticy may not write to its data folder. Maybe it belongs to another user.",
    "Unsloth wird gerade schon eingerichtet.": "Unsloth is already being set up.",
    "Unsloth Studio ist installiert, startet aber nicht.":
        "Unsloth Studio is installed but does not start.",
    "Unsloth wird gerade eingerichtet. Brich das zuerst ab.":
        "Unsloth is being set up right now. Cancel that first.",
    "Ein Teil von Unsloth ließ sich nicht löschen. Beende Aquaticy, starte es neu und versuch es "
    "noch einmal.":
        "Part of Unsloth couldn't be deleted. Quit Aquaticy, start it again and try once more.",
    "Unbekannte Aktion.": "Unknown action.",
    "Das kann nur der Besitzer.": "Only the owner can do that.",
    # Studio und Modelle
    "Das gibt es nicht.": "That doesn't exist.",
    "Dieses Modell kennt Unsloth Studio nicht. Wähle ein anderes.":
        "Unsloth Studio doesn't know this model. Pick another one.",
    "Dieses Modell ist noch nicht installiert.": "This model isn't installed yet.",
    "Die Auswahl ließ sich nicht speichern.": "The choice couldn't be saved.",
    "Unsloth Studio wird gerade eingerichtet. Danach geht es los.":
        "Unsloth Studio is being set up right now. It starts after that.",
    "Unsloth Studio ist noch nicht eingerichtet.": "Unsloth Studio is not set up yet.",
    "Unsloth Studio nennt keine Modelle.": "Unsloth Studio lists no models.",
    "Die Anmeldung bei Unsloth Studio klappt nicht.": "Signing in to Unsloth Studio doesn't work.",
    "Unsloth Studio startet nicht.": "Unsloth Studio does not start.",
    "Unsloth Studio braucht zu lange zum Starten.": "Unsloth Studio takes too long to start.",
    "Unsloth Studio startet nicht. Der Grund steht im Protokoll studio.log im Ordner unsloth.":
        "Unsloth Studio does not start. The log studio.log in the folder unsloth says why.",
    "Unsloth Studio läuft nicht mehr.": "Unsloth Studio is no longer running.",
    "Unsloth Studio antwortet nicht.": "Unsloth Studio does not respond.",
    "Unsloth Studio ist unerwartet zu Ende. Vielleicht reicht der Speicher nicht.":
        "Unsloth Studio ended unexpectedly. Maybe there is not enough memory.",
    "Unsloth Studio hat unerwartet geantwortet.": "Unsloth Studio gave an unexpected answer.",
    "Das Modell lässt sich gerade nicht finden. Prüfe die Internetverbindung.":
        "The model can't be found right now. Check the internet connection.",
    "Dieses Modell hat keine Datei, die Aquaticy laden kann.":
        "This model has no file that Aquaticy can load.",
    "Es ist noch kein Modell für Bilder ausgewählt.": "No model for images is selected yet.",
    "Es ist noch kein Modell für Videos ausgewählt.": "No model for videos is selected yet.",
    "Es ist noch kein Modell zum Bearbeiten ausgewählt.": "No model for editing is selected yet.",
    "Videos brauchen eine Grafikkarte von NVIDIA, AMD oder Intel oder einen Mac mit Apple-Chip. "
    "Aquaticy findet hier keine.":
        "Videos need a graphics card from NVIDIA, AMD or Intel, or a Mac with an Apple chip. "
        "Aquaticy finds none here.",
    "Dieses Modell braucht PyTorch. Das richtet Aquaticy nicht ein. Wähle ein anderes Modell.":
        "This model needs PyTorch. Aquaticy does not set that up. Pick another model.",
    "Für dieses System gibt es noch kein Programm, das Bilder rechnet.":
        "There is no program yet that computes images on this system.",
    "Der Speicher dieses Rechners reicht für dieses Modell nicht. Wähle ein kleineres.":
        "This computer doesn't have enough memory for this model. Pick a smaller one.",
    "Dieses Modell läuft hier nicht.": "This model does not run here.",
    "Die Grafikkarte rechnet nicht mit, deshalb dauert es länger.":
        "The graphics card is not used, so it takes longer.",
    "Das Laden des Modells dauert zu lange.": "Loading the model takes too long.",
    "Das Modell ließ sich nicht laden.": "The model couldn't be loaded.",
    "Das Modell lässt sich gerade nicht laden. Prüfe die Internetverbindung.":
        "The model can't be downloaded right now. Check the internet connection.",
    "Der Speicher reicht für dieses Modell nicht.": "There is not enough memory for this model.",
    "Der Grafikspeicher reicht für diese Stimme nicht. Wähle eine kleinere Stimme oder schließe "
    "andere Programme.":
        "There is not enough graphics memory for this voice. Choose a smaller voice or close "
        "other programs.",
    "Das Bildprogramm von Unsloth Studio startet nicht. Dein Linux ist dafür zu alt. Es braucht "
    "etwa Ubuntu 22.04, Debian 12 oder neuer.":
        "Unsloth Studio's image program does not start. Your Linux is too old for it. It needs "
        "something like Ubuntu 22.04, Debian 12 or newer.",
    "Das Bildprogramm von Unsloth Studio startet nicht. Aktualisiere Unsloth und versuche es noch "
    "einmal.":
        "Unsloth Studio's image program does not start. Update Unsloth and try again.",
    "Unsloth Studio rechnet nicht auf deiner Grafikkarte. Deshalb gehen hier keine Videos. Oft "
    "hilft ein neuer Treiber für die Karte.":
        "Unsloth Studio does not compute on your graphics card. That's why videos don't work here. "
        "A new driver for the card often helps.",
    # Bild und Video
    "Unsloth Studio arbeitet noch an etwas anderem. Versuche es später noch einmal.":
        "Unsloth Studio is still working on something else. Try again later.",
    "Beschreibe kurz, was zu sehen sein soll.": "Describe briefly what it should show.",
    "Unsloth Studio hat kein Bild geliefert.": "Unsloth Studio delivered no image.",
    "Unsloth Studio hat das Video nicht angenommen.": "Unsloth Studio did not accept the video.",
    "Unsloth Studio hat kein Video geliefert.": "Unsloth Studio delivered no video.",
    "Das Video dauert zu lange. Aquaticy hat es abgebrochen.":
        "The video takes too long. Aquaticy cancelled it.",
    "Das Video ist nicht gelungen.": "The video didn't work out.",
    "Die Teile ließen sich nicht zusammensetzen.": "The parts couldn't be put together.",
    "Dieses Modell kann ein Video nicht fortsetzen, deshalb hat es Schnitte. Ohne Schnitte geht es "
    "mit LTX, MiniMax-H3 oder Wan2.2-TI2V-5B.":
        "This model can't continue a video, so it has cuts. Without cuts it works with LTX, "
        "MiniMax-H3 or Wan2.2-TI2V-5B.",
    "Unsloth Studio gibt das Ergebnis nicht heraus.":
        "Unsloth Studio does not hand over the result.",
    "Das Ergebnis ist zu groß für den Chat.": "The result is too big for the chat.",
    "Ein anderes Modell braucht dieses noch. Lösche zuerst das andere.":
        "Another model still needs this one. Delete the other one first.",
    # Sprechen und Zuhoeren
    "Diese Fassung von Unsloth Studio kann noch nicht sprechen. Aktualisiere Unsloth.":
        "This version of Unsloth Studio can't speak yet. Update Unsloth.",
    "Dieses Modell kennt Aquaticy nicht. Wähle ein anderes.":
        "Aquaticy doesn't know this model. Pick another one.",
    "Diese Stimme gibt es nicht.": "This voice doesn't exist.",
    "Diese Stimme ist noch nicht installiert. Das geht in den Einstellungen unter „Sprechen und "
    "Zuhören“.":
        "This voice isn't installed yet. You can do that in the settings under “Speaking and "
        "listening”.",
    "Das Modell zum Zuhören ist noch nicht installiert. Das geht in den Einstellungen unter "
    "„Sprechen und Zuhören“.":
        "The model for listening isn't installed yet. You can do that in the settings under "
        "“Speaking and listening”.",
    "Gerade entsteht ein Bild oder Video. Danach hat Aquaticy wieder Zeit zum Sprechen und "
    "Zuhören.":
        "An image or video is being made right now. After that, Aquaticy has time to speak and "
        "listen again.",
    "Aquaticy spricht oder hört noch zu. Versuche es gleich noch einmal.":
        "Aquaticy is still speaking or listening. Try again in a moment.",
    "Es gibt nichts vorzulesen.": "There is nothing to read aloud.",
    "Unsloth Studio hat keinen Ton geliefert.": "Unsloth Studio delivered no sound.",
    "Die Aufnahme ist zu lang. Sprich in kürzeren Teilen.":
        "The recording is too long. Speak in shorter parts.",
    "Das ist keine Aufnahme, die Aquaticy versteht.":
        "That is not a recording Aquaticy understands.",
    "Diese Stimme spricht die Sprache der Antwort nicht.":
        "This voice doesn't speak the language of the answer.",
    # audio_chat.py: Audiodateien
    "Es gibt nichts zu sprechen.": "There is nothing to speak.",
    "Keine installierte Stimme spricht diese Sprache. Supertonic 3 spricht viele Sprachen. Du "
    "kannst es in den Einstellungen installieren.":
        "No installed voice speaks this language. Supertonic 3 speaks many languages. You can "
        "install it in the settings.",
    # media.py: beim Ablegen im Chat
    "Das ist keine lesbare Audiodatei.": "That is not a readable audio file.",
    "Das ist kein lesbares Video.": "That is not a readable video.",
    "Das ist kein lesbares Bild.": "That is not a readable image.",
    "Das Bild ist zu groß.": "The image is too big.",
}

#: Saetze mit Zahlen und Namen darin.
MUSTER: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(de), en) for de, en in (
    (r"^Zu wenig Platz auf der Festplatte: (\d+) GB sind frei, (\d+) GB sollten es sein\.$",
     r"Not enough disk space: \1 GB are free, it should be \2 GB."),
    (r"^Zu wenig Platz auf der Festplatte: Es fehlen noch ([\d.]+) GB vom Modell, frei sind "
     r"(\d+) GB\.$",
     r"Not enough disk space: \1 GB of the model are still missing, \2 GB are free."),
    (r"^Dieser Rechner hat (\d+) GB Arbeitsspeicher\. Bilder brauchen mindestens 8 GB\.$",
     r"This computer has \1 GB of memory. Images need at least 8 GB."),
    (r"^Dieser Rechner hat (\d+) GB Arbeitsspeicher\. Ohne Grafikkarte von NVIDIA brauchen "
     r"Bilder mindestens 16 GB\.$",
     r"This computer has \1 GB of memory. Without an NVIDIA graphics card, images need at least "
     r"16 GB."),
    (r"^(\S+) antwortet mit Fehler (\d+)\.$", r"\1 answers with error \2."),
    (r"^Die Einrichtung ist gescheitert \((.*)\)\.$", r"The setup failed (\1)."),
    (r"^Das Installationsprogramm endete mit Fehler (-?\d+)\.(?: Letzte Meldung: (.*))?$",
     r"The installer ended with error \1. Last message: \2"),
    (r"^Das Bildprogramm von Unsloth Studio startet nicht\. Deinem Linux fehlt (\S+)\. "
     r"Installiere es im Terminal mit: (.+)$",
     r"Unsloth Studio's image program does not start. Your Linux is missing \1. Install it in the "
     r"terminal with: \2"),
    (r"^Das Bildprogramm von Unsloth Studio startet nicht\. Deinem Linux fehlt (\S+)\. "
     r"Installiere das Paket dazu und versuche es noch einmal\.$",
     r"Unsloth Studio's image program does not start. Your Linux is missing \1. Install the "
     r"package for it and try again."),
    (r"^Die Beschreibung ist zu lang\. Höchstens (\d+) Zeichen gehen\.$",
     r"The description is too long. At most \1 characters work."),
    (r"^Länger als (\d+) Minuten geht nicht\.$", r"Longer than \1 minutes doesn't work."),
    (r"^Dieses Modell nimmt höchstens (\d+) Bilder auf einmal\.$",
     r"This model takes at most \1 images at once."),
    (r"^Das Sprachprogramm ließ sich nicht einrichten\.(?: Letzte Meldung: (.*))?$",
     r"The speech program couldn't be set up. Last message: \1"),
    (r"^Der Text ist zu lang\. Höchstens (\d+) Zeichen gehen auf einmal\.$",
     r"The text is too long. At most \1 characters work at once."),
    (r"^Der Text ist zu lang\. Höchstens (\d+) Zeichen gehen in eine Audiodatei\.$",
     r"The text is too long. At most \1 characters fit into one audio file."),
    # budget.py: beim Ablegen im Chat
    (r"^Dein Speicher ist voll \((\d+) MB\)\. Lösche alte Chats, Notizen oder hochgeladene "
     r"Dateien in den Einstellungen unter Speicher\.$",
     r"Your storage is full (\1 MB). Delete old chats, notes or uploaded files in the settings "
     r"under Storage."),
))
#: Daran erkennt man in Studios Meldung, dass der Speicher nicht reicht.
SPEICHER = re.compile(r"\bmemory\b|\bvram\b|does not fit|ran out of|speicher", re.IGNORECASE)
#: "Das Modell ließ sich nicht laden. Unsloth Studio meldet: <Studios eigene Worte, englisch>"
_MELDET = re.compile(r"^(.*?)\s*Unsloth Studio meldet: (.*)$", re.DOTALL)
#: Ein langes Video, das mittendrin endete (21.1.4). Danach steht der Grund.
_MITTENDRIN = re.compile(r"^Nach (\d+) Sekunden ging es nicht weiter\. (.*)$")
#: Danach steht noch ein ganzer Satz.
VORNE = {
    "Unsloth Studio ist installiert, läuft aber nicht. ":
        "Unsloth Studio is installed but does not run. ",
    "Das Aktualisieren ist gescheitert. Die vorige Fassung läuft weiter. ":
        "The update failed. The previous version keeps running. ",
}


def englisch(text: object) -> str:
    """*text* auf Englisch. Gibt es dazu nichts, bleibt er, wie er ist."""
    satz = " ".join(str(text or "").split())
    if satz in EN:
        return EN[satz]
    for vorne, neu in VORNE.items():
        if satz.startswith(vorne):
            return neu + englisch(satz[len(vorne):])
    mittendrin = _MITTENDRIN.match(satz)
    if mittendrin:
        return f"It stopped after {mittendrin[1]} seconds. {englisch(mittendrin[2])}"
    gemeldet = _MELDET.match(satz)
    if gemeldet:
        vorn = englisch(gemeldet.group(1)) + " " if gemeldet.group(1) else ""
        worte = re.sub(r"^Fehler (?=\d+$)", "error ", gemeldet.group(2))
        return f"{vorn}Unsloth Studio reports: {worte}"
    for muster, ersatz in MUSTER:
        treffer = muster.match(satz)
        if treffer:
            return treffer.expand(ersatz).removesuffix(" Last message: ")
    return str(text or "")


class Meldung(RuntimeError):
    """Ein Fehler, dessen Text fuer Menschen gedacht ist -- mit englischer Fassung in ``en``."""

    @property
    def en(self) -> str:
        return englisch(str(self))

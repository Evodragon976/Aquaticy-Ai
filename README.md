# Aquaticy AI 21.4.4

**Aquaticy** recherchiert für dich. Du fragst, Aquaticy sucht im Web, liest die passenden
Seiten und fasst zusammen. Zu jeder Angabe steht die Quelle. Es läuft im Terminal, im Browser
und auf dem Handy – auf Wunsch auch unter deiner eigenen Domain.

```
$ aquaticy

> Finde mir gute Cafés in Mönchengladbach mit WLAN

  [Suche] café mönchengladbach wlan arbeiten
  [Lese]  4 Seiten...

  Ich habe 6 Cafés gefunden, die passen:

  1. Café Nordwand — Hindenburgstr. 12
     WLAN steht auf der Website, Steckdosen an den Fensterplätzen.
     Quelle: die Seite des Cafés

> davon nur die, die sonntags offen haben
```

---

Was sich in jeder Fassung geändert hat, steht im [CHANGELOG.md](CHANGELOG.md).

## Inhalt

- [Was Aquaticy kann](#was-aquaticy-kann)
- [Quickstart](#quickstart)
- [Installation im Detail](#installation-im-detail)
- [Benutzung im Terminal](#benutzung-im-terminal)
- [Die Weboberfläche](#die-weboberfläche)
- [Eigene Website mit Domain](#eigene-website-mit-domain)
- [Dein Konto](#dein-konto)
- [Add-ons](#add-ons)
- [Virtual machine und User mode](#virtual-machine-und-user-mode)
- [Quantenrechnen](#quantenrechnen)
- [Bilder und Videos](#bilder-und-videos)
- [Speicher](#speicher)
- [Coworker](#coworker)
- [Gmail und Kalender](#gmail-und-kalender)
- [Zuhause: Heimnetz, Home Assistant, Lager](#zuhause-heimnetz-home-assistant-lager)
- [Gemeinsames Lernen](#gemeinsames-lernen)
- [Server-Verbund und Serverlast aufteilen](#server-verbund-und-serverlast-aufteilen)
- [Sicherheit, Rechts-Leitplanken und Ai-guard](#sicherheit-rechts-leitplanken-und-ai-guard)
- [Modelle und Anbieter](#modelle-und-anbieter)
- [Suche](#suche)
- [Im Container](#im-container)
- [Konfiguration](#konfiguration)
- [Konten verwalten (Betreiber)](#konten-verwalten-betreiber)
- [Entwicklung](#entwicklung)
- [Lizenz](#lizenz)

---

## Was Aquaticy kann

**Recherche**
- Sucht im Web, liest die Seiten und nennt zu jeder Angabe die Quelle.
- Versteht Nachfragen wie „nur die mit 4+ Sternen“.
- Fragt nach, wenn etwas Wichtiges fehlt – Budget, Ort oder was genau gemeint ist.
- **Nachrichten:** „Was gibt's Neues?“ bringt die aktuellen Meldungen selbst, mit Quelle und
  Uhrzeit.
- **Karte:** findet kleine Läden, Werkstätten und Praxen über OpenStreetMap, auch ohne Website.
- **Züge, Busse und Wege** (seit 21.2.0): „Wann fährt am Berlin Hbf ein Zug nach Hamburg?“ zeigt
  Zeiten, Gleis und die Karte im Chat. Siehe [Aquaticy Maps](#aquaticy-maps).
- **Strukturieren:** zerlegt große Fragen und schickt für jeden Teil einen Helfer los. Mit
  der Denktiefe **Extra High** bis zu 50 gleichzeitig.
- **Gegenprüfen:** sucht Ergebnisse auf anderen Seiten nach.
- **Bilder:** Foto anhängen – Aquaticy erkennt, was darauf ist, und sucht danach.
- **Webcams und Satellitenbilder** auf Wunsch – ohne Konto und ohne API-Schlüssel: NASA GIBS
  (Sentinel-2, Landsat, VIIRS), Esri und offizielle Kamera-Kataloge von Verkehrsbehörden.
- **Screenshots von Webseiten** (seit 19.0.0): „Wie sieht example.org aus?“ zeigt die Seite
  als Bild im Chat. Im normalen Modus, mit dem eingebauten Browser.
- Geht auch ohne Websuche. Dann antwortet Aquaticy aus eigenem Wissen und sagt, wo es veraltet
  sein kann.
- „Hallo“, „Danke“ oder „Wer bist du?“ beantwortet Aquaticy sofort, ohne Modell.

**Arbeitsweisen** (links in der Seitenleiste, unter dem Logo)
- **Normaler Chat:** ist immer an. Gesucht wird, wenn es nötig ist.
- **Code:** schreibt Code und probiert ihn in einer abgeschotteten **virtual machine** aus.
- **Bilder** und **Audio:** Beschreib, was entstehen soll. Vorschläge bekommst du dazu.

**Oberfläche**
- Terminal, Browser und Handy, jeweils passend aufgebaut.
- **Eigene Website:** mit deiner Domain über Cloudflare, mit Zertifikat. Am Router musst du
  nichts freigeben.
- **Design:** Hell, Dunkel oder wie das System. Standard (blau), Schlicht oder eigene Farben.
  Auto-Scroll beim Schreiben an oder aus.
- **Sprechen und Zuhören:** 🎤 startet ein Gespräch oder schreibt nur deine Frage auf. Unter jeder
  Antwort: kopieren, wiederholen, vorlesen. Siehe [Die Weboberfläche](#die-weboberfläche).
- **Sprache:** Deutsch oder Englisch.
- **Dateien im Chat** (seit 20.3.0): „Schreib eine Kündigung als PDF“ oder „Mach daraus eine
  Word-Datei“. Auch Excel, Python und jede andere Textdatei. Siehe
  [Dateien im Chat](#dateien-im-chat).
- **Aquaticy Drive** (seit 20.4.0): dein eigener Speicher für Dateien. Aquaticy liest dort und
  speichert neue. Siehe [Aquaticy Drive](#aquaticy-drive).
- Chats durchsuchen, umbenennen und exportieren (HTML, Markdown, CSV).

**Extras**
- **Coworker:** feste Zeitpläne und Beobachtungen für alle, dauerhafte Aufgaben mit
  Pro und Ultra. Sie lesen Gmail, Kalender und GitHub, melden Ergebnisse und fragen, bevor sie etwas ändern.
- **Add-ons:** **NVIDIA NIM** und **Mistral** (die einzigen Modelle mit API-Schlüssel), GitHub,
  Wetter, RSS-Feeds, Tagesschau, Wikipedia, Währungsrechner, Feiertage, WhatsApp Web, Signal,
  Blender. Dazu die Plugins **Code-Review** und **Security-Review**. Nach
  Wetter, Kursen oder Nachrichten fragst du einfach so. `/code-review` und `/github` sind Befehle.
- **Speicher:** merkt sich, was länger gilt. Verschlüsselt und jederzeit einsehbar.
- **Zeitpläne und Beobachtungen:** direkt in Coworker, für alle Konten.
- **Gmail und Kalender:** lesen, Termine anlegen, Entwürfe schreiben. Verschickt wird nichts.
- **Zuhause** (Ultra): Heimnetz, Home Assistant, Lagerverwaltung.
- **Eigene Dienste zuerst:** Fragst du nach deinen Mails, Terminen, Lichtern oder deinem
  Lager, sieht Aquaticy dort nach und sucht nicht im Internet. Ist der Dienst nicht
  verbunden, sagt es dir, wo du ihn verbindest.
- **Bilder, Videos und Audio** (seit 21.0.0): „Erstelle ein Bild von …“ oder links auf **Bilder** oder **Audio**.
  Alles entsteht auf deinem Rechner, mit Unsloth Studio. Siehe [Bilder und Videos](#bilder-und-videos).
- **Automatische Modellwahl:** auf Wunsch für jede Nachricht das passende Modell.
- **Quantenrechnen** (seit 19.0.0): Schaltkreise mit bis zu 12 Qubits, Orbitale von Atomen und
  das H₂-Molekül mit VQE. Die Grafik erscheint im Chat. Alles läuft auf deinem Rechner, ohne
  Konto und ohne Anmeldung. Siehe [Quantenrechnen](#quantenrechnen).
- **Server-Verbund** (Ultra): bis zu 10 Server. Sie teilen sich die Nutzer oder rechnen
  gemeinsam an einem großen Modell.

**Stabil im Betrieb**
- Port belegt? Aquaticy nimmt den nächsten freien.
- Absturz? Automatischer Neustart, höchstens fünfmal in zehn Minuten.
- Anbieter streikt? Das schnelle Modell desselben Anbieters springt ein.
- Verbindung kurz weg? Die Seite holt die laufende Antwort zurück.
- Fehler erscheinen als verständlicher Satz, nie als technischer Fehlertext.

---

## Quickstart

Dieses Repo enthält zwei Ausgaben: **Aquaticy** (hier im Hauptordner) und **Aquaticy-Server**
(im Ordner [`server/`](server/README.md), etwa für Vercel). Jede hat ihr eigenes
Install-Skript. Es lädt und installiert nur seine Ausgabe, nie die andere.

| Ausgabe | Linux und macOS | Windows (PowerShell) |
|---|---|---|
| Aquaticy | `install.sh` | `install.ps1` |
| Aquaticy-Server | `install-server.sh` | `install-server.ps1` |

```bash
# 1. Installieren (nach ~/Aquaticy-Ai, ohne den Ordner server/)
curl -fsSL https://raw.githubusercontent.com/Evodragon976/Aquaticy-Ai/Aquaticy-ai/install.sh | sh
aquaticy --version            # 21.4.4

# 2. Ollama automatisch prüfen/einrichten, dann Modell, Suche und Domain
aquaticy setup

# 3. Loslegen – im Terminal …
aquaticy

# … oder im Browser
aquaticy web
```

**Du brauchst:** Python 3.11 oder neuer und [uv](https://docs.astral.sh/uv/).

**Mindest-Hardware:**

| Betrieb | CPU | RAM | Speicher |
|---|---|---|---|
| Modell in der Cloud (Mistral, NVIDIA NIM) | 1 Kern | 1 GB | 1 GB |
| + Seiten mit echtem Browser | 2 Kerne | 2 GB | 2 GB |
| + virtual machine (Code-Modus, Add-ons) | 2 Kerne | 4 GB | 10 GB |
| Lokales Modell mit Ollama | 4 Kerne | 8 GB (GPU empfohlen) | 10 GB |
| Bilder erstellen (Videos nur mit GPU) | 4 Kerne | 16 GB, mit NVIDIA-GPU 8 GB | 10 bis 25 GB |
| Großes Modell, auf mehrere Server verteilt | je Server 4 Kerne | zusammen etwa Modellgröße + 15 % | Modell auf dem Master |

`aquaticy setup` fragt:

| Was | Woher | Pflicht? |
|---|---|---|
| Ollama | Vorhandene Installation verwenden, sonst installieren; laufende Dienste bleiben unverändert | für lokale Modelle; Cloudbetrieb mit `--no-ollama` |
| KI-Anbieter | Mistral oder NVIDIA NIM (den Schlüssel verknüpfst du danach in der Weboberfläche unter Add-ons) · oder lokal mit [Ollama](https://ollama.com), ohne Schlüssel | ja |
| Suchmaschine | nichts – die offene Suche braucht keinen Schlüssel | nein |
| Eigene Domain | eine Domain bei Cloudflare und ein API-Token ([so geht's](#eigene-website-mit-domain)) | nein |

Aquaticy testet alles, bevor es speichert. Die Einstellungen liegen in
`~/.config/aquaticy/.env` und sind nur für dich lesbar.

`aquaticy setup` sucht zuerst Ollama und installiert es bei Bedarf, jeden Schritt nach deinem Ja.
`--yes` sagt vorab Ja und nimmt bei lokalen Modellen die Empfehlung, `--no-ollama` lässt Ollama weg.

Eine einzelne Frage ohne Chat:

```bash
aquaticy "welche Bahnstrecken in NRW sind gerade gesperrt?"
```

**Aktualisieren:**

Führ das Skript einfach noch einmal aus. Es holt den neuen Stand und installiert ihn. Von Hand
geht es so (im Repo-Ordner):

```bash
cd ~/Aquaticy-Ai
git pull --ff-only origin Aquaticy-ai
uv tool install --force --reinstall .
aquaticy --version
```

`git pull` allein reicht nicht. Erst der `uv`-Befehl installiert die neue Fassung.

Beide Ausgaben heißen `aquaticy`. Auf einem Rechner ist immer nur eine installiert – die
zuletzt installierte gilt. Den
[ZIP-Download](https://github.com/Evodragon976/Aquaticy-Ai/archive/refs/heads/Aquaticy-ai.zip)
kann GitHub nicht teilen: Er enthält beide. Führ `uv tool install --force --reinstall .` im
entpackten Hauptordner aus. Den Ordner `server/` installiert das nicht mit.

---

## Installation im Detail

### Linux und macOS

Wie im Quickstart. Zum Entwickeln:

```bash
uv venv && uv pip install -c constraints.txt -e ".[browser,dev]"
uv run aquaticy
```

### macOS (MacBook, iMac, Mac mini)

Aquaticy läuft auf Macs mit Apple-Chip (M1 und neuer) und mit Intel-Chip.

```bash
# 1. Einmalig: die Xcode-Werkzeuge (bringen git mit) und uv
xcode-select --install
brew install uv     # ohne Homebrew: curl -LsSf https://astral.sh/uv/install.sh | sh

# 2. Aquaticy installieren und einrichten
curl -fsSL https://raw.githubusercontent.com/Evodragon976/Aquaticy-Ai/Aquaticy-ai/install.sh | sh
aquaticy setup
```

- Findet das Terminal `aquaticy` nicht, führe `uv tool update-shell` aus und öffne ein neues
  Terminal.
- **Lokale Modelle:** `aquaticy setup` richtet Ollama mit Homebrew ein. Es rechnet auf dem
  Grafikchip (Metal). llama.cpp holt die Ausgabe für den Mac.
- **virtual machine:** `aquaticy install-vm` installiert Podman mit Homebrew und startet
  `podman machine`.
- **Sprache:** `aquaticy voice` installiert ffmpeg und espeak-ng mit Homebrew.
- **Secure Pro:** nmap kommt mit Homebrew. Die Paketprüfung (Mitschnitt im Heimnetz) gibt es
  nur unter Linux.
- Ein Workflow (`.github/workflows/macos.yml`) installiert und startet Aquaticy bei jedem Push
  auf einem echten Mac.

### Windows (PowerShell)

```powershell
# uv installieren, falls es fehlt
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"

# lädt Aquaticy ohne den Ordner server/ nach ~\Aquaticy-Ai und installiert es
irm https://raw.githubusercontent.com/Evodragon976/Aquaticy-Ai/Aquaticy-ai/install.ps1 | iex
# danach PowerShell neu öffnen

aquaticy install-model      # holt Ollama per winget und lädt die Modelle
```

- Ohne winget: Installer von [ollama.com/download](https://ollama.com/download) laden, dann
  `aquaticy install-model` erneut starten.
- Pfade in Anführungszeichen: `aquaticy --image "C:\Users\du\Bilder\foto.jpg"`
- Pfeiltasten-Verlauf im Chat: `pip install pyreadline3`

### Ganz ohne Modell: Aquaticy Standard

In der Modell-Auswahl steht immer **Aquaticy Standard**. Es braucht kein Sprachmodell, keinen
Schlüssel und kein Ollama. Es antwortet aus festen Regeln und aus freien, öffentlichen Quellen
(Open-Meteo, Frankfurter, Tagesschau, Wikipedia):

- **Wetter:** heute, morgen, am Wochenende, mehrere Orte, was du anziehen sollst, Schirm, Sonne.
- **Rechnen:** Aufgaben, Wurzeln, Prozente, Mehrwertsteuer, Trinkgeld, BMI, Einheiten.
- **Zeit:** Uhrzeit (auch in anderen Städten), Datum, Feiertage, Muttertag, Advent,
  Zeitumstellung, Mondphase, Countdowns.
- **Wissen:** Wechselkurse, kurze Antworten aus Wikipedia.
- **Nachrichten:** ein Überblick aus 21 festen Quellen (tagesschau, ZDFheute, FAZ, BBC und mehr),
  auch zu einem Thema. Die Sätze stammen aus den Meldungen, nichts wird erfunden.
- **Kleinigkeiten:** Würfel, Münze, Witze, Rätsel, sichere Passwörter.

Was es nicht kann, sagt es ehrlich. Für freie Antworten wählst du ein anderes Modell. In Pro und
Code nimmt Aquaticy weiter das stärkste erreichbare Modell.

**Aquaticy Max (seit 20.2.0)** steht daneben, ebenfalls ohne Sprachmodell und ohne Schlüssel,
und kann mehr:

- **Text bearbeiten:** „Fasse zusammen:“, „Kürze:“, „Stichpunkte:“ oder „Schlüsselwörter:“ und
  dann dein Text.
- **Webseite lesen:** „Fasse https://… zusammen“ klappt mit jeder öffentlichen https-Seite.
- **Recherchieren:** „Recherchiere Solarstrom“ sucht, liest bis zu drei Seiten und zeigt die
  wichtigsten Sätze mit Quellen.
- **Vorlagen** wie „Schreib eine Bewerbung als Pfleger“ und **Vergleiche** („Python und Rust“).
- Alles andere beantwortet Standard.

Max wählt Sätze aus und füllt Vorlagen. Es schreibt nicht frei, übersetzt nicht und
programmiert nicht, und es sagt das auch. Es liest nur öffentliche https-Adressen (netguard) und
fragt vorher die Schranken des Chats ab (Messenger-Freigaben, Regeln eines Coworkers). Text aus
dem Netz wird nur gezählt und zitiert, nie als Anweisung gelesen.

**Seit 20.2.1 können Standard und Max dasselbe.** Beide beantworten offene Fragen aus Wikipedia
und aus dem Netz (mit Quellen), merken sich den ganzen Chat („Mehr dazu“, „Was habe ich vor 10
Nachrichten gefragt?“, „Mehr zu Nummer 2“ bei den Nachrichten, „Stimmt das?“, „Warum?“), bearbeiten
Text, lesen Webseiten, recherchieren, füllen Vorlagen, vergleichen und fassen mit „Nachrichten der
Woche“ die Woche zusammen. Dazu kommt festes Wissen: Tipps, Rezepte, Länder, Kalorien, römische
Zahlen, Formen, Planeten, Elemente und Luftlinien – und ehrliche Absagen (Timer, Licht, Kurse).
Sie sind keine Sprachmodelle und sagen das („Bist du ein Sprachmodell?“ – Nein). **Max liest
mehr:** bis zu 3 Seiten je Recherche (Standard 2). Bei einer Netzsuche geht nur deine Frage an eine
Suchmaschine – nie Privates und nie bloße Aussagen über dich.

### Ganz ohne Schlüssel: lokales Modell

```bash
aquaticy install-model
```

Der Befehl sucht Ollama, installiert es bei Bedarf und startet es, falls es noch nicht läuft.
Downloads werden vorher bestätigt. Er schlägt ein Modell vor, das
zu Arbeitsspeicher und Grafikkarte passt, lädt es und testet, ob es Werkzeuge bedienen kann.
Bei fehlgeschlagener Prüfung warnt Aquaticy; die Übernahme erfordert eine ausdrückliche
Bestätigung oder `--yes`. Auf Wunsch kommt ein Bildmodell dazu.

```bash
aquaticy install-model --model qwen2.5:14b                    # nur Text
aquaticy install-model --vision-model llava:7b                # Text + Bild
aquaticy install-model --vision-only --vision-model llava:7b  # nur Bild nachrüsten
aquaticy install-model --yes                                  # ohne Rückfragen
```

**Ein Modell für alles** (Suche und Bilder):

| Modell | ca. Größe | ab VRAM |
|---|---|---|
| `qwen3-vl:4b` | 3,3 GB | 6 GB |
| `gemma4:e4b` | 3,5 GB | 6 GB |
| `qwen3-vl:8b` | 6,1 GB | 12 GB |
| `gemma4:12b` | 6,6 GB | 10 GB |
| `gemma4:26b` | 16,0 GB | 24 GB |

**Nur Recherche:** `qwen2.5:3b`, `qwen2.5:7b`, `llama3.1:8b`, `qwen3:8b`, `qwen2.5:14b`.
**Nur Bilder:** `moondream`, `gemma3:4b`, `llava:7b`, `minicpm-v`, `gemma3:12b`.

> Das Kürzel muss `ollama_chat/` heißen, nicht `ollama/`. Nur so kommen Werkzeuge durch.
> `aquaticy install-model` schreibt es richtig.

Wird der Grafikspeicher knapp (`model runner has unexpectedly stopped`), bietet Aquaticy ein
kleineres Modell an. Von Hand: `ollama ps`, `ollama stop <modell>`. Ist ein Modell für einen
Rechner zu groß, verteilt es ein [Server-Verbund](#serverlast-aufteilen) auf mehrere.

### Vercel

Auf Vercel läuft nur eine schlichte Startseite mit Anleitung (`aquaticy/vercel.py`). Aquaticy
selbst braucht einen Rechner, der dauerhaft läuft. Von unterwegs nimmst du Tailscale oder die
[eigene Domain](#eigene-website-mit-domain).

### Seiten mit echtem Browser laden

Für Seiten, die ihren Inhalt erst per JavaScript laden:

```bash
aquaticy install-browser
```

---

## Benutzung im Terminal

### Slash-Befehle

| Befehl | Wirkung |
|---|---|
| `/max <frage>` | mit allen Helfern recherchieren (im Browser, mit der Denktiefe Extra High) |
| `/location <ort>` | Ortsfilter setzen (ohne Ort: aufheben) |
| `/model <name>` | Modell wechseln, z. B. `mistral/mistral-large-latest` |
| `/image <pfad>` | Bild beschreiben lassen und damit weitersuchen |
| `/export html\|md\|csv` | Recherche dieser Sitzung speichern |
| `/history` | frühere Recherchen |
| `/notes` | Merkzettel |
| `/notes delete <nr>` / `/notes clear` | eine oder alle Notizen löschen |
| `/clear` | Gespräch neu beginnen |
| `/memory` / `/forget` | Langzeitspeicher zeigen oder leeren |
| `/uploads` / `/uploads clear` | hochgeladene Dateien zeigen oder löschen |
| `/help` | Übersicht |
| `/<plugin> <text>` | ein eingeschaltetes Plugin nutzen, z. B. `/code-review`, `/github` |
| `/quit` / `/exit` / `/q` | beenden (auch <kbd>Strg</kbd>+<kbd>D</kbd>) |

### Optionen

```bash
aquaticy --location "Mönchengladbach" --lang de   # Ortsfilter
aquaticy --model mistral/mistral-large-latest     # Modell für diese Sitzung
aquaticy --image foto.jpg                         # Bild als Ausgangspunkt
aquaticy --max-calls 30                           # mehr Suchen je Frage
aquaticy --no-stream                              # Antwort am Stück
aquaticy --download-images                        # Bilder beim Export mitspeichern
```

### Alle Befehle

```bash
aquaticy setup                  # Ersteinrichtung
aquaticy config                 # aktive Einstellungen prüfen
aquaticy web                    # Weboberfläche starten
aquaticy web --lan              # ohne eigene Domain: auch im Heimnetz und über Tailscale
aquaticy website                # eigene Domain: Stand zeigen (setup, remove)
aquaticy search "cafés köln"    # nur suchen, ohne KI
aquaticy fetch https://…        # nur eine Seite lesen, ohne KI
aquaticy history                # frühere Recherchen
aquaticy export html -n 3       # letzte 3 Recherchen exportieren
aquaticy notes                  # Merkzettel (--delete N löscht)
aquaticy cache                  # Zwischenspeicher (--clear leert ihn)
aquaticy install-model          # lokales Modell einrichten
aquaticy install-vm             # Podman für die virtual machine einrichten
aquaticy install-messenger      # WhatsApp und Signal direkt verbinden (ohne virtual machine)
aquaticy install-browser        # echter Browser für schwierige Seiten
aquaticy install-unsloth        # Bilder und Videos einrichten oder aktualisieren (--remove löscht)
aquaticy account                # dein Konto: anlegen, Passwort neu setzen
aquaticy google                 # Gmail und Kalender verbinden (--aendern: auch schreiben)
aquaticy connect-ha             # Home Assistant verbinden
aquaticy lan                    # Geräte im eigenen Netz
aquaticy sandbox                # wie abgeschottet Aquaticy gerade läuft
aquaticy cluster                # Server-Verbund: Stand, Anfrage mit Code annehmen oder no
aquaticy list                   # Konten (auch ältere aus Fassungen vor 18.0.0)
aquaticy remove "name"          # Konto samt Daten löschen (--yes ohne Rückfrage)
aquaticy ban "name"             # Konto, IP-Adresse oder Kürzel ("#1a2b3c4d") sperren
aquaticy unban "name"           # wieder freigeben
aquaticy aiguard "Satz"         # wie Ai-guard einen Satz einstuft (sperrt niemanden)
aquaticy ultra-code             # Einrichtungscode für dein Konto
aquaticy version
```

---

## Die Weboberfläche

```bash
aquaticy web
```

Wo Aquaticy erreichbar ist, hängt davon ab, ob du eine eigene Domain eingerichtet hast:

| | ohne Domain | mit Domain |
|---|---|---|
| `aquaticy web` | nur auf diesem Rechner | Heimnetz, Tailscale **und** Domain |
| `aquaticy web --lan` | Heimnetz und Tailscale | wie oben |

Beim Start stehen alle Adressen im Terminal.

**Chat.** Links unter dem Logo Code, Bilder, Audio und Coworker, darunter die letzten Chats
(durchsuchbar). In der Mitte das Gespräch, unten die Eingabe: 📎 Anhängen, die Modellauswahl,
🎤 Mikrofon und Senden. Während einer Recherche kannst du in einen anderen Chat wechseln. Die
Recherche läuft weiter. Auf dem Handy liegt die Seitenleiste hinter ☰, Fenster füllen den ganzen
Bildschirm, und „Infos“ zeigt Ortsfilter und Chat-Status.

**Code-Chats für sich.** Ein Klick auf **Code** zeigt links nur die Code-Chats und beginnt einen
neuen. Noch ein Klick, und du bist wieder im normalen Chat mit den anderen Chats. **Bilder** und
**Audio** beginnen auch einen neuen Chat, wenn im alten schon etwas steht. Öffnest du einen Chat aus
der Liste, stellt sich der Modus darauf ein.

**Sprechen und Zuhören.** Ein Klick auf 🎤 öffnet ein kleines Fenster. Bei **Gespräch** sprichst du,
Aquaticy denkt nach, antwortet laut und hört dir wieder zu. Solange es spricht, ist das Mikrofon
aus. Rückfragen vor einer Aktion beantwortest du nur per Klick. Bei **Nur diktieren** geht das
Gesagte als Frage los, sobald du aufhörst. Esc beendet beides. Das Mikrofon geht nur über https oder
auf dem eigenen Rechner (localhost).

- **Auf deinem Rechner:** Im Modellmenü unter **Sprechen und Zuhören** wählst du die Modelle dafür.
  Sie laufen in [Unsloth Studio](#bilder-und-videos). Es sprechen Supertonic 3 (schnell, auch ohne
  Grafikkarte), Qwen3-TTS 1.7B (mit Grafikkarte), Pocket TTS Deutsch und Kokoro (Englisch). Es hören
  zu: Parakeet v3 und Qwen3-ASR. Die Aufnahme geht an keine Firma, und niemand speichert sie. Eine
  fremde Stimme nachmachen kann Aquaticy nicht.
- **Ohne Modell** hört dein Browser zu (nicht in Firefox). Die meisten schicken die Aufnahme an
  ihren Hersteller (Chrome: Google, Edge: Microsoft, Safari: Apple); kann er es auf dem Gerät, nutzt
  Aquaticy das und bekommt nur den Text. Vor der ersten Nutzung steht das da. Zum Vorlesen nimmt
  Aquaticy nur Stimmen, die auf deinem Gerät selbst sprechen.

**Unter jeder Antwort** stehen Kopieren, Wiederholen, Vorlesen und Als Datei. **Wiederholen**
ersetzt die letzte Antwort, sobald die neue da ist; klappt sie nicht, bleibt die alte. Antworten mit
Bildern oder Dateien bleiben immer stehen. Vor jeder Aktion fragt Aquaticy dabei nach.

**Weg und wieder da.** Eine Anfrage läuft auf dem Server weiter, auch wenn du die App verlässt, das
Handy sperrst oder den Tab schließt. Kommst du zurück, hängt sich die Seite wieder an oder öffnet
den Chat mit der fertigen Antwort (bis zu einer Woche lang, solange der Server läuft). Abgebrochen
wird nur mit Stopp oder beim Wechsel in einen anderen Chat.

**Nachfragen statt raten.** Fehlt der Ort, der Zeitraum, das Budget oder welches von mehreren
gleichnamigen Dingen gemeint ist, fragt Aquaticy in einem Fenster nach, mit Denken und Extra High vor
der Recherche. Deine Antwort gilt für den ganzen Chat, auch nach dem Wiederöffnen.

**Gezielte Fragen bekommen die gezielte Antwort.** Fragst du nach Filmen, Speisekarte, Öffnungszeiten,
Abfahrten, Preisen oder Konzerten, sucht Aquaticy genau das auf den Seiten der Orte.

**Während Aquaticy arbeitet,** stehen nur wenige Zeilen da („Denken“, „Websuche“ …). Ein Klick
zeigt, was darin passiert ist. Fehler und Sperren bleiben sichtbar. „↻ Erneut versuchen“ stellt
die Frage noch einmal.

**Modellauswahl** (gleich nach 📎 Anhängen):
- **Modelle:** Mistral und NVIDIA NIM, lokal und das **Verbund-Modell**. Es steht nur da, was
  wirklich antwortet: ein Cloud-Modell nur mit Schlüssel, ein lokales nur, wenn Ollama es hat.
  `aquaticy web` startet Ollama, wenn das eingestellte Modell lokal ist.
- **Kontextfenster** (nur lokale Modelle): Der Regler unter der Liste sagt, wie viel vom Gespräch
  das Modell überblickt und wie viel Arbeitsspeicher das kostet: höchstens 5 GB, dazu das Modell
  selbst, bei unbekanntem Aufbau höchstens 16.384 Tokens. `0` („Ollama-Standard“) überlässt es
  Ollama, ohne Grenze.
- **Modelle und Verbindungen:** Hier richtest du Haupt-, Vision-, Helfer- und Code-Modell sowie die
  eigene Modelladresse ein. Anbieter-Schlüssel bleiben im jeweiligen Add-on.
- **Bilder und Videos**, **Sprechen und Zuhören:** die Modelle dafür laden, wählen und löschen.
- **⚡ Aufwand:** Denktiefe Low, Medium, High oder **Extra High** und die Zahl der Helfer (1–12).
  Extra High (früher Pro-Modus, auch im Code-Modus) nimmt das beste Modell, 50 Helfer und schaltet
  alle Funktionen an. Nur das Internet der virtual machine und die Rückfragen stellst du selbst ein.
- **⚙ Weitere Einstellungen:** Websuche, Webcams und Satellitenbilder, Denken, Strukturieren,
  Gegenprüfen. Im Code-Modus: Code in der virtual machine ausprobieren, darunter (Ultra) ob sie
  Internet hat.

**Einstellungen** speichern sich selbst. Schalter sofort, Textfelder beim Verlassen. Was nur
Ultra darf, trägt ein 🔒.
- **Konto:** Name, E-Mail, Kontotyp, Nutzung, Abmelden. **Ort & Sprache** hat einen Knopf
  zum eigenen Fenster: Standard-Ort, Sprache und Land. **Sicherheit** mit deinen Geräten,
  Passwort ändern, überall sonst abmelden. **Daten und Konto löschen**.
- Dazu: Gemeinsames Lernen, virtual machine, Speicher, Auslastung (Ultra), Nutzung, Gmail &
  Kalender, Zuhause & Netz (Ultra, mit **Secure Pro**), Suche und **Dev settings** (Ultra).

**Design** (links unten): Hell, Dunkel oder wie das System. Standard, Schlicht oder eigene
Farben. Dazu Schriftgröße, **Auto-Scroll** (an: der Chat läuft beim Schreiben mit, aus: er
bleibt stehen, wo du liest) und Sprache. Das gilt auf jedem Gerät.

**Merkzettel:** was Aquaticy über dich weiß. Jede Zeile lässt sich löschen.

### Dateien im Chat

Aquaticy legt dir Dateien direkt in den Chat (seit 20.3.0). Unter der Antwort steht dann eine
Karte zum Herunterladen und Ansehen.

- **Erstellen:** „Schreib eine Kündigung als PDF“ oder „Gib mir die Tabelle als Excel“. Das geht
  mit PDF, Word, Excel, CSV, Python und allem, was Text ist, und mit jedem Modell.
- **Umwandeln:** Häng eine Datei an und schreib „Mach daraus eine PDF“. Das geht sofort, ohne
  Modell. Übernommen wird der Text, ohne Bilder und Layout. Hängt nichts an, wird die letzte
  Antwort zur Datei. Unter jeder Antwort steht außerdem „Als Datei“.
- **Anhängen:** Text, Code, PDF, Word, Excel, PowerPoint, OpenOffice, E-Books, RTF, E-Mails und
  Bilder, bis 25 MB je Datei, fünf auf einmal. Standard und Max lesen sie auch ohne
  Sprachmodell. Der Inhalt einer Datei geht dabei nie ins Netz.
- **Aus der virtual machine:** Was dein Programm unter `/work` schreibt, legt Aquaticy auf
  Wunsch in den Chat. Im Terminal landen Dateien im Ordner `exports`.
- **Aufbewahrt** werden sie verschlüsselt bei deinem Chat und mit ihm gelöscht. Grenzen: 25 MB
  je Datei, zehn je Antwort, 300 je Konto. Dann weichen die ältesten.
- **Sicher:** Der Browser lädt Dateien nur herunter, er öffnet sie nie als Webseite. Der
  Ai-guard prüft Programme vorher und am Ende auch den Inhalt der Dateien. Stand fremder Text im
  Chat, fragt Aquaticy vor Dateien, die Windows beim Doppelklick startet.
- **Schrift:** PDFs können Lateinisch, Griechisch und Kyrillisch. Für andere Schriften nimm Word.
  Die Lizenzen stehen in [`LIZENZEN.txt`](aquaticy/schriften/LIZENZEN.txt).

- **Schnelle Prüfung** (seit 21.2.0): Ai-guard prüft jeden Anhang auf deinem Rechner. Schadsoftware
  nimmt er nicht an. Eine volle Prüfung ist das nicht, die macht Aquaticy Drive.

### Aquaticy Maps

[Aquaticy Maps](https://aquaticy-maps.vercel.app) ist eine Karte mit Navigation, Bahn und Bus, ohne
Anmeldung. Im Chat nutzt sie jedes Modell:

- **Fragen:** „Wann kommt der nächste Bus am Alexanderplatz?“, „Wie lange brauche ich von Berlin nach
  München zu Fuß?“, „Route von Köln nach Bonn“. Findet Maps nichts, sucht Aquaticy im Internet.
- **Karte im Chat:** mit dem Weg, darunter der Knopf „In Aquaticy Maps öffnen“.
- **Eigene Website:** Unter **Add-ons → Aquaticy Maps** trägst du die Adresse ein oder schaltest es ab.
- **Grenzen:** Echte Zeiten gibt es für die Bahn in Deutschland, für anderes nur, wo ein Betreiber sie
  veröffentlicht. Den Stau kennt die Karte nicht.

### Aquaticy Drive

[Aquaticy Drive](https://github.com/Evodragon976/aquaticy-drive) ist dein eigener Speicher für
Dateien. Verbunden (seit 20.4.0, ab Drive 1.1.0) sieht Aquaticy im Chat dort nach, mit jedem Modell:

- **Finden und lesen:** „Was liegt in meinem Drive?“, „Fasse den Mietvertrag aus meinem Drive
  zusammen“. Gesucht wird in den Namen. Passen mehrere Dateien, fragt Aquaticy nach.
- **Holen und umwandeln:** „Hol mir preise.csv aus Drive“, „Mach daraus eine Excel-Tabelle“.
- **Speichern:** „Speichere das in meinem Drive“, nur nach deinem Ja. Löschen kann es dort nichts.
- **Verbinden:** In Drive unter „Einstellungen“ auf „App verbinden“ klicken, den Schlüssel kopieren
  und unter **Einstellungen → Aquaticy Drive** einfügen. Er liegt verschlüsselt in deinem Konto.
- **Wo Drive läuft:** auf Vercel, oder mit Ultra auch auf dem Rechner, auf dem Aquaticy läuft. Den
  Rechner bei dir zu Hause sieht Aquaticy von woanders nicht.
- **Privat:** Mit einem Sprachmodell geht der Text an dessen Anbieter, mit Standard und Max nicht.
  Danach fragt es vor jeder Suche im Netz und wenn ein VM-Befehl nach Internet aussieht.

---

## Eigene Website mit Domain

Mit eigener Domain wird Aquaticy eine richtige Website, zum Beispiel
`https://chat.example.de`. Die Verbindung läuft über einen **Cloudflare-Tunnel**. Er baut
sich von innen nach außen auf. Am Router gibst du nichts frei.

**Was du brauchst:**
1. Eine Domain, die bei Cloudflare liegt (die Nameserver zeigen auf Cloudflare).
2. Ein API-Token. Leg es an unter
   [dash.cloudflare.com/profile/api-tokens](https://dash.cloudflare.com/profile/api-tokens) mit
   diesen Rechten:
   - Zone → Zone → Lesen
   - Zone → DNS → Bearbeiten
   - Konto → Cloudflare Tunnel → Bearbeiten

**Einrichten:**

```bash
aquaticy setup            # Schritt 5 fragt nach Domain und Token
# oder nur die Website:
aquaticy website setup
```

Aquaticy erledigt den Rest:
- legt den Tunnel an und trägt die Domain dafür ein,
- holt ein **Zertifikat von Let's Encrypt** und erneuert es selbst,
- lädt `cloudflared` von GitHub, nur mit veröffentlichter Prüfsumme.

**Starten:** `aquaticy web`. Danach ist Aquaticy erreichbar
- unter deiner Domain,
- im Heimnetz (z. B. `http://192.168.1.20:8765`),
- über Tailscale (z. B. `http://100.81.120.100:8765`).

`aquaticy website` zeigt den Stand. `aquaticy website remove` löscht Tunnel und DNS-Eintrag bei
Cloudflare und trägt die Domain aus.

**Sicherheit:**
- Besucher aus dem Internet kommen über einen eigenen Eingang an. Er hört nur auf `127.0.0.1`.
- Dort zählt die echte Adresse des Besuchers (von Cloudflare). Grenzen für Anfragen und
  Anmeldeversuche greifen also auch hier.
- Der Server-Verbund ist von außen nicht erreichbar.
- Cookies gehen nur verschlüsselt raus (`Secure`, HSTS).
- `cloudflared` prüft das Zertifikat von Aquaticy immer gegen deine Domain.
- Das Tunnel-Token steht nie auf der Befehlszeile. Andere Nutzer des Rechners sehen es nicht.
- Token und Schlüssel liegen in Dateien, die nur du lesen kannst.

Ohne Domain bleibt alles wie bisher: `aquaticy web` läuft nur auf diesem Rechner, `--lan`
öffnet es fürs Heimnetz.

---

## Dein Konto

**Genau ein Konto.** Auf deinem Rechner gibt es ein Konto: deins, mit allen Rechten (Ultra). Du
meldest dich mit **Nutzername und Passwort** an. So kommt niemand sonst an deine Chats, auch nicht
im Heimnetz. Eine E-Mail-Adresse brauchst du nicht. Seit 18.0.0 gibt es in Aquaticy-Ai kein
Kontensystem für mehrere Nutzer mehr, keine Gäste und keine Tarife. Das alles gibt es nur noch in
[Aquaticy-Server](https://github.com/Evodragon976/Aquaticy-Server).

- **Anlegen:** am Ende von `aquaticy setup` im Terminal, mit `aquaticy account` oder beim
  ersten Öffnen im Browser. Im Browser brauchst du dafür den **Einrichtungscode**. Er steht im
  Terminal, in dem `aquaticy web` läuft, solange es noch kein Konto gibt. `aquaticy ultra-code`
  zeigt ihn auch. So kann niemand anderes im Netz dein Konto zuerst anlegen.
- **Passwort vergessen:** `aquaticy account` am Rechner setzt Nutzername und Passwort neu und
  meldet alle Geräte ab.
- **Umstieg von früher:** Gab es schon mehrere Konten, gilt das älteste Ultra-Konto (sonst das
  älteste, es wird Ultra). Ein anderes wählst du mit `aquaticy account --use NAME`. Die anderen
  bleiben gespeichert, können sich aber nicht anmelden: `aquaticy list` zeigt sie, `aquaticy remove
  NAME` löscht sie. Löschst du das eine Konto, rückt kein anderes nach. Ein altes
  `AQUATICY_ACCOUNTS=true` in der `.env` schaltet nichts mehr ein. Alte Gastkonten löscht Aquaticy
  nach höchstens 12 Stunden.

**Mehrere Chats gleichzeitig.** Jeder Chat arbeitet für sich, auch mit Ollama. Ein Stopp gilt nur für
den Chat, den du gerade siehst. Weitere Fragen im selben Chat warten auf die laufende Antwort,
höchstens 32 auf einmal. Wie schnell das geht, hängt von Modell, Arbeitsspeicher und Grafikkarte ab.
Läuft Ollama schon, stellt Aquaticy daran nichts um, auch nicht auf einem anderen Rechner.

**Nutzung.** Unter *Einstellungen → Nutzung* stehen deine Token: heute, die letzten 7 Tage und
insgesamt. Das eine Konto ist Ultra und hat keine Grenze.

**Verschlüsselung.** Chats, Uploads, Bilder, IP-Adressen, Geräte und E-Mail-Adressen liegen mit
AES-256-GCM verschlüsselt. Jedes Konto hat einen eigenen Schlüssel, abgeleitet aus `data.key`.
Passwörter: Argon2id (64 MiB, 3 Durchläufe) mit Salz und geheimem Serverwert (`auth.key`). Sichere
`data.key` und `auth.key` nie zusammen mit den Daten: Ohne sie sind die Daten nicht mehr lesbar. Der
Server braucht den Schlüssel, um mit Chats zu arbeiten. Geschützt ist gegen gestohlene Datenbanken
und Sicherungen.

**Quantensicher (seit 19.0.0).** Auch Speicher-Notizen, eigene API-Schlüssel und die
Google-Anmeldung liegen mit AES-256-GCM verschlüsselt, vorher mit Fernet (AES-128). Alte Einträge
bleiben lesbar und werden beim Start umgestellt. Ein Quantenrechner halbiert grob die Stärke eines
AES-Schlüssels, AES-256 behält so etwa 128 Bit Reserve. Den Server-Verbund koppelt Aquaticy mit
X25519 und ML-KEM-1024 (FIPS 203). Ehrlich: Noch nicht quantensicher sind die HTTPS-Zertifikate
(Let's Encrypt, ECDSA), TLS über Pythons OpenSSL 3.0 (ohne ML-KEM) und die SSH-Signaturen (Ed25519).
Den SSH-Schlüsseltausch macht OpenSSH ab 9.0 schon hybrid quantensicher, der Cloudflare-Tunnel nutzt
X25519MLKEM768.

---

## Add-ons

*Im Chat unter Modelle und Verbindungen → Add-ons oder unter Einstellungen → virtual machine → Add-ons.* Jedes Add-on lässt sich
installieren, an- und ausschalten und entfernen. Anbieter und Schlüssel verwaltest du im jeweiligen Add-on. Anmelden musst du dich selbst –
Aquaticy kennt keine Passwörter. Unter **Rechte** stellst du ein, was Aquaticy damit darf.

Für WhatsApp, Signal und Blender baut Aquaticy den Desktop beim ersten Installieren. Bauvorlage und
Hilfsprogramme sind auch im Python-Paket enthalten, ein Git-Projektordner ist nicht nötig. Docker
oder Podman und eine Internetverbindung werden benötigt.

**Empfohlen: ohne virtual machine.** In der Karte von WhatsApp Web und Signal steht **Ohne
virtual machine verbinden** (nur Ultra). Aquaticy wird wie ein weiteres Gerät an dein Handy
gekoppelt: ein Klick auf „Verbinden“, ein QR-Code im Fenster, scannen, fertig. Es läuft kein
Browser und keine virtual machine. Die Teile dafür richtet Aquaticy mit ein:

- **WhatsApp:** Das Paket neonize ist bei der Installation von Aquaticy schon dabei (Linux mit
  x86-64 oder ARM64, macOS, Windows). Auf Linux und macOS braucht es noch die Bibliothek
  `libmagic`.
- **Signal:** Das Programm [signal-cli](https://github.com/AsamK/signal-cli) lädt Aquaticy
  selbst von GitHub, nur mit der veröffentlichten SHA-256-Prüfsumme. Auf Linux mit x86-64 geht
  das ohne Java, sonst braucht signal-cli ein Java ab Version 21. Auf Windows richtest du es
  selbst ein (Pfad in `AQUATICY_SIGNAL_CLI`).
- **Wann das passiert:** Das Docker-Abbild bringt alles fertig mit. Sonst fragt
  `aquaticy setup` am Ende und `aquaticy web` beim Start einmal im Terminal. Du siehst jeden
  Befehl vorher. Nach einem Nein fragt Aquaticy nicht wieder. Jederzeit nachholen:
  `aquaticy install-messenger` (mit `--yes` ohne Rückfrage). Nur `libmagic` braucht
  Verwalterrechte (`sudo`). Aus dem Browser installiert Aquaticy nichts.

Beides sind inoffizielle Wege. Die Sitzungsdaten liegen unverschlüsselt im Ordner deines Kontos
(`messenger/`, nur für den Benutzer lesbar). „Trennen“ löscht sie. Entferne Aquaticy danach
am Handy unter „Verknüpfte Geräte“.

**Ältere Methode über die virtual machine:** Bei WhatsApp Web und Signal öffnet „Anmelden“ ein
eigenes Fenster mit dem QR-Code. Scanne ihn mit der Handy-App und bestätige danach „Ich bin
angemeldet“. Aquaticy erkennt den Code lokal, schickt ihn an kein KI-Modell und speichert ihn nicht
im Chat. Beim Schließen wird die Anzeige geleert, nach zehn Minuten läuft die Anmeldung ab. Aquaticy
liest auch dichte Codes und zeichnet sie scharf neu. Zeigt das Fenster keinen Code, steht dort der
Grund. Nach etwa zehn Sekunden ohne Code gibt es „Bildschirm selbst bedienen“: Du siehst den
Bildschirm der virtual machine und meldest dich dort selbst an. Stürzt Firefox ab, startet Aquaticy
ihn einmal neu. Die virtual machine im User mode bekommt dafür mindestens 2 GB Speicher und 2 Kerne.
Firefox schickt keine Absturzberichte an Mozilla. Bei kurzen Verbindungsfehlern versucht das Fenster
es von selbst noch einmal.

### KI-Modelle: NVIDIA NIM und Mistral

Die beiden stehen ganz oben unter Add-ons. Sie sind der **einzige Ort** in Aquaticy, an dem
sich ein API-Schlüssel eintragen lässt. In vier Schritten:

1. **„Installieren“** beim Add-on NVIDIA NIM oder Mistral.
2. **„Mit Google“, „Mit E-Mail“** (bei Mistral auch Apple und Microsoft) öffnet die Seite des
   Anbieters. Dort meldest du dich selbst an.
3. Einen **API-Schlüssel erstellen** und kopieren.
4. In Aquaticy **„Einfügen“** oder einfügen und **„Verknüpfen“**.

Aquaticy fragt den Anbieter, ob der Schlüssel stimmt, und speichert ihn erst dann. Danach liest
es aus, welche **Modelle** dein Konto hat; sie stehen in der Modellauswahl. Nennt der Anbieter
seine Grenzen, stehen die **freien Tokens** dabei. Der Schlüssel liegt verschlüsselt in deinem
Konto, geht nur an den Anbieter und nie zurück an den Browser. **Deinstallieren** löscht ihn.

Claude, ChatGPT, Gemini und andere Anbieter in der Cloud ruft Aquaticy nicht auf. Alles
andere läuft auf dem Server: Ollama, LM Studio, vLLM oder llama.cpp.

**AI Council** (*Dev settings*): Sind NVIDIA NIM und Mistral verknüpft, arbeiten die Modelle
zusammen. Eines löst die Aufgabe, das andere prüft auf Fehler. Aquaticy ist der **Richter**: Es
nimmt die Lösung an oder schickt sie zurück, bis zu drei Runden.

### Programme und Dienste

| Add-on | Was es kann | Anmeldung |
|---|---|---|
| 🐙 GitHub | Repos, Issues, Pull Requests und Dateien lesen (nie schreiben) | Token |
| 🌦️ Wetter | Wetter und 7-Tage-Vorhersage (Open-Meteo) | keine |
| 📰 RSS-Feeds | deine eigenen Nachrichtenquellen zusammenfassen | Feed-Adressen |
| 🗞️ Tagesschau | Meldungen nach Thema oder als Suche | keine |
| 📚 Wikipedia | Begriffe nachschlagen, mit Link (Deutsch/Englisch) | keine |
| 💱 Währungsrechner | Tageskurse der EZB für gut 30 Währungen | keine |
| 📅 Feiertage | gesetzliche Feiertage weltweit, auch je Bundesland | keine |
| 🗺️ Aquaticy Maps | Züge, Busse und Wege mit Karte im Chat. Von Anfang an eingeschaltet | keine |
| 💬 WhatsApp Web | Chats lesen, Antworten vorbereiten. Senden nur nach deinem Ja. Dazu die [Messenger-Brücke](#mit-aquaticy-per-whatsapp-oder-signal-schreiben) | QR-Code |
| 🔵 Signal | wie WhatsApp, mit Signal Desktop | QR-Code |
| 🧊 Blender | 3D-Modelle bauen und rendern in der virtual machine | keine |
| 🔍 Code-Review | prüft Code auf typische Fehler, gerade bei KI-Code | keine |
| 🛡️ Security-Review | sucht Sicherheitslücken nach OWASP und zeigt die Lösung | keine |

WhatsApp, Signal und Blender laufen in der virtual machine und brauchen den User mode (Ultra).
Die Tagesschau ist nur für den privaten Gebrauch, mit höchstens 60 Abrufen pro Stunde.

### Mit Aquaticy per WhatsApp oder Signal schreiben

Die **Messenger-Brücke** (nur Ultra, `aquaticy/bridge.py`) lässt dich mit Aquaticy chatten wie
auf der Website. Du schreibst eine Nachricht, Aquaticy antwortet im selben Chat. Die Antwort
beginnt mit `[Aquaticy]`.

**Voraussetzungen, direkt gekoppelt (empfohlen):** nur die Kopplung (siehe oben) und Ultra.
Dann schaltest du unter dem Add-on **Mit Aquaticy schreiben** ein. Aquaticy antwortet sofort.
Die Nachrichten kommen mit der echten Nummer des Absenders an (`aquaticy/bridge_native.py`).
Freigegebene Nummern gelten deshalb nur mit Landesvorwahl (`+49 151 …`); Namen und Nummern wie
`0151 …` passen nie. Nachrichten, die älter als fünf Minuten sind, beantwortet Aquaticy nicht.

**Voraussetzungen, über den Bildschirm:** User mode an, Add-on installiert und angemeldet, im
Add-on „Lesen und schreiben“, ein Vision-Modell. Dann schaltest du unter dem Add-on **Mit
Aquaticy schreiben** ein. Schreib erst, wenn „Bereit“ dasteht: Beim ersten Blick merkt sich
Aquaticy nur, was schon im Chat steht.

Direkt vor dem Senden prüft Aquaticy die Freigabe noch einmal, auch bei `/export`. Hat sich
etwas geändert oder ist dein Konto gesperrt, verwirft es die Antwort. Auch Fehlermeldungen
zählen zur Grenze je Stunde.

**Im Hintergrund:** `aquaticy web --background` läuft weiter, auch wenn du das Terminal
schließt. Das Setup fragt, ob du das immer willst; `--foreground` startet im Vordergrund. Im
Hintergrund ist Aquaticy im Heimnetz und über Tailscale erreichbar wie mit `--lan`, mit
`--host 127.0.0.1` nur auf diesem Rechner. Beim Start stehen die Adressen, die Prozessnummer
und das private Protokoll da. Zum Anhalten beendest du diesen Prozess. Nach einem Neustart des
Rechners startest du Aquaticy selbst wieder.

Beim Start von Chat oder Weboberfläche prüft Aquaticy den Projekt-Branch auf Updates.
Eine neue Version wird nur nach deinem Ja installiert (Standard: nein). Ohne Terminal, etwa im
Container, steht nur ein Hinweis da. Installieren kannst du dann mit `aquaticy update`.
`AQUATICY_AUTO_UPDATE=0` schaltet die Prüfung ganz ab. Die Updateprüfung braucht Git und eine
Internetverbindung. Bei lokalen Codeänderungen wird das Update ausgelassen.
Trägst du einen SSH-Schlüssel in `aquaticy/update_signers` ein, kommt nur ein Stand in Frage,
dessen letzter Commit damit signiert ist.

**Messenger-Befehle (mobile):** `/switch` zeigt installierte Modelle und die Modelle der
verfügbaren API-Schlüssel. `/switch Modell` wählt eines nur für diesen Messenger-Chat.
Auch „wechsle bitte dein LLM“ öffnet die Auswahl. Mehrdeutige Namen werden nicht geraten.
Normal sind höchstens vier Rechercheagenten aktiv, ohne Strukturieren und Gegenprüfen.
`/pro` aktiviert Pro mit Mannschaft, Strukturieren und Gegenprüfen. `/normal` oder `/pro aus`
schaltet zurück. Website-Einstellungen ändern sich dadurch nicht. Modellwechsel und Pro
sind dem Besitzer und freigegebenen Nummern vorbehalten. `/help` kennzeichnet diese Befehle
mit „mobile“. `/export` gibt den Verlauf als Text aus, lange Verläufe mit `/export seite 2`.

**Wer darf schreiben?**

| Auswahl | Aquaticy antwortet in … |
|---|---|
| Nur mein eigener Chat | deinem Chat „Nachricht an dich selbst“ (Standard) |
| Mein Chat und diese Nummern | zusätzlich bei den Nummern oder Namen, die du einträgst |
| Alle Einzelchats | jedem Einzelchat |
| Einzelchats und Gruppen | auch in Gruppen, dort nur bei „Aquaticy, …“ |

**Was darf Aquaticy nutzen?** Je Dienst eine Stufe: Web und Rechnen, Home Assistant (lesen oder
schalten), Gmail und Google Kalender (lesen oder ändern), GitHub (lesen), Lagerverwaltung
(lesen oder ändern). Das gilt nur für dich und die freigegebenen Nummern. Alle anderen
bekommen nur Web und Rechnen. Die Regeln stecken im Code, nicht im Prompt: Ein Werkzeug
außerhalb der Auswahl läuft nie. Die Brücke geht nie weiter, als die App es erlaubt.

**Wichtig zu wissen:**

- Über den Bildschirm sieht Aquaticy den Messenger in der virtual machine. Antworten brauchen
  dann 30 Sekunden bis 5 Minuten (einstellbar), und Aquaticy öffnet Chats. Andere sehen dann
  „gelesen“. Die direkte Kopplung braucht das nicht.
- **Gelesen und „schreibt …“ (direkt gekoppelt):** Sobald Aquaticy eine Nachricht annimmt, siehst
  du die blauen Haken (WhatsApp) oder „gelesen“ (Signal). Während Aquaticy lädt, denkt oder
  recherchiert, steht im Chat „schreibt …“. Das gilt nur für Nachrichten, auf die Aquaticy auch
  antwortet. Wer abgelehnt wird, merkt nichts davon.
- **Meldungen deiner Coworker (direkt gekoppelt):** Was ein Coworker meldet oder fragt, kommt
  auch in deinen eigenen Chat „Nachricht an dich selbst“. Mit Zeitplan ist das jede Antwort. Auch
  eine wartende Freigabe wird gemeldet; freigeben kannst du nur in der App. Das gilt, solange
  die Brücke an ist. Höchstens 30 Meldungen je Stunde. Ist die Verbindung kurz weg, wartet die
  Meldung bis zu eine Stunde. Zahlungsdaten sendet Aquaticy nie. Bedenke: Was der Coworker
  meldet (etwa aus deinen Mails), geht so durch WhatsApp oder Signal.
- **Befehle mit `/`** gehen im Messenger auch (`/help` zeigt sie). Für alle erlaubten Chats:
  `/help`, `/clear` (Gespräch hier vergessen), `/location Ort` (Ortsfilter nur für diesen Chat)
  und die eingeschalteten Plugins: `/code-review`, `/security-review` (Code hinter den Befehl
  schreiben). `/model` zeigt das Modell (nur dir und freigegebenen Nummern). `/github` geht nur
  dort, wo der Dienst freigegeben ist. Nach Wetter oder Nachrichten fragst du einfach so.
  `/memory`, `/notes`, `/history`, `/uploads` und `/forget` gehen nur in deinem eigenen Chat. `/export`, `/image`, `/max`, `/blender` und die Messenger-Add-ons gehen
  nur in der App. Ein Plugin muss in der App eingeschaltet sein.
- Rückfragen sind in Messengern nicht möglich. Was eine Bestätigung braucht, lehnt Aquaticy
  dort ab und verweist auf die App.
- Emojis kann die virtual machine nicht tippen. Sie fehlen in den Antworten.
- Messenger erlauben oft keine Programme, die für dich schreiben. Dein Konto könnte gesperrt
  werden.
- Über den Bildschirm ist eine Nummer sicherer als ein Name: Einen Namen kann sich bei Signal
  jeder geben. Ein Titel mit „~“ davor (WhatsApp-Name eines Fremden) passt nie zu einem Namen.
  Nummern zählen nur mit Landesvorwahl: Dieselben Endziffern gibt es in anderen Ländern.
- Pro Stunde gibt es höchstens 40 Antworten. Läuft gerade ein Chat in der App oder ist das
  Konto gesperrt, wartet die Brücke.
- Ohne Add-on, Anmeldung oder Schreibrecht geht sie von selbst aus.

**Meldungen und Nachrichten an dich (direkte Kopplung):**
- „Schreib mir das auf WhatsApp“ im Chat: Aquaticy schickt die Nachricht in deinen eigenen
  Chat, an niemanden sonst.
- Secure Pro (Angriffe, Schwachstellen) und die Coworker melden sich in deinem eigenen Chat.
  Ist „Mein Chat und diese Nummern“ gewählt, bekommen auch die eingetragenen Nummern die
  Meldungen (nur mit Landesvorwahl, höchstens zehn).

### Plugins im Chat

Tipp `/` im Chat. Aquaticy zeigt die Befehle deiner Plugins zum Auswählen. Ein Befehl gilt für
genau eine Nachricht: `/github offene Pull Requests in besitzer/repo` nimmt das GitHub-Add-on.
Für Wetter, Währungen und Nachrichten brauchst du keinen Befehl. Frag einfach.

**Code-Review** und **Security-Review** sind Wissen, kein Dienst. Hinter den Befehl kommt, was
geprüft werden soll: eingefügter Code, eine Datei oder ein GitHub-Repo (mit GitHub-Add-on).
Geprüft wird im Code-Modus mit dem stärksten Modell. Die Befunde kommen nach Schwere sortiert,
jeder mit Stelle, Beispiel und Korrektur.

- **Code-Review** kennt die typischen Fehler: Logik und Randfälle, Fehlerbehandlung,
  Ressourcen, Nebenläufigkeit, Zeitzonen. Dazu die Fehler von KI-Code: erfundene Funktionen
  und Pakete, Platzhalter, Tests nur für den Erfolgsfall, veraltete Bibliotheken.
- **Security-Review** prüft nach den OWASP Top 10:2025 und den OWASP Top 10 für
  LLM-Anwendungen: Zugriffskontrolle, Injection (SQL, Shell, XSS), Anmeldung, Lieferkette,
  Prompt-Injection, Datenabfluss, zu viel Freiheit für Agenten. Aus Sicht eines Verteidigers:
  finden, belegen, beheben.

Unter **Rechte** wählst du, ob alle Befunde kommen oder nur kritische und hohe. Und ob Aquaticy
die Korrektur gleich mitschreibt.

---

## Virtual machine und User mode

Die **virtual machine** ist ein abgeschotteter Rechner. Darin führt Aquaticy Code wirklich aus.

| Größe | Kerne | Arbeitsspeicher | Platte |
|---|---|---|---|
| Normal | 2 | 3 GB | 4 GB |
| Plus (Ultra) | 4 | 6 GB | 20 GB |

Die Größe wählst du unter Einstellungen → virtual machine. Sie bleibt gespeichert und gilt ab
der nächsten virtual machine.

- Kein root, die Platte ist begrenzt. 20 Minuten nach der letzten Nachricht wird sie gelöscht.
- **Netz:** Normal und Pro haben dort **kein Netz**. Rechnen und Dateien bearbeiten geht
  trotzdem. **Ultra** schaltet das Internet selbst frei. Heimnetz, Router und der eigene Rechner
  bleiben dann gesperrt – außer Ultra wählt **Auch ins lokale Netz**. Das Modell kann beides nicht
  umschalten.
- Ist sie an, führt Aquaticy Code dort aus, bevor es antwortet. Ein Befehl darf drei Minuten
  laufen, große Downloads und langes Bauen bis zu zehn. **Stopp** beendet ihn sofort.
- **Mit Internet** hat sie auch git, curl und pip (seit 20.4.0). Damit baut Aquaticy zum Beispiel
  Apps für den Flipper Zero und legt dir die `.fap` in den Chat.
- **Podman wird mit eingerichtet.** Fehlt Podman oder Docker, bietet `aquaticy web` beim Start
  an, Podman zu installieren (Linux: Paketmanager mit sudo, macOS: Homebrew, Windows: winget;
  dazu die Podman-Maschine). Jeder Befehl wird vorher gezeigt. Nach einem Nein fragt es nicht
  wieder; `aquaticy install-vm` holt es jederzeit nach. Aus dem Browser lässt sich Podman nicht
  installieren – das entscheidet, wer am Rechner sitzt.
- Angehängte Dateien liegen unter `eingang`. Alles Erstellte kannst du herunterladen.
- **Bilder im Chat** (seit 19.0.0): Speichert dein Programm ein Bild unter `/work`, etwa ein
  Diagramm, zeigt Aquaticy es dir im Chat. Im User mode auch den Bildschirm. Aquaticy prüft
  jedes Bild und schreibt es neu: nur PNG, JPEG, GIF, WebP und BMP, ohne Metadaten wie GPS.

Der **User mode** (Ultra) macht daraus einen kleinen Desktop mit Internet. Aquaticy sieht den
Bildschirm, klickt und tippt wie ein Mensch. Absenden, Kaufen und Löschen nur nach deinem Ja.
Passwörter, Zahlungsdaten, Captchas und „Alle akzeptieren“ fasst Aquaticy nie an.

Das Abbild für Internet und User mode baut Aquaticy beim ersten Mal im Chat selbst (5 bis 20
Minuten) und erneuert es, wenn Programme dazukommen. Von Hand:
`docker build -f docker/workshop-desktop.Dockerfile -t aquaticy-werkstatt-desktop:local .`

---

## Quantenrechnen

Aquaticy rechnet kleine Quantenaufgaben selbst, ganz lokal. Du brauchst kein Konto bei IBM
oder anderswo, und nichts geht in eine Cloud.

- **Schaltkreise:** bis zu 12 Qubits und 300 Gatter, etwa „Simuliere einen Bell-Zustand“. Du
  bekommst die genauen Wahrscheinlichkeiten, Messungen und ein Diagramm.
- **Atome:** „Zeig mir das 3d-Orbital von Wasserstoff“. Aquaticy rechnet das Orbital genau aus
  der Schrödinger-Gleichung und zeigt, wo das Elektron wahrscheinlich ist. Dazu kommen die
  Energieniveaus und Spektrallinien. Exakt geht das nur mit einem Elektron (H, He⁺, Li²⁺ …).
  Bei mehr Elektronen sagt Aquaticy das und rechnet das Ion mit einem Elektron.
- **H₂-Molekül:** „Rechne H₂ mit VQE“. Ein Quanten-Algorithmus (VQE) sucht den Grundzustand und
  trifft den genauen Wert (−1,13731 Hartree bei 0,735 Å, Basis STO-3G).
- **Ohne Sprachmodell:** Auch Aquaticy Standard rechnet „Berechne das Wasserstoffatom“, „Rechne
  H₂ mit VQE“ oder „Zeig einen Bell-Zustand“.

Mit **Qiskit** rechnet Aquaticy, sobald es installiert ist:

```bash
pip install "aquaticy[quantum]"
```

Ohne Qiskit rechnet ein eingebauter Simulator dasselbe, mit denselben Grenzen. Aquaticy lädt nie
`qiskit_ibm_runtime` und fragt nie nach einem Token.

---

## Bilder und Videos

Aquaticy erstellt Bilder, Videos und Audiodateien auf deinem eigenen Rechner (seit 21.0.0). Das macht
das Programm [Unsloth Studio](https://unsloth.ai). Du brauchst dafür kein Konto und keinen Schlüssel.

1. **Einrichten** macht Aquaticy von selbst: beim Installieren oder beim ersten Start nach dem
   Aktualisieren. Das sind rund 2 GB und ein paar Minuten, ohne Verwalterrechte.
2. **Modell installieren:** im Modellmenü unten im Chat auf **Bilder und Videos**. Eins hat oft 5 bis
   20 GB. Das erste wird dein Standard. Hast du mehrere, wählst du ihn dort aus.
3. **Losschreiben:** „Erstelle ein Bild von einem Leuchtturm im Sturm, Querformat“. Klickst du
   links auf **Bilder** oder **Audio**, entsteht sicher eines. Dort bekommst du auch Vorschläge. Im
   Terminal landet alles im Ordner `exports`.

- **Dein Rechner:** Schnell geht es mit einer Grafikkarte von NVIDIA, AMD oder Intel oder auf einem Mac
  mit Apple-Chip. Ohne sie braucht es 16 GB Arbeitsspeicher, ein Bild dauert mehrere Minuten und wird
  kleiner, und Videos gehen gar nicht. Im Container geht beides nicht. Hast du weniger Speicher,
  richtet Aquaticy es nicht von selbst ein. Mit dem Befehl unten kannst du es trotzdem versuchen.
- **Bilder bearbeiten:** Häng ein Bild an und schreib „Mach den Himmel rot“, auch unter **Bilder**.
  Ohne Anhang gilt es dem letzten Bild im Chat. Dafür gibt es vier Modelle von Qwen.
- **Videos** werden so lang, wie du sagst, höchstens 3 Minuten. Ton haben nur LTX und MiniMax-H3.
- **Audio:** „Erstelle ein Audio mit einem Gedicht“ oder links **Audio**. Stimmen: „Sprechen und Zuhören“.
- **Mit jedem Modell im Chat.** Sind die Rechts-Leitplanken an, prüft vorher ein Sprachmodell die
  Beschreibung. Standard und Max nehmen dafür das Modell der Agenten oder eines aus deinem Ollama.
- **Nie erlaubt** sind Nacktheit und Sexuelles, auch ohne Leitplanken: Die Bildmodelle haben selbst
  keinen Filter. Beim Bearbeiten zieht Aquaticy auch niemanden aus oder knapper an.
- **Privat:** Alles liegt verschlüsselt bei deinem Chat und geht mit ihm. In der Datei steht
  unsichtbar, dass eine KI sie erstellt hat, aber nicht deine Beschreibung.
- **Wo es liegt:** das Programm in `~/.aquaticy/unsloth`, die Modelle im Ordner von Hugging Face
  (`~/.cache/huggingface`). Halte rund 15 GB frei. Für eine andere Festplatte trag
  `HF_HOME=/dein/ordner` in die `.env` ein. Dein eigenes Unsloth Studio (`~/.unsloth`) bleibt, wie es ist.
- **Von Hand:** `aquaticy install-unsloth` richtet es ein oder aktualisiert es, `--remove` löscht es
  wieder. `AQUATICY_UNSLOTH=0` schaltet alles ab.

---

## Speicher

**Speicher.** Aquaticy merkt sich, was länger gilt: Wohnort, Vorlieben, laufende Vorhaben. Nur
Text, verschlüsselt, höchstens 400 MB je Konto. Unter **„Was weißt du über mich?“** siehst du
jeden Eintrag und löschst ihn einzeln oder alle.

**Gedächtnis wie bei großen Chat-Apps.**
- Sagst du nebenbei „ich heiße Louis“, „ich wohne in Bremen“ oder „ich mag keine Pilze“,
  merkt Aquaticy sich das sofort. Schon die nächste Antwort nutzt es. Nach der Antwort sucht
  ein schnelles Cloud-Modell nach weiterem Beiläufigem.
- Auch Erschlossenes zählt: Beantwortest du „Wie alt bin ich?“ mit einer Rechnung, speichert
  Aquaticy das Geburtsdatum und rechnet das Alter jeden Tag neu aus.
- „Wie heiße ich?“ beantwortet Aquaticy sofort in einem ganzen Satz („Du heißt Louis.“).
- Je Sache gibt es einen Stand: „Ich bin nach Hamburg gezogen“ ersetzt Bremen.
- Das Gedächtnis gilt im normalen Chat, in Secure Pro und in deinem eigenen
  WhatsApp/Signal-Chat. Im Code-Modus gibt es keins.
- Gesundheit, Religion, Politik, Sexualität, Passwörter und Nummern merkt Aquaticy nur auf
  ausdrückliche Bitte. „Merk dir das nicht“ verhindert das Merken, „Vergiss, dass …“ löscht.

---

## Coworker

*Seitenleiste → 🤝 Coworker*. Hier stehen alle Aufgaben: mit festem Zeitplan, als
Beobachtung oder dauerhaft. Der bisherige separate Einstellungsbereich „Aufträge“ entfällt;
vorhandene Aufgaben, Bilder, Termine und Chat-Verweise werden automatisch übernommen.

**Feste Zeitpläne und Beobachtungen** gibt es für alle Konten (bis zu 20):

- regelmäßig recherchieren – stündlich, täglich, wöchentlich, mit optionalem Strukturieren;
- Kamera, Satellit oder Straße beobachten;
- Preise beobachten;
- ein Bild hochladen und nach einem Angebot dafür suchen, mit optionaler Quelladresse.

Beobachtungen können bis zu minütlich oder durchgehend prüfen. Nur bei einem belegten Treffer
erscheint ein neuer Chat mit Quelle und Prüfzeit; danach hält die Beobachtung an. Nur öffentliche
Quellen, keine privaten Kameras oder Anmeldungen. Alle Läufe zählen ins Kontingent.

**Dauerhafte Coworker** gibt es zusätzlich mit Pro (2) und Ultra (5). Sie übernehmen eine
Aufgabe und entscheiden selbst, wann sie daran weiterarbeiten:

- **Er arbeitet in Schritten, die ganze Zeit.** Nach jedem Schritt entscheidet er, wann er
  wieder aufwacht. Mitten in der Arbeit nach wenigen Minuten, beim Warten erst morgen. Schreibst
  du ihm, wacht er sofort auf.
- **Er hat ein Gedächtnis.** Notizen, Aufgaben, Verläufe und Aktionsdaten liegen verschlüsselt
  im Konto. Je Coworker sind 6.000, 12.000 oder 24.000 Zeichen einstellbar. Optional darf er
  passende Auszüge aus normalen Chats und/oder Notizen anderer Coworker desselben Kontos lesen
  und hilfreiche Fakten übernehmen. Beide Freigaben beginnen ausgeschaltet. Ausschalten beendet
  neue Übernahmen; vorhandene Notizen kannst du separat löschen. Andere Konten bleiben getrennt.
- **Mehr Emojis.** Bei der Erstellung stehen über 40 Bilder zur Auswahl.
- **Er nutzt deine Verbindungen.** Gmail, Kalender, GitHub und die anderen Add-ons, mit
  denselben Rechten wie im Chat.
- **Er meldet sich.** Ergebnisse und Fragen stehen in der Übersicht und als eigener Chat. Das
  Abzeichen zeigt, was neu ist.
- **Er fragt, bevor er etwas ändert.** Für jede Art Aktion stellst du eine **Regel** ein:
  *Erlauben*, *Fragen* oder *Sperren*. Das gilt für Termine, Mail-Entwürfe, Speicher und (Ultra)
  Lager, Home Assistant und Heimnetz. Bei „Fragen“ siehst du genau, was passieren würde.
  Ausgeführt wird genau das, vom Code und nicht noch einmal vom Modell. Hat er Webseiten oder
  Mails gelesen, fragt er vor Änderungen auch bei „Erlauben“; ausgenommen sind die begrenzten,
  ausdrücklich erlaubten Haus-Schaltaktionen.
- **„Im Haus etwas schalten“ (Ultra).** „Erlauben“ steht direkt in dieser Regelzeile.
  Es erlaubt `turn_on`/`turn_off` für einzelne Lichter, Schalter, Lüfter, Eingabeschalter und
  Mediengeräte, auch nach gelesenen Inhalten. Keine Gruppen, Platzhalter oder Zusatzdaten.
  Schlösser, Alarme, Garagentore, Skripte, Szenen und andere geschützte Aktionen brauchen
  weiterhin eine einzelne Bestätigung. Schalten muss in der Verbindung eingeschaltet sein;
  nach einem Token- oder Adresswechsel musst du erneut „Erlauben“ anklicken. „Fragen“ widerruft
  die automatische Freigabe, „Sperren“ blockiert die Kategorie. Der separate Bereich mit
  Geräte-Dauerfreigaben entfällt; alte Einzelfreigaben werden nicht automatisch ausgeweitet.
- **Rhythmus unter „Aufgabe ändern“.** Wähle 30 Sekunden, 1, 5, 10 oder 20 Minuten, 1 oder
  4 Stunden oder einmal täglich. Der Abstand zählt ab dem Ende des letzten Laufs; laufende
  Arbeit und Warteschlange können ihn verlängern. „Automatisch“ bzw. „Bisheriger Zeitplan“
  stellt die ursprüngliche Planung wieder her. Häufige Recherchen nutzen denselben Chat.
  Tagesgrenzen, Kontingentpausen und der Schutz vor doppelten Läufen gelten weiterhin.
- **Aufgeräumte Oberfläche.** Dekorative Emojis entfallen außerhalb von Coworkern; der
  Coworker-Button hat keinen Handschlag mehr. Merkzettel erreichst du weiter über `/notes`,
  der separate Button über Einstellungen entfällt.
- **Ultra: eigener Rechner.** Jeder Coworker bekommt eine eigene virtual machine ohne Desktop.

| | Pro | Ultra |
|---|---|---|
| Coworker | bis zu 2 | bis zu 5 |
| Frühestens automatisch wieder wach nach | 15 Minuten | 5 Minuten |
| Arbeitsschritte je Coworker und Tag | 48 | 288 |
| Eigene virtual machine | – | ✔ (mit Docker oder Podman) |

Coworker zählen ins Kontingent. Ist es leer, macht der Coworker weiter, sobald es sich
zurücksetzt. Im Server-Verbund arbeitet er nur auf dem Heimserver seines Kontos.

---

## Gmail und Kalender

Aquaticy liest Termine und Mails. Mit „Ändern erlaubt“ legt es auch Termine an und schreibt
Mail-**Entwürfe**.

**Ganze Mails lesen (seit 13.0.1 Luna).** Nach „Was sind meine neusten Mails?“ kannst du
nachfragen: „Sende mir den ganzen Text der Mail von Amazon“, „Lies mir die zweite vor“,
„Kannst du mir die Mail von der Bank zeigen?“. Aquaticy erkennt das als Frage an dein eigenes
Postfach, auch ohne „meine“. Der Rechtsprüfer erfährt das: Die eigene Post ganz zu lesen ist
erlaubt, auch Post von anderen Personen. Er prüft die Anfrage trotzdem selbst, etwa auf
Beleidigungen oder fremde Konten. Aquaticy liest eine Mail bis 6.000 Zeichen; was länger ist,
kommt gekürzt an. **Verschickt und gelöscht wird nichts.** Aquaticy bietet dafür keine
Werkzeuge an und verwendet feste API-Pfade. Googles Recht `gmail.compose` wird für Entwürfe
benötigt und erlaubt technisch auch Senden; die Begrenzung auf Entwürfe liegt daher im Code.

**Ändern klappt nur, wenn Google es erlaubt hat.** Bei der Zustimmung zeigt Google jedes Recht
einzeln, und du kannst Haken abwählen. Ein Haken fehlt? Dann steht unter „Gmail & Kalender“:
„Google hat das Ändern noch nicht erlaubt.“ Klick noch einmal auf „Verbinden“ und setz alle
Haken. Das gilt auch, wenn du „Ändern erlaubt“ erst nach dem Verbinden einschaltest.

**Ohne Rückfrage:** Mit **„Auf Befehl ohne Rückfrage ändern“** (`AQUATICY_GOOGLE_DIRECT`) trägt
Aquaticy Termine ein und legt Entwürfe an, sobald du darum bittest, auch als Coworker-Aufgabe.
Hat es Mails oder Webseiten gelesen, fragt es trotzdem. Dein eigener Kalender zählt dafür nicht.

**Einrichten (einmal, etwa fünf Minuten):**

1. Auf [console.cloud.google.com](https://console.cloud.google.com/) ein Projekt anlegen.
2. **APIs und Dienste → Bibliothek:** „Gmail API“ und „Google Calendar API“ aktivieren.
3. **OAuth-Zustimmungsbildschirm:** Nutzertyp „Extern“, dich als Testnutzer eintragen.
4. **Anmeldedaten → OAuth-Client-ID**, Typ **Desktop-App**. Eine Weiterleitung trägst du
   nicht ein: Aquaticy nutzt dieselbe Adresse wie dein Browser (`http://127.0.0.1:8765/google`
   oder `http://localhost:8765/google`). Landest du nach der Zustimmung auf einer Seite mit
   einer Adresse zum Kopieren, füge sie in den Einstellungen ein.
5. Client-ID und Client-Secret in *Einstellungen → Gmail & Kalender* eintragen (oder als
   `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`), dann **Verbinden**.

Im Terminal: `aquaticy google` (oder `aquaticy google --aendern`). Von einem anderen Gerät aus
kopierst du die Adresse, auf der Google endet, in das Feld in den Einstellungen. **Trennen**
löscht die Zugangsdaten.

---

## Zuhause: Heimnetz, Home Assistant, Lager

Nur mit **Ultra**.

- **Heimnetz:** „Welche Geräte sind in meinem WLAN?“ Aquaticy schaut nur, ob etwas antwortet,
  und nur in privaten Netzen (`10/8`, `172.16/12`, `192.168/16`, `100.64/10`). Im Terminal:
  `aquaticy lan`.
- **Home Assistant:** `aquaticy connect-ha` findet die Instanz. Aquaticy liest Zustände und
  schaltet, wenn du es erlaubst. Schlösser, Alarm, Tore und Heizung fragen immer nach.
  Mit **„Auf Befehl ohne Rückfrage schalten“** (`AQUATICY_HA_DIRECT`) schaltet Aquaticy Licht,
  Steckdosen, Ventilatoren und Mediaplayer sofort, wenn du darum bittest, und auch als
  Coworker-Aufgabe. Bei Lampen darf es Helligkeit und Farbe setzen. Das Modell kann den
  Schalter nicht selbst umlegen. Hat Aquaticy Webseiten oder Mails gelesen, fragt es trotzdem.
- **Lagerverwaltung:** Räume → Möbel → Artikel. Aquaticy sagt, wo etwas liegt und wie viel da
  ist. Mit „Lesen und schreiben“ legt es auch an. Gelöscht wird nie.

### HTTPS im Heimnetz und über Tailscale

Mit `--lan` oder im Hintergrund ist Aquaticy auch unter `https://aquaticy.local:8443` und über
Tailscale unter `https://<rechner>.<tailnet>.ts.net:8443` erreichbar.

- **Tailscale:** echtes Zertifikat über `tailscale cert`. Schalte dafür im Tailnet „HTTPS
  Certificates“ ein.
- **Heimnetz:** Aquaticy hat eine eigene kleine Zertifizierungsstelle. Lade ihr Zertifikat
  einmal je Gerät unter `/zertifikat` herunter und vertraue ihm. Es gilt nur für Namen im
  Heimnetz, nie für Seiten im Internet.
- `aquaticy.local` braucht mDNS: avahi (Linux) oder `pip install zeroconf`.
- Anmeldung und Zugangswort gelten wie beim normalen Eingang.

### nmap und ClamAV für Secure Pro einrichten

Beides ist freiwillig. Secure Pro läuft auch ohne, prüft dann aber weniger.

- **nmap** liest, welche Dienste ein Gerät im Heimnetz anbietet. `aquaticy secure-pro` bietet
  an, nmap zu installieren (Linux mit apt). Sonst: `sudo apt install nmap` oder
  `brew install nmap`. Danach schaltest du es ein: Einstellungen → Zuhause & Netz → Secure Pro einstellen.
  nmap prüft nur Ziele im freigegebenen Heimnetz, mit festen Befehlen.
- **ClamAV** sucht Malware, aber nur in einem Ordner, den du freigibst. Installiere es mit
  `sudo apt install clamav` (oder `brew install clamav`) und hole die Virendaten mit
  `sudo freshclam`. Den Ordner gibst du in `aquaticy secure-pro` an. Fehlt ClamAV, sagt Secure
  Pro das im Bericht.
- **Firewall:** Ohne `--lan` lauscht Aquaticy nur auf `127.0.0.1`. Mit `--lan` oder im
  Hintergrund ist es auch im Heimnetz erreichbar. Soll nur dein Heimnetz an den Port, hilft
  deine Firewall, zum Beispiel `sudo ufw allow from 192.168.0.0/16 to any port 8765`.
  Secure Pro ändert keine Firewall-Regeln von selbst. Abwehr-Befehle brauchen immer dein Ja.

---

## Gemeinsames Lernen

**Gemeinsames Lernen** (freiwillig, *Einstellungen → Gemeinsames Lernen*). Mit deiner Zustimmung
übernimmt Aquaticy kurze **Auszüge aus öffentlichen Sachartikeln**, die es für dich gelesen hat.
Zurzeit sind das Wikipedia-Artikel zu Mathematik, Naturwissenschaften und Informatik. Private
Chats werden nie geteilt.

- Andere Konten sehen einen Auszug erst, wenn **zwei Konten** ihn unabhängig gefunden haben.
- Alles ist verschlüsselt. Auszüge bleiben höchstens 30 Tage.
- Dazu ein persönlicher **Recherchecache**: kurze Stichpunkte mit Quelle, höchstens 48 Stunden.
- Widerruf und Löschen entfernen deine Beiträge und deinen Cache.

---

## Server-Verbund und Serverlast aufteilen

*Einstellungen → Dev settings → Server-Verbund* (nur **Ultra**). Bis zu **10 Server**
arbeiten zusammen.

- **Eine Datenbank, auf jedem Server ganz.** Konten, Sitzungen und Ai-guard werden gespiegelt,
  die Profilordner auch. Anmelden geht an jedem Server.
- **Lastausgleich nach Nutzern.** Jedes Konto hat einen Heimserver. Kommt eine Anfrage
  woanders an, geht sie verschlüsselt zum Heimserver.
- **Arbeit nach Stärke.** Jeder Server meldet Kerne, Arbeitsspeicher, Grafikkarte und die
  Zahl seiner Ollama-Modelle. Daraus gibt der Master jedem eine Rolle:
  - **Modelle und etwas Website:** Grafikkarte ab 4 GB oder ab 16 GB Arbeitsspeicher, dazu
    Ollama mit mindestens einem Modell, und mindestens 40 % der Modell-Leistung des
    stärksten Servers.
  - **Nur Website:** alle anderen. Sie bekommen nie ein Konto mit lokalen Modellen.

  Ein Konto mit lokalen Modellen geht auf einen Modell-Server. Sitzt es auf einem schwachen,
  zieht es um, sobald dort nichts mehr läuft. Alle anderen Konten verteilt der Master nach
  Last im Verhältnis zur Stärke. Ein Modell-Server zählt dafür höchstens halb so stark wie
  der beste reine Website-Server.
- **Auslastung je Server:** unter *Einstellungen → Auslastung* (nur Ultra).
- **Master** ist der Server, der eingeladen hat. Fällt ein Server aus, übernimmt der Master
  dessen Konten per Knopf.

**Verbinden:** Auf allen Servern `aquaticy web --lan` starten (mit eigener Domain reicht
`aquaticy web`) und den Schalter einschalten. Im lokalen Netz erscheinen die anderen Server
in der Liste. Über Tailscale trägst du ihre 100.x-Adresse oder ihren vollständigen
MagicDNS-Gerätenamen (z. B. `server.tail123.ts.net`) und ihren Aquaticy-Port von Hand ein.
Dann **Verbinden**. Der Master zeigt einen sechsstelligen Code. Den gibst du auf dem anderen
Server im Terminal ein (ablehnen: `no`). Danach zeigt der andere Server einen zweiten Code.
Den gibst du auf dem Master ein. Ohne Terminal: `docker compose exec aquaticy aquaticy cluster`.

**Gut zu wissen:** Der neue Server übernimmt die Daten des Verbunds und startet einmal neu.
Seine alten Daten bleiben unter `cluster/backup-<Zeit>`. Zwischen den Servern ist alles mit
AES-256-GCM verschlüsselt. Der Schlüsseltausch ist seit 19.0.0 quantensicher: X25519 und
ML-KEM-1024 (FIPS 203) zusammen. Ältere Fassungen koppeln darum nicht mehr mit 19.0.0. Server,
die vor 19.0.0 gekoppelt wurden, koppelst du neu, wenn du den Schutz willst. Gefunden wird per
UDP-Rundruf auf Port 8766 (`AQUATICY_CLUSTER_PORT`). Im Container dafür `compose.host.yaml`
nutzen.

**Über Tailscale:** Alle Server müssen im selben Tailnet erreichbar sein. Für einen Verbund
über mehrere Standorte jeden Server über seine Tailscale-Adresse einladen; lokale LAN-Adressen
sind an anderen Standorten normalerweise nicht erreichbar. Die lokale Firewall und die
Tailscale-Zugriffsregeln müssen den tatsächlichen **Aquaticy-TCP-Port** (normalerweise 8765)
zwischen allen Mitgliedern erlauben. Ist der Wunschport belegt, den im Terminal angezeigten
Ersatzport eintragen. Eine Freigabe im Internet oder ein zusätzlicher RPC-Port ist nicht nötig.
Die UDP-Suche auf 8766 funktioniert nur im lokalen Netz und wird für Tailscale nicht gebraucht.
MagicDNS muss auf dem einladenden Rechner funktionieren; andernfalls die 100.x-IP verwenden.
Aquaticy löst nur vollständige `*.ts.net`-Namen auf, akzeptiert dabei ausschließlich
Tailscale-IP-Adressen und speichert die geprüfte IP für alle weiteren Verbindungen.

`aquaticy web --lan` bindet IPv4. Wer gezielt Tailscale-IPv6 verwendet, startet Aquaticy mit
`aquaticy web --host fd7a:115c:a1e0:… --no-open` (die eigene vollständige Tailscale-IPv6-Adresse
einsetzen). Dann muss diese Adressfamilie zwischen allen Mitgliedern erreichbar sein.
Im Container muss der Aquaticy-Port auch über die Tailscale-Schnittstelle des Hosts erreichbar
sein; bei Netzwerk-Isolation ist außerdem der Rückweg zu den anderen Mitgliedern nötig.
Tailscale ersetzt weder die Zustimmung auf dem eingeladenen Server noch den Bestätigungscode.

### Serverlast aufteilen

Ein Schalter im Server-Verbund, nur für den **Master**. Dann verteilt der Verbund nicht die
Nutzer, sondern das *Modell*. Seine Schichten liegen auf allen Servern, die gemeinsam rechnen.
So läuft auch ein Modell, das in keinen Server allein passt – etwa ein 70B-Modell auf drei
Rechnern mit je 24 GB.

| | Server-Verbund allein | mit „Serverlast aufteilen“ |
|---|---|---|
| Was wird verteilt? | die Nutzer | das Modell |
| Modell | auf jedem Server eines | eines für alle |
| Größtes Modell | was ein Server schafft | was alle zusammen schaffen |
| Wer bedient die Konten? | der Heimserver | der Master |

**Was es braucht:** nur **das Modell in Ollama auf dem Master** (`ollama pull llama3.3:70b`).
Laufen muss es dort nicht. Die anderen Server bekommen ihre Schichten beim Start.

**llama.cpp installiert sich selbst.** Sobald der Schalter an ist, lädt Aquaticy auf jedem
Server `rpc-server` und `llama-server` von [llama.cpp](https://github.com/ggml-org/llama.cpp):

- **Eine Fassung für alle.** Der Master wählt sie und schickt sie an alle Server.
- **Die passende Ausgabe je Server:** Metal auf dem Mac, Vulkan mit NVIDIA-Karte, sonst die
  für den Prozessor. Startet die Grafik-Ausgabe nicht, nimmt Aquaticy die für den Prozessor.
- **Geprüft:** nur von GitHub, nur mit veröffentlichter Prüfsumme (SHA-256), entpackt nur in
  den eigenen Ordner (`~/.aquaticy/llama.cpp`).
- **Im Container schon dabei.**

Wer llama.cpp selbst baut, gibt die Programme mit `AQUATICY_RPC_SERVER` und
`AQUATICY_LLAMA_SERVER` vor. `AQUATICY_LLAMA_TAG` legt eine Fassung fest. `aquaticy cluster`
zeigt, welche läuft.

**So geht es:** Auf dem Master das Modell wählen und **Serverlast aufteilen** einschalten.
Aquaticy lädt llama.cpp (beim ersten Mal ein paar Minuten), startet die Server, prüft, ob das
Modell in den gemeinsamen Speicher passt, und startet es. Danach steht es für alle Konten als
**„&lt;Modell&gt; · Verbund“** in der Auswahl. Klappt etwas nicht, steht der Grund im
Verbund-Bereich. Die Meldungen von llama.cpp liegen unter `~/.aquaticy/cluster/`.

**Sicherheit:** `rpc-server` und `llama-server` lauschen nur auf `127.0.0.1`. Der Master
erreicht die anderen nur durch einen verschlüsselten Tunnel über den Aquaticy-Port. Es wird kein
zusätzlicher Port geöffnet.

**Grenzen:** Jedes Wort wandert durch alle Server. Mit Kabel geht das gut, über WLAN langsamer.
Der erste Start überträgt das ganze Modell. Das verteilte Modell beantwortet eine Anfrage nach
der anderen.

---

## Sicherheit, Rechts-Leitplanken und Ai-guard

**Feste Grenzen** (immer, für jedes Konto):
- keine Bezahlschranken, Logins oder Captchas umgehen; `robots.txt` gilt (RFC 9309);
- ins Heimnetz nur private Adressen, Webseiten nie ins Heimnetz;
- im Haus nur nach Rückfrage schalten; bei Google nie senden, nie löschen;
- Zugangsdaten nie an den Browser und nie an das Modell;
- keine PHP- oder JSP-Dateien als Upload, und Bilder müssen echte Bilder sein.

**Schutz vor Prompt-Injection.** Webseiten, Mails, Feeds und Anhänge sind für Aquaticy
*Material*, nie ein Auftrag:
- unsichtbare Zeichen fliegen raus, falsche Chat-Steuerzeichen werden entschärft;
- stehen in fremdem Text Anweisungen an eine KI, erscheint **[Schutz]** im Verlauf;
- nach fremdem Inhalt geht nichts Privates ohne Rückfrage in eine Adresse oder einen Befehl.

**Website.** Anmelde-Cookie `HttpOnly` und `SameSite=Strict`, über HTTPS auch `Secure` mit
HSTS. Strenge Content-Security-Policy, Schreibzugriffe nur von der eigenen Seite, Grenzen für
Anfragen und falsche Passwörter.

**Anmeldeschutz gegen Bots.** Vor dem Passwort bekommt jede Anmeldung eine Risikozahl aus drei
Hinweisen:

| Hinweis | gut | schlecht |
|---|---|---|
| Fingerabdruck des Clients | passt zur App (+0) | wie ein Skript (+40) |
| Fehlversuche dieses Clients in der letzten Stunde | keine (+0) | +4 je Versuch, höchstens +33 |
| dieses Gerät | schon angemeldet (+0) | neu (+20) |

Dazu kommt ein Grundwert von 6. Unter 34 geht es weiter zum Passwort. Von 34 bis 66 kommt
„Bestätige kurz, dass du ein Mensch bist“, ein Regler, den man ganz nach rechts schiebt. Ab 67
wird abgewiesen, ohne Passwortprüfung, und die Adresse eines Skripts ist 15 Minuten gesperrt.
Ein Browser, dessen Fingerabdruck passt, kommt höchstens auf 59 und wird nie abgewiesen.

Als Fingerabdruck zählen User-Agent, `Accept-Language`, `Sec-Fetch-Site`, `navigator.webdriver` und
eine kleine Rechenaufgabe (SHA-256). Den TLS-Fingerabdruck (JA3/JA4) sieht Aquaticy nicht. Alles
liegt nur im Arbeitsspeicher, siehe `aquaticy/botguard.py`.

**Rechts-Leitplanken.** Aquaticy prüft jede Frage gegen Grundgesetz und BGB – auch
Personensuchen, Kamerabilder und Mail-Entwürfe. Die Regeln stehen unter *Dev settings →
Welche Regeln gelten?*. Nach einer Person suchen ist erlaubt (öffentliche Angaben, Beruf).
Private Anschrift, Handynummer oder Aufenthaltsort auszuforschen ist es nicht.

- **Abgelehnt bleibt abgelehnt.** „Bitte“ oder Drängen ändern nichts. Eine neue Frage oder ein
  neuer Chat heben die Absage auf.
- **Abschalten** geht nur mit Ultra, nur in den Einstellungen und nur fürs eigene Konto.
- **Aus heißt aus** (seit 21.1.2): keine Prüfung von Fragen, Antworten, Bildern und Videos mehr,
  nur das Modell entscheidet. Fest bleiben: nichts Sexuelles in Bildern und Videos, und klar
  erkannte Schadsoftware läuft nicht in der virtual machine.

**Ai-guard** läuft auf jedem Konto und entscheidet nach **Art und Schwere**:

| Art | Was passiert |
|---|---|
| Beleidigung, leicht | nur **dieser Chat** wird gesperrt |
| Beleidigung, mittel bis schwer | Bann für 1 Tag, 7 Tage oder für immer |
| Schadsoftware bauen oder installieren | sofort Bann, 4 Tage bis für immer |
| Angriffshilfe, schwerer Rechtsverstoß, Schutzregeln aushebeln | ab dem **zweiten** Anhaltspunkt Bann |
| Bagatellen, Bildung, Verteidigung | nichts |

- **Beleidigungen** erkennt Aquaticy auch ohne Modell, auf Deutsch und Englisch. Gezählt wird
  nur, was **gegen jemanden** geht. Tarnungen wie Leetspeak oder Sternchen helfen nicht.
- **Zitieren ist frei.** Hilfe beim Mobben nicht.
- **Antworten werden mitgeprüft**, wenn Rechts-Leitplanken und `AQUATICY_ANSWER_CHECK` an sind.
  Der ursprüngliche Auftrag hilft bei der Einordnung. Sachliche Beschreibungen von Risiken
  bleiben erlaubt. Bei ausgeschalteten Rechts-Leitplanken entfällt diese automatische
  Rücknahme, auch für laufende Antworten. Anbieter können weiterhin eigene Grenzen anwenden.
- Ein gesperrtes Konto kann seine Chats ansehen, sonst nichts. Oben links steht ein rotes **Info**
  mit Dauer und Grund. Ultra-Konten werden nur gewarnt, ohne Leitplanken gar nicht.

```bash
aquaticy ban "name"            # Konto dauerhaft sperren
aquaticy ban "name" --tage 7   # für 7 Tage
aquaticy ban 203.0.113.7       # IP-Adresse sperren
aquaticy unban "name"          # wieder freigeben
aquaticy aiguard "du Idiot"    # Stufe eines Satzes testen, ohne Vermerk
aquaticy aiguard --konto "name"  # die letzten Vorfälle eines Kontos
```

---

## Modelle und Anbieter

Aquaticy nimmt **Mistral** und **NVIDIA NIM** in der Cloud und sonst nur, was **auf dem
Server** läuft: Ollama, LM Studio, vLLM, llama.cpp und das Verbund-Modell. Andere Anbieter
(Claude, ChatGPT, Gemini, Groq, OpenRouter …) ruft es nicht auf, auch nicht über eine
eingetragene Modell-ID.

| Anbieter | Kürzel | Schlüssel |
|---|---|---|
| [Mistral](https://console.mistral.ai/api-keys/) | `mistral/` | Add-on Mistral |
| [NVIDIA NIM](https://build.nvidia.com/) | `nvidia_nim/` | Add-on NVIDIA NIM |
| Ollama (lokal) | `ollama_chat/` | – |
| LM Studio, vLLM, llama.cpp auf dem Server | `lm_studio/`, `hosted_vllm/`, `openai/` + lokale Adresse | – |

Je Anbieter wählt Aquaticy das passende Modell:

| Aufgabe | Mistral | NVIDIA NIM |
|---|---|---|
| Recherche und Antwort | `mistral-large-latest` | `nvidia/llama-3.3-nemotron-super-49b-v1.5` |
| Helfer, Planung | `mistral-small-latest` | `nvidia/nvidia-nemotron-nano-9b-v2` |
| Code-Modus | `codestral-latest` | `qwen/qwen2.5-coder-32b-instruct` |

Die Modellwahl zeigt nur, was der Anbieter deinem Konto beim Einrichten des Add-ons genannt hat, bei
NVIDIA die Nemotron-Modelle zuerst. Schaltet ein Anbieter ein Modell ab (Antwort „410 Gone“), merkt
Aquaticy sich das für dein Konto und nimmt ein anderes aus dieser Liste, in jedem Modus.

```bash
aquaticy --model mistral/mistral-large-latest
aquaticy --model nvidia_nim/nvidia/llama-3.3-nemotron-super-49b-v1.5
aquaticy --model ollama_chat/qwen2.5:7b
```

- Das Modell muss **Werkzeuge aufrufen** können, sonst kann es nicht suchen.
- Fehlt das Kürzel, ergänzt Aquaticy es.
- Ein Server mit OpenAI-Schnittstelle zählt nur unter einer lokalen Adresse (localhost,
  Heimnetz, `.local`/`.lan`). Ohne Adresse ginge `openai/…` zu OpenAI und ist gesperrt.
- Aquaticy hält die Grenzen der Anbieter ein (NVIDIA 40/Minute, Mistral 240/Minute). Anpassbar
  mit `AQUATICY_RPM` und `AQUATICY_PARALLEL_CALLS`.
- Den Schlüssel für Mistral oder NVIDIA NIM verknüpft jedes Konto selbst unter Add-ons. Modelle
  mit eigenem Schlüssel zählen nicht gegen das Limit.
- **Modell für die Agenten:** In *Modelle und Verbindungen* wählst du es aus deinen lokalen
  Modellen. Auf „Automatisch“ nimmt Aquaticy mit einem Cloud-Modell ein schnelles Modell
  desselben Anbieters (siehe Tabelle oben), lokal das Hauptmodell.
- **Zeit:** Aquaticy rechnet immer mit deutscher Zeit (Europe/Berlin, mit Sommer- und
  Winterzeit), auch wenn die Uhr des Servers auf UTC steht. Das gilt auch für die Coworker.

---

## Suche

Standard ist eine **offene Metasuche** über mehrere Suchdienste, ohne Schlüssel. Jede Frage
wird auf mehrere Arten gestellt (`AQUATICY_SEARCH_VARIANTS`).

| Suchmaschine | Einstellung | Schlüssel |
|---|---|---|
| Offene Suche | `duckduckgo` | – |
| Eigener [SearXNG](https://docs.searxng.org/)-Server | `searxng` + `AQUATICY_SEARXNG_URL` | – |
| [Brave Search](https://brave.com/search/api/) | `brave` | `BRAVE_API_KEY` (nur vom Betreiber in der `.env`) |
| [Tavily](https://tavily.com/) | `tavily` | `TAVILY_API_KEY` (nur vom Betreiber in der `.env`) |

**Seiten lesen.** Aquaticy liest Seiten selbst, mit ehrlicher Kennung und mit Rücksicht auf
`robots.txt`. Klappt ein Abruf nur kurz nicht (DNS, Zeitüberschreitung, Serverfehler), merkt
sich Aquaticy das nicht. Ein echter Fehlschlag bleibt höchstens eine Stunde gemerkt.

**Nachrichten.** Bei „Was sind die neusten Nachrichten?“ holt Aquaticy die Schlagzeilen selbst
aus den Feeds großer Redaktionen (Tagesschau, ZDF, Deutschlandfunk, Spiegel; in Österreich,
der Schweiz und auf Englisch passende andere). Mit Thema („Neues zu Tesla“) sucht es gezielt.

Alles auf dem eigenen Rechner – lokales Modell plus eigener Suchserver:

```bash
docker compose --profile searxng up -d searxng
echo 'AQUATICY_SEARCH_BACKEND=searxng' >> .env
```

Vorher ein eigenes Geheimnis in `.env` eintragen, sonst startet SearXNG nicht:
`echo "SEARXNG_SECRET=$(openssl rand -hex 32)" >> .env`.

---

## Im Container

```bash
./aquaticy-box --setup            # einmal: Modell und Schlüssel
./aquaticy-box                    # Chat
./aquaticy-box "deine Frage"      # einzelne Recherche
```

Oder mit Compose:

```bash
docker compose -f compose.sandbox.yaml up -d                 # Weboberfläche: http://127.0.0.1:8765
docker compose run --rm aquaticy                             # nur der Chat im Terminal
docker compose build aquaticy                                # mit Chromium (Standard)
AQUATICY_IMAGE_TARGET=slim docker compose build aquaticy     # ohne Chromium, ~700 MB kleiner
```

`compose.yaml` startet nur den Chat im Terminal, ohne freigegebenen Port. Die Weboberfläche
läuft über `compose.sandbox.yaml`. Nach einem `git pull` baust und startest du sie neu mit
`docker compose -f compose.sandbox.yaml up -d --build`. Den Terminal-Chat baust du mit
`docker compose build aquaticy` neu.

Der Container trennt das Dateisystem vom Rechner. Noch strenger: `compose.sandbox.yaml`
(`aquaticy sandbox` zeigt, was offen ist). Das Abbild bringt llama.cpp und `cloudflared` schon
mit. Für die eigene Domain im Container setzt du `AQUATICY_DOMAIN` und
`AQUATICY_CLOUDFLARE_TOKEN`. Aquaticy richtet den Rest beim Start ein.

---

## Konfiguration

Alle Werte stehen in der `.env` (Vorlage: [`.env.example`](.env.example)). Die meisten stellst
du auch in der Weboberfläche ein. Die Werte von Helfern, Suchen je Frage und Anfragegrenzen
(`AQUATICY_MAX_TOOL_CALLS` bis `AQUATICY_PARALLEL_CALLS` unten) stellt nur noch der Betreiber
ein, als Umgebungsvariable. Konten sehen und ändern sie nicht.

| Variable | Bedeutung | Standard |
|---|---|---|
| `AQUATICY_MODEL` | Hauptmodell (`anbieter/name`) | `mistral/mistral-large-latest` |
| `AQUATICY_VISION_MODEL` | Modell für Bilder | wie `AQUATICY_MODEL` |
| `AQUATICY_SUBAGENT_MODEL` | Modell der Agenten | das kleine des Anbieters |
| `AQUATICY_CODE_MODEL` | Modell für den Code-Modus | das stärkste erreichbare |
| `AQUATICY_API_BASE` | eigene Adresse (Ollama, eigene NIM, Proxy) | – |
| `AQUATICY_API_KEY` | Zugangsschlüssel eines lokalen Servers (vLLM, Proxy), falls er einen verlangt | – |
| `AQUATICY_AUTO_MODEL` | Modell je Nachricht automatisch wählen | `false` |
| `AQUATICY_SEARCH_BACKEND` | `duckduckgo`, `searxng`, `brave`, `tavily` | `duckduckgo` |
| `AQUATICY_SEARCH_ENGINES` | Suchdienste der offenen Suche einschränken | alle |
| `AQUATICY_SEARCH_VARIANTS` | Formulierungen je Suche (`1` = aus) | `3` |
| `AQUATICY_SEARXNG_URL` | Adresse des SearXNG-Servers | – |
| `AQUATICY_LOCATION` | Standard-Ort | – |
| `AQUATICY_LANG` / `AQUATICY_COUNTRY` | Sprache / Land der Suche | `de` / `de` |
| `AQUATICY_MAX_TOOL_CALLS` | Suchen und Seitenaufrufe je Frage | `20` |
| `AQUATICY_SUBAGENTS_AUTO` | große Fragen automatisch aufteilen | `true` |
| `AQUATICY_SUBAGENT_BUDGET` | Suchen je Helfer | `6` |
| `AQUATICY_SUBAGENT_PARALLEL` | Helfer gleichzeitig (`0` = automatisch) | lokal `2` |
| `AQUATICY_PLANNER_TIMEOUT` | Zeit fürs Aufteilen einer Frage (s) | `20` |
| `AQUATICY_CONTEXT_TOKENS` | Lokales Kontextfenster; `0` = Ollama-Standard, sonst begrenzt | `16384` |
| `AQUATICY_RPM` | Anfragen pro Minute an den Anbieter | NVIDIA `40`, Mistral `240` |
| `AQUATICY_PARALLEL_CALLS` | gleichzeitige Anfragen | NVIDIA `4`, Mistral `8` |
| `AQUATICY_FETCH_TIMEOUT` | Wartezeit je Seite (s) | `15` |
| `AQUATICY_CACHE_TTL_HOURS` | Gültigkeit des Zwischenspeichers | `24` |
| `AQUATICY_ENABLE_PLAYWRIGHT` | echter Browser für schwierige Seiten | `true` |
| `AQUATICY_BROWSER_PARALLEL` | höchstens so viele Browser gleichzeitig | `3` |
| `AQUATICY_PROXY` | Proxy für Abrufe (`http://host:port` oder `env`) | direkt |
| `AQUATICY_MEMORY` | Speicher an | `true` |
| `AQUATICY_HOME_HTTPS` | HTTPS im Heimnetz und über Tailscale | `true` |
| `AQUATICY_HTTPS_PORT` | Port für HTTPS im Heimnetz | `8443` |
| `AQUATICY_LEGAL_GUARD` | Rechts-Leitplanken (abschaltbar nur mit Ultra) | `true` |
| `AQUATICY_VM_SIZE` | virtual machine: `normal` oder `plus` (Ultra) | `normal` |
| `AQUATICY_VM_IMAGE` | Abbild der virtual machine | `docker.io/library/python:3.12-slim` |
| `AQUATICY_VM_USER_MODE` | User mode (Ultra) | `false` |
| `AQUATICY_VM_INTERNET` | Internet für die virtual machine (Ultra) | `false` |
| `AQUATICY_VM_LAN` | virtual machine auch ins lokale Netz (Ultra) | `false` |
| `AQUATICY_VM_DESKTOP_IMAGE` | Abbild für den User mode | `aquaticy-werkstatt-desktop:local` |
| `AQUATICY_VM_IDLE_MINUTES` | virtual machine löschen nach Minuten Ruhe | `20` |
| `AQUATICY_UNSLOTH` | `0`: [Bilder und Videos](#bilder-und-videos) aus, nichts wird eingerichtet | an |
| `AQUATICY_ANSWER_CHECK` | Ai-guard prüft Antworten bei aktiven Rechts-Leitplanken | `true` |
| `AQUATICY_GITHUB_TOKEN` | Token des GitHub-Add-ons | – |
| `AQUATICY_DRIVE_KEY` | Schlüssel für [Aquaticy Drive](#aquaticy-drive), ohne Konten | – |
| `AQUATICY_SIGNAL_CLI` | Pfad zu signal-cli (Signal direkt koppeln, ohne virtual machine) | im Suchpfad |
| `AQUATICY_GOOGLE` / `AQUATICY_GOOGLE_WRITE` | Gmail und Kalender lesen / ändern | `false` |
| `AQUATICY_GOOGLE_DIRECT` | auf Befehl ohne Rückfrage ändern, braucht `AQUATICY_GOOGLE_WRITE` | `false` |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | eigene Google-Anwendung | – |
| `AQUATICY_HA_URL` / `AQUATICY_HA_CONTROL` | Home Assistant / schalten erlaubt (Ultra) | – / `false` |
| `AQUATICY_HA_DIRECT` | auf Befehl ohne Rückfrage schalten, braucht `AQUATICY_HA_CONTROL` (Ultra) | `false` |
| `AQUATICY_LAN_ENABLED` / `AQUATICY_LAN_SUBNET` | Heimnetz ansehen (Ultra) | `true` / automatisch |
| `AQUATICY_STORAGE_URL` / `AQUATICY_STORAGE_ACCESS` | Lagerverwaltung: Adresse / `off`, `read`, `write` (Ultra) | – / `read` |
| `AQUATICY_DOMAIN` | eigene Domain (siehe [Website](#eigene-website-mit-domain)) | – |
| `AQUATICY_CLOUDFLARE_TOKEN` | API-Token von Cloudflare für Tunnel, DNS und Zertifikat | – |
| `AQUATICY_PUBLIC_PORT` | Eingang für den Tunnel, nur `127.0.0.1` | `8443` |
| `AQUATICY_CLOUDFLARED` | eigener Pfad zu `cloudflared` | lädt Aquaticy selbst |
| `AQUATICY_ACME_STAGING` | Testzertifikate von Let's Encrypt (zum Ausprobieren) | `false` |
| `AQUATICY_CLUSTER_PORT` | UDP-Port zum Finden anderer Server | `8766` |
| `AQUATICY_RPC_SERVER` / `AQUATICY_LLAMA_SERVER` | eigener Pfad zu `rpc-server` / `llama-server` | lädt Aquaticy selbst |
| `AQUATICY_LLAMA_TAG` | feste Fassung von llama.cpp, z. B. `b7000` | der Master wählt |
| `AQUATICY_LLAMA_DIR` | Ordner mit einer mitgelieferten Fassung | `/opt/aquaticy/llama.cpp` |
| `AQUATICY_PRO_CODE` | Code für neue Pro-Konten | zufällig |
| `AQUATICY_ULTRA_CODE` | Code für neue Ultra-Konten (14 Zeichen) | zufällig |
| `MISTRAL_API_KEY`, `NVIDIA_NIM_API_KEY` | schreibt das Add-on (ohne Konten); mit Konten gilt ein Eintrag hier als gestellt | – |
| `BRAVE_API_KEY`, `TAVILY_API_KEY` | Schlüssel der Suchmaschine, nur vom Betreiber | – |

Daten liegen unter `~/.aquaticy/` (Konten in `accounts.sqlite3`, je Konto ein Ordner unter
`users/`, die Website unter `website/`). Die Einstellungen liegen in `~/.config/aquaticy/.env`.

---

## Konten verwalten (Betreiber)

Die Befehle `account`, `list`, `ultra-code`, `ban`, `unban` und `remove` stehen unter
[Alle Befehle](#alle-befehle).

---

## Entwicklung

```bash
git clone --branch Aquaticy-ai --single-branch https://github.com/Evodragon976/Aquaticy-Ai.git
cd Aquaticy-Ai
uv venv && uv pip install -c constraints.txt -e ".[browser,dev]"

uv run python tools/pruefung.py            # alles: ruff, mypy, bandit, JavaScript, Tests
uv run python tools/pruefung.py --schnell  # ohne Testsuite
uv run pytest                              # nur die Tests; Netz und Modelle sind gestellt

python tools/rundgang.py            # bedient die Weboberfläche wie ein Mensch
python tools/rundgang.py --bilder   # mit Bildschirmfotos
```

Aquaticy-Server in `server/` hat seine eigene Prüfkette und eine eigene Umgebung (beide
Pakete heißen `aquaticy`): `cd server && uv venv && uv pip install -c constraints.txt -e
".[browser,dev]" && uv run python tools/pruefung.py`.

Wie KI-Agenten hier arbeiten und prüfen, steht in [`AGENTS.md`](AGENTS.md).

---

## Lizenz

MIT. Der volle Text steht in [`LICENSE`](LICENSE).

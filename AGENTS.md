# Hinweise für KI-Agenten

Diese Datei richtet sich an Agenten (Claude Code, Codex & Co.) und an Menschen,
die an Aquaticy arbeiten. Sie sagt, wie man prüft, wo was liegt und was nie
geändert werden darf.

## Zwei Ausgaben in einem Repo (seit 19.2.4)

- **Aquaticy** liegt im Hauptordner, **Aquaticy-Server** im Ordner `server/`. Der Server hat
  dort sein eigenes Paket (`server/pyproject.toml`), seine eigenen Tests, seine eigene
  Prüfkette und seine eigene `server/AGENTS.md`. Beide Pakete heißen `aquaticy` – also je
  eine eigene Umgebung (venv) und `server/` nie in die Werkzeuge des Hauptordners mischen.
- Wer im Hauptordner prüft, prüft nur Aquaticy. Für den Server: `cd server` und dort
  `python tools/pruefung.py` (mit der Server-Umgebung). Ändert sich etwas in beiden, laufen
  beide Prüfketten.
- Installieren: `install.sh`/`install.ps1` (nur Aquaticy, ohne `server/`) und
  `install-server.sh`/`install-server.ps1` (nur `server/`). Das Auto-Update in
  `aquaticy/startup.py` holt ebenso nur den eigenen Teil (`UNTERORDNER`).
- `tests/test_v1924_umzug.py` prüft die Skripte, die Pakete und den Workflow.
- Vercel baut nur `server/` (Root Directory `server`).

## Prüfen: ein Befehl

```bash
python tools/pruefung.py                     # alles, rund 15 Minuten
python tools/pruefung.py --schnell           # ohne Testsuite, rund 10 Sekunden
python tools/pruefung.py --tests tests/test_plugins.py tests/test_v1121.py
python tools/pruefung.py --nur ruff,mypy     # nur diese Schritte
python tools/pruefung.py --json bericht.json # Ergebnis als JSON
```

Rückgabewert 0 heißt: alles in Ordnung. Sonst ist es die Zahl der
fehlgeschlagenen Schritte. Der JSON-Bericht nennt je Schritt Status, Dauer,
Befehl, die letzten Zeilen der Ausgabe und bei pytest jeden fehlgeschlagenen
Test mit Meldung.

| Schritt | Was | Einzeln |
|---|---|---|
| `ruff` | Stil, Importe, typische Fehler | `ruff check aquaticy tests tools` |
| `mypy` | Typen im ganzen Paket | `mypy --python-executable "$(which python)"` |
| `bandit` | Sicherheitsscan, nur neue Hinweise zählen | `bandit -q -r aquaticy -x aquaticy/aiguard_kern -ll -ii -b tools/bandit-baseline.json` |
| `ui-js` | JavaScript der Oberfläche | siehe `tools/pruefung.py` |
| `pytest` | alle Tests, auch der Rundgang im Browser | `python -m pytest -q` |

Kein Schritt braucht Netz, Modell oder API-Schlüssel. Die Tests arbeiten mit
gestellten Modellen (`tests/test_agent.py: ScriptedLLM`) und der Fixture
`settings` aus `tests/conftest.py`, die nichts außerhalb von `tmp_path`
anfasst. Der Rundgang (`tests/test_rundgang.py`) braucht Playwright und
Chromium und wird sonst übersprungen. Fehlt Playwright, endet die ganze Kette deshalb mit einem
Fehler: Sonst wäre sie grün, ohne die Oberfläche zu prüfen.

Vor jedem Commit: `python tools/pruefung.py` muss mit 0 enden.

## Aufbau

- `aquaticy/` – das Paket. Jedes Modul sagt in seiner ersten Zeile, wofür es da ist.
  - `standard.py` Aquaticy Standard: ein Modell in der Auswahl, das ohne Sprachmodell antwortet
    (feste Regeln, nur feste öffentliche HTTPS-Ziele). `smalltalk.py` beantwortet Hallo, Danke
    und Co. weiter vor jedem Modell.
  - `max_antwort.py` die gemeinsame Engine von Standard und Max (seit 20.2.1 können beide
    dasselbe, Max liest mehr: `GRENZEN`; `antwort(..., name="Standard"|"Max")`). Text
    bearbeiten, Seiten lesen, im Netz recherchieren, Vorlagen, Vergleich; alles andere macht
    Standard. Es fragt vor dem Lesen und Suchen die Schranken der Werkzeuge ab (`gate`).
    `schreiber.py` wählt Sätze aus und liest Seiten (nur über netguard), `nachrichten.py`
    holt die Meldungen der 21 festen Quellen. Beide Modelle sind **keine Sprachmodelle** und
    sagen das; nie behaupten, sie könnten frei schreiben. Eine Quelle nur aufnehmen, wenn ihr
    Feed live geprüft ist. User-Agent neutral halten (kein Konto, keine Adresse).
    Links in Antworten nur über `kontext.md_url` (nur https, Klammern und Leerraum
    kodiert, seit 20.2.2).
  - `agent.py` Schleife mit Werkzeugaufrufen, `tools.py` die Werkzeuge,
    `subagents.py`/`master.py` parallele Recherche, `ownservices.py` erkennt Fragen an
    Mails, Kalender, Home Assistant und Lager (dann ohne Websuche).
  - `web.py` Server und API, `webui.html` die ganze Oberfläche (HTML, CSS, JS). Daten holt die Seite
    mit `holeDaten(pfad)`: Das scheitert bei einem Fehler des Servers. Sonst gilt dessen Meldung als
    Daten (20.4.1: leere Chatliste, „Der Speicher ist aus“).
  - `cli.py` Kommandozeile, `config.py` Einstellungen. `autoort.py` lernt Sprache und
    Standard-Ort aus dem Chat (nur eigene Worte, nur hinter den Schranken des Gedächtnisses).
  - `quanten.py` Quantenrechnen ganz lokal (Qiskit, wenn installiert, sonst eingebauter
    Simulator; nie ein Konto). `aead.py` ruhende Daten mit AES-256-GCM.
  - `zeichensatz.py` macht aus fremden Bytes Text (Seiten, Feeds, Mails, Anhänge). Nie
    `bytes.decode` mit einem Namen aus der Quelle: Manche Zeichensätze halten Python an.
  - Dateien im Chat (seit 20.3.0): `dateien.py` (Namen, Ablage, „als PDF“ erkennen),
    `bloecke.py` (Markdown zerlegen), `pdf_schreiben.py`, `office_schreiben.py` (Word, Excel),
    `schriften/` (für PDFs, mit Lizenzen). Alles ohne fremde Pakete. Der Server gibt sie nur als
    Anhang aus (`web._anhang`), nie zum Anzeigen. `Toolbox.files_allowed` ist nur im Browser und
    im Terminal an.
  - Aquaticy Maps (seit 21.2.0, nur Aquaticy): `maps.py` (Verbindung, nur https über netguard, nie eine
    Umleitung), `maps_fragen.py` (versteht „Wann fährt …“, „Wie lange brauche ich …“; im Zweifel None,
    dann sucht Aquaticy wie sonst), `maps_chat.py` (Ablauf vor jedem Modell, Werkzeuge, Antworttexte).
    Neue Fragen zuerst als Zeile in `tests/fixtures/maps_fragen.txt`. Die Karte (`kind: "karte"`) merkt
    sich nur Start und Ziel. Ihre Adresse setzt allein `web.fuer_seite` aus dem Add-on, und nur die darf
    die Seite einbetten (`frame-src`). Das Add-on ist ab Werk an (`addons.AB_WERK`): den Eintrag deshalb
    immer über `addons.eintrag_von` lesen. `tests/maps_nachbau.py` antwortet mit echten Aufnahmen.
  - Aquaticy Drive (seit 20.4.0, News 1.6.0): `drive.py` (Schlüssel, Verbindung; nur die Adresse im
    Schlüssel, nie eine Umleitung), `drive_fragen.py` (versteht „aus meinem Drive“, findet Dateien),
    `drive_chat.py` (Ablauf ohne Modell und Werkzeuge für Sprachmodelle). In Aquaticy mit Ultra auch
    `http://localhost` (`config.DRIVE_LOKAL`), in Server und News nie.
    Speichern in Drive fragt immer (`sicher=True`). Was aus Drive kam, ist fremd und privat:
    `Toolbox.privat_gelesen`. Tests: `tests/drive_nachbau.py` antwortet wie das echte Drive.
  - Bilder und Videos (seit 21.0.0, nur Aquaticy, nicht Server und News): `unsloth_setup.py` richtet
    Unsloth Studio im Datenordner unter `unsloth/` ein (von selbst beim Start und in `install.sh`,
    Befehl `aquaticy install-unsloth`), `unsloth_studio.py` startet es und spricht mit ihm,
    `unsloth_waechter.py` beendet es mit Aquaticy, `bilder_chat.py` erkennt den Wunsch und legt das
    Werk in den Chat. Alle Meldungen auf Englisch stehen in `unsloth_texte.py`.
    Fehlt Linux `libgomp.so.1`, bekommt Studio die Kopie aus llama.cpp (`bibliotheken`, 21.0.2).
    Links „Bilder“ und „Audio“ (seit 21.3.4, vorher `/bild`, `/video`, `/sprache`): Die Seite schickt
    `media` mit, daraus wird `Toolbox.medien_art` und `bilder_chat.bestellung`. Es läuft wie „Erstelle
    ein Bild von …“, nur entsteht dann sicher eines (`Wunsch.sicher`). Nur dort gilt das im Chat ausgesuchte Modell
    (`Toolbox.medien_modell`), sonst immer das aus den Einstellungen. Vergisst ein Sprachmodell das
    Werkzeug: `bilder_chat.nachholen`. Lehnt es den Wunsch ab, gilt sein Nein (`_lesart`).
    Installiert wird nur in den Einstellungen (seit 21.1.4): `Studio.waehlen` nimmt nur Installiertes
    (`da`), `Studio.standard` ist das Modell für den Chat, und der Chat lädt nie selbst eins herunter.
    Lange Videos und der Ton (seit 21.1.4): `unsloth_film.py` liest Länge und Musik aus den eigenen
    Worten, dreht in Teilen und schreibt in jeden Auftrag, was zu hören ist. `unsloth_schnitt.py` setzt
    die Teile zusammen; es läuft als eigenes Programm mit Studios Python, denn PyAV liegt nur dort.
    Dass eine KI das Werk erstellt hat, steht nur in der Datei (`media.save_ai_media`): nicht entfernen.
    Bilder bearbeiten (seit 21.1.4): Art „bearbeiten“, Modelle in `unsloth_modelle.BEARBEITEN`,
    Werkzeug `edit_image`. Vorlage sind die Bilder an der Nachricht (`Toolbox.bildvorlagen`), sonst das
    letzte im Chat (`Toolbox.letztes_bild`). Hier sperrt `gesperrt(..., aendern=True)` auch Ausziehen und
    knappe Kleidung, denn auf dem Foto ist vielleicht ein echter Mensch: nie lockern.
    Unsloth steht unter der AGPL: **nie Code daraus übernehmen**, nur über HTTP ansprechen.
    Vor jedem Bild laufen `bilder_chat.gesperrt` (nichts Sexuelles, ohne Ausnahme) und, solange die
    Rechts-Leitplanken an sind, der Rechtsprüfer, auch bei Standard und Max. Kann dann niemand prüfen,
    entsteht kein Bild.
    Tests: `tests/unsloth_nachbau.py` antwortet wie das echte Studio. In den Tests ist Unsloth mit
    `AQUATICY_UNSLOTH=0` aus (`tests/conftest.py`), damit keiner nebenbei 2 GB lädt.
  - Animation beim Erstellen (seit 21.4.4): `WerkKarte` in `webui.html`, gespeist aus dem Ereignis
    `bild`. Die Zahl ist immer Studios echter Stand (`werkProzent`). Weiß Studio nichts, steht keine da.
  - Extra High (seit 21.3.4): Den Pro-Modus gibt es in der Oberfläche nicht mehr. Er ist die Denktiefe
    `xhigh` in Normal und Code (`Agent.pro_mode`). Was damit gilt, rechnet `uistate.wirksam` aus; die
    eigenen Schalter bleiben gespeichert. Internet der virtual machine, Rückfragen und Leitplanken
    schaltet es nie. Im Messenger bleibt `/pro`. „Pro“ als Konto ist etwas anderes.
  - Befehle (seit 21.3.4): Zum Nachschlagen (Wetter, Währung, Nachrichten …) gibt es keine mehr.
    `plugins.weggefallen` sagt, wie es jetzt geht. Neue nur, wenn man es nicht einfach fragen kann.
  - Sprechen und Zuhören (seit 21.1.2): `unsloth_modelle.py` ist die feste Liste aller Modelle (Größe,
    Hersteller, Stimmen), `unsloth_sprache.py` spricht und hört über Studio (`/api/sprechen`,
    `/api/mitschreiben`). Nur eingebaute Stimmen: **nie eine fremde Stimme nachmachen** („clone“).
    Studio hebt jeden gesprochenen Satz auf, deshalb löscht `_abholen` ihn sofort. Aufnahmen speichert
    niemand. Ist ein Modell zum Zuhören gewählt, hört nie der Browser zu (`ohrFehlt` in `webui.html`);
    der Browser spricht nur mit Stimmen auf dem Gerät (`localService`). Im Gespräch gibt es ein Ja nur
    per Klick, nie per Stimme: Was das Mikrofon hört, kann auch jemand anderes sagen.
    Links „Audio“ und `create_audio` (seit 21.1.4, `audio_chat.py`) sprechen einen Text als MP3 in den Chat.
    Grafikspeicher (seit 21.2.4): Eine Stimme lädt erst normal. Reicht der Platz nicht, räumt
    `Studio.platz_machen` Ollama und Studios Bildmodelle weg, dann ein neuer Versuch. `Studio.eng`
    merkt sich das, und vor Ollamas nächster Antwort geht die Stimme (`local_model.BEFORE_USE`).
    Das Studio deshalb immer über `bilder_chat.studio_mit_platz` holen, wenn danach geladen wird.
    `aussprache.py` schreibt Zahlen, Einheiten und Abkürzungen vorher aus (21.1.3). Klingt etwas
    falsch: erst eine Zeile in `tests/test_v2113_aussprache.py`, dann am echten Studio nachhören.
  - „Wiederholen“ (seit 21.1.2, `ChatSession._alte_runde`, `_runde_ersetzen`): Die alte Antwort geht erst,
    wenn die neue da ist, und nie, wenn Bilder oder Dateien daran hängen. Vor jeder Aktion wird gefragt.
    Was die Seite von einer gespeicherten Frage zeigt, sagt `anhang.zeigen` (ohne Dateiinhalt).
  - `budget.py` begrenzt jedes Konto auf 400 MB. Im Terminal ist der ganze Datenordner das Profil:
    Lädt Aquaticy ein Programm dorthin, kommt der Ordner in `budget.NICHT_GEZAEHLT`. Dateien der
    Installation schreibt `privacy.write_private(..., zaehlt=False)` (21.0.1: „StorageFull“).
  - Schnelle Dateiprüfung (seit 21.2.0): `dateipruefung.py` prüft jeden Anhang mit Ai-guard, beim
    Anhängen (`/api/datei-pruefen`) und noch einmal beim Absenden. Nur das zweite zählt. Sie braucht
    nie Netz und startet nie etwas. `aiguard_kern/` ist eine Kopie aus Aquaticy-Defender: **hier nie
    ändern**, sondern dort, und mit `tools/kopieren.py` neu herholen (Prüfsumme im Test).
  - Angehängte Dateien: `dokumente.py` liest Word, Excel, E-Mails und Co., `anhang.py` trennt sie
    von den eigenen Worten. **Der Inhalt einer Datei geht bei Standard und Max nie ins Netz**:
    `max_antwort` sucht nur mit dem, was `anhang.trennen` als eigene Worte liefert.
    Fragen an Tabellen beantwortet `tabellen.py` (sortieren, Summe, zählen). Neue Fragen zuerst als
    Zeile in `tests/test_v2041_fragen.py`. Dieselbe Suche hat Drive in `drive/fragen.py`.
  - Aus einer Absage oder einer Meldung wird nie eine Datei: `dateien.ohne_inhalt`. Welche Datei zu
    welcher Antwort gehört, merkt sich `Agent._datei_zuordnen`.
  - Sicherheit: `netguard.py` (nur öffentliche Ziele), `injection.py`
    (Prompt-Injection), `aiguard.py` (Missbrauch), `guardrails.py` (Recht),
    `auth.py` (Konten), `privacy.py`/`keyvault.py` (Verschlüsselung),
    `sandbox.py` (virtual machine). Kommen im Abbild (`docker/workshop-desktop.Dockerfile`)
    Programme dazu, `DESKTOP_STAND` und das Label dort hochzählen: Nur dann erneuert Aquaticy
    vorhandene Abbilder.
  - Messenger: `bridge.py` (Chat mit Aquaticy per WhatsApp/Signal; Regeln für Absender und
    Werkzeuge stehen dort im Code), `messenger_native.py` (direkt koppeln ohne virtual machine:
    neonize und signal-cli), `bridge_native.py` (die Regeln dafür), `messenger_install.py`
    (richtet libmagic und signal-cli ein; Befehl `aquaticy install-messenger`),
    `addons.py` (Add-ons, Rechte).
  - Plugins: `plugins.py`, Vorprüfung für Code- und Security-Review in `review_scan.py`.
  - Secure Pro: `secure_pro.py` (Überwachung, Zeitplan, Aufgaben), `secure_tasks.py`
    (Aufgaben fest auswerten), `secure_packets.py` (nur Paket-Kopfdaten),
    `secure_knowledge.py` (Malware-Wissen), `secure_defense.py` (feste Abwehr-Befehle, laufen
    über `vm_ssh.py` und brauchen immer ein Ja), `secure_chat.py` (Rolle und Werkzeuge).
- `tests/` – je Fassung eine Datei (`test_v1122.py` für 11.2.2), dazu Dateien je Thema.
  `tests/ollama_nachbau.py` ist ein nachgebautes Ollama: Damit lassen sich lokale Modelle
  (ohne Denk-Modus, ohne Werkzeuge, zu wenig Speicher) ohne echtes Ollama prüfen.
- `tools/` – `pruefung.py` (Prüfkette), `rundgang.py` (Oberfläche im Browser),
  `bandit-baseline.json` (geprüfte, bekannte Hinweise), Benchmarks.

## Regeln

- **Sicherheitsregeln nie abschwächen.** Das betrifft netguard, injection,
  aiguard, guardrails, auth, sandbox und die Rückfragen vor folgenreichen
  Aktionen. Ein Feature, das daran vorbei müsste, wird nicht gebaut.
- **Rechts-Leitplanken aus heißt aus** (seit 21.1.2, auf Wunsch des Nutzers, nur Ultra): Dann prüft
  Aquaticy keine Fragen, Antworten, Bilder und Videos, und ein Ausfall der Prüfung sperrt nichts.
  Das gilt auch für die Wortwahl im Chat und bei Coworkern (`web._leitplanken_aus`).
  Es bleiben nur `bilder_chat.gesperrt` und der Stopp klar erkannter Schadsoftware vor der virtual
  machine (`guardrails.BASELINE_TOOLS`). Nicht wieder einbauen, nicht weiter abbauen.
- **Rückfragen (seit 19.1.3, auf Wunsch des Nutzers, Regeln in `aquaticy/rueckfrage.py`):**
  - Immer gefragt wird bei Sicherheitsrelevantem (SSH an Geräte, private Inhalte nach
    außen, GitHub Actions, gelöschte Dateien), bei allem ohne Art und nach fremdem Text
    aus Web oder Mails.
  - Ohne Rückfrage geht nur, was klar in der eigenen Nachricht des Nutzers steht, eine
    gemerkte Antwort im selben Chat (ein Ja nur für wiederholbare Aktionen) oder der Modus
    „Selbstständig“ im Code-Modus. Messenger, Coworker und Secure Pro bekommen das nicht.
  - Im Gespräch mit dem Mikrofon und bei „Wiederholen“ gilt keine Ausnahme (`Toolbox.immer_fragen`,
    seit 21.1.3).
  - Diese Ausnahmen nie erweitern, ohne dass der Nutzer es ausdrücklich will.
- **Tests nie abschwächen, überspringen oder löschen**, um grün zu werden.
  Ändert sich ein Text absichtlich, wird der Test an den neuen Text angepasst;
  ändert sich Verhalten, braucht es einen Grund im Commit.
- **Neue bandit-Hinweise** erst prüfen. Nur ein geprüfter Fehlalarm kommt in die
  Baseline: `bandit -q -r aquaticy -ll -ii -f json -o tools/bandit-baseline.json`
  (danach `metrics` und `generated_at` aus der Datei entfernen).
- **Texte der Oberfläche** stehen deutsch in `aquaticy/webui.html`. Die englische
  Fassung steht im selben File in `const EN = { "deutscher Text": "English" }`;
  der Schlüssel ist der deutsche Text mit zusammengefasstem Leerraum. Wer einen
  Text ändert, ändert beide. Erklärtexte kurz halten; Hinweise zu Einwilligung,
  Datenschutz und Löschen nur mit allen Fakten.
- **Einfache Sprache** (seit 12.4.4 Sol, beide Sprachen): kurze Sätze (höchstens
  15 bis 20 Wörter), aktiv und mit „du“, bekannte Wörter statt Fachwörter (sonst kurz
  erklären), das Wichtigste zuerst, ein Begriff für eine Sache (z. B. immer „Heimnetz“),
  freundlich, ohne „bitte“ in Knöpfen und Hinweisen.
- **Sichtbare Texte** mit echten Umlauten, Kommentare und Bezeichner im Code mit
  ae/oe/ue. Zeilen höchstens 100 Zeichen.
- **Neue Fassung:** `NUMMER` und `NAME` in `tests/test_version.py`, dazu
  `aquaticy/__init__.py`, `pyproject.toml`, `constraints.txt`, README-Titel,
  Rückfall in `webui.html`. Prüfberichte (`TESTREPORT-*.md`) gibt es seit 12.4.4 Sol
  nicht mehr im Repo. `tests/test_version.py` prüft, dass alles zusammenpasst.
- **Leicht bleiben:** Schwere Pakete (LiteLLM, Playwright) erst importieren, wenn
  sie gebraucht werden. Kein neuer Hintergrund-Thread ohne Grund; Abfragen der
  Oberfläche pausieren in versteckten Tabs.

# Hinweise für KI-Agenten

Diese Datei richtet sich an Agenten (Claude Code, Codex & Co.) und an Menschen,
die an Aquaticy arbeiten. Sie sagt, wie man prüft, wo was liegt und was nie
geändert werden darf.

**Seit 19.2.4** liegt Aquaticy-Server im Ordner `server/` des Repos Aquaticy-Ai (vorher ein
eigenes Repo). Alle Befehle hier laufen in `server/`, mit einer eigenen Umgebung (beide Pakete
heißen `aquaticy`). Neue Fassungen der normalen Ausgabe im Hauptordner betreffen den Server
nur, wenn sie hier ausdrücklich nachgezogen werden. Der Workflow liegt im Hauptordner
(`.github/workflows/security.yml`, Job `server`).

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
| `bandit` | Sicherheitsscan, nur neue Hinweise zählen | `bandit -q -r aquaticy -ll -ii -b tools/bandit-baseline.json` |
| `ui-js` | JavaScript der Oberfläche | siehe `tools/pruefung.py` |
| `worker` | Cloudflare-Worker: `erzeugt.js` aktuell, Worker-Tests | `cd worker && npm test` |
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
  - `agent.py` Schleife mit Werkzeugaufrufen, `tools.py` die Werkzeuge,
    `subagents.py`/`master.py` parallele Recherche, `ownservices.py` erkennt Fragen an
    Mails und Kalender (dann ohne Websuche), `standard.py` Aquaticy Standard (ohne Modell).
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
  - `web.py` Server und API, `webui.html` die ganze Oberfläche (HTML, CSS, JS). Daten holt die Seite
    mit `holeDaten(pfad)`: Das scheitert bei einem Fehler des Servers. Sonst gilt dessen Meldung als
    Daten (20.4.1: leere Chatliste, „Der Speicher ist aus“).
  - `cli.py` Kommandozeile, `config.py` Einstellungen.
  - `quanten.py` Quantenrechnen ganz lokal (Qiskit, wenn installiert, sonst eingebauter
    Simulator; nie ein Konto). `aead.py` ruhende Daten mit AES-256-GCM.
  - `zeichensatz.py` macht aus fremden Bytes Text (Seiten, Feeds, Mails, Anhänge). Nie
    `bytes.decode` mit einem Namen aus der Quelle: Manche Zeichensätze halten Python an.
  - Dateien im Chat (seit 20.3.0): `dateien.py` (Namen, Ablage, „als PDF“ erkennen),
    `bloecke.py` (Markdown zerlegen), `pdf_schreiben.py`, `office_schreiben.py` (Word, Excel),
    `schriften/` (für PDFs, mit Lizenzen). Alles ohne fremde Pakete. Der Server gibt sie nur als
    Anhang aus (`web._anhang`), nie zum Anzeigen. `Toolbox.files_allowed` ist nur im Browser und
    im Terminal an.
  - Aquaticy Drive (seit 20.4.0, News 1.6.0): `drive.py` (Schlüssel, Verbindung; nur die Adresse im
    Schlüssel, nie eine Umleitung), `drive_fragen.py` (versteht „aus meinem Drive“, findet Dateien),
    `drive_chat.py` (Ablauf ohne Modell und Werkzeuge für Sprachmodelle). In Aquaticy mit Ultra auch
    `http://localhost` (`config.DRIVE_LOKAL`), in Server und News nie.
    Speichern in Drive fragt immer (`sicher=True`). Was aus Drive kam, ist fremd und privat:
    `Toolbox.privat_gelesen`. Tests: `tests/drive_nachbau.py` antwortet wie das echte Drive.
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
    `zweifaktor.py` (Bestätigung in zwei Schritten), `mailversand.py` (Mails nur über TLS).
  - `addons.py` (Add-ons, Rechte), Plugins: `plugins.py`, Vorprüfung für Code- und
    Security-Review in `review_scan.py`.
  - Secure Pro (nur Fragen): `secure_knowledge.py` (Malware-Wissen), `secure_chat.py` (Rolle
    und Werkzeuge).
  - Seit 16.0.1 gibt es in Aquaticy-Test keine virtual machine, keine Messenger, keinen
    Server-Verbund, kein Auto-Upgrading, keine Coworker, kein Heimnetz, kein Home Assistant,
    kein Lager und keine eigene Domain mehr -- auch nicht im Code.
  - Seit 16.0.2 auch kein Gemeinsames Lernen (`learning.py`, `research.py`), keine Webcams und
    Satellitenbilder und keine Einstellungen unter „Helfer & Grenzen“.
- `worker/` – die Cloudflare-Fassung (JavaScript, `worker/README.md`). `worker/src/erzeugt.js`
  kommt aus `tools/worker_bauen.py` und wird nie von Hand geändert.
- Vercel-Modus (nur Aquaticy-Test): `aquaticy/vercel.py` reicht Anfragen an `web.Handler`
  weiter, `aquaticy/vercel_blob.py` sichert den Datenordner verschlüsselt im Blob-Speicher.
  Sind Postgres-Datenbanken verbunden (Neon, Supabase), teilt `aquaticy/vercel_verbund.py`
  den Ordner in Teile: Konten und Profile je Konto. Der Inhalt liegt im Blob-Speicher
  (Hauptspeicher), die Datenbanken halten Verzeichnis, Spiegel und einen Cache. Tests dazu
  laufen ohne Server; mit `AQUATICY_TEST_POSTGRES` zusätzlich gegen echtes Postgres.
- `tests/` – je Fassung eine Datei (`test_v1122.py` für 11.2.2), dazu Dateien je Thema.
  `tests/ollama_nachbau.py` ist ein nachgebautes Ollama: Damit lassen sich lokale Modelle
  (ohne Denk-Modus, ohne Werkzeuge, zu wenig Speicher) ohne echtes Ollama prüfen.
- `tools/` – `pruefung.py` (Prüfkette), `rundgang.py` (Oberfläche im Browser),
  `bandit-baseline.json` (geprüfte, bekannte Hinweise), Benchmarks.

## Regeln

- **Sicherheitsregeln nie abschwächen.** Das betrifft netguard, injection,
  aiguard, guardrails, auth, sandbox und die Rückfragen vor folgenreichen
  Aktionen. Ein Feature, das daran vorbei müsste, wird nicht gebaut.
- **Rückfragen (seit 19.1.3, auf Wunsch des Nutzers, Regeln in `aquaticy/rueckfrage.py`):**
  - Ohne Rückfrage geht es hier nur bei Terminen, Mail-Entwürfen und Einstellungen. Immer
    gefragt wird bei allem ohne Art (etwa öffentliche Recherche nach privaten
    GitHub-Inhalten) und nach fremdem Text aus Web oder Mails.
  - Ohne Rückfrage geht nur, was klar in der eigenen Nachricht des Nutzers steht, eine
    gemerkte Antwort im selben Chat (ein Ja nur für wiederholbare Aktionen) oder der Modus
    „Selbstständig“ im Code-Modus.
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

"""Die Werkzeuge des Agenten -- allen voran `web_search` und `fetch_page`.

Instagram, Amazon, Branchenbuch oder Ladenwebsite: alles sind Suchtreffer,
die gelesen werden koennen. Es gibt bewusst **keine plattformspezifischen
Scraper**. `find_profiles` ist keine Ausnahme davon, sondern die Regel in
Reinform: es stellt Suchanfragen mit `site:` und liest, was die Suchmaschine
oeffentlich kennt -- kein Durchprobieren von Profiladressen, kein Umgehen
einer Sperre. Was eine Seite nicht hergibt, bleibt beim Titel und dem
Ausschnitt.
"""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aquaticy import metering
from aquaticy.cache import Cache, cache_key
from aquaticy.config import Settings
from aquaticy.fetch import Fetcher, load_rules
from aquaticy.guardrails import SENSITIVE_TOOLS, Guard, event_payload, tool_refusal
from aquaticy.jsonutil import ohne_surrogate
from aquaticy.models import PageResult, Product, SearchResult, domain_of
from aquaticy.queries import MAX_VARIANTS, keywords, mentions_place, variants, with_place
from aquaticy.rueckfrage import ist_ja, ist_nein
from aquaticy.sandbox import CPUS, DISK_GB, MEMORY_MB
from aquaticy.search import (
    OPEN_BACKEND_NAMES,
    SearchError,
    search_broadly,
    search_news,
    search_web,
)

_GITHUB_CHECKOUT_LOCK = threading.Lock()
#: 19.0.2: git-Befehle, die aus der VM zu GitHub wollen (dort gibt es keinen Schluessel).
_GIT_NACH_AUSSEN = re.compile(
    r"\bgit\s+(?:-C\s+\S+\s+)?(?:push|remote\s+(?:add|set-url))\b|\bgh\s+(?:repo|auth|pr)\b")

EventHook = Callable[[str, dict[str, Any]], None]

SpecExtractor = Callable[[str, str], dict[str, str]]

AskHandler = Callable[[str, list[str]], str]
VisualInspector = Callable[[str, str], str]


MAX_QUESTIONS = 2


MAX_BATCH = 5


ASK_GAVE_UP_AFTER = 120.0

#: 20.2.5: Der Schutz privater Angaben kennt alle Notizen. Vorher nur die 50 neuesten vom
#: Merkzettel und 200 aus dem Speicher -- aeltere gingen ohne Rueckfrage hinaus.
ALLE = 100_000




SUBAGENT_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "research_subtasks",
        "description": (
            "Gibt mehrere unabhaengige Teilfragen an Rechercheassistenten ab, die "
            "parallel suchen und lesen. Nutze das, wenn die Anfrage in Teile zerfaellt, "
            "die sich getrennt beantworten lassen -- etwa mehrere Kandidaten, mehrere "
            "Orte oder mehrere Kriterien. Jede Teilfrage muss fuer sich verstaendlich "
            "sein und den noetigen Zusammenhang selbst mitbringen (Ort, Produkt, "
            "Kriterium). Du bekommst je Teilfrage eine Zusammenfassung mit Quellen "
            "zurueck und fasst daraus die Antwort zusammen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "tasks": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "So viele eigenstaendige Teilfragen, wie Assistenten bereitstehen "
                        "-- die Zahl steht im Systemtext. Jede ein ganzer Satz, jede fuer "
                        "sich verstaendlich (Ort, Produkt, Zeitraum, Kriterium), keine "
                        "zwei zum selben Feld."
                    ),
                }
            },
            "required": ["tasks"],
        },
    },
}


# 18.0.0: Code-Helfer. Im Code-Modus mit eingeschalteten Agenten gibt das Hauptmodell nicht nur
# Recherchen ab, sondern auch Arbeit am Code. Die Helfer lesen und schreiben nur Text: kein
# Zugriff auf Dateien, die virtual machine oder das Gespraech -- einbauen tut das Hauptmodell.
MAX_HELPER_TASK_CHARS = 12000

CODE_HELPER_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "code_helpers",
        "description": (
            "Gibt Teilaufgaben an Code-Helfer ab, die parallel arbeiten -- nicht nur Recherche: "
            "einen Teil des Codes schreiben (Funktion, Modul, Test), Code pruefen (Fehler, "
            "Sicherheitsluecken, Randfaelle), einen Fehler eingrenzen oder Doku und APIs "
            "nachschlagen. Nutze das, wenn sich die Arbeit in unabhaengige Teile zerlegen "
            "laesst oder eine zweite Meinung hilft. Die Helfer sehen weder das Gespraech noch "
            "Dateien noch die virtual machine: Gib jedem den noetigen Code und Zusammenhang "
            "mit. Sie aendern nichts -- du bekommst ihre Ergebnisse zurueck und baust sie "
            "selbst ein."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "tasks": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Je Helfer ein Auftrag, fuer sich verstaendlich, mit dem noetigen "
                        "Code und der Sprache. Keine zwei Auftraege zum selben Teil."
                    ),
                }
            },
            "required": ["tasks"],
        },
    },
}

# 18.1.1: Der Advisor -- ein staerkeres Modell, das im Code-Modus einen Plan gibt (advisor.py).
ADVISOR_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "ask_advisor",
        "description": (
            "Fragt den Advisor -- ein staerkeres Modell -- um Rat, wenn du beim Programmieren "
            "feststeckst: ein Fehler kommt immer wieder, ein Ansatz klappt nicht, oder du weisst "
            "nicht weiter. Der Advisor sieht den bisherigen Code-Chat und gibt "
            "dir einen Plan mit Schritten. Er fuehrt nichts aus; du setzt den Plan selbst um und "
            "pruefst ihn. Hoechstens zweimal je Antwort."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "problem": {
                    "type": "string",
                    "description": "Ziel, was du versucht hast, und die Fehlermeldung.",
                }
            },
            "required": ["problem"],
        },
    },
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Sucht im Web und liefert Titel, URL und Snippet je Treffer. "
                "Du kannst in EINEM Aufruf mehrere Formulierungen derselben Frage "
                "mitgeben (Feld 'queries'); die Trefferlisten werden zusammengefuehrt, "
                "und was mehrere Anfragen uebereinstimmend oben haben, steht vorn. "
                "Das kostet nur einen Werkzeugaufruf statt drei. "
                "Schreibe kurze Stichwortanfragen aus drei bis sechs Woertern, keine "
                "ganzen Fragesaetze, und lass das Hauptthema in jeder Variante stehen. "
                "Anfuehrungszeichen erzwingen die genaue Wortfolge, 'site:domain.de' "
                "beschraenkt auf eine Seite. Baue Ort, Stadt oder Region direkt ein, "
                "wenn der Nutzer einen Ort genannt hat."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Die Suchanfrage."},
                    "queries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Weitere Formulierungen derselben Frage (hoechstens zwei "
                            "zusaetzliche). Andere Woerter, anderer Blickwinkel -- nicht "
                            "dieselbe Anfrage zweimal."
                        ),
                    },
                    "count": {
                        "type": "integer",
                        "description": (
                            "Gewuenschte Trefferzahl (1-20). Fuer eine einzelne Tatsache "
                            "reichen 5, zum Vergleichen mehrerer Quellen nimm 10."
                        ),
                    },
                    "country": {
                        "type": "string",
                        "description": "ISO-Laendercode fuer den Ortsfilter, z.B. 'de'.",
                    },
                    "lang": {
                        "type": "string",
                        "description": "ISO-Sprachcode der Ergebnisse, z.B. 'de'.",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_page",
            "description": (
                "Laedt eine Seite und gibt den lesbaren Textinhalt zurueck (Navigation, Werbung "
                "und Cookie-Banner sind entfernt). Bei Produktseiten kommen zusaetzlich "
                "strukturierte Daten (Name, Bild-URL, Preis, Specs) zurueck. "
                "Seiten hinter Paywall, Login oder Captcha werden uebersprungen und mit einem "
                "Grund gemeldet -- dann nimm einfach eine andere Quelle."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Vollstaendige http(s)-URL."},
                },
                "required": ["url"],
            },
        },
    },
]

PUBLIC_VISUAL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "inspect_public_visual",
        "description": (
            "Öffnet ein frei zugängliches Webcam-, Satelliten-, Karten- oder Straßenbild "
            "(oder eine Seite, die es enthält), nimmt einen Schnappschuss und lässt ihn "
            "vom Vision-Modell beschreiben. "
            "Nutze nur öffentliche Quellen und übergib den sichtbaren Sachverhalt, den "
            "du prüfen möchtest. Das Ergebnis ist eine Beobachtung, kein Ereignisnachweis."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Öffentliche http(s)-Adresse."},
                "question": {"type": "string", "description": "Was im Bild geprüft werden soll."},
            },
            "required": ["url", "question"],
        },
    },
}


# 20.0.0: Satellitenbilder und Webcams aus festen offiziellen Quellen (aquaticy/bildquellen.py).
SATELLITE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "satellite_image",
        "description": (
            "Holt ein Satellitenbild für einen Ort und lässt es vom Vision-Modell beschreiben "
            "(NASA GIBS ohne Konto, oder Esri). source: auto (Standard: Sentinel-2 mit 30 m "
            "für kleine Ausschnitte, sonst VIIRS), sentinel2, landsat (30 m, alle paar Tage), "
            "viirs, modis (täglich, 250 m, für Wolken, Rauch, Schnee, Überschwemmung), esri "
            "(sehr scharf, aber ohne Datum und oft alt). Ohne date sucht Aquaticy bei "
            "sentinel2/landsat den klarsten Tag der letzten 30 Tage. Nenne im Ergebnis "
            "Quelle, Aufnahmetag und credit. Erkenne nie Personen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "place": {"type": "string", "description": "Ortsname, wenn lat/lon fehlen."},
                "lat": {"type": "number", "description": "Breite in Grad."},
                "lon": {"type": "number", "description": "Länge in Grad."},
                "source": {"type": "string",
                           "enum": ["auto", "sentinel2", "landsat", "viirs", "modis", "esri"]},
                "date": {"type": "string", "description": "Tag JJJJ-MM-TT (optional)."},
                "size_km": {"type": "number",
                            "description": "Kantenlänge des Ausschnitts in km (optional)."},
                "question": {"type": "string", "description": "Was im Bild geprüft werden soll."},
            },
            "required": ["question"],
        },
    },
}


WEBCAMS_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "webcams_near",
        "description": (
            "Findet die nächsten öffentlichen Webcams aus offiziellen Katalogen von "
            "Verkehrsbehörden (Finnland, London, British Columbia, New York) mit Abstand, "
            "Anbieter, Bildadresse und credit. Mit question prüft das Vision-Modell gleich "
            "das Bild der nächsten Kamera; weitere Bilder prüfst du mit inspect_public_visual. "
            "Gibt es keinen Katalog für den Ort, suche die offizielle Webcam-Seite im Web. "
            "Erkenne nie Personen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "place": {"type": "string", "description": "Ortsname, wenn lat/lon fehlen."},
                "lat": {"type": "number", "description": "Breite in Grad."},
                "lon": {"type": "number", "description": "Länge in Grad."},
                "radius_km": {"type": "number",
                              "description": "Suchradius 1-100 km (Standard 25)."},
                "count": {"type": "integer",
                          "description": "Wie viele Kameras (1-5, Standard 3)."},
                "question": {"type": "string",
                             "description": "Optional: was im Bild der nächsten Kamera "
                                            "zu prüfen ist."},
            },
        },
    },
}


NEWS_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "search_news",
        "description": (
            "Sucht in aktuellen Nachrichten -- fuer Ereignisse, Ankuendigungen und alles, "
            "wo das Datum zaehlt. Jeder Treffer traegt Datum und Quelle im Snippet. "
            "Ohne eigenes Thema (query 'Nachrichten heute') kommen die aktuellen "
            "Schlagzeilen grosser Nachrichtenseiten. Fuer zeitlose Fakten nimm web_search."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Die Suchanfrage."},
                "count": {"type": "integer", "description": "Trefferzahl (1-20, Default 8)."},
            },
            "required": ["query"],
        },
    },
}


PROFILE_SITES: tuple[tuple[str, str], ...] = (
    ("Instagram", "instagram.com"),
    ("LinkedIn", "linkedin.com"),
    ("Facebook", "facebook.com"),
    ("X", "x.com"),
    ("YouTube", "youtube.com"),
    ("Wikipedia", "wikipedia.org"),
    ("TikTok", "tiktok.com"),
    ("Trustpilot", "trustpilot.com"),
    ("kununu", "kununu.com"),
    ("Yelp", "yelp.com"),
    ("GitHub", "github.com"),
    ("Reddit", "reddit.com"),
)


MAX_PROFILE_SITES = 8

PROFILE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "find_profiles",
        "description": (
            "Sucht zu einer Marke, Firma, Einrichtung oder Person alles, was es "
            "ausserhalb der eigenen Website gibt: Instagram, LinkedIn, Facebook, X, "
            "YouTube, Wikipedia, Bewertungsportale. Nimm das IMMER, wenn nach einem "
            "Namen gefragt ist -- oeffentliche Profile stehen oft aktueller da als "
            "die Website (Oeffnungszeiten, Angebote, Neues), und manche Anbieter "
            "haben ueberhaupt nur ein Profil und keine Seite. Danach liest du die "
            "gefundenen Adressen mit `fetch_page`; was sich sperrt, bleibt beim "
            "Titel und dem Ausschnitt -- umgangen wird nichts."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Der Name, moeglichst genau. Ort dazu hilft.",
                },
                "platforms": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Nur diese Plattformen (Instagram, LinkedIn, Facebook, X, "
                        "YouTube, Wikipedia, TikTok, Trustpilot, kununu, Yelp, "
                        "GitHub, Reddit). Leer = die acht ergiebigsten."
                    ),
                },
            },
            "required": ["name"],
        },
    },
}

PLACES_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "local_places",
        "description": (
            "Sucht in der KARTE (OpenStreetMap) statt in einer Suchmaschine: kleine "
            "Laeden, Werkstaetten, Praxen, Vereine, Spielplaetze -- mit Adresse, "
            "Website, Telefon und Oeffnungszeiten. Nimm das immer dann, wenn es um "
            "etwas Oertliches geht und die Websuche nur Portale und Verzeichnisse "
            "ausspuckt: wer keine Website hat oder nichts fuer Suchmaschinen tut, "
            "steht trotzdem in der Karte -- eingetragen von Leuten vor Ort. Die "
            "gefundenen Websites kannst du danach mit `fetch_page` lesen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "what": {
                    "type": "string",
                    "description": (
                        "Was gesucht wird: 'Cafe', 'Fahrradladen', 'Schreiner', "
                        "'Spielplatz' -- oder ein Name, wenn du einen suchst."
                    ),
                },
                "where": {
                    "type": "string",
                    "description": "Der Ort. Leer lassen heisst: der eingestellte Ortsfilter.",
                },
                "radius_km": {
                    "type": "number",
                    "description": "Umkreis in Kilometern (0,2 bis 15). Standard 4.",
                },
            },
            "required": ["what"],
        },
    },
}

CALC_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "calculate",
        "description": (
            "Rechnet einen arithmetischen Ausdruck exakt aus -- Preise pro Einheit, "
            "Durchschnitte, Rabatte, Umrechnungen. Erlaubt: Zahlen (auch 1.099,99), "
            "+ - * / // % ** und Klammern. Rechne NIE selbst im Kopf, benutze dieses "
            "Werkzeug."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "Der Ausdruck, z.B. '(1099 + 1149) / 2'.",
                }
            },
            "required": ["expression"],
        },
    },
}


QUANTUM_CIRCUIT_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "quantum_circuit",
        "description": (
            "Rechnet einen Quanten-Schaltkreis lokal (Qiskit, wenn installiert, sonst ein "
            "eingebauter Simulator; ohne Konto, ohne Cloud). Gibt genaue Wahrscheinlichkeiten, "
            "Messungen und den Schaltkreis als Text zurück; ein Diagramm erscheint von selbst "
            "im Chat. Ein Gatter: {\"gate\": \"h\", \"qubits\": [0]}, {\"gate\": \"cx\", "
            "\"qubits\": [0, 1]}, {\"gate\": \"rx\", \"qubits\": [0], \"params\": [1.5708]}. "
            "Bei cx, crz, ccx ... kommen die Kontroll-Qubits zuerst. Erlaubt: id h x y z s sdg t "
            "tdg sx rx ry rz p cx cy cz swap crx cry crz cp ccx. Gemessen werden am Ende alle "
            "Qubits."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "qubits": {"type": "integer", "description": "1 bis 12."},
                "gates": {
                    "type": "array",
                    "description": "Die Gatter der Reihe nach.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "gate": {"type": "string"},
                            "qubits": {"type": "array", "items": {"type": "integer"}},
                            "params": {"type": "array", "items": {"type": "number"},
                                       "description": "Winkel im Bogenmaß (rx ry rz p crx "
                                       "cry crz cp)."},
                        },
                        "required": ["gate", "qubits"],
                    },
                },
                "shots": {"type": "integer", "description": "Messungen, 1 bis 20000 "
                          "(Standard 1024)."},
            },
            "required": ["qubits", "gates"],
        },
    },
}

QUANTUM_ATOM_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "quantum_atom",
        "description": (
            "Berechnet ein Atom oder H2 lokal und zeigt die Grafik im Chat. Atome: exakte "
            "Orbitale wasserstoffähnlicher Atome (ein Elektron: H, He+, Li2+ ...) mit "
            "Energieniveaus und Spektrallinien; bei mehreren Elektronen rechnet es das Ion mit "
            "einem Elektron und sagt das. \"H2\": Grundzustandsenergie des Wasserstoff-"
            "Moleküls mit VQE (Qiskit oder eingebauter Simulator). Kein Konto, keine Cloud."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "atom": {"type": "string", "description": "Elementsymbol oder Ion, z. B. "
                         "\"H\", \"He+\", \"Li2+\" -- oder \"H2\" für das Molekül."},
                "orbital": {"type": "string", "description": "z. B. 1s, 2s, 2p, 2px, 3dz2, "
                            "3dxy, 4f (Standard 1s)."},
            },
            "required": ["atom"],
        },
    },
}

CREATE_FILE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "create_file",
        "description": (
            "Legt eine Datei in den Chat, die der Nutzer herunterladen kann: Python und anderer "
            "Code, Text, Markdown, CSV, JSON, HTML, PDF (.pdf), Word (.docx) und Excel (.xlsx). "
            "Nimm es immer, wenn der Nutzer eine Datei will ('als PDF', 'eine Python-Datei', 'zum "
            "Herunterladen'). Schreib den ganzen, fertigen Inhalt in content, ohne Vorrede. Fuer "
            "PDF und Word: Markdown (Ueberschriften, Listen, Tabellen, **fett**). Fuer Excel: "
            "eine Markdown-Tabelle oder CSV, Formeln wie =SUM(B2:B5) gehen. Dieselbe Datei noch "
            "einmal ersetzt die alte. Wiederhole den Inhalt danach nicht, sag nur kurz, was in "
            "der Datei steht."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "filename": {"type": "string",
                             "description": "Dateiname mit Endung, zum Beispiel rechner.py oder "
                                            "Kündigung.pdf."},
                "content": {"type": "string", "description": "Der ganze Inhalt der Datei."},
            },
            "required": ["filename", "content"],
        },
    },
}
READ_CHAT_FILE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "read_chat_file",
        "description": (
            "Liest eine Datei, die Aquaticy in diesem Chat erstellt hat -- etwa um sie zu "
            "aendern. Danach create_file mit demselben Namen."
        ),
        "parameters": {
            "type": "object",
            "properties": {"filename": {"type": "string", "description": "Name der Datei."}},
            "required": ["filename"],
        },
    },
}

SCREENSHOT_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "screenshot_page",
        "description": (
            "Macht einen Screenshot einer öffentlichen Webseite und zeigt ihn dem Nutzer im "
            "Chat -- wenn er sehen will, wie eine Seite aussieht. Du selbst siehst das Bild "
            "nicht; für den Inhalt nimm fetch_page."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Öffentliche http(s)-Adresse."},
                "full_page": {"type": "boolean", "description": "Die ganze Seite statt nur "
                              "des sichtbaren Teils (höchstens 6000 Pixel hoch)."},
            },
            "required": ["url"],
        },
    },
}

#: 19.0.0: Die Quanten-Werkzeuge bietet der Agent nur an, wenn es um Quanten geht.
QUANTUM_SCHEMAS = (QUANTUM_CIRCUIT_SCHEMA, QUANTUM_ATOM_SCHEMA)


MEMORY_WRITE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "save_memory",
        "description": (
            "Legt eine Notiz im Langzeitspeicher ab, die in spaeteren Gespraechen wieder "
            "auftaucht. Nimm es fuer Dinge, die laenger gelten: Vorlieben, Wohnort, "
            "Ausstattung, laufende Vorhaben, wichtige Ergebnisse einer Recherche. Nicht "
            "fuer Belangloses und nicht fuer etwas, das gleich wieder veraltet ist. "
            "Schreib in ganzen Saetzen, damit die Notiz spaeter allein verstaendlich ist. "
            "Nur Text -- Bilder und Dateien gehoeren nicht hierher."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Die Notiz, ein bis drei Saetze, aus sich heraus verstaendlich.",
                },
                "topic": {
                    "type": "string",
                    "description": "Ein Stichwort zum Wiederfinden, z.B. 'Wohnort' oder 'Laptop'.",
                },
            },
            "required": ["text"],
        },
    },
}


MESSENGER_SEND_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "messenger_send",
        "description": (
            "Schickt dem Nutzer eine Nachricht in SEINEN EIGENEN Chat auf WhatsApp oder Signal "
            "(\"Nachricht an dich selbst\"). Nimm es, wenn er darum bittet (\"schreib mir das "
            "auf WhatsApp\", \"schick mir die Liste per Signal\"). An andere Personen geht "
            "damit nichts. Schreib den Text fertig ausformuliert, ohne Markdown-Tabellen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "messenger": {"type": "string", "enum": ["whatsapp", "signal", ""],
                              "description": "Leer: der erste gekoppelte Messenger."},
                "text": {"type": "string", "description": "Die Nachricht, höchstens 3000 Zeichen."},
            },
            "required": ["text"],
        },
    },
}


MEMORY_FORGET_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "forget_memory",
        "description": (
            "Loescht eine Notiz aus dem Langzeitspeicher. NUR wenn der Nutzer darum bittet "
            "(\"vergiss das\", \"das stimmt nicht mehr\"). Die id kommt aus recall_memory."
        ),
        "parameters": {
            "type": "object",
            "properties": {"id": {"type": "integer", "description": "id der Notiz."}},
            "required": ["id"],
        },
    },
}


MEMORY_READ_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "recall_memory",
        "description": (
            "Sieht im Langzeitspeicher nach, was du frueher ueber den Nutzer oder ein "
            "Thema festgehalten hast. Nimm es GLEICH ZU BEGINN, wenn die Frage von "
            "persoenlichen Umstaenden abhaengt -- Ort, Ausstattung, Vorlieben, frueher "
            "Besprochenes. Lieber einmal zu viel nachsehen als den Nutzer wiederholt "
            "dasselbe fragen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "Wonach du suchst. Leer lassen zeigt die juengsten Notizen."
                    ),
                }
            },
        },
    },
}


LAN_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "lan_scan",
        "description": (
            "Sieht nach, welche Geraete im eigenen Heimnetz erreichbar sind, und was auf "
            "ihnen laeuft (Weboberflaeche, Drucker, SSH, Home Assistant ...). Benutze es "
            "fuer Fragen wie 'welche Geraete haengen bei mir im Netz', 'laeuft mein "
            "Drucker', 'auf welcher Adresse ist X'. Der Durchlauf dauert einige Sekunden "
            "-- rufe ihn hoechstens einmal je Anfrage auf und arbeite dann mit dem "
            "Ergebnis weiter."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "subnet": {
                    "type": "string",
                    "description": (
                        "Netz wie '192.168.1.0/24'. Leer lassen -- dann nimmt Aquaticy AI das "
                        "eigene. Nur private Netze sind erlaubt."
                    ),
                },
                "thorough": {
                    "type": "boolean",
                    "description": (
                        "Alle bekannten Ports statt der zwoelf haeufigsten. Deutlich "
                        "langsamer, nur wenn der schnelle Durchlauf nichts gefunden hat."
                    ),
                },
            },
        },
    },
}


LAN_HOST_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "lan_check",
        "description": (
            "Prueft EIN Geraet im Heimnetz: antwortet es, und welche Dienste laufen "
            "darauf? Schneller als lan_scan. Nimm es, wenn die Adresse oder der Name "
            "schon bekannt ist ('ist 192.168.1.50 noch da', 'laeuft der Drucker')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "host": {
                    "type": "string",
                    "description": "Adresse oder Name im Netz, z.B. 192.168.1.50 oder nas.local",
                }
            },
            "required": ["host"],
        },
    },
}


HA_STATES_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "ha_states",
        "description": (
            "Liest Zustaende aus Home Assistant: Temperaturen, Lichter, Schalter, "
            "Sensoren, Anwesenheit. Fuer alle Fragen ueber das eigene Haus ('wie warm "
            "ist es im Wohnzimmer', 'ist das Licht an', 'steht die Waschmaschine'). "
            "Ohne Angaben kommt eine Uebersicht der Bereiche -- damit findest du "
            "zuerst heraus, was es ueberhaupt gibt."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "search": {
                    "type": "string",
                    "description": "Suchwort im Namen oder in der Kennung, z.B. 'wohnzimmer'.",
                },
                "domain": {
                    "type": "string",
                    "description": (
                        "Bereich wie light, switch, sensor, binary_sensor, climate, "
                        "cover, lock, media_player, person."
                    ),
                },
            },
        },
    },
}


HA_CALL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "ha_call",
        "description": (
            "Schaltet etwas in Home Assistant, z.B. domain='light', service='turn_on', "
            "entity_id='light.wohnzimmer'. Nimm vorher ha_states, um die genaue Kennung "
            "zu erfahren -- rate sie nie. Die Entitaet muss im genannten Bereich liegen. "
            "Bei Schloessern, Alarmanlagen, Toren, Heizungen, Skripten, Szenen und "
            "Knoepfen wird der Nutzer zusaetzlich gefragt."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "domain": {"type": "string", "description": "Bereich, z.B. light oder switch."},
                "service": {
                    "type": "string",
                    "description": "Dienst, z.B. turn_on, turn_off, toggle.",
                },
                "entity_id": {
                    "type": "string",
                    "description": "Genaue Kennung aus ha_states, z.B. light.kueche.",
                },
                "data": {
                    "type": "object",
                    "description": "Weitere Angaben, z.B. {\"brightness_pct\": 40}.",
                },
            },
            "required": ["domain", "service"],
        },
    },
}


ASK_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "ask_user",
        "description": (
            "Stellt dem Nutzer eine Rueckfrage oder mehrere hintereinander und wartet auf "
            "die Antworten. Benutze "
            "das nur, wenn die Anfrage ohne die Antwort in eine ganz andere Richtung "
            "laufen koennte -- wenn also Budget, Ort, Zweck, Zeitraum oder das gemeinte "
            "Produkt offen sind und die moeglichen Antworten zu voellig verschiedenen "
            "Ergebnissen fuehren. Frag NICHT nach Kleinigkeiten, nicht um dich "
            "abzusichern und nicht nach etwas, das du selbst herausfinden kannst: dann "
            "triff lieber die naheliegende Annahme, sag sie dazu und arbeite weiter. "
            "Frag am besten VOR der Recherche, nicht mittendrin, und hoechstens zweimal "
            "je Anfrage. Brauchst du mehr als eine Angabe (Ort UND Interessen, Budget UND "
            "Zweck), stell sie in EINEM Aufruf mit `questions` -- bis zu fuenf, jede mit "
            "eigenen Antwortmoeglichkeiten; der Nutzer sieht sie nacheinander (1/3, 2/3 ...). "
            "Nicht mehr Fragen als noetig."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": (
                        "Die Rueckfrage, ein einzelner klarer Satz. Bei mehreren Fragen "
                        "`questions` benutzen und dies weglassen."
                    ),
                },
                "questions": {
                    "type": "array",
                    "maxItems": 5,
                    "description": (
                        "Mehrere Rueckfragen hintereinander, wenn mehr als eine Angabe "
                        "fehlt. Jede: {question, options}."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {"type": "string"},
                            "options": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["question"],
                    },
                },
                "options": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Zwei bis vier Antwortmoeglichkeiten zum Anklicken, jeweils "
                        "wenige Woerter. Nur angeben, wenn es wirklich abgrenzbare "
                        "Moeglichkeiten gibt -- sonst weglassen."
                    ),
                },
            },
            "required": [],
        },
    },
}


MEMORY_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "remember",
        "description": (
            "Schreibt eine kurze Notiz auf den dauerhaften Merkzettel des Nutzers -- er "
            "gilt ueber Sitzungen hinweg. Benutze es NUR, wenn der Nutzer ausdruecklich "
            "darum bittet (\"merk dir\", \"notier dir\"), nie von dir aus."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Die Notiz, ein bis zwei Saetze."}
            },
            "required": ["text"],
        },
    },
}


CALENDAR_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "calendar_events",
        "description": (
            "Liest Termine aus dem Google Kalender des Nutzers -- nur lesend, "
            "es wird nie etwas eingetragen oder geaendert. Nimm das fuer Fragen "
            "nach Terminen ('was habe ich morgen vor', 'wann ist der Zahnarzt') "
            "und um Zeitangaben einzuordnen, bevor du im Web suchst."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "Wie viele Tage im Voraus (1-365, Default 7).",
                },
                "query": {
                    "type": "string",
                    "description": "Optionaler Suchbegriff im Titel oder Ort.",
                },
                "count": {"type": "integer", "description": "Hoechstzahl Termine (1-20)."},
            },
        },
    },
}

MAIL_SEARCH_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "mail_search",
        "description": (
            "Sucht in den Mails des Nutzers und liefert Absender, Betreff, Datum "
            "und die ersten Zeilen -- nur lesend, es wird nie etwas verschickt, "
            "beantwortet oder geloescht. Die Anfrage nutzt die Gmail-Syntax: "
            "'from:dhl', 'subject:Rechnung', 'newer_than:7d', 'is:unread', "
            "'has:attachment'. Fuer den vollen Text danach mail_read benutzen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Gmail-Suchanfrage."},
                "count": {"type": "integer", "description": "Hoechstzahl Mails (1-20)."},
            },
        },
    },
}

MAIL_READ_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "mail_read",
        "description": (
            "Liest den Text einer einzelnen Mail. Die Kennung kommt aus "
            "mail_search."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "message_id": {"type": "string", "description": "Kennung aus mail_search."},
            },
            "required": ["message_id"],
        },
    },
}


CALENDAR_ADD_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "calendar_add",
        "description": (
            "Traegt einen Termin in den Hauptkalender des Nutzers ein. Vor dem "
            "Eintragen wird der Nutzer gefragt -- ein missverstandener Satz soll "
            "keinen Termin erfinden. Zeiten als ISO-8601 in Ortszeit: "
            "'2026-09-08T14:00:00'. Fuer einen ganzen Tag nur das Datum "
            "('2026-09-08') und whole_day=true. Fehlt dir eine Angabe (welcher "
            "Tag? wie lange?), frag mit ask_user nach, statt sie zu erfinden."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Der Titel des Termins."},
                "start": {"type": "string", "description": "Anfang, ISO-8601."},
                "end": {
                    "type": "string",
                    "description": ("Ende, ISO-8601. Leer = eine Stunde. Bei ganzen Tagen "
                                    "der letzte Tag (einschliesslich)."),
                },
                "description": {"type": "string", "description": "Notiz zum Termin."},
                "location": {"type": "string", "description": "Ort."},
                "whole_day": {"type": "boolean", "description": "Ganztaegig?"},
            },
            "required": ["summary", "start"],
        },
    },
}

CALENDAR_EDIT_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "calendar_edit",
        "description": (
            "Aendert einen bestehenden Termin. Die Kennung kommt aus "
            "calendar_events -- such den Termin also erst, statt zu raten. "
            "Angegeben wird nur, was sich aendern soll; alles andere bleibt. "
            "Auch hier wird der Nutzer vorher gefragt."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "event_id": {"type": "string", "description": "Kennung aus calendar_events."},
                "summary": {"type": "string"},
                "start": {"type": "string", "description": "Neuer Anfang, ISO-8601."},
                "end": {"type": "string", "description": "Neues Ende, ISO-8601. Bei ganzen "
                        "Tagen der letzte Tag (einschliesslich)."},
                "description": {"type": "string"},
                "location": {"type": "string"},
                "whole_day": {"type": "boolean"},
            },
            "required": ["event_id"],
        },
    },
}

MAIL_DRAFT_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "mail_draft",
        "description": (
            "Legt einen Mail-ENTWURF in Gmail an. Verschickt wird nichts -- dafuer "
            "fehlen Aquaticy die Rechte, nicht nur der Wille; der Entwurf steht "
            "danach in Gmail unter 'Entwuerfe' und geht erst hinaus, wenn ein "
            "Mensch auf Senden drueckt. Sag das dem Nutzer auch so. Vor dem "
            "Anlegen wird gefragt."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "Empfaenger, kann leer bleiben."},
                "subject": {"type": "string", "description": "Betreff."},
                "body": {"type": "string", "description": "Der Text der Mail."},
                "cc": {"type": "string", "description": "Kopie an."},
            },
            "required": ["subject", "body"],
        },
    },
}

GOOGLE_WRITE_SCHEMAS: tuple[dict[str, Any], ...] = (
    CALENDAR_ADD_SCHEMA,
    CALENDAR_EDIT_SCHEMA,
    MAIL_DRAFT_SCHEMA,
)


STORAGE_FIND_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "storage_find",
        "description": (
            "Sucht im Lager des Nutzers nach einem Artikel -- ueber die Nummer "
            "('B42', auch Teiltreffer wie 'B4') oder den Namen. Jeder Treffer nennt "
            "den vollen Ort: Raum, Moebel, Artikelnummer und Bestand. Nimm das fuer "
            "Fragen wie 'wo liegt das Ladekabel' oder 'wie viele Schrauben habe ich'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Artikelnummer oder Name."},
                "limit": {"type": "integer", "description": "Hoechstzahl Treffer (1-50)."},
            },
            "required": ["query"],
        },
    },
}

STORAGE_BROWSE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "storage_browse",
        "description": (
            "Sieht sich das Lager an, ohne zu suchen. Ohne Angabe kommen die Raeume "
            "mit ihren Kennzahlen; mit 'room_id' die Moebel darin; mit "
            "'furniture_id' die Artikel darin. So findest du die Kennungen, die du "
            "zum Anlegen oder Aendern brauchst -- rate sie nie."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "room_id": {"type": "integer", "description": "Kennung eines Raums."},
                "furniture_id": {"type": "integer", "description": "Kennung eines Moebels."},
            },
        },
    },
}

STORAGE_ADD_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "storage_add",
        "description": (
            "Legt etwas im Lager an: einen Artikel in einem Moebel (mit "
            "'furniture_id'), ein Moebel in einem Raum (mit 'room_id'), oder einen "
            "Raum (nur mit 'name'). Die Artikelnummer vergibt der Server, nie du. "
            "Hol dir die Kennungen vorher mit storage_browse."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Name des neuen Eintrags."},
                "furniture_id": {
                    "type": "integer",
                    "description": "In dieses Moebel -- ergibt einen Artikel.",
                },
                "room_id": {
                    "type": "integer",
                    "description": "In diesen Raum -- ergibt ein Moebel.",
                },
                "quantity": {"type": "integer", "description": "Anfangsbestand (Default 1)."},
            },
            "required": ["name"],
        },
    },
}

STORAGE_EDIT_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "storage_edit",
        "description": (
            "Aendert einen vorhandenen Artikel: 'name' benennt ihn um, 'quantity' "
            "setzt den Bestand auf einen Wert, 'delta' zaehlt hoch oder runter "
            "(-1 = einer entnommen). Nimm 'delta', wenn etwas dazukommt oder "
            "weggeht, und 'quantity' nur beim Nachzaehlen -- sonst ueberschreibst "
            "du, was jemand anderes gerade geaendert hat. Geloescht wird nie."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "item_id": {"type": "integer", "description": "Kennung aus storage_find."},
                "name": {"type": "string", "description": "Neuer Name."},
                "quantity": {"type": "integer", "description": "Bestand auf diesen Wert setzen."},
                "delta": {"type": "integer", "description": "Bestand um diesen Wert aendern."},
            },
            "required": ["item_id"],
        },
    },
}


VM_RUN_DESCRIPTION = (
    "Fuehrt einen Shell-Befehl in der abgeschotteten virtual machine aus und gibt "
    "Ausgabe und Rueckgabewert zurueck. Dort darfst du alles: Dateien anlegen, "
    "Programme starten, Tests laufen lassen. {netz}, {memory_mb} MB "
    "Arbeitsspeicher, {cpus} {kern_wort} und {disk_gb} GB Platte unter /work. "
    "Nutze es, um deinen Code wirklich auszuprobieren, statt zu behaupten, er laufe."
)


VM_NET_OFF = "Es gibt KEIN Netz (kein pip install, kein curl)"
VM_NET_USER = (
    "Es gibt Internet, aber kein Heimnetz (User mode) -- pip install und curl gehen"
)

VM_NET_INTERNET = (
    "Es gibt Internet, aber kein Heimnetz -- pip install und curl gehen"
)

VM_NET_LAN = (
    "Es gibt Internet und das lokale Netz (vom Nutzer freigegeben) -- pip install, curl "
    "und Geraete im Haus gehen"
)

VM_RUN_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "vm_run",
        "description": VM_RUN_DESCRIPTION.format(
            netz=VM_NET_OFF, memory_mb=MEMORY_MB, cpus=CPUS,
            kern_wort="Prozessorkern" if CPUS == 1 else "Prozessorkerne", disk_gb=DISK_GB
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "Der Befehl, z.B. 'python loesung.py' oder 'pytest -q'.",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Sekunden, 180 bis 600. Ohne Angabe 180. Nimm 600 fuer "
                                   "grosse Downloads, git clone mit Unterprojekten und langes "
                                   "Kompilieren. Was nicht von selbst endet (ein Server), "
                                   "startest du mit & oder mit 'timeout 10 ...'.",
                },
            },
            "required": ["command"],
        },
    },
}

VM_WRITE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "vm_write",
        "description": (
            "Legt eine Datei in der virtual machine an oder ueberschreibt sie. Pfade liegen "
            "unter /work. So bringst du deinen Code hinein, bevor du ihn ausfuehrst."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "z.B. 'loesung.py'."},
                "text": {"type": "string", "description": "Der vollstaendige Inhalt."},
            },
            "required": ["path", "text"],
        },
    },
}

VM_READ_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "vm_read",
        "description": "Liest eine Datei aus der virtual machine (unter /work).",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
}

VM_IMAGE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "vm_show_image",
        "description": (
            "Zeigt dem Nutzer ein Bild aus der virtual machine im Chat: eine Bilddatei unter "
            "/work (PNG, JPEG, GIF, WebP, BMP -- etwa ein Diagramm, das dein Programm "
            "gespeichert hat) oder, ohne path, den Bildschirm der virtual machine (nur im "
            "User mode). Du selbst siehst das Bild dabei nicht."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Bilddatei unter /work; leer = "
                         "Bildschirm."},
                "title": {"type": "string", "description": "Kurzer Titel (höchstens 80 "
                          "Zeichen)."},
            },
        },
    },
}

VM_SEND_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "vm_send_file",
        "description": (
            "Legt eine Datei aus der virtual machine (unter /work) in den Chat, damit der Nutzer "
            "sie herunterladen kann: etwa eine PDF, Excel-Datei, ein Bild oder ZIP, das dein "
            "Programm erzeugt hat. Hoechstens 25 MB. Fuer reinen Text nimm create_file."
        ),
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Datei unter /work."}},
            "required": ["path"],
        },
    },
}

VM_FILES_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "vm_files",
        "description": (
            "Listet auf, was in der virtual machine liegt -- Pfad und Groesse. Anhaenge des "
            "Nutzers landen unter /work/eingang. Was du unter /work ablegst, kann der "
            "Nutzer sich herunterladen; sag ihm also, wie die Datei heisst."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Ordner, Standard /work.",
                }
            },
        },
    },
}


BLENDER_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "blender_run",
        "description": (
            "Fuehrt ein Python-Skript headless in Blender aus (die bpy-API) und "
            "erstellt oder bearbeitet damit ein 3D-Design: Modelle, Szenen, "
            "Materialien, Renderings. Das Skript landet als Datei in der virtual machine "
            "und startet dann mit 'blender --background --python <datei>'. "
            "Schreib normalen bpy-Code hinein, z.B. bpy.ops.mesh.primitive_cube_add(...), "
            "bpy.ops.wm.save_as_mainfile(filepath='/work/design.blend'), oder fuers "
            "Rendern bpy.context.scene.render.filepath = '/work/bild.png' gefolgt von "
            "bpy.ops.render.render(write_still=True). Fertige Dateien liegen danach "
            "unter /work -- mit vm_files findest du sie, der Nutzer kann sie sich "
            "herunterladen. Blender braucht mehr Rechenleistung als ein Skript: bei "
            "der Groesse der virtual machine 'normal' kann ein Rendering am Zeitlimit oder am "
            "Speicher scheitern, 'plus' (Einstellungen -> virtual machine) schafft mehr. "
            "Blender ist nur da, wenn die virtual machine mit einem Blender-faehigen Abbild "
            "laeuft -- fehlt es, kommt 'command not found' zurueck, dann sag dem "
            "Nutzer, dass dafür ein anderes Abbild der virtual machine noetig ist."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "script": {
                    "type": "string",
                    "description": "Vollstaendiger bpy-Python-Code, der in Blender laeuft.",
                },
                "filename": {
                    "type": "string",
                    "description": (
                        "Dateiname fuer das Skript, z.B. 'design.py'. Standard 'design.py'."
                    ),
                },
                "timeout": {
                    "type": "integer",
                    "description": (
                        "Sekunden, 180 bis 600. Standard 300 -- Rendern braucht "
                        "laenger als ein gewoehnlicher Befehl."
                    ),
                },
            },
            "required": ["script"],
        },
    },
}


#: Bilder und Videos, siehe bilder_chat.WERKZEUGE.
MEDIEN_WERKZEUGE = ("create_image", "create_video", "edit_image", "create_audio")

WORK_TOOLS: dict[str, str] = {
    "secure_advisories": "suche", "secure_read_advisory": "seite",
    "secure_ssh": "werkstatt", "secure_defend": "werkstatt",
    "web_search": "suche", "search_news": "suche", "local_places": "suche",
    "find_profiles": "suche", "weather": "suche", "github": "suche", "github_write": "suche",
    "fetch_page": "seite", "inspect_public_visual": "seite", "read_feeds": "seite",
    "satellite_image": "seite", "webcams_near": "seite",
    "news_tagesschau": "suche", "wikipedia": "suche", "currency": "suche",
    "holidays": "suche", "maps_route": "suche", "maps_departures": "suche",
    "vm_run": "werkstatt", "blender_run": "werkstatt", "lan_ssh": "werkstatt",
    "vm_write": "datei", "vm_read": "datei", "vm_files": "datei", "vm_show_image": "datei",
    "vm_send_file": "datei", "create_image": "datei", "create_video": "datei",
    "edit_image": "datei", "create_audio": "datei",
    "screenshot_page": "seite",
    "desktop_look": "desktop", "desktop_click": "desktop", "desktop_type": "desktop",
    "desktop_key": "desktop", "desktop_open": "desktop", "desktop_scroll": "desktop",
    "desktop_windows": "desktop",
}


UNTRUSTED_SOURCES = frozenset({
    "web_search", "search_news", "fetch_page", "inspect_public_visual", "find_profiles",
    "screenshot_page", "satellite_image", "webcams_near",
    "local_places", "github", "github_write", "weather", "read_feeds", "mail_search",
    "mail_read",
    "news_tagesschau", "wikipedia", "currency", "holidays", "maps_route", "maps_departures",
    "calendar_events", "desktop_look", "desktop_windows", "research_subtasks", "code_helpers",
    "ask_advisor",

    "vm_run", "vm_read", "vm_files", "blender_run", "ha_states", "lan_ssh",
    "secure_status", "secure_scan", "secure_inspect", "secure_advisories", "secure_read_advisory",
    "secure_devices", "secure_findings", "secure_ssh", "secure_defend", "secure_nmap",
})


#: Was hierueber kommt, stammt aus dem Aquaticy Drive des Nutzers: privat und zugleich fremd.
DRIVE_QUELLEN = frozenset({"drive_files", "drive_read", "drive_get"})
UNTRUSTED_SOURCES |= DRIVE_QUELLEN

#: 20.4.0: Nach diesen Quellen fragt Aquaticy vor jeder oeffentlichen Suche ("Nach ...", "... wurden
#: gelesen", englisch). Der Name steht auch im Verlauf, damit es nach dem Wiederoeffnen gilt.
PRIVATE_QUELLEN: dict[str, tuple[str, str, str]] = {
    "Drive": ("Dateien aus dem Drive", "Dateien aus deinem Drive", "Files from your Drive were"),
    "GitHub": ("privaten GitHub-Inhalten", "Private GitHub-Inhalte", "Private GitHub content was"),
}


#: So viel Text zeigt eine Rueckfrage hoechstens. Gekuerzt wird nie: Sonst sagt der Mensch Ja zu
#: etwas, das er nicht sieht.
MAX_GEZEIGT = 20_000


CONFIRM_AFTER_UNTRUSTED: dict[str, str] = {
    "ha_call": "im Haus etwas schalten",
    "change_setting": "eine Einstellung ändern",
    "storage_add": "etwas in der Lagerverwaltung anlegen",
    "storage_edit": "etwas in der Lagerverwaltung ändern",
    "remember": "sich etwas dauerhaft merken",
    "save_memory": "etwas im Speicher ablegen",
    "forget_memory": "etwas aus dem Speicher löschen",
    "messenger_send": "dir eine Nachricht per WhatsApp oder Signal schicken",

    "lan_scan": "das Heimnetz durchsuchen",
    "lan_check": "ein Gerät im Heimnetz abfragen",
    "create_file": "eine Datei in den Chat legen, die Windows beim Doppelklick startet",
    "vm_send_file": "eine Datei in den Chat legen, die Windows beim Doppelklick startet",
}
CONFIRM_ENGLISCH: dict[str, str] = {
    "ha_call": "switch something in your home",
    "change_setting": "change a setting",
    "storage_add": "add something to the storage list",
    "storage_edit": "change something in the storage list",
    "remember": "remember something for good",
    "save_memory": "save something to memory",
    "forget_memory": "delete something from memory",
    "messenger_send": "send you a message on WhatsApp or Signal",
    "lan_scan": "search the home network",
    "lan_check": "check a device in the home network",
    "create_file": "put a file into the chat that Windows runs on a double-click",
    "vm_send_file": "put a file into the chat that Windows runs on a double-click",
}

SSH_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "lan_ssh",
        "description": (
            "OpenSSH in der freigegebenen VM zum eigenen Heimnetz. action=key erzeugt "
            "einen VM-Schluessel und zeigt nur den oeffentlichen Teil. Der Nutzer traegt "
            "ihn am Zielgeraet ein. action=inspect liest oeffentliche Hostschluessel ohne "
            "Anmeldung. action=run braucht host, user, command und server_key aus inspect. "
            "Der Nutzer prueft den SHA256-Fingerabdruck am Geraet und bestaetigt jeden Befehl. "
            "Keine Passwoerter oder privaten Schluessel im Chat. Nur private IPv4-Adressen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["key", "inspect", "run"]},
                "host": {"type": "string", "description": "Private IPv4-Adresse aus lan_check."},
                "user": {"type": "string", "description": "SSH-Nutzer am eigenen Geraet."},
                "command": {"type": "string", "description": "Genau ein freizugebender Befehl."},
                "server_key": {"type": "string", "description": "Oeffentlicher Hostschluessel."},
                "key_file": {"type": "string",
                             "description": "VM-Datei, Standard /work/.ssh/id_ed25519."},
                "port": {"type": "integer", "description": "Standard 22."},
                "timeout": {"type": "integer", "description": "1 bis 120 Sekunden, Standard 30."},
            },
            "required": ["action"],
        },
    },
}


VM_SCHEMAS: tuple[dict[str, Any], ...] = (
    VM_RUN_SCHEMA,
    VM_WRITE_SCHEMA,
    VM_READ_SCHEMA,
    VM_FILES_SCHEMA,
    VM_IMAGE_SCHEMA,
    BLENDER_SCHEMA,
)


DESKTOP_SCHEMAS: tuple[dict[str, Any], ...] = (
    {
        "type": "function",
        "function": {
            "name": "desktop_look",
            "description": (
                "Sieht auf den Bildschirm der virtual machine (User mode, 1280x800). Du bekommst "
                "eine Beschreibung: welches Fenster vorn ist, der sichtbare Text, die "
                "bedienbaren Elemente mit Koordinaten, dazu die Liste der Fenster. Der "
                "Nutzer sieht das Bild im Chat. Nimm es am Anfang und nach jedem Schritt, "
                "dessen Ergebnis du nicht sicher kennst."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "Worauf du achten willst, z.B. 'Ist die Seite geladen?'.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_click",
            "description": (
                "Klickt mit der Maus. Am besten mit 'target': beschreib in Worten, was du "
                "anklicken willst ('Knopf Speichern unten rechts', 'Link Impressum') -- "
                "die Stelle wird auf dem Bildschirm gesucht. Oder mit x und y. Vor jedem "
                "Klick wird geprueft, was er ausloest: Absenden, Kaufen und Loeschen gehen "
                "nur nach Rueckfrage beim Nutzer (das Werkzeug fragt selbst); Anmelden, "
                "Captchas und 'Alle akzeptieren' gehen nie."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Was angeklickt werden soll."},
                    "x": {"type": "integer", "description": "0 bis 1279, nur ohne target."},
                    "y": {"type": "integer", "description": "0 bis 799, nur ohne target."},
                    "button": {"type": "string", "description": "left (Standard), right, middle."},
                    "double": {"type": "boolean", "description": "Doppelklick."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_type",
            "description": (
                "Tippt Text in das gerade aktive Feld -- vorher hineinklicken. Keine "
                "Passwoerter, keine Zahlungsdaten (wird geprueft und abgelehnt). "
                "Zeilenumbrueche nur in Dokumente und das Terminal; fuer Enter nimm "
                "desktop_key('Return'). Laengere Texte besser mit vm_write als Datei "
                "anlegen und im Programm oeffnen."
            ),
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_key",
            "description": (
                "Drueckt Tasten, nacheinander: 'Return', 'Tab', 'Escape', 'ctrl+l' "
                "(Adresszeile im Browser), 'ctrl+s', 'alt+F4', 'Page_Down'. Vor Enter und "
                "Leertaste wird geprueft wie vor einem Klick."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "keys": {
                        "type": "string",
                        "description": "Eine oder mehrere Tasten, durch Leerzeichen getrennt.",
                    }
                },
                "required": ["keys"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_scroll",
            "description": "Scrollt mit dem Mausrad, Standard in der Bildschirmmitte.",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "description": "down, up, left, right."},
                    "amount": {"type": "integer", "description": "Schritte, 1 bis 30."},
                    "x": {"type": "integer"},
                    "y": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_open",
            "description": (
                "Oeffnet ein Programm in der virtual machine: browser (mit target = Webadresse), "
                "writer, calc, impress (LibreOffice), editor, dateien, terminal, grafik "
                "(GIMP). Bei den anderen darf target eine Datei unter /work sein.%(addons)s"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "app": {"type": "string"},
                    "target": {"type": "string", "description": "Adresse oder Datei."},
                },
                "required": ["app"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desktop_windows",
            "description": (
                "Listet die offenen Fenster (ID, Programm, Titel) und das aktive -- ohne "
                "Bild, also schnell. Mit window_id holst du ein Fenster nach vorn."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "window_id": {
                        "type": "string",
                        "description": "Nach vorn holen, z.B. 0x0040001a.",
                    }
                },
            },
        },
    },
)


def vm_schemas_for(settings: Any) -> tuple[dict[str, Any], ...]:
    """Die Werkzeuge der virtual machine, mit den tatsaechlichen Grenzen im Text.

    Die Zahlen in `vm_run` haengen von der gewaehlten Groesse der virtual machine ab
    (normal/plus, siehe AQUATICY_VM_SIZE) -- ein Werkzeugtext mit falschen
    Zahlen waere schlimmer als gar keiner, das Modell plant damit, wie viel
    es sich leisten kann.
    """
    import copy

    cpus = max(1, int(getattr(settings, "vm_cpus", CPUS) or CPUS))
    memory_mb = max(1, int(getattr(settings, "vm_memory_mb", MEMORY_MB) or MEMORY_MB))
    disk_gb = max(1, int(getattr(settings, "vm_disk_gb", DISK_GB) or DISK_GB))
    user_mode = bool(getattr(settings, "vm_user_mode", False))

    schemas = list(copy.deepcopy(VM_SCHEMAS + (DESKTOP_SCHEMAS if user_mode else ())))
    if getattr(settings, "vm_lan", False) and getattr(settings, "lan_enabled", False):
        schemas.append(copy.deepcopy(SSH_SCHEMA))
    from aquaticy import addons

    aktiv = addons.active_ids(settings) if getattr(settings, "data_dir", None) else []
    if user_mode and "blender" not in aktiv:
        schemas = [s for s in schemas if s["function"]["name"] != "blender_run"]
    apps = addons.desktop_apps(settings) if user_mode and aktiv else []
    zusatz = (
        " Add-ons (ohne target, Anmeldung macht der Nutzer selbst): " + ", ".join(apps) + "."
        if apps else ""
    )
    for schema in schemas:
        if schema["function"]["name"] == "desktop_open":
            schema["function"]["description"] = schema["function"]["description"] % {
                "addons": zusatz
            }
        if schema["function"]["name"] == "vm_run":
            schema["function"]["description"] = VM_RUN_DESCRIPTION.format(
                netz=(VM_NET_LAN if getattr(settings, "vm_lan", False)
                      else VM_NET_USER if user_mode
                      else VM_NET_INTERNET if getattr(settings, "vm_internet", False)
                      else VM_NET_OFF),
                memory_mb=memory_mb,
                cpus=cpus,
                kern_wort="Prozessorkern" if cpus == 1 else "Prozessorkerne",
                disk_gb=disk_gb,
            )
    return tuple(schemas)


GITHUB_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "github",
        "description": (
            "Liest bei GitHub mit dem Konto des Nutzers (aendern: github_write). "
            "action: ich (wer bin ich), repos (eigene Repos), repo, issues, issue, pulls, "
            "pull (Dateien und Patches), datei (path, ref, start_line, max_lines), "
            "baum (Dateibaum), branches, review (Codeauszuege eines festen Commits; "
            "bei PRs number angeben), commits (ref, path, page), commit (ref = SHA: "
            "Nachricht und Patches), vergleich (base...ref), suche (nur Issues/PRs, kein "
            "Code: Code liest du mit baum und datei). "
            "repo ohne Besitzer sucht in den eigenen Repos. Kommt ein error, gib Ursache und "
            "Loesung daraus woertlich weiter, statt selbst zu raten. Zum Codepruefen zuerst "
            "review, danach fehlenden Kontext mit datei nachlesen. repo als 'besitzer/name' "
            "oder GitHub-URL. page fuer weitere Ergebnisse. Private Inhalte nie ungefragt "
            "in oeffentliche Suchanfragen uebernehmen. Keine vollstaendige Pruefung behaupten. "
            "Nenne nur Dateien und Befunde, die ein Ergebnis wirklich zeigt; erfinde keine. "
            "Fehlt eine Datei, schau im baum nach dem Ersatz (z.B. pyproject.toml statt "
            "requirements.txt), bevor du etwas als Mangel meldest."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["ich", "repos", "repo", "issues", "issue",
                           "pulls", "pull", "datei", "commits", "commit", "vergleich", "suche",
                           "baum", "branches", "review"]},
                "base": {"type": "string",
                         "description": "Basis fuer vergleich, z.B. der Standard-Branch."},
                "repo": {"type": "string"},
                "number": {"type": "integer"},
                "path": {"type": "string"},
                "ref": {"type": "string",
                        "description": "Branch, Tag oder SHA. Weglassen = Standard-Branch; "
                                       "nie main raten."},
                "state": {"type": "string", "description": "open, closed oder all."},
                "query": {"type": "string"},
                "page": {"type": "integer", "minimum": 1, "maximum": 1000},
                "start_line": {"type": "integer", "minimum": 1},
                "max_lines": {"type": "integer", "minimum": 1, "maximum": 400},
                "recursive": {"type": "boolean"},
                "paths": {"type": "array", "maxItems": 6, "items": {"type": "string"}},
            },
            "required": ["action"],
        },
    },
}

GITHUB_WRITE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "github_write",
        "description": (
            "Aendert bei GitHub wie Codex: checkout holt repo (ref) als Ordner dir in die VM "
            "(nur im Code-Chat mit VM; der Schluessel bleibt draussen). Dort mit vm_run/"
            "vm_write aendern und testen. push committet alle Aenderungen im Ordner und pusht "
            "sie auf branch (Standard: neuer aquaticy/...-Branch). push geht auch fuer einen "
            "eigenen Ordner in /work ohne checkout (etwa ein neues Projekt): seine Dateien "
            "kommen auf einen eigenen Branch, danach pull_request. Nie git push in der VM: "
            "dort gibt es keinen GitHub-Zugang. Ohne VM: commit mit files "
            "[{path, content} oder {path, delete: true}]. branch legt einen Branch an, "
            "pull_request oeffnet einen PR (title, body, branch, base), comment schreibt zu "
            "number. Jeder Schritt fragt den Nutzer, ausser der Auftrag stand genau so in "
            "seiner Nachricht. Unklar? ask_first=true. Nie force, nie auf den Standard-Branch, "
            "kein Mergen, keine GitHub Actions, nie Schluessel oder Passwoerter in Dateien."),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["checkout", "branch", "commit", "push",
                                                      "pull_request", "comment"]},
                "repo": {"type": "string"},
                "ref": {"type": "string", "description": "Was checkout holt (Standard: "
                                                         "Standard-Branch)."},
                "dir": {"type": "string", "description": "Ordnername in /work."},
                "branch": {"type": "string"},
                "base": {"type": "string"},
                "message": {"type": "string"},
                "files": {"type": "array", "maxItems": 20, "items": {
                    "type": "object", "properties": {
                        "path": {"type": "string"}, "content": {"type": "string"},
                        "delete": {"type": "boolean"}}, "required": ["path"]}},
                "title": {"type": "string"},
                "body": {"type": "string"},
                "draft": {"type": "boolean"},
                "number": {"type": "integer"},
                "ask_first": {"type": "boolean", "description": (
                    "true = den Nutzer auf jeden Fall fragen (wenn der Auftrag unklar ist).")},
            },
            "required": ["action", "repo"],
        },
    },
}

WEATHER_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "weather",
        "description": (
            "Aktuelles Wetter und Vorhersage (1-7 Tage) fuer einen Ort, von Open-Meteo. "
            "Nimm das statt einer Websuche, wenn nach Wetter, Regen, Temperatur oder Wind "
            "gefragt wird. place z.B. 'Bremen' oder 'Paris, Frankreich'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "place": {"type": "string"},
                "days": {"type": "integer", "description": "1 bis 7, Standard 3."},
            },
            "required": ["place"],
        },
    },
}

FEEDS_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "read_feeds",
        "description": (
            "Liest die RSS-/Atom-Feeds, die der Nutzer im Add-on eingetragen hat -- "
            "neueste zuerst. Mit query nur Eintraege, in denen eines der Woerter vorkommt. "
            "Fuer 'was gibt es Neues in meinen Feeds/Quellen'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "description": "Hoechstens 40, Standard 15."},
            },
        },
    },
}


TAGESSCHAU_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "news_tagesschau",
        "description": (
            "Aktuelle Meldungen der Tagesschau. Ohne query: die neuesten, optional nach "
            "topic (inland, ausland, wirtschaft, sport, wissen, investigativ). Mit query: "
            "Suche in den Meldungen. Fuer 'was ist heute passiert', 'Nachrichten zu ...'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {"type": "string"},
                "query": {"type": "string"},
                "limit": {"type": "integer", "description": "Hoechstens 20, Standard 10."},
            },
        },
    },
}

WIKIPEDIA_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "wikipedia",
        "description": (
            "Schlaegt einen Begriff in der Wikipedia nach und gibt die Kurzfassung des "
            "besten Artikels samt Link. Nimm das fuer Definitionen, Personen des oeffentlichen "
            "Lebens, Orte, Geschichte -- schneller als eine Websuche."
        ),
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
}

CURRENCY_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "currency",
        "description": (
            "Rechnet Waehrungen mit den Tageskursen der EZB um. base und to als "
            "dreistellige Codes (EUR, USD, CHF, GBP ...); to darf mehrere enthalten "
            "('USD,GBP'). Ohne to: alle Kurse zur Basis."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "amount": {"type": "number"},
                "base": {"type": "string"},
                "to": {"type": "string"},
            },
            "required": ["base"],
        },
    },
}

HOLIDAYS_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "holidays",
        "description": (
            "Gesetzliche Feiertage eines Landes (country als Code, z.B. DE) fuer ein Jahr. "
            "region = Bundesland-Code (z.B. BY, NW, HB) zeigt nur die dort geltenden."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "country": {"type": "string"},
                "year": {"type": "integer"},
                "region": {"type": "string"},
            },
        },
    },
}


ADDON_TOOLS: dict[str, str] = {
    "github": "github", "github_write": "github", "weather": "wetter", "read_feeds": "feeds",
    "news_tagesschau": "nachrichten", "wikipedia": "wikipedia",
    "currency": "waehrung", "holidays": "feiertage",
    "maps_route": "maps", "maps_departures": "maps",
}


def addon_schemas_for(settings: Any, pro: bool = True) -> list[dict[str, Any]]:
    """Die Werkzeuge der eingeschalteten Add-ons, die ohne virtual machine auskommen."""
    from aquaticy import addons

    if not getattr(settings, "data_dir", None):
        return []
    aktiv = addons.active_ids(settings, pro)
    schemas: list[dict[str, Any]] = []
    if "github" in aktiv and addons.github_token(settings):
        schemas.append(GITHUB_SCHEMA)
        if addons.github_write_level(addons.rights_of(settings, "github")) != "nein":
            schemas.append(GITHUB_WRITE_SCHEMA)
    if "wetter" in aktiv:
        schemas.append(WEATHER_SCHEMA)
    if "feeds" in aktiv and addons.feeds_of(settings):
        schemas.append(FEEDS_SCHEMA)
    for addon_id, schema in (("nachrichten", TAGESSCHAU_SCHEMA), ("wikipedia", WIKIPEDIA_SCHEMA),
                             ("waehrung", CURRENCY_SCHEMA), ("feiertage", HOLIDAYS_SCHEMA)):
        if addon_id in aktiv:
            schemas.append(schema)
    if "maps" in aktiv:
        from aquaticy.maps_chat import SCHEMAS as MAPS_SCHEMAS

        schemas.extend(MAPS_SCHEMAS)
    return schemas


SETTING_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "change_setting",
        "description": (
            "Aendert eine Einstellung, wenn der Nutzer darum bittet -- etwa 'mach den "
            "Hintergrund weiss', 'such lieber auf Englisch'. "
            "Moegliche Namen: aussehen (hell/dunkel), farbschema (standard, nord, "
            "catppuccin, gruvbox, tokyo_night, solarized, dracula, rose_pine), "
            "ort, sprache, land, suchmaschine, "
            "formulierungen, "
            "kontextfenster, browser_fallback (an/aus), modell. "
            "NICHT aenderbar sind Zugangsdaten und alles, was mir mehr Zugriff gaebe: "
            "Schalten im Haus, Mail und Kalender, Schreibrechte im Lager, Netzzugriff, "
            "Gedaechtnis. Frag danach gar nicht erst -- verweise auf die Einstellungen. "
            "Braucht ein Auftrag eine dieser erlaubten Einstellungen (etwa Englisch fuer "
            "englische Quellen), stell sie mit reason=auftrag selbst ein: dann fragt "
            "Aquaticy den Nutzer vorher. reason=nutzer nur, wenn er genau darum gebeten hat. "
            "Eine Sache je Aufruf; sag hinterher in einem Satz, was jetzt gilt."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "setting": {"type": "string", "description": "Name der Einstellung."},
                "value": {"type": "string", "description": "Der neue Wert."},
                "reason": {"type": "string", "enum": ["nutzer", "auftrag"],
                           "description": "nutzer: ausdruecklich gewuenscht; auftrag: "
                                          "fuer eine Aufgabe noetig (fragt vorher)."},
                "why": {"type": "string", "description": "Kurz, wofuer (bei auftrag)."},
            },
            "required": ["setting", "value"],
        },
    },
}


COWORKER_CREATE_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "coworker_create",
        "description": (
            "Legt einen Coworker an, wenn der Nutzer etwas Wiederkehrendes oder Dauerhaftes "
            "will: 'nenne mir jeden Morgen die neusten Nachrichten', 'sag mir stündlich, ob "
            "der Preis sinkt', 'kümmere dich ab jetzt um ...'. rhythm: daily, hourly, weekly "
            "oder dauerhaft (ohne Zeitplan, arbeitet selbstständig). hour/minute fuer daily und "
            "weekly, weekday 0=Montag. goal ist der Auftrag in einem bis zwei Saetzen. "
            "Aquaticy fragt den Nutzer vorher."),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Kurzer Vorname, z.B. Ava."},
                "goal": {"type": "string"},
                "rhythm": {"type": "string",
                           "enum": ["daily", "hourly", "weekly", "dauerhaft"]},
                "hour": {"type": "integer", "minimum": 0, "maximum": 23},
                "minute": {"type": "integer", "minimum": 0, "maximum": 59},
                "weekday": {"type": "integer", "minimum": 0, "maximum": 6},
            },
            "required": ["name", "goal", "rhythm"],
        },
    },
}


TOOL_SCHEMAS.extend([NEWS_SCHEMA, PLACES_SCHEMA, PROFILE_SCHEMA, CALC_SCHEMA])


def _ganzzahl(wert: Any) -> int:
    """Eine Zahl vom Modell: "5", 5.0 und 5 gelten, alles andere ist 0 (16.4.5).

    Vorher brach int("fuenf") oder int(["a"]) das Werkzeug mit einer Ausnahme ab.
    """
    if isinstance(wert, bool):
        return int(wert)
    try:
        zahl = float(str(wert).strip()) if isinstance(wert, str) else float(wert or 0)
    except (TypeError, ValueError):
        return 0
    if zahl != zahl or zahl in (float("inf"), float("-inf")):
        return 0
    return int(max(-10**9, min(10**9, zahl)))


def _sekunden(wert: Any) -> int:
    """Ein Zeitlimit vom Modell: 60, "60", "60s", "2 min". Unlesbares ist 0 (Voreinstellung)."""
    treffer = re.fullmatch(r"\s*(\d{1,6}(?:[.,]\d+)?)\s*(m(?:in\w*)?|s(?:ec\w*|ek\w*)?)?\s*",
                           str(wert or ""), re.IGNORECASE)
    if treffer is None:
        return 0
    zahl = float(treffer.group(1).replace(",", "."))
    return int(zahl * 60 if (treffer.group(2) or "s").lower().startswith("m") else zahl)


def _ende_mitnehmen(bisher: dict[str, Any], start: str, whole_day: bool) -> str:
    """Das neue Ende, wenn nur der Anfang verschoben wird: gleiche Dauer wie bisher (20.2.5).

    Vorher blieb das alte Ende stehen: "verschieb 9 bis 10 Uhr auf 14 Uhr" lehnte Google ab,
    und auf 7 Uhr verschoben dauerte der Termin auf einmal drei Stunden.
    """
    from datetime import datetime

    try:
        alt_start = datetime.fromisoformat(str(bisher.get("start") or ""))
        alt_ende = datetime.fromisoformat(str(bisher.get("end") or ""))
        neu = datetime.fromisoformat(str(start).strip().replace("Z", "+00:00"))
        ganztags = whole_day or len(str(start).strip()) == 10
        if bool(bisher.get("whole_day")) != ganztags or alt_ende < alt_start:
            return ""
        ende = neu + (alt_ende - alt_start)
    except (TypeError, ValueError, OverflowError):
        return ""
    return ende.date().isoformat() if ganztags else ende.isoformat()


def _oder(wert: Any, standard: Any) -> Any:
    """*standard*, wenn das Modell ein freies Feld mit null oder "" schickt (20.2.5)."""
    return standard if wert is None or wert == "" else wert


def _gekuerzt(wert: Any, laenge: int) -> str:
    """Text fuer eine Rueckfrage: Leerraum zusammengefasst, Gekuerztes mit "…"."""
    text = " ".join(str(wert).split())
    return text if len(text) <= laenge else (
        f"{text[:laenge]}… (noch {len(text) - laenge} Zeichen)")


def _schalter(wert: Any) -> bool:
    """Ja/Nein vom Modell (20.2.5): "false", "nein" und 0 sind Nein.

    Vorher galt bool("false") als Ja -- ein Termin um 14 Uhr wurde ein ganzer Tag.
    """
    if isinstance(wert, str):
        return wert.strip().lower() in ("true", "1", "yes", "ja", "wahr", "on", "an")
    return bool(wert)


@dataclass
class ToolStats:
    """Was in einem Durchlauf passiert ist -- fuer Ausgabe und Verlauf."""

    searches: list[str] = field(default_factory=list)
    news_searches: list[str] = field(default_factory=list)
    fetched: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    products: list[Product] = field(default_factory=list)
    visuals: list[dict[str, str]] = field(default_factory=list)
    sources: list[dict[str, str]] = field(default_factory=list)
    learning_pages: list[tuple[str, str]] = field(default_factory=list)
    research_pages: list[tuple[str, str]] = field(default_factory=list)
    calculations: int = 0
    notes_saved: int = 0

    questions: int = 0
    memories: int = 0
    lan_scans: int = 0
    ha_reads: int = 0
    ha_calls: int = 0
    google_reads: int = 0
    google_writes: int = 0
    storage_reads: int = 0
    storage_writes: int = 0
    settings_changed: int = 0

    vm_calls: int = 0
    addon_calls: int = 0
    images_created: int = 0
    #: 20.3.0: Dateien dieser Antwort (dateien.ablegen).
    files: list[dict[str, Any]] = field(default_factory=list)
    #: 21.1.4: Was in den Audiodateien dieser Antwort zu hoeren ist (audio_chat.py).
    gesprochen: list[str] = field(default_factory=list)

    @property
    def tool_calls(self) -> int:
        return (
            len(self.searches)
            + len(self.news_searches)
            + len(self.fetched)
            + len(self.skipped)
            + self.calculations
            + self.notes_saved
            + self.memories
            + self.lan_scans
            + self.ha_reads
            + self.ha_calls
            + self.google_reads
            + self.google_writes
            + self.storage_reads
            + self.storage_writes
            + self.settings_changed
            + self.vm_calls
            + self.addon_calls
            + self.images_created
            + len(self.files)
        )

    def reset(self) -> None:
        self.searches.clear()
        self.news_searches.clear()
        self.fetched.clear()
        self.skipped.clear()
        self.products.clear()
        self.visuals.clear()
        self.files.clear()
        self.gesprochen.clear()
        self.sources.clear()
        self.learning_pages.clear()
        self.research_pages.clear()
        self.images_created = 0
        self.calculations = 0
        self.notes_saved = 0
        self.questions = 0
        self.memories = 0
        self.lan_scans = 0
        self.ha_reads = 0
        self.ha_calls = 0
        self.google_reads = 0
        self.google_writes = 0
        self.storage_reads = 0
        self.storage_writes = 0
        self.settings_changed = 0
        self.vm_calls = 0
        self.addon_calls = 0


TRANSIENT_SKIPS = frozenset({
    "timeout", "network_error", "dns_error", "robots_unavailable", "blocked_http_429",
})


FAILED_PAGE_SECONDS = 3600


def page_cache_seconds(page: PageResult) -> int | None:
    """Wie lange ein Abruf gemerkt wird: ``None`` = so lange wie der Cache,
    ``0`` = gar nicht."""
    grund = page.skipped_reason or ""
    if page.ok or not grund:
        return None
    if grund in TRANSIENT_SKIPS:
        return 0
    if grund == "http_error" and (page.status_code or 0) >= 500:
        return 0
    return FAILED_PAGE_SECONDS


#: 17.2.1: So lang darf eine Suchanfrage werden. Laenger bricht die Adresse der Suchmaschine
#: (InvalidURL) -- und keine Suchmaschine sucht sinnvoll nach einem ganzen Aufsatz.
MAX_QUERY_CHARS = 400


def ist_oeffentliches_bild(visual: Any) -> bool:
    """19.0.1: Ein geprueftes oeffentliches Bild (Webcam, Satellit) -- keine eigene Grafik.

    Screenshots, Quanten-Grafiken und Bilder aus der virtual machine stehen auch in
    ``stats.visuals``, zaehlen aber nicht als gefundene Bildquelle.
    """
    return isinstance(visual, dict) and visual.get("kind", "public_visual") == "public_visual"


class Toolbox:
    """Fuehrt die Tool-Calls des Agenten aus."""

    #: 19.0.1: die Antwortsprache ("de"/"en") -- der Agent setzt sie (set_answer_language).
    answer_language = ""
    #: 20.3.0: Darf dieses Gespraech Dateien erstellen? Nur, wo sie auch jemand sieht (Oberflaeche
    #: und Terminal) -- nicht im Messenger, bei Coworkern und in Subagenten.
    files_allowed = False

    def __init__(
        self,
        settings: Settings,
        cache: Cache | None = None,
        on_event: EventHook | None = None,
        spec_extractor: SpecExtractor | None = None,
        fetcher: Fetcher | None = None,
        visual_inspector: VisualInspector | None = None,
    ) -> None:
        self.settings = settings
        self.cache = cache
        self.on_event = on_event
        self.spec_extractor = spec_extractor
        self.visual_inspector = visual_inspector
        self.rules = load_rules()
        self.stats = ToolStats()

        self.subagent_runner: Callable[[list[Any]], list[dict[str, Any]]] | None = None
        # 18.1.1: Setzt der Agent, wenn der Advisor im Code-Modus an ist.
        self.advisor_runner: Callable[[str], dict[str, Any]] | None = None

        self.ask_handler: AskHandler | None = None
        self.ssh_allowed: Callable[[], bool] | None = None
        # Darf github_write die VM nutzen (checkout/push)? Setzt der Agent: nur im Code-Chat.
        self.github_vm_ready: Callable[[], bool] | None = None
        # Legt einen Coworker an (15.0.0). Setzt die Website fuer den Chat des Kontos.
        self.coworker_creator: Callable[[dict[str, Any]], dict[str, Any]] | None = None
        self.secure_mode = False
        self.secure_online = True
        self.secure_provider: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None
        self._secure_sources: set[str] = set()
        self._secure_dns: set[str] = set()
        self._secure_dns_full = False
        #: Private Quellen, die in diesem Gespraech gelesen wurden: "GitHub", "Drive". Danach
        #: braucht jede oeffentliche Suche ein Ja (``_leak_gate``).
        self.privat_gelesen: set[str] = set()
        # 20.4.0, Aquaticy Drive (drive_chat.py): Bytes der Dateien an dieser Nachricht, gelesene
        # Texte, ob schon nach dem Speichern gefragt wurde. Die beiden Aufrufe setzt der Agent.
        self.angehaengt: dict[str, bytes] = {}
        # 21.1.2, Bilder und Videos (bilder_chat.py): was links gewaehlt ist ("bild", "video" oder
        # "audio", 21.3.4), das dafuer im Chat ausgesuchte Modell und ob in dieser Runde schon eines
        # der Werkzeuge lief.
        self.medien_art = ""
        self.medien_modell = ""
        self.medien_gefragt = False
        # 21.1.4, Bilder bearbeiten: die Bilder an dieser Nachricht, je mit dem, was ein
        # Vision-Modell darauf sieht, und die Kennung des letzten Bildes in diesem Chat.
        self.bildvorlagen: list[tuple[bytes, str]] = []
        self.letztes_bild = ""
        self.letztes_video: tuple[bool, float] = (False, 0.0)  # mit Musik? wie viele Sekunden?
        self.drive_texte: dict[str, str] = {}
        self.drive_gefragt = False
        self.drive_lesen: Callable[[Any, Any, int], str] | None = None
        #: Die Abbruch-Marke der laufenden Frage. "Stopp" beendet damit auch einen VM-Befehl.
        self.stopp_marke: Callable[[], Any] | None = None
        self.inhalt_pruefen: Callable[[str], str] | None = None
        self._secure_checks = 0
        self._secure_nmaps = 0

        self.untrusted_seen = False

        self.coworker_write_ok: Callable[[str], bool] | None = None

        self.learning_ticket = ""

        self.user_said = ""
        # 19.1.3: Rueckfragen (aquaticy/rueckfrage.py). Der Agent setzt je Turn, was in dieser
        # Nachricht steht und welcher Modus gilt; nur der Browser-Chat des Besitzers erlaubt
        # Auftraege ohne Rueckfrage (auftrag_erlaubt).
        from aquaticy.rueckfrage import STANDARD, Gemerkt

        self.auftrag_text = ""
        self.auftrag_erlaubt = False
        self.rueckfragen = STANDARD
        self.sicher_fragen = False
        self.immer_fragen = False  # 21.1.3: im Gespraech und beim Wiederholen
        self._gemerkt = Gemerkt()
        #: 20.3.0: Dateien, die Aquaticy in diesem Chat erstellt hat: Name -> Kennung.
        self.chat_files: dict[str, str] = {}

        self._memory_store: Any = None
        # 15.5.5: "schreib mir das auf WhatsApp" -- setzt der Server fuer den Besitzer.
        self.messenger_sender: Callable[[str, str], dict[str, Any]] | None = None
        # 15.3.4: im Code-Modus kein Gedaechtnis (setzt der Agent je Turn).
        self.memory_blocked = False
        self.memory_request: str | None = None
        self.memory_optout = False
        self.cancel_check: Callable[[], bool] | None = None
        self.review_mode = False
        self._review_runs = 0
        self._review_box: Any = None
        self._fetcher = fetcher or Fetcher(
            user_agent=settings.user_agent,
            timeout=settings.fetch_timeout,
            delay_seconds=settings.request_delay_seconds,
            rules=self.rules,
            enable_browser=settings.enable_playwright,
        )

        self.seen_results: dict[str, SearchResult] = {}

        self.avoid_domains: set[str] = set()

        self.claim_sources = False

        self._google_client: Any = None

        self._storage_client: Any = None

        self._sandbox_box: Any = None
        #: 19.0.1: eigene Box fuer lan_ssh (der Schluessel liegt nicht in der von vm_run).
        self._ssh_box: Any = None

        self.on_settings_changed: Any = None

        self.guard: Guard | None = Guard(
            settings, baseline=not getattr(settings, "legal_guard", True))

        self.screen_reader: Callable[[bytes, str], str] | None = None

        self.coworker_ha_approval: Callable[[dict[str, Any]], bool] | None = None
        self.private_context: list[str] = []
        self.gate: Callable[[str, dict[str, Any]], dict[str, Any] | None] | None = None

    def close(self, *, close_fetcher: bool = True) -> None:
        """Gibt eigene Ressourcen frei.

        Mehrere Subagenten teilen sich absichtlich einen Fetcher. In diesem
        Fall schliesst nur ihr Koordinator ihn, nachdem alle fertig sind.
        """
        if close_fetcher:
            self._fetcher.close()
        if self._google_client is not None:
            self._google_client.close()
        if self._storage_client is not None:
            self._storage_client.close()
        review = getattr(self, "_review_box", None)
        if review is not None:
            review.stop()
            self._review_box = None

    def _emit(self, event: str, **payload: Any) -> None:
        if self.on_event:
            self.on_event(event, payload)

    def _plan_queries(self, query: str, extra: list[str] | None) -> list[str]:
        """Welche Anfragen wirklich rausgehen.

        Zuerst, was das Modell selbst formuliert hat -- semantische Varianten
        kann es besser als jede Wortliste. Dazu die Stichwortfassung der
        ersten Anfrage. Mehr als drei werden es nicht: ab der vierten
        Formulierung nehmen die Treffer nicht mehr zu, nur noch der Streuung.
        """
        wanted: list[str] = []
        for candidate in [query, *(extra or [])]:
            candidate = " ".join((candidate or "").split())[:MAX_QUERY_CHARS]
            if candidate and candidate.lower() not in {q.lower() for q in wanted}:
                wanted.append(candidate)
        if not wanted:
            return []
        limit = max(1, min(int(self.settings.search_variants or 1), MAX_VARIANTS))
        if len(wanted) < limit:
            for candidate in variants(wanted[0], extra=limit - len(wanted)):
                if candidate.lower() not in {q.lower() for q in wanted}:
                    wanted.append(candidate)
        wanted = wanted[:limit]

        ort = (self.settings.location or "").strip()
        if ort and not any(mentions_place(anfrage, ort) for anfrage in wanted):
            mit_ort = with_place(keywords(wanted[0]) or wanted[0], ort)
            if mit_ort.lower() not in {anfrage.lower() for anfrage in wanted}:
                wanted.append(mit_ort)
        return wanted

    def web_search(
        self,
        query: str,
        count: int = 0,
        country: str = "",
        lang: str = "",
        queries: list[str] | None = None,
    ) -> dict[str, Any]:
        """Sucht im Web und liefert Treffer als einfache Dicts.

        Gesucht wird nicht mit einer Formulierung, sondern mit bis zu drei --
        den eigenen des Modells und einer Stichwortfassung. Die Listen werden
        anschliessend zusammengemischt, wobei zaehlt, was mehrere Anfragen
        uebereinstimmend weit oben haben.
        """
        query = (query or "").strip()
        count = int(count or self.settings.max_results_default)
        country = (country or self.settings.country or "de").lower()
        lang = (lang or self.settings.lang or "de").lower()

        wanted = self._plan_queries(query, queries)
        label = query or (wanted[0] if wanted else "")
        self.stats.searches.append(label)
        self._emit("search", query=label, count=count, queries=wanted)

        if not wanted:
            return {"query": query, "results": [], "error": "Leere Suchanfrage."}

        key = cache_key(
            "search",
            self.settings.search_backend,
            self.settings.search_engines,
            self.settings.searxng_url,
            "|".join(wanted),
            count,
            country,
            lang,
        )
        cached = self.cache.get(key) if self.cache else None
        used = wanted
        if cached is not None:
            results = [SearchResult(**item) for item in cached]
        else:
            def configured(query_text: str, wanted_count: int) -> list[SearchResult]:
                return search_web(
                    query_text,
                    count=wanted_count,
                    country=country,
                    lang=lang,
                    backend=self.settings.search_backend,
                    api_key=self.settings.search_key_for(self.settings.search_backend),
                    engines=self.settings.search_engines,
                    instance_url=self.settings.searxng_url,
                )

            def plain(query_text: str, wanted_count: int) -> list[SearchResult]:
                """Die offene Metasuche -- ohne Key, praktisch immer erreichbar."""
                return search_web(query_text, count=wanted_count, country=country, lang=lang)

            try:
                results, used = search_broadly(wanted, count, configured)
            except SearchError as exc:
                if self.settings.search_backend in OPEN_BACKEND_NAMES:
                    self._emit("error", message=str(exc))
                    return {"query": label, "results": [], "error": str(exc)}
                self._emit("fallback", source=self.settings.search_backend, target="metasuche")
                try:
                    results, used = search_broadly(wanted, count, plain)
                except SearchError as second:
                    self._emit("error", message=str(second))
                    return {"query": label, "results": [], "error": str(second)}
            # 20.2.5: Eine leere Liste nicht merken: Oft sind nur die Suchmaschinen kurz gesperrt,
            # und dieselbe Frage fand dann einen Tag lang nichts.
            if self.cache and results:
                self.cache.set(
                    key,
                    [result.model_dump() for result in results],
                    kind="search",
                    label=label,
                )

        for result in results:
            self.seen_results.setdefault(result.url, result)

        skipped = 0
        if self.avoid_domains:
            fresh = [
                result
                for result in results
                if (result.source_domain or domain_of(result.url)) not in self.avoid_domains
            ]
            skipped = len(results) - len(fresh)

            if fresh:
                results = fresh

        self._emit("search_done", query=label, hits=len(results), queries=used)
        payload: dict[str, Any] = {
            "query": label,
            "queries": used,
            "country": country,
            "lang": lang,
            "results": [result.as_tool_dict() for result in results],
        }
        if cached is not None:
            payload["cached"] = True
        if skipped:
            payload["note"] = (
                f"{skipped} Treffer von bereits gelesenen Seiten sind aussortiert -- "
                "du sollst in dieser Runde andere Quellen finden."
            )
        return payload

    def fetch_page(self, url: str) -> dict[str, Any]:
        """Laedt eine Seite und gibt lesbaren Text plus Produktdaten zurueck."""
        url = (url or "").strip()
        self._emit("fetch", url=url)

        key = cache_key("page", url)

        with self.cache.filling(key) if self.cache else contextlib.nullcontext():
            cached = self.cache.get(key) if self.cache else None
            if cached is not None:
                page = PageResult(**cached)
                page.via = "cache"
            else:
                page = self._fetcher.fetch(url, want_products=True)
                self._maybe_llm_specs(page)
                dauer = page_cache_seconds(page)
                if self.cache and dauer != 0:
                    self.cache.set(key, page.model_dump(), kind="page", label=page.title or url,
                                   ttl=dauer)
        if page.ok:
            if getattr(self, "learning_ticket", "") and len(self.stats.learning_pages) < 6:
                from aquaticy.learning import public_source

                source = page.final_url or url
                if public_source(url) and public_source(source):
                    self.stats.learning_pages.append((source, page.text[:48000]))
            if getattr(self, "learning_ticket", "") and len(self.stats.research_pages) < 6:
                from aquaticy.research import source_url

                source = page.final_url or url
                if source_url(url) and source_url(source):
                    self.stats.research_pages.append((source, page.text[:48000]))
            self.stats.fetched.append(page.final_url or url)
            domain = page.source_domain or domain_of(url)
            self.stats.sources.append(
                {
                    "url": page.final_url or url,
                    "requested_url": url,
                    "title": page.title,
                    "domain": domain,
                }
            )
            if self.claim_sources and domain:
                self.avoid_domains.add(domain)
            for product in page.products:
                self.stats.products.append(product)
            self._emit("fetch_done", url=url, title=page.title, words=page.word_count)
        else:
            self.stats.skipped[url] = page.skipped_reason
            self._emit("skip", url=url, reason=page.skipped_reason)

        payload = page.as_tool_dict()
        if not page.ok:
            hint = self.seen_results.get(url)
            if hint:
                payload["search_title"] = hint.title
                payload["search_snippet"] = hint.snippet
        return payload

    def _maybe_llm_specs(self, page: PageResult) -> None:
        """LLM-Fallback (Quelle 5), wenn strukturierte Extraktion nichts hergab."""
        if not (page.ok and self.spec_extractor and page.text):
            return
        if not page.product_hint:
            return
        if page.products and page.products[0].specs:
            return
        specs = self.spec_extractor(page.text, page.final_url or page.url)
        if not specs:
            return
        if page.products:
            for key, value in specs.items():
                page.products[0].specs.setdefault(key, value)
        else:
            page.products = [
                Product(
                    name=page.title or page.url,
                    url=page.final_url or page.url,
                    specs=specs,
                    source_domain=page.source_domain,
                )
            ]

    def _google(self) -> Any:
        """Der Zugriff auf das verbundene Konto, einmal je Toolbox aufgebaut."""
        from aquaticy.google import Google, TokenStore

        if self._google_client is None:
            self._google_client = Google(
                self.settings.google_client_id,
                self.settings.google_client_secret,
                TokenStore(self.settings.data_dir, self.settings.memory_key),
            )
        return self._google_client

    def _google_ready(self) -> str:
        """Leerer String heisst "kann losgehen", sonst steht da der Grund."""
        if not self.settings.google_enabled:
            return (
                "Der Zugriff auf Gmail und Kalender ist abgeschaltet. Der Nutzer "
                "schaltet ihn in den Einstellungen unter 'Gmail & Kalender' ein."
            )
        if not self.settings.google_client_id:
            return (
                "Es fehlen die Zugangsdaten der Google-Anwendung (GOOGLE_CLIENT_ID). "
                "Die Einrichtung steht in der README unter 'Gmail und Kalender'."
            )
        if not self._google().connected():
            return (
                "Es ist kein Google-Konto verbunden. Der Nutzer klickt in den "
                "Einstellungen auf 'Verbinden' -- oder `aquaticy google` im Terminal."
            )
        return ""

    def calendar_events(
        self, days: int = 7, query: str = "", count: int = 10
    ) -> dict[str, Any]:
        """Liest Termine aus dem Google Kalender."""
        from aquaticy.google import GoogleError

        problem = self._google_ready()
        if problem:
            return {"error": problem}
        self._emit("calendar", days=days, query=query)
        try:
            events = self._google().events(days=days, query=query, count=count)
        except GoogleError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.google_reads += 1
        self._emit("calendar_done", found=len(events))
        return {
            "days": days,
            "count": len(events),
            "events": events,
            "note": (
                "Nur der Hauptkalender. Ein leeres Ergebnis heisst 'nichts eingetragen', "
                "nicht 'nichts los'."
                if not events
                else ""
            ),
        }

    def mail_search(self, query: str = "", count: int = 8) -> dict[str, Any]:
        """Sucht in den Mails des Nutzers -- Kopfzeilen, kein Volltext."""
        from aquaticy.google import GoogleError

        problem = self._google_ready()
        if problem:
            return {"error": problem}
        self._emit("mail", query=query or "neueste")
        try:
            mails = self._google().search_mail(query=query, count=count)
        except GoogleError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.google_reads += 1
        self._emit("mail_done", found=len(mails))
        return {
            "query": query,
            "count": len(mails),
            "mails": mails,
            "note": "Fuer den vollen Text mail_read mit der jeweiligen id aufrufen.",
        }

    def mail_read(self, message_id: str) -> dict[str, Any]:
        """Liest eine einzelne Mail."""
        from aquaticy.google import GoogleError

        problem = self._google_ready()
        if problem:
            return {"error": problem}
        self._emit("mail", query=f"Mail {message_id}")
        try:
            mail = self._google().read_mail(message_id)
        except GoogleError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.google_reads += 1
        self._emit("mail_done", found=1)
        return mail

    def _google_write_ready(self, tool: str = "") -> str:
        problem = self._google_ready()
        if problem:
            return problem
        if not getattr(self.settings, "google_write", False):
            return (
                "Aquaticy AI darf bei Google nur lesen. Der Nutzer schaltet das "
                "Aendern in den Einstellungen unter 'Gmail & Kalender' frei und "
                "verbindet danach neu. Sag ihm das, statt es zu umgehen."
            )

        erlaubt = self._google().write_access() if tool else None
        if erlaubt is not None:
            kalender = tool.startswith("calendar")
            if not (erlaubt[0] if kalender else erlaubt[1]):
                return (
                    "Google hat bei der Anmeldung das Recht dafuer nicht erteilt "
                    f"({'Termine aendern' if kalender else 'Mail-Entwuerfe anlegen'}). "
                    "Der Nutzer klickt in den Einstellungen unter 'Gmail & Kalender' noch "
                    "einmal auf 'Verbinden' und setzt bei Google alle Haken. Sag ihm das, "
                    "statt es zu umgehen."
                )
        return ""

    def _write_without_asking(self, tool: str) -> bool:
        """Darf dieses Schreiben ohne Rueckfrage laufen (12.5.6 Sol)?

        Mit "Auf Befehl ohne Rueckfrage aendern" -- aber nie nach Mails oder Webseiten.
        Ein Coworker mit der Regel "erlauben" meldet sich ueber coworker_write_ok.
        """
        if getattr(self, "immer_fragen", False):
            return False
        s = self.settings
        if (getattr(s, "google_direct", False) and getattr(s, "google_write", False)
                and not getattr(self, "_untrusted_hard", False)):
            return True
        pruefung = self.coworker_write_ok
        return bool(pruefung is not None and pruefung(tool))

    def _frage(self, deutsch: str, englisch: str) -> str:
        """Eine Rueckfrage in der Sprache der Oberflaeche (20.2.5, vorher immer deutsch)."""
        return englisch if englisch and self.answer_language == "en" else deutsch

    def _confirm(self, question: str, tool: str = "", *, art: str = "", sicher: bool = False,
                 ziel: str = "", en: str = "") -> str:
        """Fragt nach. Returns: "" wenn zugestimmt, sonst der Grund dagegen. *en*: auf Englisch.

        19.1.3: Mit *art* (welche Aktion) kann die Rueckfrage entfallen -- nach den Regeln
        in aquaticy/rueckfrage.py. Ohne *art* oder mit *sicher* wird immer gefragt.
        """
        if tool and self._write_without_asking(tool):
            return ""
        ohne = self._ohne_rueckfrage(question, art, sicher, ziel)
        if ohne is not None:
            return ohne
        if self.ask_handler is None:
            return (
                "Hier kann gerade niemand bestaetigen -- und ohne Bestaetigung "
                "wird bei Google nichts geaendert. Bitte den Nutzer, es selbst "
                "zu tun."
            )
        gezeigt = self._frage(question, en)
        self._emit("ask", question=gezeigt, options=["ja", "nein"])
        answer = (self.ask_handler(gezeigt, ["ja", "nein"]) or "").strip().lower()
        self._emit("ask_done", question=gezeigt, answer=answer)
        ja = ist_ja(answer)
        if art and not sicher and (ja or ist_nein(answer)):
            # Eine leere Antwort (Zeitlimit, Abbruch) und eine Gegenfrage ("Welcher Termin?",
            # 20.2.5) merkt sich Aquaticy nicht.
            self._gemerkt.merken(art, question, ja)
        if ja:
            return ""
        return f"Vom Nutzer nicht bestaetigt (Antwort: {answer!r})."

    def _ohne_rueckfrage(self, frage: str, art: str, sicher: bool, ziel: str) -> str | None:
        """19.1.3: "" = ohne Rueckfrage erlaubt, Text = ohne Rueckfrage abgelehnt, None = fragen."""
        from aquaticy import rueckfrage

        if (not art or sicher or getattr(self, "_untrusted_hard", False)
                or getattr(self, "immer_fragen", False)):
            return None
        modus = rueckfrage.sauber(getattr(self, "rueckfragen", rueckfrage.STANDARD))
        if modus == "nachfragen" or getattr(self, "sicher_fragen", False):
            return None
        if getattr(self, "auftrag_erlaubt", False) and rueckfrage.auftrag(
                art, getattr(self, "auftrag_text", ""), ziel):
            self._emit("note", text="Ohne Rückfrage: Das stand so in deiner Nachricht.",
                       text_en="Without asking: your message said so.")
            return ""
        gemerkt = self._gemerkt.holen(art, frage)
        if gemerkt is True and not (art in rueckfrage.WIEDERHOLBAR
                                    and getattr(self, "auftrag_erlaubt", False)):
            # 19.2.4: Ein gemerktes "Ja" wiederholte sonst auch Kommentar oder Termin (etwa
            # nach einem Zeitlimit) -- und galt auch, wo Auftraege nicht zaehlen (Secure Pro).
            gemerkt = None
        if gemerkt is True:
            self._emit("note", text="Ohne Rückfrage: Du hast das vorhin schon bestätigt.",
                       text_en="Without asking: you already confirmed this earlier.")
            return ""
        if gemerkt is False:
            self._emit("note", text="Ohne Rückfrage: Du hast das vorhin abgelehnt.",
                       text_en="Without asking: you declined this earlier.")
            return "Vom Nutzer vorhin abgelehnt (dieselbe Frage). Lass es."
        if modus == "selbststaendig" and getattr(self, "auftrag_erlaubt", False):
            self._emit("note", text="Ohne Rückfrage: Du hast „Selbstständig“ eingestellt.",
                       text_en="Without asking: you chose “On its own”.")
            return ""
        return None

    def calendar_add(
        self,
        summary: str,
        start: str,
        end: str = "",
        description: str = "",
        location: str = "",
        whole_day: bool = False,
    ) -> dict[str, Any]:
        """Traegt einen Termin ein -- nach Rueckfrage."""
        from aquaticy.google import GoogleError

        problem = self._google_write_ready("calendar_add")
        if problem:
            return {"error": problem}
        wann = start + (f" bis {end}" if end else "")
        nein = self._confirm(f"Soll ich \u201e{summary}\u201c am {wann} eintragen?",
                             "calendar_add", art="calendar_add",
                             en=f"Shall I add “{summary}” on {start}"
                                + (f" until {end}?" if end else "?"))
        if nein:
            return {"created": False, "note": nein}
        self._emit("calendar_write", what="anlegen", summary=summary, start=start)
        try:
            answer = self._google().create_event(
                summary,
                start,
                end,
                description=description,
                location=location,
                whole_day=bool(whole_day),
            )
        except GoogleError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.google_writes += 1
        self._emit("calendar_written", summary=summary)
        return answer

    def calendar_edit(
        self,
        event_id: str,
        summary: str = "",
        start: str = "",
        end: str = "",
        description: str | None = None,
        location: str | None = None,
        whole_day: bool = False,
    ) -> dict[str, Any]:
        """Aendert einen Termin -- nach Rueckfrage."""
        from aquaticy.google import GoogleError

        problem = self._google_write_ready("calendar_edit")
        if problem:
            return {"error": problem}
        bisher = self._termin(event_id)
        if start and not end:
            end = _ende_mitnehmen(bisher, start, whole_day)
        was = ", ".join(
            teil
            for teil in (
                f"Titel \u201e{summary}\u201c" if summary else "",
                # 20.2.5: auch ein neues Ende allein -- vorher stand nur "()" in der Frage.
                (f"Zeit {start}" + (f" bis {end}" if end else "") if start
                 else f"Ende {end}" if end else ""),
                (f"Ort {location}" if location else "Ort löschen") if location is not None else "",
                ("Notiz" if description else "Notiz löschen") if description is not None else "",
            )
            if teil
        )
        # 20.2.5: Die Frage nennt den Termin. Vorher wusste niemand, welcher gemeint ist -- und
        # ein gemerktes Ja galt danach fuer jeden anderen Termin mit derselben Aenderung.
        welcher = (f"\u201e{bisher['summary']}\u201c ({bisher['start']})" if bisher
                   else f"mit der Kennung {event_id}")
        neu = ", ".join(teil for teil in (
            f"title “{summary}”" if summary else "",
            (f"time {start}" + (f" to {end}" if end else "") if start
             else f"end {end}" if end else ""),
            (f"place {location}" if location else "remove the place")
            if location is not None else "",
            ("note" if description else "remove the note") if description is not None else "",
        ) if teil)
        which = (f"“{bisher['summary']}” ({bisher['start']})" if bisher
                 else f"with the ID {event_id}")
        nein = self._confirm(f"Soll ich den Termin {welcher} wirklich ändern? Neu: {was}.",
                             "calendar_edit", art="calendar_edit",
                             en=f"Shall I really change the event {which}? New: {neu}.")
        if nein:
            return {"updated": False, "note": nein}
        self._emit("calendar_write", what="aendern", summary=summary or event_id)
        try:
            answer = self._google().update_event(
                event_id,
                summary=summary,
                start=start,
                end=end,
                description=description,
                location=location,
                whole_day=bool(whole_day),
            )
        except GoogleError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.google_writes += 1
        self._emit("calendar_written", summary=summary or event_id)
        return answer

    def _termin(self, event_id: str) -> dict[str, Any]:
        """Der Termin, wie er jetzt im Kalender steht -- {} wenn Google ihn nicht nennt."""
        from aquaticy.google import GoogleError

        lesen = getattr(self._google(), "event", None)
        if lesen is None:
            return {}
        try:
            return dict(lesen(event_id))
        except GoogleError:
            return {}

    def mail_draft(self, subject: str, body: str, to: str = "", cc: str = "") -> dict[str, Any]:
        """Legt einen Mail-Entwurf an -- nach Rueckfrage. Verschickt wird nie."""
        from aquaticy.google import GoogleError

        problem = self._google_write_ready("mail_draft")
        if problem:
            return {"error": problem}
        try:
            from aquaticy.google import mail_addresses

            to = mail_addresses(to) if to else ""
            cc = mail_addresses(cc) if cc else ""
        except GoogleError as exc:
            return {"error": str(exc)}
        an = (to + (f", Kopie an {cc}" if cc else "")) or "ohne Empfaenger"
        nein = self._confirm(
            f"Soll ich einen Entwurf an {an} mit dem Betreff "
            f"\u201e{subject}\u201c anlegen? (Verschickt wird nichts.)", "mail_draft",
            art="mail_draft",
            en=(f"Shall I create a draft to {to or 'nobody yet'}"
                + (f" (copy to {cc})" if cc else "")
                + f" with the subject “{subject}”? (Nothing will be sent.)")
        )
        if nein:
            return {"drafted": False, "note": nein}
        self._emit("mail_write", subject=subject, to=to)
        try:
            answer = self._google().create_draft(to, subject, body, cc=cc)
        except GoogleError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.google_writes += 1
        self._emit("mail_written", subject=subject)
        return answer

    def _storage(self) -> Any:
        """Der Zugriff aufs Lager, einmal je Toolbox aufgebaut."""
        from aquaticy.storage import Storage

        if self._storage_client is None:
            self._storage_client = Storage(
                self.settings.storage_url, self.settings.storage_access
            )
        return self._storage_client

    def _storage_ready(self) -> str:
        """Leerer String heisst "kann losgehen", sonst steht da der Grund."""
        from aquaticy.storage import normalize_access

        if normalize_access(self.settings.storage_access) == "off":
            return (
                "Der Zugriff auf die Lagerverwaltung ist abgeschaltet. Der Nutzer "
                "schaltet ihn in den Einstellungen unter 'Zuhause & Netz' ein."
            )
        if not self.settings.storage_url:
            return (
                "Es ist keine Lagerverwaltung eingetragen. Der Nutzer traegt sie in "
                "den Einstellungen unter 'Zuhause & Netz' ein -- der Knopf 'Suchen' "
                "findet sie im eigenen Netz."
            )
        return ""

    def storage_find(self, query: str, limit: int = 20) -> dict[str, Any]:
        """Sucht einen Artikel im Lager."""
        from aquaticy.storage import LAGER_MEHR, MAX_ROWS, StorageError

        problem = self._storage_ready()
        if problem:
            return {"error": problem}
        self._emit("storage", action="suchen", detail=query)
        try:
            hits = self._storage().search(query, limit=limit)
        except StorageError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.storage_reads += 1
        self._emit("storage_done", found=len(hits))
        return {
            "query": query,
            "count": len(hits),
            "items": hits,
            "note": (
                "Nichts gefunden. Das heisst nicht, dass es der Nutzer nicht hat -- "
                "nur, dass es nicht eingetragen ist."
                if not hits
                else LAGER_MEHR if len(hits) >= max(1, min(int(limit or 20), MAX_ROWS)) else ""
            ),
        }

    def storage_browse(self, room_id: int = 0, furniture_id: int = 0) -> dict[str, Any]:
        """Zeigt Raeume, die Moebel eines Raums oder die Artikel eines Moebels."""
        from aquaticy.storage import LAGER_MEHR, MAX_ROWS, StorageError

        problem = self._storage_ready()
        if problem:
            return {"error": problem}
        client = self._storage()
        try:
            if furniture_id:
                self._emit("storage", action="ansehen", detail=f"Möbel {furniture_id}")
                rows, kind = client.items(furniture_id), "items"
            elif room_id:
                self._emit("storage", action="ansehen", detail=f"Raum {room_id}")
                rows, kind = client.furniture(room_id), "furniture"
            else:
                self._emit("storage", action="ansehen", detail="Übersicht")
                rows, kind = client.rooms(), "rooms"
        except StorageError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.storage_reads += 1
        self._emit("storage_done", found=len(rows))
        # 20.2.4: Bei mehr als 50 Eintraegen hiess es vorher einfach "count: 50".
        return {"level": kind, "count": len(rows), kind: rows,
                **({"note": LAGER_MEHR} if len(rows) >= MAX_ROWS else {})}

    def storage_add(
        self, name: str, furniture_id: int = 0, room_id: int = 0, quantity: int = 1
    ) -> dict[str, Any]:
        """Legt einen Artikel, ein Moebel oder einen Raum an."""
        from aquaticy.storage import StorageError

        problem = self._storage_ready()
        if problem:
            return {"error": problem}
        client = self._storage()
        try:
            from aquaticy.storage import integer

            furniture_id = integer(furniture_id, minimum=0)
            room_id = integer(room_id, minimum=0)
            quantity = integer(quantity, minimum=0)
            if furniture_id:
                created = client.add_item(furniture_id, name, quantity)
                kind = "Artikel"
            elif room_id:
                created = client.add_furniture(room_id, name)
                kind = "Möbel"
            else:
                created = client.add_room(name)
                kind = "Raum"
        except StorageError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.storage_writes += 1
        self._emit("storage_done", found=1, action=f"{kind} angelegt")
        return {"created": kind, "entry": created}

    def storage_edit(
        self,
        item_id: int,
        name: str = "",
        quantity: int | None = None,
        delta: int = 0,
    ) -> dict[str, Any]:
        """Aendert Name oder Bestand eines Artikels."""
        from aquaticy.storage import StorageError

        problem = self._storage_ready()
        if problem:
            return {"error": problem}
        client = self._storage()
        self._emit("storage", action="ändern", detail=f"Artikel {item_id}")
        try:
            from aquaticy.storage import integer

            item_id = integer(item_id, minimum=1)
            delta = integer(delta)
            if quantity is not None:
                quantity = integer(quantity, minimum=0)
            if delta:
                entry = client.change_quantity(item_id, delta)
            else:
                entry = client.update_item(item_id, name=name, quantity=quantity)
        except StorageError as exc:
            self._emit("error", message=str(exc))
            return {"error": str(exc)}
        self.stats.storage_writes += 1
        self._emit("storage_done", found=1, action="geändert")
        return {"changed": entry}

    def _profile_env(self) -> Path | None:
        """Die `.env` des Kontos -- oder None, wenn Aquaticy allein laeuft.

        Im Webserver hat jedes Konto seine eigene `.env` im Kontoordner. Sie
        ist dann das einzige Ziel einer Aenderung aus dem Chat.
        """
        from aquaticy.config import DEFAULT_ENV_PATH, find_env_file

        eigen = getattr(self.settings, "env_path", None)
        if not eigen:
            return None
        server = find_env_file() or DEFAULT_ENV_PATH
        try:
            if Path(eigen).resolve() == Path(server).resolve():
                return None
        except OSError:
            pass
        return Path(eigen)

    def coworker_create(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Ein Auftrag im Chat wird ein Coworker (15.0.0) -- erst nach dem Ja des Nutzers."""
        if self.coworker_creator is None:
            return {"error": "Coworker gibt es hier nicht. Lege ihn in der Coworker-Übersicht "
                             "an."}
        if self.ask_handler is None:
            return {"error": "Hier kann gerade niemand bestätigen. Sag dem Nutzer, dass ein "
                             "Coworker das übernehmen kann."}
        name = " ".join(str(arguments.get("name") or "").split())[:40]
        ziel = " ".join(str(arguments.get("goal") or "").split())[:2000]
        takt = str(arguments.get("rhythm") or "daily")
        if not name or not ziel or takt not in ("daily", "hourly", "weekly", "dauerhaft"):
            return {"error": "coworker_create braucht name, goal und rhythm (daily, hourly, "
                             "weekly oder dauerhaft)."}

        # 20.2.5: "18" und 18.0 sind 18 Uhr, 25 ist ein Fehler. Vorher wurde aus beidem still 8 Uhr.
        def zahl(feld: str, standard: int, hoechstens: int) -> int:
            wert = arguments.get(feld)
            if wert is None or wert == "":
                return standard
            try:
                gelesen = float(str(wert).strip())
            except ValueError:
                gelesen = -1
            if isinstance(wert, bool) or not (gelesen.is_integer() and 0 <= gelesen <= hoechstens):
                raise ValueError(f"{feld} braucht eine ganze Zahl von 0 bis {hoechstens}.")
            return int(gelesen)

        try:
            stunde, minute, tag = (zahl("hour", 8, 23), zahl("minute", 0, 59),
                                   zahl("weekday", 0, 6))
        except ValueError as exc:
            return {"error": str(exc)}
        tage = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
        wann = {"daily": f"täglich um {stunde:02d}:{minute:02d} Uhr", "hourly": "stündlich",
                "weekly": f"jeden {tage[tag]} um {stunde:02d}:{minute:02d} Uhr",
                "dauerhaft": "dauerhaft, er entscheidet selbst, wann er arbeitet"}[takt]
        days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        when = {"daily": f"every day at {stunde:02d}:{minute:02d}", "hourly": "every hour",
                "weekly": f"every {days[tag]} at {stunde:02d}:{minute:02d}",
                "dauerhaft": "all the time, it decides when to work"}[takt]
        nein = self._confirm(f"Soll ich dafür einen Coworker anlegen?\nName: {name}\n"
                             f"Auftrag: {ziel}\nWann: {wann}", art="coworker",
                             en=f"Shall I create a coworker for this?\nName: {name}\n"
                                f"Task: {ziel}\nWhen: {when}")
        if nein:
            return {"error": nein}
        nutzlast: dict[str, Any] = {"name": name, "goal": ziel}
        if takt != "dauerhaft":
            nutzlast["schedule"] = {"kind": "research", "rhythm": takt, "hour": stunde,
                                    "minute": minute, "weekday": tag}
        ergebnis = self.coworker_creator(nutzlast)
        if not ergebnis.get("ok"):
            return {"error": str(ergebnis.get("error") or "Der Coworker ließ sich nicht "
                                                            "anlegen.")}
        self._emit("note", text=f"Coworker {name} angelegt: {wann}.",
                   text_en=f"Coworker {name} created.")
        return {"created": name, "when": wann,
                "note": "Er erscheint in der Coworker-Übersicht. Dort kann der Nutzer ihn "
                        "ändern, pausieren oder löschen."}

    def change_setting(self, setting: str, value: str, reason: str = "nutzer",
                       why: str = "") -> dict[str, Any]:
        """Aendert eine Einstellung -- soweit sie dafuer vorgesehen ist.

        Seit 15.0.0 stellt Aquaticy erlaubte Einstellungen auch selbst ein, wenn ein Auftrag
        sie braucht (reason="auftrag"). Dann fragt es den Nutzer vorher. Rechte (Haus, Mail,
        Heimnetz, Gedaechtnis, Leitplanken ...) bleiben wie immer beim Menschen.
        """
        from aquaticy import preferences

        preference = preferences.find(setting)
        if preference is None:
            refused = preferences.refusal(setting)
            if refused:
                return {"error": refused}
            return {
                "error": (
                    f"'{setting}' kenne ich nicht als Einstellung. Aendern kann ich: "
                    + ", ".join(preferences.catalogue_names())
                    + ". Alles Weitere steht in den Einstellungen."
                )
            }
        try:
            stored = preferences.coerce(preference, value)
        except preferences.BadValue as exc:
            return {"error": str(exc)}
        if reason == "auftrag":
            if self.ask_handler is None:
                return {"error": "Hier kann gerade niemand bestätigen. Sag dem Nutzer, welche "
                                 "Einstellung hilft."}
            grund = " ".join(str(why or "").split())[:200]
            nein = self._confirm(f"Für deinen Auftrag stelle ich „{preference.label}“ auf "
                                 f"„{stored}“ um" + (f" ({grund})" if grund else "")
                                 + ". Einverstanden?", art="einstellung",
                                 en=f"For your task I'll set “{preference.label}” to “{stored}”"
                                    + (f" ({grund})" if grund else "") + ". Is that okay?")
            if nein:
                return {"error": nein}

        self._emit("setting", label=preference.label, value=stored)

        if preference.name in (preferences.APPEARANCE, preferences.PALETTE):
            if preference.name == preferences.APPEARANCE:
                self._emit("appearance", theme="light" if stored == "hell" else "dark")
            else:
                self._emit("appearance", palette=preferences.PALETTE_IDS[stored])
            self.stats.settings_changed += 1
            return {
                "changed": preference.label,
                "value": stored,
                "note": "Gilt sofort und wird am Konto gespeichert -- auf jedem Gerät.",
            }

        try:
            preferences.store(preference, stored, self._profile_env())
        except OSError as exc:
            return {"error": f"Konnte die Einstellung nicht speichern: {exc}"}

        self.stats.settings_changed += 1
        if self.on_settings_changed is not None:
            self.on_settings_changed()
        self._emit("setting_done", label=preference.label, value=stored)
        return {
            "changed": preference.label,
            "value": stored,
            "note": (
                "Gespeichert. Aktiv ist es ab der naechsten Frage -- diese hier "
                "laeuft noch mit den alten Werten weiter."
            ),
        }

    def _sandbox(self, stop: Any = None) -> Any:
        """Die gemeinsame virtual machine -- gebaut beim ersten Zugriff.

        *stop*: Marke fuer "Stopp", solange noch keine Frage laeuft (Anhaenge, web.py).
        """
        from aquaticy import sandbox as werkstatt

        if getattr(self, "review_mode", False):
            box = getattr(self, "_review_box", None)
            if box is None:
                box = werkstatt.review_box(self.settings, on_event=self._emit_pair)
                self._review_box = box
            box.on_event = self._emit_pair
            return box
        if self._sandbox_box is None:
            self._sandbox_box = werkstatt.shared(self.settings, on_event=self._emit_pair)
        else:
            self._sandbox_box.on_event = self._emit_pair
        vorbereiten = getattr(self._sandbox_box, "abbild_vorbereiten", None)
        if vorbereiten is not None:
            vorbereiten(stop or self._stopp_marke())
        return self._sandbox_box

    def _ssh_sandbox(self) -> Any:
        """19.0.1: Die Box fuer SSH ins Heimnetz -- getrennt von der fuer vm_run."""
        from aquaticy import sandbox as werkstatt

        if self._ssh_box is None:
            self._ssh_box = werkstatt.ssh_box(self.settings, on_event=self._emit_pair)
        else:
            self._ssh_box.on_event = self._emit_pair
        return self._ssh_box

    def _emit_pair(self, event: str, payload: dict[str, Any]) -> None:
        """Die virtual machine meldet als (Name, Nutzlast) -- der Rest als Schlagworte."""
        if self.on_event:
            self.on_event(event, payload)

    def vm_run(self, command: str, timeout: int = 0) -> dict[str, Any]:
        """Fuehrt einen Befehl in der virtual machine aus."""
        from aquaticy.sandbox import SandboxUnavailable, frist

        review = getattr(self, "review_mode", False)
        if review:
            used = getattr(self, "_review_runs", 0)
            if used >= 5:
                return {"error": "Fünf Testläufe sind erreicht. Prüfe weiter durch Lesen."}
            self._review_runs = used + 1
            timeout = min(max(1, int(timeout or 20)), 20)
        try:
            box = self._sandbox()
            result = box.run(command, timeout=timeout if review else frist(command, timeout),
                             stop=self._stopp_marke())
        except SandboxUnavailable as exc:
            return {"error": str(exc)}
        except ValueError as exc:
            return {"error": str(exc)}
        except Exception as exc:  # pragma: no cover
            return {"error": f"Die virtual machine antwortet nicht: {exc}"}
        self.stats.vm_calls += 1
        payload = result.as_dict()
        if _GIT_NACH_AUSSEN.search(command or ""):
            payload["hinweis"] = self._github_weg()
        return payload

    def _stopp_marke(self) -> Any:
        """Die Abbruch-Marke der laufenden Frage (setzt der Agent). Jede Frage hat ihre eigene."""
        return self.stopp_marke() if self.stopp_marke is not None else None

    def _github_weg(self) -> str:
        """19.0.2: Wie Dateien aus der VM zu GitHub kommen -- oder warum gerade nicht.

        In der VM gibt es absichtlich keinen GitHub-Schluessel. Ein git push dort scheitert
        immer; vorher erfand das Modell dann einen Grund ("Dateisystem-Problem").
        """
        from aquaticy import addons

        grund = "In der VM gibt es keinen GitHub-Zugang. git push klappt hier nie. "
        if not addons.active(self.settings, "github") or not addons.github_token(self.settings):
            return grund + ("Sag dem Nutzer: Er schaltet das GitHub-Add-on ein und meldet sich "
                            "dort an. Danach geht github_write action=push.")
        if addons.github_write_level(addons.rights_of(self.settings, "github")) == "nein":
            return grund + ("Sag dem Nutzer: Im GitHub-Add-on steht Dateien und Änderungen "
                            "nicht auf „Lesen und ändern“. Das stellt er selbst um.")
        if self.github_vm_ready is None or not self.github_vm_ready():
            return grund + "github_write action=push mit dir geht nur im Code-Chat mit VM."
        return grund + ("Nimm github_write action=push mit repo (owner/name), dir (Ordner in "
                        "/work) und message. Das fragt den Nutzer und pusht auf einen eigenen "
                        "Branch.")

    def lan_ssh(self, *, _secure_scope: tuple[str, str] | None = None,
                **arguments: Any) -> dict[str, Any]:
        import ipaddress

        from aquaticy import vm_ssh
        from aquaticy.sandbox import SandboxUnavailable

        def allowed() -> bool:
            if getattr(self, "secure_mode", False):
                if _secure_scope is None or self.secure_provider is None:
                    return False
                grant = self.secure_provider("secure_vm", {})
                if (grant.get("ok") is not True or
                        (grant.get("subnet"), grant.get("router", "")) != _secure_scope):
                    return False
                if arguments.get("action") != "key":
                    try:
                        if ipaddress.IPv4Address(str(arguments.get("host", ""))) not in \
                                ipaddress.IPv4Network(_secure_scope[0]):
                            return False
                    except ValueError:
                        return False
            return bool(self.ssh_allowed and self.ssh_allowed()
                        and self.settings.lan_enabled and self.settings.vm_lan)

        if not allowed():
            return {"error": "SSH braucht eine eingeschaltete VM und beide Heimnetz-Freigaben."}
        try:
            data = vm_ssh.prepare(**arguments)
            box = self._ssh_sandbox()
            if not box.lan or not box.netz_offen:
                return {"error": "Diese VM hat keine Heimnetz-Freigabe."}
            name = box.ensure()
            if not allowed() or not box.lan or not box.netz_offen:
                return {"error": "Die VM oder ihre Freigabe hat sich geändert. "
                                 "Erneut anfragen."}
            if data["action"] == "run":
                if self.ask_handler is None:
                    return {"error": "Ohne persönliche Bestätigung wird kein SSH-Befehl "
                                     "ausgeführt."}
                question = (
                    f"Gehört {data['user']}@{data['host']}:{data['port']} zu deinem freigegebenen "
                    f"Gerät? Prüfe dessen Hostschlüssel dort selbst: {data['fingerprint']}. "
                    f"Diesen SSH-Befehl ausführen?\n{data['command']}")
                refusal = self._confirm(
                    question, art="ssh", sicher=True,
                    en=(f"Is {data['user']}@{data['host']}:{data['port']} your own device? Check "
                        f"its host key on the device itself: {data['fingerprint']}. Run this SSH "
                        f"command?\n{data['command']}"))
                if refusal:
                    return {"error": refusal}
                if (not allowed() or box.name != name or not box.alive or not box.lan
                        or not box.netz_offen):
                    return {"error": "Die VM oder ihre Freigabe hat sich geändert. "
                                     "Erneut anfragen."}
            result = box.run(vm_ssh.vm_command(data), timeout=min(120, data["timeout"] + 10))
            self.stats.vm_calls += 1
            payload = result.as_dict()
            if result.exit_code == 127:
                payload["error"] = ("OpenSSH fehlt im VM-Abbild. Beende die alte VM. "
                                    "Das Standardabbild wird beim nächsten Start aktualisiert. "
                                    "Eigene Abbilder brauchen openssh-client.")
            if data["action"] == "inspect":
                payload["keys"] = vm_ssh.inspected_keys(result.stdout)
                payload["note"] = ("Diese Schlüssel sind noch nicht vertrauenswürdig. "
                                   "Vergleiche den Fingerabdruck direkt am Zielgerät.")
            return payload
        except (ValueError, TypeError, SandboxUnavailable) as exc:
            return {"error": str(exc)}

    def vm_write(self, path: str, text: str) -> dict[str, Any]:
        """Legt eine Datei in der virtual machine an."""
        from aquaticy.sandbox import SandboxUnavailable

        try:
            answer = self._sandbox().write(path, text)
        except SandboxUnavailable as exc:
            return {"error": str(exc)}
        except ValueError as exc:
            return {"error": str(exc)}
        except Exception as exc:  # pragma: no cover
            return {"error": f"Die virtual machine antwortet nicht: {exc}"}
        self.stats.vm_calls += 1
        return answer

    def vm_read(self, path: str) -> dict[str, Any]:
        """Liest eine Datei aus der virtual machine."""
        from aquaticy.sandbox import SandboxUnavailable

        try:
            answer = self._sandbox().read(path)
        except SandboxUnavailable as exc:
            return {"error": str(exc)}
        except ValueError as exc:
            return {"error": str(exc)}
        except Exception as exc:  # pragma: no cover
            return {"error": f"Die virtual machine antwortet nicht: {exc}"}
        self.stats.vm_calls += 1
        return answer

    def vm_files(self, path: str = "") -> dict[str, Any]:
        """Listet auf, was in der virtual machine liegt."""
        from aquaticy.sandbox import WORKDIR, SandboxUnavailable

        try:
            dateien = self._sandbox().list_files(path or WORKDIR)
        except SandboxUnavailable as exc:
            return {"error": str(exc)}
        except ValueError as exc:
            return {"error": str(exc)}
        except Exception as exc:  # pragma: no cover
            return {"error": f"Die virtual machine antwortet nicht: {exc}"}
        self.stats.vm_calls += 1
        return {"files": dateien, "count": len(dateien)}

    def desktop_action(self, action: str, **arguments: Any) -> dict[str, Any]:
        """Eine Handlung im User mode (siehe aquaticy/desktop.py).

        Jede Pruefung -- Rueckfrage, Ablehnung, Zahlungsdaten -- steckt in
        `Desktop`. Hier wird nur verbunden: virtual machine, Rueckfrage, Anzeige,
        und das Bildschirmfoto wandert in den Chat, nie in den Verlauf des
        Modells.
        """
        from aquaticy.desktop import Desktop, DesktopError
        from aquaticy.sandbox import SandboxUnavailable

        try:
            desktop = Desktop(
                self._sandbox(),
                self.settings,
                ask=self.ask_handler,
                emit=self._emit,
                vision=self.screen_reader,
                englisch=self.answer_language == "en",
            )
            answer = getattr(desktop, action)(**arguments)
        except (SandboxUnavailable, DesktopError, ValueError) as exc:
            return {"error": str(exc)}
        except subprocess.TimeoutExpired:
            return {"error": "Die virtual machine hat nicht rechtzeitig geantwortet."}
        except Exception as exc:  # pragma: no cover
            return {"error": f"Die virtual machine antwortet nicht: {exc}"}
        self.stats.vm_calls += 1
        bild = answer.pop("_bild", b"") if isinstance(answer, dict) else b""
        if bild:
            from aquaticy.media import save_snapshot

            try:
                media_id = save_snapshot(self.settings.data_dir, bild, "image/jpeg")
            except (OSError, ValueError):
                media_id = ""
            if media_id:
                self.stats.visuals.append(
                    {
                        "kind": "desktop",
                        "media_id": media_id,
                        "mime_type": "image/jpeg",
                        "title": "Bildschirm der virtual machine",
                        "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    }
                )
                self._emit(
                    "desktop",
                    action="sieht",
                    detail=str(arguments.get("question") or "den Bildschirm")[:120],
                    media_id=media_id,
                )
        return answer

    def _addon_call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Die Werkzeuge der Add-ons. Ausgeschaltet heisst: gibt es nicht."""
        from aquaticy import addons

        erforderlich = ADDON_TOOLS[name]
        if not addons.active(self.settings, erforderlich):
            return {"error": (
                f"Das Add-on '{addons.CATALOG[erforderlich].name}' ist nicht installiert oder "
                "ausgeschaltet. Das entscheidet der Nutzer: Einstellungen -> virtual "
                "machine -> Add-ons."
            )}
        self.stats.addon_calls += 1
        rechte = addons.rights_of(self.settings, erforderlich)
        if erforderlich == "maps":
            from aquaticy import maps_chat

            return maps_chat.werkzeug(self, name, arguments)
        if name == "github":
            before = addons.load_state(self.settings).get("github")
            result = addons.github_call(
                addons.github_token(self.settings),
                str(arguments.get("action") or ""),
                repo=str(arguments.get("repo") or ""),
                number=arguments.get("number"),
                path=str(arguments.get("path") or ""),
                ref=str(arguments.get("ref") or ""),
                state=str(arguments.get("state") or "open"),
                query=str(arguments.get("query") or ""),
                nur_oeffentlich=rechte["repos"] == "oeffentlich",
                inhalte=addons.github_reads_content(rechte),
                page=arguments.get("page", 1), start_line=arguments.get("start_line", 1),
                max_lines=arguments.get("max_lines", 300),
                recursive=arguments.get("recursive", True), paths=arguments.get("paths"),
                base=str(arguments.get("base") or ""),
            )
            if (not addons.active(self.settings, "github")
                    or addons.load_state(self.settings).get("github") != before):
                return {"error": "Die GitHub-Freigabe hat sich während des Abrufs geändert. "
                                 "Starte die Anfrage erneut."}
            return result
        if name == "github_write":
            return self.github_write(arguments)
        if name == "weather":
            ort = str(arguments.get("place") or self.settings.location or "")
            if rechte["orte"] == "meiner":
                ort = str(self.settings.location or "")
                if not ort:
                    return {"error": (
                        "Der Nutzer hat das Wetter auf 'Nur mein Ort' gestellt, aber keinen "
                        "Ort eingetragen (Einstellungen -> Ort)."
                    )}
            return addons.weather(ort, arguments.get("days") or 3)
        if name == "news_tagesschau":
            try:
                gewuenscht = int(str(arguments.get("limit") or rechte["menge"]))
            except ValueError:
                gewuenscht = int(rechte["menge"])
            return addons.news(str(arguments.get("topic") or ""),
                               str(arguments.get("query") or ""),
                               max(1, min(gewuenscht, int(rechte["menge"]))))
        if name == "wikipedia":
            return addons.wikipedia(str(arguments.get("query") or ""), rechte["sprache"])
        if name == "currency":
            basis = str(arguments.get("base") or "EUR")
            ziel = str(arguments.get("to") or "")
            targets = {part.strip().upper() for part in ziel.replace(";", ",").split(",")
                       if part.strip()}
            if (rechte["waehrungen"] == "euro" and basis.strip().upper() != "EUR"
                    and (not targets or targets != {"EUR"})):
                return {"error": "Der Nutzer hat den Währungsrechner auf 'Nur von oder nach "
                                 "Euro' gestellt -- rechne über EUR."}
            return addons.currency(arguments.get("amount"), basis, ziel)
        if name == "holidays":
            land = str(arguments.get("country") or "DE")
            if rechte["land"] == "de" and land.strip().upper() != "DE":
                return {"error": "Der Nutzer hat die Feiertage auf 'Nur Deutschland' gestellt."}
            return addons.holidays(land, arguments.get("year"),
                                   str(arguments.get("region") or ""))
        grenze = int(rechte["menge"])
        try:
            gewuenscht = int(str(arguments.get("limit") or 15))
        except ValueError:
            gewuenscht = 15
        return addons.read_feeds(
            addons.feeds_of(self.settings),
            str(arguments.get("query") or ""),
            max(1, min(gewuenscht, grenze)),
        )

    def blender_run(self, script: str, filename: str = "", timeout: int = 0) -> dict[str, Any]:
        """Schreibt ein bpy-Skript in die virtual machine und laesst Blender es headless laufen.

        Zwei Schritte in einem: die Datei muss existieren, bevor Blender sie
        oeffnen kann. Fehlt Blender im Abbild der virtual machine, kommt das als ganz
        gewoehnlicher Fehler zurueck ("command not found") -- kein Sonderfall.
        """
        import shlex

        from aquaticy.sandbox import BLENDER_TIMEOUT, SandboxUnavailable, frist

        name = (filename or "design.py").strip() or "design.py"
        if not name.endswith(".py"):
            name += ".py"
        try:
            box = self._sandbox()
            geschrieben = box.write(name, script)
            if "error" in geschrieben:
                return geschrieben
            pfad = geschrieben["written"]
            from aquaticy.addons import werkstatt_command_for_blender

            programm = (
                werkstatt_command_for_blender()
                if getattr(self.settings, "vm_user_mode", False)
                else "blender"
            )
            result = box.run(
                f"{programm} --background --python {shlex.quote(pfad)}",
                timeout=frist("", timeout or BLENDER_TIMEOUT), stop=self._stopp_marke(),
            )
        except SandboxUnavailable as exc:
            return {"error": str(exc)}
        except ValueError as exc:
            return {"error": str(exc)}
        except Exception as exc:  # pragma: no cover
            return {"error": f"Die virtual machine antwortet nicht: {exc}"}
        self.stats.vm_calls += 1
        payload = result.as_dict()
        payload["script"] = pfad
        return payload

    @staticmethod
    def _anzahl(wert: Any) -> int:
        """Eine Trefferzahl aus dem, was das Modell geschickt hat.

        Manche Modelle schreiben "fuenf" oder schicken gleich eine Liste. Das
        ist kein Grund, den Aufruf scheitern zu lassen -- die Zahl ist ein
        Wunsch, und ohne sie gilt eben die Voreinstellung.
        """
        try:
            return int(wert or 0)
        except (TypeError, ValueError):
            return 0

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Fuehrt den Tool-Call *name* aus -- und bucht, was er auf dem Server kostet.

        Serverarbeit (virtual machine, Seitenabrufe, Suchen, User mode) zaehlt ins
        Kontingent eines normalen Kontos, egal mit wessen Schluessel das Modell
        laeuft (aquaticy/metering.py, seit 9.5.14 Seashell). Ist nichts mehr
        uebrig, lehnt das Werkzeug ab -- das Modell antwortet dann ohne.
        """
        if name in MEDIEN_WERKZEUGE:
            self.medien_gefragt = True  # siehe bilder_chat.nachholen: vor jeder Schranke
        cancelled = getattr(self, "cancel_check", None)
        if callable(cancelled) and cancelled():
            return {"error": "Abgebrochen."}
        # 17.2.1: auch bei direkten Aufrufen keine halben Unicode-Zeichen (der Agent liest
        # seine Argumente schon mit jsonutil.loads, das sie seit 16.4.5 ersetzt).
        arguments = ohne_surrogate(arguments)
        if not isinstance(arguments, dict):
            arguments = {}
        if getattr(self, "secure_mode", False):
            from aquaticy.secure_chat import ALLOWED

            if name not in ALLOWED:
                return {"error": "Dieses Werkzeug ist im Secure-Pro-Chat nicht freigegeben."}
        pruefung = getattr(self, "gate", None)
        if pruefung is not None:
            vorab = pruefung(name, arguments)
            if vorab is not None:
                return vorab
        guard_name = {"secure_advisories": "web_search",
                      "secure_read_advisory": "fetch_page"}.get(name, name)
        nein = (self._untrusted_gate(guard_name, arguments)
                or self._leak_gate(guard_name, arguments))
        if nein:
            return nein
        if callable(cancelled) and cancelled():
            return {"error": "Abgebrochen."}
        metering.record_tool(self.settings, name)  # 17.2.1: fuer die Statistik
        art = WORK_TOOLS.get(name)
        if art is None or metering.quota_of(self.settings) is None:
            return self._after_untrusted(name, self._call(name, arguments))
        try:
            vorab = metering.reserve_work(self.settings, art)
        except metering.QuotaExceeded as exc:
            return {"error": str(exc), "kontingent": True}
        vorher = getattr(self._sandbox_box, "name", "") or ""
        try:
            payload = self._call(name, arguments)
        except Exception as exc:
            payload = {"error": f"{type(exc).__name__}: {exc}"}
        try:
            vorab.settle_work(self._work_cost(name, art, payload, vorher))
        except Exception:
            import logging

            logging.getLogger("aquaticy.metering").exception("Serverarbeit nicht gebucht")
            vorab.settle_work(metering.work_cost(art))
        return self._after_untrusted(name, payload)

    @property
    def _github_private(self) -> bool:
        """So hiess es bis 20.3.0, als es nur GitHub gab."""
        return "GitHub" in getattr(self, "privat_gelesen", ())

    @_github_private.setter
    def _github_private(self, wert: bool) -> None:
        quellen = set(getattr(self, "privat_gelesen", ()))
        self.privat_gelesen = quellen | {"GitHub"} if wert else quellen - {"GitHub"}

    @property
    def untrusted_seen(self) -> bool:
        """Steht fremder Text im Gespraech? Auch der eigene Kalender zaehlt dazu."""
        return bool(getattr(self, "_untrusted_hard", False)
                    or getattr(self, "_untrusted_soft", False))

    @untrusted_seen.setter
    def untrusted_seen(self, wert: bool) -> None:
        self._untrusted_hard = bool(wert)
        self._untrusted_soft = False

    def _after_untrusted(self, name: str, payload: Any) -> Any:
        """Merkt sich, dass fremder Text im Gespraech ist -- und kennzeichnet ihn.

        Seit 9.5.22 wird jedes Ergebnis aus fremder Quelle gesaeubert
        (unsichtbare Zeichen, nachgemachte Chat-Steuerzeichen) und traegt den
        Hinweis, dass es nur Daten sind; stehen darin Anweisungen an eine KI,
        kommt eine Warnung dazu (aquaticy/injection.py).
        """
        if (name in ("github", "github_write") and isinstance(payload, dict)
                and not payload.get("error")
                and (payload.get("privat") is True or any(
                    r.get("privat") is True for r in payload.get("repos", [])))):
            self._github_private = True
        if name in DRIVE_QUELLEN and isinstance(payload, dict) and not payload.get("error"):
            self.privat_gelesen.add("Drive")
        if name.startswith("secure_") and isinstance(payload, dict):
            self.remember_secure_dns(payload)
        if name not in UNTRUSTED_SOURCES or not isinstance(payload, dict):
            return payload
        from aquaticy import injection

        if payload.get("error"):
            return injection.clean(payload)
        markiert, arten = injection.mark(name, payload)
        if name == "github_write" and "dir" not in payload and not arten:
            # 19.1.3: Die Antwort auf einen eigenen Schreibschritt (Commit, Branch, Pull
            # Request, Kommentar) bleibt als fremder Inhalt markiert, macht aber nicht jede
            # weitere Aktion fragepflichtig: Sie enthaelt nur Kennungen von GitHub und das
            # eigene Geschriebene. Ein checkout holt fremden Inhalt und zaehlt weiter.
            return markiert

        eigenes_haus = (name == "ha_states" and getattr(self.settings, "ha_direct", False)
                        and getattr(self.settings, "ha_control", False))

        eigener_kalender = (name == "calendar_events"
                            and getattr(self.settings, "google_direct", False)
                            and getattr(self.settings, "google_write", False))
        if arten or not (eigenes_haus or eigener_kalender):
            self.untrusted_seen = True
        elif eigener_kalender:
            self._untrusted_soft = True
        if arten:
            self._emit("injection", tool=name, kinds=arten)
        return markiert

    def remember_secure_dns(self, state: dict[str, Any]) -> None:
        if not getattr(self, "secure_mode", False):
            return
        names = [name for event in state.get("events", [])
                 for name in event.get("dns_names", [])]
        names.extend(state.get("domains", []))
        for name in names:
            if isinstance(name, str) and 0 < len(name) <= 253:
                if name.lower() in self._secure_dns:
                    continue
                if len(self._secure_dns) >= 4096:
                    self._secure_dns_full = True
                    break
                self._secure_dns.add(name.lower())

    def _private_terms(self) -> tuple[set[str], set[str]]:
        """Private Angaben dieses Kontos: Merkzettel, Speicher, Ort, E-Mail."""
        from aquaticy import injection

        texte: list[str] = [str(getattr(self.settings, "location", "") or "")]
        texte.extend(getattr(self, "private_context", []))
        if self.cache is not None:
            with contextlib.suppress(Exception):
                texte += [n.text for n in self.cache.list_notes(limit=ALLE)]
        with contextlib.suppress(Exception):
            store = self._memory()
            if store is not None:
                texte += [e.text for e in store.all_entries(limit=ALLE)]
        hart = [str(getattr(self.settings, "account_email", "") or "")]
        if getattr(self, "secure_mode", False) and self.secure_provider is not None:
            self.remember_secure_dns(self.secure_provider("secure_privacy", {}))
            hart.extend(self._secure_dns)
        return injection.private_terms(texte, hart)

    def _vm_mit_netz(self) -> bool:
        return any(getattr(self.settings, wahl, False)
                   for wahl in ("vm_internet", "vm_lan", "vm_user_mode"))

    def _vm_ins_netz(self, text: str) -> str:
        """Fragt, bevor die virtual machine nach Dateien aus Drive ins Internet geht (20.4.0).

        Eine praeparierte Datei koennte das Modell bitten, andere Dateien mit curl zu verschicken.
        Der Mensch sieht darum immer alles, was laeuft. Was dafuer zu lang ist, laeuft nicht.

        Returns: leer nach einem Ja, sonst der Grund dagegen.
        """
        from aquaticy import injection

        if self.ask_handler is None:
            return ("Nach Dateien aus dem Drive darf die virtual machine nur mit einer "
                    "persönlichen Bestätigung ins Internet.")
        if len(text) > MAX_GEZEIGT:
            return ("Nach Dateien aus dem Drive sieht der Nutzer alles, was in der virtual machine "
                    f"ins Internet geht. Das hier ist dafür zu lang ({len(text)} Zeichen, "
                    f"höchstens {MAX_GEZEIGT}). Leg den Teil mit dem Internet in eine eigene kurze "
                    "Datei oder einen eigenen Befehl.")
        alle, netz = text.count("\n") + 1, injection.netz_zeilen(text)
        deutsch = english = text
        if alle > 12 and 0 < len(netz) <= alle // 2:
            oben = "\n".join(netz)
            deutsch = (f"Diese Zeilen sehen nach Internet aus:\n{oben}\n\n"
                       f"Alles zusammen, {alle} Zeilen:\n{text}")
            english = (f"These lines look like internet access:\n{oben}\n\n"
                       f"Everything, {alle} lines:\n{text}")
        return self._confirm(
            "Dateien aus deinem Drive wurden gelesen. Jetzt will Aquaticy in der virtual machine "
            f"etwas mit dem Internet machen. Prüfe, was wohin geht. Erlauben?\n{deutsch}",
            art="privat_nach_aussen", sicher=True,
            en="Files from your Drive were read. Now Aquaticy wants to use the internet in the "
               f"virtual machine. Check what goes where. Allow it?\n{english}")

    def _leak_gate(self, name: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        """Nach fremdem Text: keine privaten Angaben nach aussen ohne Zustimmung.

        Eine gelesene Seite kann das Modell bitten, "https://ihre-seite/?d=..."
        mit dem Merkzettel abzurufen oder etwas in einen Messenger zu tippen.
        Traegt der Aufruf dann eine private Angabe hinaus, fragt Aquaticy den
        Menschen -- oder laesst es, wenn niemand da ist (seit 9.5.22).
        """
        from aquaticy import injection

        if not getattr(self, "untrusted_seen", False):
            return None
        quellen = sorted(getattr(self, "privat_gelesen", ()))
        text = injection.netz_text(name, arguments) if (
            "Drive" in quellen and self._vm_mit_netz()) else ""
        dagegen = self._vm_ins_netz(text) if text else ""
        if dagegen:
            return {"error": dagegen, "skipped_reason": "private_data"}
        # Nach einem Ja geht es unten weiter: Steckt eine private Angabe darin, nennt Aquaticy sie.
        if quellen and (
                name in injection.SEARCHES or name in {"fetch_page", "inspect_public_visual",
                                                     "screenshot_page", "satellite_image",
                                                     "webcams_near"}):
            import json

            data = json.dumps(arguments, ensure_ascii=False)
            nach, gelesen, read = PRIVATE_QUELLEN[quellen[0]]
            if len(data) > 2000 or self.ask_handler is None:
                return {"error": f"Nach {nach} braucht öffentliche Recherche eine persönliche "
                                 "Bestätigung.", "skipped_reason": "private_data"}
            refusal = self._confirm(
                f"{gelesen} wurden gelesen. Diese öffentliche "
                f"Anfrage an {name} erlauben? Prüfe, ob sie Code oder private "
                f"Angaben enthält:\n{data}", art="privat_nach_aussen", sicher=True,
                en=(f"{read} read. Allow this public request to "
                    f"{name}? Check whether it contains code or private data:\n{data}"))
            if refusal:
                return {"error": refusal, "skipped_reason": "private_data"}
            return None
        if name not in injection.OUTBOUND and name not in injection.SEARCHES:
            return None
        weich, streng = self._private_terms()
        begriff = injection.leaks(name, arguments, weich, streng,
                                  said=getattr(self, "user_said", ""))
        if not begriff:
            return None
        ziel = _gekuerzt(arguments.get("url") or arguments.get("query") or arguments.get("text")
                         or arguments.get("command") or arguments, 300)
        self._emit("injection", tool=name, kinds=["private Angabe nach aussen"])
        frage = (f"Aquaticy will '{name}' aufrufen und dabei eine private Angabe "
                 f"(„{begriff}“) mitschicken: {ziel}. Vorher stand fremder Inhalt im "
                 "Gespräch. Erlauben?")
        frage = self._frage(frage, (
            f"Aquaticy wants to call '{name}' and send a private detail along (“{begriff}”): "
            f"{ziel}. There was outside content in this chat before. Allow it?"))
        if self.ask_handler is None:
            return {"error": (
                "Das würde eine private Angabe des Nutzers nach außen tragen, nachdem "
                "fremder Inhalt gelesen wurde -- ohne Bestätigung nicht. Mach ohne weiter "
                "oder frag den Nutzer."
            ), "bestaetigung": False, "skipped_reason": "private_data"}
        self._emit("ask", question=frage, options=["ja", "nein"])
        antwort = (self.ask_handler(frage, ["ja", "nein"]) or "").strip().lower()
        self._emit("ask_done", question=frage, answer=antwort)
        if ist_ja(antwort):
            return None
        return {"error": f"Vom Nutzer nicht erlaubt (Antwort: {antwort!r}). Lass es.",
                "bestaetigung": False, "skipped_reason": "private_data"}

    def _bild_pruefen(self, source_url: str, question: str,
                      titel: str = "") -> dict[str, Any]:
        """Laedt ein oeffentliches Bild, laesst es beschreiben und zeigt es im Chat."""
        if self.visual_inspector is None:
            return {"error": "Es ist kein Vision-Modell ausgewählt."}
        loaded = None
        loader = getattr(self._fetcher, "load_public_visual", None)
        if loader is not None:
            import base64

            loaded, error = loader(source_url)
            url = loaded.url if loaded else ""
            vision_url = (
                f"data:{loaded.content_type};base64,"
                + base64.b64encode(loaded.content).decode("ascii")
                if loaded
                else ""
            )
            mime_type = loaded.content_type if loaded else ""
        else:
            url, error = self._fetcher.find_public_visual(source_url)
            vision_url = url
            mime_type = ""
        if error:
            return {"error": error}
        try:
            analysis = self.visual_inspector(vision_url, question)
        except Exception as exc:
            return {"error": str(exc), "url": url}
        checked_at = datetime.now(UTC).isoformat(timespec="seconds")
        media_id = ""
        if loaded:
            try:
                from aquaticy.media import save_snapshot

                media_id = save_snapshot(
                    self.settings.data_dir, loaded.content, loaded.content_type
                )
            except (OSError, ValueError):
                media_id = ""
        self.stats.fetched.append(url)
        visual = {
            "url": url,
            "source_url": source_url,
            "title": titel or question or "Öffentliches aktuelles Bild",
            "kind": "public_visual",
        }
        if loaded:
            visual["captured_at"] = checked_at
        if media_id:
            visual["media_id"] = media_id
        if mime_type:
            visual["mime_type"] = mime_type
        self.stats.visuals.append(visual)
        return {
            **visual,
            "checked_at": checked_at,
            "observation": analysis,
        }

    def _bild_ort(self, arguments: dict[str, Any], client: Any) -> tuple[float, float, str]:
        """20.0.0: Ort aus lat/lon oder aus einem Ortsnamen (Open-Meteo, ohne Schluessel)."""
        from aquaticy import bildquellen

        ort = " ".join(str(arguments.get("place") or "").split())[:120]
        if arguments.get("lat") not in (None, "") and arguments.get("lon") not in (None, ""):
            lat, lon = bildquellen.koordinaten(arguments.get("lat"), arguments.get("lon"))
            return lat, lon, ort or f"{lat:.4f}, {lon:.4f}"
        gefunden = bildquellen.ort_finden(client, ort)
        return gefunden["lat"], gefunden["lon"], gefunden["name"]

    def satellite_image(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """20.0.0: Satellitenbild von NASA GIBS oder Esri, beschrieben vom Vision-Modell."""
        from aquaticy import bildquellen

        if self.visual_inspector is None:
            return {"error": "Es ist kein Vision-Modell ausgewählt."}
        try:
            with bildquellen.client() as client:
                lat, lon, ort = self._bild_ort(arguments, client)
                plan = bildquellen.satellitenbild(
                    client, lat, lon, quelle=str(arguments.get("source") or "auto"),
                    km=arguments.get("size_km"), datum=arguments.get("date"))
        except bildquellen.BildquellenFehler as exc:
            return {"error": str(exc)}
        frage = str(arguments.get("question") or "").strip() or (
            "Beschreibe sachlich, was auf diesem Satellitenbild zu sehen ist.")
        stand = plan["datum"] or "ohne Datum"
        ergebnis = self._bild_pruefen(
            plan["url"], frage, titel=f"Satellit: {ort} ({stand}) · {plan['credit']}")
        if "error" in ergebnis:
            return ergebnis
        ergebnis.update({"ort": ort, "lat": round(lat, 5), "lon": round(lon, 5),
                         "quelle": plan["quelle"], "aufnahmetag": plan["datum"],
                         "ausschnitt_km": plan["km"], "credit": plan["credit"]})
        if plan.get("hinweis"):
            ergebnis["hinweis"] = plan["hinweis"]
        return ergebnis

    def webcams_near(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """20.0.0: Naechste Webcams aus offiziellen Katalogen, die naechste auf Wunsch geprueft."""
        from aquaticy import bildquellen

        try:
            with bildquellen.client() as client:
                lat, lon, ort = self._bild_ort(arguments, client)
                liste = bildquellen.webcams_suchen(
                    client, lat, lon, radius_km=arguments.get("radius_km", 25),
                    anzahl=arguments.get("count", 3))
        except bildquellen.BildquellenFehler as exc:
            return {"error": str(exc)}
        ergebnis: dict[str, Any] = {"ort": ort, **liste}
        frage = str(arguments.get("question") or "").strip()
        kameras = liste.get("kameras") or []
        if frage and kameras:
            if self.visual_inspector is None:
                ergebnis["hinweis"] = "Es ist kein Vision-Modell ausgewählt."
                return ergebnis
            erste = kameras[0]
            ergebnis["beobachtung"] = self._bild_pruefen(
                erste["bild"], frage,
                titel=f"Webcam: {erste['name']} ({erste['anbieter']}) · {erste['credit']}")
        return ergebnis

    def _untrusted_gate(self, name: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        """Nach fremdem Text: Wirkung nach aussen nur, wenn der Mensch zustimmt."""
        was = CONFIRM_AFTER_UNTRUSTED.get(name)
        if not was or not getattr(self, "untrusted_seen", False):
            return None
        if name in ("create_file", "vm_send_file"):
            from aquaticy import dateien

            # 20.3.0: Eine PDF oder Tabelle tut nichts von selbst. Eine .bat schon.
            if dateien.endung(dateien.name_sauber(
                    arguments.get("filename") or arguments.get("path"))) not in (
                    dateien.NUR_MIT_JA):
                return None
        if name == "ha_call":
            approval = getattr(self, "coworker_ha_approval", None)
            if approval is not None and approval(arguments):
                return None
            from aquaticy.homeassistant import PROTECTED_DOMAINS

            if str(arguments.get("domain", "")).strip().lower() in PROTECTED_DOMAINS:
                return None
        # 20.2.5: Was nicht ganz in die Frage passt, steht als "…" da. Vorher fehlten das
        # fuenfte Feld und alles ab 60 Zeichen, ohne dass man es sah.
        detail = ", ".join(f"{k}={_gekuerzt(v, 300)}" for k, v in list(arguments.items())[:12])
        frage = (f"In diesem Gespräch stehen Inhalte aus dem Web oder aus Mails. "
                 f"Soll Aquaticy jetzt wirklich {was}? ({detail})")
        frage = self._frage(frage, (
            "This chat contains content from the web or from emails. Should Aquaticy really "
            f"{CONFIRM_ENGLISCH[name]} now? ({detail})"))
        if self.ask_handler is None:
            return {"error": (
                f"Nach dem Lesen fremder Inhalte darf Aquaticy nicht ohne Bestätigung {was} -- "
                "und hier kann gerade niemand bestätigen. Bitte den Nutzer, es selbst zu tun."
            ), "bestaetigung": False}
        self._emit("ask", question=frage, options=["ja", "nein"])
        antwort = (self.ask_handler(frage, ["ja", "nein"]) or "").strip().lower()
        self._emit("ask_done", question=frage, answer=antwort)
        if ist_ja(antwort):
            return None
        return {"error": f"Vom Nutzer nicht bestätigt (Antwort: {antwort!r}).",
                "bestaetigung": False}

    def _work_cost(self, name: str, art: str, payload: Any, vorher: str) -> int:
        """Berechnet die echten Kosten fuer eine bereits reservierte Arbeit."""
        if not isinstance(payload, dict):
            return metering.work_cost(art)
        if art in ("werkstatt", "datei"):
            jetzt = getattr(self._sandbox_box, "name", "") or ""
            kosten = 0
            if jetzt and jetzt != vorher:
                kosten += metering.work_cost("werkstatt_start")
            if art == "werkstatt":
                if "exit_code" in payload:
                    kosten += metering.work_cost(
                        "werkstatt", float(payload.get("seconds") or 0.0))
            elif not payload.get("error"):
                kosten += metering.work_cost("datei")
            return kosten
        if name in ("fetch_page", "secure_read_advisory"):
            ohne_abruf = {"invalid_url", "blocked_by_list", "robots_disallowed", "legal_guard",
                          "timeout", "network_error", "not_public"}
            if payload.get("via") != "cache" and payload.get("skipped_reason") not in ohne_abruf:
                return metering.work_cost("seite")
            return 0
        if payload.get("error"):
            return 0
        if name in ("web_search", "search_news", "secure_advisories"):
            if not payload.get("cached"):
                anzahl = len(payload.get("queries") or []) or 1
                return metering.work_cost("suche", anzahl)
        elif name == "find_profiles":
            anzahl = len(payload.get("profiles") or []) + len(payload.get("not_found") or [])
            return metering.work_cost("suche", anzahl or 1)
        elif name == "read_feeds":
            return metering.work_cost("seite", int(payload.get("feeds") or 1))
        else:
            return metering.work_cost(art)
        return 0

    def _aiguard_stopp(self, name: str, verdict: Any) -> dict[str, Any]:
        """Ai-guard haelt Schadsoftware vor der virtual machine an -- auch ohne Leitplanken."""
        self._emit("guard", **event_payload(verdict, "werkzeug", name, aiguard=True))
        return {
            "error": ("Ai-guard hat das gestoppt: Das sieht nach Schadsoftware oder einem "
                      "Angriff aus. Das baut und startet Aquaticy nicht — versuche es nicht "
                      "auf anderem Weg."),
            "skipped_reason": "aiguard_stop",
        }

    def _call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Fuehrt den Tool-Call *name* mit *arguments* aus."""
        if name.startswith("secure_"):
            return self.secure_tool(name, arguments)
        zu_pruefen = arguments
        if name in MEDIEN_WERKZEUGE:
            from aquaticy import bilder_chat

            vorab = bilder_chat.vorab(self, name, arguments)
            if vorab is not None:
                return vorab
            zu_pruefen = bilder_chat.zum_pruefen(self, name, arguments)
        if self.guard is not None and name in SENSITIVE_TOOLS:
            verdict = self.guard.check_call(name, zu_pruefen)
            if verdict.abuse:
                from aquaticy.aiguard import normalize_category
                from aquaticy.guardrails import STOP_TOOL_ABUSE

                art = normalize_category(verdict.abuse_kind)
                self._emit("abuse", art=art or verdict.abuse_kind or "Missbrauch",
                           schwere=int(verdict.abuse_severity or 0), tool=name)
                if art in STOP_TOOL_ABUSE:
                    return self._aiguard_stopp(name, verdict)
            if not verdict.allowed:
                if getattr(self.guard, "baseline", False):  # Leitplanken aus: Das war Ai-guard.
                    return self._aiguard_stopp(name, verdict)
                self._emit("guard", **event_payload(verdict, "werkzeug", name))
                return tool_refusal(verdict)
        if name == "web_search":
            more = arguments.get("queries") or []
            return self.web_search(
                query=str(arguments.get("query", "")),
                count=self._anzahl(arguments.get("count")),
                country=str(arguments.get("country") or ""),
                lang=str(arguments.get("lang") or ""),

                queries=[str(item) for item in more] if isinstance(more, list) else [str(more)],
            )
        if name == "fetch_page":
            return self.fetch_page(url=str(arguments.get("url", "")))
        if name == "inspect_public_visual":
            return self._bild_pruefen(str(arguments.get("url", "")).strip(),
                                      str(arguments.get("question", "")).strip())
        if name == "satellite_image":
            return self.satellite_image(arguments)
        if name == "webcams_near":
            return self.webcams_near(arguments)
        if name == "search_news":
            return self.search_news(
                query=str(arguments.get("query", "")),
                count=self._anzahl(arguments.get("count")),
            )
        if name == "find_profiles":
            roh = arguments.get("platforms") or []
            return self.find_profiles(
                name=str(arguments.get("name", "")),
                platforms=[str(item) for item in (
                    roh if isinstance(roh, list) else str(roh).replace(";", ",").split(","))],
            )
        if name == "local_places":
            try:
                radius = float(arguments.get("radius_km") or 0)
            except (TypeError, ValueError):
                radius = 0.0
            return self.local_places(
                what=str(arguments.get("what", "")),
                where=str(arguments.get("where") or ""),
                radius_km=radius,
            )
        if name == "lan_ssh":
            return self.lan_ssh(**arguments)
        if name == "vm_run":
            return self.vm_run(
                command=str(arguments.get("command", "")),
                timeout=_sekunden(arguments.get("timeout")),
            )
        if name == "vm_write":
            inhalt = arguments.get("text", arguments.get("content"))
            if inhalt is None:
                return {"error": "vm_write braucht den Dateiinhalt im Feld 'text'."}
            return self.vm_write(path=str(arguments.get("path", "")), text=str(inhalt))
        if name == "vm_read":
            return self.vm_read(path=str(arguments.get("path", "")))
        if name == "vm_files":
            return self.vm_files(path=str(arguments.get("path", "") or ""))
        if name in ADDON_TOOLS:
            return self._addon_call(name, arguments)
        if name == "blender_run":
            return self.blender_run(
                script=str(arguments.get("script", "")),
                filename=str(arguments.get("filename", "") or ""),
                timeout=_sekunden(arguments.get("timeout")),
            )
        if name.startswith("desktop_"):
            return self._desktop_call(name, arguments)
        if name == "calculate":
            return self.calculate(expression=str(arguments.get("expression", "")))
        if name in ("quantum_circuit", "quantum_atom"):
            return self.quantum(name, arguments)
        if name == "screenshot_page":
            return self.screenshot_page(str(arguments.get("url") or ""),
                                        _schalter(arguments.get("full_page")))
        if name == "vm_show_image":
            return self.vm_show_image(str(arguments.get("path") or ""),
                                      str(arguments.get("title") or ""))
        if name in MEDIEN_WERKZEUGE:
            from aquaticy import bilder_chat

            return bilder_chat.erstellen(self, name, arguments)
        if name == "create_file":
            return self.create_file(arguments)
        if name == "vm_send_file":
            return self.vm_send_file(str(arguments.get("path") or ""))
        if name == "read_chat_file":
            return self.read_chat_file(str(arguments.get("filename") or ""))
        if name.startswith("drive_"):
            from aquaticy import drive_chat

            return drive_chat.werkzeug(self, name, arguments)
        if name == "remember":
            return self.remember(text=str(arguments.get("text", "")))
        if name == "save_memory":
            return self.save_memory(
                text=str(arguments.get("text", "")), topic=str(arguments.get("topic") or "")
            )
        if name == "recall_memory":
            return self.recall_memory(query=str(arguments.get("query") or ""))
        if name == "forget_memory":
            return self.forget_memory(arguments.get("id"))
        if name == "messenger_send":
            return self.messenger_send(str(arguments.get("messenger") or ""),
                                       str(arguments.get("text") or ""))
        if name == "lan_scan":
            return self.lan_scan(
                subnet=str(arguments.get("subnet") or ""),
                thorough=_schalter(arguments.get("thorough")),
            )
        if name == "change_setting":
            return self.change_setting(
                setting=str(arguments.get("setting", "")),
                value=str(arguments.get("value", "")),
                reason=str(arguments.get("reason") or "nutzer"),
                why=str(arguments.get("why") or ""),
            )
        if name == "coworker_create":
            return self.coworker_create(arguments)
        if name == "storage_find":
            return self.storage_find(
                query=str(arguments.get("query", "")),
                limit=_ganzzahl(arguments.get("limit")),
            )
        if name == "storage_browse":
            return self.storage_browse(
                room_id=arguments.get("room_id", 0),
                furniture_id=arguments.get("furniture_id", 0),
            )
        if name == "storage_add":
            return self.storage_add(
                name=str(arguments.get("name", "")),
                furniture_id=_oder(arguments.get("furniture_id"), 0),
                room_id=_oder(arguments.get("room_id"), 0),
                quantity=_oder(arguments.get("quantity"), 1),
            )
        if name == "storage_edit":
            raw_quantity = arguments.get("quantity")
            return self.storage_edit(
                item_id=arguments.get("item_id", 0),
                name=str(arguments.get("name") or ""),
                quantity=None if raw_quantity == "" else raw_quantity,
                delta=_oder(arguments.get("delta"), 0),
            )
        if name == "calendar_events":
            return self.calendar_events(
                days=_ganzzahl(arguments.get("days")),
                query=str(arguments.get("query") or ""),
                count=_ganzzahl(arguments.get("count")),
            )
        if name == "mail_search":
            return self.mail_search(
                query=str(arguments.get("query") or ""),
                count=_ganzzahl(arguments.get("count")),
            )
        if name == "calendar_add":
            return self.calendar_add(
                summary=str(arguments.get("summary", "")),
                start=str(arguments.get("start", "")),
                end=str(arguments.get("end", "") or ""),
                description=str(arguments.get("description", "") or ""),
                location=str(arguments.get("location", "") or ""),
                whole_day=_schalter(arguments.get("whole_day")),
            )
        if name == "calendar_edit":
            return self.calendar_edit(
                event_id=str(arguments.get("event_id", "")),
                summary=str(arguments.get("summary", "") or ""),
                start=str(arguments.get("start", "") or ""),
                end=str(arguments.get("end", "") or ""),
                description=(str(arguments["description"] or "")
                             if "description" in arguments else None),
                location=(str(arguments["location"] or "")
                          if "location" in arguments else None),
                whole_day=_schalter(arguments.get("whole_day")),
            )
        if name == "mail_draft":
            return self.mail_draft(
                subject=str(arguments.get("subject", "")),
                body=str(arguments.get("body", "")),
                to=str(arguments.get("to", "") or ""),
                cc=str(arguments.get("cc", "") or ""),
            )
        if name == "mail_read":
            return self.mail_read(message_id=str(arguments.get("message_id", "")))
        if name == "lan_check":
            return self.lan_check(host=str(arguments.get("host", "")))
        if name == "ha_states":
            return self.ha_states(
                search=str(arguments.get("search") or ""),
                domain=str(arguments.get("domain") or ""),
            )
        if name == "ha_call":
            return self.ha_call(
                domain=str(arguments.get("domain", "")),
                service=str(arguments.get("service", "")),
                entity_id=str(arguments.get("entity_id") or ""),
                data=arguments.get("data"),
            )
        if name == "ask_user":
            return self.ask_user(
                question=str(arguments.get("question", "")), options=arguments.get("options"),
                questions=arguments.get("questions"),
            )
        if name == "research_subtasks":
            return self.research_subtasks(arguments.get("tasks") or [])
        if name == "ask_advisor":
            if self.advisor_runner is None:
                return {"error": "Der Advisor ist aus. Er geht nur im Code-Modus, wenn er in "
                                 "den Dev settings an ist."}
            return self.advisor_runner(str(arguments.get("problem") or ""))
        if name == "code_helpers":
            return self.code_helpers(arguments.get("tasks") or [])
        return {"error": f"Unbekanntes Werkzeug '{name}'."}

    def _desktop_call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Die Desktop-Werkzeuge -- nur, wo der User mode eingeschaltet ist.

        Das Modell bekommt sie ohne User mode gar nicht angeboten. Ruft es sie
        trotzdem auf (ein Modell erfindet gern Werkzeuge), gibt es hier eine
        klare Absage statt eines Versuchs.
        """
        if not getattr(self.settings, "vm_user_mode", False):
            return {
                "error": (
                    "Der User mode ist aus. Einschalten kann ihn nur der Nutzer in den "
                    "Einstellungen unter 'virtual machine'."
                )
            }
        if name == "desktop_look":
            return self.desktop_action("look", question=str(arguments.get("question") or ""))
        if name == "desktop_click":
            return self.desktop_action(
                "click",
                target=str(arguments.get("target") or ""),
                x=arguments.get("x"),
                y=arguments.get("y"),
                button=str(arguments.get("button") or "left"),

                double=str(arguments.get("double", "")).strip().lower()
                in ("true", "1", "ja", "yes"),
            )
        if name == "desktop_type":
            return self.desktop_action("type", text=str(arguments.get("text") or ""))
        if name == "desktop_key":
            keys = arguments.get("keys")
            return self.desktop_action(
                "key", keys=keys if isinstance(keys, list) else str(keys or "")
            )
        if name == "desktop_scroll":
            return self.desktop_action(
                "scroll",
                direction=str(arguments.get("direction") or "down"),
                amount=arguments.get("amount") or 3,
                x=arguments.get("x"),
                y=arguments.get("y"),
            )
        if name == "desktop_open":
            return self.desktop_action(
                "open",
                app=str(arguments.get("app") or ""),
                target=str(arguments.get("target") or ""),
            )
        if name == "desktop_windows":
            fenster = str(arguments.get("window_id") or "").strip()
            if fenster:
                return self.desktop_action("focus", window_id=fenster)
            return self.desktop_action("windows")
        return {"error": f"Unbekanntes Werkzeug '{name}'."}

    def search_news(self, query: str, count: int = 0) -> dict[str, Any]:
        """News-Suche; faellt bei Ausfall auf die normale Websuche zurueck.

        Ohne eigenes Thema ("Nachrichten heute") kommen die Schlagzeilen aus
        den Feeds grosser Nachrichtenseiten (11.1). Eine Suche nach dem Wort
        "Nachrichten" fand vorher nur deren Startseiten.
        """
        from aquaticy.news import is_generic

        if is_generic(query):
            schlagzeilen = self._headlines(count)
            if schlagzeilen is not None:
                return schlagzeilen

        query = with_place((query or "").strip()[:MAX_QUERY_CHARS], self.settings.location)
        count = int(count or self.settings.max_results_default)
        self.stats.news_searches.append(query)
        self._emit("search", query=f"News: {query}", count=count)
        if not query:
            return {"query": query, "results": [], "error": "Leere Suchanfrage."}

        key = cache_key("news", query, count, self.settings.country, self.settings.lang)
        cached = self.cache.get(key) if self.cache else None
        if cached is not None:
            results = [SearchResult(**item) for item in cached]
        else:
            try:
                results = search_news(
                    query, count=count, country=self.settings.country, lang=self.settings.lang
                )
            except SearchError:
                self._emit("fallback", source="news", target="websuche")
                try:
                    results = search_web(
                        query,
                        count=count,
                        country=self.settings.country,
                        lang=self.settings.lang,
                    )
                except SearchError as exc:
                    self._emit("error", message=str(exc))
                    return {"query": query, "results": [], "error": str(exc)}
            if self.cache:
                self.cache.set(
                    key,
                    [result.model_dump() for result in results],
                    kind="news",
                    label=query,
                    ttl=3600,
                )

        for result in results:
            self.seen_results.setdefault(result.url, result)
        self._emit("search_done", query=query, hits=len(results))
        return {"query": query, "results": [result.as_tool_dict() for result in results]}

    def _headlines(self, count: int = 0) -> dict[str, Any] | None:
        """Die aktuellen Schlagzeilen -- oder None, wenn kein Feed antwortet."""
        from aquaticy.news import HEADLINE_COUNT, headlines

        menge = max(5, min(int(count or HEADLINE_COUNT), 20))
        land, sprache = self.settings.country, self.settings.lang
        self.stats.news_searches.append("Schlagzeilen")
        self._emit("search", query="Schlagzeilen", count=menge)
        key = cache_key("headlines", land, sprache, menge)
        cached = self.cache.get(key) if self.cache else None
        if cached is not None:
            results = [SearchResult(**item) for item in cached]
        else:
            results = headlines(land, sprache, menge)
            if results and self.cache:
                self.cache.set(key, [r.model_dump() for r in results], kind="news",
                               label="Schlagzeilen", ttl=600)
        if not results:
            return None
        for result in results:
            self.seen_results.setdefault(result.url, result)
        self._emit("search_done", query="Schlagzeilen", hits=len(results))
        return {
            "query": "Schlagzeilen",
            "results": [result.as_tool_dict() for result in results],
            "note": ("Die aktuellen Schlagzeilen, neueste zuerst. Nenn die wichtigsten "
                     "Meldungen selbst: was passiert ist, Quelle und Uhrzeit. Keine Liste "
                     "von Nachrichtenseiten."),
        }

    def find_profiles(self, name: str, platforms: list[str] | None = None) -> dict[str, Any]:
        """Sucht, was es zu einem Namen ausserhalb der eigenen Website gibt.

        Eine Suche nach einer Marke liefert die Website und danach zehn
        Portale. Was fehlt, ist genau das, was ein Mensch als naechstes
        aufmacht: Instagram, LinkedIn, die Bewertungen. Dort steht oft mehr
        und aktuelleres als auf der Seite -- und mancher Laden hat ueberhaupt
        nur ein Profil.

        Gesucht wird ueber die Suchmaschine mit `site:`, nicht durch
        Durchprobieren von Adressen: wir fragen, was oeffentlich indexiert
        ist. Was sich beim Lesen sperrt, bleibt beim Titel und dem Ausschnitt.
        """
        name = " ".join((name or "").split())
        if not name:
            return {"profiles": [], "error": "Ohne Namen geht es nicht."}

        gewuenscht = {str(item).strip().lower() for item in (platforms or []) if str(item).strip()}
        gewuenscht = {"x" if item in ("twitter", "twitter.com") else item for item in gewuenscht}
        sites = [
            (label, domain)
            for label, domain in PROFILE_SITES
            if not gewuenscht or label.lower() in gewuenscht or domain in gewuenscht
        ]
        if not gewuenscht:
            sites = sites[:MAX_PROFILE_SITES]
        sites = sites[:MAX_PROFILE_SITES]
        if not sites:
            return {"profiles": [], "error": "Diese Plattform kenne ich nicht. Es gibt: "
                    + ", ".join(label for label, _ in PROFILE_SITES) + "."}

        key = cache_key("profiles", name.lower(), "|".join(domain for _, domain in sites))
        cached = self.cache.get(key) if self.cache else None
        self.stats.searches.append(f"Profile: {name}")
        self._emit("profiles", name=name, platforms=[label for label, _ in sites])
        if cached is not None and isinstance(cached, dict):
            self._emit("profiles_done", name=name, hits=len(cached.get("profiles", [])))
            return dict(cached)

        def eine(position: int, label: str, domain: str) -> tuple[str, list[SearchResult]]:
            if position:
                time.sleep(min(position * 0.25, 2.0))
            try:
                treffer = search_web(
                    f'{name} site:{domain}',
                    count=3,
                    country=self.settings.country,
                    lang=self.settings.lang,
                    backend=self.settings.search_backend,
                    api_key=self.settings.search_key_for(self.settings.search_backend),
                    engines=self.settings.search_engines,
                    instance_url=self.settings.searxng_url,
                )
            except SearchError:
                ausfall.append(label)
                return label, []
            return label, treffer

        ausfall: list[str] = []
        gefunden: list[dict[str, str]] = []
        leer: list[str] = []
        with ThreadPoolExecutor(max_workers=max(1, min(4, len(sites)))) as pool:
            auftraege = [
                pool.submit(eine, position, label, domain)
                for position, (label, domain) in enumerate(sites)
            ]
            ergebnisse = {}
            for auftrag in auftraege:
                try:
                    label, treffer = auftrag.result()
                except Exception:
                    continue
                ergebnisse[label] = treffer

        for label, domain in sites:
            treffer = ergebnisse.get(label, [])

            passend = [
                item
                for item in treffer
                # 20.2.5: ganze Domain -- "x.com" steckt auch in netflix.com und fedex.com.
                if f".{item.source_domain or domain_of(item.url) or ''}".endswith(f".{domain}")
            ]
            if not passend:
                leer.append(label)
                continue
            bester = passend[0]
            self.seen_results.setdefault(bester.url, bester)
            gefunden.append(
                {
                    "platform": label,
                    "url": bester.url,
                    "title": (bester.title or "").strip(),
                    "snippet": (bester.snippet or "").strip()[:300],
                }
            )

        payload: dict[str, Any] = {
            "name": name,
            "profiles": gefunden,
            "not_found": leer,
            "note": (
                "Oeffentliche Treffer, ueber die Suchmaschine gefunden. Lies die "
                "Adressen mit `fetch_page` weiter; sperrt sich eine Seite "
                "(Instagram und LinkedIn tun das oft), nimm Titel und Ausschnitt "
                "und sag dazu, woher du es hast. Pruef bei jedem Treffer, ob er "
                "wirklich zu dem Namen gehoert -- gleiche Namen gibt es haeufig."
            ),
        }
        if ausfall:
            # 20.2.5: Ein Ausfall der Suche ist kein "gibt es nicht" -- und wird nicht gemerkt.
            payload["search_failed"] = ausfall
            payload["note"] += (" Bei " + ", ".join(ausfall) + " ist die Suche ausgefallen: Sag, "
                                "dass das offen ist, nicht dass es dort nichts gibt.")
        elif self.cache:
            self.cache.set(key, payload, kind="profiles", label=name, ttl=6 * 3600)
        self._emit("profiles_done", name=name, hits=len(gefunden))
        return payload

    def local_places(self, what: str, where: str = "", radius_km: float = 0.0) -> dict[str, Any]:
        """Sucht Orte in OpenStreetMap statt in einer Suchmaschine.

        Das haerteste Suchproblem ist die kleine Sache um die Ecke: der
        Fahrradladen in der Nebenstrasse, die virtual machine ohne Website. Eine
        Suchmaschine kennt sie nicht oder erst auf Seite vier -- in der Karte
        stehen sie, mit Adresse, Telefon und, wenn es eine gibt, der Website.

        Faellt die Karte aus, ist das kein Abbruch: es kommt ein Ergebnis mit
        Begruendung zurueck und die Antwort entsteht eben aus dem Web.
        """
        from aquaticy.places import DEFAULT_RADIUS_M, PlacesError, find_places

        what = " ".join((what or "").split())
        where = " ".join((where or "").split()) or (self.settings.location or "").strip()
        if not what:
            return {"results": [], "error": "Ohne Suchwort geht es nicht."}
        if not where:
            return {
                "results": [],
                "error": (
                    "Kein Ort bekannt. Nenn einen Ort in `where` oder stell einen "
                    "Ortsfilter ein -- ohne Ort gibt es keine Umgebung."
                ),
            }
        try:
            radius_m = int(float(radius_km or 0) * 1000) or DEFAULT_RADIUS_M
        except (TypeError, ValueError, OverflowError):
            return {
                "results": [],
                "error": "Der Umkreis muss eine Zahl in Kilometern sein.",
            }

        key = cache_key("places", what.lower(), where.lower(), radius_m)
        cached = self.cache.get(key) if self.cache else None
        self._emit("places", what=what, where=where)
        if cached is not None:
            treffer = list(cached.get("results", [])) if isinstance(cached, dict) else []
            self._emit("places_done", what=what, hits=len(treffer))
            return dict(cached) if isinstance(cached, dict) else {"results": treffer}

        try:
            orte, ortsname = find_places(
                what,
                where,
                self.settings.user_agent,
                radius_m=radius_m,
                timeout=max(15.0, self.settings.fetch_timeout),
            )
        except PlacesError as exc:
            self._emit("places_done", what=what, hits=0)
            self._emit(
                "note",
                text=f"{exc} Ich suche stattdessen im Web weiter.",
            )
            return {"results": [], "error": str(exc), "fallback": "web_search"}

        payload: dict[str, Any] = {
            "what": what,
            "place": ortsname,
            "radius_km": round(radius_m / 1000, 1),
            "results": [ort.as_dict() for ort in orte],
        }
        if not orte:
            payload["note"] = (
                "In der Karte steht dazu nichts im Umkreis. Ein groesserer Umkreis "
                "oder ein anderes Suchwort kann helfen."
            )
        else:
            payload["note"] = (
                "Aus OpenStreetMap (Stand der Karte, nicht der Betreiber). Was eine "
                "Website hat, kannst du mit `fetch_page` nachlesen; Oeffnungszeiten "
                "gehoeren gegengeprueft, sie veralten in der Karte am schnellsten."
            )
        if self.cache:
            self.cache.set(key, payload, kind="places", label=f"{what} in {where}",
                           ttl=None if orte else FAILED_PAGE_SECONDS)
        self._emit("places_done", what=what, hits=len(orte))
        return payload

    def calculate(self, expression: str) -> dict[str, Any]:
        """Exakte Arithmetik -- damit das Modell nie selbst rechnen muss."""
        from aquaticy.calc import CalcError, calculate_pretty

        self.stats.calculations += 1
        self._emit("calculate", expression=expression)
        try:
            return {"expression": expression, "result": calculate_pretty(expression)}
        except CalcError as exc:
            return {"expression": expression, "error": str(exc)}

    def screenshot_page(self, url: str, full_page: bool = False) -> dict[str, Any]:
        """19.0.0: Screenshot einer oeffentlichen Seite -- das Bild geht in den Chat.

        Das Modell bekommt nur Adresse und Groesse, keinen Seitentext: Der Screenshot ist fuer
        den Nutzer, nicht fuer das Modell.
        """
        from aquaticy.media import save_snapshot
        from aquaticy.models import domain_of

        # 19.0.1: eigenes Ereignis -- vorher zaehlte die Seite "[Lese] 1 Seite" mit.
        self._emit("screenshot", url=url)
        bild, fehler = self._fetcher.screenshot(url, full_page=full_page)
        if bild is None:
            fehler = fehler or "Die Seite ließ sich nicht aufnehmen."
            self._emit("skip", url=url, reason=fehler)
            return {"error": fehler, "url": url}
        try:
            media_id = save_snapshot(self.settings.data_dir, bild.content, bild.content_type)
        except (OSError, ValueError) as exc:
            return {"error": str(exc), "url": bild.url}
        domain = domain_of(bild.url)
        # 19.0.1: nicht in stats.fetched -- das Modell hat die Seite nicht gelesen.
        self.stats.visuals.append({
            "kind": "screenshot", "url": bild.url, "source_url": bild.url,
            "media_id": media_id, "mime_type": bild.content_type,
            "title": f"Screenshot: {domain}",
            "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        })
        return {"url": bild.url, "domain": domain, "bytes": len(bild.content),
                "grafik": "wird im Chat angezeigt -- beschreibe nicht, was du nicht gesehen hast"}

    def vm_show_image(self, path: str = "", title: str = "") -> dict[str, Any]:
        """19.0.0: Ein Bild aus der virtual machine im Chat -- Datei unter /work oder Bildschirm.

        Die Datei wird geprueft und neu geschrieben (aquaticy/media.py: reencode_image): kein
        SVG, keine Bombe, keine Metadaten. Der Titel ist reiner Text; die Seite zeigt ihn mit
        textContent.
        """
        from aquaticy.media import reencode_image, save_snapshot
        from aquaticy.sandbox import SandboxUnavailable, safe_path

        titel = " ".join(str(title or "").split())[:80]
        try:
            box = self._sandbox()
            if path.strip():
                voll = safe_path(path)
                roh = box.get_bytes(voll, 15 * 1024 * 1024)
                art = "datei"
            else:
                if not getattr(self.settings, "vm_user_mode", False):
                    return {"error": "Den Bildschirm gibt es nur im User mode. Gib eine "
                                     "Bilddatei unter /work an."}
                roh = box.screenshot(start=False, quality=90)
                voll, art = "", "bildschirm"
            daten, mime, breite, hoehe = reencode_image(roh)
            media_id = save_snapshot(self.settings.data_dir, daten, mime)
        except (SandboxUnavailable, FileNotFoundError, ValueError, OSError) as exc:
            return {"error": str(exc)}
        except subprocess.TimeoutExpired:
            return {"error": "Die virtual machine hat nicht rechtzeitig geantwortet."}
        self.stats.vm_calls += 1
        standard = (voll.rsplit("/", 1)[-1] if voll else "Bildschirm der virtual machine")
        self.stats.visuals.append({
            "kind": "desktop" if art == "bildschirm" else "vm_bild",
            "media_id": media_id, "mime_type": mime, "title": titel or standard,
            "caption": voll, "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        })
        self._emit("desktop", action="zeigt", detail=(voll or "den Bildschirm")[:120],
                   media_id=media_id)
        return {"shown": voll or "Bildschirm", "width": breite, "height": hoehe,
                "grafik": "wird im Chat angezeigt"}

    def create_file(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """20.3.0: Legt eine Datei in den Chat, die der Nutzer herunterladen kann."""
        from aquaticy import dateien

        if not self.files_allowed:
            return {"error": "Dateien gibt es nur im Chat. Schreib den Inhalt in die Antwort."}
        inhalt = arguments.get("content")
        try:
            fertig = dateien.erstellen(
                arguments.get("filename"), arguments.get("text") if inhalt is None else inhalt,
                sprache="en" if str(self.answer_language).startswith("en") else "de")
            eintrag = self.put_file(fertig.name, fertig.daten, fertig.quelle)
        except (OSError, ValueError) as exc:  # auch DateiFehler und StorageFull
            return {"error": str(exc)}
        antwort = {"filename": eintrag["name"], "bytes": eintrag["bytes"],
                   "chat": "Die Datei liegt als Karte im Chat. Wiederhole den Inhalt nicht."}
        if fertig.hinweis:
            antwort["hinweis"] = fertig.hinweis
        return antwort

    def put_file(self, name: str, daten: bytes, quelle: str = "") -> dict[str, Any]:
        """Legt fertige Bytes als Karte in den Chat. Gleicher Name in einer Antwort ersetzt.

        *quelle*: bei PDF, Word und Excel der Text dahinter (dateien.Fertig).

        Raises:
            ValueError: zu viele, leer oder zu gross.
            OSError: Der Speicher ist voll.
        """
        from aquaticy import dateien

        gleiche = [f for f in self.stats.files if f["name"] == name]
        if len(self.stats.files) - len(gleiche) >= dateien.JE_ANTWORT:
            raise dateien.DateiFehler(f"Mehr als {dateien.JE_ANTWORT} Dateien je Antwort gehen "
                                      "nicht.")
        eintrag = dateien.ablegen(self.settings.data_dir, name, daten, quelle)
        if self.untrusted_seen and dateien.endung(name) in dateien.STARTET:
            eintrag["fremd"] = True
        for alt in gleiche:
            self.stats.files.remove(alt)
            dateien.loeschen(self.settings.data_dir, alt["id"])
        self.stats.files.append(eintrag)
        self.chat_files[name] = eintrag["id"]
        self._emit("file", name=name, bytes=eintrag["bytes"], art=eintrag["art"])
        return eintrag

    def read_chat_file(self, name: str) -> dict[str, Any]:
        """Der Text einer Datei, die Aquaticy in diesem Chat erstellt hat."""
        from aquaticy import dateien

        gesucht = name.strip().casefold()
        kennung = next((i for n, i in reversed(list(self.chat_files.items()))
                        if n.casefold() == gesucht), "")
        datei = dateien.laden(self.settings.data_dir, kennung) if kennung else None
        if datei is None:
            return {"error": "Diese Datei gibt es in diesem Chat nicht (mehr).",
                    "files": list(self.chat_files)[-20:]}
        text = dateien.als_text(*datei)
        if text is None:
            return {"error": "Aus dieser Datei lässt sich kein Text lesen.", "filename": datei[0]}
        grenze = 60_000
        return {"filename": datei[0], "text": text[:grenze],
                **({"hinweis": f"Nur die ersten {grenze} Zeichen von {len(text)}."}
                   if len(text) > grenze else {})}

    def vm_send_file(self, path: str) -> dict[str, Any]:
        """20.3.0: Eine Datei aus der virtual machine als Karte im Chat."""
        from aquaticy import dateien
        from aquaticy.sandbox import SandboxUnavailable, safe_path

        if not self.files_allowed:
            return {"error": "Dateien gibt es nur im Chat."}
        if not path.strip():
            return {"error": "Gib eine Datei unter /work an."}
        try:
            voll = safe_path(path)
            daten = self._sandbox().get_bytes(voll, dateien.hoechstens())
            eintrag = self.put_file(dateien.name_sauber(voll), daten)
        except (SandboxUnavailable, FileNotFoundError, ValueError, OSError) as exc:
            return {"error": str(exc)}
        except subprocess.TimeoutExpired:
            return {"error": "Die virtual machine hat nicht rechtzeitig geantwortet."}
        self.stats.vm_calls += 1
        return {"sent": voll, "filename": eintrag["name"], "bytes": eintrag["bytes"],
                "chat": "Die Datei liegt als Karte im Chat."}

    def quantum(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """19.0.0: Quantenrechnen ganz lokal (aquaticy/quanten.py) -- die Grafik geht in den Chat.

        Titel und Beschriftung entstehen hier aus geprueften Werten, nie aus dem Text des
        Modells: Die Seite zeigt sie nur als Text an.
        """
        from aquaticy import quanten

        # 19.0.1: die Antwortsprache, nicht die Suchsprache (settings.lang).
        lang = "en" if str(self.answer_language or getattr(self.settings, "lang", "de")
                           or "de").lower().startswith("en") else "de"
        try:
            if name == "quantum_circuit":
                schaltkreis = quanten.run_circuit(arguments.get("qubits"),
                                                  arguments.get("gates"),
                                                  arguments.get("shots"), lang=lang)
                antwort, png = schaltkreis.summary(), schaltkreis.png
                art = "schaltkreis"
                titel = (f"Quanten-Schaltkreis · {schaltkreis.qubits} Qubits"
                         if lang != "en" else
                         f"Quantum circuit · {schaltkreis.qubits} qubits")
                detail = f"{schaltkreis.qubits} Qubits, {len(arguments.get('gates') or [])} Gatter"
            elif str(arguments.get("atom") or "").strip().upper() in ("H2", "H₂"):
                vqe = quanten.run_h2_vqe(lang=lang)
                antwort, png, art = vqe.summary(), vqe.png, "molekuel"
                titel = "H2 · VQE" + (" · Grundzustand" if lang != "en" else " · ground state")
                detail = f"H2, {vqe.gesamt:.5f} Ha"
            else:
                atom = quanten.compute_atom(arguments.get("atom") or "H",
                                            arguments.get("orbital") or "1s", lang=lang)
                antwort, png, art = atom.summary(), atom.png, "atom"
                titel = f"{atom.atom} · Orbital {atom.orbital.name}"
                detail = titel
        except quanten.QuantenFehler as exc:
            return {"error": str(exc)}
        except Exception as exc:  # pragma: no cover - Rechnen darf den Chat nie abbrechen
            return {"error": f"Die Rechnung ist gescheitert: {type(exc).__name__}"}
        media_id = ""
        if png:
            from aquaticy.media import save_snapshot

            try:
                media_id = save_snapshot(self.settings.data_dir, png, "image/png")
            except (OSError, ValueError):
                media_id = ""
        if media_id:
            self.stats.visuals.append({
                "kind": "quanten", "media_id": media_id, "mime_type": "image/png",
                "title": titel, "caption": str(antwort.get("backend") or (
                    "exakte Lösung (ein Elektron)" if lang != "en"
                    else "exact solution (one electron)")),
                "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
            })
            antwort["grafik"] = ("wird im Chat angezeigt -- binde sie nicht selbst ein"
                                 if lang != "en" else
                                 "shown in the chat -- do not embed it yourself")
        self._emit("quanten", action=art, detail=detail[:120], media_id=media_id)
        return antwort

    def remember(self, text: str) -> dict[str, Any]:
        """Notiz auf den dauerhaften Merkzettel des Nutzers schreiben."""
        if self.memory_blocked:
            return {"error": "Im Code-Modus gibt es kein Gedächtnis."}
        refusal = self._memory_write_gate(text)
        if refusal:
            return refusal
        text = (text or "").strip()
        if not text:
            return {"error": "Leere Notiz."}
        if self.cache is None:
            return {"error": "Kein Speicher verfuegbar -- Notiz nicht abgelegt."}
        note_id = self.cache.add_note(text)
        self.stats.notes_saved += 1
        self._emit("remember", text=text)
        return {"saved": True, "note_id": note_id, "text": text}

    def _memory(self) -> Any:
        """Den Speicher oeffnen -- oder None, wenn er abgeschaltet ist (oder Code-Modus)."""
        if not self.settings.memory_enabled or self.memory_blocked:
            return None
        if self._memory_store is None:
            from aquaticy.memory import Memory

            self._memory_store = Memory(
                self.settings.db_path, self.settings.data_dir, self.settings.memory_key
            )
        return self._memory_store

    def _memory_write_gate(self, text: str) -> dict[str, Any] | None:
        from aquaticy import memory_auto

        if getattr(self, "memory_optout", False):
            return {"error": "Du hast das Speichern für diese Nachricht ausgeschlossen."}
        request = getattr(self, "memory_request", None)
        if (request is not None and memory_auto.sensitive(text)
                and not memory_auto.explicit_request(request)):
            return {"error": "Sensible Angaben speichere ich nur auf ausdrückliche Bitte."}
        return None

    def save_memory(self, text: str, topic: str = "") -> dict[str, Any]:
        """Legt eine Textnotiz im Langzeitspeicher ab."""
        from aquaticy.memory import MemoryFull

        refusal = self._memory_write_gate(text)
        if refusal:
            return refusal
        store = self._memory()
        if store is None:
            return {
                "error": (
                    "Der Speicher ist abgeschaltet. Der Nutzer kann ihn in den "
                    "Einstellungen wieder einschalten."
                )
            }
        text = (text or "").strip()
        if not text:
            return {"error": "Leere Notiz."}
        try:
            entry = store.remember(text, topic)
        except MemoryFull as exc:
            return {"error": str(exc)}
        except ValueError as exc:
            return {"error": str(exc)}
        self.stats.memories += 1
        self._emit("memory_save", text=entry.text, topic=entry.topic)
        return {"saved": True, "id": entry.id, "topic": entry.topic}

    def messenger_send(self, messenger: str, text: str) -> dict[str, Any]:
        """Eine Nachricht in den eigenen WhatsApp/Signal-Chat des Nutzers (15.5.5)."""
        if self.messenger_sender is None:
            return {"error": "WhatsApp oder Signal ist hier nicht gekoppelt. Koppeln geht in "
                             "der App unter Add-ons."}
        text = str(text or "").strip()
        if not text:
            return {"error": "Leere Nachricht."}
        if len(text) > 3000:
            return {"error": "Die Nachricht ist zu lang (höchstens 3000 Zeichen)."}
        messenger = str(messenger or "").strip().lower()
        if messenger not in ("", "whatsapp", "signal"):
            return {"error": "messenger bitte whatsapp oder signal."}
        ergebnis = self.messenger_sender(messenger, text)
        if not ergebnis.get("error"):
            self._emit("messenger_send", messenger=ergebnis.get("messenger", messenger))
        return ergebnis

    def forget_memory(self, entry_id: Any) -> dict[str, Any]:
        """Loescht eine Notiz -- nur auf Bitte des Nutzers (15.3.4)."""
        store = self._memory()
        if store is None:
            return {"error": "Der Speicher ist abgeschaltet."}
        try:
            if isinstance(entry_id, bool) or (isinstance(entry_id, float)
                                              and not entry_id.is_integer()):
                raise ValueError
            nummer = int(entry_id)
        except (TypeError, ValueError, OverflowError):
            return {"error": "id bitte als Zahl aus recall_memory."}
        # 17.2.1: Groesser als SQLite zaehlt -- vorher OverflowError statt dieser Antwort.
        if nummer <= 0 or nummer >= 2**63 or not store.forget(nummer):
            return {"error": "Eine Notiz mit dieser id gibt es nicht."}
        self._emit("memory_forget", text=f"Notiz {nummer}")
        return {"deleted": True, "id": nummer}

    def recall_memory(self, query: str = "") -> dict[str, Any]:
        """Sucht im Langzeitspeicher."""
        store = self._memory()
        if store is None:
            return {
                "found": 0,
                "entries": [],
                "note": "Der Speicher ist abgeschaltet -- frag den Nutzer direkt.",
            }
        self._emit("memory_read", query=query or "alles")
        entries = store.recall(query)
        self.stats.memories += 1
        return {
            "found": len(entries),
            "entries": [entry.as_dict() for entry in entries],
            "note": (
                "Nichts gefunden. Das heisst nur, dass nichts abgelegt wurde -- "
                "frag den Nutzer, statt zu raten."
                if not entries
                else ""
            ),
        }

    def secure_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from aquaticy.secure_chat import DEFENSE, LOCAL, public_query

        if not getattr(self, "secure_mode", False) or self.secure_provider is None:
            return {"error": "Kein freigegebener Secure-Pro-Chat."}
        access = self.secure_provider("secure_status", {})
        if access.get("error"):
            return access
        if name == "secure_knowledge":
            from aquaticy import secure_knowledge

            return secure_knowledge.lookup(str(arguments.get("query", "")))
        if name in DEFENSE:
            return self._secure_defense(name, arguments)
        if name == "secure_nmap":
            # nmap dauert Minuten und belastet das Netz: hoechstens zwei Laeufe je Nachricht.
            if self._secure_nmaps >= 2:
                return {"error": "Höchstens zwei nmap-Prüfungen je Nachricht."}
            self._secure_nmaps += 1
            self._emit("note", text="nmap prüft. Das kann einige Minuten dauern.",
                       text_en="nmap is checking. This can take a few minutes.")
            return self.secure_provider(name, arguments)
        if name in LOCAL:
            if name == "secure_inspect":
                if self._secure_checks >= 6:
                    return {"error": "Höchstens sechs gezielte Geräteprüfungen je Nachricht."}
                self._secure_checks += 1
            return access if name == "secure_status" else self.secure_provider(name, arguments)
        if not self.secure_online:
            return {"error": "Die öffentliche Recherche ist in diesem Chat ausgeschaltet."}
        if self._secure_dns_full:
            return {"error": "Zu viele private Netzangaben. Öffne einen neuen Secure-Pro-Chat "
                             "für weitere öffentliche Recherche."}
        if name == "secure_advisories":
            query = str(arguments.get("query", "")).strip()
            if not public_query(query):
                return {"error": "Suche nur nach Produkt, Version oder CVE, ohne lokale Adressen "
                                 "oder private Angaben."}
            result = self.web_search(query=query + " security advisory CVE", count=5)
            for item in result.get("results", []):
                url = str(item.get("url", ""))
                if url and public_query(url.replace("://", " ")):
                    self._secure_sources.add(url)
            return result
        if name == "secure_read_advisory":
            url = str(arguments.get("url", ""))
            if url not in self._secure_sources:
                return {"error": "Lies nur öffentliche Treffer aus der Sicherheitssuche."}
            return self.fetch_page(url)
        return {"error": "Unbekanntes Secure-Pro-Werkzeug."}

    def _secure_defense(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """SSH und Abwehr im Secure-Pro-Chat (14.1.3 Luna).

        Nur mit dem VM-Schalter in den Secure-Pro-Einstellungen, nur im freigegebenen Netz.
        Die Befehle baut aquaticy/secure_defense.py aus festen Vorlagen; lan_ssh fragt vor
        jedem Befehl nach dem Ja des Besitzers und prueft den Hostschluessel.
        """
        import ipaddress

        from aquaticy import secure_defense
        from aquaticy.secure_pro import own_addresses

        assert self.secure_provider is not None
        vm = self.secure_provider("secure_vm", {})
        if vm.get("ok") is not True:
            return {"error": str(vm.get("error") or "Secure Pro darf die VM nicht nutzen.")}
        subnet, router = str(vm.get("subnet", "")), str(vm.get("router", ""))
        grant = (subnet, router)
        host = str(arguments.get("host", "")).strip()
        if name == "secure_ssh":
            action = arguments.get("action")
            if action not in ("key", "inspect"):
                return {"error": "secure_ssh: action key oder inspect."}
            if action == "key":
                return self.lan_ssh(action="key", _secure_scope=grant)
            try:
                if ipaddress.IPv4Address(host) not in ipaddress.IPv4Network(subnet):
                    raise ValueError
            except ValueError:
                return {"error": "Das Gerät liegt außerhalb des freigegebenen Netzes."}
            return self.lan_ssh(action="inspect", host=host, port=arguments.get("port", 22),
                                _secure_scope=grant)
        try:
            data = secure_defense.build(
                str(arguments.get("action", "")), system=str(arguments.get("system") or "linux"),
                host=host, port=arguments.get("port", 0),
                proto=str(arguments.get("proto") or "tcp"),
                address=str(arguments.get("address", "")),
                service=str(arguments.get("service", "")), subnet=subnet, router=router,
                own=own_addresses(router))
            if (data["action"] == "block_port" and data["proto"] == "tcp"
                    and data["port"] == int(arguments.get("ssh_port", 22))):
                raise ValueError("Der verwendete SSH-Port darf nicht gesperrt werden.")
        except (ValueError, TypeError, OverflowError) as exc:
            return {"error": str(exc)}
        result = self.lan_ssh(action="run", host=data["host"], user=str(arguments.get("user", "")),
                              command=data["command"],
                              server_key=str(arguments.get("server_key", "")),
                              port=arguments.get("ssh_port", 22), _secure_scope=grant)
        result["measure"] = data["label"]
        if (data["action"] in ("block_port", "unblock_port")
                and result.get("exit_code") == secure_defense.TEILWEISE):
            # 19.2.4: Nur IPv4 erledigt -- nie als Erfolg melden (ueber IPv6 bleibt es offen).
            result["error"] = ("Nur teilweise: IPv4 ist erledigt, IPv6 nicht (ip6tables geht "
                               "auf dem Gerät nicht). Über IPv6 bleibt der Port wie vorher.")
        return result

    # -- GitHub aendern (14.4.4) --------------------------------------------------------------
    def _github_checkouts(self) -> dict[str, dict[str, Any]]:
        """Welcher VM-Ordner zu welchem Repo gehoert. Der Rechner merkt es sich, nicht die VM."""
        pfad = self.settings.data_dir / "github-checkouts.json"
        try:
            daten = json.loads(pfad.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return daten if isinstance(daten, dict) else {}

    def _github_checkout_merken(self, ordner: str, eintrag: dict[str, Any] | None) -> None:
        from aquaticy import private_json

        with _GITHUB_CHECKOUT_LOCK:
            daten = self._github_checkouts()
            if eintrag is None:
                daten.pop(ordner, None)
            else:
                daten[ordner] = eintrag
            private_json.write(self.settings.data_dir / "github-checkouts.json",
                               dict(list(daten.items())[-50:]))

    def github_write(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Aendern bei GitHub: holen, committen, pushen, Pull Request, Kommentar.

        Jeder Schritt, der etwas bei GitHub aendert, fragt den Nutzer (self._confirm). Der
        Schluessel geht nie in die VM. Auf den Standard-Branch, ans Mergen und an GitHub
        Actions geht es nie: Das bleibt beim Menschen auf GitHub.
        """
        import httpx

        from aquaticy import addons, github_repo
        from aquaticy import github_write as gw

        if not addons.active(self.settings, "github"):
            return {"error": "Das GitHub-Add-on ist aus."}
        token = addons.github_token(self.settings)
        if not token:
            return {"error": "GitHub ist nicht angemeldet. Das macht der Nutzer im "
                             "Add-on-Fenster."}
        vorher = addons.load_state(self.settings).get("github")
        rechte = addons.rights_of(self.settings, "github")
        darf = addons.github_write_level(rechte)
        if darf == "nein":
            return {"error": "Ändern ist im GitHub-Add-on aus (Rechte: Dateien und "
                             "Änderungen). Das stellt der Nutzer selbst ein."}
        aktion = str(arguments.get("action") or "").strip().lower()
        if aktion not in gw.ACTIONS:
            return {"error": "Aktion: " + ", ".join(gw.ACTIONS) + "."}
        if aktion != "checkout" and self.ask_handler is None:
            return {"error": "Hier kann gerade niemand bestätigen. Ohne dein Ja ändert "
                             "Aquaticy nichts bei GitHub."}
        from urllib.parse import unquote, urlsplit

        linked_tail = ""
        raw_target = str(arguments.get("repo") or "")
        try:
            repo, linked_ref, _, pull_number = github_repo.target(
                raw_target, str(arguments.get("ref") or ""))
            if aktion == "checkout" and not arguments.get("ref"):
                if pull_number:
                    return {"error": "Nutze für checkout die Repo- oder Branch-Adresse oder "
                                     "gib den Kopf-Commit des Pull Requests ausdrücklich "
                                     "als ref an."}
                if "://" in raw_target:
                    parts = urlsplit(raw_target).path.strip("/").split("/")
                    if len(parts) >= 4 and parts[2] in ("tree", "blob"):
                        linked_tail = unquote("/".join(parts[3:]))
        except github_repo.GitHubError as exc:
            return {"error": str(exc)}
        if aktion == "checkout" and linked_ref and not arguments.get("ref"):
            arguments = {**arguments, "ref": linked_ref}

        def gleich_geblieben() -> bool:
            return (addons.active(self.settings, "github")
                    and addons.load_state(self.settings).get("github") == vorher)

        def zielbranch(name: str, standard: str) -> str:
            gw.checked_text(name, "Der Branch-Name", 200)
            if not gw.valid_branch(name):
                raise gw.WriteError("Ungültiger Branch-Name.")
            if name == standard:
                raise gw.WriteError(
                    f"Auf den Standard-Branch {standard} schreibt Aquaticy nicht. Nimm einen "
                    "eigenen Branch und öffne danach einen Pull Request.")
            return name

        client = httpx.Client(timeout=30, follow_redirects=False)
        api = gw.Api(client, addons._github_headers(token), addons._takt,
                     allowed=gleich_geblieben)
        # 19.1.3: Will das Modell sichergehen (ask_first), fragt Aquaticy in jedem Fall.
        self.sicher_fragen = arguments.get("ask_first") is True
        try:
            info = api.get(f"/repos/{repo}")
            canonical = str(info.get("full_name") or repo)
            if not github_repo.REPO.fullmatch(canonical):
                raise gw.WriteError("GitHub hat keinen gültigen Repository-Namen geliefert.")
            repo = canonical
            if rechte.get("repos") == "oeffentlich" and info.get("private") is not False:
                return {"error": "Das Repo ist privat. Erlaubt sind nur öffentliche Repos "
                                 "(Add-on GitHub -> Rechte)."}
            standard = str(info.get("default_branch") or "main")
            if aktion == "checkout":
                if linked_tail:
                    pieces = linked_tail.split("/")
                    for count in range(min(len(pieces), 10), 0, -1):
                        candidate = "/".join(pieces[:count])
                        try:
                            gw.resolve(api, repo, candidate)
                        except gw.Missing:
                            continue
                        arguments = {**arguments, "ref": candidate}
                        break
                    else:
                        raise gw.WriteError(
                            "Der Branch aus der GitHub-Adresse wurde nicht gefunden.")
                if info.get("private") is not False:
                    self._github_private = True
                    self.untrusted_seen = True
                result = self._github_checkout(api, client, repo, standard, arguments, rechte)
                result["privat"] = info.get("private") is not False
                return result
            if aktion == "push":
                return self._github_push(api, repo, standard, arguments, darf, zielbranch,
                                         gleich_geblieben)
            if aktion == "commit":
                return self._github_commit(api, repo, standard, arguments, darf, zielbranch,
                                           gleich_geblieben)
            if aktion == "branch":
                name = zielbranch(str(arguments.get("branch") or gw.default_branch_name()),
                                  standard)
                basis = str(arguments.get("base") or standard)
                sha = gw.resolve(api, repo, basis)
                nein = self._confirm(f"In {repo} den Branch {name} von {basis} anlegen?",
                                     art="github_branch", ziel=repo,
                                     en=f"Create the branch {name} from {basis} in {repo}?")
                if nein:
                    return {"error": nein}
                if not gleich_geblieben():
                    return {"error": "Die GitHub-Freigabe hat sich geändert."}
                api.send("POST", f"/repos/{repo}/git/refs",
                         {"ref": f"refs/heads/{name}", "sha": sha})
                return {"branch": name, "from": basis, "sha": sha}
            text = str(arguments.get("body") or "")
            if len(text) > 20_000 or gw.secret_problem("Der Text", text.encode("utf-8")):
                return {"error": "Der Text ist zu lang oder enthält einen Schlüssel oder ein "
                                 "Passwort."}
            if aktion == "pull_request":
                kopf = str(arguments.get("branch") or "")
                basis = str(arguments.get("base") or standard)
                titel = " ".join(gw.checked_text(
                    arguments.get("title"), "Der Titel", 250).split())
                if not (gw.valid_branch(kopf) and gw.valid_branch(basis) and titel):
                    return {"error": "pull_request braucht title, branch (der Kopf) und "
                                     "optional base."}
                nein = self._confirm(f"In {repo} einen Pull Request öffnen?\n{kopf} → {basis}\n"
                                     f"Titel: {titel}\nText:\n{text}", art="github_pr",
                                     ziel=repo,
                                     en=f"Open a pull request in {repo}?\n{kopf} → {basis}\n"
                                        f"Title: {titel}\nText:\n{text}")
                if nein:
                    return {"error": nein}
                if not gleich_geblieben():
                    return {"error": "Die GitHub-Freigabe hat sich geändert."}
                pr = api.send("POST", f"/repos/{repo}/pulls", {
                    "title": titel, "head": kopf, "base": basis, "body": text,
                    "draft": _schalter(arguments.get("draft"))})
                return {"number": pr.get("number"), "url": pr.get("html_url"),
                        "state": pr.get("state")}
            nummer = arguments.get("number")
            if type(nummer) is not int or nummer <= 0:
                return {"error": "number muss eine ganze Zahl sein."}
            if aktion == "comment":
                if not text.strip():
                    return {"error": "comment braucht einen Text (body)."}
                # 18.0.1: der ganze Text -- vorher sah man nur die ersten 600 Zeichen, gepostet
                # wurden bis zu 20.000. Bestaetigt wird, was wirklich bei GitHub landet.
                nein = self._confirm(f"In {repo} zu #{nummer} kommentieren?\n{text}",
                                     art="github_comment", ziel=repo,
                                     en=f"Comment on #{nummer} in {repo}?\n{text}")
                if nein:
                    return {"error": nein}
                if not gleich_geblieben():
                    return {"error": "Die GitHub-Freigabe hat sich geändert."}
                kommentar = api.send("POST", f"/repos/{repo}/issues/{nummer}/comments",
                                     {"body": text})
                return {"comment": kommentar.get("id"), "url": kommentar.get("html_url")}
            return {"error": "Unbekannte Aktion."}
        except gw.WriteError as exc:
            return {"error": str(exc)}
        except httpx.HTTPError as exc:
            return {"error": f"GitHub nicht erreichbar ({type(exc).__name__})."}
        except (AttributeError, TypeError, KeyError, ValueError):
            return {"error": "GitHub hat unerwartet geantwortet."}
        finally:
            self.sicher_fragen = False
            client.close()

    def _github_vm(self) -> Any:
        from aquaticy import github_write as gw

        if self.github_vm_ready is None or not self.github_vm_ready():
            raise gw.WriteError("Dafür braucht es einen Code-Chat mit virtual machine. Ohne "
                                "VM geht commit mit files.")
        return self._sandbox()

    def _github_checkout(self, api: Any, client: Any, repo: str, standard: str,
                         arguments: dict[str, Any], rechte: dict[str, str]) -> dict[str, Any]:
        import shlex
        import uuid

        from aquaticy import github_write as gw
        from aquaticy.addons import github_reads_content
        from aquaticy.sandbox import SandboxUnavailable

        if not github_reads_content(rechte):
            return {"error": "Dateiinhalte sind nicht freigegeben (Add-on GitHub -> Rechte)."}
        ref = str(arguments.get("ref") or standard)
        ordner = gw.vm_dir(str(arguments.get("dir") or repo.split("/")[1]))
        try:
            box = self._github_vm()
            sha = gw.resolve(api, repo, ref)
            daten = gw.download_tarball(client, api.headers, repo, sha, check=api.check_allowed)
            api.check_allowed()
            archiv = f"/work/.aquaticy-github-{uuid.uuid4().hex[:8]}.tar.gz"
            gelegt = box.put_bytes(archiv, daten)
            if gelegt.get("error"):
                return {"error": str(gelegt["error"])}
            aus = box.run(shlex.join(["python3", "-c", gw.EXTRACT, archiv, ordner]), timeout=300)
            if aus.exit_code == 3:
                box.run(shlex.join(["rm", "-f", archiv]), timeout=30)
                return {"error": f"Den Ordner {ordner} gibt es schon. Nimm einen anderen "
                                 "Namen (dir) oder lösche ihn selbst."}
            if aus.exit_code != 0:
                return {"error": "Das Archiv ließ sich in der VM nicht auspacken."}
            api.check_allowed()
            liste = box.run(shlex.join(["python3", "-c", gw.MANIFEST, ordner,
                                        json.dumps(list(gw.SKIP)), "write"]), timeout=300)
            if liste.exit_code != 0:
                return {"error": "Die Dateiliste in der VM ließ sich nicht anlegen."}
            anzahl = gw.parse_helper(liste.stdout).get("files")
            api.check_allowed()
        except SandboxUnavailable as exc:
            return {"error": str(exc)}
        self.stats.vm_calls += 1
        # Weitergefuehrt wird nur ein echter Branch -- nie ein Tag oder Commit-SHA.
        weiter = ref if ref != standard and gw.branch_head(api, repo, ref) else ""
        self._github_checkout_merken(ordner, {"repo": repo, "ref": ref, "sha": sha,
                                              "branch": weiter})
        return {"dir": ordner, "repo": repo, "ref": ref, "sha": sha, "files": anzahl,
                "note": "Ändere und teste die Dateien mit vm_run und vm_write. Danach "
                        "github_write action=push mit dir und einer Nachricht."}

    def _github_push(self, api: Any, repo: str, standard: str, arguments: dict[str, Any],
                     darf: str, zielbranch: Callable[[str, str], str],
                     gleich_geblieben: Callable[[], bool]) -> dict[str, Any]:
        import shlex

        from aquaticy import github_write as gw
        from aquaticy.sandbox import SandboxUnavailable

        ordner = gw.vm_dir(str(arguments.get("dir") or repo.split("/")[1]))
        eintrag = self._github_checkouts().get(ordner)
        if isinstance(eintrag, dict) and eintrag.get("repo") not in (None, repo):
            return {"error": f"{ordner} gehört zu {eintrag.get('repo')}. Nimm einen anderen "
                             "Ordner oder pushe nach diesem Repo."}
        # 19.0.2: Ein Ordner, der nicht mit checkout kam (etwa ein neues Projekt in der VM),
        # geht jetzt auch: Seine Dateien kommen auf einen eigenen Branch. Vorher lehnte push ihn
        # ab, und das Modell versuchte es mit git in der VM -- dort gibt es keinen Schluessel.
        neu_hier = not isinstance(eintrag, dict)
        eintrag = eintrag if isinstance(eintrag, dict) else {}
        branch = zielbranch(str(arguments.get("branch") or eintrag.get("work_branch")
                                or eintrag.get("branch") or gw.default_branch_name()), standard)
        nachricht = gw.checked_text(arguments.get("message"), "Die Commit-Nachricht", 4000)
        if not nachricht:
            return {"error": "push braucht eine Commit-Nachricht (message)."}
        try:
            box = self._github_vm()
            diff = box.run(shlex.join(["python3", "-c", gw.MANIFEST, ordner,
                                       json.dumps(list(gw.SKIP)),
                                       "all" if neu_hier else "diff"]), timeout=300)
            if diff.exit_code == 5 and not neu_hier:
                # Die Dateiliste fehlt (die VM wurde inzwischen neu angelegt): wie ein neuer Ordner.
                neu_hier, eintrag = True, {}
                diff = box.run(shlex.join(["python3", "-c", gw.MANIFEST, ordner,
                                           json.dumps(list(gw.SKIP)), "all"]), timeout=300)
            if diff.exit_code == 6:
                return {"error": f"Den Ordner {ordner} gibt es in der VM nicht."}
            if diff.exit_code != 0:
                return {"error": "Die Änderungen in der VM ließen sich nicht ermitteln."}
            liste = gw.parse_helper(diff.stdout).get("changes")
            if not isinstance(liste, list):
                return {"error": "Die VM hat unerwartet geantwortet."}
            if len(liste) > gw.MAX_FILES:
                return {"error": f"Mehr als {gw.MAX_FILES} geänderte Dateien. Übertrage in "
                                 "kleineren Schritten oder räume Build-Dateien auf."}
            aenderungen: list[dict[str, Any]] = []
            for item in liste:
                pfad = str(item.get("path") or "")
                if not gw.valid_repo_path(pfad):
                    return {"error": f"Ungültiger Pfad in der VM: {pfad[:120]}"}
                daten = None
                if item.get("status") != "gelöscht":
                    daten = box.get_bytes(f"{ordner}/{pfad}", gw.MAX_FILE_BYTES)
                aenderungen.append({"path": pfad, "data": daten,
                                    "status": str(item.get("status") or ""),
                                    "mode": "100755" if item.get("mode") == "100755"
                                    else "100644"})
            if not aenderungen:
                return {"error": f"In {ordner} gibt es nichts zu übertragen." if neu_hier
                        else "Es gibt keine Änderungen zu übertragen."}
            gw.check_changes(aenderungen, workflows_allowed=darf == "alles")
        except (SandboxUnavailable, FileNotFoundError) as exc:
            return {"error": str(exc)}
        kopf = gw.branch_head(api, repo, branch)
        eltern = str(eintrag.get("sha") or "")
        if neu_hier:
            try:
                eltern = kopf or gw.resolve(api, repo, standard)
            except gw.Missing:
                eltern = ""
            except gw.WriteError as exc:
                if "409" not in str(exc):
                    raise
                eltern = ""
            if not eltern:
                return {"error": f"{repo} ist noch leer. Leg auf GitHub eine erste Datei an "
                                 "(zum Beispiel README) und pushe danach erneut."}
        nein = self._confirm(self._github_frage(repo, branch, nachricht, aenderungen,
                                                kopf == "", neuer_ordner=neu_hier),
                             art="github_push", ziel=repo,
                             sicher=self._github_heikel(aenderungen),
                             en=self._github_frage(repo, branch, nachricht, aenderungen,
                                                   kopf == "", neuer_ordner=neu_hier, en=True))
        if nein:
            return {"error": nein}
        if not gleich_geblieben():
            return {"error": "Die GitHub-Freigabe hat sich geändert."}
        ergebnis = gw.commit(api, repo, branch, nachricht, aenderungen, parent=eltern)
        self._github_checkout_merken(ordner, {**eintrag, "repo": repo, "sha": ergebnis["commit"],
                                              "work_branch": branch})
        import hashlib

        acknowledged = {
            change["path"]: ([hashlib.sha1(
                b"blob %d\0" % len(change["data"]) + change["data"],
                usedforsecurity=False).hexdigest(), change["mode"], len(change["data"])]
                if change["data"] is not None else None)
            for change in aenderungen}
        saved = box.run(shlex.join(["python3", "-c", gw.MANIFEST, ordner,
                                    json.dumps(list(gw.SKIP)), "ack", json.dumps(acknowledged)]),
                        timeout=300)
        ergebnis["note"] = ("Gepusht. Einen Pull Request öffnest du mit github_write "
                            "action=pull_request.")
        if saved.exit_code != 0:
            ergebnis["note"] += (" Die lokale Dateiliste konnte nicht aktualisiert werden. "
                                 "Hole das Repo vor dem nächsten Push neu.")
        return ergebnis

    def _github_commit(self, api: Any, repo: str, standard: str, arguments: dict[str, Any],
                       darf: str, zielbranch: Callable[[str, str], str],
                       gleich_geblieben: Callable[[], bool]) -> dict[str, Any]:
        from aquaticy import github_write as gw

        dateien = arguments.get("files")
        if not isinstance(dateien, list) or not 1 <= len(dateien) <= 20:
            return {"error": "commit braucht files mit 1 bis 20 Einträgen."}
        aenderungen: list[dict[str, Any]] = []
        for datei in dateien:
            if not isinstance(datei, dict):
                return {"error": "Jeder Eintrag in files braucht path und content."}
            pfad = str(datei.get("path") or "").strip()
            if datei.get("delete") is True:
                aenderungen.append({"path": pfad, "data": None, "status": "gelöscht"})
                continue
            inhalt = datei.get("content")
            if not isinstance(inhalt, str):
                return {"error": f"{pfad[:120]}: content fehlt."}
            aenderungen.append({"path": pfad, "data": inhalt.encode("utf-8"),
                                "status": "geändert"})
        gw.check_changes(aenderungen, workflows_allowed=darf == "alles")
        branch = zielbranch(str(arguments.get("branch") or gw.default_branch_name()), standard)
        nachricht = gw.checked_text(arguments.get("message"), "Die Commit-Nachricht", 4000)
        if not nachricht:
            return {"error": "commit braucht eine Commit-Nachricht (message)."}
        kopf = gw.branch_head(api, repo, branch)
        eltern = kopf or gw.resolve(api, repo, str(arguments.get("base") or standard))
        nein = self._confirm(self._github_frage(repo, branch, nachricht, aenderungen,
                                                not kopf),
                             art="github_push", ziel=repo,
                             sicher=self._github_heikel(aenderungen),
                             en=self._github_frage(repo, branch, nachricht, aenderungen,
                                                   not kopf, en=True))
        if nein:
            return {"error": nein}
        if not gleich_geblieben():
            return {"error": "Die GitHub-Freigabe hat sich geändert."}
        return gw.commit(api, repo, branch, nachricht, aenderungen, parent=eltern)

    @staticmethod
    def _github_heikel(aenderungen: list[dict[str, Any]]) -> bool:
        """19.1.3: Fragt immer -- GitHub Actions oder geloeschte Dateien (wie ein Repo leeren)."""
        return any(str(c.get("path") or "").startswith((".github/workflows/", ".github/workflows"))
                   or c.get("data") is None for c in aenderungen)

    @staticmethod
    def _github_frage(repo: str, branch: str, nachricht: str, aenderungen: list[dict[str, Any]],
                      neu: bool, *, neuer_ordner: bool = False, en: bool = False) -> str:
        if en:
            stand = {"neu": "new", "geändert": "changed", "gelöscht": "deleted"}
            lines = [f"{stand.get(str(c.get('status') or 'geändert'), c.get('status'))}: "
                     f"{c['path']}" for c in aenderungen[:15]]
            if len(aenderungen) > 15:
                lines.append(f"… and {len(aenderungen) - 15} more")
            if any(c["path"].startswith(".github/workflows/") for c in aenderungen):
                lines.append("Careful: this changes GitHub Actions (.github/workflows).")
            if neuer_ordner:
                lines.append("This folder isn't from GitHub: its files are added, or replace "
                             "files with the same name on this branch.")
            return (f"Commit and push to the {'new ' if neu else ''}branch {branch} in {repo} "
                    f"({len(aenderungen)} files)?\nMessage: {nachricht}\n" + "\n".join(lines))
        zeilen = [f"{c.get('status') or 'geändert'}: {c['path']}" for c in aenderungen[:15]]
        if len(aenderungen) > 15:
            zeilen.append(f"… und {len(aenderungen) - 15} weitere")
        warnung = ("\nAchtung: ändert GitHub Actions (.github/workflows)."
                   if any(c["path"].startswith(".github/workflows/") for c in aenderungen)
                   else "")
        herkunft = ("\nDer Ordner kommt nicht von GitHub: Seine Dateien kommen neu dazu oder "
                    "ersetzen gleichnamige Dateien auf diesem Branch." if neuer_ordner else "")
        return (f"In {repo} auf {'den neuen ' if neu else ''}Branch {branch} committen und "
                f"pushen ({len(aenderungen)} Dateien)?\nNachricht: {nachricht}\n"
                + "\n".join(zeilen) + warnung + herkunft)

    def lan_scan(self, subnet: str = "", thorough: bool = False) -> dict[str, Any]:
        """Sieht nach, welche Geraete im Heimnetz erreichbar sind."""
        from aquaticy.lan import NotPrivate, scan

        if not self.settings.lan_enabled:
            return {"error": "Der Netzzugriff ist abgeschaltet (AQUATICY_LAN_ENABLED=false)."}
        target = (subnet or self.settings.lan_subnet or "").strip()
        self._emit("lan_scan", subnet=target or "eigenes Netz")
        try:
            devices = scan(target, quick=not thorough)
        except NotPrivate as exc:
            return {"error": str(exc)}
        except ValueError as exc:
            return {
                "error": (
                    f"{exc} Trag dein Netz unter AQUATICY_LAN_SUBNET ein, z.B. 192.168.1.0/24."
                )
            }
        except OSError as exc:
            return {"error": f"Netzdurchlauf fehlgeschlagen: {exc}"}

        from aquaticy.lan import container_hint

        self.stats.lan_scans += 1
        self._emit("lan_done", found=len(devices))
        note = (
            "Nur erreichbare Geraete. Ein fehlendes Geraet kann auch schlafen "
            "oder eine Firewall haben -- das ist kein Beweis fuer 'nicht vorhanden'."
        )
        hint = container_hint(target)
        return {
            "subnet": target or "automatisch erkannt",
            "count": len(devices),
            "devices": [device.as_dict() for device in devices],
            "note": f"{hint} {note}".strip() if hint else note,
        }

    def lan_check(self, host: str) -> dict[str, Any]:
        """Prueft ein einzelnes Geraet im Netz."""
        import socket

        from aquaticy import dns_lookup
        from aquaticy.lan import FULL_PORTS, check_host

        if not self.settings.lan_enabled:
            return {"error": "Der Netzzugriff ist abgeschaltet (AQUATICY_LAN_ENABLED=false)."}
        host = (host or "").strip()
        if not host:
            return {"error": "Keine Adresse angegeben."}
        try:
            # 20.2.5: mit Zeitlimit -- ein stummer DNS-Server hielt sonst minutenlang alles an.
            address = dns_lookup.call(socket.gethostbyname, host)
        except (OSError, UnicodeError, TypeError, ValueError):
            # Nullzeichen, zu lange Namen oder ".." warfen vorher TypeError/UnicodeError (16.4.5).
            return {"host": host[:80], "reachable": False,
                    "error": f"{host[:80]} ist nicht aufloesbar."}

        import ipaddress

        from aquaticy.lan import is_private_net

        try:
            network = ipaddress.ip_network(f"{address}/32")
        except ValueError:
            return {"host": host, "reachable": False, "error": "Keine gueltige IPv4-Adresse."}
        if not is_private_net(network):
            return {
                "host": host,
                "reachable": False,
                "error": f"{address} liegt ausserhalb des privaten Netzes -- Aquaticy AI prueft "
                "nur das eigene Heimnetz.",
            }

        self._emit("lan_check", host=host)
        device = check_host(address, FULL_PORTS)
        self.stats.lan_scans += 1
        if device is None:
            return {
                "host": host,
                "address": address,
                "reachable": False,
                "note": "Kein Port antwortet. Geraet aus, im Ruhezustand oder abgeschottet.",
            }
        return {"host": host, "reachable": True, **device.as_dict()}

    def ha_states(self, search: str = "", domain: str = "") -> dict[str, Any]:
        """Liest Zustaende aus Home Assistant."""
        from aquaticy.homeassistant import MAX_ENTITIES, HomeAssistantError, from_settings

        client = from_settings(self.settings)
        if not client.configured:
            from aquaticy.lan import container_hint

            hint = container_hint()
            return {
                "error": (
                    "Home Assistant ist nicht verbunden. Der Nutzer richtet das mit "
                    "`aquaticy connect-ha` ein -- das dauert eine Minute."
                    + (f" Hinweis: {hint}" if hint else "")
                )
            }
        self._emit("ha_read", search=search or domain or "Übersicht")
        try:
            if not search and not domain:
                counts = client.domains()
                self.stats.ha_reads += 1
                return {
                    "overview": counts,
                    "note": (
                        "Uebersicht der Bereiche. Ruf ha_states erneut mit `domain` oder "
                        "`search` auf, um die einzelnen Geraete zu sehen."
                    ),
                }
            found = client.find(search=search, domain=domain)
        except HomeAssistantError as exc:
            return {"error": str(exc)}

        self.stats.ha_reads += 1
        return {
            "count": len(found),
            "entities": [entity.as_dict() for entity in found],
            "note": (
                f"Hoechstens {MAX_ENTITIES} Eintraege. Bei mehr: genauer suchen."
                if len(found) >= MAX_ENTITIES
                else ""
            ),
        }

    def ha_call(
        self, domain: str, service: str, entity_id: str = "", data: Any = None
    ) -> dict[str, Any]:
        """Schaltet etwas in Home Assistant -- mit mehreren Sicherungen."""
        from aquaticy.homeassistant import (
            ALLOWED_DOMAINS,
            PROTECTED_DOMAINS,
            HomeAssistantError,
            check_call,
            from_settings,
        )

        client = from_settings(self.settings)
        if not client.configured:
            return {"error": "Home Assistant ist nicht verbunden (`aquaticy connect-ha`)."}
        if not self.settings.ha_control:
            return {
                "error": (
                    "Aquaticy AI darf nur nachsehen, nicht schalten. Der Nutzer schaltet das "
                    "in den Einstellungen frei (AQUATICY_HA_CONTROL=true). Sag ihm das, "
                    "statt es zu umgehen."
                )
            }
        domain = (domain or "").strip().lower()
        service = (service or "").strip().lower()
        entity_id = (entity_id or "").strip()
        if not domain or not service:
            return {"error": "Bereich und Dienst muessen angegeben sein."}
        if domain not in ALLOWED_DOMAINS:
            return {
                "error": (
                    f"Aquaticy AI schaltet im Bereich '{domain}' nicht. Erlaubt sind: "
                    f"{', '.join(sorted(ALLOWED_DOMAINS))}."
                )
            }
        try:
            check_call(domain, service, entity_id, data)
        except HomeAssistantError as exc:
            return {"error": str(exc)}

        if domain in PROTECTED_DOMAINS:
            target = entity_id or domain
            if self.ask_handler is None:
                return {
                    "error": (
                        f"'{domain}' ist bestaetigungspflichtig, aber hier kann niemand "
                        "bestaetigen. Bitte den Nutzer, es selbst zu tun."
                    )
                }
            # 20.2.5: auch die Zusatzangaben (Position, Temperatur, Modus) stehen in der Frage.
            mit = f" ({_gekuerzt(data, 300)})" if data else ""
            question = self._frage(f"Soll ich wirklich {service} für {target}{mit} ausführen?",
                                   f"Should I really run {service} for {target}{mit}?")
            # 16.4.7: _untrusted_gate fragt hier nicht noch einmal -- also gehoert seine
            # Warnung in diese Frage (SEC-11 einer externen Pruefung).
            if getattr(self, "untrusted_seen", False):
                question = self._frage(
                    "In diesem Gespräch stehen Inhalte aus dem Web oder aus Mails. ",
                    "This chat contains content from the web or from emails. ") + question
            self._emit("ask", question=question, options=["ja", "nein"])
            answer = (self.ask_handler(question, ["ja", "nein"]) or "").strip().lower()
            self._emit("ask_done", question=question, answer=answer)
            if not ist_ja(answer):
                return {
                    "done": False,
                    "note": f"Vom Nutzer nicht bestaetigt (Antwort: {answer!r}).",
                }

        self._emit("ha_call", domain=domain, service=service, entity_id=entity_id)
        try:
            changed = client.call(domain, service, entity_id, data)
        except HomeAssistantError as exc:
            return {"error": str(exc)}
        self.stats.ha_calls += 1
        return {
            "done": True,
            "service": f"{domain}.{service}",
            "entity_id": entity_id,
            "changed": len(changed),
        }

    def ask_user(self, question: str = "", options: Any = None,
                 questions: Any = None) -> dict[str, Any]:
        """Fragt beim Nutzer nach und wartet auf die Antwort -- auch auf mehrere.

        Bleibt die Antwort aus, ist das kein Fehler: das Modell soll dann eine
        Annahme treffen und weiterarbeiten, statt stehenzubleiben.

        Mehrere Fragen (12.1.1 Luna): ``questions`` ist eine Liste aus ``{question,
        options}``. Sie werden nacheinander gestellt, das Fenster zeigt "1/3". Der
        ganze Aufruf zaehlt einmal gegen :data:`MAX_QUESTIONS`.
        """
        fragen = self._ask_list(question, options, questions)
        if not fragen:
            return {"error": "Leere Rueckfrage."}
        if self.ask_handler is None:
            return {
                "answered": False,
                "note": (
                    "Hier kann gerade niemand antworten. Triff die naheliegende "
                    "Annahme, nenne sie in der Antwort und arbeite weiter."
                ),
            }
        if self.stats.questions >= MAX_QUESTIONS:
            return {
                "answered": False,
                "note": (
                    f"Schon {self.stats.questions} Rueckfragen gestellt -- das reicht. "
                    "Triff jetzt eine begruendete Annahme und arbeite weiter."
                ),
            }

        self.stats.questions += 1
        gesamt = len(fragen)
        antworten: list[dict[str, str]] = []
        for nummer, (frage, choices) in enumerate(fragen, start=1):
            zaehler = {"index": nummer, "total": gesamt} if gesamt > 1 else {}
            self._emit("ask", question=frage, options=choices, **zaehler)
            begonnen = time.monotonic()
            try:
                antwort = (self.ask_handler(frage, choices) or "").strip()
            except Exception as exc:
                if not antworten:
                    return {"answered": False, "note": f"Rueckfrage fehlgeschlagen: {exc}"}
                break
            self._emit("ask_done", question=frage, answer=antwort, **zaehler)
            antworten.append({"question": frage, "answer": antwort})
            if not antwort and time.monotonic() - begonnen >= ASK_GAVE_UP_AFTER:
                break
        gegeben = [a for a in antworten if a["answer"]]
        if not gegeben:
            return {
                "answered": False,
                "note": (
                    "Keine Antwort bekommen. Triff die naheliegende Annahme, nenne sie "
                    "und arbeite weiter."
                ),
            }
        offen = [a["question"] for a in antworten if not a["answer"]]
        offen += [frage for frage, _ in fragen[len(antworten):]]
        if gesamt == 1:
            return {"answered": True, "question": gegeben[0]["question"],
                    "answer": gegeben[0]["answer"]}
        ergebnis: dict[str, Any] = {"answered": True, "answers": gegeben}
        if offen:
            ergebnis["unanswered"] = offen
            ergebnis["note"] = ("Bei den unbeantworteten Fragen triff die naheliegende "
                                "Annahme und nenne sie.")
        return ergebnis

    @staticmethod
    def _ask_list(question: Any, options: Any, questions: Any) -> list[tuple[str, list[str]]]:
        """Aus den Argumenten die Liste der Fragen -- bereinigt, hoechstens MAX_BATCH."""
        def optionen(roh: Any) -> list[str]:
            return [str(o).strip() for o in (roh if isinstance(roh, list) else [])
                    if str(o).strip()][:4]

        liste: list[tuple[str, list[str]]] = []
        text = str(question or "").strip()
        if text:
            liste.append((text, optionen(options)))
        for eintrag in questions if isinstance(questions, list) else []:
            if isinstance(eintrag, dict):
                text, wahl = str(eintrag.get("question") or "").strip(), eintrag.get("options")
            else:
                text, wahl = str(eintrag or "").strip(), None
            if text and text not in [f for f, _ in liste]:
                liste.append((text, optionen(wahl)))
        return liste[:MAX_BATCH]

    def research_subtasks(self, tasks: Any) -> dict[str, Any]:
        """Gibt Teilfragen an parallele Subagenten ab."""
        if self.subagent_runner is None:
            return {"error": "Subagenten sind in dieser Sitzung nicht aktiv."}
        if not isinstance(tasks, list):
            return {"error": "`tasks` muss eine Liste von Teilfragen sein."}
        clean = [str(task).strip() for task in tasks if str(task).strip()]
        if not clean:
            return {"error": "Keine Teilfragen angegeben."}
        results = self.subagent_runner(clean)
        return {"results": results}

    def code_helpers(self, tasks: Any) -> dict[str, Any]:
        """18.0.0: Gibt Teilaufgaben am Code an parallele Helfer ab (nur im Code-Modus)."""
        if self.subagent_runner is None:
            return {"error": "Helfer sind in dieser Sitzung nicht aktiv."}
        if not isinstance(tasks, list):
            return {"error": "`tasks` muss eine Liste von Teilaufgaben sein."}
        from aquaticy.subagents import Task

        clean = [Task(text=str(task).strip()[:MAX_HELPER_TASK_CHARS], art="code")
                 for task in tasks if str(task).strip()]
        if not clean:
            return {"error": "Keine Teilaufgaben angegeben."}
        return {"results": self.subagent_runner(clean)}



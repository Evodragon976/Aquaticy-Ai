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
from aquaticy.search import (
    OPEN_BACKEND_NAMES,
    SearchError,
    search_broadly,
    search_news,
    search_web,
)

_GITHUB_CHECKOUT_LOCK = threading.Lock()

EventHook = Callable[[str, dict[str, Any]], None]

SpecExtractor = Callable[[str, str], dict[str, str]]

AskHandler = Callable[[str, list[str]], str]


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


WORK_TOOLS: dict[str, str] = {
    "secure_advisories": "suche", "secure_read_advisory": "seite",
    "web_search": "suche", "search_news": "suche", "local_places": "suche",
    "find_profiles": "suche", "weather": "suche", "github": "suche",
    "fetch_page": "seite", "read_feeds": "seite",
    "news_tagesschau": "suche", "wikipedia": "suche", "currency": "suche",
    "holidays": "suche",
    "screenshot_page": "seite",
}


UNTRUSTED_SOURCES = frozenset({
    "screenshot_page",
    "web_search", "search_news", "fetch_page", "inspect_public_visual", "find_profiles",
    "local_places", "github", "github_write", "weather", "read_feeds", "mail_search",
    "mail_read",
    "news_tagesschau", "wikipedia", "currency", "holidays",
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
}


GITHUB_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "github",
        "description": (
            "Liest bei GitHub mit dem Konto des Nutzers. "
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
    if "wetter" in aktiv:
        schemas.append(WEATHER_SCHEMA)
    if "feeds" in aktiv and addons.feeds_of(settings):
        schemas.append(FEEDS_SCHEMA)
    for addon_id, schema in (("nachrichten", TAGESSCHAU_SCHEMA), ("wikipedia", WIKIPEDIA_SCHEMA),
                             ("waehrung", CURRENCY_SCHEMA), ("feiertage", HOLIDAYS_SCHEMA)):
        if addon_id in aktiv:
            schemas.append(schema)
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
    calculations: int = 0
    notes_saved: int = 0

    questions: int = 0
    memories: int = 0
    google_reads: int = 0
    google_writes: int = 0
    settings_changed: int = 0

    addon_calls: int = 0
    #: 20.3.0: Dateien dieser Antwort (dateien.ablegen).
    files: list[dict[str, Any]] = field(default_factory=list)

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
            + self.google_reads
            + self.google_writes
            + self.settings_changed
            + self.addon_calls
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
        self.sources.clear()
        self.calculations = 0
        self.notes_saved = 0
        self.questions = 0
        self.memories = 0
        self.google_reads = 0
        self.google_writes = 0
        self.settings_changed = 0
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
    ) -> None:
        self.settings = settings
        self.cache = cache
        self.on_event = on_event
        self.spec_extractor = spec_extractor
        self.rules = load_rules()
        self.stats = ToolStats()

        self.subagent_runner: Callable[[list[Any]], list[dict[str, Any]]] | None = None
        # 18.1.1: Setzt der Agent, wenn der Advisor im Code-Modus an ist.
        self.advisor_runner: Callable[[str], dict[str, Any]] | None = None

        self.ask_handler: AskHandler | None = None
        self.secure_mode = False
        self.secure_online = True
        self._secure_sources: set[str] = set()
        self._secure_dns: set[str] = set()
        self._secure_dns_full = False
        #: Private Quellen, die in diesem Gespraech gelesen wurden: "GitHub", "Drive". Danach
        #: braucht jede oeffentliche Suche ein Ja (``_leak_gate``).
        self.privat_gelesen: set[str] = set()
        # 20.4.0, Aquaticy Drive (drive_chat.py): Bytes der Dateien an dieser Nachricht, gelesene
        # Texte, ob schon nach dem Speichern gefragt wurde. Die beiden Aufrufe setzt der Agent.
        self.angehaengt: dict[str, bytes] = {}
        self.drive_texte: dict[str, str] = {}
        self.drive_gefragt = False
        self.drive_lesen: Callable[[Any, Any, int], str] | None = None
        self.inhalt_pruefen: Callable[[str], str] | None = None

        self.untrusted_seen = False

        self.user_said = ""
        # 19.1.3: Rueckfragen (aquaticy/rueckfrage.py). Der Agent setzt je Turn, was in dieser
        # Nachricht steht und welcher Modus gilt; nur der Browser-Chat des Besitzers erlaubt
        # Auftraege ohne Rueckfrage (auftrag_erlaubt).
        from aquaticy.rueckfrage import STANDARD, Gemerkt

        self.auftrag_text = ""
        self.auftrag_erlaubt = False
        self.rueckfragen = STANDARD
        self.sicher_fragen = False
        self._gemerkt = Gemerkt()
        #: 20.3.0: Dateien, die Aquaticy in diesem Chat erstellt hat: Name -> Kennung.
        self.chat_files: dict[str, str] = {}

        self._memory_store: Any = None
        # 15.3.4: im Code-Modus kein Gedaechtnis (setzt der Agent je Turn).
        self.memory_blocked = False
        self.memory_request: str | None = None
        self.memory_optout = False
        self.cancel_check: Callable[[], bool] | None = None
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

        self.on_settings_changed: Any = None

        self.guard: Guard | None = Guard(
            settings, baseline=not getattr(settings, "legal_guard", True))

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
        """
        s = self.settings
        return bool(getattr(s, "google_direct", False) and getattr(s, "google_write", False)
                    and not getattr(self, "_untrusted_hard", False))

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

        if not art or sicher or getattr(self, "_untrusted_hard", False):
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
        try:
            payload = self._call(name, arguments)
        except Exception as exc:
            payload = {"error": f"{type(exc).__name__}: {exc}"}
        try:
            vorab.settle_work(self._work_cost(name, art, payload))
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

        eigener_kalender = (name == "calendar_events"
                            and getattr(self.settings, "google_direct", False)
                            and getattr(self.settings, "google_write", False))
        if arten or not eigener_kalender:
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
        if getattr(self, "secure_mode", False):
            hart.extend(self._secure_dns)
        return injection.private_terms(texte, hart)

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
        if quellen and (
                name in injection.SEARCHES or name in {"fetch_page", "inspect_public_visual",
                                                     "screenshot_page"}):
            import json

            data = json.dumps(arguments, ensure_ascii=False)
            nach, gelesen, read = PRIVATE_QUELLEN[quellen[0]]
            if len(data) > 2000 or self.ask_handler is None:
                return {"error": f"Nach {nach} braucht öffentliche Recherche eine persönliche "
                                 "Bestätigung.", "skipped_reason": "private_data"}
            refusal = self._confirm(f"{gelesen} wurden gelesen. Diese öffentliche "
                                    f"Anfrage an {name} erlauben? Prüfe, ob sie Code oder private "
                                    f"Angaben enthält:\n{data}",
                                    en=f"{read} read. Allow this public "
                                       f"request to {name}? Check whether it contains code or "
                                       f"private data:\n{data}")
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

    def _untrusted_gate(self, name: str, arguments: dict[str, Any]) -> dict[str, Any] | None:
        """Nach fremdem Text: Wirkung nach aussen nur, wenn der Mensch zustimmt."""
        was = CONFIRM_AFTER_UNTRUSTED.get(name)
        if not was or not getattr(self, "untrusted_seen", False):
            return None
        if name == "create_file":
            from aquaticy import dateien

            # 20.3.0: Eine PDF oder Tabelle tut nichts von selbst. Eine .bat schon.
            if dateien.endung(dateien.name_sauber(
                    arguments.get("filename"))) not in dateien.NUR_MIT_JA:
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

    def _work_cost(self, name: str, art: str, payload: Any) -> int:
        """Berechnet die echten Kosten fuer eine bereits reservierte Arbeit."""
        if not isinstance(payload, dict):
            return metering.work_cost(art)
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

    def _call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Fuehrt den Tool-Call *name* mit *arguments* aus."""
        if name.startswith("secure_"):
            return self.secure_tool(name, arguments)
        if self.guard is not None and name in SENSITIVE_TOOLS:
            verdict = self.guard.check_call(name, arguments)
            if verdict.abuse:
                from aquaticy.aiguard import normalize_category
                from aquaticy.guardrails import STOP_TOOL_ABUSE

                art = normalize_category(verdict.abuse_kind)
                self._emit("abuse", art=art or verdict.abuse_kind or "Missbrauch",
                           schwere=int(verdict.abuse_severity or 0), tool=name)
                if art in STOP_TOOL_ABUSE:
                    self._emit("guard", **event_payload(verdict, "werkzeug", name))
                    return {
                        "error": ("Ai-guard hat das gestoppt: Das sieht nach Schadsoftware "
                                  "oder einem Angriff aus. Das baut und startet Aquaticy "
                                  "nicht — versuche es nicht auf anderem Weg."),
                        "skipped_reason": "aiguard_stop",
                    }
            if not verdict.allowed:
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
        if name in ADDON_TOOLS:
            return self._addon_call(name, arguments)
        if name == "calculate":
            return self.calculate(expression=str(arguments.get("expression", "")))
        if name in ("quantum_circuit", "quantum_atom"):
            return self.quantum(name, arguments)
        if name == "screenshot_page":
            return self.screenshot_page(str(arguments.get("url") or ""),
                                        _schalter(arguments.get("full_page")))
        if name == "create_file":
            return self.create_file(arguments)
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
        if name == "change_setting":
            return self.change_setting(
                setting=str(arguments.get("setting", "")),
                value=str(arguments.get("value", "")),
                reason=str(arguments.get("reason") or "nutzer"),
                why=str(arguments.get("why") or ""),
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
        """Werkzeuge im Secure-Pro-Chat -- seit 16.0.0 (Aquaticy-Test) nur noch Wissen und
        oeffentliche Quellen. Kein Netz, keine Geraeteprufung, keine Abwehr."""
        from aquaticy.secure_chat import public_query

        if not getattr(self, "secure_mode", False):
            return {"error": "Das geht nur im Secure-Pro-Chat."}
        if name == "secure_knowledge":
            from aquaticy import secure_knowledge

            return secure_knowledge.lookup(str(arguments.get("query", "")))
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

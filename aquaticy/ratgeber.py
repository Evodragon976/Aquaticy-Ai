"""Ratgeber ohne Sprachmodell: Tipps, Checklisten, Rezepte, Vokabeln und Plauderei (1.2.0).

Fragen wie "Wie kann ich besser schlafen?", "Mach eine Checkliste fuer meinen Umzug", "Rezept
fuer Pfannkuchen", "Was heisst Danke auf Spanisch?" oder "Kannst du singen?" beantwortet kein
Lexikon. Hier stehen dafuer feste, sorgfaeltig geschriebene Antworten -- deutsch und englisch.
Es ist kein erfundener Text: Aquaticy zeigt, was fest hinterlegt ist, und sagt es auch.

``antwort(frage, kern, englisch)`` gibt den Text zurueck -- oder "" (dann geht Aquaticy weiter).
Gesundheit: allgemeine Hinweise, nie Diagnose oder Behandlung; bei Beschwerden der Hinweis auf
Arzt oder Aerztin.
"""

from __future__ import annotations

import re

_FRAGE = (r"(?:tipps?|ratschlaege?|ratschlag|ideen|hilfe|wie|was\s+(?:tun|hilft|soll|kann|"
          r"muss)|tips?|advice|how|what\s+(?:can|should)|help|ideas?)")
#: Diese Themen brauchen kein Fragewort ("Ich habe Kopfschmerzen").
_OHNE_FRAGE = frozenset({"kopfschmerzen"})

# -- Tipps -------------------------------------------------------------------------------------
# (Schluessel, Muster im gefalteten Text, Titel DE, Titel EN, Punkte DE, Punkte EN, Hinweis)
_HINWEIS_ARZT_DE = "Das ist eine allgemeine Information und ersetzt keinen Rat vom Arzt."
_HINWEIS_ARZT_EN = "This is general information and doesn't replace advice from a doctor."

TIPPS: tuple[tuple[str, str, str, str, tuple[str, ...], tuple[str, ...], str], ...] = (
    ("schlafen", r"\b(?:schlaf\w*|einschlaf\w*|durchschlaf\w*|sleep\w*|insomnia)\b",
     "Besser schlafen", "Sleeping better",
     ("Geh jeden Tag zur gleichen Zeit ins Bett und steh zur gleichen Zeit auf.",
      "Lass eine Stunde vor dem Schlafen Handy und Fernseher aus.",
      "Halte das Zimmer dunkel, ruhig und kühl (etwa 16 bis 18 Grad).",
      "Trink nach dem Mittag keinen Kaffee oder Energy-Drink mehr.",
      "Iss abends leicht und trink spät nur wenig.",
      "Such dir ein kleines Abendritual: lesen, dehnen, leise Musik.",
      "Liegst du länger wach, steh kurz auf, bis du müde wirst – nicht im Bett grübeln."),
     ("Go to bed and get up at the same time every day.",
      "Keep phone and TV off for an hour before bed.",
      "Keep the room dark, quiet and cool (about 16 to 18 °C).",
      "No coffee or energy drinks after lunch.",
      "Eat lightly in the evening and drink little late.",
      "Build a small evening routine: reading, stretching, quiet music.",
      "If you lie awake for long, get up briefly until you feel tired."),
     "Hält Schlafmangel lange an, sprich mit deiner Hausärztin oder deinem Hausarzt. "
     + _HINWEIS_ARZT_DE),
    ("programmieren", r"\b(?:programmier\w*\s+lern\w*|coden\s+lern\w*|"
                      r"lern\w*\s+(?:ich\s+)?(?:zu\s+)?"
                      r"(?:programmier\w*|coden)|learn\s+(?:to\s+)?(?:code|coding|programming)|"
                      r"programmieren\s+anfang\w*)\b",
     "Programmieren lernen", "Learning to code",
     ("Wähle eine Einsteigersprache – Python ist ein guter Anfang.",
      "Übe jeden Tag ein bisschen, auch nur 20 Minuten.",
      "Bau kleine eigene Projekte: ein Rechner, ein Quiz, ein Wetter-Skript.",
      "Lies Fehlermeldungen in Ruhe – sie sagen meist, was fehlt.",
      "Nutze die offizielle Dokumentation und gute Kurse.",
      "Lerne früh, mit Git deine Arbeit zu sichern.",
      "Frag in Foren und Gemeinschaften nach, wenn du feststeckst."),
     ("Pick a beginner language – Python is a good start.",
      "Practise a little every day, even just 20 minutes.",
      "Build small projects of your own: a calculator, a quiz, a weather script.",
      "Read error messages calmly – they usually say what's missing.",
      "Use the official documentation and good courses.",
      "Learn Git early to back up your work.",
      "Ask in forums and communities when you're stuck."),
     ""),
    ("lernen", r"\b(?:lern\w*|studier\w*|pruefung\w*|klausur\w*|vokabel\w*|study\w*|exam\w*)\b",
     "Besser lernen", "Studying better",
     ("Lerne in Blöcken von 25 Minuten und mach dann 5 Minuten Pause.",
      "Frag dich selbst ab, statt nur zu lesen – das merkt sich das Gehirn besser.",
      "Verteile den Stoff auf mehrere Tage statt alles am Vorabend.",
      "Setz dir pro Block ein kleines Ziel („Kapitel 3 verstehen“).",
      "Leg das Handy außer Sichtweite.",
      "Erklär den Stoff laut einer anderen Person – oder dir selbst.",
      "Schlaf genug: In der Nacht festigt sich, was du gelernt hast."),
     ("Study in 25-minute blocks, then take a 5-minute break.",
      "Quiz yourself instead of just re-reading – it sticks better.",
      "Spread the material over several days instead of the night before.",
      "Give each block a small goal (“understand chapter 3”).",
      "Keep your phone out of sight.",
      "Explain the material out loud to someone – or to yourself.",
      "Sleep enough: that's when what you learned settles."),
     ""),
    ("strom", r"\b(?:strom\s*spar\w*|energie\s*spar\w*|stromkosten|heizkosten|heizung\s+spar\w*|"
              r"save\s+(?:energy|electricity)|energy\s+saving|electricity\s+bill)\b|"
              r"\bspar\w*\s+(?:ich\s+)?(?:strom|energie|heizkosten)\b",
     "Strom und Energie sparen", "Saving energy",
     ("Tausche alte Lampen gegen LED.",
      "Schalte Geräte ganz aus statt auf Standby – eine schaltbare Steckdose hilft.",
      "Wasche mit voller Trommel und, wenn es reicht, bei 30 bis 40 Grad.",
      "Stelle den Kühlschrank auf etwa 7 Grad und taue ihn bei Eisbildung ab.",
      "Dreh die Heizung um 1 Grad runter: Das spart rund 6 Prozent Heizenergie.",
      "Lüfte kurz und kräftig (stoßlüften) statt das Fenster zu kippen.",
      "Koch mit Deckel auf dem Topf und nutze den Wasserkocher fürs Wasser."),
     ("Swap old bulbs for LEDs.",
      "Switch devices fully off instead of standby – a switchable power strip helps.",
      "Run full loads and, if it's enough, wash at 30 to 40 °C.",
      "Set the fridge to about 7 °C and defrost it if ice builds up.",
      "Turn the heating down by 1 degree: that saves about 6% of heating energy.",
      "Air out briefly and fully instead of leaving the window tilted.",
      "Cook with a lid on and boil water in a kettle."),
     ""),
    ("gespraech", r"\b(?:vorstellungsgespraech\w*|bewerbungsgespraech\w*|job\s+interview|"
                  r"interview\s+tips?)\b",
     "Gut durchs Vorstellungsgespräch", "Doing well in a job interview",
     ("Lies vorher, was die Firma macht, und merk dir zwei, drei Punkte.",
      "Überlege Antworten auf die Klassiker: „Erzählen Sie von sich“, Stärken, Schwächen, "
      "„Warum wir?“.",
      "Erzähl Beispiele aus deinem Alltag: Situation, Aufgabe, was du getan hast, Ergebnis.",
      "Bereite zwei, drei eigene Fragen vor (Team, Aufgaben, Einarbeitung).",
      "Sei pünktlich, am besten zehn Minuten früher.",
      "Zieh etwas an, in dem du dich wohlfühlst und das zur Firma passt.",
      "Schick am Tag danach eine kurze Dankes-Mail."),
     ("Read up on what the company does and remember two or three points.",
      "Prepare answers to the classics: “tell me about yourself”, strengths, weaknesses, "
      "“why us?”.",
      "Tell examples from real life: situation, task, what you did, result.",
      "Prepare two or three questions of your own (team, tasks, onboarding).",
      "Be on time, ideally ten minutes early.",
      "Wear something you feel good in that fits the company.",
      "Send a short thank-you e-mail the next day."),
     ""),
    ("stress", r"\b(?:stress\w*|entspann\w*|beruhig\w*|anspannung|nervos\w*|relax\w*|calm\s+down|"
               r"overwhelm\w*)\b",
     "Stress abbauen", "Reducing stress",
     ("Atme ruhig: 4 Sekunden ein, 6 Sekunden aus – ein paar Minuten lang.",
      "Geh raus und beweg dich, schon 10 Minuten Spaziergang helfen.",
      "Schreib auf, was dich beschäftigt, und such dir die nächste kleine Aufgabe aus.",
      "Mach feste Pausen und sag öfter Nein.",
      "Schlaf genug und iss regelmäßig.",
      "Sprich mit jemandem, dem du vertraust."),
     ("Breathe slowly: 4 seconds in, 6 seconds out – for a few minutes.",
      "Get outside and move; even a 10-minute walk helps.",
      "Write down what's on your mind and pick the next small task.",
      "Take regular breaks and say no more often.",
      "Sleep enough and eat regularly.",
      "Talk to someone you trust."),
     "Fühlst du dich dauerhaft überfordert, such dir Hilfe – bei der Hausärztin, dem Hausarzt "
     "oder der Telefonseelsorge (116 123, kostenlos)."),
    ("essen", r"\b(?:gesund\w*\s+(?:ess\w*|ernaehr\w*|leben)|ernaehrung\w*|healthy\s+(?:eating|"
              r"diet|food))\b",
     "Gesund essen", "Eating healthily",
     ("Iss täglich Gemüse und Obst – drei Portionen Gemüse, zwei Obst sind ein guter Start.",
      "Nimm öfter Vollkorn statt Weißmehl.",
      "Trink vor allem Wasser oder ungesüßten Tee.",
      "Spar bei Zucker, Salz und stark verarbeiteten Lebensmitteln.",
      "Koch öfter selbst – dann weißt du, was drin ist.",
      "Iss langsam und hör auf, wenn du satt bist."),
     ("Eat vegetables and fruit daily – three portions of veg and two of fruit are a good "
      "start.",
      "Choose whole grain more often than white flour.",
      "Drink mostly water or unsweetened tea.",
      "Go easy on sugar, salt and heavily processed food.",
      "Cook more often yourself – then you know what's in it.",
      "Eat slowly and stop when you're full."),
     _HINWEIS_ARZT_DE),
    ("sport", r"\b(?:fit\s+werd\w*|sport\s+anfang\w*|bewegung\w*|workout\w*|trainier\w*|"
              r"get\s+fit|start\s+exercis\w*|exercise|work\s+out)\b",
     "Fit werden", "Getting fit",
     ("Fang klein an: dreimal pro Woche 20 bis 30 Minuten.",
      "Wähle etwas, das dir Spaß macht – Gehen, Radfahren, Schwimmen, Tanzen.",
      "Ziel für Erwachsene: rund 150 Minuten mäßige Bewegung pro Woche.",
      "Mach zweimal pro Woche Kräftigung (Kniebeugen, Liegestütze, Planke).",
      "Wärm dich auf und steigere langsam.",
      "Such dir eine Verabredung, das hält dich dabei."),
     ("Start small: three times a week, 20 to 30 minutes.",
      "Choose something you enjoy – walking, cycling, swimming, dancing.",
      "Goal for adults: about 150 minutes of moderate activity per week.",
      "Add strength work twice a week (squats, push-ups, plank).",
      "Warm up and build up slowly.",
      "Make a date with someone – it keeps you going."),
     _HINWEIS_ARZT_DE),
    ("geld", r"\b(?:geld\s+spar\w*|sparen|budget\w*|haushaltsbuch|save\s+money|saving\s+money)\b",
     "Geld sparen", "Saving money",
     ("Schreib einen Monat lang auf, wofür du Geld ausgibst.",
      "Faustregel: 50 Prozent Fixkosten, 30 Prozent Wünsche, 20 Prozent sparen.",
      "Richte am Zahltag einen Dauerauftrag auf ein Sparkonto ein.",
      "Prüfe Abos und Verträge und kündige, was du nicht nutzt.",
      "Ein Notgroschen von drei Monatsausgaben gibt Sicherheit.",
      "Vergleiche Preise, bevor du Größeres kaufst, und schlaf eine Nacht drüber."),
     ("Write down what you spend for one month.",
      "Rule of thumb: 50% needs, 30% wants, 20% savings.",
      "Set up a standing order to a savings account on payday.",
      "Check subscriptions and contracts and cancel what you don't use.",
      "An emergency fund of three months' expenses gives security.",
      "Compare prices before big purchases and sleep on it."),
     ""),
    ("fokus", r"\b(?:konzentr\w*|produktiv\w*|prokrastin\w*|aufschieb\w*|fokus\w*|motivier\w*|"
              r"procrastinat\w*|focus\w*|motivat\w*)\b",
     "Konzentriert und produktiv bleiben", "Staying focused and productive",
     ("Schreib dir die drei wichtigsten Aufgaben des Tages auf.",
      "Fang mit der unangenehmsten Aufgabe an oder mit einem Fünf-Minuten-Start.",
      "Arbeite in Blöcken von 25 bis 50 Minuten mit kurzen Pausen.",
      "Schalte Benachrichtigungen aus und leg das Handy weg.",
      "Mach eine Sache nach der anderen, nicht alles gleichzeitig.",
      "Belohn dich nach geschafften Aufgaben."),
     ("Write down the three most important tasks of the day.",
      "Start with the least pleasant task, or with a five-minute start.",
      "Work in blocks of 25 to 50 minutes with short breaks.",
      "Turn off notifications and put your phone away.",
      "Do one thing at a time, not everything at once.",
      "Reward yourself after finishing tasks."),
     ""),
    ("kopfschmerzen", r"\b(?:kopfschmerz\w*|kopfweh|migraene|headache\w*|migraine)\b",
     "Bei Kopfschmerzen", "For a headache",
     ("Trink ein großes Glas Wasser – oft fehlt Flüssigkeit.",
      "Mach eine Pause von Bildschirm und Licht und sorg für frische Luft.",
      "Lockere Nacken und Schultern, zum Beispiel mit sanften Kreisbewegungen.",
      "Iss regelmäßig und schlaf genug; Hunger und Schlafmangel lösen oft Kopfschmerzen aus.",
      "Ein kühles Tuch auf Stirn oder Nacken kann helfen."),
     ("Drink a large glass of water – dehydration is a common cause.",
      "Take a break from screens and bright light and get some fresh air.",
      "Loosen your neck and shoulders with gentle circles.",
      "Eat regularly and sleep enough; hunger and lack of sleep often trigger headaches.",
      "A cool cloth on your forehead or neck can help."),
     "Ruf sofort den Notruf 112, wenn die Kopfschmerzen plötzlich und so heftig wie nie "
     "kommen, oder mit Fieber und steifem Nacken, Sehstörungen, Lähmungen, Verwirrung oder "
     "nach einem Sturz. Kommen sie oft, sprich mit deiner Ärztin oder deinem Arzt. "
     + _HINWEIS_ARZT_DE),
    ("bewerbung", r"\b(?:bewerbung\w*\s+schreib\w*|schreib\w*\s+(?:ich\s+)?(?:eine?\s+)?"
                  r"(?:bewerbung|lebenslauf)|bewerben|lebenslauf\w*|anschreiben|cover\s+letter|"
                  r"write\s+(?:a\s+)?(?:cv|resume)|job\s+application)\b",
     "Eine Bewerbung schreiben", "Writing a job application",
     ("Lies die Anzeige genau und notiere, was gefragt ist.",
      "Anschreiben: eine Seite – Warum diese Stelle? Warum du? Was bringst du mit?",
      "Lebenslauf: übersichtlich, die neueste Station zuerst, höchstens zwei Seiten.",
      "Nimm die Wörter aus der Anzeige auf, wo sie wirklich zu dir passen.",
      "Lass den Text von jemandem gegenlesen und prüf Namen und Ansprechperson.",
      "Hänge Zeugnisse und Nachweise als eine gut benannte PDF an."),
     ("Read the posting closely and note what's asked for.",
      "Cover letter: one page – why this job? why you? what do you bring?",
      "CV: clear, most recent entry first, at most two pages.",
      "Use words from the posting where they truly fit you.",
      "Have someone proofread it and check names and contact person.",
      "Attach certificates and proofs as one well-named PDF."),
     "Mit „Schreib eine Bewerbung als …“ fülle ich dir eine Vorlage aus (Aquaticy Max)."),
)

# -- Checklisten -------------------------------------------------------------------------------
CHECKLISTEN: tuple[tuple[str, str, str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("umzug", r"\b(?:umzug|umziehen|move\s+house|moving\s+(?:house|checklist))\b",
     "Checkliste für deinen Umzug", "Checklist for your move",
     ("Vier bis acht Wochen vorher: Mietvertrag kündigen, Umzugstermin und Helfer festlegen.",
      "Umzugswagen oder Firma buchen, Halteverbot beantragen.",
      "Kartons und Packmaterial besorgen, Raum für Raum packen.",
      "Strom, Gas, Internet und Versicherungen ummelden oder kündigen.",
      "Nachsendeauftrag bei der Post einrichten.",
      "Adresse bei Arbeit, Bank, Schule, Ärzten und Abos ändern.",
      "Neue Wohnung anmelden (Einwohnermeldeamt, meist innerhalb von 14 Tagen).",
      "Zählerstände in alter und neuer Wohnung fotografieren.",
      "Wichtiges (Papiere, Schlüssel, Ladegeräte) selbst mitnehmen.",
      "Alte Wohnung besenrein übergeben und Übergabeprotokoll unterschreiben."),
     ("Four to eight weeks ahead: give notice on your lease, set the date and helpers.",
      "Book the van or a moving company, request a parking permit.",
      "Get boxes and packing material, pack room by room.",
      "Transfer or cancel electricity, gas, internet and insurance.",
      "Set up mail forwarding with the post office.",
      "Change your address at work, bank, school, doctors and subscriptions.",
      "Register your new address with the local authority.",
      "Photograph the meter readings in the old and new home.",
      "Carry important things (papers, keys, chargers) yourself.",
      "Hand over the old place clean and sign the handover record.")),
    ("koffer", r"\b(?:koffer\w*|packliste|urlaub\s+pack\w*|reise\s*(?:checkliste|packen)|"
               r"packing\s+list|pack\w*\s+for\s+(?:a\s+)?(?:trip|vacation|holiday))\b",
     "Packliste für die Reise", "Packing list for your trip",
     ("Ausweis oder Reisepass, Tickets, Buchungen (digital und ausgedruckt).",
      "Geld, Karten, Krankenversicherungskarte.",
      "Handy, Ladegerät, Adapter, Powerbank, Kopfhörer.",
      "Kleidung für jeden Tag plus eine Reserve, Schlafsachen, Unterwäsche.",
      "Schuhe: bequeme, dazu was fürs Wetter.",
      "Kulturbeutel, Sonnencreme, Medikamente.",
      "Regenjacke oder Schirm, Sonnenbrille.",
      "Kleine Reiseapotheke (Pflaster, Schmerzmittel, Mittel gegen Durchfall).",
      "Vor dem Gehen: Fenster zu, Herd und Geräte aus, Post regeln."),
     ("ID or passport, tickets, bookings (digital and printed).",
      "Money, cards, health insurance card.",
      "Phone, charger, adapter, power bank, headphones.",
      "Clothes for every day plus a spare, sleepwear, underwear.",
      "Shoes: comfortable ones, plus something for the weather.",
      "Toiletries, sunscreen, medication.",
      "Rain jacket or umbrella, sunglasses.",
      "A small first-aid kit (plasters, painkillers, anti-diarrhoea tablets).",
      "Before leaving: windows closed, stove and devices off, sort out the mail.")),
    ("party", r"\b(?:party|feier\w*|geburtstag\w*\s+(?:plan\w*|feier\w*)|fest\s+plan\w*|"
              r"plan\s+(?:a\s+)?party|birthday\s+party)\b",
     "Checkliste für die Feier", "Checklist for the party",
     ("Termin, Ort und Zahl der Gäste festlegen.",
      "Einladungen früh verschicken und um Antwort bitten.",
      "Essen und Getränke planen – auch für Gäste mit Allergien oder ohne Alkohol.",
      "Einkaufsliste schreiben, Haltbares früher kaufen.",
      "Musik, Spiele und Sitzplätze vorbereiten.",
      "Deko und Geschirr bereitstellen, Müllbeutel nicht vergessen.",
      "Nachbarn vorwarnen, wenn es laut wird.",
      "Am Tag: Kühles früh kühlen, genug Eis, Platz für Jacken."),
     ("Fix date, place and number of guests.",
      "Send invitations early and ask for replies.",
      "Plan food and drinks – also for guests with allergies or without alcohol.",
      "Write a shopping list, buy non-perishables early.",
      "Prepare music, games and seating.",
      "Set out decorations and dishes, don't forget bin bags.",
      "Warn the neighbours if it'll get loud.",
      "On the day: chill drinks early, enough ice, space for coats.")),
    ("pruefung", r"\b(?:pruefungs?\s*(?:checkliste|vorbereitung)|vor\s+der\s+pruefung|"
                 r"exam\s+checklist|before\s+the\s+exam)\b",
     "Checkliste vor der Prüfung", "Checklist before the exam",
     ("Termin, Raum und Dauer prüfen; Anfahrt planen.",
      "Erlaubte Hilfsmittel und Ausweis bereitlegen.",
      "Stoff in Themen aufteilen und einen Plan auf Tage verteilen.",
      "Alte Aufgaben unter Zeitdruck üben.",
      "Am Vortag nur wiederholen, nicht Neues anfangen, und früh schlafen.",
      "Am Tag: frühstücken, Wasser mitnehmen, rechtzeitig da sein.",
      "In der Prüfung: erst alle Aufgaben lesen, dann mit den leichten beginnen."),
     ("Check date, room and length; plan the way there.",
      "Have allowed aids and ID ready.",
      "Split the material into topics and spread a plan over the days.",
      "Practise old exams under time pressure.",
      "The day before only review, don't start new things, and sleep early.",
      "On the day: have breakfast, bring water, arrive on time.",
      "In the exam: read all tasks first, then start with the easy ones.")),
)

# -- Rezepte -----------------------------------------------------------------------------------
REZEPTE: tuple[tuple[str, str, str, str, tuple[str, ...], tuple[str, ...], tuple[str, ...],
                     tuple[str, ...]], ...] = (
    ("bolognese", r"\b(?:bolognese|spaghetti\s+bolognese|hackfleischsauce)\b",
     "Spaghetti Bolognese", "Spaghetti Bolognese",
     ("400 g Spaghetti", "400 g Hackfleisch", "1 Zwiebel", "2 Knoblauchzehen",
      "1 Möhre", "1 Dose gehackte Tomaten (400 g)", "2 EL Tomatenmark",
      "Olivenöl, Salz, Pfeffer, Oregano"),
     ("400 g spaghetti", "400 g minced meat", "1 onion", "2 garlic cloves", "1 carrot",
      "1 can chopped tomatoes (400 g)", "2 tbsp tomato paste", "olive oil, salt, pepper, oregano"),
     ("Zwiebel, Knoblauch und Möhre klein schneiden und in Öl anbraten.",
      "Hackfleisch dazugeben und krümelig braun braten.",
      "Tomatenmark kurz mitrösten, dann die Tomaten zugeben.",
      "Mit Salz, Pfeffer und Oregano würzen und 20 bis 30 Minuten leise köcheln lassen.",
      "Spaghetti in Salzwasser nach Packungsangabe kochen, abgießen und mit der Sauce servieren."),
     ("Chop onion, garlic and carrot and fry them in oil.",
      "Add the mince and brown it until crumbly.",
      "Fry the tomato paste briefly, then add the tomatoes.",
      "Season with salt, pepper and oregano and simmer gently for 20 to 30 minutes.",
      "Cook the spaghetti in salted water as directed, drain and serve with the sauce.")),
    ("pfannkuchen", r"\b(?:pfannkuchen|eierkuchen|crepes?|pancakes?)\b",
     "Pfannkuchen", "Pancakes",
     ("250 g Mehl", "500 ml Milch", "3 Eier", "1 Prise Salz", "1 EL Zucker (nach Geschmack)",
      "Butter oder Öl zum Braten"),
     ("250 g flour", "500 ml milk", "3 eggs", "1 pinch of salt", "1 tbsp sugar (to taste)",
      "butter or oil for frying"),
     ("Mehl, Milch, Eier, Salz und Zucker zu einem glatten, flüssigen Teig verrühren.",
      "Den Teig 15 Minuten ruhen lassen.",
      "Etwas Butter in einer Pfanne erhitzen und eine kleine Kelle Teig dünn verteilen.",
      "Von beiden Seiten goldgelb backen, nach Wunsch mit Apfelmus, Zucker oder Marmelade "
      "servieren."),
     ("Whisk flour, milk, eggs, salt and sugar into a smooth, runny batter.",
      "Let the batter rest for 15 minutes.",
      "Heat some butter in a pan and spread a small ladle of batter thinly.",
      "Fry until golden on both sides and serve with apple sauce, sugar or jam.")),
    ("ruehrei", r"\b(?:ruehrei\w*|scrambled\s+eggs?)\b",
     "Rührei", "Scrambled eggs",
     ("3 Eier", "2 EL Milch", "Salz und Pfeffer", "1 TL Butter", "nach Wunsch: Schnittlauch"),
     ("3 eggs", "2 tbsp milk", "salt and pepper", "1 tsp butter", "optional: chives"),
     ("Eier mit Milch, Salz und Pfeffer verquirlen.",
      "Butter bei mittlerer Hitze in der Pfanne schmelzen.",
      "Die Eiermasse zugeben und langsam rühren, bis sie gerade fest, aber noch cremig ist.",
      "Sofort servieren, mit Schnittlauch bestreuen."),
     ("Whisk the eggs with milk, salt and pepper.",
      "Melt the butter over medium heat.",
      "Add the eggs and stir slowly until just set but still creamy.",
      "Serve immediately, sprinkled with chives.")),
    ("kartoffelsuppe", r"\b(?:kartoffelsuppe\w*|potato\s+soup)\b",
     "Kartoffelsuppe", "Potato soup",
     ("800 g Kartoffeln", "1 Zwiebel", "1 Möhre", "1 Liter Gemüsebrühe", "2 EL Öl", "Salz, "
      "Pfeffer, Majoran", "nach Wunsch: Würstchen"),
     ("800 g potatoes", "1 onion", "1 carrot", "1 litre vegetable stock", "2 tbsp oil",
      "salt, pepper, marjoram", "optional: sausages"),
     ("Kartoffeln, Zwiebel und Möhre schälen und würfeln.",
      "Zwiebel in Öl glasig dünsten, Kartoffeln und Möhre kurz mitbraten.",
      "Mit der Brühe aufgießen und 20 Minuten weich kochen.",
      "Einen Teil der Suppe grob zerstampfen, damit sie sämig wird, und würzen.",
      "Nach Wunsch mit Würstchenscheiben servieren."),
     ("Peel and dice potatoes, onion and carrot.",
      "Sweat the onion in oil, briefly fry the potatoes and carrot.",
      "Add the stock and cook for 20 minutes until soft.",
      "Mash part of the soup roughly to thicken it, and season.",
      "Serve with sliced sausages if you like.")),
    ("pizza", r"\b(?:pizza|pizzateig)\b",
     "Pizza (Teig und Belag)", "Pizza (dough and toppings)",
     ("Teig: 500 g Mehl", "Teig: 1 Päckchen Trockenhefe", "Teig: 300 ml lauwarmes Wasser",
      "Teig: 2 EL Olivenöl, 1 TL Salz", "Belag: 1 Dose passierte Tomaten", "Belag: 250 g "
      "Mozzarella", "Belag nach Wunsch: Salami, Pilze, Paprika, Oregano"),
     ("Dough: 500 g flour", "Dough: 1 sachet dry yeast", "Dough: 300 ml lukewarm water",
      "Dough: 2 tbsp olive oil, 1 tsp salt", "Topping: 1 can passata", "Topping: 250 g mozzarella",
      "Topping to taste: salami, mushrooms, peppers, oregano"),
     ("Mehl, Hefe, Wasser, Öl und Salz zu einem glatten Teig kneten.",
      "Abgedeckt 45 bis 60 Minuten an einem warmen Ort gehen lassen.",
      "Den Ofen auf 220 bis 250 Grad vorheizen.",
      "Den Teig dünn ausrollen, mit Tomaten bestreichen und belegen, zuletzt den Käse darüber.",
      "10 bis 15 Minuten backen, bis der Rand goldbraun ist."),
     ("Knead flour, yeast, water, oil and salt into a smooth dough.",
      "Let it rise covered in a warm place for 45 to 60 minutes.",
      "Preheat the oven to 220 to 250 °C.",
      "Roll the dough thin, spread with tomatoes, add toppings, cheese last.",
      "Bake for 10 to 15 minutes until the edge is golden.")),
    ("pomodoro", r"\b(?:tomatensauce\w*|spaghetti|nudeln|pasta|spaghetti\s+(?:al\s+)?pomodoro|"
                 r"nudeln\s+mit\s+tomaten\w*|tomato\s+sauce)\b",
     "Spaghetti mit Tomatensauce", "Spaghetti with tomato sauce",
     ("400 g Spaghetti", "1 Dose gehackte Tomaten (400 g)", "2 Knoblauchzehen", "2 EL Olivenöl",
      "Salz, Pfeffer, Basilikum oder Oregano", "nach Wunsch: Parmesan"),
     ("400 g spaghetti", "1 can chopped tomatoes (400 g)", "2 garlic cloves", "2 tbsp olive oil",
      "salt, pepper, basil or oregano", "optional: parmesan"),
     ("Knoblauch klein schneiden und im Öl kurz anbraten, ohne dass er dunkel wird.",
      "Tomaten zugeben, würzen und 15 Minuten köcheln lassen.",
      "Spaghetti in Salzwasser kochen und abgießen.",
      "Mit der Sauce mischen, Basilikum und Parmesan darüber."),
     ("Chop the garlic and fry briefly in the oil without browning it.",
      "Add the tomatoes, season and simmer for 15 minutes.",
      "Cook the spaghetti in salted water and drain.",
      "Mix with the sauce, add basil and parmesan.")),
)

# -- Namen -------------------------------------------------------------------------------------
_HUNDENAMEN = ("Bruno", "Luna", "Paul", "Emma", "Balu", "Mila", "Charly", "Nala", "Rocky", "Lotte",
               "Max", "Bella", "Finn", "Maja", "Toby", "Ella", "Oskar", "Frieda", "Ben", "Lilly")
_KATZENNAMEN = ("Minka", "Felix", "Luna", "Leo", "Mimi", "Kater Karlo", "Pünktchen", "Nala",
                "Simba", "Cleo", "Findus", "Lilli", "Tigger", "Smokey", "Mauzi", "Socke", "Emmi",
                "Moritz", "Fritzi", "Pepper")

# -- Vokabeln ----------------------------------------------------------------------------------
SPRACHEN = {"englisch": "en", "english": "en", "spanisch": "es", "spanish": "es",
            "franzoesisch": "fr", "french": "fr", "italienisch": "it", "italian": "it",
            "niederlaendisch": "nl", "dutch": "nl", "holländisch": "nl", "hollaendisch": "nl",
            "portugiesisch": "pt", "portuguese": "pt"}
NAME_DE = {"en": "Englisch", "es": "Spanisch", "fr": "Französisch", "it": "Italienisch",
           "nl": "Niederländisch", "pt": "Portugiesisch"}
NAME_EN = {"en": "English", "es": "Spanish", "fr": "French", "it": "Italian", "nl": "Dutch",
           "pt": "Portuguese"}
#: deutsch -> (en, es, fr, it, nl, pt)
VOKABELN: dict[str, tuple[str, str, str, str, str, str]] = {
    "hallo": ("Hello", "Hola", "Bonjour", "Ciao", "Hallo", "Olá"),
    "guten morgen": ("Good morning", "Buenos días", "Bonjour", "Buongiorno", "Goedemorgen",
                     "Bom dia"),
    "guten tag": ("Good afternoon", "Buenas tardes", "Bonjour", "Buon pomeriggio", "Goedendag",
                  "Boa tarde"),
    "guten abend": ("Good evening", "Buenas noches", "Bonsoir", "Buonasera", "Goedenavond",
                    "Boa noite"),
    "gute nacht": ("Good night", "Buenas noches", "Bonne nuit", "Buonanotte", "Welterusten",
                   "Boa noite"),
    "tschuess": ("Bye", "Adiós", "Au revoir", "Ciao", "Doei", "Tchau"),
    "auf wiedersehen": ("Goodbye", "Hasta luego", "Au revoir", "Arrivederci", "Tot ziens",
                        "Até logo"),
    "danke": ("Thank you", "Gracias", "Merci", "Grazie", "Dank je", "Obrigado"),
    "vielen dank": ("Thank you very much", "Muchas gracias", "Merci beaucoup", "Grazie mille",
                    "Hartelijk dank", "Muito obrigado"),
    "bitte": ("Please", "Por favor", "S'il vous plaît", "Per favore", "Alstublieft",
              "Por favor"),
    "entschuldigung": ("Excuse me", "Perdón", "Excusez-moi", "Scusi", "Pardon", "Desculpe"),
    "ja": ("Yes", "Sí", "Oui", "Sì", "Ja", "Sim"),
    "nein": ("No", "No", "Non", "No", "Nee", "Não"),
    "ich liebe dich": ("I love you", "Te quiero", "Je t'aime", "Ti amo", "Ik hou van je",
                       "Eu te amo"),
    "wie geht es dir": ("How are you?", "¿Cómo estás?", "Comment ça va ?", "Come stai?",
                        "Hoe gaat het?", "Como vai você?"),
    "ich verstehe nicht": ("I don't understand", "No entiendo", "Je ne comprends pas",
                           "Non capisco", "Ik begrijp het niet", "Não entendo"),
    "wo ist die toilette": ("Where is the toilet?", "¿Dónde está el baño?",
                            "Où sont les toilettes ?", "Dov'è il bagno?",
                            "Waar is het toilet?", "Onde fica o banheiro?"),
    "wie viel kostet das": ("How much is this?", "¿Cuánto cuesta?", "Combien ça coûte ?",
                            "Quanto costa?", "Hoeveel kost dit?", "Quanto custa?"),
    "prost": ("Cheers", "Salud", "Santé", "Salute", "Proost", "Saúde"),
    "guten appetit": ("Enjoy your meal", "Buen provecho", "Bon appétit", "Buon appetito",
                      "Smakelijk eten", "Bom apetite"),
    "herzlichen glueckwunsch": ("Congratulations", "Felicidades", "Félicitations",
                                "Congratulazioni", "Gefeliciteerd", "Parabéns"),
    "willkommen": ("Welcome", "Bienvenido", "Bienvenue", "Benvenuto", "Welkom", "Bem-vindo"),
    "hilfe": ("Help", "Ayuda", "Au secours", "Aiuto", "Help", "Ajuda"),
    "wasser": ("Water", "Agua", "Eau", "Acqua", "Water", "Água"),
    "freund": ("Friend", "Amigo", "Ami", "Amico", "Vriend", "Amigo"),
    "liebe": ("Love", "Amor", "Amour", "Amore", "Liefde", "Amor"),
    "haus": ("House", "Casa", "Maison", "Casa", "Huis", "Casa"),
    "katze": ("Cat", "Gato", "Chat", "Gatto", "Kat", "Gato"),
    "hund": ("Dog", "Perro", "Chien", "Cane", "Hond", "Cachorro"),
    "brot": ("Bread", "Pan", "Pain", "Pane", "Brood", "Pão"),
    "buch": ("Book", "Libro", "Livre", "Libro", "Boek", "Livro"),
}
_EN_ZU_DE = {en.lower(): de for de, (en, *_rest) in VOKABELN.items()}
_ALIAS_DE = {"tschüss": "tschuess", "tschuss": "tschuess", "danke schoen": "vielen dank",
             "danke sehr": "vielen dank", "wie geht's": "wie geht es dir",
             "wie gehts": "wie geht es dir", "gluckwunsch": "herzlichen glueckwunsch",
             "glueckwunsch": "herzlichen glueckwunsch", "ich liebe dich": "ich liebe dich",
             "wo ist das bad": "wo ist die toilette", "was kostet das": "wie viel kostet das",
             "hello": "hallo", "thanks": "danke", "thank you": "danke",
             "goodbye": "auf wiedersehen",
             "good morning": "guten morgen", "good night": "gute nacht", "please": "bitte",
             "yes": "ja", "no": "nein", "cheers": "prost", "welcome": "willkommen",
             "help": "hilfe", "water": "wasser", "friend": "freund", "love": "liebe",
             "house": "haus", "cat": "katze", "dog": "hund", "bread": "brot", "book": "buch",
             "i love you": "ich liebe dich", "sorry": "entschuldigung",
             "excuse me": "entschuldigung"}
_RE_UEBERSETZ = (
    re.compile(r"^(?:was\s+(?:heisst|heißt|bedeutet)|wie\s+(?:sagt|heisst|heißt)\s+man)\s+"
               r"[\"„“']?(.+?)[\"“”']?\s+(?:auf|in|im)\s+(\w+)$"),
    re.compile(r"^(?:uebersetze|übersetze|uebersetz|übersetz)\s+[\"„“']?(.+?)[\"“”']?\s+"
               r"(?:ins|in\s+das|in|auf|nach)\s+(\w+)$"),
    re.compile(r"^[\"„“']?(.+?)[\"“”']?\s+(?:auf|in)\s+(englisch|spanisch|franzoesisch|"
               r"italienisch|niederlaendisch|portugiesisch)$"),
    re.compile(r"^(?:how\s+(?:do\s+you|to)\s+say|what\s+is|translate)\s+[\"“']?(.+?)[\"”']?\s+"
               r"(?:in|into|to)\s+(\w+)$", re.IGNORECASE),
)
_ZIEL_NORM = {"ins englische": "englisch", "englische": "englisch", "spanische": "spanisch",
              "franzoesische": "franzoesisch", "italienische": "italienisch",
              "englischen": "englisch", "spanischen": "spanisch", "franzoesischen": "franzoesisch",
              "italienischen": "italienisch", "niederlaendische": "niederlaendisch",
              "portugiesische": "portugiesisch", "niederlaendischen": "niederlaendisch",
              "portugiesischen": "portugiesisch"}


def _falten(text: str) -> str:
    from aquaticy import standard

    return standard.falten(text)


def uebersetzen(kern: str, englisch: bool, frage: str = "") -> str:
    """Eine feste Vokabel in eine andere Sprache -- sonst "".

    *frage*: das Original. Die Antwort nennt das Wort so, wie es dort steht: "Hund", nicht
    "hund", und "thank you" statt "danke" (20.2.4).
    """
    from aquaticy import standard

    for muster in _RE_UEBERSETZ:
        treffer = muster.match(kern)
        if not treffer:
            continue
        wort = treffer.group(1).strip(" ?!.\"'„“”")
        ziel = _ZIEL_NORM.get(treffer.group(2).lower(), treffer.group(2).lower())
        code = SPRACHEN.get(ziel)
        if not code:
            continue
        gefragt = standard.original(re.sub(r"[\"„“”‚‘']", " ", frage), wort) if frage else wort
        wort = _ALIAS_DE.get(wort, wort)
        if wort not in VOKABELN:
            return (f"I only know a fixed set of common words and phrases, not “{gefragt}”. "
                     "For example: hello, good morning, thank you, goodbye. For free translation "
                     "you need "
                     "a language model." if englisch else
                     f"Ich kenne nur eine feste Auswahl gängiger Wörter und Sätze, „{gefragt}“ "
                     "gehört nicht dazu. Zum Beispiel: „Hallo“, „Guten Morgen“, „Danke“, "
                     "„Tschüss“, „Wo ist die Toilette?“. Frei übersetzen kann ich "
                     "nicht – dafür brauchst du ein Sprachmodell.")
        index = ("en", "es", "fr", "it", "nl", "pt").index(code)
        uebersetzt = VOKABELN[wort][index]
        sprache = NAME_EN[code] if englisch else NAME_DE[code]
        return ((f"“{gefragt}” in {sprache}: **{uebersetzt}**" if englisch
                 else f"„{gefragt}“ heißt auf {sprache}: **{uebersetzt}**")
                + ("\n\n*From a fixed list of common phrases – I can't translate freely.*"
                   if englisch else "\n\n*Aus einer festen Liste gängiger Wörter – frei "
                   "übersetzen kann ich nicht.*"))
    return ""


# -- Plauderei ---------------------------------------------------------------------------------
_PLAUDERN: tuple[tuple[str, str, str], ...] = (
    (r"^(?:kannst|kannste)\s+du\s+(?:\w+\s+)?(?:singen|tanzen|malen|zeichnen|kochen|fahren|"
     r"fliegen|laufen|schwimmen|musizieren|gitarre|klavier)",
     "Singen, Tanzen oder Kochen kann ich nicht – ich bin ein Programm ohne Körper und ohne "
     "Stimme. Ich kann dir aber ein Rezept zeigen, eine Checkliste geben oder dir Texte "
     "kürzen und ordnen.",
     "I can't sing, dance or cook – I'm a program without a body or voice. But I can show you a "
     "recipe, or shorten and organise texts for you."),
    (r"^(?:was\s+ist\s+dein|hast\s+du\s+ein|welches\s+ist\s+dein|what'?s\s+your)\s+(?:lieblings|"
     r"favorite|favourite)\w*",
     "Ein Lieblings-Irgendwas habe ich nicht – ich esse, höre und sehe ja nichts. Frag mich "
     "gern, was andere Leute gern mögen, oder erzähl mir, was dir gefällt.",
     "I don't have favourites – I don't eat, listen or see anything. Ask me what other people "
     "like, or tell me what you like."),
    (r"\b(?:du\s+bist|bist\s+du\s+so)\s+(?:\w+\s+)?(?:dumm|bloed|doof|schlecht|nutzlos|"
     r"unnuetz|haesslich)|\b(?:you\s+are|you're)\s+(?:so\s+)?(?:stupid|dumb|useless|bad)\b",
     "Das tut mir leid. Ich kann nicht alles – ich bin kein Sprachmodell und wähle nur "
     "Sätze aus. Sag mir, was nicht gepasst hat, dann versuche ich es anders.",
     "I'm sorry. I can't do everything – I'm not a language model and only pick sentences. "
     "Tell me what didn't work and I'll try another way."),
    (r"^(?:bist\s+du\s+(?:\w+\s+)?(?:schlau|klug|intelligent|gescheit)|are\s+you\s+(?:smart|"
     r"intelligent|clever))",
     "Schlau im Sinne von „nachdenken“ bin ich nicht. Ich arbeite mit festen Regeln, suche in "
     "Wikipedia (und Max auch im Netz) und wähle Sätze aus. Dabei bin ich schnell und "
     "verlässlich – aber ich erfinde nichts.",
     "Smart in the sense of “thinking”? No. I work with fixed rules, search Wikipedia (and Max "
     "the web too) and pick sentences. I'm fast and reliable – but I don't make things up."),
    (r"^(?:hast\s+du\s+(?:\w+\s+)?(?:freunde|freund|familie|geschwister|kinder|hobbys?)|"
     r"do\s+you\s+have\s+(?:any\s+)?(?:friends|family|hobbies|kids))",
     "Freunde oder Familie habe ich nicht. Aber ich freue mich, wenn du mit mir redest. "
     "Womit kann ich dir helfen?",
     "I don't have friends or family. But I'm happy when you talk to me. What can I help "
     "with?"),
    (r"^(?:was\s+machst\s+du\s+(?:gerade|so|heute)|what\s+are\s+you\s+doing)",
     "Ich warte auf deine nächste Frage. Wobei kann ich dir helfen?",
     "I'm waiting for your next question. What can I help you with?"),
    (r"^(?:erzaehl|erzähl|erzaehle|erzähle|sag)\s+(?:mir\s+)?(?:etwas|was|mal\s+was)\s+"
     r"(?:ueber|über)\s+dich$|^(?:tell\s+me\s+about\s+yourself)$",
     "Ich bin Aquaticy – ein Assistent, der ohne Sprachmodell arbeitet. Ich verstehe deine Frage "
     "mit festen Regeln, suche in Wikipedia und den Nachrichten, rechne, nenne Wetter und Datum "
     "und gebe Tipps. Frei erfinden oder schreiben kann ich nicht – dafür bräuchtest du ein "
     "Sprachmodell. „Was kannst du?“ zeigt dir alles.",
     "I'm Aquaticy – an assistant that works without a language model. I understand your "
     "question with fixed rules, search Wikipedia and the news, calculate, tell weather and "
     "date, and give tips. I can't write or invent freely – for that you'd need a language "
     "model. “What can you do?” shows everything."),
    (r"^(?:haha+|hehe+|lol|lustig|witzig|krass|ach\s+so|aha|interessant|wirklich|echt\??)$",
     "Freut mich! Soll ich noch etwas für dich nachsehen?",
     "Glad you liked it! Shall I look anything else up for you?"),
    (r"^(?:weisst\s+du\s+alles|kannst\s+du\s+alles|bist\s+du\s+allwissend|do\s+you\s+know\s+"
     r"everything|can\s+you\s+do\s+everything)",
     "Nein, bei Weitem nicht. Ich weiß, was in Wikipedia und in meinen festen Quellen steht, und "
     "ich kenne einige Rechen- und Textregeln. Fragen, die darüber hinausgehen, kann ich nicht "
     "frei beantworten.",
     "No, far from it. I know what's in Wikipedia and my fixed sources, and I know some "
     "calculation and text rules. Beyond that I can't answer freely."),
    (r"^(?:kannst\s+du\s+mir\s+(?:bitte\s+)?helfen|ich\s+brauche\s+(?:deine\s+)?hilfe|hilf\s+mir|"
     r"can\s+you\s+help\s+me|i\s+need\s+help|help\s+me)\W*$",
     "Gern! Sag mir einfach, worum es geht. Ich kann zum Beispiel rechnen, Wetter und Nachrichten "
     "zeigen, Wikipedia durchsuchen, Tipps und Checklisten geben oder (mit Max) Texte kürzen "
     "und Briefe vorbereiten.",
     "Happy to! Just tell me what it's about. I can calculate, show weather and news, search "
     "Wikipedia, give tips and checklists or (with Max) shorten texts and prepare letters."),
)


def plaudern(kern: str, englisch: bool) -> str:
    for muster, de, en in _PLAUDERN:
        if re.search(muster, kern):
            return en if englisch else de
    return ""


# -- Einstieg ----------------------------------------------------------------------------------

def _liste(punkte: tuple[str, ...], nummeriert: bool = False) -> str:
    if nummeriert:
        return "\n".join(f"{i}. {p}" for i, p in enumerate(punkte, 1))
    return "\n".join(f"- {p}" for p in punkte)


#: 20.2.4: Fragen nach dem Warum und Woher gehoeren ins Lexikon -- "Wie entstehen
#: Kopfschmerzen?" bekam vorher die Tipps dagegen.
_RE_WISSEN = re.compile(
    r"^(?:was\s+(?:ist|sind|bedeutet|verursacht)|wie\s+(?:entsteh\w*|viele?\s|lange\s)|warum|wieso|"
    r"weshalb|woher|wer|wann|seit\s+wann|wo\s|what\s+(?:is|are|causes)|why|who|when|where|"
    r"how\s+(?:many|much|long|does|do\s+(?!i\b)))(?!.*\b(?:tipps?|tips?|ideen|ratschl\w*)\b)")


#: 20.2.5: Die Tipps gelten dem, der fragt. "Wie schlafen Delfine?", "Wie beruhige ich ein Baby?"
#: und "Wie ist die Konzentration von Salz im Meer?" bekamen vorher Tipps fuer den Alltag.
_NICHT_FUER_MICH = re.compile(
    r"^wie\s+(?:heiss\w*|hiess\w*|nenn\w*|ist|sind|war|waren|laeuft|laufen|funktionier\w*|"
    r"\w*ig\s+ist|\w+t\s+sind)\b|"
    r"^wie\s+(?:schlafen|lernen|lernt|schlaeft|entspannen|trainieren)\s+"
    r"(?!ich\b|wir\b|man\b|sie\s+sich)|"
    r"\b(?:baby\w*|babies|saeugling\w*|kind|kindern?|kids?|child\w*|toddler\w*|hund\w*|welpe\w*|"
    r"katze\w*|kater|pferd\w*|tiere?n?|fische?n?|delfin\w*|voegel\w*|vogel|dogs?|cats?|puppy|"
    r"horses?|fish|dolphins?|pets?|mitarbeiter\w*|angestellte\w*|employees?|ki|roboter\w*|robots?|"
    r"computer\w*|"
    r"maschinen?|salz\w*|meer|weltall|kamera|camera|movie|film\w*|latein|lied|song|chemie|physik|"
    r"abroad|schwimmen|swim|tanzen|dance|reiten|autofahren|fahrradfahren|skifahren|segeln)\b")


def _tipp(kern: str, englisch: bool) -> str:
    if _RE_WISSEN.search(kern) or _NICHT_FUER_MICH.search(kern):
        return ""
    fragend = bool(re.search(rf"\b{_FRAGE}\b", kern)
                   or re.search(r"\b(?:besser|bessere[rn]?|better)\b", kern))
    for schluessel, muster, titel_de, titel_en, de, en, hinweis in TIPPS:
        if (fragend or schluessel in _OHNE_FRAGE) and re.search(muster, kern):
            titel = titel_en if englisch else titel_de
            kopf = (f"**{titel}** – here are the tips I have:" if englisch
                    else f"**{titel}** – das sind meine Tipps:")
            text = f"{kopf}\n\n{_liste(en if englisch else de)}"
            if hinweis and not englisch:
                text += f"\n\n{hinweis}"
            elif englisch and hinweis.endswith(_HINWEIS_ARZT_DE):
                text += ("\n\nCall emergency services (112) at once if the pain comes suddenly "
                         "and worse than ever, or with fever and a stiff neck, vision problems, "
                         "paralysis, confusion or after a fall. If it happens often, talk to a "
                         f"doctor. {_HINWEIS_ARZT_EN}" if schluessel == "kopfschmerzen"
                         else f"\n\n{_HINWEIS_ARZT_EN}")
            fuss = ("\n\n*Fixed tips, written in advance – not generated by a language model.*"
                    if englisch else "\n\n*Feste Tipps, vorher geschrieben – nicht von einem "
                    "Sprachmodell erzeugt.*")
            return text + fuss
    return ""


def _checkliste(kern: str, englisch: bool) -> str:
    if not re.search(r"\b(?:checkliste|liste|packliste|checklist|list|was\s+muss|"
                     r"was\s+(?:brauche|soll)|vorbereit\w*|plan\w*|tipps?|tips?|an\s+was)\b", kern):
        return ""
    for _, muster, titel_de, titel_en, de, en in CHECKLISTEN:
        if re.search(muster, kern):
            kopf = f"**{titel_en if englisch else titel_de}**"
            fuss = ("\n\n*A fixed checklist – add what's special in your case.*" if englisch
                    else "\n\n*Eine feste Checkliste – ergänze, was bei dir besonders ist.*")
            return f"{kopf}\n\n{_liste(en if englisch else de, True)}{fuss}"
    return ""


#: 20.2.5: "Pizza ohne Hefe" bekam das Rezept mit Hefe, "vegane Pfannkuchen" das mit Eiern.
_ANDERES_REZEPT = re.compile(
    r"\b(?:ohne|statt|vegan\w*|glutenfrei\w*|laktosefrei\w*|zuckerfrei\w*|low[\s-]*carb|without|"
    r"gluten[\s-]*free|dairy[\s-]*free|sugar[\s-]*free|eggless)\b")
_NUDEL_WORTE_TEXT = (
    "rezept rezepte rezeptidee fuer ein eine einen einem das die der den mit und in von wie koche "
    "kocht mache macht ich man mir bitte einfach einfache einfaches schnell schnelle schnelles "
    "lecker leckere leckeres klassisch klassische zubereitung zubereiten zutaten einkaufsliste "
    "einkaufszettel personen person kinder heute abend mittag zeig gib spaghetti nudeln pasta "
    "tomatensauce tomatensosse tomaten tomate sauce sosse pomodoro al recipe for how do i to cook "
    "make a an the with tomato tomatoes simple easy quick please shopping list ingredients")
_NUDEL_WORTE = frozenset(_NUDEL_WORTE_TEXT.split())


def _rezept(kern: str, englisch: bool) -> str:
    einkauf = bool(re.search(r"\b(?:einkaufsliste|einkaufszettel|shopping\s+list|zutaten)\b", kern))
    wunsch = einkauf or bool(re.search(
        r"\b(?:rezept\w*|zubereit\w*|wie\s+(?:koche|mache|backe)\s+ich|wie\s+kocht\s+man|"
        r"recipe|how\s+(?:do\s+i|to)\s+(?:cook|make|bake))\b", kern))
    # 20.2.4: "Wie mache ich Pizza warm?" fragt nicht nach dem Rezept.
    if not wunsch or re.search(r"\b(?:warm|aufwaerm\w*|haltbar|aufbewahr\w*|einfrier\w*|auftau\w*|"
                               r"lager\w*|reheat|store|freeze|defrost)\b", kern):
        return ""
    if _ANDERES_REZEPT.search(kern):
        return ""
    for name, muster, titel_de, titel_en, zut_de, zut_en, sch_de, sch_en in REZEPTE:
        if re.search(muster, kern):
            if name == "pomodoro" and set(re.findall(r"[a-z]+", kern)) - _NUDEL_WORTE:
                return ""  # 20.2.5: "Rezept für Spaghetti Carbonara" bekam Tomatensauce
            titel = titel_en if englisch else titel_de
            if einkauf:
                kopf = (f"**Shopping list: {titel}**" if englisch
                        else f"**Einkaufsliste: {titel}**")
                return f"{kopf}\n\n{_liste(zut_en if englisch else zut_de)}"
            kopf = f"**{titel}** (2 to 4 servings)" if englisch else f"**{titel}** (für 2 bis 4)"
            zut = "**Ingredients**" if englisch else "**Zutaten**"
            zub = "**Preparation**" if englisch else "**Zubereitung**"
            fuss = ("\n\n*A fixed recipe – amounts are a guide.*" if englisch
                    else "\n\n*Ein festes Rezept – die Mengen sind Richtwerte.*")
            return (f"{kopf}\n\n{zut}\n{_liste(zut_en if englisch else zut_de)}\n\n{zub}\n"
                    f"{_liste(sch_en if englisch else sch_de, True)}{fuss}")
    return ""


def _namen(kern: str, englisch: bool) -> str:
    # 20.2.4: nur, wer einen Namen sucht -- "Wie ist der Name vom Hund von Obelix?" ist Wissen.
    if not re.search(r"\bname\w*\s+(?:\w+\s+)?(?:fuer|for)\b|\bnamen\w*(?:idee|vorschl)\w*|"
                     r"\b(?:hunde|katzen|kater|welpen)namen\b|\bname\s+ideas?\b|"
                     r"\b(?:dog|cat|puppy|kitten)\s+names?\b|\b(?:wie\s+soll|nenne|nennen)\b.*"
                     r"\bname\w*", kern):
        return ""
    if re.search(r"\b(?:hund|hunde\w*|welpe\w*|dog|puppy)\b", kern):
        liste, art = _HUNDENAMEN, ("dog" if englisch else "Hund")
    elif re.search(r"\b(?:katze\w*|kater|kitten|cat)\b", kern):
        liste, art = _KATZENNAMEN, ("cat" if englisch else "Katze")
    else:
        return ""
    kopf = (f"**Name ideas for a {art}:**" if englisch else f"**Namensideen für einen {art}:**"
            if art == "Hund" else f"**Namensideen für eine {art}:**")
    return f"{kopf}\n\n" + ", ".join(liste) + (
        "\n\n*A fixed list of popular names.*" if englisch
        else "\n\n*Eine feste Liste beliebter Namen.*")


_KREATIV = re.compile(
    r"^(?:schreib\w*|verfass\w*|dicht\w*|erfind\w*|erzaehl\w*|denk\w*\s+dir|write|compose|"
    r"invent|tell\s+me)\s+"
    r"(?!(?:mir\s+)?(?:die\s+geschichte|the\s+story)\s+(?:von|vom|der|des|of)\b)"
    r"(?:mir\s+)?(?:ein|eine|einen|me\s+)?(?:\w+\s+)?"
    r"(?:gedicht|lied|song|geschichte|maerchen|aufsatz|essay|referat|rede|code|programm|skript|"
    r"script|story|poem|rap|limerick|haiku|roman|drehbuch|slogan|werbetext)\b|"
    # 20.2.5: nur der Auftrag -- "Programmiersprachen im Vergleich" und "Verbesserungen im neuen
    # iPhone" bekamen vorher die Absage fuer freie Schreibaufgaben.
    r"^(?:korrigier(?:e|en|st)?|verbesser(?:e|n|st)?|ueberarbeite\w*|lektorier(?:e|en)?|"
    r"paraphrasier(?:e|en)?|umformulier(?:e|en)|proofread|rewrite|paraphrase|correct)\b|"
    r"^(?:programmier(?:e|en|st)?|code\s+schreib\w*|debugg?(?:e|en)?)\b|"
    r"^(?:uebersetze|translate)\s+(?:diesen|den|das|this|the)\s+(?:text|satz|absatz|sentence|"
    r"paragraph)\b")


def kreativ_absage(kern: str, englisch: bool) -> str:
    """Freie Schreibaufgaben (Gedicht, Geschichte, Code, Korrektur): ehrliche Absage mit Weg."""
    if not _KREATIV.search(kern):
        return ""
    if englisch:
        return ("That's a free writing task – poems, stories, code, rewriting, proofreading. I "
                "can't do that: I don't write new text, I only pick and arrange sentences that "
                "already exist. What I *can* do: summarise or shorten a text you paste, make "
                "bullet points, count, sort, fill letter templates, answer questions from "
                "Wikipedia and the web, and give tips, checklists and recipes. For free writing "
                "you need a real language model.")
    return ("Das ist eine freie Schreibaufgabe – Gedicht, Geschichte, Code, Umformulieren oder "
            "Korrigieren. Das kann ich nicht: Ich schreibe keinen neuen Text, ich wähle und "
            "ordne nur Sätze, die es schon gibt. Was ich kann: einen eingefügten Text "
            "zusammenfassen oder kürzen, Stichpunkte machen, zählen, sortieren, Briefvorlagen "
            "füllen, Fragen aus Wikipedia und dem Netz beantworten und Tipps, Checklisten und "
            "Rezepte geben. Für freies Schreiben brauchst du ein richtiges Sprachmodell.")


def antwort(frage: str, kern: str, englisch: bool) -> str:
    """Der Ratgeber: Plauderei, Vokabeln, Rezepte, Checklisten, Namen, Tipps -- sonst ""."""
    if len(kern) > 200:
        return ""
    text = plaudern(kern, englisch) or uebersetzen(kern, englisch, frage)
    if text:
        return text
    for funktion in (_rezept, _checkliste, _namen, _tipp, kreativ_absage):
        text = funktion(kern, englisch)
        if text:
            return text
    return ""

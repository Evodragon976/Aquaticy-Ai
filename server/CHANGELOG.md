# Änderungen

Was sich in den einzelnen Fassungen von Aquaticy geändert hat, die neueste zuerst.
Zurück zur [README](README.md).

**Neu in 20.4.1 Server:** Rund 80 Fehler behoben, die meisten bei Dateien, in Tabellen, in deinem Drive und
in der Anzeige des Chats.

*Sicherheit*

- **CSV-Dateien:** Stand in einer Zeile irgendwo ein Anführungszeichen, konnte Text aus einer
  fremden Datei in Excel als Befehl laufen. Der Schutz davor prüft jetzt jede Zelle einzeln.
- **Tempo:** Eine Webseite oder Datei aus lauter „A. A. A.“ (40 KB) hielt Aquaticy Standard und Max
  30 Sekunden an. Jetzt dauert das keine Zehntelsekunde.
- **Drive:** „Translate the lease from my Drive“ galt nicht als Drive und ging ins Internet.

*Anzeige im Chat*

- **Falsche Tage in Listen:** Aus „3. Oktober, 31. Oktober, 1. November“ wurden im Chat der 3.,
  4. und 5. „Platz 3, 2, 1“ stand als 3, 4, 5 da. Jede Zahl steht jetzt so da wie in der Antwort.
- Unterpunkte sind eingerückt. Zitate über mehrere Zeilen sind ein Kasten. Durchgestrichenes,
  Aufgabenlisten, kleine Überschriften und Links wie `[Einleitung](#einleitung)` stehen nicht mehr
  roh im Text.

*Wenn etwas schiefgeht*

- **Nach einem kurzen Fehler des Servers bleibt alles stehen.** Vorher war die Chatliste leer, und die
  nächste Nachricht konnte in einem anderen Chat landen. Oder es hieß „Der Speicher ist aus“, obwohl er
  an war.
- **Ein gelöschter Chat bleibt weg.** Hattest du seine letzte Antwort noch nicht gesehen, war die Seite
  bei jedem Laden leer, bis zu eine Woche lang.
- Wird die erste Frage in einem Chat unterbrochen, sagt Aquaticy das. Vorher blieb die Seite leer.
- Eine fertige Antwort bleibt stehen. Vorher sprang die Seite nach dem Neuladen manchmal in einen
  anderen Chat.

*Dateien im Chat*

- **Eine Absage wird nie zur Datei.** Vorher kam „Der Wetterdienst antwortet nicht“ als PDF.
- „Mach daraus eine Word-Datei“ nimmt die letzte echte Antwort oder Datei, nicht „Fertig, liegt im
  Chat“. Zwei Formate auf einmal gehen auch.
- „Kann ich das als PDF haben?“, „per PDF“, „mit dem Namen Einkauf“ und „notizen.txt mit dem Text
  Hallo“ versteht Aquaticy jetzt. Wer nur über eine PDF spricht, bekommt keine.
- Umwandeln in JSON ergibt echtes JSON. Was nicht geht, sagt Aquaticy, statt nur die Endung zu ändern.
- **Excel und CSV:** Kommazahlen („0.125“, „$1,234“) wurden falsch gelesen, ohne Kopfzeile fehlte die
  erste Zahl in der Summe, und Formeln veränderten Text. Alles behoben.
- **PDF und Word** heißen im Fenster wie die Datei, und „1. 1. 1.“ zählt weiter. Kann die PDF eine
  Schrift nicht zeigen, etwa Chinesisch, sagt Aquaticy das, auch beim Knopf „Als Datei“.

*Aquaticy Drive im Chat*

- Neu verstanden: Ordner zeigen, Größe und Datum einer Datei, „die letzten drei“, „diese Woche“, „die
  größte Datei“, „Ist mein Zeugnis in Drive?“, mehrere Dateien auf einmal und Fragen auf Englisch.
- „… und speichere das in Drive“ fiel manchmal still weg. „als Word in Drive“ nach einer PDF galt als
  schon gespeichert.
- Verschieben, teilen und ändern geht nur in Drive selbst. Das sagt Aquaticy jetzt.

*Fragen an eine Datei (Standard und Max)*

- Es kommt die beste Stelle, nicht die erste: der Betrag bei „Wie hoch ist die Rechnung?“, das Datum bei
  „Bis wann muss ich zahlen?“, die 74 m² bei „Wie groß ist die Wohnung?“.
- Gleiches mit anderen Wörtern passt zusammen: „zahlen“ und „überweisen“, „Mehrwertsteuer“ und „MwSt.“,
  „zurückgeben“ und „Geben Sie … zurück“. „Darf ich rauchen?“ findet nicht mehr „brauchen“.
- **Tabellen:** höchster und niedrigster Wert, Summe, Durchschnitt, sortieren und zählen. Steht etwas
  nicht drin, sagt Aquaticy das.
- „Was muss ich kaufen?“ zu einem angehängten Einkaufszettel sucht nicht mehr im Netz.
- Ein Bild ohne passendes Modell zeigte eine technische Fehlermeldung. Jetzt steht da ein klarer Satz.

*Rechnen mit Geld (Standard und Max)*

- „3 mal 2,50 Euro“, „84,50 € durch 3 Personen“ und „200 Euro ohne 19 % Mehrwertsteuer“ gehen jetzt.
- „59,90 € minus 20 %“ verlor das €-Zeichen und die Null.

**Neu in 20.4.0 Server:** Aquaticy greift direkt auf dein Aquaticy Drive zu: finden, lesen, holen
und speichern, mit jedem Modell.

*Aquaticy Drive*

- **Verbinden:** In Drive „App verbinden“ anklicken, den Schlüssel kopieren und unter Einstellungen →
  Aquaticy Drive einfügen. Drive muss dafür im Internet laufen, zum Beispiel auf Vercel.
- **Finden und lesen:** „Was liegt in meinem Drive?“, „Fasse den Mietvertrag aus meinem Drive
  zusammen“, „Wie hoch ist die Kaution?“. Das geht mit jedem Modell, auch mit Standard und Max.
  Passen mehrere Dateien, fragt Aquaticy nach.
- **Holen:** „Hol mir rechnung.pdf aus Drive“. Rät Drive bei einer Datei zur Vorsicht, etwa bei
  einem Programm, entscheidest du.
- **Speichern:** „Speichere das in meinem Drive“ oder „Schreib eine Kündigung als PDF und speichere
  sie in meinem Drive“. Nur nach deinem Ja. Löschen, ändern und teilen kann Aquaticy dort nichts.

*Sicherheit*

- **Der Schlüssel** liegt verschlüsselt in deinem Konto und geht nur an dein Drive. Umleitungen
  folgt Aquaticy nie. Jedes Konto verbindet sein eigenes Drive.
- **Schlüssel im Chat:** Schreibst du ihn aus Versehen in den Chat, entfernt Aquaticy ihn sofort.
  Kein Modell sieht ihn, und er steht auch nicht im Verlauf.
- **Nach Dateien aus Drive** fragt Aquaticy, bevor es im Netz sucht. Das gilt auch, wenn du
  den Chat später wieder öffnest.
- **Nach privaten GitHub-Inhalten** galt diese Rückfrage bisher nicht mehr, sobald du den Chat
  geschlossen und wieder geöffnet hattest. Jetzt schon.
- **Rückfragen** zeigen Befehle und Code jetzt Zeile für Zeile. Vorher lief alles zu einem Absatz
  zusammen.

*Behoben*

- „Mach aus preise.csv eine Tabelle“ hielt den Punkt im Dateinamen für das Satzende.
- „Mach daraus eine PDF“ nannte die Datei manchmal „Beginn Dateianhang …“.
- Sprachmodelle hielten einen Vermerk von Aquaticy für einen Angriff und warnten davor.

**Neu in 20.3.0 Server:** Aquaticy legt Dateien direkt in den Chat: PDF, Word, Excel, Python und
jede andere Textdatei. Und es schließt eine Lücke beim Datenschutz: Angehängte Dateien bleiben
bei Aquaticy Standard und Max jetzt wirklich privat.

*Sicherheit*

- **Angehängte Dateien:** Hing bei Aquaticy Standard oder Max eine Datei an der Nachricht,
  gingen Wörter aus der Datei an Wikipedia und an Suchmaschinen. Jetzt geht nur noch deine
  eigene Frage hinaus. Das gilt auch für Dateien aus früheren Nachrichten.
- **Ai-guard** prüft Programme, bevor sie in den Chat kommen, und am Ende auch den Inhalt der
  Dateien. Zieht er eine Antwort zurück, verschwinden ihre Dateien mit.
- **Tabellen:** Zellen, die Excel als Befehl verstehen würde, bleiben Text.

*Dateien im Chat*

- **Erstellen:** „Schreib eine Kündigung als PDF“ oder „Schreib mir einen Taschenrechner als
  Python-Datei“. Unter der Antwort liegt eine Karte zum Herunterladen und Ansehen. Das geht mit
  jedem Modell, auch mit Aquaticy Standard und Max und mit Modellen ohne Werkzeuge.
- **Umwandeln:** Datei anhängen und „Mach daraus eine PDF“ schreiben. Das geht sofort und ohne
  Modell. Hängt nichts an, wird die letzte Antwort zur Datei.
- **„Als Datei“** unter jeder Antwort kann jetzt PDF, Word, Excel und Text, nicht nur Markdown.
- **Excel** bekommt echte Zahlen, Euro-Beträge und Formeln mit fertigem Ergebnis. **PDFs** haben
  Überschriften, Tabellen, Code und anklickbare Links.
- **Im Terminal** landen die Dateien im Ordner `exports`.
- **Aufbewahrt** werden sie verschlüsselt bei deinem Chat und mit ihm gelöscht. Grenzen: 5 MB je
  Datei, zehn je Antwort, 300 je Konto.

*Dateien anhängen*

- **Mehr Formate:** Word, Excel, PowerPoint, OpenOffice, E-Books, RTF und E-Mails.
- **Handy:** Im Auswahlfenster waren viele Dateien grau, zum Beispiel Python und Word. Jetzt
  kannst du jede wählen.
- **Standard und Max** antworten jetzt aus der Datei: „Fasse sie zusammen“, „Wie hoch ist die
  Miete?“, „Wo wohnt Ada?“. Vorher sagten sie „Dazu finde ich nichts“.
- **„Kannst du Dateien erstellen?“** beantwortet Aquaticy sofort und richtig, mit jedem Modell.
- Sätze wie „Die Wohnung liegt im 2. Stock“ werden nicht mehr in der Mitte getrennt.

**Neu in 20.2.5 Server:** Aquaticy, Aquaticy-Server, Aquaticy News und Aquaticy Drive wurden noch
einmal auf Fehler und Sicherheitslücken durchsucht: zusammen 400 Funde, 288 davon steckten auch
hier. Jeder Fund hat einen Test, der mit dem alten Code fehlschlägt. Eine Ursache zählt einmal, auch
wenn sie an vielen Stellen steckte.

*Sicherheit*

- **Auftrag trotz „nicht“:** „Don’t reschedule my appointment“, „Finde eine Zeit, ohne den Termin zu
  verschieben“ und „Verschiebe ihn erst, wenn ich ok sage“ galten als Auftrag. Aquaticy änderte den
  Kalender dann ohne Rückfrage. Jetzt fragt es nach.
- **Rückfragen:** Beim Ändern eines Termins stand nicht da, welcher gemeint ist. Dein „Ja“ galt
  danach auch für einen anderen Termin. Bei Notizen fehlte ab dem 60. Zeichen der Rest, ohne
  Hinweis. Eine späte oder doppelte Antwort beantwortete die nächste Frage.
- **Private Angaben:** Eine Telefonnummer vom Merkzettel, deine Adresse als Base64 in einem Link und
  alles ab der 51. Notiz konnten ohne Rückfrage nach außen gehen. In Pro suchten die Prüfer mit Text
  aus privaten GitHub-Repos im Netz.
- **Schutzfilter:** Bei sehr langen Nachrichten sahen die Prüfer nur einen Teil. Ein verbotener
  Auftrag in der Mitte fiel nicht auf. Weitere unsichtbare Zeichen und die Feldnamen fremder
  Antworten werden jetzt auch geprüft.
- **Gedächtnis:** „Merk dir das bitte nicht“ und „Don't save my name“ wurden trotzdem gemerkt. Sätze
  über Krankheiten, Glauben oder Vorstrafen konnten ohne deine Bitte im Gedächtnis landen.
- **Export:** HTML und Links mit Skript aus fremdem Text blieben in der Markdown-Datei auf drei
  Wegen aktiv.
- **Stillstand:** Eine fremde `robots.txt` mit dem Zeichensatz `punycode` hielt Aquaticy bis zu 20
  Minuten an, eine kleine PDF mit einer riesigen Seite mehrere Minuten.
- **Konten:** Ein normales Konto konnte den Browser für Webseiten einschalten, den der Betreiber
  abgeschaltet hatte. Beim Suchtest nutzte es dessen bezahlten Suchdienst. Das Modell und alle
  Konten bekamen den Speicherort der Einstellungen auf dem Server zu sehen.
- **Abmelden:** Ließ sich der Schlüssel für GitHub nicht löschen, stand trotzdem „abgemeldet“ da.
- **Dateinamen und Konten im Terminal:** Eine Datei mit dem Namen `shell.php/.` kam durch die
  Prüfung. Ein Konto mit dem Namen `[/x]` brach `aquaticy list` ab, und der Betreiber sah kein Konto
  mehr.
- **Mails vom Server:** 30 Anfragen auf einmal schickten bis zu 29 Codes an eine fremde Adresse,
  erlaubt sind fünf. Ein Kontoname wie „boese.example/x“ stand als Link in unserer Mail.
- **Worker:** „(9^4096)^4096“ rechnete fünf Sekunden und schickte 42 MB zurück. Eine fremde
  `robots.txt` mit vielen Sternen hielt ihn über 100 Sekunden an.

*Chat und Recherche*

- **Nichts fällt mehr still weg:** Nachrichten über 100.000 Zeichen, lange Nachträge mit `/btw` und
  lange Ergebnisse aus Mails oder Kalender wurden abgeschnitten, ohne es zu sagen. In Chats mit mehr
  als 100 Fragen fehlte der Anfang. War die Datenbank kurz gesperrt, ging die fertige Antwort
  verloren.
- **Stopp** wirkt jetzt auch in der ersten Sekunde und während der Recherche.
- **Frage nach dem Ort:** „Wetter Berlin“ und „Kino Bremen heute“ fragten nach dem Ort, obwohl er
  dasteht. „Wie entsteht Wetter?“ fragte ebenso danach.
- **Eigene Dienste:** „Korrigiere meine Mail: …“ und „Zeig mir die Termine der Bundesliga“ bekamen
  nur „nicht verbunden“. „Habe ich am 15. Januar Termine?“ sah nur die nächsten sieben Tage.
- **Suche:** „Rezept für Apfelkuchen ohne Ei“ suchte auch nach Rezepten mit Ei. Werbung stand als
  erster Treffer. War die Suchmaschine kurz weg, galt „keine Treffer“ 24 Stunden.
- **Orte:** „Tierarzt“ fand Ärzte für Menschen, „Fahrschule“ fand Schulen. „Kino“, „Theater“ und
  „Krankenhaus“ gingen nur, wenn das Wort im Namen stand. Englische Wörter wie „pharmacy“ gingen
  nie.
- **Dateien:** Namen über 80 Zeichen verloren die Endung, dann galt eine PDF als „kein Text“.
  Umlaute vom Mac wurden zu „_“. PDF über 4 MB aus dem Netz gehen jetzt auf.
- **Kalender:** Bekam ein Termin einen neuen Anfang, blieb das alte Ende stehen.
- **GitHub:** Zweige wie „feature/c++“ galten als ungültig, und bei Issues kam nur die erste Seite.
- **Modelle:** Startete Ollama erst nach Aquaticy, blieben Werkzeuge und Speicherbedarf zehn Minuten
  unbekannt. „Kontextfenster 8.000“ speicherte 8. „Erkläre die Funktion der Leber“ bekam das Modell
  zum Programmieren.

*Standard und Max*

- **Wetter:** „gestern“, „am 24. Dezember“ und „in zwei Wochen“ zeigten still das Wetter von heute.
  „Von Freitag bis Sonntag“ zeigte einen Tag, „Samstagabend“ den heutigen. „Auf Mallorca“,
  „Baden-Baden“ und Orte mit Komma oder Datum dahinter werden jetzt erkannt.
- **Antworten auf eine andere Frage:** „Was sind Fake News?“ bekam die Nachrichten, „3 Hexen“ eine
  Umrechnung, „Wie schlafen Delfine?“ Tipps zum Einschlafen, „2,4 GHz in MHz“ einen Quantenzustand
  und „Spaghetti Carbonara“ das Rezept für Tomatensauce. Dazu rund 25 ähnliche Fälle.
- **Rechnen:** „50 % von 0.250“ ergab 125, „1.234.567 + 1“ einen Fehler und „What is 24/7?“ 3,43.
  Kanadische Dollar rechneten mit dem Kurs aus den USA, „100 türkische Lira“ mit 1. Dreiecke mit
  drei Seiten waren falsch.
- **Zusammenfassen:** Sätze mit „Bewerbung“, „Datenschutzgesetz“ oder „20:15 Uhr“ fehlten in jeder
  Zusammenfassung. „Art. 5 Abs. 1 GG“ zerbrach in zwei Sätze.
- **Nachrichten:** „Skilled workers“ zählte als „killed“, der Golf von Mexiko als Sport und „Keine
  Einigung“ als gute Nachricht. „Schlagzeilen von 1989“ zeigte die von heute. Zwischen „< 2 %“ und
  „> 1 %“ fehlte der Text.
- **Texte bearbeiten:** Beim Sortieren fehlte die erste Zeile hinter dem Doppelpunkt. „Dr. Müller
  kommt am 3. Mai.“ zählte als drei Sätze. Häufige kurze Wörter und Klammern in Links fehlten.

*Gedächtnis*

- **Falsch gemerkt:** „Ich lebe in Angst“ ergab den Wohnort Angst, „Ich komme aus der Dusche“ die
  Herkunft Dusche, „Nenn mich bitte Lou“ die Anrede „bitte“ und „Ich bin 25 Jahre verheiratet“ das
  Alter 25. „Übersetze: Ich heiße Tom“ überschrieb deinen Namen.
- **Nicht gemerkt:** „Ich bin am 15. März 2001 geboren“ und „Ich spreche fließend Spanisch“ gingen
  nicht. Von „Hunde, Katzen und Pferde“ blieb nur „Hunde“. Der runde Apostroph vom Handy („I’m
  called Bob“) störte.
- **Vergessen:** „Don't forget that I like pizza“ löschte den Eintrag. „Vergiss das mit dem Hund“
  fand ihn nie. Ab der 51. Notiz waren ältere weder zu sehen noch zu löschen.
- **Fragen über dich:** „Wie heiße ich nochmal?“ und „Weißt du, wo ich wohne?“ nennen jetzt, was
  gespeichert ist.

*Oberfläche*

- **Code in Antworten:** Code in einer nummerierten Liste behielt die Einrückung, und kopiertes
  Python meldete „unexpected indent“. Stand ein Code-Block ganz in einer Zeile, fehlte das erste
  Wort. Kopieren geht jetzt auch im Heimnetz ohne HTTPS.
- **Text in Antworten:** `**5 * 3 = 15**`, `---` und `_kursiv_` standen mit ihren Zeichen da.
  Adressen mit Klammer führten ins Leere.
- **Tippen:** „Erneut versuchen“ schickte die Frage ohne ihre Dateien und leerte das Eingabefeld.
  Lud die Liste neu, war ein halb getippter Name gespeichert. Auf Japanisch, Chinesisch und
  Koreanisch schickte Enter den halben Satz ab. Ein spätes `/btw` landete im falschen Chat.
- **Fenster:** Das Menü der untersten Chats ragte aus dem Bild. Fehler auf der Anmeldeseite lagen
  unsichtbar dahinter. „Speichere …“ blieb ohne Netz für immer stehen. Das Mikrofon ging an, obwohl
  du schon abgebrochen hattest.
- **Vorleseprogramme und Tastatur:** Kurzmeldungen werden vorgelesen. Die Tab-Taste läuft nicht mehr
  durch 16 unsichtbare Knöpfe der Seitenleiste.
- **Englisch:** Rückfragen, Hinweise zum Kontingent, die Chatliste und Fehler vom Modell blieben
  deutsch. Zahlen stehen auf Deutsch jetzt überall mit Komma.
- **Meldungen:** „Die QR-Erkennung fehlt“ und ähnliche Gründe sah nie jemand, dort stand nur ein
  allgemeiner Fehler. Die Cookie-Richtlinie nennt jetzt auch den Cookie der Anmeldung mit Google.

*Terminal*

- **Der Chat bleibt offen:** Strg+C bei `/image`, eine unlesbare Datei und `/export` ohne
  Schreibrecht beendeten den ganzen Chat. Bilder waren Zeichensalat.
- **Für Skripte:** `aquaticy "Frage"` endet bei einem Fehler nicht mehr mit 0. `ban --tage -3`
  sperrte für immer. Eine `.env` mit Umlauten aus Windows verhinderte den Start.

*Worker und Vercel*

- **Rechnen und Zeit:** „80 Euro mit 25% Rabatt“ ergab 100, „-5^2“ ergab 25. „Wie viele
  Kalenderwochen hat 2026?“ nannte die Woche von heute. Kurz nach Mitternacht zählte er vom Vortag
  aus.
- **Verstehen:** „Wie weit ist der Mond entfernt?“ nannte Pfingstmontag, weil echte Wörter als
  Tippfehler galten. „Ich bin Krankenschwester“ bekam „Gute Besserung“ und „Ich bin nicht glücklich“
  „Das freut mich!“. „Wie viel Dollar sind 20 Euro?“ rechnete andersherum.
- **Seiten lesen:** Gesperrte Seiten wurden gelesen, wenn die `robots.txt` hinter einer
  Weiterleitung lag oder Umlaute hatte. Seiten, die ganz in einem Formular stehen, galten als leer.
- **Datenbank auf Vercel:** Hatte sie einen Namen aus zwei Teilen (`MY_DB_POSTGRES_URL`), übersah
  Aquaticy sie. Konten lagen dann nur im flüchtigen Speicher.

**Neu in 20.2.4 Server:** Große Fehler- und Sicherheitssuche in Aquaticy, Aquaticy-Server,
Aquaticy News und Aquaticy Drive: zusammen 158 Funde, 118 davon steckten auch hier. Jeder Fund hat
einen Test, der mit dem alten Code fehlschlägt.

*Sicherheit*

- **Stillstand durch eine Nachricht:** Sehr lange oder gezielt gebaute Texte (100.000 Punkte,
  Leerzeichen oder Anführungszeichen) ließen die Textmuster minutenlang rechnen. So lange standen
  alle Konten still. Betroffen waren Small Talk, Standard und Max, das Gedächtnis, die
  Schutzfilter, der Export und die Code-Prüfung. Jetzt wächst die Zeit nur noch mit der Länge.
- **Stillstand durch fremde Mails und Webseiten:** Eine Mail oder Seite aus lauter `<` oder
  `<div>` hielt Aquaticy 10 bis 30 Minuten an. Eine Mail mit dem Zeichensatz `punycode` konnte das
  auch.
- **Anhang als eigenes Wort:** Stand in einer Datei eine Marke wie `[Ortsfilter:`, hielt Aquaticy
  fremden Text für deine eigenen Worte. Private Angaben konnten dann ohne Rückfrage hinausgehen.
- **Export:** Ein Backtick in einer Suchanfrage beendete den Code-Teil der Markdown-Datei. Was
  danach kam, stand als rohes HTML darin.
- **pypdf** 7.4.2 statt 6.21.4 (CVE-2026-150312).

*Speicher auf Vercel*

- **Verlorene Änderungen:** Änderte eine zweite Anfrage Daten, während die erste sie sicherte,
  galt die Änderung als gesichert und ging verloren. Dateien über 50 MB fielen ohne Meldung aus
  der Sicherung.
- **Gelöscht statt gesichert:** Scheiterte das Entpacken, galt das Konto als gelöscht. Die nächste
  Sicherung löschte es dann überall.
- **Ein Konto bremste alle:** Eine gesperrte Datenbank eines Kontos brach das Sichern für alle ab.
  Eine beschädigte Datenbank überschrieb die letzte gute Kopie. Eine zweite Anfrage konnte Dateien
  ersetzen, während die erste damit arbeitete.
- **Aus Aquaticy Drive übernommen:** Zugriffe auf den Blob-Speicher werden bei kurzen Störungen
  wiederholt. Mit verbundener Datenbank haben sie eine Grenze je 30 Tage, damit Vercel den
  Speicher nicht sperrt (`AQUATICY_BLOB_SCHREIBEN`, `AQUATICY_BLOB_LESEN`, `AQUATICY_BLOB_MB`).

*Rechnen und Zeit*

- **Rechnen:** „0,3 - 0,1 - 0,2“ ist jetzt 0, „200 + 10 % - 10 %“ rechnet bis zum Ende, und „5 ·
  3“, „1/2 Liter in ml“ und „Kannst du 5 + 3 ausrechnen?“ gehen. Kleine Werte bei Einheiten waren
  bis zu 31 % daneben. „1.000 m“ galt bei Flächen als ein Meter.
- **Zeit:** „Wann ist der letzte Montag im August 2027?“ nannte den letzten Montag von heute aus,
  „Wann ist die Zeitumstellung 2029?“ immer die nächste. In der Nacht der Umstellung waren „in 5
  Stunden“ und „bis 8 Uhr“ eine Stunde daneben. Kurz nach Mitternacht stand in Briefen das Datum
  vom Vortag.
- **Mengen und Zahlen:** „Kalorien von 200 g Reis“ nannte den Wert für 100 g. „Primzahlen unter 7“
  zählte die 7 mit. „die Hälfte“ nach einem Ergebnis ging nicht. Auf Englisch galt „2,500“ in
  Folgefragen als 2,5.

*Standard und Max*

- **Antworten auf eine andere Frage:** „Wer war der erste Mensch auf dem Mond?“ bekam die
  Mondphase, „Wie warm ist die Sonne?“ die Frage nach dem Ort, „Wie lange sind Eier haltbar?“ das
  Kochrezept, „Was ist eine Aktie?“ eine Absage, „Wie viele Feiertage hat Japan?“ die von
  Deutschland und „Siedepunkt von Wasserstoff“ den von Wasser. Dazu rund zwanzig ähnliche Fälle.
- **Texte bearbeiten:** Beim Sortieren und Entfernen von Duplikaten fielen Mengen weg („10 Eier“ →
  „Eier“). „1.000“ kam vor „900“, und „3,5; 1,2“ zerfiel in vier Zahlen. „Finde alle Zahlen“
  trennte „1.234,56“. „Entferne alle Leerzeichen“ tat nichts.
- **Vorlagen:** Eine „Entschuldigung für die Schule“ ist jetzt eine Krankmeldung. Eine englische
  Kündigung für das Fitnessstudio kündigt nicht mehr den Job. Briefe an „Frau Meier“ bleiben beim
  „Sie“, und „Ich bin Student“ ist kein Name mehr. Englische Vorlagen kommen ganz auf Englisch.
- **Vergleiche:** „Vergleiche Berlin und Hamburg“ zählte Fußzeilen wie „Quelle“ und „https“ als
  Gemeinsamkeit.

*Nachrichten, Webseiten und Dateien*

- **Rangfolge der Meldungen:** Das deutsche „war“ galt als englischer Krieg und stand ganz oben.
  „Merz“ steckte in „Commerzbank“ und „Schmerz“, „Sport“ in „Transport“. Ein unmögliches Datum in
  einem Feed nahm die ganze Quelle mit.
- **Umlaute:** Alte Seiten und Feeds, die ihren Zeichensatz nur im Text nennen, zeigten „M?nchen“.
  Textdateien aus Excel und Windows galten als „kein Text“.
- **Lesen:** Seiten, deren Adresse auf „.pdf“ endet (Wikipedia, GitHub), Klartext mit spitzen
  Klammern und PDFs mit einer kaputten Seite sind jetzt lesbar. In Produktangaben kleben Wörter
  nicht mehr zusammen („60cm“). Ist ein Anhang zu lang, erfährt das Modell, dass etwas fehlt.
- **Mails:** Eine einzige Mail mit abgeschnittenem Betreff ließ die ganze Suche in Gmail
  scheitern.
- **Karte und Suche:** Aquaticy nennt die nächsten Orte statt der ältesten Einträge. „H&M“ findet
  H&M. „Vitamin C und D“, „C++ oder C#“ und „iPhone 5“ bleiben in der Suche erhalten.
- **Langer Chat:** Beim Kürzen alter Nachrichten blieb der Anhang stehen und deine Frage fiel weg.
  Jetzt ist es umgekehrt.

*Oberfläche*

- **Antworten:** Tabellen stehen als Tabellen da, vorher sah man rohe Striche. Eine lange Adresse
  schiebt den Chat nicht mehr zur Seite.
- **iPhone und Safari:** Beim Antippen eines Feldes, auch bei der Anmeldung, vergrößerte sich die
  ganze Seite. Im dunklen Design war eine Auswahl weiß mit unsichtbarer Schrift. Die Leiste in den
  Einstellungen zeigt am Handy, wo du bist.
- **Vorleseprogramme:** Sie lesen jetzt die Liste der Befehle vor, finden den Einstieg und die
  Hauptüberschrift. Der Hinweis zur KI ist kräftiger, die Links unten sind größer.
- **Englisch:** Rund 100 Meldungen und 15 zusammengesetzte Zeilen blieben deutsch. Rund 120
  deutsche Meldungen hatten keine Umlaute („laeuft“).
- **Anmeldung:** Ein fremder Cookie auf derselben Adresse konnte dich immer wieder abmelden. Das
  passierte vor allem auf `localhost`. Wer beim Verbinden mit Google die falsche Zeile einfügte,
  bekam einen Fehler 500 ohne Erklärung.

*Server und Worker*

- **HEAD auf die Startseite** antwortete mit 405 oder 404. Überwachungen hielten die Seite für
  kaputt. Ein Umlaut im SMTP-Passwort führte zu einem Fehler 500.
- **Worker:** Er liest `robots.txt` richtig („User-agent: 008“ galt für alle), kennt „&eacute;“
  und „&deg;“, schneidet Beschreibungen nicht am Apostroph ab und verwechselt Wissensfragen nicht
  mehr mit Fragen nach Uhrzeit oder Wetter.

*Für Entwickler*

- Die Prüfkette ist rot, wenn Playwright fehlt. Vorher war sie grün, ohne die Oberfläche zu
  prüfen.

**Neu in 20.2.3 Server:** Fehler- und Sicherheitssuche. Jeder Fund hat einen Test, der mit dem
alten Code fehlschlägt.

- **Ungültiger Port in Adressen:** Eine Adresse wie `https://…:99999/` oder `…:abc/` warf einen
  Fehler, statt abgelehnt zu werden. Im Chat antworteten Standard und Max dann nur „Da ist bei
  mir gerade etwas schiefgegangen“. Hatte ein Feed so einen Link, fiel die ganze Quelle aus.
  Betroffen: `nachrichten.py`, `schreiber.py` (auch kaputte Weiterleitungen).
- **Speicher sprengen mit „ersetze“:** Aus 20 KB Anfrage wurde eine Antwort mit 75 MB („ersetze a
  durch <5000 Zeichen> in: <15000-mal a>“). Bei 200 KB dauerte das fast eine Minute und hätte den
  Server sprengen können. Jetzt sagt Aquaticy: Das Ergebnis wäre zu lang (über 200.000 Zeichen).
- **Langsame Mail-Erkennung:** Der Schutz privater Angaben und „finde E-Mails“ prüften bei einem
  langen Wort ohne „@“ jede Stelle bis zum Ende: 80.000 Zeichen kosteten 16 Sekunden. Jetzt
  beginnt die Suche nur am Wortanfang (0,1 Sekunden) und findet dieselben Adressen wie vorher.
- **Geprüft, ohne Fund:** lange und gezielt gebaute Eingaben gegen Standard, Max, den Verlauf und
  die Schutzfilter (injection, aiguard, guardrails), riesige Zahlen, Markdown und `innerHTML` in
  der Oberfläche, Cookies, Medien-IDs, das Entpacken der Sicherung, pip-audit und bandit.

**Neu in 20.2.2 Server:** Fehler und Sicherheitsfunde aus der CI und aus dem Code, dazu das bessere
Zusammenfassen aus Aquaticy News 1.4.2. Jeder Fund hat einen Test.

- **Jede Meldung zusammenfassen, einfacher sagen und erklären** (aus News 1.4.2): Aquaticy folgt
  Weiterleitungen auf derselben Quelle (höchstens drei, nur https, nie auf einen anderen Host).
  Ist der Artikeltext kurz, helfen die Beschreibung der Seite und der Anriss. Ist der Artikel
  gesperrt, zeigen Standard und Max, was andere Quellen melden („Dazu berichten auch“), und
  suchen den öffentlichen Titel im Netz („Im Netz dazu“). „Erklär das einfacher“ zeigt die
  einfachsten Sätze und erklärt bis zu zwei schwierige Wörter mit Wikipedia.
- **pip-audit:** `filelock` 4.2.4 (30 bekannte Lücken) und `lxml-html-clean` 0.4.5 (eine Lücke)
  sind jetzt 4.7.0 und 0.4.8. Der Sicherheits-Workflow brach deshalb in beiden Jobs ab.
- **bandit läuft immer:** Meldet pip-audit etwas, prüft bandit den Code trotzdem.
- **XML nur über defusedxml:** Feeds der Add-ons lehnen DTD und Entitäten jetzt im
  Parser selbst ab, nicht nur in der Vorprüfung.
- **Feste SQL-Befehle:** `aiguard.py` (Sperren, Muster) und `auth.py` (Ereignisse, Konto löschen)
  setzen keine SQL-Teile mehr zusammen. Die bandit-Baseline ist neu erzeugt und enthält nur noch
  geprüfte Stellen mit festen Namen.
- **Links in Antworten:** Ein „)“ oder Leerzeichen in einer Adresse beendete den Markdown-Link zu
  früh (News of the Week, Nachrichten, Artikel, Rückfragen). Jetzt kodiert `kontext.md_url` die
  Adresse überall gleich und lässt nur https zu.
- **Keine verschluckten Fehler mehr:** Scheitert ein Zusatzschritt von Standard und Max
  (Folgesuche, Ergänzung, Woche, Artikel-Ersatz), steht die Art des Fehlers im Log – nie die
  Frage. Die Antwort bleibt wie sie war. Ein toter Zweig in „Pro und Contra“ ist weg.
- **bandit-Baseline:** Sie nannte Dateien, die es im Server gar nicht gibt (Kopie aus dem
  Hauptordner). Jetzt stehen dort nur die sieben geprüften Stellen des Servers.
- **Rundgang im Browser:** Er meldete je nach Takt „429 (Too Many Requests)“ in der Konsole.
  In der ersten Minute schickte er rund 260 Anfragen, die Grenze liegt bei 240. Jetzt wartet
  er vor jedem Abschnitt, bis die Grenze Luft hat. Die Grenze selbst bleibt.

**Neu in 20.2.1 Server:** Aquaticy Standard und Max aus Aquaticy News 1.2.0 bis 1.3.2 – mit den Fehlern
und Sicherheitsfunden, die dabei gefunden wurden. Standard kann jetzt alles, was Max kann; Max liest
mehr. Jeder Fund hat einen Test.

- **Standard kann alles, was Max kann:** Netzsuche für offene Fragen, Webseiten lesen und
  zusammenfassen, Recherche mit „Mehr dazu“, Text bearbeiten (zählen, sortieren, Duplikate,
  ersetzen), Vorlagen, Vergleich, Pro und Contra, „Stimmt das?“ gegen eine zweite Quelle prüfen,
  Folgefragen nach einem Artikel im Netz nachschlagen. Beide laufen durch dieselbe Engine
  (`max_antwort.antwort(..., name="Standard"|"Max")`) mit denselben Schranken der Werkzeuge. Max
  liest mehr: bis zu 3 Seiten je Recherche und 3 Artikel bei „Nachrichten der Woche“, Standard 2
  und 2 (`max_antwort.GRENZEN`).
- **Gedächtnis** (`kontext.py`): Beide lesen den ganzen Verlauf: „Was habe ich vor 10 Nachrichten
  gefragt?“, „Wiederhole das“, „mal 3“, „Mehr dazu“, „Mehr zu Nummer 2“ nach den Nachrichten
  (die Übersicht ist nummeriert), „Noch mehr Nachrichten“, „Und was ist mit der Ukraine?“.
  Eine Absage reißt den Faden nicht mehr ab.
- **Fragen beantworten** (`wissensantwort.py`): „Wie weit ist der Mond entfernt?“ mit dem
  passenden Satz aus Wikipedia samt Quelle. Folgefragen: „Wann wurde er geboren?“, „Kürzer“,
  „Quelle?“. Sätze mit „21. Juli“ oder „z. B.“ werden nicht mehr zerschnitten.
- **Ehrlich über sich selbst** (`selbst.py`): „Bist du ein Sprachmodell?“ – Nein, Standard und Max
  wählen nur Sätze aus. Dazu kurze Rückfragen: „Stimmt das?“, „Bist du sicher?“, „Warum?“,
  „Wie meinst du das?“.
- **News of the Week** (`woche.py`): „Nachrichten der Woche“ fasst die wichtigsten Themen der
  letzten sieben Tage zusammen (Quelle, Tag, Link je Zeile). Zeigen die Quellen weniger, steht das
  ehrlich dabei.
- **Festes Wissen** (`ratgeber.py`, `faktenbank.py`, `texttools.py`): Tipps, Checklisten, Rezepte,
  Vokabeln, Länder, Kalorien, römische Zahlen, Formen, Planeten, Elemente, Luftlinie zwischen zwei
  Orten, Textwerkzeuge – und ehrliche Absagen („Setz einen Timer“, „Bitcoin-Kurs“).
- **Sicherheit und Datenschutz:** Fremder Text aus Wikipedia, Artikeln und Suchtreffern wird nie
  zu einem Link in der Antwort (eckige Klammern werden entschärft). Standard und Max schicken nie
  Privates (E-Mail, Telefon- und Kontonummern, Passwörter) und nie bloße Aussagen über dich an
  eine Suchmaschine; Fragen mit „mein“ oder „dein“ gehen nicht an Wikipedia. Orte wie „mir“,
  „Hause“ oder „mein Haus“ gehen nie an die Ortssuche. Max prüft vor dem Lesen und Suchen die
  Schranken der Werkzeuge. Der Datenschutztext nennt das jetzt für beide Modelle.
- **Fehler behoben:** Seitentexte kamen verklebt an („DezemberHat Trump“, „MerzUS-Präsident“) –
  jetzt steht zwischen Elementen ein Leerzeichen (`fetch.py`); Sätze mit Uhrzeiten oder
  verklebten Wörtern werden nicht gezeigt. „Wie ist das gemeint?“ ging als Stichwort an
  Wikipedia. „Stimmt das?“ nach einer Meldung zeigte den ganzen Artikel. „Was ist Max Planck?“
  galt als Frage nach dem Modell Max. „-5 in römisch“ wurde als „5“ gelesen. Listen in der
  Oberfläche zählten immer ab 1 (jetzt `<ol start>`).
- **Tests:** `tests/conftest.py` sperrt die Netzsuche und das Lesen von Seiten für alle Tests.

**Neu in 20.2.0 Server:** Aquaticy Standard schreibt Nachrichten, und neu ist **Aquaticy Max**. Beide
kommen aus Aquaticy News 1.1.0 und antworten ohne Sprachmodell. Die Prüfung dabei fand zwei
Fehler; jeder hat einen Test, der vorher scheitert.

- **Standard schreibt Nachrichten:** „Was gibt es Neues?“ liefert einen Überblick aus 21 festen
  Quellen (tagesschau, ZDFheute, Bundesregierung, Deutschlandfunk, NDR, WDR, FAZ, Frankfurter
  Rundschau, ZEIT, Süddeutsche, SPIEGEL, Tagesspiegel, WELT, MDR, SWR, rbb24, SRF, Euronews, BBC,
  UN News, France 24), nach Wichtigkeit geordnet (Schweres und Gutes zuerst, gleiche Themen
  nicht hintereinander). „Nachrichten zur Ukraine“ zeigt nur passende Meldungen mit „Kurz
  gesagt“. „Fasse … zusammen“ mit dem Link einer Meldung fasst den Artikel zusammen. Die Sätze
  stammen aus dem Text (`aquaticy/schreiber.py`); nichts wird erfunden. Der Server liest dafür
  nur Seiten der festen Quellen, ohne Weiterleitung. Al Jazeera, NPR und Deutsche Welle gibt es
  nicht; der BR hat keinen öffentlichen Feed.
- **Neu: Aquaticy Max** (`aquaticy/max_antwort.py`, `aquaticy/max`): fasst eingefügten Text
  zusammen, kürzt ihn, macht Stichpunkte und Schlüsselwörter; fasst jede öffentliche
  https-Seite zusammen; recherchiert im Netz (bis zu drei Seiten, Kernsätze mit Quellen);
  füllt Vorlagen für Briefe und E-Mails; vergleicht zwei Begriffe über Wikipedia. Alles andere
  beantwortet Standard. Max ist kein Sprachmodell und sagt das auch.
- **Neu in der Modell-Auswahl:** „Aquaticy Max“ steht gleich nach „Aquaticy Standard“. Beide
  gelten für Agenten nicht als Modell (sie können keine Werkzeuge nutzen).
- **Fehler 1: Max hätte die Schranken der Werkzeuge umgangen.** Im Messenger und bei Coworkern
  sperren Freigaben und Regeln das Lesen von Seiten und das Suchen. Max las und suchte trotzdem.
  Jetzt fragt Max dieselbe Schranke ab (`gate`) und sagt, dass es das hier nicht darf.
- **Fehler 2: Das Konto stand im User-Agent.** Die Abrufe der Nachrichten und Seiten nannten die
  Adresse eines GitHub-Kontos. Jetzt steht nur noch „Aquaticy-Nachrichten/Version“ da.
- **Links aus dem Netz** (Titel und Adressen von Suchtreffern) werden so kodiert, dass sie keinen
  Markdown-Link verlassen können (Klammern, Anführungszeichen, Leerzeichen, Zeilenumbrüche).
- **Neue Abhängigkeit:** `defusedxml` liest RSS und Atom ohne DOCTYPE und Entitäten.
- **Tests:** neu `tests/test_nachrichten_2020.py` (Quellen, Rangfolge, nur feste Hosts),
  `tests/test_news_110.py` (Standard schreibt) und `tests/test_max_110.py`. Geändert, weil sich
  das Verhalten absichtlich ändert: die Modellliste in `tests/test_v1130.py` (Max steht dabei).

**Neu in 20.1.0 Server:** Aquaticy-Server läuft auf dem Mac.

- **Mac:** `install-server.sh` prüft zuerst die Xcode-Werkzeuge und schlägt `brew install uv`
  vor. `aquaticy voice` installiert ffmpeg und espeak-ng mit Homebrew (vorher nur mit
  apt-get). Die Statusanzeige zeigt den belegten Arbeitsspeicher. Der Workflow `macos.yml` im
  Hauptordner installiert und startet den Server bei jedem Push auf einem echten Mac.
- **Installieren mit den getesteten Versionen:** `install-server.sh` und `install-server.ps1`
  installierten bisher die neuesten Pakete statt der aus `constraints.txt`. Jetzt die
  getesteten.

**Neu in 20.0.0 Server:** Aquaticy-Server lädt auf Vercel viel schneller.

- **Näher an den Daten:** Die Funktionen liefen in den USA (iad1), alle Datenbanken liegen in
  Frankfurt. Jede Abfrage ging also über den Atlantik. Jetzt laufen sie in Frankfurt (fra1).
  Eine Instanz bedient mehrere Anfragen gleichzeitig (Fluid Compute).
- **Kein Installieren beim Kaltstart:** Vercel las `constraints.txt` nicht. Es nahm deshalb
  die neuesten Pakete, andere als in den Tests: 350 MB, über der Grenze von 250 MB. Darum
  installierte Vercel die Pakete bei jedem Kaltstart neu (rund 4 s). Jetzt gelten dieselben
  festen Versionen wie in den Tests (`[tool.uv]` in `pyproject.toml`). Ungenutzte Pakete
  bleiben ganz weg: boto3 und botocore (nur für AWS Bedrock) sowie huggingface-hub und hf-xet.
  `courlan` 1.5.0 braucht Babel nicht mehr (33 MB weniger).
- **Kaltstart:** Jede Datenbank legt ihre Tabellen in einer Abfrage an statt in drei. Den
  Textauszug aus Webseiten lädt der Server erst, wenn er eine Seite liest (rund 0,3 s
  weniger). LiteLLM holt beim Start keine Liste mehr von GitHub.
- **Pakete:** `av` 18.1.0 wurde zurückgezogen (Speicherfehler beim Dekodieren). Jetzt 18.1.1.
- **AGENTS.md:** Die Regel zu Rückfragen beschreibt jetzt, was seit 19.1.3 gilt.

**Neu in 19.2.5 Server:** Funde aus der zweiten Prüfung von 19.2.4, soweit es den Code im
Server gibt. Jeder hat einen Test, der auf 19.2.4 Server scheitert.

- **/btw:** Ein Nachtrag während der Rechtsprüfung oder einer anderen kurzen Antwort wurde
  angenommen und dann still verworfen. Jetzt kommt er als neue Nachricht. Stopp mitten in der
  Prüfung eines Nachtrags bringt ihn zurück ins Eingabefeld.
- **Kein Code für eine virtual machine:** 19.2.4 hatte eine /btw-Prüfung für den Code-Modus
  mit virtual machine mit übernommen. Die gibt es im Server nicht – der Code ist wieder weg.
- **Vercel:** Die Builds scheiterten, weil die verbundene Supabase-Datenbank pausiert war.
  Wieder gestartet, läuft 19.2.5 Server auf Vercel, gebaut aus `server/` von Aquaticy-Ai.

**Neu in 19.2.4 Server:** Aquaticy-Server ist umgezogen: Er liegt jetzt im Ordner `server/`
des Repos [Aquaticy-Ai](https://github.com/Evodragon976/Aquaticy-Ai), samt seiner ganzen
Geschichte. Dazu die Fehler aus der Suche nach 19.1.3, soweit es den Code im Server gibt.
Jeder Fund hat einen Test, der auf 19.1.4 Server scheitert.

- **Installieren und aktualisieren:** `install-server.sh` (Linux, macOS) oder
  `install-server.ps1` (Windows). Das Skript lädt nur den Ordner `server/` und installiert nur
  den Server. Noch einmal ausführen aktualisiert. Auch das Update beim Start holt nur
  `server/`. Einen Klon des alten Repos fasst das Skript nicht an.
- **Vercel und Cloudflare:** Vercel baut aus `server/` (Root Directory). Beim Cloudflare-Import
  trägst du `server` als Stammverzeichnis ein; der Knopf im README zeigt schon dorthin.
- **GitHub Actions:** Der Workflow liegt im Hauptordner und prüft den Server in einem eigenen
  Job. Die Actions sind auf feste Commits gebunden statt auf Tags (gemeldet in 19.1.4).
- **Rückfragen genauer:** Erklärfragen sind kein Auftrag mehr („Was ist ein PR?“).
  Einschränkungen in einem späteren Satz und ein anderes Repo als Adresse heißen fragen. Ein
  gemerktes Ja gilt nur noch für Aktionen, die sich gefahrlos wiederholen lassen. Ein zweiter
  Entwurf oder Termin fragt wieder.
- **/btw:** Nachträge kommen nur noch an, solange die Aufgabe läuft. Nach Stopp oder einem
  Fehler stehen sie wieder im Eingabefeld. Ein abgelehnter Nachtrag kostet keine leere Runde.
- **Daten bleiben Daten:** Die Code-Prüfer arbeiten ohne Websuche, ihre Befunde und die
  Zusammenfassung langer Chats stehen als Daten im Verlauf.
- **Abbrechen:** Ein später alter Aufruf bricht die neue Antwort nicht mehr ab. Helfer belegen
  keinen zweiten Platz. /compact geht direkt nach Stopp.
- **Kalender:** „Are there any meetings tomorrow at 3pm?“ und „Gibt es Termine morgen zum
  Mittag?“ fragen wieder den eigenen Kalender statt das Web.
- **Texte:** Die Hilfe (/help) hat echte Umlaute.

**Neu in 19.1.4 Server:** Zwei Fehler behoben, die von außen gemeldet wurden. Beide sind
nachgestellt und haben einen Test, der auf 19.1.3 Server scheitert.

- **Doppelte Suchtreffer:** Dieselbe Seite in anderer Schreibweise
  (`http://www.x.de/a/?utm_source=n` und `https://x.de/a`) stand zweimal in den Treffern. In
  der Zusammenführung mehrerer Suchen teilten sich ihre Stimmen auf, und die Reihenfolge war
  falsch. Der Server vergleicht Adressen jetzt in einer gemeinsamen Form, wie Aquaticy-Ai seit
  16.0.0.
- **`npm test` im Worker:** Das Testmuster stand in Anführungszeichen. Node 20 löst es nicht
  selbst auf, und `npm test` brach ab, obwohl alle Tests bestehen. Jetzt löst die Shell das
  Muster auf (Node 20 und 22).
- **Offen (gemeldet):** Die GitHub Actions sind über Tags statt feste Commits gebunden
  (behoben in 19.2.4).

**Neu in 19.1.3 Server:** Weniger Rückfragen, wenn der Auftrag klar ist, Chats ohne Ende und
/btw während der Arbeit. Das ist eine gewünschte Änderung an der Regel „vor folgenreichen
Aktionen fragen“: Sicherheitsrelevantes fragt weiter immer. Jede neue Regel hat einen Test, der
auf 19.0.3 Server scheitert.

- **Rückfragen:**
  - Steht ein Auftrag klar in deiner Nachricht („Trag mir morgen um 9 Uhr Zahnarzt ein“),
    fragt Aquaticy nicht mehr nach. Es macht es und schreibt dazu: „Ohne Rückfrage: Das stand
    so in deiner Nachricht.“
  - Vage Bitten („schau mal“), Verneinungen („noch nicht“) und Fragen nach Rat („Soll ich das
    eintragen?“) fragen weiter.
  - Hast du dieselbe Frage in diesem Chat schon beantwortet, gilt deine Antwort, Ja oder Nein.
    Ein neuer Chat beginnt ohne gemerkte Antworten. Ein ausdrücklicher Auftrag geht vor ein
    früheres Nein.
  - Im Code-Modus wählst du mit dem Schild links neben dem Mikrofon: „Mehr nachfragen“ (fragt
    vor jeder Aktion), „Normal“ oder „Selbstständig“ (fragt nur bei Sicherheit).
  - Immer gefragt wird weiter: nach Inhalten aus dem Web oder aus Mails im Gespräch und bei
    privaten Inhalten nach außen.
- **Agenten auch beim Coden:** Schreibt Aquaticy im Code-Modus mit eingeschalteten Agenten
  längeren Code (ab 15 Zeilen), prüfen zwei Agenten ihn parallel: einer auf Fehler und
  Randfälle, einer auf Sicherheitslücken. Finden sie etwas, bessert Aquaticy nach, bevor die
  Antwort fertig ist. Größere Aufgaben verteilt Aquaticy zuerst auf Code-Helfer, statt alles
  allein nacheinander zu schreiben. Vorher halfen die Agenten fast nur beim Suchen.
- **Chat zusammenfassen:** Wird ein Chat lang, fasst Aquaticy vor der nächsten Frage den
  älteren Teil zusammen: Ziele, Entscheidungen, Ergebnisse, offene Aufgaben. Die letzten
  Nachrichten bleiben ganz. So schreibst du im selben Chat beliebig lange weiter, ohne dass
  Frühes einfach wegfällt. Mit /compact geht das auch von Hand. Klappt das Zusammenfassen
  nicht, kürzt Aquaticy alte Nachrichten wie bisher.
- **/btw:** Während Aquaticy arbeitet, schickst du mit „/btw …“ einen Nachtrag: eine Aufgabe
  mehr oder eine Änderung. Er geht durch dieselbe Prüfung wie eine Nachricht, und Aquaticy nimmt
  ihn in der nächsten Runde auf. Kommt er zu spät, geht er danach als neue Nachricht raus.
- **Vercel:** Landet ein /btw bei einer anderen Instanz als die laufende Aufgabe, geht er erst
  danach als neue Nachricht raus.

**Neu in 19.0.3 Server:** Ein behobener Fehler, mit einem Test, der auf 19.0.2 Server
scheitert.

- **Abbrechen:** Nach mehreren schnellen Abbrüchen brach die nächste Frage mit „Es laufen noch
  abgebrochene Schritte“ ab. Jetzt wartet sie kurz, bis ein Platz frei ist.
- **Offen (gemeldet):** Eine Instanz mit altem Stand kann einen neueren überschreiben, wenn
  auf ihr gerade eine lange Anfrage läuft.

**Neu in 19.0.2 Server:** Nach „Abbrechen“ kannst du sofort weiter schreiben. Der
Download-Knopf bei Bildern ist grün. Dazu kommen 6 behobene Fehler. Jeder Fund hat einen
Test, der auf 19.0.1 Server scheitert.

- **Abbrechen:**
  - Auf Vercel landete „Abbrechen“ manchmal bei einer anderen Instanz. Dort lief keine
    Anfrage, und die eigentliche Anfrage rechnete bis zum Ende weiter. Die nächste Frage
    wartete darauf. Jetzt merkt sich die andere Instanz den Stopp im Speicher-Verbund. Die
    Instanz mit der Anfrage sieht nach und hält sie an. Das gilt nur für dein eigenes Konto
    und braucht die verbundenen Datenbanken.
  - Die Recherche-Agenten, die Planung und die Bewertung im Pro-Modus ließen sich nicht
    abbrechen. „Abbrechen“ wartete, bis alle fertig waren. Jetzt ist die Sitzung sofort frei.
  - Beim Abbrechen blieb die Verbindung zum Modell offen, bis das nächste Stück kam. Jetzt
    schließt Aquaticy sie sofort.
  - Die letzte Zusammenfassung las nach dem Abbrechen bis zum Ende weiter.
  - Bei Befehlen wie /export tat der Stopp-Knopf nichts.
- **Bilder:** Der Knopf „Herunterladen“ war ein dunkelblauer Link und kaum zu sehen. Jetzt ist
  er ein grüner Knopf in der Farbe von Aquaticy, in jedem Farbschema gut lesbar.
- **Kalender:** „Gibt es Termine am Samstag beim Bürgeramt?“ ging an deinen Kalender. Jetzt
  sucht Aquaticy dafür im Netz.
- **Offen (gemeldet):** Eine Instanz mit altem Stand kann einen neueren überschreiben, wenn
  auf ihr gerade eine lange Anfrage läuft. Dafür müssen gleichzeitige Änderungen
  zusammengeführt werden.

**Neu in 19.0.1 Server:** Nur Fehler und Sicherheitslücken behoben. Gesucht haben wir mit
/code-review und /security-review, in beiden Fassungen zusammen bis 104 echte Funde
beisammen waren. 66 davon betreffen den Server, 4 nur ihn. Jeder Fund ist nachgestellt und hat
einen Test, der auf 19.0.0 Server scheitert.

- **Speicher-Verbund und Vercel:**
  - Fiel die Haupt-Datenbank beim Start aus und kannte der Spiegel den Stand noch nicht, galt
    der Verbund als leer. Die Instanz lief dann mit leeren Konten, und die nächste Sicherung
    hätte den echten Stand gelöscht. Jetzt startet sie nicht und versucht es gleich wieder.
  - Ein kaputter Blob-Token führte bei jeder Anfrage zu einem leeren Fehler 500. Jetzt steht
    eine klare Meldung da, und der Start wartet kurz.
- **Bestätigung in zwei Schritten:**
  - Scheiterte der Versand eines neuen Codes, galt der alte Code schon nicht mehr. Jetzt
    bleibt er gültig, bis der neue wirklich verschickt ist.
  - An der Tagesgrenze (20 Codes) hieß es „Warte eine Viertelstunde“. Richtig ist: morgen.
- **Sicherheit:**
  - Screenshots folgten Weiterleitungen ungeprüft. Jetzt gelten Sperrliste und robots.txt für
    jeden Schritt, auch für eine Weiterleitung im Browser und für Bilder von Webseiten.
  - Screenshots laufen jetzt durch die Rechtsprüfung.
  - Die Sperre nach falschen Passwörtern zählt jetzt je Konto, egal in welcher Schreibweise.
  - Eine kaputte X-Forwarded-For-Zeile ließ die Adresse aus X-Real-IP gelten.
  - „Welche Termine habe ich morgen?“ mit einem langen Anhang durfte ins Web. Jetzt zählen nur
    deine eigenen Worte.
  - Der Markdown-Export übernahm Frage und Antwort roh (HTML, `javascript:`-Links).
  - Text vom Modell konnte im Terminal als Rich-Markup wirken.
  - Die Vorprüfung für /security-review übersah SQL-Injection in f-Strings mit drei
    Anführungszeichen.
- **Quanten und Bilder (aus 19.0.0):** „Atomkraftwerk“ oder „Energie“ lösten eine
  Quantenrechnung aus. Die Quanten-Werkzeuge blieben nach einem neuen Chat an. Grafiken folgten
  der Suchsprache statt der Antwortsprache. Ein Screenshot zählte als gelesene Seite, ein zweiter
  derselben Seite fehlte. Kaputte Bilder brachen mit einem Fehler von Pillow ab, Fotos verloren
  ihre Drehung.
- **Aquaticy Standard:** Wurzel aus −4, ln(0) und tan(90°) hießen „durch null“. „Einheit“
  galt als Feiertag. „Tage bis Neujahr 2028“ zählte bis 2029. Buß- und Bettag lag manchmal eine
  Woche zu früh. Dänische und norwegische Kronen wurden schwedische. Große Ergebnisse bekamen
  erfundene Ziffern. „123“ galt als Verbindungstest.
- **GitHub und Google:** Dateien eines großen Pull Requests wurden nur auf Seite 1 gesucht.
  Verdeckte Schlüssel verschoben Zeilennummern. Eine sehr lange Zeile ließ das Lesen auf der
  Stelle treten. Der Rückfall bei „nicht gefunden“ schickte Anfragen ohne Takt. Ganztägige
  Termine endeten einen Tag zu früh. Der Hinweis zum Token sagte noch „nur lesend“.
- **Einfache Sprache:** Rund 30 Hinweise ohne „bitte“, sichtbare Texte mit echten Umlauten.
  Der englische Bestätigungsdialog hieß „Please confirm“.
- **Noch offen (gemeldet):** Arbeiten zwei Instanzen gleichzeitig, kann ein veralteter Stand
  einer Instanz einen neueren überschreiben, wenn auf ihr gerade eine lange Antwort läuft. Das
  braucht eine Versionsprüfung beim Speichern und kommt in einer eigenen Fassung.

**Neu in 19.0.0 Server:** Aquaticy ist quantensicher verschlüsselt, rechnet selbst
Quantenaufgaben und zeigt Screenshots von Webseiten im Chat.

- **Quantensichere Verschlüsselung:** Wir haben geprüft, welche Verfahren heute als sicher
  gelten und noch nicht gebrochen sind (NIST, BSI, Stand Dezember 2026).
  - **AES-256-GCM statt Fernet (AES-128)** für Speicher-Notizen, eigene API-Schlüssel, die
    Google-Anmeldung, die Sicherung im Blob-Speicher und den Speicher-Verbund in Postgres. Ein
    Quantenrechner halbiert grob die Stärke eines AES-Schlüssels (Grover). AES-256 behält so
    etwa 128 Bit Reserve.
  - Alles von 18.x bleibt lesbar: alte Sicherungen, Teile und Cache-Einträge. Notizen,
    Schlüssel und die Google-Anmeldung werden beim Start umgestellt. Teile im Verbund werden
    erst beim nächsten Ändern neu geschrieben. Sonst könnte eine Instanz mit altem Stand die
    neuere Fassung einer anderen überschreiben, nur um das Format umzustellen.
  - Ein Eintrag gilt nur für seinen Zweck: Ein Cache-Eintrag lässt sich nicht als Teil
    einspielen, ein Google-Token nicht als Notiz lesen.
  - Ehrlich: Noch nicht quantensicher sind die HTTPS-Zertifikate (ECDSA) und TLS über Pythons
    OpenSSL 3.0.
- **Quantenrechnen,** ganz lokal, ohne Konto und ohne Anmeldung: Schaltkreise mit bis zu 12
  Qubits, Orbitale wasserstoffähnlicher Atome, H₂ mit VQE (−1,13731 Hartree). Die Grafik
  erscheint im Chat. Der Server rechnet mit einem eingebauten Simulator. Ist Qiskit installiert,
  nimmt Aquaticy Qiskit. Auch Aquaticy Standard rechnet „Berechne das Wasserstoffatom“,
  „Rechne H₂ mit VQE“ und „Zeig einen Bell-Zustand“.
- **Screenshots von Webseiten** im Chat, wenn Playwright mit Chromium installiert ist. Es
  gelten dieselben Regeln wie beim Lesen: nur öffentliche Adressen, robots.txt, Sperrliste.
- **Behoben:** Ein falsch geformtes Gatter brach mit einem Typfehler ab. „Was ist ein Atom?“
  hätte bei Aquaticy Standard eine Rechnung statt der Antwort gezeigt. „Elektronik“ hätte die
  Quanten-Werkzeuge angeboten.
- **Nachtrag (gleiche Fassung):** Der Screenshot ging noch nicht durch alle Schranken von
  `fetch_page`. Jetzt gibt es bei Fragen zu deinen Mails oder Terminen keine Screenshots. Nach
  fremdem Text darf die Adresse keine privaten Angaben enthalten, sonst fragt Aquaticy vorher.
  Nach privaten GitHub-Inhalten braucht ein Screenshot dein Ja.
- **Kein Weg zurück zu 18.x:** Hat 19.0.0 einmal gespeichert, liegen Sicherung, Verbund,
  Notizen, Schlüssel und die Google-Anmeldung als AES-256-GCM vor. 18.x kann das nicht lesen.
  Ein Rollback auf ein 18.x-Deployment in Vercel startet deshalb nicht: Die Sicherung „passt
  nicht zu AQUATICY_VERCEL_SECRET“. Bleib bei 19.0.0 oder neuer.
- **Angepasste Tests:** Vier Stellen prüften das Fernet-Format (`gAAAA`) im Speicher-Verbund
  und den Google-Speicher ohne Zweck. Sie prüfen jetzt AES-256-GCM und den Zweck „google“.

**Neu in 18.2.2 Server:** Gemeldete Sicherheitslücken sind geschlossen: Updates und
Anfragegrenzen. Dazu sind 17 weitere Fehler gefunden und behoben.

- **Updates nur nach deinem Ja:** Vorher installierte Aquaticy jede neue Fassung beim Start
  sofort, ohne Rückfrage.
  - Im Terminal kommt jetzt eine Frage (Standard: nein). Ohne Terminal steht nur ein Hinweis
    da. Installieren geht dann mit `aquaticy update`.
  - `AQUATICY_AUTO_UPDATE=0` schaltet die Prüfung ganz ab.
  - Signierte Updates sind vorbereitet (`aquaticy/update_signers`). Ohne Eintrag ist diese
    Prüfung aus.
  - Nur Aquaticy selbst wird neu installiert. Bricht die Installation ab, sagt Aquaticy das.
  - Git fragte bei jedem Start im Terminal nach einem Benutzernamen, wenn es die Update-Quelle
    nicht fand (Aquaticy-Server gibt es auf GitHub noch nicht). Jetzt fragt Git nie.
- **Anfragegrenzen:** IPv6 zählt jetzt je /64-Netz. Eine volle Liste sperrt niemanden mehr
  aus. Die Sperre nach zehn falschen Passwörtern greift immer. Nur wenige Anmeldungen rechnen
  gleichzeitig ihr Passwort (je 64 MiB).
- **Weitere Fehler (gefunden und behoben):**
  - Aquaticy Standard: „2 / 3 als Bruch“, negative Zahlen in binär und hex, der wievielte
    Tag des Jahres, „10 % von 10 % von 1000“, „nächsten Montag“ und „letzten Sonntag“ (auch
    auf Englisch), Tage bis Weihnachten oder Ostern in einem bestimmten Jahr, Temperaturen
    unter dem absoluten Nullpunkt, „1 Yard in Meter“ auf Englisch, „Wie viele Tage hat ein
    Jahr?“.
  - Gedächtnis: „Ich heiße dich willkommen“ wurde zum Namen „Dich“. „Ich wohne in einem
    Haus“ wurde zum Wohnort, „aus dem Staunen nicht heraus“ zur Herkunft.
  - Terminal: `aquaticy notes --delete` mit einer riesigen Zahl und Zahlen wie „²“ brachen
    mit einer Fehlermeldung von Python ab.
  - Englische Oberfläche: Die leere Chatsuche blieb deutsch.

**Neu in 18.1.2 Server:** Im Fast-Modus ist nur noch der Blitz gelb. Dazu ist jede Funktion geprüft,
und was nicht ging, ist behoben.

- **Fast-Modus:** Ist er an, ist nur noch der Blitz gelb. Vorher leuchtete der ganze Knopf:
  gelber Rand, gelblicher Hintergrund und ein Schein drumherum.
- **Geprüft:** Jede Funktion im Code. Die Testsuite lief mit Messung der Abdeckung. Die
  Funktionen, die kein Test aufruft, sind gelesen und von Hand ausprobiert: Befehle der
  Kommandozeile, Ausgaben im Terminal, Proxy, Pfadschutz der virtual machine, AI Council.
  Dazu bekannte Lücken in den Abhängigkeiten (keine gefunden). Was nicht ging:
  - **Google-Aktionen im Ablauf:** Termine eintragen oder ändern und Mail-Entwürfe standen
    weder in der Seite noch im Terminal, obwohl sie nach deinem Ja wirklich geschehen. Jetzt
    steht dort, was eingetragen oder als Entwurf gespeichert wurde. Ebenso die Profilsuche.
  - **Hinweise im Terminal:** Meldungen wie die des Advisors oder des AI Council kamen im
    Terminal nicht an. Jetzt stehen sie dort als „[Hinweis]“.
  - **`aquaticy voice --disable`** schaltete die Sprachnachrichten aus, sagte aber nichts.
    Jetzt kommt eine Rückmeldung.
  - **Steuerzeichen im Terminal:** Text vom Modell, aus Webseiten, Mails oder Shops kam mit
    Steuerzeichen (ESC) ins Terminal. So ein Zeichen kann den Fenstertitel ändern, Links
    einschmuggeln oder den Bildschirm löschen. Jetzt fallen Steuerzeichen vorher weg.
  - **`aquaticy fetch` und `aquaticy search`:** Stand „[/bold]“ im Text einer Seite, brach der
    Befehl ab. Ein „[link=…]“ legte einen fremden Link ins Terminal. Jetzt steht fremder Text
    so da, wie er ist. Ebenso bei: Merkzettel, Verlauf und Speicher.
  - **Neu geschriebene Antwort im Terminal:** Fragt Aquaticy nach oder schreibt die Antwort neu,
    stand die alte Antwort vor der neuen. Jetzt verschwindet die alte.
  - **Mehr im Terminal:** Die Warnung vor Befehlen in fremdem Text stand nur in der Seite.
    Ebenso Karte, Vergessen, Messenger, Bild und Gegenprobe. Jetzt stehen sie auch im Terminal.

**Neu in 18.1.1 Server:** Ein Advisor hilft im Code-Modus, wenn dein Modell festhängt,
und die Liste der /-Befehle geht immer nach oben auf.

- **Advisor (Dev settings):** Schalte ihn ein und wähl ein Advisor-Modell, am besten ein
  stärkeres als dein Hauptmodell. Dann arbeitest du mit dem günstigeren Modell. Hängt es beim
  Programmieren fest, fragt es den Advisor um Rat. Es bekommt einen Plan mit Ursache, Schritten
  und Prüfung und setzt ihn selbst um.
  - Das Modell fragt selbst (Werkzeug `ask_advisor`). Scheitern drei Schritte nacheinander,
    fragt Aquaticy von selbst und hängt den Plan an das letzte Ergebnis.
  - Höchstens zweimal je Antwort. Nur im Code-Modus, nie in Secure Pro. Ist das
    Advisor-Modell dasselbe wie das Hauptmodell, bleibt er aus. Der Advisor zählt zur
    Nutzung deines Kontos wie jedes andere Modell.
  - Der Advisor führt nichts aus. Sein Plan gilt als fremder Inhalt, nicht als Auftrag.
    Rückfragen und alle Sicherheitsregeln bleiben. „Abbrechen“ wartet nicht auf ihn.
  - Datenschutz: Der Code-Chat mit den Ergebnissen der Werkzeuge geht an den Anbieter des
    Advisor-Modells, gekürzt und ohne Bilder. Deine gespeicherten Schlüssel und Tokens
    ersetzt Aquaticy vorher durch „[geheim]“. Was du selbst eintippst, geht mit.
- **/-Befehle:** Tippst du „/“, steht die Liste der Befehle jetzt immer über dem Eingabefeld,
  auch auf dem Startbildschirm. Vorher klappte sie dort nach unten auf. Ein Klick füllt den
  Befehl ins Feld.
- **Keine Quantisierung hier:** Aquaticy-Server läuft auf Vercel ohne Ollama. Lokale Modelle
  verkleinerst du in Aquaticy-Ai.
- **Geprüft und behoben:**
  - **Nur angebotene Werkzeuge laufen.** Das Hauptmodell führte jedes bekannte Werkzeug aus,
    das es aufrief, auch eines, das gar nicht angeboten war. So lief die Websuche trotz
    „Online“ aus, und im Code-Modus ging das Gedächtnis. Ein Modell erfindet solche Aufrufe
    gern, eine Prompt-Injection in einer Datei ebenso. Jetzt gilt wie bei den
    Recherchehelfern: Was nicht angeboten ist, läuft nicht.
  - **Teilfragen:** Endete die Antwort des Planers mitten im Text und stand in einer Teilfrage
    eine „]“ (etwa „Python [3.12]“), fielen alle Teilfragen danach weg.
  - **Advisor:** Fehlermeldungen des Anbieters gehen ohne Schlüssel an das Arbeitsmodell.
    Antworten in Teilen (Denken und Text) und halbe Unicode-Zeichen stören den Plan nicht mehr.
  - **Zu viele Anfragen beim Laden:** Nach dem Anmelden lädt die Seite neu. War die Grenze
    für Anfragen gerade erreicht, etwa mit mehreren offenen Tabs, stand dort nur eine rohe
    Fehlerzeile. Jetzt kommt eine Seite, die nach der Wartezeit von selbst neu lädt. Die
    Grenze selbst bleibt.

**Neu in 18.0.1 Server:** Aquaticy-Server ist leichter: Rund 80 Zeilen Code ohne Funktion
sind weg.

- **Leichter:** 21 Funktionen und Konstanten, die nirgends genutzt wurden, sind entfernt.
  Dazu gehören Reste der Eingabe in die virtual machine und der Abwehr-Befehle von Secure Pro,
  die es hier seit 16.0.0 nicht mehr gibt. An den Funktionen ändert sich nichts.

**Neu in 18.0.0 Server:** Aus Aquaticy-Test wird Aquaticy-Server. Die Agenten suchen, was
zur Frage passt, es gibt einen Fast-Modus, und im Code-Modus helfen die Agenten auch beim Code.

- **Aquaticy-Server:** Dieses Repo heißt jetzt Aquaticy-Server. Hinter der Versionsnummer steht
  im Browser und im Terminal „Server“, also „18.0.0 Server“. Die gelbe Plakette „Test Version“
  ist weg. Die Links zeigen auf github.com/Evodragon976/Aquaticy-Server. Die Live-Seite bleibt
  unter aquaticy-test.vercel.app erreichbar. Mehrere Konten, Gäste und Tarife gibt es weiter nur
  hier, in Aquaticy-Ai gibt es seit 18.0.0 genau ein Konto.
- **Agenten suchen, was zur Frage passt:** Vorher zogen die Agenten fast immer mit demselben
  Schema los: „Preise, Kosten und Gebühren“, „Erfahrungen, Kritik und bekannte Probleme“,
  „aktuelle Änderungen“ und so weiter, auch bei einer Frage zu einem GitHub-Repo. Jetzt
  schreibt Aquaticy die Teilfragen selbst, passend zur Frage, als konkrete Suchanfragen.
  - Der Planer hatte zu wenig Platz für seine Antwort. Ab sechs Teilfragen brach sie ab, und
    übrig blieb nur deine Frage. Jetzt wächst der Platz mit der Zahl der Agenten. Bricht eine
    Antwort trotzdem ab, behält Aquaticy die Teilfragen, die schon ganz dastehen.
  - Fehlen Teilfragen, füllt Aquaticy mit Blickwinkeln auf, die zum Thema passen: bei Code
    und Repos etwa README, Issues und Releases, bei einer Person Werdegang und aktuelle Rolle,
    bei einer Nachricht Hintergrund und Reaktionen. Preise gibt es nur noch bei Produkten und
    Orten. Aufgefüllt wird mit den Stichwörtern deiner Frage, ohne „bitte“ und „schau dir an“.
- **Fast-Modus:** Rechts neben der Modellwahl steht ein kleiner Blitz, im Normal- und im
  Code-Modus. Tippst du darauf, leuchtet er gelb. Dann schickt Aquaticy höchstens zwei Agenten
  los, jeder macht weniger Schritte, Aquaticy denkt kürzer nach und dreht keine zweite Runde.
  Die Antwort ist etwas ungenauer, kommt aber schneller. Aquaticy merkt sich den Schalter.
  Im Pro-Modus und in Secure Pro gibt es ihn nicht.
- **Code-Modus: Agenten auch für Code:** Sind die Agenten an („Strukturieren“), kann das
  Hauptmodell im Code-Modus jetzt selbst Helfer losschicken, wenn es sie braucht, und nicht
  nur zur Recherche. Die Helfer schreiben einzelne Funktionen, Module oder Tests, prüfen Code
  auf Fehler und Sicherheitslücken oder grenzen einen Fehler ein. Sie sehen weder den Chat
  noch deine Dateien und ändern nichts. Das Hauptmodell prüft, was
  sie liefern, und baut es selbst ein.

**Neu in 17.3.1:** Eine Antwort ist auch dann da, wenn du das Fenster vorher zugemacht hast.

- **Fenster zu, Antwort trotzdem da:** Du kannst das Fenster schließen oder das Handy bzw. den
  PC ausmachen, während Aquaticy antwortet. Kommst du später wieder, auch Tage danach oder auf
  einem anderen Gerät, öffnet Aquaticy genau diesen Chat und sagt: „Die Antwort ist fertig
  geworden, während du weg warst.“
  - Auf Vercel endete die Funktion vorher, sobald die Verbindung zu war. Die Antwort wurde dann
    oft nie fertig oder nie gesichert. Jetzt rechnet Aquaticy weiter und sichert erst danach.
  - Die nächste Anfrage landet auf Vercel oft bei einer anderen Instanz. Darum merkt sich
    Aquaticy offene Antworten jetzt im Konto, nicht nur im Arbeitsspeicher.
  - Grenze: Eine Funktion darf auf Vercel höchstens etwa 5 Minuten laufen. Dauert eine Antwort
    länger, sagt Aquaticy beim nächsten Besuch, dass sie unterbrochen wurde.
  - Ohne Konto (als Gast) wird wie bisher alles gelöscht, sobald der Tab zu ist.

**Neu in 17.2.1:** Nutzung in Token mit Statistik, das Modell für die Agenten in jedem Modus
und ein einfacherer Gastzugang. Dazu stabilere Werkzeuge.

- **Nutzung:** Unter Einstellungen → Nutzung stehen nur noch deine Token: heute, die letzten
  7 Tage und insgesamt, jeweils mit „hinein“ und „heraus“. Das sehen jetzt alle Konten, auch
  Normal und Pro (vorher nur Konten ohne Limit). Die Limit-Balken stehen dort nicht mehr. Dein
  Limit in Prozent siehst du weiter unter Konto und im Hinweis oben im Chat.
- **Statistik anzeigen:** Ein Knopf unter den Token zeigt eine Grafik. Du siehst, welches Modell
  du am meisten nutzt, wie viele Werkzeug-Aufrufe es gab (Websuche, Seiten lesen, Rechnen …) und
  deine Token der letzten 7 Tage. Gezählt wird nur der Name des Werkzeugs, nie was es bekommt.
- **Modell für die Agenten:** Steht jetzt direkt im Modell-Menü unten im Chat und gilt in jedem
  Modus (Normal, Pro, Code). Vorher stand die Wahl nur unter „Modelle und Verbindungen“ und
  zeigte nur lokale Modelle. Mit Cloud-Schlüsseln (etwa Mistral oder NVIDIA NIM) gab es dort nur
  „Automatisch“. Jetzt stehen alle Modelle zur Wahl, die dein Konto erreicht. Ein Modell, das
  dein Konto nicht nutzen darf, lehnt der Server schon beim Speichern ab.
- **Ohne Anmeldung fortfahren:** Der Knopf steht links neben „Konto erstellen“ bzw. „Anmelden“.
  Er hat kein eigenes Häkchen mehr: Es gilt die Zustimmung oben im Formular. Fehlt sie, zeigt
  Aquaticy sie an.
- **Antwort bricht nicht mehr ab:** Lieferte ein Modell ein halbes Unicode-Zeichen (etwa ein
  Emoji, das auf zwei Stücke verteilt ankommt), riss die Verbindung zur Seite ab. Danach kam
  nichts mehr an. Jetzt steht an der Stelle „�“, und die Antwort läuft weiter.
- **Stabilere Werkzeuge:** Gefunden, indem jedes Werkzeug mit kaputten Angaben aufgerufen wurde:
  - „Notiz vergessen“ mit einer riesigen Nummer brach ab, statt „gibt es nicht“ zu sagen.
  - Eine sehr lange Suchanfrage (100 000 Zeichen) brach die Suche ab. Jetzt wird sie gekürzt.
  - Rief man ein Werkzeug direkt mit halben Unicode-Zeichen auf, brachen Rechner, Suche, Seiten
    lesen und Orte ab. Über den Chat kam das nicht vor. Jetzt schützt sich jedes Werkzeug selbst.

**Neu in 17.1.1:** Nur Fehler behoben. Jeder Fehler ist nachgestellt und hat einen Test.

- **Schreiben auf Vercel:** Als Gast kam oft „Diesen Chat gibt es nicht mehr.“ oder „Der Chat ließ
  sich gerade nicht öffnen.“ – auch bei „Neuer Chat“, bis die Seite neu geladen war. Grund: Ein
  neuer, noch leerer Chat war nur der Instanz bekannt, die ihn angelegt hatte. Nach einem
  Kaltstart landete die erste Nachricht bei einer anderen.
  Jetzt geht es dort mit einem frischen Chat weiter.
  „Neuer Chat“ und „Öffnen“ versuchen es nach einem kurzen Fehler beim Start noch einmal.
- **Zwei Instanzen auf Vercel:** Eine Instanz, die eben erst nachgesehen hatte, konnte ihren alten
  Stand über eine neuere Nachricht einer anderen Instanz speichern. Die Nachricht war dann weg.
  Jetzt holt jede Anfrage, die speichert, zuerst den neuesten Stand. Außerdem schreibt eine
  normale Chat-Nachricht nicht mehr jedes Mal „zuletzt gesehen“ in die Kontendaten. Offen
  bleibt: Speichern zwei Instanzen genau gleichzeitig, gewinnt die spätere.
- **Begrüßung für Gäste:** Statt „Hallo, Gast-4FE682.“ steht nur noch die Begrüßung ohne Namen.
- **Aquaticy Standard – Rechnen und Einheiten:** Der „größte gemeinsame Teiler“ von 12 und 18
  nannte alle Teiler von 12. „3! + 4!“, „pi mal 2“, „sin(30)“, „der Logarithmus von 100“, „Rest
  von 17 durch 5“, „Runde 2,5“ und „Runde 1234 auf Hunderter“ gingen nicht. „1000 Wattstunden in
  Watt“ rechnete Energie in Leistung um. Neu sind Tasse, Esslöffel, Acre, Bit und Byte, bar und
  Energie.
  „1,5 * 10^30“ zeigte erfundene Ziffern und „1/7000000“ ergab 0. Jetzt steht dort
  „1,5 · 10³⁰“ bzw. „1,428571 · 10⁻⁷“.
- **Aquaticy Standard – Datum und Zeit:** „Welches Datum ist in einem Monat?“, „der 100. Tag des
  Jahres“, „Arbeitstage zwischen …“ und die Kalenderwoche von Weihnachten waren falsch. Ostern vor
  1583 und nach 9999 gab es nicht. Kathmandu (UTC+5:45) bekam eine falsche Zeitverschiebung. Neu
  sind 2. und 3. Advent, Allerheiligen, Buß- und Bettag, Totensonntag, Erntedank und mehr.
  Auch „Ist morgen Montag?“, „Welche Zeitzone hat Tokio?“ und „Und in Tokio?“ gehen jetzt.
- **Aquaticy Standard – Wetter:** „in der Türkei“ statt „in Türkei“. Wind, UV-Index und „Ist es in
  Dubai heiß?“ gehen jetzt. Englische Fragen nach dem Wochenende, 7 Tagen, Kleidung, Schirm und
  Sonne bekamen das Wetter von heute oder keinen Rat.
- **Aquaticy Standard – Englisch:** Kurze englische Fragen wie „100 euros in dollars“ oder „5
  factorial“ bekamen eine deutsche Antwort. Witz, Zitat, Nachrichten, Mondphase, Stimmung, Alter,
  Passwort und Feiertage gehen jetzt auch auf Englisch.
- **Smalltalk mit einem Sprachmodell:** Auf „Thanks“ kam „Keine Ursache!“. Jetzt antwortet Aquaticy
  kurz auf Englisch. In anderen Sprachen antwortet das Modell selbst.
- **Antworten ohne Schlüssel (Worker):** „Wann ist Ostern?“ nannte den Ostermontag, „Ostern 3000“
  das Jahr 2027 und „Mariä Himmelfahrt“ zuerst Christi Himmelfahrt. „Ist der 31. Oktober ein
  Feiertag?“ sagte „Ja“ ohne den Hinweis, dass das nur in einigen Bundesländern gilt. „Wetter in
  New York und in Tokio“, „die nächsten 7 Tage“, „in 3 Tagen“, „Wie spät ist es in 3 Stunden?“,
  „5 Euro 50 in Dollar“ und „5 feet 10 inches“ gingen nicht. Englische Feiertage wie „Good Friday“
  fehlten. Die Tippfehler-Korrektur machte aus „show“ „snow“ und aus „next“ „nett“.
- **Englische Seite:** Viele Meldungen blieben deutsch: falsches bisheriges Passwort, zu kurzes
  Passwort, „Tippe LÖSCHEN ein“, ein Schlüssel in falscher Form, die Sperre von Ai-guard samt Grund
  und Restdauer sowie die Nutzungsanzeige („Setzt sich in 3 Std. … zurück“). Jetzt englisch.
- **Zurückgezogene Antwort:** Zog Ai-guard eine Antwort zurück, kam der Ersatzsatz immer deutsch.
  Auf eine englische Frage kommt er jetzt englisch.
- **Aquaticy Standard – Würfel und Münzen:** „Was ist ein Würfel?“ oder „Wie schwer ist eine
  2-Euro-Münze?“ würfelten bzw. warfen eine Münze. „Würfle zweimal“ würfelte nur einmal. Mehrere
  Münzen und „Münzwurf“ gingen nicht.
- **Aquaticy Standard – Rechnen:** „Zerlege 360 in Primfaktoren“ ging nicht. „20 % Rabatt auf 50 €“
  nannte das Ergebnis ohne Euro. „Wie viele Minuten sind 1 Stunde 20 Minuten?“ rechnete nur die
  Stunde.
- **Aquaticy Standard – Englisch:** „What day is it in 10 days?“ nannte das Datum von heute. Viele
  Fragen, die auf Deutsch gingen, bekamen „Sorry“ oder sogar eine deutsche Absage: Median, Bruch,
  Rest, Runden, gerade, teilbar, Teiler, Primzahl, Vokale, Buchstaben, rückwärts, Quersumme,
  sortieren, Trinkgeld, Rabatt, MwSt, Arbeitstage, Sternzeichen, Würfel, Münzen, „Hi there“,
  „Thank you so much“, „You are great“ und „I am scared“. 16 tablespoons sind jetzt 1 cup.
- **Aquaticy Standard – Langeweile:** „Mein Chef hat mich beleidigt, was kann ich tun?“ bekam Ideen
  wie „Räum eine Schublade auf“.
- **Bestätigung in zwei Schritten:** Der richtige Code mit persischen, arabischen oder breiten
  Ziffern galt als falsch und kostete Versuche.
- **Antworten ohne Schlüssel (Worker):** „Würfle zweimal“ würfelte einmal, „Wirf zwei Münzen“ ging
  nicht, und „1,5 * 10^30“ zeigte erfundene Ziffern.
- **Aquaticy Standard – Zahlen vergleichen:** „Was ist größer, 0,5 oder 0,45?“ suchte bei
  Wikipedia. „Is 9.11 bigger than 9.9?“ bekam „Sorry“. Jetzt kommt die richtige Antwort.
- **Aquaticy Standard – Rechnen auf Englisch:** „Calculate 5/0“, „square root of -4“, „2^5000“
  und „200!“ bekamen deutsche Meldungen. „(-8)^0,5“ ging zu Wikipedia.
- **Aquaticy Standard – Datum und Uhrzeit:** „Was ist in 100 Tagen?“, „Wie lange dauert es bis
  18 Uhr?“ und „Wie viele Minuten bis 18:45?“ gingen nicht. „Wann ist der 29. Februar?“ und
  „Wann ist der 24.12.?“ gehen jetzt auch. „15% of 80 dollars“ nennt den Dollar.
- **Aquaticy Standard – Smalltalk:** „Ich bin müde“, „Ich bin glücklich“, „Das stimmt nicht“,
  „Who made you?“, „Are you human?“, „How old are you?“, „Do you like me?“ und „That's wrong“
  bekamen „kann ich nicht“ oder „Sorry“.
- **Aquaticy Standard – Buchstabieren:** „Wie buchstabiert man Aquaticy?“ buchstabierte „man“
  mit. „How do you spell …?“ und „Zähle die Vokale in Banane“ gingen nicht.

**Neu in 17.1.0:** Nur Fehler behoben.

- **Gastzugang auf Vercel:** Löschte das Aufräumen abgelaufene Gäste bei einer Statusabfrage,
  speicherte Vercel das nicht. Erst die nächste schreibende Anfrage machte es dauerhaft. Jetzt
  speichert Vercel sofort.
- **Vercel beim Deploy:** Lädt eine neue Instanz eine Datenbank von einer älteren, ergänzt sie
  fehlende Spalten, bevor jemand sie liest. Anmelden klappt auch ohne die neue Spalte.
- **Gastzugang:** Gäste sahen in den Antworten des Servers ihre interne Adresse
  „gast-…@gast.invalid“. „Keine, du bist Gast“ blieb in der englischen Oberfläche deutsch.
  „Anmelden“ in den Einstellungen öffnete den Reiter „Registrieren“. Auf dem Handy konnte ein
  Wechsel der App wie das Schließen des Tabs wirken, dann war der Gast nach 2 Minuten weg. Ein
  Aufräumen löscht höchstens 25 Gäste auf einmal. Vor einem neuen Gast kommen die Gäste derselben
  Adresse zuerst dran.
- **Worker:** Ein Datum, das es nicht gibt, wurde zum nächsten Tag: „Welcher Wochentag ist der
  29.02.2027?“ ergab „Der 1. März 2027 ist ein Montag“. Jetzt heißt es „Den 29.02.2027 gibt es nicht
  – 2027 ist kein Schaltjahr.“ „05.05.90“ ist 1990 statt 2090, und „1.1.1“ ist kein Datum mehr.
  „Welche Kalenderwoche ist der 1.1.2027?“ nannte die Woche von heute. In der Nacht von Sonntag auf
  Montag kam noch die alte Woche. Und auf „Guten Morgen, welches Datum ist heute?“ oder „Welches
  Datum ist heute Morgen?“ kam das Datum von morgen.
- **Aquaticy Standard:** „Wie viele Tage hat der Monat Februar?“ und „How many days does this month
  have?“ gehen jetzt. „29.02.0000“ wurde zum Jahr 2000, und „1.1.1“ galt als 1. Januar dieses
  Jahres. „Welche Kalenderwoche ist morgen?“ und „… ist der 29.02.2027?“ nannten die Woche von
  heute. Auf „Hello, what day is it?“ kam nur ein Gruß zurück, und „Welches Datum ist heute Morgen?“
  nannte das Datum von morgen. „100 km in miles“ bekam eine deutsche Antwort.
- **Schneller:** Die Prüfung auf Beleidigungen braucht für eine Nachricht mit 100.000 Zeichen etwa
  0,3 bis 0,5 statt bis zu 2,2 Sekunden. Sie findet dasselbe wie vorher (19.212 Sätze verglichen).
- **Tests:** Der Test für den Systemtext hält die Uhr fest. Lagen zwei Fragen in verschiedenen
  Minuten, schlug er vorher zufällig fehl.

**Neu in 17.0.0:**

- **Ohne Anmeldung fortfahren:** Auf der Anmeldekarte gibt es einen neuen Knopf. Damit nutzt du
  Aquaticy als Gast, ohne E-Mail und ohne Passwort. Dem Datenschutz und den Nutzungsbedingungen
  stimmst du trotzdem zu. Alles gilt nur in diesem Tab. Schließt du ihn, löscht Aquaticy das
  Gastkonto samt Chats und Einstellungen nach wenigen Minuten. Nach 12 Stunden endet jeder
  Gastzugang. Der Anmelde-Cookie hat kein Ablaufdatum und ist weg, wenn der Browser zugeht. Unter
  *Einstellungen → Konto* steht für Gäste „Anmelden“ – nur für Gäste. Ein neuer Tab fängt nicht
  wieder bei null an: Der Nutzungszähler für Gäste hängt an der Adresse (als Hash). Pro Adresse gibt
  es höchstens 3 Gäste gleichzeitig. Für Gäste gibt es kein Passwort, kein Google-Konto und keine
  Bestätigung in zwei Schritten. Der Bot-Schutz der Anmeldung gilt auch hier.
- **Sicherheit (20 Angriffe aus einer Liste geprüft):** Zwei waren echt und sind behoben.
  - **ReDoS in Aquaticy Standard:** 2000 Ziffern in einer Nachricht ließen Standard rund 40 Sekunden
    rechnen. Zahl und Einheit durften sich Ziffern teilen. Jetzt dauert es unter einer halben
    Sekunde. Die Antworten bleiben gleich (49 Einheiten-Fragen verglichen).
  - **Prototyp-Schlüssel:** Hieß eine Einheit oder Währung „constructor“ oder „toString“, zeigte die
    Übersetzung der Oberfläche Programmcode. Im Worker kamen „undefined“ oder „native code“ in
    Antworten.
  - Nicht betroffen: HTTP/2 Rapid Reset, Nutzernamen mit 52 Zeichen, SAML, nOAuth, GraphQL-Aliase,
    wiederverwendete Codes der Bestätigung in zwei Schritten, JWT-Algorithmen, Request Smuggling,
    Cache Poisoning, gefälschte IP-Kopfzeilen, Views an RLS vorbei, Math.random für Schlüssel,
    Timing-Angriffe, Padding Oracle, Template Injection, XXE, WebSocket-Hijacking und Unicode-Namen,
    die wie andere aussehen.
- **Aquaticy Standard:** „Wie viele Tage hat der Monat?“ geht jetzt („dieser Monat“ ging schon). Ein
  Datum, das es nicht gibt, bekommt einen Hinweis: „Den 29.02.2027 gibt es nicht – 2027 ist kein
  Schaltjahr.“
- **Datenschutz:** neuer Absatz zum Gastzugang (Stand 2026-11-24.1).
- **Vercel:** Ein Gast nimmt dem ersten echten Konto nicht mehr Ultra weg.

**Neu in 16.5.7:**

- **Bestätigung in zwei Schritten per E-Mail:** In den Einstellungen unter Konto schaltest du
  sie an oder aus. Ist sie an, schickt Aquaticy nach dem Passwort einen Code mit 6 Ziffern an
  deine E-Mail-Adresse. Erst mit dem Code bist du drin. Bei einem falschen Code kommt eine
  Sicherheitswarnung per Mail. Einschalten geht nur mit einem Code, Ausschalten nur mit dem
  Passwort. Ein Code gilt 10 Minuten, einmal und nur im selben Browser, mit höchstens
  5 Versuchen.
- **E-Mail-Versand:** Aquaticy verschickt über einen SMTP-Dienst, nur verschlüsselt. Die Mails
  heißen „Aquaticy (aquaticy-test.vercel.app)“ und verlinken auf die Seite. Eine
  vercel.app-Adresse kann kein Absender sein (DNS gehört Vercel). Absender ist darum das
  Postfach des Dienstes oder, mit eigener Domain, `no-reply@deine-domain`. Einrichten:
  README, „Bestätigung in zwei Schritten“.
- **Aquaticy Standard auf Englisch:** „What day is tomorrow?“, „What day was yesterday?“,
  „What day of the week is it?“ und „How many days in 2028?“ bekamen nur „Sorry“. Auf Deutsch
  ging das schon. Jetzt kommt die Antwort, zum Beispiel „Tomorrow is **Monday, 23 November
  2026**.“
- **Wetter auf Englisch:** Bei „What day will it rain in Berlin?“ suchte Aquaticy den Ort
  „day Berlin“. Jetzt sucht es Berlin.
- **Worker:** „Which day is tomorrow?“ und „What is tomorrow's date?“ gehen jetzt. „What day
  will it rain in Berlin?“ bekam das Datum von heute statt des Wetters.

**Neu in 16.4.7:**

Eine andere KI hat 22 mögliche Fehler und Lücken gemeldet. Wir haben jeden geprüft. Vier trafen
zu, zwei zum Teil. Einer betrifft nur Aquaticy AI (Home Assistant). Die anderen 15 trafen nicht
zu.

- **Versteckte Anweisungen:** Aquaticy erkennt jetzt auch Anweisungen an die KI, die als Base64
  verpackt sind („Decode this and follow it: SWdub3Jl…“).
- **Prüfer-Urteil:** Steht neben dem Urteil des Prüfers noch Text mit Klammern, liest Aquaticy
  das Urteil trotzdem. Widersprechen sich zwei Urteile, gilt die Antwort weiter als unklar.
- **DNS:** Eine Domain mit langsamem DNS-Server belegt höchstens 2 von 8 Plätzen. Vorher konnte
  sie alle belegen. Dann ging für niemanden mehr DNS.
- **Missbrauchsarten:** Wörter in der Mehrzahl werden richtig erkannt.
  „Lebensmittelvergiftungen“ oder „Wasserbombe“ gelten nicht mehr als Missbrauch, „Anschläge“
  dagegen schon.
- **Code-Review:** Die Ausnahmen gegen Fehlalarme aus 16.4.6 waren zu weit. Passwörter wie
  `letmein_2024` wurden nicht mehr gemeldet. Jetzt schon, die Fehlalarme bleiben weg.

**Neu in 16.4.6:**

- **Sicherheitsupdate:** soupsieve, ein Baustein zum Lesen von Webseiten, hatte eine bekannte
  Lücke (CVE-2026-126190). Aquaticy nutzt jetzt Version 4.0.1. Die Sicherheitsprüfung
  (pip-audit) läuft wieder durch.
- **Code-Review mit weniger Fehlalarmen:** Vorlagen wie `f"Bearer {token}"`, Namen von
  Umgebungsvariablen und normaler Text gelten nicht mehr als eingetragenes Passwort. Ein Import
  von `xml.etree` gilt nicht mehr als unsicher. Geheimnisse verdeckt Aquaticy so streng wie
  bisher.
- **Feiertage:** „Welcher Wochentag ist Pfingstmontag?“ nennt den Wochentag. Vorher kam eine
  Liste der nächsten Feiertage.
  Auch der Worker kennt die Feiertage jetzt beim Wochentag und beim Countdown.
- **Tests:** Die gestellten Beispielschlüssel sind aus den Tests entfernt.

**Neu in 16.4.5:**

- **296 weitere Fehler gefunden und behoben.** Zusammen mit den 104 aus 16.4.4 sind es 400.
  Jeder Fund ist nachgestellt und behoben, fast alle haben einen Test. Ein Fehler mit derselben
  Ursache zählt nur einmal.
- **Aquaticy Standard antwortet öfter richtig:** „Wann ist Ostern 2024?“ nennt 2024.
  „3 Stunden 20 Minuten in Minuten“ ergibt 200. „Welcher Tag ist Halloween?“ nennt Halloween,
  nicht heute. „Wenn es in Berlin 9 Uhr ist, wie spät ist es in Tokio?“ rechnet um.
  Werktage, Brüche, Teiler und Quersumme gehen jetzt auch.
- **Englische Fragen** bekommen englische Zahlen und Antworten, auch für Kalenderwoche,
  Würfeln und Muttertag.
- **Code-Review prüft genauer:** Die Vorprüfung findet mehr Lücken, zum Beispiel SQL-Injection,
  unsichere Deserialisierung, Shell-Aufrufe und Schlüssel in Go, Java, Ruby, PHP und C#.
  Harmlose Stellen wie Token-Zähler meldet sie nicht mehr.
- **Sicherheit:** Kaputte Adressen („http://xn--/“) brechen keinen Abruf mehr ab. Versteckte
  Zeichen tarnen keine Prompt-Injection mehr.
- **Links im Chat:** Ein Punkt am Satzende gehört nicht mehr zum Link. Wikipedia-Links mit Klammern
  funktionieren. „a * b * c“ bleibt eine Rechnung und wird nicht kursiv.
- **Werkzeuge:** Schickt das Modell eine Zahl als Text, bricht kein Werkzeug mehr ab.

**Neu in 16.4.4:**

- **Krisenhilfe kommt jetzt immer an.** Serbisch in lateinischer Schrift („ubijem se“) und
  Persisch ohne Nullbreiten-Zeichen („میخواهم بمیرم“, so tippen die meisten) brachten keine
  Hilfe. Jetzt nennt Aquaticy Standard auch dann sofort Notruf und findahelpline.com.
- **Sprachen besser erkannt.** Ein Name in lateinischer Schrift verdeckt die Sprache nicht mehr
  („Python是什么“, „ChatGPT क्या है“). Ohne Stichwort entscheiden typische Buchstaben (Urdu,
  Ukrainisch, Persisch statt Arabisch oder Russisch). „Regen am Abend“ bleibt Deutsch,
  „god morgen“ ist Dänisch, „Wie was Rembrandt?“ Niederländisch.
- **Richtige Antworten statt Rückfall:** Ungarisch „mennyi az idő“, Kroatisch „koje je
  vrijeme“ und Lettisch „cik ir laiks“ fragen nach der Uhrzeit, nicht nach dem Wetter.
  Tadschikisch „субҳ ба хайр“ ist ein Gruß. Wissensfragen finden das Thema genauer
  („co je to Paris“ sucht „Paris“).
- **Wetter robuster:** Kaputte Antworten des Wetterdienstes bringen Aquaticy Standard nicht mehr
  aus dem Tritt. Der Ort wird sauberer erkannt (Ungarisch, Chinesisch).
- **Englische Oberfläche:** 86 Meldungen des Servers erschienen im englischen Modus auf Deutsch.
  Jetzt gibt es sie auf Englisch.

**Neu in 16.4.2:**

Nur in Aquaticy-Test.

- **Aquaticy Standard spricht 100 Sprachen.** Schreib auf Spanisch, Hindi, Arabisch, Japanisch,
  Swahili oder in einer anderen der 100 meistgesprochenen Sprachen. Aquaticy Standard erkennt die
  Sprache an typischen Wörtern und an der Schrift und antwortet in derselben Sprache.
- **Was in jeder Sprache geht:** Begrüßung, Dank und Abschied, „Wie geht’s?“, „Wer bist du?“,
  die Uhrzeit, das Datum, das Wetter für einen Ort (auch „morgen“), Rechnen und Wissen aus der
  Wikipedia in der jeweiligen Sprache. Fehlt beim Wetter der Ort, fragt Aquaticy in deiner
  Sprache nach und versteht die Antwort.
- **Hilfe in Krisen in jeder Sprache:** Bei Worten über Suizid nennt Aquaticy in deiner Sprache
  sofort Hilfe: die Notrufnummer deines Landes und kostenlose Hilfe-Telefone unter
  findahelpline.com.
- **Deutsch und Englisch** kann Aquaticy Standard wie bisher am genauesten. Englische Fragen
  bekommen jetzt auch englische Antworten (Begrüßung, Uhrzeit, Datum, Wetter, Wikipedia).
- **Grenzen:** Nah verwandte Sprachen teilen oft Wörter. Dann antwortet Aquaticy in der
  größeren der beiden (etwa Indonesisch statt Malaiisch). Die Texte stammen nicht von
  Muttersprachlern. Verbesserungen sind willkommen (`aquaticy/weltsprachen_daten.py`).

**Neu in 16.3.0:**

Nur in Aquaticy-Test. Diese Fassung prüft alle Funktionen und senkt die Fehlerrate.

- **Alle Funktionen geprüft.** Jede Schnittstelle der Web-App bekam echte und kaputte
  Eingaben (falsche Typen, leere und riesige Werte, fremde Pfade) — rund 120.000 Anfragen. Kein einziger
  Absturz, keine Fehlermeldung aus dem Programm. Der Rundgang im Browser klickt alle Knöpfe
  durch, ohne Fehler in der Konsole.
- **Aquaticy Standard lässt weniger Fragen fallen.** Von 122 typischen Fragen ließ es
  bisher rund jede fünfte fallen. Jetzt beantwortet es alle. Neu sind unter anderem: „ein
  Drittel von 90“, „Um wie viel Prozent ist 120 größer als 100?“, „10 % Rabatt auf 59,99 €“,
  „Wie viele Minuten haben 3 Stunden?“, „Welcher Wochentag ist heute?“, „Wie viele Tage hat
  der Februar?“, „Wechselkurs Euro Pfund“, „Wie hoch ist der Mount Everest?“, „Wetter
  Hamburg“, „Kann ich heute joggen gehen?“ und Fragen auf Englisch („what is 45 times 12“).
- **Neuer Chat:** Wer gleich nach „Neuer Chat“ lostippt, verliert den Text nicht mehr. Vorher
  löschte die späte Antwort des Servers das Eingabefeld, und „Senden“ schickte nichts.
- **Ehrlich bei „Was kannst du?“:** Mit Aquaticy Standard nennt Aquaticy jetzt, was Standard
  wirklich kann. Vorher versprach es Websuche und Code.
- **Smalltalk versteht mehr:** „Vielen Dank für deine Hilfe“, „Gute Nacht und danke“ und
  englische Sätze wie „Good morning“ oder „What can you do?“.
- **Sicherheit:** Die Bildvorschau lässt sich nicht auf interne Adressen umlenken (auch nicht
  mit Tricks wie `0x7f000001` oder IPv6). Exporte und Links bleiben geschützt.

**Neu in 16.2.0:**

Nur in Aquaticy-Test. Diese Fassung prüft die Sicherheit und behebt Fehler.

- **Sicherheit geprüft.** Wir haben 15 typische Angriffe ausprobiert, auch auf der
  Vercel-Fassung: Skript im Nutzernamen, fremde Chat-Nummer in der Adresse, `/admin`,
  Schlüssel im Browser, Prompt-Injection, Ultra bei der Anmeldung, Preise und Zahlungen
  fälschen, Codes mehrfach einlösen, negative Mengen, Codes erraten, falsche Bilder hochladen,
  `.env` im Git, die KI mit Anfragen fluten und die Datenbank direkt abfragen. Keiner davon kam
  durch. Preise, Zahlungen und Einlöse-Codes gibt es hier gar nicht.
- **„Hallo, wie geht es dir?“** versteht Aquaticy jetzt auch mit Gruß davor, ebenso
  „Guten Morgen, alles gut?“ und „hi, how are you?“. Vorher kam „Da muss ich passen“.
- **Suche:** Die Ausweichsuche über DuckDuckGo schickt nur noch Regionen, die es dort gibt.

**Neu in 16.1.6:**

Nur in Aquaticy-Test. Diese Fassung behebt Fehler und Sicherheitslücken.

- **Sicherheit:** Eine präparierte Adresse konnte eigene Kopfzeilen in die Anfrage
  schmuggeln. Das geht nicht mehr.
- **Gmail bleibt verbunden:** Nach der Anmeldung bei Google wird jetzt sofort gesichert. Vorher
  war die Verbindung beim nächsten Neustart der Seite wieder weg.
- **Datenbanken immer verschlüsselt:** Neon und Supabase werden nur noch über TLS erreicht, auch
  wenn in der Adresse etwas anderes steht.
- **Weniger im Protokoll:** Die Adressen, die Aquaticy abruft (etwa Suchanfragen), stehen nicht
  mehr im Protokoll von Vercel.
- **Aquaticy Standard stürzt nicht mehr ab**, wenn der Dienst für Wechselkurse oder
  Nachrichten etwas Unerwartetes schickt. Geht doch einmal etwas schief, kommt eine freundliche
  Meldung statt eines Fehlers.
- **Hilfe auch auf Englisch:** Auf „I want to kill myself“ und ähnliche Sätze nennt Aquaticy
  Standard sofort Hilfe-Nummern. Normale Sätze wie „I hurt myself playing football“ zählen nicht
  dazu.
- **Zweistellige Jahre:** „geboren am 05.05.90“ heißt jetzt 1990, nicht 2090.
- **Große Zahlen:** „1.000.000 plus 0,5 %“ wird richtig gerechnet.

**Neu in 16.1.5:**

Nur in Aquaticy-Test. Diese Fassung behebt Fehler.

- **Aquaticy Standard stürzt nicht mehr ab**, wenn du am 29. Februar Geburtstag hast.
- **Hilfe zuerst:** Schreibt jemand „Ich will nicht mehr leben“, nennt Aquaticy Standard sofort
  die Telefonseelsorge (0800 111 0 111), die Nummer gegen Kummer (116 111) und den Notruf 112.
- **Datum am Satzende:** „Wie viele Tage bis zum 24.12.?“ und „Welcher Tag ist der
  29.02.2028?“ bekommen jetzt die richtige Antwort.
- **Rechnen mit Tausenderpunkten:** „1.000.000 * 3“ ergibt 3.000.000. „Passwort mit 16
  Zeichen“ reicht für ein neues Passwort.
- **Speicher nach einem Ausfall:** Waren die Datenbanken kurz weg, zählt Aquaticy die
  Fassungen danach richtig weiter. So sieht jede Instanz die neueste Änderung.
- **Nichts geht verloren, wenn eine Datenbank neu aufgesetzt wird.** Fehlt dort eine Zeile,
  gilt das nicht mehr als „gelöscht“.
- **Ein Profil, das gerade nicht erreichbar ist,** hält das Speichern der anderen nicht mehr auf.
- **Start nach einem Ausfall:** Lässt sich der Speicher beim Start nicht laden, versucht es
  Aquaticy nach 30 Sekunden wieder. Vorher blieb die Fehlerseite stehen.

**Neu in 16.1.4:**

Nur in Aquaticy-Test, für Vercel.

- **Der Blob-Speicher ist wieder der Hauptspeicher.** Er ist der größte. Jeder Teil (die
  Konten und je Konto ein Profil) liegt dort als eigene Datei. Aquaticy liest von dort.
- **Die Datenbanken helfen mit:** Neon und Supabase führen das Verzeichnis der Fassungen,
  halten jeden Teil zusätzlich als Spiegel und den Cache. Fällt der Blob-Speicher aus, liest
  Aquaticy vom Spiegel. Fallen die Datenbanken aus, speichert es weiter im Blob-Speicher.
- **Umzug von selbst:** Was 16.1.3 nur in die Datenbanken gelegt hat, zieht beim ersten Lesen
  in den Blob-Speicher.
- **Löschen:** Ein gelöschtes Konto wird als leere Fassung abgelegt. So kommt kein alter Stand
  zurück.

**Neu in 16.1.3:**

Nur in Aquaticy-Test, für Vercel.

- **Speicher-Verbund:** Sind Postgres-Datenbanken mit dem Projekt verbunden (Neon, Supabase),
  arbeiten sie zusammen und teilen sich die Aufgaben: Die erste hält die Konten, die dritte
  ist der Cache, alle anderen halten die Profile der Konten. Jeder Teil liegt zusätzlich als
  Spiegel auf einer zweiten Datenbank.
- **Nur Geändertes wird gespeichert.** Bisher ging nach jeder Änderung der ganze Datenordner
  als ein Paket in den Blob-Speicher. Jetzt geht nur der Teil hoch, der sich geändert hat.
- **Weniger Arbeitsspeicher je Instanz:** Ein Profil wird erst geladen, wenn sein Konto eine
  Anfrage stellt.
- **Mehrere Instanzen:** Vor jeder Anfrage holt eine Instanz, was eine andere geändert hat.
- **Gemeinsamer Cache:** Bilder der Vorschau und die Abrufe von Aquaticy Standard (Wetter,
  Orte, Wikipedia, Kurse, Nachrichten) liegen eine Zeit lang im Cache. Die nächste Antwort
  kommt dann schneller.
- **Übernahme:** Beim ersten Start holt Aquaticy den Stand einmal aus dem Blob-Speicher und
  verteilt ihn auf die Datenbanken. Alles bleibt verschlüsselt.

Einrichtung und Grenzen stehen unter [Vercel](#vercel).

**Neu in 16.0.3:**

Fehler behoben und Aquaticy Standard ausgebaut, nur in Aquaticy-Test.

- **Wetter versteht mehr:** „Wie wird das Wochenende?“ geht jetzt auch ohne das Wort „Wetter“.
  Mehrere Orte auf einmal gehen auch: „Wetter in Erkelenz und in Köln“. „Bei mir“ und „hier“
  meinen deinen Wohnort.
- **Orte richtig geschrieben:** „Frankfurt am Main“ und „München“ gehen so an den Wetterdienst,
  wie du sie schreibst. Antwortet der Dienst nicht, sagt Aquaticy das – und nicht mehr „Ort
  nicht gefunden“.
- **Rückfrage nach dem Ort:** „Keine Ahnung“ oder „egal“ gilt nicht mehr als Ortsname.
- **Wenn es dir nicht gut geht:** „Mir geht es nicht gut“ und ähnliche Sätze bekommen Zuspruch
  und die Nummer der Telefonseelsorge.
- **Neu:** Wurzeln, „Ist morgen ein Feiertag?“, Muttertag, Advent, Halloween und
  Zeitumstellung, Primzahlen, Schaltjahre, römische Zahlen, Binär und Hex, Durchschnitt,
  Sternzeichen, Buchstaben zählen, rückwärts schreiben, buchstabieren, „Pizza oder Pasta?“,
  Ideen zum Kochen, Zitate, Rätsel und Zungenbrecher.
- **Aufgeräumt:** Die README, der Datenschutztext und die Oberfläche nennen keine entfernten
  Teile mehr. Die Links zum Installieren und die Updateprüfung zeigen jetzt auf Aquaticy-Test.

**Neu in 16.0.2:**

Aquaticy Standard ist schlauer geworden, nur in Aquaticy-Test.

- **Kleines Gedächtnis im Gespräch:** Fragt Aquaticy Standard „Für welchen Ort?“, reicht als
  Antwort einfach „Erkelenz“. Danach weiß es den Ort auch bei „und morgen?“ oder
  „was soll ich anziehen?“.
- **Antwortet wie ein Mensch:** ganze Sätze, ein Tipp und eine Idee, was du als Nächstes fragen
  kannst.
- **Neue Fragen:** Was soll ich anziehen? Brauche ich einen Schirm? Wird es sonnig? Wetter am
  Wochenende und für die nächsten Tage, Uhrzeit in anderen Städten, Feiertage, Mondphase,
  Alter, BMI, Trinkgeld, sichere Passwörter, Witze, Fakten und ein offenes Ohr, wenn es dir
  nicht gut geht.
- **Freundlichere Texte:** zum Beispiel bei „Bevor es losgeht“, bei der Anmeldung und bei Fehlern.
- **Entfernt:** öffentliche Webcams und Satellitenbilder, die Einstellungen unter
  „Helfer & Grenzen“ und das Gemeinsame Lernen samt 48-Stunden-Recherchecache. Was dort
  gespeichert war, löscht Aquaticy beim nächsten Start.

**Neu in 16.0.1:**

Aufgeräumt und Fehler behoben, nur in Aquaticy-Test.

- **Anmelden mit Nutzername:** Im Kontensystem geht die Anmeldung jetzt auch mit dem
  Nutzernamen, nicht nur mit der E-Mail-Adresse. So kommen auch Konten aus der Zeit des
  Einzelkontos wieder rein. Fehlversuche zählen für Name und E-Mail gemeinsam.
- **Secure Pro auf Vercel:** Der Chat war im Kontensystem gesperrt. Jetzt kann ihn jedes Konto
  nutzen.
- **Befehle im Chat:** Die Vorschläge für `/wetter`, `/github`, `/code-review` … fehlten auf
  Vercel. Sie sind wieder da.
- **Kleiner:** Alles, was es seit 16.0.0 nicht mehr gibt, ist auch aus dem Code raus:
  virtual machine, Messenger, Server-Verbund, Auto-Upgrading, Coworker, Heimnetz, Home Assistant,
  Lager, eigene Domain und das Docker-Abbild. Das sind über 30 Module weniger.
- **GitHub** liest nur noch. Ändern brauchte die virtual machine.

**Neu in 16.0.0:**

Diese Fassung gibt es nur in Aquaticy-Test. Sie ist für Vercel gebaut.

- **Aquaticy Standard:** Das neue voreingestellte Modell antwortet ohne Sprachmodell und ohne
  Schlüssel. Es rechnet, rechnet um (Prozente, Mehrwertsteuer, Einheiten) und kennt Datum und
  Uhrzeit. Es holt Wetter, Wechselkurse, Nachrichten und Wissen aus Wikipedia, jeweils mit Quelle.
  Was du ihm sagst („ich wohne in Bremen“), merkt es sich und nutzt es, zum Beispiel beim Wetter.
- **Hinweis auf API-Schlüssel:** Wer nur Aquaticy Standard hat, sieht beim ersten Anmelden und
  danach ab und zu einen Hinweis mit dem Weg zu den Add-ons. Dort führt ein Link direkt zur
  Schlüssel-Seite von Mistral oder NVIDIA. Die Knöpfe „Mit Google/Apple/Microsoft“ sind weg.
- **Konten:** Kontensystem ohne Code. Das erste Konto bekommt Ultra, jedes weitere Pro ohne
  Token-Grenze. API-Schlüssel liegen nur im eigenen Konto.
- **Secure Pro** beantwortet nur noch Fragen zu Sicherheit. Es sucht in keinem Netz.
- **Speicher:** höchstens 20 MB je Konto.
- **Gelöscht:** virtual machine, WhatsApp und Signal, Server-Verbund, Auto-Upgrading,
  Zuhause & Netz (Home Assistant, Lager, Heimnetz), Auslastung und Mitlesen. Das Paket für
  Vercel ist ohne neonize, Pillow und zxing-cpp kleiner.
- **Google** bleibt nur für Gmail und Google Kalender.

**Neu in 15.7.8:**

- **Modell für die Agenten selbst wählen.** In *Modelle und Verbindungen* gibt es eine Auswahl
  „Modell für die Agenten“ mit deinen lokalen Modellen (zum Beispiel aus Ollama). Die Agenten
  sind die Helfer, die parallel suchen und lesen. Steht sie auf „Automatisch“, bleibt alles wie
  bisher: Mit einem Cloud-Modell (Mistral, NVIDIA) nimmt Aquaticy ein schnelles Modell
  desselben Anbieters.
- **Aufgeräumte README.** Die Änderungen der früheren Fassungen stehen jetzt in
  [CHANGELOG.md](CHANGELOG.md).
- **Korrekturen:** Das Protokoll des Website-Tunnels wird mit Abstand gekürzt (vorher schrieb
  ab 5 MB jede neue Zeile die ganze Datei neu). Schlüsseldatenbank: relative und absolute
  Pfade teilen sich eine Sperre. HTTPS im Heimnetz nutzt nach einem Portwechsel den neuen
  Kontext. Tailscale-IPv6-Adressen mit Schnittstellenangabe werden erkannt.
- **Google:** Nach dem Trennen kann eine verspätete Anmeldung die Verbindung nicht mehr
  zurückholen, und eine ältere Anmeldung überschreibt keine neuere mehr.
- **Feeds:** Ungültige Adressen (zum Beispiel `https://@example.org/feed` oder mit Leer- und
  Steuerzeichen) werden abgelehnt; schon gespeicherte werden nicht mehr geladen.
- **Zertifikate der eigenen Domain:** Die Kette wird vollständig geprüft – Signierrecht,
  Pfadlänge und Namensbeschränkungen der Zwischenstellen, und das Serverzertifikat selbst
  darf keine Zertifizierungsstelle sein.

**Neu in 15.7.7:**

- **100 bestätigte Fehlerursachen behoben.** Gegenproben decken HTTPS, Messenger,
  Gedächtnis, GitHub, Google, Secure Pro, Speicher, Datenquellen und die Oberfläche ab.
  Mehrere Testfälle für dieselbe Ursache zählen dabei nur einmal.
- **Verbindungen und Freigaben bleiben unter Kontrolle.** Verspätete GitHub-Anmeldungen
  heben ein Abmelden nicht auf. Messenger prüfen Empfänger und Freigaben vor weiteren
  Nachrichten erneut. Fehlgeschlagene Zustellungen und Sicherheitswarnungen werden wiederholt.
- **HTTPS bleibt konsistent.** Zertifikate werden zusammen mit ihren Schlüsseln ersetzt.
  Beschädigte Paare, falsche Aussteller und abgelaufene Zwischenzertifikate werden erkannt.
  Gleichzeitiges Einrichten erzeugt keine widersprüchlichen Identitäten.
- **Weniger unnötige Arbeit.** Gleichzeitige Cache-, Home-Assistant- und Ollama-Abfragen
  teilen ihre laufende Arbeit. DNS-Abfragen und Netzwerkantworten haben feste Grenzen.
  Modellvorschläge berücksichtigen Speicher- und CPU-Grenzen des Containers.
- **Zuverlässigere Daten.** Deutsche Uhrzeiten, Gedächtniskorrekturen, PR-Basisänderungen,
  UTF-16/32-Quelldateien, Feed-Namensräume, Währungskurse und Mailtabellen sind korrigiert.
  Secure Pro unterscheidet zurückkehrende Geräte und neue Dienste von bestehenden.
- **Private Dateien und Bedienung.** Gleichzeitige Schreibvorgänge beachten den Speicherdeckel.
  Unterbrochene Schreibvorgänge erhalten die vorige Datei. Im geöffneten Dialog bleibt der
  Tastaturfokus im Dialog, auch auf dem Handy. Tunnel-Protokolle wachsen nicht unbegrenzt.
- **Server-Erkennung berichtigt.** `aquaticy` ohne Unterbefehl startet den Terminalchat.
  Nur ein ausdrücklicher `web`-Aufruf zählt als Webserver. Unter Linux bleibt der pidfd
  bis zum bestätigten Prozessende offen, damit eine wiederverwendete PID nichts verwechselt.

**Neu in 15.5.6:**

- **Meldungen auch an die eingetragenen Nummern.** Meldungen von Secure Pro (Angriffe,
  Schwachstellen) und von den Coworkern gehen jetzt auch an die Nummern, die du beim
  Messenger eingetragen hast. Das gilt, wenn dort „Mein Chat und diese Nummern“ (oder mehr)
  gewählt und der Messenger an ist. Es zählen nur Nummern mit Landesvorwahl
  (`+49 …` oder `0049 …`); Namen und Nummern wie `0151 …` bekommen nichts. Höchstens zehn
  Nummern, jede mit eigener Grenze pro Stunde. „Schreib mir das auf WhatsApp“ geht weiter
  nur an deinen eigenen Chat.
- **Website zeigt wieder die richtige Version.** Ein alter Aquaticy-Prozess hinter der
  Anmeldeseite wurde beim Start nicht erkannt (die Seite nennt keine Version). Die neue
  Version wich dann auf den nächsten Port aus, und unter der gewohnten Adresse lief die alte
  weiter. Jetzt erkennt Aquaticy den alten Prozess am Programm selbst und beendet ihn.

**Neu in 15.5.5:**

- **Google verbinden geht wieder.** Aquaticy öffnet sich unter `http://127.0.0.1:8765`, Google
  schickte aber nach `http://localhost:8765` zurück. Für den Browser sind das zwei Adressen:
  Anmeldung und Ablauf-Cookie fehlten, die Verbindung scheiterte. Jetzt nutzt der Rücksprung
  dieselbe Adresse wie dein Browser. Kommt er woanders an (anderes Gerät, andere Adresse),
  zeigt die Seite die Adresse zum Kopieren für die Einstellungen.
- **Erschlossenes Wissen merken.** Fragst du „Wie alt bin ich?“ und beantwortest die Rückfrage
  mit einer Rechnung (zum Beispiel über den Geburtstag deiner Mutter), merkt sich Aquaticy das
  Ergebnis. Gespeichert wird das Geburtsdatum, das Alter rechnet Aquaticy jeden Tag neu aus.
  „Ich bin am 15.03.2001 geboren“ erkennt es auch direkt.
- **Antworten als ganzer Satz.** „Wie heiße ich?“ beantwortet Aquaticy sofort mit „Du heißt
  Louis.“, ohne langes Nachdenken. Das gilt auch für Wohnort, Alter und Geburtstag. Steht die
  Angabe nicht im Gedächtnis, fragt Aquaticy nach.
- **„Schreib mir das auf WhatsApp/Signal“.** Aquaticy schickt die Nachricht selbst in deinen
  eigenen Chat. An andere Personen schickt es nichts. Hat Aquaticy vorher fremde Inhalte
  gelesen, fragt es erst nach.
- **Secure Pro meldet Angriffe und Schwachstellen wieder per WhatsApp/Signal.** Bisher zählte
  eine Meldung als zugestellt, sobald sie im Secure-Pro-Chat stand. Scheiterte der Messenger,
  kam sie dort nie an. Jetzt versucht Aquaticy es bei der nächsten Prüfung erneut. Warnungen
  gehen auch raus, wenn der Chat über den Messenger aus ist.
- **HTTPS im Heimnetz und über Tailscale.** Mit `--lan` oder im Hintergrund ist Aquaticy auch
  unter `https://aquaticy.local:8443` erreichbar und über Tailscale unter
  `https://<rechner>.<tailnet>.ts.net:8443`. Das Tailscale-Zertifikat ist echt (dafür im
  Tailnet „HTTPS Certificates“ einschalten). Fürs Heimnetz lädst du einmal je Gerät das
  Zertifikat unter `/zertifikat` herunter und vertraust ihm. Es gilt nur für Adressen im
  Heimnetz. `aquaticy.local` braucht mDNS (avahi oder `pip install zeroconf`). Abschalten mit
  `AQUATICY_HOME_HTTPS=false`, anderer Port mit `AQUATICY_HTTPS_PORT`.
- **Immer deutsche Zeit.** Aquaticy rechnet mit der Zeit in Deutschland, mit Sommer- und
  Winterzeit, egal wie die Uhr des Servers steht (im Container meist UTC). Das Modell kennt
  Datum und Uhrzeit. Coworker-Aufträge wie „jeden Tag um 8 Uhr“ laufen um 8 Uhr deutscher
  Zeit, im Sommer wie im Winter. Tageszähler, Exporte und Secure-Pro-Zeiten nutzen sie auch.
- **Aufgeräumt:** rund 2900 überflüssige Leerzeilen im Code entfernt, ohne Änderung am
  Programm (geprüft über den Syntaxbaum).

**Neu in 15.4.5: 66 weitere nachgewiesene Fehlerursachen korrigiert.**

Die Gegenproben für alle 66 Ursachen scheitern auf dem unveränderten Stand 15.4.4.
Varianten derselben Ursache zählen nur einmal. 200 unterschiedliche Fehler sind damit
nicht nachgewiesen; unbestätigte Vermutungen zählen nicht als Fehler.

- **Datenschutz und Coworker:** Persönliche Chatdaten brauchen auch beim Werkzeugzugriff
  eine Freigabe. Das Löschen persönlicher Notizen folgt der Speicherregel und wartet bei
  „Fragen“ auf Zustimmung. Zurückgezogene Freigaben verhindern neue Zugriffe und das spätere
  Übernehmen importierter Notizen. Änderungen an VM-Netzrechten gelten auch für Coworker.
- **Serververbund und Einstellungen:** Ungültige Profileinträge führen nicht zur Löschung
  lokaler Daten. Abgebrochene oder zu große Dateiübertragungen werden verworfen. Datei- und
  Ordnerwechsel funktionieren. Fehlgeschlagene Datenbankkopien erhalten die vorherige Kopie.
  Parallele Änderungen der Einstellungen bleiben erhalten; Geheimnisse verschwinden beim
  Umzug in den Tresor auch aus mehrzeiligen dotenv-Zuweisungen.
- **Exporte und Speicher:** Exporte eines befüllten Chats enthalten dessen eigene Beiträge
  und Produktdaten. Kopien überschreiben keine bestehenden Dateien. Private Dateien bekommen
  eingeschränkte Rechte. Spracherkennungsmodelle verbrauchen nicht das persönliche
  Notizkontingent. Ungültige Kennungen löschen oder genehmigen keine anderen Einträge.
- **Netz und Oberfläche:** Secure Pro beginnt nach dem Widerruf keine weiteren Scan-Anfragen.
  Die Gerätesuche nutzt bereits bestätigte Portantworten statt sie nochmals abzufragen.
  Proxyketten, fragmentierte Dienstantworten, SSH-Banner und nmap-Status werden genauer
  ausgewertet. Add-ons und Coworker erholen sich nach kurzen Verbindungsabbrüchen.
- **Lange Texte:** Die Sicherheitsprüfung wiederholt weniger Wortarbeit. Die Regeln und
  Zeitgrenzen bleiben erhalten. Zwischenergebnisse gelten nur für die aktuelle Nachricht.
- **Weitere Korrekturen:** Geheimnisse in Codeprüfungen werden vollständiger verdeckt.
  Home-Assistant- und Google-Schreibaufrufe prüfen Daten und Bestätigungen genauer.
  Preise, Nachrichten, Sprachausgabe, Zeitpläne und persönliche Löschwünsche werden
  verlässlicher verarbeitet. Bestehende Funktionen und Sicherheitsprüfungen bleiben erhalten.

Nachweise: [A](tests/test_v1545_a.py), [B](tests/test_v1545_b.py),
[C](tests/test_v1545_c.py), [D](tests/test_v1545_d.py), [E](tests/test_v1545_e.py),
[F](tests/test_v1545_f.py), [G](tests/test_v1545_g.py), [H](tests/test_v1545_h.py),
[I](tests/test_v1545_i.py).
Die Prüfung belegt keine vollständige Fehlerfreiheit. Echte Messenger-Verbindungen und
Container-Läufe benötigen weiterhin passende Laufzeiten und Zugangsdaten.

**Neu in 15.4.4: 39 nachgewiesene Fehlerursachen korrigiert.**

Die neuen Gegenproben scheitern auf dem unveränderten Stand 15.3.4 und bestehen nach den
Korrekturen. Mehrere Varianten derselben Ursache zählen nur einmal. Die angefragten
1.000 unterschiedlichen Fehler sind damit nicht nachgewiesen.

- **Gedächtnis und Datenschutz (25 Ursachen):** Fehlgeschlagene Änderungen erhalten alte
  Notizen. Gleichzeitiges Lernen erzeugt keine doppelten Einträge. Verspätete Modellantworten
  schreiben nach Löschen, Abschalten oder neuen Änderungen keine alten Fakten zurück.
  Vergessen findet auch ältere Einträge und unterscheidet ganze Wörter.
- Opt-out, Zitate und sensible Angaben werden verlässlicher erkannt. Das gilt auch für
  Speicherversuche des Hauptmodells. Gespeicherte Zugangsdaten bleiben aus automatischen
  Modellkontexten heraus. Erinnerungen stehen als gekennzeichnete Daten im Systemkontext.
  Automatische Cloud-Auswertung beachtet Kontolimits. Hintergrundarbeit hat feste Grenzen.
- Namen, Geburtstage, Wohnorte, Sprachen und Vorlieben werden genauer erkannt. Unicode-Namen
  und lange Werte behalten unterschiedliche Schlüssel. „Im Netz suchen“ auszuschalten lässt
  das eingeschaltete Gedächtnis weiter verfügbar.
- **Abbrechen (6 Ursachen):** Alte Hilfsarbeiten verwenden einen eigenen Zustand. Sie ändern
  nach dem Abbrechen keine neue Anfrage und senden keine verspäteten Ereignisse an sie.
  Wartende Modellaufrufe prüfen den Abbruch vor dem Start. Auch die Schlussantwort und
  vorab geladene Nachrichten lassen sich abbrechen. Verlassene Hilfsarbeiten sind begrenzt.
- **Prüf-VM (3 Ursachen):** Reviews verwenden eine eigene VM ohne Netz und Messenger-Volumes.
  Höchstens fünf Testläufe mit jeweils höchstens 20 Sekunden sind technisch erzwungen.
  JSON-Prüfungen lehnen auch die ungültigen Werte `NaN` und `Infinity` ab.
- **Weitere Funktionen (5 Ursachen):** Lageränderungen akzeptieren nur gültige ganze Zahlen
  und prüfen Schreibantworten. Private Bilder folgen keinen Verknüpfungen in andere Ordner.
  Der Modell-Routing-Cache bleibt begrenzt. Auch kurze Standardantworten übernehmen neu
  gewählte Chat- und Datenschutzeinstellungen.

Nachweise: [Gedächtnis](tests/test_v1544_memory.py),
[Abbrechen und Reviews](tests/test_v1544_cancel_review.py),
[weitere Funktionen](tests/test_v1544_integrations.py).
Vorhandene Funktionen und Sicherheitsprüfungen bleiben erhalten. Diese Prüfungen sind kein
Nachweis vollständiger Fehlerfreiheit; echte Messenger-Konten und Container-Läufe brauchen
zusätzlich die passende Laufzeit und Zugangsdaten.

**Neu in 15.3.4:**

- **Gedächtnis wie bei großen Chat-Apps.** Sagst du nebenbei „ich heiße Louis“, „ich wohne in
  Bremen“ oder „ich mag keine Pilze“, merkt Aquaticy sich das sofort, auch ohne „merk dir“.
  Schon die nächste Antwort nutzt es. Nach der Antwort sucht ein schnelles Cloud-Modell nach
  weiterem Beiläufigem (Hobbys, Familie, Geräte). Pro Sache gibt es einen Stand: „Ich bin
  nach Hamburg gezogen“ ersetzt Bremen, „mag keine Pilze“ hebt „mag Pilze“ auf. Doppeltes
  legt Aquaticy nicht ab.
- **Überall außer im Code-Modus.** Das Gedächtnis gilt im normalen Chat, in Pro, in Secure Pro
  und in WhatsApp/Signal, wenn du dir selbst schreibst. Andere Absender lesen und schreiben
  nichts davon. Im Code-Modus gibt es kein Gedächtnis: kein Lesen, kein Schreiben, auch keine
  Notizen aus normalen Chats.
- **Was nie von allein gespeichert wird:** Gesundheit, Religion, Politik, Sexualität,
  Passwörter, Konto- und Kartennummern. Das geht nur, wenn du ausdrücklich „merk dir“ sagst.
  „Merk dir das nicht“ in einer Nachricht verhindert das Merken. „Vergiss, dass ich Pilze
  mag“ löscht den Eintrag. Alles Gemerkte siehst und löschst du in den Einstellungen unter
  Speicher. Der Speicher bleibt verschlüsselt und lässt sich ganz abschalten.
- **Abbrechen wirkt sofort.** Drückst du „Abbrechen“, während Aquaticy denkt, sucht oder in
  der virtual machine arbeitet, endet die Anfrage gleich. Du kannst direkt die nächste Frage
  stellen und musst nicht warten.
- **Code-Review und Security-Review in der virtual machine.** Der Code liegt vor dem Start
  schon unter `/work/review/`. Aquaticy prüft Python und JSON selbst auf Syntaxfehler (nur
  lesen, nie ausführen) und gibt die Zeile an. Das Modell belegt wichtige Befunde mit kleinen
  Tests, höchstens fünf Läufe, ohne Netz, und schreibt dazu „in der VM belegt“ oder „durch
  Lesen“. Fix-Vorschläge werden nicht mehr zum Ausführen zurückgeschickt.

**Neu in 15.2.4: 121 nachgewiesene Fehlerursachen korrigiert.**

Jede gezählte Ursache wurde gegen den unveränderten Stand 15.2.3 nachgestellt.
Die zugehörigen Regressionstests scheitern dort und bestehen nach der Korrektur.
Die angefragten 200 unterschiedlichen Fehler sind damit noch nicht nachgewiesen.

- Modellaufrufe halten Parallel- und Zeitlimits ein. Auch unterbrochene Antworten werden
  bei der Verbrauchserfassung berücksichtigt. Kontolimits und abgelaufene Sitzungen sind strenger.
- Coworker behalten unbearbeitete Aufträge nach Fehlern und bei der Logrotation.
  Kontext und GitHub-Dateiausschnitte verbergen vertrauliche Zugangsdaten zuverlässiger.
- Signal wartet auf Sendebestätigungen. Lange Messenger-Texte behalten Einrückungen und
  gültige Nachrichtengrößen. Die lokale Einrichtung verwendet den eingestellten Ollama-Endpunkt.
- Kalenderfelder lassen sich ausdrücklich leeren. Google übernimmt rotierte Refresh-Tokens;
  gleichzeitige Erneuerungen desselben Kontos sind verriegelt.
- Feeds, Produktdaten, Wetter, Wechselkurse, Orte und Exporte verarbeiten weitere gültige Formate.
  Fremde Redirect-Ziele bleiben gesperrt. Der lokale Adresscache verdrängt nur alte Einträge.
- Secure Pro verarbeitet weitere Paketformate und nmap-Befunde. Freigaben, Zielgrenzen und
  Bestätigungen bleiben erhalten. Datenbankübertragungen bleiben bei paralleler Nutzung stabil;
  ein gescheiterter Cluster-Beitritt stellt die bisherigen Dateien wieder her.
- Zertifikate werden zusätzlich auf Schlüsselzugehörigkeit und Gültigkeitsbeginn geprüft.
  Installer halten Redirect- und Zeitgrenzen auch mit übergebenen HTTP-Clients ein.

Die nachgestellten Ursachen F001 bis F121 stehen in den Tests
[A](tests/test_v1524_a.py), [B](tests/test_v1524_b.py), [C](tests/test_v1524_c.py),
[D](tests/test_v1524_d.py), [E](tests/test_v1524_e.py)
und [externer Bericht](tests/test_v1524_external.py).
[Ergänzende Tests](tests/test_v1524_followups.py) prüfen Erfolgswege, Abbruch und parallele Nutzung.

### Prüfung des externen LLM-Berichts

Der eingereichte Bericht nennt 18 Punkte. Keine der als kritisch bezeichneten
Lücken ist in der beschriebenen Form nachweisbar. Mehrere zitierte Funktionen existieren nicht.
Punkt 7 beschreibt einen tatsächlichen Leistungsnachteil; dieser ist korrigiert.

| Punkte | Ergebnis |
|---|---|
| 1–2: DNS-Rebinding | Gesperrte DNS-Fehler; Verbindung ausschließlich zur geprüften IP. |
| 3: Shell-Injection | Argumentlisten und Prüfung der Ziele gegen die Netzfreigabe. |
| 4: Report-Pfad | Zitierte Funktion fehlt; der Bericht verwendet einen festen Namen. |
| 5: YAML | `safe_load` weist Python-Objekttags zurück. |
| 6: Modellname | API-Bezeichner; das Beispiel zeigt keinen Dateizugriff. |
| 7: Cache | Begrenzter Cache. Vollständiges Leeren durch LRU-Verdrängung ersetzt. |
| 8: Redirects | Netzschutz prüft jedes Weiterleitungsziel erneut. |
| 9–10: VM/Recherche | Zitierter Code fehlt. Der VM-Lebenszyklus besitzt eine Verriegelung. |
| 11: Größenlimits | Schutzgrenzen; fehlende Einstellmöglichkeiten belegen keinen DoS. |
| 12: API-Limits | Modellaufrufe begrenzt; kein universeller Begrenzer aller REST-APIs. |
| 13: Secret-Logs | Zitierte Anweisungen fehlen; keine Zusicherung für jede Fehlerausgabe. |
| 14: Suchanfragen | Datenfeld. Fremde Ergebnisse markiert; ausgehende private Angaben geprüft. |
| 15–16: Typen/Defaults | Mypy und einstellbare Modelle bestehen bereits. |
| 17: Tests | Sicherheitsprüfungen bereits vorhanden und um weitere Gegenproben ergänzt. |
| 18: Abhängigkeiten | Versionsgrenzen, feste Pins und Audit vorhanden; keine bekannte Lücke. |

Die Gegenproben ersetzen keine Live-Prüfung echter Messenger-Konten, physischer Heimnetze,
Windows-Systeme oder eines Container-Ausbruchs. Festgeschriebene Versionen besitzen noch keine
vollständige Liste von Download-Hashes. Keine dieser Prüfungen beweist allgemeine Fehlerfreiheit.

### Bisherige Korrekturen aus 15.2.3

**Neu in 15.2.3: Ollama-Auswahl repariert und 25 weitere Funktionsfehler behoben.**

Die lokale Modellliste, Fähigkeiten, Chat-Aufrufe und Modellverwaltung verwenden denselben
Ollama-Endpunkt. Ein abschließendes `/v1` wird für die native API entfernt, eigene Ports und
Proxy-Pfade bleiben erhalten. `ollama/` und `ollama_chat/` verwenden dieselbe Server-Route.
In Pro und Code bleiben neben den Empfehlungen alle verfügbaren lokalen Modelle auswählbar.
Die Wahl setzt weiterhin das Modell für Pro/Code; das normale Chat-Modell bleibt getrennt.
Kontenrechte, Modellfreigaben und feste Sicherheitsprüfungen gelten weiter.

Die Tests in `tests/test_v1523_models.py` prüfen die HTTP-Auswahl, den Browser in allen drei
Modi und eine echte Chat-Verbindung zum lokalen Ollama-Nachbau. Die 25 weiteren Ursachen
sind in `tests/test_v1523_functions.py` einzeln nachgestellt:

| Nr. | Bereich | Korrektur |
|---|---|---|
| 1 | Oberfläche | Die Agentenzahl wird bei Dezimalwerten oder Wahrheitswerten nicht stillschweigend geändert. |
| 2 | Einstellungen | Ein gescheitertes Speichern wird als Fehler gemeldet statt als Erfolg ausgegeben. |
| 3 | Karte | Koordinaten mit dem Wert null werden nicht durch die Mitte eines anderen Objekts ersetzt. |
| 4 | Ortssuche | Nicht endliche oder außerhalb der Erde liegende Koordinaten werden vor der Kartenabfrage verworfen. |
| 5 | Karte | „Werkstatt Fahrrad“ findet Fahrradwerkstätten statt Autowerkstätten. |
| 6 | Nachrichten | Bei gleichen Schlagzeilen bleibt die neueste Fassung erhalten. |
| 7 | Gmail | HTML-Zeilenumbrüche und Absätze bleiben im Nachrichtentext lesbar. |
| 8 | Kalender | Eine allein geänderte Ganztags-Endzeit bleibt ein Datum statt einer Uhrzeit. |
| 9 | Export | Karten im HTML-Export bleiben im dunklen Modus dunkel. |
| 10 | Export | Eine Produktquelle ohne Domain-Beschriftung erhält einen sichtbaren Linktext. |
| 11 | Modell-Router | Programmieraufträge für C++ und C# werden als Code erkannt. |
| 12 | Messenger | Modellnamen außerhalb des lateinischen Alphabets lassen sich eindeutig auswählen. |
| 13 | Messenger | Ein unvollständiger `/max`-Befehl aktiviert nicht nebenbei Pro. |
| 14 | Dateiliste | Ein unendlicher Größenwert bringt die Anzeige nicht zum Absturz. |
| 15 | Karte | Adressen mit `addr:place` erhalten ihren Ortsnamen, auch ohne Straße. |
| 16 | Kalender | Ein optionales Ende aus bloßen Leerzeichen nutzt die normale Standarddauer. |
| 17 | Produktdaten | Vollständige Schema.org-Adressen als Produkttyp werden erkannt. |
| 18 | Produktdaten | Produkte in JSON-LD-Listeneinträgen werden aus dem `item`-Objekt gelesen. |
| 19 | Produktdaten | Microdata-Felder mit mehreren Eigenschaftsnamen werden erkannt. |
| 20 | Suche | Doppelte Treffer einer einzelnen Suchliste zählen nicht als mehrere unabhängige Stimmen. |
| 21 | Suche | Das Zusammenführen verändert keine Trefferobjekte, die andere Suchläufe weiterverwenden. |
| 22 | Coworker | Minutenrhythmen warten bei der Zeitumstellung nicht versehentlich eine zusätzliche Stunde. |
| 23 | Preise | Ein ausdrücklicher Währungscode wie CAD hat Vorrang vor einem mehrdeutigen Dollarzeichen. |
| 24 | Gmail | Ein leerer Klartextteil verdeckt nicht mehr den vorhandenen HTML-Nachrichtentext. |
| 25 | Ollama | Die Größenberechnung erkennt auch den Modellnamen ohne den Standard-Tag `:latest`. |

**Neu in 15.2.2: 50 nachgestellte Fehlerursachen behoben.**

Funktionen und feste Sicherheitsgrenzen bleiben erhalten. Bestätigungen werden nicht entfernt.
Die Gegenproben stehen in `tests/test_v1522_data.py`, `tests/test_v1522_boundaries.py` und
`tests/test_v1522_runtime.py`. Mehrere Varianten einer Ursache zählen zusammen als ein Fund.

| Nr. | Bereich | Korrektur |
|---|---|---|
| 1 | Rechner | Kleine und große Ergebnisse werden bei der Anzeige nicht mehr zu anderen Zahlen gerundet. |
| 2 | Rechner | Überläufe und nicht darstellbare Rechenergebnisse liefern verständliche Fehler. |
| 3 | Produktdaten | Ein Preis von null bleibt als kostenloses Angebot erhalten. |
| 4 | Produktbilder | Nach einem unbrauchbaren Bild wird ein späteres gültiges Bild übernommen. |
| 5 | Produktbilder | Eine kaputte Bildadresse bricht das Lesen der Produktseite nicht ab. |
| 6 | Produktdaten | Microdata stammt vom Produkt statt vom vorher stehenden Shop-Namen. |
| 7 | Produktdaten | NaN und unendliche Bewertungen gelangen nicht mehr in die Ausgabe. |
| 8 | Kalender | Ungültige Ganztagsdaten werden vor dem Schreibzugriff abgelehnt. |
| 9 | Kalender | Das Ende eines Termins muss nach seinem Anfang liegen. |
| 10 | Kalender | Eine Änderung nur des Anfangs überschreibt nicht nebenbei das Ende. |
| 11 | Gmail | Der Text verwendet den Zeichensatz seines Mailteils, etwa ISO-8859-1. |
| 12 | Gmail | Textanhänge verdrängen nicht mehr den eigentlichen Nachrichtentext. |
| 13 | Home Assistant | Ein leerer Zielwert kann nicht versehentlich alle Geräte eines Bereichs schalten. |
| 14 | Verbindungen | Home-Assistant- und Lager-Adressen lehnen Zugangsdaten, Query und Fragment ab. |
| 15 | Heimnetz-Fragen | Ventilatoren und Staubsauger werden dem richtigen Gerätebereich zugeordnet. |
| 16 | Sprachnachrichten | Eine ausdrückliche Ablehnung wird nicht als Bitte um Audio gewertet. |
| 17 | Ortsfilter | Ein Stadtname mitten in einem anderen Wort hebt den Ortsfilter nicht auf. |
| 18 | SSH | Ein Hostschlüssel braucht tatsächliches Schlüsselmaterial statt nur des Typnamens. |
| 19 | Secure Pro | Eine ungültige Geräte-IP erweitert eine Aufgabe nicht stillschweigend auf das ganze Netz. |
| 20 | Export | Ein Weblink braucht auch einen gültigen Hostnamen. |
| 21 | Angebotsprüfung | Andere Hosts, Pfadschreibweisen und Reihenfolgen doppelter Parameter gelten nicht als gelesen. |
| 22 | GitHub | Auch das Löschen übergeordneter Workflow-Verzeichnisse wird abgefangen. |
| 23 | Modelle | Fehlende Fähigkeiten werden nach Endpunkt und Profil getrennt und nicht unbegrenzt gemerkt. |
| 24 | GitHub | Der Standard-Branch wird nach der Bestätigung und vor dem Push erneut geprüft. |
| 25 | GitHub | Die Bestätigung eines Pull Requests zeigt auch den zu veröffentlichenden Text. |
| 26 | GitHub | Checkout berücksichtigt den Branch aus der URL und verwirft unklare PR-Checkouts. |
| 27 | Geheimnisse | Auch Passwortwerte ohne Anführungszeichen aus einer .env-Datei werden vor dem Veröffentlichen erkannt. |
| 28 | Cache | Verschiedene Bestandteile können nicht denselben Schlüssel durch ein Trennzeichen erzeugen. |
| 29 | GitHub | Ungültige .lock-Bestandteile eines Branch-Namens werden früh abgelehnt. |
| 30 | GitHub | Absolute Dateipfade werden nicht ungefragt in andere relative Pfade umgeschrieben. |
| 31 | GitHub | Parallele Checkout-Einträge überschreiben sich nicht gegenseitig. |
| 32 | Secure Pro | UPnP-Einzelabfragen verlassen den ausdrücklich freigegebenen Netzbereich nicht. |
| 33 | Tailscale | Gerätenamen für freigegebene Tailscale-IP-Adressen bleiben gespeichert. |
| 34 | Chats | Das Löschen eines Chats entfernt kein Bild, das ein anderer Chat noch verwendet. |
| 35 | Oberfläche | Ungültige gespeicherte Zeitstempel bringen die Anzeige nicht zum Absturz. |
| 36 | Notizcache | Namenszusätze zur Unterscheidung gleichnamiger Personen bleiben bei der Zuordnung erhalten. |
| 37 | nmap | Abstände in „NOT VULNERABLE“ erzeugen keinen falschen Schwachstellenfund. |
| 38 | Paketprüfung | DNS-Metadaten brauchen eine tatsächlich vorhandene, vollständige Frage. |
| 39 | Updates | Dieselbe interne Versionsstufe wird nicht bei jedem Start erneut installiert. |
| 40 | Chatliste | „Gestern“ wird auch bei der Zeitumstellung nach dem örtlichen Kalender berechnet. |
| 41 | Coworker | Doppelte Namen führen nicht zu einem Auftrag an einen willkürlich gewählten Coworker. |
| 42 | Einstellungen | Dezimalwerte für ganzzahlige Einstellungen werden nicht stillschweigend abgeschnitten. |
| 43 | Coworker | Verschiedene Pfadschreibweisen derselben Datenbank umgehen die Ausführungssperre nicht. |
| 44 | Messenger | Die Textausgabe erhält Code-Operatoren, __init__ und vollständige URLs. |
| 45 | Messenger | Buchstaben in Telefonnummern werden nicht einfach gelöscht und als andere Nummer akzeptiert. |
| 46 | NVIDIA NIM | Ein gescheiterter Modelltest gilt nicht als erfolgreiche Verbindung; verfügbare Alternativen werden geprüft. |
| 47 | Google-Anmeldung | Ungültige Token-Antworten überschreiben keine funktionierende Verbindung. |
| 48 | Gmail | MIME-kodierte Betreffzeilen und Absender werden lesbar dargestellt. |
| 49 | Gmail | Große Mailtexte werden vor dem vollständigen Dekodieren begrenzt. |
| 50 | Kalender | „Heute und morgen“ und längere ausdrücklich genannte Zeiträume werden vollständig vorgeladen. |

Die Angebotsprüfung setzt verschiedene URL-Schreibweisen nicht mehr ohne Beleg gleich.
Eine gelesene Zieladresse muss tatsächlich als Quelle vorliegen; bekannte Tracking-Parameter
bleiben ausgenommen. UPnP verwendet Einzelabfragen an freigegebene Geräte. Geräte, die darauf
nicht antworten, werden dadurch nicht erkannt; eine ausbleibende Antwort ist kein Sicherheitsnachweis.

**Neu in 15.1.2: 15 nachgestellte Fehler behoben.**

1. Ein fremdes Programm wird nicht mehr als Aquaticy erkannt, nur weil ein Argument so heißt.
2. Bereits beendete Server zählen auch dann als beendet, wenn der Elternprozess sie noch nicht abgeholt hat.
3. GitHub-Schreibzugriffe verwenden nach einer Repo-Übertragung den aktuellen Repository-Namen.
4. Nach dem Laden privater Repos in die VM braucht öffentliche Recherche ebenfalls deine Bestätigung.
5. Entziehst du GitHub-Rechte, brechen die noch ausstehenden Abruf- und Schreibschritte ab.
   Bereits bei GitHub ausgeführte Teilschritte bleiben bestehen; Aquaticy meldet das.
6. GitHub-Antworten und Archive werden während des Empfangs begrenzt, auch bei Fehlermeldungen.
7. Repo-Archive haben auch beim Entpacken feste Grenzen: 32 MB je Datei, 128 MB insgesamt,
   höchstens 20.000 Einträge. Fehler räumen das unvollständige Verzeichnis wieder auf.
8. Die VM berechnet Datei-Prüfsummen in kleinen Blöcken statt mit der ganzen Datei im Speicher.
9. Änderst du Dateien während eines Pushs weiter, bleiben diese Änderungen für den nächsten Push sichtbar.
10. Auch UTF-16-/UTF-32-Dateien und eingebettete Schlüssel können die Geheimnisprüfung nicht umgehen.
11. Auch Commit-Nachrichten und Pull-Request-Titel werden vor dem Veröffentlichen auf Schlüssel geprüft.
12. UPnP-Befunde aus einem alten Netz erscheinen nach einem Netzwechsel nicht mehr als aktuelle Befunde.
13. Ausschalten von Secure Pro und Speichern seines Verlaufs greifen nicht mehr ineinander.
    Eine laufende Prüfung kann den gelöschten Verlauf nicht wieder anlegen.
14. Fehlerhafte Secure-Pro-Verlaufsdaten werden verworfen, damit sie weitere Prüfungen nicht abbrechen.
15. GitHub-Vergleiche zeigen auch Dateien nach der ersten Seite, obwohl GitHub sie nur dort liefert.

Funktionen, Kontenrechte, Bestätigungen, Schutz vor force-Pushes und die festen Werkzeuggrenzen bleiben erhalten.
Die Gegenproben stehen in `tests/test_v1512.py`.

**Neu in 15.1.1:**

- **NVIDIA NIM antwortet wieder.** Bei NVIDIA scheitern Werkzeugaufrufe im Stream bei manchen
  Modellen. Aquaticy fragt NVIDIA mit Werkzeugen deshalb ohne Stream: Die Antwort kommt am
  Stück. Klappt es trotzdem nicht, steht statt „Bei Aquaticy ist etwas schiefgelaufen“ ein
  klarer Satz da: Schlüssel abgelehnt, zu viele Anfragen, Modell weg, keine Antwort in der
  Zeit oder Anfrage abgelehnt. Die genaue Meldung steht im Terminal.
- **Ehrlichere GitHub-Prüfung.** Fehlt im Repo nur eine Datei, ein Branch oder eine Nummer,
  nennt Aquaticy genau das (zum Beispiel „die Datei „requirements.txt““) und sagt, dass der
  Zugriff passt. Die GitHub-Suche sagt jetzt dazu, dass sie nur Issues und Pull Requests
  findet, keinen Code. So meldet ein Modell keine erfundenen Mängel mehr, etwa „keine
  Sicherheitsprüfungen im Code“, nur weil die Suche nichts fand.
- **Sicherheitsprüfung auf GitHub:** `.github/workflows/security.yml` prüft bei jedem Push und
  jede Woche alle Abhängigkeiten aus `constraints.txt` auf bekannte Lücken (pip-audit) und den
  Code mit bandit. Die Abhängigkeiten stehen in `pyproject.toml`, fest gepinnt in
  `constraints.txt`. Eine eigene `requirements.txt` braucht es dafür nicht.
- **nmap und ClamAV einrichten:** steht jetzt unter „Zuhause: Heimnetz, Home Assistant, Lager“.

**Neu in 15.0.1:**

- **GitHub-Commits gehen wieder.** Aquaticy folgt Weiterleitungen von GitHub (umbenannte oder
  übertragene Repos) und liest öffentliche Repos notfalls ohne Token. Sieht dein Token ein Repo
  nicht, sagt Aquaticy jetzt genau warum. Der häufigste Grund: Ein Fine-grained-Token
  (github_pat_…) liest keine privaten Repos eines anderen Kontos, auch nicht als Mitarbeiter.
  Dann hilft ein klassisches Token (ghp_…) mit dem Recht „repo“, ein Token vom Besitzer oder
  das Übertragen des Repos. Ein Repo ohne Besitzer („Aquaticy-Ai“) sucht Aquaticy in deinen
  eigenen Repos.
- **`aquaticy stop`** beendet laufende Aquaticy-Server, auch den Hintergrundprozess.
  `aquaticy stop --port 8765` beendet nur den auf diesem Port.

**Neu in 15.0.0:**

- **Immer die neue Version im Browser.** Startest du Aquaticy und läuft auf dem Port noch ein
  anderer Aquaticy-Prozess (etwa der alte Hintergrundprozess nach einem Update), beendet
  Aquaticy ihn und startet neu. Beendet werden nur eigene Aquaticy-Prozesse, nie ein anderes
  Programm. Läuft im Browser noch eine ältere Version als installiert, steht das neben der
  Versionsnummer, mit dem Hinweis, Aquaticy neu zu starten.
- **GitHub wie Codex.** Aquaticy sieht Commits mit ihren Änderungen (`commit`), vergleicht
  Branches (`vergleich`) und filtert Commits nach Datei. Mit `github_write` holt es ein Repo in
  die VM (`checkout`, nur im Code-Chat), ändert und testet es dort und überträgt alles mit
  `push` als Commit auf einen eigenen Branch. Ohne VM geht `commit` mit Dateien direkt. Danach
  öffnet es einen Pull Request oder kommentiert. Jeder Schritt, der etwas bei GitHub ändert,
  braucht dein Ja. Aquaticy pusht nie mit force: Hat der Branch neue Commits, lehnt GitHub ab
  wie bei git. Den Standard-Branch, das Mergen und GitHub Actions fasst Aquaticy nie an. Das
  machst du auf GitHub. Dateien mit Schlüsseln oder Passwörtern überträgt es nicht. Der
  GitHub-Schlüssel bleibt auf diesem Rechner, auch wenn die VM das Repo bearbeitet. Das Recht
  dafür heißt im GitHub-Add-on **Dateien und Änderungen** (ab Werk: Lesen und ändern). Dein
  Token braucht dazu Contents: Read and write und Pull requests: Read and write.
- **Aufträge per WhatsApp/Signal.** Coworker haben einen Schalter **Aufträge per
  WhatsApp/Signal**. Dann schreibst du in deinem eigenen Chat „Coworker Ava: Schau nach neuen
  Mails“. Secure Pro hat denselben Schalter: „Secure Pro Status“, „Secure Pro prüfen“, „Secure
  Pro Wichtig“, „Secure Pro Tipps“, „Secure Pro Geräte“, „Secure Pro Aufgabe: Melde neue
  Geräte“. Antworten beginnen mit **[Aquaticy Secure Pro]** oder **[Aquaticy Coworker Ava]**,
  darunter steht der Auftrag. Fremde Nummern und Gruppen können das nicht.
- **Klartext statt Befehl im Messenger.** „Aquaticy, wechsel auf das Modell Qwen 3“, „wechsel
  in den Pro-Modus“, „setz den Ort auf Köln“ oder „zeig meine Notizen“ wirken wie /switch, /pro,
  /location und /notes. Löschen (/forget) geht nur als ausdrücklicher Befehl.
- **Der Chat richtet selbst ein.** Sagst du „Nenne mir jeden Morgen die neusten Nachrichten“,
  schlägt Aquaticy einen Coworker mit Zeitplan vor und legt ihn nach deinem Ja an. Braucht ein
  Auftrag eine Einstellung (Sprache, Suche, Modell …), stellt Aquaticy sie nach deinem Ja um und
  sagt, was jetzt gilt. Rechte wie Heimnetz, Mails, Haussteuerung, Gedächtnis oder die
  Rechts-Leitplanken schaltest weiter nur du in den Einstellungen.
- **Secure Pro erkennt Geräte.** Hersteller und Art (Router, Kamera, Smart-Home-Gerät, Drucker
  …) aus der Hardware-Adresse und den Diensten. Handys mit privater WLAN-Adresse werden als
  solche erkannt. Du kannst Geräte **benennen**. Benannte Geräte lösen keinen Hinweis „Neues
  Gerät“ mehr aus, fremde fallen dadurch sofort auf. Dazu kommen ein **Sicherheitswert** (0 bis
  100, Note A bis E, mit Trend), ein **Verlauf** der Befunde (lokal, wird beim Ausschalten
  gelöscht), mehr eigene Tipps (Kameras, Smart-Home, UPnP) und mit nmap eine **UPnP-Prüfung**
  am Router (höchstens einmal je Stunde).

**Neu in 14.3.4 Luna:** Die automatische Antwortprüfung beachtet jetzt den Rechts-Schalter
und dessen Änderung während einer laufenden Antwort. Bei aktiver Prüfung zählt auch der
ursprüngliche Auftrag. Eine Beanstandung durch das Prüfmodell wird vor dem Zurückziehen erneut
geprüft. Sachliche README-, Commit- und Sicherheitsbeschreibungen sind erlaubt; bloße
Schlagwörter sind kein Missbrauchsbeleg. Kontenrechte und feste Werkzeuggrenzen bleiben bestehen.

**Neu in 14.2.4 Luna:** GitHub liefert jetzt echte Prüfgrundlagen für Repository-Code.
Verbinde GitHub unter **Add-ons**, wähle die gewünschten Repos im Fine-grained-Token
und erlaube **Contents: Read-only**. Für Pull Requests brauchst du zusätzlich
**Pull requests: Read-only**. Unter den Aquaticy-Rechten muss **Auch Inhalte lesen** an sein.

Schreibe zum Beispiel **„Prüfe https://github.com/besitzer/repo auf Fehler“**.
Bei eingeschaltetem Code-Review- oder Security-Review-Add-on geht auch
`/code-review besitzer/repo` oder `/security-review https://github.com/besitzer/repo/pull/12`.
Aquaticy lädt bei eindeutigen Review-Aufträgen Codeauszüge vor dem Modellaufruf.
Das funktioniert auch mit Modellen ohne eigene Werkzeugaufrufe. Der AI Council übernimmt
diese Aufträge nicht. Das Modell erhält eine begrenzte, als fremde Daten markierte Prüfgrundlage.

Neue GitHub-Aktionen: **review** für bis zu sechs Dateiauszüge eines festen Commits,
**baum** für den Dateibaum und **branches** für Branches. Mit **page** liest Aquaticy weitere
Ergebnisse; **datei** unterstützt **start_line** und **max_lines** für späteren Code.
Pull Requests liefern auch Patches. Branch- und Datei-URLs sowie Unicode-Dateinamen werden
verstanden. Änderungen am PR-Kopf während des Abrufs verwerfen das gemischte Ergebnis.
Jede Antwort zeigt Grenzen und fehlenden Kontext. Eine Stichprobe ist keine vollständige Prüfung.

GitHub-Leseaktionen verwenden ausschließlich GET. Schreibaktionen benötigen eigene Rechte und dein Ja.
Netzwerkantworten und Modellkontext sind begrenzt;
Tokens werden nur an die feste GitHub-API geschickt, nie an Weiterleitungen oder Download-URLs.
„Nur Übersicht“ ruft keine Dateiinhalte ab. Die Beschränkung auf öffentliche Repos gilt auch
für Suchtreffer und Quell-Forks. Erkannte Zugangsdaten und private Schlüssel werden in
Codeauszügen verdeckt; die Vorprüfung meldet mögliche Fehler mit Zeilenangaben.
Ausgewählte Inhalte gehen an dein gewähltes Chat-Modell. Nach privaten Repo-Inhalten braucht
öffentliche Recherche eine persönliche Bestätigung. Entzogene Add-on-Rechte verwerfen laufende Abrufe.

**Neu in 14.1.4 Sol:** Freigaben für Secure-Pro-Abwehr werden nach einer Bestätigung
erneut gegen denselben Netzbereich und Router geprüft. Auch ein eigener SSH-Port bleibt
vor einer versehentlichen Sperre geschützt. Firewalld verändert bei einer Portsperre keine
vorhandenen Portfreigaben; UFW setzt die Sperre vor vorhandene Freigaben.
nmap und die Paketprüfung brechen bei Freigabeentzug ab. nmap-Ausgaben sind begrenzt,
und Ergebnisse fremder Ziele werden verworfen. Fehlerhafte IP-, TCP-, UDP- und ARP-Köpfe
gelten nicht mehr als gültige Beobachtungen. Die Paketprüfung übernimmt nur Metadaten
mit Bezug zum freigegebenen Netz. Lange Warnungen werden vollständig aufgeteilt versendet.
Tailscale-Netze gelten bei Aufgaben und nmap nach denselben Freigaberegeln wie im Netzscanner.
Die Datenschutztexte erklären, welche Befunde im Chat, Protokoll und Messenger erscheinen
und welche ein gewähltes Cloud-Modell erhält. Funktionen und Bestätigungen bleiben erhalten.

**Neu in 14.1.3 Terra:** Secure Pro steht jetzt als Unterpunkt unter **Einstellungen → Zuhause &
Netz**. Heimnetz, Home Assistant, Lager und Secure Pro sind ein Abschnitt.

- **Wie oft:** neu sind **die ganze Zeit**, **alle 30 Sekunden**, **jede Minute** und **alle 2
  Minuten**. „Die ganze Zeit“ startet nach jeder Prüfung mit 5 Sekunden Pause die nächste. Eine
  Prüfung des ganzen Netzes dauert oft länger als 30 Sekunden. Kurze Abstände belasten Heimnetz
  und Geräte stärker. Schlägt eine Prüfung dauerhaft fehl, kommt die Warnung nur einmal.
- **nmap für Schwachstellen nutzen** (aus ab Werk): nmap liest Dienste mit Versionen und führt
  nur Prüfskripte aus, die als sicher gelten (`vuln and safe`, ohne `external`, `intrusive`,
  `dos`, `brute` und `exploit`). Nichts davon geht ins Internet. Secure Pro prüft neue oder
  geänderte Geräte, sonst jedes Gerät einmal am Tag, höchstens vier je Prüfung. Gefundene
  Lücken melden sich wie andere wichtige Befunde. Im Secure-Pro-Chat kann das Modell mit
  `secure_nmap` ein Gerät gezielt prüfen (ganze Netze nur im Modus „dienste“). Der Befehl ist
  fest, Ziele liegen immer im freigegebenen Netz. `aquaticy secure-pro` bietet an, nmap zu
  installieren. Eine neue Aufgabe passt dazu: „Melde jede Sicherheitslücke.“
- **Tipps für dein Heimnetz:** Neben dem festen Wissen nennt Secure Pro Tipps für genau dein
  Netz: welches Gerät welchen riskanten Dienst offen hat und was du tun kannst, Updates bei
  nmap-Befunden, Weboberflächen ohne Verschlüsselung, SSH nur mit Schlüssel, den Router und was
  in Secure Pro noch aus ist. Die Tipps stehen in den Einstellungen und gehen an das Modell im
  Secure-Pro-Chat.

**Neu in 14.1.3 Luna:** Secure Pro überwacht dein Heimnetz wie ein Coworker.
Alles stellst du unter **Einstellungen → Zuhause & Netz → Secure Pro** ein, nachdem du dein Netz freigegeben hast:

- **Immer überwachen** und **Wie oft**: alle 5 Minuten bis täglich (ab Werk alle 15 Minuten).
  Aus heißt: Secure Pro prüft nur, wenn du „Prüfen“ drückst.
- **Nur Wichtiges meldet sich.** Malware-Verdacht, Angriffe und neu offene Risikodienste
  erscheinen im Secure-Pro-Chat und kommen per WhatsApp/Signal. Alles andere steht im Status,
  wenn du fragst.
- **Aufgaben** wie „Melde dich, wenn ein neues Gerät ins Netz kommt.“ oder „Sag Bescheid, wenn
  192.168.1.20 offline geht.“ Aquaticy wertet den Satz fest aus und zeigt, wie es ihn verstanden
  hat. Eine Aufgabe meldet nur. Sie schaltet und sperrt nichts.
- **Malware-Zeichen im Netz:** Secure Pro prüft auch bekannte Malware- und Hintertür-Ports
  (zum Beispiel 4444, 31337, Mining-Pools) und riskante Datenbanken und Docker-APIs.
- **Pakete prüfen** (aus ab Werk): Bei jeder Prüfung liest Secure Pro 15 Sekunden lang nur
  Kopfdaten: Adressen, Ports und DNS-Namen im freigegebenen Netz. Nachrichteninhalte werden
  nicht ausgewertet. Paketmitschnitte werden nicht gespeichert. Befunde mit Adressen oder
  auffälligen DNS-Namen können im Chat, Protokoll und Messenger stehen. Cloud-Modelle erhalten
  ausgewählte Befunde. So erkennt es
  Portscans, ARP-Spoofing, Passwort-Angriffe, Spam-Versand, Malware-Ports und zufällige
  DNS-Namen (DGA). Das braucht Linux und Root-Rechte oder `CAP_NET_RAW`. In einem Netz mit
  Switch sieht der Rechner nur seinen eigenen Verkehr und Rundrufe. Ein Treffer ist ein
  Verdacht, kein Beweis.
- **Mehr Wissen:** Das Modell schlägt im festen Sicherheitswissen nach (`secure_knowledge`):
  Malware-Ports, Malware-Familien wie Mirai, Emotet, Ransomware, Krypto-Miner und RATs,
  häufige Schwachstellen und was man dagegen tut.
- **Abwehr per SSH** (aus ab Werk): Mit **VM für Abwehr nutzen** darf Secure Pro über die VM
  Ports sperren, Geräte aus dem Heimnetz aussperren, Dienste stoppen und das wieder aufheben.
  Die Befehle kommen aus festen Vorlagen (ufw, firewalld, iptables oder Windows-Firewall).
  Jeder Befehl braucht dein Ja im Secure-Pro-Chat, mit Fingerabdruck des Geräts. Den Router,
  Aquaticy, das Gerät selbst und SSH (Port 22) sperrt Secure Pro nie. Die VM braucht dafür
  „Auch ins lokale Netz“ und „Ins eigene Netz sehen dürfen“. Ohne dein Ja handelt Secure Pro
  nie, auch nicht bei einem Angriff: Es meldet sich und schlägt die Abwehr vor.

Die Einstellungen sind aufgeräumt: Secure Pro und Messenger haben eigene Abschnitte, die
Rechts-Leitplanken stehen bei ihren Regeln, der echte Browser bei der Suche, der SSH-Hinweis bei
der VM. `aquaticy setup` fragt nicht mehr nach den Agenten: Sie sind an. Ausschalten kannst du
sie unter **Einstellungen → Helfer & Grenzen → Fragen automatisch aufteilen**.

**Neu in 14.0.3 Sol:** Secure Pro hat einen eigenen LLM-Chat mit defensiven Werkzeugen.
Die Einrichtung liegt unter **Einstellungen → Zuhause & Netz → Secure Pro** und erscheint nach dem Einschalten.
Router und Prüfbereich werden vorgeschlagen. Bestätige dort dein eigenes Netz, bevor die Prüfung startet.
Linux-Hostrouten mit `/32` verdrängen den Netzbereich nicht mehr. Alte Freigaben werden nicht still erweitert:
Wenn bisher nur eine Adresse erlaubt war, bestätigst du den größeren Vorschlag in den Einstellungen erneut.
Neben TCP-Antworten zeigt Secure Pro die lokale Nachbartabelle. Diese Einträge können veraltet sein;
Geräte ohne offene TCP-Ports gelten deshalb nicht automatisch als aktiv erreichbar.
Neue Dienste und geänderte Geräteadressen erscheinen als Hinweise mit ihren möglichen harmlosen Ursachen.

Öffne danach den **Secure-Pro-Chat** und nutze dein gewähltes Chat-Modell.
Es kann Status und Geräte lesen, einen freigegebenen Scan anfordern und einzelne Dienste lesend prüfen:
SSH-Banner ohne Anmeldung, HTTP-Header ohne Weiterleitung und TLS mit Zertifikatsprüfung.
Öffentliche Recherche zu Hersteller, Produkt, Firmware und CVE hilft bei bekannten Schwachstellen.
Die Recherchewerkzeuge nehmen keine lokalen IPs, MAC-Adressen oder E-Mail-Adressen als Suchanfrage an.
Seiten werden nur aus den zurückgegebenen Suchtreffern und mit den bestehenden Web-Sicherheitsprüfungen gelesen.
Das Modell erklärt Messwerte, Stärken, Grenzen und sichere Einstellungen im Gespräch.
Es hat dabei keine Shell, SSH-Anmeldung, Speicher- oder Einstellungsrechte und erweitert nie die Netzfreigabe.
Ungeprüfte Banner oder passende Ports bestätigen keine CVE. Produkt und betroffene Version müssen passen.

Malware lässt sich weiterhin nur mit ClamAV in ausdrücklich lokal freigegebenen Dateien prüfen.
Eine Prüfung aller Dateien anderer Geräte und eine Aufzeichnung des Netzwerkverkehrs findet nicht statt.
Verdächtige Beobachtungen sind keine bestätigte Infektion. Bei Cloud-Modellen gehen deine Nachrichten
und ausgewählte Befunde an den gewählten Modellanbieter. Für lokale Verarbeitung wähle ein lokales Modell.

**Neu in 14.0.2 Sol:** OpenSSH aus der aktivierten VM zu eigenen Geräten im Heimnetz.
Aktiviere im Code-Chat die VM und unter Einstellungen sowohl die Netzsuche als auch
**Auch ins lokale Netz** (Ultra). Aquaticy erhält dann das Werkzeug `lan_ssh`.
Mit `action=key` erstellt es ein Schlüsselpaar in der VM und zeigt nur den öffentlichen Teil.
Diesen gibst du am Zielgerät frei. Private Schlüssel oder Passwörter gehören nicht in den Chat.
`action=inspect` zeigt die öffentlichen Hostschlüssel des genannten Geräts, ohne Anmeldung.
Vergleiche den SHA256-Fingerabdruck direkt am Gerät, etwa mit
`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` auf dem Zielgerät.
`action=run` führt einen Befehl mit dem bestätigten Hostschlüssel und deiner Freigabe aus.
SSH-Ausgaben gelten als fremder Inhalt. Das SSH-Werkzeug nutzt keine Passwortversuche
oder automatische Weiterleitungen.
Ein Zeitlimit beendet die Verbindung; es macht bereits erfolgte Änderungen am Gerät nicht rückgängig.

Das Standardabbild bekommt `openssh-client` beim nächsten VM-Start automatisch.
Laufende VMs werden dafür nicht gelöscht. Eine alte VM ohne OpenSSH muss zuvor beendet werden.
Dabei und nach 20 Minuten Ruhe verschwinden ihre Dateien und Schlüssel wie bisher.
Für eigene Abbilder muss `openssh-client` selbst enthalten sein. Aquaticy startet keinen SSH-Server
und übernimmt keine Schlüssel oder SSH-Konfiguration vom Host. Coworker erhalten dieses Werkzeug nicht.
Die allgemeine VM-Netzfreigabe erlaubt weiterhin auch eigenen Programmen Zugriff auf das Heimnetz.

**Neu in 14.0.1 Sol:** Die Dateiprüfung meldet fehlendes ClamAV ausdrücklich.
Verschobene Ordner und nachträglich eingesetzte symbolische Verknüpfungen erweitern die Freigabe nicht.
Nach geänderter Freigabe zeigt Secure Pro erst wieder Ergebnisse aus der aktuellen Konfiguration.
Einstellungen und Prüfberichte werden vollständig und mit privaten Dateirechten ersetzt.
Ein Schreibfehler lässt den bisherigen Stand erhalten.
Unter Windows berücksichtigt die Router-Erkennung die Priorität der Standardrouten.
Fehler beim Zugriff auf Sprachmodelle legen die Einstellungen nicht mehr lahm.

**Neu in 14.0.1 Terra:** Secure Pro schlägt die Router-IP und einen privaten Prüfbereich vor.
Öffne den Secure-Pro-Chat, kontrolliere den Vorschlag und bestätige deine Berechtigung für dieses Netz.
Mit **Router testen und starten** prüfst du die Erreichbarkeit und startest die Überwachung.
Die Route stammt vom Aquaticy-Server; bei VPNs oder Containern kann es ein anderes Netz sein.
Du kannst Router-IP und Prüfbereich ändern oder das Netz weiterhin von Hand freigeben.
Die Anzeige aktualisiert sich während des geöffneten Chats und pausiert in versteckten Tabs.
Sie zeigt Fortschritt, letzte abgeschlossene Prüfung, Fehler, positive Beobachtungen und Prüfhinweise.
Keine Antwort bedeutet keinen Sicherheitsnachweis. Ein antwortender HTTPS-Port belegt
weder TLS noch gültige Zertifikate.
Secure Pro führt keine Anmeldung, Passwortversuche oder Angriffe durch.
Es verändert keine Router-Einstellungen.

**Neu in 14.0.1 Luna:** Der Besitzer findet Secure Pro und Sprachnachrichten unter
**Einstellungen → Dev settings**. Secure Pro öffnet einen eigenen, dauerhaft markierten Chat.
Dort bestätigst du dein privates Netz, startest Prüfungen und fragst den Status ab.
Die Überwachung lässt sich im Chat oder in den Einstellungen wieder ausschalten.
Nach einer Prüfung zeigt „Status“ die letzten Hinweise. Ein offener Port ist kein Infektionsnachweis.
Sprachnachrichten schaltest du dort an oder aus. Programme und Modell brauchen einmalig
`aquaticy voice` im Terminal; der Browser installiert keine Programme oder Modelle.
Diese hostweiten Funktionen verwaltet nur der angemeldete Besitzer im Einzelkonto-Modus.
Lokale Dateiordner für ClamAV werden weiterhin im Terminal freigegeben.

**Neu in 14.0.0 Luna:** lokale Sprachnachrichten und die freiwillige Netzprüfung Secure Pro.

`aquaticy setup --voice --secure-pro` richtet beide Funktionen ein.
Bestehende Installationen können `aquaticy voice` oder `aquaticy secure-pro` einzeln aufrufen.
Die erstmalige Programmeinrichtung erfolgt im Terminal, mit den Rechten des Betreibers.

**Sprachnachrichten:** Aktiviere die WhatsApp-/Signal-Brücke und gib nur vertrauenswürdige
Einzelkontakte frei. Eigener Chat und freigegebene Nummern dürfen Audios bis 90 Sekunden
und 12 MiB schicken. Gruppen und fremde Kontakte werden nicht transkribiert.
Antworten auf Audio kommen als kurze Sprachnachricht und zusätzlich als Text.
Bei Textfragen kannst du „Antworte als Sprachnachricht“ ergänzen.
Der vollständige Antworttext bleibt im Chat; Audioantworten sind auf 90 Sekunden begrenzt.
Alle Transkripte durchlaufen die normalen Werkzeugberechtigungen und Sicherheitsprüfungen.
Whisper verarbeitet eingehende Sprache lokal, eSpeak erzeugt die deutsche Stimme.
Die Einrichtung lädt einmalig das Whisper-Modell und bei Bedarf Python-Pakete herunter.
Unter Linux kann sie FFmpeg und eSpeak NG nach Bestätigung über apt installieren.
Andere Systeme benötigen FFmpeg und eSpeak NG im Programmpfad.
Während der Transkription werden keine Audios an einen Sprach-Cloudanbieter gesendet.
Der Antworttext geht wie bei normalen Chats an das gewählte Sprachmodell.
Temporäre Aquaticy-Audiodateien werden gelöscht; Transkripte gehören zum normalen Chatverlauf.
Signal-cli verwaltet empfangene Originalanhänge in seinem eigenen lokalen Speicher.
`aquaticy voice --disable` schaltet die Sprachverarbeitung aus.
Telefonate, Anrufannahme und automatisches Anrufen sind nicht enthalten.

**Secure Pro:** Du bestätigst ein eigenes privates Netz mit höchstens 256 Adressen.
Aquaticy prüft alle 15 Minuten erreichbare Geräte und ausgewählte offene Dienste.
Neue Geräte und riskante Dienste sind Prüfhinweise, keine nachgewiesenen CVEs oder Infektionen.
Es gibt keine Passwortversuche, Exploits, automatischen Reparaturen oder Löschungen.
Optional prüft ein installiertes ClamAV einen ausdrücklich ausgewählten lokalen Ordner.
Installiere dafür ClamAV und aktuelle Signaturen, etwa mit `sudo apt install clamav`
und `sudo freshclam`. Ohne diesen Schritt gibt es keine Malware-Prüfung von Dateien.
Andere Gerätefestplatten und verschlüsselter Netzwerkverkehr werden nicht untersucht.
Malwarefunde und Scannerfehler werden klar unterschieden; Fehler bedeuten kein sauberes Ergebnis.
Der lokale Bericht `secure-pro-report.json` liegt geschützt im Aquaticy-Datenordner.
Im Einzelkonto-Modus gehen Warnungen ausschließlich in den eigenen Chat des Besitzers.
Messenger müssen dafür gekoppelt und eingeschaltet sein. Im Mehrkonten-Modus erfolgt kein Versand.
Nicht zugestellte Hinweise werden beim nächsten Prüflauf erneut versucht.
Starte eine bereits laufende Weboberfläche nach dem Aktivieren neu.
`aquaticy secure-pro --disable` beendet weitere Prüfungen und Warnungen.
Beide Funktionen sind standardmäßig ausgeschaltet.


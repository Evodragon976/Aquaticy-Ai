// Haeufige Woerter, die einem Stichwort aehneln, aber keins sind.
//
// 20.2.5: Die Tippfehler-Korrektur las "weit" als "whit" (Pfingstmontag), "weiter" als "wetter",
// "darum" als "datum" und "Training" als "raining": "Wie weit ist der Mond entfernt?" nannte einen
// Feiertag. Woerter aus dieser Liste bleiben, wie sie sind. Gefaltet geschrieben (ae, oe, ue, ss).

export const ECHTE_WOERTER = new Set(`
abende abends abfragen abgebaut abgeht abgerufen abgeschrieben abgibt abgleich abhilfe ablaeuft
able abraten abrechnen abschaffen achse acht acre aendere aenderte aerztlichen aktuell aktuelle
aktuellen aktueller albeit alex allein allemal allies ally almighty alot altes anbieten andenken
anderem anderen anderer anderes andern anders andre anfragen angebaut angeht angemacht angerufen
angeschrieben angibt anmeldungen anrede anregen ansieht anzahl apologise apologize arbeite
arbeiten arbeiter arbeitet arbeits area arge arme arne arte attach audi aufgebaut aufgeht
aufgemacht aufgerufen aufgeschrieben aufm aufmachen aufregen aufrichtig ausdenken ausgebaut
ausgeht ausgemacht ausgerufen ausgeschrieben ausgibt ausgleich ausleben ausm ausmachen
ausrechnen ausrede aussieht aussteht ausweg bahn bait bali ball bare bark bars bass bath baut
beard beast beat beate beaten bedenken befragen befunden beidem beiden beider beihilfe beileid
beim beirat bekommst belasten belieben belt bent berechnen bern bert besagten beschaffen
beschreibe beschreiben beschrieben beschriebene besen besetzen besitzen besprichst bestanden
bestehen bestellt bestens bestes bete betrag bets bett betten beute bewaehrung bias bids biegen
bienen bietet bild bildeten bind binden binder bing bird bite bitter bittere bittet blei
blossstellen board boat bold bolt bonn boot borne boss bote both bots bout boxed bred brei brot
browser bugs build burn buses bush busse busy buys byte cafe cage cake came cans cant cape cared
cares carey carl carr cars cart case cave chart chats cheat cheated cheeks cheer chefin chefs
chen chew chief christian christians christus clan clause coast coats coil compiler composer
computed computern computers cook coole cooles core cost create creates creation creators
creature creatures credited cure currently dabei dach dahinter dale damaging dame damn danach
dance danny dare dark darsteller darstellt darum dasein dash dass dastehen dasteht data
dateiname dateinamen datetime dato datums dauer dave dawn daytime deadline dear decken deer
define deinem deinen deiner deines demnach demo dems denkend denkens denker dennis dennoch dense
desaster design designed designer designs deutlich deutsche deutschem deutschen deutscher
deutsches developers dicht dick dieb died dies diet dime ding dirk dirt dish ditch dive doch
dome dont dope doping dose dove drank dreh dreimal drew drin drone duenn duenne dying each
easier eastern echo echten echtes ehrlichen eich eigen eigentliche eigentlichen eignen eile
eingebaut eingeht einheiten einmal einsame einsamen einschlaf einst einstellt einverstanden
einzahl eisen elster empfunden endungen englische englischen englischer entschaedigung
entschuldigen entschuldigt entwickeln entwickelte entwickelten erdinner ereignet erfinde
erfindet erfragen erfuellt erfuhren erfundene erfundenen erin erkennst erklaeren erklaerte
erklaerten erkunden erkundet errungen erstellen erstellte erster erwecken erziehung euer eugh
eures ewigkeiten exchanged exchanges faehigkeit farben fare fasching feature featured feeding
fehlern fehlerrate feierabend feierten feigling ferien ferientag ferientage feuer fiat firm
firms fist fits fixtures ford foremost forgot fork formal fort four frage fragend fragment
fragten fraktionen frances francis frank franke franklin franz franzoesische franzoesischen
franzoesischer frauen freezing freunden frog froh fuehle fuehlten fuehren fuehrten fuehrung fuel
fuellen fuern fuers fuhr funktion funktionieren funktioniert funktionierte gate gebaute gebauten
gebauter gebieten geborene geborenen geborgen geboten gebracht geburten geburtstage gecacht
gedacht gedenken gefecht gefuehlen gefunden gehe gehoeren gehoerst gelacht gelaufen gelitten
gelungen gemachte gemachten gemischt genaue genaues genauso genf geniale genialen genua gera
geraucht gerd germania germans germany gerne gerueckt geschaffen geschieden geschlecht
geschriebene geschriebenen geschriebener geschriebenes geschrien gest gestanden gesteckt
gestellt gewinner gewissen gewisser geworben geworden geworfen gibst gibts gift gilt ging
gleiche gleichem gleichen gleicher gleiches gleicht glich glueckliche gluecklichen gluecklicher
glueckliches gluten goin gold goods goodwill gotta gottes grass greet greeting greta grob groko
gros grossartige grossartigen grossartiger grossartiges grow gruesse gruessen gruesst gruss
guess guete guns gutgeschrieben guthaben guys haelften hafen hagen haie haken halb halben halfen
hall halle halls hamm hare hasen hash hass hasse hasst hattest haube hauen haus hausen hauser
hauses havel headline heat heben heer hefte heiden heil heim hein heirat heiraten held helden
helen helfer helfern helft helle hellen helm helplines helps herrliche herrlichen herrlicher
herstellen hersteller herstellern herstellers herstellt herzlich herzliche herzliches heut
hierauf hieraus hierbei hierfuer hiermit hierueber hiervon hierzu hinten hintere hinteren
hinterfragen hinterm hintern hinunter hire hoechste hoechsten hoechster hoer hoert hold holt
holy holz hoping horst host house huete huhn humans hunter hust ichs ihre ihren ilse inch innen
insist install intake interessante interessanten interessanter interessantes interessen ionen
isch isnt isst ists italienische italienischen italienischer jahreszeiten japanisch jobs kahn
kalenderwochen kane kant kanu kasse kenn kennt kerze kindheit kinn kiss klara klare klares
klassen klub kluge knew knot known knows knox kommt kraus krug kruse kuerze kursen kurzes
kurzname lager laid lama langeweile langweiler langweilige lara laser laster late latex latter
lauer laute lauter layer lead least lebend lebenden lebendige lebendigen lebendiges lebens leber
lebt lebte lebten lectures legen legst legte leichter leide leistungen leitung lend lesben lesen
lest letzt letztem letzten letztens letzter letztere letztes leuten leyen liar liebend liebes
liebevoll liebling lieblinge liebst liebsten liebte lief liefen liege liegen lies life liga like
lila limb lime lina line lisa liter lived liver lives loben lobt logs lone losgeht loss
loswerden loved lovely lover loves machinery machines machten mack maedchen maerchen maier mail
makers makes makler maler mali mall malt manch manchen mancher mandate manly march marker mary
maschinell maschinen masculine mass match mate math maths mauer maul mayer mbit meal measures
megan mehreren mehrerer mehrwert meine meines meins meint meintest meinungen menschen mercy
merklich mess messungen meta metall mice mick milch mint miss mitarbeit mitch mitdenken
mitgemacht mitgibt mithilfe mitleid mitmachen mittags mittig mode moegen mood moor moos morden
morgan morgens morgigen mornings moron moss most mounting mourning muehe munde music musstest
nachdem nachdenken nachfragen nachhilfe nachmittag nachname nachnamen nachrechnen nachrede
nachricht nachsieht nachteil nackt naechst naechstenliebe naechten nahe nahen nahmen naht namens
nase nasen nash nate neben nein nenne nennt neon neos nette nettes netto netz neuheiten neuss
neuste neusten nichte nichts nick nico niece nike nine noah notch ober obersten obgleich
oertlichen older olds ongoing oper order osten ostersonntag over painting papst para parteien
pass passe passte past pearson perfectly perfekte perfekten perfekter perfektes persona personal
personen persons pesos pest peterson pfand pfingstsonntag pine pink pins pint plan pleased
pleasure pond predator price pride prize program programmen programmer programmes programmieren
programmiert programms programs pruegeln race rage rail rains rainy raising rande randy rang
rank rape rare rasen rast ratlos ratte ratten raute raven read reale realm rear rebel reden
redet reds reed regale rege regeln regelung regent regentag regex regionen regler regret rein
reinen reinheit remaining reminder rene rennen respect respects respektlos retaining retired
reue rewe richtige richtigen richtiger richtiges richtung ride riegel rind riot robots robuster
rode rogers roof room roots rost rote roten roter rover rude ruegen ruhezeit ruin ruiniert
ruining rund sach saga sage sagt said sang sanktionen sarg schaedel schaeden schaefer schaelen
schaemen schaerfer schaetze schaetzt schaf schaffen schau scheibe scheiben scheinen schieben
schien schienen schlacht schlaeft schlafe schlafen schlagzeile schlauch schlauer schlechte
schlechtem schlechten schlechter schlechtes schleife schlepper schlicht schlichte schlucht
schmeckt schneide schneidet schneien schnelle schnepfe scho schob schoeneres schoensten
schoepfen schonmal schonzeit schraube schreib schreiben schreiber schreibst schreibt schreie
schreiner schreit schreitet schutz schwartz schweben schweden schwefel schweigt schweine
schweren schweres schwoeren screamed seal seals season seat seats sechsten segen sehen seien
sein sekt sell send sendungen serves sets seven shark shaw sheep shell shoe shop shot shown
shows siblings sick siegt siehe siehst sigh sight sing sink sinn sins sitze sleeps sleepy smell
sneak snowden sobald sodann sogleich sohn sonnigen sonniger sore soviele sowieso spaete spaeten
spaetere spaeteren spaeterer spaeteres spalt spanische spanischen spanischer spanish spark spart
speaks spear speck speeches spell spite spitz spitzen spon spoon sprecher spricht spritze
spritzen sprueche stack staerke staerken staerker stake stall stammt star starb starkem starken
starker starkes starr starre stars starte steak steal steck stecke steckte steckten steel steep
steh stehe steil stella stelle stellt stets stich still stimmst streiche stuehlen such superb
superman supper surf surge sven sweep taco taetigkeiten tags tail taken takes takt talk tank
tanks tape taste tate tausende tausenden tausender teach teil tells temperatures tent tested
testen testet teuerste teuersten text texte texting than them then theo thereof theres thesen
they think thinks three tide tied tiere tierisch ties tile tiles timo tisch toechter told tolle
tolles tool topf topping tops tory totale traeumen traeumt trag trainers trainieren trainierte
training trainings trank traurige traurigen trauriger tray treating tried troll troy trusting
tschad tuere tuerkische tuerkischen tuerkischer typing uebel ueben ueberaus ueberdenken ueberein
uebergeht uebergibt ueberleben uebernaechste uebers uebersee uebersieht ueberzogen uhrzeiten
umdenken umfragen umgebaut umgeschrieben umrechnung umschrieben understand ungleich ungluecklich
unschuldige unwetter update urkunden used vaeter vary vaters vatertag veil ventures vera verb
verbunden verdeckt verglichen verl verleihung vermeidung verneinung vers verschaffen
verschrieben versenden verstand verstellen verteilung verzeihen vettel vieh vieles vielfalt
vielzahl vier view villen volk volle volles volt vorabend voraus vorbei vorgeht vorgeschrieben
vorhaben vorhat vorherige vorhersagen vorliebe vorlieben vorm vormittag vorname vornamen vorrat
vorrede vors vorsieht vorstandes vorstellt vortag vorueber vorweg voter waehrend waehrungen
waeren wagen wahn wahr wahren wahrung wait wand wanderer wanderte wang wanna wanne want
warentest warf warfen warmen warnen warren wart warten wartest wash ways wechselkurse
wechselkursen weggeht wehe wehen wehr weiber weich weiche weicher weiches weiden weil weiler
weinheim weird weiser weisheit weiss weisse weissen weist weit weitem weiter weitere weiterem
weiteren weiterentwickelt weiterer weiteres weitergeht weiterhelfen weiterhilft weitermachen
weiters welch welle wells wels welt welten wenden wendungen wenn werbe werben werdende werdenden
werder werdet werfe werfen werke werken wessen weste westen wetten wetterau whats wheat wherein
whip white whites whoa whom whore wich wichtige wide widerstehen wieder wiedergeben wiese wiesen
wiesn wievielte wievielten wife wille willi willis willy wind wine wipe wirds wired wirf
wirkliche wirklichen wirklicher wirt wise wisse wissens wisst witten wochenenden wochenlang
wochentage wohnsitz wohnt wonach wonder wong wont word worden wore worin worn worum writer
wuerden wuerdest wunderschoen wunderschoene wunderschoener wunderschoenes wurden youre yours
zaehlung zahle zahlt zahltag zahn zart zeige zeigt zeit zeug zugeht zugemacht zugeschrieben
zugleich zugute zukommen zusammenarbeit zusammenleben zusteht zustimmen zwar zweimal zweit
`.trim().split(/\s+/));

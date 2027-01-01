"""Erkennt Betrug: gefaelschte Links, Betrugs-Nachrichten und nachgemachte Anmeldeseiten.

Alles laeuft auf dem Geraet. Kein Link wird aufgerufen, keine Nachricht verschickt. Die Pruefung
kennt die gaengigen Maschen auf Deutsch und Englisch; eine Garantie ist sie nicht.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, field
from itertools import pairwise
from urllib.parse import unquote, urlsplit

from .adressen import Adressen, stammadresse
from .befund import AB_GEFAHR, AB_VORSICHT, GEFAHR, SAUBER, VORSICHT, Hinweis

H = Hinweis


@dataclass
class Urteil:
    """Stufe, Punkte (0 bis 100) und die Gruende dafuer."""

    stufe: str = SAUBER
    punkte: int = 0
    hinweise: list[Hinweis] = field(default_factory=list)
    #: Welche Masche es ist, z. B. "Paket" oder "Enkeltrick".
    masche: str = ""

    def als_dict(self) -> dict[str, object]:
        return {"stufe": self.stufe, "punkte": self.punkte, "masche": self.masche, "gruende": [
            {"name": h.name, "de": h.de, "en": h.en} for h in self.hinweise]}


def _urteil(hinweise: list[Hinweis], masche: str = "") -> Urteil:
    beste: dict[str, Hinweis] = {}
    for h in hinweise:
        schluessel = h.gruppe or h.name
        if schluessel not in beste or h.punkte > beste[schluessel].punkte:
            beste[schluessel] = h
    reihe = sorted(beste.values(), key=lambda h: -h.punkte)
    summe = max(0, sum(h.punkte for h in reihe))
    stufe = GEFAHR if summe >= AB_GEFAHR else VORSICHT if summe >= AB_VORSICHT else SAUBER
    gruende = [h for h in reihe if h.punkte > 0][:5] if stufe != SAUBER else []
    return Urteil(stufe, min(summe, 100), gruende, masche if stufe != SAUBER else "")


# --- Links ---------------------------------------------------------------------------

#: Marke -> ihre echten Adressen. Taucht die Marke woanders auf, ist das ein Warnzeichen.
MARKEN: dict[str, tuple[str, ...]] = {
    "dhl": ("dhl.de", "dhl.com", "dhl", "deutschepost.de", "dhl-news.com"),
    "deutschepost": ("deutschepost.de", "dhl.de"), "dpd": ("dpd.com", "dpd.de", "dpd.co.uk"),
    "hermes": ("myhermes.de", "hermesworld.com", "hermes-europe.co.uk", "hermes.com"),
    "gls": ("gls-group.com", "gls-group.eu", "gls-pakete.de", "gls.de"),
    "ups": ("ups.com",), "fedex": ("fedex.com",), "usps": ("usps.com",),
    "royalmail": ("royalmail.com",), "evri": ("evri.com",),
    "paypal": ("paypal.com", "paypal.me", "paypal.de", "paypalobjects.com"),
    "klarna": ("klarna.com", "klarna.de"),
    "sparkasse": ("sparkasse.de", "s-kreditpartner.de", "berliner-sparkasse.de"),
    "volksbank": ("vr.de", "volksbank.de", "vobaeg.de"), "raiffeisen": ("vr.de", "raiffeisen.de",
                                                                      "raiffeisen.at", "raiffeisen.ch"),
    "postbank": ("postbank.de",), "commerzbank": ("commerzbank.de", "commerzbank.com"),
    "deutschebank": ("deutsche-bank.de", "db.com"), "comdirect": ("comdirect.de",),
    "consorsbank": ("consorsbank.de",), "ingdiba": ("ing.de", "ing-diba.de"), "dkb": ("dkb.de",),
    "santander": ("santander.de", "santander.com", "santander.co.uk"), "targobank": ("targobank.de",),
    "n26": ("n26.com",), "revolut": ("revolut.com",), "wise": ("wise.com",),
    "visa": ("visa.com", "visa.de", "visa.co.uk"), "mastercard": ("mastercard.com", "mastercard.de",
                                                                "mastercardconnect.com"),
    "amazon": ("amazon.de", "amazon.com", "amazon.co.uk", "amazonaws.com", "amazon.dev", "aboutamazon.com",
               "aboutamazon.de", "amazon.science", "amazon", "media-amazon.com", "ssl-images-amazon.com",
               "amazon-adsystem.com", "amazontrust.com", "amazoncognito.com", "amazonses.com",
               "amazonvideo.com", "amazonalexa.com", "amazoncrl.com", "amazonpay.com"),
    "ebay": ("ebay.de", "ebay.com", "ebay.co.uk", "ebaystatic.com", "ebayinc.com", "ebay-us.com",
             "ebay-kleinanzeigen.de"),
    "kleinanzeigen": ("kleinanzeigen.de", "ebay-kleinanzeigen.de"), "vinted": ("vinted.de", "vinted.com",
                                                                               "vinted.net", "vinted.co.uk"),
    "netflix": ("netflix.com", "netflix.net", "netflixstudios.com"),
    "disneyplus": ("disneyplus.com", "disney-plus.net"),
    "spotify": ("spotify.com", "spotify.link", "spotifycdn.com", "spotify.net", "spotify.dev",
                "tospotify.com", "byspotify.com"),
    "microsoft": ("microsoft.com", "microsoftonline.com", "microsoft.de", "microsoftstore.com", "microsoft",
                  "onmicrosoft.com", "s-microsoft.com", "microsoft365.com", "microsoftpersonalcontent.com",
                  "microsoftapp.net", "microsoftazuread-sso.com", "microsoft.net", "microsoft.us"),
    "office365": ("office.com", "microsoft.com", "office365.com"), "outlook": ("outlook.com", "live.com",
                                                                          "office.com", "microsoft.com",
                                                                          "outlookmobile.com"),
    "apple": ("apple.com", "apple.de", "apple", "cdn-apple.com", "apple-dns.net", "apple.news",
              "apple-cloudkit.com", "apple-mapkit.com", "applemusic.com", "applemediaservices.com"),
    "icloud": ("icloud.com", "apple.com", "icloud-content.com", "icloud.com.cn"),
    "google": ("google.com", "google.de", "google", "googleapis.com", "googleusercontent.com",
               "withgoogle.com", "googleblog.com", "google.co.uk", "googletagmanager.com",
               "google-analytics.com", "googlesyndication.com", "googleadservices.com", "googlevideo.com",
               "googletagservices.com", "googlezip.net", "googlehosted.com", "googlesource.com",
               "googlemail.com", "googlegroups.com", "googledomains.com", "googlecode.com"),
    "whatsapp": ("whatsapp.com", "whatsapp.net", "wa.me"), "telegram": ("telegram.org", "t.me",
                                                                        "telegram.me", "telegram.dog"),
    "instagram": ("instagram.com", "cdninstagram.com"), "facebook": ("facebook.com", "fb.com", "fb.me",
                                                                     "facebook.net", "facebookmail.com"),
    "tiktok": ("tiktok.com", "tiktokv.com", "tiktokcdn.com", "tiktokcdn-us.com", "tiktokcdn-eu.com",
               "tiktokshop.com", "tiktok.shop", "tiktokw.us", "tiktokv.eu", "tiktokv.us"),
    "steam": ("steampowered.com", "steamcommunity.com", "steamstatic.com", "steamserver.net",
              "steamcontent.com", "steamusercontent.com", "steam-chat.com", "steamgames.com"),
    "steamcommunity": ("steamcommunity.com",), "discord": ("discord.com", "discord.gg", "discordapp.com",
                                                           "discord.media", "discordapp.net",
                                                           "discordsays.com", "discord.new", "discord.gift"),
    "roblox": ("roblox.com", "rbxcdn.com"), "binance": ("binance.com", "binance.us", "binance.info",
                                                        "binance.vision"), "coinbase": ("coinbase.com",),
    "metamask": ("metamask.io",), "ledger": ("ledger.com",), "trezor": ("trezor.io",),
    "blockchain": ("blockchain.com", "blockchain.info"),
    "telekom": ("telekom.de", "telekom.com", "t-online.de", "telekom.net", "telekom-dienste.de"),
    "vodafone": ("vodafone.de", "vodafone.com", "vodafone.co.uk", "vodafone-ip.de", "vodafonemail.de"),
    "webde": ("web.de",), "gmx": ("gmx.net", "gmx.de", "gmx.com"),
    "elster": ("elster.de",), "finanzamt": ("elster.de", "bund.de", "bayern.de", "nrw.de"),
    "bundesfinanzministerium": ("bundesfinanzministerium.de",), "zoll": ("zoll.de",),
    "bundesagentur": ("arbeitsagentur.de",), "ausweisapp": ("ausweisapp.bund.de", "bund.de"),
}
#: Normale Woerter und echte Firmen, die einer Marke nur zufaellig aehneln.
_ECHTE_WOERTER = frozenset(
    "stream team steem teams finance finances apply apile appie telecom telkom telegraf telegra telesom postback "
    "postrank minted printed paypay klara klarnet elfster ulster easter oster leger ledge lodger medex fedeo "
    "tregor webce webed webdev google googol volksbanken santandere amazone amazonen vista visage wises".split())
#: Diese Marken sind auch normale Woerter: Sie zaehlen nur zusammen mit einem Anmelde-Wort.
_WORTMARKEN = frozenset("wise visa ups evri ledger blockchain steam zoll apple google outlook hermes "
                        "telegram discord gls amazon telekom raiffeisen volksbank sparkasse microsoft "
                        "facebook instagram whatsapp tiktok spotify netflix roblox binance".split())

_LOCKWORT = re.compile(
    r"login|log-in|signin|sign-in|anmeld|verif|secure|sicher|konto|account|update|aktualisier|bestaetig|"
    r"confirm|support|service|kunden|customer|tracking|sendung|paket|parcel|liefer|deliver|zustell|zahlung|"
    r"payment|billing|rechnung|refund|erstattung|gebuehr|unlock|entsperr|gesperrt|wallet|bonus|gewinn|prize|"
    r"gift|authent|banking|tan\b|phototan|push|verlaenger|renew|legitim|identi", re.IGNORECASE)

#: Endungen, die Betrueger besonders oft benutzen (billig, ohne Pruefung).
_BILLIG = frozenset("top xyz icu click buzz cfd sbs cyou rest quest bond monster lol zip mov gq cf tk ml "
                    "ga work live shop online site store fun vip win loan date men party review trade "
                    "stream download racing accountant science cricket faith webcam pw cc su life today "
                    "world center beauty hair skin makeup autos boats homes yachts".split())
_KURZ = frozenset("bit.ly tinyurl.com is.gd v.gd ow.ly cutt.ly rebrand.ly shorturl.at t.ly rb.gy "
                  "tiny.cc s.id qrco.de bl.ink soo.gd shorte.st adf.ly u.to clck.ru".split())
#: Hier kann jeder in Minuten eine Seite anlegen.
BAUKASTEN = ("weebly.com", "wixsite.com", "blogspot.com", "firebaseapp.com", "web.app", "pages.dev",
              "workers.dev", "netlify.app", "vercel.app", "github.io", "herokuapp.com", "glitch.me",
              "r2.dev", "myshopify.com", "square.site", "godaddysites.com", "webflow.io", "framer.app",
              "typedream.app", "notion.site", "duckdns.org", "ngrok.io", "ngrok-free.app",
              "trycloudflare.com", "000webhostapp.com", "sites.google.com", "ddns.net", "repl.co",
              "surge.sh", "translate.goog", "tempurl.host", "plesk.page")
_VERWECHSELT = str.maketrans({
    "0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "7": "t", "8": "b", "$": "s", "@": "a",
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ѕ": "s", "ԁ": "d",
    "ɡ": "g", "ⅼ": "l", "ο": "o", "α": "a", "ν": "v", "ı": "i", "ł": "l", "ø": "o", "ß": "ss"})


def _gleicht(teil: str) -> str:
    """Ersetzt Ziffern und fremde Buchstaben durch die, denen sie aehnlich sehen."""
    flach = unicodedata.normalize("NFKD", teil.lower())
    flach = "".join(c for c in flach if not unicodedata.combining(c)).translate(_VERWECHSELT)
    return flach.replace("rn", "m").replace("vv", "w")


def _abstand(a: str, b: str) -> int:
    """Wie viele Buchstaben sich unterscheiden (auch vertauscht, fehlend oder zu viel)."""
    if abs(len(a) - len(b)) > 1:
        return 9
    davor, reihe = list(range(len(b) + 1)), []
    vorvor: list[int] = []
    for i, x in enumerate(a, 1):
        reihe = [i]
        for j, y in enumerate(b, 1):
            wert = min(davor[j] + 1, reihe[j - 1] + 1, davor[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                wert = min(wert, vorvor[j - 2] + 1)
            reihe.append(wert)
        vorvor, davor = davor, reihe
    return reihe[-1] if reihe else len(b)


def _echt(stamm: str, rechner: str, marke: str) -> bool:
    if any(stamm == e or rechner == e or rechner.endswith("." + e) for e in MARKEN[marke]):
        return True
    # Grosse Firmen besitzen ihren Namen fast ueberall: amazon.in, vodafone.cz, google.co.il.
    name, _, ende = stamm.partition(".")
    land = ende.rpartition(".")[2]
    return name == marke and len(marke) >= 5 and len(land) == 2 and land not in _BILLIG and (
        ende not in ("cm", "co", "om", "ne", "nt"))


def _marke_im_namen(rechner: str) -> tuple[str, str] | None:
    """Welche fremde Marke eine Adresse nachmacht: (Marke, wie)."""
    stamm = stammadresse(rechner)
    stuecke = [s for s in re.split(r"[.\-_]", rechner) if s]
    kern = stamm.split(".")[0]
    for marke in MARKEN:
        if _echt(stamm, rechner, marke):
            return None
    # "pay-pal" ist zusammengesetzt "paypal". "octonus-teams" ergibt aber nicht "steam".
    paare = {a + b for a, b in pairwise(stuecke)}
    for marke in MARKEN:
        lang = len(marke) >= 5
        if marke in stuecke or marke in paare or (lang and any(_enthaelt(s, marke) for s in stuecke)):
            return marke, "name"
        if not lang:
            continue
        for stueck in {*stuecke, kern}:
            if stueck == marke or len(stueck) < 5 or stueck in _ECHTE_WOERTER:
                continue
            gleich = _gleicht(stueck)
            if marke == "icloud" and "cloud" in gleich and gleich != "lcloud":
                continue  # mcloud, qcloud, cloud: So heissen viele echte Dienste.
            if gleich == marke or (gleich != stueck and marke in gleich) or _abstand(stueck, marke) == 1:
                return marke, "aehnlich"
    return None


def _enthaelt(stueck: str, marke: str) -> bool:
    """``paypalhilfe`` enthaelt die Marke, ``rappler`` (apple) und ``hicloud`` (icloud) nicht."""
    ort = stueck.find(marke)
    if ort <= 0:
        return ort == 0
    am_ende = stueck.endswith(marke) and marke not in ("icloud", "steam")
    return len(marke) >= 7 or am_ende or bool(_LOCKWORT.search(stueck))


def _verkleidet(rechner: str) -> str:
    """Die Marke, wenn eine Adresse sie mit fremden Buchstaben schreibt (``pаypal`` kyrillisch)."""
    flach = _gleicht(rechner)
    if flach == rechner.lower():
        return ""
    stamm = stammadresse(flach)
    echt = next((m for m in MARKEN if _echt(stamm, flach, m)), "")
    aehnlich = _marke_im_namen(flach)
    return echt or (aehnlich[0] if aehnlich else "")


def adresse_pruefen(adresse: str, liste: Adressen | None = None) -> Urteil:
    """Bewertet einen Link, ohne ihn zu oeffnen. ``liste``: bekannte Betrugsseiten, wenn sie da ist."""
    roh = adresse.strip().strip("<>\"'")
    if not re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*:", roh):
        roh = "http://" + roh
    try:
        teile = urlsplit(roh)
        rechner, port = (teile.hostname or "").rstrip("."), teile.port
    except ValueError:
        return _urteil([H("Kaputt", 60, "Die Adresse ist absichtlich verworren.",
                          "The address is garbled on purpose.")])
    if teile.scheme in ("javascript", "data", "vbscript"):
        return _urteil([H("CodeLink", 100, "Der Link führt keinen Ort auf, sondern startet Code.",
                          "The link does not lead anywhere; it runs code.")])
    if teile.scheme not in ("http", "https", "ftp") or not rechner:
        return Urteil()
    funde: list[Hinweis] = []
    try:
        klar = rechner.encode("ascii").decode("idna") if "xn--" in rechner else rechner
    except (UnicodeError, ValueError):
        klar = rechner
    stamm = stammadresse(klar)
    ende = stamm.rpartition(".")[2]
    baukasten = any(klar == b or klar.endswith("." + b) for b in BAUKASTEN)
    rest = unquote(teile.path + "?" + teile.query).lower()
    nummer = bool(re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}|0x[0-9a-f]+|\d{8,10}", rechner))
    lokal = nummer and re.match(r"(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.", rechner)
    if lokal or rechner == "localhost" or rechner.endswith(".local"):
        return Urteil()
    if liste and liste.boese(rechner):
        funde.append(H("Bekannt", 100, "Die Seite steht auf einer Liste bekannter Betrugsseiten.",
                       "The site is on a list of known scam sites."))
    elif liste and not baukasten and liste.beliebt(rechner):
        return Urteil()  # Eine der meistbesuchten Seiten: Ihr Name aehnelt anderen nur zufaellig.

    if not klar.isascii() and (m := _verkleidet(klar)):
        funde.append(H("Doppelgänger", 100, f"Die Adresse sieht aus wie „{m}“, benutzt aber fremde "
                       "Buchstaben.", f"The address looks like “{m}” but uses foreign letters.",
                       "marke"))
    marke = None if nummer else _marke_im_namen(klar)
    if marke:
        name, wie = marke
        lockt = bool(_LOCKWORT.search(klar.replace(name, "")) or _LOCKWORT.search(rest))
        if wie == "aehnlich":
            funde.append(H("Tippfehler", 100 if lockt else 80,
                           f"Die Adresse ähnelt „{name}“, gehört aber jemand anderem.",
                           f"The address resembles “{name}” but belongs to someone else.", "marke"))
        elif name not in _WORTMARKEN or lockt or baukasten or ende in _BILLIG:
            zeichen = lockt + baukasten + (ende in _BILLIG)
            funde.append(H("Marke", 45 if not zeichen else 70 if zeichen == 1 else 85,
                           f"Die Adresse nennt „{name}“, gehört aber nicht dazu.",
                           f"The address mentions “{name}” but does not belong to it.", "marke"))
    if teile.username is not None:
        funde.append(H("Verstellt", 70, "Vor dem „@“ steht etwas anderes als das echte Ziel.",
                       "What stands before the “@” is not the real destination."))
    if nummer:
        funde.append(H("Nummer", 45, "Die Adresse besteht nur aus Zahlen statt aus einem Namen.",
                       "The address is made of numbers instead of a name."))
    if port not in (None, 80, 443, 8080, 8443):
        funde.append(H("Tür", 15, "Der Link benutzt einen ungewöhnlichen Eingang.",
                       "The link uses an unusual port."))
    if stamm in _KURZ:
        funde.append(H("Kurzlink", 25, "Ein Kurzlink verrät nicht, wohin er führt.",
                       "A short link does not reveal where it goes."))
    if ende in _BILLIG:
        funde.append(H("Endung", 20, f"Die Endung „.{ende}“ nutzen Betrüger besonders oft.",
                       f"Scammers use “.{ende}” addresses especially often."))
    if baukasten and (marke or _LOCKWORT.search(klar)):
        funde.append(H("Baukasten", 30, "Die Seite liegt bei einem Baukasten, wo jeder eine anlegen kann.",
                       "The page sits on a site builder where anyone can create one."))
    if klar.count("-") >= 3 or klar.count(".") >= 4:
        funde.append(H("Verschachtelt", 20, "Die Adresse ist ungewöhnlich lang und verschachtelt.",
                       "The address is unusually long and nested."))
    kern = stamm.split(".")[0]
    if len(kern) >= 10 and _zufaellig(kern):
        funde.append(H("Zufall", 25, "Der Name der Seite ist eine zufällige Zeichenfolge.",
                       "The site's name is a random string."))
    if re.search(r"\.(?:exe|scr|apk|msi|bat|cmd|js|vbs|hta|ps1|iso|img|lnk|jar)(?:$|[?#&/])", rest):
        funde.append(H("Programm", 35, "Der Link lädt ein Programm herunter.",
                       "The link downloads a program."))
    if len(funde) >= 1 and _LOCKWORT.search(klar + rest) and not marke:
        funde.append(H("Lockwort", 15, "Die Adresse lockt mit Wörtern wie „Konto“ oder „Zahlung“.",
                       "The address lures with words like “account” or “payment”."))
    if teile.scheme == "http" and funde:
        funde.append(H("Offen", 10, "Die Verbindung ist nicht verschlüsselt.",
                       "The connection is not encrypted."))
    return _urteil(funde, "Link")


def _zufaellig(name: str) -> bool:
    """Kaum Selbstlaute oder viele Ziffern dazwischen: So heisst keine echte Firma."""
    buchstaben = [c for c in name if c.isalpha()]
    ziffern = sum(c.isdigit() for c in name)
    wechsel = len(re.findall(r"[a-z]\d|\d[a-z]", name))
    if len(buchstaben) < 6:
        return ziffern >= 6
    selbst = sum(c in "aeiouyäöü" for c in buchstaben) / len(buchstaben)
    lang = max((len(k) for k in re.findall(r"[bcdfghjklmnpqrstvwxz]+", name)), default=0)
    return wechsel >= 3 or selbst < 0.18 or (lang >= 6 and selbst < 0.3)


# --- Nachrichten --------------------------------------------------------------------------

ADRESSE = re.compile(
    r"(?:https?://|www\.)[^\s<>\"'()]+|(?<![\w@.])(?:[a-z0-9-]{1,63}\.){1,5}(?:de|com|net|org|info|top|xyz|"
    r"icu|click|shop|online|site|store|vip|live|app|io|me|cc|ly|to|eu|at|ch|uk|us|ru|cn|co|biz|life|cfd|sbs|"
    r"cyou|link|page|dev|gd|st)(?:/[^\s<>\"'()]*)?(?![\w@])", re.IGNORECASE)


def _t(muster: str) -> re.Pattern[str]:
    return re.compile(muster, re.IGNORECASE)


_EILE = _t(r"\bsofort\b|umgehend|dringend|innerhalb (?:von )?(?:\d+|der nächsten) ?(?:stunden|h\b|tagen?|minuten)|"
           r"heute noch|letzte (?:mahnung|warnung|chance|erinnerung)|bis (?:heute|morgen)|läuft (?:heute|morgen|"
           r"bald|am|in)|nur noch (?:heute|\d+)|immediately|urgent|within \d+ ?(?:hours?|hrs?|minutes?|days?)|"
           r"final (?:notice|warning|reminder)|act now|expires? (?:today|soon|in)|last chance|as soon as "
           r"possible|\basap\b|24 ?(?:h|std|stunden|hours)")
_DROHUNG = _t(r"gesperrt|eingeschränkt|deaktiviert|gelöscht werden|sperrung|vorübergehend|pfändung|inkasso|"
              r"strafverfahren|haftbefehl|vollstreckung|unbefugte[nr]? zugriff|verdächtige aktivität|"
              r"ungewöhnliche (?:aktivität|anmeldung)|suspended|locked|restricted|deactivated|disabled|"
              r"arrest|legal action|lawsuit|unusual (?:activity|sign-?in)|unauthori[sz]ed|will be (?:closed|"
              r"deleted|terminated)")
_GEHEIM = _t(r"(?:pin|tan|passwor[dt]|kennwort|zugangsdaten|kreditkarten?(?:daten|nummer)?|kartendaten|cvv|"
             r"iban|seed ?phrase|wiederherstellungs(?:phrase|wörter)|recovery phrase|12 wörter|private key|"
             r"card (?:number|details)|social security|ssn|ausweis(?:foto|kopie)|login (?:details|data))\b")
_BITTE = _t(r"\b(?:bestätigen|verifizieren|aktualisieren|eingeben|angeben|mitteilen|senden|schicken|schick|"
            r"sende|klicken|klick|öffnen|folgen|anmelden|einloggen|legitimieren|überweisen|überweis|bezahlen|"
            r"zahlen|confirm|verify|update|enter|provide|send|click|tap|log ?in|sign ?in|pay|submit|validate)")
_CODE = _t(r"(?:schick|send|gib|give|nenn|tell|forward|leite)\w*[^.!?\n]{0,40}(?:den|the|deinen|your|einen|mir den)"
           r"[^.!?\n]{0,30}(?:code|sms-?code|bestätigungscode|verification code)|"
           r"(?:aus versehen|versehentlich|by (?:mistake|accident))[\s\S]{0,80}\b(?:code|sms)\b[\s\S]{0,120}"
           r"(?:schick|send|gib|give|forward|leite)|\b(?:code|sms)\b[\s\S]{0,60}(?:aus versehen|versehentlich|"
           r"by (?:mistake|accident))[\s\S]{0,120}(?:schick|send|gib|give|forward|leite)")
_BEZAHLWEG = _t(r"(?:google ?play|apple|itunes|steam|amazon|paysafe|razer)[ -]?(?:gift ?)?(?:karten?|cards?|"
                r"guthaben(?:karten?)?|gutschein\w*|codes?)|western union|moneygram|bitcoin|\bbtc\b|\busdt\b|"
                r"\beth\b|krypto|crypto|paysafecard|geschenkkarten?|gift ?cards?")
_KONTAKT = _t(r"(?:whatsapp|telegram|signal)[^.!?\n]{0,40}(?:\+?\d[\d /-]{6,}|https?://|wa\.me|t\.me|schreib|"
              r"melde|kontakt|contact|message|write|add)|(?:schreib|melde|kontaktier|contact|message|text|add)"
              r"[^.!?\n]{0,40}(?:whatsapp|telegram)|wa\.me/|t\.me/")
_GELD = _t(r"(?:€|\$|£|eur\b|euro\b|usd\b|dollar)\s?\d[\d.,]*|\d[\d.,]*\s?(?:€|\$|£|eur\b|euro\b|usd\b|dollar)")

_MASCHEN: tuple[tuple[str, int, str, str, re.Pattern[str]], ...] = (
    ("Enkeltrick", 70, "So beginnt der Trick mit der „neuen Nummer“: Betrüger geben sich als Kind oder "
     "Freund aus.", "This is how the “new number” trick starts: scammers pretend to be your child or a "
     "friend.",
     _t(r"(?:hallo|hi|hey|liebe[rs]?)?\s*(?:mama|papa|mutti|vati|oma|opa|mum|mom|dad)\b[\s\S]{0,200}(?:handy|"
        r"telefon|phone|smartphone|nummer|number|sim)[\s\S]{0,120}(?:kaputt|verloren|neu|new|broken|lost|"
        r"wasser|water|defekt|dropped|runtergefallen)|(?:das ist |this is )(?:meine|my)[^.!?\n]{0,20}(?:neue|new) "
        r"(?:handy)?(?:nummer|number)[\s\S]{0,200}(?:alte|old|kaputt|broken|lösch|delete|speicher|save|"
        r"überweis|geld|money)|(?:handy|phone)[^.!?\n]{0,40}(?:kaputt|broken|verloren|lost)[\s\S]{0,200}(?:"
        r"überweis|geld|money|rechnung|bill|bezahl|pay|whatsapp)")),
    ("Paket", 45, "Betrüger verschicken massenhaft falsche Paket-Nachrichten.",
     "Scammers send fake parcel messages in bulk.",
     _t(r"(?:paket|sendung|lieferung|zustellung|päckchen|parcel|package|delivery|shipment|dhl|dpd|hermes|gls|ups|"
        r"fedex|usps|royal mail|evri)[\s\S]{0,200}(?:nicht zugestellt|konnte(?:n wir)? nicht|zollgebühr|"
        r"zoll(?:amt)?|gebühr|porto|versandkosten|adresse (?:bestätigen|aktualisieren|unvollständig|falsch)|"
        r"zurückgehalten|angehalten|failed|could not be delivered|customs|unpaid|fee|redeliver|on hold|"
        r"incomplete address|update your address|undeliver)")),
    ("Bank", 45, "Banken und Bezahldienste fragen so nie nach deinen Daten.",
     "Banks and payment services never ask for your details like this.",
     _t(r"(?:sparkasse|volksbank|postbank|commerzbank|deutsche bank|\bing\b|dkb|n26|comdirect|paypal|klarna|"
        r"visa|mastercard|kreditkarte|konto|online-?banking|push-?tan|photo-?tan|s-pushtan|secure ?go|bank|"
        r"account|credit card)[\s\S]{0,260}(?:läuft (?:am|ab|heute|bald|in)|abgelaufen|gesperrt|eingeschränkt|"
        r"bestätig|verifizier|aktualisier|reaktivier|registrier|ungewöhnlich|unbefugt|verdächtig|expired?|"
        r"suspended|locked|restricted|verify|confirm|unusual|unauthori[sz]ed|limited)")),
    ("Behörde", 50, "Ämter verschicken keine Zahlungslinks per Nachricht.",
     "Government offices do not send payment links by message.",
     _t(r"(?:finanzamt|elster|bundeszentralamt|steuer(?:erstattung|rückzahlung)|zoll|polizei|interpol|europol|"
        r"staatsanwaltschaft|bundesregierung|krankenkasse|rentenversicherung|bußgeld|parkverstoß|irs|hmrc|"
        r"tax refund|customs office|police|toll|parking (?:fine|charge)|social security)[\s\S]{0,260}(?:"
        r"erstattung|rückerstattung|guthaben|forderung|zahlung|bezahl|überweis|haftbefehl|verfahren|refund|"
        r"unpaid|outstanding|payment|pay |warrant|arrest|claim)")),
    ("Gewinn", 60, "Wer nichts mitgespielt hat, hat auch nichts gewonnen.",
     "If you did not enter, you did not win.",
     _t(r"(?:herzlichen glückwunsch|congratulations?|glückwunsch|sie (?:haben|wurden)|you(?:'ve| have)|du hast)"
        r"[\s\S]{0,160}(?:gewonnen|gewinner|ausgewählt|auserwählt|won\b|winner|selected|prize|preis|iphone|"
        r"gutschein|voucher|lotter|jackpot)")),
    ("Geldanlage", 60, "Hohe Gewinne ohne Risiko gibt es nicht. So arbeiten Anlagebetrüger.",
     "There are no high profits without risk. This is how investment scammers work.",
     _t(r"(?:investier|invest|trading|krypto|crypto|bitcoin|forex|aktien)[\s\S]{0,260}(?:garantiert|guaranteed|"
        r"ohne risiko|risk[- ]?free|passives einkommen|passive income|verdoppel|double your|\d{2,4} ?%|täglich|"
        r"daily|finanziell(?:e)? (?:freiheit|unabhängig)|financial freedom|rendite|geheimtipp|profit)")),
    ("Job", 55, "Leichte Arbeit für viel Geld: So werben Betrüger um Mithelfer und Vorkasse.",
     "Easy work for lots of money: this is how scammers recruit helpers or collect fees.",
     _t(r"(?:nebenjob|homeoffice|home office|heimarbeit|teilzeit|job(?:angebot)?|recruit|remote (?:work|job)|"
        r"part[- ]?time|hr (?:manager|department)|personalvermittl)[\s\S]{0,260}(?:\d{2,4} ?(?:€|euro|eur|\$|usd)"
        r"|(?:€|\$) ?\d{2,4}|pro tag|täglich|per day|daily|a day)[\s\S]{0,260}(?:whatsapp|telegram|schreib|"
        r"kontakt|contact|message|reply|antwort|link)")),
    ("Erpressung", 80, "Das ist Massenbetrug. Die Aufnahmen gibt es nicht – nicht zahlen.",
     "This is a mass scam. The recordings do not exist – do not pay.",
     _t(r"(?:aufgenommen|aufgezeichnet|webcam|kamera|video|recorded|camera|footage|hacked|gehackt|malware|"
        r"trojan)[\s\S]{0,700}(?:bitcoin|btc|krypto|crypto|wallet)[\s\S]{0,600}(?:kontakte|freunde|familie|"
        r"contacts|friends|family|stunden|hours|\d+ ?(?:€|\$|eur|usd))")),
    ("Technik", 65, "Microsoft, Apple und Google rufen nie an und zeigen keine Telefonnummern in Warnungen.",
     "Microsoft, Apple and Google never call you or show phone numbers in warnings.",
     _t(r"(?:computer|pc|windows|gerät|device|microsoft|apple|mcafee|norton|virus)[\s\S]{0,260}(?:infiziert|"
        r"infected|viren|virus|gesperrt|blocked|hacked|gehackt|trojaner|trojan|abgelaufen|expired)[\s\S]{0,260}"
        r"(?:rufen sie|call|anrufen|hotline|support|toll[- ]free|\+?\d[\d /()-]{8,})")),
    ("Erbschaft", 70, "Fremde verschenken kein Vermögen. Das ist Vorschussbetrug.",
     "Strangers do not give away fortunes. This is an advance-fee scam.",
     _t(r"(?:erbschaft|erbe|nachlass|inheritance|next of kin|beneficiary|begünstigte|late (?:husband|client)|"
        r"verstorbene[nr]?|barrister|rechtsanwalt|bank manager|charity|spende)[\s\S]{0,400}(?:million|mio\b|"
        r"mil\.|fund|vermögen|\d{1,3}(?:[.,]\d{3}){2,})")),
    ("Chef", 60, "So geben sich Betrüger als Chef oder Kollege aus. Ruf dort lieber selbst an.",
     "This is how scammers pose as your boss or colleague. Call them yourself.",
     _t(r"(?:bist du|sind sie|are you)[^.!?\n]{0,30}(?:verfügbar|im büro|am platz|erreichbar|available|at your "
        r"desk|free)[\s\S]{0,260}(?:gutschein|karten|gift ?card|überweis|transfer|wire|aufgabe|task|favor|"
        r"gefallen)")),
    ("Abo", 45, "Mit einem angeblich ablaufenden Abo locken Betrüger auf falsche Seiten.",
     "Scammers use a supposedly expiring subscription to lure you to fake pages.",
     _t(r"(?:netflix|disney|spotify|amazon ?prime|prime|icloud|apple ?id|google|microsoft|office|mcafee|norton|"
        r"whatsapp|abo|mitgliedschaft|subscription|membership)[\s\S]{0,200}(?:abgelaufen|läuft (?:heute|bald|ab|"
        r"in)|zahlung (?:fehlgeschlagen|abgelehnt)|verlänger|gekündigt|ausgesetzt|expired|payment (?:failed|"
        r"declined)|renew|cancel|suspended|on hold)")),
    ("Verkauf", 55, "Auf Kleinanzeigen gilt: nie auf fremde Links gehen, um Geld zu „empfangen“.",
     "On classifieds: never open links to “receive” money.",
     _t(r"(?:artikel|anzeige|verkauf|kleinanzeigen|vinted|item|listing)[\s\S]{0,300}(?:sicher bezahlen|geld "
        r"(?:erhalten|empfangen)|zahlung (?:erhalten|empfangen|bestätigen)|kurier|spediteur|courier|receive "
        r"(?:the )?(?:money|payment)|secure payment)")),
)

_ENTLASTUNG = _t(r"(?:geben sie|gib|teile[n]?|share|give|disclose|provide)[^.!?\n]{0,60}(?:niemals|nie\b|nicht|"
                 r"niemandem|never|not|don'?t|anyone)|(?:never|niemals|nie|do not|don't)[^.!?\n]{0,40}(?:share|"
                 r"weiter|give|ask|fragen)")
_NUR_CODE = _t(r"(?:code|tan|einmal(?:passwort|code)|otp|pin)[^\n]{0,60}\b\d{4,8}\b|\b\d{4,8}\b[^\n]{0,60}(?:code|"
               r"tan|einmal(?:passwort|code)|otp)")


def nachricht_pruefen(text: str, absender: str = "", liste: Adressen | None = None) -> Urteil:
    """Bewertet eine SMS, E-Mail oder Chat-Nachricht."""
    text = html.unescape(text).replace("\u200b", "").replace("\xa0", " ")[:20000]
    glatt = " ".join(text.split())
    if len(glatt) < 6:
        return Urteil()
    funde: list[Hinweis] = []
    links = [m[0].rstrip(".,;:!?)") for m in ADRESSE.finditer(glatt)][:20]
    urteile = [(link, adresse_pruefen(link, liste)) for link in links]
    schlimmster = max((u for _, u in urteile), key=lambda u: u.punkte, default=Urteil())
    for h in schlimmster.hinweise[:3]:
        funde.append(h)
    fremd = [link for link in links if not bekannt(link)]
    masche = ""
    for name, punkte, de, en, muster in _MASCHEN:
        if muster.search(glatt):
            if not masche:
                masche = name
            # Ohne Link, Geld oder Kontaktweg ist eine Paket- oder Bank-Nachricht meist echt.
            tat = bool(fremd or _BEZAHLWEG.search(glatt) or _KONTAKT.search(glatt)
                       or (_GEHEIM.search(glatt) and _BITTE.search(glatt)))
            schwach = name in ("Paket", "Bank", "Abo", "Behörde") and not tat
            funde.append(H(name, 15 if schwach else punkte, de, en, "masche"))
    if _CODE.search(glatt):
        funde.append(H("CodeWeitergeben", 80, "Gib einen Code nie weiter. Damit übernehmen Fremde dein Konto.",
                       "Never pass on a code. Strangers use it to take over your account."))
    if _EILE.search(glatt):
        funde.append(H("Eile", 15, "Die Nachricht macht Druck. Betrüger wollen, dass du nicht nachdenkst.",
                       "The message rushes you. Scammers do not want you to think."))
    if _DROHUNG.search(glatt):
        funde.append(H("Drohung", 15, "Die Nachricht droht mit Folgen.", "The message threatens you."))
    if _GEHEIM.search(glatt) and _BITTE.search(glatt):
        funde.append(H("Geheimes", 25, "Sie fragt nach geheimen Daten.", "It asks for secret details."))
    if _BEZAHLWEG.search(glatt) and (_BITTE.search(glatt) or _t(r"kauf|buy|purchase").search(glatt)):
        funde.append(H("Bezahlweg", 30, "Sie verlangt Gutscheine oder Kryptogeld. Das Geld siehst du nie "
                       "wieder.", "It wants gift cards or crypto. You will never see that money again."))
    if fremd and _BITTE.search(glatt) and funde:
        funde.append(H("LinkFremd", 15, "Der Link führt nicht zur offiziellen Seite.",
                       "The link does not lead to the official site."))
    if _KONTAKT.search(glatt) and (_GELD.search(glatt) or masche):
        funde.append(H("Ausweichen", 20, "Sie lockt dich auf einen anderen Messenger.",
                       "It lures you to another messenger."))
    if re.fullmatch(r"\+(?!49|43|41|1|44)\d{6,15}", absender.replace(" ", "")) and funde:
        funde.append(H("Vorwahl", 15, "Die Nummer kommt aus einem Land, das nicht dazu passt.",
                       "The number comes from an unexpected country."))
    if _ENTLASTUNG.search(glatt) and not fremd:
        funde.append(H("Entlastung", -40, "", ""))
    if _NUR_CODE.search(glatt) and not fremd and not _CODE.search(glatt):
        funde.append(H("NurCode", -50, "", ""))
    return _urteil(funde, masche)


def bekannt(link: str) -> bool:
    """Gehoert der Link zu einer der bekannten Marken?"""
    roh = link if "://" in link else "http://" + link
    try:
        rechner = (urlsplit(roh).hostname or "").lower()
    except ValueError:
        return False
    stamm = stammadresse(rechner)
    return any(_echt(stamm, rechner, marke) for marke in MARKEN)


# --- Seiten ----------------------------------------------------------------------------------

def seite_pruefen(quelltext: str, adresse: str = "") -> Urteil:
    """Bewertet eine gespeicherte Internetseite: Macht sie eine Anmeldung nach?"""
    klein = quelltext.lower()
    funde: list[Hinweis] = []
    passwort = bool(re.search(r"<input[^>]{0,400}type\s*=\s*[\"']?password", klein))
    titel = re.search(r"<title[^>]*>([^<]{0,300})", quelltext, re.IGNORECASE)
    kopf = _gleicht(html.unescape(titel[1])) if titel else ""
    marke = next((m for m in MARKEN if len(m) >= 5 and m in re.sub(r"[^a-z]", "", kopf)), "")
    ziele = [html.unescape(z) for z in re.findall(
        r"<form[^>]{0,600}action\s*=\s*[\"']?([^\"'\s>]+)", quelltext, re.IGNORECASE)]
    if re.search(r"api\.telegram\.org/bot|discord(?:app)?\.com/api/webhooks", klein) and passwort:
        funde.append(H("Datenabfluss", 100, "Die Seite schickt dein Passwort an einen fremden Chat.",
                       "The page sends your password to a stranger's chat."))
    if passwort and marke:
        fremd = [z for z in ziele if z.startswith("http") and not bekannt(z)]
        if fremd or (adresse and not bekannt(adresse)):
            funde.append(H("Nachgemacht", 80, f"Die Seite gibt sich als „{marke}“ aus, gehört aber nicht "
                           "dazu.", f"The page pretends to be “{marke}” but does not belong to it."))
        else:
            funde.append(H("Anmeldung", 50, f"Die Datei zeigt eine Anmeldung für „{marke}“. Echte Dienste "
                           "verschicken das nicht als Datei.",
                           f"The file shows a sign-in for “{marke}”. Real services do not send that as a "
                           "file."))
    elif passwort:
        funde.append(H("Passwort", 20, "Die Seite fragt nach einem Passwort.", "The page asks for a "
                       "password."))
    if passwort and re.search(r"(?:unescape|atob|fromcharcode)\s*\(", klein):
        funde.append(H("Verschleiert", 30, "Die Seite versteckt ihren Code.", "The page hides its code."))
    return _urteil(funde, "Seite")

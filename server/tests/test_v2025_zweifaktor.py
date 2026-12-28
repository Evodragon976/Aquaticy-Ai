"""20.2.5: Codes per E-Mail -- die Grenze haelt auch bei gleichzeitigen Anfragen, kein Link."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import devices, zweifaktor
from aquaticy.mailversand import Einrichtung

MAIL = Einrichtung("smtp.example.org", 465, "a@example.org", "geheim", "a@example.org",
                   "aquaticy.example")
POSTGRES = os.environ.get("AQUATICY_TEST_POSTGRES", "").strip()


@pytest.fixture(params=["sqlite", "postgres"])
def ablage(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        yield zweifaktor.SqliteAblage(tmp_path / "konten.sqlite3")
        return
    if not POSTGRES:
        pytest.skip("AQUATICY_TEST_POSTGRES ist nicht gesetzt")
    from aquaticy import vercel_verbund

    datenbank = vercel_verbund.Datenbank("eins", POSTGRES + "eins")
    ergebnis = zweifaktor.PostgresAblage(datenbank)
    ergebnis.ist_an("x")  # legt die Tabellen an
    datenbank.ausfuehren("DELETE FROM aquaticy.zf_mails")
    yield ergebnis
    datenbank.schliessen()


def _dienst(ablage: Any, senden: Any, name: str = "Anna", uhr: Any = None) -> Any:
    konto = SimpleNamespace(id="a" * 32, email="anna@example.org", username=name,
                            _credential=b"x")
    auth = SimpleNamespace(_pepper=b"p" * 32, account=lambda _: konto)
    dienst = zweifaktor.ZweiFaktor(auth, ablage, mail=MAIL, umgebung={}, senden=senden,
                                   **({"uhr": uhr} if uhr else {}))
    return konto, dienst


def test_the_mail_limit_holds_for_simultaneous_requests(ablage: Any) -> None:
    """30 gleichzeitige Anfragen verschickten bis zu 29 Mails statt hoechstens 5."""
    mails: list[str] = []
    konto, dienst = _dienst(ablage, lambda _e, an, *_: mails.append(an))
    los = threading.Barrier(30)

    def einer() -> None:
        los.wait()
        try:
            dienst.beginnen(konto, zweifaktor.ANMELDEN, "g", "k")
        except zweifaktor.ZweiFaktorFehler as fehler:
            assert fehler.status == 429

    faeden = [threading.Thread(target=einer) for _ in range(30)]
    for faden in faeden:
        faden.start()
    for faden in faeden:
        faden.join()
    assert len(mails) <= zweifaktor.MAX_MAILS


def test_five_codes_in_a_row_still_work(ablage: Any) -> None:
    jetzt = [1_800_000_000.0]
    mails: list[str] = []
    konto, dienst = _dienst(ablage, lambda _e, an, *_: mails.append(an), uhr=lambda: jetzt[0])
    for _ in range(zweifaktor.MAX_MAILS):
        dienst.beginnen(konto, zweifaktor.ANMELDEN, "g", "k")
    with pytest.raises(zweifaktor.ZweiFaktorFehler, match="Viertelstunde"):
        dienst.beginnen(konto, zweifaktor.ANMELDEN, "g", "k")
    assert len(mails) == zweifaktor.MAX_MAILS
    jetzt[0] += zweifaktor.MAILS_FENSTER + 1
    dienst.beginnen(konto, zweifaktor.ANMELDEN, "g", "k")
    assert len(mails) == zweifaktor.MAX_MAILS + 1, "abgelehnte Anfragen zaehlen nicht mit"


@pytest.mark.parametrize("name", ["Preis: boese.example/x", "www.boese.example", "boese.example",
                                  "https://boese.example", "ruf an@boese"])
@pytest.mark.parametrize("sprache", ["de", "en"])
def test_a_name_never_becomes_a_link(tmp_path: Path, name: str, sprache: str) -> None:
    """Fremde Adresse, Name mit Link: Aquaticy schickte den Link an die fremde Person."""
    inhalte: list[str] = []
    konto, dienst = _dienst(zweifaktor.SqliteAblage(tmp_path / "k.sqlite3"),
                            lambda _e, _an, *teile: inhalte.extend(teile), name=name)
    dienst.beginnen(konto, zweifaktor.EINSCHALTEN, "g", "k", sprache)
    inhalte += [*zweifaktor.mail_schalter(True, name, konto.email, "", sprache),
                *zweifaktor.mail_warnung(name, konto.email, 1.8e9, "Chrome, boese.example/x",
                                         "", sprache)]
    assert "boese" not in " ".join(inhalte)
    assert ("Hi,\n" if sprache == "en" else "Hallo,\n") in inhalte[1]


def test_normal_names_stay_in_the_mail() -> None:
    for name in ("Anna", "J. Müller", "Renée-Sofie 2"):
        assert f"Hallo {name}," in zweifaktor.mail_code("anmelden", name, "a@b.de", "1", "")[1]
    assert "Gerät: Chrome auf Windows" in zweifaktor.mail_warnung(
        "Anna", "a@b.de", 1.8e9, "Chrome auf Windows", "")[1]


def test_the_browser_language_is_only_a_language() -> None:
    """Die Sprache kommt aus dem Browser und steht in der Warnung vor fremden Anmeldungen."""
    chrome = "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"
    gut = devices.clean_device({"lang": "de-DE,en,fr"}, user_agent=chrome)
    schlecht = devices.clean_device({"lang": "sofort: boese.example"}, user_agent=chrome)
    assert gut.browser.endswith(", de-DE,en,fr")
    assert "boese" not in schlecht.browser and schlecht.browser

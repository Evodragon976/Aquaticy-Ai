"""20.2.4: Im Vercel-Modus geht nichts mehr verloren -- und der Blob-Speicher bleibt frei.

Geprueft wird, was vorher Daten kostete: grosse Datenbanken, Aenderungen waehrend des
Hochladens, volle Platte, eine beschaedigte Datei, zwei Anfragen gleichzeitig.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from aquaticy import vercel_blob
from aquaticy import vercel_verbund as vv
from tests.test_vercel_modus import TOKEN, FakeBlob, call, vercel_app  # noqa: F401
from tests.test_vercel_verbund import (  # noqa: F401
    POSTGRES,
    A,
    B,
    NachbauBlob,
    NachbauDatenbank,
    chat_db,
    konten_db,
    lies,
    mit_blob,
    schluessel,
    schreibe,
    vier,
)


@pytest.fixture(autouse=True)
def _aufraeumen(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(vercel_blob, "PAUSE", 0.0, raising=False)
    geloescht = getattr(vv, "PROFIL_GELOESCHT", set())
    geloescht.clear()
    yield
    geloescht.clear()


def _bereit(home: Path) -> None:
    schreibe(konten_db(home), "konten")
    schreibe(chat_db(home, A), "chat-a1")
    schreibe(chat_db(home, B), "chat-b1")


def _verbund(dbs: Any, schluessel: bytes, home: Path, blob: Any = None) -> vv.Verbund:  # noqa: F811
    verbund = vv.Verbund(dbs, schluessel, home, blob=blob)
    if not verbund.start_laden():
        _bereit(home)
        verbund.alles_bekannt()
        assert verbund.sichern() == 3
    return verbund


def _frisch(dbs: Any, schluessel: bytes, home: Path, *konten: str,  # noqa: F811
            blob: Any = None) -> Path:
    """Eine neue Instanz: Was steht nach einem Kaltstart wirklich da?"""
    neu = vv.Verbund(dbs, schluessel, home, blob=blob)
    assert neu.start_laden()
    for konto in konten:
        neu.konto_laden(konto)
    return home


# -- Grosse Datenbanken ---------------------------------------------------------------------------

def test_a_big_chat_database_survives_a_cold_start(
        monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Ueber 50 MB fiel sie vorher still heraus, und alle Chats waren weg."""
    monkeypatch.setattr(vercel_blob, "MAX_FILE", 50_000)
    home = tmp_path / "eins"
    for _ in range(3):
        schreibe(chat_db(home, A), os.urandom(40_000).hex())
    (home / "modell.bin").write_bytes(b"x" * 60_000)
    assert chat_db(home, A).stat().st_size > 50_000
    archiv = vercel_blob.pack(home)
    assert vercel_blob.unpack(archiv, tmp_path / "zwei") == 1, "nur die Datenbank, nicht das Modell"
    assert lies(chat_db(tmp_path / "zwei", A)) == lies(chat_db(home, A))


# -- Aenderungen waehrend des Hochladens ----------------------------------------------------------

def test_a_change_during_the_upload_is_saved_next(
        schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    dbs, home = vier(), tmp_path / "eins"
    verbund = _verbund(dbs, schluessel, home)
    schreibe(chat_db(home, A), "chat-a2")
    haupt = verbund.orte(vv.KONTO + A)[0]
    echt = haupt.ausfuehren

    def mittendrin(sql: str, werte: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        ergebnis = echt(sql, werte)
        if "GREATEST(" in sql and werte[0] == vv.KONTO + A:
            haupt.ausfuehren = echt  # type: ignore[method-assign]
            schreibe(chat_db(home, A), "waehrenddessen")  # eine zweite Anfrage
        return ergebnis

    haupt.ausfuehren = mittendrin  # type: ignore[method-assign]
    assert verbund.sichern() == 1
    assert verbund.sichern() == 1, "die Aenderung mittendrin muss noch hoch"
    assert verbund.sichern() == 0
    neu = _frisch(dbs, schluessel, tmp_path / "zwei", A)
    assert lies(chat_db(neu, A)) == ["chat-a1", "chat-a2", "waehrenddessen"]


# -- Volle Platte und fehlende Ordner -------------------------------------------------------------

def test_a_full_disk_never_deletes_an_account(
        monkeypatch: pytest.MonkeyPatch, schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    """Vorher: Ordner geloescht, Entpacken scheitert -- und die Sicherung loeschte das Konto."""
    dbs, home = vier(), tmp_path / "eins"
    verbund = _verbund(dbs, schluessel, home)
    andere = vv.Verbund(dbs, schluessel, tmp_path / "zwei")  # type: ignore[arg-type]
    andere.start_laden()
    andere.konto_laden(A)
    schreibe(chat_db(tmp_path / "zwei", A), "chat-a2")
    assert andere.sichern() == 1

    echt = vercel_blob.tarfile.TarFile.extractfile
    monkeypatch.setattr(vercel_blob.tarfile.TarFile, "extractfile",
                        lambda *a, **k: (_ for _ in ()).throw(OSError(28, "Platte voll")))
    with contextlib.suppress(OSError):  # vor 20.2.4 kam der Fehler bis hierher
        verbund.auffrischen(jetzt=1000.0)
    assert lies(chat_db(home, A)) == ["chat-a1"], "der alte Stand bleibt ganz"
    verbund.sichern()
    monkeypatch.setattr(vercel_blob.tarfile.TarFile, "extractfile", echt)
    neu = _frisch(dbs, schluessel, tmp_path / "drei", A)
    assert lies(chat_db(neu, A)) == ["chat-a1", "chat-a2"]
    verbund.auffrischen(jetzt=2000.0)
    assert lies(chat_db(home, A)) == ["chat-a1", "chat-a2"]
    assert not list(home.glob(vercel_blob.NEBEN + "*")), "nichts bleibt liegen"


def test_a_missing_folder_is_not_a_deleted_account(
        schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    dbs, home = vier(), tmp_path / "eins"
    verbund = _verbund(dbs, schluessel, home)
    shutil.rmtree(chat_db(home, B).parent)
    assert verbund.sichern() == 0
    verbund.konto_laden(B)
    assert lies(chat_db(home, B)) == ["chat-b1"], "beim naechsten Zugriff wieder da"


def test_deleting_an_account_still_deletes_it_everywhere(
        schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    """Konto loeschen und "Alle Daten loeschen" sagen es dem Verbund ausdruecklich."""
    from aquaticy.auth import AuthStore, new_pro_code

    dbs, home, code = vier(), tmp_path / "eins", new_pro_code()
    laden = AuthStore(home / ".aquaticy", code, single=False)
    konten = [laden.register(f"{name}@example.org", "geheim-12345", "pro", code, username=name,
                             terms_accepted=True, terms_version="1") for name in ("Ada", "Ben")]
    for konto in konten:
        schreibe(chat_db(home, konto.id), "privat")
    verbund = vv.Verbund(dbs, schluessel, home)  # type: ignore[arg-type]
    verbund.start_laden()
    verbund.alles_bekannt()
    assert verbund.sichern() == 3
    laden.remove_account(konten[0])
    laden.wipe_data(konten[1])
    verbund.sichern()
    for konto in konten:
        reste = [db.teile[vv.KONTO + konto.id] for db in dbs if vv.KONTO + konto.id in db.teile]
        assert reste and all(daten == b"" for _, daten in reste)


# -- Eine beschaedigte Datei ----------------------------------------------------------------------

def _beschaedigen(datei: Path) -> None:
    roh = bytearray(datei.read_bytes())
    roh[100:] = b"\xff" * (len(roh) - 100)
    datei.write_bytes(bytes(roh))


def test_one_damaged_database_does_not_stop_the_others(
        schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    dbs, home = vier(), tmp_path / "eins"
    verbund = _verbund(dbs, schluessel, home)
    schreibe(chat_db(home, B), "chat-b2")
    _beschaedigen(chat_db(home, A))
    (chat_db(home, A).parent / "notiz.txt").write_text("neu", encoding="utf-8")
    verbund.sichern()
    neu = _frisch(dbs, schluessel, tmp_path / "zwei", A, B)
    assert lies(chat_db(neu, B)) == ["chat-b1", "chat-b2"]
    assert lies(chat_db(neu, A)) == ["chat-a1"], "der letzte gute Stand bleibt"
    assert (chat_db(neu, A).parent / "notiz.txt").read_text(encoding="utf-8") == "neu"


def test_a_locked_database_waits_and_the_others_are_saved(
        monkeypatch: pytest.MonkeyPatch, schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    dbs, home = vier(), tmp_path / "eins"
    verbund = _verbund(dbs, schluessel, home)
    schreibe(chat_db(home, A), "chat-a2")
    schreibe(chat_db(home, B), "chat-b2")
    echt = vercel_blob._sqlite_copy

    def gesperrt(datei: Path, ziel: Path) -> bool:
        if A in str(datei):
            raise sqlite3.OperationalError("database is locked")
        return echt(datei, ziel)

    monkeypatch.setattr(vercel_blob, "_sqlite_copy", gesperrt)
    assert verbund.sichern() == 1
    monkeypatch.setattr(vercel_blob, "_sqlite_copy", echt)
    assert verbund.sichern() == 1
    neu = _frisch(dbs, schluessel, tmp_path / "zwei", A, B)
    assert lies(chat_db(neu, A)) == ["chat-a1", "chat-a2"]


def test_the_single_archive_keeps_the_last_good_copy(
        monkeypatch: pytest.MonkeyPatch, schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", TOKEN)
    blob, home = FakeBlob(), tmp_path / "eins"
    _bereit(home)
    assert vercel_blob.save(home, blob.client())
    schreibe(chat_db(home, B), "chat-b2")
    _beschaedigen(chat_db(home, A))
    assert vercel_blob.save(home, blob.client())
    vercel_blob.restore(tmp_path / "zwei", blob.client())
    assert lies(chat_db(tmp_path / "zwei", A)) == ["chat-a1"]
    assert lies(chat_db(tmp_path / "zwei", B)) == ["chat-b1", "chat-b2"]


# -- Zwei Anfragen gleichzeitig -------------------------------------------------------------------

class _Verbund:
    """Merkt sich, ob waehrend einer laufenden Anfrage Dateien getauscht wurden."""

    def __init__(self, zustand: dict[str, Any], dauer: float = 0.0) -> None:
        self.zustand, self.dauer = zustand, dauer
        self.frisch: list[int] = []

    def auffrischen(self, sofort: bool = False) -> int:
        self.frisch.append(self.zustand["aktiv"])
        time.sleep(self.dauer)
        return 0

    def sichern(self) -> int:
        return 0

    def konto_laden(self, kennung: str) -> None:
        pass

    def cache_holen(self, art: str, was: str) -> None:
        return None


def _umgebung(pfad: str = "/", methode: str = "GET") -> dict[str, Any]:
    import io

    return {"REQUEST_METHOD": methode, "PATH_INFO": pfad, "QUERY_STRING": "",
            "HTTP_HOST": "aquaticy.vercel.app", "HTTP_X_REAL_IP": "198.51.100.7",
            "CONTENT_LENGTH": "0", "wsgi.input": io.BytesIO(b"")}


def test_a_request_counts_before_its_answer_begins(vercel_app: Any) -> None:  # noqa: F811
    """Sonst tauscht die zweite Anfrage der ersten die Datenbanken unter den Haenden aus."""
    call(vercel_app.app, "/")
    verbund = _Verbund(vercel_app._STATE)
    vercel_app._STATE["verbund"] = verbund
    erste = vercel_app.app(_umgebung(), lambda status, kopf: None)
    assert vercel_app._STATE["aktiv"] == 1
    zweite = vercel_app.app(_umgebung(), lambda status, kopf: None)
    assert verbund.frisch == [0], "nur die erste durfte nachsehen"
    assert b"Aquaticy" in b"".join(erste)
    b"".join(zweite)
    assert vercel_app._STATE["aktiv"] == 0


def test_an_unread_answer_does_not_block_updates(vercel_app: Any) -> None:  # noqa: F811
    call(vercel_app.app, "/")
    vercel_app._STATE["verbund"] = verbund = _Verbund(vercel_app._STATE)
    lauf = vercel_app.app(_umgebung(), lambda status, kopf: None)
    lauf.close()
    assert vercel_app._STATE["aktiv"] == 0
    call(vercel_app.app, "/")
    assert verbund.frisch == [0, 0]


def test_a_request_waits_while_files_are_swapped(vercel_app: Any) -> None:  # noqa: F811
    call(vercel_app.app, "/")
    vercel_app._STATE["verbund"] = verbund = _Verbund(vercel_app._STATE, dauer=0.6)
    faeden = [threading.Thread(target=call, args=(vercel_app.app, "/")) for _ in range(4)]
    beginn = time.monotonic()
    faeden[0].start()
    time.sleep(0.15)
    assert vercel_app._STATE["frischt"] and vercel_app._STATE["aktiv"] == 0
    for faden in faeden[1:]:
        faden.start()
    time.sleep(0.15)
    assert vercel_app._STATE["aktiv"] == 0, "alle warten vor dem Tor"
    for faden in faeden:
        faden.join(timeout=20)
    assert time.monotonic() - beginn >= 0.6
    assert vercel_app._STATE["aktiv"] == 0
    assert all(aktiv == 0 for aktiv in verbund.frisch)


# -- Blob: noch einmal versuchen, Verbrauch begrenzen (aus Aquaticy-Drive) ------------------------

def test_a_busy_blob_store_is_asked_again(schluessel: bytes,  # noqa: F811
                                          monkeypatch: pytest.MonkeyPatch,
                                          tmp_path: Path) -> None:
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", TOKEN)
    blob, stoerung = FakeBlob(), [503, 429]

    def zaeh(anfrage: httpx.Request) -> httpx.Response:
        return httpx.Response(stoerung.pop()) if stoerung else blob(anfrage)

    _bereit(tmp_path / "eins")
    client = httpx.Client(transport=httpx.MockTransport(zaeh))
    assert vercel_blob.save(tmp_path / "eins", client)
    stoerung[:] = [500]
    assert vercel_blob.restore(tmp_path / "zwei", client) == 3


def test_a_timeout_is_not_repeated(monkeypatch: pytest.MonkeyPatch) -> None:
    versuche: list[int] = []

    def zu_langsam(anfrage: httpx.Request) -> httpx.Response:
        versuche.append(1)
        raise httpx.ReadTimeout("zu langsam")

    with pytest.raises(httpx.ReadTimeout):
        vercel_blob._abrufen("x", ("t", "s"),
                             httpx.Client(transport=httpx.MockTransport(zu_langsam)))
    assert len(versuche) == 1


def test_the_blob_store_is_used_only_up_to_its_share(
        monkeypatch: pytest.MonkeyPatch, schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    monkeypatch.setenv("AQUATICY_BLOB_SCHREIBEN", "5")
    dbs, blob, home = vier(), NachbauBlob(), tmp_path / "eins"
    verbund = _verbund(dbs, schluessel, home, blob)
    for nummer in range(2, 8):
        schreibe(chat_db(home, A), f"chat-a{nummer}")
        assert verbund.sichern() == 1
    gebucht = sum(z for (tag, art), z in dbs[0].verbrauch.items() if art == "schreiben")
    assert gebucht == 6, "fuenf und einmal die Marke 'veraltet'"
    assert blob.teile[vv.KONTO + A][1] == vv.VERALTET
    # Der Spiegel hat alles, eine neue Instanz sieht den letzten Stand.
    neu = _frisch(dbs, schluessel, tmp_path / "zwei", A, blob=blob)
    assert lies(chat_db(neu, A))[-1] == "chat-a7"
    # Fallen die Datenbanken jetzt aus, gilt nie der alte Stand aus dem Blob.
    for db in dbs:
        db.kaputt = True
    ohne = mit_blob(dbs, blob, schluessel, tmp_path / "drei")
    with pytest.raises(vv.VerbundFehler):
        ohne._holen(vv.KONTO + A)
    # Im naechsten Monat geht es im Blob weiter.
    for db in dbs:
        db.kaputt = False
        db.verbrauch = {k: v for k, v in db.verbrauch.items() if k[0] == 0}
    schreibe(chat_db(home, A), "chat-a8")
    assert verbund.sichern() == 1
    assert blob.teile[vv.KONTO + A][1] not in (vv.VERALTET, b"")
    assert (0, "alt:" + vv.KONTO + A) not in dbs[0].verbrauch


def test_deleting_works_even_without_any_budget_left(
        monkeypatch: pytest.MonkeyPatch, schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    monkeypatch.setenv("AQUATICY_BLOB_SCHREIBEN", "3")
    dbs, blob, home = vier(), NachbauBlob(), tmp_path / "eins"
    verbund = _verbund(dbs, schluessel, home, blob)
    vv.PROFIL_GELOESCHT.add(B)
    shutil.rmtree(chat_db(home, B).parent)
    assert verbund.sichern() == 1
    assert blob.teile[vv.KONTO + B][1] == b""


def test_reading_stops_at_the_limit_and_zero_means_no_limit(
        monkeypatch: pytest.MonkeyPatch, schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    dbs, blob = vier(), NachbauBlob()
    _verbund(dbs, schluessel, tmp_path / "eins", blob)
    blob.gelesen.clear()
    monkeypatch.setenv("AQUATICY_BLOB_LESEN", "3")
    for nummer in range(3):
        neu = _frisch(dbs, schluessel, tmp_path / f"n{nummer}", A, blob=blob)
        assert lies(chat_db(neu, A)) == ["chat-a1"]
    assert len(blob.gelesen) <= 3
    blob.gelesen.clear()
    monkeypatch.setenv("AQUATICY_BLOB_LESEN", "0")
    _frisch(dbs, schluessel, tmp_path / "ohne", A, blob=blob)
    assert len(blob.gelesen) == 2


@pytest.mark.skipif(not POSTGRES, reason="AQUATICY_TEST_POSTGRES ist nicht gesetzt")
def test_the_budget_against_real_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    import psycopg

    with psycopg.connect(POSTGRES + "eins", autocommit=True) as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {vv.SCHEMA} CASCADE")
    monkeypatch.setenv("AQUATICY_BLOB_SCHREIBEN", "20")
    verbund = vv.Verbund([vv.Datenbank("EINS", POSTGRES + "eins")], b"x" * 44, Path("/tmp"))
    erlaubt: list[bool] = []

    def viele() -> None:
        eigener = vv.Verbund([vv.Datenbank("EINS", POSTGRES + "eins")], b"x" * 44, Path("/tmp"))
        erlaubt.extend(eigener._blob_buchen("schreiben") for _ in range(10))

    faeden = [threading.Thread(target=viele) for _ in range(4)]
    for faden in faeden:
        faden.start()
    for faden in faeden:
        faden.join()
    assert 20 <= sum(erlaubt) <= 23, "Anfragen im selben Augenblick duerfen knapp darueber"
    assert verbund._blob_buchen("schreiben") is False
    assert verbund._blob_buchen("schreiben", immer=True) is True
    assert verbund._blob_buchen("daten", 0) is True
    assert verbund._blob_marke("kern", True) is True
    assert verbund._blob_marke("kern", True) is False
    assert verbund._blob_marke("kern", False) is True

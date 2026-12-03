"""19.0.0 Server: Sicherung und Speicher-Verbund mit AES-256-GCM, alte Fernet-Daten lesbar.

Vercel Blob und die Postgres-Datenbanken hielten bis 18.2.2 Fernet-Token (AES-128). Was
18.x geschrieben hat, muss 19.0.0 lesen koennen -- sonst waeren Konten und Chats weg.
"""

from __future__ import annotations

import httpx
from cryptography.fernet import Fernet

from aquaticy import vercel_blob
from aquaticy import vercel_verbund as vv
from tests.test_vercel_modus import SECRET, FakeBlob
from tests.test_vercel_verbund import (
    A,
    chat_db,
    konten_db,
    lies,
    stand_aus_dem_blob,
    vier,
)


def _zugang(monkeypatch) -> None:
    monkeypatch.setenv("AQUATICY_VERCEL_SECRET", SECRET)
    monkeypatch.setenv("BLOB_STORE_ID", "store_4FlvBGIR3Zq")
    monkeypatch.setattr(vercel_blob, "OIDC_TOKEN", "oidc-jwt")


def test_a_backup_from_18_is_still_restored(monkeypatch, tmp_path) -> None:
    _zugang(monkeypatch)
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.txt").write_text("von 18.2.2", encoding="utf-8")
    schluessel = vercel_blob.secret_key()
    assert schluessel
    blob = FakeBlob()
    blob.data = Fernet(schluessel).encrypt(vercel_blob.pack(tmp_path / "a"))
    client = httpx.Client(transport=httpx.MockTransport(blob))
    assert vercel_blob.restore(tmp_path / "b", client=client) == 1
    assert (tmp_path / "b" / "x.txt").read_text(encoding="utf-8") == "von 18.2.2"


def test_a_new_backup_is_aes_256_gcm(monkeypatch, tmp_path) -> None:
    _zugang(monkeypatch)
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.txt").write_text("GEHEIM", encoding="utf-8")
    blob = FakeBlob()
    client = httpx.Client(transport=httpx.MockTransport(blob))
    assert vercel_blob.save(tmp_path / "a", client=client)
    assert blob.data is not None and blob.data.startswith(b"aq256.")
    assert vercel_blob.restore(tmp_path / "b", client=client) == 1


def test_a_backup_with_another_secret_is_refused(monkeypatch, tmp_path) -> None:
    _zugang(monkeypatch)
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.txt").write_text("1", encoding="utf-8")
    blob = FakeBlob()
    client = httpx.Client(transport=httpx.MockTransport(blob))
    vercel_blob.save(tmp_path / "a", client=client)
    monkeypatch.setenv("AQUATICY_VERCEL_SECRET", "z" * 40)
    try:
        vercel_blob.restore(tmp_path / "b", client=client)
    except vercel_blob.BlobError as fehler:
        assert "AQUATICY_VERCEL_SECRET" in str(fehler)
    else:
        raise AssertionError("eine fremde Sicherung darf nichts entpacken")
    assert not (tmp_path / "b" / "x.txt").exists()


def test_parts_written_by_18_still_load(monkeypatch, tmp_path) -> None:
    """Die Teile im Verbund werden beim naechsten Aendern umgestellt, nicht schon beim Laden:
    sonst koennte eine Instanz mit altem Stand die neuere Fassung einer anderen ueberschreiben."""
    monkeypatch.setenv("AQUATICY_VERCEL_SECRET", SECRET)
    schluessel = vercel_blob.secret_key()
    assert schluessel
    dbs = vier()
    eins = vv.Verbund(dbs, schluessel, tmp_path / "eins")  # type: ignore[arg-type]
    stand_aus_dem_blob(tmp_path / "eins")
    eins.alles_bekannt()
    eins.sichern()
    alt = Fernet(schluessel)
    sealer = eins._sealer()
    for db in dbs:
        for name, (fassung, daten) in list(db.teile.items()):
            db.teile[name] = (fassung, alt.encrypt(sealer.unseal(daten)))
    zwei = vv.Verbund(dbs, schluessel, tmp_path / "zwei")  # type: ignore[arg-type]
    assert zwei.start_laden() is True
    assert lies(konten_db(tmp_path / "zwei")) == ["konto-a"]
    zwei.konto_laden(A)
    assert lies(chat_db(tmp_path / "zwei", A)) == ["chat-a1"]
    assert zwei.sichern() == 0, "Laden ist keine Aenderung -- auch nicht im alten Format"


def test_cache_entries_cannot_be_swapped_into_parts(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AQUATICY_VERCEL_SECRET", SECRET)
    schluessel = vercel_blob.secret_key()
    assert schluessel
    verbund = vv.Verbund(vier(), schluessel, tmp_path)  # type: ignore[arg-type]
    eintrag = verbund._sealer("verbund-cache").seal(b"x")
    try:
        verbund._entpacken("kern", eintrag)
    except vv.VerbundFehler:
        pass
    else:
        raise AssertionError("ein Cache-Eintrag ist kein Teil")
    altes = Fernet(schluessel).encrypt(b"image/png\nalt")
    assert verbund._sealer("verbund-cache").unseal(altes) == b"image/png\nalt"

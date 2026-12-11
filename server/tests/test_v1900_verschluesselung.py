"""19.0.0: Ruhende Daten mit AES-256-GCM statt Fernet (AES-128), alte Daten bleiben lesbar.

Ein Quantenrechner halbiert mit Grover grob die wirksame Laenge eines symmetrischen
Schluessels. AES-256 behaelt so etwa 128 Bit Reserve, AES-128 nur etwa 64.
"""

from __future__ import annotations

import base64
import sqlite3
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from aquaticy import aead
from aquaticy.memory import (
    AES256_MARKE,
    UNREADABLE,
    Cipher,
    CipherError,
    Memory,
    _key_from_file,
)

# -- das Format selbst -----------------------------------------------------------------------


def test_new_tokens_are_aes_256_gcm_with_the_purpose_as_aad() -> None:
    material = bytes(range(32))
    token = aead.Sealer([material], "memory").encrypt("geheim")
    assert token.startswith("aq256.") and "=" not in token
    roh = base64.urlsafe_b64decode(token[6:] + "=" * (-len(token[6:]) % 4))
    schluessel = aead.derive(material, "memory")
    assert len(schluessel) == 32, "256 Bit"
    klar = AESGCM(schluessel).decrypt(roh[:12], roh[12:], b"aquaticy:memory")
    assert klar == b"geheim"


def test_every_token_gets_a_fresh_nonce() -> None:
    sealer = aead.Sealer([bytes(32)], "x")
    assert sealer.encrypt("gleich") != sealer.encrypt("gleich")


def test_a_token_only_opens_for_its_own_purpose() -> None:
    material = bytes(32)
    token = aead.Sealer([material], "memory").seal(b"notiz")
    with pytest.raises(aead.TokenError):
        aead.Sealer([material], "google").unseal(token)


@pytest.mark.parametrize("kaputt", ["aq256.", "aq256.AAAA", "aq256.!!!!", "aq256." + "A" * 60])
def test_a_broken_new_token_is_never_plain_text(tmp_path: Path, kaputt: str) -> None:
    """Sonst kaeme Chiffretext als "Text" zurueck -- wie bis 9.5.14 (CipherError-Regel)."""
    with pytest.raises(CipherError):
        Cipher(tmp_path / "memory.key").decrypt(kaputt)


def test_short_material_is_refused() -> None:
    with pytest.raises(ValueError):
        aead.derive(b"kurz", "memory")


# -- Speicher (memory.py) --------------------------------------------------------------------


def test_the_cipher_writes_the_new_format_and_reads_the_old(tmp_path: Path) -> None:
    schluessel = _key_from_file(tmp_path / "memory.key")
    alt = Fernet(schluessel).encrypt(b"von 18.2.2").decode()
    cipher = Cipher(tmp_path / "memory.key")
    assert cipher.decrypt(alt) == "von 18.2.2"
    neu = cipher.encrypt("ab 19.0.0")
    assert neu.startswith(aead.PREFIX) and cipher.decrypt(neu) == "ab 19.0.0"
    assert cipher.rotate(alt).startswith(aead.PREFIX)
    assert cipher.needs_rewrite(alt) and not cipher.needs_rewrite(neu)
    assert cipher.decrypt("Klartext von ganz frueher") == "Klartext von ganz frueher"


def test_a_wrong_key_raises_for_the_new_format(tmp_path: Path) -> None:
    token = Cipher(tmp_path / "a" / "memory.key").encrypt("notiz")
    with pytest.raises(CipherError):
        Cipher(tmp_path / "b" / "memory.key").decrypt(token)
    with pytest.raises(CipherError):
        Cipher(tmp_path / "a" / "memory.key").decrypt(token[:-3] + "AAA")


def test_google_tokens_do_not_open_as_memory_notes(tmp_path: Path) -> None:
    """Gleiche Schluesseldatei, anderer Zweck: ein Token laesst sich nicht umhaengen."""
    google = Cipher(tmp_path / "memory.key", zweck="google").encrypt('{"access_token": "x"}')
    with pytest.raises(CipherError):
        Cipher(tmp_path / "memory.key").decrypt(google)


def test_old_notes_are_moved_to_aes_256_at_start(tmp_path: Path) -> None:
    db = tmp_path / "aquaticy.sqlite3"
    Memory(db, tmp_path)
    (tmp_path / AES256_MARKE).unlink()
    alt = Fernet(_key_from_file(tmp_path / "memory.key"))
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO memory (topic, text) VALUES (?, ?)",
                     (alt.encrypt(b"Thema").decode(), alt.encrypt(b"Notiz").decode()))
    speicher = Memory(db, tmp_path)
    with sqlite3.connect(db) as conn:
        thema, text = conn.execute("SELECT topic, text FROM memory").fetchone()
    assert thema.startswith(aead.PREFIX) and text.startswith(aead.PREFIX)
    eintrag = speicher.all_entries()[0]
    assert (eintrag.topic, eintrag.text) == ("Thema", "Notiz")
    assert (tmp_path / AES256_MARKE).exists()


def test_without_the_right_passphrase_nothing_is_moved(tmp_path: Path) -> None:
    db = tmp_path / "aquaticy.sqlite3"
    speicher = Memory(db, tmp_path, passphrase="richtig")
    (tmp_path / AES256_MARKE).unlink()
    from aquaticy.memory import _key_from_passphrase, _salt_for

    alt = Fernet(_key_from_passphrase("richtig", _salt_for(tmp_path))).encrypt(b"x").decode()
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO memory (topic, text) VALUES (?, ?)", ("", alt))
    del speicher
    falsch = Memory(db, tmp_path, passphrase="falsch")
    assert falsch.all_entries()[0].text == UNREADABLE
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT text FROM memory").fetchone()[0] == alt, "unangetastet"
    assert not (tmp_path / AES256_MARKE).exists(), "beim naechsten Start geht es weiter"
    richtig = Memory(db, tmp_path, passphrase="richtig")
    assert richtig.all_entries()[0].text == "x"
    assert (tmp_path / AES256_MARKE).exists()


# -- Schluesselbund (keyvault.py) ------------------------------------------------------------


def _alte_zeile(db: Path, konto: str, geheim: bytes, name: str, wert: str) -> None:
    import hashlib
    import hmac

    abgeleitet = hmac.new(geheim, b"aquaticy-keyvault-v1:" + konto.encode(),
                          hashlib.sha256).digest()
    token = Fernet(base64.urlsafe_b64encode(abgeleitet)).encrypt(wert.encode()).decode()
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT OR REPLACE INTO api_keys (account_id, name, token, hint, added_at)"
                     " VALUES (?, ?, ?, '', 0)", (konto, name, token))


def test_the_keyvault_moves_old_rows_and_keeps_accounts_apart(tmp_path: Path) -> None:
    from aquaticy.keyvault import SLOT_BY_NAME, KeyVault

    geheim = bytes(range(32))
    db = tmp_path / "k.sqlite3"
    name = sorted(SLOT_BY_NAME)[0]
    KeyVault(db, "konto-a", geheim)
    _alte_zeile(db, "konto-a", geheim, name, "sk-alter-schluessel-1234")
    tresor = KeyVault(db, "konto-a", geheim)
    with sqlite3.connect(db) as conn:
        token = conn.execute("SELECT token FROM api_keys").fetchone()[0]
    assert token.startswith(aead.PREFIX)
    assert tresor.keys() == {name: "sk-alter-schluessel-1234"}
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE api_keys SET account_id = 'konto-b'")
    assert KeyVault(db, "konto-b", geheim).keys() == {}, "umkopiert heisst: nicht lesbar"


# -- Google-Anmeldung (google.py) ------------------------------------------------------------


def test_the_google_token_file_is_moved_on_first_read(tmp_path: Path) -> None:
    from aquaticy.google import TOKEN_FILE, Tokens, TokenStore

    alt = Fernet(_key_from_file(tmp_path / "memory.key"))
    (tmp_path / TOKEN_FILE).write_bytes(
        alt.encrypt(b'{"access_token": "a", "refresh_token": "r", "email": "e@x"}'))
    tokens = TokenStore(tmp_path).load()
    assert (tokens.access_token, tokens.refresh_token) == ("a", "r")
    assert (tmp_path / TOKEN_FILE).read_text().startswith(aead.PREFIX)
    TokenStore(tmp_path).save(Tokens(access_token="b"))
    assert TokenStore(tmp_path).load().access_token == "b"

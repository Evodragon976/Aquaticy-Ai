"""18.2.2: Anfragegrenzen -- IPv6 je /64, volle Liste sperrt niemanden aus, Kontosperre bleibt.

Gemeldet und nachgestellt:
* IPv6 wurde je Adresse gezaehlt: Aus einem /64-Netz gingen 100 statt 8 Anmeldeversuche pro
  Minute durch.
* Ab 10.000 gemerkten Adressen wurde jeder *neue* Client abgewiesen -- auch der Besitzer.
* Bei voller Liste griff die Kontosperre nach 10 falschen Passwoertern nicht mehr: allow()
  gab False zurueck, ohne etwas zu merken, und full() wurde nie wahr.
* Jede Anmeldung braucht 64 MiB, ohne Obergrenze fuer gleichzeitige Anmeldungen.
"""

from __future__ import annotations

import json
import threading

import pytest

from aquaticy import auth, web
from aquaticy.auth import RateLimiter, limit_key
from tests.test_web import client, session, web_settings  # noqa: F401


@pytest.mark.parametrize(("roh", "gleich"), [
    ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
    ("2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2::/64"),
    ("ip:2001:db8:1:2::99", "ip:2001:db8:1:2::/64"),
    ("::ffff:192.0.2.7", "192.0.2.7"),
    ("ip:::ffff:192.0.2.7", "ip:192.0.2.7"),
    ("192.0.2.7", "192.0.2.7"),
    ("konto:abc", "konto:abc"),
    ("login:erika@example.org", "login:erika@example.org"),
])
def test_addresses_are_grouped_for_limits(roh: str, gleich: str) -> None:
    assert limit_key(roh) == gleich


def test_a_whole_ipv6_64_shares_one_limit() -> None:
    grenze = RateLimiter(attempts=8, window_seconds=60)
    durch = sum(grenze.allow(f"2001:db8:aa:bb::{i:x}") for i in range(100))
    assert durch == 8, "vorher: 100 von 100"
    assert grenze.allow("2001:db8:aa:cc::1"), "ein anderes /64 hat seine eigene Grenze"


def test_a_full_table_never_locks_out_a_new_client(monkeypatch) -> None:
    monkeypatch.setattr(RateLimiter, "SWEEP_AT", 200)
    grenze = RateLimiter(attempts=8, window_seconds=60)
    for i in range(200):
        assert grenze.allow(f"198.51.100.{i % 250}-{i}")
    assert len(grenze) == 200
    assert grenze.allow("203.0.113.5"), "vorher: jeder neue Client abgewiesen"
    assert len(grenze) <= 200


def test_the_account_lock_still_works_with_a_full_table(monkeypatch) -> None:
    monkeypatch.setattr(RateLimiter, "SWEEP_AT", 200)
    sperre = RateLimiter(attempts=10, window_seconds=900, keep_full=True)
    for i in range(200):
        sperre.allow(f"login:muell{i}@example.org")
    for _ in range(10):
        sperre.allow("login:erika@example.org")
    assert sperre.full("login:erika@example.org"), "vorher: nie gesperrt"
    for i in range(1000):
        sperre.allow(f"login:mehr-muell{i}@example.org")
    assert sperre.full("login:erika@example.org"), "Fluten verdraengt die Sperre nicht"


def test_password_hashing_runs_only_a_few_at_a_time(monkeypatch) -> None:
    monkeypatch.setenv("AQUATICY_KDF", "schnell")
    monkeypatch.setattr(auth, "_KDF_SLOTS", threading.BoundedSemaphore(1))
    monkeypatch.setattr(auth, "KDF_WAIT_SECONDS", 0.05)
    assert auth._argon_hash("passwort", b"s" * 16, b"p" * 32)
    auth._KDF_SLOTS.acquire()
    try:
        with pytest.raises(auth.KdfBusy):
            auth._argon_hash("passwort", b"s" * 16, b"p" * 32)
        with pytest.raises(auth.KdfBusy):
            auth._password_hash("passwort", b"s" * 16)
    finally:
        auth._KDF_SLOTS.release()


def test_the_default_number_of_slots_is_bounded(monkeypatch) -> None:
    monkeypatch.delenv("AQUATICY_KDF_PARALLEL", raising=False)
    assert 2 <= auth._kdf_parallel() <= 8
    monkeypatch.setenv("AQUATICY_KDF_PARALLEL", "3")
    assert auth._kdf_parallel() == 3


def test_a_busy_server_answers_503_not_500(client, monkeypatch) -> None:  # noqa: F811
    def beschaeftigt(self) -> None:
        raise auth.KdfBusy("Gerade melden sich sehr viele an. Versuch es gleich noch einmal.")

    monkeypatch.setattr(web.Handler, "_get", beschaeftigt)
    status, body = client("GET", "/api/auth/status")
    assert status == 503 and "gleich noch einmal" in json.loads(body)["error"]


def test_login_failures_are_kept_even_when_the_table_is_full() -> None:
    from pathlib import Path

    quelle = Path(web.__file__).read_text(encoding="utf-8")
    assert "LOGIN_FAILS = RateLimiter(attempts=10, window_seconds=15 * 60, keep_full=True)" \
        in quelle
    assert web.LOGIN_FAILS.keep_full is True, "auch die Fixture in conftest.py"

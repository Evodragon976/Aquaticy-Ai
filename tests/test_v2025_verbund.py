"""20.2.5: Server-Verbund (nur Aquaticy).

Jeder Test scheitert auf 20.2.4. Die Server laufen in einem Prozess, verbunden ueber den Speicher.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from aquaticy import cluster
from tests.test_cluster import _konto, _paar, _verbinden, verbund  # noqa: F401


def test_removing_a_server_keeps_its_latest_changes(verbund: Any) -> None:  # noqa: F811
    a, b, _, konto, gefragt, neustarts = verbund
    _verbinden(a, b, gefragt, neustarts)
    ordner_a, ordner_b = a.data_dir / "users" / konto.id, b.data_dir / "users" / konto.id
    for ordner in (ordner_a, ordner_b):
        ordner.mkdir(parents=True, exist_ok=True)
        (ordner / "notiz.txt").write_text("alt", encoding="utf-8")
    a.homes[konto.id] = b.homes[konto.id] = b.node_id
    a.last_ok[b.node_id] = b.last_ok[a.node_id] = time.time()
    (ordner_b / "notiz.txt").write_text("gerade eben geschrieben", encoding="utf-8")
    a.remove(b.node_id)
    assert (ordner_a / "notiz.txt").read_text(encoding="utf-8") == "gerade eben geschrieben"
    assert a.member(b.node_id) is None


def test_leaving_hands_the_latest_changes_to_the_master(verbund: Any) -> None:  # noqa: F811
    a, b, _, konto, gefragt, neustarts = verbund
    _verbinden(a, b, gefragt, neustarts)
    ordner_a, ordner_b = a.data_dir / "users" / konto.id, b.data_dir / "users" / konto.id
    ordner_b.mkdir(parents=True, exist_ok=True)
    (ordner_b / "notiz.txt").write_text("neu", encoding="utf-8")
    a.homes[konto.id] = b.homes[konto.id] = b.node_id
    a.last_ok[b.node_id] = b.last_ok[a.node_id] = time.time()
    b.leave()
    assert (ordner_a / "notiz.txt").read_text(encoding="utf-8") == "neu"
    assert not b.joined


def test_a_broken_account_table_deletes_no_copies(tmp_path: Path, monkeypatch: Any) -> None:
    _, b = _paar(tmp_path, 1111)
    ordner = b.data_dir / "users" / "konto1"
    ordner.mkdir(parents=True)
    uhr = [time.time()]
    monkeypatch.setattr(cluster, "_now", lambda: uhr[0])
    (b.data_dir / cluster.SHARED_DB).unlink(missing_ok=True)
    for _ in range(4):
        b._sweep_orphans()
        uhr[0] += 45
    assert ordner.exists(), "ohne lesbare Kontenliste wird nichts geloescht"


def _meldung(**mehr: Any) -> bytes:
    return json.dumps({"app": "aquaticy", "node": secrets.token_hex(16), "name": "x",
                       "port": 8765, **mehr}).encode()


def test_foreign_messages_cannot_fill_the_memory(tmp_path: Path) -> None:
    c = cluster.Cluster(tmp_path, port=1201)
    for _ in range(1500):
        c.note_beacon(_meldung(), "192.168.1.20")
    assert len(c.discovered) <= 500
    c.state["enabled"] = True
    for _ in range(120):
        kennung = secrets.token_hex(16)
        c.handle_hello({"id": kennung, "node": secrets.token_hex(16), "port": 1,
                        "commit": cluster._b64(b"c" * 32)}, "192.168.1.20")
        c.hello_reveal({"id": kennung, "pub": cluster._b64(b"p" * 32),
                        "kem_ct": cluster._b64(b"k")}, "192.168.1.20")
    assert len(c.invites_in) <= 60


def test_a_server_name_cannot_write_into_your_terminal(tmp_path: Path) -> None:
    boese = "Server\x1b[2J\n  Angenommen. Code: 123 456\u202e"
    c = cluster.Cluster(tmp_path, port=1202)
    c.note_beacon(_meldung(name=boese, version="1\x1b[31m"), "192.168.1.20")
    gefunden = c.found()[0]
    c.state["enabled"] = True
    kennung = secrets.token_hex(16)
    c.handle_hello({"id": kennung, "node": secrets.token_hex(16), "port": 1, "name": boese,
                    "commit": cluster._b64(b"c" * 32)}, "192.168.1.20")
    for name in (gefunden["name"], gefunden["version"], c.invites_in[kennung].peer["name"]):
        assert name and name.isprintable() and "\n" not in name


def test_switching_off_and_on_never_doubles_the_sync(tmp_path: Path, monkeypatch: Any) -> None:
    c = cluster.Cluster(tmp_path, port=1203)
    monkeypatch.setattr(cluster, "SYNC_SECONDS", 0.05)
    monkeypatch.setattr(cluster, "BEACON_SECONDS", 0.05)
    monkeypatch.setattr(cluster.Cluster, "joined", property(lambda self: True))
    monkeypatch.setattr(cluster.Cluster, "_listen_loop", lambda self: None)
    monkeypatch.setattr(c.db, "install", lambda: None)
    laufend: set[int] = set()
    in_arbeit = threading.Event()

    def sync(full: bool = True) -> None:
        laufend.add(threading.get_ident())
        in_arbeit.set()
        time.sleep(0.3)

    monkeypatch.setattr(c, "sync_once", sync)
    c.set_enabled(True)
    assert in_arbeit.wait(5)
    c.set_enabled(False)
    c.set_enabled(True)
    time.sleep(0.5)
    laufend.clear()
    time.sleep(0.9)
    c.set_enabled(False)
    assert len(laufend) == 1


# -- Website und Heimnetz-Name ----------------------------------------------------------------


def test_a_lost_tunnel_is_no_longer_shown_as_connected(tmp_path: Path) -> None:
    import io

    from aquaticy import website

    zeilen = [
        "INF Registered tunnel connection connIndex=0 ip=198.41.200.1",
        "INF Registered tunnel connection connIndex=1 ip=198.41.200.2",
        "ERR Lost connection with the edge connIndex=0",
        "INF Unregistered tunnel connection connIndex=1",
        "INF Registered tunnel connection connIndex=1 ip=198.41.200.2",
    ]
    stand: list[tuple[str, str]] = []

    class Ausgabe(io.BytesIO):
        """Gibt je Lesen ein Stueck zurueck -- auch mitten in einer Zeile."""

        def read1(self, n: int = -1) -> bytes:
            stand.append((tunnel.phase, tunnel.message))
            return self.read(37)

    class Prozess:
        stdout = Ausgabe(("\n".join(zeilen) + "\n").encode())

        def wait(self, timeout: float | None = None) -> int:
            return 1

        def poll(self) -> int:
            return 1

    tunnel = website.Tunnel(tmp_path, lambda: "eyJ" + "t" * 60, locate=lambda: Path("/bin/true"),
                            popen=lambda *a, **k: Prozess(), sleep=lambda s: True)
    tunnel._run()
    phasen = [p for i, (p, _) in enumerate(stand) if i == 0 or stand[i - 1][0] != p]
    assert phasen == ["startet", "laeuft", "startet", "laeuft"], stand
    assert any("unterbrochen" in text for _, text in stand)


def test_a_test_certificate_is_replaced_after_the_trial(tmp_path: Path) -> None:
    from datetime import UTC, datetime, timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    from aquaticy import website

    key, jetzt = ec.generate_private_key(ec.SECP256R1()), datetime.now(UTC)

    def ablegen(aussteller: str) -> None:
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, aussteller)])
        zert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(7)
                .not_valid_before(jetzt - timedelta(days=1))
                .not_valid_after(jetzt + timedelta(days=80))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("chat.example.de")]),
                               critical=False).sign(key, hashes.SHA256()))
        pfad, geheim = website.cert_paths(tmp_path)
        pfad.parent.mkdir(parents=True, exist_ok=True)
        pfad.write_bytes(zert.public_bytes(serialization.Encoding.PEM))
        geheim.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()))

    ablegen("(STAGING) Riddling Rhubarb E12")
    assert website.needs_certificate(tmp_path, "chat.example.de")
    assert website.ca_pool_for(tmp_path, "chat.example.de"), "niemand vertraut dem Testzertifikat"
    assert not website.tls_context(tmp_path, "chat.example.de")[1]
    # Gegenproben: im Testbetrieb reicht es, und ein echtes bleibt gueltig.
    assert not website.needs_certificate(tmp_path, "chat.example.de", staging=True)
    ablegen("E7")
    assert not website.needs_certificate(tmp_path, "chat.example.de")
    assert website.ca_pool_for(tmp_path, "chat.example.de") == ""


def test_a_name_service_that_ends_at_once_is_no_success(tmp_path: Path,
                                                        monkeypatch: Any) -> None:
    import sys

    from aquaticy import homename

    monkeypatch.setitem(sys.modules, "zeroconf", None)
    werkzeug = tmp_path / "avahi-publish-address"
    monkeypatch.setattr(homename.shutil, "which",
                        lambda name: str(werkzeug) if name == werkzeug.name else None)

    def schreiben(inhalt: str) -> None:
        werkzeug.write_text("#!/bin/sh\n" + inhalt, encoding="utf-8")
        werkzeug.chmod(0o755)

    ansage = homename.Announcer()
    schreiben("echo 'Daemon not running' >&2\nexit 1\n")
    assert ansage.start("192.168.1.20") is False and "mDNS" in ansage.reason
    schreiben("exec sleep 30\n")
    assert ansage.start("192.168.1.20") is True
    ansage.stop()


def test_the_download_button_is_readable_in_dark_mode() -> None:
    import re

    from aquaticy import homename

    seite = homename.instructions_page()

    def hell(farbe: str) -> float:
        farbe = "".join(z * 2 for z in farbe) if len(farbe) == 3 else farbe
        werte = [int(farbe[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        linear = [w / 12.92 if w <= 0.03928 else ((w + 0.055) / 1.055) ** 2.4 for w in werte]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    dunkel = seite[seite.index("prefers-color-scheme:dark"):seite.index("body{")]
    flaeche = re.search(r"--accent:#([0-9a-f]{3,6})", dunkel)[1]
    schrift = re.search(r"--auf:#([0-9a-f]{3,6})", dunkel)
    farbe = schrift[1] if schrift else re.search(r"knopf\{[^}]*;color:#([0-9a-f]{3,6})", seite)[1]
    a, b = sorted((hell(flaeche), hell(farbe)), reverse=True)
    assert (a + 0.05) / (b + 0.05) >= 4.5

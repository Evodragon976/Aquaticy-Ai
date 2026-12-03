"""19.0.0: Kopplung im Server-Verbund hybrid -- X25519 und ML-KEM-1024 (FIPS 203).

Bis 18.2.2 kam der Verbindungsschluessel nur aus X25519. Wer die Kopplung heute mitschneidet,
koennte ihn mit einem kuenftigen Quantenrechner (Shor) ausrechnen ("jetzt speichern, spaeter
entschluesseln"). Jetzt steckt zusaetzlich ein ML-KEM-1024-Geheimnis darin.
"""

from __future__ import annotations

import json
import os
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import mlkem

from aquaticy import cluster
from tests.test_cluster import _verbinden, _warte, verbund  # noqa: F401

ID = "ab" * 16
PUB_M, PUB_I = b"m" * 32, b"i" * 32


def _mitschreiben(a: cluster.Cluster, aendern: Any = None) -> list[tuple[str, dict, dict]]:
    """Schneidet mit, was der Master schickt und bekommt -- auf Wunsch veraendert."""
    gesehen: list[tuple[str, dict, dict]] = []
    netz = a._transport

    def transport(ziel: dict, pfad: str, body: bytes, timeout: float) -> bytes:
        anfrage = json.loads(body)
        if aendern is not None:
            anfrage = aendern("anfrage", pfad, anfrage)
        antwort = json.loads(netz(ziel, pfad, json.dumps(anfrage).encode(), timeout))
        if aendern is not None:
            antwort = aendern("antwort", pfad, antwort)
        gesehen.append((pfad, anfrage, antwort))
        return json.dumps(antwort).encode()

    a._transport = transport
    return gesehen


# -- die Bausteine ---------------------------------------------------------------------------


def test_both_sides_build_the_same_transcript_with_lengths() -> None:
    kem_pub = os.urandom(cluster.KEM_PUB_BYTES)
    eins = cluster.pairing_transcript(ID, PUB_M, PUB_I, kem_pub)
    assert eins == cluster.pairing_transcript(ID, PUB_M, PUB_I, kem_pub)
    # Mit Laengen davor verschiebt sich keine Grenze zwischen zwei Feldern.
    assert cluster.pairing_transcript(ID, b"ab", b"c", b"") != cluster.pairing_transcript(
        ID, b"a", b"bc", b"")
    assert cluster.pairing_transcript(ID, PUB_I, PUB_M, kem_pub) != eins, "Rollen zaehlen"


def test_a_swapped_ciphertext_keeps_the_codes_but_breaks_the_key() -> None:
    """Die Codes haengen nicht am Chiffretext (sonst koennte ein falscher Master so lange neu
    verkapseln, bis der Code passt). Der Schluessel aber schon -- und am ML-KEM-Geheimnis."""
    transcript = cluster.pairing_transcript(ID, PUB_M, PUB_I, os.urandom(1568))
    x, k = os.urandom(32), os.urandom(32)
    key, code, zurueck = cluster.pairing_secrets(x, k, transcript, b"ct-1")
    key2, code2, zurueck2 = cluster.pairing_secrets(x, k, transcript, b"ct-2")
    assert (code, zurueck) == (code2, zurueck2) and key != key2
    key3, code3, _ = cluster.pairing_secrets(x, os.urandom(32), transcript, b"ct-1")
    assert code3 == code and key3 != key, "ohne das ML-KEM-Geheimnis kein Schluessel"


def test_the_codes_cover_the_kem_key_of_the_invited_server() -> None:
    """Tauscht jemand den ML-KEM-Schluessel des Eingeladenen aus, passen die Codes nicht."""
    x, k = os.urandom(32), os.urandom(32)
    _, code, _ = cluster.pairing_secrets(
        x, k, cluster.pairing_transcript(ID, PUB_M, PUB_I, b"\x01" * 1568), b"ct")
    _, anders, _ = cluster.pairing_secrets(
        x, k, cluster.pairing_transcript(ID, PUB_M, PUB_I, b"\x02" * 1568), b"ct")
    assert code != anders


def test_an_incomplete_exchange_gives_no_key() -> None:
    with pytest.raises(cluster.ClusterError):
        cluster.pairing_secrets(os.urandom(32), b"", b"t", b"ct")


def test_ml_kem_1024_has_the_expected_sizes() -> None:
    privat = mlkem.MLKEM1024PrivateKey.generate()
    geteilt, chiffre = privat.public_key().encapsulate()
    assert len(privat.public_key().public_bytes_raw()) == cluster.KEM_PUB_BYTES
    assert len(chiffre) == cluster.KEM_CT_BYTES and len(geteilt) == 32
    assert privat.decapsulate(chiffre) == geteilt


# -- die Kopplung im Ganzen ------------------------------------------------------------------


def test_the_pairing_sends_ml_kem_and_still_works(verbund: Any) -> None:  # noqa: F811
    a, b, _, _, gefragt, neustarts = verbund
    gesehen = _mitschreiben(a)
    _verbinden(a, b, gefragt, neustarts)
    hallo = next(antwort for pfad, _, antwort in gesehen if pfad == "/cluster/hello")
    enthuellt = next(anfrage for pfad, anfrage, _ in gesehen if pfad == "/cluster/hello-reveal")
    assert len(cluster._unb64(hallo["kem"])) == 1568 and hallo["kem_alg"] == "ML-KEM-1024"
    assert len(cluster._unb64(enthuellt["kem_ct"])) == 1568
    assert a.member(b.node_id) is not None or b.info, "gekoppelt"


def test_a_master_without_ml_kem_is_refused(verbund: Any) -> None:  # noqa: F811
    """Ein alter Master (oder jemand dazwischen) laesst den Chiffretext weg: kein Rueckfall."""
    a, b, _, _, gefragt, _ = verbund

    def ohne(art: str, pfad: str, inhalt: dict) -> dict:
        if art == "anfrage" and pfad == "/cluster/hello-reveal":
            inhalt.pop("kem_ct", None)
        return inhalt

    _mitschreiben(a, ohne)
    with pytest.raises(cluster.ClusterError, match="quantensicher"):
        a.invite("127.0.0.1", 1002)
    (eingeladen,) = b.invites_in.values()
    assert eingeladen.status == "failed" and not eingeladen.code and not eingeladen.key
    assert gefragt == [], "keine Rueckfrage im Terminal"


def test_an_invited_server_without_ml_kem_is_refused(verbund: Any) -> None:  # noqa: F811
    a, _b, *_ = verbund

    def ohne(art: str, pfad: str, inhalt: dict) -> dict:
        if art == "antwort" and pfad == "/cluster/hello":
            inhalt.pop("kem", None)
        return inhalt

    gesehen = _mitschreiben(a, ohne)
    with pytest.raises(cluster.ClusterError, match="quantensicher"):
        a.invite("127.0.0.1", 1002)
    assert [p for p, _, _ in gesehen] == ["/cluster/hello"], "der Master nennt nichts weiter"
    assert not a.invites_out


def test_a_short_ciphertext_is_refused(verbund: Any) -> None:  # noqa: F811
    a, b, *_ = verbund

    def kurz(art: str, pfad: str, inhalt: dict) -> dict:
        if art == "anfrage" and pfad == "/cluster/hello-reveal":
            inhalt["kem_ct"] = cluster._b64(b"x" * 32)
        return inhalt

    _mitschreiben(a, kurz)
    with pytest.raises(cluster.ClusterError):
        a.invite("127.0.0.1", 1002)
    assert next(iter(b.invites_in.values())).status == "failed"


def test_a_swapped_ciphertext_never_completes_the_pairing(verbund: Any) -> None:  # noqa: F811
    """Jemand dazwischen verkapselt selbst an den Eingeladenen. Die Codes passen dann zwar
    (X25519 ist unberuehrt), aber die Schluessel nicht: Der Beitritt scheitert."""
    a, b, _, _, _, neustarts = verbund
    kem_pub: dict[str, bytes] = {}

    def tauschen(art: str, pfad: str, inhalt: dict) -> dict:
        if art == "antwort" and pfad == "/cluster/hello":
            kem_pub["ek"] = cluster._unb64(inhalt["kem"])
        if art == "anfrage" and pfad == "/cluster/hello-reveal":
            _, fremd = mlkem.MLKEM1024PublicKey.from_public_bytes(kem_pub["ek"]).encapsulate()
            inhalt["kem_ct"] = cluster._b64(fremd)
        return inhalt

    _mitschreiben(a, tauschen)
    einladung = a.invite("127.0.0.1", 1002)
    eingeladen = b.invites_in[einladung.id]
    assert eingeladen.code == einladung.code, "die Codes allein verraten den Tausch nicht"
    assert eingeladen.key != einladung.key, "die Schluessel passen nicht"
    b.answer(einladung.id, True, einladung.code)
    _warte(lambda: einladung.status == "accepted")
    with pytest.raises(cluster.ClusterError):
        a.confirm(einladung.id, eingeladen.code_back)
    assert not b.info and "b" not in neustarts and a.member(b.node_id) is None


def test_the_invited_server_keeps_its_ml_kem_key_only_until_the_reveal(
        verbund: Any) -> None:  # noqa: F811
    a, b, *_ = verbund
    einladung = a.invite("127.0.0.1", 1002)
    eingeladen = b.invites_in[einladung.id]
    assert eingeladen.kem_secret == b"" and eingeladen.secret == b""
    assert "kem" not in json.dumps(eingeladen.public())


def test_without_ml_kem_in_cryptography_nothing_is_paired(verbund: Any,  # noqa: F811
                                                          monkeypatch) -> None:
    a, b, *_ = verbund

    def fehlt() -> Any:
        raise cluster.ClusterError("Dieses System kann kein ML-KEM (Test).")

    monkeypatch.setattr(cluster, "mlkem", fehlt)
    with pytest.raises(cluster.ClusterError, match="ML-KEM"):
        a.invite("127.0.0.1", 1002)
    antwort = b.handle_hello({"id": ID, "node": "cd" * 16, "port": 1001,
                              "commit": cluster._b64(b"x" * 32)}, "127.0.0.1")
    assert "ML-KEM" in antwort["error"] and "pub" not in antwort


def test_ssh_keeps_the_quantum_safe_key_exchange_of_openssh() -> None:
    """OpenSSH tauscht Schluessel ab 9.0 hybrid (sntrup761x25519, ab 9.9 mlkem768x25519).
    Eine eigene KexAlgorithms-Liste wuerde das abschalten."""
    from pathlib import Path

    paket = Path(cluster.__file__).parent
    for datei in paket.glob("*.py"):
        assert "KexAlgorithms" not in datei.read_text(encoding="utf-8"), datei.name


def test_the_readme_is_honest_about_what_is_not_quantum_safe() -> None:
    from pathlib import Path

    readme = (Path(cluster.__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    for wort in ("ML-KEM-1024", "AES-256-GCM", "Let's Encrypt", "OpenSSL 3.0", "neu"):
        assert wort in readme
    assert "Annehmen? [yes/no]" not in readme, "seit 18.2.2 nimmt man mit dem Code an"

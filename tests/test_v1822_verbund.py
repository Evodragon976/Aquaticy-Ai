"""18.2.2: Kopplung im Server-Verbund mit Commitment, Code auf beiden Seiten, echter Absender.

Gemeldet:
* Der sechsstellige Code wurde ohne Commitment ausgehandelt. Ein Angreifer im Heimnetz konnte
  zwischen beiden Servern so lange eigene Schluessel probieren, bis beide Seiten denselben Code
  zeigten (nachgestellt: 6,9 s, der Master wartet 10 s).
* Der eingeladene Server nahm mit "yes" an, ohne Code.
* "from" war nur ein Textfeld: Jedes Mitglied konnte sich mit dem Gruppenschluessel als Master
  ausgeben oder beim Master ein anderes Mitglied abmelden.
* Ankuendigungen ueber UDP wurden nicht geprueft.
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from aquaticy import cluster
from tests.test_cluster import Netz, _verbinden, _warte, verbund  # noqa: F401


def _einladen(a: cluster.Cluster, b: cluster.Cluster) -> tuple[cluster.Invite, cluster.Invite]:
    einladung = a.invite("127.0.0.1", 1002)
    return einladung, b.invites_in[einladung.id]


def test_the_master_commits_before_it_reveals_its_key(verbund: Any) -> None:  # noqa: F811
    a, b, *_ = verbund
    gesehen: list[tuple[str, dict]] = []
    netz = a._transport

    def mitschreiben(ziel: dict, pfad: str, body: bytes, timeout: float) -> bytes:
        gesehen.append((pfad, json.loads(body)))
        return netz(ziel, pfad, body, timeout)

    a._transport = mitschreiben
    einladung, _ = _einladen(a, b)
    pfade = [p for p, _ in gesehen]
    assert pfade[:2] == ["/cluster/hello", "/cluster/hello-reveal"]
    hallo, enthuellt = gesehen[0][1], gesehen[1][1]
    assert "pub" not in hallo, "der Schluessel des Masters steht noch nicht in der Einladung"
    pub = cluster._unb64(enthuellt["pub"])
    assert cluster._unb64(hallo["commit"]) == hashlib.sha256(
        b"aquaticy-pair-commit\x00" + einladung.id.encode() + b"\x00" + pub).digest()


def test_a_key_that_does_not_match_the_commitment_is_refused(verbund: Any) -> None:  # noqa: F811
    _, b, _, _, gefragt, _ = verbund
    einladung_id = "ab" * 16
    antwort = b.handle_hello({"id": einladung_id, "node": "cd" * 16, "port": 1001,
                              "commit": cluster._b64(b"x" * 32)}, "127.0.0.1")
    assert len(cluster._unb64(antwort["pub"])) == 32
    assert gefragt == [], "keine Rueckfrage, solange der Master seinen Schluessel nicht nennt"
    assert not (b.dir / "pending.json").exists() or json.loads(
        (b.dir / "pending.json").read_text()) == []
    falsch = b.hello_reveal({"id": einladung_id, "pub": cluster._b64(b"y" * 32)}, "127.0.0.1")
    assert "error" in falsch and b.invites_in[einladung_id].status == "failed"
    assert gefragt == [] and not b.invites_in[einladung_id].code
    nochmal = b.hello_reveal({"id": einladung_id, "pub": cluster._b64(b"y" * 32)}, "127.0.0.1")
    assert "error" in nochmal, "nur ein Versuch"


def test_the_reveal_must_come_from_the_same_address(verbund: Any) -> None:  # noqa: F811
    _, b, *_ = verbund
    einladung_id = "ef" * 16
    b.handle_hello({"id": einladung_id, "node": "cd" * 16, "port": 1001,
                    "commit": cluster._b64(b"x" * 32)}, "192.168.1.5")
    assert "error" in b.hello_reveal({"id": einladung_id, "pub": cluster._b64(b"y" * 32)},
                                     "192.168.1.6")
    assert b.invites_in[einladung_id].status == "pending", "ein Fremder verbrennt sie nicht"


def test_the_invited_server_needs_the_masters_code(verbund: Any) -> None:  # noqa: F811
    a, b, _, _, gefragt, _ = verbund
    einladung, eingeladen = _einladen(a, b)
    assert gefragt and "code" in gefragt[0] and not gefragt[0]["code"], \
        "der Eingeladene sieht den Code nicht -- er muss den vom Master abtippen"
    assert a.view()["invites"][0]["code"] == cluster.format_code(einladung.code)
    b.answer(einladung.id, True)
    assert eingeladen.status == "pending", "ein Ja ohne Code nimmt nicht an"
    assert eingeladen.tries == 0, "ein leeres Ja verbraucht keinen Versuch"
    assert b.hello_status({"id": einladung.id}, "127.0.0.1") == {"status": "pending"}
    falsch = "000000" if einladung.code != "000000" else "111111"
    b.answer(einladung.id, True, falsch)
    b.answer(einladung.id, True, falsch)
    assert eingeladen.status == "pending" and eingeladen.tries == 2
    b.answer(einladung.id, True, cluster.format_code(einladung.code))
    assert eingeladen.status == "accepted"
    assert "code" not in b.hello_status({"id": einladung.id}, "127.0.0.1")


def test_three_wrong_codes_on_the_invited_server_end_it(verbund: Any) -> None:  # noqa: F811
    a, b, *_ = verbund
    einladung, eingeladen = _einladen(a, b)
    falsch = "000000" if einladung.code != "000000" else "111111"
    for _ in range(cluster.CODE_TRIES):
        b.answer(einladung.id, True, falsch)
    assert eingeladen.status == "failed"
    b.answer(einladung.id, True, einladung.code)
    assert eingeladen.status == "failed", "danach hilft auch der richtige nicht mehr"
    _warte(lambda: einladung.status == "failed")
    with pytest.raises(cluster.ClusterError):
        a.confirm(einladung.id, einladung.code)


def _gefaelscht(von: str, key: bytes, op: str, args: dict | None = None) -> bytes:
    """Eine Nachricht mit beliebigem "from", versiegelt mit *key*."""
    innen = json.dumps({"op": op, "ts": cluster._now(), "n": "aa" * 12, "a": args or {}})
    return json.dumps({"from": von, "box": cluster._b64(cluster.seal(key, innen.encode(),
                                                                       "rpc"))}).encode()


def test_a_member_cannot_pose_as_the_master(verbund: Any) -> None:  # noqa: F811
    a, b, _, _, gefragt, neustarts = verbund
    _verbinden(a, b, gefragt, neustarts)
    gruppe = b.key
    with pytest.raises(cluster.ClusterError):
        b.handle_rpc(_gefaelscht(a.node_id, gruppe, "kick"), "127.0.0.1")
    assert b.joined, "der Gruppenschluessel reicht nicht, um sich als Master auszugeben"
    echt = a.call(b.node_id, "ping", {})
    assert "load" in echt, "mit dem Schluessel aus der Kopplung geht es"


def test_a_member_cannot_sign_off_another_member(verbund: Any) -> None:  # noqa: F811
    a, b, _, _, gefragt, neustarts = verbund
    _verbinden(a, b, gefragt, neustarts)
    with pytest.raises(cluster.ClusterError):
        a.handle_rpc(_gefaelscht(b.node_id, a.key, "leave"), "127.0.0.1")
    assert a.member(b.node_id) is not None


def test_master_operations_need_the_pairing_key(verbund: Any) -> None:  # noqa: F811
    a, b, _, _, gefragt, neustarts = verbund
    _verbinden(a, b, gefragt, neustarts)
    for op in ("members", "kick", "rekey", "release", "pull", "adopt"):
        with pytest.raises(cluster.ClusterError, match="Unbekannter Aufruf"):
            b._dispatch(a.node_id, op, {}, gekoppelt=False)


def test_a_second_beacon_with_the_same_id_is_flagged(verbund: Any) -> None:  # noqa: F811
    a, *_ = verbund
    kennung = "12" * 16
    ankuendigung = json.dumps({"app": "aquaticy", "node": kennung, "name": "echt", "port": 1002})
    a.note_beacon(ankuendigung.encode(), "192.168.1.10")
    a.note_beacon(ankuendigung.replace("echt", "falsch").encode(), "192.168.1.66")
    (gefunden,) = a.found()
    assert gefunden["address"] == "192.168.1.10" and gefunden["conflict"] is True
    assert gefunden["name"] == "echt", "die zweite Meldung ueberschreibt nichts"
    with pytest.raises(cluster.ClusterError, match="zwei Server"):
        a.invite("192.168.1.10", 1002)


def test_the_terminal_asks_for_the_code(verbund: Any, monkeypatch, capsys) -> None:  # noqa: F811
    a, b, *_ = verbund
    einladung, eingeladen = _einladen(a, b)
    frage = cluster.TerminalPrompt()
    frage.cluster = b
    falsch = "000000" if einladung.code != "000000" else "111111"
    eingaben = iter([falsch, einladung.code])

    class Tty:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(cluster.sys, "stdin", Tty())
    monkeypatch.setattr("builtins.input", lambda text="": next(eingaben))
    frage._ask(eingeladen.public())
    text = capsys.readouterr().out
    assert "Der Code stimmt nicht" in text and "Angenommen" in text
    assert eingeladen.status == "accepted"


def test_the_cli_answers_with_the_code(verbund: Any, monkeypatch) -> None:  # noqa: F811
    from types import SimpleNamespace

    from typer.testing import CliRunner

    from aquaticy import cli

    a, b, *_ = verbund
    einladung, eingeladen = _einladen(a, b)
    b._write_pending()
    halt = threading.Event()

    def server() -> None:
        while not halt.is_set():
            b.poll_answers()
            halt.wait(0.1)

    faden = threading.Thread(target=server, daemon=True)
    faden.start()
    monkeypatch.setattr(cli, "get_settings", lambda: SimpleNamespace(data_dir=b.data_dir))
    try:
        ergebnis = CliRunner().invoke(cli.app, ["cluster"], input=f"{einladung.code}\n")
    finally:
        halt.set()
        faden.join(2)
    assert ergebnis.exit_code == 0, ergebnis.output
    assert "Angenommen" in ergebnis.output and cluster.format_code(eingeladen.code_back) in \
        ergebnis.output
    assert eingeladen.status == "accepted"


def test_old_answers_with_only_yes_no_longer_accept(verbund: Any) -> None:  # noqa: F811
    """Eine Antwortdatei im alten Format ("yes" ohne Code) nimmt nicht mehr an."""
    a, b, *_ = verbund
    einladung, eingeladen = _einladen(a, b)
    ordner = b.dir / "answers"
    ordner.mkdir(exist_ok=True)
    (ordner / "alt.json").write_text(json.dumps({"id": einladung.id, "answer": "yes"}))
    b.poll_answers()
    assert eingeladen.status == "pending"


def test_hello_reveal_is_a_known_route() -> None:
    quelle = (Path(cluster.__file__).parent / "web.py").read_text(encoding="utf-8")
    assert '"/cluster/hello-reveal": verbund.hello_reveal' in quelle


@pytest.mark.parametrize("text", [
    "Der andere Server hat abgelehnt.", "Die Einladung ist abgelaufen.",
    "Keine Antwort — die Einladung ist abgelaufen.", "Der Code stimmt nicht.",
    "Dreimal ein falscher Code — die Einladung ist verfallen.",
    "Verbunden. Der andere Server übernimmt jetzt die Daten.",
    "Angenommen. Gib jetzt den Code ein, den der andere Server im Terminal zeigt.",
    "Einladen kann nur der Master des Verbunds.", "Dieser Server ist schon im Verbund.",
    "Diese Einladung gibt es nicht mehr.", "Der andere Server hat noch nicht angenommen.",
    "Der Server antwortet noch — eine Übernahme ist nicht nötig.",
    "Nur Server im eigenen Netz lassen sich verbinden.",
])
def test_cluster_messages_have_an_english_text(text: str) -> None:
    """Vorher blieben Meldungen des Verbunds in der englischen Oberflaeche deutsch."""
    seite = (Path(cluster.__file__).parent / "webui.html").read_text(encoding="utf-8")
    assert f'"{text}": "' in seite


def test_the_master_does_not_accept_its_own_code(verbund: Any) -> None:  # noqa: F811
    """Mit nur einem Code tippte man auf dem Master die Zahl ab, die er selbst zeigt. Ein
    Angreifer, der dem Master "accepted" meldet, bekaeme so das Verbundgeheimnis."""
    a, b, *_ = verbund
    einladung, eingeladen = _einladen(a, b)
    assert einladung.code == eingeladen.code and einladung.code_back == eingeladen.code_back
    assert einladung.code != einladung.code_back
    b.answer(einladung.id, True, einladung.code)
    _warte(lambda: einladung.status == "accepted")
    with pytest.raises(cluster.ClusterError, match="Code stimmt nicht"):
        a.confirm(einladung.id, einladung.code)
    assert not a.joined
    pending = json.loads((b.dir / "pending.json").read_text())
    assert pending[0]["code"] == cluster.format_code(eingeladen.code_back), \
        "der Eingeladene zeigt nach dem Annehmen den zweiten Code"
    a.confirm(einladung.id, eingeladen.code_back)


def test_an_invite_without_a_second_code_accepts_nothing(tmp_path: Path) -> None:
    server = cluster.Cluster(tmp_path)
    server.state["enabled"] = True
    alt = cluster.Invite(id="b" * 32, peer={}, status="accepted", code="123456",
                         created=cluster._now(), outgoing=True)
    server.invites_out[alt.id] = alt
    for eingabe in ("", "123456"):
        with pytest.raises(cluster.ClusterError, match="Code stimmt nicht"):
            server.confirm(alt.id, eingabe)

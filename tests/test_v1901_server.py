"""19.0.1 Server: Speicher-Verbund, Zwei-Faktor-Codes und der Start auf Vercel.

Gefunden mit /code-review und /security-review. Jeder Test scheitert auf 19.0.0 Server.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aquaticy import vercel, vercel_blob
from aquaticy import vercel_verbund as vv
from aquaticy.zweifaktor import ZweiFaktor, ZweiFaktorFehler
from tests.test_v1657 import (  # noqa: F401
    ANMELDEN,
    GERAET,
    KEKS,
    Postfach,
    Uhr,
    auth,
    konto,
    postfach,
    uhr,
    zf,
)
from tests.test_vercel_verbund import schluessel, vier  # noqa: F401


def test_an_empty_mirror_is_no_empty_verbund_while_the_main_database_is_down(
        schluessel: bytes, tmp_path: Path) -> None:  # noqa: F811
    """Sonst liefe die Instanz mit leeren Konten -- und die naechste Sicherung loeschte alles."""
    dbs = vier()
    dbs[0].kaputt = True
    verbund = vv.Verbund(dbs, schluessel, tmp_path)  # type: ignore[arg-type]
    with pytest.raises(vv.VerbundFehler):
        verbund.start_laden()


def test_a_failed_resend_keeps_the_code_the_user_has(zf: ZweiFaktor, auth,  # noqa: F811
                                                    postfach: Postfach,  # noqa: F811
                                                    uhr: Uhr) -> None:  # noqa: F811
    antwort = zf.beginnen(konto(auth), ANMELDEN, GERAET, KEKS)
    alt = postfach.code()
    uhr.t += 61
    postfach.kaputt = True
    with pytest.raises(ZweiFaktorFehler):
        zf.neu_senden(antwort["challenge"], GERAET, KEKS)
    postfach.kaputt = False
    assert zf.pruefen(antwort["challenge"], alt, ANMELDEN, GERAET, KEKS)


def test_the_daily_limit_says_tomorrow(zf: ZweiFaktor, auth, uhr: Uhr) -> None:  # noqa: F811
    for _ in range(20):
        zf.beginnen(konto(auth), ANMELDEN, GERAET, KEKS)
        uhr.t += 16 * 60
    with pytest.raises(ZweiFaktorFehler, match="morgen") as fehler:
        zf.beginnen(konto(auth), ANMELDEN, GERAET, KEKS)
    assert fehler.value.status == 429 and "Viertelstunde" not in str(fehler.value)
    seite = (Path(vercel.__file__).with_name("webui.html")).read_text(encoding="utf-8")
    assert '"Du hast heute schon sehr viele Codes bekommen. Versuch es morgen wieder.":' in seite


def test_a_broken_blob_token_gives_a_clear_start_error(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(vercel, "HOME", tmp_path / "home")
    monkeypatch.setattr(vercel, "_STATE", vercel.new_state())

    def kaputt(home: Path) -> None:
        raise vercel_blob.BlobError("Der Blob-Token ist unvollständig.")

    monkeypatch.setattr(vv, "aus_umgebung", kaputt)
    fehler = vercel.start()
    assert "Blob-Token" in fehler and vercel._STATE["error"] == fehler
    assert vercel._STATE["error_bis"] > 0

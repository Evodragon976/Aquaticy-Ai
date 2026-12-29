"""20.2.5: Funde aus dem Lesen von web.py und quota.py, Zeile fuer Zeile."""

from __future__ import annotations

import io
import json
import queue
import tarfile
import threading
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from aquaticy import anhang, metering, probe, web
from aquaticy.auth import AuthStore
from aquaticy.keyvault import VaultError, check_key
from aquaticy.quota import Quota, QuotaExceeded
from tests.test_web import (  # noqa: F401
    FakeAgent,
    client,
    encode,
    port,
    session,
    web_settings,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 60


@pytest.fixture
def konto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> web.ChatSession:
    """Eine Sitzung mit einem normalen Konto (nicht Ultra)."""
    store = AuthStore(tmp_path / "daten", "pro-code-123", "ultra-code-1234")
    monkeypatch.setattr(web, "AUTH", store)
    monkeypatch.setattr(web, "AIGUARD", None)
    account = store.register("a@example.org", "ein-langes-passwort", "normal", "",
                             username="anna", terms_accepted=True, terms_version="x")
    sitzung = web.ChatSession(store.account(account.id), store.profile_dir(account.id))
    monkeypatch.setattr(web, "SESSION", sitzung)
    return sitzung


# -- Hochladen ------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["shell.php/.", "x.jsp\\.", "a/shell.php/./", "shell.php/ ."])
def test_a_script_cannot_hide_behind_a_trailing_dot_folder(name: str) -> None:
    """Path() laesst "/." am Ende weg: geprueft wurde ".", abgelegt wurde "shell.php"."""
    assert web.blocked_upload(name)
    assert not web.blocked_upload("jsp-vs-php.pdf") and not web.blocked_upload("ordner.php/a.txt")


def test_an_archive_of_text_files_is_not_a_text_file() -> None:
    kiste = io.BytesIO()
    with tarfile.open(fileobj=kiste, mode="w") as archiv:
        eintrag = tarfile.TarInfo("a.txt")
        eintrag.size = 5
        archiv.addfile(eintrag, io.BytesIO(b"hallo"))
    assert anhang.datei_text(kiste.getvalue()) is None
    assert anhang.datei_text("grün\n".encode()) == "grün"


def test_a_long_name_keeps_its_ending() -> None:
    """Ohne ".pdf" hiess ein PDF "kein Text und kein bekanntes Bildformat"."""
    name = web.safe_name("Allgemeine Bedingungen " + "x" * 80 + ".pdf")
    assert name.endswith(".pdf") and len(name) <= 80
    assert len(web.safe_name("y" * 200)) == 80


def test_umlauts_from_a_mac_stay_umlauts() -> None:
    assert web.safe_name(unicodedata.normalize("NFD", "Übersicht März.pdf")) == "Übersicht März.pdf"


def test_the_upload_list_shows_the_name_only(
        client, session: web.ChatSession) -> None:  # noqa: F811
    session._store("urlaub-2026.jpg", PNG)
    text = session._uploads("")
    assert "- urlaub-2026.jpg (" in text


def test_a_missing_image_does_not_tell_the_folder_of_the_server(konto: web.ChatSession) -> None:
    with pytest.raises(FileNotFoundError) as fehler:
        konto._image_question(None, "/image foto.jpg")
    assert str(fehler.value) == "Nicht gefunden: foto.jpg"
    with pytest.raises(ValueError) as fremd:
        konto._image_question(None, "/image ../../anderes.jpg")
    assert "häng das Bild einfach an" in web.user_hint(fremd.value)


# -- Stopp und Rueckfragen ------------------------------------------------------------------------

def test_stop_while_the_pictures_are_read_stops_the_whole_question(
        session: web.ChatSession) -> None:  # noqa: F811
    """Bilder beschreiben dauert Sekunden. Ein Stopp dabei ging verloren."""
    from aquaticy.agent import Agent
    from aquaticy.cache import Cache

    einstellungen = session.settings()
    agent = Agent(einstellungen, cache=Cache(einstellungen.db_path, 1))
    los, weiter = threading.Event(), threading.Event()

    def beschreiben(_pfad: Any) -> str:
        los.set()
        weiter.wait(10)
        return "ein Bild"

    agent.describe_image = beschreiben  # type: ignore[method-assign]
    agent._completion_with_retry = lambda *a, **k: pytest.fail("Modell gefragt")  # type: ignore
    session._agent = agent
    gemeldet: list[str] = []
    faden = threading.Thread(target=lambda: session.ask(
        "Was ist das?", lambda name, payload: gemeldet.append(name),
        [{"name": "a.png", "data": encode(PNG)}, {"name": "b.png", "data": encode(PNG)}]))
    faden.start()
    assert los.wait(10)
    assert session.stop() is True
    weiter.set()
    faden.join(20)
    assert not faden.is_alive()
    assert gemeldet.count("upload") == 1, "das zweite Bild wird nicht mehr gelesen"
    assert "answer_chunk" not in gemeldet


def test_stop_also_ends_a_search_of_standard_and_max(session: web.ChatSession,  # noqa: F811
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy import max_antwort
    from aquaticy.agent import Agent
    from aquaticy.config import MAX_MODEL_ID

    session._settings.model = MAX_MODEL_ID  # type: ignore[union-attr]
    agent = Agent(session.settings())
    los = threading.Event()

    def lange(*_a: Any, **_k: Any) -> str:
        los.set()
        time.sleep(3)
        return "Eine lange Antwort"

    monkeypatch.setattr(max_antwort, "antwort", lange)
    session._agent = agent
    texte: list[str] = []
    faden = threading.Thread(target=lambda: session.ask(
        "Recherchiere Wale", lambda name, payload: texte.append(str(payload.get("text", "")))
        if name == "answer_chunk" else None))
    faden.start()
    assert los.wait(10)
    beginn = time.monotonic()
    assert session.stop() is True
    faden.join(20)
    assert time.monotonic() - beginn < 2 and texte == []


def test_a_late_answer_never_answers_the_next_question(
        session: web.ChatSession) -> None:  # noqa: F811
    """Der Klick kam genau, als die Zeit ablief: Er galt dann fuer die naechste Rueckfrage."""
    class Schlange(queue.Queue):
        abgelaufen = False

        def get(self, block: bool = True, timeout: float | None = None) -> str:
            if self.abgelaufen:
                return super().get(block, timeout)
            self.abgelaufen = True
            session.answer("Ja")
            raise queue.Empty

    session._lock.acquire()
    try:
        session._answers = Schlange()
        assert session._ask_browser("Licht an?", []) == ""
        assert session._answers.qsize() == 0
    finally:
        session._lock.release()


# -- Einstellungen und Schluessel -----------------------------------------------------------------

def test_a_key_the_vault_refuses_stays_in_the_file(tmp_path: Path) -> None:
    datei = tmp_path / ".env"
    datei.write_text("MISTRAL_API_KEY=mit leer zeichen drin\nNVIDIA_NIM_API_KEY=nvapi-gut-12345\n")

    class Bund:
        def names(self) -> list[str]:
            return []

        def set(self, name: str, wert: str) -> None:
            check_key(name, wert)

    from aquaticy.config import read_env_file

    web._move_keys_into_vault(Bund(), datei, read_env_file(datei))
    rest = read_env_file(datei)
    assert rest.get("MISTRAL_API_KEY") == "mit leer zeichen drin"
    assert "NVIDIA_NIM_API_KEY" not in rest


def test_settings_are_saved_completely_or_not_at_all(konto: web.ChatSession) -> None:
    with pytest.raises(ValueError, match="Zugangsschlüssel"):
        web.save_values({"AQUATICY_LOCATION": "Kiel", web.GOOGLE_ID_FIELD: "id.apps",
                         web.GOOGLE_SECRET_FIELD: "kurz"})
    datei = konto.settings().env_path
    assert datei is not None
    assert not datei.exists() or "Kiel" not in datei.read_text()
    with pytest.raises(VaultError):
        from aquaticy.keyvault import check_secret

        check_secret("GOOGLE_CLIENT_SECRET", "kurz")


def test_the_operators_browser_switch_binds_normal_accounts(
        konto: web.ChatSession, monkeypatch: pytest.MonkeyPatch) -> None:
    from aquaticy.config import get_settings

    monkeypatch.setattr(get_settings(), "enable_playwright", False)
    web.save_values({"AQUATICY_ENABLE_PLAYWRIGHT": "true"})
    assert konto.settings().enable_playwright is False


@pytest.mark.parametrize("wort", ["a+b", "a;b", "a,b", 'a"b', "a\\b"])
def test_an_access_word_that_locks_everyone_out_is_refused(wort: str) -> None:
    """"+" wird in der Adresse zum Leerzeichen, ";" beendet das Cookie."""
    assert web.token_problem(wort)
    assert web.token_problem(web.new_token()) == ""


# -- Meldungen ------------------------------------------------------------------------------------

def test_a_clear_hint_survives_a_server_error(client,  # noqa: F811
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web, "AUTH", None)
    monkeypatch.setattr(web.Handler, "_cookie", lambda self, name: "yes")
    status, body = client("POST", "/api/auth/login", {})
    assert status == 503
    assert json.loads(body)["error"] == "Die Kontoverwaltung ist nicht gestartet."


def test_numbers_and_plurals_read_like_german() -> None:
    stand = web.storage_view({"used_mb": 3.1, "limit_mb": 400, "entries": 1})
    assert stand["text"] == "3,1 von 400 MB belegt · 1 Notiz"
    assert stand["title"] == "3,1 von 400 MB belegt"


def test_deleting_one_note_says_one_note(client, session: web.ChatSession) -> None:  # noqa: F811
    session._cache().add_note("Milch kaufen")
    _, body = client("POST", "/api/command", {"line": "/notes clear"})
    assert json.loads(body)["text"].startswith("1 Notiz gelöscht.")


def test_the_weekly_limit_reads_as_a_sentence() -> None:
    satz = web._usage_warning({"week": {"exhausted": True, "resets_text": "morgen um 14:32"}})
    assert satz == "Dein Wochenlimit ist erreicht — es setzt sich morgen um 14:32 zurück."


@pytest.mark.parametrize("weg", ["/api/memory?id=" + "9" * 30])
def test_a_huge_id_is_a_wrong_id_not_a_crash(client, session: web.ChatSession,  # noqa: F811
                                             weg: str) -> None:
    assert client("DELETE", weg)[0] == 400


def test_a_message_that_is_too_long_says_so(client, session: web.ChatSession) -> None:  # noqa: F811
    session._agent = FakeAgent()
    _, body = client("POST", "/api/chat", {"message": "x" * 150_000})
    assert "gekürzt: nur die ersten 99.800 von 150.000 Zeichen" in session._agent.asked[0]
    assert "Deine Nachricht ist gekürzt" in body.decode()


def test_deleting_the_account_names_the_real_reason(
        konto: web.ChatSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Satz "Eine Chat-Antwort läuft noch" kam als "nicht rechtzeitig übertragen" an."""
    def laeuft(_konto: Any) -> None:
        raise TimeoutError("Eine Chat-Antwort läuft noch. Versuche es erneut.")

    monkeypatch.setattr(web, "forget_account_runtime", laeuft)
    gesendet: list[tuple[int, dict[str, Any]]] = []
    handler = SimpleNamespace(
        _account=lambda: konto.account, _cookie=lambda name: "",
        _json=lambda payload, status=200: gesendet.append((status, payload)))
    web.Handler._account_action(handler, "/api/account/wipe",  # type: ignore[arg-type]
                                {"password": "ein-langes-passwort"})
    assert gesendet == [(409, {"ok": False, "error": "Eine Chat-Antwort läuft noch. "
                                                     "Versuche es erneut."})]


# -- Kontingent -----------------------------------------------------------------------------------

def test_a_small_rest_is_not_called_used_up(tmp_path: Path) -> None:
    grenze = Quota(tmp_path / "k.sqlite3", "konto", time.time() - 3 * 86400)
    grenze.record(grenze.session_tokens - 10_000)
    with pytest.raises(QuotaExceeded) as fehler:
        grenze.reserve(20_000, "modell")
    assert "Der Rest deines Kontingents reicht" in str(fehler.value)
    assert fehler.value.which == "session"
    grenze.record(10_000)
    with pytest.raises(QuotaExceeded, match="ist aufgebraucht"):
        grenze.reserve(1, "modell")


def test_the_search_test_counts_against_the_quota(konto: web.ChatSession,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """Der Testknopf suchte sonst beliebig oft mit dem bezahlten Schluessel des Betreibers."""
    monkeypatch.setattr(probe, "check_llm", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(probe, "check_search", lambda *a, **k: (True, "3 Treffer"))
    grenze = konto.settings().quota
    vorher = grenze.remaining()
    antwort = web.Handler._probe(SimpleNamespace(), {})  # type: ignore[arg-type]
    assert antwort["search"]["ok"] is True
    suche = metering.work_cost("suche")
    assert vorher - grenze.remaining() >= suche

    def leer(_settings: Any, _art: str) -> Any:
        raise QuotaExceeded("aufgebraucht")

    monkeypatch.setattr(metering, "reserve_work", leer)
    antwort = web.Handler._probe(SimpleNamespace(), {})  # type: ignore[arg-type]
    assert antwort["search"] == {"ok": False, "message": "aufgebraucht",
                                 "backend": konto.settings().search_backend}


def test_the_cookie_policy_names_every_cookie() -> None:
    """Der Cookie fuer die Google-Anmeldung fehlte, und fuer alle stand dort "SameSite=Strict"."""
    from aquaticy import devices, legal

    seite = legal._cookies()
    namen = {wert for modul in (web, devices) for name, wert in vars(modul).items()
             if name.endswith("_COOKIE") and isinstance(wert, str)}
    assert "aquaticy_google_flow" in namen and len(namen) >= 5
    assert {n for n in namen if f"<code>{n}</code>" not in seite} == set()
    quelle = Path(web.__file__).read_text(encoding="utf-8")
    assert "SameSite=Lax" in quelle and "SameSite=Lax" in seite

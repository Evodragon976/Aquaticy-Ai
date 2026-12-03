"""Ruhende Daten mit AES-256-GCM (quantensicher); liest alte Fernet-Token weiter (19.0.0).

Bis 18.2.2 lag alles Verschluesselte als Fernet-Token auf der Platte: AES-128-CBC plus
HMAC-SHA256. Ein Quantenrechner bricht symmetrische Verfahren nicht, er halbiert mit dem
Grover-Algorithmus nur grob die wirksame Schluessellaenge. AES-128 bleibt damit bei etwa
64 Bit Reserve, AES-256 bei etwa 128 Bit. Darum schreibt Aquaticy seit 19.0.0 nur noch
AES-256-GCM. NIST zaehlt AES-128 schon als Kategorie 1, AES-256 als Kategorie 5 (die
hoechste) seiner Post-Quanten-Stufen.

Format eines Tokens: ``aq256.`` und dann base64url (ohne ``=``) von Nonce (12 Byte) und
Chiffretext mit Tag. Der Schluessel kommt per HKDF-SHA256 aus 32 Byte Schluesselmaterial
und dem Zweck (``memory``, ``google``, ``keyvault:<konto>``, ...). Der Zweck steckt auch im
AAD: Ein Token aus dem einen Speicher laesst sich im anderen nicht lesen.

Alte Fernet-Token (``gAAAAA...``) bleiben lesbar und werden beim naechsten Schreiben
umgestellt. Ein Token mit ``aq256.``, das sich nicht oeffnen laesst, ist nie Klartext:
dann kommt ``TokenError``.
"""

from __future__ import annotations

import base64
import binascii
import secrets
from collections.abc import Iterable

PREFIX = "aq256."
FERNET_PREFIX = "gAAAAA"
NONCE_BYTES = 12
KEY_BYTES = 32
INFO = b"aquaticy/ruhend/aes-256-gcm/v1/"


class TokenError(ValueError):
    """Ein Token laesst sich nicht oeffnen: falscher Schluessel oder beschaedigt."""


def is_token(text: str | bytes) -> bool:
    """Sieht der Wert wie ein Token aus (neu oder alt)? Klartext tut das nie."""
    kopf = text[:6].decode("ascii", "replace") if isinstance(text, bytes) else str(text)[:6]
    return kopf.startswith(PREFIX) or kopf.startswith(FERNET_PREFIX)


def is_current(text: str | bytes) -> bool:
    """Schon im neuen Format (AES-256-GCM)?"""
    kopf = text[:6].decode("ascii", "replace") if isinstance(text, bytes) else str(text)[:6]
    return kopf == PREFIX


def derive(material: bytes, zweck: str) -> bytes:
    """32 Byte AES-Schluessel fuer einen Zweck -- aus 32 Byte Schluesselmaterial."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    if len(material) < KEY_BYTES:
        raise ValueError("Zu wenig Schlüsselmaterial (mindestens 32 Byte).")
    return HKDF(algorithm=hashes.SHA256(), length=KEY_BYTES, salt=None,
                info=INFO + zweck.encode("utf-8")).derive(bytes(material))


def fernet_material(fernet_key: bytes | str) -> bytes:
    """Die 32 Byte hinter einem Fernet-Schluessel (base64url) -- fuer :func:`derive`."""
    roh = fernet_key.encode("ascii") if isinstance(fernet_key, str) else bytes(fernet_key)
    try:
        material = base64.urlsafe_b64decode(roh)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Kein gültiger Schlüssel.") from exc
    if len(material) != KEY_BYTES:
        raise ValueError("Kein gültiger Schlüssel.")
    return material


class Sealer:
    """Verschluesselt mit AES-256-GCM; der erste Schluessel schreibt, alle lesen.

    Args:
        materials: Schluesselmaterial (je 32 Byte), der erste ist der aktuelle.
        zweck: wofuer -- fliesst in Schluessel und AAD ein.
        fernet_keys: alte Fernet-Schluessel (base64url), nur zum Lesen alter Token.
    """

    def __init__(self, materials: Iterable[bytes], zweck: str,
                 fernet_keys: Iterable[bytes] = ()) -> None:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        self.zweck = str(zweck)
        self._aad = ("aquaticy:" + self.zweck).encode("utf-8")
        self._aeads = [AESGCM(derive(m, self.zweck)) for m in materials]
        if not self._aeads:
            raise ValueError("Ohne Schlüssel lässt sich nichts verschlüsseln.")
        self._fernet_keys = [bytes(k) for k in fernet_keys]

    # -- Bytes ------------------------------------------------------------------------------

    def seal(self, data: bytes) -> bytes:
        """Verschluesselt; das Ergebnis ist ASCII (``aq256.``...)."""
        nonce = secrets.token_bytes(NONCE_BYTES)
        roh = nonce + self._aeads[0].encrypt(nonce, bytes(data), self._aad)
        return PREFIX.encode("ascii") + base64.urlsafe_b64encode(roh).rstrip(b"=")

    def unseal(self, token: bytes) -> bytes:
        """Entschluesselt ein neues oder altes Token.

        Raises:
            TokenError: kein Token, falscher Schluessel oder beschaedigt.
        """
        token = bytes(token).strip()
        if token.startswith(PREFIX.encode("ascii")):
            return self._open_neu(token[len(PREFIX):])
        if token.startswith(FERNET_PREFIX.encode("ascii")) and self._fernet_keys:
            return self._open_fernet(token)
        raise TokenError("Kein lesbares Token.")

    def _open_neu(self, rest: bytes) -> bytes:
        from cryptography.exceptions import InvalidTag

        try:
            roh = base64.urlsafe_b64decode(rest + b"=" * (-len(rest) % 4))
        except (binascii.Error, ValueError) as exc:
            raise TokenError("Das Token ist beschädigt.") from exc
        if len(roh) < NONCE_BYTES + 16:
            raise TokenError("Das Token ist beschädigt.")
        nonce, chiffre = roh[:NONCE_BYTES], roh[NONCE_BYTES:]
        for aead in self._aeads:
            try:
                return bytes(aead.decrypt(nonce, chiffre, self._aad))
            except InvalidTag:
                continue
        raise TokenError("Falscher Schlüssel oder beschädigt.")

    def _open_fernet(self, token: bytes) -> bytes:
        from cryptography.fernet import Fernet, InvalidToken, MultiFernet

        try:
            return bytes(MultiFernet([Fernet(k) for k in self._fernet_keys]).decrypt(token))
        except (InvalidToken, ValueError) as exc:
            raise TokenError("Falscher Schlüssel oder beschädigt.") from exc

    def needs_rewrite(self, token: bytes) -> bool:
        """Altes Format oder nicht mit dem aktuellen Schluessel -- neu schreiben lohnt."""
        token = bytes(token).strip()
        if not token.startswith(PREFIX.encode("ascii")):
            return True
        if len(self._aeads) == 1:
            return False
        from cryptography.exceptions import InvalidTag

        rest = token[len(PREFIX):]
        try:
            roh = base64.urlsafe_b64decode(rest + b"=" * (-len(rest) % 4))
            self._aeads[0].decrypt(roh[:NONCE_BYTES], roh[NONCE_BYTES:], self._aad)
        except (InvalidTag, binascii.Error, ValueError):
            return True
        return False

    # -- Text -------------------------------------------------------------------------------

    def encrypt(self, text: str) -> str:
        return self.seal(text.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        """Raises: TokenError (auch bei ungueltigem UTF-8)."""
        try:
            return self.unseal(str(token).encode("ascii")).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError) as exc:
            raise TokenError("Das Token ist beschädigt.") from exc

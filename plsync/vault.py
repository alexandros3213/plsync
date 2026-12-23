"""Encrypted credential store (Fernet: AES-128-CBC + HMAC-SHA256).

Ciphertexts live in the SQLite ``secrets`` table; the key does not. It is read
from a Docker secret (``/run/secrets/plsync_master_key``, created by
``scripts/init-dirs.sh`` outside the data folder), so a copy of ``data/``
alone (a backup, an archive) does not reveal any credential.

There is no OS keychain inside a headless container, so this is the closest
reliable equivalent. If the secret is missing, a key file is generated next
to the database instead; that still keeps credentials out of plain-text config
files, but anyone with the data folder can decrypt them. A warning is logged.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from plsync.sync.db import StateDB

log = logging.getLogger(__name__)

DEFAULT_SECRET_PATH = Path("/run/secrets/plsync_master_key")

# Credentials the UI knows about: name -> (service, field, label).
KNOWN_CREDENTIALS: dict[str, tuple[str, str, str]] = {
    "soulseek.username": ("soulseek", "username", "Soulseek username"),
    "soulseek.password": ("soulseek", "password", "Soulseek password"),
    "navidrome.username": ("navidrome", "username", "Navidrome admin username"),
    "navidrome.password": ("navidrome", "password", "Navidrome admin password"),
    "listenbrainz.username": ("listenbrainz", "username", "ListenBrainz username"),
    "listenbrainz.password": ("listenbrainz", "password", "ListenBrainz user token"),
    "lastfm.username": ("lastfm", "username", "Last.fm username"),
    "lastfm.password": ("lastfm", "password", "Last.fm API key"),
    "acoustid.password": ("acoustid", "password", "AcoustID API key"),
    "slskd.username": ("slskd", "username", "slskd address"),
    "slskd.password": ("slskd", "password", "slskd API key"),
    "slskd_web.username": ("slskd_web", "username", "slskd web username"),
    "slskd_web.password": ("slskd_web", "password", "slskd web password"),
}


class VaultError(RuntimeError):
    pass


def load_key(secret_path: Path | None, fallback_path: Path) -> tuple[bytes, str]:
    """Return (key, source). Creates the fallback key file on first use."""
    if secret_path and secret_path.is_file():
        key = secret_path.read_bytes().strip()
        source = "docker-secret"
    elif fallback_path.is_file():
        key = fallback_path.read_bytes().strip()
        source = "key-file"
    else:
        key = Fernet.generate_key()
        fallback_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(fallback_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(key)
        source = "key-file"
    try:
        Fernet(key)
    except (ValueError, TypeError) as exc:
        raise VaultError(f"master key from {source} is not a valid Fernet key") from exc
    if source == "key-file":
        log.warning(
            "credentials are encrypted with %s, which sits next to the database; "
            "run scripts/init-dirs.sh to create a Docker secret instead", fallback_path)
    return key, source


class Vault:
    def __init__(self, db: StateDB, key: bytes, source: str = "test") -> None:
        self._db = db
        self._fernet = Fernet(key)
        self.key_source = source

    def set(self, name: str, value: str) -> None:
        if not value:
            raise VaultError("empty value; use delete() to remove a credential")
        token = self._fernet.encrypt(value.encode("utf-8")).decode("ascii")
        self._db.set_secret_ciphertext(name, token)

    def get(self, name: str) -> str | None:
        token = self._db.secret_ciphertext(name)
        if token is None:
            return None
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise VaultError(
                f"cannot decrypt {name!r}: the master key changed; re-enter the credential"
            ) from exc

    def is_set(self, name: str) -> bool:
        return self._db.secret_ciphertext(name) is not None

    def delete(self, name: str) -> bool:
        return self._db.delete_secret(name)

    def status(self) -> dict[str, dict[str, object]]:
        """What the UI may see: which credentials are set, never their values."""
        stored = self._db.secret_names()
        return {
            name: {"service": svc, "field": fld, "label": label,
                   "set": name in stored, "updated_at": stored.get(name)}
            for name, (svc, fld, label) in KNOWN_CREDENTIALS.items()
        }

    def import_from_env(self, env: dict[str, str]) -> list[str]:
        """One-time migration of credentials that used to live in .env."""
        mapping = {
            "soulseek.username": "SOULSEEK_USERNAME", "soulseek.password": "SOULSEEK_PASSWORD",
            "navidrome.username": "NAVIDROME_USER", "navidrome.password": "NAVIDROME_PASSWORD",
        }
        imported = []
        for name, var in mapping.items():
            value = env.get(var, "")
            if value and not self.is_set(name):
                self.set(name, value)
                imported.append(var)
        if imported:
            log.warning("imported %s from the environment into the encrypted store; "
                        "you can now remove them from .env", ", ".join(imported))
        return imported

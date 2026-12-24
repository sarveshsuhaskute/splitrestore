"""Encrypts backups before they leave the engine (AES-256-GCM).

The name of the backup object is authenticated together with its content. A changed byte, a wrong key, or one backup
put in the place of another is therefore refused at restore time instead of being restored silently.
"""
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class BackupDamaged(RuntimeError):
    pass


class Vault:
    def __init__(self, hex_key):
        key = bytes.fromhex(hex_key)
        if len(key) != 32:
            raise ValueError("BACKUP_KEY must be 32 bytes. Run `make setup` to create it")
        self._aes = AESGCM(key)

    def seal(self, name: str, data: bytes) -> bytes:
        nonce = os.urandom(12)
        return nonce + self._aes.encrypt(nonce, data, name.encode())

    def open(self, name: str, sealed: bytes) -> bytes:
        try:
            return self._aes.decrypt(sealed[:12], sealed[12:], name.encode())
        except InvalidTag:
            raise BackupDamaged(f"Backup {name!r} was changed, replaced or encrypted with another key") from None

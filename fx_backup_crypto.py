"""Encrypted Firefox-account backup file (stage 7) -- byte-compatible with Android `FxBackupCrypto`.

Layout:  b"8VPNBK1" | salt (16) | iv (12) | AES-256-GCM(zip) + 16-byte tag
Key   :  PBKDF2-HMAC-SHA256(password as UTF-8, salt, 200_000 rounds, 32 bytes)
AAD   :  the magic bytes.   No Qt imports here (usable from tests/CLI).
"""
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC = b"8VPNBK1"
SALT_LEN = 16
IV_LEN = 12
TAG_LEN = 16
ROUNDS = 200_000
MIN_PASSWORD = 6          # same rule as Android (fx_backup_pass_rule)


def is_encrypted(b: bytes) -> bool:
    return len(b) > len(MAGIC) + SALT_LEN + IV_LEN + TAG_LEN and b[:len(MAGIC)] == MAGIC


def is_zip(b: bytes) -> bool:
    """A plain zip (the core's own backup) starts with 'PK'."""
    return len(b) > 4 and b[:2] == b"PK"


def _key(password: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ROUNDS)
    return kdf.derive(password.encode("utf-8"))


def encrypt(plain: bytes, password: str) -> bytes:
    salt, iv = os.urandom(SALT_LEN), os.urandom(IV_LEN)
    return MAGIC + salt + iv + AESGCM(_key(password, salt)).encrypt(iv, plain, MAGIC)


def decrypt(blob: bytes, password: str):
    """The zip inside, or None when the password is wrong or the file is damaged."""
    try:
        if not is_encrypted(blob):
            return None
        o = len(MAGIC)
        salt, iv, body = blob[o:o + SALT_LEN], blob[o + SALT_LEN:o + SALT_LEN + IV_LEN], blob[o + SALT_LEN + IV_LEN:]
        return AESGCM(_key(password, salt)).decrypt(iv, body, MAGIC)
    except (InvalidTag, ValueError):
        return None

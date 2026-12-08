"""Round-trip + format tests for fx_backup_crypto (no Qt). Run: python tools/test_fx_backup_crypto.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fx_backup_crypto as C

zip_like = b"PK\x03\x04" + os.urandom(5000)
for pw in ("secret1", "رمز‌فارسی۱۲۳", "p" * 200):
    blob = C.encrypt(zip_like, pw)
    assert C.is_encrypted(blob) and not C.is_zip(blob) and blob.startswith(b"8VPNBK1")
    assert len(blob) == 7 + 16 + 12 + len(zip_like) + 16          # header + body + GCM tag
    assert C.decrypt(blob, pw) == zip_like
    assert C.decrypt(blob, pw + "x") is None                       # wrong password
assert C.encrypt(zip_like, "secret1") != C.encrypt(zip_like, "secret1")   # random salt/iv
b = bytearray(C.encrypt(zip_like, "secret1")); b[-1] ^= 1
assert C.decrypt(bytes(b), "secret1") is None                      # tampered tag
b = bytearray(C.encrypt(zip_like, "secret1")); b[0] ^= 1
assert not C.is_encrypted(bytes(b)) and C.decrypt(bytes(b), "secret1") is None
assert C.decrypt(b"", "x") is None and C.decrypt(b"8VPNBK1short", "x") is None
assert C.is_zip(zip_like) and not C.is_zip(b"PK")
# known-answer: fixed salt/iv, key independently derived with hashlib (same as Java PBKDF2WithHmacSHA256)
import hashlib
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
salt, iv = bytes(range(16)), bytes(range(12))
k = hashlib.pbkdf2_hmac("sha256", "secret1".encode(), salt, 200_000, 32)
assert k == C._key("secret1", salt)
blob = C.MAGIC + salt + iv + AESGCM(k).encrypt(iv, b"hello", C.MAGIC)
assert C.decrypt(blob, "secret1") == b"hello"
print("fx_backup_crypto: OK")

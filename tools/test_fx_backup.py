"""Backup/restore logic with a fake core (no Qt, no processes). Run: python tools/test_fx_backup.py"""
import os, sys, datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fx_backup as B, fx_backup_crypto as C

ZIP = b"PK\x03\x04" + os.urandom(300)
class Core:
    def __init__(self, z=ZIP): self.z, self.imported = z, None
    def backup_export(self): return self.z
    def backup_import(self, z): self.imported = z; return type("D", (), dict(ok=True, added=2, updated=1, error=""))()

day = datetime.datetime(2027, 1, 31)
f = B.make_backup(Core(), "secret1", day)
assert f.ok and f.name == "8VPN-accounts-20270131.8vbk" and C.is_encrypted(f.data)
p = B.make_backup(Core(), "", day)
assert p.ok and p.name == "8VPN-accounts-20270131.zip" and p.data == ZIP
assert B.make_backup(Core(), "abc").error_key == "fx_backup_pass_rule"
assert B.make_backup(Core(None), "secret1").error_key == "fx_backup_failed"
class Boom(Core):
    def backup_export(self): raise RuntimeError("x")
assert B.make_backup(Boom(), "").error_key == "fx_backup_failed"
# restore flow
r = B.read_backup(f.data); assert r.status == "need_password" and not r.ready
assert B.read_backup(f.data, "nope").status == "wrong_password"
r = B.read_backup(f.data, "secret1"); assert r.status == "decrypted" and r.ready and r.zip == ZIP
r = B.read_backup(p.data); assert r.status == "plain" and r.zip == ZIP
assert B.read_backup(b"hello world, not a zip").status == "not_backup" and B.read_backup(b"").status == "not_backup"
assert B.read_backup(C.encrypt(b"not a zip at all", "secret1"), "secret1").status == "not_backup"
assert B.READ_ERROR_KEY["wrong_password"] == "fx_backup_wrong"
c = Core(); d = B.restore_backup(c, ZIP); assert d.ok and (d.added, d.updated) == (2, 1) and c.imported == ZIP
class Bad(Core):
    def backup_import(self, z): raise OSError("down")
assert not B.restore_backup(Bad(), ZIP).ok
# password rule
assert B.password_ok("", "") and B.password_ok("secret1", "secret1") and not B.password_ok("secret1", "secret2") and not B.password_ok("abc", "abc")
assert B.peek_error_key(type("P", (), dict(error="bad"))()) == "fx_backup_not_backup" and B.peek_error_key(type("P", (), dict(error=""))()) == "fx_acc_err_unreachable"
# portable zip: backslash entry names (Go on Windows) become '/', content and clean zips stay as they are
import io, zipfile
def mkzip(names):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n in names: z.writestr(n, b"data-" + n.encode())
    return b.getvalue()
bad = mkzip(["accounts\\a@b.json", "accounts\\c.json", "root.json"])
fixed = B.portable_zip(bad)
with zipfile.ZipFile(io.BytesIO(fixed)) as z:
    assert z.namelist() == ["accounts/a@b.json", "accounts/c.json", "root.json"]
    assert z.read("accounts/a@b.json") == b"data-accounts\\a@b.json"
good = mkzip(["accounts/a.json"]); assert B.portable_zip(good) == good and B.portable_zip(ZIP) == ZIP
assert B.make_backup(Core(bad), "").data == fixed
assert B.read_backup(bad).zip == fixed and B.read_backup(B.make_backup(Core(bad), "secret1").data, "secret1").zip == fixed
print("fx_backup: OK")

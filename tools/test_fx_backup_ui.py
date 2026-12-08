"""Offscreen test of FxBackupCard: backup -> encrypted file -> restore (wrong then right password), plain zip, junk file,
and that a second card on the same bridge ignores results it did not ask for. Fake core, patched dialogs."""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PyQt6.QtWidgets import QApplication, QFileDialog, QWidget
import core, i18n, fx_backup_crypto as bc
import fx_signin_ui as su, fx_backup_ui as ui

app = QApplication([])
ZIP = b"PK\x03\x04" + b"fake-zip-body" * 20


class Fake:
    def __init__(self): self.imported, self.inspected = [], []
    def backup_export(self): return ZIP
    def backup_inspect(self, z): self.inspected.append(z); return core.FxBackupPeek(True, [core.FxBackupAccount("a@x.com", True, False)])
    def backup_import(self, z): self.imported.append(z); return core.FxBackupDone(True, 1, 0)
    def account_list(self): return [], 95.0
    def __getattr__(self, n): return lambda *a, **k: core.FxOp(True)


def pump(cond, t=4.0):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        if cond(): return True
        time.sleep(0.02)
    return False


tmp = tempfile.mkdtemp()
for lang in ("en", "fa"):
    core.S.d["language"] = lang
    T = i18n.T[lang]
    fake = Fake()
    br = su.FxBridge()
    svc = br.service(runner=lambda f: f(fake), poll=0.05, timeout=5)
    host = QWidget(); host.show()
    card, other = ui.FxBackupCard(br, svc), ui.FxBackupCard(br, svc)
    card.setParent(host); other.setParent(host); card.show(); other.show()
    saved = os.path.join(tmp, f"out-{lang}.8vbk")
    seen = {"save": 0, "open": 0, "pw": []}

    def fake_save(parent, title, name, flt):
        seen["save"] += 1; seen["name"] = name; return saved, ""
    QFileDialog.getSaveFileName = staticmethod(fake_save)

    # --- backup with a password (mismatch first -> rule error, then ok)
    def pw_exec(self):
        if self.repeat:
            self.p1.setText("secret1"); self.p2.setText("nope"); self.submit()
            assert self.err.isVisibleTo(self) or self.err.text() == T["fx_backup_pass_rule"]
            self.p2.setText("secret1"); self.submit()
        else:
            pw = seen["pw"].pop(0); self.p1.setText(pw); self.submit()
    ui.FxPasswordSheet.exec = pw_exec
    card.start_backup()
    assert pump(lambda: seen["save"] == 1), "save dialog"
    assert pump(lambda: os.path.exists(saved) and card.msg.isVisibleTo(host))
    blob = open(saved, "rb").read()
    assert bc.is_encrypted(blob) and bc.decrypt(blob, "secret1") == ZIP and saved.endswith(".8vbk") and seen["name"].endswith(".8vbk")
    assert card.msg.text() == T["fx_backup_saved"]
    assert not other.msg.isVisibleTo(host), "other card must ignore the result"

    # --- restore: wrong password, then right one; confirm sheet restores
    def rest_exec(self): self.findChildren(ui.QPushButton)[-1].click()
    ui.FxRestoreSheet.exec = rest_exec
    QFileDialog.getOpenFileName = staticmethod(lambda *a: (saved, ""))
    seen["pw"] = ["wrongpw", "secret1"]
    card.start_restore()
    assert pump(lambda: fake.imported), "import"
    assert fake.imported == [ZIP] and fake.inspected == [ZIP] and not seen["pw"]
    assert pump(lambda: card.msg.text() == T["fx_backup_imported"].format(added=1, updated=0)), card.msg.text()
    assert not other.msg.isVisibleTo(host) and other._pending == set()

    # --- plain zip restores without asking a password
    plain = os.path.join(tmp, "p.zip"); open(plain, "wb").write(ZIP)
    QFileDialog.getOpenFileName = staticmethod(lambda *a: (plain, ""))
    seen["pw"] = []
    fake.imported.clear(); card.start_restore()
    assert pump(lambda: fake.imported) and fake.imported == [ZIP]
    assert pump(lambda: not card._pending), "restore result delivered"   # the 'imported' message is async; let it land first
    card.msg.setText("")

    # --- junk file -> not-a-backup message, nothing imported
    junk = os.path.join(tmp, "j.bin"); open(junk, "wb").write(b"hello world, not a backup at all")
    QFileDialog.getOpenFileName = staticmethod(lambda *a: (junk, ""))
    fake.imported.clear(); card.start_restore(); app.processEvents()
    assert card.msg.text() == T["fx_backup_not_backup"] and not fake.imported, (lang, card.msg.text(), T["fx_backup_not_backup"], fake.imported)

    # --- cancelled dialogs do nothing
    QFileDialog.getOpenFileName = staticmethod(lambda *a: ("", "")); card.start_restore()
print("ALL OK")
sys.stdout.flush()
os._exit(0)   # skip interpreter teardown: Qt widgets + worker threads occasionally segfault at exit (after all asserts passed)

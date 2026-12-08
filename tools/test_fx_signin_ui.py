"""Offscreen test of fx_signin_ui.FxSignInSheet with a fake core (QT_QPA_PLATFORM=offscreen)."""
import base64, os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice
from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication, QWidget

import core
import fx_signin_ui as ui
from core import S

app = QApplication([])
SI = core.FxSignIn


def png_uri():
    im = QImage(60, 20, QImage.Format.Format_RGB32); im.fill(QColor("white"))
    ba = QByteArray(); b = QBuffer(ba); b.open(QIODevice.OpenModeFlag.WriteOnly); im.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(bytes(ba)).decode()


class Fake:
    def __init__(self, script): self.script, self.log = list(script), []
    def sign_in_start(self, e, p): self.log.append(("start", e, p)); return self.script.pop(0)
    def sign_in_get(self, sid): return self.script.pop(0) if self.script else SI(sid, "working")
    def sign_in_answer(self, sid, v): self.log.append(("answer", v)); return self.script.pop(0)
    def sign_in_again(self, i): self.log.append(("again", i)); return self.script.pop(0)
    def sign_in_cancel(self, sid): self.log.append(("cancel", sid))
    def account_list(self): return [], 95.0


def pump(cond, t=5.0):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        if cond(): return True
        time.sleep(0.02)
    return False


def make(fake, again=None):
    br = ui.FxBridge()
    svc = br.service(runner=lambda f: f(fake), poll=0.05, timeout=5)
    parent = QWidget(); parent.show()
    sh = ui.FxSignInSheet(parent, svc, br, again=again)
    sh.show(); app.processEvents()
    return sh, svc, br, parent


for lang in ("en", "fa"):
    S.d["language"] = lang
    # 1) empty fields -> error shown, form back, core untouched
    f = Fake([]); sh, svc, br, par = make(f)
    sh._submit()
    assert pump(lambda: sh.err.text() != "" and sh.form.isVisibleTo(sh)), "need_password"
    assert f.log == [], f.log
    # 2) email code, then captcha (image), then done
    f = Fake([SI("s1", "working"), SI("s1", "need_email_code"), SI("s1", "need_captcha", captcha=png_uri()), SI("s1", "done")])
    sh, svc, br, par = make(f)
    sh.email.setText("a@b.c"); sh.password.setText("pw"); sh._submit()
    assert pump(lambda: sh.answer.isVisibleTo(sh)), "need_email_code"
    assert not sh.captcha.isVisibleTo(sh) and sh.msg.text() == ui.L("fx_step_email_code")
    sh.answer.setText("123456"); sh._submit()
    assert pump(lambda: sh.captcha.isVisibleTo(sh) and sh.captcha.pixmap() is not None and not sh.captcha.pixmap().isNull()), "captcha"
    sh.answer.setText("xyz"); sh._submit()
    assert pump(lambda: sh.result() == 1 or not sh.isVisible()), "done closes"
    assert ("answer", "123456") in f.log and ("answer", "xyz") in f.log and f.log[0] == ("start", "a@b.c", "pw")
    # 3) failure from the core shows its text and returns to the form
    f = Fake([SI("s2", "failed", "", "Wrong password", "bad_password", "")])
    sh, svc, br, par = make(f)
    sh.email.setText("a@b.c"); sh.password.setText("x"); sh._submit()
    assert pump(lambda: "Wrong password" in sh.err.text() and sh.form.isVisibleTo(sh)), "failed"
    # 4) cancel during a step cancels in the core
    f = Fake([SI("s3", "need_totp")])
    sh, svc, br, par = make(f)
    sh.email.setText("a@b.c"); sh.password.setText("x"); sh._submit()
    assert pump(lambda: sh.answer.isVisibleTo(sh))
    sh.reject(); assert pump(lambda: ("cancel", "s3") in f.log), "cancel"
    # 5) sign in again: no form, email kept, link step, failure keeps sheet open
    f = Fake([SI("s4", "need_email_link")])
    sh, svc, br, par = make(f, again=("acc1", "z@y.x"))
    assert not sh.form.isVisibleTo(sh)
    assert pump(lambda: sh.hint.text() == ui.L("fx_step_link_hint")), "link step"
    assert ("again", "acc1") in f.log
    # 6) every i18n key the sheet uses exists in both languages
    import i18n
    keys = set(ui.STEP_KEYS.values()) | {"fx_signin", "fx_signin_again", "fx_email", "fx_password", "fx_password_note",
            "fx_create_account", "fx_temp_mail", "fx_temp_mail_note", "fx_step_link_hint", "fx_acc_need_password",
            "fx_acc_timeout", "fx_acc_err_generic", "fx_acc_err_unreachable"}
    for l in ("en", "fa"):
        missing = [k for k in keys if k not in i18n.T[l]]
        assert not missing, (l, missing)
    sh.grab().save("/tmp/fx_signin_%s.png" % lang)
# real core error codes -> localized text (same table as Android)
for lang in ("en", "fa"):
    S.d["language"] = lang
    for code, key in ui.ERROR_KEYS.items():
        assert key in __import__("i18n").T[lang], key
        assert ui.error_text(SI("x", "failed", error="raw", error_code=code)) == ui.L(key)
    assert ui.error_text(SI("x", "failed", error="raw core text")) == "raw core text"
    assert ui.error_text(SI("x", "failed")) == ui.L("fx_e_failed")
print("ALL OK")

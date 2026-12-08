"""Firefox account sign-in dialog (stage 4, part 2). No browser: direct email/password through the core's /signin.

Usage (the accounts page owns the service):
    bridge = FxBridge(); svc = bridge.service()            # signals hop to the UI thread
    sheet = FxSignInSheet(parent, svc, bridge)              # new account
    sheet = FxSignInSheet(parent, svc, bridge, again=(account_id, email))   # sign in again
    sheet.exec()
The sheet closes itself on "done" (accepted). Cancel/close asks the service to cancel the running sign-in.
"""
import base64

from PyQt6.QtCore import QObject, QUrl, Qt, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

import fx_accounts
from ui_kit import L, Sheet

ACCOUNTS_URL = "https://accounts.firefox.com"
TEMP_MAIL_URL = "https://boomlify.com/"
STEP_KEYS = {"need_email_code": "fx_step_email_code", "need_totp": "fx_step_totp",
             "need_unblock_code": "fx_step_unblock", "need_captcha": "fx_step_captcha",
             "need_email_link": "fx_step_link", "working": "fx_step_working"}
CODE_STEPS = ("need_email_code", "need_totp", "need_unblock_code", "need_captcha")


class FxBridge(QObject):
    """Turns the service's emit(name, *args) (any thread) into Qt signals (delivered on the UI thread)."""
    busy = pyqtSignal(bool)
    accounts = pyqtSignal(object, float)
    summary = pyqtSignal(object)
    sign_in = pyqtSignal(object, str)
    op = pyqtSignal(str, object)
    unreachable = pyqtSignal()
    result = pyqtSignal(str, object)     # svc.call_async(tag, block)
    _any = pyqtSignal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._any.connect(self._dispatch, Qt.ConnectionType.QueuedConnection)

    def emit(self, name, *args):
        self._any.emit(name, args)  # queued: safe from worker threads

    def _dispatch(self, name, args):
        sig = getattr(self, name, None)
        if sig is not None:
            sig.emit(*args)

    def service(self, runner=None, **kw):
        return fx_accounts.FxAccountsService(self.emit, runner=runner, **kw)


# error_code -> i18n key (ours: need_password/timeout; the core's: same table as Android fxErrorText)
ERROR_KEYS = {"need_password": "fx_acc_need_password", "timeout": "fx_acc_timeout",
              "no_account": "fx_e_no_account", "wrong_password": "fx_e_wrong_password", "no_password": "fx_e_no_password",
              "too_many_attempts": "fx_e_too_many", "too_many_codes": "fx_e_too_many",
              "unblock_code_rejected": "fx_e_wrong_code", "wrong_code": "fx_e_wrong_code", "wrong_totp": "fx_e_wrong_code",
              "timed_out": "fx_e_timed_out", "network": "fx_e_network", "blocked": "fx_e_blocked", "token_blocked": "fx_e_blocked"}


def error_text(st) -> str:
    """User-facing text of a failed sign-in (our own codes first, then the core's message)."""
    if st is None:
        return ""
    key = ERROR_KEYS.get(st.error_code)
    if key:
        return L(key)
    return st.error or st.message or L("fx_e_failed")


def _lab(text, name=None, wrap=True):
    t = QLabel(text)
    if name:
        t.setObjectName(name)
    t.setWordWrap(wrap)
    return t


def _link(text, url):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
    return b


class FxSignInSheet(Sheet):
    def __init__(self, parent, service, bridge, again=None):
        super().__init__(parent, L("fx_signin_again" if again else "fx_signin"), 400)
        self.svc, self.again = service, again
        self.st = None
        self._connect = []
        for sig, fn in ((bridge.sign_in, self._on_sign_in), (bridge.unreachable, self._on_unreachable)):
            sig.connect(fn)
            self._connect.append((sig, fn))

        self.msg = _lab("", "sub")
        self.err = _lab("", "err")
        self.v.addWidget(self.msg)
        self.v.addWidget(self.err)

        self.form = QWidget()
        fv = QVBoxLayout(self.form)
        fv.setContentsMargins(0, 0, 0, 0)
        fv.setSpacing(10)
        self.email = QLineEdit()
        self.email.setPlaceholderText(L("fx_email") + " · name@example.com")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText(L("fx_password"))
        fv.addWidget(self.email)
        fv.addWidget(self.password)
        fv.addWidget(_lab(L("fx_password_note"), "hint"))
        fv.addWidget(_link(L("fx_create_account") + " (accounts.firefox.com)", ACCOUNTS_URL))
        fv.addWidget(_link(L("fx_temp_mail") + " (boomlify.com)", TEMP_MAIL_URL))
        fv.addWidget(_lab(L("fx_temp_mail_note"), "hint"))
        self.v.addWidget(self.form)

        self.captcha = QLabel()
        self.captcha.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.captcha.hide()
        self.v.addWidget(self.captcha)
        self.answer = QLineEdit()
        self.answer.hide()
        self.v.addWidget(self.answer)
        self.hint = _lab("", "hint")
        self.v.addWidget(self.hint)

        row = QHBoxLayout()
        row.addStretch()
        self.cancel_b = QPushButton(L("cancel"))
        self.cancel_b.setObjectName("link")
        self.cancel_b.clicked.connect(self.reject)
        self.go = QPushButton(L("fx_signin"))
        self.go.setObjectName("link")
        self.go.clicked.connect(self._submit)
        row.addWidget(self.cancel_b)
        row.addWidget(self.go)
        self.v.addLayout(row)
        for w in (self.email, self.password, self.answer):
            w.returnPressed.connect(self._submit)

        if again:
            self.email.setText(again[1])
            self._show_working()
            self.svc.sign_in_again(again[0])
        else:
            self._show_form()

    # ------------------------------------------------------------ views
    def _show_form(self, error=""):
        self.st = None
        self.form.show()
        self.captcha.hide()
        self.answer.hide()
        self.hint.setText("")
        self.msg.setText("")
        self.err.setText(error)
        self.go.setText(L("fx_signin"))
        self.go.setEnabled(True)
        self.email.setEnabled(True)
        self.password.setEnabled(True)
        self.email.setFocus()

    def _show_working(self):
        self.form.hide()
        self.captcha.hide()
        self.answer.hide()
        self.hint.setText("")
        self.err.setText("")
        self.msg.setText(L("fx_step_working"))
        self.go.setEnabled(False)

    def _show_step(self, st):
        self.form.hide()
        self.err.setText(error_text(st) if st.error or st.error_code else "")
        self.msg.setText(L(STEP_KEYS[st.step]) if st.step in STEP_KEYS else (st.message or L("fx_step_working")))
        self.hint.setText(L("fx_step_link_hint") if st.step == "need_email_link" else "")
        ask = st.step in CODE_STEPS or (st.waits_for_person and st.step not in STEP_KEYS)
        self.answer.setVisible(ask)
        self.answer.clear()
        self.go.setEnabled(ask)
        self.go.setText(L("confirm"))
        pm = self._captcha_pixmap(st) if st.step == "need_captcha" else None
        self.captcha.setVisible(pm is not None)
        if pm is not None:
            self.captcha.setPixmap(pm)
        if ask:
            self.answer.setFocus()

    @staticmethod
    def _captcha_pixmap(st):
        if not st.captcha.startswith("data:image") or "base64," not in st.captcha:
            return None
        try:
            pm = QPixmap()
            if pm.loadFromData(base64.b64decode(st.captcha.split("base64,", 1)[1])):
                return pm
        except Exception:
            pass
        return None

    # ------------------------------------------------------------ events
    def _submit(self):
        if not self.go.isEnabled():
            return
        if self.st is None:
            self.svc.start_sign_in(self.email.text(), self.password.text())
            self._show_working()
        elif self.answer.isVisible() and self.answer.text().strip():
            self.svc.answer(self.answer.text().strip())
            self._show_working()

    def _on_sign_in(self, st, mode):
        if st is None:
            return
        self.st = st
        if st.step == "done":
            self.accept()
        elif st.step == "failed":
            if self.again:  # nothing to retype: show the error and let the person close the sheet
                self._show_working()
                self.msg.setText("")
                self.err.setText(error_text(st))
                self.cancel_b.setText(L("confirm"))
            else:
                self._show_form(error_text(st))
        elif st.step == "cancelled":
            self.reject()
        elif st.waits_for_person:
            self._show_step(st)
        else:
            self._show_working()

    def _on_unreachable(self):
        self._show_form(L("fx_acc_err_unreachable"))

    def reject(self):
        if self.st is None or not self.st.finished:
            self.svc.cancel_sign_in()
        self._disconnect()
        super().reject()

    def accept(self):
        self._disconnect()
        super().accept()

    def _disconnect(self):
        for sig, fn in self._connect:
            try:
                sig.disconnect(fn)
            except Exception:
                pass
        self._connect = []

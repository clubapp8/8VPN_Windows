"""Backup / restore card for the Firefox accounts page (stage 7). Logic lives in fx_backup.py.

    FxBackupCard(bridge, svc)        # Card: [Back up accounts] [Restore from a backup]; FxAccountsPage adds it
"""
import os

from PyQt6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

import fx_backup
from ui_kit import Card, L, SectionTitle, Sheet


def _lab(text, name="sub"):
    t = QLabel(text)
    t.setObjectName(name)
    t.setWordWrap(True)
    return t


def _flat(text, fn):
    b = QPushButton(text)
    b.setObjectName("link")
    b.clicked.connect(fn)
    return b


def _pw(placeholder):
    e = QLineEdit()
    e.setEchoMode(QLineEdit.EchoMode.Password)
    e.setPlaceholderText(placeholder)
    return e


class FxPasswordSheet(Sheet):
    """Asks a password (twice when repeat=True, for a new backup). on_ok(password) runs only when valid."""

    def __init__(self, parent, title, text, on_ok, repeat=False):
        super().__init__(parent, title)
        self.on_ok, self.repeat = on_ok, repeat
        self.v.addWidget(_lab(text))
        self.p1 = _pw(L("fx_password"))
        self.v.addWidget(self.p1)
        self.p2 = None
        if repeat:
            self.p2 = _pw(L("fx_backup_pass2"))
            self.v.addWidget(self.p2)
        self.err = _lab("", "err")
        self.err.hide()
        self.v.addWidget(self.err)
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(_flat(L("cancel"), self.reject))
        h.addWidget(_flat(L("confirm"), self.submit))
        self.v.addLayout(h)

    def submit(self):
        pw = self.p1.text()
        if self.repeat and not fx_backup.password_ok(pw, self.p2.text()):
            self.err.setText(L("fx_backup_pass_rule"))
            self.err.show()
            return
        if not self.repeat and not pw:
            return
        self.accept()
        self.on_ok(pw)


class FxRestoreSheet(Sheet):
    """Lists the accounts a backup holds and asks to restore them."""

    def __init__(self, parent, peek, on_ok):
        super().__init__(parent, L("fx_backup_import_title"), 400)
        self.v.addWidget(_lab(L("fx_backup_import_text", n=len(peek.accounts))))
        for a in peek.accounts:
            self.v.addWidget(_lab(f"{a.email} · " + (L("fx_backup_update") if a.exists else L("fx_backup_new")), "stitle"))
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(_flat(L("cancel"), self.reject))
        h.addWidget(_flat(L("fx_backup_import_confirm"), lambda: (self.accept(), on_ok())))
        self.v.addLayout(h)


class FxBackupCard(Card):
    def __init__(self, bridge, svc):
        super().__init__("card")
        self.bridge, self.svc = bridge, svc
        self._zip = None
        self._blob = None            # encrypted/plain file being restored (kept until the flow ends)
        self._pending = set()        # result tags THIS card asked for (the bridge is shared by every card)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        v.addWidget(SectionTitle(L("fx_backup_title")))
        v.addWidget(_lab(L("fx_backup_note")))
        row = QHBoxLayout()
        row.addWidget(_flat(L("fx_backup_save"), self.start_backup))
        row.addWidget(_flat(L("fx_backup_restore"), self.start_restore))
        row.addStretch()
        v.addLayout(row)
        self.msg = _lab("")
        self.msg.hide()
        v.addWidget(self.msg)
        bridge.result.connect(self._on_result)

    def _call(self, tag, block):
        self._pending.add(tag)
        self.svc.call_async(tag, block)

    def say(self, key_or_text, is_key=True):
        self.msg.setText(L(key_or_text) if is_key else key_or_text)
        self.msg.show()

    # ------------------------------------------------------------ backup
    def start_backup(self):
        FxPasswordSheet(self.window(), L("fx_backup_pass_title"), L("fx_backup_pass_rule") + "\n" + L("fx_backup_nopass_warn"),
                        self._do_backup, repeat=True).exec()

    def _do_backup(self, password):
        self._call("backup_make", lambda c: fx_backup.make_backup(c, password))

    # ------------------------------------------------------------ restore
    def start_restore(self):
        path, _ = QFileDialog.getOpenFileName(self.window(), L("fx_backup_restore"), "", "8VPN backup (*.8vbk *.zip)")
        if not path:
            return
        try:
            with open(path, "rb") as f:
                self._blob = f.read()
        except OSError:
            return self.say("fx_backup_read_failed")
        self._read(None)

    def _read(self, password):
        r = fx_backup.read_backup(self._blob, password)
        if r.status in ("need_password", "wrong_password"):
            # wrong password: ask again right away (Cancel ends the flow) instead of making the user pick the file again
            text = L("fx_backup_locked_text")
            if r.status == "wrong_password":
                text = L("fx_backup_wrong") + "\n" + text
            return FxPasswordSheet(self.window(), L("fx_backup_locked_title"), text, self._read).exec()
        if not r.ready:
            return self.say(fx_backup.READ_ERROR_KEY.get(r.status, "fx_backup_not_backup"))
        self._zip = r.zip
        self._call("backup_peek", lambda c: c.backup_inspect(r.zip))

    def _on_result(self, tag, value):
        if tag not in self._pending:      # another card's request (or a stale sheet): not ours
            return
        self._pending.discard(tag)
        if tag == "backup_make":
            if not value.ok:
                return self.say(value.error_key or "fx_backup_failed")
            path, _ = QFileDialog.getSaveFileName(self.window(), L("fx_backup_save"), value.name, "8VPN backup (*.8vbk *.zip)")
            if not path:
                return
            try:
                with open(path, "wb") as f:
                    f.write(value.data)
                self.say("fx_backup_saved")
            except OSError:
                self.say("fx_backup_failed")
        elif tag == "backup_peek":
            if not value.ok:
                return self.say(fx_backup.peek_error_key(value))
            FxRestoreSheet(self.window(), value,
                           lambda: self._call("backup_done", lambda c: fx_backup.restore_backup(c, self._zip))).exec()
        elif tag == "backup_done":
            if not value.ok:
                return self.say(value.error or L("fx_backup_failed"), is_key=False)
            self.say(L("fx_backup_imported", added=value.added, updated=value.updated), is_key=False)
            self._blob = self._zip = None
            self.svc.refresh()

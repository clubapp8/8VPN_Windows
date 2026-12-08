"""Firefox accounts page (stage 4, part 3): account list + switch threshold + add / sign in again / remove.

    bridge = FxBridge(); svc = bridge.service()
    page = FxAccountsPage(bridge, svc)         # embeddable QWidget (stage 5 puts it in the settings area)
    FxAccountsSheet(parent, bridge, svc).exec()  # or as a dialog
The page does svc.refresh() on creation; the owner keeps the bridge/service alive.
"""
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget

import fx_usage
from fx_backup_ui import FxBackupCard
from fx_signin_ui import FxSignInSheet
from fx_usage_ui import FxUsageCard
from ui_kit import Card, IconButton, L, Sheet, Switch


def _lab(text, name=None):
    t = QLabel(text)
    if name:
        t.setObjectName(name)
    t.setWordWrap(True)
    return t


def _flat(text, fn):
    b = QPushButton(text)
    b.setObjectName("link")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(fn)
    return b


class FxConfirmSheet(Sheet):
    """Own confirm dialog (main.py's ConfirmSheet cannot be imported from here)."""

    def __init__(self, parent, title, text, ok_text, on_ok):
        super().__init__(parent, title)
        self.v.addWidget(_lab(text, "sub"))
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(_flat(L("cancel"), self.reject))
        h.addWidget(_flat(ok_text, lambda: (on_ok(), self.accept())))
        self.v.addLayout(h)


class FxAccountRow(Card):
    def __init__(self, a, first, last, page):
        super().__init__("card")
        self.acc = a
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        top = QHBoxLayout()
        name = QLabel(a.email or a.id)
        name.setStyleSheet("font-weight:600;")
        top.addWidget(name, 1)
        self.enabled = Switch(a.enabled)
        self.enabled.toggled.connect(lambda on: page.svc.set_enabled(a.id, on))
        self.enabled.setToolTip(L("fx_account_on") if a.enabled else L("fx_account_off"))
        self.enabled.toggled.connect(lambda on: self.enabled.setToolTip(L("fx_account_on") if on else L("fx_account_off")))
        top.addWidget(self.enabled)
        v.addLayout(top)
        status = []
        if a.active:
            status.append(L("fx_acc_active"))
        if a.needs_sign_in:
            status.append(L("fx_err_sign_in"))
        q = a.quota_text()
        if q == "Unlimited":
            q = L("fx_acc_unlimited")
        # numbers/dates stay left-to-right inside a right-to-left line (isolate, else "20.0 GB / 50 GB" gets scrambled)
        status.append(q and "\u2066" + q + "\u2069" or L("fx_quota_unknown"))
        v.addWidget(_lab(" · ".join(status), "sub"))
        usage = getattr(page, "usage", None)
        if usage is not None and not a.needs_sign_in and not a.unlimited:
            today = usage.daily(a.id, 1)[-1].bytes
            v.addWidget(_lab(L("fx_account_today", size=fx_usage.size(today)), "sub"))
        row = QHBoxLayout()
        row.setSpacing(6)
        self.up = IconButton("up", 34, 1.8)
        self.down = IconButton("down", 34, 1.8)
        self.up.setEnabled(not first)
        self.down.setEnabled(not last)
        self.up.clicked.connect(lambda: page.svc.move(a.id, -1))
        self.down.clicked.connect(lambda: page.svc.move(a.id, +1))
        self.refresh_b = IconButton("refresh", 34, 1.8)
        self.refresh_b.clicked.connect(lambda: page.svc.refresh_account(a.id))
        self.remove_b = IconButton("trash", 34, 1.8)
        self.remove_b.clicked.connect(lambda: page.confirm_remove(a))
        for b in (self.up, self.down, self.refresh_b, self.remove_b):
            row.addWidget(b)
        row.addStretch()
        self.again_b = self.use_b = None
        if a.needs_sign_in:
            self.again_b = _flat(L("fx_signin_again"), lambda: page.sign_in_again(a))
            row.addWidget(self.again_b)
        elif a.enabled and not a.active:
            self.use_b = _flat(L("fx_acc_use_now"), lambda: page.svc.activate(a.id))
            row.addWidget(self.use_b)
        v.addLayout(row)


class FxAccountsPage(QWidget):
    def __init__(self, bridge, service, parent=None, usage=None):
        super().__init__(parent)
        self.bridge, self.svc, self.usage = bridge, service, usage   # usage: fx_usage.FxUsage or None (no chart)
        self.rows, self._accs, self.usage_card = [], [], None
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        self.v.setSpacing(10)
        self.err = _lab("", "err")
        self.err.hide()
        self.v.addWidget(self.err)
        self.list_box = QVBoxLayout()
        self.list_box.setSpacing(8)
        self.v.addLayout(self.list_box)
        self.empty = _lab(L("fx_acc_empty"), "hint")
        self.v.addWidget(self.empty)
        self.noacc_title = _lab(L("fx_noacc_title"), "sub")
        self.v.addWidget(self.noacc_title)
        self.noacc = _lab(L("fx_noacc_text"), "hint")   # how to get a Firefox account
        self.v.addWidget(self.noacc)
        self.add_b = _flat(L("fx_acc_add"), self.add_account)
        self.v.addWidget(self.add_b)
        # switch threshold (applied when the slider is released, like a "commit")
        self.v.addWidget(_lab(L("fx_acc_threshold_title"), "sub"))
        th = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(1, 100)
        self.slider.setValue(int(round(service.threshold or 95)))
        self.pct = QLabel()
        self.slider.valueChanged.connect(self._pct)
        self.slider.sliderReleased.connect(self.commit_threshold)
        # keyboard / wheel / page steps do not release a mouse grab: commit after a short pause
        self._commit_timer = QTimer(self)
        self._commit_timer.setSingleShot(True)
        self._commit_timer.setInterval(600)
        self._commit_timer.timeout.connect(self.commit_threshold)
        self.slider.actionTriggered.connect(lambda _a: None if self.slider.isSliderDown() else self._commit_timer.start())
        th.addWidget(self.slider, 1)
        th.addWidget(self.pct)
        self.v.addLayout(th)
        self.v.addWidget(_lab(L("fx_acc_threshold_hint"), "hint"))
        self.note = _lab(L("fx_multi_note"), "hint")
        self.v.addWidget(self.note)
        self._pct(self.slider.value())
        self.backup_card = FxBackupCard(bridge, service)
        self.v.addWidget(self.backup_card)
        if usage is not None:
            self.usage_card = FxUsageCard(usage, accounts=lambda: self._accs)
            self.v.addWidget(self.usage_card)
        bridge.accounts.connect(self.set_accounts)
        bridge.op.connect(self._on_op)
        bridge.unreachable.connect(lambda: self._error(L("fx_acc_err_unreachable")))
        if service.accounts is not None:
            self.set_accounts(service.accounts, service.threshold)
        else:
            self.svc.refresh()

    def commit_threshold(self):
        self._commit_timer.stop()
        self.svc.set_threshold(self.slider.value())

    def _pct(self, n):
        self.pct.setText(f"{n}%")

    def _error(self, text):
        self.err.setText(text)
        self.err.setVisible(bool(text))

    def _on_op(self, name, op):
        self._error("" if op else (getattr(op, "error", "") or L("fx_acc_err_generic")))

    def set_accounts(self, accs, threshold):
        self._error("")
        accs = list(accs or [])
        self._accs = accs
        for r in self.rows:
            self.list_box.removeWidget(r)
            r.deleteLater()
        self.rows = []
        for i, a in enumerate(accs):
            r = FxAccountRow(a, i == 0, i == len(accs) - 1, self)
            self.rows.append(r)
            self.list_box.addWidget(r)
        self.empty.setVisible(not accs)
        self.noacc.setVisible(not accs)
        self.noacc_title.setVisible(not accs)
        self.note.setText(L("fx_multi_note" if len(accs) > 1 else "fx_one_account_note"))
        self.note.setVisible(bool(accs))
        if self.usage_card is not None:
            self.usage_card.refresh()
        if not self.slider.isSliderDown():
            self.slider.setValue(int(round(threshold or 95)))

    def add_account(self):
        FxSignInSheet(self.window(), self.svc, self.bridge).exec()

    def sign_in_again(self, a):
        FxSignInSheet(self.window(), self.svc, self.bridge, again=(a.id, a.email)).exec()

    def confirm_remove(self, a):
        FxConfirmSheet(self.window(), L("fx_acc_remove"), L("fx_acc_remove_text", email=a.email or a.id),
                       L("fx_acc_remove"), lambda: self.svc.remove(a.id)).exec()


class FxAccountsSheet(Sheet):
    def __init__(self, parent, bridge, service, usage=None):
        super().__init__(parent, L("fx_acc_title"), 440)
        self.page = FxAccountsPage(bridge, service, usage=usage)
        # backup + usage cards make the page tall: scroll it instead of growing past the screen
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.scroll.setWidget(self.page)
        self.v.addWidget(self.scroll, 1)
        scr = QApplication.primaryScreen()
        avail = scr.availableGeometry().height() if scr else 800
        self.setMaximumHeight(max(420, int(avail * 0.9)))
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(_flat(L("confirm"), self.accept))
        self.v.addLayout(h)

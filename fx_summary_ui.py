"""Firefox quota summary pieces for the home page and the tray (stage 4, part 4). Stage 5 places them.

    chip = FxSummaryChip()                       # put it anywhere; hidden until there is something to show
    bridge.summary.connect(chip.set_summary)     # bridge: fx_signin_ui.FxBridge
    poller = FxPoller(svc, enabled=lambda: S.route in ("firefox", "aether_firefox"))
    poller.start()                               # asks the service to reload every 30 s (skips while busy)
    tray.setToolTip(tray_tooltip("8VPN", summary))
"""
from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

from ui_kit import Icon, L

POLL_MS = 30_000  # same as Android pollFxQuota


def tray_tooltip(base: str, summary) -> str:
    """'8VPN\\nuser@x.com · 12.3 GB / 50.0 GB · 2026-01-31' (just base when there is nothing to add)."""
    extra = summary.tooltip() if summary is not None else ""
    return f"{base}\n{extra}" if extra else base


class FxSummaryChip(QWidget):
    """One line: icon, active account email and the data left. Hidden when no account exists."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.summary = None
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        self.icon = Icon("globe", 16, "sub")
        self.email = QLabel()
        self.email.setObjectName("stitle")
        self.quota = QLabel()
        self.quota.setObjectName("hint")
        h.addWidget(self.icon)
        h.addWidget(self.email)
        h.addWidget(self.quota)
        h.addStretch(1)
        self.hide()

    def set_summary(self, sm):
        """sm: fx_accounts.FxSummary (or None)."""
        self.summary = sm
        if sm is None or not sm.has_accounts:
            self.hide()
            return
        self.email.setText(sm.email)
        self.quota.setText(sm.quota or L("fx_quota_unknown"))
        self.setToolTip(sm.tooltip())
        self.show()


class FxPoller(QObject):
    """Reloads the account list/quota every 30 s while enabled() is true and no other job is running."""

    def __init__(self, service, enabled=lambda: True, interval_ms=POLL_MS, parent=None):
        super().__init__(parent)
        self.svc, self.enabled = service, enabled
        self.timer = QTimer(self)
        self.timer.setInterval(interval_ms)
        self.timer.timeout.connect(self.tick)

    def start(self, now=True):
        self.timer.start()
        if now:
            self.tick()

    def stop(self):
        self.timer.stop()

    def tick(self):
        try:
            if self.enabled() and not self.svc.busy:
                self.svc.refresh()
        except Exception:
            pass

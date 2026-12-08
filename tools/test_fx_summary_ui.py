"""Offscreen test of fx_summary_ui (chip, tray tooltip, poller)."""
import os, sys
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PyQt6.QtWidgets import QApplication, QWidget
import core, fx_accounts as fa, fx_summary_ui as su, i18n

app = QApplication([])
host = QWidget(); host.show()
chip = su.FxSummaryChip(); chip.setParent(host); app.processEvents()
assert not chip.isVisibleTo(host)
A = lambda i, **k: core.FxAccountInfo(id=i, email=i + "@x.com", limit_bytes=10 * 2**30, remaining_bytes=5 * 2**30, **k)
for lang in ("en", "fa"):
    core.S.d["language"] = lang
    sm = fa.summarize([A("a"), A("b", active=True)])
    chip.set_summary(sm); app.processEvents()
    assert chip.isVisibleTo(host) and chip.email.text() == "b@x.com" and chip.quota.text() and chip.toolTip() == sm.tooltip()
    chip.set_summary(fa.FxSummary(has_accounts=True, email="q@x.com"))
    assert chip.quota.text() == su.L("fx_quota_unknown")
    chip.set_summary(fa.summarize([])); assert not chip.isVisibleTo(host)
    chip.set_summary(None); assert not chip.isVisibleTo(host)
assert su.tray_tooltip("8VPN", fa.FxSummary()) == "8VPN"
assert su.tray_tooltip("8VPN", fa.FxSummary("e@x", "1 GB")) == "8VPN\ne@x · 1 GB"
assert su.tray_tooltip("8VPN", None) == "8VPN"
assert all("fx_quota_unknown" in i18n.T[l] for l in ("en", "fa"))

class Svc:
    def __init__(self): self.busy, self.n = False, 0
    def refresh(self): self.n += 1
svc, on = Svc(), [True]
p = su.FxPoller(svc, enabled=lambda: on[0], interval_ms=20)
p.start(now=True); assert svc.n == 1
p.tick(); assert svc.n == 2
svc.busy = True; p.tick(); assert svc.n == 2
svc.busy = False; on[0] = False; p.tick(); assert svc.n == 2
on[0] = True
import time
t = time.time()
while svc.n < 4 and time.time() - t < 2: app.processEvents(); time.sleep(0.01)
assert svc.n >= 4, "timer fires"
p.stop(); n = svc.n; time.sleep(0.1); app.processEvents(); assert svc.n == n
print("ALL OK")

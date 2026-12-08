"""Offscreen test of fx_accounts_ui (list, buttons -> fake core calls, threshold, confirm, i18n)."""
import os, sys, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PyQt6.QtWidgets import QApplication, QWidget
import core, i18n
import fx_signin_ui as su, fx_accounts_ui as ui

app = QApplication([])
A = lambda i, **k: core.FxAccountInfo(id=i, email=i + "@x.com", limit_bytes=10 * 2**30, remaining_bytes=5 * 2**30, **k)


class Fake:
    def __init__(self): self.accs, self.thr, self.log = [A("a", active=True), A("b"), A("c", status="reauth")], 95.0, []
    def account_list(self): return list(self.accs), self.thr
    def set_switch_threshold(self, p): self.thr = p; self.log.append(("thr", p)); return core.FxOp(True)
    def __getattr__(self, n):
        def f(*a): self.log.append((n,) + a); return core.FxOp(True)
        return f


def pump(cond, t=3.0):
    end = time.time() + t
    while time.time() < end:
        app.processEvents()
        if cond(): return True
        time.sleep(0.02)
    return False


for lang in ("en", "fa"):
    core.S.d["language"] = lang
    fake = Fake()
    br = su.FxBridge()
    svc = br.service(runner=lambda f: f(fake), poll=0.05, timeout=5)
    host = QWidget(); host.show()
    page = ui.FxAccountsPage(br, svc, host); page.show()
    assert pump(lambda: len(page.rows) == 3), "rows"
    r0, r1, r2 = page.rows
    assert not r0.up.isEnabled() and r0.down.isEnabled() and r2.down.isEnabled() is False
    assert r0.use_b is None and r1.use_b is not None and r2.again_b is not None and r2.use_b is None
    assert not page.empty.isVisibleTo(host) and page.slider.value() == 95
    n = len(fake.log); r1.down.click(); assert pump(lambda: len(fake.log) > n); print(fake.log[-3:])
    n = len(fake.log); pump(lambda: False, .3); page.rows[1].enabled.setChecked(False); assert pump(lambda: len(fake.log) > n)
    n = len(fake.log); pump(lambda: False, .3); page.rows[1].use_b.click(); assert pump(lambda: len(fake.log) > n)
    n = len(fake.log); page.slider.setValue(80); svc.set_threshold(page.slider.value()); assert pump(lambda: len(fake.log) > n); pump(lambda: False, .3)
    assert fake.thr == 80 and page.pct.text() == "80%"
    # empty state + error text
    pump(lambda: False, .3); page.set_accounts([], 95.0); assert page.empty.isVisibleTo(host) and not page.rows
    page._on_op("order", core.FxOp(False, "boom")); assert page.err.text() == "boom"
    page._on_op("order", core.FxOp(False, "")); assert page.err.text() == i18n.T[lang]["fx_acc_err_generic"]
    # confirm sheet: ok calls on_ok
    hit = []
    sh = ui.FxConfirmSheet(host, "t", "x", "ok", lambda: hit.append(1)); sh.show()
    sh.findChildren(ui.QPushButton)[-1].click(); assert hit and not sh.isVisible()
    sheet = ui.FxAccountsSheet(host, br, svc); sheet.show(); app.processEvents(); sheet.close()
keys = [k for k in i18n.T["en"] if k.startswith("fx_acc_")]
assert all(k in i18n.T["fa"] for k in keys)
print("ALL OK")

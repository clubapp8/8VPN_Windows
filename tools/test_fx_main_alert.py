"""MainWindow.on_fx_accounts: gating, 120 s throttle, tray balloons once per period (Qt offscreen, no window).
Run: QT_QPA_PLATFORM=offscreen python tools/test_fx_main_alert.py"""
import os, sys, tempfile, types
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PyQt6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
import main, core, fx_usage

GB = 1073741824
clock = [1_800_000_000.0]
mono = [1000.0]
shown = []
cfg = types.SimpleNamespace(fx_alert_percent=90)
state = {"firefox": True}
main.core.cfg = lambda: cfg
main.core.uses_firefox = lambda c: state["firefox"]
main.time = types.SimpleNamespace(monotonic=lambda: mono[0], time=lambda: clock[0], sleep=lambda s: None)
tray = types.SimpleNamespace(showMessage=lambda t, x, i, ms: shown.append((t, x)))
me = types.SimpleNamespace(
    ctl=types.SimpleNamespace(phase="connected"), tray=tray, icon=None,
    fx_usage=fx_usage.FxUsage(os.path.join(tempfile.mkdtemp(), "u.json"), clock=lambda: clock[0]),
    _fx_last_sample=float("-inf"))
call = lambda accs: main.MainWindow.on_fx_accounts(me, accs)
acc = lambda left: [core.FxAccountInfo(id="a", email="a@x.com", limit_bytes=50 * GB, remaining_bytes=left,
                                       reset_date="2027-01-01", active=True)]
def step(left, dt=130):
    clock[0] += dt; mono[0] += dt; call(acc(left))

call(acc(50 * GB)); assert me.fx_usage.has_data() is not None
step(49 * GB)
assert me.fx_usage.daily("a", 1)[-1].bytes == GB
mono[0] += 10; clock[0] += 10; call(acc(40 * GB))                       # <120 s: skipped entirely
assert me.fx_usage.daily("a", 1)[-1].bytes == GB
step(4 * GB); assert len(shown) == 1, shown                             # 92% used => one balloon
step(3 * GB); assert len(shown) == 1                                    # no spam
state["firefox"] = False; step(1 * GB); assert me.fx_usage.daily("a", 1)[-1].bytes < 50 * GB and len(shown) == 1
state["firefox"] = True; me.ctl.phase = "idle"; step(1 * GB); assert len(shown) == 1   # not connected: ignored
me.ctl.phase = "connected"; call([]); assert len(shown) == 1             # empty list ignored
print("MAIN ALERT OK")

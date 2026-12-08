"""Tests fx_accounts.FxAccountsService with a fake core (no Qt, no processes)."""
import os, sys, threading, time, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    import PyQt6  # noqa
except ImportError:  # core.py needs QObject/pyqtSignal only: stub them where PyQt6 is not installed
    m = types.ModuleType("PyQt6"); qc = types.ModuleType("PyQt6.QtCore")
    qc.QObject = type("QObject", (), {"__init__": lambda self, *a, **k: None})
    qc.pyqtSignal = lambda *a, **k: property(lambda self: types.SimpleNamespace(emit=lambda *x: None, connect=lambda *x: None))
    m.QtCore = qc; sys.modules.update({"PyQt6": m, "PyQt6.QtCore": qc})
import core
import fx_accounts as fa
import i18n

A = lambda i, **k: core.FxAccountInfo(id=i, email=i + "@x.com", limit_bytes=10 * 2**30, remaining_bytes=5 * 2**30, **k)

class FakeCore:
    def __init__(self):
        self.accs = [A("a"), A("b", active=True), A("c")]
        self.thr = 95.0
        self.steps = []
        self.order_calls = []
    def account_list(self): return list(self.accs), self.thr
    def set_account_order(self, ids):
        self.order_calls.append(list(ids)); self.accs.sort(key=lambda a: ids.index(a.id)); return core.FxOp(True)
    def set_account_enabled(self, i, e):
        next(a for a in self.accs if a.id == i).enabled = e; return core.FxOp(True)
    def refresh_account(self, i): return core.FxOp(False, "boom")
    def activate_account(self, i): return core.FxOp(True)
    def remove_account(self, i): self.accs = [a for a in self.accs if a.id != i]; return True
    def set_switch_threshold(self, p): self.thr = p; return core.FxOp(True)
    def sign_in_start(self, e, p): self.steps = [core.FxSignIn("s1", "working"), core.FxSignIn("s1", "need_code")]; return core.FxSignIn("s1", "working")
    def sign_in_get(self, sid): return self.steps.pop(0) if self.steps else core.FxSignIn(sid, "working")
    def sign_in_answer(self, sid, v): self.steps = [core.FxSignIn(sid, "done")]; return core.FxSignIn(sid, "working")
    def sign_in_again(self, i): return core.FxSignIn("", "failed", "", "", "need_password", "")
    def sign_in_cancel(self, sid): self.cancelled = sid

def make(fc, runner=None):
    ev, cv = [], threading.Condition()
    def emit(name, *a):
        with cv: ev.append((name, a)); cv.notify_all()
    svc = fa.FxAccountsService(emit, runner or (lambda b: b(fc)), log=lambda *_: None, poll=0.01, timeout=1.0)
    def wait(name, n=1, t=3.0):
        end = time.time() + t
        with cv:
            while sum(1 for e in ev if e[0] == name) < n:
                if time.time() > end: raise AssertionError(f"timeout waiting {name}; got {[e[0] for e in ev]}")
                cv.wait(0.05)
    return svc, ev, wait

# summary
assert fa.summarize(None).has_accounts is False
fc = FakeCore(); sm = fa.summarize(fc.accs)
assert sm.email == "b@x.com" and sm.active and "5.0 GB / 10.0 GB" in sm.quota and sm.tooltip().startswith("b@x.com")
assert fa.summarize([A("z", enabled=False)]).email == "z@x.com"

# refresh + busy
svc, ev, wait = make(fc); svc.refresh(); wait("accounts"); wait("busy", 2)
assert [a.id for a in svc.accounts] == ["a", "b", "c"] and svc.threshold == 95.0 and not svc.busy

# move up/down and edges
svc.move("c", -1); wait("op"); wait("accounts", 2)
assert fc.order_calls[-1] == ["a", "c", "b"]
n = len(fc.order_calls); svc.move("a", -1); svc.move("zzz", 1); time.sleep(0.2); assert len(fc.order_calls) == n

# enabled / threshold clamp / remove / failing op carries its error
svc.set_enabled("a", False); wait("op", 2); assert fc.accs[0].enabled is False or not next(a for a in fc.accs if a.id == "a").enabled
svc.set_threshold(500); wait("op", 3); assert fc.thr == 100.0
svc.refresh_account("a"); wait("op", 4)
assert [e for e in ev if e[0] == "op"][-1][1][1].error == "boom"
svc.remove("a"); wait("op", 5); time.sleep(0.1); assert "a" not in [x.id for x in svc.accounts]

# sign-in: working -> need_code -> answer -> done (+ account list reload)
svc.start_sign_in("me@x.com", "pw"); wait("sign_in")
st, mode = [e for e in ev if e[0] == "sign_in"][-1][1]; assert st.step == "need_code" and mode == "new"
svc.answer("123456"); wait("sign_in", 2)
assert [e for e in ev if e[0] == "sign_in"][-1][1][0].step == "done"
# empty fields never reach the core
k = len([e for e in ev if e[0] == "sign_in"]); svc.start_sign_in("", ""); assert len([e for e in ev if e[0] == "sign_in"]) == k + 1
assert [e for e in ev if e[0] == "sign_in"][-1][1][0].error_code == "need_password"
# re-sign-in without a stored password
svc.sign_in_again("b"); wait("sign_in", k + 2)
last = [e for e in ev if e[0] == "sign_in"][-1][1]; assert last[1] == "again" and last[0].error_code == "need_password"

# cancel while working: nothing emitted after, core told
fc2 = FakeCore(); fc2.sign_in_get = lambda sid: core.FxSignIn(sid, "working")
svc2, ev2, wait2 = make(fc2); svc2.start_sign_in("a@b.c", "x"); time.sleep(0.1); svc2.cancel_sign_in(); time.sleep(0.3)
assert not [e for e in ev2 if e[0] == "sign_in"] and getattr(fc2, "cancelled", "") == "s1"

# timeout while Mozilla stays "working"
svc3, ev3, wait3 = make(fc2); svc3._timeout = 0.1; svc3.start_sign_in("a@b.c", "x"); wait3("sign_in")
assert [e for e in ev3 if e[0] == "sign_in"][-1][1][0].error_code == "timeout"

# no core reachable
svc4, ev4, wait4 = make(None, runner=lambda b: None); svc4.refresh(); wait4("unreachable")
assert not [e for e in ev4 if e[0] == "accounts"]

# i18n keys exist in both languages
# answer: core repeats the same step (same captcha) for a few polls -> wait until it moves on (no double typing)
fc4 = FakeCore(); seq = []
fc4.sign_in_start = lambda e, p: core.FxSignIn("s1", "need_captcha", captcha="img1")
fc4.sign_in_answer = lambda sid, v: (seq.append(v), core.FxSignIn("s1", "need_captcha", captcha="img1"))[1]
polls = []
def get4(sid):
    polls.append(1)
    return core.FxSignIn(sid, "need_captcha", captcha="img1") if len(polls) < 4 else core.FxSignIn(sid, "done")
fc4.sign_in_get = get4
svc4, ev4, wait4 = make(fc4); svc4.start_sign_in("a@b.c", "x"); wait4("sign_in")
assert [e for e in ev4 if e[0] == "sign_in"][-1][1][0].step == "need_captcha"
svc4.answer("  abc "); wait4("sign_in", 2)
assert seq == ["abc"] and [e for e in ev4 if e[0] == "sign_in"][-1][1][0].step == "done" and len(polls) >= 4
# a genuinely new captcha picture is shown at once
fc5 = FakeCore(); fc5.sign_in_start = lambda e, p: core.FxSignIn("s1", "need_captcha", captcha="img1")
fc5.sign_in_answer = lambda sid, v: core.FxSignIn("s1", "need_captcha", captcha="img2")
svc5, ev5, wait5 = make(fc5); svc5.start_sign_in("a@b.c", "x"); wait5("sign_in"); svc5.answer("zz"); wait5("sign_in", 2)
assert [e for e in ev5 if e[0] == "sign_in"][-1][1][0].captcha == "img2"

# call_async (stage 7, backup UI): result is emitted with the tag; no core => unreachable, no result
svc, ev, wait = make(FakeCore())
svc.call_async("t1", lambda c: ("ok", len(c.accs))); wait("result")
assert [e for e in ev if e[0] == "result"][0][1] == ("t1", ("ok", 3))
svc, ev, wait = make(FakeCore(), runner=lambda b: None)
svc.call_async("t2", lambda c: 1); wait("unreachable"); time.sleep(0.1)
assert not [e for e in ev if e[0] == "result"]

src = open(i18n.__file__, encoding="utf-8").read()
for k in ("fx_acc_err_unreachable", "fx_acc_err_generic", "fx_acc_need_password", "fx_acc_timeout"):
    assert src.count(f'"{k}"') == 2, k
print("ALL OK")

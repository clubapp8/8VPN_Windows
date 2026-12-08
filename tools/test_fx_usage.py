"""Usage maths + alert rules (no Qt). Run: python tools/test_fx_usage.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import PyQt6  # noqa: F401
except ImportError:      # logic-only test: stub the bits of Qt that core.py imports
    import types
    qc = types.ModuleType("PyQt6.QtCore"); qc.QObject = object; qc.pyqtSignal = lambda *a, **k: None
    sys.modules["PyQt6"] = types.ModuleType("PyQt6"); sys.modules["PyQt6.QtCore"] = qc
import core, fx_usage as U

GB = 1073741824
t = [1_800_000_000.0]
path = os.path.join(tempfile.mkdtemp(), "fx_usage.json")
u = U.FxUsage(path, clock=lambda: t[0])
def acc(i, left, active=False, reset="2027-01-01", **kw):
    return core.FxAccountInfo(id=i, email=i + "@x.com", limit_bytes=50 * GB, remaining_bytes=left, reset_date=reset, active=active, **kw)
def today(i=None): return u.daily(i, 1)[-1].bytes

assert not u.record([acc("a", 50 * GB, True)], 90) and today("a") == 0       # first sample: baseline only
t[0] += 60; u.record([acc("a", 49 * GB, True)], 90); assert today("a") == GB   # drop = use
t[0] += 60; u.record([acc("a", 49 * GB, True)], 90); assert today("a") == GB   # no change
t[0] += 60; u.record([acc("a", 50 * GB, True)], 90); assert today("a") == GB   # rise (reset) ignored
t[0] += 60; u.record([acc("a", 49.5 * GB, True)], 90); assert today("a") == GB + GB // 2
t[0] += 3600; u.record([acc("a", 40 * GB, True)], 90); assert today("a") == GB + GB // 2   # >15 min gap: baseline only
t[0] += 60; u.record([acc("a", 39 * GB, True)], 90); assert today("a") == GB + GB // 2 + GB
t[0] += 60; u.record([acc("a", 30 * GB, True, reset="2027-02-01")], 90); assert today("a") == GB * 5 // 2  # reset date changed
# alerts: once per account+reset+percent
t[0] += 60; ev = u.record([acc("a", 4 * GB, True)], 90); assert [x.id for x in ev.low] == ["a"] and ev.switched is None
t[0] += 60; assert not u.record([acc("a", 3 * GB, True)], 90).low                 # no spam
t[0] += 60; assert [x.id for x in u.record([acc("a", 2 * GB, True)], 80).low] == ["a"]   # new threshold => new key
t[0] += 60; assert not u.record([acc("a", 1 * GB, True, enabled=False)], 70).low  # disabled: no alert
t[0] += 60; assert not u.record([acc("a", 1 * GB, True, reset="2027-03-01")], 0).low  # percent 0 = off
# unlimited / needs sign-in never counted
t[0] += 60; u.record([acc("u", 1, unlimited=True), acc("r", 1, status="reauth_required")], 90)
assert today("u") == 0 and today("r") == 0 and "a" not in u._load()["acc"]        # a removed => history gone
# switch notice
u2 = U.FxUsage(os.path.join(tempfile.mkdtemp(), "u.json"), clock=lambda: t[0])
u2.record([acc("a", 10 * GB, True), acc("b", 10 * GB)], 90)
t[0] += 60; ev = u2.record([acc("a", 10 * GB), acc("b", 10 * GB, True)], 90); assert ev.switched.id == "b"
t[0] += 60; assert not u2.record([acc("a", 10 * GB), acc("b", 10 * GB, True)], 90).switched
t[0] += 60; assert u2.record([acc("a", 10 * GB, True), acc("b", 10 * GB)], 0).switched is None   # alerts off => silent
# daily(): length, order, all-accounts sum, 62-day pruning
u3 = U.FxUsage(os.path.join(tempfile.mkdtemp(), "u3.json"), clock=lambda: t[0])
u3.record([acc("a", 10 * GB, True), acc("b", 10 * GB)], 90)
t[0] += 60; u3.record([acc("a", 9 * GB, True), acc("b", 8 * GB)], 90)
d = u3.daily(None, 7); assert len(d) == 7 and d[-1].bytes == 3 * GB and sum(x.bytes for x in d[:-1]) == 0
assert [x.key for x in d] == sorted(x.key for x in d) and u3.daily("b", 30)[-1].bytes == 2 * GB and u3.has_data()
t[0] += 63 * 86400; u3.record([acc("a", 9 * GB, True), acc("b", 8 * GB)], 90)
assert all(not v["days"] for v in u3._load()["acc"].values()) and not u3.has_data()
# corrupt file => starts clean
open(path, "w").write("{bad"); assert u.daily(None, 3)[-1].bytes == 0
# helpers
assert U.size(512) == "512 B" and U.size(2048) == "2 KB" and U.size(5 * 1048576) == "5 MB" and U.size(3 * GB // 2) == "1.5 GB"
assert U.gb(-5) == "0.0 GB" and U.short_name("me@x.com") == "me" and U.short_name("weird") == "weird"
# notice_texts
import i18n
tr = lambda k, **f: i18n.T["en"][k].format(**f)
a = acc("me", 4 * GB, True)
ev = U.FxEvents(low=[a], switched=acc("me", 4 * GB, True, unlimited=False))
n = U.notice_texts(ev, tr, 90)
assert n[0] == ("Low data \u00b7 me", "92% used \u00b7 4.0 GB left") and n[1] == ("Account changed", "Now using me \u00b7 4.0 GB left"), n
assert U.notice_texts(U.FxEvents(switched=acc("u", 0, unlimited=True)), tr, 90)[0][1] == "Now using u \u00b7 Unlimited left"
assert U.notice_texts(U.FxEvents(), tr, 90) == [] and not U.FxEvents()
print("fx_usage: OK")

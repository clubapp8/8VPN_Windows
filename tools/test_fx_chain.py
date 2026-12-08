"""Stage 3: connect flow of the Firefox routes with fake cores (no processes, runs on any OS).
Covers: direct firefox, fallback through Aether, aether_firefox, non-retryable errors, _core_dead,
_after_tun, _restart_core ports, remote DNS (DoH) in the sing-box config, system proxy socks= form."""
import os, sys, threading
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import core

LOG = []
core.IS_WIN = True
core.port_open = lambda p: True
core.kill_leftovers = lambda *a, **k: None
core.identity_restore = lambda *a, **k: None
core.os.path.exists = lambda p, _e=os.path.exists: True if str(p).endswith(".exe") else _e(p)

class FakeProc:
    def __init__(self): self.rc = None; self.returncode = None
    def poll(self): return self.rc

def mk(route="firefox", fallback=True, **kw):
    c = core.Controller()
    c._log = lambda m, _l=LOG: _l.append(m)
    s = core.Eff(core.Snapshot(dict(core.S.d)))
    s.over(route=route, fx_fallback=fallback, mode="proxy", **kw)
    return c, s

# ---- monkeypatches for the two launchers' leaves
calls = []
class FakeFx:
    alive = True
    def stop(self, *a, **k): self.alive = False
def fake_start(self_core, s, off=False, upstream=None):
    calls.append(("fx_start", upstream)); self_core.fake_up = upstream
core.FirefoxCore.start = fake_start
core.FirefoxCore.stop = lambda self, *a, **k: calls.append(("fx_stop",))
core.FirefoxCore.alive = property(lambda self: True)

def patch_wait(results):
    it = iter(results)
    def w(fx, port, stop, log=print, **k):
        r = next(it)
        if isinstance(r, Exception): raise r
        return r
    core.fx_wait_connected = w

def patch_aether(ok=True):
    def la(self, s, fresh):
        calls.append(("aether", core.route_of(s).name, s.socks_port, core.http_on(s), s.socks_share))
        if ok: self._aether = FakeProc()
        return ok
    core.Controller._launch_aether = la

core.Controller._fx_flows = lambda self, s: True   # throughput probe: real one needs a live SOCKS port

# 1) direct firefox
calls.clear(); patch_wait([True]); patch_aether()
c, s = mk("firefox")
assert c._launch_core(s, False) is True
assert calls == [("fx_start", None)], calls
assert c._fx_chained is False

# 2) direct fails -> fallback through Aether works; port 1823, no http, upstream set
calls.clear(); patch_wait([False, True]); patch_aether()
c, s = mk("firefox", fallback=True)
assert c._launch_core(s, False) is True
assert c._fx_chained is True
names = [x[0] for x in calls]
assert names == ["fx_start", "fx_stop", "aether", "fx_start"], calls
assert calls[2] == ("aether", "aether", core.AETHER_FX_PORT, False, False), calls[2]
assert calls[3] == ("fx_start", f"127.0.0.1:{core.AETHER_FX_PORT}")
# 2b) direct connects but is throttled -> falls back through Aether too
calls.clear(); patch_wait([True, True]); patch_aether()
core.Controller._fx_flows = lambda self, s: False
c2, s2 = mk("firefox", fallback=True)
assert c2._launch_core(s2, False) is True
assert c2._fx_chained is True
assert [x[0] for x in calls] == ["fx_start", "fx_stop", "aether", "fx_start"], calls
# fallback off: a throttled direct path is kept (nothing else to try)
calls.clear(); patch_wait([True]); patch_aether()
c2, s2 = mk("firefox", fallback=False)
assert c2._launch_core(s2, False) is True and c2._fx_chained is False
core.Controller._fx_flows = lambda self, s: True

# dead checks while chained: both processes are watched
c._fx = type("F", (), {"alive": True})()
assert c._core_dead(s) == ""
c._aether.rc = 1
assert c._core_dead(s) == "r_core"
c._aether.rc = None; c._fx = type("F", (), {"alive": False})()
assert c._core_dead(s) == "r_core"
# no restart under the TUN when chained
c._restart_core = lambda s: (_ for _ in ()).throw(AssertionError("restart"))
assert c._after_tun(s) is True

# 3) fallback off -> False and no Aether
calls.clear(); patch_wait([False]); patch_aether()
c, s = mk("firefox", fallback=False)
assert c._launch_core(s, False) is False
assert [x[0] for x in calls] == ["fx_start"], calls

# 4) chained attempt fails -> direct again next time
calls.clear(); patch_wait([False, False]); patch_aether()
c, s = mk("firefox", fallback=True)
assert c._launch_core(s, False) is False
assert c._fx_chained is False

# 5) Aether itself fails in the chain -> fxcore is never started behind it
calls.clear(); patch_wait([False]); patch_aether(ok=False)
c, s = mk("firefox", fallback=True)
assert c._launch_core(s, False) is False
assert [x[0] for x in calls] == ["fx_start", "fx_stop", "aether"], calls

# 6) Fatal never falls back
for key in ("fx_err_quota", "fx_err_no_account"):
    calls.clear(); patch_wait([core.Fatal(key)]); patch_aether()
    c, s = mk("firefox", fallback=True)
    try: c._launch_core(s, False); assert False
    except core.Fatal as e: assert str(e) == key
    assert not any(x[0] == "aether" for x in calls)
# ... and neither in the chain (the error comes from fxcore behind Aether)
calls.clear(); patch_wait([False, core.Fatal("fx_err_sign_in")]); patch_aether()
c, s = mk("firefox", fallback=True)
try: c._launch_core(s, False); assert False
except core.Fatal as e: assert str(e) == "fx_err_sign_in"

# 7) aether_firefox: Aether first, then fxcore with upstream; no direct attempt
calls.clear(); patch_wait([True]); patch_aether()
c, s = mk("aether_firefox", fallback=False)
assert c._launch_core(s, False) is True
assert [x[0] for x in calls] == ["aether", "fx_start"], calls
assert calls[1][1] == f"127.0.0.1:{core.AETHER_FX_PORT}"
assert core.FirefoxCore().build_args(s, upstream="127.0.0.1:1823").count("h2") == 1
s.over(fx_transport="h3")
a = core.FirefoxCore().build_args(s, upstream="127.0.0.1:1823")
assert a[a.index("-transport") + 1] == "h2" and "-upstream" in a   # h3 -> h2 behind Aether
a = core.FirefoxCore().build_args(s)
assert a[a.index("-transport") + 1] == "h3"
c._fx = type("F", (), {"alive": True})(); c._aether = FakeProc()
assert c._core_dead(s) == ""
assert c._after_tun(s) is True

# 8) direct firefox: dead check only watches fxcore; restart under TUN still happens
c, s = mk("firefox"); c._fx = type("F", (), {"alive": True})(); c._aether = None
assert c._core_dead(s) == ""
rest = []; c._restart_core = lambda s: rest.append(1) or True
assert c._after_tun(s) is True and rest == [1]

# 9) restart ports include Aether's inner port
seen = []
core.port_open = lambda p: (seen.append(p) or False)
c, s = mk("firefox"); c._fx_chained = False; c._launch_core = lambda s, f: True
c._restart_core(s)
assert core.AETHER_FX_PORT in seen, seen
core.port_open = lambda p: True

# 10) remote DNS: DoH for Firefox routes, TCP otherwise
for r, typ in (("firefox", "https"), ("aether_firefox", "https"), ("aether", "tcp")):
    _, s = mk(r); s.over(dns="")
    d = core.singbox_config(s)["dns"]["servers"][0]
    assert d["type"] == typ and d["detour"] == "proxy" and d["tag"] == "remote", (r, d)
    assert d["server"] == "1.1.1.1"
_, s = mk("firefox"); s.over(dns="8.8.8.8"); assert core.singbox_config(s)["dns"]["servers"][0]["server"] == "8.8.8.8"
_, s = mk("firefox"); s.over(dns="94.140.14.14"); assert core.singbox_config(s)["dns"]["servers"][0]["server"] == "1.1.1.1"
_, s = mk("aether"); s.over(dns="94.140.14.14"); assert core.singbox_config(s)["dns"]["servers"][0]["server"] == "94.140.14.14"
# TUN outbound points at fxcore's socks port; fxcore.exe leaves directly
_, s = mk("aether_firefox"); cfg = core.singbox_config(s)
assert cfg["outbounds"][0]["server_port"] == s.socks_port
assert "fxcore.exe" in cfg["route"]["rules"][1]["process_name"]

# 11) inner ports / http
_, s = mk("firefox", fallback=True); assert core.inner_ports(s) == {core.AETHER_FX_PORT}
_, s = mk("firefox", fallback=False); assert core.inner_ports(s) == set()
_, s = mk("aether_firefox"); assert core.inner_ports(s) == {core.AETHER_FX_PORT} and not core.http_on(s)

print("ALL OK")

# 12) _bring_up in Proxy-only: system proxy socks= and restore on teardown; no account -> Fatal
sp = []
core.set_system_proxy = lambda a: sp.append(("set", a))
core.restore_system_proxy = lambda: sp.append(("restore",))
core.free_port = lambda *a, **k: True
core.port_open = lambda p: False
core.Controller._launch_core = lambda self, s, fresh: True
core.Fx.__class__.has_account = property(lambda self: True)
for r in ("firefox", "aether_firefox"):
    c, s = mk(r); s.over(system_proxy=True)
    assert c._bring_up(s, False) is True
    assert sp[-1] == ("set", f"socks=127.0.0.1:{s.socks_port}"), sp
    c._teardown()
    assert sp[-1] == ("restore",) and c._proxy_on is False
core.Fx.__class__.has_account = property(lambda self: False)
c, s = mk("firefox")
try: c._bring_up(s, False); assert False
except core.Fatal as e: assert str(e) == "fx_err_no_account"
print("BRINGUP OK")

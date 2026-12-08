"""Tests fx_wait_connected with a fake FirefoxCore (no processes)."""
import os, sys, threading
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    import PyQt6  # noqa
except ImportError:
    pass
import core
core.port_open = lambda p: True

class F:
    alive = True; api_ready = True
    def __init__(self, st): self.st = st
    def status(self): return self.st

def run(st):
    return core.fx_wait_connected(F(st), 1080, threading.Event(), log=lambda *_: None, timeout=2, poll=0.01)

ok = {"state": {"phase": "running"}, "connect_pending": False, "proxy": {}}
assert run(ok) is True
assert core.fx_wait_connected(F({**ok, "connect_pending": True}), 1080, threading.Event(), lambda *_: None, 0.2, 0.01) is False
for fail, key in core.FX_FATAL_FAILURES.items():
    try: run({"connect_failure": fail}); assert False
    except core.Fatal as e: assert str(e) == key
for code, key in (("no_accounts", "fx_err_no_account"), ("no_usable_account", "fx_err_no_usable")):
    try: run({"state": {"code": code}}); assert False
    except core.Fatal as e: assert str(e) == key
assert run({"connect_failure": "weird"}) is False
import i18n
for k in list(core.FX_FATAL_FAILURES.values()) + ["fx_err_no_account", "fx_err_no_usable"]:
    assert k in str(open(i18n.__file__, encoding="utf-8").read())
print("ALL OK")

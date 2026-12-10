"""Tests for settings migration and FirefoxCore (no PyQt6 / no real fxcore needed).

A fake "fxcore" script prints FXCORE_READY and writes the token; a tiny HTTP server plays the private API.
Run: python tools/test_fxcore.py
"""
import json
import os
import stat
import sys
import tempfile
import threading
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import PyQt6.QtCore  # noqa: F401
except Exception:  # headless test box: a stub is enough, core.py only needs QObject / pyqtSignal
    m = types.ModuleType("PyQt6"); qc = types.ModuleType("PyQt6.QtCore")
    qc.QObject = object
    qc.pyqtSignal = lambda *a, **k: None
    sys.modules["PyQt6"], sys.modules["PyQt6.QtCore"] = m, qc
tmp = tempfile.mkdtemp()
os.environ["APPDATA"] = tmp
import core  # noqa: E402

TOKEN = "tok123"
SEEN = []


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _handle(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else None
        SEEN.append((self.command, self.path, body))
        if self.headers.get("X-Local-Token") != TOKEN:
            return self._send(401, {"error": "bad token"})
        p = self.path
        if p == "/api/status":
            return self._send(200, {"running": True})
        if p == "/api/locations":
            return self._send(200, {"locations": [{"code": "us", "name": "USA", "city": "NY", "recommended": True},
                                                  {"code": "xxx", "name": "bad"}]})
        if p == "/api/accounts" and self.command == "GET":
            return self._send(200, {"switch_threshold_percent": 90, "accounts": [
                {"id": "a1", "email": "a@b.c", "status": "reauth", "used_percent": 12.5, "active": True,
                 "has_password": True, "usage": {"limit_bytes": 50 * 1073741824, "remaining_bytes": 1073741824,
                                                 "reset_at": "2026-01-31T00:00:00Z"}}]})
        if p == "/api/signin" and self.command == "POST":
            if body and body.get("account_id") == "nopw":
                return self._send(409, {"error": "no password"})
            if body and body.get("account_id"):
                return self._send(200, {"id": "s2", "step": "need_code", "message": "code?"})
            return self._send(200, {"id": "s1", "step": "need_code", "message": "code?"})
        if p == "/api/accounts/order" and self.command == "POST":
            return self._send(200, {}) if body.get("ids") != ["bad"] else self._send(400, {"error": "must list all"})
        if p.startswith("/api/accounts/") and p.endswith("/enabled"):
            return self._send(200, {})
        if p.startswith("/api/accounts/") and p.endswith("/refresh"):
            return self._send(200, {})
        if p.startswith("/api/accounts/") and p.endswith("/activate"):
            return self._send(409, {"error": "no session"})
        if p == "/api/settings" and self.command == "GET":
            return self._send(200, {"config": {"proxy": {"transport": "h2"}, "accounts": {"switch_threshold_percent": 95}}})
        if p == "/api/settings" and self.command == "PUT":
            return self._send(200, {})
        if p == "/api/backup" and self.command == "GET":
            b = b"PK\x03\x04" + bytes(range(256))
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        if p == "/api/backup/inspect":
            return self._send(200, {"accounts": [{"email": "a@b.c", "has_password": True, "exists": False}]})
        if p == "/api/backup/import":
            return self._send(200, {"added": 2, "updated": 1})
        if p == "/api/signin/s1" and self.command == "POST":
            return self._send(409, {"error": "nope"})
        return self._send(404, {"error": "unknown"})

    do_GET = do_POST = do_DELETE = do_PUT = _handle


def main():
    # ---- settings
    d = core.Settings.__new__(core.Settings)
    d.d = dict(core.DEFAULTS); d.d["schema"] = 5
    d.d.update(fx_mode="pick", fx_country="", fx_transport="h9", fx_alert_percent=500, fx_ping_fails=0)
    d.save = lambda: None
    d._migrate(); d._sanitize()
    assert d.d["schema"] == core.SCHEMA == 7
    assert d.d["fx_mode"] == "auto" and d.d["fx_transport"] == "h2"
    assert d.d["fx_alert_percent"] == 100 and d.d["fx_ping_fails"] == 1
    assert core.ROUTES["firefox"].usesFirefox and core.ROUTES["aether_firefox"].usesFirefox
    assert not core.ROUTES["aether"].usesFirefox
    s = core.Snapshot(core.DEFAULTS)
    s.d.update(route="aether_firefox", fx_mode="pick", fx_country="de")
    s._sanitize()
    assert core.exit_port(s) == s.socks_port and core.fx_country_arg(s) == "DE"
    assert core.inner_ports(s) == {core.AETHER_FX_PORT}
    s.d["route"] = "aether"
    assert core.inner_ports(s) == set()
    # old settings.json without fx_* keys loads fine
    with open(core.SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump({"language": "en", "schema": 4, "route": "tor_only"}, f)
    old = core.Settings()
    assert old.route == "tor_only" and old.fx_alert_percent == 90 and old.schema == 7

    # ---- FirefoxCore against the mock API
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    dd = os.path.join(tmp, "fxdata")
    os.makedirs(dd)
    open(os.path.join(dd, "local-api.token"), "w").write("STALE")   # must be deleted before the run
    script = os.path.join(tmp, "fake_fxcore.py")
    exe = script
    with open(script, "w") as f:
        f.write(f"""#!{sys.executable}
import os, sys
d = sys.argv[sys.argv.index('-data-dir') + 1]
assert not os.path.exists(os.path.join(d, 'local-api.token')), 'stale token survived'
open(os.path.join(d, 'local-api.token'), 'w').write('{TOKEN}')
print('hello log', flush=True)
print('FXCORE_READY 127.0.0.1:{port}', flush=True)
sys.stdin.read()   # stops when stdin closes
""")
    os.chmod(script, os.stat(script).st_mode | stat.S_IEXEC)
    if sys.platform == "win32":   # no shebang on Windows: a .bat launches the script
        exe = os.path.join(tmp, "fake_fxcore.bat")
        with open(exe, "w") as f:
            f.write(f'@"{sys.executable}" "{script}" %*\r\n')
    logs = []
    c = core.FirefoxCore(data_dir=dd, exe=exe, log=logs.append)
    sn = core.Snapshot(core.DEFAULTS)
    args = c.build_args(sn, off=True, upstream="127.0.0.1:1823")
    assert args[1:] == ["-data-dir", dd, "-listen", f"127.0.0.1:{sn.socks_port}", "-country", "", "-transport", "h2",
                        "-ip-version", "auto", "-off", "-upstream", "127.0.0.1:1823"], args
    c.start(sn, off=True)
    assert c.await_api(10) and c.alive and c.token == TOKEN
    assert c.status() == {"running": True}
    locs = c.locations()
    assert [(l.code, l.recommended) for l in locs] == [("US", True)]
    accs, thr = c.account_list()
    assert thr == 90 and accs[0].needs_sign_in and accs[0].reset_date == "2026-01-31"
    assert accs[0].quota_text() == "1.0 GB / 50.0 GB · 2026-01-31"
    si = c.sign_in_start("a@b.c", "pw")
    assert si.step == "need_code" and si.waits_for_person and not si.finished
    assert ("POST", "/api/signin", {"email": "a@b.c", "password": "pw"}) in SEEN
    bad = c.sign_in_answer("s1", "000")
    assert bad.step == "failed" and bad.error == "nope"
    assert c.remove_account("zz") is False

    # ---- account management
    assert c.set_account_order(["a1", "a2"]).ok
    r = c.set_account_order(["bad"])
    assert not r.ok and r.error == "must list all"
    assert c.set_account_enabled("a1", False).ok
    assert ("POST", "/api/accounts/a1/enabled", {"enabled": False}) in SEEN
    assert c.refresh_account("a1").ok
    r = c.activate_account("a1")
    assert not r.ok and r.error == "no session"
    assert c.set_switch_threshold(80).ok
    put = [x for x in SEEN if x[0] == "PUT" and x[1] == "/api/settings"][-1]
    assert put[2] == {"config": {"proxy": {"transport": "h2"}, "accounts": {"switch_threshold_percent": 80.0}}}, put
    si = c.sign_in_again("a1")
    assert si.id == "s2" and si.waits_for_person
    assert ("POST", "/api/signin", {"account_id": "a1"}) in SEEN
    si = c.sign_in_again("nopw")
    assert si.step == "failed" and si.error_code == "need_password" and si.finished

    # ---- backup
    data = c.backup_export()
    assert data is not None and data.startswith(b"PK") and len(data) == 260
    pk = c.backup_inspect(data)
    assert pk.ok and [(a.email, a.has_password, a.exists) for a in pk.accounts] == [("a@b.c", True, False)]
    import base64
    ins = [x for x in SEEN if x[1] == "/api/backup/inspect"][-1]
    assert base64.b64decode(ins[2]["data"]) == data
    done = c.backup_import(data)
    assert done.ok and (done.added, done.updated) == (2, 1)

    # ---- Fx manager: session core is used as is; management core starts only without a session
    assert core.Fx.peek() is None and not core.Fx.session_running
    core.Fx.session = c
    assert core.Fx.peek() is c and core.Fx.session_running
    assert core.Fx.with_api(lambda k: k.status()) == {"running": True}
    core.Fx.session = None
    core.FXCORE_EXE, core.FX_DATA_DIR = exe, os.path.join(tmp, "fxdata2")
    assert core.Fx.account_count() == 0 and not core.Fx.has_account
    os.makedirs(os.path.join(core.FX_DATA_DIR, "accounts", "x1"))
    open(os.path.join(core.FX_DATA_DIR, "accounts", "file.txt"), "w").close()
    assert core.Fx.account_count() == 1 and core.Fx.has_account
    seen_core = []
    res = core.Fx.with_api(lambda k: (seen_core.append(k), k.status())[1], s=sn, log=logs.append)
    assert res == {"running": True} and core.Fx.peek() is seen_core[0]
    assert "-off" in seen_core[0].build_args(sn, off=True)
    res2 = core.Fx.with_api(lambda k: k.status(), s=sn, log=logs.append)   # reuses the same core
    assert res2 == {"running": True} and core.Fx._adhoc is seen_core[0]
    core.Fx.release_management()
    assert not seen_core[0].alive and core.Fx.peek() is None
    assert core.Fx.with_api(lambda k: None, s=sn, log=logs.append) is None   # starts, block says None
    core.Fx.release_management()

    # ---- location cache
    lc = os.path.join(tmp, "loc.json")
    assert core.FxLocationCache.load(lc) == []
    core.FxLocationCache.save(locs, lc)
    back = core.FxLocationCache.load(lc)
    assert [(l.code, l.name, l.city, l.recommended) for l in back] == [("US", "USA", "NY", True)]
    assert os.path.basename(core.FXCORE_EXE) in core.HELPER_PROCS and os.path.basename(core.FXCORE_EXE) in core.CORE_PROCS

    c.token = "wrong"
    assert c.status() is None
    c.token = TOKEN
    c.stop()
    assert not c.alive and c.call("GET", "/status") is None
    assert any("hello log" in l for l in logs)
    print("ALL OK")


if __name__ == "__main__":
    main()

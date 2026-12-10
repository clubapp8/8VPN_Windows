"""Linux-specific logic of core.py: default route, system proxy (GNOME, with a fake gsettings), autostart entry,
process matching, sing-box rules, split names. Needs no root, no network and no real desktop.
Run: python tools/test_linux.py   (skipped on other systems)"""
import json
import os
import stat
import sys
import tempfile

if not sys.platform.startswith("linux"):
    print("SKIP (not Linux)")
    sys.exit(0)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

tmp = tempfile.mkdtemp()
os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp, "config")
os.environ["XDG_CURRENT_DESKTOP"] = "GNOME"
os.environ.pop("KDE_FULL_SESSION", None)

# ---- a fake `gsettings` that keeps its values in a JSON file
bindir = os.path.join(tmp, "bin")
os.makedirs(bindir)
state_file = os.path.join(tmp, "gs.json")
json.dump({"org.gnome.system.proxy mode": "'none'",
           "org.gnome.system.proxy ignore-hosts": "['localhost', '127.0.0.0/8']",
           "org.gnome.system.proxy.http host": "'proxy.corp'", "org.gnome.system.proxy.http port": "3128",
           "org.gnome.system.proxy.https host": "''", "org.gnome.system.proxy.https port": "0",
           "org.gnome.system.proxy.socks host": "''", "org.gnome.system.proxy.socks port": "0"}, open(state_file, "w"))
fake = os.path.join(bindir, "gsettings")
with open(fake, "w") as f:
    f.write(f'''#!{sys.executable}
import json, sys
p = {state_file!r}
d = json.load(open(p))
cmd, sch, key = sys.argv[1:4]
k = sch + " " + key
if cmd == "get":
    print(d[k])
else:
    v = sys.argv[4]
    if k.endswith(" port"):
        d[k] = str(int(v))
    elif k.endswith("ignore-hosts"):
        d[k] = v
    else:
        assert v.startswith("'") and v.endswith("'"), "string values must be quoted: " + v
        d[k] = v
    json.dump(d, open(p, "w"))
''')
os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
os.environ["PATH"] = bindir + os.pathsep + os.environ["PATH"]

# PyQt6 is only needed for QObject / pyqtSignal in core.py
try:
    import PyQt6.QtCore  # noqa: F401
except ImportError:
    sys.path.insert(0, os.environ.get("PYQT_STUB", "/tmp/stub"))

import core  # noqa: E402

assert core.IS_LINUX and not core.IS_WIN
assert core.EXE == "" and core.NO_WINDOW == 0
assert core.DATA_DIR == os.path.join(tmp, "config", "8VPN"), core.DATA_DIR
assert os.path.basename(core.AETHER_EXE) == "aether" and os.path.basename(core.SINGBOX_EXE) == "sing-box"
assert "fxcore" in core.CORE_PROCS and "psiphon-tunnel-core" in core.HELPER_PROCS and "sing-box" not in core.HELPER_PROCS

# ---- default route from /proc/net/route
ROUTE = """Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT
wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0
eth0\t00000000\t0100A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0
8VPN\t00000000\t01000000\t0003\t0\t0\t0\t00000000\t0\t0\t0
wlan0\t0001A8C0\t00000000\t0001\t0\t0\t600\t00FFFFFF\t0\t0\t0
"""
assert core.parse_default_route_linux(ROUTE) == ("192.168.0.1", "eth0"), core.parse_default_route_linux(ROUTE)
assert core.parse_default_route_linux(ROUTE.replace("eth0\t00000000\t0100A8C0\t0003", "eth0\t00000000\t0100A8C0\t0002")) == ("192.168.1.1", "wlan0")
assert core.parse_default_route_linux("Iface\tDestination\n") is None
assert core.parse_default_route_linux("") is None

# ---- proxy string
assert core._split_proxy("127.0.0.1:1822") == ("http", "127.0.0.1", 1822)
assert core._split_proxy("socks=127.0.0.1:1819") == ("socks", "127.0.0.1", 1819)

# ---- system proxy: set + restore (GNOME)
core.PROXY_BACKUP = os.path.join(core.DATA_DIR, "proxy_backup.json")
st = lambda: json.load(open(state_file))
core.set_system_proxy("127.0.0.1:1822")
d = st()
assert d["org.gnome.system.proxy mode"] == "'manual'"
assert d["org.gnome.system.proxy.http host"] == "'127.0.0.1'" and d["org.gnome.system.proxy.http port"] == "1822"
assert d["org.gnome.system.proxy.https host"] == "'127.0.0.1'"
assert d["org.gnome.system.proxy.socks host"] == "''"
assert os.path.exists(core.PROXY_BACKUP)
core.set_system_proxy("socks=127.0.0.1:1819")   # second call must not overwrite the first backup
d = st()
assert d["org.gnome.system.proxy.socks host"] == "'127.0.0.1'" and d["org.gnome.system.proxy.socks port"] == "1819"
assert d["org.gnome.system.proxy.http host"] == "''"
core.restore_system_proxy()
d = st()
assert d["org.gnome.system.proxy mode"] == "'none'", d
assert d["org.gnome.system.proxy.http host"] == "'proxy.corp'" and d["org.gnome.system.proxy.http port"] == "3128", d
assert d["org.gnome.system.proxy.socks host"] == "''"
assert d["org.gnome.system.proxy ignore-hosts"] == "['localhost', '127.0.0.0/8']"
assert not os.path.exists(core.PROXY_BACKUP)
core.restore_system_proxy()   # nothing to restore: must be harmless

# ---- autostart entry
entry = os.path.join(tmp, "config", "autostart", "8VPN.desktop")
core.set_autostart(True)
txt = open(entry, encoding="utf-8").read()
assert txt.startswith("[Desktop Entry]") and "--minimized" in txt and "Exec=" in txt, txt
core.set_autostart(False)
assert not os.path.exists(entry)
core.set_autostart(False)   # again: harmless
assert core._desktop_quote("/opt/my app/8VPN") == '"/opt/my app/8VPN"' and core._desktop_quote("/opt/8VPN/8VPN") == "/opt/8VPN/8VPN"

# ---- file capability parsing (no setcap needed: the value is read from an extended attribute)
assert core.has_tun_caps(os.path.join(tmp, "does-not-exist")) is False
real_getxattr = os.getxattr
cap = lambda eff, perm: (1 | 0x02000000 if eff else 0x02000000).to_bytes(4, "little") + perm.to_bytes(4, "little") + b"\0" * 4 + b"\0" * 8
try:
    os.getxattr = lambda p, n: cap(True, 1 << 12 | 1 << 13)
    assert core.has_tun_caps("x") is True
    os.getxattr = lambda p, n: cap(False, 1 << 12)      # not effective
    assert core.has_tun_caps("x") is False
    os.getxattr = lambda p, n: cap(True, 1 << 13)       # CAP_NET_ADMIN is bit 12 only
    assert core.has_tun_caps("x") is False
finally:
    os.getxattr = real_getxattr

# ---- names, rules
assert core.split_names("Firefox, /usr/bin/telegram-desktop\nchrome;") == ["Firefox", "telegram-desktop", "chrome"]
s = core.Settings() if hasattr(core, "Settings") else None
if s is not None:
    cfg = core.singbox_config(s, "mixed")
    rx = [r for r in cfg["route"]["rules"] if "process_path_regex" in r][0]["process_path_regex"][0]
    assert rx.startswith("^") and rx.endswith("/.*") and "(?i)" not in rx and "\\\\" not in rx.replace("\\\\.", ""), rx
    assert cfg["inbounds"][0]["interface_name"] == "8VPN"
    assert {"process_name": list(core.CORE_PROCS), "outbound": "direct"} in cfg["route"]["rules"]

# ---- core process matching: only programs from our own core folder, names cut at 15 characters
class P:
    def __init__(self, name, exe):
        self.info = {"name": name}
        self._exe = exe

    def exe(self):
        return self._exe


want = {n.lower() for n in core.CORE_PROCS}
os.makedirs(core.CORE_DIR, exist_ok=True) if not os.path.isdir(core.CORE_DIR) else None
mine = os.path.join(core.CORE_DIR, "sing-box")
assert core._is_core_proc(P("sing-box", mine), want)
assert not core._is_core_proc(P("sing-box", "/usr/local/bin/sing-box"), want)       # the user's own sing-box
assert core._is_core_proc(P("psiphon-tunnel-", os.path.join(core.CORE_DIR, "pt", "psiphon-tunnel-core")), want)
assert not core._is_core_proc(P("firefox", mine), want)

# ---- child environment (PyInstaller's library path must not leak into the cores)
os.environ["LD_LIBRARY_PATH"] = "/bundle/_internal"
os.environ["LD_LIBRARY_PATH_ORIG"] = "/usr/lib/custom"
sys.frozen = True
try:
    assert core.child_env()["LD_LIBRARY_PATH"] == "/usr/lib/custom"
    del os.environ["LD_LIBRARY_PATH_ORIG"]
    assert "LD_LIBRARY_PATH" not in core.child_env()
finally:
    del sys.frozen

# ---- ss output -> pids (fallback when psutil cannot see them)
import subprocess  # noqa: E402
real_run = subprocess.run
class R:
    stdout = 'LISTEN 0 4096 127.0.0.1:1819 0.0.0.0:* users:(("fxcore",pid=1234,fd=7))\nLISTEN 0 4096 [::]:22 [::]:* users:(("sshd",pid=1,fd=3))\n'
try:
    import psutil
    real_conn = psutil.net_connections
    psutil.net_connections = lambda kind="tcp": []
    subprocess.run = lambda *a, **k: R()
    assert core.listening_pids(1819) == {1234}
    assert core.listening_pids(22) == {1}
    assert core.listening_pids(9999) == set()
finally:
    subprocess.run = real_run
    psutil.net_connections = real_conn

print("ALL OK")

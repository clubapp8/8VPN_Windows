"""8 VPN for Windows - engine side.

    apps -> TUN (sing-box) -> SOCKS5 127.0.0.1:<port> -> Aether -> internet

Two modes:
  * VPN   - sing-box owns a Wintun adapter and routes the whole PC through Aether (needs admin).
  * Proxy - only Aether runs; the Windows system proxy is pointed at its HTTP port (no admin).

Optional: a share gateway (gateway.py) - one address + port (SOCKS5 and HTTP together) that carries the final
output of the connected mode for other devices.
"""
import ctypes
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections import deque

from PyQt6.QtCore import QObject, pyqtSignal

from gateway import ShareGateway

APP_NAME = "8VPN"
VERSION = "7.8.1"
TELEGRAM = "https://t.me/Clubapp8"

NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW
IS_WIN = sys.platform == "win32"


# ----------------------------------------------------------------- paths
def app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def resource(*parts) -> str:
    base = getattr(sys, "_MEIPASS", app_dir())
    return os.path.join(base, *parts)


_c1 = os.path.join(app_dir(), "core")                                   # zip / installed layout
_c2 = os.path.join(getattr(sys, "_MEIPASS", app_dir()), "core")        # single-file portable build
CORE_DIR = _c1 if os.path.isdir(_c1) else _c2
DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
os.makedirs(DATA_DIR, exist_ok=True)
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
PROXY_BACKUP = os.path.join(DATA_DIR, "proxy_backup.json")

AETHER_EXE = os.path.join(CORE_DIR, "aether.exe")
SINGBOX_EXE = os.path.join(CORE_DIR, "sing-box.exe")
WINTUN_DLL = os.path.join(CORE_DIR, "wintun.dll")
TOR_DIR = os.path.join(CORE_DIR, "tor")
TOR_EXE = os.path.join(TOR_DIR, "tor.exe")
TORRC_FILE = os.path.join(DATA_DIR, "tor", "torrc")
TOR_COOKIE = os.path.join(DATA_DIR, "tor", "control_auth_cookie")


def valid_host(v: str) -> bool:
    p = (v or "").strip().split(".")
    return len(p) == 4 and all(x.isdigit() and len(x) <= 3 and int(x) <= 255 for x in p)


def clean_host(v: str) -> str:
    """A listen address typed in Settings: a valid IPv4 address, else 0.0.0.0 (every network)."""
    return v.strip() if valid_host(v) else "0.0.0.0"


# ------------------------------------------------------------- settings
DEFAULTS = {
    "language": "fa",
    "theme": "dark",
    "mode": "vpn",               # vpn | proxy
    "route": "aether",           # aether | aether_psiphon | aether_tor | psiphon_only | psiphon_reverse | tor_only | tor_reverse
    "protocol": "masque",        # wg | masque | gool | gool_classic | mim
    "psiphon_region": "",
    "psiphon_mode": "auto",      # auto | cdn
    "tor_bridges": "auto",       # auto | builtin | never | custom (auto = direct first, then the bundle's own set)
    "tor_custom_bridges": "",    # your own bridge lines, one per line (obfs4 / webtunnel / plain)
    "tor_rotate_min": 0,         # minutes between SIGNAL NEWNYM calls (0 = off)
    "carrier": "h2",             # MASQUE transport: h2 | h3
    "scan": "turbo",
    "noize": "default",
    "ip_version": "4",           # 4 | 6 | dual
    "quick_reconnect": True,
    "fresh_after_drop": True,
    "max_tries": 3,
    "retry_delay_ms": 1000,
    "ping_fails": 3,
    "ping_interval": 5,
    "mtu": 1500,
    "tun_stack": "mixed",        # mixed | system | gvisor (mixed = system TCP + gVisor UDP, the fastest on Windows)
    "perf": "auto",
    "dns": "",
    "endpoint": "",
    "endpoint2": "",
    "route_block": "",
    "route_direct": "",
    "upstream": "",
    "extra_args": "",
    "socks_port": 1819,
    "http_port": 1822,
    "system_proxy": True,        # proxy mode: also set the Windows system proxy
    "http_enabled": False,       # run the local HTTP proxy in every mode (proxy mode with system proxy always has it)
    "socks_share": False,        # SOCKS5 listens on socks_host (LAN / hotspot) instead of 127.0.0.1 only
    "socks_host": "0.0.0.0",
    "http_share": False,         # HTTP proxy listens on http_host instead of 127.0.0.1 only
    "http_host": "0.0.0.0",
    "share_all": False,          # one address + port (SOCKS5 and HTTP together) carrying the final output of the current mode
    "share_all_host": "0.0.0.0",
    "share_all_port": 1830,
    "keep_awake": True,          # stop Windows from sleeping while connected
    "free_ports": True,          # on connect: close whatever already listens on our ports
    "autostart": False,
    "auto_connect": False,
    "start_minimized": False,
    "hide_on_close": False,      # False: the X button quits the app completely
    "split_mode": "off",         # off | include | exclude (VPN mode, by program name)
    "split_apps": "",            # comma separated program names, e.g. chrome.exe, telegram.exe
    "schema": 0,
}
SCHEMA = 5

PROTOCOLS = [
    ("wg", "WireGuard"),
    ("masque", "MASQUE"),
    ("gool", "WARP-in-MASQUE (Gool)"),
    ("gool_classic", "WARP-in-WARP (Gool classic)"),
    ("mim", "MASQUE-in-MASQUE"),
]


TOR_PORT, PSIPHON_PORT, CTL_PORT = 1820, 1821, 1823   # Tor SOCKS, Psiphon SOCKS, Tor control (loopback)


class Route:
    def __init__(self, name, family, psiphon, tor, no_warp, reverse, label):
        self.name, self.family, self.psiphon, self.tor = name, family, psiphon, tor
        self.no_warp, self.reverse, self.label = no_warp, reverse, label

    @property
    def slow(self):
        return self.psiphon or self.tor


ROUTES = {r.name: r for r in (
    Route("aether", "aether", 0, 0, 0, 0, "Aether"),
    Route("aether_psiphon", "aether", 1, 0, 0, 0, "Aether → Psiphon"),
    Route("aether_tor", "aether", 0, 1, 0, 0, "Aether → Tor"),
    Route("psiphon_only", "psiphon", 1, 0, 1, 0, "Psiphon only"),
    Route("psiphon_reverse", "psiphon", 1, 0, 0, 1, "Psiphon → Aether"),
    Route("tor_only", "tor", 0, 1, 1, 0, "Tor only"),
    Route("tor_reverse", "tor", 0, 1, 0, 1, "Tor → Aether"),
)}


def route_of(s) -> Route:
    return ROUTES.get(s.route, ROUTES["aether"])


def exit_port(s) -> int:
    """Port whose SOCKS5 listener is the real exit (Psiphon / Tor sit behind their own port)."""
    r = route_of(s)
    if r.name == "aether_psiphon":
        return PSIPHON_PORT
    if r.name == "aether_tor":
        return TOR_PORT
    return s.socks_port


class Eff:
    """Read-only view of the settings with a few values overridden for one session
    (used to alternate HTTP/3 and HTTP/2 after a drop without touching the saved settings)."""

    def __init__(self, base):
        self.__dict__["_b"] = base
        self.__dict__["_o"] = {}

    def over(self, **kw):
        self._o.update(kw)

    def __getattr__(self, k):
        o = self.__dict__["_o"]
        return o[k] if k in o else getattr(self.__dict__["_b"], k)


def active_label(s=None) -> str:
    s = s or S
    r = route_of(s)
    proto = dict(PROTOCOLS).get(s.protocol, s.protocol)
    return {"aether": proto, "aether_psiphon": f"{proto} → Psiphon", "aether_tor": f"{proto} → Tor",
            "psiphon_reverse": "Psiphon → MASQUE (HTTP/2)", "tor_reverse": "Tor → MASQUE (HTTP/2)"}.get(r.name, r.label)


class Settings:
    def __init__(self):
        self.d = dict(DEFAULTS)
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            for k, v in saved.items():
                if k in DEFAULTS and isinstance(v, type(DEFAULTS[k])):
                    self.d[k] = v
        except Exception:
            pass
        self._migrate()
        self._sanitize()

    def _migrate(self):
        """One-time resets when the schema changes. Language, theme, ports, mode and the other personal
        options are kept.
          3: connection tuning back to the Android 3.8 defaults (MASQUE over HTTP/2, 3 attempts, 3 failed
             pings, fresh scan after a drop)
          4: TUN stack back to the new default (mixed) - gVisor was the old default and is slower
          5: mixed stays the TUN stack (system TCP + gVisor UDP: the fastest one on Windows)"""
        d = self.d
        old = d.get("schema", 0)
        if old < SCHEMA:
            if old < 3:
                for k in ("protocol", "carrier", "quick_reconnect", "fresh_after_drop", "max_tries",
                          "retry_delay_ms", "ping_fails", "ping_interval"):
                    d[k] = DEFAULTS[k]
            if old < 5:
                d["tun_stack"] = DEFAULTS["tun_stack"]
            d["schema"] = SCHEMA
            self.save()

    def __getattr__(self, k):
        try:
            return self.__dict__["d"][k]
        except KeyError:
            raise AttributeError(k)

    def set(self, **kw):
        self.d.update(kw)
        self._sanitize()
        self.save()

    def save(self):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(self.d, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _sanitize(self):
        d = self.d
        if not (1024 <= d["socks_port"] <= 65535) or d["socks_port"] in (TOR_PORT, PSIPHON_PORT, CTL_PORT):
            d["socks_port"] = 1819
        if d["route"] not in ROUTES:
            d["route"] = "aether"
        if not (1024 <= d["http_port"] <= 65535) or d["http_port"] in (d["socks_port"], TOR_PORT, PSIPHON_PORT, CTL_PORT):
            d["http_port"] = 1822 if d["socks_port"] != 1822 else 1824
        if d["tor_bridges"] == "always":          # old value: "use bridges at once" is now the bundle's built-in set
            d["tor_bridges"] = "builtin"
        if d["tor_bridges"] not in ("auto", "builtin", "never", "custom"):
            d["tor_bridges"] = "auto"
        if not isinstance(d["tor_rotate_min"], int) or not (0 <= d["tor_rotate_min"] <= 1440):
            d["tor_rotate_min"] = 0
        for k in ("max_tries", "ping_fails", "ping_interval", "mtu", "retry_delay_ms"):
            if not isinstance(d[k], int):
                d[k] = DEFAULTS[k]
        if d["split_mode"] not in ("off", "include", "exclude"):
            d["split_mode"] = "off"
        if d["tun_stack"] not in ("mixed", "system", "gvisor"):
            d["tun_stack"] = DEFAULTS["tun_stack"]
        taken = (d["socks_port"], d["http_port"], TOR_PORT, PSIPHON_PORT, CTL_PORT)
        if not (1024 <= d["share_all_port"] <= 65535) or d["share_all_port"] in taken:
            d["share_all_port"] = next(p for p in (1830, 1831, 1832, 1833) if p not in taken)

    def tries(self): return max(1, min(999, self.max_tries))
    def retry_s(self): return max(0.1, min(60.0, self.retry_delay_ms / 1000))
    def ping_limit(self): return max(1, min(20, self.ping_fails))
    def ping_every(self): return max(1, min(60, self.ping_interval))
    def mtu_v(self): return max(1280, min(9000, self.mtu))


class Snapshot(Settings):
    """Frozen copy of the settings taken when a connection starts. Editing the settings while connected
    (or while connecting) changes only the saved values: the running session keeps using this copy."""

    def __init__(self, d):
        self.d = dict(d)

    def save(self):
        pass


S = Settings()
_ACTIVE = []  # the Controller (set by Controller.__init__), so the UI can ask which settings are really running


def cfg():
    """Settings of the running connection, or the saved settings when nothing is running."""
    return _ACTIVE[0].cfg() if _ACTIVE else S


# ----------------------------------------------------------- helpers
_ansi = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_sb_keep = re.compile(r"\b(WARN|ERROR|FATAL|PANIC)\b|started|stopped")
_ep = re.compile(r"^(\d{1,3}(\.\d{1,3}){3}|\[[0-9a-fA-F:.]+\]):(\d{1,5})$")


def clean_endpoint(v: str):
    t = (v or "").strip()
    m = _ep.match(t)
    if not m or not (1 <= int(m.group(3)) <= 65535):
        return None
    if not t.startswith("[") and any(int(x) > 255 for x in t.split(":")[0].split(".")):
        return None
    return t


def csv(v: str) -> str:
    return ",".join(x for x in re.split(r"[,\n ;]+", v or "") if x)


def split_args(v: str):
    import shlex
    try:
        return shlex.split(v or "", posix=False)
    except ValueError:
        return (v or "").split()


def socks_bind(s) -> str:
    return clean_host(s.socks_host) if s.socks_share else "127.0.0.1"


def http_bind(s) -> str:
    return clean_host(s.http_host) if s.http_share else "127.0.0.1"


def http_on(s) -> bool:
    """The Aether HTTP proxy runs when it is switched on for this PC, for other devices, or both (two independent
    switches), and always in Proxy mode with the system proxy."""
    return bool(s.http_enabled or s.http_share or (s.mode == "proxy" and s.system_proxy))


def aether_http_on(s) -> bool:
    """Aether serves HTTP itself, except on the routes where Tor is the exit: there the app's own
    gateway publishes HTTP on http_port so the requests come out of Tor, not out of Aether."""
    return http_on(s) and route_of(s).name not in ("tor_only", "aether_tor")


def local_of(bind: str) -> str:
    """Address this app uses to reach a listener that is bound to `bind`."""
    return "127.0.0.1" if bind in ("0.0.0.0", "") else bind


# ------------------------------------------------------------ WARP identity backup
# The WARP identity (aether*.toml) is created through api.cloudflareclient.com, which filtering often resets.
# Once one exists it is copied to a folder that "Clear cache" does not touch and restored when it is missing.
def _aether_dir(): return os.path.join(DATA_DIR, "aether")
def _identity_dir(): return os.path.join(DATA_DIR, "identity")


def _identity_files(folder):
    try:
        return [f for f in os.listdir(folder) if f.lower().endswith(".toml")]
    except OSError:
        return []


def identity_missing() -> bool:
    return not _identity_files(_aether_dir())


def identity_backup(log=lambda m: None):
    src, dst = _aether_dir(), _identity_dir()
    names = _identity_files(src)
    if not names:
        return
    try:
        os.makedirs(dst, exist_ok=True)
        for f in names:
            a, b = os.path.join(src, f), os.path.join(dst, f)
            if not os.path.exists(b) or os.path.getmtime(a) > os.path.getmtime(b):
                shutil.copy2(a, b)
    except OSError as e:
        log(f"identity backup failed: {e}")


def identity_restore(log=lambda m: None) -> bool:
    """Puts the saved identity back when the Aether folder has none (cache cleared, new folder)."""
    if not identity_missing():
        return False
    names = _identity_files(_identity_dir())
    if not names:
        return False
    try:
        os.makedirs(_aether_dir(), exist_ok=True)
        for f in names:
            shutil.copy2(os.path.join(_identity_dir(), f), os.path.join(_aether_dir(), f))
        log("restored the saved WARP identity (no new registration needed)")
        return True
    except OSError as e:
        log(f"identity restore failed: {e}")
        return False


# ------------------------------------------------------------ Tor bridges / daemon
# The built-in bridges are NOT ours to keep: they ship inside the Tor bundle itself, in
# tor/pluggable_transports/pt_config.json, exactly the file Tor Browser reads. So the app never
# shows or stores them - it just reads that file (recommendedDefault + bridges) like Tor does.
_PT_DIR = os.path.join(TOR_DIR, "pluggable_transports")
_PT_CONFIG = os.path.join(_PT_DIR, "pt_config.json")
_pt_cache = None


def pt_config() -> dict:
    """The Tor bundle's own pt_config.json (built-in bridges + transport plugin lines). Cached."""
    global _pt_cache
    if _pt_cache is None:
        try:
            with open(_PT_CONFIG, "r", encoding="utf-8") as f:
                _pt_cache = json.load(f)
        except (OSError, ValueError):
            _pt_cache = {}
    return _pt_cache


def pt_transports() -> set:
    """Transport names the shipped plugins can run (obfs4, webtunnel, meek_lite, ...), read from
    pt_config.json. Empty when the file is missing (then only a plain bridge is known to work)."""
    names = set()
    for line in (pt_config().get("pluggableTransports") or {}).values():
        parts = line.split()
        if len(parts) >= 2 and parts[0].lower() == "clienttransportplugin":
            for t in parts[1].split(","):
                if t.strip():
                    names.add(t.strip().lower())
    return names


def _exec_path(p: str) -> str:
    """A path for a `ClientTransportPlugin ... exec <exe>` line.

    Never quote this one. On Windows tor splices the value straight into the plugin's command
    line, so the quotes survive as literal characters and CreateProcessA() fails ("cannot find the
    file"), which makes the transport read as unconfigured ("no configured transport called
    \"obfs4\""). An unquoted native path works, spaces included, with either separator - the same
    shape the bundle's own pt_config.json ships."""
    return p.replace("/", "\\") if IS_WIN else p


def pt_plugin_lines():
    """ClientTransportPlugin lines from pt_config.json, with ${pt_path} turned into the bundle's own
    pluggable_transports folder (lyrebird covers obfs4 / webtunnel / meek_lite and more)."""
    out = []
    for line in (pt_config().get("pluggableTransports") or {}).values():
        head, sep, tail = line.partition(" exec ")
        if not sep:
            continue
        exe, _, rest = tail.replace("${pt_path}", "").strip().partition(" ")
        path = os.path.join(_PT_DIR, exe)
        if not os.path.exists(path):
            continue
        out.append(head + " exec " + _exec_path(path) + ((" " + rest) if rest else ""))
    return out


def tor_lines(text: str):
    """One bridge per line; blank lines and # comments dropped, a leading "Bridge " removed."""
    out = []
    for ln in (text or "").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        ln = re.sub(r"^bridge\s+", "", ln, flags=re.I).strip()
        if ln:
            out.append(ln)
    return out


def tor_transport(line: str) -> str:
    """The transport word of a line, or "" for a plain bridge (IP:port ...)."""
    first = line.split(" ", 1)[0].lower()
    return first if first and not first[0].isdigit() and first[0] != "[" else ""


def tor_usable(line: str) -> bool:
    t = tor_transport(line)
    if t == "":
        return True
    have = pt_transports()
    return (t in have) if have else t in ("obfs4", "webtunnel")


def builtin_bridges():
    """The bridge lines Tor itself ships in the bundle: the recommended transport from pt_config.json
    (obfs4), or the first type that file offers. Nothing is stored by the app."""
    b = pt_config().get("bridges") or {}
    if not b:
        return []
    rec = (pt_config().get("recommendedDefault") or "").lower()
    order = [rec] + [k for k in ("obfs4", "webtunnel", "snowflake", "meek") if k != rec]
    for k in order:
        lines = [ln.strip() for ln in (b.get(k) or []) if str(ln).strip()]
        if lines:
            return lines
    return []


def bridge_plan(s):
    """(lines, source) for the chosen bridge mode. lines is None for "auto": try Tor plainly first,
    then fall back to the bundle's built-in set."""
    mode = s.tor_bridges
    if mode == "never":
        return [], "off"
    if mode == "custom":
        lines = [ln for ln in tor_lines(s.tor_custom_bridges) if tor_usable(ln)]
        return (lines, "custom") if lines else (builtin_bridges(), "built-in")
    if mode == "builtin":
        return builtin_bridges(), "built-in"
    return None, "auto"


def _tor_path(p: str) -> str:
    """A torrc path: quoted, with doubled backslashes so tor's quoted-string parser keeps them."""
    if IS_WIN:
        p = p.replace("/", "\\")
    return '"' + p.replace("\\", "\\\\") + '"'


def torrc_text(s, mode: str, through=None, bridges=None) -> str:
    """torrc for one session.

    mode "only"    - tor is the exit; SOCKS5 on socks_bind(s):socks_port
    mode "chain"   - tor is the exit, but every Tor connection dials through Aether's SOCKS (through)
    mode "reverse" - tor is Aether's upstream; SOCKS5 on 127.0.0.1:TOR_PORT
    bridges None = no bridges, [] = no bridges, list = use these bridge lines.
    """
    data = os.path.join(DATA_DIR, "tor")
    lines = [
        f"DataDirectory {_tor_path(data)}",
        f"ControlPort 127.0.0.1:{CTL_PORT}",
        "CookieAuthentication 1",
        "Log notice stdout",
        "AvoidDiskWrites 1",
    ]
    for name in ("geoip", "geoip6"):
        p = os.path.join(TOR_DIR, name)
        if os.path.exists(p):
            lines.append(f"{'GeoIPFile' if name == 'geoip' else 'GeoIPv6File'} {_tor_path(p)}")
    if mode == "only":
        lines.append(f"SocksPort {socks_bind(s)}:{s.socks_port}")
    elif mode == "chain":
        lines.append(f"SocksPort {socks_bind(s)}:{TOR_PORT}")
        if through:
            lines.append(f"Socks5Proxy {through}")
    else:
        lines.append(f"SocksPort 127.0.0.1:{TOR_PORT}")
    if bridges:
        # The bundle's own plugin lines (pt_config.json): lyrebird handles obfs4 / webtunnel / meek_lite.
        for line in pt_plugin_lines():
            lines.append(line)
        lines.append("UseBridges 1")
        lines += ["Bridge " + ln for ln in bridges]
    return "\n".join(lines) + "\n"


def _tor_reply(f):
    """One control-port reply: 250- lines until the final 250 line, or a 5xx/6xx error."""
    out = []
    while True:
        raw = f.readline()
        if not raw:
            break
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        out.append(line)
        if line.startswith("250 ") or line[:1] in ("5", "6"):
            break
    return out


def tor_control(line: str, timeout: float = 8.0):
    """Sends one control-port command, authenticated with the session cookie. Raises OSError on failure."""
    with socket.create_connection(("127.0.0.1", CTL_PORT), timeout=timeout) as s:
        s.settimeout(timeout)
        f = s.makefile("rb")
        with open(TOR_COOKIE, "rb") as c:
            s.sendall(b"AUTHENTICATE " + c.read().hex().encode() + b"\r\n")
        auth = _tor_reply(f)
        if not auth or not auth[-1].startswith("250"):
            raise OSError(auth[-1] if auth else "no answer")
        s.sendall(line.encode() + b"\r\n")
        return _tor_reply(f)


def tor_progress() -> int:
    """Bootstrap percentage from the control port, or -1."""
    try:
        reply = tor_control("GETINFO status/bootstrap-phase")
    except OSError:
        return -1
    text = " ".join(reply)
    m = re.search(r"PROGRESS=(\d+)", text)
    return int(m.group(1)) if m else -1


class TorCore:
    """The tor.exe sidecar: owns the torrc, the process, the control port and SIGNAL NEWNYM."""

    def __init__(self, log):
        self._log = log
        self.proc = None

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, s, mode: str, through=None, bridges=None, source: str = "") -> bool:
        self.stop()
        os.makedirs(os.path.join(DATA_DIR, "tor"), exist_ok=True)
        try:
            os.remove(TOR_COOKIE)          # a stale cookie from an earlier session
        except OSError:
            pass
        with open(TORRC_FILE, "w", encoding="utf-8") as f:
            f.write(torrc_text(s, mode, through, bridges))
        how = "no bridges" if not bridges else f"{len(bridges)} {source or 'bridge(s)'}"
        self._log(f"exec: tor -f {TORRC_FILE} ({how})")
        self.proc = subprocess.Popen(
            [TOR_EXE, "-f", TORRC_FILE], cwd=TOR_DIR,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True, name="8vpn-tor-log").start()
        return True

    def _pump(self, proc):
        try:
            for raw in iter(proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip()
                low = line.lower()
                if "bootstrapped" in low or "warn" in low or "err" in low:
                    self._log("[tor] " + line)
        except Exception:
            pass

    def _ready(self, stop=None, timeout: float = 20.0) -> bool:
        """Waits until the control port answers (cookie written)."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            if stop is not None and stop.is_set():
                return False
            if not self.alive:
                return False
            if os.path.exists(TOR_COOKIE) and tor_progress() >= 0:
                return True
            time.sleep(0.3)
        return False

    def wait_bootstrapped(self, stop=None, timeout: float = 420.0) -> bool:
        """Waits for 100% bootstrap, logging every 10% step. False on timeout or process exit."""
        if not self._ready(stop):
            self._log("tor did not open its control port")
            return False
        t0, last = time.time(), -10
        while time.time() - t0 < timeout:
            if stop is not None and stop.is_set():
                return False
            if not self.alive:
                code = self.proc.returncode if self.proc else "?"
                self._log(f"tor exited (code {code})")
                return False
            p = tor_progress()
            if p >= 0 and p // 10 > last // 10:
                self._log(f"tor bootstrap {p}%")
                last = p
            if p >= 100:
                return True
            time.sleep(0.5)
        self._log(f"tor did not bootstrap in {int(timeout)} s")
        return False

    def newnym(self) -> bool:
        """SIGNAL NEWNYM: marks every current circuit dirty, so new connections use new circuits."""
        try:
            reply = tor_control("SIGNAL NEWNYM")
        except OSError as e:
            self._log(f"tor circuit reset failed: {e}")
            return False
        return bool(reply) and reply[-1].startswith("250")

    def stop(self):
        p, self.proc = self.proc, None
        if p is not None:
            try:
                p.kill()
                p.wait(2)
            except Exception:
                pass
        for name in ("lock", "control_auth_cookie"):
            try:
                os.remove(os.path.join(DATA_DIR, "tor", name))
            except OSError:
                pass


# Set at the start of a session, so probes and sing-box talk to the address the core really bound.
LOCAL = {"host": "127.0.0.1"}


def lan_addresses():
    """IPv4 addresses other devices can use to reach this PC: [(adapter name, ip)]."""
    out = []
    try:
        import psutil
        up = psutil.net_if_stats()
        for name, addrs in psutil.net_if_addrs().items():
            if name == "8VPN" or "loopback" in name.lower() or (name in up and not up[name].isup):
                continue
            for a in addrs:
                if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254.", "172.19.0.")):
                    out.append((name, a.address))
    except Exception:
        pass
    return out


def share_entries(s):
    """Everything another device (or this PC) can connect to, as (kind, where, "ip:port") rows.
    kind: all (SOCKS5 + HTTP on the one shared port) | socks | http. where: local | lan name."""
    rows = []
    exitp = exit_port(s)

    def hosts(host):
        host = clean_host(host)
        return [(n, ip) for n, ip in lan_addresses()] if host == "0.0.0.0" else [("LAN", host)]

    if s.share_all:
        h = clean_host(s.share_all_host)
        if h in ("0.0.0.0", "127.0.0.1"):
            rows.append(("all", "local", f"127.0.0.1:{s.share_all_port}"))
        for n, ip in hosts(s.share_all_host):
            if ip != "127.0.0.1":
                rows.append(("all", n, f"{ip}:{s.share_all_port}"))
    socks_local_ok = (not s.socks_share) or clean_host(s.socks_host) == "0.0.0.0"
    http_local_ok = http_on(s) and ((not s.http_share) or clean_host(s.http_host) == "0.0.0.0")
    if socks_local_ok:
        rows.append(("socks", "local", f"127.0.0.1:{exitp}"))
    if http_local_ok:
        rows.append(("http", "local", f"127.0.0.1:{s.http_port}"))
    if s.socks_share:
        for n, ip in hosts(s.socks_host):
            if ip != "127.0.0.1":
                rows.append(("socks", n, f"{ip}:{exitp}"))
    if s.http_share:
        for n, ip in hosts(s.http_host):
            if ip != "127.0.0.1":
                rows.append(("http", n, f"{ip}:{s.http_port}"))
    return rows


def port_open(port: int) -> bool:
    try:
        with socket.create_connection((LOCAL["host"], port), timeout=0.4):
            return True
    except OSError:
        return False


def listening_pids(port: int) -> set:
    """PIDs that listen on a local TCP port (psutil first, netstat as fallback)."""
    pids = set()
    try:
        import psutil
        for c in psutil.net_connections(kind="tcp"):
            if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port and c.pid:
                pids.add(c.pid)
        if pids:
            return pids
    except Exception:
        pass
    if IS_WIN:
        try:
            out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                                 creationflags=NO_WINDOW, timeout=15).stdout
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[0] == "TCP" and parts[3].upper() == "LISTENING" \
                        and parts[1].rsplit(":", 1)[-1] == str(port) and parts[4].isdigit():
                    pids.add(int(parts[4]))
        except Exception:
            pass
    return pids


def free_port(port: int, log=print) -> bool:
    """Kill whatever listens on `port`. Returns True when the port is free afterwards."""
    if not port_open(port):
        return True
    me = os.getpid()
    for pid in listening_pids(port) - {0, 4, me}:
        log(f"port {port} is used by PID {pid}, closing it")
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           creationflags=NO_WINDOW, capture_output=True, timeout=15)
        except Exception as e:
            log(f"could not close PID {pid}: {e}")
    for _ in range(20):
        if not port_open(port):
            return True
        time.sleep(0.25)
    return False


CORE_PROCS = ("aether.exe", "sing-box.exe", "psiphon-tunnel-core.exe", "lyrebird.exe")
HELPER_PROCS = ("aether.exe", "psiphon-tunnel-core.exe", "lyrebird.exe")   # everything except the TUN


def kill_leftovers(log=print, names=CORE_PROCS):
    """Close cores left behind by a crashed or force-closed earlier session.
    Uses psutil (no helper process is started, so it takes milliseconds); taskkill is only the fallback."""
    want = {n.lower() for n in names}
    try:
        import psutil
        me = os.getpid()
        procs = []
        for p in psutil.process_iter(["name"]):
            if p.pid != me and (p.info.get("name") or "").lower() in want:
                procs.append(p)
        victims = list(procs)
        for p in procs:
            try:
                victims += p.children(recursive=True)
            except Exception:
                pass
        for p in victims:
            try:
                p.kill()
            except Exception:
                pass
        if victims:
            psutil.wait_procs(victims, timeout=1.5)
        for p in procs:
            log(f"closed leftover {p.info.get('name')}")
        return
    except ImportError:
        pass
    except Exception:
        pass
    if not IS_WIN:
        return
    cmd = ["taskkill", "/F", "/T"]
    for n in names:
        cmd += ["/IM", n]
    try:
        subprocess.run(cmd, creationflags=NO_WINDOW, capture_output=True, timeout=15)
    except Exception:
        pass


def is_admin() -> bool:
    if not IS_WIN:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin(extra_args) -> bool:
    """Starts this program again with a UAC prompt. True if Windows accepted the request."""
    if not IS_WIN:
        return False
    if getattr(sys, "frozen", False):
        exe, args = sys.executable, list(extra_args)
    else:
        exe, args = sys.executable, [os.path.abspath(sys.argv[0])] + list(extra_args)
    params = " ".join('"%s"' % a if " " in a else a for a in args)
    try:
        r = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return int(r) > 32
    except Exception:
        return False


# ----------------------------------------------- Windows system proxy
_INET = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"


def _refresh_inet():
    try:
        w = ctypes.windll.wininet
        w.InternetSetOptionW(0, 39, 0, 0)  # SETTINGS_CHANGED
        w.InternetSetOptionW(0, 37, 0, 0)  # REFRESH
    except Exception:
        pass


def set_system_proxy(server: str):
    if not IS_WIN:
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _INET, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
        if not os.path.exists(PROXY_BACKUP):
            def get(name, default):
                try:
                    return winreg.QueryValueEx(k, name)[0]
                except OSError:
                    return default
            backup = {"enable": get("ProxyEnable", 0), "server": get("ProxyServer", ""), "override": get("ProxyOverride", "")}
            with open(PROXY_BACKUP, "w") as f:
                json.dump(backup, f)
        winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, server)
        winreg.SetValueEx(k, "ProxyOverride", 0, winreg.REG_SZ, "localhost;127.*;10.*;172.16.*;192.168.*;<local>")
    _refresh_inet()


def restore_system_proxy():
    """Puts the user's previous proxy settings back (safe to call when nothing was changed)."""
    if not IS_WIN or not os.path.exists(PROXY_BACKUP):
        return
    import winreg
    try:
        with open(PROXY_BACKUP) as f:
            b = json.load(f)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _INET, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "ProxyEnable", 0, winreg.REG_DWORD, int(b.get("enable", 0)))
            winreg.SetValueEx(k, "ProxyServer", 0, winreg.REG_SZ, b.get("server", ""))
            winreg.SetValueEx(k, "ProxyOverride", 0, winreg.REG_SZ, b.get("override", ""))
        os.remove(PROXY_BACKUP)
    except Exception:
        pass
    _refresh_inet()


def set_autostart(on: bool):
    """Start with Windows. The app needs admin rights, and Windows silently skips elevated
    programs listed in the Run key, so a Scheduled Task with the highest privileges is used."""
    if not IS_WIN:
        return
    import tempfile
    import winreg
    try:  # remove the old Run-key entry written by earlier versions
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0,
                            winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, APP_NAME)
    except OSError:
        pass
    run = lambda *a: subprocess.run(["schtasks", *a], capture_output=True, creationflags=NO_WINDOW, timeout=30)
    if not on:
        run("/Delete", "/TN", APP_NAME, "/F")
        return
    if getattr(sys, "frozen", False):
        exe, args = sys.executable, "--minimized"
    else:
        exe, args = sys.executable, '"%s" --minimized' % os.path.abspath(sys.argv[0])
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    user = esc(os.environ.get("USERDOMAIN", "") + "\\" + os.environ.get("USERNAME", ""))
    xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId><Delay>PT5S</Delay></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <StartWhenAvailable>true</StartWhenAvailable>
  </Settings>
  <Actions Context="Author"><Exec><Command>{esc(exe)}</Command><Arguments>{esc(args)}</Arguments></Exec></Actions>
</Task>"""
    p = os.path.join(tempfile.gettempdir(), "8vpn_task.xml")
    with open(p, "w", encoding="utf-16") as f:
        f.write(xml)
    try:
        run("/Create", "/TN", APP_NAME, "/XML", p, "/F")
    finally:
        try:
            os.remove(p)
        except OSError:
            pass


# -------------------------------------------------------- SOCKS probe
def _read_full(s, n):
    buf = b""
    while len(buf) < n:
        c = s.recv(n - len(buf))
        if not c:
            raise OSError("eof")
        buf += c
    return buf


def socks_get(port: int, host: str, path: str, timeout: float = 6.0):
    """HTTP GET through the local SOCKS5 proxy. Returns (ms to first byte, text) or None."""
    try:
        with socket.create_connection((LOCAL["host"], port), timeout=timeout) as s:
            s.settimeout(timeout)
            t0 = time.perf_counter()
            s.sendall(b"\x05\x01\x00")
            if _read_full(s, 2) != b"\x05\x00":
                return None
            hb = host.encode()
            s.sendall(b"\x05\x01\x00\x03" + bytes([len(hb)]) + hb + b"\x00\x50")
            h = _read_full(s, 4)
            if h[1] != 0:
                return None
            atyp = h[3]
            if atyp == 1:
                _read_full(s, 6)
            elif atyp == 4:
                _read_full(s, 18)
            else:
                _read_full(s, _read_full(s, 1)[0] + 2)
            s.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
            first = s.recv(1)
            if not first:
                return None
            ms = int((time.perf_counter() - t0) * 1000)
            data = first
            try:
                while len(data) < 4096:
                    c = s.recv(1024)
                    if not c:
                        break
                    data += c
            except OSError:
                pass
            return ms, data.decode("latin-1")
    except OSError:
        return None


def socks_download(port: int, host: str, path: str, max_bytes: int, budget: float):
    """Downloads up to max_bytes over plain HTTP through the SOCKS5 port.
    Returns (status, body bytes, ms) or None."""
    try:
        with socket.create_connection((LOCAL["host"], port), timeout=5) as s:
            s.settimeout(5)
            s.sendall(b"\x05\x01\x00")
            if _read_full(s, 2) != b"\x05\x00":
                return None
            hb = host.encode()
            s.sendall(b"\x05\x01\x00\x03" + bytes([len(hb)]) + hb + b"\x00\x50")
            h = _read_full(s, 4)
            if h[1] != 0:
                return None
            _read_full(s, {1: 6, 4: 18}.get(h[3]) or (_read_full(s, 1)[0] + 2))
            t0 = time.perf_counter()
            s.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
            head, body, status, done = b"", 0, 0, False
            while time.perf_counter() - t0 < budget:
                try:
                    c = s.recv(16384)
                except socket.timeout:
                    break
                if not c:
                    break
                if not done:
                    head += c
                    end = head.find(b"\r\n\r\n")
                    if end >= 0:
                        done = True
                        parts = head.split(b"\r\n", 1)[0].split(b" ")
                        status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
                        body = len(head) - (end + 4)
                    elif len(head) > 8192:
                        break
                else:
                    body += len(c)
                if done and (status != 200 or body >= max_bytes):
                    break
            if not done:
                return None
            return status, body, int((time.perf_counter() - t0) * 1000)
    except OSError:
        return None


# ------------------------------------------------------------ updates
RELEASES_API = "https://api.github.com/repos/clubapp8/8VPN_Windows/releases/latest"


def _ver_parts(v: str):
    out = []
    for p in re.split(r"[.\-_]", (v or "").strip().lstrip("vV")):
        m = re.match(r"\d+", p)
        out.append(int(m.group()) if m else 0)
    return out


def is_newer(remote: str, local: str) -> bool:
    a, b = _ver_parts(remote), _ver_parts(local)
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else 0
        y = b[i] if i < len(b) else 0
        if x != y:
            return x > y
    return False


def check_update():
    """Asks GitHub for the latest release. Returns (tag, newer, download url). Raises on failure."""
    import urllib.request
    req = urllib.request.Request(RELEASES_API, headers={"Accept": "application/vnd.github+json",
                                                        "User-Agent": "8vpn-windows"})
    with urllib.request.urlopen(req, timeout=15) as r:
        j = json.load(r)
    tag = j["tag_name"]
    page = j.get("html_url") or "https://github.com/clubapp8/8VPN_Windows/releases/latest"
    want = "portable" if CORE_DIR == _c2 else "setup"   # single-file build vs installed / zip build
    url = page
    for a in j.get("assets", []):
        if want in a.get("name", "").lower() and a.get("browser_download_url"):
            url = a["browser_download_url"]
            break
    return tag, is_newer(tag, VERSION), url


# ------------------------------------------------ network change watch
_defroute = re.compile(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\S+)\s+(\d+\.\d+\.\d+\.\d+)\s+(\d+)\s*$")


def parse_default_route(text: str):
    """Best (lowest metric) IPv4 default route from `route print` output, ignoring our own TUN.
    Returns (gateway, interface address) or None. The columns are numbers, so this works in every
    Windows language."""
    best = None
    for line in (text or "").splitlines():
        m = _defroute.match(line)
        if not m:
            continue
        gw, ifc, metric = m.group(1), m.group(2), int(m.group(3))
        if ifc.startswith("172.19.0."):  # the 8VPN adapter
            continue
        if best is None or metric < best[0]:
            best = (metric, gw, ifc)
    return (best[1], best[2]) if best else None


def net_signature():
    """Identifies the physical default network (Wi-Fi / Ethernet / another router). None = offline."""
    if not IS_WIN:
        return None
    try:
        out = subprocess.run(["route", "print", "-4", "0.0.0.0"], capture_output=True, text=True,
                             creationflags=NO_WINDOW, timeout=10).stdout
        return parse_default_route(out)
    except Exception:
        return None


# ------------------------------------------------------ Aether / sing-box
def _pt_bin(name):
    p = os.path.join(CORE_DIR, "pt", name)
    return p if os.path.exists(p) else None


def psiphon_dir(slot: int = 0) -> str:
    """Psiphon data folder. A new slot is used when the old one is locked or broken."""
    return os.path.join(DATA_DIR, "aether", "psiphon" if slot == 0 else f"psiphon-{slot}")


def clean_psiphon_dirs(slot: int):
    keep = os.path.basename(psiphon_dir(slot))
    base = os.path.join(DATA_DIR, "aether")
    try:
        for n in os.listdir(base):
            p = os.path.join(base, n)
            if os.path.isdir(p) and (n == "psiphon" or n.startswith("psiphon-")) and n != keep:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def aether_args(s, fresh: bool, psi_slot: int = 0):
    r = route_of(s)
    a = ["--config", os.path.join(DATA_DIR, "aether", "aether.toml"),
         "--bind", f"{socks_bind(s)}:{s.socks_port}"]
    if aether_http_on(s):
        a += ["--http-proxy", f"{http_bind(s)}:{s.http_port}"]

    a += {"aether_psiphon": ["--psiphon"], "psiphon_only": ["--psiphon-only"], "psiphon_reverse": ["--psiphon-reverse"]}.get(r.name, [])

    if not r.no_warp:
        proto = "masque" if r.reverse else s.protocol  # reverse routes carry MASQUE over HTTP/2
        a += {"wg": ["--protocol", "wg"], "masque": ["--protocol", "masque"],
              "gool": ["--protocol", "gool"], "gool_classic": ["--gool-classic"],
              "mim": ["--protocol", "mim"]}[proto]
        h2 = r.reverse or s.carrier == "h2"
        if r.reverse:
            a.append("--h2")
        elif proto in ("masque", "mim"):
            a.append("--h2" if s.carrier == "h2" else "--h3")

        ep, ep2 = clean_endpoint(s.endpoint), clean_endpoint(s.endpoint2)
        if proto == "masque" and ep:
            a += ["--peer", ep] + (["--h2-peer", ep] if h2 else [])
        elif proto == "wg" and ep:
            a += ["--peer", ep]
        elif proto == "gool":
            if ep: a += ["--peer", ep]
            if ep2: a += ["--gool-peer", ep2]
        elif proto == "gool_classic":
            if ep: a += ["--wiw-outer", ep]
            if ep2: a += ["--wiw-inner", ep2]
        elif proto == "mim":
            if ep: a += ["--mim-outer", ep]
            if ep2: a += ["--mim-inner", ep2]

        a += ["--scan", s.scan]
        if s.noize != "default":
            a += ["--noize", s.noize]
        a.append({"6": "-6", "dual": "--dual"}.get(s.ip_version, "-4"))
        a.append("--no-quick-reconnect" if (fresh or not s.quick_reconnect) else "--quick-reconnect")
        if s.dns.strip():
            a += ["--dns", csv(s.dns)]

    if s.route_block.strip():
        a += ["--route-block", csv(s.route_block)]
    # The Direct list is matched by the TUN rules (singbox_config) in VPN mode, so Aether must not
    # bypass the tunnel a second time. Proxy mode has no TUN, so there the core keeps the list.
    if s.route_direct.strip() and s.mode != "vpn":
        a += ["--route-direct", csv(s.route_direct)]
    if s.upstream.strip() and r.name != "tor_reverse":
        a += ["--upstream", s.upstream.strip()]

    if r.psiphon:
        exe = _pt_bin("psiphon-tunnel-core.exe")
        if exe:
            a += ["--psiphon-bin", exe]
        a += ["--psiphon-dir", psiphon_dir(psi_slot)]
        if r.name != "psiphon_only":
            a += ["--psiphon-bind", f"{socks_bind(s)}:{PSIPHON_PORT}"]
        a += ["--psiphon-mode", s.psiphon_mode]
        if s.psiphon_region.strip():
            a += ["--psiphon-region", s.psiphon_region.strip().upper()]
    if r.name == "tor_reverse":
        # tor.exe already owns the exit; Aether just dials through its loopback SOCKS.
        a += ["--upstream", f"socks5://127.0.0.1:{TOR_PORT}"]
    if s.perf != "auto":
        a += ["--perf", s.perf]
    a += split_args(s.extra_args)
    return a


def split_names(v: str):
    """Program names from the split-tunnel text (adds .exe when missing)."""
    out = []
    for x in re.split(r"[,\n;]+", v or ""):
        x = x.strip().strip('"')
        if not x:
            continue
        x = os.path.basename(x.replace("\\", "/"))
        out.append(x if x.lower().endswith(".exe") else x + ".exe")
    return list(dict.fromkeys(out))


_dom_re = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def _cidr(x: str):
    """'1.2.3.4' -> '1.2.3.4/32', '10.0.0.0/8' -> unchanged. None when it is not an address."""
    try:
        return str(ipaddress.ip_network(x, strict=False))
    except ValueError:
        return None


def direct_rules(v: str):
    """TUN route rules for the Direct list: domains, IPs, CIDR, port:25, private.

    Aether matched this list against the SOCKS5 request only (routing.rs: decide(host, port)),
    which carries a name whenever a program addresses a host by name: its IP, CIDR and "private"
    entries therefore fired only for IP literals. sing-box sees every connection and its sniffed
    name, so the list is matched here instead."""
    doms, nets, ports = [], [], []
    for x in re.split(r"[,\n ;]+", v or ""):
        x = x.strip().lower().rstrip(".")
        if not x or x in ("private", "lan"):
            continue                                   # already covered by the ip_is_private rule
        m = re.fullmatch(r"port:(\d{1,5})", x)
        if m:
            if 1 <= int(m.group(1)) <= 65535:
                ports.append(int(m.group(1)))
            continue
        net = _cidr(x)
        if net:
            nets.append(net)
        elif _dom_re.match(x.lstrip("*.")):
            # The domain itself and its subdomains, but not lookalikes: "shop.example.com" and
            # "example.com" match, "notexample.com" does not.
            doms.append(r"(?i)(^|\.)" + re.escape(x.lstrip("*.")) + "$")
    rules = []
    if doms:
        rules.append({"domain_regex": doms, "outbound": "direct"})
    if nets:
        rules.append({"ip_cidr": nets, "outbound": "direct"})
    if ports:
        rules.append({"port": ports, "outbound": "direct"})
    return rules


def singbox_config(s, stack=None) -> dict:
    r = route_of(s)
    v6 = s.ip_version != "4" and not r.slow
    addr = ["172.19.0.1/30"] + (["fdfe:dcba:9876::1/126"] if v6 else [])
    dns_server = (csv(s.dns).split(",")[0] if s.dns.strip() else "") or "1.1.1.1"
    # Everything that runs from the core folder (aether, psiphon, lyrebird, ...) must leave directly.
    # Two separate rules on purpose: fields of one rule are AND-ed, so a single rule would stop matching when
    # either the path or the name differs (case, 8.3 names, a renamed helper) and the core's own traffic would
    # loop back into the TUN. This way a match on the program name OR on its folder is enough.
    rules = [
        {"action": "sniff"},
        {"process_name": list(CORE_PROCS), "outbound": "direct"},
        {"process_path_regex": ["(?i)^" + re.escape(CORE_DIR) + r"\\.*"], "outbound": "direct"},
    ]
    apps = split_names(s.split_apps)
    if apps and s.split_mode == "exclude":
        rules.append({"process_name": apps, "outbound": "direct"})
    elif apps and s.split_mode == "include":
        rules.append({"process_name": apps, "invert": True, "outbound": "direct"})
    rules.append({"protocol": "dns", "action": "hijack-dns"})
    rules += direct_rules(s.route_direct)   # Direct list: matched here, not in the core
    # Refuse QUIC so apps fall back to TCP at once instead of waiting on a slow UDP relay.
    # (Kept after the Direct list: a host that leaves directly may use QUIC.)
    rules.append({"network": "udp", "port": 443, "action": "reject"})
    if r.tor:
        rules.append({"network": "udp", "action": "reject"})  # Tor has no UDP at all
    rules.append({"ip_is_private": True, "outbound": "direct"})
    return {
        "log": {"level": "warn", "timestamp": True},
        "dns": {
            "servers": [{"type": "tcp", "tag": "remote", "server": dns_server, "detour": "proxy"}],
            "strategy": "prefer_ipv4" if v6 else "ipv4_only",
        },
        "inbounds": [{
            "type": "tun", "tag": "tun-in", "interface_name": "8VPN",
            "address": addr, "mtu": s.mtu_v(), "auto_route": True, "stack": stack or s.tun_stack,
        }],
        "outbounds": [
            {"type": "socks", "tag": "proxy", "server": LOCAL["host"], "server_port": exit_port(s), "version": "5"},
            {"type": "direct", "tag": "direct"},
        ],
        "route": {"auto_detect_interface": True, "find_process": True, "rules": rules, "final": "proxy"},
    }


class Fatal(Exception):
    """A problem that retrying cannot fix. The text is a message key for the UI."""


# --------------------------------------------------------- controller
class Controller(QObject):
    status = pyqtSignal(str, int, int)  # phase, attempt, tries
    message = pyqtSignal(str)           # message key shown under the button ("" clears the error);
                                        # "key|arg" carries one number (r_pings|3, r_start|2)
    log = pyqtSignal(str)
    ping = pyqtSignal(int)              # ms, -1 = unknown
    traffic = pyqtSignal(float, float)  # download B/s, upload B/s
    exit_info = pyqtSignal(str)
    speed = pyqtSignal(float)           # link speed B/s, -1 = measuring / unknown

    def __init__(self):
        super().__init__()
        _ACTIVE[:] = [self]
        self.phase = "idle"
        self.logs = deque(maxlen=500)
        self._thread = None
        self._stop = threading.Event()
        self._rescan = threading.Event()
        self._net_changed = threading.Event()
        self._td_lock = threading.RLock()
        self._gen = 0                    # bumped on every start, so a late stop() cannot kill a new session
        self._aether = None
        self._tor = None                 # the tor.exe sidecar (tor routes only)
        self._singbox = None
        self._sb_started = False
        self._tun_busy = False           # the adapter is being recycled: not a crash
        self._gateway = ShareGateway(lambda m: self._log(m))   # one shared address + port (optional)
        self._http_gw = ShareGateway(lambda m: self._log(m))   # HTTP proxy on http_port for the Tor routes
        self._cur = None                 # settings of the running session
        self._stalls = 0                 # TUN data stalls seen in this session
        self._psiphon_ready = False
        self._socks_ready = False        # Aether validated the tunnel and opened its SOCKS port
        self._datastore_failed = False   # Psiphon could not open its database (a helper holds the lock)
        self._psi_slot = 0
        self._proxy_on = False
        self._connected_at = 0.0
        self._last_rx_at = 0.0           # last time data arrived for the apps (VPN mode)
        self._rx_bps = 0.0
        self._closing = False            # shutdown() already ran (it is called from several places on exit)
        self._core_busy = False          # the core is being restarted on purpose: not a crash

    # ---- public
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self.running:
            return
        self._gen += 1
        self._stop.clear()
        self._rescan.clear()
        self._net_changed.clear()
        self.message.emit("")
        self._thread = threading.Thread(target=self._run, name="8vpn-controller", daemon=True)
        self._thread.start()

    def stop(self):
        if self.running:
            self._stop.set()
            self._set("stopping")
            # Close the TUN and the core right away: probes blocked on the local SOCKS port then fail
            # at once instead of waiting for their timeouts.
            gen = self._gen

            def _down():
                if self._gen == gen:
                    self._teardown()
                    self._gateway.stop()
            threading.Thread(target=_down, daemon=True).start()

    def cfg(self):
        s = self._cur
        return s if (s is not None and self.phase != "idle") else S

    def rescan(self):
        if self.phase == "connected" and route_of(self.cfg()).family == "aether":
            self._rescan.set()

    def new_circuit(self) -> bool:
        """Manual SIGNAL NEWNYM: the next connections get fresh circuits (and usually a new exit)."""
        if self._tor is None or not self._tor.alive:
            return False
        self._log("Tor: SIGNAL NEWNYM")
        if not self._tor.newnym():
            return False
        self._log("Tor circuits reset")
        threading.Thread(target=self._fetch_exit, args=(exit_port(self.cfg()),), daemon=True).start()
        return True

    def shutdown(self):
        """Blocking stop for application exit. Runs once: quit_app, aboutToQuit and main() all call it."""
        if self._closing:
            return
        self._closing = True
        self._stop.set()
        t = self._thread
        self._teardown()
        self._gateway.stop()
        if t and t.is_alive():
            t.join(1.0)   # the worker only has to notice the stop flag; the cores are already gone

    # ---- internals
    def _set(self, phase, attempt=0, tries=0):
        self.phase = phase
        self.status.emit(phase, attempt, tries)

    def _log(self, line: str):
        line = _ansi.sub("", line).rstrip()
        if not line:
            return
        line = time.strftime("%H:%M:%S  ") + line
        self.logs.append(line)
        self.log.emit(line)

    def _sleep(self, sec: float):
        self._stop.wait(sec)

    def _run(self):
        s = Eff(Snapshot(S.d))
        self._cur = s
        self._stalls = 0
        LOCAL["host"] = local_of(socks_bind(s))
        tries = s.tries()
        if route_of(s).family == "aether" and identity_missing() and not _identity_files(_identity_dir()):
            # First registration goes through api.cloudflareclient.com, which the network often resets:
            # give it more attempts before giving up.
            tries = max(tries, 8)
            self._log("no WARP identity yet: registration may need several attempts")
        failures = cycle = 0
        ever_up = force_fresh = False
        self._psi_slot = 0
        self._net_changed.clear()
        watch_stop = threading.Event()
        threading.Thread(target=self._watch_net, args=(watch_stop,), daemon=True, name="8vpn-netwatch").start()
        if s.keep_awake:
            threading.Thread(target=self._keep_awake, args=(watch_stop,), daemon=True, name="8vpn-awake").start()
        try:
            self._start_gateway(s)
            while not self._stop.is_set():
                attempt = failures + 1
                self._set("reconnecting" if ever_up else "connecting", attempt, tries)
                self.message.emit("")
                if ever_up:
                    self._await_network()   # offline (cable out, Wi-Fi off): wait without burning attempts
                    if self._stop.is_set():
                        break
                # A fresh scan only after a real drop or after a whole round of failed attempts.
                fresh = cycle > 0 or force_fresh
                force_fresh = False
                self._log(f"Starting core, attempt {attempt} of {tries}" + (" (fresh scan)" if fresh else ""))
                ok = self._bring_up(s, fresh)
                if self._stop.is_set():
                    break
                if ok:
                    ever_up, failures, cycle = True, 0, 0
                    self._net_changed.clear()
                    self._connected_at = self._last_rx_at = time.time()
                    self._set("connected", 0, tries)
                    self._log(f"Connected via {active_label(s)}")
                    threading.Thread(target=self._after_connect, args=(exit_port(s),), daemon=True).start()
                    stats_stop = threading.Event()
                    rot_stop = threading.Event()
                    if route_of(s).tor and s.tor_rotate_min > 0:
                        threading.Thread(target=self._rotate_loop, args=(s, rot_stop), daemon=True,
                                         name="8vpn-rotate").start()
                    if s.mode == "vpn":
                        threading.Thread(target=self._stats, args=(stats_stop,), daemon=True, name="8vpn-stats").start()
                    try:
                        reason = self._monitor(s)
                    finally:
                        stats_stop.set()
                        rot_stop.set()
                    if self._stop.is_set():
                        break
                    self._log(f"link lost: {reason}")
                    self.ping.emit(-1)
                    self.traffic.emit(0, 0)
                    self.exit_info.emit("")
                    self.speed.emit(-1)
                    self._teardown()
                    if reason == "network":
                        # Wi-Fi <-> Ethernet (or a new router): the old sockets are dead, so reconnect
                        # at once with quick reconnect instead of waiting for the pings to fail.
                        self.message.emit("r_network")
                        self._log("Network changed: reconnecting right away")
                        self._sleep(s.retry_s())
                        continue
                    if reason == "rescan":
                        self.message.emit("r_rescan")
                        self._log("Rescan requested: restarting the core with a fresh scan")
                        force_fresh = True
                        self._sleep(1.0)
                        continue
                    self.message.emit(reason)
                    # The gateway that just dropped is often the very one being throttled.
                    if s.fresh_after_drop:
                        force_fresh = True
                    # QUIC (h3) is often cut by the network after a few seconds, so alternate between
                    # h3 and h2 on each drop to find one that stays up.
                    r = route_of(s)
                    if r.family == "aether" and not r.no_warp and s.protocol in ("masque", "mim"):
                        nxt = "h2" if s.carrier == "h3" else "h3"
                        self._log(f"Link dropped. Trying {nxt.upper()} on the next attempt")
                        s.over(carrier=nxt)
                    self._sleep(s.retry_s())
                    continue

                # the core could not be started / did not become ready
                failures += 1
                self.message.emit(f"r_start|{attempt}")
                if route_of(s).psiphon and self._datastore_failed:
                    self._psi_slot += 1
                    self._log("Psiphon could not open its data folder: the next attempt uses a fresh one")
                self._teardown()
                if failures >= tries:
                    failures = 0
                    cycle += 1
                    if cycle >= 2:
                        if not ever_up:
                            self.message.emit("connect_failed")
                            break
                        # It worked before, so this is usually the PC being offline (sleep, no network).
                        # Do not give up: keep trying slowly and come back by itself.
                        cycle = 1
                        self._log("Still offline. 8 VPN keeps trying every 20 s")
                        self._teardown()
                        self._sleep(20)
                    self._log("No luck. Dropping everything and starting over with a fresh scan")
                self._sleep(s.retry_s())
        except Fatal as e:
            self._log(f"fatal: {e}")
            self.message.emit(str(e))
        except Exception as e:  # never let the worker die silently
            self._log(f"error: {e!r}")
            self.message.emit("connect_failed")
        finally:
            watch_stop.set()
            self._set("stopping") if self._stop.is_set() else None
            self._teardown()
            self._gateway.stop()
            self.ping.emit(-1)
            self.traffic.emit(0, 0)
            self.exit_info.emit("")
            self.speed.emit(-1)
            self._set("idle")

    def _start_gateway(self, s):
        """One address + port that shares the final output of the current mode (Aether / Psiphon / Tor)."""
        self._gateway.stop()
        if not s.share_all:
            return
        port = s.share_all_port
        if port_open(port) and s.free_ports:
            free_port(port, self._log)
        if port_open(port):
            self._log(f"shared port {port} is in use")
            raise Fatal("share_all_failed")
        err = self._gateway.start(clean_host(s.share_all_host), port, LOCAL["host"], exit_port(s))
        if err:
            self._log(f"could not open the shared port: {err}")
            raise Fatal("share_all_failed")

    def _start_http_gateway(self, s):
        """On the routes where Tor is the exit, Aether gets no --http-proxy, so the app itself publishes
        http_port (SOCKS5 + HTTP in one port, forwarding to the Tor exit)."""
        self._http_gw.stop()
        if not http_on(s) or aether_http_on(s):
            return
        port = s.http_port
        if port_open(port) and s.free_ports:
            free_port(port, self._log)
        if port_open(port):
            self._log(f"HTTP port {port} is in use")
            raise Fatal("port_busy")
        err = self._http_gw.start(clean_host(http_bind(s)), port, LOCAL["host"], exit_port(s))
        if err:
            self._log(f"could not open the HTTP proxy: {err}")
            raise Fatal("port_busy")

    def _bring_up(self, s, fresh: bool) -> bool:
        if not IS_WIN:
            raise Fatal("windows_only")
        vpn = s.mode == "vpn"
        if vpn:
            if not (os.path.exists(SINGBOX_EXE) and os.path.exists(WINTUN_DLL)):
                raise Fatal("core_missing")
            if not is_admin():
                raise Fatal("need_admin")
        r = route_of(s)
        if r.name != "tor_only" and not os.path.exists(AETHER_EXE):
            raise Fatal("core_missing")
        if r.tor and not os.path.exists(TOR_EXE):
            raise Fatal("tor_missing")
        ports = {s.socks_port, exit_port(s)}
        if http_on(s):
            ports.add(s.http_port)
        if r.tor:
            ports.add(CTL_PORT)
        if r.name == "tor_reverse":
            ports.add(TOR_PORT)
        if s.free_ports and any(port_open(p) for p in ports):
            kill_leftovers(self._log)
            time.sleep(0.5)
            for p in sorted(ports):
                if port_open(p):
                    free_port(p, self._log)
        busy = [p for p in sorted(ports) if port_open(p)]
        if busy:
            self._log("ports still in use: " + ", ".join(map(str, busy)))
            raise Fatal("port_busy")
        self._psiphon_ready = False
        self._socks_ready = False
        self._datastore_failed = False
        self._tor = None

        # 1) Tor: the app owns tor.exe, a real Tor with a control port (SIGNAL NEWNYM).
        if r.name == "tor_only":
            if not self._start_tor(s, "only"):
                return False
        elif r.name == "aether_tor":
            # Tor is the exit and Aether dials through it, so Tor must be up first.
            if not self._start_tor(s, "chain", through=f"{local_of(socks_bind(s))}:{s.socks_port}"):
                return False
        elif r.name == "tor_reverse":
            if not self._start_tor(s, "reverse"):
                return False

        # 2) Aether (tor_only needs nothing but tor.exe)
        if r.name != "tor_only":
            if not self._launch_core(s, fresh):
                return False
            self._log("core is ready")

        # 3) the app's own HTTP proxy on the Tor routes (Aether is not the exit there)
        self._start_http_gateway(s)

        # 4) mode specific part
        if vpn:
            return self._start_tun(s) and self._after_tun(s)
        if s.system_proxy:
            addr = f"{local_of(http_bind(s))}:{s.http_port}"
            set_system_proxy(addr)
            self._proxy_on = True
            self._log(f"system proxy set to {addr}")
        return True

    def _start_tor(self, s, mode: str, through=None) -> bool:
        """Starts tor.exe and waits until it really carries data, trying a plain connection first
        when the bridge mode is "auto" (the built-in obfs4 set is the fallback)."""
        bridges, source = bridge_plan(s)
        tries = [bridges] if bridges is not None else [None, builtin_bridges()]
        for i, lines in enumerate(tries):
            self._tor = TorCore(self._log)
            if bridges is None and i > 0:
                self._log("Tor could not connect plainly: trying the built-in obfs4 bridges")
            self._tor.start(s, mode, through, lines, source)
            # A direct connection either works quickly or is blocked: do not wait 7 minutes for it.
            if self._tor.wait_bootstrapped(self._stop, 90 if lines is None else 360):
                self._log("Tor is ready" + ("" if not lines else f" ({len(lines)} bridges)"))
                return True
            self._tor.stop()
            if self._stop.is_set() or bridges is not None:
                break
        self._tor = None
        self._log("Tor did not connect")
        return False

    def _launch_core(self, s, fresh: bool) -> bool:
        """Starts aether.exe and waits until the exit port really carries data."""
        r = route_of(s)
        args = aether_args(s, fresh, self._psi_slot)
        os.makedirs(os.path.join(DATA_DIR, "aether"), exist_ok=True)
        if not r.no_warp:
            identity_restore(self._log)
        if r.psiphon:
            clean_psiphon_dirs(self._psi_slot)  # a failed earlier slot may be broken or locked
        self._psiphon_ready = False
        self._socks_ready = False
        self._datastore_failed = False
        self._log("exec: aether " + " ".join(args))
        self._aether = subprocess.Popen(
            [AETHER_EXE] + args, cwd=os.path.join(DATA_DIR, "aether"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        threading.Thread(target=self._pump, args=(self._aether, "aether"), daemon=True).start()

        # First route search may take long on a bad network (Tor most of all).
        limit = 720 if r.tor else 420 if r.psiphon else 300
        port = exit_port(s)
        t0 = time.time()
        opened = False
        while not self._stop.is_set() and time.time() - t0 < limit:
            if self._aether is None or self._aether.poll() is not None:
                code = self._aether.returncode if self._aether else "?"
                self._log(f"core exited (code {code})")
                return False
            waited = time.time() - t0
            # Psiphon / Tor open their port at once; Aether's SOCKS port opens once WARP is validated.
            # For plain Aether the port can accept connections before the tunnel is validated, so wait
            # for Aether's own "validated" line before showing Connected.
            # Cheap flag checks first; the port probe (connect + close) comes last and only once the core
            # reports it is ready, otherwise Psiphon logs one "accept error: EOF" per probe.
            if not opened:
                if (not r.psiphon or self._psiphon_ready or waited > 60) \
                        and (r.name != "aether" or self._socks_ready or waited > 90) \
                        and port_open(port) and (port == s.socks_port or port_open(s.socks_port)):
                    opened = True
                    if r.slow:
                        self._log("core is up, checking that data really flows")
            if opened:
                if not r.slow:
                    return True
                # Psiphon / Tor open their SOCKS port before their tunnel carries anything, and a Psiphon
                # tunnel can die right after "ready". Do not say Connected before a real request got through.
                if socks_get(port, "cp.cloudflare.com", "/generate_204", 10) \
                        or socks_get(port, "www.gstatic.com", "/generate_204", 10):
                    return True
                self._sleep(1.0)
                continue
            self._sleep(0.5 if (r.psiphon or r.tor) and not self._psiphon_ready and waited < 60 else 0.12)
        return False

    def _after_tun(self, s) -> bool:
        """Psiphon without a tunnel underneath opens its connections BEFORE the TUN exists. Windows then
        pulls those running connections into the new adapter, where sing-box has never seen their start,
        and they die silently (Connected, but no ping and no data). So once the adapter is up, the core
        is started again: Psiphon's new connections are made with the TUN in place and leave directly."""
        if route_of(s).family != "psiphon":
            return True
        return self._restart_core(s)

    def _restart_core(self, s) -> bool:
        """Restarts only aether / Psiphon (the TUN stays up)."""
        self._core_busy = True
        try:
            self._log("restarting the core under the TUN so its connections do not break")
            p, self._aether = self._aether, None
            if p is not None:
                self._kill(p)
            kill_leftovers(lambda m: None, HELPER_PROCS)
            ports = {s.socks_port, exit_port(s)}
            for _ in range(20):
                if not any(port_open(x) for x in ports):
                    break
                self._sleep(0.15)
            return not self._stop.is_set() and self._launch_core(s, False)
        finally:
            self._core_busy = False

    def _start_tun(self, s) -> bool:
        """Starts sing-box on a Wintun adapter. The configured stack is tried first and gVisor (slower but
        works everywhere) is the fallback if sing-box cannot start with it."""
        stacks = list(dict.fromkeys([s.tun_stack, "gvisor"]))
        for i, stack in enumerate(stacks):
            if self._launch_singbox(s, stack):
                return True
            self._stop_tun()
            if self._stop.is_set():
                return False
            if i + 1 < len(stacks):
                self._log(f"sing-box did not start with the {stack} stack, trying {stacks[i + 1]}")
        self.message.emit("tun_failed")
        return False

    def _tun_ready(self) -> bool:
        """The 8VPN adapter exists and has its address. sing-box logs at warn level (an info level would
        print every connection), so its own 'started' line never shows: watch the adapter instead."""
        if self._sb_started:
            return True
        try:
            import psutil
            for a in psutil.net_if_addrs().get("8VPN", ()):
                if a.family == socket.AF_INET and a.address == "172.19.0.1":
                    return True
        except Exception:
            pass
        return False

    def _launch_singbox(self, s, stack) -> bool:
        cfg_path = os.path.join(DATA_DIR, "singbox.json")
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(singbox_config(s, stack), f, indent=2)
        work = os.path.join(DATA_DIR, "singbox")
        os.makedirs(work, exist_ok=True)
        self._sb_started = False
        self._log(f"starting TUN (sing-box, {stack} stack)")
        t0 = time.time()
        proc = subprocess.Popen(
            [SINGBOX_EXE, "run", "-c", cfg_path, "-D", work], cwd=CORE_DIR,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        self._singbox = proc
        threading.Thread(target=self._pump, args=(proc, "tun"), daemon=True).start()
        while not self._stop.is_set() and time.time() - t0 < 20:
            if proc.poll() is not None:
                self._log("sing-box exited")
                return False
            if self._tun_ready():
                self._sleep(0.3)   # let it finish installing the routes
                self._log(f"TUN is up ({time.time() - t0:.1f} s)")
                return proc.poll() is None
            self._sleep(0.08)
        if self._stop.is_set():
            return False
        # No adapter seen but the process lives: accept, the monitor will notice real trouble.
        self._log("sing-box is running but its adapter was not seen in 20 s")
        return proc.poll() is None

    def _stop_tun(self):
        """Stops sing-box only (core and gateway stay)."""
        p, self._singbox = self._singbox, None
        if p is not None:
            self._kill(p)

    # ---- TUN recycling
    def _recycle_tun(self) -> bool:
        """Restarts sing-box on a fresh adapter; the core and its gateway stay. Clears stuck sessions without
        a slow reconnect."""
        with self._td_lock:
            if self._stop.is_set() or self._cur is None or self.phase != "connected":
                return False
            self._stalls += 1
            if self._stalls >= 2 and self._cur.tun_stack != "gvisor":
                # Stalled twice on the fast stack: gVisor is slower but the most compatible.
                self._log("TUN stalled again: switching to the gVisor stack for this session")
                self._cur.over(tun_stack="gvisor")
            self._tun_busy = True
            try:
                self._stop_tun()
                return self._start_tun(self._cur) and self._after_tun(self._cur)
            finally:
                self._tun_busy = False

    def _await_network(self):
        """After a drop: wait (without using connection attempts) until Windows has a default network."""
        if not IS_WIN:
            return
        logged = False
        while not self._stop.is_set() and net_signature() is None:
            if not logged:
                self._log("No network. Waiting for it to come back")
                logged = True
            self._sleep(2)

    def _keep_awake(self, stop_ev):
        """Keeps Windows from going to sleep while connected (the thread that sets the flag must stay alive)."""
        if not IS_WIN:
            return
        try:
            k = ctypes.windll.kernel32
            k.SetThreadExecutionState(0x80000000 | 0x00000001)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
            stop_ev.wait()
        finally:
            try:
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            except Exception:
                pass

    def _pump(self, proc, tag):
        try:
            for raw in iter(proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace")
                if tag == "tun":
                    if "sing-box started" in line:
                        self._sb_started = True
                    if not _sb_keep.search(line):
                        continue
                if tag == "aether":
                    if "psiphon is ready" in line:
                        self._psiphon_ready = True
                    if "socks5 server listening" in line or "tunnel validated" in line:
                        self._socks_ready = True
                    if "socksPeekByte() failed: EOF" in line:
                        continue   # a plain port probe closed the connection: not an error
                    if "tryDatastoreOpenDB" in line or "openDataStore" in line:
                        self._datastore_failed = True
                self._log(("[tun] " if tag == "tun" else "") + line)
        except Exception:
            pass

    def _after_connect(self, port):
        identity_backup(self._log)
        self._fetch_exit(port)
        self._speed_test(port)

    def _rotate_loop(self, s, stop_ev):
        """SIGNAL NEWNYM every tor_rotate_min minutes: current circuits are marked dirty, so new
        connections are built over fresh circuits (usually a new exit IP)."""
        every = max(int(s.tor_rotate_min), 1) * 60
        self._log(f"Tor rotation is on: a new circuit every {s.tor_rotate_min} min")
        while not stop_ev.wait(every) and not self._stop.is_set():
            if self._tor is None or not self._tor.alive:
                continue
            if self._tor.newnym():
                self._log("Tor rotation: circuits reset (SIGNAL NEWNYM)")
                self._fetch_exit(exit_port(s))
            else:
                self._log("Tor rotation: could not reset the circuits")

    def _fetch_exit(self, port):
        # The tunnel (especially Psiphon) may need a moment: retry a few times before giving up.
        r = None
        for _ in range(4):
            if self._stop.is_set():
                return
            r = socks_get(port, "www.cloudflare.com", "/cdn-cgi/trace", 15)
            if r:
                break
            self._sleep(3)
        if not r:
            return
        info = dict(l.split("=", 1) for l in r[1].splitlines() if "=" in l)
        ip = info.get("ip")
        if ip:
            self.exit_info.emit(f"{ip} ({info['loc']})" if info.get("loc") else ip)

    def _speed_test(self, port):
        self._sleep(2)  # let the tunnel settle
        for host, path in (("speed.cloudflare.com", "/__down?bytes=1000000"),
                           ("cachefly.cachefly.net", "/1mb.test"),
                           ("ipv4.download.thinkbroadband.com", "/1MB.zip")):
            if self._stop.is_set():
                return
            r = socks_download(port, host, path, 1_000_000, 10)
            if r and r[0] == 200 and r[1] > 0 and r[2] > 0:
                bps = r[1] * 1000 / r[2]
                self._log(f"Speed test: {int(bps / 1024)} KB/s ({r[1]} bytes in {r[2]} ms via {host})")
                self.speed.emit(bps)
                return
        self._log("Speed test: no result")

    def _tun_counters(self):
        try:
            import psutil
            c = psutil.net_io_counters(pernic=True).get("8VPN")
            return (c.bytes_recv, c.bytes_sent) if c else None
        except Exception:
            return None

    def _stats(self, stop_ev):
        """Once a second: speed shown on Home, and the time data last arrived (used by the monitor
        to tell a starved probe from a dead link).

        Also watches the TUN data path. The ping probes go straight to the local SOCKS port and never touch
        the adapter, so a healthy core with a stuck sing-box looks perfect to them. If the apps keep
        sending for 20 s and nothing comes back, only sing-box is restarted (same core, same gateway),
        which clears every stuck session without a slow reconnect."""
        last, last_t = self._tun_counters(), time.time()
        stall_since, stall_ticks, stall_tx, last_recycle = 0.0, 0, 0.0, 0.0
        while not stop_ev.wait(1.0) and not self._stop.is_set():
            cur, now = self._tun_counters(), time.time()
            if cur and last:
                dt = max(now - last_t, 0.001)
                rx, tx = max(cur[0] - last[0], 0) / dt, max(cur[1] - last[1], 0) / dt
                self._rx_bps = rx
                self.traffic.emit(rx, tx)
                # Only real traffic counts. A dead tunnel still produces a trickle (SYN-ACKs from the local
                # stack, refused QUIC), and that must not make the monitor think the link is alive.
                if rx >= 3000:
                    self._last_rx_at = now
                if rx > 0 or self._tun_busy or self.phase != "connected":
                    stall_since, stall_ticks, stall_tx = 0.0, 0, 0.0
                elif tx > 0:
                    stall_since = stall_since or now
                    stall_ticks += 1
                    stall_tx += tx * dt
                    if now - stall_since >= 20 and stall_ticks >= 8 and stall_tx >= 20_000 \
                            and now - last_recycle >= 60:
                        self._log(f"VPN data stall: apps kept sending for {int(now - stall_since)} s but nothing "
                                  "came back. Restarting the TUN (core and gateway stay)")
                        last_recycle = now
                        stall_since, stall_ticks, stall_tx = 0.0, 0, 0.0
                        self._recycle_tun()
                        cur, now = self._tun_counters(), time.time()
            last, last_t = cur, now
        self._rx_bps = 0.0

    def _watch_net(self, stop_ev):
        """Watches the physical default network (gateway + local address). A change while connected
        means Wi-Fi <-> Ethernet or a new router, so the monitor reconnects at once."""
        last = None
        while not stop_ev.is_set() and not self._stop.is_set():
            cur = net_signature()
            if cur:
                if last and cur != last and self.phase == "connected" and time.time() - self._connected_at > 3:
                    self._log(f"Default network changed ({last[1]} -> {cur[1]})")
                    self._net_changed.set()
                last = cur
            stop_ev.wait(3)

    def _core_dead(self, s) -> str:
        if self._core_busy:
            return ""
        r = route_of(s)
        if r.name != "tor_only" and (self._aether is None or self._aether.poll() is not None):
            return "r_core"
        if r.tor and (self._tor is None or not self._tor.alive):
            return "r_core"
        if s.mode == "vpn" and not self._tun_busy \
                and (self._singbox is None or self._singbox.poll() is not None):
            return "r_tun"
        return ""

    def _monitor(self, s) -> str:
        """Returns the reason when the link is considered dead: core exited, or too many probes in a
        row failed while no data was flowing either.

        Psiphon and Tor often stall a single new connection for many seconds while the rest of the
        traffic is fine, so for those routes the monitor is more patient: longer probe timeout, a
        higher failure limit, a longer pause between probes, and any data that arrived in the last
        20 s proves the link is alive. Dropping a working link is worse than waiting a little longer:
        every drop restarts the core and throws the gateway away."""
        slow = route_of(s).slow
        timeout = 12 if slow else 8
        limit = max(s.ping_limit(), 4) if slow else s.ping_limit()
        every = max(s.ping_every(), 5) if slow else s.ping_every()
        alive_window = 15.0 if slow else 0.0
        fails = 0
        xp = exit_port(s)
        while not self._stop.is_set():
            if self._rescan.is_set():
                self._rescan.clear()
                return "rescan"
            if self._net_changed.is_set():
                self._net_changed.clear()
                return "network"
            dead = self._core_dead(s)
            if dead:
                self._log("Core is not running anymore" if dead == "r_core" else "The VPN adapter is not running anymore")
                return dead

            r = socks_get(xp, "cp.cloudflare.com", "/generate_204", timeout) \
                or socks_get(xp, "www.gstatic.com", "/generate_204", timeout)
            if self._stop.is_set():
                break
            if self._net_changed.is_set():
                self._net_changed.clear()
                return "network"
            now = time.time()
            recent = self._rx_bps >= 3000 or (alive_window > 0 and now - self._last_rx_at < alive_window)
            if r:
                fails = 0
                self.ping.emit(r[0])
            elif recent:
                # The probe is starved by a busy download or is just slow, but data is arriving.
                fails = 0
                self.ping.emit(-1)
            else:
                fails += 1
                self.ping.emit(-1)
                self._log(f"ping failed ({fails}/{limit}), last data {int(now - self._last_rx_at)} s ago")
                if fails >= limit:
                    return f"r_pings|{limit}"
            # wait, but react to stop / rescan / network change within half a second
            end = time.time() + every
            while time.time() < end and not self._stop.is_set() and not self._rescan.is_set() \
                    and not self._net_changed.is_set():
                time.sleep(0.5)
                if self._core_dead(s):
                    break
        return "stopped"

    def _teardown(self):
        with self._td_lock:
            # TUN first (removes the routes), then the cores, then the system proxy.
            had = False
            tor, self._tor = self._tor, None
            if tor is not None:
                had = True
                tor.stop()
            for attr in ("_singbox", "_aether"):
                p = getattr(self, attr)
                setattr(self, attr, None)
                if p is not None:
                    had = True
                    self._kill(p)
            if self._proxy_on:
                restore_system_proxy()
                self._proxy_on = False
            self._http_gw.stop()
            if IS_WIN and had:  # Psiphon/Tor helpers can outlive aether.exe and keep ports busy
                kill_leftovers(lambda m: None)

    @staticmethod
    def _kill(p):
        """Ends a core and everything it started, at once (TerminateProcess; no 2.5 s grace period)."""
        try:
            if p.poll() is not None:
                return
            kids = []
            try:
                import psutil
                kids = psutil.Process(p.pid).children(recursive=True)
            except Exception:
                pass
            p.kill()
            for k in kids:
                try:
                    k.kill()
                except Exception:
                    pass
            try:
                p.wait(2)
            except subprocess.TimeoutExpired:
                if IS_WIN:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                                   creationflags=NO_WINDOW, capture_output=True, timeout=10)
        except Exception:
            pass
